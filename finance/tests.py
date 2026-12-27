"""Автотесты: расчёты, права доступа, импорт, выгрузки и отрисовка страниц."""
import io
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from . import importer, services
from .models import Article, BankAccount, Feedback, ForecastScenario, Payment

User = get_user_model()


class BaseCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('seed_demo', verbosity=0)
        cls.admin = User.objects.get(username='admin')
        cls.manager = User.objects.get(username='manager')
        cls.viewer = User.objects.get(username='director')


class ServiceTests(BaseCase):
    def test_odds_balance_is_consistent(self):
        report = services.build_odds(date(2025, 1, 1), date(2025, 6, 1))
        balance = report['opening'][0]
        for net, closing in zip(report['net'], report['closing']):
            balance += net
            self.assertEqual(balance, closing)

    def test_odds_net_equals_sum_of_sections(self):
        report = services.build_odds(date(2025, 3, 1), date(2025, 5, 1))
        for index in range(3):
            self.assertEqual(report['net'][index], sum(s['net'][index] for s in report['sections']))

    def test_plan_fact_deviation(self):
        report = services.build_plan_fact(2025, 6)
        self.assertEqual(report['net_deviation'], report['net_fact'] - report['net_plan'])

    def test_stress_scenario_has_gap_and_base_does_not(self):
        stress = services.build_forecast(ForecastScenario.objects.get(name='Стрессовый'))
        base = services.build_forecast(ForecastScenario.objects.get(name='Базовый'))
        self.assertTrue(stress['gaps'])
        self.assertFalse(base['gaps'])

    def test_reconciliation_with_reported_cash_flow(self):
        for year in (2024, 2025):
            report = services.reconcile(year)
            self.assertTrue(report['ok'], report)
            self.assertTrue(all(row['diff'] == 0 for row in report['rows']))

    def test_closing_balances_match_balance_sheet(self):
        self.assertEqual(services.balance_before(date(2025, 1, 1)), Decimal('67970000'))
        self.assertEqual(services.balance_before(date(2026, 1, 1)), Decimal('70726000'))

    def test_balance_never_negative_in_fact_period(self):
        report = services.build_odds(date(2024, 1, 1), date(2025, 12, 1))
        self.assertGreater(min(report['closing']), 0)

    def test_month_arithmetic(self):
        self.assertEqual(services.add_months(date(2026, 11, 15), 3), date(2027, 2, 1))
        self.assertEqual(len(services.month_range(date(2025, 12, 5), date(2026, 2, 1))), 3)


class AnalyticsTests(BaseCase):
    def test_abc_groups_cover_everything(self):
        report = services.abc_analysis(date(2025, 1, 1), date(2025, 12, 1), Article.IN)
        self.assertEqual(report['items'][0]['group'], 'A')
        self.assertEqual(sum(g['count'] for g in report['summary']), len(report['items']))
        self.assertAlmostEqual(float(report['items'][-1]['cumulative']), 100.0, places=3)

    def test_indicators_match_odds(self):
        rows = services.build_indicators(date(2025, 1, 1), date(2025, 3, 1))
        report = services.build_odds(date(2025, 1, 1), date(2025, 3, 1))
        self.assertEqual([r['net'] for r in rows], report['net'])
        for row in rows:
            self.assertEqual(row['inflow'] - row['outflow'], row['net'])

    def test_alerts_report_stress_gap(self):
        texts = ' '.join(a['text'] for a in services.build_alerts())
        self.assertIn('Стрессовый', texts)

    def test_calendar_uses_plan_after_last_fact(self):
        data = services.payment_calendar(2026, 3)
        self.assertEqual(data['status'], Payment.PLAN)
        self.assertGreater(data['total_out'], 0)

    def test_account_balances_sum_matches_odds(self):
        total = sum(b['balance'] for b in services.account_balances())
        self.assertEqual(total, services.balance_before(date(2026, 1, 1)))


