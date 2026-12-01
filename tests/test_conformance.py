"""Golden ingest and projection results, plus the origin round-trip law, for every case."""

from __future__ import annotations

import json
import shutil
from typing import TYPE_CHECKING

import pytest
from support import (
    CASES,
    INGEST_CASES,
    REJECTED_CASES,
    UPDATE,
    case_spec,
    market,
    rejection,
    tree,
)

from exchainge import ir
from exchainge.hosts import HOSTS
from exchainge.jsonvalue import Rejected, dumps
from exchainge.publish import publish

if TYPE_CHECKING:
    from pathlib import Path

PROJECTIONS = [(case, target) for case in CASES for target in case_spec(case)[1]]


def _ids(value: object) -> str:
    return value if isinstance(value, str) else getattr(value, "name", str(value))


def _golden(path: Path, actual: bytes) -> bytes:
    if UPDATE:
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_bytes(actual)
    return path.read_bytes()


@pytest.mark.parametrize("case", INGEST_CASES, ids=lambda c: c.name)
def test_ingest_matches_golden_ir(case: Path) -> None:
    origin, _ = case_spec(case)
    actual = dumps(ir.encode(HOSTS[origin].ingest(case / "input")))
    assert actual == _golden(case / "expected/ir.json", actual)


@pytest.mark.parametrize("case", REJECTED_CASES, ids=lambda c: c.name)
def test_ingest_rejects_with_the_expected_code(case: Path) -> None:
    origin, _ = case_spec(case)
    with pytest.raises(Rejected) as outcome:
        _ = HOSTS[origin].ingest(case / "input")
    assert outcome.value.code == rejection(case)


@pytest.mark.parametrize(("case", "target"), PROJECTIONS, ids=_ids)
def test_projection_matches_golden_tree(case: Path, target: str, tmp_path: Path) -> None:
    projection = HOSTS[target].project(market(case), case / "input")
    findings = dumps([f.to_json() for f in projection.findings])
    expected = case / "expected" / target
    if UPDATE:
        shutil.rmtree(expected, ignore_errors=True)
        expected.parent.mkdir(exist_ok=True)
        publish(projection.files, expected)
    publish(projection.files, tmp_path / "out")
    assert tree(tmp_path / "out") == tree(expected)
    assert findings == _golden(case / f"expected/{target}.findings.json", findings)


@pytest.mark.parametrize("case", INGEST_CASES, ids=lambda c: c.name)
def test_projecting_to_the_origin_host_round_trips(case: Path, tmp_path: Path) -> None:
    origin, _ = case_spec(case)
    host = HOSTS[origin]
    ingested = host.ingest(case / "input")
    projection = host.project(ingested, case / "input")
    publish(projection.files, tmp_path / "out")

    assert projection.findings == ()
    assert ir.encode(host.ingest(tmp_path / "out")) == ir.encode(ingested)
    source, output = tree(case / "input"), tree(tmp_path / "out")
    assert output.keys() == source.keys() | {host.convention.lock_path(ingested.name)}
    for path, (data, executable) in source.items():
        assert output[path][1] == executable, path
        if path.endswith(".json"):
            assert json.loads(output[path][0]) == json.loads(data), path
        else:
            assert output[path][0] == data, path


@pytest.mark.parametrize(("case", "target"), PROJECTIONS, ids=_ids)
def test_reprojecting_a_locked_projection_is_byte_identical(
    case: Path, target: str, tmp_path: Path
) -> None:
    first = HOSTS[target].project(market(case), case / "input")
    publish(first.files, tmp_path / "first")
    again = HOSTS[target].project(HOSTS[target].ingest(tmp_path / "first"), tmp_path / "first")
    lock = HOSTS[target].convention.lock_path(market(case).name)

    assert {k: v for k, v in again.files.items() if k != lock} == {
        k: v for k, v in first.files.items() if k != lock
    }
    assert _without_sources(again.files[lock].data) == _without_sources(first.files[lock].data)
    assert again.findings == ()


def _without_sources(data: bytes) -> object:
    """Composed sources describe the original producer; a re-ingested tree is its own source."""
    document = json.loads(data)
    for plugin in document["plugins"]:
        plugin.pop("sources", None)
    return document
