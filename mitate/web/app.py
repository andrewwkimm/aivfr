"""Serves the mitate page and the HTTP API behind it."""

from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import (
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from mitate.edits import Fitting, Framing, Kind
from mitate.gallery import (
    GalleryError,
    Picture,
    clean_folder,
    delete_picture,
    list_pictures,
)
from mitate.photo import Photo, PhotoError, parse_photo
from mitate.web.jobs import Job, Status, Worker

_STATIC_DIR = Path(__file__).parent / "static"
_PICTURES_URL = "/pictures"


class PictureView(BaseModel):
    """A finished picture as the page shows it."""

    url: str
    folder: str
    kind: Kind
    outfit_words: str
    from_outfit_photo: bool
    setting: str
    expression: str
    created: datetime


class JobView(BaseModel):
    """A job's progress: the pictures it makes, in order, and those finished."""

    id: str
    status: Status
    kinds: list[Kind]
    pictures: list[PictureView]
    error: str


def build_app(
    worker: Worker, *, gallery_dir: Path, new_seed: Callable[[], int]
) -> FastAPI:
    """Returns the web app, which queues fittings on `worker`.

    The top-cut fields are the fraction of a photo's height to remove from
    its top, which is how a face is kept out of an outfit or body photo.
    """
    app = FastAPI(title="mitate", docs_url=None, redoc_url=None, openapi_url=None)
    # A web page elsewhere can point its own domain at this computer and so
    # read the pictures; it cannot make the browser send these host names.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def revalidate(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        # Without this a browser keeps showing the page of an older mitate.
        response.headers["Cache-Control"] = "no-cache"
        return response

    @app.post("/api/fittings", status_code=status.HTTP_202_ACCEPTED)
    def submit_fitting(  # noqa: PLR0913 - one parameter per form field
        *,
        person: Annotated[UploadFile, File()],
        outfit_photo: Annotated[UploadFile | None, File()] = None,
        outfit_top_cut: Annotated[float, Form(ge=0, lt=1)] = 0,
        outfit_words: Annotated[str, Form()] = "",
        setting: Annotated[str, Form()] = "",
        expression: Annotated[str, Form()] = "",
        body_photo: Annotated[UploadFile | None, File()] = None,
        body_top_cut: Annotated[float, Form(ge=0, lt=1)] = 0,
        body_words: Annotated[str, Form()] = "",
        kinds: Annotated[list[Kind], Form(default_factory=list)],
        framing: Annotated[Framing, Form()] = Framing.FULL,
        folder: Annotated[str, Form()] = "",
    ) -> JobView:
        try:
            fitting = Fitting(
                person=parse_photo(person.file.read()),
                outfit_words=outfit_words,
                outfit_photo=_read_cut_photo(outfit_photo, outfit_top_cut),
                setting=setting,
                expression=expression,
                body_words=body_words,
                body_photo=_read_cut_photo(body_photo, body_top_cut),
                kinds=frozenset(kinds),
                framing=framing,
            )
            folder = clean_folder(folder)
        except ValidationError as error:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, error.errors()[0]["msg"]
            ) from error
        except (PhotoError, GalleryError) as error:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)
            ) from error
        return _job_view(worker.submit(fitting, folder=folder, seed=new_seed()))

    @app.get("/api/fittings/{job_id}")
    def read_fitting(job_id: str) -> JobView:
        return _job_view(_found(worker.find_job(job_id)))

    @app.delete("/api/fittings/{job_id}")
    def cancel_fitting(job_id: str) -> JobView:
        return _job_view(_found(worker.cancel(job_id)))

    @app.get("/api/pictures")
    def read_pictures() -> list[PictureView]:
        return [_picture_view(picture) for picture in list_pictures(gallery_dir)]

    @app.delete(
        f"{_PICTURES_URL}/{{path:path}}", status_code=status.HTTP_204_NO_CONTENT
    )
    def remove_picture(path: str) -> None:
        folder, _, name = path.rpartition("/")
        try:
            delete_picture(gallery_dir, folder=folder, name=name)
        except GalleryError as error:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error

    # The folder is created with the first picture, so it may not exist yet.
    app.mount(_PICTURES_URL, StaticFiles(directory=gallery_dir, check_dir=False))
    app.mount("/", StaticFiles(directory=_STATIC_DIR, html=True))
    return app


def _read_cut_photo(upload: UploadFile | None, top_cut: float) -> Photo | None:
    if upload is None:
        return None
    return parse_photo(upload.file.read(), top_cut=top_cut)


def _found(job: Job | None) -> Job:
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such fitting.")
    return job


def _job_view(job: Job) -> JobView:
    return JobView(
        id=job.id,
        status=job.status,
        kinds=list(job.kinds),
        pictures=[_picture_view(picture) for picture in job.pictures],
        error=job.error,
    )


def _picture_view(picture: Picture) -> PictureView:
    record = picture.record
    location = f"{picture.folder}/{picture.path.name}".lstrip("/")
    return PictureView(
        url=f"{_PICTURES_URL}/{quote(location)}",
        folder=picture.folder,
        kind=record.kind,
        outfit_words=record.outfit_words,
        from_outfit_photo=record.from_outfit_photo,
        setting=record.setting,
        expression=record.expression,
        created=record.created,
    )
