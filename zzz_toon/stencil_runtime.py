"""Opt-in CPU coverage adapter for the verified native stencil caster.

Projection is native_stencil.project; raster coverage is an explicit Blender
approximation, not recovered D3D stencil state. One receiver profile per scene.
Rebuilds before render, on load, and in Reference viewport mode on frame change
(deferred after scrubbing/playback in Fast viewport mode); never reuses a failed update.
"""

import json
import time

import numpy as np

from .native_stencil import project

KEY = "zzz_stencil_runtime"
_AUX_LAYERS = frozenset(("ZZZ_FeaturePass", "ZZZ_TransparentPass"))
_busy = False
_buffers = {}
_pending = {}
_last_errors = {}


def validate(profile):
    if profile is None:
        return None
    if profile.get("schema") != "zzz-toon-stencil-coverage/1":
        raise ValueError("Unknown stencil coverage schema")
    for key in ("source", "scope", "caster", "inputs", "unity_to_blender", "red_path"):
        if not profile.get(key):
            raise ValueError("Stencil coverage requires " + key)
    if (
        profile.get("vs") != "bcddceab76ee10ce"
        or profile.get("ps") != "c07b54c6554b2591"
    ):
        raise ValueError("Unverified caster variant")
    matrix = np.asarray(profile["unity_to_blender"], dtype=float)
    if (
        matrix.shape != (4, 4)
        or not np.isfinite(matrix).all()
        or abs(np.linalg.det(matrix)) < 1e-8
    ):
        raise ValueError("Invalid scene registration")
    sizes = {
        "_AvatarMainLightPosition": 3,
        "_PackedParams0": 4,
        "_OverrideHairShadowMainLight": 1,
        "_OverrideHairShadowMainLightDir": 3,
        "_ZOffset": 1,
        "_Length": 1,
        "_XOffsetNew": 1,
        "_YOffset": 1,
        "_XOffsetEnter": 1,
        "_YOffsetEnter": 1,
        "_StencilShadowBlendDebugMode": 1,
        "_ClipSpaceOffset": 2,
    }
    for key, size in sizes.items():
        value = np.asarray(profile["inputs"].get(key, []), dtype=float)
        if value.ndim != 1 or len(value) < size or not np.isfinite(value).all():
            raise ValueError("Missing/nonfinite captured input: " + key)
    return profile


def _clip_roi(clip, tri, w, h):
    tri = tri[(clip[tri, 3] > 0).all(axis=1)]
    if not len(tri):
        return None
    ndc = np.divide(
        clip[:, :3],
        clip[:, 3:4],
        out=np.zeros_like(clip[:, :3]),
        where=clip[:, 3:4] != 0,
    )
    xy = (ndc[:, :2] + 1) * [w / 2, h / 2]
    pts = xy[tri]
    lo = np.maximum(np.ceil(pts.min(axis=(0, 1)) - 0.5), (0, 0))
    hi = np.minimum(np.floor(pts.max(axis=(0, 1)) - 0.5), (w - 1, h - 1))
    if (hi < lo).any():
        return None
    return (int(lo[0]), int(lo[1]), int(hi[0]), int(hi[1]))


def _bbox_overlaps_roi(eo, vp_mat, w, h, roi, z_min=None):
    corners = np.ones((8, 4), dtype=np.float64)
    corners[:, :3] = np.asarray(eo.bound_box, dtype=np.float64)
    clip = corners @ (vp_mat @ np.asarray(eo.matrix_world, dtype=np.float64)).T
    if (clip[:, 3] <= 0).any():
        return True
    inv_w = 1.0 / clip[:, 3:4]
    ndc = clip[:, :3] * inv_w
    if z_min is not None and ndc[:, 2].max() <= z_min:
        return False
    xy = (ndc[:, :2] + 1.0) * [w / 2, h / 2]
    lo = xy.min(axis=0)
    hi = xy.max(axis=0)
    return not (
        hi[0] < roi[0] - 0.5
        or lo[0] > roi[2] + 0.5
        or hi[1] < roi[1] - 0.5
        or lo[1] > roi[3] + 0.5
    )


