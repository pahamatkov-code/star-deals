import os
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes, MessageHandler, filters
from dotenv import load_dotenv
from sqlalchemy.future import select
from sqlalchemy import delete
from app.database import async_session
from app.models import Deal, DealStatus, Product, CartItem, Order, OrderItem, OrderStatus
from sqlalchemy.orm import selectinload

load_dotenv()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
ADMIN_CHAT_ID = os.getenv("ADMIN_CHAT_ID")

# ================= КЛАВІАТУРИ =================
def get_main_keyboard():
    keyboard = [
        [InlineKeyboardButton("🔥 Гарячі ціни", callback_data="hot_deals")],
        [InlineKeyboardButton("📂 Категорії", callback_data="categories")],
        [InlineKeyboardButton("🛒 Мій кошик", callback_data="cart")],
        [InlineKeyboardButton("🔔 Підписатися на знижки", callback_data="subscribe")],
    ]
    return InlineKeyboardMarkup(keyboard)

def get_back_keyboard():
    keyboard = [[InlineKeyboardButton("⬅️ Назад", callback_data="back_to_menu")]]
    return InlineKeyboardMarkup(keyboard)

def get_categories_keyboard():
    keyboard = [
        [InlineKeyboardButton("Молочка", callback_data="cat_Молочка")],
        [InlineKeyboardButton("М'ясо", callback_data="cat_М'ясо")],
        [InlineKeyboardButton("Побутова хімія", callback_data="cat_Побутова хімія")],
        [InlineKeyboardButton("Овочі та фрукти", callback_data="cat_Овочі та фрукти")],
        [InlineKeyboardButton("⬅️ Назад", callback_data="back_to_menu")],
    ]
    return InlineKeyboardMarkup(keyboard)

def get_cancel_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton("❌ Скасувати", callback_data="cancel_order")]])

# ================= ДОПОМІЖНІ ФУНКЦІЇ =================
def format_deal_text(deal):
    expires_str = deal.expires_at.strftime("%d.%m.%Y")
    return (
        f"*{deal.product.name}*\n"
        f"Ціна: *{deal.new_price} грн* (замість ~{deal.old_price} грн~)\n"
        f"🔥 Діє до: *{expires_str}*"
    )

async def send_deal(query, deal):
    text = format_deal_text(deal)
    keyboard = [[InlineKeyboardButton("🛒 Купити", callback_data=f"buy_{deal.id}")]]
    reply_markup = InlineKeyboardMarkup(keyboard)

    if deal.image_url and deal.image_url.startswith("http"):
        try:
            await query.message.reply_photo(
                photo=deal.image_url, caption=text, parse_mode="Markdown", reply_markup=reply_markup
            )
        except Exception:
            await query.message.reply_text(text, parse_mode="Markdown", reply_markup=reply_markup)
    else:
        await query.message.reply_text(text, parse_mode="Markdown", reply_markup=reply_markup)

