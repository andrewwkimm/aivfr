"""Makes the pictures a try-on asks for and saves them to the gallery."""

from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path

from mitate.edits import TryOn, needs_face, plan_edits
from mitate.gallery import Picture, Record, save_picture
from mitate.photo import find_white_box
from mitate.workflow import Workflow, build_face_mask_workflow, build_workflow


def try_on(
    tryon: TryOn,
    *,
    render: Callable[[Workflow], bytes],
    pictures_dir: Path,
    seed: int,
    now: Callable[[], datetime],
) -> Iterator[Picture]:
    """Yields each picture of `tryon` once it is rendered and saved."""
    face = None
    if needs_face(tryon):
        face_mask = build_face_mask_workflow(tryon.person, folder=f"mitate-{seed}-face")
        face = find_white_box(render(face_mask))
    for edit in plan_edits(tryon, face=face):
        workflow = build_workflow(
            edit, seed=seed, folder=f"mitate-{seed}-{edit.kind.value}"
        )
        record = Record(
            kind=edit.kind,
            outfit_words=tryon.outfit_words.strip(),
            from_outfit_photo=tryon.outfit_photo is not None,
            setting=tryon.setting.strip(),
            seed=seed,
            created=now(),
        )
        yield save_picture(pictures_dir, render(workflow), record)
