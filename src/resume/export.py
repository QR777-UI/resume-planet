"""统一中文简历模板的 Word / PDF 导出。"""

from __future__ import annotations

import base64
import binascii
import re
from html import escape
from io import BytesIO
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor
from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import HRFlowable
from reportlab.platypus import Image as PdfImage
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from PIL import Image

from .models import ResumeData, ResumeEntry


FONT = "Microsoft YaHei"
INK = "172036"
ACCENT = "3559A8"
MUTED = "65708A"
RULE = "D9DFEA"


def _set_run_font(run, size: float, *, bold: bool = False, color: str = INK) -> None:
    run.font.name = FONT
    run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), FONT)
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)


def _set_bottom_border(paragraph, color: str = RULE, size: int = 8) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    borders = p_pr.find(qn("w:pBdr"))
    if borders is None:
        borders = OxmlElement("w:pBdr")
        p_pr.append(borders)
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(size))
    bottom.set(qn("w:space"), "4")
    bottom.set(qn("w:color"), color)
    borders.append(bottom)


def _entry_header(entry: ResumeEntry) -> tuple[str, str]:
    left = "｜".join(part for part in (entry.organization, entry.title) if part)
    date = "—".join(part for part in (entry.start_date, entry.end_date) if part)
    right = " · ".join(part for part in (date, entry.location) if part)
    return left, right


def resume_to_docx(data: ResumeData) -> bytes:
    if not data.can_generate:
        raise ValueError("姓名和联系方式为必填项。")
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.top_margin = section.bottom_margin = Mm(13)
    section.left_margin = section.right_margin = Mm(17)
    section.header_distance = section.footer_distance = Mm(6)

    normal = doc.styles["Normal"]
    normal.font.name = FONT
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    normal.font.size = Pt(9.5)
    normal.paragraph_format.space_after = Pt(2)
    normal.paragraph_format.line_spacing = 1.08

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_after = Pt(2)
    _set_run_font(title.add_run(data.name), 20, bold=True)
    if data.target_role:
        _set_run_font(title.add_run(f"  |  {data.target_role}"), 10.5, color=MUTED)

    contact = doc.add_paragraph()
    contact.alignment = WD_ALIGN_PARAGRAPH.CENTER
    contact.paragraph_format.space_after = Pt(5)
    _set_run_font(contact.add_run(data.contact), 9, color=MUTED)

    if data.summary:
        summary = doc.add_paragraph()
        summary.paragraph_format.space_after = Pt(4)
        _set_run_font(summary.add_run(data.summary), 9.5)

    for section_title, content in data.visible_sections():
        heading = doc.add_paragraph()
        heading.paragraph_format.space_before = Pt(5)
        heading.paragraph_format.space_after = Pt(3)
        heading.paragraph_format.keep_with_next = True
        _set_run_font(heading.add_run(section_title), 11, bold=True, color=ACCENT)
        _set_bottom_border(heading)
        if section_title == "专业技能":
            paragraph = doc.add_paragraph()
            _set_run_font(paragraph.add_run(" · ".join(content)), 9.5)  # type: ignore[arg-type]
            continue
        for entry in content:  # type: ignore[assignment]
            left, right = _entry_header(entry)
            if left or right:
                header = doc.add_paragraph()
                header.paragraph_format.keep_with_next = bool(entry.bullets)
                header.paragraph_format.space_after = Pt(1)
                _set_run_font(header.add_run(left), 9.8, bold=True)
                if right:
                    _set_run_font(header.add_run(("    " if left else "") + right), 8.8, color=MUTED)
            for bullet in entry.bullets:
                p = doc.add_paragraph(style="List Bullet")
                p.paragraph_format.left_indent = Mm(4)
                p.paragraph_format.first_line_indent = Mm(-2.5)
                p.paragraph_format.space_after = Pt(1.5)
                _set_run_font(p.add_run(bullet), 9.3)

    output = BytesIO()
    doc.save(output)
    return output.getvalue()


