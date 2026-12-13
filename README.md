# agent-eval-skills

**Quality engineering for LLM agents and Agent Skills** — from a 15-minute check on a solo skill to
continuous evaluation in production.

Most agent evaluations run a handful of prompts, report a single pass rate, and trust an LLM judge because it
looks consistent. That catches gross bugs and hides subtle regressions. These skills apply the three pillars
quality engineering uses for noisy processes:

- **DOE (Design of Experiments):** cases as blocks, paired differences with confidence intervals, separate miss
  and false-alarm rates, factorial designs, and ablation.
- **MSA (Measurement System Analysis):** blind human agreement (Cohen's kappa) before trusting an LLM judge.
- **SPC (Statistical Process Control):** privacy-first Hooks + OpenTelemetry in production, control charts to
  separate normal noise from real drift, and stratified sampling back into fresh eval sets.

## Why bother? Three traps measured in real data

From the empirical study behind this repo (7,800 activation runs over 102 real requests; 108 graded executions):

| Common habit | What actually happened | What these skills do instead |
|---|---|---|
| Tracking one combined **pass rate** | A rewritten description raised sensitivity from **20% → 77%** and false alarms from **2% → 35%**, while pass rate stayed flat at **70%** | Measure **sensitivity** and **false alarm** separately, and re-test neighbouring skills |
| Trusting a **consistent LLM judge** | The judge graded 60 pairs identically twice (**κ = 1.00** repeatability), yet agreed with a human at **κ = 0.41** | Calibrate the judge blindly against a human reference before using it in a gate |
| Running **more replicas** on a few prompts | **79%** of case × config cells gave the exact same answer across all 10 replicas (pseudoreplication) | Buy precision with **more cases**, pair inside each case, and keep replicas small (~3) |

## How the two skills close the loop

```mermaid
flowchart LR
    subgraph Offline["1. Offline & Pre-Release · agent-eval (DOE + MSA)"]
        direction TB
        A["Measure current baseline"] --> B["Run experiment<br/>Activation · Comparison · Ablation"]
        B --> C["Grade & calibrate judge<br/>Code regex + blind LLM judge + human κ"]
        C --> D["Release gate<br/>Approve · Reject · Not decided"]
    end

    subgraph Prod["2. Live Production · agent-eval-continuous (SPC)"]
        direction TB
        E["Instrument runtime<br/>Hooks / OpenTelemetry (no PII)"] --> F["Monitor control charts<br/>p-chart / Laney limits per skill, model, tenant"]
        F --> G["Stratified sample & redact<br/>Random baseline + failures/escalations"]
    end

    D -->|"Ship to production"| E
    G -->|"Fresh cases.csv"| A
```

| Skill | Pillar | Use it when |
|---|---|---|
| [`agent-eval`](skills/agent-eval/SKILL.md) | **DOE + MSA** (offline) | Testing if a skill activates when it should (and only then), comparing prompt/skill/model versions, running ablation after model upgrades, calibrating an LLM judge, or sizing an eval set |
| [`agent-eval-continuous`](skills/agent-eval-continuous/SKILL.md) | **SPC + Loop** (production) | Wiring privacy-first Hooks or OpenTelemetry in production, separating real drift from daily noise, sampling production turns into fresh `cases.csv` without selection bias, or governing multi-tenant custom skills |

## Start at your size

You do not need an enterprise pipeline to get value. Rigor scales with what an undetected error costs:

| Stage | Typical use case | Start here | Infrastructure needed |
|---|---|---|---|
| **Small (Level 1)** | Solo dev or internal advisory skill | `agent-eval` Level 1: one-screen plan, ~20 cases (half needed, half near-misses), 3 replicas | Just your coding agent + `uv` (15 min) |
| **Medium (Level 2)** | Shared team catalog or agents that draft external actions | `agent-eval` Level 2 (train/val/test split, paired CI, judge κ check) + local/team hook telemetry | Existing CLI or API key + `uv` |
| **Production (Level 3)** | Customer-facing or multi-tenant agent (e.g. support, commerce) | `agent-eval` Level 3 (concurrent baseline, 3-outcome gate, pass^k, 2 raters) + `agent-eval-continuous` (OTel, SPC drift, publish collision gate) | Any OpenTelemetry backend (Grafana, Datadog, Phoenix, Langfuse, ClickHouse) or JSONL export |

## Which path do I need right now?

```mermaid
flowchart TD
    Q{"What are you trying to solve?"}
    Q -->|"Skill doesn't fire, or fires too often"| A["agent-eval · Activation<br/>references/activation.md"]
    Q -->|"Did my change or new model help?"| B["agent-eval · Comparison & Ablation<br/>references/comparison.md"]
    Q -->|"Can I trust my LLM-as-a-judge?"| C["agent-eval · Judge Calibration<br/>references/judge.md"]
    Q -->|"Agent is live — is quality drifting?"| D["agent-eval-continuous · Hooks, OTel & SPC<br/>references/monitoring.md"]
    Q -->|"Customers add custom skills to our catalog"| E["agent-eval-continuous · Multi-tenant Gates<br/>references/multi-tenant.md"]
```

## Install

Both skills ship inside a single plugin (`agent-eval`) following the open [Agent Skills](https://agentskills.io)
format.

### Claude Code

```bash
claude plugin marketplace add victorolvr/agent-eval-skills
claude plugin install agent-eval@agent-eval-skills
```

On Claude Code 2.1.292 or later, one command does both:
`claude plugin install agent-eval --marketplace victorolvr/agent-eval-skills`. Inside a session, the same
commands start with `/plugin`. The skills load as `/agent-eval:agent-eval` and `/agent-eval:agent-eval-continuous`.

### OpenAI Codex

```bash
codex plugin marketplace add victorolvr/agent-eval-skills
```

Then run `/plugins` in Codex CLI, open the Agent Eval Skills marketplace, install `agent-eval`, and start a new
session.

### Google Antigravity

```bash
agy plugin install https://github.com/victorolvr/agent-eval-skills
```

Or, from a clone, `agy plugin install ./agent-eval-skills`. In an open session, run `/skills reload`.

### Skill folders only (no plugin)

Copy or symlink `skills/agent-eval/` and `skills/agent-eval-continuous/` into your tool's skills directory:
`~/.claude/skills/` (Claude Code), `~/.agents/skills/` (Codex), or `~/.gemini/config/skills/` (Antigravity).

## Running the scripts (harness- and provider-agnostic)

All analysis, sampling, and grading scripts run with [uv](https://docs.astral.sh/uv/) (inline dependencies, no
virtualenv setup needed) and communicate through plain CSV/JSONL files:

```bash
# Offline evaluation (agent-eval)
uv run skills/agent-eval/scripts/power_sim.py --help
uv run skills/agent-eval/scripts/analyze_activation.py --help
uv run skills/agent-eval/scripts/analyze_comparison.py --help
uv run skills/agent-eval/scripts/judge_agreement.py --help

# Grade with any judge provider (enables cross-family judging and CI without Claude Code CLI)
uv run skills/agent-eval/scripts/grade.py --outputs outputs.jsonl --assertions assertions.csv --out grades.csv \
  --judge-backend openai --judge-model gpt-4.1-mini          # also: claude-cli, anthropic, gemini, cmd

# Production continuous eval (agent-eval-continuous)
uv run skills/agent-eval-continuous/scripts/analyze_drift.py skills/agent-eval-continuous/assets/examples/telemetry.csv \
  --target-skill order-status --group-by tenant_id
uv run skills/agent-eval-continuous/scripts/sample_for_eval.py skills/agent-eval-continuous/assets/examples/turns.jsonl \
  --out /tmp/fresh_cases.csv --n 6
```

- The bundled activation/comparison runners drive Claude Code; for any other harness (Codex, Antigravity,
  custom SDK/API agents), write a thin runner to the CSV/JSONL contract in
  [`skills/agent-eval/references/runners.md`](skills/agent-eval/references/runners.md).
- `glmm.R` is optional and requires R with `lme4`.

## Where it comes from

The offline protocol and empirical numbers come from an undergraduate thesis in Production Engineering at
UFMG (2026): *Avaliação experimental de skills de agentes de inteligência artificial: planejamento de
experimentos aplicado ao padrão Agent Skills em uma plataforma corporativa*, by Victor Oliveira Gonçalves. Two
experiments on a corporate agent platform (7,800 activation runs over 102 real requests in a 2^3 factorial; 108
graded executions with and without a skill, with the LLM judge's agreement measured against a person) showed
where the industry's evaluation protocol misleads, and produced a protocol graded by the cost of an undetected
error. The continuous production skill extends that framework with Statistical Process Control (SPC) and
privacy-first OpenTelemetry patterns inspired by enterprise skill platforms.

## Releases

Versions are tagged `vX.Y.Z` on the repository's Releases page, with history in [`CHANGELOG.md`](CHANGELOG.md).
Pushing to `main` releases automatically on `feat:` or `fix:` commits
([Conventional Commits](https://www.conventionalcommits.org)): `fix:` bumps patch and `feat:` bumps minor,
syncing both plugin manifests and both skills' frontmatter versions.

## License

Apache License 2.0. See [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE).

## Status

Draft. Level 2 of `agent-eval` reproduces the source study's measured design; Levels 1 and 3 and the
`agent-eval-continuous` defaults were not empirically calibrated as a whole — treat their sizes and thresholds
as starting points and size critical decisions with your own pilot data.
