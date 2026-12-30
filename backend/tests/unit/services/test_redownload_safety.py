"""Tests that a finished video file is never deleted for good (R-QL-06, R-QA-09, D-093, D-097).

The findings of the focused review of the re-download (High 1 to 4, Medium 5 and 6):
a drive that goes, a Trash that refuses, a cancel, a rename, a shared folder and the
removal of a channel never lose the old file, and never leave it hidden. A Trash that
always refuses turns the file into a visible kept copy, and nothing waits for it.
"""

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from tests.fixtures.world import BIG_ID, SMALL_ID, World, channel_file
from ytmirror.core.channels import VideoStatus
from ytmirror.core.errors import AppError, ErrorCode
from ytmirror.core.jobs import JobState
from ytmirror.services.channels import KeptReason

BIG = channel_file(BIG_ID, title="Big Channel", handle="@big", videos=3, prefix="big")
FIRST = "sm000000005"
PUBLISHED = 1_793_379_761


class Killed(BaseException):
    """Stands in for the end of the process: nothing after it runs."""


def synced_world(tmp_path: Path, *extra: dict[str, Any]) -> World:
    """A world whose newest video of the small channel is synced."""
    world = World(tmp_path, *extra)
    world.add_and_list()
    world.downloader.mirror([FIRST])
    world.download_all()
    return world


@pytest.fixture
def world(tmp_path: Path) -> World:
    """A world whose newest video is synced."""
    return synced_world(tmp_path)


def folder_of(world: World) -> Path:
    """The folder of the small channel."""
    return world.library / "Small Channel"


def name_of(world: World) -> str:
    """The stored file name of the newest video."""
    video = world.repository.video(FIRST)
    assert video is not None and video.file_name is not None
    return video.file_name


def hidden_video_files(world: World, folder: Path) -> list[Path]:
    """Every video file a user does not see: hidden names, and the hidden folder of the app."""
    return sorted(
        path
        for path in world.files.files
        if path.is_relative_to(folder)
        and path.suffix == ".mkv"
        and any(part.startswith(".") for part in path.relative_to(folder).parts)
    )


def empty_files(world: World, folder: Path) -> list[Path]:
    """Every empty file under the channel folder: a reservation of a move left behind."""
    return sorted(
        path
        for path, file in world.files.files.items()
        if path.is_relative_to(folder) and not file.data
    )


def visible_videos(world: World) -> list[str]:
    """The video files a user sees in the channel folder."""
    return sorted(
        name for name in world.files.file_names(folder_of(world)) if name.endswith(".mkv")
    )


def marker_of(world: World) -> str | None:
    """The re-download marker of the newest video."""
    video = world.repository.video(FIRST)
    return None if video is None else video.replacing


def all_settled(world: World, folder: Path) -> None:
    """Every file is where it belongs: one visible file, nothing hidden, no marker."""
    assert world.files.destroyed == []
    assert hidden_video_files(world, folder) == []
    assert marker_of(world) is None
    dates = world.files.read_dates(folder / name_of(world))
    assert (dates.created, dates.modified) == (PUBLISHED, PUBLISHED)
    video = world.repository.video(FIRST)
    assert video is not None
    assert video.file_size == world.files.size_of(folder / name_of(world))


def run_all(world: World) -> None:
    """Let the queue run, a waiting retry included, as later starts would."""
    for _ in range(4):
        world.clock.advance(3600)
        world.download_all()


def disconnect_after_swap(world: World) -> str:
    """Start a re-download whose drive goes right after the swap. Returns its job ID.

    The drive stays away: the job waits for it, with its marker.
    """
    swap = world.files.swap

    def swap_then_disconnect(first: Path, second: Path) -> None:
        swap(first, second)
        world.files.disconnected.add(world.library)

    world.files.swap = swap_then_disconnect  # type: ignore[method-assign]
    [job] = world.downloader.redownload([FIRST])
    world.download_all()
    world.files.swap = swap  # type: ignore[method-assign]
    return job.id


