"""Compile the actual mock-only MOCS transaction and exercise recovery."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent


class MocsTransactionTest(unittest.TestCase):
    def test_capture_apply_and_fail_closed_recovery(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        source = (ROOT / "i915_gpu_engine.c").read_text()
        functions = source[source.index("int i915_gpu_engine_build_mocs("):
                           source.index("static int gpu_engine_plan_context(")]
        self.assertNotIn("gpu_test_write", functions)
        self.assertNotIn("gpu_test_read", functions)
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "i915_gpu_engine.h"
#define GPU_TEST_VENDOR_INTEL 0x8086U
#define GPU_TEST_DEVICE_ADL_N 0x46D2U
#define N I915_GPU_ENGINE_MOCS_REGISTERS
static unsigned logs;
static void gpu_log(const char *s) { assert(s); logs++; }
struct mock {
    uint32_t values[N], original[N], pending[N], queued[N], order[3 * N];
    unsigned reads, writes, syncs, ready_calls;
    unsigned fail_read, fail_write, fail_sync, mutate_read;
    int after_write, corrupt_write, ready_error, ignore_write;
    uint64_t generation;
};
static struct mock hw;
static struct i915_gpu_engine_mocs_transaction tx;
static unsigned index_for(uint32_t offset) {
    if (offset >= 0x4000 && offset <= 0x40FC) {
        assert((offset & 3) == 0);
        return (offset - 0x4000) / 4;
    }
    assert(offset >= 0xB020 && offset <= 0xB09C && (offset & 3) == 0);
    return 64 + (offset - 0xB020) / 4;
}
static int ready(void *ctx, uint64_t generation) {
    struct mock *m = ctx;
    m->ready_calls++;
    if (generation != m->generation) return -80;
    return m->ready_error;
}
static int read_value(void *ctx, uint32_t offset, uint32_t *value) {
    struct mock *m = ctx;
    unsigned i = index_for(offset);
    m->reads++;
    if (m->reads == m->fail_read) return -81;
    if (m->reads == m->mutate_read) m->values[i] ^= 0x80000000U;
    *value = m->values[i];
    return 0;
}
static int write_value(void *ctx, uint32_t offset, uint32_t value) {
    struct mock *m = ctx;
    unsigned i = index_for(offset);
    int fail = ++m->writes == m->fail_write;
    assert(m->writes <= 3 * N);
    m->order[m->writes - 1] = i;
    if (fail && !m->after_write) return -82;
    m->pending[i] = m->ignore_write ? m->values[i] :
        (fail && m->corrupt_write ? 0xDEADBEEFU : value);
    m->queued[i] = 1;
    return fail ? -82 : 0;
}
static int sync_values(void *ctx) {
    struct mock *m = ctx;
    unsigned i;
    if (++m->syncs == m->fail_sync) return -83;
    for (i = 0; i < N; i++) {
        if (m->queued[i]) m->values[i] = m->pending[i];
        m->queued[i] = 0;
    }
    return 0;
}
static void log_value(void *ctx, const char *s) { assert(ctx == &hw); gpu_log(s); }
static struct i915_gpu_engine_mocs_io io = {
    &hw, ready, read_value, write_value, sync_values, log_value
};
static void reset(void) {
    unsigned i;
    memset(&hw, 0, sizeof(hw));
    memset(&tx, 0, sizeof(tx));
    hw.generation = 42;
    for (i = 0; i < N; i++)
        hw.original[i] = hw.values[i] = i == 0 ? UINT32_MAX : 0xA5000000U | i;
}
static void prepare(void) {
    unsigned reads = hw.reads, writes = hw.writes;
    assert(i915_gpu_engine_mocs_prepare(&tx, &io, 0x8086, 0x46D2, 42) == 0);
    assert(tx.state == I915_GPU_ENGINE_TX_PREPARED && tx.generation == 42);
    assert(hw.reads == reads + 2 * N && hw.writes == writes);
}
static void restored(void) {
    unsigned i;
    assert(tx.state == I915_GPU_ENGINE_TX_RESTORED);
    assert(tx.attempted_registers == 0);
    for (i = 0; i < N; i++) {
        assert(hw.values[i] == hw.original[i]);
        assert(!hw.queued[i]);
    }
}
'''
        cases = r'''
int main(void) {
    struct i915_gpu_engine_mocs_transaction saved;
    struct i915_gpu_engine_mocs_io bad;
    struct i915_gpu_engine_mocs_image image;
    unsigned i, pass, writes, reads;
    reset();
    saved = tx;
    assert(i915_gpu_engine_mocs_prepare(NULL, &io, 0x8086, 0x46D2, 42) == -1);
    assert(i915_gpu_engine_mocs_prepare(&tx, NULL, 0x8086, 0x46D2, 42) == -1);
    assert(i915_gpu_engine_mocs_prepare(&tx, &io, 0x8086, 0x46D2, 0) == -1);
    assert(i915_gpu_engine_mocs_prepare(&tx, &io, 0, 0x46D2, 42) == -3);
    assert(i915_gpu_engine_mocs_prepare(&tx, &io, 0x8086, 0, 42) == -3);
    bad = io; bad.ready = NULL;
    assert(i915_gpu_engine_mocs_prepare(&tx, &bad, 0x8086, 0x46D2, 42) == -1);
    bad = io; bad.read = NULL;
    assert(i915_gpu_engine_mocs_prepare(&tx, &bad, 0x8086, 0x46D2, 42) == -1);
    bad = io; bad.write = NULL;
    assert(i915_gpu_engine_mocs_prepare(&tx, &bad, 0x8086, 0x46D2, 42) == -1);
    bad = io; bad.sync = NULL;
    assert(i915_gpu_engine_mocs_prepare(&tx, &bad, 0x8086, 0x46D2, 42) == -1);
    bad = io; bad.log = NULL;
    assert(i915_gpu_engine_mocs_prepare(&tx, &bad, 0x8086, 0x46D2, 42) == -1);
    assert(memcmp(&saved, &tx, sizeof(tx)) == 0 && hw.reads == 0);
    assert(i915_gpu_engine_mocs_apply(NULL) == -2);
    assert(i915_gpu_engine_mocs_restore(NULL) == -2);
    assert(i915_gpu_engine_mocs_apply(&tx) == -2);
    assert(i915_gpu_engine_mocs_restore(&tx) == -2);

    for (i = 1; i <= 2 * N; i++) {
        reset(); saved = tx; hw.fail_read = i;
        assert(i915_gpu_engine_mocs_prepare(&tx, &io, 0x8086, 0x46D2, 42) == -81);
        assert(memcmp(&tx, &saved, sizeof(tx)) == 0 && !hw.writes);
    }
    reset(); saved = tx; hw.mutate_read = N + 1;
    assert(i915_gpu_engine_mocs_prepare(&tx, &io, 0x8086, 0x46D2, 42) == -4);
    assert(memcmp(&tx, &saved, sizeof(tx)) == 0);
    reset(); saved = tx; hw.ready_error = -80;
    assert(i915_gpu_engine_mocs_prepare(&tx, &io, 0x8086, 0x46D2, 42) == -80);
    assert(memcmp(&tx, &saved, sizeof(tx)) == 0 && !hw.reads);
    reset(); saved = tx; hw.fail_sync = 1;
    assert(i915_gpu_engine_mocs_prepare(&tx, &io, 0x8086, 0x46D2, 42) == -83);
    assert(memcmp(&tx, &saved, sizeof(tx)) == 0 && !hw.reads);

    reset(); prepare(); saved = tx;
    assert(i915_gpu_engine_mocs_prepare(&tx, &io, 0x8086, 0x46D2, 42) == -2);
    assert(memcmp(&tx, &saved, sizeof(tx)) == 0);
    assert(i915_gpu_engine_mocs_restore(&tx) == 0);
    restored(); assert(hw.writes == 0);
    prepare();
    assert(i915_gpu_engine_mocs_apply(&tx) == 0);
    assert(tx.state == I915_GPU_ENGINE_TX_ACTIVE && tx.attempted_registers == N);
    assert(i915_gpu_engine_build_mocs(0x8086, 0x46D2, &image) == 0);
    for (i = 0; i < N; i++) {
        uint32_t target = i < 64 ? image.global[i] : image.l3[i - 64];
        assert(hw.values[i] == target && hw.order[i] == i);
    }
    assert(i915_gpu_engine_mocs_apply(&tx) == -2);
    assert(i915_gpu_engine_mocs_prepare(&tx, &io, 0x8086, 0x46D2, 42) == -2);
    assert(i915_gpu_engine_mocs_restore(&tx) == 0);
    restored();
    for (i = 0; i < N; i++) assert(hw.order[N + i] == N - i - 1);

    for (pass = 0; pass < 2; pass++) {
        for (i = 1; i <= N; i++) {
            reset(); prepare(); hw.fail_write = i; hw.after_write = pass;
            assert(i915_gpu_engine_mocs_apply(&tx) == -82);
            assert(tx.state == I915_GPU_ENGINE_TX_RECOVERY);
            assert(tx.attempted_registers == i);
            assert(i915_gpu_engine_mocs_apply(&tx) == -2);
            assert(i915_gpu_engine_mocs_restore(&tx) == 0);
            restored();
        }
    }
    /* Unknown partial-write values block every restore write. */
    reset(); prepare(); hw.fail_write = 65; hw.after_write = hw.corrupt_write = 1;
    assert(i915_gpu_engine_mocs_apply(&tx) == -82);
    writes = hw.writes;
    assert(i915_gpu_engine_mocs_restore(&tx) == -6);
    assert(hw.writes == writes && tx.state == I915_GPU_ENGINE_TX_RECOVERY);
    assert(hw.values[64] == 0xDEADBEEF);

    reset(); prepare(); hw.generation++;
    reads = hw.reads;
    assert(i915_gpu_engine_mocs_apply(&tx) == -80);
    assert(i915_gpu_engine_mocs_restore(&tx) == -80);
    assert(hw.reads == reads && !hw.writes);
    reset(); prepare(); hw.values[95] ^= 1;
    assert(i915_gpu_engine_mocs_apply(&tx) == -4 && !hw.writes);
    reset(); prepare(); hw.mutate_read = hw.reads + N + 2;
    assert(i915_gpu_engine_mocs_apply(&tx) == -6);
    assert(tx.state == I915_GPU_ENGINE_TX_RECOVERY && hw.writes == 1);
    writes = hw.writes;
    assert(i915_gpu_engine_mocs_restore(&tx) == -6 && hw.writes == writes);

    for (i = 1; i <= 3 * N; i++) {
        reset(); prepare(); hw.fail_read = hw.reads + i;
        assert(i915_gpu_engine_mocs_apply(&tx) == -81);
        assert(tx.state == (i <= N + 1 ? I915_GPU_ENGINE_TX_PREPARED :
                                                     I915_GPU_ENGINE_TX_RECOVERY));
        assert(i915_gpu_engine_mocs_restore(&tx) == 0);
        restored();
    }
    for (pass = 0; pass < 2; pass++) {
        reset(); prepare(); hw.fail_sync = hw.syncs + 1 + pass;
        assert(i915_gpu_engine_mocs_apply(&tx) == -83);
        assert(tx.state == (pass ? I915_GPU_ENGINE_TX_RECOVERY :
                                 I915_GPU_ENGINE_TX_PREPARED));
        assert(i915_gpu_engine_mocs_restore(&tx) == 0);
        restored();
    }
    /* Restore failures remain retryable, including queued writes. */
    for (pass = 0; pass < 2; pass++) {
        for (i = 1; i <= N; i++) {
            reset(); prepare(); assert(i915_gpu_engine_mocs_apply(&tx) == 0);
            hw.fail_write = hw.writes + i; hw.after_write = pass;
            assert(i915_gpu_engine_mocs_restore(&tx) == -82);
            assert(tx.state == I915_GPU_ENGINE_TX_RECOVERY);
            assert(i915_gpu_engine_mocs_restore(&tx) == 0);
            restored();
        }
    }
    for (i = 1; i <= 3 * N; i++) {
        reset(); prepare(); assert(i915_gpu_engine_mocs_apply(&tx) == 0);
        hw.fail_read = hw.reads + i;
        assert(i915_gpu_engine_mocs_restore(&tx) == -81);
        assert(tx.state == I915_GPU_ENGINE_TX_RECOVERY);
        assert(i915_gpu_engine_mocs_restore(&tx) == 0);
        restored();
    }
    for (pass = 0; pass < 2; pass++) {
        reset(); prepare(); assert(i915_gpu_engine_mocs_apply(&tx) == 0);
        hw.fail_sync = hw.syncs + 1 + pass;
        assert(i915_gpu_engine_mocs_restore(&tx) == -83);
        assert(tx.state == I915_GPU_ENGINE_TX_RECOVERY);
        assert(i915_gpu_engine_mocs_restore(&tx) == 0);
        restored();
    }
    reset(); prepare(); assert(i915_gpu_engine_mocs_apply(&tx) == 0);
    hw.ready_error = -80; writes = hw.writes;
    assert(i915_gpu_engine_mocs_restore(&tx) == -80 && hw.writes == writes);
    hw.ready_error = 0; hw.values[95] = 0xDEADBEEF;
    assert(i915_gpu_engine_mocs_restore(&tx) == -6 && hw.writes == writes);
    /* A successful callback does not replace final value verification. */
    reset(); prepare(); hw.ignore_write = 1;
    assert(i915_gpu_engine_mocs_apply(&tx) == -4);
    assert(tx.state == I915_GPU_ENGINE_TX_RECOVERY);
    hw.ignore_write = 0;
    assert(i915_gpu_engine_mocs_restore(&tx) == 0);
    restored();
    reset(); prepare(); assert(i915_gpu_engine_mocs_apply(&tx) == 0);
    hw.ignore_write = 1;
    assert(i915_gpu_engine_mocs_restore(&tx) == -4);
    assert(tx.state == I915_GPU_ENGINE_TX_RECOVERY);
    hw.ignore_write = 0;
    assert(i915_gpu_engine_mocs_restore(&tx) == 0);
    restored();
    reset(); prepare(); hw.mutate_read = hw.reads + 2 * N + 1;
    assert(i915_gpu_engine_mocs_apply(&tx) == -4);
    writes = hw.writes;
    assert(i915_gpu_engine_mocs_restore(&tx) == -6 && hw.writes == writes);
    assert(logs > 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-mocs-tx-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness + functions + cases)
            subprocess.run([compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
