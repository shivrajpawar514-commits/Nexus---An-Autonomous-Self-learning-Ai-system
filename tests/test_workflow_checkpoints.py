"""Comprehensive test suite for stateful DAG workflow checkpointing, HITL interruption, and time travel."""

import pytest
from unittest.mock import MagicMock
from graph.state import AgentState
from graph.checkpoint import StateCheckpointer, GraphCheckpoint
from graph.workflow import LightweightStateGraph, AgentWorkflow, END
from agent.llm import MockLLM


class TestStateCheckpointer:
    """Tests for StateCheckpointer snapshot serialization and time-travel replay."""

    def test_save_and_retrieve_checkpoint(self):
        checkpointer = StateCheckpointer()
        state = AgentState(goal="Test Checkpointing", status="executing")

        cp = checkpointer.save("thread-1", "node_a", state)
        assert cp.thread_id == "thread-1"
        assert cp.node_name == "node_a"
        assert cp.step_index == 0
        assert cp.state_snapshot["goal"] == "Test Checkpointing"

        retrieved = checkpointer.get("thread-1", cp.checkpoint_id)
        assert retrieved is not None
        assert retrieved.checkpoint_id == cp.checkpoint_id

    def test_thread_isolation(self):
        checkpointer = StateCheckpointer()
        checkpointer.save("thread-A", "node_1", AgentState(goal="Goal A"))
        checkpointer.save("thread-B", "node_1", AgentState(goal="Goal B"))

        assert len(checkpointer.list_history("thread-A")) == 1
        assert len(checkpointer.list_history("thread-B")) == 1
        assert checkpointer.get_latest("thread-A").state_snapshot["goal"] == "Goal A"
        assert checkpointer.get_latest("thread-B").state_snapshot["goal"] == "Goal B"

    def test_checkpoint_diff_calculation(self):
        checkpointer = StateCheckpointer()
        state1 = AgentState(goal="Initial", iteration=0)
        cp1 = checkpointer.save("thread-diff", "step1", state1)

        state2 = AgentState(goal="Updated", iteration=1)
        cp2 = checkpointer.save("thread-diff", "step2", state2)

        diff = cp2.get_diff(cp1)
        assert "iteration" in diff["modified"]
        assert diff["modified"]["iteration"] == {"from": 0, "to": 1}
        assert diff["modified"]["goal"] == {"from": "Initial", "to": "Updated"}

    def test_time_travel_rollback(self):
        checkpointer = StateCheckpointer()
        state1 = AgentState(goal="Step 1 Goal", status="step1")
        cp1 = checkpointer.save("thread-tt", "node1", state1)

        state2 = AgentState(goal="Step 2 Goal", status="step2")
        checkpointer.save("thread-tt", "node2", state2)

        restored = checkpointer.time_travel("thread-tt", cp1.checkpoint_id, state_patch={"status": "reverted"})
        assert restored["goal"] == "Step 1 Goal"
        assert restored["status"] == "reverted"
        # Should record a new time-travel checkpoint
        assert len(checkpointer.list_history("thread-tt")) == 3


