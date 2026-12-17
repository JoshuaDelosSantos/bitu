import logging

from anthropic import AsyncAnthropic
from telegram import Update
from telegram.ext import Application, ContextTypes, MessageHandler, CommandHandler, filters

import config
import db

# httpx logs full request URLs at INFO, which would include the bot token
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("bitu")

claude = AsyncAnthropic(api_key=config.ANTHROPIC_API_KEY)
MAX_ECHO_CHARS = 3900


async def count_tokens(text: str) -> int | None:
    try:
        result = await claude.messages.count_tokens(
            model=config.INTENT_MODEL,
            messages=[{"role": "user", "content": text}],
        )
        return result.input_tokens
    except Exception:
        log.exception("token count failed")
        return None


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text("Bitu is up. Send me a message and I'll echo it back.")


async def echo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    chat_id = message.chat_id
    text = message.text[:MAX_ECHO_CHARS]

    db.upsert_user(chat_id, update.effective_user.username)
    tokens = await count_tokens(text)
    db.save_message(chat_id, "user", text, tokens)

    # The reply is the same text, so its token count is identical
    reply = text
    if tokens is not None:
        reply += f"\n\n— tokens in: {tokens} · out: {tokens}"
    await message.reply_text(reply)
    db.save_message(chat_id, "assistant", text, tokens)


def main() -> None:
    if not config.ALLOWED_CHAT_IDS:
        raise RuntimeError("ALLOWED is empty: refusing to start with no allowlist")

    db.init()
    allowed = filters.ChatType.PRIVATE & filters.Chat(chat_id=list(config.ALLOWED_CHAT_IDS))

    app = Application.builder().token(config.TELEGRAM_BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start, filters=allowed))
    app.add_handler(MessageHandler(allowed & filters.TEXT & ~filters.COMMAND, echo))
    log.info("Starting bot (allowlist size: %d)", len(config.ALLOWED_CHAT_IDS))
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == "__main__":
    main()
