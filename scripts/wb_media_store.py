# -*- coding: utf-8 -*-
r"""图片自动解密存档守护（微信/QQ 自动客服 · 托盘组件，2026-12-18 新增规则）。

规则（曹徽 2026-12-18）：托盘自动检测到图片后自动解密保存，以便于后期可以直接调用发送。
  1) 微信图片：扫账号目录 msg/attach/**/Img/*.dat（跳过 *_t/_h 缩略图），用 Moect wx4
     解密（find_dat_aes_key 自动找密钥，media_dat_keys.json 缓存；XOR 因子图/kvcomm
     学习并缓存到 media_dat_xor.json）；WXGF/HEVC 用本地 PyAV 转 JPG。成品落到
     media_store\<账号>\<年月>\<md5>.<jpg|png|...>，并写 media_archive.jsonl 索引。
  2) QQ 图片：QQNT 原图本身是明文，位于 nt_qq\nt_data\Pic\<YYYY-MM>\Ori\*，只复制归档；
     files_in_chat.db/消息库用于补会话和发送人。未在本机下载的原图无法离线取得。
  3) 会话/发送人尽量按图片消息 XML md5 与文件名 stem 对上；对不上就留空待补。
  4) 后期调用：wb_media_send.py --image <id> 直接把成品发飞书；wx_send_image 发微信。
  5) 语音自动转文字由 wb_voice_store.py 负责（voice_transcripts.jsonl），wb_media_send.py
     --voice <id> 可直接把转写文本发飞书。

开关：各配置 media_store.enabled（默认开），每轮重读即时生效。
只读消息库与 attach 目录，不动微信/QQ 任何文件；只把成品写到 media_store\。

自测：python wb_media_store.py --once [--since <unix秒>]
"""
import argparse
import ctypes
import glob
import hashlib
import io
import json
import os
import re
import sys
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)
VENDOR_DIR = os.path.join(BASE_DIR, "vendor_av")
if os.path.isdir(VENDOR_DIR):
    sys.path.insert(0, VENDOR_DIR)

import wb_accounts  # noqa: E402

ARCHIVE = os.path.join(BASE_DIR, "media_archive.jsonl")
STATE = os.path.join(BASE_DIR, "media_store_state.json")
KEY_CACHE = os.path.join(BASE_DIR, "media_dat_keys.json")
XOR_CACHE = os.path.join(BASE_DIR, "media_dat_xor.json")
STORE_DIR = os.path.join(BASE_DIR, "media_store")
MOECT_DIR = r"D:\wechat-export-test\Moect"

POLL = 30          # 轮询周期（秒）
MAX_NEW = 40       # 每轮最多解密张数，防一次卡太久
MD5_RE = re.compile(r'md5="([0-9a-fA-F]{32})"')


def log(msg):
    print(msg, flush=True)


def now_str(ts):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


# ---------- 状态 ----------

def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)


def load_state():
    s = load_json(STATE, {})
    s.setdefault("seen", [])
    return s


# ---------- 密钥（Moect wx4 find_dat_aes_key，缓存到 media_dat_keys.json） ----------

def _moect():
    if MOECT_DIR not in sys.path:
        sys.path.insert(0, MOECT_DIR)
    from wx4.media import find_dat_aes_key, decode_dat, sniff_ext  # noqa: E402
    return find_dat_aes_key, decode_dat, sniff_ext


def get_key(cache, acct, sample_paths):
    """按账号取 .dat 解密密钥；缓存命中直接用，未命中用 Moect 自动找。"""
    for wxid in _wxid_candidates(acct):
        if cache.get(wxid):
            return wxid, bytes.fromhex(cache[wxid])
    find_dat_aes_key, _, _ = _moect()
    diag = {}
    samples = [p for p in sample_paths if p][:4]
    if not samples:
        return None, None
    for wxid in _wxid_candidates(acct):
        try:
            key = find_dat_aes_key(samples[0], sample_paths=samples,
                                   timeout=45, wxid=wxid, diagnostics=diag)
        except Exception:
            key = None
        if key:
            cache[wxid] = key.hex()
            save_json(KEY_CACHE, cache)
            log("🔑 [%s] .dat 密钥已找到并缓存（wxid=%s）" % (acct["label"], wxid))
            return wxid, key
    log("⚠️ [%s] .dat 密钥没找到（%s），本轮跳过，下轮重试" % (acct["label"], str(diag)[:160]))
    return None, None


