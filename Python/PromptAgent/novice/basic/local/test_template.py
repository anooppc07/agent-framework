"""Tests for the novice/prompt-basic template (Task 1.2).

Each test copies this template to a temp folder, makes one change, and runs the platform's REAL offline `validate`
(through check_template) from a real agent-deployment checkout, whose path is in AGENT_DEPLOYMENT_DIR.
No mocks. Without AGENT_DEPLOYMENT_DIR a test FAILS: a silent skip would look like a pass.

Concurrency: not applicable. check_template uses a fresh temp copy of the checkout per call and shares nothing.
"""
import os
import shutil
import sys
from pathlib import Path

import pytest

TEMPLATE = Path(__file__).resolve().parents[1]               # Python/PromptAgent/novice/basic
sys.path.insert(0, str(TEMPLATE.parents[3] / "_shared"))      # _shared
import check_platform_templates as chk  # noqa: E402

A = "project/agents/basic-prompt-agent"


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
    dest = tmp_path / "novice" / "prompt-basic"
    shutil.copytree(TEMPLATE, dest, ignore=shutil.ignore_patterns("local", "__pycache__"))
    return dest


def target(t: Path, rel: str) -> Path:
    p = t / A / rel
    assert p.is_file(), f"the template has no {A}/{rel}"
    return p


def put(t: Path, rel: str, text: str) -> None:
    """Replace a file of the template, with LF line endings on every platform."""
    target(t, rel).write_text(text, encoding="utf-8", newline="\n")


def findings(t: Path, ad: Path) -> str:
    return "\n".join(chk.check_template(t, ad))


# 1. golden path
def test_01_the_template_as_shipped_has_no_findings(t, ad):
    assert chk.check_template(t, ad) == []


# 2. null input: each required file missing
@pytest.mark.parametrize("rel, expected", [
    ("docs.md", "docs.md"),
    ("tests.yaml", "tests.yaml"),
    ("evals.yaml", "evals.yaml"),
    ("instructions.md", "instructions.md"),
    ("eval/golden.jsonl", "existing path are required"),     # the platform names the dataset here, not the file
])
def test_02_a_missing_required_file_is_reported(t, ad, rel, expected):
    target(t, rel).unlink()
    assert expected in findings(t, ad)


# 3, 6, 8. boundary: the golden set needs at least 3 rows
def test_03_two_golden_rows_are_reported(t, ad):
    rows = target(t, "eval/golden.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 3, "the template ships exactly 3 golden rows"
    put(t, "eval/golden.jsonl", "\n".join(rows[:2]) + "\n")
    assert "at least 3 rows" in findings(t, ad)


def test_06_an_empty_golden_file_is_reported_not_a_crash(t, ad):
    put(t, "eval/golden.jsonl", "")
    assert "at least 3 rows" in findings(t, ad)


def test_08_blank_lines_do_not_count_as_golden_rows(t, ad):
    rows = target(t, "eval/golden.jsonl").read_text(encoding="utf-8").splitlines()
    put(t, "eval/golden.jsonl", "\n".join(rows[:2]) + "\n" + "\n" * 5)
    assert "at least 3 rows" in findings(t, ad)


# 4, 7. boundary: instructions need at least 20 characters once whitespace is stripped
@pytest.mark.parametrize("n, ok", [(19, False), (20, True)])
def test_04_instructions_need_20_characters(t, ad, n, ok):
    put(t, "instructions.md", "a" * n + "\n")
    out = chk.check_template(t, ad)
    if ok:
        assert out == []
    else:
        assert "too short" in "\n".join(out)


def test_07_instructions_of_only_spaces_are_too_short(t, ad):
    put(t, "instructions.md", " " * 30 + "\n")
    assert "too short" in findings(t, ad)


# 5. error path
def test_05_an_unknown_access_value_is_reported(t, ad):
    s = target(t, "agent.yaml").read_text(encoding="utf-8")
    assert "access: [gateway]" in s
    put(t, "agent.yaml", s.replace("access: [gateway]", "access: [oauth]"))
    assert "access must be a list" in findings(t, ad)
