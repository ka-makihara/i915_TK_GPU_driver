/*
 * Real-hardware AUTO evaluation under changing CPU contention.
 *
 * Included by acrn_gpu_direct_test.c after the GPU library and diagnostic
 * helpers, so this test can inspect the same AUTO measurements as the library.
 */

#define GPU_AUTO_LOAD_SHIFT_UPDATES 128U
#define GPU_AUTO_LOAD_SHIFT_TAIL    32U
#define GPU_AUTO_LOAD_REQUIRED_PREFERRED 24U
#define GPU_AUTO_LOAD_SPIN_LEVELS   4U
#define GPU_AUTO_LOAD_BASE_SPIN     65536U

struct gpu_auto_load_sample {
    uint64_t ticks;
    uint32_t backend;
};

struct gpu_auto_load_stats {
    uint64_t total_ticks[2];
    uint64_t min_ticks[2];
    uint64_t max_ticks[2];
    uint32_t samples[2];
    uint32_t preferred_backend;
};

static volatile uint32_t gpu_auto_load_worker_enabled;
static volatile uint32_t gpu_auto_load_worker_iterations;
static volatile uint32_t gpu_auto_load_worker_signature;
static volatile uint32_t gpu_auto_load_worker_spin_count;
static ID gpu_auto_load_worker_sem;

static void gpu_auto_load_worker(INT stacd, void *exinf)
{
    uint32_t iterations = 0U;
    uint32_t value = 0x13579BDFU;

    (void)stacd;
    (void)exinf;
    (void)tk_sig_sem(gpu_auto_load_worker_sem, 1);
    while (gpu_auto_load_worker_enabled != 0U) {
        uint32_t spin;

        for (spin = 0U; spin < gpu_auto_load_worker_spin_count; spin++)
            value = value * 1664525U + 1013904223U;
        gpu_auto_load_worker_signature = value;
        iterations++;
        gpu_auto_load_worker_iterations = iterations;
        if ((iterations & 3U) == 0U)
            (void)tk_dly_tsk((RELTIM)1U);
    }
    (void)tk_sig_sem(gpu_auto_load_worker_sem, 1);
    tk_exd_tsk();
}

static int gpu_auto_load_worker_start(ID *task_id, uint32_t spin_count)
{
    T_CSEM csem;
    T_CTSK ctsk;
    T_RTSK rtsk;
    ID sem, task;

    memset(&csem, 0, sizeof(csem));
    csem.sematr = TA_TFIFO;
    csem.isemcnt = 0;
    csem.maxsem = 1;
    sem = tk_cre_sem(&csem);
    if (sem < E_OK)
        return -1;
    if (tk_ref_tsk(TSK_SELF, &rtsk) < E_OK) {
        (void)tk_del_sem(sem);
        return -1;
    }

    memset(&ctsk, 0, sizeof(ctsk));
    ctsk.tskatr = TA_HLNG | TA_RNG0;
    ctsk.task = (FP)gpu_auto_load_worker;
    ctsk.itskpri = rtsk.tskpri;
    ctsk.stksz = 0x2000;
    task = tk_cre_tsk(&ctsk);
    if (task < E_OK) {
        (void)tk_del_sem(sem);
        return -1;
    }

    gpu_auto_load_worker_sem = sem;
    gpu_auto_load_worker_iterations = 0U;
    gpu_auto_load_worker_signature = 0U;
    gpu_auto_load_worker_spin_count = spin_count;
    gpu_auto_load_worker_enabled = 1U;
    if (tk_sta_tsk(task, 0) < E_OK ||
        tk_wai_sem(sem, 1, 5000) < E_OK) {
        gpu_auto_load_worker_enabled = 0U;
        (void)tk_ter_tsk(task);
        (void)tk_del_tsk(task);
        (void)tk_del_sem(sem);
        return -1;
    }
    *task_id = task;
    return 0;
}

static int gpu_auto_load_worker_stop(ID task)
{
    int result = 0;

    gpu_auto_load_worker_enabled = 0U;
    if (tk_wai_sem(gpu_auto_load_worker_sem, 1, 5000) < E_OK) {
        (void)tk_ter_tsk(task);
        (void)tk_del_tsk(task);
        result = -1;
    }
    if (tk_del_sem(gpu_auto_load_worker_sem) < E_OK)
        result = -1;
    return result;
}

