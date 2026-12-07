"""Material-slot inventory for the four-outfit wardrobe intersection."""

import json
from collections import Counter
from functools import lru_cache
from pathlib import Path
import textwrap

import bpy
from bpy.props import IntProperty, StringProperty

from . import assets, common_parts, wardrobe_language

KEY = "zzz_slot_inspection_v1"
SOURCE = "zzz_inspector_source_mesh"
HIGHLIGHT = "zzz_inspector_highlight"
SWITCHES = ("_UseOverlayTex", "_Emission")


class Observed(dict):
    # Track material-table fields consulted in preparation or shader construction.
    def __init__(self, values, reads):
        super().__init__(values)
        self.reads = reads

    def get(self, key, default=None):
        if key in self:
            self.reads.add(key)
        return super().get(key, default)

    def __getitem__(self, key):
        self.reads.add(key)
        return super().__getitem__(key)


def references(row, files, channels):
    """A null optional texture has no file requirement. Keep missing and ambiguous apart."""
    from . import generic_assets as slots

    name = row["name"]
    part = common_parts.part(name, row["part"])
    shared = common_parts.CHANNELS.get(part, ())
    result = dict(
        part=part,
        material=row["material"],
        inputs={},
        missing=[],
        ambiguous=[],
        outside=[],
        asset_switches={},
    )
    props = {}
    if row["material"]:
        try:
            props = assets.load_material(row["material"])[0]["m_SavedProperties"]
        except (ValueError, OSError, KeyError, TypeError) as exc:
            result["missing"].append("Material JSON · " + str(exc))
    elif part != "caster":
        result["table_unprovided"] = True
    env = {
        key: item.get("m_Texture", {})
        for key, item in dict(props.get("m_TexEnvs", {})).items()
    }
    native_refs = {
        key: tex["Name"]
        for key, tex in env.items()
        if tex.get("Name") and not tex.get("IsNull", True)
    }
    floats = dict(props.get("m_Floats", {}))
    result["asset_switches"] = {k: floats[k] for k in SWITCHES if k in floats}
    kind = "body" if part in ("body1", "body2") else part
    result["source_parameters"] = {
        "colors": dict(props.get("m_Colors", {})),
        "floats": floats,
    }
    required = {"base"} if shared else set()
    if part == "eye":
        required.add("eye")
    if part == "face":
        required.add("normal")
    allowed = {channels[k][0] for k in shared}
    for k, (shader, _) in channels.items():
        ref = native_refs.get(shader, "")
        if k not in shared and not row[k] and not ref:
            continue
        file = row[k] or slots.auto_file(
            k,
            kind,
            row["material"],
            ref,
            Path(row["base_hint"] or row["base"]).stem,
            files,
        )
        if file and Path(file).is_file():
            result["inputs"][shader] = file
        elif row[k] or ref or k in required:
            hits = files.get((ref.casefold(), False), ()) if ref and not row[k] else ()
            result["ambiguous" if len(hits) > 1 else "missing"].append(
                shader + " · " + (row[k] or ref or "—")
            )
        if k not in shared and (ref or row[k]):
            result["outside"].append(shader)
    for shader, ref in native_refs.items():
        if shader in allowed or shader in {ch[0] for ch in channels.values()}:
            continue
        result["outside"].append(shader)
        hits = files.get((ref.casefold(), False), ())
        if len(hits) == 1:
            result["inputs"][shader] = next(iter(hits))
        else:
            result["ambiguous" if hits else "missing"].append(shader + " · " + ref)
    return result


