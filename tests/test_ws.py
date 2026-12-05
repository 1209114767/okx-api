"""WebSocket：登录、订阅、心跳、自愈重连（全部用假连接，无需出网）。"""

from __future__ import annotations

import asyncio
import json

import pytest
from websockets.exceptions import ConnectionClosedOK
from websockets.frames import Close

from okx_client import OkxAuthError, OkxWebSocket, Settings
from okx_client.auth import sign_request, ws_login_args
from okx_client.errors import OkxConfigError, OkxWebSocketError

from .conftest import SECRET_KEY


def closed_ok() -> ConnectionClosedOK:
    """构造一个"对端正常关闭"异常（websockets 要求 frame 与 rcvd_then_sent 自洽）。"""
    return ConnectionClosedOK(Close(1000, "bye"), None)


class FakeConn:
    """够用的假连接：记录发出的消息，用队列喂入待收消息。"""

    state = "OPEN"

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.closed = False

    async def send(self, payload: str) -> None:
        self.sent.append(json.loads(payload))

    async def recv(self):
        item = await self.inbox.get()
        if isinstance(item, BaseException):
            raise item
        return item

    async def close(self) -> None:
        self.closed = True
        self.state = "CLOSED"

    # -- 测试辅助 ---------------------------------------------------------

    def push(self, payload) -> None:
        if isinstance(payload, (BaseException, str, bytes)):
            self.inbox.put_nowait(payload)
        else:
            self.inbox.put_nowait(json.dumps(payload))

    def ops(self) -> list[str]:
        return [msg.get("op", msg.get("event", "")) for msg in self.sent]


