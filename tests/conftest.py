"""Support shared by the mitate tests."""

import io
import threading
from collections.abc import Callable, Collection
from typing import Self

import pytest
from PIL import Image

from mitate.comfyui import ComfyUIError
from mitate.workflow import Workflow

HOLD_SECONDS = 5.0


class FakeEngine:
    """An image engine that returns fixed pictures, or fails when told to.

    A face-mask workflow gets `face_mask`; every other workflow gets `picture`.
    """

    def __init__(
        self,
        picture: bytes,
        *,
        face_mask: bytes = b"",
        failure: str = "",
        held_kinds: Collection[str] = (),
    ) -> None:
        """Makes an engine that raises ComfyUIError(failure) when one is given."""
        self.picture = picture
        self.face_mask = face_mask
        self.failure = failure
        self.held_kinds = held_kinds
        self.workflows: list[Workflow] = []
        self.is_closed = False
        # Set once a render has begun, and once the engine is told to stop.
        self.began = threading.Event()
        self.interrupted = threading.Event()

    def __enter__(self) -> Self:
        """Returns the engine, as the real one does."""
        return self

    def __exit__(self, *_: object) -> None:
        """Closes the engine."""
        self.close()

    def render(self, workflow: Workflow) -> bytes:
        """Records the workflow and returns the picture.

        A workflow whose picture kind is in `held_kinds` is held until the
        engine is interrupted, and then fails as an interrupted run does.
        """
        if self.failure:
            raise ComfyUIError(self.failure)
        self.workflows.append(workflow)
        self.began.set()
        if any(
            f"-{kind}/" in name for kind in self.held_kinds for name in workflow.images
        ):
            assert self.interrupted.wait(HOLD_SECONDS), "Nobody stopped the render."
            raise ComfyUIError("The picture was stopped before it was finished.")
        if "face" in workflow.graph:
            return self.face_mask
        return self.picture

    def interrupt(self) -> None:
        """Releases a held render."""
        self.interrupted.set()

    def close(self) -> None:
        """Marks the engine closed."""
        self.is_closed = True


@pytest.fixture
def encode_picture() -> Callable[..., bytes]:
    """Returns a function that encodes a plain picture of a given size."""

    def encode(width: int = 60, height: int = 80, image_format: str = "PNG") -> bytes:
        buffer = io.BytesIO()
        Image.new("RGB", (width, height), "teal").save(buffer, format=image_format)
        return buffer.getvalue()

    return encode


@pytest.fixture
def encode_mask() -> Callable[..., bytes]:
    """Returns a function that encodes a black mask with an optional white box."""

    def encode(
        width: int, height: int, white: tuple[int, int, int, int] | None = None
    ) -> bytes:
        mask = Image.new("L", (width, height), 0)
        if white is not None:
            mask.paste(255, white)
        buffer = io.BytesIO()
        mask.save(buffer, format="PNG")
        return buffer.getvalue()

    return encode
