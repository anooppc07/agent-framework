"""Task 2.4: sequential chain and group chat. The REAL ResponsesHostServer driven in-process over ASGI, and the real builders
driven directly, with a hand-written fake model. Case numbers are those of the approved list. Cases 31 start main() for
real; case 32 starts local/run_local.py as a process and talks to it over a port.

Run (WSL or any Python 3.13), from the template folder, with the template's own locked packages:
    uv run --project project/agents/orchestration-hosted-agent/src --no-dev --with pytest --with pytest-asyncio --with httpx \
        pytest local/tests -q
Null and empty: 12 to 15. Boundary: 16 to 19. Error path: 20 to 27. Ordering and concurrency: 4, 28 to 30.
Unlike the old templates/hosted-agent/orchestration tests, the hosted cases use the host's DEFAULT store (no "store" field):
that is what the platform's smoke test and gate send.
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
from agent_framework import AgentExecutor, InMemoryCheckpointStorage

sys.dont_write_bytecode = True      # importing main.py and fake_model.py must not leave __pycache__ in the template folder
HERE = Path(__file__).resolve().parent
LOCAL = HERE.parent
SRC = LOCAL.parent / "project" / "agents" / "orchestration-hosted-agent" / "src"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(LOCAL))

from fake_model import Models  # noqa: E402  (the hand-written fake: records every call it receives)
import main  # noqa: E402  (the template's src/main.py)
from orchestration_flow import build_group_chat, build_sequential, validate_input  # noqa: E402

pytestmark = pytest.mark.asyncio(loop_scope="function")
RUN = {"client_kwargs": {"store": False}}          # for the workflows run DIRECTLY (not through the host), as the MAF samples do
REJECTED = "REJECTED:"
TERMINATION = "The group chat has reached"          # MAF's own closing line of a group chat
SECRET = "https://secret-endpoint.services.ai.azure.com/key=abc123 PermissionDenied"
ANSWERS = {"drafter": "DRAFTER-SAYS", "reviewer": "REVIEWER-SAYS"}
PATTERNS = ["sequential", "group-chat"]


@pytest.fixture(autouse=True)
def local_state(tmp_path, monkeypatch):
    """The host keeps conversations in a local store when it is not hosted. Give every test its own, outside the repo."""
    monkeypatch.setenv("AGENTSERVER_STATE_ROOT", str(tmp_path / "state"))
    monkeypatch.delenv("FOUNDRY_HOSTING_ENVIRONMENT", raising=False)


def server(models=None, pattern="sequential"):
    models = models or Models(answers=ANSWERS)
    return main.build_server(models.client, pattern), models


async def post(srv, body, timeout=30):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=srv), base_url="http://host") as c:
        return await c.post("/responses", json=body, timeout=timeout)


def texts(resp) -> list[str]:
    return [" ".join(p.get("text", "") for p in i.get("content", []) or []) for i in resp.json().get("output", [])
            if i["type"] == "message"]


def failed(resp) -> bool:
    return resp.json().get("status") == "failed"


def users_seen(models, role):
    """For each model call of one role, the texts of the user messages it received."""
    return [[t for r, t in c[1] if r == "user"] for c in models.calls if c[0] == role]


def agent_executors(wf):
    return {k: e for k, e in wf.executors.items() if isinstance(e, AgentExecutor)}


def round_robin(state):
    names = list(state.participants)
    return names[state.current_round % len(names)]


# ------------------------------------------------------------------ 1, 5: the golden path through the host (default store)
async def test_01_sequential_through_the_host_returns_the_reviewers_reply_after_the_drafter():
    srv, m = server()
    r = await post(srv, {"input": "Write a tagline."})
    assert r.status_code == 200 and r.json()["status"] == "completed", r.text[:300]
    assert texts(r) == ["REVIEWER-SAYS"]
    assert m.roles() == ["drafter", "reviewer"]


async def test_05_group_chat_through_the_host_returns_every_turn_then_the_termination_line():
    srv, m = server(pattern="group-chat")
    r = await post(srv, {"input": "Write a tagline."})
    assert r.status_code == 200 and r.json()["status"] == "completed", r.text[:300]
    got = texts(r)
    assert got[:4] == ["DRAFTER-SAYS", "REVIEWER-SAYS", "DRAFTER-SAYS", "REVIEWER-SAYS"], got
    assert got[4].startswith(TERMINATION), got
    assert m.roles() == ["drafter", "reviewer", "drafter", "reviewer"]


# ------------------------------------------------------------------ 2 to 4: sequential, driven directly
async def test_02_the_reviewer_receives_the_drafters_reply_exactly_once():
    m = Models(answers={"writer": "TAGLINE-X", "reviewer": "REVIEW-OF-X"})
    wf = build_sequential([m.agent("writer"), m.agent("reviewer")])
    await wf.run("Write a tagline.", **RUN)
    (seen,) = m.texts_seen_by("reviewer")
    assert seen == ["Write a tagline.", "TAGLINE-X"]


async def test_03_each_executor_has_its_own_session_and_the_drafters_does_not_hold_the_reviewers_reply():
    m = Models(answers={"writer": "TAGLINE-X", "reviewer": "REVIEW-OF-X"})
    wf = build_sequential([m.agent("writer"), m.agent("reviewer")])
    await wf.run("Write a tagline.", **RUN)
    ex = agent_executors(wf)
    assert ex["writer"]._session is not ex["reviewer"]._session
    assert ex["writer"]._session.session_id != ex["reviewer"]._session.session_id
    writer_texts = [x.text for x in ex["writer"]._session.state["in_memory"]["messages"]]
    assert "REVIEW-OF-X" not in writer_texts


async def test_04_message_order_across_three_agents_is_identical_on_every_run():
    orders = []
    for _ in range(3):
        m = Models(answers={"a": "A", "b": "B", "c": "C"})
        wf = build_sequential([m.agent("a"), m.agent("b"), m.agent("c")])
        await wf.run("go", **RUN)
        orders.append((m.roles(), m.texts_seen_by("c")))
    assert orders[0] == (["a", "b", "c"], [["go", "A", "B"]])
    assert orders[0] == orders[1] == orders[2]


# ------------------------------------------------------------------ 6 to 9: group chat, driven directly
ALPHA3 = {"alpha": "ALPHA-SAYS", "beta": "BETA-SAYS", "gamma": "GAMMA-SAYS"}


async def test_06_round_robin_over_three_agents_stops_at_max_rounds_and_nobody_sees_a_message_twice():
    m = Models(answers=ALPHA3)
    wf = build_group_chat([m.agent(r) for r in ("alpha", "beta", "gamma")], selection_func=round_robin, max_rounds=4)
    await wf.run("Discuss.", **RUN)
    assert m.roles() == ["alpha", "beta", "gamma", "alpha"]
    for role in ("beta", "gamma", "alpha"):
        for seen in m.texts_seen_by(role):
            assert len(seen) == len(set(seen)), f"{role} received a repeated message: {seen}"
    assert [sum(1 for t in seen if t == "ALPHA-SAYS") for seen in m.texts_seen_by("beta")] == [1]


async def test_07_the_selector_decides_from_the_forwarded_history():
    m = Models(answers={"alpha": "ALPHA-SAYS", "beta": "BETA-SAYS"})
    seen_by_selector = []

    def pick(state):
        seen_by_selector.append([x.text for x in state.conversation])
        return "alpha" if state.current_round == 0 else "beta"

    wf = build_group_chat([m.agent("alpha"), m.agent("beta")], selection_func=pick, max_rounds=2)
    await wf.run("Discuss.", **RUN)
    assert m.roles() == ["alpha", "beta"]
    assert seen_by_selector[0] == ["Discuss."]
    assert "ALPHA-SAYS" in seen_by_selector[1]


async def test_08_a_selector_that_never_stops_is_bounded_by_max_rounds():
    m = Models(answers=ALPHA3)
    wf = build_group_chat([m.agent("alpha"), m.agent("beta")], selection_func=lambda s: "alpha", max_rounds=3)
    await wf.run("Discuss.", **RUN)
    assert m.roles() == ["alpha", "alpha", "alpha"]


async def test_09_a_single_participant_chat_works():
    m = Models(answers={"solo": "SOLO-SAYS"})
    wf = build_group_chat([m.agent("solo")], selection_func=lambda s: "solo", max_rounds=1)
    result = await wf.run("Discuss.", **RUN)
    assert m.roles() == ["solo"]
    assert result.get_outputs()


# ------------------------------------------------------------------ 10, 11: the pattern switch
@pytest.mark.parametrize("value,expected", [(None, "sequential"), ("", "sequential"), ("   ", "sequential"),
                                            ("sequential", "sequential"), ("group-chat", "group-chat")],
                         ids=["unset", "empty", "blank", "sequential", "group-chat"])
async def test_10_the_pattern_comes_from_the_setting_and_unset_means_sequential(value, expected):
    assert main.pattern_from_env(value) == expected


@pytest.mark.parametrize("value", ["group_chat", "Group-Chat", "groupchat", "parallel", "sequential ", "1"],
                         ids=["underscore", "capitalised", "no-hyphen", "unknown", "trailing-space", "number"])
async def test_11_an_unknown_pattern_stops_the_agent_and_names_the_value(value):
    with pytest.raises(RuntimeError) as e:
        main.pattern_from_env(value)
    # repr() so that a value that differs only by a space or a capital is visible in the message
    assert repr(value) in str(e.value), str(e.value)
    assert "sequential" in str(e.value) and "group-chat" in str(e.value), "the message must list the valid values"


# ------------------------------------------------------------------ 12: validate_input
def test_12a_none_is_rejected():
    with pytest.raises(ValueError):
        validate_input(None)


@pytest.mark.parametrize("bad", ["", " ", "\n\t  "])
def test_12b_blank_text_is_rejected(bad):
    with pytest.raises(ValueError):
        validate_input(bad)


def test_12c_a_valid_text_is_returned_stripped():
    assert validate_input("  hello  ") == "hello"


# ------------------------------------------------------------------ 13, 14, 15: blank and null through the host
BLANK_BODIES = [
    {"input": ""},
    {"input": "   \n\t"},
    {},
    {"input": []},
    {"input": [{"role": "user", "content": ""}]},
]
BLANK_IDS = ["empty-string", "whitespace", "missing", "empty-list", "list-with-empty-text"]


@pytest.mark.parametrize("body", BLANK_BODIES, ids=BLANK_IDS)
async def test_13_a_blank_task_to_a_sequential_chain_is_refused_with_no_model_call(body):
    srv, m = server()
    r = await post(srv, body)
    assert m.calls == [], f"the model was called with {m.calls}"
    assert r.status_code == 200 and r.json()["status"] == "completed", r.text[:300]
    assert texts(r)[0].startswith(REJECTED), texts(r)


@pytest.mark.parametrize("body", BLANK_BODIES, ids=BLANK_IDS)
async def test_14_a_blank_task_to_a_group_chat_makes_no_model_call_and_ends_with_the_termination_line(body):
    """GroupChatBuilder has no slot for a gate, so the caller sees MAF's termination line and not REJECTED (measured)."""
    srv, m = server(pattern="group-chat")
    r = await post(srv, body)
    assert m.calls == [], f"the model was called with {m.calls}"
    assert r.status_code == 200 and r.json()["status"] == "completed", r.text[:300]
    assert len(texts(r)) == 1 and texts(r)[0].startswith(TERMINATION), texts(r)


