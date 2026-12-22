# Phase 2：从现代光栅到实时 RTX 与参考路径追踪

**当前任务为 [GTAO 空间滤波与间接漫反射合成](stage-a1-screen-space-ambient-occlusion.md)，随后进入
[阶段 4 硬件光追与 Ray Query](stage-4-ray-query.md)。** 用同一机位的 CSM 和光追阴影作为第一个 RTX 对照。

路线更新于 2026-12-22，已提交的渲染代码以 `49c65e8` 为基线，接续 [Phase 1](../todo-phase-1/overview.md)。保留阶段 0–7 的编号，阶段 5 扩展为
直接光、参考路径追踪和实时混合渲染三组。各指南中的历史起点与当时的手敲顺序供复盘，当前安排以本文为准。

## 1. 当前进度

| 模块 | 已有实现 | 下一项验证或开发 |
|---|---|---|
| [阶段 0 诊断](stage-0-rendering-baseline.md) | CPU/GPU 按提交 ID 配对，八个 GPU 计时区间，CSV 和配置导出 | 控制 GPU 频率与后台负载，按固定路线复测 |
| [阶段 0.5 设备能力](stage-0-5-vulkan-modernization.md) | 版本协商、Features2、Synchronization2、主帧 Dynamic Rendering | 独立查询和启用光追能力，保留光栅回退 |
| [阶段 1 方向光阴影](stage-1-cascaded-shadow-maps.md) | 单图、四级 CSM、PCF、过渡和层预览 | 固定近远物体、斜面、屏幕外投影及运动镜头 |
| [阶段 2 延迟光照](stage-2-deferred-tiled-lighting.md) | 四个颜色附件与 D32、全灯与 Compute Tiled、1024 点光容量、溢出回退 | 对比相同可见性定义下的亮度与耗时 |
| [阶段 3 时域渲染](stage-3-motion-history-taa.md) | 六附件变体、相机与刚体运动矢量、表面身份、抖动、TAA、历史诊断 | 拍摄物体运动、遮挡显露、相机跳切与历史重置 |
| [A-1 环境遮蔽](stage-a1-screen-space-ambient-occlusion.md) | 本地实验已有 SSAO probe 与 GTAO raw 预览，主线尚未包含 | 核对预览，建立独立目标、保边滤波、Lit 合成及开关对照 |
| [阶段 4 硬件光追](stage-4-ray-query.md) | 尚未接入 | 设备能力、网格地址、加速结构、方向光可见度 |

当前光照见 [lighting.glsl](../../assets/shaders/shared/lighting.glsl)。方向光使用阴影贴图，点光源按范围衰减，
尚未查询几何遮挡。漫反射环境光和粗糙镜面反射主要来自 IBL。优先解决花盆与地面的接触阴影、拱廊内的
间接光层次、帘布向墙面的颜色反弹，以及屏幕外物体的反射。场景与操作见 [场景预设](../scene-presets.md)。

## 2. 六个月开发计划

以 2026 年 12 月下旬为起点，目标在 2027 年 6 月形成可运行、可解释、可复测的渲染作品。
按每周约 15–20 小时估算。月份表示预算，进度以右栏能实际复现的结果为准。

| 时间 | 开发重点 | 交付与取舍 |
|---|---|---|
| 第 1 月 | A-1 用约一周完成空间 AO，随后阶段 4 接入 BDA、BLAS、TLAS 与 Ray Query | 在 `shadow-playground` 中对照 CSM 和方向光硬阴影，验证实例移动与回退 |
| 第 2 月 | 阶段 4 命中材质与阶段 5A 随机直接光 | Sponza 镂空材质正确投影，点光被墙面遮挡，矩形灯尺寸改变半影 |
| 第 3 月 | 阶段 5B 参考路径追踪 | 新建 Cornell Box，保存不同采样数下的线性 HDR，验证间接光、颜色反弹和收敛 |
| 第 4 月 | 阶段 5C 实时反射、一次间接漫反射和降噪 | 对照原始采样、重建结果与高采样参考，检查相机和物体运动 |
| 第 5 月 | 阶段 6 ReSTIR DI 或继续完善时域重建 | 若 GI 存在明显漏光、闪烁或拖影，先修复并记录成因，推迟多光源重采样 |
| 第 6 月 | GPU 分析、画质打磨与作品展示 | 三组场景、固定镜头演示视频、可复现的性能与质量对照 |

### 三条路径共用场景、材质、光源与线性 HDR 输出

- **光栅基线（已有）** 保留 Forward / Deferred、CSM、Tiled 和 TAA，作为回归对照及不支持光追时的运行路径。
- **参考路径追踪（计划）** 从相机射线开始逐帧累积，验证材质、采样、可见性与能量。先用高样本结果观察误差，再评估实时近似。
- **实时混合渲染（计划）** 由 G-buffer 提供首个表面，按需追踪阴影、反射与间接光。以运动中的稳定性和整帧预算决定质量档。