def test_a_drive_that_goes_after_the_swap_keeps_the_marker_until_it_is_back(world: World) -> None:
    """R-QL-06, R-QA-09, R-QU-11, D-093: a disconnected drive never clears a marker nor ends a job.

    High 1: the drive went after the swap and before the old file went to the Trash.
    """
    old = world.files.file_id(folder_of(world) / name_of(world))
    job = disconnect_after_swap(world)

    assert marker_of(world) is not None
    assert world.jobs.active_job_of(FIRST) is not None
    assert world.files.trashed == []

    world.files.disconnected.clear()
    world.new_downloader().start()
    world.downloader.tidy(SMALL_ID)
    run_all(world)

    all_settled(world, folder_of(world))
    assert [path.name for path in world.files.trashed] == [name_of(world)]
    assert world.files.file_id(folder_of(world) / name_of(world)) != old
    assert world.jobs.job(job).state is JobState.DONE  # type: ignore[union-attr]


def test_a_cancel_and_a_new_redownload_never_lose_the_first_old_file(world: World) -> None:
    """R-QL-06, R-QA-09, R-QU-02, D-093: the second re-download settles the first marker first.

    High 2: the second job used to write its marker over the first one's.
    """
    first = disconnect_after_swap(world)
    assert world.downloader.cancel(first) is True
    world.files.disconnected.clear()
    world.downloader.redownload([FIRST])
    written: list[str] = []
    record = world.jobs.record

    def watch(job: object, *args: object, **kwargs: object) -> None:
        video = args[0] if args else None
        marker = getattr(video, "replacing", None)
        if marker and first not in marker:
            written.append(marker)
            assert world.repository.video(FIRST).replacing in (None, marker)  # type: ignore[union-attr]
        record(job, *args, **kwargs)  # type: ignore[arg-type]

    world.jobs.record = watch  # type: ignore[method-assign]
    world.downloader.try_folder_again(SMALL_ID)
    run_all(world)
    world.jobs.record = record  # type: ignore[method-assign]

    all_settled(world, folder_of(world))
    assert written, "the second re-download ran"
    assert len(world.files.trashed) == 2


def test_a_rename_before_the_old_file_is_settled_never_loses_it(world: World) -> None:
    """R-QL-06, R-QA-09, R-FN-06, D-093: the rename waits; the old file is found by identity.

    High 3: the rename after a new title made the old file be taken for gone.
    """
    disconnect_after_swap(world)
    world.files.disconnected.clear()
    with world.engine.begin() as connection:
        connection.execute(
            text("UPDATE videos SET title = 'A new title' WHERE id = :id"), {"id": FIRST}
        )
    world.repair.after_check(SMALL_ID)

    assert name_of(world) == "Video 5.mkv", "no rename while the old file is not settled"

    world.new_downloader().start()
    world.downloader.tidy(SMALL_ID)
    run_all(world)
    world.repair.after_check(SMALL_ID)

    all_settled(world, folder_of(world))
    assert name_of(world) == "A new title.mkv"
    assert len(world.files.trashed) == 1


def test_the_cleanup_of_another_channel_in_a_shared_folder_keeps_the_old_file(
    tmp_path: Path,
) -> None:
    """R-QL-06, R-QA-09, R-FI-05, D-093: the sweep reads the markers of every channel.

    High 4: the cleanup of the other channel took the temp folder with the old file.
    """
    world = synced_world(tmp_path, channel_file(), BIG)
    shared = folder_of(world)
    world.picker.answer = shared
    world.channels.choose_folder()
    world.add_and_list("@big", folder=str(shared))
    # Cancelled, the job holds its temp folder no more: only the marker does.
    world.downloader.cancel(disconnect_after_swap(world))
    world.files.disconnected.clear()

    world.downloader.tidy(BIG_ID)

    assert world.files.trashed == [], "the old file waits for its marker, untouched"
    assert marker_of(world) is not None

    world.downloader.tidy(SMALL_ID)
    all_settled(world, shared)
    assert len(world.files.trashed) == 1


