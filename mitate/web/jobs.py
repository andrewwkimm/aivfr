"""Runs fittings one at a time on a background thread and tracks their progress."""

import logging
import queue
import threading
import uuid
from collections.abc import Callable
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Protocol, Self

from pydantic import BaseModel

from mitate.comfyui import ComfyUIError
from mitate.edits import Fitting, Kind
from mitate.gallery import Picture, save_picture
from mitate.studio import make_pictures
from mitate.workflow import Workflow

_log = logging.getLogger(__name__)


class Status(StrEnum):
    """How far a job has come."""

    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


_ENDED = frozenset({Status.DONE, Status.FAILED, Status.CANCELLED})


class Job(BaseModel, frozen=True):
    """A submitted fitting: the pictures it makes, in order, and those finished."""

    id: str
    kinds: tuple[Kind, ...]
    status: Status = Status.QUEUED
    pictures: tuple[Picture, ...] = ()
    error: str = ""


class Engine(Protocol):
    """A running image engine that the worker starts, uses and closes."""

    def render(self, workflow: Workflow) -> bytes:
        """Returns the PNG `workflow` makes, or raises ComfyUIError."""
        ...

    def interrupt(self) -> None:
        """Makes a render in progress on another thread fail with ComfyUIError."""
        ...

    def close(self) -> None:
        """Stops the engine, failing a render in progress on another thread."""
        ...


class _Request(BaseModel, frozen=True):
    job_id: str
    fitting: Fitting
    folder: str
    seed: int


class _CancelledError(Exception):
    """Raised inside the worker to leave a job that was cancelled."""


