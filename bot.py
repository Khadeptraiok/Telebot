import os
import threading
from flask import Flask
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from google import genai

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

MODEL_NAME = "gemini-3.5-flash-lite"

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

def get_or_create_chat(user_id: int):
    if user_id not in user_chats:
        user_chats[user_id] = client.chats.create(model=MODEL_NAME)
    return user_chats[user_id]

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user_chats[user_id] = client.chats.create(model=MODEL_NAME)
    await update.message.reply_text(
        "Chào bạn! Mình đã sẵn sàng trò chuyện và nhớ ngữ cảnh. Gõ /reset để xóa trí nhớ nhé."
    )

async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user_chats[user_id] = client.chats.create(model=MODEL_NAME)
    await update.message.reply_text("Đã làm mới cuộc trò chuyện!")

async def reply_ai(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user_text = update.message.text or ""
    if not user_text.strip():
        return

    chat = get_or_create_chat(user_id)

    try:
        response = chat.send_message(user_text)
        text = response.text or "(Không có phản hồi)"
        # Telegram giới hạn ~4096 ký tự mỗi tin nhắn
        for i in range(0, len(text), 4000):
            await update.message.reply_text(text[i:i + 4000])
    except Exception as e:
        await update.message.reply_text(f"Có lỗi xảy ra: {e}")

def main():
    threading.Thread(target=run_web, daemon=True).start()

    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("reset", reset))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, reply_ai))

    print("Bot đang chạy...")
    app.run_polling()

if __name__ == "__main__":
    main()
