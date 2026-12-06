import html
import re
from datetime import date
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt as DocPt, RGBColor as DocRGBColor
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_AUTO_SIZE, PP_ALIGN
from pptx.util import Inches, Pt


def _add_word_field(paragraph, instruction):
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    code = OxmlElement("w:instrText")
    code.set(qn("xml:space"), "preserve")
    code.text = instruction
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    text = OxmlElement("w:t")
    text.text = "1"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    for element in (begin, code, separate, text, end):
        run._r.append(element)


def _add_toc(document):
    paragraph = document.add_paragraph()
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    code = OxmlElement("w:instrText")
    code.set(qn("xml:space"), "preserve")
    code.text = 'TOC \\o "1-2" \\h \\z \\u'
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    placeholder = OxmlElement("w:t")
    placeholder.text = "Mundarijani Word’da yangilash uchun maydonni yangilang."
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    for element in (begin, code, separate, placeholder, end):
        run._r.append(element)


def _set_run_font(run, size=14, bold=None):
    run.font.name = "Times New Roman"
    run.font.size = DocPt(size)
    run.font.color.rgb = DocRGBColor(0, 0, 0)
    if bold is not None:
        run.bold = bold


def build_docx(topic, content, metadata, output_path):
    document = Document()
    section = document.sections[0]
    section.top_margin = Cm(2)
    section.bottom_margin = Cm(2)
    section.left_margin = Cm(3)
    section.right_margin = Cm(2)

    normal = document.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = DocPt(14)
    normal.paragraph_format.line_spacing = 1.5
    normal.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    for style_name in ("Heading 1", "Heading 2"):
        style = document.styles[style_name]
        style.font.name = "Times New Roman"
        style.font.size = DocPt(14)
        style.font.color.rgb = DocRGBColor(0, 0, 0)

    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_word_field(footer, "PAGE")

    title_lines = [
        ("O'ZBEKISTON RESPUBLIKASI OLIY TA'LIM, FAN VA INNOVATSIYALAR VAZIRLIGI", 12, True),
        (metadata.get("university") or "Universitet: ______________________________", 14, True),
        (metadata.get("faculty") or "Fakultet: ________________________________", 14, False),
        ("MUSTAQIL ISH", 22, True),
        (f"Fan: {metadata.get('subject') or '______________________________'}", 14, True),
        (f"Mavzu: {topic}", 16, True),
        (f"Talaba: {metadata.get('student') or '______________________________'}", 14, False),
        (f"O'qituvchi: {metadata.get('teacher') or '____________________________'}", 14, False),
        (f"Guruh: {metadata.get('group') or '______________________________'}", 14, False),
        (str(metadata.get("year") or "2026"), 14, True),
    ]
    for index, (text, size, bold) in enumerate(title_lines):
        paragraph = document.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER if index < 6 or index == 9 else WD_ALIGN_PARAGRAPH.RIGHT
        paragraph.paragraph_format.space_after = DocPt(18 if index in (2, 5, 8) else 7)
        _set_run_font(paragraph.add_run(text), size, bold)

    document.add_page_break()
    document.add_heading("MUNDARIJA", level=1)
    _add_toc(document)
    document.add_page_break()

    def add_section(title, paragraphs, heading_level=1):
        document.add_heading(title, level=heading_level)
        for text in paragraphs:
            paragraph = document.add_paragraph(str(text))
            paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            paragraph.paragraph_format.line_spacing = 1.5
            paragraph.paragraph_format.first_line_indent = Cm(1.25)
            for run in paragraph.runs:
                _set_run_font(run)

    add_section("KIRISH", content["introduction"], 1)
    for chapter_number, chapter in enumerate(content["chapters"], start=1):
        document.add_heading(f"{chapter_number}-BOB. {chapter['title']}", level=1)
        for section_number, subsection in enumerate(chapter["sections"], start=1):
            add_section(f"{chapter_number}.{section_number}. {subsection['heading']}", subsection["paragraphs"], 2)
    add_section("XULOSA", content["conclusion"], 1)
    document.add_heading("FOYDALANILGAN ADABIYOTLAR", level=1)
    for index, reference in enumerate(content["references"], start=1):
        paragraph = document.add_paragraph(f"{index}. {reference}")
        paragraph.paragraph_format.line_spacing = 1.5
        for run in paragraph.runs:
            _set_run_font(run)

    document.save(str(output_path))
    return docx_preview(topic, content, metadata)


