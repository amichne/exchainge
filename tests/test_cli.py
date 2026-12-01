"""The public command: outcomes, exit codes, and no output after a rejection."""

from __future__ import annotations

import json
import shutil
import subprocess
from typing import TYPE_CHECKING

from support import ROOT, tree

if TYPE_CHECKING:
    from pathlib import Path

COMMAND = ROOT / "bin/exchainge"
CLAUDE_INPUT = ROOT / "conformance/cases/claude-basic/input"
USAGE_ERROR = 2


def run(*args: str | Path, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(COMMAND), *map(str, args)],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def rejection(result: subprocess.CompletedProcess[str]) -> str:
    assert result.returncode == 1, result.stderr
    assert result.stdout == ""
    outcome = json.loads(result.stderr)
    assert outcome["type"] == "REJECTED"
    return outcome["code"]


def test_convert_from_another_directory_into_an_awkward_path(tmp_path: Path) -> None:
    out = tmp_path / "out dir $(echo nope) & more"
    result = run(
        "convert",
        "--from",
        "claude",
        "--to",
        "codex",
        "--source",
        CLAUDE_INPUT,
        "--out",
        out,
        cwd=tmp_path,
    )

    assert result.returncode == 0, result.stderr
    outcome = json.loads(result.stdout)
    assert outcome["type"] == "PROJECTED"
    assert outcome["out"] == str(out)
    assert (out / ".agents/plugins/review-kit/.codex-plugin/plugin.json").is_file()
    assert not list(tmp_path.glob(".exchainge-*"))


def test_ingest_then_project_equals_convert(tmp_path: Path) -> None:
    ingested = run("ingest", "--from", "claude", "--source", CLAUDE_INPUT, cwd=tmp_path)
    assert ingested.returncode == 0, ingested.stderr
    document = tmp_path / "market.ir.json"
    _ = document.write_text(ingested.stdout)

    projected = run(
        "project",
        "--to",
        "codex",
        "--ir",
        document,
        "--source",
        CLAUDE_INPUT,
        "--out",
        tmp_path / "a",
        cwd=tmp_path,
    )
    converted = run(
        "convert",
        "--from",
        "claude",
        "--to",
        "codex",
        "--source",
        CLAUDE_INPUT,
        "--out",
        tmp_path / "b",
        cwd=tmp_path,
    )

    assert projected.returncode == converted.returncode == 0
    assert tree(tmp_path / "a") == tree(tmp_path / "b")


def test_missing_source_is_rejected(tmp_path: Path) -> None:
    result = run("ingest", "--from", "claude", "--source", tmp_path / "absent", cwd=tmp_path)
    assert rejection(result) == "UNSAFE_PATH"


def test_unknown_host_is_a_usage_error(tmp_path: Path) -> None:
    result = run("ingest", "--from", "vscode", "--source", CLAUDE_INPUT, cwd=tmp_path)
    assert result.returncode == USAGE_ERROR


def test_existing_output_is_never_replaced(tmp_path: Path) -> None:
    out = tmp_path / "taken"
    out.mkdir()
    _ = (out / "keep.txt").write_text("mine")
    result = run(
        "convert",
        "--from",
        "claude",
        "--to",
        "codex",
        "--source",
        CLAUDE_INPUT,
        "--out",
        out,
        cwd=tmp_path,
    )

    assert rejection(result) == "OUTPUT_EXISTS"
    assert tree(out) == {"keep.txt": (b"mine", False)}


def test_output_inside_the_source_is_rejected(tmp_path: Path) -> None:
    source = tmp_path / "source"
    _ = shutil.copytree(CLAUDE_INPUT, source)
    result = run(
        "convert",
        "--from",
        "claude",
        "--to",
        "codex",
        "--source",
        source,
        "--out",
        source / "out",
        cwd=tmp_path,
    )
    assert rejection(result) == "UNSAFE_PATH"


