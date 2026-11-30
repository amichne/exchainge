# exchainge

Move agent plugin marketplaces between hosts. Exchainge ingests a native
marketplace into a host-neutral IR and projects that IR to any supported host. It
reports every value the target cannot hold.

| Host | Catalog | Plugin manifest |
| --- | --- | --- |
| `claude` | `.claude-plugin/marketplace.json` | `plugins/<name>/.claude-plugin/plugin.json` |
| `codex` | `.agents/plugins/marketplace.json` | `.agents/plugins/<name>/.codex-plugin/plugin.json` |

## Use

The command needs [uv](https://docs.astral.sh/uv/) and no other runtime
dependencies.

```sh
bin/exchainge ingest  --from claude --source ./market > market.ir.json
bin/exchainge project --to codex --ir market.ir.json --source ./market --out /tmp/codex
bin/exchainge convert --from claude --to codex --source ./market --out /tmp/codex
```

`--out` must be a new directory outside the source. Exchainge builds the whole
tree beside it, then renames it into place atomically. It never replaces an
existing directory.

`project` and `convert` print one JSON outcome to stdout and exit 0:

```json
{"type": "PROJECTED", "from": "claude", "to": "codex", "plugins": 2, "files": 10,
 "out": "/tmp/codex", "findings": [
   {"plugin": "formatter", "code": "OMITTED", "subject": "source",
    "detail": "A claude remote source has no Codex equivalent"}]}
```

A rejection prints `{"type": "REJECTED", "code": ..., "message": ...}` to stderr and
exits 1, leaving no output behind. Usage errors exit 2.

## Findings

| Code | Meaning |
| --- | --- |
| `DERIVED` | A required target field was synthesized |
| `DROPPED` | A value has no slot on the target |
| `REFERENCE_ONLY` | The files are copied, but the target does not register them |
| `OMITTED` | A whole plugin is absent |
| `REWRITTEN` | Payload bytes changed, such as a root variable |

A same-host projection produces no findings.

## Contract

- [`schema/Ir.pkl`](schema/Ir.pkl) defines the IR. `schema/Check.pkl` validates an
  IR file: `pkl eval -p input=file:///abs/market.ir.json schema/Check.pkl`.
- [`conformance/`](conformance) holds the executable specification. Each case has
  native input trees, the golden IR, golden projections, and findings. There are
  also IR documents that every implementation must accept or reject.
- [`docs/evaluation.md`](docs/evaluation.md) explains the design, the decision to use
  Pkl, the gaps in v0, and the path to a Go implementation.

## Develop

```sh
bin/check   # uv sync, ruff format and lint, strict pyright, pytest
```

The tests need Pkl 0.32 or later on `PATH`, or `PKL_BIN` set to its path. CI pins
0.33.0. To regenerate the goldens after an intended change, run
`EXCHAINGE_UPDATE_GOLDENS=1 uv run pytest -k golden`, then review the diff.
