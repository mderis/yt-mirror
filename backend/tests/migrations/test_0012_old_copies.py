"""Tests of migration 0012, which remembers the kept copies the Trash refused."""

from pathlib import Path

from sqlalchemy import text

from tests.migrations.helpers import new_database, table_names, upgrade_to

CHANNEL = (
    "INSERT INTO channels (id, url, title, folder, folder_is_custom, auto_mirror, paused,"
    " position, created_at, updated_at)"
    " VALUES ('UCa', 'u', 'A channel', 'A channel', 0, 0, 0, 0, 1, 1)"
)


def test_an_old_copy_is_remembered_and_goes_with_its_channel(tmp_path: Path) -> None:
    """R-QA-04, R-QA-09: the upgrade adds the table; removing the channel removes its rows."""
    engine = new_database(tmp_path)
    upgrade_to(engine, "0011")
    with engine.begin() as connection:
        connection.execute(text(CHANNEL))

    upgrade_to(engine, "0012")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO old_copies (channel_id, file_name, video_id, created_at)"
                " VALUES ('UCa', 'A video (kept copy).mkv', 'v1', 1)"
            )
        )
        assert connection.execute(text("SELECT dismissed FROM old_copies")).scalar() == 0
        connection.execute(text("DELETE FROM channels"))

    assert "old_copies" in table_names(engine)
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM old_copies")).scalar() == 0
