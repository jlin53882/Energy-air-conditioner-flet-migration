"""Human-readable engineering numbers; never use these strings as numeric inputs."""

from __future__ import annotations

import re

_SUPERSCRIPT = str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")
_EXPONENT = re.compile(r"(?<![\w.])([+-]?(?:\d+(?:\.\d*)?|\.\d+))[eE]([+-]?\d+)(?![\w.])", re.ASCII)


def display_scientific(text: str) -> str:
    """Convert scientific notation in presentation text, retaining mantissa precision."""
    return _EXPONENT.sub(
        lambda match: f"{match[1]} × 10{str(int(match[2])).translate(_SUPERSCRIPT)}",
        text,
    )


def display_number(value: float, spec: str = "g") -> str:
    """Format with Python's existing precision/sign rules and a typographic exponent."""
    return display_scientific(format(value, spec))
