from __future__ import annotations

import copy
import json
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

TEMPLATE = Path(
    r"C:\Users\Саян\OneDrive\Desktop\Лабораторные работы"
    r"\Шаблон лабораторных работ Жамбалов С.Ю.docx"
)
FIGURES = Path(__file__).resolve().parent / "figures"
TEXT_WIDTH_CM = 16.5

M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _set_cell_border(cell, sz=4):
    tcPr = cell._tc.get_or_add_tcPr()
    borders = OxmlElement("w:tcBorders")
    for edge in ("top", "left", "bottom", "right"):
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:val"), "single")
        element.set(qn("w:sz"), str(sz))
        element.set(qn("w:space"), "0")
        element.set(qn("w:color"), "000000")
        borders.append(element)
    tcPr.append(borders)


def _set_cell_margins(table, left=55, right=55, top=0, bottom=0):
    tblPr = table._tbl.tblPr
    mar = OxmlElement("w:tblCellMar")
    for edge, value in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:w"), str(value))
        element.set(qn("w:type"), "dxa")
        mar.append(element)
    tblPr.append(mar)


def _fixed_layout(table):
    tblPr = table._tbl.tblPr
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tblPr.append(layout)


class Builder:
    def __init__(self, doc: Document, pages: dict | None = None):
        self.doc = doc
        self.pages = pages or {}
        self.toc: list[tuple[int, str, str]] = []
        self.figures = 0
        self.tables = 0



    def _para(self, text="", style="Body Text"):
        paragraph = self.doc.add_paragraph(style=style)
        if text:
            paragraph.add_run(text)
        return paragraph

    def p(self, text, first_line=True, align=None, keep=False, size=None):
        paragraph = self._para(text)
        fmt = paragraph.paragraph_format
        fmt.first_line_indent = Cm(1.25) if first_line else Cm(0)
        fmt.space_before = Pt(0)
        fmt.space_after = Pt(0)
        if align is not None:
            fmt.alignment = align
        if keep:
            fmt.keep_with_next = True
        if size:
            for run in paragraph.runs:
                run.font.size = Pt(size)
        return paragraph

    def h1(self, text, toc=True, page_break=True):
        paragraph = self.doc.add_paragraph(style="Heading 1")
        run = paragraph.add_run(text)
        run.font.name = "Times New Roman"
        run.font.size = Pt(14)
        run.font.bold = True
        fmt = paragraph.paragraph_format
        fmt.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fmt.first_line_indent = Cm(0)
        fmt.space_before = Pt(0)
        fmt.space_after = Pt(0)
        fmt.keep_with_next = True
        if page_break:
            fmt.page_break_before = True
        if toc:
            self.toc.append((1, text, text))
        return paragraph

    def h2(self, text, toc=True):
        paragraph = self.doc.add_paragraph(style="Heading 2")
        run = paragraph.add_run(text)
        run.font.name = "Times New Roman"
        run.font.size = Pt(14)
        run.font.bold = True
        fmt = paragraph.paragraph_format
        fmt.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fmt.first_line_indent = Cm(0)
        fmt.space_before = Pt(0)
        fmt.space_after = Pt(0)
        fmt.keep_with_next = True
        if toc:
            self.toc.append((2, text, text))
        return paragraph

    def caption(self, text, spacing=None):
        paragraph = self._para(text)
        fmt = paragraph.paragraph_format
        fmt.first_line_indent = Cm(1.25)
        fmt.space_before = Pt(0)
        fmt.space_after = Pt(0)
        fmt.keep_with_next = True
        fmt.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        if spacing:
            fmt.line_spacing = spacing
        return paragraph

    def table(self, caption, headers, rows, widths, font=14, header_font=None,
              keep_together=False):
        self.caption(caption)
        self.tables += 1
        table = self.doc.add_table(rows=1, cols=len(headers))
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        _fixed_layout(table)
        _set_cell_margins(table, left=55, right=55)

        header = table.rows[0]
        for index, text in enumerate(headers):
            cell = header.cells[index]
            cell.text = ""
            paragraph = cell.paragraphs[0]
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.paragraph_format.first_line_indent = Cm(0)
            paragraph.paragraph_format.space_before = Pt(0)
            paragraph.paragraph_format.space_after = Pt(0)
            paragraph.paragraph_format.line_spacing = 1.0
            run = paragraph.add_run(str(text))
            run.font.bold = True
            run.font.size = Pt(header_font or font)
            run.font.name = "Times New Roman"
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            _set_cell_border(cell)

        trPr = header._tr.get_or_add_trPr()
        cant = OxmlElement("w:cantSplit")
        trPr.append(cant)
        keep = OxmlElement("w:tblHeader")
        trPr.append(keep)

        for row_values in rows:
            row = table.add_row()
            trPr = row._tr.get_or_add_trPr()
            trPr.append(OxmlElement("w:cantSplit"))
            for index, value in enumerate(row_values):
                cell = row.cells[index]
                cell.text = ""
                paragraph = cell.paragraphs[0]
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                paragraph.paragraph_format.first_line_indent = Cm(0)
                paragraph.paragraph_format.space_before = Pt(0)
                paragraph.paragraph_format.space_after = Pt(0)
                paragraph.paragraph_format.line_spacing = 1.0
                run = paragraph.add_run(str(value))
                run.font.size = Pt(font)
                run.font.name = "Times New Roman"
                cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
                _set_cell_border(cell)




        for row in table.rows[:2]:
            trPr = row._tr.get_or_add_trPr()
            trPr.append(OxmlElement("w:keepNext"))
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    paragraph.paragraph_format.keep_with_next = True

        if keep_together:

            for row in table.rows[:-1]:
                for cell in row.cells:
                    for paragraph in cell.paragraphs:
                        paragraph.paragraph_format.keep_with_next = True

        for index, width in enumerate(widths):
            table.columns[index].width = Cm(width)
            for cell in table.columns[index].cells:
                cell.width = Cm(width)

        self._spacer()
        return table

    def _spacer(self):
        paragraph = self.doc.add_paragraph(style="Body Text")
        fmt = paragraph.paragraph_format
        fmt.first_line_indent = Cm(0)
        fmt.space_before = Pt(0)
        fmt.space_after = Pt(0)
        fmt.line_spacing = 1.0
        for run in paragraph.runs:
            run.font.size = Pt(6)
        return paragraph

    def figure(self, name, caption, width=None, height=None):
        paragraph = self.doc.add_paragraph(style="Body Text")
        fmt = paragraph.paragraph_format
        fmt.first_line_indent = Cm(0)
        fmt.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fmt.space_before = Pt(6)
        fmt.space_after = Pt(0)
        fmt.keep_with_next = True
        run = paragraph.add_run()
        run.add_picture(str(FIGURES / name), width=width, height=height)
        self.figures += 1

        cap = self.doc.add_paragraph(style="Body Text")
        cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        cfmt = cap.paragraph_format
        cfmt.first_line_indent = Cm(0)
        cfmt.space_before = Pt(0)
        cfmt.space_after = Pt(6)
        cap.add_run(caption)

    def listing(self, text, size=10):
        lines = text.split("\n")
        char = 0.6 * size * 0.03528
        for index, line in enumerate(lines):
            stripped = line.lstrip(" ")
            spaces = len(line) - len(stripped)
            paragraph = self.doc.add_paragraph(style="Body Text")
            fmt = paragraph.paragraph_format
            fmt.first_line_indent = Cm(0)
            fmt.left_indent = Cm(0.5 + spaces * char)
            fmt.line_spacing = 1.0
            fmt.space_before = Pt(0)
            fmt.space_after = Pt(0)
            fmt.alignment = WD_ALIGN_PARAGRAPH.LEFT
            if index < len(lines) - 1:
                fmt.keep_with_next = True
            run = paragraph.add_run(stripped)
            run.font.name = "Courier New"
            run.font.size = Pt(size)
            rPr = run._element.get_or_add_rPr()
            fonts = OxmlElement("w:rFonts")
            fonts.set(qn("w:ascii"), "Courier New")
            fonts.set(qn("w:hAnsi"), "Courier New")
            fonts.set(qn("w:cs"), "Courier New")
            rPr.append(fonts)
        return paragraph

    def formula(self, math_xml, number):
        paragraph = self.doc.add_paragraph(style="Body Text")
        fmt = paragraph.paragraph_format
        fmt.first_line_indent = Cm(0)
        fmt.alignment = WD_ALIGN_PARAGRAPH.LEFT
        fmt.space_before = Pt(6)
        fmt.space_after = Pt(6)
        tabs = fmt.tab_stops
        tabs.add_tab_stop(Cm(TEXT_WIDTH_CM / 2), WD_TAB_ALIGNMENT.CENTER)
        tabs.add_tab_stop(Cm(TEXT_WIDTH_CM), WD_TAB_ALIGNMENT.RIGHT)
        run = paragraph.add_run()
        run._element.append(OxmlElement("w:tab"))
        math = parse_xml(math_xml)
        paragraph._p.append(math)
        tail = paragraph.add_run()
        tail._element.append(OxmlElement("w:tab"))
        tail.add_text(number)
        return paragraph




