/*
 * Real-hardware comparison of CPU-rasterized and GPU color-BLT rectangles.
 *
 * Included by acrn_gpu_direct_test.c after the GPU library and diagnostics.
 */

#define GPU_DIRECT_RECT_SAMPLES 12U
#define GPU_DIRECT_RECT_WARMUPS 2U
#define GPU_DIRECT_RECT_SIZE_COUNT 10U
#define GPU_DIRECT_RECT_MAX_WIDTH 1024U
#define GPU_DIRECT_RECT_MAX_HEIGHT 768U

struct gpu_direct_rect_size {
    uint32_t width;
    uint32_t height;
};

struct gpu_direct_rect_stats {
    uint64_t total_ticks[2];
    uint64_t min_ticks[2];
    uint64_t max_ticks[2];
};

static int gpu_direct_rect_add_size(struct gpu_direct_rect_size *sizes,
                                    uint32_t *count,
                                    const struct i915_gpu_draw_area *area,
                                    uint32_t width, uint32_t height)
{
    uint32_t index;

    if (width < 16U || height < 16U ||
        width > area->width || height > area->height ||
        width > GPU_DIRECT_RECT_MAX_WIDTH ||
        height > GPU_DIRECT_RECT_MAX_HEIGHT ||
        (uint64_t)width * height >
            (uint64_t)GPU_DIRECT_RECT_MAX_WIDTH *
                GPU_DIRECT_RECT_MAX_HEIGHT)
        return I915_GPU_LIB_OK;
    for (index = 0U; index < *count; index++) {
        if (sizes[index].width == width && sizes[index].height == height)
            return I915_GPU_LIB_OK;
    }
    if (*count >= GPU_DIRECT_RECT_SIZE_COUNT)
        return I915_GPU_LIB_ERR_STATE;
    sizes[*count].width = width;
    sizes[*count].height = height;
    (*count)++;
    return I915_GPU_LIB_OK;
}

static int gpu_direct_rect_check(const struct i915_gpu_draw_area *area,
                                 const uint32_t *pixels,
                                 uint32_t width, uint32_t height,
                                 uint32_t color)
{
    volatile uint32_t *scanout = (volatile uint32_t *)(gpu_device.bar2_virt +
        gpu_surface_offsets[gpu_front_buffer]);
    uint32_t row;

    for (row = 0U; row < height; row++) {
        uint32_t column;

        for (column = 0U; column < width; column++) {
            uint32_t index = row * (area->stride / sizeof(uint32_t)) +
                column;

            if (pixels[index] != color || scanout[index] != color) {
                cst_puts("GPU_DIRECT_RECT: ERROR: mirror/scanout mismatch at ");
                cst_putu64(column);
                cst_putc(',');
                cst_putu64(row);
                cst_puts("\r\n");
                return I915_GPU_LIB_ERR_DEVICE;
            }
        }
    }
    return I915_GPU_LIB_OK;
}

static int gpu_direct_rect_measure(
    const struct i915_gpu_draw_area *area, uint32_t width, uint32_t height,
    uint32_t color, uint32_t backend, uint64_t *elapsed)
{
    uint64_t started;
    int result;

    started = gpu_present_timestamp();
    if (backend == I915_GPU_LIB_BACKEND_CPU) {
        result = i915_gpu_lib_begin();
        if (result == I915_GPU_LIB_OK) {
            result = i915_gpu_lib_fill_rect(0, 0, width, height, color);
            i915_gpu_lib_end();
        }
        if (result == I915_GPU_LIB_OK)
            result = i915_gpu_lib_update_backend(
                I915_GPU_LIB_BACKEND_CPU);
    } else {
        result = i915_gpu_lib_fill_rect_gpu(0, 0, width, height, color);
    }
    *elapsed = gpu_present_timestamp() - started;
    if (result != I915_GPU_LIB_OK)
        return result;
    return gpu_direct_rect_check(area, i915_gpu_drv_framebuffer(),
        width, height, color);
}

static int gpu_direct_rect_run(const struct i915_gpu_draw_area *area,
                               uint32_t width, uint32_t height,
                               struct gpu_direct_rect_stats *stats)
{
    uint32_t backend, step;
    int result;

    memset(stats, 0, sizeof(*stats));
    stats->min_ticks[0] = UINT64_MAX;
    stats->min_ticks[1] = UINT64_MAX;

