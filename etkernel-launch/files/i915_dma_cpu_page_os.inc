#include <sys/i915_dma_cpu_page.h>

IMPORT BOOL in_indp(void);

static ER i915_dma_cpu_registers(I915_DMA_CPU_PAGEINFO *info)
{
    uint32_t a, b, c, d;
    uint16_t cs;

    __asm__ volatile("mov %%cs, %0" : "=r"(cs));
    if ((cs & 3U) != 0U)
        return E_CTX;
    __asm__ volatile("cpuid" : "=a"(a), "=b"(b), "=c"(c), "=d"(d)
                     : "a"(1U), "c"(0U));
    if ((d & (1U << 16)) == 0U)
        return E_NOSPT;
    __asm__ volatile("mov %%cr0, %0" : "=r"(info->cr0));
    __asm__ volatile("mov %%cr3, %0" : "=r"(info->cr3));
    __asm__ volatile("mov %%cr4, %0" : "=r"(info->cr4));
    if ((info->cr0 & 0x80000000U) == 0U ||
        (info->cr4 & 0x20U) != 0U)
        return E_NOSPT;
    __asm__ volatile("rdmsr" : "=a"(info->pat_low), "=d"(info->pat_high)
                     : "c"(0x277U));
    return E_OK;
}

EXPORT ER _RefDmaCpuPage2(VP alias, UINT page, I915_DMA_CPU_PAGEINFO *info,
                         VP caller)
{
    I915_DMA_CPU_PAGEINFO prepared;
    uintptr_t base = (uintptr_t)alias, output = (uintptr_t)info;
    VP address, uatb;
    PDE *pde;
    PTE *table;
    UW lsid;
    INT sr;
    ER err, unpin;

    if (in_indp())
        return E_CTX;
    if ((base & 4095U) != 0U || base == 0U ||
        base > 0x100000000ULL - I915_GPU_DMA_BYTES ||
        page >= I915_GPU_DMA_PAGES || info == NULL ||
        (output & 3U) != 0U ||
        output > 0x100000000ULL - sizeof(*info) ||
        ((uint64_t)output < (uint64_t)base + I915_GPU_DMA_BYTES &&
         (uint64_t)base < (uint64_t)output + sizeof(*info)))
        return E_PAR;
    address = (VP)(base + (uintptr_t)page * 4096U);
    if (!MInfo.isLogical((UW)(uintptr_t)address))
        return E_NOSPT;
    err = _ChkMempart(address, caller);
    if (err != E_OK)
        return err;
    err = _ChkMempart(info, caller);
    if (err != E_OK)
        return err;

    memset(&prepared, 0, sizeof(prepared));
    LockSEG();
    err = _ChkSpace(info, sizeof(*info), MA_WRITE, getsvcenv());
    if (err != E_OK)
        goto out;
    err = __LockSpace(info, sizeof(*info));
    if (err != E_OK)
        goto out;

    lsid = CurrentLSID();
    uatb = GetUATB_lsid(lsid);
    sr = SMP_SPIN_LOCKINT(&segmgr_spinlock)
    err = i915_dma_cpu_registers(&prepared);
    if (err != E_OK)
        goto unlock;
    pde = GetPDE(address, uatb, &err);
    if (pde == NULL || (pde->w & 1U) == 0U) {
        if (err == E_OK)
            err = E_MACV;
        goto unlock;
    }
    prepared.pde = pde->w;
    if ((prepared.pde & 0x80U) != 0U) {
        err = E_NOSPT;
        goto unlock;
    }
    if ((prepared.pde & 0xFFFFF000U) == 0U) {
        err = E_MACV;
        goto unlock;
    }
    table = PFAtoLADR(prepared.pde >> 12);
    prepared.pte = table[PTBL_NUM(address)].w;
    prepared.physical_address = prepared.pte & 0xFFFFF000U;
    if ((prepared.pte & 1U) == 0U ||
        prepared.physical_address != 0x40000000U + page * 4096U) {
        err = E_MACV;
        goto unlock;
    }
    prepared.version = 1U;
    prepared.virtual_address = (uint32_t)(uintptr_t)address;
    prepared.logical_space = lsid;
    err = E_OK;
unlock:
    SMP_SPIN_UNLOCKINT(&segmgr_spinlock, sr)
    if (err == E_OK)
        memcpy(info, &prepared, sizeof(prepared));
    unpin = __UnlockSpace(info, sizeof(*info));
    if (unpin != E_OK)
        err = unpin;
out:
    UnlockSEG();
    return err;
}

EXPORT ER _RefDmaPfe2(I915_DMA_PFE_INFO *info, VP caller)
{
    I915_DMA_PFE_INFO prepared;
    uintptr_t output = (uintptr_t)info;
    uint32_t page;
    ER err, unpin;

    if (in_indp())
        return E_CTX;
    if (info == NULL || (output & 3U) != 0U ||
        output > 0x100000000ULL - sizeof(*info))
        return E_PAR;
    err = _ChkMempart(info, caller);
    if (err != E_OK)
        return err;

    memset(&prepared, 0, sizeof(prepared));
    prepared.version = 1U;
    prepared.first_managed = UINT32_MAX;
    prepared.last_managed = UINT32_MAX;
    LockSEG();
    err = _ChkSpace(info, sizeof(*info), MA_WRITE, getsvcenv());
    if (err != E_OK)
        goto out;
    err = __LockSpace(info, sizeof(*info));
    if (err != E_OK)
        goto out;
    for (page = 0U; page < I915_GPU_DMA_PAGES; page++) {
        if (PFAtoPFE((0x40000000U >> 12) + page) != NULL) {
            if (prepared.managed == 0U)
                prepared.first_managed = page;
            prepared.last_managed = page;
            prepared.managed++;
        }
        prepared.observed++;
    }
    memcpy(info, &prepared, sizeof(prepared));
    unpin = __UnlockSpace(info, sizeof(*info));
    err = unpin;
out:
    UnlockSEG();
    return err;
}