def docx_preview(topic, content, metadata):
    parts = ['<div class="word-doc-paper">']
    parts.extend([
        f'<div class="word-header-center"><p><strong>{html.escape(metadata.get("university") or "Universitet: ______________________________")}</strong></p>',
        f'<p>{html.escape(metadata.get("faculty") or "Fakultet: ________________________________")}</p></div>',
        f'<h1 class="word-doc-main-title">MUSTAQIL ISH</h1><p><strong>Fan:</strong> {html.escape(metadata.get("subject") or "______________________________")}</p>',
        f'<p><strong>Mavzu:</strong> {html.escape(topic)}</p><p><strong>Talaba:</strong> {html.escape(metadata.get("student") or "______________________________")}</p>',
        f'<p><strong>O\'qituvchi:</strong> {html.escape(metadata.get("teacher") or "____________________________")}</p>',
        '<hr class="word-page-separator"><h2 class="word-section-title">MUNDARIJA</h2><ol>',
        '<li>KIRISH</li>',
    ])
    for index, chapter in enumerate(content["chapters"], start=1):
        parts.append(f'<li>{index}-BOB. {html.escape(chapter["title"])}<ul>')
        parts.extend(f'<li>{html.escape(item["heading"])}</li>' for item in chapter["sections"])
        parts.append("</ul></li>")
    parts.extend(['<li>XULOSA</li><li>FOYDALANILGAN ADABIYOTLAR</li></ol>'])
    parts.append(f'<h2 class="word-section-title">KIRISH</h2>{"".join(f"<p>{html.escape(text)}</p>" for text in content["introduction"])}')
    for index, chapter in enumerate(content["chapters"], start=1):
        parts.append(f'<h2 class="word-section-title">{index}-BOB. {html.escape(chapter["title"])}</h2>')
        for subsection in chapter["sections"]:
            parts.append(f'<h3>{html.escape(subsection["heading"])}</h3>')
            parts.extend(f'<p>{html.escape(text)}</p>' for text in subsection["paragraphs"])
    parts.append(f'<h2 class="word-section-title">XULOSA</h2>{"".join(f"<p>{html.escape(text)}</p>" for text in content["conclusion"])}')
    parts.append('<h2 class="word-section-title">FOYDALANILGAN ADABIYOTLAR</h2><ol>')
    parts.extend(f'<li>{html.escape(reference)}</li>' for reference in content["references"])
    parts.append("</ol></div>")
    return "".join(parts)


