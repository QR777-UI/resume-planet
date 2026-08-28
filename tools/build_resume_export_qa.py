"""Build representative DOCX/PDF files for visual export QA."""

from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw

from src.resume.export import markdown_resume_to_docx, markdown_resume_to_pdf


MARKDOWN = """# 林晓

13800000000｜linxiao@example.com｜成都

## 核心优势

- 具备**用户访谈与需求分析**能力，能够将口语化经历整理为结构化求职档案。
- 具备 AI 产品从 0 到 1 的执行经验，持续推进需求梳理、原型开发、测试与迭代。
- 重视事实边界与用户决策权，能够设计可追溯、可复核的 AI 内容工作流。

## 专业技能

- 产品工具：Figma、Axure、Notion；能够独立完成流程设计与交互原型。
- AI 工具：Codex、Cursor、WorkBuddy；熟悉提示词设计与模型结果审计。
- 技术基础：Python、FastAPI、Next.js、React、TypeScript、pytest。

## 项目经历

### 履历星球 AI 简历工作台｜产品设计与开发｜2026.08

- 面向中文求职者设计 AI 简历工作台，覆盖动态访谈、旧简历优化、岗位分析与岗位定制流程。
- 建立结构化事实母版与三级事实审计，将用户硬事实、AI 能力推导和待确认新事实分层管理。
- 使用 Next.js、React 与 FastAPI 完成前后端实现，配套本地草稿恢复、ATS 检查和一页排版检测。

### 服装趋势分析 Agent｜独立开发｜2026.07-2026.08

- 搭建服装趋势研究 Agent，通过任务规划、知识检索和结构化输出支持品类趋势分析。
- 引入 RAG 检索与工具调用机制，持续完善测试用例与异常处理流程。

## 校园经历

### 班级心理委员｜昆明传媒学院

- 负责同学心理沟通与活动组织，具备倾听、需求识别和跨角色沟通能力。

## 教育背景

昆明传媒学院｜音乐表演｜本科｜2026届

## 荣誉奖项

- 国家级歌唱比赛一等奖；英语四级。
"""


def make_photo_data_url() -> str:
    image = Image.new("RGB", (640, 640), "#d8e1f2")
    draw = ImageDraw.Draw(image)
    draw.ellipse((170, 90, 470, 390), fill="#7d8fb3")
    draw.rounded_rectangle((105, 350, 535, 690), radius=120, fill="#42567d")
    stream = BytesIO()
    image.save(stream, format="PNG")
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode("ascii")


def main() -> None:
    output_dir = Path("tmp/export-qa")
    output_dir.mkdir(parents=True, exist_ok=True)
    profile = {
        "name": "林晓",
        "contact": "13800000000｜linxiao@example.com｜成都",
        "targetRole": "AI 产品经理",
        "photoDataUrl": make_photo_data_url(),
        "photoX": 50,
        "photoY": 42,
        "photoZoom": 1.15,
    }
    docx_path = output_dir / "履历星球_导出验收.docx"
    pdf_path = output_dir / "履历星球_导出验收.pdf"
    docx_path.write_bytes(markdown_resume_to_docx(MARKDOWN, profile))
    pdf_path.write_bytes(markdown_resume_to_pdf(MARKDOWN, profile))
    print(docx_path.resolve())
    print(pdf_path.resolve())


if __name__ == "__main__":
    main()
