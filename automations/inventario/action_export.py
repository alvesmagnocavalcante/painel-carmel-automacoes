"""Create new Excel/PDF downloads from saved action plans; never edit templates."""

import re
import unicodedata
from datetime import date
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.workbook.properties import CalcProperties
from openpyxl.worksheet.datavalidation import DataValidation

from automations.inventario.action_plan import STATUSES, parse_date
from automations.inventario.export import (
    HEADER_FILL,
    _safe_text,
    apply_column_widths,
    style_header_cells,
    workbook_bytes,
)

LOGO = Path(__file__).resolve().parents[2] / "portal" / "assets" / "carmel-logo.png"
HEADERS = ("Hotel", "Data do inventário", "O quê?", "Como?", "Responsável", "Início",
           "Término", "Novo prazo", "Data realizada", "% concluído", "% planejado", "Status", "Observações",
           "Respostas da auditoria")
COLUMN_WIDTHS = {
    "A": 24, "B": 19, "C": 65, "D": 60, "E": 25, "F": 16, "G": 16, "H": 16,
    "I": 18, "J": 17, "K": 17, "L": 20, "M": 55, "N": 80, "O": 22, "P": 18,
}


def _answers_text(details) -> str:
    return "\n".join(f"{label}: {value}" for label, value in details)


def _actions_with_unique_answers(actions):
    """Include shared audit answers only on the first exported action."""
    seen_audits = set()
    for action in actions:
        audit_id = action.parent_id or action.id
        details = action.details if audit_id not in seen_audits else ()
        seen_audits.add(audit_id)
        yield action, details


def slugify(value: str) -> str:
    plain = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-") or "hotel"


