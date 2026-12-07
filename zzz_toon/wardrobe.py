"""Configure an animated outfit preview in its own Blender project."""

import ctypes
import json
import hashlib
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

import bpy
import numpy as np
from mathutils import Matrix, Vector
from bpy.props import IntProperty

from . import (
    anim,
    character,
    clip_io,
    native_sampling,
    preferences,
    preview,
    wardrobe_language,
    wardrobe_page,
    stencil_runtime,
    wardrobe_slots,
)

DATA = Path(__file__).with_name("wardrobe_data")
ROLES = wardrobe_slots.ROLES
KEY = "zzz_wardrobe_camera"
KEYMAPS = []
_pending = {}
_pending_viewport_modes = set()
_jobs = []


def _job_scene(job):
    if not hasattr(bpy.types.Scene, "zzz_toon"):
        return None
    uid = job[3]
    return next((sc for sc in bpy.data.scenes if sc.session_uid == uid), None)


def _is_shared_object(ob):
    return len(bpy.data.scenes) > 1 and len(ob.users_scene) > 1


def _tag_scene_view3d_redraw(scene):
    wm = getattr(bpy.context, "window_manager", None)
    if not wm:
        return
    for win in wm.windows:
        if win.scene == scene and win.screen:
            for area in win.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()


def apply_viewport_mode(scene, *, refresh_stencil=True):
    mode = getattr(scene.zzz_toon, "wardrobe_viewport_mode", "FAST")
    ref = mode == "REFERENCE"
    skipped_shared = 0
    changed = False
    for ob in scene.objects:
        if ob.type != "MESH":
            continue
        mod = ob.modifiers.get("ZZZ_SkinSmooth")
        if mod is None:
            continue
        # show_viewport lives on the Object modifier; avoid mutating meshes shared across scenes.
        if _is_shared_object(ob):
            skipped_shared += 1
            continue
        if mod.show_viewport != ref:
            mod.show_viewport = ref
            changed = True
    if refresh_stencil and (ref or changed) and stencil_runtime.KEY in scene:
        stencil_runtime._handler(scene)
    return skipped_shared


def flush_viewport_mode(scene, *, refresh_stencil=True):
    if not scene:
        return False
    uid = scene.session_uid
    if uid not in _pending_viewport_modes:
        return False
    _pending_viewport_modes.discard(uid)
    apply_viewport_mode(scene, refresh_stencil=refresh_stencil)
    _tag_scene_view3d_redraw(scene)
    return True


def set_viewport_mode(settings, context):
    scene = settings.id_data
    from .fullscreen import active_for

    if active_for(scene):
        _pending_viewport_modes.add(scene.session_uid)
        return
    _pending_viewport_modes.discard(scene.session_uid)
    apply_viewport_mode(scene)
    _tag_scene_view3d_redraw(scene)


def has_active_viewport_smooth(scene):
    return any(
        ob.type == "MESH"
        and (mod := ob.modifiers.get("ZZZ_SkinSmooth")) is not None
        and mod.show_viewport
        and not _is_shared_object(ob)
        for ob in scene.objects
    )


class ZZZ_OT_apply_viewport_mode(bpy.types.Operator):
    bl_idname = "zzz_toon.apply_viewport_mode"
    bl_label = "关闭视口细分以加速"
    bl_description = "关闭 ZZZ_SkinSmooth 视口细分（保留原渲染开关不变）"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def description(cls, context, properties):
        from .wardrobe_language import text

        return text(context.scene.zzz_toon, cls.bl_description)

    def execute(self, context):
        from .fullscreen import active_for

        if active_for(context.scene):
            _pending_viewport_modes.add(context.scene.session_uid)
            return {"FINISHED"}
        _pending_viewport_modes.discard(context.scene.session_uid)
        skipped = apply_viewport_mode(context.scene)
        _tag_scene_view3d_redraw(context.scene)
        if skipped:
            self.report({"INFO"}, f"Skipped {skipped} multi-scene shared mesh(es)")
        return {"FINISHED"}


def _receiver_refresh():
    now = time.monotonic()
    for name, when in list(_pending.items()):
        if now >= when:
            scene = bpy.data.scenes.get(name)
            if scene and scene == bpy.context.scene:
                bpy.context.view_layer.update()
                if scene.get("zzz_sampling_uniform_group"):
                    native_sampling._update(scene)
                if stencil_runtime.KEY in scene:
                    stencil_runtime._handler(scene)
            _pending.pop(name, None)
    return 0.08 if _pending else None


def locate(settings):
    from . import generic_assets

    if wardrobe_slots.input_role(settings) == generic_assets.ROLE:
        return generic_assets.request(settings)
    return wardrobe_slots.request(settings)


