"""Tests for the mitate command line."""

import socket
from collections.abc import Callable
from pathlib import Path

import pytest
from pytest_mock import MockerFixture

from mitate.cli import main
from mitate.gallery import list_pictures
from mitate.install import InstallError
from tests.conftest import FakeEngine


@pytest.fixture
def gallery_dir(tmp_path: Path, mocker: MockerFixture) -> Path:
    """Points the user's pictures folder at a temporary one; returns the gallery."""
    root = tmp_path / "Pictures"
    mocker.patch("mitate.cli.platformdirs.user_pictures_path", return_value=root)
    return root / "mitate"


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


def test_fit_saves_both_pictures_and_prints_their_paths(
    person_path: Path,
    gallery_dir: Path,
    engine: FakeEngine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A photo and outfit words save a swap and a new photo in the gallery."""
    status = main(["fit", str(person_path), "a red dress", "--seed", "5"])

    printed = [Path(line) for line in capsys.readouterr().out.splitlines()]
    assert status == 0
    assert [path.name.split("_", 2)[2] for path in printed] == [
        "swap_5.png",
        "new_5.png",
    ]
    assert sorted(printed) == sorted(
        picture.path for picture in list_pictures(gallery_dir)
    )
    assert engine.is_closed


def test_fit_makes_each_version_with_the_next_seed(
    person_path: Path,
    gallery_dir: Path,
    engine: FakeEngine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Two versions of the new photo from seed 5 use seeds 5 and 6."""
    status = main(
        [
            "fit",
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


def test_fit_passes_the_outfit_and_body_photos_to_the_engine(
    person_path: Path, gallery_dir: Path, engine: FakeEngine
) -> None:
    """With an outfit and a body photo, the new photo is made from three."""
    status = main(
        [
            "fit",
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


def test_fit_records_the_expression_and_saves_into_the_folder(
    person_path: Path, gallery_dir: Path, engine: FakeEngine
) -> None:
    """An expression and a folder end up in the record and the picture's place."""
    status = main(
        [
            "fit",
            str(person_path),
            "a red dress",
            "--only",
            "swap",
            "--expression",
            "a big smile",
            "--folder",
            "autumn",
        ]
    )

    (picture,) = list_pictures(gallery_dir)
    assert status == 0
    assert picture.path.parent == gallery_dir / "autumn"
    assert picture.record.expression == "a big smile"


def test_fit_into_an_unusable_folder_explains_and_makes_nothing(
    person_path: Path,
    gallery_dir: Path,
    engine: FakeEngine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A folder name with a separator exits with status 2 before any work."""
    status = main(["fit", str(person_path), "a red dress", "--folder", "a/b"])

    assert status == 2
    assert "cannot be a folder name" in capsys.readouterr().err
    assert engine.workflows == []


def test_fit_without_an_outfit_explains_and_makes_nothing(
    person_path: Path,
    gallery_dir: Path,
    engine: FakeEngine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A photo with no outfit exits with status 2 and says what to add."""
    status = main(["fit", str(person_path)])

    assert status == 2
    assert "mitate: Add an outfit" in capsys.readouterr().err
    assert engine.workflows == []


def test_fit_with_a_missing_photo_explains(
    tmp_path: Path,
    gallery_dir: Path,
    engine: FakeEngine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A path to no file exits with status 2 and names the path."""
    status = main(["fit", str(tmp_path / "missing.jpg"), "a red dress"])

    assert status == 2
    assert "missing.jpg" in capsys.readouterr().err


def test_fit_reports_an_engine_failure(
    person_path: Path,
    gallery_dir: Path,
    engine: FakeEngine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An engine failure exits with status 1 and prints the reason."""
    engine.failure = "The image engine failed: out of memory"

    status = main(["fit", str(person_path), "a red dress"])

    assert status == 1
    assert "out of memory" in capsys.readouterr().err


def test_fit_stopped_with_ctrl_c_closes_the_engine_quietly(
    person_path: Path, gallery_dir: Path, engine: FakeEngine, mocker: MockerFixture
) -> None:
    """Ctrl+C during a picture exits with the shell's status for it."""
    mocker.patch.object(engine, "render", side_effect=KeyboardInterrupt)

    status = main(["fit", str(person_path), "a red dress"])

    assert status == 130
    assert engine.is_closed


def test_fit_rejects_a_version_count_below_one(
    person_path: Path, engine: FakeEngine
) -> None:
    """Asking for zero versions is a usage error and makes nothing."""
    with pytest.raises(SystemExit, match="^2$"):
        main(["fit", str(person_path), "a red dress", "-n", "0"])

    assert engine.workflows == []


def test_web_reports_a_port_that_is_taken(
    gallery_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Starting the app on a port another socket holds exits with status 1."""
    with socket.create_server(("127.0.0.1", 0)) as holder:
        port = holder.getsockname()[1]

        status = main(["web", "--port", str(port), "--no-browser"])

    assert status == 1
    assert f"cannot use port {port}" in capsys.readouterr().err


def test_setup_installs_comfyui_and_then_the_models(
    tmp_path: Path, mocker: MockerFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    """Setting up installs ComfyUI and the models under the user's data folder."""
    mocker.patch("mitate.cli.platformdirs.user_data_path", return_value=tmp_path)
    install = mocker.patch("mitate.cli.install_comfyui")
    download = mocker.patch("mitate.cli.download_models")

    status = main(["setup"])

    assert status == 0
    install.assert_called_once_with(tmp_path / "comfyui")
    assert download.call_args.args == (tmp_path / "comfyui",)
    assert "mitate web" in capsys.readouterr().out


def test_setup_reports_a_step_that_failed(
    tmp_path: Path, mocker: MockerFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    """A failed installation exits with status 1 and prints the reason."""
    mocker.patch("mitate.cli.platformdirs.user_data_path", return_value=tmp_path)
    mocker.patch(
        "mitate.cli.install_comfyui", side_effect=InstallError("git is not installed.")
    )

    status = main(["setup"])

    assert status == 1
    assert "mitate: git is not installed." in capsys.readouterr().err
