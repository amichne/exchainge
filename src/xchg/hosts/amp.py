"""Amp directory plugins: `.amp/plugins/marketplace.json` plus bundles with a generated `index.js`.

The entrypoint registers every skill and returns every instruction file as hidden
context when an agent starts, read directly or through a producer-supplied loader
module (`extensions.amp.entrypoint.instructionLoader`). Agents, commands, hooks, and MCP files are copied as
reference material. The shapes follow Slopsentral's published `harness/amp` output;
native Amp discovery is unverified here.

Ingest accepts only an `index.js` that this module would generate: it parses the
registered lists, regenerates the file, and requires identical bytes.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from xchg.findings import Code
from xchg.hosts.base import (
    AMP,
    Builder,
    Common,
    Convention,
    Projection,
    locked,
    plugin_from,
    redundant_fields,
    section,
)
from xchg.ir import Component, Kind, LocalSource, Marketplace, Plugin, RemoteSource, unique
from xchg.jsonvalue import (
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
from xchg.paths import File, read_required, read_tree, relative

if TYPE_CHECKING:
    from pathlib import Path

TREE = ".amp/plugins"
CATALOG = TREE + "/marketplace.json"
ENTRYPOINT = "index.js"
PACKAGE = "package.json"
DESCRIPTION_LIMIT = 300
GUIDANCE = "skillResultGuidance"
LOADER = "instructionLoader"
LOADER_CALL = "loadInstructions(new URL('.', import.meta.url), "

_PARTS = re.compile(
    r"export const description = (?P<description>\".*\");\n.*?"
    r"const instructions = (?:loadInstructions\(new URL\('\.', import\.meta\.url\), )?"
    r"(?P<instructions>\[.*?\])(?:\);\n|\n    \.map).*?"
    r"for \(const path of (?P<skills>\[.*?\])\) \{"
    r"(?:.*?const guidance = (?P<guidance>\".*?\");\n)?",
    re.DOTALL,
)
_LOADER_IMPORT = re.compile(
    r"^import \{ loadInstructions \} from '\./(?P<loader>[^']+)';$", re.MULTILINE
)


def _literal(value: Json) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False)


@dataclass(frozen=True, slots=True)
class Options:
    """Optional entrypoint behavior, from `extensions.amp.entrypoint`.

    `guidance` is text appended to scripted skill loads. `loader` is a module inside the
    plugin that exports `loadInstructions(baseUrl, paths)`; it returns the context blocks
    in place of reading each instruction file.
    """

    guidance: str | None = None
    loader: str | None = None


def entrypoint(
    plugin: str,
    description: str,
    instructions: list[str],
    skills: list[str],
    options: Options,
) -> bytes:
    """Render the Amp entrypoint."""
    guidance, loader = options.guidance, options.loader
    if loader is None:
        head = (
            "import { existsSync, readFileSync } from 'node:fs';\n"
            if guidance is not None
            else "import { readFileSync } from 'node:fs';\n"
        )
        load = (
            f"  const instructions = {_literal(list[Json](instructions))}\n"
            "    .map(path => readFileSync(new URL(path, import.meta.url), 'utf8').trim());\n"
        )
    else:
        head = ("import { existsSync } from 'node:fs';\n" if guidance is not None else "") + (
            f"import {{ loadInstructions }} from './{loader}';\n"
        )
        load = f"  const instructions = {LOADER_CALL}{_literal(list[Json](instructions))});\n"
    body = (
        f"\nexport const description = {_literal(description)};\n\n"
        "export default async function (amp) {\n"
        "  // Read required context before registering anything; a missing payload fails loading.\n"
        + load
    )
    if guidance is None:
        body += (
            f"  for (const path of {_literal(list[Json](skills))}) {{\n"
            "    await amp.registerSkill({ path });\n"
            "  }\n"
        )
    else:
        body += (
            "  const scriptedSkills = new Set();\n"
            f"  for (const path of {_literal(list[Json](skills))}) {{\n"
            "    await amp.registerSkill({ path });\n"
            "    if (existsSync(new URL(path + '/scripts/', import.meta.url))) {\n"
            f"      scriptedSkills.add({_literal(plugin + ':')} + path.slice('skills/'.length));\n"
            "    }\n"
            "  }\n"
        )
    body += (
        "  amp.on('agent.start', () => instructions.length === 0 ? undefined : ({\n"
        "    message: { content: instructions.join('\\n\\n'), display: false },\n"
        "  }));\n"
    )
    if guidance is not None:
        body += (
            "  if (scriptedSkills.size === 0) return;\n"
            f"  const guidance = {_literal(guidance)};\n"
            "  amp.on('tool.result', ({ tool, input, status, output }) => {\n"
            "    if (tool !== 'skill' || status !== 'done' || !scriptedSkills.has(input?.name)\n"
            "      || !Array.isArray(output?.content) "
            "|| output.content.some(part => part?.text === guidance)) return;\n"
            "    return { status, output: { ...output, content: [...output.content, "
            "{ type: 'text', text: guidance }] } };\n"
            "  });\n"
        )
    return (head + body + "}\n").encode()


class Amp:
    @property
    def convention(self) -> Convention:
        return AMP

    def ingest(self, root: Path) -> Marketplace:
        raw = obj(load(read_required(root, CATALOG), CATALOG), CATALOG)
        extras = without(raw, {"name", "plugins"})
        market = Marketplace(
            origin=AMP.name,
            name=identity(raw.get("name"), CATALOG + ".name"),
            extensions={"amp": {"marketplace": extras}} if extras else {},
            plugins=unique(
                tuple(
                    self._plugin(root, obj(entry, f"{CATALOG}.plugins[{i}]"))
                    for i, entry in enumerate(array(raw.get("plugins"), CATALOG + ".plugins"))
                )
            ),
        )
        return locked(root, AMP, market)

    def _plugin(self, root: Path, entry: JsonObject) -> Plugin:
        name = identity(entry.get("name"), "plugin entry name")
        path = TREE + "/" + relative(text(entry.get("path"), f"{name}.path"))
        extension: JsonObject = {}
        entry_extras = without(entry, {"name", "path"})
        if entry_extras:
            extension["entry"] = entry_extras
        _ = read_tree(root, path)
        package = obj(load(read_required(root, path + "/" + PACKAGE), PACKAGE), PACKAGE)
        version = package.get("version")
        package_extras = without(package, {"type", "version"})
        if package_extras:
            extension["package"] = package_extras
        script = read_required(root, path + "/" + ENTRYPOINT)
        parts = _PARTS.search(script.decode("utf-8", errors="strict"))
        if parts is None:
            raise Rejected("UNSUPPORTED_ENTRYPOINT", f"{name}: index.js is not a generated entry")
        description = str(json.loads(parts["description"]))
        instructions = [str(p) for p in json.loads(parts["instructions"])]
        skills = [str(p) for p in json.loads(parts["skills"])]
        guidance = None if parts["guidance"] is None else str(json.loads(parts["guidance"]))
        found = _LOADER_IMPORT.search(script.decode("utf-8"))
        loader = None if found is None else relative(found["loader"])
        if entrypoint(name, description, instructions, skills, Options(guidance, loader)) != script:
            raise Rejected("UNSUPPORTED_ENTRYPOINT", f"{name}: index.js is not a generated entry")
        options: JsonObject = {}
        if guidance is not None:
            options[GUIDANCE] = guidance
        if loader is not None:
            options[LOADER] = loader
        if options:
            extension["entrypoint"] = options
        components = [
            *(Component(Kind.SKILL, relative(p).rsplit("/", 1)[-1], relative(p)) for p in skills),
            *(Component(Kind.INSTRUCTION, _stem(relative(p)), relative(p)) for p in instructions),
        ]
        shared = Common(
            version=version if isinstance(version, str) and version else None,
            description=description or None,
        )
        return plugin_from(
            name,
            LocalSource(path),
            shared,
            tuple(components),
            {"amp": extension} if extension else {},
        )

    def project(self, market: Marketplace, root: Path) -> Projection:
        build = Builder(AMP)
        catalog: JsonObject = {"name": market.name}
        extras = section(market.extensions, "amp", "marketplace")
        if extras is not None:
            catalog.update(without(extras, {"name", "plugins"}))
        for field, value in (("owner", market.owner), ("description", market.description)):
            if value is not None:
                build.note("", Code.DROPPED, field, "Amp catalogs have no such field")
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
            build.note(plugin.name, Code.OMITTED, "source", "Amp catalogs list only local bundles")
            return None
        for field, value in (
            ("author", plugin.author),
            ("homepage", plugin.homepage),
            ("repository", plugin.repository),
            ("license", plugin.license),
            ("keywords", plugin.keywords or None),
        ):
            if value is not None:
                build.note(plugin.name, Code.DROPPED, field, "Amp bundles have no such field")
        entry: JsonObject = {"name": plugin.name, "path": plugin.name}
        entry_extras = section(plugin.extensions, "amp", "entry")
        if entry_extras is not None:
            entry.update(without(entry_extras, {"name", "path"}))
        root_path = TREE + "/" + plugin.name
        files = build.payload(market, plugin, root)
        for key, file in files.items():
            build.add(root_path + "/" + key, file)
        package: JsonObject = {"type": "module"}
        if plugin.version is not None:
            package["version"] = plugin.version
        package_extras = section(plugin.extensions, "amp", "package")
        if package_extras is not None:
            package.update(without(package_extras, {"type", "version"}))
        build.json(root_path + "/" + PACKAGE, package)
        build.add(root_path + "/" + ENTRYPOINT, File(self._entrypoint(build, plugin, files), 0o644))
        build.place(plugin, root_path)
        return entry

    def _entrypoint(self, build: Builder, plugin: Plugin, files: dict[str, File]) -> bytes:
        description = plugin.description or ""
        if plugin.description is None:
            build.note(plugin.name, Code.DERIVED, "description", "Amp exports an empty description")
        elif len(description) > DESCRIPTION_LIMIT:
            description = description[:DESCRIPTION_LIMIT]
            build.note(
                plugin.name,
                Code.REWRITTEN,
                "description",
                f"Truncated to {DESCRIPTION_LIMIT} characters for the Amp export",
            )
        options = section(plugin.extensions, "amp", "entrypoint") or {}
        guidance = options.get(GUIDANCE)
        loader = options.get(LOADER)
        if loader is not None:
            if not isinstance(loader, str):
                raise Rejected("INVALID_EXTENSION", f"{plugin.name}: {LOADER} must be a path")
            loader = relative(loader)
            if loader not in files:
                raise Rejected(
                    "INVALID_EXTENSION", f"{plugin.name}: {LOADER} {loader} is not a plugin file"
                )
        for component in plugin.components:
            if component.kind not in {Kind.SKILL, Kind.INSTRUCTION}:
                build.note(
                    plugin.name,
                    Code.REFERENCE_ONLY,
                    component.path,
                    f"Amp bundles do not register {component.kind.value} components",
                )
        return entrypoint(
            plugin.name,
            description,
            [c.path for c in sorted(plugin.of(Kind.INSTRUCTION), key=lambda c: c.name)],
            [c.path for c in sorted(plugin.of(Kind.SKILL), key=lambda c: c.name)],
            Options(guidance if isinstance(guidance, str) else None, loader),
        )


def _stem(path: str) -> str:
    base = path.rsplit("/", 1)[-1]
    return base.rsplit(".", 1)[0] if "." in base else base
