"""A re-download interrupted at every step that changes files (R-QL-06, R-QA-09, D-093, D-097).

One clean run of a re-download gives the list of its file steps, on a volume that
swaps and on one that cannot (exFAT). Each step is then interrupted in turn: the
process ends there, the drive goes there, or the Trash refuses from there on. Then
the user cancels, a new title renames the file, the channel is removed (and added
again), or the app starts again. Once the drive is back and the Trash takes files,
a start and a cleanup run, and the queue runs out.

After every such run: no finished video file was deleted for good (the fake file
system notes each one, and the check after every test fails on it), the old file
is under its name, in the Trash or a visible old copy, the name holds a video file
with the published dates, and no video file stays hidden in the channel folder.
"""

import contextlib
from collections.abc import Callable
from pathlib import Path

import pytest
from sqlalchemy import text

from tests.fixtures.world import SMALL_ID, World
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
        world.channels.remove(SMALL_ID, keep_files=True)
    else:
        start_again(world)


def recover(world: World, what: str) -> None:
    """The drive is back and the Trash takes files: the app starts, cleans up, runs out."""
    world.files.disconnected.clear()
    world.files.refuse_trash = False
    world.files.before = lambda _step, _path: None
    if what == "channel removal":
        world.add_and_list()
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


def check_after(world: World, old: int, trashed: set[int], label: str) -> None:
    """Nothing lost, nothing hidden, a good file under the name."""
    folder = channel_folder(world)
    assert world.files.destroyed == [], f"{label}: deleted for good"
    assert hidden_video_files(world) == [], f"{label}: left hidden"
    video = world.repository.video(FIRST)
    left_empty = [
        path
        for path, file in world.files.files.items()
        if path.is_relative_to(folder)
        and not file.data
        # A channel removed while its drive was away took the marker that names the
        # reservation: without it, nothing may remove the file. It stays in view.
        and not (video is not None and video.file_name is None and path.parent == folder)
    ]
    assert left_empty == [], f"{label}: an empty reservation stays"
    visible = {
        world.files.file_id(path)
        for path in world.files.files
        if path.parent == folder and finished_video_file(path.name)
    }
    assert old in visible | trashed, f"{label}: the old file is neither kept nor in the Trash"
    video = world.repository.video(FIRST)
    assert video is not None, label
    assert not video.replacing, f"{label}: a marker stays"
    if video.file_name is None:
        # A channel removed while its drive was away, and added again: its videos are
        # new, and the files of the cut-off re-download are in the Trash (D-097).
        return
    there = folder / video.file_name
    assert world.files.exists(there), f"{label}: nothing under the name of the video"
    dates = world.files.read_dates(there)
    assert (dates.created, dates.modified) == (PUBLISHED, PUBLISHED), label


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
        trashed: set[int] = set()
        empty: list[Path] = []
        trash = world.files.trash

        def noted(
            place: Path,
            world: World = world,
            trash: Callable[[Path], None] = trash,
            trashed: set[int] = trashed,
            empty: list[Path] = empty,
        ) -> None:
            file = world.files.files.get(place)
            identity = world.files.file_id(place) if file is not None else None
            trash(place)
            if identity is not None:
                trashed.add(identity)
            if file is not None and not file.data:
                empty.append(place)

        world.files.trash = noted  # type: ignore[method-assign]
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
