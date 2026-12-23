# South African National Treasury Bond Auction Data

Source: National Treasury, Republic of South Africa

No reuse terms were shown on the page when downloaded.

## Source pages

- https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/
- https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Fixed-rate%20bonds/
- https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Inflation-linked%20bonds/

## Summary

- Files collected: 32
- Auctions parsed: 4767 (`ok`: 4392, `suspect`: 375)
- Years covered: 2010 to 2026 (17 calendar years)
- Latest auction: 2026-09-29 (85 days old as of 2026-12-23)

## Quality check summary

Original values from Treasury spreadsheets are kept untouched (never silently corrected), except for clear unit conversions where amounts were entered in R millions instead of ZAR (recorded below). Suspect rows are listed with source cells in `suspect_rows.csv` and left out of calculations by default.

| Quality flag | Rows flagged |
|---|---:|
| `allotted_above_bid` | 61 |
| `amount_unit_suspect` | 23 |
| `archive_disagreement` | 35 |
| `bad_bid_range` | 24 |
| `bond_name_suspect` | 44 |
| `coupon_mismatch` | 60 |
| `date_outside_fy` | 66 |
| `date_sheet_month_mismatch` | 67 |
| `duplicate_in_file` | 43 |
| `maturity_mismatch` | 97 |
| `yield_jump` | 6 |
| `yield_outside_bids` | 31 |

## Recorded unit conversions (R millions -> ZAR: 12 row(s))

| Auction date | Bond | Source file | Sheet | Col | Offered (ZAR) | Bid (ZAR) | Allotted (ZAR) |
|---|---|---|---|---|---:|---:|---:|
| 2019-03-01 | I2029 | `Inflation-Linked bond auctions - 2018-19.xls` | March | B | 650000000 | 295000000 | 170000000 |
| 2019-03-01 | I2038 | `Inflation-Linked bond auctions - 2018-19.xls` | March | C |  | 540000000 | 250000000 |
| 2019-03-01 | I2050 | `Inflation-Linked bond auctions - 2018-19.xls` | March | D |  | 455000000 | 230000000 |
| 2019-03-08 | I2025 | `Inflation-Linked bond auctions - 2018-19.xls` | March | E | 650000000 | 750000000 | 350000000 |
| 2019-03-08 | I2038 | `Inflation-Linked bond auctions - 2018-19.xls` | March | F |  | 340000000 | 120000000 |
| 2019-03-08 | I2046 | `Inflation-Linked bond auctions - 2018-19.xls` | March | G |  | 495000000 | 180000000 |
| 2019-03-15 | I2025 | `Inflation-Linked bond auctions - 2018-19.xls` | March | H | 650000000 | 765000000 | 195000000 |
| 2019-03-15 | I2038 | `Inflation-Linked bond auctions - 2018-19.xls` | March | I |  | 545000000 | 145000000 |
| 2019-03-15 | I2046 | `Inflation-Linked bond auctions - 2018-19.xls` | March | J |  | 965000000 | 310000000 |
| 2019-03-22 | I2025 | `Inflation-Linked bond auctions - 2018-19.xls` | March | K | 650000000 | 480000000 | 365000000 |
| 2019-03-22 | I2038 | `Inflation-Linked bond auctions - 2018-19.xls` | March | L |  | 235000000 | 235000000 |
| 2019-03-22 | I2050 | `Inflation-Linked bond auctions - 2018-19.xls` | March | M |  | 195000000 | 150000000 |

## Disagreements between 2010-13 archive and single-year files (35 field(s))

Full table in `archive_disagreements.csv`. The single-year file row is kept in `auctions.csv` and marked `suspect`.

