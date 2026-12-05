"""常用返回实体的轻量数据类。

设计取舍：只做"从 dict 取值 + 类型转换"，不做校验。OKX 新增字段不会破坏解析，
未知字段被忽略。需要的原始字段随时可通过 ``raw`` 取回。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def _f(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _i(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@dataclass(slots=True)
class Ticker:
    """``/api/v5/market/tickers`` 与 ``ticker`` 的单条记录。"""

    inst_id: str
    last: float | None
    ask_px: float | None
    bid_px: float | None
    open_24h: float | None
    high_24h: float | None
    low_24h: float | None
    vol_24h: float | None
    vol_ccy_24h: float | None
    ts: int | None
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_api(cls, item: dict[str, Any]) -> "Ticker":
        return cls(
            inst_id=item.get("instId", ""),
            last=_f(item.get("last")),
            ask_px=_f(item.get("askPx")),
            bid_px=_f(item.get("bidPx")),
            open_24h=_f(item.get("open24h")),
            high_24h=_f(item.get("high24h")),
            low_24h=_f(item.get("low24h")),
            vol_24h=_f(item.get("vol24h")),
            vol_ccy_24h=_f(item.get("volCcy24h")),
            ts=_i(item.get("ts")),
            raw=item,
        )

    @property
    def change_pct_24h(self) -> float | None:
        """24 小时涨跌幅（%），数据不足时返回 None。"""
        if not self.last or not self.open_24h:
            return None
        return (self.last - self.open_24h) / self.open_24h * 100


@dataclass(slots=True)
class Candle:
    """K 线。OKX 数组顺序：ts, o, h, l, c, vol, volCcy, volCcyQuote, confirm。"""

    ts: int
    open: float
    high: float
    low: float
    close: float
    vol: float
    vol_ccy: float | None = None
    vol_ccy_quote: float | None = None
    confirm: bool = True

    @classmethod
    def from_api(cls, row: list[str]) -> "Candle":
        return cls(
            ts=int(row[0]),
            open=float(row[1]),
            high=float(row[2]),
            low=float(row[3]),
            close=float(row[4]),
            vol=float(row[5]),
            vol_ccy=_f(row[6]) if len(row) > 6 else None,
            vol_ccy_quote=_f(row[7]) if len(row) > 7 else None,
            confirm=(row[8] == "1") if len(row) > 8 else True,
        )


@dataclass(slots=True)
class Instrument:
    """交易产品基础信息。"""

    inst_id: str
    inst_type: str
    base_ccy: str
    quote_ccy: str
    tick_sz: float | None
    lot_sz: float | None
    min_sz: float | None
    state: str
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_api(cls, item: dict[str, Any]) -> "Instrument":
        return cls(
            inst_id=item.get("instId", ""),
            inst_type=item.get("instType", ""),
            base_ccy=item.get("baseCcy", ""),
            quote_ccy=item.get("quoteCcy", ""),
            tick_sz=_f(item.get("tickSz")),
            lot_sz=_f(item.get("lotSz")),
            min_sz=_f(item.get("minSz")),
            state=item.get("state", ""),
            raw=item,
        )


@dataclass(slots=True)
class Balance:
    """账户余额（单币种）。"""

    ccy: str
    eq: float | None
    cash_bal: float | None
    avail_bal: float | None
    frozen_bal: float | None
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_api(cls, item: dict[str, Any]) -> "Balance":
        return cls(
            ccy=item.get("ccy", ""),
            eq=_f(item.get("eq")),
            cash_bal=_f(item.get("cashBal")),
            avail_bal=_f(item.get("availBal")),
            frozen_bal=_f(item.get("frozenBal")),
            raw=item,
        )


@dataclass(slots=True)
class Position:
    """持仓。"""

    inst_id: str
    inst_type: str
    pos_side: str
    mgn_mode: str
    pos: float | None
    avg_px: float | None
    upl: float | None
    upl_ratio: float | None
    lever: float | None
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_api(cls, item: dict[str, Any]) -> "Position":
        return cls(
            inst_id=item.get("instId", ""),
            inst_type=item.get("instType", ""),
            pos_side=item.get("posSide", ""),
            mgn_mode=item.get("mgnMode", ""),
            pos=_f(item.get("pos")),
            avg_px=_f(item.get("avgPx")),
            upl=_f(item.get("upl")),
            upl_ratio=_f(item.get("uplRatio")),
            lever=_f(item.get("lever")),
            raw=item,
        )


@dataclass(slots=True)
class OrderAck:
    """下单/撤单/改单的逐条返回，``s_code == "0"`` 才算该条成功。"""

    ord_id: str
    cl_ord_id: str
    tag: str
    s_code: str
    s_msg: str
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_api(cls, item: dict[str, Any]) -> "OrderAck":
        return cls(
            ord_id=item.get("ordId", ""),
            cl_ord_id=item.get("clOrdId", ""),
            tag=item.get("tag", ""),
            s_code=str(item.get("sCode", "")),
            s_msg=item.get("sMsg", ""),
            raw=item,
        )

    @property
    def ok(self) -> bool:
        return self.s_code == "0"
