from datetime import date

import pytest

from scanner.metrics import (
    annual_growth,
    company_market_cap,
    enterprise_value,
    ev_ebit,
    normalize_name,
    trailing_twelve_months,
)

TODAY = date(2026, 12, 1)


def test_ttm_sums_four_consecutive_quarters():
    q = {"2026-09-30": 10, "2026-06-30": 20, "2026-03-31": 30, "2025-12-31": 40, "2025-09-30": 99}
    a = {"2025-12-31": 80}
    assert trailing_twelve_months(q, a, TODAY) == (100.0, "4Q", "2026-09-30")


def test_ttm_falls_back_to_annual_when_a_quarter_is_missing():
    q = {"2026-09-30": 10, "2026-06-30": None, "2026-03-31": 30, "2025-12-31": 40, "2025-09-30": 5}
    a = {"2025-12-31": 80, "2024-12-31": 70}
    assert trailing_twelve_months(q, a, TODAY) == (80.0, "FY", "2025-12-31")


def test_ttm_ignores_stale_data():
    q = {"2024-09-30": 1, "2024-06-30": 1, "2024-03-31": 1, "2023-12-31": 1}
    a = {"2023-12-31": 4}
    assert trailing_twelve_months(q, a, TODAY) == (None, None, None)


def test_annual_newer_than_quarters_wins():
    q = {"2025-09-30": 1, "2025-06-30": 1, "2025-03-31": 1, "2024-12-31": 1}
    a = {"2025-12-31": 50}
    assert trailing_twelve_months(q, a, date(2026, 3, 1))[1] == "FY"


def test_annual_growth():
    assert annual_growth({"2025-12-31": 120, "2024-12-31": 100}) == pytest.approx(0.2)
    assert annual_growth({"2025-12-31": 120, "2024-12-31": -5}) is None
    assert annual_growth({"2025-12-31": 120}) is None


def test_enterprise_value_and_multiple():
    ev = enterprise_value(1000, total_debt=300, cash=100, minority=50)
    assert ev == 1250
    assert ev_ebit(ev, 125) == 10
    assert ev_ebit(ev, -10) is None
    assert ev_ebit(ev, 0) is None
    assert enterprise_value(1000, None, None, None) == 1000


@pytest.mark.parametrize("a,b", [
    ("Atlas Copco AB (publ)", "ATLAS COPCO AB ser. A"),
    ("Wärtsilä Oyj Abp", "Wartsila Oyj"),
    ("A.P. Møller - Mærsk A/S", "A.P. Moller - Maersk A/S Class B"),
    ("TietoEVRY Oyj", "Tietoevry Corporation"),
])
def test_normalize_name_matches_variants(a, b):
    assert normalize_name(a) == normalize_name(b)


def test_company_market_cap_sums_share_classes():
    # Yahoo gives the whole company at each class's price: 300 shares in total.
    a = {"price": 10.0, "shares": 100, "market_cap": 3000, "turnover": 1}
    b = {"price": 9.0, "shares": 200, "market_cap": 2700, "turnover": 5}
    assert company_market_cap([a, b]) == 10 * 100 + 9 * 200


def test_company_market_cap_values_unlisted_class_at_main_price():
    # Only class B listed: 200 of 300 shares; the 100 unlisted valued at B's price.
    b = {"price": 9.0, "shares": 200, "market_cap": 2700, "turnover": 5}
    assert company_market_cap([b]) == 2700
    c = {"price": 20.0, "shares": 50, "market_cap": 7000, "turnover": 1}
    # B (main) implies 300 shares; listed 250; 50 unlisted at 9.0
    assert company_market_cap([b, c]) == pytest.approx(9 * 200 + 20 * 50 + 50 * 9)


def test_largest_quarter_share_flags_one_off():
    from scanner.metrics import largest_quarter_share
    q = {"2026-09-30": 90, "2026-06-30": 5, "2026-03-31": 3, "2025-12-31": 2, "2025-09-30": 50}
    assert largest_quarter_share(q, "2026-09-30") == pytest.approx(0.9)
    assert largest_quarter_share(q, "2026-06-30") == pytest.approx(50 / 60)
    assert largest_quarter_share(q, None) is None
