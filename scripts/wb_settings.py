# -*- coding: utf-8 -*-
"""
微信/QQ 自动客服 · 设置面板（tkinter，对标 Mirra 原版视觉与结构）

原版拓扑：236px 主侧边栏（运行/联系人/模型/语音模型）+ 左下「用户设置」菜单
（管理账号/外部 Agent/通道设置）+ 抽屉式设置页（settings-group h3 + 白底圆角18卡片 +
settings-row 左标题描述/右控件）。行内即存即写，文本类点保存原子写。
"""
import glob
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog, simpledialog

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(BASE_DIR)
WECHAT_CFG = os.path.join(BASE_DIR, "wechat_config.json")
QQ_CFG = os.path.join(BASE_DIR, "qq_config.json")
WAKE_CFG = os.path.join(BASE_DIR, "wake_config.json")
WL_WORK = os.path.join(BASE_DIR, "whitelist_work_ids.json")
WL_QQ = os.path.join(BASE_DIR, "whitelist_qq.json")
MODELS_ROOT = os.path.join(ROOT_DIR, "models")
DEFAULT_MODEL_DIR = os.path.join(MODELS_ROOT, "sense-voice")
AGENT_DIR = os.path.join(BASE_DIR, "agent")
CONN_FILE = os.path.join(AGENT_DIR, "connection.json")
ACCESS_FILE = os.path.join(BASE_DIR, "agent_access.json")
AUDIT_FILE = os.path.join(AGENT_DIR, "audit.jsonl")
AVATAR_DIR = os.path.join(BASE_DIR, "avatar_cache")
NO_WINDOW = 0x08000000

MODEL_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8.tar.bz2"
)
MODEL_CATALOG = {"sense-voice": MODEL_URL}

NEW_DEFAULTS = {
    "night_rest": {"enabled": False, "start": "23:00", "end": "08:00"},
    "monitoring_enabled": True,
    "blocked_keywords": [],
    "ai_trigger": {"mode": "all", "prefix": "@AI"},
    "voice_store": {"enabled": True},
}

import wb_accounts


def current_components():
    """监控中账号应有的组件（动态，多账号并行）。"""
    try:
        return wb_accounts.expected_components()
    except Exception:
        return [("转发器", "wx_wake_forwarder", None)]

PROTECTED_CFG = {"wechat_config.json", "wechat_config_work.json", "qq_config.json"}

# 联系人类型列取值与排序（2026-12-19 v4：每种类型一个标签；
# 公众号/小程序/服务号默认不获取不显示，wx_resolve_ids.py --with-oa 可恢复）
CONTACT_KINDS = ("好友", "联系人", "群", "机器人", "系统")
CONTACT_KIND_ORDER = {k: i for i, k in enumerate(CONTACT_KINDS)}


# ---------- 通用读写 ----------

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


def ensure_new_fields(cfg):
    for k, v in NEW_DEFAULTS.items():
        if k not in cfg:
            cfg[k] = json.loads(json.dumps(v))
    return cfg


def split_lines(text):
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def avatar_cache_file(acct_id, key):
    """联系人头像本地缓存路径（按账号分目录，文件名=标识 md5）。"""
    d = os.path.join(AVATAR_DIR, str(acct_id))
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, hashlib.md5(str(key).encode("utf-8")).hexdigest() + ".jpg")


def _tcp_ok(host, port, timeout=1.5):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


def running_components():
    import psutil
    found = set()
    try:
        for p in psutil.process_iter(["name", "cmdline"]):
            try:
                n = (p.info.get("name") or "").lower()
                if n not in ("python.exe", "pythonw.exe"):
                    continue
                cmd = " ".join(p.info.get("cmdline") or [])
            except Exception:
                continue
            for label, script, extra in current_components():
                if script in cmd and (extra is None or extra in cmd):
                    found.add(label)
    except Exception:
        pass
    return found


def resolve_cli():
    try:
        import wx_wake_forwarder as F
        return F.find_cli(F.load_cfg())
    except Exception:
        cli = (load_json(WAKE_CFG, {}).get("lark_cli") or "").strip()
        return cli or "lark-cli"


def run_channel_tests(logfn):
    cli = resolve_cli()
    try:
        out = subprocess.run([cli, "--version"], capture_output=True, text=True,
                             timeout=15, creationflags=NO_WINDOW)
        ver = (out.stdout or out.stderr or "").strip().splitlines()[:1]
        logfn("[lark-cli] OK  %s" % (ver[0] if ver else "已安装"))
    except Exception as e:
        logfn("[lark-cli] 失败: %s" % e)

    for a in wb_accounts.monitored():
        port = a["port"]
        ok = _tcp_ok("127.0.0.1", port)
        logfn("[%s 桥接 %s] %s" % (a["label"], port,
                                   "OK 端口连通" if ok else "不通（引擎未起或桥接未监听）"))

    found = running_components()
    for label, _, _ in current_components():
        logfn("[组件] %s：%s" % (label, "运行中" if label in found else "未运行"))


# ---------- 多账号 ----------

def scan_accounts():
    # 统一走 wb_accounts：附带固定/已分配的端口与队列前缀
    return wb_accounts.scan_accounts()


def bridge_defaults(platform, port=None):
    if port is None:
        port = 18912 if platform == "qq" else 18911
    return {"api_key": "workbuddy", "api_base": "http://127.0.0.1:%d/v1" % port,
            "model": "workbuddy", "temperature": 0.7}


# ---------- 语音模型 ----------

def list_models(root):
    out = []
    if not os.path.isdir(root):
        return out
    for name in sorted(os.listdir(root)):
        d = os.path.join(root, name)
        if not os.path.isdir(d):
            continue
        total = 0
        for fn in os.listdir(d):
            fp = os.path.join(d, fn)
            if os.path.isfile(fp):
                total += os.path.getsize(fp)
        ready = os.path.isfile(os.path.join(d, "model.int8.onnx")) and \
            os.path.isfile(os.path.join(d, "tokens.txt"))
        out.append({"name": name, "dir": d, "size": total, "ready": ready})
    return out


def model_ready(model_dir):
    return os.path.isfile(os.path.join(model_dir, "model.int8.onnx"))


# ==================== Mirra 视觉组件 ====================
import tkinter.font as tkfont

PAGE_BG = "#f3f3f2"
CARD_BG = "#ffffff"
BORDER = "#e6e6e4"
BORDER_STRONG = "#d8d8d4"
TXT_MAIN = "#252525"
TXT_SUB = "#626262"
TXT_WEAK = "#969696"
TXT_ROW_SUB = "#757575"
TXT_SECTION = "#202124"
ACCENT = "#10a37f"
ACCENT_BG = "#e7f6f1"
NAV_HOVER = "#e8e8e7"  # rgba(0,0,0,.045) over #f3f3f2
UI_FONT = "Microsoft YaHei UI"

# ---- 语义 token（2026-12-19 对齐 Mirra :root，散落色值统一引用这里）----
DANGER = "#d92d20"          # --danger
DANGER_SOFT = "#fdecec"
DANGER_BORDER = "#fbd8d5"
WARNING = "#a15c00"         # --warning
MUTED_LIGHT = "#a8aaaf"     # --muted-light
TXT_DESC = "#777777"        # settings-section-title 描述行
BTN_PRIMARY = "#252525"
BTN_PRIMARY_HOVER = "#343541"
BTN_SECONDARY = "#f3f3f1"
BTN_SECONDARY_HOVER = "#e8e8e5"
SEG_BG = "#f0f0ee"
SEG_HOVER = "#e7e7e4"
# 圆角梯度（Mirra：输入8/按钮9/分段12/胶囊15/卡片18）
R_INPUT, R_BTN, R_SEG, R_PILL, R_CARD = 8, 9, 12, 15, 18
FOCUS_COLOR = ACCENT        # 焦点环（Mirra :focus 可见指示）
DPI_SCALE = 1.0             # SettingsApp 启动时按真实 DPI 校准


def _font(size, bold=False):
    return (UI_FONT, -max(8, int(round(size * DPI_SCALE))),
            "bold" if bold else "normal")


def round_rect(canvas, x1, y1, x2, y2, r, **kw):
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
           x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
           x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(pts, smooth=True, **kw)


class Card(tk.Frame):
    """settings-list：白底圆角18 边框卡片。"""

    def __init__(self, master, expand=False):
        super().__init__(master, bg=PAGE_BG)
        self._expand = expand
        self.canvas = tk.Canvas(self, bg=PAGE_BG, highlightthickness=0, bd=0, height=60)
        self.canvas.pack(fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=CARD_BG)
        self._win = self.canvas.create_window(6, 6, anchor="nw", window=self.body)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.body.bind("<Configure>", self._on_body)

    def _on_body(self, e):
        if not self._expand:
            self.canvas.configure(height=e.height + 12)
        self._draw()

    def _on_canvas(self, e):
        self.canvas.itemconfigure(self._win, width=max(10, e.width - 12))
        if self._expand:
            self.canvas.itemconfigure(self._win, height=max(10, e.height - 12))
        self._draw()

    def _draw(self):
        w = self.canvas.winfo_width()
        h = self.canvas.winfo_height()
        self.canvas.delete("cardbg")
        round_rect(self.canvas, 0.5, 0.5, w - 0.5, h - 0.5, 18,
                   fill=CARD_BG, outline=BORDER, tags="cardbg")
        self.canvas.tag_lower("cardbg")


class FlatButton(tk.Canvas):
    """扁平按钮：hover/pressed/disabled 三态 + 键盘可达 + 焦点环（2026-12-19 整改）。"""

    KINDS = {
        "primary": (BTN_PRIMARY, "#ffffff", BTN_PRIMARY_HOVER),
        "secondary": (BTN_SECONDARY, TXT_SUB, BTN_SECONDARY_HOVER),
        "danger": (DANGER_SOFT, DANGER, DANGER_BORDER),
    }

    def __init__(self, master, text, command=None, kind="secondary",
                 bg=PAGE_BG, height=34, radius=R_BTN, font_size=13, padx=14):
        base, fg, hover = self.KINDS[kind]
        f = _font(font_size, True)
        w = tkfont.Font(font=f).measure(text) + padx * 2
        super().__init__(master, width=w, height=height, bg=bg,
                         highlightthickness=0, bd=0, cursor="hand2",
                         takefocus=1)
        self._base, self._hover, self._fg = base, hover, fg
        self._dim_fg = MUTED_LIGHT
        self._radius = radius
        self._enabled = True
        self._command = command
        self._rect = round_rect(self, 0.5, 0.5, w - 0.5, height - 0.5, radius,
                                fill=base, outline="")
        self._txt = self.create_text(w / 2, height / 2, text=text, fill=fg,
                                     font=f)
        self.bind("<Enter>", lambda e: self._paint(hover=True))
        self.bind("<Leave>", lambda e: self._paint(hover=False))
        self.bind("<Button-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Return>", lambda e: self._activate())
        self.bind("<space>", lambda e: self._activate())
        self.bind("<FocusIn>", self._focus_ring)
        self.bind("<FocusOut>", lambda e: self.delete("focusring"))

    def _paint(self, hover=False, pressed=False):
        if not self._enabled:
            fill, fg = "#f6f6f4", self._dim_fg
        elif pressed:
            fill, fg = BTN_PRIMARY if self._base == BTN_PRIMARY else BTN_SECONDARY_HOVER, self._fg
        elif hover:
            fill, fg = self._hover, self._fg
        else:
            fill, fg = self._base, self._fg
        self.itemconfigure(self._rect, fill=fill)
        self.itemconfigure(self._txt, fill=fg)

    def _press(self, e):
        if self._enabled:
            self._paint(pressed=True)

    def _release(self, e):
        self._paint(hover=True)
        if self._enabled:
            self._activate()

    def _activate(self):
        if self._enabled and self._command:
            self._command()

    def set_enabled(self, on):
        self._enabled = bool(on)
        self.configure(cursor="hand2" if on else "arrow")
        self._paint()

    def _focus_ring(self, e):
        if not self._enabled:
            return
        self.delete("focusring")
        w, h = self.winfo_width(), self.winfo_height()
        round_rect(self, 2, 2, w - 2, h - 2, self._radius,
                   outline=FOCUS_COLOR, width=2, tags="focusring")
        self.tag_raise("focusring")


def _draw_icon(cv, kind, x, y, color):
    """17px 线性图标（stroke 1.65 近似）。"""
    o = {"fill": color, "width": 1.6}
    if kind == "run":
        cv.create_line(x, y + 9, x + 4, y + 9, x + 6, y + 3, x + 9, y + 14,
                       x + 11, y + 9, x + 17, y + 9, **o)
    elif kind == "contacts":
        cv.create_oval(x + 3, y + 2, x + 10, y + 9, outline=color, width=1.6)
        cv.create_arc(x + 1, y + 9, x + 12, y + 17, start=0, extent=180,
                      outline=color, width=1.6, style="arc")
        cv.create_oval(x + 10, y + 3, x + 15, y + 8, outline=color, width=1.4)
        cv.create_arc(x + 9, y + 9, x + 17, y + 16, start=0, extent=180,
                      outline=color, width=1.4, style="arc")
    elif kind == "model":
        cv.create_polygon(x + 8, y + 1, x + 16, y + 5, x + 8, y + 9, x, y + 5,
                          outline=color, fill="", width=1.6)
        cv.create_line(x, y + 5, x, y + 12, x + 8, y + 16, x + 16, y + 12,
                       x + 16, y + 5, **o)
        cv.create_line(x + 8, y + 9, x + 8, y + 16, **o)
    elif kind == "voice":
        round_rect(cv, x + 5, y + 1, x + 11, y + 10, 3, outline=color, fill="", width=1.6)
        cv.create_arc(x + 2, y + 6, x + 14, y + 14, start=180, extent=180,
                      outline=color, width=1.6, style="arc")
        cv.create_line(x + 8, y + 14, x + 8, y + 16, **o)


