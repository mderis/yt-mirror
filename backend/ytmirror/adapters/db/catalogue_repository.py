"""Stores channels and videos in the ``channels`` and ``videos`` tables.

Implements the CatalogueRepository port. This module must not decide what a
check changes: it stores what it is given, in one transaction.

Tests: backend/tests/integration/db/test_catalogue_repository.py
"""

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any, cast

from sqlalchemy import Engine, Table, bindparam, case, delete, func, insert, select, update
from sqlalchemy.orm import Session

from ytmirror.adapters.db.engine import for_reading
from ytmirror.adapters.db.job_repository import DOWNLOAD_FIELDS
from ytmirror.adapters.db.tables import ChannelRow, OldCopyRow, VideoEventRow, VideoRow
from ytmirror.core.catalogue import CHECK_CHANNEL_FIELDS, CheckChanges
from ytmirror.core.channels import (
    Channel,
    ChannelTotals,
    DatePrecision,
    OldCopy,
    Quality,
    Video,
    VideoStatus,
)
from ytmirror.core.errors import ErrorCode
from ytmirror.core.status import StatusChange
from ytmirror.ports.clock import Clock

_CHUNK = 500
"""How many IDs go into one "IN" list: SQLite limits the number of values of a statement."""


class SqlCatalogueRepository:
    """Reads and writes rows of ``channels`` and ``videos``."""

    def __init__(self, engine: Engine, clock: Clock) -> None:
        """Create the repository.

        Args:
            engine: The database engine.
            clock: The source of the ``created_at`` and ``updated_at`` times.
        """
        self._engine = engine
        self._reader = for_reading(engine)
        self._clock = clock

    def channels(self) -> tuple[Channel, ...]:
        """Return every channel, in the order of the sidebar."""
        with Session(self._reader) as session:
            rows = session.scalars(select(ChannelRow).order_by(ChannelRow.position, ChannelRow.id))
            return tuple(_channel_of(row) for row in rows)

    def channel(self, channel_id: str) -> Channel | None:
        """Return one channel, or None when it was not added.

        Args:
            channel_id: The channel ID.
        """
        with Session(self._reader) as session:
            row = session.get(ChannelRow, channel_id)
            return None if row is None else _channel_of(row)

    def add_channel(self, channel: Channel) -> None:
        """Store a new channel.

        Args:
            channel: The channel. Its ID must not be stored yet.
        """
        now = self._now()
        with Session(self._engine) as session, session.begin():
            session.add(ChannelRow(**_values_of(channel), created_at=now, updated_at=now))

    def update_channel(self, channel_id: str, **fields: object) -> bool:
        """Change some columns of a stored channel, and nothing else.

        Args:
            channel_id: The channel.
            **fields: The columns and their new values.

        Returns:
            False when the channel is not stored (any more).

        Raises:
            ValueError: For a name that is not a column a writer may change.
        """
        unknown = set(fields) - _CHANNEL_FIELDS
        if unknown:
            raise ValueError(f"not a field of a channel: {sorted(unknown)}")
        with Session(self._engine) as session, session.begin():
            return self._update_channel(session, channel_id, fields)

    def remove_channel(self, channel_id: str) -> None:
        """Remove a channel and its whole catalogue (R-CH-32).

        Args:
            channel_id: The channel ID. An unknown one changes nothing.
        """
        with Session(self._engine) as session, session.begin():
            # The foreign key removes the videos with the channel.
            session.execute(delete(ChannelRow).where(ChannelRow.id == channel_id))

    def add_old_copy(self, channel_id: str, file_name: str, video_id: str | None) -> None:
        """Remember a video file the Trash refused, kept visible in the channel folder (R-QA-09).

        Args:
            channel_id: The channel whose folder holds it.
            file_name: Its name in the channel folder.
            video_id: The video it was a file of, or None.
        """
        with Session(self._engine) as session, session.begin():
            session.add(
                OldCopyRow(
                    channel_id=channel_id,
                    file_name=file_name,
                    video_id=video_id,
                    created_at=self._now(),
                )
            )

    def old_copies(self, channel_id: str) -> tuple[OldCopy, ...]:
        """Return the kept copies of a channel, the oldest first (R-QA-09).

        Args:
            channel_id: The channel.
        """
        with Session(self._reader) as session:
            rows = session.scalars(
                select(OldCopyRow)
                .where(OldCopyRow.channel_id == channel_id)
                .order_by(OldCopyRow.created_at, OldCopyRow.id)
            )
            return tuple(
                OldCopy(
                    channel_id=row.channel_id,
                    file_name=row.file_name,
                    video_id=row.video_id,
                    dismissed=row.dismissed,
                    created_at=row.created_at,
                )
                for row in rows
            )

    def dismiss_old_copies(self, channel_id: str) -> None:
        """Mark the kept copies of a channel as seen: their notice no longer shows (R-QA-09).

        Args:
            channel_id: The channel.
        """
        with Session(self._engine) as session, session.begin():
            session.execute(
                update(OldCopyRow).where(OldCopyRow.channel_id == channel_id).values(dismissed=True)
            )

    def videos(self, channel_id: str) -> tuple[Video, ...]:
        """Return the catalogue of a channel, in the order of the channel (R-CH-10).

        Args:
            channel_id: The channel ID.
        """
        with Session(self._reader) as session:
            rows = session.scalars(
                select(VideoRow)
                .where(VideoRow.channel_id == channel_id)
                .order_by(VideoRow.channel_position, VideoRow.id)
            )
            return tuple(_video_of(row) for row in rows)

    def video_ids(self, channel_id: str) -> frozenset[str]:
        """Return the IDs of the videos of a channel.

        Args:
            channel_id: The channel ID.
        """
        with Session(self._reader) as session:
            ids = session.scalars(select(VideoRow.id).where(VideoRow.channel_id == channel_id))
            return frozenset(ids)

    def video(self, video_id: str) -> Video | None:
        """Return one video, or None when no catalogue has it.

        Args:
            video_id: The video ID.
        """
        with Session(self._reader) as session:
            row = session.get(VideoRow, video_id)
            return None if row is None else _video_of(row)

    def videos_by_id(self, video_ids: Sequence[str]) -> Mapping[str, Video]:
        """Return the videos with these IDs, by ID. An unknown ID is left out.

        Args:
            video_ids: The video IDs.
        """
        found: dict[str, Video] = {}
        ids = list(video_ids)
        with Session(self._reader) as session:
            for start in range(0, len(ids), _CHUNK):
                rows = session.scalars(
                    select(VideoRow).where(VideoRow.id.in_(ids[start : start + _CHUNK]))
                )
                found.update((row.id, _video_of(row)) for row in rows)
        return found

    def videos_with_status(self, status: VideoStatus) -> tuple[Video, ...]:
        """Return the videos of every channel that have a status, newest failure first.

        Args:
            status: The status.
        """
        with Session(self._reader) as session:
            rows = session.scalars(
                select(VideoRow)
                .where(VideoRow.status == status.value)
                .order_by(VideoRow.last_error_at.desc(), VideoRow.id)
            )
            return tuple(_video_of(row) for row in rows)

    def count_with_status(self, status: VideoStatus) -> int:
        """Return how many videos of every channel have a status.

        Args:
            status: The status.
        """
        with Session(self._reader) as session:
            return (
                session.scalar(
                    select(func.count())
                    .select_from(VideoRow)
                    .where(VideoRow.status == status.value)
                )
                or 0
            )

    def owners_of(self, video_ids: Sequence[str], *, other_than: str) -> Mapping[str, str]:
        """Return which of the videos belong to another channel, with that channel (R-CH-17).

        Args:
            video_ids: The video IDs to look up.
            other_than: The channel that asks. Its own videos are left out.
        """
        owners: dict[str, str] = {}
        with Session(self._reader) as session:
            for start in range(0, len(video_ids), _CHUNK):
                rows = session.execute(
                    select(VideoRow.id, VideoRow.channel_id).where(
                        VideoRow.id.in_(video_ids[start : start + _CHUNK]),
                        VideoRow.channel_id != other_than,
                    )
                )
                owners.update((video_id, channel_id) for video_id, channel_id in rows)
        return owners

    def apply_check(self, channel: Channel, changes: CheckChanges) -> bool:
        """Store the result of a successful check in one transaction.

        Args:
            channel: The channel as it is after the check.
            changes: The videos to insert and to update.

        Returns:
            False when the channel is not stored (any more): then nothing was stored.
        """
        now = self._now()
        with Session(self._engine) as session, session.begin():
            owned = {name: getattr(channel, name) for name in CHECK_CHANNEL_FIELDS}
            if not self._update_channel(session, channel.id, owned):
                return False
            taken = _ids_of_other_channels(session, channel.id, changes.inserted)
            fresh = [
                {**_values_of(video), "created_at": now, "updated_at": now}
                for video in changes.inserted
                if video.id not in taken
            ]
            if fresh:
                session.execute(insert(VideoRow), fresh)
            if changes.updated:
                session.execute(
                    update(VideoRow),
                    [{**_check_values_of(video), "updated_at": now} for video in changes.updated],
                )
                # A date from a listing never replaces an exact one that a download
                # stored while this check ran (R-DT-04, R-DT-05).
                dates = [
                    {
                        "video_id": video.id,
                        "at": video.published_at,
                        "precision": getattr(
                            video.published_precision, "value", video.published_precision
                        ),
                    }
                    for video in changes.updated
                    if not video.published_exact
                ]
                if dates:
                    videos = cast("Table", VideoRow.__table__)
                    session.connection().execute(
                        update(videos)
                        .where(
                            videos.c.id == bindparam("video_id"),
                            videos.c.published_exact.is_(False),
                        )
                        .values(
                            published_at=bindparam("at"),
                            published_precision=bindparam("precision"),
                        ),
                        dates,
                    )
        return True

    def count_check_retry(self, channel_id: str) -> int | None:
        """Count one more retry, only for a channel that failed and is not paused."""
        with Session(self._engine) as session, session.begin():
            row = session.get(ChannelRow, channel_id)
            if row is None or row.paused or row.last_check_error is None:
                return None
            row.check_retries += 1
            row.updated_at = self._now()
            return row.check_retries

    def mark_rename(self, video_id: str, old: str, new: str) -> bool:
        """Store that a file is about to be renamed, if it still has its old name and no marker."""
        with Session(self._engine) as session, session.begin():
            row = session.get(VideoRow, video_id)
            if row is None or row.file_name != old or row.rename_to is not None:
                return False
            row.rename_from, row.rename_to = old, new
            row.updated_at = self._now()
            return True

    def finish_rename(self, video_id: str, old: str, new: str) -> bool:
        """Store the new name of a renamed file and clear its marker, if both are as marked."""
        with Session(self._engine) as session, session.begin():
            row = session.get(VideoRow, video_id)
            if row is None or row.file_name != old or row.rename_to != new:
                return False
            row.file_name, row.rename_from, row.rename_to = new, None, None
            row.updated_at = self._now()
            return True

    def clear_rename(self, video_id: str) -> None:
        """Forget the marker of a rename that did not happen or was undone."""
        with Session(self._engine) as session, session.begin():
            row = session.get(VideoRow, video_id)
            if row is not None and (row.rename_from is not None or row.rename_to is not None):
                row.rename_from, row.rename_to = None, None
                row.updated_at = self._now()

    def change_status(self, change: StatusChange) -> bool:
        """Change the status of a video, if it still has the status the change starts from."""
        now = self._now()
        with Session(self._engine) as session, session.begin():
            row = session.get(VideoRow, change.video_id)
            if row is None or row.status != change.from_status.value:
                return False
            row.status = change.to_status.value
            row.updated_at = now
            session.add(
                VideoEventRow(
                    video_id=change.video_id,
                    at=now,
                    from_status=change.from_status.value,
                    to_status=change.to_status.value,
                    reason=change.reason,
                    job_id=None,
                    created_at=now,
                    updated_at=now,
                )
            )
            return True

    def totals(self, new_since: int) -> Mapping[str, ChannelTotals]:
        """Return the numbers of every channel that has videos, by channel ID.

        Args:
            new_since: A video first seen after this moment can still be new (R-CH-15).
        """
        synced = VideoRow.status == VideoStatus.SYNCED.value
        new = (
            VideoRow.seen_in_first_listing.is_(False)
            & VideoRow.excluded.is_(False)
            & ~synced
            & (VideoRow.first_seen_at > new_since)
        )
        query = select(
            VideoRow.channel_id,
            func.count(),
            func.sum(case((synced, 1), else_=0)),
            func.sum(case((VideoRow.excluded.is_(True), 1), else_=0)),
            func.sum(case((synced, func.coalesce(VideoRow.file_size, 0)), else_=0)),
            func.sum(case((new, 1), else_=0)),
        ).group_by(VideoRow.channel_id)
        with Session(self._reader) as session:
            return {
                channel_id: ChannelTotals(
                    videos=videos,
                    synced=synced_count,
                    excluded=excluded,
                    size_bytes=size,
                    new=new_count,
                )
                for channel_id, videos, synced_count, excluded, size, new_count in session.execute(
                    query
                )
            }

    def _update_channel(
        self, session: Session, channel_id: str, fields: Mapping[str, object]
    ) -> bool:
        row = session.get(ChannelRow, channel_id)
        if row is None:
            return False
        changed = False
        for name, given in fields.items():
            value = getattr(given, "value", given)
            if getattr(row, name) != value:
                setattr(row, name, value)
                changed = True
        if changed:
            row.updated_at = self._now()
        return True

    def _now(self) -> int:
        return int(self._clock.now().timestamp())


