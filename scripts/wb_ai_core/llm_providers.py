# -*- coding: utf-8 -*-
"""LLM / LLMOps 提供方接入（Python 原生实现，未搬用任何第三方项目代码）。

三类提供方，统一 generate(messages) -> str 契约：
  - openai : OpenAI 兼容系（DeepSeek / Moonshot / 智谱 / SiliconFlow / 百炼兼容模式 /
             Ollama / LM Studio / ModelScope / OneAPI 等，POST {base}/chat/completions）
  - dify   : Dify 应用（POST {base}/chat-messages，blocking，多轮记录 conversation_id）
  - coze   : 扣子（POST /v3/chat 建会话 → 轮询 retrieve → message/list 取 answer）

messages 为 [{"role": "system"|"user"|"assistant", "content": "..."}]。
失败一律抛 ProviderError，供 router 按路由链回退到下一步。
"""
import time

import requests

DEFAULT_TIMEOUT = 90  # 长回复（客服话术）给足时间，可用配置覆盖


class ProviderError(Exception):
    """提供方调用失败（网络/鉴权/格式），router 捕获后回退下一步。"""


def _flatten(messages):
    """把 messages 摊成 (system 拼接文本, 用户提问文本)。"""
    sys_parts, last_user = [], ""
    for m in messages or []:
        role = str((m or {}).get("role") or "")
        content = str((m or {}).get("content") or "")
        if role == "system":
            sys_parts.append(content)
        elif role == "user":
            last_user = content
    system = "\n".join(p for p in sys_parts if p).strip()
    return system, last_user


def _query_text(messages):
    """Dify / 扣子没有独立 system 通道，把人设拼在提问前面。"""
    system, user = _flatten(messages)
    if system:
        return "%s\n\n【客户发来的消息】\n%s" % (system, user)
    return user


class BaseProvider:
    kind = "openai"

    def __init__(self, cfg):
        self.cfg = dict(cfg or {})
        self.api_base = str(self.cfg.get("api_base") or "").rstrip("/")
        self.api_key = str(self.cfg.get("api_key") or "")
        self.model = str(self.cfg.get("model") or "")
        self.temperature = self.cfg.get("temperature")
        self.timeout = float(self.cfg.get("timeout") or DEFAULT_TIMEOUT)

    def generate(self, messages, *, user="wb_bot", timeout=None):
        raise NotImplementedError


class OpenAICompatProvider(BaseProvider):
    """OpenAI 兼容 /chat/completions。"""

    kind = "openai"

    def _url(self):
        if self.api_base.endswith("/chat/completions"):
            return self.api_base
        return self.api_base + "/chat/completions"

    def generate(self, messages, *, user="wb_bot", timeout=None):
        if not self.api_base:
            raise ProviderError("缺 API 地址")
        if not self.model:
            raise ProviderError("缺模型名")
        body = {"model": self.model, "messages": list(messages or [])}
        if self.temperature is not None:
            try:
                body["temperature"] = float(self.temperature)
            except (TypeError, ValueError):
                pass
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        try:
            r = requests.post(self._url(), headers=headers, json=body,
                              timeout=timeout or self.timeout)
        except requests.RequestException as e:
            raise ProviderError("请求失败：%s" % e)
        if r.status_code != 200:
            raise ProviderError("HTTP %s：%s" % (r.status_code, r.text[:200]))
        try:
            j = r.json()
            content = ((j.get("choices") or [{}])[0].get("message") or {}).get("content")
        except Exception as e:
            raise ProviderError("响应解析失败：%s" % e)
        if not (content or "").strip():
            raise ProviderError("模型返回空回复")
        return content.strip()


