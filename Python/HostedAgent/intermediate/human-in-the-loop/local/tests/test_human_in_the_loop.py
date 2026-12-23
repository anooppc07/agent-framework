"""Task 2.3: the REAL ResponsesHostServer driven in-process over ASGI, with a hand-written fake model. Cases are numbered as
in the approved list. Cases 22 start main() for real; case 23 starts local/run_local.py as a process and talks to it over a port.

Run (WSL or any Python 3.13), from the template folder, with the template's own locked packages:
    uv run --project project/agents/approval-hosted-agent/src --no-dev --with pytest --with pytest-asyncio --with httpx \
        pytest local/tests -q
Null and empty: 5, 6, 7, 8. Boundary: 9, 10. Error path: 11 to 17. Ordering and concurrency: 13, 18 to 21.
Measured on the locked host: a failed request is HTTP 200 with "status": "failed" (not a 4xx), so the tests read the status.
"""
import asyncio
import json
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
SRC = LOCAL.parent / "project" / "agents" / "approval-hosted-agent" / "src"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(LOCAL))

from fake_model import Models  # noqa: E402  (the hand-written fake: records every call it receives)
import main  # noqa: E402  (the template's src/main.py)

pytestmark = pytest.mark.asyncio(loop_scope="function")
REJECTED = "REJECTED:"
SECRET = "https://secret-endpoint.services.ai.azure.com/key=abc123 PermissionDenied"


@pytest.fixture(autouse=True)
def local_state(tmp_path, monkeypatch):
    """The host keeps a pause in a local store when it is not hosted. Give every test its own, outside the repo."""
    monkeypatch.setenv("AGENTSERVER_STATE_ROOT", str(tmp_path / "state"))
    monkeypatch.delenv("FOUNDRY_HOSTING_ENVIRONMENT", raising=False)


def server(models=None):
    models = models or Models(answers={"drafter": "DRAFT-ONE"})
    return main.build_server(models.client("drafter")), models


def numbered(models=None):
    """A model whose answer is DRAFT-<number of user messages it was shown>: 1 for a first draft, 2 after one revision."""
    return Models(answers={"drafter": lambda msgs: f"DRAFT-{len([t for r, t in msgs if r == 'user'])}"})


async def post(srv, body, timeout=20):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=srv), base_url="http://host") as c:
        return await c.post("/responses", json=body, timeout=timeout)


async def new_task(srv, task, conv):
    return await post(srv, {"input": task, "conversation": {"id": conv}})


def decision(call_id, **d):
    return {"type": "function_call_output", "call_id": call_id, "output": json.dumps(d)}


async def send(srv, conv, *items):
    return await post(srv, {"conversation": {"id": conv}, "input": list(items)})


async def reply(srv, conv, call_id, **d):
    return await send(srv, conv, decision(call_id, **d))


def text_of(resp) -> str:
    return " ".join(p.get("text", "") for i in resp.json().get("output", []) for p in i.get("content", []) or [])


def types_of(resp) -> list[str]:
    return [i["type"] for i in resp.json().get("output", [])]


def pause(resp) -> dict:
    """The one pending review (a function_call item) in a response."""
    calls = [i for i in resp.json().get("output", []) if i["type"] == "function_call"]
    assert len(calls) == 1, f"expected exactly one pending review, got {types_of(resp)}: {resp.text[:400]}"
    return calls[0]


def request_of(item) -> dict:
    return json.loads(item["arguments"])


def failed(resp) -> bool:
    return resp.json().get("status") == "failed"


def non_system(call):
    return [(r, t) for r, t in call[1] if r != "system"]


async def assert_pause_still_answerable(srv, conv, call_id, draft):
    r = await reply(srv, conv, call_id, action="approve")
    assert r.json()["status"] == "completed" and text_of(r) == draft, r.text[:300]


