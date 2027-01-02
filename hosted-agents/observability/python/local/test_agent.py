"""The real host with a fake model, in process: no Azure, no cost. The tests read the traces and records the agent really writes.

    uv run --project ../project/agents/observability/src pytest
"""
import asyncio
import json
import os
import sys
from pathlib import Path

import httpx
import pytest
from agent_framework import Content

os.environ.update(FOUNDRY_AGENT_NAME="my-agent", FOUNDRY_AGENT_VERSION="3", AZURE_AI_MODEL_DEPLOYMENT_NAME="gateway/my-model",
                  ENABLE_SENSITIVE_DATA="false", OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT="false", LOG_LEVEL="ERROR")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "project" / "agents" / "observability" / "src"))

from opentelemetry import _logs, trace  # noqa: E402
from opentelemetry.sdk._logs.export import SimpleLogRecordProcessor, InMemoryLogRecordExporter  # noqa: E402
from opentelemetry.sdk.trace.export import SimpleSpanProcessor  # noqa: E402
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter  # noqa: E402

from fake_model import Models  # noqa: E402
import main  # noqa: E402

SPANS, LOGS = InMemorySpanExporter(), InMemoryLogRecordExporter()
connected = False


@pytest.fixture
def serve():
    """Builds the host, which sets up tracing the first time, and connects the two in-memory exporters to it."""
    def build(client):
        global connected
        host = main.build_server(client)
        if not connected:
            trace.get_tracer_provider().add_span_processor(SimpleSpanProcessor(SPANS))
            _logs.get_logger_provider().add_log_record_processor(SimpleLogRecordProcessor(LOGS))
            connected = True
        SPANS.clear()
        LOGS.clear()
        return host
    return build


async def post(host, text, headers=None, **body):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=host), base_url="http://host") as client:
        return await client.post("/responses", json={"input": text, **body}, headers=headers, timeout=10)


def records():
    return [dict(item.log_record.attributes) | {"_trace": f"{item.log_record.trace_id:032x}"} for item in LOGS.get_finished_logs()
            if (item.log_record.attributes or {}).get("microsoft.custom_event.name") == "agent.run"]


def calls_tool(messages):
    if any(role == "tool" for role, _ in messages):
        return "SECRET-ANSWER"
    return Content.from_function_call(call_id="c1", name="request_due_date",
                                      arguments=json.dumps({"request_type": "SECRET-ARGUMENT", "submitted_on": "2026-01-08"}))


@pytest.mark.asyncio
async def test_a_run_leaves_one_record_with_identity_run_id_and_decisions(serve):
    response = await post(serve(Models(answers={"agent": calls_tool}).client("agent")), "SECRET-QUESTION")
    [record] = records()
    assert record["gen_ai.agent.name"] == "my-agent" and record["gen_ai.agent.version"] == "3"
    assert record["run_id"] == response.json()["id"]
    assert record["model"] == "gateway/my-model" and len(record["instructions_version"]) == 12
    assert json.loads(record["tool_calls"]) == [{"name": "request_due_date", "outcome": "ok"}] and record["tool_call_count"] == 1
    assert (record["outcome"], record["error_type"]) == ("completed", "")


@pytest.mark.asyncio
async def test_all_spans_and_the_record_share_one_trace_with_the_agents_identity(serve):
    await post(serve(Models(answers={"agent": calls_tool}).client("agent")), "hello")
    [record], spans = records(), SPANS.get_finished_spans()
    kinds = {(span.attributes or {}).get("gen_ai.operation.name", span.name) for span in spans}
    assert {"agent.run", "invoke_agent", "execute_tool"} <= kinds
    assert {f"{span.context.trace_id:032x}" for span in spans} == {record["trace_id"]} == {record["_trace"]}
    assert all(span.attributes["gen_ai.agent.name"] == "my-agent" for span in spans)
    assert [span.attributes["run_id"] for span in spans if span.name == "agent.run"] == [record["run_id"]]


@pytest.mark.asyncio
async def test_no_text_is_recorded(serve):
    await post(serve(Models(answers={"agent": calls_tool}).client("agent")), "SECRET-QUESTION")
    assert records() and SPANS.get_finished_spans()
    everything = [span.to_json() for span in SPANS.get_finished_spans()] + [
        str((item.log_record.body, item.log_record.attributes)) for item in LOGS.get_finished_logs()]
    assert not [text for text in everything if "SECRET" in text]


@pytest.mark.asyncio
async def test_the_callers_trace_continues(serve):
    trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
    await post(serve(Models().client("agent")), "hello", headers={"traceparent": f"00-{trace_id}-00f067aa0ba902b7-01"})
    assert [record["trace_id"] for record in records()] == [trace_id]


@pytest.mark.asyncio
async def test_a_stopped_run_is_recorded_as_refused(serve):
    models = Models()
    response = await post(serve(models.client("agent")), "  ")
    assert "REJECTED" in response.text and models.calls == []
    assert [record["outcome"] for record in records()] == ["refused"]


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
async def test_a_model_error_is_recorded_by_type_and_does_not_leak(serve, stream):
    models = Models(errors={"agent": ConnectionError("https://private-endpoint/ failed")})
    response = await post(serve(models.client("agent")), "hello", stream=stream)
    assert "failed" in response.text and "private-endpoint" not in response.text
    [record] = records()
    assert record["outcome"] == "failed" and record["error_type"] and "private-endpoint" not in str(record)


@pytest.mark.asyncio
async def test_a_tool_that_raises_is_recorded_as_an_error(serve, monkeypatch):
    def request_due_date(request_type: str, submitted_on: str) -> str:
        raise ValueError("SECRET")
    monkeypatch.setattr(main, "request_due_date", request_due_date)
    await post(serve(Models(answers={"agent": calls_tool}).client("agent")), "hello")
    [record] = records()
    assert json.loads(record["tool_calls"]) == [{"name": "request_due_date", "outcome": "error"}] and "SECRET" not in str(record)


@pytest.mark.asyncio
async def test_runs_at_the_same_time_do_not_mix(serve):
    host = serve(Models(answers={"agent": calls_tool}, delays={"agent": 0.05}).client("agent"))
    responses = await asyncio.gather(*(post(host, f"question {n}") for n in range(5)))
    found = records()
    assert {record["run_id"] for record in found} == {response.json()["id"] for response in responses}
    assert len({record["trace_id"] for record in found}) == 5 and all(record["tool_call_count"] == 1 for record in found)


@pytest.mark.asyncio
async def test_each_model_call_carries_the_runs_trace_id(serve):
    from agent_framework.openai import OpenAIChatClient
    from openai import AsyncOpenAI
    import httpx2
    seen = []

    def gateway(request):
        seen.append(request.headers["traceparent"])
        return httpx2.Response(500)
    openai = AsyncOpenAI(api_key="not-used", base_url="http://gateway/v1", max_retries=0,
                         http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(gateway)))
    await post(serve(OpenAIChatClient(model="m", async_client=openai)), "hello")
    [record] = records()
    assert seen and all(header.split("-")[1] == record["trace_id"] for header in seen)


@pytest.mark.asyncio
async def test_the_caller_cannot_change_the_model_the_instructions_or_the_tools(serve):
    models = Models()
    asked = {"model": "other", "instructions": "EVIL", "temperature": 2, "tools": [{"type": "web_search"}], "tool_choice": "none"}
    await post(serve(models.client("agent")), "hello", **asked)
    used = models.options[0]
    assert not {"model", "temperature"} & set(used) and used["tool_choice"] == "auto"
    assert "EVIL" not in str(used) and "web_search" not in str(used)
