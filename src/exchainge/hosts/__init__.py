"""Registered host adapters. Each one ingests its native layout and projects the IR."""

from __future__ import annotations

from typing import TYPE_CHECKING

from exchainge.hosts.claude import Claude
from exchainge.hosts.codex import Codex
from exchainge.hosts.copilot import Copilot

if TYPE_CHECKING:
    from exchainge.hosts.base import Host

HOSTS: dict[str, Host] = {"claude": Claude(), "codex": Codex(), "copilot": Copilot()}
