"""Input slots generated from the user's FBX, independent of the outfit catalog."""

import json
import re
import shutil
import subprocess
import tempfile
import time
from functools import lru_cache
from pathlib import Path

import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    IntProperty,
    StringProperty,
)

from . import (
    assets,
    character,
    common_parts,
    preview,
    slot_inspector,
    wardrobe_language,
)

ROLE = "Generic"
CHANNELS_ZH = {
    "base": "底色",
    "normal": "法线 / 脸部光照图",
    "mask": "材质遮罩 (M)",
    "aux": "辅助通道 (A)",
    "eye": "眼睛查色表",
    **{"cap" + str(i): f"MatCap {i}" for i in range(1, 6)},
}
CHANNELS_EN = {
    "base": "Base color",
    "normal": "Normal / Face SDF",
    "mask": "Material mask (M)",
    "aux": "Aux channel (A)",
    "eye": "Eye LUT",
    **{"cap" + str(i): f"MatCap {i}" for i in range(1, 6)},
}
CHANNELS = {
    "base": ("_MainTex", "底色 / Base"),
    "normal": ("_LightTex", "法线或脸部光照图 / N or face SDF"),
    "mask": ("_OtherDataTex", "材质遮罩 / M"),
    "aux": ("_OtherDataTex2", "辅助通道 / A"),
    "eye": ("_EyeColorMap", "眼睛查色表 / Eye LUT"),
    **{
        "cap" + str(i): ("_MatCapTex" + (str(i) if i > 1 else ""), "MatCap " + str(i))
        for i in range(1, 6)
    },
}
_KINDS_ZH = (
    ("auto", "自动", ""),
    ("body", "身体或配件", ""),
    ("cloth", "透明布", ""),
    ("wing", "羽翼", ""),
    ("hair", "头发", ""),
    ("face", "脸部", ""),
    ("eye", "眼睛", ""),
    ("brow", "眉睫", ""),
    ("caster", "投影网格", ""),
)
_KINDS_EN = (
    ("auto", "Auto", ""),
    ("body", "Body or accessory", ""),
    ("cloth", "Sheer cloth", ""),
    ("wing", "Wing", ""),
    ("hair", "Hair", ""),
    ("face", "Face", ""),
    ("eye", "Eyes", ""),
    ("brow", "Brows", ""),
    ("caster", "Shadow caster", ""),
)
KINDS = [(key, title) for key, title, _ in _KINDS_ZH]
FILES = ("model", "clip", "uv", "page", "background")
IMAGE_EXT = {
    ".png",
    ".tga",
    ".tif",
    ".tiff",
    ".jpg",
    ".jpeg",
    ".exr",
    ".dds",
    ".bmp",
    ".webp",
}
_scan_jobs = []


def _kinds_items(_self, context):
    scene = getattr(context, "scene", None) if context else None
    props = getattr(scene, "zzz_toon", None) if scene else None
    return _KINDS_EN if wardrobe_language.is_en(props) else _KINDS_ZH


def _kind_label(key, en):
    table = _KINDS_EN if en else _KINDS_ZH
    return next((title for k, title, _ in table if k == key), key)


class ZZZ_GenericMaterial(bpy.types.PropertyGroup):
    part: EnumProperty(items=common_parts.choices_items, default=0, options=set())
    kind: EnumProperty(items=_kinds_items, default=0, options=set())
    material: StringProperty(subtype="FILE_PATH")
    base_hint: StringProperty()
    expanded: BoolProperty(default=False)
    for key in CHANNELS:
        __annotations__[key] = StringProperty(subtype="FILE_PATH")


class ZZZ_GenericMesh(bpy.types.PropertyGroup):
    visible: BoolProperty(default=True)
    slots: StringProperty()


