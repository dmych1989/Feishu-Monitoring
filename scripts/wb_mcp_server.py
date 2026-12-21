# -*- coding: utf-8 -*-
"""
微信/QQ 自动客服 · MCP 控制服务（stdio JSON-RPC，零第三方依赖）。

让外部 Agent（Codex / WorkBuddy 等）通过 MCP 安全控制多账号监控与全功能：
  账号监控：get_status / list_accounts / set_monitoring / list_contacts /
            whitelist_add / whitelist_remove / send_message
  AI 能力：ai_get_config / ai_save_config / ai_test_provider
  渠道管理：channels_list / channels_save / channels_test
  会话人设：sessions_list / sessions_clear / personas_list /
            personas_save / personas_delete
  定时任务：jobs_list / jobs_save / jobs_delete / jobs_run
  备份语音：backup_list / backup_create / backup_restore / backup_delete /
            voice_get / voice_save

启动：python wb_mcp_server.py   （ stdin 读 JSON-RPC 行，stdout 写响应，日志走 stderr ）
MCP 客户端配置示例：command=python, args=[scripts/wb_mcp_server.py]。
"""
import json
import os
import subprocess
import sys
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)
import wb_accounts  # noqa: E402
import wb_settings_server as srv  # noqa: E402  面板同一套 payload 函数（单源，不重复造轮子）

NO_WINDOW = 0x08000000
PROTOCOL_VERSION = "2024-11-05"


def log(msg):
    sys.stderr.write("[wb-mcp] %s\n" % msg)
    sys.stderr.flush()


def _cfg_path(account_id):
    return os.path.join(BASE_DIR, account_id)


def _find_account(account_id):
    for a in wb_accounts.scan_accounts():
        if a["id"] == account_id:
            return a
    return None


def _spawn_sync():
    # BREAKAWAY：脱离外层作业对象，MCP 服务退出时 sync 不被连带杀掉
    flags = NO_WINDOW | 0x01000000
    try:
        subprocess.Popen([sys.executable, os.path.join(BASE_DIR, "_start_all.py"), "sync"],
                         cwd=BASE_DIR, creationflags=flags, close_fds=True)
    except OSError:
        subprocess.Popen([sys.executable, os.path.join(BASE_DIR, "_start_all.py"), "sync"],
                         cwd=BASE_DIR, creationflags=NO_WINDOW, close_fds=True)


def tool_get_status(args):
    import psutil
    found = set()
    comps = wb_accounts.expected_components()
    for p in psutil.process_iter(["name", "cmdline"]):
        try:
            n = (p.info.get("name") or "").lower()
            if n not in ("python.exe", "pythonw.exe"):
                continue
            cmd = " ".join(p.info.get("cmdline") or [])
        except Exception:
            continue
        for label, script, extra in comps:
            if script in cmd and (extra is None or extra in cmd):
                found.add(label)
    components = [{"name": l, "running": l in found} for l, _, _ in comps]
    accounts = [{"id": a["id"], "label": a["label"], "platform": a["platform"],
                 "monitoring": bool(a["cfg"].get("monitoring_enabled", True)),
                 "port": a["port"], "prefix": a["prefix"]} for a in wb_accounts.scan_accounts()]
    return {"components": components, "accounts": accounts}


def tool_list_accounts(args):
    return {"accounts": [{"id": a["id"], "label": a["label"], "platform": a["platform"],
                          "monitoring": bool(a["cfg"].get("monitoring_enabled", True)),
                          "port": a["port"], "prefix": a["prefix"],
                          "db_dir": (a["cfg"].get("db_read") or {}).get("db_dir") or ""}
                         for a in wb_accounts.scan_accounts()]}


