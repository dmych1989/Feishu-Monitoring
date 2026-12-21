# -*- coding: utf-8 -*-
"""企业微信客服（微信客服 kf）渠道：sync_msg 轮询收消息 + send_msg 回消息。

⚠ 与豆包协作 Agent 的 node 版 wecom-kf-bot 互斥：检测到 node 轮询在跑时本适配器
  自动避让（不收不发），防止双回复；面板可提示用户二选一。默认 enabled=false。

配置（wb_channels.json channels.wecom_kf）：
  corp_id / corp_secret  企微企业应用凭证
  open_kfid              微信客服账号
  system                 本渠道追加人设
"""
import time

import requests

from ..channel_base import ChannelBase, make_message


def _node_kf_running():
    """豆包 node 版 wecom-kf-bot（poll.js）是否在跑。"""
    try:
        import psutil
        for p in psutil.process_iter(["name", "cmdline"]):
            try:
                cmd = " ".join(p.info.get("cmdline") or [])
            except Exception:
                continue
            if "wecom-kf-bot" in cmd or ("poll.js" in cmd and "node" in (p.info.get("name") or "").lower()):
                return True
    except Exception:
        pass
    return False


class WeComKfChannel(ChannelBase):
    name = "wecom_kf"
    label = "企业微信客服"

    def __init__(self, cfg):
        super().__init__(cfg)
        self._token = ""
        self._token_exp = 0.0
        self._cursor = ""
        self._warmed = False  # 首轮只拉游标不回放历史
        self._start_ts = time.time()

    def _access_token(self):
        if self._token and time.time() < self._token_exp:
            return self._token
        r = requests.get(
            "https://qyapi.weixin.qq.com/cgi-bin/gettoken",
            params={"corpid": self._str("corp_id"), "corpsecret": self._str("corp_secret")},
            timeout=15,
        )
        j = r.json() or {}
        if j.get("errcode") not in (0, None):
            raise RuntimeError("取企微令牌失败 errcode=%s %s" % (j.get("errcode"), j.get("errmsg")))
        self._token = j.get("access_token") or ""
        self._token_exp = time.time() + max(60, int(j.get("expires_in") or 7200) - 300)
        return self._token

    def poll(self):
        if not self.enabled:
            return []
        if _node_kf_running():
            # 互斥避让：node 版在跑就不收（只提示一次/轮），由用户二选一
            self.log("检测到 node 版 wecom-kf-bot 在跑，原生适配器避让（防双回复）")
            return []
        if not (self._str("corp_id") and self._str("corp_secret") and self._str("open_kfid")):
            return []
        out = []
        has_more = 1
        while has_more:
            r = requests.post(
                "https://qyapi.weixin.qq.com/cgi-bin/kf/sync_msg",
                params={"access_token": self._access_token()},
                json={"cursor": self._cursor, "token": "", "open_kfid": self._str("open_kfid"),
                      "voice_format": 1},
                timeout=20,
            )
            j = r.json() or {}
            if j.get("errcode") not in (0, None):
                if j.get("errcode") == 95000:  # cursor 失效，重置重来
                    self._cursor = ""
                    continue
                raise RuntimeError("sync_msg 失败 errcode=%s %s" % (j.get("errcode"), j.get("errmsg")))
            self._cursor = j.get("next_cursor") or self._cursor
            has_more = int(j.get("has_more") or 0)
            for m in j.get("msg_list") or []:
                if str(m.get("msgtype") or "") != "text":
                    continue
                text = ((m.get("text") or {}).get("content") or "").strip()
                if not text:
                    continue
                # 只处理本进程启动后的新消息（首轮/历史不回放）
                if float(m.get("createtime") or 0) < self._start_ts - 5:
                    continue
                if not self._warmed:
                    continue
                out.append(make_message(
                    self.name,
                    m.get("external_userid") or "",
                    text,
                    message_id=str(m.get("msgid") or ""),
                ))
            self._warmed = True
        return out

    def send(self, contact, text, in_reply_to=None):
        r = requests.post(
            "https://qyapi.weixin.qq.com/cgi-bin/kf/send_msg",
            params={"access_token": self._access_token()},
            json={"touser": str(contact), "open_kfid": self._str("open_kfid"),
                  "msgtype": "text", "text": {"content": str(text)}},
            timeout=20,
        )
        j = r.json() or {}
        ok = j.get("errcode") in (0, None)
        if not ok:
            self.log("send_msg 失败 errcode=%s %s" % (j.get("errcode"), j.get("errmsg")))
        return ok

    def health(self):
        if not self.enabled:
            return (False, "未启用")
        if _node_kf_running():
            return (False, "与 node 版 wecom-kf-bot 冲突（已避让，请二选一）")
        if not (self._str("corp_id") and self._str("corp_secret") and self._str("open_kfid")):
            return (False, "缺凭证配置")
        try:
            self._access_token()
            return (True, "凭证有效")
        except Exception as e:
            return (False, str(e)[:80])