| Auction date | Bond | Field | Single-year value | 2010-13 archive value | Single-year file |
|---|---|---|---|---|---|
| 2012-03-30 | R210 | amount_allotted | 1420000000 | 190000000 | `Inflation-linked  bond auctions - 2012-13.xls` |
| 2012-03-30 | R212 | amount_allotted | 520000000 | 210000000 | `Inflation-linked  bond auctions - 2012-13.xls` |
| 2012-04-10 | R208 | coupon | 6.75 | 7 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2012-04-13 | R211 | clearing_yield | 6.3 | 0.63 | `Inflation-linked  bond auctions - 2012-13.xls` |
| 2012-05-02 | R208 | coupon | 6.75 | 7 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2012-05-11 | R212 | amount_allotted | 25000000 | 40000000 | `Inflation-linked  bond auctions - 2012-13.xls` |
| 2012-05-11 | R212 | clearing_yield | 0.64 | 1.9 | `Inflation-linked  bond auctions - 2012-13.xls` |
| 2012-08-21 | R2023 | amount_bid | 5686000000 | 5685000000 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2012-08-21 | R2048 | amount_bid | 3180000000 | 1585000000 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2012-08-21 | R2048 | clearing_yield | 9.5 | 8.4 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2012-09-11 | R2048 | amount_bid | 2115000000 | 1220000000 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2012-09-11 | R2048 | clearing_yield | 7.09 | 8.27 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2012-09-25 | R186 | coupon | 1050 | 10.5 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2012-10-09 | R208 | maturity | 2018 | 2021-03-31 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2012-10-30 | R214 | amount_bid | 1560000000 | 1506000000 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2012-11-27 | R186 | clearing_yield | 7.58 | 7.595 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2012-11-27 | R2048 | clearing_yield | 8.655 | 8.73 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2012-11-27 | R213 | clearing_yield | 8.135 | 8.15 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2012-12-07 | I2050 | maturity | 2050 | 2012-01-31 | `Inflation-linked  bond auctions - 2012-13.xls` |
| 2013-02-19 | R209 | amount_bid | 2360000000 | 3345000000 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2013-02-19 | R209 | clearing_yield | 9.085 | 8.18 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2013-02-26 | R2048 | amount_allotted | 550000000 | 500000000 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2013-02-26 | R2048 | amount_bid | 1085000000 | 1290000000 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2013-02-26 | R2048 | amount_offered | 550000000 | 500000000 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2013-02-26 | R2048 | clearing_yield | 9.22 | 8.3 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2013-03-05 | R2023 | amount_bid | 1690000000 | 1950000000 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2013-03-05 | R2023 | clearing_yield | 8.295 | 6.765 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2013-03-08 | I2050 | clearing_yield | 1.96 | 1.97 | `Inflation-linked  bond auctions - 2012-13.xls` |
| 2013-03-19 | R214 | amount_allotted | 550000000 | 800000000 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2013-03-19 | R214 | amount_bid | 1875000000 | 2055000000 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2013-03-19 | R214 | amount_offered | 550000000 | 800000000 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2013-03-19 | R214 | clearing_yield | 9.15 | 8.32 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2013-03-26 | R2023 | amount_bid | 521000000 | 5210000000 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2013-03-26 | R213 | amount_bid | 352500000 | 3525000000 | `Fixed-rate bond auctions - 2012-13.xls` |
| 2013-03-26 | R214 | amount_bid | 276000000 | 2760000000 | `Fixed-rate bond auctions - 2012-13.xls` |

## Downloaded files

