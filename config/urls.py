from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path, re_path
from django.views.static import serve

from core import platform
from core import views as core
from finance import views as finance_views
from inventory.urls import product_urls, warehouse_urls
from sales.urls import customer_urls, pos_urls, report_urls

settings_urls = [
    path("", core.settings_view, name="settings"),
    *core.branch_crud.urls("branches"),
    *core.return_reason_crud.urls("return-reasons"),
    *finance_views.account_crud.urls("accounts"),
]

staff_urls = [
    path("", core.staff_list, name="staff_list"),
    path("new/", core.staff_edit, name="staff_new"),
    path("<int:pk>/edit/", core.staff_edit, name="staff_edit"),
]

platform_urls = [
    path("", platform.platform_list, name="platform_list"),
    path("new/", platform.platform_new, name="platform_new"),
    path("defaults/", platform.platform_defaults, name="platform_defaults"),
    path("defaults/save/", platform.platform_default_save, name="platform_default_save"),
    path("defaults/<int:pk>/delete/", platform.platform_default_delete, name="platform_default_delete"),
    path("defaults/apply/", platform.platform_defaults_apply, name="platform_defaults_apply"),
    path("<int:pk>/", platform.platform_edit, name="platform_edit"),
    path("<int:pk>/extend/<int:days>/", platform.platform_extend, name="platform_extend"),
    path("<int:pk>/toggle/", platform.platform_toggle, name="platform_toggle"),
    path("<int:pk>/users/<int:user_pk>/password/", platform.platform_reset_password, name="platform_password"),
]

urlpatterns = [
    path("admin/", admin.site.urls),
    path("platform/", include(platform_urls)),
    path("health/", core.health, name="health"),
    path("", core.dashboard, name="dashboard"),
    path("lang/<str:code>/", core.set_language, name="set_language"),
    path("branch/", core.switch_branch, name="switch_branch"),
    path("login/", auth_views.LoginView.as_view(template_name="login.html"),
         name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("pos/", include(pos_urls)),
    path("purchases/", include("purchasing.urls")),
    path("warehouse/", include(warehouse_urls)),
    path("products/", include(product_urls)),
    path("finance/", include("finance.urls")),
    path("customers/", include(customer_urls)),
    path("staff/", include(staff_urls)),
    path("reports/", include(report_urls)),
    path("settings/", include(settings_urls)),
]

if settings.SERVE_MEDIA:
    urlpatterns += [re_path(r"^media/(?P<path>.*)$", serve, {"document_root": settings.MEDIA_ROOT})]
