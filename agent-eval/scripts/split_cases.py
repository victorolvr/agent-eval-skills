# /// script
# requires-python = ">=3.10"
# dependencies = ["pandas", "numpy"]
# ///
"""Split cases into fixed sets (default train 40% / validation 20% / test 40%), stratified and seeded.

Train is what you look at to rewrite a description or a prompt; validation picks among the rewrites; test is
kept unseen until the final measurement. Choosing on validation also tunes to validation, which is why the
test set exists.

Usage:
  uv run scripts/split_cases.py cases.csv --out cases_split.csv
      [--fractions 0.4,0.2,0.4] [--names train,validation,test] [--strata target_skill,needed,origin]
      [--group group_column] [--seed 1]

--group: cases sharing a value (paraphrases of one request, turns of one conversation) go to the same set,
so a near copy of a test case never sits in train.
"""

from __future__ import annotations

import argparse

import numpy as np
import pandas as pd


def allocate(n: int, fractions: list[float]) -> list[int]:
    """Largest-remainder rounding of n * fractions."""
    raw = [n * f for f in fractions]
    counts = [int(x) for x in raw]
    for i in sorted(range(len(raw)), key=lambda i: raw[i] - counts[i], reverse=True)[: n - sum(counts)]:
        counts[i] += 1
    return counts


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cases")
    ap.add_argument("--out", required=True)
    ap.add_argument("--fractions", default="0.4,0.2,0.4")
    ap.add_argument("--names", default="train,validation,test")
    ap.add_argument("--strata", default="target_skill,needed,origin")
    ap.add_argument("--group")
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()

    fractions = [float(x) for x in a.fractions.split(",")]
    names = a.names.split(",")
    if len(fractions) != len(names) or abs(sum(fractions) - 1) > 1e-9:
        raise SystemExit("--fractions must sum to 1 and match --names")
    d = pd.read_csv(a.cases, dtype=str)
    strata = [c for c in a.strata.split(",") if c in d.columns]
    unit = a.group if a.group else "case_id"
    units = d.groupby(unit, sort=True).first().reset_index()
    rng = np.random.default_rng(a.seed)
    assignment: dict[str, str] = {}
    small = []
    for key, g in units.groupby(strata, dropna=False) if strata else [("all", units)]:
        ids = g[unit].tolist()
        rng.shuffle(ids)
        counts = allocate(len(ids), fractions)
        if len(ids) < len(names):
            small.append((key, len(ids)))
        i = 0
        for name, c in zip(names, counts):
            for x in ids[i:i + c]:
                assignment[x] = name
            i += c
    d["set"] = d[unit].map(assignment)
    d.to_csv(a.out, index=False)
    print(f"{len(d)} cases, {len(units)} units ({unit}), seed {a.seed}, strata: {', '.join(strata) or 'none'}\n")
    print(d.groupby(strata + ["set"] if strata else ["set"]).size().unstack("set", fill_value=0)
          .reindex(columns=names, fill_value=0).to_string())
    if small:
        print(f"\n{len(small)} strata have fewer units than sets and are missing from some sets: {small[:5]}")


if __name__ == "__main__":
    main()