# ------------------------------------------------------------------ 1 to 4: the golden path
async def test_01_a_new_task_pauses_for_review_with_the_draft_and_round_1():
    srv, m = server()
    r = await new_task(srv, "Write an email", "c1")
    assert r.status_code == 200 and r.json()["status"] == "completed", r.text[:300]
    item = pause(r)
    assert item["name"] == "request_info"
    args = request_of(item)
    assert args["request_id"] == item["call_id"]
    assert args["request"] == {"draft": "DRAFT-ONE", "round": 1}
    assert len(m.calls) == 1


async def test_02_approve_returns_exactly_the_draft_and_calls_the_model_no_more():
    srv, m = server()
    first = await new_task(srv, "Write an email", "c2")
    r = await reply(srv, "c2", pause(first)["call_id"], action="approve")
    assert r.json()["status"] == "completed", r.text[:300]
    assert text_of(r) == "DRAFT-ONE"
    assert "function_call" not in types_of(r)
    assert len(m.calls) == 1


async def test_03_revise_pauses_again_at_round_2_with_the_feedback_applied_and_approve_returns_the_second_draft():
    m = numbered()
    srv, _ = server(m)
    first = await new_task(srv, "Write an email", "c3")
    second = await reply(srv, "c3", pause(first)["call_id"], action="revise", feedback="shorter please")
    assert second.json()["status"] == "completed", second.text[:300]
    assert request_of(pause(second))["request"] == {"draft": "DRAFT-2", "round": 2}
    assert non_system(m.calls[1]) == [("user", "Task: Write an email"), ("assistant", "DRAFT-1"),
                                      ("user", "Revision feedback: shorter please")]
    last = await reply(srv, "c3", pause(second)["call_id"], action="approve")
    assert text_of(last) == "DRAFT-2" and len(m.calls) == 2


async def test_04_reject_completes_with_a_rejected_result_and_calls_the_model_no_more():
    srv, m = server()
    first = await new_task(srv, "Write an email", "c4")
    r = await reply(srv, "c4", pause(first)["call_id"], action="reject")
    assert r.json()["status"] == "completed", r.text[:300]
    assert text_of(r) == "REJECTED: no draft was published."
    assert "function_call" not in types_of(r)
    assert len(m.calls) == 1


# ------------------------------------------------------------------ 5: a blank task never reaches the model
@pytest.mark.parametrize("body", [
    {"input": ""},
    {"input": "   \n\t"},
    {},
    {"input": []},
    {"input": [{"role": "user", "content": ""}]},
], ids=["empty-string", "whitespace", "missing", "empty-list", "list-with-empty-text"])
async def test_05_a_blank_task_is_refused_without_a_model_call_and_without_a_pause(body):
    srv, m = server()
    r = await post(srv, {**body, "conversation": {"id": "c5"}})
    assert m.calls == [], f"the model was called with {m.calls}"
    assert r.status_code == 200 and r.json()["status"] == "completed", r.text[:300]
    assert text_of(r).startswith(REJECTED), text_of(r)
    assert "function_call" not in types_of(r), "a refused task must not leave a review pending"


# ------------------------------------------------------------------ 6: null is the host's own 400 (pinned)
async def test_06_null_input_is_a_400_from_the_host_and_makes_no_model_call():
    srv, m = server()
    r = await post(srv, {"input": None, "conversation": {"id": "c6"}})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_request", r.text[:300]
    assert m.calls == []


# ------------------------------------------------------------------ 7, 8: a reply the reviewer cannot have meant
@pytest.mark.parametrize("feedback", ["", "   \n\t"], ids=["empty", "whitespace"])
async def test_07_revise_with_blank_feedback_is_a_rejection_and_makes_no_new_draft(feedback):
    srv, m = server()
    first = await new_task(srv, "Write an email", "c7")
    r = await reply(srv, "c7", pause(first)["call_id"], action="revise", feedback=feedback)
    assert r.json()["status"] == "completed" and text_of(r) == "REJECTED: no draft was published.", r.text[:300]
    assert len(m.calls) == 1


@pytest.mark.parametrize("output", ["approve please", "{}", '{"action": "delete"}', '{"feedback": "x"}', "[]", '"approve"'],
                         ids=["not-json", "empty-object", "unknown-action", "no-action", "list", "bare-string"])
