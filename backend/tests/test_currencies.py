"""Money is only kept in currencies the platform lists (PRD section 72)."""

import pytest

from apps.common.currencies import (
    SUPPORTED_CURRENCIES,
    UnsupportedCurrency,
    normalize_currency,
)


def test_the_prd_currencies_are_all_supported():
    expected = {"NGN", "KES", "GHS", "ZAR", "EGP", "RWF", "UGX", "TZS", "XOF", "USD", "EUR", "GBP"}
    assert set(SUPPORTED_CURRENCIES) == expected


def test_a_code_is_upper_cased_and_trimmed():
    assert normalize_currency(" ngn ") == "NGN"


def test_an_empty_value_returns_the_default():
    assert normalize_currency("", default="USD") == "USD"
    assert normalize_currency(None) == ""


@pytest.mark.parametrize("bad", ["NAIRA", "XXX", "N", "US"])
def test_an_unknown_code_is_refused(bad):
    with pytest.raises(UnsupportedCurrency):
        normalize_currency(bad)
