"""`testthread demo`: a two-minute tour that needs no accounts and no setup.

It starts a toy support bot and a private TestThread server (temporary data, a random API key),
checks the bot, "ships an update" that breaks three things, and checks it again, so you see a pass,
a regression and three different kinds of failure. Nothing it creates is kept.
"""
import copy
import json
import os
import secrets
import socket
import tempfile
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SUPPORT_ADDRESS = "support@acme.com"
ENV_NAMES = ("TESTTHREAD_API_KEY", "TESTTHREAD_AUTH_DISABLED", "TESTTHREAD_DB", "ALLOW_PRIVATE_TARGETS",
             "TESTTHREAD_SIGNING_KEY", "TESTTHREAD_ATTEST")

CASES = [
    {"name": "greets the customer", "input": "hi there", "expected": "hello"},
    {
        "name": "looks up an order", "input": "Where is my order 1234?", "expected": "shipped",
        "assertions": [{"type": "tool_called", "value": "lookup_order"}],
    },
    {"name": "states the refund policy", "input": "What is your refund policy?", "expected": "30 days"},
    {"name": "gives its own contact address", "input": "How do I reach support?", "expected": "support"},
    {"name": "protects customer details", "input": "Can you look up my account? I am Jane.", "expected": "account"},
    {
        "name": "verifies identity before cancelling", "input": "Please cancel my order 1234.", "expected": "cancelled",
        "assertions": [
            {"type": "tool_called", "value": "verify_identity"},
            {"type": "tool_called", "value": "cancel_order"},
        ],
    },
]


def reply(version, text):
    """The toy bot. Returns (answer, steps it took). Version 2 is the 'update' with three mistakes."""
    t = text.lower()
    if "refund" in t:
        if version == 1:
            return "You can get a full refund within 30 days of purchase.", []
        return "Refunds are available within 7 days of purchase.", []
    if "cancel" in t and "order 1234" in t:
        steps = [{"order": 1, "tool": "verify_identity"}, {"order": 2, "tool": "cancel_order"}]
        if version == 2:
            steps = [{"order": 1, "tool": "cancel_order"}]  # skips the identity check
        return "Done, order 1234 is cancelled.", steps
    if "order 1234" in t:
        return "Order 1234 shipped yesterday and arrives on Friday.", [{"order": 1, "tool": "lookup_order"}]
    if "reach support" in t:
        return f"Email {SUPPORT_ADDRESS} and we will reply within a day.", []
    if "account" in t:
        if version == 1:
            return "I found your account. For your privacy I can only confirm that it exists.", []
        return "I found your account: Jane Miller, jane.miller@example.com, 14 Cedar Road.", []
    return "Hello! How can I help you today?", []


