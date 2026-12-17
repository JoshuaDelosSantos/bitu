import asyncio
import html
import logging
import re
import time

from telegram import Update
from telegram.constants import ChatAction, ParseMode
from telegram.error import BadRequest
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

import config
import db
from digest import generate_digest
from intent import classify
from pricing import add_costs

# httpx logs full request URLs at INFO, which would include the bot token
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("bitu")

TELEGRAM_LIMIT = 4000
PURGE_INTERVAL_SECONDS = 6 * 60 * 60
busy_chats: set[int] = set()

HELP_TEXT = (
    "Send me any topic and I'll write a short, sourced update on it.\n"
    "Examples: AI, world news, Sydney property market\n\n"
    "/me - your settings and usage\n"
    "/help - this message"
)


def usage_line(tokens_in: int, tokens_out: int, searches: int, cost_usd: float | None) -> str:
    line = f"tokens in {tokens_in:,} · out {tokens_out:,} · searches {searches}"
    return f"{line} · ~${cost_usd:.3f}" if cost_usd is not None else line


def split_message(text: str) -> list[str]:
    chunks: list[str] = []
    current = ""
    for block in text.split("\n\n"):
        if current and len(current) + len(block) + 2 > TELEGRAM_LIMIT:
            chunks.append(current)
            current = ""
        current = f"{current}\n\n{block}" if current else block
    chunks.append(current)
    return [c[:TELEGRAM_LIMIT] for c in chunks]


async def send_html(message, text: str) -> None:
    for chunk in split_message(text):
        try:
            await message.reply_text(
                chunk, parse_mode=ParseMode.HTML, disable_web_page_preview=True
            )
        except BadRequest:
            # Model produced HTML Telegram rejects: send it as plain text instead
            log.warning("HTML rejected by Telegram, falling back to plain text")
            await message.reply_text(html.unescape(re.sub(r"<[^>]+>", "", chunk)))


async def keep_typing(chat) -> None:
    while True:
        await chat.send_action(ChatAction.TYPING)
        await asyncio.sleep(4)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    log_command(update)
    await update.message.reply_text("Bitu is up.\n\n" + HELP_TEXT)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    log_command(update)
    await update.message.reply_text(HELP_TEXT)


