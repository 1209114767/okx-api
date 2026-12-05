"""REST 核心：URL 拼接、签名落地、重试策略、错误归一化。"""

from __future__ import annotations

import json

import httpx
import pytest

from okx_client import OkxAPIError, OkxAuthError, OkxRequestError, Settings
from okx_client.auth import build_prehash, sign_request
from okx_client.client import OkxRestClient

from .conftest import SECRET_KEY, make_client, ok_body


def test_public_get_builds_url_and_returns_data(settings, handler):
    handler.responder = lambda req: httpx.Response(
        200, text=ok_body([{"instId": "BTC-USDT"}]), headers={"content-type": "application/json"}
    )
    client = make_client(settings, handler)

    data = client.get("/api/v5/market/ticker", {"instId": "BTC-USDT"})

    assert data == [{"instId": "BTC-USDT"}]
    assert str(handler.last.url) == "https://openapi.okx.com/api/v5/market/ticker?instId=BTC-USDT"
    assert "OK-ACCESS-KEY" not in handler.last.headers


def test_none_and_empty_params_are_dropped(settings, handler):
    client = make_client(settings, handler)
    client.get("/api/v5/account/bills", {"ccy": None, "instType": "", "limit": 10})
    assert handler.last.url.query.decode() == "limit=10"


