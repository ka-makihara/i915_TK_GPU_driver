/*
 * i915_gpu_lib.c - drawing library on top of i915_gpu_drv
 *
 * Build: compiled in the same translation unit as i915_gpu_drv.c (include
 * this file after it). Text rendering uses FreeType.
 */

#include <stdint.h>
#include <limits.h>

#include "i915_gpu_lib.h"
#include "i915_gpu_engine.h"

#include <ft2build.h>
#include FT_FREETYPE_H
#include FT_SYNTHESIS_H

#define GPU_LIB_DEFAULT_FONT_SIZE 24U
#define GPU_LIB_MAX_RADIUS        4096U
#define GPU_LIB_AUTO_BUCKET_COUNT 22U

static int gpu_lib_ready;
static i915_gpu_color_t gpu_lib_background;
static FT_Library gpu_lib_ft;
static uint32_t gpu_lib_ft_users;
static struct i915_gpu_font gpu_lib_font;
static int gpu_lib_font_valid;
static uint64_t gpu_lib_backend_ticks[2][GPU_LIB_AUTO_BUCKET_COUNT];
static uint32_t gpu_lib_backend_samples[2][GPU_LIB_AUTO_BUCKET_COUNT];
static uint32_t gpu_lib_auto_updates;

static uint64_t gpu_lib_rdtsc(void)
{
    uint32_t lo, hi;

    __asm__ volatile("mfence\n\tlfence\n\trdtsc\n\tlfence"
                     : "=a"(lo), "=d"(hi) : : "memory");
    return ((uint64_t)hi << 32) | lo;
}

static uint32_t gpu_lib_auto_bucket(uint64_t pixels)
{
    uint32_t bucket = 0U;

    while (pixels > 1U && bucket + 1U < GPU_LIB_AUTO_BUCKET_COUNT) {
        pixels >>= 1;
        bucket++;
    }
    return bucket;
}

static void gpu_lib_record_backend(enum i915_gpu_lib_render_backend backend,
                                   uint64_t ticks, uint64_t pixels)
{
    uint32_t index = backend == I915_GPU_LIB_BACKEND_GPU ? 1U : 0U;
    uint32_t bucket;

    if (pixels == 0U || ticks == 0U)
        return;
    bucket = gpu_lib_auto_bucket(pixels);
    if (gpu_lib_backend_samples[index][bucket] == 0U) {
        gpu_lib_backend_ticks[index][bucket] = ticks;
    } else {
        uint64_t previous = gpu_lib_backend_ticks[index][bucket];

        gpu_lib_backend_ticks[index][bucket] =
            previous - previous / 4U + ticks / 4U;
    }
    if (gpu_lib_backend_samples[index][bucket] != UINT32_MAX)
        gpu_lib_backend_samples[index][bucket]++;
}

static enum i915_gpu_lib_render_backend
gpu_lib_select_auto_backend(uint64_t pixels)
{
    uint32_t bucket = gpu_lib_auto_bucket(pixels);
    uint32_t cpu_samples = gpu_lib_backend_samples[0][bucket];
    uint32_t gpu_samples = gpu_lib_backend_samples[1][bucket];

    gpu_lib_auto_updates++;
    if (cpu_samples < 2U || gpu_samples < 2U) {
        return cpu_samples <= gpu_samples ? I915_GPU_LIB_BACKEND_CPU :
            I915_GPU_LIB_BACKEND_GPU;
    }
    if ((gpu_lib_auto_updates & 15U) == 0U) {
        return gpu_lib_backend_ticks[0][bucket] <=
            gpu_lib_backend_ticks[1][bucket] ? I915_GPU_LIB_BACKEND_GPU :
            I915_GPU_LIB_BACKEND_CPU;
    }
    return gpu_lib_backend_ticks[0][bucket] <=
        gpu_lib_backend_ticks[1][bucket] ? I915_GPU_LIB_BACKEND_CPU :
        I915_GPU_LIB_BACKEND_GPU;
}

static void gpu_lib_reset_backend_measurements(void)
{
    uint32_t bucket;

    for (bucket = 0U; bucket < GPU_LIB_AUTO_BUCKET_COUNT; bucket++) {
        gpu_lib_backend_ticks[0][bucket] = 0U;
        gpu_lib_backend_ticks[1][bucket] = 0U;
        gpu_lib_backend_samples[0][bucket] = 0U;
        gpu_lib_backend_samples[1][bucket] = 0U;
    }
    gpu_lib_auto_updates = 0U;
}

/* ---- Helpers --------------------------------------------------------- */

static int gpu_lib_draw_result(int result)
{
    if (result == 0) {
        return I915_GPU_LIB_OK;
    }
    return result == I915_GPU_ERR_LOCK ?
        I915_GPU_LIB_ERR_LOCK : I915_GPU_LIB_ERR_PARAM;
}

static int gpu_lib_present_result(int result)
{
    switch (result) {
    case 0:
        return I915_GPU_LIB_OK;
    case -1:
        return I915_GPU_LIB_ERR_STATE;
    case -2:
        return I915_GPU_LIB_ERR_TIMEOUT;
    case I915_GPU_ERR_LOCK:
        return I915_GPU_LIB_ERR_LOCK;
    default:
        return I915_GPU_LIB_ERR_DEVICE;
    }
}

static int gpu_lib_get_dirty_pixel_count(uint64_t *pixels)
{
    uint32_t count, index;
    uint64_t total = 0U;
    int result;

    if (pixels == NULL)
        return I915_GPU_LIB_ERR_PARAM;
    result = i915_gpu_drv_lock();
    if (result != 0)
        return I915_GPU_LIB_ERR_LOCK;
    result = i915_gpu_drv_get_dirty_rect_count(&count);
    if (result != 0) {
        result = gpu_lib_present_result(result);
        goto unlock;
    }
    for (index = 0U; index < count; index++) {
        struct i915_gpu_dirty_rect rect;

        result = i915_gpu_drv_get_dirty_rect_at(index, &rect);
        if (result != 0) {
            result = gpu_lib_present_result(result);
            goto unlock;
        }
        total += (uint64_t)rect.width * rect.height;
    }
    *pixels = total;
    result = I915_GPU_LIB_OK;
unlock:
    i915_gpu_drv_unlock();
    return result;
}

