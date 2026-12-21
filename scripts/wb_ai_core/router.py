# -*- coding: utf-8 -*-
"""AI 回复路由：一次客户消息按「路由链」依序尝试，失败自动回退下一步。

路由链步骤写法：
  - "llm:<id>"     : 调 wb_ai_config.json 里 id 对应的 LLM 提供方

全部步骤失败返回 None，上层（wb_tray 队列）继续走人工回复。
配置文件 scripts/wb_ai_config.json，mtime 缓存热更新，改完不用重启托盘。
"""
import json
import os
import threading

from . import persona
from . import session_store
from .llm_providers import make_provider

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "wb_ai_config.json")

# 默认配置：空路由链 = 全部转人工回复（接 LLM 后再在面板填 llm:<id>）
DEFAULT_CONFIG = {
    "providers": [],
    "routes": {"default": []},
    "default_route": [],
}

_cfg_lock = threading.Lock()
_cfg_cache = {"mtime": 0.0, "data": None}
_prov_lock = threading.Lock()
_providers = {}  # id -> (配置快照, 提供方实例)；实例承载 Dify 多轮 conversation_id

_log_fn = None


def set_logger(fn):
    """由 wb_tray 注入日志函数（router 不反向依赖托盘）。"""
    global _log_fn
    _log_fn = fn


def _log(msg):
    if _log_fn:
        try:
            _log_fn("AI路由: %s" % msg)
        except Exception:
            pass


# ---------- 配置 ----------

def load_config(force=False):
    """读 wb_ai_config.json（mtime 缓存，外部改动自动生效）。"""
    with _cfg_lock:
        try:
            mtime = os.path.getmtime(CONFIG_PATH)
        except OSError:
            mtime = 0.0
        if not force and _cfg_cache["data"] is not None and mtime == _cfg_cache["mtime"]:
            return _cfg_cache["data"]
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:
            raw = {}
        cfg = dict(DEFAULT_CONFIG)
        if isinstance(raw, dict):
            cfg.update(raw)
        if not isinstance(cfg.get("providers"), list):
            cfg["providers"] = []
        if not isinstance(cfg.get("routes"), dict):
            cfg["routes"] = {"default": []}
        if not isinstance(cfg.get("default_route"), list):
            cfg["default_route"] = []
        _cfg_cache["mtime"] = mtime
        _cfg_cache["data"] = cfg
        return cfg


def save_config(cfg):
    """原子写回配置并刷新缓存（提供方实例一并失效）。"""
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)
    with _prov_lock:
        _providers.clear()
    return load_config(force=True)


# ---------- 路由 ----------

def _find_provider(cfg, pid):
    for p in cfg.get("providers") or []:
        if str((p or {}).get("id") or "") == pid:
            return p
    return None


def _get_provider(pcfg):
    """按配置快照缓存实例（配置一变就重建）。"""
    snap = tuple(str(pcfg.get(k) or "") for k in ("type", "api_base", "api_key", "model"))
    with _prov_lock:
        cached = _providers.get(pcfg.get("id"))
        if cached is not None and cached[0] == snap:
            return cached[1]
        prov = make_provider(pcfg)
        _providers[pcfg.get("id")] = (snap, prov)
        return prov


def resolve_steps(cfg, prefix="", account=None):
    """路由键：账号 id（优先）→ 队列前缀映射 → default。"""
    key = "default"
    if account:
        key = str(account.get("id") or "") or "default"
    elif prefix:
        try:
            import wb_accounts
            for a in wb_accounts.scan_accounts():
                if (a.get("prefix") or "") == prefix:
                    key = str(a.get("id") or "") or "default"
                    break
        except Exception:
            pass
    routes = cfg.get("routes") or {}
    steps = routes.get(key) if isinstance(routes, dict) else None
    if not steps:
        steps = cfg.get("default_route") or []
    return [str(s or "").strip() for s in steps if str(s or "").strip()]


def _session_key(req, prefix=""):
    """会话键：渠道消息自带 session_id；引擎队列按 账号:对方 推导；都取不到返回空（单轮）。"""
    req = req or {}
    sid = str(req.get("session_id") or "").strip()
    if sid:
        return sid
    who = str(req.get("account") or "").strip() or str(prefix or "").strip() or "queue"
    peer = str(req.get("peer_id") or req.get("peer_name") or "").strip()
    if not peer:
        return ""
    return "%s:%s" % (who, peer)


def _history_block(hist):
    """最近对话拼成一段文本（飞书智能体是单次调用，上下文塞进 system）。"""
    lines = []
    for m in hist or []:
        who = "客户" if m.get("role") == "user" else "我"
        lines.append("%s：%s" % (who, str(m.get("content") or "").strip()))
    return "\n".join(lines)


def _messages(sys_text, hist, prompt):
    """LLM 步骤的消息序列：system（含三条铁律）+ 最近对话 + 本轮客户消息。"""
    msgs = [{"role": "system", "content": persona.build_system(sys_text, "", with_rules=True)}]
    for m in hist or []:
        msgs.append({"role": m.get("role"), "content": m.get("content") or ""})
    msgs.append({"role": "user", "content": prompt})
    return msgs


def ask_ai(req, prefix="", account=None):
    """按路由链要一句回复。全部失败返回 None（上层转人工）。

    req 含 id/ts/system/prompt，返回 str 或 None。
    多轮：同一会话最近对话自动注入（session_store）；人设库按 会话/联系人/渠道 绑定。
    """
    req = req or {}
    cfg = load_config()
    steps = resolve_steps(cfg, prefix, account)
    prompt = req.get("prompt") or ""

    # 会话上下文 + 人设：三条铁律在最终 system 里出现一次
    sid = _session_key(req, prefix)
    hist = session_store.history(sid) if sid else []
    session_id = str(req.get("session_id") or "")
    channel = session_id.split(":", 1)[0] if session_id else str(req.get("account") or prefix or "")
    contact = str(req.get("contact") or req.get("peer_id") or req.get("peer_name") or "").strip()
    sys_text = persona.build_system(req.get("system") or "",
                                    persona.resolve(sid, contact, channel),
                                    with_rules=False)

    for step in steps:
        try:
            if step.startswith("llm:"):
                pcfg = _find_provider(cfg, step[4:].strip())
                if not pcfg:
                    _log("找不到提供方 %s" % step)
                    continue
                if not pcfg.get("enabled", True):
                    continue
                reply = _get_provider(pcfg).generate(_messages(sys_text, hist, prompt))
                if reply and reply.strip():
                    _store(sid, prompt, reply.strip())
                    return reply.strip()
                continue
            _log("不认识的路由步骤：%s" % step)
        except Exception as e:
            _log("步骤 %s 失败：%s" % (step, e))
    return None


def _store(sid, prompt, reply):
    """把成功的来回写进会话历史（失败/转人工不记，保持成对）。"""
    if not sid:
        return
    try:
        session_store.append(sid, "user", prompt)
        session_store.append(sid, "assistant", reply)
    except Exception as e:
        _log("会话历史写入失败：%s" % e)