def test_private_request_signs_exact_path_including_query(settings, handler):
    captured: dict[str, str] = {}

    def responder(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["query"] = request.url.query.decode()
        captured["sign"] = request.headers["OK-ACCESS-SIGN"]
        captured["ts"] = request.headers["OK-ACCESS-TIMESTAMP"]
        captured["body"] = request.content.decode()
        return httpx.Response(200, text=ok_body([{}]), headers={"content-type": "application/json"})

    handler.responder = responder
    client = make_client(settings, handler)
    client.private_post("/api/v5/trade/order", {"instId": "BTC-USDT", "sz": "0.01"})

    assert captured["body"] == '{"instId":"BTC-USDT","sz":"0.01"}'
    expected = sign_request(SECRET_KEY, captured["ts"], "POST", captured["path"], captured["body"])
    assert captured["sign"] == expected
    assert build_prehash(captured["ts"], "POST", captured["path"], captured["body"]) == (
        captured["ts"] + "POST" + captured["path"] + captured["body"]
    )


def test_private_get_query_is_part_of_signed_path(settings, handler):
    seen: dict[str, str] = {}

    def responder(request: httpx.Request) -> httpx.Response:
        seen["sign"] = request.headers["OK-ACCESS-SIGN"]
        seen["ts"] = request.headers["OK-ACCESS-TIMESTAMP"]
        seen["path"] = f"{request.url.path}?{request.url.query.decode()}"
        return httpx.Response(200, text=ok_body([{}]), headers={"content-type": "application/json"})

    handler.responder = responder
    client = make_client(settings, handler)
    client.private_get("/api/v5/account/balance", {"ccy": "BTC"})

    assert seen["sign"] == sign_request(SECRET_KEY, seen["ts"], "GET", seen["path"])
    assert seen["path"] == "/api/v5/account/balance?ccy=BTC"


def test_demo_adds_simulated_trading_header(demo_settings, handler):
    client = make_client(demo_settings, handler)
    client.private_get("/api/v5/account/balance")
    assert handler.last.headers["x-simulated-trading"] == "1"


def test_live_has_no_simulated_header(settings, handler):
    client = make_client(settings, handler)
    client.private_get("/api/v5/account/balance")
    assert "x-simulated-trading" not in handler.last.headers


def test_private_without_credentials_raises():
    client = OkxRestClient(Settings(api_key="", secret_key="", passphrase=""))
    with pytest.raises(OkxAuthError):
        client.private_get("/api/v5/account/balance")


def test_non_zero_code_raises_api_error(settings, handler):
    handler.responder = lambda req: httpx.Response(
        200,
        text=json.dumps({"code": "50102", "msg": "Timestamp request expired", "data": []}),
        headers={"content-type": "application/json"},
    )
    client = make_client(settings, handler)
    with pytest.raises(OkxAPIError) as exc:
        client.private_get("/api/v5/account/balance")
    assert exc.value.code == "50102"
    assert "50102" in str(exc.value)


def test_non_json_response_raises_request_error(settings, handler):
    handler.responder = lambda req: httpx.Response(200, text="<html>502</html>")
    client = make_client(settings, handler)
    with pytest.raises(OkxRequestError):
        client.get("/api/v5/market/ticker")


def test_get_retries_on_transport_error(settings, handler, monkeypatch):
    calls = {"n": 0}

    def responder(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 3:
            raise httpx.ConnectError("boom", request=request)
        return httpx.Response(200, text=ok_body([{"ok": True}]), headers={"content-type": "application/json"})

    handler.responder = responder
    client = make_client(settings, handler)
    monkeypatch.setattr(client, "_backoff", lambda attempt, reason: None)

    assert client.get("/api/v5/market/ticker", {"instId": "BTC-USDT"}) == [{"ok": True}]
    assert calls["n"] == 3


def test_get_gives_up_after_max_retries(settings, handler, monkeypatch):
    def responder(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    handler.responder = responder
    client = make_client(settings, handler)
    monkeypatch.setattr(client, "_backoff", lambda attempt, reason: None)

    with pytest.raises(OkxRequestError):
        client.get("/api/v5/market/ticker")
    assert len(handler.requests) == 3  # 首次 + 2 次重试


def test_post_is_never_auto_retried(settings, handler, monkeypatch):
    """重复下单风险：POST 遇到网络错误必须直接失败。"""
    def responder(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=request)

    handler.responder = responder
    client = make_client(settings, handler)
    monkeypatch.setattr(client, "_backoff", lambda attempt, reason: None)

    with pytest.raises(OkxRequestError):
        client.private_post("/api/v5/trade/order", {"instId": "BTC-USDT"})
    assert len(handler.requests) == 1


def test_5xx_retried_for_get(settings, handler, monkeypatch):
    calls = {"n": 0}

    def responder(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503, text="gateway")
        return httpx.Response(200, text=ok_body([{"ok": 1}]), headers={"content-type": "application/json"})

    handler.responder = responder
    client = make_client(settings, handler)
    monkeypatch.setattr(client, "_backoff", lambda attempt, reason: None)
    assert client.get("/api/v5/market/ticker") == [{"ok": 1}]


def test_5xx_without_retries_raises(settings, handler):
    handler.responder = lambda req: httpx.Response(503, text="gateway")
    client = make_client(settings, handler)
    with pytest.raises(OkxRequestError):
        client.get("/api/v5/market/ticker")


def test_raise_on_item_error_flag(settings, handler):
    handler.responder = lambda req: httpx.Response(
        200,
        text=json.dumps({"code": "0", "msg": "", "data": [{"sCode": "51119", "sMsg": "insufficient"}]}),
        headers={"content-type": "application/json"},
    )
    lenient = make_client(settings, handler)
    assert lenient.private_post("/api/v5/trade/batch-orders", [{}])[0]["sCode"] == "51119"

    strict = make_client(settings, handler, raise_on_item_error=True)
    with pytest.raises(OkxAPIError) as exc:
        strict.private_post("/api/v5/trade/batch-orders", [{}])
    assert exc.value.code == "51119"


def test_time_offset_uses_public_time(settings, handler):
    handler.responder = lambda req: httpx.Response(
        200,
        text=ok_body([{"ts": "1700000000000", "iso": "2023-11-14T22:13:20.000Z"}]),
        headers={"content-type": "application/json"},
    )
    client = make_client(settings, handler)
    offset = client.time_offset()
    assert offset > 10_000  # 本地时间远晚于该固定时间戳
    assert handler.last.url.path == "/api/v5/public/time"


def test_context_manager_closes_owned_client(settings):
    with OkxRestClient(settings) as client:
        assert client.settings is settings


def test_owned_http_client_sends_explicit_user_agent(settings):
    """OKX 前置 WAF 会 403 掉部分默认 UA，必须显式声明。"""
    client = OkxRestClient(settings)
    try:
        assert client._http.headers["user-agent"] == "okx-client/0.1.0 (python-httpx)"
        assert client._http.headers["content-type"] == "application/json"
    finally:
        client.close()
