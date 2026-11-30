#include "core/AppConfig.hpp"
#include "render/Renderer.hpp"
#include "render/temporal/TemporalTypes.hpp"
#include "vulkan/VulkanCheck.hpp"
#include "vulkan/context/VulkanContext.hpp"
#include "vulkan/presentation/Swapchain.hpp"

#include <array>
#include <iostream>

void Renderer::createTemporalResolveResources()
{
    if (!temporalMotionAvailable() || temporalResolvePool_ != VK_NULL_HANDLE)
    {
        return;
    }

    if (!createTemporalHistoryTargets())
    {
        return;
    }

    const VkDevice device = context_->device();

    // 对应 resolve.frag 的：
    // 0 ~ 4: 当前帧 HDR、Motion、Depth、Normal、Key
    // 5~ 9: 历史 Color、Depth、Normal、Key、Age
    // 10: Temporal UBO
    std::array<VkDescriptorSetLayoutBinding, 11> bindings{};
    for (std::uint32_t binding = 0; binding < bindings.size(); ++binding)
    {
        bindings[binding].binding = binding;
        bindings[binding].descriptorType =
            binding < 10 ? VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER : VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER;
        bindings[binding].descriptorCount = 1;
        bindings[binding].stageFlags = VK_SHADER_STAGE_FRAGMENT_BIT;
    }

    VkDescriptorSetLayoutCreateInfo layoutInfo{};
    layoutInfo.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO;
    layoutInfo.bindingCount = static_cast<std::uint32_t>(bindings.size());
    layoutInfo.pBindings = bindings.data();

    VK_CHECK(vkCreateDescriptorSetLayout(device, &layoutInfo, nullptr, &temporalResolveSetLayout_));

    constexpr std::uint32_t resolveCount = MAX_FRAMES_IN_FLIGHT * 2;
    // 每套 HDR 和 Age 有两套读写的历史图
    constexpr std::uint32_t historyPostSetCount = 4;

    const std::array<VkDescriptorPoolSize, 2> poolSizes{
        {{VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, resolveCount * 10 + historyPostSetCount},
         {VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, resolveCount}}};

    VkDescriptorPoolCreateInfo poolInfo{};
    poolInfo.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO;
    poolInfo.maxSets = resolveCount + historyPostSetCount;
    poolInfo.poolSizeCount = static_cast<std::uint32_t>(poolSizes.size());
    poolInfo.pPoolSizes = poolSizes.data();

    VK_CHECK(vkCreateDescriptorPool(device, &poolInfo, nullptr, &temporalResolvePool_));

    std::array<VkDescriptorSetLayout, resolveCount> layouts{};
    layouts.fill(temporalResolveSetLayout_);
    std::array<VkDescriptorSet, resolveCount> sets{};

    VkDescriptorSetAllocateInfo allocateInfo{};
    allocateInfo.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO;
    allocateInfo.descriptorPool = temporalResolvePool_;
    allocateInfo.descriptorSetCount = resolveCount;
    allocateInfo.pSetLayouts = layouts.data();

    VK_CHECK(vkAllocateDescriptorSets(device, &allocateInfo, sets.data()));

    // 固定分配 [frame slot][history read]，逐帧不重写在途 descriptor。
    for (std::size_t slot = 0; slot < temporalResolveSets_.size(); ++slot)
    {
        for (std::size_t read = 0; read < temporalHistoryTargets_.size(); ++read)
        {
            const VkDescriptorSet set = sets[slot * 2 + read];
            temporalResolveSets_[slot][read] = set;

            const auto& previous = temporalHistoryTargets_[read];
            const auto& geometry = temporalGeometryFrames_[slot];
            const auto& gBuffer = gBufferTargets_[slot];

            const std::array<VkImageView, 10> views{deferredTargets_[slot].hdrColor.view(),
                                                    geometry.motion.view(),
                                                    gBuffer.depth.view(),
                                                    gBuffer.colors[0].view(),
                                                    geometry.surfaceKey.view(),
                                                    previous.images[0].view(),
                                                    previous.images[1].view(),
                                                    previous.images[2].view(),
                                                    previous.images[3].view(),
                                                    previous.images[4].view()};

            std::array<VkDescriptorImageInfo, 10> images{};
            std::array<VkWriteDescriptorSet, 11> writes{};

            for (std::uint32_t binding = 0; binding < images.size(); ++binding)
            {
                images[binding].sampler =
                    binding == 0 || binding == 5 ? postSampler_.get() : gBufferPreviewSampler_.get();
                images[binding].imageView = views[binding];
                images[binding].imageLayout = binding == 2 ? VK_IMAGE_LAYOUT_DEPTH_STENCIL_READ_ONLY_OPTIMAL
                                                           : VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;

                writes[binding].sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
                writes[binding].dstSet = set;
                writes[binding].dstBinding = binding;
                writes[binding].descriptorCount = 1;
                writes[binding].descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;
                writes[binding].pImageInfo = &images[binding];
            }

            const VkDescriptorBufferInfo buffer{geometry.uniforms.get(), 0, sizeof(TemporalFrameUniforms)};

            writes[10].sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
            writes[10].dstSet = set;
            writes[10].dstBinding = 10;
            writes[10].descriptorCount = 1;
            writes[10].descriptorType = VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER;
            writes[10].pBufferInfo = &buffer;

            vkUpdateDescriptorSets(device, static_cast<std::uint32_t>(writes.size()), writes.data(), 0, nullptr);
        }
    }

    // 两套历史颜色分别拥有固定的 Tonemap set。
    std::array<VkDescriptorSetLayout, historyPostSetCount> postLayouts{};
    postLayouts.fill(postDescriptorSetLayout_);
    std::array<VkDescriptorSet, historyPostSetCount> postSets{};

    allocateInfo.descriptorSetCount = historyPostSetCount;
    allocateInfo.pSetLayouts = postLayouts.data();
    VK_CHECK(vkAllocateDescriptorSets(device, &allocateInfo, postSets.data()));

    for (std::size_t index = 0; index < temporalHistoryTargets_.size(); ++index)
    {
        auto& target = temporalHistoryTargets_[index];
        target.postSet = postSets[index * 2];
        target.agePreviewSet = postSets[index * 2 + 1];

        const std::array<VkDescriptorImageInfo, 2> images{
            {{postSampler_.get(), target.images[0].view(), VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL},
             {gBufferPreviewSampler_.get(), target.images[4].view(), VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL}}};

        std::array<VkWriteDescriptorSet, 2> writes{};
        for (std::size_t i = 0; i < writes.size(); ++i)
        {
            auto& write = writes[i];
            write.sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
            write.dstSet = postSets[index * 2 + i];
            write.dstBinding = 0;
            write.descriptorCount = 1;
            write.descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;
            write.pImageInfo = &images[i];
        }

        vkUpdateDescriptorSets(device, static_cast<std::uint32_t>(writes.size()), writes.data(), 0, nullptr);
    }

    VkPipelineLayoutCreateInfo pipelineInfo{};
    pipelineInfo.sType = VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO;
    pipelineInfo.setLayoutCount = 1;
    pipelineInfo.pSetLayouts = &temporalResolveSetLayout_;

    VK_CHECK(vkCreatePipelineLayout(device, &pipelineInfo, nullptr, &temporalResolvePipelineLayout_));

    GraphicsPipelineConfig config{};
    config.vertShaderPath = FULLSCREEN_VERTEX_SHADER_PATH;
    config.fragShaderPath = TEMPORAL_RESOLVE_FRAGMENT_SHADER_PATH;
    config.layout = temporalResolvePipelineLayout_;
    config.useDynamicRendering = true;
    config.colorAttachmentFormats.assign(temporalHistoryFormats_.begin(), temporalHistoryFormats_.end());
    config.samples = VK_SAMPLE_COUNT_1_BIT;
    config.useVertexInput = false;
    config.cullMode = VK_CULL_MODE_NONE;
    config.depthTest = false;
    config.depthWrite = false;

    temporalResolvePipeline_ = createGraphicsPipelineFromConfig(config);

    config.fragShaderPath = TEMPORAL_AGE_PREVIEW_FRAGMENT_SHADER_PATH;
    config.layout = postPipelineLayout_;
    config.useDynamicRendering = useDynamicRenderingForPresent();
    config.renderPass = config.useDynamicRendering ? VK_NULL_HANDLE : presentRenderPass_;
    config.colorAttachmentFormats = {swapchain_->format()};
    temporalAgePreviewPipeline_ = createGraphicsPipelineFromConfig(config);

    config.fragShaderPath = TEMPORAL_REPROJECTED_HISTORY_PREVIEW_FRAGMENT_SHADER_PATH;
    config.layout = temporalResolvePipelineLayout_;
    temporalReprojectedHistoryPreviewPipeline_ = createGraphicsPipelineFromConfig(config);


    temporalResolveAvailable_ = true;

    std::cout << "Temporal resolve prepared: two histories, five outputs\n";
}

