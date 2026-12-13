# Feedback loop: turning production traffic into fresh evals

## Contents
- The selection-bias trap
- Stratified sampling with `sample_for_eval.py`
- PII redaction and data hygiene
- Rotating tuning vs fresh sets
- Periodic online judge sampling (optional at Level 3)
- Periodic ablation after model upgrades

## The selection-bias trap

The most common continuous-eval workflow is: *"whenever a customer complains or the agent escalates, add that
conversation to our eval suite."*

That builds a great **bug-regression list**, and a **terrible evaluation set**:
- Every case in the file is an edge case or past failure, so your pass rate does not reflect what real users
  experience.
- Because the cases were chosen after seeing failures, you almost never sample requests where the skill was
  *not* needed—so false alarms go invisible.
- When you optimize prompts to pass those complaints, you can silently break ordinary requests that never
  entered the set.

Fix this by treating production sampling like a survey: combine a **random baseline stratum** with a
**high-signal failure stratum**, and record the `stratum` column on every case so `agent-eval` can analyze
both together and separately.

## Stratified sampling with `sample_for_eval.py`

A practical default mix for a monthly refresh of 40 cases:

- **50% random baseline (`stratum=baseline`):** uniform random sample from all eligible turns in the window,
  regardless of outcome. Keeps ordinary traffic and negative/not-needed cases represented.
- **50% high-signal (`stratum=failure`):** sampled from turns with `tool_errors > 0`, `escalated == 1`,
  `user_negative == 1`, or abnormal latency/retries. Concentrates labeling time where defects hide (Uber's
  "papercut loop").

`scripts/sample_for_eval.py` implements this directly:
- deduplicates identical or near-identical prompts (keeping one representative per normalized prompt),
- drops trivial greetings or empty turns (`--min-chars`),
- scrubs common PII patterns before writing the file,
- outputs `cases.csv` matching `agent-eval`'s exact data contract (`case_id, prompt, target_skill, needed,
  origin, group, stratum, source_turn_id`), leaving `needed` blank for human labeling.

## PII redaction and data hygiene

Real requests beat synthetic ones because they carry real slang, typos, and ambiguity—but they also carry
personal and customer data. Before a sampled file leaves the restricted production store:

1. **Automated first pass (`sample_for_eval.py`):** replaces emails, phone numbers, tax IDs (CPF/CNPJ/SSN),
   credit-card-like numbers, URLs with query tokens, and bearer/API tokens with typed placeholders
   (`[EMAIL]`, `[PHONE]`, `[ID]`, `[TOKEN]`).
2. **Human second pass during labeling:** regex catches structured PII, not free-text names or company secrets
   ("João da Loja X pediu reembolso do pedido 9912"). The reviewer who verifies `needed` labels swaps
   remaining proper nouns with minimal edits while keeping the original phrasing and typos intact.
3. **Keep raw logs out of git:** commit only anonymized cases (or keep production eval sets in a private bucket
   outside the public code repository).

## Rotating tuning vs fresh sets

As `agent-eval`'s `comparison.md` notes, cases age the moment someone reads them to fix a prompt:

1. Newly sampled and labeled production cases enter **`fresh`** (`set=test` in `agent-eval`). Nobody opens
   them to guide edits.
2. Run your release gate on both `tuning` (historical bugs) and `fresh`, reported separately.
   - `tuning` passes and `fresh` drops = you overfitted to past tickets.
3. Once a `fresh` case fails and an engineer inspects it to write a fix, **promote it to `tuning`** and
   replenish `fresh` in the next sampling cycle.

## Periodic online judge sampling (optional at Level 3)

For high-volume customer-facing agents (like support or WhatsApp commerce), operational proxies (`tool_errors`,
`escalated`) miss polite hallucinations where the customer simply leaves. At Level 3 you can run an
asynchronous **shadow judge** on a small random slice of production turns (e.g. 1–5% of traffic):

- Use the exact same blind prompt and frozen rubric as offline `agent-eval`.
- **Never trust an uncalibrated online judge:** re-run `agent-eval`'s `judge_agreement.py` against human
  reviewers whenever the rubric, judge model, or agent domain shifts.
- Plot the online judge's daily fail rate on the same SPC control chart (`analyze_drift.py`) to spot silent
  quality drift before escalations spike.

## Periodic ablation after model upgrades

When a foundation model moves to a new generation, instructions written to work around older limitations can
become dead weight—or actively hurt by bloating context and increasing false alarms.

Follow Uber's ablation discipline on a quarterly cadence or upon major model upgrades:
1. Pull the current `fresh` production set.
2. Hand off to `agent-eval` (`references/comparison.md`, **Ablation**) comparing:
   - `full_skill` vs `without_skill` (does the skill still beat the bare model?), and
   - `full_skill` vs `stripped_skill` (removing legacy workaround sections).
3. Keep instructions that show a clear gain in quality, tool-error reduction, or latency; prune the rest.
