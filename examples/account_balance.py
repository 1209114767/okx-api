"""账户与持仓示例（需要 API 凭据；只读，不下单）。

    python examples/account_balance.py
    python examples/account_balance.py --demo        # 走模拟盘
"""

from __future__ import annotations

import argparse

from okx_client import Okx, OkxConfigError, Settings


def main() -> None:
    parser = argparse.ArgumentParser(description="OKX 账户概览")
    parser.add_argument("--demo", action="store_true", help="使用模拟盘（x-simulated-trading: 1）")
    args = parser.parse_args()

    settings = Settings.load().with_demo(args.demo)
    if not settings.has_credentials:
        raise SystemExit("请先配置 OKX_API_KEY / OKX_SECRET_KEY / OKX_PASSPHRASE（可复制 .env.example）")

    try:
        with Okx(settings) as okx:
            cfg = okx.account.config()
            print(f"账户模式：{cfg.get('acctLv')}  UID：{cfg.get('uid')}")
            print(f"持仓模式：{cfg.get('posMode')}  手续费档：{cfg.get('feeTier')}\n")

            print(f"总权益：{okx.account.total_eq()} USD")
            balances = [b for b in okx.account.balance() if (b.cash_bal or 0) > 0]
            for b in sorted(balances, key=lambda x: x.eq or 0, reverse=True)[:10]:
                print(f"  {b.ccy:<8} 权益={b.eq:<18} 可用={b.avail_bal:<18} 冻结={b.frozen_bal}")

            positions = okx.account.positions()
            print(f"\n持仓 {len(positions)} 条：")
            for pos in positions:
                print(
                    f"  {pos.inst_id:<20} {pos.pos_side:<6} 数量={pos.pos} "
                    f"开仓均价={pos.avg_px} 未实现盈亏={pos.upl} ({pos.upl_ratio})"
                )

            bills = okx.account.bills(limit=5)
            print(f"\n最近 {len(bills)} 条账单：")
            for bill in bills:
                print(
                    f"  {bill.get('ts')}  {bill.get('ccy'):<6} {bill.get('balChg'):>12} "
                    f"{bill.get('type')} {bill.get('instId', '')}"
                )
    except OkxConfigError as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()