def apply_material_look(scene, role):
    path = DATA / role / "render_look.json"
    if not path.is_file():
        return
    look = json.loads(path.read_text(encoding="utf8"))
    for name, multiplier in look["linear_material_rgb"].items():
        material = bpy.data.materials[name]
        tree = material.node_tree
        (emission,) = [node for node in tree.nodes if node.type == "EMISSION"]
        color = emission.inputs["Color"]
        source = color.links[0].from_socket
        tint = tree.nodes.new("ShaderNodeVectorMath")
        tint.label = "Wardrobe · video-matched material color"
        tint.operation = "MULTIPLY"
        tint.inputs[1].default_value = multiplier
        tint.location = (emission.location.x - 190, emission.location.y - 90)
        tree.links.new(source, tint.inputs[0])
        tree.links.new(tint.outputs["Vector"], color)
    scene["zzz_wardrobe_render_revision"] = look["revision"]


def camera_stops(camera, role):
    limits = json.loads(camera[KEY])
    if role == "Vivian":
        # The close recording measures 3.3% greater scale and more headroom.
        # At the far stop leave clearance for the canopy and shoes during turns.
        limits["near"]["lens"] *= 1.033
        limits["near"]["shift_y"] += 0.040
        limits["far"]["lens"] *= 1.02
        limits["far"]["shift_y"] -= 0.004
    return limits


def asset_signature(objects):
    """Verify a re-export against the data the stored mesh/material profiles address."""
    result = {}
    for ob in objects:
        if ob.type not in ("MESH", "ARMATURE"):
            continue
        digest = hashlib.sha256()

        def numbers(array):
            a = np.asarray(array)
            if a.dtype.kind == "f":
                a = np.rint(a * 100000)
            digest.update(a.astype("<i8").tobytes())

        def name(value):
            digest.update(value.encode("utf8") + b"\0")

        numbers(ob.matrix_world)
        if ob.type == "ARMATURE":
            for b in sorted(ob.data.bones, key=lambda b: b.name):
                name(b.name)
                name(b.parent.name if b.parent else "")
                numbers(b.matrix_local)
        else:
            me = ob.data
            for seq, field, width, kind in (
                (me.vertices, "co", 3, "f"),
                (me.loops, "vertex_index", 1, "i"),
                (me.polygons, "material_index", 1, "i"),
                (me.corner_normals, "vector", 3, "f"),
            ):
                data = np.empty(len(seq) * width, kind)
                seq.foreach_get(field, data)
                numbers(data)
            for material in me.materials:
                name(material.name if material else "")
            for layer in me.uv_layers:
                name(layer.name)
                uv = np.empty(len(layer.data) * 2, "f")
                layer.data.foreach_get("uv", uv)
                numbers(uv)
            for layer in me.color_attributes:
                name(layer.name)
                colors = np.empty(len(layer.data) * 4, "f")
                layer.data.foreach_get("color", colors)
                numbers(colors)
            groups = {g.index: g.name for g in ob.vertex_groups}
            for v in me.vertices:
                weights = sorted((groups[g.group], g.weight) for g in v.groups)
                numbers(len(weights))
                for group, weight in weights:
                    name(group)
                    numbers(weight)
        result[ob.name] = digest.hexdigest()
    return result


def set_zoom(settings, context):
    scene = settings.id_data
    from .fullscreen import active_for

    session = active_for(scene)
    if session:
        if not session.closed:
            if session.playback:
                session.playback.invalidate()
            session.camera()
        return
    cam = scene.camera
    if not cam or KEY not in cam:
        return
    bounds = camera_stops(cam, settings.wardrobe_role)
    t = settings.wardrobe_zoom
    far, near = bounds["far"], bounds["near"]
    cam.matrix_world = Matrix(far["world"]).lerp(Matrix(near["world"]), t)
    for key in ("lens", "shift_x", "shift_y"):
        setattr(cam.data, key, far[key] + t * (near[key] - far[key]))
    from .preview_layers import QUALITY_ROLES

    if settings.wardrobe_role in QUALITY_ROLES:
        axis = bounds.get("focus_axis")
        if axis is None:
            rig = next(
                (
                    ob
                    for ob in scene.objects
                    if ob.type == "ARMATURE" and ob.pose.bones.get("Bip001 Head")
                ),
                None,
            )
            if rig:
                origin = rig.matrix_world @ rig.pose.bones["Bip001 Head"].head
                axis = (origin.x, origin.y)
        if axis:
            lo, hi = bounds["bounds"]
            height = (lo[2] + hi[2]) * 0.5 * (1 - t) + (hi[2] - 0.12) * t
            focus = cam.matrix_world.inverted() @ Vector((*axis, height))
            cam.data.shift_x = (
                cam.data.lens / cam.data.sensor_width * focus.x / max(0.01, -focus.z)
            )
    # Apply every input event to the camera immediately. Coalesce costly
    # dependency-graph evaluations while scrolling; each render refreshes both.
    sampling = scene.get("zzz_sampling_uniform_group")
    if bpy.app.background:
        if sampling:
            native_sampling._update(scene)
    elif sampling or stencil_runtime.KEY in scene:
        _pending[scene.name] = time.monotonic() + 0.12
        if not bpy.app.timers.is_registered(_receiver_refresh):
            bpy.app.timers.register(_receiver_refresh, first_interval=0.12)
    if context and context.screen:
        for area in context.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def bounds(scene, meshes):
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    for frame in np.linspace(scene.frame_start, scene.frame_end, 9).astype(int):
        scene.frame_set(int(frame))
        dg = bpy.context.evaluated_depsgraph_get()
        for obj in meshes:
            if obj.hide_render or not obj.visible_camera:
                continue
            ev = obj.evaluated_get(dg)
            coords = np.empty(len(ev.data.vertices) * 3, "f")
            ev.data.vertices.foreach_get("co", coords)
            if coords.size:
                m = np.asarray(ev.matrix_world)
                world = coords.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
                lo = np.minimum(lo, world.min(axis=0))
                hi = np.maximum(hi, world.max(axis=0))
    scene.frame_set(scene.frame_start)
    if not np.isfinite([lo, hi]).all() or hi[2] - lo[2] < 0.1:
        raise ValueError("No visible animated character geometry")
    return lo, hi


