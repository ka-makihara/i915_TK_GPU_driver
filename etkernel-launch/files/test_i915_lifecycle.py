"""Host-only tests of actual driver/engine lifetime guards; no GPU access."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parent


class LifecycleTest(unittest.TestCase):
    def test_driver_engine_library_lifecycle(self):
        compiler = shutil.which("cc")
        if compiler is None:
            self.fail("A host C compiler is required")
        driver = (ROOT / "i915_gpu_drv.c").read_text()
        engine = (ROOT / "i915_gpu_engine.c").read_text()
        library = (ROOT / "i915_gpu_lib.c").read_text()
        guard = driver[driver.index("static i915_gpu_lifecycle_guard_fn"):
                       driver.index("static inline void gpu_outl")]
        init = driver[driver.index("int i915_gpu_drv_init(void)"):
                      driver.index("uint32_t *i915_gpu_drv_framebuffer(void)")]
        shutdown = driver[driver.index("int i915_gpu_drv_shutdown(void)"):]
        owner = engine[engine.index("static int gpu_engine_lifecycle_guard("):
                       engine.index("static int gpu_engine_journal_ready(void)")]
        lib_shutdown = library[library.index("int i915_gpu_lib_shutdown(void)"):
                               library.index("/* ---- 2. Shapes")]
        self.assertLess(driver.index("gpu_check_lifecycle(I915_GPU_LIFECYCLE_INIT)",
                                     driver.index("int i915_gpu_drv_init(void)")),
                        driver.index("result = gpu_init_locked();"))
        forcewake = engine[engine.index("int i915_gpu_engine_diagnose_forcewake(void)"):]
        self.assertLess(forcewake.index("i915_gpu_engine_attach_lifecycle()"),
                        forcewake.index("gpu_engine_forcewake_owned = 1;"))
        mapping = engine[engine.index("static int gpu_engine_map_dma_cpu("):]
        self.assertIn("if (gpu_engine_dma_mapping_retained)", mapping)
        self.assertLess(mapping.index("gpu_engine_dma_mapping_retained = 1;"),
                        mapping.index("result = MapMemory("))
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "i915_gpu_drv.h"
#include "i915_gpu_engine.h"
#include "i915_gpu_lib.h"
#define E_OK 0
#define TA_INHERIT 1
typedef int ID;
typedef struct { int mtxatr; } T_CMTX;
static int task_id = 1, gpu_lock_id = 1, depth, lock_error, creates;
static int init_calls, hardware_calls, logs, init_error;
static int gpu_device, gpu_display_started = 1, gpu_device_ready = 1;
static int gpu_hotplug_monitor_active = 1, gpu_hotplug_resume_pending = 1;
static int gpu_hotplug_register_available = 1;
static struct i915_gpu_scanout_access *gpu_scanout_access_owner;
static int gpu_engine_forcewake_owned, gpu_engine_stop_owned;
static int gpu_engine_3d_forcewake_pending;
static int gpu_engine_tlb_pending, gpu_engine_ggtt_saved_valid, gpu_engine_reset_recovery;
static int gpu_engine_staged_valid, gpu_engine_dma_mapping_retained;
static int gpu_lib_ready = 1, gpu_lib_font_valid = 1, font_closes;
static struct i915_gpu_font gpu_lib_font;
static int tk_get_tid(void) { return task_id; }
static int tk_cre_mtx(T_CMTX *c) {
    assert(c->mtxatr == TA_INHERIT); creates++; return 1;
}
static void gpu_log(const char *s) { assert(s != NULL); logs++; }
static int gpu_scanout_access_is_active(const char *operation) {
    if (gpu_scanout_access_owner == NULL) return 0;
    gpu_log(operation); return 1;
}
static int gpu_lock(void) {
    if (lock_error) return lock_error;
    depth++; return 0;
}
static void gpu_unlock(void) { assert(depth > 0); depth--; }
int i915_gpu_drv_lock(void) { return gpu_lock(); }
void i915_gpu_drv_unlock(void) { gpu_unlock(); }
static int gpu_init_locked(void) {
    assert(depth > 0); init_calls++;
    if (init_error) return init_error;
    gpu_device_ready = 1; return 0;
}
static int gpu_stop_display(void *d) {
    (void)d; assert(depth > 0);
    hardware_calls++; gpu_display_started = 0; return 0;
}
static int gpu_restore_cdclk(void *d) {
    (void)d; assert(depth > 0); hardware_calls++; return 0;
}
static int gpu_release_display_power(void *d) {
    (void)d; assert(depth > 0); hardware_calls++; return 0;
}
static void gpu_disable_aperture_wc(void) {
    assert(depth > 0); hardware_calls++;
}
static void gpu_hotplug_restore_control(void) {
    assert(depth > 0); hardware_calls++;
}
int i915_gpu_lib_font_close(struct i915_gpu_font *font) {
    assert(font == &gpu_lib_font && depth > 0);
    font_closes++; return 0;
}
static int alternate(enum i915_gpu_lifecycle_operation op) {
    (void)op; assert(depth > 0); return 9;
}
'''
        cases = r'''
int main(void) {
    unsigned i;
    struct i915_gpu_scanout_access access_token;
    int *const retained[] = {
        &gpu_engine_3d_forcewake_pending,
        &gpu_engine_forcewake_owned, &gpu_engine_stop_owned,
        &gpu_engine_tlb_pending, &gpu_engine_ggtt_saved_valid, &gpu_engine_reset_recovery,
        &gpu_engine_staged_valid, &gpu_engine_dma_mapping_retained
    };
    gpu_scanout_access_owner = &access_token;
    assert(i915_gpu_drv_init() == I915_GPU_ERR_LIFECYCLE && !depth);
    assert(i915_gpu_drv_shutdown() == I915_GPU_ERR_LIFECYCLE && !depth);
    assert(init_calls == 0 && hardware_calls == 0);
    assert(gpu_display_started && gpu_device_ready &&
           gpu_hotplug_monitor_active && gpu_hotplug_resume_pending &&
           gpu_hotplug_register_available);
    gpu_scanout_access_owner = NULL;
    assert(i915_gpu_drv_init() == 0 && init_calls == 1 && !depth);
    assert(i915_gpu_drv_get_generation() == 1 && !depth);
    assert(i915_gpu_drv_shutdown() == 0 && hardware_calls == 5 && !depth);
    assert(i915_gpu_drv_get_generation() == 0 && !depth);
    assert(i915_gpu_drv_register_lifecycle_guard(NULL) == -101);
    assert(i915_gpu_drv_register_lifecycle_guard(alternate) == 0);
    assert(i915_gpu_drv_check_lifecycle(I915_GPU_LIFECYCLE_INIT) == -101);
    assert(i915_gpu_engine_attach_lifecycle() == -101);
    assert(gpu_lifecycle_guard == alternate);
    gpu_lifecycle_guard = NULL; /* independent process registration case */
    assert(i915_gpu_engine_attach_lifecycle() == 0);
    assert(i915_gpu_engine_attach_lifecycle() == 0);
    assert(i915_gpu_drv_register_lifecycle_guard(NULL) == -101);
    assert(i915_gpu_drv_register_lifecycle_guard(alternate) == -101);
    assert(gpu_lifecycle_guard == gpu_engine_lifecycle_guard);
    assert(i915_gpu_drv_check_lifecycle((enum i915_gpu_lifecycle_operation)8) == -101);
    for (i = 0; i < sizeof(retained) / sizeof(retained[0]); i++) {
        int old_init = init_calls, old_hw = hardware_calls, old_logs = logs;
        gpu_display_started = gpu_device_ready = 1;
        gpu_hotplug_monitor_active = gpu_hotplug_resume_pending = 1;
        gpu_hotplug_register_available = 1;
        *retained[i] = 1;
        assert(i915_gpu_drv_init() == -6 && !depth);
        assert(i915_gpu_drv_shutdown() == -6 && !depth);
        assert(init_calls == old_init && hardware_calls == old_hw);
        assert(*retained[i] == 1 && logs > old_logs);
        assert(gpu_display_started && gpu_device_ready);
        assert(gpu_hotplug_monitor_active && gpu_hotplug_resume_pending);
        assert(gpu_hotplug_register_available);
        assert(i915_gpu_lib_shutdown() == I915_GPU_LIB_ERR_DEVICE);
        assert(gpu_lib_ready && gpu_lib_font_valid && !font_closes && !depth);
        assert(hardware_calls == old_hw);
        *retained[i] = 0;
    }
    lock_error = I915_GPU_ERR_LOCK;
    assert(i915_gpu_drv_init() == -100 && !depth);
    assert(i915_gpu_drv_shutdown() == -100 && !depth);
    assert(i915_gpu_drv_register_lifecycle_guard(gpu_engine_lifecycle_guard) == -100);
    assert(i915_gpu_drv_check_lifecycle(I915_GPU_LIFECYCLE_SHUTDOWN) == -100);
    assert(i915_gpu_lib_shutdown() == I915_GPU_LIB_ERR_LOCK);
    lock_error = 0; task_id = 0;
    assert(i915_gpu_drv_init() == -100 && !depth);
    assert(i915_gpu_engine_attach_lifecycle() == -100 && !depth);
    task_id = 1;
    assert(i915_gpu_lib_shutdown() == 0 && !depth);
    assert(!gpu_lib_ready && !gpu_lib_font_valid && font_closes == 1);
    assert(!gpu_device_ready && !gpu_display_started);
    assert(i915_gpu_drv_init() == 0 && !depth);
    assert(i915_gpu_drv_get_generation() == 2 && !depth);
    assert(gpu_lifecycle_guard == gpu_engine_lifecycle_guard);
    gpu_lock_id = 0;
    assert(i915_gpu_drv_init() == 0 && creates == 1 && !depth);
    assert(i915_gpu_drv_get_generation() == 3 && !depth);
    init_error = -4;
    assert(i915_gpu_drv_init() == -4 && !depth);
    assert(gpu_device_generation == 3);
    init_error = 0;
    {
        int before = init_calls;
        gpu_device_generation = UINT64_MAX;
        assert(i915_gpu_drv_init() == -101 && init_calls == before && !depth);
    }
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-lifecycle-") as temp:
            path = pathlib.Path(temp)
            cfile = path / "test.c"
            binary = path / "test"
            cfile.write_text(harness + guard + init + shutdown + owner +
                             lib_shutdown + cases)
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True,
            )
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
