# -*- coding: utf-8 -*-
"""
发送增强模块 —— 融合 Mirra 的 4 项工程优势，供引擎/脚本按需调用。

设计原则：
  1. 纯标准库，零新依赖；不 import 引擎任何模块，避免耦合。
  2. 全部为无副作用函数或回调注入式，不改生产 pyc 也能单独用。
  3. 幂等键和闸门状态落盘用 JSON，线程安全靠文件锁（Windows msvcrt）。

四项能力：
  A. humanized_chunks()  —— 拟人化分块打字（优势1）
  B. BeforeSendGate      —— 发送前可插拔回调闸门 + 撤销（优势4）
  C. IdempotencyLedger   —— 幂等键台账，防重试重复发送（优势5/幂等键）
  D. geometry_direction()—— 气泡几何方向判定（优势2），对齐现有 direction_fusion

作者注：现役引擎跑 pyc（E:/Soft/feishu/scripts/），本模块改动不触发引擎自动生效。
        要接入 send_reply_instant，需改源码后重新编译 pyc，见 SKILL.md 接入章节。
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import random
import re
import tempfile
import threading
import time
from typing import Callable, Iterable, Optional

# ---------------------------------------------------------------------------
# A. 拟人化分块打字（优势 1）
# ---------------------------------------------------------------------------

# 句末标点/换行 → 强制断点（对齐 Mirra SENTENCE_END = /[。！？!?\n]/）
_HARD_BREAK = re.compile(r"(?<=[。！？!?\n])")
# 逗号/顿号/分号/冒号 → 软断点（对齐 Mirra CLAUSE_END = /[，、；：,;:]/）
_SOFT_BREAK = re.compile(r"(?<=[，、；：,;:])")

# Mirra 实测参数：默认字速 5000 字/分、上限 6000、下限 60；
# 每块粘贴固定开销 10ms（HUMANIZED_CHUNK_INPUT_OVERHEAD_MS）。
DEFAULT_CPM = 5000
MAX_CPM = 6000
MIN_CPM = 60
INPUT_OVERHEAD_MS = 10


def humanized_chunks(text: str, min_chars: int = 2, max_chars: int = 4,
                     rng: Optional[random.Random] = None) -> list[str]:
    """把回复切成 2~4 字的块，遇标点优先断开。

    Mirra 的原算法：按 2~4 字随机分块，标点处断，块间按字速加 0.82~1.18 抖动延迟。
    这里只做分块；延迟由 chunk_delay() 给，注入动作由调用方回调执行。

    >>> c = humanized_chunks("你好，在吗？有的。", rng=random.Random(1))
    >>> "".join(c) == "你好，在吗？有的。"
    True
    """
    if not text:
        return []
    rng = rng or random.Random()
    # 先按硬断点切开，再在每句内部按软断点和随机字数切
    pieces: list[str] = []
    for sentence in _HARD_BREAK.split(text):
        if not sentence:
            continue
        for clause in _SOFT_BREAK.split(sentence):
            if not clause:
                continue
            i = 0
            while i < len(clause):
                step = rng.randint(min_chars, max_chars)
                pieces.append(clause[i:i + step])
                i += step
    # 合并只有标点的孤立块到前一块，避免单独粘贴一个"，"（拟人度反而更低）
    merged: list[str] = []
    for p in pieces:
        if not p:
            continue
        if merged and re.fullmatch(r"[，,、。！？；!?;\n]+", p):
            merged[-1] += p
        else:
            merged.append(p)
    return merged


def chunk_delay(base_seconds: float, rng: Optional[random.Random] = None,
                jitter: float = 0.18) -> float:
    """块间延迟 = 基准 × (1 ± jitter)，默认 ±18%，对齐 Mirra 的 0.82~1.18。"""
    rng = rng or random.Random()
    return max(0.0, base_seconds * (1.0 + rng.uniform(-jitter, jitter)))


def cpm_delay(chars: int, chars_per_minute: int = DEFAULT_CPM,
              rng: Optional[random.Random] = None) -> float:
    """块延迟（秒），对齐 Mirra resolveHumanizedTypingDelayMs 原式：

    延迟 = 字数 × 60000ms × (0.82~1.18 抖动) / cpm − 10ms 固定粘贴开销
    cpm 夹在 [60, 6000]，默认 5000（Mirra DEFAULT_TYPING_SPEED_CHARS_PER_MINUTE）。
    """
    rng = rng or random.Random()
    cpm = min(MAX_CPM, max(MIN_CPM, int(chars_per_minute)))
    return max(0.0, chunk_delay(chars * 60.0 / cpm, rng) - INPUT_OVERHEAD_MS / 1000.0)


def humanized_send(text: str, write_cb: Callable[[str], None],
                   paste_cb: Callable[[], None],
                   chars_per_minute: int = DEFAULT_CPM,
                   rng: Optional[random.Random] = None,
                   sleep_cb: Callable[[float], None] = time.sleep,
                   restore_full_text: bool = True) -> list[str]:
    """拟人化分块粘贴主函数，逐块序列对齐 Mirra pasteTextAtScreenPoint：

    每块 = 写剪贴板 → 等 10ms → Ctrl+V 粘贴 → 按字速延迟（含抖动、扣固定开销）；
    全部块粘完后把全文写回剪贴板（Mirra 同款，避免剪贴板只剩最后一块）。

    write_cb(chunk)  把一块文本写入剪贴板（调用方用安全原子写入）
    paste_cb()       执行一次 Ctrl+V（调用方保证前台窗口正确）
    sleep_cb(sec)    可注入，便于测试时不真的 sleep
    注意：分块阶段只粘贴不发送；Enter 由调用方在全部块完成后按一次（接入铁律）。
    返回实际发出的块列表，便于审计。
    """
    rng = rng or random.Random()
    sent: list[str] = []
    for chunk in humanized_chunks(text, rng=rng):
        write_cb(chunk)
        sleep_cb(INPUT_OVERHEAD_MS / 1000.0)
        paste_cb()
        sent.append(chunk)
        sleep_cb(cpm_delay(len(chunk), chars_per_minute, rng))
    if restore_full_text and sent:
        write_cb(text)
    return sent


# ---------------------------------------------------------------------------
# B. 发送前可插拔闸门 + 撤销（优势 4）
# ---------------------------------------------------------------------------

class BeforeSendGate:
    """回调式发送闸门。注册 N 个 check(target, context) -> (bool, reason)，
    全部通过才发；任一失败返回拒发原因。比硬编码闸门好扩展：加规则不改引擎。

    用法：
        gate = BeforeSendGate()
        gate.add(check_topbar_is_target)
        gate.add(check_not_self)
        ok, reason = gate.verify(target, ctx)
        if not ok: ...  # 拒发并交人工
    """
    def __init__(self) -> None:
        self._checks: list[Callable[[str, dict], tuple[bool, str]]] = []

    def add(self, check: Callable[[str, dict], tuple[bool, str]]) -> "BeforeSendGate":
        self._checks.append(check)
        return self

    def verify(self, target: str, context: Optional[dict] = None) -> tuple[bool, str]:
        context = context or {}
        for check in self._checks:
            try:
                ok, reason = check(target, context)
            except Exception as exc:  # 闸门自身异常一律拒发，fail-closed
                return False, f"闸门异常: {exc}"
            if not ok:
                return False, reason
        return True, "ok"


def make_undo_payload(text_length: int, clear_keys: Optional[Iterable[str]] = None) -> dict:
    """构造撤销载荷：条件变化时在按 Enter 前清空输入框。

    clear_keys 默认是 Ctrl+A + Backspace（对应 SKILL.md 里 QQ 输入框的清残留做法）。
    返回 dict 交给调用方用 keybd_event 执行，本模块不碰键盘。
    """
    return {
        "action": "undo_before_send",
        "clear_keys": list(clear_keys) if clear_keys else ["CTRL+A", "BACKSPACE"],
        "cleared_chars": text_length,
        "ts": time.time(),
    }


# ---------------------------------------------------------------------------
# C. 幂等键台账（优势 5）
# ---------------------------------------------------------------------------

_PROCESS_MUTEXES: dict[str, threading.RLock] = {}
_PROCESS_MUTEX_GUARD = threading.Lock()


def _get_process_mutex(lock_path: str) -> threading.RLock:
    """同一 lock 路径的所有 Ledger 实例共用一把进程内锁。"""
    with _PROCESS_MUTEX_GUARD:
        if lock_path not in _PROCESS_MUTEXES:
            _PROCESS_MUTEXES[lock_path] = threading.RLock()
        return _PROCESS_MUTEXES[lock_path]


class IdempotencyLedger:
    """发送层幂等键。同一 key 只记一次；重试先查，命中即跳过。

    落盘 JSON：{key: {"target":..., "ts":..., "digest":...}}
    并发安全：进程内 threading.RLock + 跨进程文件独占锁（msvcrt/LK_LOCK 或
    fcntl/flock）。claim 的「读-判-写」全程持锁，避免并发下重复领取。
    """
    def __init__(self, path: str, max_age_seconds: int = 86400 * 7) -> None:
        self.path = path
        self.max_age = max_age_seconds
        self._lock_path = os.path.abspath(path) + ".lock"
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        # 同一进程内多个 Ledger 实例指向同一文件时，共用一把进程内锁
        self._mutex = _get_process_mutex(self._lock_path)

    @staticmethod
    def make_key(req_id: str, target: str, content: str) -> str:
        raw = f"{req_id}\x00{target}\x00{content}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    @contextlib.contextmanager
    def _exclusive(self):
        """进程内锁 + 文件独占锁，缺省超时 5 秒防死锁。"""
        with self._mutex:
            fh = None
            try:
                fh = open(self._lock_path, "a+b")
                fh.seek(0)
                if os.name == "nt":
                    import msvcrt
                    for _ in range(50):  # 50 × 0.1s = 5s
                        try:
                            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                            break
                        except OSError:
                            time.sleep(0.1)
                    else:
                        raise TimeoutError("幂等锁等待超时(5s)")
                else:
                    import fcntl
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
                yield
            finally:
                if fh is not None:
                    try:
                        fh.seek(0)
                        if os.name == "nt":
                            import msvcrt
                            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                        else:
                            import fcntl
                            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                    except Exception:
                        pass
                    try:
                        fh.close()
                    except OSError:
                        pass

    def _read(self) -> dict:
        if not os.path.exists(self.path):
            return {}
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _write(self, data: dict) -> None:
        fd, tmp = tempfile.mkstemp(prefix=".idemp_", dir=os.path.dirname(self.path))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    def purge_expired(self, data: dict) -> dict:
        now = time.time()
        return {k: v for k, v in data.items()
                if isinstance(v, dict) and now - float(v.get("ts", 0)) <= self.max_age}

    def seen(self, key: str) -> bool:
        with self._exclusive():
            return key in self.purge_expired(self._read())

    def claim(self, key: str, target: str, content: str) -> bool:
        """原子占位：返回 True 表示首次领取、可以发送；False 表示已发过、跳过。"""
        with self._exclusive():
            data = self.purge_expired(self._read())
            if key in data:
                return False
            data[key] = {
                "target": target,
                "digest": hashlib.sha256(content.encode("utf-8")).hexdigest()[:16],
                "ts": time.time(),
            }
            self._write(data)
            return True

    def release(self, key: str) -> None:
        """发送失败时撤销占位，允许真正重试。"""
        with self._exclusive():
            data = self._read()
            if key in data:
                del data[key]
                self._write(data)


# ---------------------------------------------------------------------------
# D. 气泡几何方向判定（优势 2）
# ---------------------------------------------------------------------------

def geometry_direction(box_left: float, box_right: float,
                       chat_start_x: float, width: float,
                       thin_left: float = 0.42, thin_right: float = 0.58) -> dict:
    """按气泡中心在聊天区的相对位置判方向。

    对齐现有 direction_fusion.geometry_evidence：
      rel < 0.42  好友（incoming）
      rel > 0.58  我方（outgoing）
      中间模糊带 → pending，置信度 0.35
    返回 dict：{"role":..., "confidence":..., "rel":..., "reason":...}
    """
    try:
        chat_w = max(1.0, float(width) - float(chat_start_x))
        center = (float(box_left) + float(box_right)) / 2.0
        rel = (center - float(chat_start_x)) / chat_w
    except (TypeError, ValueError):
        return {"role": "pending", "confidence": 0.0, "rel": None, "reason": "参数无效"}

    if rel < thin_left:
        conf = min(0.9, 0.65 + (thin_left - rel))
        return {"role": "incoming", "confidence": round(conf, 3), "rel": round(rel, 3),
                "reason": f"气泡相对位置={rel:.3f}(左)"}
    if rel > thin_right:
        conf = min(0.9, 0.65 + (rel - thin_right))
        return {"role": "outgoing", "confidence": round(conf, 3), "rel": round(rel, 3),
                "reason": f"气泡相对位置={rel:.3f}(右)"}
    role = "incoming" if rel < 0.5 else "outgoing"
    return {"role": role, "confidence": 0.35, "rel": round(rel, 3),
            "reason": f"气泡相对位置={rel:.3f}(中间模糊带)"}


# ---------------------------------------------------------------------------
# 自测
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import doctest
    r = doctest.testmod(verbose=False)
    print(f"doctest: {r.attempted} run, {r.failed} failed")

    # A 分块
    rng = random.Random(42)
    text = "你好，这个方案我看过了，没问题。明天上午十点发你，好吗？"
    chunks = humanized_chunks(text, rng=rng)
    assert "".join(chunks) == text, "分块后必须无损还原"
    print(f"分块 {len(chunks)} 段: {chunks}")

    # A2 Mirra 参数对齐：默认字速 5000、夹取 [60,6000]、块延迟含 10ms 开销扣除
    d = cpm_delay(2, chars_per_minute=DEFAULT_CPM, rng=random.Random(7))
    assert 0.0 < d < 0.1, d
    assert cpm_delay(2, chars_per_minute=99999, rng=random.Random(7)) == \
        cpm_delay(2, chars_per_minute=MAX_CPM, rng=random.Random(7)), "超上限必须夹到 6000"
    writes: list[str] = []
    pasted: list[int] = []
    sent = humanized_send("好的，收到。", writes.append, lambda: pasted.append(1),
                          rng=random.Random(7), sleep_cb=lambda s: None)
    assert writes == sent + ["好的，收到。"], "末块后必须把全文写回剪贴板"
    assert pasted == [1] * len(sent), "每块恰好粘贴一次，不多发"
    print(f"拟人化: {len(sent)} 块粘贴 + 全文还原，块延迟基准={d:.3f}s")

    # B 闸门
    gate = BeforeSendGate()
    gate.add(lambda t, c: (t in c.get("whitelist", []), "目标不在白名单"))
    gate.add(lambda t, c: (c.get("topbar") == t, "顶栏非目标"))
    ok, why = gate.verify("张三", {"whitelist": ["张三"], "topbar": "张三"})
    assert ok, why
    ok2, why2 = gate.verify("李四", {"whitelist": ["张三"], "topbar": "张三"})
    assert not ok2 and why2 == "目标不在白名单"
    print(f"闸门: 白名单内={ok}, 白名单外拒发={why2}")

    # C 幂等
    with tempfile.TemporaryDirectory() as td:
        led = IdempotencyLedger(os.path.join(td, "idem.json"))
        k = led.make_key("REQ#3540", "张三", "明天见")
        assert led.claim(k, "张三", "明天见") is True
        assert led.claim(k, "张三", "明天见") is False, "重复 key 必须被拒"
        led.release(k)
        assert led.claim(k, "张三", "明天见") is True, "release 后应可重发"
        print("幂等键: 首次领取/重复拒发/释放重发 全通过")

    # D 几何
    d_in = geometry_direction(120, 260, 200, 900)
    d_out = geometry_direction(700, 850, 200, 900)
    d_mid = geometry_direction(500, 560, 200, 900)
    assert d_in["role"] == "incoming", d_in
    assert d_out["role"] == "outgoing", d_out
    assert d_mid["confidence"] == 0.35, d_mid
    print(f"几何: 左={d_in['role']}, 右={d_out['role']}, 中间={d_mid['role']}({d_mid['confidence']})")

    print("ALL OK")