async def wait_until(predicate, timeout: float = 1.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("条件未在超时前满足")


def make_ws(channel="public", settings=None, **kwargs) -> tuple[OkxWebSocket, FakeConn]:
    ws = OkxWebSocket(channel, settings or Settings(api_key="k", secret_key=SECRET_KEY, passphrase="p"), **kwargs)
    conn = FakeConn()

    async def fake_open():
        return conn

    ws._open = fake_open  # type: ignore[method-assign]
    return ws, conn


SUBSCRIBE_OK = {"event": "subscribe", "arg": {"channel": "tickers", "instId": "BTC-USDT"}}
TICK = {"arg": {"channel": "tickers", "instId": "BTC-USDT"}, "data": [{"last": "60000"}]}


# ------------------------------------------------------------------ 基础

def test_urls_per_channel():
    live = Settings()
    assert OkxWebSocket("public", live).url == "wss://ws.okx.com:8443/ws/v5/public"
    assert OkxWebSocket("private", live).url == "wss://ws.okx.com:8443/ws/v5/private"
    assert OkxWebSocket("business", live).url == "wss://ws.okx.com:8443/ws/v5/business"
    assert OkxWebSocket("public", Settings(demo=True)).url == "wss://wspap.okx.com:8443/ws/v5/public"


def test_unknown_channel_rejected():
    with pytest.raises(OkxWebSocketError):
        OkxWebSocket("orders")


async def test_public_connect_does_not_login():
    ws, conn = make_ws("public")
    await ws.connect()
    assert conn.sent == []
    await ws.close()


async def test_private_connect_logs_in_with_correct_signature():
    ws, conn = make_ws("private")
    conn.push({"event": "login", "code": "0", "msg": "", "connId": "abc"})
    await ws.connect()

    login = conn.sent[0]
    assert login["op"] == "login"
    args = login["args"][0]
    assert args["apiKey"] == "k"
    assert args["passphrase"] == "p"
    assert len(args["timestamp"]) == 10  # 秒级
    assert args["sign"] == sign_request(SECRET_KEY, args["timestamp"], "GET", "/users/self/verify")
    assert args == ws_login_args("k", SECRET_KEY, "p", unix_seconds=int(args["timestamp"]))
    await ws.close()


async def test_private_login_failure_raises_auth_error():
    ws, conn = make_ws("private")
    conn.push({"event": "login", "code": "60009", "msg": "Login failed"})
    with pytest.raises(OkxAuthError) as exc:
        await ws.connect()
    assert "60009" in str(exc.value)
    await ws.close()


async def test_private_connect_without_credentials_raises():
    ws = OkxWebSocket("private", Settings())
    conn = FakeConn()

    async def fake_open():
        return conn

    ws._open = fake_open  # type: ignore[method-assign]
    with pytest.raises(OkxConfigError):
        await ws.connect()


# ------------------------------------------------------------------ 订阅

async def test_subscribe_sends_args_and_remembers_for_reconnect():
    ws, conn = make_ws()
    await ws.connect()
    conn.push(SUBSCRIBE_OK)

    response = await ws.subscribe([{"channel": "tickers", "instId": "BTC-USDT"}])

    assert response["event"] == "subscribe"
    sent = conn.sent[0]
    assert sent["op"] == "subscribe"
    assert sent["args"] == [{"channel": "tickers", "instId": "BTC-USDT"}]
    assert sent["id"] == "1"
    assert ws._subscriptions == [{"channel": "tickers", "instId": "BTC-USDT"}]
    await ws.close()


async def test_subscribe_error_event_raises():
    ws, conn = make_ws()
    await ws.connect()
    conn.push({"event": "error", "code": "60018", "msg": "Wrong URL or channel"})
    with pytest.raises(OkxWebSocketError):
        await ws.subscribe([{"channel": "nope"}])
    await ws.close()


async def test_data_pushed_during_subscribe_is_not_dropped():
    """等待 subscribe 响应期间夹带的数据推送必须被保留。"""
    ws, conn = make_ws()
    await ws.connect()
    conn.push(TICK)
    conn.push(SUBSCRIBE_OK)

    await ws.subscribe([{"channel": "tickers", "instId": "BTC-USDT"}])

    assert (await ws.recv())["data"][0]["last"] == "60000"
    await ws.close()


async def test_unsubscribe_removes_subscription():
    ws, conn = make_ws()
    await ws.connect()
    conn.push(SUBSCRIBE_OK)
    await ws.subscribe([{"channel": "tickers", "instId": "BTC-USDT"}])

    conn.push({"event": "unsubscribe", "arg": {"channel": "tickers"}})
    await ws.unsubscribe([{"channel": "tickers", "instId": "BTC-USDT"}])
    assert ws._subscriptions == []
    assert conn.sent[-1]["op"] == "unsubscribe"
    await ws.close()


# ------------------------------------------------------------------ 收发与心跳

async def test_recv_parses_text_and_bytes():
    ws, conn = make_ws()
    await ws.connect()
    conn.push(json.dumps(TICK))
    conn.push(json.dumps(TICK).encode("utf-8"))
    conn.push("pong")

    assert (await ws.recv())["data"][0]["last"] == "60000"
    assert (await ws.recv())["arg"]["channel"] == "tickers"
    assert (await ws.recv()) == {"event": "pong"}
    await ws.close()


async def test_ping_is_sent_periodically():
    ws, conn = make_ws(ping_interval=0.01)
    await ws.connect()
    await wait_until(lambda: any(m.get("op") == "ping" for m in conn.sent))
    await ws.close()


async def test_aiter_stops_on_connection_closed():
    ws, conn = make_ws()
    await ws.connect()
    conn.push(TICK)
    conn.push(closed_ok())

    seen = [msg async for msg in ws]
    assert len(seen) == 1
    await ws.close()


# ------------------------------------------------------------------ 自愈

async def test_listen_delivers_messages_then_reconnects_and_resubscribes(monkeypatch):
    settings = Settings(api_key="k", secret_key=SECRET_KEY, passphrase="p")
    ws = OkxWebSocket("public", settings, reconnect_backoff=0.01, ping_interval=1000)
    conns: list[FakeConn] = []

    async def fake_open():
        conn = FakeConn()
        conns.append(conn)
        return conn

    monkeypatch.setattr(ws, "_open", fake_open)

    received: list[dict] = []

    async def on_message(message):
        received.append(message)

    args = [{"channel": "tickers", "instId": "BTC-USDT"}]
    task = asyncio.create_task(ws.listen(args, on_message=on_message))
    try:
        await wait_until(lambda: len(conns) == 1)
        conns[0].push(SUBSCRIBE_OK)
        conns[0].push(TICK)
        conns[0].push(closed_ok())

        await wait_until(lambda: len(conns) == 2)
        conns[1].push(SUBSCRIBE_OK)
        conns[1].push(TICK)

        await wait_until(lambda: len(received) == 2)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    assert received[0]["data"][0]["last"] == "60000"
    # 重连后自动重新订阅
    assert conns[1].sent[0]["op"] == "subscribe"
    assert conns[1].sent[0]["args"] == args
    assert conns[0].closed is True


async def test_listen_survives_exception_and_reports_it():
    settings = Settings(api_key="k", secret_key=SECRET_KEY, passphrase="p")
    ws = OkxWebSocket("public", settings, reconnect_backoff=0.01, ping_interval=1000)
    conns: list[FakeConn] = []

    async def fake_open():
        conn = FakeConn()
        conns.append(conn)
        return conn

    ws._open = fake_open  # type: ignore[method-assign]
    errors: list[Exception] = []

    task = asyncio.create_task(ws.listen([], on_error=errors.append))
    try:
        await wait_until(lambda: len(conns) == 1)
        conns[0].push(OSError("network down"))
        await wait_until(lambda: len(conns) == 2)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    assert isinstance(errors[0], OSError)


async def test_async_context_manager_closes_connection():
    ws, conn = make_ws()
    async with ws:
        assert conn.closed is False
    assert conn.closed is True
