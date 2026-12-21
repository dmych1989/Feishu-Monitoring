# Source Generated with Decompyle++
# File: C:\Users\Administrator\.workbuddy\skills\自动微信QQ客服\scripts\qq_ai_bot.pyc (Python 3.12)

import os
import sys
import time
import json
import re
import hashlib
import ctypes
import subprocess
from ctypes import wintypes
import numpy as np
from PIL import Image, ImageGrab
import requests
import pyperclip
from rapidocr_onnxruntime import RapidOCR

global _QQ_OFFLINE, DB_READER, DB_READER_FAILS, DB_CURSOR, DB_DONE_SIGS, LAST_CHAT_HASH, LAST_SIDEBAR_HASH, LAST_HEADER_HASH, LAST_FULL_SCAN_TIME, LAST_LAYOUT_KEY, LAST_HEADER_OCR, LAST_SIDEBAR_OCR, LAST_CHAT_OCR, _LAST_CALIBRATED_LOG_KEY, LAST_CAPTURE_WARN, LAST_OCR_EMPTY_WARN, STARTUP_GUARD_ARMED, STARTUP_CHAT_TITLE

try:
    import knowledge_base as kb_engine
except Exception:
    kb_engine = None

try:
    import media_vision as mv_engine
except Exception:
    mv_engine = None

try:
    import direction_fusion as df_engine
except Exception:
    df_engine = None

try:
    import qq_voice
except Exception:
    qq_voice = None

try:
    import qq_voice_offline
except Exception:
    qq_voice_offline = None

_QQ_OFFLINE = None

def _qq_offline(model_dir=None, uin=None):
    '''离线识别器（第一次用到才建，省内存）。'''
    global _QQ_OFFLINE
    if _QQ_OFFLINE is None and qq_voice_offline is not None:
        root = None
        if uin:
            root = os.path.join(os.path.expanduser('~'), 'Documents', 'Tencent Files', str(uin), 'nt_qq', 'nt_data', 'Ptt')
        _QQ_OFFLINE = qq_voice_offline.QqVoiceOffline(model_dir=model_dir or None, ptt_root=root, log=log)
    return _QQ_OFFLINE

try:
    import qq_db_read
except Exception:
    qq_db_read = None

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
shcore = ctypes.windll.shcore
kernel32 = ctypes.windll.kernel32
_H = wintypes.HANDLE
user32.GetWindowDC.argtypes = [_H]
user32.GetWindowDC.restype = _H
user32.ReleaseDC.argtypes = [_H, _H]
user32.ReleaseDC.restype = ctypes.c_int
gdi32.CreateCompatibleDC.argtypes = [_H]
gdi32.CreateCompatibleDC.restype = _H
gdi32.CreateCompatibleBitmap.argtypes = [_H, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = _H
gdi32.SelectObject.argtypes = [_H, _H]
gdi32.SelectObject.restype = _H
gdi32.GetDIBits.argtypes = [_H, _H, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
gdi32.GetDIBits.restype = ctypes.c_int
gdi32.DeleteObject.argtypes = [_H]
gdi32.DeleteObject.restype = wintypes.BOOL
gdi32.DeleteDC.argtypes = [_H]
gdi32.DeleteDC.restype = wintypes.BOOL
user32.PrintWindow.argtypes = [_H, _H, wintypes.UINT]
user32.PrintWindow.restype = wintypes.BOOL
user32.GetWindowRect.argtypes = [_H, ctypes.POINTER(wintypes.RECT)]
user32.IsWindowVisible.argtypes = [_H]
user32.IsIconic.argtypes = [_H]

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
CONFIG_FILE = os.environ.get('QQ_BOT_CONFIG') or _cfg_arg or os.path.join(BASE_DIR, 'qq_config.json')
# 多账号并行：非历史配置的状态文件按 cfg 名加后缀，避免多引擎互踩游标/会话映射。
_CFG_STEM = os.path.splitext(os.path.basename(CONFIG_FILE))[0]
_LEGACY_CFG = (_CFG_STEM == 'qq_config')
def _state_file(base):
    if _LEGACY_CFG:
        return os.path.join(BASE_DIR, base)
    stem, ext = os.path.splitext(base)
    return os.path.join(BASE_DIR, '%s_%s%s' % (stem, _CFG_STEM, ext))
CONVO_MAP_FILE = _state_file('qq_convo_map.json')
PID_FILE = _state_file('qq_bot.pid')
LOG_FILE = _state_file('qq_bot.log')

try:
    if sys.stdout:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    if sys.stderr:
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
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
LAST_PROCESSED_SIGNATURE = {}
API_CONVERSATION_HISTORY = {}
LAST_CLICKED_CANDIDATE_TIME = {}
SEND_FAIL_RETRY = {}
VOICE_CONVERTED_CACHE = {}
DB_READER = None
DB_READER_FAILS = 0
DB_CURSOR = None
DB_DONE_SIGS = set()
DB_LOGGED = set()
DB_UNRESOLVED = set()
DB_STATE_FILE = _state_file('qq_db_state.json')
DEFERRED_QUEUE = None
CONTROL_TRACKER = None
if df_engine is not None:
    CONTROL_TRACKER = df_engine.ControlIdentityTracker()
    try:
        DEFERRED_QUEUE = df_engine.DeferredMessageQueue(path=_state_file('direction_deferred_qq.json'), ttl_seconds=90, max_retry=3, settle_seconds=3)
    except Exception:
        DEFERRED_QUEUE = None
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
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding = 'utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {
        'whitelist_mode': True,
        'whitelist': [
            '我的手机'],
        'blacklist': [
            'QQ邮箱提醒',
            '群助手',
            '腾讯新闻',
            'QQ团队'],
        'ai_engine': 'openai_api',
        'openai_api': {
            'api_key': 'workbuddy',
            'api_base': 'http://127.0.0.1:18912/v1',
            'model': 'workbuddy',
            'temperature': 0.7 },
        'system_prompt': '你是QQ账号的主人（真实本人）。请以我（主人本人）的第一人称、自然口语、亲切随和的日常语气直接回复QQ好友的消息。就像我本人在用手机打字聊天一样自然。严禁透露任何AI、机器人或助理身份，严禁使用客套机械的客服腔，严禁输出任何解释或markdown格式，直接输出我回复的那句话。',
        'reply_delay_seconds': 0.0,
        'check_interval_seconds': 0.8,
        'ignored_keywords': [
            '按住鼠标',
            '语音输入文字',
            '按住说话',
            '按Enter发送',
            '发送(S)',
            '按 Enter 发送',
            '发送'],
        'friend_personas': { } }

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
    sidebar_w = max(45, int(0.062 * W))
    chat_start_x = max(300, int(0.357 * W))
    header_h = max(60, int(0.076 * H))
    input_h = min(200, max(110, int(0.133 * H)))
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

def _get_qq_pids():
    '''用 tasklist 取 QQ.exe 主进程 pid 集合（排除 QQEX.exe 小程序/扩展进程）'''
    pids = set()
    try:
        out = subprocess.check_output(['tasklist', '/FI', 'IMAGENAME eq QQ.exe', '/FO', 'CSV'], stderr=subprocess.DEVNULL, creationflags=134217728).decode('gbk', 'ignore')
        for line in out.splitlines():
            parts = [p.strip('"') for p in line.split('","')]
            if len(parts) >= 3 and parts[0] == 'QQ.exe':
                try:
                    pids.add(int(parts[1]))
                except ValueError:
                    continue
    except Exception:
        return pids
    return pids

def get_wechat_hwnd():
    ensure_default_desktop()
    qq_pids = _get_qq_pids()
    candidates = []
    def enum_proc(hwnd, lp):
        if not qq_pids:
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in qq_pids:
            return True
        class_buff = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, class_buff, 256)
        c = class_buff.value
        if 'Chrome_WidgetWin' in c:
            wname = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, wname, 256)
            t = wname.value
            candidates.append((hwnd, 9, t, False))
        return True
    cb = WNDENUMPROC(enum_proc)
    user32.EnumWindows(cb, 0)
    if candidates:
        visible_real = [c for c in candidates if user32.IsWindowVisible(c[0]) and not user32.IsIconic(c[0])]
        ordered = visible_real or candidates
        for cand in ordered:
            for _retry in range(3):
                try:
                    img_test, _, _ = grab_wechat_window(cand[0])
                    if img_test is not None and is_wechat_capture_valid(img_test):
                        ensure_render_widget_visible(cand[0])
                        return cand[0], cand[1]
                except Exception:
                    pass
                time.sleep(0.3)
        ensure_render_widget_visible(ordered[0][0])
        return ordered[0][0], ordered[0][1]
    return None, None

