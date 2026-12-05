"""行情类接口（全部为公共接口，无需凭据）。

覆盖官方文档 Order Book Trading / Market Data 与 Public Data 下的常用端点。
"""

from __future__ import annotations

from typing import Any, Mapping

from ..client import OkxRestClient
from ..models import Candle, Instrument, Ticker

#: Candlesticks 支持的 bar 取值（UTC 结尾的变体见官方文档，此处列出常用集）。
BAR_INTERVALS = (
    "1m", "3m", "5m", "15m", "30m",
    "1H", "2H", "4H", "6H", "12H",
    "1D", "2D", "3D", "1W", "1M", "3M",
    "6Hutc", "12Hutc", "1Dutc", "1Wutc", "1Mutc",
)

INST_TYPES = ("SPOT", "MARGIN", "SWAP", "FUTURES", "OPTION")


class MarketAPI:
    """行情与公共数据。"""

    def __init__(self, client: OkxRestClient) -> None:
        self._client = client

    # ------------------------------------------------------------------ 公共数据

    def server_time(self) -> int:
        """服务器时间（毫秒）。"""
        return self._client.server_time()

    def instruments(
        self,
        inst_type: str,
        *,
        inst_id: str | None = None,
        underlying: str | None = None,
        inst_family: str | None = None,
    ) -> list[Instrument]:
        """GET /api/v5/public/instruments —— 交易产品基础信息（含 tickSz / lotSz / minSz）。"""
        rows = self._client.get(
            "/api/v5/public/instruments",
            {
                "instType": inst_type,
                "instId": inst_id,
                "uly": underlying,
                "instFamily": inst_family,
            },
        )
        return [Instrument.from_api(row) for row in rows]

    def mark_price(
        self,
        *,
        inst_type: str = "SWAP",
        inst_id: str | None = None,
        inst_family: str | None = None,
    ) -> list[dict[str, Any]]:
        """GET /api/v5/public/mark-price —— 标记价格（合约类）。"""
        return self._client.get(
            "/api/v5/public/mark-price",
            {"instType": inst_type, "instId": inst_id, "instFamily": inst_family},
        )

    # ------------------------------------------------------------------ 行情

    def tickers(self, inst_type: str = "SPOT") -> list[Ticker]:
        """GET /api/v5/market/tickers —— 某类产品的全部行情快照。"""
        rows = self._client.get("/api/v5/market/tickers", {"instType": inst_type})
        return [Ticker.from_api(row) for row in rows]

    def ticker(self, inst_id: str) -> Ticker:
        """GET /api/v5/market/ticker —— 单个产品行情。"""
        rows = self._client.get("/api/v5/market/ticker", {"instId": inst_id})
        return Ticker.from_api(rows[0])

    def last_price(self, inst_id: str) -> float | None:
        """取最新成交价，读不到返回 None。"""
        return self.ticker(inst_id).last

    def books(self, inst_id: str, depth: int = 5, *, full: bool = False) -> dict[str, Any]:
        """GET /api/v5/market/books —— 深度。

        Args:
            inst_id: 产品 ID，如 ``BTC-USDT``。
            depth: 前 N 档，仅取 1 / 5 / 20 / 50 档时用 ``books``；
                任意档位（达 400 档）用 ``books-full``。
            full: 走 ``/api/v5/market/books-full``。
        """
        path = "/api/v5/market/books-full" if full else "/api/v5/market/books"
        rows = self._client.get(path, {"instId": inst_id, "sz": depth})
        return rows[0] if rows else {}

    def candles(
        self,
        inst_id: str,
        *,
        bar: str = "1m",
        limit: int = 100,
        after: str | None = None,
        before: str | None = None,
    ) -> list[Candle]:
        """GET /api/v5/market/candles —— 最近 K 线（最多 300 条）。

        Args:
            bar: 见 ``BAR_INTERVALS``。
            after: 请求此时间戳（毫秒）**之前**的数据，用于翻页。
            before: 请求此时间戳**之后**的数据。
        """
        self._check_bar(bar)
        rows = self._client.get(
            "/api/v5/market/candles",
            {"instId": inst_id, "bar": bar, "limit": limit, "after": after, "before": before},
        )
        return [Candle.from_api(row) for row in rows]

    def candles_history(
        self,
        inst_id: str,
        *,
        bar: str = "1m",
        limit: int = 100,
        after: str | None = None,
        before: str | None = None,
    ) -> list[Candle]:
        """GET /api/v5/market/history-candles —— 历史 K 线（可追溯更早数据）。"""
        self._check_bar(bar)
        rows = self._client.get(
            "/api/v5/market/history-candles",
            {"instId": inst_id, "bar": bar, "limit": limit, "after": after, "before": before},
        )
        return [Candle.from_api(row) for row in rows]

    def trades(self, inst_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
        """GET /api/v5/market/trades —— 最近成交（最多 500 条）。"""
        return self._client.get("/api/v5/market/trades", {"instId": inst_id, "limit": limit})

    def history_trades(
        self,
        inst_id: str,
        *,
        trade_type: int = 1,
        after: str | None = None,
        before: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """GET /api/v5/market/history-trades —— 历史成交。

        Args:
            trade_type: 1 为公共成交，2 为个人成交（需要凭据，走私有请求）。
        """
        params: Mapping[str, Any] = {
            "instId": inst_id,
            "type": trade_type,
            "after": after,
            "before": before,
            "limit": limit,
        }
        if trade_type == 2:
            return self._client.private_get("/api/v5/market/history-trades", params)
        return self._client.get("/api/v5/market/history-trades", params)

    def index_tickers(self, quote_ccy: str = "USD") -> list[dict[str, Any]]:
        """GET /api/v5/market/index-tickers —— 指数行情。"""
        return self._client.get("/api/v5/market/index-tickers", {"quoteCcy": quote_ccy})

    # ------------------------------------------------------------------ 内部

    @staticmethod
    def _check_bar(bar: str) -> None:
        if bar not in BAR_INTERVALS:
            raise ValueError(
                f"不支持的 bar={bar!r}；可用：{', '.join(BAR_INTERVALS)}"
            )