@pytest.mark.parametrize("pattern", PATTERNS)
async def test_15_null_input_is_a_400_from_the_host_and_makes_no_model_call(pattern):
    srv, m = server(pattern=pattern)
    r = await post(srv, {"input": None})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_request", r.text[:300]
    assert m.calls == []


# ------------------------------------------------------------------ 16, 17: max_rounds
@pytest.mark.parametrize("n", [1, 2, 5])
async def test_16_max_rounds_n_allows_exactly_n_speakers(n):
    m = Models(answers=ALPHA3)
    wf = build_group_chat([m.agent("alpha"), m.agent("beta")], selection_func=round_robin, max_rounds=n)
    await wf.run("Discuss.", **RUN)
    assert len(m.roles()) == n


@pytest.mark.parametrize("bad", [0, -1, None])
def test_17_a_missing_or_non_positive_max_rounds_is_refused(bad):
    m = Models()
    with pytest.raises(ValueError):
        build_group_chat([m.agent("alpha")], selection_func=lambda s: "alpha", max_rounds=bad)


# ------------------------------------------------------------------ 18, 19: size, and a second task in the same conversation
@pytest.mark.parametrize("pattern", PATTERNS)
@pytest.mark.parametrize("n", [1, 100_000])
async def test_18_one_character_and_100kB_reach_the_first_model_untruncated(pattern, n):
    srv, m = server(pattern=pattern)
    r = await post(srv, {"input": "x" * n})
    assert r.status_code == 200 and r.json()["status"] == "completed", r.text[:300]
    assert users_seen(m, "drafter")[0][0] == "x" * n


