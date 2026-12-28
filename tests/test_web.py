"""Tests for the web app, from HTTP request to saved picture."""

import io
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from mitate.web.app import build_app
from mitate.web.jobs import Worker
from tests.conftest import FakeEngine

NOW = datetime(2026, 3, 1, 9, 30, tzinfo=UTC)
WAIT_SECONDS = 5.0


class EngineRoom:
    """Starts fake engines and remembers each one it started."""

    def __init__(self, picture: bytes) -> None:
        """Makes a room whose engines all return `picture`."""
        self.picture = picture
        self.next_failure = ""
        self.engines: list[FakeEngine] = []

    def start(self) -> FakeEngine:
        """Starts an engine that fails if `next_failure` was set since the last."""
        engine = FakeEngine(self.picture, failure=self.next_failure)
        self.next_failure = ""
        self.engines.append(engine)
        return engine


def wait_until(condition: Callable[[], bool]) -> None:
    """Returns once `condition` holds, and fails the test if it never does."""
    deadline = time.monotonic() + WAIT_SECONDS
    while not condition():
        assert time.monotonic() < deadline, "The worker did not get there in time."
        time.sleep(0.01)


def finish_job(client: TestClient, submitted: dict[str, Any]) -> dict[str, Any]:
    """Returns the job's state once it is done or has failed."""
    job = submitted
    deadline = time.monotonic() + WAIT_SECONDS
    while job["status"] not in ("done", "failed"):
        assert time.monotonic() < deadline, "The job did not finish in time."
        time.sleep(0.01)
        job = client.get(f"/api/tryons/{job['id']}").json()
    return job


def submit_swap(client: TestClient, person: bytes) -> dict[str, Any]:
    """Submits a swap into a red dress and returns the queued job."""
    response = client.post(
        "/api/tryons",
        files={"person": ("me.png", person)},
        data={"outfit_words": "a red dress", "kinds": ["swap"]},
    )
    return response.json()


@pytest.fixture
def room(encode_picture: Callable[..., bytes]) -> EngineRoom:
    """Returns the source of the engines the worker starts."""
    return EngineRoom(encode_picture(32, 48))


@pytest.fixture
def pictures_dir(tmp_path: Path) -> Path:
    """Returns a gallery folder that does not exist yet."""
    return tmp_path / "pictures"


@pytest.fixture
def worker(room: EngineRoom, pictures_dir: Path) -> Iterator[Worker]:
    """Yields a running worker that never closes its engine for being idle."""
    with Worker(
        start_engine=room.start,
        pictures_dir=pictures_dir,
        idle_seconds=60.0,
        now=lambda: NOW,
    ) as worker:
        yield worker


@pytest.fixture
def client(worker: Worker, pictures_dir: Path) -> TestClient:
    """Returns a client of the app, whose jobs all use seed 7."""
    return TestClient(build_app(worker, pictures_dir=pictures_dir, new_seed=lambda: 7))


def test_the_page_is_served_at_the_root(client: TestClient) -> None:
    """The root address answers with the mitate page."""
    response = client.get("/")

    assert response.status_code == 200
    assert "<title>mitate</title>" in response.text


def test_the_page_is_checked_for_changes_on_every_visit(client: TestClient) -> None:
    """The page tells the browser to ask again before reusing its copy."""
    assert client.get("/style.css").headers["cache-control"] == "no-cache"


def test_a_tryon_makes_both_pictures_and_lists_them_in_the_gallery(
    client: TestClient, room: EngineRoom, encode_picture: Callable[..., bytes]
) -> None:
    """A photo and outfit words give a swap and a new photo that can be fetched."""
    response = client.post(
        "/api/tryons",
        files={"person": ("me.jpg", encode_picture(60, 80, "JPEG"))},
        data={"outfit_words": "a red dress", "kinds": ["swap", "new"]},
    )

    assert response.status_code == 202
    assert response.json()["kinds"] == ["swap", "new"]
    job = finish_job(client, response.json())
    assert job["status"] == "done"
    assert [picture["kind"] for picture in job["pictures"]] == ["swap", "new"]
    assert job["pictures"][0]["outfit_words"] == "a red dress"
    assert client.get(job["pictures"][0]["url"]).content == room.picture
    listed = client.get("/api/pictures").json()
    assert sorted(picture["url"] for picture in listed) == sorted(
        picture["url"] for picture in job["pictures"]
    )


def test_a_tryon_makes_only_the_kind_asked_for(
    client: TestClient, encode_picture: Callable[..., bytes]
) -> None:
    """Asking for the new photo alone gives one picture of that kind."""
    response = client.post(
        "/api/tryons",
        files={"person": ("me.png", encode_picture())},
        data={"outfit_words": "a red dress", "kinds": ["new"], "framing": "waist"},
    )

    job = finish_job(client, response.json())

    assert [picture["kind"] for picture in job["pictures"]] == ["new"]


