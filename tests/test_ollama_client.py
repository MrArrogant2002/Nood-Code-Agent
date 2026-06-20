"""Tests for the Ollama client parsing and error handling."""

from __future__ import annotations

import httpx
import pytest

from nood.llm.ollama_client import (
    FakeOllamaClient,
    OllamaClient,
    OllamaConnectionError,
)


def _client_with_handler(handler: object) -> OllamaClient:
    transport = httpx.MockTransport(handler)  # type: ignore[arg-type]
    http_client = httpx.AsyncClient(base_url="http://test", transport=transport)
    return OllamaClient("http://test", http_client=http_client)


async def test_list_models_parses() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "models": [
                    {"name": "qwen3:1.7b", "size": 1_400_000_000},
                    {"name": "qwen2.5-coder:7b", "size": 4_700_000_000},
                ]
            },
        )

    client = _client_with_handler(handler)
    try:
        models = await client.list_models()
    finally:
        await client.aclose()

    names = {m.name for m in models}
    assert {"qwen3:1.7b", "qwen2.5-coder:7b"} <= names


async def test_ps_parses_loaded_models() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"models": [{"name": "qwen2.5-coder:7b", "size": 4_700_000_000, "size_vram": 0}]},
        )

    client = _client_with_handler(handler)
    try:
        loaded = await client.ps()
    finally:
        await client.aclose()

    assert loaded[0].name == "qwen2.5-coder:7b"
    assert loaded[0].size_vram == 0


async def test_list_models_connection_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    client = _client_with_handler(handler)
    try:
        with pytest.raises(OllamaConnectionError):
            await client.list_models()
    finally:
        await client.aclose()


async def test_fake_client_chat_streams_tokens() -> None:
    fake = FakeOllamaClient(chat_tokens=["a", "b", "c"])
    chunks = [chunk async for chunk in fake.chat([{"role": "user", "content": "hi"}], model="x")]
    assert chunks == ["a", "b", "c"]


@pytest.mark.live
async def test_live_list_models(live_client: OllamaClient) -> None:
    models = await live_client.list_models()
    names = {m.name for m in models}
    assert "qwen3:1.7b" in names
    assert "qwen2.5-coder:7b" in names
