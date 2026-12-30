"""Domain data of channels and their catalogue.

Frozen dataclasses and enums only: a channel, a video, what a lookup and a
listing of YouTube give, and the two kinds of check. The rules that work on
them are in ``catalogue.py``, ``status.py`` and ``dates.py``. This module
must not read or write anything.

Tests: backend/tests/unit/core/test_channels.py
"""

from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from ytmirror.core.errors import ErrorCode
from ytmirror.core.exact_dates import DateShown, ExactDatesProgress

if TYPE_CHECKING:
    from ytmirror.core.jobs import JobProgress

CHANNEL_ADDRESS = "https://www.youtube.com/channel/"
"""What the canonical address of a channel starts with. The channel ID follows."""


class Quality(StrEnum):
    """The quality a channel asks for (R-QL-01). Its rules are in ``core/quality.py``."""

    BEST = "best"
    P2160 = "2160"
    P1440 = "1440"
    P1080 = "1080"
    P720 = "720"
    P480 = "480"


class DatePrecision(StrEnum):
    """The unit YouTube gave an approximate date in (R-DT-04, docs/GLOSSARY.md)."""

    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    YEAR = "year"


class CheckKind(StrEnum):
    """The two kinds of check (R-CH-12, docs/DECISIONS.md D-059)."""

    QUICK = "quick"
    FULL = "full"


class VideoStatus(StrEnum):
    """The stored status of a video (docs/ARCHITECTURE.md section 6.1)."""

    NOT_DOWNLOADED = "not_downloaded"
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    PROCESSING = "processing"
    SYNCED = "synced"
    FILE_MISSING = "file_missing"
    FAILED = "failed"


class ChannelStatus(StrEnum):
    """The one status line of a channel (R-FB-01). Derived, never stored.

    Each milestone adds the statuses that can occur from it on.
    """

    MIRRORING = "mirroring"
    CHECKING = "checking"
    EXACT_DATES = "exact_dates"
    WAITING_FOR_YOUTUBE = "waiting_for_youtube"
    FOLDER_NOT_FOUND = "folder_not_found"
    COULD_NOT_CHECK = "could_not_check"
    NEW_VIDEOS = "new_videos"
    PAUSED = "paused"
    UP_TO_DATE = "up_to_date"


class CheckTrigger(StrEnum):
    """What started a check. Logged with every check, so the log alone tells why it ran."""

    BUTTON = "button"
    """The "Check now" button of the channel page."""
    MENU = "menu"
    """An item of the channel menu: "Check now" or "Full check"."""
    CHECK_ALL = "check_all"
    """"Check all channels now" in the sidebar."""
    RETRY = "retry"
    """"Try again" after a failed check, or work taken up when YouTube is asked again."""
    ADD = "add"
    """The first listing of a channel that was just added."""
    APP_START = "app_start"
    """A first listing that a quit interrupted, taken up at the next start."""
    RESUME = "resume"
    """A paused channel that was never listed was resumed."""
    SCHEDULE = "schedule"
    """An automatic check (milestone M4)."""
    API = "api"
    """A request to the API that does not say, for example from a script or a test."""


class ReferenceKind(StrEnum):
    """The forms in which a user can name a channel (R-CH-01)."""

    HANDLE = "handle"
    CHANNEL_ID = "channel_id"
    CUSTOM_NAME = "custom_name"
    USER_NAME = "user_name"


@dataclass(frozen=True, slots=True)
class ChannelReference:
    """A channel as the user named it, before YouTube was asked.

    Attributes:
        kind: The form the user used.
        value: The handle with its ``@``, the channel ID, or the name.
    """

    kind: ReferenceKind
    value: str

    @property
    def address(self) -> str:
        """The address of the channel at YouTube, without a tab."""
        if self.kind is ReferenceKind.HANDLE:
            return f"https://www.youtube.com/{self.value}"
        if self.kind is ReferenceKind.CHANNEL_ID:
            return f"{CHANNEL_ADDRESS}{self.value}"
        if self.kind is ReferenceKind.CUSTOM_NAME:
            return f"https://www.youtube.com/c/{self.value}"
        return f"https://www.youtube.com/user/{self.value}"


