from django.contrib import admin

from .models import Customer, Sale, SaleItem, SaleReturn


class SaleItemInline(admin.TabularInline):
    model = SaleItem
    extra = 0


@admin.register(Sale)
class SaleAdmin(admin.ModelAdmin):
    list_display = ("id", "organization", "branch", "created_at", "cashier", "total")
    list_filter = ("organization",)
    inlines = [SaleItemInline]


admin.site.register(Customer)
admin.site.register(SaleReturn)
