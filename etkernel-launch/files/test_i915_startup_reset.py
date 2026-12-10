"""Mock-MMIO validation of the explicitly enabled destructive BCS startup step."""
import pathlib
import itertools
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent


class StartupResetTest(unittest.TestCase):
    def test_opt_in_entry_and_abort_before_diagnostics(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        source = (ROOT / "acrn_gpu_direct_test.c").read_text()
        start = source.index("void acrn_gpu_direct_test_main(void)")
        end = source.index("    if (i915_gpu_engine_diagnose() != 0)", start)
        entry = source[start:end]
        entry += "#endif\n    continued++;\n}\n"
        harness = r'''
#include <assert.h>
#include <stdint.h>
struct i915_gpu_mode_info { int unused; };
struct i915_gpu_draw_area { int unused; };
struct i915_gpu_status { int unused; };
static unsigned resets, continued;
static int reset_result;
static unsigned rcs_resets;
static int rcs_result;
static unsigned memory_observations;
static int memory_result;
static void cst_puts(const char *s) { (void)s; }
static void i915_gpu_drv_set_log(void (*log)(const char *)) { (void)log; }
static int i915_gpu_drv_init(void) { return 0; }
static int i915_gpu_engine_attach_lifecycle(void) { return 0; }
#if GPU_TEST_ENABLE_BCS_STARTUP_RESET
static int i915_gpu_engine_startup_reset_bcs(void) { resets++; return reset_result; }
#endif
#if GPU_TEST_ENABLE_RCS_STARTUP_RESET
static int i915_tkernel_3d_startup_reset_rcs(void) {
    assert(resets == 0); /* RCS destructive step must precede BCS work. */
    rcs_resets++; return rcs_result;
}
#endif
#if GPU_TEST_ENABLE_RCS_MEMORY_OBSERVATION
static int i915_tkernel_3d_diagnose_rcs_memory(void) {
    assert(resets == GPU_TEST_ENABLE_BCS_STARTUP_RESET);
    assert(rcs_resets > 0 || !GPU_TEST_ENABLE_RCS_STARTUP_RESET);
    memory_observations++;
    return memory_result;
}
#endif
'''
        cases = r'''
int main(void) {
    rcs_result = -5;
    acrn_gpu_direct_test_main();
#if GPU_TEST_ENABLE_RCS_STARTUP_RESET
    assert(rcs_resets == 1 && resets == 0 && continued == 0);
#else
    assert(rcs_resets == 0 && continued == 1);
#endif
    resets = continued = rcs_resets = 0;
    rcs_result = 0;
    reset_result = -5;
    acrn_gpu_direct_test_main();
#if GPU_TEST_ENABLE_BCS_STARTUP_RESET
    assert(resets == 1 && continued == 0);
#else
    assert(resets == 0 && continued == 1);
#endif
    reset_result = 0;
    resets = 0;
    acrn_gpu_direct_test_main();
#if GPU_TEST_ENABLE_BCS_STARTUP_RESET
    assert(resets == 1 && continued == 1);
#else
    assert(resets == 0 && continued == 2);
#endif
    resets = continued = rcs_resets = memory_observations = 0;
    memory_result = -4;
    acrn_gpu_direct_test_main();
#if GPU_TEST_ENABLE_RCS_MEMORY_OBSERVATION
    assert(memory_observations == 1 && continued == 0);
#else
    assert(memory_observations == 0 && continued == 1);
#endif
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-reset-entry-") as temp:
            cfile, binary = pathlib.Path(temp) / "test.c", pathlib.Path(temp) / "test"
            cfile.write_text(harness + entry + cases)
            for enabled, rcs_enabled, memory_enabled in itertools.product((0, 1), repeat=3):
                subprocess.run([compiler, "-std=c99", "-Wall", "-Wextra",
                                "-Wno-unused-variable", "-Werror",
                                "-DGPU_TEST_ENABLE_ENGINE_DIAGNOSTICS=1",
                                f"-DGPU_TEST_ENABLE_BCS_STARTUP_RESET={enabled}",
                                f"-DGPU_TEST_ENABLE_RCS_STARTUP_RESET={rcs_enabled}",
                                f"-DGPU_TEST_ENABLE_RCS_MEMORY_OBSERVATION={memory_enabled}",
                                str(cfile), "-o", str(binary)], check=True)
                subprocess.run([str(binary)], check=True)

    def test_reset_sequence_and_retained_failures(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        source = (ROOT / "i915_gpu_engine.c").read_text()
        reset = source[source.index("#define GPU_ENGINE_STARTUP_RESET_CTL"):]
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "i915_gpu_engine.h"
#define E_OK 0
#define GPU_ENGINE_FORCEWAKE_GT 0xA188U
#define GPU_ENGINE_FORCEWAKE_ACK_GT 0x130044U
#define GPU_ENGINE_FORCEWAKE_BIT 1U
typedef struct { uint32_t lo; } SYSTIM;
static int gpu_device;
static int gpu_display_started, gpu_engine_ggtt_saved_valid, gpu_engine_staged_valid;
static int gpu_engine_forcewake_owned, gpu_engine_reset_recovery;
static uint32_t ctl, gdrst, request, ack, clock_ms;
static unsigned writes, resets, cancelled, releases, lock_depth, pass_logs;
static int ready_error, release_error, acquire_error, fail_offset;
static int stuck_ready, stuck_reset, stuck_cancel, bad_delay, bad_time, frozen;
static int post_error;
static int fail_after_request, fail_reset_pass;
static void gpu_log(const char *s) {
    if (strstr(s, "BCS0 startup reset PASS")) pass_logs++;
}
static int i915_gpu_drv_lock(void) { lock_depth++; return 0; }
static void i915_gpu_drv_unlock(void) { assert(lock_depth == 1); lock_depth--; }
static int gpu_engine_journal_ready(void) {
    return gpu_engine_reset_recovery || gpu_engine_forcewake_owned ? -2 : 0;
}
static int gpu_engine_invalidate_ready(void) {
    assert(gpu_engine_forcewake_owned && ack == 1);
    return resets ? post_error : ready_error;
}
static int gpu_engine_wait_gt_ack(uint32_t expected) {
    assert(expected == 1);
    return acquire_error;
}
static int gpu_engine_release_gt(void) {
    releases++;
    if (release_error) return release_error;
    gpu_engine_forcewake_owned = 0; request = ack = 0; return 0;
}
static int tk_get_tim(SYSTIM *t) {
    if (bad_time) return -1;
    t->lo = clock_ms; return 0;
}
static int tk_dly_tsk(int ms) {
    assert(ms == 1);
    if (bad_delay) return -1;
    if (!frozen) clock_ms++;
    return 0;
}
static uint32_t gpu_test_read_reg(const void *dev, uint32_t offset) {
    (void)dev; assert(lock_depth);
    if ((int)offset == fail_offset) return UINT32_MAX;
    if (fail_after_request && gpu_engine_reset_recovery && offset == 0x220D0)
        return UINT32_MAX;
    switch (offset) {
    case 0xA188: return request;
    case 0x130044: return ack;
    case 0x220D0: return ctl;
    case 0x941C: return gdrst;
    default: assert(0); return 0;
    }
}
static void gpu_test_write_reg(const void *dev, uint32_t offset, uint32_t value) {
    (void)dev; assert(lock_depth && gpu_engine_forcewake_owned); writes++;
    if (offset == 0xA188) {
        assert(value == 0x10001); request = ack = 1;
    } else {
        assert(gpu_engine_reset_recovery);
        if (offset == 0x220D0) {
            if (value == 0x10001) {
                assert(!resets && !cancelled);
                ctl = stuck_ready ? 1 : 3;
            } else {
                assert(value == 0x10000 && resets == 2);
                cancelled++; ctl = stuck_cancel ? 3 : 0;
            }
        } else {
            assert(offset == 0x941C && value == 4 && ctl == 3);
            resets++; assert(resets <= 2);
            gdrst = stuck_reset || (int)resets == fail_reset_pass ? 4 : 0;
        }
    }
}
static void init(void) {
    gpu_display_started = gpu_engine_ggtt_saved_valid = gpu_engine_staged_valid = 0;
    gpu_engine_forcewake_owned = gpu_engine_reset_recovery = 0;
    ctl = gdrst = request = ack = clock_ms = 0;
    writes = resets = cancelled = releases = lock_depth = pass_logs = 0;
    ready_error = release_error = acquire_error = 0; fail_offset = -1;
    stuck_ready = stuck_reset = stuck_cancel = bad_delay = bad_time = frozen = 0;
    post_error = 0;
    fail_after_request = fail_reset_pass = 0;
}
'''
        cases = r'''
int main(void) {
    unsigned i;
    init();
    assert(i915_gpu_engine_startup_reset_bcs() == 0);
    assert(resets == 2 && cancelled == 1 && writes == 5 && releases == 1);
    assert(!gpu_engine_reset_recovery && !gpu_engine_forcewake_owned);
    assert(!lock_depth && pass_logs == 1);
    for (i = 0; i < 3; i++) {
        int *states[] = {&gpu_display_started, &gpu_engine_ggtt_saved_valid,
                        &gpu_engine_staged_valid};
        init(); *states[i] = 1;
        assert(i915_gpu_engine_startup_reset_bcs() == -2 && !writes && !lock_depth);
    }
    init(); request = 1;
    assert(i915_gpu_engine_startup_reset_bcs() == -6 && !writes);
    init(); ready_error = -6;
    assert(i915_gpu_engine_startup_reset_bcs() == -6);
    assert(writes == 1 && !gpu_engine_reset_recovery && releases == 1);
    init(); acquire_error = -5;
    assert(i915_gpu_engine_startup_reset_bcs() == -5 && releases == 1);
    init(); ctl = 4;
    assert(i915_gpu_engine_startup_reset_bcs() == -6 && writes == 1);
    init(); gdrst = 1;
    assert(i915_gpu_engine_startup_reset_bcs() == -6 && writes == 1);
    init(); fail_offset = 0x220D0;
    assert(i915_gpu_engine_startup_reset_bcs() == -4 && writes == 1);
    for (i = 0; i < 8; i++) {
        init();
        if (i == 0) stuck_ready = 1;
        if (i == 1) stuck_reset = 1;
        if (i == 2) stuck_cancel = 1;
        if (i == 3) bad_time = 1;
        if (i == 4) bad_delay = 1;
        if (i == 5) release_error = -5;
        if (i == 6) post_error = -4;
        if (i == 7) stuck_ready = frozen = 1;
        assert(i915_gpu_engine_startup_reset_bcs() < 0);
        assert(gpu_engine_reset_recovery && !lock_depth && !pass_logs);
        {
            unsigned before = writes;
            assert(i915_gpu_engine_startup_reset_bcs() == -2);
            assert(writes == before && !lock_depth);
        }
    }
    init(); stuck_ready = 1; clock_ms = UINT32_MAX - 2;
    assert(i915_gpu_engine_startup_reset_bcs() == -5 && gpu_engine_reset_recovery);
    init(); fail_after_request = 1;
    assert(i915_gpu_engine_startup_reset_bcs() == -4);
    assert(gpu_engine_reset_recovery && resets == 0 && releases == 1 && !pass_logs);
    init(); fail_reset_pass = 2;
    assert(i915_gpu_engine_startup_reset_bcs() == -5);
    assert(gpu_engine_reset_recovery && resets == 2 && !cancelled && !pass_logs);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-startup-reset-") as temp:
            cfile, binary = pathlib.Path(temp) / "test.c", pathlib.Path(temp) / "test"
            cfile.write_text(harness + reset + cases)
            subprocess.run([compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
