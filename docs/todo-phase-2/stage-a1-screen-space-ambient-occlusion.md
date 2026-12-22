# 阶段 A-1：屏幕空间环境遮蔽与 GTAO

接续 [Phase 2 大纲](overview.md#8-里程碑-a-的光栅补充专题) 与 [Stage 3](stage-3-motion-history-taa.md)。

**首周目标为 A-1.2 的独立 AO 目标、A-1.3 的保边滤波与间接漫反射合成，以及 A-1.5 的基本验收。**
空间结果可对照后转入 [阶段 4 Ray Query](stage-4-ray-query.md)。A-1.4 独立时域、半分辨率和深度金字塔按实测需求追加。

**版本边界**　2026-12-22 核对的本地预览基于 `49c65e8`。主线该提交尚未包含 AO 预览的 C++、GLSL 和 SPIR-V。
从该提交开始时先做第 3.1 节和原始 GTAO 调试预览，已有预览时直接做第 3.2 节的独立目标。

使用预览版本时，在 **Display** 选择 Deferred，将 G-buffer attachment 设为
`Rendered output` 并关闭阴影深度预览，可在 **Debug View** 查看 `SSAO probe` 和 `GTAO raw`。
前者在 Deferred Lighting 中提前返回灰度，后者切换片元管线并直接写 HDR 目标。两者都只做预览，
尚未提供 Lighting 可以采样的独立 AO 图像，普通 Lit 的 AO 仍来自材质。

## 1. 交付范围

在 Deferred Lit 中增加可独立关闭的屏幕空间可见度。接触面、墙角和柱脚主要遮蔽间接漫反射。首版使用全分辨率、单采样、图形队列上的全屏 pass。保留原始与空间滤波两种视图，用 SSAO 作对照。独立时域视图留到 A-1.4。

参数从视空间长度开始定义。半分辨率、深度金字塔、弯曲法线、镜面遮蔽和多次反弹分别作为后续优化。先在全分辨率下对齐 G-buffer、AO 和 Lighting 的像素中心。

```text
G-buffer → [Tiled Light Cull] → 原始 GTAO → 保边滤波 → Deferred Lighting
                                                        ↓
                                               [TAA Resolve] → Present / UI
```

方括号表示可按配置或资源能力跳过的区间。AO 产生标量可见度，`1` 表示不增加遮蔽。只显示 AO 时，输出走现有 Debug View 的曝光旁路，避免 AO 灰度进入 TAA 颜色历史。

## 2. 当前代码与职责

| 位置 | 对 A-1 的用途 |
|---|---|
| [DeferredRendering.cpp](../../src/render/deferred/DeferredRendering.cpp) | G-buffer 生产与附件转换。法线在 color 0，`xyz` 为有符号世界法线，`a < 0.5` 为背景。Depth 是 Vulkan `[0,1]` 的设备深度 |
| [SceneUniforms.cpp](../../src/render/frame/SceneUniforms.cpp) | 生成匹配本帧 G-buffer 的投影。启用 TAA 时逆投影包含本帧 jitter |
| [DeferredLighting.cpp](../../src/render/deferred/DeferredLighting.cpp) | 按飞行帧槽绑定 G-buffer 和 Deferred UBO，在集成组采样 AO 输出 |
| [FrameSubmission.cpp](../../src/render/frame/FrameSubmission.cpp) | 计划在 Lighting 前录制 AO。若追加时域，只在成功提交后推进索引 |
| `src/render/deferred/ao/`、`assets/shaders/deferred/ao/` | 后续的 AO 目标、pipeline、采样、滤波和 AO history；每个独立 shader 与它的 SPIR-V 相邻 |
| [PostProcessing.cpp](../../src/render/post/PostProcessing.cpp) | 沿用 resize 等待和重建边界，安排 AO 与输入图像的创建销毁顺序 |
| [RenderSettings.hpp](../../src/render/RenderSettings.hpp)、[DisplayPanel.cpp](../../src/ui/panels/DisplayPanel.cpp) | 模式与参数。第一个预览复用 Debug View 和基线取消逻辑 |
| `src/diagnostics/`、`src/render/resources/RenderTargetDiagnostics.cpp` | 实际 pass 耗时、提交配置、名义载荷与基线导出 |

AO 资源由 Renderer 持有。新增的 C++ 实现加入 CMake 源表，GLSL include 由 shader 入口引用。运行时读取的是构建目录的 assets。只改 shader 时，编译后还要把对应 `.spv` 同步到运行目录。

## 3. 按什么顺序手敲

| 分组 | 目的与范围 | 完成后能看到什么 |
|---|---|---|
| A-1.1 SSAO 预览（本地） | 在 Deferred Lighting 里用现有深度、法线和逆投影验证取样。在 `deferred/ao/ssao_probe.glsl` 放局部算法 | Debug View 有 `SSAO probe`。背景白色，接触处变暗，普通 Lit 可直接对照 |
| A-1.2 独立 GTAO（本地有原始预览） | 创建每帧槽原始 AO 目标，跑视空间双向 horizon 搜索和 GTAO 积分 | 可查看原始 GTAO，并和 SSAO 对照 |
| A-1.3 空间滤波与光照合成 | 用深度与法线保护边缘，接入间接漫反射，开放半径和质量档 | 原始与滤波结果可切换，Lit 可独立关闭 AO |
| A-1.4 独立 AO 时域（延期） | 用自有历史和 Stage 3 motion 做遮蔽积累 | 慢移时降低采样噪声，新显露处能及时回退 |
| A-1.5 计时与功能验收 | 各区间计时、配置、资源估算并做固定机位对照 | 能说明画质、成本、薄物体限制及资源代价 |

### 3.1 SSAO 灰度预览复盘

目的在于验证坐标并得到一个可比较的参考。第一轮只改 `RenderSettings.hpp`、`DisplayPanel.cpp`、`deferred_lighting.frag`，并新增一个 GLSL include。利用已有的 `frame.shadowFlags.w` 传 Debug View 编号，不增加 UBO 字段。

1. 增加 `DebugView::SsaoProbe = 11`。Debug View 菜单按枚举值过滤各项，Tiled 的两个选项保留现有条件，SSAO 在全灯和 Tiled 的 Deferred 路径均可选。
2. 用 `(pixel + 0.5) / extent` 计算 UV，以 `uv * 2 - 1` 得到 NDC 的 x/y。z 直接取设备深度，乘 `deferredFrame.inverseProjection` 后除以 w。法线通过 `normalize(mat3(frame.view) * worldNormal)` 变到相同的视空间。
3. 初值用 8 个屏幕方向、2 个半径步、0.75 场景长度单位。用投影把半径换成每轴像素数，再在视空间按真实距离剔除核外样本。只让落在法线半球内、足够近的邻点产生遮蔽。忽略背景和出界样本，固定归一化分母，避免屏幕边缘因分母缩小而额外变黑。
4. 在 Deferred Lighting 读取法线标记后接入灰度早返回。背景写 1，表面写可见度。已有场景构建逻辑会为 Debug View 旁路 tone mapping，TAA Resolve 只接受 Lit。

先在 `shadow-playground` 的箱底、柱脚和地面看原始灰度，再换到 `sponza` 看墙角和较远表面。灰度预览在没有 IBL 时也能看见遮蔽。若整屏发灰，优先核对 UV、视空间法线与源码/运行目录的 SPIR-V，它们会影响每个像素。

### 3.2 从预览迁移到独立目标

先将下方 GTAO 积分写入 `assets/shaders/deferred/ao/gtao_raw_preview.frag`，使用已有的 Deferred 输入布局、全屏顶点 shader 与 HDR 输出做灰度预览。
在 `AppConfig.hpp` 登记 SPIR-V 路径，随 Deferred 管线创建与释放预览管线，在 `DebugView` 和 Display 菜单登记 `GtaoRaw`，
仅在该调试模式下切换管线。已有预览的工作区可直接复用其中的视空间重建与积分代码。
第一步把原始可见度写入本帧槽的单通道图像，在 Debug View 显示它，与原预览对照。第二步增加滤波目标，
保留原始图供比较。确认像素中心和边缘都一致后再改 Lit，避免同时调试采样坐标和亮度。

- 从视空间采样点与中心点的差构建双向 horizon。以相机方向为切片轴方位采样基准，把几何法线投影到切片平面，对可见弧做余弦加权解析积分，再对切片取均值。以 GTAO 论文的积分为目标，有限视空间半径和厚度衰减参考 XeGTAO。可从 3 对双向切片、每侧 4 步开始比较。SSAO 预览的邻点权重作为对照单独保留。 [原始 GTAO 技术报告](https://research.activision.com/publications/archives/atvi-tr-16-01practical-realtime-strategies-for-accurate-indirect-occlusion) · [Intel XeGTAO](https://github.com/GameTechDev/XeGTAO)
- 先用每槽两个 `VK_FORMAT_R16_SFLOAT` 目标分别保存原始和滤波后的可见度。创建前查颜色附件与采样能力、组合 usage 与尺寸限制。AO 资源不可用时由现有 Deferred 继续输出。
- 滤波先做小范围深度/法线引导平均。以线性视空间深度差和 `dot(N0,N1)` 拒绝跨表面的 tap，背景保持 1。半分辨率版后续需要明确代表像素及深度/法线引导上采样，再单独测量画质和成本。
- AO 从 G-buffer 现有片元采样 layout 读取。各 AO pass 之间做颜色附件写入 → 片元采样依赖，输出使用 `SHADER_READ_ONLY_OPTIMAL`。帧槽 fence 保证复用，resize 等待既有 GPU 工作结束后，先释放引用旧视图的描述符，再更换图像。GPU 资源与录制留在 `deferred/ao/`，`FrameSubmission` 只组织顺序。

### 3.3 合成只遮蔽间接漫反射

目的在于让墙角和接触区域变暗，同时保持原有直射光、阴影、高光、Emissive 与天空行为。

- `lighting.glsl::evaluateSurfaceLighting()` 当前用材质 AO 乘 ambient 和 IBL。为屏幕可见度增加独立参数，Forward 与关闭 AO 的 Deferred 传 1。让材质原有 AO 保留在原来的项上，额外的屏幕 AO 只乘环境漫反射及 IBL 中的 `kD * diffuse`。
- 第一版用 `materialAo * mix(1.0, screenVisibility, strength)` 作为漫反射因子。注意 glTF 材质 AO 常含烘焙遮蔽，测试墙角时可先把材质 AO 设为 1，再逐步调强度，避免重复压暗。
- 集成时可以在 Deferred 输入 set 的 0–7 后追加 AO binding，保持 Tiled 的原绑定号。同步更新 layout、pool、每槽 descriptor writes、pipeline 和能力判定。分配了该 binding 的路径始终绑定合法的采样视图，关闭或跳过时 shader 使用可见度 1。若设备无法使用扩展后的布局，保留现有 Deferred pipeline 与布局。
- 用 `sponza` 或 `material-lab` 对比 Lit 开关，确认场景有 ambient 或 IBL。 `shadow-playground` 默认两项强度为 0，适合先观察灰度预览。

### 3.4 可选扩展 · AO 时域使用自己的历史

目的在于减少原始 GTAO 换方向时的噪声，同时让遮挡显露处及时使用当前帧。

- AO history 在 **Lighting 前**，按对应帧的 **G-buffer 网格** 存储。令 `uv` 是当前 jittered G-buffer 像素中心，motion 为 Stage 3 生产的 `previousUnjitteredUv - currentUnjitteredUv`。采样上一张 jittered AO 时用 `previousUv = uv - currentJitter + motion.xy + previousJitter`。TAA 的历史在未抖动输出网格，二者共用 motion 语义，各自处理网格偏移。
- AO 两组 history 保存可见度、线性深度、世界法线和 surface key。用现有六 MRT 的 motion/key，在 UV 越界、`motion.w` 无效、身份/深度/法线不符时回到本帧空间滤波结果。`motion.z` 用于上一帧预期视深。第一版只在历史通过检查后混合，并将历史标量裁剪到当前邻域范围。
- 独立记录 AO valid、read index、对应的提交 ID 和本帧是否写入。只在 `endFrame()` 成功提交点切换索引。Acquisition 跳过保持索引，成功提交但缺少 AO 时域输出时打断连续性。四 MRT 回退继续使用空间 AO。
- 场景成功替换、相机跳变、材质编辑和 resize 复用已有失效边界。AO 参数变化使 AO 历史失效。使用 AO 自身的有效性和失效代数，TAA 开关只影响共享的 jitter 数据和几何输入条件。AO 与 TAA 分别拥有历史图像，重写前等待对该历史的片元读，写完后发布供后续片元读。

## 4. 收尾时记录的实际结果

- 在相同分辨率、机位、曝光和间接光设置下留 AO Off、SSAO、GTAO 的对照，记录采样档、半径、厚度和空间滤波状态。若追加时域，再单列历史开关。
- 原始、滤波和时域结果均可查看。重点看镜头移动时的细薄遮挡、墙角交界、屏幕边界和新显露区域。
- 开关 AO 检查间接漫反射的变化。关闭间接光时，用该配置确认直射和 Emissive 没有被 AO 乘暗。对比时固定 TAA 设置。
- 为实际执行的 AO 区间追加 GPU pass 编号和 CSV 列，关闭项沿用 `NotExecuted`。基线记录实际模式、分辨率、格式和采样参数。增加独立历史后再记录 AO reset generation。资源面板按真实图像计入 payload，VMA 数据单列。
- 确认 resize、对象编辑和场景重载后能恢复。完成空间 AO 对照后进入 [阶段 4 硬件光追](stage-4-ray-query.md)。Bloom 留给后期布光与显示调整。
