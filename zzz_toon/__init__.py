"""ZZZ Toon: Zenless Zone Zero style toon shading for game-format characters (EEVEE)."""

bl_info = {
    "name": "ZZZ Toon",
    "author": "ZZZToonShading project",
    "version": (0, 53, 0),
    "blender": (5, 3, 0),
    "location": "3D View > Sidebar > ZZZ Toon",
    "description": "从模型、贴图和待机动画生成角色服装预览，支持三个已验证预设和通用导入",
    "category": "Material",
}

import bpy, os, json
from pathlib import Path
from bpy.props import (
    StringProperty,
    EnumProperty,
    FloatVectorProperty,
    FloatProperty,
    BoolProperty,
    PointerProperty,
)
from . import (
    core,
    character,
    native_lighting,
    outfit_import,
    capture_import,
    preview,
    capture_preview,
    wardrobe,
)
from . import (
    fullscreen,
    preferences,
    slot_inspector,
    wardrobe_language,
    wardrobe_showcase,
    wardrobe_slots,
    generic_assets,
)


ROLE_ITEMS_ZH = tuple((r, r, "") for r in wardrobe.ROLES) + (
    (generic_assets.ROLE, "通用（检查 / 预览其他模型）", ""),
)
ROLE_ITEMS_EN = tuple((r, r, "") for r in wardrobe.ROLES) + (
    (generic_assets.ROLE, "Generic (inspect / preview other FBX)", ""),
)
ROLE_ITEMS = list(ROLE_ITEMS_ZH)


def _role_items(self, _context):
    return (
        ROLE_ITEMS_EN
        if getattr(self, "wardrobe_language", "ZH") == "EN"
        else ROLE_ITEMS_ZH
    )


VIEWPORT_MODE_ITEMS_ZH = (
    (
        "FAST",
        "快速视口",
        "视口关闭皮肤细分并延迟更新 CPU 刘海投影；最终渲染 (F12) 仍保持完整参考精度",
    ),
    (
        "REFERENCE",
        "参考精度",
        "视口每帧同步启用皮肤细分与精确 CPU 刘海投影（较慢，用于逐像素对照）",
    ),
)
VIEWPORT_MODE_ITEMS_EN = (
    (
        "FAST",
        "Fast viewport",
        "Disable viewport skin subdivision and defer CPU hair-shadow raster while playing; final renders (F12) keep full reference accuracy",
    ),
    (
        "REFERENCE",
        "Reference",
        "Enable viewport skin subdivision and per-frame CPU hair-shadow raster (slower, for pixel comparison)",
    ),
)


def _viewport_mode_items(self, context):
    return (
        VIEWPORT_MODE_ITEMS_EN
        if getattr(self, "wardrobe_language", "ZH") == "EN"
        else VIEWPORT_MODE_ITEMS_ZH
    )


