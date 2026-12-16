import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent.runner import _parse_final_text, build_llm_provider, run_investigation
from app.llm import open_llm
from app.llm.open_llm import LLMProviderError, OpenLLMProvider, RequestPacer
from app.main import app


def _reply(content=None, calls=None):
    message = {"role": "assistant", "content": content}
    if calls:
        message["tool_calls"] = [
            {
                "id": f"srv_{i}",
                "type": "function",
                "function": {"name": name, "arguments": args},
            }
            for i, (name, args) in enumerate(calls)
        ]
    return httpx.Response(
        200,
        json={
            "choices": [{"message": message}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        },
    )


def _provider(handler, **kwargs):
    options = {"api_key": "", "requests_per_minute": 0, "base_backoff_s": 0.0, **kwargs}
    return OpenLLMProvider(
        base_url="https://llm.test/v1",
        model="test-model",
        transport=httpx.MockTransport(handler),
        **options,
    )


def test_no_key_sends_no_authorization_header():
    seen = []

    def handler(request):
        seen.append(request)
        return _reply("hello")

    _provider(handler).generate("sys", [{"role": "user", "content": "hi"}], [])
    _provider(handler, api_key="abc").generate("sys", [{"role": "user", "content": "hi"}], [])

    assert str(seen[0].url) == "https://llm.test/v1/chat/completions"
    assert "authorization" not in seen[0].headers
    assert seen[1].headers["authorization"] == "Bearer abc"


def test_retries_on_429_then_succeeds():
    responses = [httpx.Response(429, headers={"retry-after": "0"}), _reply("ok")]
    resp = _provider(lambda _: responses.pop(0)).generate("sys", [], [])
    assert resp.text == "ok"
    assert resp.total_tokens == 15
    assert responses == []


def test_gives_up_after_max_retries_and_does_not_retry_client_errors():
    calls = []

    def always(status):
        def handler(request):
            calls.append(status)
            return httpx.Response(status, text="nope")

        return handler

    with pytest.raises(LLMProviderError, match="HTTP 503"):
        _provider(always(503), max_retries=2).generate("sys", [], [])
    assert calls == [503, 503, 503]

    calls.clear()
    with pytest.raises(LLMProviderError, match="HTTP 401"):
        _provider(always(401), api_key="secret-key").generate("sys", [], [])
    assert calls == [401]


def test_fails_fast_when_the_limit_resets_too_far_away():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(429, headers={"retry-after": "1321667"})

    with pytest.raises(LLMProviderError, match="resets in about 367.1 hours"):
        _provider(handler).generate("sys", [], [])
    assert len(calls) == 1


def test_falls_back_to_the_next_model_and_stays_there():
    seen = []

    def handler(request):
        model = json.loads(request.content)["model"]
        seen.append(model)
        return _reply("ok") if model == "backup" else httpx.Response(429)

    provider = _provider(handler, fallback_models=["missing", "backup"])
    assert provider.generate("sys", [], []).text == "ok"
    assert seen == ["test-model"] * 3 + ["missing"] * 3 + ["backup"]
    assert provider.model_name == "backup"

    provider.generate("sys", [], [])
    assert seen[-1] == "backup" and len(seen) == 8


def test_does_not_fall_back_when_the_key_is_rejected():
    provider = _provider(lambda _: httpx.Response(401), fallback_models=["backup"])
    with pytest.raises(LLMProviderError, match="HTTP 401"):
        provider.generate("sys", [], [])
    assert provider.model_name == "test-model"


def test_malformed_tool_arguments_become_empty_dict():
    provider = _provider(lambda _: _reply(calls=[("describe_table", "{not json")]))
    resp = provider.generate("sys", [], [])
    assert resp.tool_calls[0].arguments == {}
    assert resp.text is None


def test_pacer_waits_for_the_window(monkeypatch):
    clock = {"now": 100.0}
    slept = []

    def fake_sleep(seconds):
        slept.append(seconds)
        clock["now"] += seconds

    monkeypatch.setattr(open_llm.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(open_llm.time, "sleep", fake_sleep)

    pacer = RequestPacer(2)
    pacer.wait()
    clock["now"] += 10
    pacer.wait()
    assert slept == []
    pacer.wait()
    assert slept == [50.0]


def test_unknown_provider_is_rejected_instead_of_silently_using_fake(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "typo")
    with pytest.raises(ValueError, match="Unknown LLM_PROVIDER"):
        build_llm_provider()


def test_full_agent_run_over_http_protocol():
    """Scripted HTTP replies drive the real loop, tools and PostgreSQL through this provider."""
    sql = "SELECT id FROM orders WHERE status = 'PENDING' ORDER BY created_at DESC LIMIT 20"
    proposal = {
        "table_name": "orders",
        "columns": ["status", "created_at"],
        "sort_orders": ["ASC", "DESC"],
        "reason": "Seq Scan plus Sort",
        "cited_notes": ["02_composite_index_order.md"],
    }
    script = [
        _reply(calls=[("list_tables", "{}"), ("describe_table", '{"table_name": "orders"}')]),
        _reply(calls=[("explain_query", json.dumps({"sql": sql}))]),
        _reply(calls=[("search_notes", '{"query": "composite index"}')]),
        _reply(calls=[("propose_index", json.dumps(proposal))]),
        _reply('{"decision": "PROPOSED", "diagnosis": "d", "evidence_summary": "e"}'),
    ]
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return script.pop(0)

    res = run_investigation(sql, llm=_provider(handler))

    assert res["status"] == "PROPOSED"
    assert res["model_name"] == "test-model"
    assert res["proposal"]["columns"] == ["status", "created_at"]

    final = bodies[-1]["messages"]
    call_ids = [c["id"] for m in final for c in m.get("tool_calls", [])]
    result_ids = [m["tool_call_id"] for m in final if m["role"] == "tool"]
    assert len(call_ids) == 5
    assert call_ids == result_ids
    assert all("raw_plan" not in m["content"] for m in final if m["role"] == "tool")
    assert {t["function"]["name"] for t in bodies[0]["tools"]} >= {"explain_query"}


def test_model_failure_returns_readable_502(monkeypatch):
    failing = _provider(lambda _: httpx.Response(401, text="bad key"))
    monkeypatch.setattr("app.agent.runner.build_llm_provider", lambda: failing)
    resp = TestClient(app).post("/api/runs", json={"sql": "SELECT id FROM orders LIMIT 5"})
    assert resp.status_code == 502
    assert "HTTP 401" in resp.json()["detail"]


def test_nested_evidence_is_flattened_to_readable_text():
    reply = {
        "decision": "PROPOSED",
        "diagnosis": "Seq Scan",
        "evidence_summary": {"execution_time_ms": 12.7, "cited_notes": ["a.md", "b.md"]},
    }
    parsed = _parse_final_text(json.dumps(reply))
    assert parsed["evidence_summary"] == "execution time ms: 12.7; cited notes: a.md, b.md"
