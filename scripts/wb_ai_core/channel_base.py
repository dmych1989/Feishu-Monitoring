# -*- coding: utf-8 -*-
"""渠道适配器基类 + 消息标准化 + 渠道配置（wb_channels.json）读写。

标准化消息（ChannelMessage，dict）：
  {"channel": "wecom_kf", "contact": "123", "name": "张三",
   "text": "在吗", "session_id": "wecom_kf:123", "message_id": "77", "ts": 1700000000.0}

适配器契约（channel_base.ChannelBase）：
  poll()  -> [ChannelMessage, ...]   拉一批新消息（不重复历史），异常抛给 hub 退避
  send(contact, text, in_reply_to=None) -> bool   外发一条回复
  health() -> (ok, detail)           面板/托盘状态用
"""
import json
import os
import threading
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "wb_channels.json")

# 渠道默认配置：企业微信客服（python 备用，与 node 版 wecom-kf-bot 互斥，默认关闭）
DEFAULT_CHANNELS = {
    "wecom_kf": {"enabled": False, "label": "企业微信客服", "corp_id": "",
                 "corp_secret": "", "open_kfid": "", "system": ""},
}
DEFAULT_CONFIG = {"channels": dict(DEFAULT_CHANNELS)}

_cfg_lock = threading.Lock()
_cfg_cache = {"mtime": 0.0, "data": None}


def load_channels_config(force=False):
    """读 wb_channels.json（mtime 缓存，面板改完即时生效）。"""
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
        chans = {}
        for name, default in DEFAULT_CHANNELS.items():
            item = dict(default)
            item.update((raw.get("channels") or {}).get(name) or {})
            chans[name] = item
        cfg = {"channels": chans}
        _cfg_cache["mtime"] = mtime
        _cfg_cache["data"] = cfg
        return cfg


def save_channels_config(cfg):
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)
    return load_channels_config(force=True)


def make_message(channel, contact, text, name="", message_id=""):
    """构造标准化消息。session_id 按 渠道:联系人 固定（M3 会话历史同键）。"""
    contact = str(contact or "")
    return {
        "channel": str(channel or ""),
        "contact": contact,
        "name": str(name or ""),
        "text": str(text or "").strip(),
        "session_id": "%s:%s" % (channel, contact),
        "message_id": str(message_id or ""),
        "ts": time.time(),
    }


def make_request(msg, system=""):
    """标准化消息 → router.ask_ai 的 req（契约与引擎队列一致：id/ts/system/prompt）。

    system 传原文：人设库绑定与三条铁律由 router 统一拼装，避免重复追加。
    额外带 session_id/contact/name，供多轮会话与人设绑定使用。
    """
    return {
        "id": "%s:%s" % (msg.get("channel"), msg.get("message_id") or str(int(time.time() * 1000))),
        "ts": msg.get("ts") or time.time(),
        "system": str(system or ""),
        "prompt": msg.get("text") or "",
        "session_id": msg.get("session_id") or "",
        "contact": msg.get("contact") or "",
        "name": msg.get("name") or "",
    }


class ChannelBase:
    name = ""
    label = ""
    supports_inbound = True
    supports_outbound = True

    def __init__(self, cfg):
        self.cfg = dict(cfg or {})
        self.enabled = bool(self.cfg.get("enabled"))
        self.label = self.cfg.get("label") or self.label
        self._log_fn = None

    def set_logger(self, fn):
        self._log_fn = fn

    def log(self, msg):
        if self._log_fn:
            try:
                self._log_fn("[%s] %s" % (self.name, msg))
            except Exception:
                pass

    # ---- 配置小工具 ----
    def _str(self, key):
        return str(self.cfg.get(key) or "").strip()

    def _list(self, key):
        """逗号/空格分隔字符串 → 集合；空 = 不过滤。"""
        raw = str(self.cfg.get(key) or "")
        return {x.strip() for x in raw.replace("，", ",").replace(",", " ").split() if x.strip()}

    # ---- 子类实现 ----
    def poll(self):
        """拉一批新消息（空轮询返回 []，网络异常抛异常由 hub 退避）。"""
        return []

    def send(self, contact, text, in_reply_to=None):
        return False

    def health(self):
        return (False, "未实现")
