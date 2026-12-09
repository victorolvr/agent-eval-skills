# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scipy", "pandas"]
# ///
"""Size an evaluation by simulation: how many cases and replicas detect an effect of a given size?

The simulated analysis is the one this skill recommends: per case, the difference between the two conditions
(averaged over replicas), then a t test across cases. Power = share of simulated evaluations whose 95%
interval excludes zero.

Model (logit scale): p = b0 + effect * condition + u_case + v_cell, with
  u_case ~ N(0, sigma_case)  difficulty of the case, shared by every condition (cancels in a paired comparison)
  v_cell ~ N(0, sigma_cell)  case x condition interaction: the same case reacts differently to each condition
Replicas of a cell are Binomial draws around that cell's p. When sigma_cell is large, most cells sit at 0 or 1
and replicas stop adding information; only more cases do.

Usage:
  uv run scripts/power_sim.py --base 0.7 --effect-pp 10 --sigma-case 2.5 --sigma-cell 4
  uv run scripts/power_sim.py --pilot runs.csv --needed 1 --effect-pp 10       # base and spread from a pilot
  options: --cases 10,20,50,100  --replicas 1,3,5,10  --configs-per-level 1  --n-sim 500  --odds-ratio 1.5

--configs-per-level: in a 2^k factorial each level of a factor is seen in 2^(k-1) configurations whose
results are averaged inside the case; set it to 2^(k-1) to size the factorial (assumes no interactions).
"""

from __future__ import annotations

import argparse
import math

import numpy as np
import pandas as pd
from scipy import optimize, special, stats

NODES, WEIGHTS = np.polynomial.hermite_e.hermegauss(40)
WEIGHTS = WEIGHTS / WEIGHTS.sum()


def marginal(b: float, sigma: float) -> float:
    """E[logistic(b + Z*sigma)], Z ~ N(0,1)."""
    return float(np.sum(WEIGHTS * special.expit(b + sigma * NODES)))


def solve_intercept(base: float, sigma: float) -> float:
    return optimize.brentq(lambda b: marginal(b, sigma) - base, -60, 60)


def solve_effect(b0: float, sigma: float, pp: float) -> float:
    target = marginal(b0, sigma) + pp / 100
    if not 0 < target < 1:
        raise SystemExit(f"base + effect = {target:.2f} is outside (0, 1)")
    return optimize.brentq(lambda e: marginal(b0 + e, sigma) - target, -60, 60)


def fit_pilot(k: np.ndarray, n: np.ndarray) -> tuple[float, float]:
    """Random-intercept logistic fit by Gauss-Hermite marginal likelihood: returns (marginal base, sigma)."""
    def nll(theta):
        b, log_s = theta
        p = special.expit(b + math.exp(log_s) * NODES[None, :])
        lik = stats.binom.pmf(k[:, None], n[:, None], p) @ WEIGHTS
        return -np.sum(np.log(np.maximum(lik, 1e-300)))
    start = [special.logit(np.clip(k.sum() / n.sum(), 0.01, 0.99)), 0.0]
    res = optimize.minimize(nll, start, method="Nelder-Mead", options={"xatol": 1e-4, "fatol": 1e-6, "maxiter": 4000})
    b, log_s = res.x
    sigma = math.exp(log_s)
    return marginal(b, sigma), sigma


