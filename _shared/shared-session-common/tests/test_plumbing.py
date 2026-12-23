"""Task 3.1, group E (cases 29 to 31): setup_cosmos.py, the emulator skip, and the drift rule (f) on REAL files."""
from __future__ import annotations

import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from azure.cosmos.aio import CosmosClient

from setup_cosmos import CONTAINERS, EMULATOR_ENDPOINT, EMULATOR_KEY, setup

HERE = Path(__file__).resolve().parent
COMMON = HERE.parent
SHARED = COMMON.parent
CHECK = SHARED / "check_platform_templates.py"


# ------------------------------------------------------------------ 29
@pytest.mark.emulator
@pytest.mark.asyncio
async def test_29a_setup_creates_the_database_and_three_containers_with_the_right_keys_and_ttl():
    db = f"t-{uuid.uuid4().hex[:12]}"
    try:
        report = await setup(database=db)
        assert report == {
            "chat-history": {"partition_key": ["/session_id"], "default_ttl": 2592000},
            "shared-facts": {"partition_key": ["/scope"], "default_ttl": 86400},
            "workflow-checkpoints": {"partition_key": ["/workflow_name"], "default_ttl": 604800},
        }
    finally:
        async with CosmosClient(EMULATOR_ENDPOINT, credential=EMULATOR_KEY) as client:
            await client.delete_database(db)


@pytest.mark.emulator
@pytest.mark.asyncio
async def test_29b_a_second_run_changes_nothing_and_keeps_existing_data():
    db = f"t-{uuid.uuid4().hex[:12]}"
    try:
        first = await setup(database=db)
        async with CosmosClient(EMULATOR_ENDPOINT, credential=EMULATOR_KEY) as client:
            c = client.get_database_client(db).get_container_client("shared-facts")
            await c.upsert_item({"id": "k", "scope": "f.x", "key": "k", "value": "v"})
        assert await setup(database=db) == first
        async with CosmosClient(EMULATOR_ENDPOINT, credential=EMULATOR_KEY) as client:
            c = client.get_database_client(db).get_container_client("shared-facts")
            assert (await c.read_item("k", partition_key="f.x"))["value"] == "v"  # not wiped by the second run
    finally:
        async with CosmosClient(EMULATOR_ENDPOINT, credential=EMULATOR_KEY) as client:
            await client.delete_database(db)


def test_29c_the_container_names_match_what_settings_defaults_use():
    sys.path.insert(0, str(COMMON))
    from app.settings import Settings
    s = Settings()
    assert set(CONTAINERS) == {s.history_container, s.facts_container, s.checkpoint_container}
    assert CONTAINERS[s.facts_container][1] == s.fact_ttl_seconds
    assert CONTAINERS[s.history_container][1] == s.history_ttl_seconds
    assert CONTAINERS[s.checkpoint_container][1] == s.checkpoint_ttl_seconds


# ------------------------------------------------------------------ 30
def test_30_with_the_emulator_down_the_emulator_tests_skip_with_a_visible_reason_and_never_pass(tmp_path):
    """Runs a child pytest with the emulator pointed at a dead port and reads what it reports."""
    # Copy the tests and conftest, then point EMULATOR_ENDPOINT at a closed port in the copy of setup_cosmos.
    shared = tmp_path / "_shared"
    tree = shared / "shared-session-common"
    shutil.copytree(COMMON, tree, ignore=shutil.ignore_patterns("__pycache__", "test_plumbing.py"))
    src = (SHARED / "setup_cosmos.py").read_text(encoding="utf-8")
    assert 'EMULATOR_ENDPOINT = "http://127.0.0.1:18081"' in src, "the endpoint line moved: update this test"
    (shared / "setup_cosmos.py").write_text(
        src.replace('EMULATOR_ENDPOINT = "http://127.0.0.1:18081"', 'EMULATOR_ENDPOINT = "http://127.0.0.1:1"'),
        encoding="utf-8")
    p = subprocess.run([sys.executable, "-I", "-m", "pytest", "tests/test_fact_store.py", "-q", "-rs",
                        "-p", "no:cacheprovider", "--tb=no", "-o", "asyncio_default_fixture_loop_scope=function"],
                       cwd=tree, capture_output=True, text=True,
                       env={"PYTHONDONTWRITEBYTECODE": "1", "PATH": __import__("os").environ.get("PATH", "")})
    out = p.stdout + p.stderr
    assert "passed" not in out.split("\n")[-2], f"emulator tests PASSED with no emulator:\n{out[-600:]}"
    assert "skipped" in out, out[-600:]
    assert "Cosmos emulator is NOT running" in out and "SKIPPED, not passed" in out, out[-600:]
    assert "podman compose" in out  # and it tells the reader how to start it
    assert p.returncode == 0, "skips are not failures"


# ------------------------------------------------------------------ 31
def _load_check():
    import importlib.util
    spec = importlib.util.spec_from_file_location("check_platform_templates", CHECK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fake_template(tmp_path: Path, edit: str | None):
    """A tmp tree shaped like platform-templates/: _shared/shared-session-common (REAL files) and a template whose
    src/ holds copies of them. `edit` rewrites one copied file to simulate drift."""
    root = tmp_path / "platform-templates"
    common = root / "_shared" / "shared-session-common"
    shutil.copytree(COMMON, common, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    template = root / "stateful" / "demo"
    project = template / "project"
    src = project / "agents" / "demo-agent" / "src"
    shutil.copytree(common, src)
    if edit:
        f = src / edit
        f.write_text(f.read_text(encoding="utf-8") + "\n# local edit\n", encoding="utf-8")
    return template, project


def test_31a_identical_copies_of_the_real_common_files_pass_rule_f(tmp_path):
    check = _load_check()
    template, project = _fake_template(tmp_path, edit=None)
    assert check._rule_f(template, project) == []


def test_31b_an_edited_copy_of_a_real_common_file_is_flagged_by_name(tmp_path):
    check = _load_check()
    template, project = _fake_template(tmp_path, edit="app/memory/checkpoints.py")
    findings = check._rule_f(template, project)
    assert len(findings) == 1 and "rule (f)" in findings[0] and "app/memory/checkpoints.py" in findings[0], findings


def test_31c_the_common_folder_has_the_files_a_template_is_told_to_copy():
    expected = {
        "app/__init__.py", "app/settings.py", "app/blank_input.py", "app/diagnostics.py",
        "app/memory/__init__.py", "app/memory/fact_store.py", "app/memory/checkpoints.py",
        "app/memory/scoped_context.py", "app/memory/policy.py", "app/memory/redaction.py", "config/policy.yaml",
    }
    have = {p.relative_to(COMMON).as_posix() for p in COMMON.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts and "tests" not in p.parts}
    assert have == expected, (sorted(have - expected), sorted(expected - have))
