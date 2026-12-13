# Multi-tenant & custom skills: governing shared catalogs

## Contents
- Why custom skills break naive production setups
- Three-layer defense for customer-defined skills
- Layer 1: structural lint at save time
- Layer 2: automated collision gate at publish time
- Layer 3: tenant-scoped telemetry and rollback
- Isolating blast radius in the runtime

## Why custom skills break naive production setups

In a single-team repo, one group owns every skill description. In a SaaS product (such as a customer-facing
commerce or support agent) where **tenants create custom skills alongside platform default skills**, Principle
4 of `agent-eval` (*"the catalog is the unit for activation"*) becomes a live production hazard:

- Tenant A writes a vague or pushy custom skill: *"Use this whenever the customer asks about products, prices,
  orders, or policies."*
- Suddenly, Tenant A's custom skill steals activation from the platform's default checkout, shipping, or
  order-tracking skills.
- Standard unit tests on the platform's default skills still pass (they never ran with Tenant A's catalog!),
  yet Tenant A's production conversion drops and escalations spike.

You cannot run a manual Level 2 factorial experiment for every customer edit. Instead, combine fast automated
gates with tenant-scoped SPC monitoring.

## Three-layer defense for customer-defined skills

| Layer | When it runs | Cost / latency | What it catches |
|---|---|---|---|
| **1. Structural lint** | On every save / draft | ~0 ms, $0 | Missing boundaries, overly generic triggers, oversized context, forbidden instructions |
| **2. Collision gate** | On publish / enable | Seconds, cents (API) | Custom skill hijacking platform default skills (or vice versa) in that tenant's catalog |
| **3. Tenant SPC monitoring** | Continuously in production | OTel telemetry | Real-traffic activation drop on core skills, tool-error or escalation spike for that tenant |

## Layer 1: structural lint at save time

Before running any LLM call, enforce cheap deterministic checks when a user saves a custom skill:

- **Explicit scope and non-scope:** require a clear description of *when to use* and *when NOT to use* the
  skill (e.g. explicitly excluding core platform flows the custom skill must not override).
- **Length and token budget:** cap description length and total `SKILL.md` tokens so one custom skill cannot
  crowd out the rest of the catalog.
- **No shadowing of reserved names or core tool protocols:** reject custom skills that reuse a default skill's
  name or instruct the model to ignore platform safety/routing rules.

## Layer 2: automated collision gate at publish time

Maintain a small, frozen **platform sentinel set** of ~15–25 real, anonymized requests covering your core
default skills (e.g. order lookup, checkout, refund, human handoff—3 to 5 strong requests per core skill).

When a tenant publishes or updates a custom skill:

1. **Assemble that tenant's actual catalog** (platform defaults + tenant's active custom skills + candidate
   skill).
2. **Run a lightweight activation-only check** (stop at the first skill-load decision, 1–3 replicas per
   sentinel request, using the production routing model via API—typically pennies per publish).
3. **Check two invariants:**
   - **Core protection (false alarm on sentinels):** does the candidate custom skill trigger on requests that
     belong to platform default skills? If it steals core triggers above your threshold (e.g. >10% of sentinel
     requests), warn or block publish and show the exact colliding requests so the tenant narrows the
     description.
   - **Basic reach (smoke sensitivity):** if the tenant provided 3–5 example requests that *should* trigger
     their custom skill, verify it activates on them; otherwise tell them the description is too narrow or
     shadowed by an existing skill.

This brings Level 1 of `agent-eval` directly into the product's publish button—fast enough for UX, strong
enough to prevent catalog hijacking.

## Layer 3: tenant-scoped telemetry and rollback

Even a clean publish gate cannot cover every phrasing a tenant's customers use. In production:

1. **Tag every turn span with `tenant_id`, `skill`, `skill_version`, and `catalog_hash`.**
2. **Run `analyze_drift.py --group-by tenant_id` (and `--group-by skill`)** on scheduled windows to catch
   tenants whose core-skill activation dropped or whose escalation/tool-error rate spiked after a custom-skill
   publish.
3. **Version and rollback per tenant:** keep immutable versions of each custom skill so a tenant (or support
   engineer) can roll back to the previous version in one click when SPC flags a regression.
4. **Feed colliding real turns back to the tenant:** anonymized turns where a custom skill fired and immediately
   escalated are the highest-leverage examples to help tenants tighten their skill descriptions.

## Isolating blast radius in the runtime

Telemetry and gates work best alongside two simple runtime guardrails:

- **Priority / tiering for critical flows:** if certain regulated or transactional flows (payments, auth,
  compliance opt-out) must never be hijacked by a custom skill, enforce them deterministically in code or
  give platform core skills explicit precedence over custom skills.
- **Canary / shadow mode for custom skills (optional at high scale):** before activating a new custom skill on
  100% of a large tenant's traffic, log what *would* have triggered in shadow routing or roll out to 10–20%
  of sessions while watching the tenant's escalation and tool-error rates.
