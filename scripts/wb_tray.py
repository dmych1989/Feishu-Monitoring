# -*- coding: utf-8 -*-
"""
微信/QQ 自动客服 · 托盘常驻机器人（右下角小图标）

它做什么：
  1. 看门狗：盯着 5 个组件（微信引擎 / 微信桥接 / 转发器 / QQ引擎 / QQ桥接），谁挂了自动拉起来
  2. 消息提醒：盯着两个消息队列（ai_request.json / qq_ai_request.json），一有客户新消息立刻弹气泡
  3. 自动回复：按路由链调 LLM 要回复并写回 ai_response.json
     （未接 LLM 时只弹气泡，回复仍由人在飞书群里发【回复】）
  4. 右键菜单：启动全部 / 关闭服务 / 重启服务 / 打开日志目录 / 退出

启动（不弹黑框）：
  .venv312\\Scripts\\pythonw.exe scripts\\wb_tray.py
"""
import json
import os
import subprocess
import sys
import threading
import time

try:
    import psutil
    _HAS_PSUTIL = True
except ImportError:
    psutil = None
    _HAS_PSUTIL = False
import pystray
import requests
from PIL import Image, ImageDraw

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
NO_WINDOW = 0x08000000
FLAGS = subprocess.CREATE_NEW_PROCESS_GROUP | NO_WINDOW
LOG_PATH = os.path.join(BASE_DIR, "tray_run.log")

# 多账号：队列与组件每轮从 wb_accounts 动态读取（监控哪些账号就盯哪些）
import wb_accounts

# AI 能力核心：回复路由（LLM 按路由链回退）与人设规则
# 三条铁律唯一出处在 wb_ai_core.persona
from wb_ai_core import router as ai_router
from wb_ai_core import channel_base as ai_channels
from wb_ai_core import scheduler as ai_scheduler

# 队列/状态目录：外部客服鸭契约固定 runtime_c\state（只迁代码不迁队列）
STATE_DIR = getattr(wb_accounts, "QUEUE_DIR", BASE_DIR)

# 单实例锁：托盘只允许一个，防止多源拉起出现两个图标（命名互斥，崩溃自动释放）
import ctypes as _ctypes

# 解释器自愈：被系统 python 拉起时换 .venv312 重跑（语音依赖只在 venv，防双套双开）
_VENV_PYW = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         ".venv312", "Scripts", "pythonw.exe")
try:
    if os.path.isfile(_VENV_PYW) and os.path.normcase(os.path.abspath(sys.executable)) != \
            os.path.normcase(os.path.abspath(_VENV_PYW)):
        os.execv(_VENV_PYW, [_VENV_PYW, os.path.abspath(__file__)] + sys.argv[1:])
except Exception:
    pass

# use_last_error + ctypes.get_last_error() 才拿得到 CreateMutexW 的 183
#（_k32.GetLastError() 会被 ctypes 内部调用覆盖，双开判重会失效）
_k32 = _ctypes.WinDLL("kernel32", use_last_error=True)
_lock_mtx = _k32.CreateMutexW(None, False, "Global\\wb_tray_single_instance")
if _ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
    try:
        with open(LOG_PATH, "a", encoding="utf-8", errors="replace") as _f:
            _f.write("%s tray duplicate detected, exiting\n" % time.strftime("%H:%M:%S"))
    except Exception:
        pass
    sys.exit(0)

# 飞书 AI 同事连接本机的官方通道（纳入托盘实时守护）
COWORKER_EXE = r"C:\Users\Administrator\AppData\Local\Programs\ai-coworker-cli\ai-coworker.exe"
COWORKER_POLL = 30


def current_queues():
    try:
        return wb_accounts.queues()
    except Exception:
        return [("", "微信"), ("qq_", "QQ")]


def current_components():
    try:
        return wb_accounts.expected_components()
    except Exception:
        return [("私聊唤醒器", "wb_dm_waker", None),
                ("飞书好友监控", "fb_friend_monitor", None)]

# 桥接最多等 600 秒，超过就不等了；所以太老的请求不用再回
REQ_MAX_AGE = 500

# 三条铁律在 wb_ai_core.persona 内统一拼装

state = {"missing": [], "msg": "启动中…", "ai_ready": False, "last_seen": {}, "paused": False}
_lock = threading.Lock()


