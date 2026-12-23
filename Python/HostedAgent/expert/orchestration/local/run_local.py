"""Run the agent on this machine with a fake model: no Azure, no network. Port 8088, like the hosted container.

    uv run --project ../project/agents/orchestration-hosted-agent/src --no-dev python local/run_local.py
    ORCHESTRATION_PATTERN=group-chat uv run --project ../project/agents/orchestration-hosted-agent/src --no-dev python local/run_local.py
    curl -s localhost:8088/responses -H "Content-Type: application/json" -d '{"input":"Write a tagline."}'

Not copied to your project: local/ stays in this template folder. It runs the SAME build_server() and the SAME
pattern_from_env() as the container, so what you see here is the agent's behaviour (the chain, the chat, the refusals);
only the model is fake. The drafter answers FAKE-DRAFT and the reviewer FAKE-REVIEW.
"""
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True      # keep __pycache__ out of the template folder
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "project" / "agents" / "orchestration-hosted-agent" / "src"))

from fake_model import Models  # noqa: E402
import main  # noqa: E402

if __name__ == "__main__":
    pattern = main.pattern_from_env(os.environ.get("ORCHESTRATION_PATTERN"))
    main.build_server(Models(answers={"drafter": "FAKE-DRAFT", "reviewer": "FAKE-REVIEW"}).client, pattern).run()