def power(n_cases, reps, m, b0, effect, s_case, s_cell, n_sim, rng) -> float:
    u = rng.normal(0, s_case, (n_sim, n_cases, 1, 1))
    v = rng.normal(0, s_cell, (n_sim, n_cases, 2, m))
    cond = np.array([0.0, 1.0]).reshape(1, 1, 2, 1)
    p = special.expit(b0 + effect * cond + u + v)
    y = rng.binomial(reps, p) / reps
    d = y[:, :, 1, :].mean(axis=2) - y[:, :, 0, :].mean(axis=2)
    mean, sd = d.mean(axis=1), d.std(axis=1, ddof=1)
    se = sd / math.sqrt(n_cases)
    t = np.divide(mean, se, out=np.zeros_like(mean), where=se > 0)
    # all differences identical and non-zero: the interval collapses and excludes zero
    t = np.where((se == 0) & (mean != 0), np.inf, t)
    return float(np.mean(np.abs(t) > stats.t.ppf(0.975, n_cases - 1)))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", type=float, help="rate in the current condition (e.g. sensitivity 0.7)")
    ap.add_argument("--effect-pp", type=float, help="effect to detect, in percentage points of that rate")
    ap.add_argument("--odds-ratio", type=float, help="effect as an odds ratio for one case (instead of --effect-pp)")
    ap.add_argument("--sigma-case", type=float)
    ap.add_argument("--sigma-cell", type=float)
    ap.add_argument("--pilot", help="runs.csv of a one-configuration pilot")
    ap.add_argument("--needed", type=int, choices=(0, 1), help="with --pilot: 1 sizes sensitivity, 0 false alarm")
    ap.add_argument("--cell-share", type=float,
                    help="with --pilot: share of the pilot's between-case variance that is case x condition; "
                         "a one-configuration pilot cannot tell, so by default two tables are printed, 0.5 and 1.0 "
                         "(the source study measured about 0.85 for sensitivity and 0.5 for false alarm)")
    ap.add_argument("--cases", default="10,20,50,100")
    ap.add_argument("--replicas", default="1,3,5,10")
    ap.add_argument("--configs-per-level", type=int, default=1)
    ap.add_argument("--n-sim", type=int, default=500)
    ap.add_argument("--seed", type=int, default=20261114)
    a = ap.parse_args()

    if a.pilot:
        d = pd.read_csv(a.pilot)
        d = d[~d.outcome.isin(["error", "unavailable"])]
        if a.needed is None:
            raise SystemExit("--pilot needs --needed 1 (sensitivity) or 0 (false alarm)")
        d = d[d.needed.astype(int) == a.needed]
        if d.config.nunique() > 1:
            raise SystemExit("the pilot should have one configuration; filter the file first")
        g = d.groupby("case_id").used.agg(["sum", "count"])
        base, s_total = fit_pilot(g["sum"].to_numpy(), g["count"].to_numpy())
        print(f"pilot: {len(g)} cases, {int(g['count'].sum())} runs, base rate {base:.2f}, "
              f"between-case SD {s_total:.2f} on the logit scale")
        if a.base is not None:
            base = a.base
        shares = [a.cell_share] if a.cell_share is not None else [0.5, 1.0]
        scenarios = [(s_total * math.sqrt(1 - c), s_total * math.sqrt(c), f"cell share {c}") for c in shares]
    else:
        if None in (a.base, a.sigma_case, a.sigma_cell):
            raise SystemExit("give --base, --sigma-case and --sigma-cell, or --pilot")
        base = a.base
        scenarios = [(a.sigma_case, a.sigma_cell, "")]

    cases = [int(x) for x in a.cases.split(",")]
    reps = [int(x) for x in a.replicas.split(",")]
    rng = np.random.default_rng(a.seed)
    for s_case, s_cell, label in scenarios:
        s_tot = math.hypot(s_case, s_cell)
        b0 = solve_intercept(base, s_tot)
        if a.odds_ratio:
            effect = math.log(a.odds_ratio)
            pp = 100 * (marginal(b0 + effect, s_tot) - base)
        elif a.effect_pp is not None:
            pp = a.effect_pp
            effect = solve_effect(b0, s_tot, pp)
        else:
            raise SystemExit("give --effect-pp or --odds-ratio")
        print(f"\n{label + ': ' if label else ''}detecting {pp:+.1f} points from a base of {base:.2f} (odds ratio "
              f"{math.exp(effect):.2f} for a single case), sigma_case {s_case:.2f}, sigma_cell {s_cell:.2f}, "
              f"{a.configs_per_level} config(s) per level, {a.n_sim} simulations per entry\n")
        print("| cases \\ replicas | " + " | ".join(str(r) for r in reps) + " |")
        print("|---|" + "---|" * len(reps))
        for n in cases:
            row = [power(n, r, a.configs_per_level, b0, effect, s_case, s_cell, a.n_sim, rng) for r in reps]
            print(f"| {n} | " + " | ".join(f"{p:.2f}" for p in row) + " |")
    print("\nPower of 0.8 or more is the usual target. Runs per condition = cases x replicas x configs per level.")


if __name__ == "__main__":
    main()
