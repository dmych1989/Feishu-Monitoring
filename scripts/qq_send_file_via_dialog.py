# -*- coding: utf-8 -*-
"""QQ 发文件完整闭环（全 PostMessage 后台点击，窗口内坐标，无 DPI 换算问题）。
流程: 清残留弹窗 -> 核对/切到我的手机 -> 点文件按钮 -> 系统对话框填路径 -> 点发送(1) -> 截图。
用法: python -X utf8 qq_send_file_via_dialog.py <文件路径> [目标=我的手机]
"""
import os, sys, time, ctypes
from ctypes import wintypes
import uiautomation as auto
import win32clipboard
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
MEDIA = os.path.join(HERE, 'media_test')
os.makedirs(MEDIA, exist_ok=True)
import qq_ai_bot as engine

u = ctypes.windll.user32
u.SetProcessDPIAware()


def getr(h):
    r = wintypes.RECT(); u.GetWindowRect(h, ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


def set_text(t):
    for _ in range(30):
        try:
            win32clipboard.OpenClipboard(); break
        except Exception:
            time.sleep(0.05)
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
    time.sleep(0.08)


def grab(hwnd):
    img, _, _ = engine.grab_wechat_window(hwnd)
    for _ in range(3):
        if img:
            return img
        time.sleep(0.4); img, _, _ = engine.grab_wechat_window(hwnd)
    return img


def header_title(img):
    W, H = img.size
    lay = engine.compute_wechat_layout(W, H, np.array(img))
    rois = engine.get_wechat_roi_boxes(lay)
    res = engine.ocr_crop_roi(img, rois['header'], max_w=1000)
    return engine.extract_active_chat_title(res, lay)


def buttons(hwnd):
    out = []
    root = auto.ControlFromHandle(hwnd)
    for c, d in auto.WalkControl(root, maxDepth=30):
        try:
            if c.ControlTypeName == 'ButtonControl':
                out.append(((c.Name or '').strip(), c.BoundingRectangle))
        except Exception:
            pass
    return out


def find_btn(hwnd, pred, retries=4):
    for _ in range(retries):
        for nm, rr in buttons(hwnd):
            if pred(nm):
                return nm, rr
        time.sleep(0.7)
    return None, None


def vclick(x, y):
    u.SetCursorPos(int(x), int(y)); time.sleep(0.15)
    u.mouse_event(0x0002, 0, 0, 0, 0); time.sleep(0.08)
    u.mouse_event(0x0004, 0, 0, 0, 0)


def phys_click(hwnd, client_x, client_y):
    """真实鼠标点击（需 QQ 在前台）。client 坐标换算屏幕坐标。"""
    for _ in range(3):
        if engine.activate_wechat(hwnd):
            break
        time.sleep(0.3)
    time.sleep(0.2)
    l, t, r, b = getr(hwnd)
    vclick(l + int(client_x), t + int(client_y))


def find_dialog():
    res = []
    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(h, l):
        if u.IsWindowVisible(h):
            cls = ctypes.create_unicode_buffer(256)
            u.GetClassNameW(h, cls, 256)
            if cls.value == '#32770':
                res.append(h)
        return True
    u.EnumWindows(cb, 0)
    return res[0] if res else None


def fill_and_open(path):
    for _ in range(60):
        dlg = find_dialog()
        if dlg:
            break
        time.sleep(0.1)
    if not dlg:
        print('  [x] 未出现文件对话框'); return False
    u.SetForegroundWindow(dlg); time.sleep(0.4)
    u.keybd_event(0x12, 0, 0, 0); u.keybd_event(0x4E, 0, 0, 0); u.keybd_event(0x4E, 0, 2, 0); u.keybd_event(0x12, 0, 2, 0)
    time.sleep(0.4)
    key(0x41, mod=True); time.sleep(0.08); key(0x2E)
    set_text(path); time.sleep(0.2); key(0x56, mod=True); time.sleep(0.6)
    u.keybd_event(0x0D, 0, 0, 0); time.sleep(0.03); u.keybd_event(0x0D, 0, 2, 0)
    time.sleep(1.5)
    return True


def main():
    path = os.path.abspath(sys.argv[1])
    target = sys.argv[2] if len(sys.argv) > 2 else '我的手机'
    hwnd, _ = engine.get_wechat_hwnd()
    l, t, r, b = getr(hwnd)
    print('hwnd=%s target=%s file=%s' % (hex(hwnd), target, os.path.basename(path)))
    engine.activate_wechat(hwnd); time.sleep(0.5)

    # 0) 若有残留发送确认弹窗（存在『发送(』且弹窗关闭按钮在 y>100），点关闭；绝不碰窗口右上角关闭
    has_modal = any(nm.startswith('发送(') for nm, _ in buttons(hwnd))
    if has_modal:
        nm, rr = find_btn(hwnd, lambda n: n == '关闭')
        if rr and (rr.top - t) > 100:
            cx = int((rr.left + rr.right) / 2 - l); cy = int((rr.top + rr.bottom) / 2 - t)
            engine.post_click_client_point(hwnd, cx, cy)
            print('  [i] 已关闭残留弹窗'); time.sleep(1.2)

    # 1) 核对当前会话标题
    img = grab(hwnd)
    if not img:
        print('  [x] 抓图失败'); return 2
    title = header_title(img)
    print('  当前顶栏=%r' % title)
    ok = engine.is_name_matched_strict(title, [target])[0]

    # 2) 若不是目标，OCR 侧栏定位并 PostMessage 点击
    if not ok:
        W, H = img.size
        lay = engine.compute_wechat_layout(W, H, np.array(img))
        rois = engine.get_wechat_roi_boxes(lay)
        res = engine.ocr_crop_roi(img, rois['sidebar'], max_w=800)
        sw, cs, hh = lay['sidebar_w'], lay['chat_start_x'], lay['header_h']
        fy = None
        for box, txt, sc in res:
            cx = (box[0][0] + box[1][0]) / 2.0
            cy = (box[0][1] + box[2][1]) / 2.0
            if sw <= cx <= cs and (hh + 5) <= cy <= (H - 20) and engine.is_name_matched_strict(txt.strip(), [target])[0]:
                fy = cy; break
        if fy is None:
            print('  [x] OCR未定位到', target); return 2
        engine.post_click_client_point(hwnd, int(sw + 0.45 * (cs - sw)), int(fy))
        time.sleep(2.0)
        # 复核
        img = grab(hwnd)
        title = header_title(img) if img else None
        ok = engine.is_name_matched_strict(title, [target])[0]
        print('  切后顶栏=%r 是否目标=%s' % (title, ok))
        if not ok:
            if img: img.save(os.path.join(MEDIA, '_qq_switch_fail.png'))
            print('  [x] 切会话未生效'); return 2

    # 3) 点『文件』按钮（真实鼠标，需前台；UIA 屏幕坐标优先，固定客户区坐标兜底）
    time.sleep(1.0)
    nm, rr = find_btn(hwnd, lambda n: n == '文件' or (n.startswith('文件') and '弹出' not in n), retries=10)
    if rr:
        cx = int((rr.left + rr.right) / 2 - l); cy = int((rr.top + rr.bottom) / 2 - t)
        print('  文件按钮 client=(%d,%d)' % (cx, cy))
    else:
        cx, cy = 344, 680
        print('  [i] UIA未读到文件按钮，用固定客户区坐标 (344,680)')
    phys_click(hwnd, cx, cy)
    time.sleep(0.8)

    # 4) 对话框填路径
    if not fill_and_open(path):
        return 2
    print('  [ok] 对话框已打开')

    # 5) 点『发送(1)』（真实鼠标）
    time.sleep(0.8)
    nm, rr = find_btn(hwnd, lambda n: n.startswith('发送('))
    if rr:
        cx = int((rr.left + rr.right) / 2 - l); cy = int((rr.top + rr.bottom) / 2 - t)
    else:
        cx, cy = 395, 557
        print('  [i] UIA未读到发送按钮，用固定客户区坐标 (395,557)')
    phys_click(hwnd, cx, cy)
    time.sleep(1.4)
    print('  已点发送(1)')

    # 6) 截图验收
    img2 = grab(hwnd)
    if img2:
        img2.save(os.path.join(MEDIA, '_qq_sent_result.png'))
        print('  结果截图 _qq_sent_result.png')
    return 0


if __name__ == '__main__':
    sys.exit(main())
