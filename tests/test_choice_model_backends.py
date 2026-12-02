"""Phase 1a contracts: unchanged wire formats, retry behavior and metering order."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from jevduo.agentinfra.providers.token_usage import normalize_usage
from jevduo.agentkit.orchestration.decisions import ROUTER_POLICY, DecisionClient
from jevduo.choice_model import BACKENDS, TypeSafeModel, get_backend
from jevduo.choice_model.chat import ChatDecisionModel, ChatDecisionSettings, chat_policy
from jevduo.choice_model.decision_schema import parse_decision_json
from jevduo.choice_model.protocol import HttpRequestSpec, RetryPolicy
from jevduo.subagents.gui_jev.config import GuiJevDecisionConfig
from jevduo.subagents.gui_jev.subagent import _Bridge
from jevduo.subagents.gui_jev.trajectory import JevTrajectory

REQUEST = {"state": {"text": "中文"}, "questions": {"ready": {"type": "noul"}}}
ANSWER = {"answers": {"ready": {"type": "noul", "noul": 0.25}}}


def completion(content=None):
    return {
        "choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps(ANSWER) if content is None else content,
        }}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 3},
    }


def config(**changes):
    return GuiJevDecisionConfig(
        **{"backend": "chat_completions", "model": "jev-latest", "base_url": "https://openrouter.ai/v1",
           "api_key_env": "CUSTOM_DECISION_KEY", **changes}
    )


def test_registry_settings_and_protocol_specific_wire_model(monkeypatch):
    monkeypatch.setenv("CUSTOM_DECISION_KEY", "environment-key")
    chat = get_backend("chat_completions")
    settings = chat.resolve_settings(config(), api_entry=None, credentials={"CUSTOM_DECISION_KEY": ""})
    assert settings.api_key == ""
    assert settings.endpoint == "https://openrouter.ai/v1/chat/completions"
    assert settings.model == "jev-latest"
    assert chat.build_request(REQUEST, settings).headers == {}
    assert set(BACKENDS) == {"typesafe", "chat_completions"}
    with pytest.raises(KeyError):
        get_backend("openai_responses")

    monkeypatch.setenv("TYPESAFE_BASE_URL", "https://openrouter.ai/api/alpha/decisions")
    monkeypatch.setenv("TYPESAFE_MODEL", "jev-latest")
    typesafe = get_backend("typesafe")
    native = typesafe.resolve_settings(config(), api_entry=None, credentials={"TYPESAFE_API_KEY": "key"})
    assert native.model == "~typesafe/jev-latest"
    spec = typesafe.build_request(REQUEST, native)
    assert spec.body == {**REQUEST, "model": "~typesafe/jev-latest"}
    assert spec.url == "https://openrouter.ai/api/alpha/decisions"
    assert spec.headers == {"Authorization": "Bearer key"}
    assert "api_key=" not in repr(native)


@pytest.mark.parametrize("name", ["typesafe", "chat_completions"])
def test_api_entry_inheritance_is_explicitly_deferred(name):
    with pytest.raises(NotImplementedError, match="api_entry inheritance lands in Phase 2"):
        get_backend(name).resolve_settings(config(), api_entry={}, credentials={})


@pytest.mark.parametrize("effort,extra", [(None, {}), ("off", {"enable_thinking": False}),
                                         ("low", {"reasoning_effort": "low"})])
def test_chat_request_preserves_reasoning_and_original_json_serialization(effort, extra):
    backend = get_backend("chat_completions")
    settings = backend.resolve_settings(
        config(reasoning_effort=effort), credentials={"CUSTOM_DECISION_KEY": "k"},
    )
    spec = backend.build_request(REQUEST, settings)
    assert spec.body["model"] == "jev-latest"
    assert spec.body["messages"][1] == {
        "role": "user", "content": json.dumps(REQUEST, ensure_ascii=False, allow_nan=False),
    }
    assert spec.body["response_format"] == {"type": "json_object"}
    assert spec.body["max_tokens"] == 4096
    assert spec.body["stream"] is False
    assert {k: v for k, v in spec.body.items() if k in {"reasoning_effort", "enable_thinking"}} == extra
    assert spec.direct_api is True


def test_typesafe_still_accepts_unvalidated_answers_and_preserves_full_response(monkeypatch):
    body = {"answers": {"unrequested": {"choice": "not-offered", "probabilities": {}}}, "usage": {}}
    assert get_backend("typesafe").parse_response(body, REQUEST["questions"]) is body
    monkeypatch.setattr("jevduo.choice_model.backends.typesafe.post_json", lambda *a, **kw: body)
    assert TypeSafeModel("key").ask(REQUEST) is body
    with pytest.raises(ValueError, match="question IDs"):
        parse_decision_json(json.dumps({"answers": body["answers"]}), REQUEST["questions"])


@pytest.mark.parametrize("text,message", [
    ('{"answers":{},"answers":{}}', "Duplicate decision JSON key"),
    ('{"answers":{"ready":{"type":"noul","noul":NaN}}}', "Nonfinite decision JSON value"),
    ('{"answers":{"ready":{"type":"noul","noul":Infinity}}}', "Nonfinite decision JSON value"),
    ('{"answers":{"ready":{"type":"noul","noul":0.5,"extra":1}}}',
     "Chat noul answer is not a probability"),
    ('{"answers":{},"extra":1}', "Chat decision must contain only answers"),
])
def test_extracted_json_validation_keeps_errors(text, message):
    with pytest.raises(ValueError, match=message):
        parse_decision_json(text, REQUEST["questions"])


@pytest.mark.parametrize("name", ["typesafe", "chat_completions"])
def test_usage_extraction_is_independent_of_answer_parsing_and_uses_existing_mapping(name):
    backend = get_backend(name)
    body = {"id": "response-1", "model": "wire-model", "choices": [], "usage": {
        "prompt_tokens": 20, "completion_tokens": 4,
        "prompt_tokens_details": {"cached_tokens": 5},
        "completion_tokens_details": {"reasoning_tokens": 2},
    }}
    usage = backend.extract_usage(body)
    assert usage.raw_usage is body["usage"]
    assert usage.tokens == normalize_usage(body["usage"])
    assert usage.response_id == "response-1"
    assert usage.response_model == "wire-model"
    assert backend.extract_usage(None).tokens == normalize_usage(None)
    with pytest.raises((RuntimeError, ValueError)):
        backend.parse_response(body, REQUEST["questions"])


@pytest.mark.parametrize("caller", ["chat", "router"])
@pytest.mark.parametrize("failure", [429, 500, 502, 503, 504, 529, 400, "transport", "invalid"])
def test_caller_retry_semantics_preserve_attempt_count_budget_and_errors(monkeypatch, caller, failure):
    calls, specs = [], []
    sleep = AsyncMock()
    monkeypatch.setattr(asyncio, "sleep", sleep)

    async def metered(model, callback):
        calls.append(model)
        return await callback()

    async def post(spec, **kwargs):
        specs.append((spec, kwargs["attempt"]))
        wire = httpx.Request("POST", spec.url)
        if failure == "transport":
            raise httpx.ReadTimeout("private failure", request=wire)
        status = failure if isinstance(failure, int) else 200
        return httpx.Response(
            status, request=wire, json=completion("invalid" if failure == "invalid" else None),
        )

    if caller == "chat":
        settings = ChatDecisionSettings(config(max_retries=2), "https://test/chat/completions", "key")
        bridge = SimpleNamespace(
            runtime=SimpleNamespace(call_model=metered), post_model=post,
            call=lambda callback: asyncio.run(callback()),
        )
        model = ChatDecisionModel(bridge, settings)
        def invoke():
            return model.ask(REQUEST)

        attempts = 3 if failure in {429, 503, 529} else 1
        message = (f"Chat selection returned HTTP {failure}; no action dispatched"
                   if isinstance(failure, int) else
                   "Chat selection returned no valid Jev answer; no action dispatched")
    else:
        model = DecisionClient(SimpleNamespace(
            backend="chat_completions", model="jev-latest", api_key="key", endpoint="https://test/chat",
        ))
        def invoke():
            return asyncio.run(model.ask(REQUEST, metered, post_model=post))

        attempts = 3 if failure in {429, 500, 502, 503, 504, 529, "transport"} else 1
        if isinstance(failure, int):
            message = f"Jev returned HTTP {failure}"
        elif failure == "transport":
            message = "Jev transport stayed unavailable; no action dispatched"
        else:
            message = "Jev returned no valid decision; no action dispatched"
    assert model.reask_rounds == 0
    with pytest.raises(RuntimeError) as error:
        invoke()
    assert str(error.value) == message
    assert calls == ["jev-latest"] * attempts
    assert [attempt for _, attempt in specs] == list(range(1, attempts + 1))
    assert [args.args[0] for args in sleep.await_args_list] == [0.5 * 2**i for i in range(attempts - 1)]
    if caller == "router":
        assert "max_tokens" not in specs[0][0].body
        assert specs[0][0].direct_api is False


def test_retry_policies_are_caller_owned_and_explicit_injection_is_preserved():
    assert ROUTER_POLICY == RetryPolicy(frozenset({429, 500, 502, 503, 504, 529}), 3, True)
    for retries in (0, 1, 5):
        assert chat_policy(retries) == RetryPolicy(frozenset({429, 503, 529}), retries + 1, False)
    policy = RetryPolicy(frozenset({500}), 2, True)
    settings = ChatDecisionSettings(config(), "https://test/chat", "key")
    assert ChatDecisionModel(None, settings, retry_policy=policy).retry_policy is policy
    assert DecisionClient(None, retry_policy=policy).retry_policy is policy


@pytest.mark.parametrize("explicit_policy", [False, True])
def test_chat_reads_updated_default_retries_at_ask_without_replacing_injected_policy(
    monkeypatch, explicit_policy,
):
    settings = ChatDecisionSettings(config(max_retries=0), "https://test/chat", "key")
    attempts = []
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())

    async def metered(model, callback):
        return await callback()

    async def post(spec, **kwargs):
        attempts.append(kwargs["attempt"])
        return httpx.Response(
            503 if len(attempts) < 3 else 200,
            request=httpx.Request("POST", spec.url), json=completion(),
        )

    bridge = SimpleNamespace(
        runtime=SimpleNamespace(call_model=metered), post_model=post,
        call=lambda callback: asyncio.run(callback()),
    )
    policy = chat_policy(0) if explicit_policy else None
    model = ChatDecisionModel(bridge, settings, retry_policy=policy)
    settings.config.max_retries = 2

    if explicit_policy:
        with pytest.raises(RuntimeError, match="Chat selection returned HTTP 503"):
            model.ask(REQUEST)
        assert attempts == [1]
        assert model.retry_policy is policy
    else:
        assert model.ask(REQUEST) == ANSWER
        assert attempts == [1, 2, 3]


@pytest.mark.parametrize("direct_api", [False, True])
@pytest.mark.parametrize("status", [200, 400])
def test_bridge_preserves_metering_and_trajectory_order_and_redacts_resolved_key(
    tmp_path, monkeypatch, direct_api, status,
):
    events, client_options = [], []
    secret = 'custom-key-"中文'
    trajectory = JevTrajectory(tmp_path / "trace", {}, secrets=[secret])

    class Ledger:
        def start(self, model, **kwargs):
            events.append("ledger.start")
            assert model == "wire-model"
            return "call-1"

        def response(self, call_id, body, **kwargs):
            events.append("ledger.response")
            assert body["usage"] == {"prompt_tokens": 12, "completion_tokens": 3}

        def failure(self, *args):
            events.append("ledger.failure")

    def record(event, **payload):
        events.append(event)
        trajectory.record(event, payload)

    def transport(request):
        events.append("HTTP")
        assert request.headers["x-vendor-key"] == "opaque-header-key"
        assert request.headers["x-extra"] == "forwarded"
        assert "authorization" not in request.headers
        return httpx.Response(status, json={**completion("invalid"), "echo": secret})

    real_client = httpx.AsyncClient

    def client(**kwargs):
        client_options.append(kwargs)
        return real_client(transport=httpx.MockTransport(transport), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client)
    bridge = SimpleNamespace(
        runtime=SimpleNamespace(model_usage=Ledger()), trajectory=trajectory,
        decision_id="decision-1", record=record,
    )
    bridge.wire_response = lambda response, **kwargs: _Bridge.wire_response(bridge, response, **kwargs)
    spec = HttpRequestSpec("https://test/decision", {
        "x-vendor-key": "opaque-header-key", "x-extra": "forwarded",
    }, {"model": "wire-model"}, direct_api=direct_api)

    async def attempt():
        events.append("budget")
        response = await _Bridge.post_model(bridge, spec, timeout=30, backend="test", attempt=1)
        response.raise_for_status()
        get_backend("chat_completions").parse_response(response.json(), REQUEST["questions"])

    with pytest.raises((httpx.HTTPStatusError, ValueError)):
        asyncio.run(attempt())
    assert events == ["budget", "ledger.start", "model_request", "HTTP", "ledger.response", "model_response"]
    assert client_options == [{"trust_env": not direct_api, "follow_redirects": False}]
    text = trajectory.path.read_text()
    assert secret not in text
    assert "credential-redacted" in text
    assert "opaque-header-key" not in text
    assert "x-vendor-key" not in text
