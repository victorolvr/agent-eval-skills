# /// script
# requires-python = ">=3.10"
# dependencies = ["pandas", "numpy", "scipy"]
# ///
"""Analyze activation runs: sensitivity and false alarm per configuration, paired effects, industry verdict.

Reads the CSV written by run_activation_cc.py (or any runner that writes the same columns: case_id, config,
replica, target_skill, needed, used, outcome; optional factor columns f_<name>).

Usage:
  uv run scripts/analyze_activation.py runs.csv [--baseline CONFIG] [--levels '{"description": ["current", "optimized"]}']
      [--configs configs.json] [--json out.json]

What it reports, and why:
  1. the two errors separately: sensitivity (used | needed) and false alarm (used | not needed), because a change
     can trade one for the other while a single pass rate stays flat;
  2. confidence intervals two ways: Wilson over runs (treats runs as independent, too narrow) and t over case
     means (respects that runs of the same case are correlated); trust the second;
  3. cell stability: how many case x config cells gave the same answer in every replica. When most do, more
     replicas add little and more cases add precision;
  4. paired effects: the difference between conditions computed inside each case, then a t interval across cases;
  5. the industry protocol's verdict on the same data (3 runs, 0.5 threshold, one pass rate) for comparison.
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

ERRORS = {1: "sensitivity (skill needed)", 0: "false alarm (skill not needed)"}
SHORT = {1: "sensitivity", 0: "false alarm"}


def wilson(k: float, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (math.nan, math.nan)
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (centre - half, centre + half)


def t_ci(values) -> tuple[float, float, float, int]:
    x = np.asarray([v for v in values if not pd.isna(v)], dtype=float)
    n = len(x)
    if n == 0:
        return (math.nan, math.nan, math.nan, 0)
    m = float(x.mean())
    if n < 2:
        return (m, math.nan, math.nan, n)
    h = float(stats.t.ppf(0.975, n - 1) * x.std(ddof=1) / math.sqrt(n))
    return (m, m - h, m + h, n)


def fmt(m, lo=None, hi=None, pct=True) -> str:
    f = (lambda v: f"{100 * v:+.1f}") if pct is True else (lambda v: f"{v:.3f}")
    if lo is None or pd.isna(lo):
        return f(m) if not pd.isna(m) else "n/a"
    return f"{f(m)} ({f(lo)} to {f(hi)})"


def rate(v) -> str:
    return "n/a" if pd.isna(v) else f"{v:.2f}"


def read_effect(m, lo, hi) -> str:
    if pd.isna(lo):
        return "too few cases for an interval"
    if lo > 0 or hi < 0:
        return "detected"
    bound = max(abs(lo), abs(hi))
    return f"not detected; rules out effects larger than {100 * bound:.0f} points"


def section_rates(d: pd.DataFrame, out: list, res: dict) -> None:
    out.append("## 1. Rates per configuration\n")
    out.append("| Config | Error | Runs | Cases | Rate | CI over runs (Wilson, too narrow) | CI over case means (use this) |")
    out.append("|---|---|---|---|---|---|---|")
    res["rates"] = []
    for (cfg, nec), g in d.groupby(["config", "needed"]):
        k, n = g.used.sum(), len(g)
        wl, wh = wilson(k, n)
        cm = g.groupby("case_id").used.mean()
        m, lo, hi, nc = t_ci(cm)
        out.append(f"| {cfg} | {SHORT[nec]} | {n} | {nc} | {k / n:.2f} | {wl:.2f} to {wh:.2f} | "
                   + (f"{lo:.2f} to {hi:.2f}" if not pd.isna(lo) else "n/a") + " |")
        res["rates"].append({"config": cfg, "needed": int(nec), "runs": int(n), "cases": nc, "rate": k / n,
                             "wilson": [wl, wh], "case_ci": [lo, hi]})
    out.append("")


def section_skills(d: pd.DataFrame, out: list) -> None:
    if d.target_skill.nunique() < 2:
        return
    out.append("## 2. Rates per skill (aggregates hide trade-offs between skills)\n")
    t = d.pivot_table(index=["target_skill", "needed"], columns="config", values="used", aggfunc="mean")
    configs = list(t.columns)
    out.append("| Skill | Error | " + " | ".join(configs) + " |")
    out.append("|---|---|" + "---|" * len(configs))
    for (skill, nec), row in t.sort_index(level=[0, 1], ascending=[True, False]).iterrows():
        out.append(f"| {skill} | {SHORT[nec]} | " + " | ".join(rate(row[c]) for c in configs) + " |")
    out.append("")


def section_cells(d: pd.DataFrame, out: list, res: dict) -> None:
    cells = d.groupby(["needed", "case_id", "config"]).used.agg(["mean", "count"]).reset_index()
    cells = cells[cells["count"] >= 2]
    if cells.empty:
        return
    out.append("## 3. Cell stability (are replicas adding information?)\n")
    out.append("| Error | Cells | Always 0 | Always 1 | Mixed |")
    out.append("|---|---|---|---|---|")
    res["cells"] = {}
    for nec, g in cells.groupby("needed"):
        z, o = (g["mean"] == 0).mean(), (g["mean"] == 1).mean()
        out.append(f"| {SHORT[nec]} | {len(g)} | {z:.0%} | {o:.0%} | {1 - z - o:.0%} |")
        res["cells"][int(nec)] = {"cells": len(g), "always0": z, "always1": o}
    const = ((cells["mean"] == 0) | (cells["mean"] == 1)).mean()
    out.append("")
    if const >= 0.5:
        out.append(f"{const:.0%} of the cells gave the same answer in every replica: the runs of a cell are close "
                   "to copies, so they cannot be counted as independent data (pseudoreplication), and more cases "
                   "will buy more precision than more replicas.\n")


def section_losses(d: pd.DataFrame, out: list) -> None:
    miss = d[(d.needed == 1) & (d.used == 0)]
    if miss.empty:
        return
    out.append("## 4. What happened instead, when the skill was needed and not used\n")
    for outcome, g in miss.groupby("outcome"):
        detail = ""
        if outcome == "other_skill":
            detail = ": " + ", ".join(f"{k} ({v})" for k, v in g.other_skill.value_counts().head(5).items())
        elif outcome == "first_action":
            detail = ": " + ", ".join(f"{k} ({v})" for k, v in g.first_action.value_counts().head(5).items())
        out.append(f"- {outcome}: {len(g)} runs{detail}")
    out.append("")


def paired_factor_effects(d: pd.DataFrame, factors: list[str], levels: dict, out: list, res: dict) -> None:
    out.append("## 5. Paired effects (difference inside each case, t interval across cases, in percentage points)\n")
    res["effects"] = []
    lv = {}
    for f in factors:
        values = sorted(d[f"f_{f}"].dropna().astype(str).unique())
        lv[f] = levels.get(f, values)
        if len(lv[f]) != 2:
            out.append(f"Factor {f} has {len(lv[f])} levels; only two-level factors are analyzed here.\n")
    factors = [f for f in factors if len(lv[f]) == 2]
    for nec in (1, 0):
        g = d[d.needed == nec]
        if g.empty:
            continue
        cell = g.groupby(["case_id"] + [f"f_{f}" for f in factors]).used.mean()

        def effect(f, fixed: dict | None = None):
            """per case: mean over the other factors' level combinations of rate(high) - rate(low)"""
            others = [o for o in factors if o != f and o not in (fixed or {})]
            per_case = []
            for case in g.case_id.unique():
                diffs = []
                for combo in itertools.product(*[lv[o] for o in others]):
                    key = dict(zip(others, combo)) | (fixed or {})
                    def at(level):
                        k = tuple([case] + [level if x == f else key[x] for x in factors])
                        return cell.get(k, np.nan)
                    diffs.append(at(lv[f][1]) - at(lv[f][0]))
                diffs = [x for x in diffs if not pd.isna(x)]
                per_case.append(np.mean(diffs) if diffs else np.nan)
            return np.array(per_case, dtype=float)

        out.append(f"**{ERRORS[nec]}**\n")
        out.append("| Effect | Difference (95% CI) | Cases | Reading |")
        out.append("|---|---|---|---|")
        for f in factors:
            m, lo, hi, n = t_ci(effect(f))
            out.append(f"| {f}: {lv[f][0]} -> {lv[f][1]} | {fmt(m, lo, hi)} | {n} | {read_effect(m, lo, hi)} |")
            res["effects"].append({"needed": nec, "effect": f, "mean": m, "ci": [lo, hi], "cases": n})
        for f, h in itertools.permutations(factors, 2):
            e_lo, e_hi = effect(f, {h: lv[h][0]}), effect(f, {h: lv[h][1]})
            for lev, e in ((lv[h][0], e_lo), (lv[h][1], e_hi)):
                m, lo, hi, n = t_ci(e)
                out.append(f"| {f} with {h} = {lev} | {fmt(m, lo, hi)} | {n} | {read_effect(m, lo, hi)} |")
            if f < h:
                m, lo, hi, n = t_ci(e_hi - e_lo)
                out.append(f"| interaction {f} x {h} (effect of {f} at {h}={lv[h][1]} minus at {lv[h][0]}) | "
                           f"{fmt(m, lo, hi)} | {n} | {read_effect(m, lo, hi)} |")
                res["effects"].append({"needed": nec, "effect": f"{f}x{h}", "mean": m, "ci": [lo, hi], "cases": n})
                if not pd.isna(lo) and (lo > 0 or hi < 0):
                    out.append(f"|  | interaction {f} x {h} detected: read the effect of each at the levels of the "
                               "other, not the average effect |  |  |")
        out.append("")


