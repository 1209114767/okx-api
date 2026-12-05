"""配置加载：环境变量 + 可选 .env 文件。

环境变量一览（前缀统一 ``OKX_``）：

| 变量 | 说明 | 默认 |
|------|------|------|
| ``OKX_API_KEY`` | API Key | 空 |
| ``OKX_SECRET_KEY`` | API Secret | 空 |
| ``OKX_PASSPHRASE`` | API Passphrase | 空 |
| ``OKX_DEMO`` | 1/true/yes 时走模拟盘 | ``0``（实盘） |
| ``OKX_REGION`` | global / us / eea | ``global`` |
| ``OKX_BASE_URL`` | 显式覆盖 REST 域名 | 按 region+demo 推导 |
| ``OKX_TIMEOUT`` | 单请求超时（秒） | ``10`` |
| ``OKX_MAX_RETRIES`` | GET 类请求重试次数 | ``2`` |
| ``OKX_PROXY`` | 代理，如 ``http://127.0.0.1:7890`` | 空 |
| ``OKX_PROTECT_LIVE_TRADING`` | 1 时禁止实盘下单（本地保险丝） | ``0`` |

域名规则（官方文档）：
- 实盘 REST ``https://openapi.okx.com``；美/澳区 ``us.okx.com``、欧区 ``eea.okx.com``。
- 模拟盘 REST 同样是 ``openapi.okx.com``，靠请求头 ``x-simulated-trading: 1`` 区分。
- WS 实盘 ``wss://ws.okx.com:8443/ws/v5/{public,private,business}``；
  模拟盘 ``wss://wspap.okx.com:8443/ws/v5/...``。模拟盘 WS 域名与 REST 域名不同。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path

from .errors import OkxConfigError

_REST_DOMAINS = {
    "global": "https://openapi.okx.com",
    "us": "https://us.okx.com",
    "eea": "https://eea.okx.com",
}

_WS_HOSTS = {
    "live": "wss://ws.okx.com:8443/ws/v5",
    "demo": "wss://wspap.okx.com:8443/ws/v5",
}

_TRUTHY = {"1", "true", "yes", "y", "on"}
_FALSY = {"0", "false", "no", "n", "off", ""}


def _as_bool(raw: str | None, default: bool) -> bool:
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in _TRUTHY:
        return True
    if value in _FALSY:
        return False
    raise OkxConfigError(f"无法把 {raw!r} 解析成布尔值")


def parse_env_file(path: str | Path) -> dict[str, str]:
    """极简 .env 解析：``KEY=VALUE``，支持 ``#`` 注释与成对引号，不做变量展开。"""
    result: dict[str, str] = {}
    for raw_line in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        result[key] = value
    return result


@dataclass(frozen=True)
class Settings:
    """一次会话的连接与鉴权配置。"""

    api_key: str = ""
    secret_key: str = ""
    passphrase: str = ""
    demo: bool = False
    region: str = "global"
    base_url: str = ""
    timeout: float = 10.0
    max_retries: int = 2
    proxy: str = ""
    protect_live_trading: bool = False

    def __post_init__(self) -> None:
        if self.region not in _REST_DOMAINS:
            raise OkxConfigError(
                f"未知区域 {self.region!r}，可选：{', '.join(sorted(_REST_DOMAINS))}"
            )
        if not self.base_url:
            object.__setattr__(self, "base_url", _REST_DOMAINS[self.region])
        object.__setattr__(self, "base_url", self.base_url.rstrip("/"))

    # ------------------------------------------------------------------ 派生属性

    @property
    def has_credentials(self) -> bool:
        return bool(self.api_key and self.secret_key and self.passphrase)

    @property
    def simulated_header(self) -> dict[str, str]:
        """模拟盘需要附加的请求头，实盘为空 dict。"""
        return {"x-simulated-trading": "1"} if self.demo else {}

    @property
    def ws_public_url(self) -> str:
        return f"{self._ws_host}/public"

    @property
    def ws_private_url(self) -> str:
        return f"{self._ws_host}/private"

    @property
    def ws_business_url(self) -> str:
        return f"{self._ws_host}/business"

    @property
    def _ws_host(self) -> str:
        return _WS_HOSTS["demo" if self.demo else "live"]

    def require_credentials(self) -> None:
        if not self.has_credentials:
            raise OkxConfigError(
                "缺少 OKX 凭据：请设置 OKX_API_KEY / OKX_SECRET_KEY / OKX_PASSPHRASE"
            )

    def with_demo(self, demo: bool = True) -> "Settings":
        """返回切换模拟盘/实盘后的新配置（不可变对象，返回副本）。"""
        return replace(self, demo=demo)

    # ------------------------------------------------------------------ 构造

    @classmethod
    def load(
        cls,
        env_file: str | Path | None = None,
        *,
        environ: dict[str, str] | None = None,
        **overrides: object,
    ) -> "Settings":
        """从环境变量（可选叠加 .env）构造配置，``overrides`` 优先级最高。"""
        env = dict(os.environ if environ is None else environ)
        if env_file is not None:
            path = Path(env_file)
            if not path.is_file():
                raise OkxConfigError(f".env 不存在：{path}")
            for key, value in parse_env_file(path).items():
                env.setdefault(key, value)

        values: dict[str, object] = {
            "api_key": env.get("OKX_API_KEY", ""),
            "secret_key": env.get("OKX_SECRET_KEY", ""),
            "passphrase": env.get("OKX_PASSPHRASE", ""),
            "demo": _as_bool(env.get("OKX_DEMO"), False),
            "region": env.get("OKX_REGION", "global") or "global",
            "base_url": env.get("OKX_BASE_URL", "") or "",
            "timeout": float(env.get("OKX_TIMEOUT") or 10.0),
            "max_retries": int(env.get("OKX_MAX_RETRIES") or 2),
            "proxy": env.get("OKX_PROXY", ""),
            "protect_live_trading": _as_bool(env.get("OKX_PROTECT_LIVE_TRADING"), False),
        }
        values.update({k: v for k, v in overrides.items() if v is not None})
        return cls(**values)  # type: ignore[arg-type]
