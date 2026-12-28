"""Tests for keeping pictures in a folder."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from mitate.edits import Kind
from mitate.gallery import Record, list_pictures, save_picture

MORNING = datetime(2026, 3, 1, 9, 30, tzinfo=UTC)


def build_record(created: datetime = MORNING, kind: Kind = Kind.NEW) -> Record:
    """Returns the record of a picture of a red dress in a cafe."""
    return Record(
        kind=kind,
        outfit_words="a red dress",
        from_outfit_photo=False,
        setting="a cafe",
        seed=7,
        created=created,
    )


def test_save_picture_writes_the_picture_under_a_dated_name(tmp_path: Path) -> None:
    """A picture is written as PNG named by its time, kind and seed."""
    picture = save_picture(tmp_path / "pictures", b"png bytes", build_record())

    assert picture.path == tmp_path / "pictures" / "2026-03-01_093000_new_7.png"
    assert picture.path.read_bytes() == b"png bytes"


def test_list_pictures_returns_saved_records_newest_first(tmp_path: Path) -> None:
    """Two saved pictures come back with their records, the later one first."""
    older = save_picture(tmp_path, b"a", build_record(MORNING, Kind.SWAP))
    newer = save_picture(tmp_path, b"b", build_record(MORNING + timedelta(hours=1)))

    pictures = list_pictures(tmp_path)

    assert pictures == [newer, older]


def test_list_pictures_skips_a_picture_whose_file_was_deleted(tmp_path: Path) -> None:
    """A record left behind by a deleted picture file is not listed."""
    kept = save_picture(tmp_path, b"a", build_record(MORNING))
    deleted = save_picture(tmp_path, b"b", build_record(MORNING + timedelta(hours=1)))
    deleted.path.unlink()

    assert list_pictures(tmp_path) == [kept]


def test_list_pictures_of_a_missing_folder_is_empty(tmp_path: Path) -> None:
    """A folder that was never created holds no pictures."""
    assert list_pictures(tmp_path / "missing") == []
