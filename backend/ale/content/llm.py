"""Sending a request to a language model."""

import base64
from dataclasses import dataclass
from typing import Any, Protocol

import anthropic

from ale.content.generate import Request, reply_schema

MAX_OUTPUT_TOKENS = 64_000
# The API limits a whole request to 32 MB, and base64 adds a third.
MAX_PDF_BYTES = 22 * 1024 * 1024
_FALLBACK_BETA = "server-side-fallback-2026-07-01"

# US dollars per million tokens, input and output.
# https://platform.claude.com/docs/en/about-claude/pricing
PRICES: dict[str, tuple[float, float]] = {
    "claude-opus-5-6": (4.0, 20.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-opus-5": (5.0, 25.0),
    "claude-opus-4-8": (5.0, 25.0),
    "claude-sonnet-5-6": (2.0, 10.0),
    "claude-sonnet-5-5": (2.0, 10.0),
}
# Tokens written per question, thinking included. A guess until real jobs are measured.
OUTPUT_TOKENS_PER_QUESTION = (300, 1_200)


class GenerationFailed(Exception):
    """`code` is stable, for the UI to translate."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Reply:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float | None  # None when the price of the model is not known


@dataclass(frozen=True)
class Estimate:
    input_tokens: int
    low_usd: float | None
    high_usd: float | None


class LanguageModel(Protocol):
    name: str

    def is_available(self) -> bool: ...

    def estimate(self, request: Request, pdf: bytes | None, question_count: int) -> Estimate: ...

    def generate(self, request: Request, pdf: bytes | None) -> Reply: ...


class Claude:
    def __init__(self, model: str, client: anthropic.Anthropic | None = None) -> None:
        self.name = model
        # Finds ANTHROPIC_API_KEY or an `ant auth login` profile by itself.
        self._client = client or anthropic.Anthropic()

    def is_available(self) -> bool:
        client = self._client
        return bool(client.api_key or client.auth_token or client.credentials)

    def estimate(self, request: Request, pdf: bytes | None, question_count: int) -> Estimate:
        """Counting tokens is free, but it does send the material to the API."""
        try:
            count = self._client.beta.messages.count_tokens(**self._input(request, pdf))
        except anthropic.AnthropicError as error:
            raise GenerationFailed(_error_code(error)) from error
        tokens = count.input_tokens
        low, high = (tokens_each * question_count for tokens_each in OUTPUT_TOKENS_PER_QUESTION)
        return Estimate(tokens, _cost(self.name, tokens, low), _cost(self.name, tokens, high))

    def generate(self, request: Request, pdf: bytes | None) -> Reply:
        try:
            with self._client.beta.messages.stream(
                **self._input(request, pdf),
                max_tokens=MAX_OUTPUT_TOKENS,
                # Harmless biology can trip the safety classifiers; another model then answers.
                fallbacks="default",
                betas=[_FALLBACK_BETA],
            ) as stream:
                message = stream.get_final_message()
        except anthropic.AnthropicError as error:
            raise GenerationFailed(_error_code(error)) from error

        if message.stop_reason != "end_turn":
            codes = {
                "refusal": "llm_refused",
                "max_tokens": "llm_too_long",
                "schema_enforcement_failed": "llm_bad_reply",
            }
            raise GenerationFailed(codes.get(message.stop_reason or "", "llm_failed"))
        texts = [block.text for block in message.content if block.type == "text"]
        if not texts:
            raise GenerationFailed("llm_bad_reply")
        usage = message.usage
        input_tokens = (
            usage.input_tokens
            + (usage.cache_creation_input_tokens or 0)
            + (usage.cache_read_input_tokens or 0)
        )
        return Reply(
            text=texts[-1],
            model=message.model,
            input_tokens=input_tokens,
            output_tokens=usage.output_tokens,
            cost_usd=_cost(message.model, input_tokens, usage.output_tokens),
        )

    def _input(self, request: Request, pdf: bytes | None) -> dict[str, Any]:
        content: list[dict[str, Any]] = []
        if pdf is not None:
            if len(pdf) > MAX_PDF_BYTES:
                raise GenerationFailed("pages_too_large")
            data = base64.standard_b64encode(pdf).decode()
            source = {"type": "base64", "media_type": "application/pdf", "data": data}
            content.append({"type": "document", "source": source})
        elif request.material:
            content.append({"type": "text", "text": request.material})
        content.append({"type": "text", "text": request.instruction})
        return {
            "model": self.name,
            "system": request.system,
            "messages": [{"role": "user", "content": content}],
            "output_config": {
                "effort": "medium",
                "format": {"type": "json_schema", "schema": reply_schema()},
            },
        }


def _cost(model: str, input_tokens: int, output_tokens: int) -> float | None:
    if model not in PRICES:
        return None
    input_price, output_price = PRICES[model]
    return (input_tokens * input_price + output_tokens * output_price) / 1_000_000


def _error_code(error: anthropic.AnthropicError) -> str:
    match error:
        case anthropic.AuthenticationError() | anthropic.PermissionDeniedError():
            return "llm_key_rejected"
        case anthropic.RateLimitError():
            return "llm_rate_limited"
        case anthropic.NotFoundError():
            return "llm_unknown_model"
        case anthropic.APIStatusError(status_code=status) if status < 500:
            return "llm_request_rejected"
        case anthropic.APIStatusError() | anthropic.APIConnectionError():
            return "llm_unreachable"
    return "llm_failed"
