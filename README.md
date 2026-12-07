<div align="center">

# ZZZ Toon

**Outfit preview rendering & material slot inspector for *Zenless Zone Zero* in Blender EEVEE**

[![Blender](https://img.shields.io/badge/Blender-5.3%2B-E87D0D?logo=blender&logoColor=white)](https://www.blender.org/)
[![Release](https://img.shields.io/github/v/release/Gartchen/Blender_ZZZToonShading?label=Release&color=2ea44f)](https://github.com/Gartchen/Blender_ZZZToonShading/releases/latest)
[![Platform](https://img.shields.io/badge/Platform-Windows%20x64-0078D6)](#compatibility--validation)
[![License](https://img.shields.io/badge/License-GPL--3.0--or--later-blue)](LICENSE)

[**简体中文**](README.zh-CN.md) · [**Download Latest Release**](https://github.com/Gartchen/Blender_ZZZToonShading/releases/latest) · [**5-Min Quickstart**](docs/quickstart.en.md) · [**Asset Checklists**](docs/asset-checklist.en.md) · [**Changelog**](CHANGELOG.md)

<br>

![Remielle, Velina and Vivian — Game GPU Capture vs Blender 5.3 EEVEE close-ups](docs/media/hero-banner.jpg)

</div>

> **What it does:** Supply a character FBX, game textures and idle animation — **ZZZ Toon** builds an editable Blender `.blend` scene replicating *Zenless Zone Zero*’s outfit preview page (shading, outlines, rim light, bloom, hair/eye depth layering, scrolling backdrop and smooth full-body ↔ close-up framing) with no game UI clutter.

---

## Highlights

- **Reference-grade EEVEE shading** — Reconstructs body/hair `D/N/M/A` + material-ID shadow ramps, MatCaps, face SDF lightmaps, native eye LUTs, translucent fringe layering, outlines and dynamic bloom.
- **Fast interactive viewport + bit-exact F12 renders** — Switch between **Fast viewport** (disables viewport `ZZZ_SkinSmooth` subdivision and defers CPU hair-shadow raster while scrubbing/playing — up to **9–21× faster** playback) and **Reference** mode (up to **3–6.6× faster** synchronous updates via ROI/prefix-sum culling). Final renders (`F12`) always use full reference accuracy.
- **One-click folder auto-fill** — Pick your asset directory to populate matching FBX, idle `.anim`, and all 23–24 base textures at once (ambiguous filenames are skipped safely).
- **Non-blocking workflow & smaller `.blend` files** — Background FBX slot scanning and scene builds with live stage/elapsed progress and Cancel; opens/overwrites in the current window by default (new window optional); caches derived mip atlases externally as **FP16 ZIP-compressed OpenEXR** by content hash.
- **Fullscreen turntable & showcase bar** — Drag to turn/adjust height, scroll to zoom, `Space` pause, `R` reset, `1/2` full/close-up, `H` toggle HUD, `Esc` exit. Built scenes also expose 1-click **Scroll / Solid / Transparent** background, **Bloom**, **Outlines** and **Render still** controls.
- **Drag-and-drop Extensions install** — Ships a validated `blender_manifest.toml` for Blender 5.3+ drag-and-drop ZIP install alongside legacy *Install from Disk*.

---

## Two workflows

| Workflow | Characters / Scope | Visual preview | Inputs & output |
| :--- | :--- | :---: | :--- |
| **Dedicated outfit presets** | **Remielle**, **Velina**, **Vivian** (verified outfits; [starter `.blend`s](examples)) | <img src="docs/media/remielle-close.jpg" width="140" alt="Remielle preset"><br><sub>Remielle · Velina · Vivian</sub> | Auto-fill or pick model, textures & idle. Loads calibrated bindings, lighting, camera range, dynamics & attachment bone fixes. |
| **Generic inspector** | Any *ZZZ* outfit FBX (verified with **Miyabi**’s default outfit + the 3 presets above) | <img src="docs/media/generic-slot-inspector.jpg" width="140" alt="Generic slot inspector"><br><sub>Orange 3D slot highlight</sub> | An FBX alone lists, filters and highlights every material slot in 3D. Add textures + idle to preview 6 shared parts; optional Material JSON & `FrameAnalysis` capture unlock draw-level evidence. |

> Both workflows share the same core shading implementation. Outfit-specific bindings (back-face parasol UVs, eye LUT indices, independent accessories) still need per-outfit verification. [Read why full previews use presets →](docs/generic-scope.en.md)

---

## Base inputs vs. full reference files

Only have a regular **FBX + textures + `.anim`** (without optional local `.npz` / `.exr` reference overrides)? The add-on generates linear mip chains, background scrolling artwork and approximate grading automatically:

![Base inputs only (top) compared against full local reference files (bottom) for Remielle, Velina and Vivian](docs/media/fresh-install.jpg)

- **Top row (`Base inputs`)**: FBX + idle + 23–24 base textures only (all optional slots left empty).
- **Bottom row (`Full local inputs`)**: Same scenes with optional reference `uv.fbx`, `.npz` vertex tables, LUT `.exr` and authored mip atlases supplied. Check your files in the [Asset Checklist](docs/asset-checklist.en.md).

---

## Outfit gallery

Close-ups compare game GPU captures against matched Blender cameras; wide shots include a frame from game video; turntables show live rotation in Blender (rendered with full reference inputs).

<table>
  <thead>
    <tr>
      <th>Outfit</th>
      <th>Close-up (Game vs Blender)</th>
      <th>Full outfit comparison</th>
      <th>Turntable in Blender</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td><b>Remielle</b><br><sub>26 base / 53 full</sub></td>
      <td><a href="docs/media/remielle-close.jpg"><img src="docs/media/remielle-close.jpg" width="290" alt="Remielle close-up comparison"></a></td>
      <td><a href="docs/media/remielle-full.jpg"><img src="docs/media/remielle-full.jpg" width="290" alt="Remielle full outfit comparison"></a></td>
      <td><a href="docs/media/remielle-turn.gif"><img src="docs/media/remielle-turn.gif" width="220" alt="Remielle turning in Blender"></a></td>
    </tr>
    <tr>
      <td><b>Velina</b><br><sub>26 base / 57 full</sub></td>
      <td><a href="docs/media/velina-close.jpg"><img src="docs/media/velina-close.jpg" width="290" alt="Velina close-up comparison"></a></td>
      <td><a href="docs/media/velina-full.jpg"><img src="docs/media/velina-full.jpg" width="290" alt="Velina full outfit comparison"></a></td>
      <td><a href="docs/media/velina-turn.gif"><img src="docs/media/velina-turn.gif" width="220" alt="Velina turning in Blender"></a></td>
    </tr>
    <tr>
      <td><b>Vivian</b><br><sub>25 base / 43 full</sub></td>
      <td><a href="docs/media/vivian-close.jpg"><img src="docs/media/vivian-close.jpg" width="290" alt="Vivian close-up comparison"></a></td>
      <td><a href="docs/media/vivian-full.jpg"><img src="docs/media/vivian-full.jpg" width="290" alt="Vivian full outfit comparison"></a></td>
      <td><a href="docs/media/vivian-turn.gif"><img src="docs/media/vivian-turn.gif" width="220" alt="Vivian turning in Blender"></a></td>
    </tr>
  </tbody>
</table>

---

## Quick install

1. Download the release ZIP from [Releases](https://github.com/Gartchen/Blender_ZZZToonShading/releases/latest) (do **not** unzip).
2. In **Blender 5.3+**, drag the ZIP onto the Blender window (or go to **Edit → Preferences → Add-ons → Install from Disk…**) and enable **ZZZ Toon**.
3. Hover the **3D Viewport**, press **`N`**, open the **ZZZ Toon** tab, pick your language, click **Auto-fill from folder…** and hit **Build and open preview**.

![4-step quickstart workflow and fullscreen preview shortcuts](docs/media/quickstart-guide-en.jpg)

---

## Documentation

| Goal | Guide |
| :--- | :--- |
| Install, auto-fill assets, play & export your first character | [Installation & first preview (Quickstart)](docs/quickstart.en.md) |
| Check exact filenames for Remielle, Velina & Vivian | [Complete asset checklist by outfit](docs/asset-checklist.en.md) |
| Understand each input field & Generic inspector statuses | [File & material inspection guide](docs/inputs.en.md) |
| Learn how `D/N/M/A`, face SDF, eye LUT & MatCap work | [Illustrated shading guide](docs/shading.en.md) |
| Understand Generic limits or add a new outfit preset | [Generic scope & preset design](docs/generic-scope.en.md) |
| Contribute code, bug reports or new outfit presets | [Contributing guide](CONTRIBUTING.md) |

---

## Pipeline overview

| Stage | What the add-on builds |
| :--- | :--- |
| **Geometry & animation** | Imports the rigged FBX preserving meshes, material slots, triangles, UVs and vertex colors; binds matching Unity text `.anim` or AnimationClip JSON with verified attachment bone corrections. |
| **Character shading** | Reconstructs EEVEE node trees from supported game shader operations and material tables (`D/N/M/A`, material IDs, MatCaps, face lightmap, eye lookup and fringe/brow depth masks). |
| **Outlines & compositing** | Builds detached/modifier outlines, rim lighting, translucent cloth/eye layers, character LUT grading, dynamic Bloom and a scrolling page composite (or solid/transparent backdrop). |
| **Playback & export** | Saves an independent editable `.blend` with native fullscreen preview (`Space`/`R`/`1`/`2`/`H`/`Esc`), Fast/Reference viewport toggle, and standard Blender still/animation rendering. |

---

## Compatibility & validation

- **Environment:** Tested on **Windows x64** with **Blender 5.3.0 (EEVEE)**. The ZIP bundles add-on code, outfit presets and generated background assets — **no game models, textures or animations are included**.
- **Formats:** Rigged `.fbx` model, Unity text `.anim` or supported AnimationClip `.json`, standard image textures (`.png`/`.tga`/`.dds`/`.exr`/…), optional multi-UV `.fbx`, native Material `.json` and `FrameAnalysis` folder.
- **Test coverage:** 75 source material slots across 4 test FBXs checked before build and after reopening; pixel-regression verified against matched capture cameras and `qa2` references (0 differing channels across 18/18 reference renders after the Phase 1/2 optimizations).
- **Source layout:** Shading & runtime live in [`zzz_toon/`](zzz_toon); outfit parameters & slot tables live in [`zzz_toon/wardrobe_data/`](zzz_toon/wardrobe_data).

---

## FAQ

<details>
<summary><b>Where do I get character models, textures and animations?</b></summary>

This repository does **not** distribute or link to copyrighted game assets. You must supply your own legitimately exported files matching the structures listed in the [Asset Checklist](docs/asset-checklist.en.md).
</details>

<details>
<summary><b>Why is Blender 5.3 required? What about macOS / Linux?</b></summary>

The compositor node API (`compositing_node_group`), EEVEE Next AOV/pass layout and fullscreen GPU offscreen paths were developed and tested on **Windows with Blender 5.3.0**. Older Blender 4.x builds have incompatible compositor/EEVEE internals. macOS/Linux are currently untested (native fullscreen detection gracefully skips the Win32 helper on non-Windows OSes).
</details>

<details>
<summary><b>Viewport playback feels slow — how do I speed it up?</b></summary>

Keep the viewport switch on **Fast viewport** (default). If you opened an older `.blend` where `ZZZ_SkinSmooth` is still enabled in the viewport, click **Disable viewport skin smooth** in the sidebar. For smooth 60 FPS turntable viewing, click **Enter fullscreen preview**. Final renders (`F12`) always use full reference quality.
</details>

<details>
<summary><b>The scroll wheel changes zoom instead of scaling the camera frame.</b></summary>

Click the gear icon (⚙) in the top-right corner of the **ZZZ Toon** panel to open Add-on Preferences and uncheck **Wheel zoom in camera view**.
</details>

<details>
<summary><b>Where are derived mip atlases stored, and how do I share a single self-contained <code>.blend</code>?</b></summary>

By default derived mip chains are cached externally as compact **FP16 ZIP OpenEXR** files (`zzz_mip_*.exr`) inside Blender’s user data folder (`ZZZ Mip Cache`, configurable and safely clearable in Add-on Preferences — cleared atlases regenerate automatically on reopen while original source textures remain available). Enabling **Pack derived mips into `.blend`** embeds *only* those generated mip atlases (source textures stay external). To share a truly self-contained single `.blend` with another machine, run Blender’s **File → External Data → Pack Resources**.
</details>

---

## License & acknowledgements

Add-on source code is licensed under **[GNU GPL-3.0-or-later](LICENSE)**.  
This is an independent community project. *Zenless Zone Zero* game artwork, characters and reference imagery belong to their respective owners (HoYoverse / miHoYo). Draws inspiration from the community work in [HoyoToon](https://github.com/Hoyotoon/HoyoToon).
