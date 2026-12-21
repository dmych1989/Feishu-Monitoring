# -*- coding: utf-8 -*-
"""STT / TTS 接口占位。

预留与 llm_providers 同形的接入点：先把配置形状和端点定下来，
后续逐个接实现（Whisper/SenseVoice、Edge-TTS/GPT-SoVITS 等）时不动面板与配置。

配置 scripts/wb_voice.json：
  {"stt": {"type": ""}, "tts": {"type": ""}}
"""
import json
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VOICE_PATH = os.path.join(BASE_DIR, "wb_voice.json")

# 占位清单：id、显示名、备注（与 AstrBot 生态常见选择对齐）
STT_PRESETS = [
    {"id": "whisper", "label": "OpenAI Whisper", "note": "本地/接口转写"},
    {"id": "sensevoice", "label": "SenseVoice", "note": "本地转写（阿里）"},
    {"id": "tencent", "label": "腾讯云 ASR", "note": "接口转写"},
    {"id": "aliyun", "label": "阿里云听悟", "note": "接口转写"},
]
TTS_PRESETS = [
    {"id": "edge-tts", "label": "Edge-TTS", "note": "微软免费合成"},
    {"id": "gpt-sovits", "label": "GPT-SoVITS", "note": "本地克隆合成"},
    {"id": "fishaudio", "label": "FishAudio", "note": "接口克隆合成"},
    {"id": "azure", "label": "Azure TTS", "note": "接口合成"},
    {"id": "volcano", "label": "火山引擎 TTS", "note": "接口合成"},
    {"id": "openai-tts", "label": "OpenAI TTS", "note": "接口合成"},
]


def load_voice(force=False):
    try:
        with open(VOICE_PATH, encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        raw = {}
    return {"stt": {"type": str((raw.get("stt") or {}).get("type") or "")},
            "tts": {"type": str((raw.get("tts") or {}).get("type") or "")}}


def save_voice(cfg):
    tmp = VOICE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg or {"stt": {"type": ""}, "tts": {"type": ""}},
                  f, ensure_ascii=False, indent=2)
    os.replace(tmp, VOICE_PATH)
    return True


def test_voice(kind, cfg):
    """占位自检：只校验选型，真实调用待接入。"""
    presets = STT_PRESETS if kind == "stt" else TTS_PRESETS
    t = str((cfg or {}).get("type") or "")
    if not t:
        return False, "未选型（占位阶段可留空）"
    if t not in {p["id"] for p in presets}:
        return False, "未知类型 %s" % t
    return True, "选型已保存；实现待接入（占位）"
