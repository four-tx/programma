"""Фильтры шаблонов для вывода денежных сумм и отклонений."""
from decimal import Decimal

from django import template

register = template.Library()


@register.filter
def money(value):
    """Сумма в рублях без копеек с пробелами между разрядами."""
    if value is None or value == '':
        return '—'
    return f'{Decimal(value):,.0f}'.replace(',', '\u00a0')


@register.filter
def mln(value):
    """Сумма в миллионах рублей с одним знаком после запятой."""
    if value is None:
        return '—'
    return f'{Decimal(value) / Decimal(1000000):,.1f}'.replace(',', '\u00a0').replace('.', ',')


@register.filter
def percent(value):
    """Процент с одним знаком; для неопределённого значения — тире."""
    if value is None:
        return '—'
    return f'{Decimal(value):+.1f}'.replace('.', ',') + '\u00a0%'


@register.filter
def tone(value):
    """CSS-класс по знаку числа: положительное, отрицательное или нулевое."""
    if value is None or value == 0:
        return 'zero'
    return 'pos' if value > 0 else 'neg'


@register.simple_tag
def delta(current, previous):
    """Изменение показателя к предыдущему периоду в процентах."""
    if not previous:
        return None
    return (Decimal(current) - Decimal(previous)) / Decimal(previous) * 100
