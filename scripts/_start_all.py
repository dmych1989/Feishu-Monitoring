# -*- coding: utf-8 -*-
r"""
一键管理微信自动回复全套（桥接 + 引擎 + 唤醒器），后台常驻、日志落文件、不会弹黑框。

用法：
  .venv312\Scripts\python.exe scripts\_start_all.py            # 启动（工作号配置，默认）
  .venv312\Scripts\python.exe scripts\_start_all.py default    # 启动（默认配置 wechat_config.json）
  .venv312\Scripts\python.exe scripts\_start_all.py stop       # 停掉全部（引擎/桥接/转发器/QQ引擎/托盘）

防重复：启动前按「进程命令行里是否已有该脚本」判断，已在跑就跳过；
        两个引擎同时盯一个微信窗口会导致同一消息回复两次，务必只留一套。
子进程用 CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW 启动：
  - CREATE_NO_WINDOW：给一个「看不见的控制台」，venv 的 python.exe 再派生真实 python 时
    会继承这个隐形控制台，桌面就不会再弹出 python.exe 黑框。
  - 不要用 DETACHED_PROCESS：它会让子进程没有控制台可继承，于是自己新开一个黑框。
进程与当前 shell 无关，shell 关掉也照常常驻。

注：主引擎/转发器/托盘以 .pyc（源码丢失后由编译备份恢复的可运行版本）运行，
    桥接等其余组件用 .py 源码运行。
"""
import ctypes
import json
import os
import subprocess
import sys
import time

# 控制台/重定向场景（Windows GBK）遇到 emoji 会 UnicodeEncodeError，
# stop 命令在杀完进程后崩在最后一行 print，看起来像"停止失败"。强制 UTF-8 兜底。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VENV_PY = os.path.join(os.path.dirname(BASE_DIR), ".venv312", "Scripts", "python.exe")


def _reexec_in_venv():
    """解释器自愈：计划任务/看门狗/客服鸭/手动都可能用系统 python 跑本脚本，
    一律换成 .venv312 重跑自己。语音依赖（pilk/sherpa_onnx）只装在 venv，
    且两套解释器各拉一遍组件会造成全组件双开（同一消息回复两次的事故）。"""
    try:
        if not os.path.isfile(VENV_PY):
            return
        if os.path.normcase(os.path.abspath(sys.executable)) == \
                os.path.normcase(os.path.abspath(VENV_PY)):
            return
        os.execv(VENV_PY, [VENV_PY, os.path.abspath(__file__)] + sys.argv[1:])
    except Exception:
        pass


_reexec_in_venv()
PY = sys.executable
PYW = os.path.join(os.path.dirname(PY), "pythonw.exe")
if not os.path.exists(PYW):
    PYW = PY
FLAGS = subprocess.CREATE_NEW_PROCESS_GROUP | 0x08000000  # CREATE_NO_WINDOW
NO_WINDOW = 0x08000000
BREAKAWAY = 0x01000000  # CREATE_BREAKAWAY_FROM_JOB：脱离外层作业对象，命令退出时不被连带杀掉

import wb_accounts
QUEUE_DIR = wb_accounts.QUEUE_DIR  # 外部客服鸭契约队列目录（runtime_c\state），注入所有子进程

MANAGED = {
    "bridge": "wb_ai_bridge.py",
    "engine": "wechat_ai_bot.pyc",
    "qq_engine": "qq_ai_bot.pyc",
    "tray": "wb_tray.py",
    "waker": "wb_dm_waker.py",
    "monitor": "fb_friend_monitor.py",
    "voice_store": "wb_voice_store.py",
    "media_store": "wb_media_store.py",
    "channels_hub": "wb_channels_hub.py",
}


def _ps(cmd, timeout=60):
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", cmd],
            capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW,
            encoding="utf-8", errors="replace"
        )
        return (r.stdout or "")
    except Exception as e:
        print("⚠️ 调用 powershell 失败: %s" % e, flush=True)
        return ""


def script_running(script_name, extra=None):
    """按命令行判断脚本是否已在运行（比 pid 文件可靠，能发现别的会话启动的进程）
    extra: 额外要求命令行里出现的字符串（用于区分同脚本不同端口，如 QQ 桥接 18912）。
    查询失败（返回 None）时由调用方重试，避免瞬时失败被当成「未运行」而重复拉起。"""
    cmd = ("Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'python' } | "
           "Select-Object -ExpandProperty CommandLine")
    out = _ps(cmd, timeout=30)
    if not out:
        return None
    if extra:
        return (script_name in out) and (extra in out)
    return script_name in out


