"""Telegram-бот: python bot.py (токен от @BotFather — в .env, переменная BOT_TOKEN)."""

import asyncio
import os
from datetime import timedelta
import sys

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BotCommand,
    BufferedInputFile,
    CallbackQuery,
    InlineQuery,
    InlineQueryResultArticle,
    InputTextMessageContent,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    LinkPreviewOptions,
    MenuButtonWebApp,
    Message,
    ReplyKeyboardMarkup,
    WebAppInfo,
)
from dotenv import load_dotenv

from journals import messages as text
from journals import passport
from journals.export import check_csv, vak_csv
from journals.matching import MIN_WORDS, level_weight, terms
from journals.orcid import OrcidNotFound, OrcidUnavailable, fetch_works, normalize_orcid
from journals.references import check
from journals.vak import VakList, VakNotLoaded, parse_codes
from journals.watch import Watchlist, check_all
from journals.whitelist import DEFAULT_CACHE, SourceUnavailable, WhitelistClient, normalize_issn

BTN_JOURNAL = "Проверить журнал"
BTN_CODE = "Журналы по специальности"
BTN_WORDS = "Найти код"
BTN_CHECK = "Проверить список литературы"
BTN_MATCH = "Подобрать журнал"
MAX_CHOICES = 10
MAX_CODES = 4  # код передаётся в кнопках, а там не больше 64 байт
MAX_FILE = 200_000
MENU = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text=BTN_JOURNAL), KeyboardButton(text=BTN_CODE)],
        [KeyboardButton(text=BTN_WORDS), KeyboardButton(text=BTN_CHECK)],
        [KeyboardButton(text=BTN_MATCH)],
    ],
    resize_keyboard=True,
)

# Меню «/» в Telegram: без него команды знает только тот, кто прочёл /start.
COMMANDS = [
    BotCommand(command="start", description="Что умеет бот"),
    BotCommand(command="journal", description="Журнал по названию или ISSN: Белый список и ВАК"),
    BotCommand(command="vak", description="Журналы перечня ВАК по коду специальности"),
    BotCommand(command="code", description="Найти код специальности по словам"),
    BotCommand(command="match", description="Подобрать журнал по аннотации"),
    BotCommand(command="ask", description="Вопрос обычным языком: тема, уровень, код"),
    BotCommand(command="eligible", description="Засчитается ли публикация на дату выхода"),
    BotCommand(command="orcid", description="Засчитаются ли все статьи автора по ORCID"),
    BotCommand(command="check", description="Проверить список литературы"),
    BotCommand(command="changes", description="Что изменилось в перечне ВАК"),
    BotCommand(command="watching", description="Журналы, за которыми вы следите"),
    BotCommand(command="app", description="Открыть приложение в Telegram"),
]

router = Router()
whitelist = WhitelistClient(cache_path=DEFAULT_CACHE)
orcid_works = fetch_works
watchlist: Watchlist | None = None  # создаётся при запуске: тестам и импорту файл не нужен
CHECK_EVERY = 24 * 3600


def watchlist_or_open() -> Watchlist:
    global watchlist
    if watchlist is None:
        watchlist = Watchlist()
    return watchlist


def follow_keyboard(issn: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🔔 Следить за журналом", callback_data=f"w:{issn}")]])
vak = VakList()


class Ask(StatesGroup):
    journal = State()
    code = State()
    words = State()
    references = State()
    abstract = State()


def choice_keyboard(result) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=hit.title[:60], callback_data=f"j:{hit.id}")]
            for hit in result.hits[:MAX_CHOICES]
        ]
    )


