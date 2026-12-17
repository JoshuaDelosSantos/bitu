import re
from dataclasses import dataclass

from anthropic import AsyncAnthropic

import config
from pricing import response_cost
claude = AsyncAnthropic(api_key=config.ANTHROPIC_API_KEY)

ROUTE_TOOL = {
    "name": "route",
    "description": "Classify the user's message and extract the topic.",
    "input_schema": {
        "type": "object",
        "properties": {
            "intent": {"type": "string", "enum": ["digest", "other"]},
            "topic": {"type": "string"},
        },
        "required": ["intent", "topic"],
    },
}
HISTORY_CHARS = 500


@dataclass
class Intent:
    kind: str  # "digest" or "other"
    topic: str
    tokens_in: int
    tokens_out: int
    cost_usd: float | None

def _clean_topic(topic: str) -> str:
    return re.sub(r"\s+", " ", topic).strip()[: config.MAX_TOPIC_LENGTH]


async def classify(text: str, history: list[dict] | None = None) -> Intent:
    messages = [
        {"role": m["role"], "content": m["content"][:HISTORY_CHARS]} for m in (history or [])
    ]
    messages.append({"role": "user", "content": text[: config.MAX_TOPIC_LENGTH * 5]})

    response = await claude.messages.create(
        model=config.INTENT_MODEL,
        max_tokens=200,
        system=config.INTENT_PROMPT_PATH.read_text(),
        tools=[ROUTE_TOOL],
        tool_choice={"type": "tool", "name": "route"},
        messages=messages,
    )
    usage = response.usage
    tokens_in = usage.input_tokens + (usage.cache_creation_input_tokens or 0) + (
        usage.cache_read_input_tokens or 0
    )

    call = next((b for b in response.content if b.type == "tool_use"), None)
    kind = call.input.get("intent") if call else "other"
    topic = _clean_topic(str(call.input.get("topic", ""))) if call else ""
    if kind != "digest" or not topic:
        kind, topic = "other", ""
    return Intent(kind, topic, tokens_in, usage.output_tokens, response_cost(config.INTENT_MODEL, usage))
