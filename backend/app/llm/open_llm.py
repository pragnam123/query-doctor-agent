import json
import logging
import threading
import time
from collections import deque
from typing import Any

import httpx

from app.config import get_settings
from app.llm.base import LLMProvider, LLMResponse, ToolCallRequest

logger = logging.getLogger("query_doctor.llm")

RETRYABLE_STATUS = {429, 500, 502, 503, 504}
MAX_BACKOFF_S = 60.0
MAX_RETRY_AFTER_S = 300.0
RETRIES_BEFORE_FALLBACK = 2


class LLMProviderError(RuntimeError):
    """Raised when the model endpoint fails. Never contains the API key."""


class ModelUnavailableError(LLMProviderError):
    """This model is overloaded, rate limited or withdrawn; another one may still work."""


class RequestPacer:
    """Sliding 60-second window that keeps calls inside a requests-per-minute limit."""

    def __init__(self, requests_per_minute: int) -> None:
        self._rpm = requests_per_minute
        self._sent: deque[float] = deque()
        self._lock = threading.Lock()

    def wait(self) -> None:
        if self._rpm <= 0:
            return
        with self._lock:
            now = time.monotonic()
            while self._sent and now - self._sent[0] >= 60.0:
                self._sent.popleft()
            if len(self._sent) >= self._rpm:
                time.sleep(60.0 - (now - self._sent[0]))
                self._sent.popleft()
            self._sent.append(time.monotonic())


_pacers: dict[tuple[str, int], RequestPacer] = {}
_pacers_lock = threading.Lock()


def _get_pacer(base_url: str, rpm: int) -> RequestPacer:
    # Shared across requests because the provider's limit applies to the whole app, not one run.
    with _pacers_lock:
        return _pacers.setdefault((base_url, rpm), RequestPacer(rpm))


class OpenLLMProvider(LLMProvider):
    """Open-weight models over any OpenAI-compatible API. The API key is optional."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        fallback_models: list[str] | None = None,
        api_key: str | None = None,
        requests_per_minute: int | None = None,
        max_retries: int = 5,
        base_backoff_s: float = 5.0,
        timeout_s: float = 120.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        settings = get_settings()
        self._base_url = (base_url or settings.llm_base_url).strip().rstrip("/")
        self._model = (model or settings.llm_model).strip()
        if fallback_models is None:
            fallback_models = settings.llm_fallback_models.split(",")
        self._fallbacks = [m.strip() for m in fallback_models if m.strip()]
        key = (api_key if api_key is not None else settings.llm_api_key).strip()
        rpm = (
            requests_per_minute
            if requests_per_minute is not None
            else settings.llm_requests_per_minute
        )
        self._max_retries = max_retries
        self._base_backoff_s = base_backoff_s
        self._pacer = _get_pacer(self._base_url, rpm)
        self._client = httpx.Client(
            headers={"Authorization": f"Bearer {key}"} if key else {},
            timeout=timeout_s,
            transport=transport,
        )

    @property
    def model_name(self) -> str:
        """The model currently answering, which changes if a fallback takes over."""
        return self._model

    def generate(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "messages": [
                {"role": "system", "content": system_prompt},
                *_convert_messages(messages),
            ],
            "temperature": 0.0,
        }
        if tools:
            payload["tools"] = [{"type": "function", "function": t} for t in tools]
            payload["tool_choice"] = "auto"

        data = self._post_with_fallback(payload)
        try:
            message = data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMProviderError("Model endpoint returned an unexpected response.") from exc

        tool_calls = [
            ToolCallRequest(
                name=str(call["function"]["name"]),
                arguments=_parse_arguments(call["function"].get("arguments")),
            )
            for call in message.get("tool_calls") or []
        ]
        usage = data.get("usage") or {}
        return LLMResponse(
            text=None if tool_calls else (message.get("content") or ""),
            tool_calls=tool_calls,
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
            total_tokens=int(usage.get("total_tokens") or 0),
        )

    def _post_with_fallback(self, payload: dict[str, Any]) -> dict[str, Any]:
        while True:
            try:
                return self._post_with_backoff({**payload, "model": self._model})
            except ModelUnavailableError as exc:
                if not self._fallbacks:
                    raise
                failed, self._model = self._model, self._fallbacks.pop(0)
                logger.warning(
                    "Model %s unavailable (%s); switching to %s",
                    failed,
                    exc,
                    self._model,
                    extra={"event": "model_fallback"},
                )

    def _post_with_backoff(self, payload: dict[str, Any]) -> dict[str, Any]:
        retries = (
            min(self._max_retries, RETRIES_BEFORE_FALLBACK)
            if self._fallbacks
            else self._max_retries
        )
        url = f"{self._base_url}/chat/completions"
        failure = "no response"
        for attempt in range(retries + 1):
            self._pacer.wait()
            delay = min(self._base_backoff_s * (2**attempt), MAX_BACKOFF_S)
            try:
                response = self._client.post(url, json=payload)
            except httpx.TransportError as exc:
                failure = type(exc).__name__
            else:
                if response.is_success:
                    try:
                        data: dict[str, Any] = response.json()
                    except ValueError as exc:
                        raise LLMProviderError("Model endpoint did not return JSON.") from exc
                    return data
                failure = f"HTTP {response.status_code}"
                if response.status_code == 404:
                    raise ModelUnavailableError(f"Model not found ({failure}).")
                if response.status_code not in RETRYABLE_STATUS:
                    raise LLMProviderError(
                        f"Model endpoint error: {failure}: {response.text[:300]}"
                    )
                delay = _retry_after_seconds(response, delay)
                if delay > MAX_RETRY_AFTER_S:
                    raise ModelUnavailableError(
                        f"Model endpoint rate limit reached ({failure}); it resets in about "
                        f"{delay / 3600:.1f} hours. Set LLM_BASE_URL and LLM_MODEL to another one."
                    )
            if attempt < retries:
                time.sleep(delay)
        raise ModelUnavailableError(
            f"Model endpoint still failing after {retries + 1} attempts ({failure})."
        )


def _retry_after_seconds(response: httpx.Response, default: float) -> float:
    try:
        return max(float(response.headers["retry-after"]), 0.0)
    except (KeyError, ValueError):
        return default


def _parse_arguments(raw: Any) -> dict[str, Any]:
    """Malformed arguments become {} so the tool returns an error the model can correct."""
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _convert_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert the agent's history to the OpenAI chat format, pairing each result to its call."""
    converted: list[dict[str, Any]] = []
    pending_ids: deque[str] = deque()
    counter = 0
    for msg in messages:
        role = msg.get("role")
        if role == "user":
            converted.append({"role": "user", "content": str(msg.get("content", ""))})
        elif role == "assistant_tool_calls":
            calls = []
            for tc in msg.get("tool_calls", []):
                counter += 1
                call_id = f"call_{counter}"
                pending_ids.append(call_id)
                calls.append(
                    {
                        "id": call_id,
                        "type": "function",
                        "function": {
                            "name": tc["name"],
                            "arguments": json.dumps(tc.get("arguments", {}), default=str),
                        },
                    }
                )
            converted.append({"role": "assistant", "content": "", "tool_calls": calls})
        elif role == "tool":
            # raw_plan repeats what node_summary already says and wastes free-tier tokens.
            output = {k: v for k, v in (msg.get("output") or {}).items() if k != "raw_plan"}
            converted.append(
                {
                    "role": "tool",
                    "tool_call_id": pending_ids.popleft(),
                    "content": json.dumps(output, default=str),
                }
            )
    return converted
