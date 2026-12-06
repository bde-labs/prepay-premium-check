import json
import string
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

MAX_BYTES = 1000000
CONVENTIONS = ("fannie_6104_01_0520", "freddie_note_2011", "fannie_graduated_5pct", "fannie_graduated_3pct")
KINDS = ("voluntary", "acceleration", "casualty")
ROUNDINGS = ("percent", "decimal")
SOURCES = ("h15", "treasury_daily")
PHASES = ("ym", "one_percent", "open", "graduated", "casualty")
TERMS = (5, 7, 10)
GRIDS: Dict[str, List[Decimal]] = {
    "h15": [Decimal(x) for x in (1, 3, 6, 12, 24, 36, 60, 84, 120, 240, 360)],
    "treasury_daily": [Decimal(x) for x in ("1", "1.5", "2", "3", "4", "6", "12", "24", "36", "60", "84", "120", "240", "360")]}
DIGITS = string.digits


class InputError(Exception):
    pass


class Finding(NamedTuple):
    check: str
    severity: str
    message: str

    def line(self, name: str) -> str:
        return "%s %s %s: %s" % (name, self.check, self.severity, self.message)


class Loan(NamedTuple):
    note: date
    maturity: date
    rate: Decimal
    term: int
    ym_end: Optional[date]
    window: Optional[date]


class Prepay(NamedTuple):
    day: date
    principal: Decimal
    kind: str
    installment: bool


class Curve(NamedTuple):
    source: str
    by_date: Dict[date, Dict[Decimal, Decimal]]
    holidays: List[date]


class Stated(NamedTuple):
    phase: str
    yield_rate: Optional[str]
    n: Optional[int]
    pv_factor: Optional[str]
    premium: Decimal
    verdict: bool


class Quote(NamedTuple):
    convention: str
    loan: Loan
    prepay: Prepay
    rounding: str
    curve: Optional[Curve]
    stated: Stated


def _no_float(text: str) -> Any:
    raise InputError("a float literal is not allowed; use a decimal string")


def _no_const(text: str) -> Any:
    raise InputError("invalid JSON constant " + text)


def parse_bytes(data: bytes) -> Any:
    if len(data) > MAX_BYTES:
        raise InputError("file is larger than 1000000 bytes")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise InputError("not valid UTF-8")
    try:
        return json.loads(text, parse_float=_no_float, parse_constant=_no_const)
    except ValueError:
        raise InputError("invalid JSON")
    except RecursionError:
        raise InputError("invalid JSON")


def keys(obj: Any, names: List[str], where: str, optional: Optional[List[str]] = None) -> Dict[str, Any]:
    if not isinstance(obj, dict):
        raise InputError(where + " must be an object")
    allowed = set(names) | set(optional or [])
    for k in obj:
        if k not in allowed:
            raise InputError(where + ": unknown key " + str(k))
    for k in names:
        if k not in obj:
            raise InputError(where + ": missing key " + k)
    return obj


def decimal(v: Any, where: str, whole_max: int, places: int) -> Tuple[int, str]:
    if not isinstance(v, str) or not v:
        raise InputError(where + " must be a decimal string")
    whole, dot, frac = v.partition(".")
    if not 1 <= len(whole) <= whole_max or not all(c in DIGITS for c in whole) or (dot and not 1 <= len(frac) <= places) or not all(c in DIGITS for c in frac):
        raise InputError("%s must be a decimal string with at most %d decimals" % (where, places))
    return int(whole), frac


def money(v: Any, where: str) -> Decimal:
    decimal(v, where, 12, 2)
    return Decimal(v)


def rate(v: Any, where: str, places: int) -> Decimal:
    """A percentage written as a decimal string with at most `places` decimals."""
    decimal(v, where, 3, places)
    return Decimal(v)


def count(v: Any, where: str, low: int, high: int) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
        raise InputError("%s must be a whole number from %d to %d" % (where, low, high))
    return v


def flag(v: Any, where: str) -> bool:
    if not isinstance(v, bool):
        raise InputError(where + " must be true or false")
    return v


def choice(v: Any, options: Tuple[str, ...], where: str) -> str:
    if not isinstance(v, str) or v not in options:
        raise InputError(where + " must be one of " + ", ".join(options))
    return v


