"""公共行情示例（无需 API 凭据）。

    python examples/market_data.py
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone

from okx_client import Okx


def main() -> None:
    parser = argparse.ArgumentParser(description="OKX 行情速览")
    parser.add_argument("inst_id", nargs="?", default="BTC-USDT", help="产品 ID，如 BTC-USDT")
    parser.add_argument("--bar", default="1H", help="K 线周期，如 1m / 15m / 1H / 1D")
    parser.add_argument("--top", type=int, default=5, help="展示涨跌幅前 N 名（SPOT）")
    args = parser.parse_args()

    with Okx() as okx:
        server_ms = okx.market.server_time()
        offset = okx.rest.time_offset()
        print(f"服务器时间：{datetime.fromtimestamp(server_ms / 1000, timezone.utc):%Y-%m-%d %H:%M:%S} UTC")
        print(f"本地时钟偏差：{offset:+.2f}s（超 30s 会导致私有接口报 50102）\n")

        ticker = okx.market.ticker(args.inst_id)
        print(f"【{ticker.inst_id}】最新价 {ticker.last}")
        print(f"  24h 高/低：{ticker.high_24h} / {ticker.low_24h}")
        print(f"  24h 涨跌：{ticker.change_pct_24h:+.2f}%")
        print(f"  买一/卖一：{ticker.bid_px} / {ticker.ask_px}")

        inst = okx.market.instruments("SPOT", inst_id=args.inst_id)[0]
        print(f"  最小下单量：{inst.min_sz}  步长：{inst.lot_sz}  最小价格变动：{inst.tick_sz}")

        book = okx.market.books(args.inst_id, depth=1)
        print(f"  盘口 1 档：asks={book.get('asks')} bids={book.get('bids')}")

        print(f"\n最近 {args.bar} K 线（最新 3 根）：")
        for candle in okx.market.candles(args.inst_id, bar=args.bar, limit=3):
            ts = datetime.fromtimestamp(candle.ts / 1000, timezone.utc)
            print(f"  {ts:%Y-%m-%d %H:%M}  O={candle.open} H={candle.high} L={candle.low} C={candle.close}")

        print(f"\nUSDT 现货涨跌幅前 {args.top}：")
        ranked = [t for t in okx.market.tickers("SPOT") if t.inst_id.endswith("-USDT") and t.change_pct_24h]
        for t in sorted(ranked, key=lambda x: x.change_pct_24h, reverse=True)[: args.top]:
            print(f"  {t.inst_id:<16} {t.change_pct_24h:+7.2f}%  {t.last}")


if __name__ == "__main__":
    main()
