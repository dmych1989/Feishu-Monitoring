# Source Generated with Decompyle++
# File: C:\Users\Administrator\.workbuddy\skills\自动微信QQ客服\scripts\wx_db_read.pyc (Python 3.12)

'''微信聊天记录读取器（读本机数据库，不抓窗口、不 OCR）。

用途：给自动回复引擎提供「所有新消息」的精准来源。
做法：运行时从微信进程内存里只读取数据库密钥（不落盘）→ 把 db_storage 按页解密到内存
      → 用 SQL 查每个会话的消息表 → 返回结构化消息（文本/图片/语音/文件…）。
只读：全程不写数据库、不改微信任何文件。
账号：只读配置里指定的那个 db_storage（工作号），绝不碰其它账号。
依赖：wechat-chat-export 的解密与解析模块（qq记录到飞书云文档/assets/wechat-chat-export/scripts）。
'''
import os
import sys
import time
import importlib.util
EXPORTER_DIR = os.path.join(os.path.expanduser('~'), '.workbuddy', 'skills', 'qq记录到飞书云文档', 'assets', 'wechat-chat-export', 'scripts')
_exp = None

def _exporter():
    '''按需加载 wechat-chat-export 的 export_wechat 模块（含解密/解析工具）。'''
    global _exp
    if _exp is None:
        if EXPORTER_DIR not in sys.path:
            sys.path.insert(0, EXPORTER_DIR)
        spec = importlib.util.spec_from_file_location('wx_export_wechat', os.path.join(EXPORTER_DIR, 'export_wechat.py'))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _exp = mod
    return _exp


def readable(m):
    '''把一条结构化消息压成一句人能看懂的话（给 AI 和日志用）。'''
    k = str(m.get('kind') or '')
    if k == '1':
        return (m.get('content') or '').strip()
    if k == '3':
        return '[图片]'
    if k == '34':
        return '[语音]'
    if k == '43':
        return '[视频]'
    if k == '47':
        return '[表情]'
    if k == '42':
        return '[名片]'
    if k == '48':
        return '[位置]'
    if k == '49':
        s = (m.get('summary') or '').strip()
        if s:
            return '[链接/文件] ' + s
        return '[链接/文件]'
    if k == '50':
        return '[通话]'
    return '[%s]' % (m.get('type') or '其他')