def tool_set_monitoring(args):
    account_id = args.get("account_id")
    enabled = bool(args.get("enabled"))
    a = _find_account(account_id)
    if not a:
        raise ValueError("未知账号: %s" % account_id)
    c = wb_accounts.load_json(a["path"], {})
    if enabled and a["platform"] == "wechat" and not c.get("bind_avatar_exact"):
        r = subprocess.run([sys.executable, os.path.join(BASE_DIR, "wb_bind_avatar.py"), account_id],
                           capture_output=True, text=True, timeout=60, creationflags=NO_WINDOW)
        if r.returncode != 0:
            raise RuntimeError("绑定微信窗口失败: %s" % (r.stdout or r.stderr).strip()[:300])
    c["monitoring_enabled"] = enabled
    wb_accounts.save_json(a["path"], c)
    wb_accounts.assign_slots()
    _spawn_sync()
    return {"account_id": account_id, "label": a["label"], "monitoring": enabled,
            "note": "已触发 sync，进程启停异步完成"}


def tool_list_contacts(args):
    account_id = args.get("account_id")
    a = _find_account(account_id)
    if not a:
        raise ValueError("未知账号: %s" % account_id)
    p = os.path.join(BASE_DIR, "contacts_cache_%s.json" % account_id)
    data = wb_accounts.load_json(p, None)
    if data is None:
        return {"account_id": account_id, "contacts": [], "note": "无缓存，请先在设置面板刷新通讯录"}
    rows = data if isinstance(data, list) else data.get("contacts") or data.get("rows") or []
    return {"account_id": account_id, "count": len(rows), "contacts": rows[:500]}


def _whitelist(args, add):
    account_id = args.get("account_id")
    name = (args.get("name") or "").strip()
    a = _find_account(account_id)
    if not a:
        raise ValueError("未知账号: %s" % account_id)
    if not name:
        raise ValueError("name 不能为空")
    c = wb_accounts.load_json(a["path"], {})
    wl = c.setdefault("whitelist", [])
    if add:
        if name not in wl:
            wl.append(name)
    else:
        wl[:] = [x for x in wl if x != name]
    wb_accounts.save_json(a["path"], c)
    return {"account_id": account_id, "name": name, "whitelist_count": len(wl)}


def tool_whitelist_add(args):
    return _whitelist(args, True)


def tool_whitelist_remove(args):
    return _whitelist(args, False)


def tool_send_message(args):
    account_id = args.get("account_id")
    text = args.get("text") or ""
    a = _find_account(account_id)
    if not a:
        raise ValueError("未知账号: %s" % account_id)
    conn = wb_accounts.load_json(os.path.join(BASE_DIR, "agent", "connection.json"), {})
    token = conn.get("sessionToken") or "workbuddy"
    port = a["port"] or (18912 if a["platform"] == "qq" else 18911)
    body = json.dumps({"model": "workbuddy",
                       "messages": [{"role": "user", "content": text}]}).encode("utf-8")
    req = urllib.request.Request(
        "http://127.0.0.1:%d/v1/chat/completions" % port, data=body,
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token})
    with urllib.request.urlopen(req, timeout=120) as r:
        j = json.loads(r.read().decode("utf-8"))
    reply = ((j.get("choices") or [{}])[0].get("message") or {}).get("content")
    return {"account_id": account_id, "reply": reply}


# ---------- AI 能力 / 渠道 / 会话 / 人设 / 定时 / 备份 / 语音（复用面板 payload 函数） ----------
def tool_ai_get_config(args):
    return srv.ai_payload()


def tool_ai_save_config(args):
    # 增量语义：只覆盖传入的键，未传的保留现状（防止空参清空提供方）
    cfg = srv.ai_router.load_config()
    payload = {"providers": cfg.get("providers") or [],
               "routes": cfg.get("routes") or {},
               "default_route": cfg.get("default_route") or []}
    payload.update({k: v for k, v in args.items()
                    if k in ("providers", "routes", "default_route")})
    return srv.ai_save(payload)


def tool_ai_test_provider(args):
    return srv.ai_provider_test(args.get("provider") or {})


def tool_channels_list(args):
    return srv.channels_payload()


