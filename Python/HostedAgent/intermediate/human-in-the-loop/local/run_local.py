"""Run the agent on this machine with a fake model: no Azure, no network. Port 8088, like the hosted container.

    uv run --project ../project/agents/approval-hosted-agent/src --no-dev python local/run_local.py
    curl -s localhost:8088/responses -H "Content-Type: application/json" \
         -d '{"input":"Write a launch email","conversation":{"id":"c1"}}'

Not copied to your project: local/ stays in this template folder. It runs the SAME build_server() as the container, so
what you see here is the agent's behaviour (the pause, the review, the refusals); only the model is fake.
The pause is stored under ~/.agentserver (set AGENTSERVER_STATE_ROOT to move it), so it survives stopping and starting this
script, as it would survive a restart of the container on Foundry's own store.
"""
import sys
from pathlib import Path

sys.dont_write_bytecode = True      # keep __pycache__ out of the template folder
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "project" / "agents" / "approval-hosted-agent" / "src"))

from fake_model import Models  # noqa: E402
import main  # noqa: E402

if __name__ == "__main__":
    main.build_server(Models(answers={"drafter": "FAKE-DRAFT"}).client("drafter")).run()
