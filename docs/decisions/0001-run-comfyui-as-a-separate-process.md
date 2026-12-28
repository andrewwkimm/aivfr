# 0001. Run ComfyUI as a separate process

- Status: Proposed
- Date: 2026-12-27

## Context

mitate makes its pictures with Qwen-Image-2.1, which has to fit a 12 GB graphics card. The model can be run in mitate's own process through a library such as diffusers, or by a ComfyUI server that mitate drives.

## Assumptions

- The 8-bit `int8_convrot` model files, the ones small enough for 12 GB, are in a format only ComfyUI loads.
- Fitting the diffusion model and the text encoder in 12 GB depends on ComfyUI moving each on and off the card as the run needs it. A run peaks at about 11.7 GB.
- ComfyUI is distributed as an application cloned from git with its own pinned requirements, including a PyTorch build of several gigabytes, not as a library to import.
- The nodes mitate uses (`TextEncodeQwenImage21`, `QwenImage21Cache`, `RemoveBackground`, `MediaPipeFaceLandmarker`) ship with ComfyUI, so no custom nodes are needed.

## Decision

mitate starts the user's ComfyUI installation as a child process, sends it workflows over its HTTP API, and stops it when idle. Running the model in-process with diffusers lost because the files that fit the card do not load there. Importing ComfyUI's modules lost because it would tie mitate's environment to ComfyUI's requirements and internals.

## Consequences

- mitate's own environment has no PyTorch, so it installs in seconds and its tests run without a graphics card.
- Setup has a second step, `mitate setup`, which installs ComfyUI in an environment of its own and downloads the models.
- A ComfyUI release that renames a node or changes an input breaks mitate at run time, not at install time, so `mitate setup` installs one pinned release. `mitate/workflow.py` is the one place that names nodes.
- Stopping the server process is the way to free the graphics card, and it also recovers from a server that has crashed.
