# Your First Character Preview

[简体中文](quickstart.zh-CN.md) · [Project Overview](../README.md) · [Asset Checklist](asset-checklist.en.md)

Want to inspect a character in Blender just like *Zenless Zone Zero*’s outfit preview screen? Point **Auto-fill from folder…** at your character files and click **Build and open preview**.

![4-step quickstart workflow and fullscreen preview shortcuts](media/quickstart-guide-en.jpg)

## Which mode should I pick first?

| Goal | Select in ZZZ Toon | What you need |
| :--- | :--- | :--- |
| Preview **Remielle, Velina, or Vivian**’s verified outfit | Pick the character name directly (calibrated lighting, framing & bone fixes). | Matching FBX, base textures & idle `.anim` ([Asset checklist](asset-checklist.en.md)) |
| Inspect material slots on any FBX / preview shared shading | Pick **Generic** (tested with Miyabi’s default outfit). | Just an FBX is enough for 3D slot highlighting |

> Neither the add-on nor the [starter projects](../examples) include copyrighted game assets. You supply your own exported FBX, textures and idle animation.

---

## Step 1: Install in Blender 5.3+

1. Download `zzz_toon-*.zip` from [Releases](https://github.com/Gartchen/Blender_ZZZToonShading/releases/latest) — **do not unzip**.
2. **Recommended (drag & drop):** Drag the ZIP directly onto the Blender 5.3 window (`blender_manifest.toml` is bundled).  
   *Legacy method:* Go to **Edit → Preferences → Add-ons → Install from Disk…**, pick the ZIP, and enable **ZZZ Toon**. Restart Blender when upgrading from an older version.
3. Hover over the **3D Viewport**, press **`N`**, open the **ZZZ Toon** tab, and choose **English** (saved globally in Add-on Preferences). Click the gear icon (⚙) in the top-right corner to configure wheel zoom, default open behavior, and the FP16 EXR mip cache folder.

---

## Step 2: Auto-fill files and build

Using **Remielle** as an example (substitute Velina or Vivian’s files as needed):

1. Under **Build outfit preview → Character**, select **Remielle** (already selected in the [starter `.blend`](../examples)).
2. Click **Auto-fill from folder…** and choose the folder containing your character files. The add-on recursively matches the FBX, idle `.anim`, and base textures, safely skipping ambiguous duplicates.
3. Confirm green checkmarks across **Required base textures** and the readiness badge above the build button (e.g. `Base inputs ready (26/26)`). Leave **Advanced / Reference overrides** collapsed for your first build.
4. *(Optional)* Set **Output folder**, **Overwrite previous file**, or **Open in new window**. By default, the built project opens right in the current window (if you have unsaved edits in an unrelated `.blend`, the add-on keeps your file safe and shows an Open button instead).
5. Click **Build and open preview**. The sidebar shows live build stage + elapsed seconds and a **Cancel (×)** button.

---

## Step 3: Preview, fullscreen hotkeys & showcase controls

When a generated preview scene is open, the sidebar automatically enters **preview-first layout** (**Preview & Camera** open, **Rebuild** collapsed):

- **Viewport mode (`Fast viewport` / `Reference`):** Defaults to **Fast viewport** (disables viewport `ZZZ_SkinSmooth` and defers CPU hair-shadow raster while playing/scrubbing). Switch to **Reference** for exact per-frame viewport parity. **`F12` still/animation renders always use full reference accuracy.**
- **Showcase strip:**
  - **BG:** Toggle `Scroll` (animated artwork), `Solid` (custom color swatch), or `Alpha` (transparent PNG backdrop preserving bloom).
  - **Bloom / Outlines:** Instant reversible toggles for inspection.
  - **Render still (F12):** Renders the current frame at full accuracy (`Alt+S` to save from the render window). For video, use **Render → Render Animation**.
- **Fullscreen preview hotkeys** (a bottom-left HUD hint bar fades out automatically after 4 seconds):

| Input | Action |
| :--- | :--- |
| **LMB Drag (left/right, up/down)** | Turn character / adjust camera height |
| **Mouse Wheel** | Smooth full-body ↔ close-up zoom |
| **`Space`** | Pause / resume idle animation |
| **`R`** | Reset yaw, height and zoom |
| **`1` / `2`** | Jump to full body / close-up |
| **`H`** | Pin or hide the HUD help bar |
| **`Esc`** | Exit fullscreen preview |

> Want standard camera-frame scrolling instead of zoom? Click the ⚙ button in the panel header and uncheck **Wheel zoom in camera view**.

---

## Just locating where a material sits on the mesh?

1. Select **Generic**, pick the main FBX, and click **Read FBX slots** (runs asynchronously in the background with a Cancel button).
2. In **Material slots**, filter by **All / Issues / Shared / Outside** or search by name.
3. Click the magnifier icon beside any slot to highlight those polygons in orange wireframe in 3D. Click **Clear highlight** when done.

![The magnifier highlights the faces on Vivian that belong to the selected slot](media/generic-slot-inspector.jpg)

Further reading: [File & material inspection guide](inputs.en.md) · [Generic scope & preset design](generic-scope.en.md) · [Illustrated shading guide](shading.en.md).
