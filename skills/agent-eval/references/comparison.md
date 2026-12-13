# Comparison: does B produce better outputs than A on the same cases?

Covers: with vs without a skill, old vs new version of a skill or prompt, model A vs model B, and regression
checks of an agent across releases. Activation is a separate question (`activation.md`); when the comparison is
about what a skill does once loaded, pin the skill so activation does not mix in.

## Contents
- Arms
- Assertions
- Metrics
- Ablation (does the skill still earn its tokens?)
- Regression checks across releases
- Baseline: run it alongside, or reuse a stored one?
- The gate: approve, reject, or not decided
- Pitfalls

## Arms

- **Same everything except the change.** Same model, tools, instructions, catalog and clock in every arm. If
  the skill relies on web search, search is on in both arms; to learn whether the skill matters *given* search,
  that is a factorial with search as a second factor.
- **Pin to isolate execution.** `"pin": "skill-name"` in `arms.json` invokes the skill directly, so the run
  measures what the skill does, not whether the model would pick it.
- **A pure skill is the clean case.** A skill made only of instructions, references and scripts compares
  cleanly. A skill coupled to a connector also measures the connector and the state of the external system;
  freeze those (recorded responses) or say what else the comparison includes.
- **No side effects.** Runs that could write to external systems go to a test account, draft-only, or a replay
  of recorded tool responses (below). The bundled runner works in a throwaway sandbox per run.
- **Replicas: 3 per case and arm** is usually enough at levels 2 and 3; precision comes from cases.

## Assertions

An assertion is a checkable statement about one output, e.g. "the answer says error 130429 means the
throughput limit was hit".

1. Write an expected outcome per case first, from an authoritative source (documentation, the person who knows
   the process). For public facts, a second LLM can check each one against the source; a person decides what
   depends on how the system is really used.
2. Run a small pilot (3 cases, 1 run per arm), then write or adjust assertions. Pilot runs stay out of the
   analysis.
3. **Freeze** the assertions before the main run. Assertions written after seeing results explore; they do not
   confirm.
4. **Code first.** Anything mechanical (a link, a number, a format, a forbidden phrase) is a regex in
   `assertions.csv` (`grader=code`). The rest goes to the judge (`grader=judge`).
5. **Negative assertions for known errors** ("does not present per-conversation billing as current"). They pass
   when the answer avoids the error, and they are where skills often help most: in the source study the only
   sign of an effect was on negative assertions (82% to 91%), too few (11) to confirm.
6. Cut assertions that demand details the request did not ask for, or steps that do not apply; fix criteria
   that fail correct answers. Do this before freezing.
7. Assertions measure **factual accuracy**. An answer can meet every assertion and still be too technical,
   miss the main point or ignore the context. Usefulness needs a rubric graded by people, with its own agreement
   check (level 3).

## Metrics

- **Share of assertions met**, per arm. The main effect is the **paired difference by case** (each case's
  share in B minus in A, interval across cases).
- **Runs with every assertion met.**
- **pass^k**: share of cases passed in all k replicas. With 80% success per run, 3 successes in a row happen
  51% of the time. When a user gets one run, pass^k is the consistency they experience.
- **Stability**: share of assertions with the same result in every replica. High stability means the spread
  between runs reflects differences between cases, not chance.

`analyze_comparison.py` reports all of these, plus the naive interval that treats runs as independent, so the
reader sees what pairing buys. If a judge graded part of the assertions and a person replaced it on some
(`--human`), it repeats the numbers with the judge alone: the conclusion should not hinge on the swap.

## Ablation (does the skill still earn its tokens?)

Foundation models improve over time, and skills accumulate workarounds for old weaknesses. When a new model
lands, run an ablation comparison on the same cases:

- **Full skill vs without skill:** checks whether the skill still adds value over the base model.
- **Full skill vs stripped skill:** removes a block of instructions or references to see if every section still
  carries its weight.

Because ablation is a paired comparison, use `analyze_comparison.py` with the full skill as baseline (or the
stripped version as baseline) and check both quality and operational metrics (`model_calls`, `cost_usd`, tool
errors). If the interval rules out a meaningful gain from keeping the instructions, cut them and save the
context window.

## Regression checks across releases

For agents that change often (new prompt, new model adapter, new tools), the comparison runs again at each
release against a baseline:

- **Cases are real turns, frozen.** Store the request, the visible history, the instructions and skills as
  configured, and the tool responses recorded in production.
- **Replay tools; never call live connectors.** A read with recorded arguments returns the recorded result.
  A read with different arguments or an unrecorded tool marks the case as *diverged*. A write is recorded and
  ends the run, never executed. A diverged case that the deterministic check cannot decide is *inconclusive*,
  not failed.
- **Measure both error directions with control cases.** Define the expected behaviour per turn and include
  controls for the opposite failure mode. For example, in an action-taking agent, label whether the right action
  was *act* (request complete), *ask* (data missing), or *answer* (text only), and include cases where asking
  was right—otherwise a fix for hesitating can turn into acting without asking. In a RAG or coding agent, pair
  answerable requests with out-of-scope or ambiguous ones so a fix for refusals does not inflate hallucinations.
