"""Compile and validate the actual RAM-only Gen12 Execlists CSB bootstrap."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent


class CsbBootstrapTest(unittest.TestCase):
    def test_layout_initialization_parser_and_fail_closed_validation(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        source = (ROOT / "i915_gpu_engine.c").read_text()
        fragment = source[source.index("int i915_gpu_engine_build_csb("):
                           source.index(
                               "int i915_gpu_engine_plan_pending_context_descriptor(")]
        for forbidden in ("gpu_test_read", "gpu_test_write", "gpu_test_write_reg",
                          "i915_gpu_drv_lock"):
            self.assertNotIn(forbidden, fragment)
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "i915_gpu_engine.h"
static unsigned logs;
static void gpu_log(const char *s) { assert(s); logs++; }
'''
        cases = r'''
static uint64_t entry(unsigned to, unsigned away, unsigned queue, unsigned detail) {
    uint32_t lo = ((to & 0x7FFU) << 15) | (3U << 3) | (queue & 1U);
    uint32_t hi = ((away & 0x7FFU) << 15) | (detail & 0xFU);
    return ((uint64_t)hi << 32) | lo;
}
static uint64_t detailed_entry(unsigned to, unsigned away, unsigned queue,
        unsigned detail, unsigned sem, unsigned engine_class,
        unsigned engine_instance, unsigned to_counter, unsigned away_counter,
        unsigned wait_detail) {
    uint32_t lo = ((to & 0x7FFU) << 15) | ((to_counter & 0x3FU) << 26) |
        ((engine_instance & 0x3FU) << 6) | ((engine_class & 7U) << 3) |
        ((sem & 1U) << 2) | (queue & 1U);
    uint32_t hi = ((away & 0x7FFU) << 15) |
        ((away_counter & 0x3FU) << 26) | ((wait_detail & 0x7FU) << 5) |
        (detail & 0xFU);
    return ((uint64_t)hi << 32) | lo;
}
static void fill_batch(struct i915_gpu_engine_csb_batch *batch,
                       unsigned head, unsigned events, uint64_t value) {
    unsigned i;
    memset(batch, 0, sizeof(*batch));
    batch->generation = 42;
    batch->head = head;
    batch->write_pointer = (head + events) % 12;
    for (i = 0; i < 12; i++) batch->entries[i] = UINT64_MAX;
    for (i = 1; i <= events; i++)
        batch->entries[(head + i) % 12] = value;
}
static void set_event(struct i915_gpu_engine_csb_batch *batch, unsigned slot,
                      unsigned to, unsigned away, unsigned queue,
                      unsigned detail) {
    batch->entries[slot] = entry(to, away, queue, detail);
}
static void register_descriptor(struct i915_gpu_engine_context_id_pool *pool,
        unsigned id, uint32_t aperture) {
    pool->descriptor_mask |= 1U << (id - 1U);
    pool->descriptor_apertures[id - 1U] = aperture;
    pool->descriptor_values[id - 1U] = (uint64_t)aperture | 0x11DU |
        ((uint64_t)id << 37) | (3ULL << 61);
}
int main(void) {
    struct i915_gpu_engine_csb_state state, saved;
    struct i915_gpu_engine_context_id_pool id_pool, id_pool_saved;
    struct i915_gpu_engine_csb_batch batch, batch_saved;
    struct i915_gpu_engine_csb_result result, result_saved;
    struct i915_gpu_engine_csb_port_state ports;
    struct i915_gpu_engine_csb_port_plan port_plan, port_plan_saved;
    struct i915_gpu_engine_csb_port_plan process_plan, process_plan_saved;
    struct i915_gpu_engine_csb_port_state built_ports, built_ports_saved;
    struct i915_gpu_engine_csb_port_state process_ports_saved;
    struct i915_gpu_engine_context_descriptor port_descriptors[3];
    uint32_t allocated_id, i;
    memset(&process_plan, 0xA5, sizeof(process_plan));
    memset(&state, 0xA5, sizeof(state));
    saved = state;
    assert(i915_gpu_engine_build_csb(0, 192, &state) == -1);
    assert(memcmp(&state, &saved, sizeof(state)) == 0);
    assert(i915_gpu_engine_build_csb(1, 191, &state) == -1);
    assert(memcmp(&state, &saved, sizeof(state)) == 0);
    assert(i915_gpu_engine_build_csb(1, 192, NULL) == -1);
    assert(i915_gpu_engine_build_csb(1, 0, &state) == -1);
    assert(memcmp(&state, &saved, sizeof(state)) == 0);
    assert(i915_gpu_engine_build_csb(42, 0x1000, &state) == 0);
    assert(state.generation == 42 && state.csb_size == 12);
    assert(state.head == 11 && state.write_pointer == 11);
    assert(state.write_pointer_offset == 0xBC);
    assert(state.context_status_ptr_value == 0xFFFF0B0B);
    assert(state.missing_dependencies == 7 && !state.execution_permitted);
    assert(I915_GPU_ENGINE_CSB_STATUS_OFFSET == 0x40);
    assert(I915_GPU_ENGINE_CSB_WRITE_OFFSET == 0xBC);
    for (i = 0; i < I915_GPU_ENGINE_CSB_WORDS; i++) {
        uint32_t expected = i >= 16 && i < 40 ? UINT32_MAX : 0;
        if (i == 47) expected = 11;
        assert(state.hwsp_words[i] == expected);
    }
    assert(i915_gpu_engine_verify_csb(&state) == 0);
    saved = state;
    assert(i915_gpu_engine_verify_csb(NULL) == -1);
    for (i = 0; i < I915_GPU_ENGINE_CSB_WORDS; i++) {
        state = saved;
        state.hwsp_words[i] ^= 1;
        assert(i915_gpu_engine_verify_csb(&state) == -2);
    }
    state = saved; state.generation = 0;
    assert(i915_gpu_engine_verify_csb(&state) == -2);
    state = saved; state.head--;
    assert(i915_gpu_engine_verify_csb(&state) == -2);
    state = saved; state.write_pointer--;
    assert(i915_gpu_engine_verify_csb(&state) == -2);
    state = saved; state.csb_size--;
    assert(i915_gpu_engine_verify_csb(&state) == -2);
    state = saved; state.write_pointer_offset += 4;
    assert(i915_gpu_engine_verify_csb(&state) == -2);
    state = saved; state.context_status_ptr_value ^= 1;
    assert(i915_gpu_engine_verify_csb(&state) == -2);
    state = saved; state.missing_dependencies = 0;
    assert(i915_gpu_engine_verify_csb(&state) == -2);
    state = saved; state.execution_permitted = 1;
    assert(i915_gpu_engine_verify_csb(&state) == -2);

    memset(&id_pool, 0xA5, sizeof(id_pool));
    id_pool_saved = id_pool;
    assert(i915_gpu_engine_init_context_id_pool(0, &id_pool) == -1);
    assert(memcmp(&id_pool, &id_pool_saved, sizeof(id_pool)) == 0);
    assert(i915_gpu_engine_init_context_id_pool(42, NULL) == -1);
    assert(i915_gpu_engine_init_context_id_pool(42, &id_pool) == 0);
    assert(i915_gpu_engine_verify_context_id_pool(42, &id_pool) == 0);
    assert(id_pool.generation == 42 && id_pool.allocated_mask == 0 &&
           id_pool.allocated_count == 0);
    for (i = 0; i < I915_GPU_ENGINE_CONTEXT_ID_MAX; i++) {
        allocated_id = 0xFFFFFFFFU;
        assert(i915_gpu_engine_allocate_context_id(42, &id_pool,
            &allocated_id) == 0);
        assert(allocated_id == i + 1U);
        assert(i915_gpu_engine_context_id_is_allocated(42, &id_pool,
            allocated_id) == 1);
        assert(i915_gpu_engine_verify_context_id_pool(42, &id_pool) == 0);
    }
    assert(id_pool.allocated_count == I915_GPU_ENGINE_CONTEXT_ID_MAX);
    id_pool_saved = id_pool;
    allocated_id = 0xA5A5A5A5U;
    assert(i915_gpu_engine_allocate_context_id(42, &id_pool,
        &allocated_id) == -2);
    assert(allocated_id == 0xA5A5A5A5U);
    assert(memcmp(&id_pool, &id_pool_saved, sizeof(id_pool)) == 0);
    assert(i915_gpu_engine_release_context_id(42, &id_pool, 0) == -1);
    assert(memcmp(&id_pool, &id_pool_saved, sizeof(id_pool)) == 0);
    assert(i915_gpu_engine_release_context_id(42, &id_pool, 32) == -1);
    assert(memcmp(&id_pool, &id_pool_saved, sizeof(id_pool)) == 0);
    assert(i915_gpu_engine_release_context_id(42, &id_pool, 1) == 0);
    assert(i915_gpu_engine_context_id_is_allocated(42, &id_pool, 1) == 0);
    assert((id_pool.descriptor_mask & 1U) == 0U);
    assert(id_pool.descriptor_apertures[0] == 0U &&
           id_pool.descriptor_values[0] == 0ULL);
    assert(i915_gpu_engine_allocate_context_id(42, &id_pool,
        &allocated_id) == 0 && allocated_id == 1);
    id_pool_saved = id_pool;
    assert(i915_gpu_engine_release_context_id(43, &id_pool, 1) == -2);
    assert(memcmp(&id_pool, &id_pool_saved, sizeof(id_pool)) == 0);
    assert(i915_gpu_engine_release_context_id(42, &id_pool, 31) == 0);
    id_pool_saved = id_pool;
    assert(i915_gpu_engine_release_context_id(42, &id_pool, 31) == -2);
    assert(memcmp(&id_pool, &id_pool_saved, sizeof(id_pool)) == 0);
    id_pool_saved = id_pool;
    id_pool.allocated_count++;
    assert(i915_gpu_engine_verify_context_id_pool(42, &id_pool) == -2);
    id_pool = id_pool_saved;
    id_pool.allocated_mask |= 0x80000000U;
    assert(i915_gpu_engine_verify_context_id_pool(42, &id_pool) == -2);
    id_pool = id_pool_saved;
    assert(i915_gpu_engine_allocate_context_id(42, &id_pool,
        (uint32_t *)&id_pool) == -1);
    assert(memcmp(&id_pool, &id_pool_saved, sizeof(id_pool)) == 0);
    assert(i915_gpu_engine_init_context_id_pool(42, &id_pool) == 0);
    assert(i915_gpu_engine_allocate_context_id(42, &id_pool,
        &allocated_id) == 0 && allocated_id == 1);
    assert(i915_gpu_engine_allocate_context_id(42, &id_pool,
        &allocated_id) == 0 && allocated_id == 2);
    memset(&ports, 0, sizeof(ports));
    ports.generation = 42;
    ports.active_count = 1;
    ports.active_context_ids[0] = 1;
    ports.pending_count = 1;
    ports.pending_context_ids[0] = 2;
    id_pool_saved = id_pool;
    assert(i915_gpu_engine_release_context_id_if_unqueued(42, &id_pool, 1,
        &ports) == -2);
    assert(memcmp(&id_pool, &id_pool_saved, sizeof(id_pool)) == 0);
    assert(i915_gpu_engine_release_context_id_if_unqueued(42, &id_pool, 2,
        &ports) == -2);
    assert(memcmp(&id_pool, &id_pool_saved, sizeof(id_pool)) == 0);
    ports.active_count = 0;
    ports.pending_count = 1;
    ports.pending_context_ids[0] = 3;
    assert(i915_gpu_engine_release_context_id_if_unqueued(42, &id_pool, 1,
        &ports) == -2);
    assert(memcmp(&id_pool, &id_pool_saved, sizeof(id_pool)) == 0);
    ports.active_count = 1;
    ports.pending_count = 1;
    ports.active_context_ids[0] = 1;
    ports.pending_context_ids[0] = 2;
    ports.generation = 41;
    assert(i915_gpu_engine_release_context_id_if_unqueued(42, &id_pool, 1,
        &ports) == -2);
    assert(memcmp(&id_pool, &id_pool_saved, sizeof(id_pool)) == 0);
    ports.generation = 42;
    ports.active_count = 0;
    ports.pending_count = 0;
    assert(i915_gpu_engine_release_context_id_if_unqueued(42, &id_pool, 1,
        &ports) == 0);
    assert(i915_gpu_engine_context_id_is_allocated(42, &id_pool, 1) == 0);
    assert(i915_gpu_engine_release_context_id_if_unqueued(42, &id_pool, 2,
        &ports) == 0);
    assert(id_pool.allocated_count == 0);
    assert(id_pool.descriptor_mask == 0U);
    id_pool_saved = id_pool;
    assert(i915_gpu_engine_release_context_id_if_unqueued(42, &id_pool, 3,
        &ports) == -2);
    assert(memcmp(&id_pool, &id_pool_saved, sizeof(id_pool)) == 0);
    ports.active_count = 3;
    assert(i915_gpu_engine_release_context_id_if_unqueued(42, &id_pool, 1,
        &ports) == -1);
    assert(memcmp(&id_pool, &id_pool_saved, sizeof(id_pool)) == 0);
    ports.active_count = 0;
    assert(i915_gpu_engine_release_context_id_if_unqueued(42, &id_pool, 1,
        &ports) == -2);
    assert(i915_gpu_engine_release_context_id_if_unqueued(42, &id_pool, 1,
        (const struct i915_gpu_engine_csb_port_state *)&id_pool) == -1);

    /* Build port snapshots only from registered BCS0 descriptor candidates. */
    assert(i915_gpu_engine_init_context_id_pool(42, &id_pool) == 0);
    assert(i915_gpu_engine_allocate_context_id(42, &id_pool,
        &allocated_id) == 0 && allocated_id == 1);
    assert(i915_gpu_engine_allocate_context_id(42, &id_pool,
        &allocated_id) == 0 && allocated_id == 2);
    register_descriptor(&id_pool, 1, 0x1000);
    register_descriptor(&id_pool, 2, 0x2000);
    memset(port_descriptors, 0, sizeof(port_descriptors));
    for (i = 0; i < 2; i++) {
        unsigned id = i + 1;
        port_descriptors[i].generation = 42;
        port_descriptors[i].software_context_id = id;
        port_descriptors[i].context_aperture = id * 0x1000;
        port_descriptors[i].descriptor =
            (uint64_t)port_descriptors[i].context_aperture | 0x11DU |
            ((uint64_t)id << 37) | (3ULL << 61);
        port_descriptors[i].engine_class = 3;
        port_descriptors[i].engine_instance = 0;
        port_descriptors[i].missing_dependencies = 9;
        port_descriptors[i].execution_permitted = 0;
    }
    memset(&built_ports, 0xA5, sizeof(built_ports));
    assert(i915_gpu_engine_init_csb_port_state(0, &built_ports) == -1);
    assert(i915_gpu_engine_init_csb_port_state(42, &built_ports) == 0);
    assert(built_ports.generation == 42 && built_ports.active_count == 0 &&
           built_ports.pending_count == 0);
    assert(i915_gpu_engine_csb_port_state_append_descriptor(42, &id_pool,
        &built_ports, &port_descriptors[0], I915_GPU_ENGINE_CSB_PORT_ACTIVE) == 0);
    assert(built_ports.active_count == 1 &&
           built_ports.active_context_ids[0] == 1);
    assert(i915_gpu_engine_csb_port_state_append_descriptor(42, &id_pool,
        &built_ports, &port_descriptors[1], I915_GPU_ENGINE_CSB_PORT_PENDING) == 0);
    assert(built_ports.pending_count == 1 &&
           built_ports.pending_context_ids[0] == 2);
    assert(i915_gpu_engine_verify_csb_port_state(42, &id_pool,
        &built_ports) == 0);
    built_ports_saved = built_ports;
    assert(i915_gpu_engine_csb_port_state_append_descriptor(42, &id_pool,
        &built_ports, &port_descriptors[0], I915_GPU_ENGINE_CSB_PORT_PENDING) == -2);
    assert(memcmp(&built_ports, &built_ports_saved, sizeof(built_ports)) == 0);
    port_descriptors[1].descriptor ^= 1;
    assert(i915_gpu_engine_csb_port_state_append_descriptor(42, &id_pool,
        &built_ports, &port_descriptors[1], I915_GPU_ENGINE_CSB_PORT_ACTIVE) == -2);
    assert(memcmp(&built_ports, &built_ports_saved, sizeof(built_ports)) == 0);
    port_descriptors[1].descriptor ^= 1;
    assert(i915_gpu_engine_csb_port_state_append_descriptor(42, &id_pool,
        &built_ports, &port_descriptors[1], 2) == -1);
    assert(memcmp(&built_ports, &built_ports_saved, sizeof(built_ports)) == 0);
    assert(i915_gpu_engine_allocate_context_id(42, &id_pool,
        &allocated_id) == 0 && allocated_id == 3);
    port_descriptors[2].generation = 42;
    port_descriptors[2].software_context_id = 3;
    port_descriptors[2].context_aperture = 0x3000;
    port_descriptors[2].descriptor = (uint64_t)0x3000 | 0x11DU |
        (3ULL << 37) | (3ULL << 61);
    port_descriptors[2].engine_class = 3;
    port_descriptors[2].missing_dependencies = 9;
    assert(i915_gpu_engine_csb_port_state_append_descriptor(42, &id_pool,
        &built_ports, &port_descriptors[2], I915_GPU_ENGINE_CSB_PORT_ACTIVE) == -2);
    assert(memcmp(&built_ports, &built_ports_saved, sizeof(built_ports)) == 0);
    assert(i915_gpu_engine_csb_port_state_append_descriptor(41, &id_pool,
        &built_ports, &port_descriptors[0], I915_GPU_ENGINE_CSB_PORT_ACTIVE) == -2);
    assert(memcmp(&built_ports, &built_ports_saved, sizeof(built_ports)) == 0);
    built_ports.active_context_ids[1] = 1;
    assert(i915_gpu_engine_verify_csb_port_state(42, &id_pool,
        &built_ports) == -2);
    assert(i915_gpu_engine_csb_port_state_append_descriptor(42, &id_pool,
        &built_ports, &port_descriptors[2], I915_GPU_ENGINE_CSB_PORT_ACTIVE) == -2);
    built_ports = built_ports_saved;
    built_ports.pending_context_ids[0] = 1;
    assert(i915_gpu_engine_verify_csb_port_state(42, &id_pool,
        &built_ports) == -2);
    built_ports = built_ports_saved;
    built_ports.active_count = 0;
    built_ports.active_context_ids[0] = 1;
    assert(i915_gpu_engine_verify_csb_port_state(42, &id_pool,
        &built_ports) == -2);
    built_ports = built_ports_saved;
    built_ports.generation = 41;
    assert(i915_gpu_engine_verify_csb_port_state(42, &id_pool,
        &built_ports) == -2);
    assert(i915_gpu_engine_verify_csb_port_state(42, NULL,
        &built_ports) == -1);

    memset(&result, 0xA5, sizeof(result)); result_saved = result;
    assert(i915_gpu_engine_csb_process_batch(42, NULL, &result) == -1);
    assert(memcmp(&result, &result_saved, sizeof(result)) == 0);
    assert(i915_gpu_engine_csb_process_batch(0, &batch, &result) == -1);
    assert(i915_gpu_engine_csb_process_batch(42, &batch, NULL) == -1);

    /* Empty is head==tail; no event slot is read. */
    fill_batch(&batch, 11, 0, UINT64_MAX);
    assert(i915_gpu_engine_csb_process_batch(42, &batch, &result) == 0);
    assert(result.generation == 42 && result.next_head == 11);
    assert(result.write_pointer == 11 && result.events_consumed == 0);
    assert(result.queue_promotions == 0 && result.missing_dependencies == 7);
    assert(!result.execution_permitted);
    result_saved = result;

    /* Gen12's promotion rule: invalid context-away or switched-queue means
     * promote to a valid context-to; otherwise detail must be zero. */
    for (i = 0; i < 4; i++) {
        unsigned to_valid = i & 1U, away_valid = (i >> 1) & 1U;
        unsigned next_queue, detail;
        for (next_queue = 0; next_queue < 2; next_queue++) {
            for (detail = 0; detail < 16; detail++) {
                unsigned promote = !away_valid || next_queue;
                int valid = detail <= 5 &&
                    (promote ? to_valid : detail == 0);
                fill_batch(&batch, 3, 1, entry(to_valid ? 17 : 0x7FF,
                    away_valid ? 23 : 0x7FF, next_queue, detail));
                result = result_saved;
                if (!valid) {
                    assert(i915_gpu_engine_csb_process_batch(42, &batch, &result) == -2);
                    assert(memcmp(&result, &result_saved, sizeof(result)) == 0);
                } else {
                    assert(i915_gpu_engine_csb_process_batch(42, &batch, &result) == 0);
                    assert(result.next_head == 4 && result.events_consumed == 1);
                    assert(result.queue_promotions == (promote ? 1U : 0U));
                    assert(result.events[0].raw_status == batch.entries[4]);
                    assert(result.events[0].context_to ==
                           (to_valid ? 17U : 0x7FFU));
                    assert(result.events[0].context_away ==
                           (away_valid ? 23U : 0x7FFU));
                    assert(result.events[0].switched_to_new_queue == next_queue);
                    assert(result.events[0].switch_detail == detail);
                    assert(result.events[0].queue_promotion == (unsigned)promote);
                }
            }
        }
    }
    /* Cold-boot timeout snapshot records: decode only, without implying
     * event order, request retirement, or hardware execution completion. */
    fill_batch(&batch, 11, 2, UINT64_MAX);
    batch.entries[0] = 0x03FF800000008019ULL;
    batch.entries[1] = 0x0000800003FF8018ULL;
    assert(i915_gpu_engine_csb_process_batch(42, &batch, &result) == 0);
    assert(result.events_consumed == 2 && result.queue_promotions == 1);
    assert(result.events[0].raw_status == 0x03FF800000008019ULL);
    assert(result.events[0].context_to == 1 &&
           result.events[0].context_away == 0x7FF);
    assert(result.events[0].switched_to_new_queue == 1 &&
           result.events[0].queue_promotion == 1);
    assert(result.events[1].raw_status == 0x0000800003FF8018ULL);
    assert(result.events[1].context_to == 0x7FF &&
           result.events[1].context_away == 1);
    assert(result.events[1].switched_to_new_queue == 0 &&
           result.events[1].queue_promotion == 0);
    assert(result.next_head == 1 && result.missing_dependencies == 7);
    assert(result.execution_permitted == 0);
    /* Cursor wrap, every 0..11 distance, and event counts up to the 11-entry
     * unambiguous capacity. */
    for (i = 0; i < 12; i++) {
        unsigned n;
        for (n = 0; n < 12; n++) {
            fill_batch(&batch, i, n, entry(8, 0x7FF, 0, 0));
            assert(i915_gpu_engine_csb_process_batch(42, &batch, &result) == 0);
            assert(result.next_head == (i + n) % 12);
            assert(result.events_consumed == n && result.queue_promotions == n);
            for (unsigned j = 0; j < n; j++) {
                unsigned slot = (i + j + 1) % 12;
                assert(result.events[j].raw_status == batch.entries[slot]);
                assert(result.events[j].context_to == 8);
                assert(result.events[j].context_away == 0x7FF);
                assert(result.events[j].queue_promotion == 1);
            }
        }
    }
    /* A pointer-only ring cannot distinguish full from empty. The parser
     * follows the Linux head==tail empty rule; IRQ/producer exclusion must
     * prevent an unobservable full lap. */
    fill_batch(&batch, 0, 0, entry(8, 0x7FF, 0, 0));
    batch.entries[1] = entry(8, 0x7FF, 0, 0);
    assert(i915_gpu_engine_csb_process_batch(42, &batch, &result) == 0);
    assert(result.events_consumed == 0);
    fill_batch(&batch, 0, 1, UINT64_MAX);
    result = result_saved;
    assert(i915_gpu_engine_csb_process_batch(42, &batch, &result) == -2);
    assert(memcmp(&result, &result_saved, sizeof(result)) == 0);
    fill_batch(&batch, 0, 1, entry(0x7FF, 0x7FF, 1, 0));
    assert(i915_gpu_engine_csb_process_batch(42, &batch, &result) == -2);
    fill_batch(&batch, 0, 1, entry(0x7FF, 1, 1, 0));
    assert(i915_gpu_engine_csb_process_batch(42, &batch, &result) == -2);
    fill_batch(&batch, 0, 1, entry(1, 1, 0, 1));
    assert(i915_gpu_engine_csb_process_batch(42, &batch, &result) == -2);
    fill_batch(&batch, 0, 1, detailed_entry(13, 14, 0, 0, 0, 5, 37,
        45, 54, 0));
    result = result_saved;
    assert(i915_gpu_engine_csb_process_batch(42, &batch, &result) == 0);
    assert(result.events[0].context_to == 13 &&
           result.events[0].context_away == 14);
    assert(result.events[0].context_to_counter == 45 &&
           result.events[0].context_away_counter == 54);
    assert(result.events[0].engine_class == 5 &&
           result.events[0].engine_instance == 37);
    assert(result.events[0].semaphore_wait_mode == 0 &&
           result.events[0].switch_detail == 0);
    /* Mode is encoded in lower bit 2 and is legal only for switch detail 4. */
    fill_batch(&batch, 0, 1, detailed_entry(13, 0x7FF, 0, 4, 1, 5, 37,
        45, 54, 91));
    assert(i915_gpu_engine_csb_process_batch(42, &batch, &result) == 0);
    assert(result.events[0].semaphore_wait_mode == 1 &&
           result.events[0].switch_detail == 4 &&
           result.events[0].wait_detail == 91);
    fill_batch(&batch, 0, 1, detailed_entry(13, 0x7FF, 0, 5, 0, 5, 37,
        45, 54, 1));
    result = result_saved;
    assert(i915_gpu_engine_csb_process_batch(42, &batch, &result) == -2);
    assert(memcmp(&result, &result_saved, sizeof(result)) == 0);
    fill_batch(&batch, 0, 1, detailed_entry(13, 0x7FF, 0, 6, 0, 5, 37,
        45, 54, 0));
    assert(i915_gpu_engine_csb_process_batch(42, &batch, &result) == -2);
    assert(memcmp(&result, &result_saved, sizeof(result)) == 0);
    fill_batch(&batch, 0, 1, detailed_entry(13, 14, 0, 3, 1, 5, 37,
        45, 54, 0));
    result = result_saved;
    assert(i915_gpu_engine_csb_process_batch(42, &batch, &result) == -2);
    assert(memcmp(&result, &result_saved, sizeof(result)) == 0);
    fill_batch(&batch, 0, 1, entry(13, 14, 0, 0) | (1ULL << 33));
    assert(i915_gpu_engine_csb_process_batch(42, &batch, &result) == -2);
    assert(memcmp(&result, &result_saved, sizeof(result)) == 0);
    fill_batch(&batch, 0, 1, entry(13, 14, 0, 0) | (1ULL << 36));
    assert(i915_gpu_engine_csb_process_batch(42, &batch, &result) == -2);
    assert(memcmp(&result, &result_saved, sizeof(result)) == 0);
    batch.generation = 41;
    result = result_saved;
    assert(i915_gpu_engine_csb_process_batch(42, &batch, &result) == -2);
    assert(memcmp(&result, &result_saved, sizeof(result)) == 0);
    batch.generation = 42; batch.head = 12;
    assert(i915_gpu_engine_csb_process_batch(42, &batch, &result) == -1);
    batch.head = 0; batch.write_pointer = 12;
    assert(i915_gpu_engine_csb_process_batch(42, &batch, &result) == -1);

    memset(&ports, 0, sizeof(ports));
    ports.generation = 42; ports.active_count = 2; ports.pending_count = 1;
    ports.active_context_ids[0] = 31;
    ports.active_context_ids[1] = 32;
    ports.pending_context_ids[0] = 17;
    fill_batch(&batch, 11, 2, UINT64_MAX);
    set_event(&batch, 0, 17, 0x7FF, 0, 0); /* promotion */
    set_event(&batch, 1, 18, 17, 0, 0);    /* completion */
    memset(&port_plan, 0xA5, sizeof(port_plan));
    port_plan_saved = port_plan;
    assert(i915_gpu_engine_csb_plan_port_transitions(42, &batch, &ports,
        &port_plan) == 0);
    assert(port_plan.generation == 42);
    assert(port_plan.initial_active_count == 2);
    assert(port_plan.initial_pending_count == 1);
    assert(port_plan.event_count == 2);
    assert(port_plan.transitions[0].promoted == 1);
    assert(port_plan.transitions[0].promoted_context_id == 17 &&
           port_plan.transitions[0].completed_context_id == 0);
    assert(port_plan.transitions[0].active_count_after == 1);
    assert(port_plan.transitions[0].pending_count_after == 0);
    assert(port_plan.transitions[0].active_context_ids_after[0] == 17);
    assert(port_plan.transitions[0].active_context_ids_after[1] == 0);
    assert(port_plan.transitions[1].promoted == 0);
    assert(port_plan.transitions[1].promoted_context_id == 0 &&
           port_plan.transitions[1].completed_context_id == 17);
    assert(port_plan.transitions[1].active_count_after == 0);
    assert(port_plan.transitions[1].pending_count_after == 0);
    assert(port_plan.transitions[1].active_context_ids_after[0] == 0);
    assert(port_plan.final_active_count == 0 &&
           port_plan.final_pending_count == 0);
    assert(port_plan.missing_dependencies ==
           (I915_GPU_ENGINE_CSB_NEEDS_RUNTIME_PARSER |
            I915_GPU_ENGINE_CSB_NEEDS_IRQ_LIFECYCLE |
            I915_GPU_ENGINE_CSB_NEEDS_HW_HANDSHAKE |
            I915_GPU_ENGINE_CSB_NEEDS_PORT_ID_BINDING));
    assert(port_plan.execution_permitted == 0);

    /* Two completion records must match and retire the active queue in order. */
    fill_batch(&batch, 4, 2, UINT64_MAX);
    set_event(&batch, 5, 50, 31, 0, 0);
    set_event(&batch, 6, 51, 32, 0, 0);
    ports.active_count = 2; ports.pending_count = 0;
    ports.active_context_ids[0] = 31; ports.active_context_ids[1] = 32;
    ports.pending_context_ids[0] = 0; ports.pending_context_ids[1] = 0;
    assert(i915_gpu_engine_csb_plan_port_transitions(42, &batch, &ports,
        &port_plan) == 0);
    assert(port_plan.transitions[0].active_count_after == 1);
    assert(port_plan.transitions[0].active_context_ids_after[0] == 32);
    assert(port_plan.transitions[0].active_context_ids_after[1] == 0);
    assert(port_plan.transitions[1].active_count_after == 0);
    assert(port_plan.final_active_count == 0 &&
           port_plan.final_pending_count == 0);

    /* BCS0 transition planner rejects records carrying another engine identity;
     * raw CSB decoding itself remains engine-agnostic. */
    ports.active_count = 1; ports.active_context_ids[0] = 31;
    ports.pending_count = 1; ports.pending_context_ids[0] = 17;
    fill_batch(&batch, 0, 1,
        detailed_entry(17, 0x7FF, 0, 0, 0, 5, 0, 0, 0, 0));
    port_plan = port_plan_saved;
    assert(i915_gpu_engine_csb_plan_port_transitions(42, &batch, &ports,
        &port_plan) == -2);
    assert(memcmp(&port_plan, &port_plan_saved, sizeof(port_plan)) == 0);
    fill_batch(&batch, 0, 1,
        detailed_entry(17, 0x7FF, 0, 0, 0, 3, 1, 0, 0, 0));
    assert(i915_gpu_engine_csb_plan_port_transitions(42, &batch, &ports,
        &port_plan) == -2);
    assert(memcmp(&port_plan, &port_plan_saved, sizeof(port_plan)) == 0);

    /* Completion drains one active port; a later completion with no active
     * request is impossible and must preserve output. */
    fill_batch(&batch, 2, 2, entry(8, 9, 0, 0));
    ports.active_count = 1; ports.pending_count = 0;
    ports.active_context_ids[0] = 9;
    ports.active_context_ids[1] = 0;
    ports.pending_context_ids[0] = 0;
    port_plan = port_plan_saved;
    assert(i915_gpu_engine_csb_plan_port_transitions(42, &batch, &ports,
        &port_plan) == -2);
    assert(memcmp(&port_plan, &port_plan_saved, sizeof(port_plan)) == 0);
    ports.active_context_ids[0] = 0x7FF;
    assert(i915_gpu_engine_csb_plan_port_transitions(42, &batch, &ports,
        &port_plan) == -1);
    assert(memcmp(&port_plan, &port_plan_saved, sizeof(port_plan)) == 0);
    ports.active_context_ids[0] = 31;

    /* Promotion requires pending work, regardless of context validity. */
    fill_batch(&batch, 0, 1, entry(8, 0x7FF, 0, 0));
    ports.active_count = 2; ports.pending_count = 0;
    ports.active_context_ids[0] = 31;
    ports.active_context_ids[1] = 32;
    assert(i915_gpu_engine_csb_plan_port_transitions(42, &batch, &ports,
        &port_plan) == -2);
    assert(memcmp(&port_plan, &port_plan_saved, sizeof(port_plan)) == 0);

    /* Queue promotion must identify the head of the pending queue. */
    ports.pending_count = 1;
    ports.pending_context_ids[0] = 17;
    fill_batch(&batch, 0, 1, entry(18, 0x7FF, 0, 0));
    assert(i915_gpu_engine_csb_plan_port_transitions(42, &batch, &ports,
        &port_plan) == -2);
    assert(memcmp(&port_plan, &port_plan_saved, sizeof(port_plan)) == 0);
    /* Completion must identify the active queue head. */
    ports.pending_count = 0;
    fill_batch(&batch, 0, 1, entry(8, 10, 0, 0));
    assert(i915_gpu_engine_csb_plan_port_transitions(42, &batch, &ports,
        &port_plan) == -2);
    assert(memcmp(&port_plan, &port_plan_saved, sizeof(port_plan)) == 0);
    /* The port planner is BCS0-specific even though the raw decoder remains
     * usable for other Gen12 engine identities. */
    fill_batch(&batch, 0, 1,
        detailed_entry(8, 0x7FF, 0, 0, 0, 5, 0, 0, 0, 0));
    ports.active_count = 1; ports.pending_count = 1;
    ports.active_context_ids[0] = 1;
    ports.pending_context_ids[0] = 2;
    port_plan = port_plan_saved;
    assert(i915_gpu_engine_csb_plan_port_transitions(42, &batch, &ports,
        &port_plan) == -2);
    assert(memcmp(&port_plan, &port_plan_saved, sizeof(port_plan)) == 0);
    fill_batch(&batch, 0, 1,
        detailed_entry(8, 0x7FF, 0, 0, 0, 3, 1, 0, 0, 0));
    assert(i915_gpu_engine_csb_plan_port_transitions(42, &batch, &ports,
        &port_plan) == -2);
    assert(memcmp(&port_plan, &port_plan_saved, sizeof(port_plan)) == 0);

    /* Empty batches preserve counts; port count, generation, pointer alias
     * and overlapping output errors never publish a partial plan. */
    fill_batch(&batch, 5, 0, UINT64_MAX);
    ports.active_count = 2; ports.pending_count = 2;
    ports.active_context_ids[0] = 31; ports.active_context_ids[1] = 32;
    ports.pending_context_ids[0] = 41; ports.pending_context_ids[1] = 42;
    assert(i915_gpu_engine_csb_plan_port_transitions(42, &batch, &ports,
        &port_plan) == 0);
    assert(port_plan.final_active_count == 2 &&
           port_plan.final_pending_count == 2 && port_plan.event_count == 0);
    assert(port_plan.final_active_context_ids[0] == 31 &&
           port_plan.final_active_context_ids[1] == 32);
    assert(port_plan.final_pending_context_ids[0] == 41 &&
           port_plan.final_pending_context_ids[1] == 42);
    port_plan = port_plan_saved;
    ports.generation = 41;
    assert(i915_gpu_engine_csb_plan_port_transitions(42, &batch, &ports,
        &port_plan) == -2);
    assert(memcmp(&port_plan, &port_plan_saved, sizeof(port_plan)) == 0);
    ports.generation = 42; ports.pending_count = 3;
    assert(i915_gpu_engine_csb_plan_port_transitions(42, &batch, &ports,
        &port_plan) == -1);
    assert(memcmp(&port_plan, &port_plan_saved, sizeof(port_plan)) == 0);
    ports.pending_count = 0;
    assert(i915_gpu_engine_csb_plan_port_transitions(42, &batch, &ports,
        (struct i915_gpu_engine_csb_port_plan *)&batch) == -1);
    assert(i915_gpu_engine_csb_plan_port_transitions(42, &batch, &ports,
        (struct i915_gpu_engine_csb_port_plan *)&ports) == -1);

    /* Pool-aware transition planning rejects unallocated/duplicate IDs before
     * simulating the event stream. */
    assert(i915_gpu_engine_init_context_id_pool(42, &id_pool) == 0);
    assert(i915_gpu_engine_allocate_context_id(42, &id_pool,
        &allocated_id) == 0 && allocated_id == 1);
    register_descriptor(&id_pool, 1, 0x1000);
    memset(&ports, 0, sizeof(ports));
    ports.generation = 42;
    ports.active_count = 1;
    ports.active_context_ids[0] = 1;
    assert(i915_gpu_engine_allocate_context_id(42, &id_pool,
        &allocated_id) == 0 && allocated_id == 2);
    register_descriptor(&id_pool, 2, 0x2000);
    ports.pending_count = 1;
    ports.pending_context_ids[0] = 2;
    fill_batch(&batch, 11, 1, UINT64_MAX);
    set_event(&batch, 0, 2, 0x7FF, 0, 0);
    assert(i915_gpu_engine_csb_plan_allocated_port_transitions(42, &batch,
        &ports, &id_pool, &port_plan) == 0);
    assert(port_plan.transitions[0].promoted == 1);
    assert(port_plan.final_active_count == 1 &&
           port_plan.final_active_context_ids[0] == 2);
    assert((port_plan.missing_dependencies &
            I915_GPU_ENGINE_CSB_NEEDS_PORT_ID_BINDING) != 0);

    /* Applying a plan is tied to its exact source snapshot, replays every
     * transition, and changes only the RAM queue state. */
    built_ports_saved = ports;
    batch_saved = batch;
    set_event(&batch, 0, 8, 1, 0, 0);
    assert(i915_gpu_engine_csb_apply_port_plan(42, &batch, &port_plan,
        &id_pool, &ports) == -2);
    assert(memcmp(&ports, &built_ports_saved, sizeof(ports)) == 0);
    batch = batch_saved;
    ports.active_context_ids[0] = 3;
    assert(i915_gpu_engine_csb_apply_port_plan(42, &batch, &port_plan,
        &id_pool, &ports) == -2);
    ports = built_ports_saved;
    port_plan_saved = port_plan;
    port_plan.transitions[0].active_context_ids_after[0] = 1;
    assert(i915_gpu_engine_csb_apply_port_plan(42, &batch, &port_plan,
        &id_pool, &ports) == -2);
    assert(memcmp(&ports, &built_ports_saved, sizeof(ports)) == 0);
    port_plan = port_plan_saved;
    port_plan.transitions[0].promoted_context_id = 1;
    assert(i915_gpu_engine_csb_apply_port_plan(42, &batch, &port_plan,
        &id_pool, &ports) == -2);
    assert(memcmp(&ports, &built_ports_saved, sizeof(ports)) == 0);
    port_plan = port_plan_saved;
    assert(i915_gpu_engine_csb_apply_port_plan(42, &batch, &port_plan,
        &id_pool, &ports) == 0);
    assert(ports.active_count == 1 && ports.active_context_ids[0] == 2 &&
           ports.pending_count == 0 && ports.pending_context_ids[0] == 0);
    ports = built_ports_saved;

    fill_batch(&batch, 11, 2, UINT64_MAX);
    set_event(&batch, 0, 2, 0x7FF, 0, 0);
    set_event(&batch, 1, 0x7FF, 2, 0, 0);
    assert(i915_gpu_engine_csb_plan_allocated_port_transitions(42, &batch,
        &ports, &id_pool, &port_plan) == 0);
    assert(port_plan.event_count == 2 &&
           port_plan.transitions[0].promoted == 1 &&
           port_plan.transitions[1].promoted == 0);
    assert(port_plan.transitions[0].promoted_context_id == 2 &&
           port_plan.transitions[0].completed_context_id == 0 &&
           port_plan.transitions[1].promoted_context_id == 0 &&
           port_plan.transitions[1].completed_context_id == 2);
    assert(i915_gpu_engine_csb_apply_port_plan(42, &batch, &port_plan,
        &id_pool, &ports) == 0);
    assert(ports.active_count == 0 && ports.pending_count == 0 &&
           ports.active_context_ids[0] == 0 &&
           ports.pending_context_ids[0] == 0);
    ports = built_ports_saved;

    /* Single-call batch processing commits the resulting plan and queue
     * together, and leaves both intact on malformed batches or aliasing. */
    process_ports_saved = ports;
    fill_batch(&batch, 11, 2, UINT64_MAX);
    set_event(&batch, 0, 2, 0x7FF, 0, 0);
    set_event(&batch, 1, 0x7FF, 2, 0, 0);
    assert(i915_gpu_engine_csb_process_port_batch(42, &batch, &id_pool,
        &ports, &process_plan) == 0);
    assert(process_plan.event_count == 2 && ports.active_count == 0 &&
           ports.pending_count == 0);
    built_ports_saved = ports;
    process_plan_saved = process_plan;
    batch.entries[0] = UINT64_MAX;
    assert(i915_gpu_engine_csb_process_port_batch(42, &batch, &id_pool,
        &ports, &process_plan) == -2);
    assert(memcmp(&ports, &built_ports_saved, sizeof(ports)) == 0);
    assert(memcmp(&process_plan, &process_plan_saved,
                  sizeof(process_plan)) == 0);
    assert(i915_gpu_engine_csb_process_port_batch(42, &batch, &id_pool,
        &ports, (struct i915_gpu_engine_csb_port_plan *)&ports) == -1);
    assert(memcmp(&ports, &built_ports_saved, sizeof(ports)) == 0);
    ports = process_ports_saved;

    fill_batch(&batch, 11, 1, UINT64_MAX);
    set_event(&batch, 0, 2, 0x7FF, 0, 0);
    assert(i915_gpu_engine_csb_plan_allocated_port_transitions(42, &batch,
        &ports, &id_pool, &port_plan) == 0);

    port_plan_saved = port_plan;
    id_pool_saved = id_pool;
    id_pool.descriptor_mask &= ~(1U << (2U - 1U));
    id_pool.descriptor_apertures[1] = 0;
    id_pool.descriptor_values[1] = 0;
    assert(i915_gpu_engine_csb_plan_allocated_port_transitions(42, &batch,
        &ports, &id_pool, &port_plan) == -2);
    assert(memcmp(&port_plan, &port_plan_saved, sizeof(port_plan)) == 0);
    id_pool = id_pool_saved;
    assert(i915_gpu_engine_release_context_id(42, &id_pool, 2) == 0);
    assert(i915_gpu_engine_csb_plan_allocated_port_transitions(42, &batch,
        &ports, &id_pool, &port_plan) == -2);
    assert(memcmp(&port_plan, &port_plan_saved, sizeof(port_plan)) == 0);
    assert(i915_gpu_engine_allocate_context_id(42, &id_pool,
        &allocated_id) == 0 && allocated_id == 2);
    register_descriptor(&id_pool, 2, 0x2000);
    ports.pending_context_ids[0] = ports.active_context_ids[0];
    assert(i915_gpu_engine_csb_plan_allocated_port_transitions(42, &batch,
        &ports, &id_pool, &port_plan) == -2);
    assert(memcmp(&port_plan, &port_plan_saved, sizeof(port_plan)) == 0);
    ports.pending_context_ids[0] = 2;
    assert(i915_gpu_engine_csb_plan_allocated_port_transitions(43, &batch,
        &ports, &id_pool, &port_plan) == -2);
    assert(memcmp(&port_plan, &port_plan_saved, sizeof(port_plan)) == 0);
    assert(i915_gpu_engine_csb_plan_allocated_port_transitions(42, &batch,
        &ports, &id_pool, (struct i915_gpu_engine_csb_port_plan *)&id_pool) == -1);
    assert(i915_gpu_engine_csb_apply_port_plan(42, &batch, &port_plan,
        &id_pool, (struct i915_gpu_engine_csb_port_state *)&id_pool) == -1);
    assert(logs > 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-csb-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness + fragment + cases)
            subprocess.run([compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
