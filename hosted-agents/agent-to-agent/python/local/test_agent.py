"""The real host with a fake model and a stand-in gateway, in process: no Azure, no cost.

    uv run --project ../project/agents/agent-to-agent/src pytest
"""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from agent_framework import Content

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "project" / "agents" / "agent-to-agent" / "src"))

from ask_agent import instructions, make_ask_agent, parse_callable_agents  # noqa: E402
from fake_model import Models  # noqa: E402
import main  # noqa: E402

AGENTS = ("team/helper", "team/worker:hosted")
CREDENTIAL = SimpleNamespace(get_token=lambda scope: SimpleNamespace(token=f"token-for-{scope}"))


@pytest.fixture
def gateway():
    """A stand-in for the AI gateway. It records each request and answers with `reply`."""
    state = SimpleNamespace(requests=[], traces=[], status=200,
                            reply={"output": [{"type": "message", "content": [{"type": "output_text", "text": "HELPER-ANSWER"}]}]})

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state.requests.append((self.path, self.headers["Authorization"], body))
            state.traces.append(self.headers["traceparent"])
            data = json.dumps(state.reply).encode()
            self.send_response(state.status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.url = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()


def test_prompt_and_hosted_agents_are_called_at_their_own_paths(gateway):
    ask = make_ask_agent(CREDENTIAL, gateway.url, "app/.default", AGENTS)
    assert ask("team/helper", "q1") == "HELPER-ANSWER" and ask("team/worker", "q2") == "HELPER-ANSWER"
    assert gateway.requests == [
        ("/ai/team/helper/openai/v1/responses", "Bearer token-for-app/.default", {"input": "q1"}),
        ("/ai/team/worker/endpoint/protocols/openai/responses?api-version=v1", "Bearer token-for-app/.default", {"input": "q2"})]


@pytest.mark.parametrize("name", ["team/other", "team/worker:hosted", "TEAM/HELPER", "", "team/helper/../other"])
def test_an_agent_that_is_not_listed_is_never_called(gateway, name):
    assert make_ask_agent(CREDENTIAL, gateway.url, "s", AGENTS)(name, "q").startswith("Not allowed")
    assert gateway.requests == []


def test_a_refusal_is_reported_in_words_without_the_token(gateway):
    gateway.status, gateway.reply = 403, {"error": {"code": "AGENT_NOT_ALLOWED", "message": "role missing"}}
    answer = make_ask_agent(CREDENTIAL, gateway.url, "s", AGENTS)("team/helper", "q")
    assert "403 AGENT_NOT_ALLOWED" in answer and "token-for" not in answer


def test_a_typo_in_the_list_stops_the_agent_and_an_empty_list_is_allowed():
    assert parse_callable_agents("") == () and parse_callable_agents(" team/helper , team/worker:hosted ") == AGENTS
    for bad in ("helper", "team/helper:prompt", "Team/helper"):
        with pytest.raises(RuntimeError):
            parse_callable_agents(bad)
    assert "ask_agent" not in instructions("BASE", ()) and "team/worker." in instructions("BASE", AGENTS)


@pytest.mark.asyncio
async def test_the_other_agents_answer_reaches_the_caller_and_its_run_has_the_same_trace(gateway, caplog):
    def answer(messages):
        results = [text for role, text in messages if role == "tool"]
        return "It said: " + results[-1] if results else Content.from_function_call(
            call_id="c1", name="ask_agent", arguments=json.dumps({"agent": "team/helper", "question": "q"}))
    host = main.build_server(Models(answers={"agent": answer}).client("agent"), CREDENTIAL, gateway.url, "s", AGENTS)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=host), base_url="http://host") as client:
        response = await client.post("/responses", json={"input": "ask the helper"}, timeout=10)
    assert "It said: HELPER-ANSWER" in response.text
    [record] = [r for r in caplog.records if r.name == "agent.records"]
    assert gateway.traces[-1].split("-")[1] == record.trace_id and json.loads(record.tool_calls)[0]["name"] == "ask_agent"


@pytest.mark.asyncio
async def test_the_caller_cannot_change_the_model_the_instructions_or_the_tools():
    models = Models()
    asked = {"model": "other", "instructions": "EVIL", "temperature": 2, "tools": [{"type": "web_search"}], "tool_choice": "none"}
    host = main.build_server(models.client("agent"), CREDENTIAL, "http://unused", "s", AGENTS)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=host), base_url="http://host") as client:
        await client.post("/responses", json={"input": "hello", **asked}, timeout=10)
    used = models.options[0]
    assert not {"model", "temperature"} & set(used) and used["tool_choice"] == "auto"
    assert "EVIL" not in str(used) and "web_search" not in str(used)
