"""telegram_interface/_coord_route.py: agent-coord messages routed by cost — alerts as written with no LLM, reports in
one short call (or the full turn when they ask GOAT something), everything remembered. No network."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

from telegram_interface import _coord_route as route

ALERT = {"from": "lenovo/goat/watchdog", "to": "lenovo/goat/superv", "kind": "system",
         "text": "💤 [agent-coord] laris/home/96ed8e așteaptă un task de 30 min"}
REPORT = {"from": "lenovo/goat2/ee1c5e", "to": "lenovo/goat/superv", "kind": "msg",
          "text": "FYI: agent-coord 3.5.0 e live pe ambele mașini."}
QUESTION = {"from": "laris/home/96ed8e", "to": "lenovo/goat/superv", "kind": "msg",
            "text": "Poți verifica dacă serviciul de sync rulează?"}


class _LLM:
    def __init__(self, content=None, fail=False, finish="stop"):
        self.content, self.fail, self.finish, self.calls = content, fail, finish, []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kw):
        self.calls.append(kw)
        if self.fail:
            raise RuntimeError("402")
        choice = SimpleNamespace(message=SimpleNamespace(content=self.content), finish_reason=self.finish)
        return SimpleNamespace(choices=[choice], usage=SimpleNamespace(prompt_tokens=900, completion_tokens=120))


class _Layers:
    def __init__(self, fail=False):
        self.l2, self.l3, self.fail = [], [], fail

    async def append_and_save_working_context(self, chat_id, *msgs):
        if self.fail:
            raise RuntimeError("redis down")
        self.l2.append((chat_id, msgs))

    async def store_episodic(self, chat_id, content, **kw):
        self.l3.append((chat_id, content, kw))


def test_alerts_are_told_apart_from_the_rest():
    watchdog_by_name = {**ALERT, "kind": "msg"}
    alerts, others = route.split([REPORT, ALERT, QUESTION, watchdog_by_name])
    assert alerts == [ALERT, watchdog_by_name] and others == [REPORT, QUESTION]


def test_alerts_are_sent_exactly_as_written():
    assert route.as_written([ALERT, {**ALERT, "text": "  ✅ rezolvat  "}]) == f"{ALERT['text']}\n✅ rezolvat"


def test_a_report_is_summarised_in_one_call_without_tools():
    llm = _LLM(json.dumps({"full": False, "summary": "agent-coord 3.5.0 e live."}))
    assert asyncio.run(route.light(llm, [REPORT], model="m")) == (False, "agent-coord 3.5.0 e live.")
    [call] = llm.calls
    assert "tools" not in call and call["model"] == "m" and "agent-coord 3.5.0" in call["messages"][0]["content"]


def test_a_question_asks_for_the_full_turn():
    llm = _LLM(json.dumps({"full": True, "summary": ""}))
    assert asyncio.run(route.light(llm, [QUESTION], model="m"))[0] is True


def test_a_failed_or_unreadable_call_never_asks_for_the_full_turn():
    assert asyncio.run(route.light(_LLM(fail=True), [REPORT], model="m")) == (False, "")
    assert asyncio.run(route.light(_LLM("", finish="length"), [REPORT], model="m")) == (False, "")
    assert asyncio.run(route.light(_LLM("not json"), [REPORT], model="m")) == (False, "")


def test_a_routed_batch_is_remembered_like_a_turn():
    layers = _Layers()
    asyncio.run(route.remember(layers, "42", [ALERT], ALERT["text"]))
    [(chat, (user, assistant))] = layers.l2
    assert chat == "42" and user["role"] == "user" and assistant["content"] == ALERT["text"]
    assert user["content"].startswith("Mesaje noi pe canalul agent-coord") and ALERT["text"] in user["content"]
    assert user["l3_id"] == assistant["l3_id"]
    [(chat3, content, kw)] = layers.l3
    assert "agent_coord_routed" in kw["tags"] and kw["doc_id"] == user["l3_id"] and ALERT["text"] in content


def test_a_memory_failure_does_not_raise():
    asyncio.run(route.remember(_Layers(fail=True), "42", [REPORT], "x"))  # Laris already got the message


def _route(messages, llm):
    sent, layers = [], _Layers()

    async def notify(chat_id, text):
        sent.append(text)

    left = asyncio.run(route.route(messages, llm=llm, layers=layers, notify=notify, chat_id="42"))
    return left, sent, layers


def test_alerts_alone_need_no_llm_call():
    llm = _LLM(json.dumps({"full": False, "summary": "x"}))
    left, sent, layers = _route([ALERT], llm)
    assert left == [] and sent == [ALERT["text"]] and llm.calls == [] and len(layers.l2) == 1


def test_a_report_is_summarised_and_a_question_goes_to_the_full_turn():
    left, sent, _ = _route([ALERT, REPORT], _LLM(json.dumps({"full": False, "summary": "3.5.0 e live."})))
    assert left == [] and sent == [ALERT["text"], "3.5.0 e live."]
    left, sent, layers = _route([QUESTION], _LLM(json.dumps({"full": True, "summary": ""})))
    assert left == [QUESTION] and sent == [] and layers.l2 == []      # the full turn saves it, not the router


def test_a_failed_summary_sends_the_report_as_written():
    left, sent, _ = _route([REPORT], _LLM(fail=True))
    assert left == [] and sent == [REPORT["text"]]
