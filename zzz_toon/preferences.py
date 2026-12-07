"""Persistent add-on preferences and derived Mip cache management."""

import os
from pathlib import Path
import re

import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty

from . import wardrobe_language

MIP_CACHE_PREFIX = "zzz_mip_"
MIP_CACHE_FILE_RE = re.compile(r"^zzz_mip_[0-9a-f]{64}\.exr$")

_LANG_ITEMS = (
    ("ZH", "中文", "使用简体中文界面"),
    ("EN", "English", "Use English UI"),
)
_syncing = False


def get_prefs():
    ctx = getattr(bpy, "context", None)
    prefs = getattr(ctx, "preferences", None) if ctx else None
    addons = getattr(prefs, "addons", None) if prefs else None
    entry = addons.get(__package__) if addons else None
    return entry.preferences if entry is not None else None


def resolve_mip_cache_dir(override=""):
    raw = (override or "").strip()
    if not raw:
        prefs = get_prefs()
        if prefs and prefs.mip_cache_dir.strip():
            raw = prefs.mip_cache_dir.strip()
    if not raw:
        raw = os.environ.get("ZZZ_MIP_CACHE_DIR", "").strip()
    if raw:
        return Path(bpy.path.abspath(raw)).resolve()
    base = bpy.utils.user_resource("DATAFILES", path="ZZZ Mip Cache", create=True)
    if base:
        return Path(base)
    return Path.home() / ".cache" / "zzz_toon_mips"


def sync_scene_language(settings, _context=None):
    global _syncing
    if _syncing:
        return
    prefs = get_prefs()
    if prefs is None:
        return
    lang = getattr(settings, "wardrobe_language", "ZH")
    if prefs.language != lang:
        _syncing = True
        try:
            prefs.language = lang
        finally:
            _syncing = False


def _on_pref_language(self, _context):
    global _syncing
    if _syncing:
        return
    _syncing = True
    try:
        for sc in bpy.data.scenes:
            props = getattr(sc, "zzz_toon", None)
            if props is not None and props.wardrobe_language != self.language:
                props.wardrobe_language = self.language
    finally:
        _syncing = False


class ZZZ_OT_clear_mip_cache(bpy.types.Operator):
    bl_idname = "zzz_toon.clear_mip_cache"
    bl_label = "清理 Mip 贴图缓存"
    bl_description = "删除外部 FP16 EXR 派生 Mip 缓存文件（下次构建时按需重建）"

    @classmethod
    def description(cls, context, _properties):
        s = (
            getattr(context.scene, "zzz_toon", None)
            if context and context.scene
            else None
        )
        return wardrobe_language.pick(
            s,
            "仅删除插件生成的 zzz_mip_*.exr 缓存文件（不会触碰其他 EXR；已打包或已载入内存的源贴图会在重开时自动重建，未打包的外置贴图需重新构建预览）",
            "Delete only add-on-generated zzz_mip_*.exr cache files (packed or resident source textures auto-regenerate on reopen; rebuild unpacked projects if needed)",
        )

    def execute(self, context):
        cache_dir = resolve_mip_cache_dir()
        removed = 0
        freed = 0
        if cache_dir.is_dir():
            for path in list(cache_dir.iterdir()):
                if (
                    not MIP_CACHE_FILE_RE.match(path.name)
                    or path.is_symlink()
                    or not path.is_file()
                ):
                    continue
                try:
                    size = path.stat().st_size
                    path.unlink()
                    removed += 1
                    freed += size
                except OSError:
                    pass
        mb = freed / (1024 * 1024)
        s = (
            getattr(context.scene, "zzz_toon", None)
            if context and context.scene
            else None
        )
        msg = wardrobe_language.pick(
            s,
            f"已清理 {removed} 个缓存文件（释放 {mb:.1f} MB）",
            f"Removed {removed} cached mip file(s) ({mb:.1f} MB freed)",
        )
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class ZZZToonPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    language: EnumProperty(
        name="Default Language",
        items=_LANG_ITEMS,
        default="ZH",
        options=set(),
        update=_on_pref_language,
    )
    scroll_zoom: BoolProperty(
        name="Camera Wheel Zoom",
        description="In wardrobe camera view, scroll wheel zooms smoothly between full-body and close-up",
        default=True,
        options=set(),
    )
    open_in_new_window: BoolProperty(
        name="Open Generated Project in New Window",
        description="Launch a separate Blender window instead of opening the built preview in the current window",
        default=False,
        options=set(),
    )
    auto_setup_view: BoolProperty(
        name="Auto-Enter Rendered View on Open",
        description="Automatically switch camera viewports to Rendered mode when opening a wardrobe preview project",
        default=True,
        options=set(),
    )
    mip_cache_dir: StringProperty(
        name="Mip Cache Folder",
        description="Leave blank to use Blender's user data folder (ZZZ Mip Cache)",
        subtype="DIR_PATH",
        default="",
        options=set(),
    )
    pack_derived_mips: BoolProperty(
        name="Pack Derived Mips Into .blend",
        description="Embed generated mip atlases inside each .blend (source textures remain external; use File > External Data > Pack Resources to share a single file)",
        default=False,
        options=set(),
    )

    def draw(self, _context):
        en = self.language == "EN"
        col = self.layout.column()
        col.use_property_split = True
        col.use_property_decorate = False

        box = col.box()
        box.label(
            text="Interface & Navigation" if en else "界面与交互",
            icon="PREFERENCES",
        )
        row = box.row(align=True)
        row.prop(self, "language", text="Language" if en else "默认语言", expand=True)
        box.prop(
            self,
            "scroll_zoom",
            text="Wheel zoom in camera view" if en else "相机视图中启用滚轮推拉",
        )
        box.prop(
            self,
            "open_in_new_window",
            text="Open built project in new window" if en else "构建完成后在新窗口打开",
        )
        box.prop(
            self,
            "auto_setup_view",
            text="Auto-enter Rendered view on open"
            if en
            else "打开预览工程时自动进入渲染视图",
        )

        cache_box = col.box()
        cache_box.label(
            text="Derived Mip Atlas Cache (FP16 ZIP EXR)"
            if en
            else "派生 Mip 图集缓存（FP16 压缩 EXR）",
            icon="FILE_CACHE",
        )
        cache_box.prop(
            self,
            "mip_cache_dir",
            text="Cache folder" if en else "缓存目录",
            placeholder="Default Blender data folder"
            if en
            else "默认使用 Blender 用户数据目录",
        )
        cache_box.prop(
            self,
            "pack_derived_mips",
            text="Pack derived mips into .blend (larger files)"
            if en
            else "将派生 Mip 打包进 .blend（仅含派生图集，体积较大）",
        )
        cache_box.operator(
            "zzz_toon.clear_mip_cache",
            text="Clear Mip Cache" if en else "清理 Mip 贴图缓存",
            icon="TRASH",
        )


CLASSES = (ZZZ_OT_clear_mip_cache, ZZZToonPreferences)
