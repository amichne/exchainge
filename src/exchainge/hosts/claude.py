"""Claude Code plugin marketplaces: `.claude-plugin/marketplace.json` plus plugin bundles.

Discovery follows Claude Code's default layout: `skills/<name>/SKILL.md`,
`agents/*.md`, `commands/**/*.md`, `hooks/hooks.json`, and `.mcp.json`. Custom
component paths other than `hooks` and `mcpServers` stay in the manifest
extension: a Claude-to-Claude projection keeps them, others report them dropped.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from exchainge.findings import Code
from exchainge.hosts.base import (
    CLAUDE,
    Builder,
    Convention,
    Projection,
    common,
    locked,
    manifest_fields,
    merge_hooks,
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
from exchainge.paths import read_optional, read_required, read_tree, relative

if TYPE_CHECKING:
    from pathlib import Path

    from exchainge.paths import File

CATALOG = ".claude-plugin/marketplace.json"
MANIFEST = ".claude-plugin/plugin.json"
DEFAULT_HOOKS = "hooks/hooks.json"
DEFAULT_MCP = ".mcp.json"


class Claude:
    @property
    def convention(self) -> Convention:
        return CLAUDE

    def ingest(self, root: Path) -> Marketplace:
        raw = obj(load(read_required(root, CATALOG), CATALOG), CATALOG)
        metadata = raw.get("metadata")
        metadata = metadata if isinstance(metadata, dict) else {}
        description = raw.get("description", metadata.get("description"))
        plugin_root = metadata.get("pluginRoot")
        entries = array(raw.get("plugins"), CATALOG + ".plugins")
        extras = without(raw, {"name", "owner", "plugins"})
        market = Marketplace(
            origin=CLAUDE.name,
            name=identity(raw.get("name"), CATALOG + ".name"),
            owner=None if raw.get("owner") is None else person(raw.get("owner"), "owner"),
            description=description if isinstance(description, str) and description else None,
            extensions={"claude": {"marketplace": extras}} if extras else {},
            plugins=unique(
                tuple(
                    self._plugin(
                        root,
                        obj(entry, f"{CATALOG}.plugins[{i}]"),
                        plugin_root if isinstance(plugin_root, str) else None,
                    )
                    for i, entry in enumerate(entries)
                )
            ),
        )
        return locked(root, CLAUDE, market)

    def _plugin(self, root: Path, entry: JsonObject, plugin_root: str | None) -> Plugin:
        name = identity(entry.get("name"), "plugin entry name")
        extension: JsonObject = {}
        entry_extras = without(entry, {"name", "source"})
        if entry_extras:
            extension["entry"] = entry_extras
        source = entry.get("source")
        if isinstance(source, dict):
            return plugin_from(
                name, RemoteSource(CLAUDE.name, source), common(entry), (), {"claude": extension}
            )
        spec = text(source, f"{name}.source")
        if not spec.startswith("./"):
            if plugin_root is None:
                raise Rejected("UNSUPPORTED_SOURCE", f"{name}: bare source needs pluginRoot")
            spec = plugin_root.rstrip("/") + "/" + spec
        path = relative(spec)
        files = read_tree(root, path)
        data = read_optional(root, path + "/" + MANIFEST)
        if data is None:
            extension["manifestless"] = True
            shared = common(entry)
            manifest: JsonObject = {}
        else:
            manifest = obj(load(data, f"{path}/{MANIFEST}"), MANIFEST)
            if manifest.get("name") != name:
                raise Rejected("NAME_MISMATCH", f"{name}: plugin.json names another plugin")
            shared = common(manifest)
        consumed = {"name", *shared.consumed}
        hooks = [DEFAULT_HOOKS] if DEFAULT_HOOKS in files else []
        if isinstance(manifest.get("hooks"), str):
            consumed.add("hooks")
            custom = relative(str(manifest["hooks"]))
            hooks += [] if custom in hooks else [custom]
        mcp = DEFAULT_MCP if DEFAULT_MCP in files else None
        if isinstance(manifest.get("mcpServers"), str):
            consumed.add("mcpServers")
            mcp = relative(str(manifest["mcpServers"]))
        components = [
            *skills_in(files, "skills"),
            *(
                Component(Kind.AGENT, key.removeprefix("agents/").removesuffix(".md"), key)
                for key in files
                if key.startswith("agents/") and key.count("/") == 1 and key.endswith(".md")
            ),
            *(
                Component(Kind.COMMAND, key.removeprefix("commands/").removesuffix(".md"), key)
                for key in files
                if key.startswith("commands/") and key.endswith(".md")
            ),
            *(Component(Kind.HOOKS, h.rsplit("/", 1)[-1].removesuffix(".json"), h) for h in hooks),
            *([] if mcp is None else [Component(Kind.MCP, "mcp", mcp)]),
        ]
        manifest_extras = without(manifest, consumed)
        if manifest_extras:
            extension["manifest"] = manifest_extras
        return plugin_from(
            name,
            LocalSource(path),
            shared,
            tuple(components),
            {"claude": extension} if extension else {},
        )

    def project(self, market: Marketplace, root: Path) -> Projection:
        build = Builder(CLAUDE)
        owner = market.owner
        if owner is None:
            owner = Person(market.name)
            build.note("", Code.DERIVED, "owner", "Claude requires an owner; used the name")
        catalog: JsonObject = {"name": market.name, "owner": person_json(owner)}
        extras = section(market.extensions, "claude", "marketplace")
        if extras is not None:
            catalog.update(without(extras, {"name", "owner", "plugins"}))
        elif market.description is not None:
            catalog["metadata"] = {"description": market.description}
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
        if isinstance(plugin.source, RemoteSource):
            if plugin.source.host != CLAUDE.name:
                build.note(
                    plugin.name,
                    Code.OMITTED,
                    "source",
                    f"A {plugin.source.host} remote source has no Claude equivalent",
                )
                return None
            source: Json = plugin.source.spec
        else:
            source = "./plugins/" + plugin.name
        entry: JsonObject = {"name": plugin.name, "source": source}
        entry_extras = section(plugin.extensions, "claude", "entry")
        if entry_extras is not None:
            entry.update(without(entry_extras, {"name", "source"}))
        elif plugin.description is not None:
            entry["description"] = plugin.description
        if isinstance(plugin.source, RemoteSource):
            return entry

        prefix = "plugins/" + plugin.name + "/"
        files = build.payload(market, plugin, root)
        registration = self._registration(build, plugin, files)
        for key, file in files.items():
            build.add(prefix + key, file)
        build.place(plugin, prefix.rstrip("/"))

        if CLAUDE.name in plugin.extensions and _manifestless(plugin):
            entry.update(registration)
            return entry
        manifest = manifest_fields(plugin)
        manifest.update(registration)
        manifest_extras = section(plugin.extensions, "claude", "manifest")
        if manifest_extras is not None:
            manifest.update(without(manifest_extras, set(manifest)))
        build.json(prefix + MANIFEST, manifest)
        return entry

    def _registration(self, build: Builder, plugin: Plugin, files: dict[str, File]) -> JsonObject:
        """Manifest fields for non-default component paths; may merge hook files in place."""
        registration: JsonObject = {}
        hooks = plugin.of(Kind.HOOKS)
        if len(hooks) == 1 and hooks[0].path != DEFAULT_HOOKS:
            registration["hooks"] = "./" + hooks[0].path
        elif len(hooks) > 1:
            if DEFAULT_HOOKS in files and DEFAULT_HOOKS not in {h.path for h in hooks}:
                raise Rejected("OUTPUT_CONFLICT", f"{plugin.name}: {DEFAULT_HOOKS} is not a hook")
            files[DEFAULT_HOOKS] = merge_hooks(files, hooks)
            build.note(
                plugin.name,
                Code.REWRITTEN,
                DEFAULT_HOOKS,
                f"Merged {len(hooks)} hook files into Claude's single hooks document",
            )
        mcp = plugin.of(Kind.MCP)
        if len(mcp) > 1:
            raise Rejected("INVALID_SHAPE", f"{plugin.name}: Claude accepts one MCP file")
        if mcp and mcp[0].path != DEFAULT_MCP:
            registration["mcpServers"] = "./" + mcp[0].path
        _unregistered(build, plugin)
        return registration


def _unregistered(build: Builder, plugin: Plugin) -> None:
    """Report components outside Claude's default discovery locations."""
    for component in plugin.components:
        if component.kind is Kind.INSTRUCTION:
            reason = "Claude plugins do not register INSTRUCTION components"
        elif not _discovered(component):
            reason = f"Claude does not discover a {component.kind.value} at this path"
        else:
            continue
        build.note(plugin.name, Code.REFERENCE_ONLY, component.path, reason)


def _discovered(component: Component) -> bool:
    """Whether Claude's default layout finds this skill, agent, or command where it sits."""
    path = component.path
    match component.kind:
        case Kind.SKILL:
            return path == "skills/" + component.name
        case Kind.AGENT:
            return path.startswith("agents/") and path.count("/") == 1 and path.endswith(".md")
        case Kind.COMMAND:
            return path.startswith("commands/") and path.endswith(".md")
        case _:
            return True


def _manifestless(plugin: Plugin) -> bool:
    sections = plugin.extensions.get(CLAUDE.name)
    return isinstance(sections, dict) and sections.get("manifestless") is True
