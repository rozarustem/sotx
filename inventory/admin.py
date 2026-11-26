from django.contrib import admin

from .models import Category, Product, StockMovement, Warehouse


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "barcode", "price", "is_active")
    search_fields = ("name", "barcode")
    list_filter = ("organization",)


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = ("created_at", "product", "warehouse", "kind", "quantity", "balance_after", "user")
    list_filter = ("kind",)


admin.site.register(Category)
admin.site.register(Warehouse)