def paired_vs_baseline(d: pd.DataFrame, baseline: str, out: list, res: dict) -> None:
    out.append(f"## 5. Paired differences against `{baseline}` (inside each case, t interval across cases, in points)\n")
    out.append("| Config | Error | Difference (95% CI) | Cases | Reading |")
    out.append("|---|---|---|---|---|")
    res["effects"] = []
    t = d.groupby(["needed", "case_id", "config"]).used.mean().unstack("config")
    for cfg in [c for c in t.columns if c != baseline]:
        for nec in (1, 0):
            if nec not in t.index.get_level_values(0):
                continue
            diff = (t.loc[nec][cfg] - t.loc[nec][baseline]).to_numpy()
            m, lo, hi, n = t_ci(diff)
            out.append(f"| {cfg} | {SHORT[nec]} | {fmt(m, lo, hi)} | {n} | {read_effect(m, lo, hi)} |")
            res["effects"].append({"needed": nec, "effect": f"{cfg} - {baseline}", "mean": m, "ci": [lo, hi], "cases": n})
    out.append("")


def section_industry(d: pd.DataFrame, out: list, res: dict) -> None:
    if d.replica.max() < 3:
        return
    out.append("## 6. The industry protocol on the same data (first 3 runs, 0.5 threshold, one pass rate)\n")

    def verdicts(reps):
        r = d[d.replica.isin(reps)].groupby(["config", "target_skill", "case_id", "needed"]).used.mean().reset_index()
        r["passed"] = np.where(r.needed == 1, r.used > 0.5, r.used < 0.5)
        return r

    v = verdicts([1, 2, 3])
    out.append("| Config | Pass rate (protocol) | Sensitivity | False alarm |")
    out.append("|---|---|---|---|")
    res["industry"] = []
    for cfg, g in v.groupby("config"):
        dc = d[d.config == cfg]
        sens, fa = dc[dc.needed == 1].used.mean(), dc[dc.needed == 0].used.mean()
        out.append(f"| {cfg} | {g.passed.mean():.0%} | {rate(sens)} | {rate(fa)} |")
        res["industry"].append({"config": cfg, "pass_rate": float(g.passed.mean())})
    out.append("\nThe pass rate adds both errors: a change that raises one and lowers the other can leave it flat.\n")
    if d.replica.max() >= 6:
        w = verdicts([4, 5, 6])
        both = v.merge(w, on=["config", "target_skill", "case_id", "needed"], suffixes=("_a", "_b"))
        changed = (both.passed_a != both.passed_b).mean()
        out.append(f"Re-running the verdict with runs 4-6 instead of 1-3 changed {changed:.1%} of the case verdicts.\n")
        res["verdict_flip"] = float(changed)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs")
    ap.add_argument("--baseline", help="config to compare the others against (when there are no factor columns)")
    ap.add_argument("--levels", help='JSON with (low, high) level order per factor')
    ap.add_argument("--configs", help="configs.json used by the runner; its `levels` set the level order")
    ap.add_argument("--set", dest="only_set", help="analyze only this set (e.g. test)")
    ap.add_argument("--json", help="write the numbers to this file too")
    a = ap.parse_args()

    d = pd.read_csv(a.runs, dtype={"case_id": str, "config": str})
    if a.only_set:
        d = d[d["set"] == a.only_set]
    n_all = len(d)
    excluded = d[d.outcome.isin(["error", "unavailable"])]
    d = d[~d.outcome.isin(["error", "unavailable"])].copy()
    d["needed"] = d.needed.astype(int)
    d["used"] = d.used.astype(int)

    levels = {}
    if a.configs:
        levels = json.loads(Path(a.configs).read_text()).get("levels", {})
    if a.levels:
        levels.update(json.loads(a.levels))

    out = ["# Activation analysis\n",
           f"{len(d)} runs analyzed out of {n_all}; {d.case_id.nunique()} cases, {d.config.nunique()} configs, "
           f"up to {int(d.replica.max())} replicas. Excluded: "
           + (", ".join(f"{k} {v}" for k, v in excluded.outcome.value_counts().items()) or "none") + ".\n"]
    if "model" in d and d.model.nunique() > 0:
        out.append("Models seen: " + ", ".join(sorted(d.model.dropna().astype(str).unique())) + ".\n")
    if "cost_usd" in d and pd.to_numeric(d.cost_usd, errors="coerce").notna().any():
        out.append(f"Estimated cost: US$ {pd.to_numeric(d.cost_usd, errors='coerce').sum():.2f}.\n")
    res: dict = {"runs": len(d), "cases": int(d.case_id.nunique())}
    section_rates(d, out, res)
    section_skills(d, out)
    section_cells(d, out, res)
    section_losses(d, out)
    factors = [c[2:] for c in d.columns if c.startswith("f_") and d[c].notna().any() and d[c].astype(str).nunique() > 1]
    if factors:
        paired_factor_effects(d, factors, levels, out, res)
    elif a.baseline:
        paired_vs_baseline(d, a.baseline, out, res)
    section_industry(d, out, res)
    print("\n".join(out))
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=2, default=float))


if __name__ == "__main__":
    main()
