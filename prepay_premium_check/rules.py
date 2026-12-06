"""Prepayment premium rules. Sources: Fannie Mae Form 6104.01 (05-20) as filed on SEC EDGAR; a Freddie Mac-form note filed in 2011, section 10(f); Fannie Mae Multifamily Guide 213.02, 213.03 and 1203 with the glossary. Decimal arithmetic; fractional powers use ln and exp."""
from calendar import monthrange
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Dict, List, NamedTuple, Optional, Tuple

from .model import GRIDS, InputError, Quote

TABLES: Dict[str, Dict[int, List[int]]] = {
    "fannie_graduated_5pct": {5: [5, 4, 3, 2, 1], 7: [5, 5, 4, 4, 3, 2, 1], 10: [5, 5, 4, 4, 3, 3, 2, 2, 1, 1]},
    "fannie_graduated_3pct": {5: [3, 2, 1, 1, 1], 7: [3, 3, 2, 2, 1, 1, 1], 10: [3, 3, 3, 2, 2, 2, 1, 1, 1, 1]}}
LOOKBACK = {"fannie_6104_01_0520": 25, "freddie_note_2011": 5}
ZERO_YIELD = Decimal("0.00001")
HUNDRED = Decimal(100)
PRECISION = 50


def q(x: Decimal, places: int) -> Decimal:
    return x.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def fmt(x: Decimal, places: int = 2) -> str:
    return str(q(x, places))


def month_index(d: date) -> int:
    return d.year * 12 + d.month - 1


def month_end(d: date) -> date:
    return date(d.year, d.month, monthrange(d.year, d.month)[1])


def add_months(d: date, n: int) -> date:
    y, m = divmod(month_index(d) + n, 12)
    return date(y, m + 1, 1)


def is_month_end(d: date) -> bool:
    return d == month_end(d)


class Phase(NamedTuple):
    name: str
    notes: List[str]
    one_percent_end: Optional[date]


def phase_of(p: Quote) -> Phase:
    d, loan = p.prepay.day, p.loan
    if p.prepay.kind == "casualty":
        return Phase("casualty", ["casualty or condemnation proceeds carry no premium under every convention"], None)
    if p.convention.startswith("fannie_graduated"):
        years = loan_year(loan.note, d)
        if years > loan.term:
            return Phase("open", ["Loan Year %d is after the %d year fixed term: no premium" % (years, loan.term)], None)
        return Phase("graduated", ["Loan Year %d of a %d year term" % (years, loan.term)], None)
    assert loan.ym_end is not None
    if p.convention == "freddie_note_2011":
        start = loan.window or add_months(loan.maturity, -3)
        label = "window period starts %s" % start.isoformat()
    else:
        start = loan.window or month_end(add_months(loan.maturity, -4))
        label = "the 1 percent period ends on %s, the last day of the fourth month before the maturity month" % start.isoformat()
    notes = ["yield maintenance ends %s; %s" % (loan.ym_end.isoformat(), label)]
    if d < loan.ym_end:
        return Phase("ym", notes, start)
    if d < start:
        return Phase("one_percent", notes, start)
    return Phase("open", notes, start)


def loan_year(note: date, d: date) -> int:
    """Loan Year ends on the last day of month 12 for a note dated on the 1st, and of month 13 for any other date."""
    offset = month_index(d) - month_index(note)
    if offset < 1:
        return 1
    return (offset if note.day == 1 else offset - 1) // 12 + 1


def business_days_before(d: date, k: int, holidays: List[date]) -> date:
    cur, seen = d, 0
    while seen < k:
        cur -= timedelta(days=1)
        if cur.weekday() < 5 and cur not in holidays:
            seen += 1
    return cur