class ZZZ_GenericInputs(bpy.types.PropertyGroup):
    __annotations__ = {}
    for key in FILES:
        __annotations__[key] = StringProperty(subtype="FILE_PATH")
    capture: StringProperty(subtype="DIR_PATH")
    skin_id: StringProperty()
    fingerprint: StringProperty()
    inspection_rows: CollectionProperty(type=slot_inspector.ZZZ_InspectRow)
    inspection_index: IntProperty(min=0)
    inspection_filter: EnumProperty(
        name="Filter",
        items=slot_inspector.filter_items_callback,
        default=0,
        options=set(),
    )
    inspection_files: StringProperty()
    inspection_source: BoolProperty(default=False)
    scan_error: StringProperty(options={"SKIP_SAVE"})
    scope_version: IntProperty(default=0, options={"HIDDEN"})
    materials: CollectionProperty(type=ZZZ_GenericMaterial)
    meshes: CollectionProperty(type=ZZZ_GenericMesh)


def absolute(value):
    return str(Path(bpy.path.abspath(value)).resolve()) if value else ""


def mesh_slots(obj):
    missing = "[" + obj.name + " / unassigned]"
    return [s.material.name if s.material else missing for s in obj.material_slots] or [
        missing
    ]


def inspect_model(model, geometry=None):
    objects = character.import_fbx(model, repair_exports=False)
    if sum(obj.type == "ARMATURE" for obj in objects) != 1:
        raise ValueError("需要一个绑定骨架 / Expected one armature")
    mats, meshes = {}, {}
    for obj in objects:
        if obj.type != "MESH":
            continue
        names = mesh_slots(obj)
        meshes[obj.name] = names
        if not obj.material_slots or any(
            not slot.material for slot in obj.material_slots
        ):
            mats["[" + obj.name + " / unassigned]"] = ""
        for slot in obj.material_slots:
            mat = slot.material
            if not mat or mat.name in mats:
                continue
            images = set()
            for node in mat.node_tree.nodes if mat.node_tree else ():
                if (
                    node.type == "TEX_IMAGE"
                    and node.image
                    and any(
                        link.to_socket.name == "Base Color"
                        for link in node.outputs["Color"].links
                    )
                ):
                    images.add(
                        Path(node.image.filepath.replace("\\", "/")).name
                        or node.image.name
                    )
            mats[mat.name] = next(iter(images)) if len(images) == 1 else ""
    if not meshes or not mats:
        raise ValueError("模型没有可用的材质槽 / No mesh material slots")
    if geometry is not None:
        slot_inspector.cache_geometry(objects, geometry)
    return dict(fingerprint=preview.digest(Path(model)), meshes=meshes, materials=mats)


def index_files(model, extra=()):
    """Only look in adjacent export directories. Ambiguous filenames stay unassigned."""
    parent = Path(model).parent
    roots = [parent, parent / "Textures", parent / "Materials"]
    if parent.name.lower() in ("01_model", "model", "fbx"):
        roots.extend([parent.parent / "Textures", parent.parent / "Materials"])
        roots.extend(d for d in parent.parent.iterdir() if re.match(r"^\d\d_", d.name))
    for path in extra:
        folder = Path(path).parent
        roots.extend((folder, folder.parent / "Textures"))
    files = {}
    for folder in dict.fromkeys(roots):
        if folder.is_dir():
            for f in folder.iterdir():
                ext = f.suffix.lower()
                if (ext in IMAGE_EXT or ext == ".json") and f.is_file():
                    files.setdefault((f.stem.casefold(), ext == ".json"), set()).add(
                        str(f.resolve())
                    )
    return files


def find(files, name, material=False):
    hits = files.get((name.casefold(), material), ())
    return next(iter(hits)) if len(hits) == 1 else ""


def auto_file(key, kind, native, ref, base, files):
    if ref:
        return find(files, ref)
    if key == "base":
        return find(files, base)
    if native:
        return ""
    if (
        kind not in ("face", "eye", "brow")
        and base.upper().endswith("_D")
        and key in ("normal", "mask", "aux")
    ):
        return find(files, base[:-1] + {"normal": "N", "mask": "M", "aux": "A"}[key])
    if key == "normal" and kind == "face":
        hits = [
            path
            for (stem, is_json), paths in files.items()
            if not is_json and re.search(r"(?:^|_)face_lightmap(?:_\d+)?$", stem)
            for path in paths
        ]
        return hits[0] if len(hits) == 1 else ""
    return find(files, "Eye_E") if key == "eye" and kind == "eye" else ""


