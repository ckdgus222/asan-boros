# asan-team-kit

`asan-team-kit` is a small team distribution for the Asan interview wrapper.

It keeps the high-quality Ouroboros front-end flow for:

- interview question generation
- ambiguity scoring
- seed generation

while enforcing a stricter team installation policy:

- pin `ouroboros-ai` to `0.26.0b3`
- install the base package only
- do not install the `litellm` extra
- block execution if the installed version drifts from `0.26.0b3`
- block execution if `litellm` is present in the Ouroboros tool environment

## Supported environments

- macOS
- Linux
- WSL

## Prerequisites

- `uv`
- Python 3.12
- Codex CLI if you want to use the default `codex` backend

If Python 3.12 is missing, the installer will try to install it with `uv`.

## Install

```bash
git clone <your-team-repo>
cd asan-team-kit
./install.sh
```

## Installed commands

- `asan`
- `아산`
- `idea-interview`

## Primary workflow

```bash
asan 명령하달 "내 아이디어"
asan 기획 "내 답변"
asan 진행 상황
asan 기획서
```

The same works with `아산`.

For parallel work inside the same project, use task labels:

```bash
asan 명령하달 -t dashboard "대시보드 개편"
asan 기획 -t dashboard "핵심 KPI와 액션을 한 화면에 보여주고 싶다"
asan 진행 상황 -t dashboard
asan 기획서 -t dashboard
```

`asan 기획서` now creates both:

- `seed.yaml` for machine-readable execution
- `seed.md` for developer-friendly reading

## Team policy

- Do not run `uv tool upgrade ouroboros-ai`
- Do not run `pip install -U ouroboros-ai`
- Do not install `ouroboros-ai[litellm]`
- Do not install `ouroboros-ai[all]`

Re-run `./install.sh` whenever you want to repair or refresh the local installation.
