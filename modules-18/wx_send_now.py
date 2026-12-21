# Source Generated with Decompyle++
# File: C:\Users\Administrator\.workbuddy\skills\自动微信QQ客服\scripts\wx_send_now.pyc (Python 3.12)

'''手动给指定微信好友发一条消息（复用引擎的发送与验收逻辑）。'''
import os
import sys
BASE = 'C:\\Users\\Administrator\\.workbuddy\\skills\\自动微信QQ客服\\scripts'
sys.path.insert(0, BASE)
os.environ.setdefault('WECHAT_BOT_CONFIG', os.path.join(BASE, 'wechat_config_work.json'))
os.environ.setdefault('WECHAT_BOT_INSTANCE', '0')
import wechat_ai_bot as bot
target = sys.argv[1] if len(sys.argv) > 1 else '山医命相卜'
reply = sys.argv[2] if len(sys.argv) > 2 else ''
if not reply:
    print('没给回复内容')
    sys.exit(1)
bot.ensure_default_desktop()
bot.init_ocr()
(hwnd, ver) = bot.get_wechat_hwnd()
if not hwnd:
    print('没找到微信窗口（指纹不匹配）')
    sys.exit(1)
(img, rect, scale) = bot.grab_wechat_window(hwnd)
if not img:
    print('抓图失败')
    sys.exit(1)
(W, H) = img.size
layout = bot.compute_wechat_layout(W, H, img)
ok = bot.send_reply_instant(hwnd, rect, layout, target, reply)
print('发送结果:', ok)
