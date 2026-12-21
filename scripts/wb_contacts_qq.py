# -*- coding: utf-8 -*-
"""只读导出 QQ 全量联系人/群（供设置面板联系人页）。用法：python wb_contacts_qq.py <nt_db目录> <uin>"""
import json
import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

import qq_db_read  # noqa: E402


def main():
    db_dir, uin = sys.argv[1], sys.argv[2]
    r = qq_db_read.QqDbReader(db_dir, uin).open()
    # profile_info_v6 是全量资料库（含群成员/陌生人），不能直接当联系人；
    # 真好友以 buddy_list 为准，群内非好友一律不导出。读不到 buddy_list 时回退旧行为。
    buddies = None
    try:
        con = r._open_image(r._image('profile_info.db'))
        buddies = {row[0] for row in con.execute('SELECT "1000" FROM buddy_list') if row[0]}
        con.close()
    except Exception:
        buddies = None
    def _avatar(qq):
        # QQ 官方头像接口（本地库没有头像文件，按 QQ/群号取）
        return "https://q1.qlogo.cn/g?b=qq&nk=%s&s=100" % qq if qq else ""

    out = {
        "contacts": [
            {"uid": uid, "qq": c.get("qq", ""), "name": c.get("name", ""),
             "nickname": c.get("nickname", ""), "remark": c.get("remark", ""),
             "kind": "好友", "avatar": _avatar(c.get("qq", ""))}
            for uid, c in sorted(r.contacts.items(), key=lambda kv: str(kv[1].get("name") or ""))
            if uid != r.my_uid and (buddies is None or uid in buddies)
        ],
        "groups": [
            {"key": k, "name": g.get("name", ""),
             "number": str(g.get("number") or g.get("group_code") or k),
             "kind": "群",
             "avatar": _avatar(str(g.get("number") or g.get("group_code") or ""))}
            for k, g in r.groups.items()
        ],
    }
    print("JSON:" + json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())