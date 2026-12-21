# -*- coding: utf-8 -*-
"""
多账号槽位与监控集（微信/QQ 自动客服）。

设计：多账号不是「切换」，而是「激活监控 / 取消监控」，可同时监控多个账号。
每个账号配置（wechat_config*.json / qq_config*.json）固定分配一个桥接端口与队列前缀，
引擎按 monitoring_enabled 决定是否并行运行。本模块只做扫描/分配/查询，不启停进程。

固定槽位（与生产外部接口一致：个人微信 18911/""，工作微信 18913/wx_work_，QQ 18912/qq_）：
  wechat_config.json      -> 18911 / ""        （微信个人号 longsurvivalnodie）
  qq_config.json          -> 18912 / "qq_"     （QQ 主号 229606863）
  wechat_config_work.json -> 18913 / "wx_work_"（微信工作号 ch_fanqiang）
其余账号按文件名排序追加：微信 p3_,p4_… / QQ qq2_,qq3_…，端口从 18914 顺序分配。
"""
import glob
import json
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# 固定槽位：cfg 文件名 -> (端口, 队列前缀)
FIXED_SLOTS = {
    "wechat_config.json": (18911, ""),
    "qq_config.json": (18912, "qq_"),
    "wechat_config_work.json": (18913, "wx_work_"),
}
NEXT_PORT = 18914

# 队列/状态目录：外部客服鸭契约固定写 runtime_c\state（只迁代码不迁队列）。
# 子进程由 _start_all 注入 WB_QUEUE_DIR；独立运行时回退到该固定目录。
RUNTIME_STATE = r"C:\Users\Administrator\.ai-coworker\sessions\DGZUpCu4Za7zRGgEB3HcC6Ronae\runtime_c\state"
QUEUE_DIR = os.environ.get("WB_QUEUE_DIR") or RUNTIME_STATE

# 引擎窗口实例号（WECHAT_BOT_INSTANCE）：个人=0，工作=1，其余账号按序 2+
FIXED_INSTANCE = {
    "wechat_config.json": 0,
    "wechat_config_work.json": 1,
}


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


def account_label(plat, path, cfg):
    if cfg.get("label"):
        return cfg["label"]
    b = os.path.basename(path)
    if b == "wechat_config.json":
        return "微信个人号"
    if b == "wechat_config_work.json":
        return "微信工作号 ch_fanqiang"
    if b == "qq_config.json":
        return "QQ %s" % ((cfg.get("db_read") or {}).get("uin") or "")
    return os.path.splitext(b)[0]


def scan_accounts():
    """扫描全部账号配置，附带固定/已分配的端口与前缀。"""
    out = []
    for plat, pat in (("wechat", "wechat_config*.json"), ("qq", "qq_config*.json")):
        for p in sorted(glob.glob(os.path.join(BASE_DIR, pat))):
            c = load_json(p, {})
            b = os.path.basename(p)
            port = c.get("bridge_port")
            prefix = c.get("queue_prefix")
            if b in FIXED_SLOTS:
                port, prefix = FIXED_SLOTS[b]
            out.append({"id": b, "platform": plat, "path": p, "cfg": c,
                        "label": account_label(plat, p, c),
                        "port": port, "prefix": prefix})
    return out


def assign_slots():
    """把端口/前缀/api_base 持久化进每个配置。返回是否有改动。"""
    accts = scan_accounts()
    used_ports = {a["port"] for a in accts if a["port"]}
    used_prefix = {a["prefix"] for a in accts if a["prefix"] is not None}
    # 固定槽位优先占位
    for a in accts:
        if a["id"] in FIXED_SLOTS:
            used_ports.add(a["port"])
            used_prefix.add(a["prefix"])
    next_port = NEXT_PORT
    changed = False
    # 其余账号按平台+文件名排序分配
    extras = sorted([a for a in accts if a["id"] not in FIXED_SLOTS],
                    key=lambda a: (a["platform"], a["id"]))
    counters = {"wechat": 3, "qq": 2}
    for a in extras:
        plat = a["platform"]
        if a["port"] and a["prefix"] is not None:
            continue  # 已分配，保持
        prefix = ("p%d_" % counters["wechat"]) if plat == "wechat" else ("qq%d_" % counters["qq"])
        counters[plat] += 1
        while prefix in used_prefix:
            prefix = ("p%d_" % counters["wechat"]) if plat == "wechat" else ("qq%d_" % counters["qq"])
            counters[plat] += 1
        while next_port in used_ports:
            next_port += 1
        port = next_port
        next_port += 1
        used_ports.add(port)
        used_prefix.add(prefix)
        a["port"], a["prefix"] = port, prefix
    # 写回
    for a in accts:
        c = a["cfg"]
        port, prefix = a["port"], a["prefix"]
        if port is None:
            continue
        api_base = "http://127.0.0.1:%d/v1" % port
        need = (c.get("bridge_port") != port or c.get("queue_prefix") != prefix
                or (c.get("openai_api") or {}).get("api_base") != api_base)
        if not need:
            continue
        c["bridge_port"] = port
        c["queue_prefix"] = prefix
        c.setdefault("openai_api", {})["api_base"] = api_base
        c["openai_api"].setdefault("api_key", "workbuddy")
        c["openai_api"].setdefault("model", "workbuddy")
        save_json(a["path"], c)
        changed = True
    return changed


def monitored():
    return [a for a in scan_accounts() if a["cfg"].get("monitoring_enabled", True)]


def queues():
    """监控中账号的队列 (前缀, 显示名)。"""
    return [(a["prefix"] or "", a["label"]) for a in monitored()]


def expected_components():
    """监控中账号应有的组件 (显示名, 脚本名, 命令行须含的字符串)。
    引擎用 cfg 文件名区分，桥接用端口区分。私聊唤醒器/飞书好友监控始终在列。"""
    comps = [("私聊唤醒器", "wb_dm_waker", None),
             ("飞书好友监控", "fb_friend_monitor", None),
             ("语音转写存档", "wb_voice_store", None),
             ("图片解密存档", "wb_media_store", None),
             ("渠道中枢", "wb_channels_hub", None)]
    for a in monitored():
        lbl = a["label"]
        if a["platform"] == "wechat":
            comps.append(("微信引擎·%s" % lbl, "wechat_ai_bot", a["id"]))
            comps.append(("微信桥接·%s" % lbl, "wb_ai_bridge", str(a["port"])))
        else:
            comps.append(("QQ引擎·%s" % lbl, "qq_ai_bot", a["id"]))
            comps.append(("QQ桥接·%s" % lbl, "wb_ai_bridge", str(a["port"])))
    return comps


def wake_prefixes():
    """监控集对应的转发器 prefixes 与 source_label。"""
    mon = monitored()
    prefixes = [a["prefix"] or "" for a in mon]
    labels = {(a["prefix"] or ""): a["label"] for a in mon}
    return prefixes, labels


if __name__ == "__main__":
    import sys
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ch = assign_slots()
    print("assign_slots changed=%s" % ch)
    for a in scan_accounts():
        print("%-28s plat=%-6s port=%s prefix=%r monitor=%s" % (
            a["id"], a["platform"], a["port"], a["prefix"],
            a["cfg"].get("monitoring_enabled", True)))