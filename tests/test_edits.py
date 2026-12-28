"""Tests for planning the edits of a fitting."""

from collections.abc import Callable

import pytest

from mitate.edits import Fitting, Framing, Kind, Reference, needs_face, plan_edits
from mitate.photo import Box, Photo, parse_photo

PERSON = Photo(png=b"person", width=600, height=800)
OUTFIT = Photo(png=b"outfit", width=500, height=700)
BODY = Photo(png=b"body", width=400, height=900)


def test_plan_edits_makes_the_swap_before_the_new_photo() -> None:
    """A fitting that leaves the kinds at their default plans both, swap first."""
    edits = plan_edits(Fitting(person=PERSON, outfit_words="a red dress"))

    assert [edit.kind for edit in edits] == [Kind.SWAP, Kind.NEW]


@pytest.mark.parametrize("kind", list(Kind))
def test_plan_edits_makes_only_the_requested_kind(kind: Kind) -> None:
    """A fitting that names one kind plans one edit of that kind."""
    fitting = Fitting(
        person=PERSON, outfit_words="a red dress", kinds=frozenset({kind})
    )

    edits = plan_edits(fitting)

    assert [edit.kind for edit in edits] == [kind]


def test_swap_from_words_edits_the_persons_photo_in_place() -> None:
    """A swap from words sees only the person's photo and keeps its size."""
    fitting = Fitting(
        person=PERSON, outfit_words="a red dress.", kinds=frozenset({Kind.SWAP})
    )

    (edit,) = plan_edits(fitting)

    assert [reference.photo for reference in edit.references] == [PERSON]
    assert edit.canvas is None
    assert "Replace the clothes of the person in the image with a red dress." in (
        edit.instruction
    )
    assert "background" in edit.instruction


def test_swap_from_a_photo_numbers_the_person_and_the_outfit() -> None:
    """A swap from an outfit photo and words names both and adds the words."""
    fitting = Fitting(
        person=PERSON,
        outfit_photo=OUTFIT,
        outfit_words="black heels",
        kinds=frozenset({Kind.SWAP}),
    )

    (edit,) = plan_edits(fitting)

    assert [reference.photo for reference in edit.references] == [PERSON, OUTFIT]
    assert (
        "the person in <image1> with the outfit shown in <image2>, with black heels."
        in edit.instruction
    )


def test_swap_changes_the_build_only_from_words() -> None:
    """A swap uses the body words and leaves the body photo out."""
    fitting = Fitting(
        person=PERSON,
        outfit_words="a red dress",
        body_words="athletic",
        body_photo=BODY,
        kinds=frozenset({Kind.SWAP}),
    )

    (edit,) = plan_edits(fitting)

    assert BODY not in [reference.photo for reference in edit.references]
    assert "Change the person's build to: athletic." in edit.instruction


def test_swap_without_body_words_leaves_the_build_alone() -> None:
    """A swap with no body words says nothing about the build."""
    fitting = Fitting(
        person=PERSON, outfit_words="a red dress", kinds=frozenset({Kind.SWAP})
    )

    (edit,) = plan_edits(fitting)

    assert "build" not in edit.instruction


@pytest.mark.parametrize(
    ("framing", "shot", "canvas"),
    [
        (Framing.FULL, "full-body", (832, 1248)),
        (Framing.WAIST, "waist-up", (896, 1152)),
        (Framing.CLOSE, "head-and-shoulders", (1024, 1024)),
    ],
)
def test_new_photo_is_framed_and_sized_as_requested(
    framing: Framing, shot: str, canvas: tuple[int, int]
) -> None:
    """Each framing names its shot and draws on its own canvas."""
    fitting = Fitting(
        person=PERSON,
        outfit_words="a red dress",
        kinds=frozenset({Kind.NEW}),
        framing=framing,
    )

    (edit,) = plan_edits(fitting)

    assert f"Create a new {shot} photograph" in edit.instruction
    assert edit.canvas == canvas


def test_new_photo_numbers_the_person_the_body_and_the_outfit_in_order() -> None:
    """A new photo from all three photos refers to each by its position."""
    fitting = Fitting(
        person=PERSON,
        outfit_photo=OUTFIT,
        body_photo=BODY,
        body_words="tall",
        kinds=frozenset({Kind.NEW}),
    )

    (edit,) = plan_edits(fitting)

    assert [reference.photo for reference in edit.references] == [PERSON, BODY, OUTFIT]
    assert "facial identity and hair from <image1>" in edit.instruction
    assert "<image2> shows a body without a head" in edit.instruction
    assert "wears and carries only the outfit shown in <image3>," in edit.instruction
    assert "The person's build: tall." in edit.instruction