def reachable(material):
    """Walk surface and AOV dependencies, following the connected socket across node groups."""
    images, attributes, seen = set(), set(), set()

    def visit(socket, stack):
        node = socket.node
        key = (socket.as_pointer(), tuple(group.as_pointer() for group in stack))
        if key in seen:
            return
        seen.add(key)
        if node.type == "TEX_IMAGE" and node.image:
            images.add(
                node.image.get("zzz_mip_source_slot")
                or node.image.get("zzz_wardrobe_slot", "")
            )
        if node.type in ("ATTRIBUTE", "VERTEX_COLOR", "UVMAP"):
            attributes.add(
                getattr(node, "attribute_name", "")
                or getattr(node, "layer_name", "")
                or getattr(node, "uv_map", "")
            )
        if node.type == "GROUP" and node.node_tree:
            inner = next(
                (
                    n
                    for n in node.node_tree.nodes
                    if n.type == "GROUP_OUTPUT" and n.is_active_output
                ),
                None,
            )
            inputs = (
                [s for s in inner.inputs if s.identifier == socket.identifier]
                if inner
                else []
            )
            stack = (*stack, node)
        elif node.type == "GROUP_INPUT" and stack:
            inputs = [s for s in stack[-1].inputs if s.identifier == socket.identifier]
            stack = stack[:-1]
        else:
            inputs = node.inputs
        for inp in inputs:
            for link in inp.links:
                visit(link.from_socket, stack)

    if material and material.node_tree:
        for node in material.node_tree.nodes:
            if node.type == "OUTPUT_AOV" or (
                node.type == "OUTPUT_MATERIAL" and node.is_active_output
            ):
                for inp in node.inputs:
                    for link in inp.links:
                        visit(link.from_socket, ())
    return images, sorted(attributes - {""})


def preflight(req, files):
    from .generic_assets import CHANNELS

    return {row["name"]: references(row, files, CHANNELS) for row in req["materials"]}


def completed(req, files, meshes, materials, runtime, flags, reads):
    facts = preflight(req, files)
    for name, fact in facts.items():
        source_values = fact["source_parameters"]
        fact["prepared"] = {
            domain: sorted(set(source_values[domain]) & keys - set(SWITCHES))
            for domain, keys in reads.get(name, {}).items()
        }
        if (
            fact["part"] in ("body1", "body2")
            and source_values["floats"].get("_DstBlend") == 10.0
        ):
            fact["outside"].append("_DstBlend = 10")
    entries = []
    cache = {}
    evidence = runtime.get("slot_evidence", [])
    for mesh, info in req["meshes"].items():
        obj = meshes[mesh]
        counts = Counter(p.material_index for p in obj.data.polygons)
        for i, name in enumerate(info["slots"]):
            fact = facts[name]
            part = fact["part"]
            state = (
                "hidden"
                if not info["visible"]
                else "outside"
                if part == "exclude"
                else "caster"
                if part == "caster"
                else "shared"
            )
            used, attributes = [], []
            if state == "shared" and name in materials and i < len(obj.material_slots):
                mat = obj.material_slots[i].material
                if mat not in cache:
                    cache[mat] = reachable(mat)
                images, attrs = cache[mat]
                attributes = [
                    a
                    for a in attrs
                    if a in obj.data.attributes or a in obj.data.uv_layers
                ]
                used = sorted(
                    k
                    for k, token in materials[name]["tex"].items()
                    if token + ".png" in images
                    or (k == "_EyeColorMap" and "zzz_eye" in attributes)
                )
            frame = [e for e in evidence if (e["mesh"], e["slot"]) == (mesh, i)]
            for draw, f in runtime.get("feature_draws", {}).items():
                if (f.get("status"), f.get("object"), f.get("slot")) == (
                    "exact_uv_triangles",
                    mesh,
                    i,
                ):
                    frame.append(
                        dict(draw=draw, feature=f["kind"], state="matched", ps=f["ps"])
                    )
            native = flags.get("native_face") or {}
            proj = native.get("receiver", {})
            if (
                state == "caster"
                and mesh == proj.get("caster")
                and counts[i]
                and len(info["slots"]) == 1
            ):
                frame.append(
                    dict(
                        draw=runtime["face"]["caster"],
                        feature="fringe caster",
                        state="matched",
                        ps=proj["ps"],
                    )
                )
            partial = runtime.get("partial_fringe") or {}
            if (mesh, name) == (partial.get("mesh"), partial.get("material")):
                for draw in (
                    (flags.get("native_face_layers") or {})
                    .get("source", {})
                    .get("draws", [])
                ):
                    frame.append(
                        dict(
                            draw=draw,
                            feature=f"fringe {partial['verified_faces']}/{partial['slot_faces']}",
                            state="matched",
                            ps=runtime["feature_draws"][draw]["ps"],
                        )
                    )
            if mesh == runtime.get("face", {}).get("mesh") and name in native.get(
                "materials", {}
            ):
                src = native["source"]
                for draw in (runtime["face"]["base"], runtime["face"]["receiver"]):
                    frame.append(
                        dict(
                            draw=draw,
                            feature="face",
                            state="matched",
                            ps=src["shaders"]["ps"],
                        )
                    )
                    if src["shaders"]["ps"] == "202c3cc697d36317":
                        if "_BlushTexture" not in fact["outside"]:
                            fact["outside"].append("_BlushTexture")
                        frame.append(
                            dict(
                                draw=draw,
                                feature="_BlushTexture",
                                state="inactive",
                                ps=src["shaders"]["ps"],
                            )
                        )
            entries.append(
                dict(
                    mesh=mesh,
                    slot=i,
                    material=name,
                    state=state,
                    faces=counts[i],
                    used=used,
                    attributes=attributes,
                    frame=frame,
                )
            )
    return dict(
        fingerprint=req["fingerprint"],
        capture=req.get("capture", ""),
        materials=facts,
        slots=entries,
    )


