"""Prioritized Experience Replay (PER) and Trajectory Distillation Engine."""

from __future__ import annotations
import ast
import json
import math
import random
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from memory.episodic import EpisodicMemory, EpisodeRecord


class ReplaySample(BaseModel):
    """A prioritized experience trace extracted from episodic memory."""
    episode_id: Optional[int] = None
    goal: str
    passed: bool
    score: float
    total_steps: int
    total_tokens: int
    priority_score: float = Field(ge=0.0)
    surprise_factor: float = 0.0
    category: str = "baseline"  # golden_demo, near_miss, failure_recovery, baseline
    distilled_insight: str = ""
    trajectory: List[Dict[str, Any]] = Field(default_factory=list)


class PrioritizedExperienceReplay:
    """Mines execution traces using surprise-based prioritization for self-learning."""

    def __init__(
        self,
        episodic_memory: Optional[EpisodicMemory] = None,
        alpha: float = 0.7,
        epsilon: float = 0.05,
        target_steps: float = 3.0,
    ):
        self.episodic_memory = episodic_memory or EpisodicMemory()
        self.alpha = alpha
        self.epsilon = epsilon
        self.target_steps = target_steps

    def score_episode(self, ep: EpisodeRecord) -> ReplaySample:
        """Computes PER priority score and categorizes learning value."""
        try:
            raw_traj = json.loads(ep.trajectory_json) if ep.trajectory_json else []
            if not isinstance(raw_traj, list):
                raw_traj = []
        except Exception:
            raw_traj = []

        traj: List[Dict[str, Any]] = []
        for item in raw_traj:
            if isinstance(item, dict):
                traj.append(item)
            elif isinstance(item, str):
                try:
                    parsed = ast.literal_eval(item)
                    traj.append(parsed if isinstance(parsed, dict) else {"raw": item})
                except Exception:
                    traj.append({"raw": item})
            else:
                traj.append({"raw": str(item)})

        # Surprise factor combines outcome error with step/efficiency surprise
        outcome_error = abs(1.0 - float(ep.score))
        step_ratio = abs(ep.total_steps - self.target_steps) / max(self.target_steps, 1.0)
        surprise = round(outcome_error * 0.65 + min(step_ratio, 1.5) * 0.35, 4)

        # Categorize trace
        if ep.passed and ep.total_steps <= int(self.target_steps) and ep.score >= 0.9:
            category = "golden_demo"
            insight = f"Optimal {ep.total_steps}-step solution pattern for '{ep.goal[:50]}'"
            base_bonus = 0.35
        elif not ep.passed and ep.score >= 0.4:
            category = "near_miss"
            insight = f"Near-miss failure (score={ep.score:.2f}); refine final verification/boundary checks"
            base_bonus = 0.55
        elif ep.passed and ep.total_steps > int(self.target_steps):
            category = "failure_recovery"
            insight = f"Multi-step recovery succeeded in {ep.total_steps} steps; candidate for skill compression"
            base_bonus = 0.45
        elif not ep.passed:
            category = "failure_recovery"
            insight = f"Execution failure on '{ep.goal[:50]}'; analyze early tool-selection divergence"
            base_bonus = 0.50
        else:
            category = "baseline"
            insight = f"Standard completed trace (steps={ep.total_steps}, score={ep.score:.2f})"
            base_bonus = 0.15

        raw_priority = surprise + base_bonus + self.epsilon
        priority_score = round(math.pow(max(raw_priority, self.epsilon), self.alpha), 4)

        return ReplaySample(
            episode_id=ep.id,
            goal=ep.goal,
            passed=ep.passed,
            score=ep.score,
            total_steps=ep.total_steps,
            total_tokens=ep.total_tokens,
            priority_score=priority_score,
            surprise_factor=surprise,
            category=category,
            distilled_insight=insight,
            trajectory=traj,
        )

    def sample_prioritized(
        self,
        k: int = 5,
        history_limit: int = 50,
        stochastic: bool = False,
        seed: Optional[int] = None,
    ) -> List[ReplaySample]:
        """Returns top-k high-value episodes ranked by priority score or stochastic PER sampling."""
        episodes = self.episodic_memory.get_recent_episodes(limit=history_limit)
        if not episodes:
            return []

        scored = [self.score_episode(ep) for ep in episodes]
        if not stochastic or len(scored) <= k:
            scored.sort(key=lambda s: s.priority_score, reverse=True)
            return scored[:k]

        rng = random.Random(seed)
        remaining = list(scored)
        selected: List[ReplaySample] = []
        for _ in range(min(k, len(remaining))):
            weights = [s.priority_score for s in remaining]
            total_w = sum(weights)
            if total_w <= 0:
                chosen = remaining.pop(0)
            else:
                pick = rng.choices(remaining, weights=weights, k=1)[0]
                remaining.remove(pick)
                chosen = pick
            selected.append(chosen)

        selected.sort(key=lambda s: s.priority_score, reverse=True)
        return selected

    def extract_golden_demonstrations(self, limit: int = 5, history_limit: int = 50) -> List[ReplaySample]:
        """Extracts concise, high-scoring successful demonstrations for few-shot conditioning."""
        episodes = self.episodic_memory.get_recent_episodes(limit=history_limit)
        demos = [
            self.score_episode(ep)
            for ep in episodes
            if ep.passed and ep.score >= 0.85
        ]
        demos.sort(key=lambda s: (s.score, -s.total_steps, s.priority_score), reverse=True)
        return demos[:limit]

    def get_buffer_summary(self, history_limit: int = 50) -> Dict[str, Any]:
        """Summarizes distribution of replay categories and average surprise across recent episodes."""
        episodes = self.episodic_memory.get_recent_episodes(limit=history_limit)
        if not episodes:
            return {
                "buffer_size": 0,
                "avg_priority": 0.0,
                "avg_surprise": 0.0,
                "categories": {},
            }

        samples = [self.score_episode(ep) for ep in episodes]
        cat_counts: Dict[str, int] = {}
        for s in samples:
            cat_counts[s.category] = cat_counts.get(s.category, 0) + 1

        return {
            "buffer_size": len(samples),
            "avg_priority": round(sum(s.priority_score for s in samples) / len(samples), 4),
            "avg_surprise": round(sum(s.surprise_factor for s in samples) / len(samples), 4),
            "categories": cat_counts,
        }
