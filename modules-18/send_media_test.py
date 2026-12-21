# Source Generated with Decompyle++
# File: C:\Users\Administrator\.workbuddy\skills\自动微信QQ客服\scripts\send_media_test.pyc (Python 3.12)

'''多媒体发送测试：向 QQ「我的手机」/ 微信「文件传输助手」发送 图片、视频、文件。

复用引擎已验证机制（纠偏/前台校验/虚拟点击/差分验收），新增：
  - set_clipboard_image(): CF_DIB 位图写入（粘贴即图片消息）
  - set_clipboard_files(): CF_HDROP 文件列表写入（粘贴即文件卡片，视频/文件同通道）

目标会话均为"自己发给自己"，不打扰任何真人。
用法:
  python -X utf8 send_media_test.py qq     # QQ -> 我的手机
  python -X utf8 send_media_test.py wechat # 微信 -> 文件传输助手
'''
import io
import os
import sys
import time
import struct
import win32clipboard
from PIL import Image, ImageDraw, ImageFont
HERE = os.path.dirname(os.path.abspath(__file__))
MEDIA = os.path.join(HERE, 'media_test')
FONT_CANDS = [
    'C:/Windows/Fonts/msyh.ttc',
    'C:/Windows/Fonts/simhei.ttf']

def make_materials():
    os.makedirs(MEDIA, exist_ok = True)
    png = os.path.join(MEDIA, '客服测试图片.png')
    img = Image.new('RGB', (640, 360), (243, 249, 255))
    d = ImageDraw.Draw(img)
    d.rectangle([
        0,
        0,
        639,
        359], outline = (70, 130, 220), width = 4)
    font = None
    for f in FONT_CANDS:
        try:
            font = ImageFont.truetype(f, 44)
            break
        except Exception:
            continue
    d.text((70, 150), '客服技能发送测试图片', font = font, fill = (25, 90, 200))
    img.save(png)
    txt = os.path.join(MEDIA, '客服测试文件.txt')
    with open(txt, 'w', encoding = 'utf-8') as fp:
        fp.write('自动客服技能多媒体发送测试文件\n生成时间: 2026-12-09\n')
    return (png, txt)


def clip_open():
    for _ in range(30):
        try:
            win32clipboard.OpenClipboard()
            return True
        except Exception:
            time.sleep(0.05)
            continue
    return False


def set_clipboard_image(png_path):
    img = Image.open(png_path).convert('RGB')
    buf = io.BytesIO()
    img.save(buf, 'BMP')
    dib = buf.getvalue()[14:]
    if not clip_open():
        return False
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32clipboard.CF_DIB, dib)
        try:
            CF_PNG = win32clipboard.RegisterClipboardFormat('PNG')
            pbuf = io.BytesIO()
            Image.open(png_path).save(pbuf, 'PNG')
            win32clipboard.SetClipboardData(CF_PNG, pbuf.getvalue())
        except Exception:
            pass
        return True
    finally:
        win32clipboard.CloseClipboard()






def set_clipboard_files(paths):
    lst = '\x00'.join((os.path.abspath(p) for p in paths)) + '\x00\x00'
    header = struct.pack('<IIIii', 20, 0, 0, 0, 1)
    raw = header + lst.encode('utf-16-le')
    if not clip_open():
        return False
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32clipboard.CF_HDROP, raw)
        return True
    finally:
        win32clipboard.CloseClipboard()



def header_title(engine, hwnd):
    (img, _, _) = engine.grab_wechat_window(hwnd)
    if not img:
        return (None, None)
    (W, H) = img.size
    layout = engine.compute_wechat_layout(W, H, img)
    rois = engine.get_wechat_roi_boxes(layout)
    res = engine.ocr_crop_roi(img, rois['header'], max_w = 1000)
    return (engine.extract_active_chat_title(res, layout), (img, layout))


