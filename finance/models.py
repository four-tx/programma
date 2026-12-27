"""Модели предметной области: учёт денежных потоков коммерческого предприятия.

Автор: Джалагония Давид Датунович.
Тема ВКР: «Разработка веб-приложения визуальной аналитики для управления
денежными потоками коммерческого предприятия».
"""
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver


class UserProfile(models.Model):
    """Профиль пользователя: роль определяет доступные разделы системы."""

    ROLE_ADMIN = 'admin'
    ROLE_MANAGER = 'manager'
    ROLE_VIEWER = 'viewer'
    ROLES = [
        (ROLE_ADMIN, 'Администратор'),
        (ROLE_MANAGER, 'Финансовый менеджер'),
        (ROLE_VIEWER, 'Руководитель (просмотр)'),
    ]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name='profile', verbose_name='Пользователь')
    role = models.CharField('Роль', max_length=10, choices=ROLES, default=ROLE_VIEWER)
    position = models.CharField('Должность', max_length=120, blank=True)
    phone = models.CharField('Телефон', max_length=30, blank=True)

    class Meta:
        verbose_name = 'профиль пользователя'
        verbose_name_plural = 'профили пользователей'

    def __str__(self):
        return f'{self.user.get_username()} ({self.get_role_display()})'


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def create_profile(sender, instance, created, **kwargs):
    """Для каждого нового пользователя создаётся профиль; суперпользователь получает роль администратора."""
    if created:
        role = UserProfile.ROLE_ADMIN if instance.is_superuser else UserProfile.ROLE_VIEWER
        UserProfile.objects.create(user=instance, role=role)


class ActivityType(models.Model):
    """Вид деятельности в отчёте о движении денежных средств."""

    code = models.SlugField('Код', unique=True)
    name = models.CharField('Название', max_length=80)
    order = models.PositiveSmallIntegerField('Порядок', default=0)

    class Meta:
        ordering = ['order']
        verbose_name = 'вид деятельности'
        verbose_name_plural = 'виды деятельности'

    def __str__(self):
        return self.name


class Article(models.Model):
    """Статья движения денежных средств (справочник статей ДДС)."""

    IN, OUT = 'in', 'out'
    DIRECTIONS = [(IN, 'Поступление'), (OUT, 'Платёж')]

    name = models.CharField('Название', max_length=160)
    activity = models.ForeignKey(ActivityType, on_delete=models.PROTECT,
                                 related_name='articles', verbose_name='Вид деятельности')
    direction = models.CharField('Направление', max_length=3, choices=DIRECTIONS)
    order = models.PositiveSmallIntegerField('Порядок', default=0)
    is_active = models.BooleanField('Используется', default=True)

    class Meta:
        ordering = ['activity__order', 'direction', 'order', 'name']
        unique_together = [('name', 'direction')]
        verbose_name = 'статья ДДС'
        verbose_name_plural = 'статьи ДДС'

    def __str__(self):
        return self.name

    @property
    def sign(self):
        return 1 if self.direction == self.IN else -1


