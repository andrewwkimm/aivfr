"""Keeps finished pictures on disk, each carrying the record of what was asked."""

import contextlib
import io
from pathlib import Path

from PIL import Image, UnidentifiedImageError
from PIL.PngImagePlugin import PngInfo
from pydantic import AwareDatetime, BaseModel, ValidationError

from mitate.edits import Kind

# The PNG text field that holds a picture's record.
_RECORD_KEY = "mitate"
# Characters that some file system refuses in a name.
_UNUSABLE_IN_NAMES = frozenset('/\\:*?"<>|')


class GalleryError(ValueError):
    """Raised when a folder or picture name cannot be used in the gallery."""


class Record(BaseModel, frozen=True):
    """What a picture shows and how it was made."""

    kind: Kind
    outfit_words: str
    from_outfit_photo: bool
    setting: str
    expression: str
    body_words: str
    seed: int
    # Times without a zone cannot be put in order with times that have one.
    created: AwareDatetime


class Picture(BaseModel, frozen=True):
    """A saved picture: its file, its folder, and its record.

    The folder is empty for a picture kept in the gallery directory itself.
    """

    path: Path
    folder: str
    record: Record


def save_picture(
    gallery_dir: Path, png: bytes, record: Record, *, folder: str = ""
) -> Picture:
    """Writes a picture, with its record inside the file, and returns it.

    The picture goes into `folder` of the gallery, which is created if it
    does not exist, or into the gallery directory itself for an empty folder.

    Raises:
        GalleryError: The folder name cannot be used.
    """
    folder = clean_folder(folder)
    directory = gallery_dir / folder
    directory.mkdir(parents=True, exist_ok=True)
    stem = f"{record.created:%Y-%m-%d_%H%M%S}_{record.kind.value}_{record.seed}"
    path = directory / f"{stem}.png"
    text = PngInfo()
    text.add_text(_RECORD_KEY, record.model_dump_json())
    # The picture appears under its name only once it is complete.
    unfinished = path.with_suffix(".part")
    with Image.open(io.BytesIO(png)) as image:
        image.save(unfinished, format="PNG", pnginfo=text)
    unfinished.replace(path)
    return Picture(path=path, folder=folder, record=record)


def list_pictures(gallery_dir: Path) -> list[Picture]:
    """Returns the pictures in the gallery and its folders, newest first.

    A missing gallery holds no pictures. Files that mitate did not make are
    skipped.
    """
    pictures = []
    for folder in ("", *list_folders(gallery_dir)):
        for path in (gallery_dir / folder).glob("*.png"):
            record = _read_record(path)
            if record is not None:
                pictures.append(Picture(path=path, folder=folder, record=record))
    return sorted(pictures, key=lambda picture: picture.record.created, reverse=True)


def list_folders(gallery_dir: Path) -> list[str]:
    """Returns the names of the gallery's folders in alphabetical order."""
    return sorted(
        path.name
        for path in gallery_dir.glob("*")
        if path.is_dir() and not path.name.startswith(".")
    )


def delete_picture(gallery_dir: Path, *, folder: str, name: str) -> None:
    """Deletes the picture file `name` in `folder` of the gallery.

    A picture that is already gone stays gone, and a file that mitate did not
    make is left alone. A folder that the deletion empties is removed.

    Raises:
        GalleryError: The folder or the name cannot be a picture's.
    """
    if Path(name).name != name or not name.endswith(".png"):
        raise GalleryError(f"{name!r} is not the name of a picture.")
    folder = clean_folder(folder)
    path = gallery_dir / folder / name
    if _read_record(path) is None:
        return
    path.unlink(missing_ok=True)
    if folder:
        # rmdir refuses a folder that still holds something.
        with contextlib.suppress(OSError):
            path.parent.rmdir()


def clean_folder(folder: str) -> str:
    """Returns `folder` without the spaces around it, or "" for no folder.

    Raises:
        GalleryError: The name cannot be a folder's.
    """
    name = folder.strip()
    if (
        name.startswith(".")
        or name.endswith(".")
        or not _UNUSABLE_IN_NAMES.isdisjoint(name)
        or not name.isprintable()
    ):
        raise GalleryError(
            f"{folder!r} cannot be a folder name: it must not start or end with a "
            'dot, or contain any of / \\ : * ? " < > |'
        )
    return name


def _read_record(path: Path) -> Record | None:
    """Returns the record inside a picture file, or None if mitate did not make it."""
    try:
        with Image.open(path) as image:
            return Record.model_validate_json(image.info.get(_RECORD_KEY, ""))
    except (OSError, UnidentifiedImageError, ValidationError):
        return None