def zoom_limits(scene, meshes, role, page):
    lo, hi = bounds(scene, meshes)
    center = (lo + hi) / 2
    near = page["models"][role].get("near")
    if near is None:
        # Vivian has a measured full-body capture; a close recording is not available.
        # Frame her animated head at the same head-to-frame scale as the two video closeups.
        other = page["models"]["Velina"]["near"]
        rig = next(o for o in scene.objects if o.type == "ARMATURE")
        head = rig.matrix_world @ rig.pose.bones["Bip001 Head"].head
        m = Matrix.Rotation(math.pi / 2, 4, "X")
        m.translation = (head.x, head.y - 2.35, head.z - 0.055)
        near = dict(
            world=[list(v) for v in m], lens=other["lens"], shift_x=0.0, shift_y=0.0
        )
    # The far stop fits the animated outfit including accessories, in a UI-free 16:9 frame.
    lens = near["lens"]
    distance = max((hi[0] - lo[0]), (hi[2] - lo[2]) * 16 / 9) * 1.055 * lens / 36
    m = Matrix.Rotation(math.pi / 2, 4, "X")
    m.translation = (center[0], lo[1] - distance, center[2])
    far = dict(world=[list(v) for v in m], lens=lens, shift_x=0.0, shift_y=0.0)
    limits = dict(far=far, near=near, bounds=[lo.tolist(), hi.tolist()])
    if role in ("Remielle", "Velina"):
        rig = next(
            (
                ob
                for ob in scene.objects
                if ob.type == "ARMATURE" and ob.pose.bones.get("Bip001 Head")
            ),
            None,
        )
        if rig:
            head = rig.matrix_world @ rig.pose.bones["Bip001 Head"].head
            limits["focus_axis"] = [head.x, head.y]
    return limits


def setup_view(screens=None):
    for screen in screens if screens is not None else bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                view = area.spaces.active
                view.region_3d.view_perspective = "CAMERA"
                view.region_3d.view_camera_offset = (0, 0)
                view.region_3d.view_camera_zoom = 27
                view.overlay.show_overlays = False
                view.shading.type = "RENDERED"
                view.shading.use_compositor = "CAMERA"


def _open_view():
    prefs = preferences.get_prefs()
    if prefs is not None and not prefs.auto_setup_view:
        return None
    for win in bpy.context.window_manager.windows:
        if not win.scene or not win.scene.get("zzz_wardrobe"):
            continue
        if win.scene.pop("zzz_wardrobe_fresh_open", False):
            setup_view([win.screen])
            continue
        # Respect user layout edits on reopened projects; only restore Rendered
        # shading on camera viewports that Blender reset to Solid on load.
        for area in win.screen.areas:
            if area.type != "VIEW_3D":
                continue
            view = area.spaces.active
            if (
                view.region_3d.view_perspective == "CAMERA"
                and view.shading.type == "SOLID"
            ):
                view.shading.type = "RENDERED"
                view.shading.use_compositor = "CAMERA"
    return None


@bpy.app.handlers.persistent
def _load_view(*_):
    prefs = preferences.get_prefs()
    pref_lang = prefs.language if prefs is not None else "ZH"
    for scene in bpy.data.scenes:
        props = getattr(scene, "zzz_toon", None)
        if props is None:
            continue
        wardrobe_slots.legacy(props)
        if (
            not props.is_property_set("wardrobe_language")
            and props.wardrobe_language != pref_lang
        ):
            props.wardrobe_language = pref_lang
        if (
            prefs is not None
            and not props.is_property_set("wardrobe_open_new_window")
            and props.wardrobe_open_new_window != prefs.open_in_new_window
        ):
            props.wardrobe_open_new_window = prefs.open_in_new_window
    wardrobe_slots.restore_missing_mips()
    # Blender opens a saved Rendered viewport in Solid mode by default.
    if not bpy.app.background and not bpy.app.timers.is_registered(_open_view):
        bpy.app.timers.register(_open_view, first_interval=0.3)


