"""Compile and test the actual RAM-only BCS initialization dependency planner."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent


class InitPlanTest(unittest.TestCase):
    def test_layout_and_register_dependencies(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        source = (ROOT / "i915_gpu_engine.c").read_text()
        planner = source[source.index("int i915_gpu_engine_plan_memory("):
                         source.index("static int gpu_engine_stolen_bounds(",
                                      source.index("int i915_gpu_engine_plan_memory("))]
        init = source[source.index("int i915_gpu_engine_build_mocs("):
                      source.index("static int gpu_engine_tx_error(")]
        self.assertNotIn("gpu_test_write", init)
        self.assertNotIn("gpu_test_read", init)
        harness = r'''
#include <assert.h>
#include <stdio.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "i915_gpu_engine.h"
#define GPU_TEST_VENDOR_INTEL 0x8086U
#define GPU_TEST_DEVICE_ADL_N 0x46D2U
#define GPU_ENGINE_BCS_BASE 0x22000U
#define GPU_TEST_PAGE_SIZE 4096U
#define GPU_TEST_FB_BYTES 0x7E9000U
#define GPU_BUFFER_COUNT 2U
static int gpu_device_ready = 1;
static struct { uint32_t device_id; } gpu_device = {0x46D2};
static uint64_t gpu_surface_phys[2] = {0x6C821000ULL, 0x6D010000ULL};
static uint32_t gpu_surface_offsets[2] = {0x1000000U, 0x1800000U};
static int lock_error, depth, logs, lock_calls, fail_lock_call;
static void gpu_log(const char *s) { assert(s); logs++; }
static int i915_gpu_drv_lock(void) {
    lock_calls++;
    if (lock_calls == fail_lock_call) return -101;
    if (lock_error) return lock_error;
    depth++; return 0;
}
static void i915_gpu_drv_unlock(void) { assert(depth > 0); depth--; }
static int gpu_engine_ranges_overlap(uint64_t a, uint64_t n, uint64_t b, uint64_t m) {
    return a < b + m && b < a + n;
}
'''
        cases = r'''
int main(void) {
    struct i915_gpu_engine_memory_plan memory;
    struct i915_gpu_engine_memory_plan small_memory;
    struct i915_gpu_engine_init_plan plan, before;
    struct i915_gpu_engine_mocs_image mocs, saved;
    struct i915_gpu_engine_context_id_pool id_pool, id_pool_before;
    struct i915_gpu_engine_ppgtt_request request = {0}, good_request;
    static struct i915_gpu_engine_ppgtt_image image;
    struct i915_gpu_engine_ppgtt_mapping swapped;
    static struct i915_gpu_engine_lrc_state_image lrc;
    static struct i915_gpu_engine_runtime_image runtime;
    struct i915_gpu_engine_blt_batch_image blt_batch, blt_batch_before;
    static struct i915_gpu_engine_blt_batch_payload blt_batch_payload;
    struct i915_gpu_engine_blt_batch_payload blt_batch_payload_before;
    struct i915_gpu_engine_blt_ring_image blt_ring, blt_ring_before;
    static struct i915_gpu_engine_blt_ring_payload blt_ring_payload;
    struct i915_gpu_engine_blt_ring_payload blt_ring_payload_before;
    struct i915_gpu_engine_full_frame_plan full_frame, full_frame_before;
    static uint32_t frame_pixels[I915_GPU_ENGINE_FRAME_PIXELS];
    struct i915_gpu_engine_context_descriptor descriptor, descriptor_before;
    struct i915_gpu_engine_context_descriptor allocated_descriptor;
    struct i915_gpu_engine_context_descriptor allocated_descriptor_before;
    struct i915_gpu_engine_context_descriptor batch_descriptors[2];
    struct i915_gpu_engine_context_descriptor batch_descriptors_before[2];
    struct i915_gpu_engine_context_descriptor active_descriptors[2];
    struct i915_gpu_engine_context_descriptor pending_descriptors[2];
    struct i915_gpu_engine_context_descriptor active_descriptors_before[2];
    struct i915_gpu_engine_context_descriptor pending_descriptors_before[2];
    uint32_t selected_release_ids[2];
    struct i915_gpu_engine_csb_batch csb_batch;
    struct i915_gpu_engine_csb_port_plan csb_plan, csb_plan_before;
    struct i915_gpu_engine_completed_contexts completed, completed_before;
    struct i915_gpu_engine_completed_contexts completed_corrupt;
    struct i915_gpu_engine_context_id_pool release_pool_saved;
    struct i915_gpu_engine_completed_contexts release_ledger_saved;
    struct i915_gpu_engine_csb_port_state release_ports_saved;
    struct i915_gpu_engine_csb_port_state release_ports = {0};
    struct i915_gpu_engine_csb_port_state pending_ports, pending_ports_before;
    const uint32_t controls[] = {
        0x37,0x37,0x37,5,5,0x37,0x17,0x17,0x27,0x27,
        0x77,0x77,0x57,0x57,0x67,0x67,0x4005,0x4005,
        0x60037,0x737,0x337,0x137,0x3B7,0x7B7
    };
    const uint32_t offsets[] = {0x400C, 0xB024, 0x22204, 0x22098, 0x2229C, 0x2209C, 0x22080};
    const uint32_t masks[] = {UINT32_MAX, 0xFFFF0000, 0x7F7F, UINT32_MAX, 8, 0x100, UINT32_MAX};
    const uint32_t values[] = {5, 0x100000, 0x606, UINT32_MAX, 0x80008, 0x1000000, 0x2001000};
    const enum i915_gpu_engine_setting_kind kinds[] = {
        I915_GPU_ENGINE_SETTING_VALUE, I915_GPU_ENGINE_SETTING_RMW,
        I915_GPU_ENGINE_SETTING_RMW, I915_GPU_ENGINE_SETTING_VALUE,
        I915_GPU_ENGINE_SETTING_MASKED, I915_GPU_ENGINE_SETTING_MASKED,
        I915_GPU_ENGINE_SETTING_VALUE
    };
    const uint32_t context_registers[] = {
        0x22244,0x22034,0x22030,0x22038,0x2203C,0x22168,0x22140,
        0x22110,0x221C0,0x221C4,0x221C8,0x22180,0x222B4,
        0x223A8,0x2228C,0x22288,0x22284,0x22280,
        0x2227C,0x22278,0x22274,0x22270
    };
    const uint32_t context_dwords[] = {
        3,5,7,9,11,13,15,17,19,21,23,25,27,
        35,37,39,41,43,45,47,49,51
    };
    const uint32_t context_values[] = {
        0x90009,0,0,0x2014000,0x3001,0,0,0,0,0,0x340,0,0,
        0,0,0,0,0,0,0,0,0
    };
    unsigned i;
    assert(i915_gpu_engine_build_mocs(0x8086, 0x46D2, &mocs) == 0);
    assert(mocs.uncached_index == 3 && mocs.unused_index == 2);
    for (i = 0; i < 64; i++) {
        uint32_t control = i < 24 ? controls[i] :
            (i == 49 || i == 51 || i == 61 ? 5 : 0x37);
        uint32_t l3 = (i == 3 || i == 5 || i == 6 || i == 8 ||
            i == 10 || i == 12 || i == 14 || i == 16 ||
            i == 50 || i == 51 || i == 60 || i == 62 || i == 63) ? 0x10 : 0x30;
        assert(mocs.global[i] == control);
        assert(((mocs.l3[i / 2] >> (16 * (i % 2))) & 0xFFFF) == l3);
    }
    saved = mocs;
    assert(i915_gpu_engine_build_mocs(0, 0x46D2, &mocs) == -3);
    assert(i915_gpu_engine_build_mocs(0x8086, 0, &mocs) == -3);
    assert(i915_gpu_engine_build_mocs(0x8086, 0x46D2, NULL) == -1);
    assert(memcmp(&mocs, &saved, sizeof(mocs)) == 0);
    assert(i915_gpu_engine_plan_memory(0x6E000000, 0x2000000, 0x100000, 65536, &memory) == 0);
    assert(i915_gpu_engine_plan_init(0x8086, 0x46D2, 42, &memory, &plan) == 0);
    assert(plan.generation == 42 && plan.hwsp_aperture == 0x2001000);
    assert(plan.uncached_mocs_index == 3 && plan.setting_count == 7);
    assert(plan.missing_dependencies == 0x1F && !plan.execution_permitted);
    assert(memcmp(&plan.mocs, &mocs, sizeof(mocs)) == 0);
    assert(i915_gpu_engine_verify_csb(&plan.csb) == 0);
    assert(plan.csb.generation == 42 && plan.csb.csb_size == 12);
    assert(plan.csb.write_pointer == 11 && plan.csb.head == 11);
    assert(plan.csb.write_pointer_offset == 0xBC);
    assert(plan.csb.context_status_ptr_value == 0xFFFF0B0B);
    assert(plan.csb.missing_dependencies == 7 && !plan.csb.execution_permitted);
    assert(plan.context.context_aperture == 0x2003000);
    assert(plan.context.context_capacity == 65536 && plan.context.required_bytes == 12288);
    assert(plan.context.per_context_hwsp_aperture == 0x2003000);
    assert(plan.context.per_context_hwsp_aperture != plan.hwsp_aperture);
    assert(plan.context.register_state_aperture == 0x2004000);
    assert(plan.context.indirect_wa_aperture == 0x2005000);
    assert(plan.context.ring_aperture == 0x2014000 && plan.context.ring_bytes == 16384);
    assert(plan.context.slot_count == 22);
    assert(plan.context.stop_ring_value_dword == 0x61);
    assert(plan.context.stop_ring_value == 0x1000000);
    assert(plan.context.bb_offset_value_dword == 0x71);
    assert(plan.context.missing_dependencies == 0xF && !plan.context.execution_permitted);
    for (i = 0; i < 22; i++) {
        const struct i915_gpu_engine_context_slot *slot = &plan.context.slots[i];
        assert(slot->register_offset == context_registers[i]);
        assert(slot->value_dword == context_dwords[i]);
        assert(slot->value == context_values[i]);
        assert(slot->value_known == !(i == 8 || i == 9 || i == 13 || i >= 14));
        assert((slot->value_dword + 1) * 4 <= 4096);
    }
    for (i = 0; i < 7; i++) {
        assert(plan.settings[i].offset == offsets[i]);
        assert(plan.settings[i].mask == masks[i]);
        assert(plan.settings[i].value == values[i]);
        assert(plan.settings[i].kind == kinds[i]);
    }
    before = plan;
    assert(i915_gpu_engine_plan_init(0, 0x46D2, 42, &memory, &plan) == -3);
    assert(i915_gpu_engine_plan_init(0x8086, 0, 42, &memory, &plan) == -3);
    assert(i915_gpu_engine_plan_init(0x8086, 0x46D2, 0, &memory, &plan) == -1);
    assert(i915_gpu_engine_plan_init(0x8086, 0x46D2, 42, NULL, &plan) == -1);
    assert(i915_gpu_engine_plan_init(0x8086, 0x46D2, 42, &memory, NULL) == -1);
    for (i = 0; i < 6; i++) {
        memory.blocks[i].offset += 4096;
        assert(i915_gpu_engine_plan_init(0x8086, 0x46D2, 42, &memory, &plan) == -1);
        assert(memcmp(&plan, &before, sizeof(plan)) == 0);
        memory.blocks[i].offset -= 4096;
    }
    memory.aperture_offset = 0xFFFFFFF0;
    assert(i915_gpu_engine_plan_init(0x8086, 0x46D2, 42, &memory, &plan) == -1);
    memory.aperture_offset = 0x2000000;
    lock_error = -100;
    assert(i915_gpu_engine_plan_init(0x8086, 0x46D2, 42, &memory, &plan) == -100);
    assert(memcmp(&plan, &before, sizeof(plan)) == 0 && !depth);
    lock_error = 0;
    /* Canonical memory planning still permits small capacities, but the LRC
     * dependency plan refuses missing HWSP/state/indirect-workaround pages. */
    for (i = 4096; i <= 8192; i += 4096) {
        assert(i915_gpu_engine_plan_memory(0x6E000000, 0x2000000, 0x100000, i, &memory) == 0);
        assert(i915_gpu_engine_plan_init(0x8086, 0x46D2, 42, &memory, &plan) == -1);
        assert(memcmp(&plan, &before, sizeof(plan)) == 0);
    }
    assert(i915_gpu_engine_plan_memory(0x6E000000, 0x2000000, 0x100000, 12288, &memory) == 0);
    assert(i915_gpu_engine_plan_init(0x8086, 0x46D2, 43, &memory, &plan) == 0);
    assert(plan.generation == 43 && plan.context.context_capacity == 12288);
    assert(plan.context.ring_aperture == 0x2007000);
    assert(plan.context.slots[3].value == 0x2007000);
    assert(plan.context.indirect_wa_aperture + 4096 ==
           plan.context.context_aperture + plan.context.context_capacity);
    assert(plan.context.missing_dependencies == 0xF);
    assert(plan.missing_dependencies == 0x1F && !plan.execution_permitted);
    assert(plan.csb.generation == 43 && i915_gpu_engine_verify_csb(&plan.csb) == 0);
    /* End-to-end canonical memory -> sparse image -> RAM context root. */
    assert(i915_gpu_engine_plan_memory(0x6E000000, 0x2000000, 0x100000, 65536, &memory) == 0);
    request.generation = 44;
    request.virtual_base = 0x2000000;
    request.mapping_count = 33;
    request.pat_index = 3;
    for (i = 0; i < I915_GPU_ENGINE_PPGTT_TABLES; i++)
        request.table_physical[i] = 0x100005000ULL + i * 4096;
    request.mappings[0].virtual_address = 0x2019000;
    request.mappings[0].physical_address = 0x6E019000;
    for (i = 0; i < 16; i++) {
        request.mappings[i + 1].virtual_address = 0x201B000ULL + i * 4096;
        request.mappings[i + 1].physical_address = 0x6E01B000ULL + i * 4096;
        request.mappings[i + 17].virtual_address = 0x202C000ULL + i * 4096;
        request.mappings[i + 17].physical_address = 0x6E02C000ULL + i * 4096;
    }
    /* Input order is not significant. */
    swapped = request.mappings[0];
    request.mappings[0] = request.mappings[32];
    request.mappings[32] = swapped;
    good_request = request;
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2, &request, &image) == 0);
    assert(i915_gpu_engine_plan_init_ppgtt(0x8086, 0x46D2, 44,
           &memory, &request, &image, &plan) == 0);
    assert(plan.generation == 44);
    for (i = 14; i < 22; i++) {
        assert(plan.context.slots[i].value_known == 1);
        assert(plan.context.slots[i].value ==
               (i == 20 ? 1U : (i == 21 ? 0x5000U : 0U)));
    }
    assert(plan.context.slots[20].register_offset == 0x22274);
    assert(plan.context.slots[21].register_offset == 0x22270);
    assert(plan.context.slots[20].value_dword == 49);
    assert(plan.context.slots[21].value_dword == 51);
    assert(plan.context.slots[8].value_known == 0 && plan.context.slots[9].value_known == 0);
    assert(plan.missing_dependencies == 0x1F && !plan.execution_permitted);
    assert(plan.context.missing_dependencies == 15 && !plan.context.execution_permitted);
    assert(image.missing_dependencies == 15 && !image.execution_permitted);
    before = plan;
    assert(i915_gpu_engine_plan_init_ppgtt(0x8086, 0x46D2, 45,
           &memory, &request, &image, &plan) == -2);
    assert(memcmp(&plan, &before, sizeof(plan)) == 0);
    image.tables[3][1] = 3;
    assert(i915_gpu_engine_plan_init_ppgtt(0x8086, 0x46D2, 44,
           &memory, &request, &image, &plan) == -2);
    image.tables[3][1] = 0;
    assert(memcmp(&plan, &before, sizeof(plan)) == 0);
    for (i = 0; i < 33; i++) {
        request.mappings[i].physical_address += 0x10000000;
        assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2, &request, &image) == 0);
        assert(i915_gpu_engine_plan_init_ppgtt(0x8086, 0x46D2, 44,
               &memory, &request, &image, &plan) == -1);
        assert(memcmp(&plan, &before, sizeof(plan)) == 0);
        request = good_request;
    }
    request.mappings[0].virtual_address = 0x2003000; /* context is not data */
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2, &request, &image) == 0);
    assert(i915_gpu_engine_plan_init_ppgtt(0x8086, 0x46D2, 44,
           &memory, &request, &image, &plan) == -1);
    assert(memcmp(&plan, &before, sizeof(plan)) == 0);
    request = good_request;
    request.mapping_count--;
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2, &request, &image) == 0);
    assert(i915_gpu_engine_plan_init_ppgtt(0x8086, 0x46D2, 44,
           &memory, &request, &image, &plan) == -1);
    assert(memcmp(&plan, &before, sizeof(plan)) == 0);
    request = good_request;
    for (i = 0; i < 4; i++) {
        const uint64_t excluded[] = {
            0x6E000000, 0x6E003000, 0x6E004000, 0x6E005000,
            0x6E006000, 0x6C821000, 0x6D010000
        };
        request.table_physical[i] = excluded[i];
        assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2, &request, &image) == 0);
        assert(i915_gpu_engine_plan_init_ppgtt(0x8086, 0x46D2, 44,
               &memory, &request, &image, &plan) == -1);
        assert(memcmp(&plan, &before, sizeof(plan)) == 0 && !depth);
        request = good_request;
    }
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2, &request, &image) == 0);
    fail_lock_call = lock_calls + 2;
    assert(i915_gpu_engine_plan_init_ppgtt(0x8086, 0x46D2, 44,
           &memory, &request, &image, &plan) == -101);
    assert(memcmp(&plan, &before, sizeof(plan)) == 0 && !depth);
    fail_lock_call = 0;
    assert(i915_gpu_engine_plan_init_ppgtt(0x8086, 0x46D2, 44,
           NULL, &request, &image, &plan) == -1);
    assert(i915_gpu_engine_plan_init_ppgtt(0x8086, 0x46D2, 44,
           &memory, NULL, &image, &plan) == -1);
    assert(i915_gpu_engine_plan_init_ppgtt(0x8086, 0x46D2, 44,
           &memory, &request, NULL, &plan) == -1);
    assert(i915_gpu_engine_plan_init_ppgtt(0x8086, 0x46D2, 44,
           &memory, &request, &image, NULL) == -1);
    assert(memcmp(&plan, &before, sizeof(plan)) == 0);
    /* Binding is an opt-in overload, not a change to the original planner. */
    assert(i915_gpu_engine_plan_init(0x8086, 0x46D2, 44, &memory, &plan) == 0);
    assert(!plan.context.slots[20].value_known && !plan.context.slots[21].value_known);
    /* BCS0 class 3/instance 0, 64-bit context addressing, valid+privileged
     * and force-restore flags. A candidate only; never submitted. */
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2, &request, &image) == 0);
    assert(i915_gpu_engine_build_lrc_state(0x8086, 0x46D2, 44,
           &memory, &request, &image, &lrc) == 0);
    assert(i915_gpu_engine_build_context_descriptor(0x8086, 0x46D2, 44, 7,
           &memory, &request, &image, &lrc, &descriptor) == 0);
    assert(descriptor.generation == 44 && descriptor.software_context_id == 7);
    assert(descriptor.context_aperture == 0x2003000);
    assert(descriptor.engine_class == 3 && descriptor.engine_instance == 0);
    assert(descriptor.descriptor == ((3ULL << 61) | (7ULL << 37) | 0x0200311DU));
    assert(descriptor.missing_dependencies == 9 && !descriptor.execution_permitted);
    assert(i915_gpu_engine_verify_context_descriptor(0x8086, 0x46D2, 44, 7,
           &memory, &request, &image, &lrc, &descriptor) == 0);
    descriptor_before = descriptor;
    descriptor.descriptor ^= 1;
    assert(i915_gpu_engine_verify_context_descriptor(0x8086, 0x46D2, 44, 7,
           &memory, &request, &image, &lrc, &descriptor) == -2);
    descriptor = descriptor_before; descriptor.generation++;
    assert(i915_gpu_engine_verify_context_descriptor(0x8086, 0x46D2, 44, 7,
           &memory, &request, &image, &lrc, &descriptor) == -2);
    descriptor = descriptor_before; descriptor.context_aperture += 4096;
    assert(i915_gpu_engine_verify_context_descriptor(0x8086, 0x46D2, 44, 7,
           &memory, &request, &image, &lrc, &descriptor) == -2);
    descriptor = descriptor_before; descriptor.engine_class++;
    assert(i915_gpu_engine_verify_context_descriptor(0x8086, 0x46D2, 44, 7,
           &memory, &request, &image, &lrc, &descriptor) == -2);
    descriptor = descriptor_before; descriptor.missing_dependencies = 0;
    assert(i915_gpu_engine_verify_context_descriptor(0x8086, 0x46D2, 44, 7,
           &memory, &request, &image, &lrc, &descriptor) == -2);
    descriptor = descriptor_before; descriptor.execution_permitted = 1;
    assert(i915_gpu_engine_verify_context_descriptor(0x8086, 0x46D2, 44, 7,
           &memory, &request, &image, &lrc, &descriptor) == -2);
    descriptor = descriptor_before;
    assert(i915_gpu_engine_build_context_descriptor(0x8086, 0x46D2, 44, 0,
           &memory, &request, &image, &lrc, &descriptor) == -1);
    assert(i915_gpu_engine_build_context_descriptor(0x8086, 0x46D2, 44, 2047,
           &memory, &request, &image, &lrc, &descriptor) == -1);
    assert(i915_gpu_engine_build_context_descriptor(0x8086, 0x46D2, 43, 7,
           &memory, &request, &image, &lrc, &descriptor) == -2);
    assert(i915_gpu_engine_build_context_descriptor(0x8086, 0x46D2, 44, 7,
           &memory, &request, &image, &lrc, NULL) == -1);
    assert(i915_gpu_engine_build_context_descriptor(0, 0x46D2, 44, 7,
           &memory, &request, &image, &lrc, &descriptor) == -3);
    assert(memcmp(&descriptor, &descriptor_before, sizeof(descriptor)) == 0);
    fail_lock_call = lock_calls + 2;
    assert(i915_gpu_engine_build_context_descriptor(0x8086, 0x46D2, 44, 7,
           &memory, &request, &image, &lrc, &descriptor) == -101);
    assert(memcmp(&descriptor, &descriptor_before, sizeof(descriptor)) == 0 && !depth);
    fail_lock_call = 0;
    assert(i915_gpu_engine_build_context_descriptor(0x8086, 0x46D2, 44, 7,
           &memory, &request, &image,
           (const struct i915_gpu_engine_lrc_state_image *)&descriptor,
           &descriptor) == -1);
    assert(memcmp(&descriptor, &descriptor_before, sizeof(descriptor)) == 0);

    /* Pool-backed builder allocates a unique RAM ID and commits both outputs
     * only after descriptor build and verification succeed. */
    assert(i915_gpu_engine_init_context_id_pool(44, &id_pool) == 0);
    memset(&allocated_descriptor, 0xA5, sizeof(allocated_descriptor));
    assert(i915_gpu_engine_build_allocated_context_descriptor(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &id_pool,
           &allocated_descriptor) == 0);
    assert(allocated_descriptor.software_context_id == 1);
    assert(id_pool.allocated_count == 1 && id_pool.allocated_mask == 1);
    assert(allocated_descriptor.missing_dependencies == 9 &&
           !allocated_descriptor.execution_permitted);
    assert(i915_gpu_engine_verify_allocated_context_descriptor(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &id_pool,
           &allocated_descriptor) == 0);
    allocated_descriptor_before = allocated_descriptor;
    id_pool_before = id_pool;
    id_pool.descriptor_values[0] ^= 1;
    assert(i915_gpu_engine_verify_allocated_context_descriptor(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &id_pool,
           &allocated_descriptor) == -2);
    id_pool = id_pool_before;
    id_pool.descriptor_mask = 0;
    id_pool.descriptor_apertures[0] = 0;
    id_pool.descriptor_values[0] = 0;
    assert(i915_gpu_engine_verify_allocated_context_descriptor(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &id_pool,
           &allocated_descriptor) == -2);
    id_pool = id_pool_before;
    allocated_descriptor.software_context_id = 2;
    assert(i915_gpu_engine_verify_allocated_context_descriptor(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &id_pool,
           &allocated_descriptor) == -2);
    allocated_descriptor = allocated_descriptor_before;
    id_pool_before = id_pool;
    assert(i915_gpu_engine_build_allocated_context_descriptor(0, 0x46D2, 44,
           &memory, &request, &image, &lrc, &id_pool,
           &allocated_descriptor) == -3);
    assert(memcmp(&id_pool, &id_pool_before, sizeof(id_pool)) == 0);
    assert(memcmp(&allocated_descriptor, &allocated_descriptor_before,
                  sizeof(allocated_descriptor)) == 0);
    id_pool.allocated_mask = I915_GPU_ENGINE_CONTEXT_ID_POOL_MASK;
    id_pool.allocated_count = I915_GPU_ENGINE_CONTEXT_ID_MAX;
    id_pool_before = id_pool;
    assert(i915_gpu_engine_build_allocated_context_descriptor(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &id_pool,
           &allocated_descriptor) == -2);
    assert(memcmp(&id_pool, &id_pool_before, sizeof(id_pool)) == 0);
    assert(memcmp(&allocated_descriptor, &allocated_descriptor_before,
                  sizeof(allocated_descriptor)) == 0);
    assert(i915_gpu_engine_build_allocated_context_descriptor(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &id_pool,
           (struct i915_gpu_engine_context_descriptor *)&id_pool) == -1);
    assert(memcmp(&id_pool, &id_pool_before, sizeof(id_pool)) == 0);

    /* Descriptor-aware release validates the registered object and requires
     * the context ID to be absent from the active/pending port snapshot. */
    assert(i915_gpu_engine_init_context_id_pool(44, &id_pool) == 0);
    assert(i915_gpu_engine_build_allocated_context_descriptor(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &id_pool,
           &allocated_descriptor) == 0);
    release_ports.generation = 44;
    release_ports.active_count = 1;
    release_ports.active_context_ids[0] =
        allocated_descriptor.software_context_id;
    id_pool_before = id_pool;
    assert(i915_gpu_engine_release_allocated_context_descriptor_if_unqueued(
           0x8086, 0x46D2, 44, &memory, &request, &image, &lrc, &id_pool,
           &release_ports, &allocated_descriptor) == -2);
    assert(memcmp(&id_pool, &id_pool_before, sizeof(id_pool)) == 0);
    release_ports.active_count = 0;
    release_ports.active_context_ids[0] = 0;
    allocated_descriptor_before = allocated_descriptor;
    allocated_descriptor.descriptor ^= 1;
    assert(i915_gpu_engine_release_allocated_context_descriptor_if_unqueued(
           0x8086, 0x46D2, 44, &memory, &request, &image, &lrc, &id_pool,
           &release_ports, &allocated_descriptor) == -2);
    assert(memcmp(&id_pool, &id_pool_before, sizeof(id_pool)) == 0);
    allocated_descriptor = allocated_descriptor_before;
    assert(i915_gpu_engine_release_allocated_context_descriptor_if_unqueued(
           0x8086, 0x46D2, 44, &memory, &request, &image, &lrc, &id_pool,
           &release_ports, &allocated_descriptor) == 0);
    assert(id_pool.allocated_count == 0 && id_pool.descriptor_mask == 0);
    assert(id_pool.descriptor_apertures[0] == 0 &&
           id_pool.descriptor_values[0] == 0);
    id_pool_before = id_pool;
    assert(i915_gpu_engine_release_allocated_context_descriptor_if_unqueued(
           0x8086, 0x46D2, 44, &memory, &request, &image, &lrc, &id_pool,
           &release_ports, &allocated_descriptor) == -2);
    assert(memcmp(&id_pool, &id_pool_before, sizeof(id_pool)) == 0);

    /* End-to-end RAM plan: allocate an ID, build/register a descriptor and
     * append it to pending, with all outputs committed together. */
    assert(i915_gpu_engine_init_context_id_pool(44, &id_pool) == 0);
    assert(i915_gpu_engine_init_csb_port_state(44, &pending_ports) == 0);
    memset(&allocated_descriptor, 0xA5, sizeof(allocated_descriptor));
    assert(i915_gpu_engine_plan_pending_context_descriptor(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &id_pool, &pending_ports,
           &allocated_descriptor) == 0);
    assert(allocated_descriptor.software_context_id == 1);
    assert(pending_ports.pending_count == 1 &&
           pending_ports.pending_context_ids[0] == 1);
    assert(i915_gpu_engine_verify_allocated_context_descriptor(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &id_pool,
           &allocated_descriptor) == 0);
    assert(i915_gpu_engine_verify_csb_port_state(44, &id_pool,
           &pending_ports) == 0);
    assert(i915_gpu_engine_plan_pending_context_descriptor(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &id_pool, &pending_ports,
           &allocated_descriptor) == 0);
    assert(allocated_descriptor.software_context_id == 2);
    assert(pending_ports.pending_count == 2 &&
           pending_ports.pending_context_ids[1] == 2);
    id_pool_before = id_pool;
    pending_ports_before = pending_ports;
    allocated_descriptor_before = allocated_descriptor;
    assert(i915_gpu_engine_plan_pending_context_descriptor(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &id_pool, &pending_ports,
           &allocated_descriptor) == -2);
    assert(memcmp(&id_pool, &id_pool_before, sizeof(id_pool)) == 0);
    assert(memcmp(&pending_ports, &pending_ports_before,
                  sizeof(pending_ports)) == 0);
    assert(memcmp(&allocated_descriptor, &allocated_descriptor_before,
                  sizeof(allocated_descriptor)) == 0);
    assert(i915_gpu_engine_plan_pending_context_descriptor(0, 0x46D2, 44,
           &memory, &request, &image, &lrc, &id_pool, &pending_ports,
           &allocated_descriptor) == -3);
    assert(memcmp(&id_pool, &id_pool_before, sizeof(id_pool)) == 0);
    assert(memcmp(&pending_ports, &pending_ports_before,
                  sizeof(pending_ports)) == 0);
    assert(memcmp(&allocated_descriptor, &allocated_descriptor_before,
                  sizeof(allocated_descriptor)) == 0);
    assert(i915_gpu_engine_plan_pending_context_descriptor(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &id_pool, &pending_ports,
           (struct i915_gpu_engine_context_descriptor *)&pending_ports) == -1);
    assert(memcmp(&id_pool, &id_pool_before, sizeof(id_pool)) == 0);
    assert(memcmp(&pending_ports, &pending_ports_before,
                  sizeof(pending_ports)) == 0);
    assert(i915_gpu_engine_init_context_id_pool(44, &id_pool) == 0);
    assert(i915_gpu_engine_init_csb_port_state(44, &pending_ports) == 0);
    memset(batch_descriptors, 0xA5, sizeof(batch_descriptors));
    memset(active_descriptors, 0xA5, sizeof(active_descriptors));
    memset(pending_descriptors, 0xA5, sizeof(pending_descriptors));
    memset(&completed, 0xA5, sizeof(completed));
    assert(i915_gpu_engine_init_descriptor_lifecycle(44, &id_pool,
           &pending_ports, active_descriptors, pending_descriptors,
           &completed) == 0);
    assert(id_pool.generation == 44 && id_pool.allocated_count == 0 &&
           id_pool.allocated_mask == 0 && id_pool.descriptor_mask == 0);
    assert(pending_ports.generation == 44 &&
           pending_ports.active_count == 0 &&
           pending_ports.pending_count == 0);
    assert(completed.generation == 44 && completed.count == 0);
    memset(&id_pool_before, 0x5A, sizeof(id_pool_before));
    pending_ports_before = pending_ports;
    memcpy(active_descriptors_before, active_descriptors,
           sizeof(active_descriptors));
    memcpy(pending_descriptors_before, pending_descriptors,
           sizeof(pending_descriptors));
    completed_before = completed;
    assert(i915_gpu_engine_init_descriptor_lifecycle(0, &id_pool,
           &pending_ports, active_descriptors, pending_descriptors,
           &completed) == -1);
    assert(i915_gpu_engine_init_descriptor_lifecycle(44, &id_pool,
           (struct i915_gpu_engine_csb_port_state *)&id_pool,
           active_descriptors, pending_descriptors, &completed) == -1);
    assert(memcmp(&pending_ports, &pending_ports_before,
                  sizeof(pending_ports)) == 0);
    assert(memcmp(active_descriptors, active_descriptors_before,
                  sizeof(active_descriptors)) == 0);
    assert(memcmp(pending_descriptors, pending_descriptors_before,
                  sizeof(pending_descriptors)) == 0);
    assert(memcmp(&completed, &completed_before, sizeof(completed)) == 0);
    assert(i915_gpu_engine_verify_descriptor_lifecycle(0x8086, 0x46D2, 44,
           &memory, &request, &image, &lrc, &id_pool, &pending_ports,
           active_descriptors, pending_descriptors, &completed) == 0);
    assert(i915_gpu_engine_plan_pending_context_descriptors(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &id_pool, &pending_ports,
           batch_descriptors, 2) == 0);
    assert(batch_descriptors[0].software_context_id == 1 &&
           batch_descriptors[1].software_context_id == 2);
    assert(pending_ports.pending_count == 2 &&
           pending_ports.pending_context_ids[0] == 1 &&
           pending_ports.pending_context_ids[1] == 2);
    assert(i915_gpu_engine_verify_csb_port_state(44, &id_pool,
           &pending_ports) == 0);
    memset(active_descriptors, 0, sizeof(active_descriptors));
    memcpy(pending_descriptors, batch_descriptors, sizeof(pending_descriptors));
    memset(&completed, 0xA5, sizeof(completed));
    assert(i915_gpu_engine_init_completed_contexts(44, &completed) == 0);
    assert(i915_gpu_engine_verify_completed_contexts(44, &id_pool,
           &pending_ports, &completed) == 0);
    assert(i915_gpu_engine_verify_descriptor_lifecycle(0x8086, 0x46D2, 44,
           &memory, &request, &image, &lrc, &id_pool, &pending_ports,
           active_descriptors, pending_descriptors, &completed) == 0);
    active_descriptors_before[1].generation = 44;
    assert(i915_gpu_engine_verify_descriptor_lifecycle(0x8086, 0x46D2, 44,
           &memory, &request, &image, &lrc, &id_pool, &pending_ports,
           active_descriptors_before, pending_descriptors, &completed) == -2);
    memset(active_descriptors_before, 0, sizeof(active_descriptors_before));
    memset(&csb_batch, 0, sizeof(csb_batch));
    csb_batch.generation = 44;
    csb_batch.head = 11;
    csb_batch.write_pointer = 1;
    {
        uint32_t slot;
        for (slot = 0; slot < I915_GPU_ENGINE_CSB_ENTRIES; slot++)
            csb_batch.entries[slot] = UINT64_MAX;
        csb_batch.entries[0] = ((uint64_t)((0x7FFU << 15)) << 32) |
            ((1U << 15) | (3U << 3));
        csb_batch.entries[1] = ((uint64_t)((1U << 15)) << 32) |
            ((0x7FFU << 15) | (3U << 3));
    }
    memset(&csb_plan, 0xA5, sizeof(csb_plan));
    assert(i915_gpu_engine_csb_process_descriptor_port_batch(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &csb_batch, &id_pool,
           &pending_ports, active_descriptors, pending_descriptors, &completed,
           &csb_plan) == 0);
    assert(csb_plan.event_count == 2 &&
           csb_plan.transitions[0].promoted_context_id == 1 &&
           csb_plan.transitions[1].completed_context_id == 1);
    assert(pending_ports.active_count == 1 &&
           pending_ports.active_context_ids[0] == 2 &&
           pending_ports.pending_count == 0);
    assert(active_descriptors[0].software_context_id == 2 &&
           active_descriptors[1].software_context_id == 0 &&
           pending_descriptors[0].software_context_id == 0);
    assert(completed.count == 1 &&
           completed.descriptors[0].software_context_id == 1 &&
           completed.descriptors[0].descriptor ==
               batch_descriptors[0].descriptor);
    assert(i915_gpu_engine_verify_descriptor_lifecycle(0x8086, 0x46D2, 44,
           &memory, &request, &image, &lrc, &id_pool, &pending_ports,
           active_descriptors, pending_descriptors, &completed) == 0);
    assert(i915_gpu_engine_verify_completed_contexts(44, &id_pool,
           &pending_ports, &completed) == 0);
    completed_before = completed;
    completed.descriptors[0].descriptor ^= 1;
    assert(i915_gpu_engine_verify_completed_contexts(44, &id_pool,
           &pending_ports, &completed) == -2);
    completed = completed_before;
    assert(i915_gpu_engine_verify_completed_contexts(45, &id_pool,
           &pending_ports, &completed) == -2);
    completed.count = 2;
    completed.descriptors[1] = completed.descriptors[0];
    assert(i915_gpu_engine_verify_completed_contexts(44, &id_pool,
           &pending_ports, &completed) == -2);
    completed = completed_before;
    completed.descriptors[1] = active_descriptors[0];
    completed.count = 2;
    assert(i915_gpu_engine_verify_completed_contexts(44, &id_pool,
           &pending_ports, &completed) == -2);
    completed = completed_before;
    completed.descriptors[1].generation = 44;
    assert(i915_gpu_engine_verify_completed_contexts(44, &id_pool,
           &pending_ports, &completed) == -2);
    completed = completed_before;
    assert(i915_gpu_engine_verify_completed_contexts(44, &id_pool,
           (const struct i915_gpu_engine_csb_port_state *)&completed,
           &completed) == -1);
    id_pool_before = id_pool;
    completed_before = completed;
    assert(i915_gpu_engine_release_completed_contexts_if_quiescent(44,
           &id_pool, &pending_ports, &completed) == 0);
    assert(id_pool.allocated_count == 1 &&
           id_pool.allocated_mask == (1U << 1) &&
           id_pool.descriptor_mask == (1U << 1));
    assert(completed.generation == 44 && completed.count == 0);
    assert(i915_gpu_engine_verify_completed_contexts(44, &id_pool,
           &pending_ports, &completed) == 0);
    id_pool = id_pool_before;
    completed = completed_before;
    completed.descriptors[0].descriptor ^= 1;
    completed_corrupt = completed;
    assert(i915_gpu_engine_release_completed_contexts_if_quiescent(44,
           &id_pool, &pending_ports, &completed) == -2);
    assert(memcmp(&id_pool, &id_pool_before, sizeof(id_pool)) == 0);
    assert(memcmp(&completed, &completed_corrupt, sizeof(completed)) == 0);
    completed = completed_before;
    assert(i915_gpu_engine_release_completed_contexts_if_quiescent(44,
           &id_pool, (const struct i915_gpu_engine_csb_port_state *)&id_pool,
           &completed) == -1);
    assert(memcmp(&id_pool, &id_pool_before, sizeof(id_pool)) == 0);
    assert(memcmp(&completed, &completed_before, sizeof(completed)) == 0);

    /* Selective release removes only the chosen ledger item and compacts the
     * remainder; invalid or duplicate selections preserve both outputs. */
    release_pool_saved = id_pool;
    release_ledger_saved = completed;
    release_ports_saved = pending_ports;
    assert(i915_gpu_engine_init_csb_port_state(44, &pending_ports) == 0);
    completed.count = 2;
    completed.descriptors[1] = batch_descriptors[1];
    assert(i915_gpu_engine_verify_completed_contexts(44, &id_pool,
           &pending_ports, &completed) == 0);
    selected_release_ids[0] = 1;
    assert(i915_gpu_engine_release_selected_completed_contexts_if_quiescent(
           44, &id_pool, &pending_ports, &completed, selected_release_ids,
           1) == 0);
    assert(id_pool.allocated_count == 1 &&
           id_pool.allocated_mask == (1U << 1) &&
           completed.count == 1 &&
           completed.descriptors[0].software_context_id == 2);
    id_pool_before = id_pool;
    completed_before = completed;
    selected_release_ids[0] = 3;
    assert(i915_gpu_engine_release_selected_completed_contexts_if_quiescent(
           44, &id_pool, &pending_ports, &completed, selected_release_ids,
           1) == -2);
    assert(memcmp(&id_pool, &id_pool_before, sizeof(id_pool)) == 0);
    assert(memcmp(&completed, &completed_before, sizeof(completed)) == 0);
    selected_release_ids[0] = 2;
    selected_release_ids[1] = 2;
    assert(i915_gpu_engine_release_selected_completed_contexts_if_quiescent(
           44, &id_pool, &pending_ports, &completed, selected_release_ids,
           2) == -1);
    assert(memcmp(&id_pool, &id_pool_before, sizeof(id_pool)) == 0);
    assert(memcmp(&completed, &completed_before, sizeof(completed)) == 0);
    selected_release_ids[1] = 1;
    assert(i915_gpu_engine_release_selected_completed_contexts_if_quiescent(
           44, &id_pool, &pending_ports, &completed, selected_release_ids,
           1) == 0);
    assert(id_pool.allocated_count == 0 && id_pool.descriptor_mask == 0 &&
           completed.count == 0);
    id_pool = release_pool_saved;
    completed = release_ledger_saved;
    pending_ports = release_ports_saved;

    assert(i915_gpu_engine_verify_allocated_context_descriptor(0x8086,
           0x46D2, 44, &memory, &request, &image, &lrc, &id_pool,
           &active_descriptors[0]) == 0);
    assert(i915_gpu_engine_verify_pending_context_descriptors(0x8086,
           0x46D2, 44, &memory, &request, &image, &lrc, &id_pool,
           &pending_ports, pending_descriptors, 0) == 0);
    assert(i915_gpu_engine_verify_descriptor_lifecycle(0x8086, 0x46D2, 44,
           &memory, &request, &image, &lrc, &id_pool, &pending_ports,
           active_descriptors, pending_descriptors, &completed) == 0);
    pending_descriptors_before[1].generation = 44;
    assert(i915_gpu_engine_verify_descriptor_lifecycle(0x8086, 0x46D2, 44,
           &memory, &request, &image, &lrc, &id_pool, &pending_ports,
           active_descriptors, pending_descriptors_before, &completed) == -2);
    assert(i915_gpu_engine_verify_descriptor_lifecycle(0x8086, 0x46D2, 44,
           &memory, &request, &image, &lrc, &id_pool,
           (const struct i915_gpu_engine_csb_port_state *)&completed,
           active_descriptors, pending_descriptors, &completed) == -1);

    memset(&csb_batch, 0, sizeof(csb_batch));
    csb_batch.generation = 44;
    csb_batch.head = 3;
    csb_batch.write_pointer = 3;
    memcpy(active_descriptors_before, active_descriptors,
           sizeof(active_descriptors));
    memcpy(pending_descriptors_before, pending_descriptors,
           sizeof(pending_descriptors));
    pending_descriptors_before[1].generation = 44;
    completed_before = completed;
    csb_plan_before = csb_plan;
    assert(i915_gpu_engine_csb_process_descriptor_port_batch(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &csb_batch, &id_pool,
           &pending_ports, active_descriptors_before, pending_descriptors_before,
           &completed, &csb_plan) == -2);
    assert(memcmp(&completed, &completed_before, sizeof(completed)) == 0);
    assert(memcmp(&csb_plan, &csb_plan_before, sizeof(csb_plan)) == 0);

    /* A malformed event keeps both descriptor arrays, queue state, and plan
     * unchanged as one transaction. */
    assert(i915_gpu_engine_init_csb_port_state(44, &pending_ports) == 0);
    pending_ports.pending_count = 2;
    pending_ports.pending_context_ids[0] = 1;
    pending_ports.pending_context_ids[1] = 2;
    memcpy(pending_descriptors, batch_descriptors, sizeof(pending_descriptors));
    memset(active_descriptors, 0, sizeof(active_descriptors));
    pending_ports_before = pending_ports;
    memcpy(active_descriptors_before, active_descriptors,
           sizeof(active_descriptors));
    memcpy(pending_descriptors_before, pending_descriptors,
           sizeof(pending_descriptors));
    completed_before = completed;
    memset(&csb_plan, 0x5A, sizeof(csb_plan));
    csb_plan_before = csb_plan;
    csb_batch.entries[0] |= 1U << 1;
    assert(i915_gpu_engine_csb_process_descriptor_port_batch(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &csb_batch, &id_pool,
           &pending_ports, active_descriptors, pending_descriptors, &completed,
           &csb_plan) == -2);
    assert(memcmp(&pending_ports, &pending_ports_before,
                  sizeof(pending_ports)) == 0);
    assert(memcmp(active_descriptors, active_descriptors_before,
                  sizeof(active_descriptors)) == 0);
    assert(memcmp(pending_descriptors, pending_descriptors_before,
                  sizeof(pending_descriptors)) == 0);
    assert(memcmp(&completed, &completed_before, sizeof(completed)) == 0);
    assert(memcmp(&csb_plan, &csb_plan_before, sizeof(csb_plan)) == 0);
    csb_batch.entries[0] &= ~(1U << 1);
    assert(i915_gpu_engine_csb_process_descriptor_port_batch(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &csb_batch, &id_pool,
           &pending_ports, active_descriptors, active_descriptors, &completed,
           &csb_plan) == -1);
    assert(memcmp(&pending_ports, &pending_ports_before,
                  sizeof(pending_ports)) == 0);

    assert(i915_gpu_engine_verify_pending_context_descriptors(0x8086,
           0x46D2, 44, &memory, &request, &image, &lrc, &id_pool,
           &pending_ports, batch_descriptors, 2) == 0);
    batch_descriptors_before[0] = batch_descriptors[0];
    batch_descriptors_before[1] = batch_descriptors[1];
    batch_descriptors[0] = batch_descriptors_before[1];
    batch_descriptors[1] = batch_descriptors_before[0];
    assert(i915_gpu_engine_verify_pending_context_descriptors(0x8086,
           0x46D2, 44, &memory, &request, &image, &lrc, &id_pool,
           &pending_ports, batch_descriptors, 2) == -2);
    batch_descriptors[0] = batch_descriptors_before[0];
    batch_descriptors[1] = batch_descriptors_before[1];
    batch_descriptors[1].descriptor ^= 1;
    assert(i915_gpu_engine_verify_pending_context_descriptors(0x8086,
           0x46D2, 44, &memory, &request, &image, &lrc, &id_pool,
           &pending_ports, batch_descriptors, 2) == -2);
    batch_descriptors[1] = batch_descriptors_before[1];
    assert(i915_gpu_engine_verify_pending_context_descriptors(0x8086,
           0x46D2, 44, &memory, &request, &image, &lrc, &id_pool,
           &pending_ports, batch_descriptors, 1) == -2);
    assert(i915_gpu_engine_verify_pending_context_descriptors(0x8086,
           0x46D2, 45, &memory, &request, &image, &lrc, &id_pool,
           &pending_ports, batch_descriptors, 2) == -2);
    assert(i915_gpu_engine_verify_pending_context_descriptors(0x8086,
           0x46D2, 44, &memory, &request, &image, &lrc, &id_pool,
           &pending_ports,
           (const struct i915_gpu_engine_context_descriptor *)&pending_ports,
           1) == -1);
    assert(i915_gpu_engine_discard_pending_context_descriptors(0x8086,
           0x46D2, 44, &memory, &request, &image, &lrc, &id_pool,
           &pending_ports, &batch_descriptors[0], 1) == 0);
    assert(pending_ports.pending_count == 1 &&
           pending_ports.pending_context_ids[0] == 2 &&
           pending_ports.pending_context_ids[1] == 0);
    assert(i915_gpu_engine_verify_pending_context_descriptors(0x8086,
           0x46D2, 44, &memory, &request, &image, &lrc, &id_pool,
           &pending_ports, &batch_descriptors[1], 1) == 0);
    assert(id_pool.allocated_count == 1 &&
           id_pool.allocated_mask == (1U << 1) &&
           id_pool.descriptor_mask == (1U << 1));
    id_pool_before = id_pool;
    pending_ports_before = pending_ports;
    batch_descriptors_before[0] = batch_descriptors[1];
    batch_descriptors_before[0].descriptor ^= 1;
    assert(i915_gpu_engine_discard_pending_context_descriptors(0x8086,
           0x46D2, 44, &memory, &request, &image, &lrc, &id_pool,
           &pending_ports, batch_descriptors_before, 1) == -2);
    assert(memcmp(&id_pool, &id_pool_before, sizeof(id_pool)) == 0);
    assert(memcmp(&pending_ports, &pending_ports_before,
                  sizeof(pending_ports)) == 0);
    assert(i915_gpu_engine_discard_pending_context_descriptors(0x8086,
           0x46D2, 44, &memory, &request, &image, &lrc, &id_pool,
           &pending_ports, &batch_descriptors[1], 1) == 0);
    assert(pending_ports.pending_count == 0 &&
           pending_ports.pending_context_ids[0] == 0 &&
           id_pool.allocated_count == 0 && id_pool.descriptor_mask == 0);
    assert(i915_gpu_engine_verify_pending_context_descriptors(0x8086,
           0x46D2, 44, &memory, &request, &image, &lrc, &id_pool,
           &pending_ports, NULL, 0) == 0);

    /* A second build failure after the first local candidate succeeds must
     * preserve every caller-visible output. */
    assert(i915_gpu_engine_init_context_id_pool(44, &id_pool) == 0);
    assert(i915_gpu_engine_init_csb_port_state(44, &pending_ports) == 0);
    id_pool.allocated_mask = I915_GPU_ENGINE_CONTEXT_ID_POOL_MASK &
        ~(1U << (I915_GPU_ENGINE_CONTEXT_ID_MAX - 1U));
    id_pool.allocated_count = I915_GPU_ENGINE_CONTEXT_ID_MAX - 1U;
    id_pool_before = id_pool;
    pending_ports_before = pending_ports;
    memset(batch_descriptors, 0x5A, sizeof(batch_descriptors));
    memcpy(batch_descriptors_before, batch_descriptors,
           sizeof(batch_descriptors));
    assert(i915_gpu_engine_plan_pending_context_descriptors(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &id_pool, &pending_ports,
           batch_descriptors, 2) == -2);
    assert(memcmp(&id_pool, &id_pool_before, sizeof(id_pool)) == 0);
    assert(memcmp(&pending_ports, &pending_ports_before,
                  sizeof(pending_ports)) == 0);
    assert(memcmp(batch_descriptors, batch_descriptors_before,
                  sizeof(batch_descriptors)) == 0);
    assert(i915_gpu_engine_plan_pending_context_descriptors(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &id_pool, &pending_ports,
           batch_descriptors, 0) == -1);
    assert(memcmp(&id_pool, &id_pool_before, sizeof(id_pool)) == 0);
    assert(memcmp(&pending_ports, &pending_ports_before,
                  sizeof(pending_ports)) == 0);
    assert(memcmp(batch_descriptors, batch_descriptors_before,
                  sizeof(batch_descriptors)) == 0);
    assert(i915_gpu_engine_plan_pending_context_descriptors(0x8086, 0x46D2,
           44, &memory, &request, &image, &lrc, &id_pool, &pending_ports,
           (struct i915_gpu_engine_context_descriptor *)&pending_ports,
           1) == -1);
    assert(memcmp(&id_pool, &id_pool_before, sizeof(id_pool)) == 0);
    assert(memcmp(&pending_ports, &pending_ports_before,
                  sizeof(pending_ports)) == 0);
    assert(memcmp(batch_descriptors, batch_descriptors_before,
                  sizeof(batch_descriptors)) == 0);

    /* Reservations below 8 MiB retain the established 64 KiB buffers. */
    assert(i915_gpu_engine_plan_memory(0x6E000000, 0x2000000,
           0x100000, 65536, &memory) == 0);
    assert(memory.blocks[4].bytes == 65536 &&
           memory.blocks[5].bytes == 65536);

    /* Full 1024x768x32-bit copy uses two 3 MiB RAM blocks, an 8 MiB
     * reservation, and four PT pages for the full 8 MiB PPGTT window. */
    assert(i915_gpu_engine_plan_memory(0x6E000000, 0x2000000,
           0x800000, 65536, &memory) == 0);
    assert(memory.blocks[4].bytes == I915_GPU_ENGINE_FRAME_BYTES);
    assert(memory.blocks[5].bytes == I915_GPU_ENGINE_FRAME_BYTES);
    for (i = 0; i < I915_GPU_ENGINE_MEMORY_BLOCKS; i++) {
        assert((memory.blocks[i].offset & 4095U) == 0);
        assert((memory.blocks[i].bytes & 4095U) == 0);
        assert(memory.blocks[i].offset > 0);
        if (i > 0)
            assert(memory.blocks[i - 1].offset +
                   memory.blocks[i - 1].bytes + 4096U ==
                   memory.blocks[i].offset);
    }
    assert(memory.blocks[I915_GPU_ENGINE_MEMORY_BLOCKS - 1].offset +
           memory.blocks[I915_GPU_ENGINE_MEMORY_BLOCKS - 1].bytes +
           4096U <= memory.reserved_bytes);
    assert(memory.blocks[4].offset + memory.blocks[4].bytes <
           memory.blocks[5].offset);
    request.generation = 55;
    request.virtual_base = 0x2000000;
    request.mapping_count = 1U +
        (memory.blocks[4].bytes + memory.blocks[5].bytes) / 4096U;
    assert(request.mapping_count == 1537);
    request.pat_index = 3;
    for (i = 0; i < I915_GPU_ENGINE_PPGTT_TABLES; i++)
        request.table_physical[i] = 0x100005000ULL + i * 4096ULL;
    {
        uint32_t mapping = 0, block, page;
        for (block = 3; block < I915_GPU_ENGINE_MEMORY_BLOCKS; block++) {
            for (page = 0; page < memory.blocks[block].bytes / 4096U; page++) {
                uint64_t offset = (uint64_t)memory.blocks[block].offset +
                    (uint64_t)page * 4096U;
                request.mappings[mapping].virtual_address =
                    memory.aperture_offset + offset;
                request.mappings[mapping].physical_address =
                    memory.stolen_phys + offset;
                mapping++;
            }
        }
        assert(mapping == request.mapping_count);
    }
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2,
           &request, &image) == 0);
    assert(i915_gpu_engine_verify_ppgtt(0x8086, 0x46D2,
           &request, &image) == 0);
    assert(i915_gpu_engine_plan_init_ppgtt(0x8086, 0x46D2, 55,
           &memory, &request, &image, &plan) == 0);
    assert(plan.context.slots[20].value ==
           (uint32_t)(request.table_physical[0] >> 32));
    assert(plan.context.slots[21].value == (uint32_t)request.table_physical[0]);
    assert(i915_gpu_engine_build_lrc_state(0x8086, 0x46D2, 55,
           &memory, &request, &image, &lrc) == 0);
    assert(i915_gpu_engine_build_runtime_image(0x8086, 0x46D2, 55,
           &memory, &request, &image, &lrc, &runtime) == 0);
    assert(runtime.ring_bytes == I915_GPU_ENGINE_RING_BYTES);
    assert(runtime.missing_dependencies == 0xFU &&
           !runtime.execution_permitted);
    assert(i915_gpu_engine_build_blt_batch(0x8086, 0x46D2, 55,
           &memory, &request, &image, &blt_batch) == 0);
    assert(i915_gpu_engine_verify_blt_batch(0x8086, 0x46D2, 55,
           &memory, &request, &image, &blt_batch) == 0);
    assert(blt_batch.generation == 55 &&
           blt_batch.frame_bytes == I915_GPU_ENGINE_FRAME_BYTES &&
           blt_batch.dword_count == 11 &&
           blt_batch.missing_dependencies == 0x1FU &&
           !blt_batch.execution_permitted);
    assert(blt_batch.batch_virtual_address ==
           memory.aperture_offset + memory.blocks[3].offset);
    assert(blt_batch.source_virtual_address ==
           memory.aperture_offset + memory.blocks[4].offset);
    assert(blt_batch.destination_virtual_address ==
           memory.aperture_offset + memory.blocks[5].offset);
    assert(blt_batch.dwords[0] ==
           ((2U << 29) | (0x53U << 22) | (3U << 20) | 8U));
    assert(blt_batch.dwords[1] == ((3U << 24) | (0xCCU << 16) | 4096U));
    assert(blt_batch.dwords[2] == 0 &&
           blt_batch.dwords[3] == ((768U << 16) | 1024U));
    assert(blt_batch.dwords[4] ==
           (uint32_t)blt_batch.destination_virtual_address);
    assert(blt_batch.dwords[5] ==
           (uint32_t)(blt_batch.destination_virtual_address >> 32));
    assert(blt_batch.dwords[6] == 0 && blt_batch.dwords[7] == 4096U);
    assert(blt_batch.dwords[8] ==
           (uint32_t)blt_batch.source_virtual_address);
    assert(blt_batch.dwords[9] ==
           (uint32_t)(blt_batch.source_virtual_address >> 32));
    assert(blt_batch.dwords[10] == 0x05000000U);
    for (i = 11; i < I915_GPU_ENGINE_BLT_BATCH_DWORDS; i++)
        assert(blt_batch.dwords[i] == 0);
    assert(i915_gpu_engine_build_blt_batch_payload(0x8086, 0x46D2, 55,
           &memory, &request, &image, &blt_batch, &blt_batch_payload) == 0);
    assert(i915_gpu_engine_verify_blt_batch_payload(0x8086, 0x46D2, 55,
           &memory, &request, &image, &blt_batch, &blt_batch_payload) == 0);
    assert(blt_batch_payload.generation == 55 &&
           blt_batch_payload.batch_virtual_address ==
               blt_batch.batch_virtual_address &&
           blt_batch_payload.batch_bytes == 4096 &&
           blt_batch_payload.dword_count == 11 &&
           blt_batch_payload.missing_dependencies == 0x1FU &&
           !blt_batch_payload.execution_permitted);
    assert(memcmp(blt_batch_payload.dwords, blt_batch.dwords,
                  blt_batch.dword_count * sizeof(uint32_t)) == 0);
    for (i = blt_batch.dword_count;
         i < I915_GPU_ENGINE_BLT_BATCH_PAYLOAD_DWORDS; i++)
        assert(blt_batch_payload.dwords[i] == 0);
    blt_batch_payload_before = blt_batch_payload;
    blt_batch_payload.dwords[100] = 1;
    assert(i915_gpu_engine_verify_blt_batch_payload(0x8086, 0x46D2, 55,
           &memory, &request, &image, &blt_batch, &blt_batch_payload) == -2);
    blt_batch_payload = blt_batch_payload_before;
    assert(i915_gpu_engine_build_blt_ring(0x8086, 0x46D2, 55,
           &memory, &request, &image, &blt_batch, &blt_ring) == 0);
    assert(i915_gpu_engine_verify_blt_ring(0x8086, 0x46D2, 55,
           &memory, &request, &image, &blt_batch, &blt_ring) == 0);
    assert(blt_ring.generation == 55 &&
           blt_ring.ring_virtual_address ==
               memory.aperture_offset + memory.blocks[2].offset &&
           blt_ring.batch_virtual_address == blt_batch.batch_virtual_address);
    assert(blt_ring.ring_bytes == I915_GPU_ENGINE_RING_BYTES &&
           blt_ring.head == 0 && blt_ring.tail == 16 &&
           blt_ring.dword_count == I915_GPU_ENGINE_BLT_RING_DWORDS &&
           blt_ring.missing_dependencies == 0xFU &&
           !blt_ring.execution_permitted);
    assert(blt_ring.dwords[0] == ((0x31U << 23) | (1U << 8) | 1U));
    assert(blt_ring.dwords[1] == (uint32_t)blt_batch.batch_virtual_address);
    assert(blt_ring.dwords[2] ==
           (uint32_t)(blt_batch.batch_virtual_address >> 32));
    assert(blt_ring.dwords[3] == 0);
    assert(i915_gpu_engine_build_blt_ring_payload(0x8086, 0x46D2, 55,
           &memory, &request, &image, &lrc, &runtime, &blt_batch,
           &blt_ring, &blt_ring_payload) == 0);
    assert(i915_gpu_engine_verify_blt_ring_payload(0x8086, 0x46D2, 55,
           &memory, &request, &image, &lrc, &runtime, &blt_batch,
           &blt_ring, &blt_ring_payload) == 0);
    assert(blt_ring_payload.generation == 55 &&
           blt_ring_payload.ring_virtual_address == blt_ring.ring_virtual_address &&
           blt_ring_payload.batch_virtual_address == blt_batch.batch_virtual_address &&
           blt_ring_payload.ring_bytes == I915_GPU_ENGINE_RING_BYTES &&
           blt_ring_payload.head == 0 && blt_ring_payload.tail == 16 &&
           blt_ring_payload.dword_count == 4 &&
           blt_ring_payload.missing_dependencies == 0xFU &&
           !blt_ring_payload.execution_permitted);
    assert(memcmp(blt_ring_payload.dwords, blt_ring.dwords,
                  sizeof(blt_ring.dwords)) == 0);
    for (i = I915_GPU_ENGINE_BLT_RING_DWORDS;
         i < I915_GPU_ENGINE_BLT_RING_PAYLOAD_DWORDS; i++)
        assert(blt_ring_payload.dwords[i] == 0);
    blt_ring_payload_before = blt_ring_payload;
    blt_ring_payload.dwords[100] = 1;
    assert(i915_gpu_engine_verify_blt_ring_payload(0x8086, 0x46D2, 55,
           &memory, &request, &image, &lrc, &runtime, &blt_batch,
           &blt_ring, &blt_ring_payload) == -2);
    blt_ring_payload = blt_ring_payload_before;
    runtime.ring[0] = 1;
    assert(i915_gpu_engine_build_blt_ring_payload(0x8086, 0x46D2, 55,
           &memory, &request, &image, &lrc, &runtime, &blt_batch,
           &blt_ring, &blt_ring_payload) == -2);
    assert(memcmp(&blt_ring_payload, &blt_ring_payload_before,
                  sizeof(blt_ring_payload)) == 0);
    runtime.ring[0] = 0;
    assert(i915_gpu_engine_build_full_frame_plan(0x8086, 0x46D2, 55,
           &memory, &request, &image, &lrc, &runtime, &blt_batch,
           &blt_ring, &full_frame) == 0);
    assert(full_frame.generation == 55 &&
           full_frame.batch_virtual_address == blt_batch.batch_virtual_address &&
           full_frame.source_virtual_address == blt_batch.source_virtual_address &&
           full_frame.destination_virtual_address ==
               blt_batch.destination_virtual_address &&
           full_frame.ring_virtual_address == blt_ring.ring_virtual_address);
    assert(full_frame.width == 1024 && full_frame.height == 768 &&
           full_frame.bytes_per_pixel == 4 &&
           full_frame.frame_bytes == I915_GPU_ENGINE_FRAME_BYTES);
    assert(full_frame.mapping_count == 1537 &&
           full_frame.ppgtt_table_count == 7 &&
           full_frame.ring_head == 0 && full_frame.ring_tail == 16 &&
           full_frame.missing_dependencies ==
               I915_GPU_ENGINE_FRAME_PLAN_ALL_DEPENDENCIES &&
           !full_frame.execution_permitted);
    assert(i915_gpu_engine_verify_full_frame_plan(0x8086, 0x46D2, 55,
           &memory, &request, &image, &lrc, &runtime, &blt_batch,
           &blt_ring, &full_frame) == 0);
    full_frame_before = full_frame;
    full_frame.frame_bytes--;
    assert(i915_gpu_engine_verify_full_frame_plan(0x8086, 0x46D2, 55,
           &memory, &request, &image, &lrc, &runtime, &blt_batch,
           &blt_ring, &full_frame) == -2);
    full_frame = full_frame_before;
    assert(i915_gpu_engine_build_full_frame_plan(0x8086, 0x46D2, 54,
           &memory, &request, &image, &lrc, &runtime, &blt_batch,
           &blt_ring, &full_frame) == -2);
    assert(memcmp(&full_frame, &full_frame_before, sizeof(full_frame)) == 0);
    runtime.ring[0] = 1;
    assert(i915_gpu_engine_build_full_frame_plan(0x8086, 0x46D2, 55,
           &memory, &request, &image, &lrc, &runtime, &blt_batch,
           &blt_ring, &full_frame) == -2);
    assert(memcmp(&full_frame, &full_frame_before, sizeof(full_frame)) == 0);
    runtime.ring[0] = 0;
    assert(i915_gpu_engine_fill_frame_test_pattern(frame_pixels,
           I915_GPU_ENGINE_FRAME_PIXELS) == 0);
    assert(i915_gpu_engine_verify_frame_test_pattern(frame_pixels,
           I915_GPU_ENGINE_FRAME_PIXELS) == 0);
    assert(i915_gpu_engine_verify_full_frame_package(0x8086, 0x46D2, 55,
           &memory, &request, &image, &lrc, &runtime, &blt_batch,
           &blt_batch_payload, &blt_ring, &blt_ring_payload, &full_frame, frame_pixels,
           I915_GPU_ENGINE_FRAME_PIXELS) == 0);
    assert(i915_gpu_engine_verify_full_frame_package(0x8086, 0x46D2, 55,
           &memory, &request, &image, &lrc, &runtime, &blt_batch,
           (const struct i915_gpu_engine_blt_batch_payload *)&blt_batch,
           &blt_ring, &blt_ring_payload, &full_frame, frame_pixels,
           I915_GPU_ENGINE_FRAME_PIXELS) == -1);
    assert(frame_pixels[0] == 0xFFFFFFFFU);
    assert(frame_pixels[128U] == 0xFFFFFF00U);
    assert(frame_pixels[384U] == 0xFF00FF00U);
    assert(frame_pixels[1023U] == 0xFF000000U);
    frame_pixels[500U * I915_GPU_ENGINE_FRAME_WIDTH + 17U] ^= 1U;
    assert(i915_gpu_engine_verify_frame_test_pattern(frame_pixels,
           I915_GPU_ENGINE_FRAME_PIXELS) == -2);
    assert(i915_gpu_engine_verify_full_frame_package(0x8086, 0x46D2, 55,
           &memory, &request, &image, &lrc, &runtime, &blt_batch,
           &blt_batch_payload, &blt_ring, &blt_ring_payload, &full_frame, frame_pixels,
           I915_GPU_ENGINE_FRAME_PIXELS) == -2);
    frame_pixels[500U * I915_GPU_ENGINE_FRAME_WIDTH + 17U] ^= 1U;
    blt_ring_payload.dwords[101] = 7;
    assert(i915_gpu_engine_verify_full_frame_package(0x8086, 0x46D2, 55,
           &memory, &request, &image, &lrc, &runtime, &blt_batch,
           &blt_batch_payload, &blt_ring, &blt_ring_payload, &full_frame, frame_pixels,
           I915_GPU_ENGINE_FRAME_PIXELS) == -2);
    blt_ring_payload = blt_ring_payload_before;
    assert(i915_gpu_engine_verify_full_frame_package(0x8086, 0x46D2, 55,
           &memory, &request, &image, &lrc, &runtime, &blt_batch,
           &blt_batch_payload, &blt_ring, &blt_ring_payload, &full_frame, frame_pixels,
           I915_GPU_ENGINE_FRAME_PIXELS - 1U) == -1);
    assert(i915_gpu_engine_fill_frame_test_pattern(frame_pixels,
           I915_GPU_ENGINE_FRAME_PIXELS - 1U) == -1);
    blt_ring_before = blt_ring;
    blt_ring.dwords[0] ^= 1U;
    assert(i915_gpu_engine_verify_blt_ring(0x8086, 0x46D2, 55,
           &memory, &request, &image, &blt_batch, &blt_ring) == -2);
    blt_ring = blt_ring_before;
    blt_batch.dwords[10] ^= 1U;
    assert(i915_gpu_engine_build_blt_ring(0x8086, 0x46D2, 55,
           &memory, &request, &image, &blt_batch, &blt_ring) == -2);
    assert(memcmp(&blt_ring, &blt_ring_before, sizeof(blt_ring)) == 0);
    blt_batch = blt_batch_before;
    blt_batch_before = blt_batch;
    blt_batch.dwords[3] ^= 1U;
    assert(i915_gpu_engine_verify_blt_batch(0x8086, 0x46D2, 55,
           &memory, &request, &image, &blt_batch) == -2);
    blt_batch = blt_batch_before;
    memset(&blt_batch, 0xA5, sizeof(blt_batch));
    blt_batch_before = blt_batch;
    assert(i915_gpu_engine_build_blt_batch(0x8086, 0x46D2, 54,
           &memory, &request, &image, &blt_batch) == -2);
    assert(memcmp(&blt_batch, &blt_batch_before, sizeof(blt_batch)) == 0);
    assert(i915_gpu_engine_plan_memory(0x6E000000, 0x2000000,
           0x100000, 65536, &small_memory) == 0);
    assert(i915_gpu_engine_build_blt_batch(0x8086, 0x46D2, 55,
           &small_memory, &request, &image, &blt_batch) == -1);
    assert(memcmp(&blt_batch, &blt_batch_before, sizeof(blt_batch)) == 0);
    assert(i915_gpu_engine_build_blt_batch(0x8086, 0x46D2, 55,
           &memory, &request, &image,
           (struct i915_gpu_engine_blt_batch_image *)&image) == -1);
    assert(memcmp(&blt_batch, &blt_batch_before, sizeof(blt_batch)) == 0);

    /* ACRN dedicated DMA buffer carve-out (8 MiB @ 0x40000000) planning and validation */
    {
        struct i915_gpu_engine_memory_plan dma_plan;
        struct i915_gpu_engine_ppgtt_request dma_req = {0};
        static struct i915_gpu_engine_ppgtt_image dma_img;
        struct i915_gpu_engine_blt_batch_image dma_b;
        uint32_t blk, pg, map;

        assert(i915_gpu_engine_plan_dma_memory(0x2000000U, 65536U, &dma_plan) == 0);
        assert(dma_plan.stolen_phys == 0x40000000ULL);
        assert(dma_plan.aperture_offset == 0x2000000U);
        assert(dma_plan.reserved_bytes == 0x00800000U);
        assert(dma_plan.blocks[0].bytes == 4096U);
        assert(dma_plan.blocks[1].bytes == 65536U);
        assert(dma_plan.blocks[2].bytes == 16384U);
        assert(dma_plan.blocks[3].bytes == 4096U);
        assert(dma_plan.blocks[4].bytes == I915_GPU_ENGINE_FRAME_BYTES);
        assert(dma_plan.blocks[5].bytes == I915_GPU_ENGINE_FRAME_BYTES);
        assert(dma_plan.blocks[4].offset == 0x1B000U);
        assert(dma_plan.blocks[5].offset == 0x31C000U);
        assert(dma_plan.blocks[5].offset + dma_plan.blocks[5].bytes + 4096U <= 0x620000U);
        assert(i915_gpu_engine_plan_dma_memory(0x2000000U, 65536U, NULL) == -1);
        assert(i915_gpu_engine_plan_dma_memory(0x2000001U, 65536U, &dma_plan) == -1);
        assert(i915_gpu_engine_plan_dma_memory(0x2000000U, 4095U, &dma_plan) == -1);

        dma_req.generation = 56;
        dma_req.virtual_base = 0x2000000ULL;
        dma_req.pat_index = 3U;
        dma_req.mapping_count = 1U + (dma_plan.blocks[4].bytes + dma_plan.blocks[5].bytes) / 4096U;
        assert(dma_req.mapping_count == 1537U);
        for (i = 0; i < I915_GPU_ENGINE_PPGTT_TABLES; i++)
            dma_req.table_physical[i] = 0x100005000ULL + (uint64_t)i * 4096ULL;
        map = 0;
        for (blk = 3; blk < I915_GPU_ENGINE_MEMORY_BLOCKS; blk++) {
            for (pg = 0; pg < dma_plan.blocks[blk].bytes / 4096U; pg++) {
                uint64_t off = (uint64_t)dma_plan.blocks[blk].offset + (uint64_t)pg * 4096ULL;
                dma_req.mappings[map].virtual_address = dma_plan.aperture_offset + off;
                dma_req.mappings[map].physical_address = dma_plan.stolen_phys + off;
                map++;
            }
        }
        assert(map == dma_req.mapping_count);
        assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2, &dma_req, &dma_img) == 0);
        assert(i915_gpu_engine_verify_ppgtt(0x8086, 0x46D2, &dma_req, &dma_img) == 0);
        assert(i915_gpu_engine_build_blt_batch(0x8086, 0x46D2, 56,
               &dma_plan, &dma_req, &dma_img, &dma_b) == 0);
        assert(i915_gpu_engine_verify_blt_batch(0x8086, 0x46D2, 56,
               &dma_plan, &dma_req, &dma_img, &dma_b) == 0);
        assert(dma_b.generation == 56 && dma_b.dword_count == 11);
        assert(dma_b.source_virtual_address == 0x2000000ULL + 0x1B000ULL);
        assert(dma_b.destination_virtual_address == 0x2000000ULL + 0x31C000ULL);

        /* Exercise the real exclusion check with the executor's table area. */
        for (i = 0; i < I915_GPU_ENGINE_PPGTT_TABLES; i++)
            dma_req.table_physical[i] = 0x407F9000ULL + (uint64_t)i * 4096ULL;
        assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2, &dma_req, &dma_img) == 0);
        assert(i915_gpu_engine_build_blt_batch(0x8086, 0x46D2, 56,
               &dma_plan, &dma_req, &dma_img, &dma_b) == 0);
        assert(i915_gpu_engine_verify_blt_batch(0x8086, 0x46D2, 56,
               &dma_plan, &dma_req, &dma_img, &dma_b) == 0);
        assert(i915_gpu_engine_build_lrc_state(0x8086, 0x46D2, 56,
               &dma_plan, &dma_req, &dma_img, &lrc) == 0);
        assert(lrc.dwords[49] == 0 && lrc.dwords[51] == 0x407F9000);
        {
            const uint64_t rejected[] = {
                0x40000000, 0x40001000, 0x40003000, 0x40014000,
                0x4061C000, 0x407F8000, 0x6C821000, 0x6D010000
            };
            struct i915_gpu_engine_blt_batch_image saved_dma_b = dma_b;
            for (pg = 0; pg < sizeof(rejected) / sizeof(rejected[0]); pg++) {
                dma_req.table_physical[0] = rejected[pg];
                assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2,
                       &dma_req, &dma_img) == 0);
                assert(i915_gpu_engine_build_blt_batch(0x8086, 0x46D2, 56,
                       &dma_plan, &dma_req, &dma_img, &dma_b) == -1);
                assert(memcmp(&dma_b, &saved_dma_b, sizeof(dma_b)) == 0 && !depth);
            }
        }
    }

    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-init-plan-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness + planner + init + cases)
            subprocess.run([compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
