import httpx

from testthread.judge.errors import JudgeNetworkError, JudgeResponseError, error_for_status
from testthread.judge.detail import extract_detail
from testthread.judge.headers import parse_retry_after
from testthread.judge.truncation import mark_if_cut_off

BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"


class GeminiAdapter:
    provider = "gemini"

    def __init__(self, model, api_key, timeout=30.0, transport=None):
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self._transport = transport

    def complete(self, prompt):
        url = f"{BASE_URL}/{self.model}:generateContent"
        headers = {"x-goog-api-key": self.api_key}
        payload = {"contents": [{"parts": [{"text": prompt}]}]}

        try:
            with httpx.Client(transport=self._transport, timeout=self.timeout) as client:
                response = client.post(url, headers=headers, json=payload)
        except httpx.TransportError as exc:
            raise JudgeNetworkError(
                f"Could not reach Gemini ({exc.__class__.__name__})."
            ) from exc

        if response.status_code != 200:
            retry_after = parse_retry_after(response.headers.get("Retry-After"))
            raise error_for_status(response.status_code, retry_after=retry_after, detail=extract_detail(response.text, secrets=(self.api_key,)))

        try:
            candidate = response.json()["candidates"][0]
            # An answer can arrive in several parts, and a model may add parts of private reasoning
            # (marked "thought"). The answer is every part that is not reasoning, joined.
            text = "".join(
                part.get("text", "") for part in candidate["content"]["parts"] if not part.get("thought")
            )
            cut_off = candidate.get("finishReason") == "MAX_TOKENS"
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise JudgeResponseError(
                "Gemini returned no usable text. The prompt may have been blocked."
            ) from exc

        if not text.strip():
            raise JudgeResponseError("Gemini returned empty text.")
        return mark_if_cut_off(text, cut_off)