@dataclass(frozen=True, slots=True)
class ChannelFacts:
    """What YouTube says about a channel itself (R-CH-03).

    Attributes:
        channel_id: The channel ID (``UC...``).
        title: The name of the channel.
        handle: The handle with its ``@``, or None.
        avatar_url: The address of the avatar picture at YouTube, or None.
    """

    channel_id: str
    title: str
    handle: str | None
    avatar_url: str | None

    @property
    def url(self) -> str:
        """The canonical address of the channel."""
        return f"{CHANNEL_ADDRESS}{self.channel_id}"


@dataclass(frozen=True, slots=True)
class ListedVideo:
    """One video as a listing of its channel gives it.

    Attributes:
        id: The video ID.
        title: The title.
        duration_s: The length in seconds, or None when the listing has none.
        view_count: The rounded number of views, or None.
        published_at: The approximate published time as seconds since the epoch, or None.
            It is "the time of the listing minus N units" (docs/DECISIONS.md D-060).
        listed_at: When this entry was read, as seconds since the epoch.
        thumbnail_url: The address of a thumbnail at YouTube, or None.
    """

    id: str
    title: str
    duration_s: int | None
    view_count: int | None
    published_at: int | None
    listed_at: int
    thumbnail_url: str | None


@dataclass(frozen=True, slots=True)
class ChannelListing:
    """A listing of a channel that is read video by video (R-CH-12).

    The reader decides when to stop: nothing more is asked of YouTube than
    what was taken from ``videos``.

    Attributes:
        facts: The channel itself.
        videos: Its regular videos, newest first. It can be read once.
    """

    facts: ChannelFacts
    videos: Iterator[ListedVideo]


@dataclass(frozen=True, slots=True)
class Channel:
    """A channel the user added (docs/ARCHITECTURE.md section 5).

    Attributes:
        id: The channel ID.
        url: The canonical address.
        title: The name.
        handle: The handle with its ``@``, or None.
        avatar_url: The address of the avatar at YouTube, or None.
        folder: The channel folder: absolute, or relative to the library when not custom.
        folder_is_custom: Whether the user chose the folder.
        quality: The quality of this channel, or None for the default.
        auto_mirror: Whether auto-mirror is on.
        mirror_after: Auto-mirror only videos published after this time, or None.
        paused: Whether the channel is paused.
        first_listed_at: When the first listing completed, or None.
        last_check_at: The last successful check of either kind, or None.
        last_full_check_at: The last successful full check, or None.
        last_check_error: The error code of the last check when it failed, or None.
        last_check_error_at: When that check failed, or None.
        position: The place in the sidebar, from 0.
        folder_created: Whether the app created the channel folder. Only such a folder
            may go to the Trash when a removal leaves it empty (R-CH-32).
        check_retries: How many automatic retries of a failed check were made since
            the last successful one (R-CH-25).
        missing_left: How many missing files the user chose to leave missing, or None.
            Auto-mirror downloads none of them again until more are missing (R-MI-06,
            D-092).
        auto_mirror_asked: Whether auto-mirror may start the downloads of the channel.
            False until the user answered the question of R-MI-02 (D-095).
    """

    id: str
    url: str
    title: str
    handle: str | None
    avatar_url: str | None
    folder: str
    folder_is_custom: bool
    quality: Quality | None = None
    auto_mirror: bool = False
    mirror_after: int | None = None
    paused: bool = False
    first_listed_at: int | None = None
    last_check_at: int | None = None
    last_full_check_at: int | None = None
    last_check_error: ErrorCode | None = None
    last_check_error_at: int | None = None
    position: int = 0
    folder_created: bool = False
    check_retries: int = 0
    missing_left: int | None = None
    auto_mirror_asked: bool = True


@dataclass(frozen=True, slots=True)
class OldCopy:
    """A video file the Trash refused, kept visible in a channel folder (R-QA-09, D-097).

    The app no longer treats it as the video: it is never renamed, its dates are
    never repaired, and "Delete the files" keeps it and lists it.

    Attributes:
        channel_id: The channel whose folder holds it.
        file_name: Its name in the channel folder.
        video_id: The video it was a file of, or None when no video was known.
        dismissed: Whether the user dismissed the notice that names it.
        created_at: When it was kept.
    """

    channel_id: str
    file_name: str
    video_id: str | None
    dismissed: bool
    created_at: int