static int gpu_auto_load_run_phase(const char *name, uint32_t phase,
                                   uint32_t cpu_spin_count,
                                   struct gpu_auto_load_stats *stats)
{
    static struct gpu_auto_load_sample samples[GPU_AUTO_LOAD_SHIFT_UPDATES];
    struct i915_gpu_draw_area area;
    uint32_t *pixels;
    uint32_t bucket, step, index;
    uint32_t tail_preferred = 0U;
    uint32_t preferred_backend;
    ID worker = 0;
    int result = I915_GPU_LIB_OK;

    memset(stats, 0, sizeof(*stats));
    stats->min_ticks[0] = UINT64_MAX;
    stats->min_ticks[1] = UINT64_MAX;
    i915_gpu_drv_get_draw_area(&area);
    pixels = i915_gpu_drv_framebuffer();
    if (pixels == NULL || area.width < 96U || area.height < 64U ||
        area.stride < area.width * sizeof(uint32_t)) {
        cst_puts("GPU_AUTO_LOAD: ERROR: framebuffer is too small\r\n");
        return I915_GPU_LIB_ERR_UNSUPPORTED;
    }

    gpu_auto_load_worker_iterations = 0U;
    if (cpu_spin_count != 0U &&
        gpu_auto_load_worker_start(&worker, cpu_spin_count) != 0) {
        cst_puts("GPU_AUTO_LOAD: ERROR: CPU load worker could not start\r\n");
        return I915_GPU_LIB_ERR_STATE;
    }

    cst_puts("GPU_AUTO_LOAD: phase=");
    cst_puts(name);
    cst_puts(" cpu_spin_count=");
    cst_putu64(cpu_spin_count);
    cst_puts(" updates=");
    cst_putu64(GPU_AUTO_LOAD_SHIFT_UPDATES);
    cst_puts("\r\n");

    for (step = 0U; step < GPU_AUTO_LOAD_SHIFT_UPDATES; step++) {
        uint32_t x = 32U + (step & 3U) * 16U;
        uint32_t y = 32U + ((step >> 2) & 1U) * 16U;
        uint32_t color = I915_GPU_RGB((phase * 73U + step * 13U) & 0xFFU,
            (phase * 41U + step * 29U) & 0xFFU,
            (phase * 19U + step * 47U) & 0xFFU);
        uint64_t dirty_pixels, started, elapsed;
        uint32_t cpu_before, gpu_before;
        uint32_t cpu_delta, gpu_delta, backend, expected_backend;
        uint32_t next_update;
        volatile uint32_t *scanout;

        result = i915_gpu_lib_begin();
        if (result != I915_GPU_LIB_OK)
            break;
        result = i915_gpu_lib_fill_rect((int32_t)x, (int32_t)y, 16U, 16U,
                                        color);
        i915_gpu_lib_end();
        if (result != I915_GPU_LIB_OK)
            break;
        result = gpu_lib_get_dirty_pixel_count(&dirty_pixels);
        if (result != I915_GPU_LIB_OK || dirty_pixels == 0U) {
            result = I915_GPU_LIB_ERR_STATE;
            break;
        }

        bucket = gpu_lib_auto_bucket(dirty_pixels);
        cpu_before = gpu_lib_backend_samples[0][bucket];
        gpu_before = gpu_lib_backend_samples[1][bucket];
        next_update = gpu_lib_auto_updates + 1U;
        if (cpu_before < 2U || gpu_before < 2U) {
            expected_backend = cpu_before <= gpu_before ?
                I915_GPU_LIB_BACKEND_CPU : I915_GPU_LIB_BACKEND_GPU;
        } else if ((next_update & 15U) == 0U) {
            expected_backend = gpu_lib_backend_ticks[0][bucket] <=
                gpu_lib_backend_ticks[1][bucket] ?
                I915_GPU_LIB_BACKEND_GPU : I915_GPU_LIB_BACKEND_CPU;
        } else {
            expected_backend = gpu_lib_backend_ticks[0][bucket] <=
                gpu_lib_backend_ticks[1][bucket] ?
                I915_GPU_LIB_BACKEND_CPU : I915_GPU_LIB_BACKEND_GPU;
        }
        started = gpu_present_timestamp();
        result = i915_gpu_lib_update();
        elapsed = gpu_present_timestamp() - started;
        if (result != I915_GPU_LIB_OK)
            break;

        cpu_delta = gpu_lib_backend_samples[0][bucket] - cpu_before;
        gpu_delta = gpu_lib_backend_samples[1][bucket] - gpu_before;
        if (cpu_delta == 1U && gpu_delta == 0U) {
            backend = I915_GPU_LIB_BACKEND_CPU;
        } else if (cpu_delta == 0U && gpu_delta == 1U) {
            backend = I915_GPU_LIB_BACKEND_GPU;
        } else {
            cst_puts("GPU_AUTO_LOAD: ERROR: backend sample accounting changed unexpectedly\r\n");
            result = I915_GPU_LIB_ERR_DEVICE;
            break;
        }
        if (backend != expected_backend) {
            cst_puts("GPU_AUTO_LOAD: ERROR: backend mismatch expected=");
            cst_puts(expected_backend == I915_GPU_LIB_BACKEND_CPU ?
                "CPU" : "GPU");
            cst_puts(" completed=");
            cst_puts(backend == I915_GPU_LIB_BACKEND_CPU ? "CPU" : "GPU");
            cst_puts("\r\n");
            result = I915_GPU_LIB_ERR_DEVICE;
            break;
        }

        samples[step].ticks = elapsed;
        samples[step].backend = backend;
        stats->total_ticks[backend] += elapsed;
        if (elapsed < stats->min_ticks[backend])
            stats->min_ticks[backend] = elapsed;
        if (elapsed > stats->max_ticks[backend])
            stats->max_ticks[backend] = elapsed;
        stats->samples[backend]++;

        scanout = (volatile uint32_t *)(gpu_device.bar2_virt +
            gpu_surface_offsets[gpu_front_buffer]);
        for (index = 0U; index < 16U; index++) {
            uint32_t row = y + index;
            uint32_t column;

            for (column = 0U; column < 16U; column++) {
                uint32_t pixel = row * (area.stride / sizeof(uint32_t)) +
                    x + column;

                if (scanout[pixel] != pixels[pixel]) {
                    cst_puts("GPU_AUTO_LOAD: ERROR: scanout mismatch at ");
                    cst_putu64(x + column);
                    cst_putc(',');
                    cst_putu64(row);
                    cst_puts("\r\n");
                    result = I915_GPU_LIB_ERR_DEVICE;
                    break;
                }
            }
            if (result != I915_GPU_LIB_OK)
                break;
        }
        if (result != I915_GPU_LIB_OK)
            break;
    }

