# Source Generated with Decompyle++
# File: C:\Users\Administrator\.workbuddy\skills\自动微信QQ客服\scripts\wx_wake_forwarder.pyc (Python 3.12)

'''
消息转发器（内置于技能）：把引擎的 AI 请求转发到飞书调度群，叫醒上层 Agent（豆包），
再把 Agent 的回复写回 ai_response.json，形成闭环。

链路：
  引擎 → wb_ai_bridge.py 写 ai_request.json → 本程序发现新 id
  → 发飞书消息【微信待回】到调度群 → 飞书事件任务触发 Agent
  → Agent 生成回复，两条回写路径任选其一：
      A. 直接写 ai_response.json（Agent 能访问本机文件时）
      B. 在群里发【回复】ID=<id>｜<文本>，由本程序轮询抓取后写 ai_response.json

启动：
  .venv312/Scripts/python.exe scripts/wx_wake_forwarder.py
配置：scripts/wake_config.json（chat_id 必填）
环境变量：WX_WAKE_CHAT_ID 可覆盖群 ID

授权自检：
  每次调 lark-cli 的结果都会写进 wake_auth_state.json，托盘看门狗（wb_tray.py）
  靠它判断飞书授权是不是过期了；空闲时每 5 分钟还会只读探一次，坏了能提前发现。
'''
import json
import os
import re
import shutil
import subprocess
import sys
import time
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CFG_FILE = os.path.join(BASE_DIR, 'wake_config.json')
STATE_FILE = os.path.join(BASE_DIR, 'wake_state.json')
LOG_FILE = os.path.join(BASE_DIR, 'wake_forwarder.log')
AUTH_FILE = os.path.join(BASE_DIR, 'wake_auth_state.json')
DEFAULTS = {
    'chat_id': '',
    'lark_cli': '',
    'prefixes': [
        '',
        'qq_'],
    'req_poll_seconds': 0.5,
    'chat_poll_seconds': 5,
    'pending_timeout_seconds': 600,
    'stale_seconds': 540,
    'send_as': 'user',
    'source_label': {
        '': '微信工作号 ch_fanqiang',
        'qq_': 'QQ' },
    'send_retry_seconds': 30,
    'auth_probe_seconds': 300 }
WAKE_TAG = '【微信待回】'
REPLY_TAG = '【回复】'
CLI_SUFFIX = '（由豆包工作发送）'

