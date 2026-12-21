# -*- coding: utf-8 -*-
"""发送期窗口固定与停靠（SKILL.md §5.11）。

规则（2026-12-18 曹徽定）：
  1. 拉起后窗口自动固定右下角，尺寸固定 1800高x400宽（W=400, H=1800, Margin=8）。
     固定后自动点击一律用固定坐标（screen_point 换算），不再逐次猜窗口位置。
  2. 微信从托盘拉起和关闭到托盘只准快捷键（Ctrl+Alt+9 / Ctrl+Alt+W），
     禁止 WxShowTray/WxCloseToTray API 兜底（混用会 toggle 失步）。
  3. 选窗自动忽略 296×388 微信登录窗口（拿不到画面）；两号同显禁止固定（防串号）。

用法：
    from window_dock import DockSession
    with DockSession("wx_work") as s:          # 热键拉起 → dock 右下角
        pt = s.screen_point(200, 1700)         # 窗口内相对坐标 → 绝对屏幕坐标（固定）
        ...固定坐标点击发送...
    # 退出：Undock 取消置顶 → 热键收回托盘

自检：python window_dock.py --selftest
"""
import ctypes
import ctypes.wintypes
import json
import os
import subprocess
import sys
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PS1 = os.path.join(BASE_DIR, "window_dock.ps1")

# 2026-12-18 定案：1800高x400宽
DEFAULT_W = 400
DEFAULT_H = 1800
DEFAULT_MARGIN = 8

# 热键定案（§5.1）：QQ Ctrl+Alt+X；微信号ch_fanqiang Ctrl+Alt+9；微信号longsurvivalnodie Ctrl+Alt+W
# 全部 toggle 式：再按一次收回。keybd_event 全按下→60ms→反序抬起。
VK_CTRL, VK_MENU = 0x11, 0x12
CHANNELS = {
    "wx": {
        "label": "微信号longsurvivalnodie",
        "procs": ("Weixin", "WeChat"),
        "classes": ("Qt51514QWindowIcon", "WeChatMainWndForPC"),
        "titles": ("微信", "Weixin"),
        "hotkey": (VK_CTRL, VK_MENU, 0x57),        # Ctrl+Alt+W
        "hotkey_hint": "Ctrl+Alt+W",
    },
    "wx_work": {
        "label": "微信号ch_fanqiang",
        "procs": ("Weixin", "WeChat"),
        "classes": ("Qt51514QWindowIcon", "WeChatMainWndForPC"),
        "titles": ("微信", "Weixin"),
        "hotkey": (VK_CTRL, VK_MENU, 0x39),        # Ctrl+Alt+9
        "hotkey_hint": "Ctrl+Alt+9",
    },
    "qq": {
        "label": "QQ",
        "procs": ("QQ",),
        "classes": ("Chrome_WidgetWin_1",),
        "titles": ("QQ",),
        "hotkey": (VK_CTRL, VK_MENU, 0x58),        # Ctrl+Alt+X
        "hotkey_hint": "Ctrl+Alt+X",
    },
}

_k32 = ctypes.windll.kernel32
_u32 = ctypes.windll.user32


def log(msg):
    print("[window_dock] %s" % msg, flush=True)


# ---------- 窗口探测（忽略 296×388 登录窗；只认可见主窗） ----------

def _is_login_window(w, h):
    """296×388 微信登录窗口（拿不到画面），自动忽略。"""
    return ((abs(w - 296) <= 10 and abs(h - 388) <= 10) or
            (abs(w - 388) <= 10 and abs(h - 296) <= 10))


