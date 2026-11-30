"""LangGraph-compatible Workflow Orchestrator for Autonomous AI Agent with Checkpointing and HITL."""

from __future__ import annotations
import copy
import concurrent.futures
import json
from typing import Any, Callable, Dict, List, Optional, Set, Union

from agent.llm import LLMInterface, get_llm
from agent.planner import Planner
from agent.executor import Executor
from agent.verifier import Verdict, Verifier
from agent.reflector import Reflector
from memory.episodic import EpisodicMemory
from memory.semantic import SemanticMemory
from memory.skills import SkillLibrary
from tools.base import ToolRegistry, get_default_registry
from graph.state import AgentState
from graph.checkpoint import StateCheckpointer, GraphCheckpoint

# Optional LangGraph integration
try:
    from langgraph.graph import StateGraph as OfficialStateGraph, END
    HAS_LANGGRAPH = True
except ImportError:
    HAS_LANGGRAPH = False
    END = "__END__"


class LightweightStateGraph:
    """Zero-dependency StateGraph runner matching LangGraph's API with checkpointing and HITL."""

    def __init__(
        self,
        state_schema: type,
        checkpointer: Optional[StateCheckpointer] = None,
        interrupt_before: Optional[List[str]] = None,
        interrupt_after: Optional[List[str]] = None,
    ):
        self.state_schema = state_schema
        self.checkpointer = checkpointer or StateCheckpointer()
        self.nodes: Dict[str, Callable[[Any], Dict[str, Any]]] = {}
        self.edges: Dict[str, str] = {}
        self.conditional_edges: Dict[str, tuple[Callable[[Any], str], Dict[str, str]]] = {}
        self.interrupt_before: Set[str] = set(interrupt_before or [])
        self.interrupt_after: Set[str] = set(interrupt_after or [])
        self.parallel_branches: Dict[str, tuple[Dict[str, Callable[[Any], Dict[str, Any]]], str]] = {}
        self.entry_point: Optional[str] = None

    def add_node(self, name: str, fn: Callable[[Any], Dict[str, Any]]):
        self.nodes[name] = fn

    def set_entry_point(self, name: str):
        self.entry_point = name

    def add_edge(self, source: str, target: str):
        self.edges[source] = target

    def add_conditional_edges(self, source: str, condition_fn: Callable[[Any], str], mapping: Dict[str, str]):
        self.conditional_edges[source] = (condition_fn, mapping)

    def add_parallel_branches(
        self,
        source_node: str,
        branches: Dict[str, Callable[[Any], Dict[str, Any]]],
        join_node: str,
    ):
        """Adds parallel fan-out branches evaluated concurrently, joining at join_node."""
        self.parallel_branches[source_node] = (branches, join_node)

    def compile(self) -> CompiledGraph:
        return CompiledGraph(self)