class DifyProvider(BaseProvider):
    """Dify 应用（chat-messages，blocking）。多轮靠 conversation_id，存实例上。"""

    kind = "dify"

    def __init__(self, cfg):
        super().__init__(cfg)
        self._conv = ""  # conversation_id：同一 provider 实例内保持多轮上下文

    def generate(self, messages, *, user="wb_bot", timeout=None):
        if not self.api_base:
            raise ProviderError("缺 Dify API 地址")
        body = {
            "inputs": {},
            "query": _query_text(messages),
            "response_mode": "blocking",
            "conversation_id": self._conv,
            "user": user,
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        url = self.api_base + "/chat-messages"
        try:
            r = requests.post(url, headers=headers, json=body, timeout=timeout or self.timeout)
        except requests.RequestException as e:
            raise ProviderError("请求失败：%s" % e)
        if r.status_code != 200:
            raise ProviderError("HTTP %s：%s" % (r.status_code, r.text[:200]))
        try:
            j = r.json()
        except Exception as e:
            raise ProviderError("响应解析失败：%s" % e)
        answer = (j.get("answer") or "").strip()
        if not answer:
            raise ProviderError("Dify 返回空回复：%s" % r.text[:200])
        conv = str(j.get("conversation_id") or "")
        if conv:
            self._conv = conv
        return answer


class CozeProvider(BaseProvider):
    """扣子（Coze）开放 API v3：建会话轮询到 completed，再取 type=answer 的回复。"""

    kind = "coze"
    POLL_INTERVAL = 1.5
    POLL_MAX = 60  # 最多等 90 秒左右

    def generate(self, messages, *, user="wb_bot", timeout=None):
        if not self.api_base:
            self.api_base = "https://api.coze.cn"
        bot_id = self.model  # 扣子的 bot_id 填在「模型」栏
        if not bot_id:
            raise ProviderError("缺 bot_id（填在模型栏）")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        try:
            r = requests.post(
                self.api_base + "/v3/chat",
                headers=headers,
                json={
                    "bot_id": bot_id,
                    "user_id": user,
                    "additional_messages": [{"role": "user", "content": _query_text(messages)}],
                    "stream": False,
                    "auto_save_history": True,
                },
                timeout=timeout or self.timeout,
            )
        except requests.RequestException as e:
            raise ProviderError("请求失败：%s" % e)
        if r.status_code != 200:
            raise ProviderError("HTTP %s：%s" % (r.status_code, r.text[:200]))
        try:
            j = r.json()
        except Exception as e:
            raise ProviderError("响应解析失败：%s" % e)
        if j.get("code") not in (0, None):
            raise ProviderError("扣子返回错误 code=%s：%s" % (j.get("code"), str(j.get("msg"))[:160]))
        data = j.get("data") or {}
        chat_id = str(data.get("id") or "")
        conv_id = str(data.get("conversation_id") or "")
        if not chat_id or not conv_id:
            raise ProviderError("扣子没返回会话 id：%s" % r.text[:200])

        status = str(data.get("status") or "")
        for _ in range(self.POLL_MAX):
            if status in ("completed", "failed", "canceled"):
                break
            time.sleep(self.POLL_INTERVAL)
            try:
                g = requests.get(
                    self.api_base + "/v3/chat/retrieve",
                    headers=headers,
                    params={"conversation_id": conv_id, "chat_id": chat_id},
                    timeout=20,
                )
                gj = g.json()
                status = str(((gj.get("data") or {}) if isinstance(gj, dict) else {}).get("status") or "")
            except Exception as e:
                raise ProviderError("轮询失败：%s" % e)
        if status != "completed":
            raise ProviderError("扣子执行未完成 status=%s" % status)

        try:
            m = requests.get(
                self.api_base + "/v3/chat/message/list",
                headers=headers,
                params={"conversation_id": conv_id, "chat_id": chat_id},
                timeout=20,
            )
            mj = m.json()
        except Exception as e:
            raise ProviderError("取回复失败：%s" % e)
        items = (mj.get("data") or []) if isinstance(mj, dict) else []
        answers = [str(it.get("content") or "").strip()
                   for it in items if str(it.get("type") or "") == "answer"]
        answer = "\n".join(a for a in answers if a).strip()
        if not answer:
            raise ProviderError("扣子返回空回复")
        return answer


PROVIDER_CLASSES = {"openai": OpenAICompatProvider,
                    "dify": DifyProvider,
                    "coze": CozeProvider}


def make_provider(cfg):
    """按配置建提供方实例。type 缺省按 openai。"""
    kind = str((cfg or {}).get("type") or "openai").strip().lower()
    cls = PROVIDER_CLASSES.get(kind, OpenAICompatProvider)
    return cls(cfg)


def test_provider(cfg):
    """连通性测试：发一句 ping。返回 {ok, msg, ms}。"""
    t0 = time.time()
    try:
        reply = make_provider(cfg).generate(
            [{"role": "user", "content": "ping"}], timeout=25)
        return {"ok": True, "msg": "连通，回复：%s" % reply[:60], "ms": int((time.time() - t0) * 1000)}
    except Exception as e:
        return {"ok": False, "msg": "测试失败：%s" % str(e)[:160], "ms": int((time.time() - t0) * 1000)}


# 常用预设：面板「快速添加」用。api_key 一律留空由用户填。
#（扣子的 bot_id 填在 model 栏；Dify 不用 model 栏）
PRESETS = [
    {"id": "deepseek", "label": "DeepSeek", "type": "openai",
     "api_base": "https://api.deepseek.com/v1", "model": "deepseek-chat"},
    {"id": "moonshot", "label": "Moonshot (Kimi)", "type": "openai",
     "api_base": "https://api.moonshot.cn/v1", "model": "moonshot-v1-8k"},
    {"id": "zhipu", "label": "智谱 GLM", "type": "openai",
     "api_base": "https://open.bigmodel.cn/api/paas/v4", "model": "glm-4-flash"},
    {"id": "siliconflow", "label": "SiliconFlow", "type": "openai",
     "api_base": "https://api.siliconflow.cn/v1", "model": "deepseek-ai/DeepSeek-V3"},
    {"id": "bailian", "label": "阿里百炼（兼容模式）", "type": "openai",
     "api_base": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen-plus"},
    {"id": "modelscope", "label": "ModelScope", "type": "openai",
     "api_base": "https://api-inference.modelscope.cn/v1", "model": "Qwen/Qwen2.5-7B-Instruct"},
    {"id": "ollama", "label": "Ollama 本地", "type": "openai",
     "api_base": "http://127.0.0.1:11434/v1", "model": "qwen2.5:7b"},
    {"id": "lmstudio", "label": "LM Studio 本地", "type": "openai",
     "api_base": "http://127.0.0.1:1234/v1", "model": ""},
    {"id": "dify", "label": "Dify 应用", "type": "dify",
     "api_base": "https://api.dify.ai/v1", "model": ""},
    {"id": "coze", "label": "扣子（Coze）", "type": "coze",
     "api_base": "https://api.coze.cn", "model": ""},
]