def _wxid_candidates(acct):
    """wx4 的 wxid 形态不定（wxid_ / 微信号 / 带 _e374 后缀），按目录名衍生多候选。"""
    base = _acct_base(acct)
    d = os.path.basename(base)
    out = [d]
    m = re.match(r"^(wxid_[a-z0-9]+?)(?:_[a-z0-9]+)?$", d)
    if m and m.group(1) not in out:
        out.append(m.group(1))
    wellknown = {"Yes-men_ee38": "longsurvivalnodie"}   # 目录名不是 wxid 的账号
    if wellknown.get(d) and wellknown[d] not in out:
        out.append(wellknown[d])
    for k in ("wxid", "wx_id", "username"):
        v = (acct.get("cfg") or {}).get(k) or ""
        if v and v not in out:
            out.append(v)
    return out


# ---------- 账号/目录 ----------

def _acct_base(acct):
    r"""账号根目录：db_dir（...\xwechat_files\<wxid>\db_storage）的上一级。"""
    db_dir = ((acct.get("cfg") or {}).get("db_read") or {}).get("db_dir") or ""
    return os.path.dirname(db_dir.rstrip("\\/"))


def scan_img_dats(base):
    """msg/attach/**/Img/ 下的主图 .dat（跳过 *_t / *_h 缩略图）。返回 [(stem, path, mtime)]。"""
    root = os.path.join(base, "msg", "attach")
    out = []
    if not os.path.isdir(root):
        return out
    for dirpath, _dirs, files in os.walk(root):
        if os.path.basename(dirpath) != "Img":
            continue
        for fn in files:
            if not fn.lower().endswith(".dat"):
                continue
            stem = fn[:-4]
            if stem.endswith(("_t", "_h")):
                continue
            p = os.path.join(dirpath, fn)
            try:
                out.append((stem.lower(), p, os.path.getmtime(p)))
            except OSError:
                pass
    out.sort(key=lambda x: x[2])
    return out


# ---------- V2 XOR 尾部密钥学习 & WXGF/HEVC 转码 ----------

def _rasterize_image(payload):
    """Return (bytes, ext, detail). Normal images pass through; WXGF converts to JPG."""
    if not isinstance(payload, (bytes, bytearray)) or len(payload) < 16:
        return None, "", "payload_too_short"
    data = bytes(payload)
    if data.startswith(b"wxgf"):
        idx = -1
        for sig in (b"\x00\x00\x00\x01\x40\x01", b"\x00\x00\x00\x01\x42\x01", b"\x00\x00\x00\x01"):
            idx = data.find(sig)
            if idx >= 0:
                break
        if idx < 0:
            return None, "", "wxgf_without_hevc_start"
        try:
            import av
            from PIL import Image
            try:
                av.logging.set_level(av.logging.ERROR)
            except Exception:
                pass
            container = av.open(io.BytesIO(data[idx:]), format="hevc")
            try:
                frame = next(container.decode(video=0), None)
            finally:
                container.close()
            if frame is None:
                return None, "", "wxgf_no_frame"
            im = frame.to_image()
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=95)
            out = buf.getvalue()
            with Image.open(io.BytesIO(out)) as check:
                check.verify()
            return out, ".jpg", {"container": "wxgf_hevc", "stream_offset": idx}
        except Exception as e:
            return None, "", "wxgf_decode_failed:%s" % repr(e)[:180]
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            ext = "." + (im.format or "JPEG").lower()
            im.verify()
        if ext == ".jpeg":
            ext = ".jpg"
        return data, ext, {"container": "plain"}
    except Exception as e:
        return None, "", "invalid_image:%s" % repr(e)[:180]


def _kvcomm_xor_candidates():
    """key_<code>_*.statistic 的 code&0xff 候选；必须经完整图像校验，不直接信任。"""
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return []
    root = os.path.join(appdata, "Tencent", "xwechat")
    patterns = [
        os.path.join(root, "net", "kvcomm", "**", "key_*_*.statistic"),
        os.path.join(root, "**", "key_*_*.statistic"),
    ]
    out, seen = [], set()
    for pat in patterns:
        for p in glob.glob(pat, recursive=True):
            m = re.match(r"key_(\d+)_", os.path.basename(p))
            if not m:
                continue
            xk = int(m.group(1)) & 0xFF
            if xk not in seen:
                seen.add(xk)
                out.append(xk)
    return out