def ensure_render_widget_visible(hwnd):
    '''QQNT 的渲染子窗口（Chrome_RenderWidgetHostHWND）偶尔会变成"不可见"，
    此时鼠标点击会落到被禁用的 Intermediate D3D Window 上 → 窗口表现为
    "只能拖动、点不动"。这里做自愈：发现不可见就重新显示。
    （2026-12-10 实测：窗口被隐藏后用 SW_SHOWNOACTIVATE 恢复，渲染子窗口会留在不可见状态）'''
    try:
        kids = []
        def enum_child(ch, lp):
            kids.append(ch)
            return True
        cb = WNDENUMPROC(enum_child)
        user32.EnumChildWindows(hwnd, cb, 0)
        for ch in kids:
            buf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(ch, buf, 256)
            if buf.value == 'Chrome_RenderWidgetHostHWND' and not user32.IsWindowVisible(ch):
                user32.ShowWindow(ch, 5)
                log('🔧 [输入自愈] QQ 渲染子窗口不可见，已重新显示（否则窗口会点不动）')
                return True
    except Exception:
        return False
    return False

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

ALLOW_TRUNCATED_MATCH = True
ENGINE_START_TS = time.time()
STARTUP_GUARD_ARMED = True
STARTUP_CHAT_TITLE = None

def normalize_for_match(text):
    if not text:
        return ''
    t = str(text).lower().strip()
    t = re.sub('\\s+', '', t)
    t = t.replace('0', 'o').replace('1', 'l').replace('i', 'l')
    t_clean = re.sub('[\\^_\\~\\-\\.\\,\\\'\\"\\`\\+\\#\\@\\!\\:\\;\\|\\/\\\\]', '', t)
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
    if any(str(t).strip().upper() == '@BLANK' for t in (whitelist or [])):
        if contact_name is None or not str(contact_name).strip():
            return True, '@BLANK'
    if not contact_name or len(str(contact_name).strip()) < 2:
        return False, ''
    c_raw = str(contact_name).strip()
    raw_variants = [c_raw]
    stripped = re.sub('^\\d{1,2}(?=[^\\d])', '', c_raw).strip()
    if stripped and len(stripped) >= 2 and stripped != c_raw:
        raw_variants.append(stripped)
    for r in raw_variants:
        if is_group_chat_name(r):
            return False, ''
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
            if norm_ocr == norm_w:
                return True, t_clean
            if norm_ocr.startswith(norm_w):
                m = re.match(re.escape(t_clean), r, re.IGNORECASE)
                if m:
                    tail = r[m.end():]
                    if tail and re.match('[0-9A-Za-z\\u4e00-\\u9fff]', tail[0]):
                        continue
                return True, t_clean
            if norm_w.startswith(norm_ocr) and len(norm_w) <= len(norm_ocr) + 1:
                return True, t_clean
        if not ALLOW_TRUNCATED_MATCH:
            continue
        m_tr = re.search('(?:\\.{2,}|…+)', r)
        if not m_tr:
            continue
        head = r[:m_tr.start()].strip()
        if len(head) >= 4:
            norm_head = normalize_for_match(head)
            if not norm_head:
                continue
            for t in whitelist:
                t_clean = t.strip()
                if not t_clean:
                    continue
                norm_w = normalize_for_match(t_clean)
                if not norm_w:
                    continue
                if norm_w.startswith(norm_head):
                    return True, t_clean
    return False, ''