async def test_19a_sequential_a_second_task_in_the_same_conversation_carries_the_first_as_history():
    """Measured on the host's default store: the history is carried, so the first model of request two sees both tasks."""
    srv, m = server()
    await post(srv, {"input": "ONE-TASK", "conversation": {"id": "c19a"}})
    n = len(m.calls)
    r = await post(srv, {"input": "TWO-TASK", "conversation": {"id": "c19a"}})
    assert r.json()["status"] == "completed", r.text[:300]
    first_call_of_request_two = m.calls[n]
    assert [text for role, text in first_call_of_request_two[1] if role == "user"] == ["ONE-TASK", "TWO-TASK"]


async def test_19b_group_chat_a_second_task_in_the_same_conversation_is_answered_with_one_turn_and_the_termination_line():
    """Measured: the second request carries the first's history, so the chat is already at max_rounds. It calls the model once
    and ends, not four times. The README says to send one task per conversation id."""
    srv, m = server(pattern="group-chat")
    await post(srv, {"input": "ONE-TASK", "conversation": {"id": "c19b"}})
    first_calls = len(m.calls)
    r = await post(srv, {"input": "TWO-TASK", "conversation": {"id": "c19b"}})
    assert r.json()["status"] == "completed", r.text[:300]
    assert len(m.calls) - first_calls == 1, m.roles()
    assert texts(r)[-1].startswith(TERMINATION), texts(r)


async def test_19c_a_conversation_started_under_one_pattern_cannot_be_continued_under_the_other():
    """Measured: the host stores the workflow graph with the conversation and refuses a different one. This is what changing
    ORCHESTRATION_PATTERN does to a conversation that is already stored."""
    seq, _ = server(pattern="sequential")
    await post(seq, {"input": "ONE-TASK", "conversation": {"id": "c19c"}})
    grp, m = server(pattern="group-chat")
    r = await post(grp, {"input": "TWO-TASK", "conversation": {"id": "c19c"}})
    assert failed(r), r.text[:300]
    assert m.calls == [], "refused before any model call"
    assert "graph" in r.json()["error"]["message"].lower(), r.json()["error"]["message"]


# ------------------------------------------------------------------ 20 to 25: failure, resume, checkpoints (driven directly)
def fresh(models, storage, roles=("a", "b")):
    return build_sequential([models.agent(r) for r in roles], checkpoint_storage=storage)


async def test_20_a_failing_second_agent_surfaces_and_a_resume_calls_only_that_agent():
    storage = InMemoryCheckpointStorage()
    m = Models(answers={"a": "A", "b": "B"}, errors={"b": RuntimeError("model down")})
    wf = fresh(m, storage)
    with pytest.raises(RuntimeError, match="model down"):
        await wf.run("go", **RUN)
    assert m.roles() == ["a", "b"]
    last = wf.get_last_checkpoint_id()
    assert last is not None
    m2 = Models(answers={"a": "A", "b": "B"})
    result = await fresh(m2, storage).run(checkpoint_id=last, checkpoint_storage=storage, **RUN)
    assert m2.roles() == ["b"]
    assert result.get_outputs()