def geometry_path(fingerprint):
    if len(fingerprint) != 64 or any(c not in "0123456789abcdef" for c in fingerprint):
        raise ValueError("Invalid FBX fingerprint")
    return Path(bpy.app.tempdir) / ("zzz-rest-" + fingerprint + ".npz")


def cache_geometry(objects, path):
    import numpy as np

    arrays = {}
    names = []
    for obj in objects:
        if obj.type != "MESH":
            continue
        mesh = obj.data
        mesh.calc_loop_triangles()
        prefix = str(len(names))
        names.append(obj.name)
        vertices = np.empty((len(mesh.vertices), 3), "f")
        mesh.vertices.foreach_get("co", vertices.ravel())
        matrix = np.array(obj.matrix_world)
        arrays[prefix + "v"] = (vertices @ matrix[:3, :3].T + matrix[:3, 3]).astype("f")
        tri = np.empty((len(mesh.loop_triangles), 3), "i")
        mat = np.empty(len(tri), "i")
        mesh.loop_triangles.foreach_get("vertices", tri.ravel())
        mesh.loop_triangles.foreach_get("material_index", mat)
        arrays[prefix + "t"], arrays[prefix + "m"] = tri, mat
    np.savez_compressed(path, names=names, **arrays)


def rest_highlight(fingerprint, row):
    import numpy as np
    from mathutils import Matrix

    with np.load(geometry_path(fingerprint), allow_pickle=False) as pack:
        key = str(list(pack["names"]).index(row.mesh))
        triangles = pack[key + "t"][pack[key + "m"] == row.slot]
        if not len(triangles):
            return None, None
        vertices, flat = np.unique(triangles, return_inverse=True)
        mesh = bpy.data.meshes.new("ZZZ · Inspected faces")
        mesh.from_pydata(
            pack[key + "v"][vertices].tolist(), [], flat.reshape(-1, 3).tolist()
        )
        mesh.update()
        return mesh, Matrix.Identity(4)


class ZZZ_InspectRow(bpy.types.PropertyGroup):
    mesh: StringProperty()
    slot: IntProperty()
    material: StringProperty()


def populate(data, meshes):
    data.inspection_rows.clear()
    data.inspection_index = 0
    for mesh, items in meshes.items():
        for index, mat in enumerate(items):
            row = data.inspection_rows.add()
            row.mesh, row.slot, row.material = mesh, index, mat
            row.name = f"{mesh} [{index}]  {mat}"


def clear_highlight(scene):
    for ob in list(scene.objects):
        if ob.get(HIGHLIGHT) is True:
            mesh = ob.data
            bpy.data.objects.remove(ob, do_unlink=True)
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)


_views = {}


def clear_views():
    _views.clear()


