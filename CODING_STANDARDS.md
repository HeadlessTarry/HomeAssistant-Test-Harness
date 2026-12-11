# 📐 Coding Standards

Judgement calls for the Standards reviewer in `/code-review`. Each rule names its scope; flag a diff that breaks one, quoting the rule's name. Mechanical rules live in [.pre-commit-config.yaml](.pre-commit-config.yaml) (see [docs/running-checks.md](docs/running-checks.md)) and stay out of this file.

## 🤖 Agent-facing docs

Scope: `AGENTS.md`, `.agents/skills/**`, `docs/**`.

- **Positive phrasing.** Apply the Negation guidance in the `writing-for-agents` skill.
- **Actionable instructions.** Every instruction is one the reading agent can carry out from inside its own session, with the tools it has.
- **Safe defaults.** A command shown to an agent leads with its lightest form, heavier variants opt-in; [docs/development_environment.md](docs/development_environment.md) is the reference example.

## 📚 All docs

Scope: every `*.md`.

- **Single source of truth.** Apply the Pruning guidance in the `writing-for-agents` skill: link to the canonical doc, file, or directory.
- **Present state.** Describe what the repo contains today. Mention future tools or plugins only as a scope limit ("scope is limited to X; others may follow").
- **ADR limitations.** Each ADR in `docs/adr/` names the platforms its decision covers and its known limitations.

## 🧪 Example tests

Scope: `examples/test_*.py`, `examples/home_assistant/**`, `examples/persistent_entities.yaml`.

- **One owner per entity.** Each example test file owns the entities it drives and asserts on: trigger buttons, helpers, result entities and the automations or scripts that connect them. A file that needs a similar scenario declares its own set, and the config comment on each set names its file ("Used by test_x.py").
- **Persistent entities hold no state between files.** An entity that two files use ties their outcome to run order, because a persistent entity keeps its state across tests and a frozen clock can make a repeated action change nothing.

## 🔐 Config and permissions

Scope: `.github/workflows/**`, skill frontmatter.

- **Least privilege.** Every permission, tool grant, or allowed command traces to a step that uses it.
- **Established fields.** Use only frontmatter and config fields defined by the consuming tool's schema or already in use in this repo.
