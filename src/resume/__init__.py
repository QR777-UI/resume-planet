"""AI 简历工作台核心能力；重量级依赖按需加载。"""

from .models import ResumeData, ResumeEntry

__all__ = ["InterviewEngine", "ResumeData", "ResumeEntry", "ResumeService"]


def __getattr__(name: str):
    if name in {"InterviewEngine", "ResumeService"}:
        from .service import InterviewEngine, ResumeService
        return {"InterviewEngine": InterviewEngine, "ResumeService": ResumeService}[name]
    raise AttributeError(name)
