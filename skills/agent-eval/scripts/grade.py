# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Grade run outputs against frozen assertions: regex assertions by code, the rest by an LLM judge.

The judge sees the request, the answer and the assertions, never the arm or condition, and grades each run in
an independent call with no tools. Supports multiple backends so you can run without Claude Code CLI (e.g. in
CI, Codex, or Antigravity) and judge with a different model family from the agent:

  - claude-cli (default): `claude -p` with tools disabled
  - openai:     OpenAI-compatible /chat/completions API (OpenAI, OpenRouter, LiteLLM, vLLM, Ollama)
  - anthropic:  Anthropic Messages API directly
  - gemini:     Google Gemini generateContent API directly
  - cmd:        any CLI command that reads the prompt from stdin and writes the response to stdout

Run it again with --round 2 on the same runs to measure the judge's repeatability (judge_agreement.py).

Usage:
  uv run scripts/grade.py --outputs outputs.jsonl --assertions assertions.csv --out grades.csv
      [--round 1] [--judge-backend claude-cli|openai|anthropic|gemini|cmd] [--judge-model ID]
      [--judge-base-url URL] [--judge-api-key-env VAR] [--judge-cmd "cmd ..."]
      [--workers 4] [--only-runs run_ids.txt] [--code-only] [--env-file FILE]

assertions.csv: assertion_id, case_id, grader (code|judge), text; for code: pattern (Python regex, searched
case-insensitively); optional polarity (positive|negative). A negative code assertion passes when the pattern is
absent; a negative judge assertion is written so that meeting it is passing ("the answer does not claim X").
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import shlex
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cc_stream import build_cmd, child_env  # noqa: E402

COLUMNS = ["run_id", "arm", "case_id", "replica", "assertion_id", "grader", "polarity", "round", "passed", "evidence"]
TEMPLATE = Path(__file__).resolve().parent.parent / "assets" / "judge_prompt.md"

DEFAULT_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com",
    "gemini": "https://generativelanguage.googleapis.com",
}

DEFAULT_KEY_ENVS = {
    "openai": ("OPENAI_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY",),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
}


def resolve_api_key(backend: str, env: dict[str, str], override_var: str | None, *, required: bool = True) -> str:
    candidates = (override_var,) if override_var else DEFAULT_KEY_ENVS[backend]
    for var in candidates:
        if var and env.get(var):
            return env[var]
    if not required:
        return ""
    names = " or ".join(v for v in candidates if v)
    raise RuntimeError(f"missing API key for backend '{backend}': set {names} (or pass --env-file)")


def http_post_json(url: str, payload: dict, headers: dict[str, str], timeout: float) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **headers}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"HTTP {exc.code} from {url}: {body}") from exc


def call_judge_backend(
    prompt: str,
    *,
    backend: str,
    model: str | None,
    base_url: str | None,
    api_key_env: str | None,
    judge_cmd: str | None,
    env: dict[str, str],
    timeout: float,
) -> str:
    if backend == "claude-cli":
        proc = subprocess.run(
            build_cmd(prompt, model=model, no_mcp=True, stream=False, extra=["--tools", ""]),
            capture_output=True, text=True, env=env, timeout=timeout, stdin=subprocess.DEVNULL,
        )
        if proc.returncode != 0 and not proc.stdout.strip():
            raise RuntimeError(f"claude-cli failed ({proc.returncode}): {proc.stderr.strip()[:200]}")
        return json.loads(proc.stdout).get("result", "")

    if backend == "cmd":
        if not judge_cmd:
            raise RuntimeError("--judge-cmd is required when --judge-backend=cmd")
        proc = subprocess.run(
            shlex.split(judge_cmd), input=prompt, capture_output=True, text=True, env=env, timeout=timeout,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"judge command failed ({proc.returncode}): {proc.stderr.strip()[:200]}")
        return proc.stdout

    if not model:
        raise RuntimeError(f"--judge-model is required for backend '{backend}'")

    root = (base_url or DEFAULT_BASE_URLS[backend]).rstrip("/")

    if backend == "openai":
        is_local = root.startswith(("http://localhost", "http://127.0.0.1"))
        key = resolve_api_key("openai", env, api_key_env, required=not is_local)
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        body = http_post_json(
            f"{root}/chat/completions",
            {"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0},
            headers,
            timeout,
        )
        return str(body["choices"][0]["message"]["content"])

    if backend == "anthropic":
        key = resolve_api_key("anthropic", env, api_key_env)
        body = http_post_json(
            f"{root}/v1/messages",
            {"model": model, "max_tokens": 4096, "temperature": 0, "messages": [{"role": "user", "content": prompt}]},
            {"x-api-key": key, "anthropic-version": "2023-06-01"},
            timeout,
        )
        return "".join(block.get("text", "") for block in body.get("content", []) if block.get("type") == "text")

    if backend == "gemini":
        key = resolve_api_key("gemini", env, api_key_env)
        body = http_post_json(
            f"{root}/v1beta/models/{model}:generateContent",
            {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0}},
            {"x-goog-api-key": key},
            timeout,
        )
        parts = body["candidates"][0]["content"].get("parts", [])
        return "".join(p.get("text", "") for p in parts)

    raise RuntimeError(f"unknown judge backend: {backend}")


def parse_verdicts(text: str, items: list[dict]) -> dict[str, tuple[int, str]]:
    verdicts = json.loads(text[text.index("["): text.rindex("]") + 1])
    got = {
        str(v["assertion_id"]): (1 if v["passed"] in (True, "true", 1) else 0, str(v.get("evidence", "")))
        for v in verdicts
    }
    if not all(it["assertion_id"] in got for it in items):
        missing = [it["assertion_id"] for it in items if it["assertion_id"] not in got]
        raise ValueError(f"missing assertion verdicts: {missing}")
    return got


def judge(run: dict, items: list[dict], *, backend, model, base_url, api_key_env, judge_cmd, env, timeout) -> dict[str, tuple[int, str]]:
    listing = "\n".join(f"- {it['assertion_id']}: {it['text']}" for it in items)
    prompt = TEMPLATE.read_text().format(request=run.get("prompt", ""), output=run["output"], assertions=listing)
    last_err: Exception | None = None
    for _ in range(2):
        try:
            text = call_judge_backend(
                prompt, backend=backend, model=model, base_url=base_url,
                api_key_env=api_key_env, judge_cmd=judge_cmd, env=env, timeout=timeout,
            )
            return parse_verdicts(text, items)
        except (ValueError, KeyError, json.JSONDecodeError, TypeError) as exc:
            last_err = exc
            continue
    raise RuntimeError(f"judge did not return a verdict for every assertion of {run['run_id']}: {last_err}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--outputs", required=True)
    ap.add_argument("--assertions", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--judge-backend", choices=("claude-cli", "openai", "anthropic", "gemini", "cmd"),
                    default="claude-cli",
                    help="how to invoke the LLM judge (default: claude-cli)")
    ap.add_argument("--judge-model", help="model id for the judge (required for openai, anthropic, gemini)")
    ap.add_argument("--judge-base-url", help="override API base URL (e.g. OpenRouter, LiteLLM, Ollama)")
    ap.add_argument("--judge-api-key-env", help="environment variable holding the API key")
    ap.add_argument("--judge-cmd", help="command for --judge-backend cmd (reads prompt on stdin, writes response to stdout)")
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
                verdicts = judge(
                    run, to_judge, backend=a.judge_backend, model=a.judge_model, base_url=a.judge_base_url,
                    api_key_env=a.judge_api_key_env, judge_cmd=a.judge_cmd, env=env, timeout=a.timeout,
                )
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