- **Decide on the paired difference against the baseline**, across cases, with its interval, not on per-case
  "2 of 3". A case that truly succeeds 70% of the time fails a 2-of-3 gate 22% of the time, so a gate built
  from per-case verdicts flags noise. Use per-case results to *find* what to look at: a case that went from
  3/3 to 0/3 is worth reading; one that went from 2/3 to 1/3 probably is not.
- **Run the baseline in the same round** (next section) and **give the gate three outcomes** (the one after).
- **Prove the check can fail.** Run it on the code before a known fix; it must catch the known defect in most
  replicas, or the check proves nothing.
- Record commit, model id, cost and both rates per run; the first run is the baseline.

## Baseline: run it alongside, or reuse a stored one?

A release check compares the candidate with what is in production. There are two ways to get the production
numbers, and they are not equivalent.

- **Concurrent baseline (prefer it).** Each round runs production and candidate on the same cases, on the
  same day, with the same model id. Whatever else moved since the last round (the provider updated the model
  behind the id, a tool's recorded responses were refreshed, cases were added) hits both arms and cancels in
  the paired difference. It doubles the runs; at replay prices that is usually a few dollars.
- **Stored baseline.** Reuse the numbers from the round that evaluated the production version. Cheaper, and
  the only option when the old version can no longer be run. The difference now mixes the change under test
  with everything else that changed in between, and the cases must be exactly the same set. If you use it,
  rerun a small sentinel subset of the baseline to check it still reproduces, and say in the report that the
  baseline is historical.

How to run both arms depends on what changed. A configuration change (instructions, a skill, the model of a
mode) runs both arms from the same code with only the configuration swapped. A code change needs the runner to
execute two checkouts (production tag and candidate branch) over the same case packages; plan for that when
writing the runner.

Cases also age. Cases that were used to diagnose and fix a defect are *tuning* cases: the current version was
shaped by looking at them, so passing them is expected and says little about new requests. Keep a second set of
fresh cases nobody has opened to guide a fix (collected periodically from production), report the two sets
apart, and move a case to the tuning set the day someone opens it to change instructions or code. Tuning set
fine and fresh set worse is the signature of a fix made to measure.

## The gate: approve, reject, or not decided

"The interval includes zero" is not approval. With few cases the interval is wide, and it includes zero for
almost any change, good or bad. A gate that approves whenever no regression is *detected* approves most
regressions it is too small to see. Give the gate three outcomes and a margin fixed beforehand: the largest
worsening the owners accept without blocking.

| Verdict | Rule, on the paired difference candidate minus baseline (95% interval) |
|---|---|
| **Reject** | the whole interval is on the worse side of zero |
| **Approve** | the interval rules out a worsening larger than the margin |
| **Not decided** | anything else |

- Apply the rule to **each error separately** (for an agent that acts: failing to act when the request was
  complete, and acting when it should have asked), each with its own margin. The error that can reach a
  customer gets the tighter one. Choosing the margins is a governance decision; propose numbers and have the
  owners confirm them before the first measured round.
- **Not decided is an honest result, and with few cases the most common one.** The report then says what size
  of worsening the round does rule out, and lists the cases that flipped (3/3 to 0/3 or the reverse) for a
  person to read and decide. Do not convert it to approve or reject by looking for another metric.
- **Say beforehand what the evaluation can see.** Run `scripts/power_sim.py` for the number of cases you have
  and put the table in the plan: for example, with 20 cases and 3 replicas a 30-point drop is detected in
  roughly 70 to 85% of rounds and a 20-point drop in about half, under the variances assumed there. If the
  owners need to catch smaller regressions, the fix is more cases, and the table says how many.
- **Missing runs keep the pairing.** A run the replay could not decide (it diverged from the recording) stays
  out of its case's rate. A case with too few conclusive runs in either arm leaves the comparison in both
  arms. If many cases leave, or one arm loses clearly more runs than the other, the verdict is Not decided:
  the arms are no longer being compared on the same cases.
- **Validate the gate once before trusting it:** compare a version with a known defect against the fixed one.
  The interval must exclude zero in the right direction. That round also gives the real variance between
  cases, with which to redo the power table. It validates the instrument, not the agent: the fix was tuned
  on those cases.

## Pitfalls

- Reading "no regression detected" as "no regression" when the evaluation could only have seen a large one.
- A stored baseline compared with a candidate run weeks later, on a model id the provider has since updated.
- Comparing arms with different tools or instructions and crediting the skill.
- Mean and standard deviation per arm as the uncertainty: with most assertions stable across replicas, that
  standard deviation measures how different the cases are, not chance.
- A null result read as "no effect" without the interval. Say what size of effect the data rule out.
- A judge that knows which arm it is grading.
