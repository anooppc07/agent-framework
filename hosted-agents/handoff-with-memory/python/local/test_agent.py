"""The real host with a fake model and an in-memory store, in process: no Azure, no cost.

    uv run --project ../project/agents/handoff-with-memory/src pytest

The store is a stand-in: it shows what the agent does with its data, not that your Cosmos account and its roles work.
"""
import asyncio
import json
import os
import sys
import uuid
from pathlib import Path

import httpx
import pytest
from agent_framework import Content

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE.parent
SRC = TEMPLATE / "project" / "agents" / "handoff-with-memory" / "src"
sys.path.insert(0, str(SRC))

from fake_cosmos import FakeCosmosClient  # noqa: E402
from fake_model import Models  # noqa: E402  (the hand-written fake: records every call it receives)
import handoff_flow  # noqa: E402
import main  # noqa: E402  (the template's src/main.py)
from app.settings import Settings  # noqa: E402

pytestmark = [pytest.mark.asyncio(loop_scope="function")]
PEPPER = "t" * 40
TENANT = "tenant-x"
BLANK_REPLY = "I didn't receive a message. Please type your question."
CHANGE_TEXT = "Please change the delivery date of request 8812 to 15 January."
SECRET = "https://secret-endpoint.services.ai.azure.com/key=abc123 PermissionDenied"


@pytest.fixture(autouse=True)
def local_state(tmp_path, monkeypatch):
    """The host keeps conversations in a local store when it is not hosted. Give every test its own, outside the repo."""
    monkeypatch.setenv("AGENTSERVER_STATE_ROOT", str(tmp_path / "state"))
    monkeypatch.delenv("FOUNDRY_HOSTING_ENVIRONMENT", raising=False)
    handoff_flow.CHANGE_CALLS.clear()


@pytest.fixture
def cosmos():
    """(client, settings) on an empty in-memory store."""
    return FakeCosmosClient(), Settings()


def call(name, **args):
    return Content.from_function_call(call_id=f"call-{uuid.uuid4().hex[:8]}", name=name, arguments=json.dumps(args))


def script(*steps):
    """A model answer that plays `steps` in order on successive calls, then answers with the last text."""
    state = {"i": 0}

    def answer(_msgs):
        step = steps[min(state["i"], len(steps) - 1)]
        state["i"] += 1
        return step
    return answer


def server(cosmos, models):
    client, settings = cosmos
    # A function, not one client: the host refuses a client shared between requests (that was the bug behind tests 04-07).
    return main.build_server(lambda: models.client("shared"), client, pepper=PEPPER, tenant_id=TENANT, settings=settings)


async def post(srv, body, user="alice", timeout=30, headers=None):
    h = {"x-agent-user-id": user} if user is not None else {}
    h.update(headers or {})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=srv), base_url="http://host") as c:
        return await c.post("/responses", json=body, headers=h, timeout=timeout)


async def say(srv, text, conv, user="alice"):
    return await post(srv, {"input": text, "conversation": {"id": conv}}, user=user)


async def approve(srv, conv, request_id, ok=True, user="alice"):
    item = {"type": "mcp_approval_response", "approval_request_id": request_id, "approve": ok}
    return await post(srv, {"conversation": {"id": conv}, "input": [item]}, user=user)


def types_of(resp) -> list[str]:
    return [i["type"] for i in resp.json().get("output", [])]


def text_of(resp) -> str:
    return " ".join(p.get("text", "") for i in resp.json().get("output", []) for p in i.get("content", []) or [])


def approvals(resp) -> list[dict]:
    return [i for i in resp.json().get("output", []) if i["type"] == "mcp_approval_request"]


def approval_id(resp) -> str:
    """The id of the one pending approval. Asserts first, so a missing request is a failed assertion that says so."""
    found = approvals(resp)
    assert len(found) == 1, f"expected exactly one approval request, got {types_of(resp)}: {resp.text[:300]}"
    return found[0]["id"]


def wait_call(resp) -> dict:
    """The one `request_info` function_call the workflow is waiting on. Asserts first, so a missing pause is a clear failure."""
    found = [i for i in resp.json().get("output", []) if i["type"] == "function_call" and i.get("name") == "request_info"]
    assert len(found) == 1, f"expected exactly one request_info pause, got {types_of(resp)}: {resp.text[:300]}"
    return found[0]


