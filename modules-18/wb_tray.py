# Source Generated with Decompyle++
# File: C:\Users\Administrator\.workbuddy\skills\自动微信QQ客服\scripts\wb_tray.pyc (Python 3.12)

'''
微信/QQ 自动客服 · 托盘常驻机器人（右下角小图标）

它做什么：
  1. 看门狗：盯着 5 个组件（微信引擎 / 微信桥接 / 转发器 / QQ引擎 / QQ桥接），谁挂了自动拉起来
  2. 消息提醒：盯着两个消息队列（ai_request.json / qq_ai_request.json），一有客户新消息立刻弹气泡
  3. 自动回复：lark_app.json 里配好 agent_id 后，自动问飞书智能体要回复并写回 ai_response.json
     （没配 agent_id 时只弹气泡，回复仍由人在飞书群里发【回复】）
  4. 右键菜单：启动全部 / 停止全部 / 打开日志目录 / 退出

启动（不弹黑框）：
  .venv312\\Scripts\\pythonw.exe scripts\\wb_tray.py
'''
import json
import os
import subprocess
import sys
import threading
import time
import psutil
import pystray
import requests
from PIL import Image, ImageDraw
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
if PY.lower().endswith('pythonw.exe'):
    _alt = PY[:-len('pythonw.exe')] + 'python.exe'
    if os.path.exists(_alt):
        PY = _alt
NO_WINDOW = 134217728
FLAGS = subprocess.CREATE_NEW_PROCESS_GROUP | NO_WINDOW
LOG_PATH = os.path.join(BASE_DIR, 'tray_run.log')
LARK_APP = os.path.join(BASE_DIR, 'lark_app.json')
QUEUES = [
    ('', '微信'),
    ('qq_', 'QQ')]
COMPONENTS = [
    ('微信引擎', 'wechat_ai_bot.py', None, 'work'),
    ('微信桥接', 'wb_ai_bridge.py', '18911', 'work'),
    ('转发器', 'wx_wake_forwarder.py', None, 'work'),
    ('QQ引擎', 'qq_ai_bot.py', None, 'qq'),
    ('QQ桥接', 'wb_ai_bridge.py', '18912', 'qq')]
REQ_MAX_AGE = 500
EXTRA_RULES = '\n【必须遵守的三条铁律】\n1. 不承诺任何交付时间、不报价、不答应高难度设计（3D建模、渲染、改模型效果图）。遇到这类请求，只说“我这边先看下情况，回头给你信儿”。\n2. 不确定的信息（尺寸、用途、素材、文案）要问清楚，不要瞎编。\n3. 只输出要发给客户的那一句话，不要加解释、前缀、引号或任何装饰。'
AUTH_FILE = os.path.join(BASE_DIR, 'wake_auth_state.json')
AUTH_CHECK_SECONDS = 60
AUTH_STALE_SECONDS = 900
AUTH_RESTART_COOLDOWN = 900
AUTH_NOTIFY_COOLDOWN = 1800
state = {
    'missing': [],
    'msg': '启动中…',
    'ai_ready': False,
    'last_seen': { },
    'auth': 'unknown',
    'auth_msg': '' }
_lock = threading.Lock()

def log(msg):
    line = time.strftime('%H:%M:%S ') + str(msg)
    try:
        with open(LOG_PATH, 'a', encoding = 'utf-8', errors = 'replace') as f:
            f.write(line + '\n')
    except Exception:
        return None


def running_labels():
    found = set()
    try:
        for p in psutil.process_iter([
            'name',
            'cmdline']):
            try:
                if (p.info.get('name') or '').lower() not in ('python.exe', 'pythonw.exe'):
                    continue
                cmd = ' '.join(p.info.get('cmdline') or [])
            except Exception:
                continue
            for label, script, extra, _ in COMPONENTS:
                if script in cmd and (extra is None or extra in cmd):
                    found.add(label)
    except Exception as e:
        log('扫描进程失败: %s' % e)
    return found









def run_starter(mode):
    try:
        subprocess.Popen([
            PY,
            os.path.join(BASE_DIR, '_start_all.py'),
            mode], cwd = BASE_DIR, creationflags = FLAGS, close_fds = True)
        log('已请求启动：%s' % mode)
        return None
    except Exception as e:
        log(f'''启动失败 {mode!s}: {e!s}''')



