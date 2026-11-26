def pick(queryset, raw_pk):
    """Return the object with this pk from the (already tenant-scoped) queryset, or None.

    Form values arrive as strings and may be empty or garbage: never let them reach the DB as a pk.
    """
    value = str(raw_pk or "").strip()
    return queryset.filter(pk=int(value)).first() if value.isdigit() else None
