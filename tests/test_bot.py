"""Обработчики бота через настоящий диспетчер aiogram; вместо Telegram — подставная сессия."""

import asyncio
from datetime import date, datetime

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.types import CallbackQuery, Chat, Document, File, Message, Update, User

import bot as app
from journals import vak as vak_module
from journals.whitelist import Level, SearchHit
from test_extra import ROWS
from test_interfaces import CARD, FakeWhitelist

USER = User(id=1, is_bot=False, first_name="T")
CHAT = Chat(id=1, type="private")


class FakeTelegram(BaseSession):
    def __init__(self, file=b""):
        super().__init__()
        self.sent, self.file = [], file

    async def make_request(self, bot, method, timeout=None):
        self.sent.append(method)
        if type(method).__name__ == "GetFile":
            return File(file_id="f", file_unique_id="f", file_path="f.txt")
        if type(method).__name__ in ("SendMessage", "SendDocument", "EditMessageText"):
            return Message(message_id=2, date=datetime.now(), chat=CHAT).as_(bot)
        return True

    async def stream_content(self, *args, **kwargs):
        yield self.file

    async def close(self):
        pass


class Levels(FakeWhitelist):
    def levels(self, issns):
        return {"2307-8162": Level(1, 4, 2025, None)}


@pytest.fixture
def talk(tmp_path, monkeypatch):
    vak_module.save(vak_module.parse_rows(ROWS), date(2026, 11, 2), tmp_path / "v.sqlite")
    monkeypatch.setattr(app, "vak", vak_module.VakList(tmp_path / "v.sqlite"))
    monkeypatch.setattr(app, "whitelist", Levels())

    def run(*events, file=b""):
        async def go():
            telegram = FakeTelegram(file)
            bot = Bot("42:TEST", session=telegram)
            dispatcher = Dispatcher()
            app.router._parent_router = None  # роутер один на модуль, диспетчер — на тест
            dispatcher.include_router(app.router)
            for n, event in enumerate(events, 1):
                if isinstance(event, str) and event.startswith("@"):
                    message = Message(message_id=1, date=datetime.now(), chat=CHAT, text="x")
                    update = Update(update_id=n, callback_query=CallbackQuery(
                        id="1", from_user=USER, chat_instance="1", data=event[1:], message=message))
                else:
                    body = {"document": event} if isinstance(event, Document) else {"text": event}
                    update = Update(update_id=n, message=Message(
                        message_id=1, date=datetime.now(), chat=CHAT, from_user=USER, **body))
                await dispatcher.feed_update(bot, update)
            return telegram.sent

        sent = asyncio.run(go())
        return [m for m in sent if type(m).__name__ in ("SendMessage", "EditMessageText", "SendDocument")]

    return run


def doc(size=100):
    return Document(file_id="f", file_unique_id="f", file_name="r.txt", file_size=size)


def test_start(talk):
    message, = talk("/start")
    assert "/check" in message.text and message.reply_markup


def test_code_is_recognized_without_a_mode(talk):
    message, = talk("1.2.2")
    assert "Журналов: 2" in message.text and "2307-8162" in message.text


def test_asks_for_code_then_answers(talk):
    ask, bad, good = talk(app.BTN_CODE, "абв", "1.2.2 + 2.3.5")
    assert "Введите код" in ask.text and "Не похоже" in bad.text and "Журналов: 1" in good.text


def test_words_then_button(talk):
    _, found, hits = talk("/code", "математического моделирования", "@n:1.2.2")
    assert "1.2.2" in found.text and found.reply_markup and "Журналов: 2" in hits.text


def test_levels_button(talk):
    message, = talk("@l:1.2.2:1")
    assert "уровень 4" in message.text and "БС не ответил" in message.text


def test_csv_button(talk):
    message, = talk("@c:1.2.2+2.3.5")
    assert message.document.filename == "vak_1.2.2_2.3.5.csv"


def test_journal_card_with_specialties(talk, monkeypatch):
    monkeypatch.setattr(app, "whitelist", Levels(card=CARD))
    message, = talk("что угодно")
    assert "Входит в Белый список" in message.text and "Специальности ВАК (2)" in message.text


def test_choice_then_card(talk, monkeypatch):
    monkeypatch.setattr(app, "whitelist", Levels(hits=[SearchHit(7, "Журнал", (), "")]))
    message, = talk("журн")
    assert message.reply_markup.inline_keyboard[0][0].callback_data == "j:7"


def test_dead_site(talk, monkeypatch):
    monkeypatch.setattr(app, "whitelist", Levels(down=True))
    known, unknown = talk("2307-8162", "чего нет")
    assert "Специальности ВАК" in known.text and "не отвечает" in known.text
    assert "не отвечает" in unknown.text and "не найден" not in unknown.text


def test_references_as_text(talk):
    _, summary, file = talk("/check", "А // Экономика. 2020. № 1\nБ // Чего нет. 2020")
    assert "Проверено строк: 2" in summary.text and "Найдено в перечне ВАК: 1" in summary.text
    assert file.document.filename == "check.csv"


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1251"])
def test_references_as_file(talk, encoding):
    summary, _ = talk(doc(), file="А // Экономика. 2020. № 1".encode(encoding))
    assert "Найдено в перечне ВАК: 1" in summary.text


def test_bad_files(talk):
    assert "слишком большой" in talk(doc(size=10**7))[0].text
    assert "обычный .txt" in talk(doc(), file=b"PK\x03\x04\x00\x00")[0].text


