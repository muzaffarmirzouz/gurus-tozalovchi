"""Botning shaxsiy chatidagi sozlash menyusi.

Admin botga shaxsiy chatda /panel (yoki /start dagi tugma) yozadi, bot u
admin bo'lgan guruhlar ro'yxatini ko'rsatadi. Guruh tanlangach barcha
sozlamalar tugmalar orqali o'zgartiriladi - guruhda hech qanday buyruq
xabari chiqmaydi. Har bir admin faqat o'zi admin bo'lgan guruhlarni ko'radi.
"""

import html
import logging
import time

from aiogram import Router, F
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    Message, CallbackQuery, Chat, InlineKeyboardMarkup, InlineKeyboardButton,
)
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError

from app import database as db

router = Router()
router.message.filter(F.chat.type == ChatType.PRIVATE)
log = logging.getLogger(__name__)

_IGNORABLE = (TelegramBadRequest, TelegramForbiddenError)

# Guruh nomini har xabarda bazaga yozmaslik uchun qisqa kesh
_tracked: dict[int, float] = {}
_TRACK_TTL = 3600


async def track_chat(chat: Chat):
    """Moderatsiya va gatekeeper shu funksiyani chaqirib, guruhni eslab qoladi."""
    now = time.time()
    if now - _tracked.get(chat.id, 0) < _TRACK_TTL:
        return
    _tracked[chat.id] = now
    await db.remember_chat(chat.id, chat.title)


async def untrack_chat(chat_id: int):
    _tracked.pop(chat_id, None)
    await db.forget_chat(chat_id)


class PanelStates(StatesGroup):
    add_words = State()
    remove_words = State()
    set_channel = State()


_FIELDS = [
    ("filter_swear", "So'kinish filtri"),
    ("filter_links", "Havola (link) filtri"),
    ("filter_ads", "Reklama filtri"),
    ("filter_phone", "Telefon raqami filtri"),
    ("block_bots", "Begona botlarni bloklash"),
    ("require_subscribe", "Majburiy a'zolik"),
]
_FIELD_NAMES = {f for f, _ in _FIELDS}


async def _is_admin(bot, chat_id: int, user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id, user_id)
    except _IGNORABLE:
        return False
    return member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR)


async def _admin_chats(bot, user_id: int) -> list[tuple[int, str]]:
    result = []
    for chat_id, title in await db.list_active_chats():
        try:
            member = await bot.get_chat_member(chat_id, user_id)
        except TelegramForbiddenError:
            # Bot bu guruhdan chiqarilgan
            await untrack_chat(chat_id)
            continue
        except TelegramBadRequest:
            continue
        if member.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR):
            continue
        if not title:
            try:
                title = (await bot.get_chat(chat_id)).title
                await db.remember_chat(chat_id, title)
            except _IGNORABLE:
                pass
        result.append((chat_id, title or str(chat_id)))
    return result


