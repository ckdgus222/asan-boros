#!/usr/bin/env python3
"""Thin wrapper around the installed Ouroboros front-end interview stack.

This keeps the interview/ambiguity/seed quality close to Ouroboros while
avoiding the broader MCP server, TUI, workflow execution, and orchestration
layers that increase memory footprint.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sys
from typing import Any


_UV_SITE_PACKAGES = (
    Path.home()
    / ".local"
    / "share"
    / "uv"
    / "tools"
    / "ouroboros-ai"
    / "lib"
    / "python3.12"
    / "site-packages"
)
if _UV_SITE_PACKAGES.exists():
    sys.path.insert(0, str(_UV_SITE_PACKAGES))

from ouroboros.observability import LogMode, LoggingConfig, configure_logging

configure_logging(
    LoggingConfig(
        mode=LogMode.DEV,
        log_level="CRITICAL",
        enable_file_logging=False,
    )
)
logging.disable(logging.CRITICAL)

from ouroboros.bigbang.ambiguity import (
    AMBIGUITY_THRESHOLD,
    AmbiguityScore,
    AmbiguityScorer,
    ComponentScore,
    ScoreBreakdown,
)
from ouroboros.bigbang.interview import (
    MIN_ROUNDS_BEFORE_EARLY_EXIT,
    InterviewEngine,
    InterviewRound,
    InterviewState,
    InterviewStatus,
)
from ouroboros.bigbang.seed_generator import SeedGenerator
from ouroboros.config import get_clarification_model
from ouroboros.providers import create_llm_adapter


ROOT_DIR = Path(
    os.environ.get(
        "IDEA_CRYSTALLIZER_HOME",
        Path.home() / ".codex" / "memories" / "idea-crystallizer",
    )
)
STATE_DIR = ROOT_DIR / "data"
SEED_DIR = ROOT_DIR / "seeds"
CURRENT_SESSION_DIR = ROOT_DIR / "current"
DEFAULT_BACKEND = os.environ.get("IDEA_CRYSTALLIZER_BACKEND", "codex")

_INTERVIEW_COMPLETION_SIGNALS = {
    "done",
    "done for now",
    "enough",
    "good enough",
    "stop",
    "stop interview",
    "finish",
    "finish interview",
    "complete",
    "complete interview",
    "thats enough",
    "that's enough",
    "lets stop",
    "let's stop",
    "lets generate the seed",
    "let's generate the seed",
    "generate seed",
}
_INTERVIEW_COMPLETION_PHRASES = (
    "generate the seed",
    "move to seed",
    "stop the interview",
    "finish the interview",
    "end the interview",
    "ready for seed",
    "ready to generate the seed",
    "enough to generate the seed",
)
_INTERVIEW_COMPLETION_NEGATIONS = (
    "not enough",
    "not ready",
    "do not close",
    "dont close",
    "don't close",
)


def ensure_dirs() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    SEED_DIR.mkdir(parents=True, exist_ok=True)
    CURRENT_SESSION_DIR.mkdir(parents=True, exist_ok=True)


def resolve_cwd(cwd: str | Path | None) -> Path:
    candidate = Path(cwd).expanduser() if cwd is not None else Path.cwd()
    try:
        return candidate.resolve()
    except FileNotFoundError:
        return candidate.absolute()


def current_session_pointer_path(cwd: str | Path | None) -> Path:
    scope = str(resolve_cwd(cwd))
    task_label = os.environ.get("ASAN_TASK_LABEL", "").strip()
    if task_label:
        scope = f"{scope}::{task_label}"
    digest = hashlib.sha256(scope.encode("utf-8")).hexdigest()[:16]
    return CURRENT_SESSION_DIR / f"{digest}.txt"


def latest_session_pointer_path() -> Path:
    return CURRENT_SESSION_DIR / "latest.txt"


def store_current_session(session_id: str, cwd: str | Path | None) -> None:
    ensure_dirs()
    for pointer_path in (current_session_pointer_path(cwd), latest_session_pointer_path()):
        pointer_path.write_text(f"{session_id}\n", encoding="utf-8")


def normalize_answer(answer: str) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", answer.lower()))


def is_completion_signal(answer: str | None) -> bool:
    if answer is None:
        return False
    normalized = normalize_answer(answer)
    if not normalized:
        return False
    if normalized in _INTERVIEW_COMPLETION_SIGNALS:
        return True
    if any(phrase in normalized for phrase in _INTERVIEW_COMPLETION_NEGATIONS):
        return False
    if any(phrase in normalized for phrase in _INTERVIEW_COMPLETION_PHRASES):
        return True
    tokens = set(normalized.split())
    if {"close", "interview"} <= tokens:
        return True
    if "seed" in tokens and tokens.intersection({"generate", "create", "ready"}):
        return True
    if "ambiguity" in tokens and "no" in tokens and tokens.intersection({"remaining", "left"}):
        return True
    return normalized.endswith(" done") or normalized == "done"


def count_answered_rounds(state: InterviewState) -> int:
    return sum(1 for round_data in state.rounds if round_data.user_response is not None)


def format_question(question: str, score: AmbiguityScore | None) -> str:
    if score is None:
        return question
    return f"(ambiguity: {score.overall_score:.2f}) {question}"


def state_summary(state: InterviewState) -> dict[str, Any]:
    pending_question = ""
    if state.rounds and state.rounds[-1].user_response is None:
        pending_question = state.rounds[-1].question
    return {
        "session_id": state.interview_id,
        "status": state.status.value,
        "answered_rounds": count_answered_rounds(state),
        "total_rounds": len(state.rounds),
        "ambiguity_score": state.ambiguity_score,
        "seed_ready": (
            state.ambiguity_score is not None and state.ambiguity_score <= AMBIGUITY_THRESHOLD
        ),
        "pending_question": pending_question,
        "updated_at": state.updated_at.isoformat(),
        "initial_context": state.initial_context,
        "is_brownfield": state.is_brownfield,
    }


def build_adapter(backend: str | None, *, use_case: str, cwd: str | Path | None):
    resolved_backend = (backend or DEFAULT_BACKEND).strip().lower()
    return create_llm_adapter(
        backend=resolved_backend,
        use_case=use_case,  # type: ignore[arg-type]
        max_turns=3 if use_case == "interview" else 1,
        allowed_tools=None,
        cwd=Path(cwd).expanduser() if cwd is not None else Path.cwd(),
    )


def build_engine(backend: str | None, *, cwd: str | Path | None) -> InterviewEngine:
    adapter = build_adapter(backend, use_case="interview", cwd=cwd)
    return InterviewEngine(
        llm_adapter=adapter,
        state_dir=STATE_DIR,
        model=get_clarification_model((backend or DEFAULT_BACKEND).strip().lower()),
    )


async def score_state(
    *,
    backend: str | None,
    state: InterviewState,
    cwd: str | Path | None,
) -> AmbiguityScore | None:
    adapter = build_adapter(backend, use_case="interview", cwd=cwd)
    scorer = AmbiguityScorer(
        llm_adapter=adapter,
        model=get_clarification_model((backend or DEFAULT_BACKEND).strip().lower()),
        max_retries=3,
    )
    result = await scorer.score(state)
    if result.is_err:
        state.clear_stored_ambiguity()
        return None
    score = result.value
    state.store_ambiguity(
        score=score.overall_score,
        breakdown=score.breakdown.model_dump(mode="json"),
    )
    return score


def list_interview_files() -> list[Path]:
    ensure_dirs()
    return sorted(STATE_DIR.glob("interview_*.json"))


def state_file_path(session_id: str) -> Path:
    return STATE_DIR / f"interview_{session_id}.json"


def load_state_from_file(path: Path) -> InterviewState:
    return InterviewState.model_validate_json(path.read_text(encoding="utf-8"))


def load_stored_ambiguity_score(state: InterviewState) -> AmbiguityScore | None:
    if state.ambiguity_score is None:
        return None

    if isinstance(state.ambiguity_breakdown, dict):
        try:
            breakdown = ScoreBreakdown.model_validate(state.ambiguity_breakdown)
        except Exception:
            breakdown = None
        else:
            return AmbiguityScore(
                overall_score=state.ambiguity_score,
                breakdown=breakdown,
            )

    breakdown = ScoreBreakdown(
        goal_clarity=ComponentScore(
            name="goal_clarity",
            clarity_score=1.0 - state.ambiguity_score,
            weight=0.40,
            justification="Loaded from stored interview ambiguity score",
        ),
        constraint_clarity=ComponentScore(
            name="constraint_clarity",
            clarity_score=1.0 - state.ambiguity_score,
            weight=0.30,
            justification="Loaded from stored interview ambiguity score",
        ),
        success_criteria_clarity=ComponentScore(
            name="success_criteria_clarity",
            clarity_score=1.0 - state.ambiguity_score,
            weight=0.30,
            justification="Loaded from stored interview ambiguity score",
        ),
    )
    return AmbiguityScore(
        overall_score=state.ambiguity_score,
        breakdown=breakdown,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Lightweight front-end wrapper around Ouroboros interview and seed generation."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    start_parser = subparsers.add_parser("start", help="Start a new interview and ask the first question.")
    start_parser.add_argument("--context", required=True, help="Initial idea or problem statement.")
    start_parser.add_argument("--backend", default=DEFAULT_BACKEND, help="LLM backend: codex, claude_code, litellm.")
    start_parser.add_argument("--cwd", default=os.getcwd(), help="Working directory for brownfield detection.")
    start_parser.add_argument("--json", action="store_true", help="Print machine-readable JSON output.")

    answer_parser = subparsers.add_parser("answer", help="Answer the current pending interview question.")
    answer_parser.add_argument("--session", required=True, help="Interview session ID.")
    answer_parser.add_argument("--answer", required=True, help="Answer text, or a completion signal like 'done'.")
    answer_parser.add_argument("--backend", default=DEFAULT_BACKEND, help="LLM backend: codex, claude_code, litellm.")
    answer_parser.add_argument("--cwd", default=os.getcwd(), help="Working directory for brownfield detection.")
    answer_parser.add_argument("--json", action="store_true", help="Print machine-readable JSON output.")

    show_parser = subparsers.add_parser("show", help="Show session summary.")
    show_parser.add_argument("--session", required=True, help="Interview session ID.")
    show_parser.add_argument("--json", action="store_true", help="Print the raw interview state.")

    list_parser = subparsers.add_parser("list", help="List stored interview sessions.")
    list_parser.add_argument("--json", action="store_true", help="Print machine-readable JSON output.")

    seed_parser = subparsers.add_parser("seed", help="Generate a real Ouroboros seed.yaml from a session.")
    seed_parser.add_argument("--session", required=True, help="Interview session ID.")
    seed_parser.add_argument("--backend", default=DEFAULT_BACKEND, help="LLM backend: codex, claude_code, litellm.")
    seed_parser.add_argument("--cwd", default=os.getcwd(), help="Working directory for seed generation.")
    seed_parser.add_argument("--out", help="Optional output path for seed.yaml.")
    seed_parser.add_argument("--force", action="store_true", help="Force seed generation even if ambiguity is too high.")
    seed_parser.add_argument("--json", action="store_true", help="Print machine-readable JSON output.")

    cleanup_parser = subparsers.add_parser("cleanup", help="Delete old sessions and optionally old seed files.")
    cleanup_parser.add_argument("--days", type=int, default=30, help="Delete files older than this many days.")
    cleanup_parser.add_argument(
        "--status",
        choices=["completed", "aborted", "both", "all"],
        default="both",
        help="Which interview statuses to delete.",
    )
    cleanup_parser.add_argument("--remove-seeds", action="store_true", help="Delete seed files older than the cutoff too.")
    cleanup_parser.add_argument("--dry-run", action="store_true", help="Preview deletions without deleting anything.")
    cleanup_parser.add_argument("--json", action="store_true", help="Print machine-readable JSON output.")

    return parser.parse_args()


def emit_json(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def print_header(title: str) -> None:
    print(title)
    print("=" * len(title))


def print_question_block(question: str) -> None:
    print("질문")
    print(question)


def human_start_output(payload: dict[str, Any]) -> None:
    print_header("명령하달 시작")
    print(f"세션 ID: {payload['session_id']}")
    print_question_block(payload["question"])
    print()
    print('답변하려면: 아산 기획 "내 답변"')
    print("진행 상황 확인: 아산 진행 상황")


def human_answer_output(payload: dict[str, Any]) -> None:
    if payload.get("completed"):
        print_header("인터뷰 정리 완료")
        if payload.get("message"):
            print(payload["message"])
        print(f"세션 ID: {payload['session_id']}")
        print(f"현재 명확도: {payload.get('ambiguity_score', 0):.2f}")
        print("다음 단계: 아산 기획서")
        return

    print_header("답변 반영 완료")
    print(f"세션 ID: {payload['session_id']}")
    if payload.get("ambiguity_score") is not None:
        print(f"현재 명확도: {payload['ambiguity_score']:.2f}")
    print_question_block(payload["question"])
    print()
    print('다음 답변: 아산 기획 "내 답변"')


def human_show_output(payload: dict[str, Any]) -> None:
    print_header("진행 상황")
    print(f"세션 ID: {payload['session_id']}")
    print(f"상태: {payload['status']}")
    print(f"답변 완료 수: {payload['answered_rounds']}")
    print(f"총 라운드 수: {payload['total_rounds']}")
    if payload.get("ambiguity_score") is not None:
        print(f"현재 명확도: {payload['ambiguity_score']:.2f}")
    print(f"기획서 생성 가능: {'예' if payload.get('seed_ready') else '아니오'}")
    if payload.get("pending_question"):
        print()
        print_question_block(payload["pending_question"])


def human_list_output(payload: list[dict[str, Any]]) -> None:
    print_header("세션 목록")
    if not payload:
        print("저장된 세션이 없습니다.")
        return

    for index, item in enumerate(payload, start=1):
        print(
            f"{index}. {item['session_id']} | {item['status']} | "
            f"답변 {item['answered_rounds']}개 | 기획서 가능: {'예' if item.get('seed_ready') else '아니오'}"
        )


def human_seed_blocked_output(payload: dict[str, Any]) -> None:
    print_header("기획서 생성 보류")
    print("아직 기획서를 만들기에는 정보가 부족합니다.")
    print(f"세션 ID: {payload['session_id']}")
    print(f"현재 명확도: {payload['ambiguity_score']:.2f}")
    print()
    print("더 명확히 해야 할 질문")
    for item in payload.get("clarification_questions", []):
        print(f"- {item}")


def human_seed_output(payload: dict[str, Any]) -> None:
    print_header("기획서 생성 완료")
    print(f"세션 ID: {payload['session_id']}")
    print(f"Seed ID: {payload['seed_id']}")
    print(f"명확도: {payload['ambiguity_score']:.2f}")
    print(f"YAML 저장 위치: {payload['path']}")
    print(f"MD 저장 위치: {payload['md_path']}")


def human_cleanup_output(payload: dict[str, Any]) -> None:
    mode = "미리보기" if payload.get("dry_run") else "실제 삭제"
    print_header(f"세션 정리 {mode}")
    print(f"삭제 대상 세션 수: {payload.get('count', 0)}")
    for session_id in payload.get("deleted_sessions", []):
        print(f"- 세션: {session_id}")
    for seed_path in payload.get("deleted_seed_paths", []):
        print(f"- seed: {seed_path}")
    if not payload.get("deleted_sessions") and not payload.get("deleted_seed_paths"):
        print("정리할 대상이 없습니다.")


def format_bullet_block(items: tuple[str, ...] | list[str]) -> str:
    if not items:
        return "- 없음"
    return "\n".join(f"- {item}" for item in items)


def render_brownfield_context(seed: Any) -> str:
    context = getattr(seed, "brownfield_context", None)
    if context is None or getattr(context, "project_type", "greenfield") == "greenfield":
        return "- 신규 작업으로 간주"

    lines = ["- 기존 프로젝트 기준 작업"]
    references = getattr(context, "context_references", ())
    for ref in references:
        lines.append(f"- 참고 경로: {ref.path} ({ref.role})")
        if getattr(ref, "summary", ""):
            lines.append(f"  - 요약: {ref.summary}")
    patterns = getattr(context, "existing_patterns", ())
    if patterns:
        lines.append("- 기존 패턴")
        lines.extend(f"  - {item}" for item in patterns)
    dependencies = getattr(context, "existing_dependencies", ())
    if dependencies:
        lines.append("- 주요 의존성")
        lines.extend(f"  - {item}" for item in dependencies)
    return "\n".join(lines)


def render_ontology_fields(seed: Any) -> str:
    schema = getattr(seed, "ontology_schema", None)
    if schema is None:
        return "- 정의 없음"
    lines = [f"- 이름: {schema.name}", f"- 설명: {schema.description}"]
    fields = getattr(schema, "fields", ())
    if fields:
        lines.append("- 필드")
        for field in fields:
            required = "필수" if getattr(field, "required", True) else "선택"
            lines.append(
                f"  - {field.name}: {field.field_type} / {required} / {field.description}"
            )
    else:
        lines.append("- 필드: 없음")
    return "\n".join(lines)


def render_interview_notes(state: InterviewState) -> str:
    answered_rounds = [round_data for round_data in state.rounds if round_data.user_response]
    if not answered_rounds:
        return "- 아직 기록된 답변이 없습니다."

    lines: list[str] = []
    for index, round_data in enumerate(answered_rounds, start=1):
        lines.append(f"### Q{index}. {round_data.question}")
        lines.append("")
        lines.append(f"답변: {round_data.user_response}")
        lines.append("")
    return "\n".join(lines).rstrip()


def build_seed_markdown(state: InterviewState, seed: Any, yaml_path: Path) -> str:
    goal = getattr(seed, "goal", "").strip() or state.initial_context
    acceptance_criteria = tuple(getattr(seed, "acceptance_criteria", ()))
    constraints = tuple(getattr(seed, "constraints", ()))
    evaluation_principles = tuple(
        f"{item.name}: {item.description} (weight={item.weight})"
        for item in getattr(seed, "evaluation_principles", ())
    )
    exit_conditions = tuple(
        f"{item.name}: {item.description} / 판단 기준: {item.evaluation_criteria}"
        for item in getattr(seed, "exit_conditions", ())
    )

    return "\n".join(
        [
            "# 개발자용 작업 설명서",
            "",
            "## 한눈에 보기",
            f"- 작업 목표: {goal}",
            f"- 작업 종류: {getattr(seed, 'task_type', 'code')}",
            f"- 프로젝트 유형: {getattr(getattr(seed, 'brownfield_context', None), 'project_type', 'greenfield')}",
            f"- 세션 ID: {state.interview_id}",
            f"- Seed ID: {seed.metadata.seed_id}",
            f"- YAML 파일: {yaml_path}",
            "",
            "## 무엇을 만들면 되는가",
            goal,
            "",
            "## 완료 조건",
            format_bullet_block(acceptance_criteria),
            "",
            "## 반드시 지켜야 할 것",
            format_bullet_block(constraints),
            "",
            "## 기존 프로젝트 참고",
            render_brownfield_context(seed),
            "",
            "## 기대 결과 구조",
            render_ontology_fields(seed),
            "",
            "## 평가 원칙",
            format_bullet_block(evaluation_principles),
            "",
            "## 종료 기준",
            format_bullet_block(exit_conditions),
            "",
            "## 인터뷰 핵심 메모",
            render_interview_notes(state),
            "",
        ]
    )


async def cmd_start(args: argparse.Namespace) -> None:
    ensure_dirs()
    engine = build_engine(args.backend, cwd=args.cwd)
    result = await engine.start_interview(args.context, cwd=args.cwd)
    if result.is_err:
        raise SystemExit(str(result.error))

    state = result.value
    score = await score_state(backend=args.backend, state=state, cwd=args.cwd)
    question_result = await engine.ask_next_question(state)
    if question_result.is_err:
        raise SystemExit(str(question_result.error))

    question = question_result.value
    state.rounds.append(
        InterviewRound(
            round_number=1,
            question=question,
            user_response=None,
        )
    )
    state.mark_updated()
    save_result = await engine.save_state(state)
    if save_result.is_err:
        raise SystemExit(str(save_result.error))
    store_current_session(state.interview_id, args.cwd)

    payload = {
        **state_summary(state),
        "state_path": str(save_result.value),
        "question": format_question(question, score),
        "completed": False,
    }
    if args.json:
        emit_json(payload)
        return
    human_start_output(payload)


async def cmd_answer(args: argparse.Namespace) -> None:
    ensure_dirs()
    engine = build_engine(args.backend, cwd=args.cwd)
    load_result = await engine.load_state(args.session)
    if load_result.is_err:
        raise SystemExit(str(load_result.error))
    state = load_result.value

    if not state.rounds:
        raise SystemExit("No interview rounds found for this session.")

    last_round = state.rounds[-1]
    if last_round.user_response is not None:
        raise SystemExit("There is no pending question. Start or resume the interview first.")

    last_question = last_round.question
    state.rounds.pop()

    if is_completion_signal(args.answer):
        complete_result = await engine.complete_interview(state)
        if complete_result.is_err:
            raise SystemExit(str(complete_result.error))
        state = complete_result.value
        save_result = await engine.save_state(state)
        if save_result.is_err:
            raise SystemExit(str(save_result.error))
        store_current_session(state.interview_id, args.cwd)
        payload = {
            **state_summary(state),
            "completed": True,
            "message": "인터뷰가 마무리되었습니다. 기획서 생성을 진행할 수 있습니다.",
        }
        if args.json:
            emit_json(payload)
            return
        human_answer_output(payload)
        return

    record_result = await engine.record_response(state, args.answer, last_question)
    if record_result.is_err:
        raise SystemExit(str(record_result.error))
    state = record_result.value
    state.clear_stored_ambiguity()

    score = await score_state(backend=args.backend, state=state, cwd=args.cwd)
    if (
        score is not None
        and score.is_ready_for_seed
        and count_answered_rounds(state) >= MIN_ROUNDS_BEFORE_EARLY_EXIT
    ):
        complete_result = await engine.complete_interview(state)
        if complete_result.is_err:
            raise SystemExit(str(complete_result.error))
        state = complete_result.value
        save_result = await engine.save_state(state)
        if save_result.is_err:
            raise SystemExit(str(save_result.error))
        store_current_session(state.interview_id, args.cwd)
        payload = {
            **state_summary(state),
            "completed": True,
            "message": "정보가 충분히 정리되어 기획서 생성 단계로 넘어갈 수 있습니다.",
        }
        if args.json:
            emit_json(payload)
            return
        human_answer_output(payload)
        return

    question_result = await engine.ask_next_question(state)
    if question_result.is_err:
        raise SystemExit(str(question_result.error))
    question = question_result.value

    state.rounds.append(
        InterviewRound(
            round_number=state.current_round_number,
            question=question,
            user_response=None,
        )
    )
    state.mark_updated()
    save_result = await engine.save_state(state)
    if save_result.is_err:
        raise SystemExit(str(save_result.error))
    store_current_session(state.interview_id, args.cwd)

    payload = {
        **state_summary(state),
        "completed": False,
        "question": format_question(question, score),
    }
    if args.json:
        emit_json(payload)
        return
    human_answer_output(payload)


async def cmd_show(args: argparse.Namespace) -> None:
    ensure_dirs()
    path = state_file_path(args.session)
    if not path.exists():
        raise SystemExit(f"Interview state not found: {args.session}")
    state = load_state_from_file(path)
    if args.json:
        print(state.model_dump_json(indent=2))
        return
    human_show_output(
        {
            **state_summary(state),
            "state_path": str(path),
        }
    )


def cmd_list(args: argparse.Namespace) -> None:
    ensure_dirs()
    sessions: list[dict[str, Any]] = []
    for path in list_interview_files():
        state = load_state_from_file(path)
        sessions.append(state_summary(state))
    sessions.sort(key=lambda item: item["updated_at"], reverse=True)
    if args.json:
        emit_json({"sessions": sessions})
        return
    human_list_output(sessions)


async def cmd_seed(args: argparse.Namespace) -> None:
    ensure_dirs()
    engine = build_engine(args.backend, cwd=args.cwd)
    load_result = await engine.load_state(args.session)
    if load_result.is_err:
        raise SystemExit(str(load_result.error))
    state = load_result.value

    score = load_stored_ambiguity_score(state)
    if score is None:
        score = await score_state(backend=args.backend, state=state, cwd=args.cwd)
        if score is None:
            raise SystemExit("Failed to calculate ambiguity score.")
        save_result = await engine.save_state(state)
        if save_result.is_err:
            raise SystemExit(str(save_result.error))

    if not score.is_ready_for_seed and not args.force:
        clarification_questions = AmbiguityScorer(
            llm_adapter=build_adapter(args.backend, use_case="interview", cwd=args.cwd),
            model=get_clarification_model((args.backend or DEFAULT_BACKEND).strip().lower()),
            max_retries=1,
        ).generate_clarification_questions(score.breakdown)
        payload = {
            "session_id": args.session,
            "ambiguity_score": score.overall_score,
            "seed_ready": False,
            "message": "Ambiguity is still too high for seed generation.",
            "clarification_questions": clarification_questions,
        }
        if args.json:
            emit_json(payload)
            return
        human_seed_blocked_output(payload)
        return

    score_for_generation = score
    if args.force and not score.is_ready_for_seed:
        score_for_generation = AmbiguityScore(
            overall_score=min(score.overall_score, 0.19),
            breakdown=score.breakdown,
        )

    adapter = build_adapter(args.backend, use_case="default", cwd=args.cwd)
    generator = SeedGenerator(
        llm_adapter=adapter,
        model=get_clarification_model((args.backend or DEFAULT_BACKEND).strip().lower()),
        output_dir=SEED_DIR,
    )
    seed_result = await generator.generate(state, score_for_generation)
    if seed_result.is_err:
        raise SystemExit(str(seed_result.error))
    seed = seed_result.value
    out_path = Path(args.out).expanduser() if args.out else SEED_DIR / f"{seed.metadata.seed_id}.yaml"
    save_result = await generator.save_seed(seed, out_path)
    if save_result.is_err:
        raise SystemExit(str(save_result.error))
    md_path = save_result.value.with_suffix(".md")
    md_path.write_text(
        build_seed_markdown(state, seed, save_result.value),
        encoding="utf-8",
    )

    payload = {
        "session_id": args.session,
        "seed_id": seed.metadata.seed_id,
        "ambiguity_score": seed.metadata.ambiguity_score,
        "seed_ready": score.is_ready_for_seed,
        "path": str(save_result.value),
        "md_path": str(md_path),
    }
    if args.json:
        emit_json(payload)
        return
    human_seed_output(payload)


def cmd_cleanup(args: argparse.Namespace) -> None:
    ensure_dirs()
    cutoff = datetime.now(timezone.utc) - timedelta(days=args.days)
    if args.status == "both":
        allowed = {InterviewStatus.COMPLETED.value, InterviewStatus.ABORTED.value}
    elif args.status == "all":
        allowed = {
            InterviewStatus.IN_PROGRESS.value,
            InterviewStatus.COMPLETED.value,
            InterviewStatus.ABORTED.value,
        }
    else:
        allowed = {args.status}

    deleted_sessions: list[str] = []
    deleted_seed_paths: list[str] = []

    for path in list_interview_files():
        state = load_state_from_file(path)
        if state.status.value not in allowed:
            continue
        if state.updated_at <= cutoff:
            deleted_sessions.append(state.interview_id)
            if not args.dry_run:
                path.unlink(missing_ok=True)

    if args.remove_seeds:
        for seed_path in sorted(SEED_DIR.glob("*.yaml")):
            modified = datetime.fromtimestamp(seed_path.stat().st_mtime, tz=timezone.utc)
            if modified <= cutoff:
                deleted_seed_paths.append(str(seed_path))
                md_path = seed_path.with_suffix(".md")
                if md_path.exists():
                    deleted_seed_paths.append(str(md_path))
                if not args.dry_run:
                    seed_path.unlink(missing_ok=True)
                    md_path.unlink(missing_ok=True)

    payload = {
        "deleted_sessions": deleted_sessions,
        "deleted_seed_paths": deleted_seed_paths,
        "count": len(deleted_sessions),
        "dry_run": args.dry_run,
    }
    if args.json:
        emit_json(payload)
        return
    human_cleanup_output(payload)


async def async_main(args: argparse.Namespace) -> None:
    if args.command == "start":
        await cmd_start(args)
        return
    if args.command == "answer":
        await cmd_answer(args)
        return
    if args.command == "show":
        await cmd_show(args)
        return
    if args.command == "seed":
        await cmd_seed(args)
        return

    if args.command == "list":
        cmd_list(args)
        return
    if args.command == "cleanup":
        cmd_cleanup(args)
        return

    raise SystemExit(f"Unknown command: {args.command}")


def main() -> None:
    args = parse_args()
    asyncio.run(async_main(args))


if __name__ == "__main__":
    main()