画质参考 [Omniverse RTX Real-Time 2.0](https://docs.omniverse.nvidia.com/materials-and-rendering/latest/rtx-renderer_rt.html)
和 [NVIDIA Vulkan glTF Renderer](https://github.com/nvpro-samples/vk_gltf_renderer)。本仓库聚焦 Vulkan 渲染，
不引入仿真或训练依赖。当前计划采用光栅首表面的混合方案，不宣称与参考产品的算法或画质等价。

### 优先级

| 优先级 | 内容 |
|---|---|
| P0 | 空间 GTAO 收尾、硬件光追、GPU 场景与材质、参考路径追踪、实时反射与间接光、降噪、测量 |
| P1 | ReSTIR DI 专题、按画面需要补 Bloom、按实测瓶颈补 CPU 剔除与实例化，评估 NRD 或 DLSS Ray Reconstruction |
| P2 | SSR、GPU 剔除、Indirect、Hi-Z、Render Graph，出现明确收益时单独安排 |
| P3 | ReSTIR GI / PT、Mesh Shader、虚拟几何，留作长期课题 |

Bloom、实例化和 SSR 均不阻塞阶段 4。下文阶段 0–3 的清单保留原始实施步骤，未勾选的专项验收仍需用运行结果补齐。

## 3. 阶段 0：建立可比较的渲染基线

**目的：每次增加算法后，都能说明画面改变了什么、时间花在哪里。**

实施细节与当前验收边界见 [Stage 0 手敲指南](stage-0-rendering-baseline.md)。A–F 实现已有，当前重点是 G 的证据收口。
当前 Post 统计包括 tone mapping、阴影预览和 ImGui，界面应标为 `Post + UI`。

### 开发任务

- [x] 给 Shadow、Scene、Post pass 增加 GPU timestamp，ImGui 显示各 pass 毫秒数。
- [x] 查询时间戳支持能力和 `timestampValidBits`，用 `timestampPeriod` 换算；不支持时显示 unavailable（真实不支持设备待专门验收）。
- [x] 每个飞行帧管理自己的 query 区间，等待对应 fence 后读取和复用，避免立即等查询结果导致停顿。
- [x] 区分帧间隔、CPU 提交耗时和 GPU pass 耗时；`1 / FPS` 不命名为 CPU 或 GPU 独立耗时。
- [x] 增加 draw call、triangle 的基础统计，记录分辨率、MSAA、阴影分辨率与当前渲染模式。
- [x] 当前路径分别显示对象数与 Scene/Shadow 实际 mesh draw、提交三角形；引入实例化/批处理后在 A-3 扩展实例与批次统计。
- [x] 记录主要 buffer/image 的分配开销；区分资源估算、分配器统计与设备内存预算，不混称实际驻留显存。
- [x] 接入 Exposure EV；保留 Reinhard，并增加明确命名的 ACES fitted 近似。
- [x] 实现线性 HDR → 曝光/tone mapping → 一次 sRGB 编码，UI 在显示端绘制（专项对照截图待归档）。
- [x] 增加 Depth、World Normal、Albedo、Metallic、Roughness、HDR luminance 调试显示（专项视觉验收待补）。
- [ ] 固定 Sponza、材质球和阴影实验场景的相机、灯光与窗口尺寸，保存对照条件。
- [ ] 随功能加入多光源、重复实例、运动物体场景；保留随机种子与相机路线，便于复现。
- [ ] 使用 RenderDoc 或可用的 GPU 分析工具记录一次关键帧，说明主要 pass 的输入、输出和瓶颈。
- [ ] 记录 Debug/Release、Validation、resize、最小化恢复、场景切换和退出结果。

### 完成标准

同一场景和设置下可以查看 Shadow / Scene / Post 的时间；调试图能区分几何、材质、光照与
显示问题。已有渲染链路无已知的资源生命周期或同步错误。

本组不要求建立大型自动化测试框架；没有执行的运行检查明确记录为“待验收”。
上面的勾选表示相应实现已有，不表示所有设备、显示视图和平台都已完成专项运行验收。

## 4. 阶段 0.5：Vulkan 能力管理与现代化

**目的：建立明确的版本、扩展和 feature 契约，并在新增大量 Pass 前更新同步与渲染附件的表达方式。**

原实施分组与验收清单见 [Stage 0.5 手敲指南](stage-0-5-vulkan-modernization.md)。
当前核心实现已有，本次 Linux 设备使用 Vulkan 1.3、Synchronization2 与主帧 Dynamic Rendering；
下列清单仍作为完整验收标准，未执行的设备/平台/窗口专项不自动勾选，不把安装 SDK 当作运行能力。

### 版本目标与范围

- **首选开发目标为 Vulkan 1.3**；最低支持版本在核查 Windows/Linux/macOS 目标设备后明确记录。
- SDK/头文件版本、Loader 支持版本、设备 API 版本与已启用 feature 分别记录；改 `apiVersion` 不会自动启用功能。
- 能力查询与启用管理属于必做；Synchronization2、Dynamic Rendering 纳入本项目主线，分组迁移。
- 若目标设备需要较低版本兼容，评估对应 KHR 扩展及全部依赖；只对实际实现并验证的组合声明支持。
- 必选能力缺失时提供明确原因；选做能力不可用时保留基础渲染。是否维护旧 RenderPass 路径由目标设备决定。
- Vulkan 1.4 及后续特性按具体用途评估，不为追版本号一次开启所有新 feature，也不预先承诺跨平台可用。

核心版本与扩展路径参考 [Khronos 版本说明](https://docs.vulkan.org/guide/latest/versions.html)；
新功能需要显式查询和启用，参见 [Features 启用说明](https://docs.vulkan.org/guide/latest/enabling_features.html)。

### 第一组：版本协商与能力记录

**目的：先统一设备初始化和依赖配置，保留现有渲染方式作为迁移基线。**

手敲顺序：

1. 核对 SDK/头文件和 Loader；通过可用的 `vkEnumerateInstanceVersion` 查询 Loader 上限，入口不存在时按 1.0 处理。
2. 明确应用请求的 Instance 版本，选卡时再查询物理设备版本、扩展、feature、queue 和所需格式/limit。
3. 建立能力记录，分开保存“设备支持”和“应用启用”；区分 Instance 版本、Device 版本及实际设备使用级别。
4. 用 `VkPhysicalDeviceFeatures2` 与适用的 `pNext` 链查询，另建只开启所需功能的设备创建链。
5. 选择核心或扩展路径，匹配扩展名、依赖、feature 结构和函数入口；避免重复挂入同一能力的核心/扩展结构。
6. 统一 Context、VMA、ImGui 的版本配置，保留现有 anisotropy 与平台 portability 需求。
7. 明确 Shader 编译目标和所需 GLSL/SPIR-V 能力，两套编译脚本使用与支持范围一致的 `--target-env`。

当前接入位置：

| 位置 | 要处理的内容 |
|---|---|
| [Application.cpp](../../src/app/Application.cpp)、[AppConfig.hpp](../../src/core/AppConfig.hpp) | 版本请求与必选/可选扩展策略，替换分散的硬编码 |
| [VulkanContext.hpp](../../src/vulkan/context/VulkanContext.hpp)、[VulkanContext.cpp](../../src/vulkan/context/VulkanContext.cpp) | Loader/设备协商、Features2、核心/扩展入口、能力记录与 VMA 配置 |
| [ImGuiBackend.cpp](../../src/ui/backend/ImGuiBackend.cpp) | 统一 API 版本；第三组迁移时再配置 Dynamic Rendering 模式与附件格式 |
| [compile-shaders.bat](../../scripts/compile-shaders.bat)、[compile-shaders.sh](../../scripts/compile-shaders.sh) | 明确编译目标；新增 shader 能力不能超出选定设备路径的支持范围 |

完成标准：

- [ ] 日志区分请求版本、Loader/设备支持版本、有效运行路径及启用功能，不把 SDK 版本当运行能力。
- [ ] 查询到但未使用的 feature 不会被全部照搬启用；不满足必选能力时报告具体缺项。
- [ ] VMA 使用与实际设备路径一致的配置，ImGui 不再独立硬编码 1.0。
- [ ] 原有场景在初始化改动后仍可运行；分别记录已验证的平台，未执行的平台保持待验收。

若将 `VkPhysicalDeviceFeatures2` 挂入设备创建链，`pEnabledFeatures` 应置空，基础功能放入该结构。
现有 Shader 不必为了版本升级使用更高阶的语言特性，已兼容的旧 SPIR-V 可以继续使用。

### 第二组：Synchronization2

**目的：让每次资源读写、layout 转换和提交等待的同步范围更清楚，方便后续 Compute 与光追扩展。**

手敲顺序：

1. 查询并启用 `synchronization2`，按第一组选择使用核心入口或 KHR 扩展入口。
2. 从一条明确的上传/采样依赖开始，引入 `VkDependencyInfo`、`VkImageMemoryBarrier2`/`VkBufferMemoryBarrier2` 和 `vkCmdPipelineBarrier2`。
3. 分批整理 Shadow → Scene、HDR → Post、上传 → 首次使用的 stage/access/layout；需要时迁移旧 RenderPass 的依赖表达。
4. 使用 `vkQueueSubmit2` 描述提交，核对 wait/signal 的 stage 范围，先保留现有每帧 fence 和 WSI binary semaphore。
5. 需要统一时间戳接口时迁移到 `vkCmdWriteTimestamp2`，保留阶段 0 的采集区间与读取规则。

完成标准：

- [ ] 每组改动都能说明生产者、消费者及所需同步范围，没有仅替换函数名而漏掉依赖。
- [ ] 上传、Shadow/HDR/Post、resize、场景切换与退出经过运行检查；开启可用的同步验证检查。
- [ ] GPU 时间统计仍有效；先比较迁移前后的正确性，不预设更换 API 本身会带来加速。

主要修改入口是 [UploadCommands.cpp](../../src/vulkan/upload/UploadCommands.cpp)、[Renderer.cpp](../../src/render/Renderer.cpp)
及具体 Pass。Synchronization2 不自动推导同步，也不要求同时实现 Timeline Semaphore 或异步队列。
迁移规则参考 [Khronos Synchronization2](https://docs.vulkan.org/guide/latest/extensions/VK_KHR_synchronization2.html)。

### 第三组：Dynamic Rendering

**目的：以明确的附件和 Pipeline 格式配置扩展后续 CSM/G-buffer，减少 RenderPass/Framebuffer 对象管理。**

手敲顺序：

1. 查询并启用 `dynamicRendering`；给 GraphicsPipeline 配置增加颜色/深度/模板附件格式，支持 `VkPipelineRenderingCreateInfo`。
2. 先迁移较简单的 Post/Present 链路，以 `VkRenderingInfo`、`VkRenderingAttachmentInfo` 及 Begin/EndRendering 指定附件。
3. 当前 tone mapping、阴影调试叠加和 ImGui 处于同一个 Present RenderPass；迁移时同步调整这些 Pipeline 与 ImGui 后端模式、格式和采样数。
4. 用显式 barrier 处理原来由 RenderPass initial/final layout 与依赖表达的职责，包括 swapchain acquire/present 边界。
5. 再迁移 HDR Scene 与 Shadow；保留 load/store、clear、MSAA/resolve、深度和采样数语义。
6. 更新资源重建和销毁流程，只移除已迁移 Pass 对应的 framebuffer/render pass；IBL 预计算路径可单独后续迁移。

完成标准：

- [ ] Post/Present、HDR Scene、Shadow 的主帧路径完成迁移，画面与阶段 0 基线一致。
- [ ] Pipeline 附件格式/数量、采样数和实际渲染附件匹配；ImGui、阴影调试和 MSAA resolve 正常。
- [ ] Resize、最小化恢复与资源释放有效；新增 CSM/Deferred 默认沿用本组附件与同步约定。
- [ ] 记录暂留的旧式 Pass 或兼容路径，迁移中没有提前销毁仍被使用的对象。

主要修改入口为 [GraphicsPipeline.cpp](../../src/render/pipeline/GraphicsPipeline.cpp)、[PostProcessing.cpp](../../src/render/post/PostProcessing.cpp)
以及 Renderer/EditorUI。Dynamic Rendering 仍需要显式同步和 layout 管理；参考
[Khronos 示例](https://docs.vulkan.org/samples/latest/samples/extensions/dynamic_rendering/README.html)。

### 后续特性的引入时机

| 能力 | 安排 | 实施边界与观察目标 |
|---|---|---|
| Timeline Semaphore（1.2 核心或对应 KHR 扩展） | 上传、多次提交或跨队列依赖复杂时选做 | 定义递增值与资源回收时机，从一个提交链路迁移；遵循 WSI 规则保留 acquire/present 所需 binary semaphore |
| Descriptor Indexing / Bindless（1.2 的相关能力或 EXT 路径） | A-3 大量材质提交或阶段 4 任意命中材质访问需要时 | 仅启用实际使用的索引/数组 feature，建立纹理索引、容量、槽位生命周期与回退；不是所有 indirect draw 的前提 |
| Draw Indirect Count（1.2 核心或对应 KHR 扩展） | A-3 GPU 压缩绘制列表需要时选做 | 固定命令数版本先可用，再比较 GPU 生成 count 的收益 |
| Buffer Device Address（1.2 核心或对应 KHR 扩展） | 阶段 4 所选加速结构路径必做 | 同时处理 feature、buffer usage、VMA/内存分配标志与地址生命周期 |
| Acceleration Structure / Ray Query 及依赖 | 阶段 4 必做 | 单独查询并启用扩展与 feature；API 版本达到 1.3 也不能假定支持光追 |
| Extended Dynamic State、1.4 及后续特性 | 解决具体问题时选做 | 例如减少特定状态组合产生的 Pipeline；以适用性、成本和目标设备支持决定 |

Timeline Semaphore 的提交组织参考 [官方示例](https://docs.vulkan.org/samples/latest/samples/extensions/timeline_semaphore/README.html)。
Render Graph 是本项目的架构选择，不是升级 Vulkan 必须同时实现的 API 特性。

## 5. 阶段 1：Cascaded Shadow Maps

**目的：解决单张方向光阴影图覆盖大场景时，近处细节不足的问题。**

详细数据契约、数学步骤、资源接入与验收见 [Stage 1 手敲指南](stage-1-cascaded-shadow-maps.md)。
Stage 0.5 主帧路径迁移与 CSM 核心接入已实现，支持 Single/CSM 切换；下列画质/运行标准仍需实际收口。
本次构建/CPU 测试与基础运行证据见 [Stage 2 准入评估](stage-2-deferred-tiled-lighting.md#1-是否需要做当前是否可以开始)。

### 手敲顺序

1. 增加 cascade 配置，第一版固定四级；确定相机视距与 shadow distance 的含义。
2. 在相机视空间计算分割距离，支持均匀/对数混合的 split 参数。
3. 求各级视锥角点，计算 light view/projection，并保留可能投影到接收区域的遮挡物范围。
4. 创建每帧的 depth texture array 及每级 image view，用阶段 0.5 的 Dynamic Rendering 逐级指定深度附件并录制；仅保留的旧式兼容路径使用 framebuffer。
5. 为各级写入不同矩阵，在主着色中按视空间深度选择 cascade 并执行 PCF。
6. 加入 cascade 着色预览和每级深度图预览。
7. 使用稳定投影尺寸和 texel snapping 减少抖动；增加每级 bias 与分界过渡。

### 完成标准

- [ ] 近景阴影精度优于同等单图覆盖范围的基线。
- [ ] 相机平移、旋转时没有明显跳动，分级边界无明显接缝。
- [ ] Alpha Mask 和双面材质保持现有阴影语义，建筑/植被不退化为实心轮廓。
- [ ] 可以切换单张阴影与 CSM，对比画面、GPU 时间和内存开销。

第一版不同时加入 layered rendering、几何 shader、GPU culling 或点光源 cubemap 阴影。

## 6. 阶段 2：Deferred Rendering 与多光源剔除

**目的：建立可复用的表面数据，再通过缩小每像素需要处理的光源集合，研究多光源场景的性能。**

详细数据契约、小步开发与验收见 [Stage 2 手敲指南](stage-2-deferred-tiled-lighting.md)。
Forward、Deferred 全灯和 Compute Tiled 均已接入。下列项目保留为实现复盘与专项验收清单。

### 手敲顺序

1. 增加 Forward / Deferred 模式开关，保留 Forward 作为参考路径。
2. 明确第一版 G-buffer 契约：深度、世界空间法线、Base Color、Metallic / Roughness / AO、Emissive。
3. 明确各附件格式、通道、颜色空间与使用阶段；第一版采用单采样，不直接沿用前向 MSAA。
4. Geometry pass 按阶段 0.5 的 Dynamic Rendering 配置多个 G-buffer 附件；写入法线贴图后的 shading normal，并明确几何法线是否另存。
5. Lighting pass 从深度和逆矩阵重建位置，计算方向光、点光源、CSM 与 IBL，输出 HDR。
6. 对背景/无几何像素作明确处理，保留天空盒与现有 Post / Present 链路。
7. 提供逐附件可视化，与 Forward 的材质和光照结果对照。
8. 建立可扩展的 GPU light buffer，明确位置、颜色、强度、衰减与影响范围；先支持点光源。
9. 保留逐像素遍历全部光源的基线，创建可重复的多光源场景，逐步增加光源数量与重叠程度。
10. 选择 Tiled 或 Clustered 一种剔除方案；学习版默认先实现 Compute Tiled，再按测量需要扩展。
11. 建立 tile/cluster 光源列表，处理计数、存储容量、同步与溢出，Lighting pass 只遍历关联光源。
12. 增加光源数量热图和剔除耗时统计，与朴素路径比较总成本；聚光灯在点光源路径稳定后补充。

### 完成标准

- [ ] 深度重建符合项目 Vulkan `[0,1]` 深度与 viewport / projection 约定。
- [ ] Forward / Deferred 的法线、材质和直接光照一致，差异能由附件精度或抗锯齿方式解释。
- [ ] Opaque 与 Alpha Mask 正常；透明 Blend 保留为后续 Forward pass，不强塞入普通 G-buffer。
- [ ] Resize 后图像/view、descriptor、渲染附件及 Pipeline 格式配置全部有效；显示各 pass 时间与 G-buffer 内存开销。
- [ ] 剔除开启/关闭时，同一光源范围与衰减定义下的光照一致，没有漏灯或边界突变。
- [ ] 光源列表溢出可见且有正确性回退，不越界写入，也不静默丢弃光源。
- [ ] 对不同光源数量和屏幕覆盖率记录剔除、光照及总 GPU 时间，解释性能转折点。
- [ ] 能说明 Tiled 的二维屏幕分块与 Clustered 增加深度分层的差异，完成一种即可收口。

Deferred 不保证所有场景更快。本阶段将一种光源剔除方案纳入必做范围，实际收益由数据说明。
多光源比较时固定阴影光源数量，第一版不要求为每盏灯生成阴影图。Clustered 可服务于 Deferred，
无需为它再写一套几何管线。第一版列表只承诺覆盖不透明/Mask 表面；后续透明路径需重新评估
依赖不透明深度的剔除范围。使用阶段 0.5 的能力框架确认 Compute 队列、格式和所需 feature，
扩展同步约定以覆盖 G-buffer 写入、剔除列表写入和 Lighting 读取，不等到光追阶段才处理。
不要同时实施 Visibility Buffer、Bindless 与 Render Graph 重构。

## 7. 阶段 3：时域数据与完整基础 TAA

**目的：完成可独立演示的时域抗锯齿，同时为低采样数降噪和 ReSTIR 建立可靠的跨帧对应关系。**

[Stage 3 实施指南](stage-3-motion-history-taa.md) 保留了原始设计。现有 [时域模块](../../src/render/temporal/) 在成功提交后推进历史，支持历史年龄、拒绝原因和重投影预览。

### 手敲顺序

1. 保存当前/上一帧 view-projection 与对象变换，引入稳定的对象/材质身份。
2. 定义 motion vector 的方向、单位和坐标空间，覆盖相机运动与对象运动。
3. 保存 history depth、normal、color 等必要图像，提供 motion/reprojection 调试视图。
4. 通过越界、深度、法线和身份检查拒绝失效历史，处理新暴露表面。
5. 先用最小 temporal accumulation 验证重投影，再加入投影 jitter，约定速度是否包含 jitter 差值。
6. 实现完整基础 TAA resolve：历史采样、邻域统计、history clamp/clip 与可调混合权重。
7. 明确线性 HDR 的历史存储与曝光约定；若引入 pre-exposure，历史重用时需补偿曝光变化。
8. 对比细线、远处纹理、镜面高光和移动轮廓，调整闪烁、清晰度与拖影之间的取舍。
9. 在 resize、相机跳转、场景切换、渲染模式变化时显式清空历史。

### 完成标准

- [ ] 静止场景可收敛，相机与对象运动时没有明显历史错位或长期拖影。
- [ ] 同分辨率下保留无 TAA 对照，录制静止与运动结果，说明改善与仍存在的模糊/闪烁。
- [ ] Jitter 开关、历史裁剪和历史权重可独立观察；新显露表面不会持续使用旧物体颜色。
- [ ] 可观察 history rejection、history age 和 motion vector。
- [ ] 区分上一张已渲染图像与“当前 frame slot 的旧内容”；历史索引不使用 swapchain imageIndex。
- [ ] 历史读写有明确同步，不能因为使用 ping-pong 数组就假设多帧并行下天然安全。

降噪和 ReSTIR 可复用重投影约定，各自管理历史内容与拒绝条件。最终 TAA 颜色不能替代光照信号或蓄水池历史。

## 8. 里程碑 A 的光栅补充专题

### A-1：屏幕空间环境遮蔽（当前任务）

**目的：表现墙角、柱脚和接触区域的间接光遮蔽，学习深度采样、重建与去噪。**

接入位置、分组顺序和资源契约见 [A-1 GTAO 阶段文档](stage-a1-screen-space-ambient-occlusion.md)。

前置输入：阶段 2 的深度/法线；时域版本使用阶段 3 的重投影基础。

手敲顺序：

1. 用简单 SSAO 验证位置重建、法线方向和采样半径；半径使用明确的视空间单位。
2. 以 GTAO 作为深入实现目标，明确所选论文/参考实现的近似与质量参数，无需实现所有 AO 变体。
3. 加入背景、屏幕边缘和深度不连续处理，提供原始 AO 调试图。
4. 实现深度/法线引导的边缘保持滤波；半分辨率版本需要相应的上采样处理。
5. 仅合成到间接漫反射，固定材质 AO 和曝光做开关对照，避免重复压暗。
6. 完成计时和边缘检查后进入阶段 4。如空间滤波后仍有明显运动噪声，再评估独立 AO 历史。

完成标准：

- [ ] AO 关闭时恢复原有间接光结果；直接光和 Emissive 不被统一乘黑。
- [ ] 原始与空间滤波结果可分别显示，柱脚、门框、薄物体和屏幕边缘没有明显跨边缘漏黑。
- [ ] 比较采样数、半径和分辨率的画质/耗时，记录细薄物体与屏幕外信息缺失等限制。
- [ ] 至少交付一个完整 GTAO 方案及其对照；SSAO 保留为学习基线，无需独立追求全部质量优化。

AO 不提供间接反弹光；镜面遮蔽如需加入，应使用独立、明确的近似，不能默认复用同一乘数。

### A-2：HDR 显示与 Bloom（画面需要时选做）

**目的：完成可控的显示链路，保证算法比较使用一致曝光，并改善高亮区域的呈现。**

前置输入：现有 HDR 链路与阶段 0 的曝光/ACES；沿用阶段 3 的 TAA 输出约定。

手敲顺序：

1. 复用阶段 0 的 Exposure EV、Reinhard、ACES fitted 开关，固定对照图的曝光与显示变换。
2. 明确初版顺序：线性 HDR 场景 → TAA resolve → Bloom → 曝光/tone mapping → 输出编码 → UI。
3. 在 tone mapping 前建立 Bloom 的高亮提取、逐级降采样/上采样与合成，约定阈值和强度单位。
4. 增加各级 Bloom 预览，检查 resize、奇数尺寸和接近最小窗口尺寸时的资源重建。
5. 自动曝光作为选做：亮度统计、目标曝光、时间适应；拍摄算法对照时锁定曝光。

完成标准：

- [ ] Bloom 可独立关闭；亮区有可控扩散，暗部不会因合成错误整体泛灰。
- [ ] UI 不参与 Bloom 和曝光；用于 TAA 的场景历史不被 Bloom/UI 污染。
- [ ] 颜色编码只执行一次；各级资源开销与 GPU 时间可观察。
- [ ] 明确 ACES fitted 是近似；不将其标为完整 ACES 色彩管理流程。

FXAA、景深和运动模糊保留选做。

### A-3：可见性、实例化与 GPU 绘制（按瓶颈选做）

**目的：减少无效几何工作与重复 CPU 提交，建立可解释的场景数据和绘制优化路径。**

基础手敲顺序：

1. 为 Mesh/实例维护包围盒或包围球，正确处理变换、非均匀缩放与更新。
2. 实现 CPU 视锥剔除，保留全量绘制开关，显示可见/被剔除实例与包围体。
3. 按兼容 Mesh、Material 和 Pipeline 分组；Mask、双面等状态必须正确区分。
4. 建立 GPU 每实例变换与对象身份数据，让同组实例通过 instanced draw 绘制。
5. 固定重复实例场景，比较逐对象、剔除、实例化三种配置的 CPU 提交成本与 GPU 时间。

基础完成标准：

- [ ] 与全量绘制相比没有误剔除；跨视锥边界、相机近裁剪面与对象移动时结果正确。
- [ ] 实例化后拾取、材质、法线和 motion vector 身份保持一致。
- [ ] 相机可见集合与 CSM 阴影投射物集合分别处理，屏幕外投射物仍能产生正确阴影。
- [ ] 统计实例、批次与 API 调用，解释批处理受材质/网格差异限制的原因。

进阶手敲顺序：

1. 把可见性判定移至 Compute，建立可见实例列表和 indirect draw 参数，保留 CPU 对照。
2. 按实际用法查询 indirect 相关 feature/limit；第一版可使用固定命令数量和零实例数，无需立即依赖 GPU draw count。
3. 明确 Compute 写入到间接参数读取、顶点阶段实例读取的同步，管理每帧缓冲和容量。
4. 增加 Hi-Z 深度金字塔及保守遮挡剔除，约定普通/reversed depth 对应的归约和比较方向。
5. 明确深度来源与时序；使用上一帧深度时处理相机跳转、物体运动和新显露表面的回退。

进阶完成标准：

- [ ] GPU 与 CPU 路径可对照；对象删除、容量变化和场景切换时不读取失效数据。
- [ ] Hi-Z 开关不会造成可见物体持续消失；显示遮挡判断与被剔除对象，记录保守性和代价。
- [ ] 分别报告剔除成本、剩余绘制成本和整帧收益，不用“剔除数量更多”代替性能结论。

原有逐对象 model push constant 需要演进为可索引的实例数据，不能直接靠一个 indirect 调用
覆盖所有材质绑定。先按兼容批次组织；Bindless、全场景几何合并与 Mesh Shader 按需要另行引入。
GPU 剔除、Indirect 和 Hi-Z 属于 A 进阶，不阻塞阶段 4。

### A-4：屏幕空间反射 SSR（后续对照）

**目的：研究可见表面之间的镜面反射，并为后续光追反射建立画质与成本对照。**

前置输入：深度、法线、粗糙度、线性 HDR 场景颜色；时域优化依赖阶段 3。

手敲顺序：

1. 从简单光滑表面开始，实现视空间反射方向、屏幕投影与基础 ray marching。
2. 处理厚度、背面、自交和屏幕边界，显示命中位置、步数与失败原因。
3. 可在基础追踪正确后引入层级深度加速；与遮挡剔除共享设施时重新核对所需 min/max 语义。
4. 明确粗糙度的处理与首版支持范围；未可靠命中的区域回退到现有 specular IBL。
5. 以置信度组合 SSR 与 IBL，避免对同一镜面贡献重复叠加；使用独立时域历史处理闪烁。

完成标准：

- [ ] 相机移动、反射物离开屏幕和新显露区域有可解释的回退，不持续显示旧反射。
- [ ] 反射读取和合成使用明确的源/目标资源，不在同一图像上无保护地边采样边覆盖。
- [ ] 能对照 IBL-only、基础 SSR 与优化 SSR，记录步数、命中率、GPU 耗时和已知限制。

先支持可控的反射材质与场景；粗糙随机反射、反射探针和专用降噪可继续深化，不必一次做完。

### A-5：其他展示专题（选做）

根据兴趣和目标岗位选择，已有 A 进阶专题尚未收口时不同时展开全部方向。

| 专题与目的 | 最小实施顺序 | 完成标准 |
|---|---|---|
| 体积雾：展示散射与空间氛围 | 有限范围单次散射 → 阴影采样 → 低分辨率积分 → 时域稳定 | 密度/相函数/步数可控，运动时无长期拖影，记录成本 |
| PCSS：研究接触硬化软阴影 | blocker search → penumbra 估计 → 可变范围滤波 | 与 PCF 对照不同光源尺寸和遮挡距离，说明漏光与性能限制 |
| 透明渲染：补齐材质表达 | Forward Blend → 排序和深度约定 → 可选 Weighted Blended OIT | 多层透明可演示，说明近似误差及与多光源/TAA 的接口 |

## 9. 阶段 4：硬件光追基础与 Ray Query

按 [阶段 4 实施指南](stage-4-ray-query.md) 推进。首月先用独立 Compute pass 生成不透明几何的方向光可见度，
再在 Deferred Lighting 中替换 CSM 的可见度因子。第二个月扩展到任意命中材质与局部光。

### 手敲顺序

1. 复用阶段 0.5 的 capability 查询与功能开关，补齐 RT 依赖，记录支持但未启用/不可用的原因。
2. 接入 buffer device address、加速结构相关 buffer usage、内存分配与 VMA 配置；若保留较低版本路径，核对其扩展依赖。
3. 根据实际支持启用 `VK_KHR_acceleration_structure`、`VK_KHR_ray_query` 及其依赖，匹配函数入口与 Ray Query shader 编译目标。
4. 为唯一 Mesh 创建 BLAS，为场景对象实例创建 TLAS；复用现有 Mesh / SceneObject 的划分。
5. 区分静态构建、实例变换更新和几何变更重建；管理 scratch 对齐、构建同步与延迟释放。
6. 先对 Opaque 简单场景实现方向光硬阴影，验证基本遮挡关系。
7. 建立 instance / primitive → GPU geometry / material 的查找关系，支持命中处的 UV、法线和纹理读取。
8. 使用上述查找实现 Alpha Mask 命中候选过滤和双面语义，再对照复杂材质场景。
9. 对单盏点光源使用有限长度的遮挡射线。验证墙后灯光、灯后的遮挡物和移动物体，再扩展到多灯。

### 完成标准

- [ ] 光追阴影与已知简单几何遮挡关系一致，可与 CSM 切换比较。
- [ ] 共享 Mesh 复用 BLAS；对象移动、删除和场景替换后 TLAS 与资源生命周期正确。
- [ ] Sponza 的镂空材质不会在光追中重新变成实心遮挡。
- [ ] 不支持 RT 的设备仍能启动光栅路径，并说明不可用原因。

先使用 Ray Query，不要求立即实现 `VK_KHR_ray_tracing_pipeline` 与 Shader Binding Table。
若之后的路径追踪需要独立 ray generation / hit / miss shader，再单独增加这条路径。
Ray Query 与完整 RT pipeline 都需要加速结构，但两者不是必须同时实现。

普通前向绘制逐对象绑定的 Material descriptor，不能自动解决任意光线命中处的材质访问。
可以先用受控的小材质集合实现，再在明确需求下引入 GPU material table / descriptor indexing。
GPU 场景数据还需约定 index type、vertex stride、属性偏移和地址生命周期；通过命中重心坐标
插值 UV0/1、normal、tangent。Mask 几何不能统一标记为 Opaque，应在候选命中时按正确 UV
读取 alpha、判断 cutoff，再决定是否确认交点。

## 10. 阶段 5：直接光、参考路径追踪与实时重建

### 5A 随机直接光照与软阴影

先保留当前点光源衰减的旧预设。新增物理光源时明确场景长度、光强、距离衰减和截止范围，
让光栅、光追和参考路径使用同一套参数。用一盏矩形灯检查半影，再增加发光面数量。

1. 明确辐射度、BRDF、几何项、采样 PDF 与可见性在估计器中的职责。
2. 增加可控的面光源测试场景；再将发光三角形建立为可采样的 light buffer。
3. 实现一致的随机数序列和均匀采样基线，再加入按面积/功率等分布的重要性采样。
4. 正确处理选择光源与采样光源表面的概率，以及面积 PDF / 立体角 PDF 的转换。
5. 使用 Ray Query 计算样本可见性，保留未降噪 HDR 输出。
6. 增加静态相机高样本/长时间累积参考图，与低样本结果对比。

#### 5A 验收

- [ ] 增加样本数后结果向同一均值收敛，改变采样分布不会无故改变整体亮度。
- [ ] 可以分开观察直接光、可见性和噪声，统计每像素候选数、光线数和 GPU 时间。
- [ ] 比较时使用相同的曝光与 tone mapper；数值误差尽量在线性 HDR 中计算。
- [ ] 高样本参考与低样本路径使用相同的材质、光源与可见性定义。

本阶段先处理直接光。阶段 2 的光源列表用于缩小确定性光照的遍历范围，此处需另外建立随机
采样与 PDF 的契约；演示 ReSTIR 时使用多个实际有贡献的候选光源，避免只用一盏方向光评估。
发光材质显示为亮色，也不等于它已经进入光源采样或照亮其他表面。

### 5B 多反弹参考路径追踪

从便于核对的简单场景开始。新建 Cornell Box，使用漫反射墙面、两只盒子与一块矩形发光面，固定真实尺寸、相机与曝光。
先用相机射线直接读取几何与材质，避免把 G-buffer、IBL 近似和屏幕空间 AO 带入参考解。

1. 首次命中输出深度、法线、UV 和材质，与光栅路径核对。添加 Lambert 漫反射与余弦加权半球采样。
2. 从一次间接反弹扩展到多反弹。每次按 BSDF、余弦与采样 PDF 更新吞吐量，记录最大深度与俄罗斯轮盘补偿。
3. 复用 5A 光源采样做下一事件估计（NEE）。用多重重要性采样（MIS）组合光源与 BSDF 采样，避免重复计入发光面。
4. 加入 GGX 粗糙镜面与 HDR 环境重要性采样。再按棚拍需求研究玻璃、清漆和各向异性，优先验证材质能量。
5. 静态相机在线性 HDR 中累积。相机、几何、光源或材质变化时重置，单独调整显示曝光时保留线性结果。

- [ ] 保存 1、16、64、256 SPP 的原始图。必要时继续提高采样数，检查两个独立随机种子间的均值与误差变化。
- [ ] 在相同光传输定义下比较 BSDF 单采样与 MIS。不同采样策略应收敛到相容的亮度，记录方差和 GPU 时间。
- [ ] 对照仅直接光和多反弹结果，检查红绿墙颜色反弹、暗角与漏光。高采样只能降低随机误差，另用简单几何验证系统偏差。

### 5C 实时反射、漫反射间接光与降噪

以 Deferred G-buffer 为首个表面，先逐项打通原始信号，再决定哪些部分需要重建。

1. 从光滑镜面过渡到 GGX 粗糙反射。让被反射对象移出屏幕，检查命中、命中距离与未命中的环境光。
2. 实现一次漫反射间接光，观察 Sponza 拱廊和墙面颜色反弹。明确哪些像素由 RT 或 IBL 负责，避免重复加光或对已追踪的间接光再乘 GTAO。
3. 分离漫反射和镜面信号，先用运动矢量、线性深度、法线和表面身份验证历史，再用亮度矩估计方差并做 à-trous 保边滤波。
4. 按成功提交推进独立历史。区分反射与主表面运动，检查高光、快速移灯和新显露区域。分别保留原始、时域、空间与最终合成视图。
5. 自研结果稳定后，可选用 [NRD](https://github.com/NVIDIA-RTX/NRD) 做对照。接入前核对速度方向、尺度、深度符号、粗糙度和命中距离。
   [当前 motion.z](../../assets/shaders/shared/gbuffer_fragment.glsl) 存上一帧预期视深，接入需要深度差的接口时必须显式转换。

- [ ] 对齐 5B 的光源、材质和反弹范围，比较同机位的原始低采样、降噪与高采样输出。另列因反弹截断产生的误差。
- [ ] 固定相机横移、物体出入画面、遮挡显露和光源变化的路线，检查闪烁、残影与材质细节损失。
- [ ] 分项记录追踪、重建与整帧 GPU 成本，保留关闭重建的对照。若稳定性仍不足，优先用第 5 月修复。

## 11. 阶段 6：ReSTIR DI

**第 5 月选做。** 在大量光源下，用蓄水池选择与时空复用减少可见性查询。5A 的直接光估计器用于相同预算的比较，
5B 只开直接光的高采样输出用于计算误差。完整多反弹结果包含额外能量，不能作为 DI 的直接参照。

[packPointLights](../../src/render/frame/SceneUniforms.cpp) 跳过已关闭的灯，数组下标会变化。为样本保留稳定光源身份，
建立跨帧映射，或在光源集合变化时明确使历史失效。将关闭中间一盏灯、删除和重新生成灯列入验收。

### 手敲顺序

1. 确定采用的论文/参考实现与估计器版本，固定数据和 PDF 约定。
2. 定义 reservoir：选中样本、权重和、候选计数、最终归一化所需信息。
3. 实现初始候选生成与 weighted reservoir sampling，先关闭所有复用。
4. 在正确目标函数、提议分布和归一化下完成最终着色，对比阶段 5A 基线。
5. 接入 temporal reuse，处理重投影、光源身份变化、历史年龄与失效条件。
6. 接入 spatial reuse，检查邻域表面相容性，并在接收表面重新评估样本贡献。
7. 明确 visibility 查询与复用策略，记录采用的偏差/无偏条件，不把简单平均当 reservoir 合并。
8. 加入 reservoir age、样本来源、权重、拒绝原因等调试视图。
9. 分别评估原始估计和重建/降噪后的显示效果。

### 完成标准

- [ ] 初始采样、时域复用、空间复用可独立开关并测量。
- [ ] 与相同预算的随机基线比较噪声和耗时，与高样本参考比较亮度和误差。
- [ ] 移动相机、物体与光源，以及显露/遮挡变化时，不出现长期错误历史。
- [ ] 明确低采样噪声、估计器偏差与降噪伪影的区别，不只以“看起来更平滑”判断正确。

ReSTIR DI 不是整套光追管线，也不自动提供间接光或完整降噪。RTXDI 可作为参考，但手敲学习时
应先解释各步骤的输入输出，再决定采用自写教学实现还是集成库。

## 12. 阶段 7：ReSTIR GI 与路径复用（长期研究）

阶段 5B 和 5C 已安排多反弹参考与低采样重建。阶段 7 留给路径复用，独立于本轮六个月交付。

- [ ] 研究 ReSTIR GI 的次级样本表示、复用条件、重连权重与可见性。
- [ ] 单独评估 ReSTIR PT 的路径映射、权重与失效边界，保留无复用的参考路径。
- [ ] 在相同时间预算下比较误差，在相近误差下比较时间，并记录偏差和运动伪影。

## 13. 架构和平台约定

- **保留可切换的算法路径**：Forward、Deferred、CSM、Ray Query 共享场景与材质契约，避免各自维护资产副本。
- **保持 HDR 输出边界**：光照算法输出线性 HDR，曝光与显示转换集中在后处理端。
- **明确每帧资源与历史资源**：两者的索引、复用时机和销毁条件分别记录。
- **Compute 按需引入**：需要时增加 compute pipeline 和 dispatch 管理；同步明确到 pass 读写，不先引入异步队列。
- **GPU 数据契约明确**：light、instance、material 的布局、索引、容量与失效规则写清楚；光栅批处理和光追命中共享一致语义。
- **能力查询贯穿开发**：阶段 0.5 建立统一框架，Compute、Indirect、descriptor indexing 与 RT 按使用时机扩展，区分必选能力与可降级的选做能力。
- **同步与渲染对象分别迁移**：Synchronization2 不自动建立依赖，Dynamic Rendering 不自动转换 layout；逐 Pass 迁移并保留实际验证过的兼容范围。
- **Render Graph 由需求推动**：出现大量重复的资源依赖和 barrier 管理后，再从显式 pass 表演进。
- **跨平台按能力启用**：Windows / Linux / macOS 保留光栅基线；RT 是否可用取决于实际 GPU、驱动和 Vulkan 实现。
- **不假设 MoltenVK 能力恒定**：查询运行时扩展和 feature；在真正验证前，不承诺某个系统一定支持或一定不支持 RT。
- **场景数据语义一致**：坐标系、实例矩阵、材质色彩空间、Alpha Mask、双面与法线规则在光栅和光追中保持一致。

## 14. 作品集与性能证据

### 第 6 月演示与性能目标

| 场景 | 演示镜头 | 想回答的问题 |
|---|---|---|
| Sponza 日景与局部光 | 中庭向拱廊横移，经过花盆和帘布 | 软阴影是否贴地，离屏反射是否连续，间接光是否改善暗部层次 |
| 产品摄影棚（待建） | 让 `antique-camera` 落在实体地面，使用弧形背景、矩形主光、补光与轮廓光 | 木纹、金属、镜头能否被区分，改变灯尺寸时半影和高光如何变化 |
| Many Lights | 固定种子和范围，增加灯数并移动遮挡物 | 剔除、随机采样和重建各花多少时间，运动时误差如何变化 |

以 RTX 4080 SUPER 为开发设备。实时混合模式争取 1080p 整帧 GPU 时间 16.67 ms 以内，
高质量模式争取 1440p 33.33 ms 以内。两项均为**目标**。注明内部与输出分辨率、每像素射线数及是否使用超分。
参考路径以收敛和误差为主。用 2–3 分钟视频展示开关对照、运动画面和一次性能分析。

### 测量方法与已有样本

2026-12-22 在 `49c65e8` 加本地 AO 预览的工作区用 Lit 模式试采集，未显示 AO 调试图。
Linux Release 使用 RTX 4080 SUPER、驱动 580.178.04、Xvfb、1920×1080、
Deferred 1x 与 TAA，关闭 Validation 和方向光阴影。每个配置预热 120 次提交，采集 300 个同 ID 配对样本，
第二轮交换测试顺序。下表记录 `frame_gpu_ms` 均值，包含帧内屏障和 UI，不含 CPU 等待与 Present。

| 场景 | 第一轮全灯 / Tiled（ms） | 第二轮全灯 / Tiled（ms） |
|---|---:|---:|
| `sponza-local-lights`，36 灯 | 1.015 / 0.783 | 5.115 / 2.983 |
| `many-lights`，256 灯 | 1.226 / 0.588 | 3.837 / 2.369 |

八次采集均无丢样。两轮中 Tiled 的整帧均值都较低，但频率与负载未锁定，轮次间波动显著。
第一轮 Many Lights 的 P95 从 1.514 ms 增至 2.006 ms。现有数据用于检查采集流程和确定复测重点，
不据此承诺加速比、桌面帧率或光追预算。根目录旧 CSV 属于先前的阴影实验。

正式测量在固定环境下交替重复各组，记录频率、后台负载和 Present 模式，报告均值、P50 和 P95。
按 [场景说明](../scene-presets.md) 固定机位，用 Nsight Graphics 或 RenderDoc 检查瓶颈。
有阴影与无阴影的渲染需要分组，避免用未计算可见性的全灯路径作为有阴影算法的画质参考。

每个重点算法随实现逐步补齐以下记录，不要求在功能开发前搭建大型自动化框架：

- [ ] 开启/关闭或基线/优化的对照截图；涉及稳定性的功能保留固定路线运动视频。
- [ ] 至少一个中间结果视图，例如 cascade、光源密度、AO、motion vector、剔除或 reservoir。
- [ ] 固定 GPU/驱动、构建模式、分辨率、场景、相机、质量参数及光源配置的耗时表。
- [ ] 测量先预热，再记录固定区间的平均值和波动；注明 Validation、VSync/帧率上限与采集方式。
- [ ] 同时报告新增 pass 成本、受益 pass 成本、总 GPU 时间，以及必要的 CPU/内存数据。
- [ ] 一份短技术说明：问题、算法输入输出、取舍、遇到的伪影、修复方法与已知限制。

性能记录可使用以下模板；实际运行前保持“待测”，不填入预期收益：

| 固定场景与配置 | 算法路径 | CPU 提交 ms | 关键 Pass GPU ms | 总 GPU ms | 资源分配开销 | 状态 |
|---|---|---|---|---|---|---|
| 待填写 | 基线 | 待测 | 待测 | 待测 | 待测 | 待验收 |
| 与基线相同 | 优化 | 待测 | 待测 | 待测 | 待测 | 待验收 |

简历中的“实现”“优化”“支持某平台”对应已完成且验证过的范围。参考或集成第三方代码时记录
来源与自己的工作；算法数量、效果截图和性能数据各自说明不同能力，不互相替代。

## 15. 每组手敲任务的组织方式

每次只完成一个可解释的小目标，并记录：

1. **目的**：解决哪个现有问题，或为哪一步准备输入。
2. **修改位置**：涉及的文件、结构和调用顺序。
3. **资源契约**：格式、usage、descriptor binding、layout、所有者与索引方式。
4. **观察方法**：应出现的图像/计数/调试视图，以及算法关闭后的参考结果。
5. **完成标准**：构建、运行、同步、画面与性能的实际结果；未执行的检查标记待验收。

一次完整算法切换可能涉及多组手敲，但中间准备态不能被标成完整功能已验收。
优先为数学/索引边界加入有意义的小测试，不要求为了改一个 UI 按钮建立测试框架。

## 16. 下一次实际手敲任务

1. 先核对 [BaselineCaptureTests.cpp](../../tests/BaselineCaptureTests.cpp) 的旧夹具。按配置区分已执行与未执行区间，
   更新 CSV 列名、空值和 CPU 列偏移的断言。仅检出主线时，先按 [A-1 指南](stage-a1-screen-space-ambient-occlusion.md) 补齐预览。
2. 将 GTAO 预览写入每帧槽的独立目标，
   加入深度与法线引导滤波，仅调制间接漫反射。先在 `shadow-playground` 检查直射不变，再在 `sponza` 对照开关。
3. 验证开关、窗口重建和场景切换，记录原始与滤波图、资源开销和计时。额外 AO 时域、Bloom、SSR 留作选做。
4. 进入 [阶段 4](stage-4-ray-query.md)，先接通可选能力和编译目标，再构建两种共享网格的 BLAS 与 14 个实例的 TLAS。
   第一次只观察黑白可见度，确认遮挡关系后接入方向光。

## 17. 参考资料

- GTAO 的遮蔽模型与滤波思路：[Activision 技术报告](https://research.activision.com/publications/2020-03/practical-real-time-strategies-for-accurate-indirect-occlusion)。
- TAA 与重投影的实践参考：[Playdead INSIDE 技术分享](https://blog.playdead.com/articles/inside_presentations/inside_publications.html)。
- 层级深度、SSR 与时空降噪的工程参考：[AMD FidelityFX SSSR](https://gpuopen.com/manuals/fidelityfx_sdk/techniques/stochastic-screen-space-reflections/)。
- Vulkan RT 的扩展、加速结构与同步要求：[Khronos Ray Tracing Guide](https://docs.vulkan.org/guide/latest/extensions/ray_tracing.html)。
- BLAS/TLAS 与实例更新的实现参考：[Khronos Ray Tracing Extended Sample](https://docs.vulkan.org/samples/latest/samples/extensions/ray_tracing_extended/README.html)。
- ReSTIR DI 的候选、时域与空间重采样基础：[Bitterli 等，2020](https://research.nvidia.com/publication/2020-07_spatiotemporal-reservoir-resampling-real-time-ray-tracing-dynamic-direct)。
- 路径追踪与蒙特卡洛积分：[Physically Based Rendering 第四版](https://pbr-book.org/4ed/contents)。
- 重采样与工程集成：[NVIDIA RTXDI](https://github.com/NVIDIA-RTX/RTXDI)。

参考代码用于核对算法契约，不替代本项目的资源生命周期、材质数据和跨平台能力检查。