class ZZZToonSettings(bpy.types.PropertyGroup):
    wardrobe_language: EnumProperty(
        name="Language",
        items=[("ZH", "中文", ""), ("EN", "English", "")],
        default="ZH",
        options=set(),
        update=preferences.sync_scene_language,
    )
    wardrobe_selection: EnumProperty(
        name="角色", items=_role_items, default=0, options=set()
    )
    wardrobe_role: EnumProperty(
        name="角色", items=_role_items, default=0, options=set()
    )
    assets_generic: PointerProperty(type=generic_assets.ZZZ_GenericInputs)
    assets_remielle: PointerProperty(type=wardrobe_slots.CLASSES[0])
    assets_velina: PointerProperty(type=wardrobe_slots.CLASSES[1])
    assets_vivian: PointerProperty(type=wardrobe_slots.CLASSES[2])
    # Read the old fields when migrating projects saved through v0.45.1.
    wardrobe_model: StringProperty(name="角色模型 FBX", subtype="FILE_PATH")
    wardrobe_textures: StringProperty(name="贴图目录", subtype="DIR_PATH")
    wardrobe_idle: StringProperty(
        name="预览待机动画",
        subtype="FILE_PATH",
        description="AnimeStudio AnimationClip .anim 或已解析的 .json",
    )
    wardrobe_background: StringProperty(
        name="替换滚动背景", subtype="FILE_PATH", description="留空使用内置服装预览背景"
    )
    wardrobe_output: StringProperty(
        name="工程输出目录",
        subtype="DIR_PATH",
        description="留空保存在 Blender 用户数据目录",
    )
    wardrobe_result: StringProperty(name="生成的工程", subtype="FILE_PATH")
    wardrobe_status: StringProperty(options={"SKIP_SAVE"})
    wardrobe_zoom: FloatProperty(
        name="全身 ↔ 近景", min=0, max=1, default=0, update=wardrobe.set_zoom
    )
    wardrobe_viewport_mode: EnumProperty(
        name="视口模式",
        items=_viewport_mode_items,
        default=0,
        options=set(),
        update=wardrobe.set_viewport_mode,
    )
    wardrobe_overwrite: BoolProperty(
        name="覆盖上次生成的文件",
        description="重新构建时直接覆盖当前或上次生成的 .blend 文件",
        default=False,
        options=set(),
    )
    wardrobe_open_new_window: BoolProperty(
        name="在新窗口打开",
        description="启用后在独立 Blender 窗口打开新工程；关闭则在当前窗口直接打开",
        default=False,
        options=set(),
    )
    wardrobe_bg_mode: EnumProperty(
        name="背景模式",
        items=wardrobe_showcase.bg_mode_items,
        default=0,
        options=set(),
        update=wardrobe_showcase.on_bg_change,
    )
    wardrobe_bg_color: FloatVectorProperty(
        name="纯色背景颜色",
        subtype="COLOR",
        size=3,
        min=0.0,
        max=1.0,
        default=(0.06, 0.06, 0.08),
        options=set(),
        update=wardrobe_showcase.on_bg_change,
    )
    wardrobe_show_bloom: BoolProperty(
        name="Bloom 光晕",
        description="快速开关合成器 Bloom 辉光节点",
        default=True,
        options=set(),
        update=wardrobe_showcase.on_bloom_change,
    )
    wardrobe_show_outlines: BoolProperty(
        name="描边",
        description="快速开关角色 ZZZ_Outline 描边修改器与辅助描边网格",
        default=True,
        options=set(),
        update=wardrobe_showcase.on_outlines_change,
    )
    preview_defaults: BoolProperty(
        name="Use outfit preview defaults",
        default=True,
        description="Use the bundled measured outfit profile for verified assets and shared preview settings for other exports",
    )
    preview_pose: BoolProperty(
        name="Start in reference pose and camera",
        default=True,
        description="Use the verified presentation on import when available. Disable to keep the FBX pose",
    )
    use_outfit_profile: BoolProperty(
        name="Use matching bundled outfit",
        default=True,
        description="Disable to import as a new outfit using shared settings and the supplied files",
    )
    advanced: BoolProperty(name="Advanced shading settings", default=False)
    asset_dir: StringProperty(
        name="Character asset folder",
        subtype="DIR_PATH",
        description="Folder containing one prefab FBX, Textures and Materials",
    )
    frame_dir: StringProperty(
        name="FrameAnalysis folder",
        subtype="DIR_PATH",
        description="Optional raw capture of this outfit. Uses matching geometry and verified shader variants",
    )
    space_registration: StringProperty(
        name="Capture registration (optional)",
        subtype="FILE_PATH",
        description="Measured Unity and Blender point pair for this capture. Otherwise use the imported head joint",
    )
    outfit_page: StringProperty(
        name="Outfit page export",
        subtype="FILE_PATH",
        description="Optional AnimeStudio UIAvatarShowSettings .dat or resolved JSON",
    )
    skin_id: StringProperty(
        name="SkinID", description="Outfit identifier for page overrides"
    )
    frame_weapons: BoolProperty(name="Show weapons matched in capture", default=True)
    fbx: StringProperty(
        name="Prefab FBX",
        subtype="FILE_PATH",
        description="The character's UI prefab exported as FBX (vertex colours + UV0)",
    )
    fbx_uv: StringProperty(
        name="FBX with all UVs",
        subtype="FILE_PATH",
        description="Optional second export with UV2 / UV3 (baked outline normals)",
    )
    tex_dir: StringProperty(name="Textures", subtype="DIR_PATH")
    character_overlay: StringProperty(
        name="Character overlay (optional)",
        subtype="FILE_PATH",
        description="Shared single-level CharacterOverlayTex for GAME materials requesting it; defaults to the texture directory",
    )
    mat_dir: StringProperty(name="Material JSONs", subtype="DIR_PATH")
    light_snapshot: StringProperty(
        name="Light snapshot (optional)",
        subtype="FILE_PATH",
        description="Explicit world-basis snapshot for GAME body/hair lighting; never a universal preset",
    )
    globals_snapshot: StringProperty(
        name="Shader globals (optional)",
        subtype="FILE_PATH",
        description="GAME shadow tints, entity and rim inputs for this capture, outfit or scene (JSON)",
    )
    head_sphere: StringProperty(
        name="Head sphere (optional)",
        subtype="FILE_PATH",
        description="Measured head-bone local center and world radius for native shape highlights",
    )
    environment_snapshot: StringProperty(
        name="Environment snapshot (optional)",
        subtype="FILE_PATH",
        description="Explicit registered world-space light colour, gradient and character ambient for GAME",
    )
    character_lut: StringProperty(
        name="Character LUT (optional)",
        subtype="FILE_PATH",
        description="Explicit captured native character color LUT; does not change camera, lights or bloom",
    )
    outline_snapshot: StringProperty(
        name="Outline snapshot (optional)",
        subtype="FILE_PATH",
        description="Native outline with verified mesh normals and explicit scene inputs; no fitted width scale",
    )
    surface_profile: StringProperty(
        name="Native surface (optional)",
        subtype="FILE_PATH",
        description="Verified original N/T and linear skinning; explicit mesh inputs, no captured pose defaults",
    )
    sampling_profile: StringProperty(
        name="Mip sampling (optional)",
        subtype="FILE_PATH",
        description="Authored mip chains and explicit bias for the render camera; not arbitrary viewport projection",
    )
    face_layers: StringProperty(
        name="Face layers (optional)",
        subtype="FILE_PATH",
        description="Explicit UI eye/hair profile; optionally uses scene-depth premultiplied feature layers",
    )
    native_face: StringProperty(
        name="Native face (optional)",
        subtype="FILE_PATH",
        description="Verified face inputs; optional receiver profile updates projected shadow coverage on frame/load/render",
    )
    bloom_profile: StringProperty(
        name="Bloom profile (optional)",
        subtype="FILE_PATH",
        description="Scene Bloom configuration; generates glow from the current render and replaces legacy Bloom",
    )
    transparent_profile: StringProperty(
        name="Transparent cloth (optional)",
        subtype="FILE_PATH",
        description="Explicit UI cloth variant: material LUT and coverage after opaque character rendering",
    )
    repair_exports: BoolProperty(
        name="Repair verified FBX export errors",
        default=True,
        description="Repair only duplicate bind matrices and exact cluster permutations",
    )
    preset: EnumProperty(
        name="Preset",
        items=[
            (
                "GAME",
                "Character preview",
                "Material data + the reconstructed game shading functions (shadow ramp, metal, "
                "specular, rim); accepts explicit scene lighting and shader globals",
            ),
            (
                "UI_FIT",
                "Outfit screen (fitted)",
                "Older look: ramps and tints fitted on the first character's video",
            ),
        ],
    )
    key_dir: FloatVectorProperty(
        name="Key light",
        size=3,
        default=core.P["key_world"],
        subtype="DIRECTION",
        description="World direction toward the key light",
    )
    outline_scale: FloatProperty(name="Outline width", default=1.0, min=0.0, max=5.0)
    skin_smooth: BoolProperty(name="Smooth skin silhouette", default=True)
    hide_weapon: BoolProperty(name="Hide weapon", default=True)
    eye_through: FloatProperty(
        name="Eyes through hair",
        default=1.0,
        min=0.0,
        max=2.0,
        description="Gain on the hair opacity map (1 = asset value, 0 = off)",
    )
    bloom: BoolProperty(
        name="Bloom (compositor)",
        default=True,
        description="Glare / Bloom node in the scene compositor, like the game's post process",
    )


