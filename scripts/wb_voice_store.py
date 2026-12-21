# -*- coding: utf-8 -*-
"""语音转写存档守护（微信/QQ 自动客服 · 托盘组件）。

有新语音消息就自动转成文字并存放：
  1) 结构化存档 voice_transcripts.jsonl（时间/平台/账号/会话/发送人/转写文本/来源/状态）
  2) 本日志可读行：🎙️ [账号] 谁 在「会话」 说：<文本>

范围：所有监控账号（微信个人/工作、QQ）的全部会话（私聊+群聊）。
转写：微信 SILK → SenseVoice 离线识别（wx_voice）；
      QQ 优先用消息自带的 voiceText（QQ 客户端转写），没有再离线识别（qq_voice_offline，需点开过）。
开关：各配置 voice_store.enabled（设置面板「语音模型」页），每轮重读即时生效。

只读消息库，不改微信/QQ 任何文件；音频不出本机。
注意：不要给 wx_voice 放 .py 顶替件——wx_voice.pyc 完好且与引擎共享，图纸源码里
      _decode_pcm 的 @staticmethod+self 签名是反编译显示问题，pyc 实际可用。

自测：python wb_voice_store.py --once [--since <unix秒>]   # 跑一轮即退出（--since 回扫）
"""
import argparse
import ctypes
import json
import os
import sys
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

import wb_accounts  # noqa: E402

ARCHIVE = os.path.join(BASE_DIR, "voice_transcripts.jsonl")
STATE = os.path.join(BASE_DIR, "voice_store_state.json")
KEY_CACHE = os.path.join(BASE_DIR, "qq_db_key.json")

POLL = 15          # 轮询周期（秒）
OVERLAP = 60       # 游标回看重叠，防边界漏
SIG_KEEP = 300     # 去重键环形保留条数
MAX_ATTEMPTS = 40  # 可重试失败的重试上限
PENDING_TTL = 24 * 3600  # pending 滞留超时（秒）后落 failed

# 失败原因含这些字样的可重试（音频没落盘/库没连上），其余按终结失败处理
RETRYABLE = ("还没下载", "连不上", "没落到本机", "还没落到本机", "数据是空的")


def log(msg):
    print(msg, flush=True)


def now_str(ts):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


# ---------- 状态（游标/去重/待重试） ----------

def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            s = json.load(f)
        if isinstance(s, dict):
            s.setdefault("cursors", {})
            s.setdefault("sigs", [])
            s.setdefault("pending", {})
            return s
    except Exception:
        pass
    return {"cursors": {}, "sigs": [], "pending": {}}


def save_state(s):
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False)
    os.replace(tmp, STATE)


def sig_seen(s, sig):
    return any(k == sig for k, _ in s["sigs"])


def sig_add(s, sig, ts):
    s["sigs"] = [[k, t] for k, t in s["sigs"] if k != sig]
    s["sigs"].append([sig, ts])
    if len(s["sigs"]) > SIG_KEEP:
        s["sigs"] = s["sigs"][-SIG_KEEP:]