@lru_cache(maxsize=128)
def suggestions(model, native, kind, name, hint, overrides):
    files = index_files(model, [p for p in (native, *overrides) if p])
    env, declared = {}, None
    if native:
        data, declared = assets.load_material(native)
        env = dict(data["m_SavedProperties"]["m_TexEnvs"])
    if kind == "auto":
        kind = declared or infer(name)
    base = Path(hint or overrides[0]).stem
    result = {}
    for key, (shader_key, _) in CHANNELS.items():
        tex = env.get(shader_key, {}).get("m_Texture", {})
        ref = tex.get("Name") if not tex.get("IsNull", True) else ""
        file = auto_file(key, kind, native, ref, base, files)
        result[key] = Path(file).name if file else ref or ""
    return kind, result


def infer(name):
    if "hairshadow" in name.lower().replace("_", ""):
        return "caster"
    if "wing" in name.casefold():
        return "wing"
    if "lash" in name.casefold() or "brow" in name.casefold():
        return "brow"
    kind = character.kind_of(name)
    if kind == "body" and re.search(r"_T(?:_|$)", name, re.I):
        return "cloth"
    return kind


def apply_scan(inputs, result, files):
    same = inputs.fingerprint == result["fingerprint"]
    old = {r.name: material_record(r) for r in inputs.materials} if same else {}
    visible = {r.name: r.visible for r in inputs.meshes} if same else {}
    inputs.materials.clear()
    inputs.meshes.clear()
    for name, hint in sorted(result["materials"].items()):
        row = inputs.materials.add()
        row.name, row.base_hint = name, hint
        if name in old:
            for k, value in old[name].items():
                setattr(row, k, value)
        else:
            stem = re.sub(r"\.\d{3}$", "", name)
            row.material = find(files, name, True) or find(files, stem, True)
    for name, slots in sorted(result["meshes"].items()):
        row = inputs.meshes.add()
        row.name, row.slots, row.visible = (
            name,
            json.dumps(slots, ensure_ascii=False),
            visible.get(name, True),
        )
    inputs.fingerprint = result["fingerprint"]
    inputs.scope_version = 2
    inputs.inspection_source = True
    slot_inspector.populate(inputs, result["meshes"])
    inputs.inspection_files = json.dumps(
        slot_inspector.preflight(
            dict(materials=[material_record(r) for r in inputs.materials]), files
        ),
        ensure_ascii=False,
    )


def material_record(row):
    return dict(
        name=row.name,
        kind=row.kind,
        part=row.part,
        base_hint=row.base_hint,
        material=absolute(row.material),
        **{key: absolute(getattr(row, key)) for key in CHANNELS},
    )


def _scan_scene(uid):
    if not hasattr(bpy.types.Scene, "zzz_toon"):
        return None
    return next((sc for sc in bpy.data.scenes if sc.session_uid == uid), None)


def _tag_redraw_all():
    wm = getattr(bpy.context, "window_manager", None)
    for win in wm.windows if wm else ():
        if not win.screen:
            continue
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def active_scan_elapsed(scene):
    if not scene:
        return None
    uid = scene.session_uid
    for job in _scan_jobs:
        if job[3] == uid:
            return max(0.0, time.monotonic() - job[4])
    return None


def _terminate_scan(job):
    proc, tmp = job[0], job[1]
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
    finally:
        tmp.cleanup()


def _finish_scan(job, scene):
    proc, tmp, model = job[0], job[1], job[2]
    task = Path(tmp.name) / "scan.json"
    try:
        if proc.returncode:
            err = task.with_suffix(".error")
            if err.is_file():
                raise ValueError(err.read_text(encoding="utf8"))
            log = Path(tmp.name) / "scan.log"
            text = (
                log.read_text(encoding="utf8", errors="replace")[-500:]
                if log.is_file()
                else "FBX scan failed"
            )
            raise ValueError(text)
        result = json.loads(task.with_suffix(".result").read_text(encoding="utf8"))
        if scene is not None:
            data = scene.zzz_toon.assets_generic
            cur_raw = absolute(data.model)
            # Discard superseded scan if the user selected a different FBX while scanning.
            if not cur_raw or Path(cur_raw) != model.resolve():
                return
            rest_src = Path(tmp.name) / "rest.npz"
            if rest_src.is_file():
                shutil.move(
                    str(rest_src),
                    str(slot_inspector.geometry_path(result["fingerprint"])),
                )
            suggestions.cache_clear()
            data.scan_error = ""
            apply_scan(data, result, index_files(model))
    finally:
        tmp.cleanup()


