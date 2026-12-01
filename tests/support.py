"""Shared paths and helpers for the conformance and CLI tests."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from exchainge import ir
from exchainge.hosts import HOSTS
from exchainge.jsonvalue import load

if TYPE_CHECKING:
    from exchainge.ir import Marketplace
    from exchainge.jsonvalue import Json

ROOT = Path(__file__).resolve().parent.parent
ALL_CASES = sorted(p for p in (ROOT / "conformance/cases").iterdir() if p.is_dir())
UPDATE = os.environ.get("EXCHAINGE_UPDATE_GOLDENS") == "1"
EXECUTABLE = 0o111


def case_spec(case: Path) -> tuple[str, list[str]]:
    """The origin to ingest and the targets to project; IR cases report their IR origin."""
    spec = json.loads((case / "case.json").read_bytes())
    if "ir" in spec:
        return json.loads((case / spec["ir"]).read_bytes())["origin"], spec["targets"]
    return spec["origin"], spec["targets"]


def ir_document(case: Path) -> Path | None:
    """The IR file a case projects directly, instead of ingesting its input tree."""
    name = json.loads((case / "case.json").read_bytes()).get("ir")
    return case / name if isinstance(name, str) else None


def market(case: Path) -> Marketplace:
    document = ir_document(case)
    if document is not None:
        return ir.decode(load(document.read_bytes(), document.name))
    origin, _ = case_spec(case)
    return HOSTS[origin].ingest(case / "input")


def rejection(case: Path) -> str | None:
    """The code an ingest of this case must reject with, or None for an accepted case."""
    code = json.loads((case / "case.json").read_bytes()).get("rejects")
    return code if isinstance(code, str) else None


CASES = [case for case in ALL_CASES if rejection(case) is None]
INGEST_CASES = [case for case in CASES if ir_document(case) is None]
IR_CASES = [case for case in CASES if ir_document(case) is not None]
REJECTED_CASES = [case for case in ALL_CASES if rejection(case) is not None]


def tree(root: Path) -> dict[str, tuple[bytes, bool]]:
    """Bytes and the executable bit, the two file properties Git preserves."""
    return {
        p.relative_to(root).as_posix(): (p.read_bytes(), bool(p.stat().st_mode & EXECUTABLE))
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def pkl_check(document: Path, schema: str = "Check.pkl") -> subprocess.CompletedProcess[str]:
    pkl = os.environ.get("PKL_BIN", "pkl")
    return subprocess.run(
        [
            pkl,
            "eval",
            "--no-project",
            "--no-cache",
            "--color",
            "never",
            "-p",
            "input=" + document.resolve().as_uri(),
            str(ROOT / "schema" / schema),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def without_empty(value: Json) -> Json:
    """Pkl renders absent listings and objects as empty; the Python codec omits them."""
    if isinstance(value, dict):
        return {k: without_empty(v) for k, v in value.items() if v not in ([], {})}
    if isinstance(value, list):
        return [without_empty(v) for v in value]
    return value
