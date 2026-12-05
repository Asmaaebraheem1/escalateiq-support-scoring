"""Provider client.

The AI worker owns the only outbound HTTP call in the whole product. Three
promises are made here and enforced below:

1. the API key never leaves the server;
2. a slow or broken provider can never block a customer reply;
3. every call — success or failure — leaves a row somebody can inspect.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import requests

from . import contract
from .prompts import PROMPTS, SYSTEM

# A caller may pass any of these; contract.analysis validates the rest.
ANALYSIS_KINDS = {"analyze", "conversation"}


class ModelUnavailable(Exception):
    """Provider down, rate limited, quota gone, or answer not parseable."""


class ModelRejected(ModelUnavailable):
    """Provider answered, but the payload breaks the contract."""


@dataclass
class CallReport:
    """What happened on one provider call — stored, never logged with text."""

    kind: str
    model: str = ""
    version: str = ""
    latency_ms: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    ok: bool = True
    error: str | None = None
    attempts: int = 1
    meta: dict = field(default_factory=dict)


def _extract_json(raw: str) -> dict:
    """Tolerate fenced blocks and stray prose around the JSON object."""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{") :] if "{" in text else text
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ModelRejected("no json object in completion")
    try:
        payload = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ModelRejected("completion is not valid json") from exc
    if not isinstance(payload, dict):
        raise ModelRejected("json root must be an object")
    return payload


_VALIDATORS = {
    "analyze": contract.analysis,
    "conversation": lambda payload: contract.analysis(
        payload, require_replies=False
    ),
    "replies": contract.replies,
    "summary": contract.summary,
}


def cache_key(kind: str, version: str, text: str) -> str:
    """Same question, same version -> same key, so we never pay twice."""
    return hashlib.sha256(f"{kind}:{version}:{text}".encode()).hexdigest()


class ModelClient:
    """Thin, strict client around a chat-completions endpoint."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout: int = 20,
        max_retries: int = 1,
        http=requests,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.max_retries = max_retries
        self.http = http

    # -- transport ---------------------------------------------------------- #
    def _post(self, prompt: str, content: str) -> tuple[str, dict, int]:
        started = time.monotonic()
        response = self.http.post(
            f"{self.base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "X-Title": "EscalateIQ",
            },
            json={
                "model": self.model,
                "temperature": 0,
                "max_tokens": 1200,
                "response_format": {"type": "json_object"},
                "reasoning": {"effort": "low", "exclude": True},
                "messages": [
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": f"{prompt}\n\n---\n{content}"},
                ],
            },
            timeout=self.timeout,
        )
        latency = int((time.monotonic() - started) * 1000)
        if response.status_code == 429:
            raise ModelUnavailable("provider rate limited (429)")
        if response.status_code >= 400:
            raise ModelUnavailable(f"provider http {response.status_code}")
        body = response.json()
        try:
            message = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelUnavailable("empty completion") from exc
        usage = body.get("usage") or {}
        return message, usage, latency

    # -- public ------------------------------------------------------------- #
    def analyse(self, kind: str, text: str) -> tuple[dict, CallReport]:
        """Call the provider once per retry and return validated data."""
        if kind not in PROMPTS:
            raise ModelRejected(f"unknown prompt kind {kind}")
        if not self.api_key:
            raise ModelUnavailable("provider key missing")

        prompt, version = PROMPTS[kind]
        validator = _VALIDATORS[kind]
        report = CallReport(kind=kind, model=self.model, version=version)
        last_error: str | None = None
        started = time.monotonic()

        for attempt in range(self.max_retries + 1):
            report.attempts = attempt + 1
            try:
                raw, usage, latency = self._post(prompt, text)
                payload = validator(_extract_json(raw))
            except ModelUnavailable as exc:
                last_error = str(exc)[:190]
                # a free router may answer with a different model next time
                time.sleep(0.5 * (attempt + 1))
                continue
            except requests.RequestException as exc:  # network layer
                last_error = type(exc).__name__
                time.sleep(0.4 * (attempt + 1))
                continue

            report.latency_ms = int((time.monotonic() - started) * 1000)
            report.tokens_in = int(usage.get("prompt_tokens", 0))
            report.tokens_out = int(usage.get("completion_tokens", 0))
            report.meta["provider_latency_ms"] = latency
            return payload, report

        report.ok = False
        report.error = last_error or "model unavailable"
        report.latency_ms = int((time.monotonic() - started) * 1000)
        raise ModelUnavailable(report.error)


def daily_calls_used(rows) -> int:  # pragma: no cover - trivial helper
    since = datetime.now(timezone.utc) - timedelta(days=1)
    return sum(1 for row in rows if row.created_at and row.created_at >= since)
