# Source Generated with Decompyle++
# File: C:\Users\Administrator\.workbuddy\skills\自动微信QQ客服\scripts\wechat_ai_bot.pyc (Python 3.12)

import os
import sys
import time
import json
import re
import hashlib
import ctypes
from ctypes import wintypes
import numpy as np
from PIL import Image, ImageGrab
import requests
import pyperclip
from rapidocr_onnxruntime import RapidOCR

try:
    import knowledge_base as kb_engine
except Exception:
    kb_engine = None
    
try:
    import media_vision as mv_engine
except Exception:
    mv_engine = None
        
try:
    import wx_db_read
except Exception:
    wx_db_read = None
user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
shcore = ctypes.windll.shcore
kernel32 = ctypes.windll.kernel32
            
try:
    shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass
                
def ensure_default_desktop():
                    
    try:
        h_desk = user32.OpenDesktopW('Default', 0, False, 511)
        if h_desk:
            user32.SetThreadDesktop(h_desk)
            user32.CloseDesktop(h_desk)
    except Exception:
        pass


ensure_default_desktop()
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_cfg_arg = sys.argv[1] if len(sys.argv) > 1 else ''
if _cfg_arg and not os.path.isabs(_cfg_arg):
    _cfg_arg = os.path.join(BASE_DIR, _cfg_arg)
CONFIG_FILE = os.environ.get('WECHAT_BOT_CONFIG') or _cfg_arg or os.path.join(BASE_DIR, 'wechat_config_dev.json')
# 多账号并行：非历史配置的状态文件按 cfg 名加后缀，避免多引擎互踩游标/会话映射。
# 历史配置（work/dev）保留旧文件名，保住已有游标。
_CFG_STEM = os.path.splitext(os.path.basename(CONFIG_FILE))[0]
_LEGACY_CFG = _CFG_STEM in ('wechat_config_work', 'wechat_config_dev')
def _state_file(base):
    if _LEGACY_CFG:
        return os.path.join(BASE_DIR, base)
    stem, ext = os.path.splitext(base)
    return os.path.join(BASE_DIR, '%s_%s%s' % (stem, _CFG_STEM, ext))
CONVO_MAP_FILE = _state_file('wechat_convo_map.json')
PID_FILE = _state_file('wechat_bot_dev.pid')
LOG_FILE = _state_file('wechat_bot_dev.log')
                
try:
    if sys.stdout:
        sys.stdout.reconfigure(encoding = 'utf-8', errors = 'replace')
    if sys.stderr:
        sys.stderr.reconfigure(encoding = 'utf-8', errors = 'replace')
except Exception:
    pass
                    
def log(msg):
    timestamp = time.strftime('[%Y-%m-%d %H:%M:%S]')
    line = f'''{timestamp} {msg}'''
    try:
        print(line, flush = True)
    except Exception:
        try:
            print(line.encode('gbk', errors = 'ignore').decode('gbk'), flush = True)
        except Exception:
            pass
    try:
        with open(LOG_FILE, 'a', encoding = 'utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass




                    
def init_ocr():
    models_dir = os.path.join(BASE_DIR, 'models')
    if not os.path.exists(models_dir):
        models_dir = os.path.join(BASE_DIR, '_internal', 'models')
    det_model = os.path.join(models_dir, 'ch_PP-OCRv4_det_infer.onnx')
    cls_model = os.path.join(models_dir, 'ch_ppocr_mobile_v2.0_cls_infer.onnx')
    rec_model = os.path.join(models_dir, 'ch_PP-OCRv4_rec_infer.onnx')
    if os.path.exists(det_model) and os.path.exists(rec_model):
                            
        try:
            return RapidOCR(det_model_path = det_model, cls_model_path = cls_model, rec_model_path = rec_model)
        except Exception:
            pass
    return RapidOCR()


ocr_engine = init_ocr()
LAST_PROCESSED_SIGNATURE = { }
API_CONVERSATION_HISTORY = { }
LAST_CLICKED_CANDIDATE_TIME = { }
SEND_FAIL_RETRY = { }
VOICE_CONVERTED_CACHE = { }
LAST_CHAT_HASH = None
LAST_SIDEBAR_HASH = None
LAST_HEADER_HASH = None
LAST_FULL_SCAN_TIME = 0
LAST_LAYOUT_KEY = None
LAST_HEADER_OCR = None
LAST_SIDEBAR_OCR = None
LAST_CHAT_OCR = None
_LAST_CALIBRATED_LOG_KEY = None
LAST_CAPTURE_WARN = 0
LAST_OCR_EMPTY_WARN = 0
DB_READER = None
DB_READER_FAILS = 0
DB_CURSOR = None
DB_DONE_SIGS = set()
DB_LOGGED = set()
DB_STATE_FILE = _state_file('db_state.json')
WX_VOICE = None
                    
def reset_scan_caches(chat_only = False):
    '''重置分轨像素哨兵与 ROI OCR 缓存，确保切窗或语音转写后下周期必触发新鲜识别'''
    global LAST_CHAT_HASH, LAST_CHAT_OCR, LAST_FULL_SCAN_TIME, LAST_SIDEBAR_HASH, LAST_HEADER_HASH, LAST_SIDEBAR_OCR, LAST_HEADER_OCR
    LAST_CHAT_HASH = None
    LAST_CHAT_OCR = None
    LAST_FULL_SCAN_TIME = 0
    if not chat_only:
        LAST_SIDEBAR_HASH = None
        LAST_HEADER_HASH = None
        LAST_SIDEBAR_OCR = None
        LAST_HEADER_OCR = None
        return None

                    
def load_config():
    cfg = None
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding = 'utf-8') as f:
                cfg = json.load(f)
        except Exception:
            cfg = None
    if cfg is None:
        cfg = {
            'whitelist_mode': True,
            'whitelist': [
                '好友A',
                '好友B'],
            'blacklist': [
                '文件传输助手',
                '微信团队',
                '订阅号',
                '公众号',
                '服务号'],
            'ai_engine': 'openai_api',
            'openai_api': {
                'api_key': 'workbuddy',
                'api_base': 'http://127.0.0.1:18911/v1',
                'model': 'workbuddy',
                'temperature': 0.7 },
            'system_prompt': '你现在是微信账号的主人（真实本人）。请以我（主人本人）的第一人称、自然口语、亲切随和的日常语气直接回复微信好友的消息。就像我本人在用手机打字聊天一样自然。严禁透露任何AI、机器人或助理身份，严禁使用客套机械的客服腔，严禁输出任何解释或markdown格式，直接输出我回复的那句话。',
            'reply_delay_seconds': 0.0,
            'check_interval_seconds': 0.8,
            'ignored_keywords': [
                '按住鼠标',
                '语音输入文字',
                '按住说话',
                '按Enter发送',
                '发送(S)'],
            'friend_personas': { } }
    try:
        accounts = cfg.get('accounts')
        if accounts and ACCOUNT_HASH:
            for acc in accounts:
                if acc.get('avatar_hash') == ACCOUNT_HASH:
                    for k, v in acc.items():
                        if k != 'avatar_hash':
                            cfg[k] = v
                    log(f'''👤 [分账号规则] 已加载账号指纹 {ACCOUNT_HASH} 的专属规则''')
                    break
    except Exception:
        pass
    return cfg







                    
