from langchain_core.language_models import BaseChatModel
from langchain_google_genai import ChatGoogleGenerativeAI

from src.core.database import settings
from src.providers.base import BaseChatProvider
from src.providers.models import REASONING_BUDGETS, reasoning_style


class GeminiProvider(BaseChatProvider):
    def __init__(self, model: str):
        self.model = model

    def get_langchain_llm(
        self, streaming: bool = False, reasoning_level: str = "off"
    ) -> BaseChatModel:
        extra = {}
        if reasoning_level != "off" and reasoning_style("gemini", self.model):
            extra["thinking_budget"] = REASONING_BUDGETS[reasoning_level]
            extra["include_thoughts"] = True
        return ChatGoogleGenerativeAI(
            google_api_key=settings.GEMINI_API_KEY,
            model=self.model,
            streaming=streaming,
            **extra,
        )

    def supports_tool_calling(self) -> bool:
        return True

    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def api_key(self) -> str:
        return settings.GEMINI_API_KEY
