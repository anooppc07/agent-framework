"""Tests for check_platform_templates.py (Task 1.1).

No mocks. Each test builds a small template under tmp_path and runs the platform's REAL offline `validate` from a
real agent-deployment checkout, whose path is in AGENT_DEPLOYMENT_DIR. Without it a test FAILS (it does not skip):
a silent skip would look like a pass.

Concurrency: not applicable. The check is single-process and uses a fresh temp copy per template; case 13 covers
ordering and isolation between templates.
"""
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_platform_templates as chk  # noqa: E402

AGENT = "demo-agent"
A = f"project/agents/{AGENT}"          # the agent folder, relative to a template


@pytest.fixture(scope="session")
def ad() -> Path:
    d = os.environ.get("AGENT_DEPLOYMENT_DIR", "")
    if not d or not (Path(d) / "scripts" / "agent_pipeline.py").is_file():
        pytest.fail("set AGENT_DEPLOYMENT_DIR to an agent-deployment checkout: these tests run its real validate",
                    pytrace=False)
    return Path(d)


# ----------------------------------------------------------------------------- a minimal valid template
PROMPT_YAML = """\
name: demo-agent
display_name: Demo agent
description: A test agent.
owner: test-team
model: <connection>/gpt-5.4-mini
instructions_file: instructions.md
access: [gateway]
gateway:
  rate_limit_per_minute: 30
  quota_per_day: 500
pii:
  mode: off
docs_file: docs.md
tests_file: tests.yaml
evals_file: evals.yaml
"""

HOSTED_YAML = """\
name: demo-agent
kind: hosted
display_name: Demo agent
description: A test agent.
owner: test-team
model: <connection>/gpt-5.4-mini
access: [gateway]
container:
  source_dir: src
  dockerfile: Dockerfile
cpu: "0.5"
memory: 1Gi
protocols:
  - protocol: responses
    version: 2.0.0
environment:
  PYTHONNOUSERSITE: "1"
  ENABLE_SENSITIVE_DATA: "false"
  OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT: "false"
gateway:
  rate_limit_per_minute: 30
  quota_per_day: 500
pii:
  mode: off
docs_file: docs.md
tests_file: tests.yaml
evals_file: evals.yaml
"""

EVALS_YAML = """\
schema: 2
judge_model: <connection>/gpt-5.4-mini
datasets:
  - {name: demo-agent-golden, version: "1", path: eval/golden.jsonl}
evaluators:
  - {name: relevance, type: builtin, ref: builtin.relevance}
  - {name: on-topic, type: prompt, ref: demo-agent-on-topic, source: eval/prompt/on-topic.md, threshold: 4}
gate:
  min_pass_rate: {default: 0.8}
  max_regression: 0.2
"""

ON_TOPIC = 'Rate the answer 1 to 5.\nQuestion: {{query}}\nAnswer: {{response}}\nOutput JSON: {"result": 5, "reason": "x"}\n'

# The platform sample's own shape (projects/models-demo/agents/basic-code-agent/src/main.py): the model name goes
# through a variable, and AI_GATEWAY_URL is a platform variable that must NOT be mistaken for an old GATEWAY_* one.
GOOD_CALL = """FoundryChatClient(
        project_endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"],
        model=model_name,
        credential=None,
    )"""
MAIN_TMPL = """import os
from agent_framework.foundry import FoundryChatClient


def main():
    print(os.getenv("AI_GATEWAY_URL", "-"))
    model_name = os.getenv("AZURE_AI_MODEL_DEPLOYMENT_NAME")
    client = {call}
    return client
"""


def main_with(call: str) -> str:
    return MAIN_TMPL.replace("{call}", call)


MAIN_PY = main_with(GOOD_CALL)

# A real, minimal project and the lock `uv lock` wrote for it (uv 0.13.13), so rule (j) has something true to check.
PYPROJECT = '[project]\nname = "demo-agent"\nversion = "0.1.0"\nrequires-python = ">=3.13"\ndependencies = []\n'
UV_LOCK = ('version = 1\nrevision = 5\nrequires-python = ">=3.13"\n\n[[package]]\nname = "demo-agent"\n'
           'version = "0.1.0"\nsource = { virtual = "." }\n')


def w(root: Path, rel: str, text: str) -> None:
    """Write text with LF line endings on every platform (Path.write_text would give CRLF on Windows)."""
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")


def edit(t: Path, rel: str, old: str, new: str) -> None:
    """Change a file of a built template. Fails if `old` is absent, so a mutation can never silently do nothing."""
    s = (t / rel).read_text(encoding="utf-8")
    assert old in s, f"{rel} has no {old!r}: this test's mutation would change nothing"
    w(t, rel, s.replace(old, new))


def make_template(root: Path, name: str, kind: str = "prompt", *, env: str = "LOG_LEVEL=INFO\n",
                  readme: str = "# Template\n", main_py: str = MAIN_PY, golden: list | None = None,
                  src_extra: dict | None = None, group: str | None = None) -> Path:
    """A minimal valid template at root/<group>/<name> (group defaults to the kind), laid out the way the platform deploys it."""
    t = root / (group or kind) / name
    rows = golden or [{"id": f"row-{i}", "query": f"Question {i}?", "ground_truth": f"Answer {i}.",
                       "tags": ["golden", "synthetic"]} for i in (1, 2, 3)]
    w(t, "README.md", readme)
    w(t, f"{A}/agent.yaml", HOSTED_YAML if kind == "hosted" else PROMPT_YAML)
    w(t, f"{A}/docs.md", "Answers test questions. Callers need the role agent.<project>.demo-agent.\n")
    w(t, f"{A}/tests.yaml", '- input: "Reply with the single word OK."\n  must_contain_any: ["OK"]\n')
    w(t, f"{A}/evals.yaml", EVALS_YAML)
    w(t, f"{A}/eval/golden.jsonl", "".join(json.dumps(r) + "\n" for r in rows))
    w(t, f"{A}/eval/prompt/on-topic.md", ON_TOPIC)
    if kind == "prompt":
        w(t, f"{A}/instructions.md", "You answer short test questions in one sentence.\n")
    else:
        w(t, f"{A}/env/dev.env", env)
        src = {"Dockerfile": "FROM python:3.13-slim\n", ".dockerignore": ".env\n", "pyproject.toml": PYPROJECT,
               "uv.toml": "system-certs = true\n", "uv.lock": UV_LOCK, "main.py": main_py, **(src_extra or {})}
        for rel, text in src.items():
            w(t, f"{A}/src/{rel}", text)
    return t


def joined(findings: list[str]) -> str:
    return "\n".join(findings)


def streams(capsys) -> str:
    out = capsys.readouterr()
    return out.out + out.err


def tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(root).as_posix().encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def run_main(root: Path, ad: Path, capsys) -> tuple[int, str]:
    code = chk.main([str(root), "--agent-deployment", str(ad)])
    return code, streams(capsys)


