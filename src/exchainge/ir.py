"""The host-neutral marketplace representation and its strict JSON codec.

The IR is referential: components name paths inside a plugin directory, and the
bytes stay in the source tree. `origin` names the host whose conventions those
bytes follow, so a projection knows which files it must translate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from exchainge.jsonvalue import (
    Json,
    JsonObject,
    Rejected,
    array,
    exact,
    identity,
    obj,
    optional_text,
    text,
    texts,
)
from exchainge.paths import canonical

TYPE = "EXCHAINGE_MARKETPLACE"
SCHEMA_VERSION = 1


class Kind(StrEnum):
    SKILL = "SKILL"
    AGENT = "AGENT"
    COMMAND = "COMMAND"
    HOOKS = "HOOKS"
    MCP = "MCP"
    INSTRUCTION = "INSTRUCTION"
    """Plain guidance text that a host may load as context; no shared registration exists."""


@dataclass(frozen=True, slots=True)
class Person:
    name: str
    email: str | None = None
    url: str | None = None


@dataclass(frozen=True, slots=True)
class LocalSource:
    """A plugin directory relative to the marketplace root."""

    path: str


@dataclass(frozen=True, slots=True)
class RemoteSource:
    """A host-native source spec that exchainge carries but does not fetch."""

    host: str
    spec: JsonObject


@dataclass(frozen=True, slots=True)
class ComposedSource:
    """A plugin with no directory: its components and files name their own sources."""


type Source = LocalSource | RemoteSource | ComposedSource


@dataclass(frozen=True, slots=True)
class FileRef:
    """A support file or directory copied into a composed plugin without registration."""

    path: str
    source: str


@dataclass(frozen=True, slots=True)
class Component:
    kind: Kind
    name: str
    path: str
    source: str | None = None
    """For a composed plugin, the marketplace-relative file or directory copied to `path`."""


@dataclass(frozen=True, slots=True)
class Plugin:
    name: str
    source: Source
    version: str | None = None
    description: str | None = None
    author: Person | None = None
    homepage: str | None = None
    repository: str | None = None
    license: str | None = None
    keywords: tuple[str, ...] = ()
    components: tuple[Component, ...] = ()
    files: tuple[FileRef, ...] = ()
    extensions: JsonObject = field(default_factory=dict[str, Json])

    def of(self, kind: Kind) -> tuple[Component, ...]:
        return tuple(c for c in self.components if c.kind is kind)


@dataclass(frozen=True, slots=True)
class Provenance:
    """Where the marketplace came from, as stated by its producer; exchainge never invents it."""

    source_digest: str | None = None
    generated_at: str | None = None


@dataclass(frozen=True, slots=True)
class Marketplace:
    origin: str
    name: str
    plugins: tuple[Plugin, ...]
    owner: Person | None = None
    description: str | None = None
    provenance: Provenance | None = None
    extensions: JsonObject = field(default_factory=dict[str, Json])


def person(value: Json, where: str) -> Person:
    raw = exact(obj(value, where), {"name", "email", "url"}, where)
    return Person(
        text(raw.get("name"), where + ".name"),
        optional_text(raw, "email", where),
        optional_text(raw, "url", where),
    )


def person_json(value: Person) -> JsonObject:
    result: JsonObject = {"name": value.name}
    if value.email is not None:
        result["email"] = value.email
    if value.url is not None:
        result["url"] = value.url
    return result


def provenance(value: Json, where: str) -> Provenance:
    raw = exact(obj(value, where), {"sourceDigest", "generatedAt"}, where)
    result = Provenance(
        optional_text(raw, "sourceDigest", where), optional_text(raw, "generatedAt", where)
    )
    if result == Provenance():
        raise Rejected("INVALID_SHAPE", f"{where} must state at least one value")
    return result


def provenance_json(value: Provenance) -> JsonObject:
    result: JsonObject = {}
    if value.source_digest is not None:
        result["sourceDigest"] = value.source_digest
    if value.generated_at is not None:
        result["generatedAt"] = value.generated_at
    return result


def _optional(result: JsonObject, key: str, value: Json) -> None:
    if value is not None and value not in ([], {}):
        result[key] = value


def encode(market: Marketplace) -> JsonObject:
    result: JsonObject = {
        "type": TYPE,
        "schemaVersion": SCHEMA_VERSION,
        "origin": market.origin,
        "name": market.name,
    }
    _optional(result, "owner", None if market.owner is None else person_json(market.owner))
    _optional(result, "description", market.description)
    _optional(
        result,
        "provenance",
        None if market.provenance is None else provenance_json(market.provenance),
    )
    _optional(result, "extensions", market.extensions)
    result["plugins"] = [_plugin_json(p) for p in market.plugins]
    return result


def _plugin_json(plugin: Plugin) -> JsonObject:
    match plugin.source:
        case LocalSource(path):
            source: JsonObject = {"type": "LOCAL", "path": path}
        case RemoteSource(host, spec):
            source = {"type": "REMOTE", "host": host, "spec": spec}
        case ComposedSource():
            source = {"type": "COMPOSED"}
    result: JsonObject = {"name": plugin.name, "source": source}
    _optional(result, "version", plugin.version)
    _optional(result, "description", plugin.description)
    _optional(result, "author", None if plugin.author is None else person_json(plugin.author))
    _optional(result, "homepage", plugin.homepage)
    _optional(result, "repository", plugin.repository)
    _optional(result, "license", plugin.license)
    _optional(result, "keywords", list(plugin.keywords))
    _optional(result, "components", [_component_json(c) for c in plugin.components])
    _optional(result, "files", [{"path": f.path, "source": f.source} for f in plugin.files])
    _optional(result, "extensions", plugin.extensions)
    return result


def _component_json(component: Component) -> JsonObject:
    result: JsonObject = {
        "kind": component.kind.value,
        "name": component.name,
        "path": component.path,
    }
    _optional(result, "source", component.source)
    return result


def decode(value: Json) -> Marketplace:
    where = "ir"
    raw = exact(
        obj(value, where),
        {
            "type",
            "schemaVersion",
            "origin",
            "name",
            "owner",
            "description",
            "provenance",
            "extensions",
            "plugins",
        },
        where,
    )
    if raw.get("type") != TYPE or raw.get("schemaVersion") != SCHEMA_VERSION:
        raise Rejected("UNSUPPORTED_IR", f"Expected {TYPE} schemaVersion {SCHEMA_VERSION}")
    plugins = tuple(
        _plugin(item, f"ir.plugins[{i}]") for i, item in enumerate(array(raw.get("plugins"), "ir"))
    )
    return Marketplace(
        origin=identity(raw.get("origin"), "ir.origin"),
        name=identity(raw.get("name"), "ir.name"),
        plugins=unique(plugins),
        owner=None if raw.get("owner") is None else person(raw.get("owner"), "ir.owner"),
        description=optional_text(raw, "description", where),
        provenance=(
            None
            if raw.get("provenance") is None
            else provenance(raw.get("provenance"), "ir.provenance")
        ),
        extensions=obj(raw.get("extensions", {}), "ir.extensions"),
    )


def _plugin(value: Json, where: str) -> Plugin:
    raw = exact(
        obj(value, where),
        {
            "name",
            "source",
            "version",
            "description",
            "author",
            "homepage",
            "repository",
            "license",
            "keywords",
            "components",
            "files",
            "extensions",
        },
        where,
    )
    plugin = Plugin(
        name=identity(raw.get("name"), where + ".name"),
        source=_source(raw.get("source"), where + ".source"),
        version=optional_text(raw, "version", where),
        description=optional_text(raw, "description", where),
        author=None if raw.get("author") is None else person(raw.get("author"), where + ".author"),
        homepage=optional_text(raw, "homepage", where),
        repository=optional_text(raw, "repository", where),
        license=optional_text(raw, "license", where),
        keywords=texts(raw.get("keywords", []), where + ".keywords"),
        components=tuple(
            _component(item, f"{where}.components[{i}]")
            for i, item in enumerate(array(raw.get("components", []), where))
        ),
        files=tuple(
            _file(item, f"{where}.files[{i}]")
            for i, item in enumerate(array(raw.get("files", []), where))
        ),
        extensions=obj(raw.get("extensions", {}), where + ".extensions"),
    )
    if isinstance(plugin.source, ComposedSource):
        if any(c.source is None for c in plugin.components):
            raise Rejected("INVALID_SHAPE", f"{where}: every COMPOSED component names a source")
    elif plugin.files or any(c.source is not None for c in plugin.components):
        raise Rejected("INVALID_SHAPE", f"{where}: only a COMPOSED plugin names sources or files")
    return plugin


def _source(value: Json, where: str) -> Source:
    raw = obj(value, where)
    if raw.get("type") == "LOCAL":
        return LocalSource(canonical(text(exact(raw, {"type", "path"}, where).get("path"), where)))
    if raw.get("type") == "REMOTE":
        _ = exact(raw, {"type", "host", "spec"}, where)
        return RemoteSource(identity(raw.get("host"), where), obj(raw.get("spec"), where))
    if raw.get("type") == "COMPOSED":
        _ = exact(raw, {"type"}, where)
        return ComposedSource()
    raise Rejected("INVALID_SHAPE", f"{where}.type must be LOCAL, REMOTE, or COMPOSED")


def _component(value: Json, where: str) -> Component:
    raw = exact(obj(value, where), {"kind", "name", "path", "source"}, where)
    try:
        kind = Kind(text(raw.get("kind"), where + ".kind"))
    except ValueError as error:
        raise Rejected("INVALID_SHAPE", f"{where}.kind is not a component kind") from error
    source = optional_text(raw, "source", where)
    return Component(
        kind,
        text(raw.get("name"), where + ".name"),
        canonical(text(raw.get("path"), where + ".path")),
        None if source is None else canonical(source),
    )


def _file(value: Json, where: str) -> FileRef:
    raw = exact(obj(value, where), {"path", "source"}, where)
    return FileRef(
        canonical(text(raw.get("path"), where + ".path")),
        canonical(text(raw.get("source"), where + ".source")),
    )


def unique(plugins: tuple[Plugin, ...]) -> tuple[Plugin, ...]:
    names = [p.name for p in plugins]
    if len(set(names)) != len(names):
        raise Rejected("DUPLICATE_PLUGIN", "Plugin names must be unique within a marketplace")
    return plugins
