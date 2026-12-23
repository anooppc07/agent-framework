"""Tests for the intermediate/prompt-mcp-tool template (Task 1.3).

Each test copies this template to a temp folder, makes one change, and runs the platform's REAL offline `validate`
(through check_template) from a real agent-deployment checkout, whose path is in AGENT_DEPLOYMENT_DIR.
No mocks. Without AGENT_DEPLOYMENT_DIR a test FAILS: a silent skip would look like a pass.

Concurrency: not applicable. check_template uses a fresh temp copy of the checkout per call and shares nothing.
"""
import json
import os
import shutil
import sys
from pathlib import Path

import pytest
import yaml

TEMPLATE = Path(__file__).resolve().parents[1]               # Python/PromptAgent/intermediate/mcp-tool
sys.path.insert(0, str(TEMPLATE.parents[3] / "_shared"))      # _shared
import check_platform_templates as chk  # noqa: E402

AGENT = "project/agents/mcp-prompt-agent"
TOOL = "project/tools/example-tool"
ADDITIONS = "project/project-additions.yaml"


@pytest.fixture(scope="session")
def ad() -> Path:
    d = os.environ.get("AGENT_DEPLOYMENT_DIR", "")
    if not d or not (Path(d) / "scripts" / "agent_pipeline.py").is_file():
        pytest.fail("set AGENT_DEPLOYMENT_DIR to an agent-deployment checkout: these tests run its real validate",
                    pytrace=False)
    return Path(d)


@pytest.fixture
def t(tmp_path) -> Path:
    """A throwaway copy of this template (local/ is not part of what a client copies)."""
    dest = tmp_path / "intermediate" / "prompt-mcp-tool"
    shutil.copytree(TEMPLATE, dest, ignore=shutil.ignore_patterns("local", "__pycache__"))
    return dest


def target(t: Path, rel: str) -> Path:
    p = t / rel
    assert p.is_file(), f"the template has no {rel}"
    return p


def edit(t: Path, rel: str, old: str, new: str) -> None:
    """Change a file of the template. Fails if `old` is absent, so a mutation can never silently do nothing."""
    s = target(t, rel).read_text(encoding="utf-8")
    assert old in s, f"{rel} has no {old!r}: this test's mutation would change nothing"
    target(t, rel).write_text(s.replace(old, new), encoding="utf-8", newline="\n")


def findings(t: Path, ad: Path) -> str:
    return "\n".join(chk.check_template(t, ad))


# B1. golden path
def test_b1_the_template_as_shipped_has_no_findings(t, ad):
    assert chk.check_template(t, ad) == []


# B2. error path: the agent allows a tool the MCP server does not expose through the gateway
def test_b2_allowed_tools_naming_an_unexposed_tool_is_reported(t, ad):
    edit(t, f"{AGENT}/agent.yaml", "allowed_tools: [microsoft_docs_search]", "allowed_tools: [microsoft_code_sample_search]")
    assert "not exposed" in findings(t, ad)


# B3. error path: approval can only be skipped for read tools
def test_b3_require_approval_never_over_a_write_tool_is_reported(t, ad):
    edit(t, f"{TOOL}/tool.yaml", "- name: microsoft_docs_search\n    impact: read", "- name: microsoft_docs_search\n    impact: write")
    assert "require_approval never is for read tools only" in findings(t, ad)


# B4. the tool must be listed in the project's tools.use, which a client merges by hand from project-additions.yaml
def test_b4_the_tool_missing_from_tools_use_is_reported(t, ad):
    target(t, ADDITIONS).unlink()
    assert "tools.use first" in findings(t, ad)


# B5. a tool is always available to its owner's own project
def test_b5_shared_with_the_owners_own_project_is_reported(t, ad):
    edit(t, f"{TOOL}/tool.yaml", "shared_with: []", "shared_with: [<project>]")
    assert "shared_with lists the owner's own Foundry project" in findings(t, ad)


# B6, B9. the tool's own tests: at least one call that works, and a refusal only for a tool that is NOT exposed
def test_b6_tool_tests_without_an_expect_called_are_reported(t, ad):
    edit(t, f"{TOOL}/tests.yaml", "expect: called", "expect: refused")
    assert "expect: called" in findings(t, ad)


