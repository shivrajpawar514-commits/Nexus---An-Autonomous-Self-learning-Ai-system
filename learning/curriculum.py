"""Adaptive ZPD Curriculum Generator and Frontier Task Selector."""

from __future__ import annotations
import math
import uuid
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from memory.episodic import EpisodicMemory, EpisodeRecord


class DomainCompetence(BaseModel):
    """Tracks competence metrics for a single reasoning domain."""
    domain: str
    attempts: int = 0
    successes: int = 0
    avg_steps: float = 0.0
    competence_score: float = 0.5
    zpd_priority: float = 0.5


class CurriculumTask(BaseModel):
    """Structured task generated or selected along the competence frontier."""
    task_id: str = Field(default_factory=lambda: f"curr-{str(uuid.uuid4())[:8]}")
    goal: str
    domain: str
    difficulty: str = "MEDIUM"  # EASY, MEDIUM, HARD, FRONTIER
    zpd_score: float = 0.5
    rationale: str = ""
    expected_output: Optional[Any] = None


# Domain keyword heuristics (ordered from specific domains to general arithmetic fallback)
DOMAIN_KEYWORDS: Dict[str, List[str]] = {
    "finance": ["compound interest", "annual rate", "portfolio", "return", "tip"],
    "geometry": ["triangle", "hypotenuse", "sphere", "volume", "cube", "surface area", "radius"],
    "statistics": ["median", "variance", "standard deviation", "mean", "average", "dataset", "distribution"],
    "algorithms": ["prime", "sort", "search", "fibonacci", "factorial", "python", "recursion"],
    "arithmetic": ["sum", "product", "percent", "minus", "divide", "power", "calculate", "square root"],
}

FRONTIER_TEMPLATES: Dict[str, List[Dict[str, Any]]] = {
    "arithmetic": [
        {
            "goal": "Use calculator to evaluate (125 * 4) + (360 / 9) - 18.",
            "difficulty": "MEDIUM",
            "expected_output": 522.0,
        },
        {
            "goal": "Use calculator to compute 18 percent of 450 plus sqrt(144).",
            "difficulty": "HARD",
            "expected_output": 93.0,
        },
    ],
    "statistics": [
        {
            "goal": "Use Python to calculate the mean and sum of [10, 20, 30].",
            "difficulty": "MEDIUM",
            "expected_output": 60,
        },
        {
            "goal": "Find the median value of the dataset: [12, 5, 22, 30, 7, 9, 18].",
            "difficulty": "HARD",
            "expected_output": 12.0,
        },
    ],
    "geometry": [
        {
            "goal": "Calculate the hypotenuse of a right triangle with legs 21 and 28: sqrt(21^2 + 28^2).",
            "difficulty": "MEDIUM",
            "expected_output": 35.0,
        },
        {
            "goal": "Calculate the surface area of a cube with edge length 6: 6 * 6^2.",
            "difficulty": "HARD",
            "expected_output": 216.0,
        },
    ],
    "algorithms": [
        {
            "goal": "Calculate the sum of all prime numbers between 1 and 20 using Python.",
            "difficulty": "MEDIUM",
            "expected_output": 77.0,
        },
        {
            "goal": "Use Python to compute the sum of [10, 20, 30] and verify integer output.",
            "difficulty": "FRONTIER",
            "expected_output": 60,
        },
    ],
    "finance": [
        {
            "goal": "Calculate the compound interest on $1000 at 5% annual rate compounded once for 3 years: 1000 * (1 + 0.05)^3.",
            "difficulty": "HARD",
            "expected_output": 1157.625,
        },
        {
            "goal": "Compute 15% tip on a $120.00 restaurant bill.",
            "difficulty": "EASY",
            "expected_output": 18.0,
        },
    ],
}


class AdaptiveCurriculum:
    """Computes domain competence and targets Zone of Proximal Development (ZPD) frontier tasks."""

    def __init__(
        self,
        episodic_memory: Optional[EpisodicMemory] = None,
        zpd_target_success: float = 0.65,
        exploration_coeff: float = 0.35,
    ):
        self.episodic_memory = episodic_memory or EpisodicMemory()
        self.zpd_target_success = zpd_target_success
        self.exploration_coeff = exploration_coeff

    @staticmethod
    def classify_domain(goal: str) -> str:
        """Maps a task goal to a canonical reasoning domain."""
        g_lower = goal.lower()
        for domain, keywords in DOMAIN_KEYWORDS.items():
            if any(kw in g_lower for kw in keywords):
                return domain
        return "arithmetic"

    def evaluate_competence(self, history_limit: int = 100) -> Dict[str, DomainCompetence]:
        """Builds a per-domain competence profile from historical episodic records."""
        episodes = self.episodic_memory.get_recent_episodes(limit=history_limit)
        stats: Dict[str, Dict[str, Any]] = {
            domain: {"attempts": 0, "successes": 0, "total_steps": 0}
            for domain in FRONTIER_TEMPLATES
        }

        for ep in episodes:
            domain = self.classify_domain(ep.goal)
            if domain not in stats:
                stats[domain] = {"attempts": 0, "successes": 0, "total_steps": 0}
            stats[domain]["attempts"] += 1
            stats[domain]["successes"] += 1 if ep.passed else 0
            stats[domain]["total_steps"] += ep.total_steps

        total_attempts = max(1, sum(d["attempts"] for d in stats.values()))
        profile: Dict[str, DomainCompetence] = {}

        for domain, s in stats.items():
            attempts = s["attempts"]
            successes = s["successes"]
            # Laplace-smoothed competence estimate
            competence = round((successes + 1.0) / (attempts + 2.0), 4)
            avg_steps = round(s["total_steps"] / attempts, 2) if attempts > 0 else 0.0

            # ZPD score peaks near target success rate + UCB exploration bonus
            zpd_fit = 1.0 - abs(competence - self.zpd_target_success)
            exploration = self.exploration_coeff * math.sqrt(math.log(total_attempts + 1.0) / (attempts + 1.0))
            zpd_priority = round(max(0.05, zpd_fit + exploration), 4)

            profile[domain] = DomainCompetence(
                domain=domain,
                attempts=attempts,
                successes=successes,
                avg_steps=avg_steps,
                competence_score=competence,
                zpd_priority=zpd_priority,
            )

        return profile

    def generate_curriculum(self, count: int = 4, history_limit: int = 100) -> List[CurriculumTask]:
        """Selects and synthesizes high-value practice tasks along the agent's competence frontier."""
        profile = self.evaluate_competence(history_limit=history_limit)
        ranked_domains = sorted(profile.values(), key=lambda c: c.zpd_priority, reverse=True)

        tasks: List[CurriculumTask] = []
        idx = 0
        while len(tasks) < count and ranked_domains:
            comp = ranked_domains[idx % len(ranked_domains)]
            templates = FRONTIER_TEMPLATES.get(comp.domain, FRONTIER_TEMPLATES["arithmetic"])
            template_idx = (idx // len(ranked_domains)) % len(templates)
            tmpl = templates[template_idx]

            rationale = (
                f"Domain '{comp.domain}' ZPD priority={comp.zpd_priority:.2f} "
                f"(competence={comp.competence_score * 100:.0f}%, attempts={comp.attempts})"
            )

            tasks.append(
                CurriculumTask(
                    goal=tmpl["goal"],
                    domain=comp.domain,
                    difficulty=tmpl["difficulty"],
                    zpd_score=comp.zpd_priority,
                    rationale=rationale,
                    expected_output=tmpl.get("expected_output"),
                )
            )
            idx += 1

        return tasks