def tool_channels_save(args):
    payload = {"name": args.get("name"), "fields": args.get("fields") or {}}
    if "enabled" in args:  # 未传 enabled 时不改动开关
        payload["enabled"] = args.get("enabled")
    return srv.channels_save(payload)


def tool_channels_test(args):
    return srv.channels_test({"name": args.get("name"), "fields": args.get("fields") or {}})


def tool_sessions_list(args):
    return srv.sessions_payload(str(args.get("session_id") or ""))


def tool_sessions_clear(args):
    # 不传 session_id = 清空全部会话历史（与面板同口径）
    return srv.sessions_clear({"session_id": args.get("session_id") or ""})


def tool_personas_list(args):
    return srv.personas_payload()


def tool_personas_save(args):
    # 增量语义：未传的键保留现状
    cur = srv.ai_persona.load_personas(force=True)
    payload = {"personas": args.get("personas", cur.get("personas") or []),
               "bindings": args.get("bindings", cur.get("bindings") or {}),
               "default": args.get("default", cur.get("default") or "")}
    return srv.personas_save(payload)


def tool_personas_delete(args):
    return srv.personas_delete({"id": args.get("id") or ""})


def tool_jobs_list(args):
    return srv.jobs_payload()


def tool_jobs_save(args):
    # 整包替换任务列表（先 list 再改最后 save，与面板同口径）
    return srv.jobs_save({"jobs": args.get("jobs") or []})


def tool_jobs_delete(args):
    return srv.jobs_delete({"id": args.get("id") or ""})


def tool_jobs_run(args):
    return srv.jobs_run({"id": args.get("id") or ""})


def tool_backup_list(args):
    return srv.backup_payload()


def tool_backup_create(args):
    return srv.backup_create()


def tool_backup_restore(args):
    return srv.backup_restore({"name": args.get("name") or ""})


def tool_backup_delete(args):
    return srv.backup_delete({"name": args.get("name") or ""})


def tool_voice_get(args):
    return srv.voice_cfg_payload()


def tool_voice_save(args):
    # 增量语义：未传的选型保留现状
    cur = srv.ai_voice.load_voice(force=True) or {}
    stt = args.get("stt_type", (cur.get("stt") or {}).get("type") or "")
    tts = args.get("tts_type", (cur.get("tts") or {}).get("type") or "")
    return srv.voice_save({"stt": {"type": stt}, "tts": {"type": tts}})