class NavItem(tk.Canvas):
    def __init__(self, master, text, command, icon=None, width=220):
        super().__init__(master, width=width, height=30, bg=PAGE_BG,
                         highlightthickness=0, bd=0, cursor="hand2",
                         takefocus=1)
        self._active = False
        self._command = command
        self._radius = 8
        self._rect = round_rect(self, 0, 0, width, 30, self._radius,
                                fill=PAGE_BG, outline="")
        tx = 12
        if icon:
            _draw_icon(self, icon, 10, 7, "#4a4a4a")
            tx = 34
        self._icon = icon
        self._txt = self.create_text(tx, 15, anchor="w", text=text,
                                     fill="#4a4a4a", font=_font(14))
        self.bind("<Enter>", lambda e: self._paint(hover=True))
        self.bind("<Leave>", lambda e: self._paint(hover=False))
        self.bind("<Button-1>", lambda e: self._command())
        self.bind("<Return>", lambda e: self._command())
        self.bind("<space>", lambda e: self._command())
        self.bind("<FocusIn>", self._focus_ring)
        self.bind("<FocusOut>", lambda e: self.delete("focusring"))

    def set_active(self, on):
        self._active = on
        self._paint(hover=False)

    def _paint(self, hover=False):
        bg = NAV_HOVER if (self._active or hover) else PAGE_BG
        self.itemconfigure(self._rect, fill=bg)
        self.itemconfigure(self._txt, fill="#242424" if self._active else "#4a4a4a")

    def _focus_ring(self, e):
        self.delete("focusring")
        round_rect(self, 1.5, 1.5, self.winfo_width() - 1.5, 28.5,
                   self._radius, outline=FOCUS_COLOR, width=2, tags="focusring")
        self.tag_raise("focusring")


class Segmented(tk.Canvas):
    def __init__(self, master, options, variable, command=None, bg=PAGE_BG, height=30):
        self.var = variable
        self.command = command
        f = _font(13)
        fo = tkfont.Font(font=f)
        widths = [max(76, fo.measure(t) + 28) for t, _ in options]
        total = sum(widths) + 6 + 2 * (len(options) - 1)
        super().__init__(master, width=total, height=height + 6, bg=bg,
                         highlightthickness=0, bd=0, cursor="hand2",
                         takefocus=1)
        round_rect(self, 0, 0, total, height + 6, R_SEG, fill=SEG_BG, outline="")
        self._segs = []
        x = 3
        for (label, value), w in zip(options, widths):
            r = round_rect(self, x, 3, x + w, 3 + height, R_BTN, fill=SEG_BG, outline="")
            t = self.create_text(x + w / 2, 3 + height / 2, text=label,
                                 fill="#4b4b4b", font=f)
            self._segs.append((value, r, t, x, x + w))
            x += w + 2
        self._total = total
        self._height = height + 6
        self.bind("<Button-1>", self._click)
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda e: self._redraw())
        self.bind("<Left>", lambda e: self._cycle(-1))
        self.bind("<Right>", lambda e: self._cycle(1))
        self.bind("<Return>", lambda e: self._fire())
        self.bind("<space>", lambda e: self._fire())
        self.bind("<FocusIn>", self._focus_ring)
        self.bind("<FocusOut>", lambda e: self.delete("focusring"))
        variable.trace_add("write", lambda *a: self._redraw())
        self._redraw()

    def _seg_at(self, x):
        for s in self._segs:
            if s[3] <= x < s[4]:
                return s
        return None

    def _click(self, e):
        s = self._seg_at(e.x)
        if s:
            self.var.set(s[0])
            if self.command:
                self.command()

    def _cycle(self, step):
        vals = [s[0] for s in self._segs]
        try:
            i = vals.index(self.var.get())
        except ValueError:
            i = 0
        self.var.set(vals[(i + step) % len(vals)])
        self._fire()

    def _fire(self):
        if self.command:
            self.command()

    def _motion(self, e):
        s = self._seg_at(e.x)
        self._redraw(hover=s[0] if s else None)

    def _redraw(self, hover=None):
        cur = self.var.get()
        for value, r, t, _x1, _x2 in self._segs:
            if value == cur:
                self.itemconfigure(r, fill=TXT_SECTION)
                self.itemconfigure(t, fill="#ffffff")
            elif value == hover:
                self.itemconfigure(r, fill=SEG_HOVER)
                self.itemconfigure(t, fill="#4b4b4b")
            else:
                self.itemconfigure(r, fill=SEG_BG)
                self.itemconfigure(t, fill="#4b4b4b")

    def _focus_ring(self, e):
        self.delete("focusring")
        round_rect(self, 1.5, 1.5, self._total - 1.5, self._height - 1.5,
                   R_SEG, outline=FOCUS_COLOR, width=2, tags="focusring")
        self.tag_raise("focusring")


class ToggleSwitch(tk.Canvas):
    """开关：滑块 120ms 平滑滑动 + 键盘可达 + 焦点环（2026-12-19 整改）。"""

    W, H = 40, 24

    def __init__(self, master, variable, command=None, bg=CARD_BG):
        super().__init__(master, width=self.W, height=self.H, bg=bg,
                         highlightthickness=0, bd=0, cursor="hand2",
                         takefocus=1)
        self.var = variable
        self.command = command
        self._anim = None
        self._track = round_rect(self, 0, 0, self.W, self.H, 12,
                                 fill="#e6e6e3", outline="")
        self._knob_shadow = self.create_oval(0, 0, 0, 0, fill="#c9c9c6", outline="")
        self._knob = self.create_oval(0, 0, 0, 0, fill="#ffffff", outline="")
        self._x = 28.0 if bool(variable.get()) else 12.0
        self._place_knob(self._x)
        self._paint_track(bool(variable.get()))
        self.bind("<Button-1>", self._toggle)
        self.bind("<Return>", lambda e: self._toggle(None))
        self.bind("<space>", lambda e: self._toggle(None))
        self.bind("<FocusIn>", self._focus_ring)
        self.bind("<FocusOut>", lambda e: self.delete("focusring"))
        variable.trace_add("write", lambda *a: self._sync())

    def _place_knob(self, cx):
        self.coords(self._knob_shadow, cx - 9, 4, cx + 9, 22)
        self.coords(self._knob, cx - 9, 3, cx + 9, 21)

    def _paint_track(self, on):
        self.itemconfigure(self._track,
                           fill=TXT_SECTION if on else "#e6e6e3")

    def _toggle(self, e):
        self.var.set(not self.var.get())
        if self.command:
            self.command()

    def _sync(self):
        on = bool(self.var.get())
        target = 28.0 if on else 12.0
        self._paint_track(on)
        if abs(target - self._x) < 0.5:
            self._x = target
            self._place_knob(self._x)
            return
        if self._anim is not None:
            try:
                self.after_cancel(self._anim)
            except Exception:
                pass
        start, steps, i = self._x, 6, 0

        def step():
            nonlocal i
            i += 1
            t = min(1.0, i / steps)
            ease = 1 - (1 - t) * (1 - t)  # ease-out，对齐 Mirra 120-160ms 节奏
            self._x = start + (target - start) * ease
            self._place_knob(self._x)
            if i < steps:
                self._anim = self.after(20, step)
            else:
                self._x = target
                self._place_knob(self._x)
                self._anim = None
        self._anim = self.after(20, step)

    def _focus_ring(self, e):
        self.delete("focusring")
        round_rect(self, 1.5, 1.5, self.W - 1.5, self.H - 1.5, 12,
                   outline=FOCUS_COLOR, width=2, tags="focusring")
        self.tag_raise("focusring")


class Badge(tk.Canvas):
    KINDS = {
        "ok": (ACCENT_BG, "#0f7a5c"),
        "off": (SEG_BG, TXT_ROW_SUB),
        "warn": ("#fdf3e7", WARNING),
        "danger": (DANGER_SOFT, DANGER),
    }

    def __init__(self, master, text, kind="off", bg=CARD_BG):
        base, fg = self.KINDS[kind]
        f = _font(12)
        w = tkfont.Font(font=f).measure(text) + 20
        super().__init__(master, width=w, height=22, bg=bg,
                         highlightthickness=0, bd=0)
        self._rect = round_rect(self, 0.5, 0.5, w - 0.5, 21.5, 11, fill=base, outline="")
        self._txt = self.create_text(w / 2, 11, text=text, fill=fg, font=f)

    def set(self, text, kind):
        base, fg = self.KINDS[kind]
        f = _font(12)
        w = tkfont.Font(font=f).measure(text) + 20
        self.configure(width=w)
        self.itemconfigure(self._rect, fill=base)
        self.coords(self._rect, *round_rect_coords(0.5, 0.5, w - 0.5, 21.5, 11))
        self.itemconfigure(self._txt, fill=fg, text=text)
        self.coords(self._txt, w / 2, 11)


def round_rect_coords(x1, y1, x2, y2, r):
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    return [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
            x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
            x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]


class SavePill(tk.Frame):
    """保存状态胶囊 4 态（对齐 Mirra settings-save-status）：
    idle 灰 / saving 琥珀 / saved 绿 / error 红。"""

    DOT = {"idle": "#b6b6b6", "saving": "#c99a2e", "saved": "#17a65a",
           "error": "#d94b4b"}
    TEXT = {"idle": "修改后自动保存", "saving": "保存中…",
            "saved": "已自动保存", "error": "保存失败"}

    def __init__(self, master):
        super().__init__(master, bg=PAGE_BG)
        self.canvas = tk.Canvas(self, bg=PAGE_BG, width=150, height=30,
                                highlightthickness=0, bd=0)
        self.canvas.pack()
        self.label = tk.Label(self.canvas, text=self.TEXT["idle"], font=_font(12),
                              fg=TXT_DESC, bg=CARD_BG)
        self._win = self.canvas.create_window(26, 15, anchor="w", window=self.label)
        self._state = "idle"
        self.label.bind("<Configure>", self._resize)
        self._resize()

    def _resize(self, e=None):
        w = self.label.winfo_reqwidth() + 40
        self.canvas.configure(width=w)
        self.canvas.delete("pillbg")
        round_rect(self.canvas, 0.5, 0.5, w - 0.5, 29.5, R_PILL,
                   fill=CARD_BG, outline=BORDER, tags="pillbg")
        self.canvas.create_oval(12, 11.5, 19, 18.5,
                                fill=self.DOT[self._state],
                                outline="", tags="pillbg")
        self.canvas.tag_lower("pillbg")

    def set_state(self, state, text=None):
        self._state = state if state in self.DOT else "idle"
        self.label.config(text=text or self.TEXT[self._state],
                          fg=DANGER if self._state == "error" else TXT_DESC)
        self._resize()

    def set_saved(self, on):
        self.set_state("saved" if on else "idle")


def make_entry(master, width=None):
    e = tk.Entry(master, relief="flat", bg=CARD_BG, fg=TXT_MAIN, font=_font(13),
                 highlightthickness=1, highlightbackground=BORDER,
                 highlightcolor=FOCUS_COLOR, insertbackground=TXT_MAIN,
                 disabledbackground="#fafaf9")
    if width:
        e.configure(width=width)
    return e


def make_text(master, height=8, mono=False, bg="#fafaf9", wrap="word", state="disabled"):
    return tk.Text(master, height=height, wrap=wrap, bg=bg, fg=TXT_MAIN,
                   relief="flat", highlightthickness=0, bd=0,
                   font=("Consolas", -13) if mono else _font(13),
                   insertbackground=TXT_MAIN, selectbackground=ACCENT_BG,
                   selectforeground=TXT_MAIN, padx=10, pady=8,
                   spacing1=2, spacing3=2, state=state)


def make_listbox(master, height=10):
    return tk.Listbox(master, height=height, bg=CARD_BG, fg=TXT_MAIN,
                      relief="flat", highlightthickness=0, bd=0,
                      font=_font(13), activestyle="none",
                      selectbackground=ACCENT_BG, selectforeground=TXT_MAIN,
                      exportselection=False)


def group_title(parent, text, first=False):
    tk.Label(parent, text=text, font=_font(15, True), fg=TXT_SECTION,
             bg=PAGE_BG).pack(anchor="w", pady=(0 if first else 14, 6))


def add_section(body, title, desc=None):
    f = tk.Frame(body, bg=CARD_BG)
    f.pack(fill="x", padx=16, pady=(18, 12))
    tk.Label(f, text=title, font=_font(14, True), fg=TXT_SECTION,
             bg=CARD_BG).pack(anchor="w")
    if desc:
        tk.Label(f, text=desc, font=_font(12), fg=TXT_DESC,
                 bg=CARD_BG).pack(anchor="w", pady=(3, 0))
    tk.Frame(body, height=1, bg=BORDER).pack(fill="x")


