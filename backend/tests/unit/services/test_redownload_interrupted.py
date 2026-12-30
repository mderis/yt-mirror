"""A re-download interrupted at every step that changes files (R-QL-06, R-QA-09, D-093, D-097).

One clean run of a re-download gives the list of its file steps, on a volume that
swaps and on one that cannot (exFAT). Each step is then interrupted in turn: the
process ends there, the drive goes there, or the Trash refuses from there on. Then
the user cancels, a new title renames the file, the channel is removed (and added
again), or the app starts again. Once the drive is back and the Trash takes files,
a start and a cleanup run, and the queue runs out.

After every such run: no finished video file was deleted for good (the fake file
system notes each one, and the check after every test fails on it), the old file
is under its name, in the Trash or a visible kept copy, the name holds a video file
with the published dates, and no video file stays hidden in the channel folder.
"""

import contextlib
from collections.abc import Callable
from pathlib import Path

import pytest
from sqlalchemy import text

from tests.fixtures.world import SMALL_ID, World
from ytmirror.core.errors import AppError
from ytmirror.ports.file_system import finished_video_file

FIRST = "sm000000005"
PUBLISHED = 1_793_379_761
WAYS = ("swap", "exfat")
INTERRUPTIONS = ("crash", "drive gone", "trash refuses")
FOLLOW_UPS = ("cancel", "rename", "channel removal", "restart")


class Killed(BaseException):
    """Stands in for the end of the process: nothing after it runs."""


def start_again(world: World) -> None:
    """Start the app again over what it left; the test runs the queue itself, not workers."""
    world.downloader = world.new_downloader()
    world.downloader.start()
    world.background.clear()


def synced(folder: Path, way: str) -> World:
    """A world whose newest video is synced, on the volume of the way."""
    folder.mkdir(parents=True, exist_ok=True)
    world = World(folder)
    world.add_and_list()
    world.downloader.mirror([FIRST])
    world.download_all()
    if way == "exfat":
        world.files.no_swap.add(world.library)
    return world


def channel_folder(world: World) -> Path:
    """The folder of the small channel."""
    return world.library / "Small Channel"


def steps_of_a_clean_run(folder: Path, way: str) -> list[tuple[str, Path]]:
    """The file steps of one re-download that nothing interrupts."""
    world = synced(folder, way)
    world.files.steps.clear()
    world.downloader.redownload([FIRST])
    world.download_all()
    return list(world.files.steps)


def interrupt(world: World, at: int, how: str) -> Callable[[str, Path], None]:
    """Return the hook that interrupts the step number ``at`` (from 0) in the given way."""
    count = {"steps": 0}

    def hook(_step: str, _path: Path) -> None:
        number = count["steps"]
        count["steps"] += 1
        if number != at:
            return
        if how == "crash":
            raise Killed
        if how == "drive gone":
            world.files.disconnected.add(world.library)
        else:
            world.files.refuse_trash = True

    return hook


def follow_up(world: World, what: str) -> None:
    """What the user or the app does next, while the drive may still be away."""
    if what == "cancel":
        job = world.jobs.active_job_of(FIRST)
        if job is not None:
            world.downloader.cancel(job.id)
    elif what == "rename":
        with world.engine.begin() as connection:
            connection.execute(
                text("UPDATE videos SET title = 'A new title' WHERE id = :id"), {"id": FIRST}
            )
        world.repair.after_check(SMALL_ID)
    elif what == "channel removal":
        # Refused while a re-download of the channel cannot be settled (R-CH-32).
        with contextlib.suppress(AppError):
            world.channels.remove(SMALL_ID, keep_files=True)
    else:
        start_again(world)


def recover(world: World, what: str, *, trash_back: bool = True) -> None:
    """The drive is back and the Trash takes files: the app starts, cleans up, runs out.

    With ``trash_back`` false the Trash refuses for good, as on a drive without one.
    """
    world.files.disconnected.clear()
    world.files.refuse_trash = not trash_back
    world.files.before = lambda _step, _path: None
    if what == "channel removal" and world.repository.channel(SMALL_ID) is not None:
        world.channels.remove(SMALL_ID, keep_files=True)
    start_again(world)
    for _ in range(3):
        world.downloader.tidy(SMALL_ID)
        world.clock.advance(4 * 3600)
        world.download_all()
    world.repair.after_check(SMALL_ID)


def hidden_video_files(world: World) -> list[Path]:
    """Every video file in the channel folder that a user does not see."""
    folder = channel_folder(world)
    return sorted(
        path
        for path in world.files.files
        if path.is_relative_to(folder)
        and finished_video_file(path.name)
        and any(part.startswith(".") for part in path.relative_to(folder).parts)
    )


