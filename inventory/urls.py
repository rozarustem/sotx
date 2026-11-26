from django.urls import path

from . import views

product_urls = [
    path("", views.product_list, name="product_list"),
    path("new/", views.product_edit, name="product_new"),
    path("<int:pk>/edit/", views.product_edit, name="product_edit"),
    path("<int:pk>/movements/", views.product_movements, name="product_movements"),
    path("api/lookup/", views.api_lookup, name="api_lookup"),
    path("export.xlsx", views.product_export, name="product_export"),
    path("template.xlsx", views.product_template, name="product_template"),
    path("import/", views.product_import, name="product_import"),
    *views.category_crud.urls("categories"),
    *views.unit_crud.urls("units"),
]

warehouse_urls = [
    path("", views.stock_list, name="stock_list"),
    path("export.xlsx", views.stock_export, name="stock_export"),
    *views.warehouse_crud.urls("warehouses"),
    *views.reason_crud.urls("reasons"),
    path("transfers/", views.transfer_list, name="transfer_list"),
    path("transfers/new/", views.transfer_new, name="transfer_new"),
    path("transfers/<int:pk>/", views.transfer_detail, name="transfer_detail"),
    path("transfers/<int:pk>/complete/", views.transfer_complete, name="transfer_complete"),
    path("inventory/", views.inventory_list, name="inventory_list"),
    path("inventory/<int:pk>/", views.inventory_detail, name="inventory_detail"),
    path("inventory/<int:pk>/export.xlsx", views.inventory_export, name="inventory_export"),
    path("inventory/<int:pk>/import/", views.inventory_import, name="inventory_import"),
]