class Worker:
    """A thread that makes the pictures of submitted fittings, oldest job first.

    The engine starts with the first job and is closed after `idle_seconds`
    without one, which returns the memory its models hold.
    """

    def __init__(
        self,
        *,
        start_engine: Callable[[], Engine],
        gallery_dir: Path,
        idle_seconds: float,
        now: Callable[[], datetime],
    ) -> None:
        """Prepares a worker; entering it as a context starts the thread."""
        self._start_engine = start_engine
        self._gallery_dir = gallery_dir
        self._idle_seconds = idle_seconds
        self._now = now
        # None wakes the thread so that it can stop.
        self._requests: queue.Queue[_Request | None] = queue.Queue()
        self._thread = threading.Thread(target=self._run, name="mitate-worker")
        # The worker thread and its callers' threads share the fields below.
        # The engine has its own lock because starting it takes a long time,
        # during which callers still read jobs.
        self._jobs_lock = threading.Lock()
        self._job_by_id: dict[str, Job] = {}
        # The job whose picture is being rendered, and the engine rendering it.
        self._rendering: tuple[str, Engine] | None = None
        self._engine_lock = threading.Lock()
        self._engine: Engine | None = None
        self._closed = False

    def __enter__(self) -> Self:
        """Starts the thread."""
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        """Stops the thread and the engine."""
        self.close()

    def submit(self, fitting: Fitting, *, folder: str, seed: int) -> Job:
        """Queues a fitting, whose pictures go into `folder`, and returns its job."""
        kinds = tuple(kind for kind in Kind if kind in fitting.kinds)
        job = Job(id=uuid.uuid4().hex, kinds=kinds)
        with self._jobs_lock:
            self._job_by_id[job.id] = job
        self._requests.put(
            _Request(job_id=job.id, fitting=fitting, folder=folder, seed=seed)
        )
        return job

    def find_job(self, job_id: str) -> Job | None:
        """Returns the job's current state, or None for an unknown id."""
        with self._jobs_lock:
            return self._job_by_id.get(job_id)

    def cancel(self, job_id: str) -> Job | None:
        """Stops a job and returns its state, or None for an unknown id.

        Pictures the job has finished are kept. A job that has ended is
        returned as it is.
        """
        with self._jobs_lock:
            job = self._job_by_id.get(job_id)
            if job is None or job.status in _ENDED:
                return job
            job = job.model_copy(update={"status": Status.CANCELLED})
            self._job_by_id[job_id] = job
            # Under the lock the worker cannot move on to another job's
            # picture, which the interruption would then stop instead.
            if self._rendering is not None and self._rendering[0] == job_id:
                self._interrupt(self._rendering[1])
        return job

    def close(self) -> None:
        """Stops the engine and the thread; a picture in progress is lost."""
        try:
            with self._engine_lock:
                self._closed = True
                self._close_engine()
        finally:
            # An interrupted close must still let the thread end.
            self._requests.put(None)
            self._thread.join()

    def _run(self) -> None:
        while True:
            try:
                request = self._requests.get(timeout=self._idle_seconds)
            except queue.Empty:
                with self._engine_lock:
                    self._close_engine()
                continue
            if request is None:
                return
            self._work(request)

    def _work(self, request: _Request) -> None:
        try:
            self._start(request.job_id)
            engine = self._open_engine()
            if engine is None:
                return

            def render(workflow: Workflow) -> bytes:
                self._set_rendering(request.job_id, engine)
                try:
                    png = engine.render(workflow)
                finally:
                    with self._jobs_lock:
                        self._rendering = None
                # An interruption that came before the engine began is lost.
                if self._is_cancelled(request.job_id):
                    raise _CancelledError
                return png

            pictures = make_pictures(
                request.fitting, render=render, seed=request.seed, now=self._now
            )
            for record, png in pictures:
                picture = save_picture(
                    self._gallery_dir, png, record, folder=request.folder
                )
                self._add_picture(request.job_id, picture)
        except _CancelledError:
            pass
        except ComfyUIError as error:
            if self._is_cancelled(request.job_id):
                return
            # The engine may have died, so the next job starts a fresh one.
            with self._engine_lock:
                self._close_engine()
            self._end(request.job_id, Status.FAILED, str(error))
        # The worker must outlive a job that fails in a way nobody foresaw.
        except Exception:
            _log.exception("Fitting job %s failed.", request.job_id)
            self._end(
                request.job_id,
                Status.FAILED,
                "Something went wrong. The terminal running mitate has details.",
            )
        else:
            self._end(request.job_id, Status.DONE)

    def _open_engine(self) -> Engine | None:
        """Returns the running engine, starting it if needed; None once closed."""
        with self._engine_lock:
            if self._closed:
                return None
            if self._engine is None:
                self._engine = self._start_engine()
            return self._engine

    def _close_engine(self) -> None:
        """Stops the engine if one runs. The caller holds the engine lock."""
        if self._engine is not None:
            self._engine.close()
            self._engine = None

    def _interrupt(self, engine: Engine) -> None:
        # An engine that cannot be reached has no render left to stop.
        try:
            engine.interrupt()
        except ComfyUIError:
            _log.warning("The image engine did not take the request to stop.")

    def _start(self, job_id: str) -> None:
        """Marks a queued job as running, or raises if it was cancelled."""
        with self._jobs_lock:
            job = self._job_by_id[job_id]
            if job.status is Status.CANCELLED:
                raise _CancelledError
            self._job_by_id[job_id] = job.model_copy(update={"status": Status.RUNNING})

    def _set_rendering(self, job_id: str, engine: Engine) -> None:
        """Notes that a picture of the job is rendering, or raises if cancelled."""
        with self._jobs_lock:
            if self._job_by_id[job_id].status is Status.CANCELLED:
                raise _CancelledError
            self._rendering = (job_id, engine)

    def _is_cancelled(self, job_id: str) -> bool:
        with self._jobs_lock:
            return self._job_by_id[job_id].status is Status.CANCELLED

    def _add_picture(self, job_id: str, picture: Picture) -> None:
        with self._jobs_lock:
            job = self._job_by_id[job_id]
            self._job_by_id[job_id] = job.model_copy(
                update={"pictures": (*job.pictures, picture)}
            )

    def _end(self, job_id: str, status: Status, error: str = "") -> None:
        """Records how a job ended, unless it was cancelled first."""
        with self._jobs_lock:
            job = self._job_by_id[job_id]
            if job.status is Status.CANCELLED:
                return
            self._job_by_id[job_id] = job.model_copy(
                update={"status": status, "error": error}
            )
