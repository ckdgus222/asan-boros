---
name: idea-crystallizer
description: "Use the installed Ouroboros interview and seed-generation core through a lightweight wrapper to produce high-quality specs without the full workflow stack"
---

# Idea Crystallizer

Use this skill when the user wants Ouroboros-grade requirement clarification and Seed output quality, but does not want the full MCP server, TUI, workflow execution, or evolutionary loop.

## Usage

Invoke it explicitly with the skill name:

```text
$idea-crystallizer 이 아이디어를 실제 우로보로스급 인터뷰 품질로 정리해서 seed까지 만들어줘
```

You can also say it in plain language:

```text
idea-crystallizer로 인터뷰 시작해서 실제 seed.yaml까지 뽑아줘
```

## Core Principle

Do NOT imitate Ouroboros heuristically if the user wants parity.

When working inside Codex CLI chat:

1. Prefer the installed Ouroboros MCP tools over shelling out to `idea-interview`.
2. Let the installed Ouroboros `InterviewEngine` generate the questions.
3. Let the installed `AmbiguityScorer` decide whether the interview is seed-ready.
4. Let the installed `SeedGenerator` create the final `seed.yaml`, plus a lightweight human-readable `seed.md`.

When working directly in the terminal outside Codex chat, `idea-interview` remains the thin wrapper command.

This keeps front-end quality close to Ouroboros while stripping away the heavier back-end layers.

## Command Surface

The wrapper command is:

```bash
idea-interview
```

It maps to:

- `start`: start a new interview and ask the first real question
- `answer`: answer the current pending question
- `show`: inspect a session
- `list`: list saved sessions
- `seed`: generate a real Ouroboros seed YAML and a developer-friendly Markdown brief
- `cleanup`: remove old sessions and optional seed files

## Required Behavior

- Ask exactly the question returned by the installed Ouroboros interview flow unless the user explicitly asks for a translation or rephrasing.
- Treat the installed Ouroboros interview flow as the source of truth for question quality and seed readiness.
- Keep the conversation in interview mode only. Do not write code while clarifying requirements.
- For existing codebase changes, pass the user's current project directory as `cwd` so the installed Ouroboros core can perform its own brownfield auto-exploration.
- Do not front-load your own repo exploration before starting the interview; let the Ouroboros interview flow own that step.
- In Codex CLI chat, avoid calling the local `idea-interview` shell command for question-generation turns because that nests Codex inside Codex.
- If the interview flow reports that the interview is seed-ready, ask whether to run `seed` instead of inventing another question yourself.

## Workflow

### 1. Start

```bash
idea-interview start --context "<user idea>"
```

This returns:

- `session_id`
- current ambiguity snapshot
- first interview question

### 2. Continue

After each user answer:

```bash
idea-interview answer --session <session_id> --answer "<user answer>"
```

This returns either:

- the next question, or
- a seed-ready completion message

If the user says "done", "enough", "generate the seed", or equivalent, pass that answer through `idea-interview answer ...` exactly once. The wrapper already handles completion signals.

### 3. Inspect Or Resume

```bash
idea-interview list
idea-interview show --session <session_id>
```

### 4. Generate The Seed

```bash
idea-interview seed --session <session_id>
```

If ambiguity is still too high, the wrapper returns clarification questions instead of forcing a bad seed.

### 5. Clean Up

```bash
idea-interview cleanup --days 30 --status both --dry-run
idea-interview cleanup --days 30 --status both --remove-seeds
```

Use `--dry-run` first if you want to preview deletions.

## What Success Looks Like

The session should end with:

- an interview state file under `~/.codex/memories/idea-crystallizer/data`
- generated `seed.yaml` and `seed.md` files under `~/.codex/memories/idea-crystallizer/seeds`
- ambiguity-driven stop/go behavior that matches the real Ouroboros front-end closely

## Residual Differences From Full Ouroboros

This skill intentionally omits:

- full MCP server registration
- event store and dashboards
- workflow execution after seed generation
- TUI monitoring
- evolutionary loops

Those are intentionally removed to reduce footprint. The interview, ambiguity gating, and seed generation should come from the actual installed core, not a lighter imitation.
