"""Lay out one iteration of the skill's own tests the way skill-creator's viewer and aggregate_benchmark expect.

Usage: python evals/layout_for_viewer.py <workspace>/iteration-N
Reads outputs.jsonl, grades.csv and assertions.csv from the iteration folder; writes eval-<id>/<arm>/run-1/.
"""
import csv
import json
import shutil
import sys
from collections import defaultdict
from pathlib import Path

W = Path(sys.argv[1])
EVALS = Path(__file__).resolve().parent / "evals.json"
evals = {e["name"]: e for e in json.loads(EVALS.read_text())["evals"]}
runs = [json.loads(line) for line in (W / "outputs.jsonl").read_text().splitlines() if line.strip()]
grades = defaultdict(list)
if (W / "grades.csv").exists():
    for g in csv.DictReader(open(W / "grades.csv")):
        grades[g["run_id"]].append(g)
asr = {r["assertion_id"]: r["text"] for r in csv.DictReader(open(W / "assertions.csv"))}

for r in runs:
    case, arm = r["case_id"], r["arm"]
    e = evals[case]
    edir = W / f"eval-{e['id']}"
    run_dir = edir / arm / "run-1"
    out = run_dir / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    meta = json.dumps({"eval_id": e["id"], "eval_name": case, "prompt": e["prompt"],
                       "assertions": [asr[k] for k in sorted(asr) if k.startswith(case + "-")]},
                      ensure_ascii=False, indent=1)
    (edir / "eval_metadata.json").write_text(meta)
    (run_dir / "eval_metadata.json").write_text(meta)
    (out / "final_answer.md").write_text(r["output"] or f"(no answer: {r['error']})")
    art = Path(r.get("artifacts") or "")
    if art.is_dir():
        for f in art.rglob("*"):
            if f.is_file() and f.stat().st_size < 400_000:
                dest = out / f.relative_to(art)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dest)
    tools = defaultdict(int)
    for t in r.get("tools", []):
        tools[t] += 1
    exp = [{"text": asr[g["assertion_id"]], "passed": g["passed"] == "1", "evidence": g["evidence"]}
           for g in sorted(grades.get(r["run_id"], []), key=lambda g: g["assertion_id"])]
    passed = sum(x["passed"] for x in exp)
    (run_dir / "grading.json").write_text(json.dumps({
        "expectations": exp,
        "summary": {"passed": passed, "failed": len(exp) - passed, "total": len(exp),
                    "pass_rate": round(passed / len(exp), 3) if exp else 0},
        "execution_metrics": {"tool_calls": dict(tools), "total_tool_calls": len(r.get("tools", [])),
                              "total_steps": r["model_calls"], "errors_encountered": int(bool(r["error"])),
                              "output_chars": len(r["output"] or "")},
        "timing": {"executor_duration_seconds": r["duration_s"], "total_duration_seconds": r["duration_s"]},
    }, ensure_ascii=False, indent=1))
    (run_dir / "timing.json").write_text(json.dumps({"total_tokens": sum(r["usage"].values()),
                                                      "duration_ms": int(r["duration_s"] * 1000),
                                                      "total_duration_seconds": r["duration_s"]}))
print(f"{len(runs)} runs laid out under {W}")
