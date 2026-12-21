# -*- coding: utf-8 -*-
"""私聊唤醒器 v3（取代 wx_wake_forwarder）。

盯着队列目录（WB_QUEUE_DIR / wb_accounts.QUEUE_DIR，外部契约固定 runtime_c\\state）里
各渠道的 REQ 文件。一旦有新 REQ 落地，就以曹徽本人身份（lark-cli --as user）给客服鸭
会话发一条飞书私聊唤醒，携带 平台/账号/对方/id/需求摘要。
唤醒模板：【平台+账号-人员+设计需求+待回+时间】（2026-12-17 曹徽定：中间段账号加人员名称，如 飞书-彭聪慧）。

规则（2026-12-14 10:34 曹徽决定）：
- 不发派单群、不用已解散旧群、不用 bot 身份、不做平台定时轮询。
- 同一 id 最多唤醒一次（wake_state.json）。
- 本进程不轮询聊天回复；常驻助理按 id 写回对应 *_ai_response.json。
"""
import json
import os
import re
import shutil
import subprocess
import time

import wb_accounts

# Trae/飞书插件注入的临时凭证会覆盖本机可自动续期的 lark-cli 正式登录态。
# 唤醒器只使用本地可续期授权；BRAND/CONFIG_DIR 等非凭证环境变量保持不动。
CRED_ENV_KEYS = (
    "LARKSUITE_CLI_APP_ID",
    "LARKSUITE_CLI_APP_SECRET",
    "LARKSUITE_CLI_USER_ACCESS_TOKEN",
    "LARKSUITE_CLI_TENANT_ACCESS_TOKEN",
)
for _env_key in CRED_ENV_KEYS:
    os.environ.pop(_env_key, None)
AUTH_ERR_CODES = {"99991677", "99991663", "99991671", "99991668", "99991673"}


def _is_auth_error(data):
    if not isinstance(data, dict):
        return False
    err = data.get("error") or {}
    if err.get("type") in ("authentication", "authorization"):
        return True
    if str(err.get("code") or "") in AUTH_ERR_CODES:
        return True
    return False


def _clean_env():
    env = os.environ.copy()
    for k in CRED_ENV_KEYS:
        env.pop(k, None)
    return env

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.environ.get("WB_QUEUE_DIR") or wb_accounts.QUEUE_DIR
LOG_DIR = BASE_DIR
os.makedirs(STATE_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)
STATE_FILE = os.path.join(STATE_DIR, "wake_state.json")
LOG_FILE = os.path.join(LOG_DIR, "wb_dm_waker.log")
FEISHU_MAP_FILE = os.path.join(BASE_DIR, "feishu_contact_map.json")

CHAT_ID = "oc_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
SEND_AS = "user"
STALE_SECONDS = 180
POLL_SECONDS = 0.5
REQ_SUFFIX = "ai_request.json"
CREATE_NO_WINDOW = 0x08000000


def current_prefixes():
    """监控集动态前缀 + 飞书好友 fb_；异常回退硬编码四渠道。"""
    try:
        return [p for p, _ in wb_accounts.queues()] + ["fb_"]
    except Exception:
        return ["", "wx_work_", "qq_", "fb_"]


def log(msg):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    print(line, flush=True)


def find_cli():
    for cand in ("lark-cli.cmd", "lark-cli.exe", "lark-cli"):
        p = shutil.which(cand)
        if p:
            return p
    return "lark-cli.cmd"


def run_cli(cli, args, timeout=30, _recovered=False):
    env = _clean_env()
    try:
        proc = subprocess.run([cli] + args, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout,
                              creationflags=CREATE_NO_WINDOW, env=env)
    except Exception as e:
        log("CLI exception: %s" % e)
        return False, None
    raw = (proc.stdout or "").strip()
    data = None
    if raw:
        i = raw.find("{")
        if i >= 0:
            try:
                data = json.loads(raw[i:])
            except Exception:
                data = None
    ok = proc.returncode == 0 and isinstance(data, dict) and data.get("ok") is True
    if not ok and _is_auth_error(data) and not _recovered:
        for k in CRED_ENV_KEYS:
            os.environ.pop(k, None)
        log("CLI auth error code=%s, clean injected env and retry once" % str((data.get("error") or {}).get("code") or ""))
        time.sleep(1.5)
        return run_cli(cli, args, timeout=timeout, _recovered=True)
    if not ok:
        log("CLI not ok rc=%s out=%s err=%s" % (proc.returncode, raw[:300], (proc.stderr or "").strip()[:300]))
    return ok, data


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8-sig") as f:
            return set(str(x) for x in (json.load(f).get("woken") or []))
    except Exception:
        return set()