async def test_08_a_reply_without_a_valid_action_is_refused_with_no_model_call_and_the_pause_stays_answerable(output):
    srv, m = server()
    first = await new_task(srv, "Write an email", "c8")
    call_id = pause(first)["call_id"]
    r = await send(srv, "c8", {"type": "function_call_output", "call_id": call_id, "output": output})
    assert failed(r), r.text[:300]
    assert len(m.calls) == 1, "a refused reply must not reach the model"
    assert "function_call" not in types_of(r)
    await assert_pause_still_answerable(srv, "c8", call_id, "DRAFT-ONE")


# ------------------------------------------------------------------ 9, 10: boundaries
async def test_09_five_revisions_are_accepted_and_the_sixth_is_a_rejection_after_exactly_six_model_calls():
    srv, m = server(numbered())
    resp = await new_task(srv, "Write an email", "c9")
    for n in range(1, 6):
        resp = await reply(srv, "c9", pause(resp)["call_id"], action="revise", feedback=f"change {n}")
        assert request_of(pause(resp))["request"]["round"] == n + 1, resp.text[:300]
    assert len(m.calls) == 6
    last = await reply(srv, "c9", pause(resp)["call_id"], action="revise", feedback="change 6")
    assert last.json()["status"] == "completed" and text_of(last) == "REJECTED: no draft was published.", last.text[:300]
    assert "function_call" not in types_of(last)
    assert len(m.calls) == 6, "the sixth revise must not ask the model for a seventh draft"


async def test_10_a_100kB_task_and_a_100kB_feedback_reach_the_model_untruncated():
    big = "x" * 100_000
    srv, m = server()
    first = await new_task(srv, big, "c10")
    assert first.json()["status"] == "completed", first.text[:300]
    assert non_system(m.calls[0])[-1] == ("user", f"Task: {big}")
    second = await reply(srv, "c10", pause(first)["call_id"], action="revise", feedback=big)
    assert second.json()["status"] == "completed", second.text[:300]
    assert non_system(m.calls[1])[-1] == ("user", f"Revision feedback: {big}")


# ------------------------------------------------------------------ 11 to 15: a reply that does not match a pending review
async def test_11_an_unknown_call_id_is_refused_with_no_model_call_and_the_real_pause_stays_answerable():
    srv, m = server()
    first = await new_task(srv, "Write an email", "c11")
    r = await send(srv, "c11", decision("call_does_not_exist", action="approve"))
    assert failed(r), r.text[:300]
    assert len(m.calls) == 1
    await assert_pause_still_answerable(srv, "c11", pause(first)["call_id"], "DRAFT-ONE")


async def test_12_an_unknown_action_is_refused_with_no_model_call_and_the_pause_stays_answerable():
    srv, m = server()
    first = await new_task(srv, "Write an email", "c12")
    call_id = pause(first)["call_id"]
    r = await reply(srv, "c12", call_id, action="delete")
    assert failed(r), r.text[:300]
    assert len(m.calls) == 1
    await assert_pause_still_answerable(srv, "c12", call_id, "DRAFT-ONE")


async def test_13_the_same_reply_sent_twice_is_refused_the_second_time_and_the_model_is_not_called_again():
    srv, m = server()
    first = await new_task(srv, "Write an email", "c13")
    call_id = pause(first)["call_id"]
    one = await reply(srv, "c13", call_id, action="approve")
    assert one.json()["status"] == "completed" and text_of(one) == "DRAFT-ONE"
    two = await reply(srv, "c13", call_id, action="approve")
    assert failed(two), two.text[:300]
    assert "DRAFT-ONE" not in text_of(two)
    assert len(m.calls) == 1