class AccessTests(BaseCase):
    def test_public_pages_open_without_login(self):
        names = ['home', 'contacts', 'sitemap', 'login']
        for name in names:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        for slug in ('about', 'features', 'method', 'roles', 'faq', 'glossary', 'help', 'privacy'):
            self.assertEqual(self.client.get(reverse('page', args=[slug])).status_code, 200, slug)

    def test_cabinet_requires_login(self):
        response = self.client.get(reverse('cabinet'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response['Location'])

    def test_viewer_cannot_edit_or_enter_panel(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(reverse('payment_new')).status_code, 403)
        self.assertEqual(self.client.get(reverse('import')).status_code, 403)
        self.assertEqual(self.client.get(reverse('panel')).status_code, 403)
        self.assertEqual(self.client.get(reverse('odds')).status_code, 200)

    def test_manager_can_edit_but_not_enter_panel(self):
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(reverse('payment_new')).status_code, 200)
        self.assertEqual(self.client.get(reverse('panel')).status_code, 403)

    def test_all_pages_render_for_admin(self):
        self.client.force_login(self.admin)
        names = ['cabinet', 'indicators', 'calendar', 'abc', 'payments', 'odds', 'planfact', 'forecast', 'import', 'profile', 'panel', 'users',
                 'budget', 'reconcile', 'audit', 'feedback_list', 'batches', 'user_new', 'payment_new']
        for name in names:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        for key in ('articles', 'counterparties', 'accounts', 'scenarios', 'pages'):
            self.assertEqual(self.client.get(reverse('crud_list', args=[key])).status_code, 200, key)
            self.assertEqual(self.client.get(reverse('crud_new', args=[key])).status_code, 200, key)
        self.assertEqual(self.client.get(reverse('crud_list', args=['unknown'])).status_code, 404)


class PaymentTests(BaseCase):
    def setUp(self):
        self.client.force_login(self.manager)
        self.article = Article.objects.get(name='Платежи поставщикам и подрядчикам')
        self.account = BankAccount.objects.first()

    def post(self, **extra):
        data = {'date': '2025-11-20', 'account': self.account.pk, 'article': self.article.pk,
                'amount': '1000.00', 'status': 'fact', 'comment': 'тест'}
        data.update(extra)
        return self.client.post(reverse('payment_new'), data)

    def test_create_payment(self):
        before = Payment.objects.count()
        self.assertEqual(self.post().status_code, 302)
        self.assertEqual(Payment.objects.count(), before + 1)

    def test_negative_amount_rejected(self):
        before = Payment.objects.count()
        response = self.post(amount='-5')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Payment.objects.count(), before)

    def test_future_fact_rejected(self):
        response = self.post(date='2099-01-01', status='fact')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.post(date='2099-01-01', status='plan').status_code, 302)

    def test_inactive_article_rejected(self):
        self.article.is_active = False
        self.article.save()
        self.assertEqual(self.post().status_code, 200)


class ImportExportTests(BaseCase):
    def upload(self, text, name='data.csv'):
        return importer.import_payments(SimpleUploadedFile(name, text.encode('utf-8')), self.manager)

    def test_import_valid_and_invalid_rows(self):
        text = ('Дата;Счёт;Статья;Контрагент;Сумма;Комментарий;Статус\n'
                '15.11.2025;Расчётные счета;Платежи поставщикам и подрядчикам;Новый поставщик;150 000,50;тест;факт\n'
                '15.11.2025;Нет такого счёта;Оплата поставщикам за товары;;100;;факт\n'
                '31.02.2026;Расчётные счета;Платежи поставщикам и подрядчикам;;100;;факт\n'
                '15.11.2025;Расчётные счета;Платежи поставщикам и подрядчикам;;-100;;факт\n')
        batch = self.upload(text)
        self.assertEqual((batch.rows_ok, batch.rows_error), (1, 3))
        self.assertEqual(Payment.objects.get(comment='тест').amount, Decimal('150000.50'))

    def test_import_missing_column(self):
        with self.assertRaises(importer.ImportFileError):
            self.upload('Дата;Сумма\n01.01.2026;5\n')

    def test_import_wrong_extension(self):
        with self.assertRaises(importer.ImportFileError):
            self.upload('x', name='data.txt')

    def test_exports_return_files(self):
        self.client.force_login(self.admin)
        for url, marker in ((reverse('odds') + '?date_from=2025-01-01&date_to=2025-03-01&export=xlsx', b'PK'),
                            (reverse('odds') + '?date_from=2025-01-01&date_to=2025-03-01&export=docx', b'PK'),
                            (reverse('planfact') + '?year=2025&month=6&export=xlsx', b'PK'),
                            (reverse('payments') + '?export=xlsx', b'PK'),
                            (reverse('import') + '?template=1', b'PK')):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            self.assertTrue(response.content.startswith(marker), url)

    def test_invalid_period_shows_error(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse('odds') + '?date_from=2025-06-01&date_to=2025-01-01')
        self.assertContains(response, 'Начало периода позже')


class FeedbackTests(BaseCase):
    def test_feedback_saved(self):
        response = self.client.post(reverse('contacts'), {'name': 'Иван', 'email': 'a@b.ru',
                                                           'subject': 'Вопрос', 'message': 'Текст'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Feedback.objects.count(), 1)