# ================= ХЕНДЛЕРИ =================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text(
        "Вітаю! Я — Star Deals. Ось актуальні знижки магазину:",
        reply_markup=get_main_keyboard()
    )

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = str(query.from_user.id)

    # === Скасування замовлення на будь-якому етапі ===
    if query.data == "cancel_order":
        context.user_data.clear()
        await query.answer("Замовлення скасовано", show_alert=True)
        try:
            await query.message.delete()
        except Exception:
            pass
        await query.message.reply_text("Головне меню. Обери дію:", reply_markup=get_main_keyboard())
        return

    # === Кнопка "Купити" (додає в кошик) ===
    if query.data.startswith("buy_"):
        deal_id = int(query.data.replace("buy_", ""))
        
        async with async_session() as session:
            existing = await session.execute(
                select(CartItem).where(CartItem.user_id == user_id, CartItem.deal_id == deal_id)
            )
            if existing.scalars().first():
                await query.answer("Цей товар вже у кошику!", show_alert=True)
                return

            new_item = CartItem(user_id=user_id, deal_id=deal_id)
            session.add(new_item)
            await session.commit()

        await query.answer("✅ Товар додано в кошик!", show_alert=True)
        return

    await query.answer()

    # 1. Повернення в головне меню
    if query.data == "back_to_menu":
        context.user_data.clear()
        await query.edit_message_text("Головне меню. Обери дію:", reply_markup=get_main_keyboard())

    # 2. Гарячі ціни
    elif query.data == "hot_deals":
        async with async_session() as session:
            result = await session.execute(
                select(Deal).options(selectinload(Deal.product)).where(Deal.status == DealStatus.published)
            )
            deals = result.scalars().all()

        try:
            await query.message.delete()
        except Exception:
            pass

        if not deals:
            await query.message.reply_text("🔥 Наразі гарячих цін немає. Заходь пізніше!", reply_markup=get_back_keyboard())
        else:
            await query.message.reply_text("🔥 **Гарячі ціни:**", parse_mode="Markdown")
            for deal in deals:
                await send_deal(query, deal)
            await query.message.reply_text("Обери дію:", reply_markup=get_back_keyboard())

    # 3. Категорії
    elif query.data == "categories":
        await query.edit_message_text("📂 Обери категорію:", reply_markup=get_categories_keyboard())

    # 4. Товари в категорії
    elif query.data.startswith("cat_"):
        category_name = query.data.replace("cat_", "")
        async with async_session() as session:
            result = await session.execute(
                select(Deal).options(selectinload(Deal.product))
                .join(Product)
                .where(Deal.status == DealStatus.published, Product.category == category_name)
            )
            deals = result.scalars().all()

        try:
            await query.message.delete()
        except Exception:
            pass

        if not deals:
            await query.message.reply_text(f"У категорії '{category_name}' поки немає акцій.", reply_markup=get_back_keyboard())
        else:
            await query.message.reply_text(f"📂 **{category_name}:**", parse_mode="Markdown")
            for deal in deals:
                await send_deal(query, deal)
            await query.message.reply_text("Обери дію:", reply_markup=get_back_keyboard())

    # 5. Кошик
    elif query.data == "cart":
        async with async_session() as session:
            result = await session.execute(
                select(CartItem).options(selectinload(CartItem.deal).selectinload(Deal.product))
                .where(CartItem.user_id == user_id)
            )
            cart_items = result.scalars().all()

        try:
            await query.message.delete()
        except Exception:
            pass

        if not cart_items:
            await query.message.reply_text("🛒 Ваш кошик порожній.", reply_markup=get_back_keyboard())
        else:
            total = sum(item.deal.new_price for item in cart_items)
            text = "🛒 **Ваш кошик:**\n\n"
            for item in cart_items:
                text += f"• {item.deal.product.name} — {item.deal.new_price} грн\n"
            text += f"\n💰 **Разом: {total} грн**"

            keyboard = [
                [InlineKeyboardButton("✅ Оформити замовлення", callback_data="checkout")],
                [InlineKeyboardButton("🗑 Очистити кошик", callback_data="clear_cart")],
                [InlineKeyboardButton("⬅️ Назад", callback_data="back_to_menu")],
            ]
            await query.message.reply_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))

    # 6. Оформити замовлення (початок - запит імені)
    elif query.data == "checkout":
        context.user_data["state"] = "waiting_name"
        try:
            await query.message.delete()
        except Exception:
            pass
        await query.message.reply_text(
            "✍️ Будь ласка, введіть ваше ім'я:",
            reply_markup=get_cancel_keyboard()
        )

    # 7. Очистити кошик
    elif query.data == "clear_cart":
        async with async_session() as session:
            await session.execute(delete(CartItem).where(CartItem.user_id == user_id))
            await session.commit()
        await query.edit_message_text("🗑 Кошик очищено.", reply_markup=get_back_keyboard())

    # 8. Підписка
    elif query.data == "subscribe":
        await query.edit_message_text(
            "🔔 Ви підписалися на знижки! Тепер будете отримувати сповіщення.",
            reply_markup=get_back_keyboard()
        )

# ================= ОБРОБНИК ТЕКСТУ (ДЛЯ ЗАМОВЛЕННЯ) =================
async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    state = context.user_data.get("state")
    user_id = str(update.message.from_user.id)

    if state == "waiting_name":
        context.user_data["customer_name"] = update.message.text
        context.user_data["state"] = "waiting_phone"
        await update.message.reply_text(
            "📞 Тепер введіть ваш номер телефону (наприклад, +380501234567):",
            reply_markup=get_cancel_keyboard()
        )
        return

    if state == "waiting_phone":
        phone = update.message.text
        customer_name = context.user_data.get("customer_name")

        async with async_session() as session:
            result = await session.execute(
                select(CartItem).options(selectinload(CartItem.deal).selectinload(Deal.product))
                .where(CartItem.user_id == user_id)
            )
            cart_items = result.scalars().all()

            if not cart_items:
                await update.message.reply_text("🛒 Ваш кошик порожній.", reply_markup=get_back_keyboard())
                context.user_data.clear()
                return

            total = sum(item.deal.new_price for item in cart_items)
            order = Order(
                customer_name=customer_name,
                customer_phone=phone,
                telegram_user_id=user_id,
                total_amount=total,
                status=OrderStatus.pending
            )
            session.add(order)
            await session.flush()

            order_details = ""
            for item in cart_items:
                order_item = OrderItem(
                    order_id=order.id,
                    product_name=item.deal.product.name,
                    quantity=1,
                    price=item.deal.new_price
                )
                session.add(order_item)
                order_details += f"• {item.deal.product.name} — {item.deal.new_price} грн\n"

            await session.commit()
            await session.execute(delete(CartItem).where(CartItem.user_id == user_id))
            await session.commit()

        # Відправляємо адміну
        if ADMIN_CHAT_ID:
            admin_text = (
                f"🚨 **НОВЕ ЗАМОВЛЕННЯ №{order.id}**\n\n"
                f"👤 Покупець: {customer_name}\n"
                f"📞 Телефон: {phone}\n\n"
                f"🛒 Товари:\n{order_details}\n"
                f"💰 **Разом: {total} грн**\n\n"
                f"Статус: очікує підтвердження."
            )
            try:
                await context.bot.send_message(chat_id=ADMIN_CHAT_ID, text=admin_text, parse_mode="Markdown")
            except Exception as e:
                print(f"Помилка відправки адміну: {e}")

        await update.message.reply_text(
            "✅ Дякуємо за замовлення!\nМенеджер зв'яжеться з вами найближчим часом для підтвердження.",
            reply_markup=get_back_keyboard()
        )
        context.user_data.clear()
        return

# ================= ЗАПУСК =================
def main():
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.run_polling()

if __name__ == "__main__":
    main()