def save_state(ids):
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump({"woken": sorted(ids)[-200:]}, f, ensure_ascii=False, indent=2)
    except Exception as e:
        log("save state failed: %s" % e)


def feishu_name(req):
    """联系人 → 飞书联系人真名（2026-12-19 曹徽要求：发送直接用飞书名，更准确）。
    映射来自设置面板「刷新通讯录」时的自动对应（feishu_contact_map.json：
    by_id=微信号/QQ→飞书名，by_name=显示名→飞书名），对应不上返回空串回退原名。"""
    try:
        with open(FEISHU_MAP_FILE, encoding="utf-8") as f:
            mp = json.load(f)
    except Exception:
        return ""
    by_id = mp.get("by_id") or {}
    by_name = mp.get("by_name") or {}
    peer_id = str(req.get("peer_id") or "").strip()
    if peer_id and by_id.get(peer_id):
        return str(by_id[peer_id])
    names = [str(req.get("peer_name") or "").strip(), str(req.get("peer_label") or "").strip()]
    for nm in names + [re.split(r"[(（]", nm)[0].strip() for nm in names]:
        if nm and by_name.get(nm):
            return str(by_name[nm])
    return ""


def compose(req):
    platform = str(req.get("platform") or "unknown")
    account = str(req.get("account") or "") or "本机账号"
    peer_name = str(req.get("peer_name") or "unknown")
    peer_id = str(req.get("peer_id") or "")
    # 优先用飞书联系人真名（对应不上用原名），原名不同时括注可追溯
    fs = feishu_name(req)
    disp = fs or peer_name
    who = disp + (" (" + peer_id + ")" if peer_id else "")
    if fs and peer_name and peer_name != "unknown" and fs != peer_name:
        who += "（原名：%s）" % peer_name
    design = str(req.get("design_requirement") or req.get("prompt") or "").strip()
    body = req.get("body") or {}
    files = body.get("files") or []
    rid = str(req.get("id") or "")
    ts = float(req.get("ts") or 0)
    when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)) if ts else time.strftime("%Y-%m-%d %H:%M:%S")
    summary = design or "普通待回"
    source = "%s-%s" % (account, disp) if disp and disp != "unknown" else account
    lines = ["【%s+%s+%s+待回+%s】" % (platform, source, summary, when),
             "对方：%s" % who, "ID：%s" % rid]
    if design:
        lines.append("需求：%s" % design)
    if files:
        lines.append("附件：%s" % "、".join(files))
    return "\n".join(lines)


def idempotency_key(rid):
    suffix = rid.rsplit(":", 1)[-1]
    return ("wake-" + suffix)[:50]


def main():
    cli = find_cli()
    log("waker start chat=%s as=%s cli=%s state=%s" % (CHAT_ID, SEND_AS, cli, STATE_DIR))
    woken = load_state()
    while True:
        now = time.time()
        for prefix in current_prefixes():
            req_file = os.path.join(STATE_DIR, prefix + REQ_SUFFIX)
            if not os.path.exists(req_file):
                continue
            try:
                with open(req_file, encoding="utf-8-sig") as f:
                    req = json.load(f)
            except Exception:
                continue
            rid = str(req.get("id") or "")
            if not rid or rid in woken:
                continue
            ts = float(req.get("ts") or 0)
            if ts and now - ts > STALE_SECONDS:
                log("skip stale id=%s" % rid)
                woken.add(rid)
                save_state(woken)
                continue
            text = compose(req)
            ok, data = run_cli(cli, ["im", "+messages-send", "--chat-id", CHAT_ID,
                                     "--as", SEND_AS, "--text", text,
                                     "--idempotency-key", idempotency_key(rid)])
            if ok:
                mid = ((data or {}).get("data") or {}).get("message_id", "")
                log("woke id=%s peer=%s message=%s" % (rid, req.get("peer_name") or "?", mid))
                woken.add(rid)
                save_state(woken)
            elif _is_auth_error(data):
                log("auth failed id=%s, leave REQ for next tick: %s" % (rid, str((data.get("error") or {}).get("code") or "")))
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
