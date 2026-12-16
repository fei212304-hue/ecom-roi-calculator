import csv
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ecom_margin import cli  # noqa: E402
from ecom_margin.pricing import Scenario, calculate, parse_discount  # noqa: E402
from ecom_margin.rules import load_rules  # noqa: E402

TAOBAO = load_rules("taobao")
PDD = load_rules("pdd")


def make(**kw):
    base = dict(name="t", platform="taobao", shop_type="tmall", category="女装", price=100.0, cost=40.0,
                packaging=1.0, shipping_cost=4.0, shipping_insurance=0.5)
    base.update(kw)
    return Scenario.from_dict(base)


class TestParseDiscount(unittest.TestCase):
    def test_full_reduction(self):
        d = parse_discount("满199减20")
        self.assertEqual((d.threshold, d.reduce, d.step), (199.0, 20.0, False))
        self.assertEqual(d.amount(199.0), 20.0)
        self.assertEqual(d.amount(198.9), 0.0)

    def test_step_reduction(self):
        d = parse_discount("每满200减30")
        self.assertTrue(d.step)
        self.assertEqual(d.amount(199.0), 0.0)
        self.assertEqual(d.amount(200.0), 30.0)
        self.assertEqual(d.amount(418.0), 60.0)

    def test_no_threshold(self):
        d = parse_discount("无门槛5元")
        self.assertEqual((d.threshold, d.reduce), (0.0, 5.0))
        self.assertEqual(d.amount(0.0), 5.0)

    def test_inline_table(self):
        d = parse_discount({"threshold": 100, "reduce": 10, "step": True})
        self.assertEqual(d.amount(250.0), 20.0)

    def test_invalid(self):
        with self.assertRaises(ValueError):
            parse_discount("打折")


class TestBuyerPrice(unittest.TestCase):
    def test_parallel_stacking(self):
        s = make(price=199.0, list_price=299.0, qty=1,
                 shop_coupons=["满199减20"], cross_store="每满200减30", platform_coupons=["满150减10"])
        r = calculate(s, TAOBAO)
        self.assertAlmostEqual(r.merchant_discount, 20.0)
        self.assertAlmostEqual(r.platform_discount, 10.0)
        self.assertAlmostEqual(r.buyer_pay, 169.0)          # 199 - 20 - 10
        self.assertAlmostEqual(r.merchant_goods_revenue, 179.0)  # 平台券不扣商家
        self.assertAlmostEqual(r.discount_ratio, 169.0 / 299.0)
        self.assertTrue(any("再加 1.00 元" in h for h in r.hints))  # 199 → 200 凑单提示

    def test_step_tier_triggered(self):
        s = make(price=218.0, list_price=299.0, cost=62.0, shop_coupons=["满199减20"],
                 cross_store="每满200减30", platform_coupons=["满150减10"])
        r = calculate(s, TAOBAO)
        self.assertAlmostEqual(r.merchant_discount, 50.0)
        self.assertAlmostEqual(r.buyer_pay, 158.0)
        self.assertAlmostEqual(r.merchant_goods_revenue, 168.0)
        self.assertAlmostEqual(r.fee_base, 168.0)
        self.assertAlmostEqual(r.base_service_fee, 168.0 * 0.006)
        self.assertAlmostEqual(r.commission_rate, 0.05)
        self.assertAlmostEqual(r.commission, 168.0 * 0.05)
        self.assertAlmostEqual(r.settlement, 168.0 - 1.008 - 8.4)
        self.assertAlmostEqual(r.success_contribution, 168.0 - 1.008 - 8.4 - 62.0 - 5.5)

    def test_qty_multiplies_base(self):
        s = make(price=100.0, qty=2, shop_coupons=["满200减30"])
        r = calculate(s, TAOBAO)
        self.assertAlmostEqual(r.base, 200.0)
        self.assertAlmostEqual(r.buyer_pay, 170.0)

    def test_buyer_shipping_added_to_pay(self):
        s = make(price=100.0, buyer_shipping=8.0)
        r = calculate(s, TAOBAO)
        self.assertAlmostEqual(r.buyer_pay, 108.0)
        self.assertAlmostEqual(r.fee_base, 108.0)  # 确收成交金额含运费

    def test_discount_never_exceeds_base(self):
        s = make(price=50.0, shop_coupons=["满10减30", "满10减30"])
        r = calculate(s, TAOBAO)
        self.assertAlmostEqual(r.merchant_discount, 50.0)
        self.assertAlmostEqual(r.buyer_pay, 0.0)
        self.assertAlmostEqual(r.merchant_goods_revenue, 0.0)


