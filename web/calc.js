/* ecom-roi-calculator 核心测算（浏览器 / Node 通用，零依赖）
 * 口径与 Python 版 ecom_margin/pricing.py 一致：
 *   平行优惠、商家券扣商家/平台券不扣、计费基数=货款+买家运费、期望贡献、保本 ROI。
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.EcomCalc = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const RULES = {
    taobao: {
      label: "淘宝 / 天猫",
      updated: "2026-12-16",
      baseRate: 0.006, // 基础软件服务费（含支付通道费），2024-09-01 起
      baseCap: 60,     // 单个子订单封顶 60 元（规则写的 2026-11-30 前）
      payLaterRate: 0,
      commission: {
        tmall: {
          "女装": 0.05, "男装": 0.05, "鞋包": 0.05, "内衣家居服": 0.05, "运动户外": 0.05,
          "童装童鞋": 0.05, "玩具": 0.05, "美妆": 0.04, "个人护理": 0.05,
          "3C数码": 0.02, "手机": 0.02, "家用电器": 0.02, "食品": 0.02,
          "粮油调味": 0.01, "母婴": 0.03, "保健食品": 0.03, "黄金首饰": 0.005,
          "手表": 0.02, default: 0.05,
        },
        taobao: { default: 0 },
      },
    },
    pdd: {
      label: "拼多多",
      updated: "2026-12-16",
      baseRate: 0.006, // 基础技术服务费 ×（实付 + 平台券），无封顶
      baseCap: 0,
      payLaterRate: 0.01,
      commission: { pdd: { default: 0 } },
    },
  };

  const CATEGORIES = [
    ["女装", 0.05], ["男装", 0.05], ["鞋包", 0.05], ["美妆", 0.04], ["个人护理", 0.05],
    ["3C数码", 0.02], ["家用电器", 0.02], ["食品", 0.02], ["粮油调味", 0.01],
    ["母婴", 0.03], ["玩具", 0.05], ["黄金首饰", 0.005], ["其他（按 5%）", 0.05],
  ];

  const NUM_RE = "(\\d+(?:\\.\\d+)?)";
  const PATTERNS = [
    ["step", new RegExp("^每满" + NUM_RE + "减" + NUM_RE + "$")],
    ["full", new RegExp("^满" + NUM_RE + "减" + NUM_RE + "$")],
    ["free", new RegExp("^(?:无门槛|立减)" + NUM_RE + "$")],
  ];

  function parseDiscount(text, bearer) {
    bearer = bearer || "merchant";
    const s = String(text).trim().replace(/[\s元]/g, "");
    for (const [kind, pat] of PATTERNS) {
      const m = s.match(pat);
      if (!m) continue;
      if (kind === "step") {
        const threshold = parseFloat(m[1]), reduce = parseFloat(m[2]);
        return { label: "每满" + trim(threshold) + "减" + trim(reduce), threshold, reduce, step: true, bearer };
      }
      if (kind === "full") {
        const threshold = parseFloat(m[1]), reduce = parseFloat(m[2]);
        return { label: "满" + trim(threshold) + "减" + trim(reduce), threshold, reduce, step: false, bearer };
      }
      const reduce = parseFloat(m[1]);
      return { label: "无门槛" + trim(reduce), threshold: 0, reduce, step: false, bearer };
    }
    throw new Error("看不懂优惠“" + text + "”，请写成：满199减20 / 每满200减30 / 无门槛5");
  }

  function trim(x) {
    return Number.isInteger(x) ? String(x) : String(parseFloat(x.toFixed(4)));
  }

  function splitCoupons(str) {
    if (!str) return [];
    return String(str).split(/[;；,，\n]/).map(function (x) { return x.trim(); }).filter(Boolean);
  }

  function discountAmount(d, base) {
    if (d.threshold <= 0) return d.reduce;
    if (base < d.threshold - 1e-9) return 0;
    return d.step ? Math.floor(base / d.threshold) * d.reduce : d.reduce;
  }

  function gapToNext(d, base) {
    if (d.threshold <= 0) return 0;
    if (d.step) {
      const rem = base % d.threshold;
      return Math.abs(rem) < 1e-9 && base >= d.threshold ? 0 : d.threshold - rem;
    }
    return Math.max(0, d.threshold - base);
  }

  function num(v, dflt) {
    if (v === "" || v === null || v === undefined) return dflt;
    const n = Number(v);
    return isNaN(n) ? dflt : n;
  }

  function calc(inp) {
    const platform = inp.platform === "pdd" ? "pdd" : "taobao";
    const shopType = platform === "pdd" ? "pdd" : (inp.shopType === "taobao" ? "taobao" : "tmall");
    const rules = RULES[platform];
    const price = num(inp.price, 0), qty = Math.max(1, Math.floor(num(inp.qty, 1)));
    const listPrice = num(inp.listPrice, 0) > 0 ? num(inp.listPrice, 0) : price;
    const cost = num(inp.cost, 0);
    const packaging = num(inp.packaging, 1.0);
    const shippingCost = num(inp.shippingCost, 4.0);
    const buyerShipping = num(inp.buyerShipping, 0);
    const insurance = num(inp.insurance, 0);
    const returnRate = num(inp.returnRate, 0), refundOnlyRate = num(inp.refundOnlyRate, 0);
    const returnShipping = num(inp.returnShipping, shippingCost);
    const dep = num(inp.depreciation, 0.2);
    const targetRoi = num(inp.targetRoi, 0);

    if (!(price > 0)) throw new Error("活动价必须大于 0");
    if (returnRate < 0 || refundOnlyRate < 0 || returnRate + refundOnlyRate >= 1) {
      throw new Error("退货率 + 仅退款率 必须在 0% ~ 100% 之间（且相加小于 100%）");
    }

    const base = price * qty;
    const listTotal = listPrice * qty;

    // ---- 买家端：平行优惠 ----
    const shopDiscounts = splitCoupons(inp.shopCoupons).map(function (t) { return parseDiscount(t, "merchant"); });
    const crossDiscounts = splitCoupons(inp.crossStore).map(function (t) { return parseDiscount(t, "merchant"); });
    const platformDiscounts = splitCoupons(inp.platformCoupons).map(function (t) { return parseDiscount(t, "platform"); });
    const allDiscounts = shopDiscounts.concat(crossDiscounts, platformDiscounts);

    const merchantItems = [];
    let merchantDiscount = 0;
    shopDiscounts.concat(crossDiscounts).forEach(function (d) {
      const amt = Math.min(discountAmount(d, base), base);
      if (amt > 0) { merchantItems.push({ label: d.label, amount: amt }); merchantDiscount += amt; }
    });
    merchantDiscount = Math.min(base, merchantDiscount);

    const remaining = Math.max(0, base - merchantDiscount);
    const platformItems = [];
    let platformDiscount = 0;
    platformDiscounts.forEach(function (d) {
      const amt = Math.min(discountAmount(d, base), base);
      if (amt > 0) { platformItems.push({ label: d.label, amount: amt }); platformDiscount += amt; }
    });
    platformDiscount = Math.min(remaining, platformDiscount);

    const buyerPay = Math.max(0, base - merchantDiscount - platformDiscount) + buyerShipping;
    const discountRatio = listTotal > 0 ? buyerPay / listTotal : 0;

    // ---- 商家端 ----
    const merchantRevenue = Math.max(0, base - merchantDiscount);
    const feeBase = merchantRevenue + buyerShipping;
    const rawService = feeBase * rules.baseRate;
    const baseServiceFee = rules.baseCap > 0 ? Math.min(rawService, rules.baseCap) : rawService;

    const catTable = rules.commission[shopType] || {};
    const commissionRate = (inp.category && catTable[inp.category] !== undefined)
      ? catTable[inp.category]
      : (catTable.default || 0);
    const commission = merchantRevenue * commissionRate;
    const payLaterRate = (platform === "pdd" && inp.payLater) ? rules.payLaterRate : 0;
    const payLaterFee = merchantRevenue * payLaterRate;
    const taokeFee = merchantRevenue * num(inp.taokeRate, 0);

    const feeTotal = baseServiceFee + commission + payLaterFee + taokeFee;
    const settlement = feeBase - baseServiceFee - commission - payLaterFee - taokeFee;
    const fulfillment = packaging + shippingCost + insurance;
    const goodsCost = cost * qty;

    // ---- 单均贡献与 ROI ----
    const successContribution = settlement - goodsCost - fulfillment;
    const lossReturn = shippingCost + returnShipping + packaging + insurance + goodsCost * dep + baseServiceFee;
    const lossRefundOnly = goodsCost + shippingCost + packaging + insurance + baseServiceFee;
    const pOk = Math.max(0, 1 - returnRate - refundOnlyRate);
    const expectedContribution = pOk * successContribution - returnRate * lossReturn - refundOnlyRate * lossRefundOnly;
    const expectedMargin = buyerPay > 0 ? expectedContribution / buyerPay : 0;
    const breakevenRoi = expectedContribution > 0 ? buyerPay / expectedContribution : null;
    const netAtTarget = targetRoi > 0 ? expectedContribution - buyerPay / targetRoi : null;

    // ---- 提示 ----
    const hints = [];
    allDiscounts.forEach(function (d) {
      if (d.threshold <= 0) return;
      const gap = gapToNext(d, base);
      if (gap > 0 && gap <= d.threshold * 0.5 + 1e-9) {
        const after = Math.max(0, buyerPay + gap - d.reduce);
        hints.push({
          type: "coupon",
          text: d.label + "：当前活动价小计 " + base.toFixed(2) + " 元，再加 " + gap.toFixed(2) +
            " 元可多减 " + d.reduce.toFixed(2) + " 元（凑单后到手价约 " + after.toFixed(2) + " 元）",
        });
      }
    });
    if (expectedContribution <= 0) {
      hints.push({ type: "danger", text: "按当前价格/成本/退货结构，卖一单亏一单，不存在保本 ROI。" });
    } else if (returnRate + refundOnlyRate > 0) {
      const dropPct = (1 - expectedContribution / successContribution) * 100;
      hints.push({
        type: "info",
        text: "退货/仅退款把单均贡献从 " + successContribution.toFixed(2) + " 元拉到 " +
          expectedContribution.toFixed(2) + " 元（-" + dropPct.toFixed(1) + "%）",
      });
    }

    return {
      platform, shopType, rules, category: inp.category || "",
      base, listTotal, qty, price, buyerShipping,
      merchantItems, merchantDiscount, platformItems, platformDiscount,
      buyerPay, discountRatio,
      merchantRevenue, feeBase, baseServiceRate: rules.baseRate, baseServiceFee,
      commissionRate, commission, payLaterFee, payLaterRate, taokeFee, feeTotal,
      settlement, fulfillment,
      goodsCost, successContribution, lossReturn, lossRefundOnly,
      returnRate, refundOnlyRate, expectedContribution, expectedMargin,
      breakevenRoi, netAtTarget, targetRoi,
      hints,
    };
  }

  return { RULES, CATEGORIES, parseDiscount, splitCoupons, calc, discountAmount, gapToNext };
});
