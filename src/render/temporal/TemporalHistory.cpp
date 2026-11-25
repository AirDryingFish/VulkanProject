#include "render/Renderer.hpp"
#include "vulkan/VulkanCheck.hpp"
#include "vulkan/context/VulkanContext.hpp"
#include "vulkan/presentation/Swapchain.hpp"

#include <array>
#include <iostream>
#include <string>
#include <utility>

// 调用方保证旧资源已不再被 GPU 使用。
bool Renderer::createTemporalHistoryTargets()
{
    const auto reject = [](const std::string& reason)
    {
        std::cout << "Temporal history unavailable: " << reason << '\n';
        return false;
    };

    const VkPhysicalDevice physicalDevice = context_->physicalDevice();

    VkPhysicalDeviceProperties properties{};
    vkGetPhysicalDeviceProperties(physicalDevice, &properties);
    const auto& limits = properties.limits;
    constexpr std::size_t colorCount = temporalHistoryFormats_.size();

    if (limits.maxColorAttachments < colorCount || limits.maxFragmentOutputAttachments < colorCount ||
        limits.maxPerStageDescriptorSamplers < 10 || limits.maxPerStageDescriptorSampledImages < 10 ||
        limits.maxDescriptorSetSamplers < 10 || limits.maxDescriptorSetSampledImages < 10 ||
        limits.maxPerStageDescriptorUniformBuffers < 1 || limits.maxDescriptorSetUniformBuffers < 1)
    {
        return reject("Five MRT outputs, ten sampled images and one uniform buffer are required");
    }

    const VkExtent2D extent = swapchain_->extent();
    if (extent.width == 0 || extent.height == 0 || extent.width > limits.maxFramebufferWidth ||
        extent.height > limits.maxFramebufferHeight)
    {
        return reject("Framebuffer extent is zero or exceeds the device limit");
    }

    constexpr VkImageUsageFlags usage =
        VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT;

    constexpr VkFormatFeatureFlags features = VK_FORMAT_FEATURE_COLOR_ATTACHMENT_BIT |
                                              VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT | VK_FORMAT_FEATURE_TRANSFER_DST_BIT;

    const std::array<const char*, 5> names{"color", "linear depth", "normal", "surface key", "age"};

    for (std::size_t i = 0; i < colorCount; ++i)
    {
        VkFormatFeatureFlags required = features;
        if (i == 0)
        {
            required |= VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT;
        }

        VkFormatProperties formatProperties{};
        vkGetPhysicalDeviceFormatProperties(physicalDevice, temporalHistoryFormats_[i], &formatProperties);

        if ((formatProperties.optimalTilingFeatures & required) != required)
        {
            return reject(std::string(names[i]) + " lacks required attachment, sampling or clear features");
        }

        VkImageFormatProperties imageProperties{};
        const VkResult result =
            vkGetPhysicalDeviceImageFormatProperties(physicalDevice, temporalHistoryFormats_[i], VK_IMAGE_TYPE_2D,
                                                     VK_IMAGE_TILING_OPTIMAL, usage, 0, &imageProperties);

        if (result == VK_ERROR_FORMAT_NOT_SUPPORTED)
        {
            return reject(std::string(names[i]) + " does not support the complete image usage");
        }
        VK_CHECK_RESULT(result, "Temporal history image format query");

        if (extent.width > imageProperties.maxExtent.width || extent.height > imageProperties.maxExtent.height ||
            imageProperties.maxExtent.depth < 1 || imageProperties.maxMipLevels < 1 ||
            imageProperties.maxArrayLayers < 1 || (imageProperties.sampleCounts & VK_SAMPLE_COUNT_1_BIT) == 0)
        {
            return reject(std::string(names[i]) + " does not support the requested single-sample extent");
        }
    }

    // 在 Gpu 上 分配 AB 两组图像，每组存一份完整的历史数据，每组有5张纹理
    std::array<TemporalHistoryTarget, 2> pending{};

    for (std::size_t history = 0; history < pending.size(); ++history)
    {
        for (std::size_t i = 0; i < colorCount; ++i)
        {
            const std::string name = "Temporal history " + std::string(names[i]) + " [" + std::to_string(history) + "]";

            ImageDesc desc{};
            desc.extent = {extent.width, extent.height, 1};
            desc.format = temporalHistoryFormats_[i];
            desc.usage = usage;
            desc.samples = VK_SAMPLE_COUNT_1_BIT;
            desc.mipLevels = 1;
            desc.arrayLayers = 1;
            desc.tiling = VK_IMAGE_TILING_OPTIMAL;
            desc.requiredMemoryProperties = VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT;
            desc.debugName = name.c_str();

            auto& image = pending[history].images[i];
            image = context_->createImage(desc);
            image.setView(context_->createImageView(image.get(), desc.format, 1, VK_IMAGE_ASPECT_COLOR_BIT));
        }
    }

    // 提交一次初始化 gpu 命令，把刚创建的十张历史图像清零，并转换为 shader 可读取的布局
    uploadContext_.immediateSubmit(
        [&](VkCommandBuffer commandBuffer)
        {
            std::array<VkImageMemoryBarrier2, 10> barriers{};
            std::size_t index = 0;

            for (const auto& target : pending)
            {
                for (const auto& image : target.images)
                {
                    auto& barrier = barriers[index++];
                    barrier.sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2;
                    barrier.dstStageMask = VK_PIPELINE_STAGE_2_TRANSFER_BIT;
                    barrier.dstAccessMask = VK_ACCESS_2_TRANSFER_WRITE_BIT;
                    barrier.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED;
                    barrier.newLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
                    barrier.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
                    barrier.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
                    barrier.image = image.get();
                    barrier.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
                }
            }

            VkDependencyInfo dependency{};
            dependency.sType = VK_STRUCTURE_TYPE_DEPENDENCY_INFO;
            dependency.imageMemoryBarrierCount = static_cast<std::uint32_t>(barriers.size());
            dependency.pImageMemoryBarriers = barriers.data();
            context_->deviceFunctions().cmdPipelineBarrier2(commandBuffer, &dependency);

            // 全零位模式对浮点图像和整数 key/age 都表示零。
            const VkClearColorValue clear{};
            const VkImageSubresourceRange range{VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};

            for (const auto& target : pending)
            {
                for (const auto& image : target.images)
                {
                    vkCmdClearColorImage(commandBuffer, image.get(), VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, &clear, 1,
                                         &range);
                }
            }

            for (auto& barrier : barriers)
            {
                barrier.srcStageMask = VK_PIPELINE_STAGE_2_TRANSFER_BIT;
                barrier.srcAccessMask = VK_ACCESS_2_TRANSFER_WRITE_BIT;
                barrier.dstStageMask = VK_PIPELINE_STAGE_2_FRAGMENT_SHADER_BIT;
                barrier.dstAccessMask = VK_ACCESS_2_SHADER_SAMPLED_READ_BIT;
                barrier.oldLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
                barrier.newLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
            }

            context_->deviceFunctions().cmdPipelineBarrier2(commandBuffer, &dependency);
        });

    temporalHistoryTargets_ = std::move(pending);
    temporalHistoryReadIndex_ = 0;
    temporalHistoryValid_ = false;
    return true;
}