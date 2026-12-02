# Evaluation: a standalone marketplace exchange

This document asks whether Slopsentral's marketplace representation, projection, and
host mapping can become an independent tool. The tool would also ingest native
marketplaces, normalize them, and reproject them to sibling hosts. It records the
decision, the evidence behind it, and the next slices.

## Verdict

It is feasible, and the split is clean. About half of Slopsentral's projector is
generic: host manifest shapes, layout, payload copying, root-variable rewriting,
provenance sealing, and atomic publication. The rest is Slopsentral policy: its
source graph, routing evidence, category heuristics, generated adapter text, and
the Amp and Pi entrypoints. The generic half moves here. The policy half stays in
Slopsentral and reaches xchg through IR extensions.

Ingestion adds one new requirement: **projection is lossy, so every loss must be
explicit**. xchg reports each one as a finding. Nothing is dropped silently.

## What v0 proves

| Claim | Evidence |
| --- | --- |
| Claude and Codex marketplaces ingest into one IR | `conformance/cases/*/expected/ir.json` |
| The IR projects to either host | Golden trees under `conformance/cases/*/expected/<host>/` |
| A same-host projection is lossless | `test_projecting_to_the_origin_host_round_trips` re-ingests to an identical IR with no findings |
| Cross-host losses are reported | Golden `<host>.findings.json` per case |
| Python and the Pkl schema agree on the IR | `test_ir_contract.py`: both accept valid documents and reject the same seven invalid ones |
| Output is never partial or replacing | CLI tests for existing, nested, symlinked, and missing-component inputs |
| Every projection is locked, and drift is rejected | `xchg-lock.json` in every golden tree; the `codex-lock-drift` case rejects with `LOCK_MISMATCH` |
| Provenance passes through unchanged | The `codex-locked` case carries `provenance` from its input lock to the IR and to both projections |
| Reprojecting a locked tree is byte-identical | `test_reprojecting_a_locked_projection_is_byte_identical` |

Slopsentral's published Copilot tree (5 plugins, 547 files) passed the same manual
round trip through `copilot`: no findings, every file JSON-equal, and `verify`
accepted the result.

A manual run on Slopsentral's published Codex tree also passed: five plugins and 534
files went through `convert --from codex --to codex` with no findings. Every
manifest came back JSON-equal to the original. It does not run in CI. After the
provenance slice, the same tree (now 545 files) also passed `verify`, and
reprojecting the locked output was byte-identical.

None of this shows that a host loads the output. `claude plugin validate` and native
Codex discovery remain separate evidence.

## Coupling inventory

| Slopsentral owner | Generic | Slopsentral-specific |
| --- | --- | --- |
| `tools/projection/Targets.pkl` | Codex, Claude, and Copilot manifest shapes | `license = "UNLICENSED"` default |
| `tools/projection/Project.pkl` | Layout roots, reference targets, hook path rewriting, catalogs | Category from tags, brand colors, acronym titles, default prompts, `AGENTS.md` adapter text, the instruction-injector special case for Claude |
| `tools/projection/Schema.pkl`, `Decode.pkl` | Reference kinds, safe paths, digests, plan shape | `RESOURCE` paths tied to `skills/*/scripts` and `schemas/` |
| `tools/projection/materialize.py` | Copy plans, conflict detection, digests, seal check | `source/` prefix, Pi inventory |
| `tools/projection/publish_directory.py` | Exclusive atomic rename | — (ported as `src/xchg/publish.py`) |
| `tools/projection/source-graph.mjs` | — | Catalog closure, AJV validation, routing evidence |
| `tools/projection/Amp.pkl`, `Pi.pkl` | Host catalog shapes | Generated JavaScript and TypeScript entrypoints |

## Design

**Referential IR.** The IR names components by path inside each plugin directory. It
does not embed file bytes. `origin` records whose conventions those bytes follow, so
a projection knows what to translate. For example, it rewrites
`${CLAUDE_PLUGIN_ROOT}` to `${PLUGIN_ROOT}` in hook and MCP files.

**Composed plugins.** A producer such as Slopsentral may have no plugin directory at
all. Its plugins reference shared primitives under `source/`. A plugin with source
`COMPOSED` gives each component a `source` path relative to the marketplace root.
Its `files` list support files that are copied but not registered. Projection
copies each source to its `path`. Two sources may place the same path only with
identical bytes; otherwise projection rejects with `OUTPUT_CONFLICT`. The lock
records every placement under `sources`, so a projected file can be traced to its
authored origin. Ingest never produces a composed plugin: a projected tree is its
own source.

**Shared fields plus host extensions.** Fields every host spells the same way are
first-class: name, version, description, author, homepage, repository, license,
keywords, and components. Everything else is kept verbatim under
`extensions.<host>.<section>`. A same-host projection restores those values. A
cross-host projection reports each one as `DROPPED`, unless an IR field already
holds the same value.

**Findings, not silence.** Each projection returns findings with one of five codes:

