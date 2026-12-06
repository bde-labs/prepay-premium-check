from decimal import Decimal
from typing import List

from .model import Finding, Quote, places_of
from .rules import (HUNDRED, TABLES, fmt, loan_year, months_left, phase_of, premium_for, q, step_percent, yield_for)

PD, LY, YP, GR, VD = "phase-and-dates", "lookback-and-yield", "ym-premium", "graduated", "verdict"


def word(b: bool) -> str:
    return "true" if b else "false"


def evaluate(p: Quote) -> List[Finding]:
    s = p.stated
    out: List[Finding] = []
    bad = 0

    def info(check: str, text: str) -> None:
        out.append(Finding(check, "info", text))

    def mismatch(check: str, text: str) -> None:
        nonlocal bad
        bad += 1
        out.append(Finding(check, "error", text))

    ph = phase_of(p)
    info(PD, "%s: prepayment %s is in phase %s" % (p.convention, p.prepay.day.isoformat(), ph.name))
    for note in ph.notes:
        info(PD, note)
    if s.phase != ph.name:
        mismatch(PD, "phase: expected %s, stated %s" % (ph.name, s.phase))
    principal = p.prepay.principal
    expected = Decimal(0)
    pv_ok = ph.name == "ym"
    if ph.name == "graduated":
        years = loan_year(p.loan.note, p.prepay.day)
        pct = step_percent(p, years)
        expected = q(principal * pct / HUNDRED, 2)
        info(GR, "Loan Year %d of the %d year table: %d percent of %s is %s" % (years, p.loan.term, pct, fmt(principal), fmt(expected)))
        if s.premium != expected:
            others = [k + 1 for k, v in enumerate(TABLES[p.convention][p.loan.term]) if q(principal * v / HUNDRED, 2) == s.premium]
            hint = "; the stated amount is the Loan Year %d step" % others[0] if others else ""
            mismatch(GR, "premium: expected %s, stated %s%s" % (fmt(expected), fmt(s.premium), hint))
    elif ph.name == "one_percent":
        expected = q(principal / HUNDRED, 2)
        info(YP, "1 percent of %s is %s" % (fmt(principal), fmt(expected)))
        if s.premium != expected:
            mismatch(YP, "premium: expected %s, stated %s" % (fmt(expected), fmt(s.premium)))
    elif ph.name == "ym":
        n, notes = months_left(p)
        for note in notes:
            info(LY, note)
        y = yield_for(p, n)
        for note in y.notes:
            info(LY, note)
        info(LY, "months remaining n = %d" % n)
        if s.n is not None and s.n != n:
            mismatch(LY, "n: expected %d, stated %d" % (n, s.n))
        if s.yield_rate is not None and q(y.value, places_of(s.yield_rate)) != Decimal(s.yield_rate):
            mismatch(LY, "yield_rate: expected %s, stated %s" % (fmt(y.value, places_of(s.yield_rate)), s.yield_rate))
        pr = premium_for(p, y.value, n)
        expected = pr.amount
        info(YP, "rate gap %s, present value factor %s, formula premium %s, 1 percent floor %s%s" % (fmt(pr.gap, 6), fmt(pr.pv, 6), fmt(pr.formula), fmt(pr.floor), " (the floor binds)" if pr.formula < pr.floor else ""))
        if p.convention == "fannie_6104_01_0520":
            other = "decimal" if p.rounding == "percent" else "percent"
            alt = premium_for(p._replace(rounding=other), yield_for(p._replace(rounding=other), n).value, n)
            info(YP, "reading the 3 decimal rounding on the %s instead gives %s" % (other, fmt(alt.amount)))
        else:
            alt = premium_for(p, q(y.raw, 2), n)
            info(YP, "reading the yield to 2 decimals (%s percent) instead gives %s" % (fmt(q(y.raw, 2), 2), fmt(alt.amount)))
        if s.pv_factor is not None and q(pr.pv, places_of(s.pv_factor)) != Decimal(s.pv_factor):
            mismatch(YP, "pv_factor: expected %s, stated %s" % (fmt(pr.pv, places_of(s.pv_factor)), s.pv_factor))
        if s.premium != expected:
            mismatch(YP, "premium: expected %s, stated %s" % (fmt(expected), fmt(s.premium)))
    else:
        info(PD, "premium is 0.00")
        if s.premium != 0:
            mismatch(PD, "premium: expected 0.00, stated %s" % fmt(s.premium))
    if not pv_ok:
        for name, value in (("yield_rate", s.yield_rate), ("n", s.n), ("pv_factor", s.pv_factor)):
            if value is not None:
                mismatch(PD, "%s: not applicable in phase %s" % (name, ph.name))
    verdict = bad == 0
    info(VD, "the stated quote %s the recomputed premium %s" % ("matches" if verdict else "does not match", fmt(expected)))
    if s.verdict != verdict:
        out.append(Finding(VD, "error", "verdict: expected %s, stated %s" % (word(verdict), word(s.verdict))))
    return out
