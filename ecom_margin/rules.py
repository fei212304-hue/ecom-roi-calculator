"""规则加载：把 rules/*.toml 读成 RuleSet。只依赖标准库（Python >= 3.11）。"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

RULES_DIR = Path(__file__).resolve().parent.parent / "rules"


@dataclass
class RuleSet:
    platform: str
    label: str
    updated: str
    base_service_rate: float
    base_service_cap: float
    pay_later_rate: float
    commission: dict[str, dict[str, float]] = field(default_factory=dict)
    sources: list[str] = field(default_factory=list)

    def commission_rate(self, shop_type: str, category: str) -> float:
        """按 店铺类型 -> 类目 顺序查佣金；找不到时回落到该店铺类型的 default。"""
        table = self.commission.get(shop_type) or {}
        if category and category in table:
            return float(table[category])
        return float(table.get("default", 0.0))


def load_rules(platform: str, rules_dir: Path | str | None = None) -> RuleSet:
    directory = Path(rules_dir) if rules_dir else RULES_DIR
    path = directory / f"{platform}.toml"
    if not path.exists():
        raise FileNotFoundError(f"找不到规则文件：{path}（目前支持 taobao / pdd）")
    with path.open("rb") as fh:
        raw = tomllib.load(fh)
    meta = raw.get("meta", {})
    fees = raw.get("fees", {})
    extra = raw.get("extra", {})
    return RuleSet(
        platform=meta.get("platform", platform),
        label=meta.get("label", platform),
        updated=meta.get("updated", ""),
        base_service_rate=float(fees.get("base_service_rate", 0.0)),
        base_service_cap=float(fees.get("base_service_cap", 0.0) or 0.0),
        pay_later_rate=float(extra.get("pay_later_rate", 0.0) or 0.0),
        commission={k: {str(c): float(v) for c, v in tbl.items()} for k, tbl in raw.get("commission", {}).items()},
        sources=list(meta.get("sources", [])),
    )
