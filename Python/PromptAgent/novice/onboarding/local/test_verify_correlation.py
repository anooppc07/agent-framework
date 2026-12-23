"""Tests for local/verify_correlation.py (novice/prompt-onboarding, cases 1 to 13, 12b, 12c).

The script sends one request to a gateway URL with a known W3C traceparent and checks that the response header
x-correlation-id equals the trace ID. The gateway contract (ai-gateway project-inbound.xml, project-outbound.xml): the
caller's x-correlation-id, else the trace ID of its traceparent (4 parts, the second 32 characters), else the gateway's
own request ID, returned on the response.

The fake gateway below is a hand-written http.server that follows that contract. It is my reading of the XML, so these
tests prove the script's logic only. They do not prove the real gateway behaves this way: that needs one real run.

Exit codes under test: 0 the header equals the expected ID; 1 a 2xx answer with the header missing, empty, duplicated or
different; 2 no verdict (bad argument, unreachable URL, timeout, non-2xx).

Concurrency and ordering: case 13. No mocks: the fake gateway and the fake credential are hand-written.
"""
import http.server
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.dont_write_bytecode = True
LOCAL = Path(__file__).resolve().parent
sys.path.insert(0, str(LOCAL))
import verify_correlation as vc  # noqa: E402

TRACE = "0af7651916cd43dd8448eb211c80319c"
TP = f"00-{TRACE}-b7ad6b7169203331-01"
SECRET_TOKEN = "TOKEN-VALUE-MUST-NEVER-BE-PRINTED-1234567890"
SECRET_KEY = "KEY-VALUE-MUST-NEVER-BE-PRINTED-0987654321"


class Gateway:
    """A fake gateway on a free port. `mode` decides what it does; every request it receives is recorded."""

    def __init__(self, mode="contract", status=200, delay=0.0):
        self.mode, self.status, self.delay = mode, status, delay
        self.seen: list[dict] = []
        gw = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                gw.seen.append({"headers": {k.lower(): v for k, v in self.headers.items()}, "body": body, "path": self.path})
                time.sleep(gw.delay)
                self.send_response(gw.status)
                for v in gw.answer(self.headers):
                    self.send_header("x-correlation-id" if gw.mode != "upper" else "X-CORRELATION-ID", v)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/proj/agent/responses"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def answer(self, h) -> list[str]:
        caller = h.get("x-correlation-id", "")
        parts = h.get("traceparent", "").split("-")
        contract = caller or (parts[1] if len(parts) == 4 and len(parts[1]) == 32 else "gateway-request-id")
        return {"contract": [contract], "upper": [contract], "missing": [], "empty": [""], "twice": [contract, contract],
                "different": ["not-the-trace-id"]}[self.mode]

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def gw():
    made = []

    def make(**kw):
        g = Gateway(**kw)
        made.append(g)
        return g
    yield make
    for g in made:
        g.close()


def fake_token(scope):
    return SECRET_TOKEN


def run(args, *, env=None, token=fake_token, capsys=None):
    """Run main in process with a hand-written credential. Returns (exit code, stdout + stderr)."""
    code = vc.main(args, env={"VERIFY_SCOPE": "api://agents/.default", **(env or {})}, get_token=token)
    out = capsys.readouterr()
    return code, out.out + out.err


def closed_port_url() -> str:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return f"http://127.0.0.1:{port}/x"


# ----------------------------------------------------------------------------- 1 to 6: the verdict
def test_01_header_equal_to_the_trace_id_is_exit_0_and_prints_it(gw, capsys):
    g = gw()
    code, out = run([g.url, "--traceparent", TP], capsys=capsys)
    assert code == 0, out
    assert TRACE in out, out


def test_02_a_caller_supplied_correlation_id_wins_at_the_gateway(gw, capsys):
    echo = gw()
    assert run([echo.url, "--traceparent", TP, "--correlation-id", "abc"], capsys=capsys)[0] == 0
    liar = gw(mode="different")
    code, out = run([liar.url, "--traceparent", TP, "--correlation-id", "abc"], capsys=capsys)
    assert code == 1, out


def test_03_the_request_carries_exactly_the_traceparent_and_no_invented_correlation_id(gw, capsys):
    """Without this the check is an echo: it must prove what was sent."""
    g = gw()
    assert run([g.url, "--traceparent", TP], capsys=capsys)[0] == 0
    h = g.seen[0]["headers"]
    assert h["traceparent"] == TP and "x-correlation-id" not in h, h
    run([g.url, "--traceparent", TP, "--correlation-id", "abc"], capsys=capsys)
    assert g.seen[1]["headers"]["x-correlation-id"] == "abc"


