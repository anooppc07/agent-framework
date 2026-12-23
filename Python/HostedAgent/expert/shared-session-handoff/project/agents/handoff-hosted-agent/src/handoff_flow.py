"""The customer-support handoff: triage -> billing | tech_support. Adapted from the verified research build
(templates/hosted-agent/shared-session/patterns/handoff/src/agent/workflows/handoff.py).

IMPORTANT: the live handoff conversation is shared by every participant. policy.yaml governs the shared FACTS channel
only. Anything said in the conversation (the user's raw messages, billing's replies, the refund reason as text) is visible
to tech_support too. If billing details must stay out of the technical agent's context, handoff is the wrong pattern
for that pair: put them in separate services.

Build everything here, per call. The hosting layer rejects agents, clients, tools or providers reused across requests
("Native workflow requests cannot share ..."), so make_workflow() builds a FRESH workflow and a FRESH refund tool every time.
"""
from __future__ import annotations

import logging
from typing import Callable

from agent_framework import Agent, Workflow, tool
from agent_framework.orchestrations import HandoffBuilder

log = logging.getLogger("hosted.handoff.refund")

WORKFLOW_NAME = "customer_support"

# make_agent(name, instructions, description, tools) -> an Agent built with handoff_participant=True
AgentMaker = Callable[..., Agent]

# Every refund that actually ran, as (order_id, amount). A real payments call replaces the body of submit_refund; this
# list is what the tests (and local/run_local.py) read to prove the refund ran exactly once.
REFUND_CALLS: list[tuple[str, str]] = []


def _refund_tool():
    @tool(approval_mode="always_require")
    def submit_refund(order_id: str, amount: str, reason: str) -> str:
        """Submit a refund request (human approval required)."""
        # EDIT: replace with your payments API call. It must be idempotent on (order_id, amount): approval plus a
        # resume guarantees once per checkpoint, not once in the world.
        REFUND_CALLS.append((order_id, amount))
        log.warning("REFUND-RAN order=%s amount=%s", order_id, amount)   # an audit line: one per real execution (WARNING so the default log level shows it)
        return f"Refund queued for {order_id}: {amount}"

    return submit_refund


def build_handoff_workflow(make_agent: AgentMaker) -> Workflow:
    triage = make_agent(
        "triage",
        "Classify the request. Publish customer_intent and order_id. "
        "Hand off billing issues to billing and device issues to tech_support. "
        "Never repeat card numbers or national ids back to the user.",
        "Front door. Routes customers.",
    )
    billing = make_agent(
        "billing",
        "Handle refunds and charges. Publish refund_reason and refund_status.",
        "Refunds, invoices, charges.",
        [_refund_tool()],
    )
    tech = make_agent(
        "tech_support",
        "Fix device and app problems. Publish device_model and resolution.",
        "Device and app troubleshooting.",
    )
    return (
        HandoffBuilder(name=WORKFLOW_NAME, participants=[triage, billing, tech])  # no checkpoint_storage when hosted (F7)
        .with_start_agent(triage)
        .add_handoff(triage, [billing, tech])
        .add_handoff(billing, [triage])
        .add_handoff(tech, [triage])
        .build()
    )
