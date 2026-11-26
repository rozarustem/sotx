from django.urls import path

from . import views

pos_urls = [
    path("", views.pos, name="pos"),
    path("api/products/", views.api_products, name="api_products"),
    path("api/checkout/", views.api_checkout, name="api_checkout"),
    path("api/customers/", views.api_customer_create, name="api_customer_create"),
    path("api/returnable/", views.api_returnable, name="api_returnable"),
    path("api/return/", views.api_return, name="api_return"),
    path("sales/", views.sale_list, name="sale_list"),
    path("sales/<int:pk>/receipt/", views.receipt, name="receipt"),
]

customer_urls = [
    path("", views.customer_list, name="customer_list"),
    path("<int:pk>/pay/", views.customer_pay, name="customer_pay"),
    path("export.xlsx", views.customer_export, name="customer_export"),
    path("import/", views.customer_import, name="customer_import"),
]


report_urls = [
    path("", views.report, name="report"),
    path("export.xlsx", views.report_excel, name="report_excel"),
]
