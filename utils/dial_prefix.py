"""Dial-time customer number prefix helpers."""

from __future__ import annotations

from typing import Optional


def digits_only(value: Optional[str]) -> str:
    return "".join(ch for ch in str(value or "") if ch.isdigit())


def normalize_add_digits(value: Optional[str]) -> Optional[str]:
    raw = str(value or "").strip()
    if not raw:
        return None
    digits = digits_only(raw)
    return digits or None


def apply_add_digits(to_number: str, add_digits: Optional[str]) -> str:
    """Prepend route add_digits to the customer number when configured."""
    prefix = normalize_add_digits(add_digits)
    if not prefix:
        return to_number
    destination = digits_only(to_number)
    if not destination:
        return to_number
    return f"{prefix}{destination}"
