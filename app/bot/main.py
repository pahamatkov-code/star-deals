import os
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [InlineKeyboardButton("🔥 Гарячі ціни", callback_data="hot_deals")],
        [InlineKeyboardButton("📂 Категорії", callback_data="categories")],
        [InlineKeyboardButton("🔔 Підписатися на знижки", callback_data="subscribe")],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text(
        "Вітаю! Я — Star Deals. Ось актуальні знижки магазину:",
        reply_markup=reply_markup
    )

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "hot_deals":
        await query.edit_message_text(
            "🔥 Гарячі ціни:\n\n"
            "1. Молоко 2.5% — 35 грн (замість 45 грн)\n"
            "2. Хліб — 20 грн (замість 25 грн)\n"
            "3. Сир — 150 грн (замість 180 грн)"
        )
    elif query.data == "categories":
        await query.edit_message_text(
            "📂 Категорії:\n\n"
            "• М'ясо\n"
            "• Молочка\n"
            "• Побутова хімія\n"
            "• Овочі та фрукти"
        )
    elif query.data == "subscribe":
        await query.edit_message_text(
            "🔔 Ви підписалися на знижки! Тепер будете отримувати сповіщення про нові акції."
        )

def main():
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.run_polling()

if __name__ == "__main__":
    main()