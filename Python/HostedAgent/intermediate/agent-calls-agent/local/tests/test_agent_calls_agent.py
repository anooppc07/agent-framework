"""Task 2.2 cases 1 to 20 (plus three disclosed additions). The REAL ResponsesHostServer driven in-process over ASGI, a
hand-written fake model, a hand-written fake credential, and a REAL local HTTP server standing in for the AI gateway on an
ephemeral port: the tool's own urllib call runs for real. Nothing of ours is mocked.

Run from the template folder with the template's own locked packages:
    uv run --project project/agents/delegating-hosted-agent/src --no-dev -p 3.13 --with pytest --with pytest-asyncio \
        --with httpx pytest local/tests -q -p no:cacheprovider
Categories: empty/null cases 4, 5, 12, 17; boundary 5, 11, 12; error path 6-10, 14; concurrency 15; ordering 16.
"""
import asyncio
import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

sys.dont_write_bytecode = True
LOCAL = Path(__file__).resolve().parent.parent
SRC = LOCAL.parent / "project" / "agents" / "delegating-hosted-agent" / "src"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(LOCAL))

from agent_framework import Content  # noqa: E402
from fake_model import Models  # noqa: E402
import main  # noqa: E402

pytestmark = pytest.mark.asyncio(loop_scope="function")
SCOPE = "11111111-2222-3333-4444-555555555555/.default"
TOKEN = "TOKEN-VALUE-abc.def.ghi"
PROMPT = "proj-a/leave-agent"
HOSTED = "proj-a/hosted-agent"          # the name the model passes
HOSTED_SETTING = HOSTED + ":hosted"      # how the configuration says it is a hosted agent


# ------------------------------------------------------------------ the stand-in gateway: a real HTTP server
class Gateway:
    """Records every request. `script` maps a request path to (status, body, delay_seconds)."""

    def __init__(self):
        self.requests = []          # (path, authorization header, json body)
        self.script = {}            # path -> (status, body dict|str, delay)
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"null")
                outer.requests.append((self.path, self.headers.get("Authorization"), body))
                status, payload, delay = outer.script.get(self.path.split("?")[0], (200, outer.ok("DEFAULT-ANSWER"), 0))
                time.sleep(delay)
                raw = payload if isinstance(payload, str) else json.dumps(payload)
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                try:
                    self.wfile.write(raw.encode())
                except OSError:
                    pass            # the caller gave up (timeout case)

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @staticmethod
    def ok(text):
        return {"output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Credential:
    """A hand-written fake credential: records the scope of every token request; can be made to fail."""

    def __init__(self, error=None):
        self.scopes, self.error = [], error

    def get_token(self, *scopes, **kw):
        self.scopes.append(scopes[0] if scopes else None)
        if self.error:
            raise self.error
        return type("Token", (), {"token": TOKEN, "expires_on": 4102444800})()


@pytest.fixture
def gw():
    g = Gateway()
    yield g
    g.close()


def server(gw, models=None, *, callable_agents=(PROMPT, HOSTED_SETTING), credential=None, timeout=5, max_chars=8000):
    models = models or Models(answers={"agent": "FAKE-REPLY"})
    cred = credential or Credential()
    srv = main.build_server(models.client("agent"), credential=cred, gateway_url=gw.url, agents_scope=SCOPE,
                            callable_agents=callable_agents, timeout=timeout, max_chars=max_chars)
    return srv, models, cred


def tool_for(gw, **kw):
    """The tool itself, called directly (cases 1-12): the same function the model calls."""
    _, _, cred = server(gw, **kw)
    return main.make_ask_agent(credential=cred, gateway_url=gw.url, agents_scope=SCOPE,
                               callable_agents=kw.get("callable_agents", (PROMPT, HOSTED_SETTING)),
                               timeout=kw.get("timeout", 5), max_chars=kw.get("max_chars", 8000)), cred


async def post(srv, body, timeout=15):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=srv), base_url="http://host") as c:
        return await c.post("/responses", json=body, timeout=timeout)


