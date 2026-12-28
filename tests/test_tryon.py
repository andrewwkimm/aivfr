"""Tests for making and saving the pictures of a try-on."""

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from mitate.edits import Kind, TryOn
from mitate.gallery import list_pictures
from mitate.photo import Photo, parse_photo
from mitate.tryon import try_on
from tests.conftest import FakeEngine

NOW = datetime(2026, 3, 1, 9, 30, tzinfo=UTC)


def test_try_on_saves_one_recorded_picture_per_edit(tmp_path: Path) -> None:
    """A try-on of both kinds saves two pictures that record what was asked."""
    engine = FakeEngine(b"png bytes")
    tryon = TryOn(
        person=Photo(b"person", 600, 800),
        outfit_words=" a red dress ",
        outfit_photo=Photo(b"outfit", 500, 700),
    )

    pictures = list(
        try_on(
            tryon, render=engine.render, pictures_dir=tmp_path, seed=7, now=lambda: NOW
        )
    )

    assert [picture.record.kind for picture in pictures] == [Kind.SWAP, Kind.NEW]
    assert all(picture.path.read_bytes() == b"png bytes" for picture in pictures)
    record = pictures[0].record
    assert record.outfit_words == "a red dress"
    assert record.from_outfit_photo
    assert record.setting == ""
    assert (record.seed, record.created) == (7, NOW)
    assert sorted(list_pictures(tmp_path), key=lambda picture: picture.path) == sorted(
        pictures, key=lambda picture: picture.path
    )


def test_try_on_gives_each_edit_its_own_engine_folder(tmp_path: Path) -> None:
    """The two edits of one try-on read their inputs from different folders."""
    engine = FakeEngine(b"png bytes")
    tryon = TryOn(person=Photo(b"person", 600, 800), outfit_words="a red dress")

    list(
        try_on(
            tryon, render=engine.render, pictures_dir=tmp_path, seed=7, now=lambda: NOW
        )
    )

    folders = [
        {Path(name).parts[0] for name in workflow.images}
        for workflow in engine.workflows
    ]
    assert folders == [{"mitate-7-swap"}, {"mitate-7-new"}]


def test_try_on_in_a_named_setting_shows_the_engine_the_head_alone(
    tmp_path: Path,
    encode_picture: Callable[..., bytes],
    encode_mask: Callable[..., bytes],
) -> None:
    """The face found in the photo decides the head crop the new photo is made from."""
    engine = FakeEngine(
        b"png bytes", face_mask=encode_mask(600, 600, (250, 200, 350, 300))
    )
    tryon = TryOn(
        person=parse_photo(encode_picture(600, 600)),
        outfit_words="a red dress",
        setting="a cafe",
        kinds=frozenset({Kind.NEW}),
    )

    (picture,) = try_on(
        tryon, render=engine.render, pictures_dir=tmp_path, seed=7, now=lambda: NOW
    )

    face_mask, new_photo = engine.workflows
    assert set(face_mask.images) == {"mitate-7-face/photo.png"}
    head = parse_photo(new_photo.images["mitate-7-new/reference1.png"])
    assert (head.width, head.height) == (220, 220)
    assert picture.record.setting == "a cafe"


def test_try_on_in_a_named_setting_copes_with_a_photo_without_a_face(
    tmp_path: Path,
    encode_picture: Callable[..., bytes],
    encode_mask: Callable[..., bytes],
) -> None:
    """When no face is found, the new photo is made from the whole photo."""
    engine = FakeEngine(b"png bytes", face_mask=encode_mask(600, 600))
    person = parse_photo(encode_picture(600, 600))
    tryon = TryOn(
        person=person,
        outfit_words="a red dress",
        setting="a cafe",
        kinds=frozenset({Kind.NEW}),
    )

    list(
        try_on(
            tryon, render=engine.render, pictures_dir=tmp_path, seed=7, now=lambda: NOW
        )
    )

    assert engine.workflows[1].images == {"mitate-7-new/reference1.png": person.png}


def test_try_on_in_the_same_place_does_not_look_for_a_face(tmp_path: Path) -> None:
    """Without a setting, the only workflows are those of the two pictures."""
    engine = FakeEngine(b"png bytes")
    tryon = TryOn(person=Photo(b"person", 600, 800), outfit_words="a red dress")

    list(
        try_on(
            tryon, render=engine.render, pictures_dir=tmp_path, seed=7, now=lambda: NOW
        )
    )

    assert all("face" not in workflow.graph for workflow in engine.workflows)
