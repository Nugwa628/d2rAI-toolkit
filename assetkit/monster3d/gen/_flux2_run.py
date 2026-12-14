"""Runs inside the FLUX.2 klein venv (not importable from assetkit): argv = weights out.png seed size prompt [ref.png ...].

Text-to-image when there are no refs; with refs the images are passed to the pipeline as editing/consistency references
(the first is the one to keep). 4 steps, guidance 1.0 (the distilled klein settings), model parts offloaded to CPU RAM so
the 4B transformer and its text encoder fit in 16 GB.
"""
import sys

weights, out, seed, size, prompt, *refs = sys.argv[1:]
import torch  # noqa: E402
from diffusers import Flux2KleinPipeline  # noqa: E402
from PIL import Image  # noqa: E402

pipe = Flux2KleinPipeline.from_pretrained(weights, torch_dtype=torch.bfloat16)
pipe.enable_model_cpu_offload()
size = int(size)
imgs = [Image.open(r).convert("RGB") for r in refs] or None
im = pipe(image=imgs, prompt=prompt, height=size, width=size, num_inference_steps=4, guidance_scale=1.0,
          generator=torch.Generator("cuda").manual_seed(int(seed))).images[0]
im.save(out)
print("FLUX2", out, im.size)
