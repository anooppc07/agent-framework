"""Start the template's real server with NO Application Insights connection string, answer one request, and print what
the host logged at start. Not a test: test_observability.py starts it in a fresh process.

    python -I -B startup_scenario.py '{"src": ..., "local": ...}'
"""
import asyncio
import json
import logging
import sys

sys.dont_write_bytecode = True
spec = json.loads(sys.argv[1])
sys.path.insert(0, spec["src"])
sys.path.insert(0, spec["local"])

import httpx  # noqa: E402

from fake_model import Models  # noqa: E402
import main  # noqa: E402

logging.basicConfig(level=logging.INFO)
srv = main.build_server(Models(answers={"agent": "FAKE-REPLY"}).client("agent"))


async def go():
    async with srv.router.lifespan_context(srv):        # the host logs its start-up lines when the app starts
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=srv), base_url="http://h") as c:
            r = await c.post("/responses", json={"input": "hi"}, timeout=30)
            print("STATUS", r.json()["status"])


asyncio.run(go())
