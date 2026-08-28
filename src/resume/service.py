"""访谈式经历采集、基础简历生成与 JD 匹配。"""

from __future__ import annotations

import html
import json
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any

from openai import OpenAI
from dotenv import load_dotenv


# 与主项目共用上级目录中的 .env；python-dotenv 会从当前项目向上查找。
load_dotenv()

logger = logging.getLogger(__name__)


INTERVIEW_STEPS = [
    ("name", "先认识一下你：怎么称呼？"),
    ("target_role", "你目前最想申请什么岗位？也可以说 2—3 个相近方向。"),
    ("contact", "请留下希望展示在简历上的联系方式和所在城市。隐私信息也可以稍后手动填写。"),
    ("education", "介绍一下你的教育经历：学校、专业、学历和起止时间。"),
    ("experience", "请讲讲最值得写进简历的一段工作、实习或校园经历。先按你习惯的方式说，不用组织成简历语言。"),
    ("project", "再选一个最能证明你能力的项目：它解决什么问题，你在其中负责什么？"),
    ("actions", "在这段经历或项目里，你具体做了哪些事？用了什么方法、工具或技术？"),
    ("challenge", "过程中最难的问题是什么？你如何判断并解决它？"),
    ("results", "最后产生了什么结果？有没有用户量、效率、准确率、收入、成本或时间等可确认的数据？没有也没关系。"),
    ("skills", "最后，请列出你真正使用过的技能、工具、语言、证书或作品链接。"),
]


def is_empty_answer(text: str) -> bool:
    """识别“没有该经历”的回答；按钮是主路径，文本识别只作兼容兜底。"""
    normalized = re.sub(r"[\s，。,.！!？?、]", "", text).lower()
    if normalized in {
        "无", "没有", "暂无", "无项目", "没有项目", "暂无项目", "没做过", "不适用", "none", "no",
        "为", "wu", "w", "5", "否",
    }:
        return True
    return bool(re.fullmatch(r"(?:暂时|目前|现在)?(?:还)?没(?:有|做过)?(?:相关)?(?:项目|经历)?", normalized))


@dataclass
class InterviewState:
    answers: dict[str, str] = field(default_factory=dict)
    messages: list[dict[str, str]] = field(default_factory=list)
    current_index: int = 0

    @property
    def complete(self) -> bool:
        return self.current_index >= len(INTERVIEW_STEPS)

    @property
    def progress(self) -> float:
        return min(1.0, self.current_index / len(INTERVIEW_STEPS))


def reconcile_interview_state(state: InterviewState) -> InterviewState:
    """修复热更新前遗留的无效项目路径，保证状态与答案一致。"""
    project = state.answers.get("project", "")
    if not project or not is_empty_answer(project):
        return state
    state.answers["project"] = "无"
    dependent_fields = {"actions", "challenge", "results"}
    for field_name in dependent_fields:
        state.answers.pop(field_name, None)
    state.messages = [
        message for message in state.messages
        if message.get("field") not in dependent_fields
    ]
    skills_index = next(index for index, item in enumerate(INTERVIEW_STEPS) if item[0] == "skills")
    if state.current_index < skills_index:
        state.current_index = skills_index
    while state.current_index < len(INTERVIEW_STEPS):
        next_key = INTERVIEW_STEPS[state.current_index][0]
        if next_key not in state.answers:
            break
        state.current_index += 1
    if not state.complete:
        has_current_prompt = any(
            message.get("role") == "assistant"
            and message.get("field") == INTERVIEW_STEPS[state.current_index][0]
            for message in state.messages[-2:]
        )
        if not has_current_prompt:
            next_key, next_question = INTERVIEW_STEPS[state.current_index]
            state.messages.append({"role": "assistant", "content": next_question, "field": next_key})
    return state


class InterviewEngine:
    """确定性访谈状态机；模型可在每轮补充更自然的追问。"""

    def start(self) -> InterviewState:
        state = InterviewState()
        state.messages.append({"role": "assistant", "content": INTERVIEW_STEPS[0][1], "field": INTERVIEW_STEPS[0][0]})
        return state

    def answer(self, state: InterviewState, text: str) -> InterviewState:
        text = text.strip()
        if not text or state.complete:
            return state
        key, _ = INTERVIEW_STEPS[state.current_index]
        if key == "project" and self.is_empty_answer(text):
            # 在项目问题的语境中，“为”通常是“无”的单字误输，统一保存为明确事实。
            text = "无"
        state.answers[key] = text
        state.messages.append({"role": "user", "content": text, "field": key})
        state.current_index += 1
        if key == "project" and self.is_empty_answer(text):
            # 用户明确没有项目时，不再追问项目行动、难点和成果。
            state.current_index = self._index_of("skills")
        while state.current_index < len(INTERVIEW_STEPS):
            next_key = INTERVIEW_STEPS[state.current_index][0]
            if next_key not in state.answers:
                break
            state.current_index += 1
        if state.complete:
            state.messages.append({
                "role": "assistant",
                "content": "信息采集完成。我会先生成一份基础简历；所有事实仍由你确认，不会擅自补造经历。",
            })
        else:
            next_key, next_question = INTERVIEW_STEPS[state.current_index]
            state.messages.append({"role": "assistant", "content": next_question, "field": next_key})
        return state

    def edit_answer(self, state: InterviewState, key: str, text: str) -> InterviewState:
        """修改已采集事实，同时保持访谈状态与后续问题一致。"""
        valid_keys = {item[0] for item in INTERVIEW_STEPS}
        if key not in valid_keys or key not in state.answers or not text.strip():
            return state
        old_value = state.answers[key]
        new_value = text.strip()
        if key == "project" and self.is_empty_answer(new_value):
            new_value = "无"
        state.answers[key] = new_value
        for message in state.messages:
            if message.get("role") == "user" and message.get("field") == key:
                message["content"] = new_value

        if key == "project":
            if self.is_empty_answer(new_value):
                for dependent in ("actions", "challenge", "results"):
                    state.answers.pop(dependent, None)
                # 移除已经失去前提的旧对话。
                state.messages = [
                    message for message in state.messages
                    if message.get("field") not in {"actions", "challenge", "results"}
                ]
                state.current_index = self._index_of("skills")
                while state.current_index < len(INTERVIEW_STEPS):
                    next_key = INTERVIEW_STEPS[state.current_index][0]
                    if next_key not in state.answers:
                        break
                    state.current_index += 1
                state.messages = [
                    message for message in state.messages
                    if not (
                        message.get("role") == "assistant"
                        and message.get("content", "").startswith("信息采集完成")
                    )
                ]
                if state.complete:
                    state.messages.append({
                        "role": "assistant",
                        "content": "已按“无项目”更新，项目相关追问已移除。信息采集完成，请重新生成基础简历。",
                    })
                else:
                    next_key, next_question = INTERVIEW_STEPS[state.current_index]
                    state.messages.append({
                        "role": "assistant", "content": next_question, "field": next_key
                    })
            elif self.is_empty_answer(old_value):
                # 从“无项目”改为有项目时，恢复尚未采集的项目追问。
                state.current_index = self._index_of("actions")
                state.messages = [
                    message for message in state.messages
                    if not (
                        message.get("role") == "assistant"
                        and message.get("content", "").startswith("信息采集完成")
                    )
                ]
                state.messages.append({
                    "role": "assistant",
                    "content": INTERVIEW_STEPS[state.current_index][1],
                    "field": "actions",
                })
        return state

    @staticmethod
    def is_empty_answer(text: str) -> bool:
        return is_empty_answer(text)

    @staticmethod
    def _index_of(key: str) -> int:
        return next(index for index, item in enumerate(INTERVIEW_STEPS) if item[0] == key)


