from src.resume.service import (
    InterviewEngine,
    INTERVIEW_STEPS,
    ResumeService,
    reconcile_interview_state,
)
from src.resume.models import ResumeData
from src.resume.export import markdown_resume_to_docx, markdown_resume_to_pdf
from src.resume.draft import load_draft, save_draft
from fastapi.testclient import TestClient
from io import BytesIO
from docx import Document
from pypdf import PdfReader
from reportlab.pdfgen import canvas
from PIL import Image
import pytest

from src.api.resume_api import app
from src.resume.ocr import OcrResult, extract_image_text


def test_interview_collects_each_answer_in_order():
    engine = InterviewEngine()
    state = engine.start()
    for index, (key, _) in enumerate(INTERVIEW_STEPS):
        engine.answer(state, f"answer-{index}")
        assert state.answers[key] == f"answer-{index}"
    assert state.complete
    assert state.progress == 1.0


def test_fallback_resume_hides_missing_facts():
    resume = ResumeService._fallback_resume({"name": "小林", "target_role": "AI 产品经理"})
    assert "小林｜AI 产品经理" in resume
    assert "【待补充】" not in resume
    assert "## 教育经历" not in resume


def test_empty_project_skips_project_followups_and_section():
    engine = InterviewEngine()
    state = engine.start()
    for answer in ["小林", "AI 产品经理", "上海", "某大学", "一段实习", "无"]:
        engine.answer(state, answer)
    assert INTERVIEW_STEPS[state.current_index][0] == "skills"
    assert "actions" not in state.answers
    engine.answer(state, "Python、产品设计")
    assert state.complete
    resume = ResumeService._fallback_resume(state.answers)
    assert "## 项目经历" not in resume


def test_previous_answer_can_be_edited():
    engine = InterviewEngine()
    state = engine.start()
    engine.answer(state, "旧名字")
    engine.answer(state, "产品经理")
    engine.edit_answer(state, "name", "新名字")
    assert state.answers["name"] == "新名字"
    assert any(message.get("field") == "name" and message["content"] == "新名字" for message in state.messages)


def test_changing_empty_project_to_real_project_restores_followup():
    engine = InterviewEngine()
    state = engine.start()
    for answer in ["小林", "AI 产品经理", "上海", "某大学", "一段实习", "无"]:
        engine.answer(state, answer)
    engine.edit_answer(state, "project", "智能简历工作台")
    assert INTERVIEW_STEPS[state.current_index][0] == "actions"


def test_project_typo_is_recognized_as_empty():
    engine = InterviewEngine()
    state = engine.start()
    for answer in ["小林", "AI 产品经理", "上海", "某大学", "一段实习", "为"]:
        engine.answer(state, answer)
    assert state.answers["project"] == "无"
    assert INTERVIEW_STEPS[state.current_index][0] == "skills"


def test_editing_project_to_empty_recalculates_current_question():
    engine = InterviewEngine()
    state = engine.start()
    for answer in ["小林", "AI 产品经理", "上海", "某大学", "一段实习", "简历工作台", "完成前端开发"]:
        engine.answer(state, answer)
    assert INTERVIEW_STEPS[state.current_index][0] == "challenge"
    engine.edit_answer(state, "project", "没有项目")
    assert state.answers["project"] == "无"
    assert "actions" not in state.answers
    assert INTERVIEW_STEPS[state.current_index][0] == "skills"
    assert state.messages[-1].get("field") == "skills"


def test_reconcile_repairs_legacy_empty_project_session():
    engine = InterviewEngine()
    state = engine.start()
    for answer in ["小林", "AI 产品经理", "上海", "某大学", "一段实习", "项目占位", "旧行动"]:
        engine.answer(state, answer)
    state.answers["project"] = "无"
    assert INTERVIEW_STEPS[state.current_index][0] == "challenge"
    reconcile_interview_state(state)
    assert INTERVIEW_STEPS[state.current_index][0] == "skills"
    assert "actions" not in state.answers
    assert all(message.get("field") not in {"actions", "challenge", "results"} for message in state.messages)


def test_keyword_matching_is_deterministic():
    service = ResumeService()
    service.client = None
    keywords = service.extract_keywords("要求 Python、RAG、SQL 和智能体项目经验")
    assert "Python" in keywords
    assert "RAG" in keywords
    assert "SQL" in keywords