def test_removing_a_channel_settles_its_redownload_first(world: World) -> None:
    """R-QL-06, R-QA-09, R-CH-32, D-093: the marker goes with the channel only once settled.

    High 4: the removal dropped the marker with the old file still hidden.
    """
    world.downloader.cancel(disconnect_after_swap(world))
    world.files.disconnected.clear()

    world.channels.remove(SMALL_ID, keep_files=True)

    assert world.files.destroyed == []
    assert hidden_video_files(world, folder_of(world)) == []
    assert world.files.trashed[0].name == "Video 5.mkv"


def test_a_channel_whose_redownload_cannot_be_settled_is_not_removed(world: World) -> None:
    """R-CH-32, R-QA-09, D-097: the marker never goes with the channel while the drive is away.

    High 4: removing the channel took the marker, and the old file stayed in its temp folder.
    """
    world.downloader.cancel(disconnect_after_swap(world))

    with pytest.raises(AppError) as refused:
        world.channels.remove(SMALL_ID, keep_files=True)

    assert refused.value.code is ErrorCode.FOLDER_UNAVAILABLE
    assert world.repository.channel(SMALL_ID) is not None
    assert marker_of(world) is not None

    world.files.disconnected.clear()
    world.channels.remove(SMALL_ID, keep_files=True)

    assert world.repository.channel(SMALL_ID) is None
    assert world.files.destroyed == []
    assert hidden_video_files(world, folder_of(world)) == []
    assert world.files.trashed[0].name == "Video 5.mkv"


def exfat(world: World) -> Path:
    """Put the library on a volume that cannot swap nor rename without overwriting."""
    world.files.no_swap.add(world.library)
    return folder_of(world)


def test_an_end_between_reserving_the_name_and_the_rename_is_recovered(world: World) -> None:
    """R-QL-06, R-QA-09, D-093: the empty file the marker shows goes; the old file is back.

    Medium 5: on exFAT the empty file reserving the name stayed, and every cleanup failed.
    """
    folder = exfat(world)
    old = world.files.file_id(folder / name_of(world))

    def end_at_rename(step: str, path: Path) -> None:
        if step == "rename" and path == folder / "Video 5.mkv":
            raise Killed

    world.downloader.redownload([FIRST])
    world.files.before = end_at_rename
    with pytest.raises(Killed):
        world.downloader.work_once()
    world.files.before = lambda _step, _path: None
    assert world.files.size_of(folder / name_of(world)) == 0

    world.new_downloader().start()

    assert world.files.file_id(folder / name_of(world)) == old
    assert marker_of(world) is None
    assert world.files.destroyed == []
    assert empty_files(world, folder) == [], "the reservation the marker names is removed"

    run_all(world)
    all_settled(world, folder)
    assert world.files.file_id(folder / name_of(world)) != old


def test_an_end_while_the_old_file_reserved_its_parked_name_is_recovered(world: World) -> None:
    """R-QL-06, R-QA-09, D-093: the empty file at the parked name of the marker goes."""
    folder = exfat(world)
    old = world.files.file_id(folder / name_of(world))

    def end_at_parking(step: str, path: Path) -> None:
        if step == "rename" and path.name.startswith("old-"):
            raise Killed

    world.downloader.redownload([FIRST])
    world.files.before = end_at_parking
    with pytest.raises(Killed):
        world.downloader.work_once()
    world.files.before = lambda _step, _path: None
    assert len(empty_files(world, folder)) == 1

    world.new_downloader().start()

    assert world.files.file_id(folder / name_of(world)) == old
    assert empty_files(world, folder) == []
    assert marker_of(world) is None


