#ifndef PROJECT_TEMPORAL_REPROJECTION_GLSL
#define PROJECT_TEMPORAL_REPROJECTION_GLSL

#define TEMPORAL_FRAME_SET 0
#define TEMPORAL_FRAME_BINDING 10
#include "temporal/temporal_frame.glsl"

layout(set = 0, binding = 1) uniform sampler2D currentMotion;
layout(set = 0, binding = 2) uniform sampler2D currentDepth;
layout(set = 0, binding = 3) uniform sampler2D currentNormal;
layout(set = 0, binding = 5) uniform sampler2D previousColor;

const uint HISTORY_VALID_BIT = 1u << 0;

struct TemporalPixel
{
    ivec2 extent;
    vec2 invExtent;
    vec2 q;
    vec2 currentUv;
    ivec2 pixelRep;
    vec4 normalData;
};

TemporalPixel readTemporalPixel(vec2 fragCoord)
{
    TemporalPixel pixel;
    pixel.extent = textureSize(currentDepth, 0);
    pixel.invExtent = 1.0 / vec2(pixel.extent);
    pixel.q = fragCoord * pixel.invExtent;
    pixel.currentUv = pixel.q + temporalFrame.jitterUv.xy;
    // 当前帧 uv 坐标 currentUV 转成具体的整数像素坐标 pixelRep
    pixel.pixelRep = clamp(ivec2(floor(pixel.currentUv * vec2(pixel.extent))), ivec2(0), pixel.extent - 1);
    pixel.normalData = texelFetch(currentNormal, pixel.pixelRep, 0);
    return pixel;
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

bool reprojectHistory(TemporalPixel pixel, out vec2 previousUv, out float expectedDepth)
{
    expectedDepth = 0.0;
    if (pixel.normalData.a < 0.5)
    {
        return reprojectSky(pixel.currentUv, previousUv);
    }

    previousUv = vec2(0.0);
    vec4 motion = texelFetch(currentMotion, pixel.pixelRep, 0);
    if (!(motion.w >= 0.5) || !(motion.z > 0.0))
    {
        return false;
    }

    previousUv = pixel.q + motion.xy;
    expectedDepth = motion.z;
    return true;
}


#endif