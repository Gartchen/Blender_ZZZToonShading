<div align="center">

# ZZZ Toon

**面向 Blender EEVEE 的《绝区零》服装预览渲染与材质槽检查插件**

[![Blender](https://img.shields.io/badge/Blender-5.3%2B-E87D0D?logo=blender&logoColor=white)](https://www.blender.org/)
[![Release](https://img.shields.io/github/v/release/Gartchen/Blender_ZZZToonShading?label=Release&color=2ea44f)](https://github.com/Gartchen/Blender_ZZZToonShading/releases/latest)
[![Platform](https://img.shields.io/badge/Platform-Windows%20x64-0078D6)](#兼容性与验证)
[![License](https://img.shields.io/badge/License-GPL--3.0--or--later-blue)](LICENSE)

[**English**](README.md) · [**下载最新版**](https://github.com/Gartchen/Blender_ZZZToonShading/releases/latest) · [**5 分钟白话入门**](docs/quickstart.zh-CN.md) · [**按角色查资产清单**](docs/asset-checklist.zh-CN.md) · [**更新日志**](CHANGELOG.md)

<br>

![Remielle、Velina、Vivian — 游戏 GPU 抓帧与 Blender 5.3 EEVEE 同机位近景对比](docs/media/hero-banner.jpg)

</div>

> **一句话介绍：** 填入你自己的角色模型（FBX）、游戏贴图与待机动画，**ZZZ Toon** 会自动构建一个可编辑的 Blender 工程，还原《绝区零》**服装预览页**的着色、描边、边缘光、Bloom、透明刘海/眼睛分层、滚动背景以及全身 ↔ 近景连续取景，并省去游戏 UI，适合材质观察、画面对照与角色出片。

---

## 核心特性

- **参考级 EEVEE 着色还原** — 重建身体/头发 `D/N/M/A` 通道与材质 ID 阴影、MatCap 反射、脸部 SDF 光照图、眼睛查色表（Eye LUT）、透明刘海遮挡、描边与动态 Bloom。
- **快速视口 + 满精度 F12 渲染** — 内置 **快速视口 / 参考精度** 一键切换：快速模式关闭视口 `ZZZ_SkinSmooth` 细分并在交互播放/拖帧时延迟更新 CPU 刘海投影（切帧提速 **9–21×**）；参考模式经 ROI 与前缀和裁剪也提速 **3–6.6×**。最终渲染（`F12`）始终保持完整参考精度。
- **一键从文件夹自动匹配** — 只需选中资产目录，自动递归回填匹配的 FBX、待机 `.anim` 与 23–24 张基础贴图，告别逐格手动点选（重名项自动跳过防误填）。
- **非阻塞后台流程 & 轻量化工程** — FBX 槽位扫描与工程构建均在后台运行，实时显示阶段、耗时并支持一键取消；默认在当前窗口直接打开/覆盖更新（可选新窗口打开）；派生 Mip 图集改为 **FP16 ZIP 压缩 EXR 外部哈希缓存**，大幅减小 `.blend` 体积且跨重建复用。
- **全屏转身预览 & 快捷出片栏** — 全屏模式支持左键拖动转身/调高度、滚轮推拉、`Space` 暂停、`R` 复位、`1/2` 切全身/近景、`H` 固定/隐藏左下角自动淡出提示条、`Esc` 退出；预览面板内置一键切换 **滚动 / 纯色 / 透明背景**、开关 **Bloom / 描边** 与 **渲染静帧**。
- **支持 Blender 5.3 拖拽安装** — 内置通过官方校验的 `blender_manifest.toml`，可直接把 ZIP 拖入 Blender 窗口安装，同时兼容传统「从磁盘安装」。

---

## 两种工作方式

| 入口 | 覆盖角色 / 范围 | 效果示意 | 输入与结果 |
| :--- | :--- | :---: | :--- |
| **专用服装预设** | **Remielle**、**Velina**、**Vivian**（已验证服装，附[起始工程](examples)） | <img src="docs/media/remielle-close.jpg" width="140" alt="专用预设效果"><br><sub>Remielle · Velina · Vivian</sub> | 自动匹配或手选模型、贴图与待机。载入校准后的材质绑定、灯光、镜头范围、动态与骨骼修正。 |
| **通用 / Generic** | 任意《绝区零》角色 FBX（已用**星见雅**默认服装及上述三套样本验证） | <img src="docs/media/generic-slot-inspector.jpg" width="140" alt="通用材质槽检查器"><br><sub>3D 橙色高亮定位</sub> | 仅需单个 FBX 即可列出、筛选并在 3D 视图中高亮定位全部材质槽；补充贴图和待机可预览六类共用部件，提供材质 JSON 与 `FrameAnalysis` 抓帧可查看逐槽绘制证据。 |

> 两种入口共享同一套核心着色代码；伞面正反面 UV、眼睛查色索引、独立配件绘制等服装特化绑定仍需逐套核验。[为什么完整预览按服装配置 →](docs/generic-scope.zh-CN.md)

---

## 基础文件 vs. 完整参考文件效果对照

手里**只有常规 FBX + 贴图 + `.anim`**（没有可选的 `.npz` / `.exr` 参考辅助文件）能到什么效果？插件会自动派生线性 Mip、程序生成滚动背景与近似调色：

![只填基础文件（上排）与完整本地参考文件（下排）的效果对比：Remielle、Velina、Vivian](docs/media/fresh-install.jpg)

- **上排（`Base inputs`）**：仅填 FBX + 待机 + 23–24 张基础贴图，所有高级/可选槽位留空。
- **下排（`Full local inputs`）**：在基础文件之外补齐可选的 `uv.fbx`、`.npz` 顶点数据、LUT `.exr` 与原版 Mip 图集。逐项文件名见[完整资产清单](docs/asset-checklist.zh-CN.md)。

---

## 三套服装效果展示

近景图对比游戏 GPU 抓帧与 Blender 同机位渲染；全身图附带一帧游戏录屏；动图为 Blender 实时转身效果（均使用各角色完整参考文件；点击任意图片可看原图）。

<table>
  <thead>
    <tr>
      <th>服装预设</th>
      <th>近景对比（游戏 vs Blender）</th>
      <th>全身服装对比</th>
      <th>Blender 转身预览</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td><b>Remielle</b><br><sub>26 基础 / 53 完整</sub></td>
      <td><a href="docs/media/remielle-close.jpg"><img src="docs/media/remielle-close.jpg" width="290" alt="Remielle 近景对比"></a></td>
      <td><a href="docs/media/remielle-full.jpg"><img src="docs/media/remielle-full.jpg" width="290" alt="Remielle 全身对比"></a></td>
      <td><a href="docs/media/remielle-turn.gif"><img src="docs/media/remielle-turn.gif" width="220" alt="Remielle 转身预览"></a></td>
    </tr>
    <tr>
      <td><b>Velina</b><br><sub>26 基础 / 57 完整</sub></td>
      <td><a href="docs/media/velina-close.jpg"><img src="docs/media/velina-close.jpg" width="290" alt="Velina 近景对比"></a></td>
      <td><a href="docs/media/velina-full.jpg"><img src="docs/media/velina-full.jpg" width="290" alt="Velina 全身对比"></a></td>
      <td><a href="docs/media/velina-turn.gif"><img src="docs/media/velina-turn.gif" width="220" alt="Velina 转身预览"></a></td>
    </tr>
    <tr>
      <td><b>Vivian</b><br><sub>25 基础 / 43 完整</sub></td>
      <td><a href="docs/media/vivian-close.jpg"><img src="docs/media/vivian-close.jpg" width="290" alt="Vivian 近景对比"></a></td>
      <td><a href="docs/media/vivian-full.jpg"><img src="docs/media/vivian-full.jpg" width="290" alt="Vivian 全身对比"></a></td>
      <td><a href="docs/media/vivian-turn.gif"><img src="docs/media/vivian-turn.gif" width="220" alt="Vivian 转身预览"></a></td>
    </tr>
  </tbody>
</table>

---

## 快速安装与上手

1. 前往 [Releases](https://github.com/Gartchen/Blender_ZZZToonShading/releases/latest) 下载安装包 ZIP（**不要解压**）。
2. 在 **Blender 5.3+** 中直接将 ZIP **拖入窗口**（或点 **编辑 → 偏好设置 → 插件 → 从磁盘安装**），启用 **ZZZ Toon**。
3. 鼠标移到 **3D 视图** 按 **`N`**，打开右侧 **ZZZ Toon** 面板，选择角色 → 点 **从文件夹自动匹配…** → 点 **配置并打开服装预览**。

![4 步快速上手流程图与全屏预览快捷键速查](docs/media/quickstart-guide-zh.jpg)

---

## 文档导航

| 想了解什么 | 推荐阅读 |
| :--- | :--- |
| 安装插件、一键匹配文件、播放与导出 | [5 分钟白话入门](docs/quickstart.zh-CN.md) |
| 按角色和精确文件名核对手里缺什么 | [三套服装完整资产清单](docs/asset-checklist.zh-CN.md) |
| 模型/动作/图片分别填哪一格、检查提示怎么读 | [文件与材质检查指南](docs/inputs.zh-CN.md) |
| `D/N/M/A`、脸部阴影、眼睛查色和 MatCap 原理 | [着色图文教程](docs/shading.zh-CN.md) |
| 通用模式边界、为什么新服装需要预设与贡献步骤 | [通用范围与预设设计](docs/generic-scope.zh-CN.md) |
| 反馈 Bug、提交 PR 或贡献新服装预设 | [贡献指南](CONTRIBUTING.md) |

---

## 从原始资源到 Blender 场景

| 环节 | 插件的处理 |
| :--- | :--- |
| **模型与动作** | 导入带骨架和蒙皮的 FBX，保留网格、材质槽、三角面、UV 与顶点色；绑定匹配的 Unity 文本 `.anim` 或 AnimationClip JSON，并应用已验证的附件骨骼修正。 |
| **角色着色** | 依据支持的游戏着色操作与材质表重建 EEVEE 节点（`D/N/M/A`、材质 ID、MatCap、脸部光照图、眼睛查色表、眉睫与刘海遮挡）。 |
| **轮廓与合成** | 生成描边、边缘光、透明覆盖、角色 LUT 调色与动态 Bloom，并合成到滚动背景（或一键切换纯色/透明背景）。 |
| **播放与输出** | 输出独立的 `.blend` 可编辑工程，支持全屏转身预览（`Space`/`R`/`1`/`2`/`H`/`Esc`）、快速/参考视口切换以及 Blender 静帧/动画渲染。 |

---

## 兼容性与验证

- **运行环境：** 在 **Windows x64 + Blender 5.3.0 (EEVEE)** 上验证。安装包仅含插件代码、预设配置与生成背景资源，**不包含任何游戏模型、贴图或动画**。
- **输入格式：** 带蒙皮 `.fbx`、Unity 文本 `.anim` 或受支持的 AnimationClip `.json`、常规贴图（`.png`/`.tga`/`.dds`/`.exr` 等），以及可选的辅助 UV `.fbx`、原始材质 `.json` 和 `FrameAnalysis` 目录。
- **验证范围：** 四套测试模型共 75 个原始材质槽，逐槽校验生成前与保存重开后的定位；优化后通过 18/18 `qa2` 参考渲染逐像素回归（0 通道差异）与同机位抓帧对照。
- **源码结构：** 渲染与运行时位于 [`zzz_toon/`](zzz_toon)，服装预设参数与槽位表位于 [`zzz_toon/wardrobe_data/`](zzz_toon/wardrobe_data)。

---

## 常见问题（FAQ）

<details>
<summary><b>哪里可以获取角色模型、贴图和待机动画？</b></summary>

本仓库**不提供也不链接**任何受版权保护的游戏资产。请自行准备合法导出的匹配文件，并按[完整资产清单](docs/asset-checklist.zh-CN.md)核对文件名。
</details>

<details>
<summary><b>为什么需要 Blender 5.3？支持 macOS / Linux 吗？</b></summary>

合成器节点组接口、EEVEE Next AOV/图层与全屏离屏 GPU 管线均基于 **Windows 平台 Blender 5.3.0** 开发验证，旧版 Blender 4.x 存在 API 差异。macOS / Linux 暂未完整测试（非 Windows 系统会自动跳过 Win32 原生全屏检测）。
</details>

<details>
<summary><b>视口播放掉帧怎么办？</b></summary>

保持面板上的 **快速视口**（默认开启）。若打开的是旧版保存的工程且 `ZZZ_SkinSmooth` 仍在视口启用，可点一下面板里的 **关闭视口细分以加速**。如需 60 FPS 流畅转身观赏，推荐点击 **进入全屏预览**。最终渲染（`F12`）不受影响，始终为满精度。
</details>

<details>
<summary><b>在相机视图里滚轮变成推拉镜头了，想恢复原生缩放怎么办？</b></summary>

点击 **ZZZ Toon** 面板右上角的齿轮图标（⚙）打开插件偏好设置，取消勾选 **相机视图中启用滚轮推拉** 即可。
</details>

<details>
<summary><b>派生 Mip 图集缓存在哪里？想把工程发给别人怎么办？</b></summary>

默认以紧凑的 **FP16 ZIP 压缩 OpenEXR**（`zzz_mip_*.exr`）缓存在 Blender 用户数据目录的 `ZZZ Mip Cache` 下（可在插件偏好设置中修改目录或安全清理——只删除插件生成的缓存文件，重开旧工程只要原贴图还在会自动重建）。勾选 **将派生 Mip 打包进 `.blend`** *仅*会嵌入派生图集（普通源贴图仍为外部引用）；如需将完整工程打成单文件发给他人，请使用 Blender 的 **文件 → 外部数据 → 打包资源**。
</details>

---

## 开源协议与致谢

插件源码基于 **[GNU GPL-3.0-or-later](LICENSE)** 协议开源。  
本项目为独立社区作品。《绝区零》游戏美术、角色及参考画面版权归原作者（米哈游 / HoYoverse）所有。开发过程参考了社区项目 [HoyoToon](https://github.com/Hoyotoon/HoyoToon)。