def add_row(body, title, subtitle=None, first=False):
    if not first:
        tk.Frame(body, height=1, bg=BORDER).pack(fill="x")
    row = tk.Frame(body, bg=CARD_BG)
    row.pack(fill="x")
    row.columnconfigure(0, weight=1)
    row.rowconfigure(0, minsize=62)
    left = tk.Frame(row, bg=CARD_BG)
    left.grid(row=0, column=0, sticky="w", padx=(16, 8), pady=10)
    tk.Label(left, text=title, font=_font(13, True), fg=TXT_MAIN,
             bg=CARD_BG, anchor="w").pack(anchor="w")
    sub = None
    if subtitle:
        sub = tk.Label(left, text=subtitle, font=_font(12), fg=TXT_ROW_SUB,
                       bg=CARD_BG, anchor="w", justify="left",
                       wraplength=380)
        sub.pack(anchor="w", pady=(3, 0))
    right = tk.Frame(row, bg=CARD_BG)
    right.grid(row=0, column=1, sticky="e", padx=(8, 16), pady=10)
    right._subtitle = sub
    return right


# ==================== 主窗口 ====================

PAGE_META = {
    "run": ("运行", "查看组件状态、诊断消息通道。"),
    "contacts": ("联系人", "查看微信/QQ 全量联系人，右键维护白名单。"),
    "models": ("模型", "选择本地桥接或配置自己的模型服务。"),
    "voice": ("语音模型", "模型放入 models 目录自动加载，可下载/删除/切换。"),
    "channel": ("通道设置", "配置消息通道、轮询间隔和后续通道参数。"),
    "accounts": ("通道账号", "激活/取消监控，可同时监控多个账号消息。"),
    "agent": ("外部 Agent", "让 Codex、WorkBuddy 等外部 Agent 通过 Skill 安全控制。"),
}