def mr(text, plain=False):
    style = '<m:rPr><m:sty m:val="p"/></m:rPr>' if plain else ""
    return (
        f'<m:r>{style}<w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/>'
        f'<w:sz w:val="28"/><w:szCs w:val="28"/></w:rPr>'
        f'<m:t xml:space="preserve">{text}</m:t></m:r>'
    )


def msub(base, sub):
    return f"<m:sSub><m:e>{base}</m:e><m:sub>{sub}</m:sub></m:sSub>"


def msup(base, sup):
    return f"<m:sSup><m:e>{base}</m:e><m:sup>{sup}</m:sup></m:sSup>"


def mfrac(num, den):
    return f"<m:f><m:num>{num}</m:num><m:den>{den}</m:den></m:f>"


def msum(sub, sup, body):
    return (
        '<m:nary><m:naryPr><m:chr m:val="∑"/><m:limLoc m:val="undOvr"/>'
        '<m:subHide m:val="0"/><m:supHide m:val="0"/></m:naryPr>'
        f"<m:sub>{sub}</m:sub><m:sup>{sup}</m:sup><m:e>{body}</m:e></m:nary>"
    )


def omath(body):
    return (
        f'<m:oMath xmlns:m="{M_NS}" xmlns:w="{W_NS}">' + body + "</m:oMath>"
    )