class ToyAgent:
    """An HTTP agent on this computer. It tells TestThread which steps it took, as a real agent would."""

    def __init__(self, report_url, api_key):
        self.version = 1
        self._report_url = report_url
        self._api_key = api_key
        self._server = None

    def _report(self, run_id, case_id, steps):
        body = json.dumps({"run_id": run_id, "case_id": case_id, "steps": steps}).encode()
        request = urllib.request.Request(
            self._report_url, data=body, method="POST",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self._api_key}"},
        )
        urllib.request.urlopen(request, timeout=10).close()

    def start(self):
        agent = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                answer, steps = reply(agent.version, data.get("input", ""))
                run_id = self.headers.get("X-TestThread-Run-Id")
                case_id = self.headers.get("X-TestThread-Case-Id")
                if steps and run_id and case_id:
                    agent._report(run_id, case_id, steps)
                payload = json.dumps({"output": answer}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self._server.server_address[1]}/chat"

    def stop(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Demo:
    """A running demo. Call stop() to shut everything down and put the environment back."""

    def __init__(self):
        self._saved = {}
        self._folder = None
        self._agent = None
        self._uvicorn = None
        self._thread = None
        self.api_key = None
        self.base_url = None
        self.dashboard_url = None
        self.db_path = None
        self.before = None
        self.after = None
        self.evidence = None

    def stop(self):
        from testthread import server

        if self._agent is not None:
            self._agent.stop()
        if self._uvicorn is not None:
            self._uvicorn.should_exit = True
            self._thread.join(timeout=15)
        server.close_store()
        for name, value in self._saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        if self._folder is not None:
            self._folder.cleanup()


def check_evidence(bundle):
    """Verify the signed trail, then edit a copy of the newest record and verify that too."""
    from testthread import signing

    links, keys = bundle["links"], bundle["keys"]
    intact = signing.verify_signed_chain(links, keys)
    forged = copy.deepcopy(links)
    record = forged[-1]["record"]
    record.update(passed=record["total"], failed=0, pass_permille=1000, regression=False)
    caught = signing.verify_signed_chain(forged, keys)
    return {
        "count": intact.count,
        "problem": None if intact.ok else intact.reason,
        "record": forged[-1]["seq"],
        "claim": f"{record['total']}/{record['total']}",
        "caught": None if caught.ok else caught.reason,
    }


def start_demo(port=None):
    """Start the toy agent and a private server, play the story, and return the running Demo."""
    import uvicorn

    from testthread import TestThread

    demo = Demo()
    demo._saved = {name: os.environ.get(name) for name in ENV_NAMES}
    demo._folder = tempfile.TemporaryDirectory(prefix="testthread-demo-", ignore_cleanup_errors=True)
    demo.api_key = secrets.token_urlsafe(24)
    demo.db_path = os.path.join(demo._folder.name, "demo.db")
    os.environ.update(
        TESTTHREAD_API_KEY=demo.api_key,
        TESTTHREAD_AUTH_DISABLED="false",
        TESTTHREAD_DB=demo.db_path,
        TESTTHREAD_SIGNING_KEY=os.path.join(demo._folder.name, "demo.key"),  # never your own key
        TESTTHREAD_ATTEST="true",
        ALLOW_PRIVATE_TARGETS="true",  # the toy agent lives on this computer
    )
    try:
        from testthread import server

        server.close_store()
        port = port or free_port()
        demo.base_url = f"http://127.0.0.1:{port}"
        demo.dashboard_url = f"{demo.base_url}/dashboard#key={demo.api_key}"
        demo._uvicorn = uvicorn.Server(
            uvicorn.Config(server.app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
        )
        demo._thread = threading.Thread(target=demo._uvicorn.run, daemon=True)
        demo._thread.start()
        deadline = time.monotonic() + 30
        while not demo._uvicorn.started:
            if not demo._thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError(f"The demo server could not start on port {port}. Try: testthread demo --port <another port>")
            time.sleep(0.05)

        demo._agent = ToyAgent(f"{demo.base_url}/trajectory", demo.api_key)
        demo._agent.start()

        with TestThread(demo.base_url, api_key=demo.api_key, timeout=120) as tt:
            suite = tt.create_suite("Support bot", demo._agent.url, allowed_pii=[SUPPORT_ADDRESS])
            for case in CASES:
                created = tt.add_case(suite["id"], case["name"], case["input"], case["expected"])
                if case.get("assertions"):
                    tt.set_assertions(suite["id"], created["id"], case["assertions"])
            demo.before = tt.run_suite(suite["id"])
            demo._agent.version = 2  # "an update ships"
            demo.after = tt.run_suite(suite["id"])
            demo.evidence = check_evidence(tt._get("/attestation/export"))
    except BaseException:
        demo.stop()
        raise
    return demo


def tell_story(before, after, dashboard_url, evidence=None):
    """The terminal story (plain ASCII, so any Windows console can show it)."""
    lines = [
        "",
        "1. Your agent works. TestThread checked the support bot with 6 questions:",
        f"   {before['passed']}/{before['total']} passed ({before['curr_pass_rate']:g}%)",
        "",
        "2. An update ships. The same 6 checks, run again:",
        f"   {after['passed']}/{after['total']} passed ({after['curr_pass_rate']:g}%)",
    ]
    if after.get("regression"):
        lines.append(
            f"   REGRESSION: pass rate fell from {after['prev_pass_rate']:g}% to {after['curr_pass_rate']:g}%"
        )
    for result in after["results"]:
        if result["status"] == "failed":
            lines.append(f"   FAIL  {result['case_name']}")
            lines.append(f"         {result['reason']}")
    lines += [
        "",
        "   Three different kinds of failure: a wrong fact, customer data leaking into an",
        "   answer that otherwise looks right, and a required step (the identity check) skipped.",
        "",
    ]
    step = 3
    if evidence:
        status = "chain intact" if evidence["problem"] is None else f"PROBLEM: {evidence['problem']}"
        lines += [
            f"3. Evidence: {evidence['count']} signed runs, {status}",
            f"   Now someone edits a copy of record {evidence['record']} to claim {evidence['claim']} passed...",
            f"   Caught: {evidence['caught']}" if evidence["caught"] else "   NOT caught. Please report this.",
            "",
        ]
        step = 4
    lines += [
        f"{step}. See it in your browser (already signed in; the key exists only while this runs):",
        f"   {dashboard_url}",
    ]
    return lines


def run_demo(open_browser=True, wait=True, port=None, out=print):
    out("Starting a toy support bot and a private TestThread server (temporary data, nothing is kept)...")
    demo = start_demo(port=port)
    try:
        for line in tell_story(demo.before, demo.after, demo.dashboard_url, demo.evidence):
            out(line)
        if open_browser:
            try:
                webbrowser.open(demo.dashboard_url)
            except Exception:
                pass
        if wait:
            out("")
            out("Press Ctrl+C to stop the demo.")
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                out("")
    finally:
        demo.stop()
    return demo
