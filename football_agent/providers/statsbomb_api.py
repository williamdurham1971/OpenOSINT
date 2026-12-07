"""StatsBomb API provider (licensed). Requires credentials in env; returns no data otherwise."""

from __future__ import annotations

from .base import LicensedProvider


class StatsbombApiProvider(LicensedProvider):
    name = "statsbomb_api"
    env_vars = ("STATSBOMB_USERNAME", "STATSBOMB_PASSWORD")