def _infer_xor_from_sidecars(wm, path, stem, key):
    for suffix in ("_t.dat", "_h.dat"):
        q = os.path.join(os.path.dirname(path), stem + suffix)
        if not os.path.exists(q):
            continue
        try:
            raw = open(q, "rb").read()
            prefix = wm.decrypt_dat_prefix(raw, key)
            xk = wm.infer_xor_key(raw, prefix) if prefix else None
            if xk is not None:
                return xk, os.path.basename(q)
        except OSError:
            pass
    return None, ""


def resolve_xor_key(acct, wxid, key, path, stem, xor_cache, base=None):
    """缓存 → 本图/缩略图尾部 → 同账号样本 → kvcomm 候选。"""
    import wx4.media as wm

    if wxid and isinstance(xor_cache.get(wxid), int):
        return xor_cache[wxid], "cache"

    xk, source, raw = None, "", b""
    try:
        raw = open(path, "rb").read()
        prefix = wm.decrypt_dat_prefix(raw, key)
        xk = wm.infer_xor_key(raw, prefix) if prefix else None
        if xk is not None:
            source = "main_tail"
        else:
            xk, side = _infer_xor_from_sidecars(wm, path, stem, key)
            if xk is not None:
                source = "sidecar:" + side
    except OSError:
        pass

    if xk is None and base:
        for _s, sample_path, _mt in reversed(scan_img_dats(base)[-80:]):
            sample_stem = os.path.splitext(os.path.basename(sample_path))[0]
            xk, side = _infer_xor_from_sidecars(wm, sample_path, sample_stem, key)
            if xk is not None:
                source = "account_sidecar:" + side
                break

    if xk is None and raw:
        for candidate in _kvcomm_xor_candidates():
            try:
                decoded = wm.decode_dat(raw, key, candidate)
                finalized, _ext, _detail = _rasterize_image(decoded)
                if finalized:
                    xk, source = candidate, "kvcomm_validated"
                    break
            except Exception:
                continue

    if xk is not None and wxid:
        xor_cache[wxid] = int(xk)
        save_json(XOR_CACHE, xor_cache)
    return xk, source


# ---------- 会话/发送人补全（按消息 XML md5 ↔ .dat 文件名） ----------

def md5_meta_map(acct, since):
    """最近 kind=3 图片消息 → {md5: (chat, sender, ts)}。失败返回空表（不阻塞解密）。"""
    if acct.get("platform") != "wechat":
        return {}
    try:
        import wx_db_read
        r = wx_db_read.WxDbReader(((acct["cfg"].get("db_read") or {}).get("db_dir"))).open()
    except Exception as e:
        log("⚠️ [%s] 图片消息元数据读库失败：%s" % (acct["label"], e))
        return {}
    out = {}
    try:
        names = {c["username"]: c["name"] for c in r.chats()}
        for m in r.new_messages(since):
            if str(m.get("kind")) != "3":
                continue
            c = m.get("content") or ""
            hit = MD5_RE.search(c)
            if hit:
                chat_id = m.get("chat_username") or ""
                out[hit.group(1).lower()] = (names.get(chat_id, chat_id),
                                             m.get("sender") or "", int(m.get("ts") or 0))
    except Exception as e:
        log("⚠️ [%s] 图片消息元数据扫描失败：%s" % (acct["label"], e))
    finally:
        try:
            r.close()
        except Exception:
            pass
    return out


# ---------- 落档 ----------