def _objs(context):
    sel = [o for o in context.selected_objects]
    arm = next((o for o in sel if o.type == "ARMATURE"), None)
    if arm is None:
        rigs = {o.find_armature() for o in sel if o.type == "MESH"}
        if len(rigs) == 1:
            candidate = next(iter(rigs))
            if candidate and candidate.get(preview.RIG_KEY):
                arm = candidate
        if arm is None and sel and all(o.type == "MESH" for o in sel):
            roots = {
                next(
                    (
                        p
                        for p in _parents(o)
                        if p.type == "ARMATURE" and p.get(capture_preview.STAGE)
                    ),
                    None,
                )
                for o in sel
            }
            if len(roots) == 1:
                arm = roots.pop()
    if arm:
        return [arm] + [
            o for o in arm.children_recursive if not o.get("zzz_outline_helper")
        ]
    return [o for o in sel if not o.get("zzz_outline_helper")]


def _parents(obj):
    while obj.parent:
        obj = obj.parent
        yield obj


def _globals(settings):
    if settings.preset == "GAME" and settings.globals_snapshot:
        return native_lighting.load_globals(bpy.path.abspath(settings.globals_snapshot))
    return None


def _paths(s, importing=False):
    def path(value):
        return Path(bpy.path.abspath(value)).resolve() if value else None

    fbx, uv = path(s.fbx), path(s.fbx_uv)
    tex, mats = path(s.tex_dir), path(s.mat_dir)
    if s.asset_dir:
        root = path(s.asset_dir)
        fbx = outfit_import.asset_paths(root)
        uv = fbx.with_stem(fbx.stem + "_uv")
        uv = uv if uv.is_file() else None
        tex, mats = root / "Textures", root / "Materials"
        if not tex.is_dir() or not mats.is_dir():
            raise ValueError(
                "Character asset folder must contain Textures and Materials directories"
            )
    if importing and (not fbx or not fbx.is_file()):
        raise ValueError("Prefab FBX not found")
    frame = path(s.frame_dir) if s.preset == "GAME" else None
    if frame and not frame.is_dir():
        raise ValueError("FrameAnalysis folder not found")
    registration = None
    if frame:
        source = (
            path(s.space_registration)
            if s.space_registration
            else frame / "space_registration.json"
        )
        if s.space_registration or source.is_file():
            registration = json.loads(source.read_text(encoding="utf-8-sig"))
            if not isinstance(registration, dict):
                raise ValueError("Capture registration must be a JSON object")
    page = path(s.outfit_page) if s.preset == "GAME" else None
    if s.asset_dir and not page and s.preset == "GAME":
        page = outfit_import.discover_page(fbx)
    lighting, note = (
        outfit_import.page_light(page, s.skin_id.strip()) if page else (None, None)
    )
    choice = (
        preview.select(fbx, uv, mats, tex, frame, s.use_outfit_profile)
        if s.preview_defaults and s.preset == "GAME"
        else None
    )
    return dict(
        fbx=fbx,
        uv=uv,
        tex=str(tex or ""),
        mats=str(mats or ""),
        frame=frame,
        preview=choice,
        fresh=importing,
        page=str(page or ""),
        page_light=lighting,
        page_status=note,
        registration=registration,
    )