static int gpu_lib_mode_result(int result)
{
    if (result == 0) {
        return I915_GPU_LIB_OK;
    }
    return result == I915_GPU_ERR_LOCK ?
        I915_GPU_LIB_ERR_LOCK : I915_GPU_LIB_ERR_DEVICE;
}

static void gpu_lib_screen(uint32_t *width, uint32_t *height)
{
    struct i915_gpu_draw_area area;

    area.width = 0U;
    area.height = 0U;
    if (gpu_lib_ready) {
        i915_gpu_drv_get_draw_area(&area);
    }
    *width = area.width;
    *height = area.height;
}

static uint32_t gpu_lib_isqrt(uint64_t value)
{
    uint64_t result = 0U;
    uint64_t bit = (uint64_t)1U << 62;

    while (bit > value) {
        bit >>= 2;
    }
    while (bit != 0U) {
        if (value >= result + bit) {
            value -= result + bit;
            result = (result >> 1) + bit;
        } else {
            result >>= 1;
        }
        bit >>= 2;
    }
    return (uint32_t)result;
}

/* Fills [x0, x1] on row y with signed coordinates; clipped by the driver. */
static int gpu_lib_span(int64_t x0, int64_t x1, int64_t y,
                        i915_gpu_color_t color, uint32_t screen_width,
                        uint32_t screen_height)
{
    if (x0 > x1) {
        int64_t swap = x0;

        x0 = x1;
        x1 = swap;
    }
    if (y < 0 || y >= (int64_t)screen_height || x1 < 0 ||
        x0 >= (int64_t)screen_width) {
        return 0;
    }
    if (x0 < 0) {
        x0 = 0;
    }
    if (x1 >= (int64_t)screen_width) {
        x1 = (int64_t)screen_width - 1;
    }
    return i915_gpu_drv_fill_rect((uint32_t)x0, (uint32_t)y,
        (uint32_t)(x1 - x0 + 1), 1U, color);
}

/* ---- 1. Initialization and resolution -------------------------------- */

void i915_gpu_lib_default_config(struct i915_gpu_lib_config *config)
{
    if (config == NULL) {
        return;
    }
    config->log_fn = NULL;
    config->width = 0U;
    config->height = 0U;
    config->refresh_hz = 0U;
    config->background = I915_GPU_COLOR_BLACK;
    config->font_data = NULL;
    config->font_data_size = 0U;
    config->font_pixel_size = 0U;
}

int i915_gpu_lib_is_ready(void)
{
    return gpu_lib_ready;
}

uint32_t i915_gpu_lib_get_mode_count(void)
{
    return i915_gpu_drv_get_supported_mode_count();
}

int i915_gpu_lib_get_mode(uint32_t index, struct i915_gpu_mode_info *mode)
{
    return i915_gpu_drv_get_supported_mode(index, mode) == 0 ?
        I915_GPU_LIB_OK : I915_GPU_LIB_ERR_PARAM;
}

int i915_gpu_lib_find_mode(uint32_t width, uint32_t height,
                           uint32_t refresh_hz,
                           struct i915_gpu_mode_info *mode)
{
    uint32_t count = i915_gpu_drv_get_supported_mode_count();
    uint32_t index;

    if (mode == NULL || width == 0U || height == 0U) {
        return I915_GPU_LIB_ERR_PARAM;
    }
    for (index = 0U; index < count; index++) {
        struct i915_gpu_mode_info candidate;

        if (i915_gpu_drv_get_supported_mode(index, &candidate) == 0 &&
            candidate.width == width && candidate.height == height &&
            (refresh_hz == 0U || candidate.refresh_hz == refresh_hz)) {
            *mode = candidate;
            return I915_GPU_LIB_OK;
        }
    }
    return I915_GPU_LIB_ERR_UNSUPPORTED;
}

int i915_gpu_lib_get_current_mode(struct i915_gpu_mode_info *mode)
{
    if (mode == NULL) {
        return I915_GPU_LIB_ERR_PARAM;
    }
    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    i915_gpu_drv_get_display_mode(mode);
    return I915_GPU_LIB_OK;
}

int i915_gpu_lib_get_preferred_mode(struct i915_gpu_mode_info *mode)
{
    struct i915_gpu_status status;
    uint32_t count = i915_gpu_drv_get_supported_mode_count();
    uint32_t index;

    if (mode == NULL) {
        return I915_GPU_LIB_ERR_PARAM;
    }
    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    i915_gpu_drv_get_status(&status);
    if (!status.edid_valid || status.edid_preferred_mode == UINT32_MAX) {
        return I915_GPU_LIB_ERR_UNSUPPORTED;
    }
    for (index = 0U; index < count; index++) {
        struct i915_gpu_mode_info candidate;

        if (i915_gpu_drv_get_supported_mode(index, &candidate) == 0 &&
            (uint32_t)candidate.mode == status.edid_preferred_mode) {
            *mode = candidate;
            return I915_GPU_LIB_OK;
        }
    }
    return I915_GPU_LIB_ERR_UNSUPPORTED;
}

uint32_t i915_gpu_lib_width(void)
{
    uint32_t width;
    uint32_t height;

    gpu_lib_screen(&width, &height);
    return width;
}

uint32_t i915_gpu_lib_height(void)
{
    uint32_t width;
    uint32_t height;

    gpu_lib_screen(&width, &height);
    return height;
}

/* Makes the whole mode drawable, clears it, and presents it. */
static int gpu_lib_reset_screen(void)
{
    struct i915_gpu_mode_info mode;
    int result;

    i915_gpu_drv_get_display_mode(&mode);
    result = i915_gpu_drv_set_draw_area(mode.width, mode.height);
    if (result != 0) {
        return gpu_lib_mode_result(result);
    }
    i915_gpu_drv_reset_clip_rect();
    i915_gpu_drv_clear(gpu_lib_background);
    return gpu_lib_present_result(i915_gpu_drv_present());
}