@pytest.mark.parametrize("build", ["sequential", "group"])
async def test_21_a_resume_after_a_failure_does_not_rerun_earlier_agents(build):
    """Guards against wrapping the orchestration in an outer workflow, which re-runs every earlier agent."""
    def make(models, storage):
        if build == "sequential":
            return build_sequential([models.agent("a"), models.agent("b"), models.agent("c")], checkpoint_storage=storage)
        return build_group_chat([models.agent("a"), models.agent("b"), models.agent("c")],
                                selection_func=lambda s: ["a", "b", "c"][s.current_round % 3], max_rounds=3,
                                checkpoint_storage=storage)

    storage = InMemoryCheckpointStorage()
    m1 = Models(answers={"a": "A", "b": "B", "c": "C"}, errors={"c": RuntimeError("down")})
    wf = make(m1, storage)
    with pytest.raises(RuntimeError):
        await wf.run("go", **RUN)
    assert m1.roles() == ["a", "b", "c"]
    m2 = Models(answers={"a": "A", "b": "B", "c": "C"})
    await make(m2, storage).run(checkpoint_id=wf.get_last_checkpoint_id(), checkpoint_storage=storage, **RUN)
    assert m2.roles() == ["c"]


async def test_22_a_checkpoint_without_agent_session_restores_to_a_fresh_empty_session_and_the_workflow_completes():
    m = Models(answers={"a": "A", "b": "B"})
    wf = fresh(m, None)
    await wf.run("go", **RUN)
    state = await agent_executors(wf)["a"].on_checkpoint_save()
    state.pop("agent_session")
    wf2 = fresh(Models(answers={"a": "A", "b": "B"}), None)
    a2 = agent_executors(wf2)["a"]
    old_id = a2._session.session_id
    await a2.on_checkpoint_restore(state)
    assert a2._session.session_id != old_id
    assert a2._session.state.get("in_memory", {}).get("messages", []) == []
    assert (await wf2.run("again", **RUN)).get_outputs()


async def test_23_a_checkpoint_taken_before_anything_ran_restores_cleanly():
    wf = fresh(Models(), None)
    state = await agent_executors(wf)["a"].on_checkpoint_save()
    a2 = agent_executors(fresh(Models(), None))["a"]
    await a2.on_checkpoint_restore(state)
    assert a2._session.state.get("in_memory", {}).get("messages", []) == []


async def test_24_restoring_into_a_workflow_with_the_same_executor_ids_continues():
    storage = InMemoryCheckpointStorage()
    wf = fresh(Models(answers={"a": "A", "b": "B"}), storage)
    await wf.run("go", **RUN)
    result = await fresh(Models(answers={"a": "A", "b": "B"}), storage).run(
        checkpoint_id=wf.get_last_checkpoint_id(), checkpoint_storage=storage, **RUN)
    assert result is not None


async def test_25_restoring_into_a_workflow_with_different_executor_ids_fails_loudly_with_no_model_call():
    storage = InMemoryCheckpointStorage()
    wf = fresh(Models(answers={"a": "A", "b": "B"}), storage)
    await wf.run("go", **RUN)
    m2 = Models()
    with pytest.raises(Exception):
        await fresh(m2, storage, roles=("x", "y")).run(checkpoint_id=wf.get_last_checkpoint_id(), checkpoint_storage=storage, **RUN)
    assert m2.roles() == []


# ------------------------------------------------------------------ 26, 27: a failing model through the host
@pytest.mark.parametrize("pattern", PATTERNS)
async def test_26_a_model_error_is_a_failed_response_without_the_errors_text(pattern):
    srv, m = server(Models(answers=ANSWERS, errors={"reviewer": RuntimeError(SECRET)}), pattern)
    started = time.monotonic()
    r = await post(srv, {"input": "Write a tagline."})
    assert time.monotonic() - started < 10
    assert failed(r) and r.json()["error"]["code"] == "server_error", r.text[:300]
    assert "secret-endpoint" not in r.text and "abc123" not in r.text, r.text
    assert r.json()["error"]["message"]


@pytest.mark.parametrize("pattern", PATTERNS)
async def test_27_the_next_request_after_a_failure_succeeds(pattern):
    models = Models(answers=ANSWERS, errors={"reviewer": RuntimeError("model-down")})
    srv, _ = server(models, pattern)
    assert failed(await post(srv, {"input": "one"}))
    models.errors.clear()
    r = await post(srv, {"input": "two"})
    assert r.json()["status"] == "completed" and "REVIEWER-SAYS" in " ".join(texts(r))


# ------------------------------------------------------------------ 28: interleaved workflows sharing one checkpoint store
async def test_28_two_interleaved_workflows_sharing_one_checkpoint_store_do_not_leak():
    storage = InMemoryCheckpointStorage()
    ma = Models(answers={"a": "A-FOR-ONE", "b": "B-FOR-ONE"}, delays={"a": 0.05, "b": 0.05})
    mb = Models(answers={"a": "A-FOR-TWO", "b": "B-FOR-TWO"}, delays={"a": 0.01, "b": 0.01})
    wa, wb = fresh(ma, storage), fresh(mb, storage)
    await asyncio.gather(wa.run("PROMPT-ONE", **RUN), wb.run("PROMPT-TWO", **RUN))
    flat_a = [t for lst in ma.texts_seen_by("a") + ma.texts_seen_by("b") for t in lst]
    flat_b = [t for lst in mb.texts_seen_by("a") + mb.texts_seen_by("b") for t in lst]
    assert not any("TWO" in t for t in flat_a)
    assert not any("ONE" in t for t in flat_b)
    assert wa.get_last_checkpoint_id() != wb.get_last_checkpoint_id()