async def reply(srv, conv, prev, text, user="alice"):
    """The user's NEXT message in a running conversation. After an agent answers in text the workflow waits for the user, and
    the host accepts only an answer to that pause (a function_call_output); a plain-text request is refused with 'This workflow
    is awaiting replies'."""
    out = json.dumps([{"role": "user", "contents": [{"type": "text", "text": text}]}])
    item = {"type": "function_call_output", "call_id": wait_call(prev)["call_id"], "output": out}
    return await post(srv, {"conversation": {"id": conv}, "input": [item]}, user=user)


def failed(resp) -> bool:
    return resp.json().get("status") == "failed"


async def all_docs(cosmos) -> list[tuple[str, dict]]:
    client, settings = cosmos
    out = []
    for name in (settings.history_container, settings.facts_container, settings.checkpoint_container):
        c = client.get_database_client(settings.cosmos_db).get_container_client(name)
        out += [(name, d) async for d in c.query_items("SELECT * FROM c")]
    return out


def change_models():
    """triage hands off to requests; requests asks for a change; afterwards each just answers."""
    return Models(answers={
        "shared": script(call("handoff_to_requests"), call("submit_change", request_number="8812", change="15 January", reason="asked"),
                         "Change recorded.", "done"),
    })


# ================================================================== handoff behaviour
async def test_01_a_message_goes_triage_to_requests(cosmos):
    m = Models(answers={"shared": script(call("handoff_to_requests"), "REQUESTS-SAYS")})
    r = await say(server(cosmos, m), "Please change my request", "c1")
    assert r.json()["status"] == "completed", r.text[:400]
    assert "REQUESTS-SAYS" in text_of(r)
    assert len(m.calls) == 2


async def test_02_a_handoff_keeps_the_conversation_so_requests_sees_the_first_message(cosmos):
    m = Models(answers={"shared": script(call("handoff_to_requests"), "REQUESTS-SAYS")})
    await say(server(cosmos, m), "Please change my request", "c2")
    # Two model calls (triage, then requests) and the SECOND one still holds the first message. Requiring the second call
    # is what makes this fail against a single-agent stub, where there is only one call.
    assert len(m.calls) == 2, f"expected a triage call and a requests call, got {len(m.calls)}"
    assert any("Please change my request" in t for t in m.texts_seen_by("shared")[1])


async def test_03_a_change_request_pauses_for_approval_and_nothing_has_run_yet(cosmos):
    r = await say(server(cosmos, change_models()), CHANGE_TEXT, "c3")
    assert r.json()["status"] == "completed", r.text[:400]
    assert len(approvals(r)) == 1, f"expected one approval request, got {types_of(r)}: {r.text[:300]}"
    req = approvals(r)[0]
    assert req["name"] == "submit_change"
    assert handoff_flow.CHANGE_CALLS == []


async def test_04_approve_runs_the_change_exactly_once(cosmos):
    srv = server(cosmos, change_models())
    first = await say(srv, CHANGE_TEXT, "c4")
    r = await approve(srv, "c4", approval_id(first))
    assert r.json()["status"] == "completed", r.text[:400]
    assert handoff_flow.CHANGE_CALLS == [("8812", "15 January")]


async def test_05_replaying_the_same_approval_is_refused_and_the_change_does_not_run_twice(cosmos):
    srv = server(cosmos, change_models())
    first = await say(srv, CHANGE_TEXT, "c5")
    rid = approval_id(first)
    await approve(srv, "c5", rid)
    again = await approve(srv, "c5", rid)
    assert failed(again) or again.status_code >= 400, again.text[:300]
    assert len(handoff_flow.CHANGE_CALLS) == 1


async def test_06_reject_does_not_run_the_change(cosmos):
    srv = server(cosmos, change_models())
    first = await say(srv, CHANGE_TEXT, "c6")
    r = await approve(srv, "c6", approval_id(first), ok=False)
    assert r.json()["status"] == "completed", r.text[:400]
    assert handoff_flow.CHANGE_CALLS == []


async def test_07_an_unknown_approval_id_is_refused_and_nothing_runs(cosmos):
    srv = server(cosmos, change_models())
    first = await say(srv, CHANGE_TEXT, "c7")
    real_id = approval_id(first)          # a real pause exists: refusing an id is only meaningful next to one
    r = await approve(srv, "c7", "no-such-approval")
    assert failed(r) or r.status_code >= 400, r.text[:300]
    assert handoff_flow.CHANGE_CALLS == []
    ok = await approve(srv, "c7", real_id)  # and the pause was not damaged by the bad reply
    assert ok.json()["status"] == "completed" and handoff_flow.CHANGE_CALLS == [("8812", "15 January")]


