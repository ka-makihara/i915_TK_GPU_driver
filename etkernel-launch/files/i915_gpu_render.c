/*
 * i915_gpu_render.c - BCS0 transfer execution used by the display library.
 * Include after i915_gpu_engine.c and before i915_gpu_lib.c in the existing
 * single-translation-unit build. Diagnostic callers are not required.
 */

int i915_gpu_render_recovery_required;

static inline uint64_t gpu_direct_rdtsc(void)
{
    uint32_t lo, hi;
    __asm__ __volatile__("rdtsc" : "=a"(lo), "=d"(hi));
    return ((uint64_t)hi << 32) | (uint64_t)lo;
}

static uint64_t gpu_direct_calibrate_tsc(void)
{
    SYSTIM t0, t1;
    uint64_t c0, c1, ms;
    if (tk_get_tim(&t0) < E_OK) return 2000000000ULL;
    c0 = gpu_direct_rdtsc();
    if (tk_dly_tsk(100) < E_OK) return 2000000000ULL;
    c1 = gpu_direct_rdtsc();
    if (tk_get_tim(&t1) < E_OK) return 2000000000ULL;
    ms = (uint32_t)t1.lo - (uint32_t)t0.lo;
    if (ms == 0ULL) return 2000000000ULL;
    return (c1 - c0) * 1000ULL / ms;
}

static void gpu_test_log_csb_snapshot(
    const char *point, volatile uint32_t *completion)
{
    uint64_t entries[I915_GPU_ENGINE_CSB_ENTRIES];
    volatile uint8_t *hwsp = (volatile uint8_t *)completion;
    uint32_t context_status_ptr, write_ptr, i;

    context_status_ptr = gpu_test_read_reg(&gpu_device,
        GPU_ENGINE_BCS_BASE + 0x3A0U);
    __asm__ volatile("lfence" ::: "memory");
    for (i = I915_GPU_ENGINE_CSB_STATUS_OFFSET;
         i < I915_GPU_ENGINE_CSB_STATUS_OFFSET +
             I915_GPU_ENGINE_CSB_BYTES; i += 64U)
        __asm__ volatile("clflush (%0)" : :
            "r"(hwsp + i) : "memory");
    __asm__ volatile("mfence" ::: "memory");
    for (i = 0U; i < I915_GPU_ENGINE_CSB_ENTRIES; i++)
        entries[i] = *(volatile uint64_t *)(hwsp +
            I915_GPU_ENGINE_CSB_STATUS_OFFSET + i * sizeof(uint64_t));
    write_ptr = *(volatile uint32_t *)(hwsp +
        I915_GPU_ENGINE_CSB_WRITE_OFFSET);

    cst_puts("I915_ENGINE: read-only CSB state ");
    cst_puts(point);
    cst_puts("; raw/non-atomic: CTX_STATUS_PTR=");
    cst_puthex(context_status_ptr, 8);
    cst_puts(" HWSP_WRITE_PTR=");
    cst_puthex(write_ptr, 8);
    cst_puts("\r\n");
    for (i = 0U; i < I915_GPU_ENGINE_CSB_ENTRIES; i++) {
        cst_puts("I915_ENGINE: CSB[");
        cst_putu64(i);
        cst_puts("] HI=");
        cst_puthex((uint32_t)(entries[i] >> 32), 8);
        cst_puts(" LO=");
        cst_puthex((uint32_t)entries[i], 8);
        cst_puts("\r\n");
    }
}

struct gpu_test_bcs_round_sample {
    uint32_t round;
    uint32_t expected;
    uint32_t observed;
    uint32_t context_status_ptr;
    uint32_t write_ptr;
    uint32_t el_status;
    uint32_t ring_head;
    uint32_t ring_tail;
    uint32_t context_head;
    uint32_t context_tail;
};

static struct gpu_test_bcs_round_sample gpu_test_bcs_round_samples[10];
static uint32_t gpu_test_bcs_round_sample_count;

static void gpu_test_capture_bcs_round_sample(
    uint32_t round, volatile uint32_t *completion,
    volatile uint32_t *reg_state)
{
    struct gpu_test_bcs_round_sample *sample =
        &gpu_test_bcs_round_samples[gpu_test_bcs_round_sample_count];
    volatile uint8_t *hwsp = (volatile uint8_t *)completion;

    sample->round = round + 1U;
    sample->expected = round + 2U;
    sample->observed = *completion;
    sample->context_status_ptr = gpu_test_read_reg(&gpu_device,
        GPU_ENGINE_BCS_BASE + 0x3A0U);
    sample->write_ptr = *(volatile uint32_t *)(hwsp +
        I915_GPU_ENGINE_CSB_WRITE_OFFSET);
    sample->el_status = gpu_test_read_reg(&gpu_device,
        GPU_ENGINE_BCS_BASE + 0x234U);
    sample->ring_head = gpu_test_read_reg(&gpu_device,
        GPU_ENGINE_BCS_BASE + 0x034U);
    sample->ring_tail = gpu_test_read_reg(&gpu_device,
        GPU_ENGINE_BCS_BASE + 0x030U);
    sample->context_head = reg_state[5];
    sample->context_tail = reg_state[7];
    gpu_test_bcs_round_sample_count++;
}

static void gpu_test_log_bcs_round_history(void)
{
    uint32_t i;

    if (gpu_test_bcs_round_sample_count == 0U)
        return;
    cst_puts("I915_ENGINE: BCS completed-round history (raw/non-atomic)\r\n");
    for (i = 0U; i < gpu_test_bcs_round_sample_count; i++) {
        const struct gpu_test_bcs_round_sample *sample =
            &gpu_test_bcs_round_samples[i];

        cst_puts("I915_ENGINE: BCS round=");
        cst_putu64(sample->round);
        cst_puts(" expected=");
        cst_putu64(sample->expected);
        cst_puts(" observed=");
        cst_putu64(sample->observed);
        cst_puts(" CTX_STATUS_PTR=");
        cst_puthex(sample->context_status_ptr, 8);
        cst_puts(" HWSP_WRITE_PTR=");
        cst_puthex(sample->write_ptr, 8);
        cst_puts(" EL_STATUS=");
        cst_puthex(sample->el_status, 8);
        cst_puts(" HEAD=");
        cst_puthex(sample->ring_head, 8);
        cst_puts(" TAIL=");
        cst_puthex(sample->ring_tail, 8);
        cst_puts(" CTX_HEAD=");
        cst_puthex(sample->context_head, 8);
        cst_puts(" CTX_TAIL=");
        cst_puthex(sample->context_tail, 8);
        cst_puts("\r\n");
    }
}

