"""Read and write sizes and durations the way people type them."""

from __future__ import annotations

import re

_SIZE = re.compile(r"(\d+(?:\.\d+)?)\s*([kmgt]?)i?b?", re.IGNORECASE)
_DURATION = re.compile(r"(\d+(?:\.\d+)?)\s*(ms|s|m|h)?", re.IGNORECASE)
_SECONDS = {"ms": 0.001, "s": 1, "m": 60, "h": 3600}


def parse_size(text: str) -> int:
    """
    Convert a size to bytes. Units are multiples of 1024.

    >>> parse_size("500MB")
    524288000
    >>> parse_size("2g")
    2147483648
    """
    match = _SIZE.fullmatch(text.strip())
    if not match:
        raise ValueError(f"{text!r} is not a size. Try 500MB or 2GB.")
    return int(float(match[1]) * 1024 ** " kmgt".index(match[2].lower() or " "))


def format_size(size: float) -> str:
    """
    >>> format_size(524288000)
    '500 MB'
    """
    for unit in ("B", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def parse_duration(text: str) -> float:
    """
    Convert a duration to seconds.

    >>> parse_duration("1h30m")
    5400.0
    >>> parse_duration("2.5")
    2.5
    """
    text = text.strip()
    total, position = 0.0, 0
    while position < len(text):
        match = _DURATION.match(text, position)
        if not match:
            break
        total += float(match[1]) * _SECONDS[(match[2] or "s").lower()]
        position = match.end()
    if not text or position < len(text):
        raise ValueError(f"{text!r} is not a duration. Try 30s, 5m or 1h30m.")
    return total


def format_duration(seconds: float) -> str:
    """
    >>> format_duration(0.42), format_duration(75), format_duration(7260)
    ('0.4s', '1m 15s', '2h 1m')
    """
    if seconds < 10:
        return f"{seconds:.1f}s"
    if seconds < 60:
        return f"{seconds:.0f}s"
    minutes, rest = divmod(int(seconds), 60)
    if minutes < 60:
        return f"{minutes}m {rest}s"
    return f"{minutes // 60}h {minutes % 60}m"
