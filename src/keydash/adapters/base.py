from abc import ABC, abstractmethod

from keydash.domain import Prompt, PromptResult, Secret


class ProviderAdapter(ABC):
    @abstractmethod
    def test_prompt(self, request: Prompt, secret: Secret) -> PromptResult: ...
