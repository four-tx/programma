"""Представления веб-приложения.

Публичная часть доступна без входа. Кабинет (/cabinet/) доступен всем ролям,
изменение данных — финансовому менеджеру и администратору. Панель (/panel/) — только администратору.
"""
from datetime import date
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.views import LoginView
from django.core.paginator import Paginator
from django.conf import settings
from django.db.models import ProtectedError, Q, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from . import exports, importer, services
from .access import ADMINS, ANY_ROLE, EDITORS, audit, role_required
from .forms import (AccountForm, ArticleForm, ContentPageForm, CounterpartyForm, FeedbackForm, ImportForm,
                    PaymentFilterForm, PaymentForm, PeriodForm, ProfileForm, ScenarioForm, UserCreateForm,
                    UserEditForm)
from .models import (Article, AuditLog, BankAccount, Budget, ContentPage, Counterparty, Feedback,
                     ForecastScenario, ImportBatch, Payment)

User = get_user_model()
XLSX_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
DOCX_TYPE = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'


def floats(values):
    """Преобразует список Decimal в список чисел для графиков."""
    return [float(v) for v in values]


def period_form(request, default_start, default_end):
    """Форма периода: значения из запроса или период по умолчанию (форма сразу связана с данными)."""
    if request.GET.get('date_from'):
        return PeriodForm(request.GET)
    return PeriodForm({'date_from': default_start.isoformat(), 'date_to': default_end.isoformat()})


def page(request, template, context=None, crumbs=()):
    """Отрисовывает страницу с «хлебными крошками»: [(название, адрес или None), ...]."""
    context = dict(context or {})
    context['crumbs'] = [('Главная', reverse('home'))] + list(crumbs)
    return render(request, f'finance/{template}', context)


def download(content, filename, content_type):
    """Ответ с файлом для скачивания."""
    response = HttpResponse(content, content_type=content_type)
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


# ---------------------------------------------------------------- публичная часть

def home(request):
    return page(request, 'home.html', {'pages': ContentPage.objects.filter(in_menu=True)[:6]})


def content_page(request, slug):
    item = get_object_or_404(ContentPage, slug=slug)
    return page(request, 'content_page.html', {'item': item}, [(item.title, None)])


def contacts(request):
    form = FeedbackForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        form.save()
        audit(request, 'Обращение', form.cleaned_data['subject'])
        messages.success(request, 'Сообщение отправлено. Ответ придёт на указанную почту.')
        return redirect('contacts')
    return page(request, 'contacts.html', {'form': form}, [('Контакты', None)])


def sitemap(request):
    return page(request, 'sitemap.html', {'pages': ContentPage.objects.all()}, [('Карта сайта', None)])


class SiteLoginView(LoginView):
    """Вход в систему с записью в журнал действий."""
    template_name = 'registration/login.html'

    def form_valid(self, form):
        response = super().form_valid(form)
        audit(self.request, 'Вход', form.get_user().get_username())
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['crumbs'] = [('Главная', reverse('home')), ('Вход', None)]
        return context


# ---------------------------------------------------------------- кабинет

@role_required(*ANY_ROLE)
def cabinet(request):
    data = services.dashboard_data()
    chart = None
    if data:
        chart = {'labels': data['labels'], 'inflow': floats(data['inflow']), 'outflow': floats(data['outflow']),
                 'net': floats(data['net']), 'closing': floats(data['closing']),
                 'structure': {'labels': [r['name'] for r in data['structure']],
                               'values': floats(r['total'] for r in data['structure'])},
                 'activity': {'labels': [r['name'] for r in data['activity_net']],
                              'values': floats(r['total'] for r in data['activity_net'])}}
    return page(request, 'cabinet/dashboard.html',
                {'data': data, 'chart': chart, 'balances': services.account_balances(), 'alerts': services.build_alerts()}, [('Кабинет', None)])


@role_required(*ANY_ROLE)
def payments(request):
    form = PaymentFilterForm(request.GET or None)
    qs = Payment.objects.select_related('account', 'article', 'counterparty')
    if form.is_valid():
        cd = form.cleaned_data
        for field, lookup in (('date_from', 'date__gte'), ('date_to', 'date__lte'), ('article', 'article'),
                              ('counterparty', 'counterparty'), ('status', 'status')):
            if cd.get(field):
                qs = qs.filter(**{lookup: cd[field]})
    if request.GET.get('export') == 'xlsx':
        audit(request, 'Выгрузка платежей', f'{qs.count()} строк')
        return download(exports.payments_xlsx(qs[:20000]), 'platezhi.xlsx', XLSX_TYPE)
    total = qs.aggregate(
        inflow=Sum('amount', filter=Q(article__direction=Article.IN)),
        outflow=Sum('amount', filter=Q(article__direction=Article.OUT)))
    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get('page'))
    query = request.GET.copy()
    query.pop('page', None)
    return page(request, 'cabinet/payments.html',
                {'form': form, 'page_obj': page_obj, 'total': total, 'query': query.urlencode()},
                [('Кабинет', reverse('cabinet')), ('Платежи', None)])