def raster_depth(
    clip,
    tri,
    w,
    h,
    roi=None,
    out=None,
    z_min=None,
    active_mask=None,
    active_sat=None,
):
    """Pixel-centre reversed-Z coverage. No original MSAA/stencil-state claim.

    When ``roi`` and ``out`` (shape ``(y1-y0+1, x1-x0+1)``) are provided,
    rasterizes in-place into the tight ROI buffer using identical float64 math.
    Optional ``z_min`` and ``active_mask``/``active_sat`` cull triangles and
    pixels that cannot affect ``z_caster >= depth``.
    """
    bounds = (0, 0, w - 1, h - 1) if roi is None else roi
    ox, oy = (bounds[0], bounds[1]) if (out is not None and roi is not None) else (0, 0)
    depth = np.full((h, w), -np.inf) if out is None else out
    tri = tri[(clip[tri, 3] > 0).all(axis=1)]
    if not len(tri):
        return depth
    ndc = np.divide(
        clip[:, :3],
        clip[:, 3:4],
        out=np.zeros_like(clip[:, :3]),
        where=clip[:, 3:4] != 0,
    )
    if z_min is not None:
        tri = tri[ndc[tri, 2].max(axis=1) > z_min]
        if not len(tri):
            return depth
    xy = (ndc[:, :2] + 1) * [w / 2, h / 2]
    pts = xy[tri]
    lo = np.maximum(np.ceil(pts.min(axis=1) - 0.5), bounds[:2])
    hi = np.minimum(np.floor(pts.max(axis=1) - 0.5), bounds[2:])
    in_roi = (hi >= lo).all(axis=1)
    if not in_roi.any():
        return depth
    tri = tri[in_roi]
    pts = pts[in_roi]
    lo = lo[in_roi].astype("i8")
    hi = hi[in_roi].astype("i8")
    if active_sat is not None:
        lx0, ly0 = lo[:, 0] - ox, lo[:, 1] - oy
        lx1, ly1 = hi[:, 0] - ox + 1, hi[:, 1] - oy + 1
        hits = (
            active_sat[ly1, lx1]
            - active_sat[ly0, lx1]
            - active_sat[ly1, lx0]
            + active_sat[ly0, lx0]
        ) > 0
        if not hits.any():
            return depth
        tri = tri[hits]
        pts = pts[hits]
        lo = lo[hits]
        hi = hi[hits]
    a, b, c = pts.transpose(1, 0, 2)
    area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (
        c[:, 0] - a[:, 0]
    )
    valid = abs(area) >= 1e-10
    if not valid.any():
        return depth
    lo, hi = lo[valid], hi[valid]
    width, height = (hi - lo + 1).T
    ends = np.cumsum(width * height)
    starts = ends - width * height
    a, b, c = pts[valid].transpose(1, 0, 2)
    area = area[valid]
    z = ndc[tri[valid], 2]
    # Batch independent pixel centres. Keeping the same edge tolerance and
    # reversed-Z maximum preserves the scalar raster's shared-edge behaviour.
    for i in range(0, int(ends[-1]), 131072):
        samples = np.arange(i, min(i + 131072, ends[-1]))
        k = np.searchsorted(ends, samples, side="right")
        dy, dx = np.divmod(samples - starts[k], width[k])
        ix, iy = lo[k, 0] + dx, lo[k, 1] + dy
        ly, lx = iy - oy, ix - ox
        if active_mask is not None:
            keep = active_mask[ly, lx]
            if not keep.any():
                continue
            k, ix, iy, lx, ly = k[keep], ix[keep], iy[keep], lx[keep], ly[keep]
        x, y = ix + 0.5, iy + 0.5
        u = ((b[k, 0] - x) * (c[k, 1] - y) - (b[k, 1] - y) * (c[k, 0] - x)) / area[k]
        v = ((c[k, 0] - x) * (a[k, 1] - y) - (c[k, 1] - y) * (a[k, 0] - x)) / area[k]
        t = 1 - u - v
        inside = (u >= -1e-8) & (v >= -1e-8) & (t >= -1e-8)
        if not inside.any():
            continue
        ki = k[inside]
        values = u[inside] * z[ki, 0] + v[inside] * z[ki, 1] + t[inside] * z[ki, 2]
        np.maximum.at(depth, (ly[inside], lx[inside]), values)
    return depth


