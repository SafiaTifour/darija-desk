"""Deterministic cache of model responses for record and replay modes."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from darijadesk.domain.errors import ReplayCacheMiss
from darijadesk.domain.llm import ChatMessage, LLMResponse

CacheMode = Literal["live", "record", "replay"]

CACHE_VERSION = 1


class ReplayCache:
    """Store one JSON file per call, keyed by the full request."""

    def __init__(self, directory: Path, mode: CacheMode) -> None:
        self._directory = directory
        self._mode = mode

    @property
    def mode(self) -> CacheMode:
        """Return the configured mode."""
        return self._mode

    @staticmethod
    def key(
        model: str,
        messages: Sequence[ChatMessage],
        tools: Sequence[Mapping[str, Any]],
        temperature: float,
        max_tokens: int,
    ) -> str:
        """Hash everything that can change the model answer."""
        payload = {
            "version": CACHE_VERSION,
            "model": model,
            "messages": [message.model_dump(mode="json") for message in messages],
            "tools": list(tools),
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        canonical = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def get(self, key: str) -> LLMResponse | None:
        """Return a recorded response; replay mode fails loudly on a miss."""
        if self._mode == "live":
            return None
        path = self._path(key)
        if not path.exists():
            if self._mode == "replay":
                raise ReplayCacheMiss(f"no recorded response for {key}")
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            return LLMResponse.model_validate(payload)
        except (OSError, ValueError) as exc:
            raise ReplayCacheMiss(f"unreadable cache entry {key}") from exc

    def store(self, key: str, response: LLMResponse) -> None:
        """Write a response when recording; no-op otherwise."""
        if self._mode != "record":
            return
        self._directory.mkdir(parents=True, exist_ok=True)
        body = json.dumps(response.model_dump(mode="json"), sort_keys=True, indent=2)
        temporary = self._path(key).with_suffix(".tmp")
        temporary.write_text(body + "\n", encoding="utf-8")
        os.replace(temporary, self._path(key))

    def _path(self, key: str) -> Path:
        return self._directory / f"{key}.json"
