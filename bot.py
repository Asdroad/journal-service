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
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    LinkPreviewOptions,
    Message,
    ReplyKeyboardMarkup,
)
from dotenv import load_dotenv

from journals import messages as text
from journals import passport
from journals.export import check_csv, vak_csv
from journals.matching import MIN_WORDS, level_weight, terms
from journals.references import check
from journals.vak import VakList, VakNotLoaded, parse_codes
from journals.whitelist import DEFAULT_CACHE, SourceUnavailable, WhitelistClient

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

router = Router()
whitelist = WhitelistClient(cache_path=DEFAULT_CACHE)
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
    rows.append([InlineKeyboardButton(text="Скачать весь список (CSV)", callback_data=f"c:{code}")])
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
        await message.answer(text.card_message(found.card, found.vak))
    elif found.source_down:
        await message.answer(text.vak_only_message(found.vak) if found.vak else text.SOURCE_DOWN)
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
        await query.message.answer(text.card_message(found.card, found.vak))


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
    await dispatcher.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
