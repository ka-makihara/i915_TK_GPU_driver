"""Compile and verify the actual RAM-only Gen12 XCS state-page builder."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent


class LrcStateTest(unittest.TestCase):
    def test_partial_lrc_page_and_corruption_checks(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        source = (ROOT / "i915_gpu_engine.c").read_text()
        fragment = source[source.index("static int gpu_engine_lrc_overlap("):
                           source.index("static int gpu_engine_runtime_validate(")]
        for forbidden in ("gpu_test_read", "gpu_test_write"):
            self.assertNotIn(forbidden, fragment)
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "i915_gpu_engine.h"
#define GPU_TEST_VENDOR_INTEL 0x8086U
#define GPU_TEST_DEVICE_ADL_N 0x46D2U
static unsigned logs, plan_calls;
static int plan_error;
static struct i915_gpu_engine_init_plan fixture;
static void gpu_log(const char *s) { assert(s); logs++; }
int i915_gpu_engine_plan_init_ppgtt(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    struct i915_gpu_engine_init_plan *plan) {
    const uint32_t offsets[22] = {
        0x22244,0x22034,0x22030,0x22038,0x2203C,0x22168,0x22140,
        0x22110,0x221C0,0x221C4,0x221C8,0x22180,0x222B4,
        0x223A8,0x2228C,0x22288,0x22284,0x22280,
        0x2227C,0x22278,0x22274,0x22270
    };
    unsigned i;
    plan_calls++;
    if (plan_error) return plan_error;
    if (!memory || !request || !ppgtt || !plan || !generation) return -1;
    if (vendor != 0x8086 || device != 0x46D2) return -3;
    if (generation != request->generation || generation != ppgtt->generation)
        return -2;
    memset(&fixture, 0, sizeof(fixture));
    fixture.generation = generation;
    fixture.context.slot_count = I915_GPU_ENGINE_CONTEXT_SLOTS;
    fixture.context.missing_dependencies = 15;
    fixture.context.execution_permitted = 0;
    fixture.context.per_context_hwsp_aperture = 0x2003000;
    for (i = 0; i < I915_GPU_ENGINE_CONTEXT_SLOTS; i++) {
        fixture.context.slots[i].value_dword =
            i < 13 ? 3 + 2 * i : 35 + 2 * (i - 13);
        fixture.context.slots[i].register_offset = offsets[i];
        fixture.context.slots[i].value_known = 1;
    }
    fixture.context.slots[0].value = 0x90009;
    fixture.context.slots[3].value = 0x2014000;
    fixture.context.slots[4].value = 0x3001;
    fixture.context.slots[8].value_known = 0;
    fixture.context.slots[9].value_known = 0;
    fixture.context.slots[13].value_known = 0;
    for (i = 14; i < I915_GPU_ENGINE_CONTEXT_SLOTS; i++)
        fixture.context.slots[i].value_known = 1;
    fixture.context.slots[20].value = request->table_physical[0] >> 32;
    fixture.context.slots[21].value = request->table_physical[0];
    *plan = fixture;
    return 0;
}
static struct i915_gpu_engine_memory_plan memory;
static struct i915_gpu_engine_ppgtt_request request;
static struct i915_gpu_engine_ppgtt_image ppgtt;
static struct i915_gpu_engine_lrc_state_image image, saved;
static void reset_inputs(void) {
    memset(&memory, 0, sizeof(memory));
    memset(&request, 0, sizeof(request));
    memset(&ppgtt, 0, sizeof(ppgtt));
    request.generation = ppgtt.generation = 55;
    request.table_physical[0] = ppgtt.table_physical[0] = 0x100005000ULL;
}
'''
        cases = r'''
int main(void) {
    unsigned i;
    reset_inputs();
    memset(&image, 0xA5, sizeof(image));
    assert(i915_gpu_engine_build_lrc_state(0x8086, 0x46D2, 55, &memory,
           &request, &ppgtt, &image) == 0);
    assert(plan_calls == 1);
    assert(image.generation == 55 && image.per_context_hwsp_aperture == 0x2003000);
    assert(image.pml4_physical == 0x100005000ULL);
    assert(image.dword_count == 1024 && image.missing_dependencies == 15);
    assert(image.execution_permitted == 0);
    assert(image.dwords[0] == 0);
    assert(image.dwords[1] == 0x11081019);
    assert(image.dwords[33] == 0x11081011);
    assert(image.dwords[2] == 0x22244 && image.dwords[3] == 0x90009);
    assert(image.dwords[8] == 0x22038 && image.dwords[9] == 0x2014000);
    assert(image.dwords[10] == 0x2203C && image.dwords[11] == 0x3001);
    assert(image.dwords[18] == 0x221C0 && image.dwords[19] == 0);
    assert(image.dwords[20] == 0x221C4 && image.dwords[21] == 0);
    assert(image.dwords[34] == 0x223A8 && image.dwords[35] == 0);
    assert(image.dwords[48] == 0x22274 && image.dwords[49] == 1);
    assert(image.dwords[50] == 0x22270 && image.dwords[51] == 0x5000);
    assert((image.known_values[0] & (1U << 19)) == 0);
    assert((image.known_values[0] & (1U << 21)) == 0);
    assert((image.known_values[1] & (1U << (35 - 32))) == 0);
    assert(image.known_values[1] & (1U << (49 - 32)));
    assert(image.known_values[1] & (1U << (51 - 32)));
    assert(i915_gpu_engine_verify_lrc_state(0x8086, 0x46D2, 55, &memory,
           &request, &ppgtt, &image) == 0);
    saved = image;
    for (i = 0; i < 1024; i++) {
        image.dwords[i] ^= 1;
        assert(i915_gpu_engine_verify_lrc_state(0x8086, 0x46D2, 55, &memory,
               &request, &ppgtt, &image) == -2);
        image.dwords[i] ^= 1;
    }
    for (i = 0; i < 32; i++) {
        image.known_values[i] ^= 1;
        assert(i915_gpu_engine_verify_lrc_state(0x8086, 0x46D2, 55, &memory,
               &request, &ppgtt, &image) == -2);
        image.known_values[i] ^= 1;
    }
    image.generation++;
    assert(i915_gpu_engine_verify_lrc_state(0x8086, 0x46D2, 55, &memory,
           &request, &ppgtt, &image) == -2);
    image = saved; image.per_context_hwsp_aperture++;
    assert(i915_gpu_engine_verify_lrc_state(0x8086, 0x46D2, 55, &memory,
           &request, &ppgtt, &image) == -2);
    image = saved; image.pml4_physical++;
    assert(i915_gpu_engine_verify_lrc_state(0x8086, 0x46D2, 55, &memory,
           &request, &ppgtt, &image) == -2);
    image = saved; image.dword_count--;
    assert(i915_gpu_engine_verify_lrc_state(0x8086, 0x46D2, 55, &memory,
           &request, &ppgtt, &image) == -2);
    image = saved; image.missing_dependencies = 0;
    assert(i915_gpu_engine_verify_lrc_state(0x8086, 0x46D2, 55, &memory,
           &request, &ppgtt, &image) == -2);
    image = saved; image.execution_permitted = 1;
    assert(i915_gpu_engine_verify_lrc_state(0x8086, 0x46D2, 55, &memory,
           &request, &ppgtt, &image) == -2);

    image = saved; plan_error = -77;
    assert(i915_gpu_engine_build_lrc_state(0x8086, 0x46D2, 55, &memory,
           &request, &ppgtt, &image) == -77);
    assert(memcmp(&image, &saved, sizeof(image)) == 0);
    assert(i915_gpu_engine_verify_lrc_state(0x8086, 0x46D2, 55, &memory,
           &request, &ppgtt, &image) == -77);
    plan_error = 0;
    assert(i915_gpu_engine_build_lrc_state(0, 0x46D2, 55, &memory,
           &request, &ppgtt, &image) == -3);
    assert(i915_gpu_engine_build_lrc_state(0x8086, 0x46D2, 0, &memory,
           &request, &ppgtt, &image) == -1);
    assert(i915_gpu_engine_build_lrc_state(0x8086, 0x46D2, 54, &memory,
           &request, &ppgtt, &image) == -2);
    assert(memcmp(&image, &saved, sizeof(image)) == 0);
    assert(i915_gpu_engine_build_lrc_state(0x8086, 0x46D2, 55, NULL,
           &request, &ppgtt, &image) == -1);
    assert(i915_gpu_engine_build_lrc_state(0x8086, 0x46D2, 55, &memory,
           NULL, &ppgtt, &image) == -1);
    assert(i915_gpu_engine_build_lrc_state(0x8086, 0x46D2, 55, &memory,
           &request, NULL, &image) == -1);
    assert(i915_gpu_engine_build_lrc_state(0x8086, 0x46D2, 55, &memory,
           &request, &ppgtt, NULL) == -1);
    assert(i915_gpu_engine_verify_lrc_state(0x8086, 0x46D2, 55, &memory,
           &request, &ppgtt, NULL) == -1);
    assert(memcmp(&image, &saved, sizeof(image)) == 0);

    assert(i915_gpu_engine_build_lrc_state(0x8086, 0x46D2, 55, &memory,
           &request, &ppgtt, (struct i915_gpu_engine_lrc_state_image *)&memory) == -1);
    assert(i915_gpu_engine_build_lrc_state(0x8086, 0x46D2, 55, &memory,
           &request, &ppgtt, (struct i915_gpu_engine_lrc_state_image *)&request) == -1);
    assert(i915_gpu_engine_build_lrc_state(0x8086, 0x46D2, 55, &memory,
           &request, &ppgtt, (struct i915_gpu_engine_lrc_state_image *)&ppgtt) == -1);
    assert(logs > 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-lrc-state-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness + fragment + cases)
            subprocess.run([compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
