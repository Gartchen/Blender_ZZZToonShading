"""Background Blender entry for generating an independent, editable scene."""

import importlib
import json
import os
from pathlib import Path
import sys
import uuid

import bpy


def _set_stage(task_path: Path, message: str):
    try:
        task_path.with_suffix(".stage").write_text(message, encoding="utf8")
    except OSError:
        pass


def main():
    p = Path(sys.argv[-1])
    args = json.loads(p.read_text(encoding="utf8"))
    if "scan_model" in args:
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
            module = importlib.import_module(
                Path(__file__).resolve().parent.name + ".generic_assets"
            )
            bpy.ops.wm.read_factory_settings(use_empty=True)
            result = module.inspect_model(args["scan_model"], args.get("scan_geometry"))
            p.with_suffix(".result").write_text(json.dumps(result), encoding="utf8")
        except Exception as err:
            p.with_suffix(".error").write_text(str(err), encoding="utf8")
            raise
        return
    dest = Path(args["output"])
    parent_commits = bool(args.get("parent_commits", False))
    staging = (
        Path(args["staging"])
        if args.get("staging")
        else dest.with_name(f".{dest.stem}.{uuid.uuid4().hex[:10]}.tmp.blend")
    )
    succeeded = False
    try:
        _set_stage(p, "正在初始化构建环境…")
        package = Path(__file__).resolve().parent
        sys.path.insert(0, str(package.parent))
        addon = importlib.import_module(package.name)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        addon.register()
        scene = bpy.context.scene
        _set_stage(p, "正在导入模型与绑定动作…")
        req = args["request"]
        if req.get("mip_cache_dir"):
            os.environ["ZZZ_MIP_CACHE_DIR"] = str(req["mip_cache_dir"])
        addon.wardrobe.build(
            scene,
            req,
            stage_cb=lambda msg: _set_stage(p, msg),
        )
        scene.render.image_settings.media_type = "VIDEO"
        scene.render.image_settings.file_format = "FFMPEG"
        scene.render.ffmpeg.format = "MPEG4"
        scene.render.ffmpeg.codec = "H264"
        scene.render.ffmpeg.constant_rate_factor = "HIGH"
        scene.render.filepath = "//" + dest.stem + ".mp4"
        # FBX import uses a temporary copy for some embedded images. Actual material
        # inputs reference the supplied texture folder or the installed outfit pack.
        _set_stage(p, "正在保存预览工程…")
        bpy.context.preferences.filepaths.save_version = 0
        if bpy.ops.wm.save_as_mainfile(filepath=str(staging), compress=True) != {
            "FINISHED"
        }:
            raise ValueError("Failed to save preview scene")
        # Certify the immutable staging bytes before publication so cancellation
        # before commit never touches dest.
        _set_stage(p, "正在预热全屏循环缓存…")
        try:
            addon.fullscreen.preview_loops.certify(scene, req, staging)
        except (OSError, ValueError) as error:
            print("Using live idle playback:", error)
        if not parent_commits:
            staging.replace(dest)
        succeeded = True
    except Exception as err:
        p.with_suffix(".error").write_text(str(err), encoding="utf8")
        raise
    finally:
        if not (parent_commits and succeeded):
            staging.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