def log(msg):
    line = time.strftime("%H:%M:%S ") + str(msg)
    try:
        # 超 1MB 自动轮转，防止日志无限增长
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 1000000:
            os.replace(LOG_PATH, LOG_PATH + ".1")
        with open(LOG_PATH, "a", encoding="utf-8", errors="replace") as f:
            f.write(line + "\n")
    except Exception:
        pass


# ---------- 组件看门狗 ----------

def running_labels():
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
    except Exception as e:
        log("扫描进程失败: %s" % e)
    return found


def run_starter(mode):
    try:
        subprocess.Popen(
            [PY, os.path.join(BASE_DIR, "_start_all.py"), mode],
            cwd=BASE_DIR, creationflags=FLAGS, close_fds=True,
            env=dict(os.environ, WB_QUEUE_DIR=STATE_DIR),
        )
        log("已请求启动：%s" % mode)
    except Exception as e:
        log("启动失败 %s: %s" % (mode, e))


def stop_all():
    try:
        subprocess.Popen(
            [PY, os.path.join(BASE_DIR, "_start_all.py"), "stop"],
            cwd=BASE_DIR, creationflags=FLAGS, close_fds=True,
        )
        log("已请求停止全部")
    except Exception as e:
        log("停止失败: %s" % e)



# CAOHUI_BRIDGE_MENU_1148 BEGIN
BRIDGE_MENU_IDS = [
    ("wechat_config.json", "个人微信", 18911),
    ("qq_config.json", "QQ", 18912),
    ("wechat_config_work.json", "工作微信", 18913),
]
_bridge_status_lock = threading.Lock()
_bridge_status_cache = {"ts": 0.0, "rows": []}


def _bridge_health(port):
    try:
        r = requests.get("http://127.0.0.1:%s/health" % port, timeout=1.2)
        if 200 <= r.status_code < 300:
            return True, "HTTP %s" % r.status_code
        return False, "HTTP %s" % r.status_code
    except Exception as e:
        return False, type(e).__name__


def _bridge_pid(port):
    if not _HAS_PSUTIL:
        return None
    try:
        for proc in psutil.process_iter(["name", "cmdline", "pid"]):
            try:
                cmd = proc.info.get("cmdline") or []
                if any("wb_ai_bridge.py" in str(x) for x in cmd) and any(str(port) == str(x) for x in cmd):
                    return proc.info.get("pid")
            except Exception:
                continue
    except Exception:
        return None
    return None


def refresh_bridge_status(force=False):
    now = time.time()
    with _bridge_status_lock:
        cached_rows = list(_bridge_status_cache.get("rows") or [])
        if not force and cached_rows and now - float(_bridge_status_cache.get("ts") or 0) < 8.0:
            return cached_rows

    try:
        accounts = {a.get("id"): a for a in wb_accounts.scan_accounts()}
    except Exception:
        accounts = {}

    rows = []
    for cfg_id, fallback_label, fallback_port in BRIDGE_MENU_IDS:
        account = accounts.get(cfg_id) or {}
        cfg = account.get("cfg") or {}
        port = account.get("port") or fallback_port
        label = account.get("label") or fallback_label
        enabled = bool(cfg.get("monitoring_enabled", True))
        ok, detail = _bridge_health(port)
        pid = _bridge_pid(port)
        if ok and enabled:
            status = "在线" + (" PID %s" % pid if pid else "")
        elif ok and not enabled:
            status = "端口在线但开关已关"
        elif enabled:
            status = "启动中/未响应"
        else:
            status = "未开启"
        rows.append({
            "id": cfg_id,
            "label": label,
            "port": port,
            "ok": ok,
            "enabled": enabled,
            "pid": pid,
            "detail": detail,
            "text": "%s %s · %s" % (label, port, status),
        })

    with _bridge_status_lock:
        _bridge_status_cache["ts"] = time.time()
        _bridge_status_cache["rows"] = rows
    return rows


def bridge_summary_text(_item=None):
    rows = refresh_bridge_status()
    online = sum(1 for r in rows if r.get("ok"))
    return "桥接实时状态：%s/3 在线（打开菜单时刷新）" % online


