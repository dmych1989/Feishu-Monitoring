# -*- coding: utf-8 -*-
"""
数据库之眼 (db_eye)：从本地聊天数据库精准拉取结构化消息（文本/图片/文件+本体路径）。
红点/新气泡只做「何时触发」信号，消息内容以数据库为准——无 OCR 误差、能拿到文件本体。
QQ  : QQNT_CHLExport 本地解密 nt_msg.db（经 skill step2_export_chl.py，私聊+图片，零账号风险）
微信: wechat-chat-export(yeklongdi) 本地解密 db_storage（文本全量+类型），图片另由 decrypt_images 解密

fetch(platform, chat_name, minutes=30) -> [ {ts, sender, direction, type, text, files} ]
"""
import os
import sys
import glob
import json
import time
import datetime
import subprocess

SKILL_SCRIPTS = os.path.join(
    os.environ.get("USERPROFILE", os.path.expanduser("~")),
    ".workbuddy", "skills", "Caohui汇报", "scripts")
EXPORTS = os.path.join(os.environ.get("USERPROFILE", os.path.expanduser("~")),
                       "Documents", "qq-feishu-pipeline", "exports")
WX_EXPORTER = os.path.join(SKILL_SCRIPTS, os.pardir, "assets", "wechat-chat-export",
                           "scripts", "export_wechat.py")
WX_VENV_PY = os.path.join(os.environ.get("LOCALAPPDATA", ""),
                          "wechat-chat-export", "venv", "Scripts", "python.exe")



_CACHE = {}          # (platform, chat) -> {"ts": epoch, "messages": [...]}
EXPORT_TTL = 120     # QQ 全量导出缓存秒数（导出耗时，勿频繁重跑）
FETCH_TTL = 15       # 同会话结果缓存秒数（引擎 0.5s 轮询防抖）


def _find_wx_db_dir():
    """多个微信账号目录时取 db_storage/message/*.db-wal 最近写入的"""
    root = os.path.join(os.path.expanduser("~"), "Documents", "xwechat_files")
    best, best_t = None, 0
    if os.path.isdir(root):
        for d in os.listdir(root):
            db_dir = os.path.join(root, d, "db_storage")
            wals = glob.glob(os.path.join(db_dir, "message", "*.db-wal"))
            if not wals:
                continue
            t = max(os.path.getmtime(w) for w in wals)
            if t > best_t:
                best, best_t = db_dir, t
    return best


def fetch(platform, chat_name, minutes=30):
    """返回该会话最近 minutes 分钟的结构化消息（按时间升序）。"""
    now = time.time()
    key = (platform, chat_name)
    c = _CACHE.get(key)
    if c and now - c["ts"] < FETCH_TTL:
        return c["messages"]
    try:
        if platform == "qq":
            msgs = _fetch_qq(chat_name, minutes)
        elif platform == "wechat":
            msgs = _fetch_wechat(chat_name, minutes)
        else:
            msgs = []
    except Exception as e:
        print("[db_eye] 拉取失败(%s/%s): %s" % (platform, chat_name, e), file=sys.stderr)
        msgs = []
    _CACHE[key] = {"ts": now, "messages": msgs}
    return msgs


def _core(s):
    """取会话名核心：去掉数字/符号/空格后的汉字字母串"""
    import re as _re
    return _re.sub(r'[^\u4e00-\u9fa5A-Za-z]+', '', str(s or ''))


def _qq_session_match(chat_name, session):
    """QQ 会话模糊匹配：OCR 顶栏名（如 汉唐-李四13900000000）对 DB 长会话名
    （如 Hightop-李四-13900000000（汉唐-李四 13900000000）-1000000000）
    规则：5位以上数字段命中，或汉字字母核心(>=2字符)互相包含"""
    import re as _re
    chat_name, session = str(chat_name or ''), str(session or '')
    if not chat_name or not session:
        return False
    if chat_name == session:
        return True
    for d in _re.findall(r'\d{5,}', chat_name):
        if d in session:
            return True
    cn, sn = _core(chat_name), _core(session)
    return len(cn) >= 2 and (cn in sn or sn in cn)


