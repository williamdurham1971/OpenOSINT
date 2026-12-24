"""Name normalisation shared by the quality tools."""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable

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


# Hand-curated spellings seen in the player pool that do not token-match a dossier name.
CLUB_ALIASES = {
    "inter milan": "inter",
    "fc inter": "inter",
    "paris saint germain": "psg",
    "atletico madrid": "atletico_madrid",
    "bayern munich": "bayern_munich",
    "sporting lisbon": "sporting_cp",
    "sc braga": "braga",
    "athletic bilbao": "athletic_club",
    "athletic club bilbao": "athletic_club",
    "ca osasuna": "osasuna",
}
# Reserve sides belong to a dossier club but are not its first-team squad, so only ``holders`` uses them.
RESERVE_SIDES = {
    "sporting cp b": "sporting_cp",
    "fc barcelona atletic": "barcelona",
    "braga u23 squad": "braga",
}

_LOAN_NOTE = re.compile(r"\((?:on )?loan[^)]*\)", re.I)
_LOAN_OTHER_SIDE = re.compile(r"\((?:on )?loan (?:from|at|to) ([^,)]+)", re.I)


class ClubResolver:
    """Map a free-text club name to a dossier club_id, or None.

    Exact token-set match only (after accent folding, dropping generic tokens like FC and any
    loan parenthetical). Deliberately strict: 'Inter Miami CF' must not map to Inter, nor
    'Barcelona SC' to FC Barcelona."""

    def __init__(self, clubs: Iterable[tuple[str, Iterable[str | None]]]) -> None:
        self._ids: dict[frozenset[str], str] = {}
        for cid, names in clubs:
            for cand in (*names, cid.replace("_", " ")):
                toks = club_tokens(cand)
                if toks:
                    self._ids.setdefault(toks, cid)

    def resolve(self, club_name: str | None) -> str | None:
        cleaned = _LOAN_NOTE.sub(" ", club_name or "")
        toks = club_tokens(cleaned)
        if not toks:
            return None
        return CLUB_ALIASES.get(norm(cleaned)) or self._ids.get(toks)

    def holders(self, club_name: str | None) -> list[str]:
        """Clubs that hold the player: his own, the other side of a loan, a reserve side's parent."""
        other = _LOAN_OTHER_SIDE.search(club_name or "")
        ids = [self.resolve(club_name), self.resolve(other[1]) if other else None,
               RESERVE_SIDES.get(norm(_LOAN_NOTE.sub(" ", club_name or "")))]
        return list(dict.fromkeys(i for i in ids if i))