def text_of(resp):
    return " ".join(p.get("text", "") for i in resp.json().get("output", []) if i["type"] == "message"
                    for p in i.get("content", []) or [])


def model_asking(agent, question, role="agent"):
    """A model that asks `agent` once, then answers FINAL."""
    def answer(msgs):
        if any(r == "tool" for r, _ in msgs):
            return "FINAL"
        return Content.from_function_call(call_id="c1", name="ask_agent", arguments=json.dumps({"agent": agent, "question": question}))
    return Models(answers={role: answer})


# ------------------------------------------------------------------ 1-5: the tool, called directly
async def test_01_an_allowed_prompt_agent_is_called_on_its_path_with_the_token_and_the_answer_comes_back(gw):
    gw.script["/ai/proj-a/leave-agent/openai/v1/responses"] = (200, gw.ok("25 days"), 0)
    tool, cred = tool_for(gw)
    out = await asyncio.to_thread(tool, PROMPT, "How many days of annual leave?")
    assert out == "25 days", out
    (path, auth, body), = gw.requests
    assert path == "/ai/proj-a/leave-agent/openai/v1/responses"
    assert auth == f"Bearer {TOKEN}" and body == {"input": "How many days of annual leave?"}


async def test_01b_an_allowed_hosted_agent_is_called_on_the_hosted_path(gw):
    """The gateway accepts openai/v1/responses for prompt agents only (agent-route.xml); a hosted one has its own path."""
    gw.script["/ai/proj-a/hosted-agent/endpoint/protocols/openai/responses"] = (200, gw.ok("hosted says hi"), 0)
    tool, _ = tool_for(gw)
    out = await asyncio.to_thread(tool, HOSTED, "hi")
    assert out == "hosted says hi", out
    assert gw.requests[0][0] == "/ai/proj-a/hosted-agent/endpoint/protocols/openai/responses?api-version=v1"


async def test_02_the_token_is_requested_for_exactly_the_agents_scope_on_every_call(gw):
    tool, cred = tool_for(gw)
    await asyncio.to_thread(tool, PROMPT, "one")
    await asyncio.to_thread(tool, PROMPT, "two")
    assert cred.scopes == [SCOPE, SCOPE], cred.scopes


async def test_03_an_agent_not_in_the_list_is_refused_before_any_token_or_http_call(gw):
    tool, cred = tool_for(gw)
    out = await asyncio.to_thread(tool, "proj-a/other-agent", "hi")
    assert "not allowed" in out.lower() and "proj-a/leave-agent" in out, out
    assert cred.scopes == [] and gw.requests == []


async def test_04_with_no_callable_agents_every_call_is_refused_and_says_so(gw):
    tool, cred = tool_for(gw, callable_agents=())
    out = await asyncio.to_thread(tool, PROMPT, "hi")
    assert "no other agent" in out.lower(), out
    assert cred.scopes == [] and gw.requests == []


@pytest.mark.parametrize("name", ["", "proj-a/", "/leave-agent", "proj-a/leave-agent/extra", "proj-a/../leave-agent",
                                  "proj-a/leave-agent\n", "PROJ-A/LEAVE-AGENT", "proj-a/leave-agent:hosted", " proj-a/leave-agent",
                                  "proj-a/leave-agent?x=1", "proj-a/leave-agent#"])
async def test_05_names_that_are_not_exactly_in_the_list_never_reach_the_gateway(gw, name):
    """The model chooses this argument, so it is untrusted input. Exact match against the list only."""
    tool, cred = tool_for(gw, callable_agents=(PROMPT,))
    out = await asyncio.to_thread(tool, name, "hi")
    assert isinstance(out, str) and "not allowed" in out.lower(), out
    assert cred.scopes == [] and gw.requests == [], gw.requests


