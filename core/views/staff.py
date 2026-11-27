"""Employees: list, create / edit, role and module permissions."""
from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from ..forms_admin import StaffForm
from ..i18n import translate
from ..models import ROLE_PRESETS, User
from ..permissions import module_required


@module_required("staff")
def staff_list(request: HttpRequest) -> HttpResponse:
    users = (User.objects.filter(organization=request.org).select_related("branch")
             .prefetch_related("registers").order_by("-is_active", "role"))
    return render(request, "staff/list.html", {"users": users})


@module_required("staff")
def staff_edit(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    employee = get_object_or_404(User, pk=pk, organization=request.org) if pk else None
    form = StaffForm(request.POST or None, instance=employee, request=request)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        messages.success(request, f"{translate('saved', request.lang)}: {saved.display_name}")
        return redirect("staff_list")
    return render(request, "staff/form.html", {"form": form, "employee": employee, "presets": ROLE_PRESETS})
