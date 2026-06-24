"""Async Ollama client (and an offline fake) for nood-code-agent.

Wraps the subset of the Ollama HTTP API the agent needs: ``/api/tags`` (list models),
``/api/ps`` (loaded models), ``/api/chat`` (streaming chat), and ``/api/embed`` (embeddings).
All transport failures are surfaced as :class:`OllamaError` / :class:`OllamaConnectionError`.
"""

from __future__ import annotations

import asyncio
import json
import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Sequence
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict

logger = logging.getLogger(__name__)

Message = dict[str, str]


class OllamaError(Exception):
    """Base class for Ollama client failures."""


class OllamaConnectionError(OllamaError):
    """Raised when the Ollama host cannot be reached."""


class ModelInfo(BaseModel):
    """A model available locally (from ``/api/tags``)."""

    model_config = ConfigDict(extra="ignore")

    name: str
    size: int = 0
    digest: str = ""


class LoadedModel(BaseModel):
    """A model currently resident in memory (from ``/api/ps``)."""

    model_config = ConfigDict(extra="ignore")

    name: str
    size: int = 0
    size_vram: int = 0


class AbstractOllamaClient(ABC):
    """Interface shared by the real client and the test fake."""

    @abstractmethod
    async def list_models(self) -> list[ModelInfo]:
        """Return models available locally."""

    @abstractmethod
    async def ps(self) -> list[LoadedModel]:
        """Return models currently loaded in memory."""

    @abstractmethod
    def chat(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        keep_alive: str | None = None,
        options: dict[str, object] | None = None,
    ) -> AsyncIterator[str]:
        """Stream assistant content deltas for a chat completion."""

    @abstractmethod
    async def chat_once(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        tools: list[dict[str, Any]] | None = None,
        keep_alive: str | None = None,
        options: dict[str, object] | None = None,
    ) -> dict[str, Any]:
        """Single non-streaming chat turn; returns the assistant message dict."""

    @abstractmethod
    async def embed(
        self,
        texts: Sequence[str],
        *,
        model: str,
        keep_alive: str | None = None,
    ) -> list[list[float]]:
        """Return one embedding vector per input text."""

    @abstractmethod
    async def aclose(self) -> None:
        """Release any held resources."""


class OllamaClient(AbstractOllamaClient):
    """Thin async wrapper over the Ollama HTTP API."""

    def __init__(
        self,
        host: str = "http://localhost:11434",
        timeout: float = 60.0,
        *,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(base_url=host, timeout=timeout)

    async def list_models(self) -> list[ModelInfo]:
        data = await self._get_json("/api/tags")
        return [ModelInfo.model_validate(item) for item in data.get("models", [])]

    async def ps(self) -> list[LoadedModel]:
        data = await self._get_json("/api/ps")
        return [LoadedModel.model_validate(item) for item in data.get("models", [])]

    async def chat(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        keep_alive: str | None = None,
        options: dict[str, object] | None = None,
    ) -> AsyncIterator[str]:
        """Stream assistant content deltas from ``/api/chat``."""
        payload: dict[str, object] = {
            "model": model,
            "messages": list(messages),
            "stream": True,
        }
        if keep_alive is not None:
            payload["keep_alive"] = keep_alive
        if options:
            payload["options"] = options

        try:
            async with self._client.stream("POST", "/api/chat", json=payload) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        logger.warning("Skipping non-JSON line from /api/chat")
                        continue
                    content = (chunk.get("message") or {}).get("content")
                    if content:
                        yield content
                    if chunk.get("done"):
                        break
        except httpx.ConnectError as exc:
            raise OllamaConnectionError(str(exc)) from exc
        except httpx.HTTPError as exc:
            raise OllamaError(str(exc)) from exc

    async def chat_once(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        tools: list[dict[str, Any]] | None = None,
        keep_alive: str | None = None,
        options: dict[str, object] | None = None,
    ) -> dict[str, Any]:
        """Single non-streaming ``/api/chat`` turn; returns the assistant message dict."""
        payload: dict[str, object] = {
            "model": model,
            "messages": list(messages),
            "stream": False,
        }
        if tools:
            payload["tools"] = tools
        if keep_alive is not None:
            payload["keep_alive"] = keep_alive
        if options:
            payload["options"] = options
        data = await self._post_json("/api/chat", payload)
        message = data.get("message", {})
        return message if isinstance(message, dict) else {}

    async def embed(
        self,
        texts: Sequence[str],
        *,
        model: str,
        keep_alive: str | None = None,
    ) -> list[list[float]]:
        """Return one embedding vector per input text from ``/api/embed``."""
        payload: dict[str, object] = {"model": model, "input": list(texts)}
        if keep_alive is not None:
            payload["keep_alive"] = keep_alive
        data = await self._post_json("/api/embed", payload)
        embeddings = data.get("embeddings", [])
        return [list(map(float, vec)) for vec in embeddings]

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def _get_json(self, path: str) -> dict[str, Any]:
        try:
            response = await self._client.get(path)
            response.raise_for_status()
        except httpx.ConnectError as exc:
            raise OllamaConnectionError(str(exc)) from exc
        except httpx.HTTPError as exc:
            raise OllamaError(str(exc)) from exc
        result: dict[str, Any] = response.json()
        return result

    async def _post_json(self, path: str, payload: dict[str, object]) -> dict[str, Any]:
        try:
            response = await self._client.post(path, json=payload)
            response.raise_for_status()
        except httpx.ConnectError as exc:
            raise OllamaConnectionError(str(exc)) from exc
        except httpx.HTTPError as exc:
            raise OllamaError(str(exc)) from exc
        result: dict[str, Any] = response.json()
        return result


class FakeOllamaClient(AbstractOllamaClient):
    """In-memory client for offline unit tests."""

    def __init__(
        self,
        models: list[ModelInfo] | None = None,
        loaded: list[LoadedModel] | None = None,
        chat_tokens: list[str] | None = None,
        chat_delay: float = 0.0,
        responses: list[dict[str, Any]] | None = None,
    ) -> None:
        self._models = models or [
            ModelInfo(name="qwen3:1.7b", size=1_400_000_000),
            ModelInfo(name="qwen2.5-coder:7b", size=4_700_000_000),
        ]
        self._loaded = loaded or []
        self._chat_tokens = chat_tokens or ["Hello", ", ", "world", "!"]
        self._chat_delay = chat_delay
        self._responses = list(responses or [])

    async def list_models(self) -> list[ModelInfo]:
        return list(self._models)

    async def ps(self) -> list[LoadedModel]:
        return list(self._loaded)

    async def chat(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        keep_alive: str | None = None,
        options: dict[str, object] | None = None,
    ) -> AsyncIterator[str]:
        for token in self._chat_tokens:
            if self._chat_delay:
                await asyncio.sleep(self._chat_delay)
            yield token

    async def chat_once(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        tools: list[dict[str, Any]] | None = None,
        keep_alive: str | None = None,
        options: dict[str, object] | None = None,
    ) -> dict[str, Any]:
        if self._responses:
            return self._responses.pop(0)
        return {"role": "assistant", "content": "done"}

    async def embed(
        self,
        texts: Sequence[str],
        *,
        model: str,
        keep_alive: str | None = None,
    ) -> list[list[float]]:
        return [[float(len(text)), 0.0, 1.0] for text in texts]

    async def aclose(self) -> None:
        return None
