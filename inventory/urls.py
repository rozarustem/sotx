from django.urls import path

from .views import counts, excel, labels, products, stock, transfers

product_urls = [
    path("", products.product_list, name="product_list"),
    path("new/", products.product_edit, name="product_new"),
    path("<int:pk>/edit/", products.product_edit, name="product_edit"),
    path("<int:pk>/movements/", products.product_movements, name="product_movements"),
    path("api/lookup/", products.api_lookup, name="api_lookup"),
    path("export.xlsx", excel.product_export, name="product_export"),
    path("template.xlsx", excel.product_template, name="product_template"),
    path("import/", excel.product_import, name="product_import"),
    *products.category_crud.urls("categories"),
    *products.unit_crud.urls("units"),
    path("labels/", labels.label_list, name="label_list"),
    path("labels/new/", labels.label_new, name="label_new"),
    path("labels/<int:pk>/", labels.label_design, name="label_design"),
    path("labels/<int:pk>/delete/", labels.label_delete, name="label_delete"),
    path("labels/print/", labels.label_print, name="label_print"),
    path("labels/sheet/", labels.label_sheet, name="label_sheet"),
    path("barcode.svg", labels.barcode_image, name="barcode_image"),
    path("barcodes/assign/", labels.assign_barcodes, name="assign_barcodes"),
]

warehouse_urls = [
    path("", stock.stock_list, name="stock_list"),
    path("export.xlsx", excel.stock_export, name="stock_export"),
    *stock.warehouse_crud.urls("warehouses"),
    *stock.reason_crud.urls("reasons"),
    path("transfers/", transfers.transfer_list, name="transfer_list"),
    path("transfers/new/", transfers.transfer_new, name="transfer_new"),
    path("transfers/<int:pk>/", transfers.transfer_detail, name="transfer_detail"),
    path("transfers/<int:pk>/complete/", transfers.transfer_complete, name="transfer_complete"),
    path("inventory/", counts.inventory_list, name="inventory_list"),
    path("inventory/<int:pk>/", counts.inventory_detail, name="inventory_detail"),
    path("inventory/<int:pk>/export.xlsx", excel.inventory_export, name="inventory_export"),
    path("inventory/<int:pk>/import/", excel.inventory_import, name="inventory_import"),
]
