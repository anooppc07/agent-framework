"""One tracing scenario in ONE fresh process. Not a test: the tests start it with `python -I -B trace_scenario.py '<json>'`.

Why a process per scenario: the host library installs a single global OpenTelemetry tracer provider the first time a
server is built, and it reads the content switches then. A second server in the same process cannot change them.

It builds the template's REAL server (main.build_server) on a hand-written fake model, attaches a real in-memory span
exporter after the host has configured tracing, sends the requests, and prints one line: RESULT <json>.
The settings (ENABLE_SENSITIVE_DATA and so on) come from the environment the test gives this process.

spec: {"src": path, "local": path, "requests": [{"input": str|null, "reply": str, "tool_arg": str|null, "error": str|null,
       "echo": bool, "delay": float}]}
"""
import asyncio
import json
import sys

sys.dont_write_bytecode = True
spec = json.loads(sys.argv[1])
sys.path.insert(0, spec["src"])
sys.path.insert(0, spec["local"])

import httpx  # noqa: E402
from agent_framework import Content  # noqa: E402
from opentelemetry import trace  # noqa: E402
from opentelemetry.sdk.trace.export import SimpleSpanProcessor  # noqa: E402
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter  # noqa: E402

from fake_model import Models  # noqa: E402
import main  # noqa: E402


def answer_for(req):
    def answer(msgs):
        if req.get("echo"):
            return "ECHO:" + [t for r, t in msgs if r == "user"][-1]
        if req.get("tool_arg") and not any(r == "tool" for r, _ in msgs):      # first call: ask for the tool
            return Content.from_function_call(call_id="c1", name="get_ticket_status",
                                              arguments=json.dumps({"ticket_id": req["tool_arg"]}))
        return req.get("reply", "FAKE-REPLY")
    return answer


async def one(srv, req):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=srv), base_url="http://host") as c:
        r = await c.post("/responses", json={} if "input" not in req else {"input": req["input"]}, timeout=30)
    body = r.json()
    text = " ".join(p.get("text", "") for i in body.get("output", []) for p in i.get("content", []) or [])
    return {"http": r.status_code, "status": body.get("status"), "text": text, "code": (body.get("error") or {}).get("code"),
            "message": (body.get("error") or {}).get("message")}


async def go():
    reqs = spec["requests"]
    errors = {"agent": RuntimeError(reqs[0]["error"])} if reqs[0].get("error") else {}
    models = Models(answers={"agent": answer_for(reqs[0])}, errors=errors,
                    delays={"agent": reqs[0].get("delay", 0)})
    if len(reqs) > 1:       # one answer function for all requests: each request carries its own marker in its input
        models.answers["agent"] = lambda msgs: "ECHO:" + [t for r, t in msgs if r == "user"][-1]
    srv = main.build_server(models.client("agent"))       # the host configures tracing HERE
    exporter = InMemorySpanExporter()
    provider = trace.get_tracer_provider()
    attached = hasattr(provider, "add_span_processor")
    if attached:
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    results = await asyncio.gather(*[one(srv, r) for r in reqs])
    spans = []
    for s in exporter.get_finished_spans():
        spans.append({
            "name": s.name, "trace_id": format(s.context.trace_id, "032x"),
            "attrs": {k: str(v) for k, v in (s.attributes or {}).items()},
            "events": [{"name": e.name, "attrs": {k: str(v) for k, v in (e.attributes or {}).items()}} for e in s.events],
        })
    print("RESULT " + json.dumps({"attached": attached, "results": results, "model_calls": len(models.calls),
                                  "spans": spans}))


asyncio.run(go())
