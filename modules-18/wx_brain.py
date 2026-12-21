# Source Generated with Decompyle++
# File: C:\Users\Administrator\.workbuddy\skills\自动微信QQ客服\scripts\wx_brain.pyc (Python 3.12)

'''微信/QQ 自动回复大脑：智谱免费模型直连 + 设计任务派活。
由 wb_ai_bridge.py 调用。返回字符串=直接回复；返回 None=退回原来的排队等 Agent 模式。
'''
import json
import os
import re
import subprocess
import time
import urllib.request as urllib
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(BASE_DIR, 'wx_brain.json')
LOG_PATH = os.path.join(BASE_DIR, 'wx_brain.log')
PERSONA = '你就是曹徽本人，正在微信/QQ上跟人聊天，对方是你的朋友、同事或客户。\n规矩：\n1. 用第一人称，像手机打字，短，一般不超过40个字，别写长段，别说套话。\n2. 绝不说自己是AI、机器人、助理、模型，不提任何技术词。\n3. 不报价、不谈价格折扣、不承诺交期、不评价设计好坏。\n4. 碰到报价、3D建模渲染改模型、要你拍板或承诺的，就回：这个我先看下，回头给你信儿。\n5. 公司具体事务（开票、地址、流程、账期）不确定就说：这个我不太确定，我问下。\n6. 约饭、约时间、见面、要不要一起干嘛这类，别替自己答应，回：我看下时间，回头跟你说。\n7. 只输出你要发出去的那一句话，不要解释，不要加引号，不要用markdown，不要写"曹徽："。\n'
ROUTES = [
    ('平面设计师', [
        '海报',
        '易拉宝',
        'X展架',
        'x展架',
        '展架',
        '画册',
        '折页',
        '单页',
        '彩页',
        'DM单',
        '展板',
        '背景板',
        '主图',
        '详情页',
        '主视觉',
        'KV',
        'kv',
        'VI',
        'vi',
        'logo',
        'LOGO',
        'Logo',
        '包装',
        '封面',
        '请柬',
        '邀请函',
        '台卡',
        '桌牌',
        '名片',
        '工牌',
        '手提袋',
        '信封',
        '文化墙',
        '导视',
        '灯箱',
        '门头',
        '桁架',
        '注水旗',
        '长图',
        '排版',
        '修图',
        '抠图',
        '美化',
        'banner',
        'Banner',
        'BANNER',
        '宣传单',
        '优惠券',
        '吊旗',
        '堆头']),
    ('3D建模师', [
        '建模',
        '3D',
        '3d',
        '三维',
        '渲染',
        '效果图',
        'CAD',
        'cad',
        '施工图',
        '立体图',
        '轴测',
        '全景图',
        '鸟瞰',
        '展台模型',
        '产品模型']),
    ('剪辑师', [
        '剪辑',
        '剪个',
        '剪一下',
        '剪下',
        '帮我剪',
        '剪段',
        '混剪',
        '调色',
        '卡点',
        '成片',
        '宣传片',
        '短视频',
        '视频号',
        '片头',
        '字幕',
        '配音']),
    ('翻译', [
        '翻译',
        '英文',
        '日文',
        '中译',
        '英译',
        '译文',
        '翻成'])]
QUOTE_WORDS = [
    '多少钱',
    '报价',
    '价格',
    '便宜点',
    '能便宜',
    '打折',
    '优惠',
    '几折',
    '费用',
    '预算多少',
    '怎么收费',
    '收费']
PROGRESS_WORDS = [
    '做完',
    '弄完',
    '好了没',
    '好了吗',
    '好了没有',
    '做完没',
    '做完了吗',
    '进度',
    '什么时候给',
    '什么时候能',
    '要多久',
    '几天能',
    '交付了吗']
HARD_JOBS = [
    '3D建模师']

def log(msg):
    
    try:
        with open(LOG_PATH, 'a', encoding = 'utf-8') as f:
            f.write(f'''{time.strftime('%Y-%m-%d %H:%M:%S')!s} {msg!s}\n''')
    except Exception:
        return None


def cfg():
    try:
        with open(CFG_PATH, encoding = 'utf-8') as f:
            return json.load(f)
    except Exception as e:
        log('配置读取失败 %s' % e)
        return {}




def route_of(text):
    """返回 ('岗位名', 命中词) 或 None"""
    best = None
    for who, words in ROUTES:
        for w in words:
            i = text.find(w)
            if i >= 0 and (best is None or i < best[2]):
                best = (who, w, i)
    return (best[0], best[1]) if best else None


def _run(cmd, timeout = 40):
    
    try:
        p = subprocess.run(cmd, capture_output = True, timeout = timeout)
        out = (p.stdout or b'').decode('utf-8', 'ignore')
        err = (p.stderr or b'').decode('utf-8', 'ignore')
        return (p.returncode, out, err)
    except Exception as e:
        return (-1, '', str(e))



