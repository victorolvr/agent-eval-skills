# Reading the analysis

## Contents
- Paired difference and its interval
- Two intervals for a rate
- Cell stability
- Factors and interactions
- The mixed model (optional confirmation)
- Findings, hints and many comparisons
- Putting it in words

## Paired difference and its interval

For each case, compute the outcome under each condition (share of replicas that used the skill; share of
assertions met), take the difference, and build a t interval across cases. This is the block principle of
designed experiments: each case is compared with itself, so its difficulty leaves the comparison.

Read the interval, not only whether it crosses zero:

- excludes zero: the effect is detected, and its size is somewhere in the interval;
- includes zero: not detected, and the data **rule out effects larger than the farther end**. "+0.3 points
  (-6.7 to +7.3)" means a gain above about 7 points is implausible. That is useful for a decision;
- very wide: the evaluation was too small to decide; more *cases* is the fix.

For a release decision, compare the interval with a margin fixed beforehand instead of with zero alone:
approve when it rules out a worsening larger than the margin, reject when it lies wholly on the worse side,
and otherwise report "not decided" (`comparison.md`, "The gate").

The scripts print the difference in percentage points of the rate (sensitivity, false alarm, share of
assertions met): the scale people decide on.

## Two intervals for a rate

`analyze_activation.py` prints each rate with two intervals:

- **Wilson over runs** treats every run as independent. It is too narrow whenever runs of a case agree with
  each other, which is almost always. It is there to show the difference, not to be used.
- **t over case means** treats the case as the unit. Use this one. With fewer than a few hundred items,
  intervals from the normal approximation are too narrow even with clustering (Bowyer, Aitchison and Ivanova,
  2025); report the case count with every interval.

Miller (2024) shows the clustering correction can make the standard error several times larger (3.05 times
in one of the datasets he analyzed).

## Cell stability

The share of case x configuration cells that gave the same answer in every replica. When most cells are
constant (79% in the source study), runs of a cell are near copies: replicas add little, more cases add
precision, and an analysis that counts runs as independent overstates the evidence (pseudoreplication). Use
this to plan the next evaluation: fewer replicas, more cases.

## Factors and interactions

With a factorial, `analyze_activation.py` prints for each factor:

- the effect averaged over the other factors' levels;
- the effect at each level of each other factor;
- each two-way interaction: the difference between those two conditional effects.

When an interaction is detected, **read the conditional effects and ignore the average**: in the source study
the new descriptions raised sensitivity by +18.6 points with one model and +1.4 with the other; the average,
+10, describes neither.

## The mixed model (optional confirmation)

`Rscript scripts/glmm.R activation runs.csv '<levels json>'` fits, per error type, a logistic regression with
factors coded -1/+1, their two-way interactions, a random effect per case, and a random effect per case x
configuration cell. It prints:

- a likelihood-ratio test of the cell term. A large chi-square means replicas of a cell are much more alike
  than the case effect explains; without the term, intervals come out several times too narrow. (590 and 776
  with 1 df in the source study);
- standard deviations of the random effects on the logit scale. Large values mean most cells sit near 0 or 1;
- odds ratios between levels, conditional on the case, with Wald intervals; and the conditional effects of
  each factor at each level of each other factor.

With large random-effect variances, conditional odds ratios become huge and imprecise (102.9 with an interval
from 5.6 to 1,900 for a 19-point gain). Use them to confirm direction and significance; communicate effects with
the paired difference in points. `glmm.R comparison grades.csv BASELINE [human.csv]` fits assertion-level
outcomes with case and assertion as random effects.

## Findings, hints and many comparisons

- **Finding**: the paired difference and the mixed model both support the effect.
- **Hint**: only one does, or the interval barely excludes zero. Say so; do not drop it, do not sell it.
- A 2^3 factorial with two error types already produces a dozen effects and interactions. At 5% each, one may
  come out "significant" by chance. Name the effects that answer the decision before running, and read the rest
  as exploration.

## Putting it in words

- "The new description raised sensitivity from 0.71 to 0.93 (+19 points, 95% interval +9 to +29, 50 cases);
  false alarm did not change detectably (-2 points, -11 to +7)."
- "With the skill, answers met 76.3% of assertions; without it, 76.3%. Paired by request, the difference was
  +0.3 points (-6.7 to +7.3, 18 requests): a gain above 7 points is ruled out."
- Not: "the skill seems to help", "results look promising", "significant improvement" without the size.

## References

- Miller, E. (2024). Adding error bars to evals: a statistical approach to language model evaluations.
  arXiv:2411.00640.
- Bowyer, S.; Aitchison, L.; Ivanova, D. R. (2025). Position: don't use the CLT in LLM evals with fewer than a
  few hundred datapoints. ICML, PMLR 267.
- Montgomery, D. C. (2020). Design and analysis of experiments. 10th ed. Wiley.