def load_convo_map():
    if os.path.exists(CONVO_MAP_FILE):
        try:
            with open(CONVO_MAP_FILE, 'r', encoding = 'utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return { }



_CFG_WARNED = set()
                    
def cfg_float(dct, key, default):
    '''健壮读取数字配置项：非法/缺失时回退默认值，每个键只告警一次防刷屏'''
                        
    try:
        return float(dct.get(key, default))
    except Exception:
        if key not in _CFG_WARNED:
            _CFG_WARNED.add(key)
            log(f'''⚠️ [配置项无效] {key} 不是合法数字，已回退默认值 {default}''')
        return float(default)


                    
def get_dpi_scale():
                        
    try:
        hdc = user32.GetDC(0)
        log_w = gdi32.GetDeviceCaps(hdc, 8)
        phys_w = gdi32.GetDeviceCaps(hdc, 118)
        user32.ReleaseDC(0, hdc)
        scale = phys_w / float(log_w)
        return scale if scale > 0 else 1.0
    except Exception:
        return 1.0


                    
def _find_vertical_divider(arr_rgb, x_min, x_max, y_min, y_max, fallback_x):
    '''基于垂直连续灰度边缘投影精准定位 1px 竖向分割线（兼容浅色/深色主题与步进色块边界）'''
    (H, W) = arr_rgb.shape[:2]
    x_min = max(2, int(x_min))
    x_max = min(W - 3, int(x_max))
    y_min = max(0, int(y_min))
    y_max = min(H, int(y_max))
    if x_max - x_min < 8 or y_max - y_min < 60:
        return None
    step_y = 4 if y_max - y_min >= 320 else 2
    sub = arr_rgb[y_min:y_max:step_y, x_min - 1:x_max + 2]
    g = (sub[:, :, 0].astype(np.int16) * 3 + sub[:, :, 1].astype(np.int16) * 6 + sub[:, :, 2].astype(np.int16) * 1) // 10
    left_diff = np.abs(g[:, 1:-1] - g[:, :-2])
    right_diff = np.abs(g[:, 2:] - g[:, 1:-1])
    step_diff = np.abs(g[:, 2:] - g[:, :-2])
    edge = np.maximum(np.maximum(left_diff, right_diff), step_diff)
    continuity = np.mean(edge >= 4, axis = 0)
    col_std = np.std(g[:, 1:-1], axis = 0)
    mean_edge = np.mean(edge, axis = 0)
    valid = (continuity >= 0.72) & (col_std <= 24)
    if not np.any(valid):
        return None
    xs = np.arange(x_min, x_max + 1, dtype = np.float32)
    scores = (continuity * 100 - col_std * 0.35) + np.minimum(mean_edge, 30) * 0.45 - (np.abs(xs - float(fallback_x)) / float(max(1, W))) * 6
    scores = np.where(valid, scores, -1e+09)
    return int(x_min + int(np.argmax(scores)))

                    
def _find_horizontal_divider(arr_rgb, x_min, x_max, y_min, y_max, fallback_y):
    '''基于水平连续灰度边缘投影精准定位 1px 横向分割线（兼容浅色/深色主题与高分屏）'''
    (H, W) = arr_rgb.shape[:2]
    x_min = max(0, int(x_min))
    x_max = min(W, int(x_max))
    y_min = max(2, int(y_min))
    y_max = min(H - 3, int(y_max))
    if x_max - x_min < 80 or y_max - y_min < 8:
        return None
    step_x = 4 if x_max - x_min >= 320 else 2
    sub = arr_rgb[y_min - 1:y_max + 2, x_min:x_max:step_x]
    g = (sub[:, :, 0].astype(np.int16) * 3 + sub[:, :, 1].astype(np.int16) * 6 + sub[:, :, 2].astype(np.int16) * 1) // 10
    top_diff = np.abs(g[1:-1, :] - g[:-2, :])
    bot_diff = np.abs(g[2:, :] - g[1:-1, :])
    step_diff = np.abs(g[2:, :] - g[:-2, :])
    edge = np.maximum(np.maximum(top_diff, bot_diff), step_diff)
    continuity = np.mean(edge >= 4, axis = 1)
    row_std = np.std(g[1:-1, :], axis = 1)
    mean_edge = np.mean(edge, axis = 1)
    valid = (continuity >= 0.72) & (row_std <= 20)
    if not np.any(valid):
        return None
    ys = np.arange(y_min, y_max + 1, dtype = np.float32)
    scores = (continuity * 100 - row_std * 0.35) + np.minimum(mean_edge, 30) * 0.45 - (np.abs(ys - float(fallback_y)) / float(max(1, H))) * 6
    scores = np.where(valid, scores, -1e+09)
    return int(y_min + int(np.argmax(scores)))

                    
def detect_wechat_dividers(arr_rgb, base_layout):
    '''
    微信视觉分割线自动校准引擎（纯 NumPy，<2ms，零新增依赖）：
    自动定位 chat_start_x / sidebar_w / header_h / input_h 真实像素位置，
    完美适配手动拖拽分隔条、超宽屏/最大化及 200% DPI 场景；任意边界不达标即自动回退原比例。
    '''
    global _LAST_CALIBRATED_LOG_KEY
    if arr_rgb is None or not isinstance(arr_rgb, np.ndarray) or arr_rgb.ndim != 3:
        return base_layout
    (H, W) = arr_rgb.shape[:2]
    if W < 500 or H < 400 or W != base_layout['total_w_px'] or H != base_layout['total_h_px']:
        return base_layout
    sidebar_w = int(base_layout['sidebar_w'])
    chat_start_x = int(base_layout['chat_start_x'])
    header_h = int(base_layout['header_h'])
    input_h = int(base_layout['input_h'])
    calibrated_fields = []
    det_chat_x = _find_vertical_divider(arr_rgb, x_min = max(180, int(0.1 * W)), x_max = min(W - 260, int(0.52 * W)), y_min = int(0.15 * H), y_max = int(0.9 * H), fallback_x = chat_start_x)
    if det_chat_x is not None and 160 <= det_chat_x <= W - 240:
        chat_start_x = det_chat_x
        calibrated_fields.append('chat_start_x')
    det_sidebar_w = _find_vertical_divider(arr_rgb, x_min = max(36, int(0.025 * W)), x_max = min(chat_start_x - 110, max(160, int(0.12 * W))), y_min = int(0.15 * H), y_max = int(0.88 * H), fallback_x = sidebar_w)
    if det_sidebar_w is not None and 36 <= det_sidebar_w <= chat_start_x - 100:
        sidebar_w = det_sidebar_w
        calibrated_fields.append('sidebar_w')
    right_x1 = min(W - 40, chat_start_x + 20)
    right_x2 = max(right_x1 + 20, W - 20)
    det_header_y = _find_horizontal_divider(arr_rgb, x_min = right_x1, x_max = right_x2, y_min = max(36, int(0.04 * H)), y_max = min(220, int(0.16 * H)), fallback_y = header_h)
    if det_header_y is not None and 36 <= det_header_y <= int(0.2 * H):
        header_h = det_header_y
        calibrated_fields.append('header_h')
    det_input_y = _find_horizontal_divider(arr_rgb, x_min = right_x1, x_max = right_x2, y_min = max(header_h + 150, int(0.5 * H)), y_max = H - max(70, int(0.08 * H)), fallback_y = H - input_h)
    if det_input_y is not None:
        cand_input_h = H - det_input_y
        if max(70, int(0.08 * H)) <= cand_input_h <= int(0.48 * H) and header_h + cand_input_h < H - 140:
            input_h = cand_input_h
            calibrated_fields.append('input_h')
    if not (sidebar_w < chat_start_x - 100 and chat_start_x < W - 220 and header_h + input_h < H - 140):
        return base_layout
    result = {'sidebar_w': sidebar_w, 'chat_start_x': chat_start_x, 'header_h': header_h, 'input_h': input_h, 'total_w_px': W, 'total_h_px': H}
    if calibrated_fields:
        shifted = abs(chat_start_x - base_layout['chat_start_x']) > 15 or abs(input_h - base_layout['input_h']) > 15 or abs(header_h - base_layout['header_h']) > 15 or abs(sidebar_w - base_layout['sidebar_w']) > 15
        log_key = (W, H, sidebar_w, chat_start_x, header_h, input_h)
        if shifted and log_key != _LAST_CALIBRATED_LOG_KEY:
            _LAST_CALIBRATED_LOG_KEY = log_key
            log(f'''📐 [分割线自动校准] {W}x{H} -> sidebar_w={sidebar_w}, chat_start_x={chat_start_x}, header_h={header_h}, input_h={input_h} (命中: {','.join(calibrated_fields)})''')
    return result

                    
def compute_wechat_layout(W, H, img = None):
    '''
    基于微信 PC 客户端原生物理布局结构计算关键区域：
    - 默认按窗口比例计算基线布局（100% 向后兼容）；
    - 当传入窗口图像/数组 img 时，自动叠加上视觉分割线精准校准并在任意异常下无缝兜底回退。
    '''
    sidebar_w = max(55, int(0.055 * W))
    chat_start_x = max(320, int(0.285 * W))
    header_h = max(85, int(0.11 * H))
    input_h = min(220, max(140, int(0.16 * H)))
    base_layout = {
        'sidebar_w': sidebar_w,
        'chat_start_x': chat_start_x,
        'header_h': header_h,
        'input_h': input_h,
        'total_w_px': W,
        'total_h_px': H }
    if img is None:
        return base_layout
                        
    try:
        arr_rgb = img if isinstance(img, np.ndarray) else np.asarray(img)
        return detect_wechat_dividers(arr_rgb, base_layout)
    except Exception:
        return base_layout


                    
def get_wechat_roi_boxes(layout):
    '''基于当前 layout 生成顶栏、左侧会话列表、右侧聊天区三个精准 ROI 裁切框 (x1, y1, x2, y2)'''
    W = int(layout['total_w_px'])
    H = int(layout['total_h_px'])
    sidebar_w = int(layout['sidebar_w'])
    chat_start_x = int(layout['chat_start_x'])
    header_h = int(layout['header_h'])
    input_h = int(layout['input_h'])
    header_box = (max(0, chat_start_x - 30), 0, min(W, chat_start_x + int(0.55 * (W - chat_start_x))), min(H, header_h + 15))
    sidebar_box = (max(0, sidebar_w - 5), max(0, header_h - 5), min(W, chat_start_x + 5), min(H, max(header_h + 20, H - 10)))
    chat_box = (max(0, chat_start_x + 5), max(0, header_h + 5), min(W, max(chat_start_x + 25, W - 5)), min(H, max(header_h + 30, (H - int(input_h * 0.7)) + 10)))
    return {
        'header': header_box,
        'sidebar': sidebar_box,
        'chat': chat_box }

                    
def ocr_crop_roi(img, crop_box, max_w=None, engine=None):
    '''
    局部 ROI 精准裁剪 OCR，并将识别框自动回投至整窗物理像素坐标系：
    - 宽度不超过 max_w（或 max_w=None）时保持 100% 原始分辨率识别，保留短词与语音时长细节；
    - 超宽时仅轻度等比缩放到 max_w，兼顾速度与精度。
    '''
    if img is None or not crop_box:
        return []
    (W, H) = img.size
    x1 = max(0, min(W, int(crop_box[0])))
    y1 = max(0, min(H, int(crop_box[1])))
    x2 = max(0, min(W, int(crop_box[2])))
    y2 = max(0, min(H, int(crop_box[3])))
    if x2 - x1 < 8 or y2 - y1 < 8:
        return []
    roi = img.crop((x1, y1, x2, y2))
    (rw, rh) = roi.size
    ratio = 1
    if max_w and rw > int(max_w):
        ratio = float(max_w) / float(rw)
        roi_in = roi.resize((int(max_w), max(1, int(rh * ratio))), Image.Resampling.BILINEAR)
    else:
        roi_in = roi
    runner = engine if engine is not None else ocr_engine
    (res_raw, _) = runner(roi_in)
    mapped = []
    for b, txt, sc in res_raw or []:
        mapped_box = [ [
            pt[0] / ratio + x1,
            pt[1] / ratio + y1] for pt in b ]
        mapped.append((mapped_box, txt, sc))
    return mapped
    pt = None

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, ctypes.c_ssize_t)
ACCOUNT_HASH = None
                    
def get_account_hash(hwnd):
    '''
    账号指纹：截取侧栏顶部自己的头像区域做感知哈希（同一账号头像不变，重启稳定）。
    用于在 config 的 accounts 数组里按 avatar_hash 绑定分账号规则。
    '''
    global ACCOUNT_HASH
    if ACCOUNT_HASH:
        return ACCOUNT_HASH
    try:
        (img, _, _) = grab_wechat_window(hwnd)
        if img is None:
            return None
        crop = img.crop((8, 8, 78, 78)).resize((16, 16))
        ACCOUNT_HASH = hashlib.md5(crop.tobytes()).hexdigest()[:8]
        return ACCOUNT_HASH
    except Exception:
        return None



                    
def _avatar_hashes_from_img(img):
    '''
    从已抓到的窗口画面里算头像指纹，返回 (exact, dhash)：
      exact = 与 get_account_hash 相同的像素 md5（完全一致才算）
      dhash = 64bit 差分哈希，容忍缩放/轻微渲染差异（用于容错匹配）
    '''
                        
    try:
        crop = img.crop((8, 8, 78, 78))
        exact = hashlib.md5(crop.resize((16, 16)).tobytes()).hexdigest()[:8]
        g = np.asarray(crop.convert('L').resize((9, 8)), dtype = np.float32)
        bits = (g[:, 1:] > g[:, :-1]).flatten()
        v = 0
        for b in bits:
            v = v << 1 | int(bool(b))
        return (exact, '%016x' % v)
    except Exception:
        return (None, None)


                    
def _hamming_hex(a, b):
                        
    try:
        return bin(int(a, 16) ^ int(b, 16)).count('1')
    except Exception:
        return 64


                    
def _capture_printwindow_only(hwnd, retries=3):
    '''
    绑定账号专用抓图：只用 PrintWindow 拿「窗口自己的画面」，绝不用物理截屏兜底。
    原因：窗口被别的窗口（比如另一个微信）盖住时，物理截屏会截到上面那个窗口，
    头像指纹就会认成别的账号 → 引擎直接罢工（2026-12-10 16:15-16:25 实测踩坑）。
    PrintWindow 偶发黑屏/无效时重试几次。
    '''
                        
    class _BIH(ctypes.Structure):
        _fields_ = [
            ('biSize', wintypes.DWORD),
            ('biWidth', wintypes.LONG),
            ('biHeight', wintypes.LONG),
            ('biPlanes', wintypes.WORD),
            ('biBitCount', wintypes.WORD),
            ('biCompression', wintypes.DWORD),
            ('biSizeImage', wintypes.DWORD),
            ('biXPelsPerMeter', wintypes.LONG),
            ('biYPelsPerMeter', wintypes.LONG),
            ('biClrUsed', wintypes.DWORD),
            ('biClrImportant', wintypes.DWORD)]

    for _ in range(max(1, retries)):
        hwnd_dc = mfc_dc = save_bitmap = None
        try:
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            w = rect.right - rect.left
            h = rect.bottom - rect.top
            if w <= 0 or h <= 0:
                return None
            hwnd_dc = user32.GetWindowDC(hwnd)
            mfc_dc = gdi32.CreateCompatibleDC(hwnd_dc)
            save_bitmap = gdi32.CreateCompatibleBitmap(hwnd_dc, w, h)
            gdi32.SelectObject(mfc_dc, save_bitmap)
            ok = user32.PrintWindow(hwnd, mfc_dc, 2)
            if not ok:
                ok = user32.PrintWindow(hwnd, mfc_dc, 0)
            if ok:
                bmi = _BIH()
                bmi.biSize = ctypes.sizeof(_BIH)
                bmi.biWidth = w
                bmi.biHeight = -h
                bmi.biPlanes = 1
                bmi.biBitCount = 32
                bmi.biCompression = 0
                buf = ctypes.create_string_buffer(w * h * 4)
                gdi32.GetDIBits(mfc_dc, save_bitmap, 0, h, buf, ctypes.byref(bmi), 0)
                img = Image.frombuffer('RGBA', (w, h), buf, 'raw', 'BGRA', 0, 1).convert('RGB')
                if is_wechat_capture_valid(img):
                    return img
        except Exception:
            pass
        finally:
            if save_bitmap:
                gdi32.DeleteObject(save_bitmap)
            if mfc_dc:
                gdi32.DeleteDC(mfc_dc)
            if hwnd_dc:
                user32.ReleaseDC(hwnd, hwnd_dc)
        time.sleep(0.4)
    return None

                    