def bridge_status_text(cfg_id):
    def _text(_item=None):
        for row in refresh_bridge_status():
            if row.get("id") == cfg_id:
                return row.get("text") or cfg_id
        return cfg_id
    return _text


def set_bridge_monitoring(cfg_ids, enabled):
    try:
        accounts = {a.get("id"): a for a in wb_accounts.scan_accounts()}
        changed = []
        for cfg_id in cfg_ids:
            account = accounts.get(cfg_id)
            if not account:
                continue
            cfg = account.get("cfg") or {}
            if bool(cfg.get("monitoring_enabled", True)) != enabled:
                cfg["monitoring_enabled"] = enabled
                wb_accounts.save_json(account["path"], cfg)
            changed.append(cfg_id)
        # 显式点击“开启”会解除托盘内存中的手动关闭暂停；.keeper_pause 只在退出托盘时写，
        # 托盘 main 启动时会清掉，不在这里做绕过删除。
        state["paused"] = False
        run_starter("sync")
        log("桥接菜单请求启用: %s" % ",".join(changed))
        return changed
    except Exception as e:
        log("桥接菜单启用失败: %s" % e)
        return []


def bridge_status_loop():
    while True:
        try:
            refresh_bridge_status()
        except Exception as e:
            log("桥接状态刷新异常: %s" % e)
        time.sleep(8)
# CAOHUI_BRIDGE_MENU_1148 END


def _launcher_running():
    """是否已有 _start_all.py 在跑：防止看门狗重复发启动命令堆积僵尸启动脚本。"""
    if not _HAS_PSUTIL:
        return False
    try:
        for p in psutil.process_iter(["name", "cmdline"]):
            try:
                if (p.info.get("name") or "").lower() not in ("python.exe", "pythonw.exe"):
                    continue
                if "_start_all.py" in " ".join(p.info.get("cmdline") or []):
                    return True
            except Exception:
                continue
    except Exception:
        return False
    return False


def watchdog_loop():
    missing_since = {}
    pull_fails = 0          # sync 连续补拉失败次数，达 3 次停止自动补拉
    last_pull = 0.0
    _last_psutil_warn = 0.0
    while True:
        try:
            now = time.time()
            if not _HAS_PSUTIL:
                if now - _last_psutil_warn >= 60:
                    _last_psutil_warn = now
                    log("⚠️ psutil 缺失：进程看门狗降级暂停巡检与自动拉起；命令队列消费者与托盘菜单照常运行。请补装 psutil 后手动重启托盘。")
                with _lock:
                    state["missing"] = []
                    state["msg"] = "psutil 缺失，巡检降级（队列正常）"
                time.sleep(5)
                continue
            comps = current_components()
            found = running_labels()
            missing = [c[0] for c in comps if c[0] not in found]
            if not missing:
                pull_fails = 0
                last_pull = 0.0
            for label in missing:
                missing_since.setdefault(label, now)
            for label in list(missing_since):
                if label not in missing:
                    missing_since.pop(label, None)
            # 连续 20 秒都缺才补启动，避免重启过程中误判；统一交给 sync 并行补齐
            need_sync = any(now - t0 >= 20 for t0 in missing_since.values())
            if need_sync and not state.get("paused") and pull_fails < 3:
                if _launcher_running():
                    pass  # 启动脚本还在跑，等它完成，下轮再看（防僵尸堆积）
                else:
                    if last_pull:
                        pull_fails += 1
                        if pull_fails >= 3:
                            log("看门狗：sync 连续补拉失败 3 次，停止自动补拉，需人工处理")
                    if pull_fails < 3:
                        run_starter("sync")
                        last_pull = now
                        missing_since.clear()
                        time.sleep(10)
            with _lock:
                state["missing"] = missing
                if state.get("paused"):
                    state["msg"] = "服务已关闭"
                elif pull_fails >= 3:
                    state["msg"] = "补拉失败需人工：sync"
                else:
                    state["msg"] = "运行正常" if not missing else "缺：" + "、".join(missing)
        except Exception as e:
            log("看门狗异常: %s" % e)
        time.sleep(5)


