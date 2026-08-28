"""履历星球前后端分离 API。"""

from __future__ import annotations

import re
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import quote

from docx import Document
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from src.resume.export import markdown_resume_to_docx, markdown_resume_to_pdf
from src.resume.ocr import extract_image_text
from src.resume.service import ResumeService


app = FastAPI(title="履历星球 API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


class GenerateRequest(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict)


class FactSyncRequest(BaseModel):
    fact_master: list[dict[str, str]] = Field(default_factory=list)
    current_resume: str = ""


class ResumeCheckRequest(BaseModel):
    resume: str
    jd: str = ""
    fact_master: list[dict[str, str]] = Field(default_factory=list)
    layout: dict[str, float] = Field(default_factory=dict)


class ResumeExportRequest(BaseModel):
    resume: str
    profile: dict[str, Any] = Field(default_factory=dict)


class JdRequest(BaseModel):
    resume: str
    jd: str
    fact_master: list[dict[str, str]] = Field(default_factory=list)


class TailorRequest(JdRequest):
    instructions: str = ""
    confirmed_facts: list[str] = Field(default_factory=list)


class JdEvidenceInterviewRequest(JdRequest):
    requirement: str
    question: str
    answer: str
    history: list[dict[str, str]] = Field(default_factory=list)
    follow_up_count: int = 0


class OptimizeExistingRequest(BaseModel):
    resume_text: str
    target_role: str = ""


class ResumeRevisionRequest(BaseModel):
    resume: str
    target_kind: str = "entry"
    target_label: str = "所选内容"
    target_text: str
    instruction: str
    fact_master: list[dict[str, str]] = Field(default_factory=list)
    jd: str = ""


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/resume/generate")
def generate_resume(payload: GenerateRequest) -> dict[str, Any]:
    try:
        return ResumeService().generate_base_resume_package(payload.answers)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=422 if isinstance(exc, ValueError) else 503, detail=str(exc)) from exc


@app.post("/api/resume/regenerate-from-facts")
def regenerate_from_facts(payload: FactSyncRequest) -> dict[str, Any]:
    try:
        return ResumeService().regenerate_from_fact_master(payload.fact_master, payload.current_resume)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=422 if isinstance(exc, ValueError) else 503, detail=str(exc)) from exc


@app.post("/api/resume/check")
def check_resume(payload: ResumeCheckRequest) -> dict[str, Any]:
    try:
        return ResumeService().check_resume_quality(payload.resume, payload.jd, payload.fact_master, payload.layout)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/resume/export/{file_format}")
