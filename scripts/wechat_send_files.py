# -*- coding: utf-8 -*-
"""微信「文件传输助手」批量文件发送测试（UIA 开会话 + 剪贴板 CF_HDROP 粘贴 + 回车）。
用法: python -X utf8 wechat_send_files.py <文件1> [文件2 ...]
每步截图 media_test/wx_{序号}_{后缀}.png。
"""
import os, sys, time, struct, ctypes
from ctypes import wintypes
import uiautomation as auto
import win32clipboard
import numpy as np
from PIL import Image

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
            win32clipboard.OpenClipboard()
            break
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


def grab(hwnd):
    """PrintWindow 抓图 + 3 次重试 + 屏幕截取兜底。返回 PIL.Image 或 None。"""
    for _ in range(3):
        img, _, _ = engine.grab_wechat_window(hwnd)
        if img:
            return img
        time.sleep(0.4)
    try:
        l, t, r, b = getr(hwnd)
        if r > l and b > t:
            return ImageGrab.grab(bbox=(l, t, r, b))
    except Exception:
        pass
    return None


def diff_ratio(a, b, layout):
    if a is None or b is None:
        return 0.0
    A = np.asarray(a.convert('RGB'), dtype=int)
    B = np.asarray(b.convert('RGB'), dtype=int)
    y0 = layout['header_h']; y1 = int(A.shape[0] - layout['input_h'])
    x0 = layout['chat_start_x']
    w = min(A.shape[1], B.shape[1]) - x0
    if w <= 0:
        return 0.0
    subA, subB = A[y0:y1, x0:x0 + w], B[y0:y1, x0:x0 + w]
    return float((np.abs(subA - subB).mean(axis=2) > 24).mean())


def main(files):
    hwnd, _ = engine.get_wechat_hwnd()
    print('hwnd =', hex(hwnd))
    orig = getr(hwnd)
    u.SetForegroundWindow(hwnd); time.sleep(0.6)
    root = auto.ControlFromHandle(hwnd)
    l, t = orig[0], orig[1]
    nodes = walk(root)
    sessions = [x for x in nodes if x[1].ControlTypeName == 'ListItemControl'
                and x[2].left >= l + 60 and x[2].right <= l + 340 and (x[2].bottom - x[2].top) >= 50]
    cands = [x for x in sessions if '文件传输助手' in (x[1].Name or '')]
    if not cands:
        print('未找到文件传输助手，列表:', [(c.Name or '')[:20] for _, c, _ in sessions])
        return 2
    d, c, rr = cands[0]
    print('打开会话:', repr((c.Name or '')[:30]), (int(rr.left), int(rr.top), int(rr.right), int(rr.bottom)))
    vclick((rr.left + rr.right) // 2, (rr.top + rr.bottom) // 2)
    time.sleep(2.5)

    # 重建树，找输入框
    root = auto.ControlFromHandle(hwnd)
    nodes = walk(root)
    inps = [x for x in nodes if x[1].ControlTypeName == 'EditControl'
            and x[2].bottom > orig[3] - 220 and x[2].left > l + 200]
    if not inps:
        print('未找到输入框')
        return 2
    inp = inps[-1]
    irr = inp[2]
    print('输入框 rect:', (int(irr.left), int(irr.top), int(irr.right), int(irr.bottom)))

    img0, _, _ = engine.grab_wechat_window(hwnd)
    layout = engine.compute_wechat_layout(img0.width, img0.height, img0)
    results = []
    for i, fp in enumerate(files, 1):
        name = os.path.basename(fp)
        ext = os.path.splitext(name)[1].lower().lstrip('.')
        set_clipboard_files([fp]); time.sleep(0.15)
        img_pre = grab(hwnd)
        vclick((irr.left + irr.right) // 2, (irr.top + irr.bottom) // 2)
        time.sleep(0.15)
        u.keybd_event(0x11, 0, 0, 0); u.keybd_event(0x56, 0, 0, 0)
        time.sleep(0.02); u.keybd_event(0x56, 0, 2, 0); u.keybd_event(0x11, 0, 2, 0)
        time.sleep(2.2)
        img_paste = grab(hwnd)
        u.keybd_event(0x0D, 0, 0, 0); time.sleep(0.02); u.keybd_event(0x0D, 0, 2, 0)
        time.sleep(1.2)
        img_after = grab(hwnd)
        rp = diff_ratio(img_pre, img_paste, layout)
        rs = diff_ratio(img_paste, img_after, layout)
        shot = os.path.join(MEDIA, 'wx_%02d_%s.png' % (i, ext or 'bin'))
        if img_after: img_after.save(shot)
        paste_ok = rp > 0.002
        sent_ok = rs > 0.002
        results.append((ext, name, paste_ok, sent_ok))
        print('[%02d] %s %s | 粘贴:%s(%.3f) 发送:%s(%.3f) -> %s' % (
            i, ext or 'bin', name, '有' if paste_ok else '无', rp, '有' if sent_ok else '无', rs, shot))
        time.sleep(1.5)
    print('== 汇总 ==')
    for ext, name, p, s in results:
        print('  %-5s %-40s 粘贴%s 发送%s' % (ext, name[:40], 'OK' if p else 'FAIL', 'OK' if s else 'FAIL'))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