def visible_window(channel):
    """返回该渠道可见主窗 (hwnd, l, t, r, b) 或 None。微信双号同显 → RuntimeError。"""
    ch = CHANNELS[channel]
    found = []

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

    def cb(h, _l):
        cls = ctypes.create_unicode_buffer(256)
        _u32.GetClassNameW(h, cls, 256)
        if cls.value not in ch["classes"]:
            return 1
        title = ctypes.create_unicode_buffer(256)
        _u32.GetWindowTextW(h, title, 256)
        if title.value not in ch["titles"]:
            return 1
        if not _u32.IsWindowVisible(h):
            return 1
        pid = ctypes.c_ulong()
        _u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        try:
            import psutil
            proc = psutil.Process(pid.value).name().lower().replace(".exe", "")
        except Exception:
            return 1
        if proc not in tuple(p.lower() for p in ch["procs"]):
            return 1
        r = ctypes.wintypes.RECT()
        _u32.GetWindowRect(h, ctypes.byref(r))
        w, hh = r.right - r.left, r.bottom - r.top
        if _is_login_window(w, hh):          # 忽略 296×388 登录窗
            return 1
        if w < 300 or hh < 300:              # 排除迷你窗/弹窗
            return 1
        found.append((h, r.left, r.top, r.right, r.bottom, w * hh))
        return 1

    _u32.EnumWindows(WNDENUMPROC(cb), 0)
    if not found:
        return None
    if channel != "qq" and len(found) > 1:
        raise RuntimeError("两个微信主窗同时可见，禁止固定（防串号，§5.11）")
    found.sort(key=lambda x: x[5], reverse=True)
    return found[0][:5]


# ---------- 热键（微信拉起/收回唯一通道） ----------

def send_hotkey(vks):
    """keybd_event：全按下 → 60ms → 反序抬起（同 wb_tray._send_hotkey）。"""
    for vk in vks:
        _k32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.06)
    for vk in reversed(vks):
        _k32.keybd_event(vk, 0, 2, 0)  # KEYEVENTF_KEYUP


# ---------- window_dock.ps1 调用 ----------

def _ps(action, channel=None, width=None, height=None, margin=None):
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
           "-File", PS1, "-Action", action]
    if channel:
        cmd += ["-Channel", channel]
    for k, v in (("Width", width), ("Height", height), ("Margin", margin)):
        if v is not None:
            cmd += ["-%s" % k, str(v)]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=0x08000000 if os.name == "nt" else 0)  # CREATE_NO_WINDOW，防弹黑框
    out = (p.stdout or "").strip()
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    return {"ok": False, "error": "window_dock.ps1 无 JSON 输出: %s / %s" % (out[:200], (p.stderr or "")[:200])}


def raise_only(channel, timeout=6.0):
    """只拉起（已可见则不动，防止 toggle 把人正用的窗口藏了）。返回可见窗信息。"""
    ch = CHANNELS[channel]
    vis = visible_window(channel)
    if vis:
        return vis
    send_hotkey(ch["hotkey"])
    deadline = time.time() + timeout
    waited = 0.0
    while time.time() < deadline:
        time.sleep(0.25)
        waited += 0.25
        vis = visible_window(channel)
        if vis:
            return vis
        # 首按无效先补按一次（§5.1），仍不行停下回报（fail-closed）
        if abs(waited - 3.0) < 0.13:
            log("%s 首按 %s 未拉起，补按一次" % (ch["label"], ch["hotkey_hint"]))
            send_hotkey(ch["hotkey"])
    raise RuntimeError("%s 热键 %s 拉起失败，停下回报（不走 API 兜底）" % (ch["label"], ch["hotkey_hint"]))


def hide_only(channel, timeout=4.0):
    """只用热键收回托盘（微信铁律：关闭到托盘只准快捷键）。失败也不走 API 兜底。"""
    ch = CHANNELS[channel]
    if not visible_window(channel):
        return True
    send_hotkey(ch["hotkey"])
    deadline = time.time() + timeout
    waited = 0.0
    while time.time() < deadline:
        time.sleep(0.25)
        waited += 0.25
        if not visible_window(channel):
            return True
        if abs(waited - 2.0) < 0.13:
            log("%s 收回首按未生效，补按一次" % ch["label"])
            send_hotkey(ch["hotkey"])
    log("⚠️ %s 热键收回失败（%s），按铁律不走 API 兜底，窗口仍可见" % (ch["label"], ch["hotkey_hint"]))
    return False


# ---------- DockSession：热键拉起 → dock 右下角 → 固定坐标 → undock → 热键收回 ----------