def _apply(context, objs, globals_snapshot, paths):
    s = context.scene.zzz_toon
    k = s.outline_scale
    ov = {
        n: character.DEFAULT_P[n] * k
        for n in ("outline_body", "outline_hair", "outline_face")
    }
    choice = paths.get("preview")
    fresh = paths.get("fresh", False)
    rig = next((o for o in objs if o.type == "ARMATURE"), None)
    if not fresh and (not rig or not rig.get("zzz_preview_defaults")):
        choice = None
    if choice:
        ov.update(choice["common"])
    if paths["page_light"]:
        ov["native_light_profile"] = paths["page_light"]
    matched, notes, auto = {}, [], {}
    if paths["frame"]:
        try:
            auto, matched, notes = capture_import.read_frame(
                paths["frame"], objs, paths["registration"]
            )
        except (OSError, ValueError) as err:
            notes.append(f"Capture unavailable: {err}")
        if "native_globals" in auto and "native_light_profile" not in auto:
            ov.pop("native_light_profile", None)
            notes.append(
                "Matched draw disables the part-light override; using scene key direction"
            )
        ov.update(
            {key: value for key, value in auto.items() if key != "capture_features"}
        )
        if "native_bloom" in ov and not s.bloom:
            ov["native_bloom"] = dict(ov["native_bloom"], enabled=False)
    known = (
        choice
        and choice["outfit"]
        and (fresh or rig.get(preview.RIG_KEY) == choice["outfit"])
    )
    raw_stage = None
    if known:
        objs, defaults = preview.prepare(
            context.scene, objs, choice, s.preview_pose, fresh
        )
        ov.update(defaults)
        if (auto.get("native_environment") or {}).get("registration", {}).get(
            "method"
        ) == "registered_points":
            ov["native_environment"] = auto["native_environment"]
    elif choice and rig:
        if fresh and s.preview_pose and matched:
            try:
                prepared = capture_preview.prepare(paths["frame"], objs, auto, matched)
            except (OSError, KeyError, IndexError, ValueError, ArithmeticError) as err:
                notes.append("Static capture preview unavailable: " + str(err))
            else:
                raw_stage = capture_preview.install(context.scene, objs, prepared)
                raw_stage["frame"] = str(paths["frame"])
                rig[capture_preview.STAGE] = json.dumps(raw_stage)
        elif not fresh and capture_preview.STAGE in rig:
            raw_stage = json.loads(rig[capture_preview.STAGE])
        if raw_stage:
            objs = [o for o in objs if o == rig or o.name in raw_stage["objects"]]
            notes.extend(raw_stage["warnings"])
            if raw_stage["outline"]:
                ov["native_outline"] = raw_stage["outline"]
        elif fresh:
            shown = set(matched.values()) if s.frame_weapons else set()
            framing = [
                o
                for o in objs
                if o.type == "MESH"
                and o.visible_camera
                and (
                    not s.hide_weapon
                    or "weapon" not in o.name.lower()
                    or o.name in shown
                )
            ]
            preview.camera(context.scene, meshes=framing)
    if choice and fresh and rig:
        rig["zzz_preview_defaults"] = True
    if "native_bloom" in ov and not s.bloom:
        ov["native_bloom"] = dict(ov["native_bloom"], enabled=False)
    if globals_snapshot is not None:
        ov["native_globals"] = {**ov.get("native_globals", {}), **globals_snapshot}
    if s.preset == "GAME" and s.character_overlay:
        ov["character_overlay"] = bpy.path.abspath(s.character_overlay)
    if s.light_snapshot and s.preset == "GAME":
        with open(bpy.path.abspath(s.light_snapshot), encoding="utf8") as f:
            ov["native_light_profile"] = json.load(f)
    if s.head_sphere and s.preset == "GAME":
        with open(bpy.path.abspath(s.head_sphere), encoding="utf8") as f:
            ov["native_head_sphere"] = json.load(f)
    if s.environment_snapshot and s.preset == "GAME":
        with open(bpy.path.abspath(s.environment_snapshot), encoding="utf8") as f:
            ov["native_environment"] = json.load(f)
    if s.character_lut and s.preset == "GAME":
        path = bpy.path.abspath(s.character_lut)
        with open(path, encoding="utf8") as f:
            profile = json.load(f)
        if not os.path.isabs(profile.get("texture", "")):
            profile["texture"] = os.path.normpath(
                os.path.join(os.path.dirname(path), profile["texture"])
            )
        ov["native_character_lut"] = profile
    if s.outline_snapshot and s.preset == "GAME":
        path = bpy.path.abspath(s.outline_snapshot)
        with open(path, encoding="utf8") as f:
            profile = json.load(f)
        for item in profile.get("mesh_inputs", {}).values():
            if not os.path.isabs(item["path"]):
                item["path"] = os.path.normpath(
                    os.path.join(os.path.dirname(path), item["path"])
                )
        ov["native_outline"] = profile
    if s.surface_profile and s.preset == "GAME":
        path = bpy.path.abspath(s.surface_profile)
        with open(path, encoding="utf8") as f:
            profile = json.load(f)
        for item in profile.get("mesh_inputs", {}).values():
            if not os.path.isabs(item["path"]):
                item["path"] = os.path.normpath(
                    os.path.join(os.path.dirname(path), item["path"])
                )
        ov["native_surface"] = profile
    if s.sampling_profile and s.preset == "GAME":
        path = bpy.path.abspath(s.sampling_profile)
        with open(path, encoding="utf8") as f:
            profile = json.load(f)
        for textures in profile.get("materials", {}).values():
            for item in textures.values():
                if not os.path.isabs(item["atlas"]):
                    item["atlas"] = os.path.normpath(
                        os.path.join(os.path.dirname(path), item["atlas"])
                    )
        ov["native_sampling"] = profile
        if raw_stage:
            required = set(profile.get("meshes", []))
            objs.extend(
                o
                for o in rig.children_recursive
                if o.type == "MESH" and o.name in required and o not in objs
            )
    if s.face_layers and s.preset == "GAME":
        with open(bpy.path.abspath(s.face_layers), encoding="utf8") as f:
            profile = json.load(f)
        for item in profile.get("eye_inputs", {}).values():
            if not os.path.isabs(item["path"]):
                item["path"] = os.path.normpath(
                    os.path.join(
                        os.path.dirname(bpy.path.abspath(s.face_layers)), item["path"]
                    )
                )
        ov["native_face_layers"] = profile
    if s.native_face and s.preset == "GAME":
        path = bpy.path.abspath(s.native_face)
        with open(path, encoding="utf8") as f:
            profile = json.load(f)
        for item in profile.get("mesh_inputs", {}).values():
            if not os.path.isabs(item["path"]):
                item["path"] = os.path.normpath(
                    os.path.join(os.path.dirname(path), item["path"])
                )
        ov["native_face"] = profile
        if profile.get("receiver"):
            item = profile["receiver"]
            if not os.path.isabs(item["red_path"]):
                item["red_path"] = os.path.normpath(
                    os.path.join(os.path.dirname(path), item["red_path"])
                )
    if s.bloom_profile and s.preset == "GAME":
        with open(bpy.path.abspath(s.bloom_profile), encoding="utf8") as f:
            profile = json.load(f)
        character.native_bloom.validate(profile)
        profile["enabled"] = profile["enabled"] and s.bloom
        ov["native_bloom"] = profile
    if s.transparent_profile and s.preset == "GAME":
        with open(bpy.path.abspath(s.transparent_profile), encoding="utf8") as f:
            profile = json.load(f)
        character.transparent_layers.validate(profile)
        ov["native_transparency"] = profile
    direction = (
        choice["config"]["stage"]["key_dir"]
        if known and not s.is_property_set("key_dir")
        else tuple(s.key_dir)
    )
    lights = None
    if known:
        lights = (
            choice["config"]["stage"]["lights"]
            if fresh and s.preview_pose
            else preview.light_state(context.scene)
        )
    hide = s.hide_weapon and (not known or s.is_property_set("hide_weapon"))
    rep = character.setup_character(
        objs,
        paths["tex"],
        paths["mats"],
        s.preset,
        ov,
        direction,
        context.scene,
        s.skin_smooth and not raw_stage,
        hide=("Weapon",) if hide else (),
    )
    weapons = []
    if auto and s.frame_weapons:
        for ob in objs:
            if ob.name in matched.values() and "weapon" in ob.name.lower():
                ob.hide_render = ob.hide_viewport = False
                weapons.append(ob.name)
    if s.eye_through > 0:
        character.setup_eye_pass(context.scene, objs)
    character.setup_compositor(
        context.scene,
        (0.8, 0.35, 0.6) if s.bloom else None,
        s.eye_through,
        s.eye_through,
    )
    if known:
        preview.finish(
            context.scene,
            objs,
            choice["config"]["stage"],
            lights,
            s.is_property_set("key_dir"),
        )
    environment = ov.get("native_environment") or {}
    placement = environment.get("registration") or {}
    if placement.get("method") == "fbx_bind_head" and not s.environment_snapshot:
        for obj in objs:
            if obj.type == "ARMATURE":
                obj[capture_import.capture_space.ANCHOR_KEY] = json.dumps(placement)
    report = dict(
        frame=str(paths["frame"] or ""),
        page=paths["page"],
        page_status=paths["page_status"],
        preview=choice["status"] if choice else None,
        bundled_outfit=choice["outfit"] if known else None,
        preview_pose=bool(known and rig.get("zzz_preview_reference_pose")),
        capture_stage_applied=bool(raw_stage),
        capture_stage=raw_stage,
        effective_inputs=sorted(ov),
        capture_inputs=sorted(auto),
        matched_draws=matched,
        matched_weapons=weapons,
        active_light=ov.get("native_light_profile"),
        shader_globals=ov.get("native_globals", {}),
        character_lut=ov.get("native_character_lut"),
        bloom=ov.get("native_bloom"),
        character_ambient=ov.get("native_character_ambient"),
        warnings=notes + rep.get("material_warnings", []),
        captured_overlay=auto.get("capture_overlay"),
        environment=environment,
        feature_draws=auto.get("capture_features", {}),
        skipped_materials=rep["skipped"],
    )
    context.scene["zzz_first_import_report"] = json.dumps(report, ensure_ascii=False)
    rep.setdefault("material_warnings", []).extend(notes)
    if (
        paths["page_status"]
        and not paths["page_light"]
        and not ov.get("native_light_profile")
    ):
        rep["material_warnings"].append(paths["page_status"])
    return rep


