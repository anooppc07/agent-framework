"""Run the agent on this machine: a fake model, a fake credential and a stand-in gateway. No Azure, no network.

    uv run --project project/agents/delegating-hosted-agent/src --no-dev python local/run_local.py
    curl -s localhost:8088/responses -d '{"input":"ask: What is the leave policy?"}'

Not copied to your project: local/ stays in this template folder. It runs the SAME build_server() as the container. Only
three things are fake: the model (it asks `my-project/my-prompt-agent` when the request starts with "ask:"), the credential
(it hands out a fixed string) and the gateway (a tiny HTTP server on a free port that answers STAND-IN-ANSWER).
"""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.dont_write_bytecode = True      # keep __pycache__ out of the template folder
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "project" / "agents" / "delegating-hosted-agent" / "src"))

from agent_framework import Content  # noqa: E402
from fake_model import Models  # noqa: E402
import main  # noqa: E402

AGENT = "my-project/my-prompt-agent"


class StandInGateway(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        body = json.dumps({"output": [{"type": "message", "content": [{"type": "output_text", "text": "STAND-IN-ANSWER"}]}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class FakeCredential:
    def get_token(self, *scopes, **kwargs):
        return type("Token", (), {"token": "local-fake-token", "expires_on": 4102444800})()


def model_answer(messages):
    """Ask the agent when the user text starts with "ask:", then reply with what the tool returned."""
    tools = [t for r, t in messages if r == "tool"]
    if tools:
        return "The other agent said: " + tools[-1]
    user = [t for r, t in messages if r == "user"][-1]
    if user.lower().startswith("ask:"):
        return Content.from_function_call(call_id="c1", name="ask_agent",
                                          arguments=json.dumps({"agent": AGENT, "question": user[4:].strip() or "hello"}))
    return "FAKE-REPLY"


if __name__ == "__main__":
    gateway = ThreadingHTTPServer(("127.0.0.1", 0), StandInGateway)
    threading.Thread(target=gateway.serve_forever, daemon=True).start()
    models = Models(answers={"agent": model_answer})
    main.build_server(models.client("agent"), FakeCredential(), f"http://127.0.0.1:{gateway.server_address[1]}",
                      "local-scope/.default", (AGENT,)).run()
