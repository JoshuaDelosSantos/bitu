import asyncio
import logging
import sys
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from anthropic import AsyncAnthropic

import config
from pricing import add_costs, response_cost

log = logging.getLogger("bitu")
claude = AsyncAnthropic(api_key=config.ANTHROPIC_API_KEY)
MAX_PAUSE_CONTINUATIONS = 3


@dataclass
class Digest:
    text: str
    tokens_in: int
    tokens_out: int
    searches: int
    cost_usd: float | None


def _user_message(topic: str, max_items: int | None, recent_headlines: list[str]) -> str:
    today = datetime.now(ZoneInfo(config.DEFAULT_TZ)).strftime("%A %d %B %Y")
    parts = [f"Today: {today}", f"Topic: <topic>{topic}</topic>"]
    if max_items:
        parts.append(f"Items wanted: {max_items}")
    if recent_headlines:
        recent = "\n".join(f"- {h}" for h in recent_headlines)
        parts.append(f"Recently sent:\n{recent}")
    return "\n".join(parts)


async def generate_digest(
    topic: str,
    max_items: int | None = None,
    recent_headlines: list[str] | None = None,
) -> Digest:
    """Telegram-agnostic: used by on-demand requests now and by the scheduler later."""
    system = config.DIGEST_PROMPT_PATH.read_text()
    messages = [
        {"role": "user", "content": _user_message(topic, max_items, recent_headlines or [])}
    ]
    tools = [{
        "type": "web_search_20250305",
        "name": "web_search",
        "max_uses": config.WEB_SEARCH_MAX_USES,
        "blocked_domains": config.WEB_SEARCH_BLOCKED_DOMAINS,
    }]

    tokens_in = tokens_out = searches = 0
    cost: float | None = 0.0
    text = ""
    for _ in range(MAX_PAUSE_CONTINUATIONS + 1):
        response = await claude.messages.create(
            model=config.DIGEST_MODEL,
            max_tokens=config.DIGEST_MAX_TOKENS,
            system=system,
            tools=tools,
            messages=messages,
        )
        usage = response.usage
        tokens_in += (
            usage.input_tokens
            + (usage.cache_creation_input_tokens or 0)
            + (usage.cache_read_input_tokens or 0)
        )
        tokens_out += usage.output_tokens
        searches += usage.server_tool_use.web_search_requests if usage.server_tool_use else 0
        cost = add_costs(cost, response_cost(config.DIGEST_MODEL, usage))
        text += "".join(b.text for b in response.content if b.type == "text")

        if response.stop_reason != "pause_turn":
            if response.stop_reason == "max_tokens":
                log.warning("digest truncated at max_tokens for topic %r", topic)
            break
        messages.append({"role": "assistant", "content": response.content})

    return Digest(text.strip(), tokens_in, tokens_out, searches, cost)


if __name__ == "__main__":
    topic = " ".join(sys.argv[1:]) or "AI"
    result = asyncio.run(generate_digest(topic))
    print(result.text)
    cost = f" · ~${result.cost_usd:.3f}" if result.cost_usd is not None else ""
    print(f"\n[in {result.tokens_in} · out {result.tokens_out} · searches {result.searches}{cost}]")
