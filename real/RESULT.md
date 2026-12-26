# Real South African National Treasury auction evaluation (2010–2026) — results

- **Plan:** [`real/PLAN.md`](PLAN.md) (committed at `a21fc7c` before changing code or scoring the held-back split)
- **Baseline commit:** `e4eb0f6`
- **Frozen code commit:** `e969997`
- **Data:** Official South African National Treasury primary auction clearing yields (`data/treasury/auctions.csv`, 4,767 total rows, 196 excluded with suspect `auction_date`, `bond`, or `clearing_yield`):
  - Building split (2010–2022): **1,034** SAGB rows (8 bonds) + **1,120** ILB rows (5 ILBs) = **2,154** real auctions
  - Held-back split (2023–2026, scored once after code freeze): **397** SAGB rows (9 bonds) + **304** ILB rows (5 ILBs) = **701** real auctions
- **Reproduce command:** `python -u scripts/real_eval.py held`

## Scorecard (5 / 5 marks passed on frozen commit `e969997`)

| Mark | Pre-registered target (`real/PLAN.md`) | Held-back 2023–2026 result (`e969997`) | Result |
| --- | --- | --- | --- |
| **1. Exact JSE pricing, round-trip & analytical duration** | Across 100% of 2023–2026 SAGB & ILB auctions: `\|all_in - indep\| <= 1e-10`, SAGB & ILB round-trip `<= 1e-11`, `\|md_bump - md_analytical\| <= 1e-4` | **397 SAGB + 304 ILB rows**: `max_indep_err = 2.84e-13`, `max_sagb_rt_err = 2.02e-14`, `max_ilb_rt_err = 1.07e-14`, `max_dur_err = 5.70e-06` | **PASS** |
| **2. Strict `load_auctions(fields=...)` validation** | Rejects invalid/misspelled fields (`"yield"`, `"clearing_yeild"`, `"date"`) with `ValueError`; `0` suspect-yield leaks | **`bad_rejected = 3/3`**, **`suspect_yield_leaks = 0`** | **PASS** |
| **3. Batch pricing, risk & yield-solve speedup** | `>= 10.0×` faster than `e4eb0f6` across all 2023–2026 SAGB rows with `<= 1e-11` max price/yield diff | **`16,806.49ms -> 156.99ms` cold (`107.06× faster`)** (`80.39ms` warm); **`max_px_diff = 5.68e-14`**, **`max_y_diff = 4.78e-14`** (`max_risk_diff = 1.89e-07`) | **PASS** |
| **4. Review-page hardening & earned `Proven`** | Empty `positions=[]` -> `DO NOT USE`; matured bond -> `READY AFTER REVIEW` (no `IndexError`); live batch -> `READY`, `5/5` canaries, `Proven` earned on both price and duration | `empty = DO NOT USE`, `matured = READY AFTER REVIEW`, `live = READY`, **`canaries = 5/5`**, `price_trust = Proven`, `dur_trust = Proven` | **PASS** |
| **5. Zero regressions & CI hygiene** | All 60 existing tests pass unmodified (incl. 27 published JSE/`rbond.co.za` prices & `reviewpage.py` hash `34dc87fc...`), plus new tests; `ruff = 0` | **66/66 tests passed** (60 existing unmodified + 6 new), **`ruff check . = 0`** | **PASS** |

## What drove the 107.06× speedup and silent-bug fixes

1. **Why `e4eb0f6` took 16.81s for 397 bonds (`42.3ms` per bond):** `yield_from_price()` previously ran ~90-step naive bisection calling `clean_price()` twice per iteration, rebuilding `schedule()`, `coupon_dates()`, `previous_coupon_date()`, and `accrued_interest()` ~180 times per yield solve. Precomputing calendar inputs once per `(bond, settle)` via `@lru_cache(maxsize=4096)` plus exact closed-form final-period inversion and safeguarded Newton-Raphson with analytical JSE `dP/dy` cut cold-cache runtime to **`156.99ms` (`0.395ms` per bond)** while matching baseline prices and yields to **`5.68e-14`**.
2. **Why `load_auctions(fields=["yield"])` was dangerous:** `suspect_fields` stores `"clearing_yield"`, not `"yield"`. Previously any unrecognized field name silently bypassed suspect-yield filtering, letting 45 corrupt yield rows leak through (`151` excluded instead of `196`). `load_auctions()` now validates every requested field against the CSV schema and fails loudly with `ValueError`.
3. **Reference: building split (2010–2022, 1,034 SAGB + 1,120 ILB rows):** `max_indep_err = 2.70e-13`, `max_sagb_rt_err = 4.65e-14`, `max_ilb_rt_err = 4.73e-14`, `max_dur_err = 8.83e-06`, batch speed `270.34ms`, `bad_rejected = 3/3`, `suspect_yield_leaks = 0`.