def _read_mesh_world(me, matrix_world):
    pos32 = np.empty((len(me.vertices), 3), np.float32)
    me.vertices.foreach_get("co", pos32.ravel())
    pos = pos32.astype(np.float64)
    n_polys = len(me.polygons)
    if len(me.loops) == 3 * n_polys:
        tri = np.empty((n_polys, 3), np.int32)
        corner_verts = me.attributes.get(".corner_vert")
        if (
            corner_verts
            and corner_verts.domain == "CORNER"
            and corner_verts.data_type == "INT"
        ):
            corner_verts.data.foreach_get("value", tri.ravel())
        else:
            me.loops.foreach_get("vertex_index", tri.ravel())
    else:
        me.calc_loop_triangles()
        tri = np.empty((len(me.loop_triangles), 3), np.int32)
        me.loop_triangles.foreach_get("vertices", tri.ravel())
    m = np.asarray(matrix_world, dtype=np.float64)
    return pos @ m[:3, :3].T + m[:3, 3], tri


def world_mesh(ob, dg):
    eo = ob.evaluated_get(dg)
    if eo.type == "MESH" and eo.data is not None:
        return _read_mesh_world(eo.data, eo.matrix_world)
    me = eo.to_mesh()
    try:
        return _read_mesh_world(me, eo.matrix_world)
    finally:
        eo.to_mesh_clear()


def _prune_buffers():
    import bpy

    if not _buffers:
        return
    alive = {im.session_uid for im in bpy.data.images}
    for uid in [k for k in _buffers if k not in alive]:
        _buffers.pop(uid, None)


def _acquire_buffer(image, w, h):
    _prune_buffers()
    key = image.session_uid
    entry = _buffers.get(key)
    if entry is None or entry[0].shape != (h, w, 4):
        buf = np.zeros((h, w, 4), np.float32)
        buf[..., 3] = 1.0
        _buffers[key] = [buf, None]
        return _buffers[key]
    buf, prev_roi = entry
    if prev_roi is not None:
        x0, y0, x1, y1 = prev_roi
        buf[h - 1 - y1 : h - y0, x0 : x1 + 1, :3] = 0.0
        entry[1] = None
    return entry


def _clear_image(image, w, h):
    if tuple(image.size) != (w, h):
        image.scale(w, h)
    entry = _acquire_buffer(image, w, h)
    image.pixels.foreach_set(entry[0].ravel())
    image.update()


def setup(scene, head, profile):
    import bpy

    validate(profile)
    if head is None:
        raise ValueError("Stencil coverage needs native face head binding")
    caster = scene.objects.get(profile["caster"])
    if caster is None or caster.type != "MESH":
        raise ValueError("Caster mesh not found")
    caster.data.calc_loop_triangles()
    tri = np.array([t.vertices[:] for t in caster.data.loop_triangles])
    with np.load(profile["red_path"]) as data:
        red = data["red"].copy()
        expected = data["tri"]
        if (
            len(red) != len(caster.data.vertices)
            or tri.shape != expected.shape
            or not np.array_equal(np.sort(tri, axis=1), np.sort(expected, axis=1))
        ):
            raise ValueError("Caster topology does not match original float red stream")
    if not np.isfinite(red).all():
        raise ValueError("Nonfinite caster red")
    at = caster.data.attributes.get("zzz_caster_red") or caster.data.attributes.new(
        "zzz_caster_red", "FLOAT", "POINT"
    )
    at.data.foreach_set("value", red.astype(np.float32))
    name = "ZZZ_NativeReceiver_" + scene.name
    image = bpy.data.images.get(name) or bpy.data.images.new(
        name, width=1, height=1, alpha=True, float_buffer=True
    )
    image.colorspace_settings.name = "Non-Color"
    scene[KEY] = json.dumps(
        {"profile": profile, "head": head.name, "image": image.name}, sort_keys=True
    )
    register()
    return coverage(scene)


