# Stateful Workflow DAG Engine, Checkpointing & Human-in-the-Loop (HITL) Guide

## 1. Overview
Nexus implements a production-grade, stateful **Directed Acyclic Graph (DAG) Workflow Engine** (`graph/workflow.py`) with integrated snapshot checkpointing (`graph/checkpoint.py`), parallel branch fan-out, and a **Human-in-the-Loop (HITL)** interruption protocol.

This architecture enables autonomous agents to execute complex, multi-stage tasks with deterministic state transitions, time-travel rollback capabilities, and operator oversight for high-risk or sensitive decisions.

---

## 2. Core Architecture

### State Machine Lifecycle
```mermaid
graph LR
    START((Start)) --> retrieve_memory[retrieve_memory]
    retrieve_memory --> plan[plan]
    plan --> execute[execute]
    execute --> verify[verify]
    verify -->|Retry Needed| plan
    verify -->|Pass / HITL Approved| reflect[reflect]
    reflect --> record_episode[record_episode]
    record_episode --> END_NODE(((End)))
```

### Key Components
1. **LightweightStateGraph (`graph/workflow.py`)**:
   - Zero-dependency, LangGraph-compatible state compiler.
   - Supports linear edges, conditional routing, and concurrent branch execution (`add_parallel_branches`).
2. **StateCheckpointer (`graph/checkpoint.py`)**:
   - Thread-isolated state snapshot store with automatic serialization.
   - Computes state differentials (`get_diff`) across step transitions.
   - Provides time-travel restoration and replay (`time_travel`).
3. **AgentState (`graph/state.py`)**:
   - Pydantic schema maintaining execution memory, plans, trajectories, verdicts, and parallel branch outputs.
   - Tracks `thread_id`, `checkpoint_id`, `current_node`, and `interrupted` flags.

---

## 3. Human-in-the-Loop (HITL) Interruption Protocol

To prevent unauthorized actions or catastrophic execution errors, workflows can be configured to halt before or after sensitive nodes.

### Configuration Methods
1. **Declarative Pre/Post Interrupts**:
   ```python
   graph = LightweightStateGraph(
       AgentState,
       interrupt_before=["verify", "execute"],
       interrupt_after=["plan"],
   )
   ```
2. **Dynamic In-Node Interrupts**:
   Nodes can dynamically halt execution by returning an interruption signal:
   ```python
   def evaluate_node(state: AgentState):
       if state.risk_score > 0.8:
           return {"__interrupt__": True, "reason": "High risk financial transaction requires human approval"}
       return {"status": "cleared"}
   ```

### Interruption State & Resumption Flow
When an interrupt is encountered:
1. The engine serializes the current state into a `GraphCheckpoint` with metadata `{"interrupted": True}`.
2. The state is tagged with `interrupted = True`, `status = "suspended"`, and `interrupt_node = node_name`.
3. Execution pauses and returns immediately to the caller.
4. An operator reviews the pending interrupt via the Mission Control Dashboard or REST API and issues a resumption decision (`APPROVE` or `REJECT`).
5. On approval, `app.resume(thread_id, resume_patch=...)` restores the checkpoint and seamlessly continues the DAG.

---

## 4. Time-Travel Debugging & State Replay

Every node transition creates an immutable snapshot:
```python
class GraphCheckpoint(BaseModel):
    checkpoint_id: str
    thread_id: str
    node_name: str
    step_index: int
    state_snapshot: Dict[str, Any]
    timestamp: float
    metadata: Dict[str, Any]
```

Operators can inspect the state history of any thread and restore execution back to any prior checkpoint:
```python
workflow.time_travel(
    thread_id="thread-alpha",
    checkpoint_id="cp-9d821",
    state_patch={"goal": "Corrected objective after operator review"},
)
```
The checkpointer creates a new rollback record and restarts the graph from the target node with the patched state.

---

## 5. REST API Reference

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/workflows/run` | Launch a workflow DAG with goal and optional HITL interrupt triggers. |
| `GET` | `/api/workflows/state` | Query execution state and current node for a thread (`?thread_id=...`). |
| `GET` | `/api/workflows/interrupts` | List all suspended workflow threads awaiting human operator decision. |
| `POST` | `/api/workflows/resume` | Approve or reject a suspended workflow thread with optional state overrides. |
| `GET` | `/api/workflows/checkpoints` | List chronological snapshot history for a thread (`?thread_id=...`). |
| `POST` | `/api/workflows/time-travel` | Roll back execution state to a prior snapshot and re-execute. |

---

## 6. Mission Control Dashboard Usage

Navigate to the **Workflow DAG & HITL** tab in Mission Control (`http://localhost:8080`):
1. **DAG Visual Pipeline**: View live node status highlighting (active in cyan, completed in emerald, interrupted in pulsing amber).
2. **HITL Approval Banner**: Whenever an interrupt is triggered, review the reason and click **Approve & Resume DAG** or **Reject & Abort**.
3. **Checkpoint Timeline**: Explore all intermediate state snapshots with one-click **Revert** actions for instant time-travel debugging.