def build_pptx(topic, slides, output_path):
    presentation = Presentation()
    presentation.slide_width = Inches(13.333)
    presentation.slide_height = Inches(7.5)
    blank = presentation.slide_layouts[6]
    navy = RGBColor(20, 43, 61)
    teal = RGBColor(0, 137, 123)
    pale = RGBColor(243, 247, 245)
    ink = RGBColor(32, 49, 56)
    white = RGBColor(255, 255, 255)

    for slide_number, data in enumerate(slides, start=1):
        slide = presentation.slides.add_slide(blank)
        background = slide.background.fill
        background.solid()
        background.fore_color.rgb = navy if data["type"] in ("title", "thanks") else pale

        accent = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, Inches(0.18), presentation.slide_height)
        accent.fill.solid()
        accent.fill.fore_color.rgb = teal
        accent.line.fill.background()

        title = data["title"]
        is_cover = data["type"] in ("title", "thanks")
        title_box = slide.shapes.add_textbox(Inches(0.9), Inches(0.75 if is_cover else 0.55), Inches(11.6), Inches(1.4))
        title_frame = title_box.text_frame
        title_frame.clear()
        title_frame.word_wrap = True
        title_frame.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
        title_frame.vertical_anchor = 1
        title_paragraph = title_frame.paragraphs[0]
        title_paragraph.text = title
        title_paragraph.alignment = PP_ALIGN.CENTER if is_cover else PP_ALIGN.LEFT
        title_paragraph.font.name = "Aptos Display"
        title_paragraph.font.bold = True
        title_paragraph.font.size = Pt(min(34, max(22, 38 - len(title) // 5)))
        title_paragraph.font.color.rgb = white if is_cover else navy

        if data["type"] == "title":
            subtitle = slide.shapes.add_textbox(Inches(1.2), Inches(2.7), Inches(10.9), Inches(1.1))
            paragraph = subtitle.text_frame.paragraphs[0]
            paragraph.text = data["subtitle"]
            paragraph.alignment = PP_ALIGN.CENTER
            paragraph.font.name = "Aptos"
            paragraph.font.size = Pt(24)
            paragraph.font.color.rgb = RGBColor(170, 223, 215)
        elif data["type"] == "thanks":
            label = slide.shapes.add_textbox(Inches(1), Inches(3.1), Inches(11.3), Inches(0.8))
            paragraph = label.text_frame.paragraphs[0]
            paragraph.text = topic
            paragraph.alignment = PP_ALIGN.CENTER
            paragraph.font.size = Pt(20)
            paragraph.font.color.rgb = white
        else:
            content = slide.shapes.add_textbox(Inches(1.1), Inches(2.05), Inches(11.1), Inches(4.85))
            frame = content.text_frame
            frame.clear()
            frame.word_wrap = True
            frame.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
            frame.margin_left = Inches(0.15)
            frame.margin_right = Inches(0.15)
            font_size = 23 if len(data["items"]) <= 3 else 20
            if sum(len(item) for item in data["items"]) > 340:
                font_size = 17
            for index, item in enumerate(data["items"]):
                paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
                paragraph.text = f"• {item}"
                paragraph.level = 0
                paragraph.font.name = "Aptos"
                paragraph.font.size = Pt(font_size)
                paragraph.font.color.rgb = ink
                paragraph.space_after = Pt(18)
                paragraph.bullet = True

        notes = slide.notes_slide.notes_text_frame
        notes.text = data["speaker_notes"]
        page_label = slide.shapes.add_textbox(Inches(11.7), Inches(7.08), Inches(0.8), Inches(0.25))
        page_paragraph = page_label.text_frame.paragraphs[0]
        page_paragraph.text = str(slide_number)
        page_paragraph.alignment = PP_ALIGN.RIGHT
        page_paragraph.font.size = Pt(10)
        page_paragraph.font.color.rgb = white if is_cover else teal

    presentation.save(str(output_path))


def build_xlsx(topic, sheets, output_path):
    workbook = Workbook()
    workbook.remove(workbook.active)
    header_fill = PatternFill(fill_type="solid", fgColor="147D70")
    total_fill = PatternFill(fill_type="solid", fgColor="DDF3ED")
    safe_names = set()

    for index, sheet_data in enumerate(sheets, start=1):
        base_name = re.sub(r"[\[\]:*?/\\]", "", str(sheet_data.get("name") or f"Ma'lumot {index}"))[:31]
        name = base_name or f"Ma'lumot {index}"
        unique_name = name
        suffix = 2
        while unique_name.casefold() in safe_names:
            tail = f" {suffix}"
            unique_name = f"{name[:31 - len(tail)]}{tail}"
            suffix += 1
        safe_names.add(unique_name.casefold())
        worksheet = workbook.create_sheet(unique_name)
        columns = sheet_data["columns"]
        worksheet.append(columns)
        worksheet.freeze_panes = "A2"

        for cell in worksheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = header_fill
            cell.alignment = Alignment(vertical="center", wrap_text=True)

        for row in sheet_data["rows"]:
            normalized_row = []
            for value in row:
                if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                    try:
                        value = date.fromisoformat(value)
                    except ValueError:
                        pass
                if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
                    value = "'" + value
                normalized_row.append(value)
            worksheet.append(normalized_row)
        last_data_row = worksheet.max_row
        worksheet.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{max(last_data_row, 1)}"

        numeric_columns = [
            column_index for column_index in range(1, len(columns) + 1)
            if any(isinstance(row[column_index - 1], (int, float)) and not isinstance(row[column_index - 1], bool) for row in sheet_data["rows"])
        ]
        label_column = next((column for column in range(1, len(columns) + 1) if column not in numeric_columns), 1)
        if numeric_columns and last_data_row >= 2:
            total_row = last_data_row + 1
            average_row = total_row + 1
            worksheet.cell(total_row, label_column, "Jami")
            worksheet.cell(average_row, label_column, "O'rtacha")
            for column_index in numeric_columns:
                letter = get_column_letter(column_index)
                worksheet.cell(total_row, column_index, f"=SUM({letter}2:{letter}{last_data_row})")
                worksheet.cell(average_row, column_index, f"=AVERAGE({letter}2:{letter}{last_data_row})")
                heading = str(columns[column_index - 1]).lower()
                if any(term in heading for term in ("foiz", "percent", "rate", "%")):
                    number_format = "0.0%"
                elif any(term in heading for term in ("so'm", "so‘m", "uzs", "narx", "xarajat", "maosh", "pul", "summa", "cost", "price")):
                    number_format = '#,##0 "so\'m";[Red]-#,##0 "so\'m"'
                else:
                    number_format = "#,##0.00;[Red]-#,##0.00"
                for row_index in range(2, last_data_row + 1):
                    value = worksheet.cell(row_index, column_index).value
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        worksheet.cell(row_index, column_index).number_format = number_format
            for row_index in range(2, last_data_row + 1):
                for column_index in range(1, len(columns) + 1):
                    if isinstance(worksheet.cell(row_index, column_index).value, date):
                        worksheet.cell(row_index, column_index).number_format = "yyyy-mm-dd"
            for row_index in (total_row, average_row):
                for cell in worksheet[row_index]:
                    cell.font = Font(bold=True, color="16483F")
                    cell.fill = total_fill

        for column_index, column_cells in enumerate(worksheet.columns, start=1):
            width = max((len(str(cell.value or "")) for cell in column_cells), default=12)
            worksheet.column_dimensions[get_column_letter(column_index)].width = min(max(width + 2, 12), 42)

        if numeric_columns and len(numeric_columns) == 1 and last_data_row >= 2:
            chart = BarChart()
            chart.title = topic[:60]
            chart.y_axis.title = columns[numeric_columns[0] - 1]
            chart.add_data(Reference(worksheet, min_col=numeric_columns[0], min_row=1, max_row=last_data_row), titles_from_data=True)
            chart.set_categories(Reference(worksheet, min_col=label_column, min_row=2, max_row=last_data_row))
            chart.height = 8
            chart.width = 15
            worksheet.add_chart(chart, f"{get_column_letter(len(columns) + 2)}2")

    workbook.save(str(Path(output_path)))