def script_running_retry(script_name, extra=None, tries=3):
    """查询 3 次：任一次确认在跑即跳过；全部查询失败才视为未运行（宁可少拉不重开）。"""
    for i in range(tries):
        r = script_running(script_name, extra)
        if r:
            return True
        if r is False:
            # 查询成功且没找到：再复查一次，两次都空才认定未运行
            r2 = script_running(script_name, extra)
            if r2:
                return True
            return False
        time.sleep(1.0)
    return False


def stop_all():
    cmd = ("Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'python' } | "
           "Where-Object { $_.CommandLine -match 'wechat_ai_bot|wb_ai_bridge|"
           "wx_wake_forwarder|qq_ai_bot|wb_tray|wx_engine_personal|wx_engine_work|"
           "wb_dm_waker|fb_friend_monitor|wb_voice_store|wb_media_store|wb_channels_hub' } | "
           "ForEach-Object { $_.ProcessId }")
    out = _ps(cmd)
    pids = [x.strip() for x in out.splitlines() if x.strip().isdigit()]
    if not pids:
        print("没有正在运行的组件", flush=True)
        return
    for pid in pids:
        _ps("Stop-Process -Id %s -Force -ErrorAction SilentlyContinue" % pid, timeout=20)
    print("[STOP] 已停止 %d 个进程: %s" % (len(pids), ", ".join(pids)), flush=True)


def _singleton_lock():
    """全局互斥锁：并发的 _start_all.py 必须排队执行。
    之前只有「检查→启动」而没有锁：两个 wb_tray 看门狗/手动与看门狗同时各拉一次，
    检查与启动之间存在竞态，导致整套组件被双开（2026-12-11 实测 6 组件 ×2）。
    双开后两个引擎抢同一个 QQ/微信窗口：重复回复、窗口被拖动/藏起、
    渲染子窗（Chrome_RenderWidgetHostHWND）WS_VISIBLE 失效 → QQ 窗口点不动。"""
    k32 = ctypes.windll.kernel32
    mtx = k32.CreateMutexW(None, False, "Global\\wb_start_all_lock")
    k32.WaitForSingleObject(mtx, 0xFFFFFFFF)  # INFINITE：排到前面的实例跑完再检查
    return mtx


def _dedupe():
    """清退重复组件：同一脚本+参数出现多个进程时只留最旧的一个
    （最旧者先到先得，规则稳定不随 pid 文件覆盖而翻转，避免反复互杀）。"""
    keep = set()
    for fn in os.listdir(BASE_DIR):
        if fn.startswith("_pid_") and fn.endswith(".txt"):
            try:
                with open(os.path.join(BASE_DIR, fn), encoding="utf-8") as f:
                    keep.add(int(f.read().strip()))
            except Exception:
                pass
    out = _ps(("Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'python' } | "
               "Where-Object { $_.CommandLine -match 'wechat_ai_bot|wb_ai_bridge|wx_wake_forwarder|"
               "qq_ai_bot|wb_tray|wx_engine_personal|wx_engine_work|wb_dm_waker|fb_friend_monitor|wb_voice_store|wb_media_store|wb_channels_hub' } | "
               "Select-Object ProcessId,ParentProcessId,CreationDate,CommandLine | "
               "ConvertTo-Json -Compress"), timeout=30)
    try:
        items = json.loads(out) if out.strip() else []
    except Exception:
        return
    if isinstance(items, dict):
        items = [items]
    groups = {}
    for it in items:
        parts = (it.get("CommandLine") or "").split()
        key = " ".join(parts[1:]) if len(parts) > 1 else (it.get("CommandLine") or "")
        groups.setdefault(key, []).append(it)
    for key, lst in groups.items():
        if len(lst) < 2:
            continue
        ids = set(it.get("ProcessId") for it in lst)
        # 虚拟环境 python.exe 是启动垫片，真实解释器是它的子进程：
        # 两者命令行去解释器后相同，但属同一逻辑实例，绝不能互杀
        units = [it for it in lst if it.get("ParentProcessId") not in ids]
        if len(units) < 2:
            continue
        # 保留顺序：_pid 文件记录者优先，其次最旧（先到先得）；只清多余的逻辑实例
        units.sort(key=lambda x: (0 if x.get("ProcessId") in keep else 1, x.get("CreationDate") or ""))
        for it in units[1:]:
            pid = it.get("ProcessId")
            # 连同它的子进程（真实解释器）一起清退，避免留孤儿
            for other in lst:
                if other.get("ParentProcessId") == pid:
                    _ps("Stop-Process -Id %s -Force -ErrorAction SilentlyContinue"
                        % other.get("ProcessId"), timeout=20)
            _ps("Stop-Process -Id %s -Force -ErrorAction SilentlyContinue" % pid, timeout=20)
            print("\U0001f9f9 已清退重复组件 pid=%s (%s)" % (pid, key), flush=True)


