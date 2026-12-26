"""Pure calculation helpers: no network access, easy to test."""
from __future__ import annotations

import math
import re
import unicodedata
from datetime import date, datetime

# A gap between two consecutive quarterly reports, in days.
_QUARTER_GAP = (75, 105)
# The newest quarter used for a trailing-twelve-month figure may be at most this old.
_MAX_TTM_AGE_DAYS = 200
_MAX_ANNUAL_AGE_DAYS = 550


def _is_num(x) -> bool:
    return x is not None and isinstance(x, (int, float)) and not math.isnan(x)


def _to_date(d) -> date:
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, date):
        return d
    return date.fromisoformat(str(d)[:10])


def trailing_twelve_months(
    quarterly: dict, annual: dict, today: date | None = None
) -> tuple[float | None, str | None, str | None]:
    """Best available 12-month figure.

    quarterly / annual: {period_end_date: value}.
    Returns (value, source, period_end) where source is "4Q" or "FY".
    The sum of the four newest consecutive quarters wins when it is at least as
    recent as the latest annual figure; otherwise the latest annual figure is used.
    """
    today = today or date.today()
    q = sorted(((_to_date(d), v) for d, v in quarterly.items() if _is_num(v)), reverse=True)
    a = sorted(((_to_date(d), v) for d, v in annual.items() if _is_num(v)), reverse=True)

    ttm = None
    if len(q) >= 4:
        last4 = q[:4]
        gaps = [(last4[i][0] - last4[i + 1][0]).days for i in range(3)]
        if all(_QUARTER_GAP[0] <= g <= _QUARTER_GAP[1] for g in gaps):
            if (today - last4[0][0]).days <= _MAX_TTM_AGE_DAYS:
                ttm = (sum(v for _, v in last4), "4Q", last4[0][0])

    fy = None
    if a and (today - a[0][0]).days <= _MAX_ANNUAL_AGE_DAYS:
        fy = (a[0][1], "FY", a[0][0])

    best = None
    if ttm and (not fy or ttm[2] >= fy[2]):
        best = ttm
    elif fy:
        best = fy
    if not best:
        return None, None, None
    return float(best[0]), best[1], best[2].isoformat()


def largest_quarter_share(quarterly: dict, period_end: str | None) -> float | None:
    """Share of the biggest single quarter in the four quarters ending at period_end.

    A value near 1 means one quarter carries the whole year: often a one-off gain.
    """
    if not period_end:
        return None
    end = _to_date(period_end)
    q = sorted(((_to_date(d), v) for d, v in quarterly.items() if _is_num(v) and _to_date(d) <= end),
               reverse=True)[:4]
    total = sum(v for _, v in q)
    if len(q) < 4 or total <= 0:
        return None
    return max(v for _, v in q) / total


def annual_growth(annual: dict) -> float | None:
    """Change of the latest annual value vs. the year before (needs a positive base)."""
    a = sorted(((_to_date(d), v) for d, v in annual.items() if _is_num(v)), reverse=True)
    if len(a) < 2 or a[1][1] <= 0:
        return None
    return a[0][1] / a[1][1] - 1.0


def enterprise_value(
    market_cap: float, total_debt: float | None, cash: float | None, minority: float | None
) -> float:
    """EV = market cap + interest-bearing debt (incl. leases) + minority interest - cash."""
    return market_cap + (total_debt or 0.0) + (minority or 0.0) - (cash or 0.0)


def ev_ebit(ev: float, ebit: float | None) -> float | None:
    """EV/EBIT. Undefined (None) when EBIT is zero or negative."""
    if not _is_num(ebit) or ebit <= 0:
        return None
    return ev / ebit


_SUFFIXES = {
    "oyj", "abp", "ab", "publ", "asa", "as", "a/s", "plc", "ltd", "limited", "sa",
    "se", "nv", "inc", "corp", "corporation", "group", "holding", "holdings",
    "ser", "series", "class", "a", "b", "c", "k", "r", "pref", "sdb", "dkk", "eur", "sek",
}


_TRANSLIT = str.maketrans({"ø": "o", "Ø": "O", "æ": "ae", "Æ": "AE", "œ": "oe", "ß": "ss"})


def normalize_name(name: str | None) -> str:
    """Company key used to merge share classes and cross listings.

    "Atlas Copco AB (publ)" and "ATLAS COPCO AB ser. B" both give "atlas copco".
    """
    if not name:
        return ""
    s = name.translate(_TRANSLIT)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = s.replace("a/s", " ")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    words = s.split()
    while words and words[-1] in _SUFFIXES:
        words.pop()
    words = [w for w in words if w not in {"publ", "oyj", "abp", "asa", "ab"}]
    return " ".join(words)


def company_market_cap(classes: list[dict]) -> float | None:
    """Market cap of a company listed with several share classes.

    Each item: {"price", "shares", "market_cap", "turnover"} for one class.
    Yahoo reports for every class the *whole company* valued at that class's price.
    Listed classes are valued at their own prices; shares of unlisted classes
    (implied by Yahoo's total) are valued at the most traded class's price.
    """
    classes = [c for c in classes if _is_num(c.get("price")) and c["price"] > 0]
    if not classes:
        return None
    main = max(classes, key=lambda c: c.get("turnover") or 0)
    if len(classes) == 1 or not all(_is_num(c.get("shares")) for c in classes):
        return main.get("market_cap")
    listed_value = sum(c["price"] * c["shares"] for c in classes)
    listed_shares = sum(c["shares"] for c in classes)
    if _is_num(main.get("market_cap")):
        implied_total = main["market_cap"] / main["price"]
        unlisted = max(implied_total - listed_shares, 0.0)
        # Guard against bad share counts: unlisted can't dwarf the listed shares.
        if unlisted > listed_shares * 3:
            return main["market_cap"]
        listed_value += unlisted * main["price"]
    return listed_value
