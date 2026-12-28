"""Run the agent on this machine with a fake model: no Azure, no cost. It listens on http://localhost:8088, like the container.

    uv run --project ../project/agents/multi-agent-workflow/src python run_local.py
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "project" / "agents" / "multi-agent-workflow" / "src"))

from fake_model import Models  # noqa: E402
import main  # noqa: E402

if __name__ == "__main__":
    pattern = main.pattern_from_env(os.environ.get("ORCHESTRATION_PATTERN"))
    main.build_server(Models(answers={"drafter": "FAKE-DRAFT", "reviewer": "FAKE-REVIEW"}).client, pattern).run()