def coverage(scene):
    import bpy

    image = bpy.data.images[json.loads(scene[KEY])["image"]]

    def build(b):
        coord = b.node("ShaderNodeTexCoord")
        tex = b.node("ShaderNodeTexImage")
        tex.image = image
        tex.interpolation = "Closest"
        tex.extension = "CLIP"
        tex.label = "Dynamic projected receiver coverage"
        b.link(coord.outputs["Window"], tex.inputs[0])
        return tex.outputs["Color"]

    return build


def update(scene, depsgraph=None, *, allow_border=False):
    import bpy

    if KEY not in scene:
        return None
    start = time.perf_counter()
    spec = json.loads(scene[KEY])
    prof = spec["profile"]
    image = bpy.data.images[spec["image"]]
    w = max(1, scene.render.resolution_x * scene.render.resolution_percentage // 100)
    h = max(1, scene.render.resolution_y * scene.render.resolution_percentage // 100)
    try:
        validate(prof)
        if (
            scene.camera is None
            or scene.camera.data.type != "PERSP"
            or (
                scene.render.use_border
                and (not allow_border or scene.render.use_crop_to_border)
            )
        ):
            raise ValueError(
                "Receiver coverage currently requires a full perspective render"
            )
        default_layer = next(
            (vl for vl in scene.view_layers if vl.use), scene.view_layers[0]
        )
        use_dg = (
            depsgraph is not None
            and depsgraph.scene == scene
            and (
                depsgraph.mode == "RENDER"
                or depsgraph.view_layer.name == default_layer.name
            )
        )
        if use_dg:
            dg = depsgraph
            layer = (
                scene.view_layers.get(depsgraph.view_layer.name) or depsgraph.view_layer
            )
        else:
            layer = default_layer
            layer.update()
            dg = layer.depsgraph
        caster = scene.objects[prof["caster"]]
        head = scene.objects[spec["head"]]
        mod = caster.modifiers.get(prof.get("excluded_modifier", ""))
        mod_active = mod is not None and (
            mod.show_render if dg.mode == "RENDER" else mod.show_viewport
        )
        if mod_active:
            flags = (mod.show_viewport, mod.show_render)
            try:
                mod.show_viewport = False
                mod.show_render = False
                dg.update()
                world, tri = world_mesh(caster, dg)
            finally:
                mod.show_viewport, mod.show_render = flags
                dg.update()
        else:
            world, tri = world_mesh(caster, dg)
        cam_eval = scene.camera.evaluated_get(dg)
        head_eval = head.evaluated_get(dg)
        red = np.empty(len(caster.data.vertices), np.float32)
        caster.data.attributes["zzz_caster_red"].data.foreach_get("value", red)
        if len(world) != len(red):
            raise ValueError("Evaluated caster topology changed")
        a = np.asarray(prof["unity_to_blender"])
        ia = np.linalg.inv(a)
        q = np.asarray(
            cam_eval.calc_matrix_camera(
                dg,
                x=w,
                y=h,
                scale_x=scene.render.pixel_aspect_x,
                scale_y=scene.render.pixel_aspect_y,
            )
        ) @ np.asarray(cam_eval.matrix_world.inverted())
        flip = np.diag([1.0, -1.0, -0.5, 1.0])
        flip[2, 3] = 0.5
        vp = flip @ q @ a
        p = dict(prof["inputs"])
        off = np.asarray(p["_ClipSpaceOffset"][:2])
        vp[:2] -= off[:, None] * vp[3]
        m = ia @ np.asarray(head_eval.matrix_world) @ np.diag([-1.0, 1.0, 1.0, 1.0])
        unity = np.c_[world, np.ones(len(world))] @ ia.T
        local = (unity @ np.linalg.inv(m).T)[:, :3]
        cam = ia @ np.r_[np.asarray(cam_eval.matrix_world.translation), 1.0]
        p.update(
            unity_ObjectToWorld=m.T.ravel().tolist(),
            unity_MatrixVP=vp.T.ravel().tolist(),
            _WorldSpaceCameraPos=cam[:3].tolist(),
        )
        clip = project(local, red, p)
        roi = _clip_roi(clip, tri, w, h)
        if tuple(image.size) != (w, h):
            image.scale(w, h)
        entry = _acquire_buffer(image, w, h)
        buf = entry[0]
        mask_pixels = 0
        if roi is not None:
            x0, y0, x1, y1 = roi
            z = np.full((y1 - y0 + 1, x1 - x0 + 1), -np.inf)
            raster_depth(clip, tri, w, h, roi=roi, out=z)
            ys, xs = np.where(np.isfinite(z))
            if len(xs):
                tx0, ty0 = int(xs.min()), int(ys.min())
                tx1, ty1 = int(xs.max()), int(ys.max())
                tight = (x0 + tx0, y0 + ty0, x0 + tx1, y0 + ty1)
                z_tight = z[ty0 : ty1 + 1, tx0 : tx1 + 1]
                active_mask = np.isfinite(z_tight)
                # Conservative margin guards 1e-8 barycentric edge extrapolation.
                z_min = float(z_tight[active_mask].min()) - 1e-6
                active_sat = (
                    np.pad(active_mask.astype(np.int32), ((1, 0), (1, 0)))
                    .cumsum(axis=0)
                    .cumsum(axis=1)
                )
                depth = np.full_like(z_tight, -np.inf)
                fq = flip @ q
                excluded = set(prof.get("excluded_depth_objects", ()))
                for ob in scene.objects:
                    if (
                        ob.type != "MESH"
                        or ob == caster
                        or ob.hide_render
                        or ob.get("zzz_outline_helper")
                        or ob.name in excluded
                        or not ob.visible_get(view_layer=layer)
                    ):
                        continue
                    eo = ob.evaluated_get(dg)
                    if not _bbox_overlaps_roi(eo, fq, w, h, tight, z_min=z_min):
                        continue
                    ps, tr = world_mesh(ob, dg)
                    if len(tr):
                        raster_depth(
                            np.c_[ps, np.ones(len(ps))] @ fq.T,
                            tr,
                            w,
                            h,
                            roi=tight,
                            out=depth,
                            z_min=z_min,
                            active_mask=active_mask,
                            active_sat=active_sat,
                        )
                mask = active_mask & (z_tight >= depth)
                mask_pixels = int(mask.sum())
                if mask_pixels:
                    buf[
                        h - 1 - tight[3] : h - tight[1], tight[0] : tight[2] + 1, :3
                    ] = mask[::-1, :, None]
                    entry[1] = tight
        image.pixels.foreach_set(buf.ravel())
        image.update()
        result = {
            "frame": scene.frame_current,
            "size": [w, h],
            "mask_pixels": mask_pixels,
            "seconds": time.perf_counter() - start,
        }
        scene["zzz_stencil_status"] = json.dumps(result)
        scene.pop("zzz_stencil_error", None)
        _last_errors.pop(scene.name, None)
        return result
    except Exception:
        # Never retain stale shadow coverage after a failed update.
        try:
            _clear_image(image, w, h)
        except Exception:
            pass
        raise


def _run_update(scene, depsgraph=None):
    global _busy
    if _busy or not scene or KEY not in scene:
        return
    from .fullscreen import active_for

    if active_for(scene):
        return
    _busy = True
    try:
        update(scene, depsgraph=depsgraph, allow_border=True)
    except Exception as error:
        msg = str(error)
        if scene.get("zzz_stencil_error") != msg:
            scene["zzz_stencil_error"] = msg
        if _last_errors.get(scene.name) != msg:
            _last_errors[scene.name] = msg
            print(
                "ZZZ receiver coverage failed; stale coverage cleared:",
                msg,
                flush=True,
            )
    finally:
        _busy = False


def _handler(scene, depsgraph=None, *args):
    _run_update(scene, depsgraph=depsgraph)


def _is_fast_viewport(scene):
    props = getattr(scene, "zzz_toon", None)
    return getattr(props, "wardrobe_viewport_mode", "FAST") == "FAST"


def _unambiguous_playing_uid(wm):
    """Return the active scene UID only when playback unambiguously belongs to one scene.

    In Blender 5.3 ``Screen.is_animation_playing`` calls ``ED_screen_animation_playing``,
    a WindowManager-wide flag. When multiple windows display different scenes we cannot
    tell which scene owns playback, so fall back to synchronous stencil updates.
    """
    if not wm:
        return None
    windows = list(wm.windows)
    if not any(w.screen and w.screen.is_animation_playing for w in windows):
        return None
    scene_uids = {w.scene.session_uid for w in windows if w.scene}
    return next(iter(scene_uids)) if len(scene_uids) == 1 else None


def _deferred_refresh():
    import bpy

    now = time.monotonic()
    playing_uid = _unambiguous_playing_uid(getattr(bpy.context, "window_manager", None))
    by_uid = {sc.session_uid: sc for sc in bpy.data.scenes}
    for uid, when in list(_pending.items()):
        scene = by_uid.get(uid)
        if not scene or KEY not in scene:
            _pending.pop(uid, None)
            continue
        if playing_uid is not None and uid == playing_uid:
            continue
        if now >= when:
            _pending.pop(uid, None)
            _run_update(scene)
    if not _pending:
        return None
    return (
        0.15
        if playing_uid is not None and all(uid == playing_uid for uid in _pending)
        else 0.08
    )


def _frame_handler(scene, depsgraph=None, *args):
    import bpy

    if _buffers:
        _prune_buffers()
    if _busy or not scene or KEY not in scene:
        return
    from .fullscreen import active_for

    if active_for(scene):
        return
    is_render = depsgraph is not None and getattr(depsgraph, "mode", None) == "RENDER"
    if (
        depsgraph is not None
        and scene.view_layers[0].use
        and depsgraph.view_layer.name != scene.view_layers[0].name
        and depsgraph.view_layer.name in _AUX_LAYERS
    ):
        return
    playing_uid = _unambiguous_playing_uid(getattr(bpy.context, "window_manager", None))
    is_playing = playing_uid is not None and playing_uid == scene.session_uid
    if (
        not is_render
        and not bpy.app.background
        and _is_fast_viewport(scene)
        and is_playing
    ):
        # Defer CPU raster only during active interactive GUI animation playback.
        # Synchronous frame_set() calls, render evaluations and headless scripts always run immediately.
        _pending[scene.session_uid] = time.monotonic() + 0.15
        if not bpy.app.timers.is_registered(_deferred_refresh):
            bpy.app.timers.register(_deferred_refresh, first_interval=0.15)
        return
    _pending.pop(scene.session_uid, None)
    _run_update(scene, depsgraph=depsgraph)


def _render_handler(scene, depsgraph=None, *args):
    if scene:
        _pending.pop(scene.session_uid, None)
    _run_update(scene, depsgraph=depsgraph)


def _clear_caches(*args):
    _buffers.clear()
    _pending.clear()
    _last_errors.clear()


def _save_pre(*args):
    _prune_buffers()


def _load(*args):
    import bpy

    _clear_caches()
    for scene in bpy.data.scenes:
        _run_update(scene)


def register():
    import bpy

    for collection, fn in [
        (bpy.app.handlers.frame_change_post, _frame_handler),
        (bpy.app.handlers.render_pre, _render_handler),
        (bpy.app.handlers.load_pre, _clear_caches),
        (bpy.app.handlers.save_pre, _save_pre),
        (bpy.app.handlers.load_post, _load),
    ]:
        bpy.app.handlers.persistent(fn)
        if fn not in collection:
            collection.append(fn)


def unregister():
    import bpy

    _clear_caches()
    if bpy.app.timers.is_registered(_deferred_refresh):
        bpy.app.timers.unregister(_deferred_refresh)
    for collection, fn in [
        (bpy.app.handlers.frame_change_post, _frame_handler),
        (bpy.app.handlers.frame_change_post, _handler),
        (bpy.app.handlers.render_pre, _render_handler),
        (bpy.app.handlers.render_pre, _handler),
        (bpy.app.handlers.load_pre, _clear_caches),
        (bpy.app.handlers.save_pre, _save_pre),
        (bpy.app.handlers.load_post, _load),
    ]:
        if fn in collection:
            collection.remove(fn)
