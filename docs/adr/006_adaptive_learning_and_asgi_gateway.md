# ADR 006: Adaptive ZPD Curriculum, Prioritized Experience Replay & Dual ASGI Gateway

## Status
Accepted

## Context
As Nexus scaled to support stateful checkpointed DAGs, Human-in-the-Loop (HITL) governance, and 9 monitored subsystems, static benchmark evaluation and single-process HTTP serving introduced two limitations:
1. Uniform benchmark runs repeatedly evaluated already-mastered tasks without mining high-surprise failures or targeting domain competence gaps.
2. External microservices and typed OpenAPI consumers lacked an ASGI-native interface alongside the built-in Mission Control HUD server.

## Decision
We implement:
1. **Prioritized Experience Replay (`learning/replay.py`)**:
   - Scores historical `EpisodeRecord` traces by outcome error and step-efficiency surprise, classifying high-signal examples into `golden_demo`, `near_miss`, and `failure_recovery`.
2. **Adaptive ZPD Curriculum (`learning/curriculum.py` & `learning/engine.py`)**:
   - Computes Laplace-smoothed per-domain competence and allocates practice tasks near the Zone of Proximal Development frontier using UCB exploration bonuses.
   - Consolidates mined insights back into `SemanticMemory` inside closed-loop `SelfLearningEngine` cycles.
3. **Dual ASGI & Mission Control Interface (`api/app.py` & `scripts/export_openapi.py`)**:
   - Exposes typed FastAPI Pydantic routes while synchronizing a complete OpenAPI specification across all REST and SSE endpoints.

## Consequences
- Self-learning cycles focus compute on unexplored or near-miss domains rather than repeating trivial successes.
- Both browser operators (Mission Control) and automated API clients (FastAPI + OpenAPI 3.1) operate against consistent subsystem interfaces.
