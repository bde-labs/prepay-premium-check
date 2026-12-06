import contextlib
import copy
import io
import json
import os
import unittest
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Tuple

from prepay_premium_check.checks import evaluate
from prepay_premium_check.cli import main
from prepay_premium_check.model import InputError, Quote, load_quote
from prepay_premium_check.rules import TABLES, bracket, business_days_before, fmt, loan_year, months_left, phase_of, premium_for, yield_for

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOLIDAYS = [date(2026, 5, 25), date(2026, 6, 19)]


def path(name: str) -> str:
    return os.path.join(ROOT, "samples", name)


def sample(name: str) -> Dict[str, Any]:
    with open(path(name), "rb") as fh:
        data: Dict[str, Any] = json.loads(fh.read().decode("utf-8"))
    return data


def build(o: Dict[str, Any]) -> Quote:
    return load_quote(json.dumps(o).encode("utf-8"))


def lines(o: Dict[str, Any]) -> List[str]:
    return [f.line("x") for f in evaluate(build(o))]


def has(out: List[str], text: str) -> bool:
    return any(text in x for x in out)


def make(convention: str = "fannie_6104_01_0520", **changes: Any) -> Dict[str, Any]:
    o = sample("clean_fannie.json")
    o["convention"] = convention
    for key, value in changes.items():
        if isinstance(value, dict) and key in o and isinstance(o[key], dict):
            o[key] = dict(o[key], **value)
        else:
            o[key] = value
    return o


def premium(o: Dict[str, Any]) -> str:
    p = build(o)
    n, notes = months_left(p)
    return fmt(premium_for(p, yield_for(p, n).value, n).amount)


def with_yields(o: Dict[str, Any], y60: str, y84: str) -> Dict[str, Any]:
    c = copy.deepcopy(o)
    for day in c["curve_fixture"]["by_date"].values():
        day["60"], day["84"] = y60, y84
    return c


def run_cli(args: List[str]) -> Tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(args)
    return code, out.getvalue(), err.getvalue()


def on(o: Dict[str, Any], day: str) -> Dict[str, Any]:
    return dict(o, prepayment=dict(o["prepayment"], date=day))