_CHANNEL_FIELDS = frozenset(field.name for field in dataclasses.fields(Channel)) - {"id"}
"""The columns of a channel a writer may change; its ID never changes."""


def _ids_of_other_channels(session: Session, channel_id: str, videos: Sequence[Video]) -> set[str]:
    """Return which of the videos another channel already has. A video has one channel."""
    ids = [video.id for video in videos]
    taken: set[str] = set()
    for start in range(0, len(ids), _CHUNK):
        taken.update(
            session.scalars(
                select(VideoRow.id).where(
                    VideoRow.id.in_(ids[start : start + _CHUNK]), VideoRow.channel_id != channel_id
                )
            )
        )
    return taken


def _values_of(item: Channel | Video) -> dict[str, Any]:
    """Return the columns of a channel or a video. An enum is stored by its value."""
    return {
        field.name: getattr(value, "value", value)
        for field in dataclasses.fields(item)
        for value in (getattr(item, field.name),)
    }


def _check_values_of(video: Video) -> dict[str, Any]:
    """Return the columns of a video that a check owns: never its status, file or exact date.

    A download that ends while a check runs stores those itself (DOWNLOAD_FIELDS),
    so the check must not write back what it read before.
    """
    return {
        name: value
        for name, value in _values_of(video).items()
        if name not in DOWNLOAD_FIELDS and name not in _RENAME_FIELDS
    }


