#include <basic.h>
#include <sys/svc.h>
#include <sys/svc/ifsegment.h>
#include <sys/i915_dma_cpu_page.h>

EXPORT ER i915_dma_cpu_page_ref(VP alias, UINT page,
                                I915_DMA_CPU_PAGEINFO *info)
{
    SEG_REFDMACPUPAGE2_PARA packet;
    INT caller = GET_CALLER_ADDRESS();

    packet.alias = alias;
    packet.page = page;
    packet.info = info;
    packet.caller = (VP)(uintptr_t)(uint32_t)caller;
    return (ER)call_svc_tk(&packet, SEG_REFDMACPUPAGE2_FN, caller);
}

#if defined(GPU_TEST_3D_DMA_PFE_OBSERVE) && GPU_TEST_3D_DMA_PFE_OBSERVE
EXPORT ER i915_dma_pfe_ref(I915_DMA_PFE_INFO *info)
{
    SEG_REFDMAPFE2_PARA packet;
    INT caller = GET_CALLER_ADDRESS();

    packet.info = info;
    packet.caller = (VP)(uintptr_t)(uint32_t)caller;
    return (ER)call_svc_tk(&packet, SEG_REFDMAPFE2_FN, caller);
}
#endif

#if I915_AMP_PFE_OBSERVE
EXPORT ER i915_candidate_pfe_ref(UINT index, I915_DMA_PFE_INFO *info)
{
    SEG_REFCANDIDATEPFE2_PARA packet;
    INT caller = GET_CALLER_ADDRESS();

    packet.index = index;
    packet.info = info;
    packet.caller = (VP)(uintptr_t)(uint32_t)caller;
    return (ER)call_svc_tk(&packet, SEG_REFCANDIDATEPFE2_FN, caller);
}
#endif

#if I915_AMP_PDE_OBSERVE
EXPORT ER i915_amp_candidate_pde_ref(UINT index, I915_AMP_PDE_INFO *info)
{
    SEG_REFAMPCANDIDATEPDE2_PARA packet;
    INT caller = GET_CALLER_ADDRESS();

    packet.index = index;
    packet.info = info;
    packet.caller = (VP)(uintptr_t)(uint32_t)caller;
    return (ER)call_svc_tk(&packet, SEG_REFAMPCANDIDATEPDE2_FN, caller);
}
#endif
