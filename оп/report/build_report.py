from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.shared import Cm, Pt

from docx_helpers import Builder, TEMPLATE
import content0
import content1
import content2
import content3
import content4

HERE = Path(__file__).resolve().parent
PAGES_FILE = HERE / "pages.json"
OUT_DIR = HERE.parent.parent
SOFFICE = r"C:\Program Files\LibreOffice\program\soffice.exe"

TOC_ENTRIES = [
    (1, "Введение"),
    (1, "1 ОБЗОР ТЕМЫ"),
    (2, "1.1 Постановка задачи коммивояжёра"),
    (2, "1.2 Методы решения задачи коммивояжёра"),
    (2, "1.3 Метод ветвей и границ"),
    (2, "1.4 Обзор существующих программных решений"),
    (2, "1.5 Постановка задачи на разработку"),
    (1, "2 ПРОЕКТИРОВАНИЕ РАЗРАБАТЫВАЕМОГО ПРИЛОЖЕНИЯ"),
    (2, "2.1 Архитектура приложения"),
    (2, "2.2 Обоснование выбора технологий"),
    (2, "2.3 Модель данных"),
    (2, "2.4 Проектирование программного интерфейса"),
    (2, "2.5 Аутентификация и подпись запросов"),
    (2, "2.6 Проектирование алгоритма решения"),
    (2, "2.7 Оценка вычислительной сложности"),
    (1, "3 РЕАЛИЗАЦИЯ ПРИЛОЖЕНИЯ"),
    (2, "3.1 Структура проекта"),
    (2, "3.2 Серверная часть"),
    (2, "3.3 Основной функционал программы"),
    (2, "3.4 Работа с базой данных"),
    (2, "3.5 Реализация решателя"),
    (2, "3.6 Отчёт и визуализация маршрута"),
    (2, "3.7 Терминальный клиент"),
    (2, "3.8 Запуск и развёртывание"),
    (1, "4 ТЕСТИРОВАНИЕ ПРИЛОЖЕНИЯ"),
    (2, "4.1 Организация тестирования"),
    (2, "4.2 Модульные тесты"),
    (2, "4.3 Тест-план"),
    (2, "4.4 Тест-кейсы"),
    (2, "4.5 Чек-лист и исследовательское тестирование"),
    (2, "4.6 Найденные дефекты"),
    (2, "4.7 Результаты тестирования"),
    (1, "Заключение"),
    (1, "Список источников"),
]

SOURCES = 16
TABLES = 17
FIGURES = 20


def clear_body(doc: Document):
    body = doc.element.body
    for child in list(body):
        if child.tag.endswith("}sectPr"):
            continue
        body.remove(child)

    return doc


def fix_styles(doc: Document):
    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(14)
    normal.paragraph_format.line_spacing = 1.5

    body = doc.styles["Body Text"]
    body.font.name = "Times New Roman"
    body.font.size = Pt(14)
    body.paragraph_format.line_spacing = 1.5
    body.paragraph_format.space_before = Pt(0)
    body.paragraph_format.space_after = Pt(0)

    caption = doc.styles["Caption"]
    caption.font.name = "Times New Roman"
    caption.font.size = Pt(14)
    caption.font.italic = False
    caption.font.bold = False

    for name in ("Heading 1", "Heading 2"):
        style = doc.styles[name]
        style.font.name = "Times New Roman"
        style.font.size = Pt(14)
        style.font.bold = True

    section = doc.sections[0]
    for paragraph in section.footer.paragraphs:
        for run in paragraph.runs:
            run.font.name = "Times New Roman"
            run.font.size = Pt(14)
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER


def contents(builder: Builder):
    heading = builder.doc.add_paragraph(style="Body Text")
    fmt = heading.paragraph_format
    fmt.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fmt.first_line_indent = Cm(0)
    fmt.left_indent = Cm(0)
    fmt.space_before = Pt(0)
    fmt.space_after = Pt(0)
    fmt.page_break_before = True
    run = heading.add_run("Содержание")
    run.font.name = "Times New Roman"
    run.font.size = Pt(14)
    run.font.bold = True

    pages = builder.pages
    for level, text in TOC_ENTRIES:
        paragraph = builder.doc.add_paragraph(style="Body Text")
        fmt = paragraph.paragraph_format
        fmt.first_line_indent = Cm(0)
        fmt.left_indent = Cm(0.0 if level == 1 else 0.5)
        fmt.space_before = Pt(0)
        fmt.space_after = Pt(0)
        fmt.alignment = WD_ALIGN_PARAGRAPH.LEFT
        tabs = fmt.tab_stops
        tabs.add_tab_stop(Cm(16.5), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        run = paragraph.add_run(text)
        run.font.name = "Times New Roman"
        run.font.size = Pt(14)
        paragraph.add_run("\t")
        number = pages.get(text)
        tail = paragraph.add_run(str(number) if number else "00")
        tail.font.name = "Times New Roman"
        tail.font.size = Pt(14)


def build(pages: dict, out_path: Path):
    doc = Document(str(TEMPLATE))
    clear_body(doc)
    fix_styles(doc)
    builder = Builder(doc, pages)
    stats = {
        "pages": pages.get("_pages", 52),
        "sources": SOURCES,
        "tables": TABLES,
        "figures": FIGURES,
    }

    content1.front_matter(builder, stats)
    content0.assignment(builder)
    content0.approval(builder)
    content0.technical_assignment(builder)
    contents(builder)
    content1.introduction(builder)
    content1.chapter_one(builder)
    content2.chapter_two(builder)
    content3.chapter_three(builder)
    content4.chapter_four(builder)
    content4.conclusion(builder)
    content4.sources(builder)

    stats["figures"] = builder.figures
    stats["tables"] = builder.tables
    if builder.tables != TABLES or builder.figures != FIGURES:
        print("STATS MISMATCH", builder.tables, builder.figures)

    actual = [(level, text) for level, text, _ in builder.toc]
    expected = list(TOC_ENTRIES)
    if actual != expected:
        print("TOC MISMATCH")
        for index, (left, right) in enumerate(zip(actual, expected)):
            if left != right:
                print(index, left, "!=", right)
        print("actual tail", actual[len(expected):])
        print("expected tail", expected[len(actual):])

    doc.save(str(out_path))
    return stats


def convert(docx_path: Path, out_dir: Path):
    subprocess.run(
        [SOFFICE, "--headless", "--convert-to", "pdf", "--outdir",
         str(out_dir), str(docx_path)],
        check=True, capture_output=True,
    )


def main():
    pages = {}
    if PAGES_FILE.exists():
        pages = json.loads(PAGES_FILE.read_text(encoding="utf-8"))
    out_dir = OUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    docx_path = out_dir / "Курсовая_Жамбалов_745-1.docx"
    stats = build(pages, docx_path)
    convert(docx_path, out_dir)
    print("built", docx_path, stats)
    if len(sys.argv) > 1 and sys.argv[1] == "--no-pdf":
        pass


if __name__ == "__main__":
    main()