class ZZZTOON_OT_import(bpy.types.Operator):
    bl_idname = "zzz_toon.import_character"
    bl_label = "Import + Shade"
    bl_description = "Import the prefab FBX and build the toon shading"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.zzz_toon
        try:
            paths = _paths(s, importing=True)
            globals_snapshot = _globals(s)
            choice = paths.get("preview")
            if choice and choice["outfit"]:
                collisions = set(choice["config"]["stage"]["objects"]).intersection(
                    bpy.data.objects.keys()
                )
                if collisions:
                    raise ValueError(
                        "Outfit meshes already exist in this file. Select their rig and rebuild, or import in a new file."
                    )
        except (OSError, ValueError, OverflowError) as err:
            self.report({"ERROR"}, str(err))
            return {"CANCELLED"}
        # A stock Blender startup contains a renderable cube and light. Preserve that scene
        # when the user asks for a self-contained reference preview.
        if (
            choice
            and s.preview_pose
            and sorted(o.name for o in context.scene.objects)
            == ["Camera", "Cube", "Light"]
        ):
            target = bpy.data.scenes.new("ZZZ Outfit Preview")
            for prop in s.bl_rna.properties:
                if not prop.is_readonly and s.is_property_set(prop.identifier):
                    setattr(
                        target.zzz_toon, prop.identifier, getattr(s, prop.identifier)
                    )
            context.window.scene = target
            s = target.zzz_toon
        character.setup_scene(context.scene)
        objs = character.import_fbx(
            str(paths["fbx"]),
            str(paths["uv"]) if paths["uv"] else None,
            repair_exports=s.repair_exports,
        )
        rep = _apply(context, objs, globals_snapshot, paths)
        self.report(
            {"INFO"},
            "ZZZ Toon: %d materials, skipped %s"
            % (len(rep["materials"]), rep["skipped"]),
        )
        for message in rep.get("material_warnings", []):
            self.report({"WARNING"}, message)
        return {"FINISHED"}


