from __future__ import annotations

import json
import re
import time
from typing import Any


def _parse_json_response(text: str) -> Any:
    candidate = text.strip()
    candidate = re.sub(r"^```(?:json)?\s*", "", candidate, flags=re.IGNORECASE)
    candidate = re.sub(r"\s*```$", "", candidate)
    decoder = json.JSONDecoder()
    start = candidate.find("{")
    if start < 0:
        raise json.JSONDecodeError("No JSON object found", candidate, 0)
    candidate = candidate[start:]

    try:
        return decoder.raw_decode(candidate)[0]
    except json.JSONDecodeError:
        pass

    repaired = []
    inside_string = False
    index = 0
    while index < len(candidate):
        char = candidate[index]
        if char == '"' and (index == 0 or candidate[index - 1] != "\\"):
            inside_string = not inside_string
            repaired.append(char)
            index += 1
            continue
        if char == "\\" and inside_string:
            if index + 1 >= len(candidate):
                repaired.append("\\\\")
                index += 1
                continue
            next_char = candidate[index + 1]
            if next_char in '"\\/bfnrt':
                repaired.extend((char, next_char))
                index += 2
                continue
            if next_char == "u" and re.fullmatch(r"[0-9a-fA-F]{4}", candidate[index + 2 : index + 6]):
                repaired.append(candidate[index : index + 6])
                index += 6
                continue
            repaired.append("\\\\")
            index += 1
            continue
        repaired.append(char)
        index += 1
    return decoder.raw_decode("".join(repaired))[0]


class GeminiServiceError(RuntimeError):
    """A safe, user-facing Gemini service failure."""


class GeminiService:
    MAX_ATTEMPTS = 3

    def __init__(self, api_key: str, model: str, api_keys: str = ""):
        self.model = model
        self._client = None
        keys = []
        for key in (api_key, *re.split(r"[,;\n]+", api_keys)):
            cleaned = key.strip()
            if cleaned and cleaned not in keys:
                keys.append(cleaned)

        self._clients = []
        initialization_errors = []
        for key in keys:
            try:
                from google import genai

                self._clients.append(genai.Client(api_key=key))
            except Exception as exc:
                initialization_errors.append(exc)
        if self._clients:
            self._client = self._clients[0]
        elif initialization_errors:
            raise GeminiServiceError("Gemini could not be initialized. Check your API configuration.") from initialization_errors[-1]

    def generate(self, prompt: str, *, response_json: bool = False) -> str | dict[str, Any]:
        clients = self._clients or ([self._client] if self._client is not None else [])
        if not clients:
            raise GeminiServiceError("Gemini is not configured. Set GEMINI_API_KEY before using AI features.")
        config = {"temperature": 0.2}
        if response_json:
            config["response_mime_type"] = "application/json"

        last_error: Exception | None = None
        for client_index, client in enumerate(clients):
            for attempt in range(self.MAX_ATTEMPTS):
                try:
                    response = client.models.generate_content(
                        model=self.model,
                        contents=prompt,
                        config=config,
                    )
                    text = (response.text or "").strip()
                    if not text:
                        raise ValueError("Gemini returned an empty response.")
                    if response_json:
                        try:
                            return _parse_json_response(text)
                        except json.JSONDecodeError as exc:
                            last_error = exc
                    else:
                        return text
                except Exception as exc:
                    last_error = exc
                    if self._is_key_rejected(exc) or self._is_quota_or_rate_limited(exc):
                        break
                    if not self._is_retryable(exc):
                        raise self._user_error(exc) from exc

                if attempt < self.MAX_ATTEMPTS - 1:
                    time.sleep(0.5 * (2**attempt))

            if client_index < len(clients) - 1:
                continue

        if isinstance(last_error, json.JSONDecodeError):
            raise GeminiServiceError("Gemini returned invalid JSON. Please try again.") from last_error
        if last_error is not None:
            if self._is_key_rejected(last_error):
                raise GeminiServiceError("All configured Gemini API keys were rejected. Check your API key configuration.") from last_error
            raise self._user_error(last_error) from last_error
        raise GeminiServiceError("Gemini could not process the request. Please try again.")

    @staticmethod
    def _is_key_rejected(error: Exception) -> bool:
        message = str(error).lower()
        status = getattr(error, "status_code", None) or getattr(error, "code", None)
        return str(status).lower() in {"401", "403"} or any(
            marker in message
            for marker in ("401", "403", "invalid api key", "api key not valid", "unauthorized", "permission denied")
        )

    @staticmethod
    def _is_quota_or_rate_limited(error: Exception) -> bool:
        message = str(error).lower()
        status = getattr(error, "status_code", None) or getattr(error, "code", None)
        return str(status).lower() == "429" or any(
            marker in message
            for marker in ("429", "quota", "rate limit", "resource exhausted", "too many requests")
        )

    @staticmethod
    def _is_retryable(error: Exception) -> bool:
        message = str(error).lower()
        status = getattr(error, "status_code", None) or getattr(error, "code", None)
        retryable_statuses = {"429", "500", "502", "503", "504"}
        if str(status).lower() in retryable_statuses:
            return True
        return any(
            marker in message
            for marker in (
                "429",
                "500",
                "502",
                "503",
                "504",
                "rate limit",
                "quota",
                "temporarily unavailable",
                "service unavailable",
                "internal server error",
                "timed out",
                "timeout",
                "connection error",
                "empty response",
            )
        )

    @staticmethod
    def _user_error(error: Exception) -> GeminiServiceError:
        if GeminiService._is_quota_or_rate_limited(error):
            return GeminiServiceError("Gemini quota or rate limit reached. Please try again later.")
        return GeminiServiceError("Gemini could not process the request. Please try again.")
