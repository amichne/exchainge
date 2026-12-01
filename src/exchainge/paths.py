"""Relative-path admission and symlink-free reads beneath a root directory."""

from __future__ import annotations

import stat
from dataclasses import dataclass
from typing import TYPE_CHECKING

from exchainge.jsonvalue import Rejected

if TYPE_CHECKING:
    from pathlib import Path


@dataclass(frozen=True, slots=True)
class File:
    data: bytes
    mode: int


def relative(path: str) -> str:
    """Normalize `./a/b/` to `a/b`; reject absolute, parent, empty, and Windows paths."""
    trimmed = path.removeprefix("./").rstrip("/")
    parts = trimmed.split("/")
    if (
        not trimmed
        or path.startswith("/")
        or "\\" in path
        or "\0" in path
        or any(part in {"", ".", ".."} for part in parts)
    ):
        raise Rejected("UNSAFE_PATH", f"{path!r} is not a safe relative path")
    return trimmed


def canonical(path: str) -> str:
    """Admit only an already-normalized relative path, as the IR contract requires."""
    if relative(path) != path:
        raise Rejected("UNSAFE_PATH", f"{path!r} is not a normalized relative path")
    return path


def _admit(root: Path, rel: str) -> Path:
    current = root
    for part in rel.split("/"):
        current /= part
        if current.is_symlink():
            raise Rejected("UNSAFE_PATH", f"{rel!r} passes through a symbolic link")
    return current


def read_optional(root: Path, rel: str) -> bytes | None:
    path = _admit(root, relative(rel))
    if not path.exists():
        return None
    if not stat.S_ISREG(path.lstat().st_mode):
        raise Rejected("UNSAFE_PATH", f"{rel!r} is not a regular file")
    return path.read_bytes()


def read_required(root: Path, rel: str) -> bytes:
    data = read_optional(root, rel)
    if data is None:
        raise Rejected("MISSING_FILE", f"{rel!r} does not exist")
    return data


def read_entry(root: Path, rel: str) -> dict[str, File]:
    """Read one regular file as `{"": file}`, or every file below a directory."""
    path = _admit(root, relative(rel))
    if not path.exists():
        raise Rejected("MISSING_FILE", f"{rel!r} does not exist")
    mode = path.lstat().st_mode
    if stat.S_ISREG(mode):
        return {"": File(path.read_bytes(), stat.S_IMODE(mode))}
    return read_tree(root, rel)


def read_tree(root: Path, rel: str) -> dict[str, File]:
    """Read every regular file below `rel`, keyed by its path relative to `rel`."""
    base = _admit(root, relative(rel))
    if not base.is_dir():
        raise Rejected("MISSING_FILE", f"Plugin directory {rel!r} does not exist")
    files: dict[str, File] = {}

    def walk(folder: Path) -> None:
        for child in sorted(folder.iterdir()):
            mode = child.lstat().st_mode
            if stat.S_ISLNK(mode):
                raise Rejected("UNSAFE_PATH", f"{rel!r} contains a symbolic link")
            if stat.S_ISDIR(mode):
                if child.name != ".git":
                    walk(child)
            elif stat.S_ISREG(mode):
                files[child.relative_to(base).as_posix()] = File(
                    child.read_bytes(), stat.S_IMODE(mode)
                )
            else:
                raise Rejected("UNSAFE_PATH", f"{rel!r} contains a non-regular file")

    walk(base)
    return files
