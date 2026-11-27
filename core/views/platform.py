"""Platform owner panel: the only place where shops (organizations) and their owner logins are created.

There is no public sign-up: a shop gets access when the platform owner sells it a licence.
"""
import secrets
from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from inventory.models import Product, Warehouse
from sales.models import Customer, Sale

from ..forms_admin import PlatformSettingsForm, ShopCreateForm, ShopEditForm
from ..i18n import translate
from ..models import Branch, DefaultItem, Organization, PlatformSettings, User
from ..services import apply_defaults, register_organization


def platform_owner_required(view):
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not request.user.is_superuser:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapper


@platform_owner_required
def platform_list(request: HttpRequest) -> HttpResponse:
    today = timezone.localdate()
    shops = Organization.objects.annotate(users_count=Count("users", distinct=True)).order_by("-created_at")
    query = request.GET.get("q", "").strip()
    if query:
        shops = shops.filter(Q(name__icontains=query) | Q(phone__icontains=query) | Q(note__icontains=query))
    state = request.GET.get("state")
    if state == "expired":
        shops = shops.filter(paid_until__lt=today)
    elif state == "soon":
        shops = shops.filter(paid_until__gte=today, paid_until__lte=today + timedelta(days=7))
    elif state == "blocked":
        shops = shops.filter(is_active=False)
    owners = {u.organization_id: u for u in User.objects.filter(role=User.Role.OWNER).order_by("-pk")}
    branches = dict(Branch.objects.values_list("organization").annotate(n=Count("pk")))
    stats = {
        "total": Organization.objects.count(),
        "active": Organization.objects.filter(is_active=True, paid_until__gte=today).count(),
        "expired": Organization.objects.filter(paid_until__lt=today).count(),
        "blocked": Organization.objects.filter(is_active=False).count(),
    }
    context = {"shops": shops, "owners": owners, "stats": stats, "branches": branches, "q": query,
               "state": state or ""}
    return render(request, "platform/list.html", context)


@platform_owner_required
def platform_new(request: HttpRequest) -> HttpResponse:
    form = ShopCreateForm(request.POST or None, lang=request.lang)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        owner = register_organization(org_name=data["org_name"], username=data["username"],
                                      password=data["password"], first_name=data["first_name"],
                                      phone=data["phone"], language=request.lang)
        Organization.objects.filter(pk=owner.organization_id).update(
            plan=data["plan"], paid_until=data["paid_until"], note=data["note"])
        # Show the credentials once so they can be handed to the customer.
        return render(request, "platform/created.html", {"shop": owner.organization, "username": data["username"],
                                                         "password": data["password"]})
    return render(request, "platform/form.html", {"form": form})


@platform_owner_required
def platform_edit(request: HttpRequest, pk: int) -> HttpResponse:
    shop = get_object_or_404(Organization, pk=pk)
    owner = User.objects.filter(organization=shop, role=User.Role.OWNER).order_by("pk").first()
    form = ShopEditForm(request.POST or None, instance=shop, owner=owner, lang=request.lang)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            form.save()
        messages.success(request, f"{translate('saved', request.lang)}: {shop.name}")
        return redirect("platform_edit", pk=pk)
    users = User.objects.filter(organization=shop).select_related("branch").order_by("role", "username")
    context = {"form": form, "shop": shop, "users": users, "owner": owner,
               "stats": shop_stats(shop), "branches": Branch.objects.filter(organization=shop),
               # A freshly generated password is shown exactly once, right after the reset.
               "new_credentials": request.session.pop("new_credentials", None)}
    return render(request, "platform/form.html", context)


def shop_stats(shop: Organization) -> dict:
    since = timezone.now() - timedelta(days=30)
    sales = Sale.objects.filter(organization=shop)
    recent = sales.filter(created_at__gte=since).aggregate(total=Sum("total"), count=Count("id"))
    last = sales.order_by("-created_at").values_list("created_at", flat=True).first()
    return {
        "branches": Branch.objects.filter(organization=shop).count(),
        "warehouses": Warehouse.objects.filter(organization=shop).count(),
        "products": Product.objects.filter(organization=shop, is_active=True).count(),
        "customers": Customer.objects.filter(organization=shop).count(),
        "sales_30": recent["total"] or 0, "sales_30_count": recent["count"] or 0, "last_sale": last,
    }