class PrepayTests(unittest.TestCase):
    def test_phase(self) -> None:
        o = make()
        for day, name in (("2031-07-30", "ym"), ("2031-07-31", "one_percent"), ("2036-04-29", "one_percent"), ("2036-04-30", "open"), ("2036-05-01", "open")):
            self.assertEqual(phase_of(build(on(o, day))).name, name, day)
        f = make("freddie_note_2011")
        for day, name in (("2031-07-30", "ym"), ("2031-07-31", "one_percent"), ("2036-04-30", "one_percent"), ("2036-05-01", "open")):
            self.assertEqual(phase_of(build(on(f, day))).name, name, day)
        early = make(loan={"window_start": "2035-12-01"})
        self.assertEqual(phase_of(build(on(early, "2035-12-01"))).name, "open")
        for convention in ("fannie_6104_01_0520", "freddie_note_2011", "fannie_graduated_5pct", "fannie_graduated_3pct"):
            c = make(convention, prepayment={"kind": "casualty"})
            self.assertEqual(phase_of(build(c)).name, "casualty", convention)
            self.assertTrue(has(lines(c), "x phase-and-dates error: phase: expected casualty, stated ym"))
            self.assertTrue(has(lines(c), "x phase-and-dates error: premium: expected 0.00, stated 899954.39"))
        self.assertEqual([loan_year(date(2019, 7, 1), date(2020, 6, 30)), loan_year(date(2019, 7, 1), date(2020, 7, 1))], [1, 2])
        self.assertEqual([loan_year(date(2019, 7, 2), date(2020, 7, 31)), loan_year(date(2019, 7, 2), date(2020, 8, 1))], [1, 2])
        self.assertEqual([loan_year(date(2019, 7, 15), date(2019, 7, 31)), loan_year(date(2019, 7, 1), date(2019, 7, 1))], [1, 1])
        self.assertEqual([loan_year(date(2019, 7, 2), date(2021, 7, 31)), loan_year(date(2019, 7, 2), date(2021, 8, 1))], [2, 3])
        g = make("fannie_graduated_5pct", stated={"phase": "graduated", "premium": "0.00"})
        self.assertEqual(phase_of(build(on(g, "2031-07-31"))).name, "graduated")
        self.assertEqual(phase_of(build(on(g, "2031-08-01"))).name, "open")
        self.assertTrue(has(phase_of(build(on(g, "2031-08-01"))).notes, "Loan Year 11 is after the 10 year fixed term"))
        self.assertEqual(months_left(build(make()))[0], 61)
        self.assertEqual(months_left(build(make("freddie_note_2011")))[0], 61)
        self.assertEqual(months_left(build(make("freddie_note_2011", prepayment={"on_installment_date": True})))[0], 62)
        mid = make(loan={"ym_end_date": "2031-07-15"})
        self.assertEqual(months_left(build(mid)), (60, ["assumption: the yield maintenance end date is not a month end, so only whole months are counted"]))

    def test_yield(self) -> None:
        self.assertEqual(bracket("h15", Decimal("2.5")), (Decimal(1), Decimal(3)))
        self.assertEqual(bracket("treasury_daily", Decimal("2.5")), (Decimal(2), Decimal(3)))
        self.assertEqual(bracket("treasury_daily", Decimal("1.2")), (Decimal(1), Decimal("1.5")))
        self.assertEqual(bracket("h15", Decimal(60)), (Decimal(60), Decimal(60)))
        self.assertEqual(bracket("h15", Decimal(61)), (Decimal(60), Decimal(84)))
        self.assertEqual(business_days_before(date(2026, 6, 15), 25, HOLIDAYS), date(2026, 5, 8))
        self.assertEqual(business_days_before(date(2026, 6, 15), 25, []), date(2026, 5, 11))
        self.assertEqual(business_days_before(date(2026, 6, 15), 5, HOLIDAYS), date(2026, 6, 8))
        self.assertEqual(business_days_before(date(2026, 6, 20), 1, HOLIDAYS), date(2026, 6, 18))
        o = make()
        p = build(o)
        self.assertEqual(yield_for(p, 61).value, Decimal("4.008"))
        self.assertEqual(yield_for(build(make(yield_rounding="decimal")), 61).value, Decimal("4.000"))
        self.assertEqual(yield_for(build(make("freddie_note_2011")), 61).value, Decimal("4.008"))
        self.assertEqual(yield_for(p, 61).day, date(2026, 5, 8))
        self.assertEqual(yield_for(build(make("freddie_note_2011")), 61).day, date(2026, 6, 8))
        self.assertTrue(has(yield_for(p, 60).notes, "is on the h15 grid: yield 4.000 percent, no interpolation"))
        self.assertEqual(yield_for(p, 72).value, Decimal("4.100"))
        zero = with_yields(o, "0", "0")
        zp = build(zero)
        self.assertEqual(fmt(premium_for(zp, yield_for(zp, 61).value, 61).pv, 3), "5.083")
        self.assertTrue(has(lines(edit_stated(zero, yield_rate="0.000")), "x lookback-and-yield info: rounded to 3 decimals on the percent: 0.000 percent"))
        self.assertTrue(has(lines(edit_stated(o, yield_rate="4.009")), "x lookback-and-yield error: yield_rate: expected 4.008, stated 4.009"))
        self.assertTrue(has(lines(edit_stated(o, n=60)), "x lookback-and-yield error: n: expected 61, stated 60"))
        gap = make(prepayment={"date": "2026-06-16"})
        with self.assertRaises(InputError):
            evaluate(build(gap))
        with self.assertRaises(InputError):
            yield_for(build(on(make(loan={"ym_end_date": "2031-08-31"}), "2031-07-31")), 0)
        short = copy.deepcopy(o)
        del short["curve_fixture"]["by_date"]["2026-05-08"]["84"]
        with self.assertRaises(InputError):
            evaluate(build(short))

    def test_premium(self) -> None:
        o = make()
        self.assertEqual(premium(o), "899954.39")
        self.assertEqual(premium(make(yield_rounding="decimal")), "903774.44")
        self.assertEqual(premium(make("freddie_note_2011")), "914732.67")
        self.assertEqual(premium(make("freddie_note_2011", prepayment={"on_installment_date": True})), "923828.37")
        out = lines(make("freddie_note_2011"))
        self.assertTrue(has(out, "x ym-premium info: reading the yield to 2 decimals (4.01 percent) instead gives 913768.77"))
        self.assertTrue(has(lines(o), "x ym-premium info: reading the 3 decimal rounding on the decimal instead gives 903774.44"))
        self.assertTrue(has(lines(o), "present value factor 4.517843, formula premium 899954.39, 1 percent floor 100000.00"))
        self.assertTrue(has(out, "present value factor 55.104377"))
        self.assertEqual(premium(dict(o, loan=dict(o["loan"], fixed_rate_pct="6.00")))[:3], "899")
        p = build(o)
        pr = premium_for(p, Decimal("4.008"), 61)
        rounded = (Decimal(10000000) * pr.gap * Decimal("4.517843")).quantize(Decimal("0.01"))
        self.assertEqual(fmt(rounded), "899954.33")
        self.assertNotEqual(pr.amount, rounded)
        floor_o = make(loan={"fixed_rate_pct": "4.10"})
        self.assertEqual(premium(floor_o), "100000.00")
        self.assertTrue(has(lines(floor_o), "(the floor binds)"))
        self.assertEqual(premium(make("freddie_note_2011", loan={"fixed_rate_pct": "4.10"})), "100000.00")
        self.assertEqual(premium(make(loan={"fixed_rate_pct": "3.00"})), "100000.00")
        self.assertEqual(premium(make(prepayment={"kind": "acceleration"})), "899954.39")
        wrong = edit_stated(o, premium="903774.44", pv_factor="4.517")
        self.assertTrue(has(lines(wrong), "x ym-premium error: premium: expected 899954.39, stated 903774.44"))
        self.assertTrue(has(lines(wrong), "x ym-premium error: pv_factor: expected 4.518, stated 4.517"))
        self.assertTrue(has(lines(wrong), "x verdict error: verdict: expected false, stated true"))
        self.assertFalse(has(lines(o), "error"))
        one = on(o, "2033-01-15")
        one["stated"] = dict(one["stated"], phase="one_percent", premium="100000.00")
        del one["stated"]["yield_rate"], one["stated"]["n"], one["stated"]["pv_factor"]
        self.assertFalse(has(lines(one), "error"))
        self.assertTrue(has(lines(edit_stated(one, premium="899954.39")), "x ym-premium error: premium: expected 100000.00, stated 899954.39"))
        self.assertTrue(has(lines(edit_stated(on(o, "2033-01-15"), phase="ym")), "x phase-and-dates error: phase: expected one_percent, stated ym"))
        self.assertTrue(has(lines(on(o, "2036-04-30")), "x phase-and-dates error: yield_rate: not applicable in phase open"))

    def test_graduated(self) -> None:
        self.assertEqual(TABLES["fannie_graduated_5pct"], {5: [5, 4, 3, 2, 1], 7: [5, 5, 4, 4, 3, 2, 1], 10: [5, 5, 4, 4, 3, 3, 2, 2, 1, 1]})
        self.assertEqual(TABLES["fannie_graduated_3pct"], {5: [3, 2, 1, 1, 1], 7: [3, 3, 2, 2, 1, 1, 1], 10: [3, 3, 3, 2, 2, 2, 1, 1, 1, 1]})
        g = make("fannie_graduated_5pct", stated={"phase": "graduated", "premium": "500000.00"})
        for key in ("yield_rate", "n", "pv_factor"):
            g["stated"].pop(key, None)
        g["loan"]["term_years"] = 7
        self.assertFalse(has(lines(on(g, "2023-03-15")), "error"))
        self.assertTrue(has(lines(on(g, "2023-03-15")), "x graduated info: Loan Year 2 of the 7 year table: 5 percent of 10000000.00 is 500000.00"))
        third = edit_stated(on(g, "2023-09-15"), premium="400000.00")
        self.assertFalse(has(lines(third), "error"))
        wrong = edit_stated(on(g, "2023-09-15"), premium="500000.00")
        self.assertTrue(has(lines(wrong), "x graduated error: premium: expected 400000.00, stated 500000.00"))
        self.assertTrue(has(lines(edit_stated(on(g, "2023-09-15"), premium="300000.00")), "stated 300000.00"))
        step = edit_stated(on(g, "2022-07-31"), premium="500000.00")
        self.assertFalse(has(lines(step), "error"))
        self.assertTrue(has(lines(edit_stated(on(g, "2022-08-01"), premium="500000.00")), "x graduated info: Loan Year 2"))
        self.assertTrue(has(lines(edit_stated(on(g, "2022-08-01"), premium="400000.00")), "x graduated error: premium: expected 500000.00, stated 400000.00; the stated amount is the Loan Year 3 step"))
        ten = make("fannie_graduated_3pct", stated={"phase": "graduated", "premium": "300000.00"})
        for key in ("yield_rate", "n", "pv_factor"):
            ten["stated"].pop(key, None)
        self.assertFalse(has(lines(on(ten, "2023-09-15")), "error"))
        self.assertTrue(has(lines(edit_stated(on(ten, "2026-06-15"), premium="200000.00")), "x graduated info: Loan Year 5 of the 10 year table: 2 percent"))
        after = edit_stated(on(ten, "2031-09-01"), phase="open", premium="0.00")
        self.assertFalse(has(lines(after), "error"))
        withyield = dict(g, stated=dict(g["stated"], n=3))
        self.assertTrue(has(lines(on(withyield, "2023-03-15")), "x phase-and-dates error: n: not applicable in phase graduated"))
        self.assertIsNone(build({k: v for k, v in g.items() if k != "curve_fixture"}).curve)

    def test_cli(self) -> None:
        code, out, err = run_cli([path("clean_fannie.json")])
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith("files: 1, errors: 0, warnings: 0" + chr(10)))
        self.assertTrue(all(32 <= ord(ch) < 127 or ch == chr(10) for ch in out))
        code, out, err = run_cli([path("bad_freddie.json")])
        self.assertEqual((code, err), (1, ""))
        self.assertTrue(out.endswith("files: 1, errors: 4, warnings: 0" + chr(10)))
        self.assertTrue(run_cli([path("clean_fannie.json"), path("bad_freddie.json")])[1].endswith("files: 2, errors: 4, warnings: 0" + chr(10)))
        code, out, err = run_cli([path("float.json")])
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "error: %s: a float literal is not allowed; use a decimal string" % path("float.json") + chr(10))
        for args in ([], [""], ["--bogus"]):
            self.assertEqual(run_cli(args), (2, "", "error: expected one or more quote files" + chr(10)))
        self.assertEqual(run_cli([path("missing.json")])[0], 2)
        o = make()
        no_end = copy.deepcopy(o)
        del no_end["loan"]["ym_end_date"]
        no_curve = {k: v for k, v in o.items() if k != "curve_fixture"}
        for bad in (dict(o, extra=1), dict(o, convention="other"), no_end, no_curve, make("freddie_note_2011", yield_rounding="decimal"), make(loan={"term_years": 6}),
                    make(loan={"fixed_rate_pct": "6.00001"}), make(prepayment={"principal": "1.234"}), make(stated={"premium": "x"}), make(yield_rounding="exact")):
            with self.assertRaises(InputError):
                build(bad)
        for day in ("2026-02-30", "20260615"):
            with self.assertRaises(InputError):
                build(make(prepayment={"date": day}))
        grid = make()
        grid["curve_fixture"]["by_date"]["2026-05-08"]["2"] = "3.90"
        with self.assertRaises(InputError):
            build(grid)


def edit_stated(o: Dict[str, Any], **values: Any) -> Dict[str, Any]:
    return dict(o, stated=dict(o["stated"], **values))


if __name__ == "__main__":
    unittest.main()