int i915_gpu_lib_set_mode(enum i915_gpu_display_mode mode)
{
    struct i915_gpu_mode_info info;
    int result;

    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    result = i915_gpu_drv_lock();
    if (result != 0) {
        return I915_GPU_LIB_ERR_LOCK;
    }
    i915_gpu_drv_get_display_mode(&info);
    if (info.mode != mode) {
        result = i915_gpu_drv_modeset(mode);
        if (result == -2) {
            i915_gpu_drv_unlock();
            return I915_GPU_LIB_ERR_UNSUPPORTED;
        }
        if (result == -1) {
            i915_gpu_drv_unlock();
            return I915_GPU_LIB_ERR_STATE;
        }
        if (result != 0) {
            i915_gpu_drv_unlock();
            return gpu_lib_mode_result(result);
        }
    }
    result = gpu_lib_reset_screen();
    i915_gpu_drv_unlock();
    return result;
}

int i915_gpu_lib_set_resolution(uint32_t width, uint32_t height,
                                uint32_t refresh_hz)
{
    struct i915_gpu_mode_info mode;
    int result = i915_gpu_lib_find_mode(width, height, refresh_hz, &mode);

    if (result != I915_GPU_LIB_OK) {
        return result;
    }
    return i915_gpu_lib_set_mode(mode.mode);
}

