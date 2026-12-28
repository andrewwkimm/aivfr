"""Renders the pictures a fitting asks for and records what each shows."""

from collections.abc import Callable, Iterator
from datetime import datetime

from mitate.edits import Fitting, needs_face, plan_edits
from mitate.gallery import Record
from mitate.photo import find_white_box
from mitate.workflow import Workflow, build_face_mask_workflow, build_workflow


def make_pictures(
    fitting: Fitting,
    *,
    render: Callable[[Workflow], bytes],
    seed: int,
    now: Callable[[], datetime],
) -> Iterator[tuple[Record, bytes]]:
    """Yields the record and the PNG of each picture of `fitting` once rendered."""
    face = None
    if needs_face(fitting):
        face_mask = build_face_mask_workflow(
            fitting.person, folder=f"mitate-{seed}-face"
        )
        face = find_white_box(render(face_mask))
    for edit in plan_edits(fitting, face=face):
        workflow = build_workflow(
            edit, seed=seed, folder=f"mitate-{seed}-{edit.kind.value}"
        )
        png = render(workflow)
        record = Record(
            kind=edit.kind,
            outfit_words=fitting.outfit_words.strip(),
            from_outfit_photo=fitting.outfit_photo is not None,
            setting=fitting.setting.strip(),
            expression=fitting.expression.strip(),
            body_words=fitting.body_words.strip(),
            seed=seed,
            created=now(),
        )
        yield record, png
