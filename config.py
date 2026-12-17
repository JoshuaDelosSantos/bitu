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
SPEND_CAP_USD_MONTHLY = 10.0

# Paths
DB_PATH = Path(os.environ.get("DB_PATH", BASE_DIR / "data" / "bitu.db"))
PROMPTS_DIR = BASE_DIR / "prompts"
DIGEST_PROMPT_PATH = PROMPTS_DIR / "digest.md"
INTENT_PROMPT_PATH = PROMPTS_DIR / "intent.md"
