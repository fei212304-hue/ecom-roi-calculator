"""命令行入口：calc（单场景）/ batch（批量 CSV）/ rules（查看规则来源）。"""
from __future__ import annotations

import argparse
import csv
import sys
import tomllib
from pathlib import Path

from .pricing import Scenario, calculate
from .report import BATCH_HEADERS, batch_row, render_batch_table, render_console, render_markdown
from .rules import load_rules


def _setup_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _read_scenario_toml(path: Path) -> dict:
    with path.open("rb") as fh:
        raw = tomllib.load(fh)
    if "product" in raw or "promotions" in raw:
        data = {}
        data.update(raw.get("product", {}))
        data.update(raw.get("promotions", {}))
        return data
    return raw


class _RulesCache:
    def __init__(self, rules_dir: str | None = None):
        self.rules_dir = rules_dir
        self._cache: dict[str, object] = {}

    def get(self, platform: str):
        if platform not in self._cache:
            self._cache[platform] = load_rules(platform, self.rules_dir)
        return self._cache[platform]


def _calc_one(data: dict, cache: _RulesCache):
    sc = Scenario.from_dict(data)
    return sc, calculate(sc, cache.get(sc.platform))


def cmd_calc(args: argparse.Namespace) -> int:
    path = Path(args.scenario)
    if not path.exists():
        print(f"找不到场景文件：{path}", file=sys.stderr)
        return 2
    try:
        sc, res = _calc_one(_read_scenario_toml(path), _RulesCache(args.rules_dir))
    except (ValueError, KeyError) as exc:
        print(f"场景配置有误：{exc}", file=sys.stderr)
        return 2
    print(render_console(res))
    if args.md:
        out = Path(args.md)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_markdown(res), encoding="utf-8")
        print(f"已写入 Markdown 报告：{out}")
    return 0


def cmd_batch(args: argparse.Namespace) -> int:
    src = Path(args.input)
    if not src.exists():
        print(f"找不到输入文件：{src}", file=sys.stderr)
        return 2
    cache = _RulesCache(args.rules_dir)
    results = []
    with src.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for i, row in enumerate(reader, start=2):
            row = {k: (v.strip() if isinstance(v, str) else v) for k, v in row.items() if k}
            try:
                _, res = _calc_one(row, cache)
            except (ValueError, KeyError) as exc:
                print(f"第 {i} 行配置有误：{exc}", file=sys.stderr)
                return 2
            results.append(res)
    print(render_batch_table(results))
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(BATCH_HEADERS)
        for res in results:
            writer.writerow(batch_row(res))
    print(f"\n已写入 {len(results)} 行结果：{out}")
    return 0


def cmd_rules(args: argparse.Namespace) -> int:
    platforms = [args.platform] if args.platform else ["taobao", "pdd"]
    for p in platforms:
        rules = load_rules(p, args.rules_dir)
        print(f"── {rules.label}（{rules.platform}）｜规则版本 {rules.updated}")
        print(f"   基础软件服务费 {rules.base_service_rate * 100:.2f}%"
              + (f"（单子订单封顶 {rules.base_service_cap:g} 元）" if rules.base_service_cap > 0 else "（无封顶）"))
        for shop_type, table in rules.commission.items():
            items = "、".join(f"{k}={v * 100:.1f}%" for k, v in table.items())
            print(f"   佣金[{shop_type}]：{items}")
        if rules.pay_later_rate:
            print(f"   先用后付费率：{rules.pay_later_rate * 100:.2f}%")
        for s in rules.sources:
            print(f"   来源：{s}")
        print()
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ecom-roi-calculator", description="电商到手价 & 保本 ROI 测算器（淘宝/天猫 · 拼多多）")
    p.add_argument("--rules-dir", default=None, help="规则目录（默认用仓库内 rules/）")
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("calc", help="测算单个商品场景（.toml）")
    c.add_argument("scenario", help="场景文件路径，如 examples/女装_天猫.toml")
    c.add_argument("--md", default=None, help="同时输出 Markdown 报告到该路径")
    c.set_defaults(func=cmd_calc)

    b = sub.add_parser("batch", help="批量测算（每个商品一行 CSV）")
    b.add_argument("input", help="输入 CSV 路径，如 examples/批量示例.csv")
    b.add_argument("-o", "--output", default="output/批量测算结果.csv", help="输出 CSV 路径")
    b.set_defaults(func=cmd_batch)

    r = sub.add_parser("rules", help="查看内置费率规则与来源")
    r.add_argument("platform", nargs="?", choices=["taobao", "pdd"], default=None)
    r.set_defaults(func=cmd_rules)
    return p


def main(argv: list[str] | None = None) -> int:
    _setup_stdout()
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
