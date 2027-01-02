"""The real host with a fake model and a fake toolbox, in process: no Azure, no cost.

    uv run --project ../project/agents/skills-based-agent/src pytest
"""
import base64
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from agent_framework import Content

PROJECT = Path(__file__).resolve().parent.parent / "project"
sys.path.insert(0, str(PROJECT / "agents" / "skills-based-agent" / "src"))

from fake_model import Models  # noqa: E402
import main  # noqa: E402
from toolbox_skills import ToolboxSkills, arguments  # noqa: E402

SKILL = PROJECT / "skills" / "request-rules"
FILES = {str(p.relative_to(SKILL).as_posix()): p.read_bytes() for p in SKILL.rglob("*")
         if p.is_file() and p.name != "tests.yaml" and "__pycache__" not in p.parts}
CREDENTIAL = SimpleNamespace(get_token=lambda *scopes: SimpleNamespace(token="fake"))


class Toolbox:
    """Answers skills/list and resources/read like Foundry's toolbox endpoint."""

    def __init__(self, files=FILES, listed=None, status=200):
        self.files, self.listed, self.status, self.calls = files, listed or files, status, []

    def __call__(self, request):
        method = json.loads(request.content)["method"]
        self.calls.append(method)
        if self.status != 200:
            return httpx.Response(self.status, text="no access")
        if method == "skills/list":
            result = {"skills": [{"frontmatter": {"name": "request-rules"}, "resources": [
                {"uri": f"skill://request-rules/{name}", "digest": "sha256:" + hashlib.sha256(data).hexdigest()}
                for name, data in self.listed.items()]}]}
        else:
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as archive:
                for name, data in self.files.items():
                    archive.writestr(name, data)
            result = {"contents": [{"blob": base64.b64encode(buffer.getvalue()).decode()}]}
        return httpx.Response(200, text="event: message\ndata: " + json.dumps({"jsonrpc": "2.0", "id": 1, "result": result}) + "\n\n")

    def skills(self):
        return ToolboxSkills("https://toolbox/mcp", CREDENTIAL, transport=httpx.MockTransport(self))


async def ask(host, text, **body):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=host), base_url="http://host") as client:
        response = await client.post("/responses", json={"input": text, **body}, timeout=20)
    answer = " ".join(part.get("text", "") for item in response.json()["output"] if item["type"] == "message"
                      for part in item["content"])
    return response, answer


def use_the_skill(script_args):
    """A model that loads the skill, then runs its script, then repeats the script's output."""
    def answer(messages):
        results = [text for role, text in messages if role == "tool"]
        if not results:
            return Content.from_function_call(call_id="c1", name="load_skill", arguments=json.dumps({"skill_name": "request-rules"}))
        if len(results) == 1:
            return Content.from_function_call(call_id="c2", name="run_skill_script", arguments=json.dumps(
                {"skill_name": "request-rules", "script_name": "scripts/check_request.py", "args": script_args}))
        return "RESULT " + results[-1]
    return answer


@pytest.mark.asyncio
@pytest.mark.parametrize("args", [["--type", "standard", "--items", "12", "--notice", "5"], {"type": "standard", "items": 12, "notice": 5}])
async def test_the_agent_runs_the_script_of_a_skill_from_the_toolbox(args):
    host = main.build_server(Models(answers={"agent": use_the_skill(args)}).client("agent"), Toolbox().skills())
    response, answer = await ask(host, "Is it allowed?")
    assert "12 items is over the limit of 10" in answer, response.text


@pytest.mark.asyncio
async def test_the_skills_are_loaded_once():
    toolbox = Toolbox()
    host = main.build_server(Models(answers={"agent": "ok"}).client("agent"), toolbox.skills())
    await ask(host, "one")
    await ask(host, "two")
    assert toolbox.calls == ["skills/list", "resources/read"]


@pytest.mark.asyncio
async def test_without_access_the_agent_answers_and_tries_again():
    toolbox = Toolbox(status=403)
    host = main.build_server(Models(answers={"agent": "I cannot check that now."}).client("agent"), toolbox.skills())
    _, answer = await ask(host, "one")
    assert answer == "I cannot check that now."
    toolbox.status = 200
    await ask(host, "two")
    assert toolbox.calls == ["skills/list", "skills/list", "resources/read"]


@pytest.mark.parametrize("toolbox, message", [
    (Toolbox(files={**FILES, "SKILL.md": b"changed"}, listed=FILES), "is not the file"),
    (Toolbox(files={**FILES, "../../evil.py": b"x"}), "unsafe path"),
])
def test_a_wrong_file_is_refused(toolbox, message):
    with pytest.raises(RuntimeError, match=message):
        toolbox.skills().load()


def test_script_arguments():
    assert arguments({"type": "bulk", "dry_run": True, "skip": False, "none": None, "items": 0}) == ["--type", "bulk", "--dry-run", "--items", "0"]
    assert arguments(None) == []


@pytest.mark.asyncio
async def test_blank_input_never_reaches_the_model():
    models = Models()
    _, answer = await ask(main.build_server(models.client("agent"), Toolbox().skills()), "  \n")
    assert answer.startswith("REJECTED") and models.calls == []


@pytest.mark.asyncio
async def test_a_model_error_does_not_leak_to_the_caller():
    models = Models(errors={"agent": RuntimeError("https://private-endpoint/ failed")})
    response, _ = await ask(main.build_server(models.client("agent"), Toolbox().skills()), "hello")
    assert response.json()["status"] == "failed" and "private-endpoint" not in response.text


@pytest.mark.asyncio
async def test_the_record_shows_the_skill_calls_and_no_text(caplog):
    model = Models(answers={"agent": use_the_skill(["--type", "standard", "--items", "12", "--notice", "5"])}).client("agent")
    response, _ = await ask(main.build_server(model, Toolbox().skills()), "SECRET-QUESTION")
    [record] = [r for r in caplog.records if r.name == "agent.records"]
    assert (record.outcome, record.run_id) == ("completed", response.json()["id"]) and int(record.trace_id, 16)
    assert [(t["name"], t["outcome"]) for t in json.loads(record.tool_calls)] == [("load_skill", "ok"), ("run_skill_script", "ok")]
    assert "SECRET" not in str(vars(record)) and "request-rules" not in str(vars(record))


@pytest.mark.asyncio
async def test_the_caller_cannot_change_the_model_the_instructions_or_the_tools():
    models = Models()
    asked = {"model": "other", "instructions": "EVIL", "temperature": 2, "tools": [{"type": "web_search"}], "tool_choice": "none"}
    await ask(main.build_server(models.client("agent"), Toolbox().skills()), "hello", **asked)
    used = models.options[0]
    assert not {"model", "temperature"} & set(used) and used["tool_choice"] == "auto"
    assert "EVIL" not in str(used) and "web_search" not in str(used)
