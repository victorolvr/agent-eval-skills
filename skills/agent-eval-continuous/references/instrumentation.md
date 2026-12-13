# Instrumentation: hooks and OpenTelemetry

## Contents
- Privacy boundary: telemetry vs traces
- What to capture (the minimal event contract)
- Coding agents: lifecycle hooks
- Production agent backends: OpenTelemetry middleware
- Exporting to `analyze_drift.py`

## Privacy boundary: telemetry vs traces

Split observability into two planes from day one:

| Plane | Contains | Retention & access | Used for |
|---|---|---|---|
| **Telemetry (metrics & structured events)** | skill name & version, autonomous vs explicit trigger, model id, tenant id (hashed/internal), tool names & error flags, escalation flag, latency, token counts, cost | Wide team access, long retention (months) | SPC drift monitoring, adoption, cost, neighbor impact |
| **Raw conversation traces** | user text, tool arguments/outputs, model response | Restricted access, short retention, PII-governed | Sampling into redacted `cases.csv` for `agent-eval` |

Never put raw prompt text, file contents, phone numbers, emails, or customer names into OpenTelemetry metric
labels or high-cardinality span attributes. Uber's internal skill platform handles ~1M skill invocations/month
with this exact rule: hooks emit usage and trajectory metadata with zero prompt or file content.

## What to capture (the minimal event contract)

Use `assets/otel_event_schema.json` as the canonical schema. Align attribute names with OpenTelemetry GenAI
semantic conventions (`gen_ai.*`) plus a small `agent.skill.*` namespace for Agent Skills:

- **Identity & context:** `timestamp`, `turn_id`, `session_id`, `environment`, `tenant_id` (optional, for
  multi-tenant apps), `app_version` / `git_sha`.
- **Model & catalog:** `gen_ai.request.model`, `gen_ai.response.model` (important: providers sometimes resolve
  an alias to a newer snapshot), `agent.catalog.hash`, `agent.catalog.size`.
- **Skill decision:** `agent.skill.name` (or `"none"`), `agent.skill.version`, `agent.skill.invocation_mode`
  (`"autonomous"` | `"explicit"` | `"forced"` | `"none"`), `agent.skill.candidate_count`.
- **Execution & outcome signals:** `agent.tool.calls`, `agent.tool.errors`, `agent.tool.error_names`,
  `agent.outcome.escalated` (handed off to a human), `agent.outcome.user_feedback` (`"positive"` | `"negative"`
  | `"none"`), `agent.outcome.abandoned` (user dropped or retried immediately).
- **Cost & latency:** `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`,
  `gen_ai.usage.cache_read_tokens`, `agent.latency_ms`, `agent.cost_usd`.

The flat JSONL/CSV projection used by `scripts/analyze_drift.py` is simply one row per turn with these fields
(dotted names or snake_case equivalents both work).

## Coding agents: lifecycle hooks

In CLI/IDE agents (Claude Code, Codex, Antigravity), lifecycle hooks intercept events without modifying the
agent runtime:

- **`PostToolUse` (or tool completion hook):** check whether the tool call loaded a skill (e.g. `Skill` tool or
  `Read` of a `SKILL.md`), track tool errors, and append a lightweight JSON record.
- **`Stop` / `SessionEnd` hook:** flush one summarized turn/session record with skill loaded, tool call count,
  error count, and duration.
- **Keep hooks fast and non-blocking:** write asynchronously to a local append-only JSONL file (e.g.
  `~/.local/share/agent-eval/telemetry.jsonl`) or send to a local OTLP collector on localhost with a short
  timeout (<200 ms). Never let telemetry break or stall the user's session.

See `assets/hook_example_cc.py` for a working, privacy-safe reference hook that strips all prompt and file
content before logging.

## Production agent backends: OpenTelemetry middleware

For custom agent platforms (FastAPI, Node/TypeScript, LangGraph, Deep Agents, WhatsApp/chat commerce bots),
instrument the single orchestrator boundary where every turn executes:

1. **Wrap each agent turn in a root span** (`agent.turn`) carrying `tenant_id`, `app_version`,
   `agent.catalog.hash`, and `gen_ai.request.model`.
2. **Record a child span or span event when a skill loads** (`agent.skill.load`) with `agent.skill.name`,
   `agent.skill.version`, and `agent.skill.invocation_mode`. Distinguish autonomous model selection from
   explicit user commands or platform-forced skills—only autonomous loads reflect routing quality.
3. **Wrap each tool call in a child span** (`agent.tool.call`) recording `tool.name`, `status` (`ok` / `error`),
   and normalized error category (timeout, validation, auth, rate_limit).
4. **Attach downstream outcome events asynchronously** using `turn_id` / `session_id`: human handoff/escalation,
   customer thumbs-down, repeated message within 30s, or checkout completion. Outcome signals often arrive
   seconds or minutes after the LLM response finishes—join them by `turn_id`.
5. **Export via OTLP** to whatever stack you already run (Grafana Tempo/Loki/ClickHouse, Datadog, Arize
   Phoenix, Langfuse, Honeycomb). Keep the attributes vendor-neutral so switching backends never breaks your
   analysis scripts.

## Exporting to `analyze_drift.py`

Any backend that can export one row per turn as CSV or JSONL works with `scripts/analyze_drift.py`:

```json
{"timestamp":"2026-12-01T14:22:10Z","turn_id":"t-901","tenant_id":"t_04","model":"claude-sonnet-5-5","skill":"order-status","skill_version":"1.2.0","invocation_mode":"autonomous","tool_calls":2,"tool_errors":0,"escalated":0,"user_negative":0,"latency_ms":1840,"cost_usd":0.0042}
```

Start with local JSONL at Level 1. Move to an OTLP pipeline at Level 2+. The schema and analysis stay identical.
