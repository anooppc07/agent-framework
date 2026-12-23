"""Check the Correlation row of the onboarding checklist against a gateway: one request, one verdict.

    python verify_correlation.py <full URL of the agent's responses route> [--traceparent T] [--correlation-id C] [--timeout S]

Sends one POST with a known W3C traceparent (or a random one) and checks that the response header x-correlation-id equals
the trace ID. The gateway contract (ai-gateway project-inbound.xml): the caller's x-correlation-id, else the trace ID of
the traceparent, else the gateway's own request ID. With --correlation-id the expected value is that ID instead.

Credentials come from the environment and the sign-in, never from arguments or files, and are never printed:
  VERIFY_SCOPE              token scope, `<AGENTS_APP_ID>/.default` (agent-deployment README, "Access to agents")
  GATEWAY_SUBSCRIPTION_KEY  optional: sent as Ocp-Apim-Subscription-Key when set (the platform README says agent routes
                            need none; set it only if your APIM product asks for one)
  the bearer token          DefaultAzureCredential: run `az login` first; needs `pip install azure-identity`

Exit codes: 0 the header equals the expected ID; 1 a 2xx answer whose header is missing, empty, duplicated or different;
2 no verdict (bad argument, no credential, unreachable URL, timeout, or a non-2xx answer).
"""
import argparse
import json
import os
import re
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request

TRACEPARENT = re.compile(r"[0-9a-f]{2}-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}")
BODY = json.dumps({"input": "Reply with the single word OK."}).encode()   # the body the platform's own smoke test sends


def _default_token(scope: str) -> str:
    from azure.identity import DefaultAzureCredential
    return DefaultAzureCredential().get_token(scope).token


def _no_verdict(msg: str) -> int:
    print(f"NO VERDICT: {msg}", file=sys.stderr)
    return 2


def main(argv=None, *, env=None, get_token=None) -> int:
    env = os.environ if env is None else env
    get_token = get_token or _default_token
    ap = argparse.ArgumentParser(description="Check that the gateway returns the trace ID as x-correlation-id.")
    ap.add_argument("url", nargs="?", default="", help="full URL of the agent's responses route")
    ap.add_argument("--traceparent", help="W3C traceparent to send (default: a new random one)")
    ap.add_argument("--correlation-id", help="also send x-correlation-id; the gateway must return exactly this")
    ap.add_argument("--timeout", type=float, default=30.0, help="seconds (default 30)")
    try:
        a = ap.parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit as e:                     # argparse exits on a usage error: turn it into a return value
        return e.code if isinstance(e.code, int) else 2

    url = a.url.strip()
    if urllib.parse.urlparse(url).scheme not in ("http", "https") or not urllib.parse.urlparse(url).netloc:
        return _no_verdict("the first argument must be the full http(s) URL of the agent's responses route")
    tp = a.traceparent if a.traceparent is not None else f"00-{secrets.token_hex(16)}-{secrets.token_hex(8)}-01"
    m = TRACEPARENT.fullmatch(tp)
    if not m or set(m.group(1)) == {"0"} or set(m.group(2)) == {"0"}:
        return _no_verdict("traceparent must look like 00-<32 hex trace id>-<16 hex parent id>-<2 hex flags>, with no all-zero id")
    scope = env.get("VERIFY_SCOPE", "")
    if not scope:
        return _no_verdict("set VERIFY_SCOPE to the gateway token scope, <AGENTS_APP_ID>/.default")
    try:
        token = get_token(scope)
    except Exception as e:                      # any credential failure: say which kind, never print its text
        return _no_verdict(f"no token ({type(e).__name__}); run `az login`, and `pip install azure-identity`")

    req = urllib.request.Request(url, data=BODY, method="POST",
                                 headers={"Content-Type": "application/json", "traceparent": tp})
    req.add_unredirected_header("Authorization", f"Bearer {token}")     # not forwarded if the gateway redirects
    if a.correlation_id:
        req.add_header("x-correlation-id", a.correlation_id)
    if env.get("GATEWAY_SUBSCRIPTION_KEY"):
        req.add_unredirected_header("Ocp-Apim-Subscription-Key", env["GATEWAY_SUBSCRIPTION_KEY"])
    try:
        with urllib.request.urlopen(req, timeout=a.timeout) as r:
            status, got = r.status, r.headers.get_all("x-correlation-id") or []
    except urllib.error.HTTPError as e:
        return _no_verdict(f"the gateway answered HTTP {e.code}, so there is nothing to compare")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return _no_verdict(f"cannot get an answer from the gateway ({type(e).__name__})")

    expected = a.correlation_id or m.group(1)
    if len(got) != 1 or not got[0]:
        print(f"FAIL: HTTP {status}, but x-correlation-id came back {len(got)} time(s) "
              f"({'empty' if got and not got[0] else 'expected exactly one non-empty value'}); expected {expected!r}")
        return 1
    if got[0] != expected:
        print(f"FAIL: HTTP {status}: expected x-correlation-id {expected!r}, got {got[0]!r}")
        return 1
    print(f"OK: HTTP {status}: x-correlation-id equals the {'given correlation ID' if a.correlation_id else 'trace ID'} {expected}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