class DockSession(object):
    """发送期一次性窗口固定。with 退出时自动 Undock + 热键收回托盘。"""

    def __init__(self, channel, width=DEFAULT_W, height=DEFAULT_H,
                 margin=DEFAULT_MARGIN, strict=False, keep_visible=False):
        if channel not in CHANNELS:
            raise ValueError("未知渠道: %s" % channel)
        self.channel = channel
        self.width = width
        self.height = height
        self.margin = margin
        self.strict = strict        # True：窗口被应用钳制尺寸时 fail-closed
        self.keep_visible = keep_visible  # True：退出时不收回（调试用）
        self.rect = None            # dock 后 (l, t, r, b)
        self.matched = None         # 实际尺寸 == 请求尺寸

    def __enter__(self):
        raise_only(self.channel)
        r = _ps("DockRightBottom", self.channel, self.width, self.height, self.margin)
        if not r.get("ok"):
            raise RuntimeError("dock 失败: %s" % r.get("error"))
        self.rect = tuple(r["rect"])
        self.matched = bool(r.get("matched"))
        if not self.matched:
            log("⚠️ %s 尺寸被应用钳制：请求 %dx%d → 实际 %dx%d（fixed 坐标仍按 rect 换算）" % (
                CHANNELS[self.channel]["label"], self.width, self.height,
                r["actual"]["w"], r["actual"]["h"]))
            if self.strict:
                raise RuntimeError("dock 尺寸不匹配（strict 模式）")
        log("%s 固定右下角 rect=%s（%dx%d）" % (CHANNELS[self.channel]["label"], self.rect,
                                              self.rect[2] - self.rect[0], self.rect[3] - self.rect[1]))
        return self

    def __exit__(self, exc_type, exc, tb):
        errs = []
        try:
            r = _ps("Undock", self.channel)
            if not r.get("ok"):
                errs.append("Undock 失败: %s" % r.get("error"))
        except Exception as e:
            errs.append("Undock 异常: %s" % e)
        if not self.keep_visible:
            if not hide_only(self.channel):
                errs.append("热键收回失败")
        for e in errs:
            log("⚠️ " + e)
        if exc_type is None and errs:
            raise RuntimeError("；".join(errs))   # 有异常时不掩盖原异常
        return False

    def screen_point(self, rel_x, rel_y):
        """窗口内相对坐标 → 绝对屏幕坐标。窗口固定后该坐标恒定，可直接固定点击。"""
        if self.rect is None:
            raise RuntimeError("尚未 dock")
        return (self.rect[0] + rel_x, self.rect[1] + rel_y)


# ---------- 自检 ----------

def _selftest():
    fails = []

    def check(name, got, want):
        ok = got == want
        if not ok:
            fails.append("%s: got %r want %r" % (name, got, want))
        print("%-28s %s  got=%r want=%r" % (name, "ok" if ok else "FAIL", got, want))

    # 登录窗谓词
    check("login 296x388", _is_login_window(296, 388), True)
    check("login 388x296", _is_login_window(388, 296), True)
    check("login 300x400", _is_login_window(300, 400), False)
    check("login 823x956", _is_login_window(823, 956), False)
    # 右下角锚定几何（1800高 > 屏高 1440 也必须锚定右下角）
    workR, workB, m = 2560, 1440, 8
    x = workR - m - DEFAULT_W
    y = workB - m - DEFAULT_H
    check("x_400x1800", x, 2152)
    check("y_400x1800", y, -368)
    check("anchor_right", x + DEFAULT_W + m, workR)
    check("anchor_bottom", y + DEFAULT_H + m, workB)
    # screen_point 换算
    s = DockSession.__new__(DockSession)
    s.rect = (x, y, x + DEFAULT_W, y + DEFAULT_H)
    check("screen_point(200,1700)", s.screen_point(200, 1700), (x + 200, y + 1700))
    # 渠道表
    check("hotkey wx", CHANNELS["wx"]["hotkey_hint"], "Ctrl+Alt+W")
    check("hotkey wx_work", CHANNELS["wx_work"]["hotkey_hint"], "Ctrl+Alt+9")
    check("hotkey qq", CHANNELS["qq"]["hotkey_hint"], "Ctrl+Alt+X")
    # ps1 存在 + 几何自检调用
    check("ps1 exists", os.path.isfile(PS1), True)
    r = _ps("SelfTest")
    check("ps1 SelfTest", bool(r.get("ok")), True)

    print("\n%s" % ("全部通过" if not fails else "FAIL:\n" + "\n".join(fails)))
    return 0 if not fails else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(_selftest())
    print(__doc__)
