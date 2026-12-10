"""Source-level integration checks for the real-hardware rectangle-size test."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parent


class AutoRectSizeIntegrationTest(unittest.TestCase):
    def test_hardware_test_runs_after_load_shift_test(self):
        diagnostic = (ROOT / "acrn_gpu_direct_test.c").read_text()
        test_source = (ROOT / "i915_gpu_auto_rect_size_test.c").read_text()
        load_test = "gpu_test_auto_load_shift()"
        size_test = "gpu_test_auto_rect_sizes()"

        self.assertIn('#include "i915_gpu_auto_rect_size_test.c"', diagnostic)
        self.assertLess(diagnostic.index(load_test), diagnostic.index(size_test))
        self.assertIn("16U, 32U, 64U, 128U, 256U, 512U", test_source)
        self.assertIn("viewport_scales[] = { 50U, 75U, 100U }", test_source)
        self.assertIn("gpu_rect_size_add(sizes, &size_count", test_source)
        self.assertIn("gpu_rect_size_run(&area, sizes[index].width", test_source)
        self.assertIn("GPU_RECT_SIZE: MEASURED_CROSSOVER", test_source)
        self.assertIn("GPU_RECT_SIZE: AUTO_CROSSOVER", test_source)
        self.assertIn("GPU_RECT_SIZE: NO CPU_TO_GPU CROSSOVER", test_source)

    def test_size_test_measures_both_backends_and_checks_pixels(self):
        test_source = (ROOT / "i915_gpu_auto_rect_size_test.c").read_text()

        self.assertIn("GPU_RECT_SIZE_UPDATES 128U", test_source)
        self.assertIn("warmup < 4U", test_source)
        self.assertIn("warm-up updates do not affect the result", test_source)
        self.assertIn("gpu_lib_backend_samples[0][bucket]", test_source)
        self.assertIn("gpu_lib_backend_samples[1][bucket]", test_source)
        self.assertIn("gpu_present_timestamp()", test_source)
        self.assertIn("scanout[pixel] != pixels[pixel]", test_source)
        self.assertIn("gpu_lib_reset_backend_measurements()", test_source)

    def test_hardware_test_source_compiles_with_host_stubs(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "A host C compiler is required")
        test_source = (ROOT / "i915_gpu_auto_rect_size_test.c").read_text()
        harness = r"""
#include <stdint.h>
#include <string.h>

#define I915_GPU_LIB_OK 0
#define I915_GPU_LIB_ERR_LOCK (-100)
#define I915_GPU_LIB_ERR_STATE (-2)
#define I915_GPU_LIB_ERR_UNSUPPORTED (-3)
#define I915_GPU_LIB_ERR_DEVICE (-5)
#define I915_GPU_LIB_BACKEND_CPU 0U
#define I915_GPU_LIB_BACKEND_GPU 1U
#define I915_GPU_RGB(r, g, b) \
    (0xff000000U | ((r) << 16) | ((g) << 8) | (b))

struct i915_gpu_draw_area { uint32_t width, height, stride; };
static int i915_gpu_render_recovery_required;
static uint64_t gpu_lib_backend_ticks[2][22];
static uint32_t gpu_lib_backend_samples[2][22];
static uint32_t gpu_lib_auto_updates;
static uint32_t gpu_front_buffer, gpu_surface_offsets[2];
static struct i915_gpu_draw_area test_area = {1920U, 1080U, 7680U};
static uint32_t test_framebuffer[1920U * 1080U];
static volatile uint8_t test_aperture[1920U * 1080U * 8U];
static struct { volatile uint8_t *bar2_virt; } gpu_device = {test_aperture};

static int i915_gpu_drv_lock(void) { return 0; }
static void i915_gpu_drv_unlock(void) {}
static void i915_gpu_drv_get_draw_area(struct i915_gpu_draw_area *area) {
    *area = test_area;
}
static uint32_t *i915_gpu_drv_framebuffer(void) { return test_framebuffer; }
static int i915_gpu_lib_update(void) { return 0; }
static int i915_gpu_lib_begin(void) { return 0; }
static void i915_gpu_lib_end(void) {}
static int i915_gpu_lib_fill_rect(int32_t x, int32_t y, uint32_t width,
    uint32_t height, uint32_t color) {
    (void)x; (void)y; (void)width; (void)height; (void)color; return 0;
}
static int gpu_lib_get_dirty_pixel_count(uint64_t *pixels) {
    *pixels = 256U; return 0;
}
static uint32_t gpu_lib_auto_bucket(uint64_t pixels) {
    (void)pixels; return 8U;
}
static void gpu_lib_reset_backend_measurements(void) {}
static uint64_t gpu_present_timestamp(void) { return 1U; }
static void cst_puts(const char *text) { (void)text; }
static void cst_putu64(uint64_t value) { (void)value; }
static void cst_putc(char value) { (void)value; }

"""
        with tempfile.TemporaryDirectory(prefix="i915-auto-rect-size-") as temp:
            cfile = pathlib.Path(temp) / "test.c"
            cfile.write_text(
                harness + test_source +
                "\nint main(void) { return gpu_test_auto_rect_sizes(); }\n"
            )
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 "-fsyntax-only", str(cfile)],
                check=True,
            )


if __name__ == "__main__":
    unittest.main()
