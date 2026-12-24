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


def test_server_text_relay_uses_skywalk_and_respects_custom_route(monkeypatch) -> None:
    """验证服务端文本对话仅走 Skywalk 中继，自定义 api_base 或非 Gemini 渠道保持直连。"""
    monkeypatch.setattr(gemini_proxy, "SKYWALK_GEMINI_API_KEY", "skywalk-key")
    monkeypatch.setattr(gemini_proxy, "SKYWALK_GEMINI_BASE_URL", "https://sky.test/v1beta")

    relay = gemini_proxy._server_text_relay("vertex_ai", None)
    assert relay == {
        "name": "skywalk",
        "protocol": "gemini",
        "api_key": "skywalk-key",
        "api_base": "https://sky.test/v1beta",
    }
    assert gemini_proxy._server_text_relay("vertex_ai", "https://c.test") is None
    assert gemini_proxy._server_text_relay("openai", None) is None
    monkeypatch.setattr(gemini_proxy, "SKYWALK_GEMINI_API_KEY", "")
    assert gemini_proxy._server_text_relay("vertex_ai", None) is None


def test_thinking_level_model_classifiers() -> None:
    """验证新一代 thinkingLevel 模型与 minimal/medium 档位识别器（不依赖 litellm）。"""
    assert gemini_proxy._is_thinking_level_gemini_model("gemini-helium") is True
    assert gemini_proxy._is_thinking_level_gemini_model("gemini/gemini-helium") is True
    assert gemini_proxy._is_thinking_level_gemini_model("vertex_ai/gemini-4-hydrogen") is True
    assert gemini_proxy._is_thinking_level_gemini_model("gemini-3.8-flash") is True
    assert gemini_proxy._is_thinking_level_gemini_model("gemini-2.5-flash") is False
    assert gemini_proxy._is_thinking_level_gemini_model("gpt-5.5") is False

    assert gemini_proxy._supports_minimal_and_medium_thinking_level("gemini-helium") is True
    assert gemini_proxy._supports_minimal_and_medium_thinking_level("gemini/gemini-3.5-flash-lite") is True
    assert gemini_proxy._supports_minimal_and_medium_thinking_level("gemini-3.8-flash") is False


def test_litellm_gemini_thinking_level_compat_for_helium_and_flash() -> None:
    """验证 gemini-helium / Gemini 4+ 走 thinkingLevel 而不发 thinkingBudget，且不破坏 3.8-flash。"""
    import pytest

    litellm_vg = pytest.importorskip(
        "litellm.llms.vertex_ai.gemini.vertex_and_google_ai_studio_gemini"
    )
    gemini_proxy._ensure_litellm_gemini_thinking_compat()
    cfg = litellm_vg.VertexGeminiConfig()

    # gemini-helium、gemini-4-hydrogen 应识别为新一代 thinkingLevel 模型；2.5 仍保持 thinkingBudget
    assert cfg._is_gemini_3_or_newer("gemini-helium") is True
    assert cfg._is_gemini_3_or_newer("gemini/gemini-helium") is True
    assert cfg._is_gemini_3_or_newer("vertex_ai/gemini-4-hydrogen") is True
    assert cfg._is_gemini_3_or_newer("gemini-2.5-flash") is False

    # gemini-helium 的 minimal/low/medium/high/none 均映射为 thinkingLevel，绝不出现 thinkingBudget
    for effort, expected_level, expected_thoughts in [
        ("minimal", "minimal", True),
        ("low", "low", True),
        ("medium", "medium", True),
        ("high", "high", True),
        ("none", "minimal", False),
    ]:
        mapped = cfg.map_openai_params(
            {"reasoning_effort": effort},
            {},
            model="gemini-helium",
            drop_params=True,
        )
        tc = mapped["thinkingConfig"]
        assert tc["thinkingLevel"] == expected_level
        assert tc["includeThoughts"] is expected_thoughts
        assert "thinkingBudget" not in tc

    # gemini-3.5-flash-lite 保留 minimal；gemini-3.8-flash 因 Vertex 不支持 minimal 保持安全回落 low
    mapped_lite = cfg.map_openai_params({"reasoning_effort": "minimal"}, {}, model="gemini-3.5-flash-lite", drop_params=True)
    assert mapped_lite["thinkingConfig"]["thinkingLevel"] == "minimal"
    mapped_38 = cfg.map_openai_params({"reasoning_effort": "minimal"}, {}, model="gemini-3.8-flash", drop_params=True)
    assert mapped_38["thinkingConfig"]["thinkingLevel"] == "low"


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


def _setup_cache_env(monkeypatch, tmp_path):
    """配置带独立临时缓存库与假上游调用的测试环境。"""
    from app.services.response_cache import ResponseCache

    cache = ResponseCache(db_path=tmp_path / "response_cache.db")
    monkeypatch.setattr(gemini_proxy, "RESPONSE_CACHE", cache)
    monkeypatch.setattr(gemini_proxy, "GEMINI_API_KEY", "vertex-key")
    monkeypatch.setattr(gemini_proxy, "GEMINI_SDK_URL", "https://vertex.test")
    monkeypatch.setattr(gemini_proxy, "SKYWALK_GEMINI_API_KEY", "")
    monkeypatch.setattr(gemini_proxy, "DEFAULT_LLM_PROVIDER", "vertex_ai")
    monkeypatch.setattr(gemini_proxy.sessions, "build_log_filepath", lambda *_a, **_k: ("x", "t"))

    async def _noop(*_a, **_k):
        return None

    monkeypatch.setattr(gemini_proxy.sessions, "save_request_to_file", _noop)
    monkeypatch.setattr(gemini_proxy.sessions, "save_response_to_file", _noop)
    return cache