def match_group_target(text, groups):
    '''群聊识别：允许标题带 (人数) 后缀。
    返回 (群名, @我 名称列表) 或 (None, None)。'''
    if not text or not groups:
        return None, None
    t = str(text).strip()
    base = re.sub('\\s*[\\(（]\\d+[\\)）]\\s*$', '', t).strip()
    base = re.sub('^\\d{1,2}(?=[^\\d])', '', base).strip()
    if not base:
        return None, None
    norm_base = normalize_for_match(base)
    if not norm_base:
        return None, None
    for g in groups:
        if not isinstance(g, dict):
            continue
        gname = str(g.get('name') or '').strip()
        if not gname:
            continue
        norm_g = normalize_for_match(gname)
        if not norm_g:
            continue
        hit = norm_base == norm_g or len(norm_base) >= 4 and norm_g.startswith(norm_base)
        if not hit:
            continue
        at_names = [str(x).strip() for x in (g.get('at_me_names') or []) if str(x).strip()]
        return gname, at_names
    return None, None

def is_message_at_me(text, at_names):
    '''群消息里是否 @ 到我（忽略空白差异）。'''
    if not text or not at_names:
        return False
    flat = re.sub('\\s+', '', str(text))
    for n in at_names:
        n_flat = re.sub('\\s+', '', str(n))
        if not n_flat:
            continue
        if '@' + n_flat in flat:
            return True
    return False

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

BUILTIN_IGNORED_KEYWORDS = ['按住鼠标', '语音输入文字', '按住说话', '按Enter发送', '按Ctrl+Enter发送', '发送(S)']

def parse_chat_bubbles_chromatic(res, img_rgb, layout, ignored_keywords=None, skip_voice_duration=False, fusion_ctx=None):
    '''
    fusion_ctx（可选）：启用 QIQI 式多证据融合裁决。
    QQ 双方气泡同色，主证据是头像锚定，位置兜底为辅证；两者冲突判 pending。
    不传时行为与旧版一致（向后兼容）。
    '''
    arr = np.array(img_rgb)
    W, H = img_rgb.size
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
        if not (header_h + 15 < cy < H - int(input_h * 0.7)):
            continue
        if re.match('^\\d{1,2}:\\d{2}$', c_clean) or re.match('^\\d{1,2}/\\d{2}$', c_clean) or re.match('^\\d{4}-\\d{2}-\\d{2}', c_clean):
            continue
        if re.match('^星期[一二三四五六日天\\s]*[-—–]?\\s*\\d{1,2}:\\d{2}$', c_clean) or re.match('^\\d{1,2}月\\d{1,2}日', c_clean):
            continue
        if c_clean in ('昨天', '前天', '星期一', '星期二', '星期三', '星期四', '星期五', '星期六', '星期日', '查看更多消息', '重新编辑', '发送'):
            continue
        if any(c_clean.startswith(p) for p in ('[转账]', '微信转账', '已收款', '已被接收', '￥', '你撤回了一条消息')):
            continue
        if '拍了拍' in c_clean:
            continue
        if skip_voice_duration and mv_engine is not None and mv_engine.is_voice_duration_text(c_clean)[0]:
            continue
        min_x = max(0, int(min(pt[0] for pt in b) - 15))
        max_x = min(W, int(max(pt[0] for pt in b) + 15))
        min_y = max(0, int(min(pt[1] for pt in b) - 8))
        max_y = min(H, int(max(pt[1] for pt in b) + 8))
        patch = arr[min_y:max_y, min_x:max_x]
        pr, pg, pb = patch[:, :, 0].astype(int), patch[:, :, 1].astype(int), patch[:, :, 2].astype(int)
        green_mask = (pg > pr + 18) & (pg > pb + 18) & (pg > 45)
        has_green_bg = np.sum(green_mask) > 15
        blue_mask = (pb > pr + 18) & (pb > pg + 10) & (pb > 45)
        has_blue_bg = np.sum(blue_mask) > 15
        box_left = min(pt[0] for pt in b)
        box_right = max(pt[0] for pt in b)
        avatar_role = None
        if has_green_bg:
            is_incoming = False
            avatar_role = df_engine.ROLE_OUTGOING if df_engine else None
        else:
            right_gap = W - 90 - box_right
            left_gap = box_left - (chat_start_x + 70)
            side_incoming = left_gap < right_gap
            try:
                ly1 = max(0, int(min(pt[1] for pt in b)) - 12)
                ly2 = min(arr.shape[0], int(max(pt[1] for pt in b)) + 12)
                la_zone = arr[ly1:ly2, chat_start_x + 6:chat_start_x + 64]
                ra_zone = arr[ly1:ly2, W - 86:W - 14]
                def _content_cnt(zone):
                    '''以该区域自身中位色为底，统计明显偏离的像素数（头像=有内容，背景=纯色）'''
                    if not zone.size:
                        return 0
                    z = zone.reshape(-1, 3).astype(int)
                    med = np.median(z, axis=0)
                    return int(np.sum(np.abs(z - med).sum(axis=1) > 60))
                la_cnt = _content_cnt(la_zone)
                ra_cnt = _content_cnt(ra_zone)
                if ra_cnt > 150 and la_cnt <= 150:
                    is_incoming = False
                    avatar_role = df_engine.ROLE_OUTGOING if df_engine else None
                elif la_cnt > 150 and ra_cnt <= 150:
                    is_incoming = True
                    avatar_role = df_engine.ROLE_INCOMING if df_engine else None
                else:
                    is_incoming = side_incoming
            except Exception:
                is_incoming = side_incoming
        ambiguous = avatar_role is None and not has_green_bg
        if fusion_ctx is not None and df_engine is not None:
            try:
                digest = df_engine.body_digest(c_clean, fusion_ctx.get('target'))
                tracker = fusion_ctx.get('tracker')
                recycled = bool(tracker and tracker.is_recycled(digest, cy))
                right_gap = W - 90 - box_right
                left_gap = box_left - (chat_start_x + 70)
                pos_role = df_engine.ROLE_INCOMING if left_gap < right_gap else df_engine.ROLE_OUTGOING
                ev = []
                if avatar_role:
                    ev.append(df_engine.make_evidence('avatar_anchor', avatar_role, 0.85, '头像锚定(左=好友/右=我方)'))
                ev.append(df_engine.make_evidence(df_engine.EVIDENCE_GEOMETRY, pos_role, 0.55, '文本行相对位置兜底'))
                vetoes = []
                if fusion_ctx.get('expected_hash') and fusion_ctx.get('actual_hash'):
                    if str(fusion_ctx['expected_hash']).lower() != str(fusion_ctx['actual_hash']).lower():
                        vetoes.append('account_id_conflict: QQ账号指纹冲突')
                if recycled:
                    vetoes.append('recycled_control: 摘要位置跳变')
                verdict = df_engine.resolve_direction(ev, vetoes=vetoes)
                if verdict['role'] == df_engine.ROLE_PENDING:
                    pending = fusion_ctx.setdefault('pending', [])
                    pending.append({'digest': digest, 'target': fusion_ctx.get('target'), 'token': round(float(cy), 1), 'reason': verdict['reason'], 'text_len': len(c_clean)})
                    log(f'⏸️ [QQ方向待确认] 目标【{fusion_ctx.get("target")}】证据={verdict["reason"]}，暂存不回复（哈希{digest[:10]}）')
                    continue
                is_incoming = verdict['role'] == df_engine.ROLE_INCOMING
                fusion_ctx.setdefault('resolved', []).append(digest)
            except Exception as e:
                log(f'⚠️ [QQ方向融合异常，回退旧判据] {e}')
        raw_lines.append((cy, box_left, box_right, is_incoming, c_clean, ambiguous))
    raw_lines.sort(key=lambda x: x[0])
    for i in range(1, len(raw_lines)):
        cy, bl, br, inc, txt, amb = raw_lines[i]
        if not amb:
            continue
        pcy, _pbl, _pbr, pinc, _ptxt, _pamb = raw_lines[i - 1]
        if abs(cy - pcy) < 45:
            raw_lines[i] = (cy, bl, br, pinc, txt, False)
    merged_bubbles = []
    for cy, b_left, b_right, is_inc, text, _amb in raw_lines:
        if merged_bubbles and is_inc == merged_bubbles[-1]['is_incoming'] and abs(cy - merged_bubbles[-1]['last_y']) < 40:
            merged_bubbles[-1]['text'] += '，' + text
            merged_bubbles[-1]['last_y'] = cy
            continue
        merged_bubbles.append({'is_incoming': is_inc, 'first_y': cy, 'last_y': cy, 'text': text})
    return merged_bubbles

