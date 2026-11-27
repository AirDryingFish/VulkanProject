#version 450
#extension GL_GOOGLE_include_directive : require

#include "temporal/history_status.glsl"

layout(set = 0, binding = 0) uniform usampler2D historyStatus;
layout(location = 0) in vec2 fragUv;
layout(location = 0) out vec4 outColor;

layout(push_constant) uniform PostPushConstants
{
    vec4 params;
    ivec4 modes;
} post;

vec3 ageColor(uint age)
{
    if (age == 0u)
    {
        return vec3(0.0);
    }
    if (age == 1u)
    {
        return vec3(1.0, 0.18, 0.015);
    }

    float progress = float(min(age, MAX_HISTORY_AGE) - 2u) / float(MAX_HISTORY_AGE - 2u);
    return mix(vec3(0.03, 0.25, 1.0), vec3(0.06, 0.85, 0.15), progress);
}

vec3 reasonColor(uint reason)
{
    const vec3 palette[10] = vec3[](
        vec3(0.0),              // 接受：黑
        vec3(0.28),             // 历史不可用：灰
        vec3(1.0),              // 权重为零：白
        vec3(0.44, 0.03, 0.9),  // 重投影无效：紫
        vec3(0.0, 0.85, 0.9),   // 超出屏幕：青
        vec3(1.0, 0.25, 0.0),   // 天空与表面覆盖不同：橙
        vec3(0.92, 0.015, 0.01), // Key 不同：红
        vec3(0.0, 0.08, 1.0),   // 深度不符：蓝
        vec3(0.95, 0.87, 0.0),  // 法线不符：黄
        vec3(1.0, 0.19, 0.48)   // 四点采样无有效权重：粉
    );

    return reason < 10u ? palette[reason] : vec3(1.0, 0.0, 1.0);
}

void main()
{
    ivec2 extent = textureSize(historyStatus, 0);
    ivec2 pixel = clamp(ivec2(fragUv * vec2(extent)), ivec2(0), extent - 1);
    uint status = texelFetch(historyStatus, pixel, 0).r;

    // 2 对应 C++ 的 TemporalPreview::Rejection。
    vec3 color = post.modes.x == 2 ? reasonColor(unpackHistoryReason(status))
                                   : ageColor(unpackHistoryAge(status));
    outColor = vec4(color, 1.0);
}