"""File inputs, folder auto-fill, and FP16 EXR mip cache for the animated wardrobe presets."""

from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

import bpy
from bpy.props import BoolProperty, StringProperty

from . import preferences, preview, wardrobe_language

DATA = Path(__file__).with_name("wardrobe_data")
ROLES = ("Remielle", "Velina", "Vivian")
REQUIRED_PARTS = ("脸部与眼睛", "头发", "服装", "武器与羽翼", "MatCap")
OPTIONAL_PARTS = ("滚动背景", "颜色与细纹", "采样图集", "几何辅助数据")
PARTS = (
    "脸部与眼睛",
    "头发",
    "服装",
    "武器与羽翼",
    "MatCap",
    "采样图集",
    "颜色与细纹",
    "滚动背景",
    "几何辅助数据",
)
SOURCE_NAMES = json.loads((DATA / "slots.json").read_text(encoding="utf8"))
CHANNEL = {"D": "底色", "N": "法线与光照", "M": "材质遮罩", "A": "辅助通道"}
IMAGE_EXTS = frozenset(
    (".png", ".tga", ".tif", ".tiff", ".jpg", ".jpeg", ".exr", ".dds", ".bmp", ".webp")
)
_SCAN_SKIP_DIRS = frozenset((".git", "__pycache__", ".ruff_cache", "node_modules"))
_SCAN_MAX_FILES = 20000


@dataclass(frozen=True)
class Slot:
    prop: str
    name: str
    title: str
    group: str
    default: Path | None = None
    fingerprint: str = ""
    usage: str = ""
    default_exists: bool = False


def texture_label(name):
    stem = Path(name).stem
    lower = stem.lower()
    if "matcap" in lower:
        return "MatCap", stem.split("_", 2)[-1]
    if "lightmap" in lower:
        return PARTS[0], "面部光照图"
    if stem.startswith("Eye_"):
        return PARTS[0], "眼睛颜色查找表"
    channel = CHANNEL[stem.rsplit("_", 1)[1]]
    if "face" in lower:
        return PARTS[0], "脸部 · " + channel
    if "hair" in lower:
        return PARTS[1], "头发 · " + channel
    if "body" in lower:
        number = re.search(r"(\d+)_[DNMA]$", stem).group(1)
        return PARTS[2], "服装 " + number + " · " + channel
    return PARTS[3], ("羽翼" if "wing" in lower else "武器") + " · " + channel


def texture_metadata(role, name):
    group, label = texture_label(name)
    usage = SOURCE_NAMES["matcaps"][role].get(name, {})
    if usage:
        label = "MatCap " + label + " · " + usage["parts"]
    return group, label, usage


def geometry_files(cfg):
    prep, inputs = cfg["prepare"], cfg["inputs"]
    outline = prep.get("rest_outline") or inputs["native_outline"]
    for table, label in [
        (prep.get("replace_mesh", {}), "原始网格"),
        (outline.get("mesh_inputs", {}), "描边网格"),
        (inputs.get("native_surface", {}).get("mesh_inputs", {}), "表面顶点数据"),
        (inputs.get("native_face", {}).get("mesh_inputs", {}), "脸部顶点数据"),
        (inputs.get("native_face_layers", {}).get("eye_inputs", {}), "眼部顶点数据"),
    ]:
        for obj, entry in table.items():
            yield entry, "path", obj + " · " + label
            if label == "表面顶点数据" and entry.get("source"):
                yield entry, "source", obj + " · 辅助 UV 数据"
    receiver = inputs.get("native_face", {}).get("receiver", {})
    if receiver.get("red_path"):
        yield receiver, "red_path", "面部投影遮挡数据"


def geometry_key(path):
    return "geo_" + Path(path).name.lower().replace(".", "_")


def _slot(prop, name, title, group, default=None, fingerprint="", usage=""):
    exists = bool(default and default.is_file())
    return Slot(prop, name, title, group, default, fingerprint, usage, exists)


