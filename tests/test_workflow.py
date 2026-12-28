"""Tests for building the ComfyUI graph of an edit."""

from mitate.edits import Edit, Kind, Reference
from mitate.photo import Photo
from mitate.workflow import SAVE_NODE, build_face_mask_workflow, build_workflow

PERSON = Photo(png=b"person", width=600, height=800)
OUTFIT = Photo(png=b"outfit", width=500, height=700)


def test_workflow_loads_each_reference_from_its_folder() -> None:
    """Two references become two input files that the encoder reads in order."""
    edit = Edit(
        kind=Kind.SWAP,
        instruction="Swap.",
        references=(Reference(photo=PERSON), Reference(photo=OUTFIT)),
        canvas=None,
    )

    workflow = build_workflow(edit, seed=7, folder="job")

    assert workflow.images == {
        "job/reference1.png": b"person",
        "job/reference2.png": b"outfit",
    }
    assert workflow.graph["load2"]["inputs"]["image"] == "job/reference2.png"
    encode = workflow.graph["encode"]["inputs"]
    assert encode["images.image_1"] == ["load1", 0]
    assert encode["images.image_2"] == ["load2", 0]


def test_workflow_carries_the_instruction_the_seed_and_the_save_folder() -> None:
    """The instruction, seed and folder reach the encoder, sampler and saver."""
    edit = Edit(
        kind=Kind.SWAP,
        instruction="Swap the clothes.",
        references=(Reference(photo=PERSON),),
        canvas=None,
    )

    workflow = build_workflow(edit, seed=7, folder="job")

    assert workflow.graph["encode"]["inputs"]["prompt"] == "Swap the clothes."
    assert workflow.graph["sample"]["inputs"]["seed"] == 7
    assert workflow.graph[SAVE_NODE]["inputs"]["filename_prefix"] == "job/picture"


def test_workflow_without_a_canvas_keeps_the_size_of_the_first_reference() -> None:
    """An edit with no canvas samples on the latent the encoder derives."""
    edit = Edit(
        kind=Kind.SWAP,
        instruction="Swap.",
        references=(Reference(photo=PERSON),),
        canvas=None,
    )

    workflow = build_workflow(edit, seed=7, folder="job")

    assert workflow.graph["sample"]["inputs"]["latent_image"] == ["encode", 2]
    assert "canvas" not in workflow.graph


def test_workflow_with_a_canvas_samples_on_an_empty_image_of_that_size() -> None:
    """An edit with an 832x1248 canvas samples on an empty latent of that size."""
    edit = Edit(
        kind=Kind.NEW,
        instruction="New.",
        references=(Reference(photo=PERSON),),
        canvas=(832, 1248),
    )

    workflow = build_workflow(edit, seed=7, folder="job")

    canvas = workflow.graph["canvas"]["inputs"]
    assert (canvas["width"], canvas["height"]) == (832, 1248)
    assert workflow.graph["sample"]["inputs"]["latent_image"] == ["canvas", 0]


def test_workflow_paints_a_plain_background_behind_a_marked_reference() -> None:
    """Only the marked reference is composited onto a backdrop of its own size."""
    references = (
        Reference(photo=PERSON, plain_background=True),
        Reference(photo=OUTFIT),
    )
    edit = Edit(
        kind=Kind.NEW, instruction="New.", references=references, canvas=(832, 1248)
    )

    workflow = build_workflow(edit, seed=7, folder="job")

    graph = workflow.graph
    assert graph["encode"]["inputs"]["images.image_1"] == ["plain1", 0]
    assert graph["encode"]["inputs"]["images.image_2"] == ["load2", 0]
    backdrop = graph["backdrop1"]["inputs"]
    assert (backdrop["width"], backdrop["height"]) == (600, 800)
    assert graph["plain1"]["inputs"]["mask"] == ["subject1", 0]
    assert graph["subject1"]["inputs"]["image"] == ["load1", 0]


def test_workflow_loads_no_background_model_unless_a_reference_needs_it() -> None:
    """An edit with no marked reference has no background-removal nodes."""
    edit = Edit(
        kind=Kind.SWAP,
        instruction="Swap.",
        references=(Reference(photo=PERSON),),
        canvas=None,
    )

    workflow = build_workflow(edit, seed=7, folder="job")

    assert "background_model" not in workflow.graph


def test_face_mask_workflow_saves_the_mask_of_one_face_in_the_photo() -> None:
    """The photo is loaded from the folder and its face mask is what is saved."""
    workflow = build_face_mask_workflow(PERSON, folder="job")

    graph = workflow.graph
    assert workflow.images == {"job/photo.png": b"person"}
    assert graph["load"]["inputs"]["image"] == "job/photo.png"
    assert graph["landmarks"]["inputs"]["image"] == ["load", 0]
    assert graph["landmarks"]["inputs"]["num_faces"] == 1
    assert graph["face"]["inputs"]["face_landmarks"] == ["landmarks", 0]
    assert graph["mask"]["inputs"]["mask"] == ["face", 0]
    assert graph[SAVE_NODE]["inputs"]["images"] == ["mask", 0]
    assert graph[SAVE_NODE]["inputs"]["filename_prefix"] == "job/picture"
