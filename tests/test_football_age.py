"""Ages come from the birth date, not from a number that goes stale."""

import json
from datetime import date

import pytest

from football_agent.loader import PLAYERS_DIR
from football_agent.models import Player, age_on, current_age


@pytest.mark.parametrize("dob,day,age", [
    ("2008-10-14", date(2026, 10, 13), 17),
    ("2008-10-14", date(2026, 10, 14), 18),
    ("2008-02-29", date(2026, 2, 28), 17),
    ("2008-02-29", date(2026, 3, 1), 18),
    ("2008", date(2026, 3, 1), None),
    (None, date(2026, 3, 1), None),
])
def test_age_on(dob, day, age):
    assert age_on(dob, day) == age


def test_stored_age_is_only_a_fallback():
    today = date(2026, 12, 24)
    assert current_age({"age": 17, "date_of_birth": "2008-10-14"}, today) == 18
    assert current_age({"age": 17, "date_of_birth": None}, today) == 17


def test_player_uses_the_birth_date():
    p = Player.from_dict({"player_id": "x", "age": 1, "date_of_birth": "2000-01-01"})
    assert p.age == age_on("2000-01-01", date.today())


def test_stored_ages_match_birth_dates_on_as_of():
    wrong = []
    for f in sorted(PLAYERS_DIR.glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        expected = age_on(d.get("date_of_birth"), date.fromisoformat(d["as_of"][:10]))
        if expected is not None and expected != d["age"]:
            wrong.append((d["player_id"], d["age"], expected))
    assert not wrong
