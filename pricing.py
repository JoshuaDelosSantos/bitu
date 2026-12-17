import config


def response_cost(model: str, usage) -> float | None:
    """USD cost of one API response from list prices. None if the model has no price."""
    prices = config.PRICING_PER_MTOK.get(model)
    if prices is None:
        return None

    token_cost = (
        usage.input_tokens * prices["input"]
        + (usage.cache_creation_input_tokens or 0) * prices["cache_write"]
        + (usage.cache_read_input_tokens or 0) * prices["cache_read"]
        + usage.output_tokens * prices["output"]
    ) / 1_000_000
    searches = usage.server_tool_use.web_search_requests if usage.server_tool_use else 0
    return token_cost + searches * config.WEB_SEARCH_USD_PER_SEARCH


def add_costs(*costs: float | None) -> float | None:
    """Sum costs; unknown (None) if any part is unknown."""
    return None if any(c is None for c in costs) else sum(costs)
