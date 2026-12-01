"""Registered host adapters. Each one ingests its native layout and projects the IR."""

from __future__ import annotations

from typing import TYPE_CHECKING

from xchg.hosts.amp import Amp
from xchg.hosts.claude import Claude
from xchg.hosts.codex import Codex
from xchg.hosts.copilot import Copilot
from xchg.hosts.pi import Pi

if TYPE_CHECKING:
    from xchg.hosts.base import Host

HOSTS: dict[str, Host] = {
    "amp": Amp(),
    "claude": Claude(),
    "codex": Codex(),
    "copilot": Copilot(),
    "pi": Pi(),
}
