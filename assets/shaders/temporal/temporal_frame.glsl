#ifndef PROJECT_TEMPORAL_FRAME_GLSL
#define PROJECT_TEMPORAL_FRAME_GLSL

#ifndef TEMPORAL_FRAME_SET
#define TEMPORAL_FRAME_SET 2
#endif

#ifndef TEMPORAL_FRAME_BINDING
#define TEMPORAL_FRAME_BINDING 0
#endif


// 与 TemporalFrameUniforms 的 std140 布局一致，总大小 384 字节。
layout(std140, set = TEMPORAL_FRAME_SET, binding = TEMPORAL_FRAME_BINDING) uniform TemporalFrame
{
    mat4 currentView;
    mat4 currentViewProjectionUnjittered;
    mat4 previousViewProjectionUnjittered;
    mat4 previousView;
    mat4 inverseCurrentViewProjectionJittered;

    vec4 cameraPosition;
    vec4 jitterUv;
    vec4 resolveParams;
    uvec4 frameInfo;
} temporalFrame;

#endif