# Comparison: does B produce better outputs than A on the same cases?

Covers: with vs without a skill, old vs new version of a skill or prompt, model A vs model B, and regression
checks of an agent across releases. Activation is a separate question (`activation.md`); when the comparison is
about what a skill does once loaded, pin the skill so activation does not mix in.

## Contents
- Arms
- Assertions
- Metrics
- Regression checks across releases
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

## Regression checks across releases

For agents that change often (new prompt, new model adapter, new tools), the comparison runs again at each
release against a baseline:

- **Cases are real turns, frozen.** Store the request, the visible history, the instructions and skills as
  configured, and the tool responses recorded in production.
- **Replay tools; never call live connectors.** A read with recorded arguments returns the recorded result.
  A read with different arguments or an unrecorded tool marks the case as *diverged*. A write is recorded and
  ends the run, never executed. A diverged case that the deterministic check cannot decide is *inconclusive*,
  not failed.
- **Label what was right**: act (the request was complete), ask (data was missing), answer (text only). Include
  **control cases** where asking was right, otherwise a fix for "announces and stops" can turn into "acts
  without asking": the two errors again.
- **Decide on the paired difference against the baseline**, across cases, with its interval, not on per-case
  "2 of 3". A case that truly succeeds 70% of the time fails a 2-of-3 gate 22% of the time, so a gate built
  from per-case verdicts flags noise. Use per-case results to *find* what to look at: a case that went from
  3/3 to 0/3 is worth reading; one that went from 2/3 to 1/3 probably is not.
- **Prove the check can fail.** Run it on the code before a known fix; it must catch the known defect in most
  replicas, or the check proves nothing.
- Record commit, model id, cost and both rates per run; the first run is the baseline.

## Pitfalls

- Comparing arms with different tools or instructions and crediting the skill.
- Mean and standard deviation per arm as the uncertainty: with most assertions stable across replicas, that
  standard deviation measures how different the cases are, not chance.
- A null result read as "no effect" without the interval. Say what size of effect the data rule out.
- A judge that knows which arm it is grading.
