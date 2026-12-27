"""Заполнение базы данными, откалиброванными по годовой отчётности ООО «ЭЛЕКТРОН-ОПТ».

Годовые итоги по каждой строке отчёта о движении денежных средств за 2024 и 2025 годы взяты из
профиля компании (finance/data/company_profile.json, источник — ГИР БО) и воспроизводятся
генератором с точностью до рубля. Помесячное распределение, даты, суммы отдельных платежей и
контрагенты в открытых источниках не публикуются и поэтому смоделированы.
"""
import random
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Sum

from finance import services
from finance.models import (ActivityType, Article, BankAccount, Budget, ContentPage, Counterparty,
                            ForecastScenario, Payment)

User = get_user_model()
FIRST_YEAR, LAST_YEAR = 2024, 2025

ACTIVITIES = [('operating', 'Текущая деятельность', 1), ('investing', 'Инвестиционная деятельность', 2),
              ('financing', 'Финансовая деятельность', 3)]

# код строки формы 0710005: (вид деятельности, направление, число платежей в месяц, сезонность, месяцы по годам)
LINES = {
    '4111': ('operating', 'in', 22, True, None),
    '4119': ('operating', 'in', 3, False, None),
    '4121': ('operating', 'out', 16, True, None),
    '4122': ('operating', 'out', 2, False, None),
    '4123': ('operating', 'out', 1, False, {2024: [12], 2025: [12]}),
    '4124': ('operating', 'out', 1, False, {2024: [3, 4, 7, 10], 2025: [3, 4, 7, 10]}),
    '4129': ('operating', 'out', 4, False, None),
    '4214': ('investing', 'in', 1, False, {2024: [3, 6, 9, 12], 2025: [3, 6, 9, 12]}),
    '4311': ('financing', 'in', 1, False, {2024: [2, 7, 10], 2025: [3, 9]}),
    '4322': ('financing', 'out', 1, False, {2024: [4, 9], 2025: [6, 11]}),
    '4323': ('financing', 'out', 1, False, {2024: [3, 8, 12], 2025: [3]}),
    '4329': ('financing', 'out', 1, False, {2024: [6], 2025: [6]}),
}
SEASON = [0.88, 0.90, 0.98, 1.00, 1.01, 0.99, 0.95, 0.97, 1.04, 1.08, 1.10, 1.10]

CUSTOMERS = [f'Оптовый покупатель №{i}' for i in range(1, 11)]
SUPPLIERS = [f'Поставщик электротоваров №{i}' for i in range(1, 9)] + ['Транспортная компания №1',
                                                                      'Транспортная компания №2']
OTHER = [('Федеральная налоговая служба', 'state'), ('Банк-кредитор', 'bank'), ('Займодавец (связанная сторона)', 'other'),
         ('Участники общества', 'other'), ('Арендодатель складского комплекса', 'supplier')]