def sync_deferred_direction(fusion_ctx, cfg):
    '''QQ 待确认暂存队列同步：pending 入队、resolved 出队、超时丢弃（不补发）。'''
    if df_engine is None or DEFERRED_QUEUE is None or not fusion_ctx:
        return 0, 0, 0
    fusion_cfg = cfg.get('direction_fusion') or {}
    if fusion_cfg.get('enabled', True) is False:
        return 0, 0, 0
    added = resolved = dropped = 0
    try:
        for d in (fusion_ctx.get('resolved', []) or []):
            if DEFERRED_QUEUE.resolve(d):
                resolved += 1
        for p in (fusion_ctx.get('pending', []) or []):
            if DEFERRED_QUEUE.put(p['digest'], target=p.get('target'), msgtype='text', token=p.get('token'), evidence=p.get('reason')):
                added += 1
            else:
                DEFERRED_QUEUE.mark_retry(p['digest'])
        for item in DEFERRED_QUEUE.reap():
            dropped += 1
            log(f'''🗑️ [QQ待确认超时丢弃] 好友【{item.get("target")}】哈希{item["digest"][:10]} 重试{item.get("retries")}次仍无法裁决，不确认不补发''')
    except Exception as e:
        log(f'''⚠️ [QQ待确认队列同步异常] {e}''')
    if added or resolved or dropped:
        log(f'''📦 [QQ方向暂存队列] 新入队{added} / 出队{resolved} / 丢弃{dropped}，当前{len(DEFERRED_QUEUE)}条''')
    return added, resolved, dropped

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
            _msgs = db_eye.fetch('qq', sender, _mins)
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
    api_base = str(cfg.get('api_url') or oa.get('api_base') or '').strip().rstrip('/')
    url = api_base if api_base.endswith('/chat/completions') else f'{api_base}/chat/completions'
    key = cfg.get('api_key') or oa.get('api_key') or ''
    model = cfg.get('api_model') or oa.get('model') or 'workbuddy'
    temperature = cfg_float(oa, 'temperature', 0.7)
    if not key or not url:
        log('⚠️ [未配置 AI 桥接] openai_api.api_base 未指向 WorkBuddy 桥接（127.0.0.1:18912/v1），跳过自动回复。')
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
    req_timeout = 90 if has_images else 120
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
                res2 = requests.post(url, headers=headers, json={'model': model, 'messages': messages, 'temperature': temperature}, timeout=12)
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

def _chat_bg_color(arr_v, layout):
    '''采样聊天区右上方空白处的底色作为背景基准（避开气泡常驻区域）'''
    (H, W) = arr_v.shape[:2]
    chat_start_x = layout['chat_start_x']
    header_h = layout['header_h']
    y1 = min(H - 1, header_h + 8)
    y2 = min(H, header_h + 40)
    x1 = max(0, chat_start_x + int(0.7 * (W - chat_start_x)))
    x2 = min(W, W - 10)
    patch = arr_v[y1:y2, x1:x2]
    if patch.size == 0:
        return None
    return np.median(patch.reshape(-1, 3), axis=0)