    for (step = 0U; step < GPU_DIRECT_RECT_WARMUPS; step++) {
        uint32_t color = I915_GPU_RGB((step * 31U + width) & 0xFFU,
            (step * 47U + height) & 0xFFU,
            (step * 73U + width + height) & 0xFFU);

        for (backend = I915_GPU_LIB_BACKEND_CPU;
             backend <= I915_GPU_LIB_BACKEND_GPU; backend++) {
            uint64_t elapsed;

            result = gpu_direct_rect_measure(area, width, height, color,
                backend, &elapsed);
            if (result != I915_GPU_LIB_OK)
                return result;
        }
    }

    for (step = 0U; step < GPU_DIRECT_RECT_SAMPLES; step++) {
        uint32_t first_backend = step & 1U ?
            I915_GPU_LIB_BACKEND_GPU : I915_GPU_LIB_BACKEND_CPU;
        uint32_t order;
        uint32_t color = I915_GPU_RGB((step * 13U + width) & 0xFFU,
            (step * 29U + height) & 0xFFU,
            (step * 47U + width + height) & 0xFFU);

        for (order = 0U; order < 2U; order++) {
            uint64_t elapsed;

            backend = first_backend ^ order;
            result = gpu_direct_rect_measure(area, width, height, color,
                backend, &elapsed);
            if (result != I915_GPU_LIB_OK)
                return result;
            stats->total_ticks[backend] += elapsed;
            if (elapsed < stats->min_ticks[backend])
                stats->min_ticks[backend] = elapsed;
            if (elapsed > stats->max_ticks[backend])
                stats->max_ticks[backend] = elapsed;
        }
    }
    return I915_GPU_LIB_OK;
}