@lru_cache(maxsize=3)
def slots(role):
    index = json.loads((preview.DATA / "index.json").read_text(encoding="utf8"))[
        "outfits"
    ][role]
    cfg = json.loads((preview.DATA / role / "preview.json").read_text(encoding="utf8"))
    inputs = cfg["inputs"]

    def packed(ref):
        assert ref.startswith("@")
        return preview.DATA / ref[1:]

    known = cfg["prepare"].get("texture")
    replacement = packed(known) if known else None
    result = []
    for name in SOURCE_NAMES[role]:
        default = replacement if replacement and replacement.name == name else None
        has_default = bool(default and default.is_file())
        group, label, usage = texture_metadata(role, name)
        digest = preview.digest(default) if has_default else index["textures"][name]
        result.append(
            Slot(
                "tex_" + Path(name).stem.lower(),
                name,
                label,
                group,
                default if has_default else None,
                digest,
                usage.get("slots", ""),
                has_default,
            )
        )
    if index["uv"]:
        result.append(
            _slot("uv", "uv", "辅助 UV 模型 FBX", "模型", DATA / role / "uv.fbx")
        )
    result.append(
        _slot(
            "lut",
            "lut",
            "角色调色 LUT",
            "颜色与细纹",
            packed(inputs["native_character_lut"]["texture"]),
        )
    )
    if inputs.get("character_overlay"):
        result.append(
            _slot(
                "overlay",
                "overlay",
                "表面细纹",
                "颜色与细纹",
                packed(inputs["character_overlay"]),
            )
        )
    atlases = {}
    for material in inputs["native_sampling"]["materials"].values():
        for name, item in material.items():
            path = packed(item["atlas"])
            if name in atlases and atlases[name] != path:
                raise ValueError("Multiple wardrobe mip layouts for " + name)
            atlases[name] = path
    for name, path in atlases.items():
        prop = "mip_" + Path(name).stem.lower()
        result.append(_slot(prop, prop, texture_label(name)[1], "采样图集", path))
    for key, title in [
        ("large", "大字图案"),
        ("small", "小字图案"),
        ("screen_shade", "背景明暗底图"),
    ]:
        result.append(_slot(key, key, title, "滚动背景", DATA / (key + ".png")))
    geometry = {}
    for entry, key, title in geometry_files(cfg):
        path = packed(entry[key])
        prop = geometry_key(path)
        if prop in geometry and geometry[prop].default != path:
            raise ValueError("Geometry slot collision: " + prop)
        if prop not in geometry:
            geometry[prop] = _slot(prop, prop, title, "几何辅助数据", path)
    result.extend(geometry.values())
    face = DATA / role / "face_outline.npz"
    if face.with_suffix(".json").is_file():
        result.append(
            _slot(
                "face_outline", "face_outline", "脸部轮廓顶点数据", "几何辅助数据", face
            )
        )
    return tuple(result)


def asset_type(role):
    fields = {
        key: StringProperty(name=name, subtype="FILE_PATH", description=hint)
        for key, name, hint in [
            ("model", "角色模型 FBX", "所选服装的带蒙皮与顶点色模型"),
            ("clip", "预览待机动画", "Unity .anim 或已解析的 AnimationClip JSON"),
            ("background", "整张滚动背景", "可选择一张平铺图替代三层页面素材"),
        ]
    }
    # Blender needs RNA fields at registration time, including when an old
    # named scene is opened. Register their UI schema without loading a preset.
    for name in SOURCE_NAMES[role]:
        _, label, usage = texture_metadata(role, name)
        hint = name + (" · " + usage["slots"] if usage.get("slots") else "")
        fields["tex_" + Path(name).stem.lower()] = StringProperty(
            name=label, subtype="FILE_PATH", description=hint
        )
    for prop, label, hint in SOURCE_NAMES["extra_fields"][role]:
        fields[prop] = StringProperty(name=label, subtype="FILE_PATH", description=hint)
    return type(
        "ZZZ_" + role + "Assets",
        (bpy.types.PropertyGroup,),
        {"__module__": __name__, "__annotations__": fields},
    )


def selected(settings, role):
    return getattr(settings, "assets_" + role.lower())


def input_role(settings):
    return (
        settings.wardrobe_selection
        if settings.is_property_set("wardrobe_selection")
        else settings.wardrobe_role
    )


def legacy(settings):
    """Move the old directory-based fields into a single role, once per scene."""
    if settings.get("wardrobe_slots_migrated") or not any(
        getattr(settings, k)
        for k in (
            "wardrobe_model",
            "wardrobe_idle",
            "wardrobe_background",
            "wardrobe_textures",
        )
    ):
        return
    role = settings.wardrobe_role
    if not settings.is_property_set("wardrobe_selection"):
        settings.wardrobe_selection = role
    a = selected(settings, role)
    for key, old in [
        ("model", "wardrobe_model"),
        ("clip", "wardrobe_idle"),
        ("background", "wardrobe_background"),
    ]:
        if not getattr(a, key) and getattr(settings, old):
            setattr(a, key, getattr(settings, old))
    if settings.wardrobe_textures:
        for item in slots(role):
            if (
                item.prop.startswith("tex_")
                and not item.default
                and not getattr(a, item.prop)
            ):
                setattr(
                    a,
                    item.prop,
                    str(Path(bpy.path.abspath(settings.wardrobe_textures)) / item.name),
                )
    settings["wardrobe_slots_migrated"] = True


def readiness(settings):
    """Fast in-memory check (zero disk I/O) returning (filled, total, missing_labels)."""
    role = input_role(settings)
    if role not in ROLES:
        return 0, 0, []
    assets = selected(settings, role)
    tr = lambda value: wardrobe_language.text(settings, value)
    missing = []
    total = 2
    filled = 0
    if assets.model.strip():
        filled += 1
    else:
        missing.append(tr("模型 FBX"))
    if assets.clip.strip():
        filled += 1
    else:
        missing.append(tr("待机动画"))
    for item in slots(role):
        if item.prop.startswith("tex_") and not item.default_exists:
            total += 1
            if getattr(assets, item.prop).strip():
                filled += 1
            else:
                missing.append(tr(item.title))
    return filled, total, missing