def md(body, beg="(", end=")"):
    return (
        '<m:d><m:dPr><m:begChr m:val="%s"/><m:endChr m:val="%s"/>'
        "</m:dPr><m:e>%s</m:e></m:d>" % (beg, end, body)
    )


def formula_signature():
    body = (
        mr("S = ", plain=True)
        + mr("MD5", plain=True)
        + md(
            mr("JSON", plain=True)
            + md(mr("M, P, Q, B, T, N", plain=True), "[", "]")
            + mr(" + ", plain=True)
            + mr("K")
        )
    )
    return omath(body)


def formula_bound():
    body = (
        mr("D = ")
        + msum(mr("i=1"), mr("n"), msub(mr("min", plain=True), mr("j")) + msub(mr("c"), mr("ij")))
        + mr(" + ")
        + msum(mr("j=1"), mr("n"), msub(mr("min", plain=True), mr("i")) + msub(mr("c"), mr("ij")))
    )
    return omath(body)


def formula_penalty():
    body = (
        msub(mr("h"), mr("ij"))
        + mr(" = ")
        + msub(mr("min", plain=True), mr("k≠j"))
        + msub(mr("c"), mr("ik"))
        + mr(" + ")
        + msub(mr("min", plain=True), mr("k≠i"))
        + msub(mr("c"), mr("kj"))
    )
    return omath(body)


def formula_child():
    body = mr("d′ = d + ") + msub(mr("h"), mr("ij"))
    return omath(body)


def formula_complexity():
    body = (
        mr("T")
        + md(mr("n"))
        + mr(" = O")
        + md(mr("n! · ") + msup(mr("n"), mr("2")))
    )
    return omath(body)




def title_page(builder: Builder):
    doc = builder.doc

    def center(text, bold=False):
        paragraph = doc.add_paragraph(style="Body Text")
        fmt = paragraph.paragraph_format
        fmt.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fmt.first_line_indent = Cm(0)
        fmt.left_indent = Cm(0)
        fmt.space_before = Pt(0)
        fmt.space_after = Pt(0)
        fmt.line_spacing = 1.5
        run = paragraph.add_run(text)
        run.font.size = Pt(14)
        run.font.bold = bold
        run.font.name = "Times New Roman"
        return paragraph

    center("Министерство науки и высшего образования Российской Федерации")
    center("Федеральное государственное автономное образовательное учреждение")
    center("высшего образования")
    center("")
    center("ТОМСКИЙ ГОСУДАРСТВЕННЫЙ УНИВЕРСИТЕТ СИСТЕМ")
    center("УПРАВЛЕНИЯ И РАДИОЭЛЕКТРОНИКИ (ТУСУР)")
    center("Кафедра безопасности информационных систем (БИС)")
    center("")

    center("РАЗРАБОТКА КЛИЕНТ-СЕРВЕРНОГО ПРИЛОЖЕНИЯ", bold=True)
    center("«РЕШЕНИЕ ЗАДАЧИ КОММИВОЯЖЁРА", bold=True)
    center("МЕТОДОМ ВЕТВЕЙ И ГРАНИЦ»", bold=True)
    center("НА ЯЗЫКЕ PYTHON С ИСПОЛЬЗОВАНИЕМ REST API", bold=True)
    center("Курсовая работа по дисциплине «Основы программирования»")
    center("Пояснительная записка")
    center("")

    def right(text, bold=False):
        paragraph = doc.add_paragraph(style="Body Text")
        fmt = paragraph.paragraph_format
        fmt.alignment = WD_ALIGN_PARAGRAPH.LEFT
        fmt.first_line_indent = Cm(0)
        fmt.left_indent = Cm(9.78)
        fmt.space_before = Pt(0)
        fmt.space_after = Pt(0)
        fmt.line_spacing = 1.5
        run = paragraph.add_run(text)
        run.font.size = Pt(14)
        run.font.bold = bold
        run.font.name = "Times New Roman"
        return paragraph

    right("Студент гр. 745-1")
    right("_________ С.Ю. Жамбалов")
    right("«___» _________2027 г.")
    right("")
    right("Руководитель")
    right("Доцент каф. БИС, канд. техн.н.")
    right("_______ _______С.С. Харченко")
    right("оценка «___» _________2027 г.")
