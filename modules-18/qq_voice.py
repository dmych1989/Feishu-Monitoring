# Source Generated with Decompyle++
# File: C:\Users\Administrator\.workbuddy\skills\自动微信QQ客服\scripts\qq_voice.pyc (Python 3.12)

'''QQ 语音转文字（自动点 QQ 自带的「转文字」+ 读屏识别文字）。

为什么这么做：
  · QQ 语音的音频只有「点开听」才下载到本机，聊天记录库里只有时长和文件名；
  · QQ 自带「转文字」，点一下几秒就出文字，但转写结果不写回聊天记录库；
  · 所以：引擎发现对方发来语音 → 打开会话 → 点气泡旁的「转文字」→ 等文字出现
    → OCR 读出来 → 交给 AI 回。全程不碰音频文件、不需要额外装语音识别模型。

对外只暴露一个函数：
    texts = transcribe(engine, hwnd, img, layout, max_voices=2, wait_seconds=12,
                       log=None, expect_n=None)
返回按「旧→新」排好的文字列表；拿不到就返回 []。
'''
import difflib
import re
import time
BTN_WORDS = ('转文字', '转文本', '语音转文字')
SYS_HINT = ('对方已成功接收', '已发送', '已撤回', '你撤回了一条消息', '以上是打招呼的内容', '转文字失败', '转写失败', '识别失败', '未识别到', '暂无转写', '无法识别')
_DUR_RE = re.compile('^\\d{1,3}\\s*["\\\'”″’]$')
_TIME_RE = re.compile('^\\d{4}[-/]\\d{1,2}[-/]\\d{1,2}|^\\d{1,2}-\\d{1,2}\\s+\\d{1,2}:\\d{2}|^\\d{1,2}:\\d{2}')
_SIZE_RE = re.compile('^[\\d.]+\\s*(MB|KB|GB)$')
_EDGE = '[\\[\\]【】〔〕()（）<>《》"\\\'“”‘’\\s]'

def clean_text(s):
    '''OCR 常把转写框的圆角读成方括号/引号，去掉首尾这些字符。'''
    s = (s or '').strip()
    s = re.sub('^' + _EDGE + '+', '', s)
    s = re.sub(_EDGE + '+$', '', s)
    return s.strip()


def _items(res):
    '''把 OCR 结果统一成 [{x1,y1,x2,y2,cx,cy,text,score}]。'''
    out = []
    for b, txt, sc in res or []:
        try:
            xs = [ p[0] for p in b ]
            ys = [ p[1] for p in b ]
        except Exception:
            continue
        t = clean_text(txt)
        out.append({
            'x1': min(xs),
            'y1': min(ys),
            'x2': max(xs),
            'y2': max(ys),
            'cx': (min(xs) + max(xs)) / 2.0,
            'cy': (min(ys) + max(ys)) / 2.0,
            'text': t,
            'score': float(sc) })
    return out


def find_buttons(items):
    '''聊天区里所有「转文字」按钮，按 y 从上到下（旧→新）。'''
    out = [it for it in items if it['text'] and any(w in it['text'] for w in BTN_WORDS) and len(it['text']) <= 8]
    out.sort(key = (lambda i: i['cy']))
    return out


def _is_noise(it):
    t = it['text']
    if not t:
        return True
    if any((w in t for w in BTN_WORDS)) or any((w in t for w in SYS_HINT)):
        return True
    if _DUR_RE.match(t) or _TIME_RE.match(t) or _SIZE_RE.match(t):
        return True
    return False


def _already_seen(t, seen_texts):
    '''点击前画面里已经有这段文字（OCR 每次识别略有出入，所以用相似度比）。'''
    if t in seen_texts:
        return True
    for b in seen_texts:
        if not len(t) >= 4:
            continue
        if not len(b) >= 4:
            continue
        try:
            if difflib.SequenceMatcher(None, t, b).ratio() >= 0.85:
                return True
        except Exception:
            continue
    return False