def export_actions_excel(actions, subtitle: str = "") -> bytes:
    if not actions:
        raise ValueError("Não existem ações na seleção para exportar.")
    book = Workbook()
    try:
        sheet = book.active
        sheet.title = "Plano de Ação"
        book.calculation = CalcProperties(fullCalcOnLoad=True)
        sheet.merge_cells("A1:N1")
        sheet["A1"] = "CARMEL HOTÉIS | PLANO DE AÇÃO - INVENTÁRIO"
        sheet["A1"].font = Font(name="Calibri", size=19, bold=True, color="FFFFFF")
        sheet["A1"].fill = HEADER_FILL
        sheet.row_dimensions[1].height = 36
        sheet.merge_cells("A2:N2")
        sheet["A2"] = ("Pontos de melhoria da API e preenchimento manual salvo no painel."
                       + (f" {_safe_text(subtitle)}" if subtitle else ""))
        sheet["O1"], sheet["P1"] = "Data de referência", "=TODAY()"
        sheet["P1"].number_format = "dd/mm/yyyy"
        last = 8 + len(actions)
        for index, status in enumerate(STATUSES, 1):
            sheet.cell(4, index, status)
            sheet.cell(5, index, f'=COUNTIF($L$9:$L${last},{sheet.cell(4,index).coordinate})')
            sheet.cell(4, index).font = Font(bold=True, color="4C3427")
            sheet.cell(5, index).font = Font(size=18, bold=True, color="4C3427")
        for index, label in enumerate(HEADERS, 1):
            sheet.cell(8, index, label)
        style_header_cells(sheet[8][:len(HEADERS)], alignment=Alignment(wrap_text=True, vertical="center"))
        sheet.row_dimensions[8].height = 30
        for row, (action, details) in enumerate(_actions_with_unique_answers(actions), 9):
            manual = action.manual.validate()
            try:
                inventory_date = parse_date(action.inventory_date) or action.inventory_date
            except ValueError:
                inventory_date = _safe_text(action.inventory_date)
            values = (action.hotel, inventory_date, action.improvement, manual.how, manual.responsible,
                      parse_date(manual.start), parse_date(manual.due), parse_date(manual.revised),
                      parse_date(manual.completed), manual.progress / 100, None, None, manual.notes,
                      _answers_text(details))
            for column, value in enumerate(values, 1):
                if isinstance(value, str):
                    if len(value) > 32767:
                        raise ValueError("Uma ação ultrapassa o limite de texto de uma célula Excel.")
                    value = _safe_text(value)
                cell = sheet.cell(row, column, value)
                cell.font = Font(name="Calibri", size=11, color="151311")
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                cell.fill = PatternFill("solid", fgColor="EFEBE4" if row % 2 else "FFFFFF")
            sheet.cell(row, 11, f'=IF(OR(F{row}="",G{row}=""),"",IF(G{row}<=F{row},IF($P$1>=G{row},1,0),MAX(0,MIN(1,($P$1-F{row})/(G{row}-F{row})))))')
            deadline = f'IF(H{row}<>"",H{row},G{row})'
            sheet.cell(row, 12, f'=IF(OR(I{row}<>"",J{row}>=1),"Concluída",IF(AND({deadline}<>"",{deadline}<$P$1),"Atrasada",IF(H{row}<>"","Replanejada",IF(OR(F{row}<>"",J{row}>0),"Em andamento","Não iniciada"))))')
            for column in (2, 6, 7, 8, 9):
                sheet.cell(row, column).number_format = "dd/mm/yyyy"
            for column in (10, 11):
                sheet.cell(row, column).number_format = "0%"
            longest = max(len(action.improvement), len(manual.how), len(manual.notes))
            lines = max(longest // 65 + 2, sum(len(line) // 80 + 1 for line in values[13].split("\n")) + 1)
            sheet.row_dimensions[row].height = min(409, max(54, lines * 15))
        progress = DataValidation(type="decimal", operator="between", formula1=0, formula2=1)
        progress.error = "Preencha um percentual entre 0% e 100%."
        progress.showErrorMessage = True
        sheet.add_data_validation(progress)
        progress.add(f"J9:J{last}")
        for status, color in (("Concluída", "D8EBDD"), ("Atrasada", "F6DDDA"), ("Replanejada", "FFF0CA")):
            sheet.conditional_formatting.add(f"L9:L{last}", FormulaRule(formula=[f'$L9="{status}"'], fill=PatternFill("solid", fgColor=color)))
        apply_column_widths(sheet, COLUMN_WIDTHS)
        sheet.freeze_panes = "C9"
        sheet.auto_filter.ref = f"A8:N{last}"
        sheet.sheet_view.showGridLines = False
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.paperSize = sheet.PAPERSIZE_A3
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.print_title_rows = "1:8"
        sheet.print_area = f"A1:N{last}"
        return workbook_bytes(book)
    finally:
        book.close()


def export_actions_pdf(actions, subtitle: str = "") -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer

    if not actions:
        raise ValueError("Não existem ações na seleção para exportar.")
    font_path = Path(__file__).resolve().parents[2] / "portal" / "assets" / "fonts" / "PlusJakartaSans.ttf"
    if "CarmelJakarta" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("CarmelJakarta", str(font_path)))
    ink = colors.HexColor("#31271F")
    muted = colors.HexColor("#6B625B")
    brown = colors.HexColor("#704C38")
    body = ParagraphStyle("PlanBody", fontName="CarmelJakarta", fontSize=9, leading=14,
                          textColor=ink, spaceAfter=2)
    title = ParagraphStyle("PlanTitle", parent=body, fontSize=19, leading=25,
                           textColor=brown, spaceAfter=5)
    meta = ParagraphStyle("PlanMeta", parent=body, fontSize=8, leading=12,
                          textColor=muted, spaceAfter=4)
    section = ParagraphStyle("PlanSection", parent=body, fontSize=13, leading=19,
                             textColor=brown, spaceBefore=14, spaceAfter=9, keepWithNext=True)
    item_heading = ParagraphStyle("PlanItem", parent=body, fontSize=10, leading=15,
                                  textColor=brown, spaceBefore=10, spaceAfter=3, keepWithNext=True)
    question = ParagraphStyle("PlanQuestion", parent=body, fontSize=9, leading=13,
                              textColor=brown, spaceBefore=3, spaceAfter=1, keepWithNext=True)

    def paragraph(value, style=body):
        return Paragraph(escape(str(value)).replace("\n", "<br/>"), style)

    output = BytesIO()
    story = []
    if LOGO.is_file():
        logo = Image(str(LOGO), width=38 * mm, height=16 * mm, kind="proportional")
        logo.hAlign = "LEFT"
        story.extend([logo, Spacer(1, 5 * mm)])
    story.extend([paragraph("Plano de ação | Inventário", title),
                  paragraph(f"{len(actions)} ações • Emitido em {date.today():%d/%m/%Y}", meta)])
    if subtitle:
        story.append(paragraph(subtitle, meta))
    story.append(paragraph("Ações", section))

    groups = {}
    for action in actions:
        groups.setdefault(action.parent_id or action.id, []).append(action)
    number = 0
    for group in groups.values():
        first = group[0]
        story.append(paragraph(f"{first.hotel} • Inventário: {first.inventory_date}", item_heading))
        for action in group:
            number += 1
            manual = action.manual.validate()
            story.append(paragraph(f"{number:02d} | {action.improvement or 'Sem ponto de melhoria informado'}", item_heading))
            story.append(paragraph(f"{manual.progress}% concluído • {manual.status()}", meta))
            fields = (("Como", manual.how), ("Responsável", manual.responsible),
                      ("Início", manual.start), ("Término", manual.due),
                      ("Novo prazo", manual.revised), ("Realizado", manual.completed),
                      ("Observações", manual.notes))
            filled = [(label, value) for label, value in fields if value]
            if filled:
                for label, value in filled:
                    story.extend([paragraph(label, question), paragraph(value)])
            else:
                story.append(paragraph("Plano ainda não preenchido.", meta))

    audit_answers = []
    for group in groups.values():
        item_labels = {action.source_label for action in group if action.source_label}
        answers = [(label, value) for label, value in group[0].details if label not in item_labels]
        if answers:
            audit_answers.append((group[0], answers))
    if audit_answers:
        story.extend([PageBreak(), paragraph("Respostas da auditoria", section)])
        for audit, answers in audit_answers:
            story.append(paragraph(f"{audit.hotel} • Inventário: {audit.inventory_date}", item_heading))
            for label, value in answers:
                story.extend([paragraph(label, question), paragraph(value)])

    def page_footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("CarmelJakarta", 8)
        canvas.setFillColor(muted)
        canvas.drawString(18 * mm, 12 * mm, "Carmel Hotéis | Plano de ação de inventário")
        canvas.drawRightString(192 * mm, 12 * mm, f"Página {doc.page}")
        canvas.restoreState()

    document = SimpleDocTemplate(output, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=18 * mm, bottomMargin=22 * mm, title="Plano de ação - Inventário", author="Carmel Hotéis")
    document.build(story, onFirstPage=page_footer, onLaterPages=page_footer)
    return output.getvalue()