class SettingsApp(tk.Tk):
    def __init__(self):
        super().__init__()
        global UI_FONT, DPI_SCALE
        if "MiSans" in tkfont.families(self):
            UI_FONT = "MiSans"
        # DPI 校准（2026-12-19 整改）：按真实 DPI 缩放字号/窗口，高分屏不偏小
        try:
            dpi = self.winfo_fpixels("1i")
            DPI_SCALE = max(1.0, min(2.5, dpi / 96.0))
        except Exception:
            DPI_SCALE = 1.0
        self.title("微信/QQ 自动客服")
        self.geometry("%dx%d" % (int(1080 * DPI_SCALE), int(720 * DPI_SCALE)))
        self.minsize(int(960 * DPI_SCALE), int(640 * DPI_SCALE))
        self.configure(bg=PAGE_BG)

        self.accounts = scan_accounts()
        self.cur_acct = next((a for a in self.accounts if a["id"] == "wechat_config_work.json"),
                             self.accounts[0] if self.accounts else None)
        self._cfg_cache = {}
        self._contact_rows = []
        self._avatar_imgs = {}
        self._avatar_busy = False
        self._flash_job = None
        self._setup_style()

        # ---- 主侧边栏 236px ----
        side = tk.Frame(self, bg=PAGE_BG, width=int(236 * DPI_SCALE))
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        brand = tk.Frame(side, bg=PAGE_BG, height=48)
        brand.pack(fill="x", padx=16, pady=(10, 8))
        brand.pack_propagate(False)
        tk.Label(brand, text="自动客服", font=_font(19, True), fg=TXT_MAIN,
                 bg=PAGE_BG).pack(anchor="w")

        nav = tk.Frame(side, bg=PAGE_BG)
        nav.pack(fill="x", padx=8)
        self._nav_items = {}
        for key, icon in (("run", "run"), ("contacts", "contacts"),
                          ("models", "model"), ("voice", "voice")):
            item = NavItem(nav, PAGE_META[key][0], icon=icon,
                           command=lambda k=key: self._show_page(k))
            item.pack(fill="x", pady=1)
            self._nav_items[key] = item

        # 左下「用户设置」菜单
        user = tk.Frame(side, bg=PAGE_BG)
        user.pack(side="bottom", fill="x", padx=8, pady=10)
        self._user_btn = tk.Canvas(user, width=220, height=44, bg=PAGE_BG,
                                   highlightthickness=0, bd=0, cursor="hand2")
        self._user_btn.pack(fill="x")
        self._user_btn.create_oval(8, 8, 36, 36, fill="#eef6ff", outline="#dce7f7")
        self._user_btn.create_text(22, 22, text="用", fill="#526b92", font=_font(13, True))
        self._user_btn.create_text(44, 16, anchor="w", text="用户设置",
                                   fill=TXT_MAIN, font=_font(13, True))
        self._user_btn.create_text(44, 31, anchor="w", text="本地版 · 微信 / QQ",
                                   fill=TXT_WEAK, font=_font(11))
        self._user_menu = tk.Menu(self, tearoff=0, bg=CARD_BG, fg=TXT_MAIN,
                                  activebackground=NAV_HOVER, activeforeground=TXT_MAIN,
                                  font=_font(13), relief="flat", bd=1)
        self._user_menu.add_command(label="管理账号", command=lambda: self._show_page("accounts"))
        self._user_menu.add_command(label="外部 Agent", command=lambda: self._show_page("agent"))
        self._user_menu.add_command(label="通道设置", command=lambda: self._show_page("channel"))
        self._user_menu.add_separator()
        self._user_menu.add_command(label="打开日志目录",
                                    command=lambda: os.startfile(BASE_DIR))
        self._user_btn.bind("<Button-1>", lambda e: self._user_menu.post(
            self._user_btn.winfo_rootx(), self._user_btn.winfo_rooty() - 120))

        # ---- 右侧内容 ----
        right = tk.Frame(self, bg=PAGE_BG)
        right.pack(side="left", fill="both", expand=True)
        header = tk.Frame(right, bg=PAGE_BG)
        header.pack(fill="x", padx=28, pady=(20, 4))
        hcopy = tk.Frame(header, bg=PAGE_BG)
        hcopy.pack(side="left")
        self._page_title = tk.Label(hcopy, text="", font=_font(17, True),
                                    fg=TXT_MAIN, bg=PAGE_BG)
        self._page_title.pack(anchor="w")
        self._page_desc = tk.Label(hcopy, text="", font=_font(12),
                                   fg=TXT_ROW_SUB, bg=PAGE_BG)
        self._page_desc.pack(anchor="w", pady=(3, 0))
        self._pill = SavePill(header)
        self._pill.pack(side="right")
        self.save_hint = self._pill.label

        sb = ttk.Scrollbar(right, orient="vertical", style="Mirra.Vertical.TScrollbar")
        sb.pack(side="right", fill="y", pady=(4, 16))
        self._content = tk.Canvas(right, bg=PAGE_BG, highlightthickness=0, bd=0,
                                  yscrollcommand=sb.set)
        self._content.pack(side="left", fill="both", expand=True,
                           padx=(28, 8), pady=(4, 16))
        sb.configure(command=self._content.yview)
        self._inner = tk.Frame(self._content, bg=PAGE_BG)
        self._inner_win = self._content.create_window(0, 0, anchor="nw", window=self._inner)
        self._content.bind("<Configure>", self._sync_inner)
        self._inner.bind("<Configure>", self._sync_inner)
        self.bind_all("<MouseWheel>", self._on_wheel)
        for _i, _k in enumerate(("run", "contacts", "models", "voice",
                                 "channel", "accounts", "agent"), start=1):
            self.bind_all("<Control-Key-%d>" % _i,
                          lambda e, k=_k: self._show_page(k))

        self._pages = {}
        self._build_run_tab()
        self._build_contacts_tab()
        self._build_models_tab()
        self._build_voice_tab()
        self._build_channel_tab()
        self._build_accounts_tab()
        self._build_agent_tab()
        self._show_page("run")

        self.reload_all()
        self.after(1000, self._tick_status)
        self.after(4000, self._tick_voice)

    def _setup_style(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("Mirra.Treeview", background=CARD_BG, fieldbackground=CARD_BG,
                        foreground=TXT_MAIN, rowheight=34, borderwidth=0, font=_font(13))
        style.configure("Mirra.Treeview.Heading", background=CARD_BG, foreground=TXT_SUB,
                        font=_font(12, True), relief="flat", borderwidth=0, padding=(8, 6))
        style.map("Mirra.Treeview", background=[("selected", ACCENT_BG)],
                  foreground=[("selected", TXT_MAIN)])
        style.map("Mirra.Treeview.Heading", background=[("active", CARD_BG)])
        style.layout("Mirra.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        style.configure("Mirra.TCombobox", fieldbackground=CARD_BG, background=CARD_BG,
                        foreground=TXT_MAIN, arrowcolor=TXT_SUB, bordercolor=BORDER,
                        lightcolor=BORDER, darkcolor=BORDER, borderwidth=1,
                        relief="flat", padding=5, font=_font(13))
        style.map("Mirra.TCombobox",
                  fieldbackground=[("readonly", CARD_BG)],
                  foreground=[("readonly", TXT_MAIN)],
                  selectbackground=[("readonly", CARD_BG)],
                  selectforeground=[("readonly", TXT_MAIN)],
                  bordercolor=[("focus", FOCUS_COLOR)])
        style.configure("Mirra.Vertical.TScrollbar", troughcolor=PAGE_BG,
                        background=BORDER_STRONG, bordercolor=PAGE_BG,
                        lightcolor=BORDER_STRONG, darkcolor=BORDER_STRONG,
                        arrowcolor=TXT_WEAK, relief="flat", arrowsize=12, borderwidth=0)
        style.map("Mirra.Vertical.TScrollbar", background=[("active", "#c4c4c0")])
        # 去掉上下箭头：Mirra 是无箭头细条（2026-12-19 整改）
        style.layout("Mirra.Vertical.TScrollbar",
                     [("Vertical.Scrollbar.trough",
                       {"children": [("Vertical.Scrollbar.thumb",
                                      {"expand": "1", "sticky": "nswe"})],
                        "sticky": "ns"})])
        self.option_add("*TCombobox*Listbox.background", CARD_BG)
        self.option_add("*TCombobox*Listbox.foreground", TXT_MAIN)
        self.option_add("*TCombobox*Listbox.selectBackground", ACCENT_BG)
        self.option_add("*TCombobox*Listbox.selectForeground", TXT_MAIN)
        self.option_add("*TCombobox*Listbox.font", _font(13))
        self.option_add("*TCombobox*Listbox.relief", "flat")
        self.option_add("*TCombobox*Listbox.borderWidth", 0)
        self.option_add("*Menu.font", _font(13))

    # ---- 页面切换 / 滚动 ----
    def _new_page(self, key):
        f = tk.Frame(self._inner, bg=PAGE_BG)
        self._pages[key] = f
        return f

    def _show_page(self, key):
        for k, f in self._pages.items():
            f.pack_forget()
        for k, item in self._nav_items.items():
            item.set_active(k == key)
        self._pages[key].pack(fill="both", expand=True)
        self._page_title.config(text=PAGE_META[key][0])
        self._page_desc.config(text=PAGE_META[key][1])
        self._cur_page = key
        if key == "accounts":
            self._accounts_refresh()
        if key == "agent":
            self._agent_refresh()
        if key == "contacts":
            self._contacts_render()
        if key == "voice":
            self._voice_refresh()
        self.update_idletasks()
        self._sync_inner()
        self._content.yview_moveto(0)

    def _sync_inner(self, e=None):
        cw = self._content.winfo_width()
        ch = self._content.winfo_height()
        rh = self._inner.winfo_reqheight()
        self._content.itemconfigure(self._inner_win, width=cw, height=max(ch, rh))
        self._content.configure(scrollregion=self._content.bbox("all"))

    def _on_wheel(self, e):
        self._content.yview_scroll(int(-1 * (e.delta / 120)), "units")

    # ---- 当前账号配置 ----
    def cfg_path(self):
        return self.cur_acct["path"] if self.cur_acct else WECHAT_CFG

    def cfg(self):
        p = self.cfg_path()
        if p not in self._cfg_cache:
            self._cfg_cache[p] = ensure_new_fields(load_json(p, {}))
        return self._cfg_cache[p]

    def save_cfg(self):
        self._pill.set_state("saving")
        try:
            self.update_idletasks()
            save_json(self.cfg_path(), self.cfg())
        except Exception as e:
            self._flash("保存失败：%s" % str(e)[:80], state="error", keep=5000)
            return False
        self._flash("已自动保存")
        return True

    def _flash(self, msg, state="saved", keep=2500):
        self._pill.set_state(state, msg)
        if self._flash_job:
            try:
                self.after_cancel(self._flash_job)
            except Exception:
                pass
        self._flash_job = self.after(keep, lambda: self._pill.set_state("idle"))

    # ---- 统一风格弹窗（2026-12-19 整改：替换系统 messagebox）----
    def _dialog(self, title, msg, kind="info", ask=False, danger=False):
        top = tk.Toplevel(self)
        top.title(title)
        top.configure(bg=PAGE_BG)
        top.transient(self)
        top.resizable(False, False)
        result = {"ok": False}
        pad = int(20 * DPI_SCALE)
        tk.Label(top, text=title, font=_font(15, True),
                 fg=DANGER if (danger or kind in ("error", "warn")) else TXT_MAIN,
                 bg=PAGE_BG).pack(anchor="w", padx=pad, pady=(pad, 6))
        tk.Label(top, text=msg, font=_font(13), fg=TXT_SUB, bg=PAGE_BG,
                 justify="left", wraplength=int(380 * DPI_SCALE)).pack(
            anchor="w", padx=pad)
        btns = tk.Frame(top, bg=PAGE_BG)
        btns.pack(fill="x", padx=pad, pady=(16, pad))

        def yes():
            result["ok"] = True
            top.destroy()

        if ask:
            FlatButton(btns, "取消", top.destroy, bg=PAGE_BG).pack(
                side="right", padx=(8, 0))
            FlatButton(btns, "确认", yes,
                       kind="danger" if danger else "primary",
                       bg=PAGE_BG).pack(side="right")
        else:
            FlatButton(btns, "知道了", top.destroy, kind="primary",
                       bg=PAGE_BG).pack(side="right")
        top.grab_set()
        top.bind("<Escape>", lambda e: top.destroy())
        top.bind("<Return>", lambda e: yes() if ask else top.destroy())
        self.wait_window(top)
        return result["ok"]

    def _alert(self, title, msg, kind="info"):
        self._dialog(title, msg, kind=kind)

    def _ask(self, title, msg, danger=False):
        return self._dialog(title, msg, ask=True, danger=danger)

    def _switch_account(self, acct_id):
        a = next((x for x in self.accounts if x["id"] == acct_id), None)
        if a:
            self.cur_acct = a
            self.reload_all()

    # =================== 运行 ===================
    def _build_run_tab(self):
        f = self._new_page("run")
        btns = tk.Frame(f, bg=PAGE_BG)
        btns.pack(fill="x", pady=(0, 4))
        FlatButton(btns, "通道设置", lambda: self._show_page("channel"),
                   kind="primary").pack(side="left")
        FlatButton(btns, "诊断消息通道", self._on_test).pack(side="left", padx=8)

        group_title(f, "组件运行状态", first=True)
        card = Card(f)
        card.pack(fill="x")
        self._run_comp_body = card.body
        self._run_badges = {}
        self._run_comp_labels = []

        group_title(f, "通道测试结果")
        card3 = Card(f)
        card3.pack(fill="x")
        self.test_txt = make_text(card3.body, height=10, mono=True)
        self.test_txt.pack(fill="x", padx=10, pady=10)

    def _append(self, widget, text):
        widget.config(state="normal")
        widget.insert("end", text + "\n")
        widget.see("end")
        widget.config(state="disabled")

    def _set_text(self, widget, text):
        widget.config(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", text)
        widget.config(state="disabled")

    def _on_test(self):
        self._set_text(self.test_txt, "")
        def work():
            self.after(0, lambda: self._append(self.test_txt, "开始测试…"))
            run_channel_tests(lambda s: self.after(0, lambda: self._append(self.test_txt, s)))
            self.after(0, lambda: self._append(self.test_txt, "\n测试完成。"))
        threading.Thread(target=work, daemon=True).start()

    def _refresh_status(self):
        comps = current_components()
        labels = [c[0] for c in comps]
        if labels != self._run_comp_labels:
            self._run_comp_labels = labels
            for w in self._run_comp_body.winfo_children():
                w.destroy()
            self._run_badges = {}
            for i, (label, _s, _e) in enumerate(comps):
                right = add_row(self._run_comp_body, label, None, first=(i == 0))
                b = Badge(right, "读取中", "off")
                b.pack(side="right")
                self._run_badges[label] = b
        found = running_components()
        for label, b in self._run_badges.items():
            b.set("运行中" if label in found else "未运行", "ok" if label in found else "off")

    def _tick_status(self):
        self._refresh_status()
        self.after(5000, self._tick_status)

    # =================== 联系人 ===================
    def _build_contacts_tab(self):
        f = self._new_page("contacts")
        bar = tk.Frame(f, bg=PAGE_BG)
        bar.pack(fill="x", pady=(0, 10))
        self.var_contact_acct = tk.StringVar(value=self.cur_acct["id"] if self.cur_acct else "")
        self._contact_tabs = Segmented(bar, [(a["label"], a["id"]) for a in self.accounts],
                                       self.var_contact_acct,
                                       command=lambda: self._switch_account(self.var_contact_acct.get()),
                                       bg=PAGE_BG)
        self._contact_tabs.pack(side="left")
        self.ent_search = make_entry(bar, width=18)
        self.ent_search.pack(side="right", ipady=6)
        self.ent_search.bind("<KeyRelease>", lambda e: self._contacts_render())
        tk.Label(bar, text="搜索联系人", font=_font(12), fg=TXT_WEAK,
                 bg=PAGE_BG).pack(side="right", padx=(0, 6))
        FlatButton(bar, "刷新通讯录", self._contacts_pull, bg=PAGE_BG).pack(side="right", padx=8)

        # 每种类型一个标签（2026-12-19 v3）：好友/联系人/群/机器人/公众号/小程序/服务号/系统
        bar2 = tk.Frame(f, bg=PAGE_BG)
        bar2.pack(fill="x", pady=(0, 8))
        self.var_contact_kind = tk.StringVar(value="好友")
        Segmented(bar2, [(k, k) for k in CONTACT_KINDS], self.var_contact_kind,
                  command=lambda: self._contacts_render(), bg=PAGE_BG).pack(side="left")

        card = Card(f, expand=True)
        card.pack(fill="both", expand=True)
        # 列表区 + 独立垂直滑块（2026-12-19：列表自身滚，滚轮不再被外层画布吞掉）
        list_wrap = tk.Frame(card.body, bg=CARD_BG)
        list_wrap.pack(fill="both", expand=True, padx=10, pady=10)
        self.lst_contacts = ttk.Treeview(
            list_wrap, columns=("name", "feishu", "id", "kind", "wl"),
            show=("tree", "headings"), height=18, style="Mirra.Treeview")
        # 树列当头像列（2026-12-19）：只有 #0 树列能放行内图片
        self.lst_contacts.column("#0", width=44, minwidth=44, stretch=False, anchor="center")
        self.lst_contacts.heading("name", text="联系人名称", anchor="w")
        self.lst_contacts.heading("feishu", text="飞书联系人", anchor="w")
        self.lst_contacts.heading("id", text="标识(wxid/QQ)", anchor="w")
        self.lst_contacts.heading("kind", text="类型", anchor="w")
        self.lst_contacts.heading("wl", text="白名单", anchor="w")
        self.lst_contacts.column("name", width=220)
        self.lst_contacts.column("feishu", width=130)
        self.lst_contacts.column("id", width=200)
        self.lst_contacts.column("kind", width=84, anchor="center")
        self.lst_contacts.column("wl", width=70, anchor="center")
        sb_contacts = ttk.Scrollbar(list_wrap, orient="vertical",
                                    style="Mirra.Vertical.TScrollbar",
                                    command=self.lst_contacts.yview)
        self.lst_contacts.configure(yscrollcommand=sb_contacts.set)
        self.lst_contacts.pack(side="left", fill="both", expand=True)
        sb_contacts.pack(side="right", fill="y")
        self._contact_menu = tk.Menu(self, tearoff=0, bg=CARD_BG, fg=TXT_MAIN,
                                     activebackground=NAV_HOVER, activeforeground=TXT_MAIN,
                                     font=_font(13), relief="flat", bd=1)
        self._contact_menu.add_command(label="加入白名单", command=lambda: self._contact_wl(True))
        self._contact_menu.add_command(label="移除白名单", command=lambda: self._contact_wl(False))
        self._contact_menu.add_separator()
        self._contact_menu.add_command(label="复制标识", command=self._contact_copy)
        self.lst_contacts.bind("<Button-3>", self._contact_popup)
        # 滚轮/触摸板：列表自身上下滚动；return "break" 截断 bind_all 的外层画布滚动，
        # 否则列表不动、整页在滚（2026-12-19「无法上下滑动」的根因）
        self.lst_contacts.bind("<MouseWheel>", self._contact_wheel)
        self._contact_hint = tk.Label(card.body, text="", font=_font(12), fg=TXT_WEAK,
                                      bg=CARD_BG, anchor="w")
        self._contact_hint.pack(fill="x", padx=16, pady=(0, 10))
        tk.Label(card.body,
                 text="口径（2026-12-19 v5）：好友/联系人/群/机器人/系统各一个标签，点标签切换列表；"
                      "联系人=非好友缓存（群名片/已删好友等），不是好友；群里其他人不显示；"
                      "公众号/小程序/服务号默认不获取不显示；"
                      "「飞书联系人」列在刷新通讯录时自动对应飞书同名联系人，对应不上留空，"
                      "匹配到的真名会用于飞书唤醒消息的【对方】称呼",
                 font=_font(11), fg=TXT_WEAK, bg=CARD_BG, anchor="w").pack(
            fill="x", padx=16, pady=(0, 8))

    def _contact_cache_path(self):
        return os.path.join(BASE_DIR, "contacts_cache_%s.json" % self.cur_acct["id"])

    def _contacts_pull(self):
        acct = self.cur_acct
        if not acct:
            return
        self._contact_hint.config(text="正在读取本地数据库…")
        def work():
            rows = []
            err = ""
            # 子进程统一 UTF-8（父进程 text 解码同为 UTF-8），防中文/emoji 名称截断
            env = dict(os.environ)
            env["PYTHONIOENCODING"] = "utf-8"
            try:
                dbc = acct["cfg"].get("db_read") or {}
                db_dir = dbc.get("db_dir") or ""
                if acct["platform"] == "wechat":
                    p = subprocess.run([sys.executable, os.path.join(BASE_DIR, "wx_resolve_ids.py"), db_dir],
                                       capture_output=True, text=True, timeout=180,
                                       encoding="utf-8", errors="replace", env=env,
                                       creationflags=NO_WINDOW)
                    for ln in (p.stdout or "").splitlines():
                        if "\t备注=" not in ln:
                            continue
                        parts = ln.split("\t")
                        un = parts[0].strip()
                        kv = dict(x.split("=", 1) for x in parts[1:] if "=" in x)
                        remark, nick, alias = kv.get("备注", ""), kv.get("昵称", ""), kv.get("微信号", "")
                        kind = kv.get("类型") or ("群" if un.endswith("@chatroom") else "好友")
                        rows.append({"id": un, "remark": remark, "nickname": nick,
                                     "alias": alias, "display": remark or nick or alias or un,
                                     "kind": kind, "avatar": kv.get("头像", "")})
                else:
                    p = subprocess.run([sys.executable, os.path.join(BASE_DIR, "wb_contacts_qq.py"),
                                        db_dir, str(dbc.get("uin") or "")],
                                       capture_output=True, text=True, timeout=180,
                                       encoding="utf-8", errors="replace", env=env,
                                       creationflags=NO_WINDOW)
                    line = next((l for l in (p.stdout or "").splitlines() if l.startswith("JSON:")), "")
                    data = json.loads(line[5:]) if line else {}
                    for c in data.get("contacts", []):
                        rows.append({"id": c.get("qq") or c.get("uid"), "remark": c.get("remark", ""),
                                     "nickname": c.get("nickname", ""), "alias": "",
                                     "display": c.get("name") or c.get("remark") or c.get("nickname") or c.get("qq", ""),
                                     "qq": c.get("qq", ""), "kind": "好友",
                                     "avatar": c.get("avatar", "")})
                    for g in data.get("groups", []):
                        rows.append({"id": g.get("number") or g.get("key", ""), "remark": "",
                                     "nickname": g.get("name", ""), "alias": "",
                                     "display": g.get("name") or g.get("number", ""),
                                     "qq": g.get("number", ""), "kind": "群",
                                     "avatar": g.get("avatar", "")})
                if not rows:
                    err = (p.stderr or p.stdout or "无输出")[:120]
            except Exception as e:
                err = str(e)[:120]
            if rows:
                save_json(self._contact_cache_path(), {"ts": time.time(), "rows": rows})
            def done():
                if rows:
                    self._contact_rows = rows
                    cnt = {}
                    for r in rows:
                        k = r.get("kind") or "?"
                        cnt[k] = cnt.get(k, 0) + 1
                    stat = " ".join("%s %d" % (k, cnt[k]) for k in CONTACT_KINDS if k in cnt)
                    self._contact_hint.config(
                        text="全量 %d 条（%s，本地库只读）" % (len(rows), stat))
                else:
                    cache = load_json(self._contact_cache_path(), {})
                    self._contact_rows = cache.get("rows") or self._contacts_fallback()
                    self._contact_hint.config(text="读库失败（%s），显示缓存/对照 %d 条" % (err or "需微信/QQ 在线", len(self._contact_rows)))
                self._contacts_render()
                self._avatars_fetch()
            self.after(0, done)
            if rows:
                # 刷新即自动对应飞书联系人（后台 lark-cli 搜索，完成后回填「飞书」列）
                self._feishu_match(rows, acct["id"])
        threading.Thread(target=work, daemon=True).start()

    # ---------- 飞书联系人自动对应（2026-12-19）----------
    def _feishu_match(self, rows, acct_id):
        """把联系人自动对应到飞书联系人：lark-cli contact +search-user --queries 批量搜，
        飞书名字与联系人名字段精确相等优先、飞书名包含于名字段（>=2 字，长者优先）次之，
        只有唯一匹配才写入，对应不上留空（用户口径 2026-12-19）。后台跑，完成后回填列表。"""
        if getattr(self, "_feishu_busy", False):
            return
        self._feishu_busy = True
        try:
            targets = [r for r in rows if (r.get("kind") or "") in ("好友", "联系人")]
            if not targets:
                return
            # 每行的候选查询串：中文 2-8 字片段 + 4-8 字长片段的末 2/3 字
            # （人名常在后缀，如「汉唐金属夏飞」→ 夏飞）+ 含英文字母的名字原串；
            # --queries 逗号分隔且每批 ≤20 项，含逗号的名字拆条目会超限，直接不搜
            row_qs = {}
            queries = []

            def _add(q, qs):
                q = (q or "").strip()
                if q and "," not in q and q not in qs:
                    qs.append(q)

            for r in targets:
                qs = []
                for n in (r.get("display"), r.get("remark"), r.get("nickname")):
                    n = (n or "").strip()
                    if not n:
                        continue
                    if len(n) <= 16 and re.search(r"[A-Za-z]", n):
                        _add(n, qs)  # 英文名等含字母的名字原串
                    for tok in re.findall(r"[\u4e00-\u9fa5]{2,8}", n):
                        _add(tok, qs)
                        if 4 <= len(tok) <= 8:
                            _add(tok[-2:], qs)
                            _add(tok[-3:], qs)
                qs = qs[:8]
                row_qs[id(r)] = qs
                for q in qs:
                    if q not in queries:
                        queries.append(q)
            self.after(0, lambda: self._contact_hint.config(
                text="正在自动对应飞书联系人…（后台搜索，需几分钟）"))
            cli = resolve_cli()
            env = dict(os.environ)
            env["PYTHONIOENCODING"] = "utf-8"
            q2names = {}
            for i in range(0, len(queries), 20):
                batch = queries[i:i + 20]
                users = None
                for _attempt in range(3):
                    try:
                        p = subprocess.run(
                            [cli, "contact", "+search-user", "--queries", ",".join(batch),
                             "--as", "user", "--format", "json"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace",
                            timeout=60, env=env, creationflags=NO_WINDOW)
                        txt = (p.stdout or "").strip()
                        if "{" in txt:
                            data = json.loads(txt[txt.find("{"):])
                            users = ((data or {}).get("data") or {}).get("users") or []
                    except Exception:
                        users = None
                    if users is not None:
                        break
                    time.sleep(70)  # 空输出=被限流（实测约 5 次/分钟），冷却约 1 分钟重试
                if users is None:
                    continue
                for u in users:
                    nm = str(u.get("localized_name") or "").strip()
                    mq = str(u.get("matched_query") or "").strip()
                    if not nm:
                        continue
                    if mq:
                        q2names.setdefault(mq, set()).add(nm)
                    elif len(batch) == 1:
                        q2names.setdefault(batch[0], set()).add(nm)
                if i + 20 < len(queries):
                    time.sleep(12)  # 节流：搜索约限 5 次/分钟
            # 唯一匹配才写入：精确同名 > 飞书名包含于名字段 > 名字段包含于飞书名（最多长 2 字，
            # 如备注「曹广」↔ 飞书「曹广广」）；同类取最长名，仍有歧义则留空
            for r in targets:
                names = set()
                for q in row_qs.get(id(r), []):
                    names |= q2names.get(q, set())
                if not names:
                    continue
                fields = [x for x in ((r.get("display") or "").strip(),
                                      (r.get("remark") or "").strip(),
                                      (r.get("nickname") or "").strip()) if x]
                cands = []
                for n in names:
                    if n in fields:
                        cands.append((0, -len(n), n))
                    elif any(n in f for f in fields):
                        cands.append((1, -len(n), n))
                    elif any(len(n) - len(t) <= 2 and t in n
                             for f in fields
                             for t in re.findall(r"[\u4e00-\u9fa5]{2,}", f)):
                        cands.append((2, -len(n), n))
                if not cands:
                    continue
                cands.sort()
                top = [c for c in cands if c[:2] == cands[0][:2]]
                if len({c[2] for c in top}) == 1:
                    r["feishu"] = top[0][2]
            # 写回缓存 + 全局映射（转发器称呼用）
            try:
                save_json(os.path.join(BASE_DIR, "contacts_cache_%s.json" % acct_id),
                          {"ts": time.time(), "rows": rows})
            except Exception:
                pass
            self._feishu_save_map(rows)
            hit = sum(1 for r in targets if r.get("feishu"))

            def done():
                if self.cur_acct and self.cur_acct.get("id") == acct_id:
                    self._contacts_render()
                    self._contact_hint.config(
                        text=self._contact_hint.cget("text") + " ｜ 飞书对应 %d/%d" % (hit, len(targets)))
            self.after(0, done)
        finally:
            self._feishu_busy = False

    def _feishu_save_map(self, rows):
        """全局映射 feishu_contact_map.json（私聊唤醒器/转发器称呼用）：
        by_id=微信号/QQ号→飞书名，by_name=显示名→飞书名；没匹配上的清掉旧值。"""
        path = os.path.join(BASE_DIR, "feishu_contact_map.json")
        mp = load_json(path, {})
        if not isinstance(mp, dict):
            mp = {}
        by_id = mp.setdefault("by_id", {})
        by_name = mp.setdefault("by_name", {})
        for r in rows:
            if (r.get("kind") or "") not in ("好友", "联系人"):
                continue
            fs = (r.get("feishu") or "").strip()
            for key, bucket in ((str(r.get("id") or "").strip(), by_id),
                                ((r.get("display") or "").strip(), by_name)):
                if not key:
                    continue
                if fs:
                    bucket[key] = fs
                else:
                    bucket.pop(key, None)
        mp["ts"] = time.time()
        save_json(path, mp)

    def _contacts_fallback(self):
        rows = []
        if self.cur_acct["platform"] == "wechat":
            for c in load_json(WL_WORK, {}).get("contacts", []):
                rows.append({"id": c.get("wxid") or c.get("wechat_id"), "remark": c.get("remark", ""),
                             "nickname": c.get("nickname", ""), "alias": c.get("wechat_id", ""),
                             "display": c.get("display") or c.get("remark") or c.get("nickname", ""),
                             "kind": "好友"})
        else:
            for m in load_json(WL_QQ, {}).get("members", []):
                rows.append({"id": m.get("qq"), "remark": "", "nickname": "", "alias": "",
                             "display": m.get("name", ""), "qq": m.get("qq", ""), "kind": "好友"})
        return rows

    def _contacts_load(self):
        cache = load_json(self._contact_cache_path(), {})
        self._contact_rows = cache.get("rows") or self._contacts_fallback()
        self._contacts_render()
        self._avatars_fetch()

    # ---------- 联系人头像（2026-12-19）----------
    def _letter_avatar(self, name):
        """没有真头像时的首字母占位头像（按名字取色，同名同色）。"""
        import colorsys
        from PIL import Image, ImageDraw, ImageFont
        ch = (str(name or "").strip() or "?")[0].upper()
        hue = int(hashlib.md5(str(name or "").encode("utf-8")).hexdigest()[:6], 16) % 360
        r, g, b = colorsys.hsv_to_rgb(hue / 360.0, 0.42, 0.82)
        im = Image.new("RGB", (22, 22), (int(r * 255), int(g * 255), int(b * 255)))
        d = ImageDraw.Draw(im)
        try:
            font = ImageFont.truetype("msyh.ttc", 13)
        except Exception:
            font = ImageFont.load_default()
        try:
            l, t, rr, bb = d.textbbox((0, 0), ch, font=font)
        except Exception:
            l = t = 0
            rr, bb = d.textsize(ch, font=font)
        d.text(((22 - (rr - l)) / 2 - l, (22 - (bb - t)) / 2 - t), ch,
               fill=(255, 255, 255), font=font)
        return im

    def _avatar_img(self, row):
        """行头像：本地缓存的真头像 > 首字母占位图；PhotoImage 引用缓存防回收。"""
        key = str(row.get("id") or "")
        path = avatar_cache_file(self.cur_acct["id"], key) if self.cur_acct else ""
        ck = path if (path and os.path.isfile(path)) else "letter:" + key
        img = self._avatar_imgs.get(ck)
        if img is not None:
            return img
        try:
            from PIL import Image, ImageTk
            if ck.startswith("letter:"):
                im = self._letter_avatar(row.get("display") or key)
            else:
                im = Image.open(path).convert("RGB").resize((22, 22), Image.LANCZOS)
            img = ImageTk.PhotoImage(im)
        except Exception:
            return None
        self._avatar_imgs[ck] = img
        return img

    def _avatars_fetch(self):
        """后台补齐缺失头像（微信=库里的 small_head_url，QQ=qlogo 官方头像），
        下载完刷新列表把占位图换成真头像。只补缺失文件，重复进入不重下。"""
        if self._avatar_busy or not self.cur_acct:
            return
        acct_id = self.cur_acct["id"]
        todo = []
        for r in self._contact_rows:
            url = (r.get("avatar") or "").strip()
            key = str(r.get("id") or "")
            if not url or not key:
                continue
            p = avatar_cache_file(acct_id, key)
            if not os.path.isfile(p):
                todo.append((url, p))
        if not todo:
            return
        self._avatar_busy = True

        def work():
            try:
                from concurrent.futures import ThreadPoolExecutor
                import requests

                def dl(item):
                    url, p = item
                    try:
                        resp = requests.get(url, timeout=10)
                        if resp.status_code == 200 and resp.content:
                            with open(p + ".tmp", "wb") as f:
                                f.write(resp.content)
                            os.replace(p + ".tmp", p)
                    except Exception:
                        pass

                with ThreadPoolExecutor(max_workers=8) as ex:
                    list(ex.map(dl, todo))
            finally:
                self._avatar_busy = False
                self.after(0, self._contacts_render)

        threading.Thread(target=work, daemon=True).start()

    def _wl_names(self):
        return set(str(w).strip() for w in self.cfg().get("whitelist") or [])

    def _contacts_render(self):
        for it in self.lst_contacts.get_children():
            self.lst_contacts.delete(it)
        q = self.ent_search.get().strip().lower()
        wl = self._wl_names()
        # 每种类型一个标签（2026-12-19 v3），标签内按名称排
        want = self.var_contact_kind.get()
        ordered = sorted(
            (r for r in self._contact_rows if (r.get("kind") or "好友") == want),
            key=lambda r: (r.get("display") or "").lower())
        n = 0
        for r in ordered:
            # 昵称里的换行/制表符会破坏行渲染与匹配，压成空格
            disp = (r.get("display") or "").replace("\t", " ").replace("\r", " ").replace("\n", " ").strip()
            rid = str(r.get("id") or "")
            if q and q not in disp.lower() and q not in rid.lower():
                continue
            in_wl = disp in wl or rid in wl or r.get("qq", "") in wl
            fs = (r.get("feishu") or "").replace("\t", " ").replace("\r", " ").replace("\n", " ").strip()
            self.lst_contacts.insert("", "end", text="", image=self._avatar_img(r), values=(
                disp, fs, rid, r.get("kind") or "好友", "是" if in_wl else ""))
            n += 1
        if not self._contact_rows:
            self._contact_hint.config(text="暂无联系人，点「刷新通讯录」读取本地库")

    def _contact_selected_row(self):
        sel = self.lst_contacts.selection()
        if not sel:
            return None
        vals = self.lst_contacts.item(sel[0], "values")
        for r in self._contact_rows:
            if str(r.get("id")) == vals[2] and (r.get("display") or "") == vals[0]:
                return r
        return None

    def _contact_wheel(self, e):
        """联系人列表滚轮滚动。delta 不足一格（高精度触摸板）也要至少滚 1 行。"""
        steps = int(-1 * (e.delta / 120))
        if steps == 0:
            steps = -1 if e.delta > 0 else 1
        self.lst_contacts.yview_scroll(steps, "units")
        return "break"

    def _contact_popup(self, e):
        row = self.lst_contacts.identify_row(e.y)
        if row:
            self.lst_contacts.selection_set(row)
            # 群行只允许复制标识：白名单是好友口径，不给群用
            vals = self.lst_contacts.item(row, "values")
            is_group = len(vals) > 3 and str(vals[3]) == "群"
            state = "disabled" if is_group else "normal"
            self._contact_menu.entryconfig(0, state=state)
            self._contact_menu.entryconfig(1, state=state)
            self._contact_menu.post(e.x_root, e.y_root)

    def _contact_copy(self):
        r = self._contact_selected_row()
        if r:
            self.clipboard_clear()
            self.clipboard_append(str(r.get("id")))

    def _contact_wl(self, add):
        r = self._contact_selected_row()
        if not r or r.get("kind") == "群":
            return
        disp = r.get("display") or ""
        wl = self.cfg().setdefault("whitelist", [])
        variants = [disp, r.get("remark"), r.get("nickname"), str(r.get("id")), r.get("qq", "")]
        variants = [v for v in variants if v]
        if add:
            for v in variants[:1] + ([r.get("qq")] if r.get("qq") else []):
                if v and v not in wl:
                    wl.append(v)
            if self.cur_acct["platform"] == "wechat" and self.cur_acct["id"] == "wechat_config_work.json":
                data = load_json(WL_WORK, {})
                lst = data.setdefault("contacts", [])
                if not any(c.get("wxid") == r.get("id") for c in lst):
                    lst.append({"wechat_id": r.get("alias") or r.get("id"), "wxid": r.get("id"),
                                "remark": r.get("remark", ""), "nickname": r.get("nickname", ""),
                                "display": disp})
                    save_json(WL_WORK, data)
            if self.cur_acct["platform"] == "qq":
                data = load_json(WL_QQ, {})
                lst = data.setdefault("members", [])
                if r.get("qq") and not any(m.get("qq") == r.get("qq") for m in lst):
                    lst.append({"qq": r.get("qq"), "name": disp})
                    save_json(WL_QQ, data)
        else:
            self.cfg()["whitelist"] = [w for w in wl if w not in variants]
            if self.cur_acct["platform"] == "wechat" and self.cur_acct["id"] == "wechat_config_work.json":
                data = load_json(WL_WORK, {})
                data["contacts"] = [c for c in data.get("contacts", []) if c.get("wxid") != r.get("id")]
                save_json(WL_WORK, data)
            if self.cur_acct["platform"] == "qq":
                data = load_json(WL_QQ, {})
                data["members"] = [m for m in data.get("members", []) if m.get("qq") != r.get("qq")]
                save_json(WL_QQ, data)
        self.save_cfg()
        self._load_wl()
        self._contacts_render()
        self._flash("已加入白名单" if add else "已移除白名单")

    # =================== 模型 ===================
    def _build_models_tab(self):
        f = self._new_page("models")
        group_title(f, "服务来源", first=True)
        card = Card(f)
        card.pack(fill="x")
        self.var_provider = tk.StringVar(value="bridge")
        right = add_row(card.body, "AI 服务", "本地桥接由值守 Agent 回复；自定义服务使用 OpenAI-compatible 模型", first=True)
        Segmented(right, [("本地桥接", "bridge"), ("自定义服务", "custom")],
                  self.var_provider, command=self._provider_switch, bg=CARD_BG).pack(side="right")

        group_title(f, "模型服务")
        card2 = Card(f)
        card2.pack(fill="x")
        right = add_row(card2.body, "API 地址", "OpenAI-compatible 服务地址", first=True)
        self.ent_api_base = make_entry(right, width=30)
        self.ent_api_base.pack(side="left", ipady=6)
        right = add_row(card2.body, "API Key", "用于访问模型服务的密钥")
        self.ent_api_key = make_entry(right, width=24)
        self.ent_api_key.pack(side="left", ipady=6)
        self._key_show = False
        FlatButton(right, "显隐", self._key_toggle, bg=CARD_BG, height=32).pack(side="left", padx=6)
        right = add_row(card2.body, "文本模型", "判断是否回复和生成回复")
        self.ent_text_model = make_entry(right, width=24)
        self.ent_text_model.pack(side="left", ipady=6)
        right = add_row(card2.body, "视觉模型", "截图判断和图片消息理解")
        self.ent_vision_model = make_entry(right, width=24)
        self.ent_vision_model.pack(side="left", ipady=6)
        right = add_row(card2.body, "连接测试", "分别验证文本与视觉模型")
        FlatButton(right, "测试文本模型", lambda: self._model_test(False), bg=CARD_BG).pack(side="left")
        FlatButton(right, "测试视觉模型", lambda: self._model_test(True), bg=CARD_BG).pack(side="left", padx=6)
        self._model_test_result = tk.Label(card2.body, text="", font=_font(12), fg=TXT_ROW_SUB,
                                           bg=CARD_BG, anchor="w", wraplength=640)
        self._model_test_result.pack(fill="x", padx=16, pady=(0, 12))
        for e in (self.ent_api_base, self.ent_api_key, self.ent_text_model, self.ent_vision_model):
            e.bind("<FocusOut>", lambda ev: self._provider_save())

    def _key_toggle(self):
        self._key_show = not self._key_show
        self.ent_api_key.config(show="" if self._key_show else "•")

    def _provider_switch(self):
        c = self.cfg()
        if self.var_provider.get() == "bridge":
            c["ai_provider"] = "bridge"
            c["openai_api"] = bridge_defaults(self.cur_acct["platform"], self.cur_acct.get("port"))
        else:
            c["ai_provider"] = "custom"
            c["openai_api"] = dict(c.get("openai_api_custom") or c.get("openai_api") or {})
        self.save_cfg()
        self._models_load()

    def _provider_save(self):
        if self.var_provider.get() != "custom":
            return
        c = self.cfg()
        oa = {"api_base": self.ent_api_base.get().strip(),
              "api_key": self.ent_api_key.get().strip(),
              "model": self.ent_text_model.get().strip(),
              "vision_model": self.ent_vision_model.get().strip()}
        c["openai_api_custom"] = oa
        c["openai_api"] = dict(oa)
        self.save_cfg()

    def _models_load(self):
        c = self.cfg()
        self.var_provider.set(c.get("ai_provider") or "bridge")
        oa = c.get("openai_api") or {}
        for e, k in ((self.ent_api_base, "api_base"), (self.ent_api_key, "api_key"),
                     (self.ent_text_model, "model"), (self.ent_vision_model, "vision_model")):
            e.delete(0, "end")
            e.insert(0, oa.get(k) or "")
        dis = "disabled" if self.var_provider.get() == "bridge" else "normal"
        for e in (self.ent_api_base, self.ent_api_key, self.ent_text_model, self.ent_vision_model):
            e.config(state=dis)

    def _model_test(self, vision):
        oa = self.cfg().get("openai_api") or {}
        base = (oa.get("api_base") or "").rstrip("/")
        key = oa.get("api_key") or ""
        model = oa.get("vision_model" if vision else "model") or oa.get("model") or ""
        def work():
            t0 = time.time()
            try:
                import requests
                if "127.0.0.1:1891" in base:
                    r = requests.get(base.replace("/v1", "") + "/", timeout=8)
                    ok = r.status_code == 200
                    msg = "桥接在线（回复由值守 Agent 写回）" if ok else "桥接无响应"
                else:
                    r = requests.post(base + "/chat/completions",
                                      headers={"Authorization": "Bearer " + key},
                                      json={"model": model, "messages": [{"role": "user", "content": "ping"}]},
                                      timeout=20)
                    ok = r.status_code == 200
                    msg = "连接测试成功" if ok else ("连接测试失败 HTTP %s" % r.status_code)
            except Exception as e:
                ok, msg = False, "连接测试失败：%s" % str(e)[:100]
            ms = int((time.time() - t0) * 1000)
            self.after(0, lambda: self._model_test_result.config(
                text="%s %s · %dms" % ("成功" if ok else "失败", msg, ms),
                foreground=ACCENT if ok else DANGER))
        threading.Thread(target=work, daemon=True).start()

    # =================== 语音模型 ===================
    def _build_voice_tab(self):
        f = self._new_page("voice")
        group_title(f, "语音转写存档", first=True)
        card0 = Card(f)
        card0.pack(fill="x")
        self.var_voice_store = tk.BooleanVar(value=True)
        right = add_row(card0.body, "自动转写并存档",
                        "新语音消息自动转文字写入 voice_transcripts.jsonl（私聊+群聊），改动即时生效", first=True)
        ToggleSwitch(right, self.var_voice_store, command=self._save_voice_store).pack(side="right")
        right = add_row(card0.body, "转写明细", "一行一条：时间/平台/会话/发送人/转写文本/状态")
        FlatButton(right, "打开存档", self._voice_open_archive,
                   kind="primary", bg=CARD_BG).pack(side="left")

        group_title(f, "模型目录")
        card = Card(f)
        card.pack(fill="x")
        right = add_row(card.body, "模型存放目录", "每个子文件夹一个模型；放入即自动出现在下方列表", first=True)
        FlatButton(right, "打开模型目录", lambda: os.startfile(MODELS_ROOT),
                   kind="primary", bg=CARD_BG).pack(side="left")
        FlatButton(right, "刷新", self._voice_refresh, bg=CARD_BG).pack(side="left", padx=6)
        self._voice_dir_label = tk.Label(card.body, text=MODELS_ROOT, font=_font(12),
                                         fg=TXT_ROW_SUB, bg=CARD_BG, anchor="w")
        self._voice_dir_label.pack(fill="x", padx=16, pady=(0, 12))

        group_title(f, "已安装模型")
        self._voice_card = Card(f)
        self._voice_card.pack(fill="x")
        self._voice_rows_frame = tk.Frame(self._voice_card.body, bg=CARD_BG)
        self._voice_rows_frame.pack(fill="x")
        self._voice_sig = ""

        group_title(f, "下载日志")
        card3 = Card(f)
        card3.pack(fill="x")
        self.model_log = make_text(card3.body, height=6, mono=True)
        self.model_log.pack(fill="x", padx=10, pady=10)

    def _voice_refresh(self):
        models = list_models(MODELS_ROOT)
        sig = json.dumps([(m["name"], m["size"], m["ready"]) for m in models])
        active = (self.cfg().get("voice_to_text") or {}).get("model_dir") or DEFAULT_MODEL_DIR
        if sig == self._voice_sig and getattr(self, "_voice_active", None) == active:
            return
        self._voice_sig = sig
        self._voice_active = active
        for w in self._voice_rows_frame.winfo_children():
            w.destroy()
        if not models:
            tk.Label(self._voice_rows_frame, text="暂无模型：把模型文件夹放入 models 目录，或点下方下载",
                     font=_font(13), fg=TXT_WEAK, bg=CARD_BG).pack(padx=16, pady=18)
        for i, m in enumerate(models):
            if i:
                tk.Frame(self._voice_rows_frame, height=1, bg=BORDER).pack(fill="x")
            row = tk.Frame(self._voice_rows_frame, bg=CARD_BG)
            row.pack(fill="x")
            row.columnconfigure(0, weight=1)
            row.rowconfigure(0, minsize=62)
            left = tk.Frame(row, bg=CARD_BG)
            left.grid(row=0, column=0, sticky="w", padx=(16, 8), pady=10)
            tk.Label(left, text=m["name"], font=_font(13, True), fg=TXT_MAIN,
                     bg=CARD_BG).pack(anchor="w")
            tk.Label(left, text="%.1f MB · %s" % (m["size"] / 1048576,
                     "模型就绪" if m["ready"] else "缺 model.int8.onnx/tokens.txt"),
                     font=_font(12), fg=ACCENT if m["ready"] else WARNING,
                     bg=CARD_BG).pack(anchor="w", pady=(3, 0))
            right = tk.Frame(row, bg=CARD_BG)
            right.grid(row=0, column=1, sticky="e", padx=(8, 16), pady=10)
            if os.path.normcase(m["dir"]) == os.path.normcase(active):
                Badge(right, "当前", "ok").pack(side="left", padx=(0, 6))
            else:
                FlatButton(right, "使用", lambda d=m["dir"]: self._voice_use(d),
                           bg=CARD_BG, height=30).pack(side="left", padx=(0, 6))
            FlatButton(right, "下载", lambda n=m["name"], d=m["dir"]: self._voice_download(n, d),
                       bg=CARD_BG, height=30).pack(side="left", padx=(0, 6))
            FlatButton(right, "删除", lambda d=m["dir"]: self._voice_delete(d),
                       kind="danger", bg=CARD_BG, height=30).pack(side="left")
        tk.Frame(self._voice_rows_frame, height=1, bg=BORDER).pack(fill="x")
        foot = tk.Frame(self._voice_rows_frame, bg=CARD_BG)
        foot.pack(fill="x", padx=16, pady=12)
        FlatButton(foot, "下载 SenseVoice 模型（约 240MB）",
                   lambda: self._voice_download("sense-voice", DEFAULT_MODEL_DIR),
                   kind="primary", bg=CARD_BG).pack(side="left")
        self._sync_inner()

    def _tick_voice(self):
        if getattr(self, "_cur_page", "") == "voice":
            self._voice_refresh()
        self.after(4000, self._tick_voice)

    def _voice_use(self, d):
        self.cfg().setdefault("voice_to_text", {})["model_dir"] = d
        self.save_cfg()
        self._flash("已切换模型（重启引擎生效；缺模型时引擎自动加载目录内就绪模型）")
        self._voice_refresh()

    def _mlog(self, s):
        self.after(0, lambda: self._append(self.model_log, s))

    def _voice_download(self, name, dest):
        url = MODEL_CATALOG.get(name, MODEL_URL)
        def work():
            try:
                import urllib.request
                import tarfile
                import tempfile
                self._mlog("开始下载 %s：%s" % (name, url))
                tmp_dir = tempfile.mkdtemp(prefix="asr_")
                tar_path = os.path.join(tmp_dir, "model.tar.bz2")
                urllib.request.urlretrieve(url, tar_path)
                self._mlog("下载完成，解压中…")
                os.makedirs(dest, exist_ok=True)
                with tarfile.open(tar_path, "r:bz2") as tf:
                    tf.extractall(tmp_dir)
                src = None
                for root, _d, files in os.walk(tmp_dir):
                    if "model.int8.onnx" in files:
                        src = root
                        break
                if not src:
                    raise RuntimeError("解压后没找到 model.int8.onnx")
                for fn in os.listdir(src):
                    s = os.path.join(src, fn)
                    if os.path.isfile(s):
                        shutil.copy2(s, os.path.join(dest, fn))
                shutil.rmtree(tmp_dir, ignore_errors=True)
                self._mlog("模型安装完成 → %s" % dest)
                self.after(0, self._voice_refresh)
            except Exception as e:
                self._mlog("下载失败：%s" % e)
        threading.Thread(target=work, daemon=True).start()

    def _voice_delete(self, d):
        if not self._ask("确认删除", "删除整个模型目录？\n%s" % d, danger=True):
            return
        shutil.rmtree(d, ignore_errors=True)
        vtt = self.cfg().get("voice_to_text") or {}
        if os.path.normcase(vtt.get("model_dir") or "") == os.path.normcase(d):
            vtt["model_dir"] = ""
            self.save_cfg()
        self._mlog("已删除 %s" % d)
        self._voice_sig = ""
        self._voice_refresh()

    # =================== 通道设置 ===================
    def _build_channel_tab(self):
        f = self._new_page("channel")
        group_title(f, "监控设置", first=True)
        card = Card(f)
        card.pack(fill="x")
        self.var_monitor = tk.BooleanVar(value=True)
        right = add_row(card.body, "整体监控", "关闭后停止所有自动回复，进程驻留", first=True)
        ToggleSwitch(right, self.var_monitor, command=self._save_monitor).pack(side="right")
        right = add_row(card.body, "扫描间隔（秒）", "引擎多久查一次新消息")
        self.ent_interval = make_entry(right, width=8)
        self.ent_interval.pack(side="left", ipady=6)
        right = add_row(card.body, "回复延迟（秒）", "收到消息后等几秒再回，模拟真人")
        self.ent_delay = make_entry(right, width=8)
        self.ent_delay.pack(side="left", ipady=6)
        FlatButton(right, "保存", self._save_advanced, bg=CARD_BG).pack(side="left", padx=(10, 0))

        group_title(f, "夜间休息设置")
        card2 = Card(f)
        card2.pack(fill="x")
        self.var_night = tk.BooleanVar(value=False)
        right = add_row(card2.body, "启用夜间休息", "时段内不回复，支持跨午夜", first=True)
        ToggleSwitch(right, self.var_night, command=self._save_night).pack(side="right")
        hours = ["%02d:%02d" % (h, m) for h in range(24) for m in (0, 30)]
        right = add_row(card2.body, "休息时段", "开始 / 结束时间")
        self.cmb_start = ttk.Combobox(right, values=hours, width=7, state="readonly",
                                      style="Mirra.TCombobox")
        self.cmb_start.pack(side="left", ipady=2)
        tk.Label(right, text="至", font=_font(13), fg=TXT_SUB, bg=CARD_BG).pack(side="left", padx=6)
        self.cmb_end = ttk.Combobox(right, values=hours, width=7, state="readonly",
                                    style="Mirra.TCombobox")
        self.cmb_end.pack(side="left", ipady=2)
        FlatButton(right, "保存时段", self._save_night, bg=CARD_BG).pack(side="left", padx=(10, 0))

        group_title(f, "回复设置")
        card3 = Card(f)
        card3.pack(fill="x")
        self.var_trigger_mode = tk.StringVar(value="all")
        right = add_row(card3.body, "触发模式", "全部消息都触发，或仅前缀触发", first=True)
        Segmented(right, [("全部消息", "all"), ("仅前缀", "prefix")],
                  self.var_trigger_mode, command=self._save_trigger, bg=CARD_BG).pack(side="right")
        right = add_row(card3.body, "触发前缀", "仅前缀模式下生效，回复时前缀会剥掉")
        self.ent_prefix = make_entry(right, width=12)
        self.ent_prefix.pack(side="left", ipady=6)
        FlatButton(right, "保存前缀", self._save_trigger, bg=CARD_BG).pack(side="left", padx=(10, 0))
        right = add_row(card3.body, "回复前缀", "附加在自动回复内容前的文本")
        self.ent_reply_prefix = make_entry(right, width=18)
        self.ent_reply_prefix.pack(side="left", ipady=6)
        FlatButton(right, "保存", self._save_reply_prefix, bg=CARD_BG).pack(side="left", padx=(10, 0))
        self.var_include_prefix = tk.BooleanVar(value=False)
        right = add_row(card3.body, "回复时带上此前缀", "关闭则仅保存前缀，不附加到回复")
        ToggleSwitch(right, self.var_include_prefix,
                     command=self._save_reply_prefix).pack(side="right")
        add_section(card3.body, "关键词过滤", "命中则不回复，每行一个关键词")
        self.txt_blocked = make_text(card3.body, height=5, wrap="none", state="normal")
        self.txt_blocked.pack(fill="x", padx=16, pady=10)
        foot = tk.Frame(card3.body, bg=CARD_BG)
        foot.pack(fill="x", padx=16, pady=(0, 12))
        FlatButton(foot, "保存关键词", self._save_blocked, bg=CARD_BG).pack(side="right")

        group_title(f, "接管范围")
        card4 = Card(f)
        card4.pack(fill="x")
        add_section(card4.body, "单聊白名单", "仅名称命中时回复，每行一个")
        self.lst_wl = make_listbox(card4.body, height=8)
        self.lst_wl.pack(fill="x", padx=16, pady=8)
        row = tk.Frame(card4.body, bg=CARD_BG)
        row.pack(fill="x", padx=16, pady=(0, 8))
        self.ent_wl = make_entry(row)
        self.ent_wl.pack(side="left", fill="x", expand=True, ipady=6)
        FlatButton(row, "添加", self._wl_add, bg=CARD_BG).pack(side="left", padx=(8, 0))
        FlatButton(row, "删除选中", self._wl_del, kind="danger", bg=CARD_BG).pack(side="left", padx=6)
        add_section(card4.body, "群聊白名单", "QQ：这些群且 @我 才回")
        self.lst_grp = make_listbox(card4.body, height=6)
        self.lst_grp.pack(fill="x", padx=16, pady=8)
        row3 = tk.Frame(card4.body, bg=CARD_BG)
        row3.pack(fill="x", padx=16, pady=(0, 6))
        self.ent_grp_name = make_entry(row3)
        self.ent_grp_name.pack(side="left", fill="x", expand=True, ipady=6)
        self.ent_grp_num = make_entry(row3, width=10)
        self.ent_grp_num.pack(side="left", padx=(6, 0), ipady=6)
        row4 = tk.Frame(card4.body, bg=CARD_BG)
        row4.pack(fill="x", padx=16, pady=(0, 12))
        FlatButton(row4, "添加群", self._grp_add, bg=CARD_BG).pack(side="left")
        FlatButton(row4, "删除选中", self._grp_del, kind="danger", bg=CARD_BG).pack(side="left", padx=8)

    def _save_voice_store(self):
        # 不发 sync：语音转写守护每轮重读配置，开关即时生效
        vs = self.cfg().setdefault("voice_store", dict(NEW_DEFAULTS["voice_store"]))
        vs["enabled"] = bool(self.var_voice_store.get())
        self.save_cfg()

    def _voice_open_archive(self):
        p = os.path.join(BASE_DIR, "voice_transcripts.jsonl")
        try:
            os.startfile(p if os.path.isfile(p) else BASE_DIR)
        except Exception as e:
            self._alert("语音转写存档", "打开失败：%s" % e, "warn")

    def _save_monitor(self):
        self.cfg()["monitoring_enabled"] = bool(self.var_monitor.get())
        self.save_cfg()
        threading.Thread(target=lambda: subprocess.Popen(
            [sys.executable, os.path.join(BASE_DIR, "_start_all.py"), "sync"],
            cwd=BASE_DIR, creationflags=NO_WINDOW, close_fds=True), daemon=True).start()

    def _save_night(self):
        nr = self.cfg().setdefault("night_rest", dict(NEW_DEFAULTS["night_rest"]))
        nr["enabled"] = bool(self.var_night.get())
        nr["start"] = self.cmb_start.get() or "23:00"
        nr["end"] = self.cmb_end.get() or "08:00"
        self.save_cfg()

    def _save_trigger(self):
        at = self.cfg().setdefault("ai_trigger", dict(NEW_DEFAULTS["ai_trigger"]))
        at["mode"] = self.var_trigger_mode.get()
        at["prefix"] = self.ent_prefix.get().strip() or "@AI"
        self.save_cfg()

    def _save_blocked(self):
        self.cfg()["blocked_keywords"] = split_lines(self.txt_blocked.get("1.0", "end"))
        self.save_cfg()

    def _save_reply_prefix(self):
        self.cfg()["reply_prefix"] = self.ent_reply_prefix.get()
        self.cfg()["include_prefix"] = bool(self.var_include_prefix.get())
        self.save_cfg()

    def _save_advanced(self):
        try:
            self.cfg()["reply_delay_seconds"] = float(self.ent_delay.get() or 0)
            self.cfg()["check_interval_seconds"] = float(self.ent_interval.get() or 0.5)
        except ValueError:
            self._alert("格式错误", "请输入数字", "error")
            return
        self.save_cfg()

    def _wl_add(self):
        v = self.ent_wl.get().strip()
        if not v:
            return
        wl = self.cfg().setdefault("whitelist", [])
        if v not in wl:
            wl.append(v)
            self.save_cfg()
        self.ent_wl.delete(0, "end")
        self._load_wl()
        self._contacts_render()

    def _wl_del(self):
        sel = self.lst_wl.curselection()
        if not sel:
            return
        wl = self.cfg().get("whitelist", [])
        for i in reversed(sel):
            if i < len(wl):
                del wl[i]
        self.save_cfg()
        self._load_wl()
        self._contacts_render()

    def _grp_add(self):
        name = self.ent_grp_name.get().strip()
        num = self.ent_grp_num.get().strip()
        if not name:
            return
        self.cfg().setdefault("groups", []).append(
            {"name": name, "number": num, "at_me_names": []})
        self.save_cfg()
        self.ent_grp_name.delete(0, "end")
        self.ent_grp_num.delete(0, "end")
        self._load_grp()

    def _grp_del(self):
        sel = self.lst_grp.curselection()
        if not sel:
            return
        grps = self.cfg().get("groups", [])
        for i in reversed(sel):
            if i < len(grps):
                del grps[i]
        self.save_cfg()
        self._load_grp()

    def _load_wl(self):
        self.lst_wl.delete(0, "end")
        for v in self.cfg().get("whitelist", []):
            self.lst_wl.insert("end", v)

    def _load_grp(self):
        self.lst_grp.delete(0, "end")
        for g in self.cfg().get("groups", []):
            self.lst_grp.insert("end", "%s  (%s)" % (g.get("name"), g.get("number")))

    # =================== 通道账号 ===================
    def _build_accounts_tab(self):
        f = self._new_page("accounts")
        bar = tk.Frame(f, bg=PAGE_BG)
        bar.pack(fill="x", pady=(0, 4))
        FlatButton(bar, "添加账号", self._account_add, kind="primary").pack(side="right")
        self._accounts_frame = tk.Frame(f, bg=PAGE_BG)
        self._accounts_frame.pack(fill="both", expand=True)

    def _accounts_refresh(self):
        self.accounts = scan_accounts()
        if self.cur_acct and not any(a["id"] == self.cur_acct["id"] for a in self.accounts):
            self.cur_acct = self.accounts[0] if self.accounts else None
        for w in self._accounts_frame.winfo_children():
            w.destroy()
        for plat, title in (("wechat", "微信"), ("qq", "QQ")):
            group_title(self._accounts_frame, title, first=(plat == "wechat"))
            card = Card(self._accounts_frame)
            card.pack(fill="x")
            accts = [a for a in self.accounts if a["platform"] == plat]
            if not accts:
                tk.Label(card.body, text="暂无%s账号" % title, font=_font(13),
                         fg=TXT_WEAK, bg=CARD_BG).pack(padx=16, pady=16)
            for i, a in enumerate(accts):
                if i:
                    tk.Frame(card.body, height=1, bg=BORDER).pack(fill="x")
                self._account_row(card.body, a)
        self._sync_inner()

    def _account_row(self, body, a):
        row = tk.Frame(body, bg=CARD_BG)
        row.pack(fill="x")
        row.columnconfigure(0, weight=1)
        row.rowconfigure(0, minsize=62)
        left = tk.Frame(row, bg=CARD_BG)
        left.grid(row=0, column=0, sticky="w", padx=(16, 8), pady=10)
        av = tk.Canvas(left, width=36, height=36, bg=CARD_BG, highlightthickness=0, bd=0)
        av.pack(side="left", padx=(0, 10))
        av.create_oval(0, 0, 36, 36, fill="#eef6ff", outline="#dce7f7")
        av.create_text(18, 18, text=(a["label"] or "账")[0].upper(),
                       fill="#526b92", font=_font(13, True))
        copy = tk.Frame(left, bg=CARD_BG)
        copy.pack(side="left")
        tk.Label(copy, text=a["label"], font=_font(13, True), fg=TXT_MAIN,
                 bg=CARD_BG).pack(anchor="w")
        db_dir = (a["cfg"].get("db_read") or {}).get("db_dir") or ""
        connected = bool(db_dir and os.path.isdir(db_dir))
        slot = "端口 %s · 队列 %s" % (a.get("port") or "-", a.get("prefix") or "(默认)")
        tk.Label(copy, text="%s · %s" % ("本地数据已连接" if connected else "本地数据未连接", slot),
                 font=_font(12), fg=ACCENT if connected else TXT_WEAK,
                 bg=CARD_BG).pack(anchor="w", pady=(3, 0))
        right = tk.Frame(row, bg=CARD_BG)
        right.grid(row=0, column=1, sticky="e", padx=(8, 16), pady=10)
        mon_var = tk.BooleanVar(value=bool(a["cfg"].get("monitoring_enabled", True)))
        tk.Label(right, text="监控", font=_font(12), fg=TXT_SUB,
                 bg=CARD_BG).pack(side="left", padx=(0, 6))
        ToggleSwitch(right, mon_var, bg=CARD_BG,
                     command=lambda i=a["id"], v=mon_var: self._account_toggle_monitor(i, v)
                     ).pack(side="left", padx=(0, 10))
        FlatButton(right, "查看", lambda i=a["id"]: self._switch_account(i),
                   bg=CARD_BG, height=30).pack(side="left", padx=(0, 6))
        FlatButton(right, "绑定目录", lambda p=a["path"]: self._account_bind(p),
                   bg=CARD_BG, height=30).pack(side="left", padx=(0, 6))
        FlatButton(right, "重命名", lambda p=a["path"]: self._account_rename(p),
                   bg=CARD_BG, height=30).pack(side="left", padx=(0, 6))
        if a["id"] not in PROTECTED_CFG:
            FlatButton(right, "删除", lambda p=a["path"]: self._account_delete(p),
                       kind="danger", bg=CARD_BG, height=30).pack(side="left")

    def _account_toggle_monitor(self, acct_id, var):
        a = next((x for x in self.accounts if x["id"] == acct_id), None)
        if not a:
            return
        enabled = bool(var.get())
        c = load_json(a["path"], {})
        # 启用微信账号且无头像指纹时，先绑定一个未被占用的窗口，避免抢错账号
        if enabled and a["platform"] == "wechat" and not c.get("bind_avatar_exact"):
            try:
                r = subprocess.run(
                    [sys.executable, os.path.join(BASE_DIR, "wb_bind_avatar.py"), a["id"]],
                    capture_output=True, text=True, timeout=60, creationflags=NO_WINDOW)
                if r.returncode != 0:
                    var.set(False)
                    self._alert("无法激活监控",
                                (r.stdout or r.stderr or "未找到可绑定的微信窗口").strip()[:300],
                                "error")
                    return
            except Exception as e:
                var.set(False)
                self._alert("无法激活监控", "绑定窗口失败：%s" % e, "error")
                return
        c["monitoring_enabled"] = enabled
        save_json(a["path"], c)
        self._cfg_cache.pop(a["path"], None)
        self._flash("已%s监控：%s" % ("激活" if enabled else "取消", a["label"]))
        threading.Thread(target=lambda: subprocess.Popen(
            [sys.executable, os.path.join(BASE_DIR, "_start_all.py"), "sync"],
            cwd=BASE_DIR, creationflags=NO_WINDOW, close_fds=True), daemon=True).start()
        self._accounts_refresh()

    def _account_bind(self, path):
        d = filedialog.askdirectory(title="选择本地数据目录（db_storage / nt_db）")
        if not d:
            return
        c = load_json(path, {})
        c.setdefault("db_read", {})["db_dir"] = d
        save_json(path, c)
        self._cfg_cache.pop(path, None)
        self._accounts_refresh()
        self._flash("已绑定目录")

    def _account_rename(self, path):
        c = load_json(path, {})
        name = simpledialog.askstring("重命名", "账号名称：",
                                      initialvalue=c.get("label") or "", parent=self)
        if not name:
            return
        c["label"] = name.strip()[:40]
        save_json(path, c)
        self._cfg_cache.pop(path, None)
        self._accounts_refresh()
        self._rebuild_contact_tabs()

    def _account_delete(self, path):
        b = os.path.basename(path)
        if not self._ask("删除通道账号",
                         "确认删除「%s」吗？该账号的配置文件将一并清除，且无法恢复。" % b,
                         danger=True):
            return
        os.remove(path)
        self._cfg_cache.pop(path, None)
        self._accounts_refresh()
        self._rebuild_contact_tabs()
        self.reload_all()

    def _account_add(self):
        top = tk.Toplevel(self)
        top.title("添加账号")
        top.configure(bg=PAGE_BG)
        top.geometry("420x220")
        top.transient(self)
        top.grab_set()
        tk.Label(top, text="添加账号", font=_font(14, True), fg=TXT_MAIN,
                 bg=PAGE_BG).pack(anchor="w", padx=20, pady=(18, 10))
        tk.Label(top, text="通道来源", font=_font(12), fg=TXT_ROW_SUB,
                 bg=PAGE_BG).pack(anchor="w", padx=20)
        var_plat = tk.StringVar(value="wechat")
        Segmented(top, [("微信", "wechat"), ("QQ", "qq")], var_plat,
                  bg=PAGE_BG).pack(anchor="w", padx=20, pady=(4, 10))
        tk.Label(top, text="账号名称", font=_font(12), fg=TXT_ROW_SUB,
                 bg=PAGE_BG).pack(anchor="w", padx=20)
        ent = make_entry(top)
        ent.pack(fill="x", padx=20, pady=(4, 14), ipady=6)
        ent.insert(0, "例如：售前客服")
        btns = tk.Frame(top, bg=PAGE_BG)
        btns.pack(fill="x", padx=20)
        def create():
            name = ent.get().strip()
            if not name or name == "例如：售前客服":
                return
            plat = var_plat.get()
            n = 2
            while os.path.exists(os.path.join(BASE_DIR, "%s_config_%d.json" % (plat, n))):
                n += 1
            path = os.path.join(BASE_DIR, "%s_config_%d.json" % (plat, n))
            base = load_json(WECHAT_CFG if plat == "wechat" else QQ_CFG, {})
            base["label"] = name[:40]
            base["whitelist"] = []
            base["monitoring_enabled"] = False
            base.setdefault("db_read", {})["db_dir"] = ""
            for k in ("bind_avatar_exact", "bind_avatar_hash", "bind_avatar_dhash",
                      "bind_avatar_tolerance", "bind_rect", "bridge_port", "queue_prefix"):
                base.pop(k, None)
            save_json(path, base)
            wb_accounts.assign_slots()
            top.destroy()
            self._accounts_refresh()
            self._rebuild_contact_tabs()
            self._alert("添加账号",
                        "已创建 %s（默认未监控）。\n绑定本地数据目录后，打开「监控」开关即可激活值守。"
                        % os.path.basename(path))
        FlatButton(btns, "创建", create, kind="primary", bg=PAGE_BG).pack(side="right")
        FlatButton(btns, "取消", top.destroy, bg=PAGE_BG).pack(side="right", padx=8)

    def _rebuild_contact_tabs(self):
        self.accounts = scan_accounts()
        self._contact_tabs.destroy()
        bar = self._contact_tabs.master
        self.var_contact_acct.set(self.cur_acct["id"] if self.cur_acct else "")
        self._contact_tabs = Segmented(bar, [(a["label"], a["id"]) for a in self.accounts],
                                       self.var_contact_acct,
                                       command=lambda: self._switch_account(self.var_contact_acct.get()),
                                       bg=PAGE_BG)
        self._contact_tabs.pack(side="left", before=self.ent_search)

    # =================== 外部 Agent ===================
    def _build_agent_tab(self):
        f = self._new_page("agent")
        group_title(f, "连接", first=True)
        card = Card(f)
        card.pack(fill="x")
        right = add_row(card.body, "连接状态", "尚无调用记录", first=True)
        self._agent_badge = Badge(right, "读取中", "off")
        self._agent_badge.pack(side="right")
        self._agent_last = right._subtitle
        right = add_row(card.body, "连接管理", "查看 Skill 文件，或让已连接的 Agent 重新建立连接")
        FlatButton(right, "Skill 目录", lambda: os.startfile(AGENT_DIR), bg=CARD_BG).pack(side="left")
        FlatButton(right, "刷新状态", self._agent_refresh, bg=CARD_BG).pack(side="left", padx=6)
        FlatButton(right, "撤销连接", self._agent_revoke, kind="danger", bg=CARD_BG).pack(side="left")
        right = add_row(card.body, "微信消息发送接口", "127.0.0.1:18911 · OpenAI 兼容")
        self._agent_wx_badge = Badge(right, "读取中", "off")
        self._agent_wx_badge.pack(side="right")
        right = add_row(card.body, "QQ 消息发送接口", "127.0.0.1:18912 · OpenAI 兼容")
        self._agent_qq_badge = Badge(right, "读取中", "off")
        self._agent_qq_badge.pack(side="right")
        self.var_agent_enabled = tk.BooleanVar(value=True)
        right = add_row(card.body, "开启消息发送接口", "关闭后外部 Agent 调用返回 403")
        ToggleSwitch(right, self.var_agent_enabled, command=self._agent_save).pack(side="right")

        group_title(f, "权限")
        card2 = Card(f)
        card2.pack(fill="x")
        self._agent_scope_vars = {}
        scopes = [
            ("runtime", "运行控制", "允许启动自动回复，状态查询与停止始终保留"),
            ("conversations", "会话与联系人", "读取聊天记录并维护联系人标签"),
            ("content", "分身与知识", "读取和更新 Prompt、知识库内容"),
            ("delivery", "内容投递", "创建消息发送或朋友圈发布任务"),
        ]
        for i, (key, title, desc) in enumerate(scopes):
            var = tk.BooleanVar(value=True)
            self._agent_scope_vars[key] = var
            right = add_row(card2.body, title, desc, first=(i == 0))
            ToggleSwitch(right, var, command=self._agent_save).pack(side="right")

        group_title(f, "最近调用")
        card3 = Card(f)
        card3.pack(fill="x")
        self._agent_audit = make_text(card3.body, height=7, mono=True)
        self._agent_audit.pack(fill="x", padx=10, pady=10)

    def _agent_save(self):
        access = {"enabled": bool(self.var_agent_enabled.get()),
                  "scopes": {k: bool(v.get()) for k, v in self._agent_scope_vars.items()}}
        save_json(ACCESS_FILE, access)
        self._flash("已自动保存")

    def _agent_revoke(self):
        if not self._ask("撤销连接",
                         "轮换 sessionToken？已连接的外部 Agent 需重新读取 connection.json。",
                         danger=True):
            return
        import secrets
        conn = load_json(CONN_FILE, {})
        conn["sessionToken"] = secrets.token_urlsafe(32)
        conn["generatedAt"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        os.makedirs(AGENT_DIR, exist_ok=True)
        save_json(CONN_FILE, conn)
        self._agent_refresh()
        self._flash("已撤销旧连接")

    def _agent_refresh(self):
        access = load_json(ACCESS_FILE, {"enabled": True, "scopes": {}})
        self.var_agent_enabled.set(bool(access.get("enabled", True)))
        for k, v in self._agent_scope_vars.items():
            v.set(bool((access.get("scopes") or {}).get(k, True)))
        wx = _tcp_ok("127.0.0.1", 18911)
        qq = _tcp_ok("127.0.0.1", 18912)
        self._agent_wx_badge.set("可连接" if wx else "未就绪", "ok" if wx else "off")
        self._agent_qq_badge.set("可连接" if qq else "未就绪", "ok" if qq else "off")
        lines = []
        try:
            with open(AUDIT_FILE, encoding="utf-8") as fh:
                lines = fh.read().splitlines()[-8:]
        except Exception:
            pass
        if lines:
            last = json.loads(lines[-1])
            self._agent_badge.set("可连接" if (wx or qq) else "未就绪",
                                  "ok" if (wx or qq) else "off")
            if self._agent_last:
                self._agent_last.config(text="最近调用 %s" % time.strftime(
                    "%m-%d %H:%M:%S", time.localtime(last.get("ts", 0))))
            txt = []
            for ln in lines:
                try:
                    j = json.loads(ln)
                    txt.append("%s  %s  %s  [%s]" % (
                        time.strftime("%m-%d %H:%M:%S", time.localtime(j.get("ts", 0))),
                        "成功" if j.get("ok") else "失败", j.get("op", ""), j.get("via", "")))
                except Exception:
                    continue
            self._set_text(self._agent_audit, "\n".join(txt))
        else:
            self._agent_badge.set("可连接" if (wx or qq) else "未就绪",
                                  "ok" if (wx or qq) else "off")
            self._set_text(self._agent_audit, "暂无外部调用")

    # =================== 加载 ===================
    def reload_all(self):
        self._cfg_cache.pop(self.cfg_path(), None)
        c = self.cfg()
        self.var_monitor.set(bool(c.get("monitoring_enabled", True)))
        self.var_voice_store.set(bool((c.get("voice_store") or {}).get("enabled", True)))
        nr = c.get("night_rest", {})
        self.var_night.set(bool(nr.get("enabled")))
        self.cmb_start.set(nr.get("start") or "23:00")
        self.cmb_end.set(nr.get("end") or "08:00")
        at = c.get("ai_trigger", {})
        self.var_trigger_mode.set(at.get("mode") or "all")
        self.ent_prefix.delete(0, "end")
        self.ent_prefix.insert(0, at.get("prefix") or "@AI")
        self.txt_blocked.delete("1.0", "end")
        self.txt_blocked.insert("1.0", "\n".join(c.get("blocked_keywords", [])))
        self.ent_reply_prefix.delete(0, "end")
        self.ent_reply_prefix.insert(0, c.get("reply_prefix") or "")
        self.var_include_prefix.set(bool(c.get("include_prefix")))
        self.ent_delay.delete(0, "end")
        self.ent_delay.insert(0, str(c.get("reply_delay_seconds", 0)))
        self.ent_interval.delete(0, "end")
        self.ent_interval.insert(0, str(c.get("check_interval_seconds", 0.5)))
        self._load_wl()
        self._load_grp()
        self._models_load()
        self._voice_sig = ""
        self._voice_refresh()
        self._contacts_load()
        self._refresh_status()
        self._agent_refresh()


# ---------- 托盘入口：单例窗口 ----------

_win = {"thread": None}


def open_settings():
    t = _win.get("thread")
    if t and t.is_alive():
        try:
            app = _win.get("app")
            if app:
                app.after(0, lambda: (app.deiconify(), app.lift(), app.focus_force()))
        except Exception:
            pass
        return

    def run():
        app = SettingsApp()
        _win["app"] = app
        try:
            app.mainloop()
        finally:
            _win["app"] = None

    t = threading.Thread(target=run, daemon=True)
    _win["thread"] = t
    t.start()


if __name__ == "__main__":
    open_settings()
    while _win.get("thread") and _win["thread"].is_alive():
        time.sleep(0.2)