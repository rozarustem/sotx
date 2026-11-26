from django.urls import path

from . import views

urlpatterns = [
    path("", views.purchase_list, name="purchase_list"),
    path("new/", views.purchase_new, name="purchase_new"),
    path("<int:pk>/", views.purchase_detail, name="purchase_detail"),
    path("<int:pk>/receive/", views.purchase_receive, name="purchase_receive"),
    path("<int:pk>/delete/", views.purchase_delete, name="purchase_delete"),
    *views.supplier_crud.urls("suppliers"),
    path("suppliers/<int:pk>/pay/", views.supplier_pay, name="supplier_pay"),
]