def _is_valid_clip_json(path: Path):
    low = path.name.casefold()
    if low.startswith("mat_"):
        return False
    try:
        if path.stat().st_size > 64 * 1024 * 1024:
            return False
        with path.open(encoding="utf-8-sig") as stream:
            raw = json.load(stream)
        if (
            not isinstance(raw, dict)
            or not isinstance(raw.get("rot"), dict)
            or not raw["rot"]
        ):
            return False
        from . import clip_io

        clip_io.load(path)
        return True
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def _walk_folder(root: Path):
    by_name = {}
    by_stem_img = {}
    fbxs = []
    anims = []
    json_clips = []
    count = 0
    truncated = False
    incomplete = False

    def _on_error(_err):
        nonlocal incomplete
        incomplete = True

    for dirpath, dirnames, filenames in os.walk(
        root, followlinks=False, onerror=_on_error
    ):
        if incomplete:
            return by_name, by_stem_img, fbxs, anims, json_clips, truncated, True
        kept_dirs = []
        for d in dirnames:
            if d in _SCAN_SKIP_DIRS:
                continue
            try:
                if Path(dirpath, d).is_symlink():
                    continue
            except OSError:
                return by_name, by_stem_img, fbxs, anims, json_clips, truncated, True
            kept_dirs.append(d)
        dirnames[:] = kept_dirs
        for fname in filenames:
            count += 1
            if count > _SCAN_MAX_FILES:
                truncated = True
                return (
                    by_name,
                    by_stem_img,
                    fbxs,
                    anims,
                    json_clips,
                    truncated,
                    incomplete,
                )
            full = Path(dirpath, fname)
            try:
                if full.is_symlink():
                    continue
                resolved = full.resolve()
            except OSError:
                return by_name, by_stem_img, fbxs, anims, json_clips, truncated, True
            low = fname.casefold()
            by_name.setdefault(low, []).append(resolved)
            ext = full.suffix.lower()
            if ext in IMAGE_EXTS:
                by_stem_img.setdefault(full.stem.casefold(), []).append(resolved)
            elif ext == ".fbx":
                fbxs.append(resolved)
            elif ext == ".anim":
                anims.append(resolved)
            elif ext == ".json":
                json_clips.append(resolved)
    return by_name, by_stem_img, fbxs, anims, json_clips, truncated, incomplete


def _pick_unique(candidates, prefer_fn=None):
    unique = list(dict.fromkeys(candidates))
    if not unique:
        return None, False
    if len(unique) == 1:
        return unique[0], False
    if prefer_fn is not None:
        preferred = [p for p in unique if prefer_fn(p)]
        if len(preferred) == 1:
            return preferred[0], False
    return None, True


def autofill_from_folder(
    settings, folder: Path, *, include_optional=True, overwrite_existing=False
):
    """Populate matching preset slots from a directory tree. Never guesses on ambiguity."""
    role = input_role(settings)
    if role not in ROLES:
        return dict(
            matched=0, ambiguous=0, truncated=False, incomplete=False, filled=0, total=0
        )
    assets = selected(settings, role)
    role_key = role.casefold()
    by_name, by_stem_img, fbxs, anims, json_clips, truncated, incomplete = _walk_folder(
        folder
    )
    if truncated or incomplete:
        # Stop before writing any slot: a partial tree cannot establish uniqueness.
        filled, total, _ = readiness(settings)
        return dict(
            matched=0,
            ambiguous=0,
            truncated=truncated,
            incomplete=incomplete,
            filled=filled,
            total=total,
        )
    planned = []
    ambiguous = 0

    def assign(prop, path):
        if path is None:
            return
        cur = getattr(assets, prop, "").strip()
        if cur and not overwrite_existing:
            return
        value = str(path)
        if cur != value:
            planned.append((prop, value))

    # 1. Main model FBX (exclude dedicated uv.fbx files)
    if overwrite_existing or not assets.model.strip():
        main_fbxs = [
            p
            for p in fbxs
            if p.name.casefold() != "uv.fbx" and not p.stem.casefold().endswith("_uv")
        ]
        pick, amb = _pick_unique(
            main_fbxs,
            lambda p: role_key in p.stem.casefold() and "ui" in p.stem.casefold(),
        )
        if pick is None and amb:
            pick, amb = _pick_unique(main_fbxs, lambda p: role_key in p.stem.casefold())
        assign("model", pick)
        if amb:
            ambiguous += 1

    # 2. Idle clip (.anim, or validated parsed AnimationClip .json)
    if overwrite_existing or not assets.clip.strip():
        clip_candidates = list(anims)
        if not clip_candidates and json_clips:
            clip_candidates = [p for p in json_clips if _is_valid_clip_json(p)]
        pick, amb = _pick_unique(
            clip_candidates,
            lambda p: (
                role_key in p.stem.casefold()
                and "idle" in p.stem.casefold()
                and "loop" in p.stem.casefold()
            ),
        )
        if pick is None and amb:
            pick, amb = _pick_unique(
                clip_candidates,
                lambda p: role_key in p.stem.casefold() and "idle" in p.stem.casefold(),
            )
        if pick is None and amb:
            pick, amb = _pick_unique(
                clip_candidates, lambda p: "idle" in p.stem.casefold()
            )
        assign("clip", pick)
        if amb:
            ambiguous += 1

    # 3. Textures and optional auxiliary slots
    for item in slots(role):
        is_tex = item.prop.startswith("tex_")
        if not is_tex and not include_optional:
            continue
        if not overwrite_existing and getattr(assets, item.prop, "").strip():
            continue
        target_name = (
            item.name if is_tex else (item.default.name if item.default else "")
        )
        if not target_name:
            continue
        hits = by_name.get(target_name.casefold(), [])
        pick, amb = _pick_unique(hits, lambda p: role_key in str(p).casefold())
        if pick is None and not amb and is_tex:
            stem_hits = by_stem_img.get(Path(target_name).stem.casefold(), [])
            pick, amb = _pick_unique(stem_hits, lambda p: role_key in str(p).casefold())
        if pick is not None:
            assign(item.prop, pick)
        elif amb:
            ambiguous += 1

    # Apply only after all discovery & JSON validation finish cleanly.
    for prop, value in planned:
        setattr(assets, prop, value)
    matched = len(planned)
    filled, total, _ = readiness(settings)
    return dict(
        matched=matched,
        ambiguous=ambiguous,
        truncated=truncated,
        incomplete=False,
        filled=filled,
        total=total,
    )