bool Renderer::canResolveTemporal(bool enabled, RenderPath path, DebugView debugView, GBufferView gBufferView,
                                  bool showShadowDepth) const noexcept
{
    return enabled && temporalResolveAvailable_ && path == RenderPath::Deferred && debugView == DebugView::Lit &&
           gBufferView == GBufferView::Off && !showShadowDepth;
}

void Renderer::recordTemporalResolve(const FrameToken& token)
{
    auto& frame = frames_[token.frameIndex];
    auto& target = temporalHistoryTargets_[frame.temporalHistoryWrite];
    const auto& functions = context_->deviceFunctions();

    const auto transition = [&](bool toAttachment)
    {
        std::array<VkImageMemoryBarrier2, 5> barriers{};

        for (std::size_t index = 0; index < barriers.size(); ++index)
        {
            auto& barrier = barriers[index];
            barrier.sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2;
            barrier.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
            barrier.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
            barrier.image = target.images[index].get();
            barrier.subresourceRange.aspectMask = VK_IMAGE_ASPECT_COLOR_BIT;
            barrier.subresourceRange.levelCount = 1;
            barrier.subresourceRange.layerCount = 1;

            if (toAttachment)
            {
                // 覆盖前等待同一 graphics queue 中此前的采样和附件写入。
                barrier.oldLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
                barrier.newLayout = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL;
                barrier.srcStageMask =
                    VK_PIPELINE_STAGE_2_FRAGMENT_SHADER_BIT | VK_PIPELINE_STAGE_2_COLOR_ATTACHMENT_OUTPUT_BIT;
                barrier.srcAccessMask = VK_ACCESS_2_SHADER_SAMPLED_READ_BIT | VK_ACCESS_2_COLOR_ATTACHMENT_WRITE_BIT;
                barrier.dstStageMask = VK_PIPELINE_STAGE_2_COLOR_ATTACHMENT_OUTPUT_BIT;
                barrier.dstAccessMask = VK_ACCESS_2_COLOR_ATTACHMENT_WRITE_BIT;
            }
            else
            {
                barrier.oldLayout = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL;
                barrier.newLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
                barrier.srcStageMask = VK_PIPELINE_STAGE_2_COLOR_ATTACHMENT_OUTPUT_BIT;
                barrier.srcAccessMask = VK_ACCESS_2_COLOR_ATTACHMENT_WRITE_BIT;
                barrier.dstStageMask = VK_PIPELINE_STAGE_2_FRAGMENT_SHADER_BIT;
                barrier.dstAccessMask = VK_ACCESS_2_SHADER_SAMPLED_READ_BIT;
            }
        }

        VkDependencyInfo dependency{};
        dependency.sType = VK_STRUCTURE_TYPE_DEPENDENCY_INFO;
        dependency.imageMemoryBarrierCount = static_cast<std::uint32_t>(barriers.size());
        dependency.pImageMemoryBarriers = barriers.data();

        functions.cmdPipelineBarrier2(token.commandBuffer, &dependency);
    };

    transition(true);

    std::array<VkRenderingAttachmentInfo, 5> colors{};
    for (std::size_t index = 0; index < colors.size(); ++index)
    {
        colors[index].sType = VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO;
        colors[index].imageView = target.images[index].view();
        colors[index].imageLayout = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL;
        colors[index].loadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE;
        colors[index].storeOp = VK_ATTACHMENT_STORE_OP_STORE;
    }

    const VkExtent2D extent = swapchain_->extent();

    VkRenderingInfo rendering{};
    rendering.sType = VK_STRUCTURE_TYPE_RENDERING_INFO;
    rendering.renderArea.extent = extent;
    rendering.layerCount = 1;
    rendering.colorAttachmentCount = static_cast<std::uint32_t>(colors.size());
    rendering.pColorAttachments = colors.data();

    functions.cmdBeginRendering(token.commandBuffer, &rendering);

    VkViewport viewport{};
    viewport.width = static_cast<float>(extent.width);
    viewport.height = static_cast<float>(extent.height);
    viewport.maxDepth = 1.0f;

    const VkRect2D scissor{{0, 0}, extent};
    vkCmdSetViewport(token.commandBuffer, 0, 1, &viewport);
    vkCmdSetScissor(token.commandBuffer, 0, 1, &scissor);

    vkCmdBindPipeline(token.commandBuffer, VK_PIPELINE_BIND_POINT_GRAPHICS, temporalResolvePipeline_);

    const VkDescriptorSet set = temporalResolveSets_[token.frameIndex][frame.temporalHistoryRead];
    vkCmdBindDescriptorSets(token.commandBuffer, VK_PIPELINE_BIND_POINT_GRAPHICS, temporalResolvePipelineLayout_, 0, 1,
                            &set, 0, nullptr);

    vkCmdDraw(token.commandBuffer, 3, 1, 0, 0);
    functions.cmdEndRendering(token.commandBuffer);

    transition(false);
    frame.recordedTemporalOutput = true;
}

