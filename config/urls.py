"""Every address of the site. Each module keeps its own URL lists; this file only mounts them."""
from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve

from core.urls import base_urls, platform_urls, settings_urls, staff_urls
from inventory.urls import product_urls, warehouse_urls
from sales.urls import customer_urls, pos_urls, report_urls

urlpatterns = [
    path("admin/", admin.site.urls),
    path("platform/", include(platform_urls)),
    *base_urls,
    path("pos/", include(pos_urls)),
    path("purchases/", include("purchasing.urls")),
    path("warehouse/", include(warehouse_urls)),
    path("products/", include(product_urls)),
    path("finance/", include("finance.urls")),
    path("customers/", include(customer_urls)),
    path("staff/", include(staff_urls)),
    path("reports/debts/", include("debts.urls")),
    path("reports/", include(report_urls)),
    path("settings/", include(settings_urls)),
]

if settings.SERVE_MEDIA:
    urlpatterns += [re_path(r"^media/(?P<path>.*)$", serve, {"document_root": settings.MEDIA_ROOT})]
