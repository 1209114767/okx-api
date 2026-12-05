"""行情接口：路径、参数名、模型解析。"""

from __future__ import annotations

import httpx
import pytest

from okx_client import Okx
from okx_client.api import MarketAPI
from okx_client.models import Candle, Instrument, Ticker

from .conftest import RecordingHandler, make_client, ok_body


def market_client(settings, handler: RecordingHandler) -> MarketAPI:
    return MarketAPI(make_client(settings, handler))


def json_response(data):
    return lambda req: httpx.Response(
        200, text=ok_body(data), headers={"content-type": "application/json"}
    )


def test_tickers_hits_expected_path(settings, handler):
    handler.responder = json_response(
        [
            {
                "instId": "BTC-USDT",
                "last": "60000",
                "askPx": "60001",
                "bidPx": "59999",
                "open24h": "50000",
                "high24h": "61000",
                "low24h": "49000",
                "vol24h": "1000",
                "volCcy24h": "60000000",
                "ts": "1700000000000",
            }
        ]
    )
    tickers = market_client(settings, handler).tickers("SPOT")

    assert handler.last.url.path == "/api/v5/market/tickers"
    assert handler.last.url.query.decode() == "instType=SPOT"
    assert isinstance(tickers[0], Ticker)
    assert tickers[0].last == 60000.0
    assert tickers[0].change_pct_24h == pytest.approx(20.0)


def test_ticker_single_and_last_price(settings, handler):
    handler.responder = json_response([{"instId": "BTC-USDT", "last": "123.45"}])
    market = market_client(settings, handler)

    assert market.last_price("BTC-USDT") == 123.45
    assert handler.last.url.path == "/api/v5/market/ticker"
    assert handler.last.url.query.decode() == "instId=BTC-USDT"


def test_change_pct_is_none_when_open_missing():
    assert Ticker.from_api({"instId": "X", "last": "10"}).change_pct_24h is None


def test_candles_parsing_and_invalid_bar(settings, handler):
    handler.responder = json_response(
        [["1700000000000", "1", "2", "0.5", "1.5", "100", "150", "200", "1"]]
    )
    market = market_client(settings, handler)
    candles = market.candles("BTC-USDT", bar="1H", limit=5)

    assert handler.last.url.path == "/api/v5/market/candles"
    assert handler.last.url.query.decode() == "instId=BTC-USDT&bar=1H&limit=5"
    candle = candles[0]
    assert isinstance(candle, Candle)
    assert (candle.ts, candle.open, candle.high, candle.low, candle.close) == (1700000000000, 1.0, 2.0, 0.5, 1.5)
    assert candle.vol_ccy_quote == 200.0
    assert candle.confirm is True

    with pytest.raises(ValueError):
        market.candles("BTC-USDT", bar="7m")


def test_history_candles_path(settings, handler):
    handler.responder = json_response([])
    market_client(settings, handler).candles_history("BTC-USDT", after="1700000000000")
    assert handler.last.url.path == "/api/v5/market/history-candles"


def test_books_default_and_full(settings, handler):
    handler.responder = json_response([{"asks": [["1", "2", "0", "1"]], "bids": []}])
    market = market_client(settings, handler)
    book = market.books("BTC-USDT", depth=5)

    assert handler.last.url.path == "/api/v5/market/books"
    assert handler.last.url.query.decode() == "instId=BTC-USDT&sz=5"
    assert book["asks"] == [["1", "2", "0", "1"]]

    market.books("BTC-USDT", depth=400, full=True)
    assert handler.last.url.path == "/api/v5/market/books-full"


def test_instruments_maps_to_model(settings, handler):
    handler.responder = json_response(
        [{"instId": "BTC-USDT", "instType": "SPOT", "baseCcy": "BTC", "quoteCcy": "USDT",
          "tickSz": "0.1", "lotSz": "0.00000001", "minSz": "0.00001", "state": "live"}]
    )
    items = market_client(settings, handler).instruments("SPOT")

    assert handler.last.url.query.decode() == "instType=SPOT"
    assert isinstance(items[0], Instrument)
    assert items[0].tick_sz == 0.1
    assert items[0].min_sz == 1e-05


def test_trades_and_index_tickers_paths(settings, handler):
    handler.responder = json_response([])
    market = market_client(settings, handler)

    market.trades("BTC-USDT", limit=50)
    assert handler.last.url.path == "/api/v5/market/trades"

    market.index_tickers("USD")
    assert handler.last.url.path == "/api/v5/market/index-tickers"
    assert handler.last.url.query.decode() == "quoteCcy=USD"


def test_history_trades_type2_uses_private_auth(settings, handler):
    handler.responder = json_response([])
    market = market_client(settings, handler)
    market.history_trades("BTC-USDT", trade_type=2)
    assert "OK-ACCESS-SIGN" in handler.last.headers

    market.history_trades("BTC-USDT", trade_type=1)
    assert "OK-ACCESS-SIGN" not in handler.last.headers


def test_server_time_returns_int(settings, handler):
    handler.responder = json_response([{"ts": "1700000000123", "iso": "x"}])
    assert market_client(settings, handler).server_time() == 1700000000123


def test_facade_exposes_market_without_credentials(handler, monkeypatch):
    from okx_client import Settings

    okx = Okx(Settings())
    monkeypatch.setattr(okx.rest, "_http", httpx.Client(transport=httpx.MockTransport(json_response([]))))
    assert okx.market.tickers("SPOT") == []
    assert "auth=False" in repr(okx)
    okx.close()
