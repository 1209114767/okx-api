"""WebSocket 实时推送示例。

    python examples/ws_stream.py                                  # 公共：BTC-USDT 行情
    python examples/ws_stream.py --inst ETH-USDT --channel books  # 盘口
    python examples/ws_stream.py --private                        # 私有：持仓/订单（需凭据）
    python examples/ws_stream.py --demo --private                 # 模拟盘私有频道

按 Ctrl+C 退出。
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime, timezone

from okx_client import OkxWebSocket, Settings


def build_args(args: argparse.Namespace) -> list[dict]:
    if args.private:
        return [{"channel": args.channel, "instType": "ANY"}] if args.channel != "account" else [
            {"channel": "account"}
        ]
    if args.channel == "tickers":
        return [{"channel": "tickers", "instId": args.inst}]
    if args.channel == "books":
        return [{"channel": "books5", "instId": args.inst}]
    if args.channel == "trades":
        return [{"channel": "trades", "instId": args.inst}]
    if args.channel == "candle":
        return [{"channel": "candle1m", "instId": args.inst}]
    raise SystemExit(f"不支持的频道：{args.channel}")


def render(message: dict) -> str:
    arg = message.get("arg", {})
    data = message.get("data")
    if isinstance(data, list) and data and isinstance(data[0], dict):
        first = data[0]
        if "last" in first:
            return f"{arg.get('instId')} 最新价 {first['last']}（{len(data)} 条）"
        return json.dumps(first, ensure_ascii=False)[:160]
    return json.dumps(message, ensure_ascii=False)[:160]


async def run(ws: OkxWebSocket, args: list[dict]) -> None:
    count = 0

    async def on_message(message: dict) -> None:
        nonlocal count
        count += 1
        stamp = datetime.now(timezone.utc).strftime("%H:%M:%S")
        print(f"[{stamp}] #{count:<5} {render(message)}")

    print(f"订阅 {args}，Ctrl+C 退出\n")
    await ws.listen(args, on_message=on_message)


def main() -> None:
    parser = argparse.ArgumentParser(description="OKX WebSocket 订阅")
    parser.add_argument("--inst", default="BTC-USDT")
    parser.add_argument("--channel", default="tickers", help="tickers / books / trades / candle；私有：account / positions / orders")
    parser.add_argument("--private", action="store_true", help="私有频道（自动登录）")
    parser.add_argument("--demo", action="store_true", help="模拟盘")
    args = parser.parse_args()

    settings = Settings.load().with_demo(args.demo)
    if args.private and not settings.has_credentials:
        raise SystemExit("私有频道需要 OKX_API_KEY / OKX_SECRET_KEY / OKX_PASSPHRASE")

    ws = OkxWebSocket("private" if args.private else "public", settings)
    print(f"连接：{ws.url}")
    try:
        asyncio.run(run(ws, build_args(args)))
    except KeyboardInterrupt:
        print("\n已退出")


if __name__ == "__main__":
    main()
