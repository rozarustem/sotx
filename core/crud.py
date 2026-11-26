"""Generic tenant-scoped list / create / edit / delete for simple reference tables.

    views = Crud(model=Supplier, form=SupplierForm, module="purchases", ...)
    path("suppliers/", views.list_view, ...)
"""
from collections.abc import Callable
from dataclasses import dataclass, field

from django.contrib import messages
from django.db.models import ProtectedError, Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path
from django.views.decorators.http import require_POST

from .i18n import translate
from .permissions import module_required


@dataclass
class Column:
    label: str                      # i18n key
    value: Callable | str           # attribute name or callable(obj, request) -> display value
    css: str = ""


@dataclass
class Crud:
    model: type
    form: type
    module: str
    url_name: str                   # base url name: <url_name>_list, _new, _edit, _delete
    title: str                      # i18n key for the page title
    new_label: str                  # i18n key for the "add" button
    columns: list[Column] = field(default_factory=list)
    search_fields: tuple[str, ...] = ("name",)
    tabs: str = ""                  # optional template with section tabs
    hint: str = ""                  # optional i18n key shown above the form
    row_extra: str = ""             # optional template rendered in each row's action cell (gets `obj`)
    extra_context: Callable | None = None  # callable(request) -> dict merged into the list context
    queryset: Callable | None = None
    on_create: Callable | None = None  # hook(request, obj) after a new object is saved

    def get_queryset(self, request):
        if self.queryset:
            return self.queryset(request)
        return self.model.objects.filter(organization=request.org)

    def _rows(self, request, objects):
        rows = []
        for obj in objects:
            cells = []
            for col in self.columns:
                value = col.value(obj, request) if callable(col.value) else getattr(obj, col.value)
                cells.append((value, col.css))
            rows.append((obj, cells))
        return rows

    # --- views (wrapped with the module permission in __post_init__) ---
    def _list(self, request: HttpRequest) -> HttpResponse:
        objects = self.get_queryset(request)
        query = request.GET.get("q", "").strip()
        if query and self.search_fields:
            condition = Q()
            for name in self.search_fields:
                condition |= Q(**{f"{name}__icontains": query})
            objects = objects.filter(condition)
        context = {"crud": self, "rows": self._rows(request, objects[:500]), "q": query,
                   "headers": [(c.label, c.css) for c in self.columns]}
        if self.extra_context:
            context.update(self.extra_context(request))
        return render(request, "crud/list.html", context)

    def _edit(self, request: HttpRequest, pk: int | None = None) -> HttpResponse:
        obj = get_object_or_404(self.get_queryset(request), pk=pk) if pk else None
        form = self.form(request.POST or None, request.FILES or None, instance=obj, request=request)
        if request.method == "POST" and form.is_valid():
            is_new = obj is None
            saved = form.save(commit=False)
            saved.organization = request.org
            saved.save()
            form.save_m2m()
            if is_new and self.on_create:
                self.on_create(request, saved)
            messages.success(request, f"{translate('saved', request.lang)}: {saved}")
            return redirect(f"{self.url_name}_list")
        return render(request, "crud/form.html", {"crud": self, "form": form, "obj": obj})

    def _delete(self, request: HttpRequest, pk: int) -> HttpResponse:
        obj = get_object_or_404(self.get_queryset(request), pk=pk)
        try:
            obj.delete()
            messages.success(request, translate("deleted", request.lang))
        except ProtectedError:
            messages.error(request, translate("cannot_delete", request.lang))
        return redirect(f"{self.url_name}_list")

    def __post_init__(self):
        guard = module_required(self.module)
        self.list_view = guard(self._list)
        self.edit_view = guard(self._edit)
        self.delete_view = guard(require_POST(self._delete))

    def urls(self, prefix: str):
        return [
            path(f"{prefix}/", self.list_view, name=f"{self.url_name}_list"),
            path(f"{prefix}/new/", self.edit_view, name=f"{self.url_name}_new"),
            path(f"{prefix}/<int:pk>/edit/", self.edit_view, name=f"{self.url_name}_edit"),
            path(f"{prefix}/<int:pk>/delete/", self.delete_view, name=f"{self.url_name}_delete"),
        ]
