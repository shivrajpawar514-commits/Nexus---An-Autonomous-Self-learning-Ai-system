"""OpenAPI 3.0/3.1 specification generator for the Nexus ASGI API & Mission Control Server."""

from __future__ import annotations
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api.app import app


DASHBOARD_EXTRA_PATHS = {
    "/metrics": {
        "get": {
            "summary": "Prometheus-compatible telemetry metrics export",
            "responses": {"200": {"description": "Plain-text Prometheus metrics"}},
        }
    },
    "/api/stream": {
        "get": {
            "summary": "Real-time Server-Sent Events (SSE) telemetry stream",
            "responses": {"200": {"description": "SSE event stream", "content": {"text/event-stream": {}}}},
        }
    },
    "/api/stream_task": {
        "post": {
            "summary": "Execute a task with live streaming Thought-Action-Observation SSE events",
            "responses": {"200": {"description": "Streaming execution events", "content": {"text/event-stream": {}}}},
        }
    },
    "/api/episodes": {
        "get": {
            "summary": "List historical episodic execution records",
            "responses": {"200": {"description": "List of episodes"}},
        }
    },
    "/api/clusters": {
        "get": {
            "summary": "List clustered historical task failure patterns",
            "responses": {"200": {"description": "Failure cluster report"}},
        }
    },
    "/api/lessons": {
        "get": {
            "summary": "List distilled semantic memory lessons",
            "responses": {"200": {"description": "Semantic memory items"}},
        }
    },
    "/api/lessons/search": {
        "post": {
            "summary": "Semantic similarity search over learned rules",
            "responses": {"200": {"description": "Matched lessons"}},
        }
    },
    "/api/skills": {
        "get": {
            "summary": "List synthesized and verified skills in the library",
            "responses": {"200": {"description": "Skill library entries"}},
        }
    },
    "/api/skills/add": {
        "post": {
            "summary": "Register and unit-test a new reusable Python skill",
            "responses": {"200": {"description": "Verification and registration status"}},
        }
    },
    "/api/tools": {
        "get": {
            "summary": "List registered tools in the agent sandbox",
            "responses": {"200": {"description": "List of available tools"}},
        }
    },
    "/api/export": {
        "get": {
            "summary": "Export complete database traces as JSON",
            "responses": {"200": {"description": "Complete telemetry dataset"}},
        }
    },
    "/api/eval": {
        "post": {
            "summary": "Execute benchmark evaluation on train, validation, or test splits",
            "responses": {"200": {"description": "Benchmark split evaluation summary"}},
        }
    },
    "/api/sandbox/run": {
        "post": {
            "summary": "Run isolated Python snippet inside AST-guarded sandbox",
            "responses": {"200": {"description": "Sandbox stdout/stderr result"}},
        }
    },
    "/api/consensus/status": {
        "get": {
            "summary": "Inspect active multi-agent consensus ballot and quorum state",
            "responses": {"200": {"description": "Consensus status"}},
        }
    },
    "/api/consensus/vote": {
        "post": {
            "summary": "Submit a consensus vote (APPROVE/REJECT) on active ballot",
            "responses": {"200": {"description": "Updated consensus tally"}},
        }
    },
    "/api/plugins": {
        "get": {
            "summary": "List registered plugins and active states",
            "responses": {"200": {"description": "Plugin inventory"}},
        }
    },
    "/api/plugins/toggle": {
        "post": {
            "summary": "Enable or disable a plugin by name",
            "responses": {"200": {"description": "Updated plugin state"}},
        }
    },
    "/api/plugins/reload": {
        "post": {
            "summary": "Reload registered plugin modules",
            "responses": {"200": {"description": "Reload status"}},
        }
    },
    "/api/knowledge-graph": {
        "get": {
            "summary": "Inspect extracted entity-relationship triples in the knowledge graph",
            "responses": {"200": {"description": "Knowledge graph triples and stats"}},
        }
    },
    "/api/watchdog/reset": {
        "post": {
            "summary": "Reset tripped sandbox watchdog circuit breakers",
            "responses": {"200": {"description": "Breaker reset confirmation"}},
        }
    },
    "/api/evolution/status": {
        "get": {
            "summary": "Inspect evolutionary prompt tournament status and active chromosomes",
            "responses": {"200": {"description": "Evolutionary strategy telemetry"}},
        }
    },
    "/api/evolution/mutate": {
        "post": {
            "summary": "Trigger genetic prompt mutation and tournament fitness promotion",
            "responses": {"200": {"description": "Promoted chromosome and fitness metrics"}},
        }
    },
    "/api/vfs/commit": {
        "post": {
            "summary": "Commit or roll back Copy-on-Write tenant virtual filesystem overlay",
            "responses": {"200": {"description": "Affected overlay files count"}},
        }
    },
    "/api/workflows/state": {
        "get": {
            "summary": "Inspect workflow DAG thread state and active nodes",
            "responses": {"200": {"description": "Workflow thread states"}},
        }
    },
    "/api/workflows/interrupts": {
        "get": {
            "summary": "List suspended workflow threads awaiting HITL operator review",
            "responses": {"200": {"description": "Pending HITL interrupts"}},
        }
    },
}


def build_combined_spec() -> dict:
    spec = app.openapi()
    spec["info"]["title"] = "Nexus Autonomous Agent Complete REST & ASGI API"
    spec["info"]["description"] = (
        "Unified OpenAPI specification covering FastAPI ASGI endpoints and Mission Control REST/SSE routes."
    )
    paths = spec.setdefault("paths", {})
    for route, definition in DASHBOARD_EXTRA_PATHS.items():
        if route not in paths:
            paths[route] = definition
    return spec


def export_schema(output_path: str = "docs/openapi.json"):
    spec = build_combined_spec()
    p = Path(output_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    print(f"OpenAPI specification exported to {output_path} ({len(spec['paths'])} paths)")


if __name__ == "__main__":
    export_schema()
