# Continuous evaluation plan: <agent or platform name>

Date: <YYYY-MM-DD> · Owner: <who acts on alerts> · Maturity level: 1 / 2 / 3

## System and boundaries
- Runtime: <coding agent hooks / FastAPI / Node / WhatsApp commerce / etc.>
- Telemetry backend: <local JSONL / Grafana + OTLP / Datadog / Phoenix / Langfuse / ClickHouse>
- Privacy boundary: <what enters OTel metrics vs where raw turns live and for how long>

## Monitored metrics and slices
- Primary metrics: <autonomous activation rate per skill, tool error rate, human escalation rate, user negative rate>
- Slices: <model, skill, skill_version, tenant_id>
- Aggregation window: <daily / weekly> · Minimum turns per window: <e.g. 20>

## Triggers that start an offline `agent-eval` round (fixed upfront)
- [ ] SPC special cause: point outside 3-sigma (Laney-adjusted) limits or 7+ consecutive windows on one side of baseline
- [ ] Model or harness upgrade (run comparison + ablation before cutover)
- [ ] Catalog change (monitor changed skill + top neighbours for 7 days)
- [ ] Scheduled refresh: every <30 / 90> days

## Production -> Eval sampling loop
- Cadence: <monthly / bi-weekly>
- Sample size & strata: <e.g. 40 turns = 20 random baseline + 20 failures/escalations>
- PII scrubbing: automated pass (`sample_for_eval.py`) + human review during labeling
- Labeler(s): <who checks `needed` and expected outcomes>
- Set rotation: new cases enter `fresh`; any case opened for debugging moves to `tuning`

## Multi-tenant / custom skills (if applicable)
- Save-time lint rules: <scope + non-scope, token cap, reserved names>
- Publish collision gate: <sentinel set size, max allowed false-alarm rate on core skills>
- Rollback mechanism: <immutable skill versions per tenant>