# ------------------------------------------------------------------ 6-12: what the gateway can answer
async def test_06_a_403_agent_not_allowed_is_returned_with_its_code_and_message(gw):
    gw.script["/ai/proj-a/leave-agent/openai/v1/responses"] = (403, {"error": {
        "code": "AGENT_NOT_ALLOWED", "message": "Your identity holds no role for this agent.", "correlationId": "abc"}}, 0)
    tool, _ = tool_for(gw)
    out = await asyncio.to_thread(tool, PROMPT, "hi")
    assert "403" in out and "AGENT_NOT_ALLOWED" in out and "holds no role" in out, out


@pytest.mark.parametrize("status", [401, 404, 429, 500, 502])
async def test_07_other_http_errors_come_back_as_a_short_message_with_the_status(gw, status):
    gw.script["/ai/proj-a/leave-agent/openai/v1/responses"] = (status, {"error": {"code": "X", "message": "boom"}}, 0)
    tool, _ = tool_for(gw)
    out = await asyncio.to_thread(tool, PROMPT, "hi")
    assert str(status) in out and len(out) < 1000, out


async def test_08_a_token_failure_is_a_message_and_makes_no_http_call(gw):
    tool, cred = tool_for(gw, credential=Credential(error=RuntimeError("AADSTS501051: no role on the agent app")))
    out = await asyncio.to_thread(tool, PROMPT, "hi")
    assert "token" in out.lower() and "AADSTS501051" in out, out
    assert gw.requests == []


async def test_09_a_gateway_that_never_answers_gives_up_at_the_timeout(gw):
    gw.script["/ai/proj-a/leave-agent/openai/v1/responses"] = (200, gw.ok("late"), 3)
    tool, _ = tool_for(gw, timeout=0.5)
    started = time.monotonic()
    out = await asyncio.to_thread(tool, PROMPT, "hi")
    assert time.monotonic() - started < 2.5, "the call waited for the slow gateway"
    assert "timed out" in out.lower() or "timeout" in out.lower(), out


@pytest.mark.parametrize("body", ["not json at all", "[]", "{}", '{"output": []}', '{"output": [{"type": "message", "content": []}]}'])
async def test_10_a_body_without_answer_text_is_a_bounded_message_not_a_traceback(gw, body):
    gw.script["/ai/proj-a/leave-agent/openai/v1/responses"] = (200, body, 0)
    tool, _ = tool_for(gw)
    out = await asyncio.to_thread(tool, PROMPT, "hi")
    assert isinstance(out, str) and 0 < len(out) < 1000, out


async def test_11_a_100kB_answer_is_cut_at_the_limit_with_a_marker(gw):
    gw.script["/ai/proj-a/leave-agent/openai/v1/responses"] = (200, gw.ok("A" * 100_000), 0)
    tool, _ = tool_for(gw, max_chars=8000)
    out = await asyncio.to_thread(tool, PROMPT, "hi")
    assert out.startswith("A" * 8000) and len(out) < 8200 and "truncated" in out.lower(), (len(out), out[-80:])


@pytest.mark.parametrize("question", ["", "   ", "\n\t"])
async def test_12_a_blank_question_is_refused_before_any_call(gw, question):
    tool, cred = tool_for(gw)
    out = await asyncio.to_thread(tool, PROMPT, question)
    assert "question" in out.lower(), out
    assert cred.scopes == [] and gw.requests == []


async def test_12b_the_token_never_appears_in_anything_returned(gw):
    gw.script["/ai/proj-a/leave-agent/openai/v1/responses"] = (403, {"error": {"code": "AGENT_NOT_ALLOWED", "message": "no"}}, 0)
    tool, _ = tool_for(gw)
    for who, q in [(PROMPT, "hi"), ("proj-a/nope", "hi")]:
        assert TOKEN not in await asyncio.to_thread(tool, who, q)


