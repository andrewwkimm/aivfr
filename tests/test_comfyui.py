"""Tests for rendering workflows on a ComfyUI server."""

import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx2
import pytest
from pytest_mock import MockerFixture

from mitate.comfyui import ComfyUI, ComfyUIError, start
from mitate.workflow import SAVE_NODE, Workflow

WORKFLOW = Workflow(
    graph={SAVE_NODE: {"class_type": "SaveImage", "inputs": {}}},
    images={"job/reference1.png": b"person"},
)
SUCCESS = {
    "status": {"status_str": "success", "completed": True, "messages": []},
    "outputs": {
        SAVE_NODE: {
            "images": [
                {"filename": "picture_00001_.png", "subfolder": "job", "type": "output"}
            ]
        }
    },
}
FAILURE = {
    "status": {
        "status_str": "error",
        "completed": False,
        "messages": [
            ["execution_start", {"prompt_id": "p1"}],
            ["execution_error", {"exception_message": "Allocation on device\n"}],
        ],
    },
    "outputs": {},
}


class FakeServer:
    """Answers as ComfyUI does: it queues one prompt and reports its history.

    The history is empty for `pending_polls` requests and then holds `result`.
    A successful result also leaves the picture in the output folder.
    """

    def __init__(
        self, install_dir: Path, result: dict[str, Any], *, pending_polls: int = 0
    ) -> None:
        """Makes a server whose engine folders are under `install_dir`."""
        self.install_dir = install_dir
        self.result = result
        self.pending_polls = pending_polls
        self.inputs_when_queued: dict[str, bytes] = {}
        self.interruptions = 0

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        """Answers one request."""
        if request.method == "POST" and request.url.path == "/prompt":
            input_dir = self.install_dir / "input"
            self.inputs_when_queued = {
                path.relative_to(input_dir).as_posix(): path.read_bytes()
                for path in input_dir.rglob("*.png")
            }
            if self.result is SUCCESS:
                output = self.install_dir / "output" / "job" / "picture_00001_.png"
                output.parent.mkdir(parents=True)
                output.write_bytes(b"rendered")
            return httpx2.Response(200, json={"prompt_id": "p1", "number": 1})
        if request.method == "POST" and request.url.path == "/interrupt":
            self.interruptions += 1
            return httpx2.Response(200)
        if request.url.path == "/history/p1":
            if self.pending_polls > 0:
                self.pending_polls -= 1
                return httpx2.Response(200, json={})
            return httpx2.Response(200, json={"p1": self.result})
        return httpx2.Response(404, text="not found")


@pytest.fixture
def running_process() -> Iterator[subprocess.Popen[bytes]]:
    """Yields a process that stays alive until the test ends."""
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    yield process
    process.kill()
    process.wait()


@pytest.fixture
def connect(
    tmp_path: Path, running_process: subprocess.Popen[bytes]
) -> Callable[[Callable[[httpx2.Request], httpx2.Response]], ComfyUI]:
    """Returns a function that connects a ComfyUI in tmp_path to a handler."""

    def connect_to(handler: Callable[[httpx2.Request], httpx2.Response]) -> ComfyUI:
        client = httpx2.Client(
            transport=httpx2.MockTransport(handler), base_url="http://comfyui"
        )
        return ComfyUI(running_process, client, tmp_path)

    return connect_to


def test_render_returns_the_saved_picture(
    tmp_path: Path, connect: Callable[..., ComfyUI], mocker: MockerFixture
) -> None:
    """A run that succeeds after one empty poll returns the picture it saved."""
    mocker.patch("mitate.comfyui.time.sleep")
    server = FakeServer(tmp_path, SUCCESS, pending_polls=1)

    picture = connect(server).render(WORKFLOW)

    assert picture == b"rendered"
    assert server.inputs_when_queued == {"job/reference1.png": b"person"}


def test_render_removes_its_files_from_the_engine_folders(
    tmp_path: Path, connect: Callable[..., ComfyUI]
) -> None:
    """After a run neither the input nor the output folder of the job remains."""
    connect(FakeServer(tmp_path, SUCCESS)).render(WORKFLOW)

    assert not (tmp_path / "input" / "job").exists()
    assert not (tmp_path / "output" / "job").exists()


def test_render_reports_why_a_run_failed(
    tmp_path: Path, connect: Callable[..., ComfyUI]
) -> None:
    """A run that ends in an error raises with the engine's reason."""
    comfyui = connect(FakeServer(tmp_path, FAILURE))

    with pytest.raises(ComfyUIError, match="failed: Allocation on device$"):
        comfyui.render(WORKFLOW)

    assert not (tmp_path / "input" / "job").exists()


def test_render_reports_a_run_that_was_interrupted(
    tmp_path: Path, connect: Callable[..., ComfyUI]
) -> None:
    """A run that ComfyUI records as interrupted raises and says it was stopped."""
    interrupted = {
        "status": {
            "status_str": "error",
            "completed": False,
            "messages": [["execution_interrupted", {"prompt_id": "p1"}]],
        },
        "outputs": {},
    }
    comfyui = connect(FakeServer(tmp_path, interrupted))

    with pytest.raises(ComfyUIError, match="was stopped"):
        comfyui.render(WORKFLOW)


def test_interrupt_asks_the_server_to_stop_its_run(
    tmp_path: Path, connect: Callable[..., ComfyUI]
) -> None:
    """Interrupting sends the server one request to stop."""
    server = FakeServer(tmp_path, SUCCESS)

    connect(server).interrupt()

    assert server.interruptions == 1


def test_render_reports_a_refused_workflow(connect: Callable[..., ComfyUI]) -> None:
    """A workflow the server answers with status 400 raises with its reply."""
    comfyui = connect(lambda _: httpx2.Response(400, text="invalid prompt"))

    with pytest.raises(ComfyUIError, match="refused the request: invalid prompt"):
        comfyui.render(WORKFLOW)


def test_render_reports_a_server_that_does_not_answer(
    connect: Callable[..., ComfyUI],
) -> None:
    """A refused connection raises ComfyUIError."""

    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=request)

    with pytest.raises(ComfyUIError, match="not responding"):
        connect(refuse).render(WORKFLOW)


def test_render_reports_a_result_it_cannot_read(
    tmp_path: Path, connect: Callable[..., ComfyUI]
) -> None:
    """A history entry without a status raises ComfyUIError."""
    comfyui = connect(FakeServer(tmp_path, {"outputs": {}}))

    with pytest.raises(ComfyUIError, match="unknown result"):
        comfyui.render(WORKFLOW)


def test_render_stops_waiting_when_the_server_process_has_ended(
    tmp_path: Path,
    connect: Callable[..., ComfyUI],
    running_process: subprocess.Popen[bytes],
) -> None:
    """A run whose server process has died raises instead of polling on."""
    comfyui = connect(FakeServer(tmp_path, SUCCESS, pending_polls=1000))
    running_process.kill()
    running_process.wait()

    with pytest.raises(ComfyUIError, match="stopped"):
        comfyui.render(WORKFLOW)


def test_close_can_be_repeated(connect: Callable[..., ComfyUI]) -> None:
    """Closing a closed server does nothing."""
    comfyui = connect(lambda _: httpx2.Response(200, json={}))

    comfyui.close()
    comfyui.close()


def test_start_reports_a_missing_installation(tmp_path: Path) -> None:
    """Starting from a folder without ComfyUI raises and names the folder."""
    with pytest.raises(ComfyUIError, match="not installed in"):
        start(tmp_path / "comfyui", tmp_path / "comfyui.log")