def write_record(rec):
    """终结记录落 jsonl（单写者单行 append，天然原子）。"""
    line = json.dumps(rec, ensure_ascii=False)
    with open(ARCHIVE, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    if rec.get("status") == "ok":
        log("🎙️ [%s] %s 在「%s」 说：%s" % (rec["account"], rec["sender"], rec["chat"], rec["text"]))
    else:
        log("🎙️ [%s] %s 在「%s」 语音转写失败（%s）" % (rec["account"], rec["sender"], rec["chat"], rec.get("reason") or "未知"))


# ---------- 各账号的读库/转写器（懒建，坏了重建） ----------

class Rig(object):
    def __init__(self, acct):
        self.acct = acct
        self.reader = None
        self.asr = None      # 微信 WxVoice / QQ QqVoiceOffline
        self.names = {}      # 微信 chat_username -> 显示名

    def cfg(self):
        return self.acct["cfg"]

    def _db_dir(self):
        return (self.cfg().get("db_read") or {}).get("db_dir") or ""

    def _model_dir(self):
        return (self.cfg().get("voice_to_text") or {}).get("model_dir") or None

    def max_voices(self):
        try:
            return max(1, int(float((self.cfg().get("voice_to_text") or {}).get("max_voices", 3))))
        except Exception:
            return 3

    def get_reader(self):
        """微信 WxDbReader / QQ QqDbReader，异常时重建。"""
        if self.reader is not None:
            try:
                if self.acct["platform"] == "qq":
                    self.reader.refresh()  # 文件没变就跳过，变了才重新解密
                return self.reader
            except Exception as e:
                log("⚠️ [语音转写存档] %s 读库刷新失败（%s），重建" % (self.acct["label"], e))
                self.close()
        try:
            if self.acct["platform"] == "wechat":
                import wx_db_read
                self.reader = wx_db_read.WxDbReader(self._db_dir()).open()
            else:
                import qq_db_read
                uin = (self.cfg().get("db_read") or {}).get("uin") or ""
                self.reader = qq_db_read.QqDbReader(
                    self._db_dir(), uin, key_cache=KEY_CACHE).open()
            return self.reader
        except Exception as e:
            log("⚠️ [语音转写存档] %s 连消息库失败：%s" % (self.acct["label"], e))
            self.reader = None
            return None

    def get_asr(self):
        if self.asr is not None:
            return self.asr
        try:
            if self.acct["platform"] == "wechat":
                import wx_voice
                self.asr = wx_voice.WxVoice(self._db_dir(), model_dir=self._model_dir(), log=log)
            else:
                import qq_voice_offline
                self.asr = qq_voice_offline.QqVoiceOffline(model_dir=self._model_dir(), log=log)
            return self.asr
        except Exception as e:
            log("⚠️ [语音转写存档] %s 载入转写模块失败：%s" % (self.acct["label"], e))
            return None

    def transcribe(self, item):
        """转一条语音 → (text, why)。重试前清失败缓存，否则永远拿旧失败。"""
        asr = self.get_asr()
        if asr is None:
            return "", "转写模块没载入"
        if self.acct["platform"] == "wechat":
            key = (item["chat_id"], int(item["msg_id"]))
            asr._cache.pop(key, None)
            return asr.transcribe(item["chat_id"], item["msg_id"], item.get("svr_id") or "")
        key = str(item.get("voice_file") or "").strip()
        asr._cache.pop(key, None)
        return asr.transcribe_by_name(key)

    def close(self):
        for obj in (self.reader, self.asr):
            try:
                if obj is not None:
                    obj.close()
            except Exception:
                pass
        self.reader = None
        self.asr = None


RIGS = {}


def rig_of(acct):
    r = RIGS.get(acct["id"])
    if r is None:
        r = RIGS[acct["id"]] = Rig(acct)
    r.acct = acct  # 每轮刷新配置引用
    return r


# ---------- 扫描：把新语音收成待转写条目 ----------

def scan_wechat(rig, since):
    r = rig.get_reader()
    if r is None:
        return None
    items = []
    try:
        names = {c["username"]: c["name"] for c in r.chats()}
        msgs = r.new_messages(since)
    except Exception as e:
        log("⚠️ [语音转写存档] %s 扫消息失败：%s" % (rig.acct["label"], e))
        return None
    for m in msgs:
        if str(m.get("kind")) != "34":
            continue
        chat_id = m.get("chat_username") or ""
        items.append({
            "sig": "wx:%s:%s" % (chat_id, m.get("local_id")),
            "ts": int(m.get("ts") or 0),
            "platform": "wechat",
            "account": rig.acct["label"],
            "chat": names.get(chat_id, chat_id),
            "chat_id": chat_id,
            "msg_id": m.get("local_id"),
            "svr_id": m.get("server_id") or "",
            "sender": m.get("sender") or "",
            "voice_file": "",
            "voice_text": "",
        })
    return items


def scan_qq(rig, since):
    r = rig.get_reader()
    if r is None:
        return None
    items = []
    try:
        msgs = r.recent_messages(since)
    except Exception as e:
        log("⚠️ [语音转写存档] %s 扫消息失败：%s" % (rig.acct["label"], e))
        return None
    for m in msgs:
        if str(m.get("kind")) != "4":
            continue
        chat_id = m.get("chat_key") or ""
        try:
            chat = r.chat_name(chat_id)
        except Exception:
            chat = chat_id
        items.append({
            "sig": "qq:%s:%s" % (chat_id, m.get("id")),
            "ts": int(m.get("ts") or 0),
            "platform": "qq",
            "account": rig.acct["label"],
            "chat": chat,
            "chat_id": chat_id,
            "msg_id": m.get("id"),
            "svr_id": "",
            "sender": m.get("sender") or "",
            "voice_file": m.get("voice_file") or "",
            "voice_text": (m.get("voice_text") or "").strip(),
        })
    return items


def base_record(item, status, text="", source="", reason=""):
    return {
        "ts": item["ts"],
        "time": now_str(item["ts"]),
        "platform": item["platform"],
        "account": item["account"],
        "chat": item["chat"],
        "chat_id": item["chat_id"],
        "msg_id": item["msg_id"],
        "sender": item["sender"],
        "text": text,
        "source": source,
        "status": status,
        "reason": reason,
    }


def is_retryable(why):
    return any(k in (why or "") for k in RETRYABLE)


# ---------- 单轮处理 ----------

def process_account(state, acct, since, budget):
    """返回本轮推进到的时间戳；扫库失败返回 None（游标不动）。"""
    rig = rig_of(acct)
    is_qq = acct["platform"] == "qq"
    items = scan_qq(rig, since) if is_qq else scan_wechat(rig, since)
    if items is None:
        return None
    advanced = since + OVERLAP
    for it in items:
        advanced = max(advanced, it["ts"])
        it["acct_id"] = acct["id"]
        if sig_seen(state, it["sig"]):
            continue
        sig_add(state, it["sig"], it["ts"])
        # QQ 自带转写直接落档，不占 ASR 预算
        if it["voice_text"]:
            write_record(base_record(it, "ok", text=it["voice_text"], source="qq_voicetext"))
            continue
        if budget[0] <= 0:
            state["pending"][it["sig"]] = {"attempts": 0, "first_seen": it["ts"], "item": it}
            continue
        budget[0] -= 1
        text, why = rig.transcribe(it)
        if text:
            write_record(base_record(it, "ok", text=text, source="sensevoice"))
        elif is_retryable(why):
            state["pending"][it["sig"]] = {"attempts": 1, "first_seen": it["ts"], "item": it}
        else:
            write_record(base_record(it, "failed", source="sensevoice", reason=why))
    return advanced


def retry_pending(state, budget):
    done = []
    for sig, p in state["pending"].items():
        if budget[0] <= 0:
            break
        item = p["item"]
        age = time.time() - p.get("first_seen", item["ts"])
        if p.get("attempts", 0) >= MAX_ATTEMPTS or age > PENDING_TTL:
            write_record(base_record(item, "failed", source="sensevoice",
                                     reason="重试超限（%d 次 / %.0f 小时）" % (p.get("attempts", 0), age / 3600)))
            done.append(sig)
            continue
        rig = rig_of(_acct_index.get(item.get("acct_id")) or _fallback_acct(item))
        budget[0] -= 1
        text, why = rig.transcribe(item)
        if text:
            write_record(base_record(item, "ok", text=text, source="sensevoice"))
            done.append(sig)
        elif is_retryable(why):
            p["attempts"] = p.get("attempts", 0) + 1
        else:
            write_record(base_record(item, "failed", source="sensevoice", reason=why))
            done.append(sig)
    for sig in done:
        state["pending"].pop(sig, None)


_acct_index = {}


def _fallback_acct(item):
    """pending 条目找不到账号时的保底（只影响转写器重建，不影响落档）。"""
    return {"id": item.get("acct_id") or item["account"], "platform": item["platform"],
            "label": item["account"], "cfg": {"db_read": {"db_dir": ""}, "voice_to_text": {}}}


def run_round(state, accounts):
    global _acct_index
    _acct_index = {a["id"]: a for a in accounts}
    for acct in accounts:
        vs = (acct["cfg"].get("voice_store") or {}).get("enabled", True)
        if not vs:
            continue
        budget = [rig_of(acct).max_voices()]
        cursor = state["cursors"].get(acct["id"])
        if cursor is None:
            state["cursors"][acct["id"]] = int(time.time())  # 首见：从现在起，不回填历史
            continue
        advanced = process_account(state, acct, cursor - OVERLAP, budget)
        if advanced is not None:
            state["cursors"][acct["id"]] = max(cursor, advanced)
        retry_pending(state, budget)


def main():
    ap = argparse.ArgumentParser(description="语音转写存档守护")
    ap.add_argument("--once", action="store_true", help="跑一轮即退出（自测用）")
    ap.add_argument("--since", type=float, default=0, help="把游标设到该时刻再扫（回扫验证用）")
    args = ap.parse_args()

    if os.name == "nt":
        # use_last_error + ctypes.get_last_error() 才拿得到 CreateMutexW 的 183
        # （windll.kernel32.GetLastError 会被 ctypes 内部调用覆盖，判重会失效）
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW(None, False, "Global\\wb_voice_store_single_instance")
        if ctypes.get_last_error() == 183:
            return 0  # 已有实例在跑

    state = load_state()
    if args.since:
        for acct in wb_accounts.scan_accounts():
            state["cursors"][acct["id"]] = int(args.since)

    log("🎙️ 语音转写存档守护已启动（每 %d 秒扫一次，存档 %s）" % (POLL, ARCHIVE))
    while True:
        try:
            accounts = [a for a in wb_accounts.scan_accounts()
                        if a["cfg"].get("monitoring_enabled", True)]
            run_round(state, accounts)
            save_state(state)
        except Exception as e:
            log("⚠️ [语音转写存档] 本轮异常：%s" % e)
        if args.once:
            break
        time.sleep(POLL)
    for rig in RIGS.values():
        rig.close()
    return 0


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    raise SystemExit(main())
