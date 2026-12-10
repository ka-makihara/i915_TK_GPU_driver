/* Included by acrn_gpu_direct_test.c after its demo renderer.
 * Do not compile this file as a separate translation unit. */

#define GPU_UPDATE_SAMPLES 20

struct gpu_update_sample {
    uint64_t draw_ns;
    uint64_t copy_ns;
    uint64_t flip_ns;
    uint64_t total_ns;
    uint64_t interval_ns;
};

static struct gpu_update_sample gpu_update_samples[GPU_UPDATE_SAMPLES];

static uint64_t gpu_update_ns(uint64_t ticks, uint64_t hz)
{
    return ticks / hz * 1000000000ULL +
           ticks % hz * 1000000000ULL / hz;
}

static void gpu_update_value(const char *label, uint64_t value,
                              const char *unit)
{
    cst_puts("    ");
    cst_puts(label);
    cst_puts(": ");
    cst_putu64(value);
    cst_puts(" ");
    cst_puts(unit);
    cst_puts("\r\n");
}

static int gpu_update_calibrate(uint64_t *hz)
{
    uint64_t sum = 0U;
    int i;

    for (i = 0; i < 3; i++) {
        SYSTIM t0, t1;
        uint64_t start, end;
        uint32_t ms;

        if (tk_get_tim(&t0) < E_OK) {
            cst_puts("[11] ERROR: calibration start time unavailable\r\n");
            return -1;
        }
        start = gpu_present_timestamp();
        if (tk_dly_tsk(200) < E_OK || tk_get_tim(&t1) < E_OK) {
            cst_puts("[11] ERROR: calibration delay/end time failed\r\n");
            return -1;
        }
        end = gpu_present_timestamp();
        ms = (uint32_t)t1.lo - (uint32_t)t0.lo;
        if (ms == 0U || end <= start) {
            cst_puts("[11] ERROR: invalid calibration interval\r\n");
            return -1;
        }
        sum += (end - start) * 1000ULL / ms;
    }
    *hz = sum / 3U;
    if (*hz == 0U) {
        cst_puts("[11] ERROR: zero TSC frequency\r\n");
        return -1;
    }
    return 0;
}

static void gpu_update_stats(const char *label, const uint64_t *values)
{
    uint64_t sorted[GPU_UPDATE_SAMPLES];
    int i, j;

    for (i = 0; i < GPU_UPDATE_SAMPLES; i++) {
        uint64_t key = values[i];
        for (j = i; j > 0 && sorted[j - 1] > key; j--)
            sorted[j] = sorted[j - 1];
        sorted[j] = key;
    }
    cst_puts(label);
    cst_puts("\r\n");
    gpu_update_value("samples", GPU_UPDATE_SAMPLES, "");
    gpu_update_value("min", sorted[0], "ns/frame");
    gpu_update_value("p50", sorted[GPU_UPDATE_SAMPLES / 2], "ns/frame");
    gpu_update_value("p95", sorted[GPU_UPDATE_SAMPLES * 95 / 100], "ns/frame");
    gpu_update_value("p99", sorted[GPU_UPDATE_SAMPLES * 99 / 100], "ns/frame");
    gpu_update_value("max", sorted[GPU_UPDATE_SAMPLES - 1], "ns/frame");
}

