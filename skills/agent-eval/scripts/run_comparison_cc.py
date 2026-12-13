# /// script
# requires-python = ">=3.10"
# dependencies = ["pyyaml"]
# ///
"""Run the same cases under two or more arms in Claude Code (with x without a skill, old x new version, ...).

Each run gets a fresh sandbox with the arm's skill catalog and the case's input files, runs `claude -p` to the
end and stores the final answer. One JSON line per run, the input of grade.py.

Usage:
  uv run scripts/run_comparison_cc.py --cases cases.csv --arms arms.json --replicas 3 --out outputs.jsonl
      [--files-root DIR] [--artifacts DIR] [--max-runs 40] [--budget-usd 5] [--workers 3] [--no-mcp]
      [--env-file vertex.env] [--model ID] [--max-model-calls 20] [--timeout 600]

cases.csv: case_id, prompt; optional: files (paths relative to --files-root, separated by ;), set.
arms.json:
  {"arms": {"without_skill": {"skills_dir": null},
            "with_skill": {"skills_dir": "path/.claude/skills", "include_skills": ["my-skill"], "pin": "my-skill"}}}
  Per arm, also: description_overrides, exclude_skills, model, context_file, tools ("Read,Grep,WebSearch"),
  append_system_prompt, cli_args (extra `claude` flags, e.g. ["--permission-mode", "auto"] for agentic tasks that
  must run commands; headless runs otherwise deny every tool that needs approval). `pin` invokes the skill as /my-skill, so the comparison measures execution only and
  not whether the model would have chosen the skill (that is the activation question, measured apart).
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cc_stream import (Usage, build_catalog, build_cmd, child_env, claude_version, parse_prices,  # noqa: E402
                       stop, stream_events)


def run_one(prompt: str, sandbox: Path, *, model, no_mcp, env, timeout, max_calls, extra, prices) -> dict:
    proc = subprocess.Popen(build_cmd(prompt, model=model, no_mcp=no_mcp, extra=extra), cwd=sandbox,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
    r = {"output": "", "tools": [], "skills_used": [], "model_calls": 0, "cost_usd": None, "error": "", "model": ""}
    usage = Usage()
    blocks: dict[int, dict] = {}
    try:
        for ev in stream_events(proc, timeout):
            kind = ev.get("type")
            if kind == "system" and ev.get("subtype") == "init":
                r["model"] = ev.get("model", "")
            elif kind == "stream_event":
                se = ev.get("event", {})
                t = se.get("type")
                if t == "message_start":
                    r["model_calls"] += 1
                    usage.add_message_start(se.get("message", {}).get("usage", {}))
                    if r["model_calls"] > max_calls:
                        r["error"] = f"stopped at {max_calls} model calls"
                        r["model_calls"] -= 1
                        break
                elif t == "content_block_start" and se.get("content_block", {}).get("type") == "tool_use":
                    blocks[se.get("index")] = {"name": se["content_block"].get("name", ""), "json": ""}
                elif t == "content_block_delta" and se.get("index") in blocks:
                    d = se.get("delta", {})
                    if d.get("type") == "input_json_delta":
                        blocks[se["index"]]["json"] += d.get("partial_json", "")
                elif t == "content_block_stop" and se.get("index") in blocks:
                    b = blocks.pop(se["index"])
                    r["tools"].append(b["name"])
                    try:
                        inp = json.loads(b["json"] or "{}")
                    except json.JSONDecodeError:
                        inp = {}
                    if b["name"] == "Skill":
                        r["skills_used"].append(str(inp.get("skill", "")))
                    elif b["name"] == "Read" and str(inp.get("file_path", "")).endswith("/SKILL.md"):
                        r["skills_used"].append(Path(inp["file_path"]).parent.name)
                elif t == "message_delta":
                    usage.add_output(se.get("usage", {}))
            elif kind == "result":
                r["output"] = ev.get("result", "") or ""
                r["cost_usd"] = ev.get("total_cost_usd")
                if ev.get("is_error"):
                    r["error"] = str(ev.get("result", ""))[:300] or "error result"
                break
        else:
            if not r["error"]:
                r["error"] = "stream ended without a result"
    except TimeoutError:
        r["error"] = f"timeout after {timeout}s"
    finally:
        stop(proc)
    if r["cost_usd"] is None:
        r["cost_usd"] = usage.cost(prices)
    r["usage"] = {"input": usage.input, "cache_write": usage.cache_write, "cache_read": usage.cache_read,
                  "output": usage.output}
    r["skills_used"] = list(dict.fromkeys(r["skills_used"]))
    return r


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cases", required=True)
    ap.add_argument("--arms", required=True)
    ap.add_argument("--replicas", type=int, default=3)
    ap.add_argument("--out", required=True)
    ap.add_argument("--set", dest="only_set")
    ap.add_argument("--files-root", default=".")
    ap.add_argument("--artifacts", help="copy each run's sandbox (minus .claude) here, to grade files it wrote")
    ap.add_argument("--model")
    ap.add_argument("--max-model-calls", type=int, default=20)
    ap.add_argument("--timeout", type=float, default=600)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--no-mcp", action="store_true")
    ap.add_argument("--env-file")
    ap.add_argument("--prices", help="in,out,cache_write,cache_read per million tokens; only used for runs cut short")
    ap.add_argument("--budget-usd", type=float)
    ap.add_argument("--max-runs", type=int)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()

    arms = json.loads(Path(a.arms).read_text())["arms"]
    with open(a.cases, newline="", encoding="utf-8") as fh:
        cases = [row for row in csv.DictReader(fh)]
    if a.only_set:
        cases = [c for c in cases if c.get("set") == a.only_set]
    out = Path(a.out)
    done = set()
    if out.exists():
        done = {json.loads(line)["run_id"] for line in out.read_text().splitlines() if line.strip()}
    env = child_env(a.env_file)
    version = claude_version()
    prices = parse_prices(a.prices)

    cells = [(arm, c) for arm in arms for c in cases]
    random.Random(a.seed).shuffle(cells)
    lock = threading.Lock()
    spent = {"usd": 0.0, "runs": 0, "stopped": ""}

    def cell_job(arm_name: str, case: dict) -> None:
        arm = arms[arm_name]
        for rep in range(1, a.replicas + 1):
            run_id = f"{arm_name}|{case['case_id']}|{rep}"
            if run_id in done:
                continue
            with lock:
                if spent["stopped"]:
                    return
                if a.max_runs is not None and spent["runs"] >= a.max_runs:
                    spent["stopped"] = f"max runs ({a.max_runs}) reached"
                    return
                if a.budget_usd is not None and spent["usd"] >= a.budget_usd:
                    spent["stopped"] = f"budget (US$ {a.budget_usd}) reached"
                    return
                spent["runs"] += 1
            with tempfile.TemporaryDirectory(prefix="agent-eval-cmp-") as tmp:
                box = Path(tmp)
                build_catalog(box, arm.get("skills_dir"), include=arm.get("include_skills"),
                              exclude=arm.get("exclude_skills"), overrides=arm.get("description_overrides"))
                if arm.get("context_file"):
                    (box / "CLAUDE.md").write_text(Path(arm["context_file"]).expanduser().read_text())
                for rel in filter(None, (case.get("files") or "").split(";")):
                    src = Path(a.files_root) / rel.strip()
                    dst = box / Path(rel.strip()).name
                    shutil.copytree(src, dst) if src.is_dir() else shutil.copy2(src, dst)
                extra = []
                if arm.get("tools") is not None:
                    extra += ["--tools", arm["tools"]]
                if arm.get("append_system_prompt"):
                    extra += ["--append-system-prompt", arm["append_system_prompt"]]
                extra += arm.get("cli_args", [])
                prompt = f"/{arm['pin']} {case['prompt']}" if arm.get("pin") else case["prompt"]
                started = datetime.now(timezone.utc).isoformat(timespec="seconds")
                t0 = time.time()
                r = run_one(prompt, box, model=arm.get("model", a.model), no_mcp=a.no_mcp, env=env,
                            timeout=a.timeout, max_calls=a.max_model_calls, extra=extra, prices=prices)
                art = ""
                if a.artifacts:
                    dest = Path(a.artifacts) / run_id.replace("|", "__")
                    shutil.copytree(box, dest, ignore=shutil.ignore_patterns(".claude"), dirs_exist_ok=True)
                    art = str(dest)
            row = {"run_id": run_id, "arm": arm_name, "case_id": case["case_id"], "replica": rep,
                   "set": case.get("set", ""), "prompt": case["prompt"], "output": r["output"], "tools": r["tools"],
                   "skills_used": r["skills_used"], "model_calls": r["model_calls"], "cost_usd": r["cost_usd"],
                   "usage": r["usage"], "duration_s": round(time.time() - t0, 1), "model": r["model"],
                   "claude_version": version, "started_at": started, "artifacts": art, "error": r["error"]}
            with lock:
                spent["usd"] += r["cost_usd"] or 0.0
                with open(out, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                cost = f"  US$ {r['cost_usd']:.3f}" if r["cost_usd"] is not None else ""
                print(f"{run_id}: {'ERROR ' + r['error'] if r['error'] else 'ok'}{cost}", flush=True)

    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        for future in [pool.submit(cell_job, arm, c) for arm, c in cells]:
            future.result()
    print(f"\n{spent['runs']} new runs, US$ {spent['usd']:.2f} (list price as reported by Claude Code). "
          f"{spent['stopped'] or 'All cells done.'}")


if __name__ == "__main__":
    main()