async def test_08_a_technical_message_goes_to_technical_support_which_never_gets_the_change_tool(cosmos):
    m = Models(answers={"shared": script(call("handoff_to_technical_support"), "TECH-SAYS")})
    r = await say(server(cosmos, m), "I cannot sign in to the service portal", "c8")
    assert "TECH-SAYS" in text_of(r) and approvals(r) == []
    assert handoff_flow.CHANGE_CALLS == []


# ================================================================== input edge cases
@pytest.mark.parametrize("blank", ["", "   ", "\n\t"])
async def test_09_blank_input_gets_the_friendly_reply_with_http_200_and_no_model_call(cosmos, blank):
    m = Models(answers={"shared": "SHOULD-NOT-BE-CALLED"})
    r = await say(server(cosmos, m), blank, "c9")
    assert r.status_code == 200 and r.json()["status"] == "completed", r.text[:300]
    assert BLANK_REPLY in text_of(r)
    assert m.calls == []


async def test_10_input_null_is_a_host_400(cosmos):
    r = await post(server(cosmos, Models()), {"input": None, "conversation": {"id": "c10"}})
    assert r.status_code == 400, r.text[:300]


async def test_11_a_100_kb_input_is_accepted(cosmos):
    m = Models(answers={"shared": "OK-LONG"})
    r = await say(server(cosmos, m), "x" * 100_000, "c11")
    assert r.json()["status"] == "completed" and "OK-LONG" in text_of(r), r.text[:300]


async def test_12_a_blank_message_mid_conversation_gets_the_friendly_reply_and_the_next_real_one_still_works(cosmos):
    m = Models(answers={"shared": script("FIRST", "SECOND")})
    srv = server(cosmos, m)
    first = await say(srv, "hello", "c12")
    blank = await reply(srv, "c12", first, "  ")
    assert blank.json()["status"] == "completed" and BLANK_REPLY in text_of(blank), blank.text[:300]
    nxt = await reply(srv, "c12", blank, "and then?")
    assert nxt.json()["status"] == "completed", nxt.text[:300]
    assert "SECOND" in text_of(nxt), "the conversation was broken by the blank message (a changed graph hash)"


# ================================================================== state and isolation
async def test_13_a_second_user_with_the_same_conversation_id_gets_an_empty_partition(cosmos):
    m = Models(answers={"shared": script(call("publish_fact", key="request_number", value="ALICE-REQUEST-8812"), "ok", "bob-reply")})
    srv = server(cosmos, m)
    await say(srv, "my request is 8812", "shared-conv", user="alice")
    n_before = len(m.calls)
    await say(srv, "what is my request?", "shared-conv", user="bob")
    bobs = [t for call_ in m.calls[n_before:] for _, t in call_[1]]
    assert not any("ALICE-REQUEST-8812" in t for t in bobs), "alice's fact reached bob's model call"


async def test_14_a_second_user_cannot_approve_the_first_users_pending_change(cosmos):
    srv = server(cosmos, change_models())
    first = await say(srv, CHANGE_TEXT, "c14", user="alice")
    r = await approve(srv, "c14", approval_id(first), user="mallory")
    assert failed(r) or r.status_code >= 400, r.text[:300]
    assert handoff_flow.CHANGE_CALLS == []


async def test_15_two_conversations_of_one_user_interleaved_do_not_cross_talk(cosmos):
    m = Models(answers={"shared": lambda msgs: "ECHO:" + next(t for r, t in reversed(msgs) if r == "user")})
    srv = server(cosmos, m)
    last = {}   # the previous response of each conversation: the next message answers its pause
    for i in range(3):
        for conv, word in (("conv-a", "alpha"), ("conv-b", "beta")):
            text = f"{word}-{i}"
            last[conv] = await say(srv, text, conv) if conv not in last else await reply(srv, conv, last[conv], text)
            assert f"ECHO:{text}" in text_of(last[conv]), (conv, i, last[conv].text[:300])
    assert not any("beta" in t for _, ts in m.calls for r, t in ts if "alpha" in t)


