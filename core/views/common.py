"""Helpers shared by the core views."""


def home_for(user) -> str:
    """First page the user is allowed to open."""
    for module, url_name in (("dashboard", "dashboard"), ("pos", "pos"), ("purchases", "purchase_list"),
                             ("warehouse", "stock_list"), ("products", "product_list")):
        if user.can(module):
            return url_name
    return "customer_list"
