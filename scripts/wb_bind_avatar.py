# -*- coding: utf-8 -*-
"""
微信窗口头像指纹绑定工具（多账号并行监控用）。

枚举真实微信主窗口（排除标题为 "Weixin" 的空壳代理窗），用 PrintWindow 抓「窗口自己的画面」
（绝不物理截屏，避免被遮挡时认成别的账号），算头像指纹 exact/dhash，给缺少 bind_avatar_exact
的微信配置分配一个「未被其它配置占用」的窗口，写回配置。

用法：
  python wb_bind_avatar.py                 # 给所有缺指纹的微信配置绑定
  python wb_bind_avatar.py wechat_config.json   # 只绑定指定配置
成功退出码 0；无可用窗口/绑定失败退出码 1（stdout 输出原因）。
"""
import ctypes
import glob
import hashlib
import json
import os
import sys
import time
from ctypes import wintypes

import numpy as np
from PIL import Image

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
try:
    user32.SetProcessDPIAware()
except Exception:
    pass
WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)


def ensure_default_desktop():
    try:
        h = user32.OpenDesktopW("Default", 0, False, 511)
        if h:
            user32.SetThreadDesktop(h)
            user32.CloseDesktop(h)
    except Exception:
        pass


ensure_default_desktop()


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default if default is not None else {}


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def capture_valid(img):
    if img is None:
        return False
    try:
        arr = np.asarray(img)[..., :3]
        if arr.size == 0:
            return False
        h, w = arr.shape[:2]
        step = max(1, min(h, w) // 160)
        small = arr[::step, ::step, :]
        uniq = len(np.unique(small.reshape(-1, 3), axis=0))
        gray = small.astype(np.float32).mean(axis=2)
        return uniq >= 16 and float(gray.std()) >= 6
    except Exception:
        return False


def avatar_hashes(img):
    try:
        crop = img.crop((8, 8, 78, 78))
        exact = hashlib.md5(crop.resize((16, 16)).tobytes()).hexdigest()[:8]
        g = np.asarray(crop.convert("L").resize((9, 8)), dtype=np.float32)
        bits = (g[:, 1:] > g[:, :-1]).flatten()
        v = 0
        for b in bits:
            v = v << 1 | int(bool(b))
        return exact, "%016x" % v
    except Exception:
        return None, None


def hamming(a, b):
    try:
        return bin(int(a, 16) ^ int(b, 16)).count("1")
    except Exception:
        return 64


class _BIH(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD)]


def printwindow(hwnd, retries=3):
    for _ in range(max(1, retries)):
        hwnd_dc = mfc_dc = bmp = None
        try:
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            w, h = rect.right - rect.left, rect.bottom - rect.top
            if w <= 0 or h <= 0:
                return None
            hwnd_dc = user32.GetWindowDC(hwnd)
            mfc_dc = gdi32.CreateCompatibleDC(hwnd_dc)
            bmp = gdi32.CreateCompatibleBitmap(hwnd_dc, w, h)
            gdi32.SelectObject(mfc_dc, bmp)
            ok = user32.PrintWindow(hwnd, mfc_dc, 2) or user32.PrintWindow(hwnd, mfc_dc, 0)
            if ok:
                bmi = _BIH()
                bmi.biSize = ctypes.sizeof(_BIH)
                bmi.biWidth, bmi.biHeight = w, -h
                bmi.biPlanes, bmi.biBitCount, bmi.biCompression = 1, 32, 0
                buf = ctypes.create_string_buffer(w * h * 4)
                gdi32.GetDIBits(mfc_dc, bmp, 0, h, buf, ctypes.byref(bmi), 0)
                img = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")
                if capture_valid(img):
                    return img
        except Exception:
            pass
        finally:
            if bmp:
                gdi32.DeleteObject(bmp)
            if mfc_dc:
                gdi32.DeleteDC(mfc_dc)
            if hwnd_dc:
                user32.ReleaseDC(hwnd, hwnd_dc)
        time.sleep(0.4)
    return None


def enum_wechat_windows():
    out = []

    def cb(hwnd, lp):
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buf, 256)
        c = buf.value
        if "Qt51514QWindowIcon" in c or "WeChatMainWndForPC" in c:
            tb = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, tb, 256)
            t = tb.value
            if t == "Weixin":  # 空壳代理窗
                try:
                    user32.ShowWindow(hwnd, 0)
                except Exception:
                    pass
                return True
            out.append(hwnd)
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return out


def claimed_fingerprints(exclude_id=None):
    """其它微信配置已占用的指纹 (exact 集合, [(dhash, tol)])。"""
    exacts, dhashes = set(), []
    for p in glob.glob(os.path.join(BASE_DIR, "wechat_config*.json")):
        if exclude_id and os.path.basename(p) == exclude_id:
            continue
        c = load_json(p, {})
        ex = c.get("bind_avatar_exact") or c.get("bind_avatar_hash")
        if ex:
            exacts.add(ex)
        dh = c.get("bind_avatar_dhash")
        if dh:
            dhashes.append((dh, int(c.get("bind_avatar_tolerance", 12) or 12)))
    return exacts, dhashes


def bind(cfg_id=None):
    targets = []
    for p in sorted(glob.glob(os.path.join(BASE_DIR, "wechat_config*.json"))):
        b = os.path.basename(p)
        if cfg_id and b != cfg_id:
            continue
        c = load_json(p, {})
        if not c.get("bind_avatar_exact"):
            targets.append((b, p, c))
    if not targets:
        print("没有需要绑定头像指纹的微信配置")
        return 0
    windows = []
    for hwnd in enum_wechat_windows():
        # 微信「关闭到托盘」是 SW_HIDE 隐藏（非最小化），PrintWindow 抓不到画面。
        # 用 SW_SHOWNOACTIVATE 临时显示（不抢焦点/鼠标），抓完恢复原隐藏状态。
        was_visible = bool(user32.IsWindowVisible(hwnd))
        if not was_visible:
            user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
            time.sleep(1.5)  # 等 Qt 重绘，否则 PrintWindow 仍是黑屏
        img = printwindow(hwnd)
        if not was_visible:
            user32.ShowWindow(hwnd, 0)  # SW_HIDE 恢复
        if img is None:
            continue
        ex, dh = avatar_hashes(img)
        if ex:
            windows.append({"hwnd": hwnd, "exact": ex, "dhash": dh})
    if not windows:
        print("未抓到任何有效微信窗口画面（请确认微信已登录并在物理桌面渲染）")
        return 1
    bound = 0
    for b, p, c in targets:
        ex_set, dh_list = claimed_fingerprints(exclude_id=b)
        pick = None
        for w in windows:
            if w["exact"] in ex_set:
                continue
            if any(hamming(w["dhash"], dh) <= tol for dh, tol in dh_list):
                continue
            pick = w
            break
        if pick is None:
            print("[%s] 没有未被占用的微信窗口可绑定（已登录窗口数=%d）" % (b, len(windows)))
            continue
        c["bind_avatar_exact"] = pick["exact"]
        c["bind_avatar_hash"] = pick["exact"]
        c["bind_avatar_dhash"] = pick["dhash"]
        c["bind_avatar_tolerance"] = 12
        c.pop("bind_rect", None)
        save_json(p, c)
        ex_set.add(pick["exact"])
        dh_list.append((pick["dhash"], 12))
        bound += 1
        print("[%s] 已绑定窗口 hwnd=%s exact=%s dhash=%s" % (b, pick["hwnd"], pick["exact"], pick["dhash"]))
    return 0 if bound else 1


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    sys.exit(bind(sys.argv[1] if len(sys.argv) > 1 else None))