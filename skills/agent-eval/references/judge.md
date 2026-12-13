# Judge: can an LLM grader stand in for a person?

An LLM judge is a measuring instrument with its own error. Published agreement figures do not transfer to
another domain, judge or set of assertions; across 20 annotated datasets, the best of 11 judges averaged a
kappa of 0.28 on categorical labels (Bavaresco et al., 2025). Measure it where you use it, the way a gauge is
checked in an attribute agreement study (AIAG MSA manual).

## Setup that keeps the judge fair

- **Blind to the arm.** The judge sees the request, the answer and the assertions; never the condition or the
  version. `grade.py` does this.
- **Independent calls.** One call per run, same prompt file, fixed model, no tools. Earlier grades in the same
  context would leak into later ones.
- **Evidence.** The judge quotes the passage that decided each assertion; disagreements become readable.
- **A different model family from the agent**, when possible, to avoid any self-preference. Zheng et al. (2023)
  could not confirm such a bias, so this is caution, not a known effect. `grade.py` supports `--judge-backend`
  with `claude-cli`, `openai` (any OpenAI-compatible endpoint), `anthropic`, `gemini`, or `cmd` so the judge
  does not need to share a provider or CLI with the agent under test.

## Agreement study

1. **Sample.** `judge_agreement.py sample` draws pairs (run, assertion) from the judge's round 1, stratified by
   arm, into a sheet without the judge's verdict and without the arm. 60 pairs is a starting point.
2. **Human reference.** A person who knows the domain fills `human_passed` with 1 or 0, without looking at the
   key. At level 3 use two people and measure their agreement too; with one, the reference's own repeatability
   is unknown.
3. **Second judge round** on the same runs: `grade.py --round 2 --only-runs <run ids from the key>`.
4. **Score.** `judge_agreement.py score` gives raw agreement, Cohen's kappa against the person with a bootstrap
   interval, kappa against itself (repeatability), the judge's false alarm (person passed, judge failed) and
   miss (person failed, judge passed), and the assertions where disagreements concentrate.
5. **Decide against the criterion fixed before grading.** 0.61 is the lower bound of "substantial" in Landis and
   Koch (1977): 0.41-0.60 moderate, 0.61-0.80 substantial, above 0.80 almost perfect.

## Reading the result

- **Repeatability is not agreement.** A judge that gives identical grades twice is precise; it can still be
  biased. In the source study the judge repeated all 60 grades (kappa 1.00) and agreed with the person at
  0.41: in 8 of its 10 disagreements it failed an answer the person passed, demanding the literal statement
  where the person accepted the same idea in other words.
- **Small samples decide little.** With 60 pairs that kappa had an interval from 0.09 to 0.69, which does not
  exclude 0.61. When the interval straddles the criterion, treat the judge as failing if the decision is
  costly, and say the sample could not settle it.
- **Kappa depends on prevalence.** When almost every pair passes (88% for the person in the source study), a few
  disagreements move kappa a lot. Report raw agreement and both error rates alongside it.
- **The person is a reference, not the truth.** A tired or lenient reader drifts; part of the disagreements
  may be the judge applying the criterion to the letter. Read them.

## When the judge fails the criterion

1. Look for a pattern in the disagreements. If they concentrate on a few assertions, rewrite those (state the
   criterion so a literal reader and a lenient one agree) and re-check, or move them to code or to a person.
2. Have the person grade the disputed assertions in every run where they appear, blind as before.
3. Report results with the final grades and with the judge alone. In the source study the conclusion (no
   detectable effect) held both ways: +0.3 points (-6.7 to +7.3) with final grades, +1.9 (-3.5 to +7.3) with
   the judge alone. A judge error on an assertion tends to hit both arms, so comparisons suffer less than
   absolute levels.

## References

- Cohen, J. (1960). A coefficient of agreement for nominal scales. Educational and Psychological Measurement.
- Landis, J. R.; Koch, G. G. (1977). The measurement of observer agreement for categorical data. Biometrics.
- AIAG (2010). Measurement Systems Analysis, 4th ed.
- Zheng, L. et al. (2023). Judging LLM-as-a-judge with MT-Bench and Chatbot Arena. NeurIPS.
- Bavaresco, A. et al. (2025). LLMs instead of human judges? A large scale empirical study across 20 NLP
  evaluation tasks. ACL.
