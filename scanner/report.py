"""Combine prices and statements into EV/EBIT figures and write the reports."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from .fx import FX
from .metrics import enterprise_value, ev_ebit
from .universe import EXCHANGE_NAMES


def evaluate(companies: list[dict], cache: dict, fx: FX) -> pd.DataFrame:
    rows = []
    for c in companies:
        f = cache.get(c["symbol"], {})
        if not f or f.get("error") or f.get("ebit_ttm") is None:
            continue
        # Statements may be in another currency than the share price (e.g. USD at Oslo).
        r = fx.rate(f.get("financial_currency") or c["financial_currency"], c["currency"])
        if r is None:
            continue
        conv = lambda v: None if v is None else v * r  # noqa: E731
        ebit = conv(f["ebit_ttm"])
        debt, cash, minority = conv(f.get("total_debt")), conv(f.get("cash")), conv(f.get("minority_interest"))
        revenue = conv(f.get("revenue_ttm"))
        ev = enterprise_value(c["market_cap"], debt, cash, minority)
        to_eur = fx.rate(c["currency"], "EUR") or float("nan")
        net_debt = (debt or 0.0) - (cash or 0.0)
        margin = (ebit / revenue) if revenue and revenue > 0 else None
        warnings = []
        if (f.get("ebit_max_quarter_share") or 0) > 0.6:
            warnings.append("one_quarter")
        if margin is not None and margin > 0.5:
            warnings.append("high_margin")
        rows.append({
            "name": c["name"],
            "symbol": c["symbol"],
            "exchange": c["exchange"],
            "sector": c["sector"],
            "currency": c["currency"],
            "price": c["price"],
            "market_cap_meur": c["market_cap"] * to_eur / 1e6,
            "ev_meur": ev * to_eur / 1e6,
            "ebit_meur": ebit * to_eur / 1e6,
            "revenue_meur": None if revenue is None else revenue * to_eur / 1e6,
            "ev_ebit": ev_ebit(ev, ebit),
            "ebit_margin": margin,
            "net_debt_to_ebit": (net_debt / ebit) if ebit and ebit > 0 else None,
            "ebit_growth": f.get("ebit_growth"),
            "ebit_source": f.get("ebit_source"),
            "ebit_period_end": f.get("ebit_period_end"),
            "balance_date": f.get("balance_date"),
            "turnover_keur": c["turnover_eur"] / 1e3,
            "share_classes": " ".join(c["symbols"]),
            "no_balance_sheet": not f.get("has_balance_sheet", True),
            "warnings": " ".join(warnings),
        })
    return pd.DataFrame(rows)


def screen(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Undervalued candidates: low EV/EBIT, profitable, not over-indebted, EBIT not collapsing."""
    if df.empty:
        return df
    m = (
        df["ev_ebit"].notna()
        & (df["ev_ebit"] > 0)
        & (df["ev_ebit"] <= cfg["max_ev_ebit"])
        & (df["ebit_margin"].fillna(0) >= cfg["min_ebit_margin"])
        & (df["net_debt_to_ebit"] <= cfg["max_net_debt_to_ebit"])
        & (df["ebit_growth"].isna() | (df["ebit_growth"] >= cfg["min_ebit_growth"]))
        & ~df["no_balance_sheet"]
    )
    return df[m].sort_values("ev_ebit").reset_index(drop=True)


def _fmt_table(df: pd.DataFrame, new: set[str]) -> str:
    head = ("| # | Yhtiö | Tunnus | Pörssi | Toimiala | Mcap M€ | EV M€ | EBIT M€ | **EV/EBIT** "
            "| EBIT-% | Nettovelka/EBIT | EBIT-kasvu | |\n"
            "|--:|---|---|---|---|--:|--:|--:|--:|--:|--:|--:|---|\n")
    pct = lambda v: "–" if pd.isna(v) else f"{v * 100:.0f} %"  # noqa: E731
    num = lambda v, d=0: "–" if pd.isna(v) else f"{v:,.{d}f}".replace(",", " ")  # noqa: E731
    lines = []
    for i, r in enumerate(df.itertuples(), 1):
        tag = "🆕" if r.symbol in new else ""
        if r.ebit_source == "FY":
            tag += " ᶠʸ"
        if isinstance(r.warnings, str) and r.warnings:
            tag += " ⚠️"
        lines.append(
            f"| {i} | {r.name} | [{r.symbol}](https://finance.yahoo.com/quote/{r.symbol}) "
            f"| {EXCHANGE_NAMES.get(r.exchange, r.exchange)} | {r.sector} "
            f"| {num(r.market_cap_meur)} | {num(r.ev_meur)} | {num(r.ebit_meur, 1)} "
            f"| **{r.ev_ebit:.1f}** | {pct(r.ebit_margin)} | {r.net_debt_to_ebit:.1f} "
            f"| {pct(r.ebit_growth)} | {tag.strip()} |"
        )
    return head + "\n".join(lines) + "\n"


