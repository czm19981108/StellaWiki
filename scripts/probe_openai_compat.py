#!/usr/bin/env python3
"""Probe an OpenAI-compatible chat and embedding endpoint without extra packages.

Requires Python 3.6 or newer. The application itself may use a newer Python.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any, Dict, List


def post_json(url: str, api_key: str, payload: Dict[str, Any], timeout: int) -> Dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {body[:1000]}") from exc


def chat_probe(base_url: str, api_key: str, model: str, timeout: int) -> Dict[str, Any]:
    endpoint = f"{base_url.rstrip('/')}/chat/completions"
    results: Dict[str, Any] = {}
    basic = post_json(
        endpoint,
        api_key,
        {
            "model": model,
            "messages": [{"role": "user", "content": "Reply with exactly: STELLA_OK"}],
            "temperature": 0,
            "max_tokens": 32,
        },
        timeout,
    )
    results["basic_chat"] = {
        "supported": bool(basic.get("choices")),
        "usage": basic.get("usage"),
    }

    try:
        structured = post_json(
            endpoint,
            api_key,
            {
                "model": model,
                "messages": [{"role": "user", "content": "Return JSON with key ok and value true."}],
                "response_format": {"type": "json_object"},
                "temperature": 0,
                "max_tokens": 64,
            },
            timeout,
        )
        results["json_object"] = {"supported": bool(structured.get("choices"))}
    except Exception as exc:  # endpoint capability probe
        results["json_object"] = {"supported": False, "error": str(exc)}

    try:
        tool_result = post_json(
            endpoint,
            api_key,
            {
                "model": model,
                "messages": [{"role": "user", "content": "Use the echo tool with text STELLA."}],
                "tools": [
                    {
                        "type": "function",
                        "function": {
                            "name": "echo",
                            "description": "Echo text",
                            "parameters": {
                                "type": "object",
                                "properties": {"text": {"type": "string"}},
                                "required": ["text"],
                            },
                        },
                    }
                ],
                "tool_choice": "auto",
                "temperature": 0,
                "max_tokens": 128,
            },
            timeout,
        )
        message = tool_result.get("choices", [{}])[0].get("message", {})
        results["tool_calls"] = {"supported": bool(message.get("tool_calls"))}
    except Exception as exc:  # endpoint capability probe
        results["tool_calls"] = {"supported": False, "error": str(exc)}
    return results


def embedding_probe(
    base_url: str, api_key: str, model: str, timeout: int
) -> Dict[str, Any]:
    response = post_json(
        f"{base_url.rstrip('/')}/embeddings",
        api_key,
        {"model": model, "input": ["StellaWiki embedding probe A", "StellaWiki embedding probe B"]},
        timeout,
    )
    vectors = [item.get("embedding", []) for item in response.get("data", [])]
    dimensions = sorted({len(vector) for vector in vectors})
    return {
        "batch_supported": len(vectors) == 2,
        "vectors_returned": len(vectors),
        "dimensions": dimensions,
        "expected_dimension_match": dimensions == [1024],
        "usage": response.get("usage"),
    }


def context_probe(
    base_url: str, api_key: str, model: str, timeout: int, sizes: List[int]
) -> List[Dict[str, Any]]:
    """Probe explicit payload sizes. Character counts are not exact model token counts."""
    endpoint = f"{base_url.rstrip('/')}/chat/completions"
    results: List[Dict[str, Any]] = []
    for characters in sizes:
        payload = "x" * characters
        try:
            response = post_json(
                endpoint,
                api_key,
                {
                    "model": model,
                    "messages": [{"role": "user", "content": payload}],
                    "temperature": 0,
                    "max_tokens": 1,
                },
                timeout,
            )
            results.append(
                {
                    "input_characters": characters,
                    "accepted": bool(response.get("choices")),
                    "usage": response.get("usage"),
                }
            )
        except Exception as exc:
            results.append({"input_characters": characters, "accepted": False, "error": str(exc)})
    return results


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    parser.add_argument(
        "--api-key",
        help="API key; preferably set STELLA_MODEL_API_KEY instead to avoid shell history",
    )
    parser.add_argument("--chat-model", required=True)
    parser.add_argument("--embedding-model", required=True)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument(
        "--context-probe-chars",
        help="Optional comma-separated input character counts, for example 100000,400000",
    )
    args = parser.parse_args()
    api_key = args.api_key or os.environ.get("STELLA_MODEL_API_KEY")
    if not api_key:
        parser.error("provide --api-key or set STELLA_MODEL_API_KEY")

    output: Dict[str, Any] = {"base_url": args.base_url, "chat_model": args.chat_model,
                              "embedding_model": args.embedding_model}
    try:
        output["chat"] = chat_probe(args.base_url, api_key, args.chat_model, args.timeout)
    except Exception as exc:
        output["chat"] = {"available": False, "error": str(exc)}
    try:
        output["embedding"] = embedding_probe(
            args.base_url, api_key, args.embedding_model, args.timeout
        )
    except Exception as exc:
        output["embedding"] = {"available": False, "error": str(exc)}
    if args.context_probe_chars:
        try:
            sizes = [int(value.strip()) for value in args.context_probe_chars.split(",")]
            if not sizes or any(size <= 0 for size in sizes):
                raise ValueError("all context probe sizes must be positive")
            output["context_probe"] = {
                "warning": "Character counts are transport tests, not exact token limits.",
                "results": context_probe(
                    args.base_url, api_key, args.chat_model, args.timeout, sizes
                ),
            }
        except Exception as exc:
            output["context_probe"] = {"available": False, "error": str(exc)}
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0 if output.get("chat", {}).get("basic_chat", {}).get("supported") else 1


if __name__ == "__main__":
    sys.exit(main())
