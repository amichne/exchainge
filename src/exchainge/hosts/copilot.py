"""GitHub Copilot CLI plugin marketplaces: `.github/plugin/marketplace.json` plus plugin bundles.

The shapes follow the Copilot output that Slopsentral publishes today and are not
verified against a native Copilot host. A plugin keeps `plugin.json` at its root and
registers one skills directory, one agents directory, and one `hooks.json` in
Copilot's hook format. MCP files and commands are copied as reference material.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from exchainge import hookformat
from exchainge.findings import Code
from exchainge.hookformat import Format
from exchainge.hosts.base import (
    CONVENTIONS,
    COPILOT,
    Builder,
    Convention,
    Projection,
    common,
    locked,
    manifest_fields,
    plugin_from,
    redundant_fields,
    section,
    skills_in,
)
from exchainge.ir import (
    Component,
    Kind,
    LocalSource,
    Marketplace,
    Person,
    Plugin,
    RemoteSource,
    person,
    person_json,
    unique,
)
from exchainge.jsonvalue import (
    Json,
    JsonObject,
    Rejected,
    array,
    identity,
    load,
    obj,
    text,
    without,
)
from exchainge.paths import File, read_required, read_tree, relative

if TYPE_CHECKING:
    from pathlib import Path

TREE = ".github/plugin"
CATALOG = TREE + "/marketplace.json"
MANIFEST = "plugin.json"
HOOKS = "hooks.json"
MODEL_LINE = re.compile(r"(?m)^model\s*:.*\n")


class Copilot:
    @property
    def convention(self) -> Convention:
        return COPILOT

    def ingest(self, root: Path) -> Marketplace:
        raw = obj(load(read_required(root, CATALOG), CATALOG), CATALOG)
        metadata = raw.get("metadata")
        metadata = metadata if isinstance(metadata, dict) else {}
        description = raw.get("description", metadata.get("description"))
        plugin_root = metadata.get("pluginRoot")
        extras = without(raw, {"name", "owner", "plugins"})
        market = Marketplace(
            origin=COPILOT.name,
            name=identity(raw.get("name"), CATALOG + ".name"),
            owner=None if raw.get("owner") is None else person(raw.get("owner"), "owner"),
            description=description if isinstance(description, str) and description else None,
            extensions={"copilot": {"marketplace": extras}} if extras else {},
            plugins=unique(
                tuple(
                    self._plugin(
                        root,
                        obj(entry, f"{CATALOG}.plugins[{i}]"),
                        plugin_root if isinstance(plugin_root, str) else None,
                    )
                    for i, entry in enumerate(array(raw.get("plugins"), CATALOG + ".plugins"))
                )
            ),
        )
        return locked(root, COPILOT, market)

    def _plugin(self, root: Path, entry: JsonObject, plugin_root: str | None) -> Plugin:
        name = identity(entry.get("name"), "plugin entry name")
        extension: JsonObject = {}
        entry_extras = without(entry, {"name", "source"})
        if entry_extras:
            extension["entry"] = entry_extras
        source = entry.get("source")
        if isinstance(source, dict):
            return plugin_from(
                name, RemoteSource(COPILOT.name, source), common(entry), (), {"copilot": extension}
            )
        spec = text(source, f"{name}.source")
        if not spec.startswith("./"):
            if plugin_root is None:
                raise Rejected("UNSUPPORTED_SOURCE", f"{name}: bare source needs pluginRoot")
            spec = plugin_root.rstrip("/") + "/" + spec
        path = relative(spec)
        files = read_tree(root, path)
        manifest = obj(load(read_required(root, path + "/" + MANIFEST), MANIFEST), MANIFEST)
        if manifest.get("name") != name:
            raise Rejected("NAME_MISMATCH", f"{name}: plugin.json names another plugin")
        shared = common(manifest)
        consumed = {"name", *shared.consumed}
        components = _components(files, manifest, consumed)
        manifest_extras = without(manifest, consumed)
        if manifest_extras:
            extension["manifest"] = manifest_extras
        return plugin_from(
            name,
            LocalSource(path),
            shared,
            tuple(components),
            {"copilot": extension} if extension else {},
        )

    def project(self, market: Marketplace, root: Path) -> Projection:
        build = Builder(COPILOT)
        owner = market.owner
        if owner is None:
            owner = Person(market.name)
            build.note("", Code.DERIVED, "owner", "Copilot catalogs name an owner; used the name")
        catalog: JsonObject = {"name": market.name, "owner": person_json(owner)}
        extras = section(market.extensions, "copilot", "marketplace")
        if extras is not None:
            catalog.update(without(extras, {"name", "owner", "plugins"}))
        metadata = catalog.get("metadata")
        metadata = dict(metadata) if isinstance(metadata, dict) else {}
        if market.description is not None and "description" not in catalog:
            _ = metadata.setdefault("description", market.description)
        metadata["pluginRoot"] = TREE
        catalog["metadata"] = metadata
        build.dropped("", market.extensions, {})
        entries: list[Json] = []
        for plugin in market.plugins:
            entry = self._project_plugin(build, market, plugin, root)
            if entry is not None:
                entries.append(entry)
        catalog["plugins"] = entries
        build.json(CATALOG, catalog)
        return build.done(market)

    def _project_plugin(
        self, build: Builder, market: Marketplace, plugin: Plugin, root: Path
    ) -> JsonObject | None:
        build.dropped(plugin.name, plugin.extensions, redundant_fields(plugin))
        entry_extras = section(plugin.extensions, "copilot", "entry")
        if isinstance(plugin.source, RemoteSource):
            if plugin.source.host != COPILOT.name:
                build.note(
                    plugin.name,
                    Code.OMITTED,
                    "source",
                    f"A {plugin.source.host} remote source has no Copilot equivalent",
                )
                return None
            return {"name": plugin.name, "source": plugin.source.spec, **(entry_extras or {})}

        entry: JsonObject = {"name": plugin.name, "source": plugin.name}
        if entry_extras is not None:
            entry.update(without(entry_extras, {"name", "source"}))
        else:
            entry.update(without(manifest_fields(plugin), {"name"}))

        root_path = TREE + "/" + plugin.name
        files = build.payload(market, plugin, root)
        registration = self._registration(build, market, plugin, files)
        for key, file in files.items():
            build.add(root_path + "/" + key, file)
        manifest = manifest_fields(plugin)
        manifest.update(registration)
        manifest_extras = section(plugin.extensions, "copilot", "manifest")
        if manifest_extras is not None:
            manifest.update(without(manifest_extras, set(manifest)))
        build.json(root_path + "/" + MANIFEST, manifest)
        build.place(plugin, root_path)
        return entry

    def _registration(
        self, build: Builder, market: Marketplace, plugin: Plugin, files: dict[str, File]
    ) -> JsonObject:
        """Manifest fields for each registered directory; may write hooks.json and agents."""
        result = self._directories(build, market, plugin, files)
        hooks = self._hooks(build, market, plugin, files)
        if hooks is not None:
            result["hooks"] = hooks
        for component in (
            *plugin.of(Kind.COMMAND),
            *plugin.of(Kind.MCP),
            *plugin.of(Kind.INSTRUCTION),
        ):
            build.note(
                plugin.name,
                Code.REFERENCE_ONLY,
                component.path,
                f"Copilot plugins here do not register {component.kind.value} components",
            )
        return result

    def _directories(
        self, build: Builder, market: Marketplace, plugin: Plugin, files: dict[str, File]
    ) -> JsonObject:
        """Register one skills and one agents directory; other members are reference-only."""
        result: JsonObject = {}
        for kind, field in ((Kind.SKILL, "skills"), (Kind.AGENT, "agents")):
            members = plugin.of(kind)
            if not members:
                continue
            parents = sorted({c.path.rpartition("/")[0] for c in members})
            chosen = field if field in parents else parents[0]
            if chosen:
                result[field] = "./" + chosen
            for component in members:
                if not chosen or component.path.rpartition("/")[0] != chosen:
                    build.note(
                        plugin.name,
                        Code.REFERENCE_ONLY,
                        component.path,
                        f"Copilot registers one {field} directory per plugin",
                    )
                elif kind is Kind.AGENT and market.origin != COPILOT.name:
                    self._strip_model(build, plugin, component, files)
        return result

    def _hooks(
        self, build: Builder, market: Marketplace, plugin: Plugin, files: dict[str, File]
    ) -> str | None:
        """Return the registered hooks path, merging foreign hook files into hooks.json."""
        hooks = plugin.of(Kind.HOOKS)
        if not hooks:
            return None
        if market.origin == COPILOT.name:
            first, *rest = hooks
            if rest:
                raise Rejected("INVALID_SHAPE", f"{plugin.name}: Copilot accepts one hooks file")
            return "./" + first.path
        if HOOKS in files:
            raise Rejected("OUTPUT_CONFLICT", f"{plugin.name}: {HOOKS} is not a hook file")
        origin = CONVENTIONS[market.origin].hooks
        commands = [c for h in hooks for c in build.hook_commands(plugin, h, files, origin)]
        files[HOOKS] = File(hookformat.write(commands, Format.COPILOT), 0o644)
        build.note(
            plugin.name,
            Code.REWRITTEN,
            HOOKS,
            f"Translated {len(hooks)} hook file(s) to Copilot's single hooks document",
        )
        return "./" + HOOKS

    def _strip_model(
        self, build: Builder, plugin: Plugin, agent: Component, files: dict[str, File]
    ) -> None:
        file = files[agent.path]
        document = file.data.decode("utf-8", errors="strict")
        if not document.startswith("---\n"):
            return
        end = document.find("\n---", 4)
        if end < 0:
            return
        header = document[: end + 1]
        stripped = MODEL_LINE.sub("", header)
        if stripped != header:
            files[agent.path] = File((stripped + document[end + 1 :]).encode(), file.mode)
            build.note(
                plugin.name,
                Code.REWRITTEN,
                agent.path,
                "Removed the model field; its value names another host's models",
            )


def _components(
    files: dict[str, File], manifest: JsonObject, consumed: set[str]
) -> list[Component]:
    """Discover registered components; record each manifest field that names one."""

    def directory(key: str) -> str:
        value = manifest.get(key)
        if isinstance(value, str):
            consumed.add(key)
            return relative(value)
        return key

    agents = directory("agents")
    components = [
        *skills_in(files, directory("skills")),
        *(
            Component(Kind.AGENT, _agent_name(key), key)
            for key in files
            if key.startswith(agents + "/")
            and key.count("/") == agents.count("/") + 1
            and key.endswith(".md")
        ),
    ]
    hooks = manifest.get("hooks")
    if isinstance(hooks, str):
        consumed.add("hooks")
        hooks_path = relative(hooks)
        components.append(Component(Kind.HOOKS, _stem(hooks_path), hooks_path))
    elif hooks is None and HOOKS in files:
        components.append(Component(Kind.HOOKS, _stem(HOOKS), HOOKS))
    return components


def _stem(path: str) -> str:
    return path.rsplit("/", 1)[-1].removesuffix(".json")


def _agent_name(path: str) -> str:
    base = path.rsplit("/", 1)[-1]
    return (
        base.removesuffix(".agent.md") if base.endswith(".agent.md") else base.removesuffix(".md")
    )
