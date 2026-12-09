# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Grade run outputs against frozen assertions: regex assertions by code, the rest by an LLM judge.

The judge sees the request, the answer and the assertions, never the arm or condition, and grades each run in
an independent `claude -p` call with no tools. Run it again with --round 2 on the same runs to measure the
judge's repeatability (judge_agreement.py).

Usage:
  uv run scripts/grade.py --outputs outputs.jsonl --assertions assertions.csv --out grades.csv
      [--round 1] [--judge-model ID] [--workers 4] [--only-runs run_ids.txt] [--code-only] [--env-file FILE]

assertions.csv: assertion_id, case_id, grader (code|judge), text; for code: pattern (Python regex, searched
case-insensitively); optional polarity (positive|negative). A negative code assertion passes when the pattern is
absent; a negative judge assertion is written so that meeting it is passing ("the answer does not claim X").
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cc_stream import build_cmd, child_env  # noqa: E402

COLUMNS = ["run_id", "arm", "case_id", "replica", "assertion_id", "grader", "polarity", "round", "passed", "evidence"]
TEMPLATE = Path(__file__).resolve().parent.parent / "assets" / "judge_prompt.md"


def judge(run: dict, items: list[dict], *, model, env, timeout) -> dict[str, tuple[int, str]]:
    listing = "\n".join(f"- {it['assertion_id']}: {it['text']}" for it in items)
    prompt = TEMPLATE.read_text().format(request=run.get("prompt", ""), output=run["output"], assertions=listing)
    for _ in range(2):
        proc = subprocess.run(build_cmd(prompt, model=model, no_mcp=True, stream=False, extra=["--tools", ""]),
                              capture_output=True, text=True, env=env, timeout=timeout, stdin=subprocess.DEVNULL)
        try:
            text = json.loads(proc.stdout).get("result", "")
            verdicts = json.loads(text[text.index("["): text.rindex("]") + 1])
            got = {str(v["assertion_id"]): (1 if v["passed"] in (True, "true", 1) else 0, str(v.get("evidence", "")))
                   for v in verdicts}
            if all(it["assertion_id"] in got for it in items):
                return got
        except (ValueError, KeyError, json.JSONDecodeError, TypeError):
            continue
    raise RuntimeError(f"judge did not return a verdict for every assertion of {run['run_id']}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--outputs", required=True)
    ap.add_argument("--assertions", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--judge-model")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--timeout", type=float, default=300)
    ap.add_argument("--only-runs", help="file with one run_id per line (e.g. the runs in an agreement sample)")
    ap.add_argument("--code-only", action="store_true")
    ap.add_argument("--env-file")
    a = ap.parse_args()

    runs = [json.loads(line) for line in Path(a.outputs).read_text().splitlines() if line.strip()]
    if a.only_runs:
        keep = set(Path(a.only_runs).read_text().split())
        runs = [r for r in runs if r["run_id"] in keep]
    failed = [r["run_id"] for r in runs if r.get("error")]
    runs = [r for r in runs if not r.get("error")]
    with open(a.assertions, newline="", encoding="utf-8") as fh:
        assertions = list(csv.DictReader(fh))
    by_case: dict[str, list[dict]] = {}
    for it in assertions:
        it["grader"] = (it.get("grader") or "judge").strip()
        it["polarity"] = (it.get("polarity") or "positive").strip()
        by_case.setdefault(it["case_id"], []).append(it)

    out = Path(a.out)
    done: set[tuple] = set()
    if out.exists():
        with open(out, newline="", encoding="utf-8") as fh:
            done = {(r["run_id"], r["assertion_id"], r["round"]) for r in csv.DictReader(fh)}
    else:
        with open(out, "w", newline="", encoding="utf-8") as fh:
            csv.DictWriter(fh, COLUMNS).writeheader()
    lock = threading.Lock()
    env = child_env(a.env_file)
    problems: list[str] = []

    def write(rows):
        with lock, open(out, "a", newline="", encoding="utf-8") as fh:
            csv.DictWriter(fh, COLUMNS).writerows(rows)

    def job(run: dict) -> None:
        items = [it for it in by_case.get(run["case_id"], []) if (run["run_id"], it["assertion_id"], str(a.round)) not in done]
        if not items:
            return
        base = {"run_id": run["run_id"], "arm": run["arm"], "case_id": run["case_id"], "replica": run["replica"],
                "round": a.round}
        rows = []
        for it in [i for i in items if i["grader"] == "code"]:
            hit = re.search(it["pattern"], run["output"], re.I | re.S)
            passed = int(bool(hit)) if it["polarity"] == "positive" else int(not hit)
            rows.append(base | {"assertion_id": it["assertion_id"], "grader": "code", "polarity": it["polarity"],
                                "passed": passed, "evidence": hit.group(0)[:200] if hit else "not found"})
        to_judge = [i for i in items if i["grader"] == "judge"]
        if to_judge and not a.code_only:
            try:
                verdicts = judge(run, to_judge, model=a.judge_model, env=env, timeout=a.timeout)
                for it in to_judge:
                    passed, evidence = verdicts[it["assertion_id"]]
                    rows.append(base | {"assertion_id": it["assertion_id"], "grader": "judge",
                                        "polarity": it["polarity"], "passed": passed, "evidence": evidence[:300]})
            except Exception as exc:
                with lock:
                    problems.append(f"{run['run_id']}: {exc}")
        write(rows)
        print(f"{run['run_id']}: {len(rows)} grades", flush=True)

    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        list(pool.map(job, runs))
    if failed:
        print(f"\n{len(failed)} runs with an execution error were not graded: {failed[:5]}")
    if problems:
        print(f"\n{len(problems)} runs without a judge verdict (rerun to retry): {problems[:5]}")


if __name__ == "__main__":
    main()
