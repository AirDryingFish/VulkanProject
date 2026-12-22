# 阶段 4 · 第 1 月｜用 Vulkan Ray Query 做方向光硬阴影

**本文是开发计划，当前源码尚未接入硬件光追。** 第 1 周按[总纲](overview.md)收尾 AO，随后按下列四步接入光追。首月只在 Deferred 路径对不透明几何做方向光可见性查询。沿用现有 G-buffer、PBR 和 HDR 输出，用独立 Compute pass 生成可见度图，方便单独预览和计时。暂缓完整 RT pipeline 和 Shader Binding Table。

首个对照场景选 [Shadow Playground](../../src/app/scene/ScenePresets.cpp)。用 `./build/linux-debug/vulkan --scene shadow-playground` 启动，在 [Display](../../src/ui/panels/DisplayPanel.cpp) 切到 Deferred。固定相机、分辨率、太阳方向和曝光，先关 TAA、jitter 和 PCF，留存无阴影与四级 CSM 两张对照图。这个预设默认关闭环境光和 IBL，适合检查单一方向光。

## 步骤一　按需启用光追能力

1. 在 [VulkanContext.hpp](../../src/vulkan/context/VulkanContext.hpp) 和 [VulkanDevice.cpp](../../src/vulkan/context/VulkanDevice.cpp) 扩展 `inspectDevice`、`createLogicalDevice`、`loadDeviceFunctions`。首版沿用项目 Deferred 的 Vulkan 1.3、Synchronization2 和 Dynamic Rendering 路径，确认所选图形队列支持 Compute。将 `VK_KHR_deferred_host_operations`、`VK_KHR_acceleration_structure`、`VK_KHR_ray_query` 作为一组可选扩展，分别查询并启用 `bufferDeviceAddress`、`accelerationStructure`、`rayQuery`，再加载所需入口。保留 [AppConfig.hpp](../../src/core/AppConfig.hpp) 的光栅必需扩展列表。依赖见 [Khronos 加速结构](https://docs.vulkan.org/refpages/latest/refpages/source/VK_KHR_acceleration_structure.html)与 [Ray Query](https://docs.vulkan.org/refpages/latest/refpages/source/VK_KHR_ray_query.html)。
2. 在 [createAllocator](../../src/vulkan/resources/VulkanResourceFactory.cpp) 按实际启用状态设置 [`VMA_ALLOCATOR_CREATE_BUFFER_DEVICE_ADDRESS_BIT`](https://gpuopen-librariesandsdks.github.io/VulkanMemoryAllocator/html/enabling_buffer_device_address.html)。同步调整 [Linux/macOS](../../scripts/compile-shaders.sh) 和 [Windows](../../scripts/compile-shaders.bat) 脚本，仅将新的 Ray Query 入口编译为 `--target-env=vulkan1.3`，启用 `GL_EXT_ray_query`。原有入口保留 Vulkan 1.0 编译目标。只修改 shader 时注意同步构建目录的 `.spv`，[CMake](../../CMakeLists.txt) 在链接后才复制资产。

**验证**　启动日志能区分支持、已启用和不可用原因。强制关闭可选能力再启动，确认不会加载 RT shader 或创建 RT 布局，Forward、原有 Deferred 和 CSM 仍按各自能力工作。

## 步骤二　按网格构建 BLAS，按对象构建 TLAS

- **构建网格 BLAS** 时，在 [uploadMesh](../../src/render/resources/MeshUpload.cpp) 为启用 RT 的顶点和索引缓冲追加设备地址与加速结构构建输入用途。按 [Vertex](../../src/scene/Vertex.hpp) 的位置偏移、实际步长和 32 位索引描述三角形。沿用 [Model.cpp](../../src/app/scene/Model.cpp) 的网格缓存，每个唯一 Mesh 只建一个底层加速结构（BLAS）。构建前查尺寸、格式支持和 scratch 地址对齐要求。加速结构句柄和存储缓冲的 RAII 封装放在 [vulkan/resources](../../src/vulkan/resources)，场景构建与复用放在 [render/resources](../../src/render/resources)。
- **生成实例** 时，注意 [RenderObjectView](../../src/render/RenderTypes.hpp) 只借用绘制句柄。让 [buildRenderObjects](../../src/render/frame/SceneFrameBuilder.cpp) 同时提供关联 BLAS 的信息，复用同一份模型矩阵。将 GLM 的 `model[col][row]` 写入 [行主序 3×4 矩阵](https://docs.vulkan.org/refpages/latest/refpages/source/VkTransformMatrixKHR.html)。顶层加速结构（TLAS）包含屏幕外的投影物体。[实例的 24 位自定义索引](https://docs.vulkan.org/refpages/latest/refpages/source/VkAccelerationStructureInstanceKHR.html) 指向紧凑实例表，保留独立的 64 位对象身份。
- **提交构建命令** 时，沿用 [FrameSubmission.cpp](../../src/render/frame/FrameSubmission.cpp) 的帧槽 fence，每槽持有 TLAS、实例缓冲与可写临时资源。先在实例变化时重建该槽 TLAS，静态 BLAS 共享。分开录制有依赖的构建命令，明确上传写入 → 构建输入读取、BLAS 写入 → TLAS 构建读取、TLAS 写入 → Compute 查询读取。删除对象后，等引用旧 BLAS 的提交全部完成再释放。详见 [Khronos 构建与同步约束](https://docs.vulkan.org/refpages/latest/refpages/source/vkCmdBuildAccelerationStructuresKHR.html)。

**验证**　预设的 13 个立方体和 1 个球应只需 **2 个 BLAS，每个已构建的帧槽有 1 个含 14 个实例的 TLAS**。移动斜坡或删除一个箱子后，两槽轮换时实例变换和数量都应正确，其他立方体仍复用原 BLAS。

## 步骤三　生成可见度图并接入光照

在 [recordFrame](../../src/render/frame/FrameSubmission.cpp) 的 G-buffer 和可选 Tiled 剔除之后、Deferred Lighting 之前录制查询。实现分别放在 [render/shadow](../../src/render/shadow) 和 [shaders/shadow](../../assets/shaders/shadow)。新增 C++ 源文件加入 CMake。

1. 复用 [Deferred 描述符](../../src/render/deferred/DeferredLighting.cpp) 中可供 Compute 读取的法线、深度和逆矩阵。为 RT 变体增加 TLAS、每槽可见度图的存储与采样绑定，检查布局和描述符数量限制、工作组上限及图像格式对 `STORAGE | SAMPLED` 的组合支持。原布局保留给光栅路径。[G-buffer 屏障](../../src/render/deferred/DeferredRendering.cpp) 目前只根据 `tiledLightingAvailable()` 加入 Compute 采样阶段，要覆盖 RT 独立可用的情况。
2. 沿用 [Deferred Lighting 的世界坐标重建](../../assets/shaders/deferred/deferred_lighting.frag)，用本帧逆投影视图矩阵匹配 jitter。背景写 1。有效受光表面沿 `-frame.directionalDirectionEnabled.xyz` 发射一条射线，遇首个有效遮挡写 0，否则写 1。用斜坡和球底调试射线起点偏移与最小距离，避免自交和接触阴影脱离。
3. 在 Compute 存储写与片元采样读之间设置屏障和布局转换。先看黑白可见度，确认正确后只替换 [evaluateSurfaceLighting](../../assets/shaders/shared/lighting.glsl) 中的方向光可见度因子，避免与 CSM 重复相乘。通过 [阴影面板](../../src/ui/panels/ShadowPanel.cpp) 切换，模式变化时使 TAA 历史失效。遇到未支持的 Mask、设备能力或图像限制时，回退到原光栅阴影设置并显示原因。

**验证**　移出画面的箱子仍能在可见地面投影。删除后阴影消失，重新加载场景及 resize 后恢复。分别打开全灯、Tiled 和 TAA，检查几何边缘与阴影对齐。CSM 的覆盖距离和采样误差会影响对照，遮挡关系以场景几何为准。

## 步骤四　留下可复现的画质与成本对照

- 用 Debug 和 Validation 检查首帧、连续切换、对象增删、场景替换、窗口重建和退出。留存同机位的无阴影、CSM、RT、原始可见度图，以及移动遮挡物的短录像。
- [ShadowMapping.cpp](../../src/render/shadow/ShadowMapping.cpp) 当前关闭阴影仍清四层深度。RT 模式要停掉 CSM 绘制，若暂留清屏则单列开销。若跳过整个 pass，同步检查旧阴影贴图的布局、预览与 [expectedGpuPassMask](../../src/diagnostics/FrameTiming.hpp)，避免把未执行项记为零耗时。
- 用 Release 固定设置，按 [BaselineCapture](../../src/diagnostics/BaselineCapture.hpp) 预热 120 次提交、采集 300 个有效样本。首建 BLAS、动态 TLAS 构建与稳态查询分开报，记录实际模式、GPU、分辨率及整帧 GPU 时间的中位数和 P95。整帧区间已包含帧内 pass，不能再与分项相加。

## 第 2 月　完成阶段 4 的复杂场景支持

为 **GPU Scene** 建立实例、几何、材质到纹理的查找表。让 Mask 几何返回候选交点，按重心坐标插值 UV0/UV1 和顶点 alpha。沿用 [光栅阴影的裁剪规则](../../assets/shaders/shadow/shadow.frag)，将纹理、材质因子、顶点的 alpha 相乘后与 cutoff 比较，结合双面设置决定是否确认交点。在 `sponza` 检查布幔镂空和背面投影。

先用一盏**点光源**验证有限射线，将查询终点限制在光源之前，确保灯后的物体不会遮住光源。再到 `sponza-local-lights` 与 `many-lights` 对照全灯和 Tiled。[packPointLights](../../src/render/frame/SceneUniforms.cpp) 会跳过禁用的灯并压紧数组，后续跨帧复用样本前需要稳定灯光身份或明确的失效规则。

返回 [Phase 2 总纲与六个月路线](overview.md)。
