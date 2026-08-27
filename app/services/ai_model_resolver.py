# app/services/ai_model_resolver.py

from __future__ import annotations

import os

import requests


AI_SERVER_BASE_URL = os.getenv(
    "AI_SERVER_BASE_URL",
    "http://192.168.1.184:8000",
).rstrip("/")

AI_GPU_STATUS_URL = os.getenv("AI_GPU_STATUS_URL", "").strip()
AI_TIMEOUT = int(os.getenv("AI_REQUEST_TIMEOUT", "45"))
AI_MODEL_NAME = os.getenv("AI_MODEL_NAME", "auto").strip()


def get_configured_model() -> str | None:
    """
    Use AI_MODEL_NAME if it is explicitly configured.

    AI_MODEL_NAME=auto means resolve the active model dynamically.
    """
    if AI_MODEL_NAME and AI_MODEL_NAME.lower() != "auto":
        return AI_MODEL_NAME

    return None


def get_active_model_from_gpu_status() -> str | None:
    """
    Try to resolve the active model from the shared GPU status service.

    Expected shape:
    {
      "model": {
        "name": "..."
      }
    }
    """
    if not AI_GPU_STATUS_URL:
        return None

    try:
        response = requests.get(
            AI_GPU_STATUS_URL,
            timeout=10,
        )
        response.raise_for_status()
        data = response.json()

        model = data.get("model") or {}
        name = model.get("name")

        if name:
            return name

    except Exception:
        return None

    return None


def get_active_model_from_vllm() -> str | None:
    """
    Try to resolve the active model from the vLLM OpenAI-compatible models endpoint.
    """
    try:
        response = requests.get(
            f"{AI_SERVER_BASE_URL}/v1/models",
            timeout=10,
        )
        response.raise_for_status()
        data = response.json()

        models = data.get("data", [])

        if not models:
            return None

        return models[0].get("id")

    except Exception:
        return None


def resolve_ai_model() -> str:
    """
    Resolve the model DeepFlowAI should use for AI requests.

    Order:
    1. Explicit AI_MODEL_NAME, unless set to auto
    2. Shared GPU status endpoint
    3. vLLM /v1/models
    4. Raise RuntimeError
    """
    model = get_configured_model()
    if model:
        return model

    model = get_active_model_from_gpu_status()
    if model:
        return model

    model = get_active_model_from_vllm()
    if model:
        return model

    raise RuntimeError("No active AI model could be resolved")
