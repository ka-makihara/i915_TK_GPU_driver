"""Source-level integration checks for the real-hardware AUTO load test."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parent


class AutoLoadShiftIntegrationTest(unittest.TestCase):
    def test_hardware_test_is_separate_and_runs_after_existing_suite(self):
        diagnostic = (ROOT / "acrn_gpu_direct_test.c").read_text()
        test_source = (ROOT / "i915_gpu_auto_load_shift_test.c").read_text()
        include = '#include "i915_gpu_auto_load_shift_test.c"'
        invocation = "gpu_test_auto_load_shift()"

        self.assertIn(include, diagnostic)
        self.assertIn(invocation, diagnostic)
        self.assertLess(
            diagnostic.index("acrn_gpu_engine_readonly_test();"),
            diagnostic.index(invocation),
        )
        self.assertIn('gpu_auto_load_run_phase("baseline"', test_source)
        self.assertIn("GPU_AUTO_LOAD_SPIN_LEVELS   4U", test_source)
        self.assertIn("GPU_AUTO_LOAD_BASE_SPIN * 64U", test_source)
        self.assertIn("GPU_AUTO_LOAD: REVERSAL observed", test_source)
        self.assertIn("GPU_AUTO_LOAD: NO REVERSAL:", test_source)
        self.assertIn('gpu_auto_load_run_phase("recovery"', test_source)

    def test_hardware_test_checks_backend_timing_and_pixels(self):
        test_source = (ROOT / "i915_gpu_auto_load_shift_test.c").read_text()

        self.assertIn("i915_gpu_lib_update()", test_source)
        self.assertIn("gpu_lib_backend_samples[0][bucket]", test_source)
        self.assertIn("gpu_lib_backend_samples[1][bucket]", test_source)
        self.assertIn("gpu_present_timestamp()", test_source)
        self.assertIn("scanout[pixel] != pixels[pixel]", test_source)
        self.assertIn("GPU_AUTO_LOAD_REQUIRED_PREFERRED 24U", test_source)
        self.assertIn("tail_preferred < GPU_AUTO_LOAD_REQUIRED_PREFERRED",
                      test_source)
        self.assertIn("gpu_auto_load_worker_spin_count", test_source)

    def test_hardware_test_source_compiles_with_host_stubs(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "A host C compiler is required")
        test_source = (ROOT / "i915_gpu_auto_load_shift_test.c").read_text()
        harness = r"""
#include <stdint.h>
#include <limits.h>
#include <string.h>

typedef int ID;
typedef int INT;
typedef unsigned int RELTIM;
typedef void (*FP)(INT, void *);
typedef struct { int sematr, isemcnt, maxsem; } T_CSEM;
typedef struct {
    unsigned int tskatr;
    FP task;
    int itskpri;
    int stksz;
} T_CTSK;
typedef struct { int tskpri; } T_RTSK;

#define E_OK 0
#define TSK_SELF (-1)
#define TA_TFIFO 1U
#define TA_HLNG 2U
#define TA_RNG0 4U
#define I915_GPU_LIB_OK 0
#define I915_GPU_LIB_ERR_LOCK (-1)
#define I915_GPU_LIB_ERR_STATE (-2)
#define I915_GPU_LIB_ERR_UNSUPPORTED (-3)
#define I915_GPU_LIB_ERR_DEVICE (-4)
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

static int tk_sig_sem(ID id, int count) { (void)id; (void)count; return 0; }
static int tk_dly_tsk(RELTIM delay) { (void)delay; return 0; }
static void tk_exd_tsk(void) {}
static int tk_cre_sem(T_CSEM *sem) { (void)sem; return 1; }
static int tk_ref_tsk(ID id, T_RTSK *task) { (void)id; task->tskpri = 1; return 0; }
static ID tk_cre_tsk(T_CTSK *task) { (void)task; return 2; }
static int tk_sta_tsk(ID id, int code) { (void)id; (void)code; return 0; }
static int tk_wai_sem(ID id, int count, int timeout) {
    (void)id; (void)count; (void)timeout; return 0;
}
static int tk_ter_tsk(ID id) { (void)id; return 0; }
static int tk_del_tsk(ID id) { (void)id; return 0; }
static int tk_del_sem(ID id) { (void)id; return 0; }
static int i915_gpu_drv_lock(void) { return 0; }
static void i915_gpu_drv_unlock(void) {}
static void i915_gpu_drv_get_draw_area(struct i915_gpu_draw_area *area) {
    *area = test_area;
}
static uint32_t *i915_gpu_drv_framebuffer(void) { return test_framebuffer; }
static int i915_gpu_lib_begin(void) { return 0; }
static void i915_gpu_lib_end(void) {}
static int i915_gpu_lib_fill_rect(int32_t x, int32_t y, uint32_t w,
    uint32_t h, uint32_t color) {
    (void)x; (void)y; (void)w; (void)h; (void)color; return 0;
}
static int i915_gpu_lib_update(void) { return 0; }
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
        with tempfile.TemporaryDirectory(prefix="i915-auto-hardware-test-") as temp:
            cfile = pathlib.Path(temp) / "test.c"
            cfile.write_text(
                harness + test_source +
                "\nint main(void) { return gpu_test_auto_load_shift(); }\n"
            )
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 "-fsyntax-only", str(cfile)],
                check=True,
            )


if __name__ == "__main__":
    unittest.main()
