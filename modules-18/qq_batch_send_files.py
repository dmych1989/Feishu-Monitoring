# Source Generated with Decompyle++
# File: C:\Users\Administrator\.workbuddy\skills\自动微信QQ客服\scripts\qq_batch_send_files.pyc (Python 3.12)

'''QQ 批量发文件：文件按钮 -> 系统对话框填路径 -> 点发送(1) -> 截图验收。

安全铁律（2026-12-09 教训）：测试文件只允许发给「我的手机」/「文件传输助手」。
若当前会话是真实好友，默认拒绝发送，必须显式加 --allow-real-contact 才放行。
'''
import ctypes
import time
import os
import sys
from ctypes import wintypes
import win32clipboard
import uiautomation as auto
from PIL import Image
u = ctypes.windll.user32
u.SetProcessDPIAware()
HERE = os.path.dirname(os.path.abspath(__file__))
MEDIA = os.path.join(HERE, 'media_test')
SAFE_TARGETS = [
    '我的手机',
    '文件传输助手',
    '我的电脑']
ALLOW_REAL = '--allow-real-contact' in sys.argv
FILES = [
    ('D:\\Administrator\\Downloads\\121 (1).pdf', 'pdf'),
    ('D:\\Administrator\\Downloads\\2022输入域名-端口号-网盘账号密码.xlsx', 'xlsx'),
    ('D:\\Administrator\\Downloads\\与智同行ERP-源码包.zip', 'zip'),
    ('D:\\Administrator\\Downloads\\鸡蛋计数器演示视频HIGHTOP.mp4', 'mp4'),
    ('D:\\Administrator\\Downloads\\dayin.apk', 'apk')]

def key(vk, mod=False):
    if mod:
        u.keybd_event(17, 0, 0, 0)
        time.sleep(0.03)
    u.keybd_event(vk, 0, 0, 0)
    time.sleep(0.03)
    u.keybd_event(vk, 0, 2, 0)
    if mod:
        u.keybd_event(17, 0, 2, 0)
    time.sleep(0.08)


def set_text(t):
    for _ in range(40):
        try:
            win32clipboard.OpenClipboard()
        except Exception:
            time.sleep(0.05)
            continue
        break
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32clipboard.CF_UNICODETEXT, t)
    except:
        win32clipboard.CloseClipboard()
        raise
    win32clipboard.CloseClipboard()
    return None



def find_qq():
    res = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def cb(h, l):
        if u.IsWindowVisible(h):
            bb = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(h, bb, 256)
            if bb.value == 'QQ':
                r = wintypes.RECT()
                u.GetWindowRect(h, ctypes.byref(r))
                res.append((int(h), r.left, r.top, r.right, r.bottom))
        return True

    u.EnumWindows(cb, 0)
    if res:
        return res[0]


def find_dialog():
    res = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def cb(h, l):
        if u.IsWindowVisible(h):
            cl = ctypes.create_unicode_buffer(256)
            u.GetClassNameW(h, cl, 256)
            if cl.value == '#32770':
                res.append(int(h))
        return True

    u.EnumWindows(cb, 0)
    if res:
        return res[0]


def click_abs(x, y):
    u.SetCursorPos(int(x), int(y))
    time.sleep(0.2)
    u.mouse_event(2, 0, 0, 0, 0)
    time.sleep(0.08)
    u.mouse_event(4, 0, 0, 0, 0)


def get_current_session(hwnd, l, t):
    '''读当前聊天窗口标题（顶栏 y≈40~110 的 TextControl），用于安全校验。'''

    try:
        root = auto.ControlFromHandle(hwnd)
        best = None
        for c, d in auto.WalkControl(root, maxDepth = 40):
            try:
                if c.ControlTypeName not in ('TextControl', 'HyperlinkControl'):
                    continue
                r = c.BoundingRectangle
                if not t + 40 <= r.top <= t + 110:
                    continue
                if not r.left >= l + 260:
                    continue
                nm = (c.Name or '').strip()
                if nm:
                    if best is None or len(nm) > len(best):
                        best = nm
            except Exception:
                continue
        return best or ''
    except Exception:
        return ''


