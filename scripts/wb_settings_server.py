# -*- coding: utf-8 -*-
"""
微信/QQ 自动客服 · 设置面板本地数据服务（Tauri 网页前端后端）

只用标准库 http.server，只监听 127.0.0.1。同时提供：
  - /api/*  JSON 接口（账号 / 运行状态 / 联系人 / 模型 / 语音模型 / 配置读写）
  - 静态文件：settings_app/frontend/（Mirra 风格网页）

设计与 wb_settings.py（tkinter 版）口径一致：联系人读本地缓存
contacts_cache_<acct>.json，飞书列取行内 feishu，缺失时用
feishu_contact_map.json（by_id/by_name）补，对应不上留空。
"""
import argparse
import hashlib
import json
import mimetypes
import os
import re
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(BASE_DIR)
FRONTEND_DIR = os.path.join(ROOT_DIR, "settings_app", "frontend")

WECHAT_CFG = os.path.join(BASE_DIR, "wechat_config.json")
QQ_CFG = os.path.join(BASE_DIR, "qq_config.json")
WAKE_CFG = os.path.join(BASE_DIR, "wake_config.json")
WL_WORK = os.path.join(BASE_DIR, "whitelist_work_ids.json")
WL_QQ = os.path.join(BASE_DIR, "whitelist_qq.json")
AVATAR_DIR = os.path.join(BASE_DIR, "avatar_cache")
MODELS_ROOT = os.path.join(ROOT_DIR, "models")
NO_WINDOW = 0x08000000

# 面板只展示好友与群；机器人/系统/通讯录条目（联系人）不在面板显示
CONTACT_KINDS = ("好友", "群")

sys.path.insert(0, BASE_DIR)
import wb_accounts  # noqa: E402
from wb_ai_core import llm_providers as ai_providers  # noqa: E402
from wb_ai_core import router as ai_router  # noqa: E402
from wb_ai_core import channel_base as ai_channel_base  # noqa: E402
from wb_ai_core import persona as ai_persona  # noqa: E402
from wb_ai_core import session_store as ai_sessions  # noqa: E402
from wb_ai_core import scheduler as ai_scheduler  # noqa: E402
from wb_ai_core import backup as ai_backup  # noqa: E402
from wb_ai_core import voice_providers as ai_voice  # noqa: E402
from wb_ai_core.channels import CHANNEL_CLASSES  # noqa: E402


# ---------- 通用 ----------
def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default if default is not None else {}


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _tcp_ok(host, port, timeout=1.2):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


def resolve_cli():
    cli = (load_json(WAKE_CFG, {}).get("lark_cli") or "").strip()
    return cli or "lark-cli"


def running_components():
    import psutil
    found = set()
    try:
        for p in psutil.process_iter(["name", "cmdline"]):
            try:
                n = (p.info.get("name") or "").lower()
                if n not in ("python.exe", "pythonw.exe"):
                    continue
                cmd = " ".join(p.info.get("cmdline") or [])
            except Exception:
                continue
            for label, script, extra in current_components():
                if script in cmd and (extra is None or extra in cmd):
                    found.add(label)
    except Exception:
        pass
    return found


def current_components():
    try:
        return wb_accounts.expected_components()
    except Exception:
        return [("转发器", "wx_wake_forwarder", None)]


def scan_accounts():
    return wb_accounts.scan_accounts()


def bridge_defaults(platform, port=None):
    if port is None:
        port = 18912 if platform == "qq" else 18911
    return {"api_key": "workbuddy", "api_base": "http://127.0.0.1:%d/v1" % port,
            "model": "workbuddy", "temperature": 0.7}


def list_models(root):
    out = []
    if not os.path.isdir(root):
        return out
    for name in sorted(os.listdir(root)):
        d = os.path.join(root, name)
        if not os.path.isdir(d):
            continue
        total = 0
        for fn in os.listdir(d):
            fp = os.path.join(d, fn)
            if os.path.isfile(fp):
                total += os.path.getsize(fp)
        ready = os.path.isfile(os.path.join(d, "model.int8.onnx")) and \
            os.path.isfile(os.path.join(d, "tokens.txt"))
        out.append({"name": name, "size": total, "ready": ready})
    return out


def run_channel_tests():
    lines = []
    cli = resolve_cli()
    try:
        out = subprocess.run([cli, "--version"], capture_output=True, text=True,
                             timeout=15, creationflags=NO_WINDOW)
        ver = (out.stdout or out.stderr or "").strip().splitlines()[:1]
        lines.append("[lark-cli] OK  %s" % (ver[0] if ver else "已安装"))
    except Exception as e:
        lines.append("[lark-cli] 失败: %s" % e)

    for a in scan_accounts():
        ok = _tcp_ok("127.0.0.1", a["port"])
        lines.append("[%s 桥接 %s] %s" % (a["label"], a["port"],
                     "OK 端口连通" if ok else "不通（引擎未起或桥接未监听）"))

    found = running_components()
    for label, _, _ in current_components():
        lines.append("[组件] %s：%s" % (label, "运行中" if label in found else "未运行"))
    return lines


