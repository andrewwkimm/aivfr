# mitate

A local AI virtual fitting room. Give it a photo of yourself and an outfit, as a photo or in words, and it makes pictures of you wearing the outfit. The pictures are made on your own computer, and nothing is uploaded.

*Mitate* (見立て) is Japanese for picking out clothes for someone.

## What it makes

- **Same photo, new clothes.** Your photo with only the clothes changed. The face, pose and background stay as they are, which makes this the most faithful result. When the outfit includes pieces your photo does not show, such as shoes in a waist-up photo, the model may redraw the photo from further back to show them.
- **New photo.** A new picture of you in the outfit, as a full-body, waist-up or close-up shot. It keeps the place of your photo unless you name another. The framing is a request the model can overrule: asked for a waist-up shot of a long dress with heels, it tends to show the whole outfit.

Both are a look, not a fit check: the model draws a plausible body and does not know your measurements.

## Requirements

- An NVIDIA graphics card with 12 GB of memory.
- About 25 GB of disk space for ComfyUI and the models.
- [uv](https://docs.astral.sh/uv/).

## Setup

Install mitate:

```sh
uv tool install git+https://github.com/andrewwkimm/mitate
```

mitate makes its pictures with [ComfyUI](https://github.com/comfyanonymous/ComfyUI), version 0.50 or later, which it expects in its data folder with a virtual environment named `.venv`. On Linux:

```sh
git clone https://github.com/comfyanonymous/ComfyUI ~/.local/share/mitate/comfyui
cd ~/.local/share/mitate/comfyui
uv venv --python 3.12
uv pip install torch torchvision torchaudio --extra-index-url https://download.pytorch.org/whl/cu130
uv pip install -r requirements.txt
```

Then download the five model files into ComfyUI's `models` folder:

```sh
qwen=https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main
birefnet=https://huggingface.co/Comfy-Org/BiRefNet/resolve/main
mediapipe=https://huggingface.co/Comfy-Org/mediapipe/resolve/main
for file in \
    "$qwen/diffusion_models/qwen_image_2.1_int8_convrot.safetensors" \
    "$qwen/text_encoders/qwen3vl_8b_int8_convrot.safetensors" \
    "$qwen/vae/qwen_image_2.1_vae_bf16.safetensors" \
    "$birefnet/background_removal/birefnet.safetensors" \
    "$mediapipe/detection/mediapipe_face_fp32.safetensors"
do
    curl --location --create-dirs --output "models/${file#*/main/}" "$file"
done
```

Qwen-Image-2.1 is licensed for research and non-commercial use.

## Use

Open the web app:

```sh
mitate web
```

Drag in a photo of yourself, add an outfit, and press Generate. Each picture takes one to two minutes, and the first takes longer while the models load. mitate starts ComfyUI when a picture is asked for and stops it after ten minutes without one, which frees the graphics card.

The same from the command line:

```sh
mitate tryon me.jpg "white linen shirt, tan shorts, flat brown sandals"
mitate tryon me.jpg "black heels" --outfit dress.jpg --where "a rooftop bar"
mitate tryon --help
```

### Getting good pictures

- Use a photo of yourself that is evenly lit, with your head upright. Its expression and lighting carry over to every picture.
- For the outfit, a flat shop photo without a model works best.
- The model copies whichever face it sees, so only your photo may show one. If someone is wearing the outfit, or you give a photo of a body build, cut the head off with the slider under the photo, or with `--outfit-cut` and `--body-cut`.
- Name the shoes. Left to itself, the model picks them.

## Where things are kept

On Linux; other systems use their own equivalents.

| What | Where |
| --- | --- |
| Finished pictures, each with a `.json` record of what was asked | `~/Pictures/mitate` |
| ComfyUI and the models | `~/.local/share/mitate/comfyui` |
| ComfyUI's log | `~/.local/state/mitate/comfyui.log` |

Photos you give mitate are copied into ComfyUI's `input` folder while a picture is made and removed afterwards. To delete a picture from the gallery, delete its file.

## Development

```sh
make setup  # install dependencies and the pre-commit hooks
make ci     # format, lint, type-check and test
make dist   # build the wheel and check that it works once installed
```

The tests do not need ComfyUI or a graphics card.