def test_new_photo_without_a_setting_keeps_the_place_and_the_background() -> None:
    """A blank setting reuses the place of the photo, whose background stays."""
    fitting = Fitting(
        person=PERSON,
        outfit_words="a red dress",
        setting="  ",
        kinds=frozenset({Kind.NEW}),
        framing=Framing.WAIST,
    )

    (edit,) = plan_edits(fitting)

    assert "The setting is the same place as in the image." in edit.instruction
    assert not edit.references[0].plain_background


def test_full_body_photo_without_a_setting_steps_back_from_the_person() -> None:
    """A full-body photo in the same place asks for a view from further back."""
    fitting = Fitting(
        person=PERSON, outfit_words="a red dress", kinds=frozenset({Kind.NEW})
    )

    (edit,) = plan_edits(fitting)

    assert "seen from further back" in edit.instruction


def test_new_photo_with_a_setting_and_no_face_uses_the_whole_photo() -> None:
    """Without a face box, the whole photo is the reference, on a plain backdrop."""
    fitting = Fitting(
        person=PERSON,
        outfit_photo=OUTFIT,
        setting="a cafe terrace.",
        kinds=frozenset({Kind.NEW}),
    )

    (edit,) = plan_edits(fitting)

    assert "The setting is a cafe terrace." in edit.instruction
    assert [reference.photo for reference in edit.references] == [PERSON, OUTFIT]
    assert [reference.plain_background for reference in edit.references] == [
        True,
        False,
    ]


def test_new_photo_with_a_setting_sees_the_head_and_the_body_apart(
    encode_picture: Callable[..., bytes],
) -> None:
    """A face 100 pixels high in a tall photo gives a head square and the rest.

    The head square is 2.2 faces wide around the face. The body starts 0.15
    faces below the face box and runs to the bottom of the photo.
    """
    person = parse_photo(encode_picture(600, 1000))
    fitting = Fitting(
        person=person,
        outfit_photo=OUTFIT,
        setting="a cafe terrace",
        kinds=frozenset({Kind.NEW}),
    )

    (edit,) = plan_edits(fitting, face=Box(left=260, top=100, right=340, bottom=200))

    head, body, outfit = edit.references
    assert (head.photo.width, head.photo.height) == (220, 220)
    assert (body.photo.width, body.photo.height) == (600, 785)
    assert outfit.photo == OUTFIT
    assert [reference.plain_background for reference in edit.references] == [
        True,
        True,
        False,
    ]
    assert "facial identity and hair from <image1>" in edit.instruction
    assert "<image2> shows a body without a head" in edit.instruction
    assert "the outfit shown in <image3>" in edit.instruction


def test_head_square_stops_at_the_edges_of_the_photo(
    encode_picture: Callable[..., bytes],
) -> None:
    """A face in the top-left corner gives a head crop cut off by the edges."""
    person = parse_photo(encode_picture(600, 1000))
    fitting = Fitting(
        person=person,
        outfit_words="a red dress",
        setting="a cafe",
        kinds=frozenset({Kind.NEW}),
    )

    (edit,) = plan_edits(fitting, face=Box(left=0, top=0, right=100, bottom=100))

    head = edit.references[0].photo
    assert (head.width, head.height) == (160, 160)


def test_close_up_photo_gives_no_body_to_copy(
    encode_picture: Callable[..., bytes],
) -> None:
    """With less than two face heights below the chin, only the head is used."""
    person = parse_photo(encode_picture(600, 600))
    fitting = Fitting(
        person=person,
        outfit_words="a red dress",
        setting="a cafe",
        kinds=frozenset({Kind.NEW}),
    )

    (edit,) = plan_edits(fitting, face=Box(left=200, top=100, right=400, bottom=350))

    assert len(edit.references) == 1
    assert "body without a head" not in edit.instruction


