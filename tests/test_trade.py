"""交易接口：请求体构造、批量上限、实盘保险丝。"""

from __future__ import annotations

import json

import httpx
import pytest

from okx_client import OkxLiveTradingRefused, Settings
from okx_client.api import TradeAPI

from .conftest import make_client


def trade_api(settings, handler) -> TradeAPI:
    return TradeAPI(make_client(settings, handler))


def ack_response(s_code="0", s_msg=""):
    return lambda req: httpx.Response(
        200,
        text=json.dumps({"code": "0", "msg": "", "data": [{"ordId": "312269865356374016", "clOrdId": "c1", "sCode": s_code, "sMsg": s_msg}]}),
        headers={"content-type": "application/json"},
    )


def sent_body(handler) -> dict:
    return json.loads(handler.last.content.decode())


def test_place_limit_order_body(settings, handler):
    handler.responder = ack_response()
    ack = trade_api(settings, handler).place_order(
        "BTC-USDT", "buy", "0.01", ord_type="limit", px="60000", cl_ord_id="c1"
    )[0]

    assert handler.last.method == "POST"
    assert handler.last.url.path == "/api/v5/trade/order"
    assert sent_body(handler) == {
        "instId": "BTC-USDT",
        "tdMode": "cash",
        "side": "buy",
        "ordType": "limit",
        "sz": "0.01",
        "px": "60000",
        "clOrdId": "c1",
    }
    assert ack.ok is True
    assert ack.ord_id == "312269865356374016"


def test_market_order_omits_px(settings, handler):
    handler.responder = ack_response()
    trade_api(settings, handler).place_order("BTC-USDT", "buy", 0.01, ord_type="market", tgt_ccy="base_ccy")
    body = sent_body(handler)
    assert "px" not in body
    assert body["sz"] == "0.01"  # 数值被转成字符串，避免精度问题
    assert body["tgtCcy"] == "base_ccy"


def test_bool_flags_are_lowercase_strings(settings, handler):
    handler.responder = ack_response()
    trade_api(settings, handler).place_order(
        "BTC-USDT-SWAP", "sell", "1", td_mode="cross", ord_type="limit", px="1",
        reduce_only=True, pos_side="short",
    )
    body = sent_body(handler)
    assert body["reduceOnly"] == "true"
    assert body["posSide"] == "short"


def test_extra_kwargs_pass_through(settings, handler):
    handler.responder = ack_response()
    trade_api(settings, handler).place_order("BTC-USDT", "buy", "1", ban_amend=True)
    assert sent_body(handler)["banAmend"] == "true"


def test_batch_orders_payload_and_single_ack_failure(settings, handler):
    handler.responder = lambda req: httpx.Response(
        200,
        text=json.dumps(
            {"code": "0", "msg": "", "data": [
                {"ordId": "1", "sCode": "0", "sMsg": ""},
                {"ordId": "", "sCode": "51008", "sMsg": "Order failed. Insufficient balance"},
            ]}
        ),
        headers={"content-type": "application/json"},
    )
    acks = trade_api(settings, handler).place_batch_orders(
        [{"instId": "BTC-USDT", "tdMode": "cash", "side": "buy", "ordType": "market", "sz": "1"},
         {"instId": "BTC-USDT", "tdMode": "cash", "side": "buy", "ordType": "market", "sz": "999999"}]
    )
    payload = json.loads(handler.last.content.decode())
    assert isinstance(payload, list) and len(payload) == 2
    assert [a.ok for a in acks] == [True, False]
    assert acks[1].s_code == "51008"


def test_batch_limit_is_20(settings, handler):
    api = trade_api(settings, handler)
    with pytest.raises(ValueError):
        api.place_batch_orders([{}] * 21)
    with pytest.raises(ValueError):
        api.place_batch_orders([])
    with pytest.raises(ValueError):
        api.cancel_batch_orders([{}] * 21)


def test_cancel_and_amend_paths(settings, handler):
    handler.responder = ack_response()
    api = trade_api(settings, handler)

    api.cancel_order("BTC-USDT", cl_ord_id="c1")
    assert handler.last.url.path == "/api/v5/trade/cancel-order"
    assert sent_body(handler) == {"instId": "BTC-USDT", "clOrdId": "c1"}

    api.amend_order("BTC-USDT", ord_id="1", new_px=100, new_sz=2)
    assert handler.last.url.path == "/api/v5/trade/amend-order"
    body = sent_body(handler)
    assert body["newPx"] == "100" and body["newSz"] == "2"


def test_query_endpoints_paths_and_params(settings, handler):
    handler.responder = lambda req: httpx.Response(
        200, text=json.dumps({"code": "0", "msg": "", "data": [{"ordId": "1"}]}),
        headers={"content-type": "application/json"},
    )
    api = trade_api(settings, handler)

    assert api.order("BTC-USDT", cl_ord_id="c1")["ordId"] == "1"
    assert handler.last.url.path == "/api/v5/trade/order"
    assert handler.last.url.query.decode() == "instId=BTC-USDT&clOrdId=c1"

    api.orders_pending(inst_type="SPOT")
    assert handler.last.url.path == "/api/v5/trade/orders-pending"

    api.orders_history(inst_type="SPOT", state="filled")
    assert handler.last.url.path == "/api/v5/trade/orders-history"
    assert "state=filled" in handler.last.url.query.decode()

    api.orders_history(inst_type="SPOT", archive=True)
    assert handler.last.url.path == "/api/v5/trade/orders-history-archive"

    api.fills(inst_type="SPOT")
    assert handler.last.url.path == "/api/v5/trade/fills"


def test_protect_live_trading_blocks_live_but_allows_demo(settings, handler):
    handler.responder = ack_response()
    protected = Settings(
        api_key="k", secret_key="s", passphrase="p", demo=False, protect_live_trading=True
    )
    api = TradeAPI(make_client(protected, handler))
    with pytest.raises(OkxLiveTradingRefused):
        api.place_order("BTC-USDT", "buy", "1")
    assert handler.requests == []  # 未发出任何请求

    allowed = protected.with_demo(True)
    demo_api = TradeAPI(make_client(allowed, handler))
    assert demo_api.place_order("BTC-USDT", "buy", "1")[0].ok is True
    assert handler.last.headers["x-simulated-trading"] == "1"


def test_protect_flag_does_not_block_queries(settings, handler):
    handler.responder = lambda req: httpx.Response(
        200, text=json.dumps({"code": "0", "msg": "", "data": []}),
        headers={"content-type": "application/json"},
    )
    protected = Settings(
        api_key="k", secret_key="s", passphrase="p", protect_live_trading=True
    )
    TradeAPI(make_client(protected, handler)).orders_pending(inst_type="SPOT")
    assert handler.last.url.path == "/api/v5/trade/orders-pending"


def test_trade_api_requires_credentials(handler):
    from okx_client.client import OkxRestClient

    with pytest.raises(Exception) as exc:
        TradeAPI(OkxRestClient(Settings()))
    assert "凭据" in str(exc.value)