def test_the_top_cut_shortens_the_outfit_photo_the_engine_sees(
    client: TestClient, room: EngineRoom, encode_picture: Callable[..., bytes]
) -> None:
    """A 0.25 cut of a 100-pixel-high outfit photo leaves 75 pixels."""
    response = client.post(
        "/api/tryons",
        files={
            "person": ("me.png", encode_picture(60, 80)),
            "outfit_photo": ("dress.png", encode_picture(40, 100)),
        },
        data={"outfit_top_cut": "0.25", "kinds": ["swap"]},
    )

    finish_job(client, response.json())

    (workflow,) = room.engines[0].workflows
    with Image.open(io.BytesIO(workflow.images["mitate-7-swap/reference2.png"])) as cut:
        assert cut.size == (40, 75)


def test_a_tryon_without_an_outfit_is_refused_with_the_reason(
    client: TestClient, encode_picture: Callable[..., bytes]
) -> None:
    """A photo with no outfit photo or words gets status 422 and says why."""
    response = client.post(
        "/api/tryons",
        files={"person": ("me.png", encode_picture())},
        data={"kinds": ["swap"]},
    )

    assert response.status_code == 422
    assert "Add an outfit" in response.json()["detail"]


def test_a_tryon_without_a_kind_is_refused_with_the_reason(
    client: TestClient, encode_picture: Callable[..., bytes]
) -> None:
    """A request that names no kind gets status 422 and says why."""
    response = client.post(
        "/api/tryons",
        files={"person": ("me.png", encode_picture())},
        data={"outfit_words": "a red dress"},
    )

    assert response.status_code == 422
    assert "at least one picture" in response.json()["detail"]


def test_a_file_that_is_not_a_picture_is_refused_with_the_reason(
    client: TestClient,
) -> None:
    """A text file sent as the person's photo gets status 422 and says why."""
    response = client.post(
        "/api/tryons",
        files={"person": ("notes.txt", b"not a picture")},
        data={"outfit_words": "a red dress", "kinds": ["swap"]},
    )

    assert response.status_code == 422
    assert "isn't a picture" in response.json()["detail"]


def test_an_unknown_job_is_not_found(client: TestClient) -> None:
    """Reading a job id that was never issued gets status 404."""
    assert client.get("/api/tryons/unknown").status_code == 404


def test_the_gallery_is_empty_before_the_first_picture(client: TestClient) -> None:
    """With no pictures folder yet, the gallery lists nothing."""
    assert client.get("/api/pictures").json() == []


def test_a_failed_job_reports_the_reason_and_the_next_job_gets_a_new_engine(
    client: TestClient, room: EngineRoom, encode_picture: Callable[..., bytes]
) -> None:
    """An engine failure fails the job, closes the engine, and is not sticky."""
    room.next_failure = "The image engine failed: out of memory"

    failed = finish_job(client, submit_swap(client, encode_picture()))
    retried = finish_job(client, submit_swap(client, encode_picture()))

    assert failed["status"] == "failed"
    assert failed["error"] == "The image engine failed: out of memory"
    assert failed["pictures"] == []
    assert room.engines[0].is_closed
    assert retried["status"] == "done"
    assert len(room.engines) == 2


def test_jobs_in_a_row_share_one_engine(
    client: TestClient, room: EngineRoom, encode_picture: Callable[..., bytes]
) -> None:
    """Two successful jobs are rendered by the engine the first one started."""
    finish_job(client, submit_swap(client, encode_picture()))
    finish_job(client, submit_swap(client, encode_picture()))

    assert len(room.engines) == 1
    assert len(room.engines[0].workflows) == 2


def test_the_engine_is_closed_after_the_idle_time(
    room: EngineRoom, pictures_dir: Path, encode_picture: Callable[..., bytes]
) -> None:
    """With a short idle time, the engine of a finished job is closed."""
    with Worker(
        start_engine=room.start,
        pictures_dir=pictures_dir,
        idle_seconds=0.02,
        now=lambda: NOW,
    ) as worker:
        client = TestClient(
            build_app(worker, pictures_dir=pictures_dir, new_seed=lambda: 7)
        )
        finish_job(client, submit_swap(client, encode_picture()))

        wait_until(lambda: room.engines[0].is_closed)


def test_closing_the_worker_closes_its_engine(
    room: EngineRoom, pictures_dir: Path, encode_picture: Callable[..., bytes]
) -> None:
    """Leaving the worker's context closes the engine a job started."""
    with Worker(
        start_engine=room.start,
        pictures_dir=pictures_dir,
        idle_seconds=60.0,
        now=lambda: NOW,
    ) as worker:
        client = TestClient(
            build_app(worker, pictures_dir=pictures_dir, new_seed=lambda: 7)
        )
        finish_job(client, submit_swap(client, encode_picture()))
        assert not room.engines[0].is_closed

    assert room.engines[0].is_closed
