"""统一 LLM 调用层。

对外只有三个能力：
    client.chat(messages, override)        一次性返回全文
    client.stream(messages, override)      流式 yield 文本增量
    client.test(backend_name)              连通性自检

支持后端类型：
    openai  —— 任何 OpenAI 兼容 /chat/completions（DeepSeek、Moonshot、vLLM……）
    ollama  —— 本地 Ollama /api/chat

约定：override 是议员自己那层配置（backend/model/temperature/max_tokens），
缺省字段回落到 config.json 里的后端配置。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Iterator

import requests

from . import config as cfgmod


class LLMError(RuntimeError):
    """所有可预期的调用异常都收敛成这一种，UI 直接展示 e。"""


@dataclass
class LLMSettings:
    backend_name: str
    type: str
    base_url: str
    api_key: str
    model: str
    temperature: float
    max_tokens: int
    timeout: int
    thinking: bool

    def describe(self) -> str:
        return f"{self.backend_name} · {self.model}"


class LLMClient:
    def __init__(self, cfg: dict[str, Any] | None = None) -> None:
        self.cfg = cfg or cfgmod.load_config()

    # ------------------------------------------------------------ 配置解析
    def settings_for(self, override: dict[str, Any] | None = None) -> LLMSettings:
        override = dict(override or {})
        backend = cfgmod.get_backend(self.cfg, override.get("backend"))
        return LLMSettings(
            backend_name=backend["name"],
            type=backend.get("type", "openai"),
            base_url=(backend.get("base_url") or "").rstrip("/"),
            api_key=cfgmod.resolve_api_key(backend),
            model=override.get("model") or backend.get("model", ""),
            temperature=float(
                override.get("temperature", backend.get("temperature", 0.85))
            ),
            max_tokens=int(override.get("max_tokens", backend.get("max_tokens", 900))),
            timeout=int(override.get("timeout", backend.get("timeout", 120))),
            thinking=bool(override.get("thinking", backend.get("thinking", False))),
        )

    # ------------------------------------------------------------ 对外接口
    def chat(
        self,
        messages: list[dict[str, str]],
        override: dict[str, Any] | None = None,
    ) -> str:
        settings = self.settings_for(override)
        self._check_ready(settings)
        if settings.type == "ollama":
            return self._ollama_chat(messages, settings)
        return self._openai_chat(messages, settings)

    def stream(
        self,
        messages: list[dict[str, str]],
        override: dict[str, Any] | None = None,
    ) -> Iterator[str]:
        settings = self.settings_for(override)
        self._check_ready(settings)
        if settings.type == "ollama":
            yield from self._ollama_stream(messages, settings)
        else:
            yield from self._openai_stream(messages, settings)

    def test(self, backend_name: str | None = None) -> str:
        """最小连通性测试，返回模型回复片段。"""
        override = {"backend": backend_name} if backend_name else {}
        text = self.chat(
            [
                {"role": "system", "content": "你是一个连通性测试端点。"},
                {"role": "user", "content": "只回复两个字：在任。"},
            ],
            override,
        )
        return (text or "").strip()[:80]

    # ------------------------------------------------------------ 内部实现
    @staticmethod
    def _check_ready(settings: LLMSettings) -> None:
        if not settings.base_url:
            raise LLMError(f"后端 {settings.backend_name} 未配置 base_url")
        if settings.type == "openai" and not settings.api_key:
            raise LLMError(
                f"后端 {settings.backend_name} 缺少 API Key："
                f"请写入 .env 或 data/config.json 的 api_key 字段"
            )

    def _openai_payload(
        self, messages: list[dict[str, str]], settings: LLMSettings, stream: bool
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": settings.model,
            "messages": messages,
            "temperature": settings.temperature,
            "max_tokens": settings.max_tokens,
            "stream": stream,
        }
        if settings.thinking:
            payload["thinking"] = {"type": "enabled"}
        return payload

    def _openai_headers(self, settings: LLMSettings) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if settings.api_key:
            headers["Authorization"] = f"Bearer {settings.api_key}"
        return headers

    def _openai_chat(
        self, messages: list[dict[str, str]], settings: LLMSettings
    ) -> str:
        url = f"{settings.base_url}/chat/completions"
        payload = self._openai_payload(messages, settings, stream=False)
        last_err: Exception | None = None
        for attempt in range(2):
            try:
                resp = requests.post(
                    url,
                    json=payload,
                    headers=self._openai_headers(settings),
                    timeout=settings.timeout,
                )
                if resp.status_code != 200:
                    raise LLMError(
                        f"{settings.describe()} 返回 {resp.status_code}："
                        f"{resp.text[:300]}"
                    )
                data = resp.json()
                return (data["choices"][0]["message"].get("content") or "").strip()
            except (requests.RequestException, LLMError, KeyError, ValueError) as exc:
                last_err = exc
                if isinstance(exc, LLMError) and "返回 4" in str(exc):
                    break
                if attempt == 0:
                    time.sleep(1.5)
        raise LLMError(str(last_err)) if last_err else LLMError("调用失败")

    def _openai_stream(
        self, messages: list[dict[str, str]], settings: LLMSettings
    ) -> Iterator[str]:
        url = f"{settings.base_url}/chat/completions"
        payload = self._openai_payload(messages, settings, stream=True)
        try:
            with requests.post(
                url,
                json=payload,
                headers=self._openai_headers(settings),
                timeout=settings.timeout,
                stream=True,
            ) as resp:
                if resp.status_code != 200:
                    body = resp.text[:300]
                    raise LLMError(
                        f"{settings.describe()} 返回 {resp.status_code}：{body}"
                    )
                for raw in resp.iter_lines(decode_unicode=True):
                    if not raw:
                        continue
                    line = raw.strip()
                    if line.startswith("data:"):
                        line = line[5:].strip()
                    if line in ("", "[DONE]"):
                        if line == "[DONE]":
                            break
                        continue
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    choices = event.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    piece = delta.get("content")
                    if piece:
                        yield piece
        except requests.RequestException as exc:
            raise LLMError(f"流式请求失败：{exc}") from exc

    def _ollama_chat(
        self, messages: list[dict[str, str]], settings: LLMSettings
    ) -> str:
        url = f"{settings.base_url}/api/chat"
        payload = {
            "model": settings.model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": settings.temperature,
                "num_predict": settings.max_tokens,
            },
        }
        try:
            resp = requests.post(url, json=payload, timeout=settings.timeout)
        except requests.RequestException as exc:
            raise LLMError(
                f"无法连接 Ollama（{settings.base_url}），请确认 `ollama serve` 正在运行"
            ) from exc
        if resp.status_code != 200:
            raise LLMError(f"Ollama 返回 {resp.status_code}：{resp.text[:300]}")
        data = resp.json()
        return ((data.get("message") or {}).get("content") or "").strip()

    def _ollama_stream(
        self, messages: list[dict[str, str]], settings: LLMSettings
    ) -> Iterator[str]:
        url = f"{settings.base_url}/api/chat"
        payload = {
            "model": settings.model,
            "messages": messages,
            "stream": True,
            "options": {
                "temperature": settings.temperature,
                "num_predict": settings.max_tokens,
            },
        }
        try:
            with requests.post(
                url, json=payload, timeout=settings.timeout, stream=True
            ) as resp:
                if resp.status_code != 200:
                    raise LLMError(f"Ollama 返回 {resp.status_code}：{resp.text[:300]}")
                for raw in resp.iter_lines(decode_unicode=True):
                    if not raw:
                        continue
                    try:
                        event = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    piece = (event.get("message") or {}).get("content")
                    if piece:
                        yield piece
                    if event.get("done"):
                        break
        except requests.RequestException as exc:
            raise LLMError(
                f"无法连接 Ollama（{settings.base_url}），请确认 `ollama serve` 正在运行"
            ) from exc


def parse_vote_json(text: str) -> tuple[str, str] | None:
    """从模型输出里抠出 {"vote": ..., "reason": ...}，容忍多余文本。"""
    from .models import VOTE_CHOICES

    if not text:
        return None
    cleaned = text.strip().strip("`")
    start, end = cleaned.find("{"), cleaned.rfind("}")
    candidate = cleaned[start : end + 1] if start != -1 and end != -1 else cleaned
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError:
        data = None
    if isinstance(data, dict):
        vote = str(data.get("vote") or data.get("choice") or "").strip()
        reason = str(data.get("reason") or "").strip()
        if vote in VOTE_CHOICES:
            return vote, reason
    for choice in VOTE_CHOICES:
        if choice in cleaned:
            return choice, cleaned.replace(choice, "", 1).strip(" ：:")
    return None


def parse_second_json(text: str) -> tuple[bool, str] | None:
    """解析附议判定：{"second": true/false, "reason": "..."}。"""
    if not text:
        return None
    cleaned = text.strip().strip("`")
    start, end = cleaned.find("{"), cleaned.rfind("}")
    candidate = cleaned[start : end + 1] if start != -1 and end != -1 else cleaned
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError:
        data = None
    if isinstance(data, dict):
        flag = data.get("second")
        if isinstance(flag, str):
            flag = flag.strip().lower() in ("true", "yes", "附议", "是")
        if isinstance(flag, bool):
            return flag, str(data.get("reason") or "").strip()
    if "不附议" in cleaned or '"second": false' in cleaned.lower():
        return False, cleaned[:80]
    if "附议" in cleaned:
        return True, cleaned[:80]
    return None
