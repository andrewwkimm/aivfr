"""Tests for keeping pictures in the gallery and its folders."""

import io
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from PIL import Image

from mitate.edits import Kind
from mitate.gallery import (
    GalleryError,
    Record,
    clean_folder,
    delete_picture,
    list_folders,
    list_pictures,
    save_picture,
)

MORNING = datetime(2026, 3, 1, 9, 30, tzinfo=UTC)


def build_record(
    created: datetime = MORNING, kind: Kind = Kind.NEW, outfit_words: str = "a dress"
) -> Record:
    """Returns the record of a smiling picture in a cafe."""
    return Record(
        kind=kind,
        outfit_words=outfit_words,
        from_outfit_photo=False,
        setting="a cafe",
        expression="a big smile",
        body_words="",
        seed=7,
        created=created,
    )


@pytest.fixture
def png(encode_picture: Callable[..., bytes]) -> bytes:
    """Returns a 32 by 48 picture as the engine would render it."""
    return encode_picture(32, 48)


def test_save_picture_writes_the_picture_under_a_dated_name(
    tmp_path: Path, png: bytes
) -> None:
    """A picture is written as PNG named by its time, kind and seed."""
    picture = save_picture(tmp_path / "gallery", png, build_record())

    assert picture.path == tmp_path / "gallery" / "2026-03-01_093000_new_7.png"
    assert picture.folder == ""
    with Image.open(picture.path) as saved, Image.open(io.BytesIO(png)) as rendered:
        assert saved.tobytes() == rendered.tobytes()


def test_save_picture_puts_a_picture_in_a_folder_it_creates(
    tmp_path: Path, png: bytes
) -> None:
    """A folder name, spaces around it ignored, becomes a directory of the gallery."""
    picture = save_picture(tmp_path, png, build_record(), folder=" autumn ")

    assert picture.path.parent == tmp_path / "autumn"
    assert picture.folder == "autumn"
    assert picture.path.is_file()


def test_list_pictures_returns_saved_records_newest_first(
    tmp_path: Path, png: bytes
) -> None:
    """Pictures of the gallery and of a folder come back, the later one first."""
    older = save_picture(tmp_path, png, build_record(MORNING, Kind.SWAP))
    newer = save_picture(
        tmp_path, png, build_record(MORNING + timedelta(hours=1)), folder="autumn"
    )

    assert list_pictures(tmp_path) == [newer, older]


def test_a_record_keeps_words_outside_the_latin_alphabet(
    tmp_path: Path, png: bytes
) -> None:
    """Outfit words in Korean are read back as they were saved."""
    saved = save_picture(tmp_path, png, build_record(outfit_words="빨간 원피스"))

    (listed,) = list_pictures(tmp_path)

    assert listed.record.outfit_words == "빨간 원피스"
    assert listed == saved


def test_list_pictures_follows_a_picture_moved_to_another_folder(
    tmp_path: Path, png: bytes
) -> None:
    """A picture file moved by hand is listed, record intact, in its new folder."""
    saved = save_picture(tmp_path, png, build_record())
    (tmp_path / "winter").mkdir()
    moved = saved.path.rename(tmp_path / "winter" / saved.path.name)

    (listed,) = list_pictures(tmp_path)

    assert (listed.path, listed.folder) == (moved, "winter")
    assert listed.record == saved.record


def test_list_pictures_skips_files_mitate_did_not_make(
    tmp_path: Path, png: bytes
) -> None:
    """A PNG without a record and a file that is not a picture are not listed."""
    (tmp_path / "holiday.png").write_bytes(png)
    (tmp_path / "broken.png").write_bytes(b"not a picture")

    assert list_pictures(tmp_path) == []


def test_a_record_needs_a_time_with_a_zone() -> None:
    """A creation time without a zone is refused, as it cannot be put in order."""
    with pytest.raises(ValueError, match="timezone"):
        build_record(created=datetime(2026, 3, 1, 9, 30))


def test_list_pictures_of_a_missing_gallery_is_empty(tmp_path: Path) -> None:
    """A gallery that was never created holds no pictures."""
    assert list_pictures(tmp_path / "missing") == []


def test_list_folders_names_the_folders_in_order(tmp_path: Path, png: bytes) -> None:
    """Folders are listed alphabetically, without hidden ones or loose files."""
    save_picture(tmp_path, png, build_record(), folder="winter")
    save_picture(tmp_path, png, build_record(), folder="autumn")
    save_picture(tmp_path, png, build_record())
    (tmp_path / ".cache").mkdir()

    assert list_folders(tmp_path) == ["autumn", "winter"]


def test_delete_picture_removes_the_file_and_the_folder_it_empties(
    tmp_path: Path, png: bytes
) -> None:
    """Deleting the only picture of a folder leaves the gallery without either."""
    picture = save_picture(tmp_path, png, build_record(), folder="autumn")

    delete_picture(tmp_path, folder="autumn", name=picture.path.name)

    assert list_pictures(tmp_path) == []
    assert list_folders(tmp_path) == []


def test_delete_picture_keeps_a_folder_that_holds_other_files(
    tmp_path: Path, png: bytes
) -> None:
    """A folder with another picture in it survives the deletion of one."""
    deleted = save_picture(tmp_path, png, build_record(), folder="autumn")
    kept = save_picture(
        tmp_path, png, build_record(MORNING + timedelta(hours=1)), folder="autumn"
    )

    delete_picture(tmp_path, folder="autumn", name=deleted.path.name)

    assert list_pictures(tmp_path) == [kept]


def test_delete_picture_accepts_a_picture_that_is_already_gone(tmp_path: Path) -> None:
    """Deleting a picture that does not exist does nothing."""
    delete_picture(tmp_path, folder="", name="2026-03-01_093000_new_7.png")


def test_delete_picture_leaves_a_file_mitate_did_not_make(
    tmp_path: Path, png: bytes
) -> None:
    """A PNG without a record survives an attempt to delete it."""
    (tmp_path / "holiday.png").write_bytes(png)

    delete_picture(tmp_path, folder="", name="holiday.png")

    assert (tmp_path / "holiday.png").is_file()


@pytest.mark.parametrize(
    "name", ["../secret.png", "notes.txt", "autumn/x.png"], ids=str
)
def test_delete_picture_rejects_a_name_that_is_not_a_pictures(
    tmp_path: Path, name: str
) -> None:
    """A name with a path in it, or without the PNG ending, raises."""
    with pytest.raises(GalleryError, match="not the name of a picture"):
        delete_picture(tmp_path, folder="", name=name)


@pytest.mark.parametrize(
    "folder", ["..", ".hidden", "a/b", "a\\b", "ends.", "tab\there"], ids=repr
)
def test_clean_folder_rejects_a_name_that_could_leave_the_gallery(folder: str) -> None:
    """Dots at the ends, separators and control characters are refused."""
    with pytest.raises(GalleryError, match="cannot be a folder name"):
        clean_folder(folder)


@pytest.mark.parametrize(
    ("folder", "expected"),
    [("", ""), ("  ", ""), (" 120 lb ", "120 lb"), ("가을", "가을")],
    ids=repr,
)
def test_clean_folder_trims_a_usable_name(folder: str, expected: str) -> None:
    """A usable name comes back without the spaces around it."""
    assert clean_folder(folder) == expected