async def test_16_five_users_at_once_each_get_only_their_own_answer(cosmos):
    m = Models(answers={"shared": lambda msgs: "ECHO:" + next(t for r, t in reversed(msgs) if r == "user")},
               delays={"shared": 0.05})
    srv = server(cosmos, m)
    rs = await asyncio.gather(*(say(srv, f"msg-of-user-{i}", "same-conv", user=f"user-{i}") for i in range(5)))
    for i, r in enumerate(rs):
        assert f"ECHO:msg-of-user-{i}" in text_of(r), (i, text_of(r))


async def test_17_no_raw_user_tenant_or_conversation_id_is_stored_in_any_container(cosmos):
    m = Models(answers={"shared": script(call("publish_fact", key="request_number", value="A-1"), "ok")})
    await say(server(cosmos, m), "my request is A-1", "RAW-CONV-ID-17", user="RAW-USER-17")
    docs = await all_docs(cosmos)
    assert docs, "nothing was stored at all: this test would pass vacuously"
    blob = json.dumps([d for _, d in docs], default=str)
    for raw in ("RAW-CONV-ID-17", "RAW-USER-17", TENANT):
        assert raw not in blob, f"raw id {raw!r} found in storage"


async def test_18_a_request_without_a_user_id_is_refused_before_the_model_and_the_store_and_a_real_user_is_unaffected(cosmos):
    # Measured: the host gives a LOCAL request with no x-agent-user-id no user id, and scope_from() refuses it while the
    # host prepares the turn. So an anonymous caller can never share (or create) a partition. This replaces the first
    # draft, which assumed the host would invent a stand-in user and asserted on whatever it did.
    m = Models(answers={"shared": script("REAL-ANSWER", "again")})
    srv = server(cosmos, m)
    docs_before = len(await all_docs(cosmos))
    anon = await post(srv, {"input": "my request", "conversation": {"id": "c18"}}, user=None)
    assert failed(anon), anon.text[:300]
    assert m.calls == [], "the anonymous request reached the model"
    assert len(await all_docs(cosmos)) == docs_before, "the anonymous request wrote to Cosmos"
    real = await say(srv, "what is my request?", "c18", user="a-real-user")      # same conversation id, a real user
    assert real.json()["status"] == "completed" and "REAL-ANSWER" in text_of(real), real.text[:300]


# ================================================================== restart (the platform's reason for Cosmos)
def a_new_process(cosmos, models):
    """What a restart gives you: a NEW server object with a NEW chat client, over the SAME Cosmos database and the same host
    state root. It has never seen the conversation, so it can only continue it from what was stored."""
    return server(cosmos, models)


async def test_19_a_change_waiting_for_approval_survives_a_restart_and_runs_once(cosmos):
    m = change_models()
    first = await say(server(cosmos, m), "change request 8812", "c19")
    rid = approval_id(first)
    assert handoff_flow.CHANGE_CALLS == []
    # the first server is gone; a brand new one receives the approval
    done = await approve(a_new_process(cosmos, change_models()), "c19", rid)
    assert done.json()["status"] == "completed", done.text[:400]
    assert handoff_flow.CHANGE_CALLS == [("8812", "15 January")], "the change must run exactly once after the restart"


async def test_20_the_whole_conversation_is_stored_in_cosmos_and_a_new_process_adds_to_it(cosmos):
    """The workflow keeps the conversation in each executor's cache inside its checkpoint. This checks what is STORED, because the
    fake model is only shown the new message and so cannot show what a real agent would be given."""
    m = Models(answers={"shared": "ECHO"})
    first = await say(server(cosmos, m), "my request is 8812", "c20")
    await reply(a_new_process(cosmos, Models(answers={"shared": "ECHO"})), "c20", first, "any update?")
    # the cached messages are pickled, so look for them through the host's own decoder
    import base64, pickle
    texts = []
    for name, doc in await all_docs(cosmos):
        if name != cosmos[1].checkpoint_container:
            continue
        for ex in doc.get("state", {}).get("_executor_state", {}).values():
            for item in (ex.get("cache", []) if isinstance(ex, dict) else []):
                if isinstance(item, dict) and "__pickled__" in item:
                    msg = pickle.loads(base64.b64decode(item["__pickled__"]))
                    texts.append("".join(getattr(c, "text", "") or "" for c in msg.contents))
    assert "my request is 8812" in texts and "any update?" in texts, f"the stored conversation holds only: {sorted(set(texts))}"