# ----------------------------------------------------------------------------- 1 to 4: what the platform's validate says
@pytest.mark.parametrize("kind", ["prompt", "hosted"])
def test_01_clean_template_has_no_findings(tmp_path, ad, kind):
    t = make_template(tmp_path, "clean-one", kind)
    assert chk.check_template(t, ad) == []


def test_02_missing_docs_md_is_reported(tmp_path, ad):
    t = make_template(tmp_path, "no-docs")
    (t / A / "docs.md").unlink()
    assert "docs.md" in joined(chk.check_template(t, ad))


@pytest.mark.parametrize("model", ["<connection>/gpt-9", "other-connection/gpt-5.4-mini"])
def test_03_model_must_be_connection_slash_an_allowed_model(tmp_path, ad, model):
    t = make_template(tmp_path, "bad-model")
    edit(t, f"{A}/agent.yaml", "model: <connection>/gpt-5.4-mini", f"model: {model}")
    assert "must be one of" in joined(chk.check_template(t, ad))


def test_04_hosted_agent_without_dockerignore_is_reported(tmp_path, ad):
    t = make_template(tmp_path, "no-ignore", "hosted")
    (t / A / "src" / ".dockerignore").unlink()
    assert ".dockerignore" in joined(chk.check_template(t, ad))


# ----------------------------------------------------------------------------- 5 and 6: rules (a) and (b)
@pytest.mark.parametrize("rel, line", [
    ("src/main.py", 'URL = os.environ["GATEWAY_MODELS_BASE_URL"]\n'),
    ("env/dev.env", "GATEWAY_MODELS_BASE_URL=http://x\n"),
])
def test_05_old_gateway_variable_is_rule_a(tmp_path, ad, rel, line):
    t = make_template(tmp_path, "old-gateway", "hosted")
    w(t, f"{A}/{rel}", (t / A / rel).read_text(encoding="utf-8") + line)
    text = joined(chk.check_template(t, ad))
    assert "rule (a)" in text and rel in text


@pytest.mark.parametrize("call", [
    'FoundryChatClient(endpoint="https://x")',
    'FoundryChatClient(project_endpoint="https://x.services.ai.azure.com", model=model_name)',
    'FoundryChatClient(project_endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"], model="gpt-5.4-mini")',
], ids=["wrong-keyword", "literal-endpoint", "literal-model"])
def test_06_foundry_client_built_from_anything_else_is_rule_b(tmp_path, ad, call):
    t = make_template(tmp_path, "bad-client", "hosted", main_py=main_with(call))
    text = joined(chk.check_template(t, ad))
    assert "rule (b)" in text and "src/main.py" in text


# ----------------------------------------------------------------------------- 7 to 9: the command line
def test_07_empty_directory_is_nothing_to_check(tmp_path, ad, capsys):
    code, out = run_main(tmp_path, ad, capsys)
    assert code == 2 and "nothing to check" in out and "Traceback" not in out


def test_07_folder_without_project_is_nothing_to_check(tmp_path, ad, capsys):
    w(tmp_path, "prompt/no-project/README.md", "# only a readme, no project/ folder\n")
    code, out = run_main(tmp_path, ad, capsys)
    assert code == 2 and "nothing to check" in out and "Traceback" not in out


@pytest.mark.parametrize("state", ["empty", "missing"])
def test_08_agent_deployment_that_is_not_a_checkout(tmp_path, capsys, state):
    root = tmp_path / "templates"
    make_template(root, "clean-one")
    bad = tmp_path / "not-a-checkout"
    if state == "empty":
        bad.mkdir()
    code = chk.main([str(root), "--agent-deployment", str(bad)])
    out = streams(capsys)
    assert code == 2 and "agent_pipeline.py" in out and "Traceback" not in out


def test_09_a_run_does_not_modify_the_checkout(tmp_path, ad, capsys):
    make_template(tmp_path, "clean-one")
    before = tree_hash(ad)
    code, _ = run_main(tmp_path, ad, capsys)
    assert code == 0                     # the run really happened (the stub returns 1)
    assert tree_hash(ad) == before


# ----------------------------------------------------------------------------- 10, 16: rule (c), secret-looking env values
HEX64 = "0123456789abcdef" * 4


def test_10_pepper_with_a_64_hex_value_in_env_is_rule_c(tmp_path, ad):
    t = make_template(tmp_path, "pepper-in-env", "hosted", env=f"SCOPE_HASH_PEPPER={HEX64}\n")
    text = joined(chk.check_template(t, ad))
    assert "rule (c)" in text and "dev.env" in text and "SCOPE_HASH_PEPPER" in text
    assert HEX64 not in text            # a finding must never print the suspected secret into a log


def test_10_pepper_with_a_5_character_value_is_not_flagged(tmp_path, ad):
    t = make_template(tmp_path, "short-pepper", "hosted", env="SCOPE_HASH_PEPPER=local\n")
    assert chk.check_template(t, ad) == []


@pytest.mark.parametrize("value, flagged", [
    ("0123456789abcdef" * 2, True),            # 32 hex: the boundary, flagged
    (("0123456789abcdef" * 2)[:31], False),    # 31 hex: one short, not flagged
    ("Ab1+/Ab1+/Ab1+/Ab1+/Ab1+/Ab1+/Ab", True),  # 32 base64 characters
], ids=["32-hex", "31-hex", "32-base64"])
def test_16_the_length_boundary_of_rule_c_is_32(tmp_path, ad, value, flagged):
    assert len(value) in (31, 32)
    t = make_template(tmp_path, "boundary", "hosted", env=f"SCOPE_HASH_PEPPER={value}\n")
    findings = chk.check_template(t, ad)
    if flagged:
        assert "rule (c)" in joined(findings)
    else:
        assert findings == []           # not just "no rule (c)": a stub that returns ["TODO"] must not pass


# ----------------------------------------------------------------------------- 11, 17: rule (d), synthetic golden rows
def _rows(second: dict) -> list[dict]:
    good = {"query": "Q?", "ground_truth": "A.", "tags": ["golden", "synthetic"]}
    return [{"id": "r1", **good}, {"id": "r2", **second}, {"id": "r3", **good}]


@pytest.mark.parametrize("second", [
    {"query": "Q?", "ground_truth": "A."},                                  # no tags at all
    {"query": "Q?", "ground_truth": "A.", "tags": ["golden"]},             # tagged, but not synthetic
], ids=["no-tags", "not-synthetic"])
def test_11_golden_row_without_the_synthetic_tag_is_rule_d(tmp_path, ad, second):
    t = make_template(tmp_path, "untagged", golden=_rows(second))
    text = joined(chk.check_template(t, ad))
    assert "rule (d)" in text and "golden.jsonl:2" in text
    assert "golden.jsonl:1" not in text and "golden.jsonl:3" not in text     # only the row that is wrong


def test_17_a_malformed_golden_line_is_reported_not_a_traceback(tmp_path, ad):
    t = make_template(tmp_path, "bad-json")
    g = t / A / "eval" / "golden.jsonl"
    lines = g.read_text(encoding="utf-8").splitlines()
    lines[1] = '{"id": "r2", "query": '
    w(t, f"{A}/eval/golden.jsonl", "\n".join(lines) + "\n")
    assert "golden.jsonl:2" in joined(chk.check_template(t, ad))             # raises JSONDecodeError if rule (d) is unguarded


