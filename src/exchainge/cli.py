"""Command-line boundary: parse arguments, run one operation, and print one JSON outcome."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from exchainge import ir, lock
from exchainge.hosts import HOSTS
from exchainge.jsonvalue import JsonObject, Rejected, dumps, load
from exchainge.publish import fresh_target, publish

if TYPE_CHECKING:
    from collections.abc import Sequence

    from exchainge.hosts.base import Projection


def _parser() -> argparse.ArgumentParser:
    hosts = sorted(HOSTS)
    parser = argparse.ArgumentParser(
        prog="exchainge", description="Ingest, normalize, and reproject plugin marketplaces."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    options = {
        "--from": ("origin", hosts, "Host to ingest"),
        "--to": ("target", hosts, "Host to project"),
        "--ir": (None, None, "IR JSON file"),
        "--source": (None, None, "Marketplace root that local paths are relative to"),
        "--out": (None, None, "New directory to create; it must not exist"),
    }
    for name, summary, flags in (
        ("ingest", "Print the IR of a native marketplace.", ("--from", "--source")),
        (
            "verify",
            "Check a projected marketplace against its exchainge lock.",
            ("--from", "--source"),
        ),
        (
            "project",
            "Project an IR file into a new directory.",
            ("--to", "--ir", "--source", "--out"),
        ),
        (
            "convert",
            "Ingest one host and project another.",
            ("--from", "--to", "--source", "--out"),
        ),
    ):
        command = commands.add_parser(name, help=summary)
        for flag in flags:
            dest, choices, usage = options[flag]
            _ = command.add_argument(flag, required=True, dest=dest, choices=choices, help=usage)
    return parser


def _source(value: str) -> Path:
    path = Path(value)
    if path.is_symlink() or not path.is_dir():
        raise Rejected("UNSAFE_PATH", "The source must be a real directory")
    return path.resolve()


def _write(market: ir.Marketplace, target_host: str, source: Path, out: str) -> JsonObject:
    target = fresh_target(out, source)
    projection: Projection = HOSTS[target_host].project(market, source)
    publish(projection.files, target)
    return {
        "type": "PROJECTED",
        "from": market.origin,
        "to": target_host,
        "plugins": len(market.plugins),
        "files": len(projection.files),
        "out": str(target),
        "findings": [f.to_json() for f in projection.findings],
    }


def run(argv: Sequence[str]) -> bytes:
    args = _parser().parse_args(argv)
    command: str = args.command
    source = _source(args.source)
    if command == "ingest":
        return dumps(ir.encode(HOSTS[args.origin].ingest(source)))
    if command == "verify":
        host = HOSTS[args.origin]
        market = host.ingest(source)
        path = host.convention.lock_path(market.name)
        if not lock.present(source, path):
            raise Rejected("MISSING_LOCK", f"{path} does not exist")
        return dumps(
            {
                "type": "VERIFIED",
                "host": args.origin,
                "marketplace": market.name,
                "plugins": sum(isinstance(p.source, ir.LocalSource) for p in market.plugins),
            }
        )
    if command == "project":
        ir_path = Path(args.ir)
        try:
            data = ir_path.read_bytes()
        except OSError as error:
            raise Rejected("MISSING_FILE", "The IR file is unreadable") from error
        market = ir.decode(load(data, "IR file"))
        return dumps(_write(market, args.target, source, args.out))
    market = HOSTS[args.origin].ingest(source)
    return dumps(_write(market, args.target, source, args.out))


def main(argv: Sequence[str] | None = None) -> int:
    try:
        output = run(sys.argv[1:] if argv is None else argv)
    except Rejected as rejection:
        outcome = {"type": "REJECTED", "code": rejection.code, "message": rejection.message}
        print(json.dumps(outcome), file=sys.stderr)
        return 1
    except OSError as error:
        outcome = {"type": "REJECTED", "code": "IO_FAILED", "message": error.strerror or "I/O"}
        print(json.dumps(outcome), file=sys.stderr)
        return 1
    _ = sys.stdout.buffer.write(output)
    return 0
