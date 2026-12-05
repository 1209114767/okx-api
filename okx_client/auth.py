"""OKX v5 签名与时间戳工具。

REST 签名（官方文档 Signing Messages）：

    prehash = timestamp + method + requestPath + body
    sign    = base64(hmac_sha256(prehash, secret_key))

要点：
- ``timestamp`` 与请求头 ``OK-ACCESS-TIMESTAMP`` 必须是同一个值，ISO 8601 UTC、
  毫秒精度，例如 ``2020-12-08T09:08:57.715Z``；与服务器时间偏差超过 30 秒会报 50102。
- ``method`` 必须大写。
- ``requestPath`` 含 ``?`` 之后的 query string，GET 参数算在 path 里而不是 body。
- 无 body 时按空串参与拼接（不是 ``"null"``、不是省略）。

WebSocket 私有频道登录签名：timestamp 为**秒级 Unix 时间**（字符串），
method 固定 ``GET``，requestPath 固定 ``/users/self/verify``。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from datetime import datetime, timezone

WS_LOGIN_PATH = "/users/self/verify"


def iso_timestamp(when: datetime | None = None) -> str:
    """返回 OKX 要求的毫秒精度 ISO 8601 UTC 时间戳字符串。"""
    moment = when if when is not None else datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def build_prehash(timestamp: str, method: str, request_path: str, body: str = "") -> str:
    """拼接待签名原文。"""
    return f"{timestamp}{method.upper()}{request_path}{body}"


def _hmac_b64(secret_key: str, message: str) -> str:
    digest = hmac.new(secret_key.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


def sign_request(
    secret_key: str,
    timestamp: str,
    method: str,
    request_path: str,
    body: str = "",
) -> str:
    """对 REST 请求签名。"""
    return _hmac_b64(secret_key, build_prehash(timestamp, method, request_path, body))


def rest_auth_headers(
    api_key: str,
    secret_key: str,
    passphrase: str,
    method: str,
    request_path: str,
    body: str = "",
    *,
    timestamp: str | None = None,
) -> dict[str, str]:
    """生成私有 REST 请求所需的一组鉴权头。"""
    ts = timestamp or iso_timestamp()
    return {
        "OK-ACCESS-KEY": api_key,
        "OK-ACCESS-SIGN": sign_request(secret_key, ts, method, request_path, body),
        "OK-ACCESS-TIMESTAMP": ts,
        "OK-ACCESS-PASSPHRASE": passphrase,
    }


def ws_login_args(
    api_key: str,
    secret_key: str,
    passphrase: str,
    *,
    unix_seconds: int | None = None,
) -> dict[str, str]:
    """生成 WS 私有频道 ``login`` 的 args[0]。"""
    ts = str(unix_seconds if unix_seconds is not None else int(time.time()))
    message = build_prehash(ts, "GET", WS_LOGIN_PATH, "")
    return {
        "apiKey": api_key,
        "passphrase": passphrase,
        "timestamp": ts,
        "sign": _hmac_b64(secret_key, message),
    }