def vak_keyboard(code: str, page: int, total: int) -> InlineKeyboardMarkup:
    pages = text.page_count(total)
    row = []
    if page > 1:
        row.append(InlineKeyboardButton(text="‹", callback_data=f"v:{code}:{page - 1}"))
    if page < pages:
        row.append(InlineKeyboardButton(text="›", callback_data=f"v:{code}:{page + 1}"))
    rows = [row] if row else []
    rows.append([InlineKeyboardButton(text="Уровни Белого списка", callback_data=f"l:{code}:{page}")])
    rows.append([InlineKeyboardButton(text="Весь список: CSV", callback_data=f"c:{code}"),
                 InlineKeyboardButton(text="Word", callback_data=f"d:{code}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def find_hits(code: str):
    index = vak.index
    return index.by_codes(code.split("+")), index.as_of


@router.message(CommandStart())
@router.message(Command("help"))
async def start(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(text.START, reply_markup=MENU)


@router.message(Command("journal"))
@router.message(F.text == BTN_JOURNAL)
async def ask_journal(message: Message, state: FSMContext) -> None:
    await state.set_state(Ask.journal)
    await message.answer(text.ASK_JOURNAL)


@router.message(Command("vak"))
@router.message(F.text == BTN_CODE)
async def ask_code(message: Message, state: FSMContext) -> None:
    await state.set_state(Ask.code)
    await message.answer(text.ASK_CODE)


@router.message(Command("changes"))
async def show_changes(message: Message, command: CommandObject) -> None:
    from journals.changes import since_date

    codes = parse_codes(command.args or "")
    if command.args and not codes:
        await message.answer(text.BAD_CODE)
        return
    try:
        index = await asyncio.to_thread(lambda: vak.index)
    except VakNotLoaded:
        await message.answer(text.VAK_NOT_LOADED)
        return
    diff = await asyncio.to_thread(since_date, index, index.as_of - timedelta(days=183), codes)
    await message.answer(text.changes_message(diff, codes))


@router.callback_query(F.data.startswith("w:"))
async def follow(query: CallbackQuery) -> None:
    issn = normalize_issn(query.data[2:])
    title = (query.message.text or issn or "").split("\n")[0][:200] if query.message else issn
    if not issn:
        await query.answer()
        return
    added = await asyncio.to_thread(watchlist_or_open().add, query.from_user.id, issn, title)
    await query.answer("Буду сообщать об изменениях" if added else text.WATCH_LIMIT, show_alert=not added)


@router.callback_query(F.data.startswith("u:"))
async def unfollow(query: CallbackQuery) -> None:
    await asyncio.to_thread(watchlist_or_open().remove, query.from_user.id, query.data[2:])
    await query.answer("Больше не слежу")
    items = await asyncio.to_thread(watchlist_or_open().of_chat, query.from_user.id)
    try:
        await query.message.edit_text(text.watching_message(items), reply_markup=watching_keyboard(items))
    except TelegramBadRequest:
        pass


def watching_keyboard(items) -> InlineKeyboardMarkup | None:
    if not items:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"✖ {title[:50]}", callback_data=f"u:{issn}")] for issn, title in items])


@router.message(Command("watching"))
async def show_watching(message: Message) -> None:
    # Подписки принадлежат человеку, а не чату: в группе список тот же, что в личке.
    items = await asyncio.to_thread(watchlist_or_open().of_chat, message.from_user.id)
    await message.answer(text.watching_message(items), reply_markup=watching_keyboard(items))


@router.inline_query()
async def inline(query: InlineQuery) -> None:
    """«@бот 2307-8162» или «@бот 1.2.2» в любом чате: короткий ответ без захода в бота."""
    results = await asyncio.to_thread(inline_results, query.query.strip())
    await query.answer(results, cache_time=300, is_personal=False)


def inline_results(query: str) -> list[InlineQueryResultArticle]:
    if not query:
        return []
    try:
        index = vak.index
    except VakNotLoaded:
        return []
    codes = parse_codes(query)
    if codes and len(codes) <= MAX_CODES:
        hits = index.by_codes(codes)
        code = "+".join(codes)
        return [InlineQueryResultArticle(
            id=f"v{code}", title=f"Перечень ВАК, {code}: журналов {len(hits)}",
            description=", ".join(h.title for h in hits[:3])[:200],
            input_message_content=InputTextMessageContent(
                message_text=text.vak_message(code, hits, 1, index.as_of), parse_mode="HTML"))]
    issn = normalize_issn(query)
    record = index.by_issn.get(issn) if issn else index.by_title(query)
    if record is None:
        return []
    try:
        level = whitelist.level(record.issns[0]) if record.issns else None
        known = True
    except SourceUnavailable:
        level, known = None, False
    summary = text.inline_summary(record, level, known)
    return [InlineQueryResultArticle(
        id=f"j{record.id}", title=record.title[:200], description=summary.split("\n", 1)[-1][:200],
        input_message_content=InputTextMessageContent(message_text=summary, parse_mode="HTML"))]


async def watch_loop(bot: Bot) -> None:
    """Раз в сутки проверить подписки. Ошибка одной проверки не останавливает следующие."""
    while True:
        await asyncio.sleep(CHECK_EVERY)
        try:
            index = await asyncio.to_thread(lambda: vak.index)
        except VakNotLoaded:
            index = None
        messages = await asyncio.to_thread(check_all, watchlist_or_open(), index, whitelist)
        for chat, body in messages:
            try:
                await bot.send_message(chat, body)
            except TelegramBadRequest:
                pass  # пользователь удалил чат с ботом


