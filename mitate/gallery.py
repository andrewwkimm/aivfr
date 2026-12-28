"""Keeps finished pictures and what was asked for in a folder on disk."""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from mitate.edits import Kind


class Record(BaseModel):
    """What a picture shows and how it was made."""

    model_config = ConfigDict(frozen=True)

    kind: Kind
    outfit_words: str
    from_outfit_photo: bool
    setting: str
    seed: int
    created: datetime


@dataclass(frozen=True)
class Picture:
    """A saved picture and its record."""

    path: Path
    record: Record


def save_picture(directory: Path, png: bytes, record: Record) -> Picture:
    """Writes a picture and its record to `directory` and returns them."""
    directory.mkdir(parents=True, exist_ok=True)
    stem = f"{record.created:%Y-%m-%d_%H%M%S}_{record.kind.value}_{record.seed}"
    path = directory / f"{stem}.png"
    path.write_bytes(png)
    # The record is written last so that a listed picture is always complete.
    path.with_suffix(".json").write_text(record.model_dump_json(), encoding="utf-8")
    return Picture(path, record)


def list_pictures(directory: Path) -> list[Picture]:
    """Returns the pictures in `directory`, newest first.

    A missing directory holds no pictures. A record whose picture file was
    deleted is skipped, since deleting the file is how a picture is removed.
    """
    pictures = [
        Picture(
            path.with_suffix(".png"),
            Record.model_validate_json(path.read_text(encoding="utf-8")),
        )
        for path in directory.glob("*.json")
        if path.with_suffix(".png").is_file()
    ]
    return sorted(pictures, key=lambda picture: picture.record.created, reverse=True)