def count_green_bubble_metrics(img, layout):
    '''
    QQ 版验收指标：与聊天背景色的差分统计（主题无关，不依赖气泡着色）。
    1. tot_fg: 底部 220px 偏右侧与背景差异像素总数（我方气泡必落右侧轨道）
    2. bot_fg: 最贴近输入框的最后 80px 窄带右侧差异像素数（最新发出气泡必定落入此区域）
    '''
    if not img:
        return 0, 0
    try:
        (W, H) = img.size
        arr_v = np.array(img)
        chat_start_x = layout['chat_start_x']
        input_h = layout['input_h']
        bg = _chat_bg_color(arr_v, layout)
        if bg is None:
            return 0, 0
        def count_region(y1, y2, x1, x2):
            patch = arr_v[max(0, y1):min(H, y2), max(0, x1):min(W, x2)]
            if patch.size == 0:
                return 0
            diff = np.abs(patch.astype(int) - bg.astype(int)).sum(axis=2)
            return int(np.sum(diff > 90))
        y1_tot = max(0, int(H - input_h - 220))
        y2_tot = min(H, int(H - input_h + 10))
        x1_tot = int(chat_start_x + 0.35 * (W - chat_start_x))
        x2_tot = min(W, int(W - 10))
        tot_fg = count_region(y1_tot, y2_tot, x1_tot, x2_tot)
        y1_bot = max(0, int(H - input_h - 80))
        y2_bot = min(H, int(H - input_h))
        x1_bot = int(chat_start_x + 0.35 * (W - chat_start_x))
        x2_bot = min(W, int(W - 20))
        bot_fg = count_region(y1_bot, y2_bot, x1_bot, x2_bot)
        return tot_fg, bot_fg
    except Exception:
        return 0, 0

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
    pre_tot, pre_bot = count_green_bubble_metrics(img_pre, layout)
    post_tot, post_bot = count_green_bubble_metrics(img_post, layout)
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
    return False

def _is_target_title(title, target):
    '''顶栏/会话行是不是发送目标：私聊走白名单严格匹配；群聊走群名匹配（标题常带 (人数) 后缀，
    白名单防火墙会误拒，所以单独判一次）。'''
    if is_name_matched_strict(title, [target])[0]:
        return True
    gname, _at = match_group_target(title, [{'name': target, 'at_me_names': []}])
    return bool(gname)

def send_reply_instant(hwnd, rect, layout, target, final_reply):
    '极速秒回直达引擎（增强版：拟人化分块粘贴 + 幂等防重）。'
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
            if not (chk_title and is_name_matched_strict(chk_title, [target])[0]):
                log(f'🚫 [安全熔断] 纠偏后顶栏仍为【{chk_title or '非目标'}】，点击未生效，放弃本次发送防串发！')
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
    global LAST_LAYOUT_KEY, LAST_HEADER_HASH, LAST_SIDEBAR_HASH, LAST_CHAT_HASH, LAST_FULL_SCAN_TIME, LAST_HEADER_OCR, LAST_SIDEBAR_OCR, LAST_CHAT_OCR, STARTUP_CHAT_TITLE, STARTUP_GUARD_ARMED
    ensure_default_desktop()
    cfg = load_config()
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
            if not matched:
                g_name, _g_at = match_group_target(text_clean, cfg.get('groups') or [])
                if g_name:
                    matched, target = True, g_name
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
    if STARTUP_CHAT_TITLE is None and active_right_title:
        STARTUP_CHAT_TITLE = str(active_right_title).strip()
    current_active_target = None
    current_is_group = False
    current_at_names = []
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
    _g_name, _g_at = match_group_target(active_right_title, cfg.get('groups') or [])
    if _g_name:
        current_active_target = _g_name
        current_is_group = True
        current_at_names = _g_at
    if current_active_target:
        enable_image_vision = bool(cfg.get('enable_image_vision', True))
        enable_voice_to_text = bool(cfg.get('enable_voice_to_text', False))
        fusion_ctx = None
        fusion_cfg = cfg.get('direction_fusion') or {}
        if df_engine is not None and fusion_cfg.get('enabled', True) is not False:
            fusion_ctx = {
                'expected_hash': None,
                'actual_hash': None,
                'target': current_active_target,
                'pending': [],
                'resolved': [],
                'tracker': CONTROL_TRACKER,
            }
        chat_bubbles = parse_chat_bubbles_chromatic(res_chat, img_wechat, layout, ignored_keywords, skip_voice_duration = enable_voice_to_text, fusion_ctx = fusion_ctx)
        sync_deferred_direction(fusion_ctx, cfg)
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
                _nt = normalize_for_match(current_active_target or '')
                _ns = normalize_for_match(STARTUP_CHAT_TITLE or '')
                if STARTUP_GUARD_ARMED and time.time() - ENGINE_START_TS < 60.0:
                    if _nt and _ns and len(_ns) >= 6:
                        if _nt.startswith(_ns) or _ns.startswith(_nt):
                            STARTUP_GUARD_ARMED = False
                            LAST_PROCESSED_SIGNATURE[current_active_target] = current_sig
                            log(f'🛡️ [启动保护] 会话【{current_active_target}】里的历史消息只登记不回复（防止误回旧消息）。')
                            return None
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
                            if fusion_ctx is not None:
                                fusion_ctx['pending'] = []
                                fusion_ctx['resolved'] = []
                            chat_bubbles_lat = parse_chat_bubbles_chromatic(res_lat, img_settled, layout, ignored_keywords, skip_voice_duration = enable_voice_to_text, fusion_ctx = fusion_ctx)
                            sync_deferred_direction(fusion_ctx, cfg)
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
                if current_is_group:
                    if not current_at_names:
                        log(f'⚠️ [群聊跳过] 群【{current_active_target}】未配置 @我 名称，本次不回复。')
                        LAST_PROCESSED_SIGNATURE[current_active_target] = current_sig
                        return None
                    if not is_message_at_me(combined_text, current_at_names):
                        log(f'⏭️ [群聊未@我] 群【{current_active_target}】新消息没 @我，不回复："{str(combined_text)[:40]}"')
                        LAST_PROCESSED_SIGNATURE[current_active_target] = current_sig
                        return None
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
                    success = send_reply_instant(hwnd, rect, layout, current_active_target, final_reply)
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

UIA_STATE = {'prev': {}, 'fail': 0, 'last': 0.0}