def coworker_watchdog():
    """守护 ai-coworker（飞书AI同事控制本机的连接通道）：
    每 30 秒跑一次官方 status，只要"运行状态"或"长连接"不正常就 ai-coworker start 拉起。
    失败后指数退避（60→120→240→480→600s 封顶）并降频日志；恢复健康后回到 30s。"""
    last = 0.0
    fails = 0
    while True:
        try:
            now = time.time()
            if now - last >= COWORKER_POLL:
                delay = min(COWORKER_POLL * (2 ** min(fails, 5)), 600) if fails else COWORKER_POLL
                last = now - COWORKER_POLL + delay
                quiet = (fails > 0 and fails % 10 != 0)
                ok = False
                if not os.path.exists(COWORKER_EXE):
                    if not quiet:
                        log("ai-coworker exe missing: %s" % COWORKER_EXE)
                else:
                    import re
                    try:
                        r = subprocess.run([COWORKER_EXE, "status"], capture_output=True,
                                           text=True, encoding="utf-8", errors="replace",
                                           timeout=45, creationflags=FLAGS)
                        out = (r.stdout or "") + (r.stderr or "")
                    except Exception as e:
                        if not quiet:
                            log("ai-coworker status error: %s" % e)
                        out = ""
                    # CLI status 输出带 ANSI 颜色码，先剥掉所有 CSI 转义序列再判定
                    out = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", out)
                    running = "运行状态: 运行中" in out
                    online = "长连接: 在线" in out
                    if out and running and online:
                        ok = True
                    else:
                        if not quiet:
                            log("ai-coworker unhealthy (running=%s online=%s), starting..."
                                % (running, online))
                        try:
                            subprocess.run([COWORKER_EXE, "start"], capture_output=True,
                                           text=True, encoding="utf-8", errors="replace",
                                           timeout=60, creationflags=FLAGS)
                            if not quiet:
                                log("ai-coworker start issued")
                        except Exception as e:
                            if not quiet:
                                log("ai-coworker start failed: %s" % e)
                if ok:
                    if fails:
                        log("ai-coworker recovered after %d failures" % fails)
                    fails = 0
                else:
                    fails += 1
        except Exception as e:
            fails += 1
            if fails == 1 or fails % 10 == 0:
                log("coworker watchdog #%d: %s" % (fails, e))
        time.sleep(5)


def queue_exec_loop():
    """命令执行队列：外部（客服鸭通道）把要跑的命令写进 cmd_queue.json，
    这里用无窗口方式代跑，结果写 cmd_result_<id>.json —— 杜绝蓝框闪现。"""
    qpath = os.path.join(STATE_DIR, "cmd_queue.json")
    while True:
        try:
            if os.path.exists(qpath):
                with open(qpath, encoding="utf-8") as f:
                    q = json.load(f)
                if isinstance(q, list) and q:
                    item = q.pop(0)
                    # 写回前重读并合并：读取到写回之间外部可能追加/删除命令，
                    # 以磁盘最新为准，只剔除自己刚取走的这条，其余（含外部新增）全部保留。
                    try:
                        with open(qpath, encoding="utf-8") as f:
                            q_now = json.load(f)
                        if isinstance(q_now, list):
                            q = [x for x in q_now if x != item]
                    except Exception:
                        pass
                    tmp = qpath + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump(q, f, ensure_ascii=False)
                    os.replace(tmp, qpath)
                    cid = str(item.get("id") or int(time.time() * 1000))
                    cmd = str(item.get("cmd") or "")
                    cwd = item.get("cwd") or BASE_DIR
                    try:
                        r = subprocess.run(
                            cmd, shell=True, cwd=cwd,
                            creationflags=FLAGS,
                            capture_output=True, text=True,
                            timeout=int(item.get("timeout") or 120),
                            encoding="utf-8", errors="replace",
                        )
                        res = {"id": cid, "code": r.returncode,
                               "out": (r.stdout or "")[-4000:],
                               "err": (r.stderr or "")[-4000:]}
                    except Exception as e:
                        res = {"id": cid, "code": -1, "out": "", "err": str(e)}
                    rpath = os.path.join(STATE_DIR, "cmd_result_%s.json" % cid)
                    with open(rpath, "w", encoding="utf-8") as f:
                        json.dump(res, f, ensure_ascii=False)
                    log("queue exec id=%s code=%s cmd=%s" % (cid, res["code"], cmd[:80]))
        except Exception as e:
            log("queue: %s" % e)
        time.sleep(1)