def when(v: Any, where: str) -> date:
    ok = isinstance(v, str) and len(v) == 10 and v[4] == "-" and v[7] == "-" and all(c in DIGITS for c in v[:4] + v[5:7] + v[8:])
    if not ok:
        raise InputError(where + " must be a date written YYYY-MM-DD")
    try:
        return date(int(v[:4]), int(v[5:7]), int(v[8:]))
    except ValueError:
        raise InputError(where + " is not a real date")


def places_of(text: str) -> int:
    return len(text.partition(".")[2])


def load_curve(raw: Any) -> Curve:
    c = keys(raw, ["source", "by_date", "holidays"], "curve_fixture")
    source = choice(c["source"], SOURCES, "curve_fixture.source")
    if not isinstance(c["by_date"], dict) or not 1 <= len(c["by_date"]) <= 400 or not isinstance(c["holidays"], list) or len(c["holidays"]) > 200:
        raise InputError("curve_fixture.by_date must hold 1 to 400 dates and holidays at most 200")
    by_date: Dict[date, Dict[Decimal, Decimal]] = {}
    for k, day in c["by_date"].items():
        w = "curve_fixture.by_date." + str(k)
        if not isinstance(day, dict) or not 1 <= len(day) <= 20:
            raise InputError(w + " must be an object of 1 to 20 tenors")
        tenors: Dict[Decimal, Decimal] = {}
        for t, y in day.items():
            decimal(t, w + " tenor", 3, 1)
            if Decimal(t) not in GRIDS[source]:
                raise InputError("%s: tenor %s months is not on the %s grid" % (w, t, source))
            tenors[Decimal(t)] = rate(y, w + "." + t, 4)
        by_date[when(k, "curve_fixture.by_date key")] = tenors
    return Curve(source, by_date, [when(h, "curve_fixture.holidays") for h in c["holidays"]])


def load_quote(data: bytes) -> Quote:
    r = keys(parse_bytes(data), ["convention", "loan", "prepayment", "stated"], "quote", ["yield_rounding", "curve_fixture"])
    convention = choice(r["convention"], CONVENTIONS, "convention")
    ym = convention in CONVENTIONS[:2]
    ln = keys(r["loan"], ["note_date", "maturity_date", "fixed_rate_pct", "term_years"], "loan", ["ym_end_date", "window_start"])
    pp = keys(r["prepayment"], ["date", "principal", "kind", "on_installment_date"], "prepayment")
    if ym and ("ym_end_date" not in ln or "curve_fixture" not in r):
        raise InputError("a yield maintenance convention needs loan.ym_end_date and curve_fixture")
    if "yield_rounding" in r and convention != CONVENTIONS[0]:
        raise InputError("yield_rounding is only for fannie_6104_01_0520")
    term = count(ln["term_years"], "loan.term_years", 1, 40)
    if term not in TERMS:
        raise InputError("loan.term_years must be 5, 7 or 10")
    loan = Loan(when(ln["note_date"], "loan.note_date"), when(ln["maturity_date"], "loan.maturity_date"), rate(ln["fixed_rate_pct"], "loan.fixed_rate_pct", 4), term,
                when(ln["ym_end_date"], "loan.ym_end_date") if "ym_end_date" in ln else None, when(ln["window_start"], "loan.window_start") if "window_start" in ln else None)
    prepay = Prepay(when(pp["date"], "prepayment.date"), money(pp["principal"], "prepayment.principal"), choice(pp["kind"], KINDS, "prepayment.kind"),
                    flag(pp["on_installment_date"], "prepayment.on_installment_date"))
    s = keys(r["stated"], ["phase", "premium", "verdict"], "stated", ["yield_rate", "n", "pv_factor"])
    for name in ("yield_rate", "pv_factor"):
        if name in s:
            decimal(s[name], "stated." + name, 4, 8)
    stated = Stated(choice(s["phase"], PHASES, "stated.phase"), s.get("yield_rate"), count(s["n"], "stated.n", 0, 1200) if "n" in s else None, s.get("pv_factor"),
                    money(s["premium"], "stated.premium"), flag(s["verdict"], "stated.verdict"))
    curve = load_curve(r["curve_fixture"]) if "curve_fixture" in r else None
    return Quote(convention, loan, prepay, choice(r.get("yield_rounding", ROUNDINGS[0]), ROUNDINGS, "yield_rounding"), curve, stated)