def write_reports(all_df: pd.DataFrame, picks: pd.DataFrame, cfg: dict,
                  meta: dict) -> tuple[Path, set[str]]:
    """Write Markdown and CSV reports. Returns the report path and the symbols new on the list."""
    out = Path(cfg["output"]["dir"])
    (out / "history").mkdir(parents=True, exist_ok=True)
    day = meta["date"]

    prev_file = out / "candidates.csv"
    prev = set(pd.read_csv(prev_file)["symbol"]) if prev_file.exists() else set()
    new = set(picks["symbol"]) - prev if prev else set()

    all_df.sort_values("ev_ebit", na_position="last").to_csv(
        out / "all_companies.csv", index=False, float_format="%.4g")
    picks.to_csv(prev_file, index=False, float_format="%.4g")
    picks.to_csv(out / "history" / f"{day}.csv", index=False, float_format="%.4g")

    s = cfg["screen"]
    open_ex = ", ".join(EXCHANGE_NAMES[e] for e, o in meta["open"].items() if o) or "–"
    md = [
        f"# EV/EBIT-skanneri – {day}\n",
        f"Päivitetty {meta['updated']}. Auki tänään: {open_ex}.\n",
        f"Yhtiöitä seurannassa {meta['universe']}, joista EV/EBIT laskettu {len(all_df)} yhtiölle. "
        f"Suodattimet läpäisi **{len(picks)}** yhtiötä.\n",
        f"**Suodattimet:** 0 < EV/EBIT ≤ {s['max_ev_ebit']}, EBIT-marginaali ≥ "
        f"{s['min_ebit_margin'] * 100:.0f} %, nettovelka/EBIT ≤ {s['max_net_debt_to_ebit']}, "
        f"EBIT-muutos edellisvuodesta ≥ {s['min_ebit_growth'] * 100:.0f} %, "
        f"markkina-arvo ≥ {cfg['universe']['min_market_cap_eur'] / 1e6:.0f} M€. "
        f"Rahoitusala ei mukana.\n",
        "🆕 = uusi listalla edelliseen ajoon verrattuna · ᶠʸ = EBIT viimeisestä tilikaudesta "
        "(ei neljää peräkkäistä kvartaalia saatavilla) · ⚠️ = tarkista: yksi kvartaali on yli 60 % "
        "vuoden EBITistä (kertaerä?) tai EBIT-marginaali on yli 50 %\n",
        f"## Top {s['top_n']} – kaikki pörssit\n",
        _fmt_table(picks.head(s["top_n"]), new),
    ]
    for ex in cfg["universe"]["exchanges"]:
        sub = picks[picks["exchange"] == ex].head(s["top_n_per_exchange"])
        md.append(f"## {EXCHANGE_NAMES.get(ex, ex)}\n")
        md.append(_fmt_table(sub, new) if not sub.empty else "_Ei yhtiöitä suodattimien läpi._\n")
    md.append(
        "\n---\n_Data: Yahoo Finance. Luvut ovat automaattisesti laskettuja ja voivat sisältää "
        "virheitä (esim. kertaerät, osakelajit, valuutat). Tarkista aina yhtiön omista "
        "raporteista. Ei sijoitussuositus._\n"
    )
    path = out / "latest.md"
    path.write_text("\n".join(md), encoding="utf-8")
    return path, new


def today_iso() -> str:
    return date.today().isoformat()
