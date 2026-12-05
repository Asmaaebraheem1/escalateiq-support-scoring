"""The AI layer contract: normalisation, retries, cache, fallback."""

from __future__ import annotations

import json

import pytest

from escalateiq_ai import contract
from escalateiq_ai.provider import ModelClient, ModelRejected, ModelUnavailable, cache_key
from escalateiq_ai.worker import AnalysisWorker, fallback_replies


class FakeResponse:
    def __init__(self, status=200, payload=None):
        self.status_code = status
        self._payload = payload or {}

    def json(self):
        return self._payload


class FakeHttp:
    """Records calls and replays a scripted list of responses."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        if isinstance(self.responses[0], Exception):
            raise self.responses.pop(0)
        return self.responses.pop(0)


def completion(content: str) -> dict:
    return {
        "model": "fake/model",
        "choices": [{"message": {"content": content}}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 22},
    }


def valid_payload() -> dict:
    return {
        "emotion": {"anger": 90, "frustration": 70, "satisfaction": 5},
        "intent": "cancel",
        "urgency": 140,  # out of range on purpose
        "escalate": True,
        "reasons": [{"label": "نية إلغاء", "pts": 35}],
        "trend": "Rising",  # wrong case on purpose
        "suggested_replies": ["آسف", "هحل"],
        "summary": "ملخص",
    }


def client(http, retries=0):
    return ModelClient(
        base_url="https://provider.test/v1",
        api_key="test-key",
        model="fake/model",
        timeout=5,
        max_retries=retries,
        http=http,
    )


# --------------------------------------------------------------------------- #
# Contract
# --------------------------------------------------------------------------- #
def test_contract_clamps_and_whitelists():
    cleaned = contract.analysis(valid_payload())
    assert cleaned["urgency"] == 100
    assert cleaned["trend"] == "rising"
    assert cleaned["intent"] == "cancel"


def test_contract_replaces_unknown_intent():
    payload = valid_payload() | {"intent": "explode"}
    assert contract.analysis(payload)["intent"] == "inquiry"


def test_contract_caps_reasons_and_replies():
    payload = valid_payload() | {
        "reasons": [{"label": f"reason-{i}", "pts": 99} for i in range(10)],
        "suggested_replies": ["a" * 400, "b", "c", "d", "e"],
    }
    cleaned = contract.analysis(payload)
    assert len(cleaned["reasons"]) == 4
    assert all(reason["pts"] == 40 for reason in cleaned["reasons"])
    assert len(cleaned["suggested_replies"]) == 3
    assert len(cleaned["suggested_replies"][0]) == 200


def test_contract_rejects_empty_answer():
    with pytest.raises(contract.ContractError):
        contract.analysis({"emotion": {}})


# --------------------------------------------------------------------------- #
# Transport
# --------------------------------------------------------------------------- #
def test_valid_answer_comes_back_normalised():
    http = FakeHttp(FakeResponse(200, completion(json.dumps(valid_payload()))))
    payload, report = client(http).analyse("analyze", "نص")
    assert payload["urgency"] == 100
    assert report.ok and report.tokens_in == 11


def test_429_is_a_typed_unavailable():
    http = FakeHttp(FakeResponse(429))
    with pytest.raises(ModelUnavailable) as error:
        client(http).analyse("analyze", "نص")
    assert "429" in str(error.value)


def test_network_failure_is_a_typed_unavailable():
    import requests

    http = FakeHttp(requests.RequestException("boom"))
    with pytest.raises(ModelUnavailable):
        client(http).analyse("analyze", "نص")


def test_garbage_completion_is_rejected():
    http = FakeHttp(FakeResponse(200, completion("not json at all")))
    with pytest.raises(ModelUnavailable):  # ModelRejected is a subclass
        client(http).analyse("analyze", "نص")


def test_retry_gives_the_router_a_second_chance():
    good = FakeResponse(200, completion(json.dumps(valid_payload())))
    http = FakeHttp(FakeResponse(500), good)
    payload, report = client(http, retries=1).analyse("analyze", "نص")
    assert payload["intent"] == "cancel"
    assert report.attempts == 2


def test_missing_key_never_calls_the_provider():
    http = FakeHttp()
    c = ModelClient(
        base_url="https://provider.test/v1", api_key="", model="m", http=http
    )
    with pytest.raises(ModelUnavailable):
        c.analyse("analyze", "نص")
    assert http.calls == []


# --------------------------------------------------------------------------- #
# Worker
# --------------------------------------------------------------------------- #
class MemoryCache:
    def __init__(self):
        self.rows = {}
        self.writes = 0

    def get(self, key):
        return self.rows.get(key)

    def put(self, key, kind, payload):
        self.rows[key] = payload
        self.writes += 1


def test_worker_scores_points_from_the_model_reasons():
    http = FakeHttp(FakeResponse(200, completion(json.dumps(valid_payload()))))
    worker = AnalysisWorker(client(http), cache_store=MemoryCache())
    result = worker.analyse("نص")
    assert result.used_model is True
    assert result.points == 45  # 35 from reasons + 10 urgency bonus
    assert result.replies == ["آسف", "هحل"]


def test_worker_caches_identical_questions():
    http = FakeHttp(FakeResponse(200, completion(json.dumps(valid_payload()))))
    cache = MemoryCache()
    worker = AnalysisWorker(client(http), cache_store=cache)
    worker.analyse("نص")
    worker.analyse("نص")
    assert len(http.calls) == 1
    assert cache.writes == 1


def test_worker_degrades_when_the_provider_is_down():
    http = FakeHttp(FakeResponse(503))
    worker = AnalysisWorker(client(http))
    result = worker.analyse("نص")
    assert result.used_model is False
    assert result.points == 0
    assert "503" in (result.error or "")


def test_worker_respects_the_daily_budget():
    worker = AnalysisWorker(client(FakeHttp()))
    result = worker.analyse("نص", budget_left=False)
    assert result.used_model is False
    assert "budget" in (result.error or "")


def test_cache_key_changes_with_the_prompt_version():
    assert cache_key("analyze", "v1", "x") != cache_key("analyze", "v2", "x")


def test_fallback_replies_exist_for_every_intent():
    for intent in ("cancel", "refund", "complaint", "inquiry", "thanks"):
        replies = fallback_replies(intent)
        assert len(replies) == 3
        assert all(reply.strip() for reply in replies)
