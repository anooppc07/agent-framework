"""Run the agent on this machine with a fake model: no Azure, no network. Port 8088, like the hosted container.

    uv run --project ../project/agents/observability-hosted-agent/src --no-dev python local/run_local.py
    curl -s localhost:8088/responses -d '{"input":"Reply with the single word OK."}'

Not copied to your project: local/ stays in this template folder. It runs the SAME build_server() as the container, so
what you see here is the agent's behaviour (the blank-input refusal, the generic error line); only the model is fake.
"""
import sys
from pathlib import Path

sys.dont_write_bytecode = True      # keep __pycache__ out of the template folder
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "project" / "agents" / "observability-hosted-agent" / "src"))

from fake_model import Models  # noqa: E402
import main  # noqa: E402

if __name__ == "__main__":
    main.build_server(Models(answers={"agent": "FAKE-REPLY"}).client("agent")).run()