    if (cpu_spin_count != 0U && gpu_auto_load_worker_stop(worker) != 0) {
        cst_puts("GPU_AUTO_LOAD: ERROR: CPU load worker did not stop cleanly\r\n");
        if (result == I915_GPU_LIB_OK)
            result = I915_GPU_LIB_ERR_STATE;
    }
    if (result != I915_GPU_LIB_OK)
        return result;
    if (stats->samples[0] == 0U || stats->samples[1] == 0U) {
        cst_puts("GPU_AUTO_LOAD: ERROR: both backends were not sampled\r\n");
        return I915_GPU_LIB_ERR_DEVICE;
    }

    cst_puts("GPU_AUTO_LOAD: phase=");
    cst_puts(name);
    cst_puts(" CPU samples/avg/min/max=");
    cst_putu64(stats->samples[0]);
    cst_putc('/');
    cst_putu64(stats->total_ticks[0] / stats->samples[0]);
    cst_putc('/');
    cst_putu64(stats->min_ticks[0]);
    cst_putc('/');
    cst_putu64(stats->max_ticks[0]);
    cst_puts(" GPU samples/avg/min/max=");
    cst_putu64(stats->samples[1]);
    cst_putc('/');
    cst_putu64(stats->total_ticks[1] / stats->samples[1]);
    cst_putc('/');
    cst_putu64(stats->min_ticks[1]);
    cst_putc('/');
    cst_putu64(stats->max_ticks[1]);
    cst_puts(" worker_iterations=");
    cst_putu64(gpu_auto_load_worker_iterations);
    cst_puts("\r\n");

