"""Installs ComfyUI and the model files that mitate runs."""

import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

import httpx2

from mitate import models
from mitate.comfyui import python_path

_COMFYUI_REPOSITORY = "https://github.com/comfyanonymous/ComfyUI"
# The release the workflows were written against.
_COMFYUI_VERSION = "v0.50.0"
_PYTHON_VERSION = "3.12"
_TORCH_INDEX = "https://download.pytorch.org/whl/cu130"
_CHUNK_BYTES = 1024 * 1024
_REPORT_EVERY_PERCENT = 10


class InstallError(Exception):
    """Raised when ComfyUI or a model file cannot be installed."""


def run_command(command: Sequence[str]) -> None:
    """Runs `command`, which prints to the terminal, and waits for it.

    Raises:
        InstallError: The program is missing or reported a failure.
    """
    try:
        subprocess.run(command, check=True)
    except FileNotFoundError as error:
        raise InstallError(f"{command[0]} is not installed.") from error
    except subprocess.CalledProcessError as error:
        raise InstallError(f"{command[0]} failed; its output is above.") from error


def install_comfyui(
    install_dir: Path, *, run: Callable[[Sequence[str]], None] = run_command
) -> None:
    """Puts ComfyUI and its Python environment in `install_dir`, using git and uv.

    A ComfyUI and an environment that are already there are kept as they
    are, and only the packages the environment lacks are installed.

    Raises:
        InstallError: A step failed.
    """
    if not (install_dir / "main.py").is_file():
        run(
            [
                "git",
                "clone",
                "--depth=1",
                f"--branch={_COMFYUI_VERSION}",
                _COMFYUI_REPOSITORY,
                str(install_dir),
            ]
        )
    python = python_path(install_dir)
    if not python.is_file():
        run(["uv", "venv", f"--python={_PYTHON_VERSION}", str(install_dir / ".venv")])
    install = ["uv", "pip", "install", f"--python={python}"]
    # torch comes first, from the index that has its CUDA builds, so that the
    # requirements find it installed and take everything else from PyPI.
    run(
        [
            *install,
            f"--extra-index-url={_TORCH_INDEX}",
            "torch",
            "torchvision",
            "torchaudio",
        ]
    )
    run([*install, f"--requirement={install_dir / 'requirements.txt'}"])


def download_models(
    install_dir: Path, *, client: httpx2.Client, report: Callable[[str], None]
) -> None:
    """Downloads the model files that the ComfyUI in `install_dir` lacks.

    `report` is told of progress in sentences meant for the terminal. A
    download that was cut short continues from where it stopped.

    Raises:
        InstallError: A file could not be downloaded.
    """
    for model in models.ALL:
        path = install_dir / "models" / model.folder / model.name
        if path.is_file():
            report(f"{model.name} is already there.")
            continue
        report(f"Downloading {model.name}.")
        try:
            _download(client, model.url, path, report)
        except httpx2.HTTPError as error:
            raise InstallError(
                f"Could not download {model.url}: {error}. Run the setup again to "
                "continue."
            ) from error


def _download(
    client: httpx2.Client, url: str, path: Path, report: Callable[[str], None]
) -> None:
    # The file appears under its name only once it is complete.
    unfinished = path.with_name(f"{path.name}.part")
    path.parent.mkdir(parents=True, exist_ok=True)
    have = unfinished.stat().st_size if unfinished.is_file() else 0
    headers = {"Range": f"bytes={have}-"} if have else {}
    with client.stream("GET", url, headers=headers) as response:
        if response.status_code == httpx2.codes.RANGE_NOT_SATISFIABLE:
            # The unfinished file is not a beginning of this one.
            unfinished.unlink()
        response.raise_for_status()
        resumed = response.status_code == httpx2.codes.PARTIAL_CONTENT
        if not resumed:
            have = 0
        total = have + int(response.headers.get("Content-Length", 0))
        reported = _percent(have, total)
        with unfinished.open("ab" if resumed else "wb") as file:
            for chunk in response.iter_bytes(_CHUNK_BYTES):
                file.write(chunk)
                have += len(chunk)
                percent = _percent(have, total)
                if percent >= reported + _REPORT_EVERY_PERCENT:
                    reported = percent - percent % _REPORT_EVERY_PERCENT
                    report(f"  {reported}% of {total / 1e6:,.0f} MB")
    unfinished.replace(path)


def _percent(have: int, total: int) -> int:
    return 100 * have // total if total else 0
