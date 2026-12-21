# -*- coding: utf-8 -*-
r"""QQ 发送目标身份解析：QQ 号/DB key/白名单为准，显示名只供 UI 复核。

只读，不操作窗口、不发送。供值守脚本和未来发送层调用。

示例：
  python qq_identity_resolve.py --qq 914330990
  python qq_identity_resolve.py --target 链路测试
"""
import argparse
import json
import os
import re
import sys

SCRIPTS = r'E:\Soft\feishu\scripts'
SOURCE = r'E:\Soft\feishu\图纸（18个模块源码）'
DB_DIR = r'C:\Users\Administrator\Documents\Tencent Files\229606863\nt_qq\nt_db'
UIN = '229606863'
KEY_CANDIDATES = [os.path.join(SCRIPTS, 'qq_db_key.json'), os.path.join(SOURCE, 'qq_db_key.json')]
WHITELIST = os.path.join(SCRIPTS, 'whitelist_qq.json')

sys.path.insert(0, SOURCE)
from qq_db_read import QqDbReader  # noqa: E402


def load_whitelist():
    data = json.load(open(WHITELIST, encoding='utf-8-sig'))
    by_qq = {}
    for q in data.get('extra', []) or []:
        by_qq[str(q)] = {'qq': str(q), 'name': None, 'source': 'extra'}
    for m in data.get('members', []) or []:
        if isinstance(m, dict) and m.get('qq'):
            by_qq[str(m['qq'])] = {'qq': str(m['qq']), 'name': m.get('name'), 'source': 'members'}
    for g in data.get('groups', []) or []:
        if isinstance(g, dict) and g.get('number'):
            by_qq['g:' + str(g['number'])] = {'qq': str(g['number']), 'name': g.get('name'), 'source': 'groups'}
    return by_qq


def extract_qq(text):
    m = re.search(r'(?<!\d)(\d{5,12})(?!\d)', str(text or ''))
    return m.group(1) if m else None


def resolve_by_db(reader, qq=None, target=None):
    query = str(qq or target or '').strip()
    chat = reader.find_chat(query)
    match_by = 'qq' if qq else 'target'
    if not chat and qq and target and target != qq:
        chat = reader.find_chat(target)
        match_by = 'target_fallback'
    if not chat:
        return None
    aliases = [str(x) for x in (chat.get('aliases') or []) if x is not None]
    numbers = []
    for x in [chat.get('qq'), chat.get('uin'), chat.get('number'), chat.get('name')] + aliases:
        n = extract_qq(x)
        if n and n not in numbers:
            numbers.append(n)
    if qq and qq not in numbers:
        numbers.insert(0, qq)
    return {
        'match_by': match_by,
        'db_key': chat.get('key'),
        'display_name': chat.get('name'),
        'chat_type': chat.get('type'),
        'aliases': aliases[:20],
        'candidate_numbers': numbers,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--qq')
    ap.add_argument('--target')
    ap.add_argument('--allow-group', action='store_true')
    args = ap.parse_args()
    if not args.qq and not args.target:
        ap.error('需要 --qq 或 --target')

    wl = load_whitelist()
    key_cache = next((p for p in KEY_CANDIDATES if os.path.exists(p)), KEY_CANDIDATES[0])
    reader = QqDbReader(DB_DIR, UIN, key_cache=key_cache)
    result = {'query': {'qq': args.qq, 'target': args.target}, 'whitelist_file': WHITELIST}
    try:
        reader.open()
        info = resolve_by_db(reader, args.qq, args.target)
        if not info:
            result.update(status='db_not_found', allowed=False)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 3
        result.update(info)
        qq = args.qq or (info.get('candidate_numbers') or [None])[0]
        wl_entry = None
        allowed = False
        allow_reason = None
        if info.get('chat_type') == 'group':
            gid = qq
            wl_entry = wl.get('g:' + str(gid)) if gid else None
            allowed = bool(args.allow_group and wl_entry)
            allow_reason = 'group_requires_explicit_at_rule_and_allow_group'
        else:
            for n in info.get('candidate_numbers') or []:
                if n in wl:
                    qq = n
                    wl_entry = wl[n]
                    allowed = True
                    allow_reason = 'qq_whitelist'
                    break
        result.update(resolved_qq=qq, whitelist_entry=wl_entry, allowed=allowed, reason=allow_reason)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if allowed else 3
    finally:
        try:
            reader.close()
        except Exception:
            pass


if __name__ == '__main__':
    sys.exit(main())
