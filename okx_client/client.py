"""OKX v5 REST 核心客户端：请求构造、签名、重试、错误归一化。"""

from __future__ import annotations

import json
import logging
import time as _time
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence
from urllib.parse import urlencode

import httpx

from .auth import iso_timestamp, rest_auth_headers
from .config import Settings
from .errors import OkxAPIError, OkxAuthError, OkxRequestError

logger = logging.getLogger("okx_client")

#: 幂等 HTTP 方法，可安全重试。
RETRYABLE_METHODS = frozenset({"GET", "HEAD"})
#: 传输层异常（请求可能已到达服务端，POST 类接口一律不自动重试，避免重复下单）。
TRANSPORT_ERRORS = (httpx.TransportError, httpx.TimeoutException)
#: OKX 前置 WAF 会拦掉部分默认 UA（实测 ``Python-urllib/x`` 直接 403），显式声明更稳。
USER_AGENT = "okx-client/0.1.0 (python-httpx)"


def _encode_query(params: Mapping[str, Any] | None) -> str:
    """把参数编码成 query string，``None`` / 空串会被丢弃。"""
    if not params:
        return ""
    clean = {k: v for k, v in params.items() if v is not None and v != ""}
    return urlencode(clean, doseq=True)


class OkxRestClient:
    """同步 REST 客户端。

    典型用法::

        client = OkxRestClient()                     # 读环境变量
        client.get("/api/v5/market/ticker", {"instId": "BTC-USDT"})
        client.private_get("/api/v5/account/balance")
        client.close()

    或作为上下文管理器使用。请求体与 query 由本类统一构造，保证"签名的字符串"
    与"实际发出的内容"完全一致。
    """

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http_client: httpx.Client | None = None,
        raise_on_item_error: bool = False,
    ) -> None:
        self.settings = settings or Settings.load()
        self.raise_on_item_error = raise_on_item_error
        self._owns_http = http_client is None
        self._http = http_client or httpx.Client(
            timeout=self.settings.timeout,
            proxy=self.settings.proxy or None,
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
            follow_redirects=True,
        )

    # ------------------------------------------------------------------ 生命周期

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    def __enter__(self) -> "OkxRestClient":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # ------------------------------------------------------------------ 底层请求

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        body: Mapping[str, Any] | Sequence[Any] | None = None,
        auth: bool = False,
        retries: int | None = None,
    ) -> list[dict[str, Any]]:
        """发起请求并返回响应体的 ``data`` 字段。

        Raises:
            OkxAuthError: 私有接口但配置里没有凭据。
            OkxAPIError: OKX 返回非 0 的 ``code``。
            OkxRequestError: 网络层失败或响应不是合法 JSON。
        """
        method = method.upper()
        query = _encode_query(params)
        request_path = f"{path}?{query}" if query else path
        url = f"{self.settings.base_url}{request_path}"

        payload: str = ""
        if body is not None:
            payload = json.dumps(body, separators=(",", ":"), ensure_ascii=False)

        headers: dict[str, str] = {"Content-Type": "application/json"}
        headers.update(self.settings.simulated_header)
        if auth:
            if not self.settings.has_credentials:
                raise OkxAuthError(f"{method} {path} 需要凭据，但配置中缺少 API Key/Secret/Passphrase")
            headers.update(
                rest_auth_headers(
                    self.settings.api_key,
                    self.settings.secret_key,
                    self.settings.passphrase,
                    method,
                    request_path,
                    payload,
                )
            )

        max_retries = self.settings.max_retries if retries is None else retries
        can_retry = method in RETRYABLE_METHODS and max_retries > 0
        attempts = (max_retries + 1) if can_retry else 1
        endpoint = f"{method} {request_path}"

        last_error: Exception | None = None
        for attempt in range(attempts):
            try:
                request = self._http.build_request(
                    method,
                    url,
                    headers=headers,
                    content=payload.encode("utf-8") if payload else None,
                )
                response = self._http.send(request)
            except TRANSPORT_ERRORS as exc:
                last_error = OkxRequestError(f"{endpoint} 网络异常：{exc!r}")
                if attempt + 1 < attempts:
                    self._backoff(attempt, f"网络异常，重试：{exc!r}")
                    continue
                raise last_error from exc

            if response.status_code >= 500 and attempt + 1 < attempts:
                self._backoff(attempt, f"服务端 {response.status_code}，重试")
                continue
            if response.status_code >= 500:
                raise OkxRequestError(f"{endpoint} 服务端错误 HTTP {response.status_code}")

            return self._parse(response, endpoint)

        raise last_error or OkxRequestError(f"{endpoint} 请求失败")  # pragma: no cover

    def get(self, path: str, params: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        """公共 GET。"""
        return self.request("GET", path, params=params)

    def private_get(self, path: str, params: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        """私有 GET（自动签名）。"""
        return self.request("GET", path, params=params, auth=True)

    def private_post(
        self,
        path: str,
        body: Mapping[str, Any] | Sequence[Any],
    ) -> list[dict[str, Any]]:
        """私有 POST（自动签名）。

        注意：POST 不做自动重试——OKX 的"事务超时"语义下重复提交可能造成重复下单。
        超时后请用 ``clOrdId`` 查询订单状态再决定是否重发。
        """
        return self.request("POST", path, body=body, auth=True, retries=0)

    # ------------------------------------------------------------------ 诊断

    def server_time(self) -> int:
        """OKX 服务器时间（毫秒）。"""
        data = self.get("/api/v5/public/time")
        return int(data[0]["ts"])

    def time_offset(self) -> float:
        """本地时间与服务器时间的偏差（秒），正值表示本地快于服务器。

        偏差超过 30 秒会导致私有接口报 50102，建议下单前自检。
        """
        before = _time.time()
        server_ms = self.server_time()
        roundtrip = _time.time() - before
        server_seconds = server_ms / 1000.0
        local_midpoint = before + roundtrip / 2
        return local_midpoint - server_seconds

    def iso_now(self) -> str:
        """当前时间对应的 OKX 时间戳格式（便于排查 50102）。"""
        return iso_timestamp(datetime.now(timezone.utc))

    # ------------------------------------------------------------------ 内部工具

    def _backoff(self, attempt: int, reason: str) -> None:
        delay = min(0.5 * (2**attempt), 4.0)
        logger.warning("%s，%.1fs 后重试", reason, delay)
        _time.sleep(delay)

    def _parse(self, response: httpx.Response, endpoint: str) -> list[dict[str, Any]]:
        try:
            envelope = response.json()
        except ValueError as exc:
            raise OkxRequestError(
                f"{endpoint} 返回非 JSON（HTTP {response.status_code}）：{response.text[:200]}"
            ) from exc

        if not isinstance(envelope, dict):
            raise OkxRequestError(f"{endpoint} 返回结构异常：{envelope!r}")

        code = str(envelope.get("code", ""))
        if code != "0":
            raise OkxAPIError(
                code,
                str(envelope.get("msg") or ""),
                endpoint=endpoint,
                payload=envelope,
            )

        data = envelope.get("data")
        if data is None:
            return []
        if not isinstance(data, list):
            raise OkxRequestError(f"{endpoint} data 字段不是数组：{data!r}")

        if self.raise_on_item_error:
            self._raise_item_errors(data, endpoint)
        return data

    @staticmethod
    def _raise_item_errors(data: list[dict[str, Any]], endpoint: str) -> None:
        for item in data:
            s_code = str(item.get("sCode", "0") or "0")
            if s_code != "0":
                raise OkxAPIError(
                    s_code,
                    str(item.get("sMsg") or ""),
                    endpoint=endpoint,
                    payload=item,
                )