def bracket(source: str, months: Decimal) -> Tuple[Decimal, Decimal]:
    """The shorter and longer tenors on the source's grid around a remaining term in months (equal when it is a grid point)."""
    grid = GRIDS[source]
    if months in grid:
        return months, months
    below = [t for t in grid if t < months]
    above = [t for t in grid if t > months]
    if not below or not above:
        raise InputError("a remaining term of %s months is outside the %s grid" % (months, source))
    return below[-1], above[0]


class Yield(NamedTuple):
    value: Decimal
    day: date
    notes: List[str]
    raw: Decimal


def yield_for(p: Quote, n: int) -> Yield:
    assert p.curve is not None
    fannie = p.convention == "fannie_6104_01_0520"
    ref = business_days_before(p.prepay.day, LOOKBACK[p.convention], p.curve.holidays)
    if ref not in p.curve.by_date:
        raise InputError("curve_fixture.by_date has no entry for %s" % ref.isoformat())
    day = p.curve.by_date[ref]
    lo, hi = bracket(p.curve.source, Decimal(n))
    for t in (lo, hi):
        if t not in day:
            raise InputError("curve_fixture.by_date.%s has no %s month tenor" % (ref.isoformat(), t))
    notes = ["the %dth business day before %s is %s" % (LOOKBACK[p.convention], p.prepay.day.isoformat(), ref.isoformat())]
    with localcontext() as ctx:
        ctx.prec = PRECISION
        if lo == hi:
            y = day[lo]
            notes.append("remaining term %d months is on the %s grid: yield %s percent, no interpolation" % (n, p.curve.source, fmt(y, 3)))
        else:
            y = (day[hi] - day[lo]) / (hi - lo) * (Decimal(n) - lo) + day[lo]
            notes.append("remaining term %d months on the %s grid: between %s and %s months (%s and %s percent) gives %s percent" % (n, p.curve.source, lo, hi, day[lo], day[hi], fmt(y, 6)))
        raw = y
        if fannie:
            y = q(y, 3) if p.rounding == "percent" else q(y / HUNDRED, 3) * HUNDRED
            notes.append("rounded to 3 decimals on the %s: %s percent" % (p.rounding, fmt(y, 3)))
        else:
            y = q(y, 3)
            notes.append("assumption: the yield is rounded to 3 decimals of a percent as for Fannie: %s percent" % fmt(y, 3))
    return Yield(y, ref, notes, raw)


def months_left(p: Quote) -> Tuple[int, List[str]]:
    assert p.loan.ym_end is not None
    d, end = p.prepay.day, p.loan.ym_end
    notes: List[str] = []
    if p.convention == "freddie_note_2011":
        start = month_index(d) if p.prepay.installment else month_index(d) + 1
        n = month_index(end) - start + 1
    else:
        n = month_index(end) - month_index(d)
    if not is_month_end(end):
        n -= 1
        notes.append("assumption: the yield maintenance end date is not a month end, so only whole months are counted")
    return max(n, 0), notes


class Premium(NamedTuple):
    amount: Decimal
    formula: Decimal
    floor: Decimal
    pv: Decimal
    gap: Decimal


def premium_for(p: Quote, y: Decimal, n: int) -> Premium:
    principal = p.prepay.principal
    floor = principal / HUNDRED
    with localcontext() as ctx:
        ctx.prec = PRECISION
        if p.convention == "fannie_6104_01_0520":
            r = y / HUNDRED
            if r == 0:
                r = ZERO_YIELD
            pv = (1 - (-(Decimal(n) / 12) * (1 + r).ln()).exp()) / r
            gap = p.loan.rate / HUNDRED - r
        else:
            r = y / HUNDRED / 12
            pv = Decimal(n) if r == 0 else (1 - (1 / (1 + r)) ** n) / r
            gap = q(p.loan.rate / HUNDRED / 12, 5) - r
        formula = principal * gap * pv
        return Premium(q(max(formula, floor), 2), formula, floor, pv, gap)


def step_percent(p: Quote, years: int) -> int:
    return TABLES[p.convention][p.loan.term][years - 1]
