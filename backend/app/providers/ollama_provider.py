import re

import httpx

from pydantic import BaseModel, ValidationError

from app.core.config import settings
from app.core.logging import get_logger

from app.core.exceptions import (
    LLMException,
    InvalidModelResponseException,
)

from app.providers.base import (
    BaseLLMProvider,
    T,
)


logger = get_logger(__name__)


class OllamaProvider(BaseLLMProvider):

    def __init__(self):

        self.base_url = settings.ollama_base_url
        self.model = settings.ollama_model

    # ==================================================
    # LOCAL MODEL AVAILABILITY
    # ==================================================

    def health_check(self) -> bool:

        try:

            with httpx.Client(
                timeout=5,
                trust_env=False,
                follow_redirects=False,
            ) as client:

                response = client.get(
                    f"{self.base_url}/api/tags"
                )

                response.raise_for_status()

                models = response.json().get(
                    "models",
                    [],
                )

                available_models = {
                    model.get("name")
                    for model in models
                    if isinstance(model, dict)
                }

                return self.model in available_models

        except (
            httpx.HTTPError,
            ValueError,
            AttributeError,
        ) as exc:

            logger.warning(
                "Ollama availability check failed: %s",
                type(exc).__name__,
            )

            return False

    # ==================================================
    # MODEL FAMILY DETECTION
    # ==================================================

    def _is_qwen3(self) -> bool:

        model_family = self.model.lower().split(":")[0]

        return model_family == "qwen3"

    # ==================================================
    # PREPARE MODEL MESSAGES
    # ==================================================

    def _prepare_messages(
        self,
        messages: list[dict[str, str]],
    ) -> list[dict[str, str]]:

        prepared = [
            dict(message)
            for message in messages
        ]

        if not self._is_qwen3():
            return prepared

        # Append the Qwen3 non-thinking instruction
        # without modifying the original message list.

        for message in reversed(prepared):

            if message.get("role") == "user":

                message["content"] = (
                    message["content"].rstrip()
                    + "\n/no_think"
                )

                break

        return prepared

    # ==================================================
    # FINAL RESPONSE VALIDATION
    # ==================================================

    def _validate_response(
        self,
        result: dict,
    ) -> str:

        if not isinstance(result, dict):

            logger.error(
                "Invalid Ollama response structure"
            )

            raise InvalidModelResponseException()

        done = result.get("done")
        done_reason = result.get("done_reason")

        duration = result.get("total_duration")

        duration_seconds = (
            round(duration / 1_000_000_000, 2)
            if isinstance(duration, (int, float))
            else None
        )

        logger.info(
            "Ollama completion | Model: %s | "
            "Done: %s | Reason: %s | "
            "Input tokens: %s | Output tokens: %s | "
            "Duration: %s seconds",
            self.model,
            done,
            done_reason,
            result.get("prompt_eval_count"),
            result.get("eval_count"),
            duration_seconds,
        )

        # Never accept an incomplete generation.

        if done is not True:

            logger.error(
                "Ollama generation did not complete"
            )

            raise InvalidModelResponseException()

        if done_reason != "stop":

            logger.error(
                "Ollama generation did not finish normally | "
                "Reason: %s",
                done_reason,
            )

            raise InvalidModelResponseException()

        message = result.get("message")

        if not isinstance(message, dict):

            logger.error(
                "Ollama returned an invalid message"
            )

            raise InvalidModelResponseException()

        content = message.get("content")

        if not isinstance(content, str):

            raise InvalidModelResponseException()

        content = content.strip()

        # Some Qwen templates may return an empty
        # thinking block even in non-thinking mode.

        content = re.sub(
            r"^\s*<think>\s*</think>\s*",
            "",
            content,
            count=1,
            flags=re.IGNORECASE,
        ).strip()

        # Reject reasoning text embedded in the final
        # answer instead of displaying it to patients.

        if re.search(
            r"</?think\b[^>]*>",
            content,
            flags=re.IGNORECASE,
        ):

            logger.error(
                "Unexpected reasoning markers in final content"
            )

            raise InvalidModelResponseException()

        if not content:

            logger.error(
                "Ollama returned empty final content"
            )

            raise InvalidModelResponseException()

        if message.get("thinking"):

            logger.warning(
                "Model produced separate reasoning output"
            )

        logger.info(
            "Local generation completed | "
            "Model: %s | Response characters: %s",
            self.model,
            len(content),
        )

        return content

    # ==================================================
    # INTERNAL CHAT REQUEST
    # ==================================================

    def _chat(
        self,
        messages: list[dict[str, str]],
        response_schema: type[BaseModel] | None = None,
    ) -> str:

        prepared_messages = self._prepare_messages(
            messages
        )

        payload = {

            "model": self.model,

            "messages": prepared_messages,

            "stream": False,

            "keep_alive": settings.llm_keep_alive,

            "options": {

                "temperature": (
                    0.2
                    if response_schema is not None
                    else settings.llm_temperature
                ),

                "num_predict": settings.llm_max_tokens,

                "num_ctx": settings.llm_context_length,

                "top_p": 0.8,

                "top_k": 20,

                "repeat_penalty": 1.1,
            },
        }

        # Qwen3-specific reasoning control.

        if self._is_qwen3():

            payload["think"] = False

        # JSON schema-constrained generation.

        if response_schema is not None:

            payload["format"] = (
                response_schema.model_json_schema()
            )

        try:

            with httpx.Client(

                timeout=httpx.Timeout(
                    settings.llm_timeout_seconds,
                    connect=5,
                ),

                trust_env=False,

                follow_redirects=False,

            ) as client:

                response = client.post(

                    f"{self.base_url}/api/chat",

                    json=payload,
                )

                response.raise_for_status()

                result = response.json()

        except httpx.HTTPStatusError as exc:

            logger.error(
                "Ollama HTTP error | Status: %s",
                exc.response.status_code,
            )

            raise LLMException() from None

        except httpx.TimeoutException:

            logger.error(
                "Local model generation timed out"
            )

            raise LLMException() from None

        except httpx.HTTPError as exc:

            logger.error(
                "Ollama connection failed | Type: %s",
                type(exc).__name__,
            )

            raise LLMException() from None

        except ValueError:

            logger.error(
                "Ollama returned an invalid JSON response"
            )

            raise InvalidModelResponseException() from None

        return self._validate_response(result)

    # ==================================================
    # TEXT GENERATION
    # ==================================================

    def generate(
        self,
        messages: list[dict[str, str]],
    ) -> str:

        return self._chat(messages)

    # ==================================================
    # STRUCTURED GENERATION
    # ==================================================

    def generate_structured(
        self,
        messages: list[dict[str, str]],
        response_schema: type[T],
    ) -> T:

        content = self._chat(

            messages=messages,

            response_schema=response_schema,
        )

        try:

            return response_schema.model_validate_json(

                content,

                strict=True,
            )

        except ValidationError:

            logger.error(
                "Structured LLM response validation failed"
            )

            raise InvalidModelResponseException() from None