class Counterparty(models.Model):
    """Контрагент: поставщик, покупатель, банк, бюджет и др."""

    KINDS = [('supplier', 'Поставщик'), ('customer', 'Покупатель'), ('bank', 'Банк'),
             ('state', 'Бюджет и фонды'), ('other', 'Прочее')]

    name = models.CharField('Наименование', max_length=200, unique=True)
    kind = models.CharField('Тип', max_length=10, choices=KINDS, default='other')
    inn = models.CharField('ИНН', max_length=12, blank=True)
    is_active = models.BooleanField('Действует', default=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'контрагент'
        verbose_name_plural = 'контрагенты'

    def __str__(self):
        return self.name


class BankAccount(models.Model):
    """Расчётный счёт или касса предприятия."""

    name = models.CharField('Название', max_length=120, unique=True)
    bank_name = models.CharField('Банк', max_length=160, blank=True)
    opening_balance = models.DecimalField('Начальный остаток, руб.', max_digits=16,
                                          decimal_places=2, default=Decimal('0'))
    opening_date = models.DateField('Дата остатка')
    is_active = models.BooleanField('Открыт', default=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'счёт'
        verbose_name_plural = 'счета'

    def __str__(self):
        return self.name


class ImportBatch(models.Model):
    """Загрузка файла с платежами (CSV или XLSX)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
                             verbose_name='Загрузил')
    file = models.FileField('Файл', upload_to='imports/')
    rows_ok = models.PositiveIntegerField('Принято строк', default=0)
    rows_error = models.PositiveIntegerField('Отклонено строк', default=0)
    errors = models.TextField('Ошибки', blank=True)
    created_at = models.DateTimeField('Дата загрузки', auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'загрузка платежей'
        verbose_name_plural = 'загрузки платежей'

    def __str__(self):
        return f'Загрузка №{self.pk} от {self.created_at:%d.%m.%Y}'


class Payment(models.Model):
    """Движение денежных средств: фактическое или плановое (запланированный платёж)."""

    FACT, PLAN = 'fact', 'plan'
    STATUSES = [(FACT, 'Факт'), (PLAN, 'План')]

    date = models.DateField('Дата', db_index=True)
    account = models.ForeignKey(BankAccount, on_delete=models.PROTECT, related_name='payments',
                                verbose_name='Счёт')
    article = models.ForeignKey(Article, on_delete=models.PROTECT, related_name='payments',
                                verbose_name='Статья')
    counterparty = models.ForeignKey(Counterparty, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name='payments', verbose_name='Контрагент')
    amount = models.DecimalField('Сумма, руб.', max_digits=16, decimal_places=2)
    status = models.CharField('Статус', max_length=4, choices=STATUSES, default=FACT, db_index=True)
    comment = models.CharField('Назначение', max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, verbose_name='Внёс')
    batch = models.ForeignKey(ImportBatch, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name='payments', verbose_name='Загрузка')
    created_at = models.DateTimeField('Создан', auto_now_add=True)

    class Meta:
        ordering = ['-date', '-id']
        verbose_name = 'платёж'
        verbose_name_plural = 'платежи'

    def __str__(self):
        return f'{self.date:%d.%m.%Y} {self.article} {self.amount}'

    @property
    def signed_amount(self):
        return self.amount * self.article.sign


class Budget(models.Model):
    """Плановое значение по статье на месяц (бюджет движения денежных средств)."""

    article = models.ForeignKey(Article, on_delete=models.CASCADE, related_name='budgets',
                                verbose_name='Статья')
    year = models.PositiveSmallIntegerField('Год')
    month = models.PositiveSmallIntegerField('Месяц')
    amount = models.DecimalField('План, руб.', max_digits=16, decimal_places=2, default=Decimal('0'))

    class Meta:
        unique_together = [('article', 'year', 'month')]
        ordering = ['year', 'month', 'article']
        verbose_name = 'бюджетная строка'
        verbose_name_plural = 'бюджет'

    def __str__(self):
        return f'{self.article} {self.month:02d}.{self.year}'


class ForecastScenario(models.Model):
    """Сценарий прогноза: изменение поступлений и платежей относительно базового уровня."""

    name = models.CharField('Название', max_length=100, unique=True)
    inflow_change = models.DecimalField('Изменение поступлений, %', max_digits=6, decimal_places=2,
                                        default=Decimal('0'))
    outflow_change = models.DecimalField('Изменение платежей, %', max_digits=6, decimal_places=2,
                                         default=Decimal('0'))
    horizon = models.PositiveSmallIntegerField('Горизонт, мес.', default=3)
    description = models.CharField('Описание', max_length=255, blank=True)

    class Meta:
        ordering = ['id']
        verbose_name = 'сценарий прогноза'
        verbose_name_plural = 'сценарии прогноза'

    def __str__(self):
        return self.name


class AuditLog(models.Model):
    """Журнал действий пользователей (вход, изменения, выгрузки)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                             on_delete=models.SET_NULL, verbose_name='Пользователь')
    action = models.CharField('Действие', max_length=60)
    details = models.CharField('Подробности', max_length=255, blank=True)
    ip = models.GenericIPAddressField('IP-адрес', null=True, blank=True)
    created_at = models.DateTimeField('Время', auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'запись журнала'
        verbose_name_plural = 'журнал действий'

    def __str__(self):
        return f'{self.created_at:%d.%m.%Y %H:%M} {self.action}'


class Feedback(models.Model):
    """Обращение, отправленное через форму обратной связи."""

    name = models.CharField('Имя', max_length=100)
    email = models.EmailField('Электронная почта')
    subject = models.CharField('Тема', max_length=150)
    message = models.TextField('Сообщение')
    is_processed = models.BooleanField('Обработано', default=False)
    created_at = models.DateTimeField('Получено', auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'обращение'
        verbose_name_plural = 'обращения'

    def __str__(self):
        return f'{self.subject} — {self.name}'


class ContentPage(models.Model):
    """Текстовая страница публичной части сайта; абзацы разделяются пустой строкой."""

    slug = models.SlugField('Адрес', unique=True)
    title = models.CharField('Заголовок', max_length=160)
    summary = models.CharField('Краткое описание', max_length=255, blank=True)
    body = models.TextField('Текст')
    order = models.PositiveSmallIntegerField('Порядок в меню', default=0)
    in_menu = models.BooleanField('Показывать в меню', default=True)
    updated_at = models.DateTimeField('Изменено', auto_now=True)

    class Meta:
        ordering = ['order', 'title']
        verbose_name = 'страница'
        verbose_name_plural = 'страницы'

    def __str__(self):
        return self.title

    @property
    def paragraphs(self):
        return [p.strip() for p in self.body.split('\n\n') if p.strip()]
