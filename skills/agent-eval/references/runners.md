# Runners: running the cases, in Claude Code or any other harness

## Contents
- Data contract
- The Claude Code runners
- Cost
- Other providers (Vertex, Bedrock)
- Writing a runner for another harness
- Safety

## Data contract

Every analysis script reads plain files. Any runner that writes them can use the rest of the skill.

**cases.csv**: `case_id, prompt`; activation adds `target_skill, needed` (1/0); optional `set`
(train/validation/test), `origin` (real/emulated), `group`, `files` (comparison inputs, `;`-separated).

**runs.csv** (activation, one row per run): `run_id, config, case_id, replica, target_skill, needed, used`
(1/0), `outcome` (used, other_skill, first_action, text_only, max_calls, unavailable, error), `other_skill,
first_action, model, cost_usd`, and one `f_<factor>` column per factor with that configuration's level.
Rows with outcome `error` or `unavailable` are excluded from the rates and counted apart.

**outputs.jsonl** (comparison, one JSON object per run): `run_id, arm, case_id, replica, prompt, output, error`,
plus whatever helps (tools used, skills used, cost, model).

**assertions.csv**: `assertion_id, case_id, grader` (code/judge), `text, pattern` (regex, for code), `polarity`
(positive/negative).

**grades.csv**: `run_id, arm, case_id, replica, assertion_id, grader, polarity, round, passed` (1/0), `evidence`.

## The Claude Code runners

`run_activation_cc.py` and `run_comparison_cc.py` call `claude -p` in a temporary sandbox whose
`.claude/skills` holds the configuration's catalog, copied from `--skills-dir` (or each config's
`skills_dir`), with optional description overrides. The real repository is never touched.

- **Mirror the project, not just the skills.** `run_activation_cc.py --project-dir <repo>` copies the repo's
  `.claude/skills` (loose files too, such as a routing table the instructions point to), `.claude/settings.json`
  (an `effortLevel` there changes behaviour) and `CLAUDE.md`. Add folders the agent would explore with
  `--include docs` (repeatable). Without them, an agent that explores before deciding finds an empty sandbox.

- **What is in the catalog.** Skills installed for the user (`~/.claude/skills`) and by plugins load too: they
  are part of what the model chooses from, as in real use. `catalog_size` in runs.csv records how many skills
  the session listed. If the target skill also exists at user level under the same name, remove one copy first.
- **Hooks are off** (`disableAllHooks`): each run is a new session, and memory or notification hooks would fire
  once per run.
- **MCP servers.** By default they load as configured, which makes runs slower but keeps the tool list real.
  `--no-mcp` drops them; record which you used, since the tool list is part of the condition.
- **Project instructions.** `--context-file` copies a CLAUDE.md into the sandbox. Use the target repo's file
  when its instructions mention the skills.
- **Activation detection.** The runner reads the event stream. `Skill` invocations, `Read` of a SKILL.md and
  `Bash` commands that open the target's SKILL.md count as loading it; `Glob`, `Grep`, `LS`, `ToolSearch`,
  reads of other skills and read-only shell chains (`ls && grep ...`, `cat docs/x.md`) are exploration and let
  the decision continue (logged in `exploration`); any other tool, a text answer or the call cap ends it, with
  the shell command recorded in `first_action`. The process is killed before the first real tool runs.
- **Resuming.** Run IDs are `config|case_id|replica`; rerunning skips those already in the output.
- **Order.** Cells (case x configuration) run in random order; the replicas of a cell run back to back.

## Cost

Claude Code reports cost at list price even on a subscription plan; on a subscription the runs spend the plan's
usage limits instead of money. Each `claude -p` is a new session, and the system prompt carries a per-session
path before the skill list, so every run rewrites the cache from that point (about 17k tokens with no MCP
servers, more with them). The runners set `FORCE_PROMPT_CACHING_5M=1`, which writes a 5-minute cache at 1.25x
the input price instead of a 1-hour cache at 2x: a warm activation decision with a large model went from
US$ 0.14 to US$ 0.09. Set the variable to 0 in `--env-file` to keep the 1-hour cache.
A comparison run costs more, as the agent goes to the end. So:

- price 3 to 5 runs first (`cost_usd` column) and size replicas and cases with that number;
- `--max-runs` and `--budget-usd` cap a batch (activation needs `--prices in,out,cache_write,cache_read` in USD
  per million tokens to estimate cost, because the run is cut before Claude Code reports it);
- activation through a provider API with a cheap production model costs much less (US$ 0.0014 per decision in
  the source study, with 91% of input tokens from cache): for large factorials, write a runner for the harness
  that serves users.

## Other providers (Vertex, Bedrock)

Claude Code reads the provider from the environment. Put the variables in a file and pass `--env-file`:

```
# vertex.env
CLAUDE_CODE_USE_VERTEX=1
ANTHROPIC_VERTEX_PROJECT_ID=my-project
CLOUD_ML_REGION=global
GOOGLE_APPLICATION_CREDENTIALS=~/.config/gcloud/application_default_credentials.json
```

```
# bedrock.env
CLAUDE_CODE_USE_BEDROCK=1
AWS_REGION=us-east-1
AWS_PROFILE=my-profile
```

The model must be enabled in that project or account. Try one run with a short timeout before a batch.

## Writing a runner for another harness

For an agent platform of your own (SDK, Deep Agents, an API loop), the runner is usually the part to write.
Grading and analysis already work without Claude Code: `grade.py` accepts `--judge-backend openai|anthropic|gemini|cmd`
(plus `--judge-base-url` for OpenRouter, LiteLLM, vLLM or Ollama), and every `analyze_*.py` script reads plain
CSV/JSONL.

1. **Use the production code path** to build the request: same instructions, catalog, tools and
   personalization as users get. Freeze what varies by itself: a fixed clock in the prompt, a fixed name, a
   frozen tool list.
2. **Capture once, replay many.** Build the request, store it, send the identical request for each replica.
   Identical requests also make the provider's prompt cache work.
3. **Activation**: stop at the first decision as defined in `activation.md`; read the decision from the
   model's tool calls (reading the SKILL.md, or the platform's skill-loading tool).
4. **Comparison**: run to the end with tool responses replayed from recordings (see `comparison.md`).
5. **Record per run** what the data contract asks, plus commit SHA, model id and version, a snapshot or hash of
   the catalog, tokens, cache reads, cost and latency.
6. **Pin versions for the batch.** A platform that ships several releases a week is a moving target; run the
   batch on a tagged version, and treat a catalog or model change during the batch as an intervention to log.

## Safety

- Activation runs stop before any real action.
- Comparison runs execute: give them a sandbox, a test account or replayed tools, and no credentials for
  systems they must not write to.
- Requests from real users carry personal and customer data: anonymize before they reach files that are shared
  or versioned, and keep raw logs out of the repository.
