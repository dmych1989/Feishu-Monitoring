# -*- coding: utf-8 -*-
"""把微信号/wxid 解析成微信聊天窗口里真实显示的名字（备注 > 昵称 > 微信号）。

白名单是按「会话标题 OCR 文本」匹配的，不是按微信号匹配，
所以必须先做这一步转换，否则 wxid_xxx 这类内部 ID 填进白名单不会生效。

用法：
    python wx_resolve_ids.py <db_storage目录> [id1 id2 ...]
不传 id 则输出联系人对照表，2026-12-19 曹徽口径 v2（面板按「好友/群」两标签展示）：
  - 群（@chatroom）输出「类型=群」，进「群」标签页；
  - 其余非群联系人进「好友」标签页，类型细分：
      好友   —— 通讯录好友位（flag&1）或 local_type=1 真人或用户设过备注；
      联系人 —— 非好友缓存（群名片、已删好友残留、手机联系人等），没有好友位，
                不是好友（2026-12-19「没见过的好友」的真相就是这批被误标成好友）；
      机器人 —— 客服/互通号（@openim/@kefu.openim/@weclaw）；
      小程序 —— 微信小程序/应用会话（username 以 @app 结尾）；
      公众号 —— gh_ 前缀或 verify_flag 含 8，且不满足服务号特征；
      服务号 —— 同上官方号且 verify_flag 含 16 位（不含 1024 新闻媒体位）；
      系统   —— 文件传输助手/服务通知等系统功能号；
  - 不显示：群里其他人（local_type=3 且无微信号/备注/好友 flag 高位的纯群成员）
    与已删除联系人（delete_flag=1）；
  - 每行带「类型=…」标记。
只读，不修改任何数据库。
"""
import os
import sys
import json

EXP = os.path.join(os.environ.get("USERPROFILE", os.path.expanduser("~")),
                   ".workbuddy", "skills", "Caohui汇报",
                   "assets", "wechat-chat-export", "scripts")
sys.path.insert(0, EXP)

import export_wechat as EW          # noqa: E402
from chat_catalog import read_contacts, message_table  # noqa: E402

from pathlib import Path  # noqa: E402

# 系统功能号（不是好友，不进联系人列表）
SYSTEM_IDS = {
    "notifymessage", "medianote", "floatbottle", "qqmail", "fmessage",
    "filehelper", "weixin", "newsapp", "tmessage", "weixinlog",
    "voipinvite", "notification_messages", "voip", "weixin47",
}

# 默认不获取不显示的类型（2026-12-19 用户要求）；加 --with-oa 参数可恢复
OA_KINDS = {"公众号", "小程序", "服务号"}


def _is_openim(u):
    """客服/企业微信互通号（公众号、客服，不是个人好友）。"""
    return u.endswith(("@openim", "@kefu.openim", "@weclaw"))


def _clean(s):
    """昵称里的换行/制表符会把一行输出截成两行，面板按行解析就丢联系人
    （2026-12-19 实测：昵称「蓝\\n枫」导致该好友整条丢失）——一律压成空格。"""
    return (s or "").replace("\t", " ").replace("\r", " ").replace("\n", " ").strip()


