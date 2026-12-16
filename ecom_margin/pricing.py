"""核心测算：买家到手价（平行优惠叠加） + 商家结算 + 单均贡献 + 保本 ROI。"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from .rules import RuleSet

_NUM = r"(\d+(?:\.\d+)?)"
_PATTERNS = [
    ("step", re.compile(rf"^每满{_NUM}减{_NUM}$")),
    ("full", re.compile(rf"^满{_NUM}减{_NUM}$")),
    ("free", re.compile(rf"^(?:无门槛|立减){_NUM}$")),
]

DEFAULT_SHOP_TYPE = {"taobao": "tmall", "pdd": "pdd"}


@dataclass
class Discount:
    """一个满减/立减项。step=True 表示“每满 threshold 减 reduce”可循环叠加。"""

    label: str
    threshold: float
    reduce: float
    step: bool = False
    bearer: str = "merchant"  # merchant: 商家承担；platform: 平台承担

    def applies(self, base: float) -> bool:
        if self.threshold <= 0:
            return True
        return base >= self.threshold - 1e-9

    def amount(self, base: float) -> float:
        if not self.applies(base):
            return 0.0
        if self.threshold <= 0:
            return self.reduce
        if self.step:
            return math.floor(base / self.threshold) * self.reduce
        return self.reduce

    def gap_to_next(self, base: float) -> float:
        """距离下一个（更省的）档位还差多少。已触发非循环档位返回 0。"""
        if self.threshold <= 0:
            return 0.0
        if self.step:
            rem = base % self.threshold
            return 0.0 if abs(rem) < 1e-9 and base >= self.threshold else self.threshold - rem
        return max(0.0, self.threshold - base)


def parse_discount(text: str, bearer: str = "merchant") -> Discount:
    """支持：'满199减20' / '每满200减30' / '无门槛5' / '立减5'，也支持 {threshold, reduce, step} 内联表。"""
    if isinstance(text, dict):
        threshold = float(text.get("threshold", 0))
        reduce_ = float(text.get("reduce", 0))
        step = bool(text.get("step", False))
        label = str(text.get("label") or _label(threshold, reduce_, step))
        return Discount(label=label, threshold=threshold, reduce=reduce_, step=step, bearer=bearer)
    s = str(text).strip().replace(" ", "").replace("元", "")
    for kind, pat in _PATTERNS:
        m = pat.match(s)
        if not m:
            continue
        if kind == "step":
            threshold, reduce_ = float(m.group(1)), float(m.group(2))
            return Discount(label=f"每满{_trim(threshold)}减{_trim(reduce_)}", threshold=threshold, reduce=reduce_, step=True, bearer=bearer)
        if kind == "full":
            threshold, reduce_ = float(m.group(1)), float(m.group(2))
            return Discount(label=f"满{_trim(threshold)}减{_trim(reduce_)}", threshold=threshold, reduce=reduce_, step=False, bearer=bearer)
        reduce_ = float(m.group(1))
        return Discount(label=f"无门槛{_trim(reduce_)}", threshold=0.0, reduce=reduce_, step=False, bearer=bearer)
    raise ValueError(f"看不懂的优惠写法：{text!r}；请用 满199减20 / 每满200减30 / 无门槛5")


def _label(threshold: float, reduce_: float, step: bool) -> str:
    if threshold <= 0:
        return f"无门槛{_trim(reduce_)}"
    return f"{'每满' if step else '满'}{_trim(threshold)}减{_trim(reduce_)}"


def _trim(x: float) -> str:
    return str(int(x)) if abs(x - round(x)) < 1e-9 else f"{x:g}"


@dataclass
class Scenario:
    name: str = "未命名商品"
    platform: str = "taobao"
    shop_type: str = ""
    category: str = ""
    list_price: float = 0.0   # 原价/划线价
    price: float = 0.0        # 活动价（所有门槛按 活动价×数量 判断）
    qty: int = 1
    cost: float = 0.0         # 商品成本（采购/生产，不含包装）
    packaging: float = 1.0    # 包装耗材 / 单
    shipping_cost: float = 4.0  # 商家承担的快递费 / 单
    buyer_shipping: float = 0.0  # 买家承担的运费 / 单（不包邮时填）
    shipping_insurance: float = 0.0  # 运费险 / 单
    return_rate: float = 0.0    # 退货退款率（货能回来）
    refund_only_rate: float = 0.0  # 仅退款率（货不回来）
    return_shipping: float = 0.0   # 退货时商家承担的退回运费 / 单
    return_depreciation: float = 0.2  # 退货商品折旧率（占成本比例）
    taoke_rate: float = 0.0    # 淘宝客/达人佣金（按货款）
    target_roi: float | None = None  # 计划投流的 ROI，用于反推单均净利
    category_rate: float | None = None  # 手动覆盖类目佣金/类目技术服务费
    pay_later: bool = False    # 拼多多先用后付订单
    shop_coupons: list[Discount] = field(default_factory=list)
    cross_store: Discount | None = None
    platform_coupons: list[Discount] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Scenario":
        d = dict(data)
        platform = str(d.get("platform", "taobao")).lower()
        if platform not in ("taobao", "pdd"):
            raise ValueError(f"不支持的平台：{platform}（目前只有 taobao / pdd）")
        shop_type = str(d.get("shop_type") or DEFAULT_SHOP_TYPE[platform]).lower()
        if platform == "taobao" and shop_type not in ("tmall", "taobao"):
            raise ValueError("淘宝平台的 shop_type 只能是 tmall（天猫）或 taobao（集市）")
        if platform == "pdd":
            shop_type = "pdd"

        def f(key: str, default: float) -> float:
            v = d.get(key, default)
            return float(default if v in ("", None) else v)

        def coupons(key: str, bearer: str) -> list[Discount]:
            raw = d.get(key, [])
            if raw in ("", None):
                return []
            if isinstance(raw, str):
                raw = [x for x in re.split(r"[;；]", raw) if x.strip()]
            return [parse_discount(x, bearer) for x in raw]

        cross_raw = d.get("cross_store")
        cross = None
        if cross_raw not in ("", None):
            cross = parse_discount(cross_raw[0] if isinstance(cross_raw, list) else cross_raw, "merchant")

        price = f("price", 0.0)
        if price <= 0:
            raise ValueError(f"[{d.get('name', '场景')}] price 必须大于 0")
        qty = int(d.get("qty", 1) or 1)
        if qty < 1:
            raise ValueError("qty 必须 >= 1")
        r = f("return_rate", 0.0)
        l = f("refund_only_rate", 0.0)
        if r < 0 or l < 0 or r + l >= 1:
            raise ValueError("return_rate / refund_only_rate 必须在 [0,1) 且两者之和 < 1")
        target_v = d.get("target_roi")
        cat_v = d.get("category_rate")
        return cls(
            name=str(d.get("name") or "未命名商品"),
            platform=platform,
            shop_type=shop_type,
            category=str(d.get("category") or ""),
            list_price=f("list_price", price) or price,
            price=price,
            qty=qty,
            cost=f("cost", 0.0),
            packaging=f("packaging", 1.0),
            shipping_cost=f("shipping_cost", 4.0),
            buyer_shipping=f("buyer_shipping", 0.0),
            shipping_insurance=f("shipping_insurance", 0.0),
            return_rate=r,
            refund_only_rate=l,
            return_shipping=f("return_shipping", f("shipping_cost", 4.0)),
            return_depreciation=f("return_depreciation", 0.2),
            taoke_rate=f("taoke_rate", 0.0),
            target_roi=float(target_v) if target_v not in ("", None) else None,
            category_rate=float(cat_v) if cat_v not in ("", None) else None,
            pay_later=bool(int(d.get("pay_later", 0) or 0)) if not isinstance(d.get("pay_later"), bool) else d["pay_later"],
            shop_coupons=coupons("shop_coupons", "merchant"),
            cross_store=cross,
            platform_coupons=coupons("platform_coupons", "platform"),
        )


@dataclass
class Result:
    scenario: Scenario
    rules: RuleSet

    # 买家端
    base: float = 0.0                      # 活动价小计
    merchant_discount_items: list[tuple[str, float]] = field(default_factory=list)
    platform_discount_items: list[tuple[str, float]] = field(default_factory=list)
    merchant_discount: float = 0.0
    platform_discount: float = 0.0
    buyer_pay: float = 0.0                 # 买家到手价（实付）
    list_total: float = 0.0
    discount_ratio: float = 0.0            # 到手价 / 原价（折扣率，0.6 = 6 折）

    # 商家端
    merchant_goods_revenue: float = 0.0    # 货款（商家应得，未扣平台费）
    fee_base: float = 0.0                  # 平台计费基数（确收成交金额）
    base_service_fee: float = 0.0          # 基础软件服务费 / 技术服务费
    commission_rate: float = 0.0
    commission: float = 0.0                # 类目佣金 / 类目技术服务费
    pay_later_fee: float = 0.0
    taoke_fee: float = 0.0
    platform_fee_total: float = 0.0
    settlement: float = 0.0                # 结算到账
    fulfillment: float = 0.0               # 履约成本（包装 + 快递 + 运费险）

    # 利润与 ROI
    goods_cost: float = 0.0
    success_contribution: float = 0.0      # 成交且不退货的一单贡献
    loss_return: float = 0.0               # 退货退款一单的损失
    loss_refund_only: float = 0.0          # 仅退款一单的损失
    expected_contribution: float = 0.0     # 计入退货后的单均期望贡献
    expected_margin: float = 0.0           # 单均贡献 / 买家实付
    breakeven_roi: float | None = None     # 保本 ROI（实付 / 单均贡献）
    net_at_target: float | None = None     # 目标 ROI 下的单均净利
    hints: list[str] = field(default_factory=list)


def calculate(sc: Scenario, rules: RuleSet) -> Result:
    res = Result(scenario=sc, rules=rules)
    base = sc.price * sc.qty
    res.base = base
    res.list_total = sc.list_price * sc.qty

    # ---- 买家端：平行优惠（所有门槛都按 活动价×数量 判断，再依次扣减）----
    for d in sc.shop_coupons + ([sc.cross_store] if sc.cross_store else []):
        amt = min(d.amount(base), base)
        if amt > 0:
            res.merchant_discount_items.append((d.label, amt))
    res.merchant_discount = min(base, sum(a for _, a in res.merchant_discount_items))

    remaining = max(0.0, base - res.merchant_discount)
    for d in sc.platform_coupons:
        amt = min(d.amount(base), base)
        if amt > 0:
            res.platform_discount_items.append((d.label, amt))
    res.platform_discount = min(remaining, sum(a for _, a in res.platform_discount_items))

    res.buyer_pay = max(0.0, base - res.merchant_discount - res.platform_discount) + sc.buyer_shipping
    res.discount_ratio = res.buyer_pay / res.list_total if res.list_total > 0 else 0.0

    # ---- 商家端 ----
    res.merchant_goods_revenue = max(0.0, base - res.merchant_discount)
    # 平台计费基数 = 确收成交金额：淘宝含实付/运费/平台补贴；拼多多为实付+平台券 → 都等于 货款+买家运费
    res.fee_base = res.merchant_goods_revenue + sc.buyer_shipping
    raw_service = res.fee_base * rules.base_service_rate
    res.base_service_fee = min(raw_service, rules.base_service_cap) if rules.base_service_cap > 0 else raw_service
    res.commission_rate = sc.category_rate if sc.category_rate is not None else rules.commission_rate(sc.shop_type, sc.category)
    res.commission = res.merchant_goods_revenue * res.commission_rate
    res.pay_later_fee = res.merchant_goods_revenue * rules.pay_later_rate if sc.pay_later else 0.0
    res.taoke_fee = res.merchant_goods_revenue * sc.taoke_rate
    res.platform_fee_total = res.base_service_fee + res.commission + res.pay_later_fee
    res.settlement = res.fee_base - res.base_service_fee - res.commission - res.pay_later_fee - res.taoke_fee
    res.fulfillment = sc.packaging + sc.shipping_cost + sc.shipping_insurance

    # ---- 利润与保本 ROI ----
    res.goods_cost = sc.cost * sc.qty
    res.success_contribution = res.settlement - res.goods_cost - res.fulfillment
    # 退货退款：货回来但折旧；平台基础服务费不退；天猫佣金按线上退款可退，不重复扣
    res.loss_return = (
        sc.shipping_cost + sc.return_shipping + sc.packaging + sc.shipping_insurance
        + res.goods_cost * sc.return_depreciation + res.base_service_fee
    )
    # 仅退款：货不回来，全损
    res.loss_refund_only = res.goods_cost + sc.shipping_cost + sc.packaging + sc.shipping_insurance + res.base_service_fee

    p_ok = max(0.0, 1.0 - sc.return_rate - sc.refund_only_rate)
    res.expected_contribution = (
        p_ok * res.success_contribution
        - sc.return_rate * res.loss_return
        - sc.refund_only_rate * res.loss_refund_only
    )
    res.expected_margin = res.expected_contribution / res.buyer_pay if res.buyer_pay > 0 else 0.0
    if res.expected_contribution > 0:
        res.breakeven_roi = res.buyer_pay / res.expected_contribution
    if sc.target_roi:
        res.net_at_target = res.expected_contribution - res.buyer_pay / sc.target_roi

    # ---- 提示 ----
    res.hints = _hints(sc, res)
    return res


def _hints(sc: Scenario, res: Result) -> list[str]:
    hints: list[str] = []
    for d in ([sc.cross_store] if sc.cross_store else []) + sc.shop_coupons + sc.platform_coupons:
        if d.threshold <= 0:
            continue
        gap = d.gap_to_next(res.base)
        if 0 < gap <= d.threshold * 0.5 + 1e-9:
            after = max(0.0, res.buyer_pay + gap - d.reduce)
            hints.append(
                f"{d.label}：当前活动价小计 {res.base:.2f} 元，再加 {gap:.2f} 元可多减 {d.reduce:.2f} 元"
                f"（凑单后到手价约 {after:.2f} 元）"
            )
    if res.expected_contribution <= 0:
        hints.append("单均贡献 ≤ 0：当前价格/成本/退货结构下卖一单亏一单，保本 ROI 不存在。")
    elif res.breakeven_roi is not None:
        hints.append(f"保本 ROI ≈ {res.breakeven_roi:.2f}：投流 ROI 低于这个数就是亏钱。")
    if sc.return_rate + sc.refund_only_rate > 0 and res.expected_contribution > 0:
        no_ret = res.success_contribution
        hints.append(
            f"退货/仅退款把单均贡献从 {no_ret:.2f} 元拉到 {res.expected_contribution:.2f} 元"
            f"（-{(1 - res.expected_contribution / no_ret) * 100:.1f}%）"
        )
    return hints
