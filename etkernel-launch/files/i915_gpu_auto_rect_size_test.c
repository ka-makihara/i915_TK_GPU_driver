/*
 * Real-hardware AUTO evaluation across increasing dirty rectangle sizes.
 *
 * Included by acrn_gpu_direct_test.c after the GPU library and diagnostics.
 */

#define GPU_RECT_SIZE_UPDATES 128U
#define GPU_RECT_SIZE_COUNT   9U

struct gpu_rect_size_spec {
    uint32_t width;
    uint32_t height;
};

struct gpu_rect_size_result {
    uint32_t width;
    uint32_t height;
    uint64_t dirty_pixels;
    uint64_t total_ticks[2];
    uint32_t samples[2];
};

static int gpu_rect_size_add(struct gpu_rect_size_spec *sizes,
                             uint32_t *count,
                             const struct i915_gpu_draw_area *area,
                             uint32_t width, uint32_t height)
{
    uint32_t index;

    if (width < 16U || height < 16U ||
        width > area->width || height > area->height)
        return I915_GPU_LIB_OK;
    for (index = 0U; index < *count; index++) {
        if (sizes[index].width == width && sizes[index].height == height)
            return I915_GPU_LIB_OK;
    }
    if (*count >= GPU_RECT_SIZE_COUNT)
        return I915_GPU_LIB_ERR_STATE;
    sizes[*count].width = width;
    sizes[*count].height = height;
    (*count)++;
    return I915_GPU_LIB_OK;
}

