"""The currencies the platform tracks money in (PRD section 72).

One list, used by every place that accepts a currency. Free text let "ngn",
"NAIRA" and "NGN" become three currencies, and because totals are kept per
currency and never added across them (ADR 0005), a typo quietly split one
customer's revenue into rows that never meet.

Amounts are stored as integer minor units with two decimal places for every
currency here, including those with none in daily use (UGX, RWF, XOF). One rule
means no code path has to know which currency is the odd one; the screen
rounds for display.
"""

from __future__ import annotations

SUPPORTED_CURRENCIES: dict[str, str] = {
    "NGN": "Nigerian naira",
    "KES": "Kenyan shilling",
    "GHS": "Ghanaian cedi",
    "ZAR": "South African rand",
    "EGP": "Egyptian pound",
    "RWF": "Rwandan franc",
    "UGX": "Ugandan shilling",
    "TZS": "Tanzanian shilling",
    "XOF": "West African CFA franc",
    "USD": "US dollar",
    "EUR": "Euro",
    "GBP": "Pound sterling",
}


class UnsupportedCurrency(ValueError):
    """The code is not one the platform keeps books in."""


def normalize_currency(value: str | None, *, default: str = "") -> str:
    """Return the upper-case code, or raise ``UnsupportedCurrency``.

    An empty value returns ``default`` so callers decide whether a missing
    currency is an error; a present but unknown one always is.
    """
    code = (value or "").strip().upper()
    if not code:
        return default
    if code not in SUPPORTED_CURRENCIES:
        raise UnsupportedCurrency(
            f"{code} is not supported. Use one of: {', '.join(SUPPORTED_CURRENCIES)}."
        )
    return code