def test_a_drive_that_goes_between_the_two_moves_keeps_the_marker(world: World) -> None:
    """R-QL-06, R-QA-09, R-QU-11, D-093: the undo waits for the drive; the old file stays tracked.

    Medium 6: on exFAT the drive went after the old file moved away, and the undo
    cleared the marker without finding it.
    """
    folder = exfat(world)
    old = world.files.file_id(folder / name_of(world))
    moves = {"count": 0}

    def disconnect_before_second_move(step: str, path: Path) -> None:
        if step == "move" and path.suffix == ".mkv":
            moves["count"] += 1
            if moves["count"] == 2:
                world.files.disconnected.add(world.library)

    world.downloader.redownload([FIRST])
    world.files.before = disconnect_before_second_move
    world.download_all()
    world.files.before = lambda _step, _path: None

    assert marker_of(world) is not None

    world.files.disconnected.clear()
    world.new_downloader().start()
    world.downloader.tidy(SMALL_ID)
    run_all(world)

    all_settled(world, folder)
    assert world.files.file_id(folder / name_of(world)) != old
    assert world.repository.video(FIRST).status is VideoStatus.SYNCED  # type: ignore[union-attr]


# --- a Trash that always refuses, as on a drive without one (D-097)


def test_an_old_file_the_trash_refuses_becomes_a_visible_old_copy(world: World) -> None:
    """R-QL-06, R-QA-09, R-DT-10, D-097: the job ends; the old file is named and visible."""
    folder = folder_of(world)
    old = world.files.file_id(folder / name_of(world))
    world.files.refuse_trash = True

    [job] = world.downloader.redownload([FIRST])
    world.download_all()

    copy = folder / "Video 5 (kept copy).mkv"
    assert world.files.file_id(copy) == old
    dates = world.files.read_dates(copy)
    assert (dates.created, dates.modified) == (PUBLISHED, PUBLISHED)
    assert world.jobs.job(job.id).state is JobState.DONE  # type: ignore[union-attr]
    all_settled(world, folder)
    view = world.views.of(SMALL_ID)
    assert view is not None
    assert view.old_copies == ("Video 5 (kept copy).mkv",)

    world.channels.dismiss_old_copies(SMALL_ID)
    view = world.views.of(SMALL_ID)
    assert view is not None
    assert view.old_copies == ()


def test_an_old_copy_is_never_renamed_nor_repaired_and_delete_the_files_keeps_it(
    world: World,
) -> None:
    """R-QA-09, R-FN-06, R-DT-09, R-CH-32, D-097: the app no longer treats it as the video."""
    folder = folder_of(world)
    world.files.refuse_trash = True
    world.downloader.redownload([FIRST])
    world.download_all()
    copy = folder / "Video 5 (kept copy).mkv"
    world.files.set_dates(copy, 1)
    with world.engine.begin() as connection:
        connection.execute(
            text("UPDATE videos SET title = 'A new title' WHERE id = :id"), {"id": FIRST}
        )
    world.repair.after_check(SMALL_ID)

    assert world.files.exists(copy)
    assert world.files.read_dates(copy).modified == 1

    world.files.refuse_trash = False
    removed = world.channels.remove(SMALL_ID, keep_files=False)

    assert world.files.exists(copy)
    assert copy not in world.files.trashed
    assert [(kept.file, kept.reason) for kept in removed.left] == [
        ("Video 5 (kept copy).mkv", KeptReason.OLD_COPY)
    ]


def test_two_old_copies_of_one_video_get_names_of_their_own(world: World) -> None:
    """R-QA-09, R-FN-05, D-097: a second kept copy never finds its name taken."""
    world.files.refuse_trash = True
    for _ in range(2):
        world.downloader.redownload([FIRST])
        world.download_all()

    names = sorted(name for name in world.files.file_names(folder_of(world)) if "kept copy" in name)
    assert names == ["Video 5 (kept copy) [sm000000005].mkv", "Video 5 (kept copy).mkv"]
    all_settled(world, folder_of(world))


