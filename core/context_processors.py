from django.conf import settings
from django.urls import reverse

from .i18n import DEFAULT_LANG, translate

# (module, url name, label key, icon) - icon = SVG path data (24x24, stroke)
MENU = [
    ("dashboard", "dashboard", "dashboard", "M3 12l9-8 9 8M5 10v10h5v-6h4v6h5V10"),
    ("pos", "pos", "pos", "M3 4h2l2.4 11h11.2L21 7H7M9 20a1 1 0 100-2 1 1 0 000 2zm9 0a1 1 0 100-2 1 1 0 000 2z"),
    ("purchases", "purchase_list", "purchases", "M20 7H4l1 13h14l1-13zM9 7V5a3 3 0 016 0v2"),
    ("warehouse", "stock_list", "warehouse", "M3 9l9-5 9 5v11H3V9zm4 11v-6h10v6M7 17h10"),
    ("products", "product_list", "products", "M4 7l8-4 8 4-8 4-8-4zm0 0v10l8 4 8-4V7M12 11v10"),
    ("finance", "finance", "finance", "M3 6h18v12H3zM3 10h18M7 15h3"),
    ("customers", "customer_list", "customers", "M16 19v-1a4 4 0 00-4-4H6a4 4 0 00-4 4v1M9 10a3 3 0 100-6 3 3 0 000 6zm13 9v-1a4 4 0 00-3-3.9M16 4.1a3 3 0 010 5.8"),
    ("staff", "staff_list", "staff", "M20 21v-2a4 4 0 00-4-4H8a4 4 0 00-4 4v2M12 11a4 4 0 100-8 4 4 0 000 8z"),
    ("reports", "report", "reports", "M4 20V10m6 10V4m6 16v-7m4 7H2"),
    ("settings", "settings", "settings", "M12 15a3 3 0 100-6 3 3 0 000 6zM19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 11-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 110-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z"),
]


def store(request):
    lang = getattr(request, "lang", DEFAULT_LANG)
    context = {"lang": lang, "languages": settings.SUPPORTED_LANGUAGES, "brand": settings.BRAND_NAME,
               "org": getattr(request, "org", None), "store": getattr(request, "org", None),
               "current_branch": getattr(request, "branch", None),
               "user_branches": getattr(request, "branches", [])}
    user = getattr(request, "user", None)
    if context["org"] and context["org"].can_work and user and user.is_authenticated:
        path = request.path
        menu = []
        for module, url_name, label, icon in MENU:
            if not (user.can_open_reports if module == "reports" else user.can(module)):
                continue
            url = reverse(url_name)
            active = path == "/" if module == "dashboard" else path.startswith(f"/{module}/")
            menu.append({"url": url, "label": translate(label, lang), "icon": icon, "active": active})
        context["menu"] = menu
    return context
