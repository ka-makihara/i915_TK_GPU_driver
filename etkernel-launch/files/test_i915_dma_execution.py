"""Compile the DMA entry point and exercise it with mocked engine MMIO."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent


def extract_function(source, signature):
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
    raise AssertionError("Unterminated function: " + signature)


class DmaExecutionTest(unittest.TestCase):
    def test_csb_snapshot_log_format(self):
        source = (ROOT / "i915_gpu_render.c").read_text()
        snapshot = extract_function(
            source, "static void gpu_test_log_csb_snapshot(")
        self.assertIn('cst_puts("; raw/non-atomic: CTX_STATUS_PTR=")', snapshot)
        self.assertIn('cst_puts(" HWSP_WRITE_PTR=")', snapshot)
        self.assertIn('cst_puts("] HI=")', snapshot)
        self.assertIn('cst_puts(" LO=")', snapshot)
        self.assertNotIn("=0x", snapshot)
        self.assertIn('gpu_test_log_csb_snapshot("at BCS timeout", completion);',
                      source)

    def test_completed_round_history_is_read_only_and_timeout_only(self):
        source = (ROOT / "i915_gpu_render.c").read_text()
        capture = extract_function(
            source, "static void gpu_test_capture_bcs_round_sample(")
        history = extract_function(
            source, "static void gpu_test_log_bcs_round_history(")
        benchmark = source[source.index("/* Step 6:"):source.index(
            "/* Step 7:")]
        self.assertIn("GPU_ENGINE_BCS_BASE + 0x3A0U", capture)
        self.assertIn("I915_GPU_ENGINE_CSB_WRITE_OFFSET", capture)
        self.assertIn("GPU_ENGINE_BCS_BASE + 0x234U", capture)
        self.assertIn("GPU_ENGINE_BCS_BASE + 0x034U", capture)
        self.assertIn("GPU_ENGINE_BCS_BASE + 0x030U", capture)
        self.assertIn("BCS completed-round history (raw/non-atomic)", history)
        self.assertIn("gpu_test_log_bcs_round_history();", benchmark)
        self.assertIn("gpu_test_capture_bcs_round_sample(loop, completion, reg_state);",
                      benchmark)
        self.assertLess(benchmark.index("if (!completed)"),
                        benchmark.index("gpu_test_log_bcs_round_history();"))
        self.assertLess(benchmark.index("if (*last_pixel != src[786431])"),
                        benchmark.index("gpu_test_capture_bcs_round_sample("))

    def test_timeout_snapshot_i386_compile(self):
        source = (ROOT / "i915_gpu_render.c").read_text()
        snapshot = extract_function(
            source[source.index("/* Step 6:"):], "if (!completed)")
        round_helpers = source[
            source.index("struct gpu_test_bcs_round_sample {"):
            source.index("static int gpu_test_execute_dma_copy(")]
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        with tempfile.TemporaryDirectory(prefix="i915-timeout-i386-") as tmp:
            cfile = pathlib.Path(tmp) / "timeout.c"
            cfile.write_text(r'''
#include <stdint.h>
#include "i915_gpu_engine.h"
#define GPU_ENGINE_BCS_BASE 0x22000U
#define GPU_ENGINE_FORCEWAKE_ACK_GT 0x130044U
extern int gpu_device;
uint32_t gpu_test_read_reg(const void *, uint32_t);
uint64_t gpu_direct_rdtsc(void);
void cst_puts(const char *);
void cst_puthex(uint32_t, int);
void cst_putu64(uint64_t);
void gpu_test_log_csb_snapshot(const char *, volatile uint32_t *);
''' + round_helpers + r'''
void capture_round_sample(volatile uint32_t *completion,
    volatile uint32_t *reg_state) {
    gpu_test_capture_bcs_round_sample(0U, completion, reg_state);
}
void timeout_snapshot(int completed, uint32_t loop, uint64_t start_tsc,
    volatile uint32_t *completion, volatile uint32_t *reg_state) {
    uint32_t i;
    uint64_t end_tsc;
''' + snapshot + r'''
restore_dma_ggtt:
    return;
}
''')
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=c99", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wframe-larger-than=1024",
                 "-I", str(ROOT), "-c", str(cfile),
                 "-o", str(pathlib.Path(tmp) / "timeout.o")], check=True)

    def test_real_device_refusal_diagnostic(self):
        diagnostic = (ROOT / "acrn_gpu_direct_test.c").read_text()
        entry = extract_function(diagnostic, "static int gpu_test_dma_journal_refusal(")
        main = diagnostic[diagnostic.index("void acrn_gpu_direct_test_main(void)"):]
        call = main.index("if (gpu_test_dma_journal_refusal() != 0)")
        self.assertLess(main.index("i915_gpu_engine_diagnose_dma_buffer()"), call)
        self.assertLess(call, main.index("i915_gpu_engine_execute_dma_transfer()"))
        self.assertIn("return;", main[call:main.index(
            "if (i915_gpu_engine_execute_dma_transfer()", call)])
        self.assertIn("PASS: BCS DMA resumed after journal release;", main)
        harness = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <sys/mman.h>
#include "i915_gpu_engine.h"
static int i915_gpu_render_recovery_required, gpu_display_started;
static void *gpu_scanout_access_owner;
static int gpu_engine_staged_valid, journal, depth, scenario;
static unsigned calls, verifies, discards, passes, errors;
static uint8_t *memory;
static void cst_puts(const char *s) {
    if (strstr(s, "PASS:")) passes++;
    if (strstr(s, "ERROR:")) errors++;
}
static int i915_gpu_drv_lock(void) {
    if (scenario == 1) return I915_GPU_ENGINE_ERR_BUSY;
    depth++;
    return 0;
}
static void i915_gpu_drv_unlock(void) { assert(depth == 1); depth--; }
static int i915_gpu_engine_ggtt_capture(uint32_t aperture, uint32_t bytes) {
    assert(depth == 1 && aperture == 0x02000000U &&
           bytes == I915_GPU_ENGINE_ACRN_DMA_BYTES);
    if (scenario == 2) return I915_GPU_ENGINE_ERR_MMIO;
    if (journal) return I915_GPU_ENGINE_ERR_BUSY;
    journal = 1;
    return 0;
}
int i915_gpu_engine_execute_dma_transfer(void) {
    assert(depth == 1 && journal);
    calls++;
    if (scenario == 3) return 0;
    if (scenario == 4) memory[0] ^= 1U;
    if (scenario == 5) memory[I915_GPU_ENGINE_ACRN_DMA_BYTES - 1U] ^= 1U;
    return I915_GPU_ENGINE_ERR_BUSY;
}
int i915_gpu_engine_ggtt_verify(void) {
    assert(depth == 1 && journal);
    verifies++;
    return scenario == 6 ? I915_GPU_ENGINE_ERR_MMIO : 0;
}
int i915_gpu_engine_ggtt_discard(void) {
    assert(depth == 1 && journal);
    discards++;
    if (scenario == 7) return I915_GPU_ENGINE_ERR_MMIO;
    journal = 0;
    return 0;
}
static int gpu_test_dma_task_refusal(void) {
    assert(depth == 1 && journal && calls == 1);
    if (scenario == 13) return I915_GPU_ENGINE_ERR_STATE;
    if (scenario == 14) memory[0] ^= 1U;
    if (scenario == 15) memory[I915_GPU_ENGINE_ACRN_DMA_BYTES - 1U] ^= 1U;
    return 0;
}
'''
        # ggtt_capture is public in the real header.
        harness = harness.replace("static int i915_gpu_engine_ggtt_capture(",
                                  "int i915_gpu_engine_ggtt_capture(")
        cases = r'''
int main(void) {
    memory = mmap((void *)(uintptr_t)I915_GPU_ENGINE_ACRN_DMA_BASE,
        I915_GPU_ENGINE_ACRN_DMA_BYTES, PROT_READ | PROT_WRITE,
        MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
    assert(memory == (void *)(uintptr_t)I915_GPU_ENGINE_ACRN_DMA_BASE);
    for (scenario = 0; scenario <= 15; scenario++) {
        journal = scenario == 12;
        i915_gpu_render_recovery_required = scenario == 8;
        gpu_display_started = scenario == 9;
        gpu_scanout_access_owner = scenario == 10 ? memory : NULL;
        gpu_engine_staged_valid = scenario == 11;
        calls = verifies = discards = passes = errors = 0U;
        memset(memory, 0xA5, I915_GPU_ENGINE_ACRN_DMA_BYTES);
        int result = gpu_test_dma_journal_refusal();
        assert(depth == 0);
        if (scenario == 0) {
            assert(result == 0 && calls == 1 && verifies == 1 &&
                   discards == 1 && passes == 2 && errors == 0 && !journal);
        } else {
            assert(result != 0 && passes == 0);
            if (scenario != 12 && scenario != 13) assert(errors > 0);
            if (scenario >= 3 && scenario <= 7) assert(journal);
            if (scenario == 12) assert(journal);
            if (scenario >= 13) assert(journal);
            if (scenario <= 2 || (scenario >= 8 && scenario <= 12))
                assert(calls == 0 && verifies == 0 && discards == 0);
            if (scenario >= 13)
                assert(calls == 1 && verifies == 0 && discards == 0);
            if (scenario >= 3 && scenario <= 5)
                assert(verifies == 0 && discards == 0);
            if (scenario == 6) assert(verifies == 1 && discards == 0);
            if (scenario == 7) assert(verifies == 1 && discards == 1);
        }
        for (unsigned i = 0; i < I915_GPU_ENGINE_ACRN_DMA_BYTES; i++) {
            unsigned changed = ((scenario == 4 || scenario == 14) && i == 0) ||
                ((scenario == 5 || scenario == 15) &&
                 i == I915_GPU_ENGINE_ACRN_DMA_BYTES - 1U);
            assert(memory[i] == (changed ? 0xA4 : 0xA5));
        }
    }
    assert(munmap(memory, I915_GPU_ENGINE_ACRN_DMA_BYTES) == 0);
    return 0;
}
'''
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        with tempfile.TemporaryDirectory(prefix="i915-journal-refusal-") as tmp:
            cfile = pathlib.Path(tmp) / "refusal.c"
            binary = pathlib.Path(tmp) / "refusal"
            cfile.write_text(harness + entry + cases)
            subprocess.run([compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT), str(cfile), "-o", str(binary)],
                           check=True)
            subprocess.run([str(binary)], check=True)
            cfile.write_text(r'''
#include <stddef.h>
#include <stdint.h>
#include "i915_gpu_engine.h"
extern int i915_gpu_render_recovery_required, gpu_display_started;
extern void *gpu_scanout_access_owner;
extern int gpu_engine_staged_valid;
void cst_puts(const char *);
int i915_gpu_drv_lock(void);
void i915_gpu_drv_unlock(void);
int gpu_test_dma_task_refusal(void);
''' + entry + r'''
int test_refusal_entry(void) { return gpu_test_dma_journal_refusal(); }
''')
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=c99", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wframe-larger-than=1024",
                 "-I", str(ROOT), "-c", str(cfile), "-o", str(binary) + ".o"],
                check=True)

    def test_upload_ring_completion_and_failure_reporting(self):
        source = (ROOT / "i915_gpu_render.c").read_text()
        diagnostic = (ROOT / "acrn_gpu_direct_test.c").read_text()
        csb_snapshot = extract_function(
            source, "static void gpu_test_log_csb_snapshot(")
        round_helpers = source[
            source.index("struct gpu_test_bcs_round_sample {"):
            source.index("static int gpu_test_execute_dma_copy(")]
        entry = ("int i915_gpu_render_recovery_required;\n" + csb_snapshot +
                 "\n" + round_helpers + source[
                     source.index("static int gpu_test_execute_dma_copy("):])
        entry += extract_function(
            diagnostic, "static int gpu_test_scanout_dma_benchmark(")
        # Bound mocked timeout cases without changing production code.
        entry = entry.replace("50000000U", "2U")
        entry = entry.replace("5000000U", "2U")
        engine = (ROOT / "i915_gpu_engine.c").read_text()
        ppgtt = engine[engine.index("static int gpu_engine_ppgtt_validate_request("):
                       engine.index("int i915_gpu_engine_plan_init_ppgtt(")]
        harness = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include "i915_gpu_engine.h"
#define GPU_TEST_VENDOR_INTEL 0x8086U
#define GPU_TEST_DEVICE_ADL_N 0x46D2U
#define GPU_ENGINE_BCS_BASE 0x22000U
#define GPU_BUFFER_COUNT 2U
#define I915_GPU_WIDTH 1920U
#define I915_GPU_HEIGHT 1080U
#define GPU_ENGINE_BCS_MI_MODE 0x2209CU
#define GPU_ENGINE_STOP_BIT (1U << 8)
#define GPU_ENGINE_IDLE_BIT (1U << 9)
#define GPU_TEST_GGTT_PTE_OFFSET 0x800000U
#define GPU_ENGINE_FORCEWAKE_GT 0xA188U
#define GPU_ENGINE_FORCEWAKE_ACK_GT 0x130044U
#define GPU_ENGINE_FORCEWAKE_BIT 1U
#define GPU_ENGINE_GFX_FLSH_CNTL 0x101008U
#define GPU_ENGINE_GFX_FLSH_ENABLE 1U
#define GPU_ENGINE_BCS_TLB_INV 0xCE04U
#define GPU_ENGINE_OA_TLB_INV 0xCE0CU
static int gpu_device, gpu_engine_forcewake_owned, gpu_engine_tlb_pending;
static int gpu_engine_3d_forcewake_pending;
static int gpu_engine_ggtt_saved_valid, gpu_engine_staged_valid;
static int lock_error, ready_error, lock_depth;
static unsigned lock_calls, unlock_calls, readiness_checks;
static int i915_gpu_drv_lock(void) {
    lock_calls++;
    if (lock_error) return lock_error;
    lock_depth++;
    return 0;
}
static void i915_gpu_drv_unlock(void) {
    assert(lock_depth > 0);
    lock_depth--;
    unlock_calls++;
}
struct i915_gpu_scanout_access {
    volatile void *base;
    uint64_t generation;
    uint32_t mapped_bytes, width, height, pitch_bytes, surface, aperture_wc;
};
struct i915_gpu_draw_area { uint32_t width, height, stride; };
struct i915_gpu_dirty_rect { uint32_t x, y, width, height; };
static struct i915_gpu_scanout_access *gpu_scanout_access_owner;
static int gpu_engine_journal_ready(void) {
    assert(lock_depth > 0 || gpu_scanout_access_owner != NULL);
    readiness_checks++;
    return ready_error;
}
static uint64_t gpu_device_generation = 1;
static uint32_t gpu_front_buffer, gpu_surface_offsets[2] = {0x1000000,0x1800000};
static uint64_t gpu_surface_phys[2] = {0x6C821000,0x6D010000};
static struct i915_gpu_draw_area draw_area = {1280,720,7680};
static struct i915_gpu_dirty_rect dirty_rects[2];
static uint32_t dirty_rect_count;
static unsigned scanout_begins, scanout_presents, scanout_ends;
static unsigned scanout_x, scanout_y, scanout_width, scanout_height;
static void i915_gpu_drv_get_draw_area(struct i915_gpu_draw_area *area) {
    *area = draw_area;
}
static int i915_gpu_drv_set_draw_area(uint32_t width, uint32_t height) {
    draw_area.width = width; draw_area.height = height; return 0;
}
static int i915_gpu_drv_scanout_access_end(struct i915_gpu_scanout_access *access) {
    assert(access == gpu_scanout_access_owner);
    gpu_scanout_access_owner = NULL; scanout_ends++; return 0;
}
static int i915_gpu_drv_scanout_access_present_rect(
    struct i915_gpu_scanout_access *access, uint32_t x, uint32_t y,
    uint32_t width, uint32_t height) {
    assert(access == gpu_scanout_access_owner);
    scanout_x = x; scanout_y = y;
    scanout_width = width; scanout_height = height;
    gpu_scanout_access_owner = NULL; scanout_presents++;
    memset(access, 0, sizeof(*access)); return 0;
}
static int i915_gpu_drv_scanout_access_present_dirty(
    struct i915_gpu_scanout_access *access) {
    assert(access == gpu_scanout_access_owner);
    gpu_scanout_access_owner = NULL; scanout_presents++;
    memset(access, 0, sizeof(*access)); return 0;
}
static int i915_gpu_drv_get_dirty_rect_count(uint32_t *count) {
    *count = dirty_rect_count; return 0;
}
static int i915_gpu_drv_get_dirty_rect_at(uint32_t index,
    struct i915_gpu_dirty_rect *rect) {
    assert(index < dirty_rect_count);
    *rect = dirty_rects[index];
    return 0;
}
static int i915_gpu_drv_scanout_access_begin(struct i915_gpu_scanout_access *access) {
    assert(gpu_scanout_access_owner == NULL);
    scanout_begins++;
    *access = (struct i915_gpu_scanout_access){
        (void *)(uintptr_t)0x41000000, 1, 0x800000,
        draw_area.width, draw_area.height, 7680, 1, 1
    };
    gpu_scanout_access_owner = access;
    return 0;
}
static unsigned scenario, submissions, tlb_waits, reported, errors;
static unsigned mmio_reads, mmio_writes;
static unsigned timeout_snapshots, timeout_register_reads, timeout_hex_count;
static unsigned csb_snapshots, csb_entry_lines, csb_status_ptr_reads;
static unsigned timeout_csb_snapshots, csb_snapshot_entry_lines;
static unsigned csb_snapshot_mmio_writes;
static unsigned round_history_headers, round_history_lines;
static uint32_t round_history_hex[7];
static uint64_t round_history_numbers[3];
static unsigned round_history_hex_count, round_history_number_count;
static uint32_t timeout_hex[14];
static uint64_t timeout_numbers[3];
static unsigned timeout_number_count;
static int recording_timeout, recording_csb, recording_round, stopped;
static uint64_t clock_ticks;
static void cst_puts(const char *s) {
    if (strstr(s, "Benchmark Results")) reported++;
    if (strstr(s, "ERROR:")) errors++;
    if (strstr(s, "BCS completed-round history")) {
        round_history_headers++;
    } else if (strstr(s, "I915_ENGINE: BCS round=")) {
        round_history_lines++;
        recording_round = 1;
        round_history_hex_count = round_history_number_count = 0U;
    } else if (strstr(s, "BCS timeout snapshot")) {
        assert(!stopped && gpu_engine_forcewake_owned);
        assert(timeout_register_reads == 9);
        timeout_snapshots++;
        recording_timeout = 1;
        timeout_hex_count = timeout_number_count = 0;
    } else if (strcmp(s, "before benchmark round 2") == 0) {
        assert(!stopped && gpu_engine_forcewake_owned && submissions > 0U);
        csb_snapshots++;
        recording_csb = 1;
        csb_snapshot_entry_lines = 0U;
        csb_snapshot_mmio_writes = mmio_writes;
    } else if (strcmp(s, "at BCS timeout") == 0) {
        assert(!stopped && gpu_engine_forcewake_owned);
        timeout_csb_snapshots++;
        recording_csb = 1;
        csb_snapshot_entry_lines = 0U;
        csb_snapshot_mmio_writes = mmio_writes;
    } else if (recording_csb && strstr(s, "CSB[")) {
        csb_entry_lines++;
        csb_snapshot_entry_lines++;
    } else if (recording_timeout && strcmp(s, "\r\n") == 0) {
        recording_timeout = 0;
    } else if (recording_round && strcmp(s, "\r\n") == 0) {
        assert(round_history_hex_count == 7U &&
               round_history_number_count == 3U);
        recording_round = 0;
    } else if (recording_csb && strcmp(s, "\r\n") == 0 &&
               csb_snapshot_entry_lines == I915_GPU_ENGINE_CSB_ENTRIES) {
        assert(mmio_writes == csb_snapshot_mmio_writes);
        recording_csb = 0;
    }
}
static void gpu_log(const char *s) { cst_puts(s); }
static void cst_puthex(uint32_t value, int digits) {
    (void)digits;
    if (recording_timeout) {
        assert(timeout_hex_count < 14);
        timeout_hex[timeout_hex_count++] = value;
    } else if (recording_round) {
        assert(round_history_hex_count < 7U);
        round_history_hex[round_history_hex_count++] = value;
    }
}
static void cst_putu64(uint64_t value) {
    if (recording_timeout) {
        assert(timeout_number_count < 3);
        timeout_numbers[timeout_number_count++] = value;
    } else if (recording_round) {
        assert(round_history_number_count < 3U);
        round_history_numbers[round_history_number_count++] = value;
    }
}
static int gpu_engine_wait_gt_ack(uint32_t bit) {
    assert(bit == 1);
    stopped = 0;
    timeout_register_reads = 0;
    return 0;
}
static int gpu_engine_release_gt(void) { gpu_engine_forcewake_owned = 0; return 0; }
static int gpu_engine_wait_bcs_tlb(void) {
    assert(gpu_engine_forcewake_owned && gpu_engine_tlb_pending);
    tlb_waits++;
    if (gpu_scanout_access_owner != NULL && tlb_waits == 2U &&
        scenario != 4) {
        uint8_t *base =
            (uint8_t *)(uintptr_t)I915_GPU_ENGINE_ACRN_DMA_BASE;
        assert(*(uint64_t *)(base + 0x7F5000) ==
            (0x6D010000ULL | 0x1B));
        assert(submissions == 0U);
    }
    if ((scenario == 4 && tlb_waits == 1) ||
        (scenario == 5 && tlb_waits == 2))
        return I915_GPU_ENGINE_ERR_TIMEOUT;
    gpu_engine_tlb_pending = 0;
    return 0;
}
static uint64_t gpu_direct_rdtsc(void) { clock_ticks += 1000; return clock_ticks; }
static uint64_t gpu_direct_calibrate_tsc(void) {
    return scenario == 6 ? 0 : 1000000000ULL;
}
static uint32_t gpu_test_read_reg(const void *dev, uint32_t reg) {
    (void)dev;
    assert(lock_depth > 0 || gpu_scanout_access_owner != NULL);
    mmio_reads++;
    if (reg == GPU_ENGINE_BCS_BASE + 0x3A0U) {
        csb_status_ptr_reads++;
        return 0x00000B0BU;
    }
    if ((scenario == 2 && submissions == 2) ||
        ((scenario == 9 || scenario == 10) && submissions == 3)) {
        if (reg >= GPU_ENGINE_BCS_BASE &&
            reg < GPU_ENGINE_BCS_BASE + 0x1000U &&
            reg != GPU_ENGINE_BCS_MI_MODE &&
            reg != GPU_ENGINE_BCS_BASE + 0x3A0U)
            timeout_register_reads++;
        if (scenario == 10 && reg != GPU_ENGINE_BCS_MI_MODE &&
            reg != GPU_ENGINE_BCS_BASE + 0x3A0U &&
            reg >= GPU_ENGINE_BCS_BASE &&
            reg < GPU_ENGINE_BCS_BASE + 0x1000U)
            return UINT32_MAX;
    }
    if (reg == GPU_ENGINE_BCS_MI_MODE)
        return scenario == 7 ? 0 : GPU_ENGINE_STOP_BIT | GPU_ENGINE_IDLE_BIT;
    if (reg >= GPU_TEST_GGTT_PTE_OFFSET + (0x1800000 / 4096) * 8 &&
        reg < GPU_TEST_GGTT_PTE_OFFSET + (0x2000000 / 4096) * 8) {
        unsigned offset = reg - GPU_TEST_GGTT_PTE_OFFSET - (0x1800000 / 4096) * 8;
        if (scenario == 8) return UINT32_MAX;
        return offset % 8 ? 0 : (uint32_t)(0x6D010000 + (offset / 8) * 4096) | 1;
    }
    return reg == GPU_ENGINE_FORCEWAKE_ACK_GT ? 1 : 0;
}
static void gpu_test_write_reg(const void *dev, uint32_t reg, uint32_t value) {
    uint8_t *base = (uint8_t *)(uintptr_t)I915_GPU_ENGINE_ACRN_DMA_BASE;
    uint32_t *ring = (uint32_t *)(base + 0x14000);
    uint32_t *state = (uint32_t *)(base + 0x4000);
    (void)dev;
    assert(lock_depth > 0 || gpu_scanout_access_owner != NULL);
    mmio_writes++;
    if (reg == GPU_ENGINE_BCS_MI_MODE &&
        (value & GPU_ENGINE_STOP_BIT)) stopped = 1;
    if (reg != GPU_ENGINE_BCS_BASE + 0x30) return;
    assert(value == 0x40 && state[7] == 0x40);
    assert(tlb_waits % 3U == 2U);
    assert(ring[0] == 0x54F00008 || ring[0] == 0x54000005);
    if (ring[0] == 0x54F00008) {
        assert(ring[10] == 0x13004002);
        assert(ring[11] == 0x02001004 && ring[12] == 0);
        assert(ring[13] >= 1 && ring[13] <= 11 &&
               ring[14] == 0 && ring[15] == 0);
        if (gpu_scanout_access_owner != NULL) {
            if (ring[4] == 0x02800000U) {
                assert(ring[5] == 0U);
                assert(ring[8] == 0x0201B000U && ring[9] == 0U);
            } else {
                assert(ring[4] == 0x0231C000U && ring[5] == 0U);
                assert(ring[8] == 0x02800000U && ring[9] == 0U);
            }
        }
    } else {
        assert(ring[7] == 0x13004002 && ring[8] == 0x02001004);
        assert(ring[10] == 1U && ring[13] == 0U);
    }
    assert(state[49] == 0 && state[51] == 0x407F9000);
    assert(*(uint64_t *)(base + 0x7F9000) == (0x407FA000ULL | 0x1B));
    assert(*(uint64_t *)(base + 0x7FA000) == (0x407FB000ULL | 0x1B));
    assert(*(uint64_t *)(base + 0x7FC000 + 27 * 8) == (0x4001B000ULL | 0x1B));
    submissions++;
    if (scenario == 1 || (scenario == 2 && submissions == 2) ||
        ((scenario == 9 || scenario == 10) && submissions == 3)) return;
    if (gpu_scanout_access_owner != NULL) {
        unsigned row;
        uint8_t *fb = (uint8_t *)(uintptr_t)0x41000000;
        uint64_t *pd = (uint64_t *)(base + 0x7FB000);
        uint64_t *pt = (uint64_t *)(base + 0x7F5000);
        assert(pd[20] == (0x407F5000ULL | 0x1B));
        assert(pt[0] == (0x6D010000ULL | 0x1B));
        if (((ring[3] >> 16) - (ring[2] >> 16)) > 1U)
            assert(pt[1] == (0x6D011000ULL | 0x1B));
        if (ring[0] == 0x54F00008 &&
            ring[4] >= 0x02800000 && ring[4] < 0x03000000) {
            unsigned left = ring[2] & 0xFFFFU;
            unsigned top = ring[2] >> 16;
            unsigned right = ring[3] & 0xFFFFU;
            unsigned bottom = ring[3] >> 16;
            unsigned width = right - left, height = bottom - top;
            unsigned offset = ring[4] - 0x02800000;
            assert(offset == 0U);
            assert((ring[1] & 0xFFFF) == 7680);
            assert(ring[7] == width * 4U);
            assert(width * height * 4U <= I915_GPU_ENGINE_FRAME_BYTES);
            for (row = 0; row < height; row++)
                memcpy(fb + offset + (top + row) * 7680 + left * 4U,
                    base + (ring[8] - 0x02000000U) +
                        row * (ring[7] == width * 4U ?
                            width * 4U : ring[7]), width * 4U);
        } else if (ring[0] == 0x54000005) {
            unsigned left = ring[2] & 0xFFFFU;
            unsigned top = ring[2] >> 16;
            unsigned right = ring[3] & 0xFFFFU;
            unsigned bottom = ring[3] >> 16;
            unsigned x, y;
            assert((ring[1] & 0xFFFFU) == 7680U);
            for (y = top; y < bottom; y++)
                for (x = left; x < right; x++)
                    ((uint32_t *)fb)[y * 1920U + x] = ring[6];
        } else {
            assert(ring[8] == 0x02800000 && ring[7] == 7680);
            for (row = 0; row < 768; row++)
                memcpy(base + 0x31C000 + row * 4096, fb + row * 7680, 4096);
        }
    } else {
        memcpy(base + 0x31C000, base + 0x1B000, I915_GPU_ENGINE_FRAME_BYTES);
    }
    if (scenario == 3) *(uint32_t *)(base + 0x31C000) = 0;
    *(uint32_t *)(base + 0x1000) =
        ring[0] == 0x54000005 ? ring[10] : ring[13];
}
int i915_gpu_engine_plan_dma_memory(uint32_t aperture, uint32_t ctx_bytes,
    struct i915_gpu_engine_memory_plan *plan) {
    const uint32_t offsets[] = {0x1000,0x3000,0x14000,0x19000,0x1B000,0x31C000};
    const uint32_t sizes[] = {4096,65536,16384,4096,3145728,3145728};
    unsigned i;
    assert(ctx_bytes == 65536);
    memset(plan, 0, sizeof(*plan));
    plan->stolen_phys = I915_GPU_ENGINE_ACRN_DMA_BASE;
    plan->reserved_bytes = I915_GPU_ENGINE_ACRN_DMA_BYTES;
    plan->aperture_offset = aperture;
    for (i = 0; i < 6; i++) {
        plan->blocks[i].offset = offsets[i];
        plan->blocks[i].bytes = sizes[i];
    }
    return 0;
}
int i915_gpu_engine_build_blt_batch(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    struct i915_gpu_engine_blt_batch_image *batch) {
    (void)vendor; (void)device; (void)generation; (void)memory;
    (void)request; (void)ppgtt;
    memset(batch, 0, sizeof(*batch));
    batch->dword_count = 11;
    batch->dwords[0] = 0x54F00008;
    batch->dwords[1] = 0x03CC1000;
    batch->dwords[4] = 0x0231C000;
    batch->dwords[7] = 4096;
    batch->dwords[8] = 0x0201B000;
    batch->dwords[10] = 0x05000000;
    return 0;
}
int i915_gpu_engine_build_lrc_state(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    struct i915_gpu_engine_lrc_state_image *state) {
    (void)vendor; (void)device; (void)generation; (void)memory;
    (void)request; (void)ppgtt;
    memset(state, 0, sizeof(*state));
    return 0;
}
'''
        cases = r'''
int main(void) {
    void *base = mmap((void *)(uintptr_t)I915_GPU_ENGINE_ACRN_DMA_BASE,
        I915_GPU_ENGINE_ACRN_DMA_BYTES, PROT_READ | PROT_WRITE,
        MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
    assert(base == (void *)(uintptr_t)I915_GPU_ENGINE_ACRN_DMA_BASE);
    void *fb = mmap((void *)(uintptr_t)0x41000000, 0x800000,
        PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
    assert(fb == (void *)(uintptr_t)0x41000000);
    memset(base, 0xA5, I915_GPU_ENGINE_ACRN_DMA_BYTES);
    lock_error = I915_GPU_ENGINE_ERR_BUSY;
    assert(i915_gpu_engine_execute_dma_transfer() == lock_error);
    assert(lock_calls == 1U && unlock_calls == 0U && lock_depth == 0);
    assert(mmio_reads == 0U && mmio_writes == 0U && readiness_checks == 0U);
    lock_error = 0;
    for (unsigned blocked = 0; blocked < 4U; blocked++) {
        struct i915_gpu_scanout_access access = {0};
        gpu_scanout_access_owner = blocked == 0U ? &access : NULL;
        gpu_engine_ggtt_saved_valid = blocked == 1U;
        gpu_engine_staged_valid = blocked == 2U;
        ready_error = blocked == 3U ? I915_GPU_ENGINE_ERR_STATE : 0;
        assert(i915_gpu_engine_execute_dma_transfer() ==
            (blocked == 3U ? I915_GPU_ENGINE_ERR_STATE :
                             I915_GPU_ENGINE_ERR_BUSY));
        assert(lock_depth == 0 && lock_calls == unlock_calls + 1U);
        assert(submissions == 0U && tlb_waits == 0U && reported == 0U);
        assert(mmio_reads == 0U && mmio_writes == 0U);
        for (unsigned i = 0; i < I915_GPU_ENGINE_ACRN_DMA_BYTES; i++)
            assert(((uint8_t *)base)[i] == 0xA5);
    }
    assert(readiness_checks == 1U);
    gpu_scanout_access_owner = NULL;
    gpu_engine_ggtt_saved_valid = gpu_engine_staged_valid = ready_error = 0;
    {
        struct i915_gpu_scanout_access access = {0};
        gpu_scanout_access_owner = &access;
        for (unsigned blocked = 0U; blocked < 3U; blocked++) {
            gpu_engine_ggtt_saved_valid = blocked == 0U;
            gpu_engine_staged_valid = blocked == 1U;
            ready_error = blocked == 2U ? I915_GPU_ENGINE_ERR_STATE : 0;
            assert(gpu_test_execute_dma_copy(
                &access, 0, NULL, 0U, 0U, 1,
                1024U, 768U, 0U, 0U, 0, 0U) ==
                (blocked == 2U ? I915_GPU_ENGINE_ERR_STATE :
                                 I915_GPU_ENGINE_ERR_BUSY));
            assert(gpu_scanout_access_owner == &access);
            assert(mmio_reads == 0U && mmio_writes == 0U &&
                   submissions == 0U && tlb_waits == 0U);
            for (unsigned i = 0U; i < I915_GPU_ENGINE_ACRN_DMA_BYTES; i++)
                assert(((uint8_t *)base)[i] == 0xA5);
        }
        gpu_scanout_access_owner = NULL;
        gpu_engine_ggtt_saved_valid = gpu_engine_staged_valid = ready_error = 0;
    }
    gpu_engine_3d_forcewake_pending = 1;
    assert(i915_gpu_engine_execute_dma_transfer() == I915_GPU_ENGINE_ERR_STATE);
    assert(submissions == 0 && tlb_waits == 0 && reported == 0 && errors > 0);
    assert(gpu_engine_3d_forcewake_pending && !gpu_engine_forcewake_owned);
    gpu_engine_3d_forcewake_pending = 0;
    for (scenario = 0; scenario <= 6; scenario++) {
        int result;
        submissions = tlb_waits = reported = errors = 0;
        timeout_snapshots = timeout_register_reads = 0;
        csb_snapshots = csb_entry_lines = csb_status_ptr_reads = 0;
        timeout_csb_snapshots = csb_snapshot_entry_lines = 0;
        round_history_headers = round_history_lines = 0;
        round_history_hex_count = round_history_number_count = 0;
        recording_round = 0;
        recording_csb = 0;
        clock_ticks = 0;
        memset(base, 0xA5, I915_GPU_ENGINE_ACRN_DMA_BYTES);
        result = i915_gpu_engine_execute_dma_transfer();
        assert(timeout_snapshots == (scenario == 2 ? 1U : 0U));
        assert(timeout_csb_snapshots == (scenario == 2 ? 1U : 0U));
        assert(csb_snapshots == (scenario == 0 || scenario == 6 ? 1U : 0U));
        assert(csb_entry_lines == (csb_snapshots + timeout_csb_snapshots) *
               I915_GPU_ENGINE_CSB_ENTRIES);
        assert(csb_status_ptr_reads == csb_snapshots + timeout_csb_snapshots +
               (scenario == 0 || scenario == 6 ? 10U : 0U) &&
               !recording_csb);
        assert(round_history_headers == 0U && round_history_lines == 0U);
        assert(lock_depth == 0 && lock_calls == unlock_calls + 1U);
        assert(!gpu_engine_forcewake_owned &&
               tlb_waits == (scenario == 4 ? 2U : 3U));
        if (scenario == 0) {
            assert(result == 0 && submissions == 11 && reported == 1 && errors == 0);
        } else if (scenario == 5) {
            assert(result != 0 && submissions == 0 && reported == 0);
        } else {
            /* Failed completion, pixel verification, or calibration is rejected. */
            assert(result != 0 && reported == 0);
            if (scenario == 1 || scenario == 3) assert(submissions == 1);
            if (scenario == 2) assert(submissions == 2);
            if (scenario == 4) assert(submissions == 0);
        }
    }
    for (unsigned failure = 0; failure < 3; failure++) {
        scenario = failure == 0 ? 2 : failure == 1 ? 9 : 10;
        submissions = tlb_waits = reported = errors = 0;
        timeout_snapshots = timeout_register_reads = 0;
        csb_snapshots = csb_entry_lines = csb_status_ptr_reads = 0;
        timeout_csb_snapshots = csb_snapshot_entry_lines = 0;
        round_history_headers = round_history_lines = 0;
        recording_csb = 0;
        assert(i915_gpu_engine_execute_dma_transfer() != 0);
        assert(submissions == (failure == 0 ? 2U : 3U));
        assert(reported == 0 && errors == 1 && tlb_waits == 3);
        assert(!gpu_engine_forcewake_owned && !recording_timeout);
        assert(timeout_snapshots == 1 && timeout_register_reads == 9);
        assert(csb_snapshots == (failure == 0 ? 0U : 1U) &&
               timeout_csb_snapshots == 1U &&
               csb_entry_lines == (csb_snapshots + timeout_csb_snapshots) *
                   I915_GPU_ENGINE_CSB_ENTRIES &&
               csb_status_ptr_reads == csb_snapshots + timeout_csb_snapshots +
                   (failure == 0U ? 0U : 1U) &&
               !recording_csb);
        assert(round_history_headers == (failure == 0U ? 0U : 1U) &&
               round_history_lines == (failure == 0U ? 0U : 1U));
        if (failure != 0U) {
            assert(round_history_numbers[0] == 1U &&
                   round_history_numbers[1] == 2U &&
                   round_history_numbers[2] == 2U);
            assert(round_history_hex[0] == 0x00000B0BU &&
                   round_history_hex[1] == 0U &&
                   round_history_hex[2] == 0U &&
                   round_history_hex[3] == 0U &&
                   round_history_hex[4] == 0U &&
                   round_history_hex[5] == 0U &&
                   round_history_hex[6] == 0x40U);
        }
        assert(timeout_hex_count == 13 && timeout_number_count == 3);
        assert(timeout_numbers[0] == (failure == 0 ? 2U : 3U));
        assert(timeout_numbers[1] == timeout_numbers[0] - 1);
        assert(timeout_numbers[2] == 1000);
        for (unsigned reg = 0; reg < 10; reg++)
            assert(timeout_hex[reg] == (reg == 7 ?
                GPU_ENGINE_STOP_BIT | GPU_ENGINE_IDLE_BIT :
                failure == 2 ? UINT32_MAX : 0));
        assert(timeout_hex[10] == 1 && timeout_hex[11] == 0 &&
               timeout_hex[12] == 0x40);
    }
    scenario = 0;
    submissions = tlb_waits = reported = errors = 0;
    memset(fb, 0xA5, 0x800000);
    assert(gpu_test_scanout_dma_benchmark() == 0);
    assert(submissions == 22 && reported == 2 && errors == 0 && tlb_waits == 6);
    assert(gpu_scanout_access_owner == NULL);
    assert(draw_area.width == 1280 && draw_area.height == 720);
    for (unsigned i = 0; i < 0x800000; i++)
        assert(((uint8_t *)fb)[i] == 0xA5);
    {
        const uint32_t stride = 7680U;
        const uint32_t bytes = 767U * stride + 4096U;
        uint8_t *image = malloc(bytes);
        assert(image != NULL);
        for (unsigned y = 0; y < 768; y++)
            for (unsigned x = 0; x < 1024; x++)
                ((uint32_t *)(image + y * stride))[x] =
                    0x12000000U | (y << 10) | x;
        i915_gpu_render_recovery_required = 1;
        scanout_begins = submissions = tlb_waits = 0U;
        dirty_rects[0] = (struct i915_gpu_dirty_rect){4U, 5U, 3U, 2U};
        dirty_rect_count = 1U;
        assert(i915_gpu_engine_present_framebuffer(
            (const uint32_t *)image, bytes, stride, 1024U, 768U) ==
            I915_GPU_ENGINE_ERR_STATE);
        assert(i915_gpu_engine_present_rect(
            (const uint32_t *)image, bytes, stride, 32U, 24U, 8U, 8U) ==
            I915_GPU_ENGINE_ERR_STATE);
        assert(i915_gpu_engine_present_dirty(
            (const uint32_t *)image, bytes, stride) ==
            I915_GPU_ENGINE_ERR_STATE);
        assert(i915_gpu_engine_present_rect_fill(
            (const uint32_t *)image, bytes, stride, 32U, 24U, 8U, 8U,
            4U, 4U, 8U, 8U, 0xFF123456U) ==
            I915_GPU_ENGINE_ERR_STATE);
        assert(scanout_begins == 0U && submissions == 0U && tlb_waits == 0U);
        assert(gpu_scanout_access_owner == NULL);
        dirty_rect_count = 0U;
        i915_gpu_render_recovery_required = 0;
        scenario = 0;
        draw_area.width = 1024; draw_area.height = 768;
        submissions = tlb_waits = reported = errors = 0;
        scanout_presents = scanout_ends = 0;
        i915_gpu_render_recovery_required = 0;
        assert(i915_gpu_engine_present_framebuffer(
            (const uint32_t *)image, bytes, stride, 1024, 768) == 0);
        assert(submissions == 1 && scanout_presents == 1 && scanout_ends == 0);
        assert(gpu_scanout_access_owner == NULL && !gpu_engine_forcewake_owned);
        for (unsigned y = 0; y < 768; y++) {
            for (unsigned x = 0; x < 1024; x++)
                assert(((uint32_t *)((uint8_t *)fb + y * stride))[x] ==
                    ((uint32_t *)(image + y * stride))[x]);
            assert(((uint32_t *)((uint8_t *)fb + y * stride))[1024] == 0xA5A5A5A5U);
        }
        {
            unsigned x = 17U, y = 23U, width = 37U, height = 29U;
            unsigned offset = (y * 1920U + x) * 4U;
            unsigned source_bytes = stride * 1080U - offset;
            memset(fb, 0xA5, 0x800000);
            draw_area.width = 1920; draw_area.height = 1080;
            submissions = tlb_waits = scanout_presents = scanout_ends = 0;
            assert(i915_gpu_engine_present_rect(
                (const uint32_t *)((const uint8_t *)image + offset),
                source_bytes, stride, width, height, x, y) == 0);
            assert(submissions == 1 && scanout_presents == 1);
            assert(scanout_x == x && scanout_y == y &&
                   scanout_width == width && scanout_height == height);
            for (unsigned row = 0; row < height; row++)
                for (unsigned column = 0; column < width; column++) {
                    uint32_t actual =
                        ((uint32_t *)((uint8_t *)fb +
                            (y + row) * stride))[x + column];
                    uint32_t expected =
                        ((uint32_t *)(image + (y + row) * stride))[x + column];
                    assert(actual == expected);
                }
            assert(((uint32_t *)((uint8_t *)fb + y * stride))[x - 1U] ==
                   0xA5A5A5A5U);
            assert(((uint32_t *)((uint8_t *)fb + y * stride))[x + width] ==
                   0xA5A5A5A5U);
            draw_area.width = 1024U;
            draw_area.height = 768U;
            dirty_rects[0] = (struct i915_gpu_dirty_rect){4U, 5U, 3U, 2U};
            dirty_rects[1] = (struct i915_gpu_dirty_rect){100U, 50U, 2U, 3U};
            dirty_rect_count = 2U;
            memset(fb, 0xA5, 0x800000);
            submissions = tlb_waits = scanout_presents = scanout_ends = 0;
            assert(i915_gpu_engine_present_dirty(
                (const uint32_t *)image, bytes, stride) == 0);
            assert(submissions == 2U && scanout_presents == 1U &&
                   scanout_ends == 0U && gpu_scanout_access_owner == NULL);
            for (unsigned row = 0U; row < 2U; row++)
                for (unsigned column = 0U; column < 3U; column++)
                    assert(((uint32_t *)((uint8_t *)fb +
                        (5U + row) * stride))[4U + column] ==
                        ((uint32_t *)(image + (5U + row) * stride))[4U + column]);
            for (unsigned row = 0U; row < 3U; row++)
                for (unsigned column = 0U; column < 2U; column++)
                    assert(((uint32_t *)((uint8_t *)fb +
                        (50U + row) * stride))[100U + column] ==
                        ((uint32_t *)(image + (50U + row) * stride))[100U + column]);
            assert(((uint32_t *)((uint8_t *)fb + 5U * stride))[3U] ==
                   0xA5A5A5A5U);
            dirty_rect_count = 0U;
            memset(fb, 0xA5, 0x800000);
            submissions = tlb_waits = scanout_presents = scanout_ends = 0;
            assert(i915_gpu_engine_present_rect_fill(
                (const uint32_t *)((const uint8_t *)image + offset),
                source_bytes, stride, width, height, x, y,
                x - 3U, y - 4U, 6U, 5U, 0xFF123456U) == 0);
            assert(submissions == 2 && scanout_presents == 1);
            assert(scanout_x == x - 3U && scanout_y == y - 4U &&
                   scanout_width == width + 3U &&
                   scanout_height == height + 4U);
            for (unsigned row = 0; row < height; row++)
                for (unsigned column = 0; column < width; column++) {
                    uint32_t expected =
                        ((uint32_t *)(image + (y + row) * stride))[x + column];
                    if (row == 0U && column < 3U)
                        expected = 0xFF123456U;
                    assert(((uint32_t *)((uint8_t *)fb +
                        (y + row) * stride))[x + column] == expected);
                }
            assert(((uint32_t *)((uint8_t *)fb +
                (y - 4U) * stride))[x - 3U] == 0xFF123456U);
        }
        assert(i915_gpu_engine_present_framebuffer(
            (const uint32_t *)image, bytes, stride, 1921, 600) != 0);
        assert(i915_gpu_engine_present_framebuffer(
            (const uint32_t *)image, bytes - 1, stride, 1024, 768) != 0);
        assert(scanout_presents == 1 && submissions == 2);
        free(image);
        draw_area.width = 1280; draw_area.height = 720;
        memset(fb, 0xA5, 0x800000);
    }
    {
        const unsigned sizes[][2] = {
            {1, 1}, {37, 29}, {640, 480}, {800, 600},
            {1280, 720}, {1280, 1024}, {1920, 409}, {1920, 410}, {1920, 1080}
        };
        const unsigned stride = 7680;
        uint32_t *image = malloc(stride * 1080);
        assert(image != NULL);
        for (unsigned i = 0; i < 1920 * 1080; i++)
            image[i] = 0xA7000000U | i;
        for (unsigned size = 0; size < sizeof(sizes) / sizeof(sizes[0]); size++) {
            unsigned width = sizes[size][0], height = sizes[size][1];
            unsigned rows = I915_GPU_ENGINE_FRAME_BYTES / (width * 4);
            unsigned bands = (height + rows - 1) / rows;
            unsigned bytes = (height - 1) * stride + width * 4;
            draw_area.width = width; draw_area.height = height;
            submissions = tlb_waits = reported = errors = 0;
            scanout_presents = scanout_ends = 0;
            memset(fb, 0xA5, 0x800000);
            assert(i915_gpu_engine_present_framebuffer(
                image, bytes, stride, width, height) == 0);
            assert(submissions == bands && tlb_waits == bands * 3);
            assert(scanout_presents == 1 && scanout_ends == 0 && errors == 0);
            for (unsigned y = 0; y < 1080; y++)
                for (unsigned x = 0; x < 1920; x++)
                    assert(((uint32_t *)fb)[y * 1920 + x] ==
                        (y < height && x < width ?
                            image[y * 1920 + x] : 0xA5A5A5A5U));
            assert(i915_gpu_engine_present_framebuffer(
                image, bytes - 1, stride, width, height) != 0);
        }
        {
            const unsigned dirty_sizes[][2] = {
                {1280U, 720U}, {1920U, 1080U}
            };

            for (unsigned size = 0U;
                 size < sizeof(dirty_sizes) / sizeof(dirty_sizes[0]);
                 size++) {
                unsigned width = dirty_sizes[size][0];
                unsigned height = dirty_sizes[size][1];
                unsigned rows = I915_GPU_ENGINE_FRAME_BYTES / (width * 4U);
                unsigned bands = (height + rows - 1U) / rows;
                unsigned bytes = (height - 1U) * stride + width * 4U;

                draw_area.width = width;
                draw_area.height = height;
                dirty_rects[0] = (struct i915_gpu_dirty_rect){
                    0U, 0U, width, height
                };
                dirty_rect_count = 1U;
                submissions = tlb_waits = reported = errors = 0U;
                scanout_presents = scanout_ends = 0U;
                memset(fb, 0xA5, 0x800000);
                assert(i915_gpu_engine_present_dirty(
                    image, bytes, stride) == 0);
                assert(submissions == bands && tlb_waits == bands * 3U);
                assert(scanout_presents == 1U && scanout_ends == 0U &&
                       gpu_scanout_access_owner == NULL && errors == 0U);
                for (unsigned y = 0U; y < 1080U; y++)
                    for (unsigned x = 0U; x < 1920U; x++)
                        assert(((uint32_t *)fb)[y * 1920U + x] ==
                            (y < height && x < width ?
                                image[y * 1920U + x] : 0xA5A5A5A5U));
            }
        }
        draw_area.width = 1920; draw_area.height = 1080;
        submissions = tlb_waits = reported = errors = 0;
        scanout_presents = scanout_ends = 0;
        scenario = 2;
        assert(i915_gpu_engine_present_framebuffer(
            image, stride * 1080, stride, 1920, 1080) != 0);
        assert(submissions == 2 && scanout_presents == 0 && scanout_ends == 1);
        assert(gpu_scanout_access_owner == NULL && !gpu_engine_forcewake_owned);
        scenario = 0;
        submissions = tlb_waits = reported = errors = 0;
        assert(i915_gpu_engine_present_framebuffer(
            image, stride * 1080, stride, 0, 1080) != 0);
        assert(i915_gpu_engine_present_framebuffer(
            image, stride * 1080, stride, 1920, 0) != 0);
        assert(i915_gpu_engine_present_framebuffer(
            image, stride * 1080, stride, 1920, 1081) != 0);
        assert(i915_gpu_engine_present_framebuffer(
            image, stride * 1080, stride - 1, 1920, 1080) != 0);
        assert(i915_gpu_engine_present_framebuffer(
            (const uint32_t *)((const uint8_t *)image + 1),
            stride * 1080 - 1, stride, 1920, 1080) != 0);
        assert(submissions == 0);
        draw_area.width = 1280; draw_area.height = 720;
        memset(fb, 0xA5, 0x800000);
        free(image);
    }
    for (unsigned failure = 0; failure < 3; failure++) {
        scenario = failure == 2 ? 8 : failure + 1;
        submissions = tlb_waits = reported = errors = 0;
        assert(gpu_test_scanout_dma_benchmark() != 0);
        assert(submissions == (scenario == 8 ? 0U : scenario) && reported == 0);
        assert(gpu_scanout_access_owner == NULL && !gpu_engine_forcewake_owned);
        assert(!i915_gpu_engine_recovery_required());
        assert(draw_area.width == 1280 && draw_area.height == 720);
        for (unsigned i = 0; i < 0x800000; i++)
            assert(((uint8_t *)fb)[i] == 0xA5);
    }
    scenario = 7;
    submissions = tlb_waits = reported = errors = 0;
    assert(gpu_test_scanout_dma_benchmark() != 0);
    assert(i915_gpu_render_recovery_required && gpu_scanout_access_owner != NULL);
    assert(i915_gpu_engine_recovery_required());
    assert(gpu_engine_forcewake_owned && tlb_waits == 2);
    {
        unsigned begins = scanout_begins;
        unsigned submissions_before = submissions;

        assert(i915_gpu_engine_present_framebuffer(
            NULL, 0U, 0U, 0U, 0U) == I915_GPU_ENGINE_ERR_STATE);
        assert(i915_gpu_engine_present_dirty(
            NULL, 0U, 0U) == I915_GPU_ENGINE_ERR_STATE);
        assert(i915_gpu_engine_present_rect_fill(
            NULL, 0U, 0U, 0U, 0U, 0U, 0U, 0U, 0U, 0U, 0U, 0U) ==
            I915_GPU_ENGINE_ERR_STATE);
        assert(scanout_begins == begins && submissions == submissions_before);
        assert(gpu_scanout_access_owner != NULL &&
               gpu_engine_forcewake_owned);
    }
    assert(munmap(fb, 0x800000) == 0);
    assert(munmap(base, I915_GPU_ENGINE_ACRN_DMA_BYTES) == 0);
    return 0;
}
'''
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        with tempfile.TemporaryDirectory() as tmp:
            cfile = pathlib.Path(tmp) / "dma.c"
            binary = pathlib.Path(tmp) / "dma"
            cfile.write_text(harness + ppgtt + entry + cases)
            subprocess.run([compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT), str(cfile), "-o", str(binary)],
                           check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