# ------------------------------------------------------------------ 13-17: the whole agent through the real host
async def test_13_the_model_asks_an_allowed_agent_and_its_answer_reaches_the_final_reply(gw):
    gw.script["/ai/proj-a/leave-agent/openai/v1/responses"] = (200, gw.ok("25 days"), 0)
    m = Models(answers={"agent": lambda msgs: (
        "FINAL: " + [t for r, t in msgs if r == "tool"][-1] if any(r == "tool" for r, _ in msgs)
        else Content.from_function_call(call_id="c1", name="ask_agent",
                                        arguments=json.dumps({"agent": PROMPT, "question": "annual leave?"})))})
    srv, m, _ = server(gw, m)
    r = await post(srv, {"input": "How much leave do I get?"})
    assert r.json()["status"] == "completed", r.text
    assert len(m.calls) == 2 and m.tool_results[1][1] == ["25 days"], (len(m.calls), m.tool_results)
    assert gw.requests[0][2] == {"input": "annual leave?"}


async def test_14_the_model_asks_a_not_allowed_agent_and_the_gateway_sees_nothing(gw):
    m = model_asking("proj-a/secret-agent", "hi")
    srv, m, _ = server(gw, m)
    r = await post(srv, {"input": "ask the secret agent"})
    assert r.json()["status"] == "completed" and gw.requests == []
    assert any("not allowed" in x.lower() for x in m.tool_results[1][1]), m.tool_results


async def test_15_two_overlapping_requests_asking_different_agents_keep_their_own_answers(gw):
    gw.script["/ai/proj-a/leave-agent/openai/v1/responses"] = (200, gw.ok("LEAVE-ANSWER"), 0.4)
    gw.script["/ai/proj-a/hosted-agent/endpoint/protocols/openai/responses"] = (200, gw.ok("HOSTED-ANSWER"), 0)

    # One model, the answer chosen by the user text, so the two requests really overlap on one server.
    def answer(msgs):
        users = [t for r, t in msgs if r == "user"]
        tools = [t for r, t in msgs if r == "tool"]
        if tools:
            return "GOT:" + tools[-1]
        target = PROMPT if "slow" in users[-1] else HOSTED
        return Content.from_function_call(call_id="c1", name="ask_agent",
                                          arguments=json.dumps({"agent": target, "question": "q-" + users[-1]}))
    srv, m, _ = server(gw, Models(answers={"agent": answer}))
    a, b = await asyncio.gather(post(srv, {"input": "slow one"}), post(srv, {"input": "fast one"}))
    assert text_of(a) == "GOT:LEAVE-ANSWER" and text_of(b) == "GOT:HOSTED-ANSWER", (text_of(a), text_of(b))
    pairs = {(p.split("/")[3], body["input"]) for p, _, body in gw.requests}      # /ai/<project>/<agent>/...
    assert pairs == {("leave-agent", "q-slow one"), ("hosted-agent", "q-fast one")}, pairs


async def test_16_a_refusal_then_an_allowed_call_in_the_same_session_still_works(gw):
    gw.script["/ai/proj-a/leave-agent/openai/v1/responses"] = (200, gw.ok("25 days"), 0)
    targets = ["proj-a/nope", PROMPT]       # the first is refused, the second is allowed

    def answer(msgs):
        done = len([1 for r, _ in msgs if r == "tool"])      # tool results seen so far
        if done >= len(targets):
            return "DONE"
        return Content.from_function_call(call_id=f"c{done + 1}", name="ask_agent",
                                          arguments=json.dumps({"agent": targets[done], "question": "q"}))
    srv, m, _ = server(gw, Models(answers={"agent": answer}))
    r = await post(srv, {"input": "try two agents"})
    assert r.json()["status"] == "completed", r.text
    assert len(gw.requests) == 1 and gw.requests[0][0].startswith("/ai/proj-a/leave-agent/")


@pytest.mark.parametrize("body", [{"input": ""}, {"input": "   "}, {}])
async def test_17_the_blank_input_guard_still_holds_with_the_tool_present(gw, body):
    srv, m, _ = server(gw)
    r = await post(srv, body)
    assert m.calls == [] and text_of(r).startswith("REJECTED:"), text_of(r)


