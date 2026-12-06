# prepay-premium-check

Catch a wrong multifamily prepayment premium by recomputing yield maintenance and graduated schedules from the loan terms.

[![Checks](https://github.com/bde-labs/prepay-premium-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/prepay-premium-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing
uvx --from git+https://github.com/bde-labs/prepay-premium-check prepay-premium-check quote.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/prepay-premium-check
prepay-premium-check quote.json

# Or clone the repository and run the module on the bundled synthetic samples
git clone https://github.com/bde-labs/prepay-premium-check.git && cd prepay-premium-check
python3 -B -m prepay_premium_check samples/clean_fannie.json
python3 -B -m prepay_premium_check samples/bad_freddie.json
bash check
```

Output of `python3 -B -m prepay_premium_check samples/clean_fannie.json` (exit code 0):

```text
samples/clean_fannie.json phase-and-dates info: fannie_6104_01_0520: prepayment 2026-06-15 is in phase ym
samples/clean_fannie.json phase-and-dates info: yield maintenance ends 2031-07-31; the 1 percent period ends on 2036-04-30, the last day of the fourth month before the maturity month
samples/clean_fannie.json lookback-and-yield info: the 25th business day before 2026-06-15 is 2026-05-08
samples/clean_fannie.json lookback-and-yield info: remaining term 61 months on the h15 grid: between 60 and 84 months (4.00 and 4.20 percent) gives 4.008333 percent
samples/clean_fannie.json lookback-and-yield info: rounded to 3 decimals on the percent: 4.008 percent
samples/clean_fannie.json lookback-and-yield info: months remaining n = 61
samples/clean_fannie.json ym-premium info: rate gap 0.019920, present value factor 4.517843, formula premium 899954.39, 1 percent floor 100000.00
samples/clean_fannie.json ym-premium info: reading the 3 decimal rounding on the decimal instead gives 903774.44
samples/clean_fannie.json verdict info: the stated quote matches the recomputed premium 899954.39
files: 1, errors: 0, warnings: 0
```

An offline engineering checker and teaching aid for **made-up** multifamily loan prepayment quotes. It recomputes the prepayment premium of two named yield maintenance conventions and two Fannie Mae graduated schedules from loan terms, a payoff date and a synthetic Treasury yield table, and flags a quoted number that does not match. It is not a payoff statement, not financial advice and not a recommendation to prepay or not. Conventions are named by source and date; the current Freddie Mac Optigo note forms were not verified. The formulas are encoded as numbers with citations, not copied from the forms or the Guide. It uses only the Python 3 standard library, reads no network and writes no files.

## Use

    python3 -B -m prepay_premium_check QUOTE [QUOTE ...]
    bash check

Each file holds one quote (see `samples/clean_fannie.json`). Money and rates are decimal strings, counts are JSON whole numbers, and a float literal exits 2. Arithmetic uses `decimal` with 50 digits and fractional powers through `ln` and `exp`; only the final premium is rounded (half up, to the cent), so the present value factor is never rounded first.

Output is one line per finding, `<file> <check-id> <severity>: <message>`, then `files: N, errors: X, warnings: W`. Exit 0 with no `error`, 1 with at least one `error`, 2 for bad input or usage (including a payoff date with no curve entry).

## Conventions

- `fannie_6104_01_0520`: before the yield maintenance end date the premium is the greater of 1% of the principal and principal times (fixed rate minus yield) times [1 minus (1 plus yield) to the power of minus n over 12] over the yield, with n the months from the last day of the prepayment month to the end date. The yield comes from H.15 on the 25th business day before the payoff date, interpolated on the years axis and rounded to 3 decimals (a zero yield counts as 0.00001). Then 1% until the last day of the fourth month before the maturity month, then nothing.
- `freddie_note_2011`: the same greater-of with the monthly note rate (to 5 digits) minus the reinvestment rate and a monthly present value factor, the Treasury daily curve on the 5th business day before, interpolated on the months axis, n counting from the prepayment month on an installment date and from the next month otherwise. Then 1%, then nothing in the three calendar months before maturity.
- `fannie_graduated_5pct` and `fannie_graduated_3pct`: a percentage by Loan Year for 5, 7 and 10 year terms (the 7 and 10 year tables repeat steps, so 5-4-3-2-1 holds only for 5 years). Loan Year 1 ends on the last day of month 12 for a note dated on the 1st and of month 13 for any other date.
- Casualty or condemnation proceeds carry no premium under every convention.

On the same made-up 10 million loan (6.00% note, 61 months, curve 4.00% at 5 years and 4.20% at 7 years) the Fannie premium is 899954.39 (903774.44 if the 3 decimal rounding is read on the decimal rate) and the Freddie premium is 914732.67, a gap of 14778.28.

## Checks

`phase-and-dates`, `lookback-and-yield`, `ym-premium`, `graduated` and `verdict` compare the stated phase, yield, n, present value factor, premium and verdict with the recomputed ones. The two tenor grids differ (Treasury has 1.5, 2 and 4 month points, H.15 does not), so a 2.5 month remainder interpolates 2 to 3 months on `treasury_daily` and 1 to 3 months on `h15`.

Open facts and the choices made here: the 3 decimal rounding is read on the percent (`yield_rounding` `decimal` shows the other reading); the Freddie yield is rounded to 3 decimals too (the alternative of 2 decimals is printed); a mid-month end date counts whole months with an assumption note; the Freddie window starts on the first day of the month 3 months before maturity unless `window_start` is given; the 1 percent floor of the 2011 note is not assumed for current Freddie forms.

## Contributing

Bug reports and new synthetic quotes (lookback rules, curve grids, graduated schedules) are welcome. Open an issue at https://github.com/bde-labs/prepay-premium-check/issues or start a conversation at https://github.com/bde-labs/prepay-premium-check/discussions. Run `bash check` before you send a pull request.
