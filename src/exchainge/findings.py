"""Explicit records of everything a projection could not carry unchanged."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from exchainge.jsonvalue import JsonObject


class Code(StrEnum):
    DERIVED = "DERIVED"
    """A required target field was synthesized because the IR had no value."""
    DROPPED = "DROPPED"
    """A value has no slot on the target host and is absent from the output."""
    REFERENCE_ONLY = "REFERENCE_ONLY"
    """A component's files are copied but the target host will not register it."""
    OMITTED = "OMITTED"
    """A whole plugin is absent because the target cannot express its source."""
    REWRITTEN = "REWRITTEN"
    """A payload file's bytes were changed to follow target conventions."""


@dataclass(frozen=True, slots=True, order=True)
class Finding:
    plugin: str
    code: Code
    subject: str
    detail: str

    def to_json(self) -> JsonObject:
        return {
            "plugin": self.plugin,
            "code": self.code.value,
            "subject": self.subject,
            "detail": self.detail,
        }