def _comp_lock(name):
    """每个组件一把全局互斥锁：把「检查→启动→写 pid」整段原子化，
    防止两个 _start_all.py 实例（手动 + 看门狗/授权巡查）同时各拉一份。"""
    k32 = ctypes.windll.kernel32
    mtx = k32.CreateMutexW(None, False, "Global\\wb_comp_lock_" + name)
    k32.WaitForSingleObject(mtx, 0xFFFFFFFF)
    return mtx


def start(tag, argv, env_extra=None, log_name=None, running_extra=None, gui=False):
    script = argv[0]
    # 检查串去掉扩展名：wb_tray.py / wb_tray.pyc 两种运行形态都能识别
    check_name = script.rsplit(".", 1)[0]
    mtx = _comp_lock("_".join([tag] + argv[1:]))
    try:
        if script_running_retry(check_name, running_extra):
            print("⏭ %s 已在运行，跳过（避免重复回复）" % tag, flush=True)
            return None
        env = dict(os.environ)
        env["WB_QUEUE_DIR"] = QUEUE_DIR
        if env_extra:
            env.update(env_extra)
        # stdout 重定向到日志文件时，子进程按 locale(GBK) 包装 stdout，
        # 一打印 emoji（如 🚀）就 UnicodeEncodeError 崩溃退出。强制 UTF-8。
        env.setdefault("PYTHONIOENCODING", "utf-8")
        exe = PYW if gui else PY
        log_path = os.path.join(BASE_DIR, log_name or ("%s_run.log" % tag))
        fout = open(log_path, "a", encoding="utf-8", errors="replace")
        # 优先带 BREAKAWAY 启动：脱离外层命令沙箱的作业对象，
        # 否则启动命令一退出组件会被连带杀掉（表现为"进程离奇消失、无崩溃日志"）。
        # 若所在环境禁止 breakaway，则回退普通启动。
        try:
            p = subprocess.Popen(
                [exe] + argv, cwd=BASE_DIR, env=env,
                stdout=fout, stderr=subprocess.STDOUT,
                creationflags=FLAGS | BREAKAWAY, close_fds=True
            )
        except OSError:
            p = subprocess.Popen(
                [exe] + argv, cwd=BASE_DIR, env=env,
                stdout=fout, stderr=subprocess.STDOUT,
                creationflags=FLAGS, close_fds=True
            )
        with open(os.path.join(BASE_DIR, "_pid_%s.txt" % tag), "w", encoding="utf-8") as f:
            f.write(str(p.pid))
        print("✅ %s 已启动 pid=%s" % (tag, p.pid), flush=True)
        return p
    finally:
        ctypes.windll.kernel32.ReleaseMutex(mtx)


def _kill_tree(pid):
    try:
        import psutil
        p = psutil.Process(pid)
        for c in p.children(recursive=True):
            try:
                c.kill()
            except Exception:
                pass
        p.kill()
    except Exception:
        pass