@dataclass(frozen=True, slots=True)
class Video:
    """One regular video of a channel (docs/ARCHITECTURE.md section 5).

    Attributes:
        id: The video ID.
        channel_id: The channel it belongs to.
        title: The current title at YouTube.
        duration_s: The length in seconds, or None.
        view_count: The number of views, or None.
        published_at: The published time, or None while nothing is known.
        published_exact: False while only an approximate date is known.
        published_precision: The unit of an approximate date. None for an exact or missing date.
        thumbnail_url: The address of the thumbnail at YouTube, or None.
        channel_position: The place on the channel, 0 for the newest.
        status: The stored status.
        excluded: Whether the video is excluded.
        excluded_by: ``manual`` or a rule ID, or None.
        exclude_exception: Whether the user protected it from the rules.
        missing_checks: Consecutive successful full checks without this video.
        gone: Whether it is removed from YouTube.
        first_seen_at: When the app first saw it.
        last_seen_at: The last successful check that listed it.
        seen_in_first_listing: False means the video can be "new".
        file_name: The file relative to the channel folder, or None.
        file_size: The size of the file in bytes, or None.
        height: The downloaded height, or None.
        vcodec: The video codec of the file, or None.
        acodec: The audio codec of the file, or None.
        has_subtitles: ``manual``, ``auto`` or None.
        downloaded_at: When the file was completed, or None.
        last_error_code: The code of the last failure, or None.
        last_error_at: When the last failure happened, or None.
        attempts: Automatic attempts since the last success.
        placing_file: The file a running download is moving into the channel folder, or
            None. Set before the move, cleared when the job ends (R-QA-06).
        rename_from: The name of a file being renamed after a new title, or None.
        rename_to: The name it is being renamed to, or None. Both are set before the
            move and cleared when the new name is stored (R-FN-06).
        replacing: The marker of a re-download that swaps its new file in, or None.
            Set before the swap, cleared when the new file is stored (R-QL-06, D-093).
    """

    id: str
    channel_id: str
    title: str
    duration_s: int | None
    view_count: int | None
    published_at: int | None
    published_exact: bool
    published_precision: DatePrecision | None
    thumbnail_url: str | None
    channel_position: int
    first_seen_at: int
    last_seen_at: int
    seen_in_first_listing: bool
    status: VideoStatus = VideoStatus.NOT_DOWNLOADED
    excluded: bool = False
    excluded_by: str | None = None
    exclude_exception: bool = False
    missing_checks: int = 0
    gone: bool = False
    file_name: str | None = None
    file_size: int | None = None
    height: int | None = None
    vcodec: str | None = None
    acodec: str | None = None
    has_subtitles: str | None = None
    downloaded_at: int | None = None
    last_error_code: ErrorCode | None = None
    last_error_at: int | None = None
    attempts: int = 0
    placing_file: str | None = None
    rename_from: str | None = None
    rename_to: str | None = None
    replacing: str | None = None


@dataclass(frozen=True, slots=True)
class ChannelTotals:
    """The numbers of a channel's catalogue (R-CH-35, R-CH-34).

    Attributes:
        videos: How many videos the catalogue has.
        synced: How many of them are synced.
        excluded: How many of them are excluded.
        size_bytes: The size of the files of the synced videos together.
        new: How many of them are new (R-CH-15).
    """

    videos: int = 0
    synced: int = 0
    excluded: int = 0
    size_bytes: int = 0
    new: int = 0


class TaskKind(StrEnum):
    """Long work on a channel whose progress is shown (R-CH-11, R-CH-27)."""

    FIRST_LISTING = "first_listing"
    FULL_CHECK = "full_check"


@dataclass(frozen=True, slots=True)
class TaskProgress:
    """How far a first listing or a full check has come.

    Attributes:
        channel_id: The channel.
        kind: What is running.
        done: How many videos were read so far.
        total: About how many there are: the number the catalogue had, or None when
            it had none.
    """

    channel_id: str
    kind: TaskKind
    done: int
    total: int | None


