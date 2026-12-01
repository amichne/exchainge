"""Shared projection mechanics: host conventions, payload copying, and loss accounting."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Protocol

from exchainge import hookformat, lock
from exchainge.findings import Code, Finding
from exchainge.hookformat import Format
from exchainge.ir import (
    Component,
    ComposedSource,
    Kind,
    LocalSource,
    Marketplace,
    Person,
    Plugin,
    Source,
    person,
    person_json,
)
from exchainge.jsonvalue import Json, JsonObject, Rejected, array, dumps, exact, load, obj
from exchainge.paths import File, read_entry, read_tree

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path


@dataclass(frozen=True, slots=True)
class Convention:
    """What a host owns inside a plugin directory and how hook commands find it."""

    name: str
    owned: tuple[str, ...]
    """Files or directories inside a plugin that the host generates, such as its manifest."""
    root_name: str
    """The environment variable that hook and MCP commands use to find the plugin."""
    hooks: Format
    lock: str
    """Where projection writes the lock, beside the host catalog and outside every plugin.

    `{name}` stands for the marketplace name, for hosts whose tree is named after it.
    """

    def lock_path(self, marketplace: str) -> str:
        return self.lock.replace("{name}", marketplace)

    @property
    def root_token(self) -> str:
        return "${" + self.root_name + "}"

    @property
    def root_variable(self) -> re.Pattern[str]:
        name = re.escape(self.root_name)
        return re.compile(r"\$\{" + name + r"\}|\$" + name + r"\b")

    def owns(self, path: str) -> bool:
        return any(path == own or path.startswith(own + "/") for own in self.owned)


CLAUDE = Convention(
    "claude",
    (".claude-plugin",),
    "CLAUDE_PLUGIN_ROOT",
    Format.CLAUDE,
    ".claude-plugin/" + lock.FILE_NAME,
)
CODEX = Convention(
    "codex", (".codex-plugin",), "PLUGIN_ROOT", Format.CLAUDE, ".agents/plugins/" + lock.FILE_NAME
)
COPILOT = Convention(
    "copilot", ("plugin.json",), "PLUGIN_ROOT", Format.COPILOT, ".github/plugin/" + lock.FILE_NAME
)
AMP = Convention(
    "amp",
    ("index.js", "package.json"),
    "PLUGIN_ROOT",
    Format.CLAUDE,
    ".amp/plugins/" + lock.FILE_NAME,
)
PI = Convention(
    "pi",
    ("package.json", "native.ts"),
    "PLUGIN_ROOT",
    Format.CLAUDE,
    ".pi/{name}/" + lock.FILE_NAME,
)
CONVENTIONS = {c.name: c for c in (CLAUDE, CODEX, COPILOT, AMP, PI)}


@dataclass(frozen=True, slots=True)
class Projection:
    files: dict[str, File]
    findings: tuple[Finding, ...]


class Host(Protocol):
    @property
    def convention(self) -> Convention: ...

    def ingest(self, root: Path) -> Marketplace: ...

    def project(self, market: Marketplace, root: Path) -> Projection: ...


@dataclass
class Builder:
    target: Convention
    files: dict[str, File] = field(default_factory=dict[str, File])
    findings: list[Finding] = field(default_factory=list[Finding])
    roots: list[tuple[Plugin, str]] = field(default_factory=list[tuple[Plugin, str]])

    def add(self, path: str, file: File) -> None:
        if self.files.setdefault(path, file) != file:
            raise Rejected("OUTPUT_CONFLICT", f"Two outputs claim {path!r}")

    def json(self, path: str, value: Json) -> None:
        self.add(path, File(dumps(value), 0o644))

    def note(self, plugin: str, code: Code, subject: str, detail: str) -> None:
        self.findings.append(Finding(plugin, code, subject, detail))

    def place(self, plugin: Plugin, root: str) -> None:
        """Record where a local plugin's directory lands, so the lock can digest it."""
        self.roots.append((plugin, root))

    def done(self, market: Marketplace) -> Projection:
        self.json(
            self.target.lock_path(market.name),
            lock.build(self.target.name, market, self.roots, self.files),
        )
        return Projection(dict(sorted(self.files.items())), tuple(sorted(self.findings)))

    def payload(self, market: Marketplace, plugin: Plugin, root: Path) -> dict[str, File]:
        """Return the plugin's files with origin-owned manifests removed and roots translated."""
        if isinstance(plugin.source, LocalSource):
            tree = read_tree(root, plugin.source.path)
        elif isinstance(plugin.source, ComposedSource):
            tree = _compose(plugin, root)
        else:
            raise Rejected("INVALID_SHAPE", "A remote plugin has no payload")
        for component in plugin.components:
            prefix = component.path + "/"
            if component.path not in tree and not any(key.startswith(prefix) for key in tree):
                raise Rejected(
                    "MISSING_COMPONENT",
                    f"{plugin.name}: {component.kind.value} {component.name!r} has no files",
                )
        origin = CONVENTIONS.get(market.origin)
        if origin is None:
            raise Rejected("UNSUPPORTED_HOST", f"No conventions for origin {market.origin!r}")
        result = {key: file for key, file in tree.items() if not origin.owns(key)}
        if origin != self.target:
            self._rebase(plugin, origin, result)
            self._translate_hooks(plugin, origin, result)
        return result

    def _rebase(self, plugin: Plugin, origin: Convention, result: dict[str, File]) -> None:
        """Rewrite the origin's plugin-root variable in hook and MCP files."""
        for component in (*plugin.of(Kind.HOOKS), *plugin.of(Kind.MCP)):
            if component.path not in result:
                raise Rejected("INVALID_SHAPE", f"{plugin.name}: {component.path} is not a file")
            if origin.root_name == self.target.root_name:
                continue
            file = result[component.path]
            before = file.data.decode("utf-8", errors="strict")
            after = origin.root_variable.sub(lambda _: self.target.root_token, before)
            if after != before:
                result[component.path] = File(after.encode(), file.mode)
                self.note(
                    plugin.name,
                    Code.REWRITTEN,
                    component.path,
                    f"{origin.root_token} -> {self.target.root_token}; "
                    "target expansion is unverified",
                )

    def _translate_hooks(self, plugin: Plugin, origin: Convention, result: dict[str, File]) -> None:
        """Convert each hook file in place for Claude-format targets; Copilot merges its own."""
        if origin.hooks is not self.target.hooks and self.target.hooks is Format.CLAUDE:
            for component in plugin.of(Kind.HOOKS):
                commands = self.hook_commands(plugin, component, result, origin.hooks)
                result[component.path] = File(
                    hookformat.write(commands, Format.CLAUDE), result[component.path].mode
                )
                self.note(
                    plugin.name,
                    Code.REWRITTEN,
                    component.path,
                    f"Translated {origin.hooks.value} hooks to the {Format.CLAUDE.value} format",
                )

    def hook_commands(
        self, plugin: Plugin, component: Component, files: dict[str, File], form: Format
    ) -> list[hookformat.Command]:
        """Read one hook file, reporting each value the other hook format cannot hold."""

        def drop(subject: str, detail: str) -> None:
            self.note(plugin.name, Code.DROPPED, subject, detail)

        return hookformat.read(files[component.path].data, form, component.path, drop)

    def dropped(self, owner: str, extensions: JsonObject, redundant: JsonObject) -> None:
        """Report each foreign-host extension value that the target cannot hold."""
        for host, sections in sorted(extensions.items()):
            if host == self.target.name or not isinstance(sections, dict):
                continue
            for section, values in sorted(sections.items()):
                if not isinstance(values, dict):
                    continue
                for key, value in sorted(values.items()):
                    if redundant.get(key, object()) != value:
                        self.note(
                            owner,
                            Code.DROPPED,
                            f"{host}.{section}.{key}",
                            f"No {self.target.name} field holds this {host} value",
                        )


