"""Integration wiring: CLI sub-commands, mounted routers, dashboard data blocks, live eval injection."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")


def test_cli_registers_workstream_commands(capsys):
    from football_agent import cli

    with pytest.raises(SystemExit):
        cli.main(["--help"])
    out = capsys.readouterr().out
    for cmd in ("quality", "conflicts", "crm-client", "live-real", "live-eval", "backtest", "compliance"):
        assert cmd in out


def test_api_mounts_all_routers():
    from football_agent.api import app

    paths = {getattr(r, "path", "") for r in app.routes}
    for prefix in ("/quality/summary", "/crm/clients", "/backtest", "/compliance/rules", "/api/v2/players", "/app"):
        assert any(p.startswith(prefix) for p in paths), prefix


def test_dashboard_export_has_validation_blocks():
    from football_agent.dashboard import export_data

    d = export_data()
    assert d["backtest"]["n_scored"] and "verdict" in d["backtest"]
    assert isinstance(d["conflicts_open"], list)
    assert all(c.get("evidence") for c in d["conflicts_open"])
    assert "Not legal advice" in d["compliance"]["disclaimer"]
    msgs = d["compliance"]["bonus_messages"]
    for p in d["players"].values():
        assert p["fresh"][0] in {"fresh", "aging", "stale", "unknown"}
        for b in p["bonus"].values():
            assert b["compliance"]["cleared"] is False
            assert all(0 <= i < len(msgs) for i in b["compliance"]["f"])
    minors = [p for p in d["players"].values() if p["age"] is not None and p["age"] < 18 and p["bonus"]]
    for p in minors:
        assert all(b["compliance"]["verdict"] == "block" for b in p["bonus"].values())


def test_live_dashboard_embeds_eval(tmp_path):
    from football_agent import cli

    out = tmp_path / "live.html"
    assert cli.main(["live-dashboard", "--out", str(out)]) == 0
    html = out.read_text(encoding="utf-8")
    assert '"press_collapse"' in html and "evaldata" in html
    assert cli._EVAL_SLOT not in html  # slot replaced
