"""Reversible showcase controls (background, bloom, outlines, render still) for built wardrobe scenes."""

import json

import bpy

from . import wardrobe, wardrobe_language

_SOLID_GROUP_NAME = "ZZZ · Solid background"
_SOLID_NODE_NAME = "ZZZ_SolidBg"
_BLOOM_LABEL = "Native dynamic NAP Bloom / explicit scene profile"
_PAGE_LABEL = "滚动背景与角色"
_BG_TARGETS_KEY = "zzz_bg_saved_targets"
_BG_FILM_KEY = "zzz_bg_saved_film_transparent"
_BLOOM_TARGETS_KEY = "zzz_bloom_saved_targets"
_MOD_SAVED_KEY = "zzz_outline_mod_saved"
_HLP_SAVED_KEY = "zzz_outline_hlp_saved"
_pending_showcase = {}  # scene.session_uid -> set of {"bg", "bloom", "outlines"}

_BG_ITEMS_ZH = (
    ("SCROLL", "滚动", "使用服装预览滚动背景"),
    ("SOLID", "纯色", "使用下方自定义纯色背景"),
    ("TRANSPARENT", "透明", "保留角色与光晕 Alpha 透明通道"),
)
_BG_ITEMS_EN = (
    ("SCROLL", "Scroll", "Use the scrolling wardrobe artwork background"),
    ("SOLID", "Solid", "Use the solid color background below"),
    ("TRANSPARENT", "Alpha", "Keep transparent alpha behind the character and bloom"),
)


def bg_mode_items(_self, context):
    scene = getattr(context, "scene", None) if context else None
    props = getattr(scene, "zzz_toon", None) if scene else None
    return _BG_ITEMS_EN if wardrobe_language.is_en(props) else _BG_ITEMS_ZH


def _comp_tree(scene):
    return getattr(scene, "compositing_node_group", None) if scene else None


def _group_output(tree):
    if not tree:
        return None
    return next(
        (n for n in tree.nodes if n.type == "GROUP_OUTPUT" and n.is_active_output),
        None,
    )


def find_page_wrap(scene):
    tree = _comp_tree(scene)
    if not tree:
        return None, None, None
    out = _group_output(tree)
    if not out:
        return tree, None, None
    wrap = next(
        (n for n in tree.nodes if n.type == "GROUP" and n.label == _PAGE_LABEL),
        None,
    )
    return tree, out, wrap


def has_page_wrap(scene):
    _tree, out, wrap = find_page_wrap(scene)
    return bool(out and wrap and wrap.inputs and wrap.inputs[0].is_linked)


def _find_solid_group():
    existing = bpy.data.node_groups.get(_SOLID_GROUP_NAME)
    if existing and existing.bl_idname == "CompositorNodeTree":
        return existing
    g = bpy.data.node_groups.new(_SOLID_GROUP_NAME, "CompositorNodeTree")
    g.interface.new_socket(
        name="Foreground", in_out="INPUT", socket_type="NodeSocketColor"
    )
    g.interface.new_socket(name="Color", in_out="INPUT", socket_type="NodeSocketColor")
    g.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    gi = g.nodes.new("NodeGroupInput")
    go = g.nodes.new("NodeGroupOutput")
    sep = g.nodes.new("CompositorNodeSeparateColor")
    inv = g.nodes.new("ShaderNodeMath")
    inv.operation = "SUBTRACT"
    inv.inputs[0].default_value = 1.0
    scale = g.nodes.new("ShaderNodeVectorMath")
    scale.operation = "SCALE"
    add = g.nodes.new("ShaderNodeVectorMath")
    add.operation = "ADD"
    alpha = g.nodes.new("CompositorNodeSetAlpha")
    alpha.inputs["Type"].default_value = "Replace Alpha"
    alpha.inputs["Alpha"].default_value = 1.0
    g.links.new(gi.outputs["Foreground"], sep.inputs[0])
    g.links.new(sep.outputs["Alpha"], inv.inputs[1])
    g.links.new(gi.outputs["Color"], scale.inputs[0])
    g.links.new(inv.outputs["Value"], scale.inputs["Scale"])
    g.links.new(gi.outputs["Foreground"], add.inputs[0])
    g.links.new(scale.outputs["Vector"], add.inputs[1])
    g.links.new(add.outputs["Vector"], alpha.inputs[0])
    g.links.new(alpha.outputs[0], go.inputs["Image"])
    return g


def _remove_solid_node(tree):
    node = tree.nodes.get(_SOLID_NODE_NAME)
    if node is not None:
        ng = node.node_tree
        tree.nodes.remove(node)
        if ng and ng.name == _SOLID_GROUP_NAME and ng.users == 0:
            bpy.data.node_groups.remove(ng)


