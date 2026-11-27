#version 450
#extension GL_GOOGLE_include_directive : require

// Temporal UBO
// Geometry: 	set = 2, binding = 0 (沿用 Geometry 已有的 descriptor 布局)
// Resolve:     set = 0, binding = 10 (Resolve 的 binding 0～9 已经用于当前帧和历史帧纹理)

// HDR -> Temporal Resolve -> Tone Mapping
#define TEMPORAL_FRAME_SET 0
#define TEMPORAL_FRAME_BINDING 10
#include "temporal/temporal_frame.glsl"
#include "temporal/history_status.glsl"

layout(set = 0, binding = 0) uniform sampler2D currentHdr;
layout(set = 0, binding = 1) uniform sampler2D currentMotion;
layout(set = 0, binding = 2) uniform sampler2D currentDepth;
layout(set = 0, binding = 3) uniform sampler2D currentNormal;
layout(set = 0, binding = 4) uniform usampler2D currentKey;

layout(set = 0, binding = 5) uniform sampler2D previousColor;
layout(set = 0, binding = 6) uniform sampler2D previousDepth;
layout(set = 0, binding = 7) uniform sampler2D previousNormal;
layout(set = 0, binding = 8) uniform usampler2D previousKey;
layout(set = 0, binding = 9) uniform usampler2D previousStatus;

layout(location = 0) out vec4 outColor;
layout(location = 1) out float outLinearDepth;
layout(location = 2) out vec4 outNormal;
layout(location = 3) out uvec4 outKey;
layout(location = 4) out uint outHistoryStatus;

const uint HISTORY_VALID_BIT = 1u << 0;
const uint DISABLE_COLOR_CLAMP_BIT = 1u << 1;


// 给 TAA 做一次历史颜色采样前的检查，用历史像素的数据判断颜色能不能参与当前帧的混合
// 返回第一个不满足的条件。上一帧的状态码不参与当前帧的判断。
uint historyRejectReason(ivec2 pixel, ivec2 extent, bool sky, uvec4 surfaceKey,
                         vec3 normal, float expectedDepth, out uint age)
{
    age = 0u;
    if (any(lessThan(pixel, ivec2(0))) || any(greaterThanEqual(pixel, extent)))
    {
        return HISTORY_OUTSIDE_VIEWPORT;
    }

    vec4 historyNormal = texelFetch(previousNormal, pixel, 0);
    if ((historyNormal.a < 0.5) != sky)
    {
        return HISTORY_COVERAGE_MISMATCH;
    }

    age = unpackHistoryAge(texelFetch(previousStatus, pixel, 0).r);
    if (age == 0u)
    {
        return HISTORY_UNAVAILABLE;
    }

    if (sky)
    {
        return HISTORY_ACCEPTED;
    }

    if (any(notEqual(texelFetch(previousKey, pixel, 0), surfaceKey)))
    {
        return HISTORY_KEY_MISMATCH;
    }

    float historyDepth = texelFetch(previousDepth, pixel, 0).r;
    float tolerance = max(temporalFrame.resolveParams.y, temporalFrame.resolveParams.z * expectedDepth);
    if (!(abs(historyDepth - expectedDepth) <= tolerance))
    {
        return HISTORY_DEPTH_MISMATCH;
    }

    float normalAgreement = dot(normalize(historyNormal.xyz), normal);
    return normalAgreement >= temporalFrame.resolveParams.w ? HISTORY_ACCEPTED : HISTORY_NORMAL_MISMATCH;
}

