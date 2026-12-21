# Source Generated with Decompyle++
# File: C:\Users\Administrator\.workbuddy\skills\自动微信QQ客服\scripts\wx_voice.pyc (Python 3.12)

'''微信语音转文字（离线，不联网、不花钱）。

链路：
  1) 本机微信媒体库 media_*.db → VoiceInfo.voice_data（明文 SILK，微信自己存好的）
  2) pilk 把 SILK 解成 16k 单声道 PCM（纯 Python，不需要 ffmpeg）
  3) SenseVoice（sherpa-onnx 的 int8 模型）识别成文字

只读微信库，不改微信任何文件；音频不出本机。

对外：
    v = WxVoice(db_dir)                       # 懒加载：第一次真要用时才取密钥、载模型
    text, why = v.transcribe(chat_username, local_id, server_id)
    v.close()
'''
import os
import re
import tempfile
import threading
import time
DEFAULT_MODEL_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'models', 'sense-voice')
_TAG_RE = re.compile('<\\|[^|]*\\|>')

class WxVoice(object):
    '''微信语音 → 文字。线程安全：同一时刻只跑一条。'''

    def __init__(self, db_dir, model_dir=None, log=None):
        self.db_dir = db_dir
        self.model_dir = model_dir or DEFAULT_MODEL_DIR
        self.log = log or (lambda *a, **k: None)
        self._acc = None
        self._media = []
        self._rec = None
        self._cache = { }
        self._lock = threading.Lock()


    def _open_db(self):
        if self._acc is not None:
            return True

        try:
            import wx_db_read
            exp = wx_db_read._exporter()
        except Exception as e:
            self.log('⚠️ [语音转文字] 加载解密模块失败：%s' % e)
            return False
        from pathlib import Path
        try:
            acc = exp.LocalAccount(Path(self.db_dir))
            media = [ p for p in sorted((Path(self.db_dir) / 'message').glob('media_*.db')) if p.stat().st_size > 0 ]
            if not media:
                self.log('⚠️ [语音转文字] 没找到微信媒体库 media_*.db')
                return False
            acc.files = acc.files + media
            acc.__enter__()
            self._acc = acc
            self._media = media
            return True
        except Exception as e:
            self.log('⚠️ [语音转文字] 连微信媒体库失败：%s' % e)
            return False


    def close(self):
        try:
            if self._acc is not None:
                self._acc.__exit__(None, None, None)
        except Exception:
            pass
        self._acc = None
        self._media = []
        self._cache.clear()


    def _find_blob(self, chat_username, local_id, server_id):
        '''在媒体库里找这条语音的 SILK 数据。返回 (bytes, 原因)。'''
        for p in self._media:
            try:
                with self._acc.database(p) as con:
                    row = con.execute('SELECT rowid FROM Name2Id WHERE user_name=?', (chat_username,)).fetchone()
                    if row is None:
                        continue
                    cid = row[0]
                    rows = con.execute('SELECT voice_data FROM VoiceInfo WHERE chat_name_id=? AND local_id=? ORDER BY data_index', (cid, int(local_id))).fetchall()
                    if not rows and str(server_id or '').isdigit():
                        rows = con.execute('SELECT voice_data FROM VoiceInfo WHERE chat_name_id=? AND svr_id=? ORDER BY data_index', (cid, int(server_id))).fetchall()
                    for r in rows:
                        if not r[0]:
                            continue
                        return bytes(r[0]), ''
                    if rows:
                        return (b'', '语音数据是空的')
            except Exception as e:
                self.log(f'⚠️ [语音转文字] 读媒体库 {p.name!s} 失败：{e!s}')
        return (b'', '微信还没下载这条语音')

    @staticmethod
    def _decode_pcm(self, blob):
        import pilk
        with tempfile.TemporaryDirectory(prefix='wxvoice_') as tmp:
            silk = os.path.join(tmp, 'v.silk')
            pcm = os.path.join(tmp, 'v.pcm')
            with open(silk, 'wb') as f:
                f.write(blob[1:] if blob[:1] == b'\x02' else blob)
            pilk.decode(silk, pcm, pcm_rate = 16000)
            with open(pcm, 'rb') as f:
                return f.read()

    def _recognizer(self):
        if self._rec is not None:
            return self._rec
        import sherpa_onnx
        model = os.path.join(self.model_dir, 'model.int8.onnx')
        tokens = os.path.join(self.model_dir, 'tokens.txt')
        if not os.path.isfile(model) or not os.path.isfile(tokens):
            raise RuntimeError('语音模型没装好：%s' % self.model_dir)

        try:
            rec = sherpa_onnx.OfflineRecognizer.from_sense_voice(model = model, tokens = tokens, num_threads = 4, use_itn = True, language = 'zh', debug = False)
        except TypeError:
            rec = sherpa_onnx.OfflineRecognizer.from_sense_voice(model = model, tokens = tokens, num_threads = 4, use_itn = True, debug = False)
        self._rec = rec
        return rec


    def warm(self):
        '''先把模型载进内存（可选，省得第一条语音多等一两秒）。'''
        with self._lock:
            try:
                self._recognizer()
                return True
            except Exception as e:
                self.log('⚠️ [语音转文字] 载模型失败：%s' % e)
                return False


    def transcribe(self, chat_username, local_id, server_id=''):
        '''把一条微信语音转成文字。返回 (文字, 原因)：成功时原因为空。'''
        key = (chat_username, int(local_id))
        if key in self._cache:
            return self._cache[key]
        with self._lock:
            if not self._open_db():
                return ('', '连不上微信媒体库')
            (blob, why) = self._find_blob(chat_username, local_id, server_id)
            if not blob:
                self._cache[key] = ('', why)
                return ('', why)
            try:
                pcm = self._decode_pcm(blob)
            except Exception as e:
                return ('', '语音解码失败：%s' % e)
            if len(pcm) < 3200:
                return ('', '语音太短')
            try:
                import numpy as np
                samples = np.frombuffer(pcm, dtype = np.int16).astype(np.float32) / 32768
                rec = self._recognizer()
                stream = rec.create_stream()
                stream.accept_waveform(16000, samples)
                rec.decode_stream(stream)
                text = _TAG_RE.sub('', stream.result.text or '').strip()
            except Exception as e:
                return ('', '识别失败：%s' % e)
            if not text:
                return ('', '没识别出内容')
            self._cache[key] = (text, '')
            return (text, '')


    def list_voices(self, limit=None):
        '''媒体库里有的语音（按时间从旧到新）：[{"chat","local_id","svr_id","ts","size"}]。'''
        if not self._open_db():
            return []
        out = []
        for p in self._media:
            with self._acc.database(p) as con:
                sql = 'SELECT v.chat_name_id, v.local_id, v.svr_id, v.create_time, v.voice_data, n.user_name FROM VoiceInfo v LEFT JOIN Name2Id n ON n.rowid=v.chat_name_id ORDER BY v.create_time ASC'
                if limit:
                    sql += ' LIMIT %d' % int(limit)
                for r in con.execute(sql):
                    out.append({
                        'chat': r[5] or '',
                        'local_id': int(r[1]),
                        'svr_id': '' if r[2] is None else str(r[2]),
                        'ts': int(r[3] or 0),
                        'size': len(r[4] or b'') })
        out.sort(key = (lambda d: (d['ts'], d['local_id'])))
        return out


    def recent_voices(self, limit=5):
        '''自测用：媒体库里最近的几条语音 (chat_username, local_id, 字节数)。'''
        items = self.list_voices()
        return [ (d['chat'], d['local_id'], d['size']) for d in items[-int(limit):] ]


if __name__ == '__main__':
    import sys
    db = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.expanduser('~'), 'Documents', 'xwechat_files', 'wxid_sgwgf5j7wyk322_e374', 'db_storage')
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    v = WxVoice(db, log = (lambda s: print(s, flush = True)))

    try:
        print('模型目录:', v.model_dir, '存在:', os.path.isdir(v.model_dir))
        for chat, lid, size in v.recent_voices(limit = n):
            t0 = time.time()
            (text, why) = v.transcribe(chat, lid)
            print('[%s #%s] %.0f KB  %.2f 秒 → %s' % (chat, lid, size / 1024, time.time() - t0, '「%s」' % text if text else '（没转出来：%s）' % why), flush = True)
    finally:
        v.close()
