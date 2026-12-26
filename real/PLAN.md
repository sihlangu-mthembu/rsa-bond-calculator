# Does rsa-bond-calculator hold up across 16 years of real South African National Treasury auctions (2010–2026), analytical risk cross-checks, strict suspect-row filtering, and batch pricing speed? The plan, written before anything was run

Date: 26 December 2026.

## 1. Real public data (Official South African National Treasury bond auctions, 2010–2026)

**Data.** `data/treasury/auctions.csv` (4,767 real weekly National Treasury primary auction rows parsed from 32 official `.xls`/`.xlsx` workbooks, covering conventional fixed-rate SAGBs in `BONDS` and inflation-linked bonds in `IL_BONDS`), plus the 27 third-party JSE / `rbond.co.za` published reference prices already verified in `tests/test_stage2_proofs.py`:
- *Building split:* Treasury auction dates **2010–2022** — used to verify analytical derivatives, Newton-Raphson yield solver, caching, strict `load_auctions(fields=...)`, and review-page guards.
- *Held-back split (not scored until the code is frozen and committed):* Treasury auction dates **2023–2026**.

## 2. Faults & gaps diagnosed at baseline commit `e4eb0f6`

1. **Silent suspect-row filter bypass in `rsabond/auctions.py`:** `load_auctions(fields=[...])` never validates field names against the CSV schema. Passing `fields=["yield"]` (or any typo like `"clearing_yeild"`) silently fails to match `"clearing_yield"` in `suspect_fields` and lets all **45 suspect-yield rows** leak straight into the returned dataset (`151` excluded instead of `196`).
2. **Severe redundant schedule rebuilding & slow bisection in `rsabond/calc.py`:** `yield_from_price()` runs ~90-step naive bisection calling `clean_price()` twice per step, rebuilding `schedule()`, `coupon_dates()`, `previous_coupon_date()`, and `accrued_interest()` ~180 times per single yield solve. `modified_duration`, `convexity`, `bpv`, and `rand_move_1pct` similarly rebuild the coupon schedule repeatedly on every call.
3. **Hardcoded `Proven` trust label for duration & crash on matured/empty positions in `rsabond/review.py`:**
   - `TrustSection("Modified duration, BPV, and Rand +1% yield move", label="Proven", ...)` hardcodes `"Proven"` without an independent analytical `-dP/dy / P` cross-check against the +/-1bp finite-difference bump.
   - `run_canaries()` crashes with `IndexError` when `settle >= bond.maturity` (`coupon_dates()` is empty), and `build_pricing_review([], settle)` returns `READY` with 0 bonds checked.
4. **Missing daily South African fixed-income helpers:** No analytical `macaulay_duration()`, `analytical_modified_duration()`, `breakeven_inflation()` (Fisher vs simple nominal-vs-ILB spread), `price_change_summary()` (full revaluation vs duration vs duration+convexity), or `sa_settlement_date()` (JSE T+3 skipping weekends and fixed SA statutory holidays).

## 3. Marks (held-back 2023–2026 real SA Treasury auctions, scored once after code freeze)

1. **100% exact JSE pricing, yield round-trip & independent analytical duration cross-check on 2023–2026 auctions:** Across every unseen 2023–2026 usable auction row (`fields=["clearing_yield"]`) for all shipped `BONDS` and `IL_BONDS`:
   - `|all_in_price - _independent_jse_price| <= 1e-10` on **100%** of SAGB rows;
   - `|yield_from_price(clean_price(y)) - y| <= 1e-11` on **100%** of SAGB rows and `ilb_yield_from_price` `<= 1e-11` on **100%** of ILB rows;
   - `|modified_duration (1bp bump) - analytical_modified_duration| <= 1e-4` on **100%** of SAGB rows.
2. **Zero silent suspect-row filter bypass (`load_auctions`):** Passing unknown or misspelled field names (`"yield"`, `"clearing_yeild"`, `"date"`) raises `ValueError` on **100%** of invalid calls; `load_auctions(fields=["clearing_yield"])` leaves out **0** leaking suspect-yield rows.
3. **Batch pricing, risk & yield-solve speedup (`>= 10.0×` faster than `e4eb0f6`):** Computing `(all_in_price, clean_price, accrued_interest, modified_duration, convexity, bpv, yield_from_price)` across all unseen 2023–2026 SAGB auction rows runs **`>= 10.0×` faster** than baseline `e4eb0f6` with **`<= 1e-11`** max numerical difference on prices and yields.
4. **Review-page edge-case hardening & earned `Proven`:** Empty `positions=[]` returns `DO NOT USE`; matured bond (`settle >= maturity`) raises no `IndexError`, adds a `High` review item, and returns `READY AFTER REVIEW`; a real 2023–2026 auction batch returns `READY`, `5/5` canaries caught, and `Proven` earned by both closed-form price and analytical duration cross-checks.
5. **Zero regressions & CI hygiene:** All **60** existing tests pass unmodified (including 27 published JSE/`rbond.co.za` prices and approved `reviewpage.py` sha256 `34dc87fc...`), plus new tests, and **`ruff check .` = 0 errors**.

## 4. Canaries (must fail if broken)

- `load_auctions(fields=["yield"])` and `load_auctions(fields=["clearing_yeild"])` MUST raise `ValueError`.
- `build_pricing_review([], date(2026, 11, 9)).verdict` MUST be `"DO NOT USE"`.
- `build_pricing_review([("R2030", 0.09, 1e6)], date(2030, 1, 31))` (matured) MUST NOT raise `IndexError` and MUST NOT return plain `"READY"`.
- `analytical_modified_duration(b, settle, y)` MUST agree with 1bp finite-difference `modified_duration` within `1e-4` (including ex-coupon and final-period settlements).
- `breakeven_inflation(0.10, 0.045)` MUST match exact Fisher semi-annual `2 * ((1.05 / 1.0225) - 1)` to `1e-12`.

## 5. What this plan will not test

- Live HTTP scraping from `investor.treasury.gov.za` or `rbond.co.za` (all raw Treasury files are already committed in `data/treasury/raw/` and are not modified).
- Movable South African public holidays (Good Friday / Family Day) in `sa_settlement_date()` (explicitly documented as fixed statutory holidays only).
