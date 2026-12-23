import os
import threading
from flask import Flask
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from google import genai

# Lấy key từ biến môi trường (an toàn hơn khi đẩy lên GitHub)
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

client = genai.Client(api_key=GEMINI_API_KEY)

# Bộ nhớ tạm lưu lịch sử chat theo từng người dùng (user_id)
user_chats = {}

# Tạo web server mini để Render giữ bot luôn sống
web_app = Flask(__name__)

@web_app.route("/")
def home():
    return "Bot Telegram AI đang chạy!"

def run_web():
    port = int(os.environ.get("PORT", 10000))
    web_app.run(host="0.0.0.0", port=port)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user_chats[user_id] = client.chats.create(model="gemini-2.5-flash")
    await update.message.reply_text("Chào bạn! Mình đã sẵn sàng trò chuyện và nhớ ngữ cảnh. Gõ /reset để xóa trí nhớ nhé.")

async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user_chats[user_id] = client.chats.create(model="gemini-2.5-flash")
    await update.message.reply_text("Đã làm mới cuộc trò chuyện!")

async def reply_ai(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user_text = update.message.text

    # Nếu chưa có phiên chat cho user này thì tạo mới
    if user_id not in user_chats:
        user_chats[user_id] = client.chats.create(model="gemini-2.5-flash")

    try:
        response = user_chats[user_id].send_message(user_text)
        await update.message.reply_text(response.text)
    except Exception as e:
        await update.message.reply_text(f"Có lỗi xảy ra: {e}")

def main():
    # Chạy web server ở luồng phụ
    threading.Thread(target=run_web, daemon=True).start()

    # Chạy bot Telegram
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("reset", reset))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, reply_ai))

    print("Bot đang chạy...")
    app.run_polling()

if __name__ == "__main__":
    main()
