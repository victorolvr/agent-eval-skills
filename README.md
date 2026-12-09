# agent-eval-skills

Agent Skills for evaluating LLM agents and skills with the tools quality engineering uses for noisy processes:
designed experiments (cases as blocks, replicas, factorial designs, paired comparisons) and measurement-system
analysis (is the grader reliable?).

| Skill | For |
|---|---|
| [`agent-eval`](agent-eval/SKILL.md) | Does a skill activate when it should, and only then? Does a change to a skill, prompt, model or harness improve results? Can an LLM judge be trusted? How many cases and runs are enough? |

The skills follow the open [Agent Skills](https://agentskills.io) format and work in Claude Code and other
agents that implement it. The bundled runners drive Claude Code; for other harnesses the skill describes the
data contract a runner must write.

## Install

Claude Code, for every project:

```bash
git clone https://github.com/victorolvr/agent-eval-skills.git
ln -s "$PWD/agent-eval-skills/agent-eval" ~/.claude/skills/agent-eval
```

Or copy `agent-eval/` into a project's `.claude/skills/`. The scripts run with
[uv](https://docs.astral.sh/uv/) (`uv run agent-eval/scripts/<name>.py --help`), which installs their
dependencies on the fly; `glmm.R` needs R with `lme4`.

## Where it comes from

The protocol and the numbers quoted in the skill come from an undergraduate thesis in Production Engineering at
UFMG (2026): *Avaliação experimental de skills de agentes de inteligência artificial: planejamento de
experimentos aplicado ao padrão Agent Skills em uma plataforma corporativa*, by Victor Oliveira Gonçalves. Two
experiments on a company's agent platform (7,800 activation runs over 102 real requests in a 2^3 factorial;
108 graded executions with and without a skill, with the LLM judge's agreement measured against a person) showed
where the industry's evaluation protocol misleads, and fed a protocol graded by how costly an undetected error
is. The analysis scripts reproduce the thesis tables from its data.

## Status

Draft (0.1). Levels 1 and 3 of the protocol were not measured in the source study; treat their sizes as
starting points.