def _merge_lines(cands):
    '''转写文字太长会折成两行：把上下相邻、左边对齐的拼成一条。'''
    cands = sorted(cands, key = (lambda i: i['cy']))
    merged = []
    for it in cands:
        if merged and abs(it['y1'] - merged[-1]['y2']) <= 26 and abs(it['x1'] - merged[-1]['x1']) <= 60:
            merged[-1] = dict(merged[-1])
            merged[-1]['text'] = merged[-1]['text'] + it['text']
            merged[-1]['y2'] = it['y2']
            continue
        merged.append(dict(it))
    return [ m['text'] for m in merged if m['text'] ]


def transcribe(engine, hwnd, img, layout, max_voices=2, wait_seconds=12, log=None, expect_n=None):
    '''点「转文字」→ 等转写出现 → OCR 读出文字。返回 [文字...]（旧→新），拿不到返回 []。

    expect_n：这次一共有几条语音待转。读到的比它少时会再扫一轮
    （有些语音的「转文字」按钮要点完前一条才出现）。
    '''
    log = log or (lambda *a, **k: None)
    rois = engine.get_wechat_roi_boxes(layout)
    chat_box = rois['chat']
    left_limit = layout['chat_start_x'] + 0.62 * (layout['total_w_px'] - layout['chat_start_x'])
    first = _items(engine.ocr_crop_roi(img, chat_box, max_w = 1000))
    seen = { it['text'] for it in first if it['text'] }
    clicked = []
    got = []
    rounds = 2 if (expect_n or 0) > 1 else 1
    for rnd in range(rounds):
        if rnd == 0:
            items = first
        else:
            (img_r, _r, _s) = engine.grab_wechat_window(hwnd)
            if not img_r:
                break
            items = _items(engine.ocr_crop_roi(img_r, chat_box, max_w = 1000))
            seen.update((it['text'] for it in items if it['text']))
        btns = [b for b in find_buttons(items) if not any(abs(b['cx'] - c[0]) < 20 and abs(b['cy'] - c[1]) < 20 for c in clicked)]
        if not btns:
            if rnd == 0:
                log('🎙️ [语音转文字] 聊天区没有「转文字」按钮（语音可能已转写过，或气泡不在当前屏幕）')
            break
        pick = btns[-max(1, int(max_voices) - len(clicked)):]
        log(f'''🎙️ [语音转文字] 第 {rnd + 1} 轮：找到 {len(btns)} 个按钮，点 {len(pick)} 个''')
        for it in pick:
            engine.post_click_client_point(hwnd, int(it['cx']), int(it['cy']))
            clicked.append((it['cx'], it['cy']))
            time.sleep(1.0)
        want = len(pick)
        new_texts = []
        seen_n = 0
        last_new = time.time()
        deadline = time.time() + max(4, int(wait_seconds))
        while time.time() < deadline:
            time.sleep(1.2)
            (img2, _rect, _sc) = engine.grab_wechat_window(hwnd)
            if not img2:
                continue
            after = _items(engine.ocr_crop_roi(img2, chat_box, max_w = 1000))
            cands = [it for it in after if it['text'] and not _already_seen(it['text'], seen) and not _is_noise(it) and it['x1'] <= left_limit and any(abs(it['cy'] - b['cy']) <= 220 for b in pick)]
            texts = _merge_lines(cands)
            if len(texts) > seen_n:
                seen_n = len(texts)
                last_new = time.time()
            if len(texts) >= want:
                new_texts = texts[-want:]
                break
            elif texts and time.time() - last_new > 4.0:
                new_texts = texts[-want:]
                break
        if new_texts:
            got.extend(new_texts)
            seen.update(new_texts)
        if not expect_n:
            continue
        if len(got) >= expect_n:
            break
    if got:
        log('🎙️ [语音转文字] 读到语音内容：' + ' / '.join(got))
        return got
    log('🎙️ [语音转文字] 点了「转文字」但没读到新文字（转写失败或还没出来）')
    return got
