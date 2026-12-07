"""Provider protocol shared by every data source."""

from __future__ import annotations

import os
from typing import Any, Protocol, runtime_checkable


class ProviderError(RuntimeError):
    pass


class ProviderNotConfigured(ProviderError):
    """Raised when a licensed provider is used without credentials."""

    def __init__(self, provider: str, missing: list[str]):
        self.provider, self.missing = provider, missing
        super().__init__(
            f"{provider} is not configured: set environment variable(s) {', '.join(missing)}. "
            "No data is returned without a licensed feed (no placeholders are produced)."
        )


@runtime_checkable
class DataProvider(Protocol):
    name: str

    def fetch_player_season_stats(self, player_ref: str, season: str) -> dict[str, Any]:
        """Return {'fields': {...stats_2025_26 keys...}, 'source': url, 'as_of': iso-date}."""

    def fetch_squad(self, team_ref: str, season: str) -> list[dict[str, Any]]: ...

    def fetch_transfers(self, team_ref: str, season: str) -> list[dict[str, Any]]: ...


class LicensedProvider:
    """Base for commercial feeds. Credential check only; the HTTP integration is
    intentionally not implemented until a contract + API docs are available."""

    name = "licensed"
    env_vars: tuple[str, ...] = ()

    def __init__(self, env: dict[str, str] | None = None):
        env = os.environ if env is None else env
        missing = [v for v in self.env_vars if not env.get(v)]
        if missing:
            raise ProviderNotConfigured(self.name, missing)
        self.credentials = {v: env[v] for v in self.env_vars}

    def _not_implemented(self, what: str):
        raise ProviderError(
            f"{self.name}: credentials found, but the {what} endpoint mapping is not "
            "implemented yet (needs the licensed API spec). Refusing to return placeholder data."
        )

    def fetch_player_season_stats(self, player_ref: str, season: str) -> dict:
        self._not_implemented("player season stats")

    def fetch_squad(self, team_ref: str, season: str) -> list[dict]:
        self._not_implemented("squad")

    def fetch_transfers(self, team_ref: str, season: str) -> list[dict]:
        self._not_implemented("transfers")
