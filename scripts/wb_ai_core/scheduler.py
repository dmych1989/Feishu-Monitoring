# -*- coding: utf-8 -*-
"""定时任务：cron 到点 → 渠道主动播报。配置 scripts/wb_jobs.json。

job 结构：
  {"id", "label", "cron", "enabled", "channel", "contact", "text", "last_run"}
  - cron：5 字段「分 时 日 月 周」，支持 * , - /（如 "0 9 * * 1-5" 工作日 9 点）
  - channel：wecom_kf（contact 为客服 external_userid）
  - text：到点要发的固定文案

执行在渠道中枢 wb_channels_hub（20 秒一轮，配置热更新）；本模块只管
配置读写 + 到点判定 + 防重（last_run 间隔 ≥60 秒才算新的一次）。
"""
import datetime
import json
import os
import threading

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOBS_PATH = os.path.join(BASE_DIR, "wb_jobs.json")

DEFAULT_JOBS = {"jobs": []}

_c_lock = threading.Lock()
_c_cache = {"mtime": 0.0, "data": None}


def load_jobs(force=False):
    """读 wb_jobs.json（mtime 缓存，面板/托盘改完即时生效）。"""
    with _c_lock:
        try:
            mtime = os.path.getmtime(JOBS_PATH)
        except OSError:
            mtime = 0.0
        if not force and _c_cache["data"] is not None and mtime == _c_cache["mtime"]:
            return _c_cache["data"]
        try:
            with open(JOBS_PATH, encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:
            raw = {}
        jobs = []
        for j in (raw.get("jobs") or []) if isinstance(raw, dict) else []:
            if isinstance(j, dict) and j.get("id"):
                jobs.append(j)
        cfg = {"jobs": jobs}
        _c_cache["mtime"] = mtime
        _c_cache["data"] = cfg
        return cfg


def save_jobs(cfg):
    """原子写回并刷新缓存。"""
    tmp = JOBS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg or DEFAULT_JOBS, f, ensure_ascii=False, indent=2)
    os.replace(tmp, JOBS_PATH)
    return load_jobs(force=True)


# ---------- cron 判定（5 字段：分 时 日 月 周） ----------

def _parse_field(expr, lo, hi):
    """字段 → 命中值集合。支持 * 、a,b,c 、a-b 、*/n 、a-b/n 、纯数字。"""
    out = set()
    for part in str(expr or "").strip().replace("，", ",").split(","):
        part = part.strip()
        if not part:
            continue
        step = 1
        if "/" in part:
            part, s = part.split("/", 1)
            try:
                step = max(1, int(s))
            except ValueError:
                step = 1
        if part == "*":
            a, b = lo, hi
        elif "-" in part:
            x, y = part.split("-", 1)
            try:
                a, b = int(x), int(y)
            except ValueError:
                continue
        else:
            try:
                a = b = int(part)
            except ValueError:
                continue
        a, b = max(lo, min(hi, a)), max(lo, min(hi, b))
        out.update(range(a, b + 1, step))
    return out


def cron_due(cron, dt=None):
    """到点返回 True。周字段 0-7（0 和 7 都是周日）；日/周都限定时按标准 cron 取并集。"""
    dt = dt or datetime.datetime.now()
    parts = str(cron or "").replace("，", " ").split()
    if len(parts) != 5:
        return False
    mi, ho, dm, mo, dw = parts
    if dt.minute not in _parse_field(mi, 0, 59):
        return False
    if dt.hour not in _parse_field(ho, 0, 23):
        return False
    if dt.month not in _parse_field(mo, 1, 12):
        return False
    dom_star = dm.strip() == "*"
    dw_star = dw.strip() == "*"
    ok_dom = dt.day in _parse_field(dm, 1, 31)
    dows = {d % 7 for d in _parse_field(dw, 0, 7)}
    ok_dw = (dt.weekday() + 1) % 7 in dows  # Python 周一=0 → cron 周日=0
    if dom_star and dw_star:
        return True
    if dom_star:
        return ok_dw
    if dw_star:
        return ok_dom
    return ok_dom or ok_dw


def due_jobs(now=None, min_interval=60.0):
    """本次检查该执行的任务：启用 + 到点 + 距上次执行 ≥60 秒。"""
    now = now or datetime.datetime.now()
    out = []
    for j in load_jobs().get("jobs") or []:
        if not j.get("enabled"):
            continue
        if not cron_due(j.get("cron") or "", now):
            continue
        last = float(j.get("last_run") or 0)
        if last and (now.timestamp() - last) < min_interval:
            continue
        out.append(j)
    return out


def mark_run(job_id, now=None):
    """记一次执行时间（写回配置，防同一分钟内重复触发）。"""
    ts = (now or datetime.datetime.now()).timestamp()
    cfg = load_jobs(force=True)
    for j in cfg.get("jobs") or []:
        if str(j.get("id")) == str(job_id):
            j["last_run"] = ts
    save_jobs(cfg)
    return ts
