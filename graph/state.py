"""State definitions for the Agent LangGraph Workflow."""

from __future__ import annotations
import uuid
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from agent.planner import Plan
from agent.executor import ExecutionResult, ReActStep
from agent.verifier import Verdict
from agent.reflector import ReflectionResult


class AgentState(BaseModel):
    goal: str
    expected_output: Optional[Any] = None
    use_memory: bool = True
    use_reflection: bool = True
    
    # Thread & Checkpoint tracking
    thread_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:12])
    checkpoint_id: Optional[str] = None
    current_node: Optional[str] = None

    # Human-in-the-Loop (HITL) Interruption
    interrupted: bool = False
    interrupt_node: Optional[str] = None
    interrupt_reason: Optional[str] = None
    interrupt_data: Dict[str, Any] = Field(default_factory=dict)
    
    # Memory and retrieval state
    retrieved_lessons: List[str] = Field(default_factory=list)
    retrieved_skills: List[str] = Field(default_factory=list)
    
    # Execution and verification state
    plan: Optional[Plan] = None
    execution: Optional[ExecutionResult] = None
    verdict: Optional[Verdict] = None
    reflection: Optional[ReflectionResult] = None
    
    # Parallel fan-out results
    parallel_results: Dict[str, Any] = Field(default_factory=dict)

    # Loop tracking
    iteration: int = 0
    max_retries: int = 2
    status: str = "pending"  # pending, executing, verified, failed, completed, suspended
    error: Optional[str] = None

