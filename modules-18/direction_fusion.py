# Source Generated with Decompyle++
# File: C:\Users\Administrator\.workbuddy\skills\自动微信QQ客服\scripts\direction_fusion.pyc (Python 3.12)

'''
方向判定多证据融合 + 待确认暂存队列
================================================================================
从 QIQI-WeChatBot 8.99 字节码反汇编中提炼的两个核心机制，按全自研方式重新实现：

  1) resolve_direction()  —— 移植 wechat_message_identity.resolve_message_role
     原则（原文注释）："Return role and evidence **without trusting
     sender=self/attr=self alone**"。
     不把任何单一证据（我方绿底 / 位置 /  sender 标记）当成最终结论；
     多路证据投票，任何一路强冲突 => pending（不确认、不入队、不回复）。

  2) DeferredMessageQueue —— 移植 wechat_pending_intake.DeferredMessageQueue
     只存标量元数据（SHA256 body digest / target / msgtype / token / 重试次数），
     **绝不存消息体或 UI 对象**（列表虚拟化复用会让控件引用失效）。
     窗口恢复后按 digest 重读裁决；超过 TTL / 重试上限的消息直接丢弃（不回复）。

设计约束：
  - 纯 Python 标准库，零第三方依赖，可脱离微信/屏幕独立单元测试。
  - 不引入 QIQI 私有 wheel，保持全自研。
  - 与现有引擎的 is_incoming / first_y / last_y / text 字段完全兼容（只增不改）。

作者备注：2026-12-09 由 qiqi-analysis.md 第二部分反汇编结论移植。
'''
import hashlib
import json
import os
import re
import time
ROLE_INCOMING = 'incoming'
ROLE_OUTGOING = 'outgoing'
ROLE_PENDING = 'pending'
EVIDENCE_CHROMATIC = 'chromatic'
EVIDENCE_GEOMETRY = 'geometry'
EVIDENCE_ACCOUNT = 'account_id'
EVIDENCE_CONTROL = 'control_identity'
REASON_AGREEMENT = 'evidence_agreement'
REASON_CHROMATIC_GEOMETRY_CONFLICT = 'chromatic_geometry_conflict'
REASON_ACCOUNT_CONFLICT = 'conflicting_account_ids'
REASON_RECYCLED_CONTROL = 'recycled_control'
REASON_INSUFFICIENT = 'insufficient_evidence'
REASON_NO_EVIDENCE = 'no_evidence'
DEFAULT_MIN_CONFIDENCE = 0.55
DEFAULT_MIN_MARGIN = 0.22

def make_evidence(source, role, confidence, detail = ''):
    '''构造一路证据。confidence 为 0~1。'''
    return {
        'source': source,
        'role': role,
        'confidence': max(0, min(1, float(confidence))),
        'detail': str(detail) }


def body_digest(text, target = None, version = 'v2'):
    """
    稳定消息摘要。与 QIQI 的 'v2|timestamp|content' 同思路：
    v 前缀防跨版本误命中；空白归一化避免 OCR 抖动。
    """
    norm = re.sub('\\s+', '', text or '')
    raw = f'''{version!s}|{target or ''!s}|{norm!s}'''
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def chromatic_evidence(has_green_bg, green_pixel_count = 0):
    '''
    底色证据：绿底 = 我方发出；非绿底 = 好友发来。
    绿色像素越多，置信度越高（弱绿可能是背景/抗锯齿，压低置信度）。
    '''
    if has_green_bg:
        conf = min(0.95, 0.7 + min(80, int(green_pixel_count)) / 400)
        return make_evidence(EVIDENCE_CHROMATIC, ROLE_OUTGOING, conf, '绿底像素=%d' % int(green_pixel_count))
    return make_evidence(EVIDENCE_CHROMATIC, ROLE_INCOMING, 0.8, '非绿底')


