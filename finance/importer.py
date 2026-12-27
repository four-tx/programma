"""Загрузка платежей из файлов CSV и XLSX с проверкой каждой строки."""
import csv
import io
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from openpyxl import load_workbook

from .models import Article, BankAccount, Counterparty, ImportBatch, Payment

COLUMNS = ['Дата', 'Счёт', 'Статья', 'Контрагент', 'Сумма', 'Комментарий', 'Статус']
REQUIRED = ['Дата', 'Счёт', 'Статья', 'Сумма']
DATE_FORMATS = ('%d.%m.%Y', '%Y-%m-%d', '%d.%m.%y')
MAX_ERRORS = 50


class ImportFileError(Exception):
    """Файл нельзя разобрать: неверный формат или отсутствуют обязательные столбцы."""


def read_rows(uploaded):
    """Возвращает список словарей {название столбца: значение} из CSV или XLSX."""
    name = uploaded.name.lower()
    raw = uploaded.read()
    if name.endswith('.xlsx'):
        sheet = load_workbook(io.BytesIO(raw), read_only=True, data_only=True).active
        table = [list(r) for r in sheet.iter_rows(values_only=True)]
    elif name.endswith('.csv'):
        text = raw.decode('utf-8-sig', errors='replace')
        delimiter = ';' if text.splitlines()[0].count(';') >= text.splitlines()[0].count(',') else ','
        table = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    else:
        raise ImportFileError('Допустимы файлы форматов CSV и XLSX.')
    if not table:
        raise ImportFileError('Файл пуст.')
    header = [str(h).strip() if h is not None else '' for h in table[0]]
    missing = [c for c in REQUIRED if c not in header]
    if missing:
        raise ImportFileError('В файле нет обязательных столбцов: ' + ', '.join(missing) + '.')
    return [dict(zip(header, row)) for row in table[1:] if any(cell not in (None, '') for cell in row)]


def parse_date(value):
    """Преобразует значение ячейки в дату."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(str(value).strip(), fmt).date()
        except ValueError:
            continue
    raise ValueError(f'не удалось разобрать дату «{value}»')


def parse_amount(value):
    """Преобразует значение ячейки в положительную сумму."""
    text = str(value).replace('\xa0', '').replace(' ', '').replace(',', '.')
    try:
        amount = Decimal(text)
    except InvalidOperation:
        raise ValueError(f'сумма «{value}» не является числом')
    if amount <= 0:
        raise ValueError('сумма должна быть больше нуля; направление определяет статья')
    return amount.quantize(Decimal('0.01'))


def import_payments(uploaded, user):
    """Разбирает файл, сохраняет корректные строки и возвращает запись о загрузке."""
    rows = read_rows(uploaded)
    uploaded.seek(0)
    batch = ImportBatch.objects.create(user=user, file=uploaded)
    accounts = {a.name.lower(): a for a in BankAccount.objects.all()}
    articles = {}
    for a in Article.objects.all():
        articles.setdefault(a.name.lower(), a)
    payments, errors = [], []
    for number, row in enumerate(rows, start=2):
        try:
            account = accounts.get(str(row['Счёт']).strip().lower())
            article = articles.get(str(row['Статья']).strip().lower())
            if account is None:
                raise ValueError(f'счёт «{row["Счёт"]}» не найден')
            if article is None:
                raise ValueError(f'статья «{row["Статья"]}» не найдена')
            name = str(row.get('Контрагент') or '').strip()
            counterparty = Counterparty.objects.get_or_create(name=name)[0] if name else None
            status = Payment.PLAN if str(row.get('Статус') or '').strip().lower() == 'план' else Payment.FACT
            payments.append(Payment(date=parse_date(row['Дата']), account=account, article=article,
                                    counterparty=counterparty, amount=parse_amount(row['Сумма']),
                                    status=status, comment=str(row.get('Комментарий') or '')[:255],
                                    created_by=user, batch=batch))
        except ValueError as exc:
            if len(errors) < MAX_ERRORS:
                errors.append(f'Строка {number}: {exc}')
            else:
                errors.append('')
    Payment.objects.bulk_create(payments)
    batch.rows_ok, batch.rows_error = len(payments), len(errors)
    batch.errors = '\n'.join(e for e in errors if e)
    batch.save(update_fields=['rows_ok', 'rows_error', 'errors'])
    return batch