# ---------- 队列监视 ----------

def read_request(prefix):
    p = os.path.join(STATE_DIR, prefix + "ai_request.json")
    if not os.path.exists(p):
        return None
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def write_response(prefix, req_id, reply):
    p = os.path.join(STATE_DIR, prefix + "ai_response.json")
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"id": req_id, "reply": reply}, f, ensure_ascii=False)
    os.replace(tmp, p)
    log("已写回复 id=%s len=%d" % (req_id[:8], len(reply)))


def queue_loop(icon_holder):
    while True:
        try:
            for prefix, label in current_queues():
                req = read_request(prefix)
                if not req:
                    continue
                rid = str(req.get("id") or "")
                if not rid or state["last_seen"].get(prefix) == rid:
                    continue
                state["last_seen"][prefix] = rid
                age = time.time() - float(req.get("ts") or 0)
                if age > REQ_MAX_AGE:
                    log("跳过太老的请求 [%s] id=%s 已过 %d 秒" % (label, rid[:8], age))
                    continue
                log("新消息 [%s] id=%s 内容=%s" % (label, rid[:8], (req.get("prompt") or "")[:40]))
                try:
                    icon_holder[0].notify(
                        "%s 有新消息" % label,
                        (req.get("prompt") or "")[:120],
                    )
                except Exception:
                    pass
                reply = ai_router.ask_ai(req, prefix=prefix)
                if reply:
                    write_response(prefix, rid, reply)
                    try:
                        icon_holder[0].notify("已自动回复", reply[:120])
                    except Exception:
                        pass
        except Exception as e:
            log("队列监视异常: %s" % e)
        time.sleep(1)


# ---------- 快捷键拉起微信/QQ ----------
# 2026-12-18 纯热键复测定案（SKILL.md §5.1）：三号拉起/收回一律走各自热键
# （QQ Ctrl+Alt+X、微信号ch_fanqiang Ctrl+Alt+9、微信号longsurvivalnodie
# Ctrl+Alt+W；toggle 式，再按一次收回）。微信两号纯热键开关 8/8+8/8、
# 每次翻转 0.28~0.30s，全流程真机通过；早间「微信热键不可靠/未注册」结论
# 系探针混用 API（WxShowTray/WxCloseToTray）致 toggle 失步的误判，已作废。
# 热键首按被吞补按一次即可；微信拉起/收回只准快捷键（2026-12-18 铁律），禁止 WxShowTray/WxCloseToTray 兜底。
# 本菜单三项保持纯热键注入（不抢鼠标），与定案一致。

_VK_CTRL, _VK_ALT = 0x11, 0x12
_KEYEVENTF_KEYUP = 0x0002


def _send_hotkey(*vks):
    """后台注入应用全局热键（不点窗口、不抢鼠标）。"""
    user32 = _ctypes.windll.user32
    for vk in vks:
        user32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.06)
    for vk in reversed(vks):
        user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)


def _app_visible(proc_names):
    """目标应用是否已有可见窗口。已可见时不发键（热键是开关切换，防把窗口按没了）。"""
    if not _HAS_PSUTIL:
        return True  # psutil 缺失无法判可见，按已可见处理：宁可不发也不冒 toggle 风险
    user32 = _ctypes.windll.user32
    names = set()
    for n in proc_names:
        n = n.lower()
        names.add(n)
        names.add(n + ".exe")
    hit = [False]
    proto = _ctypes.WINFUNCTYPE(_ctypes.c_int, _ctypes.c_void_p, _ctypes.c_void_p)

    def _cb(hwnd, _lp):
        try:
            if user32.IsWindowVisible(hwnd):
                pid = _ctypes.c_ulong()
                user32.GetWindowThreadProcessId(hwnd, _ctypes.byref(pid))
                if pid.value and psutil.Process(pid.value).name().lower() in names \
                        and user32.GetWindowTextLengthW(hwnd) > 0:
                    hit[0] = True
                    return 0
        except Exception:
            pass
        return 1

    user32.EnumWindows(proto(_cb), None)
    return hit[0]