def test_an_old_file_that_can_neither_go_nor_be_kept_visible_stays_and_the_job_ends(
    world: World,
) -> None:
    """R-QL-06, R-QA-09, D-097: no retry without end, and no cleanup deletes it."""
    world.files.refuse_trash = True
    move = world.files.move

    def refuse_copies(source: Path, target: Path) -> bool:
        if "kept copy" in target.name:
            raise OSError("the volume refuses")
        return move(source, target)

    world.files.move = refuse_copies  # type: ignore[method-assign]
    [job] = world.downloader.redownload([FIRST])
    world.download_all()

    assert world.jobs.job(job.id).state is JobState.DONE  # type: ignore[union-attr]
    assert marker_of(world) is None
    assert len(hidden_video_files(world, folder_of(world))) == 1
    fresh = world.new_downloader()
    fresh.start()
    fresh.tidy(SMALL_ID)
    assert world.files.destroyed == []
    assert len(hidden_video_files(world, folder_of(world))) == 1

    world.files.move = move  # type: ignore[method-assign]
    fresh.tidy(SMALL_ID)
    assert hidden_video_files(world, folder_of(world)) == []
    assert world.files.exists(folder_of(world) / "Video 5 (kept copy).mkv")


def test_a_cleanup_whose_trash_refuses_keeps_a_finished_file_as_an_old_copy(world: World) -> None:
    """R-QA-09, R-FI-03, D-097: a finished file a cancelled download left is never deleted."""
    world.downloader.mirror(["sm000000004"])
    [job] = world.jobs.jobs([JobState.WAITING])
    probe = world.media.probe

    def cancelled_after_merge(path: Path) -> Any:
        # The merged file is there and checked: the user presses Cancel now.
        world.downloader.cancel(job.id)
        return probe(path)

    world.media.probe = cancelled_after_merge  # type: ignore[method-assign]
    world.files.refuse_trash = True
    world.download_all()

    copies = [name for name in world.files.file_names(folder_of(world)) if "kept copy" in name]
    assert copies == ["Video 4 (kept copy).mkv"]
    assert world.files.destroyed == []
    assert hidden_video_files(world, folder_of(world)) == []


# --- the empty file of a move that a quit cut off, on exFAT (Medium 5, every move)


def test_an_end_while_a_download_reserved_its_name_is_recovered(world: World) -> None:
    """R-QA-06, R-QA-09, D-093: the empty file under the marked name goes; the job goes on."""
    folder = exfat(world)

    def end_at_rename(step: str, path: Path) -> None:
        if step == "rename" and path == folder / "Video 4.mkv":
            raise Killed

    world.downloader.mirror(["sm000000004"])
    world.files.before = end_at_rename
    with pytest.raises(Killed):
        world.downloader.work_once()
    world.files.before = lambda _step, _path: None
    assert world.files.size_of(folder / "Video 4.mkv") == 0

    world.new_downloader().start()

    assert not world.files.exists(folder / "Video 4.mkv")
    video = world.repository.video("sm000000004")
    assert video is not None and video.placing_file is None
    world.background.clear()
    run_all(world)
    dates = world.files.read_dates(folder / "Video 4.mkv")
    assert (dates.created, dates.modified) == (PUBLISHED, PUBLISHED)
    assert hidden_video_files(world, folder) == []


def test_an_end_while_a_rename_reserved_its_name_is_recovered(world: World) -> None:
    """R-FN-06, R-QA-09, D-093: the empty file under the new name goes; the file keeps its name."""
    folder = exfat(world)
    with world.engine.begin() as connection:
        connection.execute(
            text("UPDATE videos SET title = 'A new title' WHERE id = :id"), {"id": FIRST}
        )

    def end_at_rename(step: str, path: Path) -> None:
        if step == "rename" and path == folder / "A new title.mkv":
            raise Killed

    world.files.before = end_at_rename
    with pytest.raises(Killed):
        world.repair.after_check(SMALL_ID)
    world.files.before = lambda _step, _path: None
    assert world.files.size_of(folder / "A new title.mkv") == 0

    world.repair.after_check(SMALL_ID)

    assert name_of(world) == "A new title.mkv"
    assert world.files.size_of(folder / "A new title.mkv") > 0
    assert not world.files.exists(folder / "Video 5.mkv")


