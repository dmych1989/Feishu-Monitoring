# -*- coding: utf-8 -*-
"""配置备份/还原：把本目录的配置 JSON 打成 zip，密钥字段脱敏后入包。

备份文件在 scripts/backups/wb_backup_<时间戳>.zip。
SECRET_KEYS 里的字段写入 zip 时一律置空（备份可外传/留存不带密钥），
还原时若包里密钥为空而现网配置有值，保留现网密钥（防止误清线上密钥）。

还原只回 *.json 配置文件（不覆盖脚本与数据库）。
"""
import glob
import json
import os
import re
import time
import zipfile

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKUP_DIR = os.path.join(BASE_DIR, "backups")

# 入包的配置（文件名模式）
CONFIG_GLOBS = [
    "wechat_config*.json", "qq_config*.json", "wb_ai_config.json",
    "wb_channels.json", "wb_jobs.json", "wb_personas.json", "wb_voice.json",
    "wake_config.json", "whitelist*.json", "feishu_contact_map.json",
]

# 敏感字段：任何层级命中就置空（含 webhook：URL 里带 access_token）
SECRET_KEYS = {
    "api_key", "api_secret", "app_secret", "secret", "bot_token", "token",
    "access_token", "tenant_access_token", "password", "passwd",
    "corp_secret", "webhook", "open_kfid_secret",
}


def _strip(value):
    """递归脱敏：SECRET_KEYS 命中的键值一律置空字符串。"""
    if isinstance(value, dict):
        return {k: ("" if str(k).lower() in SECRET_KEYS else _strip(v))
                for k, v in value.items()}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value


def _config_files():
    out = []
    for pat in CONFIG_GLOBS:
        out.extend(sorted(glob.glob(os.path.join(BASE_DIR, pat))))
    return sorted(set(out))


def list_backups():
    rows = []
    for p in sorted(glob.glob(os.path.join(BACKUP_DIR, "wb_backup_*.zip")), reverse=True):
        try:
            st = os.stat(p)
            rows.append({"name": os.path.basename(p), "size": st.st_size,
                         "ts": st.st_mtime})
        except OSError:
            continue
    return rows


def create_backup():
    """生成脱敏备份 zip，返回 (ok, msg/文件名)。"""
    os.makedirs(BACKUP_DIR, exist_ok=True)
    name = "wb_backup_%s.zip" % time.strftime("%Y%m%d_%H%M%S")
    path = os.path.join(BACKUP_DIR, name)
    n = 0
    try:
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for fp in _config_files():
                try:
                    with open(fp, encoding="utf-8") as f:
                        data = json.load(f)
                except Exception:
                    continue  # 非 JSON/损坏的跳过，不让一个坏文件毁掉整包
                z.writestr(os.path.basename(fp),
                           json.dumps(_strip(data), ensure_ascii=False, indent=2))
                n += 1
        return True, "%s（%d 个配置，密钥已脱敏）" % (name, n)
    except Exception as e:
        return False, str(e)[:160]


def _safe_name(name):
    """防路径穿越：只认 backups 目录下的 wb_backup_*.zip。"""
    name = os.path.basename(str(name or ""))
    if not re.fullmatch(r"wb_backup_[0-9_]+\.zip", name):
        return None
    path = os.path.join(BACKUP_DIR, name)
    return path if os.path.isfile(path) else None


def _keep_live_secrets(restored, live):
    """还原不带密钥的包时保留现网密钥：包里为空而现网有值 → 用现网值（防误清）。"""
    if isinstance(restored, dict) and isinstance(live, dict):
        for k, v in restored.items():
            if str(k).lower() in SECRET_KEYS:
                if v in (None, "") and live.get(k) not in (None, ""):
                    restored[k] = live[k]
            else:
                _keep_live_secrets(v, live.get(k))
    elif isinstance(restored, list) and isinstance(live, list):
        for i in range(min(len(restored), len(live))):
            _keep_live_secrets(restored[i], live[i])


def restore_backup(name):
    """把 zip 里的 *.json 还原回配置目录（覆盖同名配置）。返回 (ok, msg)。"""
    path = _safe_name(name)
    if not path:
        return False, "备份文件不存在：%s" % name
    try:
        n = 0
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                base = os.path.basename(info.filename)
                if not base.lower().endswith(".json"):
                    continue
                raw = z.read(info)
                # 只收合法 JSON，且写入前再过一遍脱敏（防手工改过的包带密钥）
                data = _strip(json.loads(raw.decode("utf-8")))
                live_path = os.path.join(BASE_DIR, base)
                try:
                    with open(live_path, encoding="utf-8") as f:
                        live = json.load(f)
                except Exception:
                    live = {}
                _keep_live_secrets(data, live)
                with open(live_path, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                n += 1
        return True, "已还原 %d 个配置（备份不含密钥，现网密钥已保留）" % n
    except Exception as e:
        return False, str(e)[:160]


def delete_backup(name):
    path = _safe_name(name)
    if not path:
        return False, "备份文件不存在：%s" % name
    try:
        os.remove(path)
        return True, "已删除"
    except Exception as e:
        return False, str(e)[:160]
