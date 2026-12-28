"""Parses the mitate command line and runs the chosen command."""

import argparse
import contextlib
import logging
import random
import socket
import sys
import webbrowser
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

import platformdirs
import uvicorn

from mitate import comfyui
from mitate.edits import Framing, Kind, TryOn
from mitate.photo import Photo, parse_photo
from mitate.tryon import try_on
from mitate.web.app import build_app
from mitate.web.jobs import Worker

_HOST = "127.0.0.1"
_DEFAULT_PORT = 8765
# The models hold nearly all the memory of a 12 GB graphics card while the
# engine runs.
_ENGINE_IDLE_SECONDS = 600.0
_SEED_LIMIT = 2**32

_EXAMPLES = """\
examples:
  mitate web
  mitate tryon me.jpg "white linen shirt, tan shorts, flat brown sandals"
  mitate tryon me.jpg "black heels" --outfit dress.jpg --where "a rooftop bar"
  mitate tryon me.jpg "red knit dress, black flats" --only new --framing waist -n 3
"""


def main(argv: Sequence[str] | None = None) -> int:
    """Runs the command in `argv`, by default the process's, and returns its status."""
    args = _parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    install_dir = platformdirs.user_data_path("mitate", appauthor=False) / "comfyui"
    log_path = platformdirs.user_state_path("mitate", appauthor=False) / "comfyui.log"
    pictures_dir = platformdirs.user_pictures_path() / "mitate"
    if args.command == "web":
        return _serve(args, install_dir, log_path, pictures_dir)
    return _try_on(args, install_dir, log_path, pictures_dir)


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="mitate",
        description="A local AI virtual fitting room.",
        epilog=_EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True)

    web = commands.add_parser("web", help="open the web app")
    web.add_argument("--port", type=int, default=_DEFAULT_PORT)
    web.add_argument(
        "--no-browser",
        dest="browser",
        action="store_false",
        help="start the app without opening a browser",
    )

    tryon = commands.add_parser("tryon", help="make pictures from the command line")
    tryon.add_argument("person", type=Path, help="a photo of the person")
    tryon.add_argument(
        "words", nargs="?", default="", help="the outfit in words, including shoes"
    )
    tryon.add_argument(
        "--outfit",
        type=Path,
        metavar="PHOTO",
        help="a photo of the outfit, ideally a flat shop photo without a model",
    )
    tryon.add_argument(
        "--outfit-cut",
        type=float,
        default=0.0,
        metavar="FRACTION",
        help="cut this fraction off the top of the outfit photo, to remove a face",
    )
    tryon.add_argument(
        "--where",
        default="",
        metavar="SETTING",
        help="the place of a new photo (default: the place in the person's photo)",
    )
    tryon.add_argument("--build", default="", help="the body build, in words")
    tryon.add_argument(
        "--body",
        type=Path,
        metavar="PHOTO",
        help="a photo of the build to copy, without a head; used for new photos",
    )
    tryon.add_argument(
        "--body-cut",
        type=float,
        default=0.0,
        metavar="FRACTION",
        help="cut this fraction off the top of the body photo, to remove a face",
    )
    tryon.add_argument(
        "--only",
        type=Kind,
        choices=list(Kind),
        help="make one kind of picture: the person's photo with the clothes "
        "swapped, or a new photo (default: both)",
    )
    tryon.add_argument(
        "--framing",
        type=Framing,
        choices=list(Framing),
        default=Framing.FULL,
        help="how much of the person a new photo shows (default: full)",
    )
    tryon.add_argument(
        "-n", type=int, default=1, dest="versions", help="how many versions to make"
    )
    tryon.add_argument("--seed", type=int, help="repeat an earlier version")
    args = parser.parse_args(argv)
    if args.command == "tryon" and args.versions < 1:
        parser.error("-n must be at least 1")
    return args


def _serve(
    args: argparse.Namespace, install_dir: Path, log_path: Path, pictures_dir: Path
) -> int:
    url = f"http://{_HOST}:{args.port}"
    try:
        listener = socket.create_server((_HOST, args.port))
    except OSError as error:
        print(f"mitate: cannot use port {args.port}: {error}", file=sys.stderr)
        return 1
    worker = Worker(
        start_engine=lambda: comfyui.start(install_dir, log_path),
        pictures_dir=pictures_dir,
        idle_seconds=_ENGINE_IDLE_SECONDS,
        now=_now,
    )
    with listener, worker:
        app = build_app(worker, pictures_dir=pictures_dir, new_seed=_new_seed)
        print(f"mitate is running at {url}. Press Ctrl+C to stop.")
        # The listener already queues connections, so the browser cannot be
        # refused for arriving before the server.
        if args.browser:
            webbrowser.open(url)
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        # uvicorn shuts down on Ctrl+C and then raises it again.
        with contextlib.suppress(KeyboardInterrupt):
            server.run([listener])
    return 0


def _try_on(
    args: argparse.Namespace, install_dir: Path, log_path: Path, pictures_dir: Path
) -> int:
    try:
        tryon = TryOn(
            person=parse_photo(args.person.read_bytes()),
            outfit_words=args.words,
            outfit_photo=_read_cut_photo(args.outfit, args.outfit_cut),
            setting=args.where,
            body_words=args.build,
            body_photo=_read_cut_photo(args.body, args.body_cut),
            kinds=frozenset(Kind) if args.only is None else frozenset({args.only}),
            framing=args.framing,
        )
    except (OSError, ValueError) as error:
        print(f"mitate: {error}", file=sys.stderr)
        return 2
    first_seed = _new_seed() if args.seed is None else args.seed
    try:
        with comfyui.start(install_dir, log_path) as engine:
            for seed in range(first_seed, first_seed + args.versions):
                pictures = try_on(
                    tryon,
                    render=engine.render,
                    pictures_dir=pictures_dir,
                    seed=seed,
                    now=_now,
                )
                for picture in pictures:
                    print(picture.path)
    except comfyui.ComfyUIError as error:
        print(f"mitate: {error}", file=sys.stderr)
        return 1
    return 0


def _read_cut_photo(path: Path | None, top_cut: float) -> Photo | None:
    if path is None:
        return None
    return parse_photo(path.read_bytes(), top_cut=top_cut)


def _new_seed() -> int:
    return random.randrange(_SEED_LIMIT)


def _now() -> datetime:
    return datetime.now().astimezone()
