# Autonomous Self-Learning AI Agent System (Nexus v1.0.0)

[![CI](https://github.com/shivrajpawar514-commits/Nexus---An-Autonomous-Self-learning-Ai-system/actions/workflows/ci.yml/badge.svg)](https://github.com/shivrajpawar514-commits/Nexus---An-Autonomous-Self-learning-Ai-system/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

An autonomous, sandboxed AI agent system that takes high-level declarative goals, produces verified multi-step execution plans, executes actions using a typed tool layer, reflects on outcomes through verbal reinforcement learning, builds an expanding skill library, and measurably improves performance over time.

---

## Architecture Overview

```
User Goal
   │
   ▼
[Orchestrator / LangGraph Workflow] ──► [Planner] ──► Subtask Sequence
   │                                                         │
   │                                                         ▼
   │                                                   [ReAct Executor] ◄──► [Sandboxed Tools]
   │                                                         │                • Calculator (AST-Safe)
   │                                                         ▼                • Python Sandbox
   │                                                   [Verifier Tier]        • File I/O (Jail-guarded)
   │                                                     1. Unit tests        • Web Search (Injection-filtered)
   │                                                     2. Custom Checks
   │                                                     3. LLM-as-a-judge
   │                                                         │
   ▼                                                         ▼
[Memory Subsystem] ◄───────────────────────────────── [Reflection Engine]
   • Working (In-Context Dialogue)                       • Root-Cause Analysis
   • Episodic (SQLite / PostgreSQL + pgvector)           • Trust-Weighted Lessons
   • Semantic (4-Factor Vector Ranking)                  • Promoted Skill Library
```

---

## Core Capabilities

1. **Dual Orchestration Engines**:
   - **Linear Pipeline**: Classic Plan $\to$ Act $\to$ Observe $\to$ Verify $\to$ Reflect $\to$ Store coordinator.
   - **LangGraph StateGraph + HITL Checkpointer**: Stateful DAG workflows (`graph/workflow.py`, `graph/checkpoint.py`) with parallel branch fan-out, Human-in-the-Loop (HITL) pre/post interrupts, and snapshot time-travel rollback.
2. **Provider-Agnostic LLM Interface & Semantic Routing**:
   - Deterministic offline mock engine, local Ollama (`http://localhost:11434`), and production OpenAI interfaces.
   - **Semantic Model Router** (`routing/`): Complexity classifier & budget-aware tier arbitration (`FAST`, `BALANCED`, `REASONING`, `OFFLINE`).
3. **Closed-Loop Self-Learning & Strategy Evolution**:
   - *Episodic Memory* (`memory/episodic.py`): Persists plans, trajectory traces, tokens, and execution timings in SQLite or PostgreSQL + `pgvector`.
   - *Semantic Memory & Knowledge Graph* (`memory/semantic.py`, `memory/knowledge_graph.py`): 4-factor vector retrieval plus structured entity-relation triple extraction.
   - *Prioritized Experience Replay & Adaptive ZPD Curriculum* (`learning/`): Surprise-based replay mining and frontier competence task generation.
   - *Evolutionary Prompt Engine* (`evolution/`): Genetic mutation crossover & Pareto fitness tournament selection.
   - *Voyager Skill Library* (`memory/skills.py`): Synthesizes, unit-tests, and promotes verified Python functions into live tools.
4. **Multi-Agent Swarm, Zero-Trust Governance & Resilience**:
   - *Swarm Blackboard & Consensus* (`agent/blackboard.py`, `agent/consensus.py`, `agent/debate.py`, `agent/delegator.py`).
   - *Zero-Trust Safety & Sandboxing* (`safety/`, `sandbox/`): Declarative Policy Engine with RBAC, AST-safe Python sandbox, Copy-on-Write VFS tenant overlays, Watchdog circuit breakers, and deadlock detection.
   - *Plugin Architecture & OpenTelemetry* (`plugins/`, `telemetry/`): Lifecycle hooks and span export.
5. **Dual API & Mission Control Web Dashboard**:
   - **Mission Control Web UI** (`python main.py dashboard`): 12-tab interactive operations console featuring Live Console, Sandbox Lab, Telemetry, Memory & Rules, Skill Synthesizer, Benchmark Suite, Swarm Blackboard, Model Router, VFS & Security, Diagnostics Probes, Workflow DAG & HITL, and Learning & Replay.
   - **FastAPI ASGI Service** (`python main.py serve-api`): Typed OpenAPI 3.1 REST gateway (`api/app.py`, `docs/openapi.json`).

---

## Quickstart

### 1. Environment Setup
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Run an Autonomous Task
```bash
# Standard Orchestrator execution
python main.py run "Compute the sum of all prime numbers between 1 and 20"

# LangGraph StateGraph Workflow execution
python main.py run "Calculate compound interest on $1000 at 5% for 3 years" --workflow

# Local Ollama Provider execution
python main.py run "Analyze dataset statistics" --provider ollama
```

### 3. Launch Mission Control Dashboard & FastAPI Gateway
```bash
# Multi-threaded Mission Control UI & Telemetry Server
python main.py dashboard --port 8080

# FastAPI ASGI Gateway (Swagger UI at /docs)
python main.py serve-api --port 8000
```

### 4. Adaptive Learning, Diagnostics & Benchmark Suite
```bash
# Run closed-loop Adaptive ZPD & Prioritized Experience Replay cycles
python main.py learn --adaptive --cycles 3

# Run 9-subsystem unified health diagnostics probes
python main.py diagnostics

# Run held-out benchmark split
python -m eval.run --split test
```

### 5. Run Full Test Suite
```bash
pytest tests/ -v
```

---

## Docker Deployment

```bash
docker compose build
docker compose up
```

---

## Project Structure

```
nexus-autonomous-agent/
├── README.md                 # Project overview and documentation
├── Makefile                  # Build, test, eval, diagnostics, and server targets
├── Dockerfile                # Multi-stage production container
├── docker-compose.yml        # Orchestration configuration
├── main.py                   # Unified CLI application entry point
├── docs/                     # Architecture ADRs, runbooks, guides, OpenAPI spec
├── api/                      # FastAPI ASGI gateway & typed Pydantic schemas
├── agent/                    # Orchestrator, planner, executor, verifier, reflector, swarm
├── graph/                    # StateGraph workflow DAG, checkpointer, HITL, time-travel
├── learning/                 # Adaptive ZPD curriculum, prioritized replay, loop controller
├── evolution/                # Prompt chromosome mutator, strategy manager, tournament
├── memory/                   # Episodic, semantic, skill library & knowledge graph
├── routing/                  # Complexity classifier, tier arbiter & semantic model router
├── safety/                   # Guardrails, RBAC & declarative policy engine
├── sandbox/                  # CoW virtual filesystem overlays, tenant isolation & watchdog
├── plugins/                  # Extensible plugin lifecycle hooks & built-in audit/cost plugins
├── telemetry/                # OpenTelemetry-compatible tracer, context & exporter
├── tools/                    # Sandboxed tool layer (calculator, python, files, web)
├── dashboard/                # Mission Control REST server, diagnostics & 12-tab UI
├── eval/                     # Empirical train/val/test benchmark harness
└── tests/                    # 133 unit, integration, API, CLI, and security tests
```

---

## Evaluation Benchmark

| Configuration | Test Split Accuracy | Avg Steps | Avg Tokens |
| :--- | :--- | :--- | :--- |
| **Nexus Autonomous System (v1.0.0)** | **100.0%** | **2.0** | **229.7** |

---

## License

MIT License. Designed and developed for autonomous AI research.


