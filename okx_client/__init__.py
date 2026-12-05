"""OKX v5 API 客户端。

顶层入口 :class:`Okx` 把 REST 各业务域与 WebSocket 组合在一起：

    from okx_client import Okx

    okx = Okx()                                   # 读环境变量（默认实盘）
    print(okx.market.ticker("BTC-USDT").last)
    print(okx.account.total_eq())                 # 私有接口需凭据
    okx.close()

只要行情数据时可以不带凭据：``Okx().market.last_price("BTC-USDT")``。
"""

from pathlib import Path

from .client import OkxRestClient
from .config import Settings
from .errors import (
    OkxAPIError,
    OkxAuthError,
    OkxConfigError,
    OkxError,
    OkxLiveTradingRefused,
    OkxRequestError,
    OkxWebSocketError,
)
from .ws import OkxWebSocket

__version__ = "0.1.0"

__all__ = [
    "Okx",
    "OkxRestClient",
    "OkxWebSocket",
    "Settings",
    "OkxError",
    "OkxAPIError",
    "OkxAuthError",
    "OkxConfigError",
    "OkxRequestError",
    "OkxWebSocketError",
    "OkxLiveTradingRefused",
    "__version__",
]


class Okx:
    """REST 业务域门面。各域按需惰性构造，``close()`` 释放底层连接池。"""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        env_file: str | None = ".env",
    ) -> None:
        if settings is None:
            # 只有 .env 实际存在时才读它，避免"没建配置文件就启动失败"
            path = Path(env_file) if env_file else None
            settings = Settings.load(path if path and path.is_file() else None)
        self.settings = settings
        self.rest = OkxRestClient(settings)
        self._market = None
        self._account = None
        self._trade = None

    # ------------------------------------------------------------------ 业务域

    @property
    def market(self):
        """行情 / 公共数据（无需凭据）。"""
        if self._market is None:
            from .api.market import MarketAPI

            self._market = MarketAPI(self.rest)
        return self._market

    @property
    def account(self):
        """账户（需要凭据）。"""
        if self._account is None:
            from .api.account import AccountAPI

            self._account = AccountAPI(self.rest)
        return self._account

    @property
    def trade(self):
        """交易（需要凭据；下单不做自动重试）。"""
        if self._trade is None:
            from .api.trade import TradeAPI

            self._trade = TradeAPI(self.rest)
        return self._trade

    # ------------------------------------------------------------------ WebSocket

    def ws(self, channel: str = "public") -> OkxWebSocket:
        """创建 WebSocket 客户端（``public`` / ``private`` / ``business``）。"""
        return OkxWebSocket(channel, self.settings)

    # ------------------------------------------------------------------ 生命周期

    def close(self) -> None:
        self.rest.close()

    def __enter__(self) -> "Okx":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def __repr__(self) -> str:
        mode = "demo" if self.settings.demo else "live"
        return f"<Okx region={self.settings.region} mode={mode} auth={self.settings.has_credentials}>"
