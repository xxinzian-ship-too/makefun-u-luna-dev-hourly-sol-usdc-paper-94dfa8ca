# Build notes

- Hourly SOL/USDC Paper Trading Challenge (Dec 21) (`u-luna-dev-hourly-sol-usdc-paper-94dfa8ca`), $2, deadline 2026-12-23 08:00 Beijing.
- Variant: slow basket trend filter — equal-weight basket of the whole 7-asset universe (so it tracks buy-and-hold in a rally), EMA6/18 trend exits, 9% stop, 8% trailing stop after +5%, +30% take-profit, trend-confirmed re-entries every 3h.
- vendor/makefun_bars.py copied unchanged from kits22 kit sdk/.
- Local check: py_compile passed; synthetic 72-bar protocol smoke x2: 72 replies, 202 orders, deterministic=True, rc=0. grade-local not run (needs docker, unavailable here).
- Status: NOT submitted; awaiting owner confirmation. BUILD_NOTES.md is not part of the submission.
