"""Host-only tests for hidden-scanout CPU access lifecycle."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parent


class ScanoutAccessTest(unittest.TestCase):
    def test_dirty_rect_reports_only_unpresented_framebuffer_changes(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "A host C compiler is required")
        source = (ROOT / "i915_gpu_drv.c").read_text()
        def function(signature):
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
            self.fail("Unterminated " + signature)

        getter = "\n".join(function(signature) for signature in (
            "static void gpu_pending_clear(",
            "static void gpu_pending_mark(",
            "static int gpu_pending_test(",
            "static int gpu_pending_run_matches(",
            "static uint32_t gpu_pending_rect_count_raw(",
            "static uint32_t gpu_pending_rect_count(",
            "static int gpu_pending_get_rect(",
            "static int gpu_api_get_dirty_rect(",
            "static int gpu_api_get_dirty_rect_count(",
            "static int gpu_api_get_dirty_rect_at(",
        ))
        harness = r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include "i915_gpu_drv.h"
#define GPU_BUFFER_COUNT 2U
#define GPU_DIRTY_TILE_SIZE 16U
#define GPU_DIRTY_TILE_COLUMNS ((I915_GPU_WIDTH + 15U) / 16U)
#define GPU_DIRTY_TILE_ROWS ((I915_GPU_HEIGHT + 15U) / 16U)
#define GPU_DIRTY_TILE_COUNT (GPU_DIRTY_TILE_COLUMNS * GPU_DIRTY_TILE_ROWS)
#define GPU_DIRTY_TILE_WORDS ((GPU_DIRTY_TILE_COUNT + 31U) / 32U)
#define GPU_DIRTY_MAX_RECT_RUNS 128U
static uint32_t gpu_front_buffer, gpu_draw_width = 1920U, gpu_draw_height = 1080U;
static int gpu_device_ready = 1, gpu_dirty_since_present;
static uint32_t gpu_pending[GPU_BUFFER_COUNT][GPU_DIRTY_TILE_WORDS];
'''
        cases = r'''
int main(void) {
    struct i915_gpu_dirty_rect rect = {1U, 2U, 3U, 4U};
    uint32_t count;
    gpu_pending_mark(1U, 17U, 20U, 21U, 40U);
    gpu_pending_mark(1U, 80U, 80U, 84U, 84U);
    assert(gpu_api_get_dirty_rect(&rect) == 0);
    assert(rect.x == 0U && rect.y == 0U &&
           rect.width == 0U && rect.height == 0U);
    gpu_dirty_since_present = 1;
    assert(gpu_api_get_dirty_rect(&rect) == 0);
    assert(rect.x == 16U && rect.y == 16U &&
           rect.width == 80U && rect.height == 80U);
    assert(gpu_api_get_dirty_rect_count(&count) == 0 && count == 2U);
    assert(gpu_api_get_dirty_rect_at(0U, &rect) == 0);
    assert(rect.x == 16U && rect.y == 16U &&
           rect.width == 16U && rect.height == 32U);
    assert(gpu_api_get_dirty_rect_at(1U, &rect) == 0);
    assert(rect.x == 80U && rect.y == 80U &&
           rect.width == 16U && rect.height == 16U);
    gpu_draw_width = 50U;
    gpu_draw_height = 32U;
    assert(gpu_api_get_dirty_rect(&rect) == 0);
    assert(rect.x == 16U && rect.y == 16U &&
           rect.width == 16U && rect.height == 16U);
    assert(gpu_api_get_dirty_rect_count(&count) == 0 && count == 1U);
    gpu_pending_clear(1U);
    gpu_draw_width = 1920U;
    gpu_draw_height = 1080U;
    for (uint32_t ty = 0U; ty < 34U; ty += 2U)
        for (uint32_t tx = 0U; tx < 60U; tx += 2U)
            gpu_pending_mark(1U, tx * 16U, ty * 16U,
                tx * 16U + 1U, ty * 16U + 1U);
    gpu_pending_mark(1U, 119U * 16U, 67U * 16U,
        119U * 16U + 1U, 67U * 16U + 1U);
    assert(gpu_api_get_dirty_rect_count(&count) == 0 && count == 1U);
    assert(gpu_api_get_dirty_rect_at(0U, &rect) == 0);
    assert(rect.x == 0U && rect.y == 0U &&
           rect.width == 1920U && rect.height == 1080U);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-dirty-rect-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness + getter + cases)
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_state_changing_paths_reject_active_scanout_access(self):
        source = (ROOT / "i915_gpu_drv.c").read_text()

        def function_body(signature):
            start = source.index(signature)
            while True:
                opening = source.index("{", start)
                declaration_end = source.find(";", start, opening)
                if declaration_end == -1:
                    break
                start = source.index(signature, declaration_end + 1)
            depth = 0
            for index in range(opening, len(source)):
                if source[index] == "{":
                    depth += 1
                elif source[index] == "}":
                    depth -= 1
                    if depth == 0:
                        return source[opening:index + 1]
            self.fail("Unterminated function: " + signature)

        checks = (
            ("static int gpu_flip(", "gpu_copy_pending_to_surface("),
            ("static int gpu_stop_display(", "gpu_test_write_reg("),
            ("int i915_gpu_drv_init(void)", "gpu_init_locked()"),
            ("int i915_gpu_drv_shutdown(void)", "gpu_stop_display("),
        )
        for signature, side_effect in checks:
            with self.subTest(function=signature):
                body = function_body(signature)
                guard = body.index("gpu_scanout_access_is_active(")
                self.assertLess(guard, body.index(side_effect))

    def test_hidden_surface_access_and_resynchronization(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "A host C compiler is required")
        source = (ROOT / "i915_gpu_drv.c").read_text()
        start = source.index("static int gpu_address_ranges_overlap(")
        end = source.index("\nstatic int gpu_api_set_display_mode", start)
        access_api = source[start:end]
        harness = r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "i915_gpu_drv.h"
#define GPU_TEST_BAR2_BYTES 0x10000000U
#define GPU_TEST_FB_WIDTH 1920U
#define GPU_TEST_FB_HEIGHT 1080U
#define GPU_TEST_FB_STRIDE_BYTES (GPU_TEST_FB_WIDTH * 4U)
#define GPU_TEST_FB_BYTES (GPU_TEST_FB_STRIDE_BYTES * GPU_TEST_FB_HEIGHT)
#define GPU_BUFFER_COUNT 2U
#define GPU_DIRTY_TILE_SIZE 16U
#define GPU_DIRTY_TILE_COLUMNS ((GPU_TEST_FB_WIDTH + 15U) / 16U)
#define GPU_DIRTY_TILE_ROWS ((GPU_TEST_FB_HEIGHT + 15U) / 16U)
#define GPU_DIRTY_TILE_COUNT (GPU_DIRTY_TILE_COLUMNS * GPU_DIRTY_TILE_ROWS)
#define GPU_DIRTY_TILE_WORDS ((GPU_DIRTY_TILE_COUNT + 31U) / 32U)
#define GPU_TEST_APERTURE_OFFSET 0x01000000U
#define GPU_APERTURE_OFFSET_1 0x01800000U
#define GPU_WC_WINDOW_OFFSET GPU_TEST_APERTURE_OFFSET
#define GPU_WC_WINDOW_SIZE 0x01000000U
struct gpu_rect { uint32_t x0, y0, x1, y1; };
struct gpu_test_device { volatile uint8_t *bar2_virt; };
static struct gpu_test_device gpu_device;
static uint32_t gpu_surface_offsets[GPU_BUFFER_COUNT] = {
    GPU_TEST_APERTURE_OFFSET, GPU_APERTURE_OFFSET_1
};
static uint32_t gpu_front_buffer, gpu_draw_width = 1920U;
static uint32_t gpu_draw_height = 1080U, gpu_device_generation = 11U;
static int gpu_device_ready = 1, gpu_display_started = 1, gpu_aperture_wc = 1;
static uint32_t gpu_pending[GPU_BUFFER_COUNT][GPU_DIRTY_TILE_WORDS];
static int gpu_dirty_since_present;
static struct i915_gpu_scanout_access *gpu_scanout_access_owner;
static int lock_error, lock_depth, logs;
static void gpu_pending_clear(uint32_t surface) {
    memset(gpu_pending[surface], 0, sizeof(gpu_pending[surface]));
}
static void gpu_pending_mark(uint32_t surface, uint32_t x0, uint32_t y0,
    uint32_t x1, uint32_t y1) {
    uint32_t tx, ty;
    if (x1 > GPU_TEST_FB_WIDTH) x1 = GPU_TEST_FB_WIDTH;
    if (y1 > GPU_TEST_FB_HEIGHT) y1 = GPU_TEST_FB_HEIGHT;
    for (ty = y0 / 16U; ty <= (y1 - 1U) / 16U; ty++)
        for (tx = x0 / 16U; tx <= (x1 - 1U) / 16U; tx++) {
            uint32_t bit = ty * GPU_DIRTY_TILE_COLUMNS + tx;
            gpu_pending[surface][bit / 32U] |= 1U << (bit & 31U);
        }
}
static int gpu_pending_test(uint32_t surface, uint32_t tx, uint32_t ty) {
    uint32_t bit = ty * GPU_DIRTY_TILE_COLUMNS + tx;
    return (gpu_pending[surface][bit / 32U] & (1U << (bit & 31U))) != 0U;
}
static int gpu_pending_full(uint32_t surface) {
    uint32_t tx, ty;
    for (ty = 0; ty < GPU_DIRTY_TILE_ROWS; ty++)
        for (tx = 0; tx < GPU_DIRTY_TILE_COLUMNS; tx++)
            if (!gpu_pending_test(surface, tx, ty)) return 0;
    return 1;
}
static void gpu_log(const char *message) { assert(message != NULL); logs++; }
static int gpu_lock(void) {
    if (lock_error != 0) return lock_error;
    lock_depth++; return 0;
}
static void gpu_unlock(void) { assert(lock_depth > 0); lock_depth--; }
static int gpu_flip(struct i915_gpu_present_timing *timing,
                    int copy_pending, int allow_scanout_access) {
    (void)timing;
    assert(lock_depth == 1 && copy_pending == 0 && allow_scanout_access == 1);
    gpu_front_buffer ^= 1U;
    return 0;
}
'''
        cases = r'''
int main(void) {
    struct i915_gpu_scanout_access access, second, invalid;
    uint8_t *aperture = (uint8_t *)calloc(1U,
        GPU_WC_WINDOW_OFFSET + GPU_WC_WINDOW_SIZE);
    assert(aperture != NULL);
    gpu_device.bar2_virt = aperture;

    assert(i915_gpu_drv_scanout_access_begin(&access) == 0);
    assert(lock_depth == 1 && access.base ==
           (volatile void *)(aperture + GPU_APERTURE_OFFSET_1));
    assert(access.surface == 1U && access.width == 1920U &&
           access.height == 1080U &&
           access.pitch_bytes == GPU_TEST_FB_STRIDE_BYTES &&
           access.mapped_bytes == GPU_TEST_FB_BYTES &&
           access.aperture_wc == 1U && access.generation == 11U);
    assert(!gpu_dirty_since_present);
    assert(gpu_scanout_access_is_active("guard test"));
    assert(logs == 1);

    assert(i915_gpu_drv_scanout_access_begin(&second) == -1);
    assert(lock_depth == 1);
    assert(i915_gpu_drv_scanout_access_end(&second) == -1);
    assert(lock_depth == 1);
    access.generation++;
    assert(i915_gpu_drv_scanout_access_end(&access) == -1);
    assert(lock_depth == 0 && !gpu_scanout_access_owner);
    assert(gpu_dirty_since_present && gpu_pending_full(1U));
    assert(access.base == NULL);
    assert(!gpu_scanout_access_is_active("guard test"));

    gpu_dirty_since_present = 0;
    gpu_front_buffer = 1U;
    gpu_aperture_wc = 0;
    assert(i915_gpu_drv_scanout_access_begin(&access) == 0);
    assert(access.surface == 0U &&
           access.base == (volatile void *)(aperture + GPU_TEST_APERTURE_OFFSET));
    assert(access.aperture_wc == 0U);
    assert(i915_gpu_drv_scanout_access_end(&access) == 0);
    assert(lock_depth == 0 && gpu_pending_full(0U));

    gpu_front_buffer = 0U;
    gpu_dirty_since_present = 0;
    assert(i915_gpu_drv_scanout_access_begin(&access) == 0);
    assert(access.surface == 1U && lock_depth == 1);
    assert(i915_gpu_drv_scanout_access_present(&access) == 0);
    assert(lock_depth == 0 && gpu_front_buffer == 1U &&
           gpu_scanout_access_owner == NULL && access.base == NULL);
    assert(!gpu_dirty_since_present && gpu_pending_full(0U));

    gpu_pending_clear(0U);
    gpu_pending_clear(1U);
    gpu_pending_mark(1U, 17U, 20U, 21U, 21U);
    gpu_front_buffer = 0U;
    assert(i915_gpu_drv_scanout_access_begin(&access) == 0);
    assert(i915_gpu_drv_scanout_access_present_dirty(&access) == 0);
    assert(lock_depth == 0 && gpu_front_buffer == 1U &&
           gpu_pending_test(0U, 1U, 1U) &&
           !gpu_pending_test(1U, 1U, 1U));

    gpu_pending_clear(0U);
    gpu_pending_clear(1U);
    gpu_front_buffer = 0U;
    assert(i915_gpu_drv_scanout_access_begin(&access) == 0);
    assert(i915_gpu_drv_scanout_access_present_rect(
        &access, 20U, 30U, 40U, 50U) == 0);
    assert(lock_depth == 0 && gpu_front_buffer == 1U &&
           gpu_pending_test(0U, 1U, 1U) &&
           gpu_pending_test(0U, 3U, 4U));
    assert(!gpu_dirty_since_present);

    memset(&invalid, 0xA5, sizeof(invalid));
    assert(i915_gpu_drv_scanout_access_begin(NULL) == -1);
    assert(lock_depth == 0);
    lock_error = -9;
    assert(i915_gpu_drv_scanout_access_begin(&invalid) == -9);
    assert(lock_depth == 0);
    lock_error = 0;
    gpu_display_started = 0;
    assert(i915_gpu_drv_scanout_access_begin(&invalid) == -1);
    assert(lock_depth == 0);
    gpu_display_started = 1;
    gpu_device_ready = 0;
    assert(i915_gpu_drv_scanout_access_begin(&invalid) == -1);
    assert(lock_depth == 0);
    gpu_device_ready = 1;
    gpu_draw_width = 0U;
    assert(i915_gpu_drv_scanout_access_begin(&invalid) == -1);
    assert(lock_depth == 0);
    gpu_draw_width = 1U;
    gpu_draw_height = 1U;
    assert(i915_gpu_drv_scanout_access_begin(&access) == 0);
    assert(access.width == 1U && access.height == 1U);
    assert(i915_gpu_drv_scanout_access_end(&access) == 0);
    assert(lock_depth == 0);
    gpu_draw_width = 1920U;
    gpu_draw_height = 1080U;
    gpu_front_buffer = GPU_BUFFER_COUNT;
    assert(i915_gpu_drv_scanout_access_begin(&invalid) == -1);
    assert(lock_depth == 0);
    gpu_front_buffer = 0U;
    gpu_device.bar2_virt = NULL;
    assert(i915_gpu_drv_scanout_access_begin(&invalid) == -1);
    assert(lock_depth == 0);
    gpu_device.bar2_virt = aperture;
    assert(i915_gpu_drv_scanout_access_begin(
        (struct i915_gpu_scanout_access *)(aperture + GPU_TEST_APERTURE_OFFSET))
        == -1);
    assert(lock_depth == 0);
    gpu_device.bar2_virt = (volatile uint8_t *)(uintptr_t)(UINTPTR_MAX - 1U);
    assert(i915_gpu_drv_scanout_access_begin(&invalid) == -1);
    assert(lock_depth == 0);
    assert(logs >= 8);
    free(aperture);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-scanout-access-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness + access_api + cases)
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
