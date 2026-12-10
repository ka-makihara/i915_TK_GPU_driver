"""Host-only tests for the i915 transfer benchmark's driver contract."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parent


class I915TransferTest(unittest.TestCase):
    def test_success_and_error_cleanup(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "A host C compiler is required")
        source = (ROOT / "cpu_speed_test.c").read_text()
        start = source.index("#define CST_GPU_TRANSFER_LOOPS")
        end = source.index("\n#endif", start)
        transfer = source[start:end]
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "i915_gpu_drv.h"
#define CST_FB_WIDTH 1024U
#define CST_FB_HEIGHT 768U
static void * __vio;
static uint32_t *pixels;
static uint32_t *framebuffer;
static struct i915_gpu_draw_area draw_area;
static struct i915_gpu_status status;
static unsigned int locked, lock_calls, unlock_calls;
static unsigned int present_calls, dirty_calls, timed_calls, reports, pct_reports;
static int lock_error, present_error_at, dirty_error, timed_error;
static int corrupt_timing;
static unsigned long long tsc_hz;
static unsigned int logged_error;
static int diagnostic_only;
int acrn_gpu_direct_test_diagnostic_only(void) { return diagnostic_only; }

static void cst_puts(const char *s) {
    assert(s != NULL);
    if (strstr(s, "ERROR:") != NULL) logged_error++;
}
static void cst_report(const char *label, unsigned long long value,
                       const char *unit) {
    assert(label != NULL && unit != NULL);
    (void)value; reports++;
}
static void cst_print_pct(const char *label, unsigned long long *values,
                          int count, const char *unit) {
    assert(label != NULL && values != NULL && count == 20 && unit != NULL);
    pct_reports++;
}
static void cst_sort(unsigned long long *values, int count) {
    int i, j;
    for (i = 1; i < count; i++) {
        unsigned long long value = values[i];
        for (j = i; j > 0 && values[j - 1] > value; j--)
            values[j] = values[j - 1];
        values[j] = value;
    }
}
static unsigned long long cst_pct(const unsigned long long *values,
                                  int count, int percentile) {
    assert(count == 20 && percentile == 50);
    return values[9];
}
static unsigned long long cst_calibrate_tsc(void) { return tsc_hz; }
int i915_gpu_drv_lock(void) {
    lock_calls++;
    if (lock_error != 0) return lock_error;
    assert(!locked); locked = 1; return 0;
}
void i915_gpu_drv_unlock(void) {
    assert(locked); locked = 0; unlock_calls++;
}
void i915_gpu_drv_get_draw_area(struct i915_gpu_draw_area *area) {
    assert(locked); *area = draw_area;
}
void i915_gpu_drv_get_status(struct i915_gpu_status *out) {
    assert(locked); *out = status;
}
uint32_t *i915_gpu_drv_framebuffer(void) { return pixels; }
int i915_gpu_drv_present(void) {
    present_calls++;
    return present_error_at == (int)present_calls ? -1 : 0;
}
int i915_gpu_drv_mark_dirty(uint32_t x, uint32_t y,
                            uint32_t width, uint32_t height) {
    assert(locked && x == 0 && y == 0 && width == 1024 && height == 768);
    dirty_calls++;
    return dirty_error;
}
int i915_gpu_drv_present_dirty_timed(struct i915_gpu_present_timing *timing) {
    timed_calls++;
    if (timed_error != 0) return timed_error;
    timing->copy_ticks = 10;
    timing->flip_ticks = 5;
    timing->total_ticks = 15;
    timing->copied_bytes = 3145728U;
    timing->surface = timed_calls % 2U;
    if (corrupt_timing == 1 && timed_calls > 1U) timing->copied_bytes--;
    if (corrupt_timing == 2) timing->surface = 2U;
    if (corrupt_timing == 3 && timed_calls > 1U) timing->total_ticks++;
    if (corrupt_timing == 4 && timed_calls > 1U) timing->flip_ticks = 0U;
    if (corrupt_timing == 5 && timed_calls > 1U) {
        timing->copy_ticks = UINT64_MAX;
        timing->flip_ticks = 1U;
        timing->total_ticks = 0U;
    }
    return 0;
}
static void init(void) {
    memset(&draw_area, 0, sizeof(draw_area));
    memset(&status, 0, sizeof(status));
    draw_area.width = 1024; draw_area.height = 768; draw_area.stride = 4104;
    status.display_started = 1; status.aperture_wc = 1;
    locked = lock_calls = unlock_calls = 0;
    present_calls = dirty_calls = timed_calls = reports = pct_reports = 0;
    lock_error = present_error_at = dirty_error = timed_error = 0;
    corrupt_timing = 0; tsc_hz = 1000000000ULL; logged_error = 0;
    pixels = framebuffer;
}
'''
        cases = r'''
int main(void) {
    init();
    diagnostic_only = 1;
    assert(cpu_speed_test_i915_transfer_main(NULL) == -1);
    assert(!lock_calls && !unlock_calls && !present_calls && !dirty_calls &&
           !timed_calls && !reports && !pct_reports && !logged_error);
    diagnostic_only = 0;
    unsigned int y, x;
    int result;
    framebuffer = (uint32_t *)calloc(4104U / 4U * 768U, sizeof(uint32_t));
    assert(framebuffer != NULL);
    pixels = framebuffer;

    init();
    result = cpu_speed_test_i915_transfer_main((void *)0x1234);
    assert(result == 0 && !locked && unlock_calls == 1);
    assert(present_calls == 2 && dirty_calls == 21 && timed_calls == 21);
    assert(pct_reports == 3 && reports >= 5 && logged_error == 0);
    assert(__vio == (void *)0x1234);
    for (y = 0; y < 768; y++) {
        for (x = 0; x < 1024; x++)
            assert(pixels[y * (4104U / 4U) + x] == 0x00404080U);
        assert(pixels[y * (4104U / 4U) + 1024U] == 0U);
    }

    init(); lock_error = -9;
    assert(cpu_speed_test_i915_transfer_main(NULL) == -1);
    assert(!locked && unlock_calls == 0 && logged_error == 1);

    init(); status.display_started = 0;
    assert(cpu_speed_test_i915_transfer_main(NULL) == -1);
    assert(!locked && unlock_calls == 1 && !present_calls && logged_error == 1);

    init(); draw_area.width = 1023;
    assert(cpu_speed_test_i915_transfer_main(NULL) == -1);
    assert(unlock_calls == 1 && !present_calls && logged_error == 1);

    init(); tsc_hz = 0;
    assert(cpu_speed_test_i915_transfer_main(NULL) == -1);
    assert(unlock_calls == 1 && !present_calls && logged_error == 1);

    init(); pixels = NULL;
    assert(cpu_speed_test_i915_transfer_main(NULL) == -1);
    assert(unlock_calls == 1 && !present_calls && logged_error == 1);

    init(); present_error_at = 1;
    assert(cpu_speed_test_i915_transfer_main(NULL) == -1);
    assert(unlock_calls == 1 && present_calls == 1 && !dirty_calls);

    init(); dirty_error = -2;
    assert(cpu_speed_test_i915_transfer_main(NULL) == -1);
    assert(unlock_calls == 1 && dirty_calls == 1 && timed_calls == 0);

    init(); timed_error = -3;
    assert(cpu_speed_test_i915_transfer_main(NULL) == -1);
    assert(unlock_calls == 1 && dirty_calls == 1 && timed_calls == 1);

    init(); corrupt_timing = 1;
    assert(cpu_speed_test_i915_transfer_main(NULL) == -1);
    assert(unlock_calls == 1 && logged_error == 1);

    init(); corrupt_timing = 2;
    assert(cpu_speed_test_i915_transfer_main(NULL) == -1);
    assert(unlock_calls == 1 && logged_error == 1);

    init(); corrupt_timing = 3;
    assert(cpu_speed_test_i915_transfer_main(NULL) == -1);
    assert(unlock_calls == 1 && logged_error == 1);

    init(); corrupt_timing = 4;
    assert(cpu_speed_test_i915_transfer_main(NULL) == -1);
    assert(unlock_calls == 1 && logged_error == 1);

    init(); corrupt_timing = 5;
    assert(cpu_speed_test_i915_transfer_main(NULL) == -1);
    assert(unlock_calls == 1 && logged_error == 1);

    free(framebuffer);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="cst-i915-transfer-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness + transfer + cases)
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 "-DCST_ENABLE_I915_TRANSFER_TEST", "-I", str(ROOT),
                 str(cfile), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