def export_resume(file_format: str, payload: ResumeExportRequest) -> Response:
    """Export the current base or tailored resume using the unified A4 template."""
    try:
        name = str(payload.profile.get("name") or "简历").strip()
        safe_name = re.sub(r'[\\/:*?"<>|\r\n]+', "", name) or "简历"
        if file_format == "docx":
            content = markdown_resume_to_docx(payload.resume, payload.profile)
            media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        elif file_format == "pdf":
            content = markdown_resume_to_pdf(payload.resume, payload.profile)
            media_type = "application/pdf"
        else:
            raise ValueError("暂时只支持 Word（DOCX）和 PDF。")
        filename = f"{safe_name}的简历.{file_format}"
        disposition = f"attachment; filename=resume.{file_format}; filename*=UTF-8''{quote(filename)}"
        return Response(content=content, media_type=media_type, headers={"Content-Disposition": disposition})
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/resume/parse")
async def parse_resume(file: UploadFile = File(...)) -> dict[str, Any]:
    """Extract editable text from a resume or JD document."""
    filename = file.filename or "未命名简历"
    suffix = Path(filename).suffix.lower()
    content = await file.read()
    if not content:
        raise HTTPException(status_code=422, detail="上传的文件是空的。")
    if len(content) > 15 * 1024 * 1024:
        raise HTTPException(status_code=422, detail="文件不能超过 15MB。")
    extraction_method = "text"
    line_count: int | None = None
    mean_confidence: float | None = None
    try:
        if suffix == ".docx":
            document = Document(BytesIO(content))
            lines = [paragraph.text.strip() for paragraph in document.paragraphs if paragraph.text.strip()]
            for table in document.tables:
                for row in table.rows:
                    cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                    if cells:
                        lines.append(" | ".join(cells))
            text = "\n".join(lines)
        elif suffix == ".pdf":
            try:
                from pypdf import PdfReader
            except ImportError as exc:
                raise RuntimeError("PDF 读取组件尚未安装，请安装 pypdf 后重试。") from exc
            reader = PdfReader(BytesIO(content))
            text = "\n\n".join((page.extract_text() or "").strip() for page in reader.pages).strip()
            if not text:
                raise ValueError("这份 PDF 可能是扫描图片，暂时无法直接提取文字。请上传 Word/TXT，或把文字粘贴到下方。")
        elif suffix in {".txt", ".md"}:
            for encoding in ("utf-8-sig", "gb18030"):
                try:
                    text = content.decode(encoding).strip()
                    break
                except UnicodeDecodeError:
                    continue
            else:
                raise ValueError("无法识别文本编码，请另存为 UTF-8 后重试。")
        elif suffix in {".png", ".jpg", ".jpeg", ".webp"}:
            result = await run_in_threadpool(extract_image_text, content)
            text = result.text
            extraction_method = "ocr"
            line_count = result.line_count
            mean_confidence = result.mean_confidence
        else:
            raise ValueError("暂时支持 PDF、Word（.docx）、TXT、Markdown 和图片简历。")
        if not text.strip():
            raise ValueError("没有从文件中读取到文字，请换一个文件或直接粘贴内容。")
        return {
            "text": text.strip(),
            "filename": filename,
            "file_type": suffix.lstrip("."),
            "extraction_method": extraction_method,
            "line_count": line_count,
            "mean_confidence": mean_confidence,
        }
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"简历读取失败：{exc}") from exc


@app.post("/api/resume/optimize-existing")
def optimize_existing_resume(payload: OptimizeExistingRequest) -> dict[str, Any]:
    try:
        return ResumeService().optimize_existing_resume(payload.resume_text, payload.target_role)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=422 if isinstance(exc, ValueError) else 503, detail=str(exc)) from exc


@app.post("/api/resume/revise-fragment")
def revise_resume_fragment(payload: ResumeRevisionRequest) -> dict[str, Any]:
    try:
        return ResumeService().revise_resume_fragment(
            payload.resume,
            payload.target_kind,
            payload.target_label,
            payload.target_text,
            payload.instruction,
            payload.fact_master,
            payload.jd,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=422 if isinstance(exc, ValueError) else 503, detail=str(exc)) from exc


@app.post("/api/jd/analyze")
def analyze_jd(payload: JdRequest) -> dict[str, Any]:
    try:
        return ResumeService().analyze_jd(payload.resume, payload.jd, payload.fact_master)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=422 if isinstance(exc, ValueError) else 503, detail=str(exc)) from exc


@app.post("/api/jd/interview/evaluate")
def evaluate_jd_interview(payload: JdEvidenceInterviewRequest) -> dict[str, Any]:
    try:
        return ResumeService().evaluate_jd_evidence(
            payload.resume,
            payload.jd,
            payload.requirement,
            payload.question,
            payload.answer,
            payload.history,
            payload.fact_master,
            payload.follow_up_count,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=422 if isinstance(exc, ValueError) else 503, detail=str(exc)) from exc


@app.post("/api/jd/tailor")
def tailor_resume(payload: TailorRequest) -> dict[str, Any]:
    try:
        return ResumeService().tailor_resume(
            payload.resume,
            payload.jd,
            payload.instructions,
            payload.confirmed_facts,
            payload.fact_master,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=422 if isinstance(exc, ValueError) else 503, detail=str(exc)) from exc