def _find_cjk_font() -> str:
    candidates = [
        Path("C:/Windows/Fonts/msyh.ttc"),
        Path("C:/Windows/Fonts/msyh.ttf"),
        Path("C:/Windows/Fonts/simhei.ttf"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    raise RuntimeError("未找到中文字体，请安装 Microsoft YaHei 或 SimHei。")


def resume_to_pdf(data: ResumeData) -> bytes:
    if not data.can_generate:
        raise ValueError("姓名和联系方式为必填项。")
    font_name = "ResumeCJK"
    if font_name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(font_name, _find_cjk_font(), subfontIndex=0))

    output = BytesIO()
    doc = SimpleDocTemplate(
        output, pagesize=A4, leftMargin=17 * mm, rightMargin=17 * mm,
        topMargin=13 * mm, bottomMargin=13 * mm,
        title=f"{data.name}的简历", author=data.name,
    )
    base = ParagraphStyle("base", fontName=font_name, fontSize=9.3, leading=12, textColor=HexColor(f"#{INK}"), spaceAfter=2)
    title = ParagraphStyle("title", parent=base, fontSize=20, leading=24, alignment=TA_CENTER, spaceAfter=2)
    contact = ParagraphStyle("contact", parent=base, fontSize=8.8, leading=11, alignment=TA_CENTER, textColor=HexColor(f"#{MUTED}"), spaceAfter=7)
    heading = ParagraphStyle("heading", parent=base, fontSize=11, leading=14, textColor=HexColor(f"#{ACCENT}"), spaceBefore=5, spaceAfter=3, borderColor=HexColor(f"#{RULE}"), borderWidth=0, borderBottomWidth=.7, borderPadding=2)
    entry_style = ParagraphStyle("entry", parent=base, fontSize=9.7, leading=12, spaceAfter=1)
    bullet_style = ParagraphStyle("bullet", parent=base, leftIndent=9, firstLineIndent=0, spaceAfter=1.5)

    role = f"  |  <font size='10' color='#{MUTED}'>{data.target_role}</font>" if data.target_role else ""
    story = [Paragraph(f"<b>{data.name}</b>{role}", title), Paragraph(data.contact, contact)]
    if data.summary:
        story.extend([Paragraph(data.summary, base), Spacer(1, 2)])
    for section_title, content in data.visible_sections():
        story.append(Paragraph(f"<b>{section_title}</b>", heading))
        if section_title == "专业技能":
            for skill in content:  # type: ignore[assignment]
                story.append(Paragraph(skill, base))
            continue
        for entry in content:  # type: ignore[assignment]
            left, right = _entry_header(entry)
            block = []
            if left or right:
                spacer = "&nbsp;&nbsp;&nbsp;&nbsp;" if left and right else ""
                block.append(Paragraph(f"<b>{left}</b>{spacer}<font color='#{MUTED}' size='8.5'>{right}</font>", entry_style))
            if entry.bullets:
                for item in entry.bullets:
                    block.append(Paragraph(item, bullet_style, bulletText="•"))
            story.append(KeepTogether(block))
    doc.build(story)
    return output.getvalue()


def _plain_markdown(value: str) -> str:
    """Remove the small inline Markdown subset used by the resume generator."""
    value = re.sub(r"\[([^]]+)]\([^)]+\)", r"\1", value)
    return value.replace("**", "").replace("__", "").replace("`", "").strip()


def _export_lines(markdown: str, contact: str) -> list[tuple[str, str]]:
    """Convert resume Markdown into stable document blocks without losing sections."""
    blocks: list[tuple[str, str]] = []
    compact_contact = re.sub(r"\W", "", contact, flags=re.UNICODE).lower()
    contact_skipped = False
    for raw in markdown.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line or re.fullmatch(r"-{3,}|_{3,}|\*{3,}", line):
            continue
        if line.startswith("# "):
            continue
        if line.startswith("## "):
            blocks.append(("heading", _plain_markdown(line[3:])))
            continue
        if line.startswith("### "):
            blocks.append(("subheading", _plain_markdown(line[4:])))
            continue
        bullet = re.match(r"^(?:[-*+] |\d+[.)]\s+)(.+)$", line)
        if bullet:
            blocks.append(("bullet", bullet.group(1).strip()))
            continue
        plain = line.lstrip("> ")
        compact_line = re.sub(r"\W", "", _plain_markdown(plain), flags=re.UNICODE).lower()
        if compact_contact and not contact_skipped and (
            compact_line == compact_contact or compact_contact in compact_line or compact_line in compact_contact
        ):
            contact_skipped = True
            continue
        blocks.append(("text", plain))
    return blocks


def _profile_value(profile: dict[str, Any], camel: str, snake: str = "") -> str:
    return str(profile.get(camel) or (profile.get(snake) if snake else "") or "").strip()


def _export_identity(markdown: str, profile: dict[str, Any]) -> tuple[str, str, str]:
    markdown_name = re.search(r"^#\s+(.+)$", markdown, flags=re.MULTILINE)
    name = _profile_value(profile, "name") or (_plain_markdown(markdown_name.group(1)) if markdown_name else "")
    contact = _profile_value(profile, "contact")
    target_role = _profile_value(profile, "targetRole", "target_role")
    if not name or not contact:
        raise ValueError("姓名和联系方式为必填项。")
    return name, contact, target_role


def _prepared_photo(profile: dict[str, Any]) -> bytes | None:
    data_url = _profile_value(profile, "photoDataUrl", "photo_data_url")
    if not data_url:
        return None
    try:
        header, encoded = data_url.split(",", 1)
        if not header.startswith("data:image/") or ";base64" not in header:
            raise ValueError
        payload = base64.b64decode(encoded, validate=True)
        if len(payload) > 10 * 1024 * 1024:
            raise ValueError
        with Image.open(BytesIO(payload)) as source:
            image = source.convert("RGB")
            width, height = image.size
            zoom = max(1.0, min(2.2, float(profile.get("photoZoom", profile.get("photo_zoom", 1)) or 1)))
            x = max(0.0, min(100.0, float(profile.get("photoX", profile.get("photo_x", 50)) or 50))) / 100
            y = max(0.0, min(100.0, float(profile.get("photoY", profile.get("photo_y", 50)) or 50))) / 100
            crop_height = min(height / zoom, width / (80 / 98) / zoom)
            crop_width = crop_height * (80 / 98)
            left = (width - crop_width) * x
            top = (height - crop_height) * y
            image = image.crop((left, top, left + crop_width, top + crop_height)).resize((480, 588), Image.Resampling.LANCZOS)
            output = BytesIO()
            image.save(output, format="JPEG", quality=90, optimize=True)
            return output.getvalue()
    except (ValueError, TypeError, binascii.Error, OSError) as exc:
        raise ValueError("照片数据无法读取，请删除后重新上传。") from exc


def _add_markdown_runs(paragraph, text: str, size: float = 9.3) -> None:
    parts = re.split(r"(\*\*[^*]+\*\*)", text)
    for part in parts:
        if not part:
            continue
        bold = part.startswith("**") and part.endswith("**")
        _set_run_font(paragraph.add_run(_plain_markdown(part)), size, bold=bold)


def _set_cell_width(cell, width_dxa: int) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_w = tc_pr.find(qn("w:tcW"))
    if tc_w is None:
        tc_w = OxmlElement("w:tcW")
        tc_pr.append(tc_w)
    tc_w.set(qn("w:w"), str(width_dxa))
    tc_w.set(qn("w:type"), "dxa")


def _set_table_geometry(table, widths_dxa: list[int]) -> None:
    table.autofit = False
    tbl_pr = table._tbl.tblPr
    tbl_w = tbl_pr.find(qn("w:tblW"))
    if tbl_w is None:
        tbl_w = OxmlElement("w:tblW")
        tbl_pr.append(tbl_w)
    tbl_w.set(qn("w:w"), str(sum(widths_dxa)))
    tbl_w.set(qn("w:type"), "dxa")
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        node = OxmlElement(f"w:{edge}")
        node.set(qn("w:val"), "nil")
        borders.append(node)
    tbl_pr.append(borders)
    for cell, width in zip(table.rows[0].cells, widths_dxa):
        _set_cell_width(cell, width)


def markdown_resume_to_docx(markdown: str, profile: dict[str, Any]) -> bytes:
    """Export the current rendered resume to an editable one-page-first DOCX."""
    name, contact, target_role = _export_identity(markdown, profile)
    photo = _prepared_photo(profile)
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.top_margin = section.bottom_margin = Mm(13)
    section.left_margin = section.right_margin = Mm(17)
    section.header_distance = section.footer_distance = Mm(6)

    normal = doc.styles["Normal"]
    normal.font.name = FONT
    normal._element.rPr.rFonts.set(qn("w:ascii"), FONT)
    normal._element.rPr.rFonts.set(qn("w:hAnsi"), FONT)
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    normal.font.size = Pt(9.5)
    normal.paragraph_format.space_after = Pt(2)
    normal.paragraph_format.line_spacing = 1.08

    if photo:
        header = doc.add_table(rows=1, cols=2)
        _set_table_geometry(header, [7480, 1480])
        identity, portrait = header.rows[0].cells
        title = identity.paragraphs[0]
        title.alignment = WD_ALIGN_PARAGRAPH.LEFT
        title.paragraph_format.space_after = Pt(2)
        _set_run_font(title.add_run(name), 20, bold=True)
        if target_role:
            role = identity.add_paragraph()
            role.paragraph_format.space_after = Pt(2)
            _set_run_font(role.add_run(f"求职意向：{target_role}"), 10, color=MUTED)
        contact_line = identity.add_paragraph()
        contact_line.paragraph_format.space_after = Pt(5)
        _set_run_font(contact_line.add_run(contact), 9, color=MUTED)
        portrait_paragraph = portrait.paragraphs[0]
        portrait_paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        portrait_paragraph.add_run().add_picture(BytesIO(photo), width=Mm(20), height=Mm(24.5))
    else:
        title = doc.add_paragraph()
        title.alignment = WD_ALIGN_PARAGRAPH.CENTER
        title.paragraph_format.space_after = Pt(2)
        _set_run_font(title.add_run(name), 20, bold=True)
        if target_role:
            role = doc.add_paragraph()
            role.alignment = WD_ALIGN_PARAGRAPH.CENTER
            role.paragraph_format.space_after = Pt(2)
            _set_run_font(role.add_run(f"求职意向：{target_role}"), 10, color=MUTED)
        contact_line = doc.add_paragraph()
        contact_line.alignment = WD_ALIGN_PARAGRAPH.CENTER
        contact_line.paragraph_format.space_after = Pt(5)
        _set_run_font(contact_line.add_run(contact), 9, color=MUTED)

    for kind, text in _export_lines(markdown, contact):
        if kind == "heading":
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.space_before = Pt(5)
            paragraph.paragraph_format.space_after = Pt(3)
            paragraph.paragraph_format.keep_with_next = True
            _set_run_font(paragraph.add_run(text), 11, bold=True, color=ACCENT)
            _set_bottom_border(paragraph)
        elif kind == "subheading":
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.space_before = Pt(3)
            paragraph.paragraph_format.space_after = Pt(1)
            paragraph.paragraph_format.keep_with_next = True
            _set_run_font(paragraph.add_run(text), 9.8, bold=True)
        elif kind == "bullet":
            paragraph = doc.add_paragraph(style="List Bullet")
            paragraph.paragraph_format.left_indent = Mm(4)
            paragraph.paragraph_format.first_line_indent = Mm(-2.5)
            paragraph.paragraph_format.space_after = Pt(1.5)
            _add_markdown_runs(paragraph, text, 9.3)
        else:
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.space_after = Pt(2)
            _add_markdown_runs(paragraph, text, 9.3)

    output = BytesIO()
    doc.core_properties.title = f"{name}的简历"
    doc.core_properties.author = name
    doc.save(output)
    return output.getvalue()


def _pdf_markup(text: str) -> str:
    parts = re.split(r"(\*\*[^*]+\*\*)", text)
    rendered: list[str] = []
    for part in parts:
        if not part:
            continue
        bold = part.startswith("**") and part.endswith("**")
        clean = escape(_plain_markdown(part))
        rendered.append(f"<b>{clean}</b>" if bold else clean)
    return "".join(rendered)


def markdown_resume_to_pdf(markdown: str, profile: dict[str, Any]) -> bytes:
    """Export the same resume content to a visually matched A4 PDF."""
    name, contact, target_role = _export_identity(markdown, profile)
    photo = _prepared_photo(profile)
    font_name = "ResumeCJK"
    if font_name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(font_name, _find_cjk_font(), subfontIndex=0))

    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        leftMargin=17 * mm,
        rightMargin=17 * mm,
        topMargin=13 * mm,
        bottomMargin=13 * mm,
        title=f"{name}的简历",
        author=name,
    )
    base = ParagraphStyle("resume-base", fontName=font_name, fontSize=9.3, leading=12, textColor=HexColor(f"#{INK}"), spaceAfter=2)
    title_style = ParagraphStyle("resume-title", parent=base, fontSize=20, leading=24, alignment=TA_CENTER, spaceAfter=2)
    role_style = ParagraphStyle("resume-role", parent=base, fontSize=10, leading=12, alignment=TA_CENTER, textColor=HexColor(f"#{MUTED}"), spaceAfter=2)
    contact_style = ParagraphStyle("resume-contact", parent=base, fontSize=8.8, leading=11, alignment=TA_CENTER, textColor=HexColor(f"#{MUTED}"), spaceAfter=6)
    heading_style = ParagraphStyle("resume-heading", parent=base, fontSize=11, leading=14, textColor=HexColor(f"#{ACCENT}"), spaceBefore=5, spaceAfter=1, keepWithNext=True)
    subheading_style = ParagraphStyle("resume-subheading", parent=base, fontSize=9.8, leading=12, spaceBefore=3, spaceAfter=1)
    bullet_style = ParagraphStyle("resume-bullet", parent=base, leftIndent=12, firstLineIndent=-8, bulletIndent=0, spaceAfter=1.5)

    identity: list[Any] = [Paragraph(f"<b>{escape(name)}</b>", title_style)]
    if target_role:
        identity.append(Paragraph(f"求职意向：{escape(target_role)}", role_style))
    identity.append(Paragraph(escape(contact), contact_style))
    story: list[Any]
    if photo:
        photo_title = ParagraphStyle("resume-photo-title", parent=title_style, alignment=TA_LEFT)
        photo_role = ParagraphStyle("resume-photo-role", parent=role_style, alignment=TA_LEFT)
        photo_contact = ParagraphStyle("resume-photo-contact", parent=contact_style, alignment=TA_LEFT)
        identity = [Paragraph(f"<b>{escape(name)}</b>", photo_title)]
        if target_role:
            identity.append(Paragraph(f"求职意向：{escape(target_role)}", photo_role))
        identity.append(Paragraph(escape(contact), photo_contact))
        portrait = PdfImage(BytesIO(photo), width=20 * mm, height=24.5 * mm)
        header = Table([[identity, portrait]], colWidths=[148 * mm, 28 * mm], hAlign="LEFT")
        header.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (1, 0), (1, 0), "RIGHT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ]))
        story = [header, Spacer(1, 3)]
    else:
        story = identity

    for kind, text in _export_lines(markdown, contact):
        if kind == "heading":
            story.append(Paragraph(f"<b>{escape(text)}</b>", heading_style))
            story.append(HRFlowable(width="100%", thickness=.55, color=HexColor(f"#{RULE}"), spaceBefore=0, spaceAfter=3))
        elif kind == "subheading":
            story.append(Paragraph(f"<b>{escape(text)}</b>", subheading_style))
        elif kind == "bullet":
            story.append(Paragraph(_pdf_markup(text), bullet_style, bulletText="•"))
        else:
            story.append(Paragraph(_pdf_markup(text), base))
    document.build(story)
    return output.getvalue()
