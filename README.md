# rsa-bond-calculator

![tests](https://github.com/sihlangu-mthembu/rsa-bond-calculator/actions/workflows/tests.yml/badge.svg)

A Python command-line tool and library for South African government bonds: **JSE/BESA coupon schedules, accrued interest, clean and all-in prices, yields, modified duration / 1% Rand move, inflation-linked bonds (ILBs), and National Treasury auction data**.

It exists because getting static terms and market conventions right matters. Wrong coupon dates, broken-period rules, or unflagged Treasury auction typos flow straight into settlement amounts and risk numbers.

## Quick start

```bash
pip install -e ".[dev]"
rsabond list                                                             # fixed-rate + ILB schedules
rsabond schedule R2032 --settle 2026-11-09                               # remaining cash flows per R100
rsabond price R2032 --settle 2026-11-09 --ytm 8.90 --nominal 1000000     # price, duration & +1% Rand move
rsabond yield R2035 --settle 2026-11-09 --price 95.08456                 # yield from clean price
rsabond ilb I2050 --settle 2026-11-16 --ytm 4.50 --ref-cpi 106.30        # inflation-linked bond price
rsabond review R2032:8.90 R2035:9.75 --settle 2026-11-09 --out-dir out   # analyst review.md + review.json
pytest -q
```

Example (`rsabond price`):

```
R2032 settling 2026-11-09 at 8.900% (nominal R1,000,000)
  Ex-coupon:          no
  Accrued interest:   0.90411
  Clean price:        97.25136
  All-in price:       98.15547
  Modified duration:  4.2167 years
  DV01 (1bp move):    R413.89
  +1% yield move:     R-41,389.03
```

## Decision value (modified duration & Rand move)

- **Who uses it:** Fixed-income portfolio managers and LDI analysts.
- **Decision:** Sizing duration exposure and calculating hedge ratios (how much Rand value moves for a 1bp or +1% yield shift on each bond line).

## Conventions (JSE / BESA Bond Pricing Formula)

| Item | Convention used |
| --- | --- |
| Day count (accrued) | Actual/365 |
| Coupons | Semi-annual, half the annual rate on each printed coupon date |
| Books closed (ex-coupon) | 10 calendar days before each payment; settling inside that window is ex-coupon, accrued interest is negative, and the buyer does not receive the next coupon |
| Discounting (> 1 period) | Semi-annual compounding with exact broken-period fraction `f = (NCD - settle) / (NCD - LCD)` and integer periods `n` thereafter (matches published JSE / `rbond.co.za` prices to 5 decimal places) |
| Final coupon period | JSE simple money-market discounting: `CF / (1 + ytm * (NCD - settle) / 365)` |
| Inflation-linked bonds | Standard JSE real-yield bond price scaled by unrounded `Index Ratio = RefCPI / BaseCPI`; `RefCPI` linearly interpolates **Statistics South Africa Headline CPI (P0141, Dec 2024 = 100)** with 3–4 month lag; Base CPIs from **National Treasury Media Statement (7 March 2025)** |

## How to check this output

Run `rsabond review R2032:8.90 R2035:9.75 --settle 2026-11-09 --out-dir rev` to produce `review.md` and `review.json`:
1. Confirm the verdict at the top (`READY`, `READY AFTER REVIEW`, or `DO NOT USE` if empty or any planted self-check failed).
2. Read the **Bond pricing & duration risk** table (`Clean`, `All-in`, `Mod duration`, and `Rand move (+1% yield)`).
3. Check **How far to trust each part** (`Proven` on pricing means the independent closed-form annuity agreed to `1e-8`; `Proven` on duration means the +/-1bp bump agreed with exact analytical `-dP/dy / P` to `1e-4`).
4. Spot-check the cleared bonds listed under **Spot-check**.

## Additional fixed-income helpers & real-auction evaluation (2010–2026)

- **Analytical risk & settlement helpers:** `macaulay_duration()`, `analytical_modified_duration()`, `price_change_summary()` (exact JSE revaluation vs duration-only vs duration+convexity), `breakeven_inflation()` (exact semi-annual Fisher vs simple nominal-ILB spread), and `sa_settlement_date()` (JSE T+3, skipping weekends and South African public holidays: Easter, Sundays moved to Monday, and days the President declared up to 4 November 2026; they match the public `holidays` library for every year from 2005 to 2030. Until 26 December 2026 it left out Easter and declared days, so a trade on 1 April 2026 settled on Family Day instead of 8 April).
- **Strict auction filtering:** `load_auctions(fields=["clearing_yield"])` now validates requested field names against the CSV schema and raises `ValueError` on typos or wrong aliases (e.g. `"yield"`) rather than silently letting suspect rows leak through.
- **Pre-registered real-data evaluation (`real/PLAN.md` -> `real/RESULT.md`, frozen at `e969997`, 5/5 marks):** Across all **701** unseen 2023–2026 SA National Treasury auctions (`397` SAGBs + `304` ILBs), pricing matched the independent closed-form annuity to `2.84e-13`, SAGB/ILB yield round-trips matched to `2.02e-14`, analytical vs bump duration matched to `5.70e-06`, and cached schedule inputs + safeguarded Newton-Raphson sped up batch pricing/risk/yield solving **107.06×** (`16,806.49ms -> 156.99ms` cold) with `5.68e-14` max price difference vs `e4eb0f6`.

## Data

- `rsabond/bonds.py` holds 11 conventional fixed-rate bonds sourced from National Treasury's *Schedule of domestic government bonds as at 31 July 2025* and cross-checked against JSE SENS notices and `rbond.co.za`. **Source note on R2030:** National Treasury's printed 31 July 2025 bond schedule shows `28/02 & 31/08` for R2030 — that printed schedule is wrong. Official JSE SENS interest payment notices (ISIN `ZAG000106998`, payments due 31 January and 31 July) confirm `31/01 & 31/07`, matching R2030's `2030-01-31` maturity, which `rsabond/bonds.py` now uses. February coupon bonds (`R213`, `R2035`, `R214`) pay on month-end February (`29 Feb` in leap years).
- `rsabond/ilb.py` holds 5 benchmark ILBs (`I2029`, `I2033`, `I2038`, `I2046`, `I2050`) with National Treasury's rebased Base CPIs (`Dec 2024 = 100`, 7 March 2025).
- `data/treasury/` holds National Treasury fixed-rate and inflation-linked auction spreadsheets (`raw/`), parsed `auctions.csv` with `quality`, `quality_reason`, and `suspect_fields`, `suspect_rows.csv`, `archive_disagreements.csv`, and `SOURCE.md`. Use `rsabond.load_auctions(fields=["clearing_yield"])` to exclude rows with suspect dates, bonds, or yields while keeping rows whose only issue is in another column (e.g. maturity or coupon).

## About

Built with AI assistance (Claude) by Sihlangu Mthembu, Economics & Politics (UCT); Fixed Income and Quantitative Methods for Investment (Milpark, NQF 8). Companion to [sa-rates-toolkit](https://github.com/sihlangu-mthembu/sa-rates-toolkit).