# ---------- 联系人 ----------
def contact_cache_path(acct_id):
    return os.path.join(BASE_DIR, "contacts_cache_%s.json" % acct_id)


def feishu_map():
    mp = load_json(os.path.join(BASE_DIR, "feishu_contact_map.json"), {})
    if not isinstance(mp, dict):
        return {}, {}
    return mp.get("by_id") or {}, mp.get("by_name") or {}


def contact_rows(acct_id):
    cache = load_json(contact_cache_path(acct_id), {})
    rows = cache.get("rows") or []
    by_id, by_name = feishu_map()
    out = []
    for r in rows:
        r = dict(r)
        fs = (r.get("feishu") or "").strip()
        if not fs:
            fs = (by_id.get(str(r.get("id") or "").strip())
                  or by_name.get((r.get("display") or "").strip()) or "").strip()
        r["feishu"] = fs
        out.append(r)
    return out, cache.get("ts")


def contacts_payload(acct_id, kind="好友", q=""):
    rows, ts = contact_rows(acct_id)
    wl = wl_names(acct_id)
    counts = {}
    for r in rows:
        k = r.get("kind") or "好友"
        counts[k] = counts.get(k, 0) + 1
    want = kind or "好友"
    ql = (q or "").strip().lower()
    out = []
    for r in sorted((x for x in rows if (x.get("kind") or "好友") == want),
                    key=lambda x: (x.get("display") or "").lower()):
        disp = (r.get("display") or "").replace("\t", " ").replace("\r", " ").replace("\n", " ").strip()
        rid = str(r.get("id") or "")
        if ql and ql not in disp.lower() and ql not in rid.lower():
            continue
        in_wl = disp in wl or rid in wl or str(r.get("qq", "")) in wl
        out.append({
            "id": rid,
            "display": disp,
            "feishu": (r.get("feishu") or "").replace("\t", " ").replace("\r", " ").replace("\n", " ").strip(),
            "kind": r.get("kind") or "好友",
            "remark": r.get("remark", ""),
            "nickname": r.get("nickname", ""),
            "qq": r.get("qq", ""),
            "avatar": r.get("avatar", ""),
            "whitelist": in_wl,
        })
    total = sum(counts.get(k, 0) for k in CONTACT_KINDS)
    stat = " ".join("%s %d" % (k, counts[k]) for k in CONTACT_KINDS if k in counts)
    hint = "全量 %d 条（%s）" % (total, stat) if rows else "暂无联系人，点「刷新通讯录」读取本地库"
    return {"rows": out, "hint": hint, "counts": counts, "kinds": list(CONTACT_KINDS),
            "ts": ts, "total": total}


def wl_names(acct_id):
    acct = next((a for a in scan_accounts() if a["id"] == acct_id), None)
    if not acct:
        return set()
    cfg = acct["cfg"]
    return set(str(w).strip() for w in (cfg.get("whitelist") or []))


# ---------- 刷新后台任务（读本地库 + 飞书对应）----------
_REFRESH = {}
_REFRESH_LOCK = threading.Lock()


def _refresh_key(acct_id):
    return acct_id


def contacts_refresh_start(acct_id):
    with _REFRESH_LOCK:
        st = _REFRESH.get(acct_id)
        if st and st.get("running"):
            return {"ok": True, "running": True, "hint": st.get("hint", "")}
        _REFRESH[acct_id] = {"running": True, "hint": "正在读取本地数据库…",
                             "done": False, "hit": None, "total": None}
    threading.Thread(target=_refresh_worker, args=(acct_id,), daemon=True).start()
    return {"ok": True, "running": True}


def _set_refresh(acct_id, **kw):
    with _REFRESH_LOCK:
        st = _REFRESH.setdefault(acct_id, {})
        st.update(kw)