def _sync():
    """多账号并行同步：按 monitoring_enabled 启停各账号桥接+引擎，
    补齐托盘/私聊唤醒器/飞书好友监控，清退 legacy 垫片与未监控组件。"""
    import psutil
    import wb_accounts
    # Mirra 式 UIA 激活：微信/QQNT 检测到读屏标志即展开 UIA 树；幂等，重复执行无副作用。
    try:
        import uia_activate
        spi, narr = uia_activate.activate()
        print("UIA 激活完成（Mirra SPI 法）SPI=%s Narrator=%s" % (spi, narr), flush=True)
    except Exception as e:
        print("⚠️ UIA 激活失败: %s" % e, flush=True)

    wb_accounts.assign_slots()
    accts = wb_accounts.scan_accounts()
    mon = [a for a in accts if a["cfg"].get("monitoring_enabled", True)]
    want_engine = {a["id"] for a in mon}
    want_ports = {a["port"] for a in mon}

    # legacy 垫片（wx_engine_personal/wx_engine_work）命令行不含 wechat_ai_bot，
    # 会被误判缺岗而另起引擎导致同窗口双开，必须无条件清退。
    engines, bridges, shim_pids = [], [], []
    for p in psutil.process_iter(["name", "cmdline", "pid"]):
        try:
            n = (p.info.get("name") or "").lower()
            if n not in ("python.exe", "pythonw.exe"):
                continue
            parts = p.info.get("cmdline") or []
            cmd = " ".join(parts)
        except Exception:
            continue
        if "wx_engine_personal" in cmd or "wx_engine_work" in cmd:
            shim_pids.append(p.info["pid"])
        elif "wechat_ai_bot" in cmd or "qq_ai_bot" in cmd:
            cfgname = next((x for x in parts[1:] if x.endswith(".json")), None)
            engines.append((p.info["pid"], cfgname))
        elif "wb_ai_bridge" in cmd:
            port = next((int(x) for x in parts[1:] if x.isdigit()), None)
            bridges.append((p.info["pid"], port))

    for pid in shim_pids:
        _kill_tree(pid)
        print("⏹ 清退 legacy 垫片 pid=%s" % pid, flush=True)
    for pid, cfgname in engines:
        if cfgname not in want_engine:
            _kill_tree(pid)
            print("⏹ 停止未监控引擎 pid=%s cfg=%s" % (pid, cfgname), flush=True)
    for pid, port in bridges:
        if port not in want_ports:
            _kill_tree(pid)
            print("⏹ 停止未监控桥接 pid=%s port=%s" % (pid, port), flush=True)

    time.sleep(1.5)  # 等被杀进程退出，避免 start() 误判「已在跑」

    # 全局组件：设计版托盘（设置面板+多账号+状态徽章）+ 私聊唤醒器 + 飞书好友监控 + 语音转写存档
    start("tray", ["wb_tray.py"], log_name="wb_tray_run.log", gui=True)
    start("waker", ["wb_dm_waker.py"], log_name="wb_dm_waker_run.log")
    start("monitor", ["fb_friend_monitor.py"], log_name="fb_friend_monitor_run.log")
    start("voice_store", ["wb_voice_store.py"], log_name="wb_voice_store_run.log")
    start("media_store", ["wb_media_store.py"], log_name="wb_media_store_run.log")
    start("channels_hub", ["wb_channels_hub.py"], log_name="channels_hub_run.log", gui=True)

    # 各账号桥接（微信超时 300s，QQ 120s）
    for a in mon:
        port = a["port"]
        timeout = "300" if a["platform"] == "wechat" else "120"
        start("bridge_%d" % port, ["wb_ai_bridge.py", str(port), a["prefix"] or ""],
              env_extra={"WB_BRIDGE_TIMEOUT": timeout},
              log_name="bridge_%d_run.log" % port, running_extra=str(port))
    time.sleep(1.0)
    # 各账号引擎：pyc + argv cfg 文件名 + env 全路径配置 + 窗口实例号（个人0/工作1/其余2+）
    inst_extra = 2
    for a in mon:
        tag = "engine_%s" % os.path.splitext(a["id"])[0]
        if a["platform"] == "wechat":
            inst = wb_accounts.FIXED_INSTANCE.get(a["id"])
            if inst is None:
                inst = inst_extra
                inst_extra += 1
            # 2026-12-19 曹徽灰度：切到发送前强身份/热键窗口闸门薄壳；回滚见同名 .bak_caohui_20261219_0745
            start(tag, ["wechat_ai_bot_caohui_safe.py", a["id"]],
                  env_extra={"WECHAT_BOT_CONFIG": a["path"], "WECHAT_BOT_INSTANCE": str(inst)},
                  log_name="%s_run.log" % tag, running_extra=a["id"])
        else:
            # 2026-12-19 曹徽灰度：QQ 精确号/DB key/唯一私聊/顶栏/DB 锚点闸门；回滚见备份文件
            start(tag, ["qq_ai_bot_caohui_safe.py", a["id"]],
                  log_name="%s_run.log" % tag, running_extra=a["id"])
    print("✅ sync 完成：并行监控 %d 个账号 %s" % (
        len(mon), ", ".join(a["label"] for a in mon)), flush=True)


def main():
    arg = (sys.argv[1] if len(sys.argv) > 1 else "sync").strip().lower()
    if arg == "stop":
        stop_all()
        return
    mtx = _singleton_lock()
    try:
        _dedupe()
        _sync()  # sync 及 legacy 模式（work/default/qq/all）统一走多账号同步
    finally:
        ctypes.windll.kernel32.ReleaseMutex(mtx)


if __name__ == "__main__":
    main()
