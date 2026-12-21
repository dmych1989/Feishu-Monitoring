# -*- coding: utf-8 -*-
"""
消息转发器（内置于技能）：把引擎的 AI 请求转发到飞书调度群，叫醒上层 Agent（豆包），
再把 Agent 的回复写回 ai_response.json，形成闭环。

链路：
  引擎 → wb_ai_bridge.py 写 ai_request.json → 本程序发现新 id
  → 发飞书消息【微信待回】到调度群 → 飞书事件任务触发 Agent
  → Agent 生成回复，两条回写路径任选其一：
      A. 直接写 ai_response.json（Agent 能访问本机文件时）
      B. 在群里发【回复】ID=<id>｜<文本>，由本程序轮询抓取后写 ai_response.json

启动：
  .venv312/Scripts/python.exe scripts/wx_wake_forwarder.py
配置：scripts/wake_config.json（chat_id 必填）
环境变量：WX_WAKE_CHAT_ID 可覆盖群 ID
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CFG_FILE = os.path.join(BASE_DIR, "wake_config.json")
STATE_FILE = os.path.join(BASE_DIR, "wake_state.json")
LOG_FILE = os.path.join(BASE_DIR, "wake_forwarder.log")
FEISHU_MAP_FILE = os.path.join(BASE_DIR, "feishu_contact_map.json")

DEFAULTS = {
    "chat_id": "",
    "lark_cli": "",
    "prefixes": ["", "qq_"],
    "req_poll_seconds": 0.5,
    "chat_poll_seconds": 5,
    "pending_timeout_seconds": 600,
    "stale_seconds": 540,
    "send_as": "user",
    "source_label": {"": "微信工作号 ch_fanqiang", "qq_": "QQ"},
}

WAKE_TAG = "【微信待回】"
REPLY_TAG = "【回复】"
CLI_SUFFIX = "（由豆包工作发送）"


def log(msg):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    print(line, flush=True)


def load_cfg():
    cfg = dict(DEFAULTS)
    try:
        with open(CFG_FILE, encoding="utf-8") as f:
            user = json.load(f)
        if isinstance(user, dict):
            cfg.update(user)
    except Exception as e:
        log("⚠️ 读取 wake_config.json 失败，使用默认配置: %s" % e)
    env_chat = (os.environ.get("WX_WAKE_CHAT_ID") or "").strip()
    if env_chat:
        cfg["chat_id"] = env_chat
    return cfg


def find_cli(cfg):
    cli = (cfg.get("lark_cli") or "").strip()
    if cli and os.path.exists(cli):
        return cli
    found = shutil.which("lark-cli")
    if found:
        return found
    return cli or "lark-cli"


def run_cli(cli, args, timeout=90):
    """调用 lark-cli，返回 (ok, data_dict_or_None, raw_stdout)"""
    try:
        proc = subprocess.run(
            [cli] + args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=0x08000000 if os.name == "nt" else 0,  # CREATE_NO_WINDOW，防弹黑框
        )
    except Exception as e:
        log("⚠️ 调用 lark-cli 异常: %s" % e)
        return False, None, ""
    raw = proc.stdout or ""
    data = None
    text = raw.strip()
    if text:
        start = text.find("{")
        if start >= 0:
            try:
                data = json.loads(text[start:])
            except Exception:
                data = None
    ok = bool(proc.returncode == 0 and isinstance(data, dict) and data.get("ok") is True)
    if not ok:
        log("⚠️ lark-cli 未成功: rc=%s out=%s err=%s" % (
            proc.returncode, raw.strip()[:300], (proc.stderr or "").strip()[:300]))
    return ok, data, raw


def feishu_name(sender):
    """联系人 → 飞书联系人真名。映射来自设置面板「刷新通讯录」时的自动对应
    （feishu_contact_map.json：by_id=微信号/QQ→飞书名，by_name=显示名→飞书名），
    对应不上返回空串，调用方回退原称呼。"""
    try:
        with open(FEISHU_MAP_FILE, encoding="utf-8") as f:
            mp = json.load(f)
    except Exception:
        return ""
    by_id = mp.get("by_id") or {}
    by_name = mp.get("by_name") or {}
    m = re.search(r"wxid_\w+", sender) or re.search(r"\d{5,}", sender)
    if m and by_id.get(m.group(0)):
        return str(by_id[m.group(0)])
    if by_name.get(sender):
        return str(by_name[sender])
    base = re.split(r"[(（]", sender)[0].strip()
    return str(by_name.get(base) or "")


def send_wake(cli, cfg, req, prefix):
    rid = str(req.get("id") or "")
    system = str(req.get("system") or "").strip()
    prompt = str(req.get("prompt") or "").strip()
    sender = ""
    m = re.search(r"好友【(.+?)】", system)
    if m:
        sender = m.group(1)
    label = (cfg.get("source_label") or {}).get(prefix, "微信")
    parts = [
        "%sID=%s" % (WAKE_TAG, rid),
        "【来源】%s" % label,
    ]
    if sender:
        # 优先用飞书联系人真名称呼（2026-12-19 用户要求，更准确）；
        # 对应不上则用原名，原名始终保留在下方【系统设定】里
        fs = feishu_name(sender)
        parts.append("【对方】%s" % (fs or sender))
    parts.append("【系统设定】\n%s" % system)
    parts.append("【对方最新消息】\n%s" % prompt)
    text = "\n".join(parts)
    ok, data, _ = run_cli(cli, [
        "im", "+messages-send",
        "--chat-id", cfg["chat_id"],
        "--as", cfg.get("send_as", "user"),
        "--text", text,
    ])
    if ok:
        mid = ((data or {}).get("data") or {}).get("message_id", "")
        log("📤 已转发请求 id=%s 对方=%s 消息ID=%s" % (rid, sender or "?", mid))
    return ok


def fetch_messages(cli, cfg):
    ok, data, _ = run_cli(cli, [
        "im", "+chat-messages-list",
        "--chat-id", cfg["chat_id"],
        "--order", "desc",
        "--page-size", "20",
        "--format", "json",
        "--no-reactions",
    ])
    if not ok or not data:
        return []
    msgs = ((data.get("data") or {}).get("messages")) or []
    return msgs if isinstance(msgs, list) else []


def extract_reply(content, rid):
    """从群消息里取出 Agent 的回复文本；不是给这个 id 的回复则返回 None"""
    if not content or REPLY_TAG not in content:
        return None
    m = re.search(r"【回复】\s*ID=([0-9a-fA-F]+)\s*[｜|]\s*(.*)", content, re.S)
    if not m:
        return None
    if m.group(1).lower() != str(rid).lower():
        return None
    reply = m.group(2)
    reply = reply.replace(CLI_SUFFIX, "").strip()
    return reply or None


def write_response(resp_file, rid, reply):
    tmp = resp_file + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"id": rid, "reply": reply}, f, ensure_ascii=False, indent=2)
    os.replace(tmp, resp_file)
    log("📥 已写回回复 id=%s 长度=%d → %s" % (rid, len(reply), os.path.basename(resp_file)))


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        ids = data.get("forwarded") or []
        return set(str(x) for x in ids)
    except Exception:
        return set()


def save_state(ids):
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump({"forwarded": sorted(ids)[-200:]}, f, ensure_ascii=False, indent=2)
    except Exception as e:
        log("⚠️ 保存状态失败: %s" % e)


def main():
    cfg = load_cfg()
    if not cfg.get("chat_id"):
        log("❌ 未配置 chat_id（wake_config.json 或 WX_WAKE_CHAT_ID），退出")
        sys.exit(1)
    cli = find_cli(cfg)
    log("🚀 转发器启动  chat_id=%s  cli=%s  prefixes=%s" % (cfg["chat_id"], cli, cfg.get("prefixes")))

    forwarded = load_state()
    pending = {}

    while True:
        now = time.time()

        # 1) 发现新的 AI 请求 → 转发到飞书
        for prefix in cfg.get("prefixes", [""]):
            req_file = os.path.join(BASE_DIR, prefix + "ai_request.json")
            if not os.path.exists(req_file):
                continue
            try:
                with open(req_file, encoding="utf-8") as f:
                    req = json.load(f)
            except Exception:
                continue
            rid = str(req.get("id") or "")
            if not rid or rid in forwarded:
                continue
            ts = float(req.get("ts") or 0)
            if ts and now - ts > float(cfg.get("stale_seconds", 540)):
                log("⏭ 跳过过期请求 id=%s（已过去 %ds）" % (rid, int(now - ts)))
                forwarded.add(rid)
                save_state(forwarded)
                continue
            if send_wake(cli, cfg, req, prefix):
                forwarded.add(rid)
                save_state(forwarded)
                pending[prefix] = {
                    "id": rid,
                    "sent_ts": now,
                    "resp_file": os.path.join(BASE_DIR, prefix + "ai_response.json"),
                }

        # 2) 有待回请求 → 轮询群消息抓回复
        for prefix in list(pending.keys()):
            p = pending[prefix]
            rid = p["id"]
            # 路径 A：Agent 直接写了文件
            try:
                if os.path.exists(p["resp_file"]):
                    with open(p["resp_file"], encoding="utf-8") as f:
                        data = json.load(f)
                    if str(data.get("id")) == rid and data.get("reply"):
                        log("✅ Agent 已直接写文件 id=%s，转发器不再轮询" % rid)
                        pending.pop(prefix, None)
                        continue
            except Exception:
                pass
            # 路径 B：群里的【回复】消息
            got = False
            for msg in fetch_messages(cli, cfg):
                reply = extract_reply(msg.get("content") or "", rid)
                if reply:
                    write_response(p["resp_file"], rid, reply)
                    pending.pop(prefix, None)
                    got = True
                    break
            if got:
                continue
            if now - p["sent_ts"] > float(cfg.get("pending_timeout_seconds", 600)):
                log("⌛ 等待回复超时 id=%s（%ds），放弃本次" % (rid, int(now - p["sent_ts"])))
                pending.pop(prefix, None)

        time.sleep(float(cfg.get("chat_poll_seconds", 5)) if pending else float(cfg.get("req_poll_seconds", 0.5)))


if __name__ == "__main__":
    main()
