"""The real host with a fake model, in process: no Azure, no cost.

    uv run --project ../project/agents/custom-code-agent/src pytest
"""
import json
import sys
from pathlib import Path

import httpx
import pytest
from agent_framework import Content

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "project" / "agents" / "custom-code-agent" / "src"))

from fake_model import Models  # noqa: E402
import main  # noqa: E402
from tools import request_due_date  # noqa: E402


async def post(host, body):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=host), base_url="http://host") as client:
        return await client.post("/responses", json=body, timeout=10)


def text_of(response):
    return " ".join(part.get("text", "") for item in response.json()["output"] if item["type"] == "message" for part in item["content"])


@pytest.mark.parametrize("submitted, due", [
    ("2026-01-08", "2026-01-13"),       # Thursday: Friday, Monday, Tuesday
    ("2026-01-09", "2026-01-14"),       # Friday
    ("2026-01-10", "2026-01-14"),       # Saturday: starts to count on Monday
    ("2026-12-30", "2027-01-04"),       # over the new year
])
def test_due_date_counts_working_days(submitted, due):
    assert request_due_date("standard", submitted) == due


@pytest.mark.parametrize("kind, day", [("other", "2026-01-08"), ("standard", ""), ("standard", "2026-02-30"), ("standard", "9999-12-31")])
def test_due_date_refuses_bad_arguments_in_words(kind, day):
    assert "must be" in request_due_date(kind, day) or "Unknown" in request_due_date(kind, day)


@pytest.mark.asyncio
async def test_the_model_can_call_the_tool_and_sees_its_result():
    def answer(messages):
        results = [text for role, text in messages if role == "tool"]
        if results:
            return "Done by " + results[-1]
        return Content.from_function_call(call_id="c1", name="request_due_date",
                                          arguments=json.dumps({"request_type": "standard", "submitted_on": "2026-01-08"}))
    response = await post(main.build_server(Models(answers={"agent": answer}).client("agent")), {"input": "When is it done?"})
    assert "2026-01-13" in text_of(response), response.text


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["", "  \n"])
async def test_blank_input_never_reaches_the_model(text):
    models = Models()
    response = await post(main.build_server(models.client("agent")), {"input": text})
    assert text_of(response).startswith("REJECTED") and models.calls == []


@pytest.mark.asyncio
async def test_a_model_error_does_not_leak_to_the_caller():
    models = Models(errors={"agent": RuntimeError("https://private-endpoint/ failed")})
    response = await post(main.build_server(models.client("agent")), {"input": "hello"})
    assert response.json()["status"] == "failed" and "private-endpoint" not in response.text


@pytest.mark.asyncio
async def test_each_run_leaves_one_record_without_text(caplog):
    host = main.build_server(Models(answers={"agent": "SECRET-ANSWER"}).client("agent"))
    response = await post(host, {"input": "SECRET-QUESTION"})
    [record] = [r for r in caplog.records if r.name == "agent.records"]
    assert (record.outcome, record.run_id) == ("completed", response.json()["id"]) and int(record.trace_id, 16)
    assert "SECRET" not in str(vars(record))


@pytest.mark.asyncio
async def test_the_caller_cannot_change_the_model_the_instructions_or_the_tools():
    models = Models()
    asked = {"model": "other", "instructions": "EVIL", "temperature": 2, "tools": [{"type": "web_search"}], "tool_choice": "none"}
    await post(main.build_server(models.client("agent")), {"input": "hello", **asked})
    used = models.options[0]
    assert not {"model", "temperature"} & set(used) and used["tool_choice"] == "auto"
    assert "EVIL" not in str(used) and "web_search" not in str(used)
