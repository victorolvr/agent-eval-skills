# Evaluation plan: <what is being evaluated>

Date: <YYYY-MM-DD> · Owner: <who decides> · Status: draft / frozen on <date>

## Decision
<What changes depending on the result. One sentence.>

## Type and level
- Type: activation / comparison / judge (one or more)
- Level: 1 / 2 / 3, because <cost of an undetected error>

## Acceptance criterion (fixed before measuring)
<e.g. "Adopt the new description if sensitivity rises and the 95% interval for the change in false alarm stays
below +5 points." / "Use the judge if kappa against the person is at least 0.61.">

## Conditions
| Condition | What differs | Everything else fixed |
|---|---|---|
| <baseline> | | model <id>, harness <version>, catalog <list or hash>, tools, clock |
| <candidate> | | |

## Cases
- Source: <logs, tickets, written by whom>; real / emulated: <counts>
- Labels: <needed by declared scope; who checked them>
- Sets: train <n> / validation <n> / test <n> (seed <s>), or a single set
- Anonymization: <how>

## Size
- Replicas: <r>; cases per error type: <n>; runs: <total>
- Why: <power_sim output or level default>
- Smallest effect worth detecting: <points>

## Grading (comparison)
- Assertions: <count>, written after the pilot on <cases>, frozen on <date>; code <n>, judge <n>
- Judge: model <id>; agreement sample <n> pairs; criterion <kappa>

## Analysis (fixed now)
- Primary effects: <the one or two that answer the decision>
- Scripts: <analyze_*.py, glmm.R for level 2+>

## Budget and safety
- Estimated cost: <runs x cost per run>; cap: <US$>
- Side effects: <sandbox / test account / replay>; data handling: <where raw requests live>

## Frozen
- [ ] cases and labels
- [ ] sets
- [ ] assertions
- [ ] criterion and primary effects
