"""把 Result 渲染成终端文本 / Markdown 报告 / 批量 CSV 行。"""
from __future__ import annotations

import unicodedata
from typing import Iterable

from .pricing import Result


def _w(s: str) -> int:
    """估算终端显示宽度：CJK 字符算 2 列。"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in s)


def _pad(s: str, width: int, align: str = "left") -> str:
    gap = max(0, width - _w(s))
    if align == "right":
        return " " * gap + s
    return s + " " * gap


def _money(x: float) -> str:
    return f"{x:,.2f}"


def _platform_name(res: Result) -> str:
    sc = res.scenario
    if sc.platform == "taobao":
        return "淘宝 / 天猫（天猫店）" if sc.shop_type == "tmall" else "淘宝（集市店）"
    return res.rules.label


def _kv(label: str, value: str, w_label: int = 30, w_val: int = 12) -> str:
    return "  " + _pad(label, w_label) + _pad(value, w_val, "right")


def render_console(res: Result) -> str:
    sc = res.scenario
    lines: list[str] = []
    lines.append(f"══ {sc.name} · {_platform_name(res)} ══")
    meta = f"规则版本 {res.rules.updated}"
    if sc.category:
        meta += f" ｜ 类目：{sc.category}"
    lines.append(meta)
    lines.append("")

    lines.append("【买家到手价】")
    lines.append(_kv(f"活动价小计（{sc.price:g} × {sc.qty}）", _money(res.base)))
    for label, amt in res.merchant_discount_items:
        lines.append(_kv(f"− 店铺/跨店 {label}", "-" + _money(amt)))
    for label, amt in res.platform_discount_items:
        lines.append(_kv(f"− 平台券 {label}", "-" + _money(amt)))
    if sc.buyer_shipping:
        lines.append(_kv("+ 买家承担运费", "+" + _money(sc.buyer_shipping)))
    lines.append(_kv("= 到手价（实付）", _money(res.buyer_pay)))
    lines.append(f"  原价 {_money(res.list_total)} 元 → 到手价约 {res.discount_ratio * 10:.2f} 折")
    lines.append("")

    lines.append("【商家结算】")
    lines.append(_kv("货款（扣商家承担优惠后）", _money(res.merchant_goods_revenue)))
    lines.append(_kv("计费基数（确收成交金额）", _money(res.fee_base)))
    lines.append(_kv(f"− 基础软件服务费 {res.rules.base_service_rate * 100:.2f}%", "-" + _money(res.base_service_fee)))
    if res.commission or res.commission_rate:
        cname = "天猫佣金" if sc.platform == "taobao" else "类目技术服务费"
        lines.append(_kv(f"− {cname} {res.commission_rate * 100:.2f}%", "-" + _money(res.commission)))
    if res.pay_later_fee:
        lines.append(_kv(f"− 先用后付 {res.rules.pay_later_rate * 100:.2f}%", "-" + _money(res.pay_later_fee)))
    if res.taoke_fee:
        lines.append(_kv(f"− 淘宝客/达人佣金 {sc.taoke_rate * 100:.2f}%", "-" + _money(res.taoke_fee)))
    lines.append(_kv("= 结算到账", _money(res.settlement)))
    lines.append("")

    lines.append("【单均利润与保本 ROI】")
    lines.append(_kv("成交单贡献", _money(res.success_contribution))
                 + f"   结算到账 − 商品成本 {_money(res.goods_cost)} − 履约 {_money(res.fulfillment)}")
    lines.append(_kv(f"退货退款单损失（退货率 {sc.return_rate * 100:.1f}%）", _money(res.loss_return)))
    lines.append(_kv(f"仅退款单损失（仅退款率 {sc.refund_only_rate * 100:.1f}%）", _money(res.loss_refund_only)))
    lines.append(_kv("计入售后期望贡献", _money(res.expected_contribution)))
    lines.append(_kv("单均贡献率", f"{res.expected_margin * 100:.1f}%"))
    if res.breakeven_roi is not None:
        lines.append(_kv("保本 ROI（实付 ÷ 期望贡献）", f"{res.breakeven_roi:.2f}"))
    else:
        lines.append(_kv("保本 ROI", "不存在（单均不赚钱）"))
    if res.net_at_target is not None:
        lines.append(_kv(f"目标 ROI {sc.target_roi:g} 时单均净利", _money(res.net_at_target)))
    lines.append("")

    if res.hints:
        lines.append("【提示】")
        for h in res.hints:
            lines.append(f"  · {h}")
        lines.append("")
    return "\n".join(lines)


def render_markdown(res: Result) -> str:
    sc = res.scenario
    out: list[str] = []
    out.append(f"# 到手价与保本 ROI 测算 · {sc.name}")
    out.append("")
    out.append(f"> 平台：{_platform_name(res)} ｜ 类目：{sc.category or '未指定'} ｜ 规则版本：{res.rules.updated} ｜ 数量：{sc.qty}")
    out.append("")
    out.append("## 一、买家端：到手价怎么来的")
    out.append("")
    out.append("| 项目 | 金额（元） | 承担方 |")
    out.append("|---|---:|---|")
    out.append(f"| 活动价小计（{sc.price:g} × {sc.qty}） | {_money(res.base)} | 买家 |")
    for label, amt in res.merchant_discount_items:
        out.append(f"| 店铺/跨店优惠：{label} | -{_money(amt)} | 商家 |")
    for label, amt in res.platform_discount_items:
        out.append(f"| 平台券：{label} | -{_money(amt)} | 平台 |")
    if sc.buyer_shipping:
        out.append(f"| 买家承担运费 | +{_money(sc.buyer_shipping)} | 买家 |")
    out.append(f"| **到手价（实付）** | **{_money(res.buyer_pay)}** | — |")
    out.append("")
    out.append(f"- 原价 {_money(res.list_total)} 元 → 到手价约 **{res.discount_ratio * 10:.2f} 折**。")
    out.append("- 优惠叠加口径：**平行优惠**（店铺券、跨店满减、平台券的门槛都按活动价小计判断，再依次扣减）；平台券由平台承担，不冲减商家货款。")
    out.append("")
    out.append("## 二、商家端：钱去哪了")
    out.append("")
    out.append("| 项目 | 金额（元） | 说明 |")
    out.append("|---|---:|---|")
    out.append(f"| 货款（扣商家承担优惠后） | {_money(res.merchant_goods_revenue)} | 平台券不扣商家 |")
    out.append(f"| 计费基数（确收成交金额） | {_money(res.fee_base)} | 货款 + 买家运费（含平台补贴） |")
    out.append(f"| 基础软件服务费 {res.rules.base_service_rate * 100:.2f}% | -{_money(res.base_service_fee)} | 淘宝/天猫 0.6%，确认收货后扣，退款不退 |")
    if res.commission or res.commission_rate:
        cname = "天猫类目佣金" if sc.platform == "taobao" else "类目技术服务费"
        out.append(f"| {cname} {res.commission_rate * 100:.2f}% | -{_money(res.commission)} | 按货款计 |")
    if res.pay_later_fee:
        out.append(f"| 先用后付 {res.rules.pay_later_rate * 100:.2f}% | -{_money(res.pay_later_fee)} | 按货款计 |")
    if res.taoke_fee:
        out.append(f"| 淘宝客/达人佣金 {sc.taoke_rate * 100:.2f}% | -{_money(res.taoke_fee)} | 按货款计 |")
    out.append(f"| **结算到账** | **{_money(res.settlement)}** | 平台扣完费后打给商家的钱 |")
    out.append("")
    out.append("## 三、单均利润与保本 ROI")
    out.append("")
    out.append("| 项目 | 数值 | 说明 |")
    out.append("|---|---:|---|")
    out.append(f"| 商品成本 | {_money(res.goods_cost)} | {sc.cost:g} × {sc.qty} |")
    out.append(f"| 履约成本 | {_money(res.fulfillment)} | 包装 {sc.packaging:g} + 快递 {sc.shipping_cost:g} + 运费险 {sc.shipping_insurance:g} |")
    out.append(f"| 成交单贡献 | {_money(res.success_contribution)} | 结算到账 − 商品成本 − 履约 |")
    out.append(f"| 退货退款单损失 | {_money(res.loss_return)} | 去程+退回运费+包装+运费险+折旧+不退的基础服务费 |")
    out.append(f"| 仅退款单损失 | {_money(res.loss_refund_only)} | 货钱两空 + 履约 + 不退的基础服务费 |")
    out.append(f"| 退货率 / 仅退款率 | {sc.return_rate * 100:.1f}% / {sc.refund_only_rate * 100:.1f}% | 场景设定 |")
    out.append(f"| **计入售后的单均期望贡献** | **{_money(res.expected_contribution)}** | (1−r−l)·成交贡献 − r·退货损失 − l·仅退款损失 |")
    out.append(f"| 单均贡献率 | {res.expected_margin * 100:.1f}% | 期望贡献 / 到手价 |")
    if res.breakeven_roi is not None:
        out.append(f"| **保本 ROI** | **{res.breakeven_roi:.2f}** | 到手价 ÷ 单均期望贡献；投流 ROI 低于它即亏 |")
    else:
        out.append("| **保本 ROI** | 不存在 | 单均期望贡献 ≤ 0，卖一单亏一单 |")
    if res.net_at_target is not None:
        out.append(f"| 目标 ROI {sc.target_roi:g} 时单均净利 | {_money(res.net_at_target)} | 期望贡献 − 到手价 ÷ 目标 ROI |")
    out.append("")
    if res.hints:
        out.append("## 四、提示与凑单机会")
        out.append("")
        for h in res.hints:
            out.append(f"- {h}")
        out.append("")
    out.append("---")
    out.append("")
    out.append("规则来源：")
    out.append("")
    for s in res.rules.sources:
        out.append(f"- {s}")
    out.append("")
    return "\n".join(out)


BATCH_HEADERS = [
    "商品", "平台", "店铺类型", "类目", "到手价", "原价", "折扣(折)", "货款",
    "平台费用合计", "结算到账", "单均贡献", "保本ROI", "目标ROI时单均净利", "提示",
]


def batch_row(res: Result) -> list[str]:
    sc = res.scenario
    hints = "；".join(res.hints)
    return [
        sc.name,
        _platform_name(res),
        sc.shop_type,
        sc.category,
        f"{res.buyer_pay:.2f}",
        f"{res.list_total:.2f}",
        f"{res.discount_ratio * 10:.2f}",
        f"{res.merchant_goods_revenue:.2f}",
        f"{res.platform_fee_total + res.taoke_fee:.2f}",
        f"{res.settlement:.2f}",
        f"{res.expected_contribution:.2f}",
        f"{res.breakeven_roi:.2f}" if res.breakeven_roi is not None else "—",
        f"{res.net_at_target:.2f}" if res.net_at_target is not None else "—",
        hints,
    ]


def render_batch_table(results: Iterable[Result]) -> str:
    rows = [batch_row(r) for r in results]
    cols = ["商品", "到手价", "单均贡献", "保本ROI", "目标ROI净利"]
    idx = [0, 4, 10, 11, 12]
    widths = [max([_w(cols[i])] + [_w(r[idx[i]]) for r in rows]) for i in range(len(cols))]
    lines = ["  ".join(_pad(cols[i], widths[i]) for i in range(len(cols)))]
    lines.append("  ".join("-" * widths[i] for i in range(len(cols))))
    for r in rows:
        lines.append("  ".join(_pad(r[idx[i]], widths[i]) for i in range(len(cols))))
    return "\n".join(lines)
