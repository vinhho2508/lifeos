AVAILABLE_PROVIDERS = {
    "openai": {
        "name": "OpenAI",
        "models": ["gpt-5.4", "gpt-5.4-mini", "gpt-5.4-nano", "gpt-5.2"],
        "default_model": "gpt-5.4-nano",
    },
    "gemini": {
        "name": "Google Gemini",
        "models": ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash"],
        "default_model": "gemini-2.5-flash",
    },
    "anthropic": {
        "name": "Anthropic Claude",
        "models": [
            "claude-sonnet-4-20250514",
            "claude-3-5-sonnet-20241022",
            "claude-3-haiku-20240307",
        ],
        "default_model": "claude-sonnet-4-20250514",
    },
}

# Reasoning the user can turn up or down in Settings (UserSettings.reasoning_level).
REASONING_LEVELS = ("off", "low", "medium", "high")
DEFAULT_REASONING_LEVEL = "low"

# How each model reasons, by provider. Models not listed cannot reason: the level is
# ignored for them (the plan and narration still show the agent's work).
#   openai_effort     Responses API `reasoning={"effort", "summary"}`
#   anthropic_budget  extended thinking with `budget_tokens` (pre-4.7 Claude models)
#   gemini_budget     `thinking_budget` + `include_thoughts` (Gemini 2.5)
REASONING_STYLES = {
    "openai": {
        "gpt-5.4": "openai_effort",
        "gpt-5.4-mini": "openai_effort",
        "gpt-5.4-nano": "openai_effort",
        "gpt-5.2": "openai_effort",
    },
    "anthropic": {"claude-sonnet-4-20250514": "anthropic_budget"},
    "gemini": {"gemini-2.5-flash": "gemini_budget", "gemini-2.5-pro": "gemini_budget"},
}

# Thinking-token budgets per level, for the budget styles.
REASONING_BUDGETS = {"low": 1024, "medium": 4096, "high": 12000}


def reasoning_style(provider: str, model: str) -> str | None:
    return REASONING_STYLES.get(provider, {}).get(model)


def reasoning_models() -> dict[str, list[str]]:
    """Per provider, the models that can reason (for the Settings page)."""
    return {provider: list(models) for provider, models in REASONING_STYLES.items()}