def _poll_scans():
    changed = False
    now = time.monotonic()
    for job in list(_scan_jobs):
        if job[0].poll() is None:
            sec = int(now - job[4])
            if sec != job[5]:
                job[5] = sec
                changed = True
            continue
        _scan_jobs.remove(job)
        changed = True
        scene = _scan_scene(job[3])
        try:
            _finish_scan(job, scene)
        except (ValueError, OSError, RuntimeError, ReferenceError) as err:
            if scene is not None:
                try:
                    scene.zzz_toon.assets_generic.scan_error = str(err)
                except ReferenceError:
                    pass
            print("ZZZ scan:", err)
    if changed:
        _tag_redraw_all()
    return 0.25 if _scan_jobs else None


def unregister_scans():
    if bpy.app.timers.is_registered(_poll_scans):
        bpy.app.timers.unregister(_poll_scans)
    for job in list(_scan_jobs):
        _terminate_scan(job)
    _scan_jobs.clear()
    slot_inspector.clear_views()


class ZZZ_OT_cancel_scan(bpy.types.Operator):
    bl_idname = "zzz_toon.cancel_scan"
    bl_label = "取消扫描"

    @classmethod
    def description(cls, context, _properties):
        s = (
            getattr(context.scene, "zzz_toon", None)
            if context and context.scene
            else None
        )
        return wardrobe_language.pick(
            s, "中止当前正在进行的 FBX 槽位扫描", "Cancel the running FBX slot scan"
        )

    def execute(self, context):
        uid = context.scene.session_uid
        matches = [job for job in _scan_jobs if job[3] == uid]
        if not matches:
            return {"CANCELLED"}
        for job in matches:
            _scan_jobs.remove(job)
            _terminate_scan(job)
        _tag_redraw_all()
        return {"FINISHED"}


