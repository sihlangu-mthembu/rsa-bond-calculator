"""Adversarial yield-bounds, matured-bond, and BPV/duration canary tests for rsa-bond-calculator."""

from __future__ import annotations

from datetime import date

import pytest

from rsabond.bonds import get_bond
from rsabond.calc import all_in_price, bpv, clean_price, modified_duration, yield_from_price


def test_invalid_ytm_and_matured_bond_yield_rejected():
    b = get_bond("R2032")
    with pytest.raises(ValueError, match="ytm"):
        all_in_price(b, date(2026, 6, 1), -2.0)
    with pytest.raises(ValueError, match="ytm"):
        all_in_price(b, date(2026, 6, 1), float("nan"))

    with pytest.raises(ValueError, match="matured"):
        yield_from_price(b, date(2035, 1, 1), 100.0)
    with pytest.raises(ValueError, match="positive"):
        yield_from_price(b, date(2026, 6, 1), 0.0)


def test_bpv_modified_duration_and_high_yield_roundtrip():
    b = get_bond("R2035")
    settle = date(2026, 11, 9)
    # Distressed high-yield 120% (> 100% old solver cap) round-trips cleanly
    px = clean_price(b, settle, 1.20)
    solved = yield_from_price(b, settle, px)
    assert solved == pytest.approx(1.20, abs=1e-6)

    d = modified_duration(b, settle, 0.10)
    v = bpv(b, settle, 0.10)
    assert 4.0 < d < 8.0
    assert v > 0.03