def test_symbolic_link_in_a_plugin_is_rejected_without_output(tmp_path: Path) -> None:
    source = tmp_path / "source"
    _ = shutil.copytree(CLAUDE_INPUT, source)
    (source / "plugins/review-kit/escape").symlink_to("/etc")
    result = run(
        "convert",
        "--from",
        "claude",
        "--to",
        "codex",
        "--source",
        source,
        "--out",
        tmp_path / "out",
        cwd=tmp_path,
    )

    assert rejection(result) == "UNSAFE_PATH"
    assert not (tmp_path / "out").exists()


def test_missing_component_files_are_rejected_without_output(tmp_path: Path) -> None:
    source = tmp_path / "source"
    _ = shutil.copytree(CLAUDE_INPUT, source)
    document = tmp_path / "market.ir.json"
    ingested = run("ingest", "--from", "claude", "--source", source, cwd=tmp_path)
    _ = document.write_text(ingested.stdout)
    shutil.rmtree(source / "plugins/review-kit/skills")

    result = run(
        "project",
        "--to",
        "codex",
        "--ir",
        document,
        "--source",
        source,
        "--out",
        tmp_path / "out",
        cwd=tmp_path,
    )

    assert rejection(result) == "MISSING_COMPONENT"
    assert not (tmp_path / "out").exists()
    assert not list(tmp_path.glob(".exchainge-*"))


def test_verify_accepts_a_fresh_projection_and_rejects_an_edit(tmp_path: Path) -> None:
    out = tmp_path / "out"
    converted = run(
        "convert",
        "--from",
        "claude",
        "--to",
        "codex",
        "--source",
        CLAUDE_INPUT,
        "--out",
        out,
        cwd=tmp_path,
    )
    assert converted.returncode == 0, converted.stderr

    verified = run("verify", "--from", "codex", "--source", out, cwd=tmp_path)
    assert verified.returncode == 0, verified.stderr
    assert json.loads(verified.stdout) == {
        "type": "VERIFIED",
        "host": "codex",
        "marketplace": "example-tools",
        "plugins": 1,
    }

    skill = out / ".agents/plugins/review-kit/skills/review/SKILL.md"
    _ = skill.write_text(skill.read_text() + "edited\n")
    assert rejection(run("verify", "--from", "codex", "--source", out, cwd=tmp_path)) == (
        "LOCK_MISMATCH"
    )


def test_composed_sources_that_disagree_on_a_path_are_rejected(tmp_path: Path) -> None:
    source = tmp_path / "src"
    for name, text in (("a.md", "one\n"), ("b.md", "two\n")):
        path = source / "source" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text(text)
    document = tmp_path / "market.ir.json"
    _ = document.write_text(
        json.dumps(
            {
                "type": "EXCHAINGE_MARKETPLACE",
                "schemaVersion": 1,
                "origin": "codex",
                "name": "clash",
                "plugins": [
                    {
                        "name": "solo",
                        "source": {"type": "COMPOSED"},
                        "components": [
                            {
                                "kind": "INSTRUCTION",
                                "name": "a",
                                "path": "notes.md",
                                "source": "source/a.md",
                            }
                        ],
                        "files": [{"path": "notes.md", "source": "source/b.md"}],
                    }
                ],
            }
        )
    )
    result = run(
        "project",
        "--to",
        "claude",
        "--ir",
        document,
        "--source",
        source,
        "--out",
        tmp_path / "out",
        cwd=tmp_path,
    )
    assert rejection(result) == "OUTPUT_CONFLICT"
    assert not (tmp_path / "out").exists()


def test_verify_requires_a_lock(tmp_path: Path) -> None:
    result = run("verify", "--from", "claude", "--source", CLAUDE_INPUT, cwd=tmp_path)
    assert rejection(result) == "MISSING_LOCK"


def test_invalid_catalog_json_is_rejected(tmp_path: Path) -> None:
    catalog = tmp_path / ".claude-plugin/marketplace.json"
    catalog.parent.mkdir()
    _ = catalog.write_text("{not json")
    result = run("ingest", "--from", "claude", "--source", tmp_path, cwd=tmp_path)
    assert rejection(result) == "INVALID_JSON"