#if defined(I915_AMP_PDE_OBSERVE) && I915_AMP_PDE_OBSERVE
EXPORT ER _RefAmpCandidatePde2(UINT index, I915_AMP_PDE_INFO *info, VP caller)
{
    I915_AMP_PDE_INFO prepared;
    I915_DMA_CPU_PAGEINFO registers;
    uintptr_t output = (uintptr_t)info;
    PDE *active;
    UW lsid, root;
    INT sr;
    ER err, unpin;

    if (in_indp())
        return E_CTX;
    if (index >= 8U || info == NULL || (output & 3U) != 0U ||
        output > 0x100000000ULL - sizeof(*info) ||
        (output < 0xAA000000ULL && output + sizeof(*info) > 0xA8000000ULL))
        return E_PAR;
    err = _ChkMempart(info, caller);
    if (err != E_OK)
        return err;

    memset(&prepared, 0, sizeof(prepared));
    LockSEG();
    err = _ChkSpace(info, sizeof(*info), MA_WRITE, getsvcenv());
    if (err != E_OK)
        goto out;
    err = __LockSpace(info, sizeof(*info));
    if (err != E_OK)
        goto out;

    sr = SMP_SPIN_LOCKINT(&segmgr_spinlock)
    err = i915_dma_cpu_registers(&registers);
    if (err != E_OK)
        goto unlock;
    if (MInfo.pagesize != 4096U || UATB == NULL ||
        ((uintptr_t)UATB & 4095U) != 0U) {
        err = E_NOSPT;
        goto unlock;
    }
    lsid = CurrentLSID();
    if (lsid >= MaxLSID) {
        err = E_MACV;
        goto unlock;
    }
    active = GetUATB_lsid(lsid);
    root = (UW)(uintptr_t)active;
    if (active == NULL || (root & 4095U) != 0U ||
        MInfo.toPhysicalAddress(root) != root ||
        (registers.cr3 & 0xFFFFF000U) != root) {
        err = E_MACV;
        goto unlock;
    }
    prepared.version = 1U;
    prepared.virtual_address = 0xA8000000U + index * 0x400000U;
    prepared.logical_space = lsid;
    prepared.cr0 = registers.cr0;
    prepared.cr3 = registers.cr3;
    prepared.cr4 = registers.cr4;
    prepared.shared_pde = UATB[0x2A0U + index].w;
    prepared.active_pde = active[0x2A0U + index].w;
    err = E_OK;
unlock:
    SMP_SPIN_UNLOCKINT(&segmgr_spinlock, sr)
    if (err == E_OK)
        memcpy(info, &prepared, sizeof(prepared));
    unpin = __UnlockSpace(info, sizeof(*info));
    if (unpin != E_OK)
        err = unpin;
out:
    UnlockSEG();
    return err;
}
#endif

#if I915_AMP_PFE_OBSERVE
EXPORT ER _RefCandidatePfe2(UINT index, I915_DMA_PFE_INFO *info, VP caller)
{
    I915_DMA_PFE_INFO prepared;
    uintptr_t output = (uintptr_t)info;
    UINT page;
    ER err, unpin;

    if (in_indp())
        return E_CTX;
    if (index >= 8U || info == NULL || (output & 3U) != 0U ||
        output > 0x100000000ULL - sizeof(*info) ||
        (output < 0x42000000ULL && output + sizeof(*info) > 0x40000000ULL) ||
        (output < 0xAA000000ULL && output + sizeof(*info) > 0xA8000000ULL))
        return E_PAR;
    err = _ChkMempart(info, caller);
    if (err != E_OK)
        return err;

    memset(&prepared, 0, sizeof(prepared));
    prepared.version = 1U;
    prepared.first_managed = UINT32_MAX;
    prepared.last_managed = UINT32_MAX;
    LockSEG();
    err = _ChkSpace(info, sizeof(*info), MA_WRITE, getsvcenv());
    if (err != E_OK)
        goto out;
    err = __LockSpace(info, sizeof(*info));
    if (err != E_OK)
        goto out;
    if (MInfo.pagesize != 4096U) {
        err = E_NOSPT;
        goto unlock;
    }
    for (page = 0U; page < 1024U; page++) {
        UINT candidate_page = index * 1024U + page;
        if (PFAtoPFE((0x40000000U >> 12) + candidate_page) != NULL) {
            if (prepared.managed == 0U)
                prepared.first_managed = candidate_page;
            prepared.last_managed = candidate_page;
            prepared.managed++;
        }
        prepared.observed++;
    }
    memcpy(info, &prepared, sizeof(prepared));
    err = E_OK;
unlock:
    unpin = __UnlockSpace(info, sizeof(*info));
    if (unpin != E_OK)
        err = unpin;
out:
    UnlockSEG();
    return err;
}
#endif