# ----------------------------------------------------------------------------- 12: CRLF
def _to_crlf(root: Path) -> None:
    for p in root.rglob("*"):
        if p.is_file():
            p.write_bytes(p.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))


@pytest.mark.parametrize("kind", ["prompt", "hosted"])
def test_12_a_template_saved_with_crlf_still_checks_clean(tmp_path, ad, kind):
    t = make_template(tmp_path, "crlf", kind, env="LOG_LEVEL=INFO\nAZURE_COSMOS_ENDPOINT=https://x.documents.azure.com:443/\n",
                      readme="# T\n\n**First run fails by design.** x\n")
    _to_crlf(t)
    assert b"\r\n" in (t / A / "agent.yaml").read_bytes()
    assert chk.check_template(t, ad) == []


# ----------------------------------------------------------------------------- 13: ordering and isolation
@pytest.mark.parametrize("bad, good", [("tpl-aaa", "tpl-zzz"), ("tpl-zzz", "tpl-aaa")], ids=["bad-first", "bad-last"])
def test_13_only_the_bad_template_is_named_and_the_exit_is_1(tmp_path, ad, capsys, bad, good):
    make_template(tmp_path, good)
    b = make_template(tmp_path, bad)
    (b / A / "docs.md").unlink()
    code, out = run_main(tmp_path, ad, capsys)
    assert code == 1 and bad in out and good not in out


def test_13_two_clean_templates_exit_0(tmp_path, ad, capsys):
    make_template(tmp_path, "tpl-aaa")
    make_template(tmp_path, "tpl-zzz", "hosted")
    assert run_main(tmp_path, ad, capsys)[0] == 0


# ----------------------------------------------------------------------------- 14: rule (f), drift from _shared/shared-session-common
COMMON = "def helper():\n    return 1\n"


def _with_common(tmp_path: Path, copy: str | None) -> Path:
    w(tmp_path, "_shared/shared-session-common/store.py", COMMON)
    return make_template(tmp_path, "tpl-shared", "hosted", src_extra=None if copy is None else {"store.py": copy})


def test_14_a_drifted_copy_is_rule_f(tmp_path, ad):
    text = joined(chk.check_template(_with_common(tmp_path, COMMON + "# edited\n"), ad))
    assert "rule (f)" in text and "store.py" in text


@pytest.mark.parametrize("copy", [COMMON, None], ids=["identical-copy", "no-copy"])
def test_14_an_identical_copy_or_no_copy_is_not_flagged(tmp_path, ad, copy):
    assert chk.check_template(_with_common(tmp_path, copy), ad) == []


# ----------------------------------------------------------------------------- 15: rule (e), the first-run line
LINE = "**First run fails by design.**"


@pytest.mark.parametrize("env, readme, flagged", [
    ("AZURE_COSMOS_ENDPOINT=https://x.documents.azure.com:443/\n", "# T\n", True),
    ("REDIS_HOST=redis.example\n", "# T\n", True),
    ("AZURE_COSMOS_ENDPOINT=https://x.documents.azure.com:443/\n", "# T\n\nFirst run fails by design.\n", True),
    ("AZURE_COSMOS_ENDPOINT=https://x.documents.azure.com:443/\n", f"# T\n\n{LINE} The identity does not exist yet.\n", False),
    ("LOG_LEVEL=INFO\n", "# T\n", False),
], ids=["cosmos-no-line", "redis-no-line", "line-not-bold", "cosmos-with-line", "no-state-no-line"])
def test_15_state_in_env_needs_the_first_run_line_in_the_readme(tmp_path, ad, env, readme, flagged):
    t = make_template(tmp_path, "stateful", "hosted", env=env, readme=readme)
    findings = chk.check_template(t, ad)
    if flagged:
        assert "rule (e)" in joined(findings)
    else:
        assert findings == []           # not just "no rule (e)": a stub that returns ["TODO"] must not pass


# ----------------------------------------------------------------------------- Task 1.3, part A: project-additions.yaml
# A template that needs project-level settings (a tool in tools.use, a second model) ships them in
# project/project-additions.yaml. The check merges them into the fixture project.yaml: mappings are merged key by
# key, lists are appended, a scalar replaces the fixture's value.
TOOL_YAML = """\
name: example-tool
display_name: Example tool
description: A test tool.
owner: test-team
type: mcp
backend:
  url: https://learn.microsoft.com/api/mcp
  auth: none
tools:
  - name: search
    impact: read
gateway:
  rate_limit_per_minute: 60
shared_with: []
docs_file: docs.md
tests_file: tests.yaml
"""
TOOL_TESTS = '- input: "Search for something."\n  tool: search\n  expect: called\n  must_contain_any: ["x"]\n'
AGENT_TOOLS = "tools:\n  - tool: example-tool\n    allowed_tools: [search]\n    require_approval: never\n"
USE_TOOL = "tools:\n  use:\n    - <project>/example-tool\n"


def with_tool(t: Path) -> Path:
    """Give a prompt template its own tool and an agent that uses it. tools.use is NOT set here: that is the additions' job."""
    w(t, "project/tools/example-tool/tool.yaml", TOOL_YAML)
    w(t, "project/tools/example-tool/docs.md", "A test tool for agent builders.\n")
    w(t, "project/tools/example-tool/tests.yaml", TOOL_TESTS)
    w(t, f"{A}/agent.yaml", (t / A / "agent.yaml").read_text(encoding="utf-8") + AGENT_TOOLS)
    return t


def test_a1_a_tool_listed_only_in_the_additions_is_merged_into_tools_use(tmp_path, ad):
    t = with_tool(make_template(tmp_path, "tpl-tool"))
    w(t, "project/project-additions.yaml", USE_TOOL)
    assert chk.check_template(t, ad) == []


def test_a1_the_same_template_without_the_additions_names_the_missing_tools_use(tmp_path, ad):
    """The control for a1: without the additions the platform refuses the agent, so a1 passing is the merge's doing."""
    t = with_tool(make_template(tmp_path, "tpl-tool"))
    assert "tools.use first" in joined(chk.check_template(t, ad))


def test_a2_lists_are_appended_not_replaced(tmp_path, ad):
    """The agent runs on the model the additions add; its judge stays on the fixture's own. Both must be allowed."""
    t = make_template(tmp_path, "tpl-models")
    edit(t, f"{A}/agent.yaml", "model: <connection>/gpt-5.4-mini", "model: <connection>/gpt-5.4")
    w(t, "project/project-additions.yaml",
      "models:\n  allowed:\n    - name: gpt-5.4\n      tokens_per_minute: 20000\n      tokens_per_day: 2000000\n")
    assert chk.check_template(t, ad) == []


