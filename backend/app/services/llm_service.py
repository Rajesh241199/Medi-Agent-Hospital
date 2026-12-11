from functools import lru_cache

from app.core.config import settings

from app.providers.base import (
    BaseLLMProvider,
    T,
)

from app.providers.ollama_provider import (
    OllamaProvider,
)


@lru_cache(maxsize=1)
def get_llm_provider() -> BaseLLMProvider:

    if settings.llm_provider == "ollama":

        return OllamaProvider()

    raise RuntimeError(
        "Unsupported LLM provider"
    )


class LLMService:

    def __init__(
        self,
        provider: BaseLLMProvider,
    ):

        self.provider = provider

    def health_check(self) -> bool:

        return self.provider.health_check()

    def generate(
        self,
        system_prompt: str,
        user_prompt: str,
    ) -> str:

        messages = [

            {
                "role": "system",
                "content": system_prompt,
            },

            {
                "role": "user",
                "content": user_prompt,
            },
        ]

        return self.provider.generate(messages)

    def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[T],
    ) -> T:

        messages = [

            {
                "role": "system",
                "content": system_prompt,
            },

            {
                "role": "user",
                "content": user_prompt,
            },
        ]

        return self.provider.generate_structured(
            messages,
            response_schema,
        )


llm_service = LLMService(
    provider=get_llm_provider()
)