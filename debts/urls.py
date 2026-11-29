from django.urls import path

from . import views

urlpatterns = [
    path("", views.debt_report, name="debt_report"),
    path("open.json", views.open_debts, name="open_debts_api"),
]
