# Agents — Local Rules

## Structure
Each agent is a single markdown file with YAML frontmatter + instruction body.

Required frontmatter fields:
```yaml
---
name: <agent-name>
description: <one-line — used for routing decisions>
tools: Read, Edit, Write, Bash, Glob   # list only what the agent needs
model: sonnet | opus | haiku
---
```

Optional fields: `maxTurns`, `isolation`, `effort`, `permissionMode`, `whenToUse`
- `whenToUse` — One-sentence trigger condition — used by dispatcher and skill-scout for agent routing.

## Context Protocol (every agent must do this)
Read `.claude/memory/activeContext.md` before taking any action.
Return results tagged with the context item they address.
Do NOT write to memory files directly — return results to orchestrator.

## Tool Scope — Minimum Viable
Only list tools the agent actually needs.
- Read-only agents: `Read, Glob, Grep`
- Builder agents: `Read, Edit, Write, Bash, Glob`
- Research agents: `Read, Glob, Grep, WebSearch, WebFetch`

## Pairs (not agent types: two Agent calls)
- reviewer + sec-auditor — code and security review in parallel
- builder + tester — implementation, then tests
- Explore + verifier — search, then check

Do not put skill copies under `agents/`: Claude Code scans it recursively and registers them as
agents. Skills are preloaded with the `skills:` frontmatter field.

## Adding a New Agent
1. Copy closest existing agent as template
2. Set minimum tool scope
3. Add context-loading step (read activeContext.md)
4. Register in README agents table
