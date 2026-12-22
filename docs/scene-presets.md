# 场景资源与初始化预设

[预设表](../src/scene/ScenePresets.hpp) 注册了 12 个场景。默认启动 `shadow-playground`。
使用 `--list-scenes` 可查看全部 ID 和名称，实际加载还取决于本地资产是否完整。

## 使用方式

构建后，在 **Scene Editor → Scene → Scene Presets** 选择预设，点击
**Load / Reset Scene**。确认后，应用在下一帧开始前替换对象，设置相机和灯光，
恢复基础材质参数并清除选择。当前编辑不会保存。渲染路径、阴影模式和 TAA 等设置会保留。

也可以在启动时指定场景。

```bash
cmake --build --preset linux-debug --parallel
./build/linux-debug/vulkan --list-scenes
./build/linux-debug/vulkan --scene material-lab
./build/linux-debug/vulkan --scene shadow-playground
./build/linux-debug/vulkan --scene sponza
./build/linux-debug/vulkan --scene sponza-local-lights
./build/linux-debug/vulkan --scene many-lights
```

可用 `--frames N` 在提交 N 帧后正常退出。以下命令只检查启动、Validation 和退出流程。

```bash
./build/linux-debug/vulkan --scene metal-rough-spheres --frames 30
```

## 场景用途

| ID | 内容 | 当前用途 |
|---|---|---|
| `material-lab` | 两排共十个球体和地面，金属度 0/1、粗糙度 0.05/0.25/0.5/0.75/1 | 纯色 PBR、IBL、高光与材质编辑 |
| `shadow-playground` | 地面、近中远箱子、五根距离标记柱、门框、斜面、球体 | 对照单张阴影图和四级 CSM，观察 PCF 与偏移量的影响。初始关闭 IBL 与环境光 |
| `original` | 两个锈铁球及 TwoPrimitives | 保留原演示作为回归入口 |
| `metal-rough-spheres` | Khronos 纹理版 MetalRoughSpheres | 官方材质参考、多 primitive、材质共享与取景 |
| `damaged-helmet` | 现有 DamagedHelmet GLB | 多纹理槽的实际资产 |
| `box` | 现有官方 Box GLB | 最小导入、取景和切换回归 |
| `sponza` | Sponza 中庭内固定机位，方向光 | Alpha Mask 布幔、建筑边缘、CSM 和 TAA |
| `sponza-local-lights` | 同一中庭、同一机位，36 盏固定点光源 | 在 Deferred 路径对照 None 与 Tiled 的局部照明 |
| `many-lights` | 地面、25 个球体、4 根立柱和固定种子生成的点光源 | 调整灯数和范围，检查分块剔除、溢出和全灯回退 |
| `antique-camera` | Khronos Antique Camera GLB | 近景材质纹理、细小金属部件、高光与 TAA |
| `corset` | Khronos Corset GLB | 布料纹理、法线贴图、缝线和系带细节 |
| `metal-rough-spheres-no-textures` | 官方无纹理版，展示缩放为 1000 | 双面材质参考，相机按缩放后边界取景 |

当前导入器支持静态 glTF 的 Opaque、Alpha Mask 与双面材质，仍拒绝 Alpha Blend。
两组多灯预设默认关闭方向光和阴影。现有点光源只计算直接光照，没有点光源阴影。
关闭 IBL 后仍保留天空盒背景。

## 相机与阴影范围

- 程序使用 Z-up。glTF 导入时完成 Y-up 转换，预设另行应用展示缩放。
  多数 glTF 预设按世界包围范围取景。两种 Sponza 预设共用固定机位和 45° 视场角。
- 在 **Shadows → Shadow mode** 切换方向光阴影。`Single` 在加载时按场景包围球设置中心和半宽，
  移动物体后可手动调整。`Cascaded` 每帧按相机视锥和场景范围计算四级阴影，支持级间混合和逐层深度预览。
  两种模式的接收距离都受 **Shadow Distance** 和相机远平面限制。

## 光栅画质对照

默认渲染路径是 Forward。下表的实验统一在 **Display → Render path** 选择 Deferred。
固定分辨率、起始机位、视场角、曝光和色调映射。先关闭阴影深度预览，将 **G-buffer attachment** 设为
`Rendered output`、**Debug View** 设为 `Lit`、**Temporal preview** 设为 `Off`。除时域实验外关闭 TAA。

| 场景 | 操作 | 观察位置 |
|---|---|---|
| `material-lab`、`antique-camera` | 保持方向光不变，在 **Lighting** 将 **IBL Intensity** 从 0 调到 1 | 对比不同粗糙度的高光宽度和相机金属件的环境反射 |
| `shadow-playground` | 固定 PCF 和接收距离，切换 `Single` 与 `Cascaded`。用 `Shadow cascades` 定位级间边界，再回到 `Lit` | 检查近处箱底、斜面和远处立柱的漏光、悬浮与接缝 |
| `sponza` | 分别关闭和开启 **Temporal AA**，从同一机位缓慢横移。开启时用 **Temporal preview → History Rejection** 查看历史拒绝原因 | 观察布幔细边的闪烁和廊柱后新显露区域的拖影 |
| `sponza-local-lights`、`many-lights` | 在 **Light culling** 对照 `None (all lights)` 与 `Tiled (frustum + depth)`，再查 `Tile light count` 和 `Tile overflow` | 两条路径应保持相同的可见光照。洋红色表示该块溢出并回退到全灯计算 |