class ZZZTOON_OT_apply(bpy.types.Operator):
    bl_idname = "zzz_toon.apply"
    bl_label = "Rebuild Shading on Selection"
    bl_description = (
        "Rebuild materials / outlines on the selected character (select its armature)"
    )
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        objs = _objs(context)
        if not any(o.type == "MESH" for o in objs):
            self.report({"ERROR"}, "Select the character's armature or meshes")
            return {"CANCELLED"}
        try:
            paths = _paths(context.scene.zzz_toon)
            globals_snapshot = _globals(context.scene.zzz_toon)
            baked = next(
                (
                    o
                    for o in objs
                    if o.type == "ARMATURE" and o.get(capture_preview.STAGE)
                ),
                None,
            )
            if (
                baked
                and paths["frame"]
                and json.loads(baked[capture_preview.STAGE])["frame"]
                != str(paths["frame"])
            ):
                raise ValueError(
                    "This static preview belongs to another capture. Import a fresh outfit for a different frame."
                )
        except (OSError, ValueError, OverflowError) as err:
            self.report({"ERROR"}, str(err))
            return {"CANCELLED"}
        rep = _apply(context, objs, globals_snapshot, paths)
        self.report(
            {"INFO"},
            "ZZZ Toon: %d materials, skipped %s"
            % (len(rep["materials"]), rep["skipped"]),
        )
        for message in rep.get("material_warnings", []):
            self.report({"WARNING"}, message)
        return {"FINISHED"}


class ZZZTOON_OT_light(bpy.types.Operator):
    bl_idname = "zzz_toon.key_light"
    bl_label = "Set Key Light"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        character.ensure_key_light(context.scene, tuple(context.scene.zzz_toon.key_dir))
        return {"FINISHED"}


