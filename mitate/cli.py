"""Defines the mitate commands and runs the one named on the command line."""

import contextlib
import logging
import random
import socket
import sys
import webbrowser
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Annotated

import httpx2
import platformdirs
import uvicorn
from cyclopts import App, Parameter, validators
from pydantic import ValidationError

from mitate import comfyui
from mitate.edits import Fitting, Framing, Kind
from mitate.gallery import GalleryError, clean_folder, save_picture
from mitate.install import InstallError, download_models, install_comfyui
from mitate.photo import Photo, PhotoError, parse_photo
from mitate.studio import make_pictures
from mitate.web.app import build_app
from mitate.web.jobs import Worker

_HOST = "127.0.0.1"
# The models hold nearly all the memory of a 12 GB graphics card while the
# engine runs.
_ENGINE_IDLE_SECONDS = 600.0
_SEED_LIMIT = 2**32
_DOWNLOAD_TIMEOUT_SECONDS = 60.0
# The status a shell gives a command stopped with Ctrl+C.
_INTERRUPTED = 130

app = App(name="mitate", help="A local AI virtual fitting room.")


def main(argv: Sequence[str] | None = None) -> int:
    """Runs the command in `argv`, by default the process's, and returns its status."""
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    return app(argv, result_action="return_int_as_exit_code_else_zero")


@app.command
def setup() -> int:
    """Install ComfyUI and download the models, skipping what is already there."""
    install_dir = _install_dir()
    try:
        install_comfyui(install_dir)
        with httpx2.Client(
            timeout=_DOWNLOAD_TIMEOUT_SECONDS, follow_redirects=True
        ) as client:
            download_models(install_dir, client=client, report=print)
    except InstallError as error:
        return _fail(error, status=1)
    print("mitate is ready. Open it with: mitate web")
    return 0


@app.command
def web(*, port: int = 8765, browser: bool = True) -> int:
    """Open the web app.

    Args:
        port: The port to serve the app on.
        browser: Open the app in a browser once it is running.
    """
    url = f"http://{_HOST}:{port}"
    try:
        listener = socket.create_server((_HOST, port))
    except OSError as error:
        return _fail(f"cannot use port {port}: {error}", status=1)
    gallery_dir = _gallery_dir()
    worker = Worker(
        start_engine=_start_engine,
        gallery_dir=gallery_dir,
        idle_seconds=_ENGINE_IDLE_SECONDS,
        now=_now,
    )
    with listener, worker:
        page = build_app(worker, gallery_dir=gallery_dir, new_seed=_new_seed)
        print(f"mitate is running at {url}. Press Ctrl+C to stop.")
        # The listener already queues connections, so the browser cannot be
        # refused for arriving before the server.
        if browser:
            webbrowser.open(url)
        server = uvicorn.Server(uvicorn.Config(page, log_level="warning"))
        # uvicorn shuts down on Ctrl+C and then raises it again.
        with contextlib.suppress(KeyboardInterrupt):
            server.run([listener])
    return 0


@app.command
def fit(  # noqa: PLR0913 - one parameter per option
    person: Path,
    words: str = "",
    /,
    *,
    outfit: Path | None = None,
    outfit_cut: float = 0.0,
    where: str = "",
    expression: str = "",
    build: str = "",
    body: Path | None = None,
    body_cut: float = 0.0,
    only: Kind | None = None,
    framing: Framing = Framing.FULL,
    folder: str = "",
    versions: Annotated[
        int, Parameter(name=["--versions", "-n"], validator=validators.Number(gte=1))
    ] = 1,
    seed: int | None = None,
) -> int:
    """Make pictures of a person in an outfit and print where each is saved.

    Args:
        person: A photo of the person.
        words: The outfit in words, including shoes.
        outfit: A photo of the outfit, ideally a shop photo without a model.
        outfit_cut: The fraction to cut off the top of the outfit photo, to
            remove a face.
        where: The place of a new photo. Left out, it is the place in the
            person's photo.
        expression: The facial expression. Left out, the swap keeps the one in
            the person's photo and a new photo has a relaxed one.
        build: The body build, in words.
        body: A photo of the build to copy, used for new photos.
        body_cut: The fraction to cut off the top of the body photo, to remove
            a face.
        only: The one kind of picture to make: the person's photo with the
            clothes swapped, or a new photo. Left out, both are made.
        framing: How much of the person a new photo shows.
        folder: The folder of the gallery to save into, created if missing.
        versions: How many versions to make.
        seed: The seed in the name of an earlier picture, to make it again.
    """
    try:
        fitting = Fitting(
            person=parse_photo(person.read_bytes()),
            outfit_words=words,
            outfit_photo=_read_cut_photo(outfit, outfit_cut),
            setting=where,
            expression=expression,
            body_words=build,
            body_photo=_read_cut_photo(body, body_cut),
            kinds=frozenset(Kind) if only is None else frozenset({only}),
            framing=framing,
        )
        folder = clean_folder(folder)
    except ValidationError as error:
        return _fail(error.errors()[0]["msg"], status=2)
    except (OSError, PhotoError, GalleryError) as error:
        return _fail(error, status=2)
    first_seed = _new_seed() if seed is None else seed
    try:
        with _start_engine() as engine:
            for version_seed in range(first_seed, first_seed + versions):
                pictures = make_pictures(
                    fitting, render=engine.render, seed=version_seed, now=_now
                )
                for record, png in pictures:
                    saved = save_picture(_gallery_dir(), png, record, folder=folder)
                    print(saved.path)
    except comfyui.ComfyUIError as error:
        return _fail(error, status=1)
    except KeyboardInterrupt:
        return _INTERRUPTED
    return 0


def _fail(reason: object, *, status: int) -> int:
    print(f"mitate: {reason}", file=sys.stderr)
    return status


def _read_cut_photo(path: Path | None, top_cut: float) -> Photo | None:
    if path is None:
        return None
    return parse_photo(path.read_bytes(), top_cut=top_cut)


def _start_engine() -> comfyui.ComfyUI:
    log_path = platformdirs.user_state_path("mitate", appauthor=False) / "comfyui.log"
    return comfyui.start(_install_dir(), log_path)


def _install_dir() -> Path:
    return platformdirs.user_data_path("mitate", appauthor=False) / "comfyui"


def _gallery_dir() -> Path:
    return platformdirs.user_pictures_path() / "mitate"


def _new_seed() -> int:
    return random.randrange(_SEED_LIMIT)


def _now() -> datetime:
    return datetime.now().astimezone()
