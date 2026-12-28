"""Names the model files mitate runs and where each is published."""

from pydantic import BaseModel


class ModelFile(BaseModel, frozen=True):
    """A file in a Hugging Face repository and its folder in ComfyUI's models.

    The repository keeps the file in a folder of the same name.
    """

    repository: str
    folder: str
    name: str

    @property
    def url(self) -> str:
        """The address the file downloads from."""
        return (
            f"https://huggingface.co/{self.repository}/resolve/main/"
            f"{self.folder}/{self.name}"
        )


DIFFUSION = ModelFile(
    repository="Comfy-Org/Qwen-Image-2.1",
    folder="diffusion_models",
    name="qwen_image_2.1_int8_convrot.safetensors",
)
TEXT_ENCODER = ModelFile(
    repository="Comfy-Org/Qwen-Image-2.1",
    folder="text_encoders",
    name="qwen3vl_8b_int8_convrot.safetensors",
)
VAE = ModelFile(
    repository="Comfy-Org/Qwen-Image-2.1",
    folder="vae",
    name="qwen_image_2.1_vae_bf16.safetensors",
)
BACKGROUND_REMOVAL = ModelFile(
    repository="Comfy-Org/BiRefNet",
    folder="background_removal",
    name="birefnet.safetensors",
)
FACE_DETECTION = ModelFile(
    repository="Comfy-Org/mediapipe",
    folder="detection",
    name="mediapipe_face_fp32.safetensors",
)

ALL = (DIFFUSION, TEXT_ENCODER, VAE, BACKGROUND_REMOVAL, FACE_DETECTION)
