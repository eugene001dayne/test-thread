"""TestThread Python client. pytest for AI agents.

    from testthread import TestThread

    tt = TestThread(api_key="...")        # talks to http://127.0.0.1:8000 unless told otherwise
    suite = tt.create_suite("support bot", "http://localhost:9000/chat")

Settings can also come from the environment: TESTTHREAD_URL and TESTTHREAD_API_KEY.
"""
import os
from typing import List, Optional, Union

import httpx

__version__ = "0.15.0"

DEFAULT_URL = "http://127.0.0.1:8000"


class TestThreadError(Exception):
    """The server refused a request, or could not be reached. `status_code` is None in the second case."""

    __test__ = False

    def __init__(self, message, status_code=None, detail=None):
        super().__init__(message)
        self.status_code = status_code
        self.detail = detail


def _explain(response):
    """The server's own explanation of what went wrong, as readable text."""
    try:
        body = response.json()
    except ValueError:
        return response.text.strip() or response.reason_phrase
    detail = body.get("detail", body) if isinstance(body, dict) else body
    if isinstance(detail, list):  # validation errors: one entry per field
        parts = []
        for entry in detail:
            if isinstance(entry, dict):
                where = ".".join(str(p) for p in entry.get("loc", []) if p != "body")
                parts.append(f"{where}: {entry.get('msg')}" if where else str(entry.get("msg")))
            else:
                parts.append(str(entry))
        return "; ".join(parts)
    return detail if isinstance(detail, str) else str(detail)


