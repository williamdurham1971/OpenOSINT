"""Opta (Stats Perform) provider (licensed). Requires credentials in env; returns no data otherwise."""

from __future__ import annotations

from .base import LicensedProvider


class OptaProvider(LicensedProvider):
    name = "opta"
    env_vars = ("OPTA_OUTLET_KEY", "OPTA_SECRET_KEY")
