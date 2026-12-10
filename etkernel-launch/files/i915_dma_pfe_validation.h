#ifndef I915_DMA_PFE_VALIDATION_H
#define I915_DMA_PFE_VALIDATION_H

#include "i915_dma_cpu_page.h"

static inline int i915_dma_pfe_info_valid(const I915_DMA_PFE_INFO *info)
{
    if (info == 0 || info->version != 1U ||
        info->observed != I915_GPU_DMA_PAGES ||
        info->managed > info->observed)
        return 0;
    if (info->managed == 0U)
        return info->first_managed == UINT32_MAX && info->last_managed == UINT32_MAX;
    return info->first_managed <= info->last_managed &&
        info->last_managed < I915_GPU_DMA_PAGES &&
        info->managed <= info->last_managed - info->first_managed + 1U &&
        (info->managed != 1U || info->first_managed == info->last_managed);
}

#endif
