# Levels of rigor

The level is set by one question: **what does an error cost when it reaches a user without anyone noticing?**
The same criterion decides which of the two activation errors to tolerate (see SKILL.md, principle 3). The cost
that grows from one level to the next is mostly human time (labeling, blind grading), not model spend: in the
source study, 7,800 activation runs cost US$ 35 with the provider, while checking 285 labels took a person two
hours and blind grading 90 pairs took another session.

| Level | When it applies | Activation | Execution (comparison) | When to re-evaluate |
|---|---|---|---|---|
| 1. Low | the error is visible and cheap; internal, advisory skill | the standard protocol: about 20 requests, half needing the skill and half not, near-misses taken from neighbouring skills, 3 replicas; report sensitivity and false alarm apart | 5 to 10 requests with and without the skill (or old and new), checked by a person | each change to the description |
| 2. Medium | used by several teams, or writes drafts into an external system | requests from the whole catalog, split into train, validation and test, about 50 test requests per error type across the skills evaluated; 10 replicas; paired difference per case plus mixed model per error type with case and case x configuration random effects; test in the full catalog | 15 to 20 requests, 3 replicas, paired difference with confidence interval; an LLM judge only after its agreement with a person is measured on a blind sample | each change of description, model or catalog |
| 3. High | acts in production or answers the end customer | level 2, with the production model and catalog as factors and the acceptance criterion fixed before measuring | level 2, plus pass^3, a human reference made by two raters, judge kappa of at least 0.61, and a usefulness rubric beyond the factual assertions | each change, and periodically with fresh requests from production |

## How the numbers were set

- The variation between requests was far larger than between replicas of a request, so the levels buy
  precision with requests, not with replicas.
- At level 2, a factorial with five skills, 50 test requests per error type, 8 configurations and 10 replicas
  detected the description's effect on the production model (about 19 points of sensitivity) with room to
  spare. The power simulation done beforehand, which ignored the case x configuration variation, was
  optimistic; `scripts/power_sim.py` includes that term.
- An activation run cost US$ 0.0014 with the platform's production model through its provider API; the same
  decision through Claude Code with a large model costs about US$ 0.15 at list price, because each run is a new
  session that rewrites the prompt cache. Price a few runs before choosing replicas.

## Limits

The table organizes what the source study showed to be necessary. It was not validated as a whole: level 2
reproduces the study's design, with power computed for that catalog's variances; levels 1 and 3 were not
measured. Treat the sizes as starting points, and size your own with a pilot and `power_sim.py` when the
decision is expensive.

## What the user receives at each level

- Level 1: a one-screen plan and, after the runs, a short table with both rates and one line of verdict.
- Level 2: the full plan, frozen before the runs, and the report template.
- Level 3: level 2, plus the record of who labeled and graded what, and the criterion signed off beforehand.

## Choosing quickly

- Advisory skill used by its author, wrong answers are obvious: level 1.
- Skill used across teams, or it drafts things people then send: level 2.
- Agent that acts (sends, writes, charges) or talks to customers: level 3.
- When in doubt between two levels, run the lower one first. Its result often settles the question, or shows
  which part needs the higher level.
