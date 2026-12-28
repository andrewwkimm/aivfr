"""Decides the edits a fitting needs and words the instruction for each."""

from enum import StrEnum
from typing import Self

from pydantic import BaseModel, model_validator
from pydantic_core import PydanticCustomError

from mitate.photo import Box, Photo, crop_photo


class Kind(StrEnum):
    """The pictures a fitting can make."""

    SWAP = "swap"  # the person's own photo with only the clothes changed
    NEW = "new"  # a new photo of the person


class Framing(StrEnum):
    """How much of the person a new photo shows."""

    FULL = "full"
    WAIST = "waist"
    CLOSE = "close"


class _Frame(BaseModel, frozen=True):
    shot: str
    crop: str
    canvas: tuple[int, int]


# Canvases are about one megapixel, the size the model was run at, in
# multiples of 32 pixels.
_FRAMES = {
    Framing.FULL: _Frame(
        shot="full-body",
        crop="The photo shows the person from head to toe.",
        canvas=(832, 1248),
    ),
    Framing.WAIST: _Frame(
        shot="waist-up",
        crop="The camera is close: the photo is cropped at the waist, and the legs "
        "and feet are not visible.",
        canvas=(896, 1152),
    ),
    Framing.CLOSE: _Frame(
        shot="head-and-shoulders",
        crop="The camera is close: the photo is cropped at the chest, and only the "
        "head and shoulders are visible.",
        canvas=(1024, 1024),
    ),
}

# A square this many times the size of the face takes in the hair and the neck.
_HEAD_TO_FACE = 2.2
# The chin ends this many face heights below the box around the face.
_CHIN_TO_FACE = 0.15
# With less than this many face heights below the chin, the photo shows too
# little of the body to copy its build.
_MIN_BODY_TO_FACE = 2.0


class Fitting(BaseModel, frozen=True):
    """One request to dress a person in an outfit.

    The outfit is a photo, words, or both. An empty setting keeps the place in
    the person's photo, and an empty expression keeps the person's own. A body
    photo shows the build to copy and must not include a head, because a
    second face competes with the person's own.

    A fitting with no outfit, or with no kind of picture to make, is rejected
    with a message meant for the person who asked.
    """

    person: Photo
    outfit_words: str = ""
    outfit_photo: Photo | None = None
    setting: str = ""
    expression: str = ""
    body_words: str = ""
    body_photo: Photo | None = None
    kinds: frozenset[Kind] = frozenset(Kind)
    framing: Framing = Framing.FULL

    @model_validator(mode="after")
    def _check_outfit_and_kinds(self) -> Self:
        if self.outfit_photo is None and not self.outfit_words.strip():
            raise PydanticCustomError(
                "missing_outfit", "Add an outfit: a photo, a description, or both."
            )
        if not self.kinds:
            raise PydanticCustomError(
                "missing_kind", "Choose at least one picture to make."
            )
        return self


class Reference(BaseModel, frozen=True):
    """A photo the model sees, optionally with its background made plain."""

    photo: Photo
    plain_background: bool = False


class Edit(BaseModel, frozen=True):
    """One picture to make: the instruction, its references, and its canvas.

    A canvas of None keeps the size of the first reference.
    """

    kind: Kind
    instruction: str
    references: tuple[Reference, ...]
    canvas: tuple[int, int] | None


def needs_face(fitting: Fitting) -> bool:
    """Returns whether planning `fitting` uses where the person's face is."""
    return Kind.NEW in fitting.kinds and bool(_phrase(fitting.setting))


def plan_edits(fitting: Fitting, *, face: Box | None = None) -> tuple[Edit, ...]:
    """Returns one edit per requested picture, the clothes swap first.

    `face` is the box around the face in the person's photo. It is used when
    `needs_face` holds, and without it a new photo follows a named setting
    less closely.
    """
    edits = []
    if Kind.SWAP in fitting.kinds:
        edits.append(_plan_swap(fitting))
    if Kind.NEW in fitting.kinds:
        edits.append(_plan_new(fitting, face))
    return tuple(edits)


def _plan_swap(fitting: Fitting) -> Edit:
    photos = [fitting.person]
    if fitting.outfit_photo is not None:
        photos.append(fitting.outfit_photo)
    names = _image_names(len(photos))
    person = names[0]
    outfit = names[1] if fitting.outfit_photo is not None else None

    sentences = [
        f"Replace the clothes of the person in {person} with "
        f"{_clothes(fitting, outfit)}."
    ]
    build = _phrase(fitting.body_words)
    if build:
        sentences.append(f"Change the person's build to: {build}.")
    expression = _phrase(fitting.expression)
    if expression:
        sentences.append(f"Change the person's facial expression to: {expression}.")
    kept = "face, hair, pose" if expression else "face, hair, expression, pose"
    sentences.append(
        f"Keep the person's {kept}, the background, the lighting and the colour "
        f"grade of {person} unchanged."
    )
    return Edit(
        kind=Kind.SWAP,
        instruction=" ".join(sentences),
        references=tuple(Reference(photo=photo) for photo in photos),
        canvas=None,
    )


