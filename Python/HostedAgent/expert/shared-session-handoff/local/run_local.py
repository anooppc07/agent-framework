"""Run the agent on this machine with a fake model and the local Cosmos emulator. Port 8088, like the hosted container.

    # once: start the emulator and wait until it answers (see README, "Run it locally")
    podman compose -f ../../../../../_shared/cosmos-emulator.compose.yml up -d
    uv run --project ../project/agents/handoff-hosted-agent/src --no-dev --with aiohttp python local/run_local.py
    curl -s localhost:8088/responses -H "Content-Type: application/json" -H "x-agent-user-id: alice" \
         -d '{"input":"Please refund the duplicate charge on order 8812","conversation":{"id":"c1"}}'

Not copied to your project: local/ stays in this template folder. It runs the SAME build_server() as the container, so what you
see here is the agent's behaviour (handoff, the approval pause, the stored state); only the model is fake, and the Cosmos
account is the emulator.

The model is fake and STATELESS: it decides from the messages it is shown, not from a counter in memory, so you can stop this
script in the middle of a conversation (Ctrl+C or kill -9), start it again and carry on. The conversation lives in the emulator
database `handoff-local` and the pause in the host's own store under ~/.agentserver (set AGENTSERVER_STATE_ROOT to move it).
Stopping the emulator container (`down`) deletes the database with it.

The words it reacts to: "refund" -> triage hands off to billing, billing asks for a refund (you approve it); "crash", "app" or
"phone" -> tech support; anything else -> a plain reply.
"""
import asyncio
import json
import sys
import uuid
from pathlib import Path

sys.dont_write_bytecode = True      # keep __pycache__ out of the template folder
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "project" / "agents" / "handoff-hosted-agent" / "src"))
sys.path.insert(0, str(HERE.parents[4] / "_shared"))      # local/ -> shared-session-handoff/ -> expert/ -> HostedAgent/ -> Python/ -> the repository root

from agent_framework import Content  # noqa: E402
from azure.cosmos.aio import CosmosClient  # noqa: E402
from fake_model import Models  # noqa: E402
from setup_cosmos import EMULATOR_ENDPOINT, EMULATOR_KEY, setup  # noqa: E402

import main  # noqa: E402
from app.settings import DEV_PEPPER, Settings  # noqa: E402

DATABASE = "handoff-local"


def _call(name: str, **arguments) -> Content:
    return Content.from_function_call(call_id=f"call-{uuid.uuid4().hex[:8]}", name=name, arguments=json.dumps(arguments))


def fake_answer(messages: list[tuple[str, str]]):
    """What the model says next, decided only from what it is shown."""
    roles = [role for role, _ in messages]
    text = " ".join(t for _, t in messages).lower()
    if "refund queued" in text:                                   # the tool already ran
        return "The refund is queued. Is there anything else?"
    if "tool" in roles and "refund" in text:                      # handed to billing: ask for the refund
        return _call("submit_refund", order_id="8812", amount="450 THB", reason="duplicate charge")
    if "tool" not in roles and "refund" in text:                  # triage: hand off
        return _call("handoff_to_billing")
    if "tool" not in roles and any(w in text for w in ("crash", "app", "phone")):
        return _call("handoff_to_tech_support")
    if "tool" in roles:
        return "Tech support here: please restart the app, then update it."
    return "Hello. How can I help?"


if __name__ == "__main__":
    print(f"setting up database {DATABASE!r} on the emulator at {EMULATOR_ENDPOINT} ...", flush=True)
    asyncio.run(setup(database=DATABASE))                       # idempotent: a restart keeps the conversation
    client = CosmosClient(EMULATOR_ENDPOINT, credential=EMULATOR_KEY)   # built outside that loop: the host runs its own
    models = Models(answers={"shared": fake_answer})
    main.build_server(
        lambda: models.client("shared"),     # a NEW client per agent per request (the host refuses a shared one)
        client,
        pepper=DEV_PEPPER,
        tenant_id="local",
        settings=Settings(cosmos_db=DATABASE),
    ).run()