def test_a3_an_empty_additions_file_changes_nothing(tmp_path, ad):
    """NOT a red: it passes before the merge exists. It guards the merge against yaml.safe_load("") returning None."""
    t = make_template(tmp_path, "tpl-empty")
    w(t, "project/project-additions.yaml", "")
    assert chk.check_template(t, ad) == []


@pytest.mark.parametrize("text", ["tools: [unclosed\n  - x\n", "- a\n- b\n"], ids=["invalid-yaml", "top-level-list"])
def test_a4_unusable_additions_are_a_finding_not_a_traceback(tmp_path, ad, text):
    t = make_template(tmp_path, "tpl-bad-additions")
    w(t, "project/project-additions.yaml", text)
    assert "project-additions.yaml" in joined(chk.check_template(t, ad))


def test_a5_a_scalar_replaces_the_fixture_value_and_a_mapping_is_merged_key_by_key(tmp_path, ad):
    t = make_template(tmp_path, "tpl-scalar")
    w(t, "project/project-additions.yaml", "gateway:\n  rate_limit_per_minute: 0\n")
    text = joined(chk.check_template(t, ad))
    assert "rate_limit_per_minute must be a positive integer" in text      # the scalar replaced 60
    assert "gateway.path" not in text                                      # gateway.path survived: a merge, not a replace


# ----------------------------------------------------------------------------- Task 1.4, part A: the skills step
# A template with project/skills/ is also run through the platform's skills_pipeline.py validate, scan and
# test-scripts. test-scripts isolates each script with `unshare -rn` (Linux only), so these tests need Linux or WSL:
# where unshare is missing they FAIL with a message instead of skipping, because a skip would look like a pass.
SKILL = "demo-skill"
S = f"project/skills/{SKILL}"
SKILL_MD = """\
---
name: demo-skill
description: Doubles a number. Use when the user gives a number and asks for twice its value.
---
# Demo skill

1. Read the rule in `references/rule.md`.
2. Run `scripts/double.py --n <number>`; it prints JSON with `result`.
3. Reply with the result.
"""
SKILL_SCRIPT = """\
import argparse
import json
import sys

p = argparse.ArgumentParser()
p.add_argument("--n", type=float)
a = p.parse_args()
if a.n is None:
    sys.exit(2)
print(json.dumps({"result": a.n * 2}))
"""
SKILL_TESTS = """\
tests:
  - input: "Double 21."
    must_contain_any: ["42"]
scripts:
  - run: python scripts/double.py --n 21
    expect_contains: '"result": 42.0'
"""


@pytest.fixture
def needs_unshare():
    import shutil
    if not shutil.which("unshare"):
        pytest.fail("the platform's test-scripts needs `unshare` (Linux or WSL). Run these tests under WSL: a skip "
                    "would look like a pass", pytrace=False)


def with_skill(t: Path, *, skill_md: str = SKILL_MD, script: str = SKILL_SCRIPT, tests: str | None = SKILL_TESTS) -> Path:
    w(t, f"{S}/SKILL.md", skill_md)
    w(t, f"{S}/references/rule.md", "Twice the number.\n")
    w(t, f"{S}/scripts/double.py", script)
    if tests is not None:
        w(t, f"{S}/tests.yaml", tests)
    return t


def test_a_s1_a_valid_skill_with_a_script_and_passing_script_tests_is_clean(tmp_path, ad, needs_unshare):
    assert chk.check_template(with_skill(make_template(tmp_path, "tpl-skill")), ad) == []


def test_a_s2_a_template_without_skills_does_not_run_the_skills_commands(tmp_path, ad, needs_unshare, monkeypatch):
    """Empty input. The three commands are counted, not guessed: a template with no project/skills/ must run none."""
    ran = []
    real = chk.subprocess.run
    monkeypatch.setattr(chk.subprocess, "run", lambda cmd, *a, **k: (ran.append(cmd), real(cmd, *a, **k))[1])
    assert chk.check_template(make_template(tmp_path, "tpl-no-skill"), ad) == []
    assert not any("skills_pipeline.py" in " ".join(map(str, c)) for c in ran)


def test_a_s3_a_script_not_named_in_skill_md_is_reported(tmp_path, ad, needs_unshare):
    t = with_skill(make_template(tmp_path, "tpl-skill"))
    edit(t, f"{S}/SKILL.md", "2. Run `scripts/double.py --n <number>`; it prints JSON with `result`.", "2. Run the script.")
    text = joined(chk.check_template(t, ad))
    assert "double.py" in text and "not mentioned in SKILL.md" in text


def test_a_s4_front_matter_name_different_from_the_folder_is_reported(tmp_path, ad, needs_unshare):
    t = with_skill(make_template(tmp_path, "tpl-skill"))
    edit(t, f"{S}/SKILL.md", "name: demo-skill", "name: other-skill")
    assert "front matter name must be the folder name" in joined(chk.check_template(t, ad))


def test_a_s5_a_skill_without_tests_yaml_is_reported(tmp_path, ad, needs_unshare):
    t = with_skill(make_template(tmp_path, "tpl-skill"), tests=None)
    assert "tests.yaml needs at least one test" in joined(chk.check_template(t, ad))


def test_a_s6_a_script_that_makes_a_network_call_is_reported_from_scan(tmp_path, ad, needs_unshare):
    """scan prints its findings to STDOUT (::error::...), not stderr, so the check must read both."""
    t = with_skill(make_template(tmp_path, "tpl-skill"), script="import requests\n" + SKILL_SCRIPT)
    text = joined(chk.check_template(t, ad))
    assert "network-call" in text and "double.py" in text


def test_a_s7_a_script_test_whose_output_does_not_match_is_reported(tmp_path, ad, needs_unshare):
    t = with_skill(make_template(tmp_path, "tpl-skill"))
    edit(t, f"{S}/tests.yaml", "expect_contains: '\"result\": 42.0'", "expect_contains: '\"result\": 99'")
    text = joined(chk.check_template(t, ad))
    assert "double.py --n 21" in text and "exit 0" in text


@pytest.mark.parametrize("run, expect, ok", [
    ("python scripts/double.py", "expect_exit: 2", True),          # no --n: the script exits 2, as the test expects
    ("python scripts/double.py --n 1", "expect_exit: 2", False),    # exits 0, the test expects 2
], ids=["exit-2-expected-and-got", "exit-2-expected-got-0"])
def test_a_s8_the_expected_exit_code_is_checked_both_ways(tmp_path, ad, needs_unshare, run, expect, ok):
    tests = f"tests:\n  - input: x\n    must_contain_any: [x]\nscripts:\n  - run: {run}\n    {expect}\n"
    findings = chk.check_template(with_skill(make_template(tmp_path, "tpl-skill"), tests=tests), ad)
    if ok:
        assert findings == []
    else:
        assert "double.py --n 1" in joined(findings)


def test_a_s9_tests_without_scripts_do_not_crash_test_scripts(tmp_path, ad, needs_unshare):
    """NOT a red: likely passes before the skills step exists. It guards the step against a skill with no script tests."""
    tests = 'tests:\n  - input: "Double 21."\n    must_contain_any: ["42"]\n'
    assert chk.check_template(with_skill(make_template(tmp_path, "tpl-skill"), tests=tests), ad) == []