def test_b9_a_refused_test_for_an_exposed_tool_is_reported(t, ad):
    edit(t, f"{TOOL}/tests.yaml", "tool: microsoft_code_sample_search", "tool: microsoft_docs_fetch")
    assert "expect called for an exposed tool, refused for any other" in findings(t, ad)


# B7. boundary: the backend URL is an https endpoint without a trailing slash
@pytest.mark.parametrize("url", ["https://learn.microsoft.com/api/mcp/", "http://learn.microsoft.com/api/mcp"],
                         ids=["trailing-slash", "http"])
def test_b7_a_bad_backend_url_is_reported(t, ad, url):
    edit(t, f"{TOOL}/tool.yaml", "url: https://learn.microsoft.com/api/mcp", f"url: {url}")
    assert "backend.url must be the https MCP endpoint" in findings(t, ad)


# B8. empty input: a tool that exposes nothing
def test_b8_a_tool_that_exposes_nothing_is_reported(t, ad):
    s = target(t, f"{TOOL}/tool.yaml").read_text(encoding="utf-8")
    head = s.split("tools:\n", 1)[0]
    tail = s.split("gateway:\n", 1)[1]
    target(t, f"{TOOL}/tool.yaml").write_text(head + "tools: []\n\ngateway:\n" + tail, encoding="utf-8", newline="\n")
    assert "tools must list the exposed MCP tools" in findings(t, ad)


# B10 to B13. `tools-match` fails an answer that skipped the tool. The platform's tools_match.py scores a row with no
# expected.tools as 1.0, so the evaluator alone checks nothing: the rows must name the tool. `validate` and the check read
# neither (removing the evaluator AND its gate line, or every `expected`, was not noticed before these tests).
EVALS = f"{AGENT}/evals.yaml"
GOLDEN = f"{AGENT}/eval/golden.jsonl"


def golden_rows(t: Path) -> list[dict]:
    return [json.loads(x) for x in target(t, GOLDEN).read_text(encoding="utf-8").splitlines() if x.strip()]


def expected_tools(row: dict) -> list:
    return (row.get("expected") or {}).get("tools") or []


def test_b10_tools_match_is_an_evaluator_with_a_gate_line(t):
    cfg = yaml.safe_load(target(t, EVALS).read_text(encoding="utf-8"))
    ev = next((e for e in cfg.get("evaluators") or [] if e.get("name") == "tools-match"), None)
    assert ev is not None, "evals.yaml lists no evaluator named tools-match"
    assert (ev.get("type"), ev.get("ref"), ev.get("threshold")) == ("code", "platform-tools-match", 1.0), ev
    assert ((cfg.get("gate") or {}).get("min_pass_rate") or {}).get("tools-match") == 1.0, "no gate line tools-match: 1.0"


def test_b11_every_row_that_needs_the_tool_names_it(t):
    rows = [r for r in golden_rows(t) if not r["id"].startswith("off-topic")]
    assert rows, "no on-topic golden row"
    bare = [r["id"] for r in rows if not expected_tools(r)]
    assert not bare, f"rows with no expected.tools score 1.0 whatever the agent did: {bare}"


def test_b12_expected_tools_are_tools_the_agent_may_call(t):
    agent = yaml.safe_load(target(t, f"{AGENT}/agent.yaml").read_text(encoding="utf-8"))
    allowed = {n for x in agent.get("tools") or [] for n in x.get("allowed_tools") or []}
    wanted = {n for r in golden_rows(t) for n in expected_tools(r)}
    assert wanted, "no golden row expects any tool"
    assert wanted <= allowed, f"expected.tools names {sorted(wanted - allowed)}, which allowed_tools {sorted(allowed)} does not list"


def test_b13_the_off_topic_row_does_not_expect_a_tool(t):
    off = [r for r in golden_rows(t) if r["id"].startswith("off-topic")]
    assert off, "no off-topic golden row: a refusal would be failed for not calling the tool"
    wrong = [r["id"] for r in off if expected_tools(r)]
    assert not wrong, f"off-topic rows that expect a tool: {wrong}"
