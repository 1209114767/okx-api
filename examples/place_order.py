"""下单 / 撤单 / 改单示例。

默认走**模拟盘**，必须显式加 ``--live`` 才会打实盘 —— 实盘会产生真实资金变动。

    python examples/place_order.py                        # 模拟盘：限价挂单并撤单
    python examples/place_order.py --live                 # 实盘（谨慎）
    python examples/place_order.py --inst BTC-USDT --sz 0.0001 --px-offset -0.05

演示的三种常见写法：
1. 用 ``cl_ord_id`` 做幂等标识，网络超时后可以按它回查，避免重复下单；
2. 下单返回值要逐条看 ``sCode``，外层 ``code == "0"`` 不代表这笔单成交；
3. 改价用 ``amend_order``，撤单用 ``cancel_order``。
"""

from __future__ import annotations

import argparse
import time
import uuid

from okx_client import Okx, OkxAPIError, OkxRequestError, Settings
from okx_client.api import TradeAPI


def unique_cl_ord_id(prefix: str = "demo") -> str:
    """OKX 要求 clOrdId 为 1-32 位字母数字。"""
    return f"{prefix}{uuid.uuid4().hex[:16]}"


def place_with_timeout_guard(trade: TradeAPI, **order) -> str | None:
    """下单并在"超时"时回查状态，避免重复下单。"""
    cl_ord_id = order["cl_ord_id"]
    try:
        ack = trade.place_order(**order)[0]
    except OkxRequestError as exc:
        print(f"请求异常（可能已受理）：{exc}")
        print("按 clOrdId 回查……")
        for _ in range(3):
            time.sleep(1)
            found = trade.order(order["inst_id"], cl_ord_id=cl_ord_id)
            if found:
                print(f"订单已存在：state={found.get('state')} ordId={found.get('ordId')}")
                return found.get("ordId")
        print("未查到订单，可安全重试")
        return None

    if not ack.ok:
        print(f"下单被拒：sCode={ack.s_code} sMsg={ack.s_msg}")
        return None
    print(f"下单成功：ordId={ack.ord_id} clOrdId={ack.cl_ord_id}")
    return ack.ord_id


def main() -> None:
    parser = argparse.ArgumentParser(description="OKX 下单演示")
    parser.add_argument("--inst", default="BTC-USDT")
    parser.add_argument("--sz", default="0.0001", help="现货限价单为 base 币数量")
    parser.add_argument("--px-offset", type=float, default=-0.10, help="相对最新价的挂单偏移（%）")
    parser.add_argument("--live", action="store_true", help="打实盘；不加则走模拟盘")
    args = parser.parse_args()

    settings = Settings.load().with_demo(not args.live)
    if not settings.has_credentials:
        raise SystemExit("请先配置 OKX_API_KEY / OKX_SECRET_KEY / OKX_PASSPHRASE")

    with Okx(settings) as okx:
        print(f"环境：{'实盘' if not settings.demo else '模拟盘'}")
        if not settings.demo:
            print("⚠️  实盘模式：接下来会真实下单")

        last = okx.market.last_price(args.inst)
        if last is None:
            raise SystemExit(f"取不到 {args.inst} 最新价")
        price = round(last * (1 + args.px_offset / 100), 2)
        print(f"{args.inst} 最新价 {last}，本次挂单买价 {price}\n")

        # 买盘可用量校验：避免 51008 余额不足直接被拒
        avail = okx.account.max_avail_size(args.inst, "cash")
        print(f"最大可用：{avail[0].get('maxBuy') if avail else 'N/A'}\n")

        ord_id = place_with_timeout_guard(
            okx.trade,
            inst_id=args.inst,
            side="buy",
            sz=args.sz,
            ord_type="limit",
            px=str(price),
            td_mode="cash",
            cl_ord_id=unique_cl_ord_id(),
        )
        if ord_id is None:
            return

        # 改价：仅未成交限价单可改
        try:
            amended = okx.trade.amend_order(args.inst, ord_id=ord_id, new_px=round(price * 0.999, 2))[0]
            print(f"改单：{'成功' if amended.ok else amended.s_msg}")
        except OkxAPIError as exc:
            print(f"改单失败（可能已成交）：{exc}")

        pending = okx.trade.orders_pending(inst_type="SPOT", inst_id=args.inst)
        print(f"\n未成交挂单 {len(pending)} 条")

        cancelled = okx.trade.cancel_order(args.inst, ord_id=ord_id)[0]
        print(f"撤单：{'成功' if cancelled.ok else cancelled.s_msg}")

        detail = okx.trade.order(args.inst, ord_id=ord_id)
        print(f"最终状态：{detail.get('state')}")


if __name__ == "__main__":
    main()
