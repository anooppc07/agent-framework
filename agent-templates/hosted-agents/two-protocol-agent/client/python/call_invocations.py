"""Send a one-shot job to the agent with the Invocations protocol, through the AI gateway.

    uv run call_invocations.py "What are the support hours?"
    uv run call_invocations.py --stream "What are the support hours?"

Nothing is remembered between calls. For a conversation use call_agent.py. Settings come from environment variables (see README.md).
Sign in with `az login` first. The token is requested for the gateway's agent app and is never printed or stored.
"""
import argparse
import json
import os
import sys

import httpx
from azure.identity import DefaultAzureCredential


def setting(name: str, default: str = "") -> str:
    value = os.getenv(name, default).strip()
    if not value:
        sys.exit(f"Set the environment variable {name} (see README.md).")
    return value


def invoke(text: str, stream: bool, token: str) -> None:
    base = f"{setting('GATEWAY_URL').rstrip('/')}/ai/{setting('PROJECT')}/{setting('AGENT_NAME', 'two-protocol-agent')}"
    with httpx.stream("POST", f"{base}/endpoint/protocols/invocations", params={"api-version": "v1"}, timeout=180,
                      headers={"Authorization": f"Bearer {token}"}, json={"input": text, "stream": stream}) as response:
        if response.status_code != 200:
            correlation = response.headers.get("x-correlation-id", "-")
            sys.exit(f"The gateway answered HTTP {response.status_code} (x-correlation-id: {correlation}): {response.read().decode()[:500]}")
        if not stream:
            print(json.loads(response.read())["output"])
            return
        for line in response.iter_lines():
            if not line.startswith("data: "):
                continue
            event = json.loads(line.removeprefix("data: "))
            if event["type"] == "delta":
                print(event["text"], end="", flush=True)
            elif event["type"] == "error":
                sys.exit(f"\nThe agent failed: {event['message']}")
        print()


def main() -> None:
    parser = argparse.ArgumentParser(description="Send a one-shot job to a deployed agent.")
    parser.add_argument("text")
    parser.add_argument("--stream", action="store_true", help="print the answer as it arrives")
    args = parser.parse_args()
    invoke(args.text, args.stream, DefaultAzureCredential().get_token(f"{setting('AGENTS_APP_ID')}/.default").token)


if __name__ == "__main__":
    main()
