# Observability hosted agent. Based on the Microsoft Foundry sample
# samples/python/hosted-agents/agent-framework/responses/01-basic (Copyright (c) Microsoft) and on the platform's
# basic-code-agent. Changes from the sample:
# - one example tool, get_ticket_status, so a trace has a tool call in it (replace it with your own);
# - what a trace may hold is set in agent.yaml `environment` (the two content switches), not here: this code records
#   nothing itself, the host library writes the spans;
# - the model is the project's gateway connection ("<connection>/<model>", set by the pipeline in
#   AZURE_AI_MODEL_DEPLOYMENT_NAME from agent.yaml `model`), so every model call goes through the AI gateway;
# - a blank request is refused before the model is called (the host forwards blank input to the model);
# - a failed model call reaches the caller as one generic line (the host copies the exception text into the response);
# - build_server(client) holds all the behaviour and touches no Azure, so tests and local/run_local.py can give it a fake model.

import logging
import os

from agent_framework import (Agent, AgentContext, AgentMiddleware, AgentResponse, AgentResponseUpdate, Content, Message,
                             MiddlewareTermination, ResponseStream, tool)
from agent_framework.foundry import FoundryChatClient
from agent_framework_foundry_hosting import ResponsesHostServer
from azure.identity import DefaultAzureCredential

log = logging.getLogger(__name__)

INSTRUCTIONS = "You are a support assistant. Keep your answers brief. Use the tool for ticket data."
REJECTED = "REJECTED: input must be a non-empty string"
MODEL_FAILED = "The model call failed. See the agent's logs."


@tool(approval_mode="never_require")
def get_ticket_status(ticket_id: str) -> str:
    """Return the status of a support ticket. Example only: replace it with a call to one of your project's tools."""
    return f"Ticket {ticket_id} is open."


class RejectBlankInput(AgentMiddleware):
    """Answer a blank request with REJECTED and no model call. The reply is a normal, completed response: the host turns an
    exception into a generic server_error that a caller cannot tell from an outage."""

    async def process(self, context: AgentContext, call_next):
        last = [m.text for m in context.messages if m.role == "user"][-1:]
        if last and (last[0] or "").strip():
            await call_next()
            return
        if context.stream:      # the host always runs the agent in streaming mode
            async def refusal():
                yield AgentResponseUpdate(role="assistant", contents=[Content.from_text(REJECTED)])
            context.result = ResponseStream(refusal(), finalizer=AgentResponse.from_updates)
        else:
            context.result = AgentResponse(messages=[Message("assistant", [REJECTED])])
        raise MiddlewareTermination()


class SafeAgent(Agent):
    """An Agent whose errors reach the caller as one generic line. The host copies str(exception) into the response, and a
    model error can carry the endpoint or a request id. The real exception is logged here (and is in the host's traces)."""

    def run(self, *args, stream=False, **kwargs):
        inner = super().run(*args, stream=stream, **kwargs)
        if not stream:
            async def once():
                try:
                    return await inner
                except Exception:
                    log.exception("model call failed")
                    raise RuntimeError(MODEL_FAILED) from None
            return once()

        async def updates():
            try:
                async for update in inner:
                    yield update
                await inner.get_final_response()       # lets the inner stream finish its own result hooks
            except Exception:
                log.exception("model call failed")
                raise RuntimeError(MODEL_FAILED) from None
        return ResponseStream(updates(), finalizer=AgentResponse.from_updates)


def build_server(client) -> ResponsesHostServer:
    """The whole agent on a given chat client. main() passes the real one; tests and local/run_local.py pass a fake."""
    agent = SafeAgent(
        client=client,
        instructions=INSTRUCTIONS,
        tools=[get_ticket_status],
        middleware=[RejectBlankInput()],
        # History is managed by the hosting infrastructure, so the service doesn't store it.
        default_options={"store": False},
    )
    return ResponsesHostServer(agent)


def main():
    # Settings come from environment variables: agent.yaml `environment`, env/<environment>.env, and the platform's
    # (PLATFORM_ENVIRONMENT, PLATFORM_PROJECT, AI_GATEWAY_URL, AZURE_AI_MODEL_DEPLOYMENT_NAME). Foundry sets
    # FOUNDRY_PROJECT_ENDPOINT in the hosted container.
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "WARNING"))
    model_name = os.getenv("AZURE_AI_MODEL_DEPLOYMENT_NAME")
    if not model_name:
        raise RuntimeError("AZURE_AI_MODEL_DEPLOYMENT_NAME is not set (the pipeline sets it from agent.yaml `model`).")
    if not os.getenv("FOUNDRY_PROJECT_ENDPOINT"):
        raise RuntimeError("FOUNDRY_PROJECT_ENDPOINT is not set (Foundry sets it in the hosted container).")

    client = FoundryChatClient(
        project_endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"],
        model=model_name,
        credential=DefaultAzureCredential(),
    )
    build_server(client).run()


if __name__ == "__main__":
    main()
