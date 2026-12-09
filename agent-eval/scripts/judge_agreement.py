# /// script
# requires-python = ">=3.10"
# dependencies = ["pandas", "numpy"]
# ///
"""Measure an LLM judge like a measuring instrument: agreement with a human reference and with itself.

Two steps:
  sample  draw a blind sheet of (run, assertion) pairs, stratified by arm, for a person to grade without seeing
          the judge's verdict or the arm. A separate key file keeps the mapping.
  score   compare the judge (round 1) with the person and with the judge's round 2: Cohen's kappa with a
          bootstrap interval, the judge's false alarm and miss rates, and where the disagreements concentrate.

Usage:
  uv run scripts/judge_agreement.py sample --grades grades.csv --outputs outputs.jsonl --assertions assertions.csv \
      --n 60 --sheet blind_sheet.csv --key blind_key.csv [--seed 1]
  (the person fills the `human_passed` column with 1 or 0)
  uv run scripts/judge_agreement.py score --grades grades.csv --sheet blind_sheet.csv --key blind_key.csv \
      [--criterion 0.61] [--boot 2000]

Repeatability needs a second judge round on the same runs: `grade.py --round 2 --only-runs <key run ids>`.
High repeatability with low agreement is a precise instrument that is biased; only the human reference shows it.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd


def kappa(x, y) -> float:
    x, y = np.asarray(x, dtype=int), np.asarray(y, dtype=int)
    po = float(np.mean(x == y))
    pe = float(np.mean(x) * np.mean(y) + (1 - np.mean(x)) * (1 - np.mean(y)))
    if pe == 1:
        return float("nan")
    return (po - pe) / (1 - pe)


def boot_kappa(x, y, n_boot: int, seed: int) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    x, y = np.asarray(x), np.asarray(y)
    vals = []
    for _ in range(n_boot):
        i = rng.integers(0, len(x), len(x))
        k = kappa(x[i], y[i])
        if not np.isnan(k):
            vals.append(k)
    return (float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))) if vals else (np.nan, np.nan)


def sample(a) -> None:
    g = pd.read_csv(a.grades, dtype=str)
    g = g[(g["round"] == "1") & (g.grader == "judge")]
    runs = {r["run_id"]: r for r in (json.loads(l) for l in Path(a.outputs).read_text().splitlines() if l.strip())}
    asr = pd.read_csv(a.assertions, dtype=str).set_index("assertion_id")
    arms = sorted(g.arm.unique())
    per_arm = a.n // len(arms)
    picked = pd.concat([grp.sample(n=min(per_arm, len(grp)), random_state=a.seed) for _, grp in g.groupby("arm")])
    picked = picked.sample(frac=1, random_state=a.seed).reset_index(drop=True)
    picked["pair_id"] = [f"m{i + 1:02d}" for i in range(len(picked))]
    sheet = pd.DataFrame({
        "pair_id": picked.pair_id,
        "request": [runs[r]["prompt"] for r in picked.run_id],
        "answer": [runs[r]["output"] for r in picked.run_id],
        "assertion": [asr.loc[x, "text"] for x in picked.assertion_id],
        "human_passed": "", "note": ""})
    sheet.to_csv(a.sheet, index=False)
    picked[["pair_id", "run_id", "assertion_id", "arm", "case_id"]].to_csv(a.key, index=False)
    print(f"{len(picked)} pairs ({', '.join(f'{k}: {v}' for k, v in picked.arm.value_counts().items())}) -> {a.sheet}")
    print(f"key (do not show to the grader) -> {a.key}")
    print("run ids for the judge's second round:", " ".join(sorted(picked.run_id.unique()))[:200], "...")


def score(a) -> None:
    key = pd.read_csv(a.key, dtype=str)
    sheet = pd.read_csv(a.sheet, dtype=str)[["pair_id", "human_passed"]]
    g = pd.read_csv(a.grades, dtype=str)
    g = g[g.grader == "judge"]
    d = key.merge(sheet, on="pair_id")
    d = d[d.human_passed.isin(["0", "1"])]
    for rnd in ("1", "2"):
        j = g[g["round"] == rnd][["run_id", "assertion_id", "passed"]].rename(columns={"passed": f"judge{rnd}"})
        d = d.merge(j, on=["run_id", "assertion_id"], how="left")
    d = d.dropna(subset=["judge1"])
    h, j1 = d.human_passed.astype(int).to_numpy(), d.judge1.astype(int).to_numpy()
    n = len(d)
    k = kappa(j1, h)
    lo, hi = boot_kappa(j1, h, a.boot, a.seed)
    out = [f"# Judge agreement ({n} pairs)\n", "| Measure | Value |", "|---|---|",
           f"| Agreement judge x human | {np.mean(j1 == h):.1%} ({int(np.sum(j1 == h))} of {n}) |",
           f"| Kappa judge x human | {k:.2f} (95% bootstrap CI {lo:.2f} to {hi:.2f}) |"]
    r2 = d.dropna(subset=["judge2"])
    k_rep = None
    if len(r2):
        x, y = r2.judge1.astype(int), r2.judge2.astype(int)
        k_rep = kappa(x, y)
        out.append(f"| Kappa judge x judge (repeatability) | {k_rep:.2f} ({int(np.sum(x == y))} of {len(r2)} same) |")
    else:
        out.append("| Kappa judge x judge (repeatability) | not measured: run grade.py --round 2 on the key's runs |")
    hp, hf = h == 1, h == 0
    out += [f"| Pairs the human passed | {np.mean(h):.1%} |", f"| Pairs the judge passed | {np.mean(j1):.1%} |",
            f"| Judge false alarm (human passed, judge failed) | {np.mean(j1[hp] == 0):.1%} ({int(np.sum(j1[hp] == 0))} of {int(hp.sum())}) |"
            if hp.any() else "| Judge false alarm | n/a |",
            f"| Judge miss (human failed, judge passed) | {np.mean(j1[hf] == 1):.1%} ({int(np.sum(j1[hf] == 1))} of {int(hf.sum())}) |"
            if hf.any() else "| Judge miss | n/a |", ""]
    if k >= a.criterion and lo >= a.criterion:
        verdict = f"meets the criterion ({a.criterion}) with the whole interval above it"
    elif k >= a.criterion:
        verdict = (f"point estimate meets the criterion ({a.criterion}) but the interval reaches {lo:.2f}; "
                   "the sample cannot confirm it")
    elif hi < a.criterion:
        verdict = f"fails the criterion ({a.criterion}): the whole interval is below it"
    else:
        verdict = (f"below the criterion ({a.criterion}) and the interval ({lo:.2f} to {hi:.2f}) does not settle it; "
                   "treating it as failing is the cautious reading")
    out.append(f"**Verdict:** {verdict}.\n")
    dis = d[j1 != h]
    if len(dis):
        direction = "judge stricter" if np.sum((j1 == 0) & (h == 1)) > np.sum((j1 == 1) & (h == 0)) else "judge more lenient"
        out.append(f"{len(dis)} disagreements ({direction} in most), on {dis.assertion_id.nunique()} assertions: "
                   + ", ".join(f"{x} ({c})" for x, c in dis.assertion_id.value_counts().items()) + ".")
        out.append("Read them before deciding: a systematic pattern (e.g. the judge requires the literal statement) is "
                   "fixed by rewriting those assertions or moving them to code or to a person; scattered disagreements "
                   "point at the reference as much as at the judge.\n")
    print("\n".join(out))
    if a.json:
        Path(a.json).write_text(json.dumps({"n": n, "kappa": k, "ci": [lo, hi], "repeatability": k_rep,
                                            "criterion": a.criterion, "disagreements": dis.assertion_id.tolist()}))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sample")
    s.add_argument("--grades", required=True)
    s.add_argument("--outputs", required=True)
    s.add_argument("--assertions", required=True)
    s.add_argument("--n", type=int, default=60)
    s.add_argument("--sheet", required=True)
    s.add_argument("--key", required=True)
    s.add_argument("--seed", type=int, default=1)
    c = sub.add_parser("score")
    c.add_argument("--grades", required=True)
    c.add_argument("--sheet", required=True)
    c.add_argument("--key", required=True)
    c.add_argument("--criterion", type=float, default=0.61)
    c.add_argument("--boot", type=int, default=2000)
    c.add_argument("--seed", type=int, default=1)
    c.add_argument("--json")
    a = ap.parse_args()
    {"sample": sample, "score": score}[a.cmd](a)


if __name__ == "__main__":
    main()
