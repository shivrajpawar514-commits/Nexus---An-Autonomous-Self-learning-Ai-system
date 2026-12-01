"""Unit and integration tests for Prioritized Experience Replay, Adaptive Curriculum, and Self-Learning Engine."""

import json
import pytest
from agent.llm import MockLLM
from agent.orchestrator import Orchestrator
from memory.episodic import EpisodicMemory
from memory.semantic import SemanticMemory
from learning import (
    AdaptiveCurriculum,
    CurriculumTask,
    PrioritizedExperienceReplay,
    ReplaySample,
    SelfLearningEngine,
    LearningCycleMetrics,
)


def _make_episodic(tmp_path) -> EpisodicMemory:
    return EpisodicMemory(db_path=tmp_path / "learning_episodes.db")


class TestPrioritizedExperienceReplay:
    """Tests for surprise scoring, category classification, and golden demo extraction."""

    def test_empty_buffer_behavior(self, tmp_path):
        mem = _make_episodic(tmp_path)
        per = PrioritizedExperienceReplay(episodic_memory=mem)
        assert per.sample_prioritized(k=5) == []
        assert per.extract_golden_demonstrations() == []
        summary = per.get_buffer_summary()
        assert summary["buffer_size"] == 0
        assert summary["avg_priority"] == 0.0

    def test_prioritizes_near_miss_and_failure_above_baseline(self, tmp_path):
        mem = _make_episodic(tmp_path)
        traj = json.dumps([{"step_index": 1, "action_name": "calculator"}])

        # Golden 2-step pass
        mem.record_episode("Calculate 2 + 2", {}, [{"step_index": 1}], passed=True, score=1.0, total_steps=2, total_tokens=100, duration_sec=0.1)
        # Near miss failure
        mem.record_episode("Compute compound interest", {}, [{"step_index": 1}], passed=False, score=0.45, total_steps=4, total_tokens=400, duration_sec=0.3)

        per = PrioritizedExperienceReplay(episodic_memory=mem, target_steps=3.0)
        samples = per.sample_prioritized(k=2)
        assert len(samples) == 2
        assert samples[0].category == "near_miss"
        assert samples[0].priority_score > samples[1].priority_score
        assert samples[1].category == "golden_demo"

    def test_stochastic_sampling_and_golden_demos(self, tmp_path):
        mem = _make_episodic(tmp_path)
        mem.record_episode("Calculate hypotenuse sqrt(21^2 + 28^2)", {}, [{"step_index": 1}], passed=True, score=1.0, total_steps=2, total_tokens=120, duration_sec=0.1)
        mem.record_episode("Calculate 15% tip on $120", {}, [{"step_index": 1}], passed=True, score=0.95, total_steps=2, total_tokens=110, duration_sec=0.1)
        mem.record_episode("Failed geometry check", {}, [{"step_index": 1}], passed=False, score=0.1, total_steps=5, total_tokens=300, duration_sec=0.2)

        per = PrioritizedExperienceReplay(episodic_memory=mem)
        sampled = per.sample_prioritized(k=2, stochastic=True, seed=42)
        assert len(sampled) == 2

        golden = per.extract_golden_demonstrations(limit=5)
        assert len(golden) == 2
        assert all(g.passed and g.score >= 0.85 for g in golden)

        summary = per.get_buffer_summary()
        assert summary["buffer_size"] == 3
        assert summary["avg_priority"] > 0.0
        assert "golden_demo" in summary["categories"]


class TestAdaptiveCurriculum:
    """Tests for domain classification, competence estimation, and ZPD frontier targeting."""

    def test_classify_domain_heuristics(self):
        assert AdaptiveCurriculum.classify_domain("Calculate the sum of primes") == "algorithms"
        assert AdaptiveCurriculum.classify_domain("Find median of dataset") == "statistics"
        assert AdaptiveCurriculum.classify_domain("Calculate hypotenuse of triangle") == "geometry"
        assert AdaptiveCurriculum.classify_domain("Compute compound interest annual rate") == "finance"
        assert AdaptiveCurriculum.classify_domain("Compute 15% tip on bill") == "finance"
        assert AdaptiveCurriculum.classify_domain("Calculate product 45 * 18 minus 110") == "arithmetic"

    def test_competence_and_zpd_prioritization(self, tmp_path):
        mem = _make_episodic(tmp_path)
        # Overtrain arithmetic with 100% passes so unexplored domains get higher ZPD/exploration priority
        for i in range(6):
            mem.record_episode(
                f"Calculate product {i} * 10",
                {},
                [{"step_index": 1}],
                passed=True,
                score=1.0,
                total_steps=2,
                total_tokens=90,
                duration_sec=0.1,
            )

        curriculum = AdaptiveCurriculum(episodic_memory=mem)
        profile = curriculum.evaluate_competence()
        assert profile["arithmetic"].attempts == 6
        assert profile["arithmetic"].successes == 6
        assert profile["statistics"].attempts == 0
        # Weak/unexplored frontier should outrank mastered arithmetic
        assert profile["statistics"].zpd_priority > profile["arithmetic"].zpd_priority

        tasks = curriculum.generate_curriculum(count=4)
        assert len(tasks) == 4
        assert all(isinstance(t, CurriculumTask) for t in tasks)
        # Arithmetic shouldn't dominate top slot when other domains remain unexplored
        assert tasks[0].domain != "arithmetic"


class TestSelfLearningEngine:
    """Integration tests closing replay mining, reflection, and curriculum execution."""

    def test_end_to_end_learning_cycle(self, tmp_path):
        mem = _make_episodic(tmp_path)
        sem = SemanticMemory()
        orch = Orchestrator(
            llm=MockLLM(),
            episodic_memory=mem,
            semantic_memory=sem,
        )
        # Seed one failure trace to verify replay consolidation triggers
        mem.record_episode(
            "Seed boundary failure for variance",
            {},
            [{"step_index": 1}],
            passed=False,
            score=0.45,
            total_steps=4,
            total_tokens=200,
            duration_sec=0.2,
        )

        engine = SelfLearningEngine(orchestrator=orch)
        metrics = engine.run_learning_cycle(curriculum_size=3, replay_k=2, use_reflection=True)

        assert isinstance(metrics, LearningCycleMetrics)
        assert metrics.cycle_index == 1
        assert metrics.tasks_attempted == 3
        assert metrics.tasks_passed >= 2
        assert metrics.replay_samples_mined >= 1
        assert metrics.lessons_synthesized >= 1
        assert len(sem.items) >= 2

        status = engine.get_status()
        assert status["total_cycles"] == 1
        assert status["semantic_lessons_count"] == len(sem.items)
        assert status["replay_buffer"]["buffer_size"] >= 4
        assert len(status["cycle_history"]) == 1
