"""brain/understand.py: every understanding call logs what it cost (the brain's calls are not in the per-turn
observability record), and a response without usage still works."""
from __future__ import annotations

import asyncio
import json
import logging
from types import SimpleNamespace

from brain import understand as u


class _Client:
    def __init__(self, usage=None, finish="stop", content=None):
        self.usage, self.finish = usage, finish
        self.content = content if content is not None else json.dumps({"about": ["x"], "names": [], "facts": []})
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kw):
        self.max_tokens = kw["max_tokens"]
        choice = SimpleNamespace(message=SimpleNamespace(content=self.content), finish_reason=self.finish)
        return SimpleNamespace(choices=[choice], usage=self.usage)


def _usage(prompt, completion, reasoning=None, cached=None):
    return SimpleNamespace(prompt_tokens=prompt, completion_tokens=completion,
                           completion_tokens_details=SimpleNamespace(reasoning_tokens=reasoning),
                           prompt_tokens_details=SimpleNamespace(cached_tokens=cached))


def _lines(caplog):
    return [r.getMessage() for r in caplog.records if "understand: usage" in r.getMessage()]


def test_a_message_call_logs_its_usage(caplog):
    caplog.set_level(logging.INFO)
    asyncio.run(u.understand_message(_Client(_usage(1200, 300, 250, 800)), "salut", []))
    [line] = _lines(caplog)
    for part in ("kind=message", "prompt=1200", "completion=300", "reasoning=250", "cached=800", "finish=stop",
                 "json=yes"):
        assert part in line, part


def test_a_truncated_turn_logs_length_and_no_json(caplog):
    caplog.set_level(logging.INFO)
    client = _Client(_usage(3000, 8000, 7990), finish="length", content="")
    assert asyncio.run(u.understand_turn(client, "u", "r", [], kind="backfill")) is None
    [line] = _lines(caplog)
    assert "kind=backfill" in line and "finish=length" in line and "json=no" in line and client.max_tokens == 8000


def test_a_response_without_usage_still_works(caplog):
    caplog.set_level(logging.INFO)
    assert asyncio.run(u.understand_message(_Client(None), "salut", [])) is not None
    [line] = _lines(caplog)
    assert "prompt=None" in line and "json=yes" in line