static int gpu_test_execute_dma_copy(
    const struct i915_gpu_scanout_access *access, int readback,
    const uint32_t *source_pixels, uint32_t source_bytes,
    uint32_t source_stride, int benchmark,
    uint32_t width, uint32_t height, uint32_t target_x,
    uint32_t target_y, int color_fill, uint32_t fill_color)
{
    static struct i915_gpu_engine_memory_plan dma_plan;
    static struct i915_gpu_engine_ppgtt_request dma_req;
    static struct i915_gpu_engine_ppgtt_image dma_img;
    static struct i915_gpu_engine_blt_batch_image dma_batch;
    static struct i915_gpu_engine_lrc_state_image dma_lrc;
    static uint64_t saved_ptes[2048];
    volatile uint8_t *dma_base;
    volatile uint32_t *reg_state;
    volatile uint32_t *ring;
    volatile uint32_t *batch;
    volatile uint32_t *src;
    volatile uint32_t *dst;
    volatile uint32_t *completion;
    volatile uint32_t *last_pixel;
    uint32_t i, loop, block, page, mapping, spin;
    uint32_t table_offset, extra_table_offset = 0U, scanout_bytes = 0U;
    uint32_t start_pte_idx, ctx_aperture, desc_lo, desc_hi;
    uint32_t mismatch_count = 0U;
    uint64_t start_tsc, end_tsc, elapsed_tsc, tsc_hz = 0ULL;
    uint64_t total_cycles = 0ULL, min_cycles = UINT64_MAX, max_cycles = 0ULL;
    uint64_t avg_cycles, avg_us, throughput_MBs;
    int result, completed = 0, submitted = 0;
    uint32_t row_bytes, pixel_count;

    if (i915_gpu_render_recovery_required || gpu_engine_3d_forcewake_pending) {
        cst_puts("I915_ENGINE: ERROR: DMA recovery required; refusing submission\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    if (gpu_engine_ggtt_saved_valid || gpu_engine_staged_valid) {
        cst_puts("I915_ENGINE: ERROR: DMA conflicts with retained GGTT "
                 "journal/reservation\r\n");
        return I915_GPU_ENGINE_ERR_BUSY;
    }
    result = gpu_engine_journal_ready();
    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: DMA engine lifecycle is not ready\r\n");
        return result;
    }
    if (width == 0U || width > I915_GPU_WIDTH || height == 0U ||
        height > I915_GPU_HEIGHT ||
        (uint64_t)width * height * 4U > I915_GPU_ENGINE_FRAME_BYTES ||
        (source_pixels == NULL && !color_fill &&
         (width != 1024U || height != 768U || target_y != 0U)) ||
        (source_pixels != NULL && benchmark) ||
        (color_fill && (source_pixels != NULL || benchmark || readback)) ||
        (source_stride & 3U) != 0U ||
        (source_pixels != NULL && ((uintptr_t)source_pixels & 3U) != 0U)) {
        cst_puts("I915_ENGINE: ERROR: invalid DMA transfer geometry/alignment\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    row_bytes = width * 4U;
    pixel_count = width * height;
    if (benchmark)
        gpu_test_bcs_round_sample_count = 0U;
    if ((source_pixels == NULL) != (source_bytes == 0U) ||
        (source_pixels != NULL &&
         (access == NULL || readback || source_stride < row_bytes ||
          source_bytes < (uint64_t)(height - 1U) * source_stride + row_bytes)) ||
        (benchmark == 0 && access == NULL)) {
        cst_puts("I915_ENGINE: ERROR: invalid GPU upload source/operation\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }

    cst_puts("I915_ENGINE: BCS0 DMA transfer width=");
    cst_putu64(width);
    cst_puts(" height=");
    cst_putu64(height);
    cst_puts(" target-y=");
    cst_putu64(target_y);
    cst_puts("\r\n");
    cst_puts(access == NULL ? "I915_ENGINE: direction RAM -> RAM\r\n" :
        readback ? "I915_ENGINE: direction Framebuffer -> RAM\r\n" :
                   "I915_ENGINE: direction RAM -> Framebuffer\r\n");
    if (access != NULL) {
        if (access != gpu_scanout_access_owner ||
            access->generation != gpu_device_generation ||
            access->surface >= GPU_BUFFER_COUNT ||
            access->surface == gpu_front_buffer ||
            target_x > access->width || width > access->width - target_x ||
            target_y > access->height ||
            height > access->height - target_y ||
            access->pitch_bytes < row_bytes || access->pitch_bytes > 32767U ||
            access->mapped_bytes < (target_x + width) * 4U ||
            target_y + height - 1U >
                (access->mapped_bytes - (target_x + width) * 4U) /
                    access->pitch_bytes) {
            cst_puts("I915_ENGINE: ERROR: invalid locked scanout DMA target\r\n");
            return I915_GPU_ENGINE_ERR_PARAM;
        }
        scanout_bytes = (target_y + height - 1U) * access->pitch_bytes +
            (target_x + width) * 4U;
        if (scanout_bytes > 0x800000U) {
            cst_puts("I915_ENGINE: ERROR: scanout exceeds DMA virtual window\r\n");
            return I915_GPU_ENGINE_ERR_PARAM;
        }
    }

    /* Step 0: Acquire GT Forcewake to ensure GT and BCS0 clocks are running */
    cst_puts("I915_ENGINE: acquiring GT forcewake...\r\n");
    gpu_engine_forcewake_owned = 1;
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_FORCEWAKE_GT, 0x00010001U);
    result = gpu_engine_wait_gt_ack(GPU_ENGINE_FORCEWAKE_BIT);
    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: failed to acquire GT forcewake ACK\r\n");
        gpu_engine_forcewake_owned = 0;
        return result;
    }
    cst_puts("I915_ENGINE: GT forcewake acquired (ACK confirmed)\r\n");

    /* Step 1: Ensure DMA carve-out memory plan and PPGTT tables are built */
    result = i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &dma_plan);
    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: failed to plan DMA carve-out memory\r\n");
        (void)gpu_engine_release_gt();
        return result;
    }
    table_offset = dma_plan.reserved_bytes -
        I915_GPU_ENGINE_PPGTT_TABLES * 4096U;
    extra_table_offset = table_offset - (access != NULL ? 4U * 4096U : 0U);
    if (extra_table_offset < dma_plan.blocks[5].offset +
            dma_plan.blocks[5].bytes + 4096U) {
        cst_puts("I915_ENGINE: ERROR: DMA page tables overlap destination/guard\r\n");
        (void)gpu_engine_release_gt();
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    memset(&dma_req, 0, sizeof(dma_req));
    dma_req.generation = 1ULL;
    dma_req.virtual_base = 0x02000000ULL;
    dma_req.pat_index = 3U;
    dma_req.mapping_count = 1U + (dma_plan.blocks[4].bytes + dma_plan.blocks[5].bytes) / 4096U;
    for (i = 0U; i < I915_GPU_ENGINE_PPGTT_TABLES; i++) {
        dma_req.table_physical[i] = I915_GPU_ENGINE_ACRN_DMA_BASE +
            table_offset + (uint64_t)i * 4096ULL;
    }
    mapping = 0U;
    for (block = 3U; block < I915_GPU_ENGINE_MEMORY_BLOCKS; block++) {
        for (page = 0U; page < dma_plan.blocks[block].bytes / 4096U; page++) {
            uint64_t offset = (uint64_t)dma_plan.blocks[block].offset + (uint64_t)page * 4096ULL;
            dma_req.mappings[mapping].virtual_address = dma_plan.aperture_offset + offset;
            dma_req.mappings[mapping].physical_address = dma_plan.stolen_phys + offset;
            mapping++;
        }
    }
    result = i915_gpu_engine_build_ppgtt(GPU_TEST_VENDOR_INTEL, GPU_TEST_DEVICE_ADL_N,
                                         &dma_req, &dma_img);
    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: failed to build PPGTT for DMA transfer\r\n");
        (void)gpu_engine_release_gt();
        return result;
    }
    result = i915_gpu_engine_build_blt_batch(GPU_TEST_VENDOR_INTEL, GPU_TEST_DEVICE_ADL_N,
                                            1ULL, &dma_plan, &dma_req, &dma_img, &dma_batch);
    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: failed to build BLT batch for DMA transfer\r\n");
        (void)gpu_engine_release_gt();
        return result;
    }
    result = i915_gpu_engine_build_lrc_state(GPU_TEST_VENDOR_INTEL, GPU_TEST_DEVICE_ADL_N,
                                            1ULL, &dma_plan, &dma_req, &dma_img, &dma_lrc);
    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: failed to build LRC state for DMA transfer\r\n");
        (void)gpu_engine_release_gt();
        return result;
    }
    dma_batch.dwords[1] = (dma_batch.dwords[1] & 0xFFFF0000U) | row_bytes;
    dma_batch.dwords[3] = (height << 16) | width;
    dma_batch.dwords[7] = row_bytes;
    dma_base = (volatile uint8_t *)(uintptr_t)I915_GPU_ENGINE_ACRN_DMA_BASE;
    if (access != NULL) {
        volatile uint64_t *scanout_pt =
            (volatile uint64_t *)(dma_base + extra_table_offset);
        uint32_t pages = (scanout_bytes + 4095U) / 4096U;
        memset((void *)scanout_pt, 0, 4U * 4096U);
        /* A separate 8 MiB VA window avoids aliasing the DMA data buffers.
         * Resolve scanout through its current GGTT, never through CPU VA. */
        for (page = 0U; page < pages; page++) {
            uint32_t pte_off = GPU_TEST_GGTT_PTE_OFFSET +
                (gpu_surface_offsets[access->surface] / 4096U + page) * 8U;
            uint32_t lo = gpu_test_read_reg(&gpu_device, pte_off);
            uint32_t hi = gpu_test_read_reg(&gpu_device, pte_off + 4U);
            uint64_t physical = (((uint64_t)hi << 32) | lo) &
                0x0000007FFFFFF000ULL;
            if (lo == UINT32_MAX || hi == UINT32_MAX || !(lo & 1U) ||
                physical != gpu_surface_phys[access->surface] +
                    (uint64_t)page * 4096ULL) {
                cst_puts("I915_ENGINE: ERROR: scanout GGTT physical mapping changed\r\n");
                (void)gpu_engine_release_gt();
                return I915_GPU_ENGINE_ERR_STATE;
            }
            scanout_pt[page] = physical | 0x1BULL;
        }
        for (page = 0U; page < 4U; page++) {
            dma_img.tables[2][20U + page] =
                (I915_GPU_ENGINE_ACRN_DMA_BASE + extra_table_offset +
                 (uint64_t)page * 4096ULL) | 0x1BULL;
        }
        if (readback) {
            dma_batch.dwords[7] = access->pitch_bytes;
            dma_batch.dwords[8] = 0x02800000U;
            dma_batch.dwords[9] = 0U;
        } else {
            dma_batch.dwords[1] = (dma_batch.dwords[1] & 0xFFFF0000U) |
                access->pitch_bytes;
            dma_batch.dwords[2] = (target_y << 16) | target_x;
            dma_batch.dwords[3] = ((target_y + height) << 16) |
                (target_x + width);
            dma_batch.dwords[4] = 0x02800000U;
            dma_batch.dwords[5] = 0U;
            dma_batch.dwords[6] = 0U;
            dma_batch.dwords[7] = row_bytes;
        }
        cst_puts("I915_ENGINE: scanout surface=");
        cst_putu64(access->surface);
        cst_puts(" pitch=");
        cst_putu64(access->pitch_bytes);
        cst_puts(" bytes; PPGTT scanout VA=0x02800000\r\n");
    }
    memcpy((void *)(dma_base + table_offset), dma_img.tables,
           sizeof(dma_img.tables));
    if (memcmp((const void *)(dma_base + table_offset), dma_img.tables,
               sizeof(dma_img.tables)) != 0) {
        cst_puts("I915_ENGINE: ERROR: DMA page table upload verification failed\r\n");
        (void)gpu_engine_release_gt();
        return I915_GPU_ENGINE_ERR_STATE;
    }
    cst_puts("I915_ENGINE: PPGTT tables uploaded to DMA carve-out; PML4=0x");
    cst_puthex((uint32_t)dma_req.table_physical[0], 8);
    cst_puts("\r\n");

    /* Step 2: Backup and program GGTT PTEs for 8 MiB DMA carve-out at aperture 0x02000000 */
    start_pte_idx = 0x02000000U / 4096U;
    cst_puts("I915_ENGINE: mapping 8 MiB DMA carve-out into GGTT aperture (0x02000000)...\r\n");
    for (i = 0U; i < 2048U; i++) {
        uint32_t pte_off = GPU_TEST_GGTT_PTE_OFFSET + (start_pte_idx + i) * 8U;
        uint32_t lo = gpu_test_read_reg(&gpu_device, pte_off);
        uint32_t hi = gpu_test_read_reg(&gpu_device, pte_off + 4U);
        saved_ptes[i] = ((uint64_t)hi << 32) | lo;
    }
    for (i = 0U; i < 2048U; i++) {
        uint32_t pte_off = GPU_TEST_GGTT_PTE_OFFSET + (start_pte_idx + i) * 8U;
        uint64_t phys = I915_GPU_ENGINE_ACRN_DMA_BASE + (uint64_t)i * 4096ULL;
        uint64_t val = (phys & ~0xFFFULL) | 1ULL; /* VALID */
        gpu_test_write_reg(&gpu_device, pte_off, (uint32_t)(val & 0xFFFFFFFFU));
        gpu_test_write_reg(&gpu_device, pte_off + 4U, (uint32_t)(val >> 32));
    }
    /* Invalidate GGTT cache and BCS0 TLB */
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_GFX_FLSH_CNTL, GPU_ENGINE_GFX_FLSH_ENABLE);
    (void)gpu_test_read_reg(&gpu_device, GPU_ENGINE_GFX_FLSH_CNTL);
    gpu_engine_tlb_pending = 1;
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_TLB_INV, 1U);
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_OA_TLB_INV, 1U);
    result = gpu_engine_wait_bcs_tlb();
    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: BCS TLB invalidate wait failed; no submission\r\n");
        goto restore_dma_ggtt;
    }

    /* Step 3: Populate DMA carve-out memory (LRC, Ring, Batch, Source, Destination) */
    dma_base = (volatile uint8_t *)(uintptr_t)I915_GPU_ENGINE_ACRN_DMA_BASE;

    /* Status Page (Block 0, 4 KiB): zeroed */
    memset((void *)(dma_base + dma_plan.blocks[0].offset), 0, dma_plan.blocks[0].bytes);
    completion = (volatile uint32_t *)(dma_base + dma_plan.blocks[0].offset);

    /* Context Block (Block 1, 64 KiB):
     * Page 0 (0x0000..0x0FFF): PPHWSP (zeroed)
     * Page 1 (0x1000..0x1FFF): reg_state
     * Page 2 (0x2000..0x2FFF): indirect WA */
    memset((void *)(dma_base + dma_plan.blocks[1].offset), 0, dma_plan.blocks[1].bytes);
    reg_state = (volatile uint32_t *)(dma_base + dma_plan.blocks[1].offset + 4096U);
    for (i = 0U; i < I915_GPU_ENGINE_LRC_STATE_DWORDS; i++) {
        reg_state[i] = dma_lrc.dwords[i];
    }
    /* Explicitly configure context ring and PML4 slots */
    reg_state[3] = 0x00090009U; /* RING_CONTEXT_CONTROL */
    reg_state[5] = 0U;          /* RING_HEAD */
    reg_state[7] = 0x40U;       /* BLT (10) + flush/store (4) + NOOP (2) */
    reg_state[9] = dma_plan.aperture_offset + dma_plan.blocks[2].offset; /* RING_START */
    reg_state[11] = (dma_plan.blocks[2].bytes - 4096U) | 1U; /* RING_CTL */
    reg_state[49] = (uint32_t)(dma_req.table_physical[0] >> 32); /* PDP0_UDW */
    reg_state[51] = (uint32_t)dma_req.table_physical[0];         /* PDP0_LDW */
    /* Indirect WA Page: MI_BATCH_BUFFER_END */
    *(volatile uint32_t *)(dma_base + dma_plan.blocks[1].offset + 8192U) = 0x0A000000U;

    /* Ring Buffer (Block 2, 16 KiB): XY_SRC_COPY_BLT directly in ring */
    memset((void *)(dma_base + dma_plan.blocks[2].offset), 0, dma_plan.blocks[2].bytes);
    ring = (volatile uint32_t *)(dma_base + dma_plan.blocks[2].offset);
    /* MI_BATCH_BUFFER_END belongs in a batch, not in the primary ring. */
    for (i = 0U; i < dma_batch.dword_count - 1U; i++) {
        ring[i] = dma_batch.dwords[i];
    }
    if (color_fill) {
        ring[0] = (2U << 29) | (0x50U << 22) | 5U;
        ring[1] = (3U << 24) | (0xF0U << 16) | access->pitch_bytes;
        ring[2] = (target_y << 16) | target_x;
        ring[3] = ((target_y + height) << 16) | (target_x + width);
        ring[4] = 0x02800000U;
        ring[5] = 0U;
        ring[6] = fill_color;
        ring[7] = (0x26U << 23) | (1U << 14) | 2U;
        ring[8] = (dma_plan.aperture_offset + dma_plan.blocks[0].offset) | 4U;
        ring[9] = 0U;
        ring[10] = 1U;
        ring[11] = 0U;
        ring[12] = 0U;
        ring[13] = 0U;
        ring[14] = 0U;
        ring[15] = 0U;
    } else {
        ring[10] = (0x26U << 23) | (1U << 14) | 2U;
        ring[11] = (dma_plan.aperture_offset + dma_plan.blocks[0].offset) | 4U;
        ring[12] = 0U;
        ring[13] = 1U;
        ring[14] = 0U;
        ring[15] = 0U;
    }

    /* Batch Buffer (Block 3, 4 KiB): also keep copy for reference */
    batch = (volatile uint32_t *)(dma_base + dma_plan.blocks[3].offset);
    for (i = 0U; i < dma_batch.dword_count; i++) {
        batch[i] = dma_batch.dwords[i];
    }

    /* The fixed 3 MiB staging buffer holds one packed row band. */
    src = (volatile uint32_t *)(dma_base + dma_plan.blocks[4].offset);
    if (color_fill) {
        for (i = 0U; i < pixel_count; i++)
            src[i] = fill_color;
    } else if (source_pixels != NULL) {
        uint32_t row;
        for (row = 0U; row < height; row++) {
            memcpy((void *)(src + row * width),
                (const uint8_t *)source_pixels + row * source_stride,
                row_bytes);
        }
    } else {
        for (i = 0U; i < pixel_count; i++) {
            src[i] = 0x5A000000U | i;
        }
    }

    /* RAM destination remains available for the fixed-size benchmarks. */
    dst = (volatile uint32_t *)(dma_base + dma_plan.blocks[5].offset);
    for (i = 0U; i < pixel_count; i++) {
        dst[i] = 0U;
    }
    last_pixel = access != NULL && !readback ?
        (volatile uint32_t *)((volatile uint8_t *)access->base +
        (target_y + height - 1U) * access->pitch_bytes) + target_x +
            width - 1U :
        &dst[pixel_count - 1U];

    /* MFENCE alone does not publish dirty WB lines to a non-snooping GPU. */
    for (i = 0U; i < dma_plan.reserved_bytes; i += 64U) {
        __asm__ volatile("clflush (%0)" : : "r"(dma_base + i) : "memory");
    }
    __asm__ volatile("mfence" ::: "memory");

    /*
     * The PPGTT tables above were rewritten after the GGTT flush. Invalidate
     * the BCS translation cache only after publishing the new table contents.
     */
    gpu_engine_tlb_pending = 1;
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_TLB_INV, 1U);
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_OA_TLB_INV, 1U);
    result = gpu_engine_wait_bcs_tlb();
    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: PPGTT translation invalidate failed; no submission\r\n");
        goto restore_dma_ggtt;
    }

    /* Step 4: Configure BCS0 engine registers and MOCS */
    gpu_test_write_reg(&gpu_device, 0x400CU, 5U); /* MOCS entry 3 */
    {
        uint32_t l3_mocs = gpu_test_read_reg(&gpu_device, 0xB024U);
        if (l3_mocs != UINT32_MAX) {
            l3_mocs = (l3_mocs & 0xFFFF0000U) | 0x00100000U;
            gpu_test_write_reg(&gpu_device, 0xB024U, l3_mocs);
        }
    }
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x98U, 0xFFFFFFFFU); /* RING_HWSTAM */
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x29CU, 0x00080008U); /* RING_MODE_GEN7: Execlists enable */
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x9CU, 0x01000000U);  /* RING_MI_MODE: STOP_RING disable */
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x80U,
                       dma_plan.aperture_offset + dma_plan.blocks[0].offset); /* RING_HWS_PGA */
    (void)gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x80U);

    /* Step 5: Submit first transfer and verify 100% pixel data */
    ctx_aperture = dma_plan.aperture_offset + dma_plan.blocks[1].offset;
    desc_lo = (ctx_aperture & ~0xFFFU) | 0x11DU; /* Valid, Force Restore, 64-bit PPGTT, Priv */
    desc_hi = (3U << 29) | (1U << 5);           /* Copy engine class=3, context_id=1 */

    cst_puts("I915_ENGINE: submitting initial BCS0 Execlists ELSQ (desc=0x");
    cst_puthex(desc_hi, 8);
    cst_puthex(desc_lo, 8);
    cst_puts(")...\r\n");

    start_tsc = gpu_direct_rdtsc();
    submitted = 1;
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x510U, desc_lo); /* Port 0 LO */
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x514U, desc_hi); /* Port 0 HI */
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x518U, 0U);      /* Port 1 LO */
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x51CU, 0U);      /* Port 1 HI */
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x550U, 1U);       /* EL_CTRL_LOAD */
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x030U, 0x40U);

    for (spin = 0U; spin < 50000000U; spin++) {
        __asm__ volatile("clflush (%0)" : : "r"(completion) : "memory");
        __asm__ volatile("mfence" ::: "memory");
        if (*completion == 1U) {
            end_tsc = gpu_direct_rdtsc();
            completed = 1;
            break;
        }
    }

    if (!completed) {
        uint32_t el_status = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x234U);
        uint32_t ring_head = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x034U);
        uint32_t ring_tail = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x030U);
        uint32_t acthd_lo = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x074U);
        uint32_t acthd_hi = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x05CU);
        uint32_t ring_esr = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x0B8U);
        uint32_t ring_eir = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x0B0U);
        uint32_t fw_ack = gpu_test_read_reg(&gpu_device, GPU_ENGINE_FORCEWAKE_ACK_GT);
        __asm__ volatile("clflush (%0)" : : "r"(&dst[0]) : "memory");
        if (access == NULL || readback)
            __asm__ volatile("clflush (%0)" : : "r"(last_pixel) : "memory");
        __asm__ volatile("mfence" ::: "memory");
        cst_puts("I915_ENGINE: ERROR: initial BCS0 DMA transfer timed out! Last pixel=0x");
        cst_puthex(*last_pixel, 8);
        cst_puts(" first pixel=0x");
        cst_puthex(dst[0], 8);
        cst_puts(" expected=0x");
        cst_puthex(src[pixel_count - 1U], 8);
        cst_puts(" EL_STATUS=0x");
        cst_puthex(el_status, 8);
        cst_puts(" HEAD=0x");
        cst_puthex(ring_head, 8);
        cst_puts(" TAIL=0x");
        cst_puthex(ring_tail, 8);
        cst_puts(" ACTHD=0x");
        cst_puthex(acthd_hi, 8);
        cst_puthex(acthd_lo, 8);
        cst_puts(" ESR=0x");
        cst_puthex(ring_esr, 8);
        cst_puts(" EIR=0x");
        cst_puthex(ring_eir, 8);
        cst_puts(" FW_ACK=0x");
        cst_puthex(fw_ack, 8);
        cst_puts(" ELSQ_LO=0x");
        cst_puthex(gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x510U), 8);
        cst_puts(" COMPLETION=0x");
        cst_puthex(*completion, 8);
        cst_puts("\r\n");
    } else {
        elapsed_tsc = end_tsc - start_tsc;
        cst_puts("I915_ENGINE: PASS: initial BCS0 DMA transfer completed in ");
        cst_putu64(elapsed_tsc);
        cst_puts(" cycles\r\n");

        /* Verify all 786,432 pixels */
        for (i = 0U; i < dma_plan.blocks[5].bytes; i += 64U) {
            __asm__ volatile("clflush (%0)" : :
                "r"((volatile uint8_t *)dst + i) : "memory");
        }
        __asm__ volatile("mfence" ::: "memory");
        for (i = 0U; i < pixel_count; i++) {
            volatile uint32_t *pixel = access != NULL && !readback ?
                (volatile uint32_t *)((volatile uint8_t *)access->base +
                    (target_y + i / width) * access->pitch_bytes) +
                    target_x + i % width :
                &dst[i];
            if (*pixel != src[i]) {
                mismatch_count++;
                if (mismatch_count <= 5U) {
                    cst_puts("I915_ENGINE: mismatch at pixel ");
                    cst_putu64(i);
                    cst_puts(": dst=0x");
                    cst_puthex(*pixel, 8);
                    cst_puts(" src=0x");
                    cst_puthex(src[i], 8);
                    cst_puts("\r\n");
                }
            }
        }
        if (mismatch_count == 0U) {
            cst_puts("I915_ENGINE: PASS: verified pixels=");
            cst_putu64(pixel_count);
            cst_puts("\r\n");
        } else {
            cst_puts("I915_ENGINE: ERROR: Total pixel mismatches: ");
            cst_putu64(mismatch_count);
            cst_puts("\r\n");
            goto restore_dma_ggtt;
        }

        if (!benchmark) {
            cst_puts("I915_ENGINE: BCS0 upload verified; presentation may proceed\r\n");
            goto restore_dma_ggtt;
        }

        /* Step 6: Multi-round benchmark measurement (10 rounds) */
        cst_puts("I915_ENGINE: running 10-round BCS0 DMA benchmark...\r\n");
        for (loop = 0U; loop < 10U; loop++) {
            if (loop == 1U)
                gpu_test_log_csb_snapshot(
                    "before benchmark round 2", completion);
            /* Reset destination sentinel pixel */
            *last_pixel = 0U;
            if (access == NULL || readback)
                __asm__ volatile("clflush (%0)" : : "r"(last_pixel) : "memory");
            __asm__ volatile("mfence" ::: "memory");

            /* Reset context ring head/tail for force-restore */
            reg_state[5] = 0U;
            reg_state[7] = 0x40U;
            ring[13] = loop + 2U;
            for (i = 0U; i < dma_plan.blocks[1].bytes; i += 64U) {
                __asm__ volatile("clflush (%0)" : :
                    "r"(dma_base + dma_plan.blocks[1].offset + i) : "memory");
            }
            __asm__ volatile("clflush (%0)" : : "r"(ring) : "memory");
            __asm__ volatile("mfence" ::: "memory");
            completed = 0;

            start_tsc = gpu_direct_rdtsc();
            gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x510U, desc_lo);
            gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x514U, desc_hi);
            gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x518U, 0U);
            gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x51CU, 0U);
            gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x550U, 1U);
            gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x030U, 0x40U);

            for (spin = 0U; spin < 50000000U; spin++) {
                __asm__ volatile("clflush (%0)" : : "r"(completion) : "memory");
                __asm__ volatile("mfence" ::: "memory");
                if (*completion == loop + 2U) {
                    end_tsc = gpu_direct_rdtsc();
                    completed = 1;
                    break;
                }
            }
            if (!completed) {
                static const struct {
                    const char *name;
                    uint32_t offset;
                } registers[] = {
                    {" EL_STATUS=", 0x234U},
                    {" HEAD=", 0x034U},
                    {" TAIL=", 0x030U},
                    {" ACTHD_HI=", 0x05CU},
                    {" ACTHD_LO=", 0x074U},
                    {" ESR=", 0x0B8U},
                    {" EIR=", 0x0B0U},
                    {" MI_MODE=", 0x09CU},
                    {" ELSQ_LO=", 0x510U},
                    {" ELSQ_HI=", 0x514U}
                };
                uint32_t values[sizeof(registers) / sizeof(registers[0])];
                uint32_t context_head, context_tail, observed;
                uint32_t fw_ack;

                /* Capture before serial output and STOP/IDLE alter the evidence. */
                end_tsc = gpu_direct_rdtsc();
                for (i = 0U; i < sizeof(registers) / sizeof(registers[0]); i++)
                    values[i] = gpu_test_read_reg(&gpu_device,
                        GPU_ENGINE_BCS_BASE + registers[i].offset);
                fw_ack = gpu_test_read_reg(&gpu_device, GPU_ENGINE_FORCEWAKE_ACK_GT);
                __asm__ volatile("clflush (%0)" : : "r"(completion) : "memory");
                __asm__ volatile("clflush (%0)" : : "r"(reg_state) : "memory");
                __asm__ volatile("mfence" ::: "memory");
                observed = *completion;
                context_head = reg_state[5];
                context_tail = reg_state[7];
                gpu_test_log_csb_snapshot("at BCS timeout", completion);
                cst_puts("I915_ENGINE: ERROR: benchmark completion timed out at round ");
                cst_putu64(loop + 1U);
                cst_puts("; no performance result reported\r\n");
                cst_puts("I915_ENGINE: BCS timeout snapshot (non-atomic, raw; "
                         "UINT32_MAX may be unavailable): expected=");
                cst_putu64(loop + 2U);
                cst_puts(" observed=");
                cst_putu64(observed);
                cst_puts(" elapsed-cycles=");
                cst_putu64(end_tsc - start_tsc);
                for (i = 0U; i < sizeof(registers) / sizeof(registers[0]); i++) {
                    cst_puts(registers[i].name);
                    cst_puthex(values[i], 8);
                }
                cst_puts(" FW_ACK=");
                cst_puthex(fw_ack, 8);
                cst_puts(" CTX_HEAD=");
                cst_puthex(context_head, 8);
                cst_puts(" CTX_TAIL=");
                cst_puthex(context_tail, 8);
                cst_puts("\r\n");
                gpu_test_log_bcs_round_history();
                goto restore_dma_ggtt;
            }
            if (access == NULL || readback)
                __asm__ volatile("clflush (%0)" : : "r"(last_pixel) : "memory");
            __asm__ volatile("mfence" ::: "memory");
            if (*last_pixel != src[786431]) {
                cst_puts("I915_ENGINE: ERROR: benchmark sentinel mismatch\r\n");
                mismatch_count++;
                goto restore_dma_ggtt;
            }
            gpu_test_capture_bcs_round_sample(loop, completion, reg_state);
            elapsed_tsc = end_tsc - start_tsc;
            total_cycles += elapsed_tsc;
            if (elapsed_tsc < min_cycles) min_cycles = elapsed_tsc;
            if (elapsed_tsc > max_cycles) max_cycles = elapsed_tsc;
        }

        /* Step 7: Benchmark performance calculation and reporting */
        tsc_hz = gpu_direct_calibrate_tsc();
        if (tsc_hz > 0ULL && total_cycles >= 10ULL) {
            avg_cycles = total_cycles / 10ULL;
            avg_us = avg_cycles * 1000000ULL / tsc_hz;
            throughput_MBs = (3145728ULL * tsc_hz) / (avg_cycles * 1000000ULL);

            cst_puts("I915_ENGINE: ====================================================\r\n");
            cst_puts("I915_ENGINE: === BCS0 GPU DMA Transfer Benchmark Results (10 loops) ===\r\n");
            cst_puts(access == NULL ? "  Direction     : RAM -> RAM\r\n" :
                readback ? "  Direction     : Framebuffer -> RAM\r\n" :
                           "  Direction     : RAM -> Framebuffer\r\n");
            cst_puts("  Frame size    : 1024x768x4 (3,145,728 bytes / 3 MiB)\r\n");
            cst_puts("  TSC frequency : ");
            cst_putu64(tsc_hz / 1000000ULL);
            cst_puts(" MHz\r\n");
            cst_puts("  Min time      : ");
            cst_putu64(min_cycles * 1000000ULL / tsc_hz);
            cst_puts(" us (");
            cst_putu64(min_cycles);
            cst_puts(" cycles)\r\n");
            cst_puts("  Max time      : ");
            cst_putu64(max_cycles * 1000000ULL / tsc_hz);
            cst_puts(" us (");
            cst_putu64(max_cycles);
            cst_puts(" cycles)\r\n");
            cst_puts("  Avg time      : ");
            cst_putu64(avg_us);
            cst_puts(" us (");
            cst_putu64(avg_us / 1000ULL);
            cst_puts(".");
            cst_putu64((avg_us % 1000ULL) / 100ULL);
            cst_puts(" ms, ");
            cst_putu64(avg_cycles);
            cst_puts(" cycles)\r\n");
            cst_puts("  Throughput    : ");
            cst_putu64(throughput_MBs);
            cst_puts(" MB/s (");
            cst_putu64(throughput_MBs / 1000ULL);
            cst_puts(".");
            cst_putu64((throughput_MBs % 1000ULL) / 100ULL);
            cst_puts(" GB/s)\r\n");
            cst_puts("  Timing includes submission and completion polling\r\n");
            cst_puts("I915_ENGINE: ====================================================\r\n");
        } else {
            cst_puts("I915_ENGINE: ERROR: benchmark TSC calibration/timing invalid\r\n");
            completed = 0;
        }
    }

    /* Step 8: Restore original GGTT PTEs and flush TLB */