def test_router_cache_miss_hit_strip_and_sqlite_persistence(monkeypatch, tmp_path) -> None:
    """验证缓存未命中→命中直返、剥离服务端缓存字段、零计费与重启后 SQLite 持久命中。"""
    import asyncio as _asyncio
    from app.services.response_cache import ResponseCache

    _setup_cache_env(monkeypatch, tmp_path)
    seen_kwargs = []

    async def fake_call(kwargs):
        seen_kwargs.append(dict(kwargs))
        return {
            "id": "chatcmpl-1",
            "model": "gemini-3.5-flash-lite",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": '{"ok":true}'}}],
            "usage": {"prompt_tokens": 500, "completion_tokens": 200, "total_tokens": 700},
        }

    monkeypatch.setattr(gemini_proxy, "_call_litellm_chat_completion", fake_call)
    req_body = {
        "model": "gemini-3.5-flash-lite",
        "reasoning_effort": "minimal",
        "router_cache_key": "first-talk:v2:p1:zh:摸鱼:default",
        "router_cache_ttl": 3600,
        "messages": [{"role": "user", "content": "hi"}],
        "response_format": {"type": "json_schema", "json_schema": {"name": "s", "schema": {"type": "object"}}},
    }

    # 第 1 次：未命中，走上游且剥离 router_cache_* 字段
    r1 = _asyncio.run(gemini_proxy.handle_chat_completions(_chat_request(req_body), None, set()))
    assert r1.status_code == 200
    assert r1.headers.get("x-router-cache") == "MISS"
    assert len(seen_kwargs) == 1
    assert "router_cache_key" not in seen_kwargs[0]
    assert "router_cache_ttl" not in seen_kwargs[0]
    assert "router_cache_bypass" not in seen_kwargs[0]

    # 第 2 次：命中内存缓存，不打上游且计费 token 归零
    r2 = _asyncio.run(gemini_proxy.handle_chat_completions(_chat_request(req_body), None, set()))
    assert r2.status_code == 200
    assert r2.headers.get("x-router-cache") == "HIT"
    assert len(seen_kwargs) == 1
    body2 = json.loads(r2.body)
    assert body2["choices"][0]["message"]["content"] == '{"ok":true}'
    assert body2["usage"]["total_tokens"] == 0
    assert body2["router_cache"] == "hit"

    # 模拟容器重启（内存清空、保留同一 SQLite 文件）：仍应命中
    monkeypatch.setattr(gemini_proxy, "RESPONSE_CACHE", ResponseCache(db_path=tmp_path / "response_cache.db"))
    r3 = _asyncio.run(gemini_proxy.handle_chat_completions(_chat_request(req_body), None, set()))
    assert r3.headers.get("x-router-cache") == "HIT"
    assert len(seen_kwargs) == 1

    # 同 key 但 schema 变化时不应串用旧缓存
    req_changed_schema = {
        **req_body,
        "response_format": {"type": "json_schema", "json_schema": {"name": "s2", "schema": {"type": "object", "required": ["x"]}}},
    }
    r4 = _asyncio.run(gemini_proxy.handle_chat_completions(_chat_request(req_changed_schema), None, set()))
    assert r4.headers.get("x-router-cache") == "MISS"
    assert len(seen_kwargs) == 2

    # router_cache_bypass=True 应跳过旧缓存并刷新
    r5 = _asyncio.run(
        gemini_proxy.handle_chat_completions(_chat_request({**req_body, "router_cache_bypass": True}), None, set())
    )
    assert r5.headers.get("x-router-cache") == "BYPASS"
    assert len(seen_kwargs) == 3


def test_router_cache_skips_invalid_json_and_coalesces_inflight(monkeypatch, tmp_path) -> None:
    """验证非法 JSON 不污染缓存，且同键并发请求走单飞合并仅调用一次上游。"""
    import asyncio as _asyncio

    _setup_cache_env(monkeypatch, tmp_path)
    calls = 0

    async def bad_then_good(_kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return {"choices": [{"message": {"content": "{truncated"}}]}
        await _asyncio.sleep(0.05)
        return {"choices": [{"message": {"content": '{"opening":{"say":"ok"}}'}}]}

    monkeypatch.setattr(gemini_proxy, "_call_litellm_chat_completion", bad_then_good)
    req_body = {
        "model": "gemini-3.5-flash-lite",
        "router_cache_key": "first-talk:v2:p1:zh:暴富:default",
        "messages": [{"role": "user", "content": "hi"}],
        "response_format": {"type": "json_schema", "json_schema": {"name": "s", "schema": {"type": "object"}}},
    }

    # 第 1 次返回截断 JSON：不应写入缓存
    r_bad = _asyncio.run(gemini_proxy.handle_chat_completions(_chat_request(req_body), None, set()))
    assert r_bad.status_code == 200
    assert r_bad.headers.get("x-router-cache") == "MISS"
    assert calls == 1

    # 第 2、3 次并发同键请求：应单飞合并，仅触发 1 次上游（calls 从 1 变 2）
    async def run_two():
        return await _asyncio.gather(
            gemini_proxy.handle_chat_completions(_chat_request(req_body), None, set()),
            gemini_proxy.handle_chat_completions(_chat_request(req_body), None, set()),
        )

    ra, rb = _asyncio.run(run_two())
    assert calls == 2
    assert {ra.headers.get("x-router-cache"), rb.headers.get("x-router-cache")} == {"MISS", "HIT"}
    assert json.loads(ra.body)["choices"][0]["message"]["content"] == '{"opening":{"say":"ok"}}'
    assert json.loads(rb.body)["choices"][0]["message"]["content"] == '{"opening":{"say":"ok"}}'
