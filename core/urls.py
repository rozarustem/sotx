from django.contrib.auth import views as auth_views
from django.urls import path

from finance.views import account_crud

from .views import dashboard, platform, shop_settings, staff, system

base_urls = [
    path("health/", system.health, name="health"),
    path("", dashboard.dashboard, name="dashboard"),
    path("lang/<str:code>/", system.set_language, name="set_language"),
    path("branch/", system.switch_branch, name="switch_branch"),
    path("login/", auth_views.LoginView.as_view(template_name="login.html"), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
]

settings_urls = [
    path("", shop_settings.settings_view, name="settings"),
    *shop_settings.branch_crud.urls("branches"),
    *shop_settings.return_reason_crud.urls("return-reasons"),
    *account_crud.urls("accounts"),
]

staff_urls = [
    path("", staff.staff_list, name="staff_list"),
    path("new/", staff.staff_edit, name="staff_new"),
    path("<int:pk>/edit/", staff.staff_edit, name="staff_edit"),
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