def _ensure_single_user_comp(scene):
    tree = _comp_tree(scene)
    if tree is not None and tree.users > 1:
        scene.compositing_node_group = tree.copy()
    return find_page_wrap(scene)


def _read_saved_pairs(scene, key):
    try:
        raw = json.loads(scene[key])
    except (KeyError, ValueError, TypeError):
        return []
    return [
        [str(pair[0]), str(pair[1])]
        for pair in raw
        if isinstance(pair, (list, tuple)) and len(pair) == 2
    ]


def _resolve_target_sockets(tree, pairs):
    sockets = []
    for node_name, sock_id in pairs:
        node = tree.nodes.get(node_name)
        if node is None:
            continue
        sock = next((inp for inp in node.inputs if inp.identifier == sock_id), None)
        if sock is not None:
            sockets.append(sock)
    return sockets


def _capture_targets(scene, tree, wrap):
    if _BG_TARGETS_KEY in scene:
        saved = _read_saved_pairs(scene, _BG_TARGETS_KEY)
    else:
        saved = [
            [lk.to_node.name, lk.to_socket.identifier]
            for lk in wrap.outputs[0].links
            if lk.is_valid and not lk.is_muted and lk.to_node.name != _SOLID_NODE_NAME
        ]
        # Preserve an empty target list verbatim; never hijack unrelated Group Output links.
        scene[_BG_TARGETS_KEY] = json.dumps(saved, ensure_ascii=False)
    return _resolve_target_sockets(tree, saved)


def _capture_bloom_targets(scene, tree, bloom_out):
    if _BLOOM_TARGETS_KEY in scene:
        saved = _read_saved_pairs(scene, _BLOOM_TARGETS_KEY)
    else:
        bg_owned = (
            {tuple(pair) for pair in _read_saved_pairs(scene, _BG_TARGETS_KEY)}
            if _BG_TARGETS_KEY in scene
            else set()
        )
        saved = [
            [lk.to_node.name, lk.to_socket.identifier]
            for lk in bloom_out.links
            if lk.is_valid
            and not lk.is_muted
            and lk.to_node.name != _SOLID_NODE_NAME
            and (lk.to_node.name, lk.to_socket.identifier) not in bg_owned
        ]
        scene[_BLOOM_TARGETS_KEY] = json.dumps(saved, ensure_ascii=False)
    return _resolve_target_sockets(tree, saved)


def _rewire_targets(tree, source_socket, targets):
    for dst in targets:
        if dst.is_multi_input:
            if not any(
                lk.from_socket == source_socket and not lk.is_muted for lk in dst.links
            ):
                tree.links.new(source_socket, dst)
        elif not dst.is_linked or dst.links[0].from_socket != source_socket:
            tree.links.new(source_socket, dst)


def _restore_film_transparent(scene):
    if _BG_FILM_KEY in scene:
        scene.render.film_transparent = bool(scene.pop(_BG_FILM_KEY))


def apply_background(scene):
    props = scene.zzz_toon
    mode = getattr(props, "wardrobe_bg_mode", "SCROLL")
    tree, out, wrap = find_page_wrap(scene)
    if not tree or not out or not wrap or not wrap.inputs[0].is_linked:
        return
    if mode == "SCROLL":
        had_override = (
            _BG_TARGETS_KEY in scene or tree.nodes.get(_SOLID_NODE_NAME) is not None
        )
        if not had_override and not wrap.mute:
            _restore_film_transparent(scene)
            return
        tree, out, wrap = _ensure_single_user_comp(scene)
        if had_override:
            targets = _capture_targets(scene, tree, wrap)
            _remove_solid_node(tree)
            _rewire_targets(tree, wrap.outputs[0], targets)
            scene.pop(_BG_TARGETS_KEY, None)
        if wrap.mute:
            wrap.mute = False
        _restore_film_transparent(scene)
    elif mode == "TRANSPARENT":
        tree, out, wrap = _ensure_single_user_comp(scene)
        fg_socket = wrap.inputs[0].links[0].from_socket
        targets = _capture_targets(scene, tree, wrap)
        _remove_solid_node(tree)
        if _BG_FILM_KEY not in scene:
            scene[_BG_FILM_KEY] = bool(scene.render.film_transparent)
        scene.render.film_transparent = True
        if wrap.mute:
            wrap.mute = False
        if targets:
            _rewire_targets(tree, fg_socket, targets)
    elif mode == "SOLID":
        tree, out, wrap = _ensure_single_user_comp(scene)
        fg_socket = wrap.inputs[0].links[0].from_socket
        targets = _capture_targets(scene, tree, wrap)
        _restore_film_transparent(scene)
        if wrap.mute:
            wrap.mute = False
        if not targets:
            _remove_solid_node(tree)
            tree.update_tag()
            return
        solid = tree.nodes.get(_SOLID_NODE_NAME)
        if solid is None:
            solid = tree.nodes.new("CompositorNodeGroup")
            solid.name = _SOLID_NODE_NAME
            solid.label = "Solid background"
            solid.node_tree = _find_solid_group()
            solid.location = (wrap.location.x, wrap.location.y - 160)
        col = props.wardrobe_bg_color
        solid.inputs["Color"].default_value = (col[0], col[1], col[2], 1.0)
        if (
            not solid.inputs["Foreground"].is_linked
            or solid.inputs["Foreground"].links[0].from_socket != fg_socket
        ):
            tree.links.new(fg_socket, solid.inputs["Foreground"])
        _rewire_targets(tree, solid.outputs["Image"], targets)
    tree.update_tag()


