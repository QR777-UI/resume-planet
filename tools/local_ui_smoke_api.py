"""仅用于本地前端交互验收的无网络合成 API。

启动方式：python -m uvicorn tools.local_ui_smoke_api:app --host 127.0.0.1 --port 8000
该服务不会读取 .env、不会连接任何模型，也不能用于生产环境。
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware


app = FastAPI(title="履历星球本地 UI 验收 API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["POST", "GET"],
    allow_headers=["Content-Type"],
)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ui-smoke-only"}


@app.post("/api/resume/generate")
def generate(payload: dict[str, Any]) -> dict[str, Any]:
    answers = payload.get("answers") or {}
    name = str(answers.get("name") or "测试用户")
    contact = str(answers.get("contact") or "test@example.com")
    target = str(answers.get("target_role") or "产品助理")
    return {
        "resume_markdown": (
            f"# {name}\n\n{contact}\n\n求职意向：{target}\n\n"
            "## 核心优势\n\n- 具备产品需求梳理与落地执行能力。\n\n"
            "## 项目经历\n\n**履历星球｜产品设计与开发｜2026**\n\n"
            "- 设计并实现中文简历工作台。\n"
            "- 完成需求梳理、前后端开发与测试。\n\n"
            "## 专业技能\n\n- Next.js、TypeScript、Python、FastAPI"
        ),
        "pending": [],
    }


@app.post("/api/resume/revise-fragment")
def revise(payload: dict[str, Any]) -> dict[str, Any]:
    original = str(payload.get("target_text") or "")
    revised = original.replace(
        "设计并实现中文简历工作台。",
        "完成中文简历工作台从需求梳理到功能交付的产品闭环。",
    )
    if revised == original:
        revised = original + "\n- 优化信息结构，提升招聘者阅读效率。"
    return {
        "target_kind": payload.get("target_kind", "entry"),
        "target_label": payload.get("target_label", "所选内容"),
        "original_text": original,
        "revised_text": revised,
        "safe_text": revised,
        "summary": "已按合成测试要求突出产品闭环，未连接外部模型。",
        "changes": ["重组动作顺序", "突出从需求到交付的闭环"],
        "audit": {
            "status": "passed",
            "summary": "合成测试结果未引入额外事实。",
            "supported_inferences": [],
            "corrections": [],
        },
    }
