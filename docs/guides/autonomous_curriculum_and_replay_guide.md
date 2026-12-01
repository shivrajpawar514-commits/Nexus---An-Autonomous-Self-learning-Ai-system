# Autonomous Curriculum Generation & Prioritized Experience Replay Guide

## 1. Overview
The **Self-Learning Engine** (`learning/`) closes the autonomous improvement loop in Nexus by combining **Prioritized Experience Replay (PER)** with an **Adaptive Zone of Proximal Development (ZPD) Curriculum**. Rather than evaluating static benchmarks blindly, Nexus actively mines high-surprise historical traces and targets practice at the boundary of its current domain competence.

---

## 2. Closed-Loop Architecture

```mermaid
flowchart LR
    EM[("Episodic Memory\n(episodes.db)")] --> PER["Prioritized Experience Replay\n(learning/replay.py)"]
    EM --> CURR["Adaptive ZPD Curriculum\n(learning/curriculum.py)"]
    PER -->|"Distilled Insights"| SM[("Semantic Memory\nLessons")]
    CURR -->|"Frontier Tasks"| ORCH["Orchestrator & ReAct Loop"]
    SM -->|"Retrieval Context"| ORCH
    ORCH -->|"New Traces + Reflection"| EM
```

---

## 3. Prioritized Experience Replay (`learning/replay.py`)

### Surprise & Priority Scoring
Each episode record $e$ with verification score $s \in [0, 1]$ and execution steps $k$ is evaluated against target step efficiency $k^*$:

$$\text{Surprise}(e) = 0.65 \cdot |1 - s| + 0.35 \cdot \min\left(\frac{|k - k^*|}{\max(k^*, 1)}, 1.5\right)$$

$$\text{Priority}(e) = \left(\text{Surprise}(e) + \text{CategoryBonus}(e) + \epsilon\right)^{\alpha}$$

### Experience Categories
- **`golden_demo`** (`score >= 0.9`, `steps <= target`): Concise optimal runs extracted for few-shot conditioning.
- **`near_miss`** (`not passed`, `score >= 0.4`): Near-boundary failures where final verification or edge handling diverged (highest bonus: `0.55`).
- **`failure_recovery`**: Multi-step recoveries or early divergences mined for guardrail synthesis.
- **`baseline`**: Standard nominal trajectories.

---

## 4. Adaptive ZPD Curriculum (`learning/curriculum.py`)

### Competence & Frontier Priority
For each reasoning domain $d$ (`finance`, `geometry`, `statistics`, `algorithms`, `arithmetic`), competence is estimated using Laplace smoothing over historical attempts $n_d$ and passes $p_d$:

$$\hat{c}_d = \frac{p_d + 1}{n_d + 2}$$

The **ZPD Priority** balances targeting the optimal difficulty boundary ($c^* = 0.65$) with an Upper Confidence Bound (UCB) exploration term over total attempts $N$:

$$\text{ZPD}(d) = \left(1 - |\hat{c}_d - c^*|\right) + \lambda \sqrt{\frac{\ln(N + 1)}{n_d + 1}}$$

Under-explored or near-boundary domains automatically float to the top of generated curricula, preventing over-fitting on already mastered arithmetic tasks.

---

## 5. REST API Reference

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/learning/status` | Returns cycle history count, semantic lessons total, replay buffer stats, and per-domain competence metrics. |
| `GET` | `/api/learning/curriculum?count=4` | Generates top-$N$ ZPD frontier practice tasks across weak or unexplored domains. |
| `GET` | `/api/learning/replay?k=5` | Returns top prioritized replay samples and distilled golden demonstrations. |
| `POST` | `/api/learning/cycle` | Executes one complete self-learning cycle (`curriculum_size`, `replay_k`, `use_reflection`). |

---

## 6. Mission Control Dashboard Usage
1. Open the **Learning & Replay** tab in Mission Control (`http://localhost:8080`).
2. Inspect **Domain Competence & ZPD Priority** bars to identify weak reasoning areas.
3. Click **Load Task** on any frontier recommendation to test it directly in the Live Console, or click **Run Adaptive Learning Cycle** to run an automated closed-loop replay consolidation and training round.
4. Check the **Diagnostics Probes** tab to verify the `learning_engine` subsystem probe reports `HEALTHY`.