def test_export_html_escapes_user_content():
    output = ResumeService.resume_to_html("<script>alert(1)</script>")
    assert "<script>alert(1)</script>" not in output
    assert "&lt;script&gt;" in output


def test_resume_preview_renders_markdown_structure():
    output = ResumeService.resume_to_html("# 小林\n\n## 教育经历\n\n**某大学**\n\n- 产品设计")
    assert "<h1>小林</h1>" in output
    assert "<h2>教育经历</h2>" in output
    assert "<strong>某大学</strong>" in output
    assert "<li>产品设计</li>" in output
    assert "# 小林" not in output


def test_base_prompt_separates_facts_from_inferences():
    prompt = ResumeService._base_resume_prompt({"experience": "负责瑜伽馆抖音账号运营"})
    assert "不能只是原句复制" in prompt
    assert "合理职责扩写" in prompt
    assert "不得把‘参与’改成‘主导’" in prompt
    assert "必须放在 pending 数组中" in prompt


def test_pending_inference_requires_explicit_confirmation():
    draft = "# 小林\n\n- 负责账号运营\n- {{PENDING:p1}}负责选题和剪辑{{/PENDING}}"
    pending = [{"id": "p1", "question": "是否负责选题和剪辑？", "proposed_text": "负责选题和剪辑", "reason": ""}]
    rejected = ResumeService.resolve_pending(draft, pending)
    accepted = ResumeService.resolve_pending(draft, pending, {"p1": "负责选题与视频剪辑"})
    assert "选题" not in rejected
    assert "负责选题与视频剪辑" in accepted
    assert "PENDING" not in accepted


def test_jd_analysis_prompt_separates_hard_gaps_from_unverified():
    prompt = ResumeService._jd_analysis_prompt("应届毕业生", "要求两年经验，熟练使用 PR")
    assert "没有写不等于一定不会" in prompt
    assert '"hard_gaps"' in prompt
    assert '"unverified"' in prompt
    assert "未提供" in prompt


def test_tailor_prompt_keeps_user_instructions_inside_fact_boundary():
    prompt = ResumeService._tailor_prompt(
        "# 小林\n\n- 运营账号",
        "短视频运营",
        "把相关经历提前",
        ["用户确认：使用剪映完成视频剪辑"],
    )
    assert "把相关经历提前" in prompt
    assert "不能突破事实边界" in prompt
    assert "不得为了匹配 JD 编造" in prompt
    assert "使用剪映完成视频剪辑" in prompt


def test_structured_fact_master_is_authoritative_for_jd_workflow():
    facts = [{
        "id": "f1",
        "section": "项目经历",
        "text": "独立完成一个 AI 项目的需求梳理与前端实现",
        "source": "用户手动补充",
        "status": "confirmed",
    }]
    tailor_prompt = ResumeService._tailor_prompt("# 小林", "AI 产品经理", fact_master=facts)
    analysis_prompt = ResumeService._jd_analysis_prompt("# 小林", "AI 产品经理", facts)
    audit_prompt = ResumeService._tailor_audit_prompt("# 小林", [], "# 小林\n\n- 负责 AI 项目", facts)
    for prompt in (tailor_prompt, analysis_prompt, audit_prompt):
        assert "结构化事实母版" in prompt
        assert "独立完成一个 AI 项目的需求梳理与前端实现" in prompt
        assert "用户手动补充" in prompt
    assert "最高优先级" in tailor_prompt
    assert "唯一允许的事实来源" in audit_prompt


def test_fact_master_discards_unconfirmed_and_empty_items():
    normalized = ResumeService._normalize_fact_master([
        {"id": "yes", "section": "技能", "text": "使用 Figma", "source": "访谈", "status": "confirmed"},
        {"id": "draft", "section": "技能", "text": "熟练使用 PR", "source": "AI 推测", "status": "draft"},
        {"id": "empty", "section": "项目", "text": "", "source": "访谈", "status": "confirmed"},
    ])
    assert normalized == [{"id": "yes", "section": "技能", "text": "使用 Figma", "source": "访谈", "status": "confirmed"}]