static int gpu_rect_size_check_pixels(const struct i915_gpu_draw_area *area,
                                      const uint32_t *pixels,
                                      uint32_t x, uint32_t y,
                                      uint32_t width, uint32_t height)
{
    volatile uint32_t *scanout = (volatile uint32_t *)(gpu_device.bar2_virt +
        gpu_surface_offsets[gpu_front_buffer]);
    uint32_t row;

    for (row = y; row < y + height; row++) {
        uint32_t column;

        for (column = x; column < x + width; column++) {
            uint32_t pixel = row * (area->stride / sizeof(uint32_t)) + column;

            if (scanout[pixel] != pixels[pixel]) {
                cst_puts("GPU_RECT_SIZE: ERROR: pixel mismatch at ");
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

static int gpu_rect_size_run(const struct i915_gpu_draw_area *area,
                             uint32_t width, uint32_t height,
                             struct gpu_rect_size_result *result)
{
    uint32_t verified_backends = 0U;
    uint32_t warmup;
    uint32_t step;

    memset(result, 0, sizeof(*result));
    result->width = width;
    result->height = height;

    /*
     * Both scanout surfaces can retain dirty tiles from the previous size.
     * Repeatedly present this rectangle until those stale extents are gone,
     * then reset AUTO learning so warm-up updates do not affect the result.
     */
    for (warmup = 0U; warmup < 4U; warmup++) {
        uint32_t color = I915_GPU_RGB((warmup * 13U + width) & 0xFFU,
            (warmup * 29U + height) & 0xFFU,
            (warmup * 47U + width + height) & 0xFFU);
        int draw_result = i915_gpu_lib_begin();

        if (draw_result != I915_GPU_LIB_OK)
            return draw_result;
        draw_result = i915_gpu_lib_fill_rect(0, 0, width, height, color);
        i915_gpu_lib_end();
        if (draw_result != I915_GPU_LIB_OK)
            return draw_result;
        draw_result = i915_gpu_lib_update();
        if (draw_result != I915_GPU_LIB_OK)
            return draw_result;
    }
    if (i915_gpu_drv_lock() != 0)
        return I915_GPU_LIB_ERR_LOCK;
    gpu_lib_reset_backend_measurements();
    i915_gpu_drv_unlock();

    for (step = 0U; step < GPU_RECT_SIZE_UPDATES; step++) {
        uint32_t color = I915_GPU_RGB((step * 13U + width) & 0xFFU,
            (step * 29U + height) & 0xFFU,
            (step * 47U + width + height) & 0xFFU);
        uint64_t dirty_pixels, started, elapsed;
        uint32_t bucket, cpu_before, gpu_before, expected_backend;
        uint32_t cpu_delta, gpu_delta, backend;
        uint32_t next_update;
        int draw_result;

        draw_result = i915_gpu_lib_begin();
        if (draw_result != I915_GPU_LIB_OK)
            return draw_result;
        draw_result = i915_gpu_lib_fill_rect(0, 0, width, height, color);
        i915_gpu_lib_end();
        if (draw_result != I915_GPU_LIB_OK)
            return draw_result;

        draw_result = gpu_lib_get_dirty_pixel_count(&dirty_pixels);
        if (draw_result != I915_GPU_LIB_OK || dirty_pixels == 0U) {
            cst_puts("GPU_RECT_SIZE: ERROR: update has no dirty pixels\r\n");
            return I915_GPU_LIB_ERR_STATE;
        }
        if (result->dirty_pixels == 0U)
            result->dirty_pixels = dirty_pixels;
        else if (result->dirty_pixels != dirty_pixels) {
            cst_puts("GPU_RECT_SIZE: ERROR: dirty area changed between samples expected=");
            cst_putu64(result->dirty_pixels);
            cst_puts(" actual=");
            cst_putu64(dirty_pixels);
            cst_puts("\r\n");
            return I915_GPU_LIB_ERR_DEVICE;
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
        draw_result = i915_gpu_lib_update();
        elapsed = gpu_present_timestamp() - started;
        if (draw_result != I915_GPU_LIB_OK)
            return draw_result;

        cpu_delta = gpu_lib_backend_samples[0][bucket] - cpu_before;
        gpu_delta = gpu_lib_backend_samples[1][bucket] - gpu_before;
        if (cpu_delta == 1U && gpu_delta == 0U) {
            backend = I915_GPU_LIB_BACKEND_CPU;
        } else if (cpu_delta == 0U && gpu_delta == 1U) {
            backend = I915_GPU_LIB_BACKEND_GPU;
        } else {
            cst_puts("GPU_RECT_SIZE: ERROR: backend sample accounting changed\r\n");
            return I915_GPU_LIB_ERR_DEVICE;
        }
        if (backend != expected_backend) {
            cst_puts("GPU_RECT_SIZE: ERROR: AUTO backend differed from expected\r\n");
            return I915_GPU_LIB_ERR_DEVICE;
        }

        result->total_ticks[backend] += elapsed;
        result->samples[backend]++;
        if ((verified_backends & (1U << backend)) == 0U) {
            draw_result = gpu_rect_size_check_pixels(area,
                i915_gpu_drv_framebuffer(), 0U, 0U, width, height);
            if (draw_result != I915_GPU_LIB_OK)
                return draw_result;
            verified_backends |= 1U << backend;
        }
    }

    if (result->samples[I915_GPU_LIB_BACKEND_CPU] == 0U ||
        result->samples[I915_GPU_LIB_BACKEND_GPU] == 0U) {
        cst_puts("GPU_RECT_SIZE: ERROR: both backends were not measured\r\n");
        return I915_GPU_LIB_ERR_DEVICE;
    }
    return I915_GPU_LIB_OK;
}

static int gpu_test_auto_rect_sizes(void)
{
    static const uint32_t square_sizes[] = {
        16U, 32U, 64U, 128U, 256U, 512U
    };
    static const uint32_t viewport_scales[] = { 50U, 75U, 100U };
    struct gpu_rect_size_spec sizes[GPU_RECT_SIZE_COUNT];
    struct gpu_rect_size_result results[GPU_RECT_SIZE_COUNT];
    struct i915_gpu_draw_area area;
    uint32_t *pixels;
    uint32_t size_count = 0U, index, previous_winner = 0U;
    uint32_t previous_auto_winner = 0U;
    int have_previous_winner = 0;
    int measured_crossover_found = 0;
    int have_previous_auto_winner = 0;
    int auto_crossover_found = 0;
    int result;

    if (i915_gpu_render_recovery_required) {
        cst_puts("GPU_RECT_SIZE: SKIP: GPU recovery is required\r\n");
        return I915_GPU_LIB_ERR_STATE;
    }
    i915_gpu_drv_get_draw_area(&area);
    pixels = i915_gpu_drv_framebuffer();
    if (pixels == NULL || area.width < 16U || area.height < 16U ||
        area.stride < area.width * sizeof(uint32_t)) {
        cst_puts("GPU_RECT_SIZE: ERROR: framebuffer is too small\r\n");
        return I915_GPU_LIB_ERR_UNSUPPORTED;
    }

    /* Flush earlier diagnostics before isolating this size sweep. */
    result = i915_gpu_lib_update();
    if (result != I915_GPU_LIB_OK)
        return result;
    result = i915_gpu_drv_lock();
    if (result != 0)
        return I915_GPU_LIB_ERR_LOCK;
    gpu_lib_reset_backend_measurements();
    i915_gpu_drv_unlock();

    cst_puts("GPU_RECT_SIZE: real-device rectangle-size evaluation begin\r\n");
    for (index = 0U;
         index < sizeof(square_sizes) / sizeof(square_sizes[0]); index++) {
        uint32_t side = square_sizes[index];

        result = gpu_rect_size_add(sizes, &size_count, &area, side, side);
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
        result = gpu_rect_size_add(sizes, &size_count, &area, width, height);
        if (result != I915_GPU_LIB_OK)
            return result;
    }
    if (size_count == 0U)
        return I915_GPU_LIB_ERR_UNSUPPORTED;

    for (index = 1U; index < size_count; index++) {
        struct gpu_rect_size_spec current = sizes[index];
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

    for (index = 0U; index < size_count; index++) {
        result = gpu_rect_size_run(&area, sizes[index].width,
            sizes[index].height, &results[index]);
        if (result != I915_GPU_LIB_OK)
            return result;
    }

    for (index = 0U; index < size_count; index++) {
        struct gpu_rect_size_result *sample = &results[index];
        uint64_t cpu_avg = sample->total_ticks[I915_GPU_LIB_BACKEND_CPU] /
            sample->samples[I915_GPU_LIB_BACKEND_CPU];
        uint64_t gpu_avg = sample->total_ticks[I915_GPU_LIB_BACKEND_GPU] /
            sample->samples[I915_GPU_LIB_BACKEND_GPU];
        uint32_t winner = cpu_avg <= gpu_avg ?
            I915_GPU_LIB_BACKEND_CPU : I915_GPU_LIB_BACKEND_GPU;
        uint32_t auto_winner =
            sample->samples[I915_GPU_LIB_BACKEND_GPU] >
            sample->samples[I915_GPU_LIB_BACKEND_CPU] ?
            I915_GPU_LIB_BACKEND_GPU : I915_GPU_LIB_BACKEND_CPU;

        cst_puts("GPU_RECT_SIZE: size=");
        cst_putu64(sample->width);
        cst_putc('x');
        cst_putu64(sample->height);
        cst_puts(" dirty_pixels=");
        cst_putu64(sample->dirty_pixels);
        cst_puts(" CPU_avg_ticks=");
        cst_putu64(cpu_avg);
        cst_puts(" GPU_avg_ticks=");
        cst_putu64(gpu_avg);
        cst_puts(" samples=");
        cst_putu64(sample->samples[I915_GPU_LIB_BACKEND_CPU]);
        cst_putc('/');
        cst_putu64(sample->samples[I915_GPU_LIB_BACKEND_GPU]);
        cst_puts(" measured_faster=");
        cst_puts(winner == I915_GPU_LIB_BACKEND_CPU ? "CPU" : "GPU");
        cst_puts(" AUTO_selected=");
        cst_puts(auto_winner == I915_GPU_LIB_BACKEND_CPU ? "CPU" : "GPU");
        cst_puts("\r\n");

        if (have_previous_winner &&
            previous_winner == I915_GPU_LIB_BACKEND_CPU &&
            winner == I915_GPU_LIB_BACKEND_GPU &&
            !measured_crossover_found) {
            measured_crossover_found = 1;
            cst_puts("GPU_RECT_SIZE: MEASURED_CROSSOVER at ");
            cst_putu64(sample->width);
            cst_putc('x');
            cst_putu64(sample->height);
            cst_puts(" (dirty_pixels=");
            cst_putu64(sample->dirty_pixels);
            cst_puts(")\r\n");
        } else if (!have_previous_winner &&
            winner == I915_GPU_LIB_BACKEND_GPU) {
            cst_puts("GPU_RECT_SIZE: GPU already faster at smallest size\r\n");
        }
        if (have_previous_auto_winner &&
            previous_auto_winner == I915_GPU_LIB_BACKEND_CPU &&
            auto_winner == I915_GPU_LIB_BACKEND_GPU &&
            !auto_crossover_found) {
            auto_crossover_found = 1;
            cst_puts("GPU_RECT_SIZE: AUTO_CROSSOVER at ");
            cst_putu64(sample->width);
            cst_putc('x');
            cst_putu64(sample->height);
            cst_puts(" (AUTO selected GPU more often)\r\n");
        } else if (!have_previous_auto_winner &&
            auto_winner == I915_GPU_LIB_BACKEND_GPU) {
            cst_puts("GPU_RECT_SIZE: AUTO selects GPU at smallest size\r\n");
        }
        previous_winner = winner;
        have_previous_winner = 1;
        previous_auto_winner = auto_winner;
        have_previous_auto_winner = 1;
    }

    if (measured_crossover_found) {
        cst_puts("GPU_RECT_SIZE: crossover detected in tested sizes\r\n");
    } else {
        cst_puts("GPU_RECT_SIZE: NO CPU_TO_GPU CROSSOVER in tested sizes\r\n");
    }
    if (!auto_crossover_found)
        cst_puts("GPU_RECT_SIZE: NO AUTO CPU_TO_GPU CROSSOVER in tested sizes\r\n");
    return I915_GPU_LIB_OK;
}

#undef GPU_RECT_SIZE_UPDATES
#undef GPU_RECT_SIZE_COUNT