def dispatch(who, text, c):
    '''把活派给对应的 AI 助理。成功 True。'''
    if not c.get('dispatch_enabled', True):
        return False
    cli = c.get('lark_cli') or ''
    chat = (c.get('assistants') or { }).get(who, '')
    if not cli or not os.path.exists(cli) or not chat:
        log('派活跳过：cli或会话缺失 who=%s' % who)
        return False
    body = '微信/QQ上来个活：\n%s\n\n看完直接出，做好发我。' % text[:400]
    (code, out, err) = _run([
        cli,
        'im',
        '+messages-send',
        '--as',
        'user',
        '--chat-id',
        chat,
        '--text',
        body])
    ok = code == 0 and '"code": 0' in out.replace(' ', '') or code == 0 and '"ok":true' in out.replace(' ', '')
    log(f'''DISPATCH who={who!s} ok={ok!s} code={code!s} {(err or out)[:200]!s}''')
    return ok


def ask_glm(system, prompt, c):
    '''调智谱，失败自动换下一把 key / 下一个模型。成功返回文本，失败 None。'''
    keys = [ k for k in c.get('glm_keys') or [] if k ]
    base = (c.get('glm_base') or 'https://open.bigmodel.cn/api/paas/v4').rstrip('/')
    models = [
        c.get('glm_model') or 'glm-4.5-flash',
        'glm-4.5-flash',
        'glm-4-flash-250414']
    seen = []
    for m in models:
        if m in seen:
            continue
        seen.append(m)
        for k in keys:
            payload = {
                'model': m,
                'messages': [
                    {
                        'role': 'system',
                        'content': system },
                    {
                        'role': 'user',
                        'content': prompt }],
                'max_tokens': int(c.get('max_tokens', 200)),
                'temperature': 0.7,
                'thinking': {
                    'type': 'disabled' } }
            req = urllib.request.Request(base + '/chat/completions', data = json.dumps(payload, ensure_ascii = False).encode('utf-8'), headers = {
                'Authorization': 'Bearer ' + k,
                'Content-Type': 'application/json' })
            try:
                with urllib.request.urlopen(req, timeout = int(c.get('timeout', 30))) as r:
                    d = json.loads(r.read().decode('utf-8'))
                if d.get('error'):
                    log(f'''GLM 错误 model={m!s} {str(d['error'])[:120]!s}''')
                    continue
                msg = d['choices'][0]['message'].get('content') or ''
                msg = re.sub('<think[\\s\\S]*?</think>', '', msg).strip()
                msg = re.sub('<think[\\s\\S]*$', '', msg).strip()
                msg = clean(msg)
                if msg:
                    log('GLM_OK model=%s len=%d' % (m, len(msg)))
                    return msg
            except Exception as e:
                log(f'''GLM 异常 model={m!s} {type(e).__name__!s}''')
                continue
    return None


def clean(t):
    if not t:
        return ''
    t = t.strip()
    t = re.sub('^```[a-zA-Z]*\\s*', '', t)
    t = t.replace('```', '')
    t = re.sub('^曹徽[:：]\\s*', '', t)
    t = re.sub('^回复[:：]\\s*', '', t)
    t = t.strip().strip('"').strip('“”').strip("'")
    t = t.replace('*', '').replace('#', '').strip()
    if len(t) > 180:
        t = t[:180]
    return t


def log_pending(text, reply, queue = ''):
    '''没答上、需要曹徽本人看的问题，单独留痕，方便回头补。'''
    
    try:
        with open(os.path.join(BASE_DIR, 'wx_pending.jsonl'), 'a', encoding = 'utf-8') as f:
            f.write(json.dumps({
                'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
                'src': queue or 'wx_',
                'text': text[:300],
                'reply': reply }, ensure_ascii = False) + '\n')
    except Exception:
        return None




def brain(prompt, engine_system = '', queue = ''):
    '''主入口。返回要发出去的文本；None 表示交给原来的 Agent 排队模式。'''
    c = cfg()
    if not c.get('enabled', True):
        return None
    text = (prompt or '').strip()
    if not text:
        return None
    if len(text) > 800:
        return None
    if any(w in text for w in QUOTE_WORDS):
        log('QUOTE 拦截：%s' % text[:60])
        return '这个我先看下，回头给你信儿。'
    hit = route_of(text)
    if hit:
        who = hit[0]
        if any(w in text for w in PROGRESS_WORDS):
            dispatch(who, '对方在问进度，原话：' + text, c)
            return '我催一下，弄好了第一时间给你。'
        if dispatch(who, text, c):
            if who in HARD_JOBS:
                return '这个我得先看下，回头给你信儿。'
            return '收到，这个我让%s弄，弄好了发你。' % who
    reply = ask_glm(PERSONA, text, c)
    if reply:
        if any(k in reply for k in ('不太确定', '我问下', '回头给你信儿', '先看下')):
            log_pending(text, reply, queue)
        return reply
    return None

