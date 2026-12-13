# <What was evaluated>: <verdict in one line>

## Decision and criterion
<The decision this supports, and the criterion fixed before measuring.>

## What was measured
- Conditions: <baseline vs candidate(s)>
- Model and harness: <model ids, harness version or commit, catalog>
- Cases: <n> (<real>/<emulated>), set <test>; replicas <r>; runs <total>, <errors excluded>
- Grading: <code n, judge n (model), person n>; judge agreement <kappa (interval)> against <criterion>
- Cost: US$ <x> (<list price or provider bill>); dates <from-to>

## Results
| Measure | <baseline> | <candidate> | Paired difference (95% CI) |
|---|---|---|---|
| Sensitivity | | | |
| False alarm | | | |
| Assertions met | | | |
| pass^k | | | |

<One paragraph per primary effect: size, interval, what it rules out. Interactions, if any, with the
conditional effects. Hints labeled as hints.>

## Verdict against the criterion
<Approve / reject / not decided, by the rule fixed beforehand. If not decided: the size of worsening this
round rules out, the cases that flipped, and who reads them.>

## What this does not show
<Model, catalog or period it does not cover; quality dimensions the assertions do not measure; judge or
reference limits; sample size limits.>

## Next evaluation
<What should trigger it: a change in description, model, catalog; a date; fresh production cases.>
