from django.urls import path

from . import views

urlpatterns = [
    path("", views.finance, name="finance"),
    path("move/", views.move, name="money_move"),
    path("cash/<direction>/", views.cash, name="money_cash"),
]