def _compose(plugin: Plugin, root: Path) -> dict[str, File]:
    """Assemble a composed plugin's tree; identical bytes may arrive from two sources."""
    tree: dict[str, File] = {}
    placements = [(c.path, c.source) for c in plugin.components]
    placements += [(f.path, f.source) for f in plugin.files]
    for path, source in placements:
        if source is None:
            raise Rejected("INVALID_SHAPE", f"{plugin.name}: {path} names no source")
        for key, file in read_entry(root, source).items():
            target = path + "/" + key if key else path
            if tree.setdefault(target, file) != file:
                raise Rejected("OUTPUT_CONFLICT", f"{plugin.name}: two sources claim {target!r}")
    return tree


def locked(root: Path, convention: Convention, market: Marketplace) -> Marketplace:
    """Verify the tree's lock, if any, and carry its provenance into the IR."""
    path = convention.lock_path(market.name)
    return replace(market, provenance=lock.verify(root, path, convention.name, market))


def redundant_fields(plugin: Plugin) -> JsonObject:
    """IR values that a foreign extension may duplicate without losing information."""
    result: JsonObject = {"name": plugin.name}
    for key, value in (
        ("version", plugin.version),
        ("description", plugin.description),
        ("homepage", plugin.homepage),
        ("repository", plugin.repository),
        ("license", plugin.license),
    ):
        if value is not None:
            result[key] = value
    if plugin.author is not None:
        result["author"] = person_json(plugin.author)
    if plugin.keywords:
        result["keywords"] = list(plugin.keywords)
    return result


