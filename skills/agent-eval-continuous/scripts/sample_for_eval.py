# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Sample production turns into a redacted, ready-to-label cases.csv for `agent-eval`.

Avoids selection bias by drawing two strata:
  - baseline: uniform random sample of eligible turns (keeps normal traffic and negatives represented)
  - failure:  high-signal turns with tool errors, human escalations, negative feedback, or failed shadow judge

Deduplicates normalized prompts, skips very short greetings, scrubs common structured PII patterns, and leaves
`needed` blank so a domain reviewer verifies every label before freezing the eval set.

Usage:
  uv run scripts/sample_for_eval.py turns.jsonl --out fresh_cases.csv
      [--n 40] [--failure-share 0.5] [--target-skill order-status]
      [--min-chars 12] [--seed 20261213] [--no-redact]
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
from pathlib import Path

PII_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("token", re.compile(r"\b(?:Bearer\s+[A-Za-z0-9._\-]{8,}|(?:sk|pk|ghp|gho|AIza)[A-Za-z0-9_\-]{8,})\b"), "[TOKEN]"),
    ("url_secret", re.compile(r"([?&](?:token|api_key|apikey|key|secret|auth)=)[^&\s]+", re.I), r"\1[TOKEN]"),
    ("email", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), "[EMAIL]"),
    ("cnpj", re.compile(r"\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b"), "[CNPJ]"),
    ("cpf", re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b"), "[CPF]"),
    ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[SSN]"),
    ("card", re.compile(r"\b(?:\d[ \-]?){13,19}\b"), "[CARD]"),
    ("phone", re.compile(r"(?:\+?\d{1,3}[\s\-]?)?(?:\(\d{2,3}\)|\b\d{2,3}\b)[\s\-]?\d{4,5}[\s\-]?\d{4}\b"), "[PHONE]"),
]

COLUMNS = [
    "case_id", "prompt", "target_skill", "needed", "origin", "group", "stratum", "source_turn_id", "pii_redactions",
]


def load_turns(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        raise SystemExit(f"empty turns file: {path}")
    if path.suffix.lower() == ".csv":
        with open(path, newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def is_truthy_int(value) -> bool:
    try:
        return float(value) > 0
    except (TypeError, ValueError):
        return str(value).strip().lower() in ("true", "yes", "1")


def is_failure(turn: dict) -> bool:
    return any(
        is_truthy_int(turn.get(col))
        for col in ("tool_errors", "escalated", "user_negative", "online_judge_failed", "abandoned")
    )


def normalize_prompt(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def redact_pii(text: str) -> tuple[str, int]:
    count = 0
    out = text
    for _, pattern, repl in PII_PATTERNS:
        out, n = pattern.subn(repl, out)
        count += n
    return out, count


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("turns", help="JSONL or CSV file of production turns (must include 'prompt')")
    ap.add_argument("--out", required=True, help="output cases.csv path compatible with agent-eval")
    ap.add_argument("--n", type=int, default=40, help="total cases to sample (default: 40)")
    ap.add_argument("--failure-share", type=float, default=0.5,
                    help="share of sample drawn from failure/escalation turns (default: 0.5)")
    ap.add_argument("--target-skill", help="override target_skill column for all sampled cases")
    ap.add_argument("--min-chars", type=int, default=12, help="skip prompts shorter than this (default: 12)")
    ap.add_argument("--seed", type=int, default=20261213)
    ap.add_argument("--no-redact", action="store_true", help="skip automated PII scrubbing (not recommended)")
    a = ap.parse_args()

    if not 0.0 <= a.failure_share <= 1.0:
        raise SystemExit("--failure-share must be between 0 and 1")

    raw = load_turns(Path(a.turns))
    seen: set[str] = set()
    eligible: list[dict] = []
    skipped_short = 0
    skipped_dup = 0

    for idx, turn in enumerate(raw):
        prompt = str(turn.get("prompt") or turn.get("request") or "").strip()
        if len(prompt) < a.min_chars:
            skipped_short += 1
            continue
        key = normalize_prompt(prompt)
        if key in seen:
            skipped_dup += 1
            continue
        seen.add(key)
        turn = dict(turn)
        turn["_prompt"] = prompt
        turn["_turn_id"] = str(turn.get("turn_id") or turn.get("id") or f"row-{idx + 1}")
        eligible.append(turn)

    rng = random.Random(a.seed)
    failures = [t for t in eligible if is_failure(t)]
    rng.shuffle(failures)

    want_fail = min(len(failures), int(round(a.n * a.failure_share)))
    picked_fail = failures[:want_fail]
    picked_ids = {t["_turn_id"] for t in picked_fail}

    # Baseline stratum draws uniformly from remaining eligible turns (preserving true traffic mix)
    pool_base = [t for t in eligible if t["_turn_id"] not in picked_ids]
    rng.shuffle(pool_base)
    want_base = min(len(pool_base), a.n - len(picked_fail))
    picked_base = pool_base[:want_base]

    combined = [(t, "failure") for t in picked_fail] + [(t, "baseline") for t in picked_base]
    rng.shuffle(combined)

    total_redactions = 0
    rows: list[dict] = []
    for i, (turn, stratum) in enumerate(combined, start=1):
        prompt = turn["_prompt"]
        redactions = 0
        if not a.no_redact:
            prompt, redactions = redact_pii(prompt)
            total_redactions += redactions
        skill = a.target_skill if a.target_skill is not None else str(turn.get("skill") or "")
        if skill == "none":
            skill = ""
        rows.append({
            "case_id": f"prod_{i:04d}",
            "prompt": prompt,
            "target_skill": skill,
            "needed": "",
            "origin": "real",
            "group": f"g_{i:04d}",
            "stratum": stratum,
            "source_turn_id": turn["_turn_id"],
            "pii_redactions": redactions,
        })

    out_path = Path(a.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    print(
        f"Sampled {len(rows)} cases -> {out_path} "
        f"(baseline: {len(picked_base)}, failure: {len(picked_fail)}; "
        f"from {len(raw)} turns, skipped {skipped_short} short and {skipped_dup} duplicate)."
    )
    print(f"Automated PII redactions applied: {total_redactions}.")
    print("Next step: a domain reviewer must check for free-text names/secrets and fill `needed` (1/0) before freezing.")


if __name__ == "__main__":
    main()
