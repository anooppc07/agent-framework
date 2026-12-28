"""Run the agent on this machine with a fake model and an in-memory store: no Azure, no cost. It listens on http://localhost:8088.

    uv run --project ../project/agents/handoff-with-memory/src python run_local.py

Send the header x-agent-user-id: it names the user for a local request (on Foundry the platform sets it). The fake model reacts to
words: "change" goes to requests and asks for approval; "sign in" or "portal" goes to technical_support. The memory is lost when you
stop this script.
"""
import json
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "project" / "agents" / "handoff-with-memory" / "src"))

from agent_framework import Content  # noqa: E402

from app.settings import DEV_PEPPER  # noqa: E402
from fake_cosmos import FakeCosmosClient  # noqa: E402
from fake_model import Models  # noqa: E402
import main  # noqa: E402


def call(name, **arguments):
    return Content.from_function_call(call_id=f"call-{uuid.uuid4().hex[:8]}", name=name, arguments=json.dumps(arguments))


def fake_answer(messages):
    """What the model says next, decided only from what it is shown."""
    handed_off = any(role == "tool" for role, _ in messages)
    text = " ".join(t for _, t in messages).lower()
    if "change recorded" in text:
        return "The change is recorded. Is there anything else?"
    if "change" in text:
        return call("submit_change", request_number="8812", change="15 January", reason="asked by the user") if handed_off \
            else call("handoff_to_requests")
    if handed_off:
        return "Please clear the browser cache and sign in again."
    if "sign in" in text or "portal" in text:
        return call("handoff_to_technical_support")
    return "Hello. Do you want to change a request, or do you have a problem with a system?"


if __name__ == "__main__":
    models = Models(answers={"shared": fake_answer})
    main.build_server(lambda: models.client("shared"), FakeCosmosClient(), pepper=DEV_PEPPER, tenant_id="local").run()
