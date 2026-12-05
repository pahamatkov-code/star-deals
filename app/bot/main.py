import logging
import os
from html import escape

from dotenv import load_dotenv
from sqlalchemy import delete, select
from sqlalchemy.orm import selectinload
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import TelegramError
from telegram.ext import (
    Application, CallbackQueryHandler, CommandHandler, ContextTypes,
    MessageHandler, filters
)

from app.database import async_session
from app.models import (
    CartItem, Deal, DealStatus, Order, OrderItem, OrderStatus, Product, Subscriber
)

load_dotenv()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
ADMIN_CHAT_ID = os.getenv("ADMIN_CHAT_ID")

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("star_deals.bot")


# ------------------------------ КЛАВІАТУРИ ------------------------------
def get_main_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔥 Гарячі ціни", callback_data="hot_deals")],
        [InlineKeyboardButton("📂 Категорії", callback_data="categories")],
        [InlineKeyboardButton("🛒 Мій кошик", callback_data="cart")],
        [InlineKeyboardButton("🔔 Підписатися на знижки", callback_data="subscribe")],
    ])

def get_back_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⬅️ Назад до меню", callback_data="back_to_menu")]
    ])

def get_categories_keyboard():
    categories = ["Молочка", "М'ясо", "Побутова хімія", "Овочі та фрукти"]
    keyboard = [
        [InlineKeyboardButton(name, callback_data=f"cat_{name}")]
        for name in categories
    ]
    keyboard.append([InlineKeyboardButton("⬅️ Назад", callback_data="back_to_menu")])
    return InlineKeyboardMarkup(keyboard)


# ------------------------------ ДОПОМІЖНІ ФУНКЦІЇ ------------------------------
def format_deal_text(deal):
    product_name = escape(deal.product.name if deal.product else "Товар")
    new_price = escape(str(deal.new_price))
    old_price = escape(str(deal.old_price))
    expiry = deal.expires_at.strftime("%d.%m.%Y") if deal.expires_at else "не вказано"
    return (
        f"<b>{product_name}</b>\n"
        f"Ціна: <b>{new_price} грн</b> (замість <s>{old_price} грн</s>)\n"
        f"🔥 Діє до: <b>{escape(expiry)}</b>"
    )

async def send_deal(query, deal):
    text = format_deal_text(deal)
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("🛒 Купити", callback_data=f"buy_{deal.id}")
    ]])
    if deal.image_url and deal.image_url.startswith(("http://", "https://")):
        try:
            await query.message.reply_photo(
                photo=deal.image_url, caption=text,
                parse_mode=ParseMode.HTML, reply_markup=keyboard,
            )
            return
        except TelegramError:
            logger.exception("Не вдалося надіслати фото акції %s", deal.id)
    await query.message.reply_text(
        text, parse_mode=ParseMode.HTML, reply_markup=keyboard
    )

async def safe_delete_message(message):
    try:
        await message.delete()
    except TelegramError:
        logger.debug("Не вдалося видалити попереднє повідомлення", exc_info=True)

async def notify_admin(context, text):
    if not ADMIN_CHAT_ID:
        logger.warning("ADMIN_CHAT_ID не заданий")
        return
    try:
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID, text=text, parse_mode=ParseMode.HTML
        )
    except TelegramError:
        logger.exception("Не вдалося повідомити адміністратора")


# ------------------------------ КОМАНДИ ------------------------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    if update.message:
        await update.message.reply_text(
            "Вітаю! Я — <b>Star Deals</b>.\n"
            "Переглядай актуальні знижки та оформлюй замовлення.",
            parse_mode=ParseMode.HTML,
            reply_markup=get_main_keyboard(),
        )


# ------------------------------ ПІДПИСКА ------------------------------
async def save_subscription(telegram_user_id: str) -> bool:
    async with async_session() as session:
        result = await session.execute(
            select(Subscriber).where(Subscriber.telegram_user_id == telegram_user_id)
        )
        subscriber = result.scalars().first()
        if subscriber:
            was_active = bool(subscriber.is_active)
            subscriber.is_active = True
        else:
            was_active = False
            session.add(Subscriber(telegram_user_id=telegram_user_id, is_active=True))
        await session.commit()
        return was_active


