"""签名与时间戳。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
from datetime import datetime, timedelta, timezone

import pytest

from okx_client.auth import (
    WS_LOGIN_PATH,
    build_prehash,
    iso_timestamp,
    rest_auth_headers,
    sign_request,
    ws_login_args,
)

SECRET = "test-key"
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")

# 回归基准：由独立实现（hashlib + hmac 直算）生成，防止拼接顺序被改坏。
REST_VECTOR = "xjt3qBFSdNN7nRh8WBJOxnXEbKnyQ9GZrqAA9CfHDLw="
POST_VECTOR = "M1HyUsA+C8rEzRSzjIpqpMm12OIOOwHBd759sgNAzX8="
WS_VECTOR = "5T0CzGmEL5lsgIEcqYnEqFTcx12Ry1tNYQkWOAa8H38="

ORDER_BODY = (
    '{"instId":"BTC-USDT","tdMode":"cash","side":"buy",'
    '"ordType":"limit","px":"1000","sz":"0.01"}'
)


def test_iso_timestamp_format_matches_okx():
    value = iso_timestamp(datetime(2020, 12, 8, 9, 8, 57, 715000, tzinfo=timezone.utc))
    assert value == "2020-12-08T09:08:57.715Z"
    assert ISO_RE.match(value)


def test_iso_timestamp_converts_to_utc():
    tz = timezone(timedelta(hours=8))
    value = iso_timestamp(datetime(2020, 12, 8, 17, 8, 57, 715000, tzinfo=tz))
    assert value == "2020-12-08T09:08:57.715Z"


def test_iso_timestamp_default_is_utc_now():
    assert ISO_RE.match(iso_timestamp())


def test_prehash_order_is_timestamp_method_path_body():
    assert build_prehash("T", "get", "/p", "B") == "TGET/pB"
    # 无 body 时以空串参与拼接，不能变成 "None" 或省略
    assert build_prehash("T", "GET", "/p") == "TGET/p"


def test_signature_is_base64_hmac_sha256_of_prehash():
    message = "2020-12-08T09:08:57.715ZGET/api/v5/account/balance?ccy=BTC"
    expected = base64.b64encode(
        hmac.new(SECRET.encode(), message.encode(), hashlib.sha256).digest()
    ).decode()
    actual = sign_request(SECRET, "2020-12-08T09:08:57.715Z", "GET", "/api/v5/account/balance?ccy=BTC")
    assert actual == expected


def test_get_query_string_belongs_to_request_path():
    assert (
        sign_request(SECRET, "2020-12-08T09:08:57.715Z", "GET", "/api/v5/account/balance?ccy=BTC")
        == REST_VECTOR
    )


def test_post_body_participates_in_signature():
    assert (
        sign_request(SECRET, "2020-12-08T09:08:57.715Z", "POST", "/api/v5/trade/order", ORDER_BODY)
        == POST_VECTOR
    )


def test_rest_auth_headers_set():
    headers = rest_auth_headers(
        "key", SECRET, "pass", "GET", "/api/v5/account/balance",
        timestamp="2020-12-08T09:08:57.715Z",
    )
    assert set(headers) == {
        "OK-ACCESS-KEY",
        "OK-ACCESS-SIGN",
        "OK-ACCESS-TIMESTAMP",
        "OK-ACCESS-PASSPHRASE",
    }
    assert headers["OK-ACCESS-TIMESTAMP"] == "2020-12-08T09:08:57.715Z"
    assert len(base64.b64decode(headers["OK-ACCESS-SIGN"])) == 32


def test_ws_login_args_uses_seconds_timestamp_and_fixed_path():
    args = ws_login_args("key", SECRET, "pass", unix_seconds=1700000000)
    assert args == {
        "apiKey": "key",
        "passphrase": "pass",
        "timestamp": "1700000000",
        "sign": WS_VECTOR,
    }
    assert WS_LOGIN_PATH == "/users/self/verify"


def test_ws_login_args_timestamp_is_ten_digit_seconds():
    args = ws_login_args("key", SECRET, "pass")
    assert len(args["timestamp"]) == 10


@pytest.mark.parametrize("method", ["get", "Get"])
def test_signature_is_method_case_insensitive_but_prehash_uppercases(method):
    assert sign_request(SECRET, "T", method, "/p") == sign_request(SECRET, "T", "GET", "/p")
