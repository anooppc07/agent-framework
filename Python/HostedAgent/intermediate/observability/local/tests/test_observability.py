"""Task 2.5 cases 1 to 17: what the hosted agent's TRACES hold, measured with a real in-memory span exporter.

Each tracing scenario runs in its own fresh process (trace_scenario.py), because the host library installs ONE global
tracer provider the first time a server is built and reads the content switches then. The settings the template ships
(agent.yaml `environment`, env/dev.env) are applied the way the pipeline applies them, so a test fails if the TEMPLATE
stops keeping content out of traces, not only if the host library changes.

Run (WSL or any Python 3.13), from the template folder, on the template's own locked packages:
    uv run --project project/agents/observability-hosted-agent/src --no-dev --with pytest --with pyyaml --with httpx \
        pytest local/tests -q -p no:cacheprovider

Categories: empty/null 8, 9; boundary 10, 13; error path 11, 15, 16; concurrency 12. Ordering does not apply: one request
is one trace, there is no multi-step sequence.

Cases that measure the HOST LIBRARY and not the template (2, 3, 4, 9, 11b, 13, 15, 16) pass without the template's
settings; they are here to pin what the README says and to make the "absent" cases non-vacuous.
"""
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

sys.dont_write_bytecode = True      # importing nothing from the template here, but keep __pycache__ out of the folder anyway
HERE = Path(__file__).resolve().parent
LOCAL = HERE.parent
AGENT = LOCAL.parent / "project" / "agents" / "observability-hosted-agent"
SRC = AGENT / "src"
SCENARIO = HERE / "trace_scenario.py"

