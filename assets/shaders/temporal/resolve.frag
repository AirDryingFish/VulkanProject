#version 450
#extension GL_GOOGLE_include_directive : require

// Temporal UBO
// Geometry: 	set = 2, binding = 0 (沿用 Geometry 已有的 descriptor 布局)
// Resolve:     set = 0, binding = 10 (Resolve 的 binding 0～9 已经用于当前帧和历史帧纹理)

// HDR -> Temporal Resolve -> Tone Mapping
#define TEMPORAL_FRAME_SET 0
#define TEMPORAL_FRAME_BINDING 10
#include "temporal/temporal_frame.glsl"

layout(set = 0, binding = 0) uniform sampler2D currentHdr;
layout(set = 0, binding = 1) uniform sampler2D currentMotion;
layout(set = 0, binding = 2) uniform sampler2D currentDepth;
layout(set = 0, binding = 3) uniform sampler2D currentNormal;
layout(set = 0, binding = 4) uniform usampler2D currentKey;

layout(set = 0, binding = 5) uniform sampler2D previousColor;
layout(set = 0, binding = 6) uniform sampler2D previousDepth;
layout(set = 0, binding = 7) uniform sampler2D previousNormal;
layout(set = 0, binding = 8) uniform usampler2D previousKey;
layout(set = 0, binding = 9) uniform usampler2D previousAge;

layout(location = 0) out vec4 outColor;
layout(location = 1) out float outLinearDepth;
layout(location = 2) out vec4 outNormal;
layout(location = 3) out uvec4 outKey;
layout(location = 4) out uint outAge;


// 给 TAA 做一次历史颜色采样前的检查，用历史像素的数据判断颜色能不能参与当前帧的混合
bool acceptsHistory(ivec2 pixel, ivec2 extent, uvec4 surfaceKey, vec3 normal, float expectedDepth, out uint age)
{
    age = 0u;
    if (any(lessThan(pixel, ivec2(0))) || any(greaterThanEqual(pixel, extent)))
    {
        return false;
    }

    vec4 historyNormal = texelFetch(previousNormal, pixel, 0);
    if (historyNormal.a < 0.5 || any(notEqual(texelFetch(previousKey, pixel, 0), surfaceKey)))
    {
        return false;
    }

    float historyDepth = texelFetch(previousDepth, pixel, 0).r;
    float tolerance = max(temporalFrame.resolveParams.y, temporalFrame.resolveParams.z * expectedDepth);
    // 当前法线和历史帧法线方向距离多近
    float normalAgreement = dot(normalize(historyNormal.xyz), normal);
    age = texelFetch(previousAge, pixel, 0).r;

    return age > 0u && abs(historyDepth - expectedDepth) <= tolerance && normalAgreement >= temporalFrame.resolveParams.w;
}

// 当前表面点重投影回上一帧的 uv 后，可以从这个位置取回什么颜色。
// 上一步的 acceptHistory 每次只判断一个历史像素能不能用。这一步把它用在双线性采样里，决定哪几个像素参与插值，以及各自多少权重
bool sampleHistory(vec2 uv, ivec2 extent, uvec4 surfaceKey, vec3 normal, float expectedDepth, out vec3 color, out uint age)
{
    color = vec3(0.0);
    age = 1u;

    if (!all(greaterThanEqual(uv, vec2(0.0))) || !all(lessThan(uv, vec2(1.0))))
    {
        return false;
    }

    uint nearestAge;
    if (!acceptsHistory(ivec2(floor(uv * vec2(extent))), extent, surfaceKey, normal, expectedDepth, nearestAge))
    {
        return false;
    }

    vec2 position = uv * vec2(extent) - 0.5;
    ivec2 base = ivec2(floor(position));
    vec2 fraction = fract(position);

    float weightSum = 0.0;
    // 记录这份历史颜色已经积累了多久，并给后续 resolve 决定混合权重时提供依据
    age = min(nearestAge, 32u);

    // 使用围住这个采样点位置的四个像素计算混合颜色
    for (int y = 0; y < 2; ++y)
    {
        for (int x = 0; x < 2; ++x)
        {
            float weight = (x == 0 ? 1.0 - fraction.x : fraction.x) * (y == 0 ? 1.0 - fraction.y : fraction.y);
            ivec2 pixel = base + ivec2(x, y);

            // 当前候选像素的历史年龄
            uint tapAge;
            if (weight <= 0.0 || !acceptsHistory(pixel, extent, surfaceKey, normal, expectedDepth, tapAge))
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
        return false;
    }

    color /= weightSum;
    return true;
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
    outAge = 1u;

    vec4 normalData = texelFetch(currentNormal, pixelRep, 0);
    if (normalData.a < 0.5)
    {
        return;
    }

    float depth = texelFetch(currentDepth, pixelRep, 0).r;

    vec4 worldPosition = temporalFrame.inverseCurrentViewProjectionJittered * vec4(uvRep * 2.0 - 1.0, depth, 1.0);
    worldPosition /= worldPosition.w;

    outLinearDepth = -(temporalFrame.currentView * worldPosition).z;
    outNormal = normalData;
    outKey = texelFetch(currentKey, pixelRep, 0);


    float configuredWeight = clamp(temporalFrame.resolveParams.x, 0.0, 0.99);
    vec4 motion = texelFetch(currentMotion, pixelRep, 0);
    if (temporalFrame.frameInfo.z == 0u || configuredWeight <= 0.0 || !(motion.w >= 0.5) || !(motion.z > 0.0))
    {
        return;
    }
    vec2 previousUv = q + motion.xy;

    vec3 historyColor;
    uint historyAge;
    if (!sampleHistory(previousUv, extent, outKey, normalize(normalData.xyz), motion.z, historyColor, historyAge))
    {
        return;
    }

    vec3 clampedHistory = clampHistoryColor(historyColor, outColor.rgb, currentUv, invExtent);
    // 最终颜色里，历史颜色占比对少
    float historyWeight = min(configuredWeight, float(historyAge) / float(historyAge + 1u));

    outColor.rgb = mix(outColor.rgb, clampedHistory, historyWeight);
    outAge = min(historyAge + 1u, 32u);
}