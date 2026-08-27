# app/services/ai.py

from __future__ import annotations

import json
import os
import re
from typing import Any

import requests

from app.services.ai_model_resolver import resolve_ai_model


AI_SERVER_BASE_URL = os.getenv(
    "AI_SERVER_BASE_URL",
    "http://192.168.1.184:8000",
).rstrip("/")

AI_REQUEST_TIMEOUT = int(os.getenv("AI_REQUEST_TIMEOUT", "45"))
AI_TEMPERATURE = float(os.getenv("AI_TEMPERATURE", "0.3"))
AI_MAX_TOKENS = int(os.getenv("AI_MAX_TOKENS", "1200"))


class AIServiceError(RuntimeError):
    """
    Raised when the shared local AI/vLLM service cannot complete a request.
    """


def ask_ai(
    prompt: str,
    system_prompt: str | None = None,
    context: dict[str, Any] | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> str:
    """
    Send a chat-completion request to the shared local vLLM service.

    This is the main low-level AI helper used by DeepFlowAI services.
    """
    prompt = (prompt or "").strip()

    if not prompt:
        raise AIServiceError("Prompt is required.")

    model_name = _resolve_model_or_raise()
    url = _chat_completions_url()

    payload = {
        "model": model_name,
        "temperature": AI_TEMPERATURE if temperature is None else temperature,
        "max_tokens": AI_MAX_TOKENS if max_tokens is None else max_tokens,
        "messages": _build_messages(
            prompt=prompt,
            system_prompt=system_prompt,
            context=context or {},
        ),
    }

    data = _post_chat_completion(
        url=url,
        payload=payload,
    )

    return _extract_message_content(data)


def ask_ai_json(
    prompt: str,
    system_prompt: str | None = None,
    context: dict[str, Any] | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    """
    Ask the local model for a JSON response and parse it.

    Local models may occasionally wrap JSON in extra text, so this function
    attempts direct JSON parsing first, then extracts the first JSON object.
    """
    content = ask_ai(
        prompt=prompt,
        system_prompt=system_prompt,
        context=context,
        temperature=temperature,
        max_tokens=max_tokens,
    )

    parsed = _parse_json_object(content)

    if parsed is None:
        raise AIServiceError(
            f"AI did not return valid JSON. Response preview: {content[:500]}"
        )

    return parsed


def ai_health_check() -> dict[str, Any]:
    """
    Lightweight health check for the configured AI service.

    Returns status, resolved model, and endpoint details.
    """
    try:
        model_name = resolve_ai_model()

        return {
            "status": "ok",
            "base_url": AI_SERVER_BASE_URL,
            "chat_url": _chat_completions_url(),
            "model": model_name,
        }

    except Exception as exc:
        return {
            "status": "error",
            "base_url": AI_SERVER_BASE_URL,
            "chat_url": _chat_completions_url(),
            "error": str(exc),
        }


def build_chat_payload(
    prompt: str,
    system_prompt: str | None = None,
    context: dict[str, Any] | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    model_name: str | None = None,
) -> dict[str, Any]:
    """
    Build a vLLM/OpenAI-compatible chat-completion payload.

    Useful for tests, debugging, or future services that need to inspect
    the payload before sending.
    """
    prompt = (prompt or "").strip()

    if not prompt:
        raise AIServiceError("Prompt is required.")

    resolved_model = model_name or _resolve_model_or_raise()

    return {
        "model": resolved_model,
        "temperature": AI_TEMPERATURE if temperature is None else temperature,
        "max_tokens": AI_MAX_TOKENS if max_tokens is None else max_tokens,
        "messages": _build_messages(
            prompt=prompt,
            system_prompt=system_prompt,
            context=context or {},
        ),
    }


def _resolve_model_or_raise() -> str:
    try:
        model_name = resolve_ai_model()
    except Exception as exc:
        raise AIServiceError(
            f"No available AI model could be resolved: {exc}"
        ) from exc

    if not model_name:
        raise AIServiceError("No available AI model could be resolved.")

    return model_name


def _chat_completions_url() -> str:
    return f"{AI_SERVER_BASE_URL}/v1/chat/completions"


def _build_messages(
    prompt: str,
    system_prompt: str | None,
    context: dict[str, Any],
) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []

    if system_prompt and system_prompt.strip():
        messages.append({
            "role": "system",
            "content": system_prompt.strip(),
        })

    messages.append({
        "role": "user",
        "content": _build_user_prompt(
            prompt=prompt,
            context=context,
        ),
    })

    return messages


def _build_user_prompt(
    prompt: str,
    context: dict[str, Any],
) -> str:
    if not context:
        return prompt.strip()

    return f"""
User request:
{prompt.strip()}

Context:
{json.dumps(context, indent=2, default=str)}
""".strip()


def _post_chat_completion(
    url: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    try:
        response = requests.post(
            url,
            json=payload,
            timeout=AI_REQUEST_TIMEOUT,
        )
        response.raise_for_status()

    except requests.Timeout as exc:
        raise AIServiceError(
            f"AI request timed out after {AI_REQUEST_TIMEOUT} seconds."
        ) from exc

    except requests.ConnectionError as exc:
        raise AIServiceError(
            f"Could not connect to AI service at {url}."
        ) from exc

    except requests.HTTPError as exc:
        response_text = getattr(exc.response, "text", "") if exc.response else ""
        raise AIServiceError(
            f"AI service returned HTTP error: {exc}; body={response_text[:500]}"
        ) from exc

    except requests.RequestException as exc:
        raise AIServiceError(
            f"AI request failed: {type(exc).__name__}: {exc}"
        ) from exc

    try:
        return response.json()

    except ValueError as exc:
        raise AIServiceError(
            f"AI service returned non-JSON response: {response.text[:500]}"
        ) from exc


def _extract_message_content(
    data: dict[str, Any],
) -> str:
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise AIServiceError(
            f"Unexpected AI response shape: {data}"
        ) from exc

    if content is None:
        return ""

    return str(content).strip()


def _parse_json_object(
    raw: str,
) -> dict[str, Any] | None:
    raw = (raw or "").strip()

    if not raw:
        return None

    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None

    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw, re.DOTALL)

        if not match:
            return None

        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else None

        except json.JSONDecodeError:
            return None
