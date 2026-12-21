# Source Generated with Decompyle++
# File: C:\Users\Administrator\.workbuddy\skills\自动微信QQ客服\scripts\uia_sessions.pyc (Python 3.12)

"""
UIA 会话列表读取（触发通道，2026-12-09 v2）
=============================================
实测结构：
- 微信 4.1.8.65（Mirra SPI 法激活 UIA，见 scripts/uia_activate.py）：
    会话列表 = ListControl ClassName='mmui::XTableView' Name='会话'
    条目 = ListItemControl，Name = '联系人\\n已置顶\\n预览...\\n时间\\n[消息免打扰]'
    消息列表 = ListControl 'mmui::RecyclerListView' Name='消息'
      条目 ChatTextItemView(文本)/ChatBubbleItemView(卡片)/ChatItemView(时间分隔)
- QQ(QQNT 9.9.37)：
    会话列表 = PaneControl Name='会话列表'（q-scroll-view recent-contact-list）
    行 = GroupControl 'recent-contact-item'（64px），行内 TextControl：
      联系人 / 时间 / 预览（无未读徽标数据，未读红点不进 Name）
    消息条目 = class 'message'（会话打开时存在）
  激活条件（2026-12-09 实测 + 2026-12-16 替换复测）：
    * Mirra SPI 法（SPI_SETSCREENREADER=1 + Narrator RunningState=1，scripts/uia_activate.py，
      2026-12-16 起替代 NVDA 常驻）：QQ 免重启即全树（主窗 483 节点/深度26/会话列表）；
      微信读屏标志只在应用启动时判定，重启实例即全新激活（99~155 节点全树），运行中实例不在线唤醒
    * 旧结论"SPI_SETSCREENREADER 单独设置无效、必须 NVDA 重启 QQ"系误判（2026-12-16 实测推翻）；
      树仍会随收托盘/隐藏塌缩（581→26 节点），恢复可见后分钟级重建
    * QQNT 裁剪了 Chromium 开关白名单，--force-renderer-accessibility 不传播到渲染进程
    * 诊断注意：数节点必须深度递归(>=30层)，浅层计数会把大树误判为 26
只做触发与轻量读取；正文/AI 上下文仍走 db_eye，发送仍走注入+差分验收。
"""
import re

try:
    import uiautomation as auto
    _UIA_OK = True
except Exception:
    _UIA_OK = False

_TIME_PAT = re.compile('^(\\d{1,2}:\\d{2}|\\d{1,2}/\\d{1,2}|\\d{4}-\\d{1,2}-\\d{1,2}|昨天|前天|星期[一二三四五六日天]|\\d{1,2}:\\d{2}:\\d{2}|昨天\\s?\\d{1,2}:\\d{2}|刚才)$')
_UNREAD_PAT = re.compile('^\\[?(\\d{1,3})\\s*条\\]?$|^【?(\\d{1,3})\\s*条新消息】?$')
_MUTE_TAG = '消息免打扰'
_PIN_TAG = '已置顶'


def _rect(ctrl):
    try:
        r = ctrl.BoundingRectangle
        return (int(r.left), int(r.top), int(r.right), int(r.bottom))
    except Exception:
        return None


def _parse_wechat_option(name):
    lines = [ ln.strip() for ln in (name or '').split('\n') if ln.strip() ]
    if not lines:
        return None
    contact = lines[0]
    if contact in ('折叠置顶聊天',) or not contact:
        return None
    muted = _MUTE_TAG in lines
    pinned = _PIN_TAG in lines
    unread = 0
    time_text = ''
    preview = []
    for ln in lines[1:]:
        if ln in (_MUTE_TAG, _PIN_TAG):
            continue
        m = _UNREAD_PAT.match(ln)
        if m:
            unread = max(unread, int(m.group(1) or m.group(2) or 0))
            continue
        if not time_text and _TIME_PAT.match(ln):
            time_text = ln
            continue
        if _TIME_PAT.match(ln):
            continue
        preview.append(ln)
    return {
        'contact': contact,
        'preview': ' '.join(preview),
        'time': time_text,
        'unread': unread,
        'muted': muted,
        'pinned': pinned }


def read_wechat_sessions(hwnd, max_items = 80):
    if not _UIA_OK:
        return []
    out = []
    try:
        win = auto.ControlFromHandle(hwnd)
        if not win or not win.Exists(0):
            return []
        lst = None
        for c, _ in auto.WalkControl(win, maxDepth = 18):
            if not c.ControlTypeName == 'ListControl':
                continue
            if not (c.Name or '') == '会话':
                continue
            lst = c
            break
        if lst is None:
            return []
        for item in lst.GetChildren():
            if item.ControlTypeName != 'ListItemControl':
                continue
            parsed = _parse_wechat_option(item.Name)
            if not parsed:
                continue
            parsed['rect'] = _rect(item)
            out.append(parsed)
        return out[:max_items]
    except Exception:
        return []