def _refresh_worker(acct_id):
    acct = next((a for a in scan_accounts() if a["id"] == acct_id), None)
    if not acct:
        _set_refresh(acct_id, running=False, done=True, hint="账号不存在")
        return
    rows = []
    err = ""
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        dbc = acct["cfg"].get("db_read") or {}
        db_dir = dbc.get("db_dir") or ""
        if acct["platform"] == "wechat":
            p = subprocess.run([sys.executable, os.path.join(BASE_DIR, "wx_resolve_ids.py"), db_dir],
                               capture_output=True, text=True, timeout=180,
                               encoding="utf-8", errors="replace", env=env,
                               creationflags=NO_WINDOW)
            for ln in (p.stdout or "").splitlines():
                if "\t备注=" not in ln:
                    continue
                parts = ln.split("\t")
                un = parts[0].strip()
                kv = dict(x.split("=", 1) for x in parts[1:] if "=" in x)
                remark, nick, alias = kv.get("备注", ""), kv.get("昵称", ""), kv.get("微信号", "")
                kind = kv.get("类型") or ("群" if un.endswith("@chatroom") else "好友")
                rows.append({"id": un, "remark": remark, "nickname": nick,
                             "alias": alias, "display": remark or nick or alias or un,
                             "kind": kind, "avatar": kv.get("头像", "")})
        else:
            p = subprocess.run([sys.executable, os.path.join(BASE_DIR, "wb_contacts_qq.py"),
                                db_dir, str(dbc.get("uin") or "")],
                               capture_output=True, text=True, timeout=180,
                               encoding="utf-8", errors="replace", env=env,
                               creationflags=NO_WINDOW)
            line = next((l for l in (p.stdout or "").splitlines() if l.startswith("JSON:")), "")
            data = json.loads(line[5:]) if line else {}
            for c in data.get("contacts", []):
                rows.append({"id": c.get("qq") or c.get("uid"), "remark": c.get("remark", ""),
                             "nickname": c.get("nickname", ""), "alias": "",
                             "display": c.get("name") or c.get("remark") or c.get("nickname") or c.get("qq", ""),
                             "qq": c.get("qq", ""), "kind": "好友", "avatar": c.get("avatar", "")})
            for g in data.get("groups", []):
                rows.append({"id": g.get("number") or g.get("key", ""), "remark": "",
                             "nickname": g.get("name", ""), "alias": "",
                             "display": g.get("name") or g.get("number", ""),
                             "qq": g.get("number", ""), "kind": "群", "avatar": g.get("avatar", "")})
        if not rows:
            err = (p.stderr or p.stdout or "无输出")[:120]
    except Exception as e:
        err = str(e)[:120]

    if rows:
        save_json(contact_cache_path(acct_id), {"ts": time.time(), "rows": rows})
        _set_refresh(acct_id, hint="正在自动对应飞书联系人…（后台搜索，需几分钟）")
        hit, total = feishu_match(rows, acct_id)
        _set_refresh(acct_id, running=False, done=True, hit=hit, total=total,
                     hint="全量 %d 条 ｜ 飞书对应 %d/%d" % (len(rows), hit, total))
    else:
        _set_refresh(acct_id, running=False, done=True,
                     hint="读库失败（%s），保留缓存" % (err or "需微信/QQ 在线"))


