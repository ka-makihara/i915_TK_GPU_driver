"""Source-level checks for the real-hardware direct GPU rectangle benchmark."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parent


class DirectGpuRectangleBenchmarkTest(unittest.TestCase):
    def test_benchmark_is_after_auto_rectangle_sweep(self):
        diagnostic = (ROOT / "acrn_gpu_direct_test.c").read_text()
        benchmark = (ROOT / "i915_gpu_direct_rect_benchmark.c").read_text()

        self.assertIn('#include "i915_gpu_direct_rect_benchmark.c"', diagnostic)
        self.assertLess(
            diagnostic.index("gpu_test_auto_rect_sizes()"),
            diagnostic.index("gpu_test_direct_rect_benchmark()"),
        )
        self.assertIn("i915_gpu_lib_fill_rect_gpu(", benchmark)
        self.assertIn("i915_gpu_lib_update_backend(", benchmark)
        self.assertIn("GPU_DIRECT_RECT: CPU_TO_GPU_CROSSOVER", benchmark)
        self.assertIn("GPU_DIRECT_RECT: NO CPU_TO_GPU_CROSSOVER", benchmark)
        self.assertIn("GPU_DIRECT_RECT_MAX_WIDTH 1024U", benchmark)
        self.assertIn("GPU_DIRECT_RECT_MAX_HEIGHT 768U", benchmark)
        self.assertIn("GPU_DIRECT_RECT_MAX_WIDTH, GPU_DIRECT_RECT_MAX_HEIGHT",
                      benchmark)

    def test_benchmark_times_complete_apis_and_checks_visible_pixels(self):
        benchmark = (ROOT / "i915_gpu_direct_rect_benchmark.c").read_text()

        self.assertIn("GPU_DIRECT_RECT_SAMPLES 12U", benchmark)
        self.assertIn("width > GPU_DIRECT_RECT_MAX_WIDTH", benchmark)
        self.assertIn("height > GPU_DIRECT_RECT_MAX_HEIGHT", benchmark)
        self.assertIn("started = gpu_present_timestamp()", benchmark)
        self.assertIn("i915_gpu_lib_fill_rect_gpu(0, 0, width, height, color)",
                      benchmark)
        self.assertIn("I915_GPU_LIB_BACKEND_CPU", benchmark)
        self.assertIn("pixels[index] != color || scanout[index] != color",
                      benchmark)
        self.assertIn("CPU_total_avg=", benchmark)
        self.assertIn("GPU_total_avg=", benchmark)

    def test_hardware_test_source_compiles_with_host_stubs(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "A host C compiler is required")
        benchmark = (ROOT / "i915_gpu_direct_rect_benchmark.c").read_text()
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
struct gpu_device_mock { volatile uint8_t *bar2_virt; };
static int i915_gpu_render_recovery_required;
static uint32_t gpu_front_buffer, gpu_surface_offsets[2];
static struct i915_gpu_draw_area test_area = {1920U, 1080U, 7680U};
static uint32_t test_framebuffer[1920U * 1080U];
static volatile uint8_t test_aperture[1920U * 1080U * 8U];
static struct gpu_device_mock gpu_device = {test_aperture};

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
static int i915_gpu_lib_fill_rect_gpu(int32_t x, int32_t y, uint32_t width,
    uint32_t height, uint32_t color) {
    (void)x; (void)y; (void)width; (void)height; (void)color; return 0;
}
static int i915_gpu_lib_update_backend(int backend) {
    (void)backend; return 0;
}
static uint64_t gpu_present_timestamp(void) { return 1U; }
static void cst_puts(const char *text) { (void)text; }
static void cst_putu64(uint64_t value) { (void)value; }
static void cst_putc(char value) { (void)value; }

"""
        with tempfile.TemporaryDirectory(prefix="i915-direct-rect-bench-") as temp:
            cfile = pathlib.Path(temp) / "test.c"
            cfile.write_text(
                harness + benchmark +
                "\nint main(void) { return gpu_test_direct_rect_benchmark(); }\n"
            )
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 "-fsyntax-only", str(cfile)],
                check=True,
            )


if __name__ == "__main__":
    unittest.main()
