# /// script
# requires-python = ">=3.10"
# dependencies = ["pandas", "numpy"]
# ///
"""Monitor live agent telemetry with Statistical Process Control (SPC p-charts / Laney p'-charts).

Reads per-turn telemetry from JSONL or CSV (matching assets/otel_event_schema.json or snake_case/OTel aliases),
aggregates into time windows, estimates baseline variation, and separates routine common-cause noise from
special-cause drift (out-of-control points or sustained runs).

Usage:
  uv run scripts/analyze_drift.py telemetry.jsonl
      [--window D|W|H] [--baseline-end YYYY-MM-DD] [--min-n 20]
      [--target-skill order-status] [--group-by tenant_id|model|skill]
      [--no-laney] [--json out.json]

What it checks:
  - autonomous activation rate (overall or for --target-skill, restricted to autonomous/none turns)
  - tool error rate (turns with tool_errors > 0)
  - human escalation rate (escalated == 1)
  - user negative signal rate (user_negative == 1, if present)
  - online shadow-judge fail rate (online_judge_failed == 1, if present)
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

OTEL_ALIASES = {
    "gen_ai.response.model": "model",
    "gen_ai.request.model": "request_model",
    "agent.skill.name": "skill",
    "agent.skill.version": "skill_version",
    "agent.skill.invocation_mode": "invocation_mode",
    "agent.tool.calls": "tool_calls",
    "agent.tool.errors": "tool_errors",
    "agent.outcome.escalated": "escalated",
    "agent.outcome.user_negative": "user_negative",
    "tenant.id": "tenant_id",
}

D2_MOVING_RANGE_2 = 1.128


def load_telemetry(path: Path) -> pd.DataFrame:
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        raise SystemExit(f"empty telemetry file: {path}")
    if path.suffix.lower() == ".csv":
        df = pd.read_csv(path)
    else:
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
        df = pd.DataFrame(rows)
    df = df.rename(columns={k: v for k, v in OTEL_ALIASES.items() if k in df.columns and v not in df.columns})
    if "timestamp" not in df.columns:
        raise SystemExit("telemetry must include a 'timestamp' column")
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, errors="coerce")
    df = df.dropna(subset=["timestamp"]).sort_values("timestamp").reset_index(drop=True)
    if "skill" not in df:
        df["skill"] = "none"
    df["skill"] = df["skill"].fillna("none").astype(str)
    if "invocation_mode" not in df:
        df["invocation_mode"] = np.where(df["skill"] == "none", "none", "autonomous")
    df["invocation_mode"] = df["invocation_mode"].fillna("none").astype(str)
    for col in ("tool_calls", "tool_errors", "escalated", "user_negative"):
        if col in df:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)
    return df


def make_window_label(ts: pd.Series, freq: str) -> pd.Series:
    if freq == "H":
        return ts.dt.strftime("%Y-%m-%d %H:00")
    if freq == "W":
        # ISO week starting Monday
        return ts.dt.tz_convert(None).dt.to_period("W-SUN").apply(lambda p: p.start_time.strftime("%Y-%m-%d"))
    return ts.dt.strftime("%Y-%m-%d")


def two_prop_ci(k1: int, n1: int, k2: int, n2: int) -> tuple[float, float, float]:
    """Difference (p2 - p1) with 95% Wald interval (in rate units)."""
    if n1 == 0 or n2 == 0:
        return (math.nan, math.nan, math.nan)
    p1, p2 = k1 / n1, k2 / n2
    diff = p2 - p1
    se = math.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)
    h = 1.96 * se
    return (diff, diff - h, diff + h)


def longest_run(signs: list[int]) -> tuple[int, int]:
    """Return (max_run_len, direction) where direction is +1 (above) or -1 (below)."""
    best_len, best_dir = 0, 0
    cur_len, cur_dir = 0, 0
    for s in signs:
        if s == 0:
            cur_len, cur_dir = 0, 0
        elif s == cur_dir:
            cur_len += 1
        else:
            cur_len, cur_dir = 1, s
        if cur_len > best_len:
            best_len, best_dir = cur_len, cur_dir
    return best_len, best_dir


def evaluate_metric(
    df: pd.DataFrame,
    flag_col: str,
    *,
    window_freq: str,
    baseline_end: str | None,
    min_n: int,
    use_laney: bool,
) -> dict:
    sub = df.dropna(subset=[flag_col]).copy()
    sub["window"] = make_window_label(sub["timestamp"], window_freq)
    agg = sub.groupby("window")[flag_col].agg(k="sum", n="count").reset_index().sort_values("window")
    dropped = int((agg["n"] < min_n).sum())
    agg = agg[agg["n"] >= min_n].reset_index(drop=True)
    if len(agg) < 4:
        return {"status": "INSUFFICIENT_DATA", "windows": len(agg), "dropped": dropped}

    if baseline_end:
        base_mask = agg["window"] <= baseline_end
    else:
        split = max(2, len(agg) // 2)
        base_mask = pd.Series([i < split for i in range(len(agg))], index=agg.index)

    base = agg[base_mask]
    mon = agg[~base_mask]
    if len(base) < 2 or len(mon) < 1:
        return {"status": "INSUFFICIENT_DATA", "windows": len(agg), "dropped": dropped}

    p_bar = float(base["k"].sum() / base["n"].sum())
    agg["p"] = agg["k"] / agg["n"]

    # Avoid zero variance collapse when baseline rate is identically 0 or 1 (use Laplace smoothing for SE only)
    p_var = p_bar if 0.0 < p_bar < 1.0 else (base["k"].sum() + 0.5) / (base["n"].sum() + 1.0)
    agg["se_binom"] = np.sqrt(p_var * (1.0 - p_var) / agg["n"])

    sigma_z = 1.0
    if use_laney and len(base) >= 3:
        z_base = (base["k"] / base["n"] - p_bar) / np.sqrt(p_var * (1.0 - p_var) / base["n"])
        mr = np.abs(np.diff(z_base.to_numpy()))
        if len(mr) > 0:
            sigma_z = max(1.0, float(np.mean(mr) / D2_MOVING_RANGE_2))

    agg["ucl"] = np.minimum(1.0, p_bar + 3.0 * sigma_z * agg["se_binom"])
    agg["lcl"] = np.maximum(0.0, p_bar - 3.0 * sigma_z * agg["se_binom"])
    agg["phase"] = np.where(base_mask, "baseline", "monitor")
    agg["ooc"] = (agg["p"] > agg["ucl"]) | (agg["p"] < agg["lcl"])

    mon_rows = agg[agg["phase"] == "monitor"]
    ooc_mon = mon_rows[mon_rows["ooc"]]
    signs = [1 if p > p_bar else (-1 if p < p_bar else 0) for p in mon_rows["p"]]
    run_len, run_dir = longest_run(signs)

    alerts: list[str] = []
    if len(ooc_mon):
        pts = ", ".join(
            f"{r.window} ({r.p:.1%} vs [{r.lcl:.1%}, {r.ucl:.1%}], n={int(r.n)})"
            for r in ooc_mon.itertuples()
        )
        alerts.append(f"3-sigma breach in {len(ooc_mon)} monitor window(s): {pts}")
    if run_len >= 7:
        side = "above" if run_dir > 0 else "below"
        alerts.append(f"sustained run of {run_len} consecutive monitor windows {side} baseline ({p_bar:.1%})")

    diff, lo, hi = two_prop_ci(int(base["k"].sum()), int(base["n"].sum()), int(mon["k"].sum()), int(mon["n"].sum()))
    p_mon = float(mon["k"].sum() / mon["n"].sum())
    status = "SPECIAL_CAUSE" if alerts else "IN_CONTROL"
    return {
        "status": status,
        "baseline_windows": len(base),
        "monitor_windows": len(mon),
        "dropped_windows": dropped,
        "baseline_rate": p_bar,
        "monitor_rate": p_mon,
        "diff_pp": 100.0 * diff,
        "diff_ci_pp": [100.0 * lo, 100.0 * hi],
        "sigma_z": sigma_z,
        "alerts": alerts,
        "recent_windows": [
            {"window": r.window, "n": int(r.n), "rate": float(r.p), "lcl": float(r.lcl), "ucl": float(r.ucl), "ooc": bool(r.ooc)}
            for r in mon_rows.tail(10).itertuples()
        ],
    }


def analyze_slice(
    df: pd.DataFrame,
    label: str,
    *,
    target_skill: str | None,
    window_freq: str,
    baseline_end: str | None,
    min_n: int,
    use_laney: bool,
    out: list[str],
) -> dict:
    work = df.copy()
    metrics: list[tuple[str, pd.DataFrame, str]] = []

    auto = work[work["invocation_mode"].isin(["autonomous", "none"])].copy()
    if len(auto):
        if target_skill:
            auto["_act"] = (auto["skill"] == target_skill).astype(int)
            act_name = f"Autonomous activation ({target_skill})"
        else:
            auto["_act"] = (auto["skill"] != "none").astype(int)
            act_name = "Autonomous skill activation (any)"
        metrics.append((act_name, auto, "_act"))

    if "tool_errors" in work:
        work["_tool_err"] = (work["tool_errors"] > 0).astype(int)
        metrics.append(("Tool error rate", work, "_tool_err"))

    if "escalated" in work:
        work["_esc"] = (work["escalated"] > 0).astype(int)
        metrics.append(("Human escalation rate", work, "_esc"))

    if "user_negative" in work and work["user_negative"].notna().any():
        work["_neg"] = (work["user_negative"] > 0).astype(int)
        metrics.append(("User negative rate", work, "_neg"))

    if "online_judge_failed" in work and work["online_judge_failed"].notna().any():
        jdf = work.dropna(subset=["online_judge_failed"]).copy()
        jdf["_jfail"] = (pd.to_numeric(jdf["online_judge_failed"], errors="coerce") > 0).astype(int)
        metrics.append(("Shadow judge fail rate", jdf, "_jfail"))

    out.append(f"## {label} ({len(work)} turns)\n")
    out.append("| Metric | Baseline | Monitor | Shift (95% CI, pp) | Laney sigma_z | Status |")
    out.append("|---|---|---|---|---|---|")
    slice_res: dict = {"turns": len(work), "metrics": {}}
    alert_lines: list[str] = []

    for name, mdf, col in metrics:
        r = evaluate_metric(
            mdf, col, window_freq=window_freq, baseline_end=baseline_end, min_n=min_n, use_laney=use_laney,
        )
        slice_res["metrics"][name] = r
        if r["status"] == "INSUFFICIENT_DATA":
            out.append(f"| {name} | n/a | n/a | n/a | n/a | INSUFFICIENT DATA ({r['windows']} windows >= {min_n}) |")
            continue
        lo, hi = r["diff_ci_pp"]
        out.append(
            f"| {name} | {r['baseline_rate']:.1%} ({r['baseline_windows']}w) | "
            f"{r['monitor_rate']:.1%} ({r['monitor_windows']}w) | "
            f"{r['diff_pp']:+.1f} ({lo:+.1f} to {hi:+.1f}) | {r['sigma_z']:.2f} | **{r['status']}** |"
        )
        for msg in r["alerts"]:
            alert_lines.append(f"- **{name}:** {msg}")
    out.append("")
    if alert_lines:
        out.append("Special-cause signals (investigate before changing prompts; sample shifted windows for `agent-eval`):\n")
        out.extend(alert_lines)
        out.append("")
    else:
        out.append("No special-cause signal detected: fluctuations stay within control limits (avoid tampering).\n")
    return slice_res


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("telemetry", help="path to per-turn telemetry JSONL or CSV")
    ap.add_argument("--window", choices=("H", "D", "W"), default="D", help="aggregation window (default: D)")
    ap.add_argument("--baseline-end", help="last window label included in baseline (e.g. 2026-12-07)")
    ap.add_argument("--min-n", type=int, default=20, help="minimum turns per window (default: 20)")
    ap.add_argument("--target-skill", help="track autonomous activation for this specific skill")
    ap.add_argument("--group-by", help="optional column to slice by (e.g. tenant_id, model, skill)")
    ap.add_argument("--no-laney", action="store_true", help="use plain binomial 3-sigma limits without Laney adjustment")
    ap.add_argument("--json", help="write structured results to this JSON file")
    a = ap.parse_args()

    df = load_telemetry(Path(a.telemetry))
    out = [
        "# Production drift analysis (SPC)\n",
        f"Loaded {len(df)} turns from `{a.telemetry}` ({df.timestamp.min().strftime('%Y-%m-%d')} to "
        f"{df.timestamp.max().strftime('%Y-%m-%d')}); window `{a.window}`, min_n={a.min_n}, "
        f"Laney adjustment={'off' if a.no_laney else 'on'}.\n",
    ]
    res: dict = {"turns": len(df), "slices": {}}
    res["slices"]["overall"] = analyze_slice(
        df, "Overall", target_skill=a.target_skill, window_freq=a.window,
        baseline_end=a.baseline_end, min_n=a.min_n, use_laney=not a.no_laney, out=out,
    )
    if a.group_by:
        if a.group_by not in df.columns:
            raise SystemExit(f"--group-by column '{a.group_by}' not found in telemetry")
        for val, grp in df.groupby(a.group_by):
            label = f"{a.group_by} = {val}"
            res["slices"][label] = analyze_slice(
                grp, label, target_skill=a.target_skill, window_freq=a.window,
                baseline_end=a.baseline_end, min_n=a.min_n, use_laney=not a.no_laney, out=out,
            )

    print("\n".join(out))
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=2, default=float), encoding="utf-8")


if __name__ == "__main__":
    main()