def test_a_s10_only_the_template_with_the_bad_skill_is_named(tmp_path, ad, needs_unshare, capsys):
    with_skill(make_template(tmp_path, "tpl-good"))
    bad = with_skill(make_template(tmp_path, "tpl-bad"))
    edit(bad, f"{S}/SKILL.md", "name: demo-skill", "name: other-skill")
    code, out = run_main(tmp_path, ad, capsys)
    assert code == 1 and "tpl-bad" in out and "tpl-good" not in out


# ----------------------------------------------------------------------------- Task 2.1, part A: rules (g) to (j)
# What the platform's validate does NOT check but the image build, CI or the smoke test needs (measured 2026-12-08).
@pytest.mark.parametrize("name", ["Dockerfile", ".dockerignore", "pyproject.toml", "uv.lock", "uv.toml", "main.py"])
def test_h15_a_hosted_template_missing_a_source_file_names_it(tmp_path, ad, name):
    """Case 15. Dockerfile and .dockerignore are already reported by validate: those two are guards, not reds."""
    t = make_template(tmp_path, "no-src-file", "hosted")
    (t / A / "src" / name).unlink()
    findings = chk.check_template(t, ad)
    assert any(name in f for f in findings), f"{name} is missing and no finding names it: {findings}"


@pytest.mark.parametrize("name", ["main.py", "helper.py"])
def test_h16_a_syntax_error_in_src_is_a_finding_with_file_and_line(tmp_path, ad, name):
    """Case 16. CI compiles every hosted src/ and fails on a syntax error; the check must say so, not crash."""
    t = make_template(tmp_path, "syntax", "hosted", src_extra={name: "x = 1\ndef broken(:\n    pass\n"})
    text = joined(chk.check_template(t, ad))
    assert "rule (h)" in text and f"{name}:2" in text, text


BAD_SMOKE = {
    "no-must-contain-any": "- input: hi\n",
    "empty-must-contain-any": "- input: hi\n  must_contain_any: []\n",
    "must-contain-any-is-a-string": "- input: hi\n  must_contain_any: OK\n",
    "empty-input": '- input: ""\n  must_contain_any: [OK]\n',
    "blank-input": '- input: "   "\n  must_contain_any: [OK]\n',
    "no-input": "- must_contain_any: [OK]\n",
    "not-a-list": "input: hi\nmust_contain_any: [OK]\n",
}


@pytest.mark.parametrize("kind", ["prompt", "hosted"])
@pytest.mark.parametrize("text", list(BAD_SMOKE.values()), ids=list(BAD_SMOKE))
def test_h17_a_smoke_test_needs_an_input_and_something_to_look_for(tmp_path, ad, kind, text):
    """Case 17. The pipeline's smoke step does t["must_contain_any"] on every entry, after the gateway has switched."""
    t = make_template(tmp_path, "bad-smoke", kind)
    w(t, f"{A}/tests.yaml", text)
    assert "rule (i)" in joined(chk.check_template(t, ad))


def test_h18_pyproject_edited_without_relocking_is_rule_j(tmp_path, ad):
    """Case 18. The Dockerfile runs `uv sync --frozen`: a dependency that is not in uv.lock is not installed."""
    t = make_template(tmp_path, "stale-lock", "hosted")
    edit(t, f"{A}/src/pyproject.toml", "dependencies = []", 'dependencies = ["rich"]')
    assert "rule (j)" in joined(chk.check_template(t, ad))


# ----------------------------------------------------------------------------- rule (k): the onboarding table (cases 14 to 23)
# novice/prompt-onboarding must open its README with the agent onboarding checklist: one row per item, five cells per row.
K_ROWS = ["Tracing", "Tokens", "Tool calls", "Errors", "Correlation", "Version", "Sampling and content", "Alerts", "Views"]
K_HEAD = "| Row | Done when | Provided by | How to prove it | Where to look |\n|---|---|---|---|---|\n"


def k_row(name, done="one trace", provided="project", prove="send one message", where="Traces tab") -> str:
    return f"| {name} | {done} | {provided} | {prove} | {where} |\n"


def k_readme(rows=K_ROWS, **cells) -> str:
    return "# Starter\n\nIntro text.\n\n" + K_HEAD + "".join(k_row(n, **cells) for n in rows)


def k_starter(tmp_path, readme: str) -> Path:
    """A template the rule applies to: it sits at novice/prompt-onboarding."""
    return make_template(tmp_path, "prompt-onboarding", "prompt", readme=readme, group="novice")


def k_findings(t: Path, ad: Path) -> str:
    return joined([f for f in chk.check_template(t, ad) if "rule (k)" in f])


def test_k14_all_nine_rows_with_five_cells_have_no_findings(tmp_path, ad):
    """Case 14. Passes against the stub: it guards against the rule firing on a correct README."""
    assert chk.check_template(k_starter(tmp_path, k_readme()), ad) == []


@pytest.mark.parametrize("gone", K_ROWS)
def test_k15_a_missing_row_is_named_and_only_that_row(tmp_path, ad, gone):
    t = k_starter(tmp_path, k_readme([n for n in K_ROWS if n != gone]))
    text = k_findings(t, ad)
    assert f"'{gone}'" in text, text
    assert not [n for n in K_ROWS if n != gone and f"'{n}'" in text], text


@pytest.mark.parametrize("how", ["empty", "blank", "absent"])
def test_k16_empty_blank_or_missing_readme_flags_every_row_without_crashing(tmp_path, ad, how):
    t = k_starter(tmp_path, "" if how == "empty" else "   \n\n  \n")
    if how == "absent":
        (t / "README.md").unlink()
    text = k_findings(t, ad)
    assert [n for n in K_ROWS if f"'{n}'" not in text] == [], text


def test_k17_names_in_prose_or_bullets_are_not_a_table(tmp_path, ad):
    t = k_starter(tmp_path, "# Starter\n\n" + "".join(f"- {n}: covered\n" for n in K_ROWS) + "\nTracing, Tokens and Views.\n")
    text = k_findings(t, ad)
    assert [n for n in K_ROWS if f"'{n}'" not in text] == [], text


def test_k17_a_name_inside_another_rows_cell_is_not_a_row(tmp_path, ad):
    body = "".join(k_row(n, where="Errors and Traces tab" if n == "Tracing" else "Traces tab") for n in K_ROWS if n != "Errors")
    text = k_findings(t := k_starter(tmp_path, "# Starter\n\n" + K_HEAD + body), ad)
    assert "'Errors'" in text and not [n for n in K_ROWS if n != "Errors" and f"'{n}'" in text], text


@pytest.mark.parametrize("wrong, required", [("Token usage", "Tokens"), ("Tool call", "Tool calls"),
                                             ("Sampling & content", "Sampling and content")])
