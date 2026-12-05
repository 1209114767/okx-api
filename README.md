# okx-api

对接 OKX（欧易）v5 API 的 Python 客户端：REST 行情 / 账户 / 交易 + WebSocket 实时推送，
自带签名、重试策略、断线自愈与实盘保护。

## 快速开始

需要 Python 3.10 或更高版本。在仓库根目录创建虚拟环境。

```bash
python -m venv .venv
```

Windows PowerShell 运行 `.venv\Scripts\Activate.ps1`，macOS 或 Linux 运行 `source .venv/bin/activate`。激活环境后安装并运行离线测试。

```bash
python -m pip install -e ".[dev]"
python -m pytest
```

运行公开行情示例可使用 `python examples/market_data.py`。访问私有接口时，将 `.env.example` 复制为 `.env`，填入自己的模拟盘凭据，并保持 `OKX_DEMO=1`。

只要行情不需要任何凭据：

```python
from okx_client import Okx

with Okx() as okx:
    print(okx.market.last_price("BTC-USDT"))
    print(okx.market.candles("BTC-USDT", bar="1H", limit=10)[0])
    print([t.inst_id for t in okx.market.instruments("SPOT")][:5])
```

## 目录结构

```
okx_client/
  auth.py       签名（REST HMAC-SHA256+Base64、WS login）与 ISO 时间戳
  config.py     Settings：环境变量 / .env、区域域名、模拟盘开关、超时重试
  client.py     OkxRestClient：请求构造、签名落地、重试、错误归一化
  ws.py         OkxWebSocket：public/private/business、登录、心跳、断线重连
  models.py     Ticker / Candle / Instrument / Balance / Position / OrderAck
  errors.py     OkxAPIError(带 code) / OkxAuthError / OkxRequestError ...
  api/
    market.py   公共行情与产品信息
    account.py  余额、持仓、账单、账户配置、杠杆
    trade.py    下单、撤单、改单、订单查询、策略委托
examples/       可直接运行的示例脚本
tests/          离线测试（httpx.MockTransport + 假 WS 连接）
```

## 关键实现约定

| 事项 | 做法 | 原因 |
|------|------|------|
| 签名原文 | `timestamp + METHOD + requestPath + body` | GET 参数必须拼进 `requestPath`，否则报 50102/签名错误 |
| 时间戳 | ISO 8601 UTC 毫秒，如 `2020-12-08T09:08:57.715Z` | 与服务器偏差 >30s 报 50102；`okx.rest.time_offset()` 可自检 |
| 基础域名 | `https://openapi.okx.com`；美/澳区 `us.okx.com`、欧区 `eea.okx.com` | 区域账号用错域名会鉴权失败 |
| 模拟盘 | 同一域名 + 请求头 `x-simulated-trading: 1`；WS 走 `wss://wspap.okx.com:8443/ws/v5/...` | 模拟盘 REST 与 WS 域名规则不同 |
| POST 重试 | **不自动重试** | 超时后服务端可能已受理，重发会重复下单 |
| GET 重试 | 网络异常 / 5xx 时指数退避重试（默认 2 次） | 幂等，安全 |
| 下单幂等 | 传 `cl_ord_id`，超时后按它回查 | 见 `examples/place_order.py` |
| 批量下单 | 逐条看 `sCode`，外层 `code=0` 不代表每笔成功 | OKX 语义 |
| WS 心跳 | 应用层每 20s 发 `{"op":"ping"}` | 服务端 30s 无数据即断连 |
| WS 重连 | `listen()` 自动重连 + 重新登录 + 重订阅 | 缺口需自行用 REST 补数 |

## 用法示例

```python
from okx_client import Okx, Settings

# 模拟盘 + 实盘保险丝
settings = Settings.load().with_demo(True)

with Okx(settings) as okx:
    okx.account.total_eq()
    okx.account.positions(inst_type="SWAP")

    ack = okx.trade.place_order(
        "BTC-USDT", "buy", "0.001",
        ord_type="limit", px="50000", td_mode="cash",
        cl_ord_id="my-0001",
    )[0]
    if not ack.ok:
        print(ack.s_code, ack.s_msg)
```

WebSocket：

```python
import asyncio
from okx_client import OkxWebSocket, Settings

async def main():
    ws = OkxWebSocket("private", Settings.load())
    async def on_msg(msg):
        print(msg["arg"]["channel"], msg.get("data"))
    await ws.listen([{"channel": "positions", "instType": "ANY"}], on_message=on_msg)

asyncio.run(main())
```

## 安全

- 不要把 `.env` 提交到仓库（`.gitignore` 已覆盖）。
- API Key 只勾选需要的权限，**不要勾选提币**；建议绑定 IP 白名单。
- 首次接入先用 `OKX_DEMO=1` 跑通，再切实盘；`OKX_PROTECT_LIVE_TRADING=1` 可强制实盘只读。
- 下单类接口不做自动重试是刻意设计，不要为了方便在外面套重试循环。

## 测试

```bash
pytest            # 92 个用例，全程离线，不消耗接口配额
pytest -k auth    # 只跑签名
```

签名有回归基准值锁定（`tests/test_auth.py`），改动拼接顺序会立刻失败。

## 联网自检与验证状态

```bash
python examples/smoke_check.py     # 7 个公共端点 + 时钟偏差，退出码 0 = 通过
```

原项目验证记录（2026-09-19，`global` 区域）：

| 项目 | 结果 |
|------|------|
| 公共 REST：server_time / ticker / tickers / candles / books / trades / instruments | 全部 `code=0`，SPOT 返回 1411 个产品 |
| 时钟偏差 | +1.3s（阈值 30s） |
| 公共 WebSocket `wss://ws.okx.com:8443/ws/v5/public` | 订阅 tickers 成功，持续收到推送 |
| 私有 REST / 私有 WebSocket 登录 | **未验证**（本机无 API 凭据，需你自备后跑 `examples/account_balance.py`） |
| 模拟盘（`OKX_DEMO=1`） | 未验证，逻辑与实盘仅差请求头/域名 |

踩坑记录：OKX 前置 WAF 会 403 掉部分默认 UA（实测 `Python-urllib/3.x`），因此客户端
固定发送 `User-Agent: okx-client/0.1.0 (python-httpx)`。

## 现状与后续

已覆盖：行情（tickers/ticker/books/candles/history-candles/trades/index）、
账户（balance/positions/bills/config/leverage/max-size/fee-rate）、
交易（order/batch/cancel/amend/close-position/orders-pending/history/fills/策略委托）、
WS（public/private/business，登录 + 心跳 + 自愈）。

未实现（按需再加）：资金划转与提币、子账户、网格/冰山等复杂策略委托、
REST 限流令牌桶（当前仅靠退避重试）、日志落盘与指标上报。

## 参考

- OKX API v5 文档：<https://www.okx.com/docs-v5/en/>
- 官方 Python SDK `python-okx`：本项目刻意不依赖它，自己实现签名与传输，
  避免 SDK 版本升级带来的行为变化；需要对照时可另行安装。
