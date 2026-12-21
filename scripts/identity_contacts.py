# -*- coding: utf-8 -*-
"""把窗口临时移到屏幕中央 → 点开头像读“我”页面 → 点通讯录刷好友列表 → 恢复原位。只读不改配置。"""
import ctypes, time, sys, json
from ctypes import wintypes
import uiautomation as auto
from PIL import ImageGrab
sys.path.insert(0, r"D:/Users/.workbuddy/2026-12-08-16-01-58/WeChat-AI-AutoReply")

u = ctypes.windll.user32
u.SetProcessDPIAware()
SW, SH = u.GetSystemMetrics(0), u.GetSystemMetrics(1)


def click(x, y):
    u.SetCursorPos(int(x), int(y)); time.sleep(0.12)
    u.mouse_event(0x0002, 0, 0, 0, 0); time.sleep(0.06)
    u.mouse_event(0x0004, 0, 0, 0, 0)


def esc():
    u.keybd_event(0x1B, 0, 0, 0); u.keybd_event(0x1B, 0, 2, 0); time.sleep(0.35)


def get_rect(h):
    r = wintypes.RECT(); u.GetWindowRect(h, ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


def set_rect(h, x, y):
    r = get_rect(h); w, hh = r[2]-r[0], r[3]-r[1]
    u.SetWindowPos(h, 0, x, y, 0, 0, 0x0001 | 0x0040)  # SWP_NOSIZE|NOACTIVATE
    time.sleep(0.3)
    return w, hh


def dump_nodes(hwnd, tag, only_named=True):
    root = auto.ControlFromHandle(hwnd)
    out = []
    for c, d in auto.WalkControl(root, maxDepth=30):
        try:
            nm = (c.Name or "").strip()
            r = c.BoundingRectangle
            if (not only_named or nm) and r.right > r.left:
                out.append((d, c.ControlTypeName, nm[:80], (int(r.left), int(r.top), int(r.right), int(r.bottom))))
        except Exception:
            pass
    return out


for hwnd, tag, hashv in ((0x80438, "W?", "1ecf524c"), (0x60a3a, "W?", "3ff245d8")):
    print("\n=================", hex(hwnd), "hash", hashv, "=================")
    orig = get_rect(hwnd)
    w, hh = set_rect(hwnd, 120, 60)
    u.SetForegroundWindow(hwnd); time.sleep(0.5)
    l, t = 120, 60
    # 1) 点左上角头像打开“我”侧栏
    click(l + 38, t + 62); time.sleep(1.0)
    nodes = dump_nodes(hwnd, tag)
    print("  [ME] 身份相关:")
    for d, ct, nm, rc in nodes:
        if any(k in nm for k in ("微信号", "昵称", "longsur", "ch_fan", "地区", "设置", "支付", "二维码")):
            print("    d{0} {1} {2!r} rect={3}".format(d, ct, nm, rc))
    img = ImageGrab.grab(bbox=(l, t, l + w, t + hh))
    p = rf"D:/Users/.workbuddy/2026-12-08-16-01-58/WeChat-AI-AutoReply/_full_me_{hashv}.png"
    img.save(p); print("  me screenshot:", p)
    esc()
    # 2) 点“通讯录”刷好友列表
    navs = [(ct, nm, rc) for d, ct, nm, rc in nodes if ct == "ButtonControl" and nm == "通讯录"]
    if navs:
        rc = navs[0][2]; click((rc[0]+rc[2])//2, (rc[1]+rc[3])//2); time.sleep(1.2)
        nodes2 = dump_nodes(hwnd, tag)
        print("  [CONTACTS] 好友/入口候选 (前60):")
        cnt = 0
        for d, ct, nm, rc in nodes2:
            if nm and d >= 12 and cnt < 60:
                print("    d{0} {1} {2!r} rect={3}".format(d, ct, nm, rc))
                cnt += 1
        img2 = ImageGrab.grab(bbox=(l, t, l + w, t + hh))
        p2 = rf"D:/Users/.workbuddy/2026-12-08-16-01-58/WeChat-AI-AutoReply/_full_contacts_{hashv}.png"
        img2.save(p2); print("  contacts screenshot:", p2)
    # 恢复原位
    u.SetWindowPos(hwnd, 0, orig[0], orig[1], 0, 0, 0x0001 | 0x0040)
    time.sleep(0.2)
    print("  restored rect:", get_rect(hwnd))

