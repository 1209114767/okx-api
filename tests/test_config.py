"""配置解析与域名/请求头派生。"""

from __future__ import annotations

import pytest

from okx_client import OkxConfigError, Settings

BASE_ENV = {
    "OKX_API_KEY": "k",
    "OKX_SECRET_KEY": "s",
    "OKX_PASSPHRASE": "p",
}


def test_defaults_are_live_global():
    settings = Settings.load(environ={})
    assert settings.demo is False
    assert settings.region == "global"
    assert settings.base_url == "https://openapi.okx.com"
    assert settings.timeout == 10.0
    assert settings.max_retries == 2


def test_env_credentials_and_demo_flag():
    settings = Settings.load(environ={**BASE_ENV, "OKX_DEMO": "1"})
    assert settings.has_credentials
    assert settings.demo is True
    assert settings.simulated_header == {"x-simulated-trading": "1"}


@pytest.mark.parametrize("raw,expected", [("1", True), ("true", True), ("yes", True), ("ON", True),
                                          ("0", False), ("false", False), ("no", False), ("", False)])
def test_demo_flag_truthiness(raw, expected):
    assert Settings.load(environ={"OKX_DEMO": raw}).demo is expected


def test_invalid_demo_flag_raises():
    with pytest.raises(OkxConfigError):
        Settings.load(environ={"OKX_DEMO": "maybe"})


def test_live_has_no_simulated_header():
    assert Settings.load(environ={}).simulated_header == {}


@pytest.mark.parametrize(
    "region,expected",
    [("global", "https://openapi.okx.com"), ("us", "https://us.okx.com"), ("eea", "https://eea.okx.com")],
)
def test_regional_rest_domains(region, expected):
    assert Settings(region=region).base_url == expected


def test_unknown_region_raises():
    with pytest.raises(OkxConfigError):
        Settings(region="mars")


def test_base_url_override_wins_over_region():
    settings = Settings(region="us", base_url="http://127.0.0.1:8080/")
    assert settings.base_url == "http://127.0.0.1:8080"


def test_ws_urls_differ_between_live_and_demo():
    live = Settings(demo=False)
    demo = Settings(demo=True)
    assert live.ws_public_url == "wss://ws.okx.com:8443/ws/v5/public"
    assert live.ws_private_url == "wss://ws.okx.com:8443/ws/v5/private"
    assert live.ws_business_url == "wss://ws.okx.com:8443/ws/v5/business"
    assert demo.ws_public_url == "wss://wspap.okx.com:8443/ws/v5/public"
    assert demo.ws_private_url == "wss://wspap.okx.com:8443/ws/v5/private"
    # 模拟盘 REST 域名与 WS 域名不同，这里断言 REST 仍是 openapi
    assert demo.base_url == "https://openapi.okx.com"


def test_with_demo_returns_new_instance():
    settings = Settings(api_key="k")
    toggled = settings.with_demo(True)
    assert toggled.demo is True and settings.demo is False
    assert toggled.api_key == "k"


def test_require_credentials_raises_when_incomplete():
    with pytest.raises(OkxConfigError):
        Settings(api_key="k").require_credentials()


def test_protect_live_trading_flag():
    assert Settings.load(environ={"OKX_PROTECT_LIVE_TRADING": "1"}).protect_live_trading is True
    assert Settings.load(environ={}).protect_live_trading is False


def test_overrides_beat_env():
    settings = Settings.load(environ={**BASE_ENV, "OKX_REGION": "us"}, region="eea")
    assert settings.region == "eea"
    assert settings.base_url == "https://eea.okx.com"


def test_env_file_is_lower_priority_than_process_env(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# 注释\nOKX_API_KEY=from-file\nOKX_SECRET_KEY='quoted'\nOKX_PASSPHRASE=\"dq\"\nBAD_LINE\n",
        encoding="utf-8",
    )
    settings = Settings.load(env_file, environ={"OKX_API_KEY": "from-env"})
    assert settings.api_key == "from-env"
    assert settings.secret_key == "quoted"
    assert settings.passphrase == "dq"


def test_missing_env_file_raises(tmp_path):
    with pytest.raises(OkxConfigError):
        Settings.load(tmp_path / "nope.env", environ={})