class WxDbReader:
    '''只读微信 4.x 本机聊天库。'''
    
    def __init__(self, db_dir):
        self.db_dir = db_dir
        self.exp = None
        self.acc = None
        self.contacts = { }
        self.own = ''
        self.opened_at = 0
        self._catalog = []
        self._shard_of = { }
        self._index_ts = 0

    
    def open(self):
        from pathlib import Path
        self.exp = _exporter()
        self.acc = self.exp.LocalAccount(Path(self.db_dir))
        self.acc.__enter__()
        self.own = self.acc.own_username
        if self.acc.contact_file.is_file():
            with self.acc.database(self.acc.contact_file) as con:
                self.contacts = self.exp.read_contacts(con)
        self.opened_at = time.time()
        self._index_ts = 0
        return self

    
    def close(self):
        try:
            if self.acc is not None:
                self.acc.__exit__(None, None, None)
        except Exception:
            pass
        self.acc = None
        self._catalog = []
        self._shard_of = { }
        self._index_ts = 0


    
    def _index(self, force=False):
        '''建会话目录 + 每个会话所在分片（缓存 10 秒）。'''
        now = time.time()
        if not force and self._catalog and now - self._index_ts < 10:
            return self._catalog
        tables_by_shard = {}
        usernames = set()
        for p in self.acc.files:
            if p.stat().st_size == 0:
                continue
            with self.acc.database(p) as con:
                tables_by_shard[p] = self.exp.message_tables(con)
                usernames.update(self.exp.shard_usernames(con))
        cands = set(self.contacts) | usernames | {
            'filehelper'}
        catalog, shard_of = [], {}
        for u in sorted(cands):
            t = self.exp.message_table(u).lower()
            for p, ts in tables_by_shard.items():
                if t in ts:
                    catalog.append({
                        'username': u,
                        'name': self.exp.display_name(u, self.contacts),
                        'type': 'group' if u.endswith('@chatroom') else 'private',
                        'aliases': [ v for v in self.contacts.get(u, { }).values() if v ] })
                    shard_of[u] = p
                    break
        catalog.sort(key = (lambda c: (c['name'].casefold(), c['username'])))
        self._catalog = catalog
        self._shard_of = shard_of
        self._index_ts = now
        return catalog

    
    def chats(self, force=False):
        return self._index(force = force)

    
    def find_chat(self, name):
        '''按显示名/备注/昵称/会话ID 找会话（精确优先）。'''
        q = str(name or '').strip().casefold()
        if not q:
            return None
        for c in self._index():
            if c['username'].casefold() == q or c['name'].casefold() == q:
                return c
        for c in self._index():
            if q in { a.casefold() for a in c['aliases'] }:
                return c
        return None

    
    def _query(self, con, username, since=None, until=None, limit=None, newest_first=False):
        table = self.exp.message_table(username)
        match = con.execute("SELECT name FROM sqlite_master WHERE type='table' AND lower(name)=lower(?)", (table,)).fetchone()
        if match is None:
            return []
        table = match[0]
        cols = { r[1].lower() for r in con.execute('PRAGMA table_info("%s")' % table) }
        need = {
            'local_id',
            'server_id',
            'local_type',
            'create_time',
            'real_sender_id',
            'message_content'}
        if not need <= cols:
            return []
        latest = con.execute('SELECT MAX(create_time) FROM "%s"' % table).fetchone()[0]
        scale = 1000 if latest is not None and int(latest) > 0x174876E800 else 1
        has_names = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND lower(name)='name2id'").fetchone()
        sender = 'n.user_name' if has_names else 'NULL'
        join = 'LEFT JOIN Name2Id n ON n.rowid=m.real_sender_id' if has_names else ''
        where, params = [], []
        if since is not None:
            where.append('m.create_time>=?')
            params.append(int(since) * scale)
        if until is not None:
            where.append('m.create_time<?')
            params.append(int(until) * scale)
        sql = f'''SELECT m.local_id,m.server_id,m.create_time,m.local_type,m.real_sender_id,m.message_content,{sender!s} AS sender_username FROM "{table!s}" m {join!s}'''
        if where:
            sql += ' WHERE ' + ' AND '.join(where)
        sql += ' ORDER BY m.create_time DESC, m.local_id DESC' if newest_first else ' ORDER BY m.create_time, m.local_id'
        if limit:
            sql += ' LIMIT %d' % int(limit)
        rows = []
        for raw in con.execute(sql, params):
            row = dict(raw)
            row['create_time'] = int(row['create_time']) // scale
            rows.append(row)
        if newest_first:
            rows.reverse()
        return rows

    
    def _format(self, row, chat_username, source):
        msg = self.exp.message
        kind = msg.normalize_type(str(row['local_type']))
        content = msg.decode_message_content(row.get('message_content'))
        sender = row.get('sender_username') or ''
        is_out = sender == self.own
        item = {
            'ts': int(row['create_time']),
            'sender': '我' if is_out else self.exp.display_name(sender, self.contacts),
            'sender_username': sender,
            'direction': 'out' if is_out else 'in',
            'kind': kind,
            'type': msg.MSG_TYPES.get(kind, '其他'),
            'local_id': row['local_id'],
            'server_id': '' if row.get('server_id') is None else str(row['server_id']),
            'content': content,
            'chat_username': chat_username,
            'source': source }
        if kind == '49':
            try:
                app = self.exp.appmsg.parse_app_message(content, kind)
                item['app_kind'] = app.get('kind', '')
                item['summary'] = app.get('summary', '')
            except Exception:
                pass
        return item


    
    def tail(self, username, limit=40):
        '''某会话最近 limit 条消息（按时间升序）。'''
        self._index()
        p = self._shard_of.get(username)
        if p is None:
            return []
        with self.acc.database(p) as con:
            rows = self._query(con, username, limit = limit, newest_first = True)
        return [ self._format(r, username, p.name) for r in rows ]

    
    def new_messages(self, since_ts, until_ts=None):
        '''所有会话里 since_ts 之后的新消息（含我方发出的），按时间升序。'''
        by_shard = { }
        for c in self._index():
            p = self._shard_of.get(c['username'])
            if p is None:
                continue
            by_shard.setdefault(p, []).append(c['username'])
        out = []
        for p, users in by_shard.items():
            with self.acc.database(p) as con:
                for u in users:
                    for r in self._query(con, u, since = since_ts, until = until_ts):
                        out.append(self._format(r, u, p.name))
        out.sort(key = (lambda m: (m['ts'], m['local_id'])))
        return out

    
    def pending_tail(self, username, limit=40):
        '''最后一条是我发的 → 空；否则返回最后一段连续的对方消息（已回过的不会再来）。'''
        msgs = self.tail(username, limit = limit)
        pending = []
        for m in reversed(msgs):
            if m['direction'] == 'out':
                break
            elif str(m.get('kind')) in ('10000', '10002'):
                continue
            pending.append(m)
        pending.reverse()
        return pending


if __name__ == '__main__':
    db = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.expanduser('~'), 'Documents', 'xwechat_files', 'wxid_sgwgf5j7wyk322_e374', 'db_storage')
    name = sys.argv[2] if len(sys.argv) > 2 else ''
    r = WxDbReader(db).open()
    chats = r.chats()
    print('会话数: %d' % len(chats))
    for c in chats[:60]:
        print(f'''  {c['name'][:28]!s:28} {c['type']!s:8} {c['username']!s}''')
    if name:
        c = r.find_chat(name)
        if not c:
            print('没找到会话:', name)
        else:
            print('\n=== 【%s】最近消息 ===' % c['name'])
            for m in r.tail(c['username'], limit=20):
                print(f"  {time.strftime('%m-%d %H:%M:%S', time.localtime(m['ts']))!s} {('我' if m['direction'] == 'out' else '对方')!s} {m['type']!s} {readable(m)[:60]!s}")
            print('待回消息:', [readable(m) for m in r.pending_tail(c['username'])])
    r.close()
