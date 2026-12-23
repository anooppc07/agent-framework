"""Task 2.1 cases 1 to 14: the REAL ResponsesHostServer driven in-process over ASGI, with a hand-written fake model.
Cases 11 and 12 start main() for real; case 13 starts local/run_local.py as a subprocess and talks to it over a port.

Run (WSL or any Python 3.13), from the template folder, with the template's own locked packages:
    uv run --project project/agents/basic-hosted-agent/src --no-dev --with pytest --with pytest-asyncio --with httpx \
        pytest local/tests -q
Concurrency: case 9. Ordering: case 8. Null: cases 2 to 5. Boundary: case 6. Error path: cases 7, 8, 11, 12, 14.
"""
import asyncio
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

sys.dont_write_bytecode = True      # importing main.py and fake_model.py must not leave __pycache__ in the template folder
HERE = Path(__file__).resolve().parent
LOCAL = HERE.parent
SRC = LOCAL.parent / "project" / "agents" / "basic-hosted-agent" / "src"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(LOCAL))

from fake_model import Models  # noqa: E402  (the hand-written fake: records every call it receives)
import main  # noqa: E402  (the template's src/main.py)

REJECTED = "REJECTED:"


def EchoModels(**kw):
    """The fake with one agent whose answer is "ECHO:<the last user text>"."""
    return Models(answers={"agent": lambda msgs: "ECHO:" + [t for r, t in msgs if r == "user"][-1]}, **kw)
pytestmark = pytest.mark.asyncio(loop_scope="function")


def server(models=None, role="agent"):
    models = models or Models(answers={role: "FAKE-REPLY"})
    return main.build_server(models.client(role)), models


async def post(srv, body, timeout=10):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=srv), base_url="http://host") as c:
        return await c.post("/responses", json=body, timeout=timeout)


def text_of(resp) -> str:
    return " ".join(p.get("text", "") for i in resp.json().get("output", []) for p in i.get("content", []) or [])


def users_seen(models, role="agent"):
    """For each model call, the texts of the user messages it received (calls hold (message role, text) pairs)."""
    return [[text for msg_role, text in c[1] if msg_role == "user"] for c in models.calls if c[0] == role]


# ------------------------------------------------------------------ 1: the golden path
async def test_01_a_text_request_gets_the_models_reply_with_one_model_call():
    srv, m = server()
    r = await post(srv, {"input": "Reply with the single word OK."})
    assert r.status_code == 200 and r.json()["status"] == "completed", r.text
    assert text_of(r) == "FAKE-REPLY"
    assert len(m.calls) == 1


# ------------------------------------------------------------------ 2 to 4: blank input never reaches the model
@pytest.mark.parametrize("body", [
    {"input": ""},
    {"input": "   \n\t"},
    {},
    {"input": []},
    {"input": [{"role": "user", "content": ""}]},
], ids=["empty-string", "whitespace", "missing", "empty-list", "list-with-empty-text"])
async def test_02_to_04_blank_input_is_refused_without_a_model_call(body):
    srv, m = server()
    r = await post(srv, body)
    assert m.calls == [], f"the model was called with {m.calls}"
    assert r.status_code == 200 and r.json()["status"] == "completed", r.text
    assert text_of(r).startswith(REJECTED), text_of(r)


# ------------------------------------------------------------------ 5: null is the host's own 400 (pinned)
async def test_05_null_input_is_a_400_from_the_host_and_makes_no_model_call():
    srv, m = server()
    r = await post(srv, {"input": None})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_request", r.text
    assert m.calls == []


# ------------------------------------------------------------------ 6: boundary
@pytest.mark.parametrize("n", [1, 100_000])
async def test_06_one_character_and_100kB_reach_the_model_untruncated(n):
    srv, m = server()
    r = await post(srv, {"input": "x" * n})
    assert r.status_code == 200 and text_of(r) == "FAKE-REPLY", r.text[:300]
    assert users_seen(m)[0][-1] == "x" * n


# ------------------------------------------------------------------ 7, 8, 14: a failing model
SECRET = "https://secret-endpoint.services.ai.azure.com/key=abc123 PermissionDenied"


async def test_07_a_model_error_is_a_failed_response_quickly_with_no_output():
    srv, _ = server(Models(errors={"agent": RuntimeError("model-down")}))
    started = time.monotonic()
    r = await post(srv, {"input": "hi"}, timeout=5)
    assert time.monotonic() - started < 5
    body = r.json()
    assert body["status"] == "failed" and body["error"]["code"] == "server_error", r.text
    assert body["output"] == []


async def test_14_the_callers_error_message_does_not_contain_the_models_error_text():
    srv, _ = server(Models(errors={"agent": RuntimeError(SECRET)}))
    r = await post(srv, {"input": "hi"})
    assert r.json()["status"] == "failed"
    assert "secret-endpoint" not in r.text and "abc123" not in r.text, r.text
    assert r.json()["error"]["message"], "the caller still gets a message, just not the model's text"