async def test_14_an_approval_reply_with_an_unknown_id_is_refused_and_does_not_start_a_new_job():
    srv, m = server()
    first = await new_task(srv, "Write an email", "c14")
    r = await send(srv, "c14", {"type": "mcp_approval_response", "approval_request_id": "mcpr_does_not_exist", "approve": True})
    assert failed(r), r.text[:300]
    assert len(m.calls) == 1, "a refused approval must not be taken as a new task"
    # Measured: an approval reply that parse_response recognises is refused as an approval ("The approval is unavailable ...").
    # One it does not recognise is taken as a new task and fails input validation instead. Both are a failure with no model
    # call, so only the reason tells them apart (mutation: REPLY_ITEM_TYPES without mcp_approval_response survived without this).
    assert "approval" in r.json()["error"]["message"].lower(), r.json()["error"]["message"]
    await assert_pause_still_answerable(srv, "c14", pause(first)["call_id"], "DRAFT-ONE")


async def test_15_a_reply_to_a_conversation_that_never_started_is_refused_with_no_model_call():
    srv, m = server()
    first = await new_task(srv, "Write an email", "c15")
    r = await reply(srv, "never-started", pause(first)["call_id"], action="approve")
    assert failed(r), r.text[:300]
    assert len(m.calls) == 1


# ------------------------------------------------------------------ 16, 17: a failing model
async def test_16_a_model_error_on_the_first_draft_is_a_failed_response_without_the_errors_text():
    srv, m = server(Models(errors={"drafter": RuntimeError(SECRET)}))
    started = time.monotonic()
    r = await new_task(srv, "Write an email", "c16")
    assert time.monotonic() - started < 10
    assert failed(r) and r.json()["error"]["code"] == "server_error", r.text[:300]
    assert r.json()["output"] == [] and r.json()["error"]["message"]
    assert "secret-endpoint" not in r.text and "abc123" not in r.text, r.text


async def test_17_a_model_error_on_a_redraft_fails_cleanly_and_that_review_cannot_be_resumed():
    """Measured: after a failed redraft the host refuses the resent revise AND the original pause ("start a fresh
    workflow lineage"), so the caller must start a new task. The README says so; this test pins it."""
    def draft(msgs):
        if len([t for r, t in msgs if r == "user"]) > 1:
            raise RuntimeError(SECRET)
        return "DRAFT-1"
    srv, m = server(Models(answers={"drafter": draft}))
    first = await new_task(srv, "Write an email", "c17")
    call_id = pause(first)["call_id"]
    failing = await reply(srv, "c17", call_id, action="revise", feedback="again")
    assert failed(failing) and "secret-endpoint" not in failing.text and "abc123" not in failing.text, failing.text[:300]
    again = await reply(srv, "c17", call_id, action="revise", feedback="again")
    original = await reply(srv, "c17", call_id, action="approve")
    assert failed(again) and failed(original), (again.text[:200], original.text[:200])
    fresh = await new_task(srv, "Write an email", "c17-new")      # the way out: a new task in a new conversation
    assert fresh.json()["status"] == "completed" and request_of(pause(fresh))["request"]["round"] == 1


# ------------------------------------------------------------------ 18: the pause is in the store, not in the server object
async def test_18_a_second_server_over_the_same_store_answers_the_first_servers_pause():
    """The in-process half of "survives a restart": a NEW server object, a new model that must not be called, the same state
    root. The real kill and restart of a process is shown with curl against local/run_local.py (README, Status)."""
    first_srv, _ = server(Models(answers={"drafter": "DRAFT-BEFORE-RESTART"}))
    first = await new_task(first_srv, "Write an email", "c18")
    second_models = Models(answers={"drafter": "MUST-NOT-BE-CALLED"})
    second_srv, _ = server(second_models)
    r = await reply(second_srv, "c18", pause(first)["call_id"], action="approve")
    assert r.json()["status"] == "completed" and text_of(r) == "DRAFT-BEFORE-RESTART", r.text[:300]
    assert second_models.calls == []


