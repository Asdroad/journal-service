from django.urls import include, path

urlpatterns = [
    path("", include("accounts.urls")),
    path("", include("website.urls")),
]

handler403 = "website.errors.forbidden"
handler404 = "website.errors.not_found"
handler500 = "website.errors.crashed"