def write_record(rec):
    line = json.dumps(rec, ensure_ascii=False)
    with open(ARCHIVE, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    if rec.get("status") == "ok":
        log("🖼️ [%s] %s 在「%s」 图片已解密保存：%s" % (
            rec["account"], rec["sender"] or "未知", rec["chat"] or "未知", rec["path"]))
    else:
        log("🖼️ [%s] 图片解密失败（%s）：%s" % (rec["account"], rec.get("reason") or "未知", rec.get("src")))


def _failed_wechat_paths(acct):
    """Only sources whose LATEST archive state is failed; append-only history
    contains old failure lines even after a later successful retry."""
    if not os.path.exists(ARCHIVE):
        return []
    label = acct.get("label")
    latest = {}
    with open(ARCHIVE, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if rec.get("platform") == "wechat" and rec.get("account") == label and rec.get("src"):
                latest[rec["src"]] = rec
    paths = []
    for src, rec in latest.items():
        if rec.get("status") != "ok" and os.path.exists(src):
            paths.append(src)
    return sorted(paths, key=lambda p: os.path.getmtime(p))


def process_account(acct, state, budget, retry_failed=False):
    base = _acct_base(acct)
    dats = scan_img_dats(base)
    candidates = [(s, p, t) for (s, p, t) in dats if s not in state["seen"]]
    if retry_failed:
        known = {p: (os.path.splitext(os.path.basename(p))[0].lower(), p, os.path.getmtime(p))
                 for _s, p, _t in dats}
        for p in _failed_wechat_paths(acct):
            if p in known:
                item = known[p]
                if item not in candidates:
                    candidates.append(item)
            else:
                stem = os.path.splitext(os.path.basename(p))[0].lower()
                try:
                    candidates.append((stem, p, os.path.getmtime(p)))
                except OSError:
                    pass
    if not candidates:
        return
    candidates = candidates[-MAX_NEW:]
    cache = load_json(KEY_CACHE, {})
    xor_cache = load_json(XOR_CACHE, {})
    kf = state.setdefault("key_fail", {})
    if time.time() < kf.get(acct["id"], 0):
        return  # 密钥失败退避中（30 分钟），别每轮都去捅微信进程
    wxid, key = get_key(cache, acct, [p for _s, p, _t in candidates])
    if key is None:
        kf[acct["id"]] = time.time() + 1800   # 不标记 seen，退避后重试
        return
    kf.pop(acct["id"], None)
    try:
        _fk, decode_dat, _sniff_ext = _moect()
    except Exception as e:
        log("⚠️ [%s] Moect 解密模块载入失败：%s" % (acct["label"], e))
        return
    meta = md5_meta_map(acct, int(min(t for _s, _p, t in candidates)) - 7 * 24 * 3600)
    mon_dir = os.path.join(STORE_DIR, acct["label"])
    for stem, path, mtime in candidates:
        if budget[0] <= 0:
            break
        budget[0] -= 1
        rec = {
            "id": stem, "ts": int(mtime), "time": now_str(int(mtime)),
            "platform": "wechat", "account": acct["label"],
            "chat": "", "sender": "", "src": path, "path": "", "ext": "",
            "status": "failed", "reason": "",
        }
        try:
            with open(path, "rb") as f:
                raw = f.read()
            xk, xor_source = resolve_xor_key(
                acct, wxid, key, path, stem, xor_cache, base=base)
            if xk is None:
                raise RuntimeError("缺少 V2 XOR 尾部密钥（缩略图/kvcomm 均未校验通过）")
            res = decode_dat(raw, key, xk)
            if isinstance(res, tuple):
                res = res[0]
            if not isinstance(res, (bytes, bytearray)) or len(res) < 8:
                raise RuntimeError("解不出（可能旧密钥/占位文件）")
            payload = bytes(res)
            finalized, ext, transcode = _rasterize_image(payload)
            if not finalized:
                raise RuntimeError(transcode or "图片头校验失败")
            img_md5 = hashlib.md5(payload).hexdigest()   # 解密后原始封装 md5，用于消息 XML 匹配
            sub = time.strftime("%Y-%m", time.localtime(mtime))
            out_dir = os.path.join(mon_dir, sub)
            os.makedirs(out_dir, exist_ok=True)
            out_path = os.path.join(out_dir, stem + ext)
            with open(out_path, "wb") as f:
                f.write(finalized)
            chat, sender, _ts = meta.get(img_md5, meta.get(stem, ("", "", 0)))
            rec.update({"status": "ok", "path": out_path, "ext": ext,
                        "chat": chat, "sender": sender,
                        "payload_md5": img_md5, "xor_source": xor_source,
                        "transcode": transcode})
        except Exception as e:
            rec["reason"] = str(e)[:200]
        write_record(rec)
        if stem not in state["seen"]:
            state["seen"].append(stem)
    if len(state["seen"]) > 5000:
        state["seen"] = state["seen"][-3000:]
    save_json(STATE, state)


# ---------- QQNT 明文原图归档 ----------

def qq_pic_root(acct):
    db_dir = ((acct.get("cfg") or {}).get("db_read") or {}).get("db_dir") or ""
    nt_qq = os.path.dirname(db_dir.rstrip("\\/"))
    return os.path.join(nt_qq, "nt_data", "Pic")


def scan_qq_ori(pic_root):
    """QQNT 原图：nt_data/Pic/<YYYY-MM>/Ori/<md5>.<ext>；返回 [(stem,path,mtime,size)]。"""
    out = []
    if not os.path.isdir(pic_root):
        return out
    for month in os.listdir(pic_root):
        ori_dir = os.path.join(pic_root, month, "Ori")
        if not os.path.isdir(ori_dir):
            continue
        for fn in os.listdir(ori_dir):
            if not fn.lower().endswith((".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp")):
                continue
            p = os.path.join(ori_dir, fn)
            try:
                st = os.stat(p)
                stem = os.path.splitext(fn)[0].lower()
                out.append((stem, p, st.st_mtime, st.st_size))
            except OSError:
                pass
    out.sort(key=lambda x: x[2])
    return out


def _qq_message_index(acct, since):
    """返回 filename/md5 -> 文件索引行 和 msg_id -> 消息；任何失败都不影响纯文件归档。"""
    file_by_name, msg_by_id, name_resolver = {}, {}, None
    reader = None
    try:
        import qq_db_read
        dr = (acct.get("cfg") or {}).get("db_read") or {}
        key_cache = os.path.join(BASE_DIR, "qq_db_key.json")
        reader = qq_db_read.QqDbReader(
            db_dir=dr.get("db_dir"), uin=dr.get("uin"),
            chl_root=dr.get("chl_root"), key_cache=key_cache).open()
        name_resolver = getattr(reader, "chat_name", None)
        try:
            con = reader._open_image(reader._image("files_in_chat.db"))
            rows = con.execute(
                "SELECT [40001],[45402],[45405],[40050],[40021],[40027] "
                "FROM files_in_chat_table"
            ).fetchall()
            con.close()
            for msg_id, filename, size, ts, peer, conv in rows:
                if not filename:
                    continue
                key = os.path.basename(str(filename)).lower()
                file_by_name[key] = {"msg_id": str(msg_id or ""), "size": size,
                                    "ts": ts, "peer": peer, "conv": conv}
        except Exception as e:
            log("⚠️ [%s] QQ files_in_chat 索引读取失败（仍按文件归档）：%s" % (acct["label"], e))
        try:
            for m in reader.new_messages(int(since)):
                msg_by_id[str(m.get("id"))] = m
        except Exception as e:
            log("⚠️ [%s] QQ 图片消息元数据扫描失败（仍按文件归档）：%s" % (acct["label"], e))
    except Exception as e:
        log("⚠️ [%s] QQ 读库不可用（仍按 Pic 目录归档）：%s" % (acct["label"], e))
    finally:
        if reader is not None:
            try:
                reader.close()
            except Exception:
                pass
    return file_by_name, msg_by_id, name_resolver


def _qq_archived_source_paths():
    paths = set()
    if not os.path.exists(ARCHIVE):
        return paths
    with open(ARCHIVE, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if rec.get("platform") == "qq" and rec.get("status") == "ok" and rec.get("src"):
                paths.add(os.path.normcase(os.path.abspath(rec["src"])))
    return paths


def process_qq_account(acct, state, budget):
    pic_root = qq_pic_root(acct)
    files = scan_qq_ori(pic_root)
    seen_qq = state.setdefault("seen_qq", [])
    archived_src = _qq_archived_source_paths()
    fresh = []
    for item in files:
        stem, path, _mtime, _size = item
        # stem 用于常规去重；同一 stem 跨月/跨扩展名的物理路径仍应各归档一次。
        if stem not in seen_qq or os.path.normcase(os.path.abspath(path)) not in archived_src:
            fresh.append(item)
    if not fresh:
        return
    fresh = fresh[-MAX_NEW:]
    since = int(min(t for _s, _p, t, _sz in fresh)) - 30 * 24 * 3600
    file_by_name, msg_by_id, chat_name = _qq_message_index(acct, since)
    mon_dir = os.path.join(STORE_DIR, acct["label"])
    for stem, path, mtime, size in fresh:
        if budget[0] <= 0:
            break
        budget[0] -= 1
        ext = os.path.splitext(path)[1].lower()
        rec = {
            "id": stem, "ts": int(mtime), "time": now_str(int(mtime)),
            "platform": "qq", "account": acct["label"],
            "chat": "", "sender": "", "src": path, "path": "", "ext": ext,
            "status": "failed", "reason": "", "tier": "original",
            "container": "plaintext_ntqq_pic",
        }
        try:
            data = open(path, "rb").read()
            finalized, out_ext, detail = _rasterize_image(data)
            if not finalized:
                raise RuntimeError(detail or "QQ 图片头校验失败")
            ext = out_ext or ext
            img_md5 = hashlib.md5(data).hexdigest()
            row = file_by_name.get(os.path.basename(path).lower(), {})
            msg = msg_by_id.get(str(row.get("msg_id") or ""), {})
            chat_key = msg.get("chat_key") or ""
            chat = ""
            if chat_key and callable(chat_name):
                try:
                    chat = chat_name(chat_key) or ""
                except Exception:
                    chat = ""
            if not chat:
                chat = chat_key
            rec.update({
                "status": "ok", "chat": chat, "sender": msg.get("sender") or "",
                "msg_id": row.get("msg_id") or msg.get("id") or "",
                "payload_md5": img_md5, "bytes": len(data),
                "meta_match": bool(row or msg),
            })
            sub = time.strftime("%Y-%m", time.localtime(mtime))
            out_dir = os.path.join(mon_dir, sub)
            os.makedirs(out_dir, exist_ok=True)
            out_path = os.path.join(out_dir, stem + ext)
            with open(out_path, "wb") as f:
                f.write(finalized)
            rec["path"] = out_path
        except Exception as e:
            rec["reason"] = str(e)[:200]
        write_record(rec)
        if stem not in seen_qq:
            seen_qq.append(stem)
    if len(seen_qq) > 8000:
        state["seen_qq"] = seen_qq[-5000:]
    save_json(STATE, state)


def qq_local_pic_summary(acct, since):
    """供小时巡检：只统计时间窗内本机已下载的 QQ 原图，不把未下载远端图当作解密失败。"""
    root = qq_pic_root(acct)
    files = [(s, p, t, sz) for s, p, t, sz in scan_qq_ori(root) if t >= since]
    latest = max(files, key=lambda x: x[2], default=None)
    return {
        "pic_root_exists": os.path.isdir(root),
        "ori_count_in_window": len(files),
        "latest_time": now_str(int(latest[2])) if latest else "",
        "latest_size": latest[3] if latest else 0,
    }


# ---------- 主循环 ----------

def run_once(since=None, retry_failed=False):
    state = load_state()
    budget = [MAX_NEW * 4]
    for acct in wb_accounts.monitored():
        cfg = acct.get("cfg") or {}
        if not (cfg.get("media_store") or {}).get("enabled", True):
            continue
        try:
            if acct["platform"] == "wechat":
                process_account(acct, state, budget, retry_failed=retry_failed)
            elif acct["platform"] == "qq":
                process_qq_account(acct, state, budget)
        except Exception as e:
            log("⚠️ [%s] 图片存档异常：%s" % (acct["label"], e))
    save_json(STATE, state)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="跑一轮即退出")
    ap.add_argument("--since", type=int, default=None, help="配合 --once 回看（unix 秒）")
    ap.add_argument("--retry-failed", action="store_true", help="重试 media_archive.jsonl 中失败且源文件仍在的微信样本")
    args = ap.parse_args()
    try:
        ctypes.windll.kernel32.SetConsoleTitleW("wb_media_store")
    except Exception:
        pass
    if args.once:
        run_once(args.since, retry_failed=args.retry_failed)
        return
    log("🖼️ 图片自动解密存档守护启动（轮询 %ds）" % POLL)
    while True:
        try:
            run_once()
        except Exception as e:
            log("⚠️ 轮次异常：%s" % e)
        time.sleep(POLL)


if __name__ == "__main__":
    main()