static int gpu_test_direct_rect_benchmark(void)
{
    static const uint32_t square_sizes[] = {
        16U, 32U, 64U, 128U, 256U, 512U
    };
    static const uint32_t viewport_scales[] = { 50U, 75U, 100U };
    struct gpu_direct_rect_size sizes[GPU_DIRECT_RECT_SIZE_COUNT];
    struct i915_gpu_draw_area area;
    struct gpu_direct_rect_stats stats;
    uint32_t size_count = 0U, index, previous_winner = 0U;
    int have_previous_winner = 0;
    int crossover_found = 0;
    int result;

    if (i915_gpu_render_recovery_required) {
        cst_puts("GPU_DIRECT_RECT: SKIP: GPU recovery is required\r\n");
        return I915_GPU_LIB_ERR_STATE;
    }
    i915_gpu_drv_get_draw_area(&area);
    if (i915_gpu_drv_framebuffer() == NULL ||
        area.width < 16U || area.height < 16U ||
        area.stride < area.width * sizeof(uint32_t)) {
        cst_puts("GPU_DIRECT_RECT: ERROR: framebuffer is too small\r\n");
        return I915_GPU_LIB_ERR_UNSUPPORTED;
    }

    /* Complete any diagnostic damage before isolating each comparison. */
    result = i915_gpu_lib_update();
    if (result != I915_GPU_LIB_OK)
        return result;

    for (index = 0U;
         index < sizeof(square_sizes) / sizeof(square_sizes[0]); index++) {
        result = gpu_direct_rect_add_size(sizes, &size_count, &area,
            square_sizes[index], square_sizes[index]);
        if (result != I915_GPU_LIB_OK)
            return result;
    }
    for (index = 0U;
         index < sizeof(viewport_scales) / sizeof(viewport_scales[0]);
         index++) {
        uint32_t percent = viewport_scales[index];
        uint32_t width, height;

        if (percent == 100U) {
            width = area.width;
            height = area.height;
        } else {
            width = (uint32_t)(((uint64_t)area.width * percent) / 100U) &
                ~15U;
            height = (uint32_t)(((uint64_t)area.height * percent) / 100U) &
                ~15U;
        }
        result = gpu_direct_rect_add_size(sizes, &size_count, &area,
            width, height);
        if (result != I915_GPU_LIB_OK)
            return result;
    }
    result = gpu_direct_rect_add_size(sizes, &size_count, &area,
        GPU_DIRECT_RECT_MAX_WIDTH, GPU_DIRECT_RECT_MAX_HEIGHT);
    if (result != I915_GPU_LIB_OK)
        return result;
    for (index = 1U; index < size_count; index++) {
        struct gpu_direct_rect_size current = sizes[index];
        uint64_t current_area = (uint64_t)current.width * current.height;
        uint32_t position = index;

        while (position > 0U &&
            (uint64_t)sizes[position - 1U].width *
                sizes[position - 1U].height > current_area) {
            sizes[position] = sizes[position - 1U];
            position--;
        }
        sizes[position] = current;
    }

    cst_puts("GPU_DIRECT_RECT: CPU raster+present vs GPU color-BLT begin max_size=");
    cst_putu64(GPU_DIRECT_RECT_MAX_WIDTH);
    cst_putc('x');
    cst_putu64(GPU_DIRECT_RECT_MAX_HEIGHT);
    cst_puts("\r\n");
    for (index = 0U; index < size_count; index++) {
        uint64_t cpu_avg, gpu_avg;
        uint32_t winner;

        result = gpu_direct_rect_run(&area, sizes[index].width,
            sizes[index].height, &stats);
        if (result != I915_GPU_LIB_OK)
            return result;
        cpu_avg = stats.total_ticks[I915_GPU_LIB_BACKEND_CPU] /
            GPU_DIRECT_RECT_SAMPLES;
        gpu_avg = stats.total_ticks[I915_GPU_LIB_BACKEND_GPU] /
            GPU_DIRECT_RECT_SAMPLES;
        winner = cpu_avg <= gpu_avg ?
            I915_GPU_LIB_BACKEND_CPU : I915_GPU_LIB_BACKEND_GPU;

        cst_puts("GPU_DIRECT_RECT: size=");
        cst_putu64(sizes[index].width);
        cst_putc('x');
        cst_putu64(sizes[index].height);
        cst_puts(" CPU_total_avg=");
        cst_putu64(cpu_avg);
        cst_puts(" CPU_min/max=");
        cst_putu64(stats.min_ticks[I915_GPU_LIB_BACKEND_CPU]);
        cst_putc('/');
        cst_putu64(stats.max_ticks[I915_GPU_LIB_BACKEND_CPU]);
        cst_puts(" GPU_total_avg=");
        cst_putu64(gpu_avg);
        cst_puts(" GPU_min/max=");
        cst_putu64(stats.min_ticks[I915_GPU_LIB_BACKEND_GPU]);
        cst_putc('/');
        cst_putu64(stats.max_ticks[I915_GPU_LIB_BACKEND_GPU]);
        cst_puts(" samples=");
        cst_putu64(GPU_DIRECT_RECT_SAMPLES);
        cst_putc('/');
        cst_putu64(GPU_DIRECT_RECT_SAMPLES);
        cst_puts(" faster=");
        cst_puts(winner == I915_GPU_LIB_BACKEND_CPU ? "CPU" : "GPU");
        cst_puts("\r\n");

        if (have_previous_winner &&
            previous_winner == I915_GPU_LIB_BACKEND_CPU &&
            winner == I915_GPU_LIB_BACKEND_GPU &&
            !crossover_found) {
            crossover_found = 1;
            cst_puts("GPU_DIRECT_RECT: CPU_TO_GPU_CROSSOVER at ");
            cst_putu64(sizes[index].width);
            cst_putc('x');
            cst_putu64(sizes[index].height);
            cst_puts("\r\n");
        } else if (!have_previous_winner &&
            winner == I915_GPU_LIB_BACKEND_GPU) {
            cst_puts("GPU_DIRECT_RECT: GPU faster at smallest tested size\r\n");
        }
        previous_winner = winner;
        have_previous_winner = 1;
    }
    if (!crossover_found)
        cst_puts("GPU_DIRECT_RECT: NO CPU_TO_GPU_CROSSOVER in tested sizes\r\n");
    cst_puts("GPU_DIRECT_RECT: benchmark complete\r\n");
    return I915_GPU_LIB_OK;
}

#undef GPU_DIRECT_RECT_SAMPLES
#undef GPU_DIRECT_RECT_WARMUPS
#undef GPU_DIRECT_RECT_SIZE_COUNT
#undef GPU_DIRECT_RECT_MAX_WIDTH
#undef GPU_DIRECT_RECT_MAX_HEIGHT