@role_required(*EDITORS)
def payment_edit(request, pk=None):
    instance = get_object_or_404(Payment, pk=pk) if pk else None
    form = PaymentForm(request.POST or None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        payment = form.save(commit=False)
        if not instance:
            payment.created_by = request.user
        payment.save()
        audit(request, 'Платёж изменён' if instance else 'Платёж добавлен', str(payment))
        messages.success(request, 'Платёж сохранён.')
        return redirect('payments')
    title = 'Изменение платежа' if instance else 'Новый платёж'
    return page(request, 'cabinet/form.html', {'form': form, 'title': title, 'back': reverse('payments')},
                [('Кабинет', reverse('cabinet')), ('Платежи', reverse('payments')), (title, None)])


@role_required(*EDITORS)
def payment_delete(request, pk):
    payment = get_object_or_404(Payment, pk=pk)
    if request.method == 'POST':
        audit(request, 'Платёж удалён', str(payment))
        payment.delete()
        messages.success(request, 'Платёж удалён.')
        return redirect('payments')
    return page(request, 'cabinet/confirm.html', {'object': payment, 'back': reverse('payments')},
                [('Кабинет', reverse('cabinet')), ('Платежи', reverse('payments')), ('Удаление', None)])


@role_required(*ANY_ROLE)
def odds(request):
    last = services.last_fact_month() or date.today().replace(day=1)
    form = period_form(request, services.add_months(last, -5), last)
    if not form.is_valid():
        return page(request, 'cabinet/odds.html', {'form': form, 'odds': None},
                    [('Кабинет', reverse('cabinet')), ('ОДДС', None)])
    start, end = form.cleaned_data['date_from'], form.cleaned_data['date_to']
    report = services.build_odds(start, end)
    title = f'Отчёт о движении денежных средств, {report["labels"][0]} — {report["labels"][-1]}'
    kind = request.GET.get('export')
    if kind == 'xlsx':
        audit(request, 'Выгрузка ОДДС', 'xlsx')
        return download(exports.odds_xlsx(report, title), 'oddc.xlsx', XLSX_TYPE)
    if kind == 'docx':
        audit(request, 'Выгрузка ОДДС', 'docx')
        return download(exports.odds_docx(report, title, settings.AUTHOR_NAME), 'oddc.docx', DOCX_TYPE)
    chart = {'labels': report['labels'], 'net': floats(report['net']), 'closing': floats(report['closing'])}
    return page(request, 'cabinet/odds.html',
                {'form': form, 'odds': report, 'title': title, 'chart': chart, 'query': request.GET.urlencode()},
                [('Кабинет', reverse('cabinet')), ('ОДДС', None)])


@role_required(*ANY_ROLE)
def planfact(request):
    last = services.last_fact_month() or date.today().replace(day=1)
    try:
        year = int(request.GET.get('year', last.year))
        month = int(request.GET.get('month', last.month))
        if not 1 <= month <= 12:
            raise ValueError
    except ValueError:
        year, month = last.year, last.month
    report = services.build_plan_fact(year, month)
    title = f'План и факт движения денежных средств, январь — {services.MONTH_NAMES[month - 1]} {year}'
    if request.GET.get('export') == 'xlsx':
        audit(request, 'Выгрузка план-факта', f'{year}, {month}')
        return download(exports.plan_fact_xlsx(report, title), 'plan-fakt.xlsx', XLSX_TYPE)
    chart = {'labels': [s['activity'].name for s in report['sections']],
             'plan': floats(s['plan'] for s in report['sections']),
             'fact': floats(s['fact'] for s in report['sections'])}
    return page(request, 'cabinet/planfact.html',
                {'report': report, 'year': year, 'month': month, 'title': title, 'chart': chart,
                 'years': range(last.year - 2, last.year + 1), 'months': enumerate(services.MONTH_NAMES, 1)},
                [('Кабинет', reverse('cabinet')), ('План и факт', None)])


@role_required(*ANY_ROLE)
def forecast(request):
    scenarios = list(ForecastScenario.objects.all())
    results = [r for r in (services.build_forecast(s) for s in scenarios) if r]
    if not results:
        return page(request, 'cabinet/forecast.html', {'results': []},
                    [('Кабинет', reverse('cabinet')), ('Прогноз', None)])
    selected = next((r for r in results if str(r['scenario'].pk) == request.GET.get('scenario')), results[0])
    horizon = max(len(r['rows']) for r in results)
    chart = {'labels': [row['label'] for row in max(results, key=lambda r: len(r['rows']))['rows']],
             'series': [{'name': r['scenario'].name, 'values': floats(row['closing'] for row in r['rows'])}
                        for r in results], 'horizon': horizon}
    return page(request, 'cabinet/forecast.html', {'results': results, 'selected': selected, 'chart': chart},
                [('Кабинет', reverse('cabinet')), ('Прогноз', None)])


def month_from_request(request, last):
    """Год и месяц из параметров запроса; при ошибке — месяц, следующий за последним фактом."""
    default = services.add_months(last, 1)
    try:
        year, month = int(request.GET.get('year', default.year)), int(request.GET.get('month', default.month))
        date(year, month, 1)
    except ValueError:
        year, month = default.year, default.month
    return year, month


@role_required(*ANY_ROLE)
def indicators(request):
    last = services.last_fact_month() or date.today().replace(day=1)
    form = period_form(request, services.add_months(last, -11), last)
    rows = services.build_indicators(form.cleaned_data['date_from'], form.cleaned_data['date_to']) if form.is_valid() else []
    chart = {'labels': [r['label'] for r in rows],
             'coverage': [None if r['coverage'] is None else round(float(r['coverage']), 3) for r in rows],
             'days': [None if r['days_cash'] is None else round(float(r['days_cash']), 1) for r in rows]} if rows else None
    return page(request, 'cabinet/indicators.html', {'form': form, 'rows': rows, 'chart': chart},
                [('Кабинет', reverse('cabinet')), ('Показатели', None)])


@role_required(*ANY_ROLE)
def calendar_view(request):
    last = services.last_fact_month() or date.today().replace(day=1)
    year, month = month_from_request(request, last)
    data = services.payment_calendar(year, month)
    current, prev, nxt = date(year, month, 1), services.add_months(date(year, month, 1), -1), services.add_months(date(year, month, 1), 1)
    return page(request, 'cabinet/calendar.html',
                {'data': data, 'label': services.month_label(current), 'prev': prev, 'next': nxt,
                 'weekdays': ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс']},
                [('Кабинет', reverse('cabinet')), ('Платёжный календарь', None)])


@role_required(*ANY_ROLE)
def abc(request):
    last = services.last_fact_month() or date.today().replace(day=1)
    form = period_form(request, services.add_months(last, -11), last)
    direction = Article.OUT if request.GET.get('direction') == 'out' else Article.IN
    report = None
    if form.is_valid():
        report = services.abc_analysis(form.cleaned_data['date_from'], form.cleaned_data['date_to'], direction)
    chart = None
    if report and report['items']:
        top = report['items'][:15]
        chart = {'labels': [i['name'] for i in top], 'shares': floats(i['share'] for i in top),
                 'cumulative': floats(i['cumulative'] for i in top)}
    return page(request, 'cabinet/abc.html', {'form': form, 'report': report, 'chart': chart,
                                              'direction': direction, 'query': request.GET.urlencode()},
                [('Кабинет', reverse('cabinet')), ('ABC-анализ контрагентов', None)])


@role_required(*ANY_ROLE)
def counterparty_detail(request, pk):
    party = get_object_or_404(Counterparty, pk=pk)
    turnover = services.counterparty_turnover(party)
    recent = party.payments.filter(status=Payment.FACT).select_related('article')[:15]
    totals = party.payments.filter(status=Payment.FACT).aggregate(
        inflow=Sum('amount', filter=Q(article__direction=Article.IN)),
        outflow=Sum('amount', filter=Q(article__direction=Article.OUT)))
    return page(request, 'cabinet/counterparty.html',
                {'party': party, 'chart': turnover, 'recent': recent, 'totals': totals},
                [('Кабинет', reverse('cabinet')), ('ABC-анализ', reverse('abc')), (party.name, None)])


@role_required(*EDITORS)
def import_view(request):
    if request.GET.get('template'):
        return download(exports.import_template_xlsx(), 'shablon-platezhey.xlsx', XLSX_TYPE)
    form = ImportForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        try:
            batch = importer.import_payments(form.cleaned_data['file'], request.user)
        except importer.ImportFileError as exc:
            form.add_error('file', str(exc))
        else:
            audit(request, 'Загрузка платежей', f'принято {batch.rows_ok}, отклонено {batch.rows_error}')
            if batch.rows_ok:
                messages.success(request, f'Загружено платежей: {batch.rows_ok}.')
            if batch.rows_error:
                messages.warning(request, f'Отклонено строк: {batch.rows_error}. Подробности ниже.')
            return redirect('import')
    batches = ImportBatch.objects.select_related('user')[:10]
    return page(request, 'cabinet/import.html', {'form': form, 'batches': batches},
                [('Кабинет', reverse('cabinet')), ('Загрузка платежей', None)])


@role_required(*ANY_ROLE)
def profile(request):
    form = ProfileForm(request.POST or None, instance=request.user.profile)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Профиль сохранён.')
        return redirect('profile')
    return page(request, 'cabinet/profile.html', {'form': form},
                [('Кабинет', reverse('cabinet')), ('Профиль', None)])


# ---------------------------------------------------------------- панель администратора

CRUD = {
    'articles': {'model': Article, 'form': ArticleForm, 'title': 'Статьи ДДС',
                 'columns': [('name', 'Название'), ('activity', 'Вид деятельности'),
                             ('direction', 'Направление'), ('is_active', 'Используется')]},
    'counterparties': {'model': Counterparty, 'form': CounterpartyForm, 'title': 'Контрагенты',
                       'columns': [('name', 'Наименование'), ('kind', 'Тип'), ('inn', 'ИНН'),
                                   ('is_active', 'Действует')]},
    'accounts': {'model': BankAccount, 'form': AccountForm, 'title': 'Счета',
                 'columns': [('name', 'Название'), ('bank_name', 'Банк'), ('opening_balance', 'Начальный остаток'),
                             ('is_active', 'Открыт')]},
    'scenarios': {'model': ForecastScenario, 'form': ScenarioForm, 'title': 'Сценарии прогноза',
                  'columns': [('name', 'Название'), ('inflow_change', 'Поступления, %'),
                              ('outflow_change', 'Платежи, %'), ('horizon', 'Горизонт, мес.')]},
    'pages': {'model': ContentPage, 'form': ContentPageForm, 'title': 'Страницы сайта',
              'columns': [('title', 'Заголовок'), ('slug', 'Адрес'), ('order', 'Порядок'), ('in_menu', 'В меню')]},
}


def cell(obj, name):
    """Значение поля для таблицы справочника: подписи вариантов и «да/нет» для флагов."""
    display = getattr(obj, f'get_{name}_display', None)
    value = display() if display else getattr(obj, name)
    return ('да' if value else 'нет') if isinstance(value, bool) else value


def crud_config(key):
    if key not in CRUD:
        raise Http404
    return CRUD[key]


def panel_crumbs(*tail):
    return [('Панель', reverse('panel'))] + list(tail)


@role_required(*ADMINS)
def panel(request):
    counts = [('Платежи', Payment.objects.count()), ('Статьи ДДС', Article.objects.count()),
              ('Контрагенты', Counterparty.objects.count()), ('Пользователи', User.objects.count()),
              ('Необработанные обращения', Feedback.objects.filter(is_processed=False).count())]
    return page(request, 'panel/index.html',
                {'counts': counts, 'log': AuditLog.objects.select_related('user')[:8],
                 'top': services.counterparty_summary(), 'sections': CRUD},
                [('Панель', None)])


@role_required(*ADMINS)
def crud_list(request, key):
    config = crud_config(key)
    objects = config['model'].objects.all()
    rows = [(obj, [cell(obj, name) for name, _ in config['columns']]) for obj in objects]
    return page(request, 'panel/crud_list.html',
                {'key': key, 'title': config['title'], 'headers': [h for _, h in config['columns']], 'rows': rows},
                panel_crumbs((config['title'], None)))


@role_required(*ADMINS)
def crud_edit(request, key, pk=None):
    config = crud_config(key)
    instance = get_object_or_404(config['model'], pk=pk) if pk else None
    form = config['form'](request.POST or None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        saved = form.save()
        audit(request, f'{config["title"]}: изменение' if instance else f'{config["title"]}: добавление', str(saved))
        messages.success(request, 'Запись сохранена.')
        return redirect('crud_list', key=key)
    title = ('Изменение: ' if instance else 'Добавление: ') + config['title'].lower()
    return page(request, 'cabinet/form.html', {'form': form, 'title': title, 'back': reverse('crud_list', args=[key])},
                panel_crumbs((config['title'], reverse('crud_list', args=[key])), (title, None)))


@role_required(*ADMINS)
def crud_delete(request, key, pk):
    config = crud_config(key)
    obj = get_object_or_404(config['model'], pk=pk)
    back = reverse('crud_list', args=[key])
    if request.method == 'POST':
        try:
            obj.delete()
        except ProtectedError:
            messages.error(request, 'Запись используется в других данных. Отключите её вместо удаления.')
        else:
            audit(request, f'{config["title"]}: удаление', str(obj))
            messages.success(request, 'Запись удалена.')
        return redirect(back)
    return page(request, 'cabinet/confirm.html', {'object': obj, 'back': back},
                panel_crumbs((config['title'], back), ('Удаление', None)))


@role_required(*ADMINS)
def users(request):
    return page(request, 'panel/users.html', {'users': User.objects.select_related('profile').order_by('username')},
                panel_crumbs(('Пользователи', None)))


@role_required(*ADMINS)
def user_edit(request, pk=None):
    instance = get_object_or_404(User, pk=pk) if pk else None
    form_class = UserEditForm if instance else UserCreateForm
    form = form_class(request.POST or None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        saved = form.save()
        audit(request, 'Пользователь изменён' if instance else 'Пользователь создан', saved.get_username())
        messages.success(request, 'Пользователь сохранён.')
        return redirect('users')
    title = 'Изменение пользователя' if instance else 'Новый пользователь'
    return page(request, 'cabinet/form.html', {'form': form, 'title': title, 'back': reverse('users')},
                panel_crumbs(('Пользователи', reverse('users')), (title, None)))


@role_required(*ADMINS)
def budget(request):
    last = services.last_fact_month() or date.today().replace(day=1)
    try:
        year = int(request.GET.get('year', last.year))
    except ValueError:
        year = last.year
    articles = Article.objects.filter(is_active=True).select_related('activity')
    if request.method == 'POST':
        saved = 0
        for article in articles:
            for month in range(1, 13):
                raw = request.POST.get(f'b_{article.pk}_{month}', '').replace(' ', '').replace(',', '.')
                if raw == '':
                    continue
                try:
                    amount = Decimal(raw)
                except InvalidOperation:
                    continue
                if amount >= 0:
                    Budget.objects.update_or_create(article=article, year=year, month=month,
                                                    defaults={'amount': amount})
                    saved += 1
        audit(request, 'Бюджет изменён', f'{year}, значений: {saved}')
        messages.success(request, f'Бюджет на {year} год сохранён.')
        return redirect(f'{reverse("budget")}?year={year}')
    values = {(b.article_id, b.month): b.amount for b in Budget.objects.filter(year=year)}
    rows = [{'article': a, 'cells': [{'name': f'b_{a.pk}_{m}', 'value': values.get((a.pk, m), '')}
                                     for m in range(1, 13)]} for a in articles]
    return page(request, 'panel/budget.html',
                {'rows': rows, 'year': year, 'years': range(last.year - 1, last.year + 2),
                 'months': services.MONTH_NAMES}, panel_crumbs(('Бюджет', None)))


@role_required(*ADMINS)
def audit_log(request):
    page_obj = Paginator(AuditLog.objects.select_related('user'), 30).get_page(request.GET.get('page'))
    return page(request, 'panel/audit.html', {'page_obj': page_obj}, panel_crumbs(('Журнал действий', None)))


@role_required(*ADMINS)
def feedback_list(request):
    if request.method == 'POST':
        item = get_object_or_404(Feedback, pk=request.POST.get('id'))
        item.is_processed = not item.is_processed
        item.save(update_fields=['is_processed'])
        return redirect('feedback_list')
    return page(request, 'panel/feedback.html', {'items': Feedback.objects.all()}, panel_crumbs(('Обращения', None)))


@role_required(*ADMINS)
def batches(request):
    return page(request, 'panel/batches.html', {'batches': ImportBatch.objects.select_related('user')},
                panel_crumbs(('Загрузки', None)))


def forbidden(request, exception=None):
    """Страница ошибки 403 в оформлении сайта."""
    return render(request, 'finance/error.html', {'code': 403, 'text': 'Этот раздел недоступен для вашей роли.',
                                                   'crumbs': [('Главная', reverse('home'))]}, status=403)


def not_found(request, exception=None):
    """Страница ошибки 404 в оформлении сайта."""
    return render(request, 'finance/error.html', {'code': 404, 'text': 'Страница не найдена.',
                                                   'crumbs': [('Главная', reverse('home'))]}, status=404)


@role_required(*ADMINS)
def reconcile_view(request):
    profile = services.company_profile()
    reports = [services.reconcile(int(year)) for year in profile['cash_flow']]
    return page(request, 'panel/reconcile.html', {'reports': reports, 'org': profile['organization'],
                                                  'sources': profile['sources']},
                panel_crumbs(('Сверка с отчётностью', None)))
