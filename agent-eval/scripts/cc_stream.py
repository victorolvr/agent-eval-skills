"""Shared helpers for running headless Claude Code (`claude -p`) and reading its stream-json events.

Imported by run_activation_cc.py, run_comparison_cc.py and grade.py; not meant to be run directly.
"""

from __future__ import annotations

import json
import os
import select
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

# hooks off: every `claude -p` is a new session, and user hooks (memory capture, notifications)
# would fire once per run and pollute whatever they write to
NO_HOOKS = json.dumps({"disableAllHooks": True})
NO_MCP = ["--strict-mcp-config", "--mcp-config", json.dumps({"mcpServers": {}})]


def build_cmd(prompt: str, *, model: str | None = None, no_mcp: bool = False,
              stream: bool = True, extra: list[str] | None = None) -> list[str]:
    cmd = ["claude", "-p", prompt, "--settings", NO_HOOKS]
    if stream:
        cmd += ["--output-format", "stream-json", "--verbose", "--include-partial-messages"]
    else:
        cmd += ["--output-format", "json"]
    if model:
        cmd += ["--model", model]
    if no_mcp:
        cmd += NO_MCP
    if extra:
        cmd += extra
    return cmd


def load_env_file(path: str | Path) -> dict[str, str]:
    """KEY=VALUE lines; `~` and $VARS are expanded so a provider file can point at local credentials."""
    env: dict[str, str] = {}
    for line in Path(path).expanduser().read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        env[key.strip()] = os.path.expanduser(os.path.expandvars(value))
    return env


def child_env(env_file: str | None = None) -> dict[str, str]:
    # CLAUDECODE blocks nesting `claude -p` inside a Claude Code session; the guard is for terminals
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
    # each run is a new session whose prompt differs from the last one by a per-session path, so ~17k tokens
    # are written to the cache every run; a 5-minute cache costs 1.25x input to write instead of 2x for 1 hour,
    # and replicas run back to back, so 5 minutes is enough (measured: US$ 0.091 vs 0.141 per warm run)
    env.setdefault("FORCE_PROMPT_CACHING_5M", "1")
    if env_file:
        env.update(load_env_file(env_file))
    return env


def claude_version() -> str:
    try:
        out = subprocess.run(["claude", "--version"], capture_output=True, text=True, timeout=30)
        return out.stdout.strip().split(" ")[0]
    except Exception:
        return ""


def stream_events(proc: subprocess.Popen, timeout: float):
    """Yield parsed JSON events from a stream-json process; raise TimeoutError past `timeout` seconds."""
    start = time.time()
    buffer = ""
    while True:
        if time.time() - start > timeout:
            raise TimeoutError
        if proc.poll() is not None:
            rest = proc.stdout.read()
            if rest:
                buffer += rest.decode("utf-8", errors="replace")
            for line in buffer.splitlines():
                event = _parse(line)
                if event is not None:
                    yield event
            return
        ready, _, _ = select.select([proc.stdout], [], [], 1.0)
        if not ready:
            continue
        chunk = os.read(proc.stdout.fileno(), 65536)
        if not chunk:
            continue
        buffer += chunk.decode("utf-8", errors="replace")
        while "\n" in buffer:
            line, buffer = buffer.split("\n", 1)
            event = _parse(line)
            if event is not None:
                yield event


def _parse(line: str):
    line = line.strip()
    if not line:
        return None
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        return None


def stop(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.kill()
        proc.wait()


@dataclass
class Usage:
    input: int = 0
    cache_write: int = 0
    cache_read: int = 0
    output: int = 0

    def add_message_start(self, usage: dict) -> None:
        self.input += usage.get("input_tokens", 0) or 0
        self.cache_write += usage.get("cache_creation_input_tokens", 0) or 0
        self.cache_read += usage.get("cache_read_input_tokens", 0) or 0

    def add_output(self, usage: dict) -> None:
        self.output += usage.get("output_tokens", 0) or 0

    def cost(self, prices: dict[str, float] | None) -> float | None:
        if not prices:
            return None
        return (self.input * prices["in"] + self.output * prices["out"]
                + self.cache_write * prices["cache_write"] + self.cache_read * prices["cache_read"]) / 1e6


def parse_prices(text: str | None) -> dict[str, float] | None:
    """'in,out,cache_write,cache_read' in USD per million tokens."""
    if not text:
        return None
    values = [float(x) for x in text.split(",")]
    if len(values) != 4:
        raise SystemExit("--prices takes four numbers: in,out,cache_write,cache_read (USD per million tokens)")
    return dict(zip(("in", "out", "cache_write", "cache_read"), values))


def skill_matches(target: str, name: str) -> bool:
    """Project skills are listed as `name`, plugin skills as `plugin:name`."""
    return name == target or name.endswith(":" + target)


def set_description(skill_md: Path, description: str) -> None:
    """Rewrite the `description` field of a SKILL.md frontmatter, keeping the other fields and the body."""
    import yaml

    text = skill_md.read_text()
    if not text.startswith("---"):
        raise ValueError(f"{skill_md} has no YAML frontmatter")
    _, front, body = text.split("---", 2)
    meta = yaml.safe_load(front) or {}
    meta["description"] = description
    new_front = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, width=10**9)
    skill_md.write_text(f"---\n{new_front}---{body}")


def build_catalog(dest: Path, skills_dir: str | None, *, include: list[str] | None = None,
                  exclude: list[str] | None = None, overrides: dict[str, str] | None = None) -> list[str]:
    """Copy skill folders into dest/.claude/skills, applying description overrides; return the copied names."""
    target = dest / ".claude" / "skills"
    target.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    if not skills_dir:
        return copied
    for folder in sorted(Path(skills_dir).expanduser().iterdir()):
        if not (folder / "SKILL.md").is_file():
            continue
        if include and folder.name not in include:
            continue
        if exclude and folder.name in exclude:
            continue
        shutil.copytree(folder, target / folder.name, dirs_exist_ok=True)
        copied.append(folder.name)
    for name, description in (overrides or {}).items():
        skill_md = target / name / "SKILL.md"
        if not skill_md.is_file():
            raise SystemExit(f"description override for '{name}', but that skill is not in the catalog")
        set_description(skill_md, description)
    return copied
