"""Call a deployed agent through the AI gateway with Microsoft Agent Framework (Python).

    uv run call_agent.py "What are the support hours?"
    uv run call_agent.py --stream "What are the support hours?" "And for urgent requests?"

Several questions in one command are one conversation. Settings come from environment variables (see README.md).
Sign in with `az login` first. The token is requested for the gateway's agent app and is never printed or stored.
"""
import argparse
import asyncio
import os
import sys

from agent_framework import Agent
from agent_framework.openai import OpenAIChatClient
from azure.identity import DefaultAzureCredential, get_bearer_token_provider
from openai import APIStatusError, AsyncOpenAI

AGENT_NAME = "instruction-based-agent"
AGENT_KIND = "prompt"          # prompt or hosted: the gateway path differs


def setting(name: str, default: str = "") -> str:
    value = os.getenv(name, default).strip()
    if not value:
        sys.exit(f"Set the environment variable {name} (see README.md).")
    return value


def build_agent(token_provider) -> Agent:
    """The deployed agent, as an Agent Framework agent. Its instructions, model and tools live on the server."""
    name = setting("AGENT_NAME", AGENT_NAME)
    base = f"{setting('GATEWAY_URL').rstrip('/')}/ai/{setting('PROJECT')}/{name}"
    hosted = AGENT_KIND == "hosted"

    async def bearer_token() -> str:
        return await asyncio.to_thread(token_provider)      # cached and renewed by azure-identity

    client = AsyncOpenAI(
        base_url=f"{base}/endpoint/protocols/openai" if hosted else f"{base}/openai/v1",
        default_query={"api-version": "v1"} if hosted else None,
        api_key=bearer_token,
        timeout=180,
    )
    # The client library requires a model name. The deployed agent decides the model, not the caller.
    return Agent(client=OpenAIChatClient(model=name, async_client=client), name=name)


def new_text(update) -> str:
    """The text that this update adds. A stream ends by repeating the whole text, marked "replace": do not print that again."""
    return "".join(c.text for c in update.contents if c.type == "text" and c.merge_mode != "replace")


async def ask(agent: Agent, questions: list[str], stream: bool) -> None:
    session = agent.create_session()
    for question in questions:
        if stream:
            async for update in agent.run(question, session=session, stream=True):
                print(new_text(update), end="", flush=True)
            print()
        else:
            print((await agent.run(question, session=session)).text)


def status_error(error: BaseException | None) -> APIStatusError | None:
    while error is not None and not isinstance(error, APIStatusError):
        error = error.__cause__ or error.__context__
    return error


def main() -> None:
    parser = argparse.ArgumentParser(description="Call a deployed agent through the AI gateway.")
    parser.add_argument("questions", nargs="+")
    parser.add_argument("--stream", action="store_true", help="print the answer as it arrives")
    args = parser.parse_args()
    provider = get_bearer_token_provider(DefaultAzureCredential(), f"{setting('AGENTS_APP_ID')}/.default")
    try:
        asyncio.run(ask(build_agent(provider), args.questions, args.stream))
    except Exception as error:
        refused = status_error(error)
        if refused is None:
            raise
        correlation = refused.response.headers.get("x-correlation-id", "-")
        sys.exit(f"The gateway answered HTTP {refused.status_code} (x-correlation-id: {correlation}): {refused.response.text[:500]}")


if __name__ == "__main__":
    main()
