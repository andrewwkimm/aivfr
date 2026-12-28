"""Builds the ComfyUI graph that runs one edit on Qwen-Image-2.1."""

from dataclasses import dataclass
from typing import Any

from mitate.edits import Edit, Reference
from mitate.photo import Photo

DIFFUSION_MODEL = "qwen_image_2.1_int8_convrot.safetensors"
TEXT_ENCODER = "qwen3vl_8b_int8_convrot.safetensors"
VAE = "qwen_image_2.1_vae_bf16.safetensors"
BACKGROUND_REMOVAL_MODEL = "birefnet.safetensors"
FACE_DETECTION_MODEL = "mediapipe_face_fp32.safetensors"

SAVE_NODE = "save"

_STEPS = 25
# Each reference is resized to about this many pixels on a side.
_REFERENCE_RESOLUTION = 1024
_PLAIN_BACKGROUND_RGB = 0xB0AEB0


@dataclass(frozen=True)
class Workflow:
    """A graph in ComfyUI's API format and the input files it loads.

    `images` maps each file name, relative to ComfyUI's input directory, to
    its PNG bytes. The picture is saved by the node named SAVE_NODE.
    """

    # The graph is a JSON tree whose shape ComfyUI's node set defines.
    graph: dict[str, Any]
    images: dict[str, bytes]


def build_workflow(edit: Edit, *, seed: int, folder: str) -> Workflow:
    """Returns the workflow for `edit`, reading and saving under `folder`."""
    encode: dict[str, Any] = {
        "clip": ["text_encoder", 0],
        "vae": ["vae", 0],
        "prompt": edit.instruction,
        "negative_prompt": "",
        "resolution": _REFERENCE_RESOLUTION,
    }
    graph: dict[str, Any] = {
        "diffusion_model": _node(
            "UNETLoader", unet_name=DIFFUSION_MODEL, weight_dtype="default"
        ),
        "cache": _node(
            "QwenImage21Cache",
            model=["diffusion_model", 0],
            device="auto",
            dtype="default",
        ),
        "text_encoder": _node(
            "CLIPLoader", clip_name=TEXT_ENCODER, type="qwen_image", device="default"
        ),
        "vae": _node("VAELoader", vae_name=VAE),
        "encode": _node("TextEncodeQwenImage21", **encode),
        "sample": _node(
            "KSampler",
            model=["cache", 0],
            positive=["encode", 0],
            negative=["encode", 1],
            latent_image=["encode", 2],
            seed=seed,
            steps=_STEPS,
            cfg=1.0,
            sampler_name="euler",
            scheduler="simple",
            denoise=1.0,
        ),
        "decode": _node("VAEDecode", samples=["sample", 0], vae=["vae", 0]),
        SAVE_NODE: _node(
            "SaveImage", images=["decode", 0], filename_prefix=f"{folder}/picture"
        ),
    }

    images: dict[str, bytes] = {}
    for number, reference in enumerate(edit.references, start=1):
        name = f"{folder}/reference{number}.png"
        images[name] = reference.photo.png
        graph[f"load{number}"] = _node("LoadImage", image=name)
        source = f"load{number}"
        if reference.plain_background:
            source = _add_plain_background(graph, number, reference)
        graph["encode"]["inputs"][f"images.image_{number}"] = [source, 0]

    if edit.canvas is not None:
        width, height = edit.canvas
        graph["canvas"] = _node(
            "EmptyLatentImage", width=width, height=height, batch_size=1
        )
        graph["sample"]["inputs"]["latent_image"] = ["canvas", 0]
    return Workflow(graph, images)


def build_face_mask_workflow(photo: Photo, *, folder: str) -> Workflow:
    """Returns the workflow that paints the most certain face in `photo` white.

    The picture it saves is black elsewhere, and all black without a face.
    """
    name = f"{folder}/photo.png"
    graph = {
        "load": _node("LoadImage", image=name),
        "face_model": _node(
            "LoadMediaPipeFaceLandmarker", model_name=FACE_DETECTION_MODEL
        ),
        "landmarks": _node(
            "MediaPipeFaceLandmarker",
            face_detection_model=["face_model", 0],
            image=["load", 0],
            detector_variant="both",
            num_faces=1,
            min_confidence=0.5,
            missing_frame_fallback="empty",
        ),
        "face": _node(
            "MediaPipeFaceMask", face_landmarks=["landmarks", 0], regions="all"
        ),
        "mask": _node("MaskToImage", mask=["face", 0]),
        SAVE_NODE: _node(
            "SaveImage", images=["mask", 0], filename_prefix=f"{folder}/picture"
        ),
    }
    return Workflow(graph, {name: photo.png})


def _add_plain_background(
    graph: dict[str, Any], number: int, reference: Reference
) -> str:
    """Adds nodes that paint a reference's background grey and names the last."""
    graph.setdefault(
        "background_model",
        _node("LoadBackgroundRemovalModel", bg_removal_name=BACKGROUND_REMOVAL_MODEL),
    )
    graph[f"subject{number}"] = _node(
        "RemoveBackground",
        bg_removal_model=["background_model", 0],
        image=[f"load{number}", 0],
    )
    graph[f"backdrop{number}"] = _node(
        "EmptyImage",
        width=reference.photo.width,
        height=reference.photo.height,
        batch_size=1,
        color=_PLAIN_BACKGROUND_RGB,
    )
    graph[f"plain{number}"] = _node(
        "ImageCompositeMasked",
        destination=[f"backdrop{number}", 0],
        source=[f"load{number}", 0],
        x=0,
        y=0,
        resize_source=False,
        mask=[f"subject{number}", 0],
    )
    return f"plain{number}"


def _node(class_type: str, **inputs: Any) -> dict[str, Any]:
    return {"class_type": class_type, "inputs": inputs}
