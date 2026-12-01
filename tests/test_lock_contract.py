"""The Pkl lock schema accepts every lock a projection writes, and rejects malformed ones."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

import pytest
from support import ROOT, pkl_check, without_empty

if TYPE_CHECKING:
    from pathlib import Path

GOLDEN_LOCKS = sorted((ROOT / "conformance/cases").glob("*/expected/*/**/exchainge-lock.json"))
INVALID = sorted((ROOT / "conformance/lock/invalid").glob("*.json"))
SCHEMA_REJECTION = re.compile(r"at exchainge\.(Lock|CheckLock|Check|Ir)\b")


def _id(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def test_every_case_projection_has_a_lock() -> None:
    assert len(GOLDEN_LOCKS) == len(list((ROOT / "conformance/cases").glob("*/expected/*/")))


@pytest.mark.parametrize("document", GOLDEN_LOCKS, ids=_id)
def test_pkl_schema_accepts_golden_locks_without_changing_them(document: Path) -> None:
    result = pkl_check(document, "CheckLock.pkl")
    assert result.returncode == 0, result.stderr
    assert without_empty(json.loads(result.stdout)) == without_empty(
        json.loads(document.read_bytes())
    )


@pytest.mark.parametrize("document", INVALID, ids=_id)
def test_pkl_schema_rejects_invalid_locks(document: Path) -> None:
    result = pkl_check(document, "CheckLock.pkl")
    assert result.returncode != 0
    assert SCHEMA_REJECTION.search(result.stderr), result.stderr
