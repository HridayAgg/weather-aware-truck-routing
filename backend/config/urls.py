from django.conf import settings
from django.urls import include, path, re_path
from django.views.generic import RedirectView

from routing.api.views import spa_index

app_urls = [
    path("api/", include("routing.api.urls")),
    # Everything else is the single-page app (client-side routes).
    re_path(r"^(?!api/).*$", spa_index),
]

# URL_PREFIX (for example "/haulsafe") mounts everything under a sub-path; empty serves at the root.
_prefix = settings.URL_PREFIX.strip("/")
if _prefix:
    urlpatterns = [
        path("", RedirectView.as_view(url=f"/{_prefix}/", query_string=True)),
        path(_prefix, RedirectView.as_view(url=f"/{_prefix}/", query_string=True)),
        path(f"{_prefix}/", include(app_urls)),
    ]
else:
    urlpatterns = app_urls
