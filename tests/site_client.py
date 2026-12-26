from django.test import Client

from website import sources


class SiteClient(Client):
    """Тестовый клиент Django со своими источниками данных: в тестах нет ни сети, ни рабочих баз."""

    def __init__(self, whitelist=None, vak=None, orcid_works=None, pace=None, **options):
        super().__init__(**options)
        self._sources = sources.Sources(whitelist, vak, orcid_works, pace)

    def request(self, **request):
        # Подмена на время запроса, а не на весь тест: два клиента в одном тесте друг другу не мешают.
        old = sources.use(self._sources)
        try:
            return super().request(**request)
        finally:
            sources.use(old)
