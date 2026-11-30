from __future__ import annotations

import json
import re
import socket
from typing import Any, TypeVar
from urllib.parse import urlsplit

import httpx
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from agent_platform.config import (
    OPENAI_API_KEY,
    OPENAI_BASE_URL,
    OPENAI_MODEL,
    OPENAI_VERIFY_SSL,
)

ModelT = TypeVar("ModelT", bound=BaseModel)
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


class ModelEndpointUnavailableError(RuntimeError):
    """Raised when an opted-in model request cannot reach its configured endpoint."""


def model_endpoint_status() -> dict[str, str]:
    if not OPENAI_API_KEY:
        return {
            "status": "not_configured",
            "message": "AI is not configured. Set OPENAI_API_KEY in the local environment.",
        }
    if not OPENAI_BASE_URL:
        return {
            "status": "configured",
            "message": "The default AI provider is configured; its reachability is not probed.",
        }

    parsed_url = urlsplit(OPENAI_BASE_URL)
    if parsed_url.hostname not in LOCAL_HOSTS:
        return {
            "status": "configured",
            "message": "The configured AI endpoint is set; remote reachability is not probed.",
        }

    port = parsed_url.port or (443 if parsed_url.scheme == "https" else 80)
    try:
        with socket.create_connection((parsed_url.hostname, port), timeout=0.4):
            pass
    except OSError:
        return {
            "status": "unavailable",
            "message": "The local AI proxy is unavailable. Start the proxy, then retry.",
        }
    return {
        "status": "reachable",
        "message": "The local AI proxy is reachable.",
    }


def require_model_endpoint_available() -> None:
    status = model_endpoint_status()
    if status["status"] in {"not_configured", "unavailable"}:
        raise ModelEndpointUnavailableError(status["message"])


def _chat_model_options(http_client: httpx.Client) -> dict[str, Any]:
    options: dict[str, Any] = {
        "model": OPENAI_MODEL,
        "api_key": OPENAI_API_KEY,
        "temperature": 0,
        "timeout": 45,
        "max_retries": 1,
        "http_client": http_client,
    }
    if OPENAI_BASE_URL:
        options["base_url"] = OPENAI_BASE_URL
    return options


def invoke_structured(
    schema: type[ModelT],
    system_prompt: str,
    source_payload: dict[str, Any],
) -> ModelT:
    if not OPENAI_API_KEY:
        raise RuntimeError(
            "OpenAI analysis was requested, but OPENAI_API_KEY is not configured. "
            "Set it in the local environment or project .env file."
        )
    require_model_endpoint_available()

    verify = OPENAI_VERIFY_SSL
    with httpx.Client(timeout=httpx.Timeout(45.0, connect=10.0), verify=verify) as client:
        model = ChatOpenAI(**_chat_model_options(client))
        response = model.with_structured_output(schema).invoke(
            [
                SystemMessage(content=system_prompt),
                HumanMessage(content=json.dumps(source_payload, ensure_ascii=False)),
            ]
        )
    if not isinstance(response, schema):
        raise TypeError("OpenAI returned an invalid structured response")
    return response


def invoke_plain_text(system_prompt: str, source_payload: dict[str, Any]) -> str:
    if not OPENAI_API_KEY:
        raise RuntimeError(
            "The chat assistant needs OPENAI_API_KEY. Add it to the local environment "
            "or project .env file, then restart the dashboard."
        )
    require_model_endpoint_available()

    verify = OPENAI_VERIFY_SSL
    with httpx.Client(timeout=httpx.Timeout(45.0, connect=10.0), verify=verify) as client:
        model = ChatOpenAI(**_chat_model_options(client))
        response = model.invoke(
            [
                SystemMessage(content=system_prompt),
                HumanMessage(content=json.dumps(source_payload, ensure_ascii=False)),
            ]
        )

    answer = response.content
    if not isinstance(answer, str) or not answer.strip():
        raise TypeError("OpenAI returned an empty or non-text chat response")
    plain_text_only = re.compile(
        r"</?[A-Za-z][^>]*>|```|^\s{0,3}#{1,6}\s|^\s*[-*+]\s|"
        r"^\s*\d+[.)]\s|(?:\*\*|__|`)",
        re.MULTILINE,
    )
    if plain_text_only.search(answer):
        raise ValueError("The chat model returned markup instead of plain English. Please retry.")
    return answer.strip()
