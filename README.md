# Bitu

## Overview
- Telegram bot that sends short, sourced news updates on any topic you give it
- Send a topic (for example `AI` or `Melbourne property market`) and get a digest back
- Claude Haiku works out the topic from your message
- Claude Sonnet researches it with web search and writes the digest
- Each reply ends with real token usage and search count
- Runs in Docker, aimed at a Raspberry Pi 5 (arm64), using Telegram long polling so no public IP is needed
- Only allowlisted Telegram chat IDs get a response
- Scheduled updates are planned. `digest.py` is Telegram-agnostic so a scheduler can call it later

## Quick setup
- Create a bot with `@BotFather` on Telegram and copy the token
- Get your numeric chat ID from `@userinfobot`
- Create an Anthropic API key in the Anthropic console
- Create `.env` in the project root (never commit it):
  ```
  ANTHROPIC=your-anthropic-api-key
  TELEGRAMBOT=your-telegram-bot-token
  ALLOWED=your-chat-id
  ```
- `ALLOWED` takes comma-separated chat IDs. The bot refuses to start if it is empty
- Start: `docker compose up -d --build`
- Logs: `docker compose logs -f`
- Stop: `docker compose down`
- Message the bot on Telegram with any topic
- Only one process can poll a bot token at a time, so stop the container before running `bot.py` locally

## Commands
- Any text: treated as a topic, and returns a digest
- `/start`: greeting and help
- `/help`: usage examples
- `/me`: your time zone, topics and times, and 30-day usage

## Config locations
- `.env`: secrets and the allowlist (`ANTHROPIC`, `TELEGRAMBOT`, `ALLOWED`). Optional: `DIGEST_MODEL`, `INTENT_MODEL`, `DB_PATH`
- `config.py`: models, prices (`PRICING_PER_MTOK`), limits, web search settings, blocked domains, `CONTEXT_MESSAGES`, default time zone, file paths
- `prompts/digest.md`: system prompt for the digest. Tone, depth, sources, layout and length are edited here
- `prompts/intent.md`: system prompt for topic extraction
- `docker-compose.yml`: the `prompts/` folder is mounted read-only, so prompt edits apply on the next request without a rebuild
- Code or `config.py` changes need `docker compose up -d --build`
- SQLite database: Docker named volume `bitu_bitu-data`, at `/app/data/bitu.db` inside the container

## Logs
- Every request is logged to the SQLite `logs` table, whatever the outcome
- Events: `ok`, `error`, `other` (not a topic), `rate_limited`, `blocked` (not on allowlist, no reply sent), `command`
- Fields: date, chat ID, username, query, topic, digest output, tokens, searches, cost, error, duration
- View in the terminal (default last 24h):
  - `docker compose exec bitu python logs.py`
  - `docker compose exec bitu python logs.py --last 7d` (units `h` or `d`)
  - `docker compose exec bitu python logs.py --since 2026-12-01` (local date)
- Export CSV to `./exports/` on your machine:
  - `docker compose exec bitu python logs.py --last 30d --csv exports/logs.csv`
- Dates are shown in `DEFAULT_TZ` (stored as UTC). The terminal view shortens text. The CSV has the full query and output
- `exports/` is git-ignored because it holds your queries and digests. `LOG_QUERY_MAX_CHARS` in `config.py` caps stored query length
- Retention: `LOG_RETENTION_DAYS` in `config.py` (default 30, `0` keeps forever). Old rows are deleted at startup and every 6 hours
- Retention applies to the `logs` table only. `deliveries` (dedupe and usage totals) and `messages` (chat history) also hold query and digest text

## Deploy and persistence
- On the Pi: clone the repo, create `.env`, then `docker compose up -d --build`
- Update: `git pull && docker compose up -d --build`. Prompt edits apply without a rebuild
- The database lives in the Docker volume `bitu_bitu-data`. It survives rebuilds, updates, container recreation and reboots
- It is deleted by `docker compose down -v`, `docker volume rm` and `docker system prune --volumes`
- The volume is per machine. Your Mac's data does not move to the Pi, and `.env` is not in git
- Reboots: `restart: unless-stopped` brings the bot back when Docker starts. Check `systemctl is-enabled docker`. A manual `docker compose stop` stays stopped
- Messages sent while the bot was down are ignored, not answered later
- Back up the database now and then: `docker compose cp bitu:/app/data/bitu.db ./exports/bitu-backup.db`

## Project layout
- `bot.py`: Telegram handlers and message sending
- `logs.py`: view and export the request log
- `digest.py`: generates a digest. Run `python digest.py "AI"` for a terminal test (needs a local `.venv` with `pip install -r requirements.txt`)
- `intent.py`: classifies a message and extracts the topic
- `pricing.py`: works out the USD cost of each API response from the prices in `config.py`
- `db.py`: SQLite schema and queries (`users`, `messages`, `subscriptions`, `deliveries`, `logs`)
- `config.py`: settings
- `prompts/`: system prompts

## Example output
```
AI digest, 17 Dec

US states sue AI developers over "ultrahazardous" risks
Reuters reports that five states have sued OpenAI, Anthropic, Google and
others, seeking a court order to block release of AI systems until
independent monitors verify they are "reasonably safe". ...
Source: Reuters via Investing.com

Google pays US$1 billion over Gemini and children
Google agreed to pay US$1 billion after being accused of rolling out
Gemini to users under 13 without parental consent. ...
Source: Reuters via HuffPost

tokens in 47,975 · out 2,661 · searches 3 · ~$0.153
```
- Headlines are bold and sources are links in Telegram
- The `~$` figure is an estimate from list prices (tokens plus $0.01 per web search). The Anthropic SDK does not report per-request cost

## Notes
- One digest uses roughly 30-50k input tokens, mostly web search results, and costs about $0.10-0.15
- If you change `DIGEST_MODEL` or `INTENT_MODEL`, add that model to `PRICING_PER_MTOK` or the cost is left out of the footer
- Limits in `config.py` that are enforced today: `MAX_DIGESTS_PER_HOUR`, `MAX_TOPIC_LENGTH`, `WEB_SEARCH_MAX_USES`, `DIGEST_MAX_TOKENS`
- Not enforced yet: `MIN_INTERVAL_HOURS`, `MAX_RUNS_PER_DAY`, `MAX_SUBS_PER_USER`, `SPEND_CAP_USD_MONTHLY`. They are reserved for scheduling
- Set a monthly spend limit in the Anthropic console as a backstop