@dataclass(frozen=True, slots=True)
class ChannelView:
    """A channel as the interface shows it: with its status and its numbers.

    Attributes:
        channel: The stored channel.
        status: Its one status line (R-FB-01).
        totals: The numbers of its catalogue (R-CH-35).
        progress: The first listing or full check that is running, or None.
        folder: The channel folder as an absolute path.
        pictures: A number that grows whenever more pictures of this channel are cached.
        avatar_version: A number that grows whenever the avatar of this channel was cached anew.
        catalogue_version: A number that grows with every successful check of this channel:
            its catalogue may have changed.
        mirroring: While videos of the channel are downloaded: how many of them
            ended, and how many there are (R-FB-01). Otherwise None.
        exact_dates: While dates of the channel wait to be looked up: how far they are,
            the time left and whether the key is offered (R-DT-14, R-DT-15). Otherwise None.
        key_notice: Whether a saved key is not working while dates of the channel wait
            (R-DT-12).
        waiting_until: When the exact-date fetch goes on, while it waits for YouTube.
        retry_at: When a failed check is tried again by itself (R-CH-25), or None.
        auto_mirror_question: How many videos auto-mirror would start, and their
            estimated size, while it waits for the user's answer (D-095), else None.
        missing_held: How many missing files auto-mirror waits for the user about
            (D-092), else None.
        old_copies: The names of the kept copies in the folder whose notice the user
            has not dismissed (R-QA-09).
    """

    channel: Channel
    status: ChannelStatus
    totals: ChannelTotals
    progress: TaskProgress | None
    folder: str
    pictures: int
    avatar_version: int = 0
    catalogue_version: int = 0
    mirroring: tuple[int, int] | None = None
    exact_dates: ExactDatesProgress | None = None
    key_notice: bool = False
    waiting_until: int | None = None
    retry_at: int | None = None
    auto_mirror_question: tuple[int, int] | None = None
    missing_held: int | None = None
    old_copies: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ChannelUpdated:
    """Event: something about a channel changed, or one of its checks ended (R-FB-03).

    Attributes:
        view: The channel as it is now.
    """

    view: ChannelView


@dataclass(frozen=True, slots=True)
class ChecksProgressed:
    """Event: how far a check of all channels is: "Checking channels: 3 of 5" (R-CH-20).

    Attributes:
        progress: How many of the checks ended, and how many there are, or None when
            no check of all channels runs.
    """

    progress: tuple[int, int] | None


@dataclass(frozen=True, slots=True)
class TaskProgressed:
    """Event: a first listing or a full check read more videos (R-CH-11, R-CH-27).

    Attributes:
        progress: How far it has come.
    """

    progress: TaskProgress


@dataclass(frozen=True, slots=True)
class YouTubePause:
    """The pause of everything the app asks of YouTube by itself (R-ER-05).

    Attributes:
        code: Why the app pauses.
        until: When it tries again, as seconds since the epoch.
    """

    code: ErrorCode
    until: int


@dataclass(frozen=True, slots=True)
class YouTubePauseChanged:
    """Event: the pause began, got longer or ended (R-ER-05, R-FB-04).

    Attributes:
        pause: The pause, or None when there is none any more.
    """

    pause: YouTubePause | None


@dataclass(frozen=True, slots=True)
class VideoView:
    """A video as the interface shows it in a list (R-CH-10).

    Attributes:
        video: The stored video.
        is_new: Whether it counts as new right now (R-CH-15).
        published_around: For an approximate date, the moment to show it from: the
            middle of the range the real date lies in (R-DT-04). Otherwise None.
        job_id: The job of a download that waits or runs, for Cancel, or None.
        progress: How far a running download is (R-QU-04), or None.
        date: What an approximate date shows: waiting, updating or unavailable
            (R-DT-13). None for an exact date or no date.
        paced_until: When an automatic download that waits for room in the lookup
            budget may start, or None (R-DT-06, D-090).
        retry_at: When a download that failed in a way that passes is tried again by
            itself, or None (R-QU-07).
        below_target: Whether the file of a synced video is lower than the quality its
            channel asks for now (R-QL-07).
    """

    video: Video
    is_new: bool
    published_around: int | None
    job_id: str | None = None
    progress: JobProgress | None = None
    date: DateShown | None = None
    paced_until: int | None = None
    retry_at: int | None = None
    below_target: bool = False