@router.message(Command("eligible"))
async def eligible(message: Message, command: CommandObject) -> None:
    from journals.eligibility import check_vak, check_whitelist, parse_when

    parts = [p.strip() for p in (command.args or "").split(";")]
    period = parse_when(parts[1]) if len(parts) > 1 else None
    codes = parse_codes(parts[2]) if len(parts) > 2 and parts[2] else []
    if not parts[0] or period is None or (len(parts) > 2 and parts[2] and not codes):
        await message.answer(text.ELIGIBLE_HELP)
        return
    try:
        index = await asyncio.to_thread(lambda: vak.index)
    except VakNotLoaded:
        await message.answer(text.VAK_NOT_LOADED)
        return
    await message.bot.send_chat_action(message.chat.id, "typing")
    found = await asyncio.to_thread(passport.build, whitelist, vak, parts[0])
    title = found.vak.title if found.vak else (found.card.title if found.card else parts[0])
    await message.answer(text.eligible_message(
        title, period, codes, check_vak(found.vak, period, codes, index.as_of),
        check_whitelist(found.card, period, found.source_down), index.as_of))


def webapp_url() -> str | None:
    """Адрес Mini App из .env. Telegram открывает приложения только по https."""
    base = (os.getenv("WEBAPP_URL") or "").strip().rstrip("/")
    return f"{base}/app" if base.startswith("https://") else None


@router.message(Command("app"))
async def open_app(message: Message) -> None:
    url = webapp_url()
    if url:
        await message.answer(text.APP_OPEN, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="Открыть приложение", web_app=WebAppInfo(url=url))]]))
    elif os.getenv("WEBAPP_URL"):
        await message.answer(text.APP_NOT_HTTPS)
    else:
        await message.answer(text.APP_NO_URL)


@router.message(Command("ask"))
async def ask(message: Message, command: CommandObject) -> None:
    from journals.ask import answer, parse

    question = (command.args or "").strip()[:2000]
    if not question:
        await message.answer(text.ASK_HELP)
        return
    try:
        index = await asyncio.to_thread(lambda: vak.index)
    except VakNotLoaded:
        await message.answer(text.VAK_NOT_LOADED)
        return
    await message.bot.send_chat_action(message.chat.id, "typing")
    query = await asyncio.to_thread(parse, question, {i.code for i in index.directory()})
    result = await asyncio.to_thread(answer, query, index, whitelist)
    await message.answer(text.ask_message(result))


@router.message(Command("orcid"))
async def orcid(message: Message, command: CommandObject) -> None:
    from journals.portfolio import check as check_works

    args = (command.args or "").replace(";", " ").split()
    found = normalize_orcid(args[0]) if args else None
    codes = parse_codes(" ".join(args[1:])) if len(args) > 1 else []
    if not found or (len(args) > 1 and not codes):
        await message.answer(text.ORCID_HELP)
        return
    try:
        index = await asyncio.to_thread(lambda: vak.index)
    except VakNotLoaded:
        await message.answer(text.VAK_NOT_LOADED)
        return
    await message.bot.send_chat_action(message.chat.id, "typing")
    try:
        works = await asyncio.to_thread(orcid_works, found)
    except OrcidNotFound:
        await message.answer(text.ORCID_NOT_FOUND)
        return
    except OrcidUnavailable:
        await message.answer(text.ORCID_DOWN)
        return
    result = await asyncio.to_thread(check_works, works, index, whitelist, codes)
    await message.answer(text.portfolio_message(found, result, codes, index.as_of))


@router.message(Command("code"))
@router.message(F.text == BTN_WORDS)
async def ask_words(message: Message, state: FSMContext) -> None:
    await state.set_state(Ask.words)
    await message.answer(text.ASK_WORDS)


@router.message(Command("check"))
@router.message(F.text == BTN_CHECK)
async def ask_references(message: Message, state: FSMContext) -> None:
    await state.set_state(Ask.references)
    await message.answer(text.ASK_REFERENCES)


@router.message(Command("match"))
@router.message(F.text == BTN_MATCH)
async def ask_abstract(message: Message, state: FSMContext) -> None:
    await state.set_state(Ask.abstract)
    await message.answer(text.ASK_ABSTRACT)