def test_k18_a_renamed_row_is_flagged_by_its_required_name(tmp_path, ad, wrong, required):
    t = k_starter(tmp_path, k_readme([wrong if n == required else n for n in K_ROWS]))
    assert f"'{required}'" in k_findings(t, ad)


@pytest.mark.parametrize("spelling", ["tracing", "**Tracing**", " Tracing ", "`Tracing`"])
def test_k19_case_bold_backticks_and_spaces_in_a_row_name_are_ignored(tmp_path, ad, spelling):
    """Case 19. Passes against the stub: it guards against a rule that is stricter than the contract."""
    t = k_starter(tmp_path, k_readme([spelling if n == "Tracing" else n for n in K_ROWS]))
    assert chk.check_template(t, ad) == []


def test_k20_a_row_with_only_four_cells_is_flagged(tmp_path, ad):
    body = "".join(k_row(n) for n in K_ROWS if n != "Tracing") + "| Tracing | one trace | project | send one message |\n"
    text = k_findings(k_starter(tmp_path, "# Starter\n\n" + K_HEAD + body), ad)
    assert "'Tracing'" in text and not [n for n in K_ROWS if n != "Tracing" and f"'{n}'" in text], text


@pytest.mark.parametrize("cell", ["done", "prove", "where"])
def test_k20_an_empty_cell_is_flagged_and_names_the_row(tmp_path, ad, cell):
    kw = {"done": {"done": ""}, "prove": {"prove": "  "}, "where": {"where": ""}}[cell]
    body = "".join(k_row(n) for n in K_ROWS if n != "Tracing") + k_row("Tracing", **kw)
    text = k_findings(k_starter(tmp_path, "# Starter\n\n" + K_HEAD + body), ad)
    assert "'Tracing'" in text and not [n for n in K_ROWS if n != "Tracing" and f"'{n}'" in text], text


@pytest.mark.parametrize("value", ["", "TBD", "team"])
def test_k21_provided_by_outside_the_five_values_is_flagged(tmp_path, ad, value):
    body = "".join(k_row(n) for n in K_ROWS if n != "Tracing") + k_row("Tracing", provided=value)
    text = k_findings(k_starter(tmp_path, "# Starter\n\n" + K_HEAD + body), ad)
    assert "'Tracing'" in text and not [n for n in K_ROWS if n != "Tracing" and f"'{n}'" in text], text


@pytest.mark.parametrize("value", ["template", "pipeline", "gateway", "project", "you", "Gateway"])
def test_k21_each_of_the_five_provided_by_values_passes(tmp_path, ad, value):
    """Case 21, positive half. Passes against the stub: it guards against rejecting a legal value."""
    assert chk.check_template(k_starter(tmp_path, k_readme(provided=value)), ad) == []


@pytest.mark.parametrize("variant", ["reversed", "crlf", "duplicated"])
def test_k22_row_order_line_endings_and_a_duplicated_row_do_not_matter(tmp_path, ad, variant):
    """Case 22. Passes against the stub: it guards against a rule that depends on layout."""
    rows = list(reversed(K_ROWS)) if variant == "reversed" else K_ROWS + ["Tracing"] if variant == "duplicated" else K_ROWS
    t = k_starter(tmp_path, k_readme(rows))
    if variant == "crlf":
        (t / "README.md").write_bytes((t / "README.md").read_bytes().replace(b"\n", b"\r\n"))
    assert chk.check_template(t, ad) == []


@pytest.mark.parametrize("kind, name", [("prompt", "other"), ("hosted", "prompt-onboarding")])
def test_k23_a_template_outside_the_scope_is_not_touched(tmp_path, ad, kind, name):
    """Case 23, first half. Passes against the stub: the scope is the key <group>/<template>, not the name alone."""
    t = make_template(tmp_path, name, kind, readme="# Template\n")
    assert chk.check_template(t, ad) == []


def test_k23_a_run_names_only_the_template_in_scope(tmp_path, ad, capsys):
    k_starter(tmp_path, "# Starter\n")                    # in scope, no table
    make_template(tmp_path, "other", "prompt")            # out of scope, README "# Template"
    code, out = run_main(tmp_path, ad, capsys)
    assert code == 1 and "novice/prompt-onboarding: " in out and "prompt/other: " not in out, out
    assert "checked 2 template(s), 1 with findings" in out, out


def test_k17_a_line_without_its_closing_pipe_is_not_a_table_row(tmp_path, ad):
    """Closes a mutant that survived the first mutation run: a half-written row must not count as a row."""
    body = "".join(k_row(n) for n in K_ROWS if n != "Tracing") + "| Tracing | one trace | project | send one message | Traces tab\n"
    text = k_findings(k_starter(tmp_path, "# Starter\n\n" + K_HEAD + body), ad)
    assert "'Tracing'" in text and not [n for n in K_ROWS if n != "Tracing" and f"'{n}'" in text], text


def test_k24_only_the_onboarding_table_counts_not_a_later_table_with_the_same_row_names(tmp_path, ad):
    """A README can hold other tables (a 'Not confirmed' table repeats row names). A row dropped from the onboarding table
    must be reported even if a later table, with five cells, names it again."""
    main = K_HEAD + "".join(k_row(n) for n in K_ROWS if n != "Tracing")
    later = "\n## Not confirmed\n\n| Row | A | B | C | D |\n|---|---|---|---|---|\n" + k_row("Tracing")
    text = k_findings(k_starter(tmp_path, "# Starter\n\n" + main + later), ad)
    assert "'Tracing'" in text, text


# ----------------------------------------------------------------------------- rule (l): every template states a PII choice
# `validate` accepts a missing pii block (the platform's default is "not checked"), and it judges a block that is there.
# Rule (l) only asks that a choice was WRITTEN, so deleting the block shows up in review. `off` is a valid choice.
L_YAML_OFF = "pii:\n  mode: off\n"


def l_findings(t: Path, ad: Path) -> list[str]:
    return [f for f in chk.check_template(t, ad) if "rule (l)" in f]


def l_set_pii(t: Path, block: str | None, kind: str = "prompt") -> None:
    """Replace the `pii: ...` block of the template's agent.yaml with `block` (None removes it)."""
    s = (t / A / "agent.yaml").read_text(encoding="utf-8")
    head, _, tail = s.partition("pii:\n  mode: off\n")
    assert tail, "the fixture agent.yaml has no pii block to replace"
    w(t, f"{A}/agent.yaml", head + (block or "") + tail)


@pytest.mark.parametrize("kind", ["prompt", "hosted"])
def test_l1_no_pii_key_is_reported_for_both_kinds(tmp_path, ad, kind):
    t = make_template(tmp_path, "no-pii", kind)
    l_set_pii(t, None)
    found = l_findings(t, ad)
    assert len(found) == 1 and "agent.yaml" in found[0] and "pii" in found[0], found


@pytest.mark.parametrize("block", ["pii:\n", "pii: {}\n", "pii: ~\n"])
def test_l2_an_empty_pii_is_reported_and_does_not_crash(tmp_path, ad, block):
    t = make_template(tmp_path, "empty-pii", "prompt")
    l_set_pii(t, block)
    assert len(l_findings(t, ad)) == 1, l_findings(t, ad)