def geometry_evidence(box_left, box_right, chat_start_x, width):
    '''
    几何证据：气泡在聊天区左 1/3 = 好友；右 1/3 = 我方；中间段给低置信度。
    用中心点而非左边缘，长消息也能正确落位。
    '''
    
    try:
        chat_w = max(1, int(width) - int(chat_start_x))
        center = (float(box_left) + float(box_right)) / 2
        rel = (center - float(chat_start_x)) / chat_w
    except Exception:
        return make_evidence(EVIDENCE_GEOMETRY, ROLE_PENDING, 0, '几何参数无效')
    if rel < 0.42:
        conf = min(0.9, 0.65 + (0.42 - rel))
        return make_evidence(EVIDENCE_GEOMETRY, ROLE_INCOMING, conf, '气泡相对位置=%.3f(左)' % rel)
    if rel > 0.58:
        conf = min(0.9, 0.65 + (rel - 0.58))
        return make_evidence(EVIDENCE_GEOMETRY, ROLE_OUTGOING, conf, '气泡相对位置=%.3f(右)' % rel)
    role = ROLE_INCOMING if rel < 0.5 else ROLE_OUTGOING
    return make_evidence(EVIDENCE_GEOMETRY, role, 0.35, '气泡相对位置=%.3f(中间模糊带)' % rel)



def account_evidence(expected_hash, actual_hash, strict = True):
    '''
    账号指纹证据（QIQI: conflicting_account_ids）。
    expected = 配置 bind_avatar_hash；actual = 当前窗口头像指纹。
    不一致 => 强冲突 veto（窗口绑错账号，所有方向判定都不可信）。
    actual 为空（指纹尚未算出）时不裁决，避免误杀。
    '''
    if not strict or not expected_hash:
        return None
    if not actual_hash:
        return None
    a = str(expected_hash).strip().lower()
    b = str(actual_hash).strip().lower()
    if a == b:
        return make_evidence(EVIDENCE_ACCOUNT, ROLE_PENDING, 0, '账号指纹一致')
    return make_evidence(EVIDENCE_ACCOUNT, ROLE_PENDING, 1, f'''账号指纹冲突: 配置{a!s} ≠ 窗口{b!s}''')


class ControlIdentityTracker:
    '''
    轻量控件身份追踪（QIQI: 拒绝 recycled controls）。
    微信会话列表 / 气泡是虚拟化的，同一 digest 若在短时间内出现在相差很大的
    垂直位置，说明控件被复用，该条消息方向不可信 → 判 pending。
    只存 digest→(y, ts) 标量，不存任何 UI 对象。
    '''
    
    def __init__(self, max_y_jump = 45, window_seconds = 2.5, max_size = 500):
        self.max_y_jump = max_y_jump
        self.window_seconds = window_seconds
        self.max_size = max_size
        self._seen = { }

    
    def is_recycled(self, digest, y, now = None):
        now = time.time() if now is None else now
        prev = self._seen.get(digest)
        self._seen[digest] = (float(y), now)
        if len(self._seen) > self.max_size:
            cutoff = now - self.window_seconds * 4
            self._seen = { k: v for k, v in self._seen.items() if v[1] > cutoff }
        if not prev:
            return False
        (py, pts) = prev
        if now - pts <= self.window_seconds and abs(float(y) - py) > self.max_y_jump:
            return True
        return False



