# mitate

Mitate (見立て) is a local AI virtual fitting room. Give it a photo of yourself and an outfit, and it makes pictures of you wearing it. Nothing leaves your machine.

## Requirements

- An NVIDIA graphics card with 12 GB of memory
- 25 GB of free disk space
- [uv](https://docs.astral.sh/uv/) and git

## Getting started

```sh
git clone https://github.com/andrewwkimm/mitate
cd mitate
make setup
mitate web
```

`make setup` installs the `mitate` command and [ComfyUI](https://github.com/comfyanonymous/ComfyUI), then downloads 18 GB of models. If a download is cut off, run it again and it continues.

In the web app, drag in a photo of yourself, add an outfit, and press Generate. A picture takes up to two minutes, and the first takes longer while the models load.

The command line does the same:

```sh
mitate fit me.jpg "white linen shirt, tan shorts, flat brown sandals"
mitate fit me.jpg "black heels" --outfit dress.jpg --where "a rooftop bar"
mitate fit --help
```

### Getting good pictures

- **Use an evenly lit photo of yourself with your head upright.** Its lighting and head tilt carry into every picture.
- **Use a shop photo of the outfit with no model in it.**
- **Show one face: yours.** The model copies any face it sees. Cut the head off an outfit or body photo with the slider under it, or with `--outfit-cut` and `--body-cut`.
- **Name the shoes.** Otherwise the model picks them.
- **Generate again when a picture is wrong.** Every try comes out different.

## Where things are kept

| What | Where on Linux |
| --- | --- |
| Pictures | `~/Pictures/mitate` |
| ComfyUI and the models | `~/.local/share/mitate/comfyui` |
| ComfyUI's log | `~/.local/state/mitate/comfyui.log` |

A folder in the gallery is a folder in `~/Pictures/mitate`, so you can also sort pictures in your file manager.

The models are Qwen-Image-2.1, licensed for research and non-commercial use.

## Development

```sh
make ci     # format, lint, type-check and test
make dist   # build the wheel and check that it works once installed
```

The tests need neither ComfyUI nor a graphics card.