class TestWorkflowInterruptionAndHITL:
    """Tests for graph interruption, human-in-the-loop pausing, and resumption."""

    def test_interrupt_before_node_and_resume(self):
        checkpointer = StateCheckpointer()
        graph = LightweightStateGraph(
            AgentState,
            checkpointer=checkpointer,
            interrupt_before=["step_b"],
        )

        def node_a(state: AgentState):
            return {"goal": state.goal + " -> [A]", "status": "running"}

        def node_b(state: AgentState):
            return {"goal": state.goal + " -> [B]", "status": "completed"}

        graph.add_node("step_a", node_a)
        graph.add_node("step_b", node_b)
        graph.set_entry_point("step_a")
        graph.add_edge("step_a", "step_b")
        graph.add_edge("step_b", END)

        app = graph.compile()
        initial = AgentState(goal="Start", thread_id="thread-hitl-1")
        state = app.invoke(initial)

        # Should be interrupted before step_b
        assert state.interrupted is True
        assert state.status == "suspended"
        assert state.interrupt_node == "step_b"
        assert "[A]" in state.goal
        assert "[B]" not in state.goal

        # Resume execution
        resumed_state = app.resume("thread-hitl-1")
        assert resumed_state.interrupted is False
        assert resumed_state.status == "completed"
        assert "[B]" in resumed_state.goal

    def test_dynamic_node_interrupt_request(self):
        checkpointer = StateCheckpointer()
        graph = LightweightStateGraph(AgentState, checkpointer=checkpointer)

        def safe_node(state: AgentState):
            return {"status": "ok"}

        def sensitive_node(state: AgentState):
            return {"__interrupt__": True, "reason": "Sensitive operation requires confirmation"}

        def final_node(state: AgentState):
            return {"status": "finished"}

        graph.add_node("safe", safe_node)
        graph.add_node("sensitive", sensitive_node)
        graph.add_node("final", final_node)
        graph.set_entry_point("safe")
        graph.add_edge("safe", "sensitive")
        graph.add_edge("sensitive", "final")
        graph.add_edge("final", END)

        app = graph.compile()
        state = app.invoke(AgentState(goal="Secure Task", thread_id="thread-sec-1"))

        assert state.interrupted is True
        assert state.status == "suspended"
        assert "Sensitive operation" in state.interrupt_reason

        # Resume after approval
        resumed = app.resume("thread-sec-1")
        assert resumed.interrupted is False
        assert resumed.status == "finished"

    def test_parallel_fan_out_execution(self):
        checkpointer = StateCheckpointer()
        graph = LightweightStateGraph(AgentState, checkpointer=checkpointer)

        def start_node(state: AgentState):
            return {"goal": state.goal + " [Prepared]"}

        def worker_1(state: AgentState):
            return {"worker_1_result": 42}

        def worker_2(state: AgentState):
            return {"worker_2_result": "acknowledged"}

        def join_node(state: AgentState):
            return {"status": "joined"}

        graph.add_node("start", start_node)
        graph.add_node("join", join_node)
        graph.set_entry_point("start")
        graph.add_parallel_branches("start", {"branch1": worker_1, "branch2": worker_2}, join_node="join")
        graph.add_edge("join", END)

        app = graph.compile()
        final_state = app.invoke(AgentState(goal="Parallel Task", thread_id="thread-par-1"))

        assert final_state.status == "joined"
        assert "branch1" in final_state.parallel_results
        assert "branch2" in final_state.parallel_results
        assert final_state.parallel_results["branch1"]["worker_1_result"] == 42


class TestAgentWorkflowIntegrationWithCheckpoints:
    """End-to-end integration tests for AgentWorkflow with checkpointer and time-travel."""

    def test_agent_workflow_full_run_with_checkpoints(self):
        llm = MockLLM()
        workflow = AgentWorkflow(llm=llm)

        state = workflow.run(
            goal="Calculate 5 * 10",
            expected_output=50,
            thread_id="thread-e2e-1",
        )

        assert state.status == "completed"
        cps = workflow.list_checkpoints("thread-e2e-1")
        assert len(cps) >= 5
        node_names = [c.node_name for c in cps]
        assert "retrieve_memory" in node_names
        assert "plan" in node_names
        assert "execute" in node_names
        assert "verify" in node_names

    def test_agent_workflow_time_travel_reexecution(self):
        llm = MockLLM()
        workflow = AgentWorkflow(llm=llm)

        state = workflow.run(
            goal="Compute prime factors",
            thread_id="thread-tt-e2e",
        )
        assert state.status == "completed"

        cps = workflow.list_checkpoints("thread-tt-e2e")
        plan_cp = next(c for c in cps if c.node_name == "plan")

        # Roll back to plan node and resume with state patch
        reverted_state = workflow.time_travel(
            thread_id="thread-tt-e2e",
            checkpoint_id=plan_cp.checkpoint_id,
            state_patch={"goal": "Updated goal after time travel"},
        )

        assert reverted_state.status == "completed"
        updated_cps = workflow.list_checkpoints("thread-tt-e2e")
        assert len(updated_cps) > len(cps)