PAGES = [
    ('about', 'О системе', 1, 'Назначение, задачи и границы приложения',
     'Приложение «Денежный поток» собирает сведения о движении денежных средств коммерческого предприятия и представляет их в виде таблиц и графиков.\n\n'
     'Оно предназначено для финансовой службы малого и среднего предприятия, которому нужно видеть, откуда приходят деньги, на что они уходят и хватит ли их на ближайшие месяцы.\n\n'
     'Система разработана в рамках преддипломной практики как часть выпускной квалификационной работы. Годовые итоги демонстрационных данных откалиброваны по бухгалтерской отчётности ООО «ЭЛЕКТРОН-ОПТ» за 2024 и 2025 годы из ГИР БО, помесячные операции смоделированы.'),
    ('features', 'Возможности', 2, 'Что можно делать в системе',
     'Учёт платежей. Платежи вносятся вручную или загружаются из файлов CSV и XLSX; каждая строка проверяется до сохранения.\n\n'
     'Отчёт о движении денежных средств формируется по месяцам и видам деятельности и выгружается в Excel и Word. Статьи совпадают со строками формы отчёта о движении денежных средств.\n\n'
     'Сравнение плана и факта показывает отклонения по статьям и выделяет неблагоприятные.\n\n'
     'Прогноз остатка строится по трём сценариям и указывает месяцы, в которых возможен кассовый разрыв. Дополнительно доступны показатели достаточности, ABC-анализ контрагентов и платёжный календарь.'),
    ('method', 'Методика расчёта', 3, 'Как считаются показатели',
     'Остаток на начало месяца равен остатку на счетах на дату начала данных плюс чистый поток всех предыдущих месяцев.\n\n'
     'Чистый денежный поток месяца равен разности поступлений и платежей по всем видам деятельности. Виды деятельности: текущая, инвестиционная и финансовая.\n\n'
     'Прогноз использует среднемесячные значения за последние три месяца факта. К ним применяется процентное изменение выбранного сценария, затем добавляются платежи со статусом «План».\n\n'
     'Метод прост и не учитывает сезонность. Это ограничение указано в отчёте и должно учитываться при чтении прогноза.'),
    ('roles', 'Роли и доступ', 4, 'Кто и что может делать',
     'Администратор управляет пользователями, справочниками, бюджетом и страницами сайта, видит журнал действий и сверку данных с отчётностью.\n\n'
     'Финансовый менеджер вносит и изменяет платежи, загружает файлы и формирует отчёты.\n\n'
     'Руководитель просматривает показатели и отчёты и выгружает их, но изменять данные не может.'),
    ('faq', 'Вопросы и ответы', 5, 'Ответы на частые вопросы',
     'Почему сумма в файле должна быть положительной? Направление платежа определяет статья: по статье «Платежи поставщикам и подрядчикам» сумма считается платежом, по статье «Поступления от покупателей и заказчиков» — поступлением.\n\n'
     'Что делать, если статьи нет в списке? Попросите администратора добавить её в справочнике статей.\n\n'
     'Можно ли внести платёж будущим числом? Да, со статусом «План». Он попадёт в прогноз и платёжный календарь, но не в ОДДС.'),
    ('glossary', 'Глоссарий', 6, 'Термины, используемые в системе',
     'ОДДС — отчёт о движении денежных средств: поступления и платежи за период по видам деятельности.\n\n'
     'Чистый денежный поток — разность поступлений и платежей за период.\n\n'
     'Кассовый разрыв — ситуация, когда остаток денежных средств на конец периода отрицателен.\n\n'
     'Сценарий — набор допущений об изменении поступлений и платежей относительно базового уровня.'),
    ('help', 'Справка', 7, 'Сведения о системе и авторе',
     'Система «Денежный поток», версия 1.0.\n\nАвтор: Джалагония Давид Датунович, направление 38.03.05 Бизнес-информатика, профиль «Цифровая экономика».\n\n'
     'Тема выпускной квалификационной работы: «Разработка веб-приложения визуальной аналитики для управления денежными потоками коммерческого предприятия».\n\n'
     'Руководитель практики от университета: С.А. Зайцев.'),
    ('privacy', 'Конфиденциальность', 8, 'Какие данные хранятся',
     'Система хранит имена пользователей, их роли, платежи и журнал действий. Пароли хранятся только в виде хэшей.\n\n'
     'Обращения из формы обратной связи видны администратору. Платежи демонстрационной базы смоделированы и не раскрывают операции реальной организации.'),
]


def split_total(total, weights):
    """Делит целую сумму на части, пропорциональные весам; сумма частей равна total."""
    weight_sum = sum(weights)
    parts = [int(total * w / weight_sum) for w in weights]
    parts[-1] += total - sum(parts)
    return parts


