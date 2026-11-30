#version 450
#extension GL_GOOGLE_include_directive : require

#include "temporal/reprojection.glsl"

layout(location = 0) out vec4 outColor;

void main()
{
    outColor = vec4(0.18, 0.0, 0.18, 1.0);
    if ((temporalFrame.frameInfo.z & HISTORY_VALID_BIT) == 0u)
    {
        return;
    }

    TemporalPixel pixel = readTemporalPixel(gl_FragCoord.xy);
    vec2 previousUv;
    float expectedDepth;
    if (!reprojectHistory(pixel, previousUv, expectedDepth) ||
        !all(greaterThanEqual(previousUv, vec2(0.0))) || !all(lessThan(previousUv, vec2(1.0))))
    {
        return;
    }

    // 显示拒绝检查前的候选 HDR 历史颜色。
    vec3 hdr = max(textureLod(previousColor, previousUv, 0.0).rgb, vec3(0.0));
    outColor = vec4(hdr / (hdr + vec3(1.0)), 1.0);
}