def build(scene, request, *, stage_cb=None):
    from . import _apply, generic_assets, generic_preview

    if request["role"] == generic_assets.ROLE:
        result = generic_preview.build(scene, request)
        scene["zzz_wardrobe_fresh_open"] = True
        return result
    role = request["role"]
    source, action = map(Path, (request["model"], request["clip"]))
    bg = Path(request["background"]) if request.get("background") else None
    index = preview._load(preview.DATA / "index.json", require_files=False)
    spec = index["outfits"][role]
    verified_file = preview.digest(source) == spec["fbx"]
    if isinstance(request["textures"], str):
        folder = Path(request["textures"])
        request = dict(
            request,
            textures={
                s.name: str(s.default or folder / s.name)
                for s in wardrobe_slots.slots(role)
                if s.prop.startswith("tex_")
            },
        )
    clip = clip_io.load(action)
    if (
        clip.get("name", "").startswith("Avatar_")
        and role.lower() not in clip["name"].lower()
    ):
        raise ValueError("动画与所选角色不匹配：" + clip["name"])
    page = json.loads((DATA / "page.json").read_text(encoding="utf8"))
    cfg = preview._load(preview.DATA / role / "preview.json", require_files=False)
    wardrobe_slots.configure_inputs(role, cfg, request)
    extra = request.get("extras", {})
    aux = Path(extra.get("uv", DATA / role / "uv.fbx")) if spec["uv"] else None
    if aux and not aux.is_file():
        aux = None
    props = scene.zzz_toon
    wardrobe_slots.save_inputs(props, request)
    props.preview_pose = False
    props.skin_smooth = any(
        "ZZZ_SkinSmooth" in o["modifiers"] for o in cfg["stage"]["objects"].values()
    )
    props.fbx = str(source)
    props.fbx_uv = str(aux or "")
    props.mat_dir = str(DATA / role / "Materials")
    scene.name = role + " · 服装预览"
    character.setup_scene(scene)
    objects = character.import_fbx(str(source), str(aux) if aux else None)
    if not verified_file:
        reference = json.loads(
            (DATA / role / "geometry.json").read_text(encoding="utf8")
        )
        if asset_signature(objects) != reference:
            raise ValueError("模型的骨架、蒙皮、网格或材质槽与所选服装不匹配：" + role)
    from .fbx_support import recover
    from .public_inputs import resolve_support

    generated = recover(source, spec["fbx"], objects, cfg) if verified_file else []
    availability = resolve_support(cfg, index["common"], request, generated)
    scene["zzz_local_inputs"] = json.dumps(availability, ensure_ascii=False)
    (arm,) = [o for o in objects if o.type == "ARMATURE"]
    stage = cfg["stage"]
    # The reference camera and lighting are in the registered preview world.
    # Apply the outfit placement while leaving its local bones to the supplied action.
    placement = Matrix.Identity(4)
    registered = page["models"][role].get("idle_placement")
    clip_hash = clip_io.curve_signature(clip)
    if registered and clip_hash == registered["curve_hash"]:
        placement = Matrix(registered["world"])
    arm.matrix_world = placement @ Matrix(stage["rig_world"])
    bpy.context.view_layer.update()
    for obj in objects:
        if obj.name in stage["objects"]:
            obj.matrix_world = placement @ Matrix(stage["objects"][obj.name]["world"])
    bpy.context.view_layer.update()
    choice = dict(
        outfit=role,
        status="Animated outfit preview: " + role,
        common=index["common"],
        config=cfg,
    )
    paths = dict(
        tex="",
        mats=props.mat_dir,
        fbx=source,
        uv=aux,
        frame=None,
        preview=choice,
        fresh=True,
        page="",
        page_status=None,
        page_light=None,
        registration=None,
    )
    preview.camera(scene, cfg["stage"])
    # Prepare the rest rig for a user-supplied action; static capture vertices do not follow it.
    _apply(bpy.context, objects, None, paths)
    apply_material_look(scene, role)
    for light in scene.objects:
        if light.type == "LIGHT":
            row = stage["lights"].get(preview._light_name(light))
            if row:
                if preview._light_name(light) == "ZZZ_HairShadowLight":
                    # This light tests screen-space hair visibility only. The
                    # receiver shader normalizes by camera distance and N.V.
                    light.parent = scene.camera
                    light.matrix_parent_inverse = Matrix.Identity(4)
                    light.matrix_basis = Matrix.Identity(4)
                else:
                    light.parent = None
                    light.matrix_world = Matrix(row["world"])
                light.data.energy = row["energy"]
                light.data.color = row["color"]
    bone_count, shapes = anim.apply_clip(
        arm, clip, action_name=role + " · " + action.stem
    )
    if not bone_count:
        raise ValueError("待机动画没有绑定到所选模型的骨架")
    scene.render.fps, scene.render.fps_base = 60, 1
    scene.sync_mode = "FRAME_DROP"
    scene.frame_start = 1
    scene.frame_end = max(1, round(60 * clip["stop"]))
    from . import wardrobe_attachments, wardrobe_dynamics

    wardrobe_dynamics.bake(scene, arm, clip, role, stage)
    wardrobe_attachments.bake(scene, arm, role, clip_hash)
    scene.render.resolution_x, scene.render.resolution_y = 1920, 1080
    scene.render.resolution_percentage = 100
    scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1
    scene.render.film_transparent = True
    meshes = [scene.objects[name] for name in stage["objects"]]
    # A screen-space receiver raster cannot affect mesh extents. Recompute it
    # once the real camera and resolution are in place.
    receiver = scene.pop(stencil_runtime.KEY, None)
    try:
        limits = zoom_limits(scene, meshes, role, page)
    finally:
        if receiver is not None:
            scene[stencil_runtime.KEY] = receiver
    cam = scene.camera
    cam.name = "服装预览相机"
    cam.data.sensor_fit = "HORIZONTAL"
    cam.data.sensor_width = 36
    cam.data.passepartout_alpha = 1
    cam[KEY] = json.dumps(limits)
    from . import wardrobe_face

    if stage_cb is not None:
        stage_cb("正在重建材质与派生贴图…")
    wardrobe_face.apply(scene, role)
    apply_viewport_mode(scene, refresh_stencil=False)
    props.wardrobe_zoom = 0.0
    scene.frame_set(1)
    if stencil_runtime.KEY in scene and (
        not bpy.app.background
        or stencil_runtime._frame_handler not in bpy.app.handlers.frame_change_post
    ):
        stencil_runtime._handler(scene)
    wardrobe_page.attach(scene, DATA, page, role, bg, extra)
    scene["zzz_wardrobe"] = json.dumps(
        dict(
            role=role,
            clip=str(action),
            bones=bone_count,
            shape_curves=shapes,
            frames=scene.frame_end,
            background=str(bg or "Layered wardrobe page"),
            camera=limits,
        ),
        ensure_ascii=False,
    )
    scene["zzz_wardrobe_fresh_open"] = True
    setup_view()