@platform_owner_required
@require_POST
def platform_extend(request: HttpRequest, pk: int, days: int) -> HttpResponse:
    """One-click renewal: adds days from today or from the current end date, whichever is later."""
    shop = get_object_or_404(Organization, pk=pk)
    start = max(shop.paid_until or timezone.localdate(), timezone.localdate())
    shop.paid_until = start + timedelta(days=days)
    shop.save(update_fields=["paid_until"])
    messages.success(request, f"{shop.name}: {translate('paid_until', request.lang)} {shop.paid_until:%d.%m.%Y}")
    return redirect(request.POST.get("next") or "platform_list")


@platform_owner_required
@require_POST
def platform_toggle(request: HttpRequest, pk: int) -> HttpResponse:
    shop = get_object_or_404(Organization, pk=pk)
    shop.is_active = not shop.is_active
    shop.save(update_fields=["is_active"])
    messages.success(request, f"{shop.name}: {translate('active' if shop.is_active else 'blocked', request.lang)}")
    return redirect("platform_list")


@platform_owner_required
@require_POST
def platform_reset_password(request: HttpRequest, pk: int, user_pk: int) -> HttpResponse:
    """Give a user a new password. Old passwords are stored as hashes and can never be shown, so a
    forgotten password is replaced: typed by the platform owner, or generated when left empty."""
    user = get_object_or_404(User, pk=user_pk, organization_id=pk)
    password = request.POST.get("password", "").strip() or generate_password()
    try:
        validate_password(password, user)
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    else:
        user.set_password(password)
        user.save(update_fields=["password"])
        request.session["new_credentials"] = {"username": user.username, "password": password}
    return redirect("platform_edit", pk=pk)


def generate_password(length: int = 10) -> str:
    """Easy to dictate over the phone: no look-alike characters (0/O, 1/l/I)."""
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))


# ---------- starter lists and platform-wide values for new shops ----------

DEFAULT_SECTIONS = [(DefaultItem.Kind.UNIT, "units"), (DefaultItem.Kind.RETURN_REASON, "return_reasons"),
                    (DefaultItem.Kind.MOVEMENT_REASON, "reasons"), (DefaultItem.Kind.CATEGORY, "categories")]


@platform_owner_required
def platform_defaults(request: HttpRequest) -> HttpResponse:
    settings_form = PlatformSettingsForm(request.POST or None, instance=PlatformSettings.load(), lang=request.lang)
    if request.method == "POST" and settings_form.is_valid():
        settings_form.save()
        messages.success(request, translate("saved", request.lang))
        return redirect("platform_defaults")
    sections = [(kind, label, DefaultItem.objects.filter(kind=kind)) for kind, label in DEFAULT_SECTIONS]
    return render(request, "platform/defaults.html", {"form": settings_form, "sections": sections,
                                                      "shops_count": Organization.objects.count()})


@platform_owner_required
@require_POST
def platform_default_save(request: HttpRequest) -> HttpResponse:
    """Add a starter item, or rename / update one when `pk` is posted."""
    kind = request.POST.get("kind")
    name = request.POST.get("name", "").strip()
    if kind not in DefaultItem.Kind.values or not name:
        messages.error(request, translate("name", request.lang) + " ✕")
        return redirect("platform_defaults")
    item = DefaultItem.objects.filter(pk=request.POST.get("pk") or 0, kind=kind).first() or DefaultItem(kind=kind)
    if DefaultItem.objects.filter(kind=kind, name__iexact=name).exclude(pk=item.pk).exists():
        messages.error(request, f"{name}: {translate('already_exists', request.lang)}")
        return redirect("platform_defaults")
    item.name = name
    item.returns_to_stock = request.POST.get("returns_to_stock") == "on" if kind == DefaultItem.Kind.RETURN_REASON \
        else True
    item.save()
    messages.success(request, f"{translate('saved', request.lang)}: {name}")
    return redirect("platform_defaults")


@platform_owner_required
@require_POST
def platform_default_delete(request: HttpRequest, pk: int) -> HttpResponse:
    """Removing a starter item affects only shops created later; existing shops keep their copy."""
    DefaultItem.objects.filter(pk=pk).delete()
    messages.success(request, translate("deleted", request.lang))
    return redirect("platform_defaults")


@platform_owner_required
@require_POST
def platform_defaults_apply(request: HttpRequest) -> HttpResponse:
    """Copy missing starter items into every existing shop (nothing is removed or renamed)."""
    added = sum(apply_defaults(org) for org in Organization.objects.all())
    messages.success(request, f"{translate('defaults_applied', request.lang)}: +{added}")
    return redirect("platform_defaults")
