# Source Generated with Decompyle++
# File: C:\Users\Administrator\.workbuddy\skills\自动微信QQ客服\scripts\wx_send_image.pyc (Python 3.12)

'''手动给指定微信好友发一张图片（剪贴板贴图 + 回车），复用引擎的会话核验与纠偏逻辑。

用法: python wx_send_image.py <好友名> <图片路径>
'''
import os
import sys
import io
import time
BASE = 'C:\\Users\\Administrator\\.workbuddy\\skills\\自动微信QQ客服\\scripts'
sys.path.insert(0, BASE)
os.environ.setdefault('WECHAT_BOT_CONFIG', os.path.join(BASE, 'wechat_config_work.json'))
os.environ.setdefault('WECHAT_BOT_INSTANCE', '0')
import wechat_ai_bot as bot
import win32clipboard
from PIL import Image

def set_clipboard_image(path):
    '''把图片以 CF_DIB 位图格式放进剪贴板（微信里 Ctrl+V 就是贴图）。'''
    im = Image.open(path).convert('RGB')
    buf = io.BytesIO()
    im.save(buf, 'BMP')
    data = buf.getvalue()[14:]
    for _ in range(30):
        try:
            win32clipboard.OpenClipboard()
        except Exception:
            time.sleep(0.05)
            continue
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32clipboard.CF_DIB, data)
        finally:
            win32clipboard.CloseClipboard()
        return True
    return False



def ensure_target_chat(hwnd, target):
    '''确保右侧聊天区就是 target；不是就点左侧会话列表切过去。返回 (layout, W, H) 或 None。'''
    (img, _rect, _scale) = bot.grab_wechat_window(hwnd)
    if not img:
        print('抓图失败')
        return None
    (W, H) = img.size
    layout = bot.compute_wechat_layout(W, H, img)
    rois = bot.get_wechat_roi_boxes(layout)
    (title, _) = bot.read_header_title_robust(img, layout, rois, target)
    if title and bot.is_name_matched_strict(title, [
        target])[0]:
        print('当前会话已是【%s】，直接发' % target)
        return (layout, W, H)
    print(f'''当前会话是【{title or '非目标'!s}】，切到【{target!s}】...''')
    bot.activate_wechat(hwnd)
    time.sleep(0.25)
    res = bot.ocr_crop_roi(img, rois['sidebar'], max_w = 800)
    sidebar_w = layout['sidebar_w']
    chat_start_x = layout['chat_start_x']
    found_y = None
    for b, txt, _sc in res:
        cx = (b[0][0] + b[1][0]) / 2
        cy = (b[0][1] + b[2][1]) / 2
        if sidebar_w <= cx <= chat_start_x:
            if layout['header_h'] + 5 <= cy <= H - 20:
                if bot.is_name_matched_strict(txt.strip(), [
                    target])[0]:
                    found_y = cy
                    break
    if found_y is None:
        print('左侧列表里没找到【%s】，放弃（防串发）' % target)
        return None
    click_x = int(sidebar_w + 0.45 * (chat_start_x - sidebar_w))
    bot.post_click_client_point(hwnd, click_x, int(found_y))
    time.sleep(0.4)
    (img2, _, _) = bot.grab_wechat_window(hwnd)
    if not img2:
        print('纠偏后抓图失败，放弃')
        return None
    (W2, H2) = img2.size
    layout2 = bot.compute_wechat_layout(W2, H2, img2)
    rois2 = bot.get_wechat_roi_boxes(layout2)
    (title2, _) = bot.read_header_title_robust(img2, layout2, rois2, target)
    if not title2 or not bot.is_name_matched_strict(title2, [
        target])[0]:
        print('纠偏后顶栏仍是【%s】，放弃（防串发）' % (title2 or '空'))
        return None
    print('已切到【%s】' % target)
    return (layout2, W2, H2)


def main():
    target = sys.argv[1] if len(sys.argv) > 1 else '山医命相卜'
    path = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else ''
    if not path or not os.path.isfile(path):
        print('图片不存在:', path)
        return 1
    bot.ensure_default_desktop()
    bot.init_ocr()
    (hwnd, _ver) = bot.get_wechat_hwnd()
    if not hwnd:
        print('没找到微信窗口（指纹不匹配）')
        return 1
    got = ensure_target_chat(hwnd, target)
    if not got:
        return 1
    (layout, W, H) = got
    if not set_clipboard_image(path):
        print('剪贴板写图失败')
        return 1
    time.sleep(0.2)
    orig = bot.user32.GetForegroundWindow()
    bot.activate_wechat(hwnd)
    time.sleep(0.25)
    if bot.user32.GetForegroundWindow() != hwnd:
        print('微信没拿到前台焦点，放弃')
        return 1
    input_safe_y = int(H - layout['input_h'] * 0.55)
    input_safe_x = int(layout['chat_start_x'] + 0.4 * (W - layout['chat_start_x']))
    bot.post_click_client_point(hwnd, input_safe_x, input_safe_y)
    time.sleep(0.15)
    if bot.user32.GetForegroundWindow() != hwnd:
        print('点输入框后焦点丢了，放弃')
        return 1
    bot.user32.keybd_event(17, 0, 0, 0)
    bot.user32.keybd_event(86, 0, 0, 0)
    time.sleep(0.03)
    bot.user32.keybd_event(86, 0, 2, 0)
    bot.user32.keybd_event(17, 0, 2, 0)
    time.sleep(2)
    bot.user32.keybd_event(13, 0, 0, 0)
    time.sleep(0.03)
    bot.user32.keybd_event(13, 0, 2, 0)
    time.sleep(2.5)
    bot.restore_user_foreground(orig, hwnd)
    (img_post, _, _) = bot.grab_wechat_window(hwnd)
    if img_post:
        out = os.path.join(os.environ.get('TEMP', BASE), 'wx_after_image.png')
        img_post.save(out)
        print('发送后截图:', out)
    print('图片已发给【%s】' % target)
    return 0

if __name__ == '__main__':
    sys.exit(main())
