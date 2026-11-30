"""Write a complete sibling staging tree and rename it into place without replacing anything.

Ported from Slopsentral's `tools/projection/publish_directory.py`.
"""

from __future__ import annotations

import ctypes
import errno
import os
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from exchainge.jsonvalue import Rejected

if TYPE_CHECKING:
    from exchainge.paths import File

# apple-oss-distributions/xnu bsd/sys/stdio.h: RENAME_EXCL.
_DARWIN_RENAME_EXCL = 0x4
# Linux renameat2(2): AT_FDCWD and RENAME_NOREPLACE.
_LINUX_AT_FDCWD = -100
_LINUX_RENAME_NOREPLACE = 1


def _rename_exclusive(stage: Path, target: Path) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        rename = libc.renamex_np
        rename.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        args: tuple[object, ...] = (os.fsencode(stage), os.fsencode(target), _DARWIN_RENAME_EXCL)
    elif sys.platform == "linux":
        rename = libc.renameat2
        rename.argtypes = [
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_uint,
        ]
        args = (
            _LINUX_AT_FDCWD,
            os.fsencode(stage),
            _LINUX_AT_FDCWD,
            os.fsencode(target),
            _LINUX_RENAME_NOREPLACE,
        )
    else:
        raise Rejected("ATOMIC_PUBLISH_UNAVAILABLE", "No exclusive rename on this platform")
    rename.restype = ctypes.c_int
    if rename(*args) == 0:
        return
    failure = ctypes.get_errno()
    if failure in (errno.EEXIST, errno.ENOTEMPTY):
        raise Rejected("OUTPUT_EXISTS", "The output directory already exists")
    if failure in (errno.ENOSYS, errno.EINVAL, errno.ENOTSUP):
        raise Rejected("ATOMIC_PUBLISH_UNAVAILABLE", "The filesystem rejects exclusive rename")
    raise Rejected("WRITE_FAILED", os.strerror(failure))


def fresh_target(out: str, source: Path) -> Path:
    requested = Path(out).absolute()
    try:
        parent = requested.parent.resolve(strict=True)
    except OSError as error:
        raise Rejected("UNSAFE_PATH", "The output's parent directory must exist") from error
    target = parent / requested.name
    if target.is_relative_to(source) or source.is_relative_to(target):
        raise Rejected("UNSAFE_PATH", "The output must be outside the source tree")
    if target.exists() or target.is_symlink():
        raise Rejected("OUTPUT_EXISTS", "The output directory already exists")
    return target


def publish(files: dict[str, File], target: Path) -> None:
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".exchainge-") as staging:
        stage = Path(staging)
        for name, file in files.items():
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                _ = stream.write(file.data)
            path.chmod(file.mode)
        _rename_exclusive(stage, target)