def test_regenerate_from_fact_master_uses_facts_as_only_hard_source():
    service = ResumeService()
    service.client = object()
    captured = {}

    def fake_chat_json(prompt):
        captured["prompt"] = prompt
        return {"resume_markdown": "# 小林\n\n## 项目经历\n\n- 完成 AI 项目", "pending": []}

    service._chat_json = fake_chat_json
    result = service.regenerate_from_fact_master(
        [{"id": "f1", "section": "项目经历", "text": "完成 AI 项目", "source": "用户手动补充", "status": "confirmed"}],
        "# 旧版本\n\n- 精通 PR",
    )
    assert result["resume_markdown"].startswith("# 小林")
    assert "事实母版是唯一硬事实来源" in captured["prompt"]
    assert "完成 AI 项目" in captured["prompt"]
    assert "当前基础简历（仅供样式参考）" in captured["prompt"]


def test_regenerate_from_empty_fact_master_is_rejected():
    service = ResumeService()
    service.client = object()
    with pytest.raises(ValueError, match="事实母版为空"):
        service.regenerate_from_fact_master([], "# 旧简历")


def test_fact_sync_route_is_available():
    assert any(route.path == "/api/resume/regenerate-from-facts" for route in app.routes)


def test_resume_quality_check_catches_blocking_and_layout_issues():
    result = ResumeService.check_resume_quality(
        "## 项目经历\n\n- {{PENDING:p1}}\n\n```json\n{\"error\": true}\n```",
        "要求 Python 数据分析 用户访谈",
        [],
        {"actual_height": 1200, "one_page_height": 800},
    )
    statuses = {item["id"]: item["status"] for item in result["checks"]}
    assert result["status"] == "error"
    assert statuses["name"] == "error"
    assert statuses["contact"] == "error"
    assert statuses["placeholders"] == "error"
    assert statuses["code"] == "error"
    assert statuses["layout"] == "warning"
    assert result["layout"]["estimated_pages"] == 1.5


def test_resume_quality_check_passes_clean_one_page_resume():
    result = ResumeService.check_resume_quality(
        "# 小林\n\n13800138000 | xiaolin@example.com\n\n## 项目经历\n\n- 完成用户访谈并输出产品方案",
        "",
        [{"id": "n", "section": "姓名", "text": "小林", "source": "访谈", "status": "confirmed"}],
        {"actual_height": 780, "one_page_height": 780},
    )
    assert result["status"] == "passed"
    assert result["score"] == 100
    assert result["keywords"]["coverage"] is None


def test_resume_check_route_is_available():
    assert any(route.path == "/api/resume/check" for route in app.routes)


EXPORT_MARKDOWN = """# 小林

13800000000｜xiaolin@example.com｜成都

## 核心优势

- 具备**用户访谈与需求分析**能力，能够独立完成方案梳理。

## 项目经历

### 履历星球｜产品负责人

- 从 0 到 1 完成 AI 简历工作台，覆盖访谈、岗位分析与事实审计。

## 教育背景

某大学｜产品设计｜本科｜2025年毕业
"""


EXPORT_PROFILE = {
    "name": "小林",
    "contact": "13800000000｜xiaolin@example.com｜成都",
    "targetRole": "AI 产品经理",
}


def test_markdown_resume_exports_editable_docx():
    content = markdown_resume_to_docx(EXPORT_MARKDOWN, EXPORT_PROFILE)
    assert content.startswith(b"PK")
    document = Document(BytesIO(content))
    text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert "小林" in text
    assert "核心优势" in text
    assert "履历星球" in text
    assert "**" not in text


def test_markdown_resume_exports_one_page_pdf():
    content = markdown_resume_to_pdf(EXPORT_MARKDOWN, EXPORT_PROFILE)
    assert content.startswith(b"%PDF")
    reader = PdfReader(BytesIO(content))
    assert len(reader.pages) == 1


