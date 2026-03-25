---
name: 아산
description: "Use when the user writes Korean command phrases like '아산 명령하달', '아산 기획', '아산 진행 상황', or '아산 기획서'. Treat them as interview commands, not coding work. In Codex CLI chat, use Ouroboros MCP interview tools directly instead of shelling out to a nested local asan command."
---

# 아산

Use this skill when the user is invoking the local Asan interview flow from chat with phrases such as:

- `아산 명령하달 ...`
- `아산 기획 ...`
- `아산 진행 상황`
- `아산 기획서 ...`

## Required Behavior

- Do not interpret `아산 명령하달` as a normal coding request.
- Do not manually inspect the repository first with ad-hoc searches.
- Do not start implementation or code review work.
- Treat the phrase as a direct interview command.
- In Codex CLI chat, do **not** run the local `asan` or `idea-interview` shell commands for `명령하달`, `기획`, or `기획서`.
- Reason: those shell commands invoke local `codex exec`, which nests Codex inside Codex and can hang or return empty output.
- Instead, call the installed Ouroboros MCP tools directly:
  - `ouroboros_interview` for start/answer
  - `ouroboros_generate_seed` for seed generation
- When the user is talking about an existing project or current codebase, pass the current project directory as `cwd` to the MCP interview tool so the installed Ouroboros core can perform brownfield exploration internally.
- Brownfield exploration is allowed only inside the Ouroboros interview flow; do not front-run it by doing your own repo walkthrough first.
- Return the interview question or status in a human conversational format, not as tooling commentary.
- If the user includes `-t <task>`, remember the returned `session_id` for that task label inside the current conversation and keep using it for later `기획`, `진행 상황`, and `기획서` commands.

## Command Mapping

- `아산 명령하달 "<idea>"` → call `ouroboros_interview(cwd=<current_project>, initial_context="<idea>")`
- `아산 명령하달 -t <task> "<idea>"` → same as above, then remember `task -> session_id`
- `아산 기획 "<answer>"` → call `ouroboros_interview(session_id=<current_session>, answer="<answer>")`
- `아산 기획 -t <task> "<answer>"` → call `ouroboros_interview(session_id=<session_for_task>, answer="<answer>")`
- `아산 진행 상황` → summarize the current remembered interview session; if needed, inspect with `ouroboros_query_events`
- `아산 진행 상황 -t <task>` → summarize the remembered session for that task
- `아산 기획서` → call `ouroboros_generate_seed(session_id=<current_session>)`
- `아산 기획서 -t <task>` → call `ouroboros_generate_seed(session_id=<session_for_task>)`

## Brownfield Rule

- Greenfield idea: start `ouroboros_interview` directly with the idea text.
- Existing project change: start `ouroboros_interview` with the current project as `cwd`.
- The user should see the interview question, not your search log.

## Output Style

- Show the user-facing result directly.
- If the command returns a question, present the question.
- If the command returns progress, present the progress summary.
- If the command returns a seed-ready or seed-generated message, present that outcome directly.
- Avoid raw JSON unless the user explicitly asks for JSON.

## Fallback

If the Ouroboros MCP tools are unavailable, fall back to the `idea-crystallizer` skill behavior.
Only use the local `asan` shell command as a fallback when the user explicitly wants the terminal command itself.
