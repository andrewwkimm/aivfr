"""Tests for installing ComfyUI and downloading the model files."""

from collections.abc import Callable, Sequence
from pathlib import Path

import httpx2
import pytest

from mitate import models
from mitate.comfyui import python_path
from mitate.install import InstallError, download_models, install_comfyui

SMALLEST = models.FACE_DETECTION


def serve(handler: Callable[[httpx2.Request], httpx2.Response]) -> httpx2.Client:
    """Returns a client whose requests are answered by `handler`."""
    return httpx2.Client(transport=httpx2.MockTransport(handler))


def put_models(install_dir: Path, *, missing: models.ModelFile) -> Path:
    """Puts every model file but `missing` in place and returns its path."""
    for model in models.ALL:
        path = install_dir / "models" / model.folder / model.name
        path.parent.mkdir(parents=True, exist_ok=True)
        if model != missing:
            path.write_bytes(b"weights")
    return install_dir / "models" / missing.folder / missing.name


def test_install_comfyui_clones_then_installs_torch_before_the_requirements(
    tmp_path: Path,
) -> None:
    """A fresh folder is cloned into, given an environment, torch, and the rest."""
    commands: list[Sequence[str]] = []

    install_comfyui(tmp_path / "comfyui", run=commands.append)

    clone, venv, torch, requirements = commands
    assert clone[:2] == ["git", "clone"]
    assert clone[-1] == str(tmp_path / "comfyui")
    assert venv[:2] == ["uv", "venv"]
    assert "torch" in torch
    assert "torch" not in requirements
    assert any(part.endswith("requirements.txt") for part in requirements)


def test_install_comfyui_keeps_a_comfyui_and_an_environment_already_there(
    tmp_path: Path,
) -> None:
    """With ComfyUI and its Python in place, only packages are installed."""
    (tmp_path / "main.py").write_text("")
    python = python_path(tmp_path)
    python.parent.mkdir(parents=True)
    python.write_text("")
    commands: list[Sequence[str]] = []

    install_comfyui(tmp_path, run=commands.append)

    assert [command[:3] for command in commands] == [["uv", "pip", "install"]] * 2


def test_download_models_fetches_only_the_missing_file(tmp_path: Path) -> None:
    """With one model missing, one request is made and its body becomes the file."""
    path = put_models(tmp_path, missing=SMALLEST)
    requests: list[httpx2.Request] = []
    reports: list[str] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(200, content=b"face weights")

    download_models(tmp_path, client=serve(answer), report=reports.append)

    assert [str(request.url) for request in requests] == [SMALLEST.url]
    assert path.read_bytes() == b"face weights"
    assert not path.with_name(f"{path.name}.part").exists()
    assert f"Downloading {SMALLEST.name}." in reports


def test_download_models_continues_a_download_that_was_cut_short(
    tmp_path: Path,
) -> None:
    """An unfinished file is extended from its length, not fetched from the start."""
    path = put_models(tmp_path, missing=SMALLEST)
    path.with_name(f"{path.name}.part").write_bytes(b"face ")

    def answer(request: httpx2.Request) -> httpx2.Response:
        assert request.headers["Range"] == "bytes=5-"
        return httpx2.Response(206, content=b"weights")

    download_models(tmp_path, client=serve(answer), report=lambda _: None)

    assert path.read_bytes() == b"face weights"


def test_download_models_starts_over_when_the_server_ignores_the_range(
    tmp_path: Path,
) -> None:
    """A whole file sent in reply to a range request replaces the unfinished one."""
    path = put_models(tmp_path, missing=SMALLEST)
    path.with_name(f"{path.name}.part").write_bytes(b"stale")

    download_models(
        tmp_path,
        client=serve(lambda _: httpx2.Response(200, content=b"face weights")),
        report=lambda _: None,
    )

    assert path.read_bytes() == b"face weights"


def test_download_models_reports_a_file_it_cannot_fetch(tmp_path: Path) -> None:
    """A refused download raises with the address, and leaves no model file."""
    path = put_models(tmp_path, missing=SMALLEST)

    with pytest.raises(InstallError, match=SMALLEST.name):
        download_models(
            tmp_path,
            client=serve(lambda _: httpx2.Response(503)),
            report=lambda _: None,
        )

    assert not path.exists()


def test_download_models_reports_progress_through_a_large_file(
    tmp_path: Path,
) -> None:
    """A file of three megabyte-sized chunks reports as each tenth is passed."""
    put_models(tmp_path, missing=SMALLEST)
    reports: list[str] = []
    body = bytes(3 * 1024 * 1024)

    download_models(
        tmp_path,
        client=serve(lambda _: httpx2.Response(200, content=body)),
        report=reports.append,
    )

    assert [line.split("%")[0].strip() for line in reports if "%" in line] == [
        "30",
        "60",
        "100",
    ]
