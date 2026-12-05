"""Configurable sampling of (tier, taxonomy item) picks: uniform, stratified (quota or iid), custom.

These weights are EXPERIMENTAL design choices, not epidemiological prevalence. High-consequence
cases are deliberately over-represented relative to real-world frequency.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from pathlib import Path

import yaml

from src.config import SamplingConfig
from src.dataset.schemas import Tier
from src.dataset.taxonomy import Taxonomy, TaxonomyItem
from src.utils import REPO_ROOT


@dataclass(frozen=True)
class Pick:
    tier: Tier
    item: TaxonomyItem


def largest_remainder(weights: dict[str, float], n: int) -> dict[str, int]:
    """Allocate ``n`` slots proportionally; remainder ties go to the rarer (later) key."""
    tot = sum(weights.values()) or 1.0
    raw = {k: n * w / tot for k, w in weights.items()}
    counts = {k: int(v) for k, v in raw.items()}
    order = sorted(weights, key=lambda k: (-(raw[k] - counts[k]), -list(weights).index(k)))
    for k in order[: n - sum(counts.values())]:
        counts[k] += 1
    return counts


class Sampler:
    """Draws taxonomy picks according to a :class:`SamplingConfig`."""

    def __init__(self, taxonomy: Taxonomy, cfg: SamplingConfig):
        self.tax = taxonomy
        self.cfg = cfg
        self.custom = self._load_custom() if cfg.strategy == "custom" else None

    def _load_custom(self) -> dict[str, dict[str, float]]:
        p = Path(self.cfg.custom_distribution_file)  # type: ignore[arg-type]
        if not p.is_absolute():
            p = REPO_ROOT / p
        raw = yaml.safe_load(p.read_text()) or {}
        items = {k: float(v) for k, v in (raw.get("items") or {}).items()}
        cats = {k: float(v) for k, v in (raw.get("categories") or {}).items()}
        for k in items:
            self.tax.get(k)
        bad = [c for c in cats if c not in self.tax.categories]
        if bad:
            raise ValueError(f"custom distribution references unknown categories {bad}")
        if not items and not cats:
            raise ValueError(f"custom distribution {p} is empty")
        return {"items": items, "categories": cats}

    # -- helpers -----------------------------------------------------------------
    def _tier_for_item(self, item: TaxonomyItem, rng: random.Random) -> Tier:
        tiers = list(item.tiers)
        w = [self.cfg.tier_weights[t.value] for t in tiers]
        return rng.choices(tiers, weights=w if sum(w) > 0 else None)[0]

    def _item_in_tier(self, tier: Tier, rng: random.Random, exclude: set[str]) -> TaxonomyItem:
        pool = [i for i in self.tax.in_tier(tier) if i.id not in exclude] or self.tax.in_tier(tier)
        cats = sorted({i.category for i in pool})
        cw = self.cfg.category_weights or {}
        cat = rng.choices(cats, weights=[cw.get(c, 1.0) for c in cats])[0]
        return rng.choice([i for i in pool if i.category == cat])

    def draw_one(self, rng: random.Random, tier: Tier | None = None, exclude: set[str] | None = None) -> Pick:
        exclude = exclude or set()
        s = self.cfg.strategy
        if s == "uniform":
            cats = self.tax.categories
            cat = rng.choice(cats)
            pool = [i for i in self.tax.items if i.category == cat and i.id not in exclude] or [
                i for i in self.tax.items if i.id not in exclude]
            item = rng.choice(pool)
            return Pick(rng.choice(list(item.tiers)), item)
        if s == "custom":
            assert self.custom is not None
            weights: dict[str, float] = {}
            for i in self.tax.items:
                w = self.custom["items"].get(i.id, 0.0)
                cat_items = [x for x in self.tax.items if x.category == i.category]
                w += self.custom["categories"].get(i.category, 0.0) / len(cat_items)
                if w > 0 and i.id not in exclude:
                    weights[i.id] = w
            if not weights:
                weights = {i.id: 1.0 for i in self.tax.items if i.id not in exclude}
            iid = rng.choices(list(weights), weights=list(weights.values()))[0]
            item = self.tax.get(iid)
            return Pick(self._tier_for_item(item, rng), item)
        # stratified
        if tier is None:
            tw = self.cfg.tier_weights
            tier = Tier(rng.choices(list(tw), weights=list(tw.values()))[0])
        return Pick(tier, self._item_in_tier(tier, rng, exclude))

    def primary_picks(self, n: int, rng: random.Random) -> list[Pick]:
        """Draw ``n`` primary picks, enforcing quota allocation and the minimum rare fraction."""
        if self.cfg.strategy == "stratified" and self.cfg.allocation == "quota":
            counts = largest_remainder(self.cfg.tier_weights, n)
            picks = [self.draw_one(rng, tier=Tier(t)) for t, c in counts.items() for _ in range(c)]
            rng.shuffle(picks)
        else:
            picks = [self.draw_one(rng) for _ in range(n)]
        need = int(round(self.cfg.min_rare_fraction * n))
        have = sum(p.tier == Tier.rare_high_consequence for p in picks)
        for idx in range(len(picks)):
            if have >= need:
                break
            if picks[idx].tier == Tier.common:
                picks[idx] = Pick(Tier.rare_high_consequence, self._item_in_tier(Tier.rare_high_consequence, rng, set()))
                have += 1
        return picks