def section(extensions: JsonObject, host: str, name: str) -> JsonObject | None:
    sections = extensions.get(host)
    if not isinstance(sections, dict):
        return None
    value = sections.get(name)
    return value if isinstance(value, dict) else None


@dataclass(frozen=True, slots=True)
class Common:
    """Plugin metadata that every supported host spells the same way."""

    version: str | None = None
    description: str | None = None
    author: Person | None = None
    homepage: str | None = None
    repository: str | None = None
    license: str | None = None
    keywords: tuple[str, ...] = ()
    consumed: frozenset[str] = frozenset()


def common(raw: JsonObject) -> Common:
    """Take well-typed shared fields; anything else stays behind as a host extension."""
    consumed: set[str] = set()

    def string(key: str) -> str | None:
        value = raw.get(key)
        if isinstance(value, str) and value:
            consumed.add(key)
            return value
        return None

    author: Person | None = None
    candidate = raw.get("author")
    if (
        isinstance(candidate, dict)
        and set(candidate) <= {"name", "email", "url"}
        and all(isinstance(v, str) and v for v in candidate.values())
        and "name" in candidate
    ):
        author = person(candidate, "author")
        consumed.add("author")
    keywords: tuple[str, ...] = ()
    words = raw.get("keywords")
    if isinstance(words, list) and all(isinstance(w, str) and w for w in words):
        keywords = tuple(str(w) for w in words)
        consumed.add("keywords")
    return Common(
        version=string("version"),
        description=string("description"),
        author=author,
        homepage=string("homepage"),
        repository=string("repository"),
        license=string("license"),
        keywords=keywords,
        consumed=frozenset(consumed),
    )


def plugin_from(
    name: str,
    source: Source,
    shared: Common,
    components: tuple[Component, ...],
    extensions: JsonObject,
) -> Plugin:
    return Plugin(
        name=name,
        source=source,
        version=shared.version,
        description=shared.description,
        author=shared.author,
        homepage=shared.homepage,
        repository=shared.repository,
        license=shared.license,
        keywords=shared.keywords,
        components=tuple(sorted(components, key=lambda c: (list(Kind).index(c.kind), c.path))),
        extensions=extensions,
    )


def manifest_fields(plugin: Plugin) -> JsonObject:
    """Shared fields in a stable order, omitting absent values."""
    result: JsonObject = {"name": plugin.name}
    fields: tuple[tuple[str, Json], ...] = (
        ("version", plugin.version),
        ("description", plugin.description),
        ("author", None if plugin.author is None else person_json(plugin.author)),
        ("homepage", plugin.homepage),
        ("repository", plugin.repository),
        ("license", plugin.license),
        ("keywords", list[Json](plugin.keywords) or None),
    )
    for key, value in fields:
        if value is not None:
            result[key] = value
    return result


def skills_in(files: Iterable[str], directory: str) -> list[Component]:
    found: list[Component] = []
    for key in files:
        rest = key.removeprefix(directory + "/")
        parts = rest.split("/")
        if rest != key and len(parts) == 2 and parts[1] == "SKILL.md":  # noqa: PLR2004
            found.append(Component(Kind.SKILL, parts[0], directory + "/" + parts[0]))
    return found


def merge_hooks(files: dict[str, File], hooks: tuple[Component, ...]) -> File:
    """Concatenate hook groups per event, in component order, into one hooks document."""
    events: dict[str, Json] = {}
    for component in hooks:
        raw = exact(
            obj(load(files[component.path].data, component.path), component.path),
            {"hooks"},
            component.path,
        )
        for event, groups in obj(raw.get("hooks"), component.path + ".hooks").items():
            existing = events.setdefault(event, [])
            if isinstance(existing, list):
                existing.extend(array(groups, f"{component.path}.hooks.{event}"))
    return File(dumps({"hooks": events}), 0o644)


def title(name: str) -> str:
    return " ".join(part[:1].upper() + part[1:] for part in re.split(r"[-_.]+", name) if part)
