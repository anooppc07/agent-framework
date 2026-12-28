"""Give the human-approval agent a task and decide on its draft, through the AI gateway.

    uv run review.py "Write a two-line notice that the service portal will be unavailable on Saturday morning."

The draft is printed. You approve it, ask for a revision, or reject it. Settings come from environment variables (see README.md).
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
    base = f"{setting('GATEWAY_URL').rstrip('/')}/ai/{setting('PROJECT')}/{setting('AGENT_NAME', 'human-approval')}"
    return OpenAI(base_url=f"{base}/endpoint/protocols/openai", default_query={"api-version": "v1"}, api_key=token_provider, timeout=180)


def ask_reviewer() -> dict:
    while True:
        action = input("approve, revise or reject? ").strip().lower()
        if action in ("approve", "reject"):
            return {"action": action}
        if action == "revise":
            return {"action": "revise", "feedback": input("What should change? ").strip()}


def review(client: OpenAI, task: str) -> None:
    # The pause belongs to a conversation, so the task and the decision are sent in the same one.
    conversation = client.conversations.create().id
    message: str | list = task
    while True:
        # The client library requires a model name. The deployed agent decides the model, not the caller.
        response = client.responses.create(model="agent", input=message, conversation=conversation)
        if response.status != "completed":
            sys.exit(f"The agent failed: {response.error.message if response.error else response.status}")
        pending = next((item for item in response.output if item.type == "function_call" and item.name == "request_info"), None)
        if pending is None:
            print(response.output_text)
            return
        request = json.loads(pending.arguments)["request"]
        print(f"\n--- Draft, round {request['round']} ---\n{request['draft']}\n---")
        message = [{"type": "function_call_output", "call_id": pending.call_id, "output": json.dumps(ask_reviewer())}]


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit('usage: uv run review.py "your task"')
    provider = get_bearer_token_provider(DefaultAzureCredential(), f"{setting('AGENTS_APP_ID')}/.default")
    try:
        review(connect(provider), sys.argv[1])
    except APIStatusError as error:
        correlation = error.response.headers.get("x-correlation-id", "-")
        sys.exit(f"The gateway answered HTTP {error.status_code} (x-correlation-id: {correlation}): {error.response.text[:500]}")


if __name__ == "__main__":
    main()
