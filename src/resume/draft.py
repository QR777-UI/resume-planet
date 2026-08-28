"""本地单用户简历草稿持久化。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .service import InterviewState


DEFAULT_DRAFT_PATH = Path(__file__).resolve().parents[2] / "data" / "resume_draft.json"


def save_draft(
    state: InterviewState,
    *,
    base_resume: str = "",
    tailored_resume: str = "",
    resume_candidate: str | None = None,
    resume_pending: list[dict[str, str]] | None = None,
    jd_text: str | None = None,
    jd_result: dict[str, Any] | None = None,
    path: Path = DEFAULT_DRAFT_PATH,
) -> None:
    """原子保存，避免页面或进程中断时留下半个 JSON 文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = load_draft(path) or {}
    payload = {
        "version": 1,
        "interview": {
            "answers": state.answers,
            "messages": state.messages,
            "current_index": state.current_index,
        },
        "base_resume": base_resume,
        "tailored_resume": tailored_resume,
        "resume_candidate": (
            resume_candidate if resume_candidate is not None else existing.get("resume_candidate", "")
        ),
        "resume_pending": (
            resume_pending if resume_pending is not None else existing.get("resume_pending", [])
        ),
        "jd_text": jd_text if jd_text is not None else existing.get("jd_text", ""),
        "jd_result": jd_result if jd_result is not None else existing.get("jd_result"),
    }
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, path)


def load_draft(path: Path = DEFAULT_DRAFT_PATH) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        interview = payload.get("interview", {})
        state = InterviewState(
            answers=dict(interview.get("answers", {})),
            messages=list(interview.get("messages", [])),
            current_index=int(interview.get("current_index", 0)),
        )
        return {
            "state": state,
            "base_resume": str(payload.get("base_resume", "")),
            "tailored_resume": str(payload.get("tailored_resume", "")),
            "resume_candidate": str(payload.get("resume_candidate", "")),
            "resume_pending": list(payload.get("resume_pending", [])),
            "jd_text": str(payload.get("jd_text", "")),
            "jd_result": payload.get("jd_result"),
        }
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None


def delete_draft(path: Path = DEFAULT_DRAFT_PATH) -> None:
    path.unlink(missing_ok=True)