def toggle_inspection_view(context, enable, highlight=None):
    for area in context.screen.areas if context.screen else ():
        if area.type != "VIEW_3D" or (
            enable
            and context.area
            and context.area.type == "VIEW_3D"
            and area != context.area
        ):
            continue
        space = area.spaces.active
        key = (context.scene.session_uid, space.as_pointer())
        region = space.region_3d
        if enable:
            _views.setdefault(
                key,
                (
                    space.shading.type,
                    space.overlay.show_overlays,
                    space.overlay.show_outline_selected,
                    region.view_perspective,
                    region.view_location.copy(),
                    region.view_distance,
                    region.view_rotation.copy(),
                    space.overlay.show_bones,
                    space.overlay.show_extras,
                    space.overlay.show_relationship_lines,
                ),
            )
            space.shading.type = "SOLID"
            space.overlay.show_overlays = space.overlay.show_outline_selected = True
            space.overlay.show_bones = space.overlay.show_extras = (
                space.overlay.show_relationship_lines
            ) = False
            if highlight and region.view_perspective == "CAMERA":
                region.view_perspective = "PERSP"
            if highlight:
                # Change the editor view only. Locked preview cameras keep their original transform.
                from mathutils import Vector

                corners = [
                    highlight.matrix_world @ Vector(co) for co in highlight.bound_box
                ]
                center = sum(corners, Vector()) / 8.0
                region.view_location = center
                region.view_distance = max(
                    0.025, max((v - center).length for v in corners) * 3.2
                )
        elif key in _views:
            (
                shading,
                overlays,
                outline,
                perspective,
                location,
                distance,
                rotation,
                bones,
                extras,
                lines,
            ) = _views.pop(key)
            (
                space.overlay.show_bones,
                space.overlay.show_extras,
                space.overlay.show_relationship_lines,
            ) = bones, extras, lines
            (
                space.shading.type,
                space.overlay.show_overlays,
                space.overlay.show_outline_selected,
            ) = shading, overlays, outline
            region.view_location, region.view_distance, region.view_rotation = (
                location,
                distance,
                rotation,
            )
            region.view_perspective = perspective


class ZZZ_OT_clear_inspection(bpy.types.Operator):
    bl_idname = "zzz_toon.clear_inspection"
    bl_label = "清除高亮"

    @classmethod
    def description(cls, context, _properties):
        s = (
            getattr(context.scene, "zzz_toon", None)
            if context and context.scene
            else None
        )
        return wardrobe_language.pick(
            s,
            "移除视口中的橙色材质槽高亮并恢复原视图",
            "Remove the orange slot highlight and restore the viewport",
        )

    def execute(self, context):
        clear_highlight(context.scene)
        toggle_inspection_view(context, False)
        return {"FINISHED"}


