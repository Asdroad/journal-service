from django.shortcuts import render
from django.views.decorators.http import require_safe


@require_safe
def index(request):
    return render(request, "index.html")


def forbidden(request, exception):
    return render(request, "access/forbidden.html", status=403)


def csrf_failure(request, reason=""):
    return render(request, "access/csrf.html", status=403)