def uia_patrol_tick(hwnd, platform):
    '''UIA 会话列表巡检：白名单会话预览/未读变化 → 点击切入，会话内检测接手。
    连续失败自动停用（回退 OCR 红点巡检）。'''
    try:
        import uia_sessions
    except ImportError:
        return None
    cfg = load_config()
    trig = cfg.get('uia_trigger') or {}
    if trig.get('enabled') is False:
        return None
    interval = float(trig.get('interval_seconds', 3.0))
    now = time.time()
    if now - UIA_STATE['last'] < interval:
        return None
    UIA_STATE['last'] = now
    wl = cfg.get('whitelist', [])
    bl = cfg.get('blacklist', [])

    def _wl(c):
        ok, _ = is_name_matched_strict(c, wl)
        if not ok:
            return False
        bad, _ = is_name_matched_strict(c, bl)
        return not bad

    try:
        hits, sessions = uia_sessions.detect_new(platform, hwnd, UIA_STATE['prev'], _wl)
    except Exception:
        UIA_STATE['fail'] += 1
        return None
    if not sessions:
        UIA_STATE['fail'] += 1
        if UIA_STATE['fail'] == 5:
            log('⚠️ [UIA巡检] 连续 5 轮无会话数据（UIA 未激活/不可用），自动停用，回退 OCR 红点巡检')
        return None
    UIA_STATE['fail'] = 0
    for s in hits:
        r = s.get('rect')
        if not r:
            continue
        log(f'🔔 [UIA巡检] 白名单【{s["contact"][:16]!s}】新消息信号: {(s.get("preview") or "")[:24]!s}')
        try:
            rect = wt.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            cx = (r[0] + r[2]) // 2 - rect.left
            cy = (r[1] + r[3]) // 2 - rect.top
            post_click_client_point(hwnd, cx, cy)
            time.sleep(0.4)
        except Exception:
            pass
        return None

def _db_load_state():
    '''读上次处理到哪了（游标 + 已回过的签名），重启不重复回。'''
    global DB_CURSOR, DB_DONE_SIGS
    try:
        with open(DB_STATE_FILE, 'r', encoding='utf-8') as f:
            st = json.load(f)
        cur = st.get('cursor')
        DB_CURSOR = float(cur) if cur else None
        DB_DONE_SIGS = set(tuple(x) for x in (st.get('sigs') or []) if isinstance(x, (list, tuple)))
    except Exception:
        return None

def _db_save_state():
    try:
        tmp = DB_STATE_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'cursor': DB_CURSOR, 'sigs': [list(s) for s in list(DB_DONE_SIGS)[-300:]]}, f, ensure_ascii=False)
        os.replace(tmp, DB_STATE_FILE)
    except Exception:
        return None

def get_db_reader(cfg):
    '''连上本机 QQ 聊天记录库（只读；密钥运行时从 QQ 进程内存取，缓存在 qq_db_key.json）。'''
    global DB_READER
    if DB_READER is not None:
        return DB_READER
    if qq_db_read is None:
        log('⚠️ [数据库读消息] qq_db_read 模块没装上，无法读聊天记录')
        return None
    dbc = cfg.get('db_read') or {}
    db_dir = str(dbc.get('db_dir') or '').strip()
    uin = str(dbc.get('uin') or '').strip()
    if not db_dir or not os.path.isdir(db_dir):
        log(f'''⚠️ [数据库读消息] 没配 db_read.db_dir 或目录不存在：{db_dir or "（空）"}''')
        return None
    if not uin:
        uin = os.path.basename(os.path.dirname(os.path.dirname(db_dir)))
    DB_READER = qq_db_read.QqDbReader(db_dir, uin).open()
    log(f'''🔓 [数据库读消息] 已连上 QQ 聊天记录库（只读），好友 {len(DB_READER.contacts)} 个、群 {len(DB_READER.groups)} 个''')
    return DB_READER

def _db_reset_reader():
    global DB_READER
    try:
        if DB_READER is not None:
            DB_READER.close()
    except Exception:
        pass
    DB_READER = None

def _db_chat_index(reader):
    '''名字 → 会话 key（备注/昵称/QQ号/群名/群号都能命中）。好友近万个，只建一次并缓存。'''
    sig = getattr(reader, '_meta_sig', None)
    cached = getattr(reader, '_name_idx', None)
    if cached is not None and getattr(reader, '_name_idx_sig', None) == sig:
        return cached
    idx = {}
    for uid, c in reader.contacts.items():
        for nm in (c.get('name'), c.get('remark'), c.get('nickname'), str(c.get('qq') or '')):
            nm = str(nm or '').strip()
            if nm and nm not in idx:
                idx[nm] = uid
    for num, g in reader.groups.items():
        for nm in (g.get('remark'), g.get('name'), str(num)):
            nm = str(nm or '').strip()
            if nm and nm not in idx:
                idx[nm] = 'g:' + str(num)
    try:
        reader._name_idx = idx
        reader._name_idx_sig = sig
    except Exception:
        pass
    return idx

def _db_find_key(idx, wanted):
    '''按配置里的名字找会话 key：先精确，再忽略大小写，再允许「库里是全称、配置写的是简称」，
    最后按备注里的手机号/QQ号认人（"汉唐-张三 13800000000" ↔ "HIGHTOP-张三-13800000000"）。'''
    w = str(wanted or '').strip()
    if not w:
        return None
    if w in idx:
        return idx[w]
    wl = w.casefold()
    for nm, key in idx.items():
        if nm.casefold() == wl:
            return key
    for nm, key in idx.items():
        if nm.startswith(w + ' ') or nm.startswith(w + '-') or nm.startswith(w + '\u3000'):
            return key
    nums = re.findall('\\d{7,}', w)
    if nums:
        for nm, key in idx.items():
            if any(d in nm for d in nums):
                return key
    return None

def _db_sender_name(reader, m):
    '''一条记录的发送方名字（群聊要查出是谁说的）。'''
    if m.get('direction') == 'out':
        return '我'
    if m.get('chat_type') == 'group':
        c = reader.contacts.get(m.get('sender_uid') or '') or {}
        return c.get('name') or str(m.get('sender_qq') or m.get('sender') or '群成员')
    return reader.chat_name(m['chat_key'])

