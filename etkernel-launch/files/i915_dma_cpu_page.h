#ifndef I915_DMA_CPU_PAGE_H
#define I915_DMA_CPU_PAGE_H

#include <basic.h>
#include <tk/typedef.h>
#include <stdint.h>
#include "i915_amp_pde_config.h"

typedef struct {
    uint32_t version;
    uint32_t virtual_address;
    uint32_t physical_address;
    uint32_t logical_space;
    uint32_t cr0;
    uint32_t cr3;
    uint32_t cr4;
    uint32_t pat_low;
    uint32_t pat_high;
    uint32_t pde;
    uint32_t pte;
} I915_DMA_CPU_PAGEINFO;

typedef struct {
    uint32_t version;
    uint32_t observed;
    uint32_t managed;
    uint32_t first_managed;
    uint32_t last_managed;
} I915_DMA_PFE_INFO;

#if defined(I915_AMP_PDE_OBSERVE) && I915_AMP_PDE_OBSERVE
typedef struct {
    uint32_t version;
    uint32_t virtual_address;
    uint32_t logical_space;
    uint32_t cr0;
    uint32_t cr3;
    uint32_t cr4;
    uint32_t shared_pde;
    uint32_t active_pde;
} I915_AMP_PDE_INFO;
#endif

#ifdef __cplusplus
extern "C" {
#endif

/* Task-context observation of one 4 KiB page in an existing DMA alias.
 * alias is the range base; page must be below I915_GPU_DMA_PAGES and its GPA must be
 * 0x40000000 + page*4096.
 * info must be disjoint caller-owned ordinary RAM. Use output only on E_OK.
 * Does not establish a whole-range snapshot, effective cache type or lifetime.
 * Does not change the target mapping/cache attributes or write registers.
 * No GPU operations. OS output checks/pinning may change output residency. */
IMPORT ER i915_dma_cpu_page_ref(VP alias, UINT page,
                                I915_DMA_CPU_PAGEINFO *info);

/* OS-managed page-frame classification, not a GPU ownership or release proof.
 * I915_GPU_DMA_PAGES fixed GPA pages are observed under the OS segment lock.
 * first_managed and last_managed are page indices, or UINT32_MAX when none.
 * info must be writable caller-owned ordinary RAM, not an alias of GPU memory.
 * The service checks writability, not physical non-aliasing. Use only on E_OK.
 * No mapping or GPU operation is performed. */
IMPORT ER i915_dma_pfe_ref(I915_DMA_PFE_INFO *info);

#if defined(I915_AMP_PDE_OBSERVE) && I915_AMP_PDE_OBSERVE
/* The provider is reached through the dedicated guarded SVC.
 * index is 0..7 for the candidate 32 MiB logical range, one PDE per call.
 * info must be caller-owned ordinary RAM, physically disjoint from the
 * candidate and page tables; this physical disjointness is not checked.
 * Use output only on E_OK. Raw PDEs do not establish ownership, PTE state,
 * other address spaces, or a whole-range snapshot. */
IMPORT ER _RefAmpCandidatePde2(UINT index, I915_AMP_PDE_INFO *info, VP caller);
IMPORT ER i915_amp_candidate_pde_ref(UINT index, I915_AMP_PDE_INFO *info);
#endif

#if I915_AMP_PFE_OBSERVE
/* Separate diagnostic SVC: index 0..7 selects one 1024-page part of candidate
 * GPA [0x40000000,0x42000000). Page indices are relative to that range.
 * The output has the same disjoint ordinary-RAM requirements as above.
 * Classification is not a backing check or proof of exclusive ownership. */
IMPORT ER _RefCandidatePfe2(UINT index, I915_DMA_PFE_INFO *info, VP caller);
IMPORT ER i915_candidate_pfe_ref(UINT index, I915_DMA_PFE_INFO *info);
#endif

#ifdef __cplusplus
}
#endif
#endif
