"""End-to-end integration tests for the FastAPI ASGI service and Mission Control HTTP server."""

import io
import json
from typing import Any, Dict, Optional
import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from agent.llm import MockLLM
from agent.orchestrator import Orchestrator
from memory.episodic import EpisodicMemory
from dashboard.server import DashboardHandler


class _MockSocket:
    """In-memory socket adapter for driving DashboardHandler without TCP."""

    def __init__(self, raw_request: bytes):
        self._rfile = io.BytesIO(raw_request)
        self._wfile = io.BytesIO()

    def makefile(self, mode: str, *args, **kwargs):
        return self._rfile if "r" in mode else self._wfile

    def sendall(self, data: bytes):
        self._wfile.write(data)


def _invoke_dashboard_handler(method: str, path: str, body: Optional[Dict[str, Any]] = None):
    payload = json.dumps(body).encode("utf-8") if body is not None else b""
    raw = (
        f"{method} {path} HTTP/1.1\r\n"
        f"Host: localhost\r\n"
        f"Content-Length: {len(payload)}\r\n"
        f"\r\n"
    ).encode("utf-8") + payload
    sock = _MockSocket(raw)
    handler = DashboardHandler(sock, ("127.0.0.1", 0), None)
    raw_resp = sock._wfile.getvalue().decode("utf-8")
    header_part, _, body_part = raw_resp.partition("\r\n\r\n")
    status_line = header_part.splitlines()[0]
    status_code = int(status_line.split()[1])
    return status_code, json.loads(body_part) if body_part.strip() else {}


@pytest.fixture
def isolated_client(tmp_path):
    mem = EpisodicMemory(db_path=tmp_path / "api_test_episodes.db")
    orch = Orchestrator(llm=MockLLM(), episodic_memory=mem)
    app = create_app(orchestrator=orch, workspace_root=tmp_path / "ws")
    return TestClient(app)


class TestFastAPIASGI:
    """Tests exercising the FastAPI ASGI gateway via TestClient."""

    def test_health_and_stats(self, isolated_client):
        res = isolated_client.get("/health")
        assert res.status_code == 200
        assert res.json()["status"] == "ok"

        stats = isolated_client.get("/api/stats")
        assert stats.status_code == 200
        data = stats.json()
        assert "summary" in data
        assert "skills_count" in data
        assert "lessons_count" in data

    def test_diagnostics_reports_all_nine_subsystems(self, isolated_client):
        res = isolated_client.get("/api/diagnostics")
        assert res.status_code == 200
        report = res.json()
        assert report["overall_status"] == "HEALTHY"
        assert report["subsystems_probed"] == 9
        assert report["healthy_count"] == 9
        names = {r["name"] for r in report["results"]}
        assert "learning_engine" in names
        assert "workflow_engine" in names

    def test_run_task_and_routing_and_policy(self, isolated_client):
        run_res = isolated_client.post(
            "/api/run",
            json={"goal": "Calculate 15 * 4 + 10", "expected_output": 70},
        )
        assert run_res.status_code == 200
        assert run_res.json()["passed"] is True

        route_res = isolated_client.post(
            "/api/routing/simulate",
            json={"goal": "Prove theorem about NP-complete reduction"},
        )
        assert route_res.status_code == 200
        assert "selected_tier" in route_res.json()

        deny_res = isolated_client.post(
            "/api/policies/evaluate",
            json={"action": "wipe_database"},
        )
        assert deny_res.status_code == 200
        assert deny_res.json()["allowed"] is False

    def test_workflow_hitl_pause_and_resume_lifecycle(self, isolated_client):
        start = isolated_client.post(
            "/api/workflows/run",
            json={
                "goal": "Calculate 15 * 4 + 10",
                "thread_id": "api-hitl-thread",
                "interrupt_before": ["verify"],
            },
        )
        assert start.status_code == 200
        body = start.json()
        assert body["interrupted"] is True
        assert body["status"] == "suspended"
        assert body["interrupt_node"] == "verify"

        resumed = isolated_client.post(
            "/api/workflows/resume",
            json={"thread_id": "api-hitl-thread", "action": "APPROVE"},
        )
        assert resumed.status_code == 200
        assert resumed.json()["interrupted"] is False
        assert resumed.json()["status"] == "completed"

        cps = isolated_client.get("/api/workflows/checkpoints?thread_id=api-hitl-thread")
        assert cps.status_code == 200
        assert len(cps.json()["checkpoints"]) >= 5

    def test_adaptive_learning_endpoints(self, isolated_client):
        curr = isolated_client.get("/api/learning/curriculum?count=3")
        assert curr.status_code == 200
        assert len(curr.json()["tasks"]) == 3

        cycle = isolated_client.post(
            "/api/learning/cycle",
            json={"curriculum_size": 2, "replay_k": 2, "use_reflection": True},
        )
        assert cycle.status_code == 200
        c_data = cycle.json()
        assert c_data["ok"] is True
        assert c_data["metrics"]["tasks_attempted"] == 2
        assert c_data["status"]["total_cycles"] == 1

        replay = isolated_client.get("/api/learning/replay?k=3")
        assert replay.status_code == 200
        assert len(replay.json()["samples"]) >= 2


class TestDashboardHTTPHandler:
    """Tests exercising the Mission Control DashboardHandler HTTP routing and JSON payloads."""

    def test_dashboard_diagnostics_and_curriculum_routes(self):
        status, diag = _invoke_dashboard_handler("GET", "/api/diagnostics")
        assert status == 200
        assert diag["subsystems_probed"] == 9
        assert diag["overall_status"] == "HEALTHY"

        status_curr, curr = _invoke_dashboard_handler("GET", "/api/learning/curriculum?count=3")
        assert status_curr == 200
        assert len(curr["tasks"]) == 3

        status_wf, wf_state = _invoke_dashboard_handler("GET", "/api/workflows/interrupts")
        assert status_wf == 200
        assert "interrupts" in wf_state

        status_404, err = _invoke_dashboard_handler("GET", "/api/nonexistent_route")
        assert status_404 == 404
        assert err["error"] == "Not Found"