def _db_ensure_chat_open(hwnd, target):
    '''把 QQ 窗口切到 target 会话（语音转文字前必须先让语音气泡显示出来）。
    返回 (是否已打开, 画面, 窗口rect, layout)。'''
    img, rect, _scale = grab_wechat_window(hwnd)
    if not img:
        return False, None, None, None
    W, H = img.size
    layout = compute_wechat_layout(W, H, img)
    rois = get_wechat_roi_boxes(layout)
    title = extract_active_chat_title(ocr_crop_roi(img, rois['header'], max_w=1000), layout)
    if title and _is_target_title(title, target):
        return True, img, rect, layout
    try:
        res_sb = ocr_crop_roi(img, rois['sidebar'], max_w=800)
    except Exception:
        res_sb = []
    sidebar_w = layout['sidebar_w']
    chat_start_x = layout['chat_start_x']
    found_y = None
    for b, txt, sc in res_sb:
        try:
            cx = (b[0][0] + b[1][0]) / 2.0
            cy = (b[0][1] + b[2][1]) / 2.0
        except Exception:
            continue
        if not (sidebar_w <= cx <= chat_start_x):
            continue
        if not (layout['header_h'] + 5 <= cy <= H - 20):
            continue
        if _is_target_title(str(txt).strip(), target):
            found_y = cy
            break
    if found_y is None:
        return False, img, rect, layout
    click_x = int(sidebar_w + 0.45 * (chat_start_x - sidebar_w))
    post_click_client_point(hwnd, click_x, int(found_y))
    time.sleep(0.5)
    img2, rect2, _s2 = grab_wechat_window(hwnd)
    if not img2:
        return False, None, None, None
    W2, H2 = img2.size
    layout2 = compute_wechat_layout(W2, H2, img2)
    rois2 = get_wechat_roi_boxes(layout2)
    title2 = extract_active_chat_title(ocr_crop_roi(img2, rois2['header'], max_w=1000), layout2)
    if title2 and _is_target_title(title2, target):
        return True, img2, rect2, layout2
    return False, img2, rect2, layout2