class ZZZ_OT_wardrobe_zoom(bpy.types.Operator):
    bl_idname = "zzz_toon.wardrobe_wheel"
    bl_label = "服装预览相机推拉"
    bl_options = {"UNDO"}
    direction: IntProperty(default=1, options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        prefs = preferences.get_prefs()
        if prefs is not None and not prefs.scroll_zoom:
            return False
        space = context.space_data
        return (
            space
            and space.type == "VIEW_3D"
            and space.region_3d.view_perspective == "CAMERA"
            and context.scene.camera
            and KEY in context.scene.camera
        )

    def execute(self, context):
        props = context.scene.zzz_toon
        props.wardrobe_zoom = max(
            0.0, min(1.0, props.wardrobe_zoom + self.direction * 0.05)
        )
        return {"FINISHED"}


def active_job_info(scene):
    """Return (stage_message, elapsed_seconds) if a preview build runs for scene."""
    if not scene:
        return None
    uid = scene.session_uid
    for job in _jobs:
        if job[3] == uid:
            started = job[4] if len(job) > 4 else time.monotonic()
            stage_file = Path(job[1].name) / "request.stage"
            stage = "正在配置角色、待机与滚动背景…"
            if len(job) > 6 and job[6]:
                stage = job[6]
            elif stage_file.is_file():
                try:
                    stage = stage_file.read_text(encoding="utf8").strip() or stage
                except OSError:
                    pass
            return stage, max(0.0, time.monotonic() - started)
    return None


def _file_stamp(path: Path):
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size, st.st_ino)


