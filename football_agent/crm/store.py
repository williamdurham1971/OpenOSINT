"""SQLite repository for the agency CRM (stdlib only).

Privacy model
-------------
* ``clients.consent_scope`` lists which *non-public* data categories the player
  agreed to let the agency store (e.g. ``self_report``, ``preferences``).
* Self-reports (happiness, wishlist) are refused unless the client has a signed
  consent (``consent_signed_at``) and the scope includes ``self_report``.
* ``export_player_data`` / ``erase_player_data`` implement access & erasure.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

REPRESENTATION_STATUSES = ("prospect", "contacted", "consent_pending", "represented", "ended")
PIPELINE_STAGES = ("identified", "contacted", "interested", "offer", "negotiating", "signed", "lost")
CONSENT_SCOPES = ("self_report", "preferences", "contact_details", "medical", "financial")

REPO_ROOT = Path(__file__).resolve().parents[2]


class ConsentError(PermissionError):
    """Raised when storing non-public data without the player's consent."""


def default_db_path() -> Path:
    env = os.environ.get("FOOTBALL_AGENT_DB")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".local" / "share" / "football_agent" / "crm.sqlite3"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


MIGRATIONS: list[str] = [
    # v1
    """
    CREATE TABLE clients (
        player_id TEXT PRIMARY KEY,
        representation_status TEXT NOT NULL DEFAULT 'prospect'
            CHECK (representation_status IN ('prospect','contacted','consent_pending','represented','ended')),
        consent_signed_at TEXT,
        consent_scope TEXT NOT NULL DEFAULT '[]',
        consent_document_ref TEXT,
        fifa_licensed_agent_name TEXT,
        notes TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE pipeline_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        player_id TEXT NOT NULL,
        club_id TEXT,
        stage TEXT NOT NULL CHECK (stage IN
            ('identified','contacted','interested','offer','negotiating','signed','lost')),
        note TEXT,
        actor TEXT,
        ts TEXT NOT NULL
    );
    CREATE INDEX ix_pipeline_player ON pipeline_events(player_id, ts);
    CREATE TRIGGER pipeline_no_update BEFORE UPDATE ON pipeline_events
        BEGIN SELECT RAISE(ABORT, 'pipeline_events is append-only'); END;
    CREATE TABLE self_reports (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        player_id TEXT NOT NULL REFERENCES clients(player_id),
        happiness INTEGER CHECK (happiness IS NULL OR happiness BETWEEN 1 AND 5),
        text TEXT,
        preferred_clubs TEXT NOT NULL DEFAULT '[]',
        ts TEXT NOT NULL
    );
    CREATE TABLE shortlists (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        club_id TEXT NOT NULL,
        name TEXT NOT NULL,
        created TEXT NOT NULL
    );
    CREATE TABLE shortlist_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        shortlist_id INTEGER NOT NULL REFERENCES shortlists(id) ON DELETE CASCADE,
        player_id TEXT NOT NULL,
        position TEXT,
        note TEXT,
        rank INTEGER,
        UNIQUE (shortlist_id, player_id)
    );
    """,
]