TOOLS = [
    ("get_status", "查询组件运行状态与各账号监控开关", {}, tool_get_status),
    ("list_accounts", "列出全部微信/QQ 账号及端口/前缀/监控状态", {}, tool_list_accounts),
    ("set_monitoring", "激活或取消某账号监控（可多账号并行）",
     {"account_id": "string", "enabled": "boolean"}, tool_set_monitoring),
    ("list_contacts", "读取某账号联系人缓存", {"account_id": "string"}, tool_list_contacts),
    ("whitelist_add", "把联系人加入某账号白名单",
     {"account_id": "string", "name": "string"}, tool_whitelist_add),
    ("whitelist_remove", "把联系人移出某账号白名单",
     {"account_id": "string", "name": "string"}, tool_whitelist_remove),
    ("send_message", "经桥接向某账号发送消息并取回复",
     {"account_id": "string", "text": "string"}, tool_send_message),
    ("ai_get_config", "查看 AI 提供方、路由链配置与快速添加预设", {}, tool_ai_get_config),
    ("ai_save_config", "保存 AI 提供方/路由链（增量：只覆盖传入的键）",
     {"providers?": "array", "routes?": "object", "default_route?": "array"}, tool_ai_save_config),
    ("ai_test_provider", "测试某个 AI 提供方配置的连通性（provider 为提供方配置对象）",
     {"provider": "object"}, tool_ai_test_provider),
    ("channels_list", "查看渠道（企微客服备用）配置与运行状态", {}, tool_channels_list),
    ("channels_save", "保存某渠道配置（增量：fields 合并，enabled 未传不动）",
     {"name": "string", "fields?": "object", "enabled?": "boolean"}, tool_channels_save),
    ("channels_test", "测试某渠道连接健康",
     {"name": "string", "fields?": "object"}, tool_channels_test),
    ("sessions_list", "查看多轮会话列表与统计（session_id 附带该会话历史）",
     {"session_id?": "string"}, tool_sessions_list),
    ("sessions_clear", "清空会话历史（不传 session_id 清空全部）",
     {"session_id?": "string"}, tool_sessions_clear),
    ("personas_list", "查看人设库、绑定关系与默认人设", {}, tool_personas_list),
    ("personas_save", "保存人设库（增量：未传的键保留现状）",
     {"personas?": "array", "bindings?": "object", "default?": "string"}, tool_personas_save),
    ("personas_delete", "删除人设并解绑",
     {"id": "string"}, tool_personas_delete),
    ("jobs_list", "查看定时任务列表", {}, tool_jobs_list),
    ("jobs_save", "整包保存定时任务列表（jobs 为任务对象数组）",
     {"jobs": "array"}, tool_jobs_save),
    ("jobs_delete", "删除定时任务",
     {"id": "string"}, tool_jobs_delete),
    ("jobs_run", "立即执行一次定时任务（真实外发，慎用）",
     {"id": "string"}, tool_jobs_run),
    ("backup_list", "查看配置备份列表", {}, tool_backup_list),
    ("backup_create", "创建配置备份（密钥自动脱敏）", {}, tool_backup_create),
    ("backup_restore", "从备份还原配置（覆盖当前配置，慎用）",
     {"name": "string"}, tool_backup_restore),
    ("backup_delete", "删除备份",
     {"name": "string"}, tool_backup_delete),
    ("voice_get", "查看语音 STT/TTS 选型与预设", {}, tool_voice_get),
    ("voice_save", "保存语音 STT/TTS 选型（增量：未传的保留现状）",
     {"stt_type?": "string", "tts_type?": "string"}, tool_voice_save),
]
TOOL_MAP = {name: fn for name, _, _, fn in TOOLS}


def _schema(props):
    # key 带 "?" 后缀 = 可选参数（如 "name?"）
    properties, required = {}, []
    for k, v in props.items():
        opt = k.endswith("?")
        key = k[:-1] if opt else k
        properties[key] = {"type": v}
        if not opt:
            required.append(key)
    return {"type": "object", "properties": properties, "required": required}


def handle(msg):
    method = msg.get("method")
    mid = msg.get("id")
    if method == "initialize":
        return {"protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "wb-auto-reply", "version": "1.0.0"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [{"name": n, "description": d, "inputSchema": _schema(p)}
                          for n, d, p, _ in TOOLS]}
    if method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        fn = TOOL_MAP.get(name)
        if not fn:
            return {"content": [{"type": "text", "text": "未知工具: %s" % name}], "isError": True}
        try:
            result = fn(args)
            return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
        except Exception as e:
            log("tool %s error: %s" % (name, e))
            return {"content": [{"type": "text", "text": str(e)}], "isError": True}
    if mid is not None:
        raise ValueError("未知方法: %s" % method)
    return None  # 通知（如 notifications/initialized）无需响应


def main():
    log("MCP 服务启动，等待 stdin JSON-RPC")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception as e:
            log("解析失败: %s" % e)
            continue
        try:
            result = handle(msg)
        except Exception as e:
            if msg.get("id") is not None:
                resp = {"jsonrpc": "2.0", "id": msg["id"],
                        "error": {"code": -32603, "message": str(e)}}
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()
            continue
        if result is None or msg.get("id") is None:
            continue
        resp = {"jsonrpc": "2.0", "id": msg["id"], "result": result}
        sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    log("stdin EOF，MCP 服务退出")


if __name__ == "__main__":
    main()