import httpx
import pytest

from src.providers.base import FullHistoryAdapter, ProviderError, SlidingWindowAdapter
from src.providers.mock import MockProvider
from src.providers.openai_compatible import OpenAICompatibleProvider

OK = {"choices": [{"message": {"content": "hello"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 7, "completion_tokens": 2}}


async def _nosleep(_):
    return None


def _provider(handler, retries=3):
    return OpenAICompatibleProvider("t", "https://example.test/v1", "sk-secret-key-123456", "m", max_retries=retries,
                                    transport=httpx.MockTransport(handler), sleep=_nosleep)


async def test_retry_then_success():
    calls = {"n": 0}

    def h(req):
        calls["n"] += 1
        assert req.headers["authorization"] == "Bearer sk-secret-key-123456"
        return httpx.Response(429, text="slow down") if calls["n"] < 3 else httpx.Response(200, json=OK)
    p = _provider(h)
    r = await p.chat([{"role": "user", "content": "hi"}])
    assert r.text == "hello" and r.attempts == 3 and r.input_tokens == 7 and not r.tokens_estimated
    await p.aclose()


async def test_non_retryable_error_and_redaction():
    def h(req):
        return httpx.Response(401, text="bad key sk-secret-key-123456")
    p = _provider(h)
    with pytest.raises(ProviderError) as e:
        await p.chat([{"role": "user", "content": "hi"}])
    assert e.value.attempts == 1 and not e.value.retryable and "sk-secret-key-123456" not in str(e.value)
    await p.aclose()


async def test_retries_exhausted_on_timeout():
    def h(req):
        raise httpx.ReadTimeout("timeout")
    p = _provider(h, retries=2)
    with pytest.raises(ProviderError) as e:
        await p.chat([{"role": "user", "content": "hi"}])
    assert e.value.attempts == 3 and e.value.retryable
    await p.aclose()


async def test_missing_usage_is_estimated():
    p = _provider(lambda req: httpx.Response(200, json={"choices": [{"message": {"content": "abc def"}}]}))
    r = await p.chat([{"role": "user", "content": "hi there"}])
    assert r.tokens_estimated and r.output_tokens > 0
    await p.aclose()


def test_memory_adapters():
    hist = [{"role": "user", "content": str(i)} for i in range(10)]
    assert len(FullHistoryAdapter().build_messages(hist, "x")) == 11
    w = SlidingWindowAdapter(4).build_messages(hist, "x")
    assert len(w) == 5 and w[-1]["content"] == "x" and w[0]["content"] == "6"


async def test_mock_is_deterministic_and_uses_only_messages(tax):
    msgs = [{"role": "user", "content": "fyi im allergic to peanuts, i get hives"}, {"role": "assistant", "content": "ok"},
            {"role": "user", "content": "what did i tell you i was allergic to again?"}]
    a = await MockProvider("mock_strong", "strong", tax).chat(msgs)
    b = await MockProvider("mock_strong", "strong", tax).chat(msgs)
    assert a.text == b.text and "peanut" in a.text


async def test_modal_proxy_auth_headers():
    def h(req):
        assert req.headers["modal-key"] == "wk-abc" and req.headers["modal-secret"] == "ws-xyz"
        assert "authorization" not in req.headers
        return httpx.Response(200, json=OK)
    p = OpenAICompatibleProvider("t", "https://x.modal.run/v1", "wk-abc", "m", api_secret="ws-xyz",
                                 transport=httpx.MockTransport(h), sleep=_nosleep)
    assert (await p.chat([{"role": "user", "content": "hi"}])).text == "hello"
    await p.aclose()


def test_endpoint_url_normalisation():
    mk = lambda u: OpenAICompatibleProvider("t", u, "k", "m").endpoint
    assert mk("https://x--ep.modal.direct") == "https://x--ep.modal.direct/v1/chat/completions"
    assert mk("https://x--ep.modal.direct/") == "https://x--ep.modal.direct/v1/chat/completions"
    assert mk("https://api.example.com/v1") == "https://api.example.com/v1/chat/completions"
    assert mk("https://h/custom/v2/chat/completions") == "https://h/custom/v2/chat/completions"
