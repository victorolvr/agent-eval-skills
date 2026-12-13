# Activation: does the agent load the skill when it should, and only then?

## Contents
- What one run measures
- Cases and labels
- Designs: one change, or several factors
- Optimizing a description without fooling yourself
- Pitfalls

## What one run measures

The experimental unit is **the agent's decision about one request, up to its first real action**. The agent
gets the request with the full catalog. While it only explores (lists or reads skill files, searches for
tools), the decision is still open. The run stops when the agent loads the target skill (reads its SKILL.md or
invokes it), takes any other action, answers in text, or hits a cap on model calls. Nothing past that point
runs, so activation runs are cheap and have no side effects.

Stopping at the very first response, as the standard protocol suggests, counts as a miss the case where the
agent first checks a tool protocol and reads the skill one step later. Count the whole exploration.

Each run falls in one of four cells:

| | Used the skill | Did not |
|---|---|---|
| Skill needed | hit | **miss** (false negative) |
| Skill not needed | **false alarm** (false positive) | correct rejection |

Report **sensitivity** (share of needed runs that used it) and **false alarm** (share of not-needed runs that
used it) separately. In quality-engineering terms the model is an inspector deciding whether each request needs
the skill; these are the miss and false-alarm rates of an attribute agreement study.

Record *what happened instead* on misses: another skill loaded, a web search, a tool call, a plain answer. In
the source study, 179 of 590 misses were another skill and 72 a web search, which points to different fixes.

## Cases and labels

- **Label by declared scope.** A skill is *needed* when its own published instructions claim to cover the
  request, i.e. the model should consult it. Do not label by "would it answer this well"; that is execution
  quality, measured in a comparison.
- **Near-misses are the informative negatives.** A not-needed case should share words or concepts with the
  skill and belong to something else, ideally a neighbouring skill. Obvious negatives ("write a fibonacci
  function") measure nothing.
- **Half and half.** Keep about half needed and half not, per skill. Analyze each half on its own.
- **Real first.** Take requests from logs or chat history, anonymized with the smallest change possible
  (swap names, keep typos and slang). Generate variations (phrasing, explicitness, detail, complexity) only to
  fill gaps, and record `origin`.
- **Self-contained, one intent.** Drop requests that only make sense mid-conversation or that ask two things.
- **A person checks every label** an LLM proposed. Record the agreement (kappa) between the LLM labeler and
  the person; it is the measurement system of this study.
- **Cases the platform decides for the model** (a connector that forces its skill into the context) have no
  activation decision. Leave them out and say so.
- **Unavailable cells.** If a configuration's catalog lacks the target skill, do not run that case in that
  configuration, needed or not, and report those cells apart. Running only one label would bias one error.

## Designs

**One change** (current vs new description, model A vs B): run every case under both, same replicas, and read
the paired difference per error type with `analyze_activation.py --baseline <current>`.

**Several factors** (description, model, catalog visible to a team, system instructions): use a full 2^k
factorial. Every case runs in every combination; `configs.json` gives each configuration its factor levels
(`factors`) and `analyze_activation.py` estimates each effect and each two-way interaction, paired by case.
One-factor-at-a-time misses interactions, and interactions are common here: in the source study the new
descriptions helped the model they were tuned on (+19 points) and did nothing for another model; with the old
descriptions, the other model looked 10 points better, a difference that vanished with the new ones.

Randomize the order of cells (case x configuration), and run the replicas of a cell back to back: identical
requests reuse the prompt cache. The bundled runner does both.

**Catalog as a factor.** Restricting which skills a team sees is a governance decision that changes quality.
In the source study a smaller team catalog raised false alarm by about 7 points with no gain in sensitivity,
mostly in the smallest catalog. Measure it like any other change.

## Optimizing a description without fooling yourself

The standard loop (agentskills.io "Optimizing descriptions", and `skill-creator`'s `run_loop.py`): about 20
labeled queries, 3 runs each, 0.5 threshold per query, 60/40 train/validation, up to 5 rewrites proposed from
the training failures, best rewrite chosen on validation. Keep it, and add:

0. **Measure the current description first**, on the requests behind the complaint. If it already activates on
   them, there is nothing to optimize, and the next question is where those requests really went (another
   skill, a different product or repository). If it fails, the failures say what the rewrite must cover.
1. **Track both errors at every iteration**, not just the pass rate. The guide's advice to make descriptions
   "pushy" and to broaden scope when needed queries fail lowers misses and raises false alarms. One skill went
   from 0.02 to 0.35 false alarm this way while its pass rate on the test set did not move.
2. **Validation needs real near-misses.** With five near-misses, the validation set did not contain the
   requests that later revealed the false alarms.
3. **Confirm on a test set no rewrite has seen**, with the paired comparison current vs chosen. The standard
   protocol's optional 5 to 10 confirmation queries are too few to estimate the change.
4. **Re-test the neighbours.** A new description can steal requests from, or give them to, other skills.
5. **Record the model the description was tuned on.** Re-run the confirmation when the model changes.
6. **Do not copy failed queries into the description.** Generalize the intent.

## Pitfalls

- Single pass rate hiding a trade between errors (above).
- Crediting a skill for an improvement made by a neighbour's description.
- Reading a per-query verdict from 3 runs as stable: re-running the verdict with another 3 runs changed 5.4%
  of verdicts, all on requests with intermediate rates.
- Comparing models with descriptions tuned on one of them.
- A pilot in one configuration cannot separate case variance from case x configuration variance; the power
  simulation shows both assumptions.
