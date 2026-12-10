/*
 * Alder Lake-N BCS0 diagnostics: raw snapshot and bounded GT forcewake probe.
 * Include after i915_gpu_drv.c in the existing single-translation-unit build.
 * Private display-driver helpers are reused without modifying that driver.
 * Register addresses verified against Linux v6.6:
 * drivers/gpu/drm/i915/i915_reg.h, gt/intel_engine_regs.h, gt/intel_gt_regs.h.
 */

#ifndef I915_GPU_ENGINE_WITH_DISPLAY_DRIVER
#error "Include i915_gpu_engine.c after i915_gpu_drv.c; do not compile separately"
#endif

#include "i915_gpu_engine.h"

#define GPU_ENGINE_BCS_BASE 0x22000U
#define GPU_ENGINE_FORCEWAKE_GT 0xA188U
#define GPU_ENGINE_FORCEWAKE_ACK_GT 0x130044U
#define GPU_ENGINE_FORCEWAKE_BIT 1U
#define GPU_ENGINE_FORCEWAKE_MASK (GPU_ENGINE_FORCEWAKE_BIT << 16)
#define GPU_ENGINE_FORCEWAKE_TIMEOUT_MS 100U
#define GPU_ENGINE_GUC_STATUS 0xC000U
#define GPU_ENGINE_GUC_SCRATCH_BASE 0xC180U
#define GPU_ENGINE_GUC_SCRATCH_COUNT 16U

static int gpu_engine_forcewake_owned;
static int gpu_engine_3d_forcewake_pending;
static int gpu_engine_stop_owned;
static int gpu_engine_tlb_pending;
static int gpu_engine_reset_recovery;
static int gpu_engine_dma_mapping_retained;
#if GPU_TEST_3D_RCS_STORE_ENTRY
static void *gpu_engine_dma_mapping_alias;
static int gpu_engine_dma_mapping_verified;
#endif
static uint32_t gpu_engine_stop_original_mi;
static uint32_t gpu_engine_stop_original_mode;

static const struct {
    const char *name;
    uint32_t offset;
} gpu_engine_diag_registers[I915_GPU_ENGINE_DIAG_REG_COUNT] = {
    { "FORCEWAKE_ACK_GT", 0x130044U },
    { "FORCEWAKE_ACK_RENDER", 0x0D84U },
    { "BCS_RING_TAIL", GPU_ENGINE_BCS_BASE + 0x30U },
    { "BCS_RING_HEAD", GPU_ENGINE_BCS_BASE + 0x34U },
    { "BCS_RING_START", GPU_ENGINE_BCS_BASE + 0x38U },
    { "BCS_RING_CTL", GPU_ENGINE_BCS_BASE + 0x3CU },
    { "BCS_IPEHR", GPU_ENGINE_BCS_BASE + 0x68U },
    { "BCS_MI_MODE", GPU_ENGINE_BCS_BASE + 0x9CU },
    { "BCS_EXECLIST_STATUS_LO", GPU_ENGINE_BCS_BASE + 0x234U },
    { "BCS_EXECLIST_STATUS_HI", GPU_ENGINE_BCS_BASE + 0x238U },
    { "BCS_EXECLIST_CONTROL", GPU_ENGINE_BCS_BASE + 0x550U },
    { "GEN12_RING_FAULT", GPU_TEST_REG_GEN12_RING_FAULT }
};

static void gpu_engine_log_hex(const char *name, uint32_t value)
{
    static const char digits[] = "0123456789ABCDEF";
    char hex[11];
    uint32_t i;

    hex[0] = '0';
    hex[1] = 'x';
    for (i = 0U; i < 8U; i++)
        hex[2U + i] = digits[(value >> ((7U - i) * 4U)) & 15U];
    hex[10] = '\0';
    gpu_log("I915_ENGINE: ");
    gpu_log(name);
    gpu_log("=");
    gpu_log(hex);
    gpu_log("\r\n");
}