def _bloom_sockets(tree):
    bloom_node = next(
        (n for n in tree.nodes if n.label == _BLOOM_LABEL and n.outputs),
        None,
    )
    if bloom_node is None:
        return None, None
    try:
        saturate = bloom_node.inputs["Alpha"].links[0].from_node
        add = saturate.inputs[0].links[0].from_node
        source = add.inputs[0].links[0].from_socket
        if source.node.type == "SEPARATE_COLOR" and source.name == "Alpha":
            before = source.node.inputs[0].links[0].from_socket
            return bloom_node.outputs[0], before
    except (KeyError, IndexError, AttributeError):
        pass
    return None, None


def has_bloom(scene):
    tree, _out, wrap = find_page_wrap(scene)
    if not tree or not wrap:
        return False
    bloom_out, before = _bloom_sockets(tree)
    return bloom_out is not None and before is not None


def _targets_linked_from(targets, source_socket):
    for dst in targets:
        if dst.is_multi_input:
            if not any(
                lk.from_socket == source_socket and not lk.is_muted for lk in dst.links
            ):
                return False
        elif not dst.is_linked or dst.links[0].from_socket != source_socket:
            return False
    return True


def apply_bloom(scene):
    tree, _out, wrap = find_page_wrap(scene)
    if not tree or not wrap:
        return
    bloom_out, before = _bloom_sockets(tree)
    if bloom_out is None or before is None:
        return
    want = bool(getattr(scene.zzz_toon, "wardrobe_show_bloom", True))
    if want:
        if _BLOOM_TARGETS_KEY not in scene:
            return
        tree, _out, wrap = _ensure_single_user_comp(scene)
        bloom_out, before = _bloom_sockets(tree)
        if bloom_out is None:
            return
        targets = _resolve_target_sockets(
            tree, _read_saved_pairs(scene, _BLOOM_TARGETS_KEY)
        )
        if targets:
            _rewire_targets(tree, bloom_out, targets)
        scene.pop(_BLOOM_TARGETS_KEY, None)
    else:
        if _BLOOM_TARGETS_KEY in scene:
            cur_targets = _resolve_target_sockets(
                tree, _read_saved_pairs(scene, _BLOOM_TARGETS_KEY)
            )
            if _targets_linked_from(cur_targets, before):
                return
        tree, _out, wrap = _ensure_single_user_comp(scene)
        bloom_out, before = _bloom_sockets(tree)
        if bloom_out is None or before is None:
            return
        targets = _capture_bloom_targets(scene, tree, bloom_out)
        if targets:
            _rewire_targets(tree, before, targets)
    # Keep SOLID/TRANSPARENT foreground links synchronized with the active chain.
    if getattr(scene.zzz_toon, "wardrobe_bg_mode", "SCROLL") != "SCROLL":
        apply_background(scene)
    else:
        tree.update_tag()


def has_outlines(scene):
    if not scene:
        return False
    return any(
        ob.type == "MESH"
        and (
            ob.modifiers.get("ZZZ_Outline") is not None or ob.get("zzz_outline_helper")
        )
        for ob in scene.objects
    )


