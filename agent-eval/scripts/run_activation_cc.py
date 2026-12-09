# /// script
# requires-python = ">=3.10"
# dependencies = ["pyyaml"]
# ///
"""Measure skill activation in Claude Code: does the model read the target skill when a request needs it?

Each run sends one request to `claude -p` in a sandbox whose .claude/skills holds the catalog of one
configuration, watches the event stream and stops at the model's first decision. Nothing past the first
real action is executed. One CSV row per run, in the format analyze_activation.py reads.

Usage:
  uv run scripts/run_activation_cc.py --cases cases.csv --skills-dir path/.claude/skills \
      --replicas 3 --out runs.csv [--configs configs.json] [--set test] [--model ID] \
      [--prices 5,25,10,0.5 --budget-usd 5] [--max-runs 60] [--workers 4] [--no-mcp] [--env-file vertex.env]

cases.csv columns: case_id, prompt, target_skill, needed (1/0); optional: set, origin.
configs.json (optional; one config called "baseline" when absent):
  {"levels": {"description": ["current", "optimized"]},
   "configs": {"current": {"factors": {"description": "current"}},
               "optimized": {"factors": {"description": "optimized"},
                             "description_overrides": {"my-skill": "new description..."}}}}
  Per config, also: model, skills_dir, exclude_skills, include_skills, context_file.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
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
                       skill_matches, stop, stream_events)

# tools that only look around; the decision is still open while the model uses them
EXPLORE = {"Glob", "Grep", "LS", "Read", "ToolSearch"}

BASE_COLUMNS = ["run_id", "config", "case_id", "replica", "target_skill", "needed", "set", "origin", "used",
                "outcome", "other_skill", "first_action", "skills_read", "model_calls", "catalog_size",
                "input_tokens", "cache_write_tokens", "cache_read_tokens", "output_tokens", "cost_usd",
                "latency_s", "model", "claude_version", "started_at", "error"]


def reads_target(path: str, target: str) -> bool:
    return path.replace("\\", "/").rstrip("/").endswith(f"/{target}/SKILL.md")


def skill_of(path: str) -> str:
    parts = path.replace("\\", "/").rstrip("/").split("/")
    return parts[-2] if len(parts) >= 2 else ""


def run_one(prompt: str, target: str, sandbox: Path, *, model, no_mcp, env, timeout, max_calls) -> dict:
    """Run one request and classify the first decision about the target skill."""
    proc = subprocess.Popen(build_cmd(prompt, model=model, no_mcp=no_mcp), cwd=sandbox,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
    r = {"used": 0, "outcome": "", "other_skill": "", "first_action": "", "skills_read": [],
         "model_calls": 0, "catalog_size": "", "error": "", "model_seen": ""}
    usage = Usage()
    blocks: dict[int, dict] = {}
    message_tools: list[str] = []
    try:
        for ev in stream_events(proc, timeout):
            kind = ev.get("type")
            if kind == "system" and ev.get("subtype") == "init":
                catalog = ev.get("skills") or []
                r["catalog_size"] = len(catalog)
                r["model_seen"] = ev.get("model", "")
                if not any(skill_matches(target, s) for s in catalog):
                    r["outcome"] = "unavailable"
                    break
            elif kind == "stream_event":
                se = ev.get("event", {})
                t = se.get("type")
                if t == "message_start":
                    r["model_calls"] += 1
                    usage.add_message_start(se.get("message", {}).get("usage", {}))
                    message_tools = []
                    if r["model_calls"] > max_calls:
                        r["outcome"] = "max_calls"
                        r["model_calls"] -= 1
                        break
                elif t == "content_block_start":
                    cb = se.get("content_block", {})
                    if cb.get("type") == "tool_use":
                        name = cb.get("name", "")
                        # a real action that cannot be reading the skill: stop before it runs
                        if name not in EXPLORE and name not in ("Skill", "Bash"):
                            r["outcome"], r["first_action"] = "first_action", name
                            break
                        blocks[se.get("index")] = {"name": name, "json": ""}
                elif t == "content_block_delta":
                    d = se.get("delta", {})
                    if d.get("type") == "input_json_delta" and se.get("index") in blocks:
                        blocks[se["index"]]["json"] += d.get("partial_json", "")
                elif t == "content_block_stop" and se.get("index") in blocks:
                    b = blocks.pop(se["index"])
                    try:
                        inp = json.loads(b["json"] or "{}")
                    except json.JSONDecodeError:
                        inp = {}
                    name = b["name"]
                    if name == "Skill":
                        chosen = str(inp.get("skill", ""))
                        if skill_matches(target, chosen):
                            r["used"], r["outcome"] = 1, "used"
                        else:
                            r["outcome"], r["other_skill"] = "other_skill", chosen
                        break
                    if name == "Read":
                        path = str(inp.get("file_path", ""))
                        if reads_target(path, target):
                            r["used"], r["outcome"] = 1, "used"
                            break
                        if path.endswith("SKILL.md"):
                            r["skills_read"].append(skill_of(path))
                    if name == "Bash":
                        command = str(inp.get("command", ""))
                        if f"/{target}/SKILL.md" in command:
                            r["used"], r["outcome"] = 1, "used"
                        else:
                            r["outcome"], r["first_action"] = "first_action", "Bash"
                        break
                    message_tools.append(name)
                elif t == "message_delta":
                    usage.add_output(se.get("usage", {}))
                elif t == "message_stop" and not message_tools:
                    r["outcome"] = "text_only"
                    break
            elif kind == "result":
                if not r["outcome"]:
                    r["outcome"] = "text_only" if not ev.get("is_error") else "error"
                    if ev.get("is_error"):
                        r["error"] = str(ev.get("result", ""))[:300]
                break
        if not r["outcome"]:
            r["outcome"], r["error"] = "error", "stream ended without a decision"
    except TimeoutError:
        r["outcome"], r["error"] = "error", f"timeout after {timeout}s"
    finally:
        stop(proc)
    r["usage"] = usage
    r["skills_read"] = ";".join(dict.fromkeys(r["skills_read"]))
    return r


def load_configs(path: str | None) -> tuple[dict, dict]:
    if not path:
        return {"baseline": {"factors": {}}}, {}
    spec = json.loads(Path(path).read_text())
    return spec["configs"], spec.get("levels", {})


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cases", required=True)
    ap.add_argument("--skills-dir", required=True, help="folder with one subfolder per skill (the catalog)")
    ap.add_argument("--configs")
    ap.add_argument("--replicas", type=int, default=3)
    ap.add_argument("--set", dest="only_set", help="run only cases whose `set` column has this value")
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", help="default model; a config's own `model` wins")
    ap.add_argument("--context-file", help="file copied to the sandbox as CLAUDE.md (project instructions)")
    ap.add_argument("--max-model-calls", type=int, default=4)
    ap.add_argument("--timeout", type=float, default=180)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--no-mcp", action="store_true", help="start Claude Code without MCP servers")
    ap.add_argument("--env-file", help="extra environment, e.g. Vertex or Bedrock credentials")
    ap.add_argument("--prices", help="in,out,cache_write,cache_read in USD per million tokens")
    ap.add_argument("--budget-usd", type=float, help="stop scheduling runs past this estimated cost")
    ap.add_argument("--max-runs", type=int, help="hard cap on new runs in this call")
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()

    prices = parse_prices(a.prices)
    if a.budget_usd is not None and not prices:
        sys.exit("--budget-usd needs --prices to estimate cost")
    configs, levels = load_configs(a.configs)
    factor_names = sorted({f for c in configs.values() for f in c.get("factors", {})})
    columns = BASE_COLUMNS + [f"f_{f}" for f in factor_names]

    with open(a.cases, newline="", encoding="utf-8") as fh:
        cases = [row for row in csv.DictReader(fh)]
    if a.only_set:
        cases = [c for c in cases if c.get("set") == a.only_set]
    for c in cases:
        if not c.get("case_id") or not c.get("prompt") or not c.get("target_skill") or c.get("needed") not in ("0", "1"):
            sys.exit(f"case without case_id, prompt, target_skill or needed in 0/1: {c}")

    out = Path(a.out)
    done: set[str] = set()
    if out.exists():
        with open(out, newline="", encoding="utf-8") as fh:
            done = {row["run_id"] for row in csv.DictReader(fh)}
    else:
        with open(out, "w", newline="", encoding="utf-8") as fh:
            csv.DictWriter(fh, columns).writeheader()

    env = child_env(a.env_file)
    version = claude_version()
    tmp = tempfile.TemporaryDirectory(prefix="agent-eval-act-")
    sandboxes: dict[str, Path] = {}
    for name, cfg in configs.items():
        box = Path(tmp.name) / name
        build_catalog(box, cfg.get("skills_dir", a.skills_dir), include=cfg.get("include_skills"),
                      exclude=cfg.get("exclude_skills"), overrides=cfg.get("description_overrides"))
        context = cfg.get("context_file", a.context_file)
        if context:
            (box / "CLAUDE.md").write_text(Path(context).expanduser().read_text())
        sandboxes[name] = box

    # cells (case x config) in random order; the replicas of a cell run back to back, which keeps the
    # prompt cache warm and is why the order is randomized over cells and not over single runs
    cells = [(cfg, c) for cfg in configs for c in cases]
    random.Random(a.seed).shuffle(cells)

    lock = threading.Lock()
    spent = {"usd": 0.0, "runs": 0, "stopped": ""}

    def cell_job(cfg_name: str, case: dict) -> None:
        cfg = configs[cfg_name]
        model = cfg.get("model", a.model)
        for rep in range(1, a.replicas + 1):
            run_id = f"{cfg_name}|{case['case_id']}|{rep}"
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
            started = datetime.now(timezone.utc).isoformat(timespec="seconds")
            t0 = time.time()
            r = run_one(case["prompt"], case["target_skill"], sandboxes[cfg_name], model=model, no_mcp=a.no_mcp,
                        env=env, timeout=a.timeout, max_calls=a.max_model_calls)
            usage: Usage = r.pop("usage")
            cost = usage.cost(prices)
            row = {"run_id": run_id, "config": cfg_name, "case_id": case["case_id"], "replica": rep,
                   "target_skill": case["target_skill"], "needed": case["needed"], "set": case.get("set", ""),
                   "origin": case.get("origin", ""), "used": r["used"], "outcome": r["outcome"],
                   "other_skill": r["other_skill"], "first_action": r["first_action"], "skills_read": r["skills_read"],
                   "model_calls": r["model_calls"], "catalog_size": r["catalog_size"], "input_tokens": usage.input,
                   "cache_write_tokens": usage.cache_write, "cache_read_tokens": usage.cache_read,
                   "output_tokens": usage.output, "cost_usd": "" if cost is None else round(cost, 5),
                   "latency_s": round(time.time() - t0, 2), "model": r["model_seen"] or model or "",
                   "claude_version": version, "started_at": started, "error": r["error"]}
            for f in factor_names:
                row[f"f_{f}"] = cfg.get("factors", {}).get(f, "")
            with lock:
                spent["usd"] += cost or 0.0
                with open(out, "a", newline="", encoding="utf-8") as fh:
                    csv.DictWriter(fh, columns).writerow(row)
                print(f"{run_id}: {r['outcome']}" + (f" ({r['other_skill'] or r['first_action']})"
                      if r['other_skill'] or r['first_action'] else "")
                      + (f"  ~US$ {cost:.3f}" if cost is not None else ""), flush=True)

    try:
        with ThreadPoolExecutor(max_workers=a.workers) as pool:
            for future in [pool.submit(cell_job, cfg, c) for cfg, c in cells]:
                future.result()
    finally:
        tmp.cleanup()
    total = f", ~US$ {spent['usd']:.2f}" if prices else ""
    print(f"\n{spent['runs']} new runs{total}. {spent['stopped'] or 'All cells done.'}")
    if levels:
        print("factor levels (low, high):", json.dumps(levels))


if __name__ == "__main__":
    main()