def _link_exclusive(staging: Path, dest: Path):
    """Publish staging to dest strictly when dest does not yet exist."""
    try:
        os.link(staging, dest)
    except FileExistsError:
        raise
    except OSError:
        # Fallback for filesystems without hard links (e.g. FAT32/exFAT): O_EXCL claim.
        fd = os.open(dest, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        try:
            with staging.open("rb") as src, os.fdopen(fd, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
        except BaseException:
            dest.unlink(missing_ok=True)
            raise
    staging.unlink(missing_ok=True)


def _publish_unique(staging: Path, stem: str, parent: Path, tag="built"):
    """Atomically publish staging to a fresh unique sibling .blend path."""
    for _ in range(16):
        alt = parent / f"{stem}_{tag}_{uuid.uuid4().hex[:6]}.blend"
        try:
            _link_exclusive(staging, alt)
            return alt
        except FileExistsError:
            continue
    raise OSError("Could not allocate a unique preview output path")


def _replace_with_backup_win32(filename: Path, staging: Path, backup: Path):
    """Use Win32 ReplaceFileW so any displaced target is preserved atomically in backup."""
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    fn = kernel32.ReplaceFileW
    fn.argtypes = (
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.LPVOID,
    )
    fn.restype = wintypes.BOOL
    # REPLACEFILE_IGNORE_MERGE_ERRORS (0x2) | REPLACEFILE_IGNORE_ACL_ERRORS (0x4)
    return bool(fn(str(filename), str(staging), str(backup), 0x6, None, None))


def _terminate_job(job):
    process, tmp, _filename = job[:3]
    staging = job[8] if len(job) > 8 else None
    try:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    finally:
        tmp.cleanup()
        if staging is not None:
            Path(staging).unlink(missing_ok=True)


def _should_open_in_current_window(_scene, _filename: Path):
    # Never replace a dirty Blender file without an explicit user open action.
    return not bpy.data.is_dirty


def _publish_staging(staging: Path, filename: Path, launch_stamp):
    """Single-owner commit without silent loss of concurrent external saves.

    Returns ``(final_path, diverted, preserved_backup)`` where:
    - ``launch_stamp is None`` uses atomic exclusive creation (never overwrites).
    - ``launch_stamp is not None`` verifies via Win32 ``ReplaceFileW`` backup swap so a
      racing external process's completed save is preserved in ``preserved_backup`` instead
      of deleted; on platforms without atomic backup swap, publishes to a unique sibling.
    """
    if launch_stamp is None:
        try:
            _link_exclusive(staging, filename)
            return filename, False, None
        except FileExistsError:
            alt = _publish_unique(staging, filename.stem, filename.parent)
            return alt, True, None

    if _file_stamp(filename) != launch_stamp:
        alt = _publish_unique(staging, filename.stem, filename.parent)
        return alt, True, None

    if sys.platform == "win32":
        backup = filename.with_name(
            f".{filename.stem}.prev_{uuid.uuid4().hex[:8]}.blend"
        )
        if _replace_with_backup_win32(filename, staging, backup):
            if _file_stamp(backup) == launch_stamp:
                backup.unlink(missing_ok=True)
                return filename, False, None
            # Another process completed a save right before ReplaceFileW: preserve it!
            try:
                preserved = _publish_unique(
                    backup, filename.stem, filename.parent, tag="concurrent_save"
                )
            except OSError:
                preserved = backup
            return filename, True, preserved

    # Exclusive replacement could not be guaranteed; publish safely to a unique path.
    alt = _publish_unique(staging, filename.stem, filename.parent)
    return alt, True, None


def _finish_job(job, scene):
    process, tmp, filename = job[:3]
    open_new_window = bool(job[5]) if len(job) > 5 else False
    staging = Path(job[8]) if len(job) > 8 and job[8] is not None else None
    launch_stamp = job[9] if len(job) > 9 else None
    request = Path(tmp.name) / "request.json"
    saved_to_alt = False
    preserved_backup = None
    try:
        # Never publish after the originating scene has been closed or deleted.
        if scene is None:
            return
        ready = staging.is_file() if staging is not None else filename.is_file()
        if process.returncode or not ready:
            error = request.with_suffix(".error")
            if error.is_file():
                raise ValueError(error.read_text(encoding="utf8"))
            raise ValueError(
                (Path(tmp.name) / "worker.log").read_text(
                    encoding="utf8", errors="replace"
                )[-600:]
            )
        if staging is not None:
            filename, saved_to_alt, preserved_backup = _publish_staging(
                staging, filename, launch_stamp
            )
        scene.zzz_toon.wardrobe_result = str(filename)
        if preserved_backup is not None:
            scene.zzz_toon.wardrobe_status = wardrobe_language.pick(
                scene.zzz_toon,
                f"检测到外部并发保存，原保存副本已保留为：{preserved_backup.name}",
                f"Concurrent save detected; previous saved file preserved as {preserved_backup.name}",
            )
        elif saved_to_alt:
            scene.zzz_toon.wardrobe_status = wardrobe_language.pick(
                scene.zzz_toon,
                f"目标文件在构建期间被修改或无法独占覆盖，已另存为：{filename.name}",
                f"Target changed or could not be exclusively replaced; saved preview as {filename.name}",
            )
        else:
            scene.zzz_toon.wardrobe_status = ""
        if not bpy.app.background:
            if open_new_window:
                subprocess.Popen(
                    [bpy.app.binary_path, "--addons", __package__, str(filename)]
                )
            elif not saved_to_alt and _should_open_in_current_window(scene, filename):
                try:
                    bpy.ops.wm.open_mainfile(filepath=str(filename))
                except RuntimeError:
                    scene.zzz_toon.wardrobe_status = wardrobe_language.pick(
                        scene.zzz_toon,
                        "已生成预览工程，请点击下方按钮打开。",
                        "Preview built. Click the button below to open it.",
                    )
            elif not saved_to_alt:
                scene.zzz_toon.wardrobe_status = wardrobe_language.pick(
                    scene.zzz_toon,
                    "已生成（当前工程有未保存修改，请先保存或点击下方按钮打开）。",
                    "Built (current file has unsaved edits; save first or click Open below).",
                )
    finally:
        tmp.cleanup()
        if staging is not None:
            staging.unlink(missing_ok=True)


def _poll_jobs():
    changed = False
    now = time.monotonic()
    for job in list(_jobs):
        scene = _job_scene(job)
        if scene is None:
            _jobs.remove(job)
            _terminate_job(job)
            changed = True
            continue
        if job[0].poll() is None:
            # Refresh cached stage text outside Panel.draw() so redraw stays I/O-free.
            stage_file = Path(job[1].name) / "request.stage"
            try:
                if stage_file.is_file():
                    new_stage = stage_file.read_text(encoding="utf8").strip()
                    if new_stage and len(job) > 6 and job[6] != new_stage:
                        job[6] = new_stage
                        changed = True
            except OSError:
                pass
            if len(job) > 7 and int(now - job[4]) != job[7]:
                job[7] = int(now - job[4])
                changed = True
            continue
        _jobs.remove(job)
        changed = True
        try:
            _finish_job(job, scene)
        except (OSError, ValueError, ReferenceError) as err:
            try:
                scene.zzz_toon.wardrobe_status = str(err)
            except ReferenceError:
                pass
            print("ZZZ preview:", err)
    if changed:
        wm = getattr(bpy.context, "window_manager", None)
        for window in wm.windows if wm else ():
            if not window.screen:
                continue
            for area in window.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()
    return 0.5 if _jobs else None


class ZZZ_OT_cancel_wardrobe(bpy.types.Operator):
    bl_idname = "zzz_toon.cancel_wardrobe"
    bl_label = "取消构建"
    bl_description = "中止当前正在进行的后台预览工程构建"

    @classmethod
    def description(cls, context, _properties):
        s = (
            getattr(context.scene, "zzz_toon", None)
            if context and context.scene
            else None
        )
        return wardrobe_language.pick(
            s, "中止当前正在进行的后台预览工程构建", "Cancel the running preview build"
        )

    def execute(self, context):
        uid = context.scene.session_uid
        matches = [job for job in _jobs if job[3] == uid]
        if not matches:
            return {"CANCELLED"}
        # Parent owns publication; removing from _jobs and terminating guarantees dest is untouched.
        for job in matches:
            _jobs.remove(job)
            _terminate_job(job)
        props = context.scene.zzz_toon
        props.wardrobe_status = "构建已取消"
        msg = wardrobe_language.text(props, "构建已取消")
        _tag_scene_view3d_redraw(context.scene)
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class ZZZ_OT_open_generated_preview(bpy.types.Operator):
    bl_idname = "zzz_toon.open_generated_preview"
    bl_label = "打开生成的工程"
    bl_description = "打开最近一次生成的服装预览 .blend 工程"
    new_window: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE"})

    @classmethod
    def description(cls, context, _properties):
        s = (
            getattr(context.scene, "zzz_toon", None)
            if context and context.scene
            else None
        )
        return wardrobe_language.pick(
            s,
            "打开最近一次生成的服装预览 .blend 工程",
            "Open the most recently generated outfit preview .blend file",
        )

    def invoke(self, context, event):
        if not self.new_window and bpy.data.is_dirty:
            return context.window_manager.invoke_confirm(self, event)
        return self.execute(context)

    def execute(self, context):
        s = context.scene.zzz_toon
        raw = s.wardrobe_result.strip()
        target = Path(bpy.path.abspath(raw)).resolve() if raw else None
        if not target or not target.is_file():
            self.report(
                {"ERROR"},
                wardrobe_language.pick(
                    s, "找不到生成的 .blend 文件", "Generated .blend file not found"
                ),
            )
            return {"CANCELLED"}
        if self.new_window:
            subprocess.Popen(
                [bpy.app.binary_path, "--addons", __package__, str(target)]
            )
        else:
            bpy.ops.wm.open_mainfile(filepath=str(target))
        return {"FINISHED"}


class ZZZ_OT_wardrobe(bpy.types.Operator):
    bl_idname = "zzz_toon.configure_wardrobe"
    bl_label = "配置并打开服装预览"
    bl_description = "使用所选角色的参数在独立工程中生成可播放的服装预览"

    @classmethod
    def description(cls, context, properties):
        return wardrobe_language.text(context.scene.zzz_toon, cls.bl_description)

    def execute(self, context):
        props = context.scene.zzz_toon
        try:
            scene_uid = context.scene.session_uid
            if any(job[3] == scene_uid for job in _jobs):
                self.report(
                    {"INFO"},
                    wardrobe_language.text(props, "正在生成预览工程"),
                )
                return {"CANCELLED"}
            request = locate(props)
            out = (
                Path(bpy.path.abspath(props.wardrobe_output)).resolve()
                if props.wardrobe_output
                else Path(
                    bpy.utils.user_resource(
                        "DATAFILES", path="ZZZ Outfit Previews", create=True
                    )
                )
            )
            out.mkdir(parents=True, exist_ok=True)
            filename = None
            if getattr(props, "wardrobe_overwrite", False):
                prev_raw = props.wardrobe_result.strip() or (
                    bpy.data.filepath if context.scene.get("zzz_wardrobe") else ""
                )
                if prev_raw:
                    cand = Path(bpy.path.abspath(prev_raw)).resolve()
                    same_role = cand.stem.startswith(request["role"] + "_") or (
                        context.scene.get("zzz_wardrobe")
                        and bpy.data.filepath
                        and cand == Path(bpy.data.filepath).resolve()
                        and props.wardrobe_role == request["role"]
                    )
                    if (
                        same_role
                        and cand.suffix.lower() == ".blend"
                        and cand.parent.is_dir()
                    ):
                        filename = cand
            if filename is None:
                filename = out / (
                    request["role"] + "_" + uuid.uuid4().hex[:10] + ".blend"
                )
            filename = filename.resolve()
            if any(Path(job[2]).resolve() == filename for job in _jobs):
                raise ValueError(
                    wardrobe_language.pick(
                        props,
                        "已有后台任务正在写入同一目标文件，请等待其完成或取消后再试。",
                        "Another active build is already targeting this .blend file.",
                    )
                )
            launch_stamp = _file_stamp(filename)
            prefs = preferences.get_prefs()
            open_new = (
                props.wardrobe_open_new_window
                if props.is_property_set("wardrobe_open_new_window")
                else (bool(prefs.open_in_new_window) if prefs else False)
            )
            staging = filename.with_name(
                f".{filename.stem}.{uuid.uuid4().hex[:10]}.tmp.blend"
            )
            tmp = tempfile.TemporaryDirectory(prefix="zzz-outfit-")
            try:
                p = Path(tmp.name) / "request.json"
                p.write_text(
                    json.dumps(
                        dict(
                            request=request,
                            output=str(filename),
                            staging=str(staging),
                            parent_commits=True,
                        )
                    ),
                    encoding="utf8",
                )
                args = [
                    bpy.app.binary_path,
                    "-b",
                    "--factory-startup",
                    "--python-exit-code",
                    "1",
                    "-P",
                    str(Path(__file__).with_name("wardrobe_worker.py")),
                    "--",
                    str(p),
                ]
                with (Path(tmp.name) / "worker.log").open("wb") as log:
                    process = subprocess.Popen(
                        args,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
            except Exception:
                tmp.cleanup()
                staging.unlink(missing_ok=True)
                raise
            now = time.monotonic()
            job = [
                process,
                tmp,
                filename,
                scene_uid,
                now,
                open_new,
                "正在初始化构建环境…",
                0,
                staging,
                launch_stamp,
            ]
            if bpy.app.background:
                process.wait()
                _finish_job(job, context.scene)
            else:
                _jobs.append(job)
                props.wardrobe_status = "正在初始化构建环境…"
                if not bpy.app.timers.is_registered(_poll_jobs):
                    bpy.app.timers.register(
                        _poll_jobs, first_interval=0.5, persistent=True
                    )
            self.report({"INFO"}, str(filename))
        except (OSError, ValueError, RuntimeError) as err:
            self.report({"ERROR"}, wardrobe_language.text(props, str(err)))
            return {"CANCELLED"}
        return {"FINISHED"}


def register_keys():
    if _load_view not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_load_view)
    # Blender restricts scene data during Preferences > Enable Add-on.
    if not bpy.app.background and not bpy.app.timers.is_registered(_load_view):
        bpy.app.timers.register(_load_view, first_interval=0.1)
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        km = kc.keymaps.new(name="3D View", space_type="VIEW_3D")
        for wheel, step in [("WHEELUPMOUSE", 1), ("WHEELDOWNMOUSE", -1)]:
            item = km.keymap_items.new(
                ZZZ_OT_wardrobe_zoom.bl_idname, wheel, "PRESS", head=True
            )
            item.properties.direction = step
            KEYMAPS.append((km, item))


def unregister_keys():
    if bpy.app.timers.is_registered(_load_view):
        bpy.app.timers.unregister(_load_view)
    if bpy.app.timers.is_registered(_poll_jobs):
        bpy.app.timers.unregister(_poll_jobs)
    for job in list(_jobs):
        _terminate_job(job)
    _jobs.clear()
    if _load_view in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_load_view)
    if bpy.app.timers.is_registered(_open_view):
        bpy.app.timers.unregister(_open_view)
    _pending.clear()
    _pending_viewport_modes.clear()
    if bpy.app.timers.is_registered(_receiver_refresh):
        bpy.app.timers.unregister(_receiver_refresh)
    for km, item in KEYMAPS:
        km.keymap_items.remove(item)
    KEYMAPS.clear()