# ------------------------------------------------------------------ 19 to 21: concurrency and ordering
async def test_19_two_tasks_at_once_keep_their_own_draft_and_their_own_answer():
    m = Models(answers={"drafter": lambda msgs: "DRAFT-FOR:" + [t for r, t in msgs if r == "user"][0]}, delays={"drafter": 0.3})
    srv, _ = server(m)
    a, b = await asyncio.gather(new_task(srv, "ALPHA", "ca"), new_task(srv, "BETA", "cb"))
    assert request_of(pause(a))["request"]["draft"] == "DRAFT-FOR:Task: ALPHA"
    assert request_of(pause(b))["request"]["draft"] == "DRAFT-FOR:Task: BETA"
    ra, rb = await asyncio.gather(reply(srv, "ca", pause(a)["call_id"], action="approve"),
                                  reply(srv, "cb", pause(b)["call_id"], action="approve"))
    assert text_of(ra) == "DRAFT-FOR:Task: ALPHA" and text_of(rb) == "DRAFT-FOR:Task: BETA", (text_of(ra), text_of(rb))


async def test_20_a_call_id_from_one_conversation_cannot_be_answered_under_another():
    srv, m = server()
    a = await new_task(srv, "ALPHA", "ca20")
    b = await new_task(srv, "BETA", "cb20")
    crossed = await reply(srv, "cb20", pause(a)["call_id"], action="approve")
    assert failed(crossed), crossed.text[:300]
    assert len(m.calls) == 2
    await assert_pause_still_answerable(srv, "ca20", pause(a)["call_id"], "DRAFT-ONE")
    await assert_pause_still_answerable(srv, "cb20", pause(b)["call_id"], "DRAFT-ONE")


async def test_21_two_replies_to_the_same_pause_at_once_give_one_answer_and_one_refusal():
    srv, m = server(Models(answers={"drafter": "DRAFT-ONCE"}, delays={"drafter": 0.0}))
    first = await new_task(srv, "Write an email", "c21")
    call_id = pause(first)["call_id"]
    one, two = await asyncio.gather(reply(srv, "c21", call_id, action="approve"), reply(srv, "c21", call_id, action="approve"))
    ok = [r for r in (one, two) if r.json()["status"] == "completed"]
    bad = [r for r in (one, two) if failed(r)]
    assert len(ok) == 1 and len(bad) == 1, (one.text[:200], two.text[:200])
    assert text_of(ok[0]) == "DRAFT-ONCE" and "DRAFT-ONCE" not in text_of(bad[0])
    assert len(m.calls) == 1


# ------------------------------------------------------------------ 22: main() needs its two variables
def run_main(env):
    code = "import main; main.main()"
    clean = {k: v for k, v in os.environ.items() if k not in ("FOUNDRY_PROJECT_ENDPOINT", "AZURE_AI_MODEL_DEPLOYMENT_NAME")}
    try:
        return subprocess.run([sys.executable, "-I", "-B", "-c", f"import sys; sys.path.insert(0, {str(SRC)!r}); {code}"],
                              capture_output=True, text=True, timeout=30, env={**clean, **env}, cwd=SRC)
    except subprocess.TimeoutExpired:   # subprocess.run kills the child; a main() that fails at start exits in seconds
        pytest.fail("main() did not exit within 30 s: it started serving instead of failing at start", pytrace=False)


def test_22a_main_without_foundry_project_endpoint_fails_at_start_and_names_it():
    r = run_main({"AZURE_AI_MODEL_DEPLOYMENT_NAME": "conn/gpt-5.4-mini"})
    assert r.returncode != 0 and "FOUNDRY_PROJECT_ENDPOINT" in r.stderr, r.stderr[-600:]


def test_22b_main_without_the_model_name_fails_at_start_and_names_it():
    r = run_main({"FOUNDRY_PROJECT_ENDPOINT": "https://x.services.ai.azure.com/api/projects/p"})
    assert r.returncode != 0 and "AZURE_AI_MODEL_DEPLOYMENT_NAME" in r.stderr, r.stderr[-600:]


