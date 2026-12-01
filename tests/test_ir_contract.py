"""The Python codec and the Pkl schema must accept and reject the same IR documents."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

import pytest
from support import INGEST_CASES, IR_CASES, ROOT, ir_document, pkl_check, without_empty

from exchainge import ir
from exchainge.jsonvalue import Rejected, dumps, load

if TYPE_CHECKING:
    from pathlib import Path

VALID = [
    *sorted((ROOT / "conformance/ir/valid").glob("*.json")),
    *(case / "expected/ir.json" for case in INGEST_CASES),
    *(document for case in IR_CASES if (document := ir_document(case)) is not None),
]
INVALID_DIR = ROOT / "conformance/ir/invalid"
EXPECTED: dict[str, str] = json.loads((INVALID_DIR / "expected.json").read_bytes())
SCHEMA_REJECTION = re.compile(r"at exchainge\.(Ir|Check)\b")


def _id(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


@pytest.mark.parametrize("document", VALID, ids=_id)
def test_python_codec_round_trips_valid_ir(document: Path) -> None:
    raw = load(document.read_bytes(), document.name)
    assert ir.encode(ir.decode(raw)) == raw


@pytest.mark.parametrize("document", VALID, ids=_id)
def test_pkl_schema_accepts_valid_ir_without_changing_it(document: Path) -> None:
    result = pkl_check(document)
    assert result.returncode == 0, result.stderr
    assert without_empty(json.loads(result.stdout)) == json.loads(document.read_bytes())


def test_every_invalid_fixture_names_an_expected_code() -> None:
    assert sorted(EXPECTED) == sorted(
        p.name for p in INVALID_DIR.glob("*.json") if p != (INVALID_DIR / "expected.json")
    )


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_python_codec_rejects_invalid_ir_with_its_code(name: str) -> None:
    with pytest.raises(Rejected) as rejection:
        _ = ir.decode(load((INVALID_DIR / name).read_bytes(), name))
    assert rejection.value.code == EXPECTED[name]


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_pkl_schema_rejects_invalid_ir_at_a_schema_location(name: str) -> None:
    result = pkl_check(INVALID_DIR / name)
    assert result.returncode != 0
    assert SCHEMA_REJECTION.search(result.stderr), result.stderr


def test_encode_is_deterministic() -> None:
    document = INGEST_CASES[0] / "expected/ir.json"
    market = ir.decode(load(document.read_bytes(), "golden"))
    assert dumps(ir.encode(market)) == document.read_bytes()