restore_dma_ggtt:
    if (submitted) {
        uint32_t mi = 0U;
        gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_MI_MODE,
            (GPU_ENGINE_STOP_BIT << 16) | GPU_ENGINE_STOP_BIT);
        for (spin = 0U; spin < 5000000U; spin++) {
            mi = gpu_test_read_reg(&gpu_device, GPU_ENGINE_BCS_MI_MODE);
            if (mi == UINT32_MAX ||
                (mi & (GPU_ENGINE_STOP_BIT | GPU_ENGINE_IDLE_BIT)) ==
                    (GPU_ENGINE_STOP_BIT | GPU_ENGINE_IDLE_BIT))
                break;
        }
        if (mi == UINT32_MAX ||
            (mi & (GPU_ENGINE_STOP_BIT | GPU_ENGINE_IDLE_BIT)) !=
                (GPU_ENGINE_STOP_BIT | GPU_ENGINE_IDLE_BIT)) {
            i915_gpu_render_recovery_required = 1;
            cst_puts("I915_ENGINE: ERROR: BCS idle unconfirmed; mappings/GT retained, "
                     "ServiceVM recovery required\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
    }
    cst_puts("I915_ENGINE: restoring original GGTT PTEs...\r\n");
    for (i = 0U; i < 2048U; i++) {
        uint32_t pte_off = GPU_TEST_GGTT_PTE_OFFSET + (start_pte_idx + i) * 8U;
        gpu_test_write_reg(&gpu_device, pte_off, (uint32_t)(saved_ptes[i] & 0xFFFFFFFFU));
        gpu_test_write_reg(&gpu_device, pte_off + 4U, (uint32_t)(saved_ptes[i] >> 32));
    }
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_GFX_FLSH_CNTL, GPU_ENGINE_GFX_FLSH_ENABLE);
    (void)gpu_test_read_reg(&gpu_device, GPU_ENGINE_GFX_FLSH_CNTL);
    gpu_engine_tlb_pending = 1;
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_TLB_INV, 1U);
    gpu_test_write_reg(&gpu_device, GPU_ENGINE_OA_TLB_INV, 1U);
    result = gpu_engine_wait_bcs_tlb();
    if (result == 0) {
        cst_puts("I915_ENGINE: GGTT PTEs restored and TLB flushed: PASS\r\n");
    } else {
        cst_puts("I915_ENGINE: ERROR: GGTT restoration TLB flush unconfirmed\r\n");
    }

    /* Step 9: Release GT forcewake */
    {
        int release_result = gpu_engine_release_gt();
        if (result == 0)
            result = release_result;
    }

    if (result != 0)
        return result;
    return (completed && mismatch_count == 0U) ? 0 : I915_GPU_ENGINE_ERR_STATE;
}