def _fetch_qq(chat_name, minutes):
    now = time.time()
    cutoff = now - minutes * 60
    result = []
    # 合并今天 + 昨天（跨午夜窗口），TTL 内直接读缓存文件
    days = [datetime.date.today(), datetime.date.today() - datetime.timedelta(days=1)]
    for day in days:
        ds = day.isoformat()
        out_json = os.path.join(EXPORTS, "messages_%s.json" % ds)
        mtime = os.path.getmtime(out_json) if os.path.exists(out_json) else 0
        if time.time() - mtime > EXPORT_TTL:
            r = subprocess.run([sys.executable, os.path.join(SKILL_SCRIPTS, "step2_export_chl.py"), ds],
                               capture_output=True, text=True, timeout=600, cwd=SKILL_SCRIPTS,
                               creationflags=0x08000000 if os.name == "nt" else 0)  # CREATE_NO_WINDOW，防弹黑框
            if r.returncode != 0:
                print("[db_eye] QQ 导出失败(%s): %s" % (ds, (r.stderr or r.stdout)[-300:]), file=sys.stderr)
        if not os.path.exists(out_json):
            continue
        with open(out_json, encoding="utf-8") as f:
            data = json.load(f)
        for m in data.get("messages", []):
            if not _qq_session_match(chat_name, m.get("_session")):
                continue
            t = str(m.get("msgTime") or "")
            try:
                ts = datetime.datetime.strptime(t[:19], "%Y-%m-%d %H:%M:%S").timestamp()
            except Exception:
                continue
            if ts < cutoff:
                continue
            images = [p for p in (m.get("images") or []) if p]
            text = (m.get("text") or "").strip()
            is_out = (m.get("senderName") == "我")
            ftype = "text" if text else ("image" if images else "file")
            result.append({
                "ts": t, "sender": m.get("senderName"),
                "direction": "out" if is_out else "in",
                "type": ftype, "text": text,
                "files": [p if os.path.isabs(p) else os.path.join(EXPORTS, p) for p in images],
            })
    # 去重（今天/昨天文件可能重叠）并排序
    seen, uniq = set(), []
    for m in result:
        k = (m["ts"], m["text"], tuple(m["files"]))
        if k not in seen:
            seen.add(k)
            uniq.append(m)
    uniq.sort(key=lambda x: x["ts"])
    return uniq


def _fetch_wechat(chat_name, minutes):
    py = WX_VENV_PY if os.path.isfile(WX_VENV_PY) else sys.executable
    db_dir = _find_wx_db_dir()
    if not db_dir:
        print("[db_eye] 未找到微信 db_storage", file=sys.stderr)
        return []
    out_root = os.path.join(os.path.expanduser("~"), "Documents", "db-eye-wx")
    os.makedirs(out_root, exist_ok=True)
    r = subprocess.run(
        [py, "-B", os.path.abspath(WX_EXPORTER),
         "--db-dir", db_dir, "--chat", chat_name,
         "--minutes", str(int(max(minutes, 10))),
         "--output-root", out_root],
        capture_output=True, text=True, timeout=300,
        creationflags=0x08000000 if os.name == "nt" else 0)  # CREATE_NO_WINDOW，防弹黑框
    if r.returncode != 0:
        print("[db_eye] 微信导出失败: %s" % (r.stderr or r.stdout)[-500:], file=sys.stderr)
        return []
    # 找最新的 聊天记录.json
    hits = glob.glob(os.path.join(out_root, "**", "聊天记录.json"), recursive=True)
    if not hits:
        return []
    latest = max(hits, key=os.path.getmtime)
    with open(latest, encoding="utf-8") as f:
        data = json.load(f)
    cutoff = time.time() - minutes * 60
    result = []
    for m in data.get("messages", []):
        t = str(m.get("time") or "")
        try:
            ts = datetime.datetime.strptime(t[:19], "%Y-%m-%d %H:%M:%S").timestamp()
        except Exception:
            try:
                ts = float(m.get("timestamp") or 0)
            except Exception:
                continue
        if ts < cutoff:
            continue
        mtype = str(m.get("type") or "text")
        content = str(m.get("content") or "")
        is_out = (str(m.get("sender") or "") in ("我", "self", "isMe:true"))
        result.append({
            "ts": t, "sender": m.get("sender"), "direction": "out" if is_out else "in",
            "type": mtype, "text": content, "files": [],
        })
    result.sort(key=lambda x: x["ts"])
    return result


def render_context(msgs, max_chars=2500):
    """把结构化消息压成给 AI 的上下文块"""
    if not msgs:
        return ""
    lines = []
    for m in msgs[-20:]:
        arrow = "我方" if m.get("direction") == "out" else "对方"
        body = (m.get("text") or "").strip()
        if m.get("files"):
            body = (body + " " if body else "") + " ".join("[文件/图片: %s]" % os.path.basename(p) for p in m["files"])
        if not body:
            body = "[%s]" % m.get("type", "msg")
        lines.append("%s %s: %s" % (m.get("ts", "")[11:16], arrow, body[:200]))
    return "\n".join(lines)[-max_chars:]


if __name__ == "__main__":
    # 自测: python db_eye.py qq 我的手机 60
    plat, chat = sys.argv[1], sys.argv[2]
    mins = int(sys.argv[3]) if len(sys.argv) > 3 else 60
    ms = fetch(plat, chat, mins)
    print("共 %d 条:" % len(ms))
    for m in ms:
        print("  %s %s [%s] %s %s" % (m["ts"][11:16], m["sender"], m["direction"], m["type"], (m["text"] or "")[:50]))
    print("--- 上下文块 ---")
    print(render_context(ms))

