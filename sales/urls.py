from django.urls import path

from .views import customers, history, pos, reports

pos_urls = [
    path("", pos.pos, name="pos"),
    path("api/products/", pos.api_products, name="api_products"),
    path("api/checkout/", pos.api_checkout, name="api_checkout"),
    path("api/customers/", pos.api_customer_create, name="api_customer_create"),
    path("api/returnable/", pos.api_returnable, name="api_returnable"),
    path("api/return/", pos.api_return, name="api_return"),
    path("sales/", history.sale_list, name="sale_list"),
    path("sales/<int:pk>/receipt/", history.receipt, name="receipt"),
]

customer_urls = [
    path("", customers.customer_list, name="customer_list"),
    path("<int:pk>/pay/", customers.customer_pay, name="customer_pay"),
    path("export.xlsx", customers.customer_export, name="customer_export"),
    path("import/", customers.customer_import, name="customer_import"),
]

report_urls = [
    path("", reports.report, name="report"),
    path("export.xlsx", reports.report_excel, name="report_excel"),
]
