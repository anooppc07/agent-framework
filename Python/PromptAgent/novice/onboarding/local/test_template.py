"""Tests for the novice/prompt-onboarding template (cases 24 to 31).

Each test copies this template to a temp folder, makes one change, and runs the platform's REAL offline `validate`
(through check_template) from a real agent-deployment checkout, whose path is in AGENT_DEPLOYMENT_DIR, plus rule (k).
No mocks. Without AGENT_DEPLOYMENT_DIR a test FAILS: a silent skip would look like a pass.

Concurrency: not applicable. check_template uses a fresh temp copy of the checkout per call and shares nothing.
"""
import os
import re
import shutil
import sys
from pathlib import Path

import pytest
import yaml

sys.dont_write_bytecode = True
TEMPLATE = Path(__file__).resolve().parents[1]               # Python/PromptAgent/novice/onboarding
sys.path.insert(0, str(TEMPLATE.parents[3] / "_shared"))      # _shared
import check_platform_templates as chk  # noqa: E402

A = "project/agents/onboarding-prompt-agent"
ROWS = chk.K_ROWS
# The rows the README labels **Unverified** (case 31). Changing this set is a decision: it must match what the sources show.
UNVERIFIED = {"Tracing", "Tokens", "Errors", "Correlation", "Version"}


@pytest.fixture(scope="session")
def ad() -> Path:
    d = os.environ.get("AGENT_DEPLOYMENT_DIR", "")
    if not d or not (Path(d) / "scripts" / "agent_pipeline.py").is_file():
        pytest.fail("set AGENT_DEPLOYMENT_DIR to an agent-deployment checkout: these tests run its real validate",
                    pytrace=False)
    return Path(d)


@pytest.fixture
def t(tmp_path) -> Path:
    """A throwaway copy of this template at novice/prompt-onboarding (local/ is not part of what a client copies)."""
    dest = tmp_path / "novice" / "prompt-onboarding"
    shutil.copytree(TEMPLATE, dest, ignore=shutil.ignore_patterns("local", "__pycache__"))
    return dest


def target(t: Path, rel: str) -> Path:
    p = t / A / rel
    assert p.is_file(), f"the template has no {A}/{rel}"
    return p


def put(t: Path, rel: str, text: str) -> None:
    target(t, rel).write_text(text, encoding="utf-8", newline="\n")


def findings(t: Path, ad: Path) -> str:
    return "\n".join(chk.check_template(t, ad))


def onboarding_table(lines: list[str]) -> list[int]:
    """Indexes of the data rows of the FIRST table whose header starts with `Row` (the same table rule (k) reads).
    A later table (the README's 'Not confirmed') repeats some row names and must not be counted."""
    start = next((i for i, x in enumerate(lines) if (c := chk._k_cells(x)) and chk._k_name(c[0]) == "row"), None)
    assert start is not None, "the README has no onboarding table header row"
    out = []
    for i in range(start + 1, len(lines)):
        if chk._k_cells(lines[i]):
            out.append(i)
        elif lines[i].strip() and not chk._k_is_rule(lines[i]):
            break
    return out


def table_rows(t: Path) -> dict[str, list[str]]:
    lines = (t / "README.md").read_text(encoding="utf-8").splitlines()
    return {chk._k_cells(lines[i])[0].replace("*", "").replace("`", "").strip(): chk._k_cells(lines[i])
            for i in onboarding_table(lines)}


# 24. golden path
def test_24_the_template_as_shipped_has_no_findings(t, ad):
    assert chk.check_template(t, ad) == []


# 25. pii: a mapping that redacts with the shared Thai patterns, and says what happens when the check cannot run
#     (changed from "an explicit mode: off" when the user chose redact, 2026-12-21)
def test_25_pii_redacts_with_the_shared_thai_patterns(t):
    raw = yaml.safe_load(target(t, "agent.yaml").read_text(encoding="utf-8"))
    assert isinstance(raw.get("pii"), dict), raw.get("pii")
    assert raw["pii"].get("mode") == "redact", raw["pii"]
    assert raw["pii"].get("on_unavailable") == "block", "the refusal when the check cannot run is written out"
    assert raw["pii"]["regex"]["patterns"] == ["THBankAccount", "THBankAccountKeyword", "THMobile"], raw["pii"]
    assert "language_service" not in raw["pii"], "no Language account is needed for this template"


