---
name: agent-eval-continuous
description: >-
  Instrument live LLM agents and Agent Skills in production with hooks and OpenTelemetry, monitor quality
  over time with Statistical Process Control (SPC), turn production traces into fresh evaluation sets without
  selection bias, and govern multi-tenant catalogs where customers add custom skills. Closes the loop between
  production observability and offline experiments (`agent-eval`). Use whenever the user wants to track skill
  usage in production, wire hooks or OpenTelemetry for an agent, detect drift or silent model regressions,
  build a continuous evaluation pipeline, sample production conversations into eval cases, or let customers
  publish custom skills safely (also "eval contínuo", "observabilidade de skills", "monitorar agente em
  produção", "hooks e opentelemetry", "skills personalizadas por cliente"). For offline experiments, A/B
  comparisons, judge calibration, or sample sizing, use `agent-eval`.
license: Apache-2.0
compatibility: Python 3.10+ (uv recommended) for the scripts; works with any OpenTelemetry backend or local JSONL/CSV logs.
metadata:
  version: "0.5.0" # x-release-please-version
---

# Agent eval continuous

Offline evaluation (`agent-eval`) tells you whether a change is safe to ship today. Production is a moving
process: users ask new things, providers quietly update models behind fixed aliases, neighbouring skills are
added, and customers create custom skills that compete for activation.

Quality engineering pairs designed experiments (DOE) and measurement-system analysis (MSA) with **Statistical
Process Control (SPC)**: watch the live process continuously, separate normal noise (common-cause variation)
from genuine shifts (special-cause variation), and feed real production evidence back into offline experiments.
This skill covers that production loop without requiring a proprietary observability platform.

## Frame the loop before instrumenting

Settle four questions with the user before writing hooks or wiring dashboards:

1. **What system is running?**
   - *Coding agent / internal skills* (Claude Code, Codex, Antigravity): instrument via lifecycle hooks writing
     privacy-safe events to local JSONL or an OTLP collector.
   - *Production app / customer-facing agent* (API, chat, WhatsApp commerce, copilot): instrument the agent
     runtime/middleware directly with OpenTelemetry spans and events.
2. **What is the maturity level?** Match the weight of the pipeline to the cost of silent degradation:
   - **Level 1 (Solo / internal):** local hook logging to JSONL, periodic check of which skills actually fire
     and where tools fail, manual sampling into `agent-eval` when changing a skill.
   - **Level 2 (Team / shared catalog):** OTel spans to an existing telemetry backend, weekly `analyze_drift.py`
     control-chart check, monthly stratified sampling into fresh `cases.csv` for `agent-eval`.
   - **Level 3 (Production / customer-facing / multi-tenant):** per-tenant and per-skill OTel metrics,
     automated collision check when custom skills are published, SPC alerts triggering Level 3 `agent-eval`
     gates, periodic ablation after model upgrades.
3. **Where does the privacy boundary sit?** Telemetry metrics (counts, rates, latency, skill name, version,
   model, error codes) must **never** carry raw prompts, file contents or customer PII. Keep raw conversation
   turns in an access-controlled store and redact them before they enter `cases.csv`.
4. **What triggers action?** Define concrete triggers upfront (e.g., 3-sigma shift in activation or tool-error
   rate, sustained run above/below baseline, provider model update, or new custom skill) so teams do not
   react to isolated screenshots (Deming's tampering).

## Which reference to read

- Wiring hooks or OpenTelemetry in a coding agent or backend runtime: `references/instrumentation.md` and
  `assets/otel_event_schema.json`.
- Detecting drift without false alarms (SPC control charts, triggers): `references/monitoring.md`.
- Turning live traffic into fresh `cases.csv` sets and running periodic ablation: `references/feedback-loop.md`.
- Letting customers or teams publish custom skills alongside platform defaults: `references/multi-tenant.md`.

## Core principles

1. **Privacy-first telemetry enables universal adoption.** Emit metadata (skill name, version, autonomous vs
   explicit invocation, model id, tool outcomes, escalation flag, tokens, latency) with zero prompt text or
   file contents. Teams adopt telemetry they trust; nobody adopts a keylogger.
2. **Distinguish common cause from special cause.** Daily activation, tool-error, and escalation rates bounce
   around on their own. Rewriting prompts after one bad customer screenshot is tampering and adds variance.
   Plot rates against control limits (`scripts/analyze_drift.py`) and investigate only when a special cause
   appears.
3. **Never build an eval set from failures alone.** Mining only failed or escalated conversations catches known
   bugs, but blinds you to false alarms and regressions on ordinary traffic. Always sample in strata: a random
   baseline slice plus a high-signal failure/escalation slice (`scripts/sample_for_eval.py`).
4. **Separate tuning cases from fresh cases.** The moment a sampled production turn is opened to debug or
   rewrite a prompt, move it to the *tuning* set. Keep a rotating *fresh* set untouched for release gates in
   `agent-eval`.
5. **The catalog is the unit in multi-tenant production too.** When a tenant adds a custom skill, it shares the
   routing surface with default platform skills. A broad custom description can hijack core workflows. Gate
   custom-skill publishes with a fast collision check against default near-misses, and slice telemetry by
   `tenant_id` and `skill_id`.
6. **Re-prove skills when foundation models move.** A model upgrade can make an old skill redundant or change
   its activation boundary. Schedule ablation runs in `agent-eval` (full skill vs stripped / without skill)
   when models change, and retire instructions that no longer earn their context tokens.

## Workflow

1. **Plan.** Size the setup to the maturity level. At Level 1, a one-screen note is enough. At Levels 2 and 3,
   fill `assets/continuous_plan_template.md` before wiring collectors or alerts.
2. **Instrument.** Emit one structured event per turn (and per skill load / tool call) matching
   `assets/otel_event_schema.json`. For local coding agents, adapt `assets/hook_example_cc.py`. For custom
   agent backends, attach the same attributes to your OpenTelemetry spans.
3. **Monitor (SPC).** Export a window of telemetry (JSONL or CSV) and run `scripts/analyze_drift.py`. Review
   control-chart alerts by skill, model, and tenant. Treat out-of-control points or sustained runs as
   investigation triggers, not automatic rewrites.
4. **Sample & redact.** Periodically run `scripts/sample_for_eval.py` over recent production turns to draw a
   stratified sample (random baseline + failures/escalations), scrub PII, and emit a candidate `cases.csv` in
   the exact data contract of `agent-eval`.
5. **Label & hand off to `agent-eval`.** A domain reviewer verifies labels on the sampled cases and freezes
   them as the fresh evaluation set. Run offline activation, comparison, ablation, or judge-calibration studies
   using `agent-eval`, then ship changes through its release gate.

## Scripts

All Python scripts declare their dependencies inline (`uv run scripts/<name>.py --help`):

| Script | Does |
|---|---|
| `analyze_drift.py` | Reads production telemetry (JSONL/CSV), aggregates by time window, computes SPC p-chart control limits and run rules per metric (`activation_rate`, `tool_error_rate`, `escalation_rate`), optionally sliced by skill, model, or tenant |
| `sample_for_eval.py` | Draws a stratified sample (random baseline + failure/escalation strata) from production turn logs, scrubs common PII patterns, deduplicates, and writes a ready-to-label `cases.csv` for `agent-eval` |

## Mistakes to stop on sight

- Logging raw customer prompts, secrets, or source code into shared OpenTelemetry metrics.
- Tweaking prompts or skill descriptions because of one angry support ticket without checking whether the
  rate actually shifted.
- Feeding only failed or escalated chats into the regression dataset (selection bias hides false alarms and
  ordinary-case regressions).
- Letting customers publish custom skills into a shared catalog with no collision check against default skills.
- Tracking only overall pass/escalation rate without slicing by `model_id`, `skill_version`, and `tenant_id`.
- Keeping skills forever without running ablation checks after foundation model upgrades.
