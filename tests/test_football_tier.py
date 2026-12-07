from football_agent.models import Club


def _club(**extra):
    d = {"club_id": "x", "name": "X"}
    d.update(extra)
    return Club.from_dict(d)


def test_tier_prefers_club_tier_over_pot():
    c = _club(club_tier={"tier": 1}, ucl_2026_27=None)
    assert c.spending_tier() == 1
    assert not c.in_ucl


def test_tier_falls_back_to_pot_then_4():
    assert _club(ucl_2026_27={"pot": 2}).spending_tier() == 2
    assert _club().spending_tier() == 4
    assert _club(club_tier={"tier": 2}, ucl_2026_27={"pot": 3}).spending_tier() == 2