class ZZZ_OT_scan_generic(bpy.types.Operator):
    bl_idname = "zzz_toon.scan_generic"
    bl_label = "读取模型槽位"

    @classmethod
    def description(cls, context, _properties):
        s = (
            getattr(context.scene, "zzz_toon", None)
            if context and context.scene
            else None
        )
        return wardrobe_language.pick(
            s,
            "在后台读取 FBX 的全部网格与材质槽（不阻塞界面）",
            "Inspect FBX meshes and material slots in the background",
        )

    def execute(self, context):
        s = context.scene.zzz_toon
        en = wardrobe_language.is_en(s)
        data = s.assets_generic
        uid = context.scene.session_uid
        if any(job[3] == uid for job in _scan_jobs):
            self.report(
                {"INFO"},
                "FBX scan is already running" if en else "正在后台读取模型槽位",
            )
            return {"CANCELLED"}
        model = Path(absolute(data.model))
        try:
            if not model.is_file() or model.suffix.lower() != ".fbx":
                raise ValueError(
                    "Select a valid FBX file" if en else "请选择有效的 FBX 文件"
                )
            data.scan_error = ""
            tmp = tempfile.TemporaryDirectory(prefix="zzz-scan-")
            try:
                task = Path(tmp.name) / "scan.json"
                task.write_text(
                    json.dumps(
                        {
                            "scan_model": str(model),
                            "scan_geometry": str(Path(tmp.name) / "rest.npz"),
                        }
                    ),
                    encoding="utf8",
                )
                with (Path(tmp.name) / "scan.log").open("wb") as log:
                    proc = subprocess.Popen(
                        [
                            bpy.app.binary_path,
                            "-b",
                            "--factory-startup",
                            "--python-exit-code",
                            "1",
                            "-P",
                            str(Path(__file__).with_name("wardrobe_worker.py")),
                            "--",
                            str(task),
                        ],
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
            except Exception:
                tmp.cleanup()
                raise
            job = [proc, tmp, model, uid, time.monotonic(), 0]
            if bpy.app.background:
                proc.wait()
                _finish_scan(job, context.scene)
            else:
                _scan_jobs.append(job)
                if not bpy.app.timers.is_registered(_poll_scans):
                    bpy.app.timers.register(
                        _poll_scans, first_interval=0.25, persistent=True
                    )
                _tag_redraw_all()
        except (ValueError, OSError, RuntimeError) as err:
            data.scan_error = str(err)
            self.report({"ERROR"}, str(err))
            return {"CANCELLED"}
        return {"FINISHED"}


def request(settings):
    en = wardrobe_language.is_en(settings)
    data = settings.assets_generic
    files = {key: absolute(getattr(data, key)) for key in FILES}
    for key, value in files.items():
        if (key in ("model", "clip") or value) and not Path(value).is_file():
            raise ValueError(("Missing file: " if en else "无效文件：") + key)
    if not data.fingerprint or preview.digest(Path(files["model"])) != data.fingerprint:
        raise ValueError(
            "Read the current FBX slots first" if en else "请先重新读取模型槽位"
        )
    if data.scope_version < 2:
        raise ValueError(
            "Rescan this FBX for the four-outfit intersection"
            if en
            else "请重新读取模型以使用四人交集"
        )
    if Path(files["clip"]).suffix.lower() not in (".anim", ".json"):
        raise ValueError(
            wardrobe_language.text(
                settings, "预览待机动画槽需要 Unity .anim 或 AnimationClip JSON"
            )
        )
    capture = absolute(data.capture)
    if capture and not Path(capture).is_dir():
        raise ValueError(
            "FrameAnalysis directory missing" if en else "找不到抓帧文件夹"
        )
    meshes = {
        row.name: dict(slots=json.loads(row.slots), visible=row.visible)
        for row in data.meshes
    }
    if not any(row["visible"] for row in meshes.values()):
        raise ValueError("Show at least one mesh" if en else "至少勾选一个部件")
    from . import preferences

    prefs = preferences.get_prefs()
    return dict(
        role=ROLE,
        language=settings.wardrobe_language,
        fingerprint=data.fingerprint,
        common_four=data.scope_version >= 2,
        common_six=bool(data.scope_version),
        capture=capture,
        skin_id=data.skin_id,
        mip_cache_dir=str(preferences.resolve_mip_cache_dir()),
        pack_derived_mips=bool(prefs.pack_derived_mips) if prefs else False,
        materials=[material_record(row) for row in data.materials],
        meshes=meshes,
        **files,
    )


def restore(settings, req):
    settings.wardrobe_language = req["language"]
    settings.wardrobe_role = settings.wardrobe_selection = ROLE
    data = settings.assets_generic
    data.scope_version = (
        2 if req.get("common_four") else int(bool(req.get("common_six")))
    )
    data.capture = req.get("capture", "")
    for key in (*FILES, "fingerprint", "skin_id"):
        setattr(data, key, req[key] or "")
    for params in req["materials"]:
        row = data.materials.add()
        for key, val in params.items():
            setattr(row, key, val)
    data.inspection_source = False
    slot_inspector.populate(
        data, {n: info["slots"] for n, info in req["meshes"].items()}
    )
    for name, info in req["meshes"].items():
        row = data.meshes.add()
        row.name, row.slots, row.visible = (
            name,
            json.dumps(info["slots"], ensure_ascii=False),
            info["visible"],
        )


def _split_bilingual_line(line, en):
    text = str(line)
    if " / " not in text:
        return text
    left, right = text.split(" / ", 1)
    has_cjk_left = any("\u4e00" <= ch <= "\u9fff" for ch in left)
    has_cjk_right = any("\u4e00" <= ch <= "\u9fff" for ch in right)
    if has_cjk_left and not has_cjk_right:
        if en:
            return right
        suffix = right[right.index(":") :] if ":" in right and ":" not in left else ""
        return left + suffix
    return text


def draw_reports(layout, settings):
    en = wardrobe_language.is_en(settings)
    saved = settings.id_data.get("zzz_generic_material_report")
    if saved:
        header, body = layout.panel("zzz_material_results", default_closed=True)
        header.label(
            text="Material matches & fallbacks" if en else "材质匹配与回退",
            icon="INFO",
            translate=False,
        )
        if body:
            report = json.loads(saved)
            labels = (
                {
                    "matched": "Family matched",
                    "partial": "Partial",
                    "fallback": "Fallback",
                    "skipped": "Skipped",
                }
                if en
                else {
                    "matched": "材质族匹配",
                    "partial": "部分近似",
                    "fallback": "回退",
                    "skipped": "跳过",
                }
            )
            body.label(
                text="Visible surfaces · last build" if en else "上一次生成的可见材质",
                translate=False,
            )
            runtime = report.get("runtime", {})
            if runtime.get("measured"):
                body.label(
                    text="Matching capture applied" if en else "已应用匹配抓帧",
                    icon="CHECKMARK",
                    translate=False,
                )
            elif runtime.get("environment") == "studio approximation":
                body.label(
                    text="Shared wardrobe studio approximation"
                    if en
                    else "共用服装页环境近似",
                    translate=False,
                )
            if not report["entity_environment"]:
                body.label(
                    text="Entity lighting uses preview inputs"
                    if en
                    else "实体光照使用预览输入",
                    translate=False,
                )
            for name, entry in report["materials"].items():
                box = body.box()
                box.label(text=name, translate=False)
                part_key = entry.get("part")
                part_label = (
                    common_parts.part_label(part_key, en)
                    if part_key
                    else _kind_label(entry["kind"], en)
                )
                box.label(
                    text=f"{labels[entry['status']]} · {part_label}", translate=False
                )
                for line in entry["details"]:
                    slot_inspector._wrapped_label(
                        box, _split_bilingual_line(line, en), width=34
                    )
            for mesh, info in report.get("mesh_binds", {}).items():
                if isinstance(info, dict) and "translated_vertices" in info:
                    body.label(
                        text=f"{mesh} · {info['translated_vertices']} "
                        + ("vertices rebound" if en else "个顶点已恢复绑定"),
                        translate=False,
                    )
                else:
                    reason = info.get("skipped", "") if isinstance(info, dict) else info
                    slot_inspector._wrapped_label(body, f"{mesh} · {reason}", width=34)
    notes = settings.id_data.get("zzz_generic_notes", "")
    if notes:
        header, body = layout.panel("zzz_generic_notes", default_closed=True)
        header.label(
            text="Import notes" if en else "导入报告", icon="TEXT", translate=False
        )
        if body:
            for line in json.loads(notes):
                slot_inspector._wrapped_label(
                    body, _split_bilingual_line(line, en), width=34
                )


def draw(layout, settings, *, include_inspector=True, include_reports=True):
    data = settings.assets_generic
    en = wardrobe_language.is_en(settings)
    ch_labels = CHANNELS_EN if en else CHANNELS_ZH
    core = layout.column(align=True)
    core.use_property_split = True
    core.use_property_decorate = False
    for key, label in [
        ("model", "Model FBX" if en else "模型 FBX"),
        ("clip", "Idle clip" if en else "待机动画"),
    ]:
        core.prop(
            data,
            key,
            text=label,
            placeholder="Choose file" if en else "选择文件",
            translate=False,
        )
    elapsed = active_scan_elapsed(settings.id_data)
    if elapsed is not None:
        srow = layout.row(align=True)
        srow.label(
            text=(
                f"Scanning FBX… ({elapsed:.0f}s)"
                if en
                else f"正在后台读取槽位… ({elapsed:.0f}s)"
            ),
            icon="TIME",
            translate=False,
        )
        srow.operator("zzz_toon.cancel_scan", text="", icon="CANCEL")
    else:
        layout.operator(
            "zzz_toon.scan_generic",
            text="Read FBX slots" if en else "读取模型槽位",
            icon="FILE_REFRESH",
            translate=False,
        )
    if data.scan_error:
        slot_inspector._wrapped_label(
            layout, data.scan_error, icon="ERROR", width=34, alert=True
        )
    if data.fingerprint:
        if include_inspector:
            slot_inspector.draw(layout, settings)
        mh, mb = layout.panel("zzz_generic_materials", default_closed=True)
        mh.label(
            text=(
                f"Material inputs ({len(data.materials)})"
                if en
                else f"材质贴图配置 ({len(data.materials)})"
            ),
            icon="TEXTURE",
            translate=False,
        )
        if mb:
            if data.scope_version >= 2:
                mb.label(
                    text="Shared shading · 4 outfits (6 parts)"
                    if en
                    else "四套服装共用着色（六类部件）",
                    icon="INFO",
                    translate=False,
                )
            for row in data.materials:
                box = mb.box()
                shared = (
                    common_parts.part(row.name, row.part)
                    if data.scope_version
                    else None
                )
                badge = (
                    common_parts.part_label(shared, en)
                    if shared
                    else _kind_label(row.kind, en)
                )
                hdr = box.row(align=True)
                hdr.prop(
                    row,
                    "expanded",
                    text=f"{row.name}  ·  {badge}",
                    icon="TRIA_DOWN" if row.expanded else "TRIA_RIGHT",
                    emboss=False,
                    translate=False,
                )
                if row.expanded:
                    fcol = box.column(align=True)
                    fcol.use_property_split = True
                    fcol.use_property_decorate = False
                    if shared:
                        fcol.prop(
                            row,
                            "part",
                            text="Shared part" if en else "共用部件",
                            translate=False,
                        )
                        if shared in ("exclude", "caster"):
                            continue
                    else:
                        fcol.prop(
                            row,
                            "kind",
                            text="Type" if en else "材质类型",
                            translate=False,
                        )
                    fcol.prop(
                        row,
                        "material",
                        text="Material JSON" if en else "原始材质 JSON",
                        translate=False,
                    )
                    if not shared and (
                        row.kind == "caster"
                        or (row.kind == "auto" and infer(row.name) == "caster")
                    ):
                        continue
                    try:
                        selected_kind = (
                            "body" if shared in ("body1", "body2") else shared
                        ) or row.kind
                        kind, hints = suggestions(
                            absolute(data.model),
                            absolute(row.material),
                            selected_kind,
                            row.name,
                            row.base_hint,
                            tuple(absolute(getattr(row, k)) for k in CHANNELS),
                        )
                    except (OSError, ValueError, KeyError, TypeError) as err:
                        slot_inspector._wrapped_label(
                            box, str(err), icon="ERROR", width=32, alert=True
                        )
                        kind, hints = row.kind, {}
                    if not shared and row.kind == "auto":
                        box.label(
                            text=("Suggested: " if en else "建议类型：")
                            + _kind_label(kind, en),
                            translate=False,
                        )
                    for key in CHANNELS:
                        if shared and key not in common_parts.CHANNELS[shared]:
                            continue
                        fcol.prop(
                            row,
                            key,
                            text=ch_labels[key],
                            placeholder=hints.get(key)
                            or ("Choose file" if en else "选择文件"),
                            translate=False,
                        )
        header, body = layout.panel("zzz_generic_meshes", default_closed=True)
        vis_cnt = sum(1 for r in data.meshes if r.visible)
        header.label(
            text=(
                f"Visible meshes ({vis_cnt}/{len(data.meshes)})"
                if en
                else f"显示部件 ({vis_cnt}/{len(data.meshes)})"
            ),
            icon="OUTLINER_OB_MESH",
            translate=False,
        )
        if body:
            for row in data.meshes:
                line = body.column(align=True)
                line.prop(row, "visible", text=row.name, translate=False)
                line.label(text=", ".join(json.loads(row.slots)), translate=False)
    header, body = layout.panel("zzz_generic_options", default_closed=True)
    header.label(
        text="Optional inputs" if en else "可选输入（抓帧 / 辅助 UV / 背景）",
        icon="MODIFIER",
        translate=False,
    )
    if body:
        ocol = body.column(align=True)
        ocol.use_property_split = True
        ocol.use_property_decorate = False
        for key, title in [
            ("capture", "FrameAnalysis" if en else "角色抓帧目录"),
            ("uv", "Aux UV FBX" if en else "辅助 UV"),
            ("page", "SkinPreviewPage"),
            ("skin_id", "Skin ID"),
            ("background", "Background" if en else "滚动背景"),
        ]:
            ocol.prop(data, key, text=title, translate=False)
    if include_reports:
        draw_reports(layout, settings)


CLASSES = (
    *slot_inspector.CLASSES,
    ZZZ_GenericMaterial,
    ZZZ_GenericMesh,
    ZZZ_GenericInputs,
    ZZZ_OT_cancel_scan,
    ZZZ_OT_scan_generic,
)