def _focus_window(title_contains, proc_name):
    """把已存在的目标窗口拉到前台（面板已开时置前，不重复开窗）。返回是否找到。"""
    if not _HAS_PSUTIL:
        return False
    user32 = _ctypes.windll.user32
    hit = [False]
    proto = _ctypes.WINFUNCTYPE(_ctypes.c_int, _ctypes.c_void_p, _ctypes.c_void_p)

    def _cb(hwnd, _lp):
        try:
            if user32.IsWindowVisible(hwnd):
                pid = _ctypes.c_ulong()
                user32.GetWindowThreadProcessId(hwnd, _ctypes.byref(pid))
                if pid.value and psutil.Process(pid.value).name().lower() == proc_name.lower():
                    buf = _ctypes.create_unicode_buffer(256)
                    user32.GetWindowTextW(hwnd, buf, 256)
                    if title_contains in buf.value:
                        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                        user32.SetForegroundWindow(hwnd)
                        hit[0] = True
                        return 0
        except Exception:
            pass
        return 1

    user32.EnumWindows(proto(_cb), None)
    return hit[0]


def show_app(icon, label, proc_names, hotkeys, hint):
    """托盘菜单拉起：已可见→不动；否则注入热键（三号热键 2026-12-18 实测可靠，失败才气泡提醒手按）。"""

    def work():
        try:
            if _app_visible(proc_names):
                log("%s 窗口已可见，无需拉起" % label)
                return
            for vks in hotkeys:
                _send_hotkey(*vks)
                time.sleep(2.0)
                if _app_visible(proc_names):
                    log("已用快捷键拉起 %s" % label)
                    return
            log("⚠️ %s 快捷键注入未生效，请手按 %s" % (label, hint))
            try:
                icon.notify("请手按 %s 拉起%s" % (hint, label), "微信/QQ 自动客服")
            except Exception:
                pass
        except Exception as e:
            log("拉起 %s 异常: %s" % (label, e))

    threading.Thread(target=work, daemon=True).start()


# ---------- 托盘 ----------

def make_icon(color):
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((6, 6, 58, 58), fill=color)
    d.text((22, 20), "AI", fill=(255, 255, 255))
    return img


# ---------- 渠道管理菜单（企业微信客服备用渠道） ----------
CHANNEL_LABELS = (("wecom_kf", "企业微信客服"),)


def _channel_on(name):
    try:
        return bool((ai_channels.load_channels_config().get("channels") or {})
                    .get(name, {}).get("enabled"))
    except Exception:
        return False


def toggle_channel(name):
    def _fn(icon=None, item=None):
        try:
            cfg = ai_channels.load_channels_config(force=True)
            cur = dict((cfg.get("channels") or {}).get(name) or {})
            cur["enabled"] = not bool(cur.get("enabled"))
            cfg["channels"][name] = cur
            ai_channels.save_channels_config(cfg)
            log("渠道 %s → %s（渠道中枢热更新）" % (name, "开" if cur["enabled"] else "关"))
            run_starter("sync")  # 渠道中枢没跑时拉起（已跑则跳过）
        except Exception as e:
            log("渠道开关失败 %s: %s" % (name, e))
    return _fn


def _channel_menu_item(name, label):
    return pystray.MenuItem(label, toggle_channel(name),
                            checked=lambda item, _n=name: _channel_on(_n))


# ---------- 定时任务菜单 ----------
def _job_enabled(job_id):
    try:
        for j in ai_scheduler.load_jobs().get("jobs") or []:
            if str(j.get("id")) == str(job_id):
                return bool(j.get("enabled"))
    except Exception:
        pass
    return False


def _job_toggle(job_id):
    def _fn(icon=None, item=None):
        try:
            cfg = ai_scheduler.load_jobs(force=True)
            for j in cfg.get("jobs") or []:
                if str(j.get("id")) == str(job_id):
                    j["enabled"] = not bool(j.get("enabled"))
                    log("定时任务 %s → %s" % (j.get("label") or job_id,
                                             "开" if j.get("enabled") else "关"))
            ai_scheduler.save_jobs(cfg)
        except Exception as e:
            log("定时任务开关失败：%s" % e)
    return _fn


