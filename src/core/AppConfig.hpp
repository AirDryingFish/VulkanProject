#pragma once

#include "BuildConfig.hpp"
#include "core/FrameConfig.hpp"
#include "vulkan/VulkanHeaders.hpp"

#include <array>
#include <cstdint>
#include <filesystem>
#include <string>
#include <vector>

inline constexpr uint32_t WIDTH = 1920;
inline constexpr uint32_t HEIGHT = 1080;

inline std::string assetPath(const std::filesystem::path& relativePath)
{
    return (std::filesystem::path(VULKAN_PROJECT_ASSET_DIR) / relativePath).lexically_normal().string();
}

inline const std::string MODEL_PATH = assetPath("models/viking_room.obj");
inline const std::string PBR_ALBEDO_PATH = assetPath("textures/pbr/rustediron2_basecolor.png");
inline const std::string PBR_NORMAL_PATH = assetPath("textures/pbr/rustediron2_normal.png");
inline const std::string PBR_METALLIC_PATH = assetPath("textures/pbr/rustediron2_metallic.png");
inline const std::string PBR_ROUGHNESS_PATH = assetPath("textures/pbr/rustediron2_roughness.png");
inline const std::string PBR_AO_PATH = assetPath("textures/pbr/rustediron2_ao.png");
inline const std::string SKYBOX_HDR_PATH = assetPath("textures/pbr/highway_bridge_sunset_4k.hdr");

inline const std::array<std::string, 6> SKYBOX_FACE_PATHS = {
    assetPath("textures/skybox/right.jpg"), assetPath("textures/skybox/left.jpg"),
    assetPath("textures/skybox/top.jpg"),   assetPath("textures/skybox/bottom.jpg"),
    assetPath("textures/skybox/front.jpg"), assetPath("textures/skybox/back.jpg"),
};

inline const std::string MAIN_VERTEX_SHADER_PATH = assetPath("shaders/shared/mesh.vert.spv");
inline const std::string MAIN_FRAGMENT_SHADER_PATH = assetPath("shaders/forward/forward.frag.spv");
inline const std::string SKYBOX_VERTEX_SHADER_PATH = assetPath("shaders/environment/skybox.vert.spv");
inline const std::string SKYBOX_FRAGMENT_SHADER_PATH = assetPath("shaders/environment/skybox.frag.spv");
inline const std::string IRRADIANCE_VERTEX_SHADER_PATH = assetPath("shaders/environment/ibl/irradiance.vert.spv");
inline const std::string IRRADIANCE_FRAGMENT_SHADER_PATH = assetPath("shaders/environment/ibl/irradiance.frag.spv");
inline const std::string PREFILTER_VERTEX_SHADER_PATH = assetPath("shaders/environment/ibl/prefilter.vert.spv");
inline const std::string PREFILTER_FRAGMENT_SHADER_PATH = assetPath("shaders/environment/ibl/prefilter.frag.spv");
inline const std::string BRDF_LUT_VERTEX_SHADER_PATH = assetPath("shaders/environment/ibl/brdf_lut.vert.spv");
inline const std::string BRDF_LUT_FRAGMENT_SHADER_PATH = assetPath("shaders/environment/ibl/brdf_lut.frag.spv");
inline const std::string SHADOW_VERTEX_SHADER_PATH = assetPath("shaders/shadow/shadow.vert.spv");
inline const std::string SHADOW_FRAGMENT_SHADER_PATH = assetPath("shaders/shadow/shadow.frag.spv");
inline const std::string SHADOW_DEBUG_VERTEX_SHADER_PATH = assetPath("shaders/shadow/shadow_debug.vert.spv");
inline const std::string SHADOW_DEBUG_FRAGMENT_SHADER_PATH = assetPath("shaders/shadow/shadow_debug.frag.spv");
inline const std::string FULLSCREEN_VERTEX_SHADER_PATH = assetPath("shaders/shared/fullscreen.vert.spv");
inline const std::string TONEMAP_FRAGMENT_SHADER_PATH = assetPath("shaders/post/tonemap.frag.spv");
inline const std::string GBUFFER_FRAGMENT_SHADER_PATH = assetPath("shaders/deferred/gbuffer.frag.spv");
inline const std::string GBUFFER_PREVIEW_FRAGMENT_SHADER_PATH = assetPath("shaders/deferred/gbuffer_preview.frag.spv");
inline const std::string DEFERRED_LIGHTING_FRAGMENT_SHADER_PATH =
    assetPath("shaders/deferred/deferred_lighting.frag.spv");
inline const std::string TILE_LIGHTS_COMPUTE_SHADER_PATH = assetPath("shaders/deferred/tile_lights.comp.spv");

inline const std::string TEMPORAL_GEOMETRY_VERTEX_SHADER_PATH = assetPath("shaders/temporal/geometry.vert.spv");

inline const std::string TEMPORAL_GEOMETRY_FRAGMENT_SHADER_PATH = assetPath("shaders/temporal/geometry.frag.spv");
inline const std::string TEMPORAL_RESOLVE_FRAGMENT_SHADER_PATH = assetPath("shaders/temporal/resolve.frag.spv");

inline const std::string TEMPORAL_AGE_PREVIEW_FRAGMENT_SHADER_PATH =
    assetPath("shaders/temporal/history_age_preview.frag.spv");

inline const std::string TEMPORAL_REPROJECTED_HISTORY_PREVIEW_FRAGMENT_SHADER_PATH =
    assetPath("shaders/temporal/reprojected_history_preview.frag.spv");

inline const std::vector<const char*> validationLayers = {"VK_LAYER_KHRONOS_validation"};

inline const std::vector<const char*> deviceExtensions = {VK_KHR_SWAPCHAIN_EXTENSION_NAME
#if VULKAN_PROJECT_PLATFORM_MACOS
                                                          // Required by devices exposed through MoltenVK.
                                                          ,
                                                          "VK_KHR_portability_subset"
#endif
};

inline constexpr bool enableValidationLayers = VULKAN_PROJECT_ENABLE_VALIDATION != 0;
