#ifndef TEMPORAL_HISTORY_STATUS_GLSL
#define TEMPORAL_HISTORY_STATUS_GLSL

const uint HISTORY_ACCEPTED             = 0u;
const uint HISTORY_UNAVAILABLE          = 1u;
const uint HISTORY_WEIGHT_ZERO          = 2u;
const uint HISTORY_INVALID_REPROJECTION = 3u;
const uint HISTORY_OUTSIDE_VIEWPORT     = 4u;
const uint HISTORY_COVERAGE_MISMATCH    = 5u;
const uint HISTORY_KEY_MISMATCH         = 6u;
const uint HISTORY_DEPTH_MISMATCH       = 7u;
const uint HISTORY_NORMAL_MISMATCH      = 8u;
const uint HISTORY_NO_VALID_TAPS        = 9u;

const uint MAX_HISTORY_AGE = 32u;

// R16_UINT：低 8 位存 Age，高 8 位存当前帧的 Resolve 状态。
uint packHistoryStatus(uint age, uint reason)
{
    return age | (reason << 8u);
}

uint unpackHistoryAge(uint status)
{
    return status & 0xffu;
}

uint unpackHistoryReason(uint status)
{
    return status >> 8u;
}

#endif