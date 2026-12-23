# Hosted agent that runs an orchestration. Based on the Microsoft Foundry sample
# samples/python/hosted-agents/agent-framework/responses/01-basic (Copyright (c) Microsoft) and on the Agent Framework
# orchestration samples. Changes from the sample:
# - the model is the project's gateway connection ("<connection>/<model>", set by the pipeline in
#   AZURE_AI_MODEL_DEPLOYMENT_NAME from agent.yaml `model`), so every model call goes through the AI gateway;
# - the agent is a WORKFLOW (orchestration_flow.py), hosted with ResponsesHostServer(workflow=..., parse_response=...). That needs
#   hosting 1.0.0b261106 or newer, so this template's lock is NOT the platform sample's lock (README, "Packages");
# - it does NOT set store:false, and it overrides no store: the host's default store keeps the conversation;
# - ORCHESTRATION_PATTERN picks the pattern; an unknown value stops the agent at start (a typo must not quietly switch pattern);
# - build_server(client_for, pattern) holds all the behaviour and touches no Azure, so tests and local/run_local.py can give it
#   a fake model.

import logging
import os

from agent_framework.foundry import FoundryChatClient
from agent_framework_foundry_hosting import ResponsesHostServer, WorkflowTurn
from azure.identity import DefaultAzureCredential

from orchestration_flow import StreamAgent, build_group_chat, build_sequential

log = logging.getLogger(__name__)

PATTERNS = ("sequential", "group-chat")
MAX_ROUNDS = 4  # drafter, reviewer, drafter, reviewer


def pattern_from_env(value: str | None) -> str:
    """ORCHESTRATION_PATTERN: unset or blank means sequential; anything else must be exactly one of PATTERNS."""
    if value is None or not value.strip():
        return "sequential"
    if value not in PATTERNS:
        raise RuntimeError(f"ORCHESTRATION_PATTERN is {value!r}, which is not one of: {', '.join(PATTERNS)}.")
    return value


async def parse_response(request) -> WorkflowTurn:
    """Start a turn from the user's text. A blank request is answered by the workflow, not here.

    Raising here would reach the caller as a generic server_error, indistinguishable from an outage.
    """
    return WorkflowTurn(input=await request.get_input_text() or " ")


def make_workflow(client_for, pattern: str):
    """The factory the host calls for every request: a FRESH workflow each time (workflows are not shared across requests),
    with the same executor ids each time, so a checkpoint can be restored into it."""
    def build(request):
        def agent(name: str, role: str) -> StreamAgent:
            return StreamAgent(client=client_for(name), name=name, instructions=role)

        if pattern == "group-chat":
            # In a group chat every agent sees the whole conversation, so overlapping instructions make them repeat each other
            # (seen against a real model in the earlier template: three identical turns out of six). Give each a different job
            # and tell them not to restate earlier messages.
            drafter = agent("drafter", "You write the draft. On your first turn write one short draft answering the "
                            "user. On later turns apply the reviewer's feedback and reply with the revised draft only. "
                            "Never repeat a draft you already wrote.")
            reviewer = agent("reviewer", "You give feedback and never rewrite the draft. Reply with one sentence naming "
                             "one concrete change to make. Do not repeat earlier feedback.")
            order = ["drafter", "reviewer"]
            return build_group_chat([drafter, reviewer], max_rounds=MAX_ROUNDS,
                                    selection_func=lambda s: order[s.current_round % len(order)])
        drafter = agent("drafter", "Draft a clear answer to the user's request.")
        reviewer = agent("reviewer", "Review the draft above. Reply with the improved final text only.")
        return build_sequential([drafter, reviewer])
    return build


def build_server(client_for, pattern: str = "sequential") -> ResponsesHostServer:
    """The whole agent. `client_for(name)` returns the chat client for the agent of that name: main() returns the real one for
    both, tests and local/run_local.py return a fake that answers differently per name. `pattern` must already be valid:
    pattern_from_env() is the one place that refuses an unknown value."""
    return ResponsesHostServer(workflow=make_workflow(client_for, pattern), parse_response=parse_response)


def client_factory(credential):
    """A NEW chat client for every agent of every request. The host refuses a client it has already seen ("Native workflow
    requests cannot share workflows, executors, agents, clients, or providers"), so one client built at start answered the first
    request and failed every later one (found 2026-12-18 against a real model). The credential is shared: it is not a client.
    The two settings are read from the environment (the platform sets them) each time a client is built."""
    def new_client(name: str) -> FoundryChatClient:
        return FoundryChatClient(
            project_endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"],
            model=os.environ["AZURE_AI_MODEL_DEPLOYMENT_NAME"],
            credential=credential,
        )
    return new_client


def main():
    # Settings come from environment variables: agent.yaml `environment`, env/<environment>.env, and the platform's
    # (PLATFORM_ENVIRONMENT, PLATFORM_PROJECT, AZURE_AI_MODEL_DEPLOYMENT_NAME). Foundry sets FOUNDRY_PROJECT_ENDPOINT.
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "WARNING"))
    model_name = os.getenv("AZURE_AI_MODEL_DEPLOYMENT_NAME")
    if not model_name:
        raise RuntimeError("AZURE_AI_MODEL_DEPLOYMENT_NAME is not set (the pipeline sets it from agent.yaml `model`).")
    if not os.getenv("FOUNDRY_PROJECT_ENDPOINT"):
        raise RuntimeError("FOUNDRY_PROJECT_ENDPOINT is not set (Foundry sets it in the hosted container).")
    pattern = pattern_from_env(os.environ.get("ORCHESTRATION_PATTERN"))
    log.info("starting in %s (project %s, pattern %s)", os.getenv("PLATFORM_ENVIRONMENT", "local"),
             os.getenv("PLATFORM_PROJECT", "-"), pattern)
    build_server(client_factory(DefaultAzureCredential()), pattern).run()


if __name__ == "__main__":
    main()