class CompiledGraph:
    def __init__(self, graph: LightweightStateGraph):
        self.graph = graph

    def invoke(
        self,
        initial_state: Union[Dict[str, Any], AgentState],
        thread_id: Optional[str] = None,
        start_node: Optional[str] = None,
    ) -> AgentState:
        if isinstance(initial_state, dict):
            state = self.graph.state_schema(**initial_state)
        else:
            state = initial_state

        if thread_id:
            state.thread_id = thread_id

        current_node = start_node or self.graph.entry_point
        visited_count = 0
        max_transitions = 50

        # Initial checkpoint
        if self.graph.checkpointer and current_node:
            cp = self.graph.checkpointer.save(state.thread_id, "START", state)
            state.checkpoint_id = cp.checkpoint_id

        while current_node and current_node != END and visited_count < max_transitions:
            visited_count += 1
            state.current_node = current_node

            # 1. Checkpoint & HITL Interrupt Before Node
            if current_node in self.graph.interrupt_before and not getattr(state, "_resuming", False):
                state.interrupted = True
                state.interrupt_node = current_node
                state.interrupt_reason = f"Human-in-the-loop interruption requested before node '{current_node}'"
                state.status = "suspended"
                if self.graph.checkpointer:
                    cp = self.graph.checkpointer.save(
                        state.thread_id,
                        current_node,
                        state,
                        metadata={"interrupted": True, "position": "before"},
                    )
                    state.checkpoint_id = cp.checkpoint_id
                return state

            # Clear resuming flag
            if hasattr(state, "_resuming"):
                delattr(state, "_resuming")

            # 2. Parallel Fan-Out Execution
            if current_node in self.graph.parallel_branches:
                branches, join_node = self.graph.parallel_branches[current_node]
                results = {}
                with concurrent.futures.ThreadPoolExecutor(max_workers=len(branches)) as executor:
                    futures = {
                        executor.submit(fn, copy.deepcopy(state)): name
                        for name, fn in branches.items()
                    }
                    for fut in concurrent.futures.as_completed(futures):
                        name = futures[fut]
                        try:
                            results[name] = fut.result()
                        except Exception as e:
                            results[name] = {"error": str(e)}

                state.parallel_results.update(results)
                if self.graph.checkpointer:
                    cp = self.graph.checkpointer.save(
                        state.thread_id,
                        f"parallel_{current_node}",
                        state,
                        metadata={"parallel_branches": list(branches.keys())},
                    )
                    state.checkpoint_id = cp.checkpoint_id
                current_node = join_node
                continue

            node_fn = self.graph.nodes.get(current_node)
            if not node_fn:
                break

            # 3. Node Execution
            updates = node_fn(state)
            interrupted_by_node = False
            interrupt_reason = None

            if updates and isinstance(updates, dict):
                if updates.get("__interrupt__"):
                    interrupted_by_node = True
                    interrupt_reason = updates.get("reason", f"Node '{current_node}' requested human review")
                    updates = {k: v for k, v in updates.items() if not k.startswith("__") and k != "reason"}

                for k, v in updates.items():
                    if hasattr(state, k):
                        setattr(state, k, v)

            # 4. Checkpoint & HITL Interrupt After Node
            if interrupted_by_node or current_node in self.graph.interrupt_after:
                state.interrupted = True
                state.interrupt_node = current_node
                state.interrupt_reason = interrupt_reason or f"Human-in-the-loop interruption requested after node '{current_node}'"
                state.status = "suspended"
                if self.graph.checkpointer:
                    cp = self.graph.checkpointer.save(
                        state.thread_id,
                        current_node,
                        state,
                        metadata={"interrupted": True, "position": "after"},
                    )
                    state.checkpoint_id = cp.checkpoint_id
                return state

            # 5. Normal Checkpoint after Node
            if self.graph.checkpointer:
                cp = self.graph.checkpointer.save(state.thread_id, current_node, state)
                state.checkpoint_id = cp.checkpoint_id

            # 6. Edge Traversal
            if current_node in self.graph.conditional_edges:
                cond_fn, mapping = self.graph.conditional_edges[current_node]
                decision = cond_fn(state)
                current_node = mapping.get(decision, END)
            elif current_node in self.graph.edges:
                current_node = self.graph.edges[current_node]
            else:
                current_node = END

        state.current_node = None
        state.interrupted = False
        return state

    def resume(
        self,
        thread_id: str,
        resume_patch: Optional[Dict[str, Any]] = None,
    ) -> AgentState:
        """Resumes execution of an interrupted workflow from its latest checkpoint."""
        latest_cp = self.graph.checkpointer.get_latest(thread_id)
        if not latest_cp:
            raise ValueError(f"No checkpoint found to resume thread '{thread_id}'")

        restored_dict = copy.deepcopy(latest_cp.state_snapshot)
        if resume_patch:
            restored_dict.update(resume_patch)

        restored_dict["interrupted"] = False
        restored_dict["interrupt_reason"] = None
        restored_dict["status"] = "executing"

        resume_node = restored_dict.get("interrupt_node") or self.graph.entry_point
        state = self.graph.state_schema(**restored_dict)
        setattr(state, "_resuming", True)

        if latest_cp.metadata.get("position") == "after":
            if resume_node in self.graph.conditional_edges:
                cond_fn, mapping = self.graph.conditional_edges[resume_node]
                decision = cond_fn(state)
                next_node = mapping.get(decision, END)
            elif resume_node in self.graph.edges:
                next_node = self.graph.edges[resume_node]
            else:
                next_node = END
            return self.invoke(state, thread_id=thread_id, start_node=next_node)
        else:
            return self.invoke(state, thread_id=thread_id, start_node=resume_node)


