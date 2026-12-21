# -*- coding: utf-8 -*-
"""微信『文件传输助手』发文件测试（前台激活 + UIA 开会话 + CF_HDROP 粘贴 + 回车 + 截图）。
用法: python -X utf8 wx_send_file.py <文件路径>
"""
import os, sys, time, struct, ctypes
from ctypes import wintypes
import uiautomation as auto
import win32clipboard
import numpy as np
from PIL import Image, ImageGrab

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
MEDIA = os.path.join(HERE, 'media_test')
os.makedirs(MEDIA, exist_ok=True)
import wechat_ai_bot as engine

u = ctypes.windll.user32
u.SetProcessDPIAware()


def set_clipboard_files(paths):
    lst = '\0'.join(os.path.abspath(p) for p in paths) + '\0\0'
    header = struct.pack('<IIIii', 20, 0, 0, 0, 1)
    raw = header + lst.encode('utf-16-le')
    for _ in range(30):
        try:
            win32clipboard.OpenClipboard(); break
        except Exception:
            time.sleep(0.05)
    else:
        return False
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32clipboard.CF_HDROP, raw)
        return True
    finally:
        win32clipboard.CloseClipboard()


def walk(root):
    out = []
    for c, d in auto.WalkControl(root, maxDepth=25):
        try:
            rr = c.BoundingRectangle
            if rr.right > rr.left:
                out.append((d, c, rr))
        except Exception:
            pass
    return out


def vclick(x, y):
    u.SetCursorPos(int(x), int(y)); time.sleep(0.15)
    u.mouse_event(0x0002, 0, 0, 0, 0); time.sleep(0.08)
    u.mouse_event(0x0004, 0, 0, 0, 0)


def getr(h):
    r = wintypes.RECT(); u.GetWindowRect(h, ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


def pick_wx_hwnd():
    """枚举可见微信窗口，优先标题=='微信'且尺寸合理的。"""
    cands = []
    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(h, l):
        if u.IsWindowVisible(h):
            t = ctypes.create_unicode_buffer(64)
            u.GetWindowTextW(h, t, 64)
            if t.value == '微信':
                r = wintypes.RECT(); u.GetWindowRect(h, ctypes.byref(r))
                if r.right - r.left >= 600:
                    cands.append((h, (r.left, r.top, r.right, r.bottom)))
        return True
    u.EnumWindows(cb, 0)
    return cands[0] if cands else None


def main():
    path = os.path.abspath(sys.argv[1])
    wx = pick_wx_hwnd()
    if not wx:
        print('未找到微信窗口'); return 2
    hwnd, _ = wx
    l, t, r, b = getr(hwnd)
    print('hwnd=%s rect=(%d,%d,%d,%d)' % (hex(hwnd), l, t, r, b))
    engine.activate_wechat(hwnd); time.sleep(0.8)

    # UIA 找文件传输助手
    root = auto.ControlFromHandle(hwnd)
    sessions = [x for x in walk(root) if x[1].ControlTypeName == 'ListItemControl']
    cand = [x for x in sessions if '文件传输助手' in (x[1].Name or '')]
    if not cand:
        print('未找到文件传输助手'); return 2
    d, c, rr = cand[0]
    print('打开 文件传输助手 rect=(%d,%d,%d,%d)' % (int(rr.left), int(rr.top), int(rr.right), int(rr.bottom)))
    # 点列表项偏左的名字/头像区域，并确认聊天区真正打开（能找到输入框才算）
    irr = None
    for attempt in range(5):
        engine.activate_wechat(hwnd); time.sleep(0.4)
        vclick(int(rr.left + 0.3 * (rr.right - rr.left)), (rr.top + rr.bottom) // 2)
        time.sleep(2.5)
        root = auto.ControlFromHandle(hwnd)
        inps = [x for x in walk(root) if x[1].ControlTypeName == 'EditControl' and x[2].bottom > b - 220 and x[2].left > l + 200]
        if inps:
            irr = inps[-1][2]
            break
        print('  第%d次未打开，重试...' % (attempt + 1))
    if irr is None:
        print('[x] 多次尝试仍未打开文件传输助手，跳过')
        return 2
    print('输入框 rect=(%d,%d,%d,%d)' % (int(irr.left), int(irr.top), int(irr.right), int(irr.bottom)))

    # 粘贴 + 回车
    set_clipboard_files([path]); time.sleep(0.2)
    engine.activate_wechat(hwnd); time.sleep(0.4)
    vclick((irr.left + irr.right) // 2, (irr.top + irr.bottom) // 2); time.sleep(0.2)
    u.keybd_event(0x11, 0, 0, 0); u.keybd_event(0x56, 0, 0, 0)
    time.sleep(0.03); u.keybd_event(0x56, 0, 2, 0); u.keybd_event(0x11, 0, 2, 0)
    time.sleep(2.5)
    # 截图（窗口在前台，用 ImageGrab 窗口区域）
    img = None
    try:
        img = ImageGrab.grab(bbox=(l, t, r, b))
    except Exception:
        pass
    if img:
        ext = os.path.splitext(os.path.basename(path))[1].lstrip('.').lower() or 'bin'
        img.save(os.path.join(MEDIA, 'wx_sent_%s.png' % ext))
        print('粘贴后截图 wx_sent_%s.png' % ext)
    u.keybd_event(0x0D, 0, 0, 0); time.sleep(0.03); u.keybd_event(0x0D, 0, 2, 0)
    time.sleep(1.8)
    img2 = None
    try:
        img2 = ImageGrab.grab(bbox=(l, t, r, b))
    except Exception:
        pass
    if img2:
        ext = os.path.splitext(os.path.basename(path))[1].lstrip('.').lower() or 'bin'
        img2.save(os.path.join(MEDIA, 'wx_after_%s.png' % ext))
        print('发送后截图 wx_after_%s.png' % ext)
    return 0


if __name__ == '__main__':
    sys.exit(main())
