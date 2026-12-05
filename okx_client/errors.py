"""OKX 客户端异常体系。

OKX REST 统一返回 ``{"code": "...", "msg": "...", "data": [...]}``：
- ``code == "0"`` 视为成功；
- 批量接口（如批量下单）在外层 ``code == "0"`` 的同时，``data`` 每一项可能单独带
  ``sCode`` / ``sMsg``，这类"部分失败"由调用方决定是否抛错（见 ``raise_on_item_error``）。
"""

from __future__ import annotations

from typing import Any


class OkxError(Exception):
    """本库所有异常的基类。"""


class OkxConfigError(OkxError):
    """配置缺失或非法（例如缺少密钥、区域取值错误）。"""


class OkxAuthError(OkxError):
    """鉴权失败：未提供密钥却调用了私有接口，或 WS 登录被拒。"""


class OkxAPIError(OkxError):
    """OKX 返回了非 0 的业务错误码。

    Attributes:
        code: OKX 错误码，例如 ``"50102"``（时间戳过期）。
        msg: OKX 返回的错误描述。
        endpoint: 出错的 HTTP method + path，便于定位。
        payload: 原始响应体（若可解析）。
    """

    def __init__(
        self,
        code: str,
        msg: str,
        *,
        endpoint: str | None = None,
        payload: Any = None,
    ) -> None:
        self.code = code
        self.msg = msg
        self.endpoint = endpoint
        self.payload = payload
        super().__init__(f"[{code}] {msg}" + (f" ({endpoint})" if endpoint else ""))


class OkxRequestError(OkxError):
    """网络层错误（超时、连接失败、5xx）—— 请求可能未被服务端处理。"""


class OkxWebSocketError(OkxError):
    """WebSocket 层错误（登录失败、订阅被拒、连接异常）。"""


class OkxLiveTradingRefused(OkxError):
    """实盘保护：未显式开启实盘交易时拒绝下单类调用。"""