def _classify(u, meta):
    """联系人类型标签：群/系统/机器人/公众号/服务号/好友/联系人。

    判据实测（2026-12-19 两账号 contact 表）：
      - flag&1 是通讯录好友位，lt1 真好友全带该位，lt0 陌生缓存行全不带；
      - 官方号 verify_flag&8（或 gh_ 前缀）；vf&16 且非 1024（新闻媒体位）多为服务号；
      - 备注是用户所设，设过备注的群成员缓存（lt3）按「群里的好友」算好友。
    """
    if u.endswith("@chatroom"):
        return "群"
    if u in SYSTEM_IDS:
        return "系统"
    if u.endswith("@app"):
        return "小程序"
    if _is_openim(u):
        return "机器人"
    lt, vf, _df, flag, remark = meta.get(u, (0, 0, 0, 0, ""))
    if u.startswith("gh_") or (vf & 8):
        return "服务号" if (vf & 16) and not (vf & 1024) else "公众号"
    if (flag & 1) or lt == 1 or remark:
        return "好友"
    return "联系人"


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    db_dir = Path(sys.argv[1])
    ids = [a.strip() for a in sys.argv[2:] if a.strip()]

    with EW.LocalAccount(db_dir) as acc:
        if not acc.contact_file.is_file():
            print("[x] 没有 contact.db")
            return 1
        with acc.database(acc.contact_file) as con:
            # 个别行（个人号实测）small_head_url 混有非法 UTF-8 字节，默认解码会在
            # 遍历时抛 OperationalError → meta/heads 被清空、联系人全丢类型（2026-12-19）。
            # 改成替换字符解码，脏字节只影响该行头像 URL，不再拖垮整次读取。
            con.text_factory = lambda b: b.decode("utf-8", "replace")
            contacts = read_contacts(con)
            # 群单独留出（进「群」标签页，不混进好友行）
            groups = {u: c for u, c in contacts.items() if u.endswith("@chatroom")}
            skip = set()
            meta = {}
            heads = {}
            if not ids:
                # 口径 v2：公众号/服务号/机器人/系统号/非好友联系人也输出（带类型标签），
                # 只剔除「已删除联系人」和「群里其他人」（群成员缓存 local_type=3 里
                # 没有微信号/备注/好友 flag 高位的纯群陌生人）
                try:
                    for row in con.execute(
                            'SELECT username, local_type, verify_flag, delete_flag,'
                            ' alias, remark, flag, small_head_url FROM "contact"'):
                        u = str(row[0] or "")
                        lt = row[1] or 0
                        alias = (row[4] or "").strip()
                        remark = (row[5] or "").strip()
                        flag = row[6] or 0
                        meta[u] = (lt, row[2] or 0, row[3] or 0, flag, remark)
                        heads[u] = str(row[7] or "").strip()
                        # 群成员缓存(local_type=3)里混着少量真好友（群里的好友）：
                        # 有微信号/备注/好友 flag 高位(0x800000)的保留，
                        # 纯群陌生人（群里其他人）剔除。2026-12-19 实测口径
                        friendish = bool(alias or remark or (flag & 0x800000))
                        if (row[3] or 0) == 1 or (lt == 3 and not friendish):
                            skip.add(u)
                except Exception:
                    skip, meta, heads = set(), {}, {}
    if not ids:
        # 群已单独归入 groups，不能再混进好友行（否则群显示两遍）
        contacts = {u: c for u, c in contacts.items()
                    if u not in skip and not u.endswith("@chatroom")}

    print("[账号目录] %s" % db_dir.parent.name)
    print("[联系人总数] %d" % len(contacts))
    print("[群总数] %d" % (0 if ids else len(groups)))

    if not ids:
        cnt = {}
        for un in list(contacts) + list(groups):
            t = _classify(un, meta)
            cnt[t] = cnt.get(t, 0) + 1
        print("[类型统计] " + " ".join(
            "%s=%d" % (k, cnt[k]) for k in
            ("好友", "联系人", "机器人", "公众号", "小程序", "服务号", "系统", "群") if k in cnt))
        skip_oa = (not ids) and ("--with-oa" not in sys.argv)
        skipped = {}
        for un, c in contacts.items():
            kind = _classify(un, meta)
            if skip_oa and kind in OA_KINDS:
                skipped[kind] = skipped.get(kind, 0) + 1
                continue
            print("%s\t备注=%s\t昵称=%s\t微信号=%s\t类型=%s\t头像=%s" % (
                un, _clean(c.get("remark")), _clean(c.get("nick_name")),
                _clean(c.get("alias")), kind, heads.get(un, "")))
        for un, c in groups.items():
            print("%s\t备注=%s\t昵称=%s\t微信号=\t类型=群\t头像=%s" % (
                un, _clean(c.get("remark")), _clean(c.get("nick_name")), heads.get(un, "")))
        if skipped:
            print("[未获取] " + " ".join("%s=%d" % kv for kv in sorted(skipped.items()))
                  + "（公众号/小程序/服务号默认不获取，--with-oa 可恢复）")
        return 0

    found, missing = [], []
    for i in ids:
        c = contacts.get(i)
        if c is None:
            # 有些号在库里以 alias(微信号) 存，username 是 wxid
            hit = None
            for un, cc in contacts.items():
                if cc.get("alias", "").lower() == i.lower():
                    hit = (un, cc)
                    break
            c = hit[1] if hit else None
            un = hit[0] if hit else i
        else:
            un = i
        if c is None:
            missing.append(i)
            print("[未找到] %s" % i)
            continue
        disp = c.get("remark") or c.get("nick_name") or c.get("alias") or un
        found.append({"input": i, "username": un, "remark": c.get("remark", ""),
                      "nick_name": c.get("nick_name", ""), "alias": c.get("alias", ""),
                      "display": disp})
        print("[命中] %-28s -> 显示名=%s (备注=%s 昵称=%s 微信号=%s)" % (
            i, disp, c.get("remark", ""), c.get("nick_name", ""), c.get("alias", "")))

    print("--- 汇总 ---")
    print("命中 %d / 未找到 %d" % (len(found), len(missing)))
    if missing:
        print("未找到: %s" % ", ".join(missing))
    print("JSON:" + json.dumps(found, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