class CrmStore:
    def __init__(self, path: Optional[os.PathLike | str] = None, known_player_ids: Optional[Iterable[str]] = None):
        self.path = Path(path).expanduser() if path else default_db_path()
        if self.path.resolve().is_relative_to(REPO_ROOT):
            raise ValueError(f"CRM database must not live inside the repository: {self.path}")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._known = set(known_player_ids) if known_player_ids is not None else None
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.migrate()

    # ------------------------------------------------------------ plumbing
    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "CrmStore":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    @property
    def schema_version(self) -> int:
        return self.conn.execute("PRAGMA user_version").fetchone()[0]

    def migrate(self) -> int:
        v = self.schema_version
        for i, sql in enumerate(MIGRATIONS[v:], start=v + 1):
            with self.conn:
                self.conn.executescript(sql)
                self.conn.execute(f"PRAGMA user_version = {i}")
        return self.schema_version

    def _check_player(self, player_id: str) -> None:
        if self._known is None:
            from ..loader import PLAYERS_DIR

            self._known = {p.stem for p in PLAYERS_DIR.glob("*.json")}
        if player_id not in self._known:
            raise KeyError(f"unknown player_id {player_id!r} (not in data/players)")

    # ------------------------------------------------------------ clients
    def upsert_client(
        self,
        player_id: str,
        representation_status: Optional[str] = None,
        consent_signed_at: Optional[str] = None,
        consent_scope: Optional[list[str]] = None,
        consent_document_ref: Optional[str] = None,
        fifa_licensed_agent_name: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        self._check_player(player_id)
        if representation_status and representation_status not in REPRESENTATION_STATUSES:
            raise ValueError(f"bad representation_status {representation_status!r}")
        if consent_scope is not None:
            bad = [s for s in consent_scope if s not in CONSENT_SCOPES]
            if bad:
                raise ValueError(f"unknown consent scope(s): {bad}; allowed {CONSENT_SCOPES}")
        if consent_scope and not (consent_signed_at or (self.get_client(player_id) or {}).get("consent_signed_at")):
            raise ConsentError("consent_scope requires consent_signed_at (signed consent document)")
        existing = self.get_client(player_id)
        now = _now()
        with self.conn:
            if existing is None:
                self.conn.execute(
                    "INSERT INTO clients VALUES (?,?,?,?,?,?,?,?,?)",
                    (player_id, representation_status or "prospect", consent_signed_at,
                     json.dumps(consent_scope or []), consent_document_ref,
                     fifa_licensed_agent_name, notes, now, now),
                )
            else:
                fields = {
                    "representation_status": representation_status,
                    "consent_signed_at": consent_signed_at,
                    "consent_scope": json.dumps(consent_scope) if consent_scope is not None else None,
                    "consent_document_ref": consent_document_ref,
                    "fifa_licensed_agent_name": fifa_licensed_agent_name,
                    "notes": notes,
                }
                sets = {k: v for k, v in fields.items() if v is not None}
                sets["updated_at"] = now
                self.conn.execute(
                    f"UPDATE clients SET {', '.join(f'{k}=?' for k in sets)} WHERE player_id=?",
                    (*sets.values(), player_id),
                )
        return self.get_client(player_id)  # type: ignore[return-value]

    def set_status(self, player_id: str, status: str) -> dict:
        return self.upsert_client(player_id, representation_status=status)

    def revoke_consent(self, player_id: str) -> dict:
        """Withdraw consent: clears scope and deletes stored self-reports."""
        with self.conn:
            self.conn.execute(
                "UPDATE clients SET consent_signed_at=NULL, consent_scope='[]', updated_at=? WHERE player_id=?",
                (_now(), player_id),
            )
            self.conn.execute("DELETE FROM self_reports WHERE player_id=?", (player_id,))
        return self.get_client(player_id) or {}

    def get_client(self, player_id: str) -> Optional[dict]:
        row = self.conn.execute("SELECT * FROM clients WHERE player_id=?", (player_id,)).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["consent_scope"] = json.loads(d["consent_scope"] or "[]")
        return d

    def list_clients(self, status: Optional[str] = None) -> list[dict]:
        q, a = "SELECT player_id FROM clients", ()
        if status:
            q, a = q + " WHERE representation_status=?", (status,)
        return [self.get_client(r[0]) for r in self.conn.execute(q + " ORDER BY player_id", a)]  # type: ignore[misc]

    def has_consent(self, player_id: str, scope: str) -> bool:
        c = self.get_client(player_id)
        return bool(c and c["consent_signed_at"] and scope in c["consent_scope"])

    # ------------------------------------------------------------ pipeline
    def add_event(self, player_id: str, stage: str, club_id: Optional[str] = None,
                  note: Optional[str] = None, actor: Optional[str] = None) -> dict:
        self._check_player(player_id)
        if stage not in PIPELINE_STAGES:
            raise ValueError(f"bad stage {stage!r}; allowed {PIPELINE_STAGES}")
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO pipeline_events (player_id, club_id, stage, note, actor, ts) VALUES (?,?,?,?,?,?)",
                (player_id, club_id, stage, note, actor, _now()),
            )
        return dict(self.conn.execute("SELECT * FROM pipeline_events WHERE id=?", (cur.lastrowid,)).fetchone())

    def history(self, player_id: str, club_id: Optional[str] = None) -> list[dict]:
        q, a = "SELECT * FROM pipeline_events WHERE player_id=?", [player_id]
        if club_id:
            q += " AND club_id=?"
            a.append(club_id)
        return [dict(r) for r in self.conn.execute(q + " ORDER BY ts, id", a)]

    def current_stages(self, player_id: str) -> dict[Optional[str], str]:
        out: dict[Optional[str], str] = {}
        for e in self.history(player_id):
            out[e["club_id"]] = e["stage"]
        return out

    # ------------------------------------------------------------ self reports
    def add_self_report(self, player_id: str, happiness: Optional[int] = None, text: Optional[str] = None,
                        preferred_clubs: Optional[list[str]] = None) -> dict:
        if not self.has_consent(player_id, "self_report"):
            raise ConsentError(
                f"{player_id}: no signed consent with 'self_report' scope — self-reported data not stored"
            )
        if happiness is not None and not 1 <= int(happiness) <= 5:
            raise ValueError("happiness must be 1-5")
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO self_reports (player_id, happiness, text, preferred_clubs, ts) VALUES (?,?,?,?,?)",
                (player_id, happiness, text, json.dumps(preferred_clubs or []), _now()),
            )
        return self._sr(self.conn.execute("SELECT * FROM self_reports WHERE id=?", (cur.lastrowid,)).fetchone())

    @staticmethod
    def _sr(row: sqlite3.Row) -> dict:
        d = dict(row)
        d["preferred_clubs"] = json.loads(d["preferred_clubs"] or "[]")
        d["source"] = "player self-report (consented)"
        return d

    def self_reports(self, player_id: str) -> list[dict]:
        if not self.has_consent(player_id, "self_report"):
            return []
        rows = self.conn.execute("SELECT * FROM self_reports WHERE player_id=? ORDER BY ts, id", (player_id,))
        return [self._sr(r) for r in rows]

    def latest_self_report(self, player_id: str) -> Optional[dict]:
        r = self.self_reports(player_id)
        return r[-1] if r else None

    # ------------------------------------------------------------ shortlists
    def create_shortlist(self, club_id: str, name: str) -> dict:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO shortlists (club_id, name, created) VALUES (?,?,?)", (club_id, name, _now())
            )
        return self.get_shortlist(cur.lastrowid)  # type: ignore[arg-type,return-value]

    def add_to_shortlist(self, shortlist_id: int, player_id: str, position: Optional[str] = None,
                         note: Optional[str] = None, rank: Optional[int] = None) -> dict:
        self._check_player(player_id)
        if self.get_shortlist(shortlist_id) is None:
            raise KeyError(f"no shortlist {shortlist_id}")
        with self.conn:
            self.conn.execute(
                "INSERT INTO shortlist_items (shortlist_id, player_id, position, note, rank) VALUES (?,?,?,?,?) "
                "ON CONFLICT(shortlist_id, player_id) DO UPDATE SET position=excluded.position, "
                "note=excluded.note, rank=excluded.rank",
                (shortlist_id, player_id, position, note, rank),
            )
        return self.get_shortlist(shortlist_id)  # type: ignore[return-value]

    def remove_from_shortlist(self, shortlist_id: int, player_id: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM shortlist_items WHERE shortlist_id=? AND player_id=?",
                              (shortlist_id, player_id))

    def get_shortlist(self, shortlist_id: int) -> Optional[dict]:
        row = self.conn.execute("SELECT * FROM shortlists WHERE id=?", (shortlist_id,)).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["items"] = [dict(r) for r in self.conn.execute(
            "SELECT player_id, position, note, rank FROM shortlist_items WHERE shortlist_id=? "
            "ORDER BY rank IS NULL, rank, id", (shortlist_id,))]
        return d

    def list_shortlists(self, club_id: Optional[str] = None) -> list[dict]:
        q, a = "SELECT id FROM shortlists", ()
        if club_id:
            q, a = q + " WHERE club_id=?", (club_id,)
        return [self.get_shortlist(r[0]) for r in self.conn.execute(q + " ORDER BY id", a)]  # type: ignore[misc]

    # ------------------------------------------------------------ data subject rights
    def export_player_data(self, player_id: str) -> dict:
        """Everything the CRM holds about one player (right of access)."""
        rows = self.conn.execute("SELECT * FROM self_reports WHERE player_id=? ORDER BY id", (player_id,))
        return {
            "player_id": player_id,
            "exported_at": _now(),
            "client": self.get_client(player_id),
            "pipeline_events": self.history(player_id),
            "self_reports": [self._sr(r) for r in rows],
            "shortlist_items": [dict(r) for r in self.conn.execute(
                "SELECT s.id AS shortlist_id, s.club_id, s.name, i.position, i.note, i.rank "
                "FROM shortlist_items i JOIN shortlists s ON s.id=i.shortlist_id WHERE i.player_id=?",
                (player_id,))],
        }

    def erase_player_data(self, player_id: str) -> dict[str, int]:
        """Right to erasure: delete every CRM row about the player.

        Pipeline history is append-only for normal use; erasure is the one
        sanctioned exception (DELETE is not blocked by the trigger)."""
        counts = {}
        with self.conn:
            for table in ("self_reports", "pipeline_events", "shortlist_items", "clients"):
                counts[table] = self.conn.execute(
                    f"DELETE FROM {table} WHERE player_id=?", (player_id,)).rowcount
        return counts
