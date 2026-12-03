"""FastAPI ASGI Application exposing Agent Execution, Workflows, Learning, Routing, Safety, and Diagnostics."""

from __future__ import annotations
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from agent.blackboard import Blackboard
from agent.consensus import ConsensusEngine
from agent.llm import MockLLM
from agent.orchestrator import Orchestrator
from dashboard.diagnostics import SystemDiagnostics
from evolution import StrategyManager, EvolutionaryTournament
from graph.workflow import AgentWorkflow
from learning.engine import SelfLearningEngine
from memory.knowledge_graph import KnowledgeGraph
from plugins.builtin.audit_logger import AuditLoggerPlugin
from plugins.builtin.cost_tracker import CostTrackerPlugin
from plugins.manager import PluginManager
from routing import ComplexityClassifier, ModelRouter
from safety.policy_engine import ActionPolicy, EffectType, PolicyEngine
from sandbox.tenant import TenantConfig, TenantWorkspaceManager
from sandbox.watchdog import SandboxWatchdog
from telemetry.context import get_global_tracer
from telemetry.exporter import TraceExporter
from tools.base import get_default_registry


# --- Request Schemas ---

class TaskRunRequest(BaseModel):
    goal: str
    expected_output: Optional[Any] = None
    use_memory: bool = True
    use_reflection: bool = True


class WorkflowRunRequest(BaseModel):
    goal: str
    thread_id: Optional[str] = None
    interrupt_before: List[str] = Field(default_factory=list)
    interrupt_after: List[str] = Field(default_factory=list)


class WorkflowResumeRequest(BaseModel):
    thread_id: str
    action: str = "APPROVE"
    state_patch: Dict[str, Any] = Field(default_factory=dict)


class WorkflowTimeTravelRequest(BaseModel):
    thread_id: str
    checkpoint_id: str
    state_patch: Dict[str, Any] = Field(default_factory=dict)


class LearningCycleRequest(BaseModel):
    curriculum_size: int = Field(default=3, ge=1, le=20)
    replay_k: int = Field(default=3, ge=1, le=50)
    use_reflection: bool = True


class RoutingSimulateRequest(BaseModel):
    goal: str
    max_budget_usd: Optional[float] = None


class PolicyEvaluateRequest(BaseModel):
    action: str
    resource: str = "*"
    args: Dict[str, Any] = Field(default_factory=dict)


class BlackboardPostRequest(BaseModel):
    sender: str = "api-client"
    topic: str
    content: Any
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


