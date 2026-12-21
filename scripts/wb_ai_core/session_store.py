# -*- coding: utf-8 -*-
"""多轮会话历史（SQLite，scripts/wb_sessions.db）。

按 session_id 保留最近对话，供 router.ask_ai 注入上下文：
  - 渠道消息：session_id = "渠道:联系人"（channel_base.make_message 生成）
  - 引擎队列：session_id = "账号:对方"（router 从 req 的 account/peer_id 推导）

只记 AI 自动回复成功的来回（user+assistant 成对）；转人工的不入库，
避免人工回复与 AI 历史错位。每会话最多留 KEEP_PER_SESSION 条，旧的自动裁掉。

进程安全：每次操作开独立连接（busy_timeout），托盘/渠道中枢/设置面板可同时读写。
"""
import os
import sqlite3
import threading
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "wb_sessions.db")

KEEP_PER_SESSION = 40  # 每会话最多保留条数
HISTORY_LIMIT = 12     # 注入模型的最近条数（6 轮来回）

_lock = threading.Lock()


def _connect():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS messages("
        "id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "session_id TEXT NOT NULL,"
        "role TEXT NOT NULL,"
        "content TEXT NOT NULL,"
        "ts REAL NOT NULL)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_msg_sid ON messages(session_id, id)")
    return conn


def append(session_id, role, content, ts=None):
    """记一条消息（role: user/assistant），并把该会话裁到最近 KEEP_PER_SESSION 条。"""
    sid = str(session_id or "").strip()
    if not sid:
        return False
    role = "assistant" if str(role) == "assistant" else "user"
    with _lock:
        conn = _connect()
        try:
            conn.execute(
                "INSERT INTO messages(session_id, role, content, ts) VALUES(?,?,?,?)",
                (sid, role, str(content or ""), float(ts or time.time())))
            conn.execute(
                "DELETE FROM messages WHERE session_id=? AND id NOT IN ("
                " SELECT id FROM messages WHERE session_id=? ORDER BY id DESC LIMIT ?)",
                (sid, sid, int(KEEP_PER_SESSION)))
            conn.commit()
            return True
        finally:
            conn.close()


def history(session_id, limit=HISTORY_LIMIT):
    """最近 N 条（旧→新），给 ask_ai 拼上下文。"""
    sid = str(session_id or "").strip()
    if not sid:
        return []
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(
                "SELECT role, content FROM ("
                " SELECT id, role, content FROM messages WHERE session_id=?"
                " ORDER BY id DESC LIMIT ?) ORDER BY id ASC",
                (sid, int(limit)))
            return [{"role": r, "content": c} for r, c in cur.fetchall()]
        finally:
            conn.close()


def clear(session_id=None):
    """清空一个会话；session_id 为空清空全部。返回删除条数。"""
    with _lock:
        conn = _connect()
        try:
            if str(session_id or "").strip():
                cur = conn.execute("DELETE FROM messages WHERE session_id=?",
                                   (str(session_id).strip(),))
            else:
                cur = conn.execute("DELETE FROM messages")
            conn.commit()
            return cur.rowcount or 0
        finally:
            conn.close()


def list_sessions(limit=50):
    """最近活跃的会话列表（面板用）：条数/最后时间/最后一句。"""
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(
                "SELECT session_id, COUNT(*), MAX(ts) FROM messages"
                " GROUP BY session_id ORDER BY MAX(id) DESC LIMIT ?",
                (int(limit),))
            rows = []
            for sid, cnt, ts in cur.fetchall():
                last = conn.execute(
                    "SELECT role, content FROM messages WHERE session_id=?"
                    " ORDER BY id DESC LIMIT 1", (sid,)).fetchone()
                channel, _, contact = str(sid).partition(":")
                rows.append({
                    "session_id": sid,
                    "channel": channel,
                    "contact": contact,
                    "count": int(cnt),
                    "last_ts": float(ts or 0),
                    "last_role": (last or ("", ""))[0],
                    "last_text": (last or ("", ""))[1],
                })
            return rows
        finally:
            conn.close()


def stats():
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute("SELECT COUNT(*), COUNT(DISTINCT session_id) FROM messages")
            total, sessions = cur.fetchone()
            return {"messages": int(total or 0), "sessions": int(sessions or 0)}
        finally:
            conn.close()
