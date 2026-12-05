"""交易类接口（私有）。

⚠️ 实盘安全：
- 本模块所有下单/改单/撤单请求**不做自动重试** —— 网络超时后服务端可能已受理，
  盲目重发会造成重复下单。请为每笔订单传 ``cl_ord_id``，超时后先用
  :meth:`TradeAPI.order` 查询状态再决定后续动作。
- 若在配置中设置 ``OKX_PROTECT_LIVE_TRADING=1``，则实盘环境下的下单类调用会直接
  抛 :class:`~okx_client.errors.OkxLiveTradingRefused`，只在模拟盘放行。默认关闭。
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from ..client import OkxRestClient
from ..errors import OkxLiveTradingRefused
from ..models import OrderAck

#: ordType 常用取值。
ORDER_TYPES = (
    "market",              # 市价
    "limit",               # 限价
    "post_only",           # 只做 maker
    "fok",                 # 全部成交否则取消
    "ioc",                 # 立即成交否则取消
    "optimal_limit_ioc",   # 市价 IOC（合约）
    "mmp",                 # 做市商保护
    "mmp_and_post_only",
)

#: tdMode 常用取值：现货 cash；杠杆/合约 cross、isolated。
TD_MODES = ("cash", "cross", "isolated")


class TradeAPI:
    """下单、撤单、改单、订单查询。"""

    def __init__(self, client: OkxRestClient) -> None:
        self._client = client
        self._client.settings.require_credentials()

    # ------------------------------------------------------------------ 下单

    def place_order(
        self,
        inst_id: str,
        side: str,
        sz: str | float,
        *,
        td_mode: str = "cash",
        ord_type: str = "limit",
        px: str | float | None = None,
        cl_ord_id: str | None = None,
        tag: str | None = None,
        pos_side: str | None = None,
        tgt_ccy: str | None = None,
        reduce_only: bool | None = None,
        **extra: Any,
    ) -> list[OrderAck]:
        """POST /api/v5/trade/order —— 下单。

        Args:
            inst_id: 产品 ID，如 ``BTC-USDT``。
            side: ``buy`` / ``sell``。
            sz: 数量。现货限价单指 base 币数量；市价买单由 ``tgt_ccy`` 决定含义。
            td_mode: ``cash``（现货）/ ``cross`` / ``isolated``。
            ord_type: 见 ``ORDER_TYPES``。
            px: 限价单必填；市价单不要传。
            cl_ord_id: 自定义订单 ID（1-32 位字母数字），强烈建议传，便于超时后幂等查询。

        Returns:
            单元素列表；判成功请用 ``ack.ok``（``sCode == "0"``）。
        """
        self._guard_trading("place_order")
        body: dict[str, Any] = {
            "instId": inst_id,
            "tdMode": td_mode,
            "side": side,
            "ordType": ord_type,
            "sz": str(sz),
            "px": None if px is None else str(px),
            "clOrdId": cl_ord_id,
            "tag": tag,
            "posSide": pos_side,
            "tgtCcy": tgt_ccy,
            "reduceOnly": reduce_only,
        }
        body.update(_camelize(extra))
        rows = self._client.private_post("/api/v5/trade/order", _prune(body))
        return [OrderAck.from_api(row) for row in rows]

    def place_batch_orders(self, orders: Sequence[Mapping[str, Any]]) -> list[OrderAck]:
        """POST /api/v5/trade/batch-orders —— 批量下单（单次最多 20 笔）。

        每一笔的成败看各自 ``sCode``，不会因为一笔失败而整批抛错。
        """
        self._guard_trading("place_batch_orders")
        if not orders:
            raise ValueError("orders 不能为空")
        if len(orders) > 20:
            raise ValueError(f"批量下单单次最多 20 笔，收到 {len(orders)} 笔")
        rows = self._client.private_post("/api/v5/trade/batch-orders", [_prune(o) for o in orders])
        return [OrderAck.from_api(row) for row in rows]

    # ------------------------------------------------------------------ 撤单 / 改单

    def cancel_order(
        self,
        inst_id: str,
        *,
        ord_id: str | None = None,
        cl_ord_id: str | None = None,
    ) -> list[OrderAck]:
        """POST /api/v5/trade/cancel-order —— 撤单，``ord_id`` 与 ``cl_ord_id`` 二选一。"""
        body = {"instId": inst_id, "ordId": ord_id, "clOrdId": cl_ord_id}
        rows = self._client.private_post("/api/v5/trade/cancel-order", _prune(body))
        return [OrderAck.from_api(row) for row in rows]

    def cancel_batch_orders(
        self, orders: Sequence[Mapping[str, Any]]
    ) -> list[OrderAck]:
        """POST /api/v5/trade/cancel-batch-orders —— 批量撤单（单次最多 20 笔）。"""
        if not orders:
            raise ValueError("orders 不能为空")
        if len(orders) > 20:
            raise ValueError(f"批量撤单单次最多 20 笔，收到 {len(orders)} 笔")
        rows = self._client.private_post(
            "/api/v5/trade/cancel-batch-orders", [_prune(o) for o in orders]
        )
        return [OrderAck.from_api(row) for row in rows]

    def amend_order(
        self,
        inst_id: str,
        *,
        ord_id: str | None = None,
        cl_ord_id: str | None = None,
        new_px: str | float | None = None,
        new_sz: str | float | None = None,
        new_cl_ord_id: str | None = None,
    ) -> list[OrderAck]:
        """POST /api/v5/trade/amend-order —— 改单（改价 / 改量）。

        注意：仅未成交的限价单可改；改单会丢失队列优先级。
        """
        body = {
            "instId": inst_id,
            "ordId": ord_id,
            "clOrdId": cl_ord_id,
            "newPx": None if new_px is None else str(new_px),
            "newSz": None if new_sz is None else str(new_sz),
            "newClOrdId": new_cl_ord_id,
        }
        rows = self._client.private_post("/api/v5/trade/amend-order", _prune(body))
        return [OrderAck.from_api(row) for row in rows]

    def close_position(
        self,
        inst_id: str,
        mgn_mode: str,
        *,
        pos_side: str | None = None,
        ccy: str | None = None,
        auto_cancel: bool | None = None,
    ) -> list[dict[str, Any]]:
        """POST /api/v5/trade/close-position —— 市价全平。"""
        self._guard_trading("close_position")
        body = {
            "instId": inst_id,
            "mgnMode": mgn_mode,
            "posSide": pos_side,
            "ccy": ccy,
            "autoCxl": auto_cancel,
        }
        return self._client.private_post("/api/v5/trade/close-position", _prune(body))

    # ------------------------------------------------------------------ 查询

    def order(
        self,
        inst_id: str,
        *,
        ord_id: str | None = None,
        cl_ord_id: str | None = None,
    ) -> dict[str, Any]:
        """GET /api/v5/trade/order —— 订单详情（超时后用它确认是否已受理）。"""
        rows = self._client.private_get(
            "/api/v5/trade/order", {"instId": inst_id, "ordId": ord_id, "clOrdId": cl_ord_id}
        )
        return rows[0] if rows else {}

    def orders_pending(
        self,
        *,
        inst_type: str | None = None,
        inst_id: str | None = None,
        ord_type: str | None = None,
        limit: int = 100,
        after: str | None = None,
        before: str | None = None,
    ) -> list[dict[str, Any]]:
        """GET /api/v5/trade/orders-pending —— 未成交订单列表。"""
        return self._client.private_get(
            "/api/v5/trade/orders-pending",
            {
                "instType": inst_type,
                "instId": inst_id,
                "ordType": ord_type,
                "limit": limit,
                "after": after,
                "before": before,
            },
        )

    def orders_history(
        self,
        *,
        inst_type: str = "SPOT",
        inst_id: str | None = None,
        state: str | None = None,
        limit: int = 100,
        after: str | None = None,
        before: str | None = None,
        archive: bool = False,
    ) -> list[dict[str, Any]]:
        """GET /api/v5/trade/orders-history[-archive] —— 历史订单（7 天 / 3 个月）。

        Args:
            state: ``canceled`` / ``filled`` / ``partially_filled`` 等。
        """
        path = "/api/v5/trade/orders-history-archive" if archive else "/api/v5/trade/orders-history"
        return self._client.private_get(
            path,
            {
                "instType": inst_type,
                "instId": inst_id,
                "state": state,
                "limit": limit,
                "after": after,
                "before": before,
            },
        )

    def fills(
        self,
        *,
        inst_type: str | None = None,
        inst_id: str | None = None,
        ord_id: str | None = None,
        limit: int = 100,
        archive: bool = False,
    ) -> list[dict[str, Any]]:
        """GET /api/v5/trade/fills[-history] —— 成交明细（含手续费）。"""
        path = "/api/v5/trade/fills-history" if archive else "/api/v5/trade/fills"
        return self._client.private_get(
            path,
            {"instType": inst_type, "instId": inst_id, "ordId": ord_id, "limit": limit},
        )

    # ------------------------------------------------------------------ 策略委托

    def place_algo_order(
        self,
        inst_id: str,
        side: str,
        sz: str | float,
        *,
        ord_type: str,
        td_mode: str = "cash",
        trigger_px: str | float | None = None,
        tp_trigger_px: str | float | None = None,
        tp_ord_px: str | float | None = None,
        sl_trigger_px: str | float | None = None,
        sl_ord_px: str | float | None = None,
        **extra: Any,
    ) -> list[dict[str, Any]]:
        """POST /api/v5/trade/order-algo —— 策略委托。

        Args:
            ord_type: ``conditional`` / ``oco`` / ``trigger`` / ``move_order_stop`` 等。
        """
        self._guard_trading("place_algo_order")
        body: dict[str, Any] = {
            "instId": inst_id,
            "side": side,
            "sz": str(sz),
            "ordType": ord_type,
            "tdMode": td_mode,
            "triggerPx": None if trigger_px is None else str(trigger_px),
            "tpTriggerPx": None if tp_trigger_px is None else str(tp_trigger_px),
            "tpOrdPx": None if tp_ord_px is None else str(tp_ord_px),
            "slTriggerPx": None if sl_trigger_px is None else str(sl_trigger_px),
            "slOrdPx": None if sl_ord_px is None else str(sl_ord_px),
        }
        body.update(_camelize(extra))
        return self._client.private_post("/api/v5/trade/order-algo", _prune(body))

    def cancel_algo_orders(self, orders: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        """POST /api/v5/trade/cancel-algos —— 撤销策略委托。"""
        return self._client.private_post("/api/v5/trade/cancel-algos", [_prune(o) for o in orders])

    def algo_orders_pending(
        self, *, ord_type: str, inst_type: str | None = None, inst_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """GET /api/v5/trade/orders-algo-pending —— 未触发策略委托。"""
        return self._client.private_get(
            "/api/v5/trade/orders-algo-pending",
            {"ordType": ord_type, "instType": inst_type, "instId": inst_id, "limit": limit},
        )

    # ------------------------------------------------------------------ 内部

    def _guard_trading(self, action: str) -> None:
        settings = self._client.settings
        if settings.protect_live_trading and not settings.demo:
            raise OkxLiveTradingRefused(
                f"已启用 OKX_PROTECT_LIVE_TRADING，拒绝在实盘执行 {action}；"
                "如需实盘请置 0，或改用模拟盘（OKX_DEMO=1）"
            )


def _prune(mapping: Mapping[str, Any]) -> dict[str, Any]:
    """去掉值为 None 的键；布尔值转成 OKX 需要的字符串。"""
    result: dict[str, Any] = {}
    for key, value in mapping.items():
        if value is None:
            continue
        if isinstance(value, bool):
            result[key] = "true" if value else "false"
        else:
            result[key] = value
    return result


def _camelize(mapping: Mapping[str, Any]) -> dict[str, Any]:
    """把 Python 风格的 ``ban_amend`` 转成 OKX 需要的 ``banAmend``。

    只影响 ``**extra`` 传入的参数；显式具名参数已是 camelCase。
    """
    if not mapping:
        return {}
    result: dict[str, Any] = {}
    for key, value in mapping.items():
        if "_" not in key:
            result[key] = value
            continue
        head, *rest = key.split("_")
        result[head + "".join(part[:1].upper() + part[1:] for part in rest)] = value
    return result