def resolve_direction(evidences, *, min_confidence = DEFAULT_MIN_CONFIDENCE, min_margin = DEFAULT_MIN_MARGIN, vetoes = None):
    '''
    融合多路证据，返回裁决结果 dict：
        {
          "role": "incoming"/"outgoing"/"pending",
          "confidence": 0..1,
          "reason": "...",
          "evidence": [ ... ],          # 各路证据明细（可写日志）
          "top_role": "...",            # 得票最高的角色
        }

    裁决规则（保守优先，宁可 pending 也不错发）：
      1. 任一 veto（账号冲突 / 控件复用）→ 立即 pending。
      2. 同角色证据置信度求和；取最高角色 top 与次高 second。
      3. top 未达 min_confidence → pending(insufficient)。
      4. top 与 second 角色相反且差值 < min_margin → pending(强冲突)。
      5. 否则采纳 top。
    '''
    evidence_list = [ e for e in evidences or [] if e ]
    vetoes = [ v for v in vetoes or [] if v ]
    if vetoes:
        reasons = '; '.join((str(v) for v in vetoes))
        role = ROLE_PENDING
        reason = REASON_ACCOUNT_CONFLICT if '账号指纹冲突' in reasons or 'account' in reasons.lower() else REASON_RECYCLED_CONTROL
        if '账号指纹冲突' in reasons or 'account' in reasons.lower():
            reason = REASON_ACCOUNT_CONFLICT
        return {
            'role': role,
            'confidence': 1,
            'reason': reason,
            'evidence': evidence_list,
            'vetoes': vetoes,
            'top_role': ROLE_PENDING }
    if not evidence_list:
        return {
            'role': ROLE_PENDING,
            'confidence': 0,
            'reason': REASON_NO_EVIDENCE,
            'evidence': [],
            'vetoes': [],
            'top_role': ROLE_PENDING }
    scores = {
        ROLE_INCOMING: 0,
        ROLE_OUTGOING: 0 }
    for e in evidence_list:
        r = e.get('role')
        if r in scores:
            scores[r] += float(e.get('confidence', 0))
    ordered = sorted(scores.items(), key = (lambda kv: kv[1]), reverse = True)
    (top_role, top_score) = ordered[0]
    (second_role, second_score) = ordered[1] if len(ordered) > 1 else (None, 0)
    if top_score < min_confidence:
        return {
            'role': ROLE_PENDING,
            'confidence': top_score,
            'reason': REASON_INSUFFICIENT,
            'evidence': evidence_list,
            'vetoes': [],
            'top_role': top_role }
    if second_role and second_role != top_role and top_score - second_score < min_margin:
        return {
            'role': ROLE_PENDING,
            'confidence': top_score,
            'reason': REASON_CHROMATIC_GEOMETRY_CONFLICT,
            'evidence': evidence_list,
            'vetoes': [],
            'top_role': top_role }
    return {
        'role': top_role,
        'confidence': top_score,
        'reason': REASON_AGREEMENT,
        'evidence': evidence_list,
        'vetoes': [],
        'top_role': top_role }


def resolve_from_bubble(*, has_green_bg, green_pixel_count, box_left, box_right, chat_start_x, width, expected_hash = None, actual_hash = None, strict_account = True, recycled = False, min_confidence = DEFAULT_MIN_CONFIDENCE, min_margin = DEFAULT_MIN_MARGIN):
    '''
    便捷封装：从引擎已有的气泡原始量构造全部证据并裁决。
    返回 resolve_direction 的结果 dict（额外带 chromatic/geometry 原始证据）。
    '''
    ev_chromatic = chromatic_evidence(has_green_bg, green_pixel_count)
    ev_geometry = geometry_evidence(box_left, box_right, chat_start_x, width)
    vetoes = []
    ev_account = account_evidence(expected_hash, actual_hash, strict = strict_account)
    if ev_account and ev_account.get('confidence', 0) >= 0.99:
        vetoes.append('account_id_conflict: %s' % ev_account.get('detail'))
    if recycled:
        vetoes.append('recycled_control: 同一消息摘要在短时间内位置跳变')
    result = resolve_direction([
        ev_chromatic,
        ev_geometry], min_confidence = min_confidence, min_margin = min_margin, vetoes = vetoes)
    result['evidence'] = [ e for e in (ev_chromatic, ev_geometry, ev_account) if e ]
    return result


