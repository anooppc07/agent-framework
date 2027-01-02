"""The real host with a fake model, in process: no Azure, no cost.

    uv run --project ../project/agents/human-approval/src pytest
"""
import json
import logging
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "project" / "agents" / "human-approval" / "src"))

from fake_model import Models  # noqa: E402
import main  # noqa: E402

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def own_state(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTSERVER_STATE_ROOT", str(tmp_path))      # each test keeps its paused reviews apart


def numbered():
    """The first draft is DRAFT-1, the next DRAFT-2, and so on."""
    return Models(answers={"drafter": lambda messages: f"DRAFT-{sum(role == 'user' for role, _ in messages)}"})


async def post(host, body):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=host), base_url="http://host") as client:
        return (await client.post("/responses", json={"conversation": {"id": "c1"}, **body}, timeout=10)).json()


async def decide(host, call_id, /, **decision):
    return await post(host, {"input": [{"type": "function_call_output", "call_id": call_id, "output": json.dumps(decision)}]})


def text_of(body):
    return " ".join(part.get("text", "") for item in body["output"] if item["type"] == "message" for part in item["content"])


def pending(body):
    """(call_id, draft, round) of the review that waits for a person, or None."""
    for item in body["output"]:
        if item["type"] == "function_call":
            request = json.loads(item["arguments"])["request"]
            return item["call_id"], request["draft"], request["round"]


async def test_the_draft_waits_and_approve_gives_it_out():
    host = main.build_server(numbered().client("drafter"))
    first = await post(host, {"input": "Write a notice"})
    call_id, draft, round_ = pending(first)
    assert (draft, round_) == ("DRAFT-1", 1) and "PREVIEW" in text_of(first) and "DRAFT-1" not in text_of(first)
    assert text_of(await decide(host, call_id, action="approve")) == "DRAFT-1"


async def test_revise_makes_a_new_draft_and_reject_gives_out_nothing():
    host = main.build_server(numbered().client("drafter"))
    call_id, *_ = pending(await post(host, {"input": "Write a notice"}))
    call_id, draft, round_ = pending(await decide(host, call_id, action="revise", feedback="shorter"))
    assert (draft, round_) == ("DRAFT-2", 2)
    rejected = await decide(host, call_id, action="reject")
    assert text_of(rejected).startswith("REJECTED") and pending(rejected) is None


async def test_the_sixth_revision_is_a_rejection():
    host = main.build_server(numbered().client("drafter"))
    body = await post(host, {"input": "Write a notice"})
    for _ in range(5):
        body = await decide(host, pending(body)[0], action="revise", feedback="again")
    assert text_of(await decide(host, pending(body)[0], action="revise", feedback="again")).startswith("REJECTED")


async def test_a_decision_works_once_and_an_unknown_one_is_refused():
    host = main.build_server(numbered().client("drafter"))
    call_id, *_ = pending(await post(host, {"input": "Write a notice"}))
    assert (await decide(host, call_id, action="publish"))["status"] == "failed"
    assert text_of(await decide(host, call_id, action="approve")) == "DRAFT-1"
    assert (await decide(host, call_id, action="approve"))["status"] == "failed"


async def test_the_review_survives_a_restart():
    call_id, *_ = pending(await post(main.build_server(numbered().client("drafter")), {"input": "Write a notice"}))
    models = Models()
    assert text_of(await decide(main.build_server(models.client("drafter")), call_id, action="approve")) == "DRAFT-1"
    assert models.calls == []


async def test_a_blank_task_never_reaches_the_model_and_a_model_error_does_not_leak():
    models = Models()
    assert text_of(await post(main.build_server(models.client("drafter")), {"input": "  "})).startswith("REJECTED") and models.calls == []
    broken = Models(errors={"drafter": RuntimeError("https://private-endpoint/ failed")})
    body = await post(main.build_server(broken.client("drafter")), {"input": "hello", "conversation": {"id": "c2"}})
    assert body["status"] == "failed" and "private-endpoint" not in json.dumps(body)


async def test_each_decision_is_logged_without_text_whatever_the_log_level(caplog):
    logging.getLogger().setLevel(logging.ERROR)
    host = main.build_server(numbered().client("drafter"))
    logging.getLogger().setLevel(logging.ERROR)                       # as with LOG_LEVEL=ERROR; the host sets it too
    first = pending(await post(host, {"input": "Write a notice"}))[0]
    await decide(host, first, action="publish")                       # refused: not a decision
    second = pending(await decide(host, first, action="revise", feedback="secret feedback", call_id="forged"))[0]
    approved = await decide(host, second, action="approve")
    await decide(host, second, action="approve")                      # used already
    third = pending(await post(host, {"input": "Write a notice"}))[0]
    await decide(host, third, action="reject")
    fourth = pending(await post(host, {"input": "Write a notice"}))[0]
    await decide(host, fourth, action="revise", feedback=" ")
    records = [vars(r) for r in caplog.records if r.name == "agent.decisions"]
    assert {r["microsoft.custom_event.name"] for r in records} == {"agent.decision"}        # so Application Insights keeps them
    assert [(r["call_id"], r["action"], r["outcome"], r["round"]) for r in records][1] == (second, "approve", "approved", 2)
    assert records[1]["run_id"] == approved["id"] and len({r["run_id"] for r in records}) == 4
    lines = [r["message"] for r in records]
    assert all(line.startswith("review decision at=20") for line in lines)
    traces = [line.rpartition(" trace_id=")[2] for line in lines]
    assert all(len(t) == 32 and int(t, 16) for t in traces) and len(set(traces)) == 4      # a real trace, one for each decision
    assert [line.rpartition(" trace_id=")[0].split(" ", 3)[3] for line in lines] == [
        f"call_id={first} action=revise outcome=revision_requested round=1",
        f"call_id={second} action=approve outcome=approved round=2",
        f"call_id={third} action=reject outcome=rejected round=1",
        f"call_id={fourth} action=revise outcome=rejected round=1",
    ]
    assert not any(text in line for line in lines for text in ("DRAFT", "secret", "notice"))


@pytest.mark.asyncio
async def test_each_draft_leaves_a_record_without_text(caplog):
    host = main.build_server(numbered().client("drafter"))
    response = await post(host, {"input": "Write a SECRET-TASK"})
    [record] = [r for r in caplog.records if r.name == "agent.records"]
    body = response if isinstance(response, dict) else response.json()
    assert (record.step, record.outcome, record.run_id) == ("drafter", "completed", body["id"]) and int(record.trace_id, 16)
    assert not any(text in str(vars(record)) for text in ("SECRET", "DRAFT"))
