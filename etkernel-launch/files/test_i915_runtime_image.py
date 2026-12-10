"""Compile and verify the actual empty Gen12 XCS runtime-buffer image."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent


class RuntimeImageTest(unittest.TestCase):
    def test_pphwsp_ring_and_fail_closed_verification(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        source = (ROOT / "i915_gpu_engine.c").read_text()
        fragment = source[source.index("static int gpu_engine_runtime_validate("):
                           source.index("static int gpu_engine_descriptor_inputs(")]
        for forbidden in ("gpu_test_read", "gpu_test_write", "i915_gpu_drv_lock"):
            self.assertNotIn(forbidden, fragment)
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "i915_gpu_engine.h"
#define GPU_TEST_PAGE_SIZE 4096U
#define GPU_TEST_VENDOR_INTEL 0x8086U
#define GPU_TEST_DEVICE_ADL_N 0x46D2U
static unsigned logs, plan_calls, verify_calls;
static int plan_error, verify_error;
static struct i915_gpu_engine_init_plan plan;
static struct i915_gpu_engine_memory_plan memory;
static struct i915_gpu_engine_ppgtt_request request;
static struct i915_gpu_engine_ppgtt_image ppgtt;
static struct i915_gpu_engine_lrc_state_image lrc;
int i915_gpu_engine_verify_ppgtt(uint32_t vendor, uint32_t device,
    const struct i915_gpu_engine_ppgtt_request *input,
    const struct i915_gpu_engine_ppgtt_image *image) {
    (void)vendor; (void)device; (void)input; (void)image; return 0;
}
int i915_gpu_engine_verify_blt_batch(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *input_memory,
    const struct i915_gpu_engine_ppgtt_request *input_request,
    const struct i915_gpu_engine_ppgtt_image *input_ppgtt,
    const struct i915_gpu_engine_blt_batch_image *batch) {
    (void)vendor; (void)device; (void)generation; (void)input_memory;
    (void)input_request; (void)input_ppgtt; (void)batch; return 0;
}
int i915_gpu_engine_verify_blt_batch_payload(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *input_memory,
    const struct i915_gpu_engine_ppgtt_request *input_request,
    const struct i915_gpu_engine_ppgtt_image *input_ppgtt,
    const struct i915_gpu_engine_blt_batch_image *batch,
    const struct i915_gpu_engine_blt_batch_payload *payload) {
    (void)vendor; (void)device; (void)generation; (void)input_memory;
    (void)input_request; (void)input_ppgtt; (void)batch; (void)payload;
    return 0;
}
int i915_gpu_engine_verify_blt_ring(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *input_memory,
    const struct i915_gpu_engine_ppgtt_request *input_request,
    const struct i915_gpu_engine_ppgtt_image *input_ppgtt,
    const struct i915_gpu_engine_blt_batch_image *batch,
    const struct i915_gpu_engine_blt_ring_image *ring) {
    (void)vendor; (void)device; (void)generation; (void)input_memory;
    (void)input_request; (void)input_ppgtt; (void)batch; (void)ring; return 0;
}
static struct i915_gpu_engine_runtime_image image, saved;
static void gpu_log(const char *s) { assert(s); logs++; }
static int gpu_engine_lrc_overlap(const void *a, size_t an,
                                  const void *b, size_t bn) {
    uintptr_t ap = (uintptr_t)a, bp = (uintptr_t)b;
    return ap <= bp ? bp - ap < an : ap - bp < bn;
}
int i915_gpu_engine_verify_lrc_state(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *m,
    const struct i915_gpu_engine_ppgtt_request *r,
    const struct i915_gpu_engine_ppgtt_image *p,
    const struct i915_gpu_engine_lrc_state_image *l) {
    verify_calls++;
    if (verify_error) return verify_error;
    if (!m || !r || !p || !l || vendor != 0x8086 || device != 0x46D2 ||
        generation != r->generation || generation != p->generation ||
        generation != l->generation) return -2;
    return 0;
}
int i915_gpu_engine_plan_init_ppgtt(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *m,
    const struct i915_gpu_engine_ppgtt_request *r,
    const struct i915_gpu_engine_ppgtt_image *p,
    struct i915_gpu_engine_init_plan *out) {
    plan_calls++;
    if (plan_error) return plan_error;
    if (!m || !r || !p || !out || vendor != 0x8086 || device != 0x46D2)
        return -1;
    if (generation != r->generation || generation != p->generation) return -2;
    *out = plan;
    return 0;
}
static void reset(void) {
    memset(&memory, 0, sizeof(memory));
    memset(&request, 0, sizeof(request));
    memset(&ppgtt, 0, sizeof(ppgtt));
    memset(&lrc, 0, sizeof(lrc));
    memset(&plan, 0, sizeof(plan));
    memset(&image, 0xA5, sizeof(image));
    request.generation = ppgtt.generation = lrc.generation = 31;
    plan.context.ring_aperture = 0x2014000;
    plan.context.ring_bytes = I915_GPU_ENGINE_RING_BYTES;
    plan.context.per_context_hwsp_aperture = 0x2003000;
    plan.context.missing_dependencies = 15;
}
'''
        cases = r'''
int main(void) {
    unsigned i;
    reset();
    assert(i915_gpu_engine_build_runtime_image(0x8086, 0x46D2, 31,
           &memory, &request, &ppgtt, &lrc, &image) == 0);
    assert(image.generation == 31);
    assert(image.pphwsp_aperture == 0x2003000 && image.pphwsp_bytes == 4096);
    assert(image.ring_aperture == 0x2014000 && image.ring_bytes == 16384);
    assert(image.ring_head == 0 && image.ring_tail == 0 && image.ring_control == 0x3001);
    assert(image.missing_dependencies == 15 && !image.execution_permitted);
    for (i = 0; i < I915_GPU_ENGINE_PPHWSP_DWORDS; i++) assert(image.pphwsp[i] == 0);
    for (i = 0; i < I915_GPU_ENGINE_RING_DWORDS; i++) assert(image.ring[i] == 0);
    assert(i915_gpu_engine_verify_runtime_image(0x8086, 0x46D2, 31,
           &memory, &request, &ppgtt, &lrc, &image) == 0);
    saved = image;
    for (i = 0; i < I915_GPU_ENGINE_PPHWSP_DWORDS; i++) {
        image.pphwsp[i] = 1;
        assert(i915_gpu_engine_verify_runtime_image(0x8086, 0x46D2, 31,
               &memory, &request, &ppgtt, &lrc, &image) == -2);
        image.pphwsp[i] = 0;
    }
    for (i = 0; i < I915_GPU_ENGINE_RING_DWORDS; i++) {
        image.ring[i] = 0x05000000;
        assert(i915_gpu_engine_verify_runtime_image(0x8086, 0x46D2, 31,
               &memory, &request, &ppgtt, &lrc, &image) == -2);
        image.ring[i] = 0;
    }
    image = saved; image.generation++;
    assert(i915_gpu_engine_verify_runtime_image(0x8086, 0x46D2, 31,
           &memory, &request, &ppgtt, &lrc, &image) == -2);
    image = saved; image.pphwsp_aperture += 4096;
    assert(i915_gpu_engine_verify_runtime_image(0x8086, 0x46D2, 31,
           &memory, &request, &ppgtt, &lrc, &image) == -2);
    image = saved; image.pphwsp_bytes--;
    assert(i915_gpu_engine_verify_runtime_image(0x8086, 0x46D2, 31,
           &memory, &request, &ppgtt, &lrc, &image) == -2);
    image = saved; image.ring_aperture += 4096;
    assert(i915_gpu_engine_verify_runtime_image(0x8086, 0x46D2, 31,
           &memory, &request, &ppgtt, &lrc, &image) == -2);
    image = saved; image.ring_bytes >>= 1;
    assert(i915_gpu_engine_verify_runtime_image(0x8086, 0x46D2, 31,
           &memory, &request, &ppgtt, &lrc, &image) == -2);
    image = saved; image.ring_head = 8;
    assert(i915_gpu_engine_verify_runtime_image(0x8086, 0x46D2, 31,
           &memory, &request, &ppgtt, &lrc, &image) == -2);
    image = saved; image.ring_tail = 8;
    assert(i915_gpu_engine_verify_runtime_image(0x8086, 0x46D2, 31,
           &memory, &request, &ppgtt, &lrc, &image) == -2);
    image = saved; image.ring_control ^= 1;
    assert(i915_gpu_engine_verify_runtime_image(0x8086, 0x46D2, 31,
           &memory, &request, &ppgtt, &lrc, &image) == -2);
    image = saved; image.missing_dependencies = 0;
    assert(i915_gpu_engine_verify_runtime_image(0x8086, 0x46D2, 31,
           &memory, &request, &ppgtt, &lrc, &image) == -2);
    image = saved; image.execution_permitted = 1;
    assert(i915_gpu_engine_verify_runtime_image(0x8086, 0x46D2, 31,
           &memory, &request, &ppgtt, &lrc, &image) == -2);
    image = saved; plan_error = -71;
    assert(i915_gpu_engine_build_runtime_image(0x8086, 0x46D2, 31,
           &memory, &request, &ppgtt, &lrc, &image) == -71);
    assert(memcmp(&image, &saved, sizeof(image)) == 0);
    plan_error = 0; verify_error = -72;
    assert(i915_gpu_engine_verify_runtime_image(0x8086, 0x46D2, 31,
           &memory, &request, &ppgtt, &lrc, &image) == -72);
    verify_error = 0;
    plan.context.ring_bytes = 8192;
    assert(i915_gpu_engine_build_runtime_image(0x8086, 0x46D2, 31,
           &memory, &request, &ppgtt, &lrc, &image) == -2);
    assert(memcmp(&image, &saved, sizeof(image)) == 0);
    plan.context.ring_bytes = I915_GPU_ENGINE_RING_BYTES;
    assert(i915_gpu_engine_build_runtime_image(0x8086, 0x46D2, 0,
           &memory, &request, &ppgtt, &lrc, &image) == -1);
    assert(i915_gpu_engine_build_runtime_image(0, 0x46D2, 31,
           &memory, &request, &ppgtt, &lrc, &image) == -3);
    assert(i915_gpu_engine_build_runtime_image(0x8086, 0x46D2, 31,
           NULL, &request, &ppgtt, &lrc, &image) == -1);
    assert(i915_gpu_engine_build_runtime_image(0x8086, 0x46D2, 31,
           &memory, NULL, &ppgtt, &lrc, &image) == -1);
    assert(i915_gpu_engine_build_runtime_image(0x8086, 0x46D2, 31,
           &memory, &request, NULL, &lrc, &image) == -1);
    assert(i915_gpu_engine_build_runtime_image(0x8086, 0x46D2, 31,
           &memory, &request, &ppgtt, NULL, &image) == -1);
    assert(i915_gpu_engine_build_runtime_image(0x8086, 0x46D2, 31,
           &memory, &request, &ppgtt, &lrc, NULL) == -1);
    assert(i915_gpu_engine_build_runtime_image(0x8086, 0x46D2, 31,
           &memory, &request, &ppgtt, &lrc,
           (struct i915_gpu_engine_runtime_image *)&memory) == -1);
    assert(memcmp(&image, &saved, sizeof(image)) == 0);
    assert(logs && plan_calls && verify_calls);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-runtime-image-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness + fragment + cases)
            subprocess.run([compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
