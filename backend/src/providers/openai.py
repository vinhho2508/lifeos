from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI

from src.core.database import settings
from src.providers.base import BaseChatProvider
from src.providers.models import reasoning_style


class OpenAIProvider(BaseChatProvider):
    def __init__(self, model: str):
        self.model = model

    def get_langchain_llm(
        self, streaming: bool = False, reasoning_level: str = "off"
    ) -> BaseChatModel:
        extra = {}
        if reasoning_level != "off" and reasoning_style("openai", self.model):
            # Summaries stream as {"type": "reasoning", "summary": [...]} content blocks
            # (Responses API, which `reasoning` switches on).
            extra["reasoning"] = {"effort": reasoning_level, "summary": "auto"}
        return ChatOpenAI(
            openai_api_key=settings.OPENAI_API_KEY,
            model=self.model,
            streaming=streaming,
            **extra,
        )

    def supports_tool_calling(self) -> bool:
        return True

    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def api_key(self) -> str:
        return settings.OPENAI_API_KEY