def note_the_trash(world: World) -> tuple[set[int], list[Path]]:
    """Note the identity of every file that goes to the Trash, and every empty one."""
    trashed: set[int] = set()
    empty: list[Path] = []
    trash = world.files.trash

    def noted(place: Path) -> None:
        file = world.files.files.get(place)
        identity = world.files.file_id(place) if file is not None else None
        trash(place)
        if identity is not None:
            trashed.add(identity)
        if file is not None and not file.data:
            empty.append(place)

    world.files.trash = noted  # type: ignore[method-assign]
    return trashed, empty


def check_after(world: World, old: int, trashed: set[int], label: str) -> None:
    """Nothing lost, nothing hidden, a good file under the name."""
    folder = channel_folder(world)
    assert world.files.destroyed == [], f"{label}: deleted for good"
    assert hidden_video_files(world) == [], f"{label}: left hidden"
    left_empty = [
        path
        for path, file in world.files.files.items()
        if path.is_relative_to(folder) and not file.data
    ]
    assert left_empty == [], f"{label}: an empty reservation stays"
    visible = {
        world.files.file_id(path)
        for path in world.files.files
        if path.parent == folder and finished_video_file(path.name)
    }
    assert old in visible | trashed, f"{label}: the old file is neither kept nor in the Trash"
    video = world.repository.video(FIRST)
    if video is None:
        # The channel was removed, keeping its files: its file stays under its name.
        assert world.repository.channel(SMALL_ID) is None, label
        there = folder / "Video 5.mkv"
        assert world.files.exists(there), f"{label}: nothing under the name of the video"
        dates = world.files.read_dates(there)
        assert (dates.created, dates.modified) == (PUBLISHED, PUBLISHED), label
        return
    assert not video.replacing, f"{label}: a marker stays"
    assert video.file_name is not None, label
    there = folder / video.file_name
    assert world.files.exists(there), f"{label}: nothing under the name of the video"
    dates = world.files.read_dates(there)
    assert (dates.created, dates.modified) == (PUBLISHED, PUBLISHED), label
    assert video.file_size == world.files.size_of(there), f"{label}: the stored size is wrong"


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("how", INTERRUPTIONS)
@pytest.mark.parametrize("then", FOLLOW_UPS)
def test_a_redownload_interrupted_at_any_file_step_loses_and_hides_nothing(
    tmp_path: Path, way: str, how: str, then: str
) -> None:
    """R-QL-06, R-QA-09, R-QA-06, R-QU-11, D-093, D-097: every step, every interruption."""
    steps = steps_of_a_clean_run(tmp_path / "clean", way)
    assert len(steps) >= 4, steps

    for at, (step, path) in enumerate(steps):
        label = f"{way}, {how} at step {at} ({step} {path.name}), then {then}"
        world = synced(tmp_path / str(at), way)
        old = world.files.file_id(channel_folder(world) / "Video 5.mkv")
        trashed, empty = note_the_trash(world)
        world.downloader.redownload([FIRST])
        world.files.before = interrupt(world, at, how)
        with contextlib.suppress(Killed):
            world.download_all()
        if how == "crash":
            # The process ended: what follows happens after the app started again.
            world.files.before = lambda _step, _path: None
            start_again(world)
        follow_up(world, then)
        recover(world, then)
        check_after(world, old, trashed, label)
        assert empty == [], f"{label}: an empty reservation went to the Trash"
        world.files.destroyed.clear()


@pytest.mark.parametrize("way", WAYS)
def test_with_a_trash_that_never_takes_a_file_nothing_is_lost_hidden_or_waited_for(
    tmp_path: Path, way: str
) -> None:
    """R-QL-06, R-QA-09, D-097: a drive without a Trash: the old file ends in view, always."""
    steps = steps_of_a_clean_run(tmp_path / "clean", way)

    for at, (step, path) in enumerate(steps):
        label = f"{way}, the Trash refuses from step {at} ({step} {path.name}) on, for good"
        world = synced(tmp_path / str(at), way)
        folder = channel_folder(world)
        old = world.files.file_id(folder / "Video 5.mkv")
        trashed, empty = note_the_trash(world)
        [job] = world.downloader.redownload([FIRST])
        world.files.before = interrupt(world, at, "trash refuses")
        world.download_all()
        recover(world, "restart", trash_back=False)

        check_after(world, old, trashed, label)
        assert empty == [], label
        assert world.jobs.active_job_of(FIRST) is None, f"{label}: a job waits"
        assert world.jobs.job(job.id).state.value == "done", label  # type: ignore[union-attr]
        copies = [name for name in world.files.file_names(folder) if "kept copy" in name]
        if world.files.file_id(folder / "Video 5.mkv") != old and old not in trashed:
            assert copies == ["Video 5 (kept copy).mkv"], f"{label}: {copies}"
            assert world.files.file_id(folder / copies[0]) == old, label
        world.files.destroyed.clear()
