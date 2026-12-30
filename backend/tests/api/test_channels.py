"""Tests of the channel endpoints."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from structlog.testing import capture_logs

from tests.api.conftest import Api
from tests.fixtures.world import SMALL_ID, World, log_lines, own_file
from ytmirror.core.channels import CheckKind, Quality, VideoStatus
from ytmirror.core.errors import AppError, ErrorCode
from ytmirror.core.jobs import Job, JobKind, JobState

PNG = b"\x89PNG\r\n\x1a\n"


@pytest.fixture
def world(api: Api) -> World:
    """The catalogue services behind the app under test."""
    assert api.world is not None
    return api.world


@pytest.fixture
def client(api: Api) -> TestClient:
    """A signed-in client of the app."""
    return api.signed_in_client()


def looked_up(client: TestClient, world: World, text: str = "@small") -> dict[str, object]:
    """Look a channel up and let its video count arrive."""
    answer = client.post("/api/channels/lookup", json={"text": text})
    world.run_background()
    return answer.json()


def added(client: TestClient, world: World) -> str:
    """Add the small channel and let its first listing run. Returns its ID."""
    looked_up(client, world)
    client.post("/api/channels", json={"channel_id": SMALL_ID})
    world.work()
    return SMALL_ID


def error_code(response: Response) -> str:
    """Return the error code of an error response."""
    return str(response.json()["error"]["code"])


# --- lookup


def test_a_lookup_returns_the_preview_of_the_channel(client: TestClient, world: World) -> None:
    """R-CH-03: name, handle and avatar of the channel are shown before the user confirms."""
    answer = client.post("/api/channels/lookup", json={"text": "https://youtube.com/@small"})

    assert answer.status_code == 200
    assert answer.json() == {
        "channel_id": SMALL_ID,
        "title": "Small Channel",
        "handle": "@small",
        "has_avatar": True,
        "existing": False,
        "folder": str(world.library / "Small Channel"),
        "video_files": 0,
    }


def test_what_is_no_channel_is_refused_with_the_reason(client: TestClient) -> None:
    """R-CH-02, R-ER-02: a video address is rejected with a code and what was wrong."""
    answer = client.post("/api/channels/lookup", json={"text": "https://youtu.be/abcdefghijk"})

    assert answer.status_code == 422
    assert error_code(answer) == "INVALID_CHANNEL_INPUT"
    assert answer.json()["error"]["details"] == {"reason": "video"}


def test_an_unknown_channel_is_not_found(client: TestClient) -> None:
    """R-CH-03, R-ER-02: a channel YouTube does not have is answered with its own code."""
    answer = client.post("/api/channels/lookup", json={"text": "@nobody"})

    assert answer.status_code == 404
    assert error_code(answer) == "CHANNEL_NOT_FOUND"


def test_a_lookup_that_youtube_refuses_carries_the_code_of_the_refusal(
    client: TestClient, world: World
) -> None:
    """R-ER-05, R-ER-02: the "not a bot" check reaches the interface under its own code."""
    world.gateway.refuse["lookup"] = ErrorCode.BOT_CHECK

    answer = client.post("/api/channels/lookup", json={"text": "@small"})

    assert answer.status_code == 503
    assert error_code(answer) == "BOT_CHECK"


def test_the_video_count_is_fetched_apart_from_the_preview(
    client: TestClient, world: World
) -> None:
    """R-CH-03: the count has a call of its own, so it never delays the preview."""
    looked_up(client, world)

    answer = client.get(f"/api/channels/lookup/{SMALL_ID}/video-count")

    assert answer.status_code == 200
    assert answer.json() == {"video_count": 5}


def test_without_a_count_the_answer_is_null_not_an_error(client: TestClient, world: World) -> None:
    """R-CH-03: a count that YouTube does not give is no failure of anything."""
    world.gateway.refuse["count"] = ErrorCode.NETWORK_UNREACHABLE
    looked_up(client, world)

    answers = [
        client.get(f"/api/channels/lookup/{SMALL_ID}/video-count"),
        client.get("/api/channels/lookup/UCneverlookedup000000000/video-count"),
    ]

    assert [answer.status_code for answer in answers] == [200, 200]
    assert [answer.json() for answer in answers] == [{"video_count": None}] * 2


def test_the_avatar_of_a_preview_is_a_picture(client: TestClient, world: World) -> None:
    """R-CH-03: the avatar of a channel that was looked up is shown in the preview."""
    looked_up(client, world)

    answer = client.get(f"/api/channels/lookup/{SMALL_ID}/avatar")

    assert answer.status_code == 200
    assert answer.headers["content-type"] == "image/png"
    assert answer.content.startswith(PNG)


def test_a_preview_avatar_that_cannot_be_had_is_not_found(client: TestClient, world: World) -> None:
    """R-CH-03: without the avatar the preview still works."""
    not_looked_up = client.get(f"/api/channels/lookup/{SMALL_ID}/avatar")
    world.gateway.refuse["image"] = ErrorCode.NETWORK_UNREACHABLE
    looked_up(client, world)
    not_fetched = client.get(f"/api/channels/lookup/{SMALL_ID}/avatar")

    assert [not_looked_up.status_code, not_fetched.status_code] == [404, 404]
    assert error_code(not_fetched) == "NOT_FOUND"


# --- the folder dialog


def test_the_folder_dialog_returns_the_chosen_folder(
    client: TestClient, world: World, tmp_path: Path
) -> None:
    """R-CH-05, R-CH-06: the chosen folder comes back with the number of its video files."""
    world.picker.answer = tmp_path / "Chosen"
    world.files.add_files(tmp_path / "Chosen", ["a.mkv", "b.mkv"])

    answer = client.post("/api/folders/choose")

    assert answer.json() == {"folder": str(tmp_path / "Chosen"), "video_files": 2}


def test_a_cancelled_folder_dialog_returns_no_folder(client: TestClient) -> None:
    """R-CH-05: Cancel is an answer, not an error."""
    answer = client.post("/api/folders/choose")

    assert answer.status_code == 200
    assert answer.json() == {"folder": None, "video_files": 0}


# --- adding


def test_adding_a_channel_answers_at_once_while_the_listing_runs(
    client: TestClient, world: World
) -> None:
    """R-CH-05, R-CH-11: the channel is there at once, and it is being listed."""
    looked_up(client, world)

    answer = client.post(
        "/api/channels",
        json={"channel_id": SMALL_ID, "quality": "1080", "auto_mirror": True, "mirror_after": 5},
    )

    channel = answer.json()["channel"]
    assert answer.status_code == 201
    assert answer.json()["existing"] is False
    assert (channel["id"], channel["title"], channel["status"]) == (
        SMALL_ID,
        "Small Channel",
        "checking",
    )
    assert (channel["quality"], channel["auto_mirror"], channel["mirror_after"]) == (
        "1080",
        True,
        5,
    )
    assert (channel["videos"], channel["first_listed_at"]) == (0, None)
    assert channel["folder"] == str(world.library / "Small Channel")


def test_adding_a_channel_twice_opens_the_existing_one(client: TestClient, world: World) -> None:
    """R-CH-04: a channel that already exists is returned, and the answer says so."""
    added(client, world)
    looked_up(client, world)

    answer = client.post("/api/channels", json={"channel_id": SMALL_ID})

    assert answer.status_code == 200
    assert answer.json()["existing"] is True
    assert answer.json()["channel"]["videos"] == 5


def test_a_channel_that_was_not_looked_up_or_a_foreign_folder_is_refused(
    client: TestClient, world: World
) -> None:
    """R-PL-14: a channel is added from its preview, into a folder the dialog gave."""
    unknown = client.post("/api/channels", json={"channel_id": SMALL_ID})
    looked_up(client, world)
    foreign = client.post("/api/channels", json={"channel_id": SMALL_ID, "folder": "/etc"})

    assert [unknown.status_code, foreign.status_code] == [422, 422]
    assert [error_code(unknown), error_code(foreign)] == ["INVALID_REQUEST"] * 2
    assert world.repository.channels() == ()


def test_a_request_without_a_channel_is_malformed(client: TestClient) -> None:
    """R-ER-02: a malformed request is answered with INVALID_REQUEST."""
    answer = client.post("/api/channels", json={"quality": "8000"})

    assert answer.status_code == 422
    assert error_code(answer) == "INVALID_REQUEST"


# --- one channel


def test_a_channel_is_returned_with_its_totals_and_times(client: TestClient, world: World) -> None:
    """R-CH-35: the header gets the totals and the times of the last check and full check."""
    added(client, world)

    channel = client.get(f"/api/channels/{SMALL_ID}").json()

    assert (channel["videos"], channel["synced"], channel["excluded"], channel["size_bytes"]) == (
        5,
        0,
        0,
        0,
    )
    assert channel["status"] == "up_to_date"
    assert channel["new_videos"] == 0
    assert channel["last_check_at"] == channel["last_full_check_at"] == world.now()
    assert channel["last_check_error"] is None
    assert channel["progress"] is None
    assert channel["url"] == f"https://www.youtube.com/channel/{SMALL_ID}"


def test_a_failed_check_is_returned_with_its_time_and_a_retry_shows_as_checking(
    client: TestClient, world: World
) -> None:
    """R-CH-25, R-FB-01: the banner gets the code and the time, and a retry outranks the failure."""
    added(client, world)
    world.gateway.refuse["listing"] = ErrorCode.NETWORK_UNREACHABLE
    client.post(f"/api/channels/{SMALL_ID}/check", json={"kind": "quick"})
    world.work()

    failed = client.get(f"/api/channels/{SMALL_ID}").json()
    client.post(f"/api/channels/{SMALL_ID}/check", json={"kind": "quick"})
    retrying = client.get(f"/api/channels/{SMALL_ID}").json()

    assert (failed["status"], failed["last_check_error"], failed["last_check_error_at"]) == (
        "could_not_check",
        "NETWORK_UNREACHABLE",
        world.now(),
    )
    assert (retrying["status"], retrying["last_check_error"]) == (
        "checking",
        "NETWORK_UNREACHABLE",
    )


def test_pausing_and_resuming_a_channel(client: TestClient, world: World) -> None:
    """R-CH-30, R-CH-31: a channel is paused and resumed through its address."""
    added(client, world)

    paused = client.patch(f"/api/channels/{SMALL_ID}", json={"paused": True})
    resumed = client.patch(f"/api/channels/{SMALL_ID}", json={"paused": False})

    assert (paused.json()["paused"], paused.json()["status"]) == (True, "paused")
    assert (resumed.json()["paused"], resumed.json()["status"]) == (False, "up_to_date")


def test_removing_a_channel(client: TestClient, world: World) -> None:
    """R-CH-32: a removed channel and its catalogue are gone."""
    added(client, world)

    removed = client.delete(f"/api/channels/{SMALL_ID}")

    assert removed.status_code == 200
    assert removed.json() == {
        "folder": str(world.library / "Small Channel"),
        "files_trashed": 0,
        "left": [],
    }
    assert client.get(f"/api/channels/{SMALL_ID}").status_code == 404
    assert world.repository.videos(SMALL_ID) == ()


def test_opening_the_folder_of_a_channel(client: TestClient, world: World) -> None:
    """R-CH-30: the folder of the channel is shown in Finder."""
    added(client, world)

    answer = client.post(f"/api/channels/{SMALL_ID}/open-folder")

    assert answer.status_code == 204
    assert world.files.opened == [world.library / "Small Channel"]


def test_the_avatar_of_a_channel_is_served_from_the_cache(client: TestClient, world: World) -> None:
    """R-CH-16: the sidebar gets the avatar from the local server."""
    before = client.get(f"/api/channels/{SMALL_ID}/avatar")
    added(client, world)

    after = client.get(f"/api/channels/{SMALL_ID}/avatar")

    assert before.status_code == 404
    assert after.status_code == 200
    assert after.content.startswith(PNG)


# --- checks


def checks_started(logs: Sequence[Mapping[str, Any]]) -> list[tuple[Any, Any, Any]]:
    """Return the channel, the kind and the first-listing flag of every check that started."""
    return [
        (line["channel_id"], line["kind"], line["first_listing"])
        for line in log_lines(logs, "check.started")
    ]


@pytest.mark.parametrize("body", [None, {"kind": "quick"}], ids=["no kind", "quick"])
def test_check_now_runs_a_quick_check_and_leaves_the_full_check_time(
    client: TestClient, world: World, body: dict[str, str] | None
) -> None:
    """R-CH-23, R-CH-12: "Check now" answers at once and runs a quick check, never a full one."""
    added(client, world)
    full_check_before = world.repository.channel(SMALL_ID).last_full_check_at  # pyright: ignore[reportOptionalMemberAccess]
    world.clock.advance(60)

    with capture_logs() as logs:
        answer = client.post(f"/api/channels/{SMALL_ID}/check", json=body)
        world.work()

    channel = world.repository.channel(SMALL_ID)
    assert channel is not None
    assert answer.status_code == 202
    assert answer.json()["status"] == "checking"
    assert checks_started(logs) == [(SMALL_ID, "quick", False)]
    assert channel.last_check_at == world.now()
    assert channel.last_full_check_at == full_check_before
    assert full_check_before != world.now()


def test_full_check_runs_a_full_check_and_moves_the_full_check_time(
    client: TestClient, world: World
) -> None:
    """R-CH-23, R-CH-12: "Full check" runs a full check of the channel."""
    added(client, world)
    world.clock.advance(60)

    with capture_logs() as logs:
        client.post(f"/api/channels/{SMALL_ID}/check", json={"kind": CheckKind.FULL.value})
        world.work()

    channel = world.repository.channel(SMALL_ID)
    assert channel is not None
    assert checks_started(logs) == [(SMALL_ID, "full", False)]
    assert channel.last_check_at == channel.last_full_check_at == world.now()


def test_a_full_check_that_waits_can_be_cancelled(client: TestClient, world: World) -> None:
    """R-CH-27: a full check is cancelled through the channel."""
    added(client, world)
    client.post(f"/api/channels/{SMALL_ID}/check", json={"kind": "full"})

    cancelled = client.post(f"/api/channels/{SMALL_ID}/check/cancel")
    nothing = client.post(f"/api/channels/{SMALL_ID}/check/cancel")

    assert cancelled.json() == {"cancelled": True}
    assert nothing.json() == {"cancelled": False}
    assert client.get(f"/api/channels/{SMALL_ID}").json()["status"] == "up_to_date"


def test_a_paused_channel_cannot_be_checked(client: TestClient, world: World) -> None:
    """R-CH-31: a paused channel is not checked by hand either."""
    added(client, world)
    client.patch(f"/api/channels/{SMALL_ID}", json={"paused": True})

    answer = client.post(f"/api/channels/{SMALL_ID}/check")

    assert answer.status_code == 422
    assert error_code(answer) == "INVALID_REQUEST"
    assert answer.json()["error"]["details"]["reason"] == "paused"


def test_check_all_channels(client: TestClient, world: World) -> None:
    """R-CH-23: "Check all channels now" starts a check of every channel that is not paused."""
    added(client, world)

    answer = client.post("/api/channels/check-all")
    world.work()

    assert answer.status_code == 202
    assert answer.json() == {"channels": 1}
    assert world.fixture.listings_started[SMALL_ID] == 2


def test_check_all_channels_runs_quick_checks_only(client: TestClient, world: World) -> None:
    """R-CH-23, R-CH-12: "Check all channels now" runs a quick check, never a full one."""
    added(client, world)
    full_check_before = world.repository.channel(SMALL_ID).last_full_check_at  # pyright: ignore[reportOptionalMemberAccess]
    world.clock.advance(60)

    with capture_logs() as logs:
        client.post("/api/channels/check-all")
        world.work()

    channel = world.repository.channel(SMALL_ID)
    assert channel is not None
    assert checks_started(logs) == [(SMALL_ID, "quick", False)]
    assert channel.last_check_at == world.now()
    assert channel.last_full_check_at == full_check_before != world.now()


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/channels/UCunknown"),
        ("patch", "/api/channels/UCunknown"),
        ("delete", "/api/channels/UCunknown"),
        ("post", "/api/channels/UCunknown/check"),
        ("post", "/api/channels/UCunknown/check/cancel"),
        ("post", "/api/channels/UCunknown/open-folder"),
        ("get", "/api/channels/UCunknown/videos"),
    ],
)
def test_an_unknown_channel_is_answered_with_not_found(
    client: TestClient, method: str, path: str
) -> None:
    """R-ER-02: every address of a channel that was not added answers NOT_FOUND."""
    body = {"paused": True} if method == "patch" else None
    answer = client.request(method, path, json=body)

    assert answer.status_code == 404
    assert error_code(answer) == "NOT_FOUND"


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/state"),
        ("put", "/api/state/open-channel"),
        ("post", "/api/youtube/try-now"),
        ("post", "/api/channels/lookup"),
        ("get", f"/api/channels/lookup/{SMALL_ID}/video-count"),
        ("get", f"/api/channels/lookup/{SMALL_ID}/avatar"),
        ("post", "/api/folders/choose"),
        ("post", "/api/channels"),
        ("post", "/api/channels/check-all"),
        ("get", f"/api/channels/{SMALL_ID}"),
        ("delete", f"/api/channels/{SMALL_ID}"),
        ("post", f"/api/channels/{SMALL_ID}/check"),
        ("post", f"/api/channels/{SMALL_ID}/open-folder"),
        ("get", f"/api/channels/{SMALL_ID}/avatar"),
        ("get", f"/api/channels/{SMALL_ID}/videos"),
        ("get", "/api/videos/sm000000001/thumbnail"),
    ],
)
def test_every_new_endpoint_needs_the_session_token(api: Api, method: str, path: str) -> None:
    """R-PL-10: no call of the API works without the session token, also not a picture."""
    answer = api.client().request(method, path)

    assert answer.status_code == 401
    assert error_code(answer) == "UNAUTHORIZED"


def test_the_files_to_trash_are_counted_and_moved_on_request(
    client: TestClient, world: World
) -> None:
    """R-CH-32: the dialog learns what "Delete the files" moves, and removal moves exactly that."""
    added(client, world)
    folder = world.library / "Small Channel"
    video = world.repository.video("sm000000001")
    assert video is not None
    world.jobs.record(
        Job(
            id="01JOBAPI",
            video_id=video.id,
            kind=JobKind.DOWNLOAD,
            state=JobState.DONE,
            priority=1,
            quality=Quality.BEST,
            created_at=world.now(),
        ),
        replace(video, status=VideoStatus.SYNCED, file_name="Video 1.mkv"),
    )
    world.files.add_files(folder, ["Video 1.mkv"], data=own_file(video.id))
    world.files.add_files(folder, ["mine.txt"], data=b"12345")

    counted = client.get(f"/api/channels/{SMALL_ID}/files-to-trash")
    removed = client.delete(f"/api/channels/{SMALL_ID}", params={"keep_files": "false"})

    assert counted.json() == {"files": 1, "size_bytes": len(own_file(video.id))}
    assert removed.status_code == 200
    assert (removed.json()["files_trashed"], removed.json()["left"]) == (2, [])
    assert world.files.trashed == [
        folder / ".yt-mirror" / "channel.json",
        folder / "Video 1.mkv",
        folder / ".yt-mirror",
    ]
    assert world.files.exists(folder / "mine.txt")


def test_removing_keeps_the_files_unless_told_otherwise(client: TestClient, world: World) -> None:
    """R-CH-32: "Keep the files" is the default."""
    added(client, world)
    world.files.add_files(world.library / "Small Channel", ["Video 1.mkv"])

    client.delete(f"/api/channels/{SMALL_ID}")

    folder = world.library / "Small Channel"
    assert world.files.trashed == [folder / ".yt-mirror" / "channel.json"]
    assert world.files.exists(folder / "Video 1.mkv")


@pytest.mark.parametrize(
    ("body", "logged"),
    [
        ({"kind": "quick", "trigger": "button"}, ("quick", "button")),
        ({"kind": "quick", "trigger": "menu"}, ("quick", "menu")),
        ({"kind": "full", "trigger": "menu"}, ("full", "menu")),
        ({"kind": "quick", "trigger": "retry"}, ("quick", "retry")),
        (None, ("quick", "api")),
    ],
)
def test_the_log_says_what_started_a_check(
    client: TestClient, world: World, body: dict[str, str] | None, logged: tuple[str, str]
) -> None:
    """R-CH-23, R-LG-01: the control that asked for a check is in its check.started line."""
    added(client, world)

    with capture_logs() as logs:
        client.post(f"/api/channels/{SMALL_ID}/check", json=body)
        world.work()

    assert [(line["kind"], line["trigger"]) for line in log_lines(logs, "check.started")] == [
        logged
    ]


def test_check_all_is_logged_as_check_all(client: TestClient, world: World) -> None:
    """R-CH-23, R-LG-01: "Check all channels now" is named in the log of each check."""
    added(client, world)

    with capture_logs() as logs:
        client.post("/api/channels/check-all")
        world.work()

    assert [line["trigger"] for line in log_lines(logs, "check.started")] == ["check_all"]


def test_an_unknown_trigger_is_refused(client: TestClient, world: World) -> None:
    """R-ER-02: a trigger the app does not know is an invalid request."""
    added(client, world)

    answer = client.post(f"/api/channels/{SMALL_ID}/check", json={"trigger": "telepathy"})

    assert answer.status_code == 422


def test_a_removal_says_which_files_macos_refused_to_move(client: TestClient, world: World) -> None:
    """R-CH-32: a file the Trash refuses is left, and the answer lists it."""
    added(client, world)
    folder = world.library / "Small Channel"
    video = world.repository.videos(SMALL_ID)[0]
    world.jobs.record(
        Job(
            id="01JOBAPI",
            video_id=video.id,
            kind=JobKind.DOWNLOAD,
            state=JobState.DONE,
            priority=1,
            quality=Quality.BEST,
            created_at=world.now(),
        ),
        replace(video, status=VideoStatus.SYNCED, file_name="Video 1.mkv"),
    )
    world.files.add_files(folder, ["Video 1.mkv"], data=own_file(video.id))
    trash = world.files.trash

    def refuse_the_video(path: Path) -> None:
        if path.name == "Video 1.mkv":
            raise AppError(ErrorCode.PERMISSION_DENIED, {"file": str(path)})
        trash(path)

    world.files.trash = refuse_the_video  # type: ignore[method-assign]
    removed = client.delete(f"/api/channels/{SMALL_ID}", params={"keep_files": "false"})

    assert removed.status_code == 200
    assert removed.json()["left"] == [{"file": "Video 1.mkv", "reason": "trash_refused"}]
    assert client.get(f"/api/channels/{SMALL_ID}").status_code == 404


def test_repair_dates_answers_what_it_compared_and_repaired(
    client: TestClient, world: World
) -> None:
    """R-DT-09: "Repair dates" in the channel menu repairs a channel's file dates on demand."""
    world.add_and_list()

    answer = client.post(f"/api/channels/{SMALL_ID}/repair-dates")

    assert answer.status_code == 200
    assert answer.json() == {"checked": 0, "repaired": 0, "failed": 0}


