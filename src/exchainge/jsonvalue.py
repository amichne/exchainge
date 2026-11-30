"""Typed access to untrusted JSON and the single rejection type for boundary failures."""

from __future__ import annotations

import json
import re

type Json = None | bool | int | float | str | list[Json] | dict[str, Json]
type JsonObject = dict[str, Json]

IDENTITY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


class Rejected(Exception):  # noqa: N818 - the outcome name is part of the CLI contract.
    """A boundary input, path, or output that exchainge refuses, with a stable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def load(data: bytes, where: str) -> Json:
    try:
        value: Json = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise Rejected("INVALID_JSON", f"{where} is not UTF-8 JSON") from error
    return value


def dumps(value: Json) -> bytes:
    return (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()


def obj(value: Json, where: str) -> JsonObject:
    if not isinstance(value, dict):
        raise Rejected("INVALID_SHAPE", f"{where} must be an object")
    return value


def array(value: Json, where: str) -> list[Json]:
    if not isinstance(value, list):
        raise Rejected("INVALID_SHAPE", f"{where} must be an array")
    return value


def text(value: Json, where: str) -> str:
    if not isinstance(value, str) or not value:
        raise Rejected("INVALID_SHAPE", f"{where} must be a non-empty string")
    return value


def optional_text(raw: JsonObject, key: str, where: str) -> str | None:
    value = raw.get(key)
    return None if value is None else text(value, f"{where}.{key}")


def texts(value: Json, where: str) -> tuple[str, ...]:
    return tuple(text(item, f"{where}[]") for item in array(value, where))


def identity(value: Json, where: str) -> str:
    name = text(value, where)
    if not IDENTITY.fullmatch(name):
        raise Rejected("INVALID_NAME", f"{where} is not a path-safe identity")
    return name


def exact(raw: JsonObject, allowed: set[str], where: str) -> JsonObject:
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise Rejected("UNKNOWN_FIELD", f"{where} has unknown field {unknown[0]!r}")
    return raw


def without(raw: JsonObject, keys: set[str]) -> JsonObject:
    return {key: value for key, value in raw.items() if key not in keys}