def apply_outlines(scene):
    want = bool(getattr(scene.zzz_toon, "wardrobe_show_outlines", True))
    if not want:
        for ob in scene.objects:
            if ob.type != "MESH":
                continue
            mod = ob.modifiers.get("ZZZ_Outline")
            is_helper = bool(ob.get("zzz_outline_helper"))
            if mod is None and not is_helper:
                continue
            # Check modifier/helper presence BEFORE users_scene to avoid quadratic scans.
            if wardrobe._is_shared_object(ob):
                continue
            if mod is not None:
                if _MOD_SAVED_KEY not in ob:
                    ob[_MOD_SAVED_KEY] = [int(mod.show_viewport), int(mod.show_render)]
                mod.show_viewport = False
                mod.show_render = False
            if is_helper:
                if _HLP_SAVED_KEY not in ob:
                    ob[_HLP_SAVED_KEY] = [int(ob.hide_viewport), int(ob.hide_render)]
                ob.hide_viewport = True
                ob.hide_render = True
    else:
        # Flags live directly on each object so restoration survives object renames.
        for ob in scene.objects:
            if ob.type != "MESH":
                continue
            has_mod_saved = _MOD_SAVED_KEY in ob
            has_hlp_saved = _HLP_SAVED_KEY in ob
            if not has_mod_saved and not has_hlp_saved:
                continue
            if wardrobe._is_shared_object(ob):
                continue
            if has_mod_saved:
                mod = ob.modifiers.get("ZZZ_Outline")
                saved = ob.pop(_MOD_SAVED_KEY)
                if mod is not None and len(saved) == 2:
                    mod.show_viewport = bool(saved[0])
                    mod.show_render = bool(saved[1])
            if has_hlp_saved:
                saved = ob.pop(_HLP_SAVED_KEY)
                if ob.get("zzz_outline_helper") and len(saved) == 2:
                    ob.hide_viewport = bool(saved[0])
                    ob.hide_render = bool(saved[1])
        scene.pop("zzz_outline_saved", None)


def _queue_pending(scene, control):
    _pending_showcase.setdefault(scene.session_uid, set()).add(control)


def on_bg_change(settings, _context):
    scene = settings.id_data
    from .fullscreen import active_for

    if active_for(scene):
        _queue_pending(scene, "bg")
        return
    apply_background(scene)
    wardrobe._tag_scene_view3d_redraw(scene)


def on_bloom_change(settings, _context):
    scene = settings.id_data
    from .fullscreen import active_for

    if active_for(scene):
        _queue_pending(scene, "bloom")
        return
    apply_bloom(scene)
    wardrobe._tag_scene_view3d_redraw(scene)


def on_outlines_change(settings, _context):
    scene = settings.id_data
    from .fullscreen import active_for

    if active_for(scene):
        _queue_pending(scene, "outlines")
        return
    apply_outlines(scene)
    wardrobe._tag_scene_view3d_redraw(scene)


def suspend_for_fullscreen(session):
    """Ensure ScrollingPage sees the canonical page wrap & bloom chain, restoring on exit."""
    scene = session.scene
    props = getattr(scene, "zzz_toon", None)
    if props is None:
        return
    bg = getattr(props, "wardrobe_bg_mode", "SCROLL")
    bloom = bool(getattr(props, "wardrobe_show_bloom", True))
    if bg == "SCROLL" and bloom:
        return
    tree, out, wrap = find_page_wrap(scene)
    if not tree or not out or not wrap:
        return
    # Isolate any shared compositor tree BEFORE removing nodes or rewiring links.
    tree, out, wrap = _ensure_single_user_comp(scene)
    if not tree or not out or not wrap:
        return
    targets = _capture_targets(scene, tree, wrap) if bg != "SCROLL" else None
    _remove_solid_node(tree)
    wrap.mute = False
    bloom_out, _before = _bloom_sockets(tree)
    if bloom_out is not None and not bloom and _BLOOM_TARGETS_KEY in scene:
        bloom_targets = _resolve_target_sockets(
            tree, _read_saved_pairs(scene, _BLOOM_TARGETS_KEY)
        )
        if bloom_targets:
            _rewire_targets(tree, bloom_out, bloom_targets)
    if targets:
        _rewire_targets(tree, wrap.outputs[0], targets)
    tree.update_tag()

    def _restore(s=scene, restore_bg=(bg != "SCROLL"), restore_bloom=(not bloom)):
        if restore_bloom:
            apply_bloom(s)
        if restore_bg:
            apply_background(s)

    session.restore.callback(_restore)


def flush_pending(scene):
    if not scene:
        return
    controls = _pending_showcase.pop(scene.session_uid, None)
    if not controls:
        return
    if "bloom" in controls:
        apply_bloom(scene)
    if "bg" in controls:
        apply_background(scene)
    if "outlines" in controls:
        apply_outlines(scene)
    wardrobe._tag_scene_view3d_redraw(scene)


def clear_pending():
    _pending_showcase.clear()


class ZZZ_OT_render_still(bpy.types.Operator):
    bl_idname = "zzz_toon.render_still"
    bl_label = "渲染静帧"

    @classmethod
    def description(cls, context, _properties):
        s = (
            getattr(context.scene, "zzz_toon", None)
            if context and context.scene
            else None
        )
        return wardrobe_language.pick(
            s,
            "以完整参考精度渲染当前帧（可在渲染窗口按 Alt+S 保存图片）",
            "Render the current frame at full reference accuracy (press Alt+S in the render window to save)",
        )

    def execute(self, context):
        bpy.ops.render.render("INVOKE_DEFAULT", use_viewport=False)
        return {"FINISHED"}


CLASSES = (ZZZ_OT_render_still,)