| Code | Meaning |
| --- | --- |
| `DERIVED` | A required target field was synthesized, such as a Claude owner or a Codex interface |
| `DROPPED` | A value has no slot on the target |
| `REFERENCE_ONLY` | The files are copied, but the target does not register them, such as Claude agents on Codex |
| `OMITTED` | A whole plugin is absent, such as a GitHub source on Codex |
| `REWRITTEN` | Payload bytes changed, such as a root variable or merged hook files |

**Slopsentral's policy becomes input.** Slopsentral computes a Codex category, brand
color, or default prompt and writes it to `extensions.codex`. xchg emits it and
derives nothing. The source graph, evidence checks, and adapter text stay in
Slopsentral.

## Pkl as the IR contract

**Decision:** `schema/Ir.pkl` is the language-neutral IR contract. It replaces a
hand-written JSON Schema.

Pkl expresses the IR's constraints directly. Examples are identities, normalized
relative paths, closed component kinds, the discriminated source union, and unique
plugin names. Slopsentral already uses Pkl for the same purpose.

Caveat: Pkl checks constraints when it evaluates a value, not when host-language
code compiles. Generated bindings such as `pkl-gen-go` carry the *shape*: structs,
optional fields, and literal unions. Refinements such as `String(matches(...))`
become plain strings in the generated code. That leaves two ways to enforce
refinements:

1. Decode through the Pkl evaluator at runtime. This is what `pkl-go` does, and it
   needs the `pkl` binary.
2. Reimplement the checks in the native decoder. Shared fixtures keep the two
   honest. v0 does this.

Pkl is less suited to the ingestion and projection logic itself. That logic walks
files, rewrites bytes, merges hook documents, and works in both directions. It
stays in code.

## Provenance

Slopsentral seals a projection in two phases. It evaluates the plan, digests the
materialized payloads, then evaluates again with those digests and checks that
nothing moved. That design follows from a Pkl plan that must name digests it
cannot compute itself. xchg computes the files in code, so one pass is enough:
it projects every file, then digests the final bytes into the lock.

Three choices differ from Slopsentral's `marketplace-lock.json`:

- **Per-file digests, not per component.** A component-level lock depends on what
  the target registers. Codex does not register Claude agents, so re-ingesting a
  Codex projection finds fewer components than the IR that produced it. Per-file
  digests are host-neutral, name the exact file that drifted, and catch added files.
- **Executable bits are locked.** Git preserves them, and a script that loses its
  bit breaks as surely as one whose bytes change.
- **Provenance is input.** `sourceDigest` and `generatedAt` come from the IR,
  stated by the producer. xchg reads no clock and no Git state, so identical
  inputs give identical locks.

Ingest verifies a lock whenever one is present. A stale lock fails loudly rather
than passing on provenance that no longer describes the tree. To re-ingest an
edited tree on purpose, delete its lock.

## Gaps in v0

- **Hosts.** Claude, Codex, Copilot, Amp, and Pi are covered. Decision
  (2026-11-30): xchg generates entrypoints from the IR, and Slopsentral
  supplies only policy through extensions. Pi's hook runtime (`adapter.ts`,
  `controls.ts`) manages Slopsentral's private Python runtime and settings. It stays
  a Slopsentral file that the IR names. xchg generates the entrypoint that
  loads it.
- **Pi conventions (unverified natively).** Taken from Slopsentral's `Pi.pkl`:
  - The tree is `.pi/<marketplace>`. It holds a `{name, plugins: [{name, path}]}`
    catalog and an aggregate `<marketplace>-pi` package that lists every plugin's
    resources. Each skill name appears once.
  - Each plugin is a `<marketplace>-pi-<plugin>` package with `keywords:
    ["pi-package", ...]` and a `pi` block of skills, prompts, and extensions.
  - Agents become `prompts/<marketplace>-<agent>.md` with only a `description`.
    Commands are registered as prompts unchanged.
  - With `extensions.pi.entrypoint.runtime`, `native.ts` calls that module's
    `register` with Slopsentral's adapter JSON. Only `SessionStart`,
    `UserPromptSubmit`, and `Stop` command hooks at `hooks/<name>.hooks.json`
    register. Matchers are reported as `DROPPED`, and timeouts default to 30.
  - Without a runtime, `native.ts` appends instruction files to the system prompt,
    and hooks are `REFERENCE_ONLY`.
  - The API import, `@earendil-works/pi-coding-agent`, is copied from Slopsentral.
  - Slopsentral-only details stay in Slopsentral and arrive through
    `extensions.pi.package` or a Pi-specific IR: `engines`, the empty root
    `AGENTS.md`, `native-inventory.json`, and the filter that drops `-context`
    hooks. The lock covers what `native-inventory.json` did.
