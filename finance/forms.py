"""Формы ввода данных."""
from datetime import date

from django import forms
from django.contrib.auth import get_user_model

from .models import (Article, BankAccount, Counterparty, ContentPage, Feedback, ForecastScenario,
                     Payment, UserProfile)

User = get_user_model()


class StyledMixin:
    """Добавляет CSS-классы полям формы."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs['class'] = 'check'
            else:
                widget.attrs['class'] = 'field'


class DateInput(forms.DateInput):
    input_type = 'date'

    def __init__(self, **kwargs):
        super().__init__(format='%Y-%m-%d', **kwargs)


class PaymentForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Payment
        fields = ['date', 'account', 'article', 'counterparty', 'amount', 'status', 'comment']
        widgets = {'date': DateInput()}

    def clean_amount(self):
        amount = self.cleaned_data['amount']
        if amount <= 0:
            raise forms.ValidationError('Сумма должна быть больше нуля. Направление определяет статья.')
        return amount

    def clean(self):
        cleaned = super().clean()
        article, day, status = cleaned.get('article'), cleaned.get('date'), cleaned.get('status')
        if article and not article.is_active:
            self.add_error('article', 'Статья отключена и не может использоваться.')
        if day and status == Payment.FACT and day > date.today():
            self.add_error('date', 'Фактический платёж не может быть датирован будущим числом. '
                                   'Для будущих платежей выберите статус «План».')
        return cleaned


class PaymentFilterForm(StyledMixin, forms.Form):
    date_from = forms.DateField(label='С', required=False, widget=DateInput())
    date_to = forms.DateField(label='По', required=False, widget=DateInput())
    article = forms.ModelChoiceField(Article.objects.all(), label='Статья', required=False)
    counterparty = forms.ModelChoiceField(Counterparty.objects.all(), label='Контрагент', required=False)
    status = forms.ChoiceField(label='Статус', required=False, choices=[('', 'Любой')] + Payment.STATUSES)


class ImportForm(StyledMixin, forms.Form):
    file = forms.FileField(label='Файл CSV или XLSX')

    def clean_file(self):
        f = self.cleaned_data['file']
        if f.size > 5 * 1024 * 1024:
            raise forms.ValidationError('Размер файла не должен превышать 5 МБ.')
        return f


class PeriodForm(StyledMixin, forms.Form):
    date_from = forms.DateField(label='С месяца', widget=DateInput())
    date_to = forms.DateField(label='По месяц', widget=DateInput())

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get('date_from'), cleaned.get('date_to')
        if start and end and start > end:
            raise forms.ValidationError('Начало периода позже его окончания.')
        if start and end and (end.year - start.year) * 12 + end.month - start.month >= 24:
            raise forms.ValidationError('Период не должен превышать 24 месяцев.')
        return cleaned


class FeedbackForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Feedback
        fields = ['name', 'email', 'subject', 'message']
        widgets = {'message': forms.Textarea(attrs={'rows': 5})}


class UserCreateForm(StyledMixin, forms.ModelForm):
    role = forms.ChoiceField(label='Роль', choices=UserProfile.ROLES)
    password = forms.CharField(label='Пароль', widget=forms.PasswordInput, min_length=8)

    class Meta:
        model = User
        fields = ['username', 'last_name', 'first_name', 'email']

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data['password'])
        user.save()
        user.profile.role = self.cleaned_data['role']
        user.profile.save()
        return user


class UserEditForm(StyledMixin, forms.ModelForm):
    role = forms.ChoiceField(label='Роль', choices=UserProfile.ROLES)
    new_password = forms.CharField(label='Новый пароль (необязательно)', required=False,
                                   widget=forms.PasswordInput, min_length=8)

    class Meta:
        model = User
        fields = ['last_name', 'first_name', 'email', 'is_active']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['role'].initial = self.instance.profile.role

    def save(self, commit=True):
        user = super().save(commit=False)
        if self.cleaned_data['new_password']:
            user.set_password(self.cleaned_data['new_password'])
        user.save()
        user.profile.role = self.cleaned_data['role']
        user.profile.save()
        return user


class ProfileForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = UserProfile
        fields = ['position', 'phone']


def model_form(model_class, field_names):
    """Фабрика форм для справочников панели администратора."""
    meta = type('Meta', (), {'model': model_class, 'fields': field_names})
    return type(f'{model_class.__name__}Form', (StyledMixin, forms.ModelForm), {'Meta': meta})


ArticleForm = model_form(Article, ['name', 'activity', 'direction', 'order', 'is_active'])
CounterpartyForm = model_form(Counterparty, ['name', 'kind', 'inn', 'is_active'])
AccountForm = model_form(BankAccount, ['name', 'bank_name', 'opening_balance', 'opening_date', 'is_active'])
ScenarioForm = model_form(ForecastScenario, ['name', 'inflow_change', 'outflow_change', 'horizon', 'description'])
ContentPageForm = model_form(ContentPage, ['slug', 'title', 'summary', 'body', 'order', 'in_menu'])
ContentPageForm.base_fields['body'].widget = forms.Textarea(attrs={'rows': 12})