class TestFees(unittest.TestCase):
    def test_taobao_marketplace_no_commission(self):
        s = make(shop_type="taobao", price=100.0, category="女装")
        r = calculate(s, TAOBAO)
        self.assertEqual(r.commission_rate, 0.0)
        self.assertAlmostEqual(r.base_service_fee, 0.6)
        self.assertAlmostEqual(r.settlement, 99.4)

    def test_commission_fallback_default(self):
        s = make(category="冷门类目", price=100.0)
        r = calculate(s, TAOBAO)
        self.assertEqual(r.commission_rate, 0.05)

    def test_category_rate_override(self):
        s = make(price=100.0, category_rate=0.03)
        r = calculate(s, TAOBAO)
        self.assertAlmostEqual(r.commission, 3.0)

    def test_base_service_fee_cap(self):
        s = make(price=20000.0, cost=10000.0)
        r = calculate(s, TAOBAO)
        self.assertAlmostEqual(r.base_service_fee, 60.0)
        self.assertAlmostEqual(r.commission, 1000.0)

    def test_platform_coupon_keeps_merchant_revenue(self):
        s = make(price=100.0, platform_coupons=["无门槛5"])
        r = calculate(s, TAOBAO)
        self.assertAlmostEqual(r.buyer_pay, 95.0)
        self.assertAlmostEqual(r.merchant_goods_revenue, 100.0)
        self.assertAlmostEqual(r.fee_base, 100.0)
        self.assertAlmostEqual(r.base_service_fee, 0.6)

    def test_pdd_fee_base_includes_platform_coupon(self):
        s = make(platform="pdd", shop_type="pdd", category="家居日用", price=29.9, list_price=39.9,
                 cost=12.0, packaging=0.5, shipping_cost=3.2, shipping_insurance=0.3,
                 platform_coupons=["无门槛3"], pay_later=True)
        r = calculate(s, PDD)
        self.assertAlmostEqual(r.buyer_pay, 26.9)
        self.assertAlmostEqual(r.fee_base, 29.9)
        self.assertAlmostEqual(r.base_service_fee, 29.9 * 0.006)
        self.assertAlmostEqual(r.pay_later_fee, 29.9 * 0.01)
        self.assertAlmostEqual(r.commission, 0.0)
        self.assertAlmostEqual(r.settlement, 29.9 - 0.1794 - 0.299)


class TestRoi(unittest.TestCase):
    def test_expected_contribution_exact(self):
        s = make(shop_type="taobao", price=100.0, cost=40.0, packaging=1.0, shipping_cost=4.0,
                 shipping_insurance=0.5, return_rate=0.10, refund_only_rate=0.05,
                 return_shipping=4.0, return_depreciation=0.2, target_roi=3.0)
        r = calculate(s, TAOBAO)
        # success = (100-0.6) - 40 - 5.5 = 53.9
        self.assertAlmostEqual(r.success_contribution, 53.9)
        # loss_return = 4 + 4 + 1 + 0.5 + 40*0.2 + 0.6 = 18.1
        self.assertAlmostEqual(r.loss_return, 18.1)
        # loss_refund_only = 40 + 4 + 1 + 0.5 + 0.6 = 46.1
        self.assertAlmostEqual(r.loss_refund_only, 46.1)
        self.assertAlmostEqual(r.expected_contribution, 0.85 * 53.9 - 0.10 * 18.1 - 0.05 * 46.1)
        self.assertAlmostEqual(r.breakeven_roi, 100.0 / 41.7, places=6)
        self.assertAlmostEqual(r.net_at_target, 41.7 - 100.0 / 3.0)

    def test_negative_contribution_has_no_breakeven(self):
        s = make(shop_type="taobao", price=20.0, cost=30.0)
        r = calculate(s, TAOBAO)
        self.assertLess(r.expected_contribution, 0)
        self.assertIsNone(r.breakeven_roi)
        self.assertIsNone(r.net_at_target)
        self.assertTrue(any("保本 ROI 不存在" in h for h in r.hints))

    def test_higher_return_rate_lowers_contribution(self):
        a = calculate(make(shop_type="taobao", price=100.0, return_rate=0.0), TAOBAO)
        b = calculate(make(shop_type="taobao", price=100.0, return_rate=0.3), TAOBAO)
        self.assertGreater(a.expected_contribution, b.expected_contribution)


class TestCliAndCliErrors(unittest.TestCase):
    def test_batch_example_csv(self):
        out = Path(tempfile.gettempdir()) / "ecom_margin_test_out.csv"
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli.main(["batch", str(ROOT / "examples" / "批量示例.csv"), "-o", str(out)])
        self.assertEqual(code, 0)
        with out.open("r", encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.reader(fh))
        self.assertEqual(len(rows), 5)  # 表头 + 4 个商品
        self.assertEqual(rows[0][0], "商品")
        self.assertEqual(rows[3][0], "厨房置物架-拼多多")
        self.assertEqual(rows[3][1], "拼多多")
        # 天猫 199 那行：到手价 169.00，保本 ROI 约 2.26
        self.assertEqual(rows[1][4], "169.00")
        self.assertEqual(rows[1][11], "2.26")

    def test_invalid_platform(self):
        with self.assertRaises(ValueError):
            Scenario.from_dict({"platform": "jd", "price": 10})

    def test_invalid_return_rates(self):
        with self.assertRaises(ValueError):
            Scenario.from_dict({"platform": "pdd", "price": 10, "return_rate": 0.6, "refund_only_rate": 0.5})

    def test_missing_price(self):
        with self.assertRaises(ValueError):
            Scenario.from_dict({"platform": "pdd"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