- **Amp conventions (unverified natively).** Taken from Slopsentral's `harness/amp`
  branch:
  - The catalog is `{name, plugins: [{name, path}]}`.
  - Each bundle has a `package.json` with `type: module` and an `index.js`.
  - `index.js` registers every skill and returns every instruction as hidden
    `agent.start` context. It uses Slopsentral's template text exactly.
  - The optional `extensions.amp.entrypoint.skillResultGuidance` adds Slopsentral's
    text to scripted skill loads.
  - The optional `extensions.amp.entrypoint.instructionLoader` names a module inside
    the plugin that exports `loadInstructions(baseUrl, paths)`. `index.js` imports it
    and uses the blocks it returns in place of reading each instruction file. The
    path must name a plugin file, or projection rejects with `INVALID_EXTENSION`.
  - Ingest accepts only an `index.js` that xchg would generate; otherwise it
    rejects with `UNSUPPORTED_ENTRYPOINT`.
  - Slopsentral's `capabilities.json` is Slopsentral's own declaration. It arrives
    as a composed file, not as xchg output.
- **Hook semantics.** Event names pass through without validation, so Claude's
  `SessionStart` reaches Copilot unchanged and Copilot's `sessionStart` reaches
  Claude unchanged. Slopsentral publishes Claude-style names to Copilot today. The
  `${PLUGIN_ROOT}` variable for Codex and Copilot is taken from Slopsentral's
  current output, and native expansion is unverified, especially inside `.mcp.json`.
- **Claude custom paths.** Custom `commands`, `agents`, and `skills` paths, and
  inline `hooks` or `mcpServers` objects, are kept only as extensions.
- **Codex agents.** Slopsentral's `agents/*.toml` files are copied but not modeled.
- **Provenance.** Ported as `xchg-lock.json`; see [Provenance](#provenance).
  Slopsentral's `sourcePath` mapping from authored source to plugin paths is not
  carried. It belongs to the Slopsentral adapter slice.
- **Copilot conventions (unverified natively).** All of the following are taken
  from Slopsentral's published `.github/plugin` tree and not checked against
  Copilot CLI:
  - `plugin.json` sits at the plugin root.
  - The catalog uses bare sources under `metadata.pluginRoot`.
  - Each plugin registers one skills directory, one agents directory, and one
    `hooks.json` (`{"version": 1, "hooks": {Event: [{"type": "command", "bash",
    "matcher", "timeoutSec"}]}}`).
  - MCP files and commands are not registered.
  - A `model:` frontmatter line is removed from foreign agents, because its value
    names another host's models.

  The lock at `.github/plugin/xchg-lock.json` is new: Slopsentral writes no lock
  for Copilot.
- **Hook translation.** Only command hooks cross between the Claude and Copilot
  formats. The core fields are the command, matcher, and timeout. Anything else,
  such as Codex `statusMessage` or Copilot `powershell`, is reported as `DROPPED`.
  Slopsentral drops these fields from its Copilot `hooks.json` today without
  reporting them.
- **Formatting.** Round trips are equal as JSON, not byte for byte.
- **Instructions.** `INSTRUCTION` is an IR kind. Claude, Codex, and Copilot have no
  native instruction registration, so they report it as `REFERENCE_ONLY`.
  Slopsentral delivers instructions on those hosts through its own hooks and
  `AGENTS.md` adapter, which stay Slopsentral policy. Amp and Pi will register them.
- **Remote sources.** They are carried but never fetched. A cross-host remote
  source is omitted, even when the target could express an equivalent Git source.

## Next slices

Each slice is one pull request with its own fixtures.

1. **Provenance.** Done: a host-neutral `xchg-lock.json`, verified on ingest.
2. **Copilot host.** Done: ingest, projection, and hook-format translation.
3. **Composition and instructions.** Done: `COMPOSED` plugins, component sources,
   support `files`, the `INSTRUCTION` kind, and lock `sources`.
4. **Amp and Pi hosts.** Done. Pi's hook runtime stays a Slopsentral file that the
   IR names.
5. **Slopsentral adapter.**
   - **Shadow: done** (amichne/slopsentral#184). xchg is public. Slopsentral
     pins it by commit, emits IR from its source graph, and its CI compares
     xchg's projection of every harness with the native output against a
     reviewed baseline. The only differences:
     - the lock is renamed;
     - Pi omits Slopsentral's empty root `AGENTS.md` and `native-inventory.json`;
     - Pi hook files hold raw commands.
   - **Cutover: pending approval.** Publish xchg's trees and delete
     `tools/projection`. This changes what Slopsentral delivers to users, so it
     needs the owner's explicit go-ahead.
6. **Git source mapping.** Map Claude `github` and `url` sources to their Codex
   equivalents where one exists.
7. **Go port.** Generate structs from `Ir.pkl` with `pkl-gen-go`. Port `jsonvalue`,
   `ir`, the hosts, and `publish`, in that order. Run the same `conformance/`
   directory. `golang.org/x/sys/unix` exposes the exclusive rename calls on Darwin
   and Linux. The port is done when the Go binary passes every case and the Python
   tree can be deleted.

The Go port stays cheap because the contract does not live in Python. It lives in
`schema/Ir.pkl`, `conformance/`, and the CLI's JSON outcomes.
