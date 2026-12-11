import json
from pathlib import Path

import pytest
import requests

from journals.orcid import OrcidNotFound, OrcidUnavailable, Work, fetch_works, normalize_orcid, parse_works

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "orcid_works.json").read_text())


@pytest.mark.parametrize("text, expected", [
    ("0000-0002-1825-0097", "0000-0002-1825-0097"),
    ("https://orcid.org/0000-0002-1825-0097", "0000-0002-1825-0097"),
    ("orcid.org/0000000218250097", "0000-0002-1825-0097"),
    ("0000-0002-1694-233x", "0000-0002-1694-233X"),
    ("0000-0002-1825-0098", None),  # неверная контрольная цифра
    ("1.2.2", None), ("", None),
])
def test_normalize_orcid(text, expected):
    assert normalize_orcid(text) == expected


def test_parse_works_takes_issn_title_and_date():
    works = parse_works(FIXTURE)
    assert len(works) == 6
    first = works[0]
    assert first.title == "A Methodology for the Emulation of Architecture"
    assert first.issns == ("0264-3561",) and first.year == 2012 and first.when == "2012"
    assert first.doi == "10.5555/12345680"
    plasma = works[-1]
    assert plasma.journal == "IEEE Transactions on Plasma Science" and plasma.issns == ()


def test_month_and_day_make_a_precise_date():
    data = {"group": [{"work-summary": [{
        "title": {"title": {"value": "Статья"}}, "type": "journal-article",
        "publication-date": {"year": {"value": "2024"}, "month": {"value": "03"}, "day": None},
        "journal-title": {"value": "Журнал"}, "external-ids": None}]}]}
    work = parse_works(data)[0]
    assert work.when == "03.2024" and work.issns == () and work.doi is None


def test_work_without_year_is_kept_with_empty_date():
    data = {"group": [{"work-summary": [{"title": {"title": {"value": "Без даты"}}, "type": "book",
                                          "publication-date": None, "external-ids": None}]}]}
    assert parse_works(data) == [Work("Без даты", None, (), None, None, "", "book")]


class Session:
    def __init__(self, status=200, body=None, error=None):
        self.status, self.body, self.error, self.calls = status, body, error, []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.error:
            raise self.error

        class Response:
            status_code = self.status

            def json(inner):
                return self.body
        return Response()


def test_fetch_asks_public_api_for_json():
    session = Session(body=FIXTURE)
    assert len(fetch_works("0000-0002-1825-0097", session)) == 6
    url, kwargs = session.calls[0]
    assert url == "https://pub.orcid.org/v3.0/0000-0002-1825-0097/works"
    assert kwargs["headers"]["Accept"] == "application/json"


def test_fetch_errors_are_not_mixed_up():
    with pytest.raises(OrcidNotFound):
        fetch_works("0000-0002-1825-0097", Session(status=404))
    with pytest.raises(OrcidUnavailable):
        fetch_works("0000-0002-1825-0097", Session(status=503))
    with pytest.raises(OrcidUnavailable):
        fetch_works("0000-0002-1825-0097", Session(error=requests.ConnectionError()))


@pytest.mark.parametrize("text", ["0000 0002 1825 0097", "0000–0002–1825–0097", "0000—0002—1825—0097", " 0000-0002-1825-0097 "])
def test_orcid_copied_with_spaces_or_dashes(text):
    # Так ORCID приходит из PDF и визиток: пробелы или длинные тире вместо дефисов.
    assert normalize_orcid(text) == "0000-0002-1825-0097"
