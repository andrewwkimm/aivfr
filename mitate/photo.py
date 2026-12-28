"""Decodes pictures into upright, size-limited photos."""

import io

from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field

# The engine resizes every reference to about one megapixel, so a larger
# side only costs disk and memory.
MAX_SIDE_PIXELS = 2048
# A mask's levels run from 0 to 255; its soft edge counts as black.
_WHITE = 127


class PhotoError(ValueError):
    """Raised when a picture cannot be read or cut as asked."""


class Photo(BaseModel, frozen=True):
    """A decoded picture, upright and encoded as PNG."""

    png: bytes = Field(repr=False)
    width: int
    height: int


class Box(BaseModel, frozen=True):
    """A rectangle of a photo, in pixels from its top-left corner."""

    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        """The distance from the left edge to the right edge."""
        return self.right - self.left

    @property
    def height(self) -> int:
        """The distance from the top edge to the bottom edge."""
        return self.bottom - self.top


def parse_photo(raw: bytes, *, top_cut: float = 0.0) -> Photo:
    """Returns the picture in `raw` as a photo, or raises PhotoError.

    `top_cut` is the fraction of the picture's height to remove from its top,
    which keeps a face out of a photo of an outfit or a body.
    """
    if not 0 <= top_cut < 1:
        raise PhotoError(f"The cut must be at least 0 and below 1, not {top_cut!r}.")
    try:
        with Image.open(io.BytesIO(raw)) as opened:
            image = ImageOps.exif_transpose(opened).convert("RGB")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as error:
        raise PhotoError("That file isn't a picture mitate can read.") from error
    image = image.crop((0, round(image.height * top_cut), image.width, image.height))
    image.thumbnail((MAX_SIDE_PIXELS, MAX_SIDE_PIXELS))
    return _encode(image)


def crop_photo(photo: Photo, box: Box) -> Photo:
    """Returns the part of the photo inside `box`."""
    with Image.open(io.BytesIO(photo.png)) as image:
        return _encode(image.crop((box.left, box.top, box.right, box.bottom)))


def find_white_box(mask_png: bytes) -> Box | None:
    """Returns the box around the white area of a mask, or None if it has none."""
    with Image.open(io.BytesIO(mask_png)) as mask:
        bounds = mask.convert("L").point(lambda level: 255 * (level > _WHITE)).getbbox()
    if bounds is None:
        return None
    left, top, right, bottom = bounds
    return Box(left=left, top=top, right=right, bottom=bottom)


def _encode(image: Image.Image) -> Photo:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return Photo(png=buffer.getvalue(), width=image.width, height=image.height)
