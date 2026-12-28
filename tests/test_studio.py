"""Tests for rendering and recording the pictures of a fitting."""

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from mitate.edits import Fitting, Kind
from mitate.photo import Photo, parse_photo
from mitate.studio import make_pictures
from tests.conftest import FakeEngine

NOW = datetime(2026, 3, 1, 9, 30, tzinfo=UTC)
PERSON = Photo(png=b"person", width=600, height=800)


def test_make_pictures_yields_one_recorded_picture_per_edit() -> None:
    """A fitting of both kinds yields two pictures that record what was asked."""
    engine = FakeEngine(b"png bytes")
    fitting = Fitting(
        person=PERSON,
        outfit_words=" a red dress ",
        outfit_photo=Photo(png=b"outfit", width=500, height=700),
        expression=" a big smile ",
        body_words=" athletic ",
    )

    pictures = list(
        make_pictures(fitting, render=engine.render, seed=7, now=lambda: NOW)
    )

    assert [record.kind for record, _ in pictures] == [Kind.SWAP, Kind.NEW]
    assert all(png == b"png bytes" for _, png in pictures)
    record = pictures[0][0]
    assert record.outfit_words == "a red dress"
    assert record.from_outfit_photo
    assert record.setting == ""
    assert (record.expression, record.body_words) == ("a big smile", "athletic")
    assert (record.seed, record.created) == (7, NOW)


def test_make_pictures_gives_each_edit_its_own_engine_folder() -> None:
    """The two edits of one fitting read their inputs from different folders."""
    engine = FakeEngine(b"png bytes")
    fitting = Fitting(person=PERSON, outfit_words="a red dress")

    list(make_pictures(fitting, render=engine.render, seed=7, now=lambda: NOW))

    folders = [
        {Path(name).parts[0] for name in workflow.images}
        for workflow in engine.workflows
    ]
    assert folders == [{"mitate-7-swap"}, {"mitate-7-new"}]


def test_make_pictures_in_a_named_setting_shows_the_engine_the_head_alone(
    encode_picture: Callable[..., bytes], encode_mask: Callable[..., bytes]
) -> None:
    """The face found in the photo decides the head crop the new photo is made from."""
    engine = FakeEngine(
        b"png bytes", face_mask=encode_mask(600, 600, (250, 200, 350, 300))
    )
    fitting = Fitting(
        person=parse_photo(encode_picture(600, 600)),
        outfit_words="a red dress",
        setting="a cafe",
        kinds=frozenset({Kind.NEW}),
    )

    ((record, _),) = make_pictures(
        fitting, render=engine.render, seed=7, now=lambda: NOW
    )

    face_mask, new_photo = engine.workflows
    assert set(face_mask.images) == {"mitate-7-face/photo.png"}
    head = parse_photo(new_photo.images["mitate-7-new/reference1.png"])
    assert (head.width, head.height) == (220, 220)
    assert record.setting == "a cafe"


def test_make_pictures_in_a_named_setting_copes_with_a_photo_without_a_face(
    encode_picture: Callable[..., bytes], encode_mask: Callable[..., bytes]
) -> None:
    """When no face is found, the new photo is made from the whole photo."""
    engine = FakeEngine(b"png bytes", face_mask=encode_mask(600, 600))
    person = parse_photo(encode_picture(600, 600))
    fitting = Fitting(
        person=person,
        outfit_words="a red dress",
        setting="a cafe",
        kinds=frozenset({Kind.NEW}),
    )

    list(make_pictures(fitting, render=engine.render, seed=7, now=lambda: NOW))

    assert engine.workflows[1].images == {"mitate-7-new/reference1.png": person.png}


def test_make_pictures_in_the_same_place_does_not_look_for_a_face() -> None:
    """Without a setting, the only workflows are those of the two pictures."""
    engine = FakeEngine(b"png bytes")
    fitting = Fitting(person=PERSON, outfit_words="a red dress")

    list(make_pictures(fitting, render=engine.render, seed=7, now=lambda: NOW))

    assert all("face" not in workflow.graph for workflow in engine.workflows)
