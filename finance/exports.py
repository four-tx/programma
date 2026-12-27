"""Формирование выгрузок отчётов в форматах XLSX и DOCX."""
import io

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

BOLD = Font(bold=True)
HEAD_FILL = PatternFill('solid', fgColor='D9E6EA')
MONEY_FORMAT = '#,##0;[Red]-#,##0'


def _autosize(sheet, first_width=44):
    """Задаёт ширину столбцов листа."""
    sheet.column_dimensions['A'].width = first_width
    for index in range(2, sheet.max_column + 1):
        sheet.column_dimensions[get_column_letter(index)].width = 15


def _to_bytes(workbook):
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def odds_xlsx(odds, title):
    """Выгрузка ОДДС в Excel: статьи в строках, месяцы в столбцах."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'ОДДС'
    ws.append([title])
    ws['A1'].font = Font(bold=True, size=13)
    ws.append(['Показатель'] + odds['labels'] + ['Итого'])
    for cell in ws[2]:
        cell.font, cell.fill = BOLD, HEAD_FILL
    ws.append(['Остаток на начало'] + [float(v) for v in odds['opening']] + [float(odds['opening'][0])])
    for section in odds['sections']:
        ws.append([section['activity'].name])
        ws.cell(ws.max_row, 1).font = BOLD
        for block in section['blocks']:
            for row in block['rows']:
                ws.append(['    ' + block['title'][:-1].lower() + ': ' + row['article'].name]
                          + [float(v) for v in row['values']] + [float(row['total'])])
        ws.append(['Чистый поток: ' + section['activity'].name.lower()]
                  + [float(v) for v in section['net']] + [float(section['net_total'])])
        ws.cell(ws.max_row, 1).font = BOLD
    ws.append(['Чистый денежный поток'] + [float(v) for v in odds['net']] + [float(odds['net_total'])])
    ws.append(['Остаток на конец'] + [float(v) for v in odds['closing']] + [float(odds['closing'][-1])])
    for row in ws.iter_rows(min_row=3):
        for cell in row[1:]:
            cell.number_format = MONEY_FORMAT
    for r in (ws.max_row - 1, ws.max_row):
        for cell in ws[r]:
            cell.font = BOLD
    _autosize(ws, 58)
    ws.freeze_panes = 'B3'
    return _to_bytes(wb)


def odds_docx(odds, title, author):
    """Выгрузка ОДДС в Word: сводная таблица по видам деятельности и месяцам."""
    doc = Document()
    doc.styles['Normal'].font.name = 'Times New Roman'
    doc.styles['Normal'].font.size = Pt(11)
    head = doc.add_paragraph(title)
    head.alignment = WD_ALIGN_PARAGRAPH.CENTER
    head.runs[0].bold = True
    doc.add_paragraph('Суммы указаны в рублях. Источник: данные системы «Денежный поток».')
    table = doc.add_table(rows=1, cols=len(odds['labels']) + 2)
    table.style = 'Table Grid'
    for cell, text in zip(table.rows[0].cells, ['Показатель'] + odds['labels'] + ['Итого']):
        cell.text = text
        cell.paragraphs[0].runs[0].bold = True

    def add_row(name, values, total, bold=False):
        cells = table.add_row().cells
        cells[0].text = name
        for cell, value in zip(cells[1:], list(values) + [total]):
            cell.text = f'{value:,.0f}'.replace(',', '\u00a0')
            cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
        if bold:
            for cell in cells:
                cell.paragraphs[0].runs[0].bold = True

    add_row('Остаток на начало', odds['opening'], odds['opening'][0], True)
    for section in odds['sections']:
        add_row('Чистый поток: ' + section['activity'].name.lower(), section['net'], section['net_total'])
    add_row('Чистый денежный поток', odds['net'], odds['net_total'], True)
    add_row('Остаток на конец', odds['closing'], odds['closing'][-1], True)
    doc.add_paragraph()
    doc.add_paragraph(f'Подготовлено в учебном приложении. Автор: {author}.')
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def plan_fact_xlsx(report, title):
    """Выгрузка сопоставления плана и факта в Excel."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'План-факт'
    ws.append([title])
    ws['A1'].font = Font(bold=True, size=13)
    ws.append(['Статья', 'План', 'Факт', 'Отклонение', 'Отклонение, %'])
    for cell in ws[2]:
        cell.font, cell.fill = BOLD, HEAD_FILL
    for section in report['sections']:
        ws.append([section['activity'].name])
        ws.cell(ws.max_row, 1).font = BOLD
        for row in section['rows']:
            ws.append([row['article'].name, float(row['plan']), float(row['fact']), float(row['deviation']),
                       None if row['percent'] is None else round(float(row['percent']), 1)])
        ws.append(['Чистый поток', float(section['plan']), float(section['fact']), float(section['deviation'])])
        ws.cell(ws.max_row, 1).font = BOLD
    ws.append(['Итого по предприятию', float(report['net_plan']), float(report['net_fact']),
               float(report['net_deviation'])])
    ws.cell(ws.max_row, 1).font = BOLD
    for row in ws.iter_rows(min_row=3):
        for cell in row[1:4]:
            cell.number_format = MONEY_FORMAT
        row[0].alignment = Alignment(indent=0)
    _autosize(ws, 52)
    return _to_bytes(wb)


def payments_xlsx(queryset):
    """Выгрузка списка платежей в Excel в формате, пригодном для повторной загрузки."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'Платежи'
    ws.append(['Дата', 'Счёт', 'Статья', 'Контрагент', 'Сумма', 'Комментарий', 'Статус'])
    for cell in ws[1]:
        cell.font, cell.fill = BOLD, HEAD_FILL
    for p in queryset.select_related('account', 'article', 'counterparty'):
        ws.append([p.date, p.account.name, p.article.name, p.counterparty.name if p.counterparty else '',
                   float(p.amount), p.comment, p.get_status_display().lower()])
    for row in ws.iter_rows(min_row=2, max_col=1):
        row[0].number_format = 'DD.MM.YYYY'
    for row in ws.iter_rows(min_row=2, min_col=5, max_col=5):
        row[0].number_format = '#,##0.00'
    _autosize(ws, 12)
    for letter, width in zip('BCDFG', (26, 40, 34, 40, 10)):
        ws.column_dimensions[letter].width = width
    return _to_bytes(wb)


def import_template_xlsx():
    """Пустой шаблон файла для загрузки платежей с примером заполнения."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'Платежи'
    ws.append(['Дата', 'Счёт', 'Статья', 'Контрагент', 'Сумма', 'Комментарий', 'Статус'])
    ws.append(['15.11.2025', 'Расчётные счета', 'Платежи поставщикам и подрядчикам', 'ООО «Пример-Поставщик»', 150000,
               'Оплата по счёту 123', 'факт'])
    for cell in ws[1]:
        cell.font, cell.fill = BOLD, HEAD_FILL
    for letter, width in zip('ABCDEFG', (12, 24, 36, 32, 14, 32, 10)):
        ws.column_dimensions[letter].width = width
    return _to_bytes(wb)