# --- guards the mutation check of this round found without a test


def test_a_job_settles_the_marker_of_an_earlier_redownload_before_it_writes_its_own(
    world: World,
) -> None:
    """R-QL-06, R-QA-09, D-093: never a second marker over the first (High 2, at the job).

    No start and no cleanup ran in between: only the second job can settle the first.
    """
    trash = world.files.trash

    def die(_path: Path) -> None:
        raise Killed

    [first] = world.downloader.redownload([FIRST])
    world.files.trash = die  # type: ignore[method-assign]
    with pytest.raises(Killed):
        world.downloader.work_once()
    world.files.trash = trash  # type: ignore[method-assign]
    assert first.id in (marker_of(world) or "")
    world.downloader = world.new_downloader()
    assert world.downloader.cancel(first.id) is True
    over: list[str | None] = []
    record = world.jobs.record

    def watch(job: Any, *args: Any, **kwargs: Any) -> None:
        video = args[0] if args else None
        marker = getattr(video, "replacing", None)
        if marker and first.id not in marker:
            over.append(world.repository.video(FIRST).replacing)  # type: ignore[union-attr]
        record(job, *args, **kwargs)

    world.jobs.record = watch  # type: ignore[method-assign]
    world.downloader.redownload([FIRST])
    world.download_all()
    world.jobs.record = record  # type: ignore[method-assign]

    assert over, "the second re-download stored a marker"
    assert all(stored is None or first.id not in stored for stored in over), over
    all_settled(world, folder_of(world))
    assert len(world.files.trashed) == 2


def test_a_drive_that_goes_as_the_old_file_is_looked_for_never_ends_the_job(
    world: World,
) -> None:
    """R-QL-06, R-QA-09, R-QU-11: "not there" on a drive that went is no file gone (High 1).

    The drive drops out for that one look only: taken for gone, the old file would get
    the new one placed beside it under another name.
    """
    folder = folder_of(world)
    old = world.files.file_id(folder / name_of(world))
    exists = world.files.exists
    armed = {"once": True}

    def drive_goes(path: Path) -> bool:
        if path == folder / "Video 5.mkv" and armed["once"]:
            armed["once"] = False
            world.files.disconnected.add(world.library)
            there = exists(path)
            world.files.disconnected.clear()
            return there
        return exists(path)

    world.files.exists = drive_goes  # type: ignore[method-assign]
    [job] = world.downloader.redownload([FIRST])
    world.download_all()
    world.files.exists = exists  # type: ignore[method-assign]

    assert world.jobs.job(job.id).state is JobState.WAITING  # type: ignore[union-attr]
    assert visible_videos(world) == ["Video 5.mkv"]
    world.downloader.tidy(SMALL_ID)
    run_all(world)

    assert world.jobs.job(job.id).state is JobState.DONE  # type: ignore[union-attr]
    assert world.files.file_id(folder / name_of(world)) != old
    assert visible_videos(world) == ["Video 5.mkv"]
    all_settled(world, folder)


def test_an_end_while_the_old_file_took_its_own_name_still_trashes_it_under_that_name(
    world: World,
) -> None:
    """R-QL-06, R-QA-09, D-093: the reservation in the job's temp folder goes first."""
    folder = exfat(world)
    work_name = "Video 5.mkv"

    def end_at_naming(step: str, path: Path) -> None:
        if step == "rename" and path.name == work_name and ".yt-mirror" in path.parts:
            raise Killed

    world.downloader.redownload([FIRST])
    world.files.before = end_at_naming
    with pytest.raises(Killed):
        world.downloader.work_once()
    world.files.before = lambda _step, _path: None

    world.new_downloader().start()

    assert [path.name for path in world.files.trashed] == [work_name]
    assert empty_files(world, folder) == []
    all_settled(world, folder)