def test_menu_button_leaves_unfinished_mode(talk):
    _, second, _ = talk("/check", app.BTN_CODE, "1.2.2")
    assert "Введите код" in second.text


def test_changes_command(talk):
    reply, bad = talk("/changes 1.2.2", "/changes абв")
    assert "Перечень ВАК с" in reply.text and "1.2.2" in reply.text and "Не похоже" in bad.text


def test_follow_and_unfollow(talk, monkeypatch, tmp_path):
    from journals.watch import Watchlist
    watch = Watchlist(tmp_path / "w.sqlite")
    monkeypatch.setattr(app, "watchlist", watch)
    monkeypatch.setattr(app, "whitelist", Levels(card=CARD))
    card, = talk("журнал")
    assert card.reply_markup.inline_keyboard[0][0].callback_data == "w:2307-8162"
    listing, = talk("@w:2307-8162", "/watching")
    assert "2307-8162" in listing.text and watch.of_chat(USER.id)
    edited, = talk("@u:2307-8162")
    assert "ни за чем не следите" in edited.text and not watch.of_chat(USER.id)


def test_watching_in_group_chat_uses_the_person(talk, monkeypatch, tmp_path):
    from journals.watch import Watchlist
    watch = Watchlist(tmp_path / "w.sqlite")
    watch.add(USER.id, "2307-8162", "Журнал")
    monkeypatch.setattr(app, "watchlist", watch)
    global CHAT
    old, CHAT = CHAT, Chat(id=-100, type="group")
    try:
        listing, = talk("/watching")
    finally:
        CHAT = old
    assert "2307-8162" in listing.text


def test_inline_query(talk, monkeypatch):
    from journals.whitelist import Level
    monkeypatch.setattr(app.whitelist, "level", lambda issn: Level(1, 4, 2025, None), raising=False)
    by_issn = app.inline_results("2307-8162")
    by_code = app.inline_results("1.2.2")
    assert "уровень 4" in by_issn[0].input_message_content.message_text
    assert "журналов 2" in by_code[0].title
    assert app.inline_results("чего нет") == [] and app.inline_results("") == []


def test_inline_survives_dead_site(talk, monkeypatch):
    from journals.whitelist import SourceUnavailable
    def down(issn):
        raise SourceUnavailable
    monkeypatch.setattr(app.whitelist, "level", down, raising=False)
    assert "Белый список не ответил" in app.inline_results("2307-8162")[0].input_message_content.message_text


def test_word_button(talk):
    message, = talk("@d:1.2.2")
    assert message.document.filename == "vak_1.2.2.docx"


def test_eligible_command(talk):
    yes, help_, bad_date = talk("/eligible 2307-8162; 03.2024; 1.2.2", "/eligible", "/eligible 2307-8162; вчера")
    assert "✅ Засчитается" in yes.text and "1.2.2: с 01.02.2022" in yes.text
    assert "точку с запятой" in help_.text and "точку с запятой" in bad_date.text


def test_eligible_command_other_specialty(talk):
    reply, = talk("/eligible 2713-1734; 2024; 5.2.4")
    assert "не по этой специальности" in reply.text and "1.2.2" in reply.text


def test_orcid_command(talk, monkeypatch):
    from journals.orcid import OrcidNotFound, Work

    def fetch(orcid):
        if orcid != "0000-0002-1825-0097":
            raise OrcidNotFound(orcid)
        return [Work("Моя статья", None, ("2307-8162",), None, 2024, "03.2024", "journal-article"),
                Work("Старая", None, ("2307-8162",), None, 2019, "2019", "journal-article")]

    monkeypatch.setattr(app, "orcid_works", fetch)
    monkeypatch.setattr(app.whitelist, "level_card", lambda issns: None, raising=False)
    found, help_, missing = talk("/orcid 0000-0002-1825-0097 1.2.2", "/orcid", "/orcid 0000-0002-1694-233X")
    assert "Засчитываются: 1 из 2" in found.text and "✅" in found.text and "Моя статья" in found.text
    assert "/orcid 0000-0002-1825-0097" in help_.text
    assert "нет" in missing.text


def test_app_command_needs_https_address(talk, monkeypatch):
    monkeypatch.delenv("WEBAPP_URL", raising=False)
    no_url, = talk("/app")
    assert "WEBAPP_URL" in no_url.text and no_url.reply_markup is None
    monkeypatch.setenv("WEBAPP_URL", "http://127.0.0.1:5050")
    insecure, = talk("/app")
    assert "https" in insecure.text and insecure.reply_markup is None
    monkeypatch.setenv("WEBAPP_URL", "https://example.test/")
    good, = talk("/app")
    assert good.reply_markup.inline_keyboard[0][0].web_app.url == "https://example.test/app"


def test_ask_command(talk, monkeypatch):
    monkeypatch.delenv("ASK_WITH_CLAUDE", raising=False)
    found, help_ = talk("/ask математическое моделирование и программное обеспечение, по 1.2.2", "/ask")
    assert "Понял так" in found.text and "1.2.2" in found.text
    assert "Например" in help_.text


def test_menu_lists_every_command_the_bot_handles():
    # Меню «/» в Telegram было пустым: команды знал только тот, кто прочёл /start.
    from aiogram.filters import Command

    handled = set()
    for handler in app.router.message.handlers:
        for f in handler.filters or []:
            if isinstance(f.callback, Command):
                handled |= {c for c in f.callback.commands if isinstance(c, str)}
    menu = {c.command for c in app.COMMANDS}
    assert menu == handled - {"help"}
    assert all(3 <= len(c.description) <= 256 for c in app.COMMANDS)
