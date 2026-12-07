"""Name normalisation shared by the quality tools."""

from __future__ import annotations

import re
import unicodedata

_CLUB_NOISE = {
    "fc", "cf", "afc", "ac", "as", "ssc", "cd", "rc", "sl", "sk", "fk", "nk",
    "club", "de", "the", "calcio", "1909", "1899", "1900", "1901", "1907", "1913",
    "osc", "losc", "ogc", "us", "bv", "sv", "vfb", "vfl", "bc", "rcd",
}


def norm(text: str | None) -> str:
    """Lower-case, strip accents and punctuation, collapse whitespace."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", str(text))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.replace("ø", "o").replace("Ø", "o").replace("ß", "ss").replace("ı", "i")
    text = re.sub(r"[^a-z0-9 ]+", " ", text.lower())
    return " ".join(text.split())


def club_tokens(text: str | None) -> frozenset[str]:
    return frozenset(t for t in norm(text).split() if t not in _CLUB_NOISE)
