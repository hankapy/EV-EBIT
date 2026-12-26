"""Financial statement data per company, cached on disk between runs.

Prices change every day, but EBIT and the balance sheet only change when a
company reports. The cache keeps each company's figures until they are older
than `max_age_days` or the company has published a report since they were fetched.
"""
from __future__ import annotations

import json
import logging
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import yfinance as yf

from .metrics import annual_growth, largest_quarter_share, trailing_twelve_months

log = logging.getLogger(__name__)

_DEBT_ROWS = ["Total Debt"]
_CASH_ROWS = ["Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents"]
_MINORITY_ROWS = ["Minority Interest"]
_REVENUE_ROWS = ["Total Revenue", "Operating Revenue"]


def _row(df: pd.DataFrame | None, names: list[str]) -> dict:
    """First matching statement row as {period_end: value}, without empty values."""
    if df is None or df.empty:
        return {}
    for n in names:
        if n in df.index:
            s = df.loc[n]
            vals = {str(k)[:10]: float(v) for k, v in s.items() if pd.notna(v)}
            if vals:
                return vals
    return {}


def _latest(series: dict) -> tuple[float | None, str | None]:
    if not series:
        return None, None
    d = max(series)
    return series[d], d


def fetch_one(symbol: str, ebit_rows: list[str]) -> dict:
    """Download statements for one symbol and reduce them to the figures we use."""
    t = yf.Ticker(symbol)
    qi = t.quarterly_income_stmt
    ai = t.income_stmt
    if (qi is None or qi.empty) and (ai is None or ai.empty):
        raise ValueError("no income statement data")
    qb = t.quarterly_balance_sheet

    ebit_q, ebit_a = _row(qi, ebit_rows), _row(ai, ebit_rows)
    rev_q, rev_a = _row(qi, _REVENUE_ROWS), _row(ai, _REVENUE_ROWS)
    ebit, ebit_src, ebit_end = trailing_twelve_months(ebit_q, ebit_a)
    revenue, _, _ = trailing_twelve_months(rev_q, rev_a)

    debt_s, cash_s, min_s = _row(qb, _DEBT_ROWS), _row(qb, _CASH_ROWS), _row(qb, _MINORITY_ROWS)
    if not debt_s and not cash_s:  # no quarterly balance sheet: use the annual one
        ab = t.balance_sheet
        debt_s, cash_s, min_s = _row(ab, _DEBT_ROWS), _row(ab, _CASH_ROWS), _row(ab, _MINORITY_ROWS)
    debt, bal_date = _latest(debt_s)
    cash, cash_date = _latest(cash_s)
    # Use the minority interest of the same balance sheet date when available.
    minority = min_s.get(bal_date or cash_date) if min_s else None

    return {
        "ebit_ttm": ebit,
        "ebit_source": ebit_src,
        "ebit_period_end": ebit_end,
        "ebit_growth": annual_growth(ebit_a),
        "ebit_max_quarter_share": largest_quarter_share(ebit_q, ebit_end) if ebit_src == "4Q" else None,
        "revenue_ttm": revenue,
        "total_debt": debt,
        "cash": cash,
        "minority_interest": minority,
        "balance_date": bal_date or cash_date,
        "has_balance_sheet": bool(debt_s or cash_s),
    }


class FundamentalsCache:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.data: dict[str, dict] = {}
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        clean = {k: {kk: (None if isinstance(vv, float) and math.isnan(vv) else vv)
                     for kk, vv in v.items()} for k, v in sorted(self.data.items())}
        self.path.write_text(json.dumps(clean, indent=1, ensure_ascii=False), encoding="utf-8")

    def needs_refresh(self, symbol: str, earnings_ts: int | None, max_age_days: int,
                      after_earnings: bool, now: float | None = None) -> bool:
        now = now or time.time()
        rec = self.data.get(symbol)
        if not rec or "fetched_at" not in rec:
            return True
        fetched = rec["fetched_at"]
        if rec.get("error"):  # failed earlier: retry after a few days
            return now - fetched > 3 * 86400
        if now - fetched > max_age_days * 86400:
            return True
        if after_earnings and earnings_ts and fetched < earnings_ts <= now:
            # Yahoo needs a few days to process a new report.
            return now - earnings_ts > 2 * 86400
        return False

    def refresh(self, companies: list[dict], cfg: dict) -> int:
        """Fetch statements for companies whose cached data is missing or out of date."""
        todo = [c for c in companies if self.needs_refresh(
            c["symbol"], c.get("earnings_ts"), cfg["max_age_days"], cfg["refresh_after_earnings"])]
        # Missing data first, then the oldest.
        todo.sort(key=lambda c: self.data.get(c["symbol"], {}).get("fetched_at", 0))
        todo = todo[: cfg["max_refresh_per_run"]]
        log.info("Refreshing statements for %d companies", len(todo))
        if not todo:
            return 0

        lock = threading.Lock()
        stop = threading.Event()
        done = 0

        def work(c: dict) -> None:
            nonlocal done
            if stop.is_set():
                return
            for attempt in range(3):
                try:
                    rec = fetch_one(c["symbol"], cfg["ebit_rows"])
                    rec["error"] = None
                    break
                except Exception as e:  # noqa: BLE001
                    msg = str(e)
                    if "Rate" in type(e).__name__ or "Too Many" in msg:
                        time.sleep(30 * (attempt + 1))
                        continue
                    rec = {"error": msg[:200]}
                    break
            else:
                log.warning("Rate limited by Yahoo, stopping refresh for this run")
                stop.set()
                return
            rec["fetched_at"] = int(time.time())
            rec["financial_currency"] = c.get("financial_currency")
            with lock:
                self.data[c["symbol"]] = rec
                done += 1
                if done % 100 == 0:
                    log.info("  %d / %d", done, len(todo))
                    self.save()

        with ThreadPoolExecutor(max_workers=cfg["workers"]) as pool:
            for f in as_completed([pool.submit(work, c) for c in todo]):
                f.result()
        self.save()
        return done


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
