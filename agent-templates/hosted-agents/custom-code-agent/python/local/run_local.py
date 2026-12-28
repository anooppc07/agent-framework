"""Run the agent on this machine with a fake model: no Azure, no cost. It listens on http://localhost:8088, like the container.

    uv run --project ../project/agents/custom-code-agent/src python run_local.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "project" / "agents" / "custom-code-agent" / "src"))

from fake_model import Models  # noqa: E402
import main  # noqa: E402

if __name__ == "__main__":
    main.build_server(Models(answers={"agent": "FAKE-REPLY"}).client("agent")).run()
