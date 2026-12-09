# /// script
# requires-python = ">=3.10"
# dependencies = ["pandas", "numpy", "scipy"]
# ///
"""Analyze a comparison between arms (with x without a skill, new x old version) on graded assertions.

Usage:
  uv run scripts/analyze_comparison.py grades.csv --baseline without_skill
      [--human human.csv] [--outputs outputs.jsonl] [--round 1] [--json out.json]

--human: run_id, assertion_id, passed; replaces the judge on those pairs (assertions the judge failed to
agree on, see judge_agreement.py). The report also repeats the main numbers with the judge alone, so the
reader sees whether the conclusion depends on the swap.

What it reports, and why:
  - the paired difference per case (each case compared with itself across arms, t interval across cases): the
    difference in difficulty between cases leaves the comparison, as a block does in a designed experiment;
  - the same difference treated as if runs were independent, to show how much wider that interval is;
  - run pass rate (all assertions met) and pass^k (a case passed in all k replicas): an operational process
    hands the user one run, so consistency matters as much as the average;
  - stability: how often an assertion gave the same result in every replica of an arm.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats


def t_ci(x) -> tuple[float, float, float, int]:
    x = np.asarray([v for v in x if not pd.isna(v)], dtype=float)
    n = len(x)
    if n < 2:
        return (float(x.mean()) if n else math.nan, math.nan, math.nan, n)
    m = float(x.mean())
    h = float(stats.t.ppf(0.975, n - 1) * x.std(ddof=1) / math.sqrt(n))
    return (m, m - h, m + h, n)


def pp(m, lo=None, hi=None) -> str:
    if lo is None or pd.isna(lo):
        return f"{100 * m:+.1f}"
    return f"{100 * m:+.1f} ({100 * lo:+.1f} to {100 * hi:+.1f})"


def reading(lo, hi) -> str:
    if pd.isna(lo):
        return "too few cases for an interval"
    if lo > 0 or hi < 0:
        return "detected"
    return f"not detected; rules out a difference larger than {100 * max(abs(lo), abs(hi)):.0f} points"


def analyze(g: pd.DataFrame, baseline: str, label: str, out: list, res: dict) -> None:
    arms = [baseline] + sorted(a for a in g.arm.unique() if a != baseline)
    runs = g.groupby(["arm", "case_id", "replica"]).passed.agg(["mean", "min"]).reset_index()
    out.append(f"## {label}\n")
    out.append("| Measure | " + " | ".join(arms) + " |")
    out.append("|---|" + "---|" * len(arms))
    out.append("| Assertions met | " + " | ".join(f"{g[g.arm == a].passed.mean():.1%}" for a in arms) + " |")
    for pol in sorted(g.polarity.dropna().unique()):
        n_asr = g[g.polarity == pol].assertion_id.nunique()
        out.append(f"| {pol} assertions met ({n_asr}) | "
                   + " | ".join(f"{g[(g.arm == a) & (g.polarity == pol)].passed.mean():.1%}" for a in arms) + " |")
    out.append("| Runs with every assertion met | " + " | ".join(f"{runs[runs.arm == a]['min'].mean():.1%}" for a in arms) + " |")
    k = int(runs.replica.max())
    passk = runs.groupby(["arm", "case_id"])["min"].agg(["min", "count"]).reset_index()
    passk = passk[passk["count"] == k]
    out.append(f"| Cases passed in all {k} replicas (pass^{k}) | "
               + " | ".join(f"{passk[passk.arm == a]['min'].mean():.1%}" for a in arms) + " |")
    stab = g.groupby(["arm", "assertion_id", "case_id"]).passed.agg(["min", "max"]).reset_index()
    out.append("| Assertions with the same result in every replica | "
               + " | ".join(f"{(stab[stab.arm == a]['min'] == stab[stab.arm == a]['max']).mean():.0%}" for a in arms) + " |")
    out.append("")
    res[label] = {}
    per_case = g.groupby(["case_id", "arm"]).passed.mean().unstack("arm")
    for arm in arms[1:]:
        d = (per_case[arm] - per_case[baseline]).dropna()
        m, lo, hi, n = t_ci(d)
        a_runs = runs[runs.arm == arm]["mean"]
        b_runs = runs[runs.arm == baseline]["mean"]
        welch = stats.ttest_ind(a_runs, b_runs, equal_var=False)
        ci = welch.confidence_interval()
        out.append(f"**{arm} - {baseline}**, share of assertions met, in points:\n")
        out.append(f"- paired by case: {pp(m, lo, hi)}, {n} cases; {reading(lo, hi)}. "
                   f"Better in {int((d > 0).sum())} cases, worse in {int((d < 0).sum())}, tied in {int((d == 0).sum())}.")
        out.append(f"- runs treated as independent: {pp(a_runs.mean() - b_runs.mean(), ci.low, ci.high)} "
                   f"(this interval ignores that runs of a case are correlated; shown only for contrast).\n")
        res[label][arm] = {"paired": [m, lo, hi, n], "naive": [a_runs.mean() - b_runs.mean(), ci.low, ci.high]}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("grades")
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--human")
    ap.add_argument("--outputs")
    ap.add_argument("--round", default="1")
    ap.add_argument("--json")
    a = ap.parse_args()

    g = pd.read_csv(a.grades, dtype={"run_id": str, "case_id": str, "assertion_id": str, "round": str})
    g = g[g["round"] == str(a.round)].copy()
    g["passed"] = g.passed.astype(int)
    if "polarity" not in g:
        g["polarity"] = "positive"
    out = [f"# Comparison analysis\n",
           f"{g.run_id.nunique()} runs, {g.case_id.nunique()} cases, {g.assertion_id.nunique()} assertions, "
           f"{len(g)} graded pairs; graders: " + ", ".join(f"{k} {v}" for k, v in g.grader.value_counts().items()) + ".\n"]
    res: dict = {}
    if a.human:
        h = pd.read_csv(a.human, dtype={"run_id": str, "assertion_id": str})[["run_id", "assertion_id", "passed"]]
        final = g.merge(h.rename(columns={"passed": "human"}), on=["run_id", "assertion_id"], how="left")
        swapped = final.human.notna()
        final.loc[swapped, "passed"] = final.loc[swapped, "human"].astype(int)
        final.loc[swapped, "grader"] = "human"
        out.append(f"{int(swapped.sum())} pairs graded by a person instead of the judge.\n")
        analyze(final.drop(columns="human"), a.baseline, "Final grades (person where the judge was replaced)", out, res)
        analyze(g, a.baseline, "Judge alone (does the conclusion depend on the swap?)", out, res)
    else:
        analyze(g, a.baseline, "Grades", out, res)
    if a.outputs:
        o = pd.DataFrame([json.loads(l) for l in Path(a.outputs).read_text().splitlines() if l.strip()])
        o["errored"] = o.error.fillna("").astype(bool)
        agg = o.groupby("arm").agg(runs=("run_id", "count"), errors=("errored", "sum"),
                                   model_calls=("model_calls", "mean"), cost_usd=("cost_usd", "mean"))
        out.append("## Execution\n")
        out.append(agg.round(3).to_string())
        out.append("")
    print("\n".join(out))
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=2, default=float))


if __name__ == "__main__":
    main()