# ------------------------------ ОБРОБНИК КОНТАКТУ ------------------------------
async def handle_contact(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Отримує номер телефону від покупця і зберігає його в замовленні."""
    contact = update.message.contact
    user_id = str(update.message.from_user.id)
    
    # Беремо останнє замовлення цього користувача
    async with async_session() as session:
        result = await session.execute(
            select(Order).where(Order.telegram_user_id == user_id)
            .order_by(Order.id.desc())
        )
        order = result.scalars().first()
        if order:
            order.customer_phone = contact.phone_number
            await session.commit()
            await update.message.reply_text(
                "✅ Дякуємо! Ваш номер телефону збережено. Менеджер зв'яжеться з вами.",
                reply_markup=get_back_keyboard()
            )


# ------------------------------ CALLBACK HANDLER ------------------------------
async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if query is None:
        return

    await query.answer()
    user_id = str(query.from_user.id)
    first_name = query.from_user.first_name or "Покупець"
    username = query.from_user.username or "немає"
    data = query.data or ""

    if data == "cancel_order":
        context.user_data.clear()
        await safe_delete_message(query.message)
        await query.message.reply_text(
            "Головне меню. Обери дію:", reply_markup=get_main_keyboard()
        )
        return

    # Додавання товару в кошик (з перевіркою терміну дії)
    if data.startswith("buy_"):
        try:
            deal_id = int(data.removeprefix("buy_"))
        except ValueError:
            await query.answer("Некоректний товар", show_alert=True)
            return
        async with async_session() as session:
            # Перевіряємо, чи акція існує, опублікована і не прострочена
            from datetime import datetime
            deal_result = await session.execute(
                select(Deal.id).where(
                    Deal.id == deal_id, 
                    Deal.status == DealStatus.published,
                    Deal.expires_at >= datetime.utcnow()
                )
            )
            if deal_result.scalar_one_or_none() is None:
                await query.answer("Ця акція вже недоступна або прострочена.", show_alert=True)
                return
            existing = await session.execute(
                select(CartItem).where(
                    CartItem.user_id == user_id, CartItem.deal_id == deal_id
                )
            )
            if existing.scalars().first():
                await query.answer("Цей товар уже є у кошику!", show_alert=True)
                return
            session.add(CartItem(user_id=user_id, deal_id=deal_id))
            await session.commit()
        await query.answer("✅ Товар додано в кошик!", show_alert=True)
        return

    if data == "back_to_menu":
        await query.edit_message_text(
            "Головне меню. Обери дію:", reply_markup=get_main_keyboard()
        )
        return

    # Гарячі ціни (з фільтром на прострочені)
    if data == "hot_deals":
        from datetime import datetime
        async with async_session() as session:
            result = await session.execute(
                select(Deal)
                .options(selectinload(Deal.product))
                .where(
                    Deal.status == DealStatus.published,
                    Deal.expires_at >= datetime.utcnow() # <-- ФІЛЬТР
                )
                .order_by(Deal.id.desc())
            )
            deals = result.scalars().all()
        await safe_delete_message(query.message)
        if not deals:
            await query.message.reply_text(
                "🔥 Наразі гарячих цін немає. Заходь пізніше!",
                reply_markup=get_back_keyboard(),
            )
            return
        await query.message.reply_text("🔥 <b>Гарячі ціни:</b>", parse_mode=ParseMode.HTML)
        for deal in deals:
            await send_deal(query, deal)
        await query.message.reply_text(
            "Обери наступну дію:", reply_markup=get_back_keyboard()
        )
        return

    # Категорії
    if data == "categories":
        await query.edit_message_text(
            "📂 Обери категорію:", reply_markup=get_categories_keyboard()
        )
        return

    # Картки товарів у категорії (з фільтром)
    if data.startswith("cat_"):
        from datetime import datetime
        category = data.removeprefix("cat_")
        async with async_session() as session:
            result = await session.execute(
                select(Deal)
                .options(selectinload(Deal.product))
                .join(Product)
                .where(
                    Deal.status == DealStatus.published,
                    Product.category == category,
                    Deal.expires_at >= datetime.utcnow() # <-- ФІЛЬТР
                )
                .order_by(Deal.id.desc())
            )
            deals = result.scalars().all()
        await safe_delete_message(query.message)
        if not deals:
            await query.message.reply_text(
                f"У категорії «{escape(category)}» поки немає акцій.",
                parse_mode=ParseMode.HTML, reply_markup=get_back_keyboard(),
            )
            return
        await query.message.reply_text(
            f"📂 <b>{escape(category)}:</b>", parse_mode=ParseMode.HTML
        )
        for deal in deals:
            await send_deal(query, deal)
        await query.message.reply_text(
            "Обери наступну дію:", reply_markup=get_back_keyboard()
        )
        return

    # Кошик (з перевіркою терміну дії та наявності)
    if data == "cart":
        from datetime import datetime
        async with async_session() as session:
            result = await session.execute(
                select(CartItem)
                .options(selectinload(CartItem.deal).selectinload(Deal.product))
                .where(CartItem.user_id == user_id)
            )
            cart_items = result.scalars().all()
        await safe_delete_message(query.message)
        available = [
            item for item in cart_items
            if item.deal 
            and item.deal.status == DealStatus.published
            and item.deal.expires_at >= datetime.utcnow()
        ]
        if not available:
            await query.message.reply_text(
                "🛒 Ваш кошик порожній.", reply_markup=get_back_keyboard()
            )
            return
        total = sum(item.deal.new_price for item in available)
        lines = ["🛒 <b>Ваш кошик:</b>\n"]
        for item in available:
            name = escape(item.deal.product.name if item.deal.product else "Товар")
            lines.append(f"• {name} — {escape(str(item.deal.new_price))} грн")
        lines.append(f"\n💰 <b>Разом: {escape(str(total))} грн</b>")
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Оформити замовлення", callback_data="checkout")],
            [InlineKeyboardButton("🗑 Очистити кошик", callback_data="clear_cart")],
            [InlineKeyboardButton("⬅️ Назад", callback_data="back_to_menu")],
        ])
        await query.message.reply_text(
            "\n".join(lines), parse_mode=ParseMode.HTML, reply_markup=keyboard
        )
        return

    # Оформлення замовлення (з перевіркою терміну дії)
    if data == "checkout":
        from datetime import datetime
        async with async_session() as session:
            result = await session.execute(
                select(CartItem)
                .options(selectinload(CartItem.deal).selectinload(Deal.product))
                .where(CartItem.user_id == user_id)
            )
            cart_items = result.scalars().all()
            available = [
                item for item in cart_items
                if item.deal
                and item.deal.status == DealStatus.published
                and item.deal.expires_at >= datetime.utcnow()
                and item.deal.product
            ]
            if not available:
                await query.message.reply_text(
                    "🛒 У кошику немає доступних товарів.",
                    reply_markup=get_back_keyboard(),
                )
                return
            total = sum(item.deal.new_price for item in available)
            order = Order(
                customer_name=first_name,
                customer_phone="не вказано (потрібно зв'язатися з покупцем)",
                telegram_user_id=user_id,
                total_amount=total,
                status=OrderStatus.pending,
            )
            session.add(order)
            await session.flush()
            order_id = order.id
            order_lines = []
            for item in available:
                product_name = item.deal.product.name
                price = item.deal.new_price
                session.add(OrderItem(
                    order_id=order_id,
                    product_name=product_name,
                    quantity=1,
                    price=price,
                ))
                order_lines.append(
                    f"• {escape(product_name)} — {escape(str(price))} грн"
                )
            await session.execute(
                delete(CartItem).where(CartItem.user_id == user_id)
            )
            await session.commit()
        admin_text = (
            f"🚨 <b>НОВЕ ЗАМОВЛЕННЯ №{order_id}</b>\n\n"
            f"👤 Покупець: {escape(first_name)} (@{escape(username)})\n"
            f"🆔 Telegram ID: <code>{escape(user_id)}</code>\n"
            "📞 Телефон: не вказано\n\n"
            "<b>Товари:</b>\n" + "\n".join(order_lines)
            + f"\n\n💰 <b>Разом: {escape(str(total))} грн</b>\n"
            "Статус: очікує підтвердження."
        )
        await notify_admin(context, admin_text)
        await safe_delete_message(query.message)
        await query.message.reply_text(
            f"✅ Дякуємо, {escape(first_name)}!\n"
            f"Ваше замовлення №{order_id} отримано.\n"
            "Воно очікує підтвердження менеджером. "
            "Ми повідомимо вас про зміну статусу.",
            parse_mode=ParseMode.HTML,
            reply_markup=get_back_keyboard(),
        )
        # Пропонуємо надіслати номер телефону
        keyboard = [[InlineKeyboardButton("📞 Надіслати номер", callback_data="send_phone")]]
        await query.message.reply_text(
            "Бажаєте, щоб менеджер зв'язався з вами телефоном? Натисніть кнопку нижче.",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
        return

    # Надіслати номер телефону
    if data == "send_phone":
        await query.message.reply_text(
            "Натисніть кнопку нижче, щоб поділитися номером телефону.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📞 Поділитися номером", callback_data="share_contact")]
            ])
        )
        return

    if data == "share_contact":
        # Це не спрацює через inline-кнопку, треба ReplyKeyboard
        await query.message.reply_text(
            "Будь ласка, натисніть кнопку «📞 Поділитися номером» нижче.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📞 Поділитися номером", callback_data="share_contact")]
            ])
        )
        return

    # Очищення кошика
    if data == "clear_cart":
        async with async_session() as session:
            await session.execute(delete(CartItem).where(CartItem.user_id == user_id))
            await session.commit()
        await query.edit_message_text(
            "🗑 Кошик очищено.", reply_markup=get_back_keyboard()
        )
        return

    # Підписка
    if data == "subscribe":
        try:
            was_active = await save_subscription(user_id)
        except Exception:
            logger.exception("Не вдалося зберегти підписку для Telegram ID %s", user_id)
            await query.edit_message_text(
                "Не вдалося зберегти підписку. Спробуй пізніше.",
                reply_markup=get_back_keyboard(),
            )
            return
        message = (
            "🔔 Ви вже підписані на знижки!"
            if was_active
            else "🔔 Ви успішно підписалися на знижки! "
                 "Тепер зможемо надсилати вам повідомлення про нові акції."
        )
        await query.edit_message_text(message, reply_markup=get_back_keyboard())
        return

    await query.answer("Невідома команда. Відкрийте головне меню.", show_alert=True)


# ------------------------------ ЗАПУСК ------------------------------
def main():
    if not TOKEN:
        raise RuntimeError(
            "Не знайдено TELEGRAM_BOT_TOKEN. Перевір змінні середовища та .env."
        )
    application = Application.builder().token(TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CallbackQueryHandler(button_handler))
    # Додаємо обробник для контакту (якщо покупець поділиться номером)
    application.add_handler(MessageHandler(filters.CONTACT, handle_contact))
    logger.info("Star Deals bot запускається")
    application.run_polling()


if __name__ == "__main__":
    main()