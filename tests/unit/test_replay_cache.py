"""Replay cache keys, storage and loud replay misses."""

from __future__ import annotations

import pytest

from darijadesk.adapters.llm.cache import ReplayCache
from darijadesk.adapters.llm.fake import text_response
from darijadesk.domain.errors import ReplayCacheMiss
from darijadesk.domain.llm import ChatMessage


def _messages() -> list[ChatMessage]:
    return [ChatMessage(role="user", content="salam")]


@pytest.mark.unit
def test_key_is_stable_and_sensitive_to_each_input() -> None:
    base = ReplayCache.key("m", _messages(), [], 0.0, 400)
    assert base == ReplayCache.key("m", _messages(), [], 0.0, 400)
    assert base != ReplayCache.key("other", _messages(), [], 0.0, 400)
    assert base != ReplayCache.key("m", _messages(), [{"name": "x"}], 0.0, 400)
    assert base != ReplayCache.key("m", _messages(), [], 0.5, 400)


@pytest.mark.unit
def test_record_then_replay_returns_the_same_response(tmp_path) -> None:
    response = text_response("bonjour")
    key = ReplayCache.key("m", _messages(), [], 0.0, 400)
    recorder = ReplayCache(tmp_path, "record")
    recorder.store(key, response)
    replayed = ReplayCache(tmp_path, "replay").get(key)
    assert replayed == response


@pytest.mark.unit
def test_live_mode_neither_reads_nor_writes(tmp_path) -> None:
    key = ReplayCache.key("m", _messages(), [], 0.0, 400)
    cache = ReplayCache(tmp_path, "live")
    cache.store(key, text_response("x"))
    assert cache.get(key) is None
    assert not list(tmp_path.iterdir())


@pytest.mark.unit
def test_replay_miss_fails_loudly(tmp_path) -> None:
    with pytest.raises(ReplayCacheMiss):
        ReplayCache(tmp_path, "replay").get("0" * 64)


@pytest.mark.unit
def test_corrupted_entry_is_reported(tmp_path) -> None:
    key = ReplayCache.key("m", _messages(), [], 0.0, 400)
    (tmp_path / f"{key}.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(ReplayCacheMiss):
        ReplayCache(tmp_path, "replay").get(key)