def _plan_new(fitting: Fitting, face: Box | None) -> Edit:
    setting = _phrase(fitting.setting)
    build = _phrase(fitting.body_words)
    identity_photo = fitting.person
    body_photo = fitting.body_photo
    # Shown the whole photo, the model repaints its composition and backdrop
    # in place of a named setting, so it gets the head and the body apart.
    if setting and face is not None:
        identity_photo = crop_photo(fitting.person, _head_box(fitting.person, face))
        body_box = _body_box(fitting.person, face)
        if body_photo is None and not build and body_box is not None:
            body_photo = crop_photo(fitting.person, body_box)

    # A named setting only holds when the model cannot see another one.
    plain = bool(setting)
    references = [Reference(photo=identity_photo, plain_background=plain)]
    if body_photo is not None:
        references.append(Reference(photo=body_photo, plain_background=plain))
    if fitting.outfit_photo is not None:
        references.append(Reference(photo=fitting.outfit_photo))
    names = iter(_image_names(len(references)))
    person = next(names)
    body = next(names) if body_photo is not None else None
    outfit = next(names) if fitting.outfit_photo is not None else None
    frame = _FRAMES[fitting.framing]

    sentences = [
        f"Create a new {frame.shot} photograph of the person in {person}.",
        frame.crop,
        f"Take the person's facial identity and hair from {person}, not the "
        "pose, clothes, jewellery or bag.",
    ]
    if body is not None:
        sentences.append(
            f"{body} shows a body without a head: take only its body "
            "proportions, not its clothes or anything it carries."
        )
    if build:
        sentences.append(f"The person's build: {build}.")
    sentences.append(
        f"The person wears and carries only {_clothes(fitting, outfit)}, with "
        "nothing layered under or over it."
    )
    sentences.append(_setting_sentence(setting, person, fitting.framing))
    expression = _phrase(fitting.expression) or "relaxed and natural"
    sentences.append(
        "The person's head is upright, looking at the camera. The person's "
        f"facial expression: {expression}. The person has natural adult "
        "proportions. Realistic candid photo, natural skin texture."
    )
    return Edit(
        kind=Kind.NEW,
        instruction=" ".join(sentences),
        references=tuple(references),
        canvas=frame.canvas,
    )


def _head_box(person: Photo, face: Box) -> Box:
    """Returns the square around the face that holds the head, within the photo."""
    reach = round(_HEAD_TO_FACE * max(face.width, face.height) / 2)
    center_x = (face.left + face.right) // 2
    center_y = (face.top + face.bottom) // 2
    return Box(
        left=max(0, center_x - reach),
        top=max(0, center_y - reach),
        right=min(person.width, center_x + reach),
        bottom=min(person.height, center_y + reach),
    )


def _body_box(person: Photo, face: Box) -> Box | None:
    """Returns the part of the photo below the chin, or None if it is too short."""
    top = face.bottom + round(_CHIN_TO_FACE * face.height)
    if person.height - top < _MIN_BODY_TO_FACE * face.height:
        return None
    return Box(left=0, top=top, right=person.width, bottom=person.height)


def _setting_sentence(setting: str, person: str, framing: Framing) -> str:
    if setting:
        return (
            f"The setting is {setting}. The plain grey backdrop of {person} is not "
            "part of the setting."
        )
    if framing is Framing.FULL:
        return (
            f"The setting is the same place as in {person}, seen from further "
            "back so that the whole body is in frame."
        )
    return f"The setting is the same place as in {person}."


def _clothes(fitting: Fitting, outfit: str | None) -> str:
    words = _phrase(fitting.outfit_words)
    if outfit is None:
        return words
    shown = f"the outfit shown in {outfit}"
    return f"{shown}, with {words}" if words else shown


def _image_names(count: int) -> list[str]:
    """Returns how an instruction refers to each of `count` references.

    The model expects numbered tags only when it is given several images.
    """
    if count == 1:
        return ["the image"]
    return [f"<image{number}>" for number in range(1, count + 1)]


def _phrase(text: str) -> str:
    """Returns typed words ready to sit inside a sentence."""
    return text.strip().rstrip(".").strip()
