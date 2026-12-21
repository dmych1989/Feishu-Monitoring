# Source Generated with Decompyle++
# File: C:\Users\Administrator\.workbuddy\skills\自动微信QQ客服\scripts\qq_db_read.pyc (Python 3.12)

'''QQ 聊天记录读取器（读本机 nt_msg.db，不抓窗口、不 OCR）。

用途：给 QQ 自动回复引擎提供「所有新消息」的精准来源。
做法：① 用 QQNT_CHLExport 的 qq_dump_db.exe 从 QQ 进程内存里只读取数据库密钥
        （缓存到 qq_db_key.json；密钥按库文件头里的 salt 索引，QQ 换库自动重取）；
      ② 把 nt_msg.db / profile_info.db / group_info.db 按页 AES-CBC 解密到内存
        （和导出工具同一套算法），并把 -wal 里的新页合并进来（否则最近的消息读不到）;
      ③ 用 SQL 查 c2c_msg_table（私聊）/ group_msg_table（群聊），protobuf 解析消息内容。
只读：全程不写数据库、不改 QQ 任何文件。
依赖：qq记录到飞书云文档 技能里的 QQNT_CHLExport（qq_dump_db.exe + element_pb2.py）。
'''
import os
import sys
import csv
import io
import json
import time
import glob
import struct
import sqlite3
import shutil
import importlib.util
import subprocess
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
KEY_CACHE = os.path.join(BASE_DIR, 'qq_db_key.json')
PAGE = 4096
HEADER = 1024
RESERVE = 48
MAGIC = b'SQLite format 3\x00'
TYPE_LABEL = {
    2: '[图片]',
    3: '[文件]',
    4: '[语音]',
    5: '[视频]',
    6: '[表情]',
    8: '[提示]',
    9: '[红包]',
    10: '[应用消息]',
    21: '[通话]',
    26: '[动态消息]' }
TYPE_NAME = {
    1: '文本',
    2: '图片',
    3: '文件',
    4: '语音',
    5: '视频',
    6: '表情',
    7: '引用',
    8: '提示',
    9: '红包',
    10: '应用消息',
    21: '通话',
    26: '动态消息' }
_pb = None

def _find_chl_root():
    '''找 QQNT_CHLExport 目录（导出工具本体，含 qq_dump_db.exe 与 element_pb2.py）。'''
    cands = [
        'D:\\qq-feishu-tool\\QQNT_CHLExport-main',
        os.path.join(os.path.expanduser('~'), '.workbuddy', 'skills', 'qq记录到飞书云文档', 'assets', 'QQNT_CHLExport-main')]
    appdata = os.environ.get('APPDATA', '')
    if appdata:
        cands += glob.glob(os.path.join(appdata, 'LarkShell', 'aha', 'users', '*', 'doubao', '.doubao', 'agent_mode', 'workspace', '.user_skills', 'qq记录到飞书云文档', 'assets', 'QQNT_CHLExport-main'))
    for p in cands:
        if not os.path.isfile(os.path.join(p, 'qq_dump_db', 'qq_dump_db.exe')):
            continue
        return p
    return cands[0]


