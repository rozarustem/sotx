from django import forms

from .i18n import translate


class TenantFormMixin:
    """Localizes labels and limits every foreign-key dropdown to the user's organization.

    Pass `request=` when constructing. `LABELS = {field: i18n_key}`.
    """

    LABELS: dict[str, str] = {}
    HINTS: dict[str, str] = {}

    def __init__(self, *args, request=None, lang: str | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = request
        self.org = getattr(request, "org", None)
        lang = lang or getattr(request, "lang", "uz")
        self.lang = lang
        for name, key in self.LABELS.items():
            if name in self.fields:
                self.fields[name].label = translate(key, lang)
        for name, form_field in self.fields.items():
            # Model help texts are English developer notes: show only translated hints.
            form_field.help_text = translate(self.HINTS[name], lang) if name in self.HINTS else ""
        for form_field in self.fields.values():
            if isinstance(form_field, forms.ModelChoiceField) and self.org is not None:
                model = form_field.queryset.model
                if any(f.name == "organization" for f in model._meta.fields):
                    form_field.queryset = form_field.queryset.filter(organization=self.org)
                if hasattr(form_field, "empty_label") and form_field.empty_label:
                    form_field.empty_label = "—"
            widget = form_field.widget
            if isinstance(widget, forms.TextInput | forms.NumberInput | forms.EmailInput):
                widget.attrs.setdefault("placeholder", form_field.label or "")
            if isinstance(widget, forms.DateInput):
                widget.input_type = "date"


class LocalizedFormMixin(TenantFormMixin):
    """Backwards-compatible name."""


class DateInput(forms.DateInput):
    input_type = "date"

    def format_value(self, value):
        return value.isoformat() if hasattr(value, "isoformat") else value
