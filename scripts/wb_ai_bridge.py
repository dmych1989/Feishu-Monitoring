# -*- coding: utf-8 -*-
r"""
WorkBuddy 本地 AI 桥接：OpenAI 兼容 HTTP 端点 <-> 文件队列。
由 WorkBuddy 会话中的 Agent 读取 ai_request.json、写入 ai_response.json，
从而用内置 AI 代替外部 API Key。不修改引擎代码，只替换 api_base。

启动：python wb_ai_bridge.py [端口] [队列前缀]
      示例：python wb_ai_bridge.py 18911          # 个人微信实例（默认）
            python wb_ai_bridge.py 18912 qq_      # QQ 实例（独立队列文件 qq_ai_request.json / qq_ai_response.json）
            python wb_ai_bridge.py 18913 wx_work_ # 工作微信实例
轮次：每个请求带唯一 id；Agent 写回的响应必须带同一个 id。

队列目录可用 WB_QUEUE_DIR 重定向（外部客服鸭契约固定写 runtime_c\state）。
外部 Agent 安全控制：Skill 凭 connection.json 的 sessionToken 调用；引擎沿用 legacy key（workbuddy）。
"""
import json
import os
import re
import shutil
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
QUEUE_DIR = os.environ.get("WB_QUEUE_DIR") or BASE_DIR
os.makedirs(QUEUE_DIR, exist_ok=True)
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 18911
QUEUE_PREFIX = sys.argv[2] if len(sys.argv) > 2 else ""
REQ_FILE = os.path.join(QUEUE_DIR, QUEUE_PREFIX + "ai_request.json")
RESP_FILE = os.path.join(QUEUE_DIR, QUEUE_PREFIX + "ai_response.json")
TIMEOUT_SEC = int(os.environ.get("WB_BRIDGE_TIMEOUT", "600"))
_log_file = os.environ.get("WB_LOG_FILE")
if _log_file:
    _lf = open(_log_file, "a", encoding="utf-8", errors="replace")
    sys.stdout = _lf
    sys.stderr = _lf

# 外部 Agent 安全控制：仅本机回环监听。
AGENT_DIR = os.path.join(BASE_DIR, "agent")
CONN_FILE = os.path.join(AGENT_DIR, "connection.json")
ACCESS_FILE = os.path.join(BASE_DIR, "agent_access.json")
AUDIT_FILE = os.path.join(AGENT_DIR, "audit.jsonl")


def load_access():
    try:
        with open(ACCESS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"enabled": True, "scopes": {"runtime": True, "conversations": True,
                                            "content": True, "delivery": True}}


def load_connection():
    try:
        with open(CONN_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def ensure_connection():
    os.makedirs(AGENT_DIR, exist_ok=True)
    if not os.path.exists(CONN_FILE):
        import secrets
        conn = {"schemaVersion": 1, "apiVersion": 1,
                "baseUrl": "http://127.0.0.1:18911",
                "baseUrlQq": "http://127.0.0.1:18912",
                "sessionToken": secrets.token_urlsafe(32),
                "pid": os.getpid(),
                "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S")}
        tmp = CONN_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(conn, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CONN_FILE)
    return load_connection()


def audit(op, ok, via):
    try:
        os.makedirs(AGENT_DIR, exist_ok=True)
        with open(AUDIT_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.time(), "op": op, "ok": bool(ok),
                                "via": via, "port": PORT}, ensure_ascii=False) + "\n")
    except Exception:
        pass


def archive_missed(req_file, req_id):
    """504 超时后把残留 REQ 归档为 *_ai_request_missed_<时间>_<id8>.json，避免旧件被 waker 重复叫醒。"""
    if not os.path.exists(req_file):
        return None
    stamp = time.strftime("%Y%m%d_%H%M%S")
    base = os.path.basename(req_file)
    suffix = "ai_request.json"
    prefix = base[: -len(suffix)] if base.endswith(suffix) else base.rsplit(".", 1)[0] + "_"
    missed = os.path.join(os.path.dirname(req_file),
                          "%sai_request_missed_%s_%s.json" % (prefix, stamp, str(req_id)[-8:]))
    shutil.copyfile(req_file, missed)
    try:
        os.remove(req_file)
    except Exception:
        pass
    return missed


def extract_last_user(messages):
    for m in reversed(messages or []):
        if m.get("role") != "user":
            continue
        c = m.get("content")
        if isinstance(c, str):
            return c
        if isinstance(c, list):
            parts = []
            for p in c:
                if p.get("type") == "text":
                    parts.append(str(p.get("text", "")))
                elif "image_url" in str(p):
                    parts.append("[图片]")
            return " ".join(parts)
    return ""


CHANNELS = {
    "": {"platform": "个人微信", "account": "longsurvivalnodie / Yes-men_ee38"},
    "wx_work_": {"platform": "工作微信", "account": "your_work_wechat_account"},
    "qq_": {"platform": "QQ", "account": "229606863"},
}
FILE_MARKERS = ["[图片]", "[视频]", "[文件]", "[链接/文件]", "[语音]", "[位置]",
                "[名片]", "[红包]", "[转账]", "[表情]", "[提示]", "[链接]"]