@pytest.mark.parametrize("mode", ["missing", "empty", "twice"])
def test_04_header_missing_empty_or_duplicated_is_exit_1(gw, capsys, mode):
    code, out = run([gw(mode=mode).url, "--traceparent", TP], capsys=capsys)
    assert code == 1, out


def test_05_a_fresh_id_instead_of_the_trace_id_is_exit_1_and_shows_both(gw, capsys):
    code, out = run([gw(mode="different").url, "--traceparent", TP], capsys=capsys)
    assert code == 1 and TRACE in out and "not-the-trace-id" in out, out


def test_06_header_name_in_upper_case_is_accepted(gw, capsys):
    assert run([gw(mode="upper").url, "--traceparent", TP], capsys=capsys)[0] == 0


# ----------------------------------------------------------------------------- 7 to 11: no verdict
BAD_TP = ["", "garbage", "00-" + TRACE + "-b7ad6b7169203331", "00-" + TRACE[:-1] + "-b7ad6b7169203331-01",
          "00-" + TRACE + "0-b7ad6b7169203331-01", "00-" + "0" * 32 + "-b7ad6b7169203331-01"]


@pytest.mark.parametrize("tp", BAD_TP, ids=["empty", "garbage", "3-parts", "31-chars", "33-chars", "all-zero"])
def test_07_a_malformed_traceparent_is_exit_2_and_sends_nothing(gw, capsys, tp):
    g = gw()
    code, out = run([g.url, "--traceparent", tp], capsys=capsys)
    assert code == 2 and g.seen == [], (code, out, g.seen)


@pytest.mark.parametrize("url", ["", "   ", "localhost:1/x", "file:///etc/hostname", "ftp://x/y"],
                         ids=["empty", "spaces", "no-scheme", "file", "ftp"])
def test_08_a_blank_or_invalid_url_is_exit_2_without_a_traceback(gw, capsys, url):
    g = gw()
    code, out = run([url, "--traceparent", TP], capsys=capsys)
    assert code == 2 and "Traceback" not in out and g.seen == [], (code, out)


def test_08_no_url_argument_is_exit_2(capsys):
    code, out = run([], capsys=capsys)
    assert code == 2 and "Traceback" not in out, out


def test_09_an_unreachable_url_is_exit_2_without_a_traceback(capsys):
    code, out = run([closed_port_url(), "--traceparent", TP], capsys=capsys)
    assert code == 2 and "Traceback" not in out, out


@pytest.mark.parametrize("status", [401, 429, 500])
def test_10_a_non_2xx_answer_is_exit_2_and_prints_the_status(gw, capsys, status):
    code, out = run([gw(status=status).url, "--traceparent", TP], capsys=capsys)
    assert code == 2 and str(status) in out, out


def test_11_a_slow_gateway_times_out_as_exit_2_quickly(gw, capsys):
    g = gw(delay=3.0)
    t0 = time.monotonic()
    code, out = run([g.url, "--traceparent", TP, "--timeout", "0.5"], capsys=capsys)
    assert code == 2 and time.monotonic() - t0 < 2.0, (code, out)


# ----------------------------------------------------------------------------- 12: credentials
def test_12_the_bearer_comes_from_the_credential_and_is_never_printed(gw, capsys):
    g = gw()
    seen_scope = []

    def token(scope):
        seen_scope.append(scope)
        return SECRET_TOKEN
    code, out = run([g.url, "--traceparent", TP], token=token, capsys=capsys)
    assert code == 0 and g.seen[0]["headers"]["authorization"] == f"Bearer {SECRET_TOKEN}"
    assert seen_scope == ["api://agents/.default"], seen_scope
    assert SECRET_TOKEN not in out, out


@pytest.mark.parametrize("mode, status", [("different", 200), ("missing", 200), ("contract", 500)])
def test_12_the_bearer_is_never_printed_on_a_failure_path(gw, capsys, mode, status):
    code, out = run([gw(mode=mode, status=status).url, "--traceparent", TP], capsys=capsys)
    assert code in (1, 2) and SECRET_TOKEN not in out, out


