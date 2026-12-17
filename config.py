import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent

# Under Docker the variables come from env_file; locally they come from .env.
# Real environment variables win over the file.
load_dotenv(BASE_DIR / ".env")


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


# Secrets (never hardcode, never log)
ANTHROPIC_API_KEY = _required("ANTHROPIC")
TELEGRAM_BOT_TOKEN = _required("TELEGRAMBOT")

# Empty allowlist means nobody is allowed (fail closed)
ALLOWED_CHAT_IDS = frozenset(
    int(x) for x in os.environ.get("ALLOWED", "").split(",") if x.strip()
)

# Models named by task, not size. IDs verified against the Anthropic models API.
DIGEST_MODEL = os.environ.get("DIGEST_MODEL", "claude-sonnet-5-5")
INTENT_MODEL = os.environ.get("INTENT_MODEL", "claude-haiku-4-5")

# Limits, enforced by the service layer (not the prompt)
MIN_INTERVAL_HOURS = 1
MAX_RUNS_PER_DAY = 5
MAX_SUBS_PER_USER = 10
MAX_TOPIC_LENGTH = 100
MAX_DIGESTS_PER_HOUR = 6
SPEND_CAP_USD_MONTHLY = 10.0
LOG_QUERY_MAX_CHARS = 1000
# Request logs older than this are deleted automatically. 0 = keep forever.
LOG_RETENTION_DAYS = 30

# Past messages sent to the intent model as context. 0 = every message stands alone.
CONTEXT_MESSAGES = 0

# Digest generation
DEFAULT_TZ = "Australia/Melbourne"
DIGEST_MAX_TOKENS = 4000
WEB_SEARCH_MAX_USES = 5
WEB_SEARCH_BLOCKED_DOMAINS = [
    "reddit.com", "x.com", "twitter.com", "facebook.com",
    "instagram.com", "tiktok.com", "quora.com",
]
RECENT_HEADLINES_DAYS = 3
RECENT_HEADLINES_MAX = 40

# List prices, USD per million tokens (cache_write = 5 minute cache).
# Source: platform.claude.com/docs/en/about-claude/pricing. Update when models or prices change.
# A model missing from this table shows no cost rather than a guess.
PRICING_PER_MTOK = {
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cache_write": 2.50, "cache_read": 0.10},
    "claude-haiku-4-5": {"input": 1.00, "output": 5.00, "cache_write": 1.25, "cache_read": 0.10},
}
WEB_SEARCH_USD_PER_SEARCH = 0.01

# Paths
DB_PATH = Path(os.environ.get("DB_PATH", BASE_DIR / "data" / "bitu.db"))
PROMPTS_DIR = BASE_DIR / "prompts"
DIGEST_PROMPT_PATH = PROMPTS_DIR / "digest.md"
INTENT_PROMPT_PATH = PROMPTS_DIR / "intent.md"