def test_repair_dates_of_an_unknown_channel_is_not_found(client: TestClient) -> None:
    """R-DT-09: there is no such channel."""
    answer = client.post("/api/channels/UCnothereatallnothere001/repair-dates")

    assert answer.status_code == 404


def test_auto_mirror_is_turned_on_and_answered_through_the_api(api: Api) -> None:
    """R-MI-02, R-MI-04, D-095: the toggle, the answer and "Mirror everything missing"."""
    assert api.world is not None
    api.world.add_and_list()
    client = api.signed_in_client()

    turned_on = client.put(f"/api/channels/{SMALL_ID}/auto-mirror", json={"on": True}).json()
    assert turned_on["auto_mirror"] is True
    assert turned_on["auto_mirror_question"] is None  # 5 videos start without a question

    turned_off = client.put(f"/api/channels/{SMALL_ID}/auto-mirror", json={"on": False}).json()
    assert turned_off["auto_mirror"] is False
    answered = client.post(
        f"/api/channels/{SMALL_ID}/auto-mirror/answer", json={"answer": "turn_off"}
    )
    assert answered.status_code == 200
    client.post("/api/queue/clear-waiting")
    jobs = client.post(f"/api/channels/{SMALL_ID}/mirror-missing").json()["jobs"]
    assert len(jobs) == 5
    left = client.post(f"/api/channels/{SMALL_ID}/missing/leave").json()
    assert left["missing_held"] is None


def test_the_old_copies_are_named_in_the_channel_and_their_notice_is_dismissed(api: Api) -> None:
    """R-QA-09, D-097: the payload lists the kept copies; dismissing keeps the files."""
    assert api.world is not None
    world = api.world
    world.add_and_list()
    world.downloader.mirror(["sm000000005"])
    world.download_all()
    world.files.refuse_trash = True
    world.downloader.redownload(["sm000000005"])
    world.download_all()
    client = api.signed_in_client()

    shown = client.get(f"/api/channels/{SMALL_ID}").json()
    dismissed = client.post(f"/api/channels/{SMALL_ID}/old-copies/dismiss")
    unknown = client.post("/api/channels/UCnothereatallnothere001/old-copies/dismiss")

    assert shown["old_copies"] == ["Video 5 (kept copy).mkv"]
    assert dismissed.status_code == 200
    assert dismissed.json()["old_copies"] == []
    assert unknown.status_code == 404
    assert world.files.exists(world.library / "Small Channel" / "Video 5 (kept copy).mkv")