int i915_gpu_engine_snapshot(struct i915_gpu_engine_snapshot *snapshot)
{
    struct i915_gpu_engine_snapshot observed;
    uint32_t i;
    int unavailable = 0;
    int result;

    if (snapshot == NULL) {
        gpu_log("I915_ENGINE: ERROR: snapshot output required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_drv_lock();
    if (result != 0) {
        gpu_log("I915_ENGINE: ERROR: driver lock unavailable\r\n");
        return result;
    }
    if (!gpu_device_ready || gpu_device.bar0_virt == NULL) {
        gpu_log("I915_ENGINE: ERROR: initialize display driver first\r\n");
        i915_gpu_drv_unlock();
        return I915_GPU_ENGINE_ERR_STATE;
    }
    if (gpu_device.vendor_id != GPU_TEST_VENDOR_INTEL ||
        gpu_device.device_id != GPU_TEST_DEVICE_ADL_N) {
        gpu_log("I915_ENGINE: ERROR: diagnostics limited to Intel 8086:46D2\r\n");
        i915_gpu_drv_unlock();
        return I915_GPU_ENGINE_ERR_DEVICE;
    }
    observed.vendor_id = gpu_device.vendor_id;
    observed.device_id = gpu_device.device_id;
    observed.bcs_mmio_base = GPU_ENGINE_BCS_BASE;
    observed.display_started = (uint32_t)gpu_display_started;
    observed.aperture_wc = (uint32_t)gpu_aperture_wc;
    observed.register_count = I915_GPU_ENGINE_DIAG_REG_COUNT;
    for (i = 0U; i < I915_GPU_ENGINE_DIAG_REG_COUNT; i++) {
        observed.registers[i].offset = gpu_engine_diag_registers[i].offset;
        observed.registers[i].value =
            gpu_test_read_reg(&gpu_device, observed.registers[i].offset);
        if (observed.registers[i].value == UINT32_MAX)
            unavailable = 1;
    }
    *snapshot = observed;
    i915_gpu_drv_unlock();
    if (unavailable) {
        gpu_log("I915_ENGINE: ERROR: all-ones register observed; "
                "MMIO/power state unresolved\r\n");
        return I915_GPU_ENGINE_ERR_MMIO;
    }
    return 0;
}

static void gpu_engine_log_snapshot(
    const struct i915_gpu_engine_snapshot *snapshot)
{
    uint32_t i;

    gpu_engine_log_hex("vendor", snapshot->vendor_id);
    gpu_engine_log_hex("device", snapshot->device_id);
    gpu_engine_log_hex("BCS_MMIO_BASE", snapshot->bcs_mmio_base);
    gpu_engine_log_hex("display_started", snapshot->display_started);
    gpu_engine_log_hex("aperture_wc", snapshot->aperture_wc);
    for (i = 0U; i < snapshot->register_count; i++) {
        gpu_engine_log_hex("offset", snapshot->registers[i].offset);
        gpu_engine_log_hex(gpu_engine_diag_registers[i].name,
                           snapshot->registers[i].value);
    }
}

int i915_gpu_engine_diagnose(void)
{
    struct i915_gpu_engine_snapshot snapshot = {0};
    int result;

    gpu_log("I915_ENGINE: read-only BCS0 snapshot; no forcewake acquired\r\n");
    result = i915_gpu_engine_snapshot(&snapshot);
    if (result != 0 && result != I915_GPU_ENGINE_ERR_MMIO)
        return result;
    gpu_engine_log_snapshot(&snapshot);
    gpu_log("I915_ENGINE: power-gated reads may be zero, stale or unavailable; "
            "snapshot does not establish engine readiness\r\n");
    gpu_log("I915_ENGINE: GPU copy submission is NOT IMPLEMENTED in phase 1\r\n");
    return result;
}

static int gpu_engine_wait_gt_ack(uint32_t expected)
{
    SYSTIM start, now;
    uint32_t attempts;

    if (tk_get_tim(&start) < E_OK) {
        gpu_log("I915_ENGINE: ERROR: forcewake timer unavailable\r\n");
        return I915_GPU_ENGINE_ERR_OS;
    }
    for (attempts = 0U; attempts <= GPU_ENGINE_FORCEWAKE_TIMEOUT_MS;
         attempts++) {
        uint32_t ack = gpu_test_read_reg(&gpu_device,
                                        GPU_ENGINE_FORCEWAKE_ACK_GT);
        if (ack == UINT32_MAX) {
            gpu_log("I915_ENGINE: ERROR: forcewake ACK MMIO unavailable\r\n");
            return I915_GPU_ENGINE_ERR_MMIO;
        }
        if ((ack & GPU_ENGINE_FORCEWAKE_BIT) == expected)
            return 0;
        if (tk_get_tim(&now) < E_OK) {
            gpu_log("I915_ENGINE: ERROR: forcewake time query failed\r\n");
            return I915_GPU_ENGINE_ERR_OS;
        }
        if ((uint32_t)now.lo - (uint32_t)start.lo >=
            GPU_ENGINE_FORCEWAKE_TIMEOUT_MS ||
            attempts == GPU_ENGINE_FORCEWAKE_TIMEOUT_MS) {
            gpu_engine_log_hex("timeout expected ACK bit", expected);
            gpu_engine_log_hex("timeout ACK", ack);
            gpu_log("I915_ENGINE: ERROR: forcewake ACK timeout\r\n");
            return I915_GPU_ENGINE_ERR_TIMEOUT;
        }
        if (tk_dly_tsk(1) < E_OK) {
            gpu_log("I915_ENGINE: ERROR: forcewake delay failed\r\n");
            return I915_GPU_ENGINE_ERR_OS;
        }
    }
    return I915_GPU_ENGINE_ERR_TIMEOUT;
}

static int gpu_engine_release_gt(void)
{
    uint32_t request;
    int result;

    if (!gpu_engine_forcewake_owned)
        return 0;
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_FORCEWAKE_GT,
                       GPU_ENGINE_FORCEWAKE_MASK);
    request = gpu_test_read_reg(&gpu_device, GPU_ENGINE_FORCEWAKE_GT);
    gpu_engine_log_hex("GT request after release", request);
    if (request == UINT32_MAX || (request & GPU_ENGINE_FORCEWAKE_BIT)) {
        gpu_log("I915_ENGINE: ERROR: GT release write did not clear request; "
                "ownership retained\r\n");
        return I915_GPU_ENGINE_ERR_MMIO;
    }
    result = gpu_engine_wait_gt_ack(0U);
    if (result != 0) {
        gpu_log("I915_ENGINE: ERROR: GT release ACK not confirmed; "
                "ownership retained\r\n");
        return result;
    }
    gpu_engine_forcewake_owned = 0;
    gpu_log("I915_ENGINE: GT forcewake released; ACK bit 0 cleared\r\n");
    return 0;
}

    static const char *gpu_engine_block_names[I915_GPU_ENGINE_MEMORY_BLOCKS] = {
        "status page", "logical context capacity", "ring",
        "batch", "copy source", "copy destination"
    };

    static int gpu_engine_ranges_overlap(uint64_t a, uint64_t bytes,
                                         uint64_t b, uint64_t other_bytes)
    {
        return a < b + other_bytes && b < a + bytes;
    }

    int i915_gpu_engine_plan_memory(uint64_t stolen_phys,
                                    uint32_t aperture_offset,
                                    uint32_t reserved_bytes,
                                    uint32_t context_bytes,
                                    struct i915_gpu_engine_memory_plan *plan)
    {
        struct i915_gpu_engine_memory_plan candidate;
        uint32_t sizes[I915_GPU_ENGINE_MEMORY_BLOCKS];
        uint32_t used = GPU_TEST_PAGE_SIZE; /* leading guard, never mapped */
        uint32_t i;
        int result;

        if (plan == NULL || reserved_bytes < 2U * GPU_TEST_PAGE_SIZE ||
            context_bytes < GPU_TEST_PAGE_SIZE ||
            ((stolen_phys | aperture_offset | reserved_bytes | context_bytes) &
             (GPU_TEST_PAGE_SIZE - 1U)) != 0U ||
            stolen_phys > UINT64_MAX - reserved_bytes ||
            (uint64_t)aperture_offset + reserved_bytes > 0x10000000ULL) {
            gpu_log("I915_ENGINE: ERROR: invalid page-aligned memory plan/range\r\n");
            return I915_GPU_ENGINE_ERR_PARAM;
        }
        result = i915_gpu_drv_lock();
        if (result != 0) {
            gpu_log("I915_ENGINE: ERROR: memory planner lock failed\r\n");
            return result;
        }
        if (!gpu_device_ready || gpu_device.device_id != GPU_TEST_DEVICE_ADL_N) {
            gpu_log("I915_ENGINE: ERROR: memory planner requires initialized ADL-N\r\n");
            i915_gpu_drv_unlock();
            return I915_GPU_ENGINE_ERR_STATE;
        }
        for (i = 0U; i < GPU_BUFFER_COUNT; i++) {
            if (gpu_engine_ranges_overlap(stolen_phys, reserved_bytes,
                                          gpu_surface_phys[i], GPU_TEST_FB_BYTES) ||
                gpu_engine_ranges_overlap(aperture_offset, reserved_bytes,
                                          gpu_surface_offsets[i], GPU_TEST_FB_BYTES)) {
                gpu_log("I915_ENGINE: ERROR: engine reservation overlaps scanout\r\n");
                i915_gpu_drv_unlock();
                return I915_GPU_ENGINE_ERR_PARAM;
            }
        }
        i915_gpu_drv_unlock();
        sizes[0] = 4096U;
        sizes[1] = context_bytes;
        sizes[2] = 16384U;
        sizes[3] = 4096U;
        sizes[4] = reserved_bytes >= I915_GPU_ENGINE_FRAME_RESERVATION_BYTES ?
            I915_GPU_ENGINE_FRAME_BYTES : 65536U;
        sizes[5] = reserved_bytes >= I915_GPU_ENGINE_FRAME_RESERVATION_BYTES ?
            I915_GPU_ENGINE_FRAME_BYTES : 65536U;
        candidate.stolen_phys = stolen_phys;
        candidate.aperture_offset = aperture_offset;
        candidate.reserved_bytes = reserved_bytes;
        for (i = 0U; i < I915_GPU_ENGINE_MEMORY_BLOCKS; i++) {
            /* Reserve an unmapped guard after each block, including the last. */
            if (used > reserved_bytes - GPU_TEST_PAGE_SIZE ||
                sizes[i] > reserved_bytes - GPU_TEST_PAGE_SIZE - used) {
                gpu_log("I915_ENGINE: ERROR: engine reservation too small\r\n");
                return I915_GPU_ENGINE_ERR_PARAM;
            }
            candidate.blocks[i].offset = used;
            candidate.blocks[i].bytes = sizes[i];
            used += sizes[i] + GPU_TEST_PAGE_SIZE;
        }
        *plan = candidate;
        return 0;
    }

    int i915_gpu_engine_plan_dma_memory(uint32_t aperture_offset,
                                        uint32_t context_bytes,
                                        struct i915_gpu_engine_memory_plan *plan)
    {
        struct i915_gpu_engine_memory_plan candidate;
        uint32_t sizes[I915_GPU_ENGINE_MEMORY_BLOCKS];
        uint32_t used = GPU_TEST_PAGE_SIZE; /* leading guard, never mapped */
        uint32_t reserved_bytes = I915_GPU_ENGINE_ACRN_DMA_BYTES;
        uint32_t i;

        if (plan == NULL || context_bytes < GPU_TEST_PAGE_SIZE ||
            ((aperture_offset | context_bytes) & (GPU_TEST_PAGE_SIZE - 1U)) != 0U) {
            gpu_log("I915_ENGINE: ERROR: invalid DMA memory plan parameters\r\n");
            return I915_GPU_ENGINE_ERR_PARAM;
        }
        sizes[0] = 4096U;
        sizes[1] = context_bytes;
        sizes[2] = 16384U;
        sizes[3] = 4096U;
        sizes[4] = I915_GPU_ENGINE_FRAME_BYTES;
#if I915_GPU_TEXTURE_DEPTH_TEST
        sizes[5] = 2U * 1024U * 1024U * 4U + 2U * GPU_TEST_PAGE_SIZE;
#if I915_GPU_TEXTURE_MESH_TEST
        sizes[5] += 2U * I915_GPU_TEXTURE_MESH_BUFFER_PAGES * GPU_TEST_PAGE_SIZE;
#endif
#elif I915_GPU_TEXTURE_1024_TEST
        sizes[5] = 1024U * 1024U * 4U + GPU_TEST_PAGE_SIZE;
#else
        sizes[5] = I915_GPU_ENGINE_FRAME_BYTES;
#endif
        candidate.stolen_phys = I915_GPU_ENGINE_ACRN_DMA_BASE;
        candidate.aperture_offset = aperture_offset;
        candidate.reserved_bytes = reserved_bytes;
        for (i = 0U; i < I915_GPU_ENGINE_MEMORY_BLOCKS; i++) {
            if (used > reserved_bytes - GPU_TEST_PAGE_SIZE ||
                sizes[i] > reserved_bytes - GPU_TEST_PAGE_SIZE - used) {
                gpu_log("I915_ENGINE: ERROR: DMA reservation too small\r\n");
                return I915_GPU_ENGINE_ERR_PARAM;
            }
            candidate.blocks[i].offset = used;
            candidate.blocks[i].bytes = sizes[i];
            used += sizes[i] + GPU_TEST_PAGE_SIZE;
        }
        *plan = candidate;
        return 0;
    }

static int gpu_engine_stolen_bounds(uint64_t *base, uint64_t *bytes,
                                    uint64_t *usable_end);

#define GPU_ENGINE_OBSERVED_DSM_BYTES 0x03800000U
#define GPU_ENGINE_GGTT_PAGE_COUNT 0x00100000U
struct gpu_engine_stolen_reference_map {
    uint64_t base;
    uint64_t bytes;
    uint64_t usable_end;
    uint8_t referenced[GPU_ENGINE_OBSERVED_DSM_BYTES / GPU_TEST_PAGE_SIZE / 8U];
};

static int gpu_engine_reference_scan_ready(void)
{
    uint32_t ggc = gpu_pci_read32(gpu_device.bus, gpu_device.device,
                                 gpu_device.function, 0x50U);

    if (ggc == UINT32_MAX || ((ggc >> 6) & 3U) != 3U) {
        gpu_log("I915_ENGINE: ERROR: full GGTT scan requires confirmed "
                "8 MiB GGC table size\r\n");
        return ggc == UINT32_MAX ? I915_GPU_ENGINE_ERR_MMIO :
            I915_GPU_ENGINE_ERR_STATE;
    }
    return 0;
}

static void gpu_engine_report_zero_aperture_run(uint32_t start, uint32_t pages,
                                                uint32_t *count)
{
    if (pages < I915_GPU_ENGINE_FRAME_RESERVATION_BYTES / GPU_TEST_PAGE_SIZE)
        return;
    if (*count < 16U) {
        gpu_engine_log_hex("zero GGTT span index", *count);
        gpu_engine_log_hex("zero GGTT span start", start * GPU_TEST_PAGE_SIZE);
        gpu_engine_log_hex("zero GGTT span bytes", pages * GPU_TEST_PAGE_SIZE);
    }
    (*count)++;
}

static int gpu_engine_scan_references(
    const struct i915_gpu_engine_memory_plan *plan, uint32_t *external_count,
    struct gpu_engine_stolen_reference_map *map, uint32_t *empty_aperture_count,
    uint32_t *target_zero_pages)
{
    uint32_t page, aliases = 0U, external_aliases = 0U;
    uint32_t empty_runs = 0U, empty_run_pages = 0U, empty_run_start = 0U;
    uint32_t zero_pages = 0U;
    int result = gpu_engine_reference_scan_ready();

    if (result != 0)
        return result;
    gpu_log("I915_ENGINE: scanning full 8 MiB GGTT table for candidate "
            "physical references; no writes\r\n");
    /* Includes the full 4 GiB GGTT address space, not only CPU aperture. */
    for (page = 0U; page < GPU_ENGINE_GGTT_PAGE_COUNT; page++) {
        uint32_t offset = GPU_TEST_GGTT_PTE_OFFSET + page * 8U;
        uint32_t lo = gpu_test_read_reg(&gpu_device, offset);
        uint32_t hi = gpu_test_read_reg(&gpu_device, offset + 4U);
        uint64_t pte = ((uint64_t)hi << 32) | lo;
        uint64_t physical = (((uint64_t)hi << 32) | lo) &
            0x00003FFFFFFFF000ULL;
        uint64_t aperture = (uint64_t)page * GPU_TEST_PAGE_SIZE;
        if (lo == UINT32_MAX || hi == UINT32_MAX) {
            gpu_engine_log_hex("alias scan unavailable page", page);
            gpu_log("I915_ENGINE: ERROR: full GGTT reference scan incomplete\r\n");
            return I915_GPU_ENGINE_ERR_MMIO;
        }
        if (aperture >= plan->aperture_offset &&
            aperture < (uint64_t)plan->aperture_offset + plan->reserved_bytes &&
            pte == 0ULL)
            zero_pages++;
        {
            int reserved_aperture =
                (aperture >= plan->aperture_offset &&
                 aperture < (uint64_t)plan->aperture_offset + plan->reserved_bytes);
            uint32_t buffer;
            for (buffer = 0U; !reserved_aperture && buffer < GPU_BUFFER_COUNT; buffer++)
                reserved_aperture = aperture >= gpu_surface_offsets[buffer] &&
                    aperture < (uint64_t)gpu_surface_offsets[buffer] + GPU_TEST_FB_BYTES;
            if (pte == 0ULL && !reserved_aperture) {
                if (empty_run_pages == 0U)
                    empty_run_start = page;
                empty_run_pages++;
            } else {
                gpu_engine_report_zero_aperture_run(empty_run_start,
                                                    empty_run_pages, &empty_runs);
                empty_run_pages = 0U;
            }
        }
        if (map != NULL && (lo & GPU_TEST_PTE_VALID) && !(lo & 2U) &&
            physical >= map->base && physical < map->base + map->bytes) {
            uint32_t index = (uint32_t)((physical - map->base) / GPU_TEST_PAGE_SIZE);
            map->referenced[index / 8U] |= (uint8_t)(1U << (index & 7U));
        }
        if ((lo & GPU_TEST_PTE_VALID) && !(lo & 2U) &&
            physical >= plan->stolen_phys &&
            physical < plan->stolen_phys + plan->reserved_bytes) {
            aliases++;
            if (aperture < plan->aperture_offset ||
                aperture >= (uint64_t)plan->aperture_offset + plan->reserved_bytes) {
                if (external_aliases == 0U) {
                    gpu_engine_log_hex("first external reference aperture",
                                       (uint32_t)aperture);
                    gpu_engine_log_hex("first external reference physical low",
                                       (uint32_t)physical);
                }
                if (external_aliases < 32U) {
                    gpu_engine_log_hex("external reference index", external_aliases);
                    gpu_engine_log_hex("external reference aperture", (uint32_t)aperture);
                    gpu_engine_log_hex("external reference physical high",
                                       (uint32_t)(physical >> 32));
                    gpu_engine_log_hex("external reference physical low",
                                       (uint32_t)physical);
                    gpu_engine_log_hex("external reference raw PTE high", hi);
                    gpu_engine_log_hex("external reference raw PTE low", lo);
                }
                external_aliases++;
            }
        }
        if ((page & 4095U) == 4095U && page != 0xFFFFFU &&
            tk_dly_tsk(1) < E_OK) {
            gpu_log("I915_ENGINE: ERROR: GGTT reference scan yield failed\r\n");
            return I915_GPU_ENGINE_ERR_OS;
        }
    }
    gpu_engine_report_zero_aperture_run(empty_run_start, empty_run_pages,
                                        &empty_runs);
    gpu_engine_log_hex("candidate physical GGTT reference count", aliases);
    gpu_engine_log_hex("candidate external GGTT reference count", external_aliases);
    gpu_engine_log_hex("external reference details omitted count",
                       external_aliases > 32U ? external_aliases - 32U : 0U);
    if (external_aliases != 0U)
        gpu_log("I915_ENGINE: WARNING: candidate physical memory has GGTT "
                "references outside candidate aperture; do not claim\r\n");
    gpu_log("I915_ENGINE: full GGTT reference scan OBSERVED; non-atomic "
            "reads, non-GGTT users/internal exclusions NOT VERIFIED\r\n");
    *external_count = external_aliases;
    gpu_engine_log_hex("zero GGTT spans at least 8 MiB count", empty_runs);
    gpu_engine_log_hex("zero GGTT span details omitted count",
                       empty_runs > 16U ? empty_runs - 16U : 0U);
    gpu_log("I915_ENGINE: zero PTE aperture spans are observations only; "
            "not a claim of exclusive ownership\r\n");
    *empty_aperture_count = empty_runs;
    *target_zero_pages = zero_pages;
    return 0;
}

static void gpu_engine_report_unreferenced_spans(
    const struct gpu_engine_stolen_reference_map *map)
{
    uint32_t page, run_pages = 0U, spans = 0U;
    uint32_t pages = (uint32_t)(map->bytes / GPU_TEST_PAGE_SIZE);
    uint64_t run_start = 0ULL;

    for (page = 0U; page <= pages; page++) {
        uint64_t physical = map->base + (uint64_t)page * GPU_TEST_PAGE_SIZE;
        int excluded = page == pages || page == 0U || physical >= map->usable_end;
        uint32_t buffer;
        if (!excluded)
            excluded = (map->referenced[page / 8U] & (1U << (page & 7U))) != 0U;
        for (buffer = 0U; !excluded && buffer < GPU_BUFFER_COUNT; buffer++)
            excluded = gpu_engine_ranges_overlap(physical, GPU_TEST_PAGE_SIZE,
                gpu_surface_phys[buffer], GPU_TEST_FB_BYTES);
        if (!excluded) {
            if (run_pages == 0U)
                run_start = physical;
            run_pages++;
        } else {
            if (run_pages >= I915_GPU_ENGINE_FRAME_RESERVATION_BYTES / GPU_TEST_PAGE_SIZE) {
                gpu_engine_log_hex("unreferenced span index", spans++);
                gpu_engine_log_hex("unreferenced span physical start high",
                                   (uint32_t)(run_start >> 32));
                gpu_engine_log_hex("unreferenced span physical start low",
                                   (uint32_t)run_start);
                gpu_engine_log_hex("unreferenced span physical end high",
                                   (uint32_t)(physical >> 32));
                gpu_engine_log_hex("unreferenced span physical end low",
                                   (uint32_t)physical);
                gpu_engine_log_hex("unreferenced span bytes", run_pages * GPU_TEST_PAGE_SIZE);
            }
            run_pages = 0U;
        }
    }
    gpu_engine_log_hex("unreferenced spans at least 8 MiB count", spans);
    gpu_log("I915_ENGINE: DSM spans OBSERVED ONLY; first page/display/reserved "
            "tail excluded, OpRegion/firmware/non-GGTT users NOT VERIFIED; "
            "no selection/claim/mapping\r\n");
}

    int i915_gpu_engine_diagnose_memory(void)
    {
        static struct gpu_engine_stolen_reference_map references;
        struct i915_gpu_engine_memory_plan plan;
        uint32_t i, page, valid = 0U, unavailable = 0U;
        uint32_t external_aliases, empty_apertures, target_zero_pages;
        int result;

        /* Candidate only. The host must reserve these ranges before use. */
        result = i915_gpu_engine_plan_memory(0x6E000000ULL, 0x02000000U,
                                             I915_GPU_ENGINE_FRAME_RESERVATION_BYTES,
                                             65536U, &plan);
        if (result != 0)
            return result;
        result = i915_gpu_drv_lock();
        if (result != 0) {
            gpu_log("I915_ENGINE: ERROR: GGTT observation lock failed\r\n");
            return result;
        }
        if (!gpu_device_ready || gpu_device.bar0_virt == NULL ||
            gpu_display_started) {
            gpu_log("I915_ENGINE: ERROR: memory observation requires initialized "
                    "driver before display start\r\n");
            i915_gpu_drv_unlock();
            return I915_GPU_ENGINE_ERR_STATE;
        }
        result = gpu_engine_reference_scan_ready();
        if (result != 0) {
            i915_gpu_drv_unlock();
            return result;
        }
        result = gpu_engine_stolen_bounds(&references.base, &references.bytes,
                                          &references.usable_end);
        if (result != 0) {
            i915_gpu_drv_unlock();
            return result;
        }
        if (references.bytes != GPU_ENGINE_OBSERVED_DSM_BYTES) {
            gpu_log("I915_ENGINE: ERROR: DSM reference bitmap requires "
                    "confirmed 56 MiB machine layout\r\n");
            i915_gpu_drv_unlock();
            return I915_GPU_ENGINE_ERR_STATE;
        }
        for (i = 0U; i < sizeof(references.referenced); i++)
            references.referenced[i] = 0U;
        gpu_log("I915_ENGINE: phase 3 CANDIDATE ONLY; ownership NOT VERIFIED\r\n");
        gpu_engine_log_hex("candidate stolen physical high",
                           (uint32_t)(plan.stolen_phys >> 32));
        gpu_engine_log_hex("candidate stolen physical low", (uint32_t)plan.stolen_phys);
        gpu_engine_log_hex("candidate GGTT aperture", plan.aperture_offset);
        gpu_engine_log_hex("reservation capacity", plan.reserved_bytes);
        {
            uint32_t lo = gpu_test_read_reg(&gpu_device, 0x1082C0U);
            uint32_t hi = gpu_test_read_reg(&gpu_device, 0x1082C4U);
            uint64_t raw = ((uint64_t)hi << 32) | lo;
            uint64_t base = raw & 0xFFFFFFFFFFF00000ULL;
            uint32_t bytes = 0x00100000U << ((lo >> 7) & 3U);

            gpu_engine_log_hex("STOLEN_RESERVED low", lo);
            gpu_engine_log_hex("STOLEN_RESERVED high", hi);
            if (lo == UINT32_MAX || hi == UINT32_MAX) {
                gpu_log("I915_ENGINE: ERROR: hardware reservation read unavailable\r\n");
                i915_gpu_drv_unlock();
                return I915_GPU_ENGINE_ERR_MMIO;
            }
            gpu_engine_log_hex("hardware reserved base high", (uint32_t)(base >> 32));
            gpu_engine_log_hex("hardware reserved base low", (uint32_t)base);
            gpu_engine_log_hex("hardware reserved size", bytes);
            if (base < 0x6C800000ULL || base >= 0x70000000ULL ||
                bytes > 0x70000000ULL - base) {
                gpu_log("I915_ENGINE: ERROR: reservation does not fit observed "
                        "machine DSM; candidate ownership unresolved\r\n");
                i915_gpu_drv_unlock();
                return I915_GPU_ENGINE_ERR_STATE;
            }
            if (gpu_engine_ranges_overlap(plan.stolen_phys, plan.reserved_bytes,
                                          base, bytes)) {
                gpu_log("I915_ENGINE: ERROR: candidate overlaps hardware reservation\r\n");
                i915_gpu_drv_unlock();
                return I915_GPU_ENGINE_ERR_PARAM;
            }
            gpu_log("I915_ENGINE: candidate outside reported hardware reservation; "
                    "software ownership still NOT VERIFIED\r\n");
        }
        for (i = 0U; i < I915_GPU_ENGINE_MEMORY_BLOCKS; i++) {
            gpu_log("I915_ENGINE: block ");
            gpu_log(gpu_engine_block_names[i]);
            gpu_log("\r\n");
            gpu_engine_log_hex("relative offset", plan.blocks[i].offset);
            gpu_engine_log_hex("capacity bytes", plan.blocks[i].bytes);
        }
        for (page = 0U; page < plan.reserved_bytes / GPU_TEST_PAGE_SIZE; page++) {
            uint32_t offset = GPU_TEST_GGTT_PTE_OFFSET +
                (plan.aperture_offset / GPU_TEST_PAGE_SIZE + page) * 8U;
            uint32_t lo = gpu_test_read_reg(&gpu_device, offset);
            uint32_t hi = gpu_test_read_reg(&gpu_device, offset + 4U);
            if (lo == UINT32_MAX || hi == UINT32_MAX) unavailable++;
            else if (lo & GPU_TEST_PTE_VALID) valid++;
            if (page == 0U) {
                gpu_engine_log_hex("candidate first PTE low", lo);
                gpu_engine_log_hex("candidate first PTE high", hi);
            }
        }
        gpu_engine_log_hex("candidate valid PTE count", valid);
        gpu_engine_log_hex("candidate unavailable PTE count", unavailable);
        if (unavailable != 0U) {
            gpu_log("I915_ENGINE: ERROR: candidate GGTT observation incomplete\r\n");
            i915_gpu_drv_unlock();
            return I915_GPU_ENGINE_ERR_MMIO;
        }
        result = gpu_engine_scan_references(&plan, &external_aliases,
                                            &references, &empty_apertures,
                                            &target_zero_pages);
        if (result == 0) {
            uint64_t base, bytes, usable_end;
            result = gpu_engine_stolen_bounds(&base, &bytes, &usable_end);
            if (result == 0 && (base != references.base || bytes != references.bytes ||
                                usable_end != references.usable_end)) {
                gpu_log("I915_ENGINE: ERROR: DSM bounds changed during reference scan\r\n");
                result = I915_GPU_ENGINE_ERR_STATE;
            }
            if (result == 0) {
                gpu_engine_report_unreferenced_spans(&references);
                gpu_engine_log_hex("candidate aperture zero PTE pages",
                                   target_zero_pages);
            }
        }
        i915_gpu_drv_unlock();
        if (result != 0)
            return result;
        gpu_log("I915_ENGINE: valid PTEs may be scratch or owned; "
                "invalid PTEs do NOT establish free memory\r\n");
        gpu_log("I915_ENGINE: context image NOT BUILT; no mapping/allocation/"
                "memory writes/submission performed\r\n");
        return 0;
    }

int i915_gpu_engine_build_mocs(uint32_t vendor, uint32_t device,
    struct i915_gpu_engine_mocs_image *image)
{
    struct i915_gpu_engine_mocs_image prepared = {0};
    uint32_t l3[I915_GPU_ENGINE_MOCS_ENTRIES];
    uint32_t i;

    if (image == NULL) {
        gpu_log("I915_ENGINE: ERROR: MOCS image output required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (vendor != GPU_TEST_VENDOR_INTEL || device != GPU_TEST_DEVICE_ADL_N) {
        gpu_log("I915_ENGINE: ERROR: MOCS image limited to 8086:46D2\r\n");
        return I915_GPU_ENGINE_ERR_DEVICE;
    }
    prepared.uncached_index = 3U;
    prepared.unused_index = 2U;
    /* ADL-P/N Gen12 encoding: LLC target=4, UC=1, WB=3,
     * LRU age in bits 5:4, L3 UC=0x10 and WB=0x30. */
    for (i = 0U; i < I915_GPU_ENGINE_MOCS_ENTRIES; i++) {
        prepared.global[i] = 0x37U;
        l3[i] = 0x30U;
    }
    prepared.global[3] = prepared.global[4] = 5U;
    l3[3] = l3[5] = 0x10U;
    for (i = 6U; i <= 15U; i++) {
        uint32_t age = i <= 9U ? (i - 6U) / 2U + 1U :
                       (i <= 11U ? 3U : (i - 12U) / 2U + 1U);
        prepared.global[i] = 7U | (age << 4) | (i >= 10U ? 0x40U : 0U);
        l3[i] = (i & 1U) ? 0x30U : 0x10U;
    }
    prepared.global[16] = prepared.global[17] = 0x4005U;
    l3[16] = 0x10U;
    prepared.global[18] = 0x60037U;
    for (i = 19U; i <= 23U; i++) {
        uint32_t skip = i == 19U || i == 23U ? 7U :
                        (i == 21U ? 1U : 3U);
        prepared.global[i] = 0x37U | (skip << 8) | (i >= 22U ? 0x80U : 0U);
    }
    prepared.global[49] = prepared.global[51] = prepared.global[61] = 5U;
    l3[50] = l3[51] = l3[60] = l3[62] = l3[63] = 0x10U;
    for (i = 0U; i < I915_GPU_ENGINE_L3_DWORDS; i++)
        prepared.l3[i] = l3[2U * i] | (l3[2U * i + 1U] << 16);
    *image = prepared;
    return 0;
}

static uint32_t gpu_engine_mocs_offset(uint32_t index)
{
    return index < I915_GPU_ENGINE_MOCS_ENTRIES ?
        0x4000U + index * 4U :
        0xB020U + (index - I915_GPU_ENGINE_MOCS_ENTRIES) * 4U;
}

static int gpu_engine_mocs_error(struct i915_gpu_engine_mocs_transaction *tx,
    int error, const char *message)
{
    tx->io.log(tx->io.context, message);
    return error;
}

static int gpu_engine_mocs_ready(struct i915_gpu_engine_mocs_transaction *tx)
{
    int result = tx->io.ready(tx->io.context, tx->generation);
    if (result != 0)
        return gpu_engine_mocs_error(tx, result,
            "I915_ENGINE: ERROR: MOCS lifetime/ownership/forcewake not ready\r\n");
    return 0;
}

static int gpu_engine_mocs_sync(struct i915_gpu_engine_mocs_transaction *tx)
{
    int result = tx->io.sync(tx->io.context);
    if (result != 0)
        return gpu_engine_mocs_error(tx, result,
            "I915_ENGINE: ERROR: MOCS synchronization failed\r\n");
    return 0;
}

static int gpu_engine_mocs_read(struct i915_gpu_engine_mocs_transaction *tx,
    uint32_t index, uint32_t *value)
{
    int result = tx->io.read(tx->io.context,
        gpu_engine_mocs_offset(index), value);
    if (result != 0)
        return gpu_engine_mocs_error(tx, result,
            "I915_ENGINE: ERROR: MOCS read failed\r\n");
    return 0;
}

static int gpu_engine_mocs_compare(struct i915_gpu_engine_mocs_transaction *tx,
    int restoring, const uint32_t *expected)
{
    uint32_t i, value;
    int result;

    for (i = 0U; i < I915_GPU_ENGINE_MOCS_REGISTERS; i++) {
        result = gpu_engine_mocs_read(tx, i, &value);
        if (result != 0)
            return result;
        if (value != expected[i] &&
            !(restoring && i < tx->attempted_registers &&
              value == tx->target[i]))
            return gpu_engine_mocs_error(tx,
                restoring ? I915_GPU_ENGINE_ERR_BUSY : I915_GPU_ENGINE_ERR_MMIO,
                "I915_ENGINE: ERROR: MOCS comparison mismatch; no overwrite\r\n");
    }
    return 0;
}

int i915_gpu_engine_mocs_prepare(
    struct i915_gpu_engine_mocs_transaction *tx,
    const struct i915_gpu_engine_mocs_io *io,
    uint32_t vendor, uint32_t device, uint64_t generation)
{
    struct i915_gpu_engine_mocs_transaction prepared = {0};
    struct i915_gpu_engine_mocs_image image;
    uint32_t i;
    int result;

    if (tx == NULL || io == NULL || generation == 0ULL ||
        io->ready == NULL || io->read == NULL || io->write == NULL ||
        io->sync == NULL || io->log == NULL) {
        gpu_log("I915_ENGINE: ERROR: invalid MOCS transaction arguments\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (tx->state != I915_GPU_ENGINE_TX_EMPTY &&
        tx->state != I915_GPU_ENGINE_TX_RESTORED) {
        io->log(io->context,
            "I915_ENGINE: ERROR: MOCS transaction already retained\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    result = i915_gpu_engine_build_mocs(vendor, device, &image);
    if (result != 0)
        return result;
    prepared.io = *io;
    prepared.generation = generation;
    result = gpu_engine_mocs_ready(&prepared);
    if (result != 0)
        return result;
    result = gpu_engine_mocs_sync(&prepared);
    if (result != 0)
        return result;
    for (i = 0U; i < I915_GPU_ENGINE_MOCS_REGISTERS; i++) {
        prepared.target[i] = i < I915_GPU_ENGINE_MOCS_ENTRIES ?
            image.global[i] : image.l3[i - I915_GPU_ENGINE_MOCS_ENTRIES];
        result = gpu_engine_mocs_read(&prepared, i, &prepared.original[i]);
        if (result != 0)
            return result;
    }
    result = gpu_engine_mocs_compare(&prepared, 0, prepared.original);
    if (result != 0)
        return result;
    prepared.state = I915_GPU_ENGINE_TX_PREPARED;
    *tx = prepared;
    return 0;
}

int i915_gpu_engine_mocs_apply(struct i915_gpu_engine_mocs_transaction *tx)
{
    uint32_t i, value;
    int result;

    if (tx == NULL || tx->state != I915_GPU_ENGINE_TX_PREPARED) {
        gpu_log("I915_ENGINE: ERROR: MOCS apply requires prepared transaction\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    result = gpu_engine_mocs_ready(tx);
    if (result != 0)
        return result;
    result = gpu_engine_mocs_sync(tx);
    if (result != 0)
        return result;
    result = gpu_engine_mocs_compare(tx, 0, tx->original);
    if (result != 0)
        return result;
    for (i = 0U; i < I915_GPU_ENGINE_MOCS_REGISTERS; i++) {
        result = gpu_engine_mocs_read(tx, i, &value);
        if (result != 0)
            return result;
        if (value != tx->original[i])
            return gpu_engine_mocs_error(tx, I915_GPU_ENGINE_ERR_BUSY,
                "I915_ENGINE: ERROR: MOCS changed before write\r\n");
        tx->state = I915_GPU_ENGINE_TX_RECOVERY;
        tx->attempted_registers = i + 1U;
        result = tx->io.write(tx->io.context, gpu_engine_mocs_offset(i),
            tx->target[i]);
        if (result != 0)
            return gpu_engine_mocs_error(tx, result,
                "I915_ENGINE: ERROR: MOCS write failed; recovery retained\r\n");
    }
    result = gpu_engine_mocs_sync(tx);
    if (result != 0)
        return result;
    result = gpu_engine_mocs_compare(tx, 0, tx->target);
    if (result != 0)
        return result;
    tx->state = I915_GPU_ENGINE_TX_ACTIVE;
    return 0;
}

int i915_gpu_engine_mocs_restore(struct i915_gpu_engine_mocs_transaction *tx)
{
    uint32_t i, value;
    int result;

    if (tx == NULL || (tx->state != I915_GPU_ENGINE_TX_PREPARED &&
        tx->state != I915_GPU_ENGINE_TX_ACTIVE &&
        tx->state != I915_GPU_ENGINE_TX_RECOVERY)) {
        gpu_log("I915_ENGINE: ERROR: MOCS restore requires retained transaction\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    result = gpu_engine_mocs_ready(tx);
    if (result != 0)
        return result;
    if (tx->attempted_registers != 0U)
        tx->state = I915_GPU_ENGINE_TX_RECOVERY;
    result = gpu_engine_mocs_sync(tx);
    if (result != 0)
        return result;
    result = gpu_engine_mocs_compare(tx, 1, tx->original);
    if (result != 0)
        return result;
    for (i = tx->attempted_registers; i > 0U; i--) {
        uint32_t index = i - 1U;
        result = gpu_engine_mocs_read(tx, index, &value);
        if (result != 0)
            return result;
        if (value == tx->original[index])
            continue;
        if (value != tx->target[index])
            return gpu_engine_mocs_error(tx, I915_GPU_ENGINE_ERR_BUSY,
                "I915_ENGINE: ERROR: MOCS changed during restore\r\n");
        result = tx->io.write(tx->io.context, gpu_engine_mocs_offset(index),
            tx->original[index]);
        if (result != 0)
            return gpu_engine_mocs_error(tx, result,
                "I915_ENGINE: ERROR: MOCS restore write failed; state retained\r\n");
    }
    result = gpu_engine_mocs_sync(tx);
    if (result != 0)
        return result;
    result = gpu_engine_mocs_compare(tx, 0, tx->original);
    if (result != 0)
        return result;
    tx->attempted_registers = 0U;
    tx->state = I915_GPU_ENGINE_TX_RESTORED;
    return 0;
}

static int gpu_engine_plan_context(
    const struct i915_gpu_engine_memory_plan *memory,
    struct i915_gpu_engine_context_plan *plan)
{
    const uint32_t offsets[I915_GPU_ENGINE_CONTEXT_SLOTS] = {
        0x244U, 0x034U, 0x030U, 0x038U, 0x03CU, 0x168U, 0x140U,
        0x110U, 0x1C0U, 0x1C4U, 0x1C8U, 0x180U, 0x2B4U,
        0x3A8U, 0x28CU, 0x288U, 0x284U, 0x280U,
        0x27CU, 0x278U, 0x274U, 0x270U
    };
    struct i915_gpu_engine_context_plan prepared = {0};
    uint32_t i;

    if (memory->blocks[1].bytes < 3U * GPU_TEST_PAGE_SIZE) {
        gpu_log("I915_ENGINE: ERROR: context needs HWSP/state/indirect-WA pages\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    prepared.context_aperture =
        memory->aperture_offset + memory->blocks[1].offset;
    prepared.context_capacity = memory->blocks[1].bytes;
    prepared.required_bytes = 3U * GPU_TEST_PAGE_SIZE;
    prepared.per_context_hwsp_aperture = prepared.context_aperture;
    prepared.register_state_aperture =
        prepared.context_aperture + GPU_TEST_PAGE_SIZE;
    prepared.indirect_wa_aperture =
        prepared.context_aperture + 2U * GPU_TEST_PAGE_SIZE;
    prepared.ring_aperture =
        memory->aperture_offset + memory->blocks[2].offset;
    prepared.ring_bytes = memory->blocks[2].bytes;
    prepared.slot_count = I915_GPU_ENGINE_CONTEXT_SLOTS;
    for (i = 0U; i < I915_GPU_ENGINE_CONTEXT_SLOTS; i++) {
        prepared.slots[i].value_dword =
            i < 13U ? 3U + 2U * i : 0x23U + 2U * (i - 13U);
        prepared.slots[i].register_offset = GPU_ENGINE_BCS_BASE + offsets[i];
        /* The initial restore-inhibited state starts zeroed. PPGTT and
         * workaround pointers below are unresolved, not safe zero defaults. */
        prepared.slots[i].value_known = 1U;
    }
    prepared.slots[0].value = 0x00090009U;
    prepared.slots[3].value = prepared.ring_aperture;
    prepared.slots[4].value = (prepared.ring_bytes - GPU_TEST_PAGE_SIZE) | 1U;
    prepared.slots[8].value_known = 0U;
    prepared.slots[9].value_known = 0U;
    prepared.slots[10].value = 0xDU << 6;
    prepared.slots[13].value_known = 0U;
    for (i = 14U; i < I915_GPU_ENGINE_CONTEXT_SLOTS; i++)
        prepared.slots[i].value_known = 0U;
    /* Gen12 saved-image slots outside the initial two LRI groups. */
    prepared.stop_ring_value_dword = 0x61U;
    prepared.stop_ring_value = 0x01000000U;
    prepared.bb_offset_value_dword = 0x71U;
    prepared.missing_dependencies =
        I915_GPU_ENGINE_CONTEXT_NEEDS_PPGTT |
        I915_GPU_ENGINE_CONTEXT_NEEDS_REGISTER_IMAGE |
        I915_GPU_ENGINE_CONTEXT_NEEDS_INDIRECT_WA |
        I915_GPU_ENGINE_CONTEXT_NEEDS_DESCRIPTOR;
    *plan = prepared;
    return 0;
}

int i915_gpu_engine_plan_init(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    struct i915_gpu_engine_init_plan *plan)
{
    struct i915_gpu_engine_memory_plan canonical;
    struct i915_gpu_engine_init_plan prepared = {0};
    uint32_t i, hwsp;
    int result;

    if (memory == NULL || plan == NULL || generation == 0ULL) {
        gpu_log("I915_ENGINE: ERROR: init plan requires layout/generation/output\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (vendor != GPU_TEST_VENDOR_INTEL || device != GPU_TEST_DEVICE_ADL_N) {
        gpu_log("I915_ENGINE: ERROR: init plan limited to 8086:46D2\r\n");
        return I915_GPU_ENGINE_ERR_DEVICE;
    }
    result = i915_gpu_engine_plan_memory(memory->stolen_phys,
        memory->aperture_offset, memory->reserved_bytes,
        memory->blocks[1].bytes, &canonical);
    if (result != 0)
        return result;
    for (i = 0U; i < I915_GPU_ENGINE_MEMORY_BLOCKS; i++) {
        if (memory->blocks[i].offset != canonical.blocks[i].offset ||
            memory->blocks[i].bytes != canonical.blocks[i].bytes) {
            gpu_log("I915_ENGINE: ERROR: init plan requires canonical layout\r\n");
            return I915_GPU_ENGINE_ERR_PARAM;
        }
    }
    result = gpu_engine_plan_context(&canonical, &prepared.context);
    if (result != 0)
        return result;
    hwsp = canonical.aperture_offset + canonical.blocks[0].offset;
    prepared.generation = generation;
    result = i915_gpu_engine_build_mocs(vendor, device, &prepared.mocs);
    if (result != 0)
        return result;
    result = i915_gpu_engine_build_csb(generation,
        canonical.blocks[0].bytes, &prepared.csb);
    if (result != 0)
        return result;
    prepared.hwsp_aperture = hwsp;
    prepared.uncached_mocs_index = 3U;
    prepared.setting_count = I915_GPU_ENGINE_INIT_SETTINGS;
    prepared.missing_dependencies =
        I915_GPU_ENGINE_INIT_NEEDS_MEMORY |
        I915_GPU_ENGINE_INIT_NEEDS_GT_WORKAROUNDS |
        I915_GPU_ENGINE_INIT_NEEDS_MOCS_TABLES |
        I915_GPU_ENGINE_INIT_NEEDS_CONTEXT |
        I915_GPU_ENGINE_INIT_NEEDS_ERROR_HANDLING;
    /* UC index 3 uses global control=5 and L3 control=0x10.
     * The other half of LNCFCMOCS1 must not be overwritten. */
    prepared.settings[0] = (struct i915_gpu_engine_init_setting){
        0x400CU, UINT32_MAX, 5U, I915_GPU_ENGINE_SETTING_VALUE};
    prepared.settings[1] = (struct i915_gpu_engine_init_setting){
        0xB024U, 0xFFFF0000U, 0x00100000U, I915_GPU_ENGINE_SETTING_RMW};
    prepared.settings[2] = (struct i915_gpu_engine_init_setting){
        GPU_ENGINE_BCS_BASE + 0x204U, 0x7F7FU, 0x0606U,
        I915_GPU_ENGINE_SETTING_RMW};
    prepared.settings[3] = (struct i915_gpu_engine_init_setting){
        GPU_ENGINE_BCS_BASE + 0x98U, UINT32_MAX, UINT32_MAX,
        I915_GPU_ENGINE_SETTING_VALUE};
    prepared.settings[4] = (struct i915_gpu_engine_init_setting){
        GPU_ENGINE_BCS_BASE + 0x29CU, 8U, 0x00080008U,
        I915_GPU_ENGINE_SETTING_MASKED};
    prepared.settings[5] = (struct i915_gpu_engine_init_setting){
        GPU_ENGINE_BCS_BASE + 0x9CU, 0x100U, 0x01000000U,
        I915_GPU_ENGINE_SETTING_MASKED};
    prepared.settings[6] = (struct i915_gpu_engine_init_setting){
        GPU_ENGINE_BCS_BASE + 0x80U, UINT32_MAX, hwsp,
        I915_GPU_ENGINE_SETTING_VALUE};
    *plan = prepared;
    gpu_log("I915_ENGINE: BCS init dependency plan prepared in RAM; "
            "full RAM MOCS image, hardware/context prerequisites incomplete, "
            "execution DISABLED\r\n");
    return 0;
}

static int gpu_engine_ppgtt_validate_request(uint32_t vendor, uint32_t device,
    uint64_t generation, uint64_t base, uint32_t pat_index,
    const uint64_t *table_physical, uint32_t table_count,
    const struct i915_gpu_engine_ppgtt_mapping *mappings,
    uint32_t mapping_count, uint32_t mapping_limit, uint64_t window_bytes)
{
    uint32_t i, j;

    if (table_physical == NULL || mappings == NULL) {
        gpu_log("I915_ENGINE: ERROR: PPGTT request required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (vendor != GPU_TEST_VENDOR_INTEL || device != GPU_TEST_DEVICE_ADL_N) {
        gpu_log("I915_ENGINE: ERROR: PPGTT builder limited to 8086:46D2\r\n");
        return I915_GPU_ENGINE_ERR_DEVICE;
    }
    if (generation == 0ULL || pat_index > 3U ||
        mapping_count == 0U || mapping_count > mapping_limit ||
        (base & (window_bytes - 1ULL)) != 0ULL ||
        base >= (1ULL << 47) ||
        base > (1ULL << 47) - window_bytes) {
        gpu_log("I915_ENGINE: ERROR: invalid sparse PPGTT window/count/PAT\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    for (i = 0U; i < table_count; i++) {
        uint64_t physical = table_physical[i];
        if (physical == 0ULL || (physical & 4095ULL) != 0ULL ||
            physical >= (1ULL << 39)) {
            gpu_log("I915_ENGINE: ERROR: invalid ADL-N PPGTT table address\r\n");
            return I915_GPU_ENGINE_ERR_PARAM;
        }
        for (j = 0U; j < i; j++) {
            if (physical == table_physical[j]) {
                gpu_log("I915_ENGINE: ERROR: aliased PPGTT table pages\r\n");
                return I915_GPU_ENGINE_ERR_PARAM;
            }
        }
    }
    for (i = 0U; i < mapping_count; i++) {
        uint64_t va = mappings[i].virtual_address;
        uint64_t pa = mappings[i].physical_address;
        if ((va & 4095ULL) != 0ULL || va < base ||
            va - base >= window_bytes || pa == 0ULL ||
            (pa & 4095ULL) != 0ULL || pa >= (1ULL << 39)) {
            gpu_log("I915_ENGINE: ERROR: invalid sparse PPGTT mapping\r\n");
            return I915_GPU_ENGINE_ERR_PARAM;
        }
        for (j = 0U; j < table_count; j++) {
            if (pa == table_physical[j]) {
                gpu_log("I915_ENGINE: ERROR: PPGTT mapping aliases a table\r\n");
                return I915_GPU_ENGINE_ERR_PARAM;
            }
        }
        for (j = 0U; j < i; j++) {
            if (va == mappings[j].virtual_address ||
                pa == mappings[j].physical_address) {
                gpu_log("I915_ENGINE: ERROR: duplicate/aliased PPGTT mapping\r\n");
                return I915_GPU_ENGINE_ERR_PARAM;
            }
        }
    }
    return 0;
}

static int gpu_engine_ppgtt_validate_8(uint32_t vendor, uint32_t device,
    const struct i915_gpu_engine_ppgtt_request *request)
{
    if (request == NULL) {
        gpu_log("I915_ENGINE: ERROR: PPGTT request required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    return gpu_engine_ppgtt_validate_request(vendor, device,
        request->generation, request->virtual_base, request->pat_index,
        request->table_physical, I915_GPU_ENGINE_PPGTT_TABLES,
        request->mappings, request->mapping_count, I915_GPU_ENGINE_PPGTT_MAPPINGS,
        I915_GPU_ENGINE_PPGTT_WINDOW_BYTES);
}

static uint64_t gpu_engine_ppgtt_upper_entry(uint64_t base,
    const uint64_t *table_physical, uint32_t pt_count,
    uint32_t level, uint32_t index)
{
    uint32_t pt;

    if (level == 0U || level == 1U) {
        uint32_t shift = 39U - level * 9U;
        return index == ((base >> shift) & 511ULL) ?
            table_physical[level + 1U] | 0x1BULL : 0ULL;
    }
    for (pt = 0U; pt < pt_count; pt++) {
        uint64_t va = base + (uint64_t)pt * 0x200000ULL;
        if (index == ((va >> 21) & 511ULL))
            return table_physical[3U + pt] | 0x1BULL;
    }
    return 0ULL;
}

static uint64_t gpu_engine_ppgtt_entry(
    const struct i915_gpu_engine_ppgtt_request *request,
    uint32_t level, uint32_t index)
{
    uint32_t i, pt;

    if (level < 3U)
        return gpu_engine_ppgtt_upper_entry(request->virtual_base,
            request->table_physical, I915_GPU_ENGINE_PPGTT_TABLES - 3U, level, index);
    pt = level - 3U;
    for (i = 0U; i < request->mapping_count; i++) {
        uint64_t va = request->mappings[i].virtual_address;
        if (((va - request->virtual_base) >> 21) == pt &&
            index == ((va >> 12) & 511ULL))
            return request->mappings[i].physical_address | 3ULL |
                ((uint64_t)request->pat_index << 3);
    }
    return 0ULL;
}

int i915_gpu_engine_build_ppgtt(uint32_t vendor, uint32_t device,
    const struct i915_gpu_engine_ppgtt_request *request,
    struct i915_gpu_engine_ppgtt_image *image)
{
    uint32_t i, j;
    int result;

    if (request == NULL || image == NULL) {
        gpu_log("I915_ENGINE: ERROR: PPGTT request/output required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (((uintptr_t)image >= (uintptr_t)request &&
         (uintptr_t)image - (uintptr_t)request < sizeof(*request)) ||
        ((uintptr_t)request >= (uintptr_t)image &&
         (uintptr_t)request - (uintptr_t)image < sizeof(*image))) {
        gpu_log("I915_ENGINE: ERROR: PPGTT request/output overlap\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = gpu_engine_ppgtt_validate_8(vendor, device, request);
    if (result != 0)
        return result;
    /* No fallible work after validation; avoid a 16 KiB stack image. */
    image->generation = request->generation;
    image->virtual_base = request->virtual_base;
    image->pat_index = request->pat_index;
    image->mapping_count = request->mapping_count;
    image->missing_dependencies =
        I915_GPU_ENGINE_PPGTT_NEEDS_OWNERSHIP |
        I915_GPU_ENGINE_PPGTT_NEEDS_UPLOAD_SYNC |
        I915_GPU_ENGINE_PPGTT_NEEDS_PAT |
        I915_GPU_ENGINE_PPGTT_NEEDS_FAULT_HANDLING;
    image->execution_permitted = 0U;
    for (i = 0U; i < I915_GPU_ENGINE_PPGTT_TABLES; i++) {
        image->table_physical[i] = request->table_physical[i];
        for (j = 0U; j < I915_GPU_ENGINE_PPGTT_ENTRIES; j++)
            image->tables[i][j] = gpu_engine_ppgtt_entry(request, i, j);
    }
    return 0;
}

int i915_gpu_engine_verify_ppgtt(uint32_t vendor, uint32_t device,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *image)
{
    uint32_t i, j;
    int result;

    if (image == NULL) {
        gpu_log("I915_ENGINE: ERROR: PPGTT verification image required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = gpu_engine_ppgtt_validate_8(vendor, device, request);
    if (result != 0)
        return result;
    if (image->generation != request->generation ||
        image->virtual_base != request->virtual_base ||
        image->pat_index != request->pat_index ||
        image->mapping_count != request->mapping_count ||
        image->missing_dependencies !=
            (I915_GPU_ENGINE_PPGTT_NEEDS_OWNERSHIP |
             I915_GPU_ENGINE_PPGTT_NEEDS_UPLOAD_SYNC |
             I915_GPU_ENGINE_PPGTT_NEEDS_PAT |
             I915_GPU_ENGINE_PPGTT_NEEDS_FAULT_HANDLING) ||
        image->execution_permitted != 0U) {
        gpu_log("I915_ENGINE: ERROR: PPGTT metadata/permission mismatch\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    for (i = 0U; i < I915_GPU_ENGINE_PPGTT_TABLES; i++) {
        if (image->table_physical[i] != request->table_physical[i]) {
            gpu_log("I915_ENGINE: ERROR: PPGTT table label mismatch\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        for (j = 0U; j < I915_GPU_ENGINE_PPGTT_ENTRIES; j++) {
            if (image->tables[i][j] != gpu_engine_ppgtt_entry(request, i, j)) {
                gpu_log("I915_ENGINE: ERROR: PPGTT RAM entry mismatch\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
        }
    }
    return 0;
}

static int gpu_engine_ppgtt_validate_32(uint32_t vendor, uint32_t device,
    const struct i915_gpu_engine_ppgtt32_request *request)
{
    if (request == NULL) {
        gpu_log("I915_ENGINE: ERROR: PPGTT32 request required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    return gpu_engine_ppgtt_validate_request(vendor, device,
        request->generation, request->virtual_base, request->pat_index,
        request->table_physical, I915_GPU_ENGINE_PPGTT32_TABLES,
        request->mappings, request->mapping_count,
        I915_GPU_ENGINE_PPGTT32_MAPPINGS,
        I915_GPU_ENGINE_PPGTT32_WINDOW_BYTES);
}

int i915_gpu_engine_build_ppgtt32(uint32_t vendor, uint32_t device,
    const struct i915_gpu_engine_ppgtt32_request *request,
    struct i915_gpu_engine_ppgtt32_image *image)
{
    uint32_t i, j;
    int result;

    if (request == NULL || image == NULL) {
        gpu_log("I915_ENGINE: ERROR: PPGTT32 request/output required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (((uintptr_t)image >= (uintptr_t)request &&
         (uintptr_t)image - (uintptr_t)request < sizeof(*request)) ||
        ((uintptr_t)request >= (uintptr_t)image &&
         (uintptr_t)request - (uintptr_t)image < sizeof(*image))) {
        gpu_log("I915_ENGINE: ERROR: PPGTT32 request/output overlap\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = gpu_engine_ppgtt_validate_32(vendor, device, request);
    if (result != 0)
        return result;

    image->generation = request->generation;
    image->virtual_base = request->virtual_base;
    image->pat_index = request->pat_index;
    image->mapping_count = request->mapping_count;
    image->missing_dependencies =
        I915_GPU_ENGINE_PPGTT_NEEDS_OWNERSHIP |
        I915_GPU_ENGINE_PPGTT_NEEDS_UPLOAD_SYNC |
        I915_GPU_ENGINE_PPGTT_NEEDS_PAT |
        I915_GPU_ENGINE_PPGTT_NEEDS_FAULT_HANDLING;
    image->execution_permitted = 0U;
    for (i = 0U; i < I915_GPU_ENGINE_PPGTT32_TABLES; i++) {
        image->table_physical[i] = request->table_physical[i];
        for (j = 0U; j < I915_GPU_ENGINE_PPGTT_ENTRIES; j++)
            image->tables[i][j] = i < 3U ?
                gpu_engine_ppgtt_upper_entry(request->virtual_base,
                    request->table_physical, 16U, i, j) : 0ULL;
    }
    for (i = 0U; i < request->mapping_count; i++) {
        uint64_t va = request->mappings[i].virtual_address;
        uint32_t pt = (uint32_t)((va - request->virtual_base) >> 21);
        uint32_t index = (uint32_t)((va >> 12) & 511ULL);
        image->tables[3U + pt][index] =
            request->mappings[i].physical_address | 3ULL |
            ((uint64_t)request->pat_index << 3);
    }
    return 0;
}

int i915_gpu_engine_verify_ppgtt32(uint32_t vendor, uint32_t device,
    const struct i915_gpu_engine_ppgtt32_request *request,
    const struct i915_gpu_engine_ppgtt32_image *image)
{
    uint32_t i, j, present = 0U;
    int result;

    if (image == NULL) {
        gpu_log("I915_ENGINE: ERROR: PPGTT32 verification image required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = gpu_engine_ppgtt_validate_32(vendor, device, request);
    if (result != 0)
        return result;
    if (image->generation != request->generation ||
        image->virtual_base != request->virtual_base ||
        image->pat_index != request->pat_index ||
        image->mapping_count != request->mapping_count ||
        image->missing_dependencies !=
            (I915_GPU_ENGINE_PPGTT_NEEDS_OWNERSHIP |
             I915_GPU_ENGINE_PPGTT_NEEDS_UPLOAD_SYNC |
             I915_GPU_ENGINE_PPGTT_NEEDS_PAT |
             I915_GPU_ENGINE_PPGTT_NEEDS_FAULT_HANDLING) ||
        image->execution_permitted != 0U) {
        gpu_log("I915_ENGINE: ERROR: PPGTT32 metadata/permission mismatch\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    for (i = 0U; i < I915_GPU_ENGINE_PPGTT32_TABLES; i++) {
        if (image->table_physical[i] != request->table_physical[i]) {
            gpu_log("I915_ENGINE: ERROR: PPGTT32 table label mismatch\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        for (j = 0U; j < I915_GPU_ENGINE_PPGTT_ENTRIES; j++) {
            uint64_t entry = image->tables[i][j];
            if (i < 3U) {
                if (entry != gpu_engine_ppgtt_upper_entry(request->virtual_base,
                        request->table_physical, 16U, i, j)) {
                    gpu_log("I915_ENGINE: ERROR: PPGTT32 upper entry mismatch\r\n");
                    return I915_GPU_ENGINE_ERR_STATE;
                }
            } else if (entry != 0ULL) {
                present++;
            }
        }
    }
    for (i = 0U; i < request->mapping_count; i++) {
        uint64_t va = request->mappings[i].virtual_address;
        uint32_t pt = (uint32_t)((va - request->virtual_base) >> 21);
        uint32_t index = (uint32_t)((va >> 12) & 511ULL);
        uint64_t expected = request->mappings[i].physical_address | 3ULL |
            ((uint64_t)request->pat_index << 3);
        if (image->tables[3U + pt][index] != expected) {
            gpu_log("I915_ENGINE: ERROR: PPGTT32 leaf entry mismatch\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    if (present != request->mapping_count) {
        gpu_log("I915_ENGINE: ERROR: PPGTT32 unexpected leaf entry\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    return 0;
}

int i915_gpu_engine_plan_init_ppgtt(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *image,
    struct i915_gpu_engine_init_plan *plan)
{
    struct i915_gpu_engine_init_plan prepared;
    uint32_t i, block, mapped_bytes = 0U;
    int result;

    if (memory == NULL || request == NULL || plan == NULL) {
        gpu_log("I915_ENGINE: ERROR: PPGTT init plan arguments required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_verify_ppgtt(vendor, device, request, image);
    if (result != 0)
        return result;
    if (generation != request->generation) {
        gpu_log("I915_ENGINE: ERROR: PPGTT/context generation mismatch\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    result = i915_gpu_engine_plan_init(vendor, device, generation, memory,
        &prepared);
    if (result != 0)
        return result;
    for (block = 3U; block < I915_GPU_ENGINE_MEMORY_BLOCKS; block++)
        mapped_bytes += memory->blocks[block].bytes;
    if (request->mapping_count != mapped_bytes / GPU_TEST_PAGE_SIZE) {
        gpu_log("I915_ENGINE: ERROR: PPGTT must cover batch/source/destination\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    for (i = 0U; i < request->mapping_count; i++) {
        for (block = 3U; block < I915_GPU_ENGINE_MEMORY_BLOCKS; block++) {
            uint64_t start = (uint64_t)memory->aperture_offset +
                memory->blocks[block].offset;
            uint64_t va = request->mappings[i].virtual_address;
            if (va >= start && va - start < memory->blocks[block].bytes &&
                request->mappings[i].physical_address ==
                    memory->stolen_phys + memory->blocks[block].offset +
                    (va - start))
                break;
        }
        if (block == I915_GPU_ENGINE_MEMORY_BLOCKS) {
            gpu_log("I915_ENGINE: ERROR: PPGTT mapping differs from data layout\r\n");
            return I915_GPU_ENGINE_ERR_PARAM;
        }
    }
    result = i915_gpu_drv_lock();
    if (result != 0) {
        gpu_log("I915_ENGINE: ERROR: PPGTT table exclusion lock failed\r\n");
        return result;
    }
    if (!gpu_device_ready || gpu_device.device_id != GPU_TEST_DEVICE_ADL_N) {
        gpu_log("I915_ENGINE: ERROR: driver stopped before PPGTT exclusion check\r\n");
        i915_gpu_drv_unlock();
        return I915_GPU_ENGINE_ERR_STATE;
    }
    for (i = 0U; i < I915_GPU_ENGINE_PPGTT_TABLES; i++) {
        uint64_t physical = request->table_physical[i];
        int overlap = gpu_engine_ranges_overlap(physical, GPU_TEST_PAGE_SIZE,
            memory->stolen_phys, memory->reserved_bytes);
        /* Only the dedicated DMA carve-out has an internal table area.
         * Keep the final data guard and exclude every other reserved page. */
        if (overlap &&
            memory->stolen_phys == I915_GPU_ENGINE_ACRN_DMA_BASE &&
            memory->reserved_bytes == I915_GPU_ENGINE_ACRN_DMA_BYTES) {
            uint64_t table_start = I915_GPU_ENGINE_ACRN_DMA_END -
                I915_GPU_ENGINE_PPGTT_TABLES * (uint64_t)GPU_TEST_PAGE_SIZE;
            uint64_t data_end = memory->stolen_phys +
                memory->blocks[5].offset + memory->blocks[5].bytes +
                GPU_TEST_PAGE_SIZE;
            if (data_end <= table_start && physical >= table_start &&
                physical <= I915_GPU_ENGINE_ACRN_DMA_END - GPU_TEST_PAGE_SIZE)
                overlap = 0;
        }
        for (block = 0U; block < GPU_BUFFER_COUNT; block++)
            overlap |= gpu_engine_ranges_overlap(physical, GPU_TEST_PAGE_SIZE,
                gpu_surface_phys[block], GPU_TEST_FB_BYTES);
        if (overlap) {
            gpu_log("I915_ENGINE: ERROR: PPGTT table overlaps candidate/scanout\r\n");
            i915_gpu_drv_unlock();
            return I915_GPU_ENGINE_ERR_PARAM;
        }
    }
    i915_gpu_drv_unlock();
    /* Four-level addressing ignores PDP3..1. These are raw physical root
     * halves, not PDE-encoded values or GGTT aperture addresses. */
    for (i = 14U; i < I915_GPU_ENGINE_CONTEXT_SLOTS; i++) {
        prepared.context.slots[i].value = 0U;
        prepared.context.slots[i].value_known = 1U;
    }
    prepared.context.slots[20].value =
        (uint32_t)(request->table_physical[0] >> 32);
    prepared.context.slots[21].value = (uint32_t)request->table_physical[0];
    *plan = prepared;
    return 0;
}

static int gpu_engine_lrc_overlap(const void *a, size_t a_bytes,
                                  const void *b, size_t b_bytes)
{
    uintptr_t ap = (uintptr_t)a, bp = (uintptr_t)b;
    return ap <= bp ? bp - ap < a_bytes : ap - bp < b_bytes;
}

static int gpu_engine_blt_batch_expected(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    struct i915_gpu_engine_blt_batch_image *expected)
{
    struct i915_gpu_engine_init_plan plan;
    uint64_t batch_va, source_va, destination_va;
    int result;

    if (memory == NULL || request == NULL || ppgtt == NULL ||
        expected == NULL || generation == 0ULL) {
        gpu_log("I915_ENGINE: ERROR: BLT batch inputs/generation required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_plan_init_ppgtt(vendor, device, generation,
        memory, request, ppgtt, &plan);
    if (result != 0)
        return result;
    if (memory->reserved_bytes < I915_GPU_ENGINE_FRAME_RESERVATION_BYTES ||
        memory->blocks[3].bytes != 4096U ||
        memory->blocks[4].bytes != I915_GPU_ENGINE_FRAME_BYTES ||
        memory->blocks[5].bytes != I915_GPU_ENGINE_FRAME_BYTES) {
        gpu_log("I915_ENGINE: ERROR: BLT batch requires full-frame buffers\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    batch_va = (uint64_t)memory->aperture_offset + memory->blocks[3].offset;
    source_va = (uint64_t)memory->aperture_offset + memory->blocks[4].offset;
    destination_va = (uint64_t)memory->aperture_offset + memory->blocks[5].offset;
    if (((batch_va | source_va | destination_va) & 4095ULL) != 0ULL ||
        source_va + I915_GPU_ENGINE_FRAME_BYTES > 0x10000000ULL ||
        destination_va + I915_GPU_ENGINE_FRAME_BYTES > 0x10000000ULL) {
        gpu_log("I915_ENGINE: ERROR: BLT batch address range invalid\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }

    memset(expected, 0, sizeof(*expected));
    expected->generation = generation;
    expected->batch_virtual_address = batch_va;
    expected->source_virtual_address = source_va;
    expected->destination_virtual_address = destination_va;
    expected->frame_bytes = I915_GPU_ENGINE_FRAME_BYTES;
    expected->dword_count = 11U;
    expected->missing_dependencies =
        I915_GPU_ENGINE_BLT_BATCH_NEEDS_SOURCE_DATA |
        I915_GPU_ENGINE_BLT_BATCH_NEEDS_OWNERSHIP |
        I915_GPU_ENGINE_BLT_BATCH_NEEDS_MOCS_PAT |
        I915_GPU_ENGINE_BLT_BATCH_NEEDS_SYNC |
        I915_GPU_ENGINE_BLT_BATCH_NEEDS_COMPLETION;
    expected->execution_permitted = 0U;
    expected->dwords[0] = (2U << 29) | (0x53U << 22) |
        (3U << 20) | (10U - 2U);
    expected->dwords[1] = (3U << 24) | (0xCCU << 16) |
        (I915_GPU_ENGINE_FRAME_WIDTH * 4U);
    expected->dwords[2] = 0U;
    expected->dwords[3] = (I915_GPU_ENGINE_FRAME_HEIGHT << 16) |
        I915_GPU_ENGINE_FRAME_WIDTH;
    expected->dwords[4] = (uint32_t)destination_va;
    expected->dwords[5] = (uint32_t)(destination_va >> 32);
    expected->dwords[6] = 0U;
    expected->dwords[7] = I915_GPU_ENGINE_FRAME_WIDTH * 4U;
    expected->dwords[8] = (uint32_t)source_va;
    expected->dwords[9] = (uint32_t)(source_va >> 32);
    expected->dwords[10] = 0x05000000U;
    return 0;
}

int i915_gpu_engine_build_blt_batch(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    struct i915_gpu_engine_blt_batch_image *batch)
{
    struct i915_gpu_engine_blt_batch_image prepared;
    int result;

    if (batch == NULL) {
        gpu_log("I915_ENGINE: ERROR: BLT batch output required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if ((memory != NULL && gpu_engine_lrc_overlap(batch, sizeof(*batch),
            memory, sizeof(*memory))) ||
        (request != NULL && gpu_engine_lrc_overlap(batch, sizeof(*batch),
            request, sizeof(*request))) ||
        (ppgtt != NULL && gpu_engine_lrc_overlap(batch, sizeof(*batch),
            ppgtt, sizeof(*ppgtt)))) {
        gpu_log("I915_ENGINE: ERROR: BLT batch output overlaps inputs\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = gpu_engine_blt_batch_expected(vendor, device, generation,
        memory, request, ppgtt, &prepared);
    if (result != 0)
        return result;
    *batch = prepared;
    return 0;
}

int i915_gpu_engine_verify_blt_batch(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_blt_batch_image *batch)
{
    struct i915_gpu_engine_blt_batch_image expected;
    uint32_t i;
    int result;

    if (batch == NULL ||
        (memory != NULL && gpu_engine_lrc_overlap(batch, sizeof(*batch),
            memory, sizeof(*memory))) ||
        (request != NULL && gpu_engine_lrc_overlap(batch, sizeof(*batch),
            request, sizeof(*request))) ||
        (ppgtt != NULL && gpu_engine_lrc_overlap(batch, sizeof(*batch),
            ppgtt, sizeof(*ppgtt)))) {
        gpu_log("I915_ENGINE: ERROR: BLT batch verify arguments invalid\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = gpu_engine_blt_batch_expected(vendor, device, generation,
        memory, request, ppgtt, &expected);
    if (result != 0)
        return result;
    if (batch->generation != expected.generation ||
        batch->batch_virtual_address != expected.batch_virtual_address ||
        batch->source_virtual_address != expected.source_virtual_address ||
        batch->destination_virtual_address !=
            expected.destination_virtual_address ||
        batch->frame_bytes != expected.frame_bytes ||
        batch->dword_count != expected.dword_count ||
        batch->missing_dependencies != expected.missing_dependencies ||
        batch->execution_permitted != expected.execution_permitted) {
        gpu_log("I915_ENGINE: ERROR: BLT batch metadata mismatch\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    for (i = 0U; i < I915_GPU_ENGINE_BLT_BATCH_DWORDS; i++) {
        if (batch->dwords[i] != expected.dwords[i]) {
            gpu_log("I915_ENGINE: ERROR: BLT batch RAM image mismatch\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    return 0;
}

int i915_gpu_engine_build_blt_batch_payload(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_blt_batch_image *batch,
    struct i915_gpu_engine_blt_batch_payload *payload)
{
    uint32_t i;
    int result;

    if (payload == NULL ||
        (memory != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            memory, sizeof(*memory))) ||
        (request != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            request, sizeof(*request))) ||
        (ppgtt != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            ppgtt, sizeof(*ppgtt))) ||
        (batch != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            batch, sizeof(*batch)))) {
        gpu_log("I915_ENGINE: ERROR: batch payload output/inputs invalid\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_verify_blt_batch(vendor, device, generation,
        memory, request, ppgtt, batch);
    if (result != 0)
        return result;
    if (memory->blocks[3].bytes != 4096U) {
        gpu_log("I915_ENGINE: ERROR: batch payload capacity invalid\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    memset(payload, 0, sizeof(*payload));
    payload->generation = generation;
    payload->batch_virtual_address = batch->batch_virtual_address;
    payload->batch_bytes = 4096U;
    payload->dword_count = batch->dword_count;
    payload->missing_dependencies = batch->missing_dependencies;
    payload->execution_permitted = 0U;
    for (i = 0U; i < batch->dword_count; i++)
        payload->dwords[i] = batch->dwords[i];
    return 0;
}

int i915_gpu_engine_verify_blt_batch_payload(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_blt_batch_image *batch,
    const struct i915_gpu_engine_blt_batch_payload *payload)
{
    uint32_t i;
    int result;

    if (payload == NULL ||
        (memory != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            memory, sizeof(*memory))) ||
        (request != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            request, sizeof(*request))) ||
        (ppgtt != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            ppgtt, sizeof(*ppgtt))) ||
        (batch != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            batch, sizeof(*batch)))) {
        gpu_log("I915_ENGINE: ERROR: batch payload verify inputs invalid\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_verify_blt_batch(vendor, device, generation,
        memory, request, ppgtt, batch);
    if (result != 0)
        return result;
    if (memory->blocks[3].bytes != 4096U ||
        payload->generation != generation ||
        payload->batch_virtual_address != batch->batch_virtual_address ||
        payload->batch_bytes != 4096U ||
        payload->dword_count != batch->dword_count ||
        payload->missing_dependencies != batch->missing_dependencies ||
        payload->execution_permitted != 0U) {
        gpu_log("I915_ENGINE: ERROR: batch payload metadata mismatch\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    for (i = 0U; i < I915_GPU_ENGINE_BLT_BATCH_PAYLOAD_DWORDS; i++) {
        uint32_t expected = i < batch->dword_count ? batch->dwords[i] : 0U;
        if (payload->dwords[i] != expected) {
            gpu_log("I915_ENGINE: ERROR: batch payload dword mismatch\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    return 0;
}

static int gpu_engine_blt_ring_expected(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_blt_batch_image *batch,
    struct i915_gpu_engine_blt_ring_image *expected)
{
    struct i915_gpu_engine_init_plan plan;
    uint64_t ring_va;
    int result;

    if (memory == NULL || request == NULL || ppgtt == NULL || batch == NULL ||
        expected == NULL || generation == 0ULL) {
        gpu_log("I915_ENGINE: ERROR: BLT ring inputs/generation required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_verify_blt_batch(vendor, device, generation,
        memory, request, ppgtt, batch);
    if (result != 0)
        return result;
    result = i915_gpu_engine_plan_init_ppgtt(vendor, device, generation,
        memory, request, ppgtt, &plan);
    if (result != 0)
        return result;
    if (memory->blocks[2].bytes != I915_GPU_ENGINE_RING_BYTES) {
        gpu_log("I915_ENGINE: ERROR: BLT ring size differs from canonical plan\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    ring_va = (uint64_t)memory->aperture_offset + memory->blocks[2].offset;
    if (((ring_va | batch->batch_virtual_address) & 7ULL) != 0ULL ||
        ring_va + I915_GPU_ENGINE_RING_BYTES > 0x10000000ULL) {
        gpu_log("I915_ENGINE: ERROR: BLT ring address/alignment invalid\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }

    memset(expected, 0, sizeof(*expected));
    expected->generation = generation;
    expected->ring_virtual_address = ring_va;
    expected->batch_virtual_address = batch->batch_virtual_address;
    expected->ring_bytes = I915_GPU_ENGINE_RING_BYTES;
    expected->head = 0U;
    expected->tail = I915_GPU_ENGINE_BLT_RING_DWORDS * 4U;
    expected->dword_count = I915_GPU_ENGINE_BLT_RING_DWORDS;
    expected->missing_dependencies =
        I915_GPU_ENGINE_BLT_RING_NEEDS_OWNERSHIP |
        I915_GPU_ENGINE_BLT_RING_NEEDS_RING_BACKING |
        I915_GPU_ENGINE_BLT_RING_NEEDS_SYNC |
        I915_GPU_ENGINE_BLT_RING_NEEDS_COMPLETION;
    expected->execution_permitted = 0U;
    expected->dwords[0] = (0x31U << 23) | (1U << 8) | 1U;
    expected->dwords[1] = (uint32_t)batch->batch_virtual_address;
    expected->dwords[2] = (uint32_t)(batch->batch_virtual_address >> 32);
    expected->dwords[3] = 0U;
    return 0;
}

int i915_gpu_engine_build_blt_ring(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_blt_batch_image *batch,
    struct i915_gpu_engine_blt_ring_image *ring)
{
    struct i915_gpu_engine_blt_ring_image prepared;
    int result;

    if (ring == NULL) {
        gpu_log("I915_ENGINE: ERROR: BLT ring output required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if ((memory != NULL && gpu_engine_lrc_overlap(ring, sizeof(*ring),
            memory, sizeof(*memory))) ||
        (request != NULL && gpu_engine_lrc_overlap(ring, sizeof(*ring),
            request, sizeof(*request))) ||
        (ppgtt != NULL && gpu_engine_lrc_overlap(ring, sizeof(*ring),
            ppgtt, sizeof(*ppgtt))) ||
        (batch != NULL && gpu_engine_lrc_overlap(ring, sizeof(*ring),
            batch, sizeof(*batch)))) {
        gpu_log("I915_ENGINE: ERROR: BLT ring output overlaps inputs\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = gpu_engine_blt_ring_expected(vendor, device, generation,
        memory, request, ppgtt, batch, &prepared);
    if (result != 0)
        return result;
    *ring = prepared;
    return 0;
}

int i915_gpu_engine_verify_blt_ring(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_blt_batch_image *batch,
    const struct i915_gpu_engine_blt_ring_image *ring)
{
    struct i915_gpu_engine_blt_ring_image expected;
    int result;

    if (ring == NULL ||
        (memory != NULL && gpu_engine_lrc_overlap(ring, sizeof(*ring),
            memory, sizeof(*memory))) ||
        (request != NULL && gpu_engine_lrc_overlap(ring, sizeof(*ring),
            request, sizeof(*request))) ||
        (ppgtt != NULL && gpu_engine_lrc_overlap(ring, sizeof(*ring),
            ppgtt, sizeof(*ppgtt))) ||
        (batch != NULL && gpu_engine_lrc_overlap(ring, sizeof(*ring),
            batch, sizeof(*batch)))) {
        gpu_log("I915_ENGINE: ERROR: BLT ring verify arguments invalid\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = gpu_engine_blt_ring_expected(vendor, device, generation,
        memory, request, ppgtt, batch, &expected);
    if (result != 0)
        return result;
    if (ring->generation != expected.generation ||
        ring->ring_virtual_address != expected.ring_virtual_address ||
        ring->batch_virtual_address != expected.batch_virtual_address ||
        ring->ring_bytes != expected.ring_bytes ||
        ring->head != expected.head || ring->tail != expected.tail ||
        ring->dword_count != expected.dword_count ||
        ring->missing_dependencies != expected.missing_dependencies ||
        ring->execution_permitted != expected.execution_permitted ||
        memcmp(ring->dwords, expected.dwords, sizeof(expected.dwords)) != 0) {
        gpu_log("I915_ENGINE: ERROR: BLT ring RAM image mismatch\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    return 0;
}

static uint32_t gpu_engine_lri_header(uint32_t count)
{
    return 0x11000000U | (2U * count - 1U) | 0x00081000U;
}

static uint32_t gpu_engine_lrc_expected_dword(
    const struct i915_gpu_engine_context_plan *context,
    uint32_t dword, int *known_value)
{
    uint32_t i;

    *known_value = 0;
    if (dword == 1U)
        return gpu_engine_lri_header(13U);
    if (dword == 33U)
        return gpu_engine_lri_header(9U);
    for (i = 0U; i < context->slot_count; i++) {
        const struct i915_gpu_engine_context_slot *slot = &context->slots[i];
        if (dword == slot->value_dword - 1U)
            return slot->register_offset;
        if (dword == slot->value_dword) {
            *known_value = slot->value_known != 0U;
            return slot->value_known ? slot->value : 0U;
        }
    }
    return 0U;
}

static int gpu_engine_lrc_validate_inputs(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    struct i915_gpu_engine_init_plan *plan)
{
    uint32_t i;
    int result;

    if (memory == NULL || request == NULL || ppgtt == NULL || plan == NULL ||
        generation == 0ULL) {
        gpu_log("I915_ENGINE: ERROR: LRC image inputs/generation required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_plan_init_ppgtt(vendor, device, generation,
        memory, request, ppgtt, plan);
    if (result != 0)
        return result;
    if (plan->context.slot_count != I915_GPU_ENGINE_CONTEXT_SLOTS ||
        plan->context.missing_dependencies == 0U ||
        plan->context.execution_permitted != 0U ||
        plan->context.slots[8].value_known != 0U ||
        plan->context.slots[9].value_known != 0U ||
        plan->context.slots[13].value_known != 0U) {
        gpu_log("I915_ENGINE: ERROR: unresolved LRC values not marked\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    for (i = 14U; i < I915_GPU_ENGINE_CONTEXT_SLOTS; i++) {
        if (plan->context.slots[i].value_known == 0U) {
            gpu_log("I915_ENGINE: ERROR: PPGTT root not bound in LRC plan\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    return 0;
}

int i915_gpu_engine_build_lrc_state(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    struct i915_gpu_engine_lrc_state_image *image)
{
    struct i915_gpu_engine_init_plan plan;
    uint32_t i;
    int known, result;

    if (image == NULL) {
        gpu_log("I915_ENGINE: ERROR: LRC image output required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if ((memory != NULL &&
         gpu_engine_lrc_overlap(image, sizeof(*image), memory, sizeof(*memory))) ||
        (request != NULL &&
         gpu_engine_lrc_overlap(image, sizeof(*image), request, sizeof(*request))) ||
        (ppgtt != NULL &&
         gpu_engine_lrc_overlap(image, sizeof(*image), ppgtt, sizeof(*ppgtt)))) {
        gpu_log("I915_ENGINE: ERROR: LRC image overlaps its inputs\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = gpu_engine_lrc_validate_inputs(vendor, device, generation,
        memory, request, ppgtt, &plan);
    if (result != 0)
        return result;
    /* All fallible validation is complete; write the large result in place
     * instead of placing a 4 KiB page on the caller's task stack. */
    memset(image, 0, sizeof(*image));
    image->generation = generation;
    image->per_context_hwsp_aperture =
        plan.context.per_context_hwsp_aperture;
    image->pml4_physical = request->table_physical[0];
    image->dword_count = I915_GPU_ENGINE_LRC_STATE_DWORDS;
    image->missing_dependencies = plan.context.missing_dependencies;
    image->execution_permitted = 0U;
    for (i = 0U; i < I915_GPU_ENGINE_LRC_STATE_DWORDS; i++) {
        image->dwords[i] =
            gpu_engine_lrc_expected_dword(&plan.context, i, &known);
        if (known)
            image->known_values[i / 32U] |= 1U << (i % 32U);
    }
    return 0;
}

int i915_gpu_engine_verify_lrc_state(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *image)
{
    struct i915_gpu_engine_init_plan plan;
    uint32_t i;
    int known, result;

    if (image == NULL) {
        gpu_log("I915_ENGINE: ERROR: LRC verification image required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if ((memory != NULL &&
         gpu_engine_lrc_overlap(image, sizeof(*image), memory, sizeof(*memory))) ||
        (request != NULL &&
         gpu_engine_lrc_overlap(image, sizeof(*image), request, sizeof(*request))) ||
        (ppgtt != NULL &&
         gpu_engine_lrc_overlap(image, sizeof(*image), ppgtt, sizeof(*ppgtt)))) {
        gpu_log("I915_ENGINE: ERROR: LRC verification inputs overlap\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = gpu_engine_lrc_validate_inputs(vendor, device, generation,
        memory, request, ppgtt, &plan);
    if (result != 0)
        return result;
    if (image->generation != generation ||
        image->per_context_hwsp_aperture !=
            plan.context.per_context_hwsp_aperture ||
        image->pml4_physical != request->table_physical[0] ||
        image->dword_count != I915_GPU_ENGINE_LRC_STATE_DWORDS ||
        image->missing_dependencies != plan.context.missing_dependencies ||
        image->execution_permitted != 0U) {
        gpu_log("I915_ENGINE: ERROR: LRC metadata/permission mismatch\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    for (i = 0U; i < I915_GPU_ENGINE_LRC_STATE_DWORDS; i++) {
        uint32_t expected =
            gpu_engine_lrc_expected_dword(&plan.context, i, &known);
        uint32_t mask = 1U << (i % 32U);
        if (image->dwords[i] != expected ||
            ((image->known_values[i / 32U] & mask) != 0U) != known) {
            gpu_log("I915_ENGINE: ERROR: LRC RAM state mismatch\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    return 0;
}

static int gpu_engine_runtime_validate(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    struct i915_gpu_engine_init_plan *plan)
{
    int result;

    if (memory == NULL || request == NULL || ppgtt == NULL ||
        lrc_state == NULL || plan == NULL || generation == 0ULL) {
        gpu_log("I915_ENGINE: ERROR: runtime image inputs required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (vendor != GPU_TEST_VENDOR_INTEL || device != GPU_TEST_DEVICE_ADL_N) {
        gpu_log("I915_ENGINE: ERROR: runtime image limited to 8086:46D2\r\n");
        return I915_GPU_ENGINE_ERR_DEVICE;
    }
    result = i915_gpu_engine_verify_lrc_state(vendor, device, generation,
        memory, request, ppgtt, lrc_state);
    if (result != 0)
        return result;
    result = i915_gpu_engine_plan_init_ppgtt(vendor, device, generation,
        memory, request, ppgtt, plan);
    if (result != 0)
        return result;
    if (plan->context.ring_bytes != I915_GPU_ENGINE_RING_BYTES ||
        plan->context.ring_aperture > 0xFFFFC000U ||
        (plan->context.ring_aperture & 4095U) != 0U ||
        plan->context.per_context_hwsp_aperture > 0xFFFFF000U ||
        (plan->context.per_context_hwsp_aperture & 4095U) != 0U ||
        plan->context.missing_dependencies == 0U ||
        plan->context.execution_permitted != 0U) {
        gpu_log("I915_ENGINE: ERROR: runtime image layout is incomplete\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    return 0;
}

static int gpu_engine_runtime_output_overlap(
    const struct i915_gpu_engine_runtime_image *image,
    const void *input, size_t input_bytes)
{
    return input != NULL && gpu_engine_lrc_overlap(image, sizeof(*image),
                                                    input, input_bytes);
}

int i915_gpu_engine_build_runtime_image(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    struct i915_gpu_engine_runtime_image *image)
{
    struct i915_gpu_engine_init_plan plan;
    uint32_t i;
    int result;

    if (image == NULL) {
        gpu_log("I915_ENGINE: ERROR: runtime image output required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (gpu_engine_runtime_output_overlap(image, memory, sizeof(*memory)) ||
        gpu_engine_runtime_output_overlap(image, request, sizeof(*request)) ||
        gpu_engine_runtime_output_overlap(image, ppgtt, sizeof(*ppgtt)) ||
        gpu_engine_runtime_output_overlap(image, lrc_state, sizeof(*lrc_state))) {
        gpu_log("I915_ENGINE: ERROR: runtime image overlaps an input\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = gpu_engine_runtime_validate(vendor, device, generation, memory,
        request, ppgtt, lrc_state, &plan);
    if (result != 0)
        return result;
    /* Validation is complete; populate output in place without a 20 KiB
     * temporary stack image. The zero buffers contain no executable commands. */
    memset(image, 0, sizeof(*image));
    image->generation = generation;
    image->pphwsp_aperture = plan.context.per_context_hwsp_aperture;
    image->pphwsp_bytes = GPU_TEST_PAGE_SIZE;
    image->ring_aperture = plan.context.ring_aperture;
    image->ring_bytes = I915_GPU_ENGINE_RING_BYTES;
    image->ring_head = 0U;
    image->ring_tail = 0U;
    image->ring_control = (I915_GPU_ENGINE_RING_BYTES -
        GPU_TEST_PAGE_SIZE) | 1U;
    image->missing_dependencies =
        I915_GPU_ENGINE_RUNTIME_NEEDS_OWNERSHIP |
        I915_GPU_ENGINE_RUNTIME_NEEDS_CPU_GPU_SYNC |
        I915_GPU_ENGINE_RUNTIME_NEEDS_WORKAROUNDS |
        I915_GPU_ENGINE_RUNTIME_NEEDS_COMPLETION;
    image->execution_permitted = 0U;
    for (i = 0U; i < I915_GPU_ENGINE_PPHWSP_DWORDS; i++)
        image->pphwsp[i] = 0U;
    for (i = 0U; i < I915_GPU_ENGINE_RING_DWORDS; i++)
        image->ring[i] = 0U;
    return 0;
}

int i915_gpu_engine_verify_runtime_image(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_runtime_image *image)
{
    struct i915_gpu_engine_init_plan plan;
    uint32_t i;
    int result;

    if (image == NULL) {
        gpu_log("I915_ENGINE: ERROR: runtime verification image required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (gpu_engine_runtime_output_overlap(image, memory, sizeof(*memory)) ||
        gpu_engine_runtime_output_overlap(image, request, sizeof(*request)) ||
        gpu_engine_runtime_output_overlap(image, ppgtt, sizeof(*ppgtt)) ||
        gpu_engine_runtime_output_overlap(image, lrc_state, sizeof(*lrc_state))) {
        gpu_log("I915_ENGINE: ERROR: runtime verify inputs overlap image\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = gpu_engine_runtime_validate(vendor, device, generation, memory,
        request, ppgtt, lrc_state, &plan);
    if (result != 0)
        return result;
    if (image->generation != generation ||
        image->pphwsp_aperture != plan.context.per_context_hwsp_aperture ||
        image->pphwsp_bytes != GPU_TEST_PAGE_SIZE ||
        image->ring_aperture != plan.context.ring_aperture ||
        image->ring_bytes != I915_GPU_ENGINE_RING_BYTES ||
        image->ring_head != 0U || image->ring_tail != 0U ||
        image->ring_control != ((I915_GPU_ENGINE_RING_BYTES -
            GPU_TEST_PAGE_SIZE) | 1U) ||
        image->missing_dependencies !=
            (I915_GPU_ENGINE_RUNTIME_NEEDS_OWNERSHIP |
             I915_GPU_ENGINE_RUNTIME_NEEDS_CPU_GPU_SYNC |
             I915_GPU_ENGINE_RUNTIME_NEEDS_WORKAROUNDS |
             I915_GPU_ENGINE_RUNTIME_NEEDS_COMPLETION) ||
        image->execution_permitted != 0U) {
        gpu_log("I915_ENGINE: ERROR: runtime image metadata/permission mismatch\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    for (i = 0U; i < I915_GPU_ENGINE_PPHWSP_DWORDS; i++) {
        if (image->pphwsp[i] != 0U) {
            gpu_log("I915_ENGINE: ERROR: per-context HWSP is not zeroed\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    for (i = 0U; i < I915_GPU_ENGINE_RING_DWORDS; i++) {
        if (image->ring[i] != 0U) {
            gpu_log("I915_ENGINE: ERROR: ring contains unexpected command/data\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    return 0;
}

int i915_gpu_engine_build_full_frame_plan(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_runtime_image *runtime,
    const struct i915_gpu_engine_blt_batch_image *batch,
    const struct i915_gpu_engine_blt_ring_image *ring,
    struct i915_gpu_engine_full_frame_plan *plan)
{
    struct i915_gpu_engine_full_frame_plan prepared;
    int result;

    if (memory == NULL || request == NULL || ppgtt == NULL ||
        lrc_state == NULL || runtime == NULL || batch == NULL ||
        ring == NULL || plan == NULL || generation == 0ULL) {
        gpu_log("I915_ENGINE: ERROR: full-frame plan inputs required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (gpu_engine_lrc_overlap(plan, sizeof(*plan), memory, sizeof(*memory)) ||
        gpu_engine_lrc_overlap(plan, sizeof(*plan), request, sizeof(*request)) ||
        gpu_engine_lrc_overlap(plan, sizeof(*plan), ppgtt, sizeof(*ppgtt)) ||
        gpu_engine_lrc_overlap(plan, sizeof(*plan), lrc_state, sizeof(*lrc_state)) ||
        gpu_engine_lrc_overlap(plan, sizeof(*plan), runtime, sizeof(*runtime)) ||
        gpu_engine_lrc_overlap(plan, sizeof(*plan), batch, sizeof(*batch)) ||
        gpu_engine_lrc_overlap(plan, sizeof(*plan), ring, sizeof(*ring))) {
        gpu_log("I915_ENGINE: ERROR: full-frame output overlaps inputs\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_verify_ppgtt(vendor, device, request, ppgtt);
    if (result != 0)
        return result;
    if (request->generation != generation ||
        request->mapping_count != 1537U) {
        gpu_log("I915_ENGINE: ERROR: full-frame PPGTT generation/count mismatch\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    result = i915_gpu_engine_verify_lrc_state(vendor, device, generation,
        memory, request, ppgtt, lrc_state);
    if (result != 0)
        return result;
    result = i915_gpu_engine_verify_runtime_image(vendor, device, generation,
        memory, request, ppgtt, lrc_state, runtime);
    if (result != 0)
        return result;
    result = i915_gpu_engine_verify_blt_batch(vendor, device, generation,
        memory, request, ppgtt, batch);
    if (result != 0)
        return result;
    result = i915_gpu_engine_verify_blt_ring(vendor, device, generation,
        memory, request, ppgtt, batch, ring);
    if (result != 0)
        return result;

    memset(&prepared, 0, sizeof(prepared));
    prepared.generation = generation;
    prepared.batch_virtual_address = batch->batch_virtual_address;
    prepared.source_virtual_address = batch->source_virtual_address;
    prepared.destination_virtual_address = batch->destination_virtual_address;
    prepared.ring_virtual_address = ring->ring_virtual_address;
    prepared.width = I915_GPU_ENGINE_FRAME_WIDTH;
    prepared.height = I915_GPU_ENGINE_FRAME_HEIGHT;
    prepared.bytes_per_pixel = 4U;
    prepared.frame_bytes = I915_GPU_ENGINE_FRAME_BYTES;
    prepared.mapping_count = request->mapping_count;
    prepared.ppgtt_table_count = I915_GPU_ENGINE_PPGTT_TABLES;
    prepared.ring_head = ring->head;
    prepared.ring_tail = ring->tail;
    prepared.missing_dependencies =
        I915_GPU_ENGINE_FRAME_PLAN_ALL_DEPENDENCIES;
    prepared.execution_permitted = 0U;
    *plan = prepared;
    return 0;
}

int i915_gpu_engine_verify_full_frame_plan(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_runtime_image *runtime,
    const struct i915_gpu_engine_blt_batch_image *batch,
    const struct i915_gpu_engine_blt_ring_image *ring,
    const struct i915_gpu_engine_full_frame_plan *plan)
{
    struct i915_gpu_engine_full_frame_plan expected;
    int result;

    if (plan == NULL ||
        (memory != NULL && gpu_engine_lrc_overlap(plan, sizeof(*plan),
            memory, sizeof(*memory))) ||
        (request != NULL && gpu_engine_lrc_overlap(plan, sizeof(*plan),
            request, sizeof(*request))) ||
        (ppgtt != NULL && gpu_engine_lrc_overlap(plan, sizeof(*plan),
            ppgtt, sizeof(*ppgtt))) ||
        (lrc_state != NULL && gpu_engine_lrc_overlap(plan, sizeof(*plan),
            lrc_state, sizeof(*lrc_state))) ||
        (runtime != NULL && gpu_engine_lrc_overlap(plan, sizeof(*plan),
            runtime, sizeof(*runtime))) ||
        (batch != NULL && gpu_engine_lrc_overlap(plan, sizeof(*plan),
            batch, sizeof(*batch))) ||
        (ring != NULL && gpu_engine_lrc_overlap(plan, sizeof(*plan),
            ring, sizeof(*ring)))) {
        gpu_log("I915_ENGINE: ERROR: full-frame verify arguments invalid\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_build_full_frame_plan(vendor, device, generation,
        memory, request, ppgtt, lrc_state, runtime, batch, ring, &expected);
    if (result != 0)
        return result;
    if (plan->generation != expected.generation ||
        plan->batch_virtual_address != expected.batch_virtual_address ||
        plan->source_virtual_address != expected.source_virtual_address ||
        plan->destination_virtual_address != expected.destination_virtual_address ||
        plan->ring_virtual_address != expected.ring_virtual_address ||
        plan->width != expected.width || plan->height != expected.height ||
        plan->bytes_per_pixel != expected.bytes_per_pixel ||
        plan->frame_bytes != expected.frame_bytes ||
        plan->mapping_count != expected.mapping_count ||
        plan->ppgtt_table_count != expected.ppgtt_table_count ||
        plan->ring_head != expected.ring_head ||
        plan->ring_tail != expected.ring_tail ||
        plan->missing_dependencies != expected.missing_dependencies ||
        plan->execution_permitted != expected.execution_permitted) {
        gpu_log("I915_ENGINE: ERROR: full-frame plan mismatch\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    return 0;
}

static uint32_t gpu_engine_frame_test_pixel(uint32_t x)
{
    static const uint32_t colors[8] = {
        0xFFFFFFFFU, 0xFFFFFF00U, 0xFF00FFFFU, 0xFF00FF00U,
        0xFFFF00FFU, 0xFFFF0000U, 0xFF0000FFU, 0xFF000000U
    };
    uint32_t bar = (uint64_t)x * 8U / I915_GPU_ENGINE_FRAME_WIDTH;
    return colors[bar];
}

int i915_gpu_engine_fill_frame_test_pattern(uint32_t *pixels,
    uint32_t pixel_count)
{
    uint32_t y, x;

    if (pixels == NULL || pixel_count != I915_GPU_ENGINE_FRAME_PIXELS) {
        gpu_log("I915_ENGINE: ERROR: frame test pattern buffer/size invalid\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    for (y = 0U; y < I915_GPU_ENGINE_FRAME_HEIGHT; y++) {
        for (x = 0U; x < I915_GPU_ENGINE_FRAME_WIDTH; x++)
            pixels[y * I915_GPU_ENGINE_FRAME_WIDTH + x] =
                gpu_engine_frame_test_pixel(x);
    }
    return 0;
}

int i915_gpu_engine_verify_frame_test_pattern(const uint32_t *pixels,
    uint32_t pixel_count)
{
    uint32_t y, x;

    if (pixels == NULL || pixel_count != I915_GPU_ENGINE_FRAME_PIXELS) {
        gpu_log("I915_ENGINE: ERROR: frame test pattern verify buffer/size invalid\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    for (y = 0U; y < I915_GPU_ENGINE_FRAME_HEIGHT; y++) {
        for (x = 0U; x < I915_GPU_ENGINE_FRAME_WIDTH; x++) {
            if (pixels[y * I915_GPU_ENGINE_FRAME_WIDTH + x] !=
                gpu_engine_frame_test_pixel(x)) {
                gpu_log("I915_ENGINE: ERROR: frame test pattern mismatch\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
        }
    }
    return 0;
}

static int gpu_engine_blt_ring_payload_inputs(
    uint32_t vendor, uint32_t device, uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_runtime_image *runtime,
    const struct i915_gpu_engine_blt_batch_image *batch,
    const struct i915_gpu_engine_blt_ring_image *ring)
{
    int result;

    if (memory == NULL || request == NULL || ppgtt == NULL ||
        lrc_state == NULL ||
        runtime == NULL || batch == NULL || ring == NULL ||
        generation == 0ULL) {
        gpu_log("I915_ENGINE: ERROR: ring payload inputs required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_verify_lrc_state(vendor, device, generation,
        memory, request, ppgtt, lrc_state);
    if (result != 0)
        return result;
    result = i915_gpu_engine_verify_runtime_image(vendor, device, generation,
        memory, request, ppgtt, lrc_state, runtime);
    if (result != 0)
        return result;
    return i915_gpu_engine_verify_blt_ring(vendor, device, generation,
        memory, request, ppgtt, batch, ring);
}

int i915_gpu_engine_build_blt_ring_payload(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_runtime_image *runtime,
    const struct i915_gpu_engine_blt_batch_image *batch,
    const struct i915_gpu_engine_blt_ring_image *ring,
    struct i915_gpu_engine_blt_ring_payload *payload)
{
    uint32_t i;
    int result;

    if (payload == NULL ||
        (memory != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            memory, sizeof(*memory))) ||
        (request != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            request, sizeof(*request))) ||
        (ppgtt != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            ppgtt, sizeof(*ppgtt))) ||
        (lrc_state != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            lrc_state, sizeof(*lrc_state))) ||
        (runtime != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            runtime, sizeof(*runtime))) ||
        (batch != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            batch, sizeof(*batch))) ||
        (ring != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            ring, sizeof(*ring)))) {
        gpu_log("I915_ENGINE: ERROR: ring payload output/inputs invalid\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = gpu_engine_blt_ring_payload_inputs(vendor, device, generation,
        memory, request, ppgtt, lrc_state, runtime, batch, ring);
    if (result != 0)
        return result;

    memset(payload, 0, sizeof(*payload));
    payload->generation = generation;
    payload->ring_virtual_address = ring->ring_virtual_address;
    payload->batch_virtual_address = ring->batch_virtual_address;
    payload->ring_bytes = I915_GPU_ENGINE_RING_BYTES;
    payload->head = 0U;
    payload->tail = I915_GPU_ENGINE_BLT_RING_DWORDS * sizeof(uint32_t);
    payload->dword_count = I915_GPU_ENGINE_BLT_RING_DWORDS;
    payload->missing_dependencies =
        I915_GPU_ENGINE_BLT_RING_NEEDS_OWNERSHIP |
        I915_GPU_ENGINE_BLT_RING_NEEDS_RING_BACKING |
        I915_GPU_ENGINE_BLT_RING_NEEDS_SYNC |
        I915_GPU_ENGINE_BLT_RING_NEEDS_COMPLETION;
    payload->execution_permitted = 0U;
    for (i = 0U; i < I915_GPU_ENGINE_BLT_RING_DWORDS; i++)
        payload->dwords[i] = ring->dwords[i];
    return 0;
}

int i915_gpu_engine_verify_blt_ring_payload(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_runtime_image *runtime,
    const struct i915_gpu_engine_blt_batch_image *batch,
    const struct i915_gpu_engine_blt_ring_image *ring,
    const struct i915_gpu_engine_blt_ring_payload *payload)
{
    uint32_t i;
    int result;

    if (payload == NULL ||
        (memory != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            memory, sizeof(*memory))) ||
        (request != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            request, sizeof(*request))) ||
        (ppgtt != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            ppgtt, sizeof(*ppgtt))) ||
        (lrc_state != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            lrc_state, sizeof(*lrc_state))) ||
        (runtime != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            runtime, sizeof(*runtime))) ||
        (batch != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            batch, sizeof(*batch))) ||
        (ring != NULL && gpu_engine_lrc_overlap(payload, sizeof(*payload),
            ring, sizeof(*ring)))) {
        gpu_log("I915_ENGINE: ERROR: ring payload verification inputs invalid\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = gpu_engine_blt_ring_payload_inputs(vendor, device, generation,
        memory, request, ppgtt, lrc_state, runtime, batch, ring);
    if (result != 0)
        return result;
    if (payload->generation != generation ||
        payload->ring_virtual_address != ring->ring_virtual_address ||
        payload->batch_virtual_address != ring->batch_virtual_address ||
        payload->ring_bytes != I915_GPU_ENGINE_RING_BYTES ||
        payload->head != 0U ||
        payload->tail != I915_GPU_ENGINE_BLT_RING_DWORDS * sizeof(uint32_t) ||
        payload->dword_count != I915_GPU_ENGINE_BLT_RING_DWORDS ||
        payload->missing_dependencies != ring->missing_dependencies ||
        payload->execution_permitted != 0U) {
        gpu_log("I915_ENGINE: ERROR: ring payload metadata mismatch\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    for (i = 0U; i < I915_GPU_ENGINE_BLT_RING_PAYLOAD_DWORDS; i++) {
        uint32_t expected = i < I915_GPU_ENGINE_BLT_RING_DWORDS ?
            ring->dwords[i] : 0U;
        if (payload->dwords[i] != expected) {
            gpu_log("I915_ENGINE: ERROR: ring payload dword mismatch\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    return 0;
}

int i915_gpu_engine_verify_full_frame_package(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_runtime_image *runtime,
    const struct i915_gpu_engine_blt_batch_image *batch,
    const struct i915_gpu_engine_blt_batch_payload *batch_payload,
    const struct i915_gpu_engine_blt_ring_image *ring,
    const struct i915_gpu_engine_blt_ring_payload *ring_payload,
    const struct i915_gpu_engine_full_frame_plan *plan,
    const uint32_t *source_pixels, uint32_t pixel_count)
{
    const void *inputs[] = {
        memory, request, ppgtt, lrc_state, runtime, batch, batch_payload,
        ring, ring_payload, plan
    };
    const size_t input_sizes[] = {
        sizeof(*memory), sizeof(*request), sizeof(*ppgtt), sizeof(*lrc_state),
        sizeof(*runtime), sizeof(*batch), sizeof(*batch_payload), sizeof(*ring),
        sizeof(*ring_payload), sizeof(*plan)
    };
    uint32_t i, j;
    int result;

    if (source_pixels == NULL || pixel_count != I915_GPU_ENGINE_FRAME_PIXELS) {
        gpu_log("I915_ENGINE: ERROR: full-frame source pixels/size invalid\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    for (i = 0U; i < sizeof(inputs) / sizeof(inputs[0]); i++) {
        if (inputs[i] == NULL ||
            gpu_engine_lrc_overlap(source_pixels,
                (size_t)pixel_count * sizeof(*source_pixels),
                inputs[i], input_sizes[i])) {
            gpu_log("I915_ENGINE: ERROR: full-frame package inputs overlap\r\n");
            return I915_GPU_ENGINE_ERR_PARAM;
        }
        for (j = 0U; j < i; j++) {
            if (gpu_engine_lrc_overlap(inputs[i], input_sizes[i],
                                       inputs[j], input_sizes[j])) {
                gpu_log("I915_ENGINE: ERROR: full-frame package images overlap\r\n");
                return I915_GPU_ENGINE_ERR_PARAM;
            }
        }
    }
    result = i915_gpu_engine_verify_full_frame_plan(vendor, device, generation,
        memory, request, ppgtt, lrc_state, runtime, batch, ring, plan);
    if (result != 0)
        return result;
    result = i915_gpu_engine_verify_blt_batch_payload(vendor, device,
        generation, memory, request, ppgtt, batch, batch_payload);
    if (result != 0)
        return result;
    result = i915_gpu_engine_verify_blt_ring_payload(vendor, device,
        generation, memory, request, ppgtt, lrc_state, runtime, batch, ring,
        ring_payload);
    if (result != 0)
        return result;
    return i915_gpu_engine_verify_frame_test_pattern(source_pixels,
        pixel_count);
}

static int gpu_engine_descriptor_inputs(uint32_t vendor, uint32_t device,
    uint64_t generation, uint32_t software_context_id,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    uint32_t *context_aperture)
{
    struct i915_gpu_engine_init_plan plan;
    int result;

    if (memory == NULL || request == NULL || ppgtt == NULL ||
        lrc_state == NULL || context_aperture == NULL || generation == 0ULL ||
        software_context_id == 0U || software_context_id > 2046U) {
        gpu_log("I915_ENGINE: ERROR: invalid context descriptor inputs/ID\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (vendor != GPU_TEST_VENDOR_INTEL || device != GPU_TEST_DEVICE_ADL_N) {
        gpu_log("I915_ENGINE: ERROR: context descriptor limited to 8086:46D2\r\n");
        return I915_GPU_ENGINE_ERR_DEVICE;
    }
    result = i915_gpu_engine_verify_lrc_state(vendor, device, generation,
        memory, request, ppgtt, lrc_state);
    if (result != 0)
        return result;
    result = i915_gpu_engine_plan_init_ppgtt(vendor, device, generation,
        memory, request, ppgtt, &plan);
    if (result != 0)
        return result;
    if (plan.context.context_aperture > 0xFFFFF000U ||
        (plan.context.context_aperture & 4095U) != 0U ||
        plan.context.execution_permitted != 0U ||
        plan.missing_dependencies == 0U ||
        lrc_state->pml4_physical != request->table_physical[0]) {
        gpu_log("I915_ENGINE: ERROR: invalid context descriptor plan\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    *context_aperture = plan.context.context_aperture;
    return 0;
}

int i915_gpu_engine_build_context_descriptor(uint32_t vendor, uint32_t device,
    uint64_t generation, uint32_t software_context_id,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    struct i915_gpu_engine_context_descriptor *descriptor)
{
    struct i915_gpu_engine_context_descriptor prepared;
    uint32_t context_aperture;
    int result;

    if (descriptor == NULL) {
        gpu_log("I915_ENGINE: ERROR: context descriptor output required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if ((memory != NULL && gpu_engine_lrc_overlap(descriptor,
            sizeof(*descriptor), memory, sizeof(*memory))) ||
        (request != NULL && gpu_engine_lrc_overlap(descriptor,
            sizeof(*descriptor), request, sizeof(*request))) ||
        (ppgtt != NULL && gpu_engine_lrc_overlap(descriptor,
            sizeof(*descriptor), ppgtt, sizeof(*ppgtt))) ||
        (lrc_state != NULL && gpu_engine_lrc_overlap(descriptor,
            sizeof(*descriptor), lrc_state, sizeof(*lrc_state)))) {
        gpu_log("I915_ENGINE: ERROR: context descriptor overlaps input\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = gpu_engine_descriptor_inputs(vendor, device, generation,
        software_context_id, memory, request, ppgtt, lrc_state,
        &context_aperture);
    if (result != 0)
        return result;
    prepared.generation = generation;
    prepared.software_context_id = software_context_id;
    prepared.context_aperture = context_aperture;
    prepared.engine_class = 3U;
    prepared.engine_instance = 0U;
    prepared.descriptor = (uint64_t)context_aperture | 0x11DU |
        ((uint64_t)software_context_id << 37) |
        (3ULL << 61);
    prepared.missing_dependencies =
        I915_GPU_ENGINE_DESCRIPTOR_NEEDS_UNIQUE_ID |
        I915_GPU_ENGINE_CONTEXT_NEEDS_DESCRIPTOR;
    prepared.execution_permitted = 0U;
    *descriptor = prepared;
    return 0;
}

int i915_gpu_engine_verify_context_descriptor(uint32_t vendor, uint32_t device,
    uint64_t generation, uint32_t software_context_id,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_context_descriptor *descriptor)
{
    struct i915_gpu_engine_context_descriptor expected;
    int result;

    if (descriptor == NULL) {
        gpu_log("I915_ENGINE: ERROR: context descriptor verification input required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_build_context_descriptor(vendor, device,
        generation, software_context_id, memory, request, ppgtt, lrc_state,
        &expected);
    if (result != 0)
        return result;
    if (memcmp(descriptor, &expected, sizeof(expected)) != 0) {
        gpu_log("I915_ENGINE: ERROR: context descriptor candidate mismatch\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    return 0;
}

int i915_gpu_engine_build_allocated_context_descriptor(uint32_t vendor,
    uint32_t device, uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    struct i915_gpu_engine_context_id_pool *pool,
    struct i915_gpu_engine_context_descriptor *descriptor)
{
    struct i915_gpu_engine_context_id_pool prepared_pool;
    struct i915_gpu_engine_context_descriptor prepared_descriptor;
    uint32_t context_id;
    int result;

    if (pool == NULL || descriptor == NULL ||
        gpu_engine_lrc_overlap(pool, sizeof(*pool), descriptor,
            sizeof(*descriptor)) ||
        (memory != NULL && gpu_engine_lrc_overlap(pool, sizeof(*pool),
            memory, sizeof(*memory))) ||
        (request != NULL && gpu_engine_lrc_overlap(pool, sizeof(*pool),
            request, sizeof(*request))) ||
        (ppgtt != NULL && gpu_engine_lrc_overlap(pool, sizeof(*pool),
            ppgtt, sizeof(*ppgtt))) ||
        (lrc_state != NULL && gpu_engine_lrc_overlap(pool, sizeof(*pool),
            lrc_state, sizeof(*lrc_state)))) {
        gpu_log("I915_ENGINE: ERROR: allocated descriptor pool overlaps inputs/outputs\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    prepared_pool = *pool;
    result = i915_gpu_engine_allocate_context_id(generation, &prepared_pool,
        &context_id);
    if (result != 0)
        return result;
    result = i915_gpu_engine_build_context_descriptor(vendor, device,
        generation, context_id, memory, request, ppgtt, lrc_state,
        &prepared_descriptor);
    if (result != 0)
        return result;
    result = i915_gpu_engine_verify_context_descriptor(vendor, device,
        generation, context_id, memory, request, ppgtt, lrc_state,
        &prepared_descriptor);
    if (result != 0)
        return result;
    prepared_pool.descriptor_mask |= 1U << (context_id - 1U);
    prepared_pool.descriptor_apertures[context_id - 1U] =
        prepared_descriptor.context_aperture;
    prepared_pool.descriptor_values[context_id - 1U] =
        prepared_descriptor.descriptor;
    *pool = prepared_pool;
    *descriptor = prepared_descriptor;
    return 0;
}

int i915_gpu_engine_verify_allocated_context_descriptor(uint32_t vendor,
    uint32_t device, uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_context_id_pool *pool,
    const struct i915_gpu_engine_context_descriptor *descriptor)
{
    int result;

    if (pool == NULL || descriptor == NULL ||
        gpu_engine_lrc_overlap(pool, sizeof(*pool), descriptor,
            sizeof(*descriptor))) {
        gpu_log("I915_ENGINE: ERROR: allocated descriptor verify inputs invalid\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_verify_context_id_pool(generation, pool);
    if (result != 0)
        return result;
    if (descriptor->software_context_id == 0U ||
        descriptor->software_context_id > I915_GPU_ENGINE_CONTEXT_ID_MAX) {
        gpu_log("I915_ENGINE: ERROR: descriptor context ID is outside pool range\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    {
        uint32_t slot = descriptor->software_context_id - 1U;
        uint32_t bit = 1U << slot;
        if ((pool->allocated_mask & bit) == 0U ||
            (pool->descriptor_mask & bit) == 0U ||
            pool->descriptor_apertures[slot] != descriptor->context_aperture ||
            pool->descriptor_values[slot] != descriptor->descriptor) {
            gpu_log("I915_ENGINE: ERROR: descriptor is not registered in ID pool\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    return i915_gpu_engine_verify_context_descriptor(vendor, device,
        generation, descriptor->software_context_id, memory, request, ppgtt,
        lrc_state, descriptor);
}

int i915_gpu_engine_release_allocated_context_descriptor_if_unqueued(
    uint32_t vendor, uint32_t device, uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    struct i915_gpu_engine_context_id_pool *pool,
    const struct i915_gpu_engine_csb_port_state *ports,
    const struct i915_gpu_engine_context_descriptor *descriptor)
{
    struct i915_gpu_engine_context_id_pool prepared_pool;
    int result;

    if (pool == NULL || ports == NULL || descriptor == NULL ||
        gpu_engine_lrc_overlap(pool, sizeof(*pool), descriptor,
            sizeof(*descriptor)) ||
        (memory != NULL && gpu_engine_lrc_overlap(pool, sizeof(*pool),
            memory, sizeof(*memory))) ||
        (request != NULL && gpu_engine_lrc_overlap(pool, sizeof(*pool),
            request, sizeof(*request))) ||
        (ppgtt != NULL && gpu_engine_lrc_overlap(pool, sizeof(*pool),
            ppgtt, sizeof(*ppgtt))) ||
        (lrc_state != NULL && gpu_engine_lrc_overlap(pool, sizeof(*pool),
            lrc_state, sizeof(*lrc_state))) ||
        (memory != NULL && gpu_engine_lrc_overlap(descriptor,
            sizeof(*descriptor), memory, sizeof(*memory))) ||
        (request != NULL && gpu_engine_lrc_overlap(descriptor,
            sizeof(*descriptor), request, sizeof(*request))) ||
        (ppgtt != NULL && gpu_engine_lrc_overlap(descriptor,
            sizeof(*descriptor), ppgtt, sizeof(*ppgtt))) ||
        (lrc_state != NULL && gpu_engine_lrc_overlap(descriptor,
            sizeof(*descriptor), lrc_state, sizeof(*lrc_state))) ||
        gpu_engine_lrc_overlap(pool, sizeof(*pool), ports,
            sizeof(*ports)) ||
        gpu_engine_lrc_overlap(descriptor, sizeof(*descriptor), ports,
            sizeof(*ports))) {
        gpu_log("I915_ENGINE: ERROR: allocated descriptor release inputs overlap\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_verify_allocated_context_descriptor(vendor,
        device, generation, memory, request, ppgtt, lrc_state, pool,
        descriptor);
    if (result != 0)
        return result;
    prepared_pool = *pool;
    result = i915_gpu_engine_release_context_id_if_unqueued(generation,
        &prepared_pool, descriptor->software_context_id, ports);
    if (result != 0)
        return result;
    *pool = prepared_pool;
    return 0;
}

int i915_gpu_engine_build_csb(uint64_t generation, uint32_t hwsp_bytes,
    struct i915_gpu_engine_csb_state *state)
{
    struct i915_gpu_engine_csb_state prepared;
    uint32_t i;

    if (state == NULL || generation == 0ULL ||
        hwsp_bytes < I915_GPU_ENGINE_CSB_HWSP_BYTES) {
        gpu_log("I915_ENGINE: ERROR: CSB bootstrap needs output, generation, "
                "and 192-byte HWSP\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    memset(&prepared, 0, sizeof(prepared));
    prepared.generation = generation;
    prepared.write_pointer = I915_GPU_ENGINE_CSB_ENTRIES - 1U;
    prepared.head = I915_GPU_ENGINE_CSB_ENTRIES - 1U;
    prepared.csb_size = I915_GPU_ENGINE_CSB_ENTRIES;
    prepared.write_pointer_offset = 0xBCU;
    prepared.context_status_ptr_value = 0xFFFF0B0BU;
    prepared.missing_dependencies =
        I915_GPU_ENGINE_CSB_NEEDS_RUNTIME_PARSER |
        I915_GPU_ENGINE_CSB_NEEDS_IRQ_LIFECYCLE |
        I915_GPU_ENGINE_CSB_NEEDS_HW_HANDSHAKE;
    prepared.execution_permitted = 0U;
    for (i = I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4U;
         i < I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4U +
             I915_GPU_ENGINE_CSB_ENTRIES * 2U; i++)
        prepared.hwsp_words[i] = UINT32_MAX;
    prepared.hwsp_words[I915_GPU_ENGINE_CSB_WRITE_OFFSET / 4U] =
        I915_GPU_ENGINE_CSB_ENTRIES - 1U;
    *state = prepared;
    return 0;
}

int i915_gpu_engine_verify_csb(const struct i915_gpu_engine_csb_state *state)
{
    uint32_t i;

    if (state == NULL) {
        gpu_log("I915_ENGINE: ERROR: CSB verification input required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (state->generation == 0ULL ||
        state->write_pointer != I915_GPU_ENGINE_CSB_ENTRIES - 1U ||
        state->head != I915_GPU_ENGINE_CSB_ENTRIES - 1U ||
        state->csb_size != I915_GPU_ENGINE_CSB_ENTRIES ||
        state->write_pointer_offset != I915_GPU_ENGINE_CSB_WRITE_OFFSET ||
        state->context_status_ptr_value != 0xFFFF0B0BU ||
        state->missing_dependencies !=
            (I915_GPU_ENGINE_CSB_NEEDS_RUNTIME_PARSER |
             I915_GPU_ENGINE_CSB_NEEDS_IRQ_LIFECYCLE |
             I915_GPU_ENGINE_CSB_NEEDS_HW_HANDSHAKE) ||
        state->execution_permitted != 0U) {
        gpu_log("I915_ENGINE: ERROR: CSB metadata/permission mismatch\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    for (i = 0U; i < I915_GPU_ENGINE_CSB_WORDS; i++) {
        uint32_t expected = 0U;
        if (i >= I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4U &&
            i < I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4U +
                I915_GPU_ENGINE_CSB_ENTRIES * 2U)
            expected = UINT32_MAX;
        if (i == I915_GPU_ENGINE_CSB_WRITE_OFFSET / 4U)
            expected = I915_GPU_ENGINE_CSB_ENTRIES - 1U;
        if (state->hwsp_words[i] != expected) {
            gpu_log("I915_ENGINE: ERROR: CSB HWSP word differs from reset image\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    return 0;
}

static int gpu_engine_csb_ranges_overlap(const void *a, size_t a_bytes,
                                         const void *b, size_t b_bytes)
{
    uintptr_t a_start = (uintptr_t)a;
    uintptr_t b_start = (uintptr_t)b;

    if (a_bytes == 0U || b_bytes == 0U)
        return 0;
    return a_start <= b_start ? b_start - a_start < a_bytes :
                                a_start - b_start < b_bytes;
}

int i915_gpu_engine_init_context_id_pool(uint64_t generation,
    struct i915_gpu_engine_context_id_pool *pool)
{
    struct i915_gpu_engine_context_id_pool prepared;

    if (pool == NULL || generation == 0ULL) {
        gpu_log("I915_ENGINE: ERROR: invalid context ID pool init arguments\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    prepared.generation = generation;
    prepared.allocated_mask = 0U;
    prepared.allocated_count = 0U;
    prepared.descriptor_mask = 0U;
    memset(prepared.descriptor_apertures, 0,
        sizeof(prepared.descriptor_apertures));
    memset(prepared.descriptor_values, 0,
        sizeof(prepared.descriptor_values));
    *pool = prepared;
    return 0;
}

int i915_gpu_engine_verify_context_id_pool(uint64_t generation,
    const struct i915_gpu_engine_context_id_pool *pool)
{
    uint32_t mask, count = 0U;

    if (pool == NULL || generation == 0ULL) {
        gpu_log("I915_ENGINE: ERROR: context ID pool required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (pool->generation != generation ||
        (pool->allocated_mask & ~I915_GPU_ENGINE_CONTEXT_ID_POOL_MASK) != 0U ||
        (pool->descriptor_mask & ~pool->allocated_mask) != 0U) {
        gpu_log("I915_ENGINE: ERROR: context ID pool metadata is invalid\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    for (mask = 0U; mask < I915_GPU_ENGINE_CONTEXT_ID_MAX; mask++) {
        uint32_t id = mask + 1U;
        uint32_t bit = 1U << mask;
        int descriptor_registered = (pool->descriptor_mask & bit) != 0U;
        uint64_t expected_descriptor;

        if (!descriptor_registered) {
            if (pool->descriptor_apertures[mask] != 0U ||
                pool->descriptor_values[mask] != 0ULL) {
                gpu_log("I915_ENGINE: ERROR: stale context descriptor registry data\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
            continue;
        }
        if (pool->descriptor_apertures[mask] > 0xFFFFF000U ||
            (pool->descriptor_apertures[mask] & 4095U) != 0U) {
            gpu_log("I915_ENGINE: ERROR: registered descriptor aperture is invalid\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        expected_descriptor =
            (uint64_t)pool->descriptor_apertures[mask] | 0x11DU |
            ((uint64_t)id << 37) | (3ULL << 61);
        if (pool->descriptor_values[mask] != expected_descriptor) {
            gpu_log("I915_ENGINE: ERROR: registered descriptor value is invalid\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    mask = pool->allocated_mask;
    while (mask != 0U) {
        count += mask & 1U;
        mask >>= 1;
    }
    if (count != pool->allocated_count ||
        count > I915_GPU_ENGINE_CONTEXT_ID_MAX) {
        gpu_log("I915_ENGINE: ERROR: context ID pool count is inconsistent\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    return 0;
}

int i915_gpu_engine_allocate_context_id(uint64_t generation,
    struct i915_gpu_engine_context_id_pool *pool, uint32_t *context_id)
{
    uint32_t id;
    int result;

    if (pool == NULL || context_id == NULL ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), context_id,
            sizeof(*context_id))) {
        gpu_log("I915_ENGINE: ERROR: invalid context ID allocation outputs\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_verify_context_id_pool(generation, pool);
    if (result != 0)
        return result;
    for (id = 1U; id <= I915_GPU_ENGINE_CONTEXT_ID_MAX; id++) {
        uint32_t bit = 1U << (id - 1U);
        if ((pool->allocated_mask & bit) == 0U) {
            pool->allocated_mask |= bit;
            pool->allocated_count++;
            *context_id = id;
            return 0;
        }
    }
    gpu_log("I915_ENGINE: ERROR: context ID pool exhausted\r\n");
    return I915_GPU_ENGINE_ERR_STATE;
}

int i915_gpu_engine_release_context_id(uint64_t generation,
    struct i915_gpu_engine_context_id_pool *pool, uint32_t context_id)
{
    uint32_t bit;
    int result;

    if (pool == NULL || context_id == 0U ||
        context_id > I915_GPU_ENGINE_CONTEXT_ID_MAX) {
        gpu_log("I915_ENGINE: ERROR: invalid context ID release arguments\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_verify_context_id_pool(generation, pool);
    if (result != 0)
        return result;
    bit = 1U << (context_id - 1U);
    if ((pool->allocated_mask & bit) == 0U) {
        gpu_log("I915_ENGINE: ERROR: context ID is not allocated\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    pool->allocated_mask &= ~bit;
    pool->allocated_count--;
    pool->descriptor_mask &= ~bit;
    pool->descriptor_apertures[context_id - 1U] = 0U;
    pool->descriptor_values[context_id - 1U] = 0ULL;
    return 0;
}

int i915_gpu_engine_release_context_id_if_unqueued(uint64_t generation,
    struct i915_gpu_engine_context_id_pool *pool, uint32_t context_id,
    const struct i915_gpu_engine_csb_port_state *ports)
{
    uint32_t ids[I915_GPU_ENGINE_CSB_MAX_PORTS * 2U];
    uint32_t count = 0U, i, j;
    int result;

    if (pool == NULL || ports == NULL || context_id == 0U ||
        context_id > I915_GPU_ENGINE_CONTEXT_ID_MAX ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), ports,
            sizeof(*ports))) {
        gpu_log("I915_ENGINE: ERROR: invalid unqueued context ID release inputs\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_verify_context_id_pool(generation, pool);
    if (result != 0)
        return result;
    if (ports->generation != generation ||
        ports->active_count > I915_GPU_ENGINE_CSB_MAX_PORTS ||
        ports->pending_count > I915_GPU_ENGINE_CSB_MAX_PORTS) {
        gpu_log("I915_ENGINE: ERROR: invalid unqueued release port snapshot\r\n");
        return ports->generation == generation ?
            I915_GPU_ENGINE_ERR_PARAM : I915_GPU_ENGINE_ERR_STATE;
    }
    for (i = 0U; i < ports->active_count; i++)
        ids[count++] = ports->active_context_ids[i];
    for (i = 0U; i < ports->pending_count; i++)
        ids[count++] = ports->pending_context_ids[i];
    for (i = 0U; i < count; i++) {
        uint32_t id = ids[i];

        if (id == 0U || id > I915_GPU_ENGINE_CONTEXT_ID_MAX ||
            (pool->allocated_mask & (1U << (id - 1U))) == 0U) {
            gpu_log("I915_ENGINE: ERROR: unqueued release snapshot has invalid ID\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        for (j = 0U; j < i; j++) {
            if (ids[j] == id) {
                gpu_log("I915_ENGINE: ERROR: unqueued release snapshot has duplicate ID\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
        }
        if (id == context_id) {
            gpu_log("I915_ENGINE: ERROR: cannot release queued context ID\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    return i915_gpu_engine_release_context_id(generation, pool, context_id);
}

int i915_gpu_engine_context_id_is_allocated(uint64_t generation,
    const struct i915_gpu_engine_context_id_pool *pool, uint32_t context_id)
{
    int result;

    if (context_id == 0U || context_id > I915_GPU_ENGINE_CONTEXT_ID_MAX) {
        gpu_log("I915_ENGINE: ERROR: context ID is outside allocatable range\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_verify_context_id_pool(generation, pool);
    if (result != 0)
        return result;
    return (pool->allocated_mask & (1U << (context_id - 1U))) != 0U ? 1 : 0;
}

int i915_gpu_engine_init_csb_port_state(uint64_t generation,
    struct i915_gpu_engine_csb_port_state *ports)
{
    struct i915_gpu_engine_csb_port_state prepared;

    if (generation == 0ULL || ports == NULL) {
        gpu_log("I915_ENGINE: ERROR: invalid CSB port-state init arguments\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    memset(&prepared, 0, sizeof(prepared));
    prepared.generation = generation;
    *ports = prepared;
    return 0;
}

int i915_gpu_engine_init_completed_contexts(uint64_t generation,
    struct i915_gpu_engine_completed_contexts *completed)
{
    struct i915_gpu_engine_completed_contexts prepared;

    if (generation == 0ULL || completed == NULL) {
        gpu_log("I915_ENGINE: ERROR: invalid completed-context init arguments\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    memset(&prepared, 0, sizeof(prepared));
    prepared.generation = generation;
    *completed = prepared;
    return 0;
}

int i915_gpu_engine_init_descriptor_lifecycle(uint64_t generation,
    struct i915_gpu_engine_context_id_pool *pool,
    struct i915_gpu_engine_csb_port_state *ports,
    struct i915_gpu_engine_context_descriptor *active_descriptors,
    struct i915_gpu_engine_context_descriptor *pending_descriptors,
    struct i915_gpu_engine_completed_contexts *completed)
{
    struct i915_gpu_engine_context_id_pool prepared_pool;
    struct i915_gpu_engine_csb_port_state prepared_ports;
    struct i915_gpu_engine_context_descriptor prepared_active[
        I915_GPU_ENGINE_CSB_MAX_PORTS];
    struct i915_gpu_engine_context_descriptor prepared_pending[
        I915_GPU_ENGINE_CSB_MAX_PORTS];
    struct i915_gpu_engine_completed_contexts prepared_completed;

    if (generation == 0ULL || pool == NULL || ports == NULL ||
        active_descriptors == NULL || pending_descriptors == NULL ||
        completed == NULL ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), ports,
            sizeof(*ports)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), active_descriptors,
            sizeof(prepared_active)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), pending_descriptors,
            sizeof(prepared_pending)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), completed,
            sizeof(*completed)) ||
        gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), active_descriptors,
            sizeof(prepared_active)) ||
        gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), pending_descriptors,
            sizeof(prepared_pending)) ||
        gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), completed,
            sizeof(*completed)) ||
        gpu_engine_csb_ranges_overlap(active_descriptors,
            sizeof(prepared_active), pending_descriptors,
            sizeof(prepared_pending)) ||
        gpu_engine_csb_ranges_overlap(active_descriptors,
            sizeof(prepared_active), completed, sizeof(*completed)) ||
        gpu_engine_csb_ranges_overlap(pending_descriptors,
            sizeof(prepared_pending), completed, sizeof(*completed))) {
        gpu_log("I915_ENGINE: ERROR: invalid descriptor lifecycle init outputs\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    memset(&prepared_pool, 0, sizeof(prepared_pool));
    prepared_pool.generation = generation;
    memset(&prepared_ports, 0, sizeof(prepared_ports));
    prepared_ports.generation = generation;
    memset(prepared_active, 0, sizeof(prepared_active));
    memset(prepared_pending, 0, sizeof(prepared_pending));
    memset(&prepared_completed, 0, sizeof(prepared_completed));
    prepared_completed.generation = generation;

    *pool = prepared_pool;
    *ports = prepared_ports;
    memcpy(active_descriptors, prepared_active, sizeof(prepared_active));
    memcpy(pending_descriptors, prepared_pending, sizeof(prepared_pending));
    *completed = prepared_completed;
    return 0;
}

int i915_gpu_engine_verify_completed_contexts(uint64_t generation,
    const struct i915_gpu_engine_context_id_pool *pool,
    const struct i915_gpu_engine_csb_port_state *ports,
    const struct i915_gpu_engine_completed_contexts *completed)
{
    uint32_t i, j;
    int result;

    if (pool == NULL || ports == NULL || completed == NULL ||
        generation == 0ULL ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), ports,
            sizeof(*ports)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), completed,
            sizeof(*completed)) ||
        gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), completed,
            sizeof(*completed))) {
        gpu_log("I915_ENGINE: ERROR: completed descriptor ledger inputs overlap\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (completed->generation != generation ||
        completed->count > I915_GPU_ENGINE_COMPLETED_CONTEXT_MAX) {
        gpu_log("I915_ENGINE: ERROR: invalid completed descriptor ledger header\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    result = i915_gpu_engine_verify_csb_port_state(generation, pool, ports);
    if (result != 0)
        return result;
    result = i915_gpu_engine_verify_context_id_pool(generation, pool);
    if (result != 0)
        return result;
    for (i = 0U; i < completed->count; i++) {
        const struct i915_gpu_engine_context_descriptor *descriptor =
            &completed->descriptors[i];
        uint32_t id = descriptor->software_context_id;
        uint32_t slot, bit;
        uint64_t expected_descriptor;

        if (id == 0U || id > I915_GPU_ENGINE_CONTEXT_ID_MAX) {
            gpu_log("I915_ENGINE: ERROR: completed descriptor ID is invalid\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        slot = id - 1U;
        bit = 1U << slot;
        expected_descriptor =
            (uint64_t)pool->descriptor_apertures[slot] | 0x11DU |
            ((uint64_t)id << 37) | (3ULL << 61);
        if ((pool->allocated_mask & bit) == 0U ||
            (pool->descriptor_mask & bit) == 0U ||
            descriptor->generation != generation ||
            descriptor->context_aperture !=
                pool->descriptor_apertures[slot] ||
            descriptor->descriptor != expected_descriptor ||
            descriptor->engine_class != I915_GPU_ENGINE_CSB_BCS_ENGINE_CLASS ||
            descriptor->engine_instance !=
                I915_GPU_ENGINE_CSB_BCS_ENGINE_INSTANCE ||
            descriptor->missing_dependencies !=
                (I915_GPU_ENGINE_DESCRIPTOR_NEEDS_UNIQUE_ID |
                 I915_GPU_ENGINE_CONTEXT_NEEDS_DESCRIPTOR) ||
            descriptor->execution_permitted != 0U) {
            gpu_log("I915_ENGINE: ERROR: completed descriptor differs from pool registration\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        for (j = 0U; j < ports->active_count; j++) {
            if (ports->active_context_ids[j] == id) {
                gpu_log("I915_ENGINE: ERROR: completed ID is still active\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
        }
        for (j = 0U; j < ports->pending_count; j++) {
            if (ports->pending_context_ids[j] == id) {
                gpu_log("I915_ENGINE: ERROR: completed ID is still pending\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
        }
        for (j = 0U; j < i; j++) {
            if (completed->descriptors[j].software_context_id == id) {
                gpu_log("I915_ENGINE: ERROR: duplicate completed context ID\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
        }
    }
    for (i = completed->count; i < I915_GPU_ENGINE_COMPLETED_CONTEXT_MAX; i++) {
        static const struct i915_gpu_engine_context_descriptor zero_descriptor;

        if (memcmp(&completed->descriptors[i], &zero_descriptor,
                sizeof(zero_descriptor)) != 0) {
            gpu_log("I915_ENGINE: ERROR: completed ledger has stale unused entries\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    return 0;
}

int i915_gpu_engine_release_completed_contexts_if_quiescent(
    uint64_t generation,
    struct i915_gpu_engine_context_id_pool *pool,
    const struct i915_gpu_engine_csb_port_state *ports,
    struct i915_gpu_engine_completed_contexts *completed)
{
    struct i915_gpu_engine_context_id_pool prepared_pool;
    struct i915_gpu_engine_completed_contexts prepared_completed;
    uint32_t i;
    int result;

    if (pool == NULL || ports == NULL || completed == NULL ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), ports,
            sizeof(*ports)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), completed,
            sizeof(*completed)) ||
        gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), completed,
            sizeof(*completed))) {
        gpu_log("I915_ENGINE: ERROR: invalid completed context release inputs\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_verify_completed_contexts(generation, pool,
        ports, completed);
    if (result != 0)
        return result;

    prepared_pool = *pool;
    prepared_completed = *completed;
    for (i = 0U; i < completed->count; i++) {
        result = i915_gpu_engine_release_context_id_if_unqueued(generation,
            &prepared_pool,
            completed->descriptors[i].software_context_id, ports);
        if (result != 0)
            return result;
    }
    memset(&prepared_completed, 0, sizeof(prepared_completed));
    prepared_completed.generation = generation;
    result = i915_gpu_engine_verify_context_id_pool(generation,
        &prepared_pool);
    if (result != 0)
        return result;

    *pool = prepared_pool;
    *completed = prepared_completed;
    return 0;
}

int i915_gpu_engine_release_selected_completed_contexts_if_quiescent(
    uint64_t generation,
    struct i915_gpu_engine_context_id_pool *pool,
    const struct i915_gpu_engine_csb_port_state *ports,
    struct i915_gpu_engine_completed_contexts *completed,
    const uint32_t *context_ids, uint32_t context_count)
{
    struct i915_gpu_engine_context_id_pool prepared_pool;
    struct i915_gpu_engine_completed_contexts prepared_completed;
    uint32_t i, j;
    int result;

    if (pool == NULL || ports == NULL || completed == NULL ||
        context_ids == NULL || context_count == 0U ||
        context_count > I915_GPU_ENGINE_COMPLETED_CONTEXT_MAX ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), ports,
            sizeof(*ports)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), completed,
            sizeof(*completed)) ||
        gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), completed,
            sizeof(*completed)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), context_ids,
            (size_t)context_count * sizeof(*context_ids)) ||
        gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), context_ids,
            (size_t)context_count * sizeof(*context_ids)) ||
        gpu_engine_csb_ranges_overlap(completed, sizeof(*completed),
            context_ids, (size_t)context_count * sizeof(*context_ids))) {
        gpu_log("I915_ENGINE: ERROR: invalid selected completed-context release inputs\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_verify_completed_contexts(generation, pool,
        ports, completed);
    if (result != 0)
        return result;
    for (i = 0U; i < context_count; i++) {
        if (context_ids[i] == 0U ||
            context_ids[i] > I915_GPU_ENGINE_CONTEXT_ID_MAX) {
            gpu_log("I915_ENGINE: ERROR: selected release ID is invalid\r\n");
            return I915_GPU_ENGINE_ERR_PARAM;
        }
        for (j = 0U; j < i; j++) {
            if (context_ids[j] == context_ids[i]) {
                gpu_log("I915_ENGINE: ERROR: duplicate selected release ID\r\n");
                return I915_GPU_ENGINE_ERR_PARAM;
            }
        }
        for (j = 0U; j < completed->count; j++) {
            if (completed->descriptors[j].software_context_id ==
                    context_ids[i])
                break;
        }
        if (j == completed->count) {
            gpu_log("I915_ENGINE: ERROR: selected release ID is not in ledger\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    if (context_count > completed->count) {
        gpu_log("I915_ENGINE: ERROR: selected release count exceeds ledger\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }

    prepared_pool = *pool;
    prepared_completed = *completed;
    for (i = 0U; i < context_count; i++) {
        result = i915_gpu_engine_release_context_id_if_unqueued(generation,
            &prepared_pool, context_ids[i], ports);
        if (result != 0)
            return result;
    }
    prepared_completed.count = 0U;
    memset(prepared_completed.descriptors, 0,
        sizeof(prepared_completed.descriptors));
    for (i = 0U; i < completed->count; i++) {
        int selected = 0;

        for (j = 0U; j < context_count; j++) {
            if (completed->descriptors[i].software_context_id ==
                    context_ids[j]) {
                selected = 1;
                break;
            }
        }
        if (!selected)
            prepared_completed.descriptors[
                prepared_completed.count++] = completed->descriptors[i];
    }
    result = i915_gpu_engine_verify_completed_contexts(generation,
        &prepared_pool, ports, &prepared_completed);
    if (result != 0)
        return result;

    *pool = prepared_pool;
    *completed = prepared_completed;
    return 0;
}

int i915_gpu_engine_verify_csb_port_state(uint64_t generation,
    const struct i915_gpu_engine_context_id_pool *pool,
    const struct i915_gpu_engine_csb_port_state *ports)
{
    uint32_t ids[I915_GPU_ENGINE_CSB_MAX_PORTS * 2U];
    uint32_t count = 0U, i, j;
    int result;

    if (pool == NULL || ports == NULL || generation == 0ULL) {
        gpu_log("I915_ENGINE: ERROR: CSB port verification inputs required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), ports,
            sizeof(*ports))) {
        gpu_log("I915_ENGINE: ERROR: CSB port verification inputs overlap\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (ports->generation != generation) {
        gpu_log("I915_ENGINE: ERROR: stale CSB port-state generation\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    if (ports->active_count > I915_GPU_ENGINE_CSB_MAX_PORTS ||
        ports->pending_count > I915_GPU_ENGINE_CSB_MAX_PORTS) {
        gpu_log("I915_ENGINE: ERROR: CSB port queue exceeds capacity\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    result = i915_gpu_engine_verify_context_id_pool(generation, pool);
    if (result != 0)
        return result;
    for (i = 0U; i < I915_GPU_ENGINE_CSB_MAX_PORTS; i++) {
        if ((i < ports->active_count) !=
                (ports->active_context_ids[i] != 0U) ||
            (i < ports->pending_count) !=
                (ports->pending_context_ids[i] != 0U)) {
            gpu_log("I915_ENGINE: ERROR: CSB port queue has noncanonical slots\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        if (i < ports->active_count)
            ids[count++] = ports->active_context_ids[i];
        if (i < ports->pending_count)
            ids[count++] = ports->pending_context_ids[i];
    }
    for (i = 0U; i < count; i++) {
        uint32_t id = ids[i];
        uint32_t bit;

        if (id > I915_GPU_ENGINE_CONTEXT_ID_MAX) {
            gpu_log("I915_ENGINE: ERROR: CSB port context ID out of range\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        bit = 1U << (id - 1U);
        if ((pool->allocated_mask & bit) == 0U ||
            (pool->descriptor_mask & bit) == 0U) {
            gpu_log("I915_ENGINE: ERROR: CSB port ID lacks registered descriptor\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        for (j = 0U; j < i; j++) {
            if (ids[j] == id) {
                gpu_log("I915_ENGINE: ERROR: duplicate CSB port context ID\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
        }
    }
    return 0;
}

int i915_gpu_engine_csb_port_state_append_descriptor(uint64_t generation,
    const struct i915_gpu_engine_context_id_pool *pool,
    struct i915_gpu_engine_csb_port_state *ports,
    const struct i915_gpu_engine_context_descriptor *descriptor,
    uint32_t queue)
{
    struct i915_gpu_engine_csb_port_state prepared;
    uint32_t id, slot, i;
    int result;

    if (generation == 0ULL || pool == NULL || ports == NULL ||
        descriptor == NULL ||
        (queue != I915_GPU_ENGINE_CSB_PORT_ACTIVE &&
         queue != I915_GPU_ENGINE_CSB_PORT_PENDING) ||
        gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), pool,
            sizeof(*pool)) ||
        gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), descriptor,
            sizeof(*descriptor)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), descriptor,
            sizeof(*descriptor))) {
        gpu_log("I915_ENGINE: ERROR: invalid CSB descriptor append arguments\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (ports->generation != generation ||
        descriptor->generation != generation) {
        gpu_log("I915_ENGINE: ERROR: stale CSB descriptor/port generation\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    result = i915_gpu_engine_verify_csb_port_state(generation, pool, ports);
    if (result != 0)
        return result;
    id = descriptor->software_context_id;
    if (id == 0U || id > I915_GPU_ENGINE_CONTEXT_ID_MAX ||
        descriptor->engine_class != I915_GPU_ENGINE_CSB_BCS_ENGINE_CLASS ||
        descriptor->engine_instance != I915_GPU_ENGINE_CSB_BCS_ENGINE_INSTANCE ||
        descriptor->missing_dependencies !=
            (I915_GPU_ENGINE_DESCRIPTOR_NEEDS_UNIQUE_ID |
             I915_GPU_ENGINE_CONTEXT_NEEDS_DESCRIPTOR) ||
        descriptor->execution_permitted != 0U) {
        gpu_log("I915_ENGINE: ERROR: invalid BCS0 descriptor candidate\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    slot = id - 1U;
    if ((pool->allocated_mask & (1U << slot)) == 0U ||
        (pool->descriptor_mask & (1U << slot)) == 0U ||
        descriptor->context_aperture != pool->descriptor_apertures[slot] ||
        descriptor->descriptor != pool->descriptor_values[slot]) {
        gpu_log("I915_ENGINE: ERROR: descriptor candidate is not registered\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    for (i = 0U; i < ports->active_count; i++) {
        if (ports->active_context_ids[i] == id) {
            gpu_log("I915_ENGINE: ERROR: descriptor ID already queued\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    for (i = 0U; i < ports->pending_count; i++) {
        if (ports->pending_context_ids[i] == id) {
            gpu_log("I915_ENGINE: ERROR: descriptor ID already queued\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    prepared = *ports;
    if (queue == I915_GPU_ENGINE_CSB_PORT_ACTIVE) {
        if (prepared.active_count == I915_GPU_ENGINE_CSB_MAX_PORTS) {
            gpu_log("I915_ENGINE: ERROR: active CSB port queue is full\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        prepared.active_context_ids[prepared.active_count++] = id;
    } else {
        if (prepared.pending_count == I915_GPU_ENGINE_CSB_MAX_PORTS) {
            gpu_log("I915_ENGINE: ERROR: pending CSB port queue is full\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        prepared.pending_context_ids[prepared.pending_count++] = id;
    }
    *ports = prepared;
    return 0;
}

int i915_gpu_engine_csb_process_batch(
    uint64_t expected_generation,
    const struct i915_gpu_engine_csb_batch *batch,
    struct i915_gpu_engine_csb_result *result)
{
    struct i915_gpu_engine_csb_result prepared;
    uint32_t cursor, distance, i;

    if (batch == NULL || result == NULL || expected_generation == 0ULL ||
        batch->generation == 0ULL ||
        batch->head >= I915_GPU_ENGINE_CSB_ENTRIES ||
        batch->write_pointer >= I915_GPU_ENGINE_CSB_ENTRIES) {
        gpu_log("I915_ENGINE: ERROR: invalid CSB batch/generation/pointers\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (batch->generation != expected_generation) {
        gpu_log("I915_ENGINE: ERROR: stale CSB batch generation\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    distance = (batch->write_pointer + I915_GPU_ENGINE_CSB_ENTRIES -
        batch->head) % I915_GPU_ENGINE_CSB_ENTRIES;
    memset(&prepared, 0, sizeof(prepared));
    prepared.generation = batch->generation;
    prepared.next_head = batch->head;
    prepared.write_pointer = batch->write_pointer;
    prepared.events_consumed = 0U;
    prepared.queue_promotions = 0U;
    prepared.missing_dependencies =
        I915_GPU_ENGINE_CSB_NEEDS_RUNTIME_PARSER |
        I915_GPU_ENGINE_CSB_NEEDS_IRQ_LIFECYCLE |
        I915_GPU_ENGINE_CSB_NEEDS_HW_HANDSHAKE;
    prepared.execution_permitted = 0U;
    cursor = batch->head;
    for (i = 0U; i < distance; i++) {
        uint32_t next = (cursor + 1U) % I915_GPU_ENGINE_CSB_ENTRIES;
        uint64_t entry = batch->entries[next];
        uint32_t lower = (uint32_t)entry;
        uint32_t upper = (uint32_t)(entry >> 32);
        uint32_t context_to = (lower >> 15) & 0x7FFU;
        uint32_t context_away = (upper >> 15) & 0x7FFU;
        uint32_t context_to_counter = (lower >> 26) & 0x3FU;
        uint32_t context_away_counter = (upper >> 26) & 0x3FU;
        uint32_t switched_queue = lower & 1U;
        uint32_t semaphore_wait_mode = (lower >> 2) & 1U;
        uint32_t engine_class = (lower >> 3) & 7U;
        uint32_t engine_instance = (lower >> 6) & 0x3FU;
        uint32_t switch_detail = upper & 0xFU;
        uint32_t wait_detail = (upper >> 5) & 0x7FU;
        int to_valid, away_valid, promote;

        if (entry == I915_GPU_ENGINE_CSB_UNKNOWN_STATUS) {
            gpu_log("I915_ENGINE: ERROR: CSB batch includes uninitialized slot\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        if ((lower & 0x7002U) != 0U || (upper & 0x7010U) != 0U) {
            gpu_log("I915_ENGINE: ERROR: CSB status has reserved bits set\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        if (semaphore_wait_mode != 0U && switch_detail != 4U) {
            gpu_log("I915_ENGINE: ERROR: CSB semaphore mode/detail mismatch\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        if (switch_detail > 5U ||
            ((switch_detail == 0U || switch_detail == 5U) &&
             wait_detail != 0U)) {
            gpu_log("I915_ENGINE: ERROR: CSB switch/wait detail is invalid\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        to_valid = context_to != 0x7FFU;
        away_valid = context_away != 0x7FFU;
        if (!away_valid || switched_queue) {
            if (!to_valid) {
                gpu_log("I915_ENGINE: ERROR: CSB switch has invalid target context\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
            promote = 1;
        } else {
            if (switch_detail != 0U) {
                gpu_log("I915_ENGINE: ERROR: unsupported Gen12 CSB switch detail\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
            promote = 0;
        }
        if (promote)
            prepared.queue_promotions++;
        prepared.events[i].raw_status = entry;
        prepared.events[i].context_to = context_to;
        prepared.events[i].context_away = context_away;
        prepared.events[i].context_to_counter = context_to_counter;
        prepared.events[i].context_away_counter = context_away_counter;
        prepared.events[i].switched_to_new_queue = switched_queue;
        prepared.events[i].semaphore_wait_mode = semaphore_wait_mode;
        prepared.events[i].engine_class = engine_class;
        prepared.events[i].engine_instance = engine_instance;
        prepared.events[i].switch_detail = switch_detail;
        prepared.events[i].wait_detail = wait_detail;
        prepared.events[i].queue_promotion = (uint32_t)promote;
        prepared.events_consumed++;
        cursor = next;
    }
    prepared.next_head = cursor;
    *result = prepared;
    return 0;
}

int i915_gpu_engine_csb_plan_port_transitions(
    uint64_t expected_generation,
    const struct i915_gpu_engine_csb_batch *batch,
    const struct i915_gpu_engine_csb_port_state *ports,
    struct i915_gpu_engine_csb_port_plan *plan)
{
    struct i915_gpu_engine_csb_result parsed;
    struct i915_gpu_engine_csb_port_plan prepared;
    uint32_t active, pending, active_ids[I915_GPU_ENGINE_CSB_MAX_PORTS];
    uint32_t pending_ids[I915_GPU_ENGINE_CSB_MAX_PORTS], i, slot;
    int status;

    if (batch == NULL || ports == NULL || plan == NULL ||
        expected_generation == 0ULL || ports->generation == 0ULL ||
        ports->active_count > I915_GPU_ENGINE_CSB_MAX_PORTS ||
        ports->pending_count > I915_GPU_ENGINE_CSB_MAX_PORTS) {
        gpu_log("I915_ENGINE: ERROR: invalid CSB port state/arguments\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (ports->generation != expected_generation) {
        gpu_log("I915_ENGINE: ERROR: stale CSB port-state generation\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    for (slot = 0U; slot < ports->active_count; slot++) {
        if (ports->active_context_ids[slot] == 0U ||
            ports->active_context_ids[slot] >= 0x7FFU) {
            gpu_log("I915_ENGINE: ERROR: invalid active CSB context ID\r\n");
            return I915_GPU_ENGINE_ERR_PARAM;
        }
    }
    for (slot = 0U; slot < ports->pending_count; slot++) {
        if (ports->pending_context_ids[slot] == 0U ||
            ports->pending_context_ids[slot] >= 0x7FFU) {
            gpu_log("I915_ENGINE: ERROR: invalid pending CSB context ID\r\n");
            return I915_GPU_ENGINE_ERR_PARAM;
        }
    }
    if (gpu_engine_csb_ranges_overlap(plan, sizeof(*plan), batch,
            sizeof(*batch)) ||
        gpu_engine_csb_ranges_overlap(plan, sizeof(*plan), ports,
            sizeof(*ports))) {
        gpu_log("I915_ENGINE: ERROR: CSB port-plan output overlaps input\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    status = i915_gpu_engine_csb_process_batch(expected_generation, batch,
        &parsed);
    if (status != 0)
        return status;

    memset(&prepared, 0, sizeof(prepared));
    active = ports->active_count;
    pending = ports->pending_count;
    memset(active_ids, 0, sizeof(active_ids));
    memset(pending_ids, 0, sizeof(pending_ids));
    memcpy(active_ids, ports->active_context_ids,
        active * sizeof(active_ids[0]));
    memcpy(pending_ids, ports->pending_context_ids,
        pending * sizeof(pending_ids[0]));
    prepared.generation = expected_generation;
    prepared.initial_active_count = active;
    prepared.initial_pending_count = pending;
    memcpy(prepared.initial_active_context_ids, active_ids,
        sizeof(active_ids));
    memcpy(prepared.initial_pending_context_ids, pending_ids,
        sizeof(pending_ids));
    prepared.event_count = parsed.events_consumed;
    prepared.missing_dependencies =
        parsed.missing_dependencies |
        I915_GPU_ENGINE_CSB_NEEDS_PORT_ID_BINDING;
    prepared.execution_permitted = 0U;
    for (i = 0U; i < parsed.events_consumed; i++) {
        if (parsed.events[i].engine_class !=
                I915_GPU_ENGINE_CSB_BCS_ENGINE_CLASS ||
            parsed.events[i].engine_instance !=
                I915_GPU_ENGINE_CSB_BCS_ENGINE_INSTANCE) {
            gpu_log("I915_ENGINE: ERROR: CSB event is not from BCS0\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        if (parsed.events[i].queue_promotion != 0U) {
            if (pending == 0U) {
                gpu_log("I915_ENGINE: ERROR: CSB promotion without pending port\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
            if (parsed.events[i].context_to != pending_ids[0]) {
                gpu_log("I915_ENGINE: ERROR: CSB promotion target differs from pending port\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
            active = pending;
            pending = 0U;
            memcpy(active_ids, pending_ids, sizeof(active_ids));
            memset(pending_ids, 0, sizeof(pending_ids));
            prepared.transitions[i].promoted = 1U;
            prepared.transitions[i].promoted_context_id =
                parsed.events[i].context_to;
        } else {
            if (active == 0U) {
                gpu_log("I915_ENGINE: ERROR: CSB completion without active port\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
            if (parsed.events[i].context_away != active_ids[0]) {
                gpu_log("I915_ENGINE: ERROR: CSB completion context differs from active port\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
            prepared.transitions[i].completed_context_id = active_ids[0];
            active--;
            active_ids[0] = active_ids[1];
            active_ids[1] = 0U;
        }
        prepared.transitions[i].active_count_after = active;
        prepared.transitions[i].pending_count_after = pending;
        memcpy(prepared.transitions[i].active_context_ids_after, active_ids,
            sizeof(active_ids));
        memcpy(prepared.transitions[i].pending_context_ids_after, pending_ids,
            sizeof(pending_ids));
    }
    prepared.final_active_count = active;
    prepared.final_pending_count = pending;
    memcpy(prepared.final_active_context_ids, active_ids, sizeof(active_ids));
    memcpy(prepared.final_pending_context_ids, pending_ids, sizeof(pending_ids));
    *plan = prepared;
    return 0;
}

int i915_gpu_engine_csb_plan_allocated_port_transitions(
    uint64_t expected_generation,
    const struct i915_gpu_engine_csb_batch *batch,
    const struct i915_gpu_engine_csb_port_state *ports,
    const struct i915_gpu_engine_context_id_pool *pool,
    struct i915_gpu_engine_csb_port_plan *plan)
{
    int result;

    if (batch == NULL || ports == NULL || pool == NULL || plan == NULL) {
        gpu_log("I915_ENGINE: ERROR: allocated CSB port inputs required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (gpu_engine_csb_ranges_overlap(plan, sizeof(*plan), pool,
            sizeof(*pool)) ||
        gpu_engine_csb_ranges_overlap(plan, sizeof(*plan), batch,
            sizeof(*batch)) ||
        gpu_engine_csb_ranges_overlap(plan, sizeof(*plan), ports,
            sizeof(*ports))) {
        gpu_log("I915_ENGINE: ERROR: allocated CSB plan overlaps input\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_verify_csb_port_state(expected_generation, pool,
        ports);
    if (result != 0)
        return result;
    return i915_gpu_engine_csb_plan_port_transitions(expected_generation,
        batch, ports, plan);
}

int i915_gpu_engine_csb_apply_port_plan(uint64_t expected_generation,
    const struct i915_gpu_engine_csb_batch *batch,
    const struct i915_gpu_engine_csb_port_plan *plan,
    const struct i915_gpu_engine_context_id_pool *pool,
    struct i915_gpu_engine_csb_port_state *ports)
{
    struct i915_gpu_engine_csb_port_state prepared;
    struct i915_gpu_engine_csb_port_plan canonical_plan;
    uint32_t i, j;
    int result;

    if (batch == NULL || plan == NULL || pool == NULL || ports == NULL ||
        expected_generation == 0ULL ||
        gpu_engine_csb_ranges_overlap(plan, sizeof(*plan), batch,
            sizeof(*batch)) ||
        gpu_engine_csb_ranges_overlap(plan, sizeof(*plan), pool,
            sizeof(*pool)) ||
        gpu_engine_csb_ranges_overlap(plan, sizeof(*plan), ports,
            sizeof(*ports)) ||
        gpu_engine_csb_ranges_overlap(batch, sizeof(*batch), pool,
            sizeof(*pool)) ||
        gpu_engine_csb_ranges_overlap(batch, sizeof(*batch), ports,
            sizeof(*ports)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), ports,
            sizeof(*ports))) {
        gpu_log("I915_ENGINE: ERROR: invalid CSB port-plan apply arguments\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (plan->generation != expected_generation ||
        ports->generation != expected_generation) {
        gpu_log("I915_ENGINE: ERROR: stale CSB port plan/snapshot\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    if (plan->execution_permitted != 0U ||
        plan->missing_dependencies !=
            (I915_GPU_ENGINE_CSB_NEEDS_RUNTIME_PARSER |
             I915_GPU_ENGINE_CSB_NEEDS_IRQ_LIFECYCLE |
             I915_GPU_ENGINE_CSB_NEEDS_HW_HANDSHAKE |
             I915_GPU_ENGINE_CSB_NEEDS_PORT_ID_BINDING) ||
        plan->event_count > I915_GPU_ENGINE_CSB_ENTRIES ||
        plan->initial_active_count > I915_GPU_ENGINE_CSB_MAX_PORTS ||
        plan->initial_pending_count > I915_GPU_ENGINE_CSB_MAX_PORTS ||
        plan->final_active_count > I915_GPU_ENGINE_CSB_MAX_PORTS ||
        plan->final_pending_count > I915_GPU_ENGINE_CSB_MAX_PORTS) {
        gpu_log("I915_ENGINE: ERROR: malformed CSB port plan header\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    result = i915_gpu_engine_verify_csb_port_state(expected_generation, pool,
        ports);
    if (result != 0)
        return result;
    result = i915_gpu_engine_csb_plan_allocated_port_transitions(
        expected_generation, batch, ports, pool, &canonical_plan);
    if (result != 0)
        return result;
    if (memcmp(plan, &canonical_plan, sizeof(canonical_plan)) != 0) {
        gpu_log("I915_ENGINE: ERROR: CSB plan does not match event batch\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    if (ports->active_count != plan->initial_active_count ||
        ports->pending_count != plan->initial_pending_count ||
        memcmp(ports->active_context_ids, plan->initial_active_context_ids,
            sizeof(ports->active_context_ids)) != 0 ||
        memcmp(ports->pending_context_ids, plan->initial_pending_context_ids,
            sizeof(ports->pending_context_ids)) != 0) {
        gpu_log("I915_ENGINE: ERROR: CSB port plan source snapshot changed\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }

    prepared = *ports;
    for (i = 0U; i < plan->event_count; i++) {
        const struct i915_gpu_engine_csb_port_transition *transition =
            &plan->transitions[i];

        if (transition->promoted > 1U ||
            (transition->promoted != 0U &&
             (transition->promoted_context_id == 0U ||
              transition->completed_context_id != 0U)) ||
            (transition->promoted == 0U &&
             (transition->promoted_context_id != 0U ||
              transition->completed_context_id == 0U))) {
            gpu_log("I915_ENGINE: ERROR: invalid CSB planned promotion flag\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        if (transition->promoted != 0U) {
            if (prepared.pending_count == 0U) {
                gpu_log("I915_ENGINE: ERROR: planned promotion has no pending port\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
            if (transition->promoted_context_id !=
                    prepared.pending_context_ids[0]) {
                gpu_log("I915_ENGINE: ERROR: planned promotion ID mismatch\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
            prepared.active_count = prepared.pending_count;
            prepared.pending_count = 0U;
            memcpy(prepared.active_context_ids,
                prepared.pending_context_ids,
                sizeof(prepared.active_context_ids));
            memset(prepared.pending_context_ids, 0,
                sizeof(prepared.pending_context_ids));
        } else {
            if (prepared.active_count == 0U) {
                gpu_log("I915_ENGINE: ERROR: planned completion has no active port\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
            if (transition->completed_context_id !=
                    prepared.active_context_ids[0]) {
                gpu_log("I915_ENGINE: ERROR: planned completion ID mismatch\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
            prepared.active_count--;
            for (j = 0U; j + 1U < I915_GPU_ENGINE_CSB_MAX_PORTS; j++)
                prepared.active_context_ids[j] =
                    prepared.active_context_ids[j + 1U];
            prepared.active_context_ids[
                I915_GPU_ENGINE_CSB_MAX_PORTS - 1U] = 0U;
        }
        if (transition->active_count_after != prepared.active_count ||
            transition->pending_count_after != prepared.pending_count ||
            memcmp(transition->active_context_ids_after,
                prepared.active_context_ids,
                sizeof(prepared.active_context_ids)) != 0 ||
            memcmp(transition->pending_context_ids_after,
                prepared.pending_context_ids,
                sizeof(prepared.pending_context_ids)) != 0) {
            gpu_log("I915_ENGINE: ERROR: CSB transition replay mismatch\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        result = i915_gpu_engine_verify_csb_port_state(expected_generation,
            pool, &prepared);
        if (result != 0)
            return result;
    }
    if (prepared.active_count != plan->final_active_count ||
        prepared.pending_count != plan->final_pending_count ||
        memcmp(prepared.active_context_ids, plan->final_active_context_ids,
            sizeof(prepared.active_context_ids)) != 0 ||
        memcmp(prepared.pending_context_ids, plan->final_pending_context_ids,
            sizeof(prepared.pending_context_ids)) != 0) {
        gpu_log("I915_ENGINE: ERROR: CSB plan final snapshot mismatch\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    for (i = plan->event_count; i < I915_GPU_ENGINE_CSB_ENTRIES; i++) {
        const struct i915_gpu_engine_csb_port_transition *transition =
            &plan->transitions[i];

        if (transition->promoted != 0U ||
            transition->promoted_context_id != 0U ||
            transition->completed_context_id != 0U ||
            transition->active_count_after != 0U ||
            transition->pending_count_after != 0U) {
            gpu_log("I915_ENGINE: ERROR: unused CSB transition is not zero\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        for (j = 0U; j < I915_GPU_ENGINE_CSB_MAX_PORTS; j++) {
            if (transition->active_context_ids_after[j] != 0U ||
                transition->pending_context_ids_after[j] != 0U) {
                gpu_log("I915_ENGINE: ERROR: unused CSB transition has stale IDs\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
        }
    }
    *ports = prepared;
    return 0;
}

int i915_gpu_engine_csb_process_port_batch(uint64_t expected_generation,
    const struct i915_gpu_engine_csb_batch *batch,
    const struct i915_gpu_engine_context_id_pool *pool,
    struct i915_gpu_engine_csb_port_state *ports,
    struct i915_gpu_engine_csb_port_plan *plan)
{
    struct i915_gpu_engine_csb_port_state prepared_ports;
    struct i915_gpu_engine_csb_port_plan prepared_plan;
    int result;

    if (batch == NULL || pool == NULL || ports == NULL || plan == NULL ||
        expected_generation == 0ULL ||
        gpu_engine_csb_ranges_overlap(batch, sizeof(*batch), pool,
            sizeof(*pool)) ||
        gpu_engine_csb_ranges_overlap(batch, sizeof(*batch), ports,
            sizeof(*ports)) ||
        gpu_engine_csb_ranges_overlap(batch, sizeof(*batch), plan,
            sizeof(*plan)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), ports,
            sizeof(*ports)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), plan,
            sizeof(*plan)) ||
        gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), plan,
            sizeof(*plan))) {
        gpu_log("I915_ENGINE: ERROR: invalid CSB batch process arguments\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    prepared_ports = *ports;
    result = i915_gpu_engine_csb_plan_allocated_port_transitions(
        expected_generation, batch, &prepared_ports, pool, &prepared_plan);
    if (result != 0)
        return result;
    result = i915_gpu_engine_csb_apply_port_plan(expected_generation, batch,
        &prepared_plan, pool, &prepared_ports);
    if (result != 0)
        return result;

    *ports = prepared_ports;
    *plan = prepared_plan;
    return 0;
}

int i915_gpu_engine_plan_pending_context_descriptor(uint32_t vendor,
    uint32_t device, uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    struct i915_gpu_engine_context_id_pool *pool,
    struct i915_gpu_engine_csb_port_state *ports,
    struct i915_gpu_engine_context_descriptor *descriptor)
{
    struct i915_gpu_engine_context_id_pool prepared_pool;
    struct i915_gpu_engine_csb_port_state prepared_ports;
    struct i915_gpu_engine_context_descriptor prepared_descriptor;
    int result;

    if (pool == NULL || ports == NULL || descriptor == NULL ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), ports,
            sizeof(*ports)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), descriptor,
            sizeof(*descriptor)) ||
        gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), descriptor,
            sizeof(*descriptor)) ||
        (memory != NULL &&
            (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), memory,
                sizeof(*memory)) ||
             gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), memory,
                sizeof(*memory)) ||
             gpu_engine_csb_ranges_overlap(descriptor, sizeof(*descriptor),
                memory, sizeof(*memory)))) ||
        (request != NULL &&
            (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), request,
                sizeof(*request)) ||
             gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), request,
                sizeof(*request)) ||
             gpu_engine_csb_ranges_overlap(descriptor, sizeof(*descriptor),
                request, sizeof(*request)))) ||
        (ppgtt != NULL &&
            (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), ppgtt,
                sizeof(*ppgtt)) ||
             gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), ppgtt,
                sizeof(*ppgtt)) ||
             gpu_engine_csb_ranges_overlap(descriptor, sizeof(*descriptor),
                ppgtt, sizeof(*ppgtt)))) ||
        (lrc_state != NULL &&
            (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), lrc_state,
                sizeof(*lrc_state)) ||
             gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), lrc_state,
                sizeof(*lrc_state)) ||
             gpu_engine_csb_ranges_overlap(descriptor, sizeof(*descriptor),
                lrc_state, sizeof(*lrc_state))))) {
        gpu_log("I915_ENGINE: ERROR: pending context plan outputs overlap\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }

    prepared_pool = *pool;
    prepared_ports = *ports;
    result = i915_gpu_engine_build_allocated_context_descriptor(vendor,
        device, generation, memory, request, ppgtt, lrc_state, &prepared_pool,
        &prepared_descriptor);
    if (result != 0)
        return result;
    result = i915_gpu_engine_csb_port_state_append_descriptor(generation,
        &prepared_pool, &prepared_ports, &prepared_descriptor,
        I915_GPU_ENGINE_CSB_PORT_PENDING);
    if (result != 0)
        return result;
    result = i915_gpu_engine_verify_csb_port_state(generation, &prepared_pool,
        &prepared_ports);
    if (result != 0)
        return result;

    *pool = prepared_pool;
    *ports = prepared_ports;
    *descriptor = prepared_descriptor;
    return 0;
}

int i915_gpu_engine_plan_pending_context_descriptors(uint32_t vendor,
    uint32_t device, uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    struct i915_gpu_engine_context_id_pool *pool,
    struct i915_gpu_engine_csb_port_state *ports,
    struct i915_gpu_engine_context_descriptor *descriptors,
    uint32_t descriptor_count)
{
    struct i915_gpu_engine_context_id_pool prepared_pool;
    struct i915_gpu_engine_csb_port_state prepared_ports;
    struct i915_gpu_engine_context_descriptor
        prepared_descriptors[I915_GPU_ENGINE_CSB_MAX_PORTS];
    uint32_t i, j;
    int result;

    if (pool == NULL || ports == NULL || descriptors == NULL ||
        descriptor_count == 0U ||
        descriptor_count > I915_GPU_ENGINE_CSB_MAX_PORTS) {
        gpu_log("I915_ENGINE: ERROR: invalid pending descriptor batch outputs/count\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), ports,
            sizeof(*ports)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), descriptors,
            (size_t)descriptor_count * sizeof(*descriptors)) ||
        gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), descriptors,
            (size_t)descriptor_count * sizeof(*descriptors)) ||
        (memory != NULL &&
            (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), memory,
                sizeof(*memory)) ||
             gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), memory,
                sizeof(*memory)) ||
             gpu_engine_csb_ranges_overlap(descriptors,
                (size_t)descriptor_count * sizeof(*descriptors), memory,
                sizeof(*memory)))) ||
        (request != NULL &&
            (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), request,
                sizeof(*request)) ||
             gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), request,
                sizeof(*request)) ||
             gpu_engine_csb_ranges_overlap(descriptors,
                (size_t)descriptor_count * sizeof(*descriptors), request,
                sizeof(*request)))) ||
        (ppgtt != NULL &&
            (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), ppgtt,
                sizeof(*ppgtt)) ||
             gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), ppgtt,
                sizeof(*ppgtt)) ||
             gpu_engine_csb_ranges_overlap(descriptors,
                (size_t)descriptor_count * sizeof(*descriptors), ppgtt,
                sizeof(*ppgtt)))) ||
        (lrc_state != NULL &&
            (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), lrc_state,
                sizeof(*lrc_state)) ||
             gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), lrc_state,
                sizeof(*lrc_state)) ||
             gpu_engine_csb_ranges_overlap(descriptors,
                (size_t)descriptor_count * sizeof(*descriptors), lrc_state,
                sizeof(*lrc_state))))) {
        gpu_log("I915_ENGINE: ERROR: pending descriptor batch overlaps input/output\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    for (i = 0U; i < descriptor_count; i++) {
        for (j = 0U; j < i; j++) {
            if (gpu_engine_csb_ranges_overlap(&descriptors[i],
                    sizeof(descriptors[i]), &descriptors[j],
                    sizeof(descriptors[j]))) {
                gpu_log("I915_ENGINE: ERROR: pending descriptor outputs overlap\r\n");
                return I915_GPU_ENGINE_ERR_PARAM;
            }
        }
    }
    if (ports->generation != generation ||
        ports->pending_count > I915_GPU_ENGINE_CSB_MAX_PORTS ||
        descriptor_count >
            I915_GPU_ENGINE_CSB_MAX_PORTS - ports->pending_count) {
        gpu_log("I915_ENGINE: ERROR: pending descriptor batch exceeds queue capacity\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }

    prepared_pool = *pool;
    prepared_ports = *ports;
    for (i = 0U; i < descriptor_count; i++) {
        result = i915_gpu_engine_build_allocated_context_descriptor(vendor,
            device, generation, memory, request, ppgtt, lrc_state,
            &prepared_pool, &prepared_descriptors[i]);
        if (result != 0)
            return result;
        result = i915_gpu_engine_csb_port_state_append_descriptor(generation,
            &prepared_pool, &prepared_ports, &prepared_descriptors[i],
            I915_GPU_ENGINE_CSB_PORT_PENDING);
        if (result != 0)
            return result;
    }
    result = i915_gpu_engine_verify_csb_port_state(generation, &prepared_pool,
        &prepared_ports);
    if (result != 0)
        return result;

    *pool = prepared_pool;
    *ports = prepared_ports;
    memcpy(descriptors, prepared_descriptors,
        (size_t)descriptor_count * sizeof(*descriptors));
    return 0;
}

int i915_gpu_engine_discard_pending_context_descriptors(uint32_t vendor,
    uint32_t device, uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    struct i915_gpu_engine_context_id_pool *pool,
    struct i915_gpu_engine_csb_port_state *ports,
    const struct i915_gpu_engine_context_descriptor *descriptors,
    uint32_t descriptor_count)
{
    struct i915_gpu_engine_context_id_pool prepared_pool;
    struct i915_gpu_engine_csb_port_state prepared_ports;
    uint32_t selected[I915_GPU_ENGINE_CSB_MAX_PORTS];
    uint32_t i, j;
    int result;

    if (pool == NULL || ports == NULL || descriptors == NULL ||
        descriptor_count == 0U ||
        descriptor_count > I915_GPU_ENGINE_CSB_MAX_PORTS ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), ports,
            sizeof(*ports)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), descriptors,
            (size_t)descriptor_count * sizeof(*descriptors)) ||
        gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), descriptors,
            (size_t)descriptor_count * sizeof(*descriptors)) ||
        (memory != NULL &&
            (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), memory,
                sizeof(*memory)) ||
             gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), memory,
                sizeof(*memory)) ||
             gpu_engine_csb_ranges_overlap(descriptors,
                (size_t)descriptor_count * sizeof(*descriptors), memory,
                sizeof(*memory)))) ||
        (request != NULL &&
            (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), request,
                sizeof(*request)) ||
             gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), request,
                sizeof(*request)) ||
             gpu_engine_csb_ranges_overlap(descriptors,
                (size_t)descriptor_count * sizeof(*descriptors), request,
                sizeof(*request)))) ||
        (ppgtt != NULL &&
            (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), ppgtt,
                sizeof(*ppgtt)) ||
             gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), ppgtt,
                sizeof(*ppgtt)) ||
             gpu_engine_csb_ranges_overlap(descriptors,
                (size_t)descriptor_count * sizeof(*descriptors), ppgtt,
                sizeof(*ppgtt)))) ||
        (lrc_state != NULL &&
            (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), lrc_state,
                sizeof(*lrc_state)) ||
             gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), lrc_state,
                sizeof(*lrc_state)) ||
             gpu_engine_csb_ranges_overlap(descriptors,
                (size_t)descriptor_count * sizeof(*descriptors), lrc_state,
                sizeof(*lrc_state))))) {
        gpu_log("I915_ENGINE: ERROR: invalid pending descriptor discard inputs\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_verify_csb_port_state(generation, pool, ports);
    if (result != 0)
        return result;
    if (descriptor_count > ports->pending_count) {
        gpu_log("I915_ENGINE: ERROR: discard count exceeds pending queue\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    for (i = 0U; i < descriptor_count; i++) {
        result = i915_gpu_engine_verify_allocated_context_descriptor(vendor,
            device, generation, memory, request, ppgtt, lrc_state, pool,
            &descriptors[i]);
        if (result != 0)
            return result;
        selected[i] = descriptors[i].software_context_id;
        for (j = 0U; j < i; j++) {
            if (selected[j] == selected[i]) {
                gpu_log("I915_ENGINE: ERROR: duplicate pending discard descriptor\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
        }
        for (j = 0U; j < ports->pending_count; j++) {
            if (ports->pending_context_ids[j] == selected[i])
                break;
        }
        if (j == ports->pending_count) {
            gpu_log("I915_ENGINE: ERROR: discard descriptor is not pending\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }

    prepared_pool = *pool;
    prepared_ports = *ports;
    prepared_ports.pending_count = 0U;
    memset(prepared_ports.pending_context_ids, 0,
        sizeof(prepared_ports.pending_context_ids));
    for (i = 0U; i < ports->pending_count; i++) {
        int discard = 0;

        for (j = 0U; j < descriptor_count; j++) {
            if (ports->pending_context_ids[i] == selected[j]) {
                discard = 1;
                break;
            }
        }
        if (!discard)
            prepared_ports.pending_context_ids[
                prepared_ports.pending_count++] =
                    ports->pending_context_ids[i];
    }
    result = i915_gpu_engine_verify_csb_port_state(generation, &prepared_pool,
        &prepared_ports);
    if (result != 0)
        return result;
    for (i = 0U; i < descriptor_count; i++) {
        result = i915_gpu_engine_release_allocated_context_descriptor_if_unqueued(
            vendor, device, generation, memory, request, ppgtt, lrc_state,
            &prepared_pool, &prepared_ports, &descriptors[i]);
        if (result != 0)
            return result;
    }
    result = i915_gpu_engine_verify_csb_port_state(generation, &prepared_pool,
        &prepared_ports);
    if (result != 0)
        return result;

    *pool = prepared_pool;
    *ports = prepared_ports;
    return 0;
}

int i915_gpu_engine_verify_pending_context_descriptors(uint32_t vendor,
    uint32_t device, uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_context_id_pool *pool,
    const struct i915_gpu_engine_csb_port_state *ports,
    const struct i915_gpu_engine_context_descriptor *descriptors,
    uint32_t descriptor_count)
{
    uint32_t i;
    int result;

    if (pool == NULL || ports == NULL ||
        (descriptor_count != 0U && descriptors == NULL) ||
        descriptor_count > I915_GPU_ENGINE_CSB_MAX_PORTS) {
        gpu_log("I915_ENGINE: ERROR: invalid pending descriptor verify inputs/count\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), ports,
            sizeof(*ports)) ||
        (descriptor_count != 0U &&
            (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), descriptors,
                (size_t)descriptor_count * sizeof(*descriptors)) ||
             gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), descriptors,
                (size_t)descriptor_count * sizeof(*descriptors)))) ||
        (memory != NULL &&
            (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), memory,
                sizeof(*memory)) ||
             gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), memory,
                sizeof(*memory)) ||
             (descriptor_count != 0U &&
              gpu_engine_csb_ranges_overlap(descriptors,
                (size_t)descriptor_count * sizeof(*descriptors), memory,
                sizeof(*memory))))) ||
        (request != NULL &&
            (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), request,
                sizeof(*request)) ||
             gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), request,
                sizeof(*request)) ||
             (descriptor_count != 0U &&
              gpu_engine_csb_ranges_overlap(descriptors,
                (size_t)descriptor_count * sizeof(*descriptors), request,
                sizeof(*request))))) ||
        (ppgtt != NULL &&
            (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), ppgtt,
                sizeof(*ppgtt)) ||
             gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), ppgtt,
                sizeof(*ppgtt)) ||
             (descriptor_count != 0U &&
              gpu_engine_csb_ranges_overlap(descriptors,
                (size_t)descriptor_count * sizeof(*descriptors), ppgtt,
                sizeof(*ppgtt))))) ||
        (lrc_state != NULL &&
            (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), lrc_state,
                sizeof(*lrc_state)) ||
             gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), lrc_state,
                sizeof(*lrc_state)) ||
             (descriptor_count != 0U &&
              gpu_engine_csb_ranges_overlap(descriptors,
                (size_t)descriptor_count * sizeof(*descriptors), lrc_state,
                sizeof(*lrc_state)))))) {
        gpu_log("I915_ENGINE: ERROR: pending descriptor verify inputs overlap\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_verify_csb_port_state(generation, pool, ports);
    if (result != 0)
        return result;
    if (descriptor_count != ports->pending_count) {
        gpu_log("I915_ENGINE: ERROR: pending descriptor count differs from queue\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    for (i = 0U; i < descriptor_count; i++) {
        if (descriptors[i].software_context_id !=
                ports->pending_context_ids[i]) {
            gpu_log("I915_ENGINE: ERROR: pending descriptor order differs from queue\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        result = i915_gpu_engine_verify_allocated_context_descriptor(vendor,
            device, generation, memory, request, ppgtt, lrc_state, pool,
            &descriptors[i]);
        if (result != 0)
            return result;
    }
    return 0;
}

int i915_gpu_engine_verify_descriptor_lifecycle(uint32_t vendor,
    uint32_t device, uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_context_id_pool *pool,
    const struct i915_gpu_engine_csb_port_state *ports,
    const struct i915_gpu_engine_context_descriptor *active_descriptors,
    const struct i915_gpu_engine_context_descriptor *pending_descriptors,
    const struct i915_gpu_engine_completed_contexts *completed)
{
    static const struct i915_gpu_engine_context_descriptor zero_descriptor;
    uint32_t i;
    int result;

    if (pool == NULL || ports == NULL || active_descriptors == NULL ||
        pending_descriptors == NULL || completed == NULL ||
        generation == 0ULL) {
        gpu_log("I915_ENGINE: ERROR: descriptor lifecycle inputs required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), ports,
            sizeof(*ports)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), active_descriptors,
            I915_GPU_ENGINE_CSB_MAX_PORTS * sizeof(*active_descriptors)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), pending_descriptors,
            I915_GPU_ENGINE_CSB_MAX_PORTS * sizeof(*pending_descriptors)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), completed,
            sizeof(*completed)) ||
        gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), active_descriptors,
            I915_GPU_ENGINE_CSB_MAX_PORTS * sizeof(*active_descriptors)) ||
        gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), pending_descriptors,
            I915_GPU_ENGINE_CSB_MAX_PORTS * sizeof(*pending_descriptors)) ||
        gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), completed,
            sizeof(*completed)) ||
        gpu_engine_csb_ranges_overlap(active_descriptors,
            I915_GPU_ENGINE_CSB_MAX_PORTS * sizeof(*active_descriptors),
            pending_descriptors,
            I915_GPU_ENGINE_CSB_MAX_PORTS * sizeof(*pending_descriptors)) ||
        gpu_engine_csb_ranges_overlap(active_descriptors,
            I915_GPU_ENGINE_CSB_MAX_PORTS * sizeof(*active_descriptors),
            completed, sizeof(*completed)) ||
        gpu_engine_csb_ranges_overlap(pending_descriptors,
            I915_GPU_ENGINE_CSB_MAX_PORTS * sizeof(*pending_descriptors),
            completed, sizeof(*completed)) ||
        (memory != NULL &&
            (gpu_engine_csb_ranges_overlap(memory, sizeof(*memory), pool,
                sizeof(*pool)) ||
             gpu_engine_csb_ranges_overlap(memory, sizeof(*memory), ports,
                sizeof(*ports)) ||
             gpu_engine_csb_ranges_overlap(memory, sizeof(*memory),
                active_descriptors,
                I915_GPU_ENGINE_CSB_MAX_PORTS * sizeof(*active_descriptors)) ||
             gpu_engine_csb_ranges_overlap(memory, sizeof(*memory),
                pending_descriptors,
                I915_GPU_ENGINE_CSB_MAX_PORTS * sizeof(*pending_descriptors)) ||
             gpu_engine_csb_ranges_overlap(memory, sizeof(*memory), completed,
                sizeof(*completed)))) ||
        (request != NULL &&
            (gpu_engine_csb_ranges_overlap(request, sizeof(*request), pool,
                sizeof(*pool)) ||
             gpu_engine_csb_ranges_overlap(request, sizeof(*request), ports,
                sizeof(*ports)) ||
             gpu_engine_csb_ranges_overlap(request, sizeof(*request),
                active_descriptors,
                I915_GPU_ENGINE_CSB_MAX_PORTS * sizeof(*active_descriptors)) ||
             gpu_engine_csb_ranges_overlap(request, sizeof(*request),
                pending_descriptors,
                I915_GPU_ENGINE_CSB_MAX_PORTS * sizeof(*pending_descriptors)) ||
             gpu_engine_csb_ranges_overlap(request, sizeof(*request), completed,
                sizeof(*completed)))) ||
        (ppgtt != NULL &&
            (gpu_engine_csb_ranges_overlap(ppgtt, sizeof(*ppgtt), pool,
                sizeof(*pool)) ||
             gpu_engine_csb_ranges_overlap(ppgtt, sizeof(*ppgtt), ports,
                sizeof(*ports)) ||
             gpu_engine_csb_ranges_overlap(ppgtt, sizeof(*ppgtt),
                active_descriptors,
                I915_GPU_ENGINE_CSB_MAX_PORTS * sizeof(*active_descriptors)) ||
             gpu_engine_csb_ranges_overlap(ppgtt, sizeof(*ppgtt),
                pending_descriptors,
                I915_GPU_ENGINE_CSB_MAX_PORTS * sizeof(*pending_descriptors)) ||
             gpu_engine_csb_ranges_overlap(ppgtt, sizeof(*ppgtt), completed,
                sizeof(*completed)))) ||
        (lrc_state != NULL &&
            (gpu_engine_csb_ranges_overlap(lrc_state, sizeof(*lrc_state),
                pool, sizeof(*pool)) ||
             gpu_engine_csb_ranges_overlap(lrc_state, sizeof(*lrc_state),
                ports, sizeof(*ports)) ||
             gpu_engine_csb_ranges_overlap(lrc_state, sizeof(*lrc_state),
                active_descriptors,
                I915_GPU_ENGINE_CSB_MAX_PORTS * sizeof(*active_descriptors)) ||
             gpu_engine_csb_ranges_overlap(lrc_state, sizeof(*lrc_state),
                pending_descriptors,
                I915_GPU_ENGINE_CSB_MAX_PORTS * sizeof(*pending_descriptors)) ||
             gpu_engine_csb_ranges_overlap(lrc_state, sizeof(*lrc_state),
                completed, sizeof(*completed))))) {
        gpu_log("I915_ENGINE: ERROR: descriptor lifecycle inputs overlap\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_verify_csb_port_state(generation, pool, ports);
    if (result != 0)
        return result;
    for (i = 0U; i < ports->active_count; i++) {
        if (active_descriptors[i].software_context_id !=
                ports->active_context_ids[i]) {
            gpu_log("I915_ENGINE: ERROR: active descriptor order differs from queue\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        result = i915_gpu_engine_verify_allocated_context_descriptor(vendor,
            device, generation, memory, request, ppgtt, lrc_state, pool,
            &active_descriptors[i]);
        if (result != 0)
            return result;
    }
    for (i = ports->active_count; i < I915_GPU_ENGINE_CSB_MAX_PORTS; i++) {
        if (memcmp(&active_descriptors[i], &zero_descriptor,
                sizeof(zero_descriptor)) != 0) {
            gpu_log("I915_ENGINE: ERROR: active descriptor unused slot is stale\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    result = i915_gpu_engine_verify_pending_context_descriptors(vendor,
        device, generation, memory, request, ppgtt, lrc_state, pool, ports,
        pending_descriptors, ports->pending_count);
    if (result != 0)
        return result;
    for (i = ports->pending_count; i < I915_GPU_ENGINE_CSB_MAX_PORTS; i++) {
        if (memcmp(&pending_descriptors[i], &zero_descriptor,
                sizeof(zero_descriptor)) != 0) {
            gpu_log("I915_ENGINE: ERROR: pending descriptor unused slot is stale\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    return i915_gpu_engine_verify_completed_contexts(generation, pool, ports,
        completed);
}

int i915_gpu_engine_csb_process_descriptor_port_batch(uint32_t vendor,
    uint32_t device, uint64_t expected_generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_csb_batch *batch,
    const struct i915_gpu_engine_context_id_pool *pool,
    struct i915_gpu_engine_csb_port_state *ports,
    struct i915_gpu_engine_context_descriptor *active_descriptors,
    struct i915_gpu_engine_context_descriptor *pending_descriptors,
    struct i915_gpu_engine_completed_contexts *completed,
    struct i915_gpu_engine_csb_port_plan *plan)
{
    struct i915_gpu_engine_csb_port_state prepared_ports;
    struct i915_gpu_engine_csb_port_plan prepared_plan;
    struct i915_gpu_engine_context_descriptor prepared_active[
        I915_GPU_ENGINE_CSB_MAX_PORTS];
    struct i915_gpu_engine_context_descriptor prepared_pending[
        I915_GPU_ENGINE_CSB_MAX_PORTS];
    struct i915_gpu_engine_completed_contexts prepared_completed;
    uint32_t active_count, pending_count, i, j;
    int result;

    if (batch == NULL || pool == NULL || ports == NULL ||
        active_descriptors == NULL || pending_descriptors == NULL ||
        completed == NULL ||
        plan == NULL || expected_generation == 0ULL ||
        gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), active_descriptors,
            sizeof(prepared_active)) ||
        gpu_engine_csb_ranges_overlap(ports, sizeof(*ports), pending_descriptors,
            sizeof(prepared_pending)) ||
        gpu_engine_csb_ranges_overlap(active_descriptors,
            sizeof(prepared_active), pending_descriptors,
            sizeof(prepared_pending)) ||
        gpu_engine_csb_ranges_overlap(plan, sizeof(*plan), ports,
            sizeof(*ports)) ||
        gpu_engine_csb_ranges_overlap(plan, sizeof(*plan), active_descriptors,
            sizeof(prepared_active)) ||
        gpu_engine_csb_ranges_overlap(plan, sizeof(*plan), pending_descriptors,
            sizeof(prepared_pending)) ||
        gpu_engine_csb_ranges_overlap(completed, sizeof(*completed), ports,
            sizeof(*ports)) ||
        gpu_engine_csb_ranges_overlap(completed, sizeof(*completed), pool,
            sizeof(*pool)) ||
        gpu_engine_csb_ranges_overlap(completed, sizeof(*completed),
            active_descriptors, sizeof(prepared_active)) ||
        gpu_engine_csb_ranges_overlap(completed, sizeof(*completed),
            pending_descriptors, sizeof(prepared_pending)) ||
        gpu_engine_csb_ranges_overlap(completed, sizeof(*completed), batch,
            sizeof(*batch)) ||
        gpu_engine_csb_ranges_overlap(completed, sizeof(*completed), plan,
            sizeof(*plan)) ||
        gpu_engine_csb_ranges_overlap(batch, sizeof(*batch), ports,
            sizeof(*ports)) ||
        gpu_engine_csb_ranges_overlap(batch, sizeof(*batch), active_descriptors,
            sizeof(prepared_active)) ||
        gpu_engine_csb_ranges_overlap(batch, sizeof(*batch), pending_descriptors,
            sizeof(prepared_pending)) ||
        gpu_engine_csb_ranges_overlap(batch, sizeof(*batch), plan,
            sizeof(*plan)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), ports,
            sizeof(*ports)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), active_descriptors,
            sizeof(prepared_active)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), pending_descriptors,
            sizeof(prepared_pending)) ||
        gpu_engine_csb_ranges_overlap(pool, sizeof(*pool), plan,
            sizeof(*plan)) ||
        (memory != NULL &&
            (gpu_engine_csb_ranges_overlap(memory, sizeof(*memory), ports,
                sizeof(*ports)) ||
             gpu_engine_csb_ranges_overlap(memory, sizeof(*memory),
                active_descriptors, sizeof(prepared_active)) ||
             gpu_engine_csb_ranges_overlap(memory, sizeof(*memory),
                pending_descriptors, sizeof(prepared_pending)) ||
             gpu_engine_csb_ranges_overlap(memory, sizeof(*memory), plan,
                sizeof(*plan)))) ||
        (request != NULL &&
            (gpu_engine_csb_ranges_overlap(request, sizeof(*request), ports,
                sizeof(*ports)) ||
             gpu_engine_csb_ranges_overlap(request, sizeof(*request),
                active_descriptors, sizeof(prepared_active)) ||
             gpu_engine_csb_ranges_overlap(request, sizeof(*request),
                pending_descriptors, sizeof(prepared_pending)) ||
             gpu_engine_csb_ranges_overlap(request, sizeof(*request), plan,
                sizeof(*plan)))) ||
        (ppgtt != NULL &&
            (gpu_engine_csb_ranges_overlap(ppgtt, sizeof(*ppgtt), ports,
                sizeof(*ports)) ||
             gpu_engine_csb_ranges_overlap(ppgtt, sizeof(*ppgtt),
                active_descriptors, sizeof(prepared_active)) ||
             gpu_engine_csb_ranges_overlap(ppgtt, sizeof(*ppgtt),
                pending_descriptors, sizeof(prepared_pending)) ||
             gpu_engine_csb_ranges_overlap(ppgtt, sizeof(*ppgtt), plan,
                sizeof(*plan)))) ||
        (lrc_state != NULL &&
            (gpu_engine_csb_ranges_overlap(lrc_state, sizeof(*lrc_state),
                ports, sizeof(*ports)) ||
             gpu_engine_csb_ranges_overlap(lrc_state, sizeof(*lrc_state),
                active_descriptors, sizeof(prepared_active)) ||
             gpu_engine_csb_ranges_overlap(lrc_state, sizeof(*lrc_state),
                pending_descriptors, sizeof(prepared_pending)) ||
             gpu_engine_csb_ranges_overlap(lrc_state, sizeof(*lrc_state),
                plan, sizeof(*plan)) ||
             gpu_engine_csb_ranges_overlap(lrc_state, sizeof(*lrc_state),
                completed, sizeof(*completed)))) ||
        (memory != NULL &&
            gpu_engine_csb_ranges_overlap(memory, sizeof(*memory), completed,
                sizeof(*completed))) ||
        (request != NULL &&
            gpu_engine_csb_ranges_overlap(request, sizeof(*request), completed,
                sizeof(*completed))) ||
        (ppgtt != NULL &&
            gpu_engine_csb_ranges_overlap(ppgtt, sizeof(*ppgtt), completed,
                sizeof(*completed)))) {
        gpu_log("I915_ENGINE: ERROR: descriptor-aware CSB outputs overlap inputs\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_engine_verify_descriptor_lifecycle(vendor, device,
        expected_generation, memory, request, ppgtt, lrc_state, pool, ports,
        active_descriptors, pending_descriptors, completed);
    if (result != 0)
        return result;
    active_count = ports->active_count;
    pending_count = ports->pending_count;

    memset(prepared_active, 0, sizeof(prepared_active));
    memset(prepared_pending, 0, sizeof(prepared_pending));
    memcpy(prepared_active, active_descriptors,
        active_count * sizeof(prepared_active[0]));
    memcpy(prepared_pending, pending_descriptors,
        pending_count * sizeof(prepared_pending[0]));
    prepared_completed = *completed;
    prepared_ports = *ports;
    result = i915_gpu_engine_csb_process_port_batch(expected_generation,
        batch, pool, &prepared_ports, &prepared_plan);
    if (result != 0)
        return result;

    for (i = 0U; i < prepared_plan.event_count; i++) {
        const struct i915_gpu_engine_csb_port_transition *transition =
            &prepared_plan.transitions[i];

        if (transition->promoted != 0U) {
            if (pending_count == 0U ||
                prepared_pending[0].software_context_id !=
                    transition->promoted_context_id) {
                gpu_log("I915_ENGINE: ERROR: promoted descriptor does not match queue head\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
            active_count = pending_count;
            pending_count = 0U;
            memcpy(prepared_active, prepared_pending,
                sizeof(prepared_active));
            memset(prepared_pending, 0, sizeof(prepared_pending));
        } else {
            if (active_count == 0U ||
                prepared_active[0].software_context_id !=
                    transition->completed_context_id) {
                gpu_log("I915_ENGINE: ERROR: completed descriptor does not match queue head\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
            if (prepared_completed.count ==
                    I915_GPU_ENGINE_COMPLETED_CONTEXT_MAX) {
                gpu_log("I915_ENGINE: ERROR: completed descriptor ledger is full\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
            prepared_completed.descriptors[prepared_completed.count++] =
                prepared_active[0];
            active_count--;
            for (j = 0U; j + 1U < I915_GPU_ENGINE_CSB_MAX_PORTS; j++)
                prepared_active[j] = prepared_active[j + 1U];
            memset(&prepared_active[I915_GPU_ENGINE_CSB_MAX_PORTS - 1U], 0,
                sizeof(prepared_active[0]));
        }
        if (active_count != transition->active_count_after ||
            pending_count != transition->pending_count_after) {
            gpu_log("I915_ENGINE: ERROR: descriptor queue count diverged from plan\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        for (j = 0U; j < I915_GPU_ENGINE_CSB_MAX_PORTS; j++) {
            uint32_t active_id = j < active_count ?
                prepared_active[j].software_context_id : 0U;
            uint32_t pending_id = j < pending_count ?
                prepared_pending[j].software_context_id : 0U;

            if (active_id != transition->active_context_ids_after[j] ||
                pending_id != transition->pending_context_ids_after[j]) {
                gpu_log("I915_ENGINE: ERROR: descriptor queue diverged from transition IDs\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
        }
    }
    if (active_count != prepared_ports.active_count ||
        pending_count != prepared_ports.pending_count) {
        gpu_log("I915_ENGINE: ERROR: descriptor queues differ from final port counts\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    for (i = 0U; i < I915_GPU_ENGINE_CSB_MAX_PORTS; i++) {
        uint32_t active_id = i < active_count ?
            prepared_active[i].software_context_id : 0U;
        uint32_t pending_id = i < pending_count ?
            prepared_pending[i].software_context_id : 0U;

        if (active_id != prepared_ports.active_context_ids[i] ||
            pending_id != prepared_ports.pending_context_ids[i]) {
            gpu_log("I915_ENGINE: ERROR: descriptor arrays differ from final port snapshot\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    result = i915_gpu_engine_verify_descriptor_lifecycle(vendor, device,
        expected_generation, memory, request, ppgtt, lrc_state, pool,
        &prepared_ports, prepared_active, prepared_pending,
        &prepared_completed);
    if (result != 0)
        return result;

    *ports = prepared_ports;
    memcpy(active_descriptors, prepared_active, sizeof(prepared_active));
    memcpy(pending_descriptors, prepared_pending, sizeof(prepared_pending));
    *completed = prepared_completed;
    *plan = prepared_plan;
    return 0;
}

static int gpu_engine_tx_error(struct i915_gpu_engine_transaction *tx,
                               int error, const char *message)
{
    tx->io.log(tx->io.context, message);
    return error;
}

static int gpu_engine_tx_read(struct i915_gpu_engine_transaction *tx,
                              uint32_t page, uint64_t *pte)
{
    int result = tx->io.read(tx->io.context, tx->original.aperture_offset,
                             page, pte);
    if (result != 0)
        return gpu_engine_tx_error(tx, result,
            "I915_ENGINE: ERROR: transaction read failed\r\n");
    return 0;
}

static int gpu_engine_tx_compare(struct i915_gpu_engine_transaction *tx,
                                 int restoring)
{
    uint32_t page;
    uint64_t pte;
    int result;

    for (page = 0U; page < tx->original.page_count; page++) {
        result = gpu_engine_tx_read(tx, page, &pte);
        if (result != 0)
            return result;
        if (pte != tx->original.ptes[page] &&
            !(restoring && page < tx->attempted_pages &&
              pte == tx->target.ptes[page]))
            return gpu_engine_tx_error(tx, I915_GPU_ENGINE_ERR_BUSY,
                "I915_ENGINE: ERROR: transaction PTE changed; "
                "refusing overwrite\r\n");
    }
    return 0;
}

int i915_gpu_engine_transaction_prepare(
    struct i915_gpu_engine_transaction *tx,
    const struct i915_gpu_engine_transaction_io *io,
    const struct i915_gpu_engine_ggtt_image *original,
    const struct i915_gpu_engine_ggtt_image *target)
{
    if (tx == NULL || io == NULL || original == NULL || target == NULL ||
        io->read == NULL || io->write == NULL || io->sync == NULL ||
        io->quiescent == NULL || io->log == NULL ||
        original->page_count == 0U ||
        original->page_count > I915_GPU_ENGINE_GGTT_SAVED_PAGES ||
        original->page_count != target->page_count ||
        original->aperture_offset != target->aperture_offset ||
        (original->aperture_offset & 4095U) != 0U ||
        (uint64_t)original->aperture_offset +
            (uint64_t)original->page_count * 4096U > 0x10000000ULL) {
        gpu_log("I915_ENGINE: ERROR: invalid mapping transaction arguments\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (tx->state != I915_GPU_ENGINE_TX_EMPTY &&
        tx->state != I915_GPU_ENGINE_TX_RESTORED) {
        io->log(io->context,
            "I915_ENGINE: ERROR: mapping transaction already retained\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    tx->original = *original;
    tx->target = *target;
    tx->io = *io;
    tx->attempted_pages = 0U;
    tx->state = I915_GPU_ENGINE_TX_PREPARED;
    return 0;
}

static int gpu_engine_tx_begin(struct i915_gpu_engine_transaction *tx)
{
    int result = tx->io.quiescent(tx->io.context);
    if (result != 0)
        return gpu_engine_tx_error(tx, result,
            "I915_ENGINE: ERROR: transaction quiescence not confirmed\r\n");
    return 0;
}

static int gpu_engine_tx_finish(struct i915_gpu_engine_transaction *tx,
                                const struct i915_gpu_engine_ggtt_image *expected)
{
    uint32_t page;
    uint64_t pte;
    int result = tx->io.sync(tx->io.context);

    if (result != 0)
        return gpu_engine_tx_error(tx, result,
            "I915_ENGINE: ERROR: transaction synchronization failed; "
            "recovery retained\r\n");
    for (page = 0U; page < expected->page_count; page++) {
        result = gpu_engine_tx_read(tx, page, &pte);
        if (result != 0)
            return result;
        if (pte != expected->ptes[page])
            return gpu_engine_tx_error(tx, I915_GPU_ENGINE_ERR_MMIO,
                "I915_ENGINE: ERROR: transaction final readback mismatch\r\n");
    }
    return 0;
}

int i915_gpu_engine_transaction_apply(struct i915_gpu_engine_transaction *tx)
{
    uint32_t page;
    uint64_t pte;
    int result;

    if (tx == NULL || tx->state != I915_GPU_ENGINE_TX_PREPARED) {
        gpu_log("I915_ENGINE: ERROR: mapping apply requires prepared transaction\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    result = gpu_engine_tx_begin(tx);
    if (result != 0)
        return result;
    result = gpu_engine_tx_compare(tx, 0);
    if (result != 0)
        return result;
    for (page = 0U; page < tx->original.page_count; page++) {
        result = gpu_engine_tx_read(tx, page, &pte);
        if (result != 0)
            return result;
        if (pte != tx->original.ptes[page])
            return gpu_engine_tx_error(tx, I915_GPU_ENGINE_ERR_BUSY,
                "I915_ENGINE: ERROR: mapping changed before write\r\n");
        /* A failed write can still have changed hardware. Record intent first. */
        tx->state = I915_GPU_ENGINE_TX_RECOVERY;
        tx->attempted_pages = page + 1U;
        result = tx->io.write(tx->io.context, tx->original.aperture_offset,
                              page, tx->target.ptes[page]);
        if (result != 0)
            return gpu_engine_tx_error(tx, result,
                "I915_ENGINE: ERROR: mapping write failed; recovery retained\r\n");
        result = gpu_engine_tx_read(tx, page, &pte);
        if (result != 0)
            return result;
        if (pte != tx->target.ptes[page])
            return gpu_engine_tx_error(tx, I915_GPU_ENGINE_ERR_MMIO,
                "I915_ENGINE: ERROR: mapping write readback mismatch\r\n");
    }
    result = gpu_engine_tx_finish(tx, &tx->target);
    if (result == 0)
        tx->state = I915_GPU_ENGINE_TX_ACTIVE;
    return result;
}

int i915_gpu_engine_transaction_restore(struct i915_gpu_engine_transaction *tx)
{
    uint32_t page;
    uint64_t pte;
    int result;

    if (tx == NULL ||
        (tx->state != I915_GPU_ENGINE_TX_ACTIVE &&
         tx->state != I915_GPU_ENGINE_TX_RECOVERY)) {
        gpu_log("I915_ENGINE: ERROR: restore requires active/recovery transaction\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    tx->state = I915_GPU_ENGINE_TX_RECOVERY;
    result = gpu_engine_tx_begin(tx);
    if (result != 0)
        return result;
    result = gpu_engine_tx_compare(tx, 1);
    if (result != 0)
        return result;
    for (page = 0U; page < tx->attempted_pages; page++) {
        result = gpu_engine_tx_read(tx, page, &pte);
        if (result != 0)
            return result;
        if (pte == tx->original.ptes[page])
            continue;
        if (pte != tx->target.ptes[page])
            return gpu_engine_tx_error(tx, I915_GPU_ENGINE_ERR_BUSY,
                "I915_ENGINE: ERROR: restore entry changed; refusing overwrite\r\n");
        result = tx->io.write(tx->io.context, tx->original.aperture_offset,
                              page, tx->original.ptes[page]);
        if (result != 0)
            return gpu_engine_tx_error(tx, result,
                "I915_ENGINE: ERROR: restore write failed; recovery retained\r\n");
    }
    result = gpu_engine_tx_finish(tx, &tx->original);
    if (result == 0) {
        tx->state = I915_GPU_ENGINE_TX_RESTORED;
        tx->attempted_pages = 0U;
    }
    return result;
}

static int gpu_engine_memory_error(struct i915_gpu_engine_memory_test *test,
                                   int error, const char *message)
{
    test->io.log(test->io.context, message);
    return error;
}

static uint32_t gpu_engine_memory_pattern(uint32_t pass, uint32_t offset)
{
    uint32_t value = (offset * 0x9E3779B1U) ^ 0xA5C35A3CU;
    if (pass == 0U)
        return 0U;
    if (pass == 1U)
        return UINT32_MAX;
    return pass == 2U ? value : ~value;
}

static int gpu_engine_memory_compare(struct i915_gpu_engine_memory_test *test,
                                     uint32_t pass, int restoring)
{
    uint32_t i, value, expected;
    int result;

    for (i = 0U; i < test->words; i++) {
        uint32_t offset = test->offset + i * 4U;
        result = test->io.read(test->io.context, offset, &value);
        if (result != 0)
            return gpu_engine_memory_error(test, result,
                "I915_ENGINE: ERROR: memory test read failed\r\n");
        expected = restoring ? test->backup[i] :
            gpu_engine_memory_pattern(pass, offset);
        if (value != expected) {
            if (!test->mismatch) {
                test->failure_offset = offset;
                test->expected = expected;
                test->observed = value;
                test->mismatch = 1;
            }
            return gpu_engine_memory_error(test, I915_GPU_ENGINE_ERR_MMIO,
                restoring ? "I915_ENGINE: ERROR: original memory readback mismatch\r\n" :
                "I915_ENGINE: ERROR: memory pattern readback mismatch\r\n");
        }
    }
    return 0;
}

int i915_gpu_engine_memory_test_restore(struct i915_gpu_engine_memory_test *test)
{
    uint32_t i;
    int result;

    if (test == NULL || !test->recovery_required) {
        gpu_log("I915_ENGINE: ERROR: memory restore requires retained backup\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    result = test->io.ready(test->io.context);
    if (result != 0) {
        gpu_engine_memory_error(test, result,
            "I915_ENGINE: ERROR: memory restore ownership/mapping not confirmed\r\n");
        goto out;
    }
    for (i = 0U; i < test->words; i++) {
        result = test->io.write(test->io.context, test->offset + i * 4U,
                                test->backup[i]);
        if (result != 0) {
            gpu_engine_memory_error(test, result,
                "I915_ENGINE: ERROR: memory restore write failed; backup retained\r\n");
            goto out;
        }
    }
    result = test->io.sync(test->io.context);
    if (result != 0) {
        gpu_engine_memory_error(test, result,
            "I915_ENGINE: ERROR: memory restore sync failed; backup retained\r\n");
        goto out;
    }
    result = gpu_engine_memory_compare(test, 0U, 1);
    if (result == 0)
        test->recovery_required = 0;
out:
    test->restore_error = result;
    return result;
}

int i915_gpu_engine_memory_test_run(
    struct i915_gpu_engine_memory_test *test,
    const struct i915_gpu_engine_memory_test_io *io,
    uint32_t aperture_offset, uint32_t bytes)
{
    uint32_t i, pass;
    int result;

    if (test == NULL || io == NULL || io->ready == NULL || io->read == NULL ||
        io->write == NULL || io->sync == NULL || io->log == NULL ||
        bytes == 0U || bytes / 4U > I915_GPU_ENGINE_MEMORY_TEST_WORDS ||
        ((aperture_offset | bytes) & 3U) != 0U ||
        (uint64_t)aperture_offset + bytes > 0x10000000ULL) {
        gpu_log("I915_ENGINE: ERROR: invalid CPU memory test arguments\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (test->recovery_required) {
        io->log(io->context,
            "I915_ENGINE: ERROR: previous memory backup retained; refusing reuse\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    test->io = *io;
    test->offset = aperture_offset;
    test->words = bytes / 4U;
    test->completed_passes = 0U;
    test->mismatch = 0;
    test->failure_offset = test->expected = test->observed = 0U;
    test->test_error = test->restore_error = 0;
    result = test->io.ready(test->io.context);
    if (result != 0) {
        gpu_engine_memory_error(test, result,
            "I915_ENGINE: ERROR: memory test ownership/mapping not confirmed\r\n");
        goto fail_before_write;
    }
    for (i = 0U; i < test->words; i++) {
        result = test->io.read(test->io.context, test->offset + i * 4U,
                               &test->backup[i]);
        if (result != 0) {
            gpu_engine_memory_error(test, result,
                "I915_ENGINE: ERROR: memory backup incomplete; no writes attempted\r\n");
            goto fail_before_write;
        }
    }
    /* From here even a failed write may have changed the tested block. */
    test->recovery_required = 1;
    for (pass = 0U; pass < 4U; pass++) {
        for (i = 0U; i < test->words; i++) {
            uint32_t offset = test->offset + i * 4U;
            result = test->io.write(test->io.context, offset,
                                    gpu_engine_memory_pattern(pass, offset));
            if (result != 0) {
                gpu_engine_memory_error(test, result,
                    "I915_ENGINE: ERROR: memory pattern write failed\r\n");
                goto restore;
            }
        }
        result = test->io.sync(test->io.context);
        if (result != 0) {
            gpu_engine_memory_error(test, result,
                "I915_ENGINE: ERROR: memory pattern sync failed\r\n");
            goto restore;
        }
        result = gpu_engine_memory_compare(test, pass, 0);
        if (result != 0)
            goto restore;
        test->completed_passes++;
    }
restore:
    test->test_error = result;
    result = i915_gpu_engine_memory_test_restore(test);
    if (test->test_error != 0)
        return test->test_error;
    return result;
fail_before_write:
    test->test_error = result;
    return result;
}

static int gpu_engine_validation_memory_ready(void *context)
{
    struct i915_gpu_engine_validation *validation = context;
    struct i915_gpu_engine_transaction *tx = &validation->mapping;
    uint32_t page;
    uint64_t pte;
    int result;

    if (tx->state != I915_GPU_ENGINE_TX_ACTIVE) {
        validation->memory_backend.log(validation->memory_backend.context,
            "I915_ENGINE: ERROR: CPU access requires ACTIVE mapping\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    result = validation->memory_backend.ready(validation->memory_backend.context);
    if (result != 0)
        return result;
    result = gpu_engine_tx_begin(tx);
    if (result != 0)
        return result;
    for (page = 0U; page < tx->target.page_count; page++) {
        result = gpu_engine_tx_read(tx, page, &pte);
        if (result != 0)
            return result;
        if (pte != tx->target.ptes[page])
            return gpu_engine_tx_error(tx, I915_GPU_ENGINE_ERR_BUSY,
                "I915_ENGINE: ERROR: CPU access target PTE changed; "
                "backup/mapping retained\r\n");
    }
    return 0;
}

static int gpu_engine_validation_memory_read(void *context, uint32_t offset,
                                             uint32_t *value)
{
    struct i915_gpu_engine_validation *validation = context;
    return validation->memory_backend.read(validation->memory_backend.context,
                                            offset, value);
}

static int gpu_engine_validation_memory_write(void *context, uint32_t offset,
                                              uint32_t value)
{
    struct i915_gpu_engine_validation *validation = context;
    return validation->memory_backend.write(validation->memory_backend.context,
                                             offset, value);
}

static int gpu_engine_validation_memory_sync(void *context)
{
    struct i915_gpu_engine_validation *validation = context;
    return validation->memory_backend.sync(validation->memory_backend.context);
}

static void gpu_engine_validation_memory_log(void *context, const char *message)
{
    struct i915_gpu_engine_validation *validation = context;
    validation->memory_backend.log(validation->memory_backend.context, message);
}

int i915_gpu_engine_validation_recover(struct i915_gpu_engine_validation *validation)
{
    int result;

    if (validation == NULL ||
        validation->state != I915_GPU_ENGINE_VALIDATION_RECOVERY) {
        gpu_log("I915_ENGINE: ERROR: validation recovery requires retained state\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    if (validation->memory.recovery_required) {
        result = i915_gpu_engine_memory_test_restore(&validation->memory);
        if (result != 0) {
            validation->cleanup_error = result;
            validation->memory.io.log(validation->memory.io.context,
                "I915_ENGINE: ERROR: memory recovery incomplete; "
                "mapping retained, do not unmap\r\n");
            return result;
        }
    }
    if (validation->mapping.state == I915_GPU_ENGINE_TX_ACTIVE ||
        validation->mapping.state == I915_GPU_ENGINE_TX_RECOVERY) {
        result = i915_gpu_engine_transaction_restore(&validation->mapping);
        if (result != 0) {
            validation->cleanup_error = result;
            return result;
        }
    } else if (validation->mapping.state != I915_GPU_ENGINE_TX_PREPARED &&
               validation->mapping.state != I915_GPU_ENGINE_TX_RESTORED) {
        gpu_log("I915_ENGINE: ERROR: invalid retained validation mapping state\r\n");
        validation->cleanup_error = I915_GPU_ENGINE_ERR_STATE;
        return validation->cleanup_error;
    }
    validation->cleanup_error = 0;
    validation->state = I915_GPU_ENGINE_VALIDATION_DONE;
    return 0;
}

int i915_gpu_engine_validation_run(
    struct i915_gpu_engine_validation *validation,
    const struct i915_gpu_engine_transaction_io *mapping_io,
    const struct i915_gpu_engine_memory_test_io *memory_io,
    const struct i915_gpu_engine_ggtt_image *original,
    const struct i915_gpu_engine_ggtt_image *target,
    uint32_t aperture_offset, uint32_t bytes)
{
    uint32_t first, last, page;
    struct i915_gpu_engine_memory_test_io checked_memory;
    int result;

    if (validation == NULL || original == NULL || target == NULL ||
        memory_io == NULL || memory_io->ready == NULL || memory_io->read == NULL ||
        memory_io->write == NULL || memory_io->sync == NULL || memory_io->log == NULL ||
        bytes == 0U || bytes > I915_GPU_ENGINE_MEMORY_TEST_WORDS * 4U ||
        ((aperture_offset | bytes) & 3U) != 0U ||
        target->page_count == 0U || target->page_count > I915_GPU_ENGINE_GGTT_SAVED_PAGES ||
        aperture_offset < target->aperture_offset ||
        (uint64_t)aperture_offset + bytes >
            (uint64_t)target->aperture_offset + (uint64_t)target->page_count * 4096U) {
        gpu_log("I915_ENGINE: ERROR: invalid integrated validation range/backend\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if ((validation->state != I915_GPU_ENGINE_VALIDATION_EMPTY &&
         validation->state != I915_GPU_ENGINE_VALIDATION_DONE) ||
        validation->memory.recovery_required ||
        validation->mapping.state == I915_GPU_ENGINE_TX_ACTIVE ||
        validation->mapping.state == I915_GPU_ENGINE_TX_RECOVERY) {
        gpu_log("I915_ENGINE: ERROR: validation state retained; refusing reuse\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    first = (aperture_offset - target->aperture_offset) / 4096U;
    last = (uint32_t)(((uint64_t)aperture_offset + bytes - 1U -
                       target->aperture_offset) / 4096U);
    for (page = first; page <= last; page++) {
        if ((target->ptes[page] & 1ULL) == 0ULL) {
            gpu_log("I915_ENGINE: ERROR: validation range includes invalid/guard page\r\n");
            return I915_GPU_ENGINE_ERR_PARAM;
        }
    }
    if (validation->state == I915_GPU_ENGINE_VALIDATION_DONE &&
        validation->mapping.state == I915_GPU_ENGINE_TX_PREPARED)
        validation->mapping.state = I915_GPU_ENGINE_TX_EMPTY;
    result = i915_gpu_engine_transaction_prepare(&validation->mapping,
                                                  mapping_io, original, target);
    if (result != 0)
        return result;
    validation->memory_backend = *memory_io;
    checked_memory.context = validation;
    checked_memory.ready = gpu_engine_validation_memory_ready;
    checked_memory.read = gpu_engine_validation_memory_read;
    checked_memory.write = gpu_engine_validation_memory_write;
    checked_memory.sync = gpu_engine_validation_memory_sync;
    checked_memory.log = gpu_engine_validation_memory_log;
    validation->primary_error = validation->cleanup_error = 0;
    validation->state = I915_GPU_ENGINE_VALIDATION_RECOVERY;
    result = i915_gpu_engine_transaction_apply(&validation->mapping);
    if (result == 0)
        result = i915_gpu_engine_memory_test_run(&validation->memory,
                                                 &checked_memory, aperture_offset, bytes);
    validation->primary_error = result;
    if (validation->memory.recovery_required) {
        validation->cleanup_error = validation->memory.restore_error;
        validation->memory.io.log(validation->memory.io.context,
            "I915_ENGINE: ERROR: memory backup retained; "
            "mapping recovery deferred to explicit retry\r\n");
        return result;
    }
    result = i915_gpu_engine_validation_recover(validation);
    return validation->primary_error != 0 ? validation->primary_error : result;
}

static struct i915_gpu_engine_ggtt_image gpu_engine_ggtt_saved;
static int gpu_engine_ggtt_saved_valid;
static struct i915_gpu_engine_memory_plan gpu_engine_staged_plan;
static int gpu_engine_staged_valid;
static struct i915_gpu_engine_region_ledger gpu_engine_regions;
static int gpu_engine_regions_ready(void);

static int gpu_engine_lifecycle_guard(
    enum i915_gpu_lifecycle_operation operation)
{
    (void)operation;
    if (gpu_engine_3d_forcewake_pending ||
        gpu_engine_forcewake_owned || gpu_engine_stop_owned ||
        gpu_engine_tlb_pending || gpu_engine_reset_recovery || gpu_engine_ggtt_saved_valid ||
        gpu_engine_staged_valid || gpu_engine_dma_mapping_retained) {
        gpu_log("I915_ENGINE: lifecycle blocked; retained engine/DMA state "
                "requires guest termination/recovery\r\n");
        return I915_GPU_ENGINE_ERR_BUSY;
    }
    return 0;
}

int i915_gpu_engine_attach_lifecycle(void)
{
    int result = i915_gpu_drv_register_lifecycle_guard(gpu_engine_lifecycle_guard);

    if (result != 0)
        gpu_log("I915_ENGINE: ERROR: lifecycle guard registration failed\r\n");
    return result;
}

#if GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS || GPU_TEST_3D_RCS_STORE_ENTRY
#if GPU_TEST_3D_CONTEXT_TEST || GPU_TEST_3D_DMA_CPU_PAGE_OBSERVE
#include "i915_dma_cpu_page.h"

static int gpu_engine_observe_dma_cpu_pages(void *mapped)
{
    I915_DMA_CPU_PAGEINFO info = { 0 }, first = { 0 }, last = { 0 };
    uint32_t selector_pages[8] = { 0U };
    uint32_t page, selector;
    int result;

    for (page = 0U; page < I915_GPU_DMA_PAGES; page++) {
        result = i915_dma_cpu_page_ref(mapped, page, &info);
        if (result != E_OK) {
            gpu_engine_log_hex("DMA CPU attribute failed page", page);
            gpu_engine_log_hex("DMA CPU attribute service result",
                (uint32_t)result);
            return I915_GPU_ENGINE_ERR_OS;
        }
        if (info.version != 1U ||
            info.virtual_address != (uint32_t)(uintptr_t)mapped +
                page * GPU_TEST_PAGE_SIZE ||
            info.physical_address != I915_GPU_ENGINE_ACRN_DMA_BASE +
                page * GPU_TEST_PAGE_SIZE ||
            (info.pde & 1U) == 0U || (info.pde & 0x80U) != 0U ||
            (info.pte & 1U) == 0U ||
            (info.pte & 0xFFFFF000U) != info.physical_address) {
            gpu_engine_log_hex("DMA CPU attribute invalid page", page);
            return I915_GPU_ENGINE_ERR_STATE;
        }
        if (page == 0U) {
            first = info;
        } else if (info.logical_space != first.logical_space ||
            info.cr0 != first.cr0 || info.cr3 != first.cr3 ||
            info.cr4 != first.cr4 || info.pat_low != first.pat_low ||
            info.pat_high != first.pat_high) {
            gpu_engine_log_hex("DMA CPU attribute inconsistent page", page);
            return I915_GPU_ENGINE_ERR_STATE;
        }
        selector = ((info.pte >> 3) & 3U) | ((info.pte >> 5) & 4U);
        selector_pages[selector]++;
        last = info;
    }

    gpu_log("I915_3D: DMA_CPU_PAGE_OBSERVATION_V1: individually "
            "OS-protected page reads; raw CPU PTE/PAT selector observations; "
            "NOT a range snapshot or effective cache-type proof\r\n");
    gpu_engine_log_hex("fixed context DMA CPU pages observed", I915_GPU_DMA_PAGES);
    gpu_engine_log_hex("fixed context DMA CPU logical space", first.logical_space);
    gpu_engine_log_hex("fixed context DMA CPU CR0", first.cr0);
    gpu_engine_log_hex("fixed context DMA CPU CR3", first.cr3);
    gpu_engine_log_hex("fixed context DMA CPU CR4", first.cr4);
    gpu_engine_log_hex("fixed context DMA CPU PAT low", first.pat_low);
    gpu_engine_log_hex("fixed context DMA CPU PAT high", first.pat_high);
    gpu_engine_log_hex("fixed context DMA CPU first virtual", first.virtual_address);
    gpu_engine_log_hex("fixed context DMA CPU first physical", first.physical_address);
    gpu_engine_log_hex("fixed context DMA CPU first PDE", first.pde);
    gpu_engine_log_hex("fixed context DMA CPU first PTE", first.pte);
    gpu_engine_log_hex("fixed context DMA CPU last virtual", last.virtual_address);
    gpu_engine_log_hex("fixed context DMA CPU last physical", last.physical_address);
    gpu_engine_log_hex("fixed context DMA CPU last PDE", last.pde);
    gpu_engine_log_hex("fixed context DMA CPU last PTE", last.pte);
    for (selector = 0U; selector < 8U; selector++) {
        static const char *const labels[8] = {
            "fixed context DMA CPU PAT selector 0 pages",
            "fixed context DMA CPU PAT selector 1 pages",
            "fixed context DMA CPU PAT selector 2 pages",
            "fixed context DMA CPU PAT selector 3 pages",
            "fixed context DMA CPU PAT selector 4 pages",
            "fixed context DMA CPU PAT selector 5 pages",
            "fixed context DMA CPU PAT selector 6 pages",
            "fixed context DMA CPU PAT selector 7 pages"
        };
        gpu_engine_log_hex(labels[selector], selector_pages[selector]);
    }
    return 0;
}
#endif

static int gpu_engine_map_dma_cpu(volatile uint8_t **cpu_base)
{
    volatile uint32_t *directory, *tables[2] = { NULL, NULL };
    uint32_t cr0, cr3, cr4, pa, i, j, index, pde, expected, pte, virtual_base;

#if GPU_TEST_3D_RCS_STORE_ENTRY
    if (cpu_base != NULL) {
        void *mapped = NULL;
        void *physical;
        int result;

        if (gpu_engine_dma_mapping_retained) {
            gpu_engine_log_hex("retained DMA CPU alias",
                (uint32_t)(uintptr_t)gpu_engine_dma_mapping_alias);
            gpu_engine_log_hex("retained DMA CPU alias verified",
                (uint32_t)gpu_engine_dma_mapping_verified);
            gpu_log("I915_ENGINE: ERROR: OS DMA mapping already retained; no retry\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        /* The OS may fail after a partially unsuccessful internal rollback. */
        gpu_engine_dma_mapping_retained = 1;
        result = MapMemory((void *)(uintptr_t)I915_GPU_ENGINE_ACRN_DMA_BASE,
            I915_GPU_ENGINE_ACRN_DMA_BYTES, MM_USER | MM_READ | MM_WRITE, &mapped);
        if (result < E_OK) {
            gpu_engine_log_hex("DMA MapMemory error", (uint32_t)result);
            gpu_log("I915_ENGINE: ERROR: OS DMA MapMemory failed; outcome uncertain, "
                    "retained until guest termination\r\n");
            return I915_GPU_ENGINE_ERR_OS;
        }
        gpu_engine_dma_mapping_alias = mapped;
        if (mapped == NULL || ((uintptr_t)mapped & (GPU_TEST_PAGE_SIZE - 1U)) ||
            (uint64_t)(uintptr_t)mapped >
                0x100000000ULL - I915_GPU_ENGINE_ACRN_DMA_BYTES) {
            gpu_engine_staged_valid = 1;
            gpu_log("I915_ENGINE: ERROR: invalid OS DMA mapping; retained until guest termination\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        for (i = 0U; i < I915_GPU_ENGINE_ACRN_DMA_BYTES; i += GPU_TEST_PAGE_SIZE) {
            physical = NULL;
            result = CnvPhysicalAddr((uint8_t *)mapped + i, GPU_TEST_PAGE_SIZE, &physical);
            if (result < (int)GPU_TEST_PAGE_SIZE ||
                (uintptr_t)physical != (uintptr_t)I915_GPU_ENGINE_ACRN_DMA_BASE + i) {
                gpu_engine_staged_valid = 1;
                gpu_engine_log_hex("DMA CPU failed offset", i);
                gpu_engine_log_hex("DMA CPU physical observed", (uint32_t)(uintptr_t)physical);
                gpu_engine_log_hex("DMA CnvPhysicalAddr result", (uint32_t)result);
                gpu_log("I915_ENGINE: ERROR: OS DMA mapping verification failed; "
                        "retained until guest termination\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
        }
#if GPU_TEST_3D_CONTEXT_TEST || GPU_TEST_3D_DMA_CPU_PAGE_OBSERVE
        result = gpu_engine_observe_dma_cpu_pages(mapped);
        if (result != 0) {
            gpu_engine_staged_valid = 1;
            gpu_log("I915_ENGINE: ERROR: OS DMA CPU page observation failed; "
                    "mapping retained until guest termination\r\n");
            return result;
        }
#endif
        gpu_engine_dma_mapping_verified = 1;
        *cpu_base = mapped;
        gpu_log("I915_ENGINE: DMA_MAPPING_RETAINED_V1: verified alias; "
                "no retry or release\r\n");
        gpu_engine_log_hex("DMA CPU virtual base",
            (uint32_t)(uintptr_t)gpu_engine_dma_mapping_alias);
        gpu_log("I915_ENGINE: OS MapMemory DMA mapping verified; "
                "GPU addresses remain guest physical\r\n");
        gpu_engine_log_hex("DMA guest physical end",
            (uint32_t)(I915_GPU_ENGINE_ACRN_DMA_BASE + I915_GPU_ENGINE_ACRN_DMA_BYTES));
        return 0;
    }
#else
    if (cpu_base != NULL) {
        gpu_log("I915_ENGINE: ERROR: OS DMA alias requires dedicated RCS build\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
#endif
#if I915_GPU_DMA16_PROBE
    gpu_log("I915_ENGINE: ERROR: expanded DMA probe requires the OS DMA alias\r\n");
    return I915_GPU_ENGINE_ERR_STATE;
#endif
    if ((gpu_read_cs() & 3U) != 0U) {
        gpu_log("I915_ENGINE: ERROR: DMA CPU mapping requires CPL0\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    cr0 = gpu_read_cr0();
    cr3 = gpu_read_cr3();
    cr4 = gpu_read_cr4();
    if (!(cr0 & GPU_CR0_PG) || !(cr4 & GPU_CR4_PSE) ||
        (cr4 & GPU_CR4_PAE) || (cr3 & 0xFFFFF000U) == 0U) {
        gpu_log("I915_ENGINE: ERROR: DMA CPU mapping requires non-PAE PSE paging\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    directory = (volatile uint32_t *)(uintptr_t)(cr3 & 0xFFFFF000U);
    if (!gpu_translate(directory, (uint32_t)(uintptr_t)&gpu_translate_probe, &pa) ||
        pa != (uint32_t)(uintptr_t)&gpu_translate_probe) {
        gpu_log("I915_ENGINE: ERROR: DMA CPU mapping page tables not identity-mapped\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    virtual_base = (uint32_t)I915_GPU_ENGINE_ACRN_DMA_BASE;
    index = virtual_base >> 22;
    /* Check both entries before changing either. Preserve compatible existing
     * BCS mappings, but never overwrite another mapping or software PTE data. */
    for (i = 0U; i < 2U; i++) {
        pde = directory[index + i];
        expected = (uint32_t)I915_GPU_ENGINE_ACRN_DMA_BASE +
            i * GPU_LARGE_PAGE_SIZE + 0x87U;
        gpu_engine_log_hex("DMA CPU PDE before", pde);
        if (pde == 0U || (pde & ~0x60U) == expected)
            continue;
        if ((pde & 0xFFFU & ~0x20U) != 7U) {
            gpu_log("I915_ENGINE: ERROR: DMA CPU mapping conflicts with existing PDE\r\n");
            return I915_GPU_ENGINE_ERR_BUSY;
        }
        pa = pde & 0xFFFFF000U;
        if ((pa >= I915_GPU_ENGINE_ACRN_DMA_BASE &&
             pa < I915_GPU_ENGINE_ACRN_DMA_BASE + I915_GPU_ENGINE_ACRN_DMA_BYTES) ||
            (i != 0U && tables[0] == (volatile uint32_t *)(uintptr_t)pa)) {
            gpu_log("I915_ENGINE: ERROR: DMA CPU page table aliases DMA or another table\r\n");
            return I915_GPU_ENGINE_ERR_BUSY;
        }
        if (!gpu_translate(directory, pde & 0xFFFFF000U, &pa) ||
            pa != (pde & 0xFFFFF000U)) {
            gpu_log("I915_ENGINE: ERROR: DMA CPU page table not identity-mapped\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        tables[i] = (volatile uint32_t *)(uintptr_t)pa;
        for (j = 0U; j < 1024U; j++) {
            uint32_t va = virtual_base +
                i * GPU_LARGE_PAGE_SIZE + j * GPU_TEST_PAGE_SIZE;
            uint32_t physical = (uint32_t)I915_GPU_ENGINE_ACRN_DMA_BASE +
                i * GPU_LARGE_PAGE_SIZE + j * GPU_TEST_PAGE_SIZE;
            pte = tables[i][j];
            if (pte != 0U && (pte & ~0x60U) != (physical | 7U)) {
                gpu_engine_log_hex("DMA CPU conflicting VA", va);
                gpu_engine_log_hex("DMA CPU conflicting PTE", pte);
                gpu_log("I915_ENGINE: ERROR: DMA CPU mapping conflicts with existing PTE\r\n");
                return I915_GPU_ENGINE_ERR_BUSY;
            }
        }
    }
    for (i = 0U; i < 2U; i++) {
        if (tables[i] != NULL) {
            for (j = 0U; j < 1024U; j++) {
                if (tables[i][j] == 0U)
                    tables[i][j] = ((uint32_t)I915_GPU_ENGINE_ACRN_DMA_BASE +
                        i * GPU_LARGE_PAGE_SIZE + j * GPU_TEST_PAGE_SIZE) | 7U;
            }
        } else if (directory[index + i] == 0U) {
            directory[index + i] = (uint32_t)I915_GPU_ENGINE_ACRN_DMA_BASE +
                i * GPU_LARGE_PAGE_SIZE + 0x87U;
        }
    }
    gpu_flush_tlb_and_caches(cr4);
    for (i = 0U; i < I915_GPU_ENGINE_ACRN_DMA_BYTES; i += GPU_TEST_PAGE_SIZE) {
        uint32_t va = virtual_base + i;
        if (!gpu_translate(directory, va, &pa) ||
            pa != (uint32_t)I915_GPU_ENGINE_ACRN_DMA_BASE + i) {
            gpu_engine_log_hex("DMA CPU mapping failed VA", va);
            gpu_log("I915_ENGINE: ERROR: DMA CPU mapping verification failed\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    if (cpu_base != NULL)
        *cpu_base = (volatile uint8_t *)(uintptr_t)virtual_base;
    gpu_engine_log_hex("DMA CPU virtual base", virtual_base);
    gpu_log("I915_ENGINE: DMA CPU mapping verified to guest physical "
            "0x40000000..0x40800000; NOT GPU/IOMMU verification\r\n");
    return 0;
}
#endif

static int gpu_engine_journal_ready(void)
{
    int result = i915_gpu_engine_attach_lifecycle();

    if (result != 0)
        return result;
    if (!gpu_device_ready || gpu_device.bar0_virt == NULL ||
        gpu_device.vendor_id != GPU_TEST_VENDOR_INTEL ||
        gpu_device.device_id != GPU_TEST_DEVICE_ADL_N ||
        gpu_engine_forcewake_owned || gpu_engine_stop_owned ||
        gpu_engine_tlb_pending || gpu_engine_reset_recovery ||
        gpu_engine_3d_forcewake_pending) {
        gpu_log("I915_ENGINE: ERROR: GGTT journal requires initialized ADL-N "
                "and completed diagnostics/released forcewake\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    return gpu_engine_regions_ready();
}

static int gpu_engine_stolen_bounds(uint64_t *base, uint64_t *bytes,
                                    uint64_t *usable_end)
{
    uint32_t ggc, low, high, reserved_low, reserved_high, gms;
    uint64_t size, start, reserved, reserved_size;

    ggc = gpu_pci_read32(gpu_device.bus, gpu_device.device,
                         gpu_device.function, 0x50U);
    low = gpu_pci_read32(gpu_device.bus, gpu_device.device,
                         gpu_device.function, 0xC0U);
    high = gpu_pci_read32(gpu_device.bus, gpu_device.device,
                          gpu_device.function, 0xC4U);
    reserved_low = gpu_test_read_reg(&gpu_device, 0x1082C0U);
    reserved_high = gpu_test_read_reg(&gpu_device, 0x1082C4U);
    if (ggc == UINT32_MAX || low == UINT32_MAX || high == UINT32_MAX ||
        reserved_low == UINT32_MAX || reserved_high == UINT32_MAX) {
        gpu_log("I915_ENGINE: ERROR: DSM boundary observation unavailable\r\n");
        return I915_GPU_ENGINE_ERR_MMIO;
    }
    gms = (ggc >> 8) & 0xFFU;
    if (gms <= 0x10U)
        size = (uint64_t)gms * 32U * 1024U * 1024U;
    else if (gms == 0x20U)
        size = 1024ULL * 1024U * 1024U;
    else if (gms == 0x30U)
        size = 1536ULL * 1024U * 1024U;
    else if (gms == 0x40U)
        size = 2048ULL * 1024U * 1024U;
    else if (gms >= 0xF0U && gms <= 0xFEU)
        size = (uint64_t)(gms - 0xF0U + 1U) * 4U * 1024U * 1024U;
    else {
        gpu_log("I915_ENGINE: ERROR: unsupported GGC stolen size encoding\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    start = ((uint64_t)high << 32) | (low & 0xFFF00000U);
    reserved = (((uint64_t)reserved_high << 32) | reserved_low) &
        0xFFFFFFFFFFF00000ULL;
    reserved_size = 0x100000ULL << ((reserved_low >> 7) & 3U);
    if (start == 0ULL || size == 0ULL || start > UINT64_MAX - size ||
        reserved <= start || reserved >= start + size ||
        reserved_size > start + size - reserved ||
        reserved - start <= GPU_TEST_PAGE_SIZE) {
        gpu_log("I915_ENGINE: ERROR: inconsistent DSM/hardware reservation\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    *base = start;
    *bytes = size;
    *usable_end = reserved;
    return 0;
}

static int gpu_engine_region_add(struct i915_gpu_engine_region_ledger *ledger,
                                 const struct i915_gpu_engine_region *region,
                                 uint64_t base, uint64_t usable_end)
{
    uint32_t i;

    if (ledger->count >= I915_GPU_ENGINE_REGIONS || region->bytes == 0U ||
        region->role < I915_GPU_ENGINE_REGION_SCANOUT0 ||
        region->role > I915_GPU_ENGINE_REGION_CANDIDATE ||
        ((region->physical | region->aperture | region->bytes) &
         (GPU_TEST_PAGE_SIZE - 1U)) != 0ULL ||
        region->physical < base + GPU_TEST_PAGE_SIZE ||
        region->physical >= usable_end ||
        region->bytes > usable_end - region->physical ||
        (uint64_t)region->aperture + region->bytes > 0x10000000ULL) {
        gpu_log("I915_ENGINE: ERROR: region ledger bounds/alignment invalid\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    for (i = 0U; i < ledger->count; i++) {
        const struct i915_gpu_engine_region *other = &ledger->regions[i];
        if (region->role == other->role ||
            gpu_engine_ranges_overlap(region->physical, region->bytes,
                                      other->physical, other->bytes) ||
            gpu_engine_ranges_overlap(region->aperture, region->bytes,
                                      other->aperture, other->bytes)) {
            gpu_log("I915_ENGINE: ERROR: region ledger physical/aperture "
                    "overlap or duplicate role\r\n");
            return I915_GPU_ENGINE_ERR_BUSY;
        }
    }
    ledger->regions[ledger->count++] = *region;
    return 0;
}

static int gpu_engine_regions_ready(void)
{
    struct i915_gpu_engine_region_ledger fresh = {0};
    uint64_t generation = i915_gpu_drv_get_generation();
    uint64_t base, bytes, usable_end;
    uint32_t i;
    int result;

    if (generation == 0ULL) {
        gpu_log("I915_ENGINE: ERROR: region ledger requires device generation\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    if (gpu_engine_regions.generation == generation)
        return 0;
    if (gpu_engine_ggtt_saved_valid || gpu_engine_staged_valid) {
        gpu_log("I915_ENGINE: ERROR: stale region/journal generation; "
                "retained state must not be reused/discarded\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    result = gpu_engine_stolen_bounds(&base, &bytes, &usable_end);
    if (result != 0)
        return result;
    fresh.generation = generation;
    for (i = 0U; i < GPU_BUFFER_COUNT; i++) {
        struct i915_gpu_engine_region region;
        region.physical = gpu_surface_phys[i];
        region.aperture = gpu_surface_offsets[i];
        region.bytes = GPU_TEST_FB_BYTES;
        region.role = i == 0U ? I915_GPU_ENGINE_REGION_SCANOUT0 :
                               I915_GPU_ENGINE_REGION_SCANOUT1;
        result = gpu_engine_region_add(&fresh, &region, base, usable_end);
        if (result != 0)
            return result;
    }
    gpu_engine_regions = fresh;
    gpu_log("I915_ENGINE: region ledger initialized: two display reservations; "
            "software lifetime only\r\n");
    return 0;
}

int i915_gpu_engine_regions_snapshot(struct i915_gpu_engine_region_ledger *ledger)
{
    int result;

    if (ledger == NULL) {
        gpu_log("I915_ENGINE: ERROR: region ledger output required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_drv_lock();
    if (result != 0)
        return result;
    result = gpu_engine_journal_ready();
    if (result == 0)
        *ledger = gpu_engine_regions;
    i915_gpu_drv_unlock();
    return result;
}

static int gpu_engine_read_raw_pte(uint32_t aperture, uint32_t page,
                                    uint64_t *value)
{
    uint32_t offset = GPU_TEST_GGTT_PTE_OFFSET +
        (aperture / GPU_TEST_PAGE_SIZE + page) * 8U;
    uint32_t lo = gpu_test_read_reg(&gpu_device, offset);
    uint32_t hi = gpu_test_read_reg(&gpu_device, offset + 4U);

    if (lo == UINT32_MAX || hi == UINT32_MAX) {
        gpu_log("I915_ENGINE: ERROR: journal PTE read unavailable\r\n");
        gpu_engine_log_hex("journal failed page", page);
        return I915_GPU_ENGINE_ERR_MMIO;
    }
    *value = ((uint64_t)hi << 32) | lo;
    return 0;
}

static int gpu_engine_journal_compare(
    const struct i915_gpu_engine_ggtt_image *image)
{
    uint32_t page;
    uint64_t current;
    int result;

    for (page = 0U; page < image->page_count; page++) {
        result = gpu_engine_read_raw_pte(image->aperture_offset, page, &current);
        if (result != 0)
            return result;
        if (current != image->ptes[page]) {
            gpu_engine_log_hex("journal changed page", page);
            gpu_log("I915_ENGINE: ERROR: GGTT journal mismatch; "
                    "do not restore automatically\r\n");
            return I915_GPU_ENGINE_ERR_BUSY;
        }
    }
    return 0;
}

int i915_gpu_engine_ggtt_capture(uint32_t aperture_offset, uint32_t bytes)
{
    uint32_t page, buffer;
    int result;

    if (bytes == 0U || bytes / GPU_TEST_PAGE_SIZE >
        I915_GPU_ENGINE_GGTT_JOURNAL_MAX_PAGES ||
        ((aperture_offset | bytes) & (GPU_TEST_PAGE_SIZE - 1U)) != 0U ||
        (uint64_t)aperture_offset + bytes > 0x10000000ULL) {
        gpu_log("I915_ENGINE: ERROR: invalid GGTT journal range\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_drv_lock();
    if (result != 0) {
        gpu_log("I915_ENGINE: ERROR: GGTT journal lock failed\r\n");
        return result;
    }
    result = gpu_engine_journal_ready();
    if (result != 0)
        goto out;
    if (gpu_engine_ggtt_saved_valid) {
        gpu_log("I915_ENGINE: ERROR: existing GGTT journal retained\r\n");
        result = I915_GPU_ENGINE_ERR_BUSY;
        goto out;
    }
    for (buffer = 0U; buffer < GPU_BUFFER_COUNT; buffer++) {
        if (gpu_engine_ranges_overlap(aperture_offset, bytes,
                                      gpu_surface_offsets[buffer],
                                      GPU_TEST_FB_BYTES)) {
            gpu_log("I915_ENGINE: ERROR: journal overlaps scanout aperture\r\n");
            result = I915_GPU_ENGINE_ERR_PARAM;
            goto out;
        }
    }
    gpu_engine_ggtt_saved.aperture_offset = aperture_offset;
    gpu_engine_ggtt_saved.page_count = bytes / GPU_TEST_PAGE_SIZE;
    for (page = 0U; page < gpu_engine_ggtt_saved.page_count; page++) {
        result = gpu_engine_read_raw_pte(aperture_offset, page,
                                         &gpu_engine_ggtt_saved.ptes[page]);
        if (result != 0)
            goto out;
    }
    result = gpu_engine_journal_compare(&gpu_engine_ggtt_saved);
    if (result == 0) {
        gpu_engine_ggtt_saved_valid = 1;
        gpu_log("I915_ENGINE: GGTT journal captured in RAM; "
                "two matching passes, NOT an ownership claim\r\n");
    }
out:
    i915_gpu_drv_unlock();
    return result;
}

static int gpu_engine_journal_access(
    struct i915_gpu_engine_ggtt_image *image, int discard)
{
    int result = i915_gpu_drv_lock();

    if (result != 0) {
        gpu_log("I915_ENGINE: ERROR: GGTT journal lock failed\r\n");
        return result;
    }
    result = gpu_engine_journal_ready();
    if (result != 0)
        goto out;
    if (!gpu_engine_ggtt_saved_valid) {
        gpu_log("I915_ENGINE: ERROR: no complete GGTT journal\r\n");
        result = I915_GPU_ENGINE_ERR_STATE;
        goto out;
    }
    result = gpu_engine_journal_compare(&gpu_engine_ggtt_saved);
    if (result != 0)
        goto out;
    if (image != NULL)
        *image = gpu_engine_ggtt_saved;
    if (discard) {
        gpu_engine_ggtt_saved_valid = 0;
        gpu_engine_staged_valid = 0;
        gpu_engine_regions.count = GPU_BUFFER_COUNT;
        gpu_engine_regions.regions[GPU_BUFFER_COUNT] =
            (struct i915_gpu_engine_region){0};
    }
out:
    i915_gpu_drv_unlock();
    return result;
}

int i915_gpu_engine_ggtt_verify(void)
{
    return gpu_engine_journal_access(NULL, 0);
}

int i915_gpu_engine_ggtt_export(struct i915_gpu_engine_ggtt_image *image)
{
    if (image == NULL) {
        gpu_log("I915_ENGINE: ERROR: GGTT restore image output required\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    return gpu_engine_journal_access(image, 0);
}

int i915_gpu_engine_ggtt_discard(void)
{
    return gpu_engine_journal_access(NULL, 1);
}

int i915_gpu_engine_ggtt_prepare(
    const struct i915_gpu_engine_memory_plan *plan,
    struct i915_gpu_engine_ggtt_image *image)
{
    struct i915_gpu_engine_memory_plan canonical;
    uint32_t i, page;
    int result;

    if (plan == NULL || image == NULL ||
        plan->stolen_phys >= 0x0001000000000000ULL ||
        plan->reserved_bytes > 0x0001000000000000ULL - plan->stolen_phys) {
        gpu_log("I915_ENGINE: ERROR: invalid GGTT mapping image arguments\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_drv_lock();
    if (result != 0) {
        gpu_log("I915_ENGINE: ERROR: mapping image lock failed\r\n");
        return result;
    }
    result = gpu_engine_journal_ready();
    if (result != 0)
        goto out;
    if (!gpu_engine_ggtt_saved_valid ||
        plan->aperture_offset != gpu_engine_ggtt_saved.aperture_offset ||
        plan->reserved_bytes !=
            gpu_engine_ggtt_saved.page_count * GPU_TEST_PAGE_SIZE) {
        gpu_log("I915_ENGINE: ERROR: mapping plan requires matching journal\r\n");
        result = I915_GPU_ENGINE_ERR_STATE;
        goto out;
    }
    result = i915_gpu_engine_plan_memory(plan->stolen_phys,
        plan->aperture_offset, plan->reserved_bytes,
        plan->blocks[1].bytes, &canonical);
    if (result != 0)
        goto out;
    for (i = 0U; i < I915_GPU_ENGINE_MEMORY_BLOCKS; i++) {
        if (plan->blocks[i].offset != canonical.blocks[i].offset ||
            plan->blocks[i].bytes != canonical.blocks[i].bytes) {
            gpu_log("I915_ENGINE: ERROR: mapping plan layout changed\r\n");
            result = I915_GPU_ENGINE_ERR_PARAM;
            goto out;
        }
    }
    result = gpu_engine_journal_compare(&gpu_engine_ggtt_saved);
    if (result != 0)
        goto out;
    image->aperture_offset = canonical.aperture_offset;
    image->page_count = gpu_engine_ggtt_saved.page_count;
    for (page = 0U; page < I915_GPU_ENGINE_GGTT_SAVED_PAGES; page++)
        image->ptes[page] = 0ULL;
    for (i = 0U; i < I915_GPU_ENGINE_MEMORY_BLOCKS; i++) {
        uint32_t first = canonical.blocks[i].offset / GPU_TEST_PAGE_SIZE;
        uint32_t count = canonical.blocks[i].bytes / GPU_TEST_PAGE_SIZE;
        for (page = first; page < first + count; page++)
            image->ptes[page] =
                (canonical.stolen_phys + (uint64_t)page * GPU_TEST_PAGE_SIZE) |
                GPU_TEST_PTE_VALID;
    }
    gpu_log("I915_ENGINE: mapping image prepared in RAM only; "
            "guards invalid, ownership NOT VERIFIED\r\n");
out:
    i915_gpu_drv_unlock();
    return result;
}

int i915_gpu_engine_reservation_stage(
    const struct i915_gpu_engine_memory_plan *plan,
    const struct i915_gpu_engine_reservation_policy *policy,
    uint32_t *blockers)
{
    struct i915_gpu_engine_memory_plan canonical;
    uint64_t stolen_base, stolen_bytes, usable_end;
    uint32_t blocked, i, empty_apertures, target_zero_pages;
    int result;

    if (plan == NULL || policy == NULL || blockers == NULL ||
        policy->stolen_bytes == 0ULL ||
        policy->stolen_base > UINT64_MAX - policy->stolen_bytes ||
        policy->exclusion_count > I915_GPU_ENGINE_EXCLUSIONS_MAX ||
        (policy->confirmed_conditions & ~7U) != 0U) {
        gpu_log("I915_ENGINE: ERROR: invalid reservation policy\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    for (i = 0U; i < policy->exclusion_count; i++) {
        const struct i915_gpu_engine_exclusion *range = &policy->exclusions[i];
        if (range->bytes == 0ULL || range->base > UINT64_MAX - range->bytes ||
            range->aperture > 1U) {
            gpu_log("I915_ENGINE: ERROR: invalid reservation exclusion\r\n");
            return I915_GPU_ENGINE_ERR_PARAM;
        }
    }
    result = i915_gpu_drv_lock();
    if (result != 0) {
        gpu_log("I915_ENGINE: ERROR: reservation lock failed\r\n");
        return result;
    }
    result = gpu_engine_journal_ready();
    if (result != 0)
        goto out;
    if (gpu_engine_staged_valid) {
        gpu_log("I915_ENGINE: ERROR: staged reservation retained\r\n");
        result = I915_GPU_ENGINE_ERR_STATE;
        goto out;
    }
    result = i915_gpu_engine_plan_memory(plan->stolen_phys,
        plan->aperture_offset, plan->reserved_bytes, plan->blocks[1].bytes,
        &canonical);
    if (result != 0)
        goto out;
    for (i = 0U; i < I915_GPU_ENGINE_MEMORY_BLOCKS; i++) {
        if (canonical.blocks[i].offset != plan->blocks[i].offset ||
            canonical.blocks[i].bytes != plan->blocks[i].bytes) {
            gpu_log("I915_ENGINE: ERROR: reservation layout changed\r\n");
            result = I915_GPU_ENGINE_ERR_PARAM;
            goto out;
        }
    }
    result = gpu_engine_stolen_bounds(&stolen_base, &stolen_bytes, &usable_end);
    if (result != 0)
        goto out;
    blocked = 7U & ~policy->confirmed_conditions;
    if (plan->stolen_phys < policy->stolen_base ||
        plan->stolen_phys >= policy->stolen_base + policy->stolen_bytes ||
        plan->reserved_bytes >
            policy->stolen_base + policy->stolen_bytes - plan->stolen_phys)
        blocked |= I915_GPU_ENGINE_BLOCKED_RANGE;
    if (policy->stolen_base < stolen_base ||
        policy->stolen_base >= stolen_base + stolen_bytes ||
        policy->stolen_bytes > stolen_base + stolen_bytes - policy->stolen_base ||
        plan->stolen_phys < stolen_base ||
        plan->stolen_phys >= stolen_base + stolen_bytes ||
        plan->reserved_bytes > stolen_base + stolen_bytes - plan->stolen_phys)
        blocked |= I915_GPU_ENGINE_BLOCKED_RANGE;
    if (gpu_engine_ranges_overlap(plan->stolen_phys, plan->reserved_bytes,
                                  stolen_base, GPU_TEST_PAGE_SIZE) ||
        gpu_engine_ranges_overlap(plan->stolen_phys, plan->reserved_bytes,
                                  usable_end, stolen_base + stolen_bytes - usable_end))
        blocked |= I915_GPU_ENGINE_BLOCKED_EXCLUSION;
    for (i = 0U; i < policy->exclusion_count; i++) {
        const struct i915_gpu_engine_exclusion *range = &policy->exclusions[i];
        uint64_t base = range->aperture ? plan->aperture_offset : plan->stolen_phys;
        if (gpu_engine_ranges_overlap(base, plan->reserved_bytes,
                                      range->base, range->bytes))
            blocked |= I915_GPU_ENGINE_BLOCKED_EXCLUSION;
    }
    if (!gpu_engine_ggtt_saved_valid ||
        plan->aperture_offset != gpu_engine_ggtt_saved.aperture_offset ||
        plan->reserved_bytes != gpu_engine_ggtt_saved.page_count * GPU_TEST_PAGE_SIZE) {
        gpu_log("I915_ENGINE: ERROR: reservation requires matching journal\r\n");
        result = I915_GPU_ENGINE_ERR_STATE;
        goto out;
    }
    result = gpu_engine_journal_compare(&gpu_engine_ggtt_saved);
    if (result != 0)
        goto out;
    if (blocked == 0U) {
        uint32_t external_aliases;
        if (gpu_display_started) {
            gpu_log("I915_ENGINE: ERROR: reservation preflight requires "
                    "display stopped\r\n");
            result = I915_GPU_ENGINE_ERR_STATE;
            goto out;
        }
        result = gpu_engine_scan_references(&canonical, &external_aliases,
                                            NULL, &empty_apertures,
                                            &target_zero_pages);
        if (result != 0)
            goto out;
        result = gpu_engine_journal_compare(&gpu_engine_ggtt_saved);
        if (result != 0)
            goto out;
        if (external_aliases != 0U)
            blocked |= I915_GPU_ENGINE_BLOCKED_REFERENCE;
        if (target_zero_pages != canonical.reserved_bytes / GPU_TEST_PAGE_SIZE)
            blocked |= I915_GPU_ENGINE_BLOCKED_APERTURE;
    }
    if (blocked != 0U) {
        *blockers = blocked;
        gpu_engine_log_hex("reservation blockers", blocked);
        gpu_log("I915_ENGINE: reservation BLOCKED; no claim or mapping\r\n");
        result = I915_GPU_ENGINE_ERR_BUSY;
        goto out;
    }
    {
        struct i915_gpu_engine_region region;
        region.physical = canonical.stolen_phys;
        region.aperture = canonical.aperture_offset;
        region.bytes = canonical.reserved_bytes;
        region.role = I915_GPU_ENGINE_REGION_CANDIDATE;
        result = gpu_engine_region_add(&gpu_engine_regions, &region,
                                       stolen_base, usable_end);
        if (result != 0)
            goto out;
    }
    gpu_engine_staged_plan = canonical;
    gpu_engine_staged_valid = 1;
    *blockers = 0U;
    gpu_log("I915_ENGINE: reservation staged in RAM by caller policy; "
            "hardware claim/mapping/execute DISABLED\r\n");
out:
    i915_gpu_drv_unlock();
    return result;
}

int i915_gpu_engine_diagnose_journal(void)
{
    static struct i915_gpu_engine_ggtt_image mapping;
    struct i915_gpu_engine_region_ledger ledger;
    struct i915_gpu_engine_memory_plan plan;
    uint32_t page, valid = 0U;
    uint32_t blockers = UINT32_MAX;
    struct i915_gpu_engine_reservation_policy policy = {0};
    int result;

    gpu_log("I915_ENGINE: phase 4 read-only GGTT save/verify; "
            "hardware restore DISABLED\r\n");
    result = i915_gpu_engine_ggtt_capture(
        0x02000000U, I915_GPU_ENGINE_FRAME_RESERVATION_BYTES);
    if (result != 0)
        return result;
    result = i915_gpu_drv_init();
    if (result != I915_GPU_ENGINE_ERR_BUSY) {
        gpu_log("I915_ENGINE: ERROR: lifecycle init refusal not confirmed\r\n");
        return result != 0 ? result : I915_GPU_ENGINE_ERR_STATE;
    }
    result = i915_gpu_drv_shutdown();
    if (result != I915_GPU_ENGINE_ERR_BUSY) {
        gpu_log("I915_ENGINE: ERROR: lifecycle shutdown refusal not confirmed\r\n");
        return result != 0 ? result : I915_GPU_ENGINE_ERR_STATE;
    }
    gpu_log("I915_ENGINE: lifecycle guard PASS: retained journal blocks "
            "init/shutdown before hardware changes\r\n");
    result = i915_gpu_engine_ggtt_verify();
    if (result != 0)
        return result;
    result = i915_gpu_engine_regions_snapshot(&ledger);
    if (result != 0)
        return result;
    gpu_engine_log_hex("region generation high", (uint32_t)(ledger.generation >> 32));
    gpu_engine_log_hex("region generation low", (uint32_t)ledger.generation);
    gpu_engine_log_hex("region ledger count", ledger.count);
    if (ledger.count != GPU_BUFFER_COUNT) {
        gpu_log("I915_ENGINE: ERROR: unexpected diagnostic region ledger\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    result = i915_gpu_engine_plan_memory(0x6E000000ULL, 0x02000000U,
                                        I915_GPU_ENGINE_FRAME_RESERVATION_BYTES,
                                        65536U, &plan);
    if (result != 0)
        return result;
    result = i915_gpu_engine_ggtt_prepare(&plan, &mapping);
    if (result != 0)
        return result;
    for (page = 0U; page < mapping.page_count; page++)
        if (mapping.ptes[page] & GPU_TEST_PTE_VALID)
            valid++;
    gpu_engine_log_hex("RAM mapping valid page count", valid);
    gpu_engine_log_hex("RAM mapping invalid page count", mapping.page_count - valid);
    gpu_engine_log_hex("RAM mapping first block PTE low",
                       (uint32_t)mapping.ptes[1]);
    policy.stolen_base = 0x6C800000ULL;
    policy.stolen_bytes = 0x03800000ULL;
    {
        uint64_t usable_end;
        result = i915_gpu_drv_lock();
        if (result != 0) {
            gpu_log("I915_ENGINE: ERROR: reservation observation lock failed\r\n");
            return result;
        }
        result = gpu_engine_journal_ready();
        if (result != 0) {
            i915_gpu_drv_unlock();
            return result;
        }
        result = gpu_engine_stolen_bounds(&policy.stolen_base,
                                          &policy.stolen_bytes, &usable_end);
        i915_gpu_drv_unlock();
        if (result != 0)
            return result;
        gpu_engine_log_hex("DSM base low", (uint32_t)policy.stolen_base);
        gpu_engine_log_hex("DSM base high", (uint32_t)(policy.stolen_base >> 32));
        gpu_engine_log_hex("DSM bytes", (uint32_t)policy.stolen_bytes);
        gpu_engine_log_hex("DSM usable end low", (uint32_t)usable_end);
        gpu_engine_log_hex("DSM usable end high", (uint32_t)(usable_end >> 32));
        gpu_log("I915_ENGINE: DSM first page and hardware-reserved tail "
                "excluded automatically\r\n");
    }
    result = i915_gpu_engine_reservation_stage(&plan, &policy, &blockers);
    if (result != I915_GPU_ENGINE_ERR_BUSY || blockers != 7U) {
        gpu_log("I915_ENGINE: ERROR: reservation denial differs from expected\r\n");
        return result != 0 ? result : I915_GPU_ENGINE_ERR_STATE;
    }
    gpu_log("I915_ENGINE: reservation gate PASS: missing owner/internal "
            "exclusions/GT init correctly denied; no reservation claimed\r\n");
    result = i915_gpu_engine_ggtt_discard();
    if (result != 0)
        return result;
    gpu_log("I915_ENGINE: phase 4 PASS: 2048 raw PTEs (8 MiB) saved/verified; "
            "unchanged journal discarded, no hardware writes\r\n");
    return 0;
}

static int gpu_engine_observe_handoff(void)
{
    static const struct {
        const char *name;
        uint32_t offset;
    } internal_regs[] = {
        { "GUC_WOPCM_SIZE", 0xC050U },
        { "DMA_GUC_WOPCM_OFFSET", 0xC340U },
        { "GUC_DMA_CTRL", 0xC314U },
        { "BCS_HWS_PGA", GPU_ENGINE_BCS_BASE + 0x80U },
        { "BCS_MODE", GPU_ENGINE_BCS_BASE + 0x29CU },
        { "BCS_RESET_CTL", GPU_ENGINE_BCS_BASE + 0xD0U },
        { "GT_RC_CONTROL", 0xA090U }
    };
    uint32_t before, after, scratch[GPU_ENGINE_GUC_SCRATCH_COUNT];
    uint32_t i, ack;
    uint32_t internal[sizeof(internal_regs) / sizeof(internal_regs[0])];

    if (!gpu_engine_forcewake_owned) {
        gpu_log("I915_ENGINE: ERROR: handoff observation requires GT ACK\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    ack = gpu_test_read_reg(&gpu_device, GPU_ENGINE_FORCEWAKE_ACK_GT);
    if (ack == UINT32_MAX) {
        gpu_log("I915_ENGINE: ERROR: handoff GT ACK unavailable\r\n");
        return I915_GPU_ENGINE_ERR_MMIO;
    }
    if ((ack & GPU_ENGINE_FORCEWAKE_BIT) == 0U) {
        gpu_log("I915_ENGINE: ERROR: handoff observation lost GT ACK\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    before = gpu_test_read_reg(&gpu_device, GPU_ENGINE_GUC_STATUS);
    if (before == UINT32_MAX) {
        gpu_log("I915_ENGINE: ERROR: GuC status unavailable\r\n");
        return I915_GPU_ENGINE_ERR_MMIO;
    }
    for (i = 0U; i < GPU_ENGINE_GUC_SCRATCH_COUNT; i++) {
        scratch[i] = gpu_test_read_reg(&gpu_device,
            GPU_ENGINE_GUC_SCRATCH_BASE + i * 4U);
        if (scratch[i] == UINT32_MAX) {
            gpu_engine_log_hex("unavailable GuC scratch index", i);
            gpu_log("I915_ENGINE: ERROR: GuC scratch observation unavailable "
                    "or all-ones; handoff unresolved\r\n");
            return I915_GPU_ENGINE_ERR_MMIO;
        }
    }
    after = gpu_test_read_reg(&gpu_device, GPU_ENGINE_GUC_STATUS);
    if (after == UINT32_MAX) {
        gpu_log("I915_ENGINE: ERROR: final GuC status unavailable\r\n");
        return I915_GPU_ENGINE_ERR_MMIO;
    }
    gpu_log("I915_ENGINE: handoff observation under GT forcewake; "
            "no GuC halt/reset/submission\r\n");
    gpu_engine_log_hex("GUC_STATUS before", before);
    gpu_engine_log_hex("GUC_STATUS after", after);
    gpu_engine_log_hex("GuC MIA in reset bit", after & 1U);
    gpu_engine_log_hex("GuC bootrom status", (after >> 1) & 0x7FU);
    gpu_engine_log_hex("GuC ukernel status", (after >> 8) & 0xFFU);
    gpu_engine_log_hex("GuC MIA status", (after >> 16) & 7U);
    gpu_engine_log_hex("GuC authentication status", (after >> 30) & 3U);
    for (i = 0U; i < GPU_ENGINE_GUC_SCRATCH_COUNT; i++) {
        gpu_engine_log_hex("GuC scratch index", i);
        gpu_engine_log_hex("GuC scratch value", scratch[i]);
    }
    if (before != after)
        gpu_log("I915_ENGINE: WARNING: GuC status changed during observation\r\n");
    if ((after & 1U) == 0U)
        gpu_log("I915_ENGINE: WARNING: GuC MIA not held in reset; "
                "firmware/old submission state must not be reused\r\n");
    else
        gpu_log("I915_ENGINE: GuC MIA reset bit observed; "
                "this alone does NOT establish GT quiescence\r\n");
    for (i = 0U; i < sizeof(internal_regs) / sizeof(internal_regs[0]); i++) {
        internal[i] = gpu_test_read_reg(&gpu_device, internal_regs[i].offset);
        gpu_engine_log_hex("internal register offset", internal_regs[i].offset);
        gpu_engine_log_hex(internal_regs[i].name, internal[i]);
        if (internal[i] == UINT32_MAX) {
            gpu_log("I915_ENGINE: ERROR: internal state observation all-ones; "
                    "exclusion/initialization unresolved\r\n");
            return I915_GPU_ENGINE_ERR_MMIO;
        }
    }
    gpu_engine_log_hex("WOPCM size bytes", internal[0] & 0xFFFFF000U);
    gpu_engine_log_hex("WOPCM size locked bit", internal[0] & 1U);
    gpu_engine_log_hex("WOPCM relative offset bytes", internal[1] & 0xFFFFC000U);
    gpu_engine_log_hex("WOPCM offset valid bit", internal[1] & 1U);
    gpu_engine_log_hex("GuC DMA start bit", internal[2] & 1U);
    gpu_engine_log_hex("BCS disable legacy mode bit", (internal[4] >> 3) & 1U);
    gpu_engine_log_hex("BCS reset request bit", internal[5] & 1U);
    gpu_engine_log_hex("BCS ready to reset bit", (internal[5] >> 1) & 1U);
    gpu_engine_log_hex("BCS catastrophic error bit", (internal[5] >> 2) & 1U);
    gpu_engine_log_hex("GT RC6 enable bit", (internal[6] >> 18) & 1U);
    if (internal[2] & 1U)
        gpu_log("I915_ENGINE: WARNING: GuC DMA start observed; "
                "do not modify mappings\r\n");
    gpu_log("I915_ENGINE: WOPCM offsets are internal, NOT DSM physical "
            "addresses; HWSP is a GGTT reference, NOT ownership proof\r\n");
    gpu_log("I915_ENGINE: handoff execution gate CLOSED: exclusive memory "
            "ownership, GT sanitization and submission mode NOT VERIFIED\r\n");
    return 0;
}

#define GPU_ENGINE_BCS_MI_MODE (GPU_ENGINE_BCS_BASE + 0x9CU)
#define GPU_ENGINE_BCS_MODE (GPU_ENGINE_BCS_BASE + 0x29CU)
#define GPU_ENGINE_STOP_BIT (1U << 8)
#define GPU_ENGINE_IDLE_BIT (1U << 9)
#define GPU_ENGINE_PREFETCH_BIT (1U << 10)

static int gpu_engine_restore_stop(void)
{
    uint32_t mi, mode;

    if (!gpu_engine_stop_owned)
        return 0;
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_MODE,
        (GPU_ENGINE_PREFETCH_BIT << 16) | gpu_engine_stop_original_mode);
    mode = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_MODE);
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_MI_MODE,
        (GPU_ENGINE_STOP_BIT << 16) | gpu_engine_stop_original_mi);
    mi = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_MI_MODE);
    if (mode == UINT32_MAX || mi == UINT32_MAX ||
        (mode & GPU_ENGINE_PREFETCH_BIT) != gpu_engine_stop_original_mode ||
        (mi & GPU_ENGINE_STOP_BIT) != gpu_engine_stop_original_mi) {
        gpu_log("I915_ENGINE: ERROR: BCS stop bits restoration unconfirmed; "
                "record retained, no further engine/display tests\r\n");
        return I915_GPU_ENGINE_ERR_MMIO;
    }
    gpu_engine_stop_owned = 0;
    gpu_log("I915_ENGINE: BCS STOP_RING/prefetch bits restored\r\n");
    return 0;
}

static int gpu_engine_probe_stop(void)
{
    uint32_t mi, mode, guc, dma, ctl, hws, ack, attempts;
    SYSTIM start, now;
    int result = 0, restore_result;

    if (!gpu_engine_forcewake_owned) {
        gpu_log("I915_ENGINE: ERROR: stop probe requires owned GT forcewake\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    ack = gpu_test_read_reg(&gpu_device, GPU_ENGINE_FORCEWAKE_ACK_GT);
    if (ack == UINT32_MAX || !(ack & GPU_ENGINE_FORCEWAKE_BIT)) {
        gpu_log("I915_ENGINE: ERROR: stop probe GT ACK unavailable\r\n");
        return I915_GPU_ENGINE_ERR_MMIO;
    }
    if (gpu_engine_stop_owned) {
        result = gpu_engine_restore_stop();
        if (result == 0)
            gpu_log("I915_ENGINE: prior BCS restoration recovered; retry probe later\r\n");
        return result == 0 ? I915_GPU_ENGINE_ERR_STATE : result;
    }
    mi = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_MI_MODE);
    mode = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_MODE);
    guc = gpu_test_read_reg(&gpu_device, GPU_ENGINE_GUC_STATUS);
    dma = gpu_test_read_reg(&gpu_device, 0xC314U);
    ctl = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x3CU);
    hws = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x80U);
    if (mi == UINT32_MAX || mode == UINT32_MAX || guc == UINT32_MAX ||
        dma == UINT32_MAX || ctl == UINT32_MAX || hws == UINT32_MAX) {
        gpu_log("I915_ENGINE: ERROR: stop probe preconditions unavailable\r\n");
        return I915_GPU_ENGINE_ERR_MMIO;
    }
    if (!(guc & 1U) || (dma & 1U) || ctl != 0U || hws != 0U ||
        (mode & (1U << 3)) ||
        (mi & GPU_ENGINE_STOP_BIT) || (mode & GPU_ENGINE_PREFETCH_BIT)) {
        gpu_log("I915_ENGINE: ERROR: stop probe refuses configured/busy/owned BCS\r\n");
        return I915_GPU_ENGINE_ERR_BUSY;
    }
    if (tk_get_tim(&start) < E_OK) {
        gpu_log("I915_ENGINE: ERROR: stop probe timer unavailable\r\n");
        return I915_GPU_ENGINE_ERR_OS;
    }
    gpu_engine_stop_original_mi = mi & GPU_ENGINE_STOP_BIT;
    gpu_engine_stop_original_mode = mode & GPU_ENGINE_PREFETCH_BIT;
    gpu_engine_stop_owned = 1;
    gpu_log("I915_ENGINE: phase 5 BCS stop/restore probe; no reset/mapping/commands\r\n");
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_MI_MODE,
        (GPU_ENGINE_STOP_BIT << 16) | GPU_ENGINE_STOP_BIT);
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_MODE,
        (GPU_ENGINE_PREFETCH_BIT << 16) | GPU_ENGINE_PREFETCH_BIT);
    mode = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_MODE);
    for (attempts = 0U; attempts <= GPU_ENGINE_FORCEWAKE_TIMEOUT_MS; attempts++) {
        mi = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_MI_MODE);
        if (mi == UINT32_MAX || mode == UINT32_MAX ||
            !(mi & GPU_ENGINE_STOP_BIT) || !(mode & GPU_ENGINE_PREFETCH_BIT)) {
            gpu_log("I915_ENGINE: ERROR: BCS stop request did not latch\r\n");
            result = I915_GPU_ENGINE_ERR_MMIO;
            break;
        }
        if (mi & GPU_ENGINE_IDLE_BIT)
            break;
        if (tk_get_tim(&now) < E_OK) {
            gpu_log("I915_ENGINE: ERROR: stop probe time query failed\r\n");
            result = I915_GPU_ENGINE_ERR_OS;
            break;
        }
        if ((uint32_t)now.lo - (uint32_t)start.lo >=
            GPU_ENGINE_FORCEWAKE_TIMEOUT_MS ||
            attempts == GPU_ENGINE_FORCEWAKE_TIMEOUT_MS) {
            gpu_log("I915_ENGINE: ERROR: BCS IDLE timeout\r\n");
            result = I915_GPU_ENGINE_ERR_TIMEOUT;
            break;
        }
        if (tk_dly_tsk(1) < E_OK) {
            gpu_log("I915_ENGINE: ERROR: stop probe delay failed\r\n");
            result = I915_GPU_ENGINE_ERR_OS;
            break;
        }
    }
    gpu_engine_log_hex("BCS stopped MI_MODE", mi);
    gpu_engine_log_hex("BCS stopped MODE", mode);
    restore_result = gpu_engine_restore_stop();
    if (restore_result != 0)
        return restore_result;
    if (result == 0)
        gpu_log("I915_ENGINE: phase 5 PASS: STOP_RING/prefetch latched, "
                "IDLE confirmed, original bits restored; GT ownership NOT VERIFIED\r\n");
    return result;
}

#define GPU_ENGINE_GFX_FLSH_CNTL 0x101008U
#define GPU_ENGINE_GFX_FLSH_ENABLE 1U

static int gpu_engine_invalidate_ready(void)
{
    uint32_t ack, guc, dma, ctl, hws, mi, mode;

    if (!gpu_engine_forcewake_owned || gpu_engine_stop_owned ||
        gpu_engine_tlb_pending || gpu_display_started) {
        gpu_log("I915_ENGINE: ERROR: invalidate requires owned GT, completed "
                "diagnostics and display not started\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    ack = gpu_test_read_reg(&gpu_device, GPU_ENGINE_FORCEWAKE_ACK_GT);
    guc = gpu_test_read_reg(&gpu_device, GPU_ENGINE_GUC_STATUS);
    dma = gpu_test_read_reg(&gpu_device, 0xC314U);
    ctl = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x3CU);
    hws = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x80U);
    mi = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_MI_MODE);
    mode = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_MODE);
    if (ack == UINT32_MAX || guc == UINT32_MAX || dma == UINT32_MAX ||
        ctl == UINT32_MAX || hws == UINT32_MAX || mi == UINT32_MAX ||
        mode == UINT32_MAX) {
        gpu_log("I915_ENGINE: ERROR: invalidate preconditions unavailable\r\n");
        return I915_GPU_ENGINE_ERR_MMIO;
    }
    if (!(ack & GPU_ENGINE_FORCEWAKE_BIT)) {
        gpu_log("I915_ENGINE: ERROR: invalidate GT ACK not held\r\n");
        return I915_GPU_ENGINE_ERR_MMIO;
    }
    if (!(guc & 1U) || (dma & 1U) || ctl != 0U || hws != 0U ||
        !(mi & GPU_ENGINE_IDLE_BIT) || (mi & GPU_ENGINE_STOP_BIT) ||
        (mode & ((1U << 3) | GPU_ENGINE_PREFETCH_BIT))) {
        gpu_log("I915_ENGINE: ERROR: invalidate refuses configured/busy BCS "
                "or running GuC/DMA\r\n");
        return I915_GPU_ENGINE_ERR_BUSY;
    }
    return 0;
}

static int gpu_engine_probe_ggtt_invalidate(void)
{
    uint32_t before, after;
    int result = gpu_engine_invalidate_ready();

    if (result != 0)
        return result;
    before = gpu_test_read_reg(&gpu_device, GPU_ENGINE_GFX_FLSH_CNTL);
    if (before == UINT32_MAX) {
        gpu_log("I915_ENGINE: ERROR: GGTT invalidate register unavailable\r\n");
        return I915_GPU_ENGINE_ERR_MMIO;
    }
    gpu_log("I915_ENGINE: phase 6 GGTT invalidate register probe; "
            "no PTE/memory/reset/commands\r\n");
    gpu_engine_log_hex("GFX_FLSH_CNTL before", before);
    /* Match Linux gen8_ggtt_invalidate; this is a trigger, not a saved mode.
     * Readback drains the MMIO write, but is not an engine-TLB completion ACK. */
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_GFX_FLSH_CNTL,
                       GPU_ENGINE_GFX_FLSH_ENABLE);
    after = gpu_test_read_reg(&gpu_device, GPU_ENGINE_GFX_FLSH_CNTL);
    gpu_engine_log_hex("GFX_FLSH_CNTL after", after);
    if (after == UINT32_MAX) {
        gpu_log("I915_ENGINE: ERROR: GGTT invalidate posting read unavailable; "
                "request outcome unconfirmed\r\n");
        return I915_GPU_ENGINE_ERR_MMIO;
    }
    gpu_log("I915_ENGINE: phase 6 OBSERVED: GGTT invalidate write/posting read "
            "issued; BCS TLB completion and mapping readiness NOT VERIFIED\r\n");
    return 0;
}

#define GPU_ENGINE_BCS_TLB_INV 0xCEE4U
#define GPU_ENGINE_OA_TLB_INV 0xCEECU
#define GPU_ENGINE_TLB_TIMEOUT_MS 4U

static int gpu_engine_wait_bcs_tlb(void)
{
    SYSTIM start, now;
    uint32_t attempts, ack, value, oa;

    if (!gpu_engine_forcewake_owned || !gpu_engine_tlb_pending) {
        gpu_log("I915_ENGINE: ERROR: TLB wait requires owned GT/pending request\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    ack = gpu_test_read_reg(&gpu_device, GPU_ENGINE_FORCEWAKE_ACK_GT);
    if (ack == UINT32_MAX || !(ack & GPU_ENGINE_FORCEWAKE_BIT)) {
        gpu_log("I915_ENGINE: ERROR: TLB wait GT ACK unavailable\r\n");
        return I915_GPU_ENGINE_ERR_MMIO;
    }
    if (tk_get_tim(&start) < E_OK) {
        gpu_log("I915_ENGINE: ERROR: TLB wait timer unavailable\r\n");
        return I915_GPU_ENGINE_ERR_OS;
    }
    oa = gpu_test_read_reg(&gpu_device, GPU_ENGINE_OA_TLB_INV);
    gpu_engine_log_hex("OA TLB posting read", oa);
    if (oa == UINT32_MAX) {
        gpu_log("I915_ENGINE: ERROR: OA invalidate posting read unavailable\r\n");
        return I915_GPU_ENGINE_ERR_MMIO;
    }
    for (attempts = 0U; attempts <= GPU_ENGINE_TLB_TIMEOUT_MS; attempts++) {
        value = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_TLB_INV);
        if (value == UINT32_MAX) {
            gpu_log("I915_ENGINE: ERROR: BCS TLB completion read unavailable\r\n");
            return I915_GPU_ENGINE_ERR_MMIO;
        }
        if (!(value & 1U)) {
            gpu_engine_log_hex("BCS TLB completion value", value);
            gpu_engine_tlb_pending = 0;
            return 0;
        }
        if (tk_get_tim(&now) < E_OK) {
            gpu_log("I915_ENGINE: ERROR: BCS TLB time query failed\r\n");
            return I915_GPU_ENGINE_ERR_OS;
        }
        if ((uint32_t)now.lo - (uint32_t)start.lo >=
            GPU_ENGINE_TLB_TIMEOUT_MS ||
            attempts == GPU_ENGINE_TLB_TIMEOUT_MS) {
            gpu_engine_log_hex("BCS TLB timeout value", value);
            gpu_log("I915_ENGINE: ERROR: BCS TLB completion timeout; "
                    "pending record retained\r\n");
            return I915_GPU_ENGINE_ERR_TIMEOUT;
        }
        if (tk_dly_tsk(1) < E_OK) {
            gpu_log("I915_ENGINE: ERROR: BCS TLB delay failed\r\n");
            return I915_GPU_ENGINE_ERR_OS;
        }
    }
    return I915_GPU_ENGINE_ERR_TIMEOUT;
}

static int gpu_engine_probe_bcs_tlb(void)
{
    SYSTIM now;
    uint32_t bcs, oa;
    int result = gpu_engine_invalidate_ready();

    if (result != 0)
        return result;
    bcs = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_TLB_INV);
    oa = gpu_test_read_reg(&gpu_device, GPU_ENGINE_OA_TLB_INV);
    gpu_engine_log_hex("BCS TLB before", bcs);
    gpu_engine_log_hex("OA TLB before", oa);
    if (bcs == UINT32_MAX || oa == UINT32_MAX) {
        gpu_log("I915_ENGINE: ERROR: TLB preflight register unavailable\r\n");
        return I915_GPU_ENGINE_ERR_MMIO;
    }
    if ((bcs | oa) & 1U) {
        gpu_log("I915_ENGINE: ERROR: TLB invalidate already requested; refusing\r\n");
        return I915_GPU_ENGINE_ERR_BUSY;
    }
    if (tk_get_tim(&now) < E_OK) {
        gpu_log("I915_ENGINE: ERROR: TLB preflight timer unavailable\r\n");
        return I915_GPU_ENGINE_ERR_OS;
    }
    gpu_log("I915_ENGINE: phase 7 BCS0 TLB completion probe; "
            "no PTE/memory/reset/commands\r\n");
    gpu_engine_tlb_pending = 1;
    /* BCS0 uses an unmasked request. OA write is Wa_2207587034 for ADL-P.
     * Both registers are in the Gen12 GT forcewake range. */
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_TLB_INV, 1U);
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_OA_TLB_INV, 1U);
    result = gpu_engine_wait_bcs_tlb();
    if (result == 0)
        gpu_log("I915_ENGINE: phase 7 PASS: BCS0 invalidate issued/bit cleared, "
                "OA workaround issued; full GT barrier/ownership NOT VERIFIED\r\n");
    else
        gpu_log("I915_ENGINE: ERROR: TLB probe unconfirmed; pending record "
                "retained, no further engine/display tests\r\n");
    return result;
}

int i915_gpu_engine_diagnose_forcewake(void)
{
    struct i915_gpu_engine_snapshot snapshot = {0};
    uint32_t request, ack;
    int result, release_result;

    result = i915_gpu_drv_lock();
    if (result != 0) {
        gpu_log("I915_ENGINE: ERROR: forcewake driver lock failed\r\n");
        return result;
    }
    if (!gpu_device_ready || gpu_device.bar0_virt == NULL ||
        gpu_device.vendor_id != GPU_TEST_VENDOR_INTEL ||
        gpu_device.device_id != GPU_TEST_DEVICE_ADL_N) {
        gpu_log("I915_ENGINE: ERROR: forcewake requires initialized 8086:46D2\r\n");
        i915_gpu_drv_unlock();
        return I915_GPU_ENGINE_ERR_STATE;
    }
    result = i915_gpu_engine_attach_lifecycle();
    if (result != 0) {
        i915_gpu_drv_unlock();
        return result;
    }
    if (gpu_engine_3d_forcewake_pending) {
        gpu_log("I915_ENGINE: ERROR: 3D forcewake recovery required\r\n");
        i915_gpu_drv_unlock();
        return I915_GPU_ENGINE_ERR_BUSY;
    }
    if (gpu_engine_forcewake_owned) {
        gpu_log("I915_ENGINE: retrying prior GT release only\r\n");
        result = gpu_engine_release_gt();
        if (result == 0)
            gpu_log("I915_ENGINE: prior release recovered; "
                    "call again for a new probe\r\n");
        i915_gpu_drv_unlock();
        return result == 0 ? I915_GPU_ENGINE_ERR_STATE : result;
    }
    if (gpu_display_started && !gpu_engine_stop_owned &&
        !gpu_engine_tlb_pending) {
        gpu_log("I915_ENGINE: ERROR: startup probes require display not started\r\n");
        i915_gpu_drv_unlock();
        return I915_GPU_ENGINE_ERR_STATE;
    }
    gpu_log("I915_ENGINE: phase 2 GT forcewake probe (no commands/reset)\r\n");
    request = gpu_test_read_reg(&gpu_device, GPU_ENGINE_FORCEWAKE_GT);
    ack = gpu_test_read_reg(&gpu_device, GPU_ENGINE_FORCEWAKE_ACK_GT);
    gpu_engine_log_hex("GT request before", request);
    gpu_engine_log_hex("GT ACK before", ack);
    if (request == UINT32_MAX || ack == UINT32_MAX) {
        gpu_log("I915_ENGINE: ERROR: GT forcewake MMIO unavailable\r\n");
        i915_gpu_drv_unlock();
        return I915_GPU_ENGINE_ERR_MMIO;
    }
    if ((request | ack) & GPU_ENGINE_FORCEWAKE_BIT) {
        gpu_log("I915_ENGINE: ERROR: GT bit 0 already requested/acknowledged; "
                "refusing to modify another owner\r\n");
        i915_gpu_drv_unlock();
        return I915_GPU_ENGINE_ERR_BUSY;
    }
    /* Masked writes touch only our bit, preserving other wake requesters. */
    gpu_engine_forcewake_owned = 1;
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_FORCEWAKE_GT,
                       GPU_ENGINE_FORCEWAKE_MASK | GPU_ENGINE_FORCEWAKE_BIT);
    request = gpu_test_read_reg(&gpu_device, GPU_ENGINE_FORCEWAKE_GT);
    gpu_engine_log_hex("GT request after acquire", request);
    if (request == UINT32_MAX || !(request & GPU_ENGINE_FORCEWAKE_BIT)) {
        gpu_log("I915_ENGINE: ERROR: GT request write did not latch\r\n");
        result = I915_GPU_ENGINE_ERR_MMIO;
    } else {
        result = gpu_engine_wait_gt_ack(GPU_ENGINE_FORCEWAKE_BIT);
    }
    if (result == 0) {
        gpu_log("I915_ENGINE: GT forcewake ACK bit 0 confirmed\r\n");
        if (gpu_engine_stop_owned) {
            result = gpu_engine_probe_stop();
        } else if (gpu_engine_tlb_pending) {
            gpu_log("I915_ENGINE: checking prior BCS TLB request only\r\n");
            result = gpu_engine_wait_bcs_tlb();
            if (result == 0) {
                gpu_log("I915_ENGINE: prior TLB request recovered; retry probe later\r\n");
                result = I915_GPU_ENGINE_ERR_STATE;
            }
        } else {
            result = i915_gpu_engine_snapshot(&snapshot);
            if (result == 0 || result == I915_GPU_ENGINE_ERR_MMIO)
                gpu_engine_log_snapshot(&snapshot);
            if (result == 0)
                result = gpu_engine_observe_handoff();
            if (result == 0)
                result = gpu_engine_probe_stop();
            if (result == 0)
                result = gpu_engine_probe_ggtt_invalidate();
            if (result == 0)
                result = gpu_engine_probe_bcs_tlb();
        }
    }
    release_result = gpu_engine_release_gt();
    i915_gpu_drv_unlock();
    if (release_result != 0)
        return release_result;
    if (result == 0)
        gpu_log("I915_ENGINE: phase 2 PASS: GT ACK acquired/released; "
                "BCS stop/GGTT/TLB probes complete, GPU copy NOT IMPLEMENTED\r\n");
    return result;
}

#define GPU_ENGINE_STARTUP_RESET_CTL 0x220D0U
#define GPU_ENGINE_STARTUP_GDRST 0x941CU
#define GPU_ENGINE_STARTUP_BLT_RESET 4U
#define GPU_ENGINE_STARTUP_RESET_TIMEOUT_MS 10U

static int gpu_engine_reset_wait(uint32_t offset, uint32_t mask, uint32_t expected)
{
    SYSTIM start, now;
    uint32_t attempt;

    if (tk_get_tim(&start) < E_OK) {
        gpu_log("I915_ENGINE: ERROR: startup reset timer unavailable\r\n");
        return I915_GPU_ENGINE_ERR_OS;
    }
    for (attempt = 0U; attempt <= GPU_ENGINE_STARTUP_RESET_TIMEOUT_MS; attempt++) {
        uint32_t value = gpu_test_read_reg(&gpu_device, offset);
        if (value == UINT32_MAX) {
            gpu_log("I915_ENGINE: ERROR: startup reset read unavailable\r\n");
            return I915_GPU_ENGINE_ERR_MMIO;
        }
        if ((value & mask) == expected)
            return 0;
        if (tk_get_tim(&now) < E_OK) {
            gpu_log("I915_ENGINE: ERROR: startup reset timer failed\r\n");
            return I915_GPU_ENGINE_ERR_OS;
        }
        if ((uint32_t)(now.lo - start.lo) >= GPU_ENGINE_STARTUP_RESET_TIMEOUT_MS ||
            attempt == GPU_ENGINE_STARTUP_RESET_TIMEOUT_MS)
            break;
        if (tk_dly_tsk(1) < E_OK) {
            gpu_log("I915_ENGINE: ERROR: startup reset delay failed\r\n");
            return I915_GPU_ENGINE_ERR_OS;
        }
    }
    gpu_log("I915_ENGINE: ERROR: startup reset ACK timed out\r\n");
    return I915_GPU_ENGINE_ERR_TIMEOUT;
}

/* First destructive step only: not full GT sanitization or a memory claim. */
int i915_gpu_engine_startup_reset_bcs(void)
{
    uint32_t request, ack, reset_ctl, gdrst, pass;
    int result, release_result;

    result = i915_gpu_drv_lock();
    if (result != 0) {
        gpu_log("I915_ENGINE: ERROR: startup reset lock failed\r\n");
        return result;
    }
    result = gpu_engine_journal_ready();
    if (result != 0)
        goto out;
    if (gpu_display_started || gpu_engine_ggtt_saved_valid || gpu_engine_staged_valid) {
        gpu_log("I915_ENGINE: ERROR: startup reset requires display stopped "
                "and no journal/reservation\r\n");
        result = I915_GPU_ENGINE_ERR_STATE;
        goto out;
    }
    request = gpu_test_read_reg(&gpu_device, GPU_ENGINE_FORCEWAKE_GT);
    ack = gpu_test_read_reg(&gpu_device, GPU_ENGINE_FORCEWAKE_ACK_GT);
    if (request == UINT32_MAX || ack == UINT32_MAX) {
        gpu_log("I915_ENGINE: ERROR: startup reset forcewake unavailable\r\n");
        result = I915_GPU_ENGINE_ERR_MMIO;
        goto out;
    }
    if ((request | ack) & GPU_ENGINE_FORCEWAKE_BIT) {
        gpu_log("I915_ENGINE: ERROR: startup reset refuses existing wake owner\r\n");
        result = I915_GPU_ENGINE_ERR_BUSY;
        goto out;
    }
    gpu_engine_forcewake_owned = 1;
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_FORCEWAKE_GT, 0x10001U);
    result = gpu_engine_wait_gt_ack(GPU_ENGINE_FORCEWAKE_BIT);
    if (result != 0)
        goto release;
    result = gpu_engine_invalidate_ready();
    if (result != 0)
        goto release;
    reset_ctl = gpu_test_read_reg(&gpu_device, GPU_ENGINE_STARTUP_RESET_CTL);
    gdrst = gpu_test_read_reg(&gpu_device, GPU_ENGINE_STARTUP_GDRST);
    if (reset_ctl == UINT32_MAX || gdrst == UINT32_MAX) {
        gpu_log("I915_ENGINE: ERROR: startup reset registers unavailable\r\n");
        result = I915_GPU_ENGINE_ERR_MMIO;
        goto release;
    }
    if (reset_ctl != 0U || gdrst != 0U) {
        gpu_log("I915_ENGINE: ERROR: startup reset refuses pending/catastrophic reset\r\n");
        result = I915_GPU_ENGINE_ERR_BUSY;
        goto release;
    }
    gpu_log("I915_ENGINE: OPT-IN BCS0 startup reset begin; "
            "no full GT reset/GGTT retirement/commands\r\n");
    /* Retain the latch before the first reset write, even if ACK later fails.
     * No automatic retry/rollback after a destructive failure. */
    gpu_engine_reset_recovery = 1;
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_STARTUP_RESET_CTL, 0x10001U);
    result = gpu_engine_reset_wait(GPU_ENGINE_STARTUP_RESET_CTL, 7U, 3U);
    if (result != 0)
        goto release;
    /* Linux Gen12 repeats the domain reset and waits for state to settle. */
    for (pass = 0U; pass < 2U; pass++) {
        gpu_test_write_reg(&gpu_device, GPU_ENGINE_STARTUP_GDRST,
                           GPU_ENGINE_STARTUP_BLT_RESET);
        result = gpu_engine_reset_wait(GPU_ENGINE_STARTUP_GDRST,
                                       UINT32_MAX, 0U);
        if (result != 0)
            goto release;
    }
    if (tk_dly_tsk(1) < E_OK) {
        gpu_log("I915_ENGINE: ERROR: startup reset settling delay failed\r\n");
        result = I915_GPU_ENGINE_ERR_OS;
        goto release;
    }
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_STARTUP_RESET_CTL, 0x10000U);
    result = gpu_engine_reset_wait(GPU_ENGINE_STARTUP_RESET_CTL, 7U, 0U);
    if (result == 0)
        result = gpu_engine_invalidate_ready();
release:
    release_result = gpu_engine_release_gt();
    if (release_result != 0)
        result = release_result;
    if (result == 0) {
        gpu_engine_reset_recovery = 0;
        gpu_log("I915_ENGINE: BCS0 startup reset PASS; GT initialization/"
                "memory ownership NOT VERIFIED, execution DISABLED\r\n");
    } else if (gpu_engine_reset_recovery) {
        gpu_log("I915_ENGINE: ERROR: startup reset incomplete; recovery latch "
                "retained, abort tests and restore GPU from ServiceVM\r\n");
    }
out:
    i915_gpu_drv_unlock();
    return result;
}
