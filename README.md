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
1. Confirm the verdict at the top (`READY`, `READY AFTER REVIEW`, or `DO NOT USE` if any planted self-check failed).
2. Read the **Bond pricing & duration risk** table (`Clean`, `All-in`, `Mod duration`, and `Rand move (+1% yield)`).
3. Check **How far to trust each part** (`Proven` means the independent closed-form annuity formula agreed to `1e-8`).
4. Spot-check the cleared bonds listed under **Spot-check**.

## Data

- `rsabond/bonds.py` holds 11 conventional fixed-rate bonds sourced from National Treasury's *Schedule of domestic government bonds as at 31 July 2025* and cross-checked against JSE SENS notices and `rbond.co.za`. **Source note on R2030:** National Treasury's printed 31 July 2025 bond schedule shows `28/02 & 31/08` for R2030 — that printed schedule is wrong. Official JSE SENS interest payment notices (ISIN `ZAG000106998`, payments due 31 January and 31 July) confirm `31/01 & 31/07`, matching R2030's `2030-01-31` maturity, which `rsabond/bonds.py` now uses. February coupon bonds (`R213`, `R2035`, `R214`) pay on month-end February (`29 Feb` in leap years).
- `rsabond/ilb.py` holds 5 benchmark ILBs (`I2029`, `I2033`, `I2038`, `I2046`, `I2050`) with National Treasury's rebased Base CPIs (`Dec 2024 = 100`, 7 March 2025).
- `data/treasury/` holds National Treasury fixed-rate and inflation-linked auction spreadsheets (`raw/`), parsed `auctions.csv` with `quality`, `quality_reason`, and `suspect_fields`, `suspect_rows.csv`, `archive_disagreements.csv`, and `SOURCE.md`. Use `rsabond.load_auctions(fields=["clearing_yield"])` to exclude rows with suspect dates, bonds, or yields while keeping rows whose only issue is in another column (e.g. maturity or coupon).

## About

Built with AI assistance (Claude) by Sihlangu Mthembu, Economics & Politics (UCT); Fixed Income and Quantitative Methods for Investment (Milpark, NQF 8). Companion to [sa-rates-toolkit](https://github.com/sihlangu-mthembu/sa-rates-toolkit).