def feishu_match(rows, acct_id):
    """lark-cli 批量搜飞书联系人，唯一匹配写入行 feishu 并回写缓存+全局映射。
    口径与 wb_settings._feishu_match 一致（2026-12-19）。"""
    targets = [r for r in rows if (r.get("kind") or "") in ("好友", "联系人")]
    if not targets:
        return 0, 0
    row_qs = {}
    queries = []

    def _add(q, qs):
        q = (q or "").strip()
        if q and "," not in q and q not in qs:
            qs.append(q)

    for r in targets:
        qs = []
        for n in (r.get("display"), r.get("remark"), r.get("nickname")):
            n = (n or "").strip()
            if not n:
                continue
            if len(n) <= 16 and re.search(r"[A-Za-z]", n):
                _add(n, qs)
            for tok in re.findall(r"[一-龥]{2,8}", n):
                _add(tok, qs)
                if 4 <= len(tok) <= 8:
                    _add(tok[-2:], qs)
                    _add(tok[-3:], qs)
        qs = qs[:8]
        row_qs[id(r)] = qs
        for q in qs:
            if q not in queries:
                queries.append(q)

    cli = resolve_cli()
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    q2names = {}
    for i in range(0, len(queries), 20):
        batch = queries[i:i + 20]
        users = None
        for _attempt in range(3):
            try:
                p = subprocess.run(
                    [cli, "contact", "+search-user", "--queries", ",".join(batch),
                     "--as", "user", "--format", "json"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=60, env=env, creationflags=NO_WINDOW)
                txt = (p.stdout or "").strip()
                if "{" in txt:
                    data = json.loads(txt[txt.find("{"):])
                    users = ((data or {}).get("data") or {}).get("users") or []
            except Exception:
                users = None
            if users is not None:
                break
            time.sleep(70)
        if users is None:
            continue
        for u in users:
            nm = str(u.get("localized_name") or "").strip()
            mq = str(u.get("matched_query") or "").strip()
            if not nm:
                continue
            if mq:
                q2names.setdefault(mq, set()).add(nm)
            elif len(batch) == 1:
                q2names.setdefault(batch[0], set()).add(nm)
        if i + 20 < len(queries):
            time.sleep(12)

    for r in targets:
        names = set()
        for q in row_qs.get(id(r), []):
            names |= q2names.get(q, set())
        if not names:
            continue
        fields = [x for x in ((r.get("display") or "").strip(),
                              (r.get("remark") or "").strip(),
                              (r.get("nickname") or "").strip()) if x]
        cands = []
        for n in names:
            if n in fields:
                cands.append((0, -len(n), n))
            elif any(n in f for f in fields):
                cands.append((1, -len(n), n))
            elif any(len(n) - len(t) <= 2 and t in n
                     for f in fields
                     for t in re.findall(r"[一-龥]{2,}", f)):
                cands.append((2, -len(n), n))
        if not cands:
            continue
        cands.sort()
        top = [c for c in cands if c[:2] == cands[0][:2]]
        if len({c[2] for c in top}) == 1:
            r["feishu"] = top[0][2]
    try:
        save_json(contact_cache_path(acct_id), {"ts": time.time(), "rows": rows})
    except Exception:
        pass
    feishu_save_map(rows)
    return sum(1 for r in targets if r.get("feishu")), len(targets)


def feishu_save_map(rows):
    path = os.path.join(BASE_DIR, "feishu_contact_map.json")
    mp = load_json(path, {})
    if not isinstance(mp, dict):
        mp = {}
    by_id = mp.setdefault("by_id", {})
    by_name = mp.setdefault("by_name", {})
    for r in rows:
        if (r.get("kind") or "") not in ("好友", "联系人"):
            continue
        fs = (r.get("feishu") or "").strip()
        for key, bucket in ((str(r.get("id") or "").strip(), by_id),
                            ((r.get("display") or "").strip(), by_name)):
            if not key:
                continue
            if fs:
                bucket[key] = fs
            else:
                bucket.pop(key, None)
    mp["ts"] = time.time()
    save_json(path, mp)


def contacts_refresh_status(acct_id):
    with _REFRESH_LOCK:
        st = dict(_REFRESH.get(acct_id) or {})
    return st or {"running": False, "done": True, "hint": ""}


# ---------- 白名单 ----------
def whitelist_apply(acct_id, action, row):
    acct = next((a for a in scan_accounts() if a["id"] == acct_id), None)
    if not acct:
        return {"ok": False, "error": "账号不存在"}
    if (row.get("kind") or "") == "群":
        return {"ok": False, "error": "群不支持白名单操作"}
    cfg_path = acct["path"]
    cfg = load_json(cfg_path, {})
    wl = cfg.setdefault("whitelist", [])
    disp = row.get("display") or ""
    variants = [disp, row.get("remark"), row.get("nickname"),
                str(row.get("id")), str(row.get("qq", ""))]
    variants = [v for v in variants if v]
    if action == "add":
        for v in variants[:1] + ([row.get("qq")] if row.get("qq") else []):
            if v and v not in wl:
                wl.append(v)
        if acct["platform"] == "wechat" and acct_id == "wechat_config_work.json":
            data = load_json(WL_WORK, {})
            lst = data.setdefault("contacts", [])
            if not any(c.get("wxid") == row.get("id") for c in lst):
                lst.append({"wechat_id": row.get("alias") or row.get("id"),
                            "wxid": row.get("id"), "remark": row.get("remark", ""),
                            "nickname": row.get("nickname", ""), "display": disp})
                save_json(WL_WORK, data)
    else:
        for v in variants:
            while v in wl:
                wl.remove(v)
        if acct["platform"] == "wechat" and acct_id == "wechat_config_work.json":
            data = load_json(WL_WORK, {})
            lst = [c for c in data.get("contacts", []) if c.get("wxid") != row.get("id")]
            data["contacts"] = lst
            save_json(WL_WORK, data)
    save_json(cfg_path, cfg)
    return {"ok": True, "whitelist": wl}


# ---------- 模型 ----------
def models_payload(acct_id):
    acct = next((a for a in scan_accounts() if a["id"] == acct_id), None)
    if not acct:
        acct = scan_accounts()[0] if scan_accounts() else None
    cfg = acct["cfg"] if acct else {}
    oa = cfg.get("openai_api") or {}
    return {
        "provider": cfg.get("ai_provider") or "bridge",
        "api_base": oa.get("api_base", ""),
        "api_key": oa.get("api_key", ""),
        "model": oa.get("model", ""),
        "vision_model": oa.get("vision_model", ""),
    }


def model_test(acct_id, vision):
    acct = next((a for a in scan_accounts() if a["id"] == acct_id), None)
    cfg = acct["cfg"] if acct else {}
    oa = cfg.get("openai_api") or {}
    base = (oa.get("api_base") or "").rstrip("/")
    key = oa.get("api_key") or ""
    model = (oa.get("vision_model") if vision else oa.get("model")) or oa.get("model") or ""
    t0 = time.time()
    try:
        import requests
        if "127.0.0.1:1891" in base:
            r = requests.get(base.replace("/v1", "") + "/", timeout=8)
            ok = r.status_code == 200
            msg = "桥接在线（回复由值守 Agent 写回）" if ok else "桥接无响应"
        else:
            r = requests.post(base + "/chat/completions",
                              headers={"Authorization": "Bearer " + key},
                              json={"model": model, "messages": [{"role": "user", "content": "ping"}]},
                              timeout=20)
            ok = r.status_code == 200
            msg = "连接测试成功" if ok else ("连接测试失败 HTTP %s" % r.status_code)
    except Exception as e:
        ok, msg = False, "连接测试失败：%s" % str(e)[:100]
    ms = int((time.time() - t0) * 1000)
    return {"ok": ok, "msg": msg, "ms": ms}


def models_save(acct_id, provider, oa):
    acct = next((a for a in scan_accounts() if a["id"] == acct_id), None)
    if not acct:
        return {"ok": False, "error": "账号不存在"}
    cfg = load_json(acct["path"], {})
    cfg["ai_provider"] = provider
    if provider == "custom":
        cfg["openai_api_custom"] = dict(oa)
        cfg["openai_api"] = dict(oa)
    else:
        cfg["openai_api"] = bridge_defaults(acct["platform"], acct.get("port"))
    save_json(acct["path"], cfg)
    return {"ok": True}


# ---------- AI 能力（多提供方 LLM/LLMOps + 路由链） ----------
def ai_payload():
    cfg = ai_router.load_config()
    return {
        "providers": cfg.get("providers") or [],
        "routes": cfg.get("routes") or {},
        "default_route": cfg.get("default_route") or [],
        "presets": ai_providers.PRESETS,
        "accounts": [{"id": a["id"], "label": a["label"], "prefix": a["prefix"] or ""}
                     for a in scan_accounts()],
    }


def ai_save(payload):
    cfg = ai_router.load_config()
    cfg["providers"] = payload.get("providers") or []
    cfg["routes"] = payload.get("routes") or {}
    cfg["default_route"] = payload.get("default_route") or []
    ai_router.save_config(cfg)
    return {"ok": True}


def ai_provider_test(pcfg):
    return ai_providers.test_provider(pcfg or {})


# ---------- 渠道管理（企微客服备用渠道） ----------
CHANNELS_STATUS_PATH = os.path.join(BASE_DIR, "wb_channels_status.json")


def channels_payload():
    try:
        with open(CHANNELS_STATUS_PATH, encoding="utf-8") as f:
            status = json.load(f).get("channels") or {}
    except Exception:
        status = {}
    cfg = ai_channel_base.load_channels_config(force=True)
    out = []
    for name, cls in CHANNEL_CLASSES.items():
        c = (cfg.get("channels") or {}).get(name) or {}
        st = status.get(name) or {}
        out.append({
            "name": name,
            "label": c.get("label") or cls.label,
            "enabled": bool(c.get("enabled")),
            "inbound": bool(cls.supports_inbound),
            "outbound": bool(cls.supports_outbound),
            "fields": {k: v for k, v in c.items() if k not in ("enabled", "label")},
            "running": bool(st.get("running")),
            "last_msg": st.get("last_msg") or 0,
            "in": st.get("in") or 0,
            "out": st.get("out") or 0,
            "error": st.get("error") or "",
            "health_ok": bool(st.get("health_ok")),
            "health": st.get("health") or "",
        })
    return {"channels": out, "hub_running": bool(status)}


def channels_save(payload):
    cfg = ai_channel_base.load_channels_config(force=True)
    name = str(payload.get("name") or "")
    if name not in CHANNEL_CLASSES:
        return {"ok": False, "msg": "未知渠道 %s" % name}
    cur = dict((cfg.get("channels") or {}).get(name) or {})
    cur.update(payload.get("fields") or {})
    if "enabled" in payload:
        cur["enabled"] = bool(payload.get("enabled"))
    cfg["channels"][name] = cur
    ai_channel_base.save_channels_config(cfg)
    return {"ok": True, "msg": "已保存，渠道中枢热更新即时生效"}


def channels_test(payload):
    name = str(payload.get("name") or "")
    cls = CHANNEL_CLASSES.get(name)
    if not cls:
        return {"ok": False, "msg": "未知渠道 %s" % name}
    fields = dict(payload.get("fields") or {})
    try:
        ok, detail = cls(fields).health()
        return {"ok": bool(ok), "msg": detail}
    except Exception as e:
        return {"ok": False, "msg": str(e)[:160]}


# ---------- 多轮会话 / 人设库 ----------
def sessions_payload(detail=""):
    """会话列表；detail 传 session_id 时附带该会话最近历史。"""
    out = {"list": ai_sessions.list_sessions(50), "stats": ai_sessions.stats(), "history": []}
    if detail:
        out["history"] = ai_sessions.history(detail, limit=40)
        out["detail"] = detail
    return out


def sessions_clear(payload):
    sid = str(payload.get("session_id") or "").strip()
    n = ai_sessions.clear(sid or None)
    return {"ok": True, "msg": "已清空 %d 条" % n}


def personas_payload():
    cfg = ai_persona.load_personas(force=True)
    return {"personas": cfg.get("personas") or [],
            "bindings": cfg.get("bindings") or {},
            "default": cfg.get("default") or "",
            "session_keys": [s["session_id"] for s in ai_sessions.list_sessions(20)]}


def personas_save(payload):
    """整包保存：personas 列表 + bindings 绑定 + default。id 冲突/空的拦下。"""
    personas = []
    seen = set()
    for p in payload.get("personas") or []:
        if not isinstance(p, dict):
            continue
        pid = str(p.get("id") or "").strip()
        if not pid or pid in seen:
            continue
        seen.add(pid)
        personas.append({"id": pid,
                         "label": str(p.get("label") or pid),
                         "system": str(p.get("system") or "")})
    bindings = {}
    for k, v in (payload.get("bindings") or {}).items():
        k = str(k or "").strip()
        if k and str(v or "").strip() in seen:
            bindings[k] = str(v).strip()
    default = str(payload.get("default") or "").strip()
    if default and default not in seen:
        default = ""
    ai_persona.save_personas({"personas": personas, "bindings": bindings, "default": default})
    return {"ok": True, "msg": "人设库已保存"}


def personas_delete(payload):
    pid = str(payload.get("id") or "").strip()
    cfg = ai_persona.load_personas(force=True)
    personas = [p for p in (cfg.get("personas") or []) if str(p.get("id") or "") != pid]
    bindings = {k: v for k, v in (cfg.get("bindings") or {}).items() if str(v or "") != pid}
    default = "" if cfg.get("default") == pid else (cfg.get("default") or "")
    ai_persona.save_personas({"personas": personas, "bindings": bindings, "default": default})
    return {"ok": True, "msg": "已删除"}


# ---------- 定时任务 ----------
def jobs_payload():
    return {"jobs": ai_scheduler.load_jobs(force=True).get("jobs") or [],
            "channels": [{"name": n, "label": c.label} for n, c in CHANNEL_CLASSES.items()]}


def jobs_save(payload):
    jobs = []
    seen = set()
    for j in payload.get("jobs") or []:
        if not isinstance(j, dict):
            continue
        jid = str(j.get("id") or "").strip()
        if not jid or jid in seen:
            continue
        seen.add(jid)
        jobs.append({"id": jid,
                     "label": str(j.get("label") or jid),
                     "cron": str(j.get("cron") or "").strip(),
                     "enabled": bool(j.get("enabled")),
                     "channel": str(j.get("channel") or "").strip(),
                     "contact": str(j.get("contact") or "").strip(),
                     "text": str(j.get("text") or ""),
                     "last_run": float(j.get("last_run") or 0)})
    ai_scheduler.save_jobs({"jobs": jobs})
    return {"ok": True, "msg": "定时任务已保存（渠道中枢热更新）"}


def jobs_delete(payload):
    jid = str(payload.get("id") or "").strip()
    cfg = ai_scheduler.load_jobs(force=True)
    cfg["jobs"] = [j for j in (cfg.get("jobs") or []) if str(j.get("id")) != jid]
    ai_scheduler.save_jobs(cfg)
    return {"ok": True, "msg": "已删除"}


def jobs_run(payload):
    """立即执行一次（测试用，不等 cron）：直接用渠道适配器外发。"""
    jid = str(payload.get("id") or "").strip()
    job = next((j for j in ai_scheduler.load_jobs(force=True).get("jobs") or []
                if str(j.get("id")) == jid), None)
    if not job:
        return {"ok": False, "msg": "任务不存在"}
    cls = CHANNEL_CLASSES.get(str(job.get("channel") or ""))
    if not cls:
        return {"ok": False, "msg": "渠道不存在：%s" % job.get("channel")}
    ccfg = dict((ai_channel_base.load_channels_config().get("channels") or {})
                .get(job.get("channel")) or {})
    ccfg["enabled"] = True  # 手动执行按启用实例化（与连接测试同口径）
    try:
        ok = cls(ccfg).send(str(job.get("contact") or ""), str(job.get("text") or ""))
        return {"ok": bool(ok), "msg": "已发送" if ok else "外发失败（看渠道配置与网络）"}
    except Exception as e:
        return {"ok": False, "msg": str(e)[:160]}


# ---------- 配置备份 / 语音占位 ----------
def backup_payload():
    return {"list": ai_backup.list_backups()}


def backup_create():
    ok, msg = ai_backup.create_backup()
    return {"ok": ok, "msg": msg}


def backup_restore(payload):
    ok, msg = ai_backup.restore_backup(payload.get("name") or "")
    return {"ok": ok, "msg": msg}


def backup_delete(payload):
    ok, msg = ai_backup.delete_backup(payload.get("name") or "")
    return {"ok": ok, "msg": msg}


def voice_cfg_payload():
    """STT/TTS 选型占位（勿与 /api/voice 的 whisper 模型 voice_payload 混淆）。"""
    return {"stt_presets": ai_voice.STT_PRESETS,
            "tts_presets": ai_voice.TTS_PRESETS,
            "config": ai_voice.load_voice(force=True)}


def voice_save(payload):
    cfg = {"stt": {"type": str((payload.get("stt") or {}).get("type") or "")},
           "tts": {"type": str((payload.get("tts") or {}).get("type") or "")}}
    ai_voice.save_voice(cfg)
    return {"ok": True, "msg": "语音选型已保存（接口占位，实现待接入）"}


def voice_payload():
    return {
        "models": list_models(MODELS_ROOT),
        "models_root": MODELS_ROOT,
    }


def status_payload():
    found = running_components()
    comps = [{"label": c[0], "running": c[0] in found} for c in current_components()]
    return {"components": comps, "ts": time.time()}


def accounts_payload():
    out = []
    for a in scan_accounts():
        out.append({"id": a["id"], "label": a["label"], "platform": a["platform"],
                    "port": a["port"], "prefix": a["prefix"],
                    "monitoring": bool(a["cfg"].get("monitoring_enabled", True))})
    return out


def avatar_path(acct_id, key):
    d = os.path.join(AVATAR_DIR, str(acct_id))
    return os.path.join(d, hashlib.md5(str(key).encode("utf-8")).hexdigest() + ".jpg")


# ---------- 打开所有渠道（一键拉起微信×2 + QQ 聊天窗口） ----------
# 复用 wb_tray.py 纯热键注入逻辑（2026-12-18 铁律：微信拉起只准快捷键，禁 WxShowTray）。
# 热键为 toggle 式：已开窗口再按会被收走，故先判可见；误切时补按一次恢复。
_VK_CTRL, _VK_ALT = 0x11, 0x12
_KEYEVENTF_KEYUP = 0x0002


def _send_hotkey(*vks):
    import ctypes
    user32 = ctypes.windll.user32
    for vk in vks:
        user32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.06)
    for vk in reversed(vks):
        user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)


