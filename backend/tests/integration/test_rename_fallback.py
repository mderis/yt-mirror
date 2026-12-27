"""The move of the adapter where the volume has no rename that refuses to overwrite (D-093).

The volume's answer is forced: ``renamex_np`` with ``RENAME_EXCL`` fails with ENOTSUP or
EINVAL, as on exFAT and some network volumes. The fallback must reserve the name with
an exclusive create before it renames: a check of the name alone leaves a gap in which
another file could be overwritten (review of the M5 fixes, Medium 9).
"""

import ctypes
import errno
import os
from pathlib import Path

import pytest

from ytmirror.adapters import filesystem_mac
from ytmirror.adapters.filesystem_mac import MacFileSystem
from ytmirror.core.errors import AppError


@pytest.fixture(params=[errno.ENOTSUP, errno.EINVAL], ids=["ENOTSUP", "EINVAL"])
def no_safe_rename(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> int:
    """Make the no-overwrite rename answer as a volume that does not have it."""
    number: int = request.param

    def refuse(_source: bytes, _target: bytes, _flags: int) -> int:
        ctypes.set_errno(number)
        return -1

    libc = filesystem_mac._libc  # pyright: ignore[reportPrivateUsage]  (the volume's answer)
    monkeypatch.setattr(libc, "renamex_np", refuse)
    return number


def test_the_name_is_reserved_before_the_rename(
    tmp_path: Path, no_safe_rename: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-FN-05, R-QA-09, D-093: at the rename, an empty file of the app holds the name.

    Another program that creates the name exclusively in that moment fails, so it can
    never be overwritten.
    """
    source, target = tmp_path / "new.mkv", tmp_path / "Video.mkv"
    source.write_bytes(b"new")
    seen: list[int] = []
    rename = Path.rename

    def watched(self: Path, other: Path) -> Path:
        seen.append(target.stat().st_size)
        with pytest.raises(FileExistsError):
            os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        return rename(self, other)

    monkeypatch.setattr(Path, "rename", watched)

    assert MacFileSystem(trash=lambda _path: None).move(source, target) is True

    assert seen == [0]
    assert target.read_bytes() == b"new"
    assert not source.exists()


def test_an_existing_file_is_never_overwritten(tmp_path: Path, no_safe_rename: int) -> None:
    """R-FN-05, R-QA-09, D-093: the name of another file is refused; both files stay."""
    source, target = tmp_path / "new.mkv", tmp_path / "Video.mkv"
    source.write_bytes(b"new")
    target.write_bytes(b"the user's file")

    assert MacFileSystem(trash=lambda _path: None).move(source, target) is False

    assert target.read_bytes() == b"the user's file"
    assert source.read_bytes() == b"new"


def test_a_rename_that_fails_over_the_reservation_takes_the_reservation_away(
    tmp_path: Path, no_safe_rename: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-QA-09, D-093: the empty file of the app goes; the name is free again."""
    source, target = tmp_path / "new.mkv", tmp_path / "Video.mkv"
    source.write_bytes(b"new")

    def broken(_self: Path, _other: Path) -> Path:
        raise OSError(errno.EIO, "the volume failed")

    monkeypatch.setattr(Path, "rename", broken)

    with pytest.raises(AppError):
        MacFileSystem(trash=lambda _path: None).move(source, target)

    assert not target.exists()
    assert source.read_bytes() == b"new"
