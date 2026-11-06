import os
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes
from dotenv import load_dotenv
from sqlalchemy.future import select
from app.database import async_session
from app.models import Deal, DealStatus, Product
from sqlalchemy.orm import selectinload

load_dotenv()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

def get_main_keyboard():
    keyboard = [
        [InlineKeyboardButton("🔥 Гарячі ціни", callback_data="hot_deals")],
        [InlineKeyboardButton("📂 Категорії", callback_data="categories")],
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

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Вітаю! Я — Star Deals. Ось актуальні знижки магазину:",
        reply_markup=get_main_keyboard()
    )

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "back_to_menu":
        await query.edit_message_text(
            "Головне меню. Обери дію:",
            reply_markup=get_main_keyboard()
        )
    elif query.data == "hot_deals":
        async with async_session() as session:
            result = await session.execute(
                select(Deal).options(selectinload(Deal.product)).where(Deal.status == DealStatus.published)
            )
            deals = result.scalars().all()

        await query.message.delete()
        if not deals:
            await query.message.reply_text(
                "🔥 Наразі гарячих цін немає. Заходь пізніше!",
                reply_markup=get_back_keyboard()
            )
        else:
            await query.message.reply_text("🔥 **Гарячі ціни:**", parse_mode="Markdown")
            for deal in deals:
                text = f"*{deal.product.name}*\nЦіна: *{deal.new_price} грн* (замість ~{deal.old_price} грн~)"
                if deal.image_url and deal.image_url.startswith("http"):
                    try:
                        await query.message.reply_photo(photo=deal.image_url, caption=text, parse_mode="Markdown")
                    except Exception:
                        await query.message.reply_text(text, parse_mode="Markdown")
                else:
                    await query.message.reply_text(text, parse_mode="Markdown")
            await query.message.reply_text("Обери дію:", reply_markup=get_back_keyboard())

    elif query.data == "categories":
        await query.edit_message_text(
            "📂 Обери категорію:",
            reply_markup=get_categories_keyboard()
        )

    elif query.data.startswith("cat_"):
        category_name = query.data.replace("cat_", "")
        
        async with async_session() as session:
            result = await session.execute(
                select(Deal).options(selectinload(Deal.product))
                .join(Product)
                .where(Deal.status == DealStatus.published, Product.category == category_name)
            )
            deals = result.scalars().all()

        await query.message.delete()
        if not deals:
            await query.message.reply_text(
                f"У категорії '{category_name}' поки немає акцій.",
                reply_markup=get_back_keyboard()
            )
        else:
            await query.message.reply_text(f"📂 **{category_name}:**", parse_mode="Markdown")
            for deal in deals:
                text = f"*{deal.product.name}*\nЦіна: *{deal.new_price} грн* (замість ~{deal.old_price} грн~)"
                if deal.image_url and deal.image_url.startswith("http"):
                    try:
                        await query.message.reply_photo(photo=deal.image_url, caption=text, parse_mode="Markdown")
                    except Exception:
                        await query.message.reply_text(text, parse_mode="Markdown")
                else:
                    await query.message.reply_text(text, parse_mode="Markdown")
            await query.message.reply_text("Обери дію:", reply_markup=get_back_keyboard())

    elif query.data == "subscribe":
        await query.edit_message_text(
            "🔔 Ви підписалися на знижки! Тепер будете отримувати сповіщення.",
            reply_markup=get_back_keyboard()
        )

def main():
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.run_polling()

if __name__ == "__main__":
    main()