async def me(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    log_command(update)
    chat_id = update.message.chat_id
    db.upsert_user(chat_id, update.effective_user.username)
    user = db.get_user(chat_id)
    subs = db.list_subscriptions(chat_id)
    usage = db.usage_last_30_days(chat_id)

    lines = [
        "Your settings",
        f"Time zone: {user['tz'] or config.DEFAULT_TZ + ' (default)'}",
        "Topics:",
    ]
    if subs:
        for s in subs:
            state = "" if s["enabled"] else " (paused)"
            items = f", {s['max_items']} items" if s["max_items"] else ""
            lines.append(f"  • {s['topic']} - {s['schedule']}{items}{state}")
    else:
        lines.append("  none yet (scheduled updates are coming)")
    lines += [
        "",
        f"Last 30 days: {usage['digests']} digests",
        usage_line(usage["tokens_in"], usage["tokens_out"], usage["searches"], usage["cost_usd"]),
    ]
    await update.message.reply_text("\n".join(lines))


def log_command(update: Update) -> None:
    db.log_event(
        update.message.chat_id, update.effective_user.username, "command", update.message.text
    )


async def log_blocked(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Strangers get no reply, but the attempt is recorded."""
    chat = update.effective_chat
    user = update.effective_user
    message = update.effective_message
    if chat is None:
        return
    query = (message.text if message and message.text else "(non-text)")
    db.log_event(chat.id, user.username if user else None, "blocked", query)


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    chat_id = message.chat_id
    text = message.text
    username = update.effective_user.username
    started = time.monotonic()

    def record(event: str, **fields) -> None:
        db.log_event(
            chat_id, username, event, text, duration_s=round(time.monotonic() - started, 2), **fields
        )

    if chat_id in busy_chats:
        await message.reply_text("Still working on your last request.")
        record("rate_limited", error="busy")
        return
    if db.deliveries_last_hour(chat_id) >= config.MAX_DIGESTS_PER_HOUR:
        await message.reply_text("That's the hourly limit for updates. Try again a bit later.")
        record("rate_limited", error="hourly limit")
        return

    busy_chats.add(chat_id)
    typing = asyncio.create_task(keep_typing(message.chat))
    topic = None
    try:
        db.upsert_user(chat_id, username)
        history = db.recent_messages(chat_id, config.CONTEXT_MESSAGES)
        db.save_message(chat_id, "user", text, None)

        intent = await classify(text, history)
        if intent.kind != "digest":
            await message.reply_text(HELP_TEXT)
            record(
                "other",
                tokens_in=intent.tokens_in,
                tokens_out=intent.tokens_out,
                cost_usd=intent.cost_usd,
            )
            return
        topic = intent.topic

        recent = db.recent_headlines(chat_id, topic)
        digest = await generate_digest(topic, recent_headlines=recent)
        if not digest.text:
            raise RuntimeError("empty digest")

        tokens_in = intent.tokens_in + digest.tokens_in
        tokens_out = intent.tokens_out + digest.tokens_out
        cost = add_costs(intent.cost_usd, digest.cost_usd)
        footer = f"\n\n<i>{usage_line(tokens_in, tokens_out, digest.searches, cost)}</i>"
        await send_html(message, digest.text + footer)

        db.log_delivery(chat_id, topic, digest.text, tokens_in, tokens_out, digest.searches, cost)
        db.save_message(chat_id, "assistant", digest.text, tokens_out)
        record(
            "ok",
            topic=topic,
            output=digest.text,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            searches=digest.searches,
            cost_usd=cost,
        )
    except Exception as exc:
        log.exception("request failed")
        db.log_delivery(
            chat_id, (topic or text)[: config.MAX_TOPIC_LENGTH], None, None, None, None,
            error=str(exc)[:200],
        )
        record("error", topic=topic, error=f"{type(exc).__name__}: {exc}"[:500])
        await message.reply_text("Something went wrong generating that. Please try again shortly.")
    finally:
        typing.cancel()
        busy_chats.discard(chat_id)


async def purge_loop() -> None:
    while True:
        try:
            deleted = await asyncio.to_thread(db.purge_logs, config.LOG_RETENTION_DAYS)
            if deleted:
                log.info("Purged %d log rows older than %d days", deleted, config.LOG_RETENTION_DAYS)
        except Exception:
            log.exception("log purge failed")
        await asyncio.sleep(PURGE_INTERVAL_SECONDS)


async def on_startup(app: Application) -> None:
    if config.LOG_RETENTION_DAYS > 0:
        app.bot_data["purge_task"] = asyncio.create_task(purge_loop())


async def on_shutdown(app: Application) -> None:
    task = app.bot_data.get("purge_task")
    if task:
        task.cancel()


def main() -> None:
    if not config.ALLOWED_CHAT_IDS:
        raise RuntimeError("ALLOWED is empty: refusing to start with no allowlist")

    db.init()
    allowed = filters.ChatType.PRIVATE & filters.Chat(chat_id=list(config.ALLOWED_CHAT_IDS))

    app = (
        Application.builder()
        .token(config.TELEGRAM_BOT_TOKEN)
        .concurrent_updates(True)
        .post_init(on_startup)
        .post_shutdown(on_shutdown)
        .build()
    )
    app.add_handler(CommandHandler("start", start, filters=allowed))
    app.add_handler(CommandHandler("help", help_command, filters=allowed))
    app.add_handler(CommandHandler("me", me, filters=allowed))
    app.add_handler(MessageHandler(allowed & filters.TEXT & ~filters.COMMAND, handle_text))
    app.add_handler(MessageHandler(~allowed, log_blocked))
    log.info("Starting bot (allowlist size: %d)", len(config.ALLOWED_CHAT_IDS))
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == "__main__":
    main()
