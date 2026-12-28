"""Tests for decoding pictures into photos."""

import io
from collections.abc import Callable

import pytest
from PIL import Image

from mitate.photo import (
    MAX_SIDE_PIXELS,
    Box,
    PhotoError,
    crop_photo,
    find_white_box,
    parse_photo,
)


def test_parse_photo_keeps_the_size_of_a_small_picture(
    encode_picture: Callable[..., bytes],
) -> None:
    """A 60x80 JPEG becomes a 60x80 PNG."""
    photo = parse_photo(encode_picture(60, 80, "JPEG"))

    with Image.open(io.BytesIO(photo.png)) as image:
        assert image.format == "PNG"
        assert image.size == (60, 80)
    assert (photo.width, photo.height) == (60, 80)


def test_parse_photo_shrinks_a_large_picture_to_the_side_limit(
    encode_picture: Callable[..., bytes],
) -> None:
    """A picture twice the limit wide keeps its proportions at the limit."""
    photo = parse_photo(encode_picture(MAX_SIDE_PIXELS * 2, MAX_SIDE_PIXELS))

    assert (photo.width, photo.height) == (MAX_SIDE_PIXELS, MAX_SIDE_PIXELS // 2)


def test_parse_photo_turns_a_rotated_camera_picture_upright() -> None:
    """A 60x80 JPEG tagged as rotated a quarter turn becomes 80x60."""
    buffer = io.BytesIO()
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: rotated 90 degrees clockwise.
    Image.new("RGB", (60, 80)).save(buffer, format="JPEG", exif=exif)

    photo = parse_photo(buffer.getvalue())

    assert (photo.width, photo.height) == (80, 60)


def test_parse_photo_removes_the_cut_from_the_top() -> None:
    """Cutting a quarter off a picture that is red on top leaves the blue part."""
    image = Image.new("RGB", (40, 100), "blue")
    image.paste("red", (0, 0, 40, 25))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")

    photo = parse_photo(buffer.getvalue(), top_cut=0.25)

    with Image.open(io.BytesIO(photo.png)) as cut:
        assert cut.size == (40, 75)
        assert cut.getpixel((20, 0)) == (0, 0, 255)


@pytest.mark.parametrize("raw", [b"", b"not a picture"], ids=["empty", "text"])
def test_parse_photo_rejects_bytes_that_are_not_a_picture(raw: bytes) -> None:
    """Bytes no decoder recognises raise PhotoError."""
    with pytest.raises(PhotoError, match="isn't a picture"):
        parse_photo(raw)


@pytest.mark.parametrize("top_cut", [-0.1, 1.0], ids=["negative", "whole picture"])
def test_parse_photo_rejects_a_cut_outside_the_picture(
    encode_picture: Callable[..., bytes], top_cut: float
) -> None:
    """A cut below 0, or one that would leave nothing, raises PhotoError."""
    with pytest.raises(PhotoError, match="cut must be"):
        parse_photo(encode_picture(), top_cut=top_cut)


def test_crop_photo_keeps_the_part_inside_the_box() -> None:
    """Cropping a picture to its blue corner gives a blue photo of that size."""
    image = Image.new("RGB", (40, 100), "red")
    image.paste("blue", (10, 20, 30, 60))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")

    photo = crop_photo(
        parse_photo(buffer.getvalue()), Box(left=10, top=20, right=30, bottom=60)
    )

    assert (photo.width, photo.height) == (20, 40)
    with Image.open(io.BytesIO(photo.png)) as cropped:
        assert cropped.getpixel((0, 0)) == (0, 0, 255)
        assert cropped.getpixel((19, 39)) == (0, 0, 255)


def test_find_white_box_surrounds_the_white_area(
    encode_mask: Callable[..., bytes],
) -> None:
    """A mask with one white rectangle gives that rectangle."""
    assert find_white_box(encode_mask(100, 200, (30, 40, 60, 90))) == Box(
        left=30, top=40, right=60, bottom=90
    )


def test_box_measures_its_sides() -> None:
    """A box from (30, 40) to (60, 90) is 30 wide and 50 high."""
    box = Box(left=30, top=40, right=60, bottom=90)

    assert (box.width, box.height) == (30, 50)


def test_find_white_box_ignores_dark_grey() -> None:
    """Pixels darker than mid-grey do not count as white."""
    mask = Image.new("L", (100, 200), 0)
    mask.paste(100, (0, 0, 100, 200))
    mask.paste(200, (30, 40, 60, 90))
    buffer = io.BytesIO()
    mask.save(buffer, format="PNG")

    assert find_white_box(buffer.getvalue()) == Box(
        left=30, top=40, right=60, bottom=90
    )


def test_find_white_box_of_a_black_mask_is_none(
    encode_mask: Callable[..., bytes],
) -> None:
    """A mask with no white area has no box."""
    assert find_white_box(encode_mask(100, 200)) is None
