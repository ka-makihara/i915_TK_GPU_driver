"""Host-only tests of the engine journal; never accesses GPU hardware."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parent


class JournalTest(unittest.TestCase):
    def test_ggtt_bcs_tlb_probes_and_cleanup(self):
        compiler = shutil.which("cc")
        if compiler is None:
            self.fail("A host C compiler is required for mock-MMIO validation")
        source = (ROOT / "i915_gpu_engine.c").read_text()
        fragment = source[source.index("#define GPU_ENGINE_GFX_FLSH_CNTL"):
                          source.index("#define GPU_ENGINE_STARTUP_RESET_CTL")]
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "i915_gpu_engine.h"
#define GPU_ENGINE_BCS_BASE 0x22000U
#define GPU_ENGINE_BCS_MI_MODE 0x2209CU
#define GPU_ENGINE_BCS_MODE 0x2229CU
#define GPU_ENGINE_STOP_BIT 0x100U
#define GPU_ENGINE_IDLE_BIT 0x200U
#define GPU_ENGINE_PREFETCH_BIT 0x400U
#define GPU_ENGINE_GUC_STATUS 0xC000U
#define GPU_ENGINE_FORCEWAKE_GT 0xA188U
#define GPU_ENGINE_FORCEWAKE_ACK_GT 0x130044U
#define GPU_ENGINE_FORCEWAKE_BIT 1U
#define GPU_ENGINE_FORCEWAKE_MASK 0x10000U
#define GPU_TEST_VENDOR_INTEL 0x8086U
#define GPU_TEST_DEVICE_ADL_N 0x46D2U
#define E_OK 0
typedef struct { uint32_t lo; } SYSTIM;
static struct {
    void *bar0_virt;
    uint32_t vendor_id, device_id;
} gpu_device;
static int gpu_device_ready, gpu_display_started;
static int gpu_engine_forcewake_owned, gpu_engine_stop_owned;
static int gpu_engine_3d_forcewake_pending;
static int gpu_engine_tlb_pending;
static uint32_t ack, request, guc, dma, ctl, hws, mi, mode, flush;
static unsigned writes, flush_reads, releases, stops, unlocks;
static int bad_read, bad_posting, stop_error, release_error, observed;
static uint32_t bcs_tlb, oa_tlb, clock_ms;
static unsigned tlb_writes, time_calls, delays;
static int busy_reads, stuck, bad_after_request, bad_time_at, bad_delay;
static int frozen_time, tlb_pass;
static void gpu_log(const char *s) {
    if (strstr(s, "phase 6 OBSERVED")) observed++;
    if (strstr(s, "phase 7 PASS")) tlb_pass++;
    assert(!strstr(s, "phase 6 PASS"));
}
static int tk_get_tim(SYSTIM *t) {
    time_calls++;
    if ((int)time_calls == bad_time_at) return -1;
    t->lo = clock_ms; return 0;
}
static int tk_dly_tsk(int ms) {
    delays++;
    if (bad_delay) return -1;
    if (!frozen_time) clock_ms += (uint32_t)ms;
    return 0;
}
static void gpu_engine_log_hex(const char *s, uint32_t v) {(void)s; (void)v;}
static int i915_gpu_drv_lock(void) {return 0;}
static void i915_gpu_drv_unlock(void) {unlocks++;}
static uint32_t gpu_test_read_reg(const void *dev, uint32_t offset) {
    (void)dev;
    if ((int)offset == bad_read) return UINT32_MAX;
    if (tlb_writes && (int)offset == bad_after_request) return UINT32_MAX;
    switch (offset) {
    case 0xA188: return request;
    case 0x130044: return ack;
    case 0xC000: return guc;
    case 0xC314: return dma;
    case 0x2203C: return ctl;
    case 0x22080: return hws;
    case 0x2209C: return mi;
    case 0x2229C: return mode;
    case 0xCEE4:
        if (tlb_writes) {
            if (stuck) return bcs_tlb | 1U;
            if (busy_reads > 0) { busy_reads--; return bcs_tlb | 1U; }
            bcs_tlb &= ~1U;
        }
        return bcs_tlb;
    case 0xCEEC: return oa_tlb;
    case 0x101008:
        flush_reads++;
        return bad_posting && writes ? UINT32_MAX : flush;
    default: assert(0); return 0;
    }
}
static void gpu_test_write_reg(const void *dev, uint32_t offset, uint32_t v) {
    (void)dev;
    assert(gpu_engine_forcewake_owned);
    if (offset == 0xA188) {
        assert(v == 0x10001U);
        request = ack = 1;
    } else if (offset == 0x101008) {
        assert(offset == 0x101008 && v == 1);
        assert(!gpu_display_started && !gpu_engine_stop_owned && ack == 1);
        writes++;
    } else {
        assert((offset == 0xCEE4 || offset == 0xCEEC) && v == 1);
        assert(gpu_engine_tlb_pending && !gpu_display_started &&
               !gpu_engine_stop_owned && ack == 1);
        assert(offset == (tlb_writes == 0 ? 0xCEE4U : 0xCEECU));
        assert(tlb_writes < 2);
        if (offset == 0xCEE4) bcs_tlb |= 1;
        tlb_writes++;
    }
}
static int gpu_engine_wait_gt_ack(uint32_t expected) {
    return ack == expected ? 0 : -5;
}
static int gpu_engine_release_gt(void) {
    releases++;
    if (release_error) return release_error;
    gpu_engine_forcewake_owned = 0; request = ack = 0; return 0;
}
int i915_gpu_engine_snapshot(struct i915_gpu_engine_snapshot *s) {
    (void)s; return 0;
}
static void gpu_engine_log_snapshot(const struct i915_gpu_engine_snapshot *s) {
    (void)s;
}
static int gpu_engine_observe_handoff(void) {return 0;}
int i915_gpu_engine_attach_lifecycle(void) {return 0;}
static int gpu_engine_probe_stop(void) {
    stops++;
    return stop_error;
}
static void init(void) {
    gpu_device.bar0_virt = &gpu_device;
    gpu_device.vendor_id = 0x8086; gpu_device.device_id = 0x46D2;
    gpu_device_ready = gpu_engine_forcewake_owned = 1;
    gpu_display_started = gpu_engine_stop_owned = 0;
    guc = ack = 1; mi = 0x200;
    dma = ctl = hws = mode = flush = request = 0;
    writes = flush_reads = releases = stops = unlocks = 0;
    bad_read = -1; bad_posting = stop_error = release_error = observed = 0;
    gpu_engine_tlb_pending = 0;
    bcs_tlb = oa_tlb = clock_ms = tlb_writes = time_calls = delays = 0;
    busy_reads = stuck = bad_time_at = bad_delay = frozen_time = tlb_pass = 0;
    bad_after_request = -1;
}
'''
        cases = r'''
int main(void) {
    unsigned i;
    const uint32_t offsets[] = {
        0x130044, 0xC000, 0xC314, 0x2203C, 0x22080, 0x2209C,
        0x2229C, 0x101008
    };
    init();
    assert(gpu_engine_probe_ggtt_invalidate() == 0);
    assert(writes == 1 && flush_reads == 2 && observed == 1);
    init(); flush = 1;
    assert(gpu_engine_probe_ggtt_invalidate() == 0 && writes == 1);
    init(); gpu_engine_forcewake_owned = 0;
    assert(gpu_engine_probe_ggtt_invalidate() == -2 && !writes);
    init(); gpu_engine_stop_owned = 1;
    assert(gpu_engine_probe_ggtt_invalidate() == -2 && !writes);
    init(); gpu_display_started = 1;
    assert(gpu_engine_probe_ggtt_invalidate() == -2 && !writes);
    for (i = 0; i < sizeof(offsets) / sizeof(offsets[0]); i++) {
        init(); bad_read = (int)offsets[i];
        assert(gpu_engine_probe_ggtt_invalidate() == -4 && !writes);
    }
    init(); ack = 0;
    assert(gpu_engine_probe_ggtt_invalidate() == -4 && !writes);
    init(); guc = 0;
    assert(gpu_engine_probe_ggtt_invalidate() == -6 && !writes);
    init(); dma = 1;
    assert(gpu_engine_probe_ggtt_invalidate() == -6 && !writes);
    init(); ctl = 1;
    assert(gpu_engine_probe_ggtt_invalidate() == -6 && !writes);
    init(); hws = 4096;
    assert(gpu_engine_probe_ggtt_invalidate() == -6 && !writes);
    init(); mi = 0;
    assert(gpu_engine_probe_ggtt_invalidate() == -6 && !writes);
    init(); mi |= 0x100;
    assert(gpu_engine_probe_ggtt_invalidate() == -6 && !writes);
    init(); mode = 8;
    assert(gpu_engine_probe_ggtt_invalidate() == -6 && !writes);
    init(); mode = 0x400;
    assert(gpu_engine_probe_ggtt_invalidate() == -6 && !writes);
    init(); bad_posting = 1;
    assert(gpu_engine_probe_ggtt_invalidate() == -4 && writes == 1 && !observed);
    init(); gpu_engine_forcewake_owned = 0; ack = 0;
    assert(i915_gpu_engine_diagnose_forcewake() == 0);
    assert(stops == 1 && writes == 1 && releases == 1 && unlocks == 1);
    assert(!gpu_engine_forcewake_owned && observed == 1);
    assert(tlb_writes == 2 && tlb_pass == 1 && !gpu_engine_tlb_pending);
    init(); gpu_engine_forcewake_owned = 0; ack = 0; bad_posting = 1;
    assert(i915_gpu_engine_diagnose_forcewake() == -4);
    assert(writes == 1 && releases == 1 && !gpu_engine_forcewake_owned);
    init(); gpu_engine_forcewake_owned = 0; ack = 0; stop_error = -4;
    assert(i915_gpu_engine_diagnose_forcewake() == -4);
    assert(!writes && releases == 1);
    init(); gpu_engine_forcewake_owned = 0; ack = 0; gpu_display_started = 1;
    assert(i915_gpu_engine_diagnose_forcewake() == -2);
    assert(!writes && !stops && !releases && !request && unlocks == 1);
    init(); gpu_engine_forcewake_owned = 0; ack = 0;
    gpu_engine_stop_owned = 1; stop_error = -2;
    gpu_display_started = 1;
    assert(i915_gpu_engine_diagnose_forcewake() == -2);
    assert(!writes && !flush_reads && stops == 1 && releases == 1);
    init(); gpu_engine_forcewake_owned = 0; ack = 0; release_error = -5;
    assert(i915_gpu_engine_diagnose_forcewake() == -5);
    assert(gpu_engine_forcewake_owned && writes == 1);
    release_error = 0;
    assert(i915_gpu_engine_diagnose_forcewake() == -2);
    assert(!gpu_engine_forcewake_owned && writes == 1 && releases == 2);
    init();
    assert(gpu_engine_probe_bcs_tlb() == 0);
    assert(tlb_writes == 2 && !gpu_engine_tlb_pending && tlb_pass == 1);
    init(); busy_reads = 3;
    assert(gpu_engine_probe_bcs_tlb() == 0 && delays == 3);
    init(); busy_reads = 4;
    assert(gpu_engine_probe_bcs_tlb() == 0 && delays == 4);
    init(); clock_ms = UINT32_MAX - 1; busy_reads = 3;
    assert(gpu_engine_probe_bcs_tlb() == 0 && delays == 3 && clock_ms == 1);
    for (i = 0; i < 7; i++) {
        init(); bad_read = (int)offsets[i];
        assert(gpu_engine_probe_bcs_tlb() == -4 && !tlb_writes);
    }
    init(); bad_read = 0xCEE4;
    assert(gpu_engine_probe_bcs_tlb() == -4 && !tlb_writes);
    init(); bad_read = 0xCEEC;
    assert(gpu_engine_probe_bcs_tlb() == -4 && !tlb_writes);
    {
        uint32_t *const regs[] = { &guc, &dma, &ctl, &hws, &mi, &mi, &mode, &mode };
        const uint32_t values[] = { 0, 1, 1, 4096, 0, 0x300, 8, 0x400 };
        for (i = 0; i < sizeof(values) / sizeof(values[0]); i++) {
            init(); *regs[i] = values[i];
            assert(gpu_engine_probe_bcs_tlb() == -6 && !tlb_writes);
        }
    }
    init(); gpu_engine_forcewake_owned = 0;
    assert(gpu_engine_probe_bcs_tlb() == -2 && !tlb_writes);
    init(); gpu_engine_stop_owned = 1;
    assert(gpu_engine_probe_bcs_tlb() == -2 && !tlb_writes);
    init(); gpu_display_started = 1;
    assert(gpu_engine_probe_bcs_tlb() == -2 && !tlb_writes);
    init(); ack = 0;
    assert(gpu_engine_probe_bcs_tlb() == -4 && !tlb_writes);
    init(); bcs_tlb = 1;
    assert(gpu_engine_probe_bcs_tlb() == -6 && !tlb_writes);
    init(); oa_tlb = 1;
    assert(gpu_engine_probe_bcs_tlb() == -6 && !tlb_writes);
    init(); gpu_engine_tlb_pending = 1;
    assert(gpu_engine_probe_bcs_tlb() == -2 && !tlb_writes);
    assert(gpu_engine_probe_ggtt_invalidate() == -2 && !writes);
    init(); bad_time_at = 1;
    assert(gpu_engine_probe_bcs_tlb() == -7 && !tlb_writes);
    init(); bad_time_at = 2;
    assert(gpu_engine_probe_bcs_tlb() == -7 && tlb_writes == 2);
    assert(gpu_engine_tlb_pending && !tlb_pass);
    init(); busy_reads = 1; bad_time_at = 3;
    assert(gpu_engine_probe_bcs_tlb() == -7 && gpu_engine_tlb_pending);
    init(); busy_reads = 1; bad_delay = 1;
    assert(gpu_engine_probe_bcs_tlb() == -7 && gpu_engine_tlb_pending);
    init(); stuck = 1;
    assert(gpu_engine_probe_bcs_tlb() == -5 && delays == 4);
    assert(gpu_engine_tlb_pending && !tlb_pass);
    init(); stuck = frozen_time = 1;
    assert(gpu_engine_probe_bcs_tlb() == -5 && delays == 4);
    assert(gpu_engine_tlb_pending);
    init(); bad_after_request = 0xCEEC;
    assert(gpu_engine_probe_bcs_tlb() == -4 && tlb_writes == 2);
    assert(gpu_engine_tlb_pending && !tlb_pass);
    init(); bad_after_request = 0xCEE4;
    assert(gpu_engine_probe_bcs_tlb() == -4 && gpu_engine_tlb_pending);
    init(); gpu_engine_forcewake_owned = 0; ack = 0; stuck = 1;
    assert(i915_gpu_engine_diagnose_forcewake() == -5);
    assert(tlb_writes == 2 && releases == 1 && gpu_engine_tlb_pending);
    assert(!gpu_engine_forcewake_owned && writes == 1 && stops == 1);
    assert(i915_gpu_engine_diagnose_forcewake() == -5);
    assert(tlb_writes == 2 && releases == 2 && gpu_engine_tlb_pending);
    assert(writes == 1 && stops == 1);
    stuck = 0; gpu_display_started = 1;
    assert(i915_gpu_engine_diagnose_forcewake() == -2);
    assert(!gpu_engine_tlb_pending && !gpu_engine_forcewake_owned);
    assert(tlb_writes == 2 && releases == 3 && !tlb_pass);
    gpu_display_started = 0;
    init(); gpu_engine_tlb_pending = 1; ack = 0;
    assert(gpu_engine_wait_bcs_tlb() == -4 && gpu_engine_tlb_pending);
    init();
    assert(gpu_engine_wait_bcs_tlb() == -2);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-ggtt-probe-") as temp:
            path = pathlib.Path(temp)
            cfile = path / "test.c"
            binary = path / "test"
            cfile.write_text(harness + fragment + cases)
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_bcs_stop_probe(self):
        compiler = shutil.which("cc")
        if compiler is None:
            self.fail("A host C compiler is required for mock-MMIO validation")
        source = (ROOT / "i915_gpu_engine.c").read_text()
        start = source.index("#define GPU_ENGINE_BCS_MI_MODE")
        end = source.index("#define GPU_ENGINE_GFX_FLSH_CNTL", start)
        fragment = source[start:end]
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include "i915_gpu_engine.h"
#define GPU_ENGINE_BCS_BASE 0x22000U
#define GPU_ENGINE_GUC_STATUS 0xC000U
#define GPU_ENGINE_FORCEWAKE_ACK_GT 0x130044U
#define GPU_ENGINE_FORCEWAKE_BIT 1U
#define GPU_ENGINE_FORCEWAKE_TIMEOUT_MS 100U
#define E_OK 0
typedef struct {uint32_t lo;} SYSTIM;
static int gpu_device, gpu_engine_forcewake_owned = 1, gpu_engine_stop_owned;
static uint32_t gpu_engine_stop_original_mi, gpu_engine_stop_original_mode;
static uint32_t mi, mode, guc, dma, ctl, hws, ack, clock_ms, writes;
static int idle, bad_latch, bad_restore, bad_read, bad_time, bad_delay;
static void gpu_log(const char *s) {(void)s;}
static void gpu_engine_log_hex(const char *s, uint32_t v) {(void)s; (void)v;}
static int tk_get_tim(SYSTIM *t) {
    if (bad_time) return -1;
    t->lo = clock_ms; return 0;
}
static int tk_dly_tsk(int ms) {
    if (bad_delay) return -1;
    clock_ms += (uint32_t)ms; return 0;
}
static uint32_t gpu_test_read_reg(const void *dev, uint32_t offset) {
    (void)dev;
    if ((int)offset == bad_read) return UINT32_MAX;
    switch (offset) {
    case 0x130044: return ack;
    case 0x2209C: return mi | (idle ? 0x200U : 0);
    case 0x2229C: return mode;
    case 0xC000: return guc;
    case 0xC314: return dma;
    case 0x2203C: return ctl;
    case 0x22080: return hws;
    default: assert(0); return 0;
    }
}
static void gpu_test_write_reg(const void *dev, uint32_t offset, uint32_t value) {
    uint32_t *reg;
    uint32_t mask = value >> 16;
    (void)dev;
    assert(gpu_engine_stop_owned && gpu_engine_forcewake_owned && ack == 1);
    assert(offset == 0x2209C || offset == 0x2229C);
    assert(mask == (offset == 0x2209C ? 0x100U : 0x400U));
    writes++;
    reg = offset == 0x2209C ? &mi : &mode;
    if ((value & mask) ? bad_latch : bad_restore) return;
    *reg = (*reg & ~mask) | (value & mask);
}
static void init(void) {
    gpu_engine_stop_owned = 0;
    mi = 0x40; mode = 0x20; guc = ack = 1;
    dma = ctl = hws = clock_ms = writes = 0;
    idle = 1; bad_read = -1;
    bad_latch = bad_restore = bad_time = bad_delay = 0;
    gpu_engine_forcewake_owned = 1;
}
'''
        cases = r'''
int main(void) {
    init();
    assert(gpu_engine_probe_stop() == 0);
    assert(writes == 4 && mi == 0x40 && mode == 0x20 && !gpu_engine_stop_owned);
    init(); guc = 0;
    assert(gpu_engine_probe_stop() == -6 && !writes);
    init(); dma = 1;
    assert(gpu_engine_probe_stop() == -6 && !writes);
    init(); ctl = 1;
    assert(gpu_engine_probe_stop() == -6 && !writes);
    init(); hws = 4096;
    assert(gpu_engine_probe_stop() == -6 && !writes);
    init(); mode |= 8;
    assert(gpu_engine_probe_stop() == -6 && !writes);
    init(); mi |= 0x100;
    assert(gpu_engine_probe_stop() == -6 && !writes);
    init(); mode |= 0x400;
    assert(gpu_engine_probe_stop() == -6 && !writes);
    init(); gpu_engine_forcewake_owned = 0;
    assert(gpu_engine_probe_stop() == -2 && !writes);
    init(); ack = UINT32_MAX;
    assert(gpu_engine_probe_stop() == -4 && !writes);
    init(); ack = 0;
    assert(gpu_engine_probe_stop() == -4 && !writes);
    init(); bad_read = 0x22080;
    assert(gpu_engine_probe_stop() == -4 && !writes);
    init(); bad_time = 1;
    assert(gpu_engine_probe_stop() == -7 && !writes);
    init(); idle = 0;
    assert(gpu_engine_probe_stop() == -5 && clock_ms == 100);
    assert(mi == 0x40 && mode == 0x20 && !gpu_engine_stop_owned);
    init(); idle = 0; bad_delay = 1;
    assert(gpu_engine_probe_stop() == -7);
    assert(mi == 0x40 && mode == 0x20 && !gpu_engine_stop_owned);
    init(); bad_latch = 1;
    assert(gpu_engine_probe_stop() == -4);
    assert(!gpu_engine_stop_owned && writes == 4);
    init(); bad_restore = 1;
    assert(gpu_engine_probe_stop() == -4);
    assert(gpu_engine_stop_owned && mi == 0x140 && mode == 0x420);
    assert(gpu_engine_probe_stop() == -4 && gpu_engine_stop_owned);
    bad_restore = 0;
    {
        uint32_t before = writes;
        assert(gpu_engine_probe_stop() == -2);
        assert(writes == before + 2 && !gpu_engine_stop_owned);
        assert(mi == 0x40 && mode == 0x20);
    }
    assert(gpu_engine_probe_stop() == 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-stop-") as temp:
            path = pathlib.Path(temp)
            cfile = path / "test.c"
            binary = path / "test"
            cfile.write_text(harness + fragment + cases)
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_integrated_validation(self):
        compiler = shutil.which("cc")
        if compiler is None:
            self.fail("A host C compiler is required for mock-MMIO validation")
        source = (ROOT / "i915_gpu_engine.c").read_text()
        start = source.index("static int gpu_engine_tx_error(")
        end = source.index("static struct i915_gpu_engine_ggtt_image", start)
        fragment = source[start:end]
        self.assertNotIn("gpu_test_write", fragment)
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "i915_gpu_engine.h"
static void gpu_log(const char *s) {(void)s;}
static struct i915_gpu_engine_validation validation;
static struct i915_gpu_engine_ggtt_image original, target;
struct mock {
    uint64_t ptes[4];
    uint32_t data[16384], initial[16384];
    unsigned pte_writes, memory_writes, memory_reads, ready_calls;
    int bad_apply, bad_memory, bad_restore, bad_pte_restore;
    int memory_busy, map_busy, map_sync_error;
    int change_on_memory_quiet, fail_target_read;
};
static int quiet(void *context) {
    struct mock *m = context;
    if (validation.mapping.state == I915_GPU_ENGINE_TX_ACTIVE &&
        m->change_on_memory_quiet)
        m->ptes[1] ^= 0x100U;
    return m->map_busy ? -6 : 0;
}
static int pte_read(void *context, uint32_t aperture, uint32_t page, uint64_t *value) {
    struct mock *m = context;
    assert(aperture == 0x2000000U && page < 4);
    if (validation.mapping.state == I915_GPU_ENGINE_TX_ACTIVE &&
        m->fail_target_read) return -4;
    *value = m->ptes[page]; return 0;
}
static int pte_write(void *context, uint32_t aperture, uint32_t page, uint64_t value) {
    struct mock *m = context;
    assert(aperture == 0x2000000U && page < 4);
    assert(!validation.memory.recovery_required);
    m->pte_writes++;
    m->ptes[page] = value;
    if (m->bad_apply && value == target.ptes[page]) return -4;
    if (m->bad_pte_restore && value == original.ptes[page]) return -5;
    return 0;
}
static int pte_sync(void *context) {
    struct mock *m = context;
    return m->map_sync_error;
}
static void log_error(void *context, const char *s) {(void)context; (void)s;}
static int memory_ready(void *context) {
    struct mock *m = context;
    assert(validation.mapping.state == I915_GPU_ENGINE_TX_ACTIVE);
    m->ready_calls++;
    return m->memory_busy ? -6 : 0;
}
static int memory_read(void *context, uint32_t offset, uint32_t *value) {
    struct mock *m = context;
    unsigned word = (offset - 0x2001000U) / 4U;
    assert(offset >= 0x2001000U && word < 2048);
    m->memory_reads++;
    *value = m->data[word]; return 0;
}
static int memory_write(void *context, uint32_t offset, uint32_t value) {
    struct mock *m = context;
    unsigned word = (offset - 0x2001000U) / 4U;
    assert(offset >= 0x2001000U && word < 2048);
    m->memory_writes++;
    m->data[word] = value;
    if (m->ready_calls == 1 && m->bad_memory) return -4;
    if (m->ready_calls >= 2 && m->bad_restore) return -7;
    return 0;
}
static int memory_sync(void *context) {(void)context; return 0;}
static void init(struct mock *m) {
    unsigned i;
    memset(&validation, 0, sizeof(validation));
    memset(m, 0, sizeof(*m));
    for (i = 0; i < 4; i++) m->ptes[i] = original.ptes[i];
    for (i = 0; i < 16384; i++) m->data[i] = m->initial[i] = i ^ 0xABCDU;
}
'''
        cases = r'''
int main(void) {
    static struct mock m;
    struct i915_gpu_engine_transaction_io pio = {
        &m, quiet, pte_read, pte_write, pte_sync, log_error
    };
    struct i915_gpu_engine_memory_test_io mio = {
        &m, memory_ready, memory_read, memory_write, memory_sync, log_error
    };
    unsigned i, writes;
    original.aperture_offset = target.aperture_offset = 0x2000000U;
    original.page_count = target.page_count = 4;
    for (i = 0; i < 4; i++) {
        original.ptes[i] = 0x126E800005ULL + (uint64_t)i * 4096U;
        target.ptes[i] = i == 0 || i == 3 ? 0 : 0x6E000001ULL + (uint64_t)i * 4096U;
    }
    init(&m);
    assert(i915_gpu_engine_validation_run(&validation, &pio, &mio,
        &original, &target, 0x2001000U, 8192U) == 0);
    assert(validation.state == I915_GPU_ENGINE_VALIDATION_DONE);
    assert(validation.mapping.state == I915_GPU_ENGINE_TX_RESTORED);
    assert(validation.memory.completed_passes == 4);
    assert(!memcmp(m.data, m.initial, sizeof(m.data)));
    assert(!memcmp(m.ptes, original.ptes, sizeof(m.ptes)));
    assert(i915_gpu_engine_validation_run(&validation, &pio, &mio,
        &original, &target, 0x2001000U, 8192U) == 0); /* reuse only after cleanup */
    init(&m);
    assert(i915_gpu_engine_validation_run(&validation, &pio, &mio,
        &original, &target, 0x2000FFCU, 8U) == -1);
    assert(i915_gpu_engine_validation_run(&validation, &pio, &mio,
        &original, &target, 0x2002FFCU, 8U) == -1);
    assert(i915_gpu_engine_validation_run(&validation, &pio, &mio,
        &original, &target, 0x2004000U, 4U) == -1);
    assert(!m.pte_writes && !m.memory_writes);
    m.bad_apply = 1;
    assert(i915_gpu_engine_validation_run(&validation, &pio, &mio,
        &original, &target, 0x2001000U, 8192U) == -4);
    assert(!m.memory_reads && !m.memory_writes);
    assert(validation.primary_error == -4 && validation.cleanup_error == 0);
    assert(validation.state == I915_GPU_ENGINE_VALIDATION_DONE);
    assert(!memcmp(m.ptes, original.ptes, sizeof(m.ptes)));
    init(&m); m.map_busy = 1;
    assert(i915_gpu_engine_validation_run(&validation, &pio, &mio,
        &original, &target, 0x2001000U, 8192U) == -6);
    assert(validation.state == I915_GPU_ENGINE_VALIDATION_DONE && !m.pte_writes);
    m.map_busy = 0;
    assert(i915_gpu_engine_validation_run(&validation, &pio, &mio,
        &original, &target, 0x2001000U, 8192U) == 0);
    init(&m); m.memory_busy = 1;
    assert(i915_gpu_engine_validation_run(&validation, &pio, &mio,
        &original, &target, 0x2001000U, 8192U) == -6);
    assert(!m.memory_reads && !m.memory_writes);
    assert(validation.state == I915_GPU_ENGINE_VALIDATION_DONE);
    init(&m); m.bad_memory = m.bad_restore = 1;
    assert(i915_gpu_engine_validation_run(&validation, &pio, &mio,
        &original, &target, 0x2001000U, 8192U) == -4);
    assert(validation.primary_error == -4 && validation.cleanup_error == -7);
    assert(validation.state == I915_GPU_ENGINE_VALIDATION_RECOVERY);
    assert(validation.memory.recovery_required && m.pte_writes == 4);
    assert(!memcmp(m.ptes, target.ptes, sizeof(m.ptes)));
    writes = m.pte_writes;
    assert(i915_gpu_engine_validation_run(&validation, &pio, &mio,
        &original, &target, 0x2001000U, 8192U) == -2);
    assert(i915_gpu_engine_validation_recover(&validation) == -7);
    assert(m.pte_writes == writes);
    m.bad_memory = m.bad_restore = 0; m.bad_pte_restore = 1;
    assert(i915_gpu_engine_validation_recover(&validation) == -5);
    assert(!validation.memory.recovery_required);
    assert(!memcmp(m.data, m.initial, sizeof(m.data)));
    assert(validation.state == I915_GPU_ENGINE_VALIDATION_RECOVERY);
    m.bad_pte_restore = 0;
    assert(i915_gpu_engine_validation_recover(&validation) == 0);
    assert(validation.primary_error == -4 && validation.cleanup_error == 0);
    assert(validation.state == I915_GPU_ENGINE_VALIDATION_DONE);
    assert(!memcmp(m.ptes, original.ptes, sizeof(m.ptes)));
    assert(i915_gpu_engine_validation_recover(&validation) == -2);
    init(&m); m.map_sync_error = -5;
    assert(i915_gpu_engine_validation_run(&validation, &pio, &mio,
        &original, &target, 0x2001000U, 8192U) == -5);
    assert(!m.memory_reads && !m.memory_writes);
    assert(validation.primary_error == -5 && validation.cleanup_error == -5);
    m.map_sync_error = 0;
    assert(i915_gpu_engine_validation_recover(&validation) == 0);
    assert(!memcmp(m.ptes, original.ptes, sizeof(m.ptes)));
    init(&m); m.change_on_memory_quiet = 1;
    assert(i915_gpu_engine_validation_run(&validation, &pio, &mio,
        &original, &target, 0x2001000U, 8192U) == -6);
    assert(!m.memory_reads && !m.memory_writes);
    assert(validation.state == I915_GPU_ENGINE_VALIDATION_RECOVERY);
    assert(validation.primary_error == -6 && validation.cleanup_error == -6);
    m.change_on_memory_quiet = 0; m.ptes[1] = target.ptes[1];
    assert(i915_gpu_engine_validation_recover(&validation) == 0);
    init(&m); m.fail_target_read = 1;
    assert(i915_gpu_engine_validation_run(&validation, &pio, &mio,
        &original, &target, 0x2001000U, 8192U) == -4);
    assert(!m.memory_reads && !m.memory_writes);
    assert(validation.primary_error == -4);
    assert(validation.state == I915_GPU_ENGINE_VALIDATION_DONE);
    init(&m); m.bad_memory = m.bad_restore = 1;
    assert(i915_gpu_engine_validation_run(&validation, &pio, &mio,
        &original, &target, 0x2001000U, 8192U) == -4);
    assert(validation.memory.recovery_required);
    m.bad_restore = m.bad_memory = 0;
    m.ptes[1] ^= 0x100U;
    writes = m.memory_writes;
    assert(i915_gpu_engine_validation_recover(&validation) == -6);
    assert(m.memory_writes == writes && validation.memory.recovery_required);
    m.ptes[1] = target.ptes[1]; m.fail_target_read = 1;
    assert(i915_gpu_engine_validation_recover(&validation) == -4);
    assert(m.memory_writes == writes && validation.memory.recovery_required);
    m.fail_target_read = 0; m.map_busy = 1;
    assert(i915_gpu_engine_validation_recover(&validation) == -6);
    assert(m.memory_writes == writes && validation.memory.recovery_required);
    m.map_busy = 0;
    assert(i915_gpu_engine_validation_recover(&validation) == 0);
    assert(validation.primary_error == -4);
    assert(!memcmp(m.ptes, original.ptes, sizeof(m.ptes)));
    assert(!memcmp(m.data, m.initial, sizeof(m.data)));
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-validation-") as temp:
            path = pathlib.Path(temp)
            cfile = path / "test.c"
            binary = path / "test"
            cfile.write_text(harness + fragment + cases)
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_cpu_memory_patterns(self):
        compiler = shutil.which("cc")
        if compiler is None:
            self.fail("A host C compiler is required for mock-MMIO validation")
        source = (ROOT / "i915_gpu_engine.c").read_text()
        start = source.index("static int gpu_engine_memory_error(")
        end = source.index("static int gpu_engine_validation_memory_ready(", start)
        fragment = source[start:end]
        self.assertNotIn("gpu_test_write", fragment)
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "i915_gpu_engine.h"
static void gpu_log(const char *s) {(void)s;}
struct mock_memory {
    uint32_t data[16384], original[16384];
    unsigned reads, writes, syncs, ready_calls;
    int bad_read, bad_write, bad_sync, busy_call;
    int fail_restore, skip_write, alias;
};
static int ready(void *context) {
    struct mock_memory *m = context;
    return (int)m->ready_calls++ == m->busy_call ? -6 : 0;
}
static int rd(void *context, uint32_t offset, uint32_t *value) {
    struct mock_memory *m = context;
    unsigned word = (offset - 0x201B000U) / 4U;
    assert(offset >= 0x201B000U && word < 16384 && !(offset & 3U));
    if ((int)m->reads++ == m->bad_read) return -4;
    *value = m->data[m->alias ? word % 8 : word];
    return 0;
}
static int wr(void *context, uint32_t offset, uint32_t value) {
    struct mock_memory *m = context;
    unsigned word = (offset - 0x201B000U) / 4U;
    assert(offset >= 0x201B000U && word < 16384 && !(offset & 3U));
    if (!m->skip_write) m->data[m->alias ? word % 8 : word] = value;
    if ((int)m->writes++ == m->bad_write ||
        (m->fail_restore && m->ready_calls >= 2)) return -4;
    return 0;
}
static int sync_mem(void *context) {
    struct mock_memory *m = context;
    return (int)m->syncs++ == m->bad_sync ? -5 : 0;
}
static void log_error(void *context, const char *s) {(void)context; (void)s;}
static void init(struct mock_memory *m) {
    unsigned i;
    memset(m, 0, sizeof(*m));
    m->bad_read = m->bad_write = m->bad_sync = m->busy_call = -1;
    for (i = 0; i < 16384; i++) m->data[i] = m->original[i] = i ^ 0x12345U;
}
'''
        cases = r'''
int main(void) {
    static struct mock_memory m;
    static struct i915_gpu_engine_memory_test test;
    struct i915_gpu_engine_memory_test_io io = {&m, ready, rd, wr, sync_mem, log_error};
    unsigned i;
    init(&m);
    assert(i915_gpu_engine_memory_test_run(&test, &io, 0x201B000U, 65536U) == 0);
    assert(test.completed_passes == 4 && !test.recovery_required);
    assert(m.syncs == 5 && m.writes == 5 * 16384);
    assert(!memcmp(m.data, m.original, sizeof(m.data)));
    for (i = 0; i < 64; i++) {
        init(&m); m.bad_write = (int)i;
        assert(i915_gpu_engine_memory_test_run(&test, &io, 0x201B000U, 64U) == -4);
        assert(test.test_error == -4 && test.restore_error == 0);
        assert(!test.recovery_required && test.completed_passes == i / 16U);
        assert(!memcmp(m.data, m.original, sizeof(m.data)));
    }
    for (i = 0; i < 16; i++) {
        init(&m); m.bad_read = (int)i;
        assert(i915_gpu_engine_memory_test_run(&test, &io, 0x201B000U, 64U) == -4);
        assert(!m.writes && !test.recovery_required);
    }
    init(&m); m.bad_read = 20;
    assert(i915_gpu_engine_memory_test_run(&test, &io, 0x201B000U, 64U) == -4);
    assert(!test.recovery_required && !memcmp(m.data, m.original, sizeof(m.data)));
    for (i = 0; i < 5; i++) {
        init(&m); m.bad_sync = (int)i;
        assert(i915_gpu_engine_memory_test_run(&test, &io, 0x201B000U, 64U) == -5);
        if (i == 4) {
            assert(test.test_error == 0 && test.restore_error == -5);
            assert(test.recovery_required);
            assert(i915_gpu_engine_memory_test_restore(&test) == 0);
        }
        assert(!test.recovery_required && !memcmp(m.data, m.original, sizeof(m.data)));
    }
    init(&m); m.busy_call = 0;
    assert(i915_gpu_engine_memory_test_run(&test, &io, 0x201B000U, 64U) == -6);
    assert(!m.reads && !m.writes);
    init(&m); m.bad_write = 3; m.fail_restore = 1;
    assert(i915_gpu_engine_memory_test_run(&test, &io, 0x201B000U, 64U) == -4);
    assert(test.recovery_required && test.test_error == -4 && test.restore_error == -4);
    assert(!memcmp(test.backup, m.original, 64U));
    assert(i915_gpu_engine_memory_test_run(&test, &io, 0x201B000U, 64U) == -2);
    m.fail_restore = 0; m.busy_call = (int)m.ready_calls;
    assert(i915_gpu_engine_memory_test_restore(&test) == -6 && test.recovery_required);
    assert(i915_gpu_engine_memory_test_restore(&test) == 0 && !test.recovery_required);
    assert(test.test_error == -4);
    assert(!memcmp(m.data, m.original, sizeof(m.data)));
    init(&m); m.skip_write = 1;
    assert(i915_gpu_engine_memory_test_run(&test, &io, 0x201B000U, 64U) == -4);
    assert(test.mismatch && test.expected == 0 && test.observed == 0x12345U);
    assert(test.failure_offset == 0x201B000U && !test.recovery_required);
    init(&m); m.alias = 1;
    assert(i915_gpu_engine_memory_test_run(&test, &io, 0x201B000U, 64U) == -4);
    assert(test.mismatch && test.completed_passes == 2 && !test.recovery_required);
    assert(!memcmp(m.data, m.original, sizeof(m.data)));
    init(&m); m.bad_read = 80; /* Final restore verification, after backup + 4 passes. */
    assert(i915_gpu_engine_memory_test_run(&test, &io, 0x201B000U, 64U) == -4);
    assert(test.recovery_required && test.test_error == 0 && test.restore_error == -4);
    assert(i915_gpu_engine_memory_test_restore(&test) == 0);
    assert(i915_gpu_engine_memory_test_run(&test, &io, 0x201B001U, 64U) == -1);
    assert(i915_gpu_engine_memory_test_run(&test, &io, 0x201B000U, 65540U) == -1);
    assert(i915_gpu_engine_memory_test_run(&test, &io, 0xFFFFFFFCU, 64U) == -1);
    assert(i915_gpu_engine_memory_test_run(&test, &io, 0x201B000U, 0U) == -1);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-memory-") as temp:
            path = pathlib.Path(temp)
            cfile = path / "test.c"
            binary = path / "test"
            cfile.write_text(harness + fragment + cases)
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_mapping_transaction(self):
        compiler = shutil.which("cc")
        if compiler is None:
            self.fail("A host C compiler is required for mock-MMIO validation")
        source = (ROOT / "i915_gpu_engine.c").read_text()
        start = source.index("static int gpu_engine_tx_error(")
        end = source.index("static struct i915_gpu_engine_ggtt_image", start)
        transaction = source[start:end]
        self.assertNotIn("gpu_test_write", transaction)
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "i915_gpu_engine.h"
static void gpu_log(const char *s) {(void)s;}
struct mock {
    uint64_t ptes[256];
    int fail_page, write_mode, sync_error, busy, read_fail;
    unsigned writes, syncs;
    int fail_read_after_write, corrupt_after_sync;
};
static int quiet(void *context) {
    struct mock *m = context;
    return m->busy ? -6 : 0;
}
static int read_pte(void *context, uint32_t aperture, uint32_t page, uint64_t *value) {
    struct mock *m = context;
    assert(aperture == 0x2000000U && page < 256);
    if (m->read_fail || (m->fail_read_after_write && m->writes)) return -4;
    *value = m->ptes[page];
    return 0;
}
static int write_pte(void *context, uint32_t aperture, uint32_t page, uint64_t value) {
    struct mock *m = context;
    assert(aperture == 0x2000000U && page < 256 && !m->busy);
    m->writes++;
    if ((int)page == m->fail_page) {
        if (m->write_mode == 1) m->ptes[page] = value;
        if (m->write_mode == 2) m->ptes[page] = 0xDEADBEEFDEADBEEFULL;
        if (m->write_mode == 3) return 0; /* Success without the intended write. */
        return -4;
    }
    m->ptes[page] = value;
    return 0;
}
static int sync_ptes(void *context) {
    struct mock *m = context;
    m->syncs++;
    if (m->corrupt_after_sync) m->ptes[255] ^= 0x100U;
    return m->sync_error;
}
static void log_error(void *context, const char *s) {(void)context; (void)s;}
'''
        cases = r'''
int main(void) {
    static struct i915_gpu_engine_transaction tx;
    static struct i915_gpu_engine_ggtt_image original, target;
    struct mock m;
    struct i915_gpu_engine_transaction_io io = {
        &m, quiet, read_pte, write_pte, sync_ptes, log_error
    };
    unsigned page, fail, mode;
    original.aperture_offset = target.aperture_offset = 0x2000000U;
    original.page_count = target.page_count = 256;
    for (page = 0; page < 256; page++) {
        original.ptes[page] = 0x126E800005ULL + (uint64_t)page * 4096U;
        target.ptes[page] = page % 5 ? 0x6E000001ULL + (uint64_t)page * 4096U : 0;
    }
    original.ptes[4] = 0;
    memset(&m, 0, sizeof(m)); m.fail_page = -1;
    memcpy(m.ptes, original.ptes, sizeof(m.ptes));
    assert(i915_gpu_engine_transaction_prepare(&tx, &io, &original, &target) == 0);
    assert(i915_gpu_engine_transaction_prepare(&tx, &io, &original, &target) == -2);
    m.busy = 1;
    assert(i915_gpu_engine_transaction_apply(&tx) == -6 && !m.writes);
    m.busy = 0; m.read_fail = 1;
    assert(i915_gpu_engine_transaction_apply(&tx) == -4 && !m.writes);
    m.read_fail = 0; m.ptes[255] ^= 8;
    assert(i915_gpu_engine_transaction_apply(&tx) == -6 && !m.writes);
    m.ptes[255] ^= 8;
    assert(i915_gpu_engine_transaction_apply(&tx) == 0);
    assert(tx.state == I915_GPU_ENGINE_TX_ACTIVE && tx.attempted_pages == 256);
    assert(memcmp(m.ptes, target.ptes, sizeof(m.ptes)) == 0);
    m.busy = 1;
    assert(i915_gpu_engine_transaction_restore(&tx) == -6);
    assert(tx.state == I915_GPU_ENGINE_TX_RECOVERY);
    m.busy = 0; m.ptes[255] ^= 8;
    {
        unsigned writes = m.writes;
        assert(i915_gpu_engine_transaction_restore(&tx) == -6);
        assert(m.writes == writes); /* All entries are preflighted before restore. */
    }
    m.ptes[255] ^= 8;
    m.fail_page = 3; m.write_mode = 1;
    assert(i915_gpu_engine_transaction_restore(&tx) == -4);
    assert(tx.state == I915_GPU_ENGINE_TX_RECOVERY);
    m.fail_page = -1;
    assert(i915_gpu_engine_transaction_restore(&tx) == 0);
    assert(tx.state == I915_GPU_ENGINE_TX_RESTORED && tx.attempted_pages == 0);
    assert(memcmp(m.ptes, original.ptes, sizeof(m.ptes)) == 0);
    /* Failure before, after or part-way through writing EVERY possible page. */
    for (mode = 0; mode < 4; mode++) {
        for (fail = 0; fail < 256; fail++) {
            memset(&tx, 0, sizeof(tx));
            memset(&m, 0, sizeof(m)); m.fail_page = (int)fail; m.write_mode = (int)mode;
            memcpy(m.ptes, original.ptes, sizeof(m.ptes));
            assert(i915_gpu_engine_transaction_prepare(&tx, &io, &original, &target) == 0);
            assert(i915_gpu_engine_transaction_apply(&tx) == -4);
            assert(tx.state == I915_GPU_ENGINE_TX_RECOVERY && tx.attempted_pages == fail + 1);
            assert(memcmp(tx.original.ptes, original.ptes, sizeof(m.ptes)) == 0);
            m.fail_page = -1;
            if (mode == 2) {
                unsigned writes = m.writes;
                assert(i915_gpu_engine_transaction_restore(&tx) == -6);
                assert(m.writes == writes && tx.state == I915_GPU_ENGINE_TX_RECOVERY);
                /* Simulate external, verified recovery, not automatic overwrite. */
                m.ptes[fail] = target.ptes[fail];
            }
            assert(i915_gpu_engine_transaction_restore(&tx) == 0);
            assert(memcmp(m.ptes, original.ptes, sizeof(m.ptes)) == 0);
        }
    }
    memset(&tx, 0, sizeof(tx)); m.fail_page = -1; m.sync_error = -5;
    assert(i915_gpu_engine_transaction_prepare(&tx, &io, &original, &target) == 0);
    assert(i915_gpu_engine_transaction_apply(&tx) == -5);
    assert(tx.state == I915_GPU_ENGINE_TX_RECOVERY);
    assert(i915_gpu_engine_transaction_restore(&tx) == -5);
    assert(tx.state == I915_GPU_ENGINE_TX_RECOVERY && tx.attempted_pages == 256);
    m.sync_error = 0;
    assert(i915_gpu_engine_transaction_restore(&tx) == 0);
    assert(memcmp(m.ptes, original.ptes, sizeof(m.ptes)) == 0);
    memset(&tx, 0, sizeof(tx)); m.writes = 0; m.fail_read_after_write = 1;
    assert(i915_gpu_engine_transaction_prepare(&tx, &io, &original, &target) == 0);
    assert(i915_gpu_engine_transaction_apply(&tx) == -4);
    assert(tx.state == I915_GPU_ENGINE_TX_RECOVERY && tx.attempted_pages == 1);
    assert(i915_gpu_engine_transaction_restore(&tx) == -4);
    m.fail_read_after_write = 0;
    assert(i915_gpu_engine_transaction_restore(&tx) == 0);
    memset(&tx, 0, sizeof(tx)); m.corrupt_after_sync = 1;
    assert(i915_gpu_engine_transaction_prepare(&tx, &io, &original, &target) == 0);
    assert(i915_gpu_engine_transaction_apply(&tx) == -4);
    assert(tx.state == I915_GPU_ENGINE_TX_RECOVERY);
    assert(i915_gpu_engine_transaction_restore(&tx) == -6);
    m.corrupt_after_sync = 0; m.ptes[255] = target.ptes[255];
    assert(i915_gpu_engine_transaction_restore(&tx) == 0);
    target.page_count = 0;
    assert(i915_gpu_engine_transaction_prepare(&tx, &io, &original, &target) == -1);
    assert(tx.state == I915_GPU_ENGINE_TX_RESTORED);
    assert(i915_gpu_engine_transaction_apply(&tx) == -2);
    assert(i915_gpu_engine_transaction_restore(&tx) == -2);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-transaction-") as temp:
            path = pathlib.Path(temp)
            cfile = path / "test.c"
            binary = path / "test"
            cfile.write_text(harness + transaction + cases)
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_mock_mmio(self):
        compiler = shutil.which("cc")
        if compiler is None:
            self.fail("A host C compiler is required for mock-MMIO validation")
        source = (ROOT / "i915_gpu_engine.c").read_text()
        start = source.index("static struct i915_gpu_engine_ggtt_image")
        end = source.index("static int gpu_engine_observe_handoff(void)", start)
        journal = source[start:end]
        planner_start = source.index("int i915_gpu_engine_plan_memory(")
        planner_end = source.index("int i915_gpu_engine_build_mocs(")
        planner = source[planner_start:planner_end]
        self.assertNotIn("gpu_test_write", journal)
        self.assertNotIn("gpu_test_write", planner)
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "i915_gpu_engine.h"
#include "i915_gpu_drv.h"
#define E_OK 0
#define GPU_TEST_PAGE_SIZE 4096U
#define GPU_TEST_GGTT_PTE_OFFSET 0x800000U
#define GPU_TEST_PTE_VALID 1U
#define GPU_BUFFER_COUNT 2U
#define GPU_TEST_FB_BYTES 0x7E9000U
#define GPU_TEST_VENDOR_INTEL 0x8086U
#define GPU_TEST_DEVICE_ADL_N 0x46D2U
static struct {
    void *bar0_virt;
    uint32_t vendor_id, device_id;
    unsigned int bus, device, function;
} gpu_device = {(void *)1, 0x8086U, 0x46D2U, 0, 6, 0};
static int gpu_device_ready = 1, gpu_engine_forcewake_owned, gpu_display_started;
static int gpu_engine_3d_forcewake_pending;
static int gpu_engine_dma_mapping_retained;
static uint64_t mock_generation = 1;
static int gpu_engine_stop_owned, gpu_engine_tlb_pending, gpu_engine_reset_recovery;
static uint32_t gpu_surface_offsets[2] = {0x1000000U, 0x1800000U};
static uint64_t gpu_surface_phys[2] = {0x6C821000ULL, 0x6D010000ULL};
static uint64_t entries[I915_GPU_ENGINE_GGTT_SAVED_PAGES];
static unsigned reads;
static unsigned yields, alias_count, external_count, scan_observed;
static unsigned detail_count, omitted_count;
static unsigned zero_span_count, zero_span_details, zero_span_omitted;
static uint32_t zero_span_start[16], zero_span_bytes[16];
static unsigned span_details, span_count, span_reports;
static uint32_t span_start[8], span_end[8], span_bytes[8];
static uint32_t detail_aperture[32], detail_physical[32], detail_raw_high[32];
static int yield_error;
static uint64_t first_alias, last_alias;
static unsigned extra_alias_first, extra_alias_pages;
static uint64_t extra_alias_physical;
static const char *gpu_engine_block_names[I915_GPU_ENGINE_MEMORY_BLOCKS] = {
    "status", "context", "ring", "batch", "source", "destination"
};
static int lock_depth, lock_error, fail_read = -1, mutate_read = -1;
static int mutate_bounds_read = -1;
uint64_t i915_gpu_drv_get_generation(void) {
    assert(lock_depth > 0);
    return mock_generation;
}
static uint32_t cfg_ggc = 0xFDC1U, cfg_bdsm = 0x6C800001U, cfg_high;
static uint32_t reserved_low = 0x6FE00087U, reserved_high;
static void gpu_log(const char *s) {
    if (strstr(s, "full GGTT reference scan OBSERVED")) scan_observed++;
    if (strstr(s, "scanning full 8 MiB GGTT table")) {
        span_details = 0;
        zero_span_details = 0;
    }
    if (strstr(s, "DSM spans OBSERVED ONLY")) span_reports++;
}
static void gpu_engine_log_hex(const char *s, uint32_t v) {
    if (!strcmp(s, "candidate physical GGTT reference count")) alias_count = v;
    if (!strcmp(s, "candidate external GGTT reference count")) external_count = v;
    if (!strcmp(s, "external reference index")) {
        assert(v < 32 && v == detail_count);
        detail_count++;
    }
    if (!strcmp(s, "external reference aperture"))
        detail_aperture[detail_count - 1] = v;
    if (!strcmp(s, "external reference physical low"))
        detail_physical[detail_count - 1] = v;
    if (!strcmp(s, "external reference raw PTE high"))
        detail_raw_high[detail_count - 1] = v;
    if (!strcmp(s, "external reference details omitted count")) omitted_count = v;
    if (!strcmp(s, "zero GGTT span index")) {
        assert(v < 16 && v == zero_span_details);
        zero_span_details++;
    }
    if (!strcmp(s, "zero GGTT span start"))
        zero_span_start[zero_span_details - 1] = v;
    if (!strcmp(s, "zero GGTT span bytes"))
        zero_span_bytes[zero_span_details - 1] = v;
    if (!strcmp(s, "zero GGTT spans at least 8 MiB count")) zero_span_count = v;
    if (!strcmp(s, "zero GGTT span details omitted count"))
        zero_span_omitted = v;
    if (!strcmp(s, "unreferenced span index")) {
        assert(v == span_details && v < 8);
        span_details++;
    }
    if (!strcmp(s, "unreferenced span physical start low"))
        span_start[span_details - 1] = v;
    if (!strcmp(s, "unreferenced span physical end low"))
        span_end[span_details - 1] = v;
    if (!strcmp(s, "unreferenced span bytes"))
        span_bytes[span_details - 1] = v;
    if (!strcmp(s, "unreferenced spans at least 8 MiB count")) span_count = v;
}
static int tk_dly_tsk(int ms) {
    assert(ms == 1 && lock_depth > 0);
    yields++;
    return yield_error;
}
int i915_gpu_drv_lock(void) {
    if (lock_error) return lock_error;
    lock_depth++; return 0;
}
void i915_gpu_drv_unlock(void) {assert(lock_depth > 0); lock_depth--;}
static i915_gpu_lifecycle_guard_fn owner_guard;
int i915_gpu_drv_register_lifecycle_guard(i915_gpu_lifecycle_guard_fn guard) {
    assert(guard != NULL);
    owner_guard = guard;
    return 0;
}
int i915_gpu_drv_init(void) {
    assert(owner_guard != NULL);
    return owner_guard(I915_GPU_LIFECYCLE_INIT);
}
int i915_gpu_drv_shutdown(void) {
    assert(owner_guard != NULL);
    return owner_guard(I915_GPU_LIFECYCLE_SHUTDOWN);
}
static int gpu_engine_ranges_overlap(uint64_t a, uint64_t n,
                                     uint64_t b, uint64_t m) {
    return a < b + m && b < a + n;
}
static uint32_t gpu_pci_read32(unsigned bus, unsigned device, unsigned function,
                                uint32_t offset) {
    assert(lock_depth > 0 && bus == 0 && device == 6 && function == 0);
    if (offset == 0x50U) return cfg_ggc;
    if (offset == 0xC0U) return cfg_bdsm;
    assert(offset == 0xC4U);
    return cfg_high;
}
static uint32_t gpu_test_read_reg(const void *dev, uint32_t offset) {
    unsigned word, page;
    (void)dev;
    assert(lock_depth > 0);
    if (offset == 0x1082C0U) return reserved_low;
    if (offset == 0x1082C4U) return reserved_high;
    assert(offset >= 0x800000U && offset < 0x1000000U);
    word = (offset - 0x800000U) / 4U; page = word / 2U;
    if ((int)reads++ == mutate_read) entries[0] ^= 2U;
    if ((int)reads - 1 == mutate_bounds_read) reserved_low = 0x6FC00007U;
    if ((int)reads - 1 == fail_read) return UINT32_MAX;
    {
        uint64_t pte = 0;
        if (page >= 0x2000U && page < 0x2800U) pte = entries[page - 0x2000U];
        if (page == 0) pte = first_alias;
        if (page == 0xFFFFFU) pte = last_alias;
        if (page >= extra_alias_first && page - extra_alias_first < extra_alias_pages)
            pte = extra_alias_physical + (uint64_t)(page - extra_alias_first) * 4096U + 1U;
        return (uint32_t)(pte >> ((word & 1U) * 32U));
    }
}
'''
        cases = r'''
int main(void) {
    struct i915_gpu_engine_ggtt_image image, original;
    struct i915_gpu_engine_memory_plan plan;
    struct i915_gpu_engine_reservation_policy policy = {0};
    uint32_t blockers;
    unsigned i;
    for (i = 0; i < I915_GPU_ENGINE_GGTT_SAVED_PAGES; i++)
        entries[i] = 0x000000126E800005ULL + (uint64_t)i * 4096U;
    entries[7] = 0; /* Invalid PTE must also survive export exactly. */
    first_alias = 0x800080006E000001ULL;
    last_alias = 0x6E7FF001ULL;
    assert(i915_gpu_engine_diagnose_memory() == 0);
    assert(reads == 4096 + 2097152 && lock_depth == 0);
    assert(alias_count == 2 && external_count == 2 && scan_observed == 1);
    assert(detail_count == 2 && omitted_count == 0);
    assert(detail_aperture[0] == 0 && detail_aperture[1] == 0xFFFFF000U);
    assert(detail_physical[0] == 0x6E000000U && detail_physical[1] == 0x6E7FF000U);
    assert(detail_raw_high[0] == 0x80008000U);
    assert(yields == 255);
    assert(zero_span_count == 2 && zero_span_details == 2 && zero_span_omitted == 0);
    assert(zero_span_start[0] == 0x1000U &&
           zero_span_bytes[0] == 0xFFF000U);
    assert(zero_span_start[1] == 0x02800000U);
    assert(span_details == 2 && span_count == 2 && span_reports == 1);
    assert(span_start[0] == 0x6D7F9000U && span_end[0] == 0x6E000000U);
    assert(span_bytes[0] == 0x807000U);
    assert(span_start[1] == 0x6E800000U && span_end[1] == 0x6FE00000U);
    assert(span_bytes[1] == 0x1600000U);
    cfg_ggc = 0xFEC1U;
    assert(i915_gpu_engine_diagnose_memory() == -2);
    assert(span_reports == 1 && lock_depth == 0);
    cfg_ggc = 0xFDC1U;
    fail_read = (int)reads + 2047 * 2;
    assert(i915_gpu_engine_diagnose_memory() == -4);
    assert(lock_depth == 0 && scan_observed == 1);
    assert(span_reports == 1);
    fail_read = -1;
    first_alias = 0x6E000000ULL; /* Invalid PTE is not a reference. */
    last_alias = 0x6E800001ULL; /* Exclusive end is outside the candidate. */
    detail_count = 0;
    entries[8] = 0x6E000001ULL;
    assert(i915_gpu_engine_diagnose_memory() == 0);
    assert(alias_count == 1 && external_count == 0 && scan_observed == 2);
    assert(detail_count == 0 && omitted_count == 0);
    fail_read = (int)reads + 4096 + 0xFFFFF * 2;
    assert(i915_gpu_engine_diagnose_memory() == -4);
    assert(lock_depth == 0 && scan_observed == 2);
    assert(span_reports == 2);
    fail_read = -1;
    yield_error = -1;
    assert(i915_gpu_engine_diagnose_memory() == -7);
    assert(lock_depth == 0 && scan_observed == 2);
    assert(span_reports == 2);
    yield_error = 0;
    first_alias = 0x6E000003ULL; /* Local-memory PTE is not system memory. */
    assert(i915_gpu_engine_diagnose_memory() == 0);
    assert(alias_count == 1 && external_count == 0 && scan_observed == 3);
    {
        unsigned before = reads;
        cfg_ggc = 0xFD81U;
        assert(i915_gpu_engine_diagnose_memory() == -2);
        assert(reads == before && lock_depth == 0 && scan_observed == 3);
        cfg_ggc = UINT32_MAX;
        assert(i915_gpu_engine_diagnose_memory() == -4);
        assert(reads == before && lock_depth == 0 && scan_observed == 3);
        cfg_ggc = 0xFDC1U;
    }
    gpu_display_started = 1;
    assert(i915_gpu_engine_diagnose_memory() == -2);
    assert(lock_depth == 0 && scan_observed == 3);
    gpu_display_started = 0;
    first_alias = last_alias = 0;
    entries[8] = 0;
    extra_alias_first = 0x1FE9;
    extra_alias_pages = 23;
    extra_alias_physical = 0x6E7E9000ULL;
    detail_count = 0;
    assert(i915_gpu_engine_diagnose_memory() == 0);
    assert(alias_count == 23 && external_count == 23 && detail_count == 23);
    assert(omitted_count == 0);
    for (i = 0; i < 23; i++) {
        assert(detail_aperture[i] == 0x1FE9000U + i * 4096U);
        assert(detail_physical[i] == 0x6E7E9000U + i * 4096U);
        assert(detail_raw_high[i] == 0);
    }
    extra_alias_first = 0x3000;
    extra_alias_pages = 33;
    extra_alias_physical = 0x6E000000ULL;
    detail_count = 0;
    assert(i915_gpu_engine_diagnose_memory() == 0);
    assert(alias_count == 33 && external_count == 33 && detail_count == 32);
    assert(omitted_count == 1);
    extra_alias_pages = 0;
    {
        static struct gpu_engine_stolen_reference_map map;
        unsigned page, start = 0x2000U;
        map.base = 0x6C800000ULL;
        map.bytes = 0x3800000ULL;
        map.usable_end = 0x6FE00000ULL;
        memset(map.referenced, 0xFF, sizeof(map.referenced));
        for (page = start; page < start + 2047; page++)
            map.referenced[page / 8] &= (uint8_t)~(1U << (page & 7));
        span_details = 0;
        gpu_engine_report_unreferenced_spans(&map);
        assert(span_count == 0 && span_details == 0);
        page = start + 2047;
        map.referenced[page / 8] &= (uint8_t)~(1U << (page & 7));
        gpu_engine_report_unreferenced_spans(&map);
        assert(span_count == 1 && span_details == 1);
        assert(span_start[0] == 0x6E800000U && span_end[0] == 0x6F000000U);
        assert(span_bytes[0] == I915_GPU_ENGINE_FRAME_RESERVATION_BYTES);
        memset(map.referenced, 0, sizeof(map.referenced));
        span_details = 0;
        gpu_engine_report_unreferenced_spans(&map);
        assert(span_count == 1 && span_details == 1);
        assert(span_start[0] == 0x6D7F9000U && span_end[0] == 0x6FE00000U);
    }
    {
        unsigned reports = span_reports;
        mutate_bounds_read = (int)reads + 4096 + 10000;
        assert(i915_gpu_engine_diagnose_memory() == -2);
        assert(span_reports == reports && lock_depth == 0);
        mutate_bounds_read = -1;
        reserved_low = 0x6FE00087U;
        cfg_bdsm = UINT32_MAX;
        assert(i915_gpu_engine_diagnose_memory() == -4);
        assert(span_reports == reports && lock_depth == 0);
        cfg_bdsm = 0x6C800001U;
    }
    memset(&image, 0xA5, sizeof(image)); original = image;
    assert(i915_gpu_engine_ggtt_export(&image) == -2);
    assert(memcmp(&image, &original, sizeof(image)) == 0);
    assert(i915_gpu_engine_ggtt_capture(0x2000001U, 0x100000U) == -1);
    assert(i915_gpu_engine_ggtt_capture(0x2000000U, 0) == -1);
    assert(i915_gpu_engine_ggtt_capture(0x2000000U, 0x801000U) == -1);
    assert(i915_gpu_engine_ggtt_capture(0xFFFFF000U, 4096) == -1);
    assert(i915_gpu_engine_ggtt_capture(0x1000000U, 4096) == -1);
    gpu_device_ready = 0;
    assert(i915_gpu_engine_ggtt_capture(0x2000000U, 4096) == -2);
    gpu_device_ready = 1; lock_error = -99;
    assert(i915_gpu_engine_ggtt_capture(0x2000000U, 4096) == -99);
    lock_error = 0; fail_read = (int)reads + 1;
    assert(i915_gpu_engine_ggtt_capture(0x2000000U, 0x100000U) == -4);
    fail_read = -1;
    assert(i915_gpu_engine_ggtt_verify() == -2);
    mutate_read = (int)reads + 512;
    assert(i915_gpu_engine_ggtt_capture(0x2000000U, 0x100000U) == -6);
    mutate_read = -1;
    assert(i915_gpu_engine_ggtt_verify() == -2);
    {
        struct i915_gpu_engine_memory_plan dma, saved_dma;
        struct i915_gpu_engine_reservation_policy dma_policy = {0};
        struct i915_gpu_engine_region_ledger before, after;
        static struct i915_gpu_engine_ggtt_image saved_journal;
        assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &dma) == 0);
        assert(dma.stolen_phys == I915_GPU_ENGINE_ACRN_DMA_BASE);
        assert(dma.reserved_bytes == I915_GPU_ENGINE_ACRN_DMA_BYTES);
        saved_dma = dma;
        assert(i915_gpu_engine_ggtt_capture(dma.aperture_offset,
            dma.reserved_bytes) == 0);
        assert(i915_gpu_engine_ggtt_export(&saved_journal) == 0);
        assert(i915_gpu_engine_regions_snapshot(&before) == 0);
        assert(before.count == 2U && !gpu_engine_staged_valid);
        dma_policy.confirmed_conditions = 7U;
        for (unsigned attempt = 0; attempt < 2; attempt++) {
            /* Neither real DSM bounds nor caller-asserted DMA bounds can
             * turn system RAM into a stolen-memory reservation. */
            dma_policy.stolen_base = attempt ? dma.stolen_phys : 0x6C800000ULL;
            dma_policy.stolen_bytes = attempt ? dma.reserved_bytes : 0x03800000ULL;
            blockers = 99U;
            assert(i915_gpu_engine_reservation_stage(&dma, &dma_policy,
                &blockers) == I915_GPU_ENGINE_ERR_BUSY);
            assert(blockers == I915_GPU_ENGINE_BLOCKED_RANGE);
            assert(!gpu_engine_staged_valid && gpu_engine_ggtt_saved_valid);
            assert(i915_gpu_engine_regions_snapshot(&after) == 0);
            assert(!memcmp(&before, &after, sizeof(before)));
            assert(!memcmp(&dma, &saved_dma, sizeof(dma)));
            assert(!memcmp(&saved_journal, &gpu_engine_ggtt_saved,
                sizeof(saved_journal)));
            assert(lock_depth == 0);
        }
        gpu_engine_reset_recovery = 1;
        after = before;
        assert(i915_gpu_engine_regions_snapshot(&after) == I915_GPU_ENGINE_ERR_STATE);
        assert(!memcmp(&before, &after, sizeof(before)));
        assert(i915_gpu_engine_ggtt_discard() == I915_GPU_ENGINE_ERR_STATE);
        assert(gpu_engine_ggtt_saved_valid && !gpu_engine_staged_valid);
        assert(!memcmp(&saved_journal, &gpu_engine_ggtt_saved, sizeof(saved_journal)));
        assert(lock_depth == 0);
        gpu_engine_reset_recovery = 0; /* Restore mock state, not hardware recovery. */
        assert(i915_gpu_engine_ggtt_discard() == 0);
        assert(!gpu_engine_staged_valid && !gpu_engine_ggtt_saved_valid);
    }
    assert(i915_gpu_engine_ggtt_capture(0x2000000U, 0x100000U) == 0);
    assert(i915_gpu_engine_plan_memory(0x6E000000ULL, 0x2000000U,
                                      0x100000U, 65536U, &plan) == 0);
    {
        static const uint32_t gms_values[] = {1U, 0x10U, 0x20U, 0x30U, 0x40U,
                                               0xF0U, 0xFDU, 0xFEU};
        static const uint64_t sizes_mb[] = {32ULL, 512ULL, 1024ULL, 1536ULL,
                                             2048ULL, 4ULL, 56ULL, 60ULL};
        uint64_t base, bytes, end;
        unsigned n;
        assert(i915_gpu_drv_lock() == 0);
        for (n = 0; n < sizeof(gms_values) / sizeof(gms_values[0]); n++) {
            cfg_ggc = (gms_values[n] << 8) | 0xC1U;
            reserved_low = (uint32_t)(0x6C800000ULL +
                sizes_mb[n] * 1024ULL * 1024ULL - 1024ULL * 1024ULL) | 7U;
            assert(gpu_engine_stolen_bounds(&base, &bytes, &end) == 0);
            assert(base == 0x6C800000ULL && bytes == sizes_mb[n] * 1024ULL * 1024ULL);
            assert(end == base + bytes - 1024ULL * 1024ULL);
        }
        cfg_ggc = 0xFDC1U;
        reserved_low = 0x6FE00087U;
        i915_gpu_drv_unlock();
    }
    policy.stolen_base = 0x6C800000ULL;
    policy.stolen_bytes = 0x03800000ULL;
    policy.exclusion_count = 1;
    policy.exclusions[0].base = 0x6FE00000ULL;
    policy.exclusions[0].bytes = 0x200000ULL;
    {
        unsigned confirmed;
        for (confirmed = 0; confirmed < 7; confirmed++) {
            policy.confirmed_conditions = confirmed;
            assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -6);
            assert(blockers == (7U & ~confirmed) && !gpu_engine_staged_valid);
        }
    }
    policy.confirmed_conditions = 7;
    policy.exclusion_count = 0;
    {
        struct i915_gpu_engine_memory_plan other = plan;
        uint64_t first_surface = gpu_surface_phys[0], second_surface = gpu_surface_phys[1];
        other.stolen_phys = 0x6FE00000ULL;
        assert(i915_gpu_engine_reservation_stage(&other, &policy, &blockers) == -6);
        assert(blockers == I915_GPU_ENGINE_BLOCKED_EXCLUSION);
        /* The entire reserved tail is excluded even if encoded size is smaller. */
        reserved_low = 0x6FC00007U;
        other.stolen_phys = 0x6FE00000ULL;
        assert(i915_gpu_engine_reservation_stage(&other, &policy, &blockers) == -6);
        assert(blockers == I915_GPU_ENGINE_BLOCKED_EXCLUSION);
        reserved_low = 0x6FE00087U;
        gpu_surface_phys[0] = 0x6D000000ULL;
        gpu_surface_phys[1] = 0x6D800000ULL;
        other.stolen_phys = 0x6C800000ULL;
        assert(i915_gpu_engine_reservation_stage(&other, &policy, &blockers) == -6);
        assert(blockers == I915_GPU_ENGINE_BLOCKED_EXCLUSION);
        gpu_surface_phys[0] = first_surface;
        gpu_surface_phys[1] = second_surface;
        blockers = 99;
        cfg_ggc = UINT32_MAX;
        assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -4);
        assert(blockers == 99 && !gpu_engine_staged_valid);
        cfg_ggc = 0x1100U;
        assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -2);
        cfg_ggc = 0;
        assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -2);
        cfg_ggc = 0xFDC1U;
        reserved_low = 0x70000007U;
        assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -2);
        reserved_low = UINT32_MAX;
        assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -4);
        reserved_low = 0x6FE00087U;
        cfg_bdsm = 0;
        assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -2);
        cfg_bdsm = 0x6C800001U;
        cfg_high = 1;
        assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -2);
        cfg_high = 0;
        assert(blockers == 99 && !gpu_engine_staged_valid);
    }
    policy.exclusion_count = 1;
    policy.exclusions[0].base = 0x6E080000ULL;
    assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -6);
    assert(blockers == I915_GPU_ENGINE_BLOCKED_EXCLUSION);
    policy.exclusions[0].aperture = 1;
    policy.exclusions[0].base = 0x2000000ULL;
    assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -6);
    assert(blockers == I915_GPU_ENGINE_BLOCKED_EXCLUSION);
    policy.exclusions[0].aperture = 0;
    policy.exclusions[0].base = 0x6FE00000ULL;
    policy.stolen_bytes = 0x100000;
    assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -6);
    assert(blockers == I915_GPU_ENGINE_BLOCKED_RANGE);
    policy.stolen_bytes = 0x03800000ULL;
    policy.exclusions[0].base = UINT64_MAX;
    blockers = 99;
    assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -1);
    assert(blockers == 99);
    policy.exclusions[0].base = 0x6FE00000ULL;
    assert(i915_gpu_engine_ggtt_prepare(&plan, &image) == 0);
    assert(image.ptes[0] == 0 && image.ptes[1] == 0x6E001001ULL);
    {
        unsigned page, block, count = 0;
        for (page = 0; page < 256; page++) {
            int mapped = 0;
            for (block = 0; block < 6; block++)
                if (page * 4096U >= plan.blocks[block].offset &&
                    page * 4096U < plan.blocks[block].offset + plan.blocks[block].bytes)
                    mapped = 1;
            assert(image.ptes[page] == (mapped ?
                0x6E000001ULL + (uint64_t)page * 4096U : 0));
            count += mapped;
        }
        assert(count == 54);
    }
    original = image;
    plan.blocks[2].offset += 4096;
    assert(i915_gpu_engine_ggtt_prepare(&plan, &image) == -1);
    assert(memcmp(&image, &original, sizeof(image)) == 0);
    plan.blocks[2].offset -= 4096;
    entries[0] ^= 8;
    assert(i915_gpu_engine_ggtt_prepare(&plan, &image) == -6);
    assert(memcmp(&image, &original, sizeof(image)) == 0);
    entries[0] ^= 8;
    plan.stolen_phys = 0x0001000000000000ULL;
    assert(i915_gpu_engine_ggtt_prepare(&plan, &image) == -1);
    plan.stolen_phys = 0x6E000000ULL;
    assert(i915_gpu_engine_ggtt_capture(0x2000000U, 4096) == -6);
    assert(i915_gpu_engine_ggtt_export(NULL) == -1);
    assert(i915_gpu_engine_ggtt_export(&image) == 0);
    assert(image.page_count == 256 && image.aperture_offset == 0x2000000U);
    assert(memcmp(image.ptes, entries, image.page_count * sizeof(entries[0])) == 0);
    original = image;
    entries[255] ^= 8U;
    assert(i915_gpu_engine_ggtt_verify() == -6);
    assert(i915_gpu_engine_ggtt_discard() == -6);
    assert(i915_gpu_engine_ggtt_export(&image) == -6);
    assert(memcmp(&image, &original, sizeof(image)) == 0);
    entries[255] ^= 8U;
    fail_read = (int)reads;
    assert(i915_gpu_engine_ggtt_discard() == -4);
    fail_read = -1;
    assert(i915_gpu_engine_ggtt_verify() == 0);
    first_alias = 0x6E000001ULL;
    detail_count = 0;
    blockers = 99;
    assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -6);
    assert(blockers == (I915_GPU_ENGINE_BLOCKED_REFERENCE |
                        I915_GPU_ENGINE_BLOCKED_APERTURE));
    assert(!gpu_engine_staged_valid && gpu_engine_regions.count == 2);
    assert(gpu_engine_ggtt_saved_valid && lock_depth == 0);
    first_alias = 0;
    blockers = 99;
    assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -6);
    assert(blockers == I915_GPU_ENGINE_BLOCKED_APERTURE);
    assert(!gpu_engine_staged_valid && gpu_engine_regions.count == 2);
    assert(gpu_engine_ggtt_saved_valid && lock_depth == 0);
    blockers = 99;
    fail_read = (int)reads + 512 + 0xFFFFF * 2;
    assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -4);
    assert(blockers == 99 && !gpu_engine_staged_valid && lock_depth == 0);
    fail_read = -1;
    yield_error = -1;
    assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -7);
    assert(blockers == 99 && !gpu_engine_staged_valid && lock_depth == 0);
    yield_error = 0;
    mutate_read = (int)reads + 512 + 10000;
    assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -6);
    assert(blockers == 99 && !gpu_engine_staged_valid && lock_depth == 0);
    mutate_read = -1;
    entries[0] ^= 2U;
    gpu_display_started = 1;
    assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -2);
    assert(blockers == 99 && !gpu_engine_staged_valid && lock_depth == 0);
    gpu_display_started = 0;
    assert(i915_gpu_engine_ggtt_discard() == 0);
    for (i = 0; i < 256; i++)
        entries[i] = 0;
    assert(i915_gpu_engine_ggtt_capture(0x2000000U, 0x100000U) == 0);
    assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == 0);
    assert(blockers == 0 && gpu_engine_staged_valid);
    assert(gpu_engine_staged_plan.stolen_phys == plan.stolen_phys);
    {
        struct i915_gpu_engine_region_ledger snapshot, before;
        assert(i915_gpu_engine_regions_snapshot(&snapshot) == 0);
        assert(snapshot.generation == 1 && snapshot.count == 3);
        assert(snapshot.regions[0].physical == gpu_surface_phys[0]);
        assert(snapshot.regions[1].aperture == gpu_surface_offsets[1]);
        assert(snapshot.regions[2].physical == plan.stolen_phys);
        assert(snapshot.regions[2].role == I915_GPU_ENGINE_REGION_CANDIDATE);
        before = snapshot;
        mock_generation = 2;
        assert(i915_gpu_engine_regions_snapshot(&snapshot) == -2);
        assert(memcmp(&before, &snapshot, sizeof(snapshot)) == 0);
        assert(i915_gpu_engine_ggtt_verify() == -2);
        assert(i915_gpu_engine_ggtt_discard() == -2);
        assert(gpu_engine_staged_valid && gpu_engine_ggtt_saved_valid);
        mock_generation = 0;
        assert(i915_gpu_engine_regions_snapshot(&snapshot) == -2);
        mock_generation = 1; /* restore mock identity without touching hardware */
    }
    assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -2);
    gpu_engine_forcewake_owned = 1;
    assert(i915_gpu_engine_ggtt_discard() == -2);
    gpu_engine_forcewake_owned = 0;
    gpu_engine_tlb_pending = 1;
    assert(i915_gpu_engine_ggtt_discard() == -2);
    assert(gpu_engine_staged_valid && gpu_engine_ggtt_saved_valid);
    gpu_engine_tlb_pending = 0;
    assert(i915_gpu_engine_ggtt_discard() == 0);
    assert(!gpu_engine_staged_valid);
    assert(gpu_engine_regions.count == 2);
    assert(gpu_engine_regions.regions[2].bytes == 0);
    {
        struct i915_gpu_engine_region_ledger snapshot, before;
        struct i915_gpu_engine_region region = {
            0x6E000000ULL, 0x2000000U, 0x100000U,
            I915_GPU_ENGINE_REGION_CANDIDATE
        };
        assert(i915_gpu_engine_regions_snapshot(&snapshot) == 0);
        before = snapshot;
        region.physical = gpu_surface_phys[0];
        assert(gpu_engine_region_add(&snapshot, &region, 0x6C800000, 0x6FE00000) == -6);
        assert(memcmp(&snapshot, &before, sizeof(snapshot)) == 0);
        region.physical = 0x6E000000;
        region.aperture = gpu_surface_offsets[1];
        assert(gpu_engine_region_add(&snapshot, &region, 0x6C800000, 0x6FE00000) == -6);
        region.aperture = 0x2000000;
        region.role = I915_GPU_ENGINE_REGION_SCANOUT0;
        assert(gpu_engine_region_add(&snapshot, &region, 0x6C800000, 0x6FE00000) == -6);
        region.role = I915_GPU_ENGINE_REGION_CANDIDATE;
        region.physical = UINT64_MAX - 0xFFF;
        assert(gpu_engine_region_add(&snapshot, &region, 0x6C800000, 0x6FE00000) == -1);
        region.physical = 0x6E000001;
        assert(gpu_engine_region_add(&snapshot, &region, 0x6C800000, 0x6FE00000) == -1);
        region.physical = 0x6C800000;
        assert(gpu_engine_region_add(&snapshot, &region, 0x6C800000, 0x6FE00000) == -1);
        region.physical = 0x6FE00000;
        assert(gpu_engine_region_add(&snapshot, &region, 0x6C800000, 0x6FE00000) == -1);
        region.physical = 0x6E000000;
        region.aperture = 0x10000000;
        assert(gpu_engine_region_add(&snapshot, &region, 0x6C800000, 0x6FE00000) == -1);
        region.aperture = 0x2000000;
        assert(gpu_engine_region_add(&snapshot, &region, 0x6C800000, 0x6FE00000) == 0);
        before = snapshot;
        assert(gpu_engine_region_add(&snapshot, &region, 0x6C800000, 0x6FE00000) == -1);
        assert(memcmp(&snapshot, &before, sizeof(snapshot)) == 0);
        mock_generation = 2;
        assert(i915_gpu_engine_regions_snapshot(&snapshot) == 0);
        assert(snapshot.generation == 2 && snapshot.count == 2);
        assert(i915_gpu_engine_regions_snapshot(NULL) == -1);
    }
    assert(i915_gpu_engine_ggtt_verify() == -2);
    assert(i915_gpu_engine_ggtt_capture(0x2000000U,
        I915_GPU_ENGINE_FRAME_RESERVATION_BYTES) == 0);
    assert(i915_gpu_engine_ggtt_export(&image) == 0);
    assert(image.page_count == 2048);
    assert(memcmp(image.ptes, entries, sizeof(entries)) == 0);
    original = image;
    entries[2047] ^= 8U;
    assert(i915_gpu_engine_ggtt_verify() == -6);
    assert(i915_gpu_engine_ggtt_discard() == -6);
    assert(i915_gpu_engine_ggtt_export(&image) == -6);
    assert(memcmp(&image, &original, sizeof(image)) == 0);
    entries[2047] ^= 8U;
    fail_read = (int)reads + 2047 * 2;
    assert(i915_gpu_engine_ggtt_verify() == -4);
    assert(gpu_engine_ggtt_saved_valid);
    fail_read = -1;
    assert(i915_gpu_engine_plan_memory(0x6E000000ULL, 0x2000000U,
        I915_GPU_ENGINE_FRAME_RESERVATION_BYTES, 65536U, &plan) == 0);
    assert(plan.blocks[4].bytes == I915_GPU_ENGINE_FRAME_BYTES);
    assert(plan.blocks[5].bytes == I915_GPU_ENGINE_FRAME_BYTES);
    assert(i915_gpu_engine_ggtt_prepare(&plan, &image) == 0);
    {
        unsigned page, block, count = 0;
        for (page = 0; page < image.page_count; page++) {
            int mapped = 0;
            for (block = 0; block < I915_GPU_ENGINE_MEMORY_BLOCKS; block++)
                if (page * 4096U >= plan.blocks[block].offset &&
                    page * 4096U < plan.blocks[block].offset + plan.blocks[block].bytes)
                    mapped = 1;
            assert(image.ptes[page] == (mapped ?
                0x6E000001ULL + (uint64_t)page * 4096U : 0));
            count += mapped;
        }
        assert(count == 1558);
        assert(image.ptes[2047] == 0);
    }
    policy.confirmed_conditions = 0;
    blockers = 99;
    assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -6);
    assert(blockers == 7 && !gpu_engine_staged_valid);
    policy.confirmed_conditions = 7;
    extra_alias_first = 0x1FE9;
    extra_alias_pages = 23;
    extra_alias_physical = 0x6E7E9000ULL;
    detail_count = 0;
    assert(i915_gpu_engine_reservation_stage(&plan, &policy, &blockers) == -6);
    assert(blockers == (I915_GPU_ENGINE_BLOCKED_REFERENCE |
                        I915_GPU_ENGINE_BLOCKED_APERTURE));
    assert(external_count == 23 && detail_count == 23 && omitted_count == 0);
    assert(!gpu_engine_staged_valid && gpu_engine_regions.count == 2);
    extra_alias_pages = 0;
    assert(i915_gpu_engine_ggtt_discard() == 0);
    fail_read = (int)reads + 2047 * 2;
    assert(i915_gpu_engine_ggtt_capture(0x2000000U,
        I915_GPU_ENGINE_FRAME_RESERVATION_BYTES) == -4);
    assert(!gpu_engine_ggtt_saved_valid);
    fail_read = -1;
    fail_read = (int)reads + 4096 + 2047 * 2;
    assert(i915_gpu_engine_ggtt_capture(0x2000000U,
        I915_GPU_ENGINE_FRAME_RESERVATION_BYTES) == -4);
    assert(!gpu_engine_ggtt_saved_valid);
    fail_read = -1;
    assert(i915_gpu_engine_diagnose_journal() == 0);
    assert(!gpu_engine_ggtt_saved_valid && lock_depth == 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-journal-") as temp:
            path = pathlib.Path(temp)
            cfile = path / "test.c"
            binary = path / "test"
            cfile.write_text(harness + planner + journal + cases)
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_handoff_mock_mmio(self):
        compiler = shutil.which("cc")
        if compiler is None:
            self.fail("A host C compiler is required for mock-MMIO validation")
        source = (ROOT / "i915_gpu_engine.c").read_text()
        start = source.index("static int gpu_engine_observe_handoff(void)")
        end = source.index("#define GPU_ENGINE_BCS_MI_MODE", start)
        observation = source[start:end]
        self.assertNotIn("gpu_test_write", observation)
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "i915_gpu_engine.h"
#define GPU_ENGINE_FORCEWAKE_ACK_GT 0x130044U
#define GPU_ENGINE_FORCEWAKE_BIT 1U
#define GPU_ENGINE_GUC_STATUS 0xC000U
#define GPU_ENGINE_GUC_SCRATCH_BASE 0xC180U
#define GPU_ENGINE_GUC_SCRATCH_COUNT 16U
#define GPU_ENGINE_BCS_BASE 0x22000U
static int gpu_device, gpu_engine_forcewake_owned = 1;
static uint32_t ack = 1, status_before = 0x8003F0ECU, status_after = 0x8003F0ECU;
static unsigned status_reads, scratch_reads;
static int bad_scratch = -1, gate_logged, warning_logged, reset_logged;
static int bad_internal = -1;
static unsigned internal_reads;
static const uint32_t internal_offsets[] = {
    0xC050U, 0xC340U, 0xC314U, 0x22080U, 0x2229CU, 0x220D0U, 0xA090U
};
static const uint32_t internal_values[] = {
    0x1EC001U, 0x10001U, 1U, 0x12345000U, 8U, 7U, 0x40000U
};
static void gpu_log(const char *s) {
    if (strstr(s, "gate CLOSED")) gate_logged++;
    if (strstr(s, "status changed")) warning_logged++;
    if (strstr(s, "reset bit observed")) reset_logged++;
}
static void gpu_engine_log_hex(const char *s, uint32_t value) {
    if (!strcmp(s, "GuC ukernel status")) assert(value == ((status_after >> 8) & 255U));
    if (!strcmp(s, "GuC bootrom status")) assert(value == ((status_after >> 1) & 127U));
    if (!strcmp(s, "WOPCM size bytes")) assert(value == 0x1EC000U);
    if (!strcmp(s, "WOPCM relative offset bytes")) assert(value == 0x10000U);
    if (!strcmp(s, "BCS disable legacy mode bit")) assert(value == 1U);
    if (!strcmp(s, "BCS catastrophic error bit")) assert(value == 1U);
    if (!strcmp(s, "GT RC6 enable bit")) assert(value == 1U);
}
static uint32_t gpu_test_read_reg(const void *dev, uint32_t offset) {
    unsigned i;
    (void)dev;
    if (offset == GPU_ENGINE_FORCEWAKE_ACK_GT) return ack;
    if (offset == GPU_ENGINE_GUC_STATUS)
        return status_reads++ == 0 ? status_before : status_after;
    for (i = 0; i < 7; i++)
        if (offset == internal_offsets[i]) {
            internal_reads++;
            return (int)i == bad_internal ? UINT32_MAX : internal_values[i];
        }
    assert(offset >= 0xC180U && offset <= 0xC1BCU && !(offset & 3U));
    scratch_reads++;
    return (int)((offset - 0xC180U) / 4U) == bad_scratch ? UINT32_MAX : 0;
}
static void clear_reads(void) {status_reads = scratch_reads = 0;}
'''
        cases = r'''
int main(void) {
    assert(gpu_engine_observe_handoff() == 0);
    assert(status_reads == 2 && scratch_reads == 16 && gate_logged == 1);
    clear_reads(); status_after |= 1U;
    assert(gpu_engine_observe_handoff() == 0);
    assert(warning_logged == 1 && reset_logged == 1 && gate_logged == 2);
    clear_reads(); gpu_engine_forcewake_owned = 0;
    assert(gpu_engine_observe_handoff() == -2 && !status_reads);
    gpu_engine_forcewake_owned = 1; ack = UINT32_MAX;
    assert(gpu_engine_observe_handoff() == -4 && !status_reads);
    ack = 0;
    assert(gpu_engine_observe_handoff() == -2 && !status_reads);
    ack = 1; status_before = UINT32_MAX;
    assert(gpu_engine_observe_handoff() == -4 && !scratch_reads);
    clear_reads(); status_before = 0; status_after = UINT32_MAX;
    assert(gpu_engine_observe_handoff() == -4 && scratch_reads == 16);
    clear_reads(); status_after = 0; bad_scratch = 15;
    assert(gpu_engine_observe_handoff() == -4 && status_reads == 1);
    assert(gate_logged == 2);
    bad_scratch = -1;
    {
        unsigned i;
        for (i = 0; i < 7; i++) {
            clear_reads(); bad_internal = (int)i;
            assert(gpu_engine_observe_handoff() == -4);
            assert(gate_logged == 2);
        }
    }
    bad_internal = -1; clear_reads(); internal_reads = 0;
    assert(gpu_engine_observe_handoff() == 0);
    assert(internal_reads == 7 && gate_logged == 3);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-handoff-") as temp:
            path = pathlib.Path(temp)
            cfile = path / "test.c"
            binary = path / "test"
            cfile.write_text(harness + observation + cases)
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True,
            )
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
