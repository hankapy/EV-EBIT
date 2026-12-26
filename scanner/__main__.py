"""Run the scan: python -m scanner [--force] [--no-refresh] [--limit N]"""
from __future__ import annotations

import argparse
import logging
import sys
import tomllib
from pathlib import Path

from .fundamentals import FundamentalsCache, utc_now_iso
from .fx import FX
from .report import evaluate, screen, today_iso, write_reports
from .site import write_site_data
from .universe import build_companies, exchanges_open_today, fetch_quotes

log = logging.getLogger("scanner")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Nordic EV/EBIT scanner")
    ap.add_argument("--config", default="config.toml")
    ap.add_argument("--force", action="store_true", help="run even if no exchange traded today")
    ap.add_argument("--no-refresh", action="store_true", help="use cached statements only")
    ap.add_argument("--limit", type=int, help="only the N largest companies (for testing)")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    cfg = tomllib.loads(Path(args.config).read_text(encoding="utf-8"))
    u = cfg["universe"]

    quotes = fetch_quotes(u["exchanges"], u["exclude_sectors"])
    open_today = exchanges_open_today(quotes)
    log.info("Traded today: %s", open_today)
    if not any(open_today.values()) and not args.force:
        log.info("No exchange traded today (holiday or weekend), nothing to do")
        return 0

    fx = FX()
    companies = build_companies(quotes, fx)
    companies = [
        c for c in companies
        if (c["market_cap_eur"] or 0) >= u["min_market_cap_eur"]
        and c["turnover_eur"] >= u["min_avg_daily_turnover_eur"]
    ]
    if args.limit:
        companies = companies[: args.limit]
    log.info("%d companies after size and liquidity filters", len(companies))

    cache = FundamentalsCache(cfg["output"]["cache_file"])
    if not args.no_refresh:
        cache.refresh(companies, cfg["fundamentals"])

    all_df = evaluate(companies, cache.data, fx)
    picks = screen(all_df, cfg["screen"])
    meta = {"date": today_iso(), "updated": utc_now_iso(),
            "open": open_today, "universe": len(companies)}
    path, new = write_reports(all_df, picks, cfg, meta)
    write_site_data(all_df, picks, new, cfg, meta)
    log.info("%d candidates, report written to %s", len(picks), path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
