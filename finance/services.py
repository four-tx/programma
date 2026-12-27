"""Расчёты визуальной аналитики: отчёт о движении денежных средств (ОДДС),
сопоставление плана и факта, прогноз остатков и кассовых разрывов.

Все суммы хранятся в рублях. Поступления учитываются со знаком «плюс»,
платежи — со знаком «минус» только при расчёте чистого потока.
"""
import calendar
import json
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from datetime import date
from decimal import Decimal

from django.db.models import Case, DecimalField, F, Sum, When
from django.db.models.functions import TruncMonth

from .models import ActivityType, Article, BankAccount, Budget, Counterparty, ForecastScenario, Payment

ZERO = Decimal('0')
MONTH_NAMES = ['янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек']

SIGNED = Case(
    When(article__direction=Article.IN, then=F('amount')),
    default=-F('amount'),
    output_field=DecimalField(max_digits=16, decimal_places=2),
)


def month_start(d):
    """Первое число месяца для переданной даты."""
    return date(d.year, d.month, 1)


def add_months(d, n):
    """Сдвиг даты на n месяцев (результат — первое число месяца)."""
    index = d.year * 12 + (d.month - 1) + n
    return date(index // 12, index % 12 + 1, 1)


def month_range(start, end):
    """Список первых чисел месяцев от start до end включительно."""
    months, current, last = [], month_start(start), month_start(end)
    while current <= last:
        months.append(current)
        current = add_months(current, 1)
    return months


def month_label(d):
    """Подпись месяца для таблиц и графиков, например «ноя 2026»."""
    return f'{MONTH_NAMES[d.month - 1]} {d.year}'


def last_fact_month():
    """Месяц последнего фактического платежа или None, если данных нет."""
    last = Payment.objects.filter(status=Payment.FACT).order_by('-date').values_list('date', flat=True).first()
    return month_start(last) if last else None


def balance_before(day, account=None):
    """Остаток денежных средств на начало указанной даты (по фактическим платежам)."""
    accounts = BankAccount.objects.all()
    payments = Payment.objects.filter(status=Payment.FACT, date__lt=day)
    if account:
        accounts = accounts.filter(pk=account.pk)
        payments = payments.filter(account=account)
    opening = accounts.aggregate(s=Sum('opening_balance'))['s'] or ZERO
    movement = payments.aggregate(s=Sum(SIGNED))['s'] or ZERO
    return opening + movement


def monthly_by_article(start, end, status=Payment.FACT):
    """Суммы платежей по статьям и месяцам: {article_id: {month: сумма}}."""
    rows = (Payment.objects.filter(status=status, date__gte=month_start(start),
                                   date__lt=add_months(month_start(end), 1))
            .annotate(m=TruncMonth('date')).values('article_id', 'm').annotate(total=Sum('amount')))
    data = defaultdict(dict)
    for row in rows:
        data[row['article_id']][row['m']] = row['total']
    return data


def build_odds(start, end):
    """Формирует ОДДС за период: разделы по видам деятельности, итоги и остатки по месяцам."""
    months = month_range(start, end)
    data = monthly_by_article(start, end)
    sections = []
    net_total = [ZERO] * len(months)
    for activity in ActivityType.objects.all():
        blocks, activity_net = [], [ZERO] * len(months)
        for direction, title in ((Article.IN, 'Поступления'), (Article.OUT, 'Платежи')):
            rows, totals = [], [ZERO] * len(months)
            for article in activity.articles.filter(direction=direction):
                values = [data.get(article.pk, {}).get(m, ZERO) for m in months]
                if not any(values):
                    continue
                rows.append({'article': article, 'values': values, 'total': sum(values, ZERO)})
                totals = [t + v for t, v in zip(totals, values)]
            sign = 1 if direction == Article.IN else -1
            activity_net = [n + sign * t for n, t in zip(activity_net, totals)]
            blocks.append({'title': title, 'rows': rows, 'totals': totals, 'total': sum(totals, ZERO)})
        net_total = [a + b for a, b in zip(net_total, activity_net)]
        sections.append({'activity': activity, 'blocks': blocks, 'net': activity_net,
                         'net_total': sum(activity_net, ZERO)})
    opening, balance = [], balance_before(months[0])
    closing = []
    for value in net_total:
        opening.append(balance)
        balance += value
        closing.append(balance)
    return {'months': months, 'labels': [month_label(m) for m in months], 'sections': sections,
            'net': net_total, 'net_total': sum(net_total, ZERO), 'opening': opening, 'closing': closing}


def build_plan_fact(year, month_to):
    """Сравнение бюджета и факта по статьям с начала года по указанный месяц."""
    plan = {r['article_id']: r['total'] for r in
            Budget.objects.filter(year=year, month__lte=month_to).values('article_id').annotate(total=Sum('amount'))}
    fact = {r['article_id']: r['total'] for r in
            Payment.objects.filter(status=Payment.FACT, date__year=year, date__month__lte=month_to)
            .values('article_id').annotate(total=Sum('amount'))}
    sections, net_plan, net_fact = [], ZERO, ZERO
    for activity in ActivityType.objects.all():
        rows, sec_plan, sec_fact = [], ZERO, ZERO
        for article in activity.articles.all():
            p, f = plan.get(article.pk, ZERO), fact.get(article.pk, ZERO)
            if not p and not f:
                continue
            deviation = f - p
            percent = (deviation / p * 100) if p else None
            # Отклонение считается неблагоприятным: недобор поступлений или перерасход платежей.
            bad = deviation < 0 if article.direction == Article.IN else deviation > 0
            rows.append({'article': article, 'plan': p, 'fact': f, 'deviation': deviation,
                         'percent': percent, 'bad': bad})
            sec_plan += article.sign * p
            sec_fact += article.sign * f
        sections.append({'activity': activity, 'rows': rows, 'plan': sec_plan, 'fact': sec_fact,
                         'deviation': sec_fact - sec_plan})
        net_plan += sec_plan
        net_fact += sec_fact
    return {'sections': sections, 'net_plan': net_plan, 'net_fact': net_fact,
            'net_deviation': net_fact - net_plan}


def build_forecast(scenario, base_months=3):
    """Прогноз остатка денежных средств на горизонт сценария.

    Базовый уровень — среднемесячные поступления и платежи за последние base_months
    месяцев факта; к нему применяется процентное изменение сценария, затем добавляются
    запланированные платежи (статус «План»), внесённые в систему.
    """
    last = last_fact_month()
    if last is None:
        return None
    base_start = add_months(last, -(base_months - 1))
    base = monthly_by_article(base_start, last)
    base_in = base_out = ZERO
    for article_id, by_month in base.items():
        total = sum(by_month.values(), ZERO)
        if Article.objects.get(pk=article_id).direction == Article.IN:
            base_in += total
        else:
            base_out += total
    base_in, base_out = base_in / base_months, base_out / base_months
    months = [add_months(last, i) for i in range(1, scenario.horizon + 1)]
    planned = defaultdict(lambda: {'in': ZERO, 'out': ZERO})
    for p in Payment.objects.filter(status=Payment.PLAN, date__gte=months[0],
                                    date__lt=add_months(months[-1], 1)).select_related('article'):
        planned[month_start(p.date)][p.article.direction] += p.amount
    k_in = 1 + scenario.inflow_change / 100
    k_out = 1 + scenario.outflow_change / 100
    balance = balance_before(add_months(last, 1))
    rows, gaps = [], []
    for m in months:
        inflow = base_in * k_in + planned[m]['in']
        outflow = base_out * k_out + planned[m]['out']
        balance += inflow - outflow
        rows.append({'month': m, 'label': month_label(m), 'inflow': inflow, 'outflow': outflow,
                     'net': inflow - outflow, 'closing': balance})
        if balance < 0:
            gaps.append(rows[-1])
    return {'scenario': scenario, 'rows': rows, 'gaps': gaps, 'start_balance': balance_before(add_months(last, 1)),
            'min_balance': min(r['closing'] for r in rows), 'base_in': base_in, 'base_out': base_out,
            'last_month': last}


def dashboard_data(months_back=12):
    """Показатели и ряды для графиков главной страницы кабинета."""
    last = last_fact_month()
    if last is None:
        return None
    start = add_months(last, -(months_back - 1))
    months = month_range(start, last)
    inflow, outflow = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
    rows = (Payment.objects.filter(status=Payment.FACT, date__gte=start, date__lt=add_months(last, 1))
            .annotate(m=TruncMonth('date')).values('m', 'article__direction').annotate(total=Sum('amount')))
    for row in rows:
        target = inflow if row['article__direction'] == Article.IN else outflow
        target[row['m']] = row['total']
    net = [inflow[m] - outflow[m] for m in months]
    balance, closing = balance_before(months[0]), []
    for value in net:
        balance += value
        closing.append(balance)
    quarter_start = add_months(last, -2)
    return {
        'last': last, 'label': month_label(last), 'labels': [month_label(m) for m in months],
        'inflow': [inflow[m] for m in months], 'outflow': [outflow[m] for m in months],
        'net': net, 'closing': closing,
        'kpi': {'inflow': inflow[last], 'outflow': outflow[last], 'net': net[-1], 'balance': closing[-1],
                'inflow_prev': inflow[add_months(last, -1)], 'outflow_prev': outflow[add_months(last, -1)]},
        'structure': structure(quarter_start, last, Article.OUT, limit=7),
        'activity_net': activity_net(quarter_start, last),
        'top_customers': top_counterparties(quarter_start, last, Article.IN),
        'top_suppliers': top_counterparties(quarter_start, last, Article.OUT),
    }


def structure(start, end, direction, limit=7):
    """Структура платежей или поступлений по статьям за период; остаток сводится в «Прочее»."""
    rows = list(Payment.objects.filter(status=Payment.FACT, article__direction=direction,
                                       date__gte=month_start(start), date__lt=add_months(month_start(end), 1))
                .values('article__name').annotate(total=Sum('amount')).order_by('-total'))
    head, tail = rows[:limit], rows[limit:]
    result = [{'name': r['article__name'], 'total': r['total']} for r in head]
    if tail:
        result.append({'name': 'Прочее', 'total': sum((r['total'] for r in tail), ZERO)})
    return result


def activity_net(start, end):
    """Чистый денежный поток по видам деятельности за период."""
    rows = (Payment.objects.filter(status=Payment.FACT, date__gte=month_start(start),
                                   date__lt=add_months(month_start(end), 1))
            .values('article__activity__name', 'article__activity__order').annotate(total=Sum(SIGNED))
            .order_by('article__activity__order'))
    return [{'name': r['article__activity__name'], 'total': r['total']} for r in rows]


def top_counterparties(start, end, direction, limit=5):
    """Крупнейшие контрагенты по сумме операций за период."""
    rows = (Payment.objects.filter(status=Payment.FACT, article__direction=direction,
                                   counterparty__isnull=False, date__gte=month_start(start),
                                   date__lt=add_months(month_start(end), 1))
            .values('counterparty_id', 'counterparty__name').annotate(total=Sum('amount')).order_by('-total')[:limit])
    return [{'id': r['counterparty_id'], 'name': r['counterparty__name'], 'total': r['total']} for r in rows]


def counterparty_summary():
    """Сводка по контрагентам: число операций и оборот за всё время (для панели управления)."""
    return (Counterparty.objects.annotate(turnover=Sum('payments__amount'))
            .order_by('-turnover')[:10])


def account_balances():
    """Остатки по каждому счёту на текущий момент (по фактическим платежам)."""
    result = []
    for account in BankAccount.objects.filter(is_active=True):
        movement = account.payments.filter(status=Payment.FACT).aggregate(s=Sum(SIGNED))['s'] or ZERO
        result.append({'account': account, 'balance': account.opening_balance + movement})
    return result


def abc_analysis(start, end, direction):
    """ABC-анализ контрагентов по обороту за период.

    Группа A — контрагенты, дающие первые 80 % оборота, группа B — следующие 15 %,
    группа C — оставшиеся 5 %. Контрагент попадает в группу по доле нарастающим итогом
    до его включения, поэтому крупнейший контрагент всегда относится к группе A.
    """
    rows = list(Payment.objects.filter(status=Payment.FACT, article__direction=direction,
                                       counterparty__isnull=False, date__gte=month_start(start),
                                       date__lt=add_months(month_start(end), 1))
                .values('counterparty_id', 'counterparty__name').annotate(total=Sum('amount')).order_by('-total'))
    grand = sum((r['total'] for r in rows), ZERO)
    items, running = [], ZERO
    for r in rows:
        before = running / grand * 100 if grand else ZERO
        running += r['total']
        group = 'A' if before < 80 else 'B' if before < 95 else 'C'
        items.append({'id': r['counterparty_id'], 'name': r['counterparty__name'], 'total': r['total'],
                      'share': r['total'] / grand * 100, 'cumulative': running / grand * 100, 'group': group})
    summary = []
    for group in 'ABC':
        members = [i for i in items if i['group'] == group]
        total = sum((i['total'] for i in members), ZERO)
        summary.append({'group': group, 'count': len(members), 'total': total,
                        'share': total / grand * 100 if grand else ZERO})
    return {'items': items, 'summary': summary, 'total': grand}


def counterparty_turnover(counterparty, months_back=12):
    """Оборот по контрагенту за последние месяцы: поступления и платежи по каждому месяцу."""
    last = last_fact_month()
    if last is None:
        return None
    months = month_range(add_months(last, -(months_back - 1)), last)
    rows = (Payment.objects.filter(status=Payment.FACT, counterparty=counterparty, date__gte=months[0],
                                   date__lt=add_months(last, 1))
            .annotate(m=TruncMonth('date')).values('m', 'article__direction').annotate(total=Sum('amount')))
    values = {(r['m'], r['article__direction']): r['total'] for r in rows}
    return {'labels': [month_label(m) for m in months],
            'inflow': [values.get((m, Article.IN), ZERO) for m in months],
            'outflow': [values.get((m, Article.OUT), ZERO) for m in months]}


def payment_calendar(year, month):
    """Календарь платежей на месяц: недели с итогами поступлений и платежей по дням.

    Для месяцев после последнего факта показываются платежи со статусом «План»,
    для остальных — фактические платежи.
    """
    last = last_fact_month()
    status = Payment.PLAN if last and date(year, month, 1) > last else Payment.FACT
    by_day = defaultdict(list)
    for p in (Payment.objects.filter(status=status, date__year=year, date__month=month)
              .select_related('article', 'counterparty')):
        by_day[p.date].append(p)
    weeks = []
    for week in calendar.Calendar(firstweekday=0).monthdatescalendar(year, month):
        days = []
        for day in week:
            items = by_day.get(day, [])
            days.append({'date': day, 'in_month': day.month == month, 'items': items,
                         'inflow': sum((p.amount for p in items if p.article.direction == Article.IN), ZERO),
                         'outflow': sum((p.amount for p in items if p.article.direction == Article.OUT), ZERO)})
        weeks.append(days)
    total_in = sum((d['inflow'] for w in weeks for d in w), ZERO)
    total_out = sum((d['outflow'] for w in weeks for d in w), ZERO)
    return {'weeks': weeks, 'status': status, 'total_in': total_in, 'total_out': total_out}


def build_indicators(start, end):
    """Показатели достаточности денежных средств по месяцам.

    Коэффициент покрытия — отношение поступлений к платежам (значение ниже 1 означает, что
    за месяц предприятие потратило больше, чем получило). Запас в днях — остаток на конец месяца,
    делённый на среднедневные платежи месяца.
    """
    report = build_odds(start, end)
    rows = []
    for index, month in enumerate(report['months']):
        inflow = sum((s['blocks'][0]['totals'][index] for s in report['sections']), ZERO)
        outflow = sum((s['blocks'][1]['totals'][index] for s in report['sections']), ZERO)
        operating = report['sections'][0]['net'][index] if report['sections'] else ZERO
        days = calendar.monthrange(month.year, month.month)[1]
        daily_out = outflow / days
        rows.append({
            'label': report['labels'][index], 'inflow': inflow, 'outflow': outflow, 'net': report['net'][index],
            'coverage': inflow / outflow if outflow else None,
            'operating_share': operating / inflow * 100 if inflow else None,
            'days_cash': report['closing'][index] / daily_out if daily_out else None,
        })
    return rows


def build_alerts():
    """Список предупреждений для главной страницы кабинета: разрывы, отклонения от плана, малый запас."""
    last = last_fact_month()
    if last is None:
        return []
    alerts = []
    for scenario in ForecastScenario.objects.all():
        result = build_forecast(scenario)
        if result and result['gaps']:
            first = result['gaps'][0]
            level = 'bad' if scenario.inflow_change == 0 and scenario.outflow_change == 0 else 'warn'
            alerts.append({'level': level, 'text': f'Сценарий «{scenario.name}»: остаток станет отрицательным '
                                                   f'в месяце {first["label"]} ({first["closing"]:,.0f} руб.).'.replace(',', '\u00a0')})
    indicators = build_indicators(last, last)[0]
    if indicators['days_cash'] is not None and indicators['days_cash'] < 15:
        alerts.append({'level': 'bad', 'text': f'Запас денежных средств на {indicators["days_cash"]:.0f} дн. платежей — меньше 15 дней.'})
    if indicators['net'] < 0:
        alerts.append({'level': 'warn', 'text': f'В {month_label(last)} платежи превысили поступления.'})
    report = build_plan_fact(last.year, last.month)
    if report['net_plan'] and report['net_deviation'] < 0 and abs(report['net_deviation']) > abs(report['net_plan']) * Decimal('0.1'):
        percent = abs(report['net_deviation'] / report['net_plan'] * 100)
        alerts.append({'level': 'warn', 'text': f'Чистый поток с начала года ниже плана на {percent:.0f} %.'})
    if last < add_months(month_start(date.today()), -1):
        alerts.append({'level': 'info', 'text': f'Последние данные — за {month_label(last)}. Загрузите свежие платежи.'})
    return alerts


@lru_cache(maxsize=1)
def company_profile():
    """Профиль организации и показатели её отчётности (ГИР БО), по которым откалиброваны данные."""
    path = Path(__file__).parent / 'data' / 'company_profile.json'
    return json.loads(path.read_text(encoding='utf-8'))


def reconcile(year):
    """Сверка итогов системы за год с отчётом о движении денежных средств из бухгалтерской отчётности.

    Возвращает строки «показатель отчётности — значение в системе — разница» и сверку остатка на конец года.
    """
    profile = company_profile()
    block = profile['cash_flow'][str(year)]
    sums = {r['article__name']: r['total'] for r in
            Payment.objects.filter(status=Payment.FACT, date__year=year).values('article__name')
            .annotate(total=Sum('amount'))}
    rows = []
    for code, name in profile['article_map'].items():
        reported = Decimal(block['lines'].get(code, 0)) * 1000
        system = sums.get(name, ZERO)
        rows.append({'code': code, 'name': name, 'reported': reported, 'system': system, 'diff': system - reported})
    closing_reported = Decimal(block['closing']) * 1000
    closing_system = balance_before(date(year + 1, 1, 1))
    return {'year': year, 'rows': rows, 'closing_reported': closing_reported, 'closing_system': closing_system,
            'closing_diff': closing_system - closing_reported,
            'ok': all(r['diff'] == 0 for r in rows) and closing_system == closing_reported}