int i915_gpu_lib_init(const struct i915_gpu_lib_config *config)
{
    struct i915_gpu_lib_config defaults;
    int result;

    if (gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    if (config == NULL) {
        i915_gpu_lib_default_config(&defaults);
        config = &defaults;
    }
    if (config->font_data != NULL && config->font_data_size == 0U) {
        return I915_GPU_LIB_ERR_PARAM;
    }

    gpu_lib_reset_backend_measurements();
    i915_gpu_drv_set_log(config->log_fn);
    if (i915_gpu_drv_init() != 0) {
        return I915_GPU_LIB_ERR_DEVICE;
    }

    if (config->width == 0U) {
        result = i915_gpu_drv_set_display_mode_auto() == 0 ?
            I915_GPU_LIB_OK : I915_GPU_LIB_ERR_DEVICE;
    } else {
        struct i915_gpu_mode_info mode;

        result = i915_gpu_lib_find_mode(config->width, config->height,
                                        config->refresh_hz, &mode);
        if (result == I915_GPU_LIB_OK &&
            i915_gpu_drv_set_display_mode(mode.mode) != 0) {
            result = I915_GPU_LIB_ERR_DEVICE;
        }
    }
    if (result != I915_GPU_LIB_OK) {
        (void)i915_gpu_drv_shutdown();
        return result;
    }

    gpu_lib_background = config->background;
    /* Start scanout from a cleared framebuffer instead of stale memory. */
    i915_gpu_drv_reset_clip_rect();
    i915_gpu_drv_clear(gpu_lib_background);
    if (i915_gpu_drv_start() != 0) {
        (void)i915_gpu_drv_shutdown();
        return I915_GPU_LIB_ERR_DEVICE;
    }
    gpu_lib_ready = 1;

    result = gpu_lib_reset_screen();
    if (result == I915_GPU_LIB_OK && config->font_data != NULL) {
        result = i915_gpu_lib_font_open(&gpu_lib_font, config->font_data,
            config->font_data_size,
            config->font_pixel_size != 0U ?
                config->font_pixel_size : GPU_LIB_DEFAULT_FONT_SIZE);
        gpu_lib_font_valid = (result == I915_GPU_LIB_OK);
    }
    if (result != I915_GPU_LIB_OK) {
        (void)i915_gpu_lib_shutdown();
    }
    return result;
}

int i915_gpu_lib_shutdown(void)
{
    int result;

    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    result = i915_gpu_drv_lock();
    if (result != 0)
        return I915_GPU_LIB_ERR_LOCK;
    result = i915_gpu_drv_check_lifecycle(I915_GPU_LIFECYCLE_SHUTDOWN);
    if (result != 0) {
        i915_gpu_drv_unlock();
        return I915_GPU_LIB_ERR_DEVICE;
    }
    if (gpu_lib_font_valid) {
        (void)i915_gpu_lib_font_close(&gpu_lib_font);
        gpu_lib_font_valid = 0;
    }
    result = i915_gpu_drv_shutdown();
    if (result != 0) {
        /* Driver keeps its resources so shutdown can be retried. */
        i915_gpu_drv_unlock();
        return I915_GPU_LIB_ERR_DEVICE;
    }
    gpu_lib_ready = 0;
    i915_gpu_drv_unlock();
    return I915_GPU_LIB_OK;
}

/* ---- 2. Shapes ------------------------------------------------------- */

int i915_gpu_lib_begin(void)
{
    return i915_gpu_drv_lock() == 0 ?
        I915_GPU_LIB_OK : I915_GPU_LIB_ERR_LOCK;
}

void i915_gpu_lib_end(void)
{
    i915_gpu_drv_unlock();
}

int i915_gpu_lib_set_clip(int32_t x, int32_t y,
                          uint32_t width, uint32_t height)
{
    int64_t left = x;
    int64_t top = y;
    int64_t right = (int64_t)x + width;
    int64_t bottom = (int64_t)y + height;

    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    if (left < 0) {
        left = 0;
    }
    if (top < 0) {
        top = 0;
    }
    if (right <= left || bottom <= top) {
        return I915_GPU_LIB_ERR_PARAM;
    }
    return gpu_lib_draw_result(i915_gpu_drv_set_clip_rect(
        (uint32_t)left, (uint32_t)top,
        (uint32_t)(right - left), (uint32_t)(bottom - top)));
}

void i915_gpu_lib_reset_clip(void)
{
    if (gpu_lib_ready) {
        i915_gpu_drv_reset_clip_rect();
    }
}

int i915_gpu_lib_clear(i915_gpu_color_t color)
{
    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    i915_gpu_drv_clear(color);
    return I915_GPU_LIB_OK;
}

int i915_gpu_lib_draw_pixel(int32_t x, int32_t y, i915_gpu_color_t color)
{
    uint32_t width;
    uint32_t height;

    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    gpu_lib_screen(&width, &height);
    if (x < 0 || y < 0 || (uint32_t)x >= width || (uint32_t)y >= height) {
        return I915_GPU_LIB_OK;
    }
    return gpu_lib_draw_result(
        i915_gpu_drv_put_pixel((uint32_t)x, (uint32_t)y, color));
}

int i915_gpu_lib_draw_line(int32_t x0, int32_t y0, int32_t x1, int32_t y1,
                           i915_gpu_color_t color)
{
    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    return gpu_lib_draw_result(i915_gpu_drv_draw_line(x0, y0, x1, y1, color));
}

int i915_gpu_lib_draw_rect(int32_t x, int32_t y, uint32_t width,
                           uint32_t height, i915_gpu_color_t color)
{
    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    return gpu_lib_draw_result(
        i915_gpu_drv_draw_rect(x, y, width, height, color));
}

int i915_gpu_lib_fill_rect(int32_t x, int32_t y, uint32_t width,
                           uint32_t height, i915_gpu_color_t color)
{
    uint32_t screen_width;
    uint32_t screen_height;
    int64_t left = x;
    int64_t top = y;
    int64_t right = (int64_t)x + width;
    int64_t bottom = (int64_t)y + height;

    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    if (width == 0U || height == 0U) {
        return I915_GPU_LIB_ERR_PARAM;
    }
    gpu_lib_screen(&screen_width, &screen_height);
    if (left < 0) {
        left = 0;
    }
    if (top < 0) {
        top = 0;
    }
    if (right > (int64_t)screen_width) {
        right = screen_width;
    }
    if (bottom > (int64_t)screen_height) {
        bottom = screen_height;
    }
    if (right <= left || bottom <= top) {
        return I915_GPU_LIB_OK;
    }
    return gpu_lib_draw_result(i915_gpu_drv_fill_rect(
        (uint32_t)left, (uint32_t)top,
        (uint32_t)(right - left), (uint32_t)(bottom - top), color));
}

int i915_gpu_lib_fill_rect_gpu(int32_t x, int32_t y, uint32_t width,
                               uint32_t height, i915_gpu_color_t color)
{
    struct i915_gpu_draw_area area;
    struct i915_gpu_clip_rect clip;
    struct i915_gpu_dirty_rect dirty;
    uint32_t *pixels;
    int64_t left = x, top = y, right = (int64_t)x + width;
    int64_t bottom = (int64_t)y + height;
    uint64_t source_offset, available_bytes, required_bytes, started, elapsed;
    int result;

    if (!gpu_lib_ready)
        return I915_GPU_LIB_ERR_STATE;
    if (width == 0U || height == 0U)
        return I915_GPU_LIB_ERR_PARAM;
    result = i915_gpu_drv_lock();
    if (result != 0)
        return I915_GPU_LIB_ERR_LOCK;
    i915_gpu_drv_get_draw_area(&area);
    result = i915_gpu_drv_get_clip_rect(&clip);
    if (result != 0) {
        result = gpu_lib_draw_result(result);
        goto unlock;
    }
    if (left < (int64_t)clip.x)
        left = clip.x;
    if (top < (int64_t)clip.y)
        top = clip.y;
    if (right > (int64_t)clip.x + clip.width)
        right = (int64_t)clip.x + clip.width;
    if (bottom > (int64_t)clip.y + clip.height)
        bottom = (int64_t)clip.y + clip.height;
    if (left < 0)
        left = 0;
    if (top < 0)
        top = 0;
    if (right > area.width)
        right = area.width;
    if (bottom > area.height)
        bottom = area.height;
    if (right <= left || bottom <= top) {
        result = I915_GPU_LIB_OK;
        goto unlock;
    }
    result = i915_gpu_lib_fill_rect(x, y, width, height, color);
    if (result != I915_GPU_LIB_OK)
        goto unlock;
    result = i915_gpu_drv_get_dirty_rect(&dirty);
    if (result != 0) {
        result = gpu_lib_draw_result(result);
        goto unlock;
    }
    if (dirty.width == 0U || dirty.height == 0U) {
        result = I915_GPU_LIB_ERR_STATE;
        goto unlock;
    }
    pixels = i915_gpu_drv_framebuffer();
    if (pixels == NULL || area.stride < area.width * 4U) {
        result = I915_GPU_LIB_ERR_STATE;
        goto unlock;
    }
    source_offset = (uint64_t)dirty.y * area.stride +
        (uint64_t)dirty.x * sizeof(*pixels);
    available_bytes = (uint64_t)area.height * area.stride;
    required_bytes = (uint64_t)(dirty.height - 1U) * area.stride +
        (uint64_t)dirty.width * sizeof(*pixels);
    if (source_offset > available_bytes ||
        required_bytes > available_bytes - source_offset ||
        required_bytes > UINT32_MAX) {
        result = I915_GPU_LIB_ERR_PARAM;
        goto unlock;
    }
    started = gpu_lib_rdtsc();
    result = gpu_lib_present_result(i915_gpu_engine_present_rect_fill(
        pixels + source_offset / sizeof(*pixels),
        (uint32_t)(available_bytes - source_offset), area.stride,
        dirty.width, dirty.height, dirty.x, dirty.y,
        (uint32_t)left, (uint32_t)top, (uint32_t)(right - left),
        (uint32_t)(bottom - top), color));
    elapsed = gpu_lib_rdtsc() - started;
    if (result == I915_GPU_LIB_OK)
        gpu_lib_record_backend(I915_GPU_LIB_BACKEND_GPU, elapsed,
            (uint64_t)dirty.width * dirty.height);
unlock:
    i915_gpu_drv_unlock();
    return result;
}

int i915_gpu_lib_draw_circle(int32_t center_x, int32_t center_y,
                             uint32_t radius, i915_gpu_color_t color)
{
    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    return gpu_lib_draw_result(
        i915_gpu_drv_draw_circle(center_x, center_y, radius, color));
}

int i915_gpu_lib_fill_circle(int32_t center_x, int32_t center_y,
                             uint32_t radius, i915_gpu_color_t color)
{
    uint32_t screen_width;
    uint32_t screen_height;
    uint64_t r2;
    uint32_t dy;
    int result = 0;

    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    if (radius > GPU_LIB_MAX_RADIUS) {
        return I915_GPU_LIB_ERR_PARAM;
    }
    if (i915_gpu_drv_lock() != 0) {
        return I915_GPU_LIB_ERR_LOCK;
    }
    gpu_lib_screen(&screen_width, &screen_height);
    /* r*r + r matches the midpoint outline drawn by draw_circle(). */
    r2 = (uint64_t)radius * radius + radius;
    for (dy = 0U; dy <= radius && result == 0; dy++) {
        int64_t half = gpu_lib_isqrt(r2 - (uint64_t)dy * dy);

        result = gpu_lib_span((int64_t)center_x - half,
            (int64_t)center_x + half, (int64_t)center_y + dy, color,
            screen_width, screen_height);
        if (result == 0 && dy != 0U) {
            result = gpu_lib_span((int64_t)center_x - half,
                (int64_t)center_x + half, (int64_t)center_y - dy, color,
                screen_width, screen_height);
        }
    }
    i915_gpu_drv_unlock();
    return gpu_lib_draw_result(result);
}

int i915_gpu_lib_draw_triangle(int32_t x0, int32_t y0, int32_t x1,
                               int32_t y1, int32_t x2, int32_t y2,
                               i915_gpu_color_t color)
{
    int result;

    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    if (i915_gpu_drv_lock() != 0) {
        return I915_GPU_LIB_ERR_LOCK;
    }
    result = i915_gpu_drv_draw_line(x0, y0, x1, y1, color);
    if (result == 0) {
        result = i915_gpu_drv_draw_line(x1, y1, x2, y2, color);
    }
    if (result == 0) {
        result = i915_gpu_drv_draw_line(x2, y2, x0, y0, color);
    }
    i915_gpu_drv_unlock();
    return gpu_lib_draw_result(result);
}

static int64_t gpu_lib_edge_x(int64_t xa, int64_t ya, int64_t xb, int64_t yb,
                              int64_t y)
{
    if (yb == ya) {
        return xa;
    }
    return xa + ((xb - xa) * (y - ya)) / (yb - ya);
}

int i915_gpu_lib_fill_triangle(int32_t x0, int32_t y0, int32_t x1,
                               int32_t y1, int32_t x2, int32_t y2,
                               i915_gpu_color_t color)
{
    int64_t px[3];
    int64_t py[3];
    int64_t y;
    int64_t y_end;
    uint32_t screen_width;
    uint32_t screen_height;
    uint32_t i;
    int result = 0;

    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    px[0] = x0; py[0] = y0;
    px[1] = x1; py[1] = y1;
    px[2] = x2; py[2] = y2;
    /* Sort vertices by y. */
    for (i = 0U; i < 2U; i++) {
        uint32_t j;

        for (j = 0U; j < 2U - i; j++) {
            if (py[j] > py[j + 1U]) {
                int64_t tx = px[j];
                int64_t ty = py[j];

                px[j] = px[j + 1U]; py[j] = py[j + 1U];
                px[j + 1U] = tx; py[j + 1U] = ty;
            }
        }
    }

    if (i915_gpu_drv_lock() != 0) {
        return I915_GPU_LIB_ERR_LOCK;
    }
    gpu_lib_screen(&screen_width, &screen_height);
    y = py[0] < 0 ? 0 : py[0];
    y_end = py[2] >= (int64_t)screen_height ?
        (int64_t)screen_height - 1 : py[2];
    if (py[0] == py[2]) {
        int64_t left = px[0];
        int64_t right = px[0];

        for (i = 1U; i < 3U; i++) {
            left = px[i] < left ? px[i] : left;
            right = px[i] > right ? px[i] : right;
        }
        result = gpu_lib_span(left, right, py[0], color,
                              screen_width, screen_height);
    } else {
        for (; y <= y_end && result == 0; y++) {
            int64_t xa = gpu_lib_edge_x(px[0], py[0], px[2], py[2], y);
            int64_t xb = (y < py[1]) ?
                gpu_lib_edge_x(px[0], py[0], px[1], py[1], y) :
                gpu_lib_edge_x(px[1], py[1], px[2], py[2], y);

            result = gpu_lib_span(xa, xb, y, color,
                                  screen_width, screen_height);
        }
    }
    i915_gpu_drv_unlock();
    return gpu_lib_draw_result(result);
}

int i915_gpu_lib_draw_image(const void *pixels, uint32_t pixels_bytes,
                            uint32_t stride, uint32_t width,
                            uint32_t height,
                            enum i915_gpu_pixel_format format,
                            int32_t x, int32_t y)
{
    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    return gpu_lib_draw_result(i915_gpu_drv_blit(pixels, pixels_bytes,
        stride, width, height, format, x, y));
}

/* ---- 3. Text --------------------------------------------------------- */

static uint32_t gpu_lib_utf8_next(const char **text)
{
    const uint8_t *s = (const uint8_t *)*text;
    uint32_t code = s[0];
    uint32_t extra;
    uint32_t minimum;
    uint32_t i;

    if (code < 0x80U) {
        *text += 1;
        return code;
    }
    if ((code & 0xE0U) == 0xC0U) {
        extra = 1U; minimum = 0x80U; code &= 0x1FU;
    } else if ((code & 0xF0U) == 0xE0U) {
        extra = 2U; minimum = 0x800U; code &= 0x0FU;
    } else if ((code & 0xF8U) == 0xF0U) {
        extra = 3U; minimum = 0x10000U; code &= 0x07U;
    } else {
        *text += 1;
        return 0xFFFDU;
    }
    for (i = 1U; i <= extra; i++) {
        if ((s[i] & 0xC0U) != 0x80U) {
            *text += i;
            return 0xFFFDU;
        }
        code = (code << 6) | (s[i] & 0x3FU);
    }
    *text += extra + 1U;
    if (code < minimum || code > 0x10FFFFU ||
        (code >= 0xD800U && code <= 0xDFFFU)) {
        return 0xFFFDU;
    }
    return code;
}

static int gpu_lib_font_update_metrics(struct i915_gpu_font *font)
{
    FT_Face face = (FT_Face)font->face;
    int32_t height;

    if (FT_Set_Pixel_Sizes(face, 0U, font->pixel_size) != 0) {
        return I915_GPU_LIB_ERR_FONT;
    }
    font->ascender = (int32_t)((face->size->metrics.ascender + 63) >> 6);
    font->descender = (int32_t)((-face->size->metrics.descender + 63) >> 6);
    height = (int32_t)((face->size->metrics.height + 63) >> 6);
    if (height < font->ascender + font->descender) {
        height = font->ascender + font->descender;
    }
    font->line_height = height;
    return I915_GPU_LIB_OK;
}

int i915_gpu_lib_font_open(struct i915_gpu_font *font, const uint8_t *data,
                           uint32_t data_size, uint32_t pixel_size)
{
    FT_Face face;
    int result;

    if (font == NULL || data == NULL || data_size == 0U ||
        pixel_size == 0U) {
        return I915_GPU_LIB_ERR_PARAM;
    }
    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    if (i915_gpu_drv_lock() != 0) {
        return I915_GPU_LIB_ERR_LOCK;
    }
    if (gpu_lib_ft_users == 0U && FT_Init_FreeType(&gpu_lib_ft) != 0) {
        i915_gpu_drv_unlock();
        return I915_GPU_LIB_ERR_FONT;
    }
    if (FT_New_Memory_Face(gpu_lib_ft, data, (FT_Long)data_size, 0,
                           &face) != 0) {
        if (gpu_lib_ft_users == 0U) {
            (void)FT_Done_FreeType(gpu_lib_ft);
        }
        i915_gpu_drv_unlock();
        return I915_GPU_LIB_ERR_FONT;
    }
    gpu_lib_ft_users++;
    font->face = face;
    font->pixel_size = pixel_size;
    font->style = I915_GPU_FONT_REGULAR;
    result = gpu_lib_font_update_metrics(font);
    i915_gpu_drv_unlock();
    if (result != I915_GPU_LIB_OK) {
        (void)i915_gpu_lib_font_close(font);
    }
    return result;
}

int i915_gpu_lib_font_close(struct i915_gpu_font *font)
{
    int result = I915_GPU_LIB_OK;

    if (font == NULL || font->face == NULL) {
        return I915_GPU_LIB_ERR_PARAM;
    }
    if (i915_gpu_drv_lock() != 0) {
        return I915_GPU_LIB_ERR_LOCK;
    }
    if (FT_Done_Face((FT_Face)font->face) != 0) {
        result = I915_GPU_LIB_ERR_FONT;
    }
    font->face = NULL;
    if (gpu_lib_ft_users != 0U && --gpu_lib_ft_users == 0U &&
        FT_Done_FreeType(gpu_lib_ft) != 0) {
        result = I915_GPU_LIB_ERR_FONT;
    }
    i915_gpu_drv_unlock();
    return result;
}

int i915_gpu_lib_font_set_size(struct i915_gpu_font *font,
                               uint32_t pixel_size)
{
    uint32_t previous;
    int result;

    if (font == NULL || font->face == NULL || pixel_size == 0U) {
        return I915_GPU_LIB_ERR_PARAM;
    }
    if (i915_gpu_drv_lock() != 0) {
        return I915_GPU_LIB_ERR_LOCK;
    }
    previous = font->pixel_size;
    font->pixel_size = pixel_size;
    result = gpu_lib_font_update_metrics(font);
    if (result != I915_GPU_LIB_OK) {
        font->pixel_size = previous;
        (void)gpu_lib_font_update_metrics(font);
    }
    i915_gpu_drv_unlock();
    return result;
}

int i915_gpu_lib_font_set_style(struct i915_gpu_font *font,
                                enum i915_gpu_font_style style)
{
    if (font == NULL || font->face == NULL ||
        (uint32_t)style > (uint32_t)I915_GPU_FONT_BOLD_ITALIC) {
        return I915_GPU_LIB_ERR_PARAM;
    }
    font->style = style;
    return I915_GPU_LIB_OK;
}

struct i915_gpu_font *i915_gpu_lib_default_font(void)
{
    return gpu_lib_font_valid ? &gpu_lib_font : NULL;
}

static int gpu_lib_load_glyph(struct i915_gpu_font *font, uint32_t code)
{
    FT_Face face = (FT_Face)font->face;
    FT_GlyphSlot glyph;

    if (FT_Load_Char(face, (FT_ULong)code,
                     FT_LOAD_DEFAULT | FT_LOAD_TARGET_NORMAL) != 0) {
        return I915_GPU_LIB_ERR_FONT;
    }
    glyph = face->glyph;
    if (((uint32_t)font->style & (uint32_t)I915_GPU_FONT_ITALIC) != 0U &&
        glyph->format == FT_GLYPH_FORMAT_OUTLINE) {
        FT_GlyphSlot_Oblique(glyph);
    }
    if (((uint32_t)font->style & (uint32_t)I915_GPU_FONT_BOLD) != 0U &&
        (glyph->format == FT_GLYPH_FORMAT_OUTLINE ||
         glyph->format == FT_GLYPH_FORMAT_BITMAP)) {
        FT_GlyphSlot_Embolden(glyph);
    }
    return I915_GPU_LIB_OK;
}

static int gpu_lib_blend_glyph(FT_GlyphSlot glyph, int32_t x, int32_t y,
                               i915_gpu_color_t color)
{
    FT_Bitmap *bitmap = &glyph->bitmap;
    uint32_t pitch;
    uint32_t row;

    if (bitmap->width == 0U || bitmap->rows == 0U) {
        return I915_GPU_LIB_OK;
    }
    if (bitmap->pixel_mode != FT_PIXEL_MODE_GRAY ||
        bitmap->num_grays != 256U || bitmap->pitch == INT_MIN) {
        return I915_GPU_LIB_ERR_UNSUPPORTED;
    }
    pitch = (bitmap->pitch < 0) ?
        (uint32_t)(-bitmap->pitch) : (uint32_t)bitmap->pitch;
    if (bitmap->pitch >= 0) {
        return gpu_lib_draw_result(i915_gpu_drv_blend_gray8(
            bitmap->buffer, bitmap->width, bitmap->rows, pitch, x, y,
            color));
    }
    /* Bottom-up bitmap: blend one row at a time. */
    for (row = 0U; row < bitmap->rows; row++) {
        const uint8_t *coverage =
            bitmap->buffer + (bitmap->rows - row - 1U) * pitch;
        int result = i915_gpu_drv_blend_gray8(coverage, bitmap->width, 1U,
            pitch, x, y + (int32_t)row, color);

        if (result != 0) {
            return gpu_lib_draw_result(result);
        }
    }
    return I915_GPU_LIB_OK;
}

/*
 * Measures (draw == 0) or draws one line ending at '\n' or '\0'. On return
 * *text points after the line and *advance holds its width in pixels.
 */
static int gpu_lib_text_line(struct i915_gpu_font *font, const char **text,
                             int draw, int32_t x, int32_t baseline,
                             i915_gpu_color_t color, uint32_t *advance)
{
    FT_Face face = (FT_Face)font->face;
    FT_Pos pen = 0;
    const char *cursor = *text;

    while (*cursor != '\0' && *cursor != '\n') {
        uint32_t code = gpu_lib_utf8_next(&cursor);
        int result = gpu_lib_load_glyph(font, code);

        if (result != I915_GPU_LIB_OK) {
            return result;
        }
        if (draw) {
            FT_GlyphSlot glyph = face->glyph;

            if (glyph->format != FT_GLYPH_FORMAT_BITMAP &&
                FT_Render_Glyph(glyph, FT_RENDER_MODE_NORMAL) != 0) {
                return I915_GPU_LIB_ERR_FONT;
            }
            result = gpu_lib_blend_glyph(glyph,
                x + (int32_t)((pen + 32) >> 6) + glyph->bitmap_left,
                baseline - glyph->bitmap_top, color);
            if (result != I915_GPU_LIB_OK) {
                return result;
            }
        }
        pen += face->glyph->advance.x;
    }
    if (*cursor == '\n') {
        cursor++;
    }
    *text = cursor;
    *advance = pen > 0 ? (uint32_t)((pen + 32) >> 6) : 0U;
    return I915_GPU_LIB_OK;
}

static int gpu_lib_text_prepare(struct i915_gpu_font **font,
                                const char *text)
{
    if (text == NULL) {
        return I915_GPU_LIB_ERR_PARAM;
    }
    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    if (*font == NULL) {
        *font = i915_gpu_lib_default_font();
    }
    if (*font == NULL || (*font)->face == NULL) {
        return I915_GPU_LIB_ERR_PARAM;
    }
    if (i915_gpu_drv_lock() != 0) {
        return I915_GPU_LIB_ERR_LOCK;
    }
    return I915_GPU_LIB_OK;
}

static int gpu_lib_measure_locked(struct i915_gpu_font *font,
                                  const char *text, uint32_t *width,
                                  uint32_t *lines)
{
    uint32_t max_width = 0U;
    uint32_t count = 0U;

    do {
        uint32_t advance;
        int result = gpu_lib_text_line(font, &text, 0, 0, 0, 0U, &advance);

        if (result != I915_GPU_LIB_OK) {
            return result;
        }
        if (advance > max_width) {
            max_width = advance;
        }
        count++;
    } while (*text != '\0');
    *width = max_width;
    *lines = count;
    return I915_GPU_LIB_OK;
}

int i915_gpu_lib_measure_text(struct i915_gpu_font *font, const char *text,
                              uint32_t *width, uint32_t *height)
{
    uint32_t text_width = 0U;
    uint32_t lines = 0U;
    int result = gpu_lib_text_prepare(&font, text);

    if (result != I915_GPU_LIB_OK) {
        return result;
    }
    result = gpu_lib_measure_locked(font, text, &text_width, &lines);
    i915_gpu_drv_unlock();
    if (result == I915_GPU_LIB_OK) {
        if (width != NULL) {
            *width = text_width;
        }
        if (height != NULL) {
            *height = lines * (uint32_t)font->line_height;
        }
    }
    return result;
}

int i915_gpu_lib_draw_text_aligned(struct i915_gpu_font *font, int32_t x,
                                   int32_t y, uint32_t width,
                                   uint32_t height, const char *text,
                                   i915_gpu_color_t color, uint32_t align)
{
    uint32_t text_width;
    uint32_t lines;
    uint32_t h_align = align & 0x0FU;
    uint32_t v_align = align & 0xF0U;
    int64_t top = y;
    int result = gpu_lib_text_prepare(&font, text);

    if (result != I915_GPU_LIB_OK) {
        return result;
    }
    result = gpu_lib_measure_locked(font, text, &text_width, &lines);
    if (result == I915_GPU_LIB_OK) {
        int64_t text_height = (int64_t)lines * font->line_height;

        if (v_align == I915_GPU_ALIGN_MIDDLE) {
            top += ((int64_t)height - text_height) / 2;
        } else if (v_align == I915_GPU_ALIGN_BOTTOM) {
            top += (int64_t)height - text_height;
        }
    }
    while (result == I915_GPU_LIB_OK) {
        const char *line = text;
        uint32_t line_width;
        int64_t left = x;
        int64_t baseline = top + font->ascender;

        result = gpu_lib_text_line(font, &line, 0, 0, 0, 0U, &line_width);
        if (result != I915_GPU_LIB_OK) {
            break;
        }
        if (h_align == I915_GPU_ALIGN_CENTER) {
            left += ((int64_t)width - line_width) / 2;
        } else if (h_align == I915_GPU_ALIGN_RIGHT) {
            left += (int64_t)width - line_width;
        }
        if (left < INT32_MIN || left > INT32_MAX ||
            baseline < INT32_MIN || baseline > INT32_MAX) {
            result = I915_GPU_LIB_ERR_PARAM;
            break;
        }
        result = gpu_lib_text_line(font, &text, 1, (int32_t)left,
            (int32_t)baseline, color, &line_width);
        if (*text == '\0') {
            break;
        }
        top += font->line_height;
    }
    i915_gpu_drv_unlock();
    return result;
}

int i915_gpu_lib_draw_text(struct i915_gpu_font *font, int32_t x,
                           int32_t y, const char *text,
                           i915_gpu_color_t color)
{
    return i915_gpu_lib_draw_text_aligned(font, x, y, 0U, 0U, text, color,
        I915_GPU_ALIGN_LEFT | I915_GPU_ALIGN_TOP);
}

/* ---- 4. Presentation ------------------------------------------------- */

int i915_gpu_lib_update(void)
{
    return i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_AUTO);
}

