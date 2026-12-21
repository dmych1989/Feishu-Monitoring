# Source Generated with Decompyle++
# File: C:\Users\Administrator\.workbuddy\skills\自动微信QQ客服\scripts\qq_voice_offline.pyc (Python 3.12)

'''QQ 语音离线识别（首选方案，不联网、不花钱）。

链路：
  聊天记录里的语音文件名 → 到本机 Ptt 目录找同名 .amr
  → pilk 解成 16k PCM → SenseVoice（和微信语音同一套模型）识别成文字

注意：QQ 只有「点开听过」的语音才把音频落到硬盘；
没落盘的会返回失败原因，由引擎改走兜底方案（点 QQ 自带「转文字」+ 读屏，见 qq_voice.py）。

对外：
    v = QqVoiceOffline(log=...)
    text, why = v.transcribe_by_name(file_name)      # 成功时 why 为空
'''
import glob
import os
import re
import threading
_TAG_RE = re.compile('<\\|[^|]*\\|>')

def _guess_ptt_root():
    '''QQ 语音音频目录：优先本机已知的 QQ 号，找不到就扫一遍。'''
    base = os.path.join(os.path.expanduser('~'), 'Documents', 'Tencent Files')
    known = os.path.join(base, '229606863', 'nt_qq', 'nt_data', 'Ptt')
    if os.path.isdir(known):
        return known
    
    try:
        for d in sorted(os.listdir(base)):
            p = os.path.join(base, d, 'nt_qq', 'nt_data', 'Ptt')
            if os.path.isdir(p):
                return p
    except Exception:
        pass
    return known



def find_audio(file_name, ptt_root = None):
    '''按聊天记录里的文件名找硬盘上的音频；找不到返回 None。'''
    name = os.path.basename(str(file_name or '').strip())
    if not name:
        return None
    root = ptt_root or _guess_ptt_root()
    for pat in (os.path.join(root, '*', 'Ori', name), os.path.join(root, '*', name)):
        try:
            for p in glob.glob(pat):
                if os.path.isfile(p):
                    if os.path.getsize(p) > 200:
                        return p
        except Exception:
            continue
    return None


class QqVoiceOffline(object):
    '''QQ 语音 → 文字（离线）。线程安全：同一时刻只跑一条。'''
    
    def __init__(self, model_dir = None, ptt_root = None, log = None):
        self.model_dir = model_dir or None
        self.ptt_root = ptt_root or _guess_ptt_root()
        self.log = log or (lambda *a, **k: None)
        self._wx = None
        self._cache = { }
        self._lock = threading.Lock()

    
    def _engine(self):
        '''借用微信语音模块的解码器和识别器（同一套 SenseVoice 模型）。'''
        if self._wx is None:
            import wx_voice
            self._wx = wx_voice.WxVoice('', model_dir = self.model_dir, log = self.log)
        return self._wx

    
    def transcribe_by_name(self, file_name):
        '''按文件名转一条语音。返回 (文字, 原因)：成功时原因为空。'''
        key = str(file_name or '').strip()
        if not key:
            return ('', '聊天记录里没有这条语音的文件名')
        if key in self._cache:
            return self._cache[key]
        path = find_audio(key, self.ptt_root)
        if not path:
            why = '这条语音的音频还没落到本机（没点开听过）'
            self._cache[key] = ('', why)
            return ('', why)
        with self._lock:
            try:
                with open(path, 'rb') as f:
                    blob = f.read()
                wx = self._engine()
                pcm = wx._decode_pcm(blob)
                if len(pcm) < 3200:
                    return ('', '语音太短')
                import numpy as np
                samples = np.frombuffer(pcm, dtype = np.int16).astype(np.float32) / 32768.0
                rec = wx._recognizer()
                stream = rec.create_stream()
                stream.accept_waveform(16000, samples)
                rec.decode_stream(stream)
                text = _TAG_RE.sub('', stream.result.text or '').strip()
            except Exception as e:
                return ('', '离线识别失败：%s' % e)
        if not text:
            return ('', '没识别出内容')
        self._cache[key] = (text, '')
        return (text, '')


if __name__ == '__main__':
    import sys
    import time
    v = QqVoiceOffline(log = (lambda s: print(s, flush = True)))
    names = sys.argv[1:]
    if not names:
        cands = []
        for pat in (os.path.join(v.ptt_root, '*', 'Ori', '*.amr'), os.path.join(v.ptt_root, '*', '*.amr')):
            cands += glob.glob(pat)
        cands.sort(key = os.path.getmtime)
        names = [
            os.path.basename(cands[-1])] if cands else []
        print('没指定文件名，用最近的一条：', names)
    for n in names:
        t0 = time.time()
        (text, why) = v.transcribe_by_name(n)
        print('[%s] %.2f 秒 → %s' % (n, time.time() - t0, '「%s」' % text if text else '（没转出来：%s）' % why), flush = True)