@router.message(Ask.abstract, F.text)
async def got_abstract(message: Message, state: FSMContext) -> None:
    if len(set(terms(message.text))) < MIN_WORDS:
        await message.answer(text.SHORT_ABSTRACT)
        return
    await state.clear()
    try:
        result = await asyncio.to_thread(
            lambda: vak.index.matcher.match(message.text, limit=text.PAGE_SIZE))
    except VakNotLoaded:
        await message.answer(text.VAK_NOT_LOADED)
        return
    # Аннотацию в кнопку не положить, поэтому уровни дописываются в это же сообщение.
    sent = await message.answer(text.match_message(result))
    issns = [m.record.issns[0] for m in result.journals if m.record.issns]
    levels = await asyncio.to_thread(whitelist.levels, issns)
    if levels:
        result.journals.sort(key=lambda m: -m.score * level_weight(m.record, levels))
        await sent.edit_text(text.match_message(result, levels))


@router.message(Ask.words, F.text)
async def got_words(message: Message, state: FSMContext) -> None:
    await state.clear()
    try:
        found = await asyncio.to_thread(lambda: vak.index.find_specialties(message.text))
    except VakNotLoaded:
        await message.answer(text.VAK_NOT_LOADED)
        return
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"{i.code} — {i.journals}", callback_data=f"n:{i.code}")]
            for i in found[:MAX_CHOICES]
        ]
    )
    await message.answer(text.codes_message(message.text, found), reply_markup=keyboard if found else None)


@router.message(Ask.references, F.text)
async def got_references(message: Message, state: FSMContext) -> None:
    await state.clear()
    await send_check(message, message.text)


@router.message(F.document)
async def got_file(message: Message, state: FSMContext) -> None:
    await state.clear()
    if (message.document.file_size or 0) > MAX_FILE:
        await message.answer(text.FILE_TOO_BIG)
        return
    data = (await message.bot.download(message.document)).read()
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            content = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        content = None
    # cp1251 читает почти любые байты, поэтому двоичный файл узнаётся по нулям.
    if content is None or b"\x00" in data:
        await message.answer(text.FILE_NOT_TEXT)
        return
    await send_check(message, content)


async def send_check(message: Message, content: str) -> None:
    try:
        index = await asyncio.to_thread(lambda: vak.index)
    except VakNotLoaded:
        await message.answer(text.VAK_NOT_LOADED)
        return
    rows = await asyncio.to_thread(check, content, index)
    if not rows:
        await message.answer(text.ASK_REFERENCES)
        return
    await message.answer(text.check_message(rows, index.as_of))
    await message.answer_document(BufferedInputFile(check_csv(rows), "check.csv"))


@router.message(Ask.code, F.text)
async def got_code(message: Message, state: FSMContext) -> None:
    codes = parse_codes(message.text)
    if not codes:
        await message.answer(text.BAD_CODE)
        return
    await state.clear()
    await send_vak(message, codes)


@router.message(F.text)
async def got_text(message: Message, state: FSMContext) -> None:
    # Без выбранного режима код специальности узнаётся сам; в режиме журнала — только журнал.
    codes = parse_codes(message.text) if await state.get_state() is None else []
    await state.clear()
    if codes:
        await send_vak(message, codes)
        return
    await message.bot.send_chat_action(message.chat.id, "typing")
    # Клиент синхронный: в отдельном потоке он не останавливает остальных пользователей.
    found = await asyncio.to_thread(passport.build, whitelist, vak, message.text)
    if found.card:
        issn = found.card.issns[0] if found.card.issns else None
        await message.answer(text.card_message(found.card, found.vak),
                             reply_markup=follow_keyboard(issn) if issn else None)
    elif found.source_down:
        keyboard = follow_keyboard(found.vak.issns[0]) if found.vak and found.vak.issns else None
        await message.answer(text.vak_only_message(found.vak) if found.vak else text.SOURCE_DOWN,
                             reply_markup=keyboard)
    else:
        result = found.result
        keyboard = choice_keyboard(result) if result.hits else None
        answer = text.search_message(message.text, result, MAX_CHOICES)
        if found.vak and not result.hits:
            answer += f"\n\nНо журнал есть в перечне ВАК.\n{text.specialties_line(found.vak)}"
        await message.answer(answer, reply_markup=keyboard)


