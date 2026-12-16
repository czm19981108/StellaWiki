import json
import os
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx

from stellawiki.model_client import (
    EmptyChatSummaryError, ModelClient, SummaryTruncatedError,
)


class FakeResponse:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self.payload


class FakeStreamResponse:
    def __init__(self, lines: list[str], status_code: int = 200) -> None:
        self.lines = lines
        request = httpx.Request("POST", "http://model/v1/chat/completions")
        self.response = httpx.Response(status_code, request=request)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        return None

    def raise_for_status(self) -> None:
        self.response.raise_for_status()

    async def aiter_lines(self):
        for line in self.lines:
            yield line


def chat_stream(content: str, finish_reason: str = "stop",
                done: bool = True) -> FakeStreamResponse:
    lines = [
        'data: {"choices":[{"delta":{"role":"assistant"}}]}',
        "data: " + json.dumps({
            "choices": [{"delta": {"content": content}}]
        }),
        "data: " + json.dumps({
            "choices": [{"delta": {}, "finish_reason": finish_reason}]
        }),
        'data: {"choices":[],"usage":{"prompt_tokens":12,"completion_tokens":3}}',
    ]
    if done:
        lines.append("data: [DONE]")
    return FakeStreamResponse(lines)


class ModelClientTests(unittest.IsolatedAsyncioTestCase):
    @patch.dict(os.environ, {"CHAT_PROTOCOL": "responses"}, clear=True)
    async def test_responses_sse(self):
        http = AsyncMock()
        http.__aenter__.return_value = http
        record = AsyncMock()
        client = ModelClient("http://chat/v1", "key", "chat", "embed", 2, recorder=record)
        delta = 'data: {"type":"response.output_text.delta","delta":"正文"}'
        end = 'data: {"type":"response.completed","response":{"status":"completed","usage":{"input_tokens":8,"output_tokens":4}}}'
        http.stream = Mock(return_value=FakeStreamResponse([
            'event: response.created', 'data: {"type":"response.created"}', delta, end]))
        with patch("stellawiki.model_client.httpx.AsyncClient", return_value=http):
            self.assertEqual("正文", await client.summarize("facts", max_tokens=300))
            self.assertEqual("http://chat/v1/responses", http.stream.call_args.args[1])
            body = http.stream.call_args.kwargs["json"]
            self.assertFalse(body["store"])
            self.assertEqual(300, body["max_output_tokens"])
            self.assertEqual("facts", body["input"][0]["content"][0]["text"])
            self.assertNotIn("messages", body)
            self.assertEqual(8, record.await_args.args[0]["input_tokens"])
            self.assertEqual(4, record.await_args.args[0]["output_tokens"])
            http.stream.return_value = FakeStreamResponse([delta,
                'data: {"type":"response.incomplete","response":{"incomplete_details":{"reason":"max_output_tokens"}}}'])
            with self.assertRaises(SummaryTruncatedError):
                await client.summarize("facts")
            for terminal in ["data: [DONE]", 'data: {"type":"response.failed"}']:
                http.stream.return_value = FakeStreamResponse([delta, terminal])
                with self.assertRaises(RuntimeError):
                    await client.summarize("facts")

    @patch.dict(os.environ, {"CHAT_PROTOCOL": "unknown"})
    def test_invalid_protocol(self):
        with self.assertRaises(ValueError):
            ModelClient("http://chat/v1", "key", "chat", "embed", 2)

    async def test_separate_chat_and_embedding_gateways_and_keys(self) -> None:
        http_client = AsyncMock()
        http_client.__aenter__.return_value = http_client
        http_client.stream = Mock(return_value=chat_stream("summary"))
        http_client.post.return_value = FakeResponse({
            "data": [{"index": 0, "embedding": [0.1, 0.2]}],
        })
        settings = {
            "CHAT_BASE_URL": "http://chat-gateway/v1/",
            "CHAT_API_KEY": "chat-secret",
            "CHAT_MODEL": "chat-model",
            "EMBEDDING_BASE_URL": "http://embedding-gateway/v1/",
            "EMBEDDING_API_KEY": "embedding-secret",
            "EMBEDDING_MODEL": "embedding-model",
            "EMBEDDING_DIMENSIONS": "2",
        }
        with patch.dict(os.environ, settings, clear=True), patch(
            "stellawiki.model_client.httpx.AsyncClient", return_value=http_client
        ):
            client = ModelClient.from_env()
            self.assertEqual("summary", await client.summarize("facts"))
            self.assertEqual([[0.1, 0.2]], await client.embed(["text"]))

        self.assertEqual("http://chat-gateway/v1/chat/completions",
                         http_client.stream.call_args.args[1])
        self.assertEqual("Bearer chat-secret",
                         http_client.stream.call_args.kwargs["headers"]["Authorization"])
        self.assertEqual("http://embedding-gateway/v1/embeddings",
                         http_client.post.call_args.args[0])
        self.assertEqual("Bearer embedding-secret",
                         http_client.post.call_args.kwargs["headers"]["Authorization"])

    async def test_legacy_single_gateway_environment_still_works(self) -> None:
        with patch.dict(os.environ, {
            "MODEL_BASE_URL": "http://old-gateway/v1",
            "MODEL_API_KEY": "old-secret",
        }, clear=True):
            client = ModelClient.from_env()
        self.assertEqual("http://old-gateway/v1", client.chat_base_url)
        self.assertEqual("http://old-gateway/v1", client.embedding_base_url)
        self.assertEqual("old-secret", client.chat_api_key)
        self.assertEqual("old-secret", client.embedding_api_key)

    async def test_records_successful_chat_and_embedding_calls(self) -> None:
        events: list[dict] = []

        async def record(event: dict) -> None:
            events.append(event)

        http_client = AsyncMock()
        http_client.__aenter__.return_value = http_client
        http_client.stream = Mock(return_value=chat_stream("summary"))
        http_client.post.return_value = FakeResponse({
            "data": [{"index": 0, "embedding": [0.1, 0.2]}],
            "usage": {"prompt_tokens": 4},
        })
        client = ModelClient("http://model/v1", "secret", "chat", "embed", 2,
                             recorder=record)

        with patch("stellawiki.model_client.httpx.AsyncClient", return_value=http_client):
            self.assertEqual("summary", await client.summarize("facts", "module-summary"))
            self.assertEqual([[0.1, 0.2]], await client.embed(["text"], "search-embedding"))

        self.assertEqual(["module-summary", "search-embedding"],
                         [event["phase"] for event in events])
        self.assertEqual(["succeeded", "succeeded"],
                         [event["status"] for event in events])
        self.assertEqual(12, events[0]["input_tokens"])
        self.assertEqual(7, events[0]["output_characters"])
        self.assertEqual("gateway", events[0]["usage_source"])
        self.assertEqual(1, events[1]["batch_size"])
        stream_args, stream_kwargs = http_client.stream.call_args
        self.assertEqual("POST", stream_args[0])
        self.assertTrue(stream_kwargs["json"]["stream"])
        self.assertEqual("text/event-stream", stream_kwargs["headers"]["Accept"])

    async def test_optional_stream_usage_and_missing_usage_characters(self) -> None:
        events: list[dict] = []

        async def record(event: dict) -> None:
            events.append(event)

        stream = chat_stream("完成")
        stream.lines = [line for line in stream.lines if '"usage"' not in line]
        http_client = AsyncMock()
        http_client.__aenter__.return_value = http_client
        http_client.stream = Mock(return_value=stream)
        client = ModelClient("http://model/v1", "secret", "chat", "embed", 2,
                             recorder=record)
        with patch.dict(os.environ, {"CHAT_STREAM_INCLUDE_USAGE": "true"}), patch(
            "stellawiki.model_client.httpx.AsyncClient", return_value=http_client
        ):
            self.assertEqual("完成", await client.summarize("facts"))
        self.assertEqual({"include_usage": True},
                         http_client.stream.call_args.kwargs["json"]["stream_options"])
        self.assertIsNone(events[0]["input_tokens"])
        self.assertEqual(2, events[0]["output_characters"])
        self.assertEqual("unavailable", events[0]["usage_source"])

    async def test_telemetry_failure_does_not_break_model_response(self) -> None:
        async def broken_recorder(_event: dict) -> None:
            raise RuntimeError("database unavailable")

        http_client = AsyncMock()
        http_client.__aenter__.return_value = http_client
        http_client.post.return_value = FakeResponse({
            "data": [{"index": 0, "embedding": [0.1, 0.2]}]
        })
        client = ModelClient("http://model/v1", "secret", "chat", "embed", 2,
                             recorder=broken_recorder)

        with patch("stellawiki.model_client.httpx.AsyncClient", return_value=http_client):
            self.assertEqual([[0.1, 0.2]], await client.embed(["text"]))

    async def test_chat_read_timeout_is_recorded_and_retried(self) -> None:
        events: list[dict] = []

        async def record(event: dict) -> None:
            events.append(event)

        request = httpx.Request("POST", "http://model/v1/chat/completions")
        http_client = AsyncMock()
        http_client.__aenter__.return_value = http_client
        http_client.stream = Mock(side_effect=[
            httpx.ReadTimeout("slow model", request=request),
            chat_stream("summary"),
        ])
        client = ModelClient(
            "http://model/v1", "secret", "chat", "embed", 2,
            max_attempts=3, retry_backoff=0, recorder=record,
        )

        with patch("stellawiki.model_client.httpx.AsyncClient", return_value=http_client):
            self.assertEqual("summary", await client.summarize("facts"))

        self.assertEqual(2, http_client.stream.call_count)
        self.assertEqual(["failed", "succeeded"], [event["status"] for event in events])
        self.assertEqual("ReadTimeout", events[0]["error_type"])

    async def test_rejects_length_truncated_summary_and_records_limit(self) -> None:
        events: list[dict] = []

        async def record(event: dict) -> None:
            events.append(event)

        http_client = AsyncMock()
        http_client.__aenter__.return_value = http_client
        truncated = chat_stream("incomplete", finish_reason="length")
        truncated.lines[-2] = (
            'data: {"choices":[],"usage":'
            '{"prompt_tokens":50,"completion_tokens":2400}}'
        )
        http_client.stream = Mock(return_value=truncated)
        client = ModelClient(
            "http://model/v1", "secret", "chat", "embed", 2,
            recorder=record, summary_max_tokens=2400,
        )

        with patch("stellawiki.model_client.httpx.AsyncClient", return_value=http_client):
            with self.assertRaises(SummaryTruncatedError):
                await client.summarize("facts", "module-summary")

        self.assertEqual("OutputTruncated", events[0]["error_type"])
        self.assertEqual(2400, events[0]["max_output_tokens"])
        self.assertEqual("length", events[0]["finish_reason"])
        self.assertTrue(events[0]["truncated"])

    async def test_empty_length_stream_is_recorded_as_truncated(self) -> None:
        events: list[dict] = []

        async def record(event: dict) -> None:
            events.append(event)

        http_client = AsyncMock()
        http_client.__aenter__.return_value = http_client
        http_client.stream = Mock(return_value=chat_stream("", finish_reason="length"))
        client = ModelClient("http://model/v1", "secret", "chat", "embed", 2,
                             recorder=record)

        with patch("stellawiki.model_client.httpx.AsyncClient", return_value=http_client):
            with self.assertRaises(SummaryTruncatedError):
                await client.summarize("facts", "module-summary")

        self.assertEqual("OutputTruncated", events[0]["error_type"])
        self.assertEqual("length", events[0]["finish_reason"])

    async def test_empty_stop_stream_has_specific_error(self) -> None:
        events: list[dict] = []

        async def record(event: dict) -> None:
            events.append(event)

        http_client = AsyncMock()
        http_client.__aenter__.return_value = http_client
        http_client.stream = Mock(return_value=chat_stream(""))
        client = ModelClient("http://model/v1", "secret", "chat", "embed", 2,
                             recorder=record)

        with patch("stellawiki.model_client.httpx.AsyncClient", return_value=http_client):
            with self.assertRaises(EmptyChatSummaryError):
                await client.summarize("facts", "module-summary")

        self.assertEqual("EmptyChatSummaryError", events[0]["error_type"])
        self.assertEqual("stop", events[0]["finish_reason"])

    async def test_retries_incomplete_stream_and_discards_partial_content(self) -> None:
        events: list[dict] = []

        async def record(event: dict) -> None:
            events.append(event)

        http_client = AsyncMock()
        http_client.__aenter__.return_value = http_client
        http_client.stream = Mock(side_effect=[
            chat_stream("partial", done=False),
            chat_stream("complete"),
        ])
        client = ModelClient(
            "http://model/v1", "secret", "chat", "embed", 2,
            max_attempts=2, retry_backoff=0, recorder=record,
        )

        with patch("stellawiki.model_client.httpx.AsyncClient", return_value=http_client):
            self.assertEqual("complete", await client.summarize("facts"))

        self.assertEqual(2, http_client.stream.call_count)
        self.assertEqual(["failed", "succeeded"], [event["status"] for event in events])
        self.assertEqual("IncompleteChatStreamError", events[0]["error_type"])

    async def test_retries_stream_without_finish_reason(self) -> None:
        incomplete = chat_stream("partial")
        incomplete.lines.pop(2)
        http_client = AsyncMock()
        http_client.__aenter__.return_value = http_client
        http_client.stream = Mock(side_effect=[incomplete, chat_stream("complete")])
        client = ModelClient(
            "http://model/v1", "secret", "chat", "embed", 2,
            max_attempts=2, retry_backoff=0,
        )

        with patch("stellawiki.model_client.httpx.AsyncClient", return_value=http_client):
            self.assertEqual("complete", await client.summarize("facts"))

        self.assertEqual(2, http_client.stream.call_count)

    async def test_retries_retryable_gateway_status(self) -> None:
        events: list[dict] = []

        async def record(event: dict) -> None:
            events.append(event)

        http_client = AsyncMock()
        http_client.__aenter__.return_value = http_client
        http_client.stream = Mock(side_effect=[
            FakeStreamResponse([], status_code=504),
            chat_stream("summary"),
        ])
        client = ModelClient(
            "http://model/v1", "secret", "chat", "embed", 2,
            max_attempts=2, retry_backoff=0, recorder=record,
        )

        with patch("stellawiki.model_client.httpx.AsyncClient", return_value=http_client):
            self.assertEqual("summary", await client.summarize("facts"))

        self.assertEqual(2, http_client.stream.call_count)
        self.assertEqual(["failed", "succeeded"], [event["status"] for event in events])
        self.assertEqual("HTTPStatusError", events[0]["error_type"])

    async def test_429_uses_retry_after_and_backoff_for_both_services(self):
        client = ModelClient("http://model/v1", "key", "chat", "embed", 2,
                             max_attempts=3, retry_backoff=3)
        limited = FakeStreamResponse([], 429)
        limited.response.headers["Retry-After"] = "5"
        http = AsyncMock()
        http.__aenter__.return_value = http
        http.stream = Mock(side_effect=[limited, limited, chat_stream("ok")])
        http.post.side_effect = [limited.response, FakeResponse({
            "data": [{"embedding": [0.1, 0.2]}]})]
        with patch("stellawiki.model_client.httpx.AsyncClient", return_value=http), \
                patch("asyncio.sleep", new_callable=AsyncMock) as sleep:
            self.assertEqual("ok", await client.summarize("sample"))
            self.assertEqual([[0.1, 0.2]], await client.embed(["text"]))
            self.assertEqual([5, 6, 5], [call.args[0] for call in sleep.await_args_list])

    async def test_independent_minimum_intervals(self):
        client = ModelClient("http://model/v1", "key", "chat", "embed", 2)
        with patch.dict(os.environ, CHAT_MIN_INTERVAL_SECONDS="4", EMBEDDING_MIN_INTERVAL_SECONDS="1"), \
                patch("asyncio.sleep", new_callable=AsyncMock) as sleep:
            await client._pace("CHAT")
            await client._pace("EMBEDDING")
            sleep.assert_not_called()
            await client._pace("CHAT")
            self.assertAlmostEqual(sleep.await_args.args[0], 4, delta=0.1)

    async def test_does_not_retry_non_retryable_gateway_status(self) -> None:
        http_client = AsyncMock()
        http_client.__aenter__.return_value = http_client
        http_client.stream = Mock(return_value=FakeStreamResponse([], status_code=400))
        client = ModelClient(
            "http://model/v1", "secret", "chat", "embed", 2,
            max_attempts=3, retry_backoff=0,
        )

        with patch("stellawiki.model_client.httpx.AsyncClient", return_value=http_client):
            with self.assertRaisesRegex(RuntimeError, "HTTPStatusError status=400"):
                await client.summarize("facts")

        self.assertEqual(1, http_client.stream.call_count)