class ZZZ_OT_autofill_wardrobe(bpy.types.Operator):
    bl_idname = "zzz_toon.autofill_wardrobe"
    bl_label = "从文件夹自动匹配"
    bl_description = (
        "递归扫描所选文件夹，按文件名自动填充模型、待机动画与贴图（重名项跳过以免误填）"
    )
    bl_options = {"REGISTER", "UNDO"}

    directory: StringProperty(subtype="DIR_PATH")
    include_optional: BoolProperty(
        name="同时匹配可选参考文件",
        description="如存在同名 uv.fbx、LUT、采样图集或几何辅助文件，一并填充",
        default=True,
    )
    overwrite_existing: BoolProperty(
        name="覆盖已填写的槽位",
        description="关闭时仅填充空白槽位，保留你手动选好的文件",
        default=False,
    )

    @classmethod
    def description(cls, context, _properties):
        s = (
            getattr(context.scene, "zzz_toon", None)
            if context and context.scene
            else None
        )
        return wardrobe_language.pick(
            s,
            "递归扫描所选文件夹，按文件名自动填充模型、待机动画与贴图（重名项跳过）",
            "Scan a folder recursively to populate matching FBX, idle clip and textures (skips ambiguous names)",
        )

    def invoke(self, context, _event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def draw(self, context):
        en = wardrobe_language.is_en(context.scene.zzz_toon)
        col = self.layout.column()
        col.prop(
            self,
            "include_optional",
            text="Also match optional reference files"
            if en
            else "同时匹配可选参考文件",
        )
        col.prop(
            self,
            "overwrite_existing",
            text="Overwrite filled slots" if en else "覆盖已填写的槽位",
        )

    def execute(self, context):
        s = context.scene.zzz_toon
        folder = (
            Path(bpy.path.abspath(self.directory)).resolve() if self.directory else None
        )
        if not folder or not folder.is_dir():
            self.report(
                {"ERROR"},
                wardrobe_language.pick(
                    s, "请选择有效的文件夹", "Select a valid folder"
                ),
            )
            return {"CANCELLED"}
        stats = autofill_from_folder(
            s,
            folder,
            include_optional=self.include_optional,
            overwrite_existing=self.overwrite_existing,
        )
        if stats["truncated"]:
            msg = wardrobe_language.pick(
                s,
                f"目录超过 {_SCAN_MAX_FILES} 个文件，为避免重名误填未修改任何槽位；请选择更具体的角色子文件夹",
                f"Folder exceeds {_SCAN_MAX_FILES} files; aborted without modifying slots to avoid ambiguous matches. Choose a narrower subfolder.",
            )
            self.report({"WARNING"}, msg)
            return {"CANCELLED"}
        if stats.get("incomplete"):
            msg = wardrobe_language.pick(
                s,
                "扫描期间遇到无法访问的子目录，为避免漏判重名冲突未修改任何槽位；请检查权限或选择更具体的子文件夹",
                "Some subdirectories could not be read; aborted without modifying slots to avoid ambiguous matches. Check permissions or choose a narrower subfolder.",
            )
            self.report({"WARNING"}, msg)
            return {"CANCELLED"}
        missing = stats["total"] - stats["filled"]
        if wardrobe_language.is_en(s):
            msg = f"Matched {stats['matched']} file(s) · base {stats['filled']}/{stats['total']}"
            if missing:
                msg += f" ({missing} missing)"
            if stats["ambiguous"]:
                msg += f" · skipped {stats['ambiguous']} ambiguous"
        else:
            msg = f"已自动匹配 {stats['matched']} 项 · 基础 {stats['filled']}/{stats['total']}"
            if missing:
                msg += f"（仍缺 {missing} 项）"
            if stats["ambiguous"]:
                msg += f" · 跳过 {stats['ambiguous']} 项重名冲突"
        self.report({"WARNING" if stats["ambiguous"] else "INFO"}, msg)
        return {"FINISHED"}


class ZZZ_OT_clear_wardrobe_slots(bpy.types.Operator):
    bl_idname = "zzz_toon.clear_wardrobe_slots"
    bl_label = "清空当前角色槽位"
    bl_description = "清空当前所选角色的模型、动画与贴图路径（不会删除磁盘文件）"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def description(cls, context, _properties):
        s = (
            getattr(context.scene, "zzz_toon", None)
            if context and context.scene
            else None
        )
        return wardrobe_language.pick(
            s,
            "清空当前所选角色的模型、动画与贴图路径（不会删除磁盘文件）",
            "Clear all filled file paths for the selected character (never deletes files on disk)",
        )

    def execute(self, context):
        s = context.scene.zzz_toon
        role = input_role(s)
        if role not in ROLES:
            return {"CANCELLED"}
        assets = selected(s, role)
        for key in ("model", "clip", "background"):
            setattr(assets, key, "")
        for item in slots(role):
            setattr(assets, item.prop, "")
        self.report(
            {"INFO"},
            wardrobe_language.pick(
                s, f"已清空 {role} 的路径槽位", f"Cleared file slots for {role}"
            ),
        )
        return {"FINISHED"}


def request(settings):
    legacy(settings)
    role = input_role(settings)
    a = selected(settings, role)
    missing = []

    def path(raw, title):
        target = Path(bpy.path.abspath(raw)).resolve() if raw else None
        if not target or not target.is_file():
            missing.append(title)
            return ""
        return str(target)

    base, extra = {}, {}
    model = path(a.model, "角色模型 FBX")
    clip = path(a.clip, "预览待机动画")
    background = path(a.background, "整张滚动背景") if a.background else None
    for item in slots(role):
        value = getattr(a, item.prop)
        if item.prop.startswith("tex_"):
            base[item.name] = path(
                value or str(item.default or ""), item.title + " (" + item.name + ")"
            )
        elif value and not (background and item.group == "滚动背景"):
            extra[item.prop] = path(value, item.title)
    if missing:
        raise ValueError(
            wardrobe_language.text(settings, "请填写有效文件：" + "、".join(missing))
        )
    if Path(model).suffix.lower() != ".fbx":
        raise ValueError(wardrobe_language.text(settings, "角色模型槽需要 FBX 文件"))
    if Path(clip).suffix.lower() not in (".anim", ".json"):
        raise ValueError(
            wardrobe_language.text(
                settings, "预览待机动画槽需要 Unity .anim 或 AnimationClip JSON"
            )
        )
    prefs = preferences.get_prefs()
    return dict(
        language=settings.wardrobe_language,
        role=role,
        model=model,
        clip=clip,
        background=background,
        textures=base,
        extras=extra,
        mip_cache_dir=str(preferences.resolve_mip_cache_dir()),
        pack_derived_mips=bool(prefs.pack_derived_mips) if prefs else False,
    )


def save_inputs(settings, req):
    role = req["role"]
    settings.wardrobe_language = req.get("language", "ZH")
    settings.wardrobe_role = settings.wardrobe_selection = role
    a = selected(settings, role)
    for key in ("model", "clip", "background"):
        setattr(a, key, req.get(key) or "")
    for item in slots(role):
        if item.prop.startswith("tex_"):
            value = req["textures"][item.name]
            if item.default and Path(value) == item.default:
                value = ""
        else:
            value = req.get("extras", {}).get(item.prop, "")
        setattr(a, item.prop, value)
    settings["wardrobe_slots_migrated"] = True


def character_matches(role, textures, extras):
    for item in slots(role):
        if item.prop.startswith("tex_"):
            if preview.digest(Path(textures[item.name])) != item.fingerprint:
                return False
        elif item.group != "滚动背景" and item.prop in extras:
            path = Path(extras[item.prop])
            if path != item.default and (
                not item.default.is_file()
                or preview.digest(path) != preview.digest(item.default)
            ):
                return False
    return True


def load_image(params, name, noncolor):
    cache = params.setdefault("_wardrobe_images", {})
    key = (name, noncolor)
    if key not in cache:
        path = params["wardrobe_texture_files"][name]
        image = bpy.data.images.load(path, check_existing=False)
        if min(image.size) <= 0:
            raise ValueError("图片无法解码：" + name + " — " + path)
        image.name = name
        image["zzz_wardrobe_slot"] = name
        image.colorspace_settings.name = "Non-Color" if noncolor else "sRGB"
        image.alpha_mode = "CHANNEL_PACKED"
        cache[key] = image
    return cache[key]


_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")


def _source_mip_digest(source, w, h, is_srgb, raw_pixels=None):
    """Hash decoded float32 pixels so external and packed sources yield identical digests."""
    import numpy as np

    hasher = hashlib.sha256()
    if raw_pixels is None:
        raw_pixels = np.empty((h, w, 4), np.float32)
        source.pixels.foreach_get(raw_pixels.ravel())
    hasher.update(np.ascontiguousarray(raw_pixels, dtype=np.float32).tobytes())
    hasher.update(f"|{w}x{h}|srgb={int(is_srgb)}|fp16_zip_v2".encode("ascii"))
    return hasher.hexdigest(), raw_pixels


def _tag_mip_image(image, slot_name):
    image.name = "Mip · " + slot_name
    image["zzz_mip_source_slot"] = slot_name
    image.colorspace_settings.name = "Non-Color"
    image.alpha_mode = "CHANNEL_PACKED"
    image.use_half_precision = True
    return image


def _load_cached_mip(cache_path: Path, w: int, h: int, slot_name: str):
    if not cache_path.is_file():
        return None
    try:
        cached = bpy.data.images.load(str(cache_path), check_existing=False)
    except RuntimeError:
        return None
    if tuple(cached.size) != (w, 2 * h) or not cached.is_float:
        bpy.data.images.remove(cached)
        return None
    return _tag_mip_image(cached, slot_name)


def _save_fp16_zip_exr(image, dest: Path):
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.parent / f".{dest.stem}.{os.getpid()}.{uuid.uuid4().hex[:8]}.exr"
    tmp_scene = bpy.data.scenes.new("ZZZ_MipExport")
    try:
        tmp_scene.display_settings.display_device = "sRGB"
        tmp_scene.view_settings.view_transform = "Raw"
        tmp_scene.view_settings.exposure = 0.0
        tmp_scene.view_settings.gamma = 1.0
        img_set = tmp_scene.render.image_settings
        img_set.media_type = "IMAGE"
        img_set.file_format = "OPEN_EXR"
        img_set.color_mode = "RGBA"
        img_set.color_depth = "16"
        img_set.exr_codec = "ZIP"
        image.save_render(filepath=str(tmp_path), scene=tmp_scene)
        try:
            os.replace(tmp_path, dest)
        except PermissionError:
            if not dest.is_file():
                raise
    finally:
        bpy.data.scenes.remove(tmp_scene)
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass


def _record_mip_source(image, digest, is_srgb):
    # Store only immutable verification metadata (never document-controlled write paths).
    image["zzz_mip_digest"] = digest
    image["zzz_mip_source_srgb"] = bool(is_srgb)
    return image


def restore_missing_mips(*, allow_external=False):
    """Regenerate missing cached mip EXRs strictly inside the user's configured cache folder.

    Never probes or loads arbitrary document-supplied filesystem/UNC paths on file open:
    only inspects ``user_cache_dir / zzz_mip_<digest>.exr`` and verifies candidates from
    packed or already-resident image buffers unless ``allow_external=True``.
    """
    user_cache_dir = preferences.resolve_mip_cache_dir()
    rebuilt_count = 0
    for im in list(bpy.data.images):
        slot = im.get("zzz_mip_source_slot")
        if not slot or im.packed_file or not im.filepath:
            continue
        want_srgb = im.get("zzz_mip_source_srgb")
        want_digest = im.get("zzz_mip_digest", "")
        if (
            want_srgb is None
            or not isinstance(want_digest, str)
            or not _DIGEST_RE.match(want_digest)
        ):
            continue
        expected_name = f"{preferences.MIP_CACHE_PREFIX}{want_digest}.exr"
        # Pure lexical basename check: never stat/resolve untrusted document paths.
        raw_name = im.filepath.replace("\\", "/").rsplit("/", 1)[-1]
        if raw_name != expected_name:
            continue
        expected_path = user_cache_dir / expected_name
        if expected_path.is_file():
            cur_norm = os.path.normcase(os.path.normpath(bpy.path.abspath(im.filepath)))
            exp_norm = os.path.normcase(os.path.normpath(str(expected_path)))
            if cur_norm != exp_norm:
                im.filepath = str(expected_path)
                im.colorspace_settings.name = "Non-Color"
                im.alpha_mode = "CHANNEL_PACKED"
                im.use_half_precision = True
                im.reload()
            continue
        want_srgb = bool(want_srgb)
        src_im = None
        src_pixels = None
        for other in bpy.data.images:
            if other == im or other.get("zzz_wardrobe_slot") != slot:
                continue
            if not allow_external and other.packed_file is None and not other.has_data:
                continue
            ow, oh = other.size
            if ow != oh or ow < 2 or ow & (ow - 1):
                continue
            other_srgb = not other.is_float and other.colorspace_settings.name == "sRGB"
            if other_srgb != want_srgb:
                continue
            try:
                cand_digest, cand_pixels = _source_mip_digest(other, ow, oh, other_srgb)
            except (OSError, RuntimeError):
                continue
            if cand_digest == want_digest:
                src_im = other
                src_pixels = cand_pixels
                break
        if src_im is None:
            continue
        try:
            rebuilt = make_atlas(
                src_im,
                cache_dir=str(user_cache_dir),
                pack=False,
                _raw_pixels=src_pixels,
                _digest=want_digest,
            )
            if rebuilt.filepath and not rebuilt.packed_file:
                try:
                    im.filepath = rebuilt.filepath
                    im.colorspace_settings.name = "Non-Color"
                    im.alpha_mode = "CHANNEL_PACKED"
                    im.use_half_precision = True
                    im.reload()
                finally:
                    bpy.data.images.remove(rebuilt)
            else:
                # Remap users directly to the valid packed fallback (missing file-backed
                # images cannot be scaled in-place in Blender 5.3).
                orig_name = im.name
                im.user_remap(rebuilt)
                bpy.data.images.remove(im)
                rebuilt.name = orig_name
            rebuilt_count += 1
        except (OSError, RuntimeError, ValueError):
            continue
    return rebuilt_count


def make_atlas(source, *, cache_dir=None, pack=None, _raw_pixels=None, _digest=""):
    """Generate or reuse an FP16 ZIP-compressed EXR linear mip chain for a source image."""
    import numpy as np

    w, h = source.size
    slot_name = source.get("zzz_wardrobe_slot") or source.name
    if w != h or w < 2 or w & (w - 1):
        raise ValueError(
            "此槽使用偏置 Mip 采样，需要边长为 2 的幂的方形贴图：" + slot_name
        )
    if pack is None:
        prefs = preferences.get_prefs()
        pack = bool(prefs.pack_derived_mips) if prefs else False
    is_srgb = not source.is_float and source.colorspace_settings.name == "sRGB"
    target_dir = None if pack else preferences.resolve_mip_cache_dir(cache_dir or "")
    raw_pixels = _raw_pixels
    cache_path = None
    digest = _digest
    if target_dir is not None:
        if not digest:
            digest, raw_pixels = _source_mip_digest(
                source, w, h, is_srgb, raw_pixels=raw_pixels
            )
        cache_path = target_dir / f"{preferences.MIP_CACHE_PREFIX}{digest}.exr"
        hit = _load_cached_mip(cache_path, w, h, slot_name)
        if hit is not None:
            return _record_mip_source(hit, digest, is_srgb)

    pixels = np.zeros((2 * h, w, 4), np.float32)
    # Blender exposes byte image pixels as normalized stored bytes, even for sRGB.
    if raw_pixels is not None:
        pixels[:h] = raw_pixels
    else:
        source.pixels.foreach_get(pixels[:h].reshape(-1))
    if not digest:
        digest, _ = _source_mip_digest(source, w, h, is_srgb, raw_pixels=pixels[:h])
    if is_srgb:
        rgb = pixels[:h, :, :3]
        rgb[:] = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    size = h
    while size > 1:
        low = 2 * h - 2 * size
        half = size // 2
        pixels[low + size : low + size + half, :half] = (
            pixels[low : low + size, :size]
            .reshape(half, 2, half, 2, 4)
            .mean(axis=(1, 3))
        )
        size = half

    image = bpy.data.images.new(
        "Mip · " + slot_name, w, 2 * h, alpha=True, float_buffer=True, is_data=True
    )
    image.file_format = "OPEN_EXR"
    _tag_mip_image(image, slot_name)
    image.pixels.foreach_set(pixels.reshape(-1))
    image.update()

    if cache_path is not None:
        try:
            _save_fp16_zip_exr(image, cache_path)
            loaded = _load_cached_mip(cache_path, w, h, slot_name)
            if loaded is not None:
                bpy.data.images.remove(image)
                return _record_mip_source(loaded, digest, is_srgb)
        except (OSError, RuntimeError):
            # Fall back safely to packed EXR on read-only or restricted cache paths.
            pass
    image.pack()
    return _record_mip_source(image, digest, is_srgb)


def configure_inputs(role, cfg, req):
    """Apply manual bindings before material construction, including biased texture sampling."""
    extra = req.get("extras", {})
    textures = req["textures"]
    inputs = cfg["inputs"]
    for entry, key, _ in geometry_files(cfg):
        prop = geometry_key(entry[key])
        if prop in extra:
            entry[key] = extra[prop]
    inputs["wardrobe_texture_files"] = textures
    inputs["native_character_lut"]["texture"] = extra.get(
        "lut", inputs["native_character_lut"]["texture"]
    )
    if "overlay" in extra:
        inputs["character_overlay"] = extra["overlay"]
    expected = {s.name: s.fingerprint for s in slots(role) if s.prop.startswith("tex_")}
    same = {}
    cache_dir = req.get("mip_cache_dir")
    pack_mips = req.get("pack_derived_mips")
    for material in inputs["native_sampling"]["materials"].values():
        for name, item in material.items():
            atlas = extra.get("mip_" + Path(name).stem.lower())
            if atlas:
                item["atlas"] = atlas
            else:
                if name not in same:
                    same[name] = preview.digest(Path(textures[name])) == expected[name]
                if not same[name] or not Path(item["atlas"]).is_file():
                    item["derive_mips"] = True
                    if cache_dir:
                        item["mip_cache_dir"] = cache_dir
                    if pack_mips is not None:
                        item["pack_derived_mips"] = pack_mips


def _draw_slot_group(container, settings, role, assets, group, items):
    tr = lambda value: wardrobe_language.text(settings, value)
    header, body = container.panel(
        "zzz_wardrobe_" + role + "_" + str(PARTS.index(group)), default_closed=True
    )
    required = [s for s in items if not s.default_exists and s.prop.startswith("tex_")]
    if required:
        count = sum(bool(getattr(assets, s.prop).strip()) for s in required)
        icon = "CHECKMARK" if count == len(required) else "ERROR"
        header.label(
            translate=False, text=f"{tr(group)}  ({count}/{len(required)})", icon=icon
        )
    else:
        overridden = sum(bool(getattr(assets, s.prop).strip()) for s in items)
        if group == "滚动背景" and assets.background.strip():
            overridden += 1
        suffix = f"  · {overridden}" if overridden else ""
        header.label(translate=False, text=f"{tr(group)}{suffix}")
    if body is None:
        return
    if group == "滚动背景":
        row = body.row()
        row.use_property_split = True
        row.use_property_decorate = False
        row.prop(
            assets,
            "background",
            translate=False,
            text=tr("整张滚动背景"),
            placeholder=tr("使用下方三层页面素材"),
        )
        if assets.background.strip():
            return
    for item in items:
        row = body.column(align=True)
        fname = item.default.name if item.default else item.name
        is_req = item.prop.startswith("tex_") and not item.default_exists
        filled = bool(getattr(assets, item.prop).strip())
        row_hdr = row.row(align=True)
        if is_req:
            row_hdr.label(
                translate=False,
                text=f"{tr(item.title)} · {fname}",
                icon="CHECKMARK" if filled else "DOT",
            )
        else:
            row_hdr.label(translate=False, text=f"{tr(item.title)} · {fname}")
        placeholder = (
            "自动匹配或生成"
            if group in ("采样图集", "滚动背景") or item.prop == "lut"
            else ("使用内置文件" if item.default_exists else "选择文件")
        )
        field = row.row()
        field.alert = is_req and not filled
        field.prop(assets, item.prop, text="", placeholder=tr(placeholder))


def draw(layout, settings):
    tr = lambda value: wardrobe_language.text(settings, value)
    role = input_role(settings)
    assets = selected(settings, role)
    all_slots = slots(role)

    # Quick folder auto-fill & clear bar
    actions = layout.row(align=True)
    actions.operator(
        "zzz_toon.autofill_wardrobe",
        translate=False,
        text=tr("从文件夹自动匹配…"),
        icon="FILE_FOLDER",
    )
    actions.operator(
        "zzz_toon.clear_wardrobe_slots",
        translate=False,
        text="",
        icon="TRASH",
    )

    # Core required inputs (aligned Blender split layout)
    core_col = layout.column(align=True)
    core_col.use_property_split = True
    core_col.use_property_decorate = False
    m_row = core_col.row()
    m_row.alert = not assets.model.strip()
    m_row.prop(
        assets,
        "model",
        translate=False,
        text=tr("模型 FBX"),
        placeholder=tr("选择文件"),
    )
    c_row = core_col.row()
    c_row.alert = not assets.clip.strip()
    c_row.prop(
        assets, "clip", translate=False, text=tr("待机动画"), placeholder=tr("选择文件")
    )

    # Required base texture groups
    req_box = layout.box()
    req_box.label(translate=False, text=tr("基础必填贴图"), icon="TEXTURE")
    for group in REQUIRED_PARTS:
        items = [s for s in all_slots if s.group == group]
        if items:
            _draw_slot_group(req_box, settings, role, assets, group, items)

    # Optional / reference overrides grouped behind one collapsible panel
    adv_hdr, adv_body = layout.panel(
        "zzz_wardrobe_" + role + "_advanced", default_closed=True
    )
    uv_slot = next((s for s in all_slots if s.prop == "uv"), None)
    adv_count = int(bool(uv_slot and assets.uv.strip())) + int(
        bool(assets.background.strip())
    )
    for item in all_slots:
        if item.group in OPTIONAL_PARTS and getattr(assets, item.prop).strip():
            adv_count += 1
    adv_title = tr("高级 / 参考覆盖（可留空）") + (
        f"  · {adv_count}" if adv_count else ""
    )
    adv_hdr.label(translate=False, text=adv_title, icon="MODIFIER")
    if adv_body is not None:
        if uv_slot is not None:
            uv_row = adv_body.row()
            uv_row.use_property_split = True
            uv_row.use_property_decorate = False
            uv_row.prop(
                assets,
                "uv",
                translate=False,
                text=tr("辅助 UV"),
                placeholder=tr(
                    "使用内置文件" if uv_slot.default_exists else "选择文件"
                ),
            )
        for group in OPTIONAL_PARTS:
            items = [s for s in all_slots if s.group == group]
            if items:
                _draw_slot_group(adv_body, settings, role, assets, group, items)


CLASSES = (
    *(asset_type(role) for role in ROLES),
    ZZZ_OT_autofill_wardrobe,
    ZZZ_OT_clear_wardrobe_slots,
)