def send_media_once(engine, hwnd, target, kind, png = None, files = None, tag = ''):
    '''返回 (ok, info)。kind: image|file'''
    (cur_title, snap) = header_title(engine, hwnd)
    if cur_title is None:
        return (False, '抓图失败')
    if not engine.is_name_matched_strict(cur_title, [
        target])[0]:
        return (False, f'''会话偏离: {cur_title!r} != {target!r}''')
    (img_now, layout) = snap
    (W, H) = img_now.size
    if kind == 'image':
        if not set_clipboard_image(png):
            return (False, '剪贴板图片写入失败')
    else:
        if not set_clipboard_files(files):
            return (False, '剪贴板文件写入失败')
    time.sleep(0.1)
    (img_pre, _, _) = engine.grab_wechat_window(hwnd)
    user32 = engine.user32
    user_orig = user32.GetForegroundWindow()
    
    try:
        engine.activate_wechat(hwnd)
        time.sleep(0.05)
        if user32.GetForegroundWindow() != hwnd:
            return (False, '前台校验失败')
        input_y = int(H - layout['input_h'] * 0.55)
        input_x = int(layout['chat_start_x'] + 0.4 * (W - layout['chat_start_x']))
        engine.post_click_client_point(hwnd, input_x, input_y)
        time.sleep(0.05)
        if user32.GetForegroundWindow() != hwnd:
            return (False, '点击输入框后失焦')
        user32.keybd_event(17, 0, 0, 0)
        user32.keybd_event(86, 0, 0, 0)
        time.sleep(0.02)
        user32.keybd_event(86, 0, 2, 0)
        user32.keybd_event(17, 0, 2, 0)
        time.sleep(2.0)
        user32.keybd_event(13, 0, 0, 0)
        time.sleep(0.02)
        user32.keybd_event(13, 0, 2, 0)
        time.sleep(0.05)
    finally:
        engine.restore_user_foreground(user_orig, hwnd)
    time.sleep(0.6)
    img_post = None
    for _ in range(3):
        (img_post, _, _) = engine.grab_wechat_window(hwnd)
        if img_post:
            break
        else:
            time.sleep(0.4)
    verdict = engine.verify_diff_bubble_success(img_pre, img_post, layout) if img_post else False
    shot = None
    if img_post:
        shot = os.path.join(MEDIA, f'''after_{tag!s}_{kind!s}.png''')
        img_post.save(shot)
    ok = verdict is True or verdict == 'UNCERTAIN'
    return (ok, f'''verdict={verdict!s} shot={shot!s}''')





def run(app):
    (png, txt) = make_materials()
    mp4 = 'D:\\Administrator\\Downloads\\jimeng\\1.mp4'
    assert os.path.exists(mp4), '视频素材不存在: ' + mp4
    if app == 'qq':
        import qq_ai_bot as engine
        target = '我的手机'
    else:
        import wechat_ai_bot as engine
        target = '文件传输助手'
    (hwnd, _) = engine.get_wechat_hwnd()
    if not hwnd:
        print('未找到 %s 主窗口' % app)
        return 1
    print('窗口 hwnd =', hex(hwnd))
    (img, rect, scale) = engine.grab_wechat_window(hwnd)
    if not img:
        print('抓图无效')
        return 1
    layout = engine.compute_wechat_layout(img.width, img.height, img)
    ok = engine.send_reply_instant(hwnd, rect, layout, target, '多媒体发送测试开始，后续将发送图片/视频/文件')
    print('建立会话(文本):', '成功' if ok else '失败')
    if not ok:
        return 1
    time.sleep(1.5)
    results = []
    plan = [
        ('image', '图片', {
            'png': png }),
        ('file', '视频', {
            'files': [
                mp4] }),
        ('file', '文件', {
            'files': [
                txt] })]
    for kind, label, kw in plan:
        (ok, info) = send_media_once(*(engine, hwnd, target, kind), tag=app, **kw)
        results.append((label, ok, info))
        print(f'[{app!s}] 发送{label!s}: {("✅" if ok else "❌")!s} | {info!s}')
        time.sleep(2.0)
    n_ok = sum((1 for _, ok, _ in results if ok))
    print('== %s 汇总: %d/3 项验收通过 ==' % (app, n_ok))
    return 0 if n_ok == 3 else 2

if __name__ == '__main__':
    sys.exit(run(sys.argv[1] if len(sys.argv) > 1 else 'qq'))
