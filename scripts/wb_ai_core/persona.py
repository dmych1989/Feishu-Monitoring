# -*- coding: utf-8 -*-
"""人设与规则拼装。

EXTRA_RULES（三条铁律，代曹徽对外说话的规矩）唯一出处：
wb_ai_core.router（直连 LLM）拼装 system 时统一追加。

人设库 scripts/wb_personas.json：多套 system 文案，可按 会话/联系人/渠道 绑定，
绑定不到用 default。解析结果由 router 拼进 system（三条铁律始终最后追加）。
"""
import json
import os
import threading

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PERSONAS_PATH = os.path.join(BASE_DIR, "wb_personas.json")

# 结构：{"personas": [{"id","label","system"}], "bindings": {"会话或联系人或渠道": "人设id"}, "default": "人设id"}
DEFAULT_PERSONAS = {"personas": [], "bindings": {}, "default": ""}

_p_lock = threading.Lock()
_p_cache = {"mtime": 0.0, "data": None}


def load_personas(force=False):
    """读人设库（mtime 缓存，面板改完即时生效）。"""
    with _p_lock:
        try:
            mtime = os.path.getmtime(PERSONAS_PATH)
        except OSError:
            mtime = 0.0
        if not force and _p_cache["data"] is not None and mtime == _p_cache["mtime"]:
            return _p_cache["data"]
        try:
            with open(PERSONAS_PATH, encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:
            raw = {}
        cfg = {"personas": [], "bindings": {}, "default": ""}
        if isinstance(raw, dict):
            cfg["personas"] = [p for p in (raw.get("personas") or []) if isinstance(p, dict) and p.get("id")]
            cfg["bindings"] = raw.get("bindings") if isinstance(raw.get("bindings"), dict) else {}
            cfg["default"] = str(raw.get("default") or "")
        _p_cache["mtime"] = mtime
        _p_cache["data"] = cfg
        return cfg


def save_personas(cfg):
    """原子写回人设库并刷新缓存。"""
    tmp = PERSONAS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg or DEFAULT_PERSONAS, f, ensure_ascii=False, indent=2)
    os.replace(tmp, PERSONAS_PATH)
    return load_personas(force=True)


def persona_text(cfg, pid):
    """按 id 取人设 system 文案（找不到返回空）。"""
    pid = str(pid or "").strip()
    if not pid:
        return ""
    for p in (cfg.get("personas") or []):
        if str(p.get("id") or "") == pid:
            return str(p.get("system") or "")
    return ""


def resolve(session_id="", contact="", channel=""):
    """按 会话 → 联系人 → 渠道 → default 的顺序找绑定，返回人设文案（没绑返回空）。

    session_id/联系人 优先：同一渠道里可以给单个客户单独换人设。
    """
    cfg = load_personas()
    bindings = cfg.get("bindings") or {}
    for key in (str(session_id or "").strip(),
                str(contact or "").strip(),
                str(channel or "").strip()):
        if key and str(bindings.get(key) or "").strip():
            return persona_text(cfg, bindings.get(key))
    return persona_text(cfg, cfg.get("default"))


# 追加在人设后面的三条铁律
EXTRA_RULES = (
    "\n【必须遵守的三条铁律】"
    "\n1. 不承诺任何交付时间、不报价、不答应高难度设计（3D建模、渲染、改模型效果图）。"
    "遇到这类请求，只说“我这边先看下情况，回头给你信儿”。"
    "\n2. 不确定的信息（尺寸、用途、素材、文案）要问清楚，不要瞎编。"
    "\n3. 只输出要发给客户的那一句话，不要加解释、前缀、引号或任何装饰。"
)


def build_system(base_system="", persona_text="", with_rules=True):
    """拼装发给模型的 system 提示：账号人设 + 可选人设库文本 + 三条铁律。"""
    parts = [str(base_system or "").strip()]
    if str(persona_text or "").strip():
        parts.append(str(persona_text).strip())
    text = "\n".join(p for p in parts if p)
    if with_rules:
        text += EXTRA_RULES
    return text