_RENAME_FIELDS = ("rename_from", "rename_to")
"""The marker of a rename, written only by the rename itself, never by a check (R-FN-06)."""


def _channel_of(row: ChannelRow) -> Channel:
    return Channel(
        id=row.id,
        url=row.url,
        title=row.title,
        handle=row.handle,
        avatar_url=row.avatar_url,
        folder=row.folder,
        folder_is_custom=row.folder_is_custom,
        quality=None if row.quality is None else Quality(row.quality),
        auto_mirror=row.auto_mirror,
        mirror_after=row.mirror_after,
        paused=row.paused,
        first_listed_at=row.first_listed_at,
        last_check_at=row.last_check_at,
        last_full_check_at=row.last_full_check_at,
        last_check_error=None if row.last_check_error is None else ErrorCode(row.last_check_error),
        last_check_error_at=row.last_check_error_at,
        position=row.position,
        folder_created=row.folder_created,
        check_retries=row.check_retries,
        missing_left=row.missing_left,
        auto_mirror_asked=row.auto_mirror_asked,
    )


def _video_of(row: VideoRow) -> Video:
    precision = row.published_precision
    error = row.last_error_code
    return Video(
        id=row.id,
        channel_id=row.channel_id,
        title=row.title,
        duration_s=row.duration_s,
        view_count=row.view_count,
        published_at=row.published_at,
        published_exact=row.published_exact,
        published_precision=None if precision is None else DatePrecision(precision),
        thumbnail_url=row.thumbnail_url,
        channel_position=row.channel_position,
        first_seen_at=row.first_seen_at,
        last_seen_at=row.last_seen_at,
        seen_in_first_listing=row.seen_in_first_listing,
        status=VideoStatus(row.status),
        excluded=row.excluded,
        excluded_by=row.excluded_by,
        exclude_exception=row.exclude_exception,
        missing_checks=row.missing_checks,
        gone=row.gone,
        file_name=row.file_name,
        file_size=row.file_size,
        height=row.height,
        vcodec=row.vcodec,
        acodec=row.acodec,
        has_subtitles=row.has_subtitles,
        downloaded_at=row.downloaded_at,
        last_error_code=None if error is None else ErrorCode(error),
        last_error_at=row.last_error_at,
        attempts=row.attempts,
        placing_file=row.placing_file,
        rename_from=row.rename_from,
        rename_to=row.rename_to,
        replacing=row.replacing,
    )