    preferred_backend = gpu_lib_backend_ticks[0][bucket] <=
        gpu_lib_backend_ticks[1][bucket] ? I915_GPU_LIB_BACKEND_CPU :
        I915_GPU_LIB_BACKEND_GPU;
    stats->preferred_backend = preferred_backend;
    for (step = GPU_AUTO_LOAD_SHIFT_UPDATES - GPU_AUTO_LOAD_SHIFT_TAIL;
         step < GPU_AUTO_LOAD_SHIFT_UPDATES; step++) {
        if (samples[step].backend == preferred_backend)
            tail_preferred++;
    }
    cst_puts("GPU_AUTO_LOAD: phase=");
    cst_puts(name);
    cst_puts(" preferred=");
    cst_puts(preferred_backend == I915_GPU_LIB_BACKEND_CPU ? "CPU" : "GPU");
    cst_puts(" selected_in_last_");
    cst_putu64(GPU_AUTO_LOAD_SHIFT_TAIL);
    cst_putc('=');
    cst_putu64(tail_preferred);
    cst_puts("\r\n");
    if (tail_preferred < GPU_AUTO_LOAD_REQUIRED_PREFERRED) {
        cst_puts("GPU_AUTO_LOAD: ERROR: AUTO did not converge to its measured faster backend\r\n");
        return I915_GPU_LIB_ERR_DEVICE;
    }
    return I915_GPU_LIB_OK;
}

static int gpu_test_auto_load_shift(void)
{
    static const uint32_t load_spin_counts[GPU_AUTO_LOAD_SPIN_LEVELS] = {
        GPU_AUTO_LOAD_BASE_SPIN, GPU_AUTO_LOAD_BASE_SPIN * 4U,
        GPU_AUTO_LOAD_BASE_SPIN * 16U, GPU_AUTO_LOAD_BASE_SPIN * 64U
    };
    struct gpu_auto_load_stats baseline, recovered;
    struct gpu_auto_load_stats level_stats[GPU_AUTO_LOAD_SPIN_LEVELS];
    uint32_t level;
    int reversal_observed = 0;
    int result;

    if (i915_gpu_render_recovery_required) {
        cst_puts("GPU_AUTO_LOAD: SKIP: GPU recovery is required\r\n");
        return I915_GPU_LIB_ERR_STATE;
    }
    result = i915_gpu_drv_lock();
    if (result != 0)
        return I915_GPU_LIB_ERR_LOCK;
    gpu_lib_reset_backend_measurements();
    i915_gpu_drv_unlock();

    cst_puts("GPU_AUTO_LOAD: real-device load-shift evaluation begin\r\n");
    result = gpu_auto_load_run_phase("baseline", 0U, 0U, &baseline);
    for (level = 0U; level < GPU_AUTO_LOAD_SPIN_LEVELS &&
         result == I915_GPU_LIB_OK; level++) {
        char label[40] = "cpu-load-level-0";

        label[15] = (char)('1' + level);
        result = gpu_auto_load_run_phase(label, level + 1U,
            load_spin_counts[level], &level_stats[level]);
        if (result == I915_GPU_LIB_OK &&
            level_stats[level].preferred_backend !=
                baseline.preferred_backend) {
            reversal_observed = 1;
            cst_puts("GPU_AUTO_LOAD: REVERSAL observed at level=");
            cst_putu64(level + 1U);
            cst_puts(" baseline=");
            cst_puts(baseline.preferred_backend ==
                I915_GPU_LIB_BACKEND_CPU ? "CPU" : "GPU");
            cst_puts(" current=");
            cst_puts(level_stats[level].preferred_backend ==
                I915_GPU_LIB_BACKEND_CPU ? "CPU" : "GPU");
            cst_puts("\r\n");
        }
    }
    if (result == I915_GPU_LIB_OK) {
        result = gpu_auto_load_run_phase("recovery", 5U, 0U, &recovered);
        if (result == I915_GPU_LIB_OK &&
            recovered.preferred_backend != baseline.preferred_backend) {
            cst_puts("GPU_AUTO_LOAD: ERROR: preference did not return to baseline after contention\r\n");
            result = I915_GPU_LIB_ERR_DEVICE;
        }
    }
    if (result == I915_GPU_LIB_OK) {
        cst_puts(reversal_observed ? "GPU_AUTO_LOAD: PASS: load reversal and recovery observed\r\n" :
            "GPU_AUTO_LOAD: NO REVERSAL: strongest CPU contention did not change the preferred backend\r\n");
    } else {
        cst_puts("GPU_AUTO_LOAD: FAIL: load-shift evaluation did not meet its checks\r\n");
    }
    return result;
}

#undef GPU_AUTO_LOAD_SHIFT_UPDATES
#undef GPU_AUTO_LOAD_SHIFT_TAIL
#undef GPU_AUTO_LOAD_REQUIRED_PREFERRED
#undef GPU_AUTO_LOAD_SPIN_LEVELS
#undef GPU_AUTO_LOAD_BASE_SPIN