# ================================================================== errors
async def test_21_when_the_store_is_unreachable_the_caller_gets_a_generic_error():
    class Dead:
        def __getattr__(self, name):
            if name.startswith("__"):
                raise AttributeError(name)
            raise ConnectionError("Connect call failed ('10.0.0.9', 443)")

    class DeadClient:
        def get_database_client(self, name):
            return self

        def get_container_client(self, name):
            return Dead()
    srv = main.build_server(lambda: Models(answers={"shared": "x"}).client("shared"), DeadClient(), pepper=PEPPER, tenant_id=TENANT)
    r = await say(srv, "hello", "c21")
    assert failed(r) or r.status_code >= 400, f"a dead database must not look like success: {r.text[:300]}"
    assert "10.0.0.9" not in r.text and "ConnectionError" not in r.text, r.text[:400]


async def test_22_a_model_error_fails_the_turn_with_a_generic_message_and_logs_a_traceback(cosmos, caplog):
    m = Models(errors={"shared": RuntimeError(SECRET)})
    with caplog.at_level("ERROR"):
        r = await say(server(cosmos, m), "hello", "c22")
    assert failed(r), r.text[:300]
    assert "secret-endpoint" not in r.text and "abc123" not in r.text, "the exception text leaked to the caller"
    assert any("agent run failed" in rec.getMessage() for rec in caplog.records), "no traceback was logged"


async def test_22d_an_answer_that_was_cut_off_fails_and_is_not_shown_as_complete(cosmos, caplog):
    """test_01 to test_24 use the stream of a real model. This one ends while the model still says "running"."""
    with caplog.at_level("ERROR"):
        r = await say(server(cosmos, Models(answers={"shared": "HALF-AN-ANS"}, unfinished=True)), "hello", "c22d")
    assert failed(r), r.text[:300]
    assert any("cut off" in rec.getMessage() for rec in caplog.records), "the reason was not logged"


async def test_22b_a_successful_turn_logs_no_failure(cosmos, caplog):
    """The streaming hook sees every pull, and the end of a stream is signalled by StopAsyncIteration (an Exception subclass).
    A turn that works must not be logged as a failed agent run."""
    m = Models(answers={"shared": "ALL-FINE"})
    with caplog.at_level("ERROR"):
        r = await say(server(cosmos, m), "hello", "c22b")
    assert r.json()["status"] == "completed" and "ALL-FINE" in text_of(r)
    assert not [rec for rec in caplog.records if rec.name == "agents.failures"], "a successful turn was logged as a failure"


async def test_22e_each_agent_leaves_a_record_without_text_or_user(cosmos, caplog):
    m = Models(answers={"shared": script(call("handoff_to_requests"), "SECRET-ANSWER")})
    r = await say(server(cosmos, m), "SECRET-QUESTION", "SECRET-c", user="SECRET-user")
    records = [rec for rec in caplog.records if rec.name == "agent.records"]
    assert [(rec.step, rec.outcome) for rec in records] == [("triage", "completed"), ("requests", "completed")]
    assert {rec.run_id for rec in records} == {r.json()["id"]} and len({rec.trace_id for rec in records}) == 1
    assert not any(text in str(vars(rec)) for rec in records for text in ("SECRET-ANSWER", "SECRET-QUESTION", "SECRET-user"))
    caplog.clear()
    await say(server(cosmos, Models(answers={"shared": "x"})), " ", "c22e")
    await say(server(cosmos, Models(answers={"shared": "HALF"}, unfinished=True)), "hello", "c22f")
    assert [rec.outcome for rec in caplog.records if rec.name == "agent.records"] == ["refused", "failed"]


async def test_22c_a_failed_turn_is_logged_once_not_once_per_layer(cosmos, caplog):
    m = Models(errors={"shared": RuntimeError(SECRET)})
    with caplog.at_level("ERROR"):
        await say(server(cosmos, m), "hello", "c22c")
    ours = [rec for rec in caplog.records if rec.name == "agents.failures"]
    assert len(ours) == 1, f"{len(ours)} failure records for one failed turn"