async def test_08_the_next_request_after_a_failure_succeeds():
    models = Models(answers={"agent": "FAKE-REPLY"}, errors={"agent": RuntimeError("model-down")})
    srv, _ = server(models)
    assert (await post(srv, {"input": "one"})).json()["status"] == "failed"
    models.errors.clear()
    r = await post(srv, {"input": "two"})
    assert r.json()["status"] == "completed" and text_of(r) == "FAKE-REPLY"


# ------------------------------------------------------------------ 9: concurrency
async def test_09_two_overlapping_requests_keep_their_own_input_and_answer():
    m = EchoModels(delays={"agent": 0.3})      # replies "ECHO:<the last user text>", so a crossed answer shows
    srv, _ = server(m)
    a, b = await asyncio.gather(post(srv, {"input": "AAA-slow"}), post(srv, {"input": "BBB-also"}))
    assert text_of(a) == "ECHO:AAA-slow" and text_of(b) == "ECHO:BBB-also", (text_of(a), text_of(b))
    seen = users_seen(m)
    assert len(seen) == 2 and {s[-1] for s in seen} == {"AAA-slow", "BBB-also"}
    for s in seen:      # a model call sees only its own user message
        assert len([t for t in s if t in ("AAA-slow", "BBB-also")]) == 1, seen


# ------------------------------------------------------------------ 10: store false
async def test_10_store_false_keeps_nothing_and_store_true_carries_history():
    """A contrast, so the test cannot pass vacuously: the same two linked requests, once stored and once not."""
    srv, m = server()
    first = await post(srv, {"input": "FIRST-MESSAGE", "store": True})
    await post(srv, {"input": "SECOND-MESSAGE", "store": True, "previous_response_id": first.json()["id"]})
    assert users_seen(m)[1] == ["FIRST-MESSAGE", "SECOND-MESSAGE"], users_seen(m)      # history is carried

    srv, m = server()
    first = await post(srv, {"input": "FIRST-MESSAGE", "store": False})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=srv), base_url="http://host") as c:
        assert (await c.get(f"/responses/{first.json()['id']}")).status_code == 404         # nothing was stored
    second = await post(srv, {"input": "SECOND-MESSAGE", "store": False, "previous_response_id": first.json()["id"]})
    assert second.status_code == 200
    assert users_seen(m)[1] == ["SECOND-MESSAGE"], users_seen(m)                            # and nothing is carried


# ------------------------------------------------------------------ 11, 12: main() needs its two variables
def run_main(env):
    code = "import main; main.main()"
    clean = {k: v for k, v in os.environ.items() if k not in ("FOUNDRY_PROJECT_ENDPOINT", "AZURE_AI_MODEL_DEPLOYMENT_NAME")}
    try:
        return subprocess.run([sys.executable, "-I", "-B", "-c", f"import sys; sys.path.insert(0, {str(SRC)!r}); {code}"],
                              capture_output=True, text=True, timeout=30, env={**clean, **env}, cwd=SRC)
    except subprocess.TimeoutExpired:   # subprocess.run kills the child; a main() that fails at start exits in seconds
        pytest.fail("main() did not exit within 30 s: it started serving instead of failing at start", pytrace=False)


def test_11_main_without_foundry_project_endpoint_fails_at_start_and_names_it():
    r = run_main({"AZURE_AI_MODEL_DEPLOYMENT_NAME": "conn/gpt-5.4-mini"})
    assert r.returncode != 0 and "FOUNDRY_PROJECT_ENDPOINT" in r.stderr, r.stderr[-600:]


def test_12_main_without_the_model_name_fails_at_start_and_names_it():
    r = run_main({"FOUNDRY_PROJECT_ENDPOINT": "https://x.services.ai.azure.com/api/projects/p"})
    assert r.returncode != 0 and "AZURE_AI_MODEL_DEPLOYMENT_NAME" in r.stderr, r.stderr[-600:]


# ------------------------------------------------------------------ 13: the real process on port 8088
def port_open(port=8088):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def test_13_run_local_serves_on_8088_answers_and_frees_the_port_when_killed():
    assert not port_open(), "port 8088 is already in use: stop whatever holds it, this test needs it"
    p = subprocess.Popen([sys.executable, "-I", str(LOCAL / "run_local.py")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, cwd=LOCAL)
    try:
        for _ in range(60):
            if port_open() or p.poll() is not None:
                break
            time.sleep(0.5)
        assert p.poll() is None and port_open(), f"run_local.py did not start: {p.stdout.read() if p.poll() is not None else ''}"
        r = httpx.post("http://127.0.0.1:8088/responses", json={"input": "Reply with the single word OK."}, timeout=10)
        assert r.status_code == 200 and "FAKE-REPLY" in r.text, r.text[:300]
    finally:
        p.kill()
        p.wait(timeout=10)
    for _ in range(20):
        if not port_open():
            break
        time.sleep(0.25)
    assert not port_open(), "port 8088 is still open after the process was killed"
