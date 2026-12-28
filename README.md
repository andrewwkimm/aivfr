# mitate

Mitate (見立て) is a local AI virtual fitting room where you can

## Requirements

- An NVIDIA graphics card with at least 12 GB of memory
- 25 GB of free disk space
- [uv](https://docs.astral.sh/uv/) and git

## Getting started

```sh
git clone https://github.com/andrewwkimm/mitate
cd mitate
make setup
mitate web
```

`make setup` installs the `mitate` command and [ComfyUI](https://github.com/comfyanonymous/ComfyUI).

In the web app, simply drag in a photo of yourself, add an outfit, then press Generate. You can optionally add in extra prompts and/or pictures for body type and facial expressions.

This can also be done via CLI:

```sh
mitate fit me.jpg "white linen shirt, tan shorts, brown boots"
mitate fit me.jpg "black heels" --outfit dress.jpg --where "beach"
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
