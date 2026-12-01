"""Projection locks: per-file digests of every projected plugin, checked again on ingest.

A lock records each local plugin's directory, the SHA-256 of every file below it,
and which files are executable, the two properties Git preserves. It proves byte
agreement with the projection, not host behavior.
"""

from __future__ import annotations

import hashlib
import stat
from typing import TYPE_CHECKING

from exchainge.ir import LocalSource, Marketplace, Plugin, Provenance, provenance, provenance_json
from exchainge.jsonvalue import Json, JsonObject, Rejected, array, exact, identity, load, obj, text
from exchainge.paths import canonical, read_optional, read_tree

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from exchainge.paths import File

TYPE = "EXCHAINGE_LOCK"
SCHEMA_VERSION = 1
FILE_NAME = "exchainge-lock.json"
EXECUTABLE = stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH


def digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _record(tree: Mapping[str, File]) -> tuple[JsonObject, list[Json]]:
    files: JsonObject = {key: digest(tree[key].data) for key in sorted(tree)}
    executables: list[Json] = [key for key in sorted(tree) if tree[key].mode & EXECUTABLE]
    return files, executables


def build(
    host: str, market: Marketplace, roots: list[tuple[Plugin, str]], files: Mapping[str, File]
) -> JsonObject:
    """Lock the projected bytes of each local plugin, keyed by its directory in the output."""
    plugins: list[Json] = []
    for plugin, root in roots:
        prefix = root + "/"
        tree = {key[len(prefix) :]: file for key, file in files.items() if key.startswith(prefix)}
        digests, executables = _record(tree)
        entry: JsonObject = {
            "name": plugin.name,
            "path": root,
            "files": digests,
            "executables": executables,
        }
        sources = {c.path: c.source for c in plugin.components if c.source is not None}
        sources.update({f.path: f.source for f in plugin.files})
        if sources:
            entry["sources"] = dict[str, Json](sorted(sources.items()))
        plugins.append(entry)
    result: JsonObject = {
        "type": TYPE,
        "schemaVersion": SCHEMA_VERSION,
        "host": host,
        "marketplace": market.name,
    }
    if market.provenance is not None:
        result["provenance"] = provenance_json(market.provenance)
    result["plugins"] = plugins
    return result


def present(root: Path, path: str) -> bool:
    return read_optional(root, path) is not None


def verify(root: Path, path: str, host: str, market: Marketplace) -> Provenance | None:
    """Check an ingested tree against its lock, if it has one, and return the locked provenance.

    A tree without a lock has no provenance. A lock that disagrees with the tree in
    any file, mode, plugin, or identity rejects the whole ingest with LOCK_MISMATCH.
    """
    data = read_optional(root, path)
    if data is None:
        return None
    raw = exact(
        obj(load(data, path), path),
        {"type", "schemaVersion", "host", "marketplace", "provenance", "plugins"},
        path,
    )
    if raw.get("type") != TYPE or raw.get("schemaVersion") != SCHEMA_VERSION:
        raise Rejected("UNSUPPORTED_LOCK", f"Expected {TYPE} schemaVersion {SCHEMA_VERSION}")
    if raw.get("host") != host or raw.get("marketplace") != market.name:
        raise Rejected("LOCK_MISMATCH", f"{path} locks another host or marketplace")
    local = {p.name: p.source.path for p in market.plugins if isinstance(p.source, LocalSource)}
    seen: set[str] = set()
    for i, item in enumerate(array(raw.get("plugins"), path + ".plugins")):
        name = _verify_plugin(root, item, f"{path}.plugins[{i}]", local)
        if name in seen:
            raise Rejected("LOCK_MISMATCH", f"{name}: the lock lists it twice")
        seen.add(name)
    if seen != local.keys():
        raise Rejected("LOCK_MISMATCH", "The lock and the catalog list different local plugins")
    stated = raw.get("provenance")
    return None if stated is None else provenance(stated, path + ".provenance")


def _verify_plugin(root: Path, item: Json, where: str, local: dict[str, str]) -> str:
    """Check one locked plugin directory against the tree and return the plugin's name."""
    entry = exact(obj(item, where), {"name", "path", "files", "executables", "sources"}, where)
    for target, origin in obj(entry.get("sources", {}), where + ".sources").items():
        _ = canonical(target), canonical(text(origin, f"{where}.sources.{target}"))
    name = identity(entry.get("name"), where + ".name")
    directory = canonical(text(entry.get("path"), where + ".path"))
    if local.get(name) != directory:
        raise Rejected("LOCK_MISMATCH", f"{name}: the catalog does not place it at {directory}")
    files, executables = _record(read_tree(root, directory))
    expected = obj(entry.get("files"), where + ".files")
    for key in sorted(files.keys() | expected.keys()):
        if files.get(key) != expected.get(key):
            raise Rejected("LOCK_MISMATCH", f"{name}: {key} differs from the lock")
    if executables != array(entry.get("executables"), where + ".executables"):
        raise Rejected("LOCK_MISMATCH", f"{name}: executable files differ from the lock")
    return name
