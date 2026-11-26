"""Django admin: raw data access for the platform owner.

Shops must be created through the platform panel (/platform/new/): it also creates the owner login,
the first branch, its warehouse and cash accounts. The admin "add" button therefore redirects there.
"""
from django.conf import settings
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import Group
from django.shortcuts import redirect

from .models import Branch, Organization, ReturnReason, User

admin.site.site_header = f"{settings.BRAND_NAME} — admin"
admin.site.site_title = f"{settings.BRAND_NAME} admin"
admin.site.index_title = "Ma'lumotlar bazasi"
admin.site.site_url = "/platform/"

# Django permission groups are not used by this system (it has its own role permissions): hide them.
admin.site.unregister(Group)


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ("name", "phone", "plan", "paid_until", "is_active", "created_at")
    list_filter = ("plan", "is_active")
    search_fields = ("name", "phone", "inn", "note")
    list_editable = ("plan", "paid_until", "is_active")

    def add_view(self, request, form_url="", extra_context=None):
        return redirect("platform_new")


@admin.register(User)
class PosUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (("POS", {"fields": ("organization", "role", "branch", "permissions",
                                                            "phone", "language")}),)
    list_display = ("username", "first_name", "organization", "role", "is_active")
    list_filter = ("role", "is_active", "organization")


admin.site.register(Branch)
admin.site.register(ReturnReason)
