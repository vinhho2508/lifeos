from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel

from src.core.database import settings
from src.providers.base import BaseChatProvider
from src.providers.models import REASONING_BUDGETS, reasoning_style

# Room for the reply itself on top of the thinking budget (max_tokens covers both).
ANSWER_TOKENS = 8192


class AnthropicProvider(BaseChatProvider):
    def __init__(self, model: str):
        self.model = model

    def get_langchain_llm(
        self, streaming: bool = False, reasoning_level: str = "off"
    ) -> BaseChatModel:
        extra = {}
        if reasoning_level != "off" and reasoning_style("anthropic", self.model):
            budget = REASONING_BUDGETS[reasoning_level]
            extra["thinking"] = {"type": "enabled", "budget_tokens": budget}
            extra["max_tokens"] = budget + ANSWER_TOKENS
        return ChatAnthropic(
            anthropic_api_key=settings.ANTHROPIC_API_KEY,
            model=self.model,
            streaming=streaming,
            **extra,
        )

    def supports_tool_calling(self) -> bool:
        return True

    @property
    def provider_name(self) -> str:
        return "anthropic"

    @property
    def api_key(self) -> str:
        return settings.ANTHROPIC_API_KEY
