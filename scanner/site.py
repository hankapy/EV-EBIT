"""Data files for the GitHub Pages app in docs/."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd

_HISTORY_DAYS = 400  # keep about a year and a half of daily EV/EBIT values


def _clean(v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    if isinstance(v, float):
        return float(f"{v:.4g}") if abs(v) < 1e4 else round(v)
    if hasattr(v, "item"):  # numpy scalar
        return _clean(v.item())
    return v


def _days_on_list(history_dir: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    for f in sorted(history_dir.glob("*.csv")):
        try:
            for s in pd.read_csv(f, usecols=["symbol"])["symbol"]:
                counts[s] = counts.get(s, 0) + 1
        except (ValueError, KeyError, pd.errors.EmptyDataError):
            continue
    return counts


def _update_history(path: Path, day: str, all_df: pd.DataFrame) -> None:
    """{dates: [...], series: {symbol: [ev_ebit per date]}}, one symbol per line."""
    hist = {"dates": [], "series": {}}
    if path.exists():
        hist = json.loads(path.read_text(encoding="utf-8"))
    dates, series = hist["dates"], hist["series"]
    if day in dates:  # re-run on the same day replaces that day's values
        i = dates.index(day)
        dates.pop(i)
        for v in series.values():
            if len(v) > i:
                v.pop(i)
    dates.append(day)
    n = len(dates)
    today = {r.symbol: _clean(r.ev_ebit) for r in all_df.itertuples()}
    for sym in set(series) | set(today):
        v = series.setdefault(sym, [])
        v.extend([None] * (n - 1 - len(v)))
        v.append(today.get(sym))
    if n > _HISTORY_DAYS:
        cut = n - _HISTORY_DAYS
        dates[:] = dates[cut:]
        for sym in list(series):
            series[sym] = series[sym][cut:]
    series = {s: v for s, v in series.items() if any(x is not None for x in v)}

    lines = ["{", f' "dates": {json.dumps(dates)},', ' "series": {']
    items = sorted(series.items())
    for i, (s, v) in enumerate(items):
        comma = "," if i < len(items) - 1 else ""
        lines.append(f"  {json.dumps(s)}: {json.dumps(v)}{comma}")
    lines += [" }", "}"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_site_data(all_df: pd.DataFrame, picks: pd.DataFrame, new: set[str],
                    cfg: dict, meta: dict) -> Path:
    out = Path("docs/data")
    out.mkdir(parents=True, exist_ok=True)
    days = _days_on_list(Path(cfg["output"]["dir"]) / "history")
    pick_set = set(picks["symbol"]) if not picks.empty else set()

    companies = []
    for r in all_df.to_dict("records"):
        rec = {k: _clean(v) for k, v in r.items()}
        rec["warnings"] = rec.get("warnings") or ""
        rec["pick"] = r["symbol"] in pick_set
        rec["new"] = r["symbol"] in new
        rec["days_on_list"] = days.get(r["symbol"], 0)
        companies.append(rec)

    s, u = cfg["screen"], cfg["universe"]
    doc = {
        "meta": {
            "date": meta["date"],
            "updated": meta["updated"],
            "open": meta["open"],
            "universe": meta["universe"],
            "evaluated": len(all_df),
            "picks": len(picks),
            "defaults": {
                "max_ev_ebit": s["max_ev_ebit"],
                "min_ebit_margin": s["min_ebit_margin"],
                "max_net_debt_to_ebit": s["max_net_debt_to_ebit"],
                "min_ebit_growth": s["min_ebit_growth"],
                "min_market_cap_meur": u["min_market_cap_eur"] / 1e6,
            },
        },
        "companies": companies,
    }
    path = out / "latest.json"
    path.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    _update_history(out / "history.json", meta["date"], all_df)
    return path