class ZZZ_OT_locate_slot(bpy.types.Operator):
    bl_idname = "zzz_toon.locate_slot"
    bl_label = "定位并高亮材质槽"
    row_index: IntProperty(min=0)

    @classmethod
    def description(cls, context, _properties):
        s = (
            getattr(context.scene, "zzz_toon", None)
            if context and context.scene
            else None
        )
        return wardrobe_language.pick(
            s,
            "在 3D 视图中以橙色线框高亮并聚焦此材质槽",
            "Highlight and frame this material slot in the 3D Viewport",
        )

    def execute(self, context):
        scene, data = context.scene, context.scene.zzz_toon.assets_generic
        en = wardrobe_language.is_en(context.scene.zzz_toon)
        if self.row_index >= len(data.inspection_rows):
            return {"CANCELLED"}
        row = data.inspection_rows[self.row_index]
        data.inspection_index = self.row_index
        built = scene.get("zzz_slot_model") == data.fingerprint
        if not built:
            try:
                mesh, world = rest_highlight(data.fingerprint, row)
            except (ValueError, OSError, KeyError):
                self.report(
                    {"WARNING"}, "Read FBX slots again" if en else "请重新读取 FBX 槽位"
                )
                return {"CANCELLED"}
            clear_highlight(scene)
            return self.show(context, row, mesh, world)
        found = [
            o
            for o in scene.objects
            if o.get(SOURCE) == row.mesh and not o.get(HIGHLIGHT)
        ]
        if len(found) != 1 or row.slot >= max(1, len(found[0].material_slots)):
            self.report(
                {"WARNING"},
                "Source mesh or slot changed" if en else "源网格或槽位已更改",
            )
            return {"CANCELLED"}
        source = found[0]
        clear_highlight(scene)
        # Evaluate skin and shape keys without the shared-scope deletion or outline hull.
        tmp = source.copy()
        tmp.pop(SOURCE, None)
        tmp.hide_viewport = False
        tmp.hide_render = True
        mesh, world = None, None
        try:
            for mod in list(tmp.modifiers):
                if mod.type != "ARMATURE":
                    tmp.modifiers.remove(mod)
            scene.collection.objects.link(tmp)
            dg = context.evaluated_depsgraph_get()
            posed = tmp.evaluated_get(dg)
            selected = [
                p.vertices[:]
                for p in posed.data.polygons
                if p.material_index == row.slot
            ]
            if selected:
                indices = sorted({v for poly in selected for v in poly})
                lookup = {v: i for i, v in enumerate(indices)}
                mesh = bpy.data.meshes.new("ZZZ · Inspected faces")
                mesh.from_pydata(
                    [posed.data.vertices[v].co[:] for v in indices],
                    [],
                    [tuple(lookup[v] for v in poly) for poly in selected],
                )
                mesh.update()
                world = posed.matrix_world.copy()
        finally:
            bpy.data.objects.remove(tmp, do_unlink=True)
        if source.visible_get():
            source.active_material_index = row.slot
            if context.mode == "OBJECT":
                source.select_set(True)
                context.view_layer.objects.active = source
        return self.show(context, row, mesh, world)

    def show(self, context, row, mesh, world):
        scene = context.scene
        if mesh is None:
            toggle_inspection_view(context, False)
            en = wardrobe_language.is_en(getattr(scene, "zzz_toon", None))
            self.report({"INFO"}, "Slot has no faces" if en else "该槽没有面")
            return {"FINISHED"}
        ob = bpy.data.objects.new("ZZZ · " + row.material, mesh)
        ob[HIGHLIGHT] = True
        ob.hide_render = True
        ob.matrix_world = world
        ob.show_in_front, ob.display_type = True, "WIRE"
        ob.color = (1.0, 0.48, 0.02, 1.0)
        scene.collection.objects.link(ob)
        context.view_layer.update()
        toggle_inspection_view(context, True, ob)
        if context.mode == "OBJECT":
            for other in list(context.selected_objects):
                other.select_set(False)
            ob.select_set(True)
            context.view_layer.objects.active = ob
        return {"FINISHED"}