def _main_window_count(proc_names, titles):
    """统计目标进程可见主窗口数（微信两号各一个主窗口，用于判定拉起进度）。"""
    import ctypes
    import psutil
    user32 = ctypes.windll.user32
    names = set()
    for n in proc_names:
        n = n.lower()
        names.add(n)
        names.add(n + ".exe")
    title_set = set(titles)
    hit = [0]
    proto = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

    def _cb(hwnd, _lp):
        try:
            if user32.IsWindowVisible(hwnd):
                pid = ctypes.c_ulong()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value and psutil.Process(pid.value).name().lower() in names:
                    buf = ctypes.create_unicode_buffer(256)
                    user32.GetWindowTextW(hwnd, buf, 256)
                    if buf.value in title_set:
                        hit[0] += 1
        except Exception:
            pass
        return 1

    user32.EnumWindows(proto(_cb), None)
    return hit[0]


def _wx_visible():
    return _main_window_count(("Weixin", "WeChat"), ("微信", "WeChat"))


def _qq_visible():
    return _main_window_count(("QQ",), ("QQ",)) > 0


def open_all_channels():
    lines = []
    # QQ：Ctrl+Alt+X（0x58），0x5A=Z 未读后备
    if _qq_visible():
        lines.append("[QQ] 窗口已可见，未重复拉起")
    else:
        for vks, hint in (((_VK_CTRL, _VK_ALT, 0x58), "Ctrl+Alt+X"),
                          ((_VK_CTRL, _VK_ALT, 0x5A), "Ctrl+Alt+Z")):
            _send_hotkey(*vks)
            time.sleep(2.0)
            if _qq_visible():
                lines.append("[QQ] 已用 %s 拉起" % hint)
                break
        else:
            lines.append("[QQ] 失败：热键未生效，请手按 Ctrl+Alt+X")
    # 微信两号：各自热键（9=ch_fanqiang，W=longsurvivalnodie），目标两窗全开
    plan = (("ch_fanqiang", (_VK_CTRL, _VK_ALT, 0x39), "Ctrl+Alt+9"),
            ("longsurvivalnodie", (_VK_CTRL, _VK_ALT, 0x57), "Ctrl+Alt+W"))
    for label, vks, hint in plan:
        n = _wx_visible()
        if n >= 2:
            break
        toggled = False
        for _ in range(2):  # 首按可能被吞，补按一次
            _send_hotkey(*vks)
            time.sleep(2.0)
            n2 = _wx_visible()
            if n2 != n:
                toggled = True
                break
        if not toggled:
            lines.append("[微信 %s] 失败：热键未生效，请手按 %s" % (label, hint))
            continue
        if _wx_visible() > n:
            lines.append("[微信 %s] 已拉起" % label)
        else:
            _send_hotkey(*vks)  # toggle 误关了已开窗口，翻回恢复
            time.sleep(1.5)
            lines.append("[微信 %s] 窗口已开（热键误切已用 %s 恢复）" % (label, hint))
    n = _wx_visible()
    if n >= 2:
        lines.append("[微信] 两号窗口均已打开")
    else:
        lines.append("[微信] 仅 %d/2 个窗口可见" % n)
    return {"lines": lines, "wx": n, "qq": _qq_visible()}