def get_wechat_hwnd():
    ensure_default_desktop()
    candidates = []
    def enum_proc(hwnd, lp):
        class_buff = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, class_buff, 256)
        c = class_buff.value
        if "Qt51514QWindowIcon" in c or "WeChatMainWndForPC" in c:
            wname = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, wname, 256)
            t = wname.value
            # 微信 4.0 伴随空壳代理窗口标题固定为纯英文 "Weixin"
            is_shell = (t == "Weixin")
            ver = 4 if "Qt" in c else 3
            candidates.append((hwnd, ver, t, is_shell))
            if is_shell:
                try:
                    user32.ShowWindow(hwnd, 0) # SW_HIDE 静默隐藏空壳代理窗口
                except Exception:
                    pass
                return True
        return True

    cb = WNDENUMPROC(enum_proc)
    user32.EnumWindows(cb, 0)

    # 严格优先选取真实主聊天窗口 (排除空壳窗口)；多实例时优先抓图有效的可见窗口（过滤隐藏/远程黑屏实例）
    real_candidates = [c for c in candidates if not c[3]]
    if real_candidates:
        visible_real = [c for c in real_candidates
                        if user32.IsWindowVisible(c[0]) and not user32.IsIconic(c[0])]
        ordered = visible_real or real_candidates
        valid_list = []
        for cand in ordered:
            try:
                img_test = _capture_printwindow_only(cand[0])
                if img_test is not None and is_wechat_capture_valid(img_test):
                    valid_list.append(cand + (_avatar_hashes_from_img(img_test),))
            except Exception:
                pass
        if not valid_list:
            log('⚠️ [绑定] 所有候选微信窗口 PrintWindow 都拿不到有效画面（可能被遮挡/未渲染），本轮不绑定；已禁用物理截屏兜底，避免把别的账号当成工作号。')
            valid_list = [c + ((None, None),) for c in ordered]
        # 账号绑定优先级：bind_avatar_dhash / bind_avatar_exact（认头像，窗口挪动也不怕）
        #   > bind_rect [left, top]（认位置，容差 150px）> 环境变量实例序号
        try:
            cfg_now = load_config() or {}
        except Exception:
            cfg_now = {}
        want_dhash = cfg_now.get("bind_avatar_dhash")
        want_exact = cfg_now.get("bind_avatar_exact") or cfg_now.get("bind_avatar_hash")
        if want_dhash or want_exact:
            try:
                tol = int(cfg_now.get("bind_avatar_tolerance", 12) or 12)
            except Exception:
                tol = 12
            best, best_d = None, None
            for cand in valid_list:
                eh, dh = cand[4] if len(cand) > 4 else (None, None)
                d = 64
                if want_exact and eh and eh == want_exact:
                    d = 0
                elif want_dhash and dh:
                    d = _hamming_hex(dh, want_dhash)
                if best_d is None or d < best_d:
                    best, best_d = cand, d
            if best is not None and best_d is not None and best_d <= tol:
                return best[0], best[1]
            log(f'❌ [绑定失败] 没有找到头像指纹匹配的微信窗口（最近汉明距离 {best_d!s}，容差 {tol!s}）。为防止把回复发到错误的账号，本轮不工作，请确认工作号已登录且头像未更换。')
            return None, None
        bind_rect = cfg_now.get("bind_rect")
        if bind_rect and len(bind_rect) == 2:
            r0 = wintypes.RECT()
            best, best_d = None, None
            for cand in valid_list:
                user32.GetWindowRect(cand[0], ctypes.byref(r0))
                d = abs(r0.left - int(bind_rect[0])) + abs(r0.top - int(bind_rect[1]))
                if best_d is None or d < best_d:
                    best, best_d = cand, d
            if best is not None and best_d <= 150:
                return best[0], best[1]
            log(f'❌ [绑定失败] bind_rect={bind_rect!s} 未匹配到任何微信窗口（最近距离 {best_d!s} px，容差 150）。为防止把回复发到错误的账号，本轮不工作，请确认工作号窗口位置。')
            return None, None
        idx = max(0, int(os.environ.get("WECHAT_BOT_INSTANCE", "0") or 0))
        cand = valid_list[idx % len(valid_list)]
        return cand[0], cand[1]
    if candidates:
        return candidates[0][0], candidates[0][1]
    return None, None



                    
def is_wechat_capture_valid(img):
    '''
    抓图有效性判定：拒绝远程桌面/离屏会话里常见的纯色黑屏。
    原实现只判 max()>10，深灰纯色块 (37,37,38) 会被当成有效画面，
    后续 OCR 读不到任何文字却静默空转。这里改为降采样后的
    「颜色数 + 灰度标准差」双阈值，正常微信界面文字/头像远超阈值。
    '''
    if img is None:
        return False
                        
    try:
        arr = np.asarray(img)[..., :3]
        if arr.size == 0:
            return False
        (h, w) = arr.shape[:2]
        step = max(1, min(h, w) // 160)
        small = arr[::step, ::step, :]
        uniq = len(np.unique(small.reshape(-1, 3), axis = 0))
        gray = small.astype(np.float32).mean(axis = 2)
        std = float(gray.std())
        return uniq >= 16 and std >= 6
    except Exception:
        return False



                    
def _warn_capture_invalid(rect=None):
    '''限频告警：抓图是纯色/黑屏时提示，避免每 0.5 秒刷屏。'''
    global LAST_CAPTURE_WARN
    now = time.time()
    if now - LAST_CAPTURE_WARN < 30:
        return None
    LAST_CAPTURE_WARN = now
    log('⚠️ [抓图无效] PrintWindow 与屏幕回退均只得到纯色/黑屏画面，已中止本轮识别。常见原因：远程桌面会话导致微信 Qt 不渲染。请在物理桌面登录微信。')

                    
def _warn_ocr_empty():
    '''限频告警：三轨 OCR 全空，说明画面无文字或抓图异常，不再静默返回。'''
    global LAST_OCR_EMPTY_WARN
    now = time.time()
    if now - LAST_OCR_EMPTY_WARN < 60:
        return None
    LAST_OCR_EMPTY_WARN = now
    log('⚠️ [OCR 零结果] 顶栏/会话列表/聊天区三轨识别均无任何文字。若为远程桌面会话，微信可能未渲染；请检查微信窗口是否可见。')

                    
def grab_wechat_window(hwnd):
    """
    开发版后台静默离屏抓图引擎（PrintWindow / DWM）：
    无论微信被其他窗口覆盖压在底层还是处于离屏隐形状态，都能静默抓取微信自身的 100% 真实画面！
    """
    try:
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        w = rect.right - rect.left
        h = rect.bottom - rect.top
        if w <= 0 or h <= 0:
            w, h = 1100, 750
            
        scale = get_dpi_scale()
        
        hwnd_dc = None
        mfc_dc = None
        save_bitmap = None
        img = None
        try:
            hwnd_dc = user32.GetWindowDC(hwnd)
            mfc_dc = gdi32.CreateCompatibleDC(hwnd_dc)
            save_bitmap = gdi32.CreateCompatibleBitmap(hwnd_dc, w, h)
            gdi32.SelectObject(mfc_dc, save_bitmap)
            
            result = user32.PrintWindow(hwnd, mfc_dc, 2)
            if not result:
                result = user32.PrintWindow(hwnd, mfc_dc, 0)
                
            if result:
                class BITMAPINFOHEADER(ctypes.Structure):
                    _fields_ = [
                        ('biSize', wintypes.DWORD),
                        ('biWidth', wintypes.LONG),
                        ('biHeight', wintypes.LONG),
                        ('biPlanes', wintypes.WORD),
                        ('biBitCount', wintypes.WORD),
                        ('biCompression', wintypes.DWORD),
                        ('biSizeImage', wintypes.DWORD),
                        ('biXPelsPerMeter', wintypes.LONG),
                        ('biYPelsPerMeter', wintypes.LONG),
                        ('biClrUsed', wintypes.DWORD),
                        ('biClrImportant', wintypes.DWORD)
                    ]
                bmi = BITMAPINFOHEADER()
                bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
                bmi.biWidth = w
                bmi.biHeight = -h # top-down
                bmi.biPlanes = 1
                bmi.biBitCount = 32
                bmi.biCompression = 0
                
                buf = ctypes.create_string_buffer(w * h * 4)
                gdi32.GetDIBits(mfc_dc, save_bitmap, 0, h, buf, ctypes.byref(bmi), 0)
                img = Image.frombuffer('RGBA', (w, h), buf, 'raw', 'BGRA', 0, 1).convert('RGB')
        finally:
            if save_bitmap:
                gdi32.DeleteObject(save_bitmap)
            if mfc_dc:
                gdi32.DeleteDC(mfc_dc)
            if hwnd_dc:
                user32.ReleaseDC(hwnd, hwnd_dc)
        
        if is_wechat_capture_valid(img):
            return img, rect, scale

        # 备用：物理截屏 (仅当在正常屏幕内时)，同样做有效性校验
        if rect and rect.left > -1000 and rect.top > -1000:
            try:
                bbox = (int(rect.left * scale), int(rect.top * scale), int(rect.right * scale), int(rect.bottom * scale))
                fallback_img = ImageGrab.grab(bbox=bbox).convert('RGB')
                if is_wechat_capture_valid(fallback_img):
                    return fallback_img, rect, scale
            except Exception:
                pass

        # 两路抓图都是纯色/黑屏：明确返回 None，触发上层告警，绝不静默 OCR 空转
        _warn_capture_invalid(rect)
        return None, rect, scale
    except Exception:
        return None, None, 1.0








                    
def activate_wechat(hwnd):
    """
    Win32 穿透提权引擎：
    突破 Windows 10/11 防抢焦点 (ASFW) 与输入队列隔离，赋予微信合法键盘输入权限。
    """
    try:
        ensure_default_desktop()
        if not user32.IsWindowVisible(hwnd):
            user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE：托盘隐藏(SW_HIDE)的窗口先显示才能发送
            time.sleep(0.1)
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)
            time.sleep(0.04)
            
        cur_fore = user32.GetForegroundWindow()
        cur_thread = user32.GetWindowThreadProcessId(cur_fore, None) if cur_fore else 0
        wx_thread = user32.GetWindowThreadProcessId(hwnd, None)
        my_thread = kernel32.GetCurrentThreadId()
        
        attached_cur = False
        attached_my = False
        try:
            if cur_thread and cur_thread != wx_thread:
                attached_cur = bool(user32.AttachThreadInput(cur_thread, wx_thread, True))
            if my_thread and my_thread != wx_thread:
                attached_my = bool(user32.AttachThreadInput(my_thread, wx_thread, True))
                
            # 瞬时穿透提升 Z-Order 并切换焦点 (SWP_NOSIZE | SWP_NOMOVE = 0x0003)
            user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0003 | 0x0040)
            user32.SetForegroundWindow(hwnd)
            user32.BringWindowToTop(hwnd)
            user32.SwitchToThisWindow(hwnd, True)
            user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0003)
        finally:
            if attached_cur:
                user32.AttachThreadInput(cur_thread, wx_thread, False)
            if attached_my:
                user32.AttachThreadInput(my_thread, wx_thread, False)
                
        time.sleep(0.03)
        return user32.GetForegroundWindow() == hwnd
    except Exception:
        return False
