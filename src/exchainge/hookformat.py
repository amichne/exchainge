"""Translate hook documents between the Claude-style and Copilot hook formats.

Claude Code and Codex share one shape:
`{"hooks": {Event: [{"matcher"?, "hooks": [{"type": "command", "command", "timeout"?}]}]}}`.
Copilot uses `{"version": 1, "hooks": {Event: [{"type": "command", "bash", "matcher"?,
"timeoutSec"?}]}}`. Both reduce to a list of command hooks. Any value outside that
common core is reported through `drop` and left out.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from exchainge.jsonvalue import Json, JsonObject, Rejected, array, dumps, load, obj, text

if TYPE_CHECKING:
    from collections.abc import Callable

type Drop = Callable[[str, str], None]
"""Receives a dropped value's subject and the reason it has no target slot."""


class Format(StrEnum):
    CLAUDE = "claude"
    COPILOT = "copilot"


@dataclass(frozen=True, slots=True)
class Command:
    event: str
    command: str
    matcher: str | None = None
    timeout: int | float | None = None


def _timeout(value: Json, where: str) -> int | float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise Rejected("INVALID_SHAPE", f"{where} must be a number")
    return value


def _extras(raw: JsonObject, known: set[str], subject: str, drop: Drop) -> None:
    for key in sorted(set(raw) - known):
        drop(f"{subject}.{key}", "No hook field in the target format holds this value")


def read(data: bytes, form: Format, where: str, drop: Drop) -> list[Command]:
    raw = obj(load(data, where), where)
    if form is Format.COPILOT:
        _extras(raw, {"version", "hooks"}, where, drop)
        return _read_copilot(raw, where, drop)
    _extras(raw, {"hooks"}, where, drop)
    return _read_claude(raw, where, drop)


def _read_claude(raw: JsonObject, where: str, drop: Drop) -> list[Command]:
    result: list[Command] = []
    for event, groups in obj(raw.get("hooks"), where + ".hooks").items():
        for i, group in enumerate(array(groups, f"{where}.hooks.{event}")):
            at = f"{where}:{event}[{i}]"
            entry = obj(group, at)
            _extras(entry, {"matcher", "hooks"}, at, drop)
            matcher = entry.get("matcher")
            for j, hook in enumerate(array(entry.get("hooks"), at + ".hooks")):
                spot = f"{at}.hooks[{j}]"
                command = obj(hook, spot)
                if command.get("type") != "command":
                    drop(spot, "Only command hooks translate between formats")
                    continue
                _extras(command, {"type", "command", "timeout"}, spot, drop)
                result.append(
                    Command(
                        event,
                        text(command.get("command"), spot + ".command"),
                        matcher if isinstance(matcher, str) and matcher else None,
                        _timeout(command.get("timeout"), spot + ".timeout"),
                    )
                )
    return result


def _read_copilot(raw: JsonObject, where: str, drop: Drop) -> list[Command]:
    result: list[Command] = []
    for event, entries in obj(raw.get("hooks"), where + ".hooks").items():
        for i, item in enumerate(array(entries, f"{where}.hooks.{event}")):
            spot = f"{where}:{event}[{i}]"
            entry = obj(item, spot)
            if entry.get("type") != "command" or not isinstance(entry.get("bash"), str):
                drop(spot, "Only command hooks with a bash command translate between formats")
                continue
            _extras(entry, {"type", "bash", "matcher", "timeoutSec"}, spot, drop)
            matcher = entry.get("matcher")
            result.append(
                Command(
                    event,
                    text(entry.get("bash"), spot + ".bash"),
                    matcher if isinstance(matcher, str) and matcher else None,
                    _timeout(entry.get("timeoutSec"), spot + ".timeoutSec"),
                )
            )
    return result


def write(commands: list[Command], form: Format) -> bytes:
    events: dict[str, list[Json]] = {}
    for c in commands:
        if form is Format.COPILOT:
            entry: JsonObject = {"type": "command", "bash": c.command}
            if c.matcher is not None:
                entry["matcher"] = c.matcher
            if c.timeout is not None:
                entry["timeoutSec"] = c.timeout
            events.setdefault(c.event, []).append(entry)
        else:
            hook: JsonObject = {"type": "command", "command": c.command}
            if c.timeout is not None:
                hook["timeout"] = c.timeout
            group: JsonObject = {} if c.matcher is None else {"matcher": c.matcher}
            group["hooks"] = [hook]
            events.setdefault(c.event, []).append(group)
    hooks: JsonObject = dict(events.items())
    document: JsonObject = (
        {"version": 1, "hooks": hooks} if form is Format.COPILOT else {"hooks": hooks}
    )
    return dumps(document)