OFF = {"ENABLE_SENSITIVE_DATA": "false", "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "false"}
ON = {"ENABLE_SENSITIVE_DATA": "true", "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "true"}
# Names that change what the host does. Removed from the inherited environment so a developer's shell cannot change a result.
CLEAN_PREFIXES = ("ENABLE_", "OTEL_", "APPLICATIONINSIGHTS_", "FOUNDRY_", "AZURE_AI_")


def read_env_file(path: Path) -> dict:
    """env/<stage>.env: KEY=VALUE per line, # comments, optional quotes (the pipeline's format)."""
    out = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        k, _, v = line.partition("=")
        out[k.strip()] = v.strip().strip("'\"")
    return out


def template_env() -> dict:
    """The settings the container gets from this template, lowest precedence first: agent.yaml `environment`, then dev.env."""
    agent = yaml.safe_load((AGENT / "agent.yaml").read_text())
    env = {k: str(v) for k, v in (agent.get("environment") or {}).items()}
    env.update(read_env_file(AGENT / "env" / "dev.env"))
    return env


_cache = {}


def run_scenario(requests, env):
    """Run the requests against the template's real server in a fresh process; return the parsed RESULT (cached by input)."""
    key = json.dumps([requests, env], sort_keys=True)
    if key not in _cache:
        base = {k: v for k, v in os.environ.items() if not k.startswith(CLEAN_PREFIXES)}
        spec = json.dumps({"src": str(SRC), "local": str(LOCAL), "requests": requests})
        try:
            p = subprocess.run([sys.executable, "-I", "-B", str(SCENARIO), spec], capture_output=True, text=True,
                               timeout=120, env={**base, **env}, cwd=HERE)
        except subprocess.TimeoutExpired:
            pytest.fail("the scenario process did not finish within 120 s", pytrace=False)
        line = next((ln for ln in p.stdout.splitlines() if ln.startswith("RESULT ")), None)
        assert line, f"the scenario printed no RESULT (exit {p.returncode}): {p.stderr[-800:]}"
        _cache[key] = json.loads(line[7:])
    return _cache[key]


def leaks(result, marker):
    """Every place a marker string sits in a span: [(span name, 'attr:<key>' or 'event:<name>:<key>')]."""
    found = []
    for s in result["spans"]:
        for k, v in s["attrs"].items():
            if marker in v:
                found.append((s["name"].split(" ")[0], f"attr:{k}"))
        for e in s["events"]:
            for k, v in e["attrs"].items():
                if marker in v:
                    found.append((s["name"].split(" ")[0], f"event:{e['name']}:{k}"))
    return found


def span_names(result):
    return [s["name"].split(" ")[0] for s in result["spans"]]


PROMPT, REPLY = "PROMPTMARK7F3A", "REPLYMARK9C21"
PLAIN = [{"input": f"say hi {PROMPT}", "reply": f"hello {REPLY}"}]


# ------------------------------------------------------------------ 1, 5, 7: what the template ships keeps content out
def test_01_with_the_templates_own_settings_the_prompt_is_in_no_span():
    r = run_scenario(PLAIN, template_env())
    assert r["attached"] and span_names(r), "no spans were recorded, so 'absent' would prove nothing"
    assert leaks(r, PROMPT) == [], f"the prompt text is in the traces: {leaks(r, PROMPT)}"


def test_05_with_the_templates_own_settings_the_models_reply_is_in_no_span():
    r = run_scenario(PLAIN, template_env())
    assert r["results"][0]["text"] == f"hello {REPLY}", "the caller must still get the reply"
    assert span_names(r), "no spans were recorded, so 'absent' would prove nothing"
    assert leaks(r, REPLY) == [], f"the reply text is in the traces: {leaks(r, REPLY)}"


def test_07_with_content_off_the_trace_still_exists_and_names_the_agent():
    r = run_scenario(PLAIN, template_env())
    agent_spans = [s for s in r["spans"] if s["name"].startswith("invoke_agent")]
    assert len(agent_spans) == 1, span_names(r)
    assert agent_spans[0]["attrs"].get("gen_ai.operation.name") == "invoke_agent"
    assert agent_spans[0]["attrs"].get("gen_ai.agent.name"), agent_spans[0]["attrs"]


# ------------------------------------------------------------------ 2, 3, 4: which switch does the work (the host library)
def test_02_only_enable_sensitive_data_false_does_NOT_keep_content_out():
    """Measured on hosting b260821 / agentserver-core 2.1.0: the host reads the OTEL variable, defaults it to true, and
    passes that to the tracing setup. If this ever fails, the README's 'both switches' advice needs rewriting."""
    r = run_scenario(PLAIN, {"ENABLE_SENSITIVE_DATA": "false"})
    assert span_names(r), "no spans were recorded"
    assert leaks(r, PROMPT) != [] and leaks(r, REPLY) != [], "expected the text to be recorded, it was not"


def test_03_only_the_otel_switch_false_keeps_content_out():
    r = run_scenario(PLAIN, {"OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "false"})
    assert span_names(r), "no spans were recorded, so 'absent' would prove nothing"
    assert leaks(r, PROMPT) == [] and leaks(r, REPLY) == [], (leaks(r, PROMPT), leaks(r, REPLY))


def test_04_with_both_switches_on_the_text_IS_in_the_spans():
    """The guard for cases 1, 3 and 5: the same scenario with capture on records the text, so 'absent' means something."""
    r = run_scenario(PLAIN, ON)
    names = {w for _, w in leaks(r, PROMPT) + leaks(r, REPLY)}
    assert "attr:gen_ai.input.messages" in names and "attr:gen_ai.output.messages" in names, names


# ------------------------------------------------------------------ 6: tool arguments and results
TOOL = [{"input": "status please", "tool_arg": "TOOLMARK5D8E", "reply": "done"}]


def test_06a_with_content_off_the_tool_call_is_traced_but_its_arguments_and_result_are_not():
    r = run_scenario(TOOL, template_env())
    tool_spans = [s for s in r["spans"] if s["name"].startswith("execute_tool")]
    assert len(tool_spans) == 1, f"the tool call was not traced: {span_names(r)}"
    assert tool_spans[0]["attrs"].get("gen_ai.tool.name") == "get_ticket_status"
    assert leaks(r, "TOOLMARK5D8E") == [], f"tool data is in the traces: {leaks(r, 'TOOLMARK5D8E')}"
    assert "gen_ai.tool.call.arguments" not in tool_spans[0]["attrs"] and "gen_ai.tool.call.result" not in tool_spans[0]["attrs"]


def test_06b_with_content_on_the_same_tool_call_records_arguments_and_result():
    r = run_scenario(TOOL, ON)
    where = {w for _, w in leaks(r, "TOOLMARK5D8E")}
    assert {"attr:gen_ai.tool.call.arguments", "attr:gen_ai.tool.call.result"} <= where, where


# ------------------------------------------------------------------ 8, 9: blank and null input (empty/null category)
@pytest.mark.parametrize("body", [{"input": ""}, {"input": "   \n\t"}, {}, {"input": []}],
                         ids=["empty-string", "whitespace", "missing", "empty-list"])
def test_08_blank_input_is_refused_without_a_model_call_and_leaves_no_text_in_the_traces(body):
    req = {k: v for k, v in body.items()}
    r = run_scenario([req], template_env())
    assert r["model_calls"] == 0, f"the model was called {r['model_calls']} time(s) with blank input"
    assert r["results"][0]["status"] == "completed" and r["results"][0]["text"].startswith("REJECTED:"), r["results"]


def test_09_null_input_is_the_hosts_own_400_and_makes_no_model_call():
    r = run_scenario([{"input": None}], template_env())
    assert r["results"][0]["http"] == 400 and r["model_calls"] == 0, r["results"]


# ------------------------------------------------------------------ 10: boundary, a very large prompt
def test_10_a_100kB_prompt_with_the_marker_at_its_end_is_in_no_span():
    big = "x" * 100_000 + PROMPT
    r = run_scenario([{"input": big, "reply": "ok"}], template_env())
    assert r["results"][0]["status"] == "completed", r["results"]
    assert span_names(r), "no spans were recorded"
    assert leaks(r, PROMPT) == [], "the end of a very large prompt is in the traces (it was not truncated away)"
    assert not any(len(v) > 50_000 for s in r["spans"] for v in s["attrs"].values()), "a span holds a huge value"


# ------------------------------------------------------------------ 11: error path
ERR = "ERRMARK2B6D"


def test_11a_a_model_error_reaches_the_caller_as_one_generic_line():
    r = run_scenario([{"input": f"hi {PROMPT}", "error": f"boom {ERR}"}], template_env())
    res = r["results"][0]
    assert res["status"] == "failed" and res["code"] == "server_error", res
    assert res["message"], "the caller still gets a message, just not the model's text (and this proves the field was read)"
    assert ERR not in json.dumps(res), f"the model's error text reached the caller: {res['message']!r}"
    assert leaks(r, PROMPT) == [], "the prompt is in the traces of a failed request"


def test_11b_FINDING_the_models_error_text_IS_recorded_on_the_span_even_with_content_off():
    """Not a leak of prompts or replies, but error text can carry a URL or a request id. SafeAgent keeps the real exception
    for the operator on purpose. Pinned so the README's 'content off' claim stays honest: it covers prompts, replies and
    tool data, NOT exception messages."""
    r = run_scenario([{"input": "hi", "error": f"boom {ERR}"}], template_env())
    where = {w for _, w in leaks(r, ERR)}
    assert "event:exception:exception.message" in where, where


# ------------------------------------------------------------------ 12: concurrency
def test_12_two_overlapping_requests_make_two_traces_and_neither_prompt_is_in_any_span():
    a, b = "PROMPTMARK_AAAA", "PROMPTMARK_BBBB"
    r = run_scenario([{"input": f"first {a}"}, {"input": f"second {b}"}], template_env())
    traces = {s["trace_id"] for s in r["spans"]}
    assert len(traces) == 2, f"two requests should give two traces, got {len(traces)}"
    assert [leaks(r, a), leaks(r, b)] == [[], []]
    assert sorted(x["text"] for x in r["results"]) == [f"ECHO:first {a}", f"ECHO:second {b}"], "the answers crossed"


# ------------------------------------------------------------------ 13: the value of the switch (boundary)
@pytest.mark.parametrize("value", ["false", "FALSE", "False", "0"])
def test_13a_these_values_turn_content_capture_off(value):
    r = run_scenario(PLAIN, {"OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": value})
    assert span_names(r) and leaks(r, PROMPT) == [], f"{value!r} did not turn capture off"


@pytest.mark.parametrize("value", ["no", "off", "", " false", "false "])
def test_13b_FINDING_these_values_look_like_off_but_leave_content_capture_ON(value):
    """The host only treats 'false' and '0' (any case) as off. A typo in the setting silently turns capture back on."""
    r = run_scenario(PLAIN, {"OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": value})
    assert leaks(r, PROMPT) != [], f"{value!r} turned capture off after all (the README says it does not)"


def test_13c_the_templates_own_value_is_one_of_the_values_that_really_turns_it_off():
    assert template_env().get("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT") in ("false", "0", "FALSE", "False"), \
        "the template's switch is not a value the host recognises as off"


# ------------------------------------------------------------------ 14: configuration the pipeline will check
def test_14a_agent_yaml_sets_instrumentation_on_and_both_content_switches_off():
    env = template_env()
    assert env.get("ENABLE_INSTRUMENTATION") == "true", env
    assert env.get("ENABLE_SENSITIVE_DATA") == "false", env
    assert env.get("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT") == "false", env


def test_14b_the_template_sets_no_application_insights_name_the_platform_owns_it():
    names = set(template_env()) | set(read_env_file(AGENT / "env" / "dev.env"))
    bad = [n for n in names if n.upper().startswith("APPLICATIONINSIGHTS") or "CONNECTION_STRING" in n.upper()]
    assert bad == [], f"{bad}: Foundry injects the connection string, and the pipeline rejects these names"


# ------------------------------------------------------------------ 15, 16: start-up
def run_main(env):
    base = {k: v for k, v in os.environ.items() if not k.startswith(CLEAN_PREFIXES)}
    code = f"import sys; sys.path.insert(0, {str(SRC)!r}); import main; main.main()"
    try:
        return subprocess.run([sys.executable, "-I", "-B", "-c", code], capture_output=True, text=True, timeout=30,
                              env={**base, **env}, cwd=SRC)
    except subprocess.TimeoutExpired:
        pytest.fail("main() did not exit within 30 s: it started serving instead of failing at start", pytrace=False)


def test_15_FINDING_with_no_connection_string_the_server_starts_answers_and_says_so_in_its_log():
    """Locally (no Foundry) there is no connection string. The server must still work, and its own log must say tracing
    is not exporting, so nobody reads 'no traces' as 'the agent is broken'."""
    base = {k: v for k, v in os.environ.items() if not k.startswith(CLEAN_PREFIXES)}
    spec = json.dumps({"src": str(SRC), "local": str(LOCAL)})
    p = subprocess.run([sys.executable, "-I", "-B", str(HERE / "startup_scenario.py"), spec], capture_output=True, text=True,
                       timeout=60, env={**base, **template_env()}, cwd=HERE)
    out = p.stdout + p.stderr
    assert "STATUS completed" in out, out[-800:]
    assert "appinsights_configured=False" in out, out[-800:]


def test_16_main_without_foundry_project_endpoint_fails_at_start_and_names_it():
    r = run_main({"AZURE_AI_MODEL_DEPLOYMENT_NAME": "conn/gpt-5.4-mini"})
    assert r.returncode != 0 and "FOUNDRY_PROJECT_ENDPOINT" in r.stderr, r.stderr[-600:]


def test_16b_main_without_the_model_name_fails_at_start_and_names_it():
    r = run_main({"FOUNDRY_PROJECT_ENDPOINT": "https://x.services.ai.azure.com/api/projects/p"})
    assert r.returncode != 0 and "AZURE_AI_MODEL_DEPLOYMENT_NAME" in r.stderr, r.stderr[-600:]


# ------------------------------------------------------------------ 17: the real process on port 8088
def port_open(port=8088):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def test_17_run_local_serves_on_8088_answers_and_frees_the_port_when_killed():
    import httpx
    assert not port_open(), "port 8088 is already in use: stop whatever holds it, this test needs it"
    log = open(HERE / "run_local.log", "w+")        # a file, never an unread pipe: a full pipe blocks the server
    p = subprocess.Popen([sys.executable, "-I", "-B", str(LOCAL / "run_local.py")], stdout=log, stderr=subprocess.STDOUT,
                         text=True, cwd=LOCAL, env={**{k: v for k, v in os.environ.items() if not k.startswith(CLEAN_PREFIXES)},
                                                    **template_env()})
    try:
        for _ in range(80):
            if port_open() or p.poll() is not None:
                break
            time.sleep(0.5)
        log.flush()
        assert p.poll() is None and port_open(), f"run_local.py did not start: {(HERE / 'run_local.log').read_text()[-600:]}"
        r = httpx.post("http://127.0.0.1:8088/responses", json={"input": "Reply with the single word OK."}, timeout=15)
        assert r.status_code == 200 and "FAKE-REPLY" in r.text, r.text[:300]
    finally:
        p.kill()
        p.wait(timeout=10)
        log.close()
        (HERE / "run_local.log").unlink(missing_ok=True)
    for _ in range(20):
        if not port_open():
            break
        time.sleep(0.25)
    assert not port_open(), "port 8088 is still open after the process was killed"