class DeferredMessageQueue:
    '''
    QIQI DeferredMessageQueue 的纯 Python 重写。

    每条记录只有标量字段：
        digest       : SHA256(body) —— 身份键
        target       : 会话对象名
        msgtype      : text / image / file / unknown
        token        : 位置/序号标量（用于重读时对齐）
        first_seen   : 时间戳
        retries      : 重读次数
        evidence     : 冲突原因字符串

    绝不保存：OCR 文本正文、PIL 图像、UIA 控件、HWND、坐标矩形等会失效的对象。
    '''
    
    def __init__(self, path = None, ttl_seconds = 90.0, max_retry = 3,
                 settle_seconds = 3.0):
        self.path = path
        self.ttl_seconds = float(ttl_seconds)
        self.max_retry = int(max_retry)
        self.settle_seconds = float(settle_seconds)
        self._items = { }
        if self.path:
            self.load()
            return None

    
    def load(self):
        if not self.path or not os.path.exists(self.path):
            return None
        try:
            with open(self.path, 'r', encoding = 'utf-8') as f:
                data = json.load(f)
            items = data.get('items', { }) if isinstance(data, dict) else { }
            self._items = { str(k): v for k, v in items.items() if isinstance(v, dict) }
            return None
        except Exception:
            self._items = { }
            return None




    
    def save(self):
        if not self.path:
            return None
        try:
            tmp = self.path + '.tmp'
            with open(tmp, 'w', encoding = 'utf-8') as f:
                json.dump({
                    'items': self._items,
                    'saved_at': time.time() }, f, ensure_ascii = False, indent = 2)
            os.replace(tmp, self.path)
            return None
        except Exception:
            return None



    
    def put(self, digest, target = None, msgtype = 'text', token = None, evidence = ''):
        '''入队。已存在则只刷新 evidence，不重置 first_seen。返回是否新入队。'''
        key = str(digest)
        now = time.time()
        if key in self._items:
            self._items[key]['evidence'] = str(evidence)
            self._items[key]['last_seen'] = now
            return False
        self._items[key] = {
            'digest': key,
            'target': str(target or ''),
            'msgtype': str(msgtype),
            'token': token,
            'first_seen': now,
            'last_seen': now,
            'retries': 0,
            'evidence': str(evidence) }
        self.save()
        return True

    
    def is_pending(self, digest):
        return str(digest) in self._items

    
    def resolve(self, digest):
        '''裁决完成（明确为 incoming/outgoing）→ 出队。返回被移除的记录或 None。'''
        key = str(digest)
        item = self._items.pop(key, None)
        if item is not None:
            self.save()
        return item

    
    def get(self, digest):
        return self._items.get(str(digest))

    
    def matured(self, now = None, settle_seconds = None):
        '''
        返回已过静默期、可以重读裁决的条目列表（QIQI:
        _retry_deferred_unknown_messages 窗口恢复后重读）。
        '''
        now = time.time() if now is None else now
        settle = self.settle_seconds if settle_seconds is None else settle_seconds
        return [ dict(it) for it in self._items.values() if now - float(it.get('first_seen', now)) >= settle ]

    
    def mark_retry(self, digest, now = None):
        '''
        累计一次重读裁决失败。带冷却窗口（settle_seconds）：
        同一静默期内多次扫描只计一次，避免高频心跳几秒内耗尽重试上限。
        '''
        key = str(digest)
        if key not in self._items:
            return 0
        now = time.time() if now is None else now
        it = self._items[key]
        last_retry = it.get('last_retry_ts')
        if last_retry is not None and now - float(last_retry) < self.settle_seconds:
            return int(it.get('retries', 0))
        it['retries'] = int(it.get('retries', 0)) + 1
        it['last_retry_ts'] = now
        it['last_seen'] = now
        self.save()
        return it['retries']

    
    def reap(self, now = None):
        """
        清理超时 / 重试超限的条目。返回被丢弃的标量记录列表。
        QIQI 语义：这些消息 'do not acknowledge' —— 直接丢弃，绝不补发。
        """
        now = time.time() if now is None else now
        expired = []
        for key, it in list(self._items.items()):
            age = now - float(it.get('first_seen', now))
            retries = int(it.get('retries', 0))
            if not age > self.ttl_seconds and not retries > self.max_retry:
                continue
            expired.append(dict(it))
            self._items.pop(key, None)
        if expired:
            self.save()
        return expired

    
    def __len__(self):
        return len(self._items)

    
    def snapshot(self):
        '''只读标量快照（供日志/诊断，不暴露内部字典）。'''
        return { k: dict(v) for k, v in self._items.items() }