def check_target(hwnd, l, t):
    '''安全闸门：非安全会话且未加 --allow-real-contact 时拒绝发送。'''
    title = get_current_session(hwnd, l, t)
    print('  [会话]', title or '(读不到)')
    if any((s in title for s in SAFE_TARGETS)):
        return True
    if ALLOW_REAL:
        print('  [!] 目标是真实联系人，已被 --allow-real-contact 放行')
        return True
    print('  [x] 安全拦截：当前会话不是 %s，测试文件禁止发给真实好友' % '/'.join(SAFE_TARGETS))
    print('      如确需发送，请手动确认后加参数 --allow-real-contact 重跑')
    return False


def find_send_btn(hwnd, l, t):
    root = auto.ControlFromHandle(hwnd)
    for c, d in auto.WalkControl(root, maxDepth = 40):
        try:
            if c.ControlTypeName == 'ButtonControl':
                nm = (c.Name or '').strip()
                if nm.startswith('发送('):
                    r = c.BoundingRectangle
                    return (int((r.left + r.right) / 2 - l), int((r.top + r.bottom) / 2 - t))
        except Exception:
            continue
    return (388, 554)


def shot(hwnd, l, t, rr, b, tag):
    from PIL import ImageGrab
    p = os.path.join(MEDIA, '_qq_%s.png' % tag)

    try:
        ImageGrab.grab(bbox = (l, t, rr, b)).save(p)
        print('  [shot]', os.path.basename(p))
        return None
    except Exception as e:
        print('  [shot err]', e)
        return None



def send_one(path, tag):
    print(f'''===== {tag!s} : {os.path.basename(path)!s}''')
    if not os.path.exists(path):
        print('  [x] 文件不存在')
        return None
    q = find_qq()
    if not q:
        print('  [x] QQ 窗口不存在')
        return None
    (hwnd, l, t, rr, b) = q
    u.ShowWindow(hwnd, 9)
    u.SetForegroundWindow(hwnd)
    time.sleep(0.5)
    if not check_target(hwnd, l, t):
        return None
    click_abs(l + 380, t + 680)
    dlg = None
    for _ in range(40):
        dlg = find_dialog()
        if dlg:
            break
        time.sleep(0.1)
    if not dlg:
        print('  [x] 未出现文件对话框')
        shot(hwnd, l, t, rr, b, tag + '_nodlg')
        return None
    time.sleep(0.3)
    u.SetForegroundWindow(dlg)
    time.sleep(0.4)
    u.keybd_event(18, 0, 0, 0)
    u.keybd_event(78, 0, 0, 0)
    u.keybd_event(78, 0, 2, 0)
    u.keybd_event(18, 0, 2, 0)
    time.sleep(0.4)
    key(65, mod = True)
    time.sleep(0.05)
    key(46)
    set_text(path)
    time.sleep(0.2)
    key(86, mod = True)
    time.sleep(0.6)
    u.keybd_event(13, 0, 0, 0)
    time.sleep(0.03)
    u.keybd_event(13, 0, 2, 0)
    time.sleep(1.8)
    (sx, sy) = (388, 554)
    for _ in range(20):
        (sx, sy) = find_send_btn(hwnd, l, t)
        if sx:
            break
        time.sleep(0.3)
    click_abs(l + sx, t + sy)
    time.sleep(3.0)
    shot(hwnd, l, t, rr, b, tag)


def main():
    if '--check' in sys.argv:
        q = find_qq()
        if not q:
            print('[x] QQ 窗口不存在')
            return None
        (hwnd, l, t, rr, b) = q
        print('[QQ] hwnd=%s rect=(%d,%d,%d,%d)' % (hex(hwnd), l, t, rr, b))
        print('[当前会话]', get_current_session(hwnd, l, t) or '(读不到)')
        return None
    if '--dry-run' in sys.argv:
        q = find_qq()
        if not q:
            print('[x] QQ 窗口不存在')
            return None
        (hwnd, l, t, rr, b) = q
        ok = check_target(hwnd, l, t)
        if ok:
            print('[dry-run] 安全闸门 = %s（未发送任何文件）' % '放行')
            return None
        print('[dry-run] 安全闸门 = %s（未发送任何文件）' % '拦截')
        return None
    for path, tag in FILES:
        send_one(path, tag)
        time.sleep(2.0)
    print('ALL DONE')

if __name__ == '__main__':
    main()