int i915_gpu_engine_execute_dma_transfer(void)
{
    int result = i915_gpu_drv_lock();

    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: DMA benchmark lock failed\r\n");
        return result;
    }
    if (gpu_scanout_access_owner != NULL) {
        cst_puts("I915_ENGINE: ERROR: DMA benchmark conflicts with "
                 "active scanout access\r\n");
        result = I915_GPU_ENGINE_ERR_BUSY;
    } else {
        result = gpu_test_execute_dma_copy(NULL, 0, NULL, 0U, 0U, 1,
            1024U, 768U, 0U, 0U, 0, 0U);
    }
    i915_gpu_drv_unlock();
    return result;
}

static int gpu_render_present_rect(const uint32_t *pixels,
    uint32_t pixels_bytes, uint32_t source_stride,
    uint32_t width, uint32_t height, uint32_t target_x, uint32_t target_y,
    int fill_after_copy, uint32_t fill_x, uint32_t fill_y,
    uint32_t fill_width, uint32_t fill_height, uint32_t fill_color)
{
    static struct i915_gpu_scanout_access access;
    uint64_t required_bytes;
    uint32_t y, rows_per_transfer;
    uint32_t changed_x, changed_y, changed_x1, changed_y1;
    int result;

    if (i915_gpu_render_recovery_required) {
        cst_puts("I915_ENGINE: ERROR: GPU recovery required; refusing presentation\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    if (pixels == NULL || width == 0U || width > I915_GPU_WIDTH ||
        height == 0U || height > I915_GPU_HEIGHT ||
        target_x > I915_GPU_WIDTH || width > I915_GPU_WIDTH - target_x ||
        target_y > I915_GPU_HEIGHT || height > I915_GPU_HEIGHT - target_y ||
        source_stride < width * 4U || (source_stride & 3U) != 0U ||
        ((uintptr_t)pixels & 3U) != 0U) {
        cst_puts("I915_ENGINE: ERROR: invalid GPU presentation size/stride/alignment\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    required_bytes = (uint64_t)(height - 1U) * source_stride +
        (uint64_t)width * 4U;
    if (required_bytes > pixels_bytes) {
        cst_puts("I915_ENGINE: ERROR: GPU presentation source buffer too small\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    if (fill_after_copy &&
        (fill_width == 0U || fill_height == 0U ||
         fill_x > I915_GPU_WIDTH || fill_width > I915_GPU_WIDTH - fill_x ||
         fill_y > I915_GPU_HEIGHT ||
         fill_height > I915_GPU_HEIGHT - fill_y)) {
        cst_puts("I915_ENGINE: ERROR: GPU fill rectangle is out of bounds\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    changed_x = target_x;
    changed_y = target_y;
    changed_x1 = target_x + width;
    changed_y1 = target_y + height;
    if (fill_after_copy) {
        if (fill_x < changed_x)
            changed_x = fill_x;
        if (fill_y < changed_y)
            changed_y = fill_y;
        if (fill_x + fill_width > changed_x1)
            changed_x1 = fill_x + fill_width;
        if (fill_y + fill_height > changed_y1)
            changed_y1 = fill_y + fill_height;
    }
    result = i915_gpu_drv_scanout_access_begin(&access);
    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: GPU presentation could not lock hidden surface\r\n");
        return result;
    }
    rows_per_transfer = I915_GPU_ENGINE_FRAME_BYTES / (width * 4U);
    for (y = 0U; y < height; y += rows_per_transfer) {
        uint32_t rows = height - y;
        uint32_t offset = y * source_stride;

        if (rows > rows_per_transfer)
            rows = rows_per_transfer;
        result = gpu_test_execute_dma_copy(&access, 0,
            pixels + offset / 4U, pixels_bytes - offset,
            source_stride, 0, width, rows, target_x, target_y + y,
            0, 0U);
        if (result != 0)
            break;
    }
    if (result == 0 && fill_after_copy)
        result = gpu_test_execute_dma_copy(&access, 0, NULL, 0U, 0U, 0,
            fill_width, fill_height, fill_x, fill_y, 1, fill_color);
    if (i915_gpu_render_recovery_required)
        return result;
    if (result == 0) {
        result = i915_gpu_drv_scanout_access_present_rect(&access,
            changed_x, changed_y, changed_x1 - changed_x,
            changed_y1 - changed_y);
        if (access.base == NULL)
            return result;
    }

            if (access.base != NULL) {
                int end_result = i915_gpu_drv_scanout_access_end(&access);
                if (result == 0)
            result = end_result;
    }
    return result;
}

static int gpu_render_present_dirty(const uint32_t *pixels,
    uint32_t pixels_bytes, uint32_t source_stride)
{
    static struct i915_gpu_scanout_access access;
    struct i915_gpu_draw_area area;
    uint32_t count, index;
    uint64_t available_bytes;
    int result;

    if (i915_gpu_render_recovery_required) {
        cst_puts("I915_ENGINE: ERROR: GPU recovery required; refusing dirty presentation\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    if (pixels == NULL || ((uintptr_t)pixels & 3U) != 0U ||
        source_stride < 4U || (source_stride & 3U) != 0U) {
        cst_puts("I915_ENGINE: ERROR: invalid GPU dirty presentation source\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_drv_get_dirty_rect_count(&count);
    if (result != 0)
        return result;
    if (count == 0U)
        return 0;
    i915_gpu_drv_get_draw_area(&area);
    if (area.width == 0U || area.height == 0U ||
        area.width > I915_GPU_WIDTH || area.height > I915_GPU_HEIGHT ||
        source_stride < area.width * 4U ||
        source_stride != area.stride) {
        cst_puts("I915_ENGINE: ERROR: invalid dirty presentation draw area\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    available_bytes = (uint64_t)(area.height - 1U) * source_stride +
        (uint64_t)area.width * 4U;
    if (available_bytes > pixels_bytes || available_bytes > UINT32_MAX) {
        cst_puts("I915_ENGINE: ERROR: dirty presentation source is too small\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = i915_gpu_drv_scanout_access_begin(&access);
    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: GPU dirty presentation could not lock hidden surface\r\n");
        return result;
    }
    for (index = 0U; index < count; index++) {
        struct i915_gpu_dirty_rect rect;
        uint64_t source_offset, required_bytes;
        uint32_t rows_per_transfer, row_offset;

        result = i915_gpu_drv_get_dirty_rect_at(index, &rect);
        if (result != 0)
            break;
        if (rect.width == 0U || rect.height == 0U ||
            rect.x >= area.width || rect.y >= area.height ||
            rect.width > area.width - rect.x ||
            rect.height > area.height - rect.y) {
            result = I915_GPU_ENGINE_ERR_PARAM;
            break;
        }
        source_offset = (uint64_t)rect.y * source_stride +
            (uint64_t)rect.x * 4U;
        required_bytes = (uint64_t)(rect.height - 1U) * source_stride +
            (uint64_t)rect.width * 4U;
        if (source_offset > available_bytes ||
            required_bytes > available_bytes - source_offset) {
            result = I915_GPU_ENGINE_ERR_PARAM;
            break;
        }
        rows_per_transfer = I915_GPU_ENGINE_FRAME_BYTES /
            (rect.width * 4U);
        if (rows_per_transfer == 0U) {
            result = I915_GPU_ENGINE_ERR_PARAM;
            break;
        }
        for (row_offset = 0U; row_offset < rect.height;
             row_offset += rows_per_transfer) {
            uint32_t rows = rect.height - row_offset;
            uint64_t band_offset = source_offset +
                (uint64_t)row_offset * source_stride;

            if (rows > rows_per_transfer)
                rows = rows_per_transfer;
            result = gpu_test_execute_dma_copy(&access, 0,
                pixels + band_offset / 4U,
                (uint32_t)(available_bytes - band_offset), source_stride, 0,
                rect.width, rows, rect.x, rect.y + row_offset, 0, 0U);
            if (result != 0)
                break;
        }
        if (result != 0)
            break;
    }
    if (i915_gpu_render_recovery_required)
        return result;
    if (result == 0) {
        result = i915_gpu_drv_scanout_access_present_dirty(&access);
        if (access.base == NULL)
            return result;
    }
    if (access.base != NULL) {
        int end_result = i915_gpu_drv_scanout_access_end(&access);

        if (result == 0)
            result = end_result;
    }
    return result;
}

int i915_gpu_engine_present_rect(const uint32_t *pixels,
    uint32_t pixels_bytes, uint32_t source_stride,
    uint32_t width, uint32_t height, uint32_t target_x, uint32_t target_y)
{
    return gpu_render_present_rect(pixels, pixels_bytes, source_stride,
        width, height, target_x, target_y, 0, 0U, 0U, 0U, 0U, 0U);
}

int i915_gpu_engine_present_dirty(const uint32_t *pixels,
    uint32_t pixels_bytes, uint32_t source_stride)
{
    return gpu_render_present_dirty(pixels, pixels_bytes, source_stride);
}

int i915_gpu_engine_recovery_required(void)
{
    return i915_gpu_render_recovery_required;
}

int i915_gpu_engine_present_rect_fill(const uint32_t *pixels,
    uint32_t pixels_bytes, uint32_t source_stride,
    uint32_t width, uint32_t height, uint32_t target_x, uint32_t target_y,
    uint32_t fill_x, uint32_t fill_y, uint32_t fill_width,
    uint32_t fill_height, uint32_t fill_color)
{
    return gpu_render_present_rect(pixels, pixels_bytes, source_stride,
        width, height, target_x, target_y, 1, fill_x, fill_y,
        fill_width, fill_height, fill_color);
}

int i915_gpu_engine_present_framebuffer(const uint32_t *pixels,
    uint32_t pixels_bytes, uint32_t source_stride,
    uint32_t width, uint32_t height)
{
    return i915_gpu_engine_present_rect(pixels, pixels_bytes, source_stride,
        width, height, 0U, 0U);
}
