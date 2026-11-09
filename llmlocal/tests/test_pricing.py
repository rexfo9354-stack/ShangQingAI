"""价格计算单元测试。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.processors.pricing import (avg_discount, band_distribution, classify_bundle_products, discount_pct, if_is_promo, price_band, price_stats, promo_ratio)


def test_discount_basic():
    assert discount_pct(799, 999) == 20.0
    assert discount_pct(999, None) is None
    assert discount_pct(999, 999) == 0.0
    assert discount_pct(1100, 999) == 0.0


def test_promo_flag():
    assert if_is_promo(799, 999) is True
    assert if_is_promo(999, None) is False
    assert if_is_promo(988, 999) is True  # ~1.1%
    assert if_is_promo(998, 999) is False  # <1%


def test_price_band():
    assert price_band(49) == "<50"
    assert price_band(299) == "200-499"
    assert price_band(759) == "500-999"
    assert price_band(1299) == "1000-1999"
    assert price_band(4599) == "4000-5999"
    assert price_band(99999) == "6000+"


def test_band_distribution():
    d = band_distribution([49, 299, 999, 1299, 4599, 0])
    assert d["<50"] == 1 and d["200-499"] == 1 and d["500-999"] == 1
    assert d["1000-1999"] == 1 and d["4000-5999"] == 1 and d["unknown"] == 1


def test_price_stats():
    s = price_stats([10, 20, 30, 40, 50])
    assert s["min"] == 10 and s["max"] == 50 and s["mean"] == 30 and s["median"] == 30


def test_classify_bundle_products():
    class F:
        def __init__(self, price):
            self.price = price
    tiers = classify_bundle_products([F(299), F(459), F(799), F(1299), F(5999)])
    assert tiers == {"entry": 2, "main": 1, "premium": 2, "unknown": 0}