# ------------------------------------------------------------------ 29: a fresh workflow for every request
@pytest.mark.parametrize("pattern", PATTERNS)
async def test_29_every_request_builds_its_own_agents(pattern):
    """build_server asks client_for(name) once per agent each time the host builds a workflow. A server that built the workflow
    once and shared it between requests would ask only on the first request (the host forbids reusing a built graph)."""
    models = Models(answers=ANSWERS)
    asked = []

    def counting_client_for(name):
        asked.append(name)
        return models.client(name)

    srv = main.build_server(counting_client_for, pattern)
    first = await post(srv, {"input": "one"})
    after_one = len(asked)
    second = await post(srv, {"input": "two"})
    assert after_one >= 2, asked
    assert len(asked) == 2 * after_one, f"the second request did not build its own agents: {asked}"
    # Measured: a workflow built once and reused by the next request is refused by the host ("workflow preparation failed"),
    # so the second request must complete too. (A mutant that cached the workflow survived the counting assertion alone.)
    assert first.json()["status"] == "completed" and second.json()["status"] == "completed", (first.text[:200], second.text[:200])


# ------------------------------------------------------------------ 30: two overlapping requests keep their own input and answer
@pytest.mark.parametrize("pattern", PATTERNS)
async def test_30_two_overlapping_requests_keep_their_own_input_and_answer(pattern):
    echo = lambda msgs: "ECHO:" + [t for r, t in msgs if r == "user"][0]     # a crossed answer then shows
    m = Models(answers={"drafter": echo, "reviewer": echo}, delays={"drafter": 0.2, "reviewer": 0.1})
    srv, _ = server(m, pattern)
    a, b = await asyncio.gather(post(srv, {"input": "AAA-slow"}), post(srv, {"input": "BBB-fast"}))
    ta, tb = " ".join(texts(a)), " ".join(texts(b))
    assert "ECHO:AAA-slow" in ta and "BBB" not in ta, ta
    assert "ECHO:BBB-fast" in tb and "AAA" not in tb, tb
    for seen in [u for role in ("drafter", "reviewer") for u in users_seen(m, role)]:
        assert not ({"AAA-slow", "BBB-fast"} <= set(seen)), f"a model call saw both requests: {seen}"


# ------------------------------------------------------------------ 31: main() needs its two variables, and a valid pattern
def run_main(env):
    code = "import main; main.main()"
    drop = ("FOUNDRY_PROJECT_ENDPOINT", "AZURE_AI_MODEL_DEPLOYMENT_NAME", "ORCHESTRATION_PATTERN")
    clean = {k: v for k, v in os.environ.items() if k not in drop}
    try:
        return subprocess.run([sys.executable, "-I", "-B", "-c", f"import sys; sys.path.insert(0, {str(SRC)!r}); {code}"],
                              capture_output=True, text=True, timeout=30, env={**clean, **env}, cwd=SRC)
    except subprocess.TimeoutExpired:   # subprocess.run kills the child; a main() that fails at start exits in seconds
        pytest.fail("main() did not exit within 30 s: it started serving instead of failing at start", pytrace=False)


def test_31a_main_without_foundry_project_endpoint_fails_at_start_and_names_it():
    r = run_main({"AZURE_AI_MODEL_DEPLOYMENT_NAME": "conn/gpt-5.4-mini"})
    assert r.returncode != 0 and "FOUNDRY_PROJECT_ENDPOINT" in r.stderr, r.stderr[-600:]


def test_31b_main_without_the_model_name_fails_at_start_and_names_it():
    r = run_main({"FOUNDRY_PROJECT_ENDPOINT": "https://x.services.ai.azure.com/api/projects/p"})
    assert r.returncode != 0 and "AZURE_AI_MODEL_DEPLOYMENT_NAME" in r.stderr, r.stderr[-600:]


def test_31c_main_with_an_unknown_pattern_fails_at_start_and_names_the_value():
    r = run_main({"AZURE_AI_MODEL_DEPLOYMENT_NAME": "conn/gpt-5.4-mini", "ORCHESTRATION_PATTERN": "group_chat",
                  "FOUNDRY_PROJECT_ENDPOINT": "https://x.services.ai.azure.com/api/projects/p"})
    assert r.returncode != 0 and "'group_chat'" in r.stderr, r.stderr[-600:]


# ------------------------------------------------------------------ 32: the real process on port 8088, once per pattern
def port_open(port=8088):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


@pytest.mark.parametrize("pattern,expect", [("sequential", ["FAKE-REVIEW"]), ("group-chat", ["FAKE-DRAFT", "FAKE-REVIEW"])])
def test_32_run_local_serves_on_8088_answers_and_frees_the_port_when_killed(pattern, expect, tmp_path):
    assert not port_open(), "port 8088 is already in use: stop whatever holds it, this test needs it"
    env = {**os.environ, "AGENTSERVER_STATE_ROOT": str(tmp_path / "state"), "ORCHESTRATION_PATTERN": pattern}
    env.pop("FOUNDRY_HOSTING_ENVIRONMENT", None)
    # The server's output goes to a FILE, not a pipe. A pipe nobody reads fills up (64 KiB) and blocks the server: a group chat
    # writes about 80 kB for one request, so with stdout=PIPE the request hung until it timed out (measured: 52 kB stuck in the pipe).
    log_path = tmp_path / "server.log"
    log = open(log_path, "wb")
    p = subprocess.Popen([sys.executable, "-I", str(LOCAL / "run_local.py")], stdout=log, stderr=subprocess.STDOUT,
                         cwd=LOCAL, env=env)
    try:
        # An open port is not a ready server: wait for a real HTTP answer from /readiness.
        ready = False
        for _ in range(120):
            if p.poll() is not None:
                break
            try:
                httpx.get("http://127.0.0.1:8088/readiness", timeout=2)
                ready = True
                break
            except httpx.HTTPError:
                time.sleep(0.5)
        assert ready and p.poll() is None, f"run_local.py did not start: {log_path.read_text(errors='replace')[-800:]}"
        r = httpx.post("http://127.0.0.1:8088/responses", json={"input": "Write a tagline."}, timeout=30)
        body = " ".join(" ".join(c.get("text", "") for c in i.get("content", []) or []) for i in r.json().get("output", []))
        assert r.status_code == 200 and r.json()["status"] == "completed", r.text[:400]
        assert all(word in body for word in expect), body
    finally:
        p.kill()
        p.wait(timeout=10)
        log.close()
    for _ in range(20):
        if not port_open():
            break
        time.sleep(0.25)
    assert not port_open(), "port 8088 is still open after the process was killed"


