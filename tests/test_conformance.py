"""Golden ingest and projection results, plus the origin round-trip law, for every case."""

from __future__ import annotations

import json
import shutil
from typing import TYPE_CHECKING

import pytest
from support import CASES, UPDATE, case_spec, tree

from exchainge import ir
from exchainge.hosts import HOSTS
from exchainge.jsonvalue import dumps
from exchainge.publish import publish

if TYPE_CHECKING:
    from pathlib import Path

PROJECTIONS = [(case, target) for case in CASES for target in case_spec(case)[1]]


def _golden(path: Path, actual: bytes) -> bytes:
    if UPDATE:
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_bytes(actual)
    return path.read_bytes()


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_ingest_matches_golden_ir(case: Path) -> None:
    origin, _ = case_spec(case)
    actual = dumps(ir.encode(HOSTS[origin].ingest(case / "input")))
    assert actual == _golden(case / "expected/ir.json", actual)


@pytest.mark.parametrize(
    ("case", "target"), PROJECTIONS, ids=lambda v: v if isinstance(v, str) else v.name
)
def test_projection_matches_golden_tree(case: Path, target: str, tmp_path: Path) -> None:
    origin, _ = case_spec(case)
    projection = HOSTS[target].project(HOSTS[origin].ingest(case / "input"), case / "input")
    findings = dumps([f.to_json() for f in projection.findings])
    expected = case / "expected" / target
    if UPDATE:
        shutil.rmtree(expected, ignore_errors=True)
        publish(projection.files, expected)
    publish(projection.files, tmp_path / "out")
    assert tree(tmp_path / "out") == tree(expected)
    assert findings == _golden(case / f"expected/{target}.findings.json", findings)


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_projecting_to_the_origin_host_round_trips(case: Path, tmp_path: Path) -> None:
    origin, _ = case_spec(case)
    host = HOSTS[origin]
    market = host.ingest(case / "input")
    projection = host.project(market, case / "input")
    publish(projection.files, tmp_path / "out")

    assert projection.findings == ()
    assert ir.encode(host.ingest(tmp_path / "out")) == ir.encode(market)
    source, output = tree(case / "input"), tree(tmp_path / "out")
    assert source.keys() == output.keys()
    for path, (data, executable) in source.items():
        assert output[path][1] == executable, path
        if path.endswith(".json"):
            assert json.loads(output[path][0]) == json.loads(data), path
        else:
            assert output[path][0] == data, path