static int gpu_test_update_benchmark(void)
{
    struct i915_gpu_mode_info initial, mode;
    struct i915_gpu_draw_area area;
    struct i915_gpu_status status;
    struct gpu_test_demo_timing timing;
    uint64_t hz, start, previous, end, elapsed_ns, budget_ns;
    uint64_t values[GPU_UPDATE_SAMPLES];
    uint64_t copy_sum = 0U;
    uint32_t deadline_misses = 0U, interval_overruns = 0U;
    uint32_t previous_surface;
    int i, result, restore_result;

    cst_puts("[11] Shapes + text full update benchmark 1024x768\r\n");
    result = i915_gpu_lib_begin();
    if (result != I915_GPU_LIB_OK) {
        gpu_test_lib_log_result("[11] benchmark lock failed", result);
        return -1;
    }
    result = i915_gpu_lib_get_current_mode(&initial);
    if (result != I915_GPU_LIB_OK) {
        gpu_test_lib_log_result("[11] current mode unavailable", result);
        i915_gpu_lib_end();
        return -1;
    }
    result = i915_gpu_lib_set_resolution(1024U, 768U, 60U);
    if (result != I915_GPU_LIB_OK) {
        gpu_test_lib_log_result("[11] 1024x768@60 modeset failed", result);
        goto restore;
    }
    result = i915_gpu_lib_get_current_mode(&mode);
    if (result != I915_GPU_LIB_OK || mode.width != 1024U ||
        mode.height != 768U || mode.refresh_hz != 60U) {
        cst_puts("[11] ERROR: benchmark mode mismatch\r\n");
        result = -1;
        goto restore;
    }
    i915_gpu_drv_get_draw_area(&area);
    i915_gpu_drv_get_status(&status);
    if (!status.display_started || area.width != 1024U ||
        area.height != 768U) {
        cst_puts("[11] ERROR: benchmark draw area/display mismatch\r\n");
        result = -1;
        goto restore;
    }
    if (gpu_update_calibrate(&hz) != 0) {
        result = -1;
        goto restore;
    }
    gpu_test_lib_log_mode("[11] mode ", &mode);
    gpu_update_value("TSC", hz, "Hz");
    gpu_update_value("pitch", area.stride, "bytes/row");
    gpu_update_value("aperture WC", status.aperture_wc, "");
    gpu_update_value("transfer", 3145728U, "bytes/frame");
    budget_ns = 1000000000ULL / mode.refresh_hz;
    gpu_update_value("nominal frame budget", budget_ns, "ns");
    for (i = 0; i < 2; i++) {
        result = gpu_test_lib_draw_demo();
        if (result != I915_GPU_LIB_OK) {
            gpu_test_lib_log_result("[11] warm-up failed", result);
            goto restore;
        }
    }
    i915_gpu_drv_get_status(&status);
    previous_surface = status.front_buffer;
    start = gpu_present_timestamp();
    previous = start;
    for (i = 0; i < GPU_UPDATE_SAMPLES; i++) {
        result = gpu_test_lib_draw_demo_measured(&timing);
        end = gpu_present_timestamp();
        if (result != I915_GPU_LIB_OK) {
            gpu_test_lib_log_result("[11] measured demo failed", result);
            goto restore;
        }
        if (end <= previous || timing.present.surface !=
                (previous_surface ^ 1U) ||
            timing.present.copied_bytes != 3145728U ||
            timing.draw_ticks == 0U || timing.present.copy_ticks == 0U ||
            timing.present.total_ticks != timing.present.copy_ticks +
                                          timing.present.flip_ticks ||
            timing.total_ticks < timing.draw_ticks +
                                 timing.present.total_ticks) {
            cst_puts("[11] ERROR: update timing/size/surface mismatch\r\n");
            result = -1;
            goto restore;
        }
        gpu_update_samples[i].draw_ns = gpu_update_ns(timing.draw_ticks, hz);
        gpu_update_samples[i].copy_ns =
            gpu_update_ns(timing.present.copy_ticks, hz);
        gpu_update_samples[i].flip_ns =
            gpu_update_ns(timing.present.flip_ticks, hz);
        gpu_update_samples[i].total_ns = gpu_update_ns(timing.total_ticks, hz);
        gpu_update_samples[i].interval_ns = gpu_update_ns(end - previous, hz);
        if (gpu_update_samples[i].total_ns > budget_ns) deadline_misses++;
        if (gpu_update_samples[i].interval_ns > budget_ns) interval_overruns++;
        copy_sum += gpu_update_samples[i].copy_ns;
        previous = end;
        previous_surface = timing.present.surface;
    }
    elapsed_ns = gpu_update_ns(end - start, hz);
    if (elapsed_ns == 0U || copy_sum == 0U) {
        cst_puts("[11] ERROR: zero elapsed/copy duration\r\n");
        result = -1;
        goto restore;
    }
    for (i = 0; i < GPU_UPDATE_SAMPLES; i++)
        values[i] = gpu_update_samples[i].draw_ns;
    gpu_update_stats("[11a] Demo preparation + RAM rendering", values);
    for (i = 0; i < GPU_UPDATE_SAMPLES; i++)
        values[i] = gpu_update_samples[i].copy_ns;
    gpu_update_stats("[11b] RAM -> hidden scanout (store drain included)", values);
    for (i = 0; i < GPU_UPDATE_SAMPLES; i++)
        values[i] = gpu_update_samples[i].flip_ns;
    gpu_update_stats("[11c] Flip request -> latch confirmation", values);
    for (i = 0; i < GPU_UPDATE_SAMPLES; i++)
        values[i] = gpu_update_samples[i].total_ns;
    gpu_update_stats("[11d] Whole demo call -> displayed (including API overhead)",
                     values);
    for (i = 0; i < GPU_UPDATE_SAMPLES; i++)
        values[i] = gpu_update_samples[i].interval_ns;
    gpu_update_stats("[11e] Consecutive update completion interval", values);
    gpu_update_value("batch elapsed", elapsed_ns, "ns");
    gpu_update_value("effective FPS x1000",
        GPU_UPDATE_SAMPLES * 1000000000000ULL / elapsed_ns, "");
    gpu_update_value("updates exceeding nominal frame budget",
        deadline_misses, "/20");
    gpu_update_value("intervals exceeding nominal frame budget",
        interval_overruns, "/20");
    gpu_update_value("copy throughput",
        GPU_UPDATE_SAMPLES * 3145728ULL * 1000000000ULL / copy_sum, "bytes/s");
    /* Keep individual rows for paired analysis, not sums of percentiles. */
    cst_puts("[11] CSV: sample,draw_ns,copy_ns,flip_ns,total_ns,interval_ns\r\n");
    for (i = 0; i < GPU_UPDATE_SAMPLES; i++) {
        cst_puts("[11] sample,");
        cst_putu64((uint32_t)i);
        cst_putc(',');
        cst_putu64(gpu_update_samples[i].draw_ns);
        cst_putc(',');
        cst_putu64(gpu_update_samples[i].copy_ns);
        cst_putc(',');
        cst_putu64(gpu_update_samples[i].flip_ns);
        cst_putc(',');
        cst_putu64(gpu_update_samples[i].total_ns);
        cst_putc(',');
        cst_putu64(gpu_update_samples[i].interval_ns);
        cst_puts("\r\n");
    }
    result = I915_GPU_LIB_OK;

restore:
    restore_result = i915_gpu_lib_set_mode(initial.mode);
    if (restore_result == I915_GPU_LIB_OK)
        restore_result = gpu_test_lib_draw_demo();
    if (restore_result != I915_GPU_LIB_OK) {
        gpu_test_lib_log_result("[11] restore mode/demo failed", restore_result);
        result = -1;
    }
    i915_gpu_lib_end();
    if (result != I915_GPU_LIB_OK) return -1;
    cst_puts("[11] PASS: 20 demo updates, original mode restored\r\n");
    return 0;
}