int i915_gpu_lib_update_backend(enum i915_gpu_lib_render_backend backend)
{
    struct i915_gpu_draw_area area;
    struct i915_gpu_present_timing timing;
    uint32_t *pixels;
    uint64_t required_bytes, dirty_pixels;
    uint64_t started, elapsed;
    int auto_selected = backend == I915_GPU_LIB_BACKEND_AUTO;
    int gpu_attempted = 0;
    int result;

    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    if (backend == I915_GPU_LIB_BACKEND_CPU) {
        result = gpu_lib_present_result(
            i915_gpu_drv_present_dirty_timed(&timing));
        if (result == I915_GPU_LIB_OK && timing.copied_bytes != 0U)
            gpu_lib_record_backend(backend, timing.total_ticks,
                timing.copied_bytes / sizeof(uint32_t));
        return result;
    }
    if (backend == I915_GPU_LIB_BACKEND_AUTO) {
        result = gpu_lib_get_dirty_pixel_count(&dirty_pixels);
        if (result != I915_GPU_LIB_OK)
            return result;
        if (dirty_pixels == 0U)
            return gpu_lib_present_result(i915_gpu_drv_present_dirty());
        backend = gpu_lib_select_auto_backend(
            dirty_pixels);
    }
    if (backend == I915_GPU_LIB_BACKEND_CPU)
        return i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_CPU);
    if (backend != I915_GPU_LIB_BACKEND_GPU) {
        return I915_GPU_LIB_ERR_PARAM;
    }
    result = i915_gpu_drv_lock();
    if (result != 0)
        return I915_GPU_LIB_ERR_LOCK;
    i915_gpu_drv_get_draw_area(&area);
    if (area.width == 0U || area.width > I915_GPU_WIDTH ||
        area.height == 0U || area.height > I915_GPU_HEIGHT ||
        area.stride < area.width * 4U || (area.stride & 3U) != 0U) {
        result = I915_GPU_LIB_ERR_UNSUPPORTED;
        goto unlock;
    }
    required_bytes = (uint64_t)(area.height - 1U) * area.stride +
        (uint64_t)area.width * 4U;
    if (required_bytes > UINT32_MAX) {
        result = I915_GPU_LIB_ERR_PARAM;
        goto unlock;
    }
    pixels = i915_gpu_drv_framebuffer();
    if (pixels == NULL) {
        result = I915_GPU_LIB_ERR_STATE;
        goto unlock;
    }
    result = gpu_lib_get_dirty_pixel_count(&dirty_pixels);
    if (result != 0) {
        goto unlock;
    }
    if (dirty_pixels == 0U) {
        result = gpu_lib_present_result(i915_gpu_drv_present_dirty());
        goto unlock;
    }
    if (required_bytes > UINT32_MAX) {
        result = I915_GPU_LIB_ERR_PARAM;
        goto unlock;
    }
    started = gpu_lib_rdtsc();
    gpu_attempted = 1;
    result = gpu_lib_present_result(i915_gpu_engine_present_dirty(
        pixels, (uint32_t)required_bytes, area.stride));
    elapsed = gpu_lib_rdtsc() - started;
    if (result == I915_GPU_LIB_OK)
        gpu_lib_record_backend(I915_GPU_LIB_BACKEND_GPU, elapsed,
            dirty_pixels);