def test_described_build_replaces_the_body_of_the_photo(
    encode_picture: Callable[..., bytes],
) -> None:
    """With body words, the person's own body is not shown to the model."""
    person = parse_photo(encode_picture(600, 1000))
    fitting = Fitting(
        person=person,
        outfit_words="a red dress",
        setting="a cafe",
        body_words="athletic",
        kinds=frozenset({Kind.NEW}),
    )

    (edit,) = plan_edits(fitting, face=Box(left=260, top=100, right=340, bottom=200))

    assert len(edit.references) == 1
    assert "The person's build: athletic." in edit.instruction


def test_body_photo_replaces_the_body_of_the_photo(
    encode_picture: Callable[..., bytes],
) -> None:
    """With a body photo, it is the body reference, on a plain backdrop."""
    person = parse_photo(encode_picture(600, 1000))
    fitting = Fitting(
        person=person,
        outfit_words="a red dress",
        setting="a cafe",
        body_photo=BODY,
        kinds=frozenset({Kind.NEW}),
    )

    (edit,) = plan_edits(fitting, face=Box(left=260, top=100, right=340, bottom=200))

    assert edit.references[1:] == (Reference(photo=BODY, plain_background=True),)


def test_new_photo_without_a_setting_ignores_the_face(
    encode_picture: Callable[..., bytes],
) -> None:
    """In the same place, the whole photo is the reference even with a face box."""
    person = parse_photo(encode_picture(600, 1000))
    fitting = Fitting(
        person=person, outfit_words="a red dress", kinds=frozenset({Kind.NEW})
    )

    (edit,) = plan_edits(fitting, face=Box(left=260, top=100, right=340, bottom=200))

    assert [reference.photo for reference in edit.references] == [person]


def test_swap_keeps_the_expression_unless_one_is_asked_for() -> None:
    """A swap with an expression asks for it and no longer keeps the old one."""
    kept = Fitting(
        person=PERSON, outfit_words="a red dress", kinds=frozenset({Kind.SWAP})
    )
    changed = kept.model_copy(update={"expression": " a big smile. "})

    (kept_edit,) = plan_edits(kept)
    (changed_edit,) = plan_edits(changed)

    assert "Keep the person's face, hair, expression, pose" in kept_edit.instruction
    assert "Change the person's facial expression to: a big smile." in (
        changed_edit.instruction
    )
    assert "Keep the person's face, hair, pose" in changed_edit.instruction


@pytest.mark.parametrize(
    ("expression", "expected"),
    [("", "relaxed and natural"), ("a big smile", "a big smile")],
    ids=["left out", "given"],
)
def test_new_photo_has_a_relaxed_expression_unless_one_is_asked_for(
    expression: str, expected: str
) -> None:
    """A new photo names the expression asked for, or a relaxed one."""
    fitting = Fitting(
        person=PERSON,
        outfit_words="a red dress",
        expression=expression,
        kinds=frozenset({Kind.NEW}),
    )

    (edit,) = plan_edits(fitting)

    assert f"The person's facial expression: {expected}." in edit.instruction


@pytest.mark.parametrize(
    ("kinds", "setting", "expected"),
    [
        (frozenset(Kind), "a cafe", True),
        (frozenset({Kind.NEW}), "a cafe", True),
        (frozenset({Kind.NEW}), " ", False),
        (frozenset({Kind.SWAP}), "a cafe", False),
    ],
    ids=["both kinds", "new in a setting", "new in place", "swap only"],
)
def test_face_is_needed_only_for_a_new_photo_in_a_named_setting(
    kinds: frozenset[Kind], setting: str, expected: bool
) -> None:
    """Only a new photo with a non-blank setting needs the face."""
    fitting = Fitting(
        person=PERSON, outfit_words="a dress", setting=setting, kinds=kinds
    )

    assert needs_face(fitting) is expected


@pytest.mark.parametrize("words", ["", "   "], ids=["empty", "blank"])
def test_fitting_without_an_outfit_is_rejected(words: str) -> None:
    """A fitting with no outfit photo and no outfit words raises ValueError."""
    with pytest.raises(ValueError, match="Add an outfit"):
        Fitting(person=PERSON, outfit_words=words)


def test_fitting_without_a_picture_to_make_is_rejected() -> None:
    """A fitting with an empty set of kinds raises ValueError."""
    with pytest.raises(ValueError, match="at least one picture"):
        Fitting(person=PERSON, outfit_words="a red dress", kinds=frozenset())
