"""Talk to the handoff agent, through the AI gateway.

    uv run chat.py

Type a message and press Enter. A blank line ends the chat. When the agent wants to make a change, you approve or refuse it. Settings come from environment variables (see README.md).
Sign in with `az login` first. The token is requested for the gateway's agent app and is never printed or stored.
"""
import json
import os
import sys

from azure.identity import DefaultAzureCredential, get_bearer_token_provider
from openai import APIStatusError, OpenAI


def setting(name: str, default: str = "") -> str:
    value = os.getenv(name, default).strip()
    if not value:
        sys.exit(f"Set the environment variable {name} (see README.md).")
    return value


def connect(token_provider) -> OpenAI:
    base = f"{setting('GATEWAY_URL').rstrip('/')}/ai/{setting('PROJECT')}/{setting('AGENT_NAME', 'handoff-with-memory')}"
    return OpenAI(base_url=f"{base}/endpoint/protocols/openai", default_query={"api-version": "v1"}, api_key=token_provider, timeout=180)


def next_input(response) -> str | list | None:
    """What to send next, or None to stop. An agent that waits for the user accepts only an answer to its request."""
    approval = next((item for item in response.output if item.type == "mcp_approval_request"), None) if response else None
    if approval:
        agreed = input(f"The agent wants to run {approval.name} with {approval.arguments}. Approve? (yes/no) ").strip().lower() == "yes"
        return [{"type": "mcp_approval_response", "approval_request_id": approval.id, "approve": agreed}]
    text = input("You: ").strip()
    if not text:
        return None
    waiting = next((item for item in response.output if item.type == "function_call" and item.name == "request_info"), None) if response else None
    if waiting is None:
        return text
    answer = json.dumps([{"role": "user", "contents": [{"type": "text", "text": text}]}], ensure_ascii=False)
    return [{"type": "function_call_output", "call_id": waiting.call_id, "output": answer}]


def chat(client: OpenAI) -> None:
    conversation, response = client.conversations.create().id, None
    while (message := next_input(response)) is not None:
        # The client library requires a model name. The deployed agent decides the model, not the caller.
        response = client.responses.create(model="agent", input=message, conversation=conversation)
        if response.status != "completed":
            sys.exit(f"The agent failed: {response.error.message if response.error else response.status}. Start a new chat.")
        if response.output_text:
            print(f"Agent: {response.output_text}")


def main() -> None:
    provider = get_bearer_token_provider(DefaultAzureCredential(), f"{setting('AGENTS_APP_ID')}/.default")
    try:
        chat(connect(provider))
    except APIStatusError as error:
        correlation = error.response.headers.get("x-correlation-id", "-")
        sys.exit(f"The gateway answered HTTP {error.status_code} (x-correlation-id: {correlation}): {error.response.text[:500]}")


if __name__ == "__main__":
    main()
