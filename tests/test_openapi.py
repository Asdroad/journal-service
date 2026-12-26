import re

from test_interfaces import FakeWhitelist, vak  # noqa: F401  (фикстура)
from site_client import SiteClient
from website.urls import urlpatterns


def client(vak):  # noqa: F811
    return SiteClient(FakeWhitelist(), vak)


def test_every_api_route_is_documented(vak):  # noqa: F811
    spec = client(vak).get("/openapi.json").json()
    documented = set(spec["paths"])
    routes = {re.sub(r"<(?:\w+:)?(\w+)>", r"{\1}", f"/{p.pattern}") for p in urlpatterns
              if str(p.pattern).startswith("api/")}
    assert routes and routes == documented


def test_spec_is_openapi_3_and_every_operation_has_an_answer(vak):  # noqa: F811
    spec = client(vak).get("/openapi.json").json()
    assert spec["openapi"].startswith("3.")
    for path, item in spec["paths"].items():
        for method, op in item.items():
            assert op["summary"] and "200" in op["responses"], (path, method)


def test_docs_page_works_without_internet(vak):  # noqa: F811
    page = client(vak).get("/docs").text
    assert "/static/swagger/swagger-ui-bundle.js" in page and "/openapi.json" in page
    assert "https://" not in re.sub(r'href="https://[^"]+"', "", page)