async def send_vak(message: Message, codes: list[str]) -> None:
    if len(codes) > MAX_CODES:
        await message.answer(f"Не больше {MAX_CODES} кодов за раз.")
        return
    code = "+".join(codes)
    try:
        hits, as_of = await asyncio.to_thread(find_hits, code)
    except VakNotLoaded:
        await message.answer(text.VAK_NOT_LOADED)
        return
    keyboard = vak_keyboard(code, 1, len(hits)) if hits else None
    await message.answer(text.vak_message(code, hits, 1, as_of), reply_markup=keyboard)


@router.callback_query(F.data.startswith("n:"))
async def open_code(query: CallbackQuery) -> None:
    await query.answer()
    await send_vak(query.message, [query.data[2:]])


@router.callback_query(F.data.startswith("l:"))
async def show_levels(query: CallbackQuery) -> None:
    _, code, page = query.data.split(":")
    await query.answer("Спрашиваю Белый список…")
    try:
        hits, as_of = await asyncio.to_thread(find_hits, code)
    except VakNotLoaded:
        await query.message.answer(text.VAK_NOT_LOADED)
        return
    issns = [hit.issns[0] for hit in text.page_hits(hits, int(page)) if hit.issns]
    levels = await asyncio.to_thread(whitelist.levels, issns)
    try:
        await query.message.edit_text(
            text.vak_message(code, hits, int(page), as_of, levels),
            reply_markup=vak_keyboard(code, int(page), len(hits)),
        )
    except TelegramBadRequest:
        pass  # уровни уже показаны


@router.callback_query(F.data.startswith("j:"))
async def show_card(query: CallbackQuery) -> None:
    await query.answer()
    try:
        found = await asyncio.to_thread(passport.for_card, whitelist, vak, int(query.data[2:]))
    except SourceUnavailable:
        await query.message.answer(text.SOURCE_DOWN)
        return
    if found:
        issn = found.card.issns[0] if found.card.issns else None
        await query.message.answer(text.card_message(found.card, found.vak),
                                   reply_markup=follow_keyboard(issn) if issn else None)


@router.callback_query(F.data.startswith("v:"))
async def turn_page(query: CallbackQuery) -> None:
    _, code, page = query.data.split(":")
    await query.answer()
    try:
        hits, as_of = await asyncio.to_thread(find_hits, code)
        await query.message.edit_text(
            text.vak_message(code, hits, int(page), as_of),
            reply_markup=vak_keyboard(code, int(page), len(hits)),
        )
    except VakNotLoaded:
        await query.message.answer(text.VAK_NOT_LOADED)
    except TelegramBadRequest:
        pass  # двойное нажатие: текст уже такой


@router.callback_query(F.data.startswith("d:"))
async def send_word(query: CallbackQuery) -> None:
    from journals.docx_export import vak_docx

    code = query.data[2:]
    await query.answer()
    try:
        index = await asyncio.to_thread(lambda: vak.index)
    except VakNotLoaded:
        await query.message.answer(text.VAK_NOT_LOADED)
        return
    codes = code.split("+")
    body = await asyncio.to_thread(
        vak_docx, codes, [i.name for i in index.names(codes)], index.by_codes(codes), index.as_of)
    await query.message.answer_document(BufferedInputFile(body, f"vak_{code.replace('+', '_')}.docx"))


@router.callback_query(F.data.startswith("c:"))
async def send_csv(query: CallbackQuery) -> None:
    code = query.data[2:]
    await query.answer()
    try:
        hits, _ = await asyncio.to_thread(find_hits, code)
    except VakNotLoaded:
        await query.message.answer(text.VAK_NOT_LOADED)
        return
    await query.message.answer_document(BufferedInputFile(vak_csv(hits), f"vak_{code.replace('+', '_')}.csv"))


async def main() -> None:
    load_dotenv()
    token = os.getenv("BOT_TOKEN")
    if not token:
        sys.exit("Нет BOT_TOKEN. Скопируйте .env.example в .env и впишите токен от @BotFather.")
    bot = Bot(
        token,
        default=DefaultBotProperties(
            parse_mode="HTML", link_preview=LinkPreviewOptions(is_disabled=True)
        ),
    )
    dispatcher = Dispatcher()
    dispatcher.include_router(router)
    await bot.set_my_commands(COMMANDS)
    if webapp_url():
        # Кнопка слева от поля ввода открывает приложение в любом чате с ботом.
        await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(
            text="Приложение", web_app=WebAppInfo(url=webapp_url())))
    watchlist_or_open()
    checker = asyncio.create_task(watch_loop(bot))
    try:
        await dispatcher.start_polling(bot)
    finally:
        checker.cancel()


if __name__ == "__main__":
    asyncio.run(main())
