"""测试共用夹具：用 ``httpx.MockTransport`` 断言出网请求，全程离线。"""

from __future__ import annotations

import json
from typing import Any, Callable

import httpx
import pytest

from okx_client import OkxRestClient, Settings

API_KEY = "test-key-0001"
SECRET_KEY = "test-key"
PASSPHRASE = "test-pass"


@pytest.fixture
def settings() -> Settings:
    """带凭据的实盘配置（不联网，仅用于签名断言）。"""
    return Settings(
        api_key=API_KEY,
        secret_key=SECRET_KEY,
        passphrase=PASSPHRASE,
        demo=False,
        max_retries=2,
    )


@pytest.fixture
def demo_settings() -> Settings:
    return Settings(
        api_key=API_KEY,
        secret_key=SECRET_KEY,
        passphrase=PASSPHRASE,
        demo=True,
        max_retries=0,
    )


def ok_body(data: list[dict[str, Any]] | None = None) -> str:
    return json.dumps({"code": "0", "msg": "", "data": data or []})


class RecordingHandler:
    """记录每次请求，并按脚本返回响应。"""

    def __init__(self, responder: Callable[[httpx.Request], httpx.Response] | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self.responder = responder

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.responder is not None:
            return self.responder(request)
        return httpx.Response(200, text=ok_body(), headers={"content-type": "application/json"})

    # -- 断言辅助 ---------------------------------------------------------

    @property
    def last(self) -> httpx.Request:
        assert self.requests, "没有任何请求被发出"
        return self.requests[-1]


def make_client(settings: Settings, handler: RecordingHandler, **kwargs: Any) -> OkxRestClient:
    transport = httpx.MockTransport(handler)
    http = httpx.Client(transport=transport)
    return OkxRestClient(settings, http_client=http, **kwargs)


@pytest.fixture
def handler() -> RecordingHandler:
    return RecordingHandler()
