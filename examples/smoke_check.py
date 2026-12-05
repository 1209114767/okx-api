"""联网自检：用真实公共接口验证基线可用（不需要凭据，不下任何单）。

    python examples/smoke_check.py            # 检查 7 个公共端点 + 时钟偏差
    python examples/smoke_check.py --inst ETH-USDT

退出码 0 表示全部通过。适配"改成实盘前先确认网络与路径都对"的场景。
"""

from __future__ import annotations

import argparse
import sys
import time

from okx_client import Okx, OkxError, Settings

CHECKS = (
    ("server_time", lambda okx: okx.market.server_time()),
    ("ticker", lambda okx, i: okx.market.ticker(i)),
    ("tickers", lambda okx: okx.market.tickers("SPOT")),
    ("candles", lambda okx, i: okx.market.candles(i, bar="1H", limit=3)),
    ("books", lambda okx, i: okx.market.books(i, depth=1)),
    ("trades", lambda okx, i: okx.market.trades(i, limit=3)),
    ("instruments", lambda okx, i: okx.market.instruments("SPOT", inst_id=i)),
)


def main() -> int:
    parser = argparse.ArgumentParser(description="OKX 公共接口自检")
    parser.add_argument("--inst", default="BTC-USDT")
    parser.add_argument("--region", default=None, help="global / us / eea")
    args = parser.parse_args()

    settings = Settings.load(region=args.region) if args.region else Settings.load()
    print(f"域名：{settings.base_url}（区域 {settings.region}）\n")

    failures: list[str] = []
    with Okx(settings) as okx:
        for name, call in CHECKS:
            started = time.perf_counter()
            try:
                result = call(okx, args.inst) if name in ("ticker", "candles", "books", "trades", "instruments") else call(okx)
                count = len(result) if isinstance(result, list) else 1
                elapsed = (time.perf_counter() - started) * 1000
                print(f"  PASS  {name:<12} {count:>4} 条   {elapsed:6.0f} ms")
            except OkxError as exc:
                failures.append(name)
                print(f"  FAIL  {name:<12} {exc}")

        offset = okx.rest.time_offset()
        verdict = "OK" if abs(offset) < 30 else "⚠️ 偏差过大，私有接口会报 50102"
        print(f"\n时钟偏差：{offset:+.2f}s  {verdict}")
        if abs(offset) >= 30:
            failures.append("clock_offset")

    if failures:
        print(f"\n失败项：{', '.join(failures)}")
        return 1
    print("\n全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
