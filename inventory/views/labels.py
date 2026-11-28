"""Price labels: designs (templates), the visual designer, printing, and in-store barcodes for products."""
import json

from django.contrib import messages
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from core.barcodes import barcode_svg
from core.i18n import translate
from core.permissions import module_required

from .. import labels, selectors, services
from ..models import LabelTemplate, Product

SAMPLE_BARCODE = "4780000000017"


def _sample_values(request) -> dict:
    """Values shown in the designer: the first product with a barcode, otherwise an example."""
    product = selectors.label_sample_product(request.org)
    if product:
        return _values(request, product)
    return {"name": "Mahsulot nomi", "price": f"12 500 {translate('currency', request.lang)}",
            "barcode": SAMPLE_BARCODE, "barcode_svg": barcode_svg(SAMPLE_BARCODE), "sku": "A-101",
            "category": translate("category", request.lang), "unit": "dona", "shop": request.org.name,
            "branch": request.branch.name if request.branch else "", "image": "",
            "date": timezone.localdate().strftime("%d.%m.%Y")}


def _values(request, product: Product) -> dict:
    return labels.label_values(product=product, organization=request.org, branch=request.branch,
                               today=timezone.localdate(), currency=translate("currency", request.lang))


@module_required("products")
def label_list(request: HttpRequest) -> HttpResponse:
    templates = LabelTemplate.objects.filter(organization=request.org)
    without_barcode = selectors.products_without_barcode(request.org)
    return render(request, "inventory/label_list.html", {
        "templates": templates, "presets": labels.PRESETS, "sample": _sample_values(request),
        "without_barcode": without_barcode})


@module_required("products")
@require_POST
def label_new(request: HttpRequest) -> HttpResponse:
    """A new design, empty or copied from a ready-made one ("Shablon tanlang")."""
    template = services.create_label_template(request.org, preset_key=request.POST.get("preset", ""),
                                              default_name=translate("new_label", request.lang))
    return redirect("label_design", pk=template.pk)


@module_required("products")
def label_design(request: HttpRequest, pk: int) -> HttpResponse:
    template = get_object_or_404(LabelTemplate, pk=pk, organization=request.org)
    if request.method == "POST":  # JSON from static/js/labels.js
        try:
            data = json.loads(request.body or b"{}")
        except ValueError:
            return JsonResponse({"ok": False}, status=400)
        services.save_label_design(template, data if isinstance(data, dict) else {})
        return JsonResponse({"ok": True, "message": translate("saved", request.lang)})
    fields = [(key, translate(i18n_key, request.lang)) for key, i18n_key in labels.FIELDS.items()]
    return render(request, "inventory/label_design.html", {
        "template": template, "design": {
            "name": template.name, "width": float(template.width_mm), "height": float(template.height_mm),
            "elements": template.elements, "fields": dict(fields), "sample": _sample_values(request)},
        "fields": fields})


@module_required("products")
@require_POST
def label_delete(request: HttpRequest, pk: int) -> HttpResponse:
    get_object_or_404(LabelTemplate, pk=pk, organization=request.org).delete()
    messages.success(request, translate("deleted", request.lang))
    return redirect("label_list")


@module_required("products")
def label_print(request: HttpRequest) -> HttpResponse:
    """Choose a design and how many labels per product; a scanner can add products by barcode."""
    templates = LabelTemplate.objects.filter(organization=request.org)
    products = (Product.objects.filter(organization=request.org, is_active=True)
                .select_related("unit").order_by("name")[:1000])
    return render(request, "inventory/label_print.html", {
        "templates": templates, "products": products,
        "selected_template": request.GET.get("template", ""), "preset_product": request.GET.get("product", "")})


@module_required("products")
def label_sheet(request: HttpRequest) -> HttpResponse:
    """The print-ready page: one label per page at the design's exact size in millimetres."""
    template = get_object_or_404(LabelTemplate, pk=request.GET.get("template") or 0, organization=request.org)
    wanted: dict[int, int] = {}
    for key, value in request.GET.items():
        if key.startswith("q_") and key[2:].isdigit() and value.isdigit() and int(value) > 0:
            wanted[int(key[2:])] = min(int(value), 500)
    products = Product.objects.filter(organization=request.org, pk__in=wanted).select_related("category", "unit")
    sheet = []
    for product in products.order_by("name"):
        values = _values(request, product)
        sheet += [values] * wanted[product.pk]
    return render(request, "inventory/label_sheet.html", {"template": template, "labels": sheet[:2000]})


@module_required("products")
def barcode_image(request: HttpRequest) -> HttpResponse:
    """SVG bars for any code (the designer's live preview)."""
    return HttpResponse(barcode_svg(request.GET.get("code", "")[:64]), content_type="image/svg+xml")


@module_required("products")
@require_POST
def assign_barcodes(request: HttpRequest) -> HttpResponse:
    """In-store barcodes for one product (pk in POST) or for every product that has none."""
    products = Product.objects.filter(organization=request.org)
    if request.POST.get("product", "").isdigit():
        products = products.filter(pk=int(request.POST["product"]))
    count = services.assign_internal_barcodes(products)
    messages.success(request, f"{translate('barcodes_assigned', request.lang)}: {count}")
    back = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        back = "label_list"  # only our own pages: never redirect to another site
    return redirect(back)