# ================================================================== 33 to 45: a REAL model's stream through the host
# Found on 2026-12-18 by running this template against gpt-5-mini: a real model's stream opens with empty updates that the
# framework tags with a continuation_token, and the host refuses any tagged update ("Native workflows cannot checkpoint
# unfinished provider background output"), so every request failed while all the tests above passed. They could not see it: the
# fake sent ONE untagged update. Models(real_shape=N) sends N empty tagged updates, then the text with finish_reason="stop",
# the shape measured against the real model. Case numbers are those of the list approved on 2026-12-18.
REAL = 2        # what the real model sent


def real_server(answers=None, pattern="sequential", shape=REAL, **kw):
    models = Models(answers=answers or ANSWERS, real_shape=shape, **kw)
    return main.build_server(models.client, pattern), models


@pytest.mark.parametrize("pattern", PATTERNS)
async def test_33_a_real_shaped_stream_completes_through_the_host(pattern):      # cases 1 and 2
    srv, m = real_server(pattern=pattern)
    r = await post(srv, {"input": "Write a tagline."})
    assert r.status_code == 200 and r.json()["status"] == "completed", r.text[:300]
    got = texts(r)
    if pattern == "sequential":
        assert got == ["REVIEWER-SAYS"], got
    else:
        assert got[:4] == ["DRAFTER-SAYS", "REVIEWER-SAYS", "DRAFTER-SAYS", "REVIEWER-SAYS"], got
        assert got[4].startswith(TERMINATION), got


@pytest.mark.parametrize("pattern", PATTERNS)
async def test_34_the_answer_text_arrives_once_and_in_order(pattern):           # case 3
    srv, m = real_server({"drafter": "FIRST-ANSWER", "reviewer": "SECOND-ANSWER"}, pattern)
    r = await post(srv, {"input": "Write a tagline."})
    body = " ".join(texts(r))
    assert r.json()["status"] == "completed", r.text[:300]
    assert body.count("SECOND-ANSWER") >= 1 and "SECOND-ANSWER SECOND-ANSWER" not in body, body
    if pattern == "group-chat":                    # a sequential chain returns only the reviewer's reply
        assert body.index("FIRST-ANSWER") < body.index("SECOND-ANSWER"), body
    for role in ("drafter", "reviewer"):          # each agent was asked once per turn, and never fed its own tagged preamble
        assert all(t.strip() for _, t in [c for call in m.calls if call[0] == role for c in call[1]]), m.calls


@pytest.mark.parametrize("pattern", PATTERNS)
async def test_35_a_stream_with_no_text_at_all_completes_without_hanging(pattern):      # case 4 of the first list, measured 2026-12-18
    """Measured on the fixed code: no text is not an error. Sequential completes with nothing; group chat adds only MAF's closing
    line. (The first version of this test passed answers='', which the fake swaps for '<role>-reply', so it never sent an empty
    stream. A callable answer returning [] does.)"""
    empty = lambda msgs: []
    models = Models(answers={"drafter": empty, "reviewer": empty}, real_shape=REAL)
    srv = main.build_server(models.client, pattern)
    started = time.monotonic()
    r = await post(srv, {"input": "Write a tagline."})
    assert time.monotonic() - started < 10
    assert r.status_code == 200 and r.json()["status"] == "completed", r.text[:300]
    got = texts(r)
    if pattern == "sequential":
        assert got == [], got
    else:
        assert len(got) == 1 and got[0].startswith(TERMINATION), got


@pytest.mark.parametrize("pattern", PATTERNS)
async def test_36_null_input_is_still_a_400_and_a_blank_task_makes_no_model_call_on_a_real_shaped_model(pattern):   # case 5
    srv, m = real_server(pattern=pattern)
    assert (await post(srv, {"input": None})).status_code == 400
    r = await post(srv, {"input": "   "})
    assert r.status_code == 200 and r.json()["status"] == "completed", r.text[:300]
    assert m.calls == [], m.calls


@pytest.mark.parametrize("shape", [1, 50])
async def test_37_one_tagged_update_and_fifty_tagged_updates_both_complete(shape):   # cases 6 and 7
    srv, m = real_server(shape=shape)
    r = await post(srv, {"input": "Write a tagline."})
    assert r.json()["status"] == "completed", r.text[:300]
    assert texts(r) == ["REVIEWER-SAYS"] and m.roles() == ["drafter", "reviewer"], (texts(r), m.roles())


@pytest.mark.parametrize("pattern", PATTERNS)
async def test_38_a_model_error_after_tagged_updates_is_a_failed_response_without_the_errors_text(pattern):   # case 8
    srv, _ = real_server(pattern=pattern, errors={"reviewer": RuntimeError(SECRET)})
    started = time.monotonic()
    r = await post(srv, {"input": "Write a tagline."})
    assert time.monotonic() - started < 10
    assert failed(r) and r.json()["error"]["code"] == "server_error", r.text[:300]
    assert "secret-endpoint" not in r.text and "abc123" not in r.text, r.text


