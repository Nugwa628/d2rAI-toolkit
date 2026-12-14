# Third-party code, libraries and tools

Every licence the toolkit depends on, in one place. The toolkit itself is MIT ([LICENSE](../LICENSE)). It bundles no
binary, no AI model weights and no game or mod art. Add a row whenever code from elsewhere is ported, bundled or run.
Licences were checked upstream on 2026-11-22.

## Submodules in this folder

| Folder | Project | Licence | Used for |
|-|-|-|-|
| `CascLib/` | CascLib by Ladislav Zezula, <https://github.com/ladislav-zezula/CascLib> | MIT | reading the game's CASC storage (`modkit/casc.py`, `assetkit/view/casc.py`); built locally, never shipped as a binary |
| `PluginSDK/` | D2RLoader PluginSDK, <https://github.com/D2RLoader/PluginSDK> | MIT | the plugin template (`plugin-template/`) |

## Code written after other projects (no file copied)

Details per file are in [assetkit/THIRD_PARTY.md](../assetkit/THIRD_PARTY.md).

| Where | After | Licence |
|-|-|-|
| `assetkit/view/curves.py` | LSLib (Norbyte), Granny curve decoding | MIT |
| `assetkit/view/gr2.py` | Reimagined Level Editor, pose and skinning rules | MIT |
| `assetkit/view/classic.py` | Reimagined D2R Mod Studio, COF layer order | MIT |
| `assetkit/formats/d2r_model.py` | pybg3 / libbg3, BitKnit2 decompression as documented | MIT |
| `assetkit/fx/schema.py`, `pfile.py`, `graph.py`, `rspec.py`, `routing.py` | Reimagined D2R Mod Studio, `.particles` layout and field schema (which credits Retera's PKBlaster, MIT) | MIT |
| `assetkit/fx/samplers.py`, `packers.py` | PopcornFX-Web (AallynReed), curves, shapes, turbulence, rand, billboard and ribbon maths | MIT |
| `assetkit/fx/context.py`, `wallcast.py`, `firemakers.py` | D2MOO (The Phrozen Keep community), seed, Charged Bolt path, Fire Wall and fire-maker layouts, skill calcs | MIT |
| `assetkit/view/assao.py` | Intel ASSAO, the game's screen-space AO (read from its shaders) | MIT |
| `assetkit/view/fx.wgsl` (`fs_water` noise) | Ashima Arts / Stefan Gustavson webgl-noise, 2D simplex noise | MIT |
| `assetkit/fx/lang/` | PopcornFX-Web's script syntax (read, no code taken) | MIT |
| `assetkit/formats/d2r_hair.py`, `assetkit/view/dressing.py`, `fs_hair` in `assetkit/view/shaders.wgsl` | WhiteoutFlakes and WhiteoutLib (Fernando Sahmkow), hair lighting table and shading, dressing rules; full licence in [assetkit/LICENSE.whiteoutflakes](../assetkit/LICENSE.whiteoutflakes) | BSD-3-Clause with an AI-Derived Works Notice |

Everything else (modkit, assetkit including `assetkit/monster3d/` and `assetkit/sprite3d/`, testing, release, the downloader) is
our own code.

## Python libraries used at run time (pip, never bundled)

| Library | Licence | Needed by |
|-|-|-|
| numpy | BSD-3-Clause | assetkit |
| scipy | BSD-3-Clause | assetkit |
| Pillow | MIT-CMU (HPND) | assetkit |
| wgpu-py | BSD-2-Clause | `assetkit.view` GPU renders |
| scikit-image | BSD-3-Clause | `assetkit.monster3d` clip and corpse fits (convex hulls) |
| numba | BSD-2-Clause | `assetkit.sprite3d.render_soft` (the no-GPU renderer the fits use) |
| mcp (Model Context Protocol SDK) | MIT | the MCP server only (`mcp/`) |
| imageio-ffmpeg | BSD-2-Clause | MP4 sheets only; the ffmpeg binary it fetches is a GPL build: local only, never shipped |

The standard library covers modkit, testing, release and the downloader.

## Outside programs (you download them; the toolkit only runs them as separate processes)

| Program | Licence | Used for | Notes |
|-|-|-|-|
| Blender 4.5 LTS, <https://www.blender.org> | GPL-2.0-or-later | `assetkit.monster3d` modelling, Cycles bakes and LODs (`blender -b --python assetkit/monster3d/blender/...`) | GPL: never imported into the toolkit's Python, never bundled. The `bpy` scripts in `assetkit/monster3d/blender/` are our own (MIT) and run inside your Blender. |
| realesrgan-ncnn-vulkan, <https://github.com/xinntao/Real-ESRGAN-ncnn-vulkan> | MIT (the ncnn build) | optional 4x upscale of classic frames and map atlases | its models (realesrgan-x4plus) are BSD-3-Clause; download them yourself |
| TripoSG, <https://github.com/VAST-AI-Research/TripoSG> | MIT (code and weights) | not used by any shipped code; the image-to-3D route that was researched and found weaker than hand building | weights never go in git; see docs/monster-sprite-to-3d.md if you want to try it |
| Ghidra, <https://ghidra-sre.org> | Apache-2.0 | reverse engineering (`tools/ghidra_scripts/`, `tools/ghidra_*.ps1`); run by you, never bundled | |
| RenderDoc 1.47, <https://renderdoc.org> | MIT | `assetkit.fx.calib` game captures (capture layer through `VK_LAYER_PATH`, its Python runs `rd_trigger.py` / `rd_extract.py`) | `ASSETKIT_RENDERDOC` names your unpacked copy |
| vkd3d-shader 2.2 and SPIRV-Cross | LGPL-2.1 and Apache-2.0 | reading the game's particle shaders (docs/hdfx-shaders.md); analysis only | no code taken, nothing bundled |
| unicorn 2.1.4 | GPL-2.0 | verification only: ran D2R.exe's noise kernels to pin test values | not a dependency, nothing shipped |

## Left out on purpose

- **Hunyuan3D-2mv** (Tencent Hunyuan Community License): the licence excludes the European Union, the United Kingdom and
  South Korea. The toolkit has no code for it.
- **pymeshlab** (GPL-3.0): used by an older reconstruction route that is not in the toolkit.
- **AI model weights** of any kind: never in git. Where a route can use one, the docs say where to download it.