class ZZZTOON_PT_panel(bpy.types.Panel):
    bl_label = "ZZZ Toon"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "ZZZ Toon"

    def draw(self, context):
        scene = context.scene
        s = scene.zzz_toon
        en = wardrobe_language.is_en(s)
        tr = lambda value: wardrobe_language.text(s, value)
        layout = self.layout

        # Top utility bar: global-synced single-language switch + quick preferences icon
        top = layout.row(align=True)
        lang_row = top.row(align=True)
        lang_row.prop(s, "wardrobe_language", expand=True)
        pref_op = top.operator(
            "preferences.addon_show", text="", icon="PREFERENCES", emboss=True
        )
        pref_op.module = __package__

        is_wardrobe = bool(scene.camera and wardrobe.KEY in scene.camera)
        is_generic = wardrobe_slots.input_role(s) == generic_assets.ROLE
        prefs = preferences.get_prefs()

        # 1. Viewing / Showcase state (expanded by default on built preview scenes)
        if is_wardrobe:
            ph, pb = layout.panel("zzz_panel_preview", default_closed=False)
            ph.label(
                text="Preview & Camera" if en else "预览与镜头",
                icon="CAMERA_DATA",
                translate=False,
            )
            if pb is not None:
                cta = pb.row()
                cta.scale_y = 1.35
                cta.operator(
                    "zzz_toon.fullscreen_preview",
                    translate=False,
                    text=tr("进入全屏预览"),
                    icon="FULLSCREEN_ENTER",
                )
                pb.prop(
                    s,
                    "wardrobe_zoom",
                    translate=False,
                    text=tr("全身 ↔ 近景"),
                    slider=True,
                )
                mrow = pb.row(align=True)
                mrow.prop(s, "wardrobe_viewport_mode", expand=True)
                if (
                    s.wardrobe_viewport_mode == "FAST"
                    and wardrobe.has_active_viewport_smooth(scene)
                ):
                    pb.operator(
                        "zzz_toon.apply_viewport_mode",
                        translate=False,
                        text=tr("关闭视口细分以加速"),
                        icon="MOD_SUBSURF",
                    )

                # Compact showcase / export strip
                sbox = pb.box()
                if wardrobe_showcase.has_page_wrap(scene):
                    bg_row = sbox.row(align=True)
                    bg_row.label(text="BG" if en else "背景", translate=False)
                    bg_seg = bg_row.row(align=True)
                    bg_seg.prop(s, "wardrobe_bg_mode", expand=True)
                    if s.wardrobe_bg_mode == "SOLID":
                        crow = sbox.row()
                        crow.use_property_split = True
                        crow.use_property_decorate = False
                        crow.prop(
                            s,
                            "wardrobe_bg_color",
                            text="Color" if en else "颜色",
                            translate=False,
                        )
                t_bloom = wardrobe_showcase.has_bloom(scene)
                t_out = wardrobe_showcase.has_outlines(scene)
                if t_bloom or t_out:
                    trow = sbox.row(align=True)
                    if t_bloom:
                        trow.prop(
                            s,
                            "wardrobe_show_bloom",
                            text="Bloom",
                            toggle=True,
                            icon="LIGHT_SUN",
                            translate=False,
                        )
                    if t_out:
                        trow.prop(
                            s,
                            "wardrobe_show_outlines",
                            text="Outlines" if en else "描边",
                            toggle=True,
                            icon="MOD_SOLIDIFY",
                            translate=False,
                        )
                sbox.operator(
                    "zzz_toon.render_still",
                    text="Render still (F12)" if en else "渲染静帧 (F12)",
                    icon="RENDER_STILL",
                    translate=False,
                )

                wheel_on = prefs.scroll_zoom if prefs is not None else True
                hint = (
                    ("Wheel zoom · Space play" if en else "相机中滚轮推拉 · 空格播放")
                    if wheel_on
                    else (
                        "Space to play (wheel zoom off)"
                        if en
                        else "空格播放（滚轮推拉已关）"
                    )
                )
                pb.label(translate=False, text=hint, icon="INFO")
        elif wardrobe.stencil_runtime.KEY in scene:
            vbox = layout.box()
            vbox.label(
                text="Viewport accuracy" if en else "视口精度",
                icon="SHADING_RENDERED",
                translate=False,
            )
            vbox.row(align=True).prop(s, "wardrobe_viewport_mode", expand=True)
            if (
                s.wardrobe_viewport_mode == "FAST"
                and wardrobe.has_active_viewport_smooth(scene)
            ):
                vbox.operator(
                    "zzz_toon.apply_viewport_mode",
                    translate=False,
                    text=tr("关闭视口细分以加速"),
                    icon="MOD_SUBSURF",
                )

        # Promote Generic slot inspector when viewing a built Generic project
        if is_wardrobe and is_generic and s.assets_generic.inspection_rows:
            slot_inspector.draw(layout, s)

        # 2. Build / Rebuild section (open on empty/starter scenes, collapsed on built previews)
        bh, bb = layout.panel("zzz_panel_build", default_closed=is_wardrobe)
        bh.label(
            text=(
                ("Rebuild / Replace assets" if en else "重新构建 / 替换资产")
                if is_wardrobe
                else ("Build outfit preview" if en else "构建服装预览")
            ),
            icon="FILE_REFRESH" if is_wardrobe else "SCENE_DATA",
            translate=False,
        )
        if bb is not None:
            role_row = bb.row()
            role_row.use_property_split = True
            role_row.use_property_decorate = False
            role_row.prop(s, "wardrobe_selection", translate=False, text=tr("角色"))
            if is_generic:
                generic_assets.draw(
                    bb,
                    s,
                    include_inspector=not is_wardrobe,
                    include_reports=not is_wardrobe,
                )
            else:
                wardrobe_slots.draw(bb, s)

            bb.separator(factor=0.5)
            out_col = bb.column(align=True)
            out_col.use_property_split = True
            out_col.use_property_decorate = False
            out_col.prop(
                s,
                "wardrobe_output",
                translate=False,
                text=tr("工程目录"),
                placeholder="Default Blender data folder" if en else "默认用户数据目录",
            )
            opt_row = bb.row(align=True)
            opt_row.prop(
                s,
                "wardrobe_overwrite",
                text=tr("覆盖上次生成的文件"),
                translate=False,
            )
            opt_row.prop(
                s,
                "wardrobe_open_new_window",
                text=tr("在新窗口打开"),
                translate=False,
            )

            # Zero-I/O readiness summary for preset outfits
            if not is_generic:
                filled, total, missing = wardrobe_slots.readiness(s)
                rbox = bb.box()
                if not missing:
                    rbox.label(
                        text=(
                            f"Base inputs ready ({filled}/{total})"
                            if en
                            else f"基础文件已就绪 ({filled}/{total})"
                        ),
                        icon="CHECKMARK",
                        translate=False,
                    )
                else:
                    preview_miss = (", " if en else "、").join(missing[:3])
                    extra = f" +{len(missing) - 3}" if len(missing) > 3 else ""
                    summary = (
                        f"Base {filled}/{total} · missing: {preview_miss}{extra}"
                        if en
                        else f"基础 {filled}/{total} · 缺：{preview_miss}{extra}"
                    )
                    slot_inspector._wrapped_label(
                        rbox, summary, icon="ERROR", width=34, alert=True
                    )

            job_info = wardrobe.active_job_info(scene)
            if job_info is not None:
                stage_msg, elapsed = job_info
                pbox = bb.box()
                prow = pbox.row(align=True)
                prow.label(
                    text=f"{tr(stage_msg)} ({elapsed:.0f}s)",
                    icon="TIME",
                    translate=False,
                )
                prow.operator("zzz_toon.cancel_wardrobe", text="", icon="CANCEL")
            else:
                btn_row = bb.row()
                btn_row.scale_y = 1.35
                btn_text = tr(
                    "配置并更新当前预览" if is_wardrobe else "配置并打开服装预览"
                )
                btn_row.operator(
                    "zzz_toon.configure_wardrobe",
                    translate=False,
                    text=btn_text,
                    icon="PLAY" if is_wardrobe else "SCENE_DATA",
                )

            if s.wardrobe_status and job_info is None:
                slot_inspector._wrapped_label(
                    bb,
                    tr(s.wardrobe_status),
                    icon="INFO"
                    if "已生成" in s.wardrobe_status or "Built" in s.wardrobe_status
                    else "ERROR",
                    width=34,
                    alert=not (
                        "已生成" in s.wardrobe_status
                        or "Built" in s.wardrobe_status
                        or "取消" in s.wardrobe_status
                    ),
                )
            if s.wardrobe_result:
                res_box = bb.box()
                rrow = res_box.row(align=True)
                rrow.prop(s, "wardrobe_result", translate=False, text=tr("生成的工程"))
                orow = res_box.row(align=True)
                op_cur = orow.operator(
                    "zzz_toon.open_generated_preview",
                    text="Open here" if en else "当前窗口打开",
                    icon="FILE_FOLDER",
                    translate=False,
                )
                op_cur.new_window = False
                op_new = orow.operator(
                    "zzz_toon.open_generated_preview",
                    text="New window" if en else "新窗口打开",
                    icon="WINDOW",
                    translate=False,
                )
                op_new.new_window = True

        # 3. Last Generic build report at bottom when viewing a built scene
        if is_wardrobe and is_generic:
            generic_assets.draw_reports(layout, s)


CLASSES = (
    *preferences.CLASSES,
    *wardrobe_slots.CLASSES,
    *generic_assets.CLASSES,
    *wardrobe_showcase.CLASSES,
    ZZZToonSettings,
    wardrobe.ZZZ_OT_wardrobe_zoom,
    wardrobe.ZZZ_OT_apply_viewport_mode,
    wardrobe.ZZZ_OT_cancel_wardrobe,
    wardrobe.ZZZ_OT_open_generated_preview,
    wardrobe.ZZZ_OT_wardrobe,
    fullscreen.ZZZ_OT_fullscreen,
    ZZZTOON_PT_panel,
)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.zzz_toon = PointerProperty(type=ZZZToonSettings)
    wardrobe.register_keys()
    fullscreen.register()
    from . import stencil_runtime

    stencil_runtime.register()
    from . import native_sampling

    native_sampling.register()


def unregister():
    fullscreen.unregister()
    wardrobe.unregister_keys()
    generic_assets.unregister_scans()
    wardrobe_showcase.clear_pending()
    from . import stencil_runtime

    stencil_runtime.unregister()
    from . import native_sampling

    native_sampling.unregister()
    del bpy.types.Scene.zzz_toon
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