class AgentWorkflow:
    """Stateful agent workflow with planning, execution, verification, checkpointing, and HITL."""

    def __init__(
        self,
        llm: Optional[LLMInterface] = None,
        tool_registry: Optional[ToolRegistry] = None,
        episodic_memory: Optional[EpisodicMemory] = None,
        semantic_memory: Optional[SemanticMemory] = None,
        skill_library: Optional[SkillLibrary] = None,
        checkpointer: Optional[StateCheckpointer] = None,
        interrupt_before: Optional[List[str]] = None,
        interrupt_after: Optional[List[str]] = None,
    ):
        self.llm = llm or get_llm("mock")
        self.tool_registry = tool_registry or get_default_registry()
        self.episodic_memory = episodic_memory or EpisodicMemory()
        self.semantic_memory = semantic_memory or SemanticMemory()
        self.skill_library = skill_library or SkillLibrary(tool_registry=self.tool_registry)
        self.checkpointer = checkpointer or StateCheckpointer()
        self.interrupt_before = interrupt_before or []
        self.interrupt_after = interrupt_after or []

        self.planner = Planner(llm=self.llm)
        self.executor = Executor(llm=self.llm, tool_registry=self.tool_registry)
        self.verifier = Verifier(llm=self.llm)
        self.reflector = Reflector(llm=self.llm)

        self.graph = self._build_graph()

    def _build_graph(self) -> CompiledGraph:
        workflow = LightweightStateGraph(
            AgentState,
            checkpointer=self.checkpointer,
            interrupt_before=self.interrupt_before,
            interrupt_after=self.interrupt_after,
        )

        # 1. Define Nodes
        workflow.add_node("retrieve_memory", self._retrieve_memory_node)
        workflow.add_node("plan", self._plan_node)
        workflow.add_node("execute", self._execute_node)
        workflow.add_node("verify", self._verify_node)
        workflow.add_node("reflect", self._reflect_node)
        workflow.add_node("record_episode", self._record_episode_node)

        # 2. Define Flow
        workflow.set_entry_point("retrieve_memory")
        workflow.add_edge("retrieve_memory", "plan")
        workflow.add_edge("plan", "execute")
        workflow.add_edge("execute", "verify")

        # 3. Conditional Edge on Verification Outcome
        workflow.add_conditional_edges(
            "verify",
            self._should_replan_condition,
            {
                "retry": "plan",
                "proceed": "reflect",
            },
        )

        workflow.add_edge("reflect", "record_episode")
        workflow.add_edge("record_episode", END)

        return workflow.compile()

    def _retrieve_memory_node(self, state: AgentState) -> Dict[str, Any]:
        lessons = []
        skills = []
        if state.use_memory:
            lesson_items = self.semantic_memory.retrieve(state.goal, k=5)
            lessons = [f"{item.situation}: {item.rule}" for item in lesson_items]
            skill_items = self.skill_library.retrieve_skills(state.goal, k=3)
            skills = [f"{s.name}(): {s.description}" for s in skill_items]

        return {
            "retrieved_lessons": lessons,
            "retrieved_skills": skills,
            "status": "memory_retrieved",
        }

    def _plan_node(self, state: AgentState) -> Dict[str, Any]:
        state.iteration += 1
        plan = self.planner.make_plan(
            goal=state.goal,
            retrieved_lessons=state.retrieved_lessons,
            retrieved_skills=state.retrieved_skills,
        )
        return {"plan": plan, "status": "planned"}

    def _execute_node(self, state: AgentState) -> Dict[str, Any]:
        context = f"Plan subtasks: {', '.join(state.plan.subtasks)}" if state.plan else None
        execution = self.executor.run(
            goal=state.goal,
            context=context,
            retrieved_lessons=state.retrieved_lessons,
            retrieved_skills=state.retrieved_skills,
        )
        return {"execution": execution, "status": "executed"}

    def _verify_node(self, state: AgentState) -> Dict[str, Any]:
        if state.expected_output is not None:
            verdict = self.verifier.check_programmatic(
                actual_output=state.execution.answer,
                expected_output=state.expected_output,
            )
        else:
            verdict = self.verifier.check_llm_judge(
                goal=state.goal,
                output=state.execution.answer,
            )
        return {"verdict": verdict, "status": "verified" if verdict.passed else "failed"}

    def _should_replan_condition(self, state: AgentState) -> str:
        if state.verdict and not state.verdict.passed and state.iteration < state.max_retries:
            return "retry"
        return "proceed"

    def _reflect_node(self, state: AgentState) -> Dict[str, Any]:
        if not state.use_reflection or not state.execution:
            return {"status": "completed"}

        traj_str = "\n".join(
            f"Step {s.step_index}: Thought: {s.thought} | Action: {s.action_name}({s.action_args}) | Obs: {s.observation}"
            for s in state.execution.trajectory
        )
        reflection = self.reflector.reflect(
            goal=state.goal,
            trajectory_str=traj_str,
            verdict=state.verdict,
        )

        if reflection and reflection.lessons:
            for l in reflection.lessons:
                self.semantic_memory.add_lesson(l)

        return {"reflection": reflection, "status": "reflected"}

    def _record_episode_node(self, state: AgentState) -> Dict[str, Any]:
        if not state.execution or not state.verdict:
            return {"status": "completed"}

        self.episodic_memory.record_episode(
            goal=state.goal,
            plan=state.plan.model_dump() if state.plan else {},
            trajectory=state.execution.trajectory,
            passed=state.verdict.passed,
            score=state.verdict.score,
            total_steps=state.execution.total_steps,
            total_tokens=state.execution.total_tokens,
            duration_sec=state.execution.duration_sec,
        )
        return {"status": "completed"}

    def run(
        self,
        goal: str,
        expected_output: Optional[Any] = None,
        use_memory: bool = True,
        use_reflection: bool = True,
        thread_id: Optional[str] = None,
    ) -> AgentState:
        initial_state = AgentState(
            goal=goal,
            expected_output=expected_output,
            use_memory=use_memory,
            use_reflection=use_reflection,
        )
        if thread_id:
            initial_state.thread_id = thread_id
        return self.graph.invoke(initial_state, thread_id=initial_state.thread_id)

    def resume(
        self,
        thread_id: str,
        resume_patch: Optional[Dict[str, Any]] = None,
    ) -> AgentState:
        """Resumes an interrupted workflow from its latest checkpoint."""
        return self.graph.resume(thread_id, resume_patch=resume_patch)

    def time_travel(
        self,
        thread_id: str,
        checkpoint_id: str,
        state_patch: Optional[Dict[str, Any]] = None,
    ) -> AgentState:
        """Reverts workflow to a prior checkpoint and resumes execution from that point."""
        restored_state_dict = self.checkpointer.time_travel(thread_id, checkpoint_id, state_patch=state_patch)
        reverted_cp = self.checkpointer.get(thread_id, checkpoint_id)
        target_node = reverted_cp.node_name if reverted_cp else self.graph.graph.entry_point
        restored_state = AgentState(**restored_state_dict)
        return self.graph.invoke(restored_state, thread_id=thread_id, start_node=target_node)

    def list_checkpoints(self, thread_id: str) -> List[GraphCheckpoint]:
        return self.checkpointer.list_history(thread_id)