unlock:
    i915_gpu_drv_unlock();
    if (auto_selected && gpu_attempted && result != I915_GPU_LIB_OK &&
        !i915_gpu_engine_recovery_required()) {
        uint64_t remaining_pixels;

        result = gpu_lib_get_dirty_pixel_count(&remaining_pixels);
        if (result != I915_GPU_LIB_OK)
            return result;
        if (remaining_pixels != 0U)
            return i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_CPU);
    }
    return result;
}

int i915_gpu_lib_update_timed(struct i915_gpu_present_timing *timing)
{
    int result;

    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    result = gpu_lib_present_result(
        i915_gpu_drv_present_dirty_timed(timing));
    if (result == I915_GPU_LIB_OK && timing != NULL &&
        timing->copied_bytes != 0U) {
        gpu_lib_record_backend(I915_GPU_LIB_BACKEND_CPU,
            timing->total_ticks,
            timing->copied_bytes / sizeof(uint32_t));
    }
    return result;
}

int i915_gpu_lib_update_all(void)
{
    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    return gpu_lib_present_result(i915_gpu_drv_present());
}

int i915_gpu_lib_wait_vblank(uint32_t timeout_ms)
{
    if (!gpu_lib_ready) {
        return I915_GPU_LIB_ERR_STATE;
    }
    return gpu_lib_present_result(i915_gpu_drv_wait_vblank(timeout_ms));
}