| File | Category | Downloaded (UTC) | SHA-256 | Link |
|---|---|---|---|---|
| `Fixed-rate bond auctions - 2010-13.xls` | fixed-rate | 2026-12-22 | `ad0039ddc487e95e8a1a4796c533727a8f527d12697fbdc9b7835c40bc38ad6b` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Fixed-rate%20bonds/Fixed-rate%20bond%20auctions%20-%202010-13.xls) |
| `Fixed-rate bond auctions - 2012-13.xls` | fixed-rate | 2026-12-22 | `4cd79b2c98adc7dff2f8dea941375698a8783507be49f9ad7ddbc630808a24c6` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Fixed-rate%20bonds/Fixed-rate%20bond%20auctions%20-%202012-13.xls) |
| `Fixed-rate bond auctions - 2013-14.xls` | fixed-rate | 2026-12-22 | `156314ecbdb86d4fde50f078251eb44d5418bbcfd450ce0f229dcb75ab18a917` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Fixed-rate%20bonds/Fixed-rate%20bond%20auctions%20-%202013-14.xls) |
| `Fixed-rate bond auctions - 2014-15.xls` | fixed-rate | 2026-12-22 | `26e2a1d8df886fe3db98d08ee71ceaff1ea39f7a83b242a9ed4d5665e1edfb5d` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Fixed-rate%20bonds/Fixed-rate%20bond%20auctions%20-%202014-15.xls) |
| `Fixed-rate bond auctions - 2015-16.xls` | fixed-rate | 2026-12-22 | `f8bb566ab3f7bbc8399fd286918424dc1da7f5d96a221a507d49687806ddd4a5` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Fixed-rate%20bonds/Fixed-rate%20bond%20auctions%20-%202015-16.xls) |
| `Fixed-rate bond auctions - 2016-17.xls` | fixed-rate | 2026-12-22 | `d0874a3e80cabc2d15ec407047e41c3dc2c8926b3d85d4756f1356a6025ee896` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Fixed-rate%20bonds/Fixed-rate%20bond%20auctions%20-%202016-17.xls) |
| `Fixed-rate bond auctions - 2017-18.xls` | fixed-rate | 2026-12-22 | `8634975309334973313c112077bcdfb6bcd44c145f27c727788fd33779f8f632` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Fixed-rate%20bonds/Fixed-rate%20bond%20auctions%20-%202017-18.xls) |
| `Fixed-rate bond auctions - 2018-19.xls` | fixed-rate | 2026-12-22 | `abd34055d7c8c328725775eb43d98750fa1cd3f2854a18f84859c752f5d0e54b` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Fixed-rate%20bonds/Fixed-rate%20bond%20auctions%20-%202018-19.xls) |
| `Fixed-rate bond auctions - 2019-20.xls` | fixed-rate | 2026-12-22 | `ee9369bc6a34c43fc81fa939c678fdf45c667f0a1d6f7745ea69e9550587a48f` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Fixed-rate%20bonds/Fixed-rate%20bond%20auctions%20-%202019-20.xls) |
| `Fixed-rate bond auctions - 2020-21.xlsx` | fixed-rate | 2026-12-22 | `f88b5d3a4d89300cdab4475671d31862556f193b4550a8dbc2a12dcc22d176ad` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Fixed-rate%20bonds/Fixed-rate%20bond%20auctions%20-%202020-21.xlsx) |
| `Fixed-rate bond auctions - 2021-22.xlsx` | fixed-rate | 2026-12-22 | `8a7c156fcce4d7c7ac63523aafbe8c48e29569922de62deac5ef399dae6f81c1` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Fixed-rate%20bonds/Fixed-rate%20bond%20auctions%20-%202021-22.xlsx) |
| `Fixed-rate bond auctions - 2022-23.xlsx` | fixed-rate | 2026-12-22 | `28b69a91216f7e967b6b0598356cc0629bf359765fcd4a5e616b220b5b324eb2` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Fixed-rate%20bonds/Fixed-rate%20bond%20auctions%20-%202022-23.xlsx) |
| `Fixed-rate bond auctions - 2023-24.xlsx` | fixed-rate | 2026-12-22 | `3c1e37390954b2b51fff26cd851a56f8b45380a78c02d1099a45a4a9d7a49481` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Fixed-rate%20bonds/Fixed-rate%20bond%20auctions%20-%202023-24.xlsx) |
| `Fixed-rate bond auctions - 2024-25.xlsx` | fixed-rate | 2026-12-22 | `9d41bd98139d4f6d21b48082422a2af9d551a4431ede3f7a163865944bf3ea0f` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Fixed-rate%20bonds/Fixed-rate%20bond%20auctions%20-%202024-25.xlsx) |
| `Fixed-rate bond auctions - 2025-26.xlsx` | fixed-rate | 2026-12-22 | `fe2c8778735af3de50a83b9dcde2228a4da60905cd81038cc5d566a589d4e924` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Fixed-rate%20bonds/Fixed-rate%20bond%20auctions%20-%202025-26.xlsx) |
| `Fixed-rate bond auctions - 2026-27.xlsx` | fixed-rate | 2026-12-22 | `4bc41e1aeba3da0cf75408635cad21f0bb76af32bf2c22d82d203599e7486ec3` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Fixed-rate%20bonds/Fixed-rate%20bond%20auctions%20-%202026-27.xlsx) |
| `Inflation-Linked bond auctions - 2017-18.xls` | inflation-linked | 2026-12-22 | `c6810f8af5f82ec4070de0c3a2983f4973f7f4adb779388ae7d8197c327cb8d4` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Inflation-linked%20bonds/Inflation-Linked%20bond%20auctions%20-%202017-18.xls) |
| `Inflation-Linked bond auctions - 2018-19.xls` | inflation-linked | 2026-12-22 | `78bdcacad842a1c3a0412f95030117ca4cd548c28c7370da9f9c6c862c32bce0` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Inflation-linked%20bonds/Inflation-Linked%20bond%20auctions%20-%202018-19.xls) |
| `Inflation-Linked bond auctions - 2019-20.xls` | inflation-linked | 2026-12-22 | `a14ff25e7a6ecbb8192621352c8b44a767867e7c7c2ff065913f2665f4a35c42` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Inflation-linked%20bonds/Inflation-Linked%20bond%20auctions%20-%202019-20.xls) |
| `Inflation-Linked bond auctions - 2020-21.xlsx` | inflation-linked | 2026-12-22 | `516a0693ddb9ac121daf680769f6950fc8fa8183f26c87055511fb648d71bffa` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Inflation-linked%20bonds/Inflation-Linked%20bond%20auctions%20-%202020-21.xlsx) |
| `Inflation-linked  bond auctions - 2010-13.xlsx` | inflation-linked | 2026-12-22 | `b2cdbf7a8ee1335a2770e0700add82b33fc50f59049440f9c3b5a4aa24d2636f` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Inflation-linked%20bonds/Inflation-linked%20%20bond%20auctions%20-%202010-13.xlsx) |
| `Inflation-linked  bond auctions - 2012-13.xls` | inflation-linked | 2026-12-22 | `781642fd439bdfffa92da56a76fbc710e55716fe8cb82ee69ade3bebee6ce0b8` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Inflation-linked%20bonds/Inflation-linked%20%20bond%20auctions%20-%202012-13.xls) |
| `Inflation-linked bond auctions - 2013-14.xls` | inflation-linked | 2026-12-22 | `6fc5ef5f34654f01a24d4c76367e70273d6b2f24e435b9806d86ec7d964ea50b` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Inflation-linked%20bonds/Inflation-linked%20bond%20auctions%20-%202013-14.xls) |
| `Inflation-linked bond auctions - 2014-15.xls` | inflation-linked | 2026-12-22 | `a6c3dcef974168cdfa2b302d808e942f096c55c5095dd4441560bf43daee18cb` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Inflation-linked%20bonds/Inflation-linked%20bond%20auctions%20-%202014-15.xls) |
| `Inflation-linked bond auctions - 2015-16.xls` | inflation-linked | 2026-12-22 | `b4a076d8cff8dd476240def564b38a62434abbf77d3a1ac72dc5b9c136ea505b` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Inflation-linked%20bonds/Inflation-linked%20bond%20auctions%20-%202015-16.xls) |
| `Inflation-linked bond auctions - 2016-17.xls` | inflation-linked | 2026-12-22 | `cfbabf4263e4014a3e1a4a0eb5a0f7a2a6cab84bbdb95d563e76c14e53446834` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Inflation-linked%20bonds/Inflation-linked%20bond%20auctions%20-%202016-17.xls) |
| `Inflation-linked bond auctions - 2021-22.xlsx` | inflation-linked | 2026-12-22 | `0313beb204a2cc9fdf7098128455b5db7658ac5c9230607aef6fbcc122ebd2f1` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Inflation-linked%20bonds/Inflation-linked%20bond%20auctions%20-%202021-22.xlsx) |
| `Inflation-linked bond auctions - 2022-23.xlsx` | inflation-linked | 2026-12-22 | `a38fe8b8e15d5c3e8bb52ec936129ecabaa53032f35ded87491fd4201ef57fcf` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Inflation-linked%20bonds/Inflation-linked%20bond%20auctions%20-%202022-23.xlsx) |
| `Inflation-linked bond auctions - 2023-24.xlsx` | inflation-linked | 2026-12-22 | `450ff187f48dcc1b9d8a6ff23b34ae4963ccb27a9c74adc249ead8bb24756258` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Inflation-linked%20bonds/Inflation-linked%20bond%20auctions%20-%202023-24.xlsx) |
| `Inflation-linked bond auctions - 2024-25.xlsx` | inflation-linked | 2026-12-22 | `3ab09aa39baa7b8472b98ad61c04984b21cf4f94d7b5621ea881cfd24a26967b` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Inflation-linked%20bonds/Inflation-linked%20bond%20auctions%20-%202024-25.xlsx) |
| `Inflation-linked bonds auctions - 2025-26.xlsx` | inflation-linked | 2026-12-22 | `70aac87871ade66f7f28f0a6de1e718da6ee9d09d478b395be24ea8e9b311abe` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Inflation-linked%20bonds/Inflation-linked%20bonds%20auctions%20-%202025-26.xlsx) |
| `Inflation-linked bonds auctions - 2026-27.xlsx` | inflation-linked | 2026-12-22 | `6466477c80557f5e2ee96793b7d628c5d58495d3cadd773d1a8983c0dae383f1` | [link](https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Inflation-linked%20bonds/Inflation-linked%20bonds%20auctions%20-%202026-27.xlsx) |
