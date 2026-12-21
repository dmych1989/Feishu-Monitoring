# -*- coding: utf-8 -*-
"""手动给指定微信好友发一条消息（复用引擎的发送与验收逻辑）。"""
import os
import sys

BASE = r"E:\Soft\feishu\scripts"  # 2026-12-16：原指向 workbuddy 旧目录（其 wechat_ai_bot.py 已损坏），改现役目录
sys.path.insert(0, BASE)
os.environ.setdefault("WECHAT_BOT_CONFIG", os.path.join(BASE, "wechat_config_work.json"))
os.environ.setdefault("WECHAT_BOT_INSTANCE", "0")

# 2026-12-16：scripts\wechat_ai_bot.py 是残缺参考件（行145-149缺失），
# 直接 import 会 SyntaxError；与引擎同款 SourcelessFileLoader 直接加载 pyc。
import importlib.machinery as _im, importlib.util as _iu  # noqa: E402
_pyc = os.path.join(BASE, "wechat_ai_bot.pyc")
_loader = _im.SourcelessFileLoader("wechat_ai_bot", _pyc)
_spec = _iu.spec_from_loader("wechat_ai_bot", _loader)
bot = _iu.module_from_spec(_spec)
sys.modules["wechat_ai_bot"] = bot
_loader.exec_module(bot)

target = sys.argv[1] if len(sys.argv) > 1 else "山医命相卜"
reply = sys.argv[2] if len(sys.argv) > 2 else ""

if not reply:
    print("没给回复内容")
    sys.exit(1)

bot.ensure_default_desktop()
bot.init_ocr()
hwnd, ver = bot.get_wechat_hwnd()
if not hwnd:
    print("没找到微信窗口（指纹不匹配）")
    sys.exit(1)
img, rect, scale = bot.grab_wechat_window(hwnd)
if not img:
    print("抓图失败")
    sys.exit(1)
W, H = img.size
layout = bot.compute_wechat_layout(W, H, img)
ok = bot.send_reply_instant(hwnd, rect, layout, target, reply)
print("发送结果:", ok)