@pytest.mark.parametrize("block", ["pii:\n  mode: off\n", 'pii:\n  mode: "off"\n', "pii:\n  mode: redact\n  regex:\n    patterns: [THMobile]\n"])
def test_l3_a_written_choice_is_not_reported(tmp_path, ad, block):
    """Cases 3 to 5. Passes against the stub: a guard against the rule firing on a correct template."""
    t = make_template(tmp_path, "has-pii", "prompt")
    l_set_pii(t, block)
    assert l_findings(t, ad) == [], l_findings(t, ad)


def test_l6_a_bad_mode_is_validates_finding_and_rule_l_adds_none(tmp_path, ad):
    t = make_template(tmp_path, "bad-mode", "prompt")
    l_set_pii(t, "pii:\n  mode: redacted\n")
    assert "pii.mode must be one of" in joined(chk.check_template(t, ad)) and l_findings(t, ad) == []


def test_l7_with_two_agents_only_the_one_without_pii_is_reported(tmp_path, ad):
    t = make_template(tmp_path, "two-agents", "prompt")
    second = t / "project" / "agents" / "second-agent"
    shutil.copytree(t / A, second)
    s = (second / "agent.yaml").read_text(encoding="utf-8").replace("name: demo-agent", "name: second-agent")
    (second / "agent.yaml").write_text(s.replace("pii:\n  mode: off\n", ""), encoding="utf-8", newline="\n")
    found = l_findings(t, ad)
    assert len(found) == 1 and "second-agent" in found[0] and "demo-agent" not in found[0], found


def test_l8_an_agent_yaml_that_does_not_parse_gets_no_rule_l_finding(tmp_path):
    """Added after a mutant survived: a file that does not parse must not also get a rule (l) finding. It calls the rule
    directly: check_template crashes first on such a file, in _rule_g's _hosted_srcs (a separate, older defect)."""
    t = make_template(tmp_path, "broken-yaml", "prompt")
    w(t, f"{A}/agent.yaml", "name: demo-agent\nmodel: [unclosed\n")
    assert chk._rule_l(t / "project") == []


# ----------------------------------------------------------------------------- rule (m): a hosted agent keeps prompt text out of traces
# The platform's host records prompt and reply text on every span unless OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT is
# false or 0 (measured on hosting b260821, parsing line identical on b261106). Rule (m) asks that agent.yaml says so.
# It reads agent.yaml only: a stage may switch content on in env/<stage>.env on purpose.
M_SENS = '  ENABLE_SENSITIVE_DATA: "false"\n'
M_OTEL = '  OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT: "false"\n'
M_OTEL_NAME = "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT"


def m_findings(t: Path, ad: Path) -> list[str]:
    return [f for f in chk.check_template(t, ad) if "rule (m)" in f]


def m_hosted(tmp_path, sens: str = M_SENS, otel: str = M_OTEL) -> Path:
    """A hosted template whose two content lines are replaced by `sens` and `otel` (an empty string removes one)."""
    t = make_template(tmp_path, "m-hosted", "hosted")
    s = (t / A / "agent.yaml").read_text(encoding="utf-8")
    assert M_SENS in s and M_OTEL in s, "the fixture has no content lines to replace"
    w(t, f"{A}/agent.yaml", s.replace(M_SENS, sens).replace(M_OTEL, otel))
    return t


def test_m1_a_hosted_agent_with_neither_line_gets_one_finding_per_name(tmp_path, ad):
    found = m_findings(m_hosted(tmp_path, "", ""), ad)
    assert len(found) == 2 and any("ENABLE_SENSITIVE_DATA" in f for f in found) and any(M_OTEL_NAME in f for f in found), found


@pytest.mark.parametrize("keep, missing", [(M_SENS, M_OTEL_NAME), (M_OTEL, "ENABLE_SENSITIVE_DATA")])
def test_m2_one_missing_line_is_named_alone(tmp_path, ad, keep, missing):
    t = m_hosted(tmp_path, keep if keep == M_SENS else "", keep if keep == M_OTEL else "")
    found = m_findings(t, ad)
    assert len(found) == 1 and missing in found[0], found


def test_m3_a_hosted_agent_with_no_environment_block_is_reported_without_crashing(tmp_path, ad):
    t = make_template(tmp_path, "m-noenv", "hosted")
    s = (t / A / "agent.yaml").read_text(encoding="utf-8")
    start, end = s.index("environment:\n"), s.index("gateway:")
    w(t, f"{A}/agent.yaml", s[:start] + s[end:])          # the whole environment: block removed
    assert len(m_findings(t, ad)) == 2, m_findings(t, ad)


@pytest.mark.parametrize("value", ['"false"', '"FALSE"', '"False"', '"0"', "false", "0"])
def test_m4_the_values_the_host_reads_as_off_are_not_reported(tmp_path, ad, value):
    """Passes against a check with no rule: a guard against the rule rejecting a value that works. Bare false and 0 are
    read by YAML as a boolean and an integer; validate turns them into 'False' and '0', which the host also reads as off."""
    assert m_findings(m_hosted(tmp_path, otel=f"  {M_OTEL_NAME}: {value}\n"), ad) == []


@pytest.mark.parametrize("value", ['"no"', '"off"', '""', '" false"', '"false "', '"true"', '"1"'])
def test_m5_a_value_the_host_reads_as_on_is_reported_with_the_value(tmp_path, ad, value):
    found = m_findings(m_hosted(tmp_path, otel=f"  {M_OTEL_NAME}: {value}\n"), ad)
    assert len(found) == 1 and M_OTEL_NAME in found[0] and value.strip('"') in found[0], found


def test_m6_enable_sensitive_data_true_is_reported(tmp_path, ad):
    found = m_findings(m_hosted(tmp_path, sens='  ENABLE_SENSITIVE_DATA: "true"\n'), ad)
    assert len(found) == 1 and "ENABLE_SENSITIVE_DATA" in found[0], found


def test_m7_a_prompt_agent_is_not_held_to_it(tmp_path, ad):
    """Passes against a check with no rule: a prompt agent has no container and no host."""
    assert m_findings(make_template(tmp_path, "m-prompt", "prompt"), ad) == []


def test_m8_an_agent_yaml_that_does_not_parse_gets_no_rule_m_finding(tmp_path):
    t = make_template(tmp_path, "m-broken", "hosted")
    w(t, f"{A}/agent.yaml", "name: demo-agent\nkind: hosted\nmodel: [unclosed\n")
    assert chk._rule_m(t / "project") == []


# ----------------------------------------------------------------------------- rule (n): fake_model.py copies equal _shared/fake_model.py
# Each hosted template keeps its own copy in local/ (local/ is not copied by a client). Nothing used to enforce that they
# stay the same, and orchestration's drifted unnoticed. Line endings are ignored: a Windows checkout must not fail.
FAKE_SRC = "class FakeModel:\n    pass\n"


