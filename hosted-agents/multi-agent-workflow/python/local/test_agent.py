"""The real host with a fake model, in process: no Azure, no cost.

    uv run --project ../project/agents/multi-agent-workflow/src pytest
"""
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "project" / "agents" / "multi-agent-workflow" / "src"))

from fake_model import Models  # noqa: E402
import main  # noqa: E402


@pytest.fixture(autouse=True)
def own_state(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTSERVER_STATE_ROOT", str(tmp_path))


def fakes(**kwargs):
    return Models(answers={"drafter": "THE-DRAFT", "reviewer": "THE-ANSWER"}, real_shape=2, **kwargs)


async def post(host, body):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=host), base_url="http://host") as client:
        return await client.post("/responses", json=body, timeout=10)


def texts(response):
    return [part["text"] for item in response.json()["output"] if item["type"] == "message" for part in item["content"]]


@pytest.mark.asyncio
async def test_the_reviewer_sees_the_draft_and_the_caller_sees_only_the_final_answer():
    models = fakes()
    host = main.build_server(models.client)
    for _ in range(2):                      # the second request proves that nothing is shared between requests
        assert texts(await post(host, {"input": "question"})) == ["THE-ANSWER"]
    assert models.roles() == ["drafter", "reviewer"] * 2
    assert "THE-DRAFT" in models.texts_seen_by("reviewer")[0]


@pytest.mark.asyncio
async def test_group_chat_stops_after_four_turns():
    models = fakes()
    response = await post(main.build_server(models.client, "group-chat"), {"input": "question"})
    assert models.roles() == ["drafter", "reviewer"] * 2 and texts(response)[:2] == ["THE-DRAFT", "THE-ANSWER"]


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["", "  \n"])
async def test_blank_input_never_reaches_the_model(text):
    models = fakes()
    assert texts(await post(main.build_server(models.client), {"input": text}))[0].startswith("REJECTED") and models.calls == []


@pytest.mark.asyncio
async def test_an_error_in_either_agent_does_not_leak_to_the_caller():
    for role in ("drafter", "reviewer"):
        response = await post(main.build_server(fakes(errors={role: RuntimeError("https://private-endpoint/ failed")}).client),
                              {"input": "hello"})
        assert response.json()["status"] == "failed" and "private-endpoint" not in response.text


def test_an_unknown_pattern_stops_the_agent():
    assert main.pattern_from_env(None) == main.pattern_from_env(" ") == "sequential"
    with pytest.raises(RuntimeError):
        main.pattern_from_env("parallel")


@pytest.mark.asyncio
async def test_each_agent_leaves_a_record_with_the_same_run_id(caplog):
    models = fakes()
    response = await post(main.build_server(models.client), {"input": "SECRET-QUESTION"})
    records = [r for r in caplog.records if r.name == "agent.records"]
    assert [(r.step, r.outcome) for r in records] == [("drafter", "completed"), ("reviewer", "completed")]
    assert {r.run_id for r in records} == {response.json()["id"]} and len({r.trace_id for r in records}) == 1
    assert "SECRET" not in str([vars(r) for r in records])
