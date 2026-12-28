"""Claude extraction with structured outputs (JSON that must match ExtractionResult)."""
from __future__ import annotations

import base64

import anthropic

from ..config import get_settings
from ..schemas import ExtractionResult
from .document import PreparedDocument
from .prompts import SYSTEM_PROMPT, USER_PROMPT_TEXT, USER_PROMPT_VISION, with_hints

settings = get_settings()
_client: anthropic.Anthropic | None = None
_SCHEMA = ExtractionResult.model_json_schema()


class ExtractionError(Exception):
    pass


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        # The SDK retries 429/5xx/connection errors twice by default; allow a bit more for batch days.
        _client = anthropic.Anthropic(api_key=settings.anthropic_api_key or None, max_retries=4, timeout=180)
    return _client


def extract(doc: PreparedDocument, hints: str | None = None) -> ExtractionResult:
    if doc.method == "text":
        content: list[dict] = [{"type": "text", "text": USER_PROMPT_TEXT.format(text=doc.text)}]
    else:
        content = [
            {"type": "image", "source": {"type": "base64", "media_type": mt,
                                         "data": base64.standard_b64encode(data).decode()}}
            for mt, data in doc.images
        ]
        content.append({"type": "text", "text": USER_PROMPT_VISION})

    try:
        response = _get_client().beta.messages.create(
            model=settings.anthropic_model,
            max_tokens=16000,
            system=with_hints(SYSTEM_PROMPT, hints),
            messages=[{"role": "user", "content": content}],
            output_config={
                "effort": settings.anthropic_effort,
                "format": {"type": "json_schema", "schema": _SCHEMA},
            },
            # If a safety classifier declines (rare false positive on financial docs),
            # the API re-runs the request on a fallback model inside the same call.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.RateLimitError as exc:
        raise ExtractionError("Claude rate limit reached, try again shortly") from exc
    except anthropic.BadRequestError as exc:
        raise ExtractionError(f"Claude rejected the request: {exc.message}") from exc
    except anthropic.APIStatusError as exc:
        raise ExtractionError(f"Claude API error {exc.status_code}: {exc.message}") from exc
    except anthropic.APIConnectionError as exc:
        raise ExtractionError("Could not reach the Claude API") from exc

    if response.stop_reason == "refusal":
        raise ExtractionError("The model declined to process this document")
    if response.stop_reason == "max_tokens":
        raise ExtractionError("Extraction output was cut off (document too long)")

    text = "".join(b.text for b in response.content if b.type == "text")
    try:
        return ExtractionResult.model_validate_json(text)
    except ValueError as exc:
        raise ExtractionError(f"Model output did not match the schema: {exc}") from exc
