# -*- coding: utf-8 -*-
"""渠道中枢 · 常驻进程：聚合在线渠道（企微客服备用）。

每个渠道一个线程：poll 收消息 → 标准化 → router.ask_ai（LLM 路由链）
→ send 回消息。配置 wb_channels.json 热更新（mtime，面板改完即时生效），
网络异常指数退避（2s 起，封顶 5 分钟）。状态原子写盘 wb_channels_status.json
供设置面板/托盘读取。

启动（不弹黑框，由 _start_all.py 以 CREATE_NO_WINDOW 拉起）：
  .venv312\\Scripts\\pythonw.exe scripts\\wb_channels_hub.py
"""
import json
import os
import sys
import threading
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

import ctypes as _ctypes

from wb_ai_core import channel_base, router, scheduler
from wb_ai_core.channels import build_channels

LOG_PATH = os.path.join(BASE_DIR, "channels_run.log")
STATUS_PATH = os.path.join(BASE_DIR, "wb_channels_status.json")

# 单实例互斥（命名互斥，崩溃自动释放）
_k32 = _ctypes.WinDLL("kernel32", use_last_error=True)
_lock_mtx = _k32.CreateMutexW(None, False, "Global\\wb_channels_hub_single_instance")
if _ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
    sys.exit(0)

_running = True
_stats_lock = threading.Lock()
_stats = {}  # name -> {enabled, running, last_poll, last_msg, in, out, error}
_started = time.time()


def log(msg):
    line = time.strftime("%H:%M:%S ") + str(msg)
    try:
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 1000000:
            os.replace(LOG_PATH, LOG_PATH + ".1")
        with open(LOG_PATH, "a", encoding="utf-8", errors="replace") as f:
            f.write(line + "\n")
    except Exception:
        pass


def _stat(name):
    with _stats_lock:
        return _stats.setdefault(name, {
            "enabled": False, "running": False, "last_poll": 0.0,
            "last_msg": 0.0, "in": 0, "out": 0, "error": "",
        })


def handle_message(ch, m):
    """一条入站消息：标准化 → 路由链要回复 → 外发。"""
    st = _stat(ch.name)
    with _stats_lock:
        st["in"] += 1
        st["last_msg"] = time.time()
    system = str((ch.cfg or {}).get("system") or "")
    req = channel_base.make_request(m, system=system)
    reply = router.ask_ai(req)
    if not reply:
        log("[%s] 没拿到 AI 回复（转人工/丢弃）：%s" % (ch.name, (m.get("text") or "")[:40]))
        return
    try:
        ok = ch.send(m.get("contact"), reply, m.get("message_id"))
    except Exception as e:
        ok = False
        log("[%s] 外发异常：%s" % (ch.name, e))
    if ok:
        with _stats_lock:
            st["out"] += 1
        log("[%s] 已回复 %s：%s" % (ch.name, str(m.get("contact"))[:16], reply[:40]))
    else:
        with _stats_lock:
            st["error"] = "外发失败"


def channel_loop(ch):
    """单渠道轮询循环：配置热更新 + 指数退避。"""
    backoff = 2.0
    log("[%s] 渠道线程启动" % ch.name)
    while _running:
        try:
            cfg = channel_base.load_channels_config()
            ccfg = (cfg.get("channels") or {}).get(ch.name) or {}
            ch.cfg = dict(ccfg)
            ch.enabled = bool(ccfg.get("enabled"))
            st = _stat(ch.name)
            with _stats_lock:
                st["enabled"] = ch.enabled
                st["running"] = ch.enabled and ch.supports_inbound
            if not ch.enabled:
                time.sleep(3)
                continue
            msgs = ch.poll()
            backoff = 2.0
            with _stats_lock:
                st["last_poll"] = time.time()
                st["error"] = ""
            for m in msgs:
                if not _running:
                    break
                handle_message(ch, m)
        except Exception as e:
            backoff = min(backoff * 2, 300.0)
            with _stats_lock:
                st = _stat(ch.name)
                st["error"] = str(e)[:160]
            log("[%s] 轮询异常（%.0fs 后重试）：%s" % (ch.name, backoff, e))
            time.sleep(backoff)
    log("[%s] 渠道线程退出" % ch.name)


def status_loop(channels):
    while _running:
        try:
            data = {
                "pid": os.getpid(),
                "started": _started,
                "updated": time.time(),
                "channels": {},
            }
            with _stats_lock:
                for name, st in _stats.items():
                    data["channels"][name] = dict(st)
            for ch in channels:
                data["channels"].setdefault(ch.name, dict(_stat(ch.name)))
                try:
                    ok, detail = ch.health()
                    data["channels"][ch.name]["health_ok"] = ok
                    data["channels"][ch.name]["health"] = detail
                except Exception as e:
                    data["channels"][ch.name]["health_ok"] = False
                    data["channels"][ch.name]["health"] = str(e)[:80]
            tmp = STATUS_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, STATUS_PATH)
        except Exception as e:
            log("状态写盘异常: %s" % e)
        time.sleep(5)


def scheduler_loop(channels):
    """定时任务：每 20 秒查一次到点任务，经对应渠道外发（wb_jobs.json 热更新）。"""
    by_name = {c.name: c for c in channels}
    while _running:
        try:
            for job in scheduler.due_jobs():
                label = str(job.get("label") or job.get("id"))
                ch = by_name.get(str(job.get("channel") or ""))
                scheduler.mark_run(job.get("id"))
                if not ch:
                    log("[定时] %s 渠道不存在：%s" % (label, job.get("channel")))
                    continue
                if not ch.enabled:
                    log("[定时] %s 渠道 %s 未启用，跳过" % (label, ch.name))
                    continue
                try:
                    ok = ch.send(str(job.get("contact") or ""), str(job.get("text") or ""))
                except Exception as e:
                    ok = False
                    log("[定时] %s 外发异常：%s" % (label, e))
                if ok:
                    with _stats_lock:
                        _stat(ch.name)["out"] += 1
                    log("[定时] %s 已发到 %s:%s" % (label, ch.name, job.get("contact") or "-"))
                else:
                    log("[定时] %s 外发失败" % label)
        except Exception as e:
            log("[定时] 检查异常：%s" % e)
        time.sleep(20)


def main():
    global _running
    router.set_logger(log)
    cfg = channel_base.load_channels_config(force=True)
    channels = build_channels(cfg.get("channels") or {}, logger=log)
    log("渠道中枢启动：%s" % ", ".join(
        "%s%s" % (c.name, "(开)" if c.enabled else "") for c in channels))

    threads = [threading.Thread(target=channel_loop, args=(c,), daemon=True) for c in channels]
    threads.append(threading.Thread(target=status_loop, args=(channels,), daemon=True))
    threads.append(threading.Thread(target=scheduler_loop, args=(channels,), daemon=True))
    for t in threads:
        t.start()

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    _running = False
    log("渠道中枢退出")


if __name__ == "__main__":
    main()
