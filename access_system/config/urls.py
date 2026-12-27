from django.urls import include, path

from . import views

urlpatterns = [
    path("", views.index, name="index"),
    path("", include("accounts.urls")),
]

handler403 = "config.views.forbidden"