class ZZZ_OT_check_slot_inputs(bpy.types.Operator):
    bl_idname = "zzz_toon.check_slot_inputs"
    bl_label = "检查输入文件"

    @classmethod
    def description(cls, context, _properties):
        s = (
            getattr(context.scene, "zzz_toon", None)
            if context and context.scene
            else None
        )
        return wardrobe_language.pick(
            s,
            "重新核对当前填写的材质 JSON 与贴图文件是否存在或重名",
            "Re-check current Material JSON and texture paths for missing or ambiguous files",
        )

    def execute(self, context):
        from . import generic_assets as slots

        data = context.scene.zzz_toon.assets_generic
        rows = [slots.material_record(row) for row in data.materials]
        extras = [
            row[k] for row in rows for k in ("material", *slots.CHANNELS) if row[k]
        ]
        try:
            files = slots.index_files(slots.absolute(data.model), extras)
            facts = preflight(dict(materials=rows), files)
        except (ValueError, OSError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        data.inspection_files = json.dumps(facts, ensure_ascii=False)
        data.inspection_source = True
        return {"FINISHED"}


_FILTER_ITEMS_ZH = (
    ("ALL", "全部", "显示全部材质槽"),
    ("ISSUES", "问题", "仅显示缺资源或存在多个候选文件的槽位"),
    ("SHARED", "共用", "仅显示命中六类共用着色的槽位"),
    ("OUTSIDE", "交集外", "仅显示超出四人共用范围的槽位"),
)
_FILTER_ITEMS_EN = (
    ("ALL", "All", "Show all material slots"),
    ("ISSUES", "Issues", "Show only slots with missing or ambiguous inputs"),
    ("SHARED", "Shared", "Show only slots mapped to the six shared shading groups"),
    ("OUTSIDE", "Outside", "Show only slots outside the four-outfit shared scope"),
)


def filter_items_callback(_self, context):
    scene = getattr(context, "scene", None) if context else None
    props = getattr(scene, "zzz_toon", None) if scene else None
    return _FILTER_ITEMS_EN if wardrobe_language.is_en(props) else _FILTER_ITEMS_ZH


@lru_cache(maxsize=2)
def _built_index(raw):
    report = decoded(raw)
    facts = report.get("materials", {})
    entries = {
        (e["mesh"], e["slot"], e["material"]): e for e in report.get("slots", ())
    }
    issue_mats = frozenset(
        m for m, f in facts.items() if f.get("missing") or f.get("ambiguous")
    )
    issue_count = sum(1 for e in report.get("slots", ()) if e["material"] in issue_mats)
    return facts, entries, issue_mats, issue_count


@lru_cache(maxsize=2)
def _preflight_index(raw):
    facts = decoded(raw)
    issue_mats = frozenset(
        m for m, f in facts.items() if f.get("missing") or f.get("ambiguous")
    )
    return facts, issue_mats


def _meta_context(scene, data):
    """Fetch and decode the serialized inspection payload once per draw/filter call."""
    generated = (
        scene is not None
        and scene.get("zzz_slot_model") == data.fingerprint
        and KEY in scene
    )
    built = generated and not data.inspection_source
    if built:
        facts, entries, issue_mats, issue_count = _built_index(scene[KEY])
        return True, facts, entries, issue_mats, issue_count
    raw = data.inspection_files
    if not raw:
        return False, None, None, frozenset(), 0
    facts, issue_mats = _preflight_index(raw)
    return False, facts, None, issue_mats, None


def _row_meta(ctx, row):
    built, facts, entries, issue_mats, _ = ctx
    if facts is None:
        return "unknown", False
    fact = facts.get(row.material)
    if built:
        entry = entries.get((row.mesh, row.slot, row.material))
        state = (
            entry["state"]
            if entry
            else ("outside" if not fact or fact["part"] == "exclude" else fact["part"])
        )
    else:
        if not fact:
            return "unknown", False
        part = fact.get("part", "exclude")
        state = (
            "outside"
            if part == "exclude"
            else ("caster" if part == "caster" else "shared")
        )
    return state, row.material in issue_mats


def _slot_meta(scene, data, row):
    return _row_meta(_meta_context(scene, data), row)


@lru_cache(maxsize=2)
def _slot_lookup(raw):
    return _built_index(raw)[1]


def _compact_slot_label(row):
    mat = row.material
    if mat.startswith("MAT_") and len(mat) > 10:
        mat = mat[4:]
    return f"[{row.slot}] {mat}"


def _wrapped_label(layout, text, *, icon="NONE", width=34, alert=False):
    lines = textwrap.wrap(
        str(text), width=width, break_long_words=True, break_on_hyphens=False
    ) or [""]
    col = layout.column(align=True)
    col.alert = alert
    for i, line in enumerate(lines):
        col.label(text=line, icon=icon if i == 0 else "NONE", translate=False)


class ZZZ_UL_inspection(bpy.types.UIList):
    def filter_items(self, context, data, propname):
        items = getattr(data, propname)
        scene = getattr(context, "scene", None) if context else None
        mode = getattr(data, "inspection_filter", "ALL")
        query = (self.filter_name or "").strip().casefold()
        meta_ctx = _meta_context(scene, data) if mode != "ALL" else None
        flags = []
        for item in items:
            keep = True
            if (
                query
                and query not in item.material.casefold()
                and query not in item.mesh.casefold()
            ):
                keep = False
            elif meta_ctx is not None:
                state, has_issue = _row_meta(meta_ctx, item)
                if mode == "ISSUES":
                    keep = has_issue
                elif mode == "SHARED":
                    keep = state == "shared"
                elif mode == "OUTSIDE":
                    keep = state == "outside"
            flags.append(self.bitflag_filter_item if keep else 0)
        return flags, []

    def draw_item(
        self, context, layout, data, item, icon, active_data, active_propname, index
    ):
        scene = getattr(context, "scene", None) if context else None
        meta_ctx = _active_draw_ctx
        if meta_ctx is None:
            meta_ctx = _meta_context(scene, data)
        state, has_issue = _row_meta(meta_ctx, item)
        if has_issue:
            badge = "ERROR"
        elif state == "shared":
            badge = "CHECKMARK"
        elif state == "hidden":
            badge = "HIDE_ON"
        elif state == "caster":
            badge = "SHADING_BBOX"
        elif state == "outside":
            badge = "INFO"
        else:
            badge = "DOT"
        line = layout.row(align=True)
        line.alert = has_issue
        line.label(text=_compact_slot_label(item), icon=badge, translate=False)
        if data.fingerprint:
            op_row = line.row(align=True)
            op_row.alert = False
            op_row.operator(
                "zzz_toon.locate_slot", text="", icon="VIEWZOOM", emboss=False
            ).row_index = index


_active_draw_ctx = None


def draw(layout, settings):
    global _active_draw_ctx
    data = settings.assets_generic
    if not data.inspection_rows:
        return
    en = wardrobe_language.is_en(settings)
    scene = settings.id_data
    header, box = layout.panel("zzz_all_material_slots", default_closed=False)
    title = (
        "Material slots" if en else "模型全部材质槽"
    ) + f" ({len(data.inspection_rows)})"
    if box is None:
        header.label(text=title, icon="MATERIAL", translate=False)
        return
    meta_ctx = _meta_context(scene, data)
    issue_mats = meta_ctx[3]
    if meta_ctx[4] is not None:
        issue_count = meta_ctx[4]
    elif issue_mats:
        issue_count = sum(1 for r in data.inspection_rows if r.material in issue_mats)
    else:
        issue_count = 0
    if issue_count:
        title += f" · {issue_count}!"
    header.label(
        text=title, icon="ERROR" if issue_count else "MATERIAL", translate=False
    )
    frow = box.row(align=True)
    frow.prop(data, "inspection_filter", expand=True)
    _active_draw_ctx = meta_ctx
    try:
        box.template_list(
            "ZZZ_UL_inspection",
            "",
            data,
            "inspection_rows",
            data,
            "inspection_index",
            rows=6,
        )
    finally:
        _active_draw_ctx = None
    index = data.inspection_index
    if not (0 <= index < len(data.inspection_rows)):
        return
    row = data.inspection_rows[index]
    generated = scene.get("zzz_slot_model") == data.fingerprint and KEY in scene
    built = generated and not data.inspection_source

    # Card 1: Slot summary & quick actions
    summary = box.box()
    summary.label(text=f"[{row.slot}] {row.mesh}", icon="MESH_DATA", translate=False)
    _wrapped_label(summary, row.material, icon="MATERIAL", width=32)
    if generated:
        summary.prop(
            data,
            "inspection_source",
            text="Inspect current input files" if en else "查看当前输入检查",
            translate=False,
        )
    act = summary.row(align=True)
    if not built:
        act.operator(
            "zzz_toon.check_slot_inputs",
            text="Check files" if en else "检查输入文件",
            icon="FILE_REFRESH",
            translate=False,
        )
    act.operator(
        "zzz_toon.clear_inspection",
        text="Clear highlight" if en else "清除高亮",
        icon="X",
        translate=False,
    )

    if built:
        report = decoded(scene[KEY])
        entry = _slot_lookup(scene[KEY]).get((row.mesh, row.slot, row.material))
        fact = report["materials"].get(row.material)
        summary.label(
            text="Saved build snapshot" if en else "生成时快照 · 抓帧证据",
            icon="BOOKMARKS",
            translate=False,
        )
    else:
        summary.label(
            text=("Current input files" if en else "当前输入文件")
            if generated
            else ("Scanned FBX · rest pose" if en else "已扫描的 FBX · 静止姿态"),
            icon="FILE_TEXT",
            translate=False,
        )
        if not data.inspection_files:
            _wrapped_label(
                summary,
                "Click Check files to inspect edits"
                if en
                else "点击「检查输入文件」查看当前配置",
                width=34,
            )
        fact = (
            decoded(data.inspection_files).get(row.material)
            if data.inspection_files
            else None
        )
        entry = None
    if not fact:
        return

    part_text = common_parts.part_label(fact["part"], en)
    if entry:
        status_map = (
            {
                "hidden": "Hidden",
                "outside": "Outside",
                "caster": "Caster",
                "shared": "Shared",
            }
            if en
            else {
                "hidden": "已隐藏",
                "outside": "交集外",
                "caster": "投影辅助",
                "shared": "共用",
            }
        )
        faces_lbl = f"{entry['faces']} faces" if en else f"{entry['faces']} 面"
        summary.label(
            text=f"{part_text} · {status_map[entry['state']]} · {faces_lbl}",
            translate=False,
        )
    else:
        summary.label(text=part_text, translate=False)
    if fact["material"]:
        _wrapped_label(summary, "JSON: " + Path(fact["material"]).name, width=34)
    elif fact.get("table_unprovided"):
        _wrapped_label(
            summary,
            "No Material JSON supplied (unverified)"
            if en
            else "未提供原始材质表（绑定待核实）",
            icon="INFO",
            width=34,
        )

    # Card 2: Alerts (missing / ambiguous)
    if fact.get("missing") or fact.get("ambiguous"):
        alert_box = box.box()
        for field, label in [
            ("missing", "Missing" if en else "缺资源"),
            ("ambiguous", "Ambiguous" if en else "多个候选"),
        ]:
            for key in fact[field]:
                _wrapped_label(
                    alert_box, f"{label}: {key}", icon="ERROR", width=32, alert=True
                )

    # Card 3: Textures, attributes, outside switches & draw evidence
    detail = box.box()
    has_detail = False
    if entry:
        if report["capture"]:
            _wrapped_label(
                detail,
                ("Capture: " if en else "抓帧: ") + Path(report["capture"]).name,
                width=34,
            )
            has_detail = True
        for key in entry["used"]:
            fname = Path(fact["inputs"].get(key, "")).name
            _wrapped_label(
                detail,
                f"{'Used' if en else '着色使用'}: {key} → {fname}",
                icon="CHECKMARK",
                width=32,
            )
            has_detail = True
        if entry["attributes"]:
            _wrapped_label(
                detail,
                ("Mesh attrs: " if en else "网格属性: ")
                + ", ".join(entry["attributes"]),
                width=34,
            )
            has_detail = True
    for key, file in fact["inputs"].items():
        if not entry or key not in entry["used"]:
            _wrapped_label(
                detail,
                f"{'Located' if en else '找到文件'}: {key} → {Path(file).name}",
                width=34,
            )
            has_detail = True
    for key in fact["outside"]:
        _wrapped_label(
            detail, f"{'Outside' if en else '交集外'}: {key}", icon="INFO", width=32
        )
        has_detail = True
    for key, value in fact["asset_switches"].items():
        _wrapped_label(
            detail,
            f"{'Asset switch' if en else '原表开关'}: {key} = {value:g}",
            width=34,
        )
        has_detail = True
    draw_labels = (
        {
            "inactive": "Inactive in draw",
            "enabled": "Enabled in draw",
            "matched": "Matched draw",
        }
        if en
        else {
            "inactive": "本次绘制未生效",
            "enabled": "本次绘制已启用",
            "matched": "绘制匹配",
        }
    )
    for f in entry["frame"] if entry else ():
        _wrapped_label(
            detail,
            f"{f['draw']} · {f['feature']} · {draw_labels[f['state']]}",
            width=34,
        )
        has_detail = True
    if not entry or not entry["frame"]:
        _wrapped_label(
            detail,
            "No verified draw for this slot" if en else "该槽没有已核实的绘制证据",
            width=34,
        )
    elif not has_detail:
        detail.label(text="—", translate=False)

    if fact.get("source_parameters") and any(fact["source_parameters"].values()):
        subheader, sub = box.panel("zzz_selected_source_fields", default_closed=True)
        subheader.label(
            text="Material table fields" if en else "原始材质表字段", translate=False
        )
        if sub:
            for domain, keys in fact["source_parameters"].items():
                prepared = set(fact.get("prepared", {}).get(domain, []))
                for key, value in sorted(keys.items()):
                    tag = (
                        ("Read" if key in prepared else "Asset")
                        if en
                        else ("构建读取" if key in prepared else "原表")
                    )
                    sub.label(text=f"{tag} · {key} = {value}", translate=False)


@lru_cache(maxsize=2)
def decoded(raw):
    return json.loads(raw)


CLASSES = (
    ZZZ_InspectRow,
    ZZZ_OT_check_slot_inputs,
    ZZZ_OT_locate_slot,
    ZZZ_OT_clear_inspection,
    ZZZ_UL_inspection,
)
