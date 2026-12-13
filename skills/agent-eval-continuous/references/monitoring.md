# Monitoring: Statistical Process Control (SPC) for agents

## Contents
- Why naive alerts fail on LLM systems
- What metrics belong on control charts
- How `analyze_drift.py` separates noise from signal
- Objective triggers to start an `agent-eval` round
- Pitfalls

## Why naive alerts fail on LLM systems

Agent metrics move every day even when nothing changed: Monday traffic asks different questions than Saturday
traffic, and LLM outputs are stochastic. Two opposite mistakes are common:

- **Over-reacting (Deming's tampering):** a manager sees two bad chats or a 1-day dip from 82% to 74% on 30
  turns, rewrites the prompt immediately, and introduces real instability.
- **Under-reacting (boiling the frog):** a provider quietly updates a model behind an alias or a new skill
  starts stealing traffic from a neighbour; activation drops 8 percentage points over three weeks and nobody
  notices until customers complain.

Statistical Process Control solves this by estimating normal **common-cause variation** from a baseline period
and flagging only **special-cause signals** that are unlikely to arise from chance alone.

## What metrics belong on control charts

Track operational proxies that are cheap, continuous, and tightly linked to quality—never rely on a single
composite score:

| Metric | What a shift usually means | Watch direction |
|---|---|---|
| **Autonomous activation rate** (`used / turns`, per skill) | Description drift, silent model update, or a neighbouring/custom skill stealing triggers | Both up (false-alarm spike) and down (miss spike) |
| **Tool error rate** (`turns with tool_errors > 0 / turns`) | Broken tool schema, skill instructions out of date with API, or model formatting regression | Up |
| **Human escalation rate** (`escalated / turns`) | Agent failing to resolve requests, or acting too conservatively | Up (and suspiciously down: acting without asking!) |
| **User negative signal** (`user_negative / turns`, retries, corrections) | Quality degradation not caught by tool errors | Up |
| **Model calls / latency / cost per turn** | Looping agent, bloated skill context, or missing prompt cache hits | Up |

Always slice by **`model`**, **`skill`**, and (in multi-tenant systems) **`tenant_id`**. An aggregate rate
across 100 tenants hides a single tenant whose custom skill broke its own checkout flow.

## How `analyze_drift.py` separates noise from signal

For binary per-turn rates (activation, tool error, escalation), `scripts/analyze_drift.py` builds a **p-chart**
over time windows (daily by default, or weekly for lower volume):

1. **Baseline centerline ($\bar{p}$):** estimated from the baseline windows (the first half of the history by
   default, or explicitly via `--baseline-end YYYY-MM-DD`).
2. **Variable control limits per window ($n_t$):**
   - $\text{UCL}_t = \min\left(1,\; \bar{p} + 3\sqrt{\bar{p}(1-\bar{p})/n_t}\right)$
   - $\text{LCL}_t = \max\left(0,\; \bar{p} - 3\sqrt{\bar{p}(1-\bar{p})/n_t}\right)$
   Because traffic volume $n_t$ varies between weekdays and weekends, limits automatically widen on low-volume
   days and tighten on high-volume days—preventing false weekend alarms.
3. **Overdispersion warning (Laney p'-chart check):** real traffic varies slightly more than pure binomial
   sampling because topic mix changes day to day. When baseline windows show strong overdispersion,
   `analyze_drift.py` adjusts the standard error using the empirical window-to-window dispersion factor
   ($\sigma_z$, Laney 2002) so routine weekday/weekend topic swings do not spam alerts.
4. **Special-cause rules flagged:**
   - **Point outside 3-sigma limits:** sudden shock (bad deploy, broken connector, model swap).
   - **Sustained run (7+ consecutive windows on one side of $\bar{p}$):** small, persistent drift that never
     crosses 3-sigma on any single day (classic silent model update or gradual catalog erosion).
   - **Recent vs baseline comparison:** difference in percentage points between the recent window and baseline
     with a 95% confidence interval, so you see both statistical signal and practical magnitude.

## Objective triggers to start an `agent-eval` round

Fix these triggers in your continuous eval plan before going live:

- **Trigger 1 — Special cause on a control chart:** investigate the shifted slice (`model`, `skill`, or
  `tenant_id`), sample turns from the shifted window with `sample_for_eval.py`, and run a paired comparison or
  activation check in `agent-eval` before changing prompts.
- **Trigger 2 — Planned model or harness upgrade:** run an offline `agent-eval` comparison + ablation *before*
  cutting over production traffic, then watch the first 7 days on the control chart as a new baseline check.
- **Trigger 3 — Catalog change:** whenever a skill is added, removed, or rewritten, monitor both the changed
  skill and its top neighbours on the activation chart for at least one full traffic cycle (typically 7 days).
- **Trigger 4 — Scheduled calendar refresh:** even with no alerts, sample a fresh batch of production turns
  monthly (or quarterly at Level 2) so your offline test set does not go stale.

## Pitfalls

- **Plotting tiny windows ($n_t < 20$):** aggregate to weekly windows or wait for enough turns; tiny denominators
  produce meaningless percentages.
- **Ignoring overdispersion:** standard binomial 3-sigma limits on 10,000 turns/day become razor-thin and fire
  on ordinary mix shifts; use the Laney $\sigma_z$ adjustment (enabled by default in `analyze_drift.py`).
- **Mixing explicit and autonomous skill loads:** if a user typed `/skill-name`, the model did not make an
  activation decision. Filter to `invocation_mode == "autonomous"` when monitoring activation drift.
- **Changing the prompt without marking the deploy date:** always annotate deploys, model swaps, and catalog
  edits on the timeline so a control-chart shift can be traced to its cause.

## References

- Montgomery, D. C. (2019). *Introduction to Statistical Quality Control*. 8th ed. Wiley.
- Laney, D. B. (2002). Improved control charts for attributes. *Quality Engineering*, 14(4), 531–537.
- Deming, W. E. (1986). *Out of the Crisis*. MIT Press.
