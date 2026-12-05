"""账户类接口（私有，需要 API Key / Secret / Passphrase）。"""

from __future__ import annotations

from typing import Any

from ..client import OkxRestClient
from ..models import Balance, Position


class AccountAPI:
    """余额、持仓、账单、账户配置、杠杆。"""

    def __init__(self, client: OkxRestClient) -> None:
        self._client = client
        self._client.settings.require_credentials()

    def balance(self, ccy: str | None = None) -> list[Balance]:
        """GET /api/v5/account/balance —— 账户余额；``ccy`` 可只看单个币种。"""
        rows = self._client.private_get("/api/v5/account/balance", {"ccy": ccy})
        details: list[dict[str, Any]] = []
        for row in rows:
            details.extend(row.get("details") or [])
        return [Balance.from_api(item) for item in details]

    def total_eq(self, ccy: str | None = None) -> float | None:
        """账户总权益（USD 计价）。"""
        rows = self._client.private_get("/api/v5/account/balance", {"ccy": ccy})
        if not rows:
            return None
        try:
            return float(rows[0].get("totalEq"))
        except (TypeError, ValueError):
            return None

    def config(self) -> dict[str, Any]:
        """GET /api/v5/account/config —— 账户配置（uid、持仓模式、手续费档位等）。"""
        rows = self._client.private_get("/api/v5/account/config")
        return rows[0] if rows else {}

    def positions(
        self,
        *,
        inst_type: str | None = None,
        inst_id: str | None = None,
        pos_id: str | None = None,
    ) -> list[Position]:
        """GET /api/v5/account/positions —— 当前持仓。"""
        rows = self._client.private_get(
            "/api/v5/account/positions",
            {"instType": inst_type, "instId": inst_id, "posId": pos_id},
        )
        return [Position.from_api(row) for row in rows]

    def positions_history(
        self,
        *,
        inst_type: str | None = None,
        inst_id: str | None = None,
        mgn_mode: str | None = None,
        after: str | None = None,
        before: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """GET /api/v5/account/positions-history —— 已平仓记录（近 3 个月）。"""
        return self._client.private_get(
            "/api/v5/account/positions-history",
            {
                "instType": inst_type,
                "instId": inst_id,
                "mgnMode": mgn_mode,
                "after": after,
                "before": before,
                "limit": limit,
            },
        )

    def bills(
        self,
        *,
        inst_type: str | None = None,
        ccy: str | None = None,
        bill_type: str | None = None,
        after: str | None = None,
        before: str | None = None,
        limit: int = 100,
        archive: bool = False,
    ) -> list[dict[str, Any]]:
        """GET /api/v5/account/bills[-archive] —— 账单流水（近 7 天 / 近 3 个月）。"""
        path = "/api/v5/account/bills-archive" if archive else "/api/v5/account/bills"
        return self._client.private_get(
            path,
            {
                "instType": inst_type,
                "ccy": ccy,
                "type": bill_type,
                "after": after,
                "before": before,
                "limit": limit,
            },
        )

    def leverage(self, inst_id: str, mgn_mode: str) -> list[dict[str, Any]]:
        """GET /api/v5/account/leverage-info —— 查询杠杆。``mgnMode``：cross / isolated。"""
        return self._client.private_get(
            "/api/v5/account/leverage-info", {"instId": inst_id, "mgnMode": mgn_mode}
        )

    def set_leverage(
        self,
        inst_id: str,
        lever: str | float,
        mgn_mode: str,
        *,
        ccy: str | None = None,
        pos_side: str | None = None,
    ) -> list[dict[str, Any]]:
        """POST /api/v5/account/set-leverage —— 设置杠杆。"""
        return self._client.private_post(
            "/api/v5/account/set-leverage",
            {
                "instId": inst_id,
                "lever": str(lever),
                "mgnMode": mgn_mode,
                "ccy": ccy,
                "posSide": pos_side,
            },
        )

    def max_size(self, inst_id: str, td_mode: str, *, ccy: str | None = None) -> list[dict[str, Any]]:
        """GET /api/v5/account/max-size —— 最大可下单张数/数量（含风险校验）。"""
        return self._client.private_get(
            "/api/v5/account/max-size", {"instId": inst_id, "tdMode": td_mode, "ccy": ccy}
        )

    def max_avail_size(
        self, inst_id: str, td_mode: str, *, ccy: str | None = None
    ) -> list[dict[str, Any]]:
        """GET /api/v5/account/max-avail-size —— 最大可用保证金。"""
        return self._client.private_get(
            "/api/v5/account/max-avail-size", {"instId": inst_id, "tdMode": td_mode, "ccy": ccy}
        )

    def fee_rate(self, *, inst_type: str, inst_id: str | None = None) -> list[dict[str, Any]]:
        """GET /api/v5/account/trade-fee —— 手续费率。"""
        return self._client.private_get(
            "/api/v5/account/trade-fee", {"instType": inst_type, "instId": inst_id}
        )