def stop_all():
    try:
        subprocess.Popen([
            PY,
            os.path.join(BASE_DIR, '_start_all.py'),
            'stop'], cwd = BASE_DIR, creationflags = FLAGS, close_fds = True)
        log('已请求停止全部')
        return None
    except Exception as e:
        log('停止失败: %s' % e)



def read_auth_state():
    '''读转发器写的飞书授权状态；读不到返回 None。'''
    
    try:
        with open(AUTH_FILE, encoding = 'utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except Exception:
        return None




def restart_forwarder():
    '''结束转发器进程，再让 _start_all.py 补起来（桥接/引擎已在跑会被跳过）。'''
    killed = 0
    try:
        for p in psutil.process_iter([
            'name',
            'cmdline']):
            try:
                cmd = ' '.join(p.info.get('cmdline') or [])
            except Exception:
                continue
            if 'wx_wake_forwarder.py' in cmd:
                try:
                    p.kill()
                    killed += 1
                except Exception:
                    continue
    except Exception as e:
        log('重启转发器：扫描进程失败 %s' % e)
    time.sleep(0.5)
    try:
        for p in psutil.process_iter([
            'cmdline']):
            try:
                cmd = ' '.join(p.info.get('cmdline') or [])
            except Exception:
                continue
            if 'wx_wake_forwarder.py' in cmd:
                try:
                    p.kill()
                    killed += 1
                except Exception:
                    continue
    except Exception:
        pass
    log('重启转发器：已结束 %d 个进程，正在重新启动' % killed)
    time.sleep(1)
    run_starter('work')
    return None
















def auth_patrol_loop(icon_holder):
    '''巡查飞书授权：转发器报「授权失效」→ 自动重启一次；还不行就图标变黄 + 弹气泡。'''
    last_restart = 0
    last_notify = 0
    while True:
        try:
            d = read_auth_state()
            now = time.time()
            bad = False
            msg = ''
            if d:
                age = now - float(d.get('ts') or 0)
                if d.get('auth_error') and age <= AUTH_STALE_SECONDS:
                    bad = True
                    msg = '飞书授权过期（%s）' % (d.get('at') or '')
                elif not d.get('ok') and age <= AUTH_STALE_SECONDS:
                    msg = '飞书接口报错（非授权问题）'
            with _lock:
                state['auth'] = 'bad' if bad else ('ok' if d else 'unknown')
                state['auth_msg'] = msg
            if bad:
                if now - last_restart >= AUTH_RESTART_COOLDOWN:
                    last_restart = now
                    log('授权巡查：发现飞书授权失效，自动重启转发器')
                    restart_forwarder()
                elif now - last_notify >= AUTH_NOTIFY_COOLDOWN:
                    last_notify = now
                    log('授权巡查：重启后授权仍然失效，弹气泡提醒')
                    try:
                        icon_holder[0].notify('飞书授权过期了', '自动回复已暂停。右键图标可重启转发器；还不行就要重新授权。')
                    except Exception:
                        pass
        except Exception as e:
            log('授权巡查异常: %s' % e)
        time.sleep(AUTH_CHECK_SECONDS)





def watchdog_loop():
    missing_since = { }
    while True:
        try:
            found = running_labels()
            now = time.time()
            missing = [ c[0] for c in COMPONENTS if c[0] not in found ]
            for label in missing:
                missing_since.setdefault(label, now)
            for label in list(missing_since):
                if label not in missing:
                    missing_since.pop(label, None)
            modes = set()
            for label, t0 in missing_since.items():
                if now - t0 >= 20:
                    for c in COMPONENTS:
                        if c[0] == label:
                            modes.add(c[3])
            if modes:
                for mode in sorted(modes):
                    run_starter(mode)
                missing_since.clear()
                time.sleep(10)
            with _lock:
                state['missing'] = missing
                state['msg'] = '运行正常' if not missing else '缺：' + '、'.join(missing)
        except Exception as e:
            log('看门狗异常: %s' % e)
        time.sleep(5)








_token = {
    'val': None,
    'exp': 0 }

def lark_cfg():
    try:
        with open(LARK_APP, encoding = 'utf-8') as f:
            return json.load(f)
    except Exception:
        return {}




def tenant_token(cfg):
    if _token['val'] and time.time() < _token['exp']:
        return _token['val']
    r = requests.post('https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal', json = {
        'app_id': cfg.get('app_id'),
        'app_secret': cfg.get('app_secret') }, timeout = 20)
    j = r.json()
    if j.get('code') != 0:
        raise RuntimeError('取令牌失败: %s' % j.get('msg'))
    _token['val'] = j['tenant_access_token']
    _token['exp'] = time.time() + max(60, int(j.get('expire', 7200)) - 300)
    return _token['val']


def _extract_reply(data):
    '''从对话结果里挖回复文本（字段名以实际返回为准，挖不到返回 None）'''
    if not isinstance(data, dict):
        return None
    for key in ('reply', 'content', 'text', 'answer'):
        v = data.get(key)
        if not isinstance(v, str):
            continue
        if not v.strip():
            continue
        return v.strip()
    msgs = data.get('messages') or data.get('agent_chat_messages') or []
    if isinstance(msgs, list):
        for m in reversed(msgs):
            if not isinstance(m, dict):
                continue
            sender = m.get('sender') or { }
            stype = str(sender.get('sender_type') or m.get('sender_type') or '').upper()
            if stype and stype != 'ASSISTANT':
                continue
            c = m.get('content')
            if isinstance(c, str) and c.strip():
                return c.strip()
            if not isinstance(c, dict):
                continue
            t = c.get('text') or c.get('content')
            if not isinstance(t, str):
                continue
            if not t.strip():
                continue
            return t.strip()
    return None


def ask_agent(req):
    '''问飞书智能体要一句回复。失败返回 None（上层继续走人工回复）。'''
    cfg = lark_cfg()
    agent_id = (cfg.get('agent_id') or '').strip()
    if not agent_id:
        return None
    system = (req.get('system') or '') + EXTRA_RULES
    prompt = req.get('prompt') or ''
    full = f'''{system!s}\n\n【客户发来的消息】\n{prompt!s}'''
    
    try:
        tok = tenant_token(cfg)
        base = 'https://open.feishu.cn/open-apis/aily/v1/agents/%s' % agent_id
        r = requests.post(base + '/chats', headers = {
            'Authorization': 'Bearer ' + tok }, json = {
            'user_message': {
                'content': full },
            'stream': False }, timeout = 30)
        j = r.json()
        if j.get('code') != 0:
            log(f'''智能体发起失败 code={j.get('code')!s} msg={j.get('msg')!s}''')
            return None
        chat_id = (j.get('data') or { }).get('agent_chat_id')
        if not chat_id:
            log('智能体没返回 agent_chat_id：%s' % json.dumps(j, ensure_ascii = False)[:300])
            return None
        for i in range(45):
            time.sleep(2)
            g = requests.get(base + '/chats/' + chat_id, headers = {
                'Authorization': 'Bearer ' + tok }, timeout = 20)
            gj = g.json()
            if gj.get('code') != 0:
                log(f'''智能体轮询失败 code={gj.get('code')!s} msg={gj.get('msg')!s}''')
                return None
            data = gj.get('data') or { }
            reply = _extract_reply(data)
            if reply:
                return reply
            status = str(data.get('status') or '').upper()
            if status in ('FAILED', 'ERROR', 'CANCELLED'):
                log('智能体运行失败：%s' % json.dumps(data, ensure_ascii = False)[:300])
                return None
        log('智能体 90 秒没出回复：%s' % json.dumps(data, ensure_ascii = False)[:400])
        return None
    except Exception as e:
        log('问智能体异常: %s' % e)
        return None








def read_request(prefix):
    p = os.path.join(BASE_DIR, prefix + 'ai_request.json')
    if not os.path.exists(p):
        return None
    
    try:
        with open(p, encoding = 'utf-8') as f:
            return json.load(f)
    except Exception:
        return None




def write_response(prefix, req_id, reply):
    p = os.path.join(BASE_DIR, prefix + 'ai_response.json')
    tmp = p + '.tmp'
    with open(tmp, 'w', encoding = 'utf-8') as f:
        json.dump({
            'id': req_id,
            'reply': reply }, f, ensure_ascii = False)
    os.replace(tmp, p)
    log('已写回复 id=%s len=%d' % (req_id[:8], len(reply)))


def queue_loop(icon_holder):
    while True:
        try:
            for prefix, label in QUEUES:
                req = read_request(prefix)
                if not req:
                    continue
                rid = str(req.get('id') or '')
                if not rid or state['last_seen'].get(prefix) == rid:
                    continue
                state['last_seen'][prefix] = rid
                age = time.time() - float(req.get('ts') or 0)
                if age > REQ_MAX_AGE:
                    log('跳过太老的请求 [%s] id=%s 已过 %d 秒' % (label, rid[:8], age))
                    continue
                log(f'''新消息 [{label!s}] id={rid[:8]!s} 内容={(req.get('prompt') or '')[:40]!s}''')
                try:
                    icon_holder[0].notify('%s 有新消息' % label, (req.get('prompt') or '')[:120])
                except Exception:
                    pass
                reply = ask_agent(req)
                if not reply:
                    continue
                write_response(prefix, rid, reply)
                try:
                    icon_holder[0].notify('已自动回复', reply[:120])
                except Exception:
                    pass
        except Exception as e:
            log('队列监视异常: %s' % e)
        time.sleep(1)










def make_icon(color):
    img = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((6, 6, 58, 58), fill = color)
    d.text((22, 20), 'AI', fill = (255, 255, 255))
    return img


def build_menu(icon_holder):
    
    def on_start(icon, item):
        threading.Thread(target = (lambda : (run_starter('work'), time.sleep(2), run_starter('qq'))), daemon = True).start()

    
    def on_restart_fwd(icon, item):
        threading.Thread(target = restart_forwarder, daemon = True).start()

    
    def on_stop(icon, item):
        threading.Thread(target = stop_all, daemon = True).start()

    
    def on_log(icon, item):
        
        try:
            os.startfile(BASE_DIR)
            return None
        except Exception:
            return None


    
    def on_quit(icon, item):
        log('托盘退出')
        icon.stop()

    return pystray.Menu(pystray.MenuItem('启动全部（微信+QQ）', on_start), pystray.MenuItem('重启转发器', on_restart_fwd), pystray.MenuItem('停止全部', on_stop), pystray.MenuItem('打开日志目录', on_log), pystray.Menu.SEPARATOR, pystray.MenuItem('退出托盘', on_quit))


def main():
    cfg = lark_cfg()
    with _lock:
        state['ai_ready'] = bool((cfg.get('agent_id') or '').strip())
    log('托盘启动；智能体自动回复：%s' % ('已配置' if state['ai_ready'] else '未配置（只提醒，等人工回复）'))
    icon_holder = [
        None]
    icon = pystray.Icon('wb_auto_reply', make_icon((46, 160, 67)), '微信/QQ 自动客服', build_menu(icon_holder))
    icon_holder[0] = icon
    threading.Thread(target = watchdog_loop, daemon = True).start()
    threading.Thread(target = auth_patrol_loop, args = (icon_holder,), daemon = True).start()
    threading.Thread(target = queue_loop, args = (icon_holder,), daemon = True).start()
    
    def refresh():
        while True:
            try:
                with _lock:
                    missing = state['missing']
                    ai = '智能体已接' if state['ai_ready'] else '智能体未接'
                    auth = state['auth']
                    auth_msg = state['auth_msg']
                if missing:
                    icon.icon = make_icon((220, 68, 55))
                elif auth == 'bad':
                    icon.icon = make_icon((240, 170, 30))
                else:
                    icon.icon = make_icon((46, 160, 67))
                auth_txt = {
                    'ok': '飞书授权正常',
                    'bad': '飞书授权过期',
                    'unknown': '飞书授权未检测' }.get(auth, '')
                title = f'''微信/QQ 自动客服｜{state['msg']!s}｜{auth_txt!s}｜{ai!s}'''
                if auth_msg:
                    title += '｜' + auth_msg
                icon.title = title
            except Exception:
                pass
            time.sleep(5)



    threading.Thread(target = refresh, daemon = True).start()
    icon.run()

if __name__ == '__main__':
    main()