def scan_and_reply_db():
    """读本机 QQ 聊天记录拿所有新消息（全程不抓窗口）；
    白名单好友的未回消息、群里 @我 的未回消息交给 AI 回。
    只有真正要发消息的那一刻才看一眼 QQ 窗口（防发错人）。"""
    global DB_CURSOR, DB_READER_FAILS
    cfg = load_config()
    if not cfg.get('monitoring_enabled', True) or _in_night_rest(cfg.get('night_rest') or {}):
        return
    dbc = cfg.get('db_read') or {}
    whitelist_mode = cfg.get('whitelist_mode', True)
    whitelist = [w for w in (cfg.get('whitelist') or []) if isinstance(w, str)]
    blacklist = [b for b in (cfg.get('blacklist') or []) if isinstance(b, str)]
    groups_cfg = [g for g in (cfg.get('groups') or []) if isinstance(g, dict)]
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
            return
        reader.refresh()
        DB_READER_FAILS = 0
        now = time.time()
        new_msgs = reader.new_messages(DB_CURSOR)
        if new_msgs:
            for m in new_msgs:
                if m['direction'] != 'in':
                    continue
                key = (m['chat_key'], int(m['id']))
                if key in DB_LOGGED:
                    continue
                DB_LOGGED.add(key)
                nm = reader.chat_name(m['chat_key'])
                if any(b in nm for b in blacklist if b.strip()):
                    continue
                log(f'📨 [聊天记录·新消息] 【{nm}】{time.strftime("%H:%M", time.localtime(m["ts"]))} {qq_db_read.readable(m)[:80]}')
            if len(DB_LOGGED) > 1000:
                DB_LOGGED.clear()
            DB_CURSOR = max(DB_CURSOR, max(m['ts'] for m in new_msgs) - 5)
            _db_save_state()
    except Exception as e:
        DB_READER_FAILS += 1
        log(f'⚠️ [数据库读消息异常] {e}（连续 {DB_READER_FAILS} 次）')
        if DB_READER_FAILS >= 2:
            _db_reset_reader()
        return

    idx = _db_chat_index(reader)
    targets = []
    if whitelist_mode:
        for w in whitelist:
            k = _db_find_key(idx, w)
            if k and not str(k).startswith('g:'):
                targets.append((k, reader.chat_name(k), False, []))
            elif not k and w not in DB_UNRESOLVED:
                DB_UNRESOLVED.add(w)
                log(f'⚠️ [白名单没对上] QQ 聊天记录里找不到「{w}」，这个人不会被自动回复（改名了/不在好友里）')
    else:
        seen = set()
        for m in reader.recent_messages(now - max_age):
            k = m['chat_key']
            if k in seen:
                continue
            seen.add(k)
            targets.append((k, reader.chat_name(k), str(k).startswith('g:'), []))
    for g in groups_cfg:
        gname = str(g.get('name') or '').strip()
        at_names = [str(x).strip() for x in (g.get('at_me_names') or []) if str(x).strip()]
        if not gname or not at_names:
            continue
        k = _db_find_key(idx, gname) or _db_find_key(idx, str(g.get('number') or ''))
        if not k:
            continue
        if not str(k).startswith('g:'):
            continue
        targets.append((k, reader.chat_name(k), True, at_names))

    for chat_key, target, is_group, at_names in targets:
        nm = reader.chat_name(chat_key)
        if any(b in nm for b in blacklist if b.strip()):
            continue
        try:
            pending = reader.pending_tail(chat_key, limit=tail_limit)
        except Exception as e:
            log(f'⚠️ [数据库读消息] 读【{nm}】失败：{e}')
            continue
        if not pending:
            continue
        if is_group:
            if not at_names:
                continue
            hit = -1
            for i in range(len(pending) - 1, -1, -1):
                if is_message_at_me(qq_db_read.readable(pending[i]), at_names):
                    hit = i
                    break
            if hit < 0:
                continue
            pending = pending[hit:hit + 8]
        last = pending[-1]
        if now - last['ts'] > max_age:
            continue
        combined = '，'.join(t for t in (qq_db_read.readable(m) for m in pending) if t)
        if not combined:
            continue
        if is_group and not is_message_at_me(combined, at_names):
            continue
        sig = (chat_key, int(last['id']), combined)
        if sig in DB_DONE_SIGS or SEND_FAIL_RETRY.get(sig, 0) >= 2:
            continue
        hwnd, _ver = get_wechat_hwnd()
        if not hwnd:
            log(f'⚠️ [发送前检查] 没找到 QQ 窗口，【{target}】这条先不回')
            return
        img, rect, _scale = grab_wechat_window(hwnd)
        if not img:
            log(f'⚠️ [发送前检查] 抓不到 QQ 画面（窗口被最小化/收进托盘？），【{target}】这条先不回')
            return
        W, H = img.size
        layout = compute_wechat_layout(W, H, img)
        voice_msgs = [m for m in pending if str(m.get('kind')) == '4']
        has_voice = bool(voice_msgs)
        voice_texts = []
        vcfg = cfg.get('voice_to_text') or {}
        if has_voice and vcfg.get('enabled', True):
            slots = [None] * len(voice_msgs)
            off = _qq_offline(vcfg.get('model_dir'), (cfg.get('db_read') or {}).get('uin'))
            if off is not None and vcfg.get('offline_first', True):
                for i, m in enumerate(voice_msgs):
                    try:
                        txt, why = off.transcribe_by_name(m.get('voice_file'))
                    except Exception as e:
                        txt, why = '', '离线识别异常：%s' % e
                    if txt:
                        slots[i] = txt
                        log(f'🎙️ [离线识别] 第 {i + 1}/{len(voice_msgs)} 条语音 → 「{txt}」')
                    else:
                        log(f'🎙️ [离线识别] 第 {i + 1}/{len(voice_msgs)} 条没转出来（{why}），改用「转文字+读屏」')
            need = sum(1 for s in slots if s is None)
            if need and qq_voice is not None:
                try:
                    ok_open, img2, rect2, layout2 = _db_ensure_chat_open(hwnd, target)
                    if ok_open:
                        img, rect, layout = img2, rect2, layout2
                        got = qq_voice.transcribe(
                            sys.modules[__name__], hwnd, img, layout,
                            max_voices=int(cfg_float(vcfg, 'max_voices', 2)),
                            wait_seconds=int(cfg_float(vcfg, 'wait_seconds', 12)),
                            log=log,
                            expect_n=need)
                        it = iter(got)
                        for i in range(len(slots)):
                            if slots[i] is not None:
                                continue
                            slots[i] = next(it, None)
                    else:
                        log(f'⚠️ [语音转文字] 没能先把【{target}】会话打开，语音内容读不到')
                except Exception as e:
                    log(f'⚠️ [语音转文字异常] {e}')
            voice_texts = [s for s in slots if s]
        if has_voice:
            if voice_texts:
                combined = combined + '（对方刚才的语音内容是：「' + '；'.join(voice_texts) + '」，请直接按这个内容正常回复，不要提「转文字」这件事）'
            else:
                combined = combined + '（对方发来一条语音，但没听清内容，请用很自然的口语让对方打字说一下）'
        log(f'\n📩 [聊天记录·待回] 【{target}】{len(pending)} 条: "{combined}"')
        ctx = ''
        try:
            hist = reader.tail(chat_key, limit=ctx_n)
            lines = []
            for m in hist:
                lines.append(f'{time.strftime("%H:%M", time.localtime(m["ts"]))} {_db_sender_name(reader, m)}: {qq_db_read.readable(m)[:120]}')
            if lines:
                ctx = '【本会话最近聊天记录（来自本机数据库，精准无误差）】:\n' + '\n'.join(lines) + '\n以上为真实记录，只回复对方最新未回的内容，绝不重复已答过的。\n'
        except Exception:
            ctx = ''
        ai_reply = generate_ai_reply(target, combined, db_context=ctx)
        if not ai_reply:
            log(f'⚠️ [AI生成跳过] 【{target}】未获得有效回复（桥接超时或未配 AI）')
            DB_DONE_SIGS.add(sig)
            _db_save_state()
            return
        prefix = cfg.get('reply_prefix', '') if cfg.get('include_prefix', False) else ''
        ok = send_reply_instant(hwnd, rect, layout, target, f'{prefix}{ai_reply}')
        if ok:
            DB_DONE_SIGS.add(sig)
            SEND_FAIL_RETRY.pop(sig, None)
            _db_save_state()
        else:
            n = SEND_FAIL_RETRY.get(sig, 0) + 1
            SEND_FAIL_RETRY[sig] = n
            if n >= 2:
                DB_DONE_SIGS.add(sig)
                _db_save_state()
                log(f'🚫 [重试超限] 【{target}】连续 2 次没发出去，放弃这条（等你人工处理）')
            else:
                log(f'⚠️ [发送失败] 【{target}】第 {n} 次没发出去，下一轮再试一次')
        return

def main_loop():
    try:
        with open(PID_FILE, 'w', encoding = 'utf-8') as f:
            f.write(str(os.getpid()))
    except Exception:
        pass
    log('============================================================')
    log('🚀 PC 微信真人拟真 AI 自动回复系统【左右双轨协同感知版】已启动')
    log('   左轨看板: 绿色激活项背景判定 + 宽容度红点巡检')
    log('   右轨微观: 顶栏标题交叉锚定 + 贴底气泡真彩流向分析')
    log('   协同仲裁: 三元协同指纹去重，绝不漏掉任何短消息与标点')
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
                interval = cfg_float(cfg.get('db_read') or { }, 'poll_seconds', 3.0)
            else:
                (hwnd, ver) = get_wechat_hwnd()
                if hwnd:
                    uia_patrol_tick(hwnd, 'qq')
                    scan_and_reply_wechat(hwnd)
                interval = cfg_float(cfg, 'check_interval_seconds', 0.8)
            time.sleep(interval)
        except Exception as e:
            log(f'''⚠️ [主循环未捕获异常] {e}''')
            time.sleep(1.0)

if __name__ == '__main__':
    main_loop()
