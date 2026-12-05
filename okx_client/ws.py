"""OKX v5 WebSocket 客户端（asyncio）。

- 频道：``public``（行情）、``private``（账户/持仓/订单）、``business``（蜡烛等）。
- 私有频道连接后自动 ``login``；登录被拒会抛 :class:`~okx_client.errors.OkxAuthError`。
- 连接空闲超过 30 秒会被服务端断开，因此内部以 20 秒间隔发送应用层 ``{"op":"ping"}``。
- :meth:`OkxWebSocket.listen` 提供断线自动重连 + 自动重新登录 + 自动重订阅；
  重连期间的数据缺口需自行用 REST 补齐（OKX 不提供 WS 补发）。

文档参考：Websocket Overview / Check Heartbeat。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import Any, Awaitable, Callable, Mapping, Sequence

try:  # REST 用户可以完全不装 websockets
    import websockets
    from websockets.exceptions import ConnectionClosed
except ImportError:  # pragma: no cover - 依赖缺失分支
    websockets = None  # type: ignore[assignment]

    class ConnectionClosed(Exception):  # type: ignore[no-redef]
        """占位，仅在未安装 websockets 时用于满足类型注解。"""


from .auth import ws_login_args
from .config import Settings
from .errors import OkxAuthError, OkxConfigError, OkxWebSocketError

logger = logging.getLogger("okx_client.ws")

Handler = Callable[[dict[str, Any]], Any | Awaitable[Any]]

CHANNELS = ("public", "private", "business")
#: 服务端 30 秒无数据即断连，留出余量。
DEFAULT_PING_INTERVAL = 20.0


class OkxWebSocket:
    """单个连接的 WebSocket 客户端。

    典型用法（私有频道流式监听）::

        async def on_msg(msg):
            print(msg["arg"]["channel"], msg.get("data"))

        async with OkxWebSocket("private") as ws:
            await ws.subscribe([{"channel": "positions", "instType": "ANY"}])
            async for msg in ws:
                await on_msg(msg)

    需要断线自愈时改用 :meth:`listen`。
    """

    def __init__(
        self,
        channel: str = "public",
        settings: Settings | None = None,
        *,
        ping_interval: float = DEFAULT_PING_INTERVAL,
        reconnect_backoff: float = 1.0,
        max_backoff: float = 30.0,
    ) -> None:
        if channel not in CHANNELS:
            raise OkxWebSocketError(f"未知频道 {channel!r}，可选：{', '.join(CHANNELS)}")
        if websockets is None:
            raise OkxConfigError("未安装 websockets，请执行 pip install 'websockets>=12'")
        self.channel = channel
        self.settings = settings or Settings.load()
        self.ping_interval = ping_interval
        self.reconnect_backoff = reconnect_backoff
        self.max_backoff = max_backoff

        self._conn: Any = None
        self._ping_task: asyncio.Task[None] | None = None
        self._subscriptions: list[Mapping[str, Any]] = []
        self._req_seq = 0
        self._closing = False
        # 等待事件响应期间收到的推送先入队，避免被丢弃
        self._overflow: list[dict[str, Any]] = []

    # ------------------------------------------------------------------ 属性

    @property
    def url(self) -> str:
        return {
            "public": self.settings.ws_public_url,
            "private": self.settings.ws_private_url,
            "business": self.settings.ws_business_url,
        }[self.channel]

    @property
    def connected(self) -> bool:
        return self._conn is not None and getattr(self._conn, "state", None) is not None

    # ------------------------------------------------------------------ 连接

    async def connect(self) -> "OkxWebSocket":
        """建立连接；私有频道会自动登录。"""
        self._closing = False
        self._overflow.clear()
        logger.debug("连接 %s", self.url)
        self._conn = await self._open()
        if self.channel == "private":
            await self._login()
        self._ping_task = asyncio.create_task(self._ping_loop())
        return self

    async def _open(self) -> Any:
        kwargs: dict[str, Any] = {
            "ping_interval": None,  # 由应用层 ping 接管
            "close_timeout": 5,
            "max_size": 4 * 1024 * 1024,
        }
        if self.settings.proxy:
            try:
                return await websockets.connect(self.url, proxy=self.settings.proxy, **kwargs)
            except TypeError:  # 老版本 websockets 无 proxy 参数
                logger.warning("当前 websockets 版本不支持代理参数，忽略 OKX_PROXY")
        return await websockets.connect(self.url, **kwargs)

    async def _login(self) -> None:
        settings = self.settings
        if not settings.has_credentials:
            raise OkxConfigError("私有频道需要 OKX_API_KEY / OKX_SECRET_KEY / OKX_PASSPHRASE")
        payload = {"op": "login", "args": [ws_login_args(
            settings.api_key, settings.secret_key, settings.passphrase
        )]}
        await self._send(payload)
        # 登录响应可能夹带其它消息，循环到拿到 login 事件为止。
        for _ in range(10):
            message = await self._recv_socket()
            if message.get("event") == "login":
                if str(message.get("code")) != "0":
                    raise OkxAuthError(
                        f"WS 登录失败：[{message.get('code')}] {message.get('msg')}"
                    )
                logger.debug("WS 登录成功 connId=%s", message.get("connId"))
                return
        raise OkxAuthError("WS 登录未收到 login 响应")

    async def close(self) -> None:
        self._closing = True
        if self._ping_task is not None:
            self._ping_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._ping_task
            self._ping_task = None
        if self._conn is not None:
            with contextlib.suppress(Exception):
                await self._conn.close()
            self._conn = None

    async def __aenter__(self) -> "OkxWebSocket":
        return await self.connect()

    async def __aexit__(self, *exc_info: object) -> None:
        await self.close()

    # ------------------------------------------------------------------ 收发

    async def _send(self, payload: Mapping[str, Any]) -> None:
        if self._conn is None:
            raise OkxWebSocketError("连接尚未建立，请先调用 connect()")
        await self._conn.send(json.dumps(payload, separators=(",", ":")))

    async def _recv_socket(self) -> dict[str, Any]:
        """直接从 socket 读一条消息（不消费缓冲区）。"""
        if self._conn is None:
            raise OkxWebSocketError("连接尚未建立")
        raw = await self._conn.recv()
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        if raw == "pong":  # 协议层心跳响应
            return {"event": "pong"}
        return json.loads(raw)

    async def _recv_raw(self) -> dict[str, Any]:
        """读一条消息：优先消费等待事件响应时暂存的推送。"""
        if self._overflow:
            return self._overflow.pop(0)
        return await self._recv_socket()

    async def recv(self) -> dict[str, Any]:
        """接收一条消息（已解析为 dict）。"""
        return await self._recv_raw()

    def __aiter__(self) -> "OkxWebSocket":
        return self

    async def __anext__(self) -> dict[str, Any]:
        try:
            return await self._recv_raw()
        except ConnectionClosed:
            raise StopAsyncIteration from None

    async def subscribe(
        self,
        args: Sequence[Mapping[str, Any]],
        *,
        remember: bool = True,
    ) -> dict[str, Any]:
        """订阅频道。

        Args:
            args: 形如 ``[{"channel": "tickers", "instId": "BTC-USDT"}]``。
            remember: 是否记录以便重连后自动重订阅。

        Returns:
            服务端 ``subscribe`` 事件响应。
        """
        if remember:
            for arg in args:
                if arg not in self._subscriptions:
                    self._subscriptions.append(dict(arg))
        return await self._await_event("subscribe", {"op": "subscribe", "args": list(args)})

    async def unsubscribe(self, args: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """退订频道。"""
        for arg in args:
            if arg in self._subscriptions:
                self._subscriptions.remove(arg)
        return await self._await_event("unsubscribe", {"op": "unsubscribe", "args": list(args)})

    async def _await_event(self, event: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        self._req_seq += 1
        await self._send({**payload, "id": str(self._req_seq)})
        for _ in range(20):
            message = await self._recv_socket()
            if message.get("event") == event:
                if str(message.get("code", "0")) != "0":
                    raise OkxWebSocketError(
                        f"{event} 失败：[{message.get('code')}] {message.get('msg')}"
                    )
                return message
            if message.get("event") == "error":
                raise OkxWebSocketError(
                    f"{message.get('code')} {message.get('msg')}（原始请求：{payload.get('op')}）"
                )
            # 事件响应之间夹带的数据推送：先存起来，交给后续 recv() 消费
            self._overflow.append(message)
        raise OkxWebSocketError(f"未收到 {event} 响应")

    # ------------------------------------------------------------------ 心跳

    async def _ping_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(self.ping_interval)
                await self._send({"op": "ping"})
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # 心跳失败即视为连接不可用
            logger.warning("心跳线程退出：%r", exc)

    # ------------------------------------------------------------------ 自愈监听

    async def listen(
        self,
        args: Sequence[Mapping[str, Any]],
        *,
        on_message: Handler | None = None,
        on_error: Callable[[Exception], Any] | None = None,
    ) -> None:
        """持续接收消息，断线后自动重连、重新登录并重订阅。

        Args:
            args: 要订阅的频道参数。
            on_message: 每条数据的回调，支持普通函数或协程函数。
            on_error: 连接级异常回调；未提供时仅记录日志。

        注意：重连会产生数据缺口，关键策略应自行用 REST（``trades`` /
        ``orders_history``）补数。
        """
        backoff = self.reconnect_backoff
        while not self._closing:
            try:
                if self._conn is None:
                    await self.connect()
                if args:
                    await self.subscribe(args)
                backoff = self.reconnect_backoff
                async for message in self:
                    event = message.get("event")
                    if event in ("pong", "subscribe", "unsubscribe", "login"):
                        continue
                    if event == "error":
                        logger.error("WS 错误：%s %s", message.get("code"), message.get("msg"))
                        continue
                    if on_message is not None:
                        result = on_message(message)
                        if asyncio.iscoroutine(result):
                            await result
            except ConnectionClosed as exc:
                logger.warning("WS 连接关闭：%r", exc)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if on_error is not None:
                    result = on_error(exc)
                    if asyncio.iscoroutine(result):
                        await result
                else:
                    logger.warning("WS 异常：%r", exc)

            if self._closing:
                break
            await self.close()
            self._closing = False
            logger.info("%.1fs 后重连", backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, self.max_backoff)


# ---------------------------------------------------------------------- 便捷构造


def public_ws(settings: Settings | None = None) -> OkxWebSocket:
    return OkxWebSocket("public", settings)


def private_ws(settings: Settings | None = None) -> OkxWebSocket:
    return OkxWebSocket("private", settings)


def business_ws(settings: Settings | None = None) -> OkxWebSocket:
    return OkxWebSocket("business", settings)
