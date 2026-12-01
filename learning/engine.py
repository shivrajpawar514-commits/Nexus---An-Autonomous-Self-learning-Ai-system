"""Continuous Self-Learning Loop Controller integrating Curriculum & Experience Replay."""

from __future__ import annotations
import time
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from agent.orchestrator import Orchestrator
from agent.reflector import StructuredLesson
from learning.curriculum import AdaptiveCurriculum, CurriculumTask, DomainCompetence
from learning.replay import PrioritizedExperienceReplay, ReplaySample


class LearningCycleMetrics(BaseModel):
    """Telemetry snapshot recorded at the end of a self-learning cycle."""
    cycle_index: int
    timestamp: float = Field(default_factory=time.time)
    tasks_attempted: int = 0
    tasks_passed: int = 0
    success_rate: float = 0.0
    lessons_synthesized: int = 0
    replay_samples_mined: int = 0
    avg_priority_score: float = 0.0
    curriculum_domains: List[str] = Field(default_factory=list)


class SelfLearningEngine:
    """Coordinates closed-loop replay mining, semantic consolidation, and curriculum training."""

    def __init__(
        self,
        orchestrator: Orchestrator,
        curriculum: Optional[AdaptiveCurriculum] = None,
        replay_buffer: Optional[PrioritizedExperienceReplay] = None,
    ):
        self.orchestrator = orchestrator
        self.curriculum = curriculum or AdaptiveCurriculum(episodic_memory=orchestrator.episodic_memory)
        self.replay_buffer = replay_buffer or PrioritizedExperienceReplay(
            episodic_memory=orchestrator.episodic_memory
        )
        self.cycle_history: List[LearningCycleMetrics] = []

    def consolidate_replay_lessons(self, k: int = 3) -> List[ReplaySample]:
        """Samples top prioritized experiences and consolidates high-value insights into semantic memory."""
        samples = self.replay_buffer.sample_prioritized(k=k)
        for sample in samples:
            if sample.category in ("near_miss", "failure_recovery", "golden_demo") and sample.distilled_insight:
                lesson = StructuredLesson(
                    situation=f"Experience Replay ({sample.category}): {sample.goal[:50]}",
                    what_happened=f"Priority={sample.priority_score}, Steps={sample.total_steps}, Passed={sample.passed}",
                    root_cause=sample.category.replace("_", " "),
                    rule=sample.distilled_insight,
                    confidence=min(0.95, max(0.65, sample.priority_score)),
                    trust_weight=0.9 if sample.passed else 0.75,
                )
                self.orchestrator.semantic_memory.add_lesson(lesson)
        return samples

    def run_learning_cycle(
        self,
        curriculum_size: int = 3,
        replay_k: int = 3,
        use_reflection: bool = True,
    ) -> LearningCycleMetrics:
        """Executes a single autonomous self-learning cycle."""
        cycle_idx = len(self.cycle_history) + 1

        # 1. Mine prioritized experience replay samples & consolidate into semantic memory
        mined_samples = self.consolidate_replay_lessons(k=replay_k)
        avg_prio = (
            round(sum(s.priority_score for s in mined_samples) / len(mined_samples), 4)
            if mined_samples
            else 0.0
        )

        # 2. Generate frontier curriculum tasks tuned to competence gaps
        tasks: List[CurriculumTask] = self.curriculum.generate_curriculum(count=curriculum_size)

        # 3. Execute curriculum tasks with memory + reflection enabled
        passed_count = 0
        lessons_added = 0
        domains_seen: List[str] = []

        for task in tasks:
            domains_seen.append(task.domain)
            report = self.orchestrator.run_task(
                goal=task.goal,
                expected_output=task.expected_output,
                use_memory=True,
                use_reflection=use_reflection,
            )
            if report.passed:
                passed_count += 1
            if report.reflection and report.reflection.lessons:
                lessons_added += len(report.reflection.lessons)

        total = len(tasks)
        success_rate = round((passed_count / total) * 100.0, 1) if total > 0 else 0.0

        metrics = LearningCycleMetrics(
            cycle_index=cycle_idx,
            tasks_attempted=total,
            tasks_passed=passed_count,
            success_rate=success_rate,
            lessons_synthesized=lessons_added,
            replay_samples_mined=len(mined_samples),
            avg_priority_score=avg_prio,
            curriculum_domains=list(dict.fromkeys(domains_seen)),
        )
        self.cycle_history.append(metrics)
        return metrics

    def get_status(self) -> Dict[str, Any]:
        """Returns comprehensive telemetry on learning cycles, competence, and replay stats."""
        competence = self.curriculum.evaluate_competence()
        buffer_summary = self.replay_buffer.get_buffer_summary()
        return {
            "total_cycles": len(self.cycle_history),
            "semantic_lessons_count": len(self.orchestrator.semantic_memory.items),
            "replay_buffer": buffer_summary,
            "domain_competence": {k: v.model_dump() for k, v in competence.items()},
            "cycle_history": [c.model_dump() for c in self.cycle_history],
        }
