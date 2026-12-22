"""Asosiy moderatsiya: so'kinish, link, reklama filtri va
guruhga yozish uchun majburiy kanalga a'zolikni tekshirish."""

import asyncio
import logging
import time

from aiogram import Router, F
from aiogram.types import Message, ChatMemberUpdated, InlineKeyboardMarkup, InlineKeyboardButton, ChatPermissions
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError

from app import database as db
from app.handlers.panel import track_chat
from app.filters.badwords import contains_bad_word
from app.filters.links_ads import has_link, has_mention, looks_like_ad
from app.filters.phone import has_phone_number

router = Router()
log = logging.getLogger(__name__)

# Bot chatdan chiqarilgan/kirish huquqi bo'lmagan hollarda ham dastur
# to'xtab qolmasligi (va loglarda keraksiz xatolik chiqmasligi) uchun
# ikkala xatolikni ham e'tiborsiz qoldiramiz
_IGNORABLE = (TelegramBadRequest, TelegramForbiddenError)

# Bitta foydalanuvchi uchun "hozir tekshirilmoqda" holatini takroriy
# xabar yubormaslik uchun oddiy vaqtinchalik keshlash
_recent_subscribe_prompt: dict[tuple[int, int], float] = {}


async def _safe_delete(message: Message):
    try:
        await message.delete()
    except _IGNORABLE as e:
        log.warning("Xabarni o'chirib bo'lmadi (chat=%s): %s", message.chat.id, e)


# Ogohlantirishlar guruhda shu vaqtdan keyin avtomatik o'chadi (soniyada)
_WARNING_TTL = 60


async def _delete_later(msg: Message, delay: int):
    await asyncio.sleep(delay)
    try:
        await msg.delete()
    except _IGNORABLE:
        pass


async def _safe_answer(message: Message, *args, **kwargs):
    try:
        sent = await message.answer(*args, **kwargs)
    except _IGNORABLE as e:
        # Ogohlantirish yuborilmasa, sababi Railway logida ko'rinsin
        log.warning("Ogohlantirish yuborib bo'lmadi (chat=%s): %s", message.chat.id, e)
        return
    # Hamma ko'radi, lekin bir daqiqadan keyin guruhni band qilmasligi uchun o'chadi
    asyncio.create_task(_delete_later(sent, _WARNING_TTL))


async def _is_group_admin(message: Message) -> bool:
    if message.from_user is None:
        return False
    try:
        member = await message.bot.get_chat_member(message.chat.id, message.from_user.id)
    except _IGNORABLE:
        return False
    return member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR)


# Foydalanuvchi bio'si natijasi keshda saqlanadi (har xabarda API chaqirmaslik uchun)
_bio_cache: dict[int, tuple[float, bool]] = {}
_BIO_TTL = 3600


async def _bio_has_link(bot, user_id: int) -> bool:
    now = time.time()
    cached = _bio_cache.get(user_id)
    if cached and now - cached[0] < _BIO_TTL:
        return cached[1]
    try:
        chat = await bot.get_chat(user_id)
    except _IGNORABLE as e:
        # Bio'ni o'qib bo'lmasa, odamni noto'g'ri jazolamaslik uchun o'tkazib yuboramiz
        log.info("Bio o'qib bo'lmadi (user=%s): %s", user_id, e)
        return False
    bio = getattr(chat, "bio", None) or ""
    result = has_link(bio) or has_mention(bio)
    _bio_cache[user_id] = (now, result)
    return result


async def _restrict_writing(message: Message):
    """Foydalanuvchiga guruhda (va izohlarda) yozishni taqiqlaydi."""
    try:
        await message.bot.restrict_chat_member(
            message.chat.id,
            message.from_user.id,
            permissions=ChatPermissions(can_send_messages=False),
        )
    except _IGNORABLE as e:
        log.warning("Yozish cheklanmadi (chat=%s, user=%s): %s",
                    message.chat.id, message.from_user.id, e)


async def _is_subscribed(bot, channel: str, user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(channel, user_id)
        return member.status not in (ChatMemberStatus.LEFT, ChatMemberStatus.KICKED)
    except _IGNORABLE:
        # Bot kanalga admin qilib qo'shilmagan yoki kanal noto'g'ri bo'lsa
        # xatolik chiqadi - bunday holda tekshiruvni o'tkazib yuboramiz
        # (guruhni butunlay qulflab qo'ymaslik uchun)
        return True


@router.message(F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}))
async def moderate_message(message: Message):
    await _moderate(message)