# ---------- HTTP 处理 ----------
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        try:
            self._route("GET")
        except Exception as e:
            self._send(500, {"error": str(e)})

    def do_POST(self):
        try:
            self._route("POST")
        except Exception as e:
            self._send(500, {"error": str(e)})

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        raw = self.rfile.read(n)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def _route(self, method):
        u = urlparse(self.path)
        path = unquote(u.path)
        qs = parse_qs(u.query)

        def q(k, d=""):
            return (qs.get(k) or [d])[0]

        if path.startswith("/api/"):
            if method == "GET":
                if path == "/api/accounts":
                    return self._send(200, accounts_payload())
                if path == "/api/status":
                    return self._send(200, status_payload())
                if path == "/api/channel-test":
                    return self._send(200, {"lines": run_channel_tests()})
                if path == "/api/contacts":
                    return self._send(200, contacts_payload(q("account"), q("kind", "好友"), q("q", "")))
                if path == "/api/contacts/refresh-status":
                    return self._send(200, contacts_refresh_status(q("account")))
                if path == "/api/models":
                    return self._send(200, models_payload(q("account")))
                if path == "/api/voice":
                    return self._send(200, voice_payload())
                if path == "/api/ai/providers":
                    return self._send(200, ai_payload())
                if path == "/api/channels":
                    return self._send(200, channels_payload())
                if path == "/api/sessions":
                    return self._send(200, sessions_payload(q("id")))
                if path == "/api/personas":
                    return self._send(200, personas_payload())
                if path == "/api/jobs":
                    return self._send(200, jobs_payload())
                if path == "/api/backup":
                    return self._send(200, backup_payload())
                if path == "/api/voice/providers":
                    return self._send(200, voice_cfg_payload())
                if path == "/api/avatar":
                    key = q("id")
                    fp = avatar_path(q("account"), key)
                    if key and os.path.isfile(fp):
                        with open(fp, "rb") as f:
                            data = f.read()
                        return self._send(200, data, mimetypes.guess_type(fp)[0] or "image/jpeg")
                    return self._send(404, b"", "image/jpeg")
            else:  # POST
                b = self._body()
                if path == "/api/channels/open-all":
                    return self._send(200, open_all_channels())
                if path == "/api/contacts/refresh":
                    return self._send(200, contacts_refresh_start(b.get("account") or q("account")))
                if path == "/api/contacts/whitelist":
                    return self._send(200, whitelist_apply(
                        b.get("account") or q("account"), b.get("action", "add"), b.get("row") or {}))
                if path == "/api/models/test":
                    return self._send(200, model_test(b.get("account") or q("account"),
                                                      bool(b.get("vision"))))
                if path == "/api/models/save":
                    return self._send(200, models_save(b.get("account") or q("account"),
                                                       b.get("provider", "bridge"), b.get("oa") or {}))
                if path == "/api/ai/providers/test":
                    return self._send(200, ai_provider_test(b.get("provider") or {}))
                if path == "/api/ai/providers/save":
                    return self._send(200, ai_save(b))
                if path == "/api/channels/save":
                    return self._send(200, channels_save(b))
                if path == "/api/channels/test":
                    return self._send(200, channels_test(b))
                if path == "/api/sessions/clear":
                    return self._send(200, sessions_clear(b))
                if path == "/api/personas/save":
                    return self._send(200, personas_save(b))
                if path == "/api/personas/delete":
                    return self._send(200, personas_delete(b))
                if path == "/api/jobs/save":
                    return self._send(200, jobs_save(b))
                if path == "/api/jobs/delete":
                    return self._send(200, jobs_delete(b))
                if path == "/api/jobs/run":
                    return self._send(200, jobs_run(b))
                if path == "/api/backup/create":
                    return self._send(200, backup_create())
                if path == "/api/backup/restore":
                    return self._send(200, backup_restore(b))
                if path == "/api/backup/delete":
                    return self._send(200, backup_delete(b))
                if path == "/api/voice/providers/save":
                    return self._send(200, voice_save(b))
            return self._send(404, {"error": "not found"})

        # 静态文件
        return self._static(path)

    def _static(self, path):
        if path in ("/", ""):
            path = "/index.html"
        fp = os.path.normpath(os.path.join(FRONTEND_DIR, path.lstrip("/").replace("/", os.sep)))
        if not fp.startswith(os.path.normpath(FRONTEND_DIR)):
            return self._send(403, {"error": "forbidden"})
        if not os.path.isfile(fp):
            return self._send(404, {"error": "not found"})
        ctype = mimetypes.guess_type(fp)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        with open(fp, "rb") as f:
            data = f.read()
        self._send(200, data, ctype)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _watchdog(parent_pid):
    """父进程（Tauri 壳）退出后自动退出，防止残留 python 服务。"""
    import psutil
    while True:
        try:
            if not psutil.pid_exists(parent_pid):
                os._exit(0)
        except Exception:
            os._exit(0)
        time.sleep(3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--parent-pid", type=int, default=0)
    args = ap.parse_args()
    if args.parent_pid:
        threading.Thread(target=_watchdog, args=(args.parent_pid,), daemon=True).start()
    port = args.port or free_port()
    srv = ThreadingHTTPServer((args.host, port), Handler)
    # 把端口写盘，供 Rust 壳读取
    try:
        with open(os.path.join(BASE_DIR, "_settings_server_port.txt"), "w") as f:
            f.write(str(port))
    except Exception:
        pass
    print("SETTINGS_SERVER_PORT=%d" % port, flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    main()
