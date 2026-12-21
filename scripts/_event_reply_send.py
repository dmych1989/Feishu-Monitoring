# -*- coding: utf-8 -*-
"""事件值守补发：把本条回复直接发到 914330990 链路测试会话（文本）。
复用 _qq_quad_send.py 实测逻辑：cua 激活 → OCR 动态定位会话行 → 顶栏核验 → 粘贴发送。
"""
import os, sys, time, ctypes
from ctypes import wintypes

HERE = r'E:\Soft\feishu\scripts'
sys.path.insert(0, HERE)
import qq_ai_bot as engine
import uiautomation as auto

u = ctypes.windll.user32
u.SetProcessDPIAware()

MSG = '收到收到，刚回了你哈。条幅一弄好马上发你。'
BAD_WORDS = ['HIGHTOP', 'ChatClaw', 'QQ邮箱提醒', '群助手', '汉唐-李丹丽', '小Q', '我的手机']


def find_qq():
    out = []
    def cb(h, _):
        if u.IsWindowVisible(h):
            cls = ctypes.create_unicode_buffer(128); u.GetClassNameW(h, cls, 128)
            t = ctypes.create_unicode_buffer(128); u.GetWindowTextW(h, t, 128)
            if t.value == 'QQ' and cls.value == 'Chrome_WidgetWin_1':
                r = wintypes.RECT(); u.GetWindowRect(h, ctypes.byref(r))
                out.append((int(r.right - r.left) * int(r.bottom - r.top), h))
        return True
    CMP = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    u.EnumWindows(CMP(cb), 0)
    out.sort(reverse=True)
    return out[0][1] if out else None


hwnd = find_qq()
assert hwnd, 'QQ 主窗不可见（可能收在托盘）'
print('QQ hwnd=%s' % hex(hwnd))


def activate():
    import subprocess
    exe = os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Programs', 'Cua', 'cua-driver', 'bin', 'cua-driver.exe')
    rw = wintypes.RECT(); u.GetWindowRect(hwnd, ctypes.byref(rw))
    import ctypes.wintypes as wt
    pidv = wt.DWORD(); u.GetWindowThreadProcessId(hwnd, ctypes.byref(pidv))
    if os.path.exists(exe):
        try:
            subprocess.run([exe, 'call', 'bring_to_front', '{"pid":%d}' % pidv.value],
                           capture_output=True, text=True, timeout=20,
                           creationflags=0x08000000 if os.name == 'nt' else 0)  # CREATE_NO_WINDOW，防弹黑框
            time.sleep(0.4)
        except Exception as e:
            print('  cua bring_to_front 失败:', e)
    for _ in range(3):
        u.keybd_event(0x12, 0, 0, 0); u.SetForegroundWindow(hwnd); u.keybd_event(0x12, 0, 2, 0)
        time.sleep(0.5)
        if u.GetForegroundWindow() == hwnd:
            return True
    return False


def getr():
    r = wintypes.RECT(); u.GetWindowRect(hwnd, ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


def real_click_win(wx, wy):
    l, t, _, _ = getr()
    old = wintypes.POINT(); u.GetCursorPos(ctypes.byref(old))
    u.SetCursorPos(l + int(wx) - 10, t + int(wy)); time.sleep(0.03)
    u.SetCursorPos(l + int(wx), t + int(wy)); time.sleep(0.08)
    u.mouse_event(0x02, 0, 0, 0, 0); time.sleep(0.05)
    u.mouse_event(0x04, 0, 0, 0, 0); time.sleep(0.08)
    u.SetCursorPos(old.x, old.y)


def grab(tag):
    for _ in range(3):
        img, _, _ = engine.grab_wechat_window(hwnd)
        if img:
            p = os.path.join(HERE, 'media_test', '_event_reply_%s.png' % tag)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            img.save(p)
            return img
        time.sleep(0.4)
    return None


def ocr(img):
    W, H = img.size
    return engine.ocr_crop_roi(img, (0, 0, W, H), max_w=1200)


def set_text(t):
    for _ in range(30):
        try:
            import win32clipboard
            win32clipboard.OpenClipboard(); break
        except Exception:
            time.sleep(0.05)
    import win32clipboard
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32clipboard.CF_UNICODETEXT, t)
    finally:
        win32clipboard.CloseClipboard()


def key(vk, mod=False):
    if mod:
        u.keybd_event(0x11, 0, 0, 0); time.sleep(0.03)
    u.keybd_event(vk, 0, 0, 0); time.sleep(0.03)
    u.keybd_event(vk, 0, 2, 0)
    if mod:
        u.keybd_event(0x11, 0, 2, 0)
    time.sleep(0.1)


ok = activate()
print('FOREGROUND:', ok)
assert ok, 'QQ 无法激活，放弃（防假死防误发）'

img = grab('base')
assert img, '抓图失败'
res = ocr(img)
W, H = img.size
fy = None
for b, txt, sc in res:
    cx = (b[0][0] + b[1][0]) / 2.0
    cy = (b[0][1] + b[2][1]) / 2.0
    if cx < 280 and 90 < cy < H - 30 and '链路测试' in txt:
        fy = cy
        break
assert fy is not None, '侧栏未找到链路测试会话行'
print('链路测试会话行 y=%d' % fy)
real_click_win(150, int(fy)); time.sleep(1.5)

img = grab('step1')
assert img, '抓图失败'
res = ocr(img); W, H = img.size
header = ' '.join(t for b, t, s in res if (b[0][0] + b[1][0]) / 2.0 >= 300 and (b[0][1] + b[2][1]) / 2.0 < 130)
print('顶栏OCR:', header[:100])
assert not any(bw in header for bw in BAD_WORDS), '顶栏是其他会话，熔断'
assert u.GetForegroundWindow() == hwnd, '点击后焦点脱失，熔断'
print('[ok] 已进入链路测试会话')

set_text(MSG); time.sleep(0.2)
real_click_win(500, 620); time.sleep(0.4)
assert u.GetForegroundWindow() == hwnd, '点输入框后焦点脱失，熔断'
key(0x56, mod=True); time.sleep(0.4); key(0x0D); time.sleep(1.2)
grab('sent')
print('SENT DONE:', MSG)