def read_wechat_chat(hwnd, max_items = 40):
    '''读取当前打开会话的可见消息（文本/卡片/分隔），顺序由旧到新。
    方向判定：行全宽不可用 x>mid，需引擎侧结合 OCR/db_eye 兜底确认方向。'''
    if not _UIA_OK:
        return []
    try:
        win = auto.ControlFromHandle(hwnd)
        if not win or not win.Exists(0):
            return []
        lst = None
        for c, _ in auto.WalkControl(win, maxDepth = 18):
            if not c.ControlTypeName == 'ListControl':
                continue
            if not c.ClassName == 'mmui::RecyclerListView':
                continue
            lst = c
            break
        if lst is None:
            return []
        items = []
        for it in lst.GetChildren():
            cls = it.ClassName or ''
            nm = (it.Name or '').strip()
            if not nm:
                continue
            kind = 'sep' if cls == 'mmui::ChatItemView' else 'text' if cls == 'mmui::ChatTextItemView' else 'bubble'
            items.append({
                'kind': kind,
                'text': nm,
                'rect': _rect(it) })
        return items[-max_items:]
    except Exception:
        return []


_QQ_SKIP = {
    '微云',
    '搜索',
    '更多',
    '消息',
    '空间',
    '频道',
    '小程序',
    '联系人',
    '腾讯文档',
    '会话列表'}


def _find_qq_container(win):
    for c, _ in auto.WalkControl(win, maxDepth = 20):
        if not (c.Name or '') == '会话列表':
            continue
        return c


def read_qq_sessions(hwnd, max_items = 80):
    if not _UIA_OK:
        return []
    out = []
    try:
        win = auto.ControlFromHandle(hwnd)
        if not win or not win.Exists(0):
            return []
        lst = _find_qq_container(win)
        if lst is None:
            return []
        texts = []
        for c, _ in auto.WalkControl(lst, maxDepth = 14):
            nm = (c.Name or '').strip()
            if not nm or nm in _QQ_SKIP:
                continue
            r = _rect(c)
            if not r or r[2] <= r[0]:
                continue
            texts.append((r[1], r[0], nm, r))
        texts.sort(key = (lambda t: (t[0], t[1])))
        rows = []
        for y, x, nm, r in texts:
            placed = False
            for row in rows:
                if not abs(row['y'] - y) < 26:
                    continue
                row['items'].append((x, y, nm, r))
                placed = True
                break
            if placed:
                continue
            rows.append({
                'y': y,
                'items': [
                    (x, y, nm, r)] })
        for row in rows:
            parsed = _parse_qq_row(row['items'])
            if not parsed:
                continue
            out.append(parsed)
        return out[:max_items]
    except Exception:
        return []


def _parse_qq_row(items):
    '''items: [(x, y, text, rect)]。联系人=首条非时间文本，时间=时间样式，预览=其余。'''
    contact = None
    time_text = ''
    preview = []
    contact_rect = None
    for x, y, nm, r in items:
        if not time_text and _TIME_PAT.match(nm):
            time_text = nm
            continue
        if contact is None:
            contact = nm
            contact_rect = r
            continue
        preview.append(nm)
    if not contact:
        return None
    if contact in _QQ_SKIP:
        return None
    return {
        'contact': contact,
        'preview': ' '.join(preview),
        'time': time_text,
        'unread': 0,
        'muted': False,
        'pinned': False,
        'rect': contact_rect }


def read_qq_chat(hwnd, max_items = 40):
    """QQ 当前打开会话的消息条目（class='message'）。"""
    if not _UIA_OK:
        return []
    try:
        win = auto.ControlFromHandle(hwnd)
        if not win or not win.Exists(0):
            return []
        items = []
        for c, _ in auto.WalkControl(win, maxDepth = 24):
            cn = c.ClassName or ''
            nm = (c.Name or '').strip()
            if not cn == 'message':
                continue
            if not nm:
                continue
            items.append({
                'kind': 'msg',
                'text': nm,
                'cls': cn,
                'rect': _rect(c) })
        return items[-max_items:]
    except Exception:
        return []


def read_sessions(platform, hwnd):
    if platform == 'qq':
        return read_qq_sessions(hwnd)
    return read_wechat_sessions(hwnd)


def read_chat(platform, hwnd):
    if platform == 'qq':
        return read_qq_chat(hwnd)
    return read_wechat_chat(hwnd)


def detect_new(platform, hwnd, prev_map, whitelist_fn):
    '''对比快照返回白名单内的新消息会话。prev_map: {contact: (preview, unread)}。
    首次出现只建基线不报。返回 (hits, sessions)。'''
    sessions = read_sessions(platform, hwnd)
    hits = []
    seen = set()
    for s in sessions:
        contact = s['contact']
        seen.add(contact)
        if not whitelist_fn(contact):
            continue
        key = (s['preview'], s['unread'])
        old = prev_map.get(contact)
        prev_map[contact] = key
        if old is None:
            continue
        if not (key[0] != old[0] or key[1] > old[1]):
            continue
        hits.append(s)
    for c in list(prev_map.keys()):
        if c not in seen:
            del prev_map[c]
    return (hits, sessions)