@router.edited_message(F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}))
async def moderate_edited_message(message: Message):
    # Tahrirlangan xabar ham tekshirilishi kerak: odam toza matn yozib,
    # keyin tahrirlab so'kinish qo'shib qo'ymasligi uchun
    await _moderate(message)


async def _moderate(message: Message):
    await track_chat(message.chat)
    # Ulangan kanaldan izoh guruhiga avtomatik tushgan post (channel post
    # discussion guruhga nusxalanganda) - bunday xabarlar filtrlanmasligi
    # kerak, chunki bu kanalning o'z posti, guruh a'zosining yozgani emas.
    if message.is_automatic_forward:
        return
    if message.sender_chat is not None and message.sender_chat.id != message.chat.id:
        # Boshqa kanal nomidan yozilgan xabar (avtomatik nusxa emas) -
        # bunday xabarlar hammasi o'chiriladi va ogohlantirish qoldiriladi
        await _safe_delete(message)
        await _safe_answer(
            message,
            "🚫 Boshqa kanal nomidan yozilgan xabar o'chirildi.",
        )
        return

    if message.from_user is None or message.from_user.is_bot:
        return

    settings = await db.get_chat_settings(message.chat.id)

    # Adminlarni filtrlardan ozod qilamiz
    if await _is_group_admin(message):
        return

    text = message.text or message.caption or ""

    # 0) Bio'sida havola (link yoki @/t.me) bor odam guruhda yoza olmaydi
    if await _bio_has_link(message.bot, message.from_user.id):
        await _safe_delete(message)
        await _restrict_writing(message)
        await _safe_answer(
            message,
            f"🚫 {message.from_user.mention_html()}, bio'ngizda havola borligi sababli "
            f"guruhda yozish taqiqlandi.",
            parse_mode="HTML",
        )
        return

    # 1) Majburiy kanalga a'zolik tekshiruvi
    channel = settings["required_channel"]
    if settings["require_subscribe"] and channel:
        subscribed = await _is_subscribed(message.bot, channel, message.from_user.id)
        if not subscribed:
            await _safe_delete(message)

            link = f"https://t.me/{channel.lstrip('@')}" if channel.startswith("@") else None
            kb_buttons = []
            if link:
                kb_buttons.append([InlineKeyboardButton(text="📢 Kanalga o'tish", url=link)])
            kb = InlineKeyboardMarkup(inline_keyboard=kb_buttons) if kb_buttons else None

            await _safe_answer(
                message,
                f"❗️ {message.from_user.mention_html()}, guruhda yozish uchun avval "
                f"kanalimizga a'zo bo'ling, so'ng xabaringizni qayta yuboring.",
                reply_markup=kb,
                parse_mode="HTML",
            )
            return

    # 2) So'kinish filtri
    if settings["filter_swear"] and text:
        extra_words = await db.get_custom_words(message.chat.id)
        bad = contains_bad_word(text, extra_words)
        if bad:
            await _safe_delete(message)
            await _safe_answer(
                message,
                f"🚫 {message.from_user.mention_html()}, xabaringizda haqoratli so'z "
                f"borligi sababli o'chirildi.",
                parse_mode="HTML",
            )
            return

    # 3) Reklama filtri (havola + reklama belgilariga qarab)
    if settings["filter_ads"] and text and looks_like_ad(text):
        await _safe_delete(message)
        await _safe_answer(
            message,
            f"🚫 {message.from_user.mention_html()}, xabaringiz reklama sifatida "
            f"aniqlanib o'chirildi.",
            parse_mode="HTML",
        )
        return

    # 4) Havola (link) filtri
    if settings["filter_links"] and text and has_link(text):
        await _safe_delete(message)
        await _safe_answer(
            message,
            f"🚫 {message.from_user.mention_html()}, guruhda havola (link) "
            f"yuborish taqiqlangan.",
            parse_mode="HTML",
        )
        return

    # 5) Telefon raqami filtri (matnda yozilgan raqam yoki "kontakt" ulashish)
    if settings["filter_phone"] and (message.contact is not None or (text and has_phone_number(text))):
        await _safe_delete(message)
        await _safe_answer(
            message,
            f"🚫 {message.from_user.mention_html()}, guruhda telefon raqami "
            f"yuborish taqiqlangan.",
            parse_mode="HTML",
        )
        return
