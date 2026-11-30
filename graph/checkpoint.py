"""Stateful Graph Checkpointer and Time-Travel Replay Engine for Autonomous Agent Workflows."""

from __future__ import annotations
import copy
import json
import threading
import time
import uuid
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class GraphCheckpoint(BaseModel):
    """Immutable snapshot of workflow state at a specific node transition."""
    checkpoint_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:12])
    thread_id: str
    node_name: str
    step_index: int = 0
    state_snapshot: Dict[str, Any] = Field(default_factory=dict)
    timestamp: float = Field(default_factory=time.time)
    metadata: Dict[str, Any] = Field(default_factory=dict)

    def get_diff(self, prior_checkpoint: Optional[GraphCheckpoint]) -> Dict[str, Any]:
        """Calculates state differential against a prior checkpoint."""
        if not prior_checkpoint:
            return {"added": list(self.state_snapshot.keys()), "modified": {}, "removed": []}

        diff: Dict[str, Any] = {"added": [], "modified": {}, "removed": []}
        curr = self.state_snapshot
        prev = prior_checkpoint.state_snapshot

        for k, v in curr.items():
            if k not in prev:
                diff["added"].append(k)
            elif prev[k] != v:
                diff["modified"][k] = {"from": prev[k], "to": v}

        for k in prev:
            if k not in curr:
                diff["removed"].append(k)

        return diff


class StateCheckpointer:
    """Thread-safe state checkpointer supporting thread isolation and time-travel replay."""

    def __init__(self):
        self._threads: Dict[str, List[GraphCheckpoint]] = {}
        self._lock = threading.RLock()

    def save(
        self,
        thread_id: str,
        node_name: str,
        state: Any,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> GraphCheckpoint:
        """Serializes and saves a new checkpoint for the given thread."""
        with self._lock:
            if thread_id not in self._threads:
                self._threads[thread_id] = []

            # Serialize state to dictionary
            if hasattr(state, "model_dump"):
                state_dict = state.model_dump()
            elif isinstance(state, dict):
                state_dict = copy.deepcopy(state)
            else:
                state_dict = {"raw_state": str(state)}

            # Sanitize non-serializable objects
            safe_snapshot = json.loads(json.dumps(state_dict, default=str))

            step_index = len(self._threads[thread_id])
            checkpoint = GraphCheckpoint(
                thread_id=thread_id,
                node_name=node_name,
                step_index=step_index,
                state_snapshot=safe_snapshot,
                timestamp=time.time(),
                metadata=metadata or {},
            )
            self._threads[thread_id].append(checkpoint)
            return checkpoint

    def get(self, thread_id: str, checkpoint_id: str) -> Optional[GraphCheckpoint]:
        """Retrieves a specific checkpoint by ID."""
        with self._lock:
            history = self._threads.get(thread_id, [])
            for cp in history:
                if cp.checkpoint_id == checkpoint_id:
                    return cp
            return None

    def get_latest(self, thread_id: str) -> Optional[GraphCheckpoint]:
        """Retrieves the most recent checkpoint for a thread."""
        with self._lock:
            history = self._threads.get(thread_id, [])
            return history[-1] if history else None

    def list_history(self, thread_id: str) -> List[GraphCheckpoint]:
        """Lists all recorded checkpoints for a thread in chronological order."""
        with self._lock:
            return list(self._threads.get(thread_id, []))

    def time_travel(
        self,
        thread_id: str,
        checkpoint_id: str,
        state_patch: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Restores workflow state to a prior checkpoint and applies optional state modifications."""
        with self._lock:
            target_cp = self.get(thread_id, checkpoint_id)
            if not target_cp:
                raise ValueError(f"Checkpoint '{checkpoint_id}' not found in thread '{thread_id}'")

            restored_state = copy.deepcopy(target_cp.state_snapshot)
            if state_patch:
                restored_state.update(state_patch)

            # Record a time-travel recovery checkpoint
            step_index = len(self._threads[thread_id])
            revert_cp = GraphCheckpoint(
                thread_id=thread_id,
                node_name=f"time_travel_from_{target_cp.node_name}",
                step_index=step_index,
                state_snapshot=restored_state,
                timestamp=time.time(),
                metadata={
                    "reverted_from_checkpoint_id": checkpoint_id,
                    "target_node": target_cp.node_name,
                    "applied_patch_keys": list(state_patch.keys()) if state_patch else [],
                },
            )
            self._threads[thread_id].append(revert_cp)
            return restored_state

    def clear(self, thread_id: Optional[str] = None):
        """Clears checkpoints for a thread or all threads."""
        with self._lock:
            if thread_id:
                self._threads.pop(thread_id, None)
            else:
                self._threads.clear()
