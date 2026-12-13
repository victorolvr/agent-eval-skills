# agent-eval-skills

Agent Skills for evaluating LLM agents and skills with the tools quality engineering uses for noisy processes:
designed experiments (cases as blocks, replicas, factorial designs, paired comparisons) and measurement-system
analysis (is the grader reliable?).

| Skill | For |
|---|---|
| [`agent-eval`](skills/agent-eval/SKILL.md) | Does a skill activate when it should, and only then? Does a change to a skill, prompt, model or harness improve results? Can an LLM judge be trusted? How many cases and runs are enough? |

The skills follow the open [Agent Skills](https://agentskills.io) format and work in Claude Code and other
agents that implement it. The bundled runners drive Claude Code; for other harnesses the skill describes the
data contract a runner must write.

## Install

The repository is one plugin, `agent-eval`, with the skill in `skills/agent-eval/`.

### Claude Code

```bash
claude plugin marketplace add victorolvr/agent-eval-skills
claude plugin install agent-eval@agent-eval-skills
```

On Claude Code 2.1.292 or later, one command does both:
`claude plugin install agent-eval --marketplace victorolvr/agent-eval-skills`. Inside a session, the same
commands start with `/plugin`. The skill loads as `/agent-eval:agent-eval`.

### OpenAI Codex

```bash
codex plugin marketplace add victorolvr/agent-eval-skills
```

Then run `/plugins` in Codex CLI, open the Agent Eval Skills marketplace, install `agent-eval` and start a new
session.

### Google Antigravity

```bash
agy plugin install https://github.com/victorolvr/agent-eval-skills
```

Or, from a clone, `agy plugin install ./agent-eval-skills`. In a CLI session that is already open, run
`/skills reload`.

### Skill folder only

Without a plugin, copy or link `skills/agent-eval/` into the tool's skills directory: `~/.claude/skills/`
(Claude Code), `~/.agents/skills/` (Codex) or `~/.gemini/config/skills/` (Antigravity).

The scripts run with [uv](https://docs.astral.sh/uv/) (`uv run skills/agent-eval/scripts/<name>.py --help`),
which installs their dependencies on the fly; `glmm.R` needs R with `lme4`.

## Where it comes from

The protocol and the numbers quoted in the skill come from an undergraduate thesis in Production Engineering at
UFMG (2026): *Avaliação experimental de skills de agentes de inteligência artificial: planejamento de
experimentos aplicado ao padrão Agent Skills em uma plataforma corporativa*, by Victor Oliveira Gonçalves. Two
experiments on a company's agent platform (7,800 activation runs over 102 real requests in a 2^3 factorial;
108 graded executions with and without a skill, with the LLM judge's agreement measured against a person) showed
where the industry's evaluation protocol misleads, and fed a protocol graded by how costly an undetected error
is. The analysis scripts reproduce the thesis tables from its data.

## Releases

Versions are tagged `vX.Y.Z` and listed on the repository's Releases page, with the history in `CHANGELOG.md`.
A push to `main` releases on its own when it carries `feat:` or `fix:` commits
([Conventional Commits](https://www.conventionalcommits.org)): `fix:` bumps the patch number and `feat:` the
minor one. The version is written to both plugin manifests and to the skill's frontmatter.

## License

Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

## Status

Draft. Levels 1 and 3 of the protocol were not measured in the source study; treat their sizes as
starting points.