class TestThread:
    __test__ = False  # pytest: this is a client, not a test class

    def __init__(
        self,
        base_url: Optional[str] = None,
        gemini_key: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout: float = 120,
        transport: Optional[httpx.BaseTransport] = None,
    ):
        self.base_url = (base_url or os.environ.get("TESTTHREAD_URL") or DEFAULT_URL).rstrip("/")
        self.gemini_key = gemini_key
        api_key = api_key or os.environ.get("TESTTHREAD_API_KEY")
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self.timeout = timeout
        self._client = httpx.Client(
            base_url=self.base_url, headers=headers, timeout=timeout, transport=transport
        )

    def close(self):
        self._client.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()

    # ── Requests ────────────────────────────────────────────────────────────

    def _request(self, method: str, path: str, **kwargs):
        try:
            response = self._client.request(method, path, **kwargs)
        except httpx.TimeoutException:
            raise TestThreadError(
                f"TestThread at {self.base_url} did not answer within {self.timeout} seconds. "
                "A big suite can take a while: raise it with TestThread(timeout=...)."
            ) from None
        except httpx.HTTPError as err:
            raise TestThreadError(
                f"Could not reach TestThread at {self.base_url} ({type(err).__name__}). "
                "Is the server running? Start it with: testthread serve"
            ) from None
        if response.status_code >= 400:
            detail = _explain(response)
            raise TestThreadError(
                f"TestThread answered {response.status_code}: {detail}",
                status_code=response.status_code,
                detail=detail,
            )
        return response.json()

    def _post(self, path: str, json=None):
        return self._request("POST", path, json={} if json is None else json)

    def _put(self, path: str, json=None):
        return self._request("PUT", path, json={} if json is None else json)

    def _get(self, path: str):
        return self._request("GET", path)

    # ── Suites ──────────────────────────────────────────────────────────────

    def create_suite(
        self,
        name: str,
        agent_endpoint: str,
        description: str = None,
        webhook_url: str = None,
        allowed_pii: Optional[List[str]] = None,
    ):
        """allowed_pii: emails, phone numbers or public IPs this agent may return (its own support
        address, say). API keys, SSNs and card numbers always fail a case."""
        body = {
            "name": name,
            "agent_endpoint": agent_endpoint,
            "description": description,
            "webhook_url": webhook_url,
        }
        if allowed_pii is not None:
            body["allowed_pii"] = allowed_pii
        return self._post("/suites", body)

    def list_suites(self):
        return self._get("/suites")

    def set_allowed_pii(self, suite_id: str, allowed_pii: List[str]):
        """Replace a suite's allowlist. Pass an empty list to clear it."""
        return self._put(f"/suites/{suite_id}/allowed-pii", {"allowed_pii": allowed_pii})

    # ── Cases ────────────────────────────────────────────────────────────────

    def add_case(
        self,
        suite_id: str,
        name: str,
        input: str,
        expected_output: str,
        match_type: str = "contains",
        description: str = None,
        source: str = "manual",
    ):
        return self._post(f"/suites/{suite_id}/cases", {
            "name": name,
            "input": input,
            "expected_output": expected_output,
            "match_type": match_type,
            "description": description,
            "source": source,
        })

    def list_cases(self, suite_id: str):
        return self._get(f"/suites/{suite_id}/cases")

    def import_csv(self, suite_id: str, csv_text: Union[str, bytes]):
        """Add many cases at once. Columns: name, input, expected_output (and optionally match_type, description)."""
        content = csv_text.encode("utf-8") if isinstance(csv_text, str) else csv_text
        return self._request(
            "POST", f"/suites/{suite_id}/import-csv",
            content=content, headers={"Content-Type": "text/csv"},
        )

    def set_assertions(self, suite_id: str, case_id: str, assertions: List[dict]):
        """Check which tools the agent used, e.g. [{"type": "tool_called", "value": "search"}]."""
        return self._post(f"/suites/{suite_id}/cases/{case_id}/assertions", assertions)

    # ── Run ──────────────────────────────────────────────────────────────────

    def run_suite(self, suite_id: str):
        return self._post(f"/suites/{suite_id}/run", {"gemini_key": self.gemini_key})

    # ── Trajectories ─────────────────────────────────────────────────────────

    def submit_trajectory(self, run_id: str, case_id: str, steps: List[dict], case_name: str = None):
        """Called by the agent while it handles a test case. TestThread sends the ids to the agent in
        the X-TestThread-Run-Id and X-TestThread-Case-Id headers."""
        return self._post("/trajectory", {
            "run_id": run_id,
            "case_id": case_id,
            "steps": steps,
            "case_name": case_name,
        })

    def get_trajectories(self, run_id: str):
        return self._get(f"/trajectories/{run_id}")

    # ── Adversarial generation ───────────────────────────────────────────────

    def generate_adversarial(self, suite_id: str, count: int = 5, focus: str = "edge_cases"):
        """
        Generate adversarial test cases for a suite using the configured judge model.
        Returns cases ready for review — nothing is saved automatically.
        focus: 'safety' | 'accuracy' | 'edge_cases' | 'contradictions'
        """
        return self._post(f"/suites/{suite_id}/generate-adversarial", {
            "count": count,
            "focus": focus,
        })

    # ── Production monitoring ────────────────────────────────────────────────

    def monitor(self, suite_id: str, input: str, actual_output: str):
        """Submit a real production interaction for continuous behavioral drift detection."""
        return self._post("/monitor", {
            "suite_id": suite_id,
            "input": input,
            "actual_output": actual_output,
        })

    def get_drift(self, suite_id: str):
        """Drift events and the rolling pass rate for a suite."""
        return self._get(f"/monitor/{suite_id}/drift")

    # ── Schedule ─────────────────────────────────────────────────────────────

    def set_schedule(self, suite_id: str, schedule: str, enabled: bool = True):
        return self._post(f"/suites/{suite_id}/schedule", {
            "schedule": schedule,
            "schedule_enabled": enabled,
        })

    def get_schedule(self, suite_id: str):
        return self._get(f"/suites/{suite_id}/schedule")

    # ── Diagnose ─────────────────────────────────────────────────────────────

    def diagnose(self, input: str, expected_output: str, actual_output: str):
        return self._post("/diagnose", {
            "input": input,
            "expected_output": expected_output,
            "actual_output": actual_output,
        })

    # ── Runs ─────────────────────────────────────────────────────────────────

    def get_run(self, run_id: str):
        return self._get(f"/runs/{run_id}")

    def list_runs(self):
        return self._get("/runs")

    # ── Signed audit trail ──────────────────────────────────────────────────

    def attestation_head(self):
        """The newest signed record. Publish its hash to pin the history before it."""
        return self._get("/attestation/head")

    def attestation_public_key(self):
        return self._get("/attestation/public-key")

    def export_evidence(self, after: int = 0):
        """The signed records after number `after`. Save it as JSON and check it with `testthread verify`."""
        return self._get(f"/attestation/export?after={int(after)}")

    def verify_evidence(self):
        """The server's own check of the whole trail, with the completed runs that are missing from it."""
        return self._get("/attestation/verify")

    # ── Stats ─────────────────────────────────────────────────────────────────

    def stats(self):
        return self._get("/dashboard/stats")

    def health(self):
        return self._get("/")