// 最近点决定是否继续。四点采样只累加通过检查的 tap。
uint sampleHistory(vec2 uv, ivec2 extent, bool sky, uvec4 surfaceKey, vec3 normal, float expectedDepth,
                   out vec3 color, out uint age)
{
    color = vec3(0.0);
    age = 1u;

    if (!all(greaterThanEqual(uv, vec2(0.0))) || !all(lessThan(uv, vec2(1.0))))
    {
        return HISTORY_OUTSIDE_VIEWPORT;
    }

    uint nearestAge;
    ivec2 nearestPixel = ivec2(floor(uv * vec2(extent)));
    uint reason = historyRejectReason(nearestPixel, extent, sky, surfaceKey, normal, expectedDepth, nearestAge);
    if (reason != HISTORY_ACCEPTED)
    {
        return reason;
    }

    vec2 position = uv * vec2(extent) - 0.5;
    ivec2 base = ivec2(floor(position));
    vec2 fraction = fract(position);

    float weightSum = 0.0;
    age = min(nearestAge, MAX_HISTORY_AGE);

    for (int y = 0; y < 2; ++y)
    {
        for (int x = 0; x < 2; ++x)
        {
            float weight = (x == 0 ? 1.0 - fraction.x : fraction.x) *
                           (y == 0 ? 1.0 - fraction.y : fraction.y);
            if (weight <= 0.0)
            {
                continue;
            }

            ivec2 pixel = base + ivec2(x, y);
            uint tapAge;
            if (historyRejectReason(pixel, extent, sky, surfaceKey, normal, expectedDepth, tapAge) != HISTORY_ACCEPTED)
            {
                continue;
            }

            color += texelFetch(previousColor, pixel, 0).rgb * weight;
            weightSum += weight;
            age = min(age, tapAge);
        }
    }

    if (weightSum <= 1e-5)
    {
        return HISTORY_NO_VALID_TAPS;
    }

    color /= weightSum;
    return HISTORY_ACCEPTED;
}

// 把 rgb 换成三个更容易分别理解的分量： y 表示亮度，co 表示红与蓝的差异，cg表示绿色相对于红蓝平均值的差异
vec3 rgbToYcoCg(vec3 color)
{
    return vec3(dot(color, vec3(0.25, 0.5, 0.25)), 0.5 * color.r - 0.5 * color.b, -0.25 * color.r + 0.5 * color.g - 0.25 * color.b);
}

vec3 yCoCgToRgb(vec3 color)
{
    return vec3(color.x + color.y - color.z,
                color.x + color.z,
                color.x - color.y - color.z);
}

// 对当前 3x3 的 YCoCg AABB 执行 clamp
vec3 clampHistoryColor(vec3 historyColor, vec3 currentColor, vec2 currentUv, vec2 invExtent)
{
    vec3 minimumColor = rgbToYcoCg(currentColor);
    vec3 maximumColor = minimumColor;

    for (int y = -1; y <= 1; ++y)
    {
        for (int x = -1; x <= 1; ++x)
        {
            // ivec2 neighbor = clamp(pixel + ivec2(x, y), ivec2(0), extent - ivec2(1));
            vec2 neighborUv = currentUv + vec2(x, y) * invExtent;
            vec3 color = rgbToYcoCg(textureLod(currentHdr, neighborUv, 0).rgb);

            minimumColor = min(minimumColor, color);
            maximumColor = max(maximumColor, color);
        }
    }

    vec3 clampedColor = clamp(rgbToYcoCg(historyColor), minimumColor, maximumColor);
    return max(yCoCgToRgb(clampedColor), vec3(0.0));
}

bool reprojectSky(vec2 currentUv, out vec2 previousUv)
{
    previousUv = vec2(0.0);

    vec4 worldFar = temporalFrame.inverseCurrentViewProjectionJittered * vec4(currentUv * 2.0 - 1.0, 1.0, 1.0);

    vec3 farPoint = worldFar.xyz / worldFar.w;
    vec3 worldDirection = farPoint - temporalFrame.cameraPosition.xyz;

    vec4 previousClip = temporalFrame.previousViewProjectionUnjittered * vec4(worldDirection, 0.0);
    if (!(previousClip.w > 0.0) || any(isnan(previousClip)) || any(isinf(previousClip)))
    {
        return false;
    }

    previousUv = previousClip.xy / previousClip.w * 0.5 + 0.5;
    return true;
}