# 26. error path: the platform reports a bad pii mode
def test_26_a_bad_pii_mode_is_reported_by_validate(t, ad):
    s = target(t, "agent.yaml").read_text(encoding="utf-8")
    assert "mode: redact" in s
    put(t, "agent.yaml", s.replace("mode: redact", "mode: banana"))
    assert "pii.mode must be one of" in findings(t, ad)


# 27. boundary: live.sampling_rate is a whole percentage, 1 to 100
@pytest.mark.parametrize("rate, ok", [(0, False), (1, True), (100, True), (101, False)])
def test_27_live_sampling_rate_boundaries(t, ad, rate, ok):
    s = target(t, "evals.yaml").read_text(encoding="utf-8")
    assert re.search(r"sampling_rate: 10\b", s), "the template's live block changed shape"
    put(t, "evals.yaml", re.sub(r"sampling_rate: 10\b", f"sampling_rate: {rate}", s))
    out = findings(t, ad)
    assert ("live.sampling_rate is a whole percentage" in out) is (not ok), out


def test_27_the_template_ships_a_live_block_with_evaluators(t):
    live = yaml.safe_load(target(t, "evals.yaml").read_text(encoding="utf-8")).get("live")
    assert isinstance(live, dict) and live.get("evaluators"), live


# 28. the README: exactly 9 data rows, no custom-events row, the table before any other section
def test_28_the_readme_has_exactly_nine_rows_and_no_custom_events(t):
    names = [chk._k_name(c[0]) for c in table_rows(t).values()]
    assert sorted(names) == sorted(r.casefold() for r in ROWS), names
    assert "custom events" not in "\n".join(names)


def test_28_the_table_comes_before_every_other_section(t):
    lines = (t / "README.md").read_text(encoding="utf-8").splitlines()
    table_at = next(i for i, line in enumerate(lines) if chk._k_cells(line))
    headings = [i for i, line in enumerate(lines) if line.startswith("## ")]
    assert headings and headings[0] < table_at and lines[headings[0]] == "## The onboarding table", lines[headings[0]]
    assert not [i for i in headings if i < table_at and i != headings[0]], "another section comes before the table"


# 29. rule (k) really applies to this template: delete each shipped row and the check names it
@pytest.mark.parametrize("row", ROWS)
def test_29_deleting_a_shipped_row_is_a_rule_k_finding_that_names_it(t, ad, row):
    p = t / "README.md"
    lines = p.read_text(encoding="utf-8").splitlines(keepends=True)
    hits = [i for i in onboarding_table(lines) if chk._k_name(chk._k_cells(lines[i])[0]) == row.casefold()]
    assert len(hits) == 1, f"row {row!r} was found {len(hits)} times in the onboarding table, not once"
    p.write_text("".join(x for i, x in enumerate(lines) if i != hits[0]), encoding="utf-8", newline="\n")
    out = findings(t, ad)
    assert f"rule (k): the onboarding table has no row '{row}'" in out, out


# 30. the files `novice/prompt-basic` also requires
@pytest.mark.parametrize("rel", ["instructions.md", "evals.yaml"])
def test_30_a_missing_required_file_is_reported(t, ad, rel):
    target(t, rel).unlink()
    assert rel in findings(t, ad)


# 31. the rows labelled Unverified are the rows we could not confirm
def test_31_the_unverified_rows_are_exactly_the_approved_set(t):
    marked = {name for name, cells in table_rows(t).items() if "unverified" in cells[1].casefold()}
    assert marked == UNVERIFIED, f"marked unverified: {sorted(marked)}; approved: {sorted(UNVERIFIED)}"
