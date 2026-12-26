"""Small shared helpers for SereneSoft Utilities."""

from __future__ import annotations

SUFFIXES = ("B", "KB", "MB", "GB", "TB", "PB")


def human_size(num_bytes: float) -> str:
    """Format a byte count as a short human readable string."""
    value = float(num_bytes)
    for suffix in SUFFIXES:
        if value < 1024 or suffix == SUFFIXES[-1]:
            if suffix == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {suffix}"
        value /= 1024
    return f"{value:.1f} PB"
