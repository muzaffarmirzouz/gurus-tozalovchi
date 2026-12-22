"""Botni guruhga qo'shish huquqini cheklash: botni faqat sizning
belgilangan shaxsiy kanalingizga a'zo bo'lgan odamlar o'z guruhiga
qo'sha oladi. Aks holda bot avtomatik o'sha guruhdan chiqib ketadi."""

from aiogram import Router
from aiogram.types import ChatMemberUpdated, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError

from app.config import REQUIRED_CHANNEL_DEFAULT
from app.handlers.panel import track_chat, untrack_chat

router = Router()

_IGNORABLE = (TelegramBadRequest, TelegramForbiddenError)


async def _is_subscribed(bot, channel: str, user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(channel, user_id)
        return member.status not in (ChatMemberStatus.LEFT, ChatMemberStatus.KICKED)
    except _IGNORABLE:
        # Bot kanalga admin qilib qo'shilmagan yoki kanal noto'g'ri bo'lsa,
        # tekshiruvni bloklamaslik uchun o'tkazib yuboramiz
        return True


@router.my_chat_member()
async def on_bot_membership_update(event: ChatMemberUpdated):
    if event.chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return

    old = event.old_chat_member
    new = event.new_chat_member

    # Bot guruhdan chiqarilsa - shaxsiy menyudan yashiramiz
    if new.status in (ChatMemberStatus.LEFT, ChatMemberStatus.KICKED):
        await untrack_chat(event.chat.id)
        return

    just_added = (
        old.status in (ChatMemberStatus.LEFT, ChatMemberStatus.KICKED)
        and new.status in (ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR)
    )
    if not just_added:
        # Masalan, botga admin huquqi berildi - guruh nomini yangilab qo'yamiz
        await track_chat(event.chat)
        return

    adder = event.from_user
    if (
        not REQUIRED_CHANNEL_DEFAULT  # global kanal sozlanmagan - tekshiruvsiz
        or adder is None
        or await _is_subscribed(event.bot, REQUIRED_CHANNEL_DEFAULT, adder.id)
    ):
        await track_chat(event.chat)
        return

    channel = REQUIRED_CHANNEL_DEFAULT
    kb = None
    if channel.startswith("@"):
        link = f"https://t.me/{channel.lstrip('@')}"
        kb = InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="📢 Kanalga o'tish", url=link)]]
        )

    try:
        await event.bot.send_message(
            event.chat.id,
            "❗️ Botdan foydalanish uchun avval quyidagi kanalga a'zo bo'ling, "
            "so'ng botni qaytadan guruhga qo'shing.",
            reply_markup=kb,
        )
    except _IGNORABLE:
        pass

    try:
        await event.bot.leave_chat(event.chat.id)
    except _IGNORABLE:
        pass
