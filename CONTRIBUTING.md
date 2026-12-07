# Contributing to ZZZ Toon

Thanks for your interest in improving **ZZZ Toon**!

## Important rule on game assets

**Never commit, upload, or link to copyrighted game files** (FBX models, `.anim` clips, game textures, `FrameAnalysis` captures, `.npz` vertex dumps derived from game meshes, or `.blend` files containing game assets).  
`tools/package.py` enforces an allowlist on tracked files inside `zzz_toon/`.

## Reporting bugs

Please use the [Bug Report template](.github/ISSUE_TEMPLATE/bug_report.yml) and include:
- Blender version and OS (tested target: Windows x64, Blender 5.3.0)
- Add-on version (`bl_info` / `blender_manifest.toml`)
- Workflow (**Remielle / Velina / Vivian** preset vs. **Generic**)
- Whether you used **Base inputs only** or **Full reference inputs**
- Full console error output or screenshot of the **Material slots** inspector card

## Adding or verifying a new outfit preset

1. **Test in Generic first** using only the model FBX, textures, `.anim`, and (if available) native Material JSONs + a matching wardrobe `FrameAnalysis` folder.
2. **Audit every slot** in the Material Slot Inspector. Record which slots map cleanly to the six shared parts (`face`, `eye`, `brow`, `hair`, `body1`, `body2`) and which contain out-of-scope effects (sheer cloth, weapons, wings, extra overlay textures, dual-sided UVs).
3. **Prepare public-safe JSON definitions only** under `zzz_toon/wardrobe_data/<Outfit>/` and `zzz_toon/preview_data/<Outfit>/preview.json`, following existing presets (`geometry.json`, `render_look.json`, `dynamics.json`, `face_outline.json`, `attachments.json`, `slots.json`).
4. **Verify**:
   - Run `ruff check --select E9,F,B --ignore B905 zzz_toon/`
   - Validate the manifest: `blender --command extension validate zzz_toon`
   - Build a clean package: `python tools/package.py /tmp/zzz_toon_test.zip`
   - Verify no regression on existing presets (`Remielle`, `Velina`, `Vivian`) in both **Fast viewport** and **Reference** / `F12` render modes.
5. **Follow project invariants** documented in [`AGENTS.md`](AGENTS.md).