def build_menu(icon_holder):
    def on_start(icon, item):
        def work():
            state["paused"] = False
            run_starter("sync")
        threading.Thread(target=work, daemon=True).start()

    def on_stop(icon, item):
        # 关闭服务：停掉全部组件，并让看门狗闭嘴（不再自动拉起）
        def work():
            state["paused"] = True
            stop_all()
            log("右键关闭服务（看门狗已暂停）")
        threading.Thread(target=work, daemon=True).start()

    def on_restart(icon, item):
        # 重启服务：停全部 → 等 8 秒 → 重新拉起，看门狗恢复
        def work():
            state["paused"] = True
            stop_all()
            log("右键重启：停止中…")
            time.sleep(8)
            state["paused"] = False
            run_starter("sync")
            log("右键重启：已重新启动")
        threading.Thread(target=work, daemon=True).start()

    def on_log(icon, item):
        try:
            os.startfile(BASE_DIR)
        except Exception:
            pass

    def on_open_voice_archive(icon, item):
        p = os.path.join(BASE_DIR, "voice_transcripts.jsonl")
        try:
            os.startfile(p if os.path.isfile(p) else BASE_DIR)
        except Exception as e:
            log("打开语音转写存档失败: %s" % e)

    def on_settings(icon, item):
        # 2026-12-20 换新面板：托盘「设置」改开 settings_app 的 Tauri 网页面板
        # （Mirra 质感，Rust 壳+网页），旧 tkinter wb_settings.py 仅在 exe 缺失时兜底。
        # 每次新进程启动：不复用旧代码缓存；面板已在运行则把窗口置前，不重复开窗。
        exe = os.path.join(os.path.dirname(BASE_DIR), "settings_app", "src-tauri",
                           "target", "debug", "settings-panel.exe")
        try:
            if os.path.isfile(exe):
                if _HAS_PSUTIL:
                    for p in psutil.process_iter(["name"]):
                        try:
                            if (p.info.get("name") or "").lower() == "settings-panel.exe":
                                _focus_window("设置", "settings-panel.exe")
                                log("设置面板已在运行，已置前（不重复开窗）")
                                return
                        except Exception:
                            continue
                subprocess.Popen([exe], cwd=os.path.dirname(exe))
                log("已打开设置面板（Tauri 网页版）")
            else:
                subprocess.Popen([sys.executable, os.path.join(BASE_DIR, "wb_settings.py")],
                                 cwd=BASE_DIR, creationflags=NO_WINDOW)  # 防弹黑框
                log("Tauri 面板 exe 缺失，回退 tkinter 设置（子进程）")
        except Exception as e:
            log("打开设置失败: %s" % e)

    def on_quit(icon, item):
        log("托盘退出")
        try:
            with open(os.path.join(BASE_DIR, ".keeper_pause"), "w") as f:
                f.write("1")
        except Exception:
            pass
        icon.stop()

    def on_show_wx_personal(icon, item):
        show_app(icon, "微信号longsurvivalnodie", ["Weixin", "WeChat"], [(_VK_CTRL, _VK_ALT, 0x57)], "Ctrl+Alt+W")

    def on_show_wx_work(icon, item):
        show_app(icon, "微信号ch_fanqiang", ["Weixin", "WeChat"], [(_VK_CTRL, _VK_ALT, 0x39)], "Ctrl+Alt+9")

    def on_show_qq(icon, item):
        # 0x58=X 主热键，0x5A=Z 未读后备；QQ 热键实测 10/10 可靠，失败时气泡提醒手按
        show_app(icon, "QQ", ["QQ"], [(_VK_CTRL, _VK_ALT, 0x58), (_VK_CTRL, _VK_ALT, 0x5A)], "Ctrl+Alt+X")

    def _status_text(_item=None):
        with _lock:
            return "状态: " + str(state.get("msg") or "")


    def on_enable_bridge(cfg_id):
        def callback(icon, item):
            def work():
                changed = set_bridge_monitoring([cfg_id], True)
                time.sleep(8)
                refresh_bridge_status(force=True)
                try:
                    icon.update_menu()
                except Exception:
                    pass
                log("桥接菜单单开完成: %s" % ",".join(changed))
            threading.Thread(target=work, daemon=True).start()
        return callback

    def on_enable_all_bridges(icon, item):
        def work():
            changed = set_bridge_monitoring([x[0] for x in BRIDGE_MENU_IDS], True)
            time.sleep(10)
            refresh_bridge_status(force=True)
            try:
                icon.update_menu()
            except Exception:
                pass
            log("桥接菜单全部开启完成: %s" % ",".join(changed))
        threading.Thread(target=work, daemon=True).start()

    def on_refresh_bridges(icon, item):
        def work():
            refresh_bridge_status(force=True)
            try:
                icon.update_menu()
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()

    channel_items = [_channel_menu_item(n, lb) for n, lb in CHANNEL_LABELS]
    channel_items.append(pystray.MenuItem("渠道管理面板…", on_settings))
    return pystray.Menu(
        pystray.MenuItem(_status_text, None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("拉起微信号longsurvivalnodie (Ctrl+Alt+W)", on_show_wx_personal),
        pystray.MenuItem("拉起微信号ch_fanqiang (Ctrl+Alt+9)", on_show_wx_work),
        pystray.MenuItem("拉起QQ (Ctrl+Alt+X)", on_show_qq),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(bridge_summary_text, None, enabled=False),
        pystray.MenuItem(bridge_status_text("wechat_config.json"), None, enabled=False),
        pystray.MenuItem(bridge_status_text("qq_config.json"), None, enabled=False),
        pystray.MenuItem(bridge_status_text("wechat_config_work.json"), None, enabled=False),
        pystray.MenuItem("一键开启全部桥接", on_enable_all_bridges),
        pystray.MenuItem("开启/同步个人微信桥接 18911", on_enable_bridge("wechat_config.json")),
        pystray.MenuItem("开启/同步 QQ 桥接 18912", on_enable_bridge("qq_config.json")),
        pystray.MenuItem("开启/同步工作微信桥接 18913", on_enable_bridge("wechat_config_work.json")),
        pystray.MenuItem("刷新桥接状态", on_refresh_bridges),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("启动全部（微信+QQ）", on_start),
        pystray.MenuItem("关闭服务", on_stop),
        pystray.MenuItem("重启服务", on_restart),
        pystray.MenuItem("设置", on_settings),
        pystray.MenuItem("AI 能力设置", on_settings),
        pystray.MenuItem("渠道管理", pystray.Menu(*channel_items)),
        pystray.MenuItem("定时任务", pystray.Menu(*(
            [pystray.MenuItem(
                str(j.get("label") or j.get("id")),
                _job_toggle(j.get("id")),
                checked=lambda item, jid=str(j.get("id")): _job_enabled(jid))
             for j in (ai_scheduler.load_jobs(force=True).get("jobs") or [])] or
            [pystray.MenuItem("（暂无定时任务，到面板新建）", None, enabled=False)]
        ) + [pystray.MenuItem("定时任务设置…", on_settings)])),
        pystray.MenuItem("打开日志目录", on_log),
        pystray.MenuItem("打开语音转写存档", on_open_voice_archive),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("退出托盘", on_quit),
    )


def main():
    try:
        os.remove(os.path.join(BASE_DIR, ".keeper_pause"))
    except Exception:
        pass
    ai_router.set_logger(log)
    log("托盘启动；LLM 自动回复：%s" % ("已接" if state["ai_ready"] else "未接（只提醒，等人工回复）"))

    icon_holder = [None]
    icon = pystray.Icon(
        "wb_auto_reply",
        make_icon((46, 160, 67)),
        "微信/QQ 自动客服",
        build_menu(icon_holder),
    )
    icon_holder[0] = icon

    threading.Thread(target=watchdog_loop, daemon=True).start()
    threading.Thread(target=bridge_status_loop, daemon=True).start()
    threading.Thread(target=queue_loop, args=(icon_holder,), daemon=True).start()
    threading.Thread(target=coworker_watchdog, daemon=True).start()
    threading.Thread(target=queue_exec_loop, daemon=True).start()

    def refresh():
        while True:
            try:
                with _lock:
                    missing = state["missing"]
                    ai = "LLM已接" if state["ai_ready"] else "LLM未接"
                if missing:
                    icon.icon = make_icon((220, 68, 55))
                else:
                    icon.icon = make_icon((46, 160, 67))
                icon.title = "微信/QQ 自动客服｜%s｜%s" % (state["msg"], ai)
            except Exception:
                pass
            time.sleep(5)

    threading.Thread(target=refresh, daemon=True).start()
    icon.run()


if __name__ == "__main__":
    main()
