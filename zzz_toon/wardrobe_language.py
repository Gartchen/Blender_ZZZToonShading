"""Single-language UI localization for ZZZ Toon (exact lookup, never corrupts file paths)."""

import re

EN = {
    "进入全屏预览": "Enter fullscreen preview",
    "相机视图中滚轮推拉 · 空格播放": "Wheel to zoom · Space to play",
    "全身 ↔ 近景": "Full body ↔ Close-up",
    "角色": "Character",
    "通用": "Generic",
    "工程目录": "Output folder",
    "关闭视口细分以加速": "Disable viewport skin smooth",
    "关闭 ZZZ_SkinSmooth 视口细分（保留原渲染开关不变）": "Disable ZZZ_SkinSmooth in viewport (keeps existing render setting)",
    "配置并打开服装预览": "Build and open preview",
    "配置并更新当前预览": "Build and update preview",
    "生成预览工程": "Build preview project",
    "生成的工程": "Generated project",
    "打开上次生成的工程": "Open generated project",
    "在新窗口打开": "Open in new window",
    "覆盖上次生成的文件": "Overwrite previous file",
    "取消构建": "Cancel build",
    "使用所选角色的参数在独立工程中生成可播放的服装预览": "Build a playable outfit preview project for the selected character",
    "播放待机。左键拖动转身或调高度，滚轮推拉，空格暂停，R 复位，Esc 返回": "Play idle. Drag to turn/height, scroll to zoom, Space pause, R reset, Esc exit",
    "播放待机。左键拖动转身或调高度，滚轮推拉，Esc 返回": "Play idle. Drag to turn/height, scroll to zoom, Space pause, R reset, Esc exit",
    "正在生成预览工程": "A preview build is already running",
    "正在配置角色、待机与滚动背景…": "Building character, idle and scrolling background…",
    "正在初始化构建环境…": "Initializing build environment…",
    "正在导入模型与绑定动作…": "Importing model and binding idle…",
    "正在重建材质与派生贴图…": "Building shaders and mip atlases…",
    "正在保存预览工程…": "Saving preview project…",
    "正在预热全屏循环缓存…": "Certifying fullscreen loop…",
    "构建已取消": "Build cancelled",
    "从文件夹自动匹配…": "Auto-fill from folder…",
    "清空槽位": "Clear slots",
    "角色模型 FBX": "Character model FBX",
    "预览待机动画": "Preview idle animation",
    "模型 FBX": "Model FBX",
    "待机动画": "Idle clip",
    "整张滚动背景": "Tiled background",
    "辅助 UV": "Aux UV FBX",
    "辅助 UV 模型 FBX": "Secondary UV FBX",
    "内置辅助 UV": "Use bundled secondary UV",
    "脸部与眼睛": "Face & eyes",
    "头发": "Hair",
    "服装": "Outfit",
    "武器与羽翼": "Weapon & wings",
    "MatCap": "MatCap",
    "采样图集": "Mip atlases",
    "颜色与细纹": "Color & fine detail",
    "滚动背景": "Scrolling background",
    "几何辅助数据": "Geometry data",
    "高级 / 参考覆盖（可留空）": "Advanced / Reference overrides (optional)",
    "基础必填贴图": "Required base textures",
    "使用下方三层页面素材": "Use the three layers below",
    "自动匹配或生成": "Auto-match or generate",
    "使用内置文件": "Use bundled file",
    "选择文件": "Choose file",
    "脸部轮廓顶点数据": "Face outline vertices",
    "大字图案": "Large lettering",
    "小字图案": "Small lettering",
    "背景明暗底图": "Background shading",
    "表面细纹": "Surface detail",
    "角色调色 LUT": "Character color LUT",
    "面部光照图": "Face lightmap",
    "眼睛颜色查找表": "Eye color LUT",
    "脸部": "Face",
    "宝石": "Gem",
    "羽翼": "Wings",
    "武器": "Weapon",
    "底色": "Base color",
    "法线与光照": "Normal & lighting",
    "材质遮罩": "Material mask",
    "辅助通道": "Aux channels",
    "原始网格": "Source mesh",
    "描边网格": "Outline mesh",
    "表面顶点数据": "Surface vertices",
    "脸部顶点数据": "Face vertices",
    "眼部顶点数据": "Eye vertices",
    "辅助 UV 数据": "Secondary UV data",
    "面部投影遮挡数据": "Face shadow receiver",
    "角色模型槽需要 FBX 文件": "The model slot requires an FBX file",
    "预览待机动画槽需要 Unity .anim 或 AnimationClip JSON": "The idle slot requires a Unity .anim or AnimationClip JSON",
    "待机动画没有绑定到所选模型的骨架": "The idle clip has no tracks bound to this model's rig",
}

_PREFIXES = (
    ("请填写有效文件：", "Select valid files: "),
    ("动画与所选角色不匹配：", "Idle does not match the character: "),
    (
        "模型的骨架、蒙皮、网格或材质槽与所选服装不匹配：",
        "The rig, skin, meshes or material slots do not match the outfit: ",
    ),
    ("图片无法解码：", "Cannot decode image: "),
    (
        "此槽使用偏置 Mip 采样，需要边长为 2 的幂的方形贴图：",
        "This slot uses biased mip sampling and requires a square power-of-two texture: ",
    ),
)

_PART_RE = re.compile(r"^服装 (\d+)$")
_MATCAP_RE = re.compile(r"^MatCap (.+)$")


def is_en(settings=None):
    if settings is not None:
        return getattr(settings, "wardrobe_language", "ZH") == "EN"
    return False


def pick(settings, zh, en):
    return en if is_en(settings) else zh


def _translate_token(token):
    if token in EN:
        return EN[token]
    m = _PART_RE.match(token)
    if m:
        return f"Outfit {m.group(1)}"
    m = _MATCAP_RE.match(token)
    if m:
        return f"MatCap {m.group(1)}"
    if "、" in token and "\\" not in token and "/" not in token:
        return ", ".join(_translate_token(p) for p in token.split("、"))
    return token


def _translate_slot_title(value):
    if value in EN:
        return EN[value]
    if " · " in value:
        parts = value.split(" · ")
        return " · ".join(_translate_token(p) for p in parts)
    return _translate_token(value)


def text(settings, value):
    """Translate known UI labels and structured messages without mangling file paths."""
    if not value or not is_en(settings):
        return value
    direct = EN.get(value)
    if direct is not None:
        return direct
    for zh_pre, en_pre in _PREFIXES:
        if value.startswith(zh_pre):
            rest = value[len(zh_pre) :]
            if zh_pre == "请填写有效文件：":
                items = []
                for entry in rest.split("、"):
                    if entry.endswith(")") and " (" in entry:
                        title, fname = entry.rsplit(" (", 1)
                        items.append(f"{_translate_slot_title(title)} ({fname}")
                    else:
                        items.append(_translate_slot_title(entry))
                return en_pre + ", ".join(items)
            return en_pre + rest
    return _translate_slot_title(value)