# ================================================================== facts and policy
async def test_24_triage_publishes_request_number_requests_reads_it_and_a_denied_write_comes_back_as_text(cosmos):
    m = Models(answers={"shared": script(call("publish_fact", key="request_number", value="A-77"),
                                         call("handoff_to_requests"),
                                         call("publish_fact", key="request_number", value="HACK"),
                                         "REQUESTS-DONE")})
    r = await say(server(cosmos, m), "request A-77", "c24")
    assert r.json()["status"] == "completed", r.text[:400]
    seen = [t for call_ in m.calls for _, t in call_[1]]
    assert any("A-77" in t for t in seen)                                  # published by triage, readable by requests
    assert any("not published" in t and "may not write" in t for t in seen)  # requests is denied request_number, told as text


def test_25_every_fact_key_some_agent_may_write_is_readable_by_at_least_one_agent():
    import yaml
    policy = yaml.safe_load((SRC / "config" / "policy.yaml").read_text(encoding="utf-8"))
    agents = policy["agents"].values()
    written = {k for a in agents for k in a.get("write", [])}
    readable = {k for a in agents for k in a.get("read", [])}
    assert written - readable == set(), f"keys nobody can read: {sorted(written - readable)}"


# ================================================================== start-up (case 23)
# main() is run for real in a child process. Its output goes to a FILE, not to an unread pipe: a server that logs a lot would
# fill a pipe buffer and hang the test.
import subprocess  # noqa: E402

SRC = Path(__file__).resolve().parent.parent / "project" / "agents" / "handoff-with-memory" / "src"
GOOD_ENV = {
    "FOUNDRY_PROJECT_ENDPOINT": "https://example.invalid/api/projects/p",
    "AZURE_AI_MODEL_DEPLOYMENT_NAME": "gpt-test",
    "AZURE_COSMOS_ENDPOINT": "https://example.invalid:443/",
    "TENANT_ID": "tenant-x",
    "VAULT_URL": "https://vault.invalid/",
    "PEPPER_NAME": "pepper",
    "PLATFORM_ENVIRONMENT": "dev",
}


def run_main(tmp_path, env_overrides, drop=()):
    """Start main() as a child process with a clean environment; return (exit code, everything it printed)."""
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "SYSTEMROOT", "TEMP", "TMP", "LANG")}
    env.update({k: v for k, v in GOOD_ENV.items() if k not in drop})
    env.update(env_overrides)
    env["AGENTSERVER_STATE_ROOT"] = str(tmp_path / "state")
    env["PYTHONDONTWRITEBYTECODE"] = "1"   # the child must not write __pycache__ into the template folder
    out = tmp_path / "main.out"
    with open(out, "wb") as f:
        try:   # run it as the Dockerfile does: no -I (that would drop the script folder from sys.path)
            proc = subprocess.run([sys.executable, "main.py"], cwd=SRC, env=env, stdout=f, stderr=subprocess.STDOUT, timeout=60)
            code = proc.returncode
        except subprocess.TimeoutExpired:
            code = "timeout"
    return code, out.read_text(errors="replace")


def error_line(out: str) -> str:
    """The exception message: the last non-empty line. The whole output also shows the failing SOURCE line, which contains the
    setting name even when the message does not (a weaker check passed against a message with the name removed)."""
    lines = [ln for ln in out.splitlines() if ln.strip()]
    return lines[-1] if lines else ""


@pytest.mark.parametrize("setting", ["FOUNDRY_PROJECT_ENDPOINT", "AZURE_AI_MODEL_DEPLOYMENT_NAME", "AZURE_COSMOS_ENDPOINT", "TENANT_ID"])
def test_23_a_missing_required_setting_stops_start_up_and_names_it(tmp_path, setting):
    code, out = run_main(tmp_path, {}, drop=(setting,))
    assert code not in (0, "timeout"), f"main() did not stop (exit {code})"
    assert setting in error_line(out), f"the error message does not name {setting}: {error_line(out)!r}"


@pytest.mark.parametrize("env", ["uat", "prd"])
def test_23b_outside_dev_a_missing_vault_url_or_pepper_name_stops_the_agent_and_names_it(tmp_path, env):
    for setting in ("VAULT_URL", "PEPPER_NAME"):
        code, out = run_main(tmp_path, {"PLATFORM_ENVIRONMENT": env}, drop=(setting,))
        assert code not in (0, "timeout"), f"{env} without {setting} did not stop (exit {code})"
        assert setting in error_line(out), f"{env}: the error message does not name {setting}: {error_line(out)!r}"
