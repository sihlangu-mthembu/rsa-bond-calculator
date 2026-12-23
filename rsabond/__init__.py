"""RSA government bond calculator: coupon schedules, accrued interest, JSE pricing, ILBs and duration."""

from .auctions import AuctionDataset, load_auctions
from .bonds import BONDS, Bond, get_bond
from .calc import (
    accrued_interest,
    all_in_price,
    bpv,
    clean_price,
    convexity,
    coupon_dates,
    is_ex_coupon,
    modified_duration,
    rand_move_1pct,
    schedule,
    yield_from_price,
)
from .ilb import (
    IL_BONDS,
    INDEX_SOURCE,
    ILBond,
    ILBPrice,
    get_ilb,
    ilb_price,
    ilb_yield_from_price,
    index_ratio,
    reference_cpi,
)
from .review import build_pricing_review

__all__ = [
    "AuctionDataset",
    "BONDS",
    "Bond",
    "IL_BONDS",
    "ILBPrice",
    "ILBond",
    "INDEX_SOURCE",
    "accrued_interest",
    "all_in_price",
    "bpv",
    "build_pricing_review",
    "clean_price",
    "convexity",
    "coupon_dates",
    "get_bond",
    "get_ilb",
    "ilb_price",
    "ilb_yield_from_price",
    "index_ratio",
    "is_ex_coupon",
    "load_auctions",
    "modified_duration",
    "rand_move_1pct",
    "reference_cpi",
    "schedule",
    "yield_from_price",
]
__version__ = "0.2.0"
