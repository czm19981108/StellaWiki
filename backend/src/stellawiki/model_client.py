"""Small OpenAI-compatible client for M4 summaries and embeddings."""

from __future__ import annotations

import asyncio
import json
import os
import time
from email.utils import parsedate_to_datetime
from collections.abc import Awaitable, Callable
from typing import Any

import httpx


class SummaryTruncatedError(RuntimeError):
    """The model stopped because the requested output budget was exhausted."""


class IncompleteChatStreamError(RuntimeError):
    """The streaming response ended before a complete answer was received."""


class EmptyChatSummaryError(RuntimeError):
    """The stream completed without any user-visible answer text."""


class ModelClient:
    def __init__(self, base_url: str, api_key: str, chat_model: str,
                 embedding_model: str, dimensions: int, timeout: float = 300,
                 max_attempts: int = 1, retry_backoff: float = 1,
                 recorder: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
                 summary_max_tokens: int = 2400,
                 embedding_base_url: str | None = None,
                 embedding_api_key: str | None = None) -> None:
        self.chat_base_url = base_url.rstrip("/")
        self.embedding_base_url = (embedding_base_url or base_url).rstrip("/")
        self.chat_api_key = api_key
        self.embedding_api_key = embedding_api_key or api_key
        self.chat_model = chat_model
        self.embedding_model = embedding_model
        self.dimensions = dimensions
        self.timeout = timeout
        self.chat_protocol = os.getenv("CHAT_PROTOCOL", "chat_completions").strip().lower()
        if self.chat_protocol not in {"chat_completions", "responses"}:
            raise ValueError("CHAT_PROTOCOL must be chat_completions or responses")
        self.max_attempts = max_attempts
        self.retry_backoff = retry_backoff
        self.recorder = recorder
        self.summary_max_tokens = summary_max_tokens
        self._next_request = {}
        if self.summary_max_tokens < 1:
            raise ValueError("summary max tokens must be positive")

    async def _pace(self, kind: str) -> None:
        interval = float(os.getenv(f"{kind}_MIN_INTERVAL_SECONDS", "0"))
        if interval > 0:
            now = time.monotonic()
            slot = max(now, self._next_request.get(kind, now))
            self._next_request[kind] = slot + interval
            if slot > now:
                await asyncio.sleep(slot - now)

    def _delay(self, exc: Exception, attempt: int) -> float:
        delay = min(120, self.retry_backoff * 2 ** (attempt - 1))
        if isinstance(exc, httpx.HTTPStatusError):
            hint = exc.response.headers.get("retry-after")
            if hint:
                try:
                    seconds = int(hint)
                except ValueError:
                    try:
                        seconds = parsedate_to_datetime(hint).timestamp() - time.time()
                    except (ValueError, TypeError, OverflowError):
                        return delay
                return max(delay, seconds)
        return delay

    @classmethod
    def from_env(cls) -> "ModelClient":
        legacy_key = os.getenv("MODEL_API_KEY")
        chat_key = os.getenv("CHAT_API_KEY") or legacy_key
        embedding_key = os.getenv("EMBEDDING_API_KEY") or legacy_key or chat_key
        if not chat_key or not embedding_key:
            raise RuntimeError("missing chat or embedding model API key")
        legacy_url = os.getenv("MODEL_BASE_URL", "http://12.103.68.138:8081/v1")
        return cls(
            base_url=os.getenv("CHAT_BASE_URL") or legacy_url,
            api_key=chat_key,
            chat_model=os.getenv("CHAT_MODEL", "Qwen3.6-27B-ascend"),
            embedding_model=os.getenv("EMBEDDING_MODEL", "Qwen3-Embedding-0.6B"),
            dimensions=int(os.getenv("EMBEDDING_DIMENSIONS", "1024")),
            timeout=float(os.getenv("MODEL_REQUEST_TIMEOUT_SECONDS", "300")),
            max_attempts=int(os.getenv("MODEL_REQUEST_MAX_ATTEMPTS", "3")),
            retry_backoff=float(os.getenv("MODEL_RETRY_BACKOFF_SECONDS", "2")),
            summary_max_tokens=int(os.getenv("SUMMARY_MAX_TOKENS", "2400")),
            embedding_base_url=(os.getenv("EMBEDDING_BASE_URL") or
                                os.getenv("CHAT_BASE_URL") or legacy_url),
            embedding_api_key=embedding_key,
        )

    @staticmethod
    def _headers(api_key: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {api_key}"}

    async def _record(self, event: dict[str, Any]) -> None:
        if self.recorder is None:
            return
        try:
            await self.recorder(event)
        except Exception:
            pass  # telemetry must never break model work

    @staticmethod
    def _usage(data: dict[str, Any]) -> tuple[int | None, int | None]:
        usage = data.get("usage") or {}
        return usage.get("prompt_tokens"), usage.get("completion_tokens")

    @staticmethod
    def _retryable_chat_error(exc: Exception) -> bool:
        if isinstance(exc, (httpx.TransportError, IncompleteChatStreamError)):
            return True
        return (
            isinstance(exc, httpx.HTTPStatusError)
            and exc.response.status_code in {429, 502, 503, 504}
        )

    @staticmethod
    def _chat_error_name(exc: Exception) -> str:
        if isinstance(exc, httpx.HTTPStatusError):
            return f"HTTPStatusError status={exc.response.status_code}"
        return type(exc).__name__

    async def summarize(self, facts: str, phase: str = "summary",
                        max_tokens: int | None = None) -> str:
        output_limit = max_tokens or self.summary_max_tokens
        if output_limit < 1:
            raise ValueError("summary max tokens must be positive")
        payload = {
            "model": self.chat_model,
            "messages": [
                {"role": "system", "content": (
                    "你是代码架构事实摘要器。只能依据输入事实，用中文简洁总结；"
                    "不得猜测业务含义，缺失信息明确写未知。"
                )},
                {"role": "user", "content": facts},
            ],
            "temperature": 0,
            "max_tokens": output_limit,
            "stream": True,
        }
        if self.chat_model.lower() == "glm-4.7-flash":
            payload["thinking"] = {"type": "disabled"}
        if os.getenv("CHAT_STREAM_INCLUDE_USAGE", "false").lower() in {"1", "true", "yes"}:
            payload["stream_options"] = {"include_usage": True}
        endpoint = "chat/completions"
        if self.chat_protocol == "responses":
            endpoint = "responses"
            payload = {
                "model": self.chat_model, "store": False, "stream": True,
                "instructions": payload["messages"][0]["content"],
                "input": [{"role": "user", "content": [{"type": "input_text", "text": facts}]}],
                "max_output_tokens": output_limit,
            }
        for attempt in range(1, self.max_attempts + 1):
            await self._pace("CHAT")
            started = time.perf_counter()
            try:
                content_parts: list[str] = []
                finish_reason = None
                usage_data: dict[str, Any] = {}
                reasoning_characters = 0
                done_received = False
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    async with client.stream(
                        "POST", f"{self.chat_base_url}/{endpoint}",
                        headers={**self._headers(self.chat_api_key), "Accept": "text/event-stream"},
                        json=payload,
                    ) as response:
                        response.raise_for_status()
                        async for line in response.aiter_lines():
                            if not line.startswith("data:"):
                                continue
                            raw = line[5:].strip()
                            if raw == "[DONE]":
                                done_received = True
                                break
                            try:
                                data = json.loads(raw)
                            except json.JSONDecodeError as exc:
                                raise IncompleteChatStreamError(
                                    "chat stream returned invalid JSON"
                                ) from exc
                            if self.chat_protocol == "responses":
                                event = data.get("type")
                                if event == "response.output_text.delta":
                                    content_parts.append(data["delta"])
                                elif event in {"response.completed", "response.incomplete",
                                               "response.failed", "error"}:
                                    result = data.get("response") or {}
                                    usage = result.get("usage") or {}
                                    if usage:
                                        usage_data = {"usage": {
                                            "prompt_tokens": usage.get("input_tokens"),
                                            "completion_tokens": usage.get("output_tokens"),
                                        }}
                                    reason = (result.get("incomplete_details") or {}).get("reason")
                                    if event == "response.completed" and result.get("status") == "completed":
                                        finish_reason = "stop"
                                    elif event == "response.incomplete" and reason == "max_output_tokens":
                                        finish_reason = "length"
                                    else:
                                        raise RuntimeError("Responses API did not complete successfully")
                                    done_received = True
                                    break
                                continue
                            if data.get("usage"):
                                usage_data = data
                            choices = data.get("choices") or []
                            if not choices:
                                continue
                            choice = choices[0]
                            finish_reason = choice.get("finish_reason") or finish_reason
                            content = (choice.get("delta") or {}).get("content")
                            if isinstance(content, str):
                                content_parts.append(content)
                            reasoning = (choice.get("delta") or {}).get("reasoning_content")
                            if isinstance(reasoning, str):
                                reasoning_characters += len(reasoning)
                if not done_received:
                    raise IncompleteChatStreamError(
                        "chat stream ended before response.completed"
                        if self.chat_protocol == "responses" else "chat stream ended before [DONE]"
                    )
                if finish_reason is None:
                    raise IncompleteChatStreamError(
                        "chat stream ended without finish_reason"
                    )
                content = "".join(content_parts).strip()
                input_tokens, output_tokens = self._usage(usage_data)
                truncated = finish_reason == "length" or (
                    finish_reason is None and output_tokens is not None and
                    output_tokens >= output_limit
                )
                if truncated:
                    await self._record({
                        "phase": phase, "request_kind": "chat", "model": self.chat_model,
                        "batch_size": 1, "input_items": 1,
                        "input_characters": len(facts), "input_tokens": input_tokens,
                        "output_tokens": output_tokens, "max_output_tokens": output_limit,
                        "output_characters": sum(map(len, content_parts)),
                        "reasoning_characters": reasoning_characters,
                        "usage_source": "gateway" if usage_data else "unavailable",
                        "finish_reason": finish_reason or "inferred-length",
                        "truncated": True,
                        "duration_ms": round((time.perf_counter() - started) * 1000),
                        "status": "failed", "error_type": "OutputTruncated",
                    })
                    raise SummaryTruncatedError(
                        f"chat summary truncated at max_tokens={output_limit}"
                    )
                if not content:
                    raise EmptyChatSummaryError("chat response returned an empty summary")
            except SummaryTruncatedError:
                raise
            except (httpx.HTTPError, ValueError, KeyError, IndexError,
                    TypeError, AttributeError, RuntimeError) as exc:
                input_tokens, output_tokens = self._usage(usage_data)
                await self._record({
                    "phase": phase, "request_kind": "chat", "model": self.chat_model,
                    "batch_size": 1, "input_items": 1, "input_characters": len(facts),
                    "input_tokens": input_tokens, "output_tokens": output_tokens,
                    "output_characters": sum(map(len, content_parts)),
                    "reasoning_characters": reasoning_characters,
                    "usage_source": "gateway" if usage_data else "unavailable",
                    "max_output_tokens": output_limit, "finish_reason": finish_reason,
                    "truncated": False,
                    "duration_ms": round((time.perf_counter() - started) * 1000),
                    "status": "failed", "error_type": type(exc).__name__,
                })
                if self._retryable_chat_error(exc) and attempt < self.max_attempts:
                    delay = self._delay(exc, attempt)
                    if delay <= 120:
                        await asyncio.sleep(delay)
                        continue
                if isinstance(exc, RuntimeError):
                    raise
                raise RuntimeError(
                    f"chat model request failed: {self._chat_error_name(exc)}"
                ) from exc
            break
        await self._record({
            "phase": phase, "request_kind": "chat", "model": self.chat_model,
            "batch_size": 1, "input_items": 1, "input_characters": len(facts),
            "input_tokens": input_tokens, "output_tokens": output_tokens,
            "output_characters": sum(map(len, content_parts)),
            "reasoning_characters": reasoning_characters,
            "usage_source": "gateway" if usage_data else "unavailable",
            "max_output_tokens": output_limit, "finish_reason": finish_reason,
            "truncated": False,
            "duration_ms": round((time.perf_counter() - started) * 1000),
            "status": "succeeded", "error_type": None,
        })
        return content

    async def embed(self, texts: list[str], phase: str = "embedding") -> list[list[float]]:
        for attempt in range(1, self.max_attempts + 1):
            await self._pace("EMBEDDING")
            try:
                return await self._embed_once(texts, phase)
            except RuntimeError as err:
                cause = err.__cause__
                if attempt == self.max_attempts or not self._retryable_chat_error(cause):
                    raise
                delay = self._delay(cause, attempt)
                if delay > 120:
                    raise
                await asyncio.sleep(delay)
        raise ValueError("max_attempts must be positive")

    async def _embed_once(self, texts: list[str], phase: str) -> list[list[float]]:
        if not texts:
            return []
        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.embedding_base_url}/embeddings",
                    headers=self._headers(self.embedding_api_key),
                    json={"model": self.embedding_model, "input": texts},
                )
            response.raise_for_status()
            data = response.json()
            rows = sorted(data.get("data", []), key=lambda item: item.get("index", 0))
            vectors = [row.get("embedding") for row in rows]
            if len(vectors) != len(texts) or any(not isinstance(vector, list) for vector in vectors):
                raise RuntimeError("embedding response count does not match input")
            if any(len(vector) != self.dimensions for vector in vectors):
                raise RuntimeError(f"embedding dimension must be {self.dimensions}")
        except (httpx.HTTPError, ValueError, TypeError, AttributeError, RuntimeError) as exc:
            await self._record({
                "phase": phase, "request_kind": "embedding",
                "model": self.embedding_model, "batch_size": len(texts),
                "input_items": len(texts),
                "input_characters": sum(len(text) for text in texts),
                "output_characters": 0, "reasoning_characters": 0,
                "usage_source": "unavailable",
                "max_output_tokens": None, "finish_reason": None,
                "truncated": False,
                "duration_ms": round((time.perf_counter() - started) * 1000),
                "status": "failed", "error_type": type(exc).__name__,
            })
            if isinstance(exc, RuntimeError):
                raise
            raise RuntimeError(f"embedding model request failed: {type(exc).__name__}") from exc
        input_tokens, output_tokens = self._usage(data)
        await self._record({
            "phase": phase, "request_kind": "embedding",
            "model": self.embedding_model, "batch_size": len(texts),
            "input_items": len(texts),
            "input_characters": sum(len(text) for text in texts),
            "input_tokens": input_tokens, "output_tokens": output_tokens,
            "output_characters": 0, "reasoning_characters": 0,
            "usage_source": "gateway" if data.get("usage") else "unavailable",
            "max_output_tokens": None, "finish_reason": None,
            "truncated": False,
            "duration_ms": round((time.perf_counter() - started) * 1000),
            "status": "succeeded", "error_type": None,
        })
        return vectors