# ------------------------------------------------------------------ 23: the real process on port 8088
def port_open(port=8088):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def test_23_run_local_serves_on_8088_pauses_answers_and_frees_the_port_when_killed(tmp_path):
    assert not port_open(), "port 8088 is already in use: stop whatever holds it, this test needs it"
    env = {**os.environ, "AGENTSERVER_STATE_ROOT": str(tmp_path / "state")}
    env.pop("FOUNDRY_HOSTING_ENVIRONMENT", None)
    p = subprocess.Popen([sys.executable, "-I", str(LOCAL / "run_local.py")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, cwd=LOCAL, env=env)
    try:
        for _ in range(60):
            if port_open() or p.poll() is not None:
                break
            time.sleep(0.5)
        assert p.poll() is None and port_open(), f"run_local.py did not start: {p.stdout.read() if p.poll() is not None else ''}"
        r = httpx.post("http://127.0.0.1:8088/responses", json={"input": "Write an email", "conversation": {"id": "c23"}}, timeout=15)
        assert r.status_code == 200 and "request_info" in r.text and "FAKE-DRAFT" in r.text, r.text[:400]
        call_id = next(i["call_id"] for i in r.json()["output"] if i["type"] == "function_call")
        r2 = httpx.post("http://127.0.0.1:8088/responses", timeout=15,
                        json={"conversation": {"id": "c23"}, "input": [decision(call_id, action="approve")]})
        assert r2.json()["status"] == "completed" and "FAKE-DRAFT" in r2.text, r2.text[:400]
    finally:
        p.kill()
        p.wait(timeout=10)
    for _ in range(20):
        if not port_open():
            break
        time.sleep(0.25)
    assert not port_open(), "port 8088 is still open after the process was killed"


# ------------------------------------------------------------------ 24: store false (new: found by measuring the host)
async def test_24_store_false_is_refused_for_a_review_so_the_template_must_store():
    """Measured on the locked host: a request with a conversation id and store:false is refused, and a one-shot store:false
    turn runs the model and then fails. novice/hosted-basic and intermediate/hosted-agent-calls-agent set store:false; this template must not."""
    srv, m = server()
    with_conv = await post(srv, {"input": "Write an email", "conversation": {"id": "c24"}, "store": False})
    assert failed(with_conv), with_conv.text[:300]
    assert m.calls == [], "refused before the model was called"
    one_shot = await post(srv, {"input": "Write an email", "store": False})
    assert failed(one_shot), one_shot.text[:300]
    stored = await new_task(srv, "Write an email", "c24-stored")
    assert stored.json()["status"] == "completed" and "function_call" in types_of(stored)


# ------------------------------------------------------------------ 25: the host's own failure text, not ours
async def test_25_every_refusal_carries_the_hosts_generic_message_and_none_of_the_callers_data():
    marker = "MARKER-IN-CALLER-DATA-9137"
    srv, _ = server()
    first = await new_task(srv, "Write an email", "c25")
    call_id = pause(first)["call_id"]
    bad = [await send(srv, "c25", decision("call_unknown", action="approve", feedback=marker)),
           await reply(srv, "c25", call_id, action="delete", feedback=marker),
           await send(srv, "c25", {"type": "function_call_output", "call_id": call_id, "output": marker})]
    for r in bad:
        assert failed(r), r.text[:300]
        assert marker not in r.text, f"the refusal echoed what the caller sent: {r.text[:300]}"


# ------------------------------------------------------------------ 26: the pause carries a message (found by reading the pipeline)
async def test_26_a_new_task_returns_a_preview_message_before_the_pause_and_works_without_a_conversation_id():
    """The platform's smoke test reads only `message` items and its gate scores the answer text, so a pause with no message
    can never pass them (agent_pipeline.py smoke; eval_pipeline.py answer_text). The smoke test sends {"input": ...} with no
    conversation id, so this is called that way too. The approve response stays a single message holding the draft (case 2)."""
    srv, m = server()
    r = await post(srv, {"input": "Write an email"})
    assert r.status_code == 200 and r.json()["status"] == "completed", r.text[:300]
    assert types_of(r) == ["message", "function_call"], types_of(r)
    assert text_of(r).startswith("PREVIEW"), text_of(r)
    assert "DRAFT-ONE" not in text_of(r), "the preview must not repeat the draft: the draft is in the pause's arguments"
    assert request_of(pause(r))["request"]["draft"] == "DRAFT-ONE"
    assert len(m.calls) == 1