@pytest.mark.parametrize(
    ("file_format", "content_type", "signature"),
    [
        ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", b"PK"),
        ("pdf", "application/pdf", b"%PDF"),
    ],
)
def test_resume_export_route_returns_download(file_format, content_type, signature):
    response = TestClient(app).post(
        f"/api/resume/export/{file_format}",
        json={"resume": EXPORT_MARKDOWN, "profile": EXPORT_PROFILE},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(content_type)
    assert "attachment" in response.headers["content-disposition"]
    assert response.content.startswith(signature)


def test_resume_export_rejects_missing_contact():
    response = TestClient(app).post(
        "/api/resume/export/pdf",
        json={"resume": "# 小林\n\n## 教育背景\n\n某大学", "profile": {"name": "小林"}},
    )
    assert response.status_code == 422
    assert "联系方式" in response.json()["detail"]


def test_tailor_audit_only_allows_confirmed_sources():
    prompt = ResumeService._tailor_audit_prompt(
        "# 小林\n\n- 运营账号",
        ["用户确认：使用剪映"],
        "# 小林\n\n- 熟练使用剪映运营账号",
    )
    assert "唯一允许的事实来源" in prompt
    assert "用户本轮明确确认" in prompt
    assert "能力推导" in prompt
    assert "不要仅因能力词没有在原文逐字出现就删除" in prompt
    assert '"supported_inferences"' in prompt
    assert 'category=wording' in prompt
    assert 'category=new_fact' in prompt
    assert 'risk_level=yellow' in prompt
    assert 'risk_level=red' in prompt
    assert '"safe_resume"' in prompt


def test_tailor_prompt_requires_supported_ability_translation():
    prompt = ResumeService._tailor_prompt(
        "# 小林\n\n- 组织校园活动",
        "要求组织协调能力",
    )
    assert "可迁移能力" in prompt
    assert "组织活动 → 组织协调能力" in prompt
    assert "这属于优化表达，不是编造" in prompt
    assert "具备组织协调与执行能力" in prompt
    assert "禁止使用“体现、展现、反映、锻炼了某能力”" in prompt
    assert "不要为每段机械增加" in prompt


def test_tailor_resume_runs_generation_then_fact_audit():
    service = ResumeService()
    service.client = object()
    captured = {}

    def fake_chat(prompt):
        captured["generation"] = prompt
        return "# 小林\n\n- 独立运营账号"

    def fake_chat_json(prompt):
        captured["audit"] = prompt
        return {
            "status": "corrected",
            "summary": "删除了无法确认的主导程度。",
            "unsupported_claims": ["独立运营"],
            "corrections": [{"before": "独立运营", "after": "参与运营", "reason": "事实不足", "evidence": "事实来源中未找到", "category": "new_fact", "risk_level": "red"}],
            "safe_resume": "# 小林\n\n- 参与账号运营",
        }

    service._chat = fake_chat
    service._chat_json = fake_chat_json
    result = service.tailor_resume("# 小林\n\n- 参与账号运营", "内容运营", "突出执行", ["发布过视频"])
    assert result["resume"].endswith("独立运营账号")
    assert result["audited_resume"].endswith("参与账号运营")
    assert result["audit"]["status"] == "corrected"
    assert result["audit"]["corrections"][0]["risk_level"] == "red"
    assert result["audit"]["corrections"][0]["category"] == "new_fact"
    assert len(result["agent_trace"]) == 3
    assert "发布过视频" in captured["generation"]
    assert "唯一允许的事实来源" in captured["audit"]


def test_tailor_resume_normalizes_passed_audit_with_corrections():
    service = ResumeService()
    service.client = object()
    service._chat = lambda prompt: "# 小林\n\n- 组织活动，体现组织能力"
    service._chat_json = lambda prompt: {
        "status": "passed",
        "summary": "已修正一处程度词。",
        "supported_inferences": [{"expression": "组织能力", "evidence": "组织活动", "reason": "直接支持"}],
        "unsupported_claims": [],
        "corrections": [{"before": "组织能力极强", "after": "体现组织能力", "reason": "程度无证据"}],
        "safe_resume": "# 小林\n\n- 组织活动，体现组织能力",
    }
    result = service.tailor_resume("# 小林\n\n- 组织活动", "要求组织能力")
    assert result["audit"]["status"] == "corrected"
    assert result["resume"].endswith("体现组织能力")
    assert result["audited_resume"].endswith("体现组织能力")
    assert result["audit"]["corrections"][0]["risk_level"] == "yellow"
    assert result["audit"]["corrections"][0]["category"] == "wording"


def test_jd_tailor_route_is_available():
    assert any(route.path == "/api/jd/tailor" for route in app.routes)


def test_jd_evidence_interview_prompt_limits_scope_and_followups():
    prompt = ResumeService._jd_evidence_interview_prompt(
        "# 小林\n\n- 做过用户访谈", "要求用户研究能力", "用户研究能力",
        "你做过哪些用户研究？", "访谈过用户", [],
        [{"section": "项目经历", "text": "做过用户访谈", "source": "用户输入", "status": "confirmed"}], 1,
    )
    assert "不能替用户补经历、技能、数据或结果" in prompt
    assert "最多允许 2 次" in prompt
    assert "一次只问一个问题" in prompt


def test_jd_evidence_interview_can_follow_up_and_stops_at_limit():
    service = ResumeService()
    service.client = object()

    def fake_chat_json(prompt, **kwargs):
        return {"status": "follow_up", "follow_up_question": "你在访谈中具体负责什么？", "summary": "用户做过访谈", "reason": "需要明确职责"}

    service._chat_json = fake_chat_json
    first = service.evaluate_jd_evidence(
        "# 小林\n\n- 做过用户访谈", "要求用户研究能力", "用户研究能力",
        "你做过哪些用户研究？", "访谈过用户", [], [], 0,
    )
    assert first["status"] == "follow_up"
    assert "具体负责什么" in first["follow_up_question"]
    capped = service.evaluate_jd_evidence(
        "# 小林\n\n- 做过用户访谈", "要求用户研究能力", "用户研究能力",
        "你在访谈中具体负责什么？", "整理访谈记录", [], [], 2,
    )
    assert capped["status"] == "resolved"
    assert capped["follow_up_question"] == ""


def test_jd_evidence_interview_handles_explicit_none_without_model():
    service = ResumeService()
    result = service.evaluate_jd_evidence(
        "# 小林", "要求 SQL", "SQL", "是否使用过 SQL？", "确实没有", [], [], 0,
    )
    assert result["status"] == "insufficient"


def test_jd_evidence_interview_route_is_available():
    assert any(route.path == "/api/jd/interview/evaluate" for route in app.routes)


def test_fragment_revision_prompt_keeps_scope_and_fact_boundary():
    prompt = ResumeService._fragment_revision_prompt(
        "# 小林\n\n## 项目经历\n\n**履历星球**\n\n- 完成简历工作台",
        "entry",
        "项目经历 · 履历星球",
        "**履历星球**\n\n- 完成简历工作台",
        "突出产品能力",
        [{"section": "项目经历", "text": "完成简历工作台", "source": "用户输入", "status": "confirmed"}],
        "要求产品设计能力",
    )
    assert "只要求修改当前选中的单条经历" in prompt
    assert "不要重写整份简历" in prompt
    assert "用户的修改要求是表达目标，不自动视为新增事实来源" in prompt
    assert "目标 JD 只用于调整表达重点" in prompt
    assert "完成简历工作台" in prompt


def test_fragment_revision_runs_generation_and_audit_without_overwriting_original():
    service = ResumeService()
    service.client = object()
    calls = []

    def fake_chat_json(prompt, **kwargs):
        calls.append(prompt)
        if len(calls) == 1:
            return {
                "revised_text": "**履历星球**\n\n- 独立完成简历工作台并提升招聘效率",
                "summary": "突出产品闭环",
                "changes": ["强化产品表达"],
            }
        return {
            "status": "passed",
            "summary": "发现一条新增结果。",
            "supported_inferences": [{"expression": "产品能力", "evidence": "完成简历工作台", "reason": "直接支持"}],
            "corrections": [{
                "before": "并提升招聘效率", "after": "", "reason": "结果无依据",
                "evidence": "事实来源中未找到", "category": "new_fact", "risk_level": "yellow",
            }],
            "safe_text": "**履历星球**\n\n- 独立完成简历工作台",
        }

    service._chat_json = fake_chat_json
    resume = "# 小林\n\n## 项目经历\n\n**履历星球**\n\n- 完成简历工作台"
    result = service.revise_resume_fragment(
        resume, "entry", "项目经历 · 履历星球", "**履历星球**\n\n- 完成简历工作台",
        "突出产品能力", [{"section": "项目经历", "text": "完成简历工作台", "source": "用户输入", "status": "confirmed"}],
    )
    assert result["original_text"].endswith("完成简历工作台")
    assert result["revised_text"].endswith("提升招聘效率")
    assert result["safe_text"].endswith("完成简历工作台")
    assert result["audit"]["status"] == "corrected"
    assert result["audit"]["corrections"][0]["risk_level"] == "red"
    assert len(calls) == 2


def test_fragment_revision_rejects_stale_target():
    service = ResumeService()
    with pytest.raises(ValueError, match="所选内容已经变化"):
        service.revise_resume_fragment("# 小林\n\n- 当前内容", "entry", "经历", "- 旧内容", "精简")


def test_fragment_revision_retries_when_model_returns_original_text():
    service = ResumeService()
    service.client = object()
    calls = []

    def fake_chat_json(prompt, **kwargs):
        calls.append(prompt)
        if len(calls) == 1:
            return {"revised_text": "- 负责账号运营", "summary": "未改动", "changes": []}
        if len(calls) == 2:
            assert "上一轮因过度保守把原文原样返回" in prompt
            return {"candidates": [{"strategy": "action_first", "text": "- 独立负责账号内容策划与日常运营"}], "summary": "表达更具体", "changes": ["强化职责表达"]}
        return {"status": "passed", "summary": "事实检查通过", "corrections": [], "safe_text": "- 独立负责账号内容策划与日常运营"}

    service._chat_json = fake_chat_json
    result = service.revise_resume_fragment(
        "# 小林\n\n## 工作经历\n\n- 负责账号运营", "section", "工作经历模块",
        "- 负责账号运营", "表达得更专业", [{"section": "工作经历", "text": "负责账号运营", "source": "用户输入", "status": "confirmed"}],
    )
    assert result["revised_text"] != result["original_text"]
    assert len(calls) == 3


def test_fragment_revision_selects_matching_candidate_and_preserves_entry_heading():
    service = ResumeService()
    service.client = object()
    calls = []

    def fake_chat_json(prompt, **kwargs):
        calls.append(prompt)
        if len(calls) == 1:
            return {"revised_text": "**知识助手**\n\n- 完成需求梳理与功能测试", "summary": "未改动", "changes": []}
        if len(calls) == 2:
            return {
                "candidates": [
                    {"strategy": "action_first", "text": "- 完成需求梳理与功能测试"},
                    {"strategy": "ability_first", "text": "- 具备需求梳理与质量验证能力，完成功能测试"},
                    {"strategy": "concise_restructure", "text": "- 完成需求梳理、功能测试"},
                ],
                "summary": "提供三种改写",
                "changes": ["重组表达"],
            }
        return {"status": "passed", "summary": "事实检查通过", "corrections": [], "safe_text": "**知识助手**\n\n- 具备需求梳理与质量验证能力，完成功能测试"}

    service._chat_json = fake_chat_json
    original = "**知识助手**\n\n- 完成需求梳理与功能测试"
    result = service.revise_resume_fragment(
        f"# 小林\n\n## 项目经历\n\n{original}", "entry", "项目经历 · 知识助手", original,
        "突出这段经历直接支持的能力和价值", [{"section": "项目经历", "text": "完成需求梳理与功能测试", "source": "用户输入", "status": "confirmed"}],
    )
    assert result["revised_text"].startswith("**知识助手**")
    assert "具备需求梳理与质量验证能力" in result["revised_text"]


def test_fragment_revision_route_is_available():
    assert any(route.path == "/api/resume/revise-fragment" for route in app.routes)


def test_structured_resume_requires_name_and_contact():
    assert not ResumeData(name="小林", contact="").can_generate
    assert ResumeData(name="小林", contact="13800000000").can_generate


def test_structured_resume_hides_empty_sections():
    data = ResumeData.from_answers({"name": "小林", "contact": "邮箱@example.com", "project": "无"})
    assert data.visible_sections() == []


def test_answers_migrate_to_repeatable_entries():
    data = ResumeData.from_answers({
        "name": "小林", "contact": "邮箱@example.com", "education": "某大学 产品设计 本科",
        "experience": "负责用户访谈\n输出产品方案", "project": "无", "skills": "Figma\nPython",
    })
    assert len(data.education) == 1
    assert data.experience[0].bullets == ["负责用户访谈", "输出产品方案"]
    assert data.skills == ["Figma", "Python"]


def test_resume_service_uses_project_deepseek_configuration():
    service = ResumeService()
    assert service.client is not None
    assert service.model == "deepseek-chat"


def test_draft_survives_a_new_session(tmp_path):
    engine = InterviewEngine()
    state = engine.start()
    engine.answer(state, "小林")
    engine.answer(state, "产品经理")
    draft_path = tmp_path / "resume-draft.json"
    save_draft(
        state,
        base_resume="# 小林",
        resume_candidate="# 小林（优化稿）",
        resume_pending=[{"id": "p1", "question": "是否负责剪辑？", "proposed_text": "负责剪辑"}],
        jd_text="短视频运营岗位",
        jd_result={"overall_score": 80},
        path=draft_path,
    )

    restored = load_draft(draft_path)
    assert restored is not None
    assert restored["state"].answers == {"name": "小林", "target_role": "产品经理"}
    assert restored["state"].current_index == state.current_index
    assert restored["base_resume"] == "# 小林"
    assert restored["resume_candidate"] == "# 小林（优化稿）"
    assert restored["resume_pending"][0]["id"] == "p1"
    assert restored["jd_text"] == "短视频运营岗位"
    assert restored["jd_result"]["overall_score"] == 80


def test_old_txt_resume_can_be_extracted():
    client = TestClient(app)
    response = client.post(
        "/api/resume/parse",
        files={"file": ("旧简历.txt", "姓名：小林\n技能：剪映".encode("utf-8"), "text/plain")},
    )
    assert response.status_code == 200
    assert "技能：剪映" in response.json()["text"]


def test_old_docx_resume_can_be_extracted():
    document = Document()
    document.add_paragraph("小林｜短视频运营")
    stream = BytesIO()
    document.save(stream)
    response = TestClient(app).post(
        "/api/resume/parse",
        files={"file": ("旧简历.docx", stream.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert response.status_code == 200
    assert "短视频运营" in response.json()["text"]


def test_old_pdf_resume_can_be_extracted():
    stream = BytesIO()
    pdf = canvas.Canvas(stream)
    pdf.drawString(80, 780, "Resume test content")
    pdf.save()
    response = TestClient(app).post(
        "/api/resume/parse",
        files={"file": ("resume.pdf", stream.getvalue(), "application/pdf")},
    )
    assert response.status_code == 200
    assert "Resume test content" in response.json()["text"]


def _sample_image_bytes() -> bytes:
    stream = BytesIO()
    Image.new("RGB", (800, 600), "white").save(stream, format="PNG")
    return stream.getvalue()


def test_local_ocr_normalizes_detected_lines_and_confidence():
    class FakeResult:
        txts = ["姓名：小林", "技能：剪映"]
        scores = [0.91, 0.85]

    result = extract_image_text(_sample_image_bytes(), engine=lambda _image: FakeResult())
    assert result.text == "姓名：小林\n技能：剪映"
    assert result.line_count == 2
    assert result.mean_confidence == 0.88


def test_image_resume_can_be_extracted_with_local_ocr(monkeypatch):
    monkeypatch.setattr(
        "src.api.resume_api.extract_image_text",
        lambda _content: OcrResult("姓名：小林\n技能：剪映", 2, 0.93),
    )
    response = TestClient(app).post(
        "/api/resume/parse",
        files={"file": ("resume.png", _sample_image_bytes(), "image/png")},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["text"] == "姓名：小林\n技能：剪映"
    assert payload["extraction_method"] == "ocr"
    assert payload["line_count"] == 2
    assert payload["mean_confidence"] == 0.93


def test_existing_resume_optimization_keeps_target_role_and_fact_boundary():
    service = ResumeService()
    service.client = object()
    captured = {}

    def fake_chat_json(prompt):
        captured["prompt"] = prompt
        return {"resume_markdown": "# 小林\n\n## 经历\n\n- 运营账号", "pending": []}

    service._chat_json = fake_chat_json
    result = service.optimize_existing_resume("帮瑜伽馆发抖音", "短视频运营")
    assert "短视频运营" in captured["prompt"]
    assert "不得新增" in captured["prompt"]
    assert result["resume_markdown"].startswith("# 小林")
