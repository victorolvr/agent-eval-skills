---
name: agent-eval
description: >-
  Design, run and analyze evaluations of LLM agents and Agent Skills that hold up statistically: does a skill
  activate when it should and only then, does a change to a skill, prompt, description, model or harness
  really improve results, can an LLM judge be trusted, and how many test cases and runs are enough. Treats
  each output as a random variable: cases as blocks, replicas, misses and false alarms measured apart, paired
  differences with confidence intervals, judge agreement with a human reference, and rigor scaled to the
  cost of an undetected error. Use it whenever the user wants to evaluate, test, benchmark, compare or
  regression-test a skill or agent, asks whether a change made it better, sets up evals or an LLM-as-judge,
  or sizes an eval set, even if they never say "statistics" (also "avaliar skill", "eval do agente", "a skill
  não ativa", "o agente piorou?"). For live production instrumentation (hooks, OpenTelemetry), SPC drift
  monitoring, or sampling production logs into eval sets, use `agent-eval-continuous`.
license: Apache-2.0
compatibility: Python 3.10+ (uv recommended) for the scripts; Claude Code CLI for the bundled runners (grade.py also supports OpenAI-compatible, Anthropic, Gemini APIs and custom commands); R with lme4 only for the optional glmm.R.
metadata:
  version: "0.5.0" # x-release-please-version
---

# Agent eval

The common way to evaluate a skill or an agent (run each test request a few times, count passes, let an LLM
grade the rest) finds gross failures. It cannot say, with known confidence, whether a change made things
better, because the same request gives different outputs from run to run. This skill adds what quality
engineering uses for noisy processes: designed experiments (cases as blocks, replicas, factorial designs) and
measurement-system analysis (is the grader itself reliable?). The numbers quoted below come from the study this
skill was built from: 7,800 activation runs over 102 real requests and 108 graded executions.

## Frame the decision first

Before any run, settle these four points with the user and write them down. Most bad evaluations skip them.

1. **The decision.** What changes depending on the result? Ship the new description, switch the model, trust
   the judge's grades, block a release. An evaluation without a decision grows without end.
2. **The type**, which tells you which reference to read:
   - *Activation*: does the agent load the skill when the request needs it, and leave it alone when it does
     not? Read `references/activation.md`.
   - *Comparison*: does version B produce better outputs than A on the same cases (with or without a skill, old
     or new prompt, model swap, regression check of an agent)? Read `references/comparison.md`.
   - *Judge*: can an LLM grader stand in for a person on this task? Read `references/judge.md`.
   A comparison graded by an LLM needs the judge check as well.
3. **The level of rigor**, set by what an error costs when it reaches a user unnoticed. Read
   `references/levels.md`. Level 1 is the default for internal, advisory skills: do not impose a factorial
   design where 20 requests answer the question. State the level and the reason.
4. **The acceptance criterion, fixed now.** For example: "adopt B if sensitivity rises and the false-alarm
   interval excludes an increase above 5 points"; "keep the judge if kappa against the person is at least 0.61".
   A criterion chosen after seeing the data fits the data. For a release gate, fix the margin too (the
   largest worsening accepted without blocking) and allow a third outcome, "not decided":
   `references/comparison.md` has the rule.

## Measure the current state before changing anything

A request like "the skill does not activate" or "the agent got worse" often rests on one or two runs someone
remembers. Before rewriting a description, a prompt or a skill, run the current version on the requests that
motivated the complaint, a few times each. Two outcomes are common, and both save work: the current version
already handles them (the complaint was an isolated failure, and a rewrite would be tampering, see principle 6),
or it fails in a specific way that tells you what to change. Those runs are also the baseline the change will be
compared against. This check takes minutes; put it first in any plan that proposes a change.

## Size the answer to the level

What you hand back should cost the user about as much to read as the evaluation is worth. Someone who asks for
a lean check of an internal skill and receives a long plan will not run it, and an evaluation nobody runs
protects nothing.

- **Level 1:** the plan fits on one screen: the decision and the criterion in two lines, the cases as a short
  table or a file, the commands to run, and how to read the result. Aim for about 20 cases; do not add cases,
  sets or power tables beyond what the level asks. Leave the full plan template for levels 2 and 3. Mention
  in one line what a higher level would add, and let the user ask for it.
- **Levels 2 and 3:** use `assets/eval_plan_template.md` in full; the detail is what makes the result defensible.
- At any level, lead with the recommendation and the numbers the decision needs; background and method go
  after, or in a file.

## Why each step exists

1. **The case is the unit of evidence; replicas come second.** 79% of the request x configuration cells gave
   the same answer in all 10 replicas. Runs of one case are near copies. Counting them as independent data
   (pseudoreplication) made the intervals several times too narrow. Precision comes from more cases. Replicas
   show which cases are unstable; three are usually enough for that.
2. **Compare inside the case.** Run every case under every condition, take the difference per case, then the
   interval across cases. Cases differ in difficulty far more than most changes matter, and pairing removes
   that difference from the comparison. Here it cut the interval width by a third.
3. **Two errors, never one rate.** Activation can miss (the skill was needed and not used) or raise a false
   alarm (used without need). A single pass rate adds them. A rewritten description took one skill from 0.20 to
   0.77 sensitivity and from 0.02 to 0.35 false alarm, while the pass rate stayed at 70%. Which error is worse
   depends on the skill; for a skill that writes to an external system it is the false alarm. That choice is a
   governance decision and needs both numbers.
4. **The catalog is the unit for activation.** A skill's activation depends on its neighbours' descriptions:
   one skill's false alarm halved when a neighbour's description changed and its own did not. Use near-misses
   from neighbouring skills, and re-test the neighbours when one description changes.
5. **A description or prompt is tuned for a model.** Optimized descriptions gained 19 points of sensitivity
   with the model they were tuned on and nothing detectable with another. Record model id and harness version
   with every result, and re-evaluate when either changes.
6. **Freeze before measuring.** Cases, labels, split, assertions, criterion and analysis are fixed before the
   measured run. Rewriting after each isolated failure treats common-cause variation as a special cause
   (Deming's tampering) and adds variation. Keep the cases used to tune, to choose and to confirm apart:
   choosing on the validation set also tunes to it.
7. **The judge is a measuring instrument.** Check its agreement with a person on a blind sample before
   trusting its grades. Repeatability is not agreement: one judge graded 60 pairs identically twice
   (kappa 1.00) and agreed with the person at kappa 0.41, stricter on paraphrases.
8. **Report the interval and what it rules out.** "No effect detected; the data rule out a gain larger than
   7 points" is a result. When users get a single run, report consistency too (pass^k: a case passes in all
   k replicas), not just the average.

## Workflow

1. **Plan.** Start with the check of the current state (above). Then write the plan at the size the level
   asks: one screen at level 1, `assets/eval_plan_template.md` in full at levels 2 and 3 (the four points
   above, the cases, conditions, replicas, metrics, budget and what gets frozen). Show it to the user before
   a large batch.
2. **Cases.** Prefer real requests (chat logs, tickets, conversation history) to invented ones. Invented
   requests come out cleaner and easier, so record `origin` (real or emulated) and also analyze real cases
   alone. Remove personal and customer data before cases land in shared files. If an LLM proposes labels, a
   person checks them: they are the reference everything else is measured against. When anything will be
   tuned, split with `scripts/split_cases.py` (train 40, validation 20, test 40 by default).
3. **Size.** `scripts/power_sim.py` says how many cases and replicas detect the effect that matters to the
   decision. Without a pilot, start from the level's defaults. With a pilot, pass `--pilot`.
4. **Run.** Skills in Claude Code: `scripts/run_activation_cc.py` and `scripts/run_comparison_cc.py`. Any
   other harness (your own agent platform, an SDK, an API): write a runner to the data contract in
   `references/runners.md`, which also covers cost, safety and replay. Price a handful of runs before
   launching the batch. Every runner resumes: rerun the same command after a stop.
5. **Grade** (comparisons). Write assertions after a small pilot, freeze them, grade with `scripts/grade.py`
   (regex for mechanical checks, a judge for the rest). From level 2: `scripts/judge_agreement.py` and a
   second judge round.
6. **Analyze.** `scripts/analyze_activation.py` or `scripts/analyze_comparison.py`. From level 2, confirm with
   `scripts/glmm.R`: a finding is what both analyses support; what only one supports is a hint.
   `references/analysis.md` explains how to read the output.
7. **Report** with `assets/report_template.md`: the decision and the criterion, what was measured (model ids,
   versions, dates, number of cases and runs, cost), each error with its interval, the verdict against the
   criterion, what the evaluation does not show, and what should trigger the next one.

## Scripts

All Python scripts declare their dependencies inline: `uv run scripts/<name>.py --help`. Without uv, install
pandas, numpy, scipy and pyyaml and call them with `python`. Example inputs (cases, factorial configs, arms,
assertions) are in `assets/examples/`.

| Script | Does |
|---|---|
| `split_cases.py` | stratified, seeded split into train, validation and test; keeps paraphrases of one request together |
| `power_sim.py` | power by simulation for a grid of cases x replicas, from assumed variances or a pilot |
| `run_activation_cc.py` | activation runs in Claude Code: sandboxed catalog, stops at the first decision, records outcome and tokens |
| `run_comparison_cc.py` | full runs under two or more arms (with or without a skill, old or new version), one JSON line per run |
| `grade.py` | regex assertions by code, the others by an LLM judge that never sees the arm |
| `judge_agreement.py` | blind sample for a person, then kappa against the person and against itself |
| `analyze_activation.py` | both errors per configuration, paired effects and interactions, cell stability, industry verdict |
| `analyze_comparison.py` | paired difference by case, pass rate, pass^k, stability, judge-only check |
| `glmm.R` | optional mixed-model confirmation (case and case x configuration random effects) |

## Mistakes to stop on sight

- Rewriting a skill or prompt after one bad run, before knowing whether that request fails often.
- Reporting the mean and standard deviation of runs as the uncertainty: they mostly measure how different the
  cases are, not chance.
- Gating on "passes in 2 of 3 runs": a case that succeeds 70% of the time fails that gate 22% of the time.
- Crediting a skill for a change that came from a neighbour's description, or from a model swap.
- Trusting a judge because it is consistent.
- Tuning on the cases that will confirm the result.
- Approving a release because no regression was detected, with an evaluation too small to detect one.
