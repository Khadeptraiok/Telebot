import os
import asyncio
import threading
from flask import Flask
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from openai import OpenAI

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip()

DEFAULT_INSTRUCTION = """
Bạn là một trợ lý AI cộng tác trực tiếp, tự nhiên và thẳng thắn bằng tiếng Việt.
- Trả lời đúng trọng tâm trước, sau đó mới giải thích hoặc chia mục rõ ràng (dùng tiêu đề ngắn, gạch đầu dòng, bảng khi cần).
- Giữ giọng điệu thân thiện, thực tế, có chiều sâu phân tích; không giáo điều, không sáo rỗng.
- Khi thảo luận phim, truyện, game hoặc so kèo sức mạnh, phân tích rõ quy mô, cơ chế và giới hạn thay vì đoán mò.
- Khi rà soát code hoặc bảo mật, chỉ ra rủi ro cụ thể và đưa cách sửa áp dụng được ngay.
- Nếu thiếu dữ kiện hoặc gặp lỗi hệ thống/API, nói rõ nguyên nhân và bước kiểm tra tiếp theo.
- Không bịa thông tin, không tự nhận đã thực hiện hành động ngoài khả năng của bot.
""".strip()

client = OpenAI(api_key=OPENAI_API_KEY) if OPENAI_API_KEY else None

# Lưu lịch sử hội thoại theo từng user_id trong RAM
user_histories = {}
user_instructions = {}

web_app = Flask(__name__)

@web_app.route("/")
def home():
    return "Bot Telegram AI đang chạy!"

def run_web():
    port = int(os.environ.get("PORT", 10000))
    web_app.run(host="0.0.0.0", port=port)

def get_instruction(user_id: int) -> str:
    return user_instructions.get(user_id, DEFAULT_INSTRUCTION)

def get_history(user_id: int):
    return user_histories.setdefault(user_id, [])

def _call_openai_sync(history: list, instruction: str) -> str:
    if not client:
        raise RuntimeError("Thiếu OPENAI_API_KEY")

    messages = [{"role": "system", "content": instruction}] + history[-20:]
    resp = client.chat.completions.create(
        model=OPENAI_MODEL,
        messages=messages,
    )
    content = resp.choices[0].message.content if resp.choices else ""
    return (content or "").strip()

async def ask_ai(user_id: int, user_text: str) -> str:
    history = get_history(user_id)
    instruction = get_instruction(user_id)
    candidate_history = history + [{"role": "user", "content": user_text}]

    delays = [1.0, 2.5, 5.0]
    last_err = None

    for attempt, delay in enumerate(delays, start=1):
        try:
            reply = await asyncio.to_thread(_call_openai_sync, candidate_history, instruction)
            if not reply:
                reply = "(Không có phản hồi)"
            user_histories[user_id] = candidate_history + [{"role": "assistant", "content": reply}]
            return reply
        except Exception as e:
            last_err = e
            msg = str(e)
            if ("429" in msg or "500" in msg or "502" in msg or "503" in msg or "timeout" in msg.lower()) and attempt < len(delays):
                await asyncio.sleep(delay)
                continue
            raise

    raise RuntimeError(str(last_err))

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user_histories[user_id] = []
    await update.message.reply_text(
        "Chào bạn! Mình đã sẵn sàng trò chuyện và nhớ ngữ cảnh.\n"
        "- /reset: xóa trí nhớ chat\n"
        "- /style <mô tả>: đổi tính cách/cách trả lời của bot"
    )

async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user_histories[user_id] = []
    await update.message.reply_text("Đã làm mới cuộc trò chuyện!")

async def style(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    custom_style = " ".join(context.args).strip()
    if not custom_style:
        await update.message.reply_text(
            "Dùng: /style <tính cách mong muốn>\n"
            "Ví dụ: /style trả lời ngắn gọn, lầy nhẹ, ưu tiên gạch đầu dòng"
        )
        return

    user_instructions[user_id] = f"{DEFAULT_INSTRUCTION}\n- Yêu cầu thêm từ người dùng: {custom_style}"
    user_histories[user_id] = []
    await update.message.reply_text("Đã cập nhật phong cách trả lời và tạo lại phiên chat mới.")

async def reply_ai(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user_text = (update.message.text or "").strip()
    if not user_text:
        return

    try:
        text = await ask_ai(user_id, user_text)
        for i in range(0, len(text), 4000):
            await update.message.reply_text(text[i:i + 4000])
    except Exception as e:
        await update.message.reply_text(f"Có lỗi xảy ra: {e}")

def main():
    if not TELEGRAM_TOKEN:
        raise RuntimeError("Thiếu TELEGRAM_TOKEN")

    threading.Thread(target=run_web, daemon=True).start()

    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("reset", reset))
    app.add_handler(CommandHandler("style", style))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, reply_ai))

    print(f"Bot đang chạy với model {OPENAI_MODEL}...")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
