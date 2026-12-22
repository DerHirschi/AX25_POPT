"""
Small checks for config values read from a file or an import (they may hold anything).
Tk-free; imports nothing from PoPT.
"""


def int_in(value, low: int, high: int, default: int) -> int:
    """ int within low..high; out of range is clamped, no number (or bool) gives the default """
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return min(max(number, low), high)
