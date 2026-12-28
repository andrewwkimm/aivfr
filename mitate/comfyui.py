"""Runs a local ComfyUI server and renders workflows on it."""

import contextlib
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Self

import httpx2
from pydantic import BaseModel, ValidationError

from mitate.workflow import SAVE_NODE, Workflow

_HOST = "127.0.0.1"
_POLL_SECONDS = 1.0
_REQUEST_TIMEOUT_SECONDS = 30.0
# Loading torch and scanning the node set takes about fifteen seconds on a
# warm disk and far longer on a cold one.
_STARTUP_TIMEOUT_SECONDS = 300.0


class ComfyUIError(Exception):
    """Raised when ComfyUI cannot start or cannot finish a workflow."""


class _Queued(BaseModel):
    prompt_id: str


class _SavedImage(BaseModel):
    filename: str
    subfolder: str


class _Output(BaseModel):
    images: list[_SavedImage]


class _Status(BaseModel):
    status_str: str
    # Each message is an event name and its details, whose fields vary by event.
    messages: list[tuple[str, dict[str, Any]]]


class _History(BaseModel):
    status: _Status
    outputs: dict[str, _Output]


class ComfyUI:
    """A ComfyUI server process owned by the caller, who closes it."""

    def __init__(
        self,
        process: subprocess.Popen[bytes],
        client: httpx2.Client,
        install_dir: Path,
    ) -> None:
        """Wraps a started server; use `start` to launch one."""
        self._process = process
        self._client = client
        self._install_dir = install_dir

    def __enter__(self) -> Self:
        """Returns the server so a `with` block closes it."""
        return self

    def __exit__(self, *_: object) -> None:
        """Stops the server."""
        self.close()

    def render(self, workflow: Workflow) -> bytes:
        """Runs `workflow` and returns the PNG it saves.

        The workflow's input files and its saved picture are removed from the
        ComfyUI folders afterwards, whether or not the run succeeds.

        Raises:
            ComfyUIError: ComfyUI rejected the workflow, failed while running
                it, or stopped.
        """
        input_dir = self._install_dir / "input"
        output_dir = self._install_dir / "output"
        folders = {Path(name).parts[0] for name in workflow.images}
        try:
            for name, png in workflow.images.items():
                path = input_dir / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(png)
            history = self._wait_for(self._queue(workflow))
            saved = history.outputs[SAVE_NODE].images[0]
            return (output_dir / saved.subfolder / saved.filename).read_bytes()
        finally:
            for folder in folders:
                for parent in (input_dir, output_dir):
                    # A failed run never creates its output folder.
                    with contextlib.suppress(FileNotFoundError):
                        shutil.rmtree(parent / folder)

    def interrupt(self) -> None:
        """Stops the workflow being rendered, whose render then fails.

        With no workflow running this does nothing.
        """
        self._request("POST", "/interrupt")

    def close(self) -> None:
        """Stops the server and releases its connection; safe to repeat.

        A render in progress on another thread fails with ComfyUIError.
        """
        self._process.terminate()
        self._process.wait()
        self._client.close()

    def _queue(self, workflow: Workflow) -> str:
        response = self._request("POST", "/prompt", {"prompt": workflow.graph})
        try:
            return _Queued.model_validate_json(response.content).prompt_id
        except ValidationError as error:
            raise ComfyUIError("The image engine returned an unknown reply.") from error

    def _wait_for(self, prompt_id: str) -> _History:
        while True:
            if self._process.poll() is not None:
                raise ComfyUIError("The image engine stopped while making a picture.")
            # The reply is an object that stays empty until the run ends.
            entries = self._request("GET", f"/history/{prompt_id}").json()
            if entries:
                break
            time.sleep(_POLL_SECONDS)
        try:
            history = _History.model_validate(entries[prompt_id])
        except (ValidationError, KeyError, TypeError) as error:
            raise ComfyUIError(
                "The image engine returned an unknown result."
            ) from error
        if history.status.status_str != "success":
            raise ComfyUIError(_failure_message(history.status))
        return history

    def _request(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> httpx2.Response:
        try:
            response = self._client.request(method, path, json=payload)
            response.raise_for_status()
        except httpx2.HTTPStatusError as error:
            raise ComfyUIError(
                f"The image engine refused the request: {error.response.text[:500]}"
            ) from error
        # httpx2 raises RuntimeError when another thread has closed the client.
        except (httpx2.TransportError, RuntimeError) as error:
            raise ComfyUIError("The image engine is not responding.") from error
        return response


def start(install_dir: Path, log_path: Path) -> ComfyUI:
    """Starts the ComfyUI installed in `install_dir` and waits until it answers.

    Raises:
        ComfyUIError: ComfyUI is not installed there or did not come up.
    """
    python = python_path(install_dir)
    if not (install_dir / "main.py").is_file() or not python.is_file():
        raise ComfyUIError(
            f"ComfyUI is not installed in {install_dir}. Run: mitate setup"
        )
    port = _free_port()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            [str(python), "main.py", "--listen", _HOST, "--port", str(port)],
            cwd=install_dir,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    client = httpx2.Client(
        base_url=f"http://{_HOST}:{port}", timeout=_REQUEST_TIMEOUT_SECONDS
    )
    comfyui = ComfyUI(process, client, install_dir)
    deadline = time.monotonic() + _STARTUP_TIMEOUT_SECONDS
    try:
        while time.monotonic() < deadline and process.poll() is None:
            with contextlib.suppress(httpx2.TransportError):
                if client.get("/system_stats").is_success:
                    return comfyui
            time.sleep(_POLL_SECONDS)
    # Ctrl+C during the wait must not leave the server running.
    except BaseException:
        comfyui.close()
        raise
    comfyui.close()
    raise ComfyUIError(f"The image engine did not start. Details are in {log_path}.")


def python_path(install_dir: Path) -> Path:
    """Returns where the Python of the ComfyUI in `install_dir` is."""
    if sys.platform == "win32":
        return install_dir / ".venv" / "Scripts" / "python.exe"
    return install_dir / ".venv" / "bin" / "python"


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind((_HOST, 0))
        return probe.getsockname()[1]


def _failure_message(status: _Status) -> str:
    for name, details in status.messages:
        if name == "execution_interrupted":
            return "The picture was stopped before it was finished."
        if name == "execution_error":
            reason = str(details.get("exception_message", "")).strip()
            return f"The image engine failed: {reason or 'no reason given'}"
    return "The image engine failed without giving a reason."
