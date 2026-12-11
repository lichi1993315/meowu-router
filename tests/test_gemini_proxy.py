import json
from app.services import gemini_proxy
from app.services.gemini_proxy import _build_litellm_kwargs


def test_vertex_tools_are_sanitized_like_gemini() -> None:
    kwargs = _build_litellm_kwargs(
        {
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": "approach",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "target": {"type": "string"},
                                "location": {"type": "string"},
                            },
                            "required": ["target"],
                            "anyOf": [
                                {"required": ["target"]},
                                {"required": ["location"]},
                            ],
                        },
                    },
                }
            ]
        },
        litellm_model="vertex_ai/gemini-3.1-flash-lite",
        provider="vertex_ai",
        api_key=None,
        api_base=None,
        api_version=None,
    )

    parameters = kwargs["tools"][0]["function"]["parameters"]
    assert parameters["type"] == "object"
    assert "anyOf" not in parameters


def test_server_vertex_uses_api_key_and_native_vertex_url(monkeypatch) -> None:
    vertex_url = (
        "https://aiplatform.googleapis.com/v1/projects/pawfishing/"
        "locations/global/publishers/google"
    )
    monkeypatch.setattr(gemini_proxy, "GEMINI_API_KEY", "vertex-api-key")
    monkeypatch.setattr(gemini_proxy, "GEMINI_SDK_URL", vertex_url)

    assert gemini_proxy._provider_api_key("vertex_ai") == "vertex-api-key"
    assert gemini_proxy._resolve_litellm_transport(
        "vertex_ai/gemini-3-flash-preview",
        "vertex_ai",
        None,
    ) == (
        "gemini/gemini-3-flash-preview",
        "gemini",
        vertex_url,
    )


def test_client_vertex_uses_api_key_transport_and_custom_url() -> None:
    assert gemini_proxy._resolve_litellm_transport(
        "vertex_ai/gemini-3-flash-preview",
        "vertex_ai",
        "https://client.example.test",
    ) == (
        "gemini/gemini-3-flash-preview",
        "gemini",
        "https://client.example.test",
    )


def test_server_text_relay_prefers_xcodebest_then_skywalk(monkeypatch) -> None:
    monkeypatch.setattr(gemini_proxy, "SKYWALK_GEMINI_API_KEY", "skywalk-key")
    monkeypatch.setattr(gemini_proxy, "SKYWALK_GEMINI_BASE_URL", "https://sky.test/v1beta")
    monkeypatch.setattr(gemini_proxy, "XCODEBEST_API_KEY", "xcode-key")
    monkeypatch.setattr(gemini_proxy, "XCODEBEST_BASE_URL", "https://xc.test/v1")

    assert gemini_proxy._server_text_relay("vertex_ai", None)["name"] == "xcodebest"
    monkeypatch.setattr(gemini_proxy, "XCODEBEST_API_KEY", "")
    assert gemini_proxy._server_text_relay("vertex_ai", None)["name"] == "skywalk"
    # A client-chosen api_base and non-Gemini providers keep their own route.
    assert gemini_proxy._server_text_relay("vertex_ai", "https://c.test") is None
    assert gemini_proxy._server_text_relay("openai", None) is None
    monkeypatch.setattr(gemini_proxy, "SKYWALK_GEMINI_API_KEY", "")
    assert gemini_proxy._server_text_relay("vertex_ai", None) is None


def test_xcodebest_kwargs_use_openai_protocol_and_gemini_safe_tools() -> None:
    relay = {"name": "xcodebest", "protocol": "openai", "api_key": "k", "api_base": "https://xc.test/v1"}
    body = {
        "model": "gemini-3.5-flash-lite",
        "messages": [{"role": "user", "content": "hi"}],
        "tools": [{"type": "function", "function": {"name": "f", "parameters": {
            "type": "object", "properties": {"x": {"anyOf": [{"type": "string"}, {"type": "null"}]}}}}}],
    }
    kw = gemini_proxy._relay_litellm_kwargs(body, relay, "vertex_ai/gemini-3.5-flash-lite", None)
    assert kw["model"] == "openai/gemini-3.5-flash-lite"
    assert kw["api_base"] == "https://xc.test/v1"
    assert "anyOf" not in json.dumps(kw["tools"])


def _chat_request(body: dict):
    from starlette.requests import Request

    raw = json.dumps(body).encode()

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}

    return Request({"type": "http", "method": "POST", "path": "/chat/completions",
                    "headers": [], "query_string": b""}, receive)


def _run_chat_with_upstreams(monkeypatch, relay_behavior):
    import asyncio as _asyncio

    monkeypatch.setattr(gemini_proxy, "GEMINI_API_KEY", "vertex-key")
    monkeypatch.setattr(gemini_proxy, "GEMINI_SDK_URL", "https://vertex.test")
    monkeypatch.setattr(gemini_proxy, "XCODEBEST_API_KEY", "")
    monkeypatch.setattr(gemini_proxy, "SKYWALK_GEMINI_API_KEY", "skywalk-key")
    monkeypatch.setattr(gemini_proxy, "SKYWALK_GEMINI_BASE_URL", "https://relay.test/v1beta")
    monkeypatch.setattr(gemini_proxy, "TEXT_RELAY_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(gemini_proxy, "DEFAULT_LLM_PROVIDER", "vertex_ai")  # as in production
    monkeypatch.setattr(gemini_proxy.sessions, "build_log_filepath", lambda *_a, **_k: ("x", "t"))

    async def _noop(*_a, **_k):
        return None

    monkeypatch.setattr(gemini_proxy.sessions, "save_request_to_file", _noop)
    monkeypatch.setattr(gemini_proxy.sessions, "save_response_to_file", _noop)
    calls = []

    async def fake_call(kwargs):
        calls.append(kwargs["api_base"])
        if kwargs["api_base"] == "https://relay.test/v1beta":
            return await relay_behavior()
        return {"choices": [{"message": {"content": "vertex"}}]}

    monkeypatch.setattr(gemini_proxy, "_call_litellm_chat_completion", fake_call)
    resp = _asyncio.run(gemini_proxy.handle_chat_completions(
        _chat_request({"model": "gemini-3.5-flash-lite", "messages": [{"role": "user", "content": "hi"}]}),
        None, set(),
    ))
    return calls, json.loads(resp.body)


def test_skywalk_answer_is_used_without_touching_vertex(monkeypatch) -> None:
    async def ok():
        return {"choices": [{"message": {"content": "skywalk"}}]}

    calls, body = _run_chat_with_upstreams(monkeypatch, ok)
    assert calls == ["https://relay.test/v1beta"]
    assert body["choices"][0]["message"]["content"] == "skywalk"


def test_skywalk_error_or_timeout_falls_back_to_vertex(monkeypatch) -> None:
    import asyncio as _asyncio

    async def boom():
        raise RuntimeError("503 model_not_found")

    async def slow():
        await _asyncio.sleep(5)

    for behavior in (boom, slow):
        calls, body = _run_chat_with_upstreams(monkeypatch, behavior)
        assert calls == ["https://relay.test/v1beta", "https://vertex.test"]
        assert body["choices"][0]["message"]["content"] == "vertex"
