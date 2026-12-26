"""Currency conversion with Yahoo FX quotes, cached for one run."""
from __future__ import annotations

import logging

import yfinance as yf

log = logging.getLogger(__name__)

# Minor-unit currencies Yahoo uses for some listings.
_MINOR = {"GBp": ("GBP", 0.01), "GBX": ("GBP", 0.01), "ZAc": ("ZAR", 0.01), "ILA": ("ILS", 0.01)}


class FX:
    def __init__(self) -> None:
        self._rates: dict[tuple[str, str], float] = {}

    def preload(self, currencies: set[str], to: str = "EUR") -> None:
        for c in currencies:
            self.rate(c, to)

    def rate(self, frm: str | None, to: str) -> float | None:
        """How many `to` units one `frm` unit is worth."""
        if not frm or not to:
            return None
        frm_base, frm_mult = _MINOR.get(frm, (frm.upper(), 1.0))
        to_base, to_mult = _MINOR.get(to, (to.upper(), 1.0))
        if frm_base == to_base:
            return frm_mult / to_mult
        key = (frm_base, to_base)
        if key not in self._rates:
            self._rates[key] = self._fetch(frm_base, to_base)
        r = self._rates[key]
        return None if r is None else r * frm_mult / to_mult

    def convert(self, amount: float | None, frm: str | None, to: str) -> float | None:
        if amount is None:
            return None
        r = self.rate(frm, to)
        return None if r is None else amount * r

    @staticmethod
    def _fetch(frm: str, to: str) -> float | None:
        symbol = f"{frm}{to}=X"
        try:
            hist = yf.Ticker(symbol).history(period="5d")
            if not hist.empty:
                return float(hist["Close"].dropna().iloc[-1])
        except Exception as e:  # noqa: BLE001
            log.warning("FX %s failed: %s", symbol, e)
        log.warning("No FX rate for %s", symbol)
        return None