async def test_17b_a_model_error_is_still_one_generic_line(gw):
    srv, _, _ = server(gw, Models(errors={"agent": RuntimeError("https://secret.example/key=abc123")}))
    r = await post(srv, {"input": "hi"})
    assert r.json()["status"] == "failed" and "secret.example" not in r.text


# ------------------------------------------------------------------ 18: configuration read by main()
def run_main(env):
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("FOUNDRY_", "AZURE_AI_", "AI_GATEWAY", "CALLABLE_", "ASK_AGENT"))}
    code = f"import sys; sys.path.insert(0, {str(SRC)!r}); import main; main.main()"
    try:
        return subprocess.run([sys.executable, "-I", "-B", "-c", code], capture_output=True, text=True, timeout=30,
                              env={**clean, **env}, cwd=SRC)
    except subprocess.TimeoutExpired:
        pytest.fail("main() did not exit within 30 s: it started serving instead of failing at start", pytrace=False)


BASE_ENV = {"FOUNDRY_PROJECT_ENDPOINT": "https://x.services.ai.azure.com/api/projects/p", "AZURE_AI_MODEL_DEPLOYMENT_NAME": "c/gpt-5.4-mini"}


@pytest.mark.parametrize("entry", ["no-slash", "a/b/c", "proj/", "/agent", "proj/agent:other", "Proj/Agent", "proj/agent:hosted:x"])
def test_18a_a_malformed_callable_agents_entry_fails_at_start_and_names_it(entry):
    r = run_main({**BASE_ENV, "CALLABLE_AGENTS": f"good/agent,{entry}"})
    assert r.returncode != 0 and "CALLABLE_AGENTS" in r.stderr and entry.strip() in r.stderr, r.stderr[-500:]


@pytest.mark.parametrize("var", ["FOUNDRY_PROJECT_ENDPOINT", "AZURE_AI_MODEL_DEPLOYMENT_NAME"])
def test_18b_a_missing_platform_variable_fails_at_start_and_names_it(var):
    env = {k: v for k, v in BASE_ENV.items() if k != var}
    r = run_main(env)
    assert r.returncode != 0 and var in r.stderr, r.stderr[-500:]


async def test_18c_a_call_without_the_gateway_variables_names_the_missing_one(gw):
    _, _, cred = server(gw)
    tool = main.make_ask_agent(credential=cred, gateway_url="", agents_scope="", callable_agents=(PROMPT,), timeout=5, max_chars=8000)
    out = await asyncio.to_thread(tool, PROMPT, "hi")
    assert "AI_GATEWAY_URL" in out and gw.requests == [], out


# ------------------------------------------------------------------ 19: the real process
def port_open(port=8088):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def test_19_run_local_serves_on_8088_makes_a_real_tool_call_to_its_stand_in_gateway_and_frees_the_port():
    assert not port_open(), "port 8088 is already in use: stop whatever holds it, this test needs it"
    p = subprocess.Popen([sys.executable, "-I", "-B", str(LOCAL / "run_local.py")], stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, cwd=LOCAL)
    try:
        for _ in range(80):
            if port_open() or p.poll() is not None:
                break
            time.sleep(0.5)
        assert p.poll() is None and port_open(), f"run_local.py did not start: {p.stdout.read() if p.poll() is not None else ''}"
        r = httpx.post("http://127.0.0.1:8088/responses", json={"input": "ask: What is the leave policy?"}, timeout=20)
        types = [i["type"] for i in r.json()["output"]]
        assert r.status_code == 200 and types.count("function_call") == 1 and "function_call_output" in types, (types, r.text[:300])
        assert "STAND-IN-ANSWER" in r.text, r.text[:400]
    finally:
        p.kill()
        p.wait(timeout=10)
    for _ in range(20):
        if not port_open():
            break
        time.sleep(0.25)
    assert not port_open(), "port 8088 is still open after the process was killed"
