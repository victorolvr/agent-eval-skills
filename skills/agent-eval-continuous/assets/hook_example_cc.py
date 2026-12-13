#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Minimal privacy-first telemetry hook for coding agents (Claude Code, Codex, Antigravity).

Reads a hook event JSON from stdin, extracts ONLY non-sensitive metadata (skill name, invocation mode, tool
name, error flag, model, session id), strips all prompt text and file contents, and appends one JSONL record
that `scripts/analyze_drift.py` can read directly.

Optionally forwards an OpenTelemetry OTLP/HTTP JSON log record if AGENT_EVAL_OTLP_ENDPOINT is set (e.g.
http://localhost:4318/v1/logs), with a strict 200ms timeout so telemetry never stalls the agent.

Environment variables:
  AGENT_EVAL_TELEMETRY_FILE   Output JSONL path (default: ~/.local/share/agent-eval/telemetry.jsonl)
  AGENT_EVAL_OTLP_ENDPOINT    Optional OTLP/HTTP JSON endpoint (e.g. http://localhost:4318/v1/logs)
  AGENT_EVAL_ENVIRONMENT      Environment label (default: local)
  AGENT_EVAL_TENANT_ID        Optional tenant or team id (default: default)
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import urllib.request
import uuid
from pathlib import Path

SKILL_PATH_RE = re.compile(r"(?:^|[/\\])([^/\\]+)[/\\]SKILL\.md$", re.I)


def extract_skill(payload: dict) -> tuple[str, str]:
    """Return (skill_name, invocation_mode) from tool hook payload without retaining file or prompt text."""
    tool = str(payload.get("tool_name") or payload.get("tool") or "")
    tool_input = payload.get("tool_input") or payload.get("input") or {}
    if not isinstance(tool_input, dict):
        tool_input = {}

    if tool.lower() == "skill":
        name = str(tool_input.get("skill") or tool_input.get("name") or "unknown").strip()
        mode = "explicit" if payload.get("explicit") else "autonomous"
        return (name or "unknown", mode)

    if tool.lower() in ("read", "read_file", "view_file"):
        path = str(tool_input.get("file_path") or tool_input.get("path") or tool_input.get("Path") or "")
        match = SKILL_PATH_RE.search(path)
        if match:
            return (match.group(1), "autonomous")

    return ("none", "none")


def build_record(payload: dict) -> dict:
    skill, mode = extract_skill(payload)
    tool = str(payload.get("tool_name") or payload.get("tool") or "")
    tool_resp = payload.get("tool_response") or payload.get("response") or {}
    errored = bool(
        payload.get("is_error")
        or payload.get("error")
        or (isinstance(tool_resp, dict) and (tool_resp.get("is_error") or tool_resp.get("error")))
    )
    now = dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    return {
        "timestamp": now,
        "turn_id": str(payload.get("turn_id") or payload.get("tool_use_id") or uuid.uuid4().hex[:12]),
        "session_id": str(payload.get("session_id") or "unknown"),
        "environment": os.environ.get("AGENT_EVAL_ENVIRONMENT", "local"),
        "tenant_id": os.environ.get("AGENT_EVAL_TENANT_ID", "default"),
        "model": str(payload.get("model") or os.environ.get("AGENT_EVAL_MODEL", "unknown")),
        "skill": skill,
        "skill_version": str(payload.get("skill_version") or "unknown"),
        "skill_owner": "local" if skill != "none" else "none",
        "invocation_mode": mode,
        "tool_calls": 1 if tool else 0,
        "tool_errors": 1 if errored else 0,
        "tool_error_names": [tool] if (errored and tool) else [],
        "escalated": 0,
        "user_negative": 0,
    }


def forward_otlp(endpoint: str, record: dict) -> None:
    """Best-effort OTLP/HTTP JSON log export; never raises."""
    now_ns = str(int(dt.datetime.now(dt.timezone.utc).timestamp() * 1e9))
    attrs = [
        {"key": "agent.skill.name", "value": {"stringValue": record["skill"]}},
        {"key": "agent.skill.invocation_mode", "value": {"stringValue": record["invocation_mode"]}},
        {"key": "gen_ai.response.model", "value": {"stringValue": record["model"]}},
        {"key": "agent.tool.errors", "value": {"intValue": str(record["tool_errors"])}},
        {"key": "tenant.id", "value": {"stringValue": record["tenant_id"]}},
    ]
    body = {
        "resourceLogs": [{
            "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "agent-eval-hook"}}]},
            "scopeLogs": [{
                "scope": {"name": "agent-eval-continuous"},
                "logRecords": [{
                    "timeUnixNano": now_ns,
                    "severityText": "INFO",
                    "body": {"stringValue": "agent.turn.telemetry"},
                    "attributes": attrs,
                }],
            }],
        }]
    }
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=0.2):
            pass
    except Exception:
        pass


def main() -> None:
    raw = sys.stdin.read().strip()
    if not raw:
        return
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return
    if not isinstance(payload, dict):
        return

    record = build_record(payload)
    out_path = Path(
        os.environ.get("AGENT_EVAL_TELEMETRY_FILE", "~/.local/share/agent-eval/telemetry.jsonl")
    ).expanduser()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")

    endpoint = os.environ.get("AGENT_EVAL_OTLP_ENDPOINT", "").strip()
    if endpoint:
        forward_otlp(endpoint, record)


if __name__ == "__main__":
    main()