@pytest.mark.parametrize("pattern", PATTERNS)
async def test_39_the_next_request_after_a_failure_on_a_real_shaped_model_succeeds(pattern):   # case 9
    models = Models(answers=ANSWERS, real_shape=REAL, errors={"reviewer": RuntimeError("model-down")})
    srv = main.build_server(models.client, pattern)
    assert failed(await post(srv, {"input": "one"}))
    models.errors.clear()
    r = await post(srv, {"input": "two"})
    assert r.json()["status"] == "completed" and "REVIEWER-SAYS" in " ".join(texts(r)), r.text[:300]


async def test_40_a_stream_that_ends_still_unfinished_is_not_reported_as_a_completed_answer():   # case 10
    srv, _ = real_server(unfinished=True)
    r = await post(srv, {"input": "Write a tagline."})
    assert failed(r) and r.json()["error"]["code"] == "server_error", r.text[:300]
    assert "REVIEWER-SAYS" not in r.text, r.text


@pytest.mark.parametrize("pattern", PATTERNS)
async def test_41_two_overlapping_real_shaped_requests_keep_their_own_input_and_answer(pattern):   # case 11
    echo = lambda msgs: "ECHO:" + [t for r, t in msgs if r == "user"][0]
    m = Models(answers={"drafter": echo, "reviewer": echo}, delays={"drafter": 0.2, "reviewer": 0.1}, real_shape=REAL)
    srv = main.build_server(m.client, pattern)
    a, b = await asyncio.gather(post(srv, {"input": "AAA-slow"}), post(srv, {"input": "BBB-fast"}))
    ta, tb = " ".join(texts(a)), " ".join(texts(b))
    assert a.json()["status"] == b.json()["status"] == "completed", (a.text[:200], b.text[:200])
    assert "ECHO:AAA-slow" in ta and "BBB" not in ta, ta
    assert "ECHO:BBB-fast" in tb and "AAA" not in tb, tb


async def test_42_group_chat_order_and_round_count_are_the_same_on_a_real_shaped_model():   # case 12
    srv, m = real_server(pattern="group-chat")
    r = await post(srv, {"input": "Write a tagline."})
    assert r.json()["status"] == "completed", r.text[:300]
    assert m.roles() == ["drafter", "reviewer", "drafter", "reviewer"], m.roles()


async def test_43_a_checkpoint_taken_on_a_real_shaped_run_holds_no_token_and_restores():   # case 13
    storage = InMemoryCheckpointStorage()
    m = Models(answers={"a": "A-SAYS", "b": "B-SAYS"}, real_shape=REAL)
    wf = fresh(m, storage)
    await wf.run("go", **RUN)
    cp = await storage.get_latest(workflow_name=wf.name)
    assert cp is not None, "no checkpoint was written"
    assert "continuation_token" not in repr(cp), repr(cp)[:300]
    m2 = Models(answers={"a": "A-SAYS", "b": "B-SAYS"}, real_shape=REAL)
    await fresh(m2, storage).run(checkpoint_id=wf.get_last_checkpoint_id(), checkpoint_storage=storage, **RUN)


# ------------------------------------------------------------------ 44 to 47: found by the mutation run on StreamAgent
from orchestration_flow import StreamAgent  # noqa: E402


async def test_44_run_without_streaming_returns_the_inner_answer_unchanged():          # case 1 of the second list
    m = Models(answers={"a": "X-ANSWER"}, real_shape=REAL)
    agent = StreamAgent(client=m.client("a"), name="a", instructions="i")
    result = await agent.run("hi")
    assert result.text == "X-ANSWER", result.text
    assert [c[0] for c in m.calls] == ["a"]


@pytest.mark.parametrize("pattern", PATTERNS)
async def test_45_an_answer_carried_by_a_still_tagged_update_that_ends_the_stream_fails(pattern):   # case 3
    srv = main.build_server(Models(answers=ANSWERS, real_shape=REAL, tagged_text="cut").client, pattern)
    r = await post(srv, {"input": "Write a tagline."})
    assert failed(r) and r.json()["error"]["code"] == "server_error", r.text[:300]
    assert "REVIEWER-SAYS" not in r.text, r.text


@pytest.mark.parametrize("pattern", PATTERNS)
async def test_46_a_tagged_text_update_followed_by_an_untagged_one_completes(pattern):   # case 4
    srv = main.build_server(Models(answers=ANSWERS, real_shape=REAL, tagged_text="then_untagged").client, pattern)
    r = await post(srv, {"input": "Write a tagline."})
    assert r.json()["status"] == "completed", r.text[:300]
    assert "REVIEWER-SAYS+UNTAGGED" in " ".join(texts(r)), texts(r)


# ================================================================== 47 to 50: one client per REQUEST (found 2026-12-18, real process)
# The host refuses a chat client it has already seen ("Native workflow requests cannot share workflows, executors, agents,
# clients, or providers"). main() built ONE client and handed it to every request, so a real process answered its first request
# and refused every later one, in both patterns. The 95 tests above did not see it: their client factory made a new fake each time.
class FakeCredential:
    """Hand-written stand-in for DefaultAzureCredential. The client's constructor must not ask it for a token."""
    def get_token(self, *scopes, **kwargs):
        raise AssertionError("building a client must not ask for a token")

    async def close(self):
        pass


@pytest.mark.parametrize("pattern", PATTERNS)
async def test_47_three_requests_in_a_row_complete_when_every_request_gets_a_new_client(pattern):    # case 1
    models = Models(answers=ANSWERS, real_shape=REAL)
    srv = main.build_server(lambda name: models.client(name), pattern)
    statuses = [(await post(srv, {"input": f"task {n}"})).json()["status"] for n in (1, 2, 3)]
    assert statuses == ["completed"] * 3, statuses