def create_app(
    orchestrator: Optional[Orchestrator] = None,
    workflow: Optional[AgentWorkflow] = None,
    learning_engine: Optional[SelfLearningEngine] = None,
    workspace_root: Optional[Path] = None,
) -> FastAPI:
    """Builds and configures the FastAPI ASGI service with injectable subsystems for clean testing."""
    app = FastAPI(
        title="Nexus Autonomous Agent ASGI API",
        version="1.1.0",
        description="Typed FastAPI gateway for autonomous task execution, stateful DAGs with HITL, adaptive learning, and diagnostics.",
    )

    plugin_manager = PluginManager(tool_registry=get_default_registry())
    plugin_manager.register(AuditLoggerPlugin())
    plugin_manager.register(CostTrackerPlugin())

    watchdog = SandboxWatchdog(failure_threshold=3, recovery_timeout_sec=30.0)
    policy_engine = PolicyEngine()
    policy_engine.add_policy(
        ActionPolicy(
            id="default_protection",
            name="Block System Shutdown",
            effect=EffectType.DENY,
            actions=["system_shutdown", "wipe_database"],
        )
    )

    root_dir = workspace_root or (Path(__file__).resolve().parent.parent / "sandbox_workspace")
    workspace_manager = TenantWorkspaceManager(root_dir=root_dir)
    workspace_manager.register_tenant(TenantConfig(tenant_id="default"))

    model_router = ModelRouter()
    classifier = ComplexityClassifier()
    strategy_manager = StrategyManager()
    blackboard = Blackboard()
    consensus_engine = ConsensusEngine()
    knowledge_graph = KnowledgeGraph()

    orch = orchestrator or Orchestrator(
        llm=MockLLM(),
        plugin_manager=plugin_manager,
        watchdog=watchdog,
    )
    wf = workflow or AgentWorkflow(
        llm=orch.llm,
        tool_registry=orch.executor.tool_registry,
        episodic_memory=orch.episodic_memory,
        semantic_memory=orch.semantic_memory,
        skill_library=orch.skill_library,
    )
    learn_eng = learning_engine or SelfLearningEngine(orchestrator=orch)
    workflow_threads: Dict[str, Any] = {}

    @app.get("/health")
    def health_check() -> Dict[str, Any]:
        return {"status": "ok", "service": "nexus-autonomous-agent"}

    @app.get("/api/stats")
    def get_stats() -> Dict[str, Any]:
        summary = orch.episodic_memory.get_summary_stats()
        return {
            "summary": summary,
            "skills_count": len(orch.skill_library.skills),
            "lessons_count": len(orch.semantic_memory.items),
        }

    @app.get("/api/diagnostics")
    def get_diagnostics() -> Dict[str, Any]:
        ctx = {
            "orchestrator": orch,
            "workspace_manager": workspace_manager,
            "watchdog": watchdog,
            "policy_engine": policy_engine,
            "model_router": model_router,
            "blackboard": blackboard,
            "knowledge_graph": knowledge_graph,
            "workflow": wf,
            "workflow_threads": workflow_threads,
            "learning_engine": learn_eng,
        }
        return SystemDiagnostics(server_context=ctx).probe_all().model_dump()

    @app.post("/api/run")
    def run_task(req: TaskRunRequest) -> Dict[str, Any]:
        report = orch.run_task(
            goal=req.goal,
            expected_output=req.expected_output,
            use_memory=req.use_memory,
            use_reflection=req.use_reflection,
        )
        return {
            "goal": report.goal,
            "passed": report.passed,
            "answer": report.execution.answer,
            "steps": report.execution.total_steps,
            "tokens": report.execution.total_tokens,
            "verdict": report.verdict.model_dump(),
        }

    # --- Workflows & HITL Endpoints ---

    @app.post("/api/workflows/run")
    def run_workflow(req: WorkflowRunRequest) -> Dict[str, Any]:
        t_id = req.thread_id or str(uuid.uuid4())[:12]
        # Configure temporary interruption triggers cleanly per graph invocation
        wf.graph.graph.interrupt_before = set(req.interrupt_before)
        wf.graph.graph.interrupt_after = set(req.interrupt_after)

        state = wf.run(goal=req.goal, thread_id=t_id)
        workflow_threads[state.thread_id] = state
        return {
            "thread_id": state.thread_id,
            "status": state.status,
            "interrupted": state.interrupted,
            "interrupt_node": state.interrupt_node,
            "interrupt_reason": state.interrupt_reason,
            "current_node": state.current_node,
            "checkpoint_id": state.checkpoint_id,
            "answer": state.execution.answer if state.execution else None,
        }

    @app.post("/api/workflows/resume")
    def resume_workflow(req: WorkflowResumeRequest) -> Dict[str, Any]:
        if req.thread_id not in workflow_threads:
            raise HTTPException(status_code=404, detail="Workflow thread not found")

        if req.action.upper() == "REJECT":
            cur = workflow_threads[req.thread_id]
            cur.status = "aborted"
            cur.interrupted = False
            return {"thread_id": req.thread_id, "status": "aborted"}

        state = wf.resume(thread_id=req.thread_id, resume_patch=req.state_patch)
        workflow_threads[req.thread_id] = state
        return {
            "thread_id": state.thread_id,
            "status": state.status,
            "interrupted": state.interrupted,
            "checkpoint_id": state.checkpoint_id,
            "answer": state.execution.answer if state.execution else None,
        }

    @app.get("/api/workflows/checkpoints")
    def list_workflow_checkpoints(thread_id: str = Query(default="default")) -> Dict[str, Any]:
        cps = wf.list_checkpoints(thread_id)
        return {"thread_id": thread_id, "checkpoints": [c.model_dump() for c in cps]}

    @app.post("/api/workflows/time-travel")
    def time_travel_workflow(req: WorkflowTimeTravelRequest) -> Dict[str, Any]:
        try:
            state = wf.time_travel(req.thread_id, req.checkpoint_id, state_patch=req.state_patch)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        workflow_threads[req.thread_id] = state
        return {
            "thread_id": state.thread_id,
            "status": state.status,
            "checkpoint_id": state.checkpoint_id,
            "reverted": True,
        }

    # --- Adaptive Learning & Replay Endpoints ---

    @app.get("/api/learning/status")
    def learning_status() -> Dict[str, Any]:
        return learn_eng.get_status()

    @app.get("/api/learning/curriculum")
    def learning_curriculum(count: int = Query(default=4, ge=1, le=20)) -> Dict[str, Any]:
        tasks = learn_eng.curriculum.generate_curriculum(count=count)
        return {"tasks": [t.model_dump() for t in tasks]}

    @app.get("/api/learning/replay")
    def learning_replay(k: int = Query(default=5, ge=1, le=50)) -> Dict[str, Any]:
        samples = learn_eng.replay_buffer.sample_prioritized(k=k)
        golden = learn_eng.replay_buffer.extract_golden_demonstrations(limit=3)
        return {
            "samples": [s.model_dump() for s in samples],
            "golden_demos": [g.model_dump() for g in golden],
        }

    @app.post("/api/learning/cycle")
    def run_adaptive_learning_cycle(req: LearningCycleRequest) -> Dict[str, Any]:
        metrics = learn_eng.run_learning_cycle(
            curriculum_size=req.curriculum_size,
            replay_k=req.replay_k,
            use_reflection=req.use_reflection,
        )
        return {
            "ok": True,
            "metrics": metrics.model_dump(),
            "status": learn_eng.get_status(),
        }

    # --- Routing, Safety, Telemetry & Swarm Endpoints ---

    @app.get("/api/routing/models")
    def get_routing_models() -> Dict[str, Any]:
        return {"tiers": model_router.get_tier_info()}

    @app.post("/api/routing/simulate")
    def simulate_routing(req: RoutingSimulateRequest) -> Dict[str, Any]:
        assessment = classifier.assess(req.goal)
        tier_cfg = model_router.route(req.goal, max_budget_usd=req.max_budget_usd)
        return {
            "goal": req.goal,
            "complexity": assessment.model_dump(),
            "selected_tier": tier_cfg.model_dump(),
        }

    @app.get("/api/policies")
    def list_policies() -> Dict[str, Any]:
        return {"policies": policy_engine.list_policies()}

    @app.post("/api/policies/evaluate")
    def evaluate_policy(req: PolicyEvaluateRequest) -> Dict[str, Any]:
        allowed, reason = policy_engine.evaluate(req.action, resource=req.resource, args=req.args)
        return {"allowed": allowed, "reason": reason}

    @app.get("/api/watchdog/status")
    def get_watchdog_status() -> Dict[str, Any]:
        return watchdog.get_status()

    @app.get("/api/vfs/status")
    def get_vfs_status() -> Dict[str, Any]:
        return {"tenants": workspace_manager.list_tenants()}

    @app.post("/api/blackboard/post")
    def post_blackboard(req: BlackboardPostRequest) -> Dict[str, Any]:
        msg = blackboard.post(
            sender=req.sender,
            topic=req.topic,
            content=req.content,
            confidence=req.confidence,
        )
        return {"ok": True, "message": msg.model_dump()}

    @app.get("/api/blackboard/messages")
    def list_blackboard(topic: Optional[str] = None, limit: int = 20) -> Dict[str, Any]:
        msgs = blackboard.get_messages(topic=topic, limit=limit)
        return {"messages": [m.model_dump() for m in msgs]}

    @app.get("/api/traces")
    def get_traces() -> Dict[str, Any]:
        exporter = TraceExporter(get_global_tracer())
        return {"traces": exporter.to_dict_list()}

    return app


app = create_app()


def run_api(host: str = "127.0.0.1", port: int = 8000):
    """Starts the FastAPI ASGI service with Uvicorn if installed."""
    try:
        import uvicorn
    except ImportError as exc:
        raise RuntimeError(
            "uvicorn is required to serve the FastAPI ASGI gateway. Install with `pip install uvicorn`."
        ) from exc
    uvicorn.run(app, host=host, port=port)