class ResumeService:
    def __init__(self) -> None:
        api_key = os.getenv("DEEPSEEK_API_KEY") or os.getenv("OPENAI_API_KEY")
        base_url = os.getenv("DEEPSEEK_BASE_URL") if os.getenv("DEEPSEEK_API_KEY") else None
        if os.getenv("CODEX_SANDBOX_NETWORK_DISABLED") == "1":
            # 保留 Streamlit 当前会话，通过仅监听本机的联网进程转发请求。
            base_url = os.getenv("DEEPSEEK_LOCAL_PROXY", "http://127.0.0.1:8503")
        self.model = os.getenv("MODEL_NAME", "deepseek-chat")
        self.client = OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=90.0,
            max_retries=3,
        ) if api_key else None

    def generate_base_resume(self, answers: dict[str, str]) -> str:
        package = self.generate_base_resume_package(answers)
        return package["resume_markdown"]

    def optimize_existing_resume(self, resume_text: str, target_role: str = "") -> dict[str, Any]:
        resume_text = resume_text.strip()
        if not resume_text:
            raise ValueError("请先上传旧简历，或粘贴旧简历文字。")
        if not self.client:
            raise RuntimeError("尚未配置 DeepSeek API，旧简历文字已保留，请配置后重试。")
        prompt = (
            "请把下面的旧简历优化为一份一页优先的中文 Markdown 简历。\n"
            "必须对口语、冗余和结构进行真正的提炼，不是原文转抄。经历采用动作 + 方法 + 结果的表达，"
            "但只能使用原简历明确存在的事实，不得新增公司、头衔、项目、技能、工具、数据或成果。"
            "允许从已确认的具体行为中提炼出其直接支持的能力，例如组织活动可以体现组织协调能力；"
            "这种能力总结应克制、可追溯，不得使用精通、卓越等无证据程度词。"
            "正式简历面向 HR，不使用‘体现了、展现了、锻炼了某能力’等旁观者点评语气；"
            "应改为‘具备某能力’或把能力自然写入行动表述。"
            "无法确认的内容不要写入正文，而是在 pending 中提出具体问题。完全空白的模块不要输出。\n"
            "只输出 JSON：{\"resume_markdown\":\"完整 Markdown 简历\",\"pending\":["
            "{\"id\":\"p1\",\"question\":\"问题\",\"proposed_text\":\"建议文字\",\"reason\":\"原因\"}]}。\n"
            f"【目标方向】\n{target_role.strip() or '未指定，按通用求职简历优化'}\n\n"
            f"【旧简历原文】\n{resume_text}"
        )
        try:
            result = self._chat_json(prompt)
            resume_markdown = str(result.get("resume_markdown", "")).strip()
            if not resume_markdown:
                raise RuntimeError("模型没有返回简历正文")
            return {"resume_markdown": resume_markdown, "pending": result.get("pending", [])}
        except Exception as exc:
            logger.exception("旧简历优化失败")
            detail = self._safe_error_detail(exc)
            raise RuntimeError(f"旧简历优化暂时失败（{detail}），原文已保留，可直接重试。") from exc

    def generate_base_resume_package(self, answers: dict[str, str]) -> dict[str, Any]:
        if not answers.get("name", "").strip() or not answers.get("contact", "").strip():
            raise ValueError("填写姓名和联系方式后才能生成简历。")
        if not self.client:
            raise RuntimeError("尚未配置 DeepSeek API，访谈内容已保留，请配置后重试。")
        try:
            result = self._chat_json(self._base_resume_prompt(answers))
            resume_markdown = str(result.get("resume_markdown", "")).strip()
            if not resume_markdown:
                raise RuntimeError("模型没有返回简历正文")
            pending = []
            for index, item in enumerate(result.get("pending", [])):
                if not isinstance(item, dict):
                    continue
                item_id = re.sub(r"[^A-Za-z0-9_-]", "", str(item.get("id", ""))) or f"p{index + 1}"
                pending.append({
                    "id": item_id,
                    "question": str(item.get("question", "")).strip(),
                    "proposed_text": str(item.get("proposed_text", "")).strip(),
                    "reason": str(item.get("reason", "")).strip(),
                })
            return {"resume_markdown": resume_markdown, "pending": pending}
        except Exception as exc:
            logger.exception("DeepSeek 基础简历生成失败")
            detail = self._safe_error_detail(exc)
            raise RuntimeError(f"AI 生成暂时失败（{detail}），访谈内容已保留，可直接重试。") from exc

    def regenerate_from_fact_master(
        self,
        fact_master: list[dict[str, str]] | None,
        current_resume: str = "",
    ) -> dict[str, Any]:
        facts = self._normalize_fact_master(fact_master)
        if not facts:
            raise ValueError("事实母版为空，至少保留一条确认事实后才能重新生成简历。")
        if not self.client:
            raise RuntimeError("尚未配置 DeepSeek API，事实母版和当前简历已保留，请配置后重试。")
        prompt = (
            "你是一位资深中文简历优化专家。请根据结构化事实母版重新生成一份一页优先的 Markdown 基础简历。\n"
            "事实母版是唯一硬事实来源；当前简历只用于参考栏目、语气和排版，不能作为新增事实来源。\n"
            "必须真正提炼口语表达，允许从具体行为中总结其直接支持的克制能力，但不得新增公司、头衔、项目、"
            "动作、工具、技能、数字、时间、成果或主导程度。空白、稍后填写和无此经历不输出。\n"
            "正式简历直接写候选人具备的能力或行动，不使用‘体现/展现/锻炼了某能力’的旁观者语气。\n"
            "只输出 JSON：{\"resume_markdown\":\"完整简历\",\"pending\":[]}。无法确认的增强建议只进入 pending，"
            "不得写入 resume_markdown。\n\n【结构化事实母版】\n"
            + self._fact_master_text(facts)
            + "\n\n【当前基础简历（仅供样式参考）】\n"
            + (current_resume.strip() or "无")
        )
        try:
            result = self._chat_json(prompt)
            resume_markdown = str(result.get("resume_markdown", "")).strip()
            if not resume_markdown:
                raise RuntimeError("模型没有返回简历正文")
            return {"resume_markdown": resume_markdown, "pending": result.get("pending", [])}
        except Exception as exc:
            logger.exception("事实母版同步基础简历失败")
            detail = self._safe_error_detail(exc)
            raise RuntimeError(f"基础简历同步暂时失败（{detail}），原版本和事实母版均已保留。") from exc

    def revise_resume_fragment(
        self,
        resume: str,
        target_kind: str,
        target_label: str,
        target_text: str,
        instruction: str,
        fact_master: list[dict[str, str]] | None = None,
        jd: str = "",
    ) -> dict[str, Any]:
        """只改写用户选中的简历片段，并返回候选稿与事实安全稿供用户决定。"""
        resume = resume.strip()
        target_text = target_text.strip()
        instruction = instruction.strip()
        target_kind = target_kind.strip().lower()
        target_label = target_label.strip() or "所选内容"
        if not resume:
            raise ValueError("请先生成简历后再进行局部修改。")
        if not target_text:
            raise ValueError("没有读取到需要修改的内容，请重新选择模块或经历。")
        if target_text not in resume:
            raise ValueError("所选内容已经变化，请重新选择后再修改。")
        if not instruction:
            raise ValueError("请先告诉 AI 你希望怎样修改这段内容。")
        if target_kind not in {"section", "entry"}:
            raise ValueError("暂时只支持修改整个模块或单条经历。")
        if len(instruction) > 1200:
            raise ValueError("单次修改要求不能超过 1200 字，请拆成更小的修改任务。")
        facts = self._normalize_fact_master(fact_master)
        if not self.client:
            raise RuntimeError("尚未配置 DeepSeek API，当前简历和修改要求已保留，请配置后重试。")

        try:
            generation = self._chat_json(self._fragment_revision_prompt(
                resume, target_kind, target_label, target_text, instruction, facts, jd
            ), temperature=0.35)
            revised_text = str(generation.get("revised_text", "")).strip()
            if not revised_text:
                raise RuntimeError("模型没有返回修改后的内容")
            if revised_text.startswith("## ") and not target_text.startswith("## "):
                # 前端传入的是模块正文，防止模型重复生成模块标题破坏现有结构。
                revised_text = re.sub(r"^##\s+[^\n]+\n+", "", revised_text, count=1).strip()
            revised_text = self._preserve_fragment_heading(target_text, revised_text)
            if revised_text == target_text:
                generation = self._chat_json(self._fragment_forced_rewrite_prompt(
                    target_kind, target_label, target_text, instruction, facts, jd
                ), temperature=0.65)
                candidates = generation.get("candidates", [])
                candidate_texts: list[tuple[str, str]] = []
                for candidate in candidates if isinstance(candidates, list) else []:
                    strategy = str(candidate.get("strategy", "")) if isinstance(candidate, dict) else ""
                    value = candidate.get("text", "") if isinstance(candidate, dict) else candidate
                    candidate_texts.append((strategy, str(value).strip()))
                candidate_texts.append(("fallback", str(generation.get("revised_text", "")).strip()))
                preferred_strategy = (
                    "concise_restructure" if re.search(r"精简|压缩|简洁|缩短", instruction)
                    else "ability_first" if re.search(r"能力|价值|优势|亮点", instruction)
                    else "action_first"
                )
                ordered_candidates = sorted(candidate_texts, key=lambda item: item[0] != preferred_strategy)
                selected_strategy, revised_text = next(((strategy, item) for strategy, item in ordered_candidates if item and item != target_text), ("", ""))
                strategy_labels = {"action_first": "动作与职责链路", "ability_first": "能力与价值", "concise_restructure": "精简与信息重组"}
                if selected_strategy in strategy_labels:
                    generation["summary"] = f"已采用“{strategy_labels[selected_strategy]}”策略完成可见改写，并保持原有事实边界。"
                    generation["changes"] = [f"按{strategy_labels[selected_strategy]}重组表达", "保留原有事实与 Markdown 范围"]
                if revised_text.startswith("## ") and not target_text.startswith("## "):
                    revised_text = re.sub(r"^##\s+[^\n]+\n+", "", revised_text, count=1).strip()
                revised_text = self._preserve_fragment_heading(target_text, revised_text)
                if not revised_text or revised_text == target_text:
                    raise RuntimeError("AI 没有产生实际修改，请把要求写得更具体后重试")
            changes = generation.get("changes", [])
            if not isinstance(changes, list):
                changes = []
            summary = str(generation.get("summary", "已按你的要求完成局部优化。"))
        except Exception as exc:
            logger.exception("简历局部修改生成失败")
            detail = self._safe_error_detail(exc)
            raise RuntimeError(f"局部修改暂时失败（{detail}），原文和修改要求均已保留。") from exc

        safe_text = revised_text
        audit: dict[str, Any]
        try:
            audit_result = self._chat_json(self._fragment_audit_prompt(
                resume, target_label, target_text, revised_text, facts
            ))
            safe_text = str(audit_result.get("safe_text", "")).strip() or revised_text
            raw_corrections = audit_result.get("corrections", [])
            corrections = []
            for item in raw_corrections if isinstance(raw_corrections, list) else []:
                if not isinstance(item, dict):
                    continue
                risk_level = str(item.get("risk_level", "yellow")).lower()
                if risk_level not in {"yellow", "red"}:
                    risk_level = "yellow"
                category = str(item.get("category", "wording"))
                if category not in {"wording", "new_fact"}:
                    category = "new_fact" if risk_level == "red" else "wording"
                if category == "new_fact":
                    risk_level = "red"
                corrections.append({
                    "before": str(item.get("before", "")),
                    "after": str(item.get("after", "")),
                    "reason": str(item.get("reason", "")),
                    "evidence": str(item.get("evidence", "")),
                    "category": category,
                    "risk_level": risk_level,
                })
            audit_status = str(audit_result.get("status", "needs_review"))
            if corrections and audit_status == "passed":
                audit_status = "corrected"
            audit = {
                "status": audit_status,
                "summary": str(audit_result.get("summary", "已完成局部事实检查。")),
                "supported_inferences": audit_result.get("supported_inferences", []),
                "corrections": corrections,
            }
        except Exception:
            logger.exception("简历局部修改事实审计失败")
            audit = {
                "status": "needs_review",
                "summary": "自动事实审计暂时未完成，请人工核对后再采用。",
                "supported_inferences": [],
                "corrections": [],
            }
        return {
            "target_kind": target_kind,
            "target_label": target_label,
            "original_text": target_text,
            "revised_text": revised_text,
            "safe_text": safe_text,
            "summary": summary,
            "changes": [str(item) for item in changes if str(item).strip()],
            "audit": audit,
        }

    def finalize_base_resume(self, resume_markdown: str, confirmed: list[str]) -> str:
        """只把用户明确确认的建议合并到正式简历。"""
        confirmed = [item.strip() for item in confirmed if item.strip()]
        if not confirmed:
            return resume_markdown.strip()
        prompt = (
            "请把用户刚刚确认的补充事实合并到对应经历中，生成完整中文 Markdown 简历。"
            "保持原有事实，不增加任何新的动作、工具、数据或结果；去重并使用专业简历表达。"
            "只输出简历正文，不解释。\n\n【当前简历】\n"
            + resume_markdown
            + "\n\n【用户确认的补充事实】\n"
            + "\n".join(f"- {item}" for item in confirmed)
        )
        try:
            return self._chat(prompt)
        except Exception as exc:
            logger.exception("DeepSeek 正式简历合并失败")
            detail = self._safe_error_detail(exc)
            raise RuntimeError(f"确认内容合并失败（{detail}），已确认内容仍保留在页面中。") from exc

    @staticmethod
    def resolve_pending(
        resume_markdown: str,
        pending: list[dict[str, str]],
        decisions: dict[str, str] | None = None,
    ) -> str:
        decisions = decisions or {}
        known_ids = {item["id"] for item in pending}
        pattern = re.compile(r"\{\{PENDING:([A-Za-z0-9_-]+)\}\}(.*?)\{\{/PENDING\}\}", re.S)

        def replace(match: re.Match[str]) -> str:
            item_id = match.group(1)
            if item_id not in known_ids:
                return ""
            return decisions.get(item_id, "").strip()

        resolved = pattern.sub(replace, resume_markdown)
        return re.sub(r"\n{3,}", "\n\n", resolved).strip()

    def tailor_resume(
        self,
        resume: str,
        jd: str,
        instructions: str = "",
        confirmed_facts: list[str] | None = None,
        fact_master: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        jd = jd.strip()
        if not jd:
            raise ValueError("请先粘贴岗位描述（JD）。")
        if not resume.strip():
            raise ValueError("请先生成或粘贴基础简历。")
        confirmed_facts = [item.strip() for item in (confirmed_facts or []) if item.strip()]
        fact_master = self._normalize_fact_master(fact_master)
        keywords = self.extract_keywords(jd)
        matched = [word for word in keywords if word.lower() in resume.lower()]
        missing = [word for word in keywords if word not in matched]
        score = round(100 * len(matched) / max(1, len(keywords)))
        if not self.client:
            raise RuntimeError("尚未配置 DeepSeek API，基础简历与 JD 已保留，请配置后重试。")
        try:
            tailored = self._chat(self._tailor_prompt(resume, jd, instructions, confirmed_facts, fact_master))
        except Exception as exc:
            logger.exception("DeepSeek JD 定制失败")
            detail = self._safe_error_detail(exc)
            raise RuntimeError(f"JD 定制暂时失败（{detail}），基础简历与 JD 已保留，可直接重试。") from exc
        draft_resume = tailored
        audited_resume = tailored
        audit: dict[str, Any]
        try:
            audit_result = self._chat_json(self._tailor_audit_prompt(resume, confirmed_facts, tailored, fact_master))
            audited_resume = str(audit_result.get("safe_resume", "")).strip()
            if not audited_resume:
                audited_resume = draft_resume
            raw_corrections = audit_result.get("corrections", [])
            corrections = []
            for item in raw_corrections if isinstance(raw_corrections, list) else []:
                if not isinstance(item, dict):
                    continue
                risk_level = str(item.get("risk_level", "yellow")).lower()
                if risk_level not in {"yellow", "red"}:
                    risk_level = "yellow"
                category = str(item.get("category", "wording"))
                if category not in {"wording", "new_fact"}:
                    category = "new_fact" if risk_level == "red" else "wording"
                if category == "new_fact":
                    risk_level = "red"
                corrections.append({
                    "before": str(item.get("before", "")),
                    "after": str(item.get("after", "")),
                    "reason": str(item.get("reason", "")),
                    "evidence": str(item.get("evidence", "")),
                    "category": category,
                    "risk_level": risk_level,
                })
            unsupported_claims = audit_result.get("unsupported_claims", [])
            audit_status = str(audit_result.get("status", "needs_review"))
            if corrections and audit_status == "passed":
                audit_status = "corrected"
            audit = {
                "status": audit_status,
                "summary": str(audit_result.get("summary", "已完成事实边界检查。")),
                "supported_inferences": audit_result.get("supported_inferences", []),
                "unsupported_claims": unsupported_claims,
                "corrections": corrections,
            }
        except Exception as exc:
            logger.exception("岗位定制简历二次事实审计失败")
            audit = {
                "status": "needs_review",
                "summary": "自动事实审计暂时未完成，请在投递前人工检查定制稿。",
                "supported_inferences": [],
                "unsupported_claims": [],
                "corrections": [],
            }
        return {
            "score": score,
            "keywords": keywords,
            "matched": matched,
            "missing": missing,
            # 默认保留优化稿；审计稿只是建议，是否采用由用户逐条决定。
            "resume": draft_resume,
            "audited_resume": audited_resume,
            "audit": audit,
            "agent_trace": [
                {
                    "stage": "事实确认",
                    "status": "completed",
                    "detail": f"纳入 {len(confirmed_facts)} 条用户本轮明确确认的补充事实。",
                },
                {
                    "stage": "岗位定制",
                    "status": "completed",
                    "detail": "根据 JD 重排和改写事实母版，未使用未确认信息。",
                },
                {
                    "stage": "事实审计",
                    "status": "completed" if audit["status"] in {"passed", "corrected"} else "warning",
                    "detail": "审计只提供风险提示与备选表达，不会自动覆盖优化稿。",
                },
            ],
        }

    def analyze_jd(self, resume: str, jd: str, fact_master: list[dict[str, str]] | None = None) -> dict[str, Any]:
        jd = jd.strip()
        if not jd:
            raise ValueError("请先粘贴岗位描述（JD）。")
        if not resume.strip():
            raise ValueError("请先生成或粘贴基础简历。")
        if not self.client:
            raise RuntimeError("尚未配置 DeepSeek API，基础简历与 JD 已保留，请配置后重试。")
        try:
            result = self._chat_json(self._jd_analysis_prompt(resume, jd, self._normalize_fact_master(fact_master)))
            result.setdefault("basic_info", {})
            result.setdefault("responsibilities", [])
            result.setdefault("requirements", [])
            result.setdefault("matches", [])
            result.setdefault("hard_gaps", [])
            result.setdefault("unverified", [])
            result.setdefault("highlights", [])
            result.setdefault("strategies", [])
            result.setdefault("risks", [])
            result.setdefault("overall_score", 0)
            result.setdefault("recommendation", {"decision": "观望", "reason": "信息不足"})
            return result
        except Exception as exc:
            logger.exception("DeepSeek JD 分析失败")
            detail = self._safe_error_detail(exc)
            raise RuntimeError(f"岗位分析暂时失败（{detail}），JD 和简历已保留，可直接重试。") from exc

    def evaluate_jd_evidence(
        self,
        resume: str,
        jd: str,
        requirement: str,
        question: str,
        answer: str,
        history: list[dict[str, str]] | None = None,
        fact_master: list[dict[str, str]] | None = None,
        follow_up_count: int = 0,
    ) -> dict[str, str]:
        """判断当前回答是否足以作为 JD 匹配证据；AI 只追问，不代替用户补事实。"""
        resume, jd = resume.strip(), jd.strip()
        requirement, question, answer = requirement.strip(), question.strip(), answer.strip()
        if not resume or not jd:
            raise ValueError("请先完成基础简历和岗位分析。")
        if not requirement or not question:
            raise ValueError("当前缺少需要核实的岗位要求，请重新分析 JD。")
        if not answer:
            raise ValueError("请先回答当前问题，或选择“确实没有 / 稍后再填”。")
        if answer in {"无相关经历或能力", "确实没有"}:
            return {"status": "insufficient", "follow_up_question": "", "summary": "用户确认暂无相关经历或能力。", "reason": "用户主动结束该分支。"}
        if answer == "稍后再填":
            return {"status": "later", "follow_up_question": "", "summary": "该问题已标记为稍后再填。", "reason": "暂不继续追问。"}
        if not self.client:
            raise RuntimeError("尚未配置 DeepSeek API，当前访谈回答已保留，请配置后重试。")
        safe_history = []
        for item in (history or [])[-4:]:
            if not isinstance(item, dict):
                continue
            safe_history.append({"question": str(item.get("question", ""))[:500], "answer": str(item.get("answer", ""))[:1200]})
        try:
            result = self._chat_json(self._jd_evidence_interview_prompt(
                resume, jd, requirement, question, answer, safe_history,
                self._normalize_fact_master(fact_master), follow_up_count,
            ), temperature=0.2)
        except Exception as exc:
            logger.exception("JD 动态证据访谈评估失败")
            detail = self._safe_error_detail(exc)
            raise RuntimeError(f"动态访谈暂时失败（{detail}），当前回答已保留，可直接重试。") from exc
        status = str(result.get("status", "resolved")).strip().lower()
        if status not in {"resolved", "follow_up", "insufficient"}:
            status = "resolved"
        follow_up_question = str(result.get("follow_up_question", "")).strip()
        if follow_up_count >= 2 or not follow_up_question:
            status = "resolved" if status == "follow_up" else status
            follow_up_question = ""
        return {
            "status": status,
            "follow_up_question": follow_up_question if status == "follow_up" else "",
            "summary": str(result.get("summary", "已记录你的真实回答。"))[:600],
            "reason": str(result.get("reason", ""))[:600],
        }

    @staticmethod
    def extract_keywords(text: str, limit: int = 18) -> list[str]:
        tokens = re.findall(r"[A-Za-z][A-Za-z0-9+#.\-]{1,20}|[\u4e00-\u9fff]{2,8}", text)
        stop = {
            "负责", "岗位", "要求", "相关", "工作", "能力", "经验", "以及", "进行", "具有",
            "熟悉", "优先", "能够", "我们", "公司", "职位", "以上", "良好", "具备", "完成",
        }
        counts: dict[str, int] = {}
        display: dict[str, str] = {}
        for token in tokens:
            normalized = token.lower()
            if token in stop or len(token) < 2:
                continue
            counts[normalized] = counts.get(normalized, 0) + 1
            display.setdefault(normalized, token)
        ranked = sorted(counts, key=lambda item: (-counts[item], list(counts).index(item)))
        return [display[item] for item in ranked[:limit]]

    @staticmethod
    def check_resume_quality(
        resume: str,
        jd: str = "",
        fact_master: list[dict[str, str]] | None = None,
        layout: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """执行不依赖模型的 ATS、结构与真实渲染页数检查。"""
        resume = resume.strip()
        if not resume:
            raise ValueError("请先生成基础简历后再运行检查。")
        facts = ResumeService._normalize_fact_master(fact_master)
        checks: list[dict[str, str]] = []
        score = 100

        def add(check_id: str, label: str, status: str, message: str, suggestion: str = "") -> None:
            checks.append({"id": check_id, "label": label, "status": status, "message": message, "suggestion": suggestion})

        has_name = bool(re.search(r"^#\s+\S+", resume, re.M)) or any(item["section"] == "姓名" for item in facts)
        if has_name:
            add("name", "姓名", "pass", "已识别到简历姓名。")
        else:
            score -= 15
            add("name", "姓名", "error", "没有识别到姓名。", "在简历头部补充姓名后再投递。")

        has_contact = bool(re.search(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|(?<!\d)1[3-9]\d{9}(?!\d)|(?<!\d)\d{7,12}(?!\d)", resume)) or any(item["section"] == "联系方式" for item in facts)
        if has_contact:
            add("contact", "联系方式", "pass", "已识别到手机或邮箱等联系方式。")
        else:
            score -= 20
            add("contact", "联系方式", "error", "没有识别到有效联系方式。", "至少保留手机号或邮箱中的一项。")

        lines = [line.rstrip() for line in resume.splitlines()]
        heading_indexes = [(index, line[3:].strip()) for index, line in enumerate(lines) if line.startswith("## ")]
        if heading_indexes:
            add("structure", "简历结构", "pass", f"识别到 {len(heading_indexes)} 个清晰模块。")
        else:
            score -= 15
            add("structure", "简历结构", "error", "没有识别到教育、经历、技能等二级模块。", "使用清晰栏目帮助 ATS 和 HR 快速定位信息。")

        empty_sections: list[str] = []
        for position, (line_index, title) in enumerate(heading_indexes):
            end = heading_indexes[position + 1][0] if position + 1 < len(heading_indexes) else len(lines)
            if not any(line.strip() and not line.startswith("#") for line in lines[line_index + 1:end]):
                empty_sections.append(title)
        if empty_sections:
            score -= min(15, 5 * len(empty_sections))
            add("empty_sections", "空白模块", "warning", f"发现空白模块：{'、'.join(empty_sections)}。", "删除没有内容的栏目，不要给 HR 展示空标题。")
        else:
            add("empty_sections", "空白模块", "pass", "没有发现空白栏目。")

        placeholders = sorted(set(re.findall(r"【待确认[^】]*】|\{\{PENDING:[^}]+\}\}|稍后再填", resume)))
        if placeholders:
            score -= 20
            add("placeholders", "待确认内容", "error", f"正文仍有 {len(placeholders)} 处待确认或延期标记。", "正式投递前补充或删除这些内容。")
        else:
            add("placeholders", "待确认内容", "pass", "正文没有待确认占位符。")

        has_code = bool(re.search(r"```|\{\s*[\"']?[A-Za-z_]+[\"']?\s*:|Traceback|Error code", resume, re.I))
        if has_code:
            score -= 20
            add("code", "异常代码", "error", "简历正文中出现代码、JSON 或错误信息。", "删除系统返回内容，只保留求职者可读的简历文字。")
        else:
            add("code", "异常代码", "pass", "没有发现代码或原始 JSON。")

        long_lines = [line.lstrip("-*• ") for line in lines if len(line.lstrip("-*• ").strip()) > 105]
        if long_lines:
            score -= min(10, 3 * len(long_lines))
            add("readability", "段落长度", "warning", f"有 {len(long_lines)} 条内容超过 105 个字符。", "拆成更短的动作句，每条优先控制在两到三行内。")
        else:
            add("readability", "段落长度", "pass", "经历条目长度适合快速浏览。")

        keywords = ResumeService.extract_keywords(jd) if jd.strip() else []
        matched = [word for word in keywords if word.lower() in resume.lower()]
        missing = [word for word in keywords if word not in matched]
        coverage = round(100 * len(matched) / max(1, len(keywords))) if keywords else None
        if not keywords:
            add("keywords", "岗位关键词", "info", "尚未提供 JD，本次只检查通用 ATS 结构。", "进入 JD 定制后可检查岗位关键词覆盖率。")
        elif coverage is not None and coverage >= 60:
            add("keywords", "岗位关键词", "pass", f"已覆盖 {coverage}% 的主要岗位关键词。")
        else:
            score -= 10 if (coverage or 0) >= 35 else 18
            add("keywords", "岗位关键词", "warning", f"当前覆盖率为 {coverage}%，仍缺少 {len(missing)} 个主要关键词。", "只把事实母版能够支持的关键词自然写入相关经历，不能为匹配而编造。")

        layout = layout or {}
        actual_height = max(0.0, float(layout.get("actual_height", 0) or 0))
        one_page_height = max(0.0, float(layout.get("one_page_height", 0) or 0))
        page_ratio = actual_height / one_page_height if actual_height and one_page_height else 0
        estimated_pages = max(1.0, round(page_ratio, 2)) if page_ratio else 1.0
        if page_ratio > 1.04:
            score -= min(18, round((page_ratio - 1) * 25) + 8)
            add("layout", "一页排版", "warning", f"真实预览约占 {estimated_pages} 页。", "优先精简重复内容和过长条目，再调整字号或间距。")
        else:
            add("layout", "一页排版", "pass", "当前真实预览保持在一页范围内。")

        score = max(0, min(100, score))
        has_error = any(item["status"] == "error" for item in checks)
        has_warning = any(item["status"] == "warning" for item in checks)
        status = "error" if has_error else "warning" if has_warning else "passed"
        summary = "存在投递前必须处理的问题。" if has_error else "结构基本可投递，但仍有优化项。" if has_warning else "通用 ATS 与一页排版检查通过。"
        return {
            "score": score,
            "status": status,
            "summary": summary,
            "checks": checks,
            "keywords": {"coverage": coverage, "matched": matched, "missing": missing},
            "layout": {"estimated_pages": estimated_pages, "actual_height": actual_height, "one_page_height": one_page_height},
        }

    @staticmethod
    def resume_to_html(resume: str, title: str = "岗位定制简历") -> str:
        body = ResumeService._markdown_resume_body(resume)
        return f"""<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">
<title>{html.escape(title)}</title><style>
@page{{size:A4;margin:0}}*{{box-sizing:border-box}}html{{background:#e7eaf1;padding:22px}}
body{{width:210mm;min-height:297mm;margin:0 auto;padding:15mm 18mm;background:#fff;box-shadow:0 12px 35px rgba(14,21,39,.18);font:10.5pt/1.55 'Microsoft YaHei','PingFang SC',Arial,sans-serif;color:#172036}}
h1{{font-size:22pt;text-align:center;margin:0 0 6pt;color:#172036;letter-spacing:.5pt}}
h2{{font-size:12pt;color:#3559a8;margin:11pt 0 5pt;padding-bottom:3pt;border-bottom:1px solid #d9dfea}}
h3{{font-size:10.5pt;margin:7pt 0 2pt}}p{{margin:2pt 0}}ul{{margin:2pt 0 5pt;padding-left:18pt}}li{{margin:1.5pt 0}}
strong{{font-weight:700}}hr{{display:none}}
@media print{{html{{background:#fff;padding:0}}body{{box-shadow:none;margin:0;width:auto;min-height:auto}}}}
</style></head><body>{body}</body></html>"""

    @staticmethod
    def _markdown_resume_body(resume: str) -> str:
        """把模型生成的常用简历 Markdown 安全转换为预览 HTML。"""
        parts: list[str] = []
        in_list = False

        def close_list() -> None:
            nonlocal in_list
            if in_list:
                parts.append("</ul>")
                in_list = False

        def inline(text: str) -> str:
            escaped = html.escape(text.strip())
            return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)

        for raw_line in resume.splitlines():
            line = raw_line.strip()
            if not line:
                close_list()
                continue
            if re.fullmatch(r"-{3,}|\*{3,}|_{3,}", line):
                close_list()
                continue
            heading = re.match(r"^(#{1,3})\s+(.+)$", line)
            if heading:
                close_list()
                level = len(heading.group(1))
                parts.append(f"<h{level}>{inline(heading.group(2))}</h{level}>")
                continue
            bullet = re.match(r"^[-*•]\s+(.+)$", line)
            if bullet:
                if not in_list:
                    parts.append("<ul>")
                    in_list = True
                parts.append(f"<li>{inline(bullet.group(1))}</li>")
                continue
            close_list()
            parts.append(f"<p>{inline(line)}</p>")
        close_list()
        return "\n".join(parts)

    def _chat(self, prompt: str) -> str:
        response = self.client.chat.completions.create(
            model=self.model,
            temperature=0.2,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "你是一名资深中文简历顾问。你的任务不是转抄访谈原文，而是在严格保留事实边界的前提下，"
                        "将口语经历提炼为专业、清晰、适合招聘者快速阅读的简历表达。"
                        "只能使用用户确认的事实，绝不编造公司、职责、动作、技能、数据、学历或成果。"
                        "可以从已确认行为中提炼其直接支持的能力结论；这属于表达优化，不属于新增事实。"
                        "正式简历使用候选人直接陈述语气，写‘具备某能力’或将能力融入行动，"
                        "不要写‘体现、展现、锻炼了某能力’等第三方评价语气。"
                    ),
                },
                {"role": "user", "content": prompt},
            ],
        )
        content = response.choices[0].message.content or ""
        if not content.strip():
            raise RuntimeError("模型返回了空内容")
        return content

    def _chat_json(self, prompt: str, temperature: float = 0.2) -> dict[str, Any]:
        response = self.client.chat.completions.create(
            model=self.model,
            temperature=temperature,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "你是资深中文简历优化专家。可以基于岗位和场景常识提出合理扩写，"
                        "可以从用户已确认的具体行为中提炼其直接支持的能力结论。"
                        "新的动作、工具、数字、成果等事实必须标记为待确认，不能把推测伪装成事实。"
                    ),
                },
                {"role": "user", "content": prompt},
            ],
        )
        content = response.choices[0].message.content or ""
        if not content.strip():
            raise RuntimeError("模型返回了空内容")
        parsed = json.loads(content)
        if not isinstance(parsed, dict):
            raise RuntimeError("模型返回格式不正确")
        return parsed

    @staticmethod
    def _safe_error_detail(exc: Exception) -> str:
        """返回可诊断但不包含密钥、请求头等敏感信息的错误摘要。"""
        message = re.sub(r"sk-[A-Za-z0-9_-]+", "<redacted>", str(exc)).strip()
        if len(message) > 180:
            message = message[:177] + "..."
        return f"{type(exc).__name__}: {message}" if message else type(exc).__name__

    @staticmethod
    def _base_resume_prompt(answers: dict[str, str]) -> str:
        return (
            "请根据下列访谈记录生成一份一页优先的中文基础简历。\n\n"
            "【核心任务】\n"
            "1. 必须对原始口语进行提炼和改写，不能只是原句复制、加标题或换行。\n"
            "2. 经历要改写成简洁的行动型表述：优先呈现角色、负责对象、已确认的行动和结果；"
            "同一条回答包含多件事时拆成 2—3 条。\n"
            "3. 调整信息顺序，把更能证明能力的内容放在前面；合并重复表达，删除无信息量的套话。\n"
            "4. 根据事实选择合适模块，例如工作/实习经历、校园经历、项目经历、技能证书；不要机械套固定栏目。\n"
            "5. 表达要具体、自然、专业，避免‘工作认真负责’等空洞评价。\n\n"
            "6. 正式简历直接写‘具备某能力’或把能力自然融入行动，不使用‘体现、展现、锻炼了某能力’等分析语气。\n\n"
            "【事实与合理推测】\n"
            "- 用户明确提供的事实可以直接优化后写入。\n"
            "- 可以从已确认行为中提炼其直接支持的可迁移能力，例如组织活动可体现组织协调能力；"
            "这种能力映射应有事实锚点且措辞克制，不属于编造。\n"
            "- 可以根据职位和场景常识提出合理职责扩写，但推测不能写入 resume_markdown，"
            "必须放在 pending 数组中等待用户确认。\n"
            "- 公司、职位、项目、证书、具体工具、数据和结果不得推测。\n"
            "- 不得把‘参与’改成‘主导’，不得夸大职责级别。\n"
            "- 具体数字、模糊时间、成果以及工具熟练度只能进入确认问题，不能自行填写。\n"
            "- 缺失字段留空，完全空白的模块不要输出。\n\n"
            "【输出要求】\n"
            "- 只输出 JSON 对象，不要代码围栏或解释。\n"
            "- 格式必须是：{\"resume_markdown\":\"完整 Markdown 优化稿\",\"pending\":["
            "{\"id\":\"p1\",\"question\":\"确认问题\",\"proposed_text\":\"对应推测文字\","
            "\"reason\":\"优化理由\"}]}。\n"
            "- resume_markdown 只能包含用户明确提供的事实及其直接支持的能力结论；pending id 必须唯一。\n"
            "- 第一行使用‘# 姓名’，联系方式紧随其后。\n"
            "- 使用‘##’分区；每段经历用加粗标题；职责和成果使用项目符号。\n"
            "- 输出前检查：明确事实是否得到优化；每项推测是否只存在于 pending 中。\n\n"
            "【访谈记录】\n"
            + json.dumps(answers, ensure_ascii=False, indent=2)
        )

    @staticmethod
    def _normalize_fact_master(fact_master: list[dict[str, str]] | None) -> list[dict[str, str]]:
        """只保留用户确认、且能追溯来源的非空事实条目。"""
        normalized: list[dict[str, str]] = []
        for index, item in enumerate(fact_master or []):
            if not isinstance(item, dict):
                continue
            text = str(item.get("text", "")).strip()
            status = str(item.get("status", "confirmed")).strip().lower()
            if not text or status != "confirmed":
                continue
            normalized.append({
                "id": str(item.get("id", f"fact-{index + 1}")),
                "section": str(item.get("section", "其他")).strip() or "其他",
                "text": text,
                "source": str(item.get("source", "用户确认")).strip() or "用户确认",
                "status": "confirmed",
            })
        return normalized

    @staticmethod
    def _fact_master_text(fact_master: list[dict[str, str]] | None) -> str:
        normalized = ResumeService._normalize_fact_master(fact_master)
        if not normalized:
            return "未提供结构化事实母版（按旧草稿兼容逻辑处理）。"
        return "\n".join(
            f"- [{item['section']}] {item['text']}（来源：{item['source']}；状态：用户已确认）"
            for item in normalized
        )

    @staticmethod
    def _fragment_revision_prompt(
        resume: str,
        target_kind: str,
        target_label: str,
        target_text: str,
        instruction: str,
        fact_master: list[dict[str, str]] | None = None,
        jd: str = "",
        require_material_change: bool = False,
    ) -> str:
        master_text = ResumeService._fact_master_text(fact_master)
        scope = "整个模块正文" if target_kind == "section" else "单条经历"
        change_requirement = (
            "- 上一次返回与原文完全相同。本次必须在不增加事实的前提下做出可见且有价值的措辞、结构或重点调整；如果要求无法安全完成，请在 summary 说明，并至少改善冗余、句式或信息层级。"
            if require_material_change else
            "- 修改稿必须回应用户要求并产生可见改进；不要把原文原样返回。"
        )
        return f"""你是一位资深中文简历优化专家。用户只要求修改当前选中的{scope}，不要重写整份简历。

【任务范围】
- 修改对象：{target_label}
- 只输出该对象修改后的完整文本；不要输出整份简历，不要新增或删除其他模块。
- 保持原有 Markdown 层级：原文没有“## 模块标题”时，revised_text 也不要添加模块标题。
- 可以润色、提炼、压缩、调整句序和项目符号，也可以从已确认行为中提炼直接、克制的能力结论。
- 正式简历使用候选人直接陈述语气，不写“体现、展现、锻炼了某能力”。
- 不得新增事实母版和原文中没有的公司、岗位、项目、动作、工具、技能、证书、数字、时间、成果或主导程度。
- 用户的修改要求是表达目标，不自动视为新增事实来源；若要求需要新事实才能完成，不得编造，保留安全表达并在 summary 中说明限制。
- 目标 JD 只用于调整表达重点，不能成为求职者事实来源。
{change_requirement}

【用户修改要求】
{instruction}

【结构化事实母版】
{master_text}

【目标 JD（可为空）】
{jd.strip() or "未提供；按基础简历场景处理。"}

【完整简历上下文（只供理解位置和避免重复）】
{resume}

【只允许修改的原文】
{target_text}

只输出 JSON，不要代码围栏：
{{"revised_text":"修改后的完整片段","summary":"本次修改说明","changes":["改动1","改动2"]}}
"""

    @staticmethod
    def _fragment_forced_rewrite_prompt(
        target_kind: str,
        target_label: str,
        target_text: str,
        instruction: str,
        fact_master: list[dict[str, str]] | None = None,
        jd: str = "",
    ) -> str:
        master_text = ResumeService._fact_master_text(fact_master)
        scope = "模块正文" if target_kind == "section" else "单条经历"
        return f"""你是中文简历改写编辑，不是评审员。上一轮因过度保守把原文原样返回了；这次必须真正改写所选{scope}。

【核心边界】
- 硬事实必须保持：公司、岗位、项目、动作、工具、技能、数字、时间、结果和主导程度不得新增或夸大。
- 允许而且必须改变表达：可替换动词、重组句子、合并重复信息、调整项目符号顺序和信息层级。
- 可以把原文具体行为直接支持的能力写成克制结论，使用“具备……能力”或自然融入行动，不写“体现/展现/锻炼了”。
- “原文已经很好”“无需修改”和原样复制都不是有效答案。即使事实不能扩写，也可以换动作结构、阅读顺序或信息密度。
- 每个候选都必须是可直接替换原文的完整 Markdown 片段，不要附带解释，不要增加模块标题。

【用户要求】
{instruction}

【修改对象】
{target_label}

【确认事实】
{master_text}

【目标 JD（只调整重点，不作为事实来源）】
{jd.strip() or "未提供"}

【必须改写的原文】
{target_text}

生成 3 个明显不同但均遵守事实边界的候选：
1. action_first：强动作与职责链路优先；
2. ability_first：由原文行为直接支持的能力与价值优先；
3. concise_restructure：压缩重复并重组信息层级。

只输出 JSON，不要代码围栏：
{{"candidates":[{{"strategy":"action_first","text":"完整候选片段"}},{{"strategy":"ability_first","text":"完整候选片段"}},{{"strategy":"concise_restructure","text":"完整候选片段"}}],"summary":"选择建议","changes":["改动1","改动2"]}}
"""

    @staticmethod
    def _preserve_fragment_heading(original_text: str, revised_text: str) -> str:
        """局部改写可以重写正文，但不能误删所选经历自身的标题。"""
        original_first = (original_text.strip().splitlines() or [""])[0].strip()
        has_entry_heading = bool(re.fullmatch(r"(?:###\s+.+|\*\*.+\*\*)", original_first))
        if has_entry_heading and not revised_text.strip().startswith(original_first):
            return f"{original_first}\n\n{revised_text.strip()}".strip()
        return revised_text.strip()

    @staticmethod
    def _fragment_audit_prompt(
        resume: str,
        target_label: str,
        original_text: str,
        revised_text: str,
        fact_master: list[dict[str, str]] | None = None,
    ) -> str:
        master_text = ResumeService._fact_master_text(fact_master)
        return f"""你是简历局部修改事实审计员。请只审计 AI 对所选片段的改写，不要重写整份简历。

【事实来源优先级】
1. 结构化事实母版中的用户确认事实。
2. 当事实母版为空时，原始完整简历和所选原文可作为旧草稿兼容事实来源。

【审计规则】
- 润色、提炼、删减、调整顺序以及由具体行为直接支持的克制能力结论可以保留。
- 新增公司、岗位、项目、动作、工具、技能、证书、数字、时间、成果或主导程度属于红色新事实。
- 事实有依据但程度或范围过强属于黄色措辞风险。
- safe_text 必须保持与所选片段相同的范围，不得返回整份简历或额外模块。
- 审计只提供建议，最终采用 AI 建议还是安全版由用户决定。

只输出 JSON，不要代码围栏：
{{"status":"passed/corrected/needs_review","summary":"简短结论","supported_inferences":[{{"expression":"","evidence":"","reason":""}}],"corrections":[{{"before":"","after":"","reason":"","evidence":"","category":"wording/new_fact","risk_level":"yellow/red"}}],"safe_text":"采用全部安全表达后的完整片段"}}

【完整简历上下文】
{resume}

【结构化事实母版】
{master_text}

【修改对象】
{target_label}

【修改前】
{original_text}

【AI 修改建议】
{revised_text}
"""

    @staticmethod
    def _tailor_prompt(
        resume: str,
        jd: str,
        instructions: str = "",
        confirmed_facts: list[str] | None = None,
        fact_master: list[dict[str, str]] | None = None,
    ) -> str:
        fact_text = "\n".join(f"- {item}" for item in (confirmed_facts or [])) or "无新增确认事实。"
        master_text = ResumeService._fact_master_text(fact_master)
        return f"""请针对 JD 重排和润色基础简历，但必须遵守：
1. 事实母版是硬事实的最高优先级来源；基础简历只是表达和排版参考。两者冲突时以事实母版为准。
   未提供事实母版的旧草稿，才允许把基础简历作为事实来源。不得为了匹配 JD 编造技能、经历或数据。
2. 优先展示与 JD 相关的事实和关键词，弱化无关内容。
3. 必须把经历背后的可迁移能力翻译出来：可以从已确认的行为、过程和成果中提炼其直接支持的能力结论，
   例如组织活动 → 组织协调能力，持续产出内容 → 内容生产与执行能力。这属于优化表达，不是编造。
4. 能力结论必须能指向具体事实，不使用“精通、卓越、极强、高效”等无证据程度词。
5. 正式简历面向 HR，使用候选人直接陈述语气。能力结论写成“具备组织协调与执行能力”，
   或自然融入行动描述；禁止使用“体现、展现、反映、锻炼了某能力”等第三方分析语气。
   不要为每段机械增加“可迁移能力：”标签，也不要把简历写成分析报告。
6. 信息不足时保留原文，不虚构新的动作、工具、数据或结果。
7. 用户的修改要求只能影响结构、侧重点和表达，不能突破事实边界。
8. 输出完整 Markdown 简历，不解释。

【基础简历】
{resume}

【结构化事实母版】
{master_text}

【JD】
{jd}

【用户本次修改要求】
{instructions.strip() or '无额外要求，请按岗位分析结果生成。'}

【用户本轮确认事实】
{fact_text}
"""

    @staticmethod
    def _tailor_audit_prompt(
        resume: str,
        confirmed_facts: list[str],
        tailored: str,
        fact_master: list[dict[str, str]] | None = None,
    ) -> str:
        fact_text = "\n".join(f"- {item}" for item in confirmed_facts) or "无新增确认事实。"
        master_text = ResumeService._fact_master_text(fact_master)
        return f"""你是简历事实审计员。请对岗位定制稿做第二遍独立检查。

【唯一允许的事实来源】
1. 结构化事实母版中的已确认条目。
2. 用户本轮明确确认的补充事实。
3. 只有事实母版为空的旧草稿，才可以把基础简历作为事实来源；事实母版不为空时，基础简历仅供核对表达。

【审计规则】
- 专业化改写、同义转述、调整顺序和突出与 JD 相关的角度是允许的。
- 必须区分“事实”和“能力推导”：从已确认行为中提炼出直接、克制、可解释的能力结论是允许的，
  即使原文没有逐字写出该能力。例如组织活动可以支持组织协调能力，持续产出作品可以支持内容生产与执行能力，
  客户沟通可以支持沟通与服务意识。不要仅因能力词没有在原文逐字出现就删除它。
- 能力推导应在 supported_inferences 中列出表达及其证据来源，并保留在 safe_resume 中。
- safe_resume 是给 HR 阅读的正式简历：将“体现/展现/锻炼了某能力”改为“具备某能力”或直接融入行动；
  supported_inferences 里的审计说明仍可使用“体现”描述证据关系。
- 新增公司、头衔、项目、具体职责/动作、技能工具、证书、数字、时间、业务结果或主导程度是不允许的。
- “精通、卓越、极强、高效”等程度判断需要证据；证据不足时应降级为“具备、能够、可使用、体现”。
- 使用三级审计，分类必须准确：
  1. 绿色 supported_inferences：由原始行为直接、克制地推导出的能力，自动保留，不放入 corrections。
  2. 黄色 corrections（category=wording, risk_level=yellow）：事实本身有来源，但程度、范围或措辞可能过强，由用户决定是否降级。
  3. 红色 corrections（category=new_fact, risk_level=red）：出现来源中没有的新动作、工具、数字、结果、头衔、时间或主导程度，必须由用户明确确认；after 必须是不依赖该新增事实的安全表达。
- corrections 中必须同时给出 before、after、reason、evidence、category、risk_level；evidence 写明可核对的来源，若没有来源写“事实来源中未找到”。
- 在 safe_resume 中演示全部采用黄色/红色安全表达后的版本。
- 这些只是供用户决定的审计建议，不要在 summary 中声称已经替用户删除、改写或最终纠正。
- 不要因为措辞不同而误判；审计的是事实是否有来源。
- 只输出 JSON，不要代码围栏：
{{"status":"passed/corrected/needs_review","summary":"简短结论","supported_inferences":[{{"expression":"能力表达","evidence":"支持它的原始事实","reason":"为什么可以合理推导"}}],"unsupported_claims":[""],"corrections":[{{"before":"","after":"","reason":"","evidence":"事实来源中未找到/具体来源","category":"wording/new_fact","risk_level":"yellow/red"}}],"safe_resume":"审计后的完整 Markdown 简历"}}

【基础简历】
{resume}

【结构化事实母版】
{master_text}

【用户本轮确认事实】
{fact_text}

【待审计的岗位定制稿】
{tailored}
"""

    @staticmethod
    def _jd_evidence_interview_prompt(
        resume: str,
        jd: str,
        requirement: str,
        question: str,
        answer: str,
        history: list[dict[str, str]],
        fact_master: list[dict[str, str]] | None,
        follow_up_count: int,
    ) -> str:
        history_text = "\n".join(
            f"- 问：{item.get('question', '')}\n  答：{item.get('answer', '')}" for item in history
        ) or "无"
        return f"""你是求职证据访谈员。请判断用户刚才的回答，是否足以帮助简历针对当前 JD 要求做真实匹配。

【职责边界】
- 你只判断是否需要追问，以及下一句最有价值的问题；不能替用户补经历、技能、数据或结果。
- 只有当回答过于含糊，并且追问一个具体事实会明显改善简历时，才返回 follow_up。
- 追问必须一次只问一个问题，优先问：用户具体做了什么、使用了什么已提及的方法、产生了什么真实结果、承担什么角色。
- 不要重复已经问过或用户已经回答的内容，不要索要与当前岗位要求无关的信息。
- 不能因为用户没有数字就无限追问；没有数字也可以用真实动作作为证据。
- 当前已经追问 {follow_up_count} 次，最多允许 2 次；达到上限必须返回 resolved 或 insufficient。
- summary 只能概括用户明确回答过的内容，不得加入推测；正式写入定制简历时仍会使用用户原始问答作为事实来源。

【当前岗位要求】
{requirement}

【当前问题】
{question}

【用户本次回答】
{answer}

【此前追问记录】
{history_text}

【结构化事实母版】
{ResumeService._fact_master_text(fact_master)}

【基础简历】
{resume}

【岗位 JD】
{jd}

只输出 JSON，不要代码围栏：
{{"status":"resolved/follow_up/insufficient","follow_up_question":"仅在 follow_up 时填写下一问","summary":"只概括用户已明确回答的事实","reason":"为什么继续追问或结束"}}
"""

    @staticmethod
    def _jd_analysis_prompt(
        resume: str,
        jd: str,
        fact_master: list[dict[str, str]] | None = None,
    ) -> str:
        master_text = ResumeService._fact_master_text(fact_master)
        return f"""你是一位资深求职顾问。请分析岗位 JD 与求职者简历，诚实评估匹配度并给出投递建议。

【事实使用规则】
- 结构化事实母版是硬事实的最高优先级来源；基础简历只用于理解已有表达。
- 事实母版不为空时，不得把基础简历中无法在母版定位的新动作、工具、数字或结果当作已确认事实。
- 事实母版为空时按旧草稿兼容逻辑分析基础简历。

【分析流程】
1. 提取岗位基本信息：岗位名、公司、行业、规模、融资阶段、地点、薪资。JD 未提供的字段写“未提供”，禁止猜测。
2. 把岗位职责和任职要求分别拆成语义独立的清单；同义或重复要求合并，但不要过度合并。
3. 对每条关键要求逐条匹配求职者证据，并给 1—5 分：
   5=有明显超越要求的实战亮点；4=直接命中；3=部分命中；2=弱相关；1=明确不满足。
4. 严格区分：
   - 硬伤：简历明确证明不满足、且可能被 HR 初筛直接淘汰的硬门槛。
   - 待确认：JD 有要求，但简历没有足够证据。没有写不等于一定不会，不能直接判为硬伤。
5. 找出超越岗位要求或有差异化价值的独家亮点。
6. 给出包装策略：亮点优先；用真实近似经验覆盖经验年限不足；用已确认替代能力覆盖技能产出需求；风险过高时诚实建议降低预期。不得写假头衔、假数据、假项目。
7. 识别招聘风险：异常高薪炫富、知名品牌擦边、无经验培训加高提成、多地分公司加模糊实习期等。只有 JD 文本存在证据时才能标记；同时引用触发判断的原文或准确转述。
8. 给出“投 / 观望 / 不投”建议和一句核心理由。

【输出 JSON】
只输出一个 JSON 对象，不要代码围栏：
{{
  "basic_info": {{"job_title":"", "company":"", "industry":"", "company_size":"", "funding_stage":"", "location":"", "salary":""}},
  "responsibilities": [""],
  "requirements": [""],
  "matches": [{{"jd_requirement":"", "user_evidence":"", "score":1, "assessment":""}}],
  "hard_gaps": [{{"requirement":"", "reason":"", "impact":""}}],
  "unverified": [{{"requirement":"", "question":"需要向用户确认的问题"}}],
  "highlights": [{{"highlight":"", "evidence":"", "value":""}}],
  "strategies": [{{"priority":1, "target":"", "resume_wording":"具体怎么写", "note":"事实边界或待确认项"}}],
  "risks": [{{"risk":"", "evidence":"", "level":"高/中/低"}}],
  "overall_score": 0,
  "recommendation": {{"decision":"投/观望/不投", "reason":"", "expectation":""}}
}}

【求职者基础简历】
{resume}

【结构化事实母版】
{master_text}

【岗位 JD】
{jd}
"""

    @staticmethod
    def _fallback_resume(answers: dict[str, str]) -> str:
        get = lambda key, default="": answers.get(key, default).strip() or default
        project = get("project", "")
        project_section = ""
        if project and not InterviewEngine.is_empty_answer(project):
            project_section = f"""
## 项目经历

**项目背景**：{project}

- 主要行动：{get('actions')}
- 难点与解决：{get('challenge')}
- 可确认成果：{get('results')}
"""
        education_section = f"\n## 教育经历\n\n{get('education')}\n" if get("education") else ""
        experience_section = f"\n## 工作 / 实习经历\n\n{get('experience')}\n" if get("experience") else ""
        skills_section = f"\n## 专业技能\n\n{get('skills')}\n" if get("skills") else ""
        role = f"｜{get('target_role')}" if get("target_role") else ""
        return f"""# {get('name')}{role}

{get('contact')}
{education_section}{experience_section}{project_section}{skills_section}
"""
