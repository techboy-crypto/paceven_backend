def build_media_url(request, field_file):
    """Return an absolute URL for an ImageField/FileField when present."""
    if not field_file:
        return None
    url = field_file.url
    return request.build_absolute_uri(url) if request else url
