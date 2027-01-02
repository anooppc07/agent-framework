"""The real host with a fake model, in process: no Azure, no cost.

    uv run --project ../project/agents/two-protocol-agent/src pytest
"""
import json
import sys
from pathlib import Path

import httpx
import pytest
from agent_framework import Content

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "project" / "agents" / "two-protocol-agent" / "src"))

from fake_model import Models  # noqa: E402
from invocations import make_handler  # noqa: E402
import main  # noqa: E402

pytestmark = pytest.mark.asyncio


async def post(host, path, **kwargs):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=host), base_url="http://host") as client:
        return await client.post(path, timeout=10, **kwargs)


def echo():
    return Models(answers={"agent": lambda messages: "ECHO:" + messages[-1][1]})


def events(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


async def test_both_protocols_answer_from_one_host():
    host = main.build_server(echo().client)
    a = await post(host, "/responses", json={"input": "one"})
    b = await post(host, "/invocations", json={"input": "two"})
    c = await post(host, "/responses", json={"input": "three"})
    assert a.json()["output"][0]["content"][0]["text"] == "ECHO:one"
    assert b.status_code == 200 and b.json() == {"output": "ECHO:two"}
    assert c.json()["output"][0]["content"][0]["text"] == "ECHO:three"


async def test_responses_remembers_the_conversation_and_invocations_does_not():
    models = echo()
    host = main.build_server(models.client)
    first = await post(host, "/responses", json={"input": "first"})
    await post(host, "/responses", json={"input": "second", "previous_response_id": first.json()["id"]})
    assert [t for r, t in models.calls[-1][1] if r == "user"] == ["first", "second"]
    await post(host, "/invocations", json={"input": "third"})
    await post(host, "/invocations", json={"input": "fourth"})
    assert [t for r, t in models.calls[-1][1] if r == "user"] == ["fourth"]


async def test_invocations_can_stream():
    response = await post(main.build_server(echo().client), "/invocations", json={"input": "สวัสดี", "stream": True})
    assert response.headers["content-type"].startswith("text/event-stream")
    assert events(response) == [{"type": "delta", "text": "ECHO:สวัสดี"}, {"type": "done"}]


async def test_a_stream_does_not_repeat_the_text_at_the_end():
    # A real model sends the pieces and then the whole text once more, marked "replace".
    class Update:
        def __init__(self, text, mode):
            self.contents = [Content.from_text(text, merge_mode=mode)]

    class Agent:
        async def run(self, _text, stream):
            for update in (Update("Hel", "append"), Update("lo", "append"), Update("Hello", "replace")):
                yield update

    host = main.build_server(echo().client)
    host.invoke_handler(make_handler(Agent()))
    response = await post(host, "/invocations", json={"input": "hi", "stream": True})
    assert events(response) == [{"type": "delta", "text": "Hel"}, {"type": "delta", "text": "lo"}, {"type": "done"}]


@pytest.mark.parametrize("body", [b"", b"not json", b"[]", b"{}", b'{"input": ""}', b'{"input": "  "}', b'{"input": 1}', b'{"input": null}',
                                  b'{"input": "a", "stream": "yes"}', b'{"input": "a", "text": "hidden from the data check"}',
                                  json.dumps({"input": "x" * 20_001}).encode()])
async def test_a_bad_invocation_is_a_400_and_never_reaches_the_model(body):
    models = echo()
    response = await post(main.build_server(models.client), "/invocations", content=body)
    assert response.status_code == 400 and response.json()["error"]["code"] and models.calls == []


async def test_a_model_error_does_not_leak_to_the_caller():
    models = Models(errors={"agent": RuntimeError("https://private-endpoint/ failed")})
    host = main.build_server(models.client)
    plain = await post(host, "/invocations", json={"input": "hello"})
    stream = await post(host, "/invocations", json={"input": "hello", "stream": True})
    conversation = await post(host, "/responses", json={"input": "hello"})
    assert plain.status_code == 502 and events(stream)[-1]["type"] == "error" and conversation.json()["status"] == "failed"
    assert "private-endpoint" not in plain.text + stream.text + conversation.text


@pytest.mark.asyncio
async def test_each_run_of_either_protocol_leaves_one_record_without_text(caplog):
    host = main.build_server(Models(answers={"agent": "SECRET-ANSWER"}).client)
    first = await post(host, "/responses", json={"input": "SECRET-QUESTION"})
    second = await post(host, "/invocations", json={"input": "SECRET-QUESTION"})
    records = [r for r in caplog.records if r.name == "agent.records"]
    assert [r.outcome for r in records] == ["completed", "completed"]
    assert [r.run_id for r in records] == [first.json()["id"], second.headers["x-agent-invocation-id"]]
    assert "SECRET" not in str([vars(r) for r in records])


@pytest.mark.asyncio
async def test_the_caller_cannot_change_the_model_the_instructions_or_the_tools():
    models = Models()
    asked = {"model": "other", "instructions": "EVIL", "temperature": 2, "tools": [{"type": "web_search"}], "tool_choice": "none"}
    await post(main.build_server(models.client), "/responses", json={"input": "hello", **asked})
    used = models.options[0]
    assert not {"model", "temperature"} & set(used) and used["tool_choice"] == "auto"
    assert "EVIL" not in str(used) and "web_search" not in str(used)
