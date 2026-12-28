"""Tests for the mitate command line."""

import socket
from collections.abc import Callable
from pathlib import Path

import pytest
from pytest_mock import MockerFixture

from mitate.cli import main
from tests.conftest import FakeEngine


@pytest.fixture
def pictures_root(tmp_path: Path, mocker: MockerFixture) -> Path:
    """Points the user's pictures folder at a temporary one and returns it."""
    root = tmp_path / "Pictures"
    mocker.patch("mitate.cli.platformdirs.user_pictures_path", return_value=root)
    return root


@pytest.fixture
def engine(
    encode_picture: Callable[..., bytes],
    encode_mask: Callable[..., bytes],
    mocker: MockerFixture,
) -> FakeEngine:
    """Replaces the ComfyUI server the command would start; it finds no faces."""
    engine = FakeEngine(encode_picture(32, 48), face_mask=encode_mask(60, 80))
    mocker.patch("mitate.cli.comfyui.start", return_value=engine)
    return engine


@pytest.fixture
def person_path(tmp_path: Path, encode_picture: Callable[..., bytes]) -> Path:
    """Returns the path of a readable photo."""
    path = tmp_path / "me.png"
    path.write_bytes(encode_picture())
    return path


def test_tryon_saves_both_pictures_and_prints_their_paths(
    person_path: Path,
    pictures_root: Path,
    engine: FakeEngine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A photo and outfit words save a swap and a new photo under Pictures."""
    status = main(["tryon", str(person_path), "a red dress", "--seed", "5"])

    printed = [Path(line) for line in capsys.readouterr().out.splitlines()]
    assert status == 0
    assert [path.name.split("_", 2)[2] for path in printed] == [
        "swap_5.png",
        "new_5.png",
    ]
    assert all(path.parent == pictures_root / "mitate" for path in printed)
    assert all(path.read_bytes() == engine.picture for path in printed)
    assert engine.is_closed


def test_tryon_makes_each_version_with_the_next_seed(
    person_path: Path,
    pictures_root: Path,
    engine: FakeEngine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Two versions of the new photo from seed 5 use seeds 5 and 6."""
    status = main(
        [
            "tryon",
            str(person_path),
            "a red dress",
            "--only",
            "new",
            "-n",
            "2",
            "--seed",
            "5",
            "--framing",
            "waist",
            "--where",
            "a cafe",
        ]
    )

    names = [Path(line).name for line in capsys.readouterr().out.splitlines()]
    assert status == 0
    assert [name.split("_", 2)[2] for name in names] == ["new_5.png", "new_6.png"]


def test_tryon_passes_the_outfit_and_body_photos_to_the_engine(
    person_path: Path, pictures_root: Path, engine: FakeEngine
) -> None:
    """With an outfit and a body photo, the new photo is made from three."""
    status = main(
        [
            "tryon",
            str(person_path),
            "--outfit",
            str(person_path),
            "--body",
            str(person_path),
            "--only",
            "new",
            "--seed",
            "5",
        ]
    )

    assert status == 0
    assert len(engine.workflows[0].images) == 3


def test_tryon_without_an_outfit_explains_and_makes_nothing(
    person_path: Path,
    pictures_root: Path,
    engine: FakeEngine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A photo with no outfit exits with status 2 and says what to add."""
    status = main(["tryon", str(person_path)])

    assert status == 2
    assert "Add an outfit" in capsys.readouterr().err
    assert engine.workflows == []


def test_tryon_with_a_missing_photo_explains(
    tmp_path: Path,
    pictures_root: Path,
    engine: FakeEngine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A path to no file exits with status 2 and names the path."""
    status = main(["tryon", str(tmp_path / "missing.jpg"), "a red dress"])

    assert status == 2
    assert "missing.jpg" in capsys.readouterr().err


def test_tryon_reports_an_engine_failure(
    person_path: Path,
    pictures_root: Path,
    engine: FakeEngine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An engine failure exits with status 1 and prints the reason."""
    engine.failure = "The image engine failed: out of memory"

    status = main(["tryon", str(person_path), "a red dress"])

    assert status == 1
    assert "out of memory" in capsys.readouterr().err


def test_tryon_rejects_a_version_count_below_one(
    person_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Asking for zero versions is a usage error that names the option."""
    with pytest.raises(SystemExit, match="^2$"):
        main(["tryon", str(person_path), "a red dress", "-n", "0"])

    assert "-n must be at least 1" in capsys.readouterr().err


def test_web_reports_a_port_that_is_taken(
    pictures_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Starting the app on a port another socket holds exits with status 1."""
    with socket.create_server(("127.0.0.1", 0)) as holder:
        port = holder.getsockname()[1]

        status = main(["web", "--port", str(port), "--no-browser"])

    assert status == 1
    assert f"cannot use port {port}" in capsys.readouterr().err
