from django.http import HttpResponse
from django.templatetags.static import static
from django.urls import path
from settings.urls import urlpatterns as core_urls


def release_probe(request):
    return HttpResponse(
        f'<link rel="stylesheet" href="{static("posts/index.css")}">'
        f'<script src="{static("posts/j-index.js")}"></script>'
    )


urlpatterns = [path("__release_probe__/", release_probe), *core_urls]
