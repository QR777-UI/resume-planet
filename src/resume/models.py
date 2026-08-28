"""简历的结构化数据模型。

第一版保持字段克制，但所有可重复模块都使用列表，为后续表单编辑、排序和
局部 AI 修改保留稳定的数据边界。
"""

from __future__ import annotations

from dataclasses import dataclass, field


def _clean(value: str | None) -> str:
    return (value or "").strip()


def _lines(value: str | None) -> list[str]:
    return [line.strip(" -•\t") for line in _clean(value).splitlines() if line.strip(" -•\t")]


@dataclass
class ResumeEntry:
    title: str = ""
    organization: str = ""
    location: str = ""
    start_date: str = ""
    end_date: str = ""
    bullets: list[str] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not any((self.title, self.organization, self.location, self.start_date, self.end_date, *self.bullets))


@dataclass
class ResumeData:
    name: str
    contact: str
    target_role: str = ""
    summary: str = ""
    education: list[ResumeEntry] = field(default_factory=list)
    experience: list[ResumeEntry] = field(default_factory=list)
    projects: list[ResumeEntry] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)

    @property
    def can_generate(self) -> bool:
        return bool(self.name.strip() and self.contact.strip())

    def visible_sections(self) -> list[tuple[str, list[ResumeEntry] | list[str]]]:
        sections: list[tuple[str, list[ResumeEntry] | list[str]]] = []
        for title, entries in (
            ("教育经历", self.education),
            ("工作 / 实习经历", self.experience),
            ("项目经历", self.projects),
        ):
            visible = [entry for entry in entries if not entry.is_empty]
            if visible:
                sections.append((title, visible))
        if any(item.strip() for item in self.skills):
            sections.append(("专业技能", [item.strip() for item in self.skills if item.strip()]))
        return sections

    @classmethod
    def from_answers(cls, answers: dict[str, str]) -> "ResumeData":
        """把现有访谈答案无损迁移到第一版结构化模型。"""
        project_text = _clean(answers.get("project"))
        projects: list[ResumeEntry] = []
        if project_text and project_text not in {"无", "暂无", "没有", "暂无项目", "没有项目"}:
            bullets = []
            for key in ("actions", "challenge", "results"):
                bullets.extend(_lines(answers.get(key)))
            projects.append(ResumeEntry(title=project_text, bullets=bullets))

        education = _clean(answers.get("education"))
        experience = _clean(answers.get("experience"))
        return cls(
            name=_clean(answers.get("name")),
            contact=_clean(answers.get("contact")),
            target_role=_clean(answers.get("target_role")),
            education=[ResumeEntry(title=education)] if education else [],
            experience=[ResumeEntry(bullets=_lines(experience))] if experience else [],
            projects=projects,
            skills=_lines(answers.get("skills")),
        )