`many-lights` 重置后使用种子 `0x5EED`、256 盏灯和 3.0 的作用范围。在 **Lighting → Generated lights**
固定范围，依次选择 64、256、1024 盏灯，每档分别对照两种剔除模式。重新生成会覆盖手动编辑的点光源。
采集静态基线前先恢复 `Lit`、关闭预览和自动旋转，再在 **Diagnostics → Baseline** 点击 **Start capture**。
完成后点击 **Export CSV**，每组使用不同的文件名，保留对应的 `.csv.config.txt`。

[六个月计划](todo-phase-2/overview.md) 中的棚拍场景与 Ray Query 阴影尚待实现。
后续可复用材质球和阴影场的机位，与上述光栅结果对照。

## 切换安全与资源所有权

- UI 仅提交切换请求；实际加载发生在 `beginFrame()` 之前。
- 等待所有在途帧结束后，暂存旧对象并构建新场景。解析、上传或分配失败时，
  释放本次新增资源，恢复旧场景并在 UI 显示错误。
- 成功后归还旧场景材质的 descriptor sets，再释放不再引用的网格、图像与 sampler。
  三个启动基础材质及环境图、IBL 资源保留；基础材质的 CPU 参数恢复初值。
- 普通材质容量为 128；descriptor pool 额外预留 128 个仅场景替换事务可用的 slots，
  允许新旧两套材质暂时共存。预设新增材质不得超出本次预留，普通导入也不能占用这部分预算。
  新增大型预设时核对实际容量，不能直接移除检查。
- 场景资源同步上传，切换大型资产时会短暂停顿；没有实现后台流式加载。

## 来源、许可与资源恢复

见 [资产清单](../assets/models/gltf/README.md) 和
[固定版本下载清单](../assets/models/gltf/scene-assets.json)。本次下载固定到
Khronos `9429648735279342b4c32b8745f7904196607379`，没有替换现有 Helmet GLB。
不支持的资产也完整保留，不静默忽略其 primitives 或修改材质。

```bash
git lfs pull
python3 scripts/fetch-scene-assets.py --verify-only
# 如有缺失文件，可下载缺失项；已有不同内容的文件不会被覆盖。
python3 scripts/fetch-scene-assets.py
```

场景图片和指定的大型 bin / GLB 按 `.gitattributes` 使用 LFS，小型 accessor fixtures
继续使用普通 Git。下载脚本不 stage、commit 或 push。

Sponza 的上游许可证是 CRYENGINE Limited License；Helmet 的上游记录包含
CC-BY 和 CC-BY-NC 来源。公开发布或商业使用前请核对对应资产条款并保留署名，
不要把所有测试资源统一标为 CC0。

资源在可执行文件构建后复制到 `build/<preset>/assets`。若构建完成后才单独下载
资源，需要重新同步资源目录（只读源目录、不删除目标）：

```bash
cmake -E copy_directory assets build/linux-debug/assets
```

## 验收要点

- 资产齐全时循环加载 12 个预设，同一预设的对象数和材质 set 数应保持稳定。
- 在 Inspector 改材质和变换后重置，相机、灯光与材质参数应恢复初值。
- 预设主文件缺失时，UI 应显示原因并禁用加载，CLI 请求也应清楚报错。
- 新资产损坏/缺少 bin 或纹理时，切换失败但旧场景仍可绘制。
- 切换后检查 resize、最小化恢复与正常退出的 Validation 输出。

## 历史验证记录（2026-09-23）

以下结果仅覆盖当时的六个可运行预设和单张阴影图，当前 12 个预设与新增渲染路径需另行验收。

- Linux Debug / Release 构建通过；两个配置的 CTest 均为 2/2 通过。
- 下载清单的 91 个文件通过离线大小与 Git blob SHA-1 校验。
- 在 Xvfb 中运行 Debug 程序，依次切换六个可运行预设并检查画面；重复重置
  Material Lab、MetalRoughSpheres 和 Shadow Playground，对象数与材质 set 数稳定。
- 临时移走构建目录中的 MetalRoughSpheres bin 后尝试切换：明确报告
  `MissingExternalBuffer`，原场景继续绘制；恢复 bin 后可以重新加载。
- 检查 Sponza 禁用提示、1920×1080 → 1280×720 → 1920×1080 窗口缩放和
  正常关闭，运行期间及退出时没有 Validation Error。
- 尚未覆盖真实桌面窗口管理器的最小化/恢复、跨平台运行及长期显存压力测试。
  本次验证也不代表阴影质量已收敛：大范围单张 shadow map 的分辨率与 bias
  仍需通过阴影预设观察、调节。