void Renderer::recordTemporalHistoryPreview(const FrameToken& token, TemporalPreview preview)
{
    const auto& frame = frames_[token.frameIndex];
    if (preview == TemporalPreview::ReprojectedHistory)
    {
        const VkDescriptorSet set = temporalResolveSets_[token.frameIndex][frame.temporalHistoryRead];
        vkCmdBindPipeline(token.commandBuffer, VK_PIPELINE_BIND_POINT_GRAPHICS,
                          temporalReprojectedHistoryPreviewPipeline_);
        vkCmdBindDescriptorSets(token.commandBuffer, VK_PIPELINE_BIND_POINT_GRAPHICS, temporalResolvePipelineLayout_, 0,
                                1, &set, 0, nullptr);
        vkCmdDraw(token.commandBuffer, 3, 1, 0, 0);
        return;
    }

    const VkDescriptorSet set = temporalHistoryTargets_[frame.temporalHistoryWrite].agePreviewSet;

    vkCmdBindPipeline(token.commandBuffer, VK_PIPELINE_BIND_POINT_GRAPHICS, temporalAgePreviewPipeline_);
    vkCmdBindDescriptorSets(token.commandBuffer, VK_PIPELINE_BIND_POINT_GRAPHICS, postPipelineLayout_, 0, 1, &set, 0,
                            nullptr);

    PostPushConstants post{};
    post.modes.x = static_cast<std::int32_t>(preview);
    vkCmdPushConstants(token.commandBuffer, postPipelineLayout_, VK_SHADER_STAGE_FRAGMENT_BIT, 0, sizeof(post), &post);
    vkCmdDraw(token.commandBuffer, 3, 1, 0, 0);
}

