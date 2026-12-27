"""Маршруты приложения."""
from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy

from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('contacts/', views.contacts, name='contacts'),
    path('sitemap/', views.sitemap, name='sitemap'),
    path('login/', views.SiteLoginView.as_view(), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('password/', auth_views.PasswordChangeView.as_view(
        template_name='registration/password_change.html', success_url=reverse_lazy('profile')), name='password'),
    path('cabinet/', views.cabinet, name='cabinet'),
    path('cabinet/payments/', views.payments, name='payments'),
    path('cabinet/payments/new/', views.payment_edit, name='payment_new'),
    path('cabinet/payments/<int:pk>/', views.payment_edit, name='payment_edit'),
    path('cabinet/payments/<int:pk>/delete/', views.payment_delete, name='payment_delete'),
    path('cabinet/odds/', views.odds, name='odds'),
    path('cabinet/planfact/', views.planfact, name='planfact'),
    path('cabinet/forecast/', views.forecast, name='forecast'),
    path('cabinet/indicators/', views.indicators, name='indicators'),
    path('cabinet/calendar/', views.calendar_view, name='calendar'),
    path('cabinet/abc/', views.abc, name='abc'),
    path('cabinet/counterparty/<int:pk>/', views.counterparty_detail, name='counterparty'),
    path('cabinet/import/', views.import_view, name='import'),
    path('cabinet/profile/', views.profile, name='profile'),
    path('panel/', views.panel, name='panel'),
    path('panel/users/', views.users, name='users'),
    path('panel/users/new/', views.user_edit, name='user_new'),
    path('panel/users/<int:pk>/', views.user_edit, name='user_edit'),
    path('panel/budget/', views.budget, name='budget'),
    path('panel/reconcile/', views.reconcile_view, name='reconcile'),
    path('panel/audit/', views.audit_log, name='audit'),
    path('panel/feedback/', views.feedback_list, name='feedback_list'),
    path('panel/batches/', views.batches, name='batches'),
    path('panel/ref/<slug:key>/', views.crud_list, name='crud_list'),
    path('panel/ref/<slug:key>/new/', views.crud_edit, name='crud_new'),
    path('panel/ref/<slug:key>/<int:pk>/', views.crud_edit, name='crud_edit'),
    path('panel/ref/<slug:key>/<int:pk>/delete/', views.crud_delete, name='crud_delete'),
    path('<slug:slug>/', views.content_page, name='page'),
]