void main()
{
    // C1 中 jitter 为零，颜色与元数据来自同一个输入 texel。
    ivec2 extent = textureSize(currentDepth, 0);
    vec2 invExtent = 1.0 / vec2(extent);

    // 这次要写到哪里
    vec2 q = gl_FragCoord.xy * invExtent;
    // 去本帧抖动过的 HDR 找颜色
    vec2 currentUv = q + temporalFrame.jitterUv.xy;

    // 整数索引，0.10075 × 1000 = 100.75，说明采样位置落在 [100, 101) 这个格子里。
    ivec2 pixelRep = clamp(ivec2(floor(currentUv * vec2(extent))), ivec2(0), extent - 1);
    // 这个 texel 中心的 UV。编号 100 的格子中心在 100.5，所以 uvRep.x = (100 + 0.5) / 1000 = 0.1005
    vec2 uvRep = (vec2(pixelRep) + 0.5) * invExtent;

    outColor = textureLod(currentHdr, currentUv, 0.0);
    outLinearDepth = 0.0;
    outNormal = vec4(0.0);
    outKey = uvec4(0u);
    outHistoryStatus = packHistoryStatus(1u, HISTORY_UNAVAILABLE);

    vec4 normalData = texelFetch(currentNormal, pixelRep, 0);
    bool sky = normalData.a < 0.5;

    if (!sky)
    {
        float depth = texelFetch(currentDepth, pixelRep, 0).r;
        vec4 worldPosition = temporalFrame.inverseCurrentViewProjectionJittered *
                             vec4(uvRep * 2.0 - 1.0, depth, 1.0);
        worldPosition /= worldPosition.w;

        outLinearDepth = -(temporalFrame.currentView * worldPosition).z;
        outNormal = normalData;
        outKey = texelFetch(currentKey, pixelRep, 0);
    }

    float configuredWeight = clamp(temporalFrame.resolveParams.x, 0.0, 0.99);
    uint resolveFlags = temporalFrame.frameInfo.z;

    if (configuredWeight <= 0.0)
    {
        outHistoryStatus = packHistoryStatus(1u, HISTORY_WEIGHT_ZERO);
        return;
    }

    if ((resolveFlags & HISTORY_VALID_BIT) == 0u)
    {
        return;
    }

    vec2 previousUv;
    vec3 surfaceNormal = vec3(0.0);
    float expectedDepth = 0.0;

    if (sky)
    {
        if (!reprojectSky(currentUv, previousUv))
        {
            outHistoryStatus = packHistoryStatus(1u, HISTORY_INVALID_REPROJECTION);
            return;
        }
    }
    else
    {
        vec4 motion = texelFetch(currentMotion, pixelRep, 0);
        if (!(motion.w >= 0.5) || !(motion.z > 0.0))
        {
            outHistoryStatus = packHistoryStatus(1u, HISTORY_INVALID_REPROJECTION);
            return;
        }

        previousUv = q + motion.xy;
        surfaceNormal = normalize(normalData.xyz);
        expectedDepth = motion.z;
    }

    vec3 historyColor;
    uint historyAge;
    uint reason = sampleHistory(previousUv, extent, sky, outKey, surfaceNormal, expectedDepth,
                                historyColor, historyAge);
    if (reason != HISTORY_ACCEPTED)
    {
        outHistoryStatus = packHistoryStatus(1u, reason);
        return;
    }

    if ((resolveFlags & DISABLE_COLOR_CLAMP_BIT) == 0u)
    {
        historyColor = clampHistoryColor(historyColor, outColor.rgb, currentUv, invExtent);
    }

    float historyWeight = min(configuredWeight, float(historyAge) / float(historyAge + 1u));
    outColor.rgb = mix(outColor.rgb, historyColor, historyWeight);
    outHistoryStatus = packHistoryStatus(min(historyAge + 1u, MAX_HISTORY_AGE), HISTORY_ACCEPTED);
}