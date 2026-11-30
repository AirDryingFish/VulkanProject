#pragma once

#include <cstdint>
#include <glm/glm.hpp>

enum class RenderPath : std::uint32_t
{
    Forward = 0,
    Deferred = 1
};

enum class LightCullingMode : std::uint32_t
{
    None = 0,
    Tiled = 1
};

// -- 定义曝光和 tone mapper --
enum class ToneMapper : std::uint32_t
{
    Reinhard = 0,
    AcesFittedNarkowicz = 1
};

// -- 主画面的显示内容 --
enum class DebugView : std::int32_t
{
    Lit = 0,
    Albedo = 1,
    WorldNormal = 2,
    Metallic = 3,
    Roughness = 4,
    LinearDepth = 5,
    HdrLuminance = 6,
    ShadowProjection = 7,
    ShadowCascades = 8,

    TileLightCount = 9,
    TileOverflow = 10
};

inline bool isSurfaceDebugView(DebugView view) noexcept
{
    return view >= DebugView::Albedo && view <= DebugView::LinearDepth;
};

inline bool isTileDebugView(DebugView view) noexcept
{
    return view == DebugView::TileLightCount || view == DebugView::TileOverflow;
};

enum class GBufferView : std::uint32_t
{
    Off = 0,
    WorldNormal = 1,
    BaseColor = 2,
    metallic = 3,
    Roughness = 4,
    AmbientOcclusion = 5,
    Emissive = 6,
    LinearDepth = 7,
    Motion = 8
};

enum class TemporalResetReason
{
    Manual,
    SettingsChanged,
    MaterialChanged,
    TransformDiscontinuity
};

struct TemporalResolveSettings
{
    float historyWeight = 0.9f;
    float absoluteDepthTolerance = 0.02f;
    float relativeDepthTolerance = 0.01f;
    float normalDotThreshold = 0.85f;
    bool colorClampEnabled = true;
};

enum class TemporalPreview : std::int32_t
{
    Off = 0,
    HistoryAge = 1,
    Rejection = 2,
    ReprojectedHistory = 3
};

struct DisplaySettings
{
    RenderPath renderPath = RenderPath::Forward;
    LightCullingMode lightCullingMode = LightCullingMode::None;

    bool buildGBuffer = false;
    GBufferView gBufferView = GBufferView::Off;

    bool temporalAAEnabled = true;
    bool temporalJitterEnabled = true;
    TemporalResolveSettings temporalResolve{};
    TemporalPreview temporalPreview = TemporalPreview::Off;

    glm::vec4 clearColor{0.0f, 0.0f, 0.0f, 1.0f};
    DebugView debugView = DebugView::Lit;
    float debugDepthFar = 50.0f;
    float exposureEv = 0.0f;
    ToneMapper toneMapper = ToneMapper::Reinhard;
};

enum class ShadowMode : std::uint32_t
{
    Single = 0,
    Cascaded = 1
};

struct ShadowSettings
{
    ShadowMode mode = ShadowMode::Cascaded;

    bool enabled = true;
    bool pcfEnabled = false;
    bool showDepth = false;
    int previewLayer = 0;

    float constantBias = 1.25f;
    float slopeBias = 1.75f;

    // Single 使用：归一化光源深度 bias
    float receiverBias = 0.0005f;
    glm::vec3 center{0.0f};
    float halfExtent = 5.0f;

    // CSM 使用
    float shadowDistance = 50.0f;
    float splitLambda = 0.5f;

    // CSM 级间过渡比例，0 关闭
    float blendFraction = 0.0f;

    float depthMargin = 1.0f;
    float lightNear = 0.1f;

    float receiverBiasWorld = 0.07f;
};