def n_tree(tmp_path, shared: str | None = FAKE_SRC, copy: str | bytes | None = FAKE_SRC) -> Path:
    """A tmp tree with _shared/fake_model.py (None = missing) and one hosted template whose local/fake_model.py is `copy`
    (None = no file). Returns the template."""
    if shared is not None:
        w(tmp_path, "_shared/fake_model.py", shared)
    t = make_template(tmp_path, "n-hosted", "hosted")
    if isinstance(copy, bytes):
        (t / "local").mkdir(parents=True, exist_ok=True)
        (t / "local" / "fake_model.py").write_bytes(copy)
    elif copy is not None:
        w(t, "local/fake_model.py", copy)
    return t


def n_findings(t: Path, ad: Path) -> list[str]:
    return [f for f in chk.check_template(t, ad) if "rule (n)" in f]


def test_n1_a_template_without_a_fake_model_is_not_reported(tmp_path, ad):
    """Passes against a check with no rule: prompt templates, and a hosted one that has none, are out of scope."""
    assert n_findings(n_tree(tmp_path, copy=None), ad) == []


def test_n2_a_copy_that_differs_by_one_byte_is_reported_by_name(tmp_path, ad):
    found = n_findings(n_tree(tmp_path, copy=FAKE_SRC + "#"), ad)
    assert len(found) == 1 and "local/fake_model.py" in found[0], found


def test_n3_an_empty_copy_is_reported_without_crashing(tmp_path, ad):
    assert len(n_findings(n_tree(tmp_path, copy=b""), ad)) == 1


def test_n4_a_copy_with_crlf_line_endings_is_not_reported(tmp_path, ad):
    """Passes against a check with no rule: a guard, a Windows checkout must not fail."""
    assert n_findings(n_tree(tmp_path, copy=FAKE_SRC.replace("\n", "\r\n").encode()), ad) == []


def test_n5_a_missing_shared_source_is_reported_once(tmp_path, ad):
    found = n_findings(n_tree(tmp_path, shared=None), ad)
    assert len(found) == 1 and "_shared/fake_model.py" in found[0], found


def test_n6_with_two_templates_only_the_drifted_one_is_reported(tmp_path, ad):
    good = n_tree(tmp_path)
    bad = make_template(tmp_path, "n-drifted", "hosted")
    w(bad, "local/fake_model.py", FAKE_SRC + "# drift\n")
    assert n_findings(good, ad) == [] and len(n_findings(bad, ad)) == 1


# ----------------------------------------------------------------------------- candidate case 18 (Group 1): a silent failure is not "clean"
# `validate` exits non-zero. If it writes nothing to stderr, or only the "Validation failed" header the check filters out,
# the list of findings used to be empty and the template read as clean. A hand-written stand-in for the third-party
# agent-deployment checkout (a fake of third-party code is allowed): only scripts/agent_pipeline.py matters to the check.
def stand_in_checkout(root: Path, stderr: str, code: int = 1) -> Path:
    d = root / "stand-in-agent-deployment"
    w(d, "scripts/agent_pipeline.py",
      f"import sys\nsys.stderr.write({stderr!r})\nsys.exit({code})\n")
    return d


@pytest.mark.parametrize("stderr", ["", "\n\n", "Validation failed:\n"])
def test_c18_a_validate_that_fails_with_nothing_to_say_is_not_clean(tmp_path, stderr):
    t = make_template(tmp_path, "silent-fail", "prompt")
    found = chk.check_template(t, stand_in_checkout(tmp_path, stderr))
    assert len(found) == 1 and "validate" in found[0] and "exit" in found[0], found


def test_c18_a_validate_that_passes_is_still_clean(tmp_path):
    """Passes against today's check: a guard against the fix flagging a successful validate."""
    t = make_template(tmp_path, "quiet-pass", "prompt")
    found = [f for f in chk.check_template(t, stand_in_checkout(tmp_path, "", code=0)) if f.startswith("validate")]
    assert found == [], found


# ----------------------------------------------------------------------------- _hosted_srcs must not crash on an agent.yaml it cannot read
# It used to call yaml.safe_load unguarded and then .get on the result, so a parse error or a file that is a list or a string
# took the whole check down with a traceback, and rules (g), (h) and (j) with it. `validate` reports the broken file.
BROKEN_YAML = {
    "unclosed": "name: demo-agent\nmodel: [unclosed\n",
    "tab-indent": "name: demo-agent\n\tmodel: x\n",
    "list": "- a\n- b\n",
    "string": "just some text\n",
    "nul-byte": "name: demo-agent\x00\n",
    "empty": "",
}


@pytest.mark.parametrize("why", list(BROKEN_YAML))
def test_x1_an_unreadable_agent_yaml_does_not_crash_check_template(tmp_path, ad, why):
    """Cases 1 to 5, and 4 as a guard (empty passes today). A hosted template, so rules g, h and j all go through the file."""
    t = make_template(tmp_path, "broken-hosted", "hosted")
    (t / A / "agent.yaml").write_bytes(BROKEN_YAML[why].encode("utf-8"))
    found = chk.check_template(t, ad)                       # must return, not raise
    assert isinstance(found, list), found


def test_x6_a_valid_hosted_agent_beside_a_broken_one_is_still_checked(tmp_path, ad):
    t = make_template(tmp_path, "one-good-one-bad", "hosted")
    bad = t / "project" / "agents" / "second-agent"
    shutil.copytree(t / A, bad)
    (bad / "agent.yaml").write_bytes(BROKEN_YAML["unclosed"].encode("utf-8"))
    (t / A / "src" / "main.py").unlink()                    # a real fault in the GOOD agent: rule (g) must still name it
    found = chk.check_template(t, ad)
    assert any("rule (g)" in f and "main.py" in f and "demo-agent" in f for f in found), found


def test_x7_a_whole_run_with_one_broken_template_reaches_the_end(tmp_path, ad, capsys):
    make_template(tmp_path, "fine", "hosted")
    broken = make_template(tmp_path, "broken", "hosted")
    (broken / A / "agent.yaml").write_bytes(BROKEN_YAML["unclosed"].encode("utf-8"))
    code, out = run_main(tmp_path, ad, capsys)
    assert code == 1 and "hosted/broken: " in out and "hosted/fine: " not in out, out
    assert "checked 2 template(s), 1 with findings" in out, out


@pytest.mark.parametrize("why", ["unclosed", "list", "string"])
def test_x8_a_broken_agent_yaml_in_a_prompt_template_gets_no_rule_g_findings(tmp_path, ad, why):
    """A prompt agent has no src/, so every rule (g) finding on it would be false: a file that does not parse must not be taken
    for a hosted agent (mutant M3). `validate` still has to report the file, or the test would pass on a check that says nothing."""
    t = make_template(tmp_path, "broken-prompt", "prompt")
    (t / A / "agent.yaml").write_bytes(BROKEN_YAML[why].encode("utf-8"))
    found = chk.check_template(t, ad)
    assert not any("rule (g)" in f for f in found), joined(found)
    assert any(f.startswith("validate") for f in found), joined(found)
