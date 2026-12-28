"""OpenAI extraction (GPT-4o family) using structured outputs. Optional alternative provider."""
from __future__ import annotations

import base64

from ..config import get_settings
from ..schemas import ExtractionResult
from .claude_extractor import ExtractionError
from .document import PreparedDocument
from .prompts import SYSTEM_PROMPT, USER_PROMPT_TEXT, USER_PROMPT_VISION, with_hints

settings = get_settings()


def extract(doc: PreparedDocument, hints: str | None = None) -> ExtractionResult:
    from openai import OpenAI

    client = OpenAI(api_key=settings.openai_api_key or None, max_retries=4, timeout=180)
    if doc.method == "text":
        user_content: list[dict] = [{"type": "text", "text": USER_PROMPT_TEXT.format(text=doc.text)}]
    else:
        user_content = [
            {"type": "image_url",
             "image_url": {"url": f"data:{mt};base64,{base64.b64encode(data).decode()}", "detail": "high"}}
            for mt, data in doc.images
        ]
        user_content.append({"type": "text", "text": USER_PROMPT_VISION})

    try:
        completion = client.beta.chat.completions.parse(
            model=settings.openai_model,
            messages=[
                {"role": "system", "content": with_hints(SYSTEM_PROMPT, hints)},
                {"role": "user", "content": user_content},
            ],
            response_format=ExtractionResult,
            temperature=0,
        )
    except Exception as exc:  # openai raises many subclasses; surface the message
        raise ExtractionError(f"OpenAI error: {exc}") from exc

    msg = completion.choices[0].message
    if msg.refusal:
        raise ExtractionError(f"The model declined: {msg.refusal}")
    if msg.parsed is None:
        raise ExtractionError("OpenAI returned no parsed output")
    return msg.parsed