@pytest.mark.parametrize("pattern", PATTERNS)
async def test_48_a_factory_that_reuses_one_client_is_refused_from_the_second_request(pattern):     # case 2 (pins WHY the fix exists)
    models = Models(answers=ANSWERS, real_shape=REAL)
    one = {name: models.client(name) for name in ("drafter", "reviewer")}
    srv = main.build_server(lambda name: one[name], pattern)
    statuses = [(await post(srv, {"input": f"task {n}"})).json()["status"] for n in (1, 2, 3)]
    assert statuses == ["completed", "failed", "failed"], statuses


def test_49_main_builds_a_new_real_client_for_every_request(monkeypatch):                          # case 3
    """Run main() itself, with the host's run() replaced by a recorder, and ask the factory main() built for clients. Today it
    hands back the SAME client every time; the host refuses that from the second request on."""
    served = {}
    monkeypatch.setattr(main.ResponsesHostServer, "run", lambda self, *a, **k: served.setdefault("server", self))
    seen = []
    real_build = main.build_server
    monkeypatch.setattr(main, "build_server", lambda client_for, pattern="sequential": (seen.append(client_for), real_build(client_for, pattern))[1])
    monkeypatch.setattr(main, "DefaultAzureCredential", FakeCredential)
    monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", "https://x.services.ai.azure.com/api/projects/p")
    monkeypatch.setenv("AZURE_AI_MODEL_DEPLOYMENT_NAME", "conn/model")
    monkeypatch.delenv("ORCHESTRATION_PATTERN", raising=False)
    main.main()
    (client_for,) = seen
    first, second = client_for("drafter"), client_for("drafter")
    assert type(first).__name__ == "FoundryChatClient"
    assert first is not second, "main() handed the same client to two requests"
    assert client_for("reviewer") is not first


@pytest.mark.parametrize("pattern", PATTERNS)
async def test_50_a_model_error_on_one_request_does_not_stop_the_next_with_new_clients(pattern):    # case 4
    models = Models(answers=ANSWERS, real_shape=REAL, errors={"reviewer": RuntimeError("model-down")})
    srv = main.build_server(lambda name: models.client(name), pattern)
    assert failed(await post(srv, {"input": "one"}))
    models.errors.clear()
    r = await post(srv, {"input": "two"})
    assert r.json()["status"] == "completed" and "REVIEWER-SAYS" in " ".join(texts(r)), r.text[:300]


# ================================================================== 51 to 55: the client is built from the settings it was given
# Found by a mutation run (2026-12-18): a client that ignored model_name or project_endpoint, or a main() that passed the wrong
# model, passed all 102 tests. client.model and client.client.base_url are public, so they are read back without any network call.
ENDPOINT = "https://x.services.ai.azure.com/api/projects/p"


def test_51_the_client_is_built_for_the_model_it_was_given(monkeypatch):                         # case 1
    monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", ENDPOINT)
    monkeypatch.setenv("AZURE_AI_MODEL_DEPLOYMENT_NAME", "conn/model-x")
    client = main.client_factory(FakeCredential())("drafter")
    assert client.model == "conn/model-x", client.model


def test_52_the_client_is_built_for_the_endpoint_it_was_given(monkeypatch):                     # case 2
    monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", ENDPOINT)
    monkeypatch.setenv("AZURE_AI_MODEL_DEPLOYMENT_NAME", "conn/model-x")
    client = main.client_factory(FakeCredential())("drafter")
    assert str(client.client.base_url).startswith(ENDPOINT), client.client.base_url


def test_53_a_client_is_built_from_the_settings_in_force_when_it_is_built(monkeypatch):         # case 3
    """Not frozen at the first call: change the environment, and the next client follows it."""
    factory = main.client_factory(FakeCredential())
    monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", ENDPOINT + "-a")
    monkeypatch.setenv("AZURE_AI_MODEL_DEPLOYMENT_NAME", "conn/model-a")
    a = factory("x")
    monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", ENDPOINT + "-b")
    monkeypatch.setenv("AZURE_AI_MODEL_DEPLOYMENT_NAME", "conn/model-b")
    b = factory("x")
    assert (a.model, b.model) == ("conn/model-a", "conn/model-b")
    assert str(a.client.base_url).startswith(ENDPOINT + "-a") and str(b.client.base_url).startswith(ENDPOINT + "-b")


def run_main_and_get_factory(monkeypatch, model, endpoint):
    seen = []
    real_build = main.build_server
    monkeypatch.setattr(main.ResponsesHostServer, "run", lambda self, *a, **k: None)
    monkeypatch.setattr(main, "build_server", lambda client_for, pattern="sequential": (seen.append(client_for), real_build(client_for, pattern))[1])
    monkeypatch.setattr(main, "DefaultAzureCredential", FakeCredential)
    monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", endpoint)
    monkeypatch.setenv("AZURE_AI_MODEL_DEPLOYMENT_NAME", model)
    monkeypatch.delenv("ORCHESTRATION_PATTERN", raising=False)
    main.main()
    (client_for,) = seen
    return client_for


def test_54_main_builds_clients_for_the_model_in_its_environment(monkeypatch):                  # case 4
    client = run_main_and_get_factory(monkeypatch, "conn/model-from-env", ENDPOINT)("drafter")
    assert client.model == "conn/model-from-env", client.model


def test_55_main_builds_clients_for_the_endpoint_in_its_environment(monkeypatch):               # case 5
    other = "https://other.services.ai.azure.com/api/projects/q"
    client = run_main_and_get_factory(monkeypatch, "conn/model-x", other)("drafter")
    assert str(client.client.base_url).startswith(other), client.client.base_url
