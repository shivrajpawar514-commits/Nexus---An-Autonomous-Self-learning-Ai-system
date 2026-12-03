"""CLI and OpenAPI specification verification tests."""

import json
import sys
from unittest.mock import patch
import pytest

import main as cli_main
from scripts.export_openapi import build_combined_spec


class TestCLISubcommands:
    """Tests for main.py CLI command dispatch."""

    def test_cli_diagnostics_command(self, capsys):
        with patch.object(sys, "argv", ["main.py", "diagnostics"]):
            cli_main.main()
        captured = capsys.readouterr().out
        assert "Nexus System Diagnostics" in captured
        assert "Healthy Subsystems: 9/9" in captured
        assert "learning_engine" in captured

    def test_cli_stats_command(self, capsys):
        with patch.object(sys, "argv", ["main.py", "stats"]):
            cli_main.main()
        captured = capsys.readouterr().out
        assert "Episodic Memory Telemetry" in captured
        assert "Success Rate" in captured

    def test_cli_learn_adaptive_command(self, capsys):
        with patch.object(sys, "argv", ["main.py", "learn", "--adaptive", "--cycles", "1"]):
            cli_main.main()
        captured = capsys.readouterr().out
        assert "Running Adaptive ZPD Self-Learning" in captured
        assert "Cycle 1:" in captured

    def test_cli_run_workflow_command(self, capsys):
        with patch.object(
            sys,
            "argv",
            ["main.py", "run", "Calculate 15 * 4 + 10", "--workflow"],
        ):
            cli_main.main()
        captured = capsys.readouterr().out
        assert "LangGraph Workflow Trajectory" in captured
        assert "Passed:" in captured

    def test_openapi_spec_completeness(self):
        spec = build_combined_spec()
        paths = spec["paths"]
        expected_routes = [
            "/health",
            "/api/diagnostics",
            "/api/workflows/run",
            "/api/workflows/resume",
            "/api/learning/status",
            "/api/learning/curriculum",
            "/api/learning/cycle",
            "/api/routing/simulate",
            "/api/policies/evaluate",
        ]
        for route in expected_routes:
            assert route in paths, f"Missing route {route} from OpenAPI specification"
        # Ensure JSON serialization round-trips cleanly
        encoded = json.dumps(spec)
        assert len(encoded) > 1000
