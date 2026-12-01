"""Codex plugin marketplaces: `.agents/plugins/marketplace.json` plus `.codex-plugin` bundles.

The shapes follow the Codex output that Slopsentral publishes today. Codex
registers skills, hook files, and an MCP file through the plugin manifest;
other component kinds are copied as reference material.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from exchainge.findings import Code
from exchainge.hosts.base import (
    CODEX,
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
    title,
)
from exchainge.ir import (
    Component,
    Kind,
    LocalSource,
    Marketplace,
    Plugin,
    RemoteSource,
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
    texts,
    without,
)
from exchainge.paths import read_required, read_tree, relative

if TYPE_CHECKING:
    from pathlib import Path

TREE = ".agents/plugins"
CATALOG = TREE + "/marketplace.json"
MANIFEST = ".codex-plugin/plugin.json"
SHORT_DESCRIPTION = 72
DEFAULT_CATEGORY = "Productivity"


class Codex:
    @property
    def convention(self) -> Convention:
        return CODEX

    def ingest(self, root: Path) -> Marketplace:
        raw = obj(load(read_required(root, CATALOG), CATALOG), CATALOG)
        extras = without(raw, {"name", "plugins"})
        market = Marketplace(
            origin=CODEX.name,
            name=identity(raw.get("name"), CATALOG + ".name"),
            extensions={"codex": {"marketplace": extras}} if extras else {},
            plugins=unique(
                tuple(
                    self._plugin(root, obj(entry, f"{CATALOG}.plugins[{i}]"))
                    for i, entry in enumerate(array(raw.get("plugins"), CATALOG + ".plugins"))
                )
            ),
        )
        return locked(root, CODEX, market)

    def _plugin(self, root: Path, entry: JsonObject) -> Plugin:
        name = identity(entry.get("name"), "plugin entry name")
        extension: JsonObject = {}
        entry_extras = without(entry, {"name", "source"})
        if entry_extras:
            extension["entry"] = entry_extras
        source = obj(entry.get("source"), f"{name}.source")
        if source.get("source") != "local":
            return plugin_from(
                name, RemoteSource(CODEX.name, source), common(entry), (), {"codex": extension}
            )
        path = relative(text(source.get("path"), f"{name}.source.path"))
        files = read_tree(root, path)
        manifest = obj(load(read_required(root, path + "/" + MANIFEST), MANIFEST), MANIFEST)
        if manifest.get("name") != name:
            raise Rejected("NAME_MISMATCH", f"{name}: plugin.json names another plugin")
        shared = common(manifest)
        consumed = {"name", *shared.consumed}
        components: list[Component] = []
        if isinstance(manifest.get("skills"), str):
            consumed.add("skills")
            components += skills_in(files, relative(str(manifest["skills"])))
        hooks = manifest.get("hooks")
        if hooks is not None:
            consumed.add("hooks")
            for hook in (hooks,) if isinstance(hooks, str) else texts(hooks, f"{name}.hooks"):
                hook_path = relative(hook)
                stem = hook_path.rsplit("/", 1)[-1].removesuffix(".json")
                components.append(Component(Kind.HOOKS, stem, hook_path))
        if isinstance(manifest.get("mcpServers"), str):
            consumed.add("mcpServers")
            components.append(Component(Kind.MCP, "mcp", relative(str(manifest["mcpServers"]))))
        manifest_extras = without(manifest, consumed)
        if manifest_extras:
            extension["manifest"] = manifest_extras
        return plugin_from(
            name,
            LocalSource(path),
            shared,
            tuple(components),
            {"codex": extension} if extension else {},
        )

    def project(self, market: Marketplace, root: Path) -> Projection:
        build = Builder(CODEX)
        catalog: JsonObject = {"name": market.name}
        extras = section(market.extensions, "codex", "marketplace")
        if extras is not None:
            catalog.update(without(extras, {"name", "plugins"}))
        else:
            catalog["interface"] = {"displayName": title(market.name)}
            build.note("", Code.DERIVED, "interface.displayName", "Title-cased marketplace name")
        for field, value in (("owner", market.owner), ("description", market.description)):
            if value is not None:
                build.note("", Code.DROPPED, field, "Codex marketplaces have no such field")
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
        entry_extras = section(plugin.extensions, "codex", "entry")
        if isinstance(plugin.source, RemoteSource):
            if plugin.source.host != CODEX.name:
                build.note(
                    plugin.name,
                    Code.OMITTED,
                    "source",
                    f"A {plugin.source.host} remote source has no Codex equivalent",
                )
                return None
            return {"name": plugin.name, "source": plugin.source.spec, **(entry_extras or {})}

        root_path = TREE + "/" + plugin.name
        entry: JsonObject = {
            "name": plugin.name,
            "source": {"source": "local", "path": "./" + root_path},
        }
        if entry_extras is not None:
            entry.update(without(entry_extras, {"name", "source"}))
        else:
            entry["policy"] = {"installation": "AVAILABLE", "authentication": "ON_INSTALL"}
            entry["category"] = DEFAULT_CATEGORY
            build.note(plugin.name, Code.DERIVED, "entry.policy", "Codex default policy")
            build.note(plugin.name, Code.DERIVED, "entry.category", DEFAULT_CATEGORY)

        files = build.payload(market, plugin, root)
        for key, file in files.items():
            build.add(root_path + "/" + key, file)
        build.place(plugin, root_path)
        manifest = manifest_fields(plugin)
        manifest.update(self._registration(build, plugin))
        manifest_extras = section(plugin.extensions, "codex", "manifest")
        if manifest_extras is not None:
            manifest.update(without(manifest_extras, set(manifest)))
        if "interface" not in manifest:
            manifest["interface"] = _interface(market, plugin, manifest, entry)
            build.note(plugin.name, Code.DERIVED, "manifest.interface", "From shared metadata")
        build.json(root_path + "/" + MANIFEST, manifest)
        return entry

    def _registration(self, build: Builder, plugin: Plugin) -> JsonObject:
        result: JsonObject = {}
        skills = plugin.of(Kind.SKILL)
        directories = sorted({s.path.rpartition("/")[0] for s in skills})
        if directories:
            chosen = "skills" if "skills" in directories else directories[0]
            if chosen:
                result["skills"] = "./" + chosen + "/"
            for skill in skills:
                if skill.path != chosen + "/" + skill.name:
                    build.note(
                        plugin.name,
                        Code.REFERENCE_ONLY,
                        skill.path,
                        "Codex registers one skills directory per plugin",
                    )
        hooks = plugin.of(Kind.HOOKS)
        if hooks:
            result["hooks"] = ["./" + h.path for h in hooks]
        mcp = plugin.of(Kind.MCP)
        if len(mcp) > 1:
            raise Rejected("INVALID_SHAPE", f"{plugin.name}: Codex accepts one MCP file")
        if mcp:
            result["mcpServers"] = "./" + mcp[0].path
        for component in (
            *plugin.of(Kind.AGENT),
            *plugin.of(Kind.COMMAND),
            *plugin.of(Kind.INSTRUCTION),
        ):
            build.note(
                plugin.name,
                Code.REFERENCE_ONLY,
                component.path,
                f"Codex plugins do not register {component.kind.value} components",
            )
        return result


def _interface(
    market: Marketplace, plugin: Plugin, manifest: JsonObject, entry: JsonObject
) -> JsonObject:
    developer = plugin.author or market.owner
    category = entry.get("category")
    result: JsonObject = {"displayName": title(plugin.name)}
    if plugin.description is not None:
        short = plugin.description
        if len(short) > SHORT_DESCRIPTION:
            short = short[: SHORT_DESCRIPTION - 3].rstrip() + "..."
        result["shortDescription"] = short
        result["longDescription"] = plugin.description
    if developer is not None:
        result["developerName"] = person_json(developer)["name"]
    result["category"] = category if isinstance(category, str) else DEFAULT_CATEGORY
    writes = "skills" in manifest or "hooks" in manifest
    result["capabilities"] = ["Interactive", "Write"] if writes else ["Interactive"]
    if plugin.homepage is not None:
        result["websiteURL"] = plugin.homepage
    return result
