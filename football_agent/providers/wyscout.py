"""Wyscout provider (licensed). Requires credentials in env; returns no data otherwise."""

from __future__ import annotations

from .base import LicensedProvider


class WyscoutProvider(LicensedProvider):
    name = "wyscout"
    env_vars = ("WYSCOUT_USERNAME", "WYSCOUT_PASSWORD")