class Command(BaseCommand):
    help = 'Создаёт справочники, платежи (калиброванные по отчётности), бюджет, сценарии, страницы и пользователей.'

    @transaction.atomic
    def handle(self, *args, **options):
        profile = services.company_profile()
        rng = random.Random(2026)
        self.make_users()
        activities = {code: ActivityType.objects.update_or_create(code=code, defaults={'name': n, 'order': o})[0]
                      for code, n, o in ACTIVITIES}
        articles = {}
        for order, (code, name) in enumerate(profile['article_map'].items()):
            act, direction = LINES[code][:2]
            articles[code] = Article.objects.update_or_create(
                name=name, direction=direction, defaults={'activity': activities[act], 'order': order})[0]
        parties = self.make_parties()
        accounts = self.make_accounts(profile)
        if not Payment.objects.exists():
            Payment.objects.bulk_create(self.make_payments(rng, profile, articles, parties, accounts))
            Payment.objects.bulk_create(self.make_plan(articles, parties, accounts))
        self.make_budget(rng, articles)
        self.make_scenarios()
        for slug, title, order, summary, body in PAGES:
            ContentPage.objects.update_or_create(slug=slug, defaults={
                'title': title, 'order': order, 'summary': summary, 'body': body})
        self.stdout.write(self.style.SUCCESS(f'Готово: платежей {Payment.objects.count()}, статей {Article.objects.count()}.'))

    def make_users(self):
        for username, password, role, last, first in (
                ('admin', 'Admin#2026', 'admin', 'Администратор', 'Системный'),
                ('manager', 'Manager#2026', 'manager', 'Менеджеров', 'Финансовый'),
                ('director', 'Director#2026', 'viewer', 'Руководителев', 'Главный')):
            user, created = User.objects.get_or_create(username=username, defaults={
                'last_name': last, 'first_name': first, 'is_staff': role == 'admin', 'is_superuser': role == 'admin'})
            if created:
                user.set_password(password)
                user.save()
            user.profile.role = role
            user.profile.save()

    def make_parties(self):
        parties = {}
        for name in CUSTOMERS:
            parties[name] = Counterparty.objects.get_or_create(name=name, defaults={'kind': 'customer'})[0]
        for name in SUPPLIERS:
            parties[name] = Counterparty.objects.get_or_create(name=name, defaults={'kind': 'supplier'})[0]
        for name, kind in OTHER:
            parties[name] = Counterparty.objects.get_or_create(name=name, defaults={'kind': kind})[0]
        return parties

    def make_accounts(self, profile):
        """Счета с остатками на 31.12.2023 из бухгалтерского баланса (расчётные счета и касса)."""
        start = date(FIRST_YEAR, 1, 1)
        return [BankAccount.objects.get_or_create(name=name, defaults={
            'bank_name': 'Банк-1' if name == 'Расчётные счета' else '',
            'opening_balance': Decimal(value * 1000), 'opening_date': start})[0]
            for name, value in profile['opening_accounts'].items()]

    def party_for(self, code, parties, rng):
        """Контрагент по строке отчёта; для оплаты труда и прочих поступлений он не указывается."""
        if code == '4111':
            return parties[rng.choice(CUSTOMERS)]
        if code == '4121':
            return parties[rng.choice(SUPPLIERS)]
        if code in ('4124', '4129'):
            return parties['Федеральная налоговая служба'] if code == '4124' or rng.random() < 0.5 else None
        if code in ('4123', '4214', '4311', '4323', '4329'):
            return parties['Займодавец (связанная сторона)'] if code in ('4311', '4323') else parties['Банк-кредитор']
        if code == '4322':
            return parties['Участники общества']
        return None

    def make_payments(self, rng, profile, articles, parties, accounts):
        """Платежи, годовая сумма которых по каждой строке равна показателю отчётности."""
        result, main_account = [], accounts[0]
        for year in range(FIRST_YEAR, LAST_YEAR + 1):
            lines = profile['cash_flow'][str(year)]['lines']
            for code, (_act, _dir, count, seasonal, months_by_year) in LINES.items():
                total = lines.get(code, 0) * 1000
                if not total:
                    continue
                months = (months_by_year or {}).get(year) or list(range(1, 13))
                weights = [(SEASON[m - 1] if seasonal else 1.0) * rng.uniform(0.97, 1.03) for m in months]
                for month, month_total in zip(months, split_total(total, [int(w * 1000) for w in weights])):
                    parts = split_total(month_total, [int(rng.uniform(0.6, 1.4) * 1000) for _ in range(count)])
                    for amount in parts:
                        if amount <= 0:
                            continue
                        result.append(Payment(
                            date=date(year, month, rng.randint(1, 28)), account=main_account, article=articles[code],
                            counterparty=self.party_for(code, parties, rng), amount=Decimal(amount),
                            status=Payment.FACT, comment=f'{articles[code].name}, {services.month_label(date(year, month, 1))}'))
        return result

    def make_plan(self, articles, parties, accounts):
        """Плановые платежи на первый квартал 2026 года (модельные, статус «План»)."""
        plans = [(date(2026, 1, 20), '4122', 10_900_000), (date(2026, 2, 16), '4129', 6_400_000),
                 (date(2026, 3, 20), '4323', 4_000_000), (date(2026, 3, 28), '4124', 12_000_000),
                 (date(2026, 3, 31), '4214', 5_500_000)]
        return [Payment(date=d, account=accounts[0], article=articles[code], amount=Decimal(amount),
                        counterparty=self.party_for(code, parties, random.Random(1)), status=Payment.PLAN,
                        comment='Запланированный платёж (модельный)') for d, code, amount in plans]

    def make_budget(self, rng, articles):
        """Бюджет 2025 года: факт 2024 года по месяцам с поправкой на рост (+3 % поступления, +2 % платежи)."""
        for article in articles.values():
            for month in range(1, 13):
                fact = (Payment.objects.filter(article=article, date__year=2024, date__month=month,
                                               status=Payment.FACT).aggregate(s=Sum('amount'))['s'])
                if fact is None:
                    continue
                factor = Decimal('1.03') if article.direction == Article.IN else Decimal('1.02')
                amount = (fact * factor * Decimal(rng.uniform(0.98, 1.02))).quantize(Decimal('1000'))
                Budget.objects.update_or_create(article=article, year=2025, month=month, defaults={'amount': amount})

    def make_scenarios(self):
        for name, inc, out, horizon, text in (
                ('Базовый', 0, 0, 3, 'Поступления и платежи на уровне последних трёх месяцев.'),
                ('Оптимистичный', 3, -1, 3, 'Небольшой рост продаж и экономия на платежах.'),
                ('Стрессовый', -10, 3, 6, 'Снижение продаж на 10 % при росте платежей на 3 %.')):
            ForecastScenario.objects.update_or_create(name=name, defaults={
                'inflow_change': Decimal(inc), 'outflow_change': Decimal(out), 'horizon': horizon, 'description': text})
