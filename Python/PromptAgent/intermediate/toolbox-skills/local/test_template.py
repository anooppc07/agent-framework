"""Tests for the intermediate/prompt-toolbox-skills template (Task 1.4, part B).

Each test copies this template to a temp folder, makes one change, and runs the platform's REAL offline commands
(through check_template): `validate`, plus `skills_pipeline.py validate`, `scan` and `test-scripts`. They run from a
real agent-deployment checkout whose path is in AGENT_DEPLOYMENT_DIR. No mocks.

test-scripts isolates each script with `unshare -rn` (Linux only), so run these tests under Linux or WSL. Where
`unshare` is missing they FAIL with a message instead of skipping: a skip would look like a pass.

Concurrency: not applicable. check_template uses a fresh temp copy of the checkout per call and shares nothing.
"""
import os
import shutil
import sys
from pathlib import Path

import pytest

TEMPLATE = Path(__file__).resolve().parents[1]               # Python/PromptAgent/intermediate/toolbox-skills
sys.path.insert(0, str(TEMPLATE.parents[3] / "_shared"))      # _shared
import check_platform_templates as chk  # noqa: E402

AGENT = "project/agents/skills-prompt-agent"
SKILL = "project/skills/example-skill"
BOX = "project/toolboxes/example-toolbox.yaml"


@pytest.fixture(scope="session")
def ad() -> Path:
    d = os.environ.get("AGENT_DEPLOYMENT_DIR", "")
    if not d or not (Path(d) / "scripts" / "agent_pipeline.py").is_file():
        pytest.fail("set AGENT_DEPLOYMENT_DIR to an agent-deployment checkout: these tests run its real commands",
                    pytrace=False)
    if not shutil.which("unshare"):
        pytest.fail("the platform's test-scripts needs `unshare` (Linux or WSL): run these tests under WSL", pytrace=False)
    return Path(d)


@pytest.fixture
def t(tmp_path) -> Path:
    """A throwaway copy of this template (local/ is not part of what a client copies)."""
    dest = tmp_path / "intermediate" / "prompt-toolbox-skills"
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


# B1. golden path: validate, skills validate, scan and test-scripts all pass
def test_b1_the_template_as_shipped_has_no_findings(t, ad):
    assert chk.check_template(t, ad) == []


# B2 retired 2026-12-18 with the user's approval: it tested 'toolboxes without the harness is reported', a rule main 8f73c3d removed.
# Not replaced here: see the C5-C12 note at the end of this file.


# B3. error path: a toolbox can only list skills of its own project
def test_b3_a_toolbox_naming_a_skill_that_does_not_exist_is_reported(t, ad):
    edit(t, BOX, "- example-skill", "- missing-skill")
    assert "skill missing-skill is not in projects/" in findings(t, ad)


# B4 retired 2026-12-18 with the user's approval: it tested 'a harness other than the Copilot one is reported', a rule main removed.
# Not replaced here: see the C5-C12 note at the end of this file.


# B5. empty input: a toolbox with no skills
def test_b5_a_toolbox_with_no_skills_is_reported(t, ad):
    s = target(t, BOX).read_text(encoding="utf-8")
    head = s.split("skills:\n", 1)[0]
    target(t, BOX).write_text(head + "skills: []\n", encoding="utf-8", newline="\n")
    assert "list at least one skill" in findings(t, ad)


# C5-C12 retired 2026-12-23 with the user's approval ("yes choose option 1"). They tested the rules of another
# agent-deployment lineage (`harness is no longer used`, `has no skills shell tool`, `shell: true` required), which the
# user's platform reverses: it needs `harness: microsoft_copilot_preview` and rejects the toolbox key `shell`.
# The template was ported to that format. New tests for the user's rules follow once the case list is approved.
