"""Listed shares of each exchange, from the Yahoo Finance equity screener."""
from __future__ import annotations

import logging
import time
from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

import yfinance as yf
from yfinance import EquityQuery as Q

from .fx import FX
from .metrics import company_market_cap, normalize_name

log = logging.getLogger(__name__)

SECTORS = [
    "Basic Materials", "Communication Services", "Consumer Cyclical", "Consumer Defensive",
    "Energy", "Financial Services", "Healthcare", "Industrials", "Real Estate",
    "Technology", "Utilities",
]
EXCHANGE_NAMES = {"HEL": "Helsinki", "STO": "Tukholma", "OSL": "Oslo", "CPH": "Kööpenhamina"}
EXCHANGE_TZ = {
    "HEL": "Europe/Helsinki", "STO": "Europe/Stockholm",
    "OSL": "Europe/Oslo", "CPH": "Europe/Copenhagen",
}
_PAGE = 250


def _screen(query, offset: int, retries: int = 4) -> dict:
    for attempt in range(retries):
        try:
            return yf.screen(query, size=_PAGE, offset=offset,
                             sortField="intradaymarketcap", sortAsc=False)
        except Exception as e:  # noqa: BLE001
            wait = 5 * 2 ** attempt
            log.warning("Screener failed (%s), retry in %ss", e, wait)
            time.sleep(wait)
    raise RuntimeError("Yahoo screener unavailable")


def fetch_quotes(exchanges: list[str], exclude_sectors: list[str]) -> list[dict]:
    """All equity quotes of the exchanges, tagged with exchange and sector."""
    sectors = [s for s in SECTORS if s not in set(exclude_sectors)]
    out: list[dict] = []
    for ex in exchanges:
        n = 0
        for sector in sectors:
            q = Q("and", [Q("eq", ["exchange", ex]), Q("eq", ["sector", sector])])
            offset = 0
            while True:
                res = _screen(q, offset)
                quotes = res.get("quotes", []) or []
                for x in quotes:
                    x["_exchange"] = ex
                    x["_sector"] = sector
                out.extend(quotes)
                offset += len(quotes)
                if not quotes or offset >= (res.get("total") or 0):
                    break
            n += offset
        log.info("%s: %d shares", ex, n)
    return out


def exchanges_open_today(quotes: list[dict], now: datetime | None = None) -> dict[str, bool]:
    """An exchange traded today if its latest quote time falls on today's local date."""
    result = {}
    by_ex = defaultdict(list)
    for x in quotes:
        if x.get("regularMarketTime"):
            by_ex[x["_exchange"]].append(x["regularMarketTime"])
    for ex, times in by_ex.items():
        tz = ZoneInfo(EXCHANGE_TZ.get(ex, "Europe/Stockholm"))
        today = (now or datetime.now(tz)).astimezone(tz).date()
        latest = datetime.fromtimestamp(max(times), tz).date()
        result[ex] = latest == today
    return result


def build_companies(quotes: list[dict], fx: FX) -> list[dict]:
    """Merge share classes into companies and keep one listing per company.

    Classes on the same exchange are summed for market cap. A company listed on
    several exchanges (e.g. Helsinki and Stockholm) keeps only the listing with
    the highest turnover.
    """
    fx.preload({x.get("currency") for x in quotes if x.get("currency")})

    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for x in quotes:
        name = x.get("longName") or x.get("shortName")
        key = normalize_name(name)
        price = x.get("regularMarketPrice")
        if not key or not price:
            continue
        vol = x.get("averageDailyVolume3Month") or 0
        x["_turnover_eur"] = fx.convert(vol * price, x.get("currency"), "EUR") or 0.0
        groups[(key, x["_exchange"])].append(x)

    listings = []
    for (key, ex), classes in groups.items():
        main = max(classes, key=lambda c: c["_turnover_eur"])
        mcap = company_market_cap([
            {"price": c.get("regularMarketPrice"), "shares": c.get("sharesOutstanding"),
             "market_cap": c.get("marketCap"), "turnover": c["_turnover_eur"]}
            for c in classes
        ])
        if not mcap:
            continue
        listings.append({
            "key": key,
            "symbol": main["symbol"],
            "symbols": sorted(c["symbol"] for c in classes),
            "name": main.get("longName") or main.get("shortName"),
            "exchange": ex,
            "sector": main["_sector"],
            "currency": main.get("currency"),
            "financial_currency": main.get("financialCurrency") or main.get("currency"),
            "price": main.get("regularMarketPrice"),
            "market_cap": mcap,
            "market_cap_eur": fx.convert(mcap, main.get("currency"), "EUR"),
            "turnover_eur": sum(c["_turnover_eur"] for c in classes),
            "earnings_ts": max((c.get("earningsTimestamp") or 0) for c in classes) or None,
            "quote_time": main.get("regularMarketTime"),
        })

    best: dict[str, dict] = {}
    for c in listings:
        if c["key"] not in best or c["turnover_eur"] > best[c["key"]]["turnover_eur"]:
            best[c["key"]] = c
    return sorted(best.values(), key=lambda c: -(c["market_cap_eur"] or 0))