def restore_user_foreground(orig_hwnd, wx_hwnd):
    '''把前台焦点还给用户原窗口：先用原来的普通方式，失败了才用线程输入附加兜底。
    不移动、不缩放任何窗口；还原失败时写一条日志，方便定位。'''
    if not orig_hwnd or orig_hwnd == wx_hwnd:
        return True
    try:
        if not user32.IsWindow(orig_hwnd):
            return False
        user32.SetForegroundWindow(orig_hwnd)
        if user32.GetForegroundWindow() == orig_hwnd:
            return True
        fg = user32.GetForegroundWindow()
        fg_thread = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        my_thread = kernel32.GetCurrentThreadId()
        attached = False
        try:
            if fg_thread and fg_thread != my_thread:
                attached = bool(user32.AttachThreadInput(my_thread, fg_thread, True))
            user32.SetForegroundWindow(orig_hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(my_thread, fg_thread, False)
        time.sleep(0.02)
        ok = user32.GetForegroundWindow() == orig_hwnd
        if not ok:
            log('⚠️ [焦点还原失败] 未能把键盘焦点还给原窗口，请点一下你正在用的窗口再继续打字')
        return ok
    except Exception:
        return False







                    
def post_click_client_point(hwnd, client_x, client_y):
    '''
    通过 Win32 消息向微信窗口直接发送局部点击消息，
    绝对不调用 SetCursorPos，物理鼠标 1 个像素都不会动！
    '''
                        
    try:
        lParam = int(client_y) << 16 | int(client_x) & 65535
        user32.PostMessageW(hwnd, 512, 0, lParam)
        time.sleep(0.01)
        user32.PostMessageW(hwnd, 513, 1, lParam)
        time.sleep(0.02)
        user32.PostMessageW(hwnd, 514, 0, lParam)
        time.sleep(0.03)
        return None
    except Exception:
        return None


                    
def click_screen_point(x, y):
    '''开发版兼容保留函数'''
    pass

                    
def normalize_for_match(text):
    if not text:
        return ''
    t = str(text).lower().strip()
    t = re.sub('\\s+', '', t)
    t = t.replace('0', 'o').replace('1', 'l').replace('i', 'l')
    t_clean = re.sub('[\\^_\\~\\-\\.\\,\\\'\\"\\`\\*\\#\\@\\!\\:\\;\\|\\/\\\\]', '', t)
    return t_clean

                    
def is_group_chat_name(text):
    if not text:
        return False
    t = str(text).strip()
    if re.search('群聊|交流群|互助群|通知群|工作群|家族群|同乡群|部门群', t):
        return True
    name_seg = re.split('\\s+', t, maxsplit = 1)[0]
    if re.search('[\\(（]\\d+[\\)）]$', name_seg):
        return True
    parts = re.split('\\s+', t)
    if len(parts) >= 2 and re.match('^[\\(（]\\d+[\\)）]$', parts[1]):
        return True
    return False

                    
def is_name_matched_strict(contact_name, whitelist):
    # @BLANK 特殊规则：OCR 读不到任何标题文字（透明昵称/空标题会话）时命中
    if any(str(t).strip().upper() == "@BLANK" for t in (whitelist or [])):
        if contact_name is None or not str(contact_name).strip():
            return True, "@BLANK"
    if not contact_name or len(str(contact_name).strip()) < 2:
        return False, ""

    c_raw = str(contact_name).strip()
    # 红点数字可能被 OCR 并入行首 (如 "3张三")，生成剥离变体一并参与匹配
    raw_variants = [c_raw]
    stripped = re.sub(r'^\d{1,2}(?=[^\d])', '', c_raw).strip()
    if stripped and len(stripped) >= 2 and stripped != c_raw:
        raw_variants.append(stripped)
    # 顶栏工具图标 (+/?/… 等) 可能被 OCR 并入标题行首 (如 "+ 我的手机")，
    # 生成图标前缀剥离变体一并参与匹配；名字本体仍须过严格匹配+越配防护，防串发语义不变
    stripped_icon = re.sub(r'^[^\u4e00-\u9fffA-Za-z0-9@]+', '', c_raw).strip()
    if stripped_icon and len(stripped_icon) >= 2 and stripped_icon != c_raw and stripped_icon not in raw_variants:
        raw_variants.append(stripped_icon)

    for r in raw_variants:
        # 群聊防火墙：精准检测群人数标识 (如 "(25)"、" (25)") 与群关键词，排除消息预览中的量词数字 (如 "(2)楼"、"(5)分")
        if is_group_chat_name(r):
            return False, ""

    for r in raw_variants:
        norm_ocr = normalize_for_match(r)
        if not norm_ocr:
            continue

        for t in whitelist:
            t_clean = t.strip()
            if not t_clean:
                continue

            norm_w = normalize_for_match(t_clean)
            if not norm_w:
                continue
            # 1. 严格全等
            if norm_ocr == norm_w:
                return True, t_clean
            # 2. 前缀精准匹配（例如会话行 "张三 好的收到" / "张三 [图片]" 必须以好友名字开头）
            #    越配防护：原文中名字后紧跟普通字符（字母/数字/汉字，即疑似更长的另一个名字，
            #    如白名单"张三"遇到"张三丰"/"张三丰大碗面"）时一律拒绝命中防止串发；
            #    仅当名字后为空白/标点/结尾（真·名+预览分隔）才放行
            if norm_ocr.startswith(norm_w):
                m = re.match(re.escape(t_clean), r, re.IGNORECASE)
                if m:
                    tail = r[m.end():]
                    if tail and re.match(r'[0-9A-Za-z\u4e00-\u9fff]', tail[0]):
                        continue
                return True, t_clean
            # 3. 极小截断容错（仅当 OCR 极轻微少识别尾部 1 个字符时允许）
            if norm_w.startswith(norm_ocr) and len(norm_w) <= len(norm_ocr) + 1:
                return True, t_clean

    return False, ""

def has_red_badge_by_text_anchor(arr, text_box, layout):
    '''
    【高精度动态几何锚定红点算法】：
    以 OCR 识别出的好友名字文字 Box 为基准，自适应覆盖头像右上角红点与数字红圈区域！
    '''
    total_w = layout['total_w_px']
    total_h = layout['total_h_px']
    txt_left_x = min((pt[0] for pt in text_box))
    txt_top_y = min((pt[1] for pt in text_box))
    x1 = max(0, int(txt_left_x - 36))
    x2 = max(0, int(txt_left_x - 3))
    y1 = max(0, int(txt_top_y - 20))
    y2 = min(total_h, int(txt_top_y + 20))
    patch = arr[y1:y2, x1:x2]
    if patch.size == 0:
        return False
    pr, pg, pb = patch[:, :, 0].astype(int), patch[:, :, 1].astype(int), patch[:, :, 2].astype(int)
    red_mask = (pr >= 200) & (pg <= 110) & (pb <= 110) & (pr > pg + 65)
    return np.sum(red_mask) >= 15

                    
def extract_active_chat_title(res, layout):
    """
    顶栏好友昵称提取（Window-Size Invariant）：
    严格锁定在 X >= chat_start_x 且 Y <= header_h，绝不下沉到聊天气泡区。
    """
    chat_start_x = layout["chat_start_x"]
    header_h = layout["header_h"]
    total_w = layout["total_w_px"]
    
    title_candidates = []
    for b, txt, sc in (res or []):
        cx = (b[0][0] + b[1][0]) / 2.0
        cy = (b[0][1] + b[2][1]) / 2.0
        t_clean = txt.strip()
        
        # 严格限制在顶栏左侧区域（排除右上角窗口控制按钮与杂字）
        if (chat_start_x - 30) <= cx <= (chat_start_x + int(0.42 * (total_w - chat_start_x))) and cy <= header_h:
            if t_clean in ["最小化", "最大化", "关闭", "设置", "聊天信息", "搜索", "表情", "发送", "文件", "截图", "语音聊天", "视频聊天", "…", "...", "口", "-", "x", "X"]:
                continue
            title_candidates.append((cx, t_clean))
            
    # 按水平从左到右严格排序，确保分段识别的标题词序绝对正确
    title_candidates.sort(key=lambda x: x[0])
    return " ".join(t for _, t in title_candidates)

def read_header_title_robust(img, layout, rois, target=None):
    '''
    顶栏标题稳健读取：先按原尺寸读；若与目标好友对不上，再把标题那一小块放大 2 倍重读一次。
    背景：OCR 对生僻字（如「卜」）常误读成形近字（「下」），原尺寸读错会导致发送前核验失败而放弃发送。
    放大只针对标题所在的小区域，不改变其他逻辑；原尺寸读对时行为与以前完全一致。
    '''
    res = ocr_crop_roi(img, rois['header'], max_w=1000)
    title = extract_active_chat_title(res, layout)
    if not target or is_name_matched_strict(title, [target])[0]:
        return (title, res)
    csx = layout['chat_start_x']
    hh = layout['header_h']
    tw = layout['total_w_px']
    boxes = []
    for b, txt, sc in res or []:
        cx = (b[0][0] + b[1][0]) / 2.0
        cy = (b[0][1] + b[2][1]) / 2.0
        if (csx - 30) <= cx <= (csx + int(0.42 * (tw - csx))) and cy <= hh:
            boxes.append(b)
    if not boxes:
        return (title, res)
    (W, H) = img.size
    x1 = max(0, int(min((b[0][0] for b in boxes))) - 14)
    y1 = max(0, int(min((b[0][1] for b in boxes))) - 12)
    x2 = min(W, int(max((b[1][0] for b in boxes))) + 14)
    y2 = min(H, int(max((b[2][1] for b in boxes))) + 12)
    if x2 - x1 < 8 or y2 - y1 < 8:
        return (title, res)
    try:
        roi = img.crop((x1, y1, x2, y2))
        k = 2
        big = roi.resize((roi.width * k, roi.height * k), Image.Resampling.LANCZOS)
        res2, _ = ocr_engine(big)
        mapped = [ ([ [pt[0] / k + x1, pt[1] / k + y1] for pt in b ], txt, sc) for b, txt, sc in res2 or [] ]
        title2 = extract_active_chat_title(mapped, layout)
        if title2 and is_name_matched_strict(title2, [target])[0]:
            log(f'🔍 [标题放大重读] 原读【{title}】→ 放大后【{title2}】，与目标一致')
            return (title2, mapped)
    except Exception as e:
        log(f'⚠️ [标题放大重读异常] {e}')
    return (title, res)

BUILTIN_IGNORED_KEYWORDS = [
    '按住鼠标',
    '语音输入文字',
    '按住说话',
    '按Enter发送',
    '按Ctrl+Enter发送',
    '发送(S)']
                    
def parse_chat_bubbles_chromatic(res, img_rgb, layout, ignored_keywords = None, skip_voice_duration = False):
    arr = np.array(img_rgb)
    (W, H) = img_rgb.size
    chat_start_x = layout['chat_start_x']
    header_h = layout['header_h']
    input_h = layout['input_h']
    all_ignored = list(BUILTIN_IGNORED_KEYWORDS)
    if ignored_keywords and isinstance(ignored_keywords, list):
        for kw in ignored_keywords:
            if not kw:
                continue
            if not str(kw).strip():
                continue
            if str(kw).strip() not in all_ignored:
                all_ignored.append(str(kw).strip())
    raw_lines = []
    for b, txt, sc in res or []:
        cx = (b[0][0] + b[1][0]) / 2.0
        cy = (b[0][1] + b[2][1]) / 2.0
        c_clean = txt.strip()
        if not c_clean:
            continue
        if any(bad in c_clean for bad in all_ignored):
            continue
        if any(bad in c_clean for bad in ('P以H白', 'y< o O', '查看更多', '以下为新消息', '置顶聊天')):
            continue
        if not cx > chat_start_x + 15:
            continue
        if header_h + 15 < cy < H - int(input_h * 0.7):
            if (re.match('^\\d{1,2}:\\d{2}$', c_clean) or re.match('^\\d{1,2}/\\d{2}$', c_clean) or re.match('^\\d{4}-\\d{2}-\\d{2}', c_clean)):
                continue
            if c_clean in ('昨天', '前天', '星期一', '星期二', '星期三', '星期四', '星期五', '星期六', '星期日', '查看更多消息', '重新编辑', '发送'):
                continue
            if any(c_clean.startswith(p) for p in ('[转账]', '微信转账', '已收款', '已被接收', '￥', '你撤回了一条消息')):
                continue
            if '拍了拍' in c_clean:
                continue
            if skip_voice_duration and mv_engine is not None and mv_engine.is_voice_duration_text(c_clean)[0]:
                continue
            min_x = max(0, int(min((pt[0] for pt in b)) - 15))
            max_x = min(W, int(max((pt[0] for pt in b)) + 15))
            min_y = max(0, int(min((pt[1] for pt in b)) - 8))
            max_y = min(H, int(max((pt[1] for pt in b)) + 8))
            patch = arr[min_y:max_y, min_x:max_x]
            pr, pg, pb = patch[:, :, 0].astype(int), patch[:, :, 1].astype(int), patch[:, :, 2].astype(int)
            green_mask = (pg > pr + 18) & (pg > pb + 18) & (pg > 45)
            has_green_bg = np.sum(green_mask) > 15
            box_left = min((pt[0] for pt in b))
            box_right = max((pt[0] for pt in b))
            is_incoming = not has_green_bg and box_left < chat_start_x + int(0.55 * (W - chat_start_x))
            raw_lines.append((cy, box_left, box_right, is_incoming, c_clean))
    raw_lines.sort(key = (lambda x: x[0]))
    merged_bubbles = []
    for cy, b_left, b_right, is_inc, text in raw_lines:
        if merged_bubbles and is_inc == merged_bubbles[-1]['is_incoming'] and abs(cy - merged_bubbles[-1]['last_y']) < 40:
            merged_bubbles[-1]['text'] += '，' + text
            merged_bubbles[-1]['last_y'] = cy
            continue
        merged_bubbles.append({
            'is_incoming': is_inc,
            'first_y': cy,
            'last_y': cy,
            'text': text })
    return merged_bubbles

                    
def extract_pending_incoming_messages(chat_bubbles):
    '''
    夹层未读穿透回溯算法 (Bubble Penetration Scanner):
    寻找最后一条我方绿底气泡 (last_outgoing_idx)，
    将其下方所有的好友连发气泡全部完整聚合提取！
    '''
    if not chat_bubbles:
        return ([], '')
    last_outgoing_idx = -1
    for i in range(len(chat_bubbles) - 1, -1, -1):
        if chat_bubbles[i]['is_incoming']:
            continue
        last_outgoing_idx = i
        break
    if last_outgoing_idx == -1:
        pending_bubbles = [b for b in chat_bubbles if b['is_incoming']]
    else:
        pending_bubbles = [b for b in chat_bubbles[last_outgoing_idx + 1:] if b['is_incoming']]
    texts = [b['text'].strip() for b in pending_bubbles if b['text'].strip()]
    combined_text = '，'.join(texts)
    return (pending_bubbles, combined_text)

                    
def clean_ai_reply(reply):
    if not reply:
        return ''
    reply = re.sub('<think>.*?</think>', '', reply, flags = re.DOTALL)
    reply = re.sub('^[（(][^）)]*[）)]\\s*', '', reply)
    reply = re.sub('\\s*[（(][^）)]*[）)]$', '', reply)
    reply = re.sub('[*_#`]', '', reply)
    reply = reply.strip()
    if reply.startswith(('"', '“')) and reply.endswith(('"', '”')):
        reply = reply[1:-1].strip()
    return reply

                    
def resolve_friend_persona(cfg, sender):
    '''按好友备注名解析千人千面专属人设，支持去空格/忽略大小写容错及「默认」兜底。'''
    fp = cfg.get('friend_personas')
    if not isinstance(fp, dict) or not fp:
        return ('', None, False)
    target = str(sender or '').strip()
    if target:
        val = fp.get(target)
        if isinstance(val, str) and val.strip():
            return (val.strip(), target, False)
        for k, v in fp.items():
            if not isinstance(k, str):
                continue
            if not isinstance(v, str):
                continue
            if not k.strip() == target:
                continue
            if not v.strip():
                continue
            return (v.strip(), k.strip(), False)
        target_low = target.lower()
        for k, v in fp.items():
            if not isinstance(k, str):
                continue
            if not isinstance(v, str):
                continue
            if not k.strip().lower() == target_low:
                continue
            if not v.strip():
                continue
            return (v.strip(), k.strip(), False)
    for k, v in fp.items():
        if not isinstance(k, str):
            continue
        if not isinstance(v, str):
            continue
        if not k.strip() == '默认':
            continue
        if not v.strip():
            continue
        return (v.strip(), '默认', True)
    return ('', None, False)

                    
def _in_night_rest(nr):
    '''夜间休息时段判断（支持跨午夜）。'''
    if not nr or not nr.get('enabled'):
        return False
    try:
        lt = time.localtime()
        cur = lt.tm_hour * 60 + lt.tm_min

        def _p(s, d):
            try:
                h, m = str(s).strip().split(':')
                return int(h) % 24 * 60 + int(m) % 60
            except Exception:
                return d
        s = _p(nr.get('start'), 23 * 60)
        e = _p(nr.get('end'), 8 * 60)
        if s == e:
            return False
        return s <= cur < e if s < e else (cur >= s or cur < e)
    except Exception:
        return False


def _reply_gate(cfg, text, sender=''):
    '''设置面板门禁：整体监控/夜间休息/关键词拦截/前缀触发。返回剥离前缀后的文本，拒绝则 None。'''
    if not cfg.get('monitoring_enabled', True):
        log(f'🚫 [监控已停] 跳过【{sender}】：设置面板已关闭整体监控')
        return None
    nr = cfg.get('night_rest') or {}
    if _in_night_rest(nr):
        log(f'🌙 [夜间休息] 跳过【{sender}】：{nr.get("start")}~{nr.get("end")} 免回复')
        return None
    t = text or ''
    for kw in cfg.get('blocked_keywords') or []:
        if kw and kw in t:
            log(f'🚫 [关键词拦截] 跳过【{sender}】：命中「{kw}」')
            return None
    at = cfg.get('ai_trigger') or {}
    if (at.get('mode') or 'all') == 'prefix':
        pre = (at.get('prefix') or '').strip()
        if pre:
            if not t.startswith(pre):
                log(f'⏭ [前缀触发] 跳过【{sender}】：未以「{pre}」开头')
                return None
            t = t[len(pre):].strip()
    return t


def generate_ai_reply(sender, message_content, images=None, db_context=None):
    cfg = load_config()
    _gated = _reply_gate(cfg, message_content, sender)
    if _gated is None:
        return None
    message_content = _gated
    now_time = time.strftime('%H:%M')
    custom_prompt = (cfg.get('system_prompt') or '').strip()
    persona_desc, matched_key, is_default_fallback = resolve_friend_persona(cfg, sender)
    if db_context:
        custom_prompt = (custom_prompt + '\n' if custom_prompt else '') + db_context
    try:
        eye_cfg = cfg.get('db_eye') or {}
        if eye_cfg.get('enabled', True):
            import db_eye
            _mins = int(eye_cfg.get('minutes', 30) or 30)
            _msgs = db_eye.fetch('wechat', sender, _mins)
            _ctx = db_eye.render_context(_msgs)
            if _ctx:
                custom_prompt = (custom_prompt + '\n' if custom_prompt else '')
                custom_prompt += f'【数据库聊天记录（精准无误差，最近{_mins}分钟，含我方已回复内容）】：\n{_ctx}\n以上数据库记录为准。只回复对方最新未读的内容，绝不重复回复已答过的。\n'
                if any((m.get('direction') == 'in' and m.get('files') for m in _msgs)):
                    custom_prompt += '【文件任务工作流】对方发来文件/图片时：第一步立即回执确认收到并简述文件内容；第二步给出处理方案并请对方确认；对方确认后再执行处理，完成后把结果发给对方。当前只输出下一步要说的一句话。\n'
                log(f'👁 [数据库之眼] 已注入【{sender}】最近{_mins}分钟 {len(_msgs)} 条结构化记录')
    except Exception as _e:
        log(f'⚠️ [数据库之眼] 拉取异常已忽略: {_e}')
    output_rule = '【微信输出底线】：只输出最终发给对方的一段自然微信口语；禁止括号心理或动作描写，禁止 Markdown 符号与分点列表，禁止透露 AI 或机器人身份。'
    if persona_desc and not is_default_fallback:
        log(f'🎭 [千人千面] 已为【{sender}】命中专属人设（键：{matched_key}）')
    elif persona_desc and is_default_fallback:
        log(f'🎭 [千人千面] 好友【{sender}】未单独配置，已回落【默认】人设')
    if custom_prompt:
        if persona_desc and not is_default_fallback:
            system_prompt = f'{custom_prompt}\n【当前互动好友】：好友【{sender}】，当前时间{now_time}。\n【该好友专属人设（最高优先级）】：{persona_desc}\n【优先级规则】：若上述【该好友专属人设】的称呼、关系定位或语气风格与前文全局人设存在冲突，必须严格以【该好友专属人设】为准覆盖执行，仅继承通用的去AI味与防暴露底线。\n{output_rule}'
        elif persona_desc and is_default_fallback:
            system_prompt = f'{custom_prompt}\n【当前互动好友】：好友【{sender}】，当前时间{now_time}。\n【默认好友人设补充】：{persona_desc}\n{output_rule}'
        else:
            system_prompt = f'{custom_prompt}\n【当前互动好友】：好友【{sender}】，当前时间{now_time}。\n{output_rule}'
    else:
        fallback_persona = persona_desc or '自然随和、有来有回的真人微信好友'
        system_prompt = f'你就是微信账号的主人本人（真实真人），正在用手机与好友【{sender}】微信聊天，当前时间{now_time}。\n【专属人设风格】：{fallback_persona}\n{output_rule}'
    if kb_engine is not None:
        kb_cfg = cfg.get('knowledge_base')
        if not isinstance(kb_cfg, dict):
            kb_cfg = {'enabled': True}
        if kb_cfg.get('enabled', True):
            try:
                kb_res = kb_engine.retrieve_for_query(message_content, kb_cfg)
                kb_block = kb_engine.build_kb_prompt_block(kb_res)
                if kb_block:
                    system_prompt += kb_block
                    mode = kb_res.get('mode', '')
                    ms = kb_res.get('elapsed_ms', 0)
                    if mode == 'direct':
                        log(f'📚 [知识库直通] 全量挂载 {kb_res.get("total_enabled_docs", 0)} 份文档 ({kb_res.get("total_enabled_chars", 0)} 字, {ms}ms)')
                    else:
                        hit_names = list(dict.fromkeys((h.get('doc_name', '') for h in kb_res.get('hits', []))))
                        log(f'📚 [知识库命中] BM25 召回 {len(kb_res.get("hits", []))} 段 ({", ".join(hit_names[:3])}, {ms}ms)')
            except Exception as e:
                log(f'⚠️ [知识库检索异常，已降级为常规回复] {e}')
    oa = cfg.get('openai_api') or {}
    api_base = str(cfg.get('api_url') or oa.get('api_base') or 'http://127.0.0.1:18911/v1').strip().rstrip('/')
    url = api_base if api_base.endswith('/chat/completions') else f'{api_base}/chat/completions'
    key = cfg.get('api_key') or oa.get('api_key') or ''
    model = cfg.get('api_model') or oa.get('model') or 'workbuddy'
    temperature = cfg_float(oa, 'temperature', 0.7)
    if not key or not url:
        log('⚠️ [未配置 API Key] 未检测到 API Key，跳过自动回复。请先在控制中心【AI 引擎设置】中配置有效 Key！')
        return ''
    headers = {'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'}
    history = API_CONVERSATION_HISTORY.get(sender, [])
    messages = [{'role': 'system', 'content': system_prompt}]
    messages.extend(history[-8:])
    has_images = bool(images and mv_engine is not None)
    if has_images:
        user_content = mv_engine.build_multimodal_user_content(message_content, images)
        history_user_summary = f'[发来{len(images)}张图片] {message_content}'.strip() if message_content else f'[发来{len(images)}张图片]'
    else:
        user_content = message_content
        history_user_summary = message_content
    messages.append({'role': 'user', 'content': user_content})
    payload = {'model': model, 'messages': messages, 'temperature': temperature}
    req_timeout = cfg_float(cfg, 'ai_request_timeout_seconds', 600)
    try:
        img_tag = f' (含 {len(images)} 张图片)' if has_images else ''
        log(f'🤖 正在调用大模型 ({model}) 回复【{sender}】{img_tag}...')
        res = requests.post(url, headers=headers, json=payload, timeout=req_timeout)
        if res.status_code == 200:
            reply = res.json()['choices'][0]['message']['content']
            cleaned = clean_ai_reply(reply)
            history.append({'role': 'user', 'content': history_user_summary})
            history.append({'role': 'assistant', 'content': cleaned})
            API_CONVERSATION_HISTORY[sender] = history[-10:]
            return cleaned
        if has_images and res.status_code in (400, 422):
            log(f'⚠️ [多模态视觉受阻 HTTP {res.status_code}] 当前模型 ({model}) 可能不支持图片输入：{res.text[:120]}')
            if (message_content or '').strip():
                log('↩️ [自动降级] 已自动退回纯文本模式重试回复...')
                messages[-1] = {'role': 'user', 'content': message_content}
                res2 = requests.post(url, headers=headers, json={'model': model, 'messages': messages, 'temperature': temperature}, timeout=req_timeout)
                if res2.status_code == 200:
                    cleaned = clean_ai_reply(res2.json()['choices'][0]['message']['content'])
                    history.append({'role': 'user', 'content': message_content})
                    history.append({'role': 'assistant', 'content': cleaned})
                    API_CONVERSATION_HISTORY[sender] = history[-10:]
                    return cleaned
        else:
            log(f'⚠️ [API HTTP {res.status_code}] {res.text[:100]}')
    except Exception as e:
        log(f'⚠️ [API 请求异常] {e}')
    return ''




                    
def count_green_bubble_metrics(img, layout):
    '''
    计算聊天视窗底部两个关键特征带的绿底像素分布：
    1. tot_green: 底部 220px 偏右侧整体绿底像素总数
    2. bot_green: 最贴近输入框的最后 80px 窄带右侧绿底像素数（最新发出气泡必定落入此区域）
    '''
    if not img:
        return (0, 0)
                        
    try:
        (W, H) = img.size
        arr_v = np.array(img)
        chat_start_x = layout['chat_start_x']
        input_h = layout['input_h']
        y1_tot = max(0, int(H - input_h - 220))
        y2_tot = min(H, int((H - input_h) + 10))
        x1_tot = int(chat_start_x + 0.35 * (W - chat_start_x))
        x2_tot = min(W, int(W - 10))
        patch_tot = arr_v[y1_tot:y2_tot, x1_tot:x2_tot]
        tot_green = 0
        if patch_tot.size > 0:
            pr = patch_tot[:, :, 0].astype(int)
            pg = patch_tot[:, :, 1].astype(int)
            pb = patch_tot[:, :, 2].astype(int)
            mask_tot = (pg > pr + 18) & (pg > pb + 18) & (pg > 45)
            tot_green = int(np.sum(mask_tot))
        y1_bot = max(0, int(H - input_h - 80))
        y2_bot = min(H, int(H - input_h))
        x1_bot = int(chat_start_x + 0.35 * (W - chat_start_x))
        x2_bot = min(W, int(W - 20))
        patch_bot = arr_v[y1_bot:y2_bot, x1_bot:x2_bot]
        bot_green = 0
        if patch_bot.size > 0:
            pr_b = patch_bot[:, :, 0].astype(int)
            pg_b = patch_bot[:, :, 1].astype(int)
            pb_b = patch_bot[:, :, 2].astype(int)
            mask_bot = (pg_b > pr_b + 18) & (pg_b > pb_b + 18) & (pg_b > 45)
            bot_green = int(np.sum(mask_bot))
        return (tot_green, bot_green)
    except Exception:
        return (0, 0)


                    
def verify_diff_bubble_success(img_pre, img_post, layout):
    '''
    【严谨差分动态绿底增量闭环验收引擎（三态架构）】：
    返回值三态：
      True: 明确成功（差分检测到新长出的绿底气泡增量）
      False: 明确失败（画面清晰但确实未检测到新绿底增量，允许进入受控重试）
      "UNCERTAIN": 无法判定（截图异常、画面全黑或 DWM 离屏抓取受阻，安全熔断终止重试以防重复发送）
    '''
    if not img_pre or not img_post:
        return 'UNCERTAIN'
    try:
        arr_pre = np.array(img_pre)
        arr_post = np.array(img_post)
        if arr_pre.max() <= 10 or arr_post.max() <= 10:
            return 'UNCERTAIN'
    except Exception:
        return 'UNCERTAIN'
    (pre_tot, pre_bot) = count_green_bubble_metrics(img_pre, layout)
    (post_tot, post_bot) = count_green_bubble_metrics(img_post, layout)
    has_bottom_anchor_spawn = post_bot >= 40 and post_bot - pre_bot >= 30
    has_total_green_growth = post_tot - pre_tot >= 50
    if has_bottom_anchor_spawn or has_total_green_growth:
        return True
    return False


                    
def safe_clipboard_copy(text, retries=3, delay=0.03):
    '''
    带冲突退避重试的剪贴板安全写入函数：
    有效化解 Windows 剪贴板历史 (Win+V)、杀软或浏览器占用导致的 OpenClipboard 冲突。
    '''
    for i in range(retries):
        try:
            pyperclip.copy(text)
            return True
        except Exception:
            if i < retries - 1:
                time.sleep(delay)
            continue
    return False

                    
def _anchor_match(txt, anchor, min_len=6):
    '''
    透明昵称（会话名字区/顶栏空白）兜底用的消息锚点匹配：
    用"最后一条待回消息文本"去认会话列表预览行、聊天区气泡文字。
    方向严格限定为「识别文本 ⊆ 锚点」（预览是消息截断、气泡行是消息切片），
    绝不反向包含，防止别的会话预览里恰好含锚点短词而误定位（防串发语义不变）。
    '''
    if not txt or not anchor:
        return False
    t = ''.join(str(txt).split()).rstrip('…').rstrip('.')
    a = ''.join(str(anchor).split())
    if not t or not a:
        return False
    if t in a:
        return True
    if len(t) >= min_len and len(a) >= min_len:
        # OCR 个别字符识别错/气泡断行时，任一 min_len 连续窗口命中即算匹配
        for i in range(len(t) - min_len + 1):
            if t[i:i + min_len] in a:
                return True
    return False


def send_reply_instant(hwnd, rect, layout, target, final_reply, anchor=None, screen_target=None):
    '极速秒回直达引擎（增强版：拟人化分块粘贴 + 幂等防重）。anchor=最后一条待回消息文本，供透明昵称会话兜底定位与复核；screen_target=屏幕上真实显示的备注名（白名单键是微信号/wxid 而屏幕显示备注时用）。'
    if screen_target:
        # 白名单键与屏幕显示名不一致时（如 ch_fanqiang 白名单键、屏幕备注"工作"），按屏幕名做定位与复核
        target = str(screen_target)
    import send_enhancements as _se
    _idem_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'send_idempotency.json')
    _ledger = _se.IdempotencyLedger(_idem_path, max_age_seconds=300)
    _minute_bucket = int(time.time() // 60)
    _key = _se.IdempotencyLedger.make_key(f'{target}|{_minute_bucket}', target, final_reply)
    if not _ledger.claim(_key, target, final_reply):
        log(f'⏭️ [幂等跳过] 同分钟已对【{target}】发送相同内容，跳过重复发送')
        return True
    img_now, cur_rect, cur_scale = grab_wechat_window(hwnd)
    if not img_now:
        log('⚠️ [发送前核验失败] 无法获取微信画面，终止发送防误触')
        _ledger.release(_key)
        return False
    cur_W, cur_H = img_now.size
    cur_layout = compute_wechat_layout(cur_W, cur_H, img_now)
    cur_rois = get_wechat_roi_boxes(cur_layout)
    res_hdr_now = ocr_crop_roi(img_now, cur_rois['header'], max_w=1000)
    cur_title = extract_active_chat_title(res_hdr_now, cur_layout)
    is_right_target = is_name_matched_strict(cur_title, [target])[0]
    if not is_right_target:
        log(f'⚠️ [发送前纠偏] 检测到窗口偏离（当前为【{cur_title or '非目标'}】），正在重定向锁定【{target}】...')
        res_sb_now = ocr_crop_roi(img_now, cur_rois['sidebar'], max_w=800)
        found_cand_y = None
        sidebar_w = cur_layout['sidebar_w']
        chat_start_x = cur_layout['chat_start_x']
        for b, txt, sc in res_sb_now:
            cx = (b[0][0] + b[1][0]) / 2.0
            cy = (b[0][1] + b[2][1]) / 2.0
            if sidebar_w <= cx <= chat_start_x and cur_layout['header_h'] + 5 <= cy <= cur_H - 20:
                if is_name_matched_strict(txt.strip(), [target])[0]:
                    found_cand_y = cy
                    break
        if found_cand_y is None and anchor:
            # 透明昵称兜底：名字区空白时按"最后一条消息预览"认会话行（只认 预览⊆锚点，防串发）
            for b, txt, sc in res_sb_now:
                cx = (b[0][0] + b[1][0]) / 2.0
                cy = (b[0][1] + b[2][1]) / 2.0
                if sidebar_w <= cx <= chat_start_x and cur_layout['header_h'] + 5 <= cy <= cur_H - 20:
                    if _anchor_match(txt, anchor):
                        found_cand_y = cy
                        log(f'''🔍 [透明昵称兜底定位] 已按消息锚点在列表中锁定【{target}】会话行（y={int(cy)}）''')
                        break
        if found_cand_y is not None:
            click_x = int(sidebar_w + 0.45 * (chat_start_x - sidebar_w))
            post_click_client_point(hwnd, click_x, int(found_cand_y))
            time.sleep(0.3)
            img_chk, _, _ = grab_wechat_window(hwnd)
            if not img_chk:
                log('🚫 [安全熔断] 纠偏后无法抓图复核顶栏，放弃本次发送防串发！')
                _ledger.release(_key)
                return False
            chk_W, chk_H = img_chk.size
            chk_layout = compute_wechat_layout(chk_W, chk_H, img_chk)
            chk_rois = get_wechat_roi_boxes(chk_layout)
            res_hdr = ocr_crop_roi(img_chk, chk_rois['header'], max_w=1000)
            chk_title = extract_active_chat_title(res_hdr, chk_layout)
            title_ok = bool(chk_title) and is_name_matched_strict(chk_title, [target])[0]
            if not title_ok and anchor:
                # 透明昵称会话顶栏永远无名字：改用聊天区消息锚点复核（打开的会话必须能看到这条待回消息）
                res_chat_chk = ocr_crop_roi(img_chk, chk_rois['chat'], max_w=1400)
                if any(_anchor_match(t, anchor) for _b, t, _s in res_chat_chk):
                    title_ok = True
                    log(f'🎯 [透明昵称兜底复核] 顶栏无名字，聊天区消息锚点复核通过【{target}】')
            if not title_ok:
                log(f'🚫 [安全熔断] 纠偏后顶栏仍为【{chk_title or '非目标'}】且消息锚点复核未通过，点击未生效，放弃本次发送防串发！')
                _ledger.release(_key)
                return False
            cur_W, cur_H, cur_layout = chk_W, chk_H, chk_layout
            log(f'🎯 [后台静默纠偏] 已重新切入【{target}】聊天视窗（顶栏复核通过）')
        else:
            log(f'🚫 [安全熔断] 未在列表中定位到目标【{target}】，放弃本次发送以防串发！')
            _ledger.release(_key)
            return False
    log(f'📤 正在回复【{target}】: {final_reply}')
    user_old_clip = None
    try:
        user_old_clip = pyperclip.paste()
    except Exception:
        pass
    user_orig_hwnd = user32.GetForegroundWindow()
    send_success = False
    send_unverified = False
    import random as _rng_mod
    _chunks = _se.humanized_chunks(final_reply, rng=_rng_mod.Random())
    for attempt in range(1, 3):
        if not safe_clipboard_copy(final_reply, retries=3, delay=0.03):
            log(f'⚠️ [剪贴板写入受阻(尝试 {attempt}/2)] 系统剪贴板被占用，稍后重试...')
            time.sleep(0.05)
            continue
        time.sleep(0.02)
        img_pre, _, _ = grab_wechat_window(hwnd)
        activate_wechat(hwnd)
        time.sleep(0.03)
        cur_fore = user32.GetForegroundWindow()
        if cur_fore != hwnd:
            log(f'🚫 [安全熔断(尝试 {attempt}/2)] 微信窗口未夺取到前台焦点 (当前前台HWND={cur_fore})，坚决终止按键模拟防串窗！')
            time.sleep(0.15)
            continue
        input_safe_y = int(cur_H - cur_layout['input_h'] * 0.55)
        input_safe_x = int(cur_layout['chat_start_x'] + 0.4 * (cur_W - cur_layout['chat_start_x']))
        post_click_client_point(hwnd, input_safe_x, input_safe_y)
        time.sleep(0.03)
        if user32.GetForegroundWindow() != hwnd:
            log(f'🚫 [安全熔断(尝试 {attempt}/2)] 点击输入框时光标脱失，终止击键！')
            continue
        try:
            _rng = _rng_mod.Random()
            for _ci, _chunk in enumerate(_chunks):
                if not safe_clipboard_copy(_chunk, retries=2, delay=0.02):
                    log(f'⚠️ [拟人化分块写入受阻(尝试 {attempt}/2, 块 {_ci + 1}/{len(_chunks)})] 回退整段粘贴')
                    safe_clipboard_copy(final_reply, retries=3, delay=0.03)
                    break
                user32.keybd_event(17, 0, 0, 0)
                user32.keybd_event(86, 0, 0, 0)
                time.sleep(0.02)
                user32.keybd_event(86, 0, 2, 0)
                user32.keybd_event(17, 0, 2, 0)
                time.sleep(_se.cpm_delay(len(_chunk), rng=_rng))
            safe_clipboard_copy(final_reply, retries=2, delay=0.02)
            time.sleep(0.03)
            user32.keybd_event(13, 0, 0, 0)
            time.sleep(0.02)
            user32.keybd_event(13, 0, 2, 0)
            time.sleep(0.04)
        finally:
            restore_user_foreground(user_orig_hwnd, hwnd)
        time.sleep(0.35)
        img_post, _, _ = grab_wechat_window(hwnd)
        verdict = verify_diff_bubble_success(img_pre, img_post, cur_layout)
        if verdict is True:
            send_success = True
            break
        elif verdict == 'UNCERTAIN':
            log(f'⚠️ [闭环验收异常] 离屏画面抓取受阻无法比对，安全熔断终止重试以防向好友【{target}】重复发消息！')
            send_success = True
            send_unverified = True
            break
        else:
            log(f'⚠️ [发送验收未通过(尝试 {attempt}/2)] Enter 已按、消息可能已送出；为避免重复发送，停止重试并按未验证处理（请人工留意【{target}】是否收到）。')
            send_success = True
            send_unverified = True
            break
    if user_old_clip:
        safe_clipboard_copy(user_old_clip, retries=2, delay=0.02)
    if send_success:
        if send_unverified:
            log(f'⚠️ [发送未验证] 已按发出处理并登记防重复，但未能抓图验证好友【{target}】是否收到，请留意确认！')
        else:
            log(f'✅ [后台静默秒回成功] 已回复【{target}】！(物理鼠标 0 移动，瞬态焦点已复原)')
    else:
        _ledger.release(_key)
        log('❌ [发送脱靶告警] 2 次尝试均在按键前熔断，未发送任何消息，已释放幂等占位。')
    return send_success


                    
def scan_and_reply_wechat(hwnd):
    global LAST_LAYOUT_KEY, LAST_HEADER_HASH, LAST_SIDEBAR_HASH, LAST_CHAT_HASH, LAST_FULL_SCAN_TIME, LAST_HEADER_OCR, LAST_SIDEBAR_OCR, LAST_CHAT_OCR
    ensure_default_desktop()
    cfg = load_config()
    if not cfg.get('monitoring_enabled', True) or _in_night_rest(cfg.get('night_rest') or {}):
        return None
    (img_wechat, rect, scale) = grab_wechat_window(hwnd)
    if not img_wechat:
        return None
    (W, H) = img_wechat.size
    if W <= 100 or H <= 100:
        return None
    arr_wechat = np.array(img_wechat)
    layout = compute_wechat_layout(W, H, arr_wechat)
    rois = get_wechat_roi_boxes(layout)
    crop_x1 = max(0, int(layout['chat_start_x'] + 10))
    crop_y1 = max(0, int(layout['header_h'] + 10))
    crop_x2 = min(W, int(W - 5))
    crop_y2 = min(H, int(H - int(layout['input_h'] * 0.7)))
    chat_patch = arr_wechat[crop_y1:crop_y2, crop_x1:crop_x2]
    curr_chat_hash = hashlib.md5(chat_patch.tobytes()).hexdigest()
    (hdr_x1, hdr_y1, hdr_x2, hdr_y2) = rois['header']
    header_patch = arr_wechat[hdr_y1:hdr_y2, hdr_x1:hdr_x2]
    curr_header_hash = hashlib.md5(header_patch.tobytes()).hexdigest()
    sidebar_patch = arr_wechat[:, :layout['chat_start_x']]
    sr, sg, sb = sidebar_patch[:, :, 0].astype(int), sidebar_patch[:, :, 1].astype(int), sidebar_patch[:, :, 2].astype(int)
    red_mask = (sr >= 190) & (sg <= 115) & (sb <= 115) & (sr > sg + 55)
    has_red_pixels = np.sum(red_mask) >= 15
    curr_sidebar_hash = hashlib.md5(sidebar_patch.tobytes()).hexdigest()
    now_ts = time.time()
    layout_key = (W, H, layout['sidebar_w'], layout['chat_start_x'], layout['header_h'], layout['input_h'])
    layout_changed = layout_key != LAST_LAYOUT_KEY
    header_changed = layout_changed or curr_header_hash != LAST_HEADER_HASH or LAST_HEADER_OCR is None
    sidebar_changed = layout_changed or curr_sidebar_hash != LAST_SIDEBAR_HASH or LAST_SIDEBAR_OCR is None
    chat_changed = layout_changed or curr_chat_hash != LAST_CHAT_HASH or LAST_CHAT_OCR is None
    if not header_changed and not sidebar_changed and not chat_changed and not has_red_pixels and not SEND_FAIL_RETRY and now_ts - LAST_FULL_SCAN_TIME < 1.0:
        return None
    LAST_LAYOUT_KEY = layout_key
    LAST_HEADER_HASH = curr_header_hash
    LAST_SIDEBAR_HASH = curr_sidebar_hash
    LAST_CHAT_HASH = curr_chat_hash
    LAST_FULL_SCAN_TIME = now_ts
    if header_changed:
        LAST_HEADER_OCR = ocr_crop_roi(img_wechat, rois['header'], max_w = 1000)
    if sidebar_changed:
        LAST_SIDEBAR_OCR = ocr_crop_roi(img_wechat, rois['sidebar'], max_w = 800)
    if chat_changed:
        LAST_CHAT_OCR = ocr_crop_roi(img_wechat, rois['chat'], max_w = 1280)
    res_header = LAST_HEADER_OCR or []
    res_sidebar = LAST_SIDEBAR_OCR or []
    res_chat = LAST_CHAT_OCR or []
    if not res_header and not res_sidebar and not res_chat:
        _warn_ocr_empty()
        return None
    whitelist_mode = cfg.get('whitelist_mode', True)
    whitelist = [ w for w in cfg.get('whitelist') or [] if isinstance(w, str) ]
    blacklist = [ b for b in cfg.get('blacklist') or [] if isinstance(b, str) ]
    ignored_keywords = cfg.get('ignored_keywords', [])
                        
    def is_valid_non_whitelist_target(name_str):
        if not name_str or len(str(name_str).strip()) < 2:
            return False
        n = str(name_str).strip()
        if any((b_name in n for b_name in blacklist if b_name.strip())):
            return False
        if is_group_chat_name(n):
            return False
        if n in ('微信', '搜索', '文件传输助手', '朋友圈', '订阅号', '服务通知', '腾讯新闻'):
            return False
        return True

    sidebar_w = layout['sidebar_w']
    chat_start_x = layout['chat_start_x']
    session_items = []
    for b, txt, sc in res_sidebar:
        cx = (b[0][0] + b[1][0]) / 2.0
        cy = (b[0][1] + b[2][1]) / 2.0
        if sidebar_w <= cx <= chat_start_x and layout['header_h'] + 5 <= cy <= layout['total_h_px'] - 20:
            session_items.append((cy, cx, txt.strip(), b))
    session_items.sort(key = (lambda x: x[0]))
    active_green_text = None
    max_green_count = 0
    red_badge_candidates = []
    for cy, cx, text_clean, b in session_items:
        if any((b_name in text_clean for b_name in blacklist if b_name.strip())):
            continue
        min_y = max(0, int(cy - 18))
        max_y = min(H, int(cy + 18))
        patch = arr_wechat[min_y:max_y, sidebar_w:chat_start_x]
        pr, pg, pb = patch[:, :, 0].astype(int), patch[:, :, 1].astype(int), patch[:, :, 2].astype(int)
        green_pixels = np.sum((pg > pr + 25) & (pg > pb + 25) & (pg > 80))
        if green_pixels > 1200 and green_pixels > max_green_count:
            max_green_count = green_pixels
            active_green_text = text_clean
        if whitelist_mode:
            (matched, target) = is_name_matched_strict(text_clean, whitelist)
        else:
            matched = is_valid_non_whitelist_target(text_clean)
            clean_name = re.sub('^\\d{1,2}(?=[^\\d])', '', text_clean).strip()
            target = re.split('\\s+', clean_name, maxsplit = 1)[0].strip()
        if not matched:
            continue
        if not has_red_badge_by_text_anchor(arr_wechat, b, layout):
            continue
        red_badge_candidates.append((cy, target))
    active_right_title = extract_active_chat_title(res_header, layout)
    current_active_target = None
    if whitelist_mode:
        if active_right_title:
            (matched_right, right_target) = is_name_matched_strict(active_right_title, whitelist)
            if matched_right:
                current_active_target = right_target
        elif any((str(w).strip().upper() == '@BLANK' for w in whitelist)):
            current_active_target = '@BLANK'
        if not current_active_target and active_green_text:
            (matched_left, left_target) = is_name_matched_strict(active_green_text, whitelist)
            if matched_left:
                current_active_target = left_target
    elif active_right_title and is_valid_non_whitelist_target(active_right_title):
        current_active_target = active_right_title.strip()
    elif active_green_text and is_valid_non_whitelist_target(active_green_text):
        clean_green = re.sub('^\\d{1,2}(?=[^\\d])', '', active_green_text).strip()
        current_active_target = re.split('\\s+', clean_green, maxsplit = 1)[0].strip()
    if current_active_target:
        enable_image_vision = bool(cfg.get('enable_image_vision', True))
        enable_voice_to_text = bool(cfg.get('enable_voice_to_text', False))
        chat_bubbles = parse_chat_bubbles_chromatic(res_chat, img_wechat, layout, ignored_keywords, skip_voice_duration = enable_voice_to_text)
        if mv_engine is not None and enable_voice_to_text:
            try:
                now_v = time.time()
                expired_keys = [ k for k, ts in VOICE_CONVERTED_CACHE.items() if now_v - ts > 300 ]
                for ek in expired_keys:
                    VOICE_CONVERTED_CACHE.pop(ek, None)
                pending_voices = mv_engine.detect_pending_voice_bubbles(res_chat, img_wechat, layout, chat_bubbles)
                for vc in pending_voices:
                    v_key = (current_active_target, int(vc['cy'] // 25), vc['duration'])
                    if v_key in VOICE_CONVERTED_CACHE:
                        continue
                    VOICE_CONVERTED_CACHE[v_key] = now_v
                    ok_v = mv_engine.trigger_voice_to_text_safe(hwnd, vc, ocr_engine, grab_wechat_window, log)
                    if not ok_v:
                        continue
                    reset_scan_caches(chat_only = True)
                    return None
            except Exception as e:
                log(f'''⚠️ [语音识别异常，已跳过] {e}''')
        (pending_bubbles, combined_text) = extract_pending_incoming_messages(chat_bubbles) if chat_bubbles else ([], '')
        pending_images = []
        if mv_engine is not None and enable_image_vision:
            try:
                pending_images = mv_engine.detect_pending_image_bubbles(img_wechat, layout, res_chat, chat_bubbles)
                if pending_images and pending_bubbles:
                    pending_bubbles = mv_engine.filter_text_bubbles_overlapping_images(pending_bubbles, pending_images)
                    combined_text = '，'.join((b['text'].strip() for b in pending_bubbles if b['text'].strip()))
            except Exception as e:
                log(f'''⚠️ [图片检测异常，已降级纯文本] {e}''')
                pending_images = []
        if combined_text and mv_engine is not None and any((h in combined_text for h in mv_engine.VOICE_FAIL_HINTS)):
            combined_text = '（好友发来一段语音但系统无法识别语音内容，请用主人自然口语礼貌告诉对方刚那条语音没听清、让打字说一下）'
        has_pending_msg = bool(pending_bubbles and combined_text or pending_images)
        if has_pending_msg:
            def _make_sig(p_bubbles, c_text, p_imgs, all_b_cnt):
                if p_imgs:
                    img_hashes = tuple((im['img_hash'] for im in p_imgs))
                    ys = ([int(p_bubbles[-1]['last_y'])] if p_bubbles else [0]) + [int(im['last_y']) for im in p_imgs]
                    last_y_val = max(ys)
                    return ('IMG', current_active_target, c_text, img_hashes, last_y_val)
                return (current_active_target, c_text, int(p_bubbles[-1]['last_y']), all_b_cnt)
            current_sig = _make_sig(pending_bubbles, combined_text, pending_images, len(chat_bubbles))
            if LAST_PROCESSED_SIGNATURE.get(current_active_target) != current_sig:
                time.sleep(0.35)
                (img_latest, _, _) = grab_wechat_window(hwnd)
                if img_latest:
                    latest_patch = np.array(img_latest)[crop_y1:crop_y2, crop_x1:crop_x2]
                    new_chat_hash = hashlib.md5(latest_patch.tobytes()).hexdigest()
                    if new_chat_hash != curr_chat_hash:
                        time.sleep(0.15)
                        (img_settled, _, _) = grab_wechat_window(hwnd)
                        if img_settled:
                            res_lat = ocr_crop_roi(img_settled, (crop_x1, crop_y1, crop_x2, crop_y2), max_w = None)
                            chat_bubbles_lat = parse_chat_bubbles_chromatic(res_lat, img_settled, layout, ignored_keywords, skip_voice_duration = enable_voice_to_text)
                            (pending_lat, combined_lat) = extract_pending_incoming_messages(chat_bubbles_lat) if chat_bubbles_lat else ([], '')
                            imgs_lat = []
                            if mv_engine is not None and enable_image_vision:
                                try:
                                    imgs_lat = mv_engine.detect_pending_image_bubbles(img_settled, layout, res_lat, chat_bubbles_lat)
                                    if imgs_lat and pending_lat:
                                        pending_lat = mv_engine.filter_text_bubbles_overlapping_images(pending_lat, imgs_lat)
                                        combined_lat = '，'.join((b['text'].strip() for b in pending_lat if b['text'].strip()))
                                except Exception:
                                    imgs_lat = []
                            if (pending_lat and combined_lat) or imgs_lat:
                                pending_bubbles = pending_lat
                                combined_text = combined_lat
                                pending_images = imgs_lat
                                current_sig = _make_sig(pending_bubbles, combined_text, pending_images, len(chat_bubbles_lat))
                if pending_images and combined_text:
                    log(f'''\n📩 [当前会话锁定·图文聚合] 收到好友【{current_active_target}】消息({len(pending_bubbles)}条文字 + {len(pending_images)}张图片): "{combined_text}"''')
                elif pending_images:
                    log(f'''\n🖼️ [当前会话锁定·图片识别] 收到好友【{current_active_target}】发来的 {len(pending_images)} 张图片/表情包''')
                else:
                    log(f'''\n📩 [当前会话锁定·连发聚合] 收到当前好友【{current_active_target}】新消息({len(pending_bubbles)}条): "{combined_text}"''')
                ai_reply = generate_ai_reply(current_active_target, combined_text, images = pending_images)
                if ai_reply:
                    prefix = cfg.get('reply_prefix', '') if cfg.get('include_prefix', False) else ''
                    final_reply = f'''{prefix}{ai_reply}'''
                    reply_delay = cfg_float(cfg, 'reply_delay_seconds', 0.0)
                    if reply_delay > 0:
                        time.sleep(reply_delay)
                    success = send_reply_instant(hwnd, rect, layout, current_active_target, final_reply, anchor=combined_text, screen_target=(cfg.get('screen_names') or {}).get(current_active_target))
                    if success:
                        LAST_PROCESSED_SIGNATURE[current_active_target] = current_sig
                        SEND_FAIL_RETRY.pop(current_sig, None)
                        return None
                    fail_count = SEND_FAIL_RETRY.get(current_sig, 0) + 1
                    SEND_FAIL_RETRY[current_sig] = fail_count
                    if fail_count >= 2:
                        LAST_PROCESSED_SIGNATURE[current_active_target] = current_sig
                        SEND_FAIL_RETRY.pop(current_sig, None)
                        log(f'''🚫 [重试超限熔断] 好友【{current_active_target}】消息连续 2 次发送脱靶，已放弃该条回复以防死循环。''')
                        return None
                    log(f'''⚠️ [发送脱靶记录] 好友【{current_active_target}】第 {fail_count} 次发送未成，将在下个心跳周期进行 1 次补偿重试。''')
                    return None
                log(f'''⚠️ [AI生成跳过] 好友【{current_active_target}】消息未获得有效AI回复 (API超时/网络抖动或未配Key)，登记签名防空转。''')
                LAST_PROCESSED_SIGNATURE[current_active_target] = current_sig
                return None
            if current_sig in SEND_FAIL_RETRY:
                return None
    if red_badge_candidates:
        now_ts = time.time()
        valid_candidates = []
        for cand_y, cand_target in red_badge_candidates:
            if current_active_target and cand_target == current_active_target:
                continue
            if active_right_title and is_name_matched_strict(active_right_title, [
                cand_target])[0]:
                continue
            if cand_target in LAST_CLICKED_CANDIDATE_TIME and now_ts - LAST_CLICKED_CANDIDATE_TIME[cand_target] < 3.0:
                continue
            valid_candidates.append((cand_y, cand_target))
        if valid_candidates:
            (cand_y, cand_target) = valid_candidates[0]
            LAST_CLICKED_CANDIDATE_TIME[cand_target] = now_ts
            log(f'''\n🔔 [当前已回完·极速切入] 发现白名单好友【{cand_target}】未读红点，正在锁定切入...''')
            click_x = int(layout['sidebar_w'] + 0.45 * (layout['chat_start_x'] - layout['sidebar_w']))
            post_click_client_point(hwnd, click_x, int(cand_y))
            time.sleep(0.35)
            reset_scan_caches(chat_only = False)
            return None








                    
def _db_load_state():
    '''读上次处理到哪了（游标 + 已回过的签名），重启不重复回。'''
    global DB_CURSOR, DB_DONE_SIGS
                        
    try:
        with open(DB_STATE_FILE, 'r', encoding = 'utf-8') as f:
            st = json.load(f)
        cur = st.get('cursor')
        DB_CURSOR = float(cur) if cur else None
        DB_DONE_SIGS = set((tuple(x) for x in st.get('sigs') or [] if isinstance(x, (list, tuple))))
        return None
    except Exception:
        return None



                    
def _db_save_state():
                        
    try:
        tmp = DB_STATE_FILE + '.tmp'
        with open(tmp, 'w', encoding = 'utf-8') as f:
            json.dump({
                'cursor': DB_CURSOR,
                'sigs': [ list(s) for s in list(DB_DONE_SIGS)[-300:] ] }, f, ensure_ascii = False)
        os.replace(tmp, DB_STATE_FILE)
        return None
    except Exception:
        return None



                    
def get_db_reader(cfg):
    '''连上本机微信聊天记录库（只读工作号；密钥运行时从微信进程内存取，不落盘）。'''
    global DB_READER
    if DB_READER is not None:
        return DB_READER
    if wx_db_read is None:
        log('⚠️ [数据库读消息] wx_db_read 模块没装上，无法读聊天记录')
        return None
    dbc = cfg.get('db_read') or { }
    db_dir = str(dbc.get('db_dir') or '').strip()
    if not db_dir or not os.path.isdir(db_dir):
        log(f'''⚠️ [数据库读消息] 没配 db_read.db_dir 或目录不存在：{db_dir or '（空）'}''')
        return None
    DB_READER = wx_db_read.WxDbReader(db_dir).open()
    log(f'''🔓 [数据库读消息] 已连上微信聊天记录库（只读工作号），共 {len(DB_READER.chats())} 个会话''')
    return DB_READER

                    
def _db_reset_reader():
    global DB_READER
                        
    try:
        if DB_READER is not None:
            DB_READER.close()
    except Exception:
        pass
    DB_READER = None


                    
def get_wx_voice(cfg):
    '''微信语音转文字器（懒加载：第一次真遇到语音才取密钥、载模型）。'''
    global WX_VOICE
    if WX_VOICE is not None:
        return WX_VOICE
    vc = cfg.get('voice_to_text') or { }
    if not vc.get('enabled', False):
        return None
                        
    try:
        import wx_voice
    except Exception as e:
        log(f'''⚠️ [语音转文字] wx_voice 模块没装上：{e}''')
        return None
    dbc = cfg.get('db_read') or { }
    db_dir = str(dbc.get('db_dir') or '').strip()
    if not db_dir or not os.path.isdir(db_dir):
        log('⚠️ [语音转文字] 没配 db_read.db_dir，无法读微信媒体库')
        return None
    model_dir = str(vc.get('model_dir') or '').strip() or None
    if model_dir and not os.path.isfile(os.path.join(model_dir, 'model.int8.onnx')):
        log('⚠️ [语音转文字] 配置的模型目录缺 model.int8.onnx，尝试自动加载 models 目录下的模型')
        model_dir = None
    if not model_dir:
        root = os.path.dirname(wx_voice.DEFAULT_MODEL_DIR)
        if os.path.isdir(root):
            for name in sorted(os.listdir(root)):
                d = os.path.join(root, name)
                if os.path.isfile(os.path.join(d, 'model.int8.onnx')) and os.path.isfile(os.path.join(d, 'tokens.txt')):
                    model_dir = d
                    log('🎙️ [语音转文字] 自动加载模型目录: %s' % d)
                    break
    WX_VOICE = wx_voice.WxVoice(db_dir, model_dir = model_dir, log = log)
    return WX_VOICE


                    
def _db_pending_texts(cfg, chat_username, nm, pending):
    '''把待回消息拼成一句话；语音先转成文字再交给 AI。
    只转最新 max_voices 条语音；如果全是转不出来的语音就返回 None（本轮先不回，等微信下载好再试）。'''
    vc = cfg.get('voice_to_text') or { }
    max_v = int(cfg_float(vc, 'max_voices', 3))
    voice_ids = [ int(m['local_id']) for m in pending if str(m.get('kind')) == '34' ]
    allow = set(voice_ids[-max_v:]) if max_v > 0 else set()
    texts = []
    for m in pending:
        if str(m.get('kind')) != '34' or int(m['local_id']) not in allow:
            texts.append(wx_db_read.readable(m))
            continue
        v = get_wx_voice(cfg)
        if v is None:
            texts.append(wx_db_read.readable(m))
            continue
        (text, why) = v.transcribe(chat_username, int(m['local_id']), str(m.get('server_id') or ''))
        if text:
            log(f'''🎙️ [语音转文字] 【{nm}】语音 → {text}''')
            texts.append('[语音] ' + text)
            continue
        log(f'''🎙️ [语音转文字] 【{nm}】这条语音没转出来（{why}）''')
        texts.append(wx_db_read.readable(m))
    texts = [ t for t in texts if t ]
    if texts and all((t.strip() == '[语音]' for t in texts)):
        return None
    return '，'.join(texts)
    m = None
    t = None

                    
def scan_and_reply_db():
    '''读聊天记录拿所有新消息（全程不抓窗口）；白名单好友的未回消息交给 AI 回。
    只有真正要发消息的那一刻才看一眼微信窗口（防发错人）。'''
    global DB_CURSOR, DB_READER_FAILS, DB_CURSOR, DB_READER_FAILS
    cfg = load_config()
    dbc = cfg.get('db_read') or { }
    whitelist_mode = cfg.get('whitelist_mode', True)
    whitelist = [ w for w in cfg.get('whitelist') or [] if isinstance(w, str) ]
    blacklist = [ b for b in cfg.get('blacklist') or [] if isinstance(b, str) ]
    max_age = cfg_float(dbc, 'pending_max_age_minutes', 30) * 60
    tail_limit = int(cfg_float(dbc, 'tail_limit', 40))
    ctx_n = int(cfg_float(dbc, 'context_messages', 12))
    if DB_CURSOR is None:
        _db_load_state()
    if DB_CURSOR is None:
        DB_CURSOR = time.time() - cfg_float(dbc, 'lookback_minutes', 30) * 60
                        
    try:
        reader = get_db_reader(cfg)
        if reader is None:
            return None
        DB_READER_FAILS = 0
        now = time.time()
        new_msgs = reader.new_messages(DB_CURSOR)
        if new_msgs:
            name_of = { c['username']: c['name'] for c in reader.chats() }
            for m in new_msgs:
                if m['direction'] != 'in':
                    continue
                key = (m['chat_username'], int(m['local_id']))
                if key in DB_LOGGED:
                    continue
                DB_LOGGED.add(key)
                nm = name_of.get(m['chat_username'], m['chat_username'])
                if any((b in nm for b in blacklist if b.strip())):
                    continue
                log(f'''📨 [聊天记录·新消息] 【{nm}】{time.strftime('%H:%M', time.localtime(m['ts']))} {wx_db_read.readable(m)[:80]}''')
            if len(DB_LOGGED) > 1000:
                DB_LOGGED.clear()
            DB_CURSOR = max(DB_CURSOR, max((m['ts'] for m in new_msgs)) - 5)
            _db_save_state()
    except Exception as e:
        DB_READER_FAILS += 1
        log(f'''⚠️ [数据库读消息异常] {e}（连续 {DB_READER_FAILS} 次）''')
        if DB_READER_FAILS >= 2:
            _db_reset_reader()
        return None
    for chat in reader.chats():
        if chat['type'] != 'private':
            continue
        nm = chat['name']
        if any((b in nm for b in blacklist if b.strip())):
            continue
        if whitelist_mode:
            (matched, target) = is_name_matched_strict(nm, whitelist)
            if not matched:
                continue
        else:
            target = nm
        try:
            pending = reader.pending_tail(chat['username'], limit = tail_limit)
        except Exception as e:
            log(f'''⚠️ [数据库读消息] 读【{nm}】失败：{e}''')
            continue
        if not pending:
            continue
        last = pending[-1]
        if now - last['ts'] > max_age:
            continue
        combined = _db_pending_texts(cfg, chat['username'], nm, pending)
        if not combined:
            continue
        sig = (chat['username'], int(last['local_id']), combined)
        if sig in DB_DONE_SIGS or SEND_FAIL_RETRY.get(sig, 0) >= 2:
            continue
        (hwnd, _ver) = get_wechat_hwnd()
        if not hwnd:
            log(f'''⚠️ [发送前检查] 没找到工作号微信窗口（指纹不匹配），【{target}】这条先不回''')
            return None
        (img, rect, _scale) = grab_wechat_window(hwnd)
        if not img:
            log(f'''⚠️ [发送前检查] 抓不到微信画面（窗口被最小化/收进托盘？），【{target}】这条先不回''')
            return None
        (W, H) = img.size
        layout = compute_wechat_layout(W, H, img)
        log(f'''\n📩 [聊天记录·待回] 【{target}】{len(pending)} 条: "{combined}"''')
        ctx = ''
        try:
            hist = reader.tail(chat['username'], limit = ctx_n)
            lines = []
            for m in hist:
                who = '我' if m['direction'] == 'out' else '对方'
                lines.append(f'''{time.strftime('%H:%M', time.localtime(m['ts']))} {who}: {wx_db_read.readable(m)[:120]}''')
            if lines:
                ctx = '【本会话最近聊天记录（来自本机数据库，精准无误差）】:\n' + '\n'.join(lines) + '\n以上为真实记录，只回复对方最新未回的内容，绝不重复已答过的。\n'
        except Exception:
            ctx = ''
        ai_reply = generate_ai_reply(target, combined, db_context = ctx)
        if not ai_reply:
            log(f'''⚠️ [AI生成跳过] 【{target}】未获得有效回复（桥接超时或未配 AI）''')
            DB_DONE_SIGS.add(sig)
            _db_save_state()
            return None
        prefix = cfg.get('reply_prefix', '') if cfg.get('include_prefix', False) else ''
        ok = send_reply_instant(hwnd, rect, layout, target, f'''{prefix}{ai_reply}''', anchor=combined, screen_target=(cfg.get('screen_names') or {}).get(target))
        if ok:
            DB_DONE_SIGS.add(sig)
            SEND_FAIL_RETRY.pop(sig, None)
            _db_save_state()
            return None
        n = SEND_FAIL_RETRY.get(sig, 0) + 1
        SEND_FAIL_RETRY[sig] = n
        if n >= 2:
            DB_DONE_SIGS.add(sig)
            _db_save_state()
            log(f'''🚫 [重试超限] 【{target}】连续 2 次没发出去，放弃这条（等你人工处理）''')
            return None
        log(f'''⚠️ [发送失败] 【{target}】第 {n} 次没发出去，下一轮再试一次''')
        return None
    return None





                    
def main_loop():
    try:
        with open(PID_FILE, 'w', encoding = 'utf-8') as f:
            f.write(str(os.getpid()))
    except Exception:
        pass
    log('============================================================')
    log('🚀 PC 微信真人拟真 AI 自动回复系统已启动')
    try:
        mode = str(load_config().get('read_mode', 'ocr')).strip().lower()
    except Exception:
        mode = 'ocr'
    if mode == 'db':
        log('   读消息方式: 聊天记录数据库（不抓窗口，能拿到所有新消息）')
    else:
        log('   读消息方式: 抓窗口 + OCR 识别（旧方式）')
    log('============================================================')
    while True:
        try:
            cfg = load_config()
            if str(cfg.get('read_mode', 'ocr')).strip().lower() == 'db':
                scan_and_reply_db()
                interval = cfg_float(cfg.get('db_read') or { }, 'poll_seconds', 3)
            else:
                (hwnd, ver) = get_wechat_hwnd()
                if hwnd:
                    if ACCOUNT_HASH is None:
                        ah = get_account_hash(hwnd)
                        if ah:
                            inst = os.environ.get('WECHAT_BOT_INSTANCE', '0')
                            log(f'''👤 [账号指纹] 实例{inst} 头像指纹 = {ah}（填入 config 的 accounts[].avatar_hash 绑定分账号规则）''')
                    scan_and_reply_wechat(hwnd)
                interval = cfg_float(cfg, 'check_interval_seconds', 0.8)
            time.sleep(interval)
        except Exception as e:
            log(f'''⚠️ [主循环未捕获异常] {e}''')
            time.sleep(1.0)





if __name__ == '__main__':
    main_loop()