def _element_pb(chl_root):
    '''按需加载 element_pb2（消息内容的 protobuf 定义）。'''
    global _pb
    if _pb is None:
        path = os.path.join(chl_root, 'element_pb2.py')
        spec = importlib.util.spec_from_file_location('qq_element_pb2', path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _pb = mod
    return _pb


def readable(m):
    '''把一条结构化消息压成一句人能看懂的话（给 AI 和日志用）。'''
    return (m.get('content') or '').strip()


class QqDbReader:
    '''只读 QQ NT 本机聊天库。'''
    
    def __init__(self, db_dir, uin, chl_root = None, key_cache = None):
        self.db_dir = db_dir
        self.uin = str(uin)
        self.chl_root = chl_root or _find_chl_root()
        self.key_cache = key_cache or KEY_CACHE
        self.keys = { }
        self.con = None
        self.my_uid = ''
        self.contacts = { }
        self.groups = { }
        self._sig = None
        self._meta_sig = None
        self.last_cost = 0

    
    def _salt(self, db_name):
        p = os.path.join(self.db_dir, db_name)
        with open(p, 'rb') as f:
            f.seek(HEADER)
            return f.read(16).hex()

    
    def _load_keys(self):
        try:
            with open(self.key_cache, 'r', encoding = 'utf-8') as f:
                km = json.load(f)
            if isinstance(km, dict):
                self.keys.update({ str(k): str(v) for k, v in km.items() })
        except Exception:
            return None




    
    def _save_keys(self):
        try:
            tmp = self.key_cache + '.tmp'
            with open(tmp, 'w', encoding = 'utf-8') as f:
                json.dump(self.keys, f, ensure_ascii = False, indent = 1)
            os.replace(tmp, self.key_cache)
        except Exception:
            return None



    
    def _qq_pids(self):
        pids = []
        for args in ([
            'tasklist',
            '/M',
            'wrapper.node',
            '/FO',
            'CSV',
            '/NH'], [
            'tasklist',
            '/FI',
            'IMAGENAME eq QQ.exe',
            '/FO',
            'CSV',
            '/NH']):
            try:
                r = subprocess.run(args, capture_output = True, text = True, errors = 'replace', timeout = 30, creationflags = 134217728)
            except Exception:
                continue
            for row in csv.reader(io.StringIO(r.stdout or '')):
                if not len(row) >= 2:
                    continue
                if not row[0].strip().lower() == 'qq.exe':
                    continue
                if not row[1].strip().isdigit():
                    continue
                pid = int(row[1].strip())
                if pid not in pids:
                    pids.append(pid)
            if pids:
                break
        return pids

    
    def _run_dump(self, need_salts):
        '''跑 qq_dump_db.exe 从 QQ 进程内存取密钥（只读内存，不注入不 Hook）。'''
        exe = os.path.join(self.chl_root, 'qq_dump_db', 'qq_dump_db.exe')
        if not os.path.isfile(exe):
            raise RuntimeError('找不到 qq_dump_db.exe：%s' % exe)
        out_dir = os.path.join(self.chl_root, 'output', self.uin)
        km_path = os.path.join(out_dir, 'key_map.json')
        existed = os.path.isdir(out_dir)
        got = { }
        for pid in self._qq_pids():
            try:
                if os.path.isfile(km_path):
                    os.remove(km_path)
            except Exception:
                pass
            try:
                p = subprocess.Popen([
                    exe,
                    '--qq',
                    self.uin,
                    '--pid',
                    str(pid),
                    '--db-dir',
                    self.db_dir], cwd = self.chl_root, stdin = subprocess.DEVNULL, stdout = subprocess.DEVNULL, stderr = subprocess.DEVNULL, creationflags = 134217728)
            except Exception:
                continue
            t0 = time.time()
            while time.time() - t0 < 45:
                time.sleep(0.5)
                if os.path.isfile(km_path):
                    try:
                        with open(km_path, 'r', encoding = 'utf-8') as f:
                            got = json.load(f).get('key_map', { }) or { }
                    except Exception:
                        got = { }
                    if need_salts <= set(got):
                        break
                if p.poll() is not None:
                    break
            if p.poll() is None:
                try:
                    p.terminate()
                except Exception:
                    pass
            if not need_salts <= set(got):
                continue
            break
        if not existed:
            shutil.rmtree(out_dir, ignore_errors = True)
        if got:
            self.keys.update({ str(k): str(v) for k, v in got.items() })
            self._save_keys()
        return need_salts <= set(self.keys)

    
    def _ensure_keys(self, db_names):
        need = set()
        for n in db_names:
            p = os.path.join(self.db_dir, n)
            if not os.path.isfile(p):
                continue
            s = self._salt(n)
            if s not in self.keys:
                need.add(s)
        if need and not self._run_dump(need):
            raise RuntimeError('没取到数据库密钥（QQ 没开？或权限不够）')
        return True

    @staticmethod
    def _dec_page(page, key, first):
        from Crypto.Cipher import AES
        data = page[16:] if first else page
        if len(data) <= RESERVE:
            return b''
        return AES.new(key, AES.MODE_CBC, data[-RESERVE:-RESERVE + 16]).decrypt(data[:-RESERVE])

    @staticmethod
    def _plain_page1(dec):
        pp = bytearray(PAGE)
        pp[:16] = MAGIC
        pp[16:16 + len(dec)] = dec[:PAGE - 16]
        pp[16:18] = PAGE.to_bytes(2, 'big')
        return bytes(pp)
    
    def _apply_wal(self, wal_path, key, out):
        '''把 -wal 里已提交的页合并进镜像（不合并的话最近消息读不到）。'''
        if not os.path.isfile(wal_path):
            return None
        try:
            with open(wal_path, 'rb') as f:
                w = f.read()
        except Exception:
            return None
        if len(w) < 32:
            return None
        (magic, _fmt, psize, _ck, s1, s2) = struct.unpack('>IIIIII', w[:24])
        if magic not in (931071618, 931071619) or psize != PAGE:
            return None
        fsz = 24 + psize
        frames = (len(w) - 32) // fsz
        last_commit = -1
        for i in range(frames):
            off = 32 + i * fsz
            (pno, dbsz, fs1, fs2) = struct.unpack('>IIII', w[off:off + 16])
            if fs1 != s1 or fs2 != s2 or pno == 0:
                break
            elif not dbsz:
                continue
            last_commit = i
        if last_commit < 0:
            return None
        for i in range(last_commit + 1):
            off = 32 + i * fsz
            pno = struct.unpack('>I', w[off:off + 4])[0]
            page = w[off + 24:off + 24 + psize]
            if pno == 1:
                dec = self._dec_page(page, key, True)
                if dec[:16] != MAGIC:
                    full = self._dec_page(page, key, False)
                    if full[:16] == MAGIC:
                        out[0:PAGE] = full[:PAGE]
                        continue
                    continue
                dec = self._plain_page1(dec)
            else:
                dec = self._dec_page(page, key, False)
            need = pno * PAGE
            if need > len(out):
                out.extend(b'\x00' * (need - len(out)))
            out[(pno - 1) * PAGE:(pno - 1) * PAGE + len(dec)] = dec[:PAGE]
        dbsz = struct.unpack('>I', w[32 + last_commit * fsz + 4:32 + last_commit * fsz + 8])[0]
        if dbsz:
            if dbsz * PAGE <= len(out):
                del out[dbsz * PAGE:]
                return None
            return None
        return None



    
    def _image(self, db_name):
        '''解密一个库文件（含 WAL）→ 明文 SQLite 镜像。'''
        path = os.path.join(self.db_dir, db_name)
        key = bytes.fromhex(self.keys[self._salt(db_name)])
        with open(path, 'rb') as f:
            raw = f.read()
        n = max(0, (len(raw) - HEADER) // PAGE)
        out = bytearray(n * PAGE)
        for i in range(n):
            page = raw[HEADER + i * PAGE:HEADER + (i + 1) * PAGE]
            if len(page) < PAGE:
                break
            elif i == 0:
                out[0:PAGE] = self._plain_page1(self._dec_page(page, key, True))
                continue
            dec = self._dec_page(page, key, False)
            out[i * PAGE:i * PAGE + len(dec)] = dec
        self._apply_wal(path + '-wal', key, out)
        if len(out) >= 100:
            out[18] = 1
            out[19] = 1
            out[28:32] = (len(out) // PAGE).to_bytes(4, 'big')
        return bytes(out)

    @staticmethod
    def _open_image(img):
        con = sqlite3.connect(':memory:')
        con.deserialize(img)
        con.row_factory = sqlite3.Row
        return con
    
    def open(self):
        self._load_keys()
        self._ensure_keys([
            'nt_msg.db',
            'profile_info.db',
            'group_info.db'])
        self.refresh(force = True)
        return self

    
    def close(self):
        try:
            if self.con is not None:
                self.con.close()
        except Exception:
            pass
        self.con = None
        self._sig = None
        self._meta_sig = None


    @staticmethod
    def _files_sig(db_dir, names):
        sig = []
        for n in names:
            for suffix in ('', '-wal'):
                p = os.path.join(db_dir, n + suffix)
                try:
                    st = os.stat(p)
                    sig.append((n + suffix, st.st_size, st.st_mtime_ns))
                except OSError:
                    sig.append((n + suffix, -1, 0))
                    continue
        return tuple(sig)
    
    def refresh(self, force = False):
        '''重新读文件并解密；文件没变就跳过（返回 False）。'''
        t0 = time.time()
        msg_sig = self._files_sig(self.db_dir, [
            'nt_msg.db'])
        if not force and self.con is not None and msg_sig == self._sig:
            return False
        
        try:
            self._ensure_keys([
                'nt_msg.db'])
            con = self._open_image(self._image('nt_msg.db'))
        except Exception:
            self._sig = None
            raise
        old = self.con
        self.con = con
        self._sig = msg_sig
        try:
            
            if old is not None:
                old.close()
        except Exception:
            pass
        meta_sig = self._files_sig(self.db_dir, [
            'profile_info.db',
            'group_info.db'])
        if force or meta_sig != self._meta_sig or not self.contacts:
            self._load_meta()
            self._meta_sig = meta_sig
        self.last_cost = time.time() - t0
        return True



    
    def _load_meta(self):
        '''读好友资料（备注/昵称）和群列表。'''
        contacts, groups = { }, { }
        try:
            con = self._open_image(self._image('profile_info.db'))
            for r in con.execute('SELECT "1000","1002","20002","20009" FROM profile_info_v6'):
                uid = r[0]
                if not uid:
                    continue
                nick = r[2] or ''
                remark = r[3] or ''
                contacts[uid] = {
                    'qq': r[1],
                    'nickname': nick,
                    'remark': remark,
                    'name': remark or nick or str(r[1] or uid) }
            con.close()
        except Exception:
            pass
        try:
            con = self._open_image(self._image('group_info.db'))
            for r in con.execute('SELECT "60001","60007","60026" FROM group_list'):
                if not r[0]:
                    continue
                groups[str(r[0])] = {
                    'name': r[1] or '',
                    'remark': r[2] or '' }
            con.close()
        except Exception:
            pass
        self.contacts = contacts
        self.groups = groups
        me = [ u for u, c in contacts.items() if str(c.get('qq')) == self.uin ]
        if me:
            self.my_uid = me[0]




    
    def chat_name(self, chat_key):
        if chat_key.startswith('g:'):
            g = self.groups.get(chat_key[2:]) or { }
            return g.get('remark') or g.get('name') or chat_key[2:]
        c = self.contacts.get(chat_key) or { }
        return c.get('name') or chat_key

    
    def chats(self):
        '''所有私聊好友 + 群（名字取备注优先，其次昵称）。'''
        out = []
        for uid, c in self.contacts.items():
            out.append({
                'key': uid,
                'name': c['name'],
                'type': 'private',
                'qq': c.get('qq'),
                'aliases': [ x for x in (c.get('remark'), c.get('nickname'), str(c.get('qq') or '')) if x ] })
        for num, g in self.groups.items():
            out.append({
                'key': 'g:' + num,
                'name': g.get('remark') or g.get('name') or num,
                'type': 'group',
                'qq': num,
                'aliases': [ x for x in (g.get('remark'), g.get('name'), num) if x ] })
        out.sort(key = (lambda c: (c['type'], c['name'].casefold())))
        return out

    
    def find_chat(self, name):
        q = str(name or '').strip().casefold()
        if not q:
            return None
        for c in self.chats():
            if c['key'].casefold() == q or c['name'].casefold() == q:
                return c
        for c in self.chats():
            if q in { a.casefold() for a in c['aliases'] }:
                return c
        return None

    
    def _parse(self, body):
        
        try:
            pb = _element_pb(self.chl_root)
            els = pb.Elements()
            els.ParseFromString(body or b'')
            return list(els.elements)
        except Exception:
            return []


    
    def _format(self, row, chat_key, chat_type):
        parts, texts, kinds = [], [], []
        voice = { }
        for el in self._parse(row['40800']):
            t = int(el.type)
            if t == 1:
                if not el.text:
                    continue
                parts.append(el.text)
                texts.append(el.text)
                kinds.append(1)
                continue
            if t == 7:
                q = el.quotedElement
                parts.append('[引用]' + (q.text if q.type == 1 else ''))
                kinds.append(7)
                continue
            if t == 3:
                parts.append('[文件] ' + (el.fileName or ''))
                kinds.append(3)
                continue
            if t == 4:
                parts.append('[语音]' + (' ' + el.voiceText if el.voiceText else ''))
                kinds.append(4)
                try:
                    vlen = int(el.voiceLen or 0)
                except Exception:
                    vlen = 0
                voice = {
                    'voice_file': el.fileName or '',
                    'voice_len': vlen,
                    'voice_text': el.voiceText or '' }
                continue
            if t == 8:
                parts.append('[提示] ' + (el.noticeInfo or ''))
                kinds.append(8)
                continue
            if t in TYPE_LABEL:
                parts.append(TYPE_LABEL[t])
                kinds.append(t)
                continue
            parts.append('[其他]')
            kinds.append(t)
        content = ''.join(parts).strip()
        sender_uid = row['40020'] or ''
        flag = row['40013']
        is_out = sender_uid and sender_uid == self.my_uid or not (self.my_uid) and flag in (1, 2)
        kind = next((k for k in kinds if k != 1), 1)
        if chat_type == 'group':
            who = row['40090'] or row['40093'] or str(row['40033'] or sender_uid)
        else:
            who = '我' if is_out else self.chat_name(chat_key)
        return {
            'ts': int(row['40050'] or 0),
            'id': int(row['40001'] or 0),
            'sender': who,
            'sender_uid': sender_uid,
            'sender_qq': row['40033'],
            'direction': 'out' if is_out else 'in',
            'kind': str(kind),
            'type': TYPE_NAME.get(kind, '其他'),
            'content': content,
            'raw_text': ''.join(texts),
            'chat_key': chat_key,
            'chat_type': chat_type,
            'voice_file': voice.get('voice_file', ''),
            'voice_len': voice.get('voice_len', 0),
            'voice_text': voice.get('voice_text', '') }

    _C2C_SQL = 'SELECT "40001","40011","40013","40020","40021","40030","40033","40050","40093","40800" FROM c2c_msg_table'
    _GRP_SQL = 'SELECT "40001","40011","40013","40020","40021","40027","40030","40033","40050","40090","40093","40800" FROM group_msg_table'
    
    def _rows(self, chat_type, chat_key = None, since = None, until = None, limit = None, newest_first = False):
        if chat_type == 'group':
            sql, keycol = self._GRP_SQL, '"40021"'
        else:
            sql, keycol = self._C2C_SQL, '"40021"'
        where, params = [], []
        if chat_key is not None:
            if chat_type == 'group':
                where.append('COALESCE(NULLIF("40021",\'\'), CAST("40027" AS TEXT), CAST("40030" AS TEXT))=?')
                params.append(str(chat_key))
            else:
                where.append('"40021"=?')
                params.append(chat_key)
        if since is not None:
            where.append('"40050">=?')
            params.append(int(since))
        if until is not None:
            where.append('"40050"<?')
            params.append(int(until))
        if where:
            sql += ' WHERE ' + ' AND '.join(where)
        sql += ' ORDER BY "40050" %s, "40001" %s' % (('DESC', 'DESC') if newest_first else ('ASC', 'ASC'))
        if limit:
            sql += ' LIMIT %d' % int(limit)
        out = []
        for r in self.con.execute(sql, params):
            key = chat_key
            if key is None:
                if chat_type == 'group':
                    key = 'g:' + str(r['40021'] or r['40027'] or r['40030'] or '')
                else:
                    key = r['40021'] or ''
            out.append(self._format(r, key, chat_type))
        if newest_first:
            out.reverse()
        return out

    
    def tail(self, chat_key, limit = 40):
        """某会话最近 limit 条消息（按时间升序）。chat_key：私聊 uid，群聊 'g:群号'。"""
        if str(chat_key).startswith('g:'):
            return self._rows('group', str(chat_key)[2:], limit = limit, newest_first = True)
        return self._rows('private', chat_key, limit = limit, newest_first = True)

    
    def recent_messages(self, since_ts, until_ts = None):
        '''所有会话里 since_ts 之后的消息（含我方发出的），按时间升序。'''
        out = []
        for t in ('private', 'group'):
            try:
                out += self._rows(t, None, since = since_ts, until = until_ts)
            except Exception:
                continue
        out.sort(key = (lambda m: (m['ts'], m['id'])))
        return out

    
    def new_messages(self, since_ts, until_ts = None):
        return self.recent_messages(since_ts, until_ts)

    
    def pending_tail(self, chat_key, limit = 40):
        '''最后一条是我发的 → 空；否则返回最后一段连续的对方消息（已回过的不会再来）。'''
        msgs = self.tail(chat_key, limit = limit)
        pending = []
        for m in reversed(msgs):
            if m['direction'] == 'out':
                break
            elif m['kind'] == '8':
                continue
            pending.append(m)
        pending.reverse()
        return pending


if __name__ == '__main__':
    db_dir = os.path.join(os.environ.get('USERPROFILE', os.path.expanduser('~')), 'Documents', 'Tencent Files', '229606863', 'nt_qq', 'nt_db')
    name = sys.argv[1] if len(sys.argv) > 1 else ''
    r = QqDbReader(db_dir, '229606863').open()
    print('好友 %d 个，群 %d 个，我的 uid=%s，最近一次读库 %.2f 秒' % (len(r.contacts), len(r.groups), r.my_uid, r.last_cost))
    if name:
        c = r.find_chat(name)
        if not c:
            print('没找到会话:', name)
        else:
            print('\n=== 【%s】最近消息 ===' % c['name'])
            for m in r.tail(c['key'], limit = 20):
                print(f"  {time.strftime('%m-%d %H:%M:%S', time.localtime(m['ts']))!s} {'我' if m['direction'] == 'out' else '对方'!s} {m['type']!s} {readable(m)[:60]!s}")
            print('待回消息:', [readable(m) for m in r.pending_tail(c['key'])])
    else:
        print('\n=== 最近 30 分钟所有消息 ===')
        for m in r.recent_messages(time.time() - 1800):
            print(f"  {time.strftime('%H:%M:%S', time.localtime(m['ts']))!s} 【{r.chat_name(m['chat_key'])!s}】{'我' if m['direction'] == 'out' else '对方'!s} {readable(m)[:60]!s}")
    r.close()
