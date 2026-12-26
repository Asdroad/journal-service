"""Ответы на ошибки: сайту — страница по-русски, программам (/api/) — JSON."""

from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.template.loader import render_to_string

from journals.vak import VakNotLoaded
from journals.whitelist import SourceUnavailable


def _api_error(request, text: str, status: int):
    if request.path.startswith("/api/"):
        return JsonResponse({"error": text}, status=status, json_dumps_params={"ensure_ascii": False})
    return None


class SourceErrorsMiddleware:
    """Источник не ответил или не загружен — это не поломка сайта, а 503 с объяснением."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, error):
        if isinstance(error, SourceUnavailable):
            return _api_error(request, str(error), 503) or render(
                request, "index.html", {"tab": "journal", "query": "", "source_down": True}, status=503)
        if isinstance(error, VakNotLoaded):
            return _api_error(request, "перечень ВАК не загружен", 503) or render(
                request, "vak.html", {"tab": "vak", "loaded": False, "raw": "", "codes": []}, status=503)
        return None


def not_found(request, exception):
    return _api_error(request, "такого метода нет, список — на /docs", 404) or render(
        request, "404.html", status=404)


def crashed(request):
    # Без request в шаблоне: если сломалась база, чтение сессии для шапки сломало бы и эту страницу.
    return _api_error(request, "внутренняя ошибка сервиса", 500) or HttpResponse(
        render_to_string("500.html"), status=500)


def forbidden(request, exception):
    return render(request, "access/forbidden.html", status=403)


def csrf_failure(request, reason=""):
    return render(request, "access/csrf.html", status=403)