def _list_kb(chats: list[tuple[int, str]]) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=f"👥 {t[:40]}", callback_data=f"p:g:{cid}")] for cid, t in chats]
    rows.append([InlineKeyboardButton(text="🔄 Yangilash", callback_data="p:list")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _settings_view(chat_id: int, title: str) -> tuple[str, InlineKeyboardMarkup]:
    s = await db.get_chat_settings(chat_id)
    words = await db.get_custom_words(chat_id)
    text = (
        f"⚙️ <b>{html.escape(title)}</b> sozlamalari\n\n"
        f"Majburiy kanal: {s['required_channel'] or 'belgilanmagan'}\n"
        f"Qo'shimcha taqiqlangan so'zlar: {len(words)} ta\n\n"
        "Yoqish/o'chirish uchun tugmani bosing:"
    )
    rows = [
        [InlineKeyboardButton(
            text=f"{'✅' if s[f] else '❌'} {label}",
            callback_data=f"p:t:{chat_id}:{f}",
        )]
        for f, label in _FIELDS
    ]
    rows += [
        [
            InlineKeyboardButton(text="➕ So'z qo'shish", callback_data=f"p:aw:{chat_id}"),
            InlineKeyboardButton(text="➖ So'z o'chirish", callback_data=f"p:rw:{chat_id}"),
        ],
        [InlineKeyboardButton(text="📝 So'zlar ro'yxati", callback_data=f"p:lw:{chat_id}")],
        [
            InlineKeyboardButton(text="📢 Kanalni belgilash", callback_data=f"p:sc:{chat_id}"),
            InlineKeyboardButton(text="🗑 Kanalni olib tashlash", callback_data=f"p:uc:{chat_id}"),
        ],
        [InlineKeyboardButton(text="⬅️ Guruhlar ro'yxati", callback_data="p:list")],
    ]
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


async def _chat_title(bot, chat_id: int) -> str:
    for cid, title in await db.list_active_chats():
        if cid == chat_id and title:
            return title
    return str(chat_id)


async def _show_list(target: Message, bot, user_id: int, edit: bool):
    chats = await _admin_chats(bot, user_id)
    if not chats:
        text = (
            "Siz admin bo'lgan va bot qo'shilgan guruh topilmadi.\n\n"
            "Botni guruhingizga admin qilib qo'shing. Agar bot allaqachon "
            "guruhda bo'lsa, guruhda istalgan xabar yozilgach shu yerda "
            "\"🔄 Yangilash\" ni bosing."
        )
    else:
        text = "Sozlamoqchi bo'lgan guruhingizni tanlang:"
    kb = _list_kb(chats)
    if edit:
        try:
            await target.edit_text(text, reply_markup=kb)
            return
        except TelegramBadRequest:
            pass
    await target.answer(text, reply_markup=kb)


@router.message(Command("panel"))
async def cmd_panel(message: Message, state: FSMContext):
    await state.clear()
    await _show_list(message, message.bot, message.from_user.id, edit=False)


@router.callback_query(F.data == "p:list")
async def cb_list(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await _show_list(call.message, call.bot, call.from_user.id, edit=True)
    await call.answer()


def _parse(data: str) -> tuple[str, int, str | None]:
    parts = data.split(":")
    action, chat_id = parts[1], int(parts[2])
    extra = parts[3] if len(parts) > 3 else None
    return action, chat_id, extra


@router.callback_query(F.data.startswith("p:"))
async def cb_panel(call: CallbackQuery, state: FSMContext):
    try:
        action, chat_id, extra = _parse(call.data)
    except (ValueError, IndexError):
        await call.answer()
        return

    # Har bir bosishda adminlik qayta tekshiriladi
    if not await _is_admin(call.bot, chat_id, call.from_user.id):
        await call.answer("Siz bu guruhda admin emassiz.", show_alert=True)
        return

    title = await _chat_title(call.bot, chat_id)

    if action == "t" and extra in _FIELD_NAMES:
        current = await db.get_chat_settings(chat_id)
        await db.toggle_setting(chat_id, extra, not current[extra])
    elif action == "lw":
        words = await db.get_custom_words(chat_id)
        await call.message.answer(
            "📝 Qo'shimcha taqiqlangan so'zlar:\n" + ", ".join(words)
            if words else "Qo'shimcha taqiqlangan so'zlar hali qo'shilmagan."
        )
        await call.answer()
        return
    elif action == "uc":
        await db.set_required_channel(chat_id, None)
    elif action in ("aw", "rw", "sc"):
        next_state = {
            "aw": PanelStates.add_words,
            "rw": PanelStates.remove_words,
            "sc": PanelStates.set_channel,
        }[action]
        prompt = {
            "aw": "Qo'shmoqchi bo'lgan so'zlarni vergul bilan ajratib yozing:\nmasalan: so'z1, so'z2",
            "rw": "O'chirmoqchi bo'lgan so'zlarni vergul bilan ajratib yozing:",
            "sc": "Kanal username'ini yozing (masalan @kanalim).\n"
                  "Eslatma: bot shu kanalda ham ADMIN bo'lishi kerak.",
        }[action]
        await state.set_state(next_state)
        await state.update_data(chat_id=chat_id)
        await call.message.answer(prompt + "\n\nBekor qilish: /cancel")
        await call.answer()
        return
    elif action != "g":
        await call.answer()
        return

    text, kb = await _settings_view(chat_id, title)
    try:
        await call.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest:
        pass
    await call.answer()


@router.message(Command("cancel"), StateFilter("*"))
async def cmd_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Bekor qilindi. Menyu: /panel")


def _split_words(raw: str) -> list[str]:
    return [p.strip() for p in raw.replace("\n", ",").split(",") if p.strip()]


async def _finish(message: Message, state: FSMContext, done_text: str, chat_id: int):
    await state.clear()
    title = await _chat_title(message.bot, chat_id)
    text, kb = await _settings_view(chat_id, title)
    await message.answer(done_text)
    await message.answer(text, reply_markup=kb)


async def _state_chat(message: Message, state: FSMContext) -> int | None:
    chat_id = (await state.get_data()).get("chat_id")
    if chat_id is None or not await _is_admin(message.bot, chat_id, message.from_user.id):
        await state.clear()
        await message.answer("Siz bu guruhda admin emassiz.")
        return None
    return chat_id


@router.message(PanelStates.add_words, F.text)
async def st_add_words(message: Message, state: FSMContext):
    chat_id = await _state_chat(message, state)
    if chat_id is None:
        return
    words = _split_words(message.text)
    for w in words:
        await db.add_custom_word(chat_id, w)
    await _finish(message, state, f"✅ {len(words)} ta so'z qo'shildi.", chat_id)


@router.message(PanelStates.remove_words, F.text)
async def st_remove_words(message: Message, state: FSMContext):
    chat_id = await _state_chat(message, state)
    if chat_id is None:
        return
    words = _split_words(message.text)
    for w in words:
        await db.remove_custom_word(chat_id, w)
    await _finish(message, state, f"✅ {len(words)} ta so'z o'chirildi.", chat_id)


@router.message(PanelStates.set_channel, F.text)
async def st_set_channel(message: Message, state: FSMContext):
    chat_id = await _state_chat(message, state)
    if chat_id is None:
        return
    channel = message.text.strip()
    if channel.startswith("https://t.me/"):
        channel = "@" + channel.removeprefix("https://t.me/").strip("/")
    if not channel.startswith("@"):
        await message.answer("Kanalni @username ko'rinishida yozing yoki /cancel bosing.")
        return
    # Bot kanalda admin ekanini tekshiramiz, aks holda a'zolik tekshiruvi ishlamaydi
    try:
        me = await message.bot.get_me()
        member = await message.bot.get_chat_member(channel, me.id)
        is_admin = member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR)
    except _IGNORABLE:
        is_admin = False
    await db.set_required_channel(chat_id, channel)
    note = "" if is_admin else (
        "\n⚠️ Bot bu kanalda admin emas — a'zolik tekshiruvi ishlamaydi. "
        "Botni kanalga admin qilib qo'shing."
    )
    await _finish(message, state, f"✅ Majburiy kanal: {html.escape(channel)}{note}", chat_id)