void Renderer::destroyTemporalResolveResources() noexcept
{
    const VkDevice device = context_->device();

    if (temporalResolvePool_ != VK_NULL_HANDLE)
    {
        vkDestroyDescriptorPool(device, temporalResolvePool_, nullptr);
    }

    if (temporalReprojectedHistoryPreviewPipeline_ != VK_NULL_HANDLE)
    {
        vkDestroyPipeline(device, temporalReprojectedHistoryPreviewPipeline_, nullptr);
        temporalReprojectedHistoryPreviewPipeline_ = VK_NULL_HANDLE;
    }

    if (temporalAgePreviewPipeline_ != VK_NULL_HANDLE)
    {
        vkDestroyPipeline(device, temporalAgePreviewPipeline_, nullptr);
        temporalAgePreviewPipeline_ = VK_NULL_HANDLE;
    }
    if (temporalResolvePipeline_ != VK_NULL_HANDLE)
    {
        vkDestroyPipeline(device, temporalResolvePipeline_, nullptr);
    }
    if (temporalResolvePipelineLayout_ != VK_NULL_HANDLE)
    {
        vkDestroyPipelineLayout(device, temporalResolvePipelineLayout_, nullptr);
    }
    if (temporalResolveSetLayout_ != VK_NULL_HANDLE)
    {
        vkDestroyDescriptorSetLayout(device, temporalResolveSetLayout_, nullptr);
    }

    temporalResolvePool_ = VK_NULL_HANDLE;
    temporalResolvePipeline_ = VK_NULL_HANDLE;
    temporalResolvePipelineLayout_ = VK_NULL_HANDLE;
    temporalResolveSetLayout_ = VK_NULL_HANDLE;

    for (auto& sets : temporalResolveSets_)
    {
        sets.fill(VK_NULL_HANDLE);
    }

    for (auto& target : temporalHistoryTargets_)
    {
        target.postSet = VK_NULL_HANDLE;
        target.agePreviewSet = VK_NULL_HANDLE;
        for (auto& image : target.images)
        {
            image.reset();
        }
    }

    temporalResolveAvailable_ = false;
    temporalHistoryValid_ = false;
    temporalHistoryReadIndex_ = 0;
}

bool Renderer::temporalResolveAvailable() const noexcept
{
    return temporalResolveAvailable_;
}