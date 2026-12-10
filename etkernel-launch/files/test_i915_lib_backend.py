"""Host-only tests for the explicit CPU/GPU presentation selector."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parent


def extract_function(source, signature):
    start = source.index(signature)
    opening = source.index("{", start)
    depth = 0
    for index in range(opening, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[start:index + 1]
    raise AssertionError("Unterminated function: " + signature)


class LibraryBackendTest(unittest.TestCase):
    def test_auto_tracks_long_runs_and_load_shifts(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "A host C compiler is required")
        source = (ROOT / "i915_gpu_lib.c").read_text()
        implementation = "\n".join((
            extract_function(source, "static uint32_t gpu_lib_auto_bucket("),
            extract_function(source, "static void gpu_lib_record_backend("),
            extract_function(source, "static enum i915_gpu_lib_render_backend\ngpu_lib_select_auto_backend("),
        ))
        harness = r'''
#include <assert.h>
#include <stdint.h>

#define GPU_LIB_AUTO_BUCKET_COUNT 22U
enum i915_gpu_lib_render_backend {
    I915_GPU_LIB_BACKEND_CPU = 0,
    I915_GPU_LIB_BACKEND_GPU = 1
};
static uint64_t gpu_lib_backend_ticks[2][GPU_LIB_AUTO_BUCKET_COUNT];
static uint32_t gpu_lib_backend_samples[2][GPU_LIB_AUTO_BUCKET_COUNT];
static uint32_t gpu_lib_auto_updates;
static uint32_t noise_state = 1234567U;
static uint32_t gpu_lib_auto_bucket(uint64_t pixels);
static void gpu_lib_record_backend(enum i915_gpu_lib_render_backend backend,
    uint64_t ticks, uint64_t pixels);
static enum i915_gpu_lib_render_backend gpu_lib_select_auto_backend(
    uint64_t pixels);

static uint32_t noisy_ticks(uint32_t base) {
    noise_state = noise_state * 1664525U + 1013904223U;
    return base * (90U + noise_state % 21U) / 100U;
}

static void run_phase(uint32_t pixels, uint32_t updates,
    uint32_t cpu_cost, uint32_t gpu_cost, uint32_t counts[2]) {
    uint32_t index;
    uint32_t bucket = gpu_lib_auto_bucket(pixels);

    counts[0] = counts[1] = 0U;
    for (index = 0U; index < updates; index++) {
        enum i915_gpu_lib_render_backend selected =
            gpu_lib_select_auto_backend(pixels);
        uint32_t selected_index = (uint32_t)selected;
        uint32_t cost = selected == I915_GPU_LIB_BACKEND_CPU ?
            cpu_cost : gpu_cost;

        counts[selected_index]++;
        gpu_lib_record_backend(selected, noisy_ticks(cost), pixels);
    }
    assert(bucket < GPU_LIB_AUTO_BUCKET_COUNT);
}

int main(void) {
    uint32_t counts[2];
    uint32_t bucket = gpu_lib_auto_bucket(256U);
    uint32_t initial_samples[2];

    run_phase(256U, 200000U, 1200U, 240U, counts);
    assert(counts[I915_GPU_LIB_BACKEND_GPU] > 180000U);
    assert(gpu_lib_backend_samples[0][bucket] > 10000U);
    assert(gpu_lib_backend_samples[1][bucket] > 180000U);

    initial_samples[0] = gpu_lib_backend_samples[0][bucket];
    initial_samples[1] = gpu_lib_backend_samples[1][bucket];
    run_phase(256U, 128U, 220U, 1800U, counts);
    assert(counts[I915_GPU_LIB_BACKEND_CPU] >= 112U);
    run_phase(256U, 512U, 220U, 1800U, counts);
    assert(counts[I915_GPU_LIB_BACKEND_CPU] >= 450U);

    run_phase(256U, 128U, 1200U, 240U, counts);
    assert(counts[I915_GPU_LIB_BACKEND_GPU] >= 90U);
    run_phase(256U, 100000U, 1200U, 240U, counts);
    assert(counts[I915_GPU_LIB_BACKEND_GPU] > 90000U);
    assert(gpu_lib_backend_samples[0][bucket] > initial_samples[0]);
    assert(gpu_lib_backend_samples[1][bucket] > initial_samples[1]);

    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-auto-load-shift-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness + implementation)
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 str(cfile), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_hardware_backend_probe_compiles_and_checks_pixels(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "A host C compiler is required")
        source = (ROOT / "acrn_gpu_direct_test.c").read_text()
        probe = extract_function(source, "static int gpu_test_library_backends(")
        library = (ROOT / "i915_gpu_lib.c").read_text()
        dispatch = "\n".join((
            extract_function(library, "static int gpu_lib_present_result("),
            extract_function(library, "static uint64_t gpu_lib_rdtsc("),
            extract_function(library, "static uint32_t gpu_lib_auto_bucket("),
            extract_function(library, "static void gpu_lib_record_backend("),
            extract_function(library, "static enum i915_gpu_lib_render_backend\ngpu_lib_select_auto_backend("),
            extract_function(library, "static int gpu_lib_get_dirty_pixel_count("),
            extract_function(library, "int i915_gpu_lib_update_backend("),
        ))
        harness = r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include "i915_gpu_lib.h"
#include "i915_gpu_engine.h"

static int gpu_lib_ready = 1, i915_gpu_render_recovery_required;
int i915_gpu_engine_recovery_required(void) {
    return i915_gpu_render_recovery_required;
}
#define GPU_LIB_AUTO_BUCKET_COUNT 22U
static uint64_t gpu_lib_backend_ticks[2][GPU_LIB_AUTO_BUCKET_COUNT];
static uint32_t gpu_lib_backend_samples[2][GPU_LIB_AUTO_BUCKET_COUNT];
static uint32_t gpu_lib_auto_updates;
static int lock_depth, corrupt_scanout;
static uint32_t gpu_front_buffer, gpu_surface_offsets[2] = {0, 1920U * 1080U * 4U};
static uint32_t ram[1920U * 1080U], aperture[2U * 1920U * 1080U];
static struct { volatile uint8_t *bar2_virt; } gpu_device = {
    (volatile uint8_t *)aperture
};
static struct i915_gpu_scanout_access *gpu_scanout_access_owner;
static struct i915_gpu_draw_area area = {1920U, 1080U, 7680U};
static void cst_puts(const char *text) { assert(text != NULL); }
static void cst_putu64(uint64_t value) { (void)value; }
static void cst_putc(char value) { (void)value; }
static void gpu_test_lib_log_result(const char *label, int result) {
    assert(label != NULL); (void)result;
}
int i915_gpu_drv_lock(void) { lock_depth++; return 0; }
void i915_gpu_drv_unlock(void) { assert(lock_depth > 0); lock_depth--; }
uint32_t *i915_gpu_drv_framebuffer(void) { return ram; }
void i915_gpu_drv_get_draw_area(struct i915_gpu_draw_area *out) { *out = area; }
int i915_gpu_drv_get_dirty_rect_count(uint32_t *count) {
    *count = 1U;
    return 0;
}
int i915_gpu_drv_get_dirty_rect_at(uint32_t index,
    struct i915_gpu_dirty_rect *out) {
    assert(index == 0U);
    out->x = 0; out->y = 0; out->width = area.width; out->height = area.height;
    return 0;
}
int i915_gpu_drv_set_draw_area(uint32_t width, uint32_t height) {
    area.width = width; area.height = height; return 0;
}
int i915_gpu_drv_mark_dirty(uint32_t x, uint32_t y,
    uint32_t width, uint32_t height) {
    assert(x == 0 && y == 0 && width == area.width && height == area.height);
    return 0;
}
int i915_gpu_lib_clear(i915_gpu_color_t color) {
    uint32_t x, y;
    for (y = 0; y < area.height; y++)
        for (x = 0; x < area.width; x++)
            ram[y * 1920U + x] = color;
    return 0;
}
int i915_gpu_lib_fill_rect(int32_t x, int32_t y, uint32_t width,
                           uint32_t height, i915_gpu_color_t color) {
    uint32_t dx, dy;
    for (dy = 0; dy < height; dy++)
        for (dx = 0; dx < width; dx++)
            ram[((uint32_t)y + dy) * 1920U + (uint32_t)x + dx] = color;
    return 0;
}
int i915_gpu_drv_present_dirty(void) {
    uint32_t x, y;
    volatile uint32_t *target;
    gpu_front_buffer ^= 1U;
    target = (volatile uint32_t *)(gpu_device.bar2_virt +
        gpu_surface_offsets[gpu_front_buffer]);
    for (y = 0; y < area.height; y++)
        for (x = 0; x < area.width; x++)
            target[y * 1920U + x] = ram[y * 1920U + x];
    if (corrupt_scanout)
        target[0] ^= 1U;
    return 0;
}
int i915_gpu_drv_present_dirty_timed(struct i915_gpu_present_timing *timing) {
    int result = i915_gpu_drv_present_dirty();
    timing->copy_ticks = 100;
    timing->flip_ticks = 20;
    timing->total_ticks = 120;
    timing->copied_bytes = area.width * area.height * 4U;
    return result;
}
int i915_gpu_lib_update_all(void) { return i915_gpu_drv_present_dirty(); }
int i915_gpu_engine_present_dirty(const uint32_t *pixels,
    uint32_t bytes, uint32_t stride) {
    uint32_t row, column;
    volatile uint32_t *target;
    assert(pixels == ram && bytes >= (area.height - 1U) * stride + area.width * 4U);
    assert(stride == 7680U);
    gpu_front_buffer ^= 1U;
    target = (volatile uint32_t *)(gpu_device.bar2_virt +
        gpu_surface_offsets[gpu_front_buffer]);
    for (row = 0; row < area.height; row++)
        for (column = 0; column < area.width; column++)
            target[row * 1920U + column] =
                pixels[row * (stride / 4U) + column];
    if (corrupt_scanout)
        target[0] ^= 1U;
    return 0;
}
'''
        cases = r'''
int main(void) {
    assert(gpu_test_library_backends() == 0);
    assert(lock_depth == 0 && area.width == 1920U && area.height == 1080U);
    corrupt_scanout = 1;
    assert(gpu_test_library_backends() == I915_GPU_LIB_ERR_DEVICE);
    assert(lock_depth == 0 && area.width == 1920U && area.height == 1080U);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-hardware-backend-probe-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness + dispatch + probe + cases)
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_explicit_backend_validation_and_dispatch(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "A host C compiler is required")
        source = (ROOT / "i915_gpu_lib.c").read_text()
        implementation = "\n".join((
            extract_function(source, "static int gpu_lib_present_result("),
            extract_function(source, "static uint64_t gpu_lib_rdtsc("),
            extract_function(source, "static uint32_t gpu_lib_auto_bucket("),
            extract_function(source, "static void gpu_lib_record_backend("),
            extract_function(source, "static enum i915_gpu_lib_render_backend\ngpu_lib_select_auto_backend("),
            extract_function(source, "static int gpu_lib_get_dirty_pixel_count("),
            extract_function(source, "int i915_gpu_lib_update_backend("),
        ))
        harness = r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#define I915_GPU_LIB_OK 0
#define I915_GPU_LIB_ERR_PARAM -1
#define I915_GPU_LIB_ERR_STATE -2
#define I915_GPU_LIB_ERR_UNSUPPORTED -3
#define I915_GPU_LIB_ERR_TIMEOUT -4
#define I915_GPU_LIB_ERR_DEVICE -5
#define I915_GPU_ERR_LOCK -100
#define I915_GPU_LIB_ERR_LOCK I915_GPU_ERR_LOCK
#define I915_GPU_WIDTH 1920U
#define I915_GPU_HEIGHT 1080U
enum i915_gpu_lib_render_backend {
    I915_GPU_LIB_BACKEND_CPU = 0,
    I915_GPU_LIB_BACKEND_GPU = 1,
    I915_GPU_LIB_BACKEND_AUTO = 2
};
struct i915_gpu_draw_area {
    uint32_t width, height, stride;
};
struct i915_gpu_dirty_rect {
    uint32_t x, y, width, height;
};
struct i915_gpu_present_timing {
    uint64_t copy_ticks, flip_ticks, total_ticks;
    uint32_t copied_bytes, surface;
};
#define GPU_LIB_AUTO_BUCKET_COUNT 22U
static uint64_t gpu_lib_backend_ticks[2][GPU_LIB_AUTO_BUCKET_COUNT];
static uint32_t gpu_lib_backend_samples[2][GPU_LIB_AUTO_BUCKET_COUNT];
static uint32_t gpu_lib_auto_updates;
static int gpu_lib_ready = 1;
static int i915_gpu_render_recovery_required;
int i915_gpu_engine_recovery_required(void) {
    return i915_gpu_render_recovery_required;
}
static struct i915_gpu_draw_area current_area = {1024U, 768U, 4096U};
static struct i915_gpu_dirty_rect current_dirty;
static int custom_dirty;
static uint32_t framebuffer[1024U * 768U];
static int dirty_result, engine_result;
static unsigned int dirty_calls, engine_calls;
static const uint32_t *engine_pixels;
static uint32_t engine_bytes, engine_stride, engine_width, engine_height;
static uint32_t engine_x, engine_y;
static int lock_depth, lock_error;
static int i915_gpu_drv_lock(void) {
    if (lock_error) return lock_error;
    lock_depth++; return 0;
}
static void i915_gpu_drv_unlock(void) {
    assert(lock_depth > 0); lock_depth--;
}

static int i915_gpu_drv_present_dirty(void) {
    dirty_calls++;
    return dirty_result;
}
static int i915_gpu_drv_present_dirty_timed(
    struct i915_gpu_present_timing *timing) {
    dirty_calls++;
    timing->copy_ticks = 80;
    timing->flip_ticks = 20;
    timing->total_ticks = 100;
    timing->copied_bytes = 1024U * 768U * 4U;
    return dirty_result;
}
static void i915_gpu_drv_get_draw_area(struct i915_gpu_draw_area *area) {
    assert(lock_depth == 1);
    *area = current_area;
}
static int i915_gpu_drv_get_dirty_rect(struct i915_gpu_dirty_rect *rect) {
    assert(lock_depth <= 2);
    if (custom_dirty)
        *rect = current_dirty;
    else {
        rect->x = 0;
        rect->y = 0;
        rect->width = current_area.width;
        rect->height = current_area.height;
    }
    return 0;
}
static int i915_gpu_drv_get_dirty_rect_count(uint32_t *count) {
    *count = 1U;
    return 0;
}
static int i915_gpu_drv_get_dirty_rect_at(uint32_t index,
    struct i915_gpu_dirty_rect *rect) {
    assert(index == 0U);
    return i915_gpu_drv_get_dirty_rect(rect);
}
static uint32_t *i915_gpu_drv_framebuffer(void) { return framebuffer; }
static int i915_gpu_engine_present_dirty(const uint32_t *pixels,
    uint32_t bytes, uint32_t stride) {
    struct i915_gpu_dirty_rect rect;
    assert(lock_depth == 1);
    engine_calls++;
    assert(i915_gpu_drv_get_dirty_rect_at(0U, &rect) == 0);
    engine_pixels = pixels;
    engine_bytes = bytes;
    engine_stride = stride;
    engine_width = rect.width;
    engine_height = rect.height;
    engine_x = rect.x;
    engine_y = rect.y;
    return engine_result;
}
'''
        cases = r'''
int main(void) {
    gpu_lib_ready = 0;
    assert(i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_CPU) ==
           I915_GPU_LIB_ERR_STATE);
    assert(dirty_calls == 0 && engine_calls == 0);

    gpu_lib_ready = 1;
    dirty_result = 0;
    assert(i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_CPU) == 0);
    assert(dirty_calls == 1 && engine_calls == 0);
    dirty_result = -2;
    assert(i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_CPU) ==
           I915_GPU_LIB_ERR_TIMEOUT);
    assert(dirty_calls == 2 && engine_calls == 0);

    lock_error = I915_GPU_ERR_LOCK;
    assert(i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_GPU) ==
           I915_GPU_LIB_ERR_LOCK);
    assert(lock_depth == 0 && engine_calls == 0);
    lock_error = 0;

    assert(i915_gpu_lib_update_backend((enum i915_gpu_lib_render_backend)9) ==
           I915_GPU_LIB_ERR_PARAM);
    assert(dirty_calls == 2 && engine_calls == 0);

    current_area.width = 1921U;
    assert(i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_GPU) ==
           I915_GPU_LIB_ERR_UNSUPPORTED);
    assert(engine_calls == 0);
    current_area.width = 1024U;
    current_area.height = 768U;
    current_area.stride = 4095U;
    assert(i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_GPU) ==
           I915_GPU_LIB_ERR_UNSUPPORTED);
    assert(engine_calls == 0);

    current_area.stride = 4128U;
    assert(i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_GPU) == 0);
    assert(engine_calls == 1 && engine_pixels == framebuffer);
    assert(engine_bytes == 767U * 4128U + 1024U * 4U);
    assert(engine_stride == 4128U && engine_width == 1024U &&
           engine_height == 768U && engine_x == 0 && engine_y == 0);

    custom_dirty = 1;
    current_dirty.x = 2U; current_dirty.y = 3U;
    current_dirty.width = 10U; current_dirty.height = 11U;
    assert(i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_GPU) == 0);
    assert(engine_calls == 2 && engine_x == 2U && engine_y == 3U);
    assert(engine_width == 10U && engine_height == 11U &&
           engine_stride == 4128U);
    assert(engine_pixels == framebuffer);
    assert(engine_bytes == 767U * 4128U + 1024U * 4U);
    custom_dirty = 0;

    current_area.stride = UINT32_MAX - 3U;
    assert(i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_GPU) ==
           I915_GPU_LIB_ERR_PARAM);
    assert(engine_calls == 2);

    current_area.stride = 4096U;
    engine_result = -2;
    assert(i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_GPU) ==
           I915_GPU_LIB_ERR_TIMEOUT);
    assert(engine_calls == 3);
    engine_result = -1;
    assert(i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_GPU) ==
           I915_GPU_LIB_ERR_STATE);
    engine_result = I915_GPU_ERR_LOCK;
    assert(i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_GPU) ==
           I915_GPU_LIB_ERR_LOCK);
    engine_result = -10;
    assert(i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_GPU) ==
           I915_GPU_LIB_ERR_DEVICE);
    assert(lock_depth == 0);

    {
        uint32_t bucket = gpu_lib_auto_bucket(1024U * 768U);
        gpu_lib_backend_samples[0][bucket] = 2U;
        gpu_lib_backend_samples[1][bucket] = 2U;
        gpu_lib_backend_ticks[0][bucket] = 200U;
        gpu_lib_backend_ticks[1][bucket] = 100U;
        gpu_lib_auto_updates = 1U;
        dirty_calls = 0U;
        dirty_result = 0;
        engine_result = -2;
        assert(i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_AUTO) == 0);
        assert(engine_calls == 7U && dirty_calls == 1U && lock_depth == 0);

        i915_gpu_render_recovery_required = 1;
        gpu_lib_auto_updates = 1U;
        dirty_calls = 0U;
        assert(i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_AUTO) ==
               I915_GPU_LIB_ERR_TIMEOUT);
        assert(engine_calls == 8U && dirty_calls == 0U && lock_depth == 0);
        i915_gpu_render_recovery_required = 0;
        engine_result = 0;
    }

    memset(gpu_lib_backend_samples, 0, sizeof(gpu_lib_backend_samples));
    memset(gpu_lib_backend_ticks, 0, sizeof(gpu_lib_backend_ticks));
    gpu_lib_auto_updates = 0;
    engine_result = dirty_result = 0;
    dirty_calls = engine_calls = 0;
    assert(i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_AUTO) == 0);
    assert(dirty_calls == 1 && engine_calls == 0);
    assert(i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_AUTO) == 0);
    assert(dirty_calls == 1 && engine_calls == 1);

    assert(gpu_lib_auto_bucket(1U) == 0U);
    assert(gpu_lib_auto_bucket(9U) == 3U);
    assert(gpu_lib_auto_bucket(1024U) == 10U);
    gpu_lib_backend_samples[0][3] = gpu_lib_backend_samples[1][3] = 2U;
    gpu_lib_backend_ticks[0][3] = 1000U;
    gpu_lib_backend_ticks[1][3] = 500U;
    assert(gpu_lib_select_auto_backend(9U) == I915_GPU_LIB_BACKEND_GPU);
    gpu_lib_backend_samples[0][10] = gpu_lib_backend_samples[1][10] = 2U;
    gpu_lib_backend_ticks[0][10] = 500U;
    gpu_lib_backend_ticks[1][10] = 1000U;
    assert(gpu_lib_select_auto_backend(1024U) == I915_GPU_LIB_BACKEND_CPU);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-lib-backend-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness + implementation + cases)
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 str(cfile), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
