"""Host-test the standalone, read-only engine diagnostic entry point."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent


class ReadonlyEntryTest(unittest.TestCase):
    def test_standalone_entry_only_runs_raw_snapshot(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        source = (ROOT / "acrn_gpu_direct_test.c").read_text()
        start = source.index("int acrn_gpu_engine_readonly_test(void)")
        end = source.index("void acrn_gpu_direct_test_main(void)", start)
        entry = source[start:end]
        for forbidden in (
            "i915_gpu_drv_init",
            "i915_gpu_drv_shutdown",
            "i915_gpu_engine_diagnose_forcewake",
            "i915_gpu_engine_diagnose_memory",
            "i915_gpu_engine_diagnose_journal",
            "i915_gpu_drv_set_display_mode",
            "gpu_test_write",
            "gpu_test_write_reg",
            "present(",
        ):
            self.assertNotIn(forbidden, entry)

        harness = r'''
#include <assert.h>
typedef void (*i915_gpu_log_fn)(const char *);
static int log_set_calls, log_calls, diagnose_calls, diagnose_result;
static i915_gpu_log_fn installed_log;
void cst_puts(const char *s) { assert(s != 0); log_calls++; }
void i915_gpu_drv_set_log(i915_gpu_log_fn fn) {
    installed_log = fn;
    log_set_calls++;
}
int i915_gpu_engine_diagnose(void) { diagnose_calls++; return diagnose_result; }
int acrn_gpu_engine_readonly_test(void);
int main(void) {
    diagnose_result = 17;
#if GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS
    assert(acrn_gpu_engine_readonly_test() == 17);
    assert(diagnose_calls == 1 && log_calls == 1);
#else
    assert(acrn_gpu_engine_readonly_test() == -1);
    assert(diagnose_calls == 0 && log_calls == 1);
#endif
    assert(log_set_calls == 1 && installed_log == cst_puts);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-readonly-entry-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness + entry)
            for enabled in (0, 1):
                subprocess.run(
                    [
                        compiler,
                        "-std=c99",
                        "-Wall",
                        "-Wextra",
                        "-Werror",
                        f"-DGPU_TEST_ENABLE_ENGINE_DIAGNOSTICS={enabled}",
                        str(cfile),
                        "-o",
                        str(binary),
                    ],
                    check=True,
                )
                subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