def split_body(prompt):
    files = []
    text = prompt or ""
    for mk in FILE_MARKERS:
        while mk in text:
            files.append(mk)
            text = text.replace(mk, " ", 1)
    text = re.sub(r"\s+", " ", text).strip()
    return text, files


def parse_peer(system):
    label = ""
    m = re.search(r"好友【(.+?)】", system or "")
    if m:
        label = m.group(1).strip()
    peer_id, peer_name = "", label
    wxid = re.search(r"wxid_\w+", label)
    if wxid:
        peer_id = wxid.group(0)
        peer_name = re.split(r"[(（]", label)[0].strip()
    else:
        num = re.search(r"\d{5,}", label)
        if num:
            peer_id = num.group(0)
            rest = label.replace(num.group(0), "")
            peer_name = re.sub(r"^[-—\s]+|[-—\s]+$", "", rest)
    if not peer_name:
        peer_name = label or "未知"
    return peer_id, peer_name, label


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print("[BRIDGE %s/%s]" % (PORT, QUEUE_PREFIX or "wx"), fmt % args, flush=True)

    def do_GET(self):
        body = json.dumps({"status": "ok", "bridge": "workbuddy-local",
                           "port": PORT, "prefix": QUEUE_PREFIX}, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception as e:
            self.send_error(400, str(e))
            return

        access = load_access()
        scopes = access.get("scopes") or {}
        if not access.get("enabled", True) or not scopes.get("delivery", True):
            audit("message.send", False, "disabled")
            self.send_error(403, "agent access disabled")
            return
        conn = load_connection() or ensure_connection()
        auth = self.headers.get("Authorization", "")
        token = auth[7:].strip() if auth.startswith("Bearer ") else ""
        if token and token == conn.get("sessionToken"):
            via = "skill-token"
        elif token == "workbuddy":
            via = "legacy-key"
        else:
            audit("message.send", False, "unauthorized")
            self.send_error(401, "invalid bearer token")
            return

        messages = body.get("messages", [])
        prompt = extract_last_user(messages)
        system = ""
        for m in messages:
            if m.get("role") == "system" and isinstance(m.get("content"), str):
                system = m["content"]
                break

        chan = CHANNELS.get(QUEUE_PREFIX, CHANNELS[""])
        peer_id, peer_name, peer_label = parse_peer(system)
        text_body, files = split_body(prompt)
        design = text_body or ("仅发来 " + "、".join(files) if files else "")
        req_id = "%s:%s:%s:%s" % (chan["platform"], peer_id or "-", peer_name, uuid.uuid4().hex[:8])

        if os.path.exists(RESP_FILE):
            try:
                os.remove(RESP_FILE)
            except Exception:
                pass

        request = {
            "id": req_id, "ts": time.time(),
            "platform": chan["platform"], "account": chan["account"],
            "peer_id": peer_id, "peer_name": peer_name, "peer_label": peer_label,
            "design_requirement": design,
            "body": {"text": text_body, "files": files},
            "model": body.get("model"),
            "system": system, "prompt": prompt, "messages": messages,
        }
        with open(REQ_FILE, "w", encoding="utf-8") as f:
            json.dump(request, f, ensure_ascii=False, indent=2)
        print("[BRIDGE] 请求已排队 id=%s prompt_len=%d" % (req_id, len(prompt)), flush=True)

        reply = None
        deadline = time.time() + TIMEOUT_SEC
        while time.time() < deadline:
            if os.path.exists(RESP_FILE):
                try:
                    with open(RESP_FILE, encoding="utf-8") as f:
                        data = json.load(f)
                    if str(data.get("id")) == req_id and data.get("reply"):
                        reply = str(data["reply"])
                        break
                except Exception:
                    pass
            time.sleep(0.25)

        if reply is None:
            print("[BRIDGE] 等待 Agent 回复超时 id=%s" % req_id, flush=True)
            audit("message.send", False, via)
            try:
                missed = archive_missed(REQ_FILE, req_id)
                if missed:
                    print("[BRIDGE] 超时 REQ 已归档: %s" % os.path.basename(missed), flush=True)
            except Exception as exc:
                print("[BRIDGE] 归档 missed 失败: %s" % exc, flush=True)
            if os.path.exists(RESP_FILE):
                try:
                    os.remove(RESP_FILE)
                except Exception:
                    pass
            self.send_error(504, "WorkBuddy agent response timeout")
            return
        audit("message.send", True, via)

        try:
            os.remove(RESP_FILE)
        except Exception:
            pass
        try:
            os.remove(REQ_FILE)
        except Exception:
            pass

        resp = {
            "id": "chatcmpl-wb-%s" % req_id[:8],
            "object": "chat.completion",
            "created": int(time.time()),
            "model": body.get("model", "workbuddy"),
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": reply},
                "finish_reason": "stop",
            }],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        }
        data = json.dumps(resp, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        print("[BRIDGE] 已返回回复 id=%s len=%d" % (req_id, len(reply)), flush=True)


if __name__ == "__main__":
    ensure_connection()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print("[BRIDGE] 监听 http://127.0.0.1:%d/v1/chat/completions" % PORT, flush=True)
    print("[BRIDGE] 请求文件:", REQ_FILE, flush=True)
    print("[BRIDGE] 响应文件:", RESP_FILE, flush=True)
    srv.serve_forever()
