from abc import ABC, abstractmethod
from typing import TypeVar

from pydantic import BaseModel


T = TypeVar("T", bound=BaseModel)


class BaseLLMProvider(ABC):

    @abstractmethod
    def health_check(self) -> bool:

        raise NotImplementedError

    @abstractmethod
    def generate(
        self,
        messages: list[dict[str, str]],
    ) -> str:

        raise NotImplementedError

    @abstractmethod
    def generate_structured(
        self,
        messages: list[dict[str, str]],
        response_schema: type[T],
    ) -> T:

        raise NotImplementedError