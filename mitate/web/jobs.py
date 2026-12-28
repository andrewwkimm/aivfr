"""Runs try-ons one at a time on a background thread and tracks their progress."""

import dataclasses
import logging
import queue
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Protocol, Self

from mitate.comfyui import ComfyUIError
from mitate.edits import Kind, TryOn
from mitate.gallery import Picture
from mitate.tryon import try_on
from mitate.workflow import Workflow

_log = logging.getLogger(__name__)


class Status(StrEnum):
    """How far a job has come."""

    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


@dataclass(frozen=True)
class Job:
    """A submitted try-on: the pictures it makes, in order, and those finished."""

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

    def close(self) -> None:
        """Stops the engine, failing a render in progress on another thread."""
        ...


@dataclass(frozen=True)
class _Request:
    job_id: str
    tryon: TryOn
    seed: int


class Worker:
    """A thread that makes the pictures of submitted try-ons, oldest job first.

    The engine starts with the first job and is closed after `idle_seconds`
    without one, which returns the memory its models hold.
    """

    def __init__(
        self,
        *,
        start_engine: Callable[[], Engine],
        pictures_dir: Path,
        idle_seconds: float,
        now: Callable[[], datetime],
    ) -> None:
        """Prepares a worker; entering it as a context starts the thread."""
        self._start_engine = start_engine
        self._pictures_dir = pictures_dir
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

    def submit(self, tryon: TryOn, *, seed: int) -> Job:
        """Queues a try-on and returns its job."""
        job = Job(uuid.uuid4().hex, tuple(kind for kind in Kind if kind in tryon.kinds))
        with self._jobs_lock:
            self._job_by_id[job.id] = job
        self._requests.put(_Request(job.id, tryon, seed))
        return job

    def find_job(self, job_id: str) -> Job | None:
        """Returns the job's current state, or None for an unknown id."""
        with self._jobs_lock:
            return self._job_by_id.get(job_id)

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
        self._update(request.job_id, status=Status.RUNNING)
        try:
            engine = self._open_engine()
            if engine is None:
                return
            pictures = try_on(
                request.tryon,
                render=engine.render,
                pictures_dir=self._pictures_dir,
                seed=request.seed,
                now=self._now,
            )
            for picture in pictures:
                self._add_picture(request.job_id, picture)
        except ComfyUIError as error:
            # The engine may have died, so the next job starts a fresh one.
            with self._engine_lock:
                self._close_engine()
            self._update(request.job_id, status=Status.FAILED, error=str(error))
        # The worker must outlive a job that fails in a way nobody foresaw.
        except Exception:
            _log.exception("Try-on job %s failed.", request.job_id)
            self._update(
                request.job_id,
                status=Status.FAILED,
                error="Something went wrong. The terminal running mitate has details.",
            )
        else:
            self._update(request.job_id, status=Status.DONE)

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

    def _add_picture(self, job_id: str, picture: Picture) -> None:
        with self._jobs_lock:
            job = self._job_by_id[job_id]
            self._job_by_id[job_id] = dataclasses.replace(
                job, pictures=(*job.pictures, picture)
            )

    def _update(self, job_id: str, *, status: Status, error: str = "") -> None:
        with self._jobs_lock:
            self._job_by_id[job_id] = dataclasses.replace(
                self._job_by_id[job_id], status=status, error=error
            )