def test_12b_the_key_is_sent_when_set_never_printed_and_absent_when_not(gw, capsys):
    g = gw()
    code, out = run([g.url, "--traceparent", TP], env={"GATEWAY_SUBSCRIPTION_KEY": SECRET_KEY}, capsys=capsys)
    assert code == 0 and g.seen[0]["headers"]["ocp-apim-subscription-key"] == SECRET_KEY and SECRET_KEY not in out, out
    run([g.url, "--traceparent", TP], capsys=capsys)
    assert "ocp-apim-subscription-key" not in g.seen[1]["headers"], g.seen[1]["headers"]


def test_12b_the_key_is_not_printed_on_a_failure_path(gw, capsys):
    code, out = run([gw(mode="different").url, "--traceparent", TP], env={"GATEWAY_SUBSCRIPTION_KEY": SECRET_KEY}, capsys=capsys)
    assert code == 1 and SECRET_KEY not in out, out


def test_12c_no_credential_is_exit_2_and_sends_nothing(gw, capsys):
    g = gw()

    def no_login(scope):
        raise RuntimeError("no az login")
    code, out = run([g.url, "--traceparent", TP], token=no_login, capsys=capsys)
    assert code == 2 and g.seen == [] and "Traceback" not in out and "az login" in out, (code, out, g.seen)


def test_12c_a_missing_scope_is_exit_2_and_sends_nothing(gw, capsys):
    g = gw()
    code = vc.main([g.url, "--traceparent", TP], env={}, get_token=fake_token)
    out = capsys.readouterr()
    assert code == 2 and g.seen == [] and "VERIFY_SCOPE" in out.out + out.err, out


# ----------------------------------------------------------------------------- 13: ordering and concurrency
def test_13_without_a_traceparent_each_run_sends_a_new_valid_one(gw, capsys):
    g = gw()
    assert run([g.url], capsys=capsys)[0] == 0 and run([g.url], capsys=capsys)[0] == 0
    ids = [g.seen[i]["headers"]["traceparent"].split("-")[1] for i in (0, 1)]
    assert ids[0] != ids[1] and all(re.fullmatch(r"[0-9a-f]{32}", i) and set(i) != {"0"} for i in ids), ids


def test_13_a_failing_run_does_not_poison_the_next_one_on_the_same_gateway(gw, capsys):
    liar, honest = gw(mode="different"), gw()
    assert run([liar.url, "--traceparent", TP], capsys=capsys)[0] == 1
    assert run([honest.url, "--traceparent", TP], capsys=capsys)[0] == 0


def test_13_two_parallel_runs_with_different_ids_do_not_cross(gw):
    """Threads, not processes: a real process would need a real credential, and the script has no test-only branch."""
    g = gw(delay=0.3)                       # slow enough that the two requests overlap
    tps = [f"00-{c * 32}-b7ad6b7169203331-01" for c in "ab"]
    codes: dict[str, int] = {}

    def one(tp):
        codes[tp] = vc.main([g.url, "--traceparent", tp], env={"VERIFY_SCOPE": "x"}, get_token=fake_token)
    threads = [threading.Thread(target=one, args=(tp,)) for tp in tps]
    [t.start() for t in threads]
    [t.join(timeout=20) for t in threads]
    assert codes == {tp: 0 for tp in tps}, codes
    assert sorted(s["headers"]["traceparent"] for s in g.seen) == sorted(tps)


# ----------------------------------------------------------------------------- closes mutants that survived the first mutation run
@pytest.mark.parametrize("status", [401, 500])
def test_12b_the_key_is_not_printed_when_the_gateway_answers_non_2xx(gw, capsys, status):
    code, out = run([gw(status=status).url, "--traceparent", TP], env={"GATEWAY_SUBSCRIPTION_KEY": SECRET_KEY}, capsys=capsys)
    assert code == 2 and SECRET_KEY not in out, out


def test_12b_the_key_is_not_printed_when_the_gateway_is_unreachable(capsys):
    code, out = run([closed_port_url(), "--traceparent", TP], env={"GATEWAY_SUBSCRIPTION_KEY": SECRET_KEY}, capsys=capsys)
    assert code == 2 and SECRET_KEY not in out, out


def test_12c_the_text_of_a_credential_error_is_never_printed(gw, capsys):
    """A credential library can put a token or a secret in its exception text: say which kind of error, not what it said."""
    g = gw()

    def leaky(scope):
        raise RuntimeError(f"sign-in failed for {SECRET_TOKEN}")
    code, out = run([g.url, "--traceparent", TP], token=leaky, capsys=capsys)
    assert code == 2 and SECRET_TOKEN not in out and g.seen == [], (code, out, g.seen)
