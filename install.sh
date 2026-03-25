#!/usr/bin/env bash
set -euo pipefail

PINNED_OUROBOROS_VERSION="0.26.0b3"
PACKAGE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CODEX_HOME_DIR="${CODEX_HOME:-$HOME/.codex}"
LOCAL_BIN_DIR="$HOME/.local/bin"
LOCAL_SHARE_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/asan"
APP_DIR="$LOCAL_SHARE_DIR/app"
SKILL_TARGET_DIR="$CODEX_HOME_DIR/skills/idea-crystallizer"
SKILL_AGENTS_DIR="$SKILL_TARGET_DIR/agents"
SKILL_SCRIPTS_DIR="$SKILL_TARGET_DIR/scripts"
ASAN_COMMAND_SKILL_DIR="$CODEX_HOME_DIR/skills/asan-command"
ASAN_COMMAND_SKILL_AGENTS_DIR="$ASAN_COMMAND_SKILL_DIR/agents"
DATA_DIR="$CODEX_HOME_DIR/memories/idea-crystallizer"
TOOL_PYTHON="$HOME/.local/share/uv/tools/ouroboros-ai/bin/python"

fail() {
  echo "Error: $*" >&2
  exit 1
}

info() {
  echo "[asan-install] $*"
}

require_cmd() {
  local cmd="$1"
  command -v "$cmd" >/dev/null 2>&1 || fail "'$cmd' 명령을 찾을 수 없습니다."
}

ensure_uv_python() {
  if uv python find 3.12 >/dev/null 2>&1; then
    return 0
  fi

  info "Python 3.12가 없어 uv로 설치합니다."
  uv python install 3.12
}

install_pinned_ouroboros() {
  if uv tool list | grep -q '^ouroboros-ai '; then
    info "기존 ouroboros-ai tool을 제거합니다."
    uv tool uninstall ouroboros-ai
  fi

  info "ouroboros-ai==$PINNED_OUROBOROS_VERSION 를 base 패키지로 설치합니다."
  uv tool install --python 3.12 "ouroboros-ai==$PINNED_OUROBOROS_VERSION"
}

verify_ouroboros() {
  [[ -x "$TOOL_PYTHON" ]] || fail "Ouroboros tool Python을 찾지 못했습니다: $TOOL_PYTHON"

  local installed_version
  installed_version="$("$TOOL_PYTHON" - <<'PY'
import importlib.metadata as m
print(m.version("ouroboros-ai"))
PY
)"

  [[ "$installed_version" == "$PINNED_OUROBOROS_VERSION" ]] || fail "설치된 Ouroboros 버전이 $PINNED_OUROBOROS_VERSION 가 아닙니다: $installed_version"

  local litellm_state
  litellm_state="$("$TOOL_PYTHON" - <<'PY'
import importlib.util
print("present" if importlib.util.find_spec("litellm") else "absent")
PY
)"

  [[ "$litellm_state" == "absent" ]] || fail "litellm 이 Ouroboros tool 환경에 설치되어 있습니다. 팀 정책상 허용되지 않습니다."
}

install_files() {
  mkdir -p \
    "$LOCAL_BIN_DIR" \
    "$APP_DIR" \
    "$SKILL_AGENTS_DIR" \
    "$SKILL_SCRIPTS_DIR" \
    "$ASAN_COMMAND_SKILL_AGENTS_DIR" \
    "$DATA_DIR/data" \
    "$DATA_DIR/seeds"

  install -m 0755 "$PACKAGE_ROOT/bin/idea-interview" "$LOCAL_BIN_DIR/idea-interview"
  install -m 0755 "$PACKAGE_ROOT/bin/asan" "$LOCAL_BIN_DIR/asan"
  install -m 0755 "$PACKAGE_ROOT/bin/아산" "$LOCAL_BIN_DIR/아산"

  install -m 0644 "$PACKAGE_ROOT/skills/idea-crystallizer/SKILL.md" "$SKILL_TARGET_DIR/SKILL.md"
  install -m 0644 "$PACKAGE_ROOT/skills/idea-crystallizer/agents/openai.yaml" "$SKILL_AGENTS_DIR/openai.yaml"
  install -m 0644 "$PACKAGE_ROOT/skills/idea-crystallizer/scripts/interview_frontend.py" "$SKILL_SCRIPTS_DIR/interview_frontend.py"
  install -m 0644 "$PACKAGE_ROOT/skills/idea-crystallizer/scripts/interview_frontend.py" "$APP_DIR/interview_frontend.py"
  install -m 0644 "$PACKAGE_ROOT/skills/asan-command/SKILL.md" "$ASAN_COMMAND_SKILL_DIR/SKILL.md"
  install -m 0644 "$PACKAGE_ROOT/skills/asan-command/agents/openai.yaml" "$ASAN_COMMAND_SKILL_AGENTS_DIR/openai.yaml"
}

print_path_hint() {
  case ":$PATH:" in
    *":$LOCAL_BIN_DIR:"*)
      info "PATH에 $LOCAL_BIN_DIR 가 이미 포함되어 있습니다."
      ;;
    *)
      info "$LOCAL_BIN_DIR 가 PATH에 없습니다."
      if [[ "$(uname -s)" == "Darwin" ]]; then
        echo '다음을 ~/.zshrc 에 추가하세요:'
      else
        echo '다음을 ~/.bashrc 에 추가하세요:'
      fi
      echo 'export PATH="$HOME/.local/bin:$PATH"'
      ;;
  esac
}

print_next_steps() {
  cat <<EOF

설치 완료
---------
- Ouroboros 고정 버전: $PINNED_OUROBOROS_VERSION
- litellm extra: 설치 안 함
- 실행 명령:
  - asan 명령하달 "내 아이디어"
  - 아산 명령하달 "내 아이디어"
  - 아산 기획 "내 답변"
  - 아산 진행 상황

주의
----
- 팀 정책상 'latest' 업그레이드 금지
- 'ouroboros-ai[litellm]' 또는 'ouroboros-ai[all]' 설치 금지
- 버전이 $PINNED_OUROBOROS_VERSION 가 아니면 asan/아산 이 실행을 거부합니다.
EOF
}

main() {
  require_cmd uv
  require_cmd python3

  if ! command -v codex >/dev/null 2>&1; then
    info "경고: codex CLI를 찾지 못했습니다. 설치 후 사용하세요: npm install -g @openai/codex"
  fi

  ensure_uv_python
  install_pinned_ouroboros
  verify_ouroboros
  install_files
  print_path_hint
  print_next_steps
}

main "$@"
