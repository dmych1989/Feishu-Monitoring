# -*- coding: utf-8 -*-
"""媒体存档调用发送通道（2026-12-18 新增规则）：图片/语音转写直接调用发送到飞书。

图片自动解密保存由 wb_media_store.py 负责（media_archive.jsonl + media_store\）；
语音自动转文字由 wb_voice_store.py 负责（voice_transcripts.jsonl）。
本脚本把两者「直接调用发送到飞书」：

    python wb_media_send.py --list                     # 看最近存档（图片+语音）
    python wb_media_send.py --image <id|成品路径>       # 发解密后的图片到飞书
    python wb_media_send.py --voice <序号|msg_id>       # 发语音转写文本到飞书

默认发到客服鸭会话（曹徽 --as user），--chat-id 可换目标会话。
发微信/QQ 图片不用本脚本：拿 media_archive.jsonl 的 path 走 wx_send_image / QQ 发送。
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ARCHIVE = os.path.join(BASE_DIR, "media_archive.jsonl")
VOICE = os.path.join(BASE_DIR, "voice_transcripts.jsonl")
# 客服鸭会话（同 wb_dm_waker）
DEFAULT_CHAT = "oc_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
CLI_NAME = "lark-cli"


def log(msg):
    print(msg, flush=True)


def find_cli():
    p = os.environ.get("LARK_CLI") or shutil.which(CLI_NAME)
    if p:
        return p
    fixed = r"C:\Users\Administrator\.workbuddy\bin\lark-cli.exe"
    return fixed if os.path.exists(fixed) else None


def run_cli(args, cwd=None):
    cli = find_cli()
    if not cli:
        raise RuntimeError("lark-cli 不存在，查看 lark-setup 技能安装")
    p = subprocess.run([cli] + args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=cwd or BASE_DIR,
                       creationflags=0x08000000 if os.name == "nt" else 0)  # CREATE_NO_WINDOW，防弹黑框
    out = (p.stdout or "").strip()
    if p.returncode != 0 and "authorization" not in out and "missing_scope" not in out:
        raise RuntimeError("lark-cli 失败: %s" % out[:300])
    return out


def send_text(chat_id, text):
    out = run_cli(["im", "+messages-send", "--chat-id", chat_id, "--as", "user", "--text", text])
    log("✅ 文本已发飞书 %s：%s" % (chat_id, text[:60]))
    return out


def send_file(chat_id, path):
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        raise RuntimeError("文件不存在: %s" % path)
    out = run_cli(["im", "+messages-send", "--chat-id", chat_id, "--as", "user", "--file", os.path.basename(path)],
                  cwd=os.path.dirname(path))
    log("✅ 文件已发飞书 %s：%s" % (chat_id, path))
    return out


def read_jsonl(path):
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    pass
    except OSError:
        pass
    return rows


def cmd_list(n):
    imgs = [r for r in read_jsonl(ARCHIVE) if r.get("status") == "ok"][-n:]
    vcs = [r for r in read_jsonl(VOICE) if r.get("status") == "ok"][-n:]
    log("—— 图片存档（新→旧）——")
    for r in reversed(imgs):
        log("[%s] %s %s 在「%s」 %s  %s" % (r.get("id", "")[:12], r.get("time", ""),
                                            r.get("sender") or "未知", r.get("chat") or "未知",
                                            r.get("path", ""), ""))
    log("—— 语音转写（新→旧）——")
    for i, r in enumerate(reversed(vcs), 1):
        log("#%d [%s] %s %s 在「%s」 说：%s" % (i, r.get("time", ""), r.get("account", ""),
                                              r.get("sender") or "未知", r.get("chat") or "未知",
                                              r.get("text", "")))


def cmd_image(key, chat_id):
    rows = [r for r in read_jsonl(ARCHIVE) if r.get("status") == "ok"]
    path = key if os.path.isfile(key) else ""
    if not path:
        hit = [r for r in rows if r.get("id") == key.lower() or r.get("id", "").startswith(key.lower())]
        if not hit:
            raise RuntimeError("没找到图片存档 id=%s（--list 看看）" % key)
        path = hit[-1]["path"]
    send_file(chat_id, path)


def cmd_voice(key, chat_id):
    rows = [r for r in read_jsonl(VOICE) if r.get("status") == "ok"]
    if not rows:
        raise RuntimeError("voice_transcripts.jsonl 没有可用转写")
    hit = None
    if key.isdigit() and 1 <= int(key) <= len(rows):
        hit = rows[-int(key)]          # 1 = 最新一条
    else:
        cand = [r for r in rows if str(r.get("msg_id")) == key or key in (r.get("text") or "")]
        if cand:
            hit = cand[-1]
    if hit is None:
        raise RuntimeError("没找到语音转写 %s（--list 看看）" % key)
    text = "🎙️【语音转写】%s %s 在「%s」 说：%s" % (
        hit.get("time", ""), hit.get("sender") or "未知", hit.get("chat") or "未知", hit.get("text", ""))
    send_text(chat_id, text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true", help="看最近存档（图片+语音）")
    ap.add_argument("--image", help="发解密后的图片（id 或成品路径）到飞书")
    ap.add_argument("--voice", help="发语音转写文本（序号 1=最新 或 msg_id）到飞书")
    ap.add_argument("--chat-id", default=DEFAULT_CHAT, help="目标飞书会话（默认客服鸭会话）")
    ap.add_argument("-n", type=int, default=20, help="--list 条数")
    args = ap.parse_args()
    if args.list:
        cmd_list(args.n)
    elif args.image:
        cmd_image(args.image, args.chat_id)
    elif args.voice:
        cmd_voice(args.voice, args.chat_id)
    else:
        ap.print_help()
        sys.exit(2)


if __name__ == "__main__":
    main()
