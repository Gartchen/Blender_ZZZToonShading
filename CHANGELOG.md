# Changelog

All notable changes to **ZZZ Toon** are documented in this file.

## [0.53.0] - 2026-12-07

### Performance
- **Fast viewport vs. Reference accuracy toggle** (`wardrobe_viewport_mode`, non-animatable):
  - **Fast viewport (default)**: disables `ZZZ_SkinSmooth` viewport subdivision (preserving each user's `show_render` flag and skipping multi-scene shared meshes) and defers CPU hair-shadow rasterization (`0.15 s` debounce, falling back to synchronous updates when multi-window playback spans multiple scenes) during active interactive GUI playback — up to **9–21× faster** frame stepping (`Velina`: `608 ms → 41.5 ms`, `Remielle`: `1,325 ms → 62.5 ms`).
  - **Reference mode / headless / `F12`**: always evaluates synchronously with full accuracy, and now runs **3–6.6× faster** (`Velina`: `608 ms → 91.5 ms`, `Generic Remielle`: `313 ms → 90.0 ms`, `Generic Miyabi`: `184 ms → 61.2 ms`).
- **Bit-exact `stencil_runtime` optimizations**: tight ROI in-place output buffer, conservative reversed-Z `z_min` culling, 2D prefix-sum `active_sat` & `active_mask` pre-filtering, direct `eo.data` mesh reading (avoiding `to_mesh()`), `Image.session_uid`-keyed buffer reuse with automatic pruning, and skipping addon-owned auxiliary layers (`ZZZ_FeaturePass`, `ZZZ_TransparentPass`) when `view_layers[0].use` is enabled. 4K raster dropped from `573.7 ms → 155.0 ms` (`3.7×`, 0 differing channels).
- **Zero-dirty projection uniforms (`native_sampling`)**: IEEE-754 `float32` comparison before writing `ShaderNodeTree` sockets and guarded IDProperty writes (saves `~94.5 ms/frame`). Supports `use_border=True` when `use_crop_to_border=False`.
- **External FP16 ZIP OpenEXR mip atlas cache (`wardrobe_slots.make_atlas`)**: caches derived linear mip chains as `zzz_mip_<sha256>.exr` (hashed from decoded float32 pixels so external and packed sources match) outside `.blend` files, safely recovers cleared atlases on reopen from packed or already-resident (`has_data`) sources strictly inside the user's configured cache directory, supports regex-restricted cleanup, and offers an optional `Pack derived mips` toggle (use Blender's *File → External Data → Pack Resources* for truly self-contained `.blend` sharing).
- **Linear-time UI redraws**: eliminated per-redraw `Path.is_file()` disk checks in `Panel.draw()` and fixed quadratic `ob.users_scene` scan (`2,000` meshes: `99.7 ms → 0.88 ms`).
- **Generalized fullscreen acceleration**: lifted `QUALITY_ROLES` / `initial_loop` gates on `preview_layers` and `preview_hull` with strict safety guards (`_eye_consumers_masked_by_hair`, scene-scoped duplicate `R_LAYERS` handling, muted link/node preservation, active `win.view_layer` cycle guard, recursive `_is_transparent_in_eye_pass`, and `LIVE_SLOT_POLY_LIMIT = 32768`).

### UX & UI
- **One-click folder auto-fill** (`zzz_toon.autofill_wardrobe`) and **Clear slots** (`zzz_toon.clear_wardrobe_slots`) for dedicated outfit presets, recursively matching unambiguous FBX, `.anim` / validated `.json` clips, base textures and optional reference files (aborting with zero writes if truncated or encountering unreadable subdirectories).
- **Redesigned sidebar information architecture**: dynamically splits **Preview & Camera** (expanded on built scenes) from **Build / Rebuild** (expanded on empty/starter scenes), separates **Required base textures** (`CHECKMARK`/`ERROR` badges + zero-I/O readiness summary) from collapsed **Advanced / Reference overrides**, uses Blender's `use_property_split` layout and prominent `scale_y = 1.35` CTAs.
- **Add-on Preferences (`ZZZToonPreferences`)**: persistent default language, camera wheel-zoom toggle (`UNDO` supported), default current-window vs. new-window open, non-intrusive auto-Rendered view on reopen, and mip cache directory/clear controls.
- **Unified single-language localization**: replaced regex substring translation with exact/structured lookup (`wardrobe_language.py`) and removed mixed `中文 / English` labels across preset and Generic panels.
- **Upgraded Generic material slot inspector**: non-blocking background FBX scan (`subprocess.Popen` + Cancel + elapsed timer), compact non-truncated `UIList` rows with status icons and `All / Issues / Shared / Outside` filter pills, and grouped wrapped detail cards.
- **Build progress, cancel & current-window open/overwrite**: live worker stage & elapsed time display, `Cancel build` button, parent-owned atomic publication (unique per-job staging, orphaned-job cleanup, exclusive link/`O_EXCL` create, Win32 `ReplaceFileW` concurrent-save preservation on overwrite), default current-window open (with confirmation whenever `bpy.data.is_dirty`), optional same-role overwrite, and quick Open-here / New-window buttons.
- **Fullscreen preview HUD & hotkeys**: added `Space` (pause/resume), `R` (reset view), `1/2` (full body / close-up), `H` (pin/hide help), and a HiDPI-aware auto-fading bottom-left HUD bar.
- **Reversible showcase controls**: 1-click **Scroll / Solid / Transparent** background (with color picker), **Bloom** toggle, **Outlines** toggle (preserving multi-scene meshes & prior states), and **Render still (F12)**.

### Packaging & Fixes
- Added validated Blender 5.3+ **`zzz_toon/blender_manifest.toml`** for drag-and-drop ZIP installation.
- Preserved `slot_inspector.Observed.reads` by replacing `copy.deepcopy(params)` with `dict(params)` in `material_inputs.py`.
- Keyed background build jobs and inspector viewport snapshots by `Scene.session_uid` instead of raw object references or `as_pointer()`.
- Overhauled bilingual READMEs (above-the-fold Hero banner, `fresh-install.jpg` base vs. reference comparison, compact gallery table, FAQ, lightweight turnaround GIFs), quickstart visual guides, `LICENSE`, `CONTRIBUTING.md`, and GitHub issue templates.

## [0.52.1] - 2026-12-01
- Applied bone corrections for matched idles improving Remielle’s sleeves & wings, Velina’s bow ribbons, and Vivian’s sleeves, back hair & parasol attachments.
- Added per-outfit complete asset checklists (`docs/asset-checklist.*.md`).

## [0.52.0]
- Turned **Generic** into a four-outfit intersection material slot inspector (75 slots verified across Remielle, Velina, Vivian and Miyabi).
- Added 3D orange wireframe slot locator (`zzz_toon.locate_slot`) and bilingual usage/shading guides.

## [0.51.0]
- Froze four-outfit shared shading operations across six Generic material groups (face, eyes, brows, hair, Body 1 and Body 2).

## [0.50.0]
- Introduced Generic six-part shared wardrobe setup with asset-only and capture-assisted paths.

## [0.48.0 – 0.49.1]
- Added Generic FBX workflow, Miyabi eye LUT correction, binary FBX cross-mesh bind recovery, and native face + projected fringe receiver.