def log(msg):
    line = f'''[{time.strftime('%Y-%m-%d %H:%M:%S')!s}] {msg!s}'''
    
    try:
        with open(LOG_FILE, 'a', encoding = 'utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass
    print(line, flush = True)




def _looks_like_auth_error(text):
    '''报错里带这些词 = 飞书授权（临时令牌）失效，不是网络或参数问题。'''
    t = (text or '').lower()
    for m in ('temporary token', 'authorization failed', 'invalid token', 'token expired', 'unauthorized', '401', 'access token'):
        if not m in t:
            continue
        return True
    return False

_auth_last = {
    'key': None,
    'ts': 0 }

def write_auth_state(ok, auth_error = False, msg = ''):
    '''把最近一次 lark-cli 的授权情况写进 wake_auth_state.json（托盘看门狗读它）。'''
    key = (bool(ok), bool(auth_error))
    now = time.time()
    if key == _auth_last['key'] and now - _auth_last['ts'] < 60:
        return None
    _auth_last['key'] = key
    _auth_last['ts'] = now
    
    try:
        data = {
            'ok': bool(ok),
            'auth_error': bool(auth_error),
            'msg': str(msg)[:200],
            'ts': now,
            'at': time.strftime('%Y-%m-%d %H:%M:%S') }
        tmp = AUTH_FILE + '.tmp'
        with open(tmp, 'w', encoding = 'utf-8') as f:
            json.dump(data, f, ensure_ascii = False, indent = 2)
        os.replace(tmp, AUTH_FILE)
    except Exception:
        return None




def load_cfg():
    cfg = dict(DEFAULTS)
    
    try:
        with open(CFG_FILE, encoding = 'utf-8') as f:
            user = json.load(f)
        if isinstance(user, dict):
            cfg.update(user)
    except Exception as e:
        log('⚠️ 读取 wake_config.json 失败，使用默认配置: %s' % e)
    env_chat = (os.environ.get('WX_WAKE_CHAT_ID') or '').strip()
    if env_chat:
        cfg['chat_id'] = env_chat
    return cfg




def _is_pe(path):
    try:
        with open(path, 'rb') as f:
            return f.read(2) == b'MZ'
    except Exception:
        return False


def find_cli(cfg):
    cli = (cfg.get('lark_cli') or '').strip()
    cands = [cli] if cli else []
    appdata = os.environ.get('APPDATA', '')
    home = os.environ.get('USERPROFILE', os.path.expanduser('~'))
    cands.append(os.path.join(appdata, 'npm', 'node_modules', '@larksuite', 'cli', 'bin', 'lark-cli.exe'))
    cands.append(os.path.join(home, '.trae-cn', 'plugins', 'trae-remote-official', 'lark', '1.0.10', 'bin', 'lark-cli.exe'))
    for c in cands:
        if c and os.path.isfile(c) and _is_pe(c):
            return c
    for name in ('lark-cli.exe', 'lark-cli.cmd'):
        found = shutil.which(name)
        if found:
            return found
    found = shutil.which('lark-cli')
    if found and found.lower().endswith(('.exe', '.cmd', '.bat')):
        return found
    return cli or 'lark-cli'


def run_cli(cli, args, timeout = 90):
    '''调用 lark-cli，返回 (ok, data_dict_or_None, raw_stdout)'''
    try:
        cmd = [cli] + args
        if str(cli).lower().endswith(('.cmd', '.bat')):
            cmd = ['cmd', '/c'] + cmd
        proc = subprocess.run(cmd, capture_output = True, text = True, encoding = 'utf-8', errors = 'replace', timeout = timeout)
    except Exception as e:
        log('⚠️ 调用 lark-cli 异常: %s' % e)
        write_auth_state(False, False, str(e))
        return (False, None, '')
    raw = proc.stdout or ''
    data = None
    text = raw.strip()
    if text:
        start = text.find('{')
        if start >= 0:
            try:
                data = json.loads(text[start:])
            except Exception:
                data = None
    ok = bool(proc.returncode == 0 and isinstance(data, dict) and data.get('ok') is True)
    if not ok:
        err = (proc.stderr or '').strip()
        log(f'''⚠️ lark-cli 未成功: rc={proc.returncode!s} out={raw.strip()[:300]!s} err={err[:300]!s}''')
        write_auth_state(False, _looks_like_auth_error(raw + err), (err or raw).strip()[:200])
    else:
        write_auth_state(True)
    return ok, data, raw




def send_wake(cli, cfg, req, prefix):
    rid = str(req.get('id') or '')
    system = str(req.get('system') or '').strip()
    prompt = str(req.get('prompt') or '').strip()
    sender = ''
    m = re.search('好友【(.+?)】', system)
    if m:
        sender = m.group(1)
    label = (cfg.get('source_label') or { }).get(prefix, '微信')
    parts = [
        f'''{WAKE_TAG!s}ID={rid!s}''',
        '【来源】%s' % label]
    if sender:
        parts.append('【对方】%s' % sender)
    parts.append('【系统设定】\n%s' % system)
    parts.append('【对方最新消息】\n%s' % prompt)
    text = '\n'.join(parts)
    (ok, data, _) = run_cli(cli, [
        'im',
        '+messages-send',
        '--chat-id',
        cfg['chat_id'],
        '--as',
        cfg.get('send_as', 'user'),
        '--text',
        text])
    if ok:
        mid = ((data or { }).get('data') or { }).get('message_id', '')
        log(f'''📤 已转发请求 id={rid!s} 对方={sender or '?'!s} 消息ID={mid!s}''')
    return ok


def fetch_messages(cli, cfg):
    (ok, data, _) = run_cli(cli, [
        'im',
        '+chat-messages-list',
        '--chat-id',
        cfg['chat_id'],
        '--order',
        'desc',
        '--page-size',
        '20',
        '--format',
        'json',
        '--no-reactions'])
    if not ok or not data:
        return []
    msgs = (data.get('data') or { }).get('messages') or []
    if isinstance(msgs, list):
        return msgs
    return []


def probe_auth(cli, cfg, timeout = 60):
    '''只读探一下飞书授权（不发任何消息）：拉调度群最新 1 条消息。'''
    (ok, _data, _raw) = run_cli(cli, [
        'im',
        '+chat-messages-list',
        '--chat-id',
        cfg['chat_id'],
        '--order',
        'desc',
        '--page-size',
        '1',
        '--format',
        'json',
        '--no-reactions'], timeout = timeout)
    return ok


def extract_reply(content, rid):
    '''从群消息里取出 Agent 的回复文本；不是给这个 id 的回复则返回 None'''
    if not content or REPLY_TAG not in content:
        return None
    m = re.search('【回复】\\s*ID=([0-9a-fA-F]+)\\s*[｜|]\\s*(.*)', content, re.S)
    if not m:
        return None
    if m.group(1).lower() != str(rid).lower():
        return None
    reply = m.group(2)
    reply = reply.replace(CLI_SUFFIX, '').strip()
    return reply or None


def write_response(resp_file, rid, reply):
    tmp = resp_file + '.tmp'
    with open(tmp, 'w', encoding = 'utf-8') as f:
        json.dump({
            'id': rid,
            'reply': reply }, f, ensure_ascii = False, indent = 2)
    os.replace(tmp, resp_file)
    log('📥 已写回回复 id=%s 长度=%d → %s' % (rid, len(reply), os.path.basename(resp_file)))


def load_state():
    
    try:
        with open(STATE_FILE, encoding = 'utf-8') as f:
            data = json.load(f)
        ids = data.get('forwarded') or []
        return set((str(x) for x in ids))
    except Exception:
        return set()




def save_state(ids):
    
    try:
        with open(STATE_FILE, 'w', encoding = 'utf-8') as f:
            json.dump({
                'forwarded': sorted(ids)[-200:] }, f, ensure_ascii = False, indent = 2)
    except Exception as e:
        log('⚠️ 保存状态失败: %s' % e)




def main():
    cfg = load_cfg()
    if not cfg.get('chat_id'):
        log('❌ 未配置 chat_id（wake_config.json 或 WX_WAKE_CHAT_ID），退出')
        sys.exit(1)
    cli = find_cli(cfg)
    log(f'''🚀 转发器启动  chat_id={cfg['chat_id']!s}  cli={cli!s}  prefixes={cfg.get('prefixes')!s}''')
    if probe_auth(cli, cfg):
        log('✅ 飞书授权正常')
    else:
        log('⚠️ 飞书授权不可用（见上面的报错）；转发器会继续重试，托盘图标会变黄提醒')
    forwarded = load_state()
    pending = { }
    retry_after = { }
    last_probe = time.time()
    while True:
        now = time.time()
        for prefix in cfg.get('prefixes', [
            '']):
            req_file = os.path.join(BASE_DIR, prefix + 'ai_request.json')
            if not os.path.exists(req_file):
                continue
            try:
                with open(req_file, encoding = 'utf-8') as f:
                    req = json.load(f)
            except Exception:
                continue
            rid = str(req.get('id') or '')
            if not rid or rid in forwarded:
                continue
            ts = float(req.get('ts') or 0)
            if ts and now - ts > float(cfg.get('stale_seconds', 540)):
                log('⏭ 跳过过期请求 id=%s（已过去 %ds）' % (rid, int(now - ts)))
                forwarded.add(rid)
                save_state(forwarded)
                continue
            if now < retry_after.get(prefix, 0):
                continue
            if send_wake(cli, cfg, req, prefix):
                forwarded.add(rid)
                save_state(forwarded)
                pending[prefix] = {
                    'id': rid,
                    'sent_ts': now,
                    'resp_file': os.path.join(BASE_DIR, prefix + 'ai_response.json') }
                retry_after.pop(prefix, None)
                continue
            retry_after[prefix] = now + float(cfg.get('send_retry_seconds', 30))
        for prefix in list(pending.keys()):
            p = pending[prefix]
            rid = p['id']
            try:
                if os.path.exists(p['resp_file']):
                    with open(p['resp_file'], encoding = 'utf-8') as f:
                        data = json.load(f)
                    if str(data.get('id')) == rid and data.get('reply'):
                        log('✅ Agent 已直接写文件 id=%s，转发器不再轮询' % rid)
                        pending.pop(prefix, None)
                        continue
            except Exception:
                pass
            got = False
            for msg in fetch_messages(cli, cfg):
                reply = extract_reply(msg.get('content') or '', rid)
                if not reply:
                    continue
                write_response(p['resp_file'], rid, reply)
                pending.pop(prefix, None)
                got = True
                break
            if got:
                continue
            if now - p['sent_ts'] > float(cfg.get('pending_timeout_seconds', 600)):
                log('⌛ 等待回复超时 id=%s（%ds），放弃本次' % (rid, int(now - p['sent_ts'])))
                pending.pop(prefix, None)
        if not pending and now - last_probe >= float(cfg.get('auth_probe_seconds', 300)):
            last_probe = now
            if not probe_auth(cli, cfg):
                log('⚠️ 飞书授权不可用（空闲巡检）')
        time.sleep(float(cfg.get('chat_poll_seconds', 5)) if pending else float(cfg.get('req_poll_seconds', 0.5)))

if __name__ == '__main__':
    main()
