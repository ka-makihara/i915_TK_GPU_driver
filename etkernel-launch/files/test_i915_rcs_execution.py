"""Exercise the real opt-in executor with mocked MMIO, never a hardware claim."""
import pathlib
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import unittest

from test_i915_dma_execution import extract_function
from test_i915_tkernel_3d import engine_support

ROOT = pathlib.Path(__file__).resolve().parent

HARNESS = r'''
#define _GNU_SOURCE
#include <stdint.h>
#include <stddef.h>
#ifndef COMPILE_I386
#include <assert.h>
#include <string.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <unistd.h>
#else
void test_fail(void);
#define assert(x) ((x) ? (void)0 : test_fail())
void *memset(void *, int, size_t);
void *memcpy(void *, const void *, size_t);
int memcmp(const void *, const void *, size_t);
int strcmp(const char *, const char *);
char *strstr(const char *, const char *);
#endif
#include "i915_tkernel_3d_config.h"
#include "i915_gpu_drv.h"
#include "i915_gpu_engine.h"
#define GPU_TEST_3D_RCS_STORE_ENTRY 1
#if GPU_TEST_3D_RCS_CUBE_SMOOTH
#define TEST_FINITE_FRAMES 16U
#else
#define TEST_FINITE_FRAMES 8U
#endif
#define TEST_REQUESTS (TEST_FINITE_FRAMES * \
    (1U + (GPU_TEST_3D_CUBE_TURNS - 1U) * GPU_TEST_3D_CUBE_DEMO))
#define TEST_HOLD_MS (5000U * \
    (1U + (GPU_TEST_3D_CUBE_TURNS - 1U) * GPU_TEST_3D_CUBE_DEMO))
#if GPU_TEST_3D_CUBE_REPEAT_HIRES
#define TEST_TARGET_WIDTH 128U
#define TEST_DISPLAY_SCALE 4U
#elif GPU_TEST_3D_CUBE_HIRES
#define TEST_TARGET_WIDTH 512U
#define TEST_DISPLAY_SCALE 1U
#else
#define TEST_TARGET_WIDTH 64U
#define TEST_DISPLAY_SCALE 8U
#endif
#define TEST_TARGET_PIXELS (TEST_TARGET_WIDTH * TEST_TARGET_WIDTH)
#define TEST_REPLAY_FAULT_FRAME (scenario >= 250 ? \
    (GPU_TEST_3D_CUBE_REPEAT_LONG ? 1024U : 256U) : 128U)
#if GPU_TEST_3D_RCS_CUBE_ROTATE
#define SHAPE_VERTICES 144U
#define SHAPE_CAPTURE_BYTES 3072U
#define SHAPE_COUNTER 3328U
#elif GPU_TEST_3D_RCS_CUBE
#define SHAPE_VERTICES 18U
#define SHAPE_CAPTURE_BYTES 512U
#define SHAPE_COUNTER 768U
#elif GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS
#define SHAPE_VERTICES 54U
#define SHAPE_CAPTURE_BYTES 2048U
#define SHAPE_COUNTER 2304U
#elif GPU_TEST_3D_RCS_RUNTIME_MESH
#define SHAPE_VERTICES (GPU_TEST_3D_RCS_RUNTIME_MESH_CLIP && !GPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID ? 6U : 18U)
#define SHAPE_CAPTURE_BYTES 1280U
#define SHAPE_COUNTER 1536U
#elif GPU_TEST_3D_RCS_RUNTIME_CUBE_ROTATE
#define SHAPE_VERTICES 108U
#define SHAPE_CAPTURE_BYTES 3520U
#define SHAPE_COUNTER 3776U
#elif GPU_TEST_3D_RCS_RUNTIME_CUBE
#define SHAPE_VERTICES (GPU_TEST_3D_RCS_RUNTIME_CUBE_PERSPECTIVE ? 30U : 36U)
#define SHAPE_CAPTURE_BYTES 1280U
#define SHAPE_COUNTER 1536U
#else
#define SHAPE_VERTICES 3U
#define SHAPE_CAPTURE_BYTES 256U
#define SHAPE_COUNTER 512U
#endif
#define I915_TKERNEL_3D_WITH_DISPLAY_DRIVER
#define GPU_ENGINE_FORCEWAKE_ACK_GT 0x130044U
#define GPU_ENGINE_FORCEWAKE_GT 0xA188U
#define GPU_ENGINE_GFX_FLSH_CNTL 0x101008U
#define GPU_ENGINE_GFX_FLSH_ENABLE 1U
#define GPU_TEST_REG_GEN12_RING_FAULT 0xCEC4U
#define GPU_TEST_VENDOR_INTEL 0x8086U
#define GPU_TEST_DEVICE_ADL_N 0x46D2U
#define GPU_CR0_PG 0x80000000U
#define GPU_CR4_PSE 0x10U
#define GPU_CR4_PAE 0x20U
#define GPU_LARGE_PAGE_SIZE 0x400000U
#define E_OK 0
typedef struct { uint32_t lo; } SYSTIM;
static struct {
    uint32_t vendor_id, device_id;
    void *bar0_virt;
    unsigned bus, device, function;
} gpu_device = {0x8086U, 0x46D2U, (void *)1, 0, 2, 0};
static int gpu_device_ready = 1, gpu_display_started;
#if GPU_TEST_3D_RCS_CAMERA_STREAM_API
static uint32_t expected_stream_vertices;
static uint32_t stream_generation_changed;
#endif
static int gpu_engine_3d_forcewake_pending, gpu_engine_reset_recovery;
int gpu_engine_dma_mapping_retained;
static void *gpu_engine_dma_mapping_alias;
static int gpu_engine_dma_mapping_verified;
static uint32_t regs[0x1000000U / 4U], clock_ms;
static unsigned depth, writes, submits, errors, observed, retained, delays;
#if I915_GPU_TEXTURE_MESH_REPEAT_TEST
static uint32_t texture_saved_diagnostic_fields;
#endif
static unsigned triangle_passes, compared, covered, mismatches;
static unsigned red_pixels, background_pixels, other_pixels, counter_after;
static unsigned captured_vertices, capture_bytes, capture_guards;
static unsigned rgb_mismatches, alpha_only_mismatches;
static unsigned msaa2_mismatch_positions, msaa2_mismatch_details_logged;
static unsigned hdmi_starts, hdmi_vblanks, hdmi_held;
static unsigned clear_delays, clear_presents, clear_passes;
#if I915_GPU_DMA32_PROBE
static unsigned dma32_profile_logs;
#endif
#if I915_GPU_DMA32_OCCUPIED_TEST
static unsigned dma32_occupied_warnings;
#endif
#if GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT
static unsigned camera_repeat_initial_csb_head_logs, camera_repeat_csb_head_logs;
#endif
#if GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE
static unsigned submit7_fault;
#endif
static unsigned playback_delays, playback_presents, rotation_passes;
static unsigned second_passes, two_submit_passes, second_displays;
static unsigned frame_passes, finite_passes, frame_delays, frame_displays;
static unsigned frame_hold_ms;
static unsigned trace_snapshots, trace_slots, trace_low_words, trace_high_words;
static unsigned trace_pattern;
#if GPU_TEST_3D_RCS_CSB_TRACK
static void emulate_csb_events(void);
static void check_bound_submit(void);
static void inject_exit_fault(void);
static void advance_request_events(void);
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BIND
static void check_camera_bound_submit(void);
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY
static unsigned camera_boundary_status_reads, camera_boundary_waits;
static void inject_camera_boundary_fault(void);
static void inject_camera_boundary_between(void);
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
static void inject_camera_replay_boundary_fault(void);
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
static void inject_camera_replay4_boundary_fault(void);
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
static void inject_camera_replay5_boundary_fault(void);
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
static void inject_camera_replay6_boundary_fault(void);
#if GPU_TEST_3D_RCS_CAMERA_REARM_PROBE
static void check_camera_rearm_faults(void);
#endif
#if GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE
static void inject_camera_submit7_before(void);
static void inject_camera_submit7_after(uint32_t *state);
static uint32_t camera_repeat_previous_tail(void);
static uint32_t camera_repeat_tail(void);
#endif
#endif
#endif
#endif
#endif
#endif
static unsigned exit_checks, exit_fault_active;
static unsigned event_waits, event_ready;
#if GPU_TEST_3D_CUBE_DEMO
static void check_replay_rearmed(void);
static void inject_replay_fault(void);
#endif
static unsigned replay_passes;
static unsigned run_started, run_completed, run_failed, run_stopped;
#if GPU_TEST_3D_CUBE_FAIL_BEFORE_32
static void capture_controlled_error(void);
static unsigned controlled_errors;
#endif
#if GPU_TEST_3D_RCS_CSB_TRACE
static unsigned trace_reads;
#endif
static unsigned playback_clock_start, playback_clock_reads;
static unsigned cube_passes, cube_capture_result;
static unsigned counter_high[6], counter_low[6];
static unsigned counter_reads;
#if GPU_TEST_3D_RCS_CUBE_ROTATE || GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS
static uint32_t mock_rotation_pixel(unsigned x, unsigned y);
#endif
#if GPU_TEST_3D_RCS_CUBE_COLORS && !GPU_TEST_3D_RCS_CUBE_ROTATE
static uint32_t mock_cube_pixel(unsigned x, unsigned y) {
    static const int points[3][4][2] = {
        {{48,40}, {48,24}, {32,32}, {32,48}},
        {{32,16}, {16,24}, {32,32}, {48,24}},
        {{16,40}, {32,48}, {32,32}, {16,24}}
    };
    static const uint32_t colors[3] = {0xFFFF0000, 0xFF00FF00, 0xFF0000FF};
    unsigned face, edge;
    for (face = 0; face < 3; face++) {
        int positive = 0, negative = 0;
        for (edge = 0; edge < 4; edge++) {
            const int *a = points[face][edge], *b = points[face][(edge + 1) % 4];
            int cross = (b[0] - a[0]) *
                ((int)y * 2 + 1 - a[1] * (int)(TEST_TARGET_WIDTH / 32)) -
                (b[1] - a[1]) *
                ((int)x * 2 + 1 - a[0] * (int)(TEST_TARGET_WIDTH / 32));
            positive |= cross > 0;
            negative |= cross < 0;
        }
        if (!(positive && negative)) return colors[face];
    }
    return 0xFF101010;
}
#endif
static int scenario, ggtt_written, flush_written, tlb_written;
static volatile uint32_t gpu_translate_probe;
static unsigned cpu_flushes;
static unsigned os_maps, os_translates;
#define MM_USER 0x20U
#define MM_READ 0U
#define MM_WRITE 0x10U
static int MapMemory(void *physical, int bytes, unsigned attr, void **mapped) {
    assert(physical == (void *)0x40000000 &&
           bytes == I915_GPU_ENGINE_ACRN_DMA_BYTES && attr == 0x30);
    os_maps++;
    if (scenario == 34) {
        *mapped = (void *)0x80000000;
        return -9;
    }
    *mapped = scenario == 35 ? 0 : scenario == 36 ? (void *)0x80000001 :
        scenario == 37 ? (void *)(uintptr_t)0xFFFFF000U : (void *)0x80000000;
    return 0;
}
static int CnvPhysicalAddr(void *address, int bytes, void **physical) {
    uint32_t offset = (uint32_t)(uintptr_t)address - 0x80000000U;
    assert(offset < I915_GPU_ENGINE_ACRN_DMA_BYTES && bytes == 4096);
    os_translates++;
    *physical = (void *)(uintptr_t)(0x40000000U + offset);
    if (scenario == 38) return -9;
    if (scenario == 39) return 4095;
    if (scenario == 40 && offset == 0x7FF000) *physical = (void *)0x1000;
    return 4096;
}
static uint16_t gpu_read_cs(void) { return scenario == 16 ? 3 : 0; }
static uint32_t gpu_read_cr0(void) { return scenario == 17 ? 0 : GPU_CR0_PG; }
static uint32_t gpu_read_cr3(void) { return scenario == 20 ? 0 : 0x30000000; }
static uint32_t gpu_read_cr4(void) {
    return scenario == 18 ? GPU_CR4_PAE : scenario == 19 ? 0 : GPU_CR4_PSE;
}
static int gpu_translate(const volatile uint32_t *directory, uint32_t va,
    uint32_t *pa) {
    uint32_t pde;
    if (va == (uint32_t)(uintptr_t)&gpu_translate_probe) {
        *pa = va; return scenario != 21;
    }
    if (va >= 0x30000000 && va < 0x30003000) {
        *pa = va; return scenario != 31;
    }
    if (scenario == 24 && va == 0x407FF000) return 0;
    pde = directory[va >> 22];
    if (!(pde & 1)) return 0;
    if (pde & 0x80) {
        *pa = (pde & 0xFFC00000U) | (va & 0x3FFFFFU);
    } else {
        uint32_t pte = ((uint32_t *)(uintptr_t)(pde & 0xFFFFF000U))[
            (va >> 12) & 1023U];
        if (!(pte & 1)) return 0;
        *pa = (pte & 0xFFFFF000U) | (va & 4095U);
    }
    return 1;
}
static void gpu_flush_tlb_and_caches(uint32_t cr4) {
    assert(cr4 == GPU_CR4_PSE);
    cpu_flushes++;
}
static int (*guard)(enum i915_gpu_lifecycle_operation);
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_LRC_TRACE
static uint32_t camera_lrc_traces;
static uint32_t camera_lrc_fault_enabled, camera_lrc_mode_reads;
static void inject_camera_lrc_fault(uint32_t frame);
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE
static uint32_t camera_reuse_ready;
#endif
static void gpu_log(const char *s) {
#if I915_GPU_DMA32_OCCUPIED_TEST
    if (strstr(s, "WARNING: explicit 32 MiB occupied GGTT test"))
        dma32_occupied_warnings++;
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE
    if (strstr(s, "CAMERA_TARGET_REUSE_READY_V1:")) camera_reuse_ready++;
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_LRC_TRACE
    if (strstr(s, "CAMERA_SHADOW_LRC_TRACE_V1:")) camera_lrc_traces++;
#endif
#if GPU_TEST_3D_CUBE_FAIL_BEFORE_32
    if (strstr(s, "CONTROLLED_ERROR_V1:")) capture_controlled_error();
#endif
    if (strstr(s, "RUN_RUNNING_V1:")) run_started++;
    if (strstr(s, "RUN_COMPLETE_RETAINED_V1:")) run_completed++;
    if (strstr(s, "RUN_ERROR_RETAINED_V1:")) run_failed++;
    if (strstr(s, "RUN_STOPPED_RETAINED_V1:")) run_stopped++;
#if GPU_TEST_3D_CUBE_DEMO
    if (strstr(s, "CUBE_REPLAY_PREPARE_V3:")) inject_replay_fault();
    if (strstr(s, "CUBE_REPLAY_REARMED_V3:")) check_replay_rearmed();
#endif
    if (strstr(s, "CUBE_REPLAY_PASS_V3:")) replay_passes++;
#if GPU_TEST_3D_CUBE_REPEAT_LONG
    if (strstr(s, "PASS: 128 GPU turns, 1024 submissions"))
        assert(strstr(s, "18432 vertices/16777216 exact pixels; all resources retained"));
    if (strstr(s, "HDMI: 128 GPU turns, 1024 frames cleared"))
        assert(strstr(s, "640000 ms total requested holds, plus render/verify/present time"));
#endif
    if (strstr(s, "CSB_TRACE_V1:")) trace_snapshots++;
    if (strstr(s, "REQUEST_EXIT_CHECKED_V1:")) exit_checks++;
    if (strstr(s, "REQUEST_EVENTS_READY_V1:")) event_ready++;
    (void)second_displays;
    (void)frame_displays;
    (void)frame_delays;
    if (strstr(s, "PASS: separately submitted rotation frame")) frame_passes++;
    if (strstr(s, "PASS: eight separate GPU frame submissions") ||
        strstr(s, "PASS: sixteen separate GPU frame submissions") ||
        strstr(s, "PASS: sixteen GPU turns, 256 submissions") ||
        strstr(s, "PASS: sixteen GPU turns, 128 submissions") ||
        strstr(s, "PASS: 128 GPU turns, 1024 submissions")) finite_passes++;
    if (strstr(s, "HDMI: eight private GPU frames cleared") ||
        strstr(s, "HDMI: sixteen private GPU frames cleared") ||
        strstr(s, "HDMI: sixteen GPU turns, 256 frames cleared") ||
        strstr(s, "HDMI: sixteen GPU turns, 128 frames cleared") ||
        strstr(s, "HDMI: 128 GPU turns, 1024 frames cleared")) {
        assert(submits == TEST_REQUESTS && frame_delays == TEST_REQUESTS &&
            frame_displays == TEST_REQUESTS - 1 && frame_hold_ms == TEST_HOLD_MS &&
            clear_presents == 1 && hdmi_vblanks == TEST_REQUESTS + 1);
        clear_passes++;
    }
    if (strstr(s, "ERROR:") || strstr(s, "lifecycle blocked")) errors++;
#if GPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE
    if (strstr(s, "CAMERA_FRAME_SAMPLE_V2: clip/depth")) {
        assert(submits == (strstr(s, "near then far") ? 4U : 5U) &&
            captured_vertices == 15U && capture_guards == 0U &&
            compared == 262144U && covered == 49152U && mismatches == 0U);
    }
    if (strstr(s, "CAMERA_FRAME_SAMPLE_V3: near-plane clip latched")) {
        assert(submits == 6U && captured_vertices == 6U &&
            capture_guards == 0U && compared == 262144U &&
            covered == 20480U && mismatches == 0U);
    }
    if (strstr(s, "CAMERA_FRAME_SAMPLE_V4:") && strstr(s, "latched")) {
        assert(submits == (strstr(s, "slanted then flat") ? 7U : 8U) &&
            captured_vertices == 12U && capture_guards == 0U &&
            compared == 262144U && covered == 32768U && mismatches == 0U);
    }
#endif
    if (strstr(s, "OBSERVED: RCS store token")) observed++;
    if (strstr(s, "RETAINED:")) retained++;
    if (strstr(s, "PASS: GPU offscreen triangle")) triangle_passes++;
    if (strstr(s, "PASS: 2x MSAA GPU resolve")) triangle_passes++;
    if (strstr(s, "PASS: GPU offscreen cube") ||
        strstr(s, "PASS: exact 512x512 GPU-rendered cube")) cube_passes++;
    if (strstr(s, "COUNTER AFTER:")) counter_after++;
    if (strstr(s, "HDMI: cube cleared to black")) {
#if GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS
        assert(clear_presents == submits && clear_delays == submits && hdmi_vblanks == submits * 2);
#else
        assert(clear_presents == 1);
#if GPU_TEST_3D_RCS_CUBE_ROTATE
        assert(playback_delays == 40 && playback_presents == 39 && hdmi_vblanks == 41);
#else
        assert(clear_delays == 1 && hdmi_vblanks == 2);
#endif
#endif
        clear_passes++;
    }
    if (strstr(s, "HDMI: MSAA2 black frame latched") ||
        strstr(s, "HDMI: camera mesh black frame latched")) {
#if GPU_TEST_3D_RCS_CAMERA_STREAM_API
        assert(clear_delays == (GPU_TEST_3D_RCS_CAMERA_STREAM_PROBE && scenario == 409 ?
            submits : GPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE && scenario == 414 ?
            1U : GPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE && scenario == 455 ?
            7U : GPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE && scenario == 464 ?
            6U : GPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION &&
            (scenario == 474 || scenario == 478) ?
            16U : GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE == 2 &&
            scenario == 486 ? 4U :
            GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE == 3 &&
            scenario == 493 ? 16U :
            GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE == 3 &&
            scenario == 498 ? 8U :
            GPU_TEST_3D_RCS_CAMERA_FRAME_PROBE && scenario == 430 ?
            (GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT ? 6U : 4U) :
            GPU_TEST_3D_RCS_CAMERA_BATCH_PROBE && scenario == 440 ?
            2U : 0U) && clear_presents == 1U &&
            hdmi_vblanks == (GPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE &&
                scenario == 414 ? 3U :
                GPU_TEST_3D_RCS_CAMERA_FRAME_PROBE && scenario == 430 ?
                    (GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT ? 8U : 6U) :
                GPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED && scenario == 450 ? 4U :
                GPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED && scenario == 451 ? 3U :
                GPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED && scenario == 454 ? 3U :
                GPU_TEST_3D_RCS_CAMERA_FRAME_API && scenario == 420 ? 4U :
                GPU_TEST_3D_RCS_CAMERA_FRAME_API && scenario == 421 ? 3U : submits + 1U));
#else
#if GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE
        if (submits == 7U) {
            assert(clear_delays == 7U && clear_presents == 2U && hdmi_vblanks == 9U);
        } else
#endif
        {
#if GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS
        assert(playback_delays == 3 && playback_presents == 2 &&
            clear_presents == 1 && hdmi_vblanks == 4);
#else
        assert(clear_delays == (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX ? 6U :
            GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE ? 5U :
            GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR ? 4U :
            GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE ? 3U :
            GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES ? 2U : 1U) &&
            clear_presents == 1 && hdmi_vblanks ==
            (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX ? 7U :
                GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE ? 6U :
                GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR ? 5U :
                GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE ? 4U :
                GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES ? 3U : 2U));
#endif
        }
#endif
        clear_passes++;
#if GPU_TEST_3D_RCS_CAMERA_REARM_PROBE
        if (scenario == 184 && submits == 6U)
            check_camera_rearm_faults();
#endif
    }
    if (strstr(s, "HDMI: verified camera mesh frame 1 latched")) hdmi_held++;
    if (strstr(s, "HDMI: verified camera mesh frame 2 latched")) hdmi_held++;
    if (strstr(s, "HDMI: verified camera mesh frame 3 latched")) hdmi_held++;
    if (strstr(s, "HDMI: verified camera mesh frame 4 latched")) hdmi_held++;
    if (strstr(s, "HDMI: verified camera mesh frame 5 latched")) hdmi_held++;
    if (strstr(s, "HDMI: verified camera mesh frame 7 latched")) hdmi_held++;
    if (strstr(s, "PASS: second separately submitted")) second_passes++;
    if (strstr(s, "PASS: two separate GPU submissions")) two_submit_passes++;
    if (strstr(s, "PASS: GPU rotation atlas") ||
        strstr(s, "PASS: high-resolution GPU rotation atlas"))
        rotation_passes++;
    if (strstr(s, "HDMI: display driver verified")) {
#if GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES
        assert(hdmi_starts == 1 && hdmi_vblanks == submits);
#elif GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS
        assert(hdmi_starts == 1 && hdmi_vblanks == submits);
#if GPU_TEST_3D_RCS_CSB_TRACK
        assert(event_ready == submits && exit_checks == submits);
#endif
#elif GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS
        assert(hdmi_starts == 1 && hdmi_vblanks == submits * 2 - 1);
#else
        assert(hdmi_starts == 1 && hdmi_vblanks == 1);
#endif
        hdmi_held++;
    }
}
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT
static uint32_t camera_timeout_fields;
#endif
static void gpu_engine_log_hex(const char *s, uint32_t value) {
#if I915_GPU_TEXTURE_MESH_REPEAT_TEST
    if (scenario == 952 || scenario == 963) {
        if (!strcmp(s, "texture saved context head")) {
            assert(value == (scenario == 952 ? 40U : 0x00400000U));
            texture_saved_diagnostic_fields |= 1U;
        } else if (!strcmp(s, "texture saved context expected tail")) {
            assert(value == (scenario == 952 ? 32U : 0U));
            texture_saved_diagnostic_fields |= 2U;
        } else if (!strcmp(s, "texture saved context expected head")) {
            assert(value == (scenario == 952 ? 32U : 0x00200000U));
            texture_saved_diagnostic_fields |= 16U;
        } else if (!strcmp(s, "texture saved context completion low")) {
            assert(value == (scenario == 952 ? 2U : 513U));
            texture_saved_diagnostic_fields |= 4U;
        } else if (!strcmp(s, "texture saved context ring fault")) {
            assert(value == 0U);
            texture_saved_diagnostic_fields |= 8U;
        }
    }
#endif
#if I915_GPU_DMA32_PROBE
    if (scenario >= 923 && scenario <= 925) {
        if (!strcmp(s, "32 MiB probe occupied PTE high")) {
            assert(value == 0U); dma32_profile_logs |= 1U;
        } else if (!strcmp(s, "32 MiB probe occupied PTE low")) {
            assert(value == (scenario == 924 ? 2U : 1U)); dma32_profile_logs |= 2U;
        } else if (!strcmp(s, "32 MiB probe provisional zero PTE pages")) {
            assert(value == 8191U); dma32_profile_logs |= 4U;
        } else if (!strcmp(s, "32 MiB probe provisional invalid nonzero PTE pages")) {
            assert(value == (scenario == 924 ? 1U : 0U)); dma32_profile_logs |= 8U;
        } else if (!strcmp(s, "32 MiB probe provisional system PTE pages")) {
            assert(value == (scenario == 924 ? 0U : 1U)); dma32_profile_logs |= 16U;
        } else if (!strcmp(s, "32 MiB probe provisional local PTE pages")) {
            assert(value == 0U); dma32_profile_logs |= 32U;
        }
    }
#endif
#if GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT
    if (scenario == 430 && !strcmp(s, "camera repeat initial CSB head")) {
        assert(value == 1U);
        camera_repeat_initial_csb_head_logs++;
    }
    if (scenario == 430 && !strcmp(s, "camera repeat CSB head")) {
        static const uint32_t expected_heads[] = {3U, 5U, 7U, 9U, 11U, 1U};
        assert(camera_repeat_csb_head_logs < sizeof(expected_heads) / sizeof(expected_heads[0]));
        assert(value == expected_heads[camera_repeat_csb_head_logs]);
        camera_repeat_csb_head_logs++;
    }
#endif
#if GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE
    if (!strcmp(s, "camera reused target next frame") && value == 7U && submit7_fault == 1U)
        inject_camera_submit7_before();
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_LRC_TRACE
    if (!strcmp(s, "camera CSB observed frame")) {
        if (value == 2U && (scenario == 222 || scenario == 223))
            inject_camera_lrc_fault(value);
        if (value == 2U && scenario == 224)
            camera_lrc_fault_enabled = 1U;
        if (value == 1U && scenario == 225)
            inject_camera_lrc_fault(value);
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
        if (value == 3U && scenario == 313)
            inject_camera_lrc_fault(value);
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
        if (value == 4U && scenario == 338)
            inject_camera_lrc_fault(value);
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
        if (value == 5U && scenario == 360)
            inject_camera_lrc_fault(value);
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
        if (value == 6U && scenario == 382)
            inject_camera_lrc_fault(value);
#endif
#endif
#endif
#endif
    }
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT
    if (scenario >= 219 && scenario <= 221) {
        if (!strcmp(s, "camera CSB timeout baseline head")) {
            assert(value == 1U); camera_timeout_fields |= 1U;
        }
        if (!strcmp(s, "camera CSB timeout sampled head")) {
            assert(value == (uint32_t)(scenario - 218));
            camera_timeout_fields |= 2U;
        }
        if (!strcmp(s, "camera CSB timeout head delta")) {
            assert(value == (uint32_t)(scenario - 219));
            camera_timeout_fields |= 4U;
        }
        if (!strcmp(s, "camera CSB timeout MI_MODE")) {
            assert(value == (scenario == 221 ? 0U : 0x200U));
            camera_timeout_fields |= 8U;
        }
        if (!strcmp(s, "camera CSB timeout event 1 low")) {
            assert(scenario >= 220 && value == ((2U << 15) | 1U));
            camera_timeout_fields |= 16U;
        }
        if (!strcmp(s, "camera CSB timeout event 2 high")) {
            assert(scenario == 221 && value == (2U << 15));
            camera_timeout_fields |= 32U;
        }
    }
#endif
    if (!strcmp(s, "archived request frame")) assert(value == submits - 1);
    if (!strcmp(s, "archived replay count"))
        assert(value == submits - TEST_FINITE_FRAMES - 1);
    if (!strcmp(s, "presented request frame"))
        assert(value == submits && frame_delays == submits);
    if (!strcmp(s, "CSB trace completed frame")) assert(value == (trace_pattern ? 0 : submits));
#if GPU_TEST_3D_RCS_CSB_TRACK
    if (!strcmp(s, "CSB trace completed frame") && value == 3)
        inject_exit_fault();
#endif
    if (!strcmp(s, "exit-checked request frame")) assert(value == submits);
    if (!strcmp(s, "CSB trace slot")) {
        assert(value == trace_slots % 12);
        trace_slots++;
    }
    if (!strcmp(s, "CSB trace low")) {
#if GPU_TEST_3D_RCS_CSB_TRACK
        const uint32_t *hwsp = (const uint32_t *)(uintptr_t)
            (0x40000000 + regs[0x2080 / 4] - 0x02000000);
        assert(value == hwsp[16 + (trace_low_words % 12) * 2]);
#else
        assert(value == (trace_pattern ? 0x12340000 + trace_low_words % 12 : UINT32_MAX));
#endif
        trace_low_words++;
    }
    if (!strcmp(s, "CSB trace high")) {
#if GPU_TEST_3D_RCS_CSB_TRACK
        const uint32_t *hwsp = (const uint32_t *)(uintptr_t)
            (0x40000000 + regs[0x2080 / 4] - 0x02000000);
        assert(value == hwsp[17 + (trace_high_words % 12) * 2]);
#else
        assert(value == (trace_pattern ? 0x56780000 + trace_high_words % 12 : UINT32_MAX));
#endif
        trace_high_words++;
    }
    if (strstr(s, "rotation compared pixels")) compared = value;
    if (strstr(s, "rotation mismatched pixels")) mismatches = value;
    if (strstr(s, "rotation VS capture bytes")) capture_bytes = value;
    if (strstr(s, "rotation matched vertices")) captured_vertices = value;
    if (strstr(s, "cube compared pixels")) compared = value;
    if (strstr(s, "cube expected covered pixels")) covered = value;
    if (strstr(s, "cube mismatched pixels")) mismatches = value;
    if (strstr(s, "cube VS capture result")) cube_capture_result = value;
    if (!strcmp(s, "high-resolution compared pixels")) compared = value;
    if (!strcmp(s, "high-resolution expected cube pixels")) covered = value;
    if (!strcmp(s, "high-resolution mismatched pixels")) mismatches = value;
    if (!strcmp(s, "high-resolution cube capture bytes")) capture_bytes = value;
    if (!strcmp(s, "high-resolution cube capture result")) cube_capture_result = value;
    if (strstr(s, "triangle compared pixels")) compared = value;
    if (strstr(s, "triangle expected covered pixels")) covered = value;
    if (strstr(s, "triangle mismatched pixels")) mismatches = value;
    if (strstr(s, "MSAA2 mismatched pixels")) mismatches = value;
    if (!strcmp(s, "MSAA2 first mismatch X") || !strcmp(s, "MSAA2 mismatch X"))
        msaa2_mismatch_positions++;
    if (!strcmp(s, "MSAA2 mismatch details logged"))
        msaa2_mismatch_details_logged = value;
    if (strstr(s, "triangle actual red pixels")) red_pixels = value;
    if (strstr(s, "triangle actual background pixels")) background_pixels = value;
    if (strstr(s, "triangle actual other pixels")) other_pixels = value;
    if (strstr(s, "VS capture matched vertices")) captured_vertices = value;
    if (strstr(s, "VS capture written bytes")) capture_bytes = value;
    if (strstr(s, "VS capture unexpected trailing writes")) capture_guards = value;
    if (strstr(s, "triangle RGB mismatched pixels")) rgb_mismatches = value;
    if (strstr(s, "triangle alpha-only mismatched pixels")) alpha_only_mismatches = value;
    if (counter_after && strstr(s, "counter high")) counter_high[counter_after - 1] = value;
    if (counter_after && strstr(s, "counter low")) counter_low[counter_after - 1] = value;
}
int i915_gpu_drv_lock(void) { depth++; return 0; }
#if GPU_TEST_3D_RCS_PRESENT
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API
static uint32_t tk3d_vertex_color_test_pixel(uint32_t x, uint32_t y);
#endif
static uint32_t display_pixels[I915_GPU_WIDTH * I915_GPU_HEIGHT];
#if I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST
static uint32_t mock_frame_text_pixel(uint32_t frame, uint32_t x, uint32_t y) {
    static const char *glyphs[] = {
        ".###.#...##..###.#.###..##...#.###.",
        "..#...##....#....#....#....#...###.",
        ".###.#...#....#...#...#...#...#####",
        "#####...#...#.....#.....##...#.###.",
        "...#...##..#.#.#..#.#####...#....#.",
        "######....####.....#....##...#.###.",
        "..##..#...#....####.#...##...#.###.",
        "#####....#...#...#...#....#....#...",
        ".###.#...##...#.###.#...##...#.###.",
        ".###.#...##...#.####....#...#..##..",
        "######....#....####.#....#....#....",
        "####.#...##...#####.#.#..#..#.#...#",
        ".###.#...##...##...#######...##...#",
        "#...###.###.#.##.#.##...##...##...#",
        "######....#....####.#....#....#####"
    };
    char text[16], reversed[10], c;
    uint32_t n = 0U, i, column, row, glyph;
    memset(text, ' ', sizeof(text));
    memcpy(text, "FRAME ", 6U);
    do {
        reversed[n++] = (char)('0' + frame % 10U);
        frame /= 10U;
    } while (frame != 0U);
    for (i = 0U; i < n; i++)
        text[6U + i] = reversed[n - 1U - i];
    column = (x - 24U) / 18U;
    row = (y - 16U) / 3U;
    if ((x - 24U) % 18U >= 15U || row >= 7U)
        return 0xFF000000U;
    c = text[column];
    if (c >= '0' && c <= '9')
        glyph = (uint32_t)(c - '0');
    else if (c == 'F') glyph = 10U;
    else if (c == 'R') glyph = 11U;
    else if (c == 'A') glyph = 12U;
    else if (c == 'M') glyph = 13U;
    else if (c == 'E') glyph = 14U;
    else return 0xFF000000U;
    return glyphs[glyph][row * 5U + (x - 24U) % 18U / 3U] == '#' ?
        0xFFFFFFFFU : 0xFF000000U;
}

static void mock_check_frame_text(uint32_t frame) {
    uint32_t x, y;
    for (y = 16U; y < 43U; y++)
        for (x = 24U; x < 312U; x++)
            assert(display_pixels[y * I915_GPU_WIDTH + x] ==
                mock_frame_text_pixel(frame, x, y));
}
#endif
uint32_t *i915_gpu_drv_framebuffer(void) {
    return scenario == 62 ? NULL : display_pixels;
}
void i915_gpu_drv_get_draw_area(struct i915_gpu_draw_area *area) {
    area->width = 1280;
    area->height = scenario == 61 ? 480 :
        I915_GPU_TEXTURE_1024_TEST && scenario != 926 ? 1080 : 720;
    area->stride = I915_GPU_STRIDE;
}
int i915_gpu_drv_start(void) {
    uint32_t x, y;
    assert(depth == 1 && submits == 1 && counter_after == 6);
#if GPU_TEST_3D_RCS_CUBE_ROTATE
    assert(!mismatches && capture_bytes == 2304 && captured_vertices == 144);
#elif GPU_TEST_3D_RCS_CUBE
    assert(!mismatches && capture_bytes == 288);
#else
    assert(!rgb_mismatches && !alpha_only_mismatches &&
        captured_vertices ==
#if GPU_TEST_3D_RCS_CAMERA_STREAM_API
            expected_stream_vertices
#else
            (I915_GPU_TEXTURE_MESH_TEST && scenario == 936 ? 3U :
            I915_GPU_TEXTURE_MESH_TEST && scenario == 937 ? 36U :
            I915_GPU_TEXTURE_MESH_TEST && scenario == 966 ? 8178U :
            I915_GPU_TEXTURE_MESH_TEST && scenario == 1060 ? 16371U :
            I915_GPU_TEXTURE_MESH_TEST && scenario == 1065 ? 36U :
            I915_GPU_TEXTURE_MESH_TEST && scenario == 1066 ? 42U :
            I915_GPU_TEXTURE_MESH_TEST && scenario == 1067 ? 42U :
            I915_GPU_TEXTURE_MESH_TEST && scenario == 1068 ? 6U :
            I915_GPU_TEXTURE_MESH_TEST && scenario == 1069 ? 6U :
            I915_GPU_TEXTURE_MESH_TEST && scenario == 1070 ? 6U :
            I915_GPU_TEXTURE_MESH_TEST && scenario == 1071 ? 18U :
            I915_GPU_TEXTURE_MESH_TEST && scenario == 1072 ? 42U :
            I915_GPU_TEXTURE_MESH_TEST && scenario == 1073 ? 42U :
            I915_GPU_TEXTURE_MESH_TEST && scenario == 1050 ? 7296U :
            I915_GPU_TEXTURE_MESH_TEST && scenario == 1042 ? 3648U :
            I915_GPU_TEXTURE_MESH_TEST && scenario == 991 ? 1824U :
            I915_GPU_TEXTURE_MESH_TEST && scenario == 969 ? 72U :
            I915_GPU_TEXTURE_MESH_TEST && scenario == 970 ? 114U :
            I915_GPU_TEXTURE_MESH_TEST && scenario == 972 ? 228U :
            I915_GPU_TEXTURE_MESH_TEST && scenario == 975 ? 456U :
            I915_GPU_TEXTURE_MESH_TEST && scenario == 983 ? 912U :
            I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST &&
                ((scenario >= 951 && scenario <= 958) ||
                 scenario == 960 || scenario == 961 || scenario == 963 ||
                 (scenario >= 980 && scenario <= 982) ||
                 (I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST &&
                  (scenario >= 1055 && scenario <= 1059))) ?
                (I915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST ? 9216U :
                 I915_GPU_TEXTURE_MESH_LARGE_TEST &&
                 I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST ? 12288U : 8178U) :
            I915_GPU_TEXTURE_MESH_TEST && (scenario == 934 ||
                (I915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST && scenario >= 938 && scenario <= 946) ||
                (I915_GPU_TEXTURE_MESH_REPEAT_TEST && scenario >= 950 && scenario <= 958) ||
                (I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST &&
                    (scenario == 960 || scenario == 961 || scenario == 963))) ? 12U :
            I915_GPU_TEXTURE_MESH_TEST && scenario >= 930 && scenario <= 934 ? 9U :
            I915_GPU_TEXTURE_DEPTH_TEST ? 6U :
            scenario == 184 || GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES ||
            (GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS && scenario >= 186 && scenario <= 188) ? SHAPE_VERTICES : GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_PAIR &&
            (scenario >= 81 && scenario <= 83) ? 6U : 3U)
#endif
            );
#endif
    for (y = 0; y < (I915_GPU_TEXTURE_1024_TEST ? 1080U : 720U); y++) {
        for (x = 0; x < I915_GPU_WIDTH; x++) {
#if GPU_TEST_3D_RCS_TRIANGLE_MSAA2
            uint32_t expected = x < 1280 ? 0xFF111010U : 0;
#else
            uint32_t expected = x < 1280 ? 0xFF101010U : 0;
#endif
            if (x >= (I915_GPU_TEXTURE_1024_TEST ? 128U : 384U) &&
                x < (I915_GPU_TEXTURE_1024_TEST ? 1152U : 896U) &&
                y >= (I915_GPU_TEXTURE_1024_TEST ? 28U : 104U) &&
                y < (I915_GPU_TEXTURE_1024_TEST ? 1052U : 616U)) {
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_512 || GPU_TEST_3D_RCS_TRIANGLE_MSAA2
                uint32_t sx = x - (I915_GPU_TEXTURE_1024_TEST ? 128U : 384U);
                uint32_t sy = y - (I915_GPU_TEXTURE_1024_TEST ? 28U : 104U);
#else
                uint32_t sx = (x - 384) / 8, sy = (y - 104) / 8;
#endif
#if GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME
                expected = tk3d_vertex_color_test_pixel(sx, sy);
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2
                if (sx >= 64U && sy >= 64U && sx + sy <= 510U)
                    expected = 0xFFFF0000U;
                else if (sx >= 64U && sy >= 64U && sx + sy == 511U)
                    expected = 0xFF880808U;
#elif GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API
#if GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS
                sx /= 2U;
                sy /= 2U;
#endif
#if GPU_TEST_3D_RCS_RUNTIME_CUBE_ROTATE
                if (scenario == 184) { sx /= 2U; sy /= 2U; }
#endif
                expected = tk3d_vertex_color_test_pixel(sx, sy);
#elif GPU_TEST_3D_RCS_CUBE
                int dx = (int)(2 * sx + 1) - 64, dy = (int)(2 * sy + 1) - 64;
                if (dx < 0) dx = -dx;
                if (dy < 0) dy = -dy;
                if (dx < 32 && 2 * dy + dx < 64)
#else
                if (sx >= 8 && sy >= 8 && sx + sy < 63)
#endif
#if !GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API && !GPU_TEST_3D_RCS_TRIANGLE_MSAA2
                    expected = 0xFFFF0000U;
#endif
#if GPU_TEST_3D_RCS_CUBE_COLORS && !GPU_TEST_3D_RCS_CUBE_ROTATE
                expected = mock_cube_pixel(
                    (x - 384) / TEST_DISPLAY_SCALE, (y - 104) / TEST_DISPLAY_SCALE);
#endif
#if GPU_TEST_3D_RCS_CUBE_ROTATE
#if GPU_TEST_3D_CUBE_ROTATE_HIRES
                expected = mock_rotation_pixel((x - 384) / 2, (y - 104) / 2);
#else
                expected = mock_rotation_pixel(sx, sy);
#endif
#endif
            }
#if GPU_TEST_3D_RCS_CAMERA_FRAME_API
            if ((scenario >= 420 && scenario <= 425) || (scenario >= 430 && scenario <= 432) ||
                (scenario >= 440 && scenario <= 443) || (scenario >= 450 && scenario <= 480) ||
                (scenario >= 484 && scenario <= 490) ||
                scenario == 491 || scenario == 492 ||
                scenario == 493 || scenario == 494 || scenario == 495 ||
                scenario == 496 || scenario == 497 || scenario == 498)
                expected = x < 1280U ? 0xFF000000U : 0U;
#endif
#if I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST
            if (x >= 24U && x < 312U && y >= 16U && y < 43U)
                expected = mock_frame_text_pixel(1U, x, y);
#endif
            assert(display_pixels[y * I915_GPU_WIDTH + x] == expected);
        }
    }
    hdmi_starts++;
    if (scenario == 59) return -5;
    gpu_display_started = 1;
    return 0;
}
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY
void i915_gpu_drv_get_status(struct i915_gpu_status *status) {
    memset(status, 0, sizeof(*status));
    camera_boundary_status_reads++;
    status->display_started = 1U;
    status->front_buffer = scenario == 205 ? 2U :
        scenario == 208 && camera_boundary_status_reads == 2U ? 1U : 0U;
    status->plane_surface = GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_ISOLATION ?
        (status->front_buffer == 1U ? 0x01800000U : 0x01000000U) :
        (status->front_buffer == 1U ? 0x300000U : 0U);
    status->plane_surface_live = status->plane_surface ^ (scenario == 201 ? 4096U : 0U);
    status->plane_control = 1U << 31;
    status->frame_count = 100U + (scenario == 202 ? 0U : camera_boundary_waits);
    status->ring_fault = scenario == 204 ? 1U : 0U;
}
#endif
int i915_gpu_drv_wait_vblank(uint32_t timeout) {
    assert(timeout == 100 && hdmi_starts == 1 && gpu_display_started);
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY
    if (camera_boundary_status_reads == 2U * camera_boundary_waits + 1U) {
        camera_boundary_waits++;
        inject_camera_boundary_between();
        return scenario == 203 ? -2 : 0;
    }
#endif
    hdmi_vblanks++;
#if GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS
    if (scenario == 109 && hdmi_vblanks == TEST_REQUESTS + 1) return -2;
#endif
    return (GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS && scenario == 188 && hdmi_vblanks == 2) ||
        (scenario == 982 && clear_presents == 1U) ||
        scenario == 60 || (scenario == 85 && hdmi_vblanks == 3) ||
        (scenario == 87 && hdmi_vblanks == 4) || (scenario == 67 && hdmi_vblanks == 2) ||
        (scenario == 71 && hdmi_vblanks == 41) ? -2 : 0;
}
int i915_gpu_drv_present(void) {
    uint32_t x, y;
    assert(depth == 1);
#if I915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST
    if (submits >= 2U && hdmi_vblanks == submits - 1U) {
#if I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST
        mock_check_frame_text(submits);
#endif
        for (y = 0; y < 1024U; y++)
            for (x = 0; x < 1024U; x++)
#if I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST
                if (y >= 15U || x >= 184U)
#endif
                assert(display_pixels[(28U + y) * I915_GPU_WIDTH + 128U + x] ==
                    tk3d_vertex_color_test_pixel(x, y));
        return 0;
    }
    assert(submits == (I915_GPU_TEXTURE_MESH_FRAME_LIMIT ?
        I915_GPU_TEXTURE_MESH_FRAME_LIMIT : I915_GPU_TEXTURE_MESH_REPEAT_TEST ? 8U : 2U) &&
        hdmi_vblanks == submits && clear_delays == 2U);
    for (y = 0; y < 1080U; y++)
        for (x = 0; x < 1280U; x++)
            assert(display_pixels[y * I915_GPU_WIDTH + x] == 0xFF000000U);
    clear_presents++;
    return scenario == 981 ? -5 : 0;
#endif
#if GPU_TEST_3D_RCS_CAMERA_STREAM_API
    {
    int black = display_pixels[104U * I915_GPU_WIDTH + 384U] == 0xFF000000U;
    for (y = 0; y < 512U; y++)
        for (x = 0; x < 512U; x++) {
            uint32_t value = display_pixels[(104U + y) * I915_GPU_WIDTH + 384U + x];
            assert(value == (black ? 0xFF000000U : tk3d_vertex_color_test_pixel(x, y)));
        }
    if (black)
        clear_presents++;
    return 0;
    }
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS
    if (playback_presents < 2U) {
        uint32_t pose = playback_presents + 1U;
        assert(submits == 1 && playback_delays == pose && hdmi_vblanks == pose);
        for (y = 0; y < 512; y++)
            for (x = 0; x < 512; x++)
                assert(display_pixels[(104U + y) * I915_GPU_WIDTH + 384U + x] ==
                    tk3d_vertex_color_test_pixel((pose % 2U) * 256U + x / 2U,
                        (pose / 2U) * 256U + y / 2U));
        playback_presents++;
        return scenario == 187 ? -2 : 0;
    }
#endif
#if GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES
#if GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES
    if (hdmi_vblanks == 1
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
        || (hdmi_vblanks == 2 && submits == 3)
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
        || (hdmi_vblanks == 3 && submits == 4)
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
        || (hdmi_vblanks == 4 && submits == 5)
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
        || (hdmi_vblanks == 5 && submits == 6)
#if GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE
        || (hdmi_vblanks == 7 && submits == 7)
#endif
#endif
#endif
#endif
#endif
        ) {
#endif
    assert((submits == 2 && hdmi_vblanks == 1 && clear_delays == 1)
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
        || (submits == 3 && hdmi_vblanks == 2 && clear_delays == 2)
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
        || (submits == 4 && hdmi_vblanks == 3 && clear_delays == 3)
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
        || (submits == 5 && hdmi_vblanks == 4 && clear_delays == 4)
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
        || (submits == 6 && hdmi_vblanks == 5 && clear_delays == 5)
#if GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE
        || (submits == 7 && hdmi_vblanks == 7 && clear_delays == 6)
#endif
#endif
#endif
#endif
#endif
        );
    for (y = 0; y < 512; y++)
        for (x = 0; x < 512; x++)
            assert(display_pixels[(104U + y) * I915_GPU_WIDTH + 384U + x] ==
                tk3d_vertex_color_test_pixel(x, y));
    return 0;
#if GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES
    }
#endif
#endif
#if GPU_TEST_3D_RCS_RUNTIME_CUBE_ROTATE
    if (scenario == 184) {
        static const uint32_t sequence[] = {0, 1, 2, 1};
        uint32_t pose = sequence[playback_delays % 4U];
        assert(submits == 1 && playback_delays == playback_presents + 1U);
        for (y = 0; y < 512; y++)
            for (x = 0; x < 512; x++)
                assert(display_pixels[(104U + y) * I915_GPU_WIDTH + 384U + x] ==
                    tk3d_vertex_color_test_pixel((pose % 2U) * 256U + x / 2U,
                        (pose / 2U) * 256U + y / 2U));
        playback_presents++;
        return 0;
    }
#endif
#if GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS
    if (frame_delays < TEST_REQUESTS) {
        assert(submits == frame_displays + 2 && frame_passes == submits - 1);
        for (y = 0; y < 720; y++)
            for (x = 0; x < 1280; x++) {
                uint32_t expected = 0xFF101010;
                if (x >= 384 && x < 896 && y >= 104 && y < 616)
                    expected = mock_rotation_pixel(
                        ((submits - 1) % TEST_FINITE_FRAMES) * TEST_TARGET_WIDTH +
                        (x - 384) / TEST_DISPLAY_SCALE, (y - 104) / TEST_DISPLAY_SCALE);
                assert(display_pixels[y * I915_GPU_WIDTH + x] == expected);
            }
        frame_displays++;
        if (scenario == 225 && submits == 24) return -2;
        if (scenario == 274 && submits == 31) return -2;
        if ((scenario == 244 || scenario == 254) && submits == TEST_REPLAY_FAULT_FRAME)
            return -2;
        if (scenario == 107 && submits == TEST_FINITE_FRAMES) return -2;
        return scenario == 101 && submits == 4 ? -2 : 0;
    }
    assert(submits == TEST_REQUESTS && frame_delays == TEST_REQUESTS);
    if (scenario == 108) return -2;
#elif GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS
    if (submits == 2 && hdmi_vblanks == 2) {
        assert(second_passes == 1 && clear_delays == 1 && clear_passes == 1);
        for (y = 0; y < 720; y++)
            for (x = 0; x < 1280; x++) {
                uint32_t expected = 0xFF101010;
                if (x >= 384 && x < 896 && y >= 104 && y < 616)
                    expected = mock_cube_pixel(63 - (x - 384) / 8, (y - 104) / 8);
                assert(display_pixels[y * I915_GPU_WIDTH + x] == expected);
            }
        second_displays++;
        return scenario == 84 ? -2 : 0;
    }
    assert(clear_delays == submits && hdmi_vblanks == submits * 2 - 1);
#elif GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES
#if GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE
    if (submits == 7U)
        assert(clear_delays == 7U && hdmi_vblanks == 8U);
    else
#endif
    assert(submits == (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX ? 6U :
        GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE ? 5U :
        GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR ? 4U :
        GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE ? 3U : 2U) &&
        clear_delays == submits && hdmi_vblanks == submits);
#else
    assert(submits == 1);
#if GPU_TEST_3D_RCS_CUBE_ROTATE
    if (playback_delays < 40) {
        assert(playback_delays == playback_presents + 1);
        for (y = 0; y < 720; y++)
            for (x = 0; x < 1280; x++) {
                uint32_t expected = 0xFF101010;
                if (x >= 384 && x < 896 && y >= 104 && y < 616)
#if GPU_TEST_3D_CUBE_ROTATE_HIRES
                    expected = mock_rotation_pixel(
                        (playback_delays % 8) % 4 * 256 + (x - 384) / 2,
                        (playback_delays % 8) / 4 * 256 + (y - 104) / 2);
#else
                    expected = mock_rotation_pixel(
                        (playback_delays % 8) * 64 + (x - 384) / 8, (y - 104) / 8);
#endif
                assert(display_pixels[y * I915_GPU_WIDTH + x] == expected);
            }
        playback_presents++;
        if (scenario == 69) clock_ms += 30;
        return scenario == 66 ? -2 : 0;
    }
    assert(playback_delays == 40 && playback_presents == 39);
    assert(clock_ms - playback_clock_start == 5000);
#elif GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS
    assert(playback_delays == 3 && playback_presents == 2 && hdmi_vblanks == 3);
#else
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR >= 2 && GPU_TEST_3D_RCS_TRIANGLE_COLOR <= 8
    assert(clear_delays == (scenario == 60 ? 0U : 1U) && hdmi_vblanks == 1);
#else
    assert(clear_delays == 1 && hdmi_vblanks == 1);
#endif
#endif
#endif
    for (y = 0; y < 720; y++)
        for (x = 0; x < 1280; x++)
            assert(display_pixels[y * I915_GPU_WIDTH + x] == 0xFF000000);
    clear_presents++;
    return scenario == 66 || scenario == 70 || (scenario == 86 && submits == 2) ? -2 : 0;
}
#endif
void i915_gpu_drv_unlock(void) { assert(depth > 0); depth--; }
uint64_t i915_gpu_drv_get_generation(void) {
#if GPU_TEST_3D_RCS_CAMERA_STREAM_API
    if (stream_generation_changed) return 8;
#endif
    return scenario == 150 && exit_fault_active ? 8 : 7;
}
int i915_gpu_drv_register_lifecycle_guard(
    int (*fn)(enum i915_gpu_lifecycle_operation)) {
    guard = fn;
    return 0;
}
int i915_gpu_drv_check_lifecycle(enum i915_gpu_lifecycle_operation op) {
    assert(guard);
    return guard(op);
}
static uint32_t gpu_test_read_reg(const void *device, uint32_t offset) {
    assert(device == &gpu_device && offset < sizeof(regs) && !(offset & 3));
#if I915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST
    if (offset == GPU_TEST_REG_GEN12_RING_FAULT &&
        ((scenario == 943 && submits == 2U) ||
         (scenario == 946 && submits == 1U && hdmi_vblanks == 1U) ||
         (I915_GPU_TEXTURE_MESH_REPEAT_TEST && scenario == 956 && submits == 3U) ||
         (I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST && scenario == 961 && submits == 515U)))
        return 1U;
#endif
#if GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE
    if (submit7_fault == 4U && submits == 7U && offset == GPU_TEST_REG_GEN12_RING_FAULT)
        return 1U;
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
    if (scenario == 339 && submits == 4U && offset == 0xCEC4U)
        return 1U;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
    if (scenario == 359 && submits == 5U && offset == 0xCEC4U)
        return 1U;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
    if (scenario == 381 && submits == 6U && offset == 0xCEC4U)
        return 1U;
#endif
#endif
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_LRC_TRACE
    if (camera_lrc_fault_enabled && offset == 0x229CU &&
        ++camera_lrc_mode_reads == 2U)
        inject_camera_lrc_fault(2U);
#endif
#if GPU_TEST_3D_RCS_CSB_TRACK
    if (exit_fault_active) {
        if (scenario == 156 && offset == 0x209C) return 0;
        if (scenario == 157 && offset == 0xCEC4) return 1;
        if (scenario == 158 && offset == 0x229C) return UINT32_MAX;
        if (scenario == 159 && offset == 0x130044) return 0;
    }
#endif
#if GPU_TEST_3D_RCS_CSB_TRACE
    if (offset == 0x23A0) {
        if (scenario == 130 || (scenario == 131 && submits == 3)) return UINT32_MAX;
        if (submits == 3) {
            uint32_t *hwsp = (uint32_t *)(uintptr_t)
                (0x40000000 + regs[0x2080 / 4] - 0x02000000);
            trace_reads++;
            if (scenario == 132) return regs[offset / 4] ^ (trace_reads & 1);
            if (scenario == 133 && trace_reads == 1) hwsp[16] ^= 1;
            if (scenario == 134) hwsp[47] = 12;
        }
    }
#endif
#if GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS
    if (submits > 1 && offset == 0x209C && scenario == 105 && submits == 3) return 0;
#elif GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS
    if (submits == 1 && offset == 0x209C && scenario == 73) return 0;
    if (submits == 1 && offset == 0x209C && scenario == 92) return UINT32_MAX;
    if (submits == 1 && offset == 0x229C && scenario == 90) return 0;
    if (submits == 1 && offset == 0xCEC4 && scenario == 91) return 1;
    if (submits == 1 && offset == 0x2234 && scenario == 74) return UINT32_MAX;
#endif
#if GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES
    if (submits == 1 && offset == 0x209C && scenario == 187 &&
        (!GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_CSB || hdmi_held)) return 0;
#endif
    if (scenario == 8 && ggtt_written &&
        offset >= 0x800000U + I915_GPU_RCS_APERTURE_OFFSET / 4096U * 8U &&
        offset < 0x800000U + I915_GPU_RCS_APERTURE_OFFSET / 4096U * 8U + 0x4000U)
        return regs[offset / 4] ^ 2U;
    if (scenario == 9 && flush_written && offset == 0x101008)
        return UINT32_MAX;
    if (scenario == 7 && submits && offset == 0x130044) return 0;
    if (scenario == 46 && offset == 0x400C) return UINT32_MAX;
    if (offset >= 0x2310 && offset <= 0x2324) {
        if (scenario == 47 || (scenario == 48 && submits)) return UINT32_MAX;
        if (scenario == 50 && offset == 0x2314) return counter_reads++;
    }
    return regs[offset / 4];
}
static uint64_t ggtt_address(uint32_t address) {
    uint32_t index = 0x800000U / 4U + (address / 4096U) * 2U;
    uint64_t pte = ((uint64_t)regs[index + 1U] << 32) | regs[index];
    assert(pte & 1);
    return (pte & 0x0000007FFFFFf000ULL) + (address & 4095U);
}
static uint32_t *dma_pointer(uint64_t physical) {
    assert(physical >= I915_GPU_ENGINE_ACRN_DMA_BASE &&
           physical < I915_GPU_ENGINE_ACRN_DMA_END);
    if (scenario == 411)
        return (uint32_t *)(uintptr_t)(physical + 0x40000000ULL);
    return (uint32_t *)(uintptr_t)physical;
}
static uint64_t ppgtt_address(uint64_t table, uint32_t address) {
    static const unsigned shifts[] = {39, 30, 21, 12};
    unsigned i;
    for (i = 0; i < 4; i++) {
        uint64_t pte = ((uint64_t *)dma_pointer(table))[
            ((uint64_t)address >> shifts[i]) & 511U];
        assert(pte & 1);
        table = pte & 0x0000007FFFFFf000ULL;
    }
    return table + (address & 4095U);
}
#if GPU_TEST_3D_RCS_TRIANGLE
static void emulate_triangle(uint32_t *batch, uint64_t pml4);
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT
static void check_shadow_context_pages(void);
#endif
#if GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS
static void emulate_second(void);
static void remember_first(void);
#endif
static void emulate_store(void) {
    uint32_t *state, *ring, *batch;
    uint64_t pml4;
#if GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS
    if (submits >= 2) {
        emulate_second();
        return;
    }
#endif
    assert(regs[0x2514 / 4] ==
        (I915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST && submits >= 2U ? 2U :
        (GPU_TEST_3D_RCS_CAMERA_STREAM_API && submits >= 2U) ||
            (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX && submits >= 6) ? 3U :
            GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE && submits >= 3 ?
            2U : GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES ? submits : 1U) << 5);
    assert((regs[0x2510 / 4] & 0xFFFU) == 0x11DU);
    assert(regs[0x2518 / 4] == 0 && regs[0x251C / 4] == 0);
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT
    if (submits == 2U && !GPU_TEST_3D_RCS_CAMERA_STREAM_API) check_shadow_context_pages();
#endif
    state = dma_pointer(ggtt_address(regs[0x2510 / 4] & ~4095U) + 4096U);
    assert((state[3] == 0x00090009 && state[5] == 0 && state[7] == 32)
#if I915_GPU_TEXTURE_MESH_REPEAT_TEST
        || (submits >= 3U && state[3] == 0xFFFF0008U &&
            state[5] == (((submits - 2U) * 32U) % (4U * 4096U) |
                (((submits - 2U) / 512U * 0x00200000U) & 0xFFE00000U)) &&
            state[7] == ((submits - 1U) * 32U) % (4U * 4096U))
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
        || (submits == 3U && state[3] == 0xFFFF0008U &&
            state[5] == 32U && state[7] == 112U)
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
        || (submits == 4U && state[3] == 0xFFFF0008U &&
            state[5] == 112U && state[7] == 192U)
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
        || (submits == 5U && state[3] == 0xFFFF0008U &&
            state[5] == 192U && state[7] == 272U)
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
        || (submits == 6U && state[3] == 0x00090009U &&
            state[5] == 0U && state[7] == 80U)
#if GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE
        || (GPU_TEST_3D_RCS_CAMERA_STREAM_API && submits == 2U &&
            state[3] == 0x00090009U && state[5] == camera_repeat_previous_tail() &&
            state[7] == camera_repeat_tail())
        || (GPU_TEST_3D_RCS_CAMERA_STREAM_API && submits > 2U &&
            state[3] == 0xFFFF0008U && state[5] == camera_repeat_previous_tail() &&
            state[7] == camera_repeat_tail())
        || (submits >= 7U && state[3] == 0xFFFF0008U &&
            state[5] == camera_repeat_previous_tail() &&
            state[7] == camera_repeat_tail())
#endif
#endif
#endif
#endif
#endif
        );
    assert(state[11] == 0x3001);
    ring = dma_pointer(ggtt_address(state[9]));
    if ((!GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX || submits < 6U) &&
        (!GPU_TEST_3D_RCS_CAMERA_STREAM_API || submits < 2U))
        assert(ring[0] == 0x18800101 && ring[2] == 0);
    pml4 = ((uint64_t)state[49] << 32) | state[51];
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
    if (submits == 3U && !GPU_TEST_3D_RCS_CAMERA_STREAM_API) {
        unsigned word;
        uint32_t *capture_counter = dma_pointer(ppgtt_address(pml4, ring[10]));
        assert(ring[8] == 0x7A000004U &&
            (ring[9] & ((1U << 7) | (1U << 12) | (1U << 14) |
                (1U << 20) | (1U << 28))) ==
                ((1U << 7) | (1U << 12) | (1U << 14) | (1U << 20) | (1U << 28)) &&
            ring[11] == 0U && ring[12] == UINT32_MAX && ring[13] == 0U &&
            *capture_counter == UINT32_MAX && ring[14] == ring[0] &&
            ring[16] == ring[2] && ring[22] == ring[8] &&
            ring[23] == ring[9] && ring[25] == 0U &&
            ring[26] == 3U && ring[27] == 0U);
        for (word = 3U; word < 8U; word++)
            assert(ring[14U + word] == ring[word]);
        assert(*dma_pointer(ppgtt_address(pml4, ring[24])) == 0U);
    }
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
    if (submits == 4U && !GPU_TEST_3D_RCS_CAMERA_STREAM_API) {
        uint32_t *capture_counter = dma_pointer(ppgtt_address(pml4, ring[30]));
        assert(ring[28] == ring[8] && ring[29] == ring[9] &&
            ring[31] == 0U && ring[32] == UINT32_MAX && ring[33] == 0U &&
            *capture_counter == UINT32_MAX && ring[34] == ring[14] &&
            ring[36] == 0U && ring[42] == ring[22] && ring[43] == ring[23] &&
            ring[45] == 0U && ring[46] == 4U && ring[47] == 0U &&
            *dma_pointer(ppgtt_address(pml4, ring[44])) == 0U);
    }
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
    if (submits == 5U && !GPU_TEST_3D_RCS_CAMERA_STREAM_API) {
        uint32_t *capture_counter = dma_pointer(ppgtt_address(pml4, ring[50]));
        assert(ring[48] == ring[8] && ring[49] == ring[9] &&
            ring[51] == 0U && ring[52] == UINT32_MAX && ring[53] == 0U &&
            *capture_counter == UINT32_MAX && ring[54] == ring[14] &&
            ring[56] == 0U && ring[62] == ring[22] && ring[63] == ring[23] &&
            ring[65] == 0U && ring[66] == 5U && ring[67] == 0U &&
            *dma_pointer(ppgtt_address(pml4, ring[64])) == 0U);
    }
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
    if (submits == 6U && !GPU_TEST_3D_RCS_CAMERA_STREAM_API) {
        uint32_t *capture_counter = dma_pointer(ppgtt_address(pml4, ring[2]));
        assert(ring[0] == 0x7A000004U && ring[3] == 0U &&
            ring[4] == UINT32_MAX && ring[5] == 0U && *capture_counter == UINT32_MAX &&
            ring[6] == 0x18800101U && ring[8] == 0U &&
            ring[14] == 0x7A000004U && ring[17] == 0U &&
            ring[18] == 6U && ring[19] == 0U &&
            *dma_pointer(ppgtt_address(pml4, ring[16])) == 0U);
    }
#if GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE
    if (submits >= 7U || (GPU_TEST_3D_RCS_CAMERA_STREAM_API && submits >= 2U)) {
        uint32_t base = camera_repeat_previous_tail() / sizeof(uint32_t);
        uint32_t words = 4U * 4096U / sizeof(uint32_t);
        assert(ring[base] == 0x7A000004U && ring[(base + 6U) % words] == 0x18800101U &&
            ring[(base + 14U) % words] == 0x7A000004U &&
            ring[(base + 18U) % words] == submits &&
            *dma_pointer(ppgtt_address(pml4, ring[(base + 2U) % words])) == UINT32_MAX &&
            *dma_pointer(ppgtt_address(pml4, ring[(base + 16U) % words])) == 0U);
    }
#endif
#endif
#endif
#endif
#endif
    batch = dma_pointer(ppgtt_address(pml4,
#if GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE
        (submits >= 7U || (GPU_TEST_3D_RCS_CAMERA_STREAM_API && submits >= 2U)) ?
            ring[(camera_repeat_previous_tail() / sizeof(uint32_t) + 7U) %
            (4U * 4096U / sizeof(uint32_t))] :
#endif
        GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX && submits == 6U ?
            ring[7] :
        GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE && submits == 5U ?
            ring[55] :
        GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR && submits == 4U ?
            ring[35] :
        GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE && submits == 3U ?
            ring[15] :
        I915_GPU_TEXTURE_MESH_REPEAT_TEST && submits >= 3U ?
            ring[((submits - 2U) * 8U) % 4096U + 1U] : ring[1]));
#if GPU_TEST_3D_RCS_TRIANGLE
    emulate_triangle(batch, pml4);
#if I915_GPU_TEXTURE_MESH_REPEAT_TEST
    if (submits >= 2U) {
        state[3] = 0xFFFF0008U;
        state[5] = state[7] | (((submits - 1U) / 512U * 0x00200000U) & 0xFFE00000U);
        if (scenario == 952 && submits == 2U) state[5] ^= 8U;
        if (scenario == 963 && submits == 513U) state[5] ^= 0x00600000U;
    }
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
    state[3] = 0xFFFF0008U;
    state[5] = state[7];
#if GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE
    if (submits >= 7U)
        inject_camera_submit7_after(state);
#endif
#endif
#else
    assert(batch[0] == 0x10000002 && batch[2] == 0);
    assert(batch[3] == 0x33444352 && batch[4] == 0x0A000000);
    assert(regs[0x23A0 / 4] == 0xFFFF0B0B);
    assert(dma_pointer(ggtt_address(regs[0x2080 / 4]))[
        I915_GPU_ENGINE_CSB_WRITE_OFFSET / 4] == 11);
    if (scenario == 0 || scenario == 2)
        *dma_pointer(ppgtt_address(pml4, batch[1])) =
            scenario == 0 ? batch[3] : 0xBAD;
#endif
}
static void gpu_test_write_reg(const void *device, uint32_t offset, uint32_t value) {
    assert(device == &gpu_device && offset < sizeof(regs) && !(offset & 3));
#if GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS
    if (submits >= 1)
        assert(offset == 0x2030 || (offset >= 0x2510 && offset <= 0x251C) || offset == 0x2550);
    if (submits >= 2) assert(offset != 0x2030);
#endif
    writes++;
    regs[offset / 4] = value;
    if (offset >= 0x800000U + I915_GPU_RCS_APERTURE_OFFSET / 4096U * 8U &&
        offset < 0x800000U + I915_GPU_RCS_APERTURE_OFFSET / 4096U * 8U + 0x4000U)
        ggtt_written = 1;
    if (offset == 0xA188 || offset == 0xA278) {
        uint32_t ack = offset == 0xA188 ? 0x130044 : 0xD84;
        regs[offset / 4] = value & 1U;
        regs[ack / 4] = scenario == 13 ? 0 : value & 1U;
    }
    if (offset == 0x20D0) {
        assert(os_maps == 1 && os_translates == I915_GPU_DMA_PAGES);
        regs[offset / 4] = value & 1U ? 3 : 0;
    }
    if (offset == 0x941C) regs[offset / 4] = 0;
    if (offset == 0x101008) flush_written = 1;
    if (offset == 0xCED8) {
        tlb_written = 1;
        if (scenario != 10) regs[offset / 4] = 0;
    }
    if (offset == 0xCEEC) regs[offset / 4] = 0;
    if (offset == 0x209C) regs[offset / 4] = 0x200;
    if (offset == 0x229C) regs[offset / 4] = scenario == 11 ? 0 : value & 0xFFFF;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_CSB
    if (offset == 0x23A0 && scenario == 194)
        dma_pointer(ggtt_address(regs[0x2080 / 4]))[
            I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4] = 0U;
#endif
    if (offset == 0x2550) {
#if GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS
        assert(value == 1 && submits < TEST_REQUESTS && ggtt_written && flush_written && tlb_written);
#elif I915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST
        assert(value == 1 && submits < (I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST ?
            (scenario == 960 ? 1027U : 515U) :
            I915_GPU_TEXTURE_MESH_REPEAT_TEST ? 8U : 2U) &&
            ggtt_written && flush_written && tlb_written);
#elif GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS || GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES
        assert(value == 1 &&
            submits < (GPU_TEST_3D_RCS_CAMERA_FRAME_API &&
                ((scenario >= 420 && scenario <= 425) || (scenario >= 430 && scenario <= 432) ||
                 (scenario >= 440 && scenario <= 443) || (scenario >= 450 && scenario <= 472)) ?
                scenario == 430 ? 200U : 100U :
                GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE ? 17U :
                GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX ? 6U :
                GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE ? 5U :
                GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR ? 4U :
                GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE ? 3U : 2U) &&
            ggtt_written && flush_written && tlb_written);
#else
        assert(value == 1 && submits == 0 && ggtt_written && flush_written && tlb_written);
#endif
#if GPU_TEST_3D_RCS_CSB_TRACK
        check_bound_submit();
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BIND
        if ((!GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE || submits < 6U) &&
            (!GPU_TEST_3D_RCS_CAMERA_STREAM_API || submits == 0U))
            check_camera_bound_submit();
#endif
        submits++;
        emulate_store();
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_CSB || I915_GPU_TEXTURE_MESH_REPEAT_TEST
        {
            uint32_t *hwsp = dma_pointer(ggtt_address(regs[0x2080 / 4]));
            uint32_t enter = (hwsp[I915_GPU_ENGINE_CSB_WRITE_OFFSET / 4] + 1U) % 12U;
            uint32_t leave = (enter + 1U) % 12U;
            uint32_t context = regs[0x2514 / 4] >> 5;
            hwsp[I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4 + enter * 2U] =
                (context << 15) | 1U;
            hwsp[I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4 + enter * 2U + 1U] = 0x03FF8000U;
            hwsp[I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4 + leave * 2U] = 0x03FF8000U;
            hwsp[I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4 + leave * 2U + 1U] = context << 15;
#if I915_GPU_TEXTURE_MESH_REPEAT_TEST
            if ((scenario == 951 && submits == 2U) || (scenario == 958 && submits == 7U))
                hwsp[I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4 + leave * 2U + 1U] ^= 0x8000U;
#endif
            if ((scenario == 190 && submits == 1) || (scenario == 191 && submits == 2))
                hwsp[I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4 + leave * 2U + 1U] ^= 0x8000U;
#if GPU_TEST_3D_RCS_CAMERA_STREAM_API
            if ((scenario == 403 || scenario == 410) && submits == 2U)
                hwsp[I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4 + leave * 2U + 1U] ^= 0x8000U;
#endif
            if (!(scenario == 192 && submits == 2))
                hwsp[I915_GPU_ENGINE_CSB_WRITE_OFFSET / 4] = leave;
#if GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE
            if (submits == 7U && submit7_fault == 3U)
                hwsp[I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4 + leave * 2U + 1U] ^= 0x8000U;
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT
            if (submits == 2U && scenario == 219)
                hwsp[I915_GPU_ENGINE_CSB_WRITE_OFFSET / 4] = (enter + 11U) % 12U;
            if (submits == 2U && scenario == 220)
                hwsp[I915_GPU_ENGINE_CSB_WRITE_OFFSET / 4] = enter;
            if (submits == 2U && scenario == 221)
                regs[0x209C / 4] = 0U;
#endif
            if (scenario == 193 && submits == 2)
                hwsp[I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4] ^= 1U;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
            if (scenario == 312 && submits == 3U)
                hwsp[I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4 + leave * 2U + 1U] ^= 0x8000U;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
            if (scenario == 333 && submits == 4U)
                hwsp[I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4 + leave * 2U + 1U] ^= 0x8000U;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
            if (scenario == 356 && submits == 5U)
                hwsp[I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4 + leave * 2U + 1U] ^= 0x8000U;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
            if (scenario == 378 && submits == 6U)
                hwsp[I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4 + leave * 2U + 1U] ^= 0x8000U;
#endif
#endif
#endif
#endif
        }
#endif
#if GPU_TEST_3D_RCS_CSB_TRACK
        emulate_csb_events();
#endif
    }
}
static int tk_get_tim(SYSTIM *time) {
    if (submits == 3 && event_waits && scenario == 165) return -1;
    if ((scenario == 93 && submits == 1) || (scenario == 94 && submits == 2)) return -1;
    if (scenario == 72 && hdmi_held) return -1;
#if GPU_TEST_3D_RCS_CUBE_ROTATE
    if (hdmi_held && !playback_clock_reads++) playback_clock_start = clock_ms;
#else
    (void)playback_clock_start;
    (void)playback_clock_reads;
#endif
    if ((scenario == 3 && (regs[0x229C / 4] & 8)) ||
        (scenario == 4 && submits)) return -1;
    time->lo = scenario == 166 || scenario == 224 ? 0 : clock_ms;
    return 0;
}
static int tk_dly_tsk(int ms) {
#if I915_GPU_TEXTURE_MESH_REPEAT_TEST
    if (ms == 1000 && submits >= 3U) {
        assert(hdmi_vblanks == submits && !clear_presents);
        if (I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST && scenario == 960 && submits == 1027U)
            return -1;
        clock_ms += 1000U;
        return 0;
    }
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS
    if (ms == 2000) {
        assert(submits == 1 && hdmi_vblanks == playback_delays + 1U &&
            playback_presents == playback_delays);
        playback_delays++;
        if (scenario == 186 && playback_delays == 2U)
            return -1;
        return 0;
    }
#endif
#if GPU_TEST_3D_RCS_RUNTIME_CUBE_ROTATE
    if (ms == 250) {
        assert(scenario == 184 && submits == 1 && hdmi_vblanks == playback_delays + 1U);
        playback_delays++;
        return 0;
    }
#endif
#if GPU_TEST_3D_RCS_CSB_TRACK
    if (ms == 1 && submits == 3 && scenario >= 160 && scenario <= 169) {
        event_waits++;
        if (scenario == 164) return -1;
        advance_request_events();
    }
    if (ms == 1 && submits == 24 && scenario >= 220 && scenario <= 224) {
        event_waits++;
        advance_request_events();
    }
#endif
    if (ms == 625 || ms == 312 || ms == 313) {
        assert(frame_delays == submits - 1 && hdmi_held == submits);
        unsigned orientation = frame_delays % TEST_FINITE_FRAMES;
        assert((unsigned)ms == (orientation + 1) * 5000 / TEST_FINITE_FRAMES -
            orientation * 5000 / TEST_FINITE_FRAMES);
        frame_hold_ms += ms;
        frame_delays++;
        if (scenario == 226 && submits == 24) return -1;
        if (scenario == 275 && submits == 31) return -1;
        if ((scenario == 245 || scenario == 255) && submits == TEST_REPLAY_FAULT_FRAME)
            return -1;
        if (scenario == 102 && submits == 4) return -1;
        if (scenario == 125 && submits == TEST_FINITE_FRAMES) return -1;
        clock_ms += ms;
        return 0;
    }
    if (scenario == 95 && submits == 2 && ms == 1) return -1;
    if (ms > 1 && ms <= 125) {
        assert(hdmi_held == 1 && !clear_presents && playback_delays < 40 &&
            playback_delays == playback_presents);
        playback_delays++;
        if (scenario == 65) return -1;
        clock_ms += ms;
        return 0;
    }
    if (ms == 1000 && GPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION &&
        ((scenario >= 474 && scenario <= 476) || (scenario >= 478 && scenario <= 480))) {
        assert(hdmi_vblanks == clear_delays + 2U && clear_delays < 16U);
        clear_delays++;
        return (scenario == 476 || scenario == 480) && clear_delays == 4U ? -1 : 0;
    }
    if (ms == 1000 && scenario >= 486 && scenario <= 490) {
        assert(hdmi_vblanks == clear_delays + 2U && clear_delays < 4U);
        clear_delays++;
        return scenario == 488 && clear_delays == 2U ? -1 : 0;
    }
    if (ms == 500 && (scenario == 493 || scenario == 498)) {
        assert(hdmi_vblanks == clear_delays + 2U && clear_delays < 16U);
        clear_delays++;
        if (scenario == 498 && clear_delays == 8U)
            return -1;
        clock_ms += ms;
        return 0;
    }
    if (ms == 5000) {
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE
        if (scenario >= 464 && scenario <= 471) {
            assert(hdmi_vblanks == clear_delays + 2U && clear_delays < 6U);
            clear_delays++;
            return scenario == 466 ? -1 : 0;
        }
#endif
#if GPU_TEST_3D_RCS_CAMERA_BATCH_PROBE
        if (scenario == 440 || scenario == 443) {
            assert(hdmi_vblanks == clear_delays + 2U && clear_delays < 2U);
            clear_delays++;
            if (scenario == 443) return -1;
            return 0;
        }
#endif
#if GPU_TEST_3D_RCS_CAMERA_FRAME_PROBE || GPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE
        if (GPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE &&
            (scenario == 455 || (scenario >= 457 && scenario <= 463))) {
            assert(hdmi_vblanks == clear_delays + 2U && clear_delays < 7U);
            clear_delays++;
            if (scenario == 457) return -1;
            return 0;
        }
        if (scenario == 430 || scenario == 432) {
            assert(hdmi_vblanks == clear_delays + 2U &&
                clear_delays < (scenario == 430 ?
                    (GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT ? 6U : 4U) : 3U));
            clear_delays++;
            if (scenario == 432) return -1;
            return 0;
        }
#endif
#if GPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE
        if (scenario == 414) {
            assert(submits == 3U && hdmi_vblanks == 2U && clear_delays == 0U);
            clear_delays++;
            return 0;
        }
#endif
#if GPU_TEST_3D_RCS_CAMERA_STREAM_PROBE
        if (scenario == 409 || scenario == 410) {
            assert(hdmi_vblanks == submits && clear_delays == submits - 1U);
            clear_delays++;
            return 0;
        }
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES
#if GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE
        if (submits == 7U)
            assert(hdmi_held == 7U && hdmi_vblanks == 8U &&
                clear_delays == 6U && clear_presents == 1U);
        else
#endif
        assert(hdmi_held == submits && hdmi_vblanks == submits &&
            clear_delays == submits - 1U && !clear_presents);
#elif GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS
        assert(hdmi_held == submits && hdmi_vblanks == submits * 2 - 1 &&
            clear_delays == submits - 1);
#elif I915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST
        assert(hdmi_vblanks == submits && clear_delays == submits - 1U);
#else
        assert(hdmi_held == 1 && hdmi_vblanks == 1 && !clear_presents && !clear_delays);
#endif
        clear_delays++;
        if (scenario == 65 || (scenario == 88 && submits == 2) ||
            (GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES &&
             ((scenario == 188 && submits == 1) || (scenario == 189 && submits == 2)))) return -1;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY
        if (submits == 1U)
            inject_camera_boundary_fault();
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
        if (submits == 2U)
            inject_camera_replay_boundary_fault();
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
        if (submits == 3U)
            inject_camera_replay4_boundary_fault();
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
        if (submits == 4U)
            inject_camera_replay5_boundary_fault();
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
        if (submits == 5U)
            inject_camera_replay6_boundary_fault();
#endif
#endif
#endif
#endif
#endif
        clock_ms += 5000;
        return 0;
    }
    assert(ms == 1);
    if (submits) delays++;
    if (scenario == 5 && submits) return -1;
    if (scenario != 6) clock_ms++;
    return 0;
}
static uint32_t gpu_pci_read32(unsigned b, unsigned d, unsigned f, uint32_t o) {
    (void)b; (void)d; (void)f; (void)o;
    return UINT32_MAX;
}
'''

CASES = r'''
int main(int argc, char **argv) {
    int result;
    unsigned previous_writes;
    void *dma, *directory, *alias;
    int fd;
    assert(argc == 2);
    scenario = atoi(argv[1]);
#if GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE
    if (getenv("TK3D_TEST_SUBMIT7_FAULT") != NULL)
        submit7_fault = (unsigned)atoi(getenv("TK3D_TEST_SUBMIT7_FAULT"));
#endif
    fd = memfd_create("test-dma", 0);
    assert(fd >= 0 && ftruncate(fd, 0x800000) == 0);
    dma = mmap((void *)0x40000000, 0x800000, PROT_READ | PROT_WRITE,
        MAP_SHARED | MAP_FIXED_NOREPLACE, fd, 0);
    assert(dma == (void *)0x40000000);
    alias = mmap((void *)0x80000000, 0x800000, PROT_READ | PROT_WRITE,
        MAP_SHARED | MAP_FIXED_NOREPLACE, fd, 0);
    assert(alias == (void *)0x80000000 && close(fd) == 0);
    directory = mmap((void *)0x30000000, 12288, PROT_READ | PROT_WRITE,
        MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
    assert(directory == (void *)0x30000000);
    if (scenario >= 25 && scenario <= 33) {
        uint32_t *pdes = directory;
        uint32_t *table0 = (uint32_t *)directory + 1024;
        uint32_t *table1 = table0 + 1024;
        unsigned page;
        pdes[0x100] = 0x30001027;
        pdes[0x101] = scenario == 26 ? 0x404000E7 : 0x30002027;
        if (scenario == 27) {
            for (page = 0; page < 1024; page++) {
                table0[page] = (0x40000000 + page * 4096) | 0x67;
                table1[page] = (0x40400000 + page * 4096) | 0x67;
            }
        }
        if (scenario == 28) table1[1023] = 0x50000007;
        if (scenario == 29) table1[1023] = 2; /* software-owned nonpresent PTE */
        if (scenario == 30) table1[1023] = 0x407FF017; /* incompatible cache */
        if (scenario == 32) pdes[0x101] = pdes[0x100];
        if (scenario == 33) pdes[0x101] = 0x40000027;
        result = gpu_engine_map_dma_cpu(NULL);
        if (scenario <= 27) {
            assert(result == 0 && cpu_flushes == 1);
            assert(pdes[0x100] == 0x30001027);
            assert(pdes[0x101] == (scenario == 26 ? 0x404000E7 : 0x30002027));
            for (page = 0; page < 2048; page++) {
                uint32_t pa, va = 0x40000000 + page * 4096;
                assert(gpu_translate(pdes, va, &pa) && pa == va);
            }
            if (scenario == 27)
                assert(table0[0] == 0x40000067 && table1[1023] == 0x407FF067);
        } else {
            assert(result != 0 && cpu_flushes == 0 && errors > 0);
            for (page = 0; page < 1024; page++) assert(table0[page] == 0);
            assert(pdes[0x100] == 0x30001027);
            assert(pdes[0x101] == (scenario == 32 ? 0x30001027 :
                scenario == 33 ? 0x40000027 : 0x30002027));
        }
        assert(!writes && !submits);
        assert(munmap(directory, 12288) == 0 && munmap(dma, 0x800000) == 0);
        assert(munmap(alias, 0x800000) == 0);
        return 0;
    }
    if (scenario == 22 || scenario == 23) {
        volatile uint8_t *base = (void *)1;
        ((uint32_t *)directory)[0x101] = scenario == 22 ? 0x50000087 : 0x40401087;
        result = gpu_engine_map_dma_cpu(NULL);
        assert(result != 0 && cpu_flushes == 0);
        assert(((uint32_t *)directory)[0x100] == 0);
        assert(base == (void *)1 && !writes);
        assert(munmap(directory, 12288) == 0 && munmap(dma, 0x800000) == 0);
        assert(munmap(alias, 0x800000) == 0);
        return 0;
    }
    if (scenario >= 34) {
        volatile uint8_t *base = (void *)1;
        uint32_t *pdes = directory;
        unsigned index;
        pdes[0x100] = 0x30001027;
        ((uint32_t *)directory)[1025] = 0x02E1F863;
        for (index = 512; index < 768; index++) pdes[index] = 2;
        result = gpu_engine_map_dma_cpu(&base);
        assert(pdes[0x100] == 0x30001027);
        assert(((uint32_t *)directory)[1025] == 0x02E1F863);
        for (index = 512; index < 768; index++) assert(pdes[index] == 2);
        if (scenario <= 40) {
            assert(result != 0 && base == (void *)1 && errors > 0);
            assert(gpu_engine_staged_valid == (scenario != 34));
            assert(gpu_engine_dma_mapping_retained && !gpu_engine_dma_mapping_verified);
            assert(gpu_engine_dma_mapping_alias ==
                (scenario == 34 || scenario == 35 ? NULL :
                 scenario == 36 ? (void *)0x80000001 :
                 scenario == 37 ? (void *)(uintptr_t)0xFFFFF000U :
                 (void *)0x80000000));
            assert(gpu_engine_lifecycle_guard(I915_GPU_LIFECYCLE_INIT) != 0);
            assert(gpu_engine_lifecycle_guard(I915_GPU_LIFECYCLE_SHUTDOWN) != 0);
            assert(gpu_engine_map_dma_cpu(&base) != 0 && os_maps == 1 &&
                base == (void *)1);
        } else {
            assert(result == 0 && base == (void *)0x80000000);
            assert(os_maps == 1 && os_translates == 2048);
            assert(gpu_engine_dma_mapping_retained && gpu_engine_dma_mapping_verified);
            assert(gpu_engine_dma_mapping_alias == (void *)0x80000000);
            assert(gpu_engine_map_dma_cpu(&base) != 0 && os_maps == 1);
        }
        assert(!writes && !submits && cpu_flushes == 0);
        assert(munmap(directory, 12288) == 0 && munmap(dma, 0x800000) == 0);
        assert(munmap(alias, 0x800000) == 0);
        return 0;
    }
    if (scenario >= 16) {
        result = gpu_engine_map_dma_cpu(NULL);
        assert(result != 0 && !writes && !submits);
        assert(munmap(directory, 12288) == 0 && munmap(dma, 0x800000) == 0);
        assert(munmap(alias, 0x800000) == 0);
        return 0;
    }
    memset(dma, 0xA5, 0x800000);
    regs[0xC000 / 4] = scenario == 12 ? 0 : 1;
    regs[0x209C / 4] = 0x200;
    regs[0x2234 / 4] = 1;
    if (scenario == 14) gpu_display_started = 1;
    if (scenario == 15) gpu_engine_reset_recovery = 1;
    result = i915_tkernel_3d_execute_rcs_store_once();
    assert(depth == 0);
    if (scenario != 14) assert(guard);
    if (scenario == 0) {
        struct i915_gpu_engine_memory_plan plan;
        uint32_t page, packed, byte, pixel;
        assert(result == 0 && submits == 1 && observed == 1 && retained == 1);
        assert(i915_gpu_engine_plan_dma_memory(0x02000000,
            I915_TKERNEL_3D_RCS_CAPACITY, &plan) == 0);
        for (page = 0; page < 2048; page++) {
            for (packed = 0; packed < I915_TKERNEL_3D_STAGING_PAGES; packed++)
                if (tk3d_staging_offset(packed, &plan) == page * 4096) break;
            if (packed != I915_TKERNEL_3D_STAGING_PAGES) continue;
            for (byte = 0; byte < 4096; byte++)
                assert(((uint8_t *)dma)[page * 4096 + byte] == 0xA5);
        }
        for (pixel = 0; pixel < 4096; pixel++)
            assert(*(uint32_t *)((uint8_t *)dma + plan.blocks[5].offset +
                4096 + pixel * 4) == I915_TKERNEL_3D_TEST_BACKGROUND);
        /* Existing BCS identity PDEs with hardware accessed/dirty bits survive. */
        ((uint32_t *)directory)[0x100] = 0x400000E7;
        ((uint32_t *)directory)[0x101] = 0x404000E7;
        assert(gpu_engine_map_dma_cpu(NULL) == 0);
        assert(((uint32_t *)directory)[0x100] == 0x400000E7);
        assert(((uint32_t *)directory)[0x101] == 0x404000E7);
    } else {
        assert(result != 0 && observed == 0 && errors > 0);
        if (scenario == 1 || scenario == 6)
            assert(result == I915_GPU_ENGINE_ERR_TIMEOUT && submits == 1);
        if (scenario == 2) assert(result == I915_TKERNEL_3D_ERR_MISMATCH);
        if (scenario == 3 || scenario == 4 || scenario == 5)
            assert(result == I915_GPU_ENGINE_ERR_OS);
        if (scenario == 3 || scenario >= 8) assert(submits == 0);
    }
    if (scenario < 12) {
        assert(gpu_engine_reset_recovery && gpu_engine_3d_forcewake_pending);
        assert(gpu_engine_ggtt_saved_valid && retained == 1);
        assert(i915_gpu_drv_check_lifecycle(I915_GPU_LIFECYCLE_SHUTDOWN) != 0);
        assert(i915_tkernel_3d_diagnose_forcewake() != 0);
    } else if (scenario == 12 || scenario == 13) {
        assert(!gpu_engine_reset_recovery && !gpu_engine_3d_forcewake_pending);
        assert(!gpu_engine_ggtt_saved_valid && !retained);
    }
    if (scenario == 6) assert(delays == 1000); /* frozen clock still bounded */
    if (scenario >= 16) {
        assert(!gpu_engine_reset_recovery && !gpu_engine_3d_forcewake_pending);
        assert(!gpu_engine_ggtt_saved_valid && !retained && !writes);
        assert(((uint32_t *)directory)[0x100] == 0);
    }
    previous_writes = writes;
    assert(i915_tkernel_3d_execute_rcs_store_once() != 0);
    assert(writes == previous_writes && depth == 0);
    assert(munmap(dma, 0x800000) == 0);
    assert(munmap(directory, 12288) == 0);
    assert(munmap(alias, 0x800000) == 0);
    return 0;
}
'''

TRIANGLE_CHECKS = r'''
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_LRC_TRACE
static void inject_camera_lrc_fault(uint32_t frame) {
    if (scenario == 222)
        ((volatile uint32_t *)(uintptr_t)(0x40000000U +
            tk3d_frame2.context_offset + 4096U))[2] ^= 4U;
    if (scenario == 223)
        ((volatile uint32_t *)(uintptr_t)(0x40000000U +
            tk3d_frame2.offsets[21]))[0] = 0U;
    if (scenario == 224)
        ((volatile uint32_t *)(uintptr_t)(0x40000000U +
            tk3d_frame2.context_offset + 4096U))[5] ^= 4U;
    if (scenario == 225)
        ((volatile uint32_t *)(uintptr_t)(0x40000000U +
            tk3d_camera_csb.requests[frame - 1U].context_offset + 4096U))[2] ^= 4U;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
    if (scenario == 313)
        ((volatile uint32_t *)(uintptr_t)(0x40000000U +
            tk3d_frame2.context_offset + 4096U))[5] ^= 4U;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
    if (scenario == 338)
        ((volatile uint32_t *)(uintptr_t)(0x40000000U +
            tk3d_frame2.context_offset + 4096U))[5] ^= 4U;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
    if (scenario == 360)
        ((volatile uint32_t *)(uintptr_t)(0x40000000U +
            tk3d_frame2.context_offset + 4096U))[5] ^= 4U;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
    if (scenario == 382)
        ((volatile uint32_t *)(uintptr_t)(0x40000000U +
            tk3d_camera_replay6.context_offset + 4096U))[5] ^= 4U;
#endif
#endif
#endif
#endif
}
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT
static void check_shadow_context_pages(void) {
    uint32_t page, base = regs[0x2510 / 4] & ~4095U;
    for (page = 0U; page < TK3D_CAMERA_SHADOW_CONTEXT_PAGES; page++) {
        uint32_t word;
        uint32_t *candidate = dma_pointer(ggtt_address(base + page * 4096U));
        uint32_t *original = dma_pointer(0x40000000ULL +
            tk3d_frame2.offsets[1U + page]);
        assert(candidate != original);
        for (word = 0U; word < 1024U; word++) {
            uint32_t expected = original[word];
            if (page == 1U && word == 49U)
                expected = (uint32_t)(tk3d_camera_shadow_request.table_physical[0] >> 32);
            if (page == 1U && word == 51U)
                expected = (uint32_t)tk3d_camera_shadow_request.table_physical[0];
            assert(candidate[word] == expected);
        }
    }
}
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BIND
static void check_camera_bound_submit(void) {
    uint32_t frame = submits + 1U;
    assert(tk3d_camera_csb.frame == frame - 1U);
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
    if (frame == 6U) {
        assert(tk3d_camera_csb.replay6_ports.pending_count == 1U &&
            tk3d_camera_csb.replay6_ports.pending_context_ids[0] == 3U &&
            tk3d_camera_csb.replay5_ports.schedule_out_count == 1U &&
            tk3d_camera_csb.replay4_ports.schedule_out_count == 1U &&
            tk3d_camera_csb.replay_ports.schedule_out_count == 1U &&
            tk3d_camera_csb.ports.schedule_out_count == 2U);
#if GPU_TEST_3D_RCS_CAMERA_FULL_RING
        {
            uint32_t page, word;
            for (page = 1U; page < 4U; page++) {
                uint64_t address = ggtt_address(0x02000000U +
                    tk3d_camera_replay6.ring_offset + page * 4096U);
                uint32_t *ring = dma_pointer(address);
                assert(address == 0x40000000ULL +
                    tk3d_camera_replay6.ring_offset + page * 4096U);
                for (word = 0U; word < 1024U; word++)
                    assert(ring[word] == 0U);
            }
        }
#endif
    } else
#endif
    if (frame == 5U) {
        assert(tk3d_camera_csb.replay5_ports.pending_count == 1U &&
            tk3d_camera_csb.replay5_ports.pending_context_ids[0] == 2U &&
            tk3d_camera_csb.replay4_ports.schedule_out_count == 1U &&
            tk3d_camera_csb.replay_ports.schedule_out_count == 1U &&
            tk3d_camera_csb.ports.schedule_out_count == 2U);
    } else
#endif
    if (frame == 4U) {
        assert(tk3d_camera_csb.replay4_ports.pending_count == 1U &&
            tk3d_camera_csb.replay4_ports.pending_context_ids[0] == 2U &&
            tk3d_camera_csb.replay_ports.schedule_out_count == 1U &&
            tk3d_camera_csb.ports.schedule_out_count == 2U);
    } else
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
    if (frame == 3U) {
        assert(tk3d_camera_csb.replay_ports.pending_count == 1U &&
            tk3d_camera_csb.replay_ports.pending_context_ids[0] == 2U &&
            tk3d_camera_csb.ports.schedule_out_count == 2U);
    } else
#endif
    assert(tk3d_camera_csb.ports.pending_count == 1U &&
        tk3d_camera_csb.ports.pending_context_ids[0] == frame);
    assert(tk3d_camera_csb.requests[frame - 1U].generation ==
        i915_gpu_drv_get_generation());
    assert(tk3d_camera_csb.requests[frame - 1U].descriptor ==
        (((uint64_t)regs[0x2514 / 4] << 32) | (regs[0x2510 / 4] & ~4U)));
    assert(tk3d_camera_csb.requests[frame - 1U].token == frame);
    if (scenario == 195 && frame == 1U)
        tk3d_camera_csb.requests[0].token++;
    if (scenario == 196 && frame == 1U)
        tk3d_camera_csb.requests[0].descriptor ^= 0x1000U;
    if (scenario == 197 && frame == 1U)
        tk3d_camera_csb.ports.pending_context_ids[0]++;
    if (scenario == 198 && frame == 2U)
        tk3d_camera_csb.requests[1].generation++;
}
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
 #if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
 #if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
 static void inject_camera_replay6_boundary_fault(void) {
     uint32_t offset;
     if (scenario == 386) {
         regs[(GPU_TEST_GGTT_PTE_OFFSET + gpu_surface_offsets[0] / 4096U * 8U) / 4U] ^= 0x1000U;
         return;
     }
     if (scenario == 383) {
         uint32_t page = (0x02000000U + tk3d_camera_replay6.context_offset) / 4096U;
         regs[(GPU_TEST_GGTT_PTE_OFFSET + page * 8U) / 4U] ^= 0x1000U;
         return;
     }
     if (scenario == 384) {
         tk3d_camera_replay6.depth[0] = UINT32_MAX;
         return;
     }
     if (scenario == 385) {
         tk3d_camera_replay6.context_offset = UINT32_MAX;
         return;
     }
     if (scenario == 364) {
         dma_pointer(ggtt_address(regs[0x2080 / 4]))[
             I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4 + 20U] = 0U;
         return;
     }
     if (scenario == 375) {
         tk3d_camera_replay6.depth[1] = UINT32_MAX;
         return;
     }
     if (scenario < 362 || scenario > 374)
         return;
     offset = scenario == 362 ? tk3d_camera_replay5.completion :
         scenario == 363 ? tk3d_camera_replay5.batch :
         scenario == 365 ? tk3d_camera_replay6.depth[0] :
         scenario == 366 ? tk3d_camera_replay6.depth[1] :
         scenario == 367 ? tk3d_camera_replay6.completion :
         scenario == 368 ? tk3d_camera_replay6.batch :
         scenario == 369 ? tk3d_camera_replay6.vertex :
         scenario == 370 ? tk3d_camera_replay6.capture :
         scenario == 371 ? tk3d_camera_replay6.table_offset :
         scenario == 372 ? tk3d_camera_replay6.context_offset :
         scenario == 373 ? tk3d_camera_replay6.ring_offset +
             (GPU_TEST_3D_RCS_CAMERA_FULL_RING ? 3U * 4096U : 0U) :
             tk3d_camera_shadow_table_offsets[0];
     dma_pointer(0x40000000ULL + offset)[scenario == 363 ?
         tk3d_triangle.batch.dword_count + 11U +
             tk3d_triangle_streamout_insert_dwords(3U) - 5U : 0U] ^= 1U;
 }
#if GPU_TEST_3D_RCS_CAMERA_REARM_PROBE
#if GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE
static uint32_t camera_repeat_previous_tail(void) {
    return tk3d_camera_repeat.previous_tail;
}
static uint32_t camera_repeat_tail(void) {
    return tk3d_camera_repeat.tail;
}
static void inject_camera_submit7_before(void) {
    dma_pointer(0x40000000ULL + tk3d_camera_replay6.context_offset + 4096U)[7] = 80U;
}
static void inject_camera_submit7_after(uint32_t *state) {
    if (submit7_fault == 2U || submit7_fault == 7U)
        dma_pointer(0x40000000ULL + tk3d_camera_replay6.completion)[0] =
            submit7_fault == 2U ? 8U : 0U;
    if (submit7_fault == 5U)
        dma_pointer(0x40000000ULL + tk3d_camera_replay6.capture)[
            TK3D_VS_CAPTURE_OFFSET / 4U] ^= 1U;
    if (submit7_fault == 6U)
        state[5] = 80U;
}
#endif
static void check_camera_rearm_faults(void) {
    static struct i915_gpu_engine_memory_plan memory;
    static unsigned char saved_dma[0x800000U];
    static unsigned char saved_replay6[sizeof(tk3d_camera_replay6)];
    volatile uint8_t *dma = (volatile uint8_t *)(uintptr_t)0x40000000U;
    volatile uint32_t *lrc = dma_pointer(0x40000000ULL +
        tk3d_camera_replay6.context_offset + 4096U);
    volatile uint32_t *completion = dma_pointer(0x40000000ULL +
        tk3d_camera_replay6.completion);
    volatile uint32_t *ring = dma_pointer(0x40000000ULL +
        tk3d_camera_replay6.ring_offset + 3U * 4096U);
    volatile uint32_t *table = dma_pointer(0x40000000ULL +
        tk3d_camera_replay6.table_offset);
    volatile uint32_t *depth_page = dma_pointer(0x40000000ULL +
        tk3d_camera_replay6.depth[0]);
    uint32_t saved_depth = tk3d_camera_replay6.depth[0];
    uint32_t saved_depth_word = depth_page[0];
    unsigned previous_errors = errors, previous_traces = camera_lrc_traces;
    unsigned previous_writes = writes, previous_submits = submits;

    memory.aperture_offset = 0x02000000U;
    memory.reserved_bytes = 0x800000U;
    memory.stolen_phys = 0x40000000ULL;
    memory.blocks[0].offset =
        (uint32_t)(ggtt_address(regs[0x2080 / 4]) - 0x40000000ULL);
    assert(tk3d_camera_rearm_after_six(dma, &memory, NULL, 1U) != 0);
    assert(tk3d_camera_repeat.phase == TK3D_CAMERA_REPEAT_FAILED);
    assert(tk3d_camera_rearm_after_six(dma, &memory,
        tk3d_camera_frame1, tk3d_camera_frame2_count) != 0);
    assert(writes == previous_writes && submits == previous_submits);
    tk3d_camera_repeat.phase = TK3D_CAMERA_REPEAT_EMPTY;
    tk3d_camera_replay6.depth[0] = UINT32_MAX;
    assert(tk3d_camera_rearm_after_six(dma, &memory,
        tk3d_camera_frame1, tk3d_camera_frame2_count) != 0);
    assert(tk3d_camera_repeat.phase == TK3D_CAMERA_REPEAT_FAILED);
    tk3d_camera_repeat.phase = TK3D_CAMERA_REPEAT_EMPTY;
    tk3d_camera_replay6.depth[0] = saved_depth;
    ring[0] ^= 1U;
    assert(tk3d_camera_rearm_after_six(dma, &memory,
        tk3d_camera_frame1, tk3d_camera_frame2_count) != 0);
    assert(tk3d_camera_repeat.phase == TK3D_CAMERA_REPEAT_FAILED);
    tk3d_camera_repeat.phase = TK3D_CAMERA_REPEAT_EMPTY;
    ring[0] ^= 1U;
    table[0] ^= 1U;
    assert(tk3d_camera_rearm_after_six(dma, &memory,
        tk3d_camera_frame1, tk3d_camera_frame2_count) != 0);
    assert(tk3d_camera_repeat.phase == TK3D_CAMERA_REPEAT_FAILED);
    tk3d_camera_repeat.phase = TK3D_CAMERA_REPEAT_EMPTY;
    table[0] ^= 1U;
    completion[0] = 8U;
    assert(tk3d_camera_rearm_after_six(dma, &memory,
        tk3d_camera_frame1, tk3d_camera_frame2_count) != 0);
    assert(tk3d_camera_repeat.phase == TK3D_CAMERA_REPEAT_FAILED);
    tk3d_camera_repeat.phase = TK3D_CAMERA_REPEAT_EMPTY;
    assert(lrc[7] == 80U && depth_page[0] == saved_depth_word &&
        writes == previous_writes && submits == previous_submits);
    completion[0] = 6U;
    memcpy(saved_dma, (const void *)dma, sizeof(saved_dma));
    memcpy(saved_replay6, &tk3d_camera_replay6, sizeof(saved_replay6));
    assert(tk3d_camera_rearm_after_six(dma, &memory, tk3d_camera_frame1, 5U) == 0);
    assert(tk3d_camera_repeat.phase == TK3D_CAMERA_REPEAT_PREPARED &&
        tk3d_camera_repeat.triangle_count == 5U && tk3d_runtime_triangle_count == 5U);
    assert(tk3d_camera_replay6.batch_words[
        tk3d_triangle.plan.spans[19].destination_dword + 13U +
            tk3d_triangle_streamout_insert_dwords(3U)] == 15U);
    assert(!memcmp((const void *)dma_pointer(0x40000000ULL +
        tk3d_camera_replay6.vertex + tk3d_frame2.vb * sizeof(uint32_t)),
        tk3d_runtime_triangle_vertex_words, 5U * 3U * 32U));
    assert(tk3d_camera_rearm_after_six(dma, &memory, tk3d_camera_frame1, 5U) != 0);
    assert(tk3d_camera_repeat.phase == TK3D_CAMERA_REPEAT_PREPARED &&
        writes == previous_writes && submits == previous_submits);
    memcpy((void *)dma, saved_dma, sizeof(saved_dma));
    memcpy(&tk3d_camera_replay6, saved_replay6, sizeof(saved_replay6));
    memset(&tk3d_camera_repeat, 0, sizeof(tk3d_camera_repeat));
    errors = previous_errors;
    camera_lrc_traces = previous_traces;
}
#endif
 #endif
static void inject_camera_replay5_boundary_fault(void) {
    uint32_t offset;
    if (scenario == 341) {
        uint32_t count = tk3d_triangle.batch.dword_count + 11U +
            tk3d_triangle_streamout_insert_dwords(3U);
        dma_pointer(0x40000000ULL + tk3d_camera_replay4.batch)[count - 5U] ^= 1U;
        return;
    }
    if (scenario == 342) {
        dma_pointer(ggtt_address(regs[0x2080 / 4]))[
            I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4 + 16U] = 0U;
        return;
    }
    if (scenario == 352) {
        tk3d_camera_replay5.depth[1] = UINT32_MAX;
        return;
    }
    if (scenario == 353) {
        uint32_t i;
        uint64_t va = tk3d_triangle.request.virtual_base + tk3d_camera_replay5.virtual_offset;
        for (i = 0U; i < tk3d_camera_shadow_request.mapping_count; i++)
            if (tk3d_camera_shadow_request.mappings[i].virtual_address == va) {
                tk3d_camera_shadow_request.mappings[i].physical_address ^= 0x1000U;
                return;
            }
        assert(0);
    }
    if (scenario == 361) {
        tk3d_camera_csb.replay_ports.schedule_out_count++;
        return;
    }
    if (scenario < 340 || scenario > 351)
        return;
    offset = scenario == 340 ? tk3d_camera_replay4.completion :
        scenario == 343 ? tk3d_frame2.context_offset + 4096U :
        scenario == 344 ? tk3d_camera_shadow_table_offsets[0] :
        scenario == 345 ? tk3d_camera_replay5.depth[0] :
        scenario == 346 ? tk3d_camera_replay5.depth[1] :
        scenario == 347 ? tk3d_camera_replay5.completion :
        scenario == 348 ? tk3d_camera_replay5.batch :
        scenario == 349 ? tk3d_camera_replay5.vertex :
        scenario == 350 ? tk3d_camera_replay5.capture : tk3d_frame2.offsets[16];
    dma_pointer(0x40000000ULL + offset)[scenario == 343 ? 5U :
        scenario == 350 ? 64U : scenario == 351 ? 48U : 0U] ^= 1U;
}
#endif
static void inject_camera_replay4_boundary_fault(void) {
    uint32_t offset;
    if (scenario == 336) {
        dma_pointer(ggtt_address(regs[0x2080 / 4]))[
            I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4 + 12U] = 0U;
        return;
    }
    if (scenario == 337) {
        uint32_t count = tk3d_triangle.batch.dword_count + 11U +
            tk3d_triangle_streamout_insert_dwords(3U);
        dma_pointer(0x40000000ULL + tk3d_camera_replay.batch)[count - 3U] ^= 1U;
        return;
    }
    if (scenario == 321) {
        dma_pointer(ggtt_address(regs[0x2080 / 4]))[
            I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4] ^= 1U;
        return;
    }
    if (scenario == 330) {
        tk3d_camera_replay4.depth = UINT32_MAX;
        return;
    }
    if (scenario < 320 || scenario > 329)
        return;
    offset = scenario == 320 ? tk3d_camera_replay.completion :
        scenario == 322 ? tk3d_frame2.context_offset + 4096U :
        scenario == 323 ? tk3d_camera_shadow_table_offsets[0] :
        scenario == 324 ? tk3d_camera_replay4.depth :
        scenario == 325 ? tk3d_camera_replay4.completion :
        scenario == 326 ? tk3d_camera_replay4.batch :
        scenario == 327 ? tk3d_camera_replay4.vertex :
        scenario == 328 ? tk3d_camera_replay4.capture : tk3d_frame2.offsets[16];
    dma_pointer(0x40000000ULL + offset)[scenario == 322 ? 5U :
        scenario == 328 ? 64U : scenario == 329 ? 28U : 0U] ^= 1U;
}
 #endif
static void inject_camera_replay_boundary_fault(void) {
    uint32_t offset;
    if (scenario == 316) {
        tk3d_camera_replay.depth = UINT32_MAX;
        return;
    }
    if (scenario == 317) {
        tk3d_camera_shadow_table_offsets[0] = UINT32_MAX;
        return;
    }
    if (scenario == 318) {
        tk3d_frame2.context_offset = UINT32_MAX;
        return;
    }
    if (scenario == 319) {
        tk3d_frame2.offsets[16] = UINT32_MAX;
        return;
    }
    if (scenario == 301) {
        dma_pointer(ggtt_address(regs[0x2080 / 4]))[
            I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4] ^= 1U;
        return;
    }
    if (scenario < 300 || scenario > 309)
        return;
    offset = scenario == 300 ? tk3d_frame2.offsets[21] :
        scenario == 302 ? tk3d_frame2.context_offset + 4096U :
        scenario == 303 ? tk3d_camera_shadow_table_offsets[0] :
        scenario == 304 ? tk3d_camera_replay.depth :
        scenario == 305 ? tk3d_camera_replay.completion :
        scenario == 306 ? tk3d_camera_replay.batch :
        scenario == 307 ? tk3d_camera_replay.capture :
        scenario == 308 ? tk3d_camera_replay.vertex : tk3d_frame2.offsets[16];
    if (scenario == 300)
        dma_pointer(0x40000000ULL + offset)[0] = 0U;
    else if (scenario == 305)
        dma_pointer(0x40000000ULL + offset)[0] = 1U;
    else
        dma_pointer(0x40000000ULL + offset)[scenario == 302 ? 5U :
            scenario == 307 ? 64U : scenario == 309 ? 8U : 0U] ^= 1U;
}
#endif
static void inject_camera_boundary_fault(void) {
    if (scenario == 199)
        ((volatile uint32_t *)(uintptr_t)(0x40000000U +
            tk3d_camera_csb.requests[0].completion_offset))[0] = 0U;
    if (scenario == 200)
        dma_pointer(ggtt_address(regs[0x2080 / 4]))[
            I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4] ^= 1U;
    if (scenario == 206) {
        uint32_t count = tk3d_triangle.batch.dword_count + 11U +
            tk3d_triangle_streamout_insert_dwords(3U);
        volatile uint32_t *batch = (volatile uint32_t *)(uintptr_t)
            (0x40000000U + tk3d_frame2.original[20]);
        batch[count - 6U] ^= 1U << 7;
    }
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_ISOLATION
    if (scenario == 209 || scenario == 210) {
        uint32_t offset = scenario == 209 ? tk3d_frame2.original[27] :
            tk3d_frame2.offsets[27];
        ((volatile uint32_t *)(uintptr_t)(0x40000000U + offset))[0] ^= 1U;
    }
    if (scenario == 211)
        regs[(GPU_TEST_GGTT_PTE_OFFSET + gpu_surface_offsets[0] / 4096U * 8U) / 4U] ^= 0x1000U;
    if (scenario == 212) {
        gpu_surface_phys[0] = 0x40000000ULL + tk3d_frame2.original[22];
        regs[(GPU_TEST_GGTT_PTE_OFFSET + gpu_surface_offsets[0] / 4096U * 8U) / 4U] =
            (uint32_t)gpu_surface_phys[0] | 1U;
    }
    if (scenario == 213)
        ((volatile uint32_t *)(uintptr_t)(0x40000000U + tk3d_frame2.offsets[2]))[51] ^= 4096U;
    if (scenario == 214)
        tk3d_frame2.ppgtt.tables[0][0] ^= 1ULL;
    if (scenario == 215 || scenario == 216) {
        uint64_t va = (uint64_t)tk3d_triangle.completion.completion_address + 4096U;
        uint32_t table = scenario == 215 ?
            3U + (uint32_t)((va - tk3d_frame2.request.virtual_base) >> 21) : 0U;
        uint32_t index = scenario == 215 ? (uint32_t)((va >> 12) & 511U) :
            (uint32_t)((va >> 39) & 511U);
        volatile uint32_t *uploaded = (volatile uint32_t *)(uintptr_t)
            (0x40000000U + tk3d_frame2.offsets[27U + table]);
        tk3d_frame2.ppgtt.tables[table][index] ^= 4096ULL;
        uploaded[index * 2U] ^= 4096U;
    }
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW
    if (scenario == 217 || scenario == 218) {
        uint64_t va = (uint64_t)tk3d_triangle.completion.completion_address + 4096U;
        uint32_t i;
        for (i = 0U; i < tk3d_frame2.request.mapping_count; i++) {
            uint64_t address = tk3d_frame2.request.mappings[i].virtual_address;
            if ((address >= va && address - va < TK3D_TARGET_BYTES) == (scenario == 217)) {
                tk3d_frame2.request.mappings[i].physical_address ^= 4096U;
                break;
            }
        }
        assert(i < tk3d_frame2.request.mapping_count);
    }
#endif
#endif
}
static void inject_camera_boundary_between(void) {
    if (scenario == 207)
        dma_pointer(ggtt_address(regs[0x2080 / 4]))[
            I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4] ^= 1U;
}
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_ISOLATION && !defined(COMPILE_I386)
static void setup_camera_isolation_scanout(void) {
    uint32_t surface, page;
    gpu_surface_offsets[0] = 0x01000000U;
    gpu_surface_offsets[1] = 0x01800000U;
    gpu_surface_phys[0] = 0x6C821000ULL;
    gpu_surface_phys[1] = 0x6D010000ULL;
    for (surface = 0U; surface < 2U; surface++)
        for (page = 0U; page < I915_GPU_STRIDE * I915_GPU_HEIGHT / 4096U; page++) {
            uint32_t offset = GPU_TEST_GGTT_PTE_OFFSET +
                (gpu_surface_offsets[surface] / 4096U + page) * 8U;
            regs[offset / 4U] = (uint32_t)(gpu_surface_phys[surface] + page * 4096U) | 1U;
            regs[offset / 4U + 1U] = 0U;
        }
}
#endif
#if !defined(COMPILE_I386) && !GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
static void check_camera_bind_guards(volatile uint8_t *dma) {
    static unsigned char saved[sizeof(tk3d_camera_csb)];
    static unsigned char expected_state[sizeof(tk3d_camera_csb)];
    static struct i915_gpu_engine_memory_plan memory;
    uint32_t offset = tk3d_frame2.offsets[21];
    uint32_t context = tk3d_frame2.context_offset;
    volatile uint32_t *completion = (volatile uint32_t *)(dma + offset);
    uint32_t low = completion[0], high = completion[1];
    uint64_t descriptor = tk3d_frame2.descriptor;
    unsigned previous_errors = errors, previous_writes = writes;
    memcpy(saved, &tk3d_camera_csb, sizeof(saved));
    memory.aperture_offset = 0x02000000U;
    memory.reserved_bytes = 0x800000U;
    tk3d_camera_csb.frame = 1U;
    tk3d_camera_csb.ports.schedule_out_count = 1U;
    memset(&tk3d_camera_csb.requests[1], 0, sizeof(tk3d_camera_csb.requests[1]));
    completion[0] = completion[1] = 0U;
    memcpy(expected_state, &tk3d_camera_csb, sizeof(expected_state));
    assert(tk3d_camera_bind_request(dma, &memory, 0U, descriptor, context, offset, 2U) != 0);
    assert(tk3d_camera_bind_request(dma, &memory, 2U, descriptor ^ 0x1000U, context, offset, 2U) != 0);
    assert(tk3d_camera_bind_request(dma, &memory, 2U, descriptor, context, offset + 4096U, 2U) != 0);
    assert(tk3d_camera_bind_request(dma, &memory, 2U, descriptor, context, offset, 1U) != 0);
    completion[1] = 1U;
    assert(tk3d_camera_bind_request(dma, &memory, 2U, descriptor, context, offset, 2U) != 0);
    completion[1] = 0U;
    completion[0] = 1U;
    assert(tk3d_camera_bind_request(dma, &memory, 2U, descriptor, context, offset, 2U) != 0);
    completion[0] = 0U;
    assert(!memcmp(expected_state, &tk3d_camera_csb, sizeof(expected_state)));
    assert(writes == previous_writes);
    assert(tk3d_camera_bind_request(dma, &memory, 2U, descriptor, context, offset, 2U) == 0);
    assert(tk3d_camera_bind_request(dma, &memory, 2U, descriptor, context, offset, 2U) != 0);
    memcpy(&tk3d_camera_csb, saved, sizeof(saved));
    completion[0] = low;
    completion[1] = high;
    errors = previous_errors;
}
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE && \
    !GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
static void check_camera_replay_csb(volatile uint8_t *dma) {
    static unsigned char saved[sizeof(tk3d_camera_csb)];
    static unsigned char bound[sizeof(tk3d_camera_csb)];
    static struct i915_gpu_engine_memory_plan memory;
    struct i915_tkernel_3d_rcs_csb_ports first_ports;
    uint32_t offset = tk3d_frame2.offsets[0] + TK3D_FRAME2_PAGES * GPU_TEST_PAGE_SIZE;
    volatile uint32_t *completion = (volatile uint32_t *)(dma + offset);
    volatile uint32_t *hwsp = dma_pointer(ggtt_address(regs[0x2080 / 4]));
    uint32_t old_completion[2] = {completion[0], completion[1]};
    uint32_t old_head = hwsp[I915_GPU_ENGINE_CSB_WRITE_OFFSET / 4U];
    uint32_t *entries = (uint32_t *)&hwsp[I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4U];
    uint32_t old_entries[4], i;
    unsigned previous_errors = errors, previous_writes = writes;
    unsigned previous_traces = camera_lrc_traces;
    int result;

    memory.aperture_offset = 0x02000000U;
    memory.reserved_bytes = 0x800000U;
    memory.blocks[0].offset = (uint32_t)(ggtt_address(regs[0x2080 / 4]) - 0x40000000ULL);
    memory.blocks[5].offset = tk3d_camera_csb.requests[0].completion_offset;
    memcpy(saved, &tk3d_camera_csb, sizeof(saved));
    first_ports = tk3d_camera_csb.ports;
    for (i = 0U; i < 4U; i++) old_entries[i] = entries[8U + i];
    completion[0] = completion[1] = 0U;
    assert(tk3d_camera_csb.frame == 2U && old_head == 3U);
    assert(tk3d_camera_bind_request(dma, &memory, 3U, tk3d_frame2.descriptor,
        tk3d_frame2.context_offset, offset, 3U) != 0);
    tk3d_camera_csb.replay_completion_offset = offset;
    tk3d_camera_csb.replay_prepared = 1U;
    memcpy(bound, &tk3d_camera_csb, sizeof(bound));
    assert(tk3d_camera_bind_request(dma, &memory, 3U, tk3d_frame2.descriptor,
        tk3d_frame2.context_offset, tk3d_frame2.offsets[21], 3U) != 0);
    assert(tk3d_camera_bind_request(dma, &memory, 3U, tk3d_frame2.descriptor,
        tk3d_frame2.context_offset, offset, 2U) != 0);
    entries[0] ^= 1U;
    assert(tk3d_camera_bind_request(dma, &memory, 3U, tk3d_frame2.descriptor,
        tk3d_frame2.context_offset, offset, 3U) != 0);
    entries[0] ^= 1U;
    assert(!memcmp(bound, &tk3d_camera_csb, sizeof(bound)));
    assert(tk3d_camera_bind_request(dma, &memory, 3U, tk3d_frame2.descriptor,
        tk3d_frame2.context_offset, offset, 3U) == 0);
    assert(!memcmp(&first_ports, &tk3d_camera_csb.ports, sizeof(first_ports)));
    assert(tk3d_camera_csb.replay_ports.pending_count == 1U &&
        tk3d_camera_csb.replay_ports.pending_context_ids[0] == 2U);
    assert(tk3d_camera_bind_request(dma, &memory, 3U, tk3d_frame2.descriptor,
        tk3d_frame2.context_offset, offset, 3U) != 0);
    entries[8] = (2U << 15) | 1U;
    entries[9] = 0x03FF8000U;
    entries[10] = 0x03FF8000U;
    entries[11] = 3U << 15;
    hwsp[I915_GPU_ENGINE_CSB_WRITE_OFFSET / 4U] = 5U;
    completion[0] = 3U;
    memcpy(bound, &tk3d_camera_csb, sizeof(bound));
    assert(tk3d_camera_observe_csb(dma, &memory, 3U) != 0);
    assert(!memcmp(bound, &tk3d_camera_csb, sizeof(bound)));
    entries[11] = 2U << 15;
    tk3d_camera_csb.ports.schedule_out_mask[0] ^= 1U;
    assert(tk3d_camera_observe_csb(dma, &memory, 3U) != 0);
    tk3d_camera_csb.ports.schedule_out_mask[0] ^= 1U;
    assert(!memcmp(bound, &tk3d_camera_csb, sizeof(bound)));
    result = tk3d_camera_observe_csb(dma, &memory, 3U);
    assert(result == 0 && tk3d_camera_csb.frame == 3U &&
        tk3d_camera_csb.replay_ports.schedule_out_count == 1U &&
        tk3d_camera_csb.replay_ports.schedule_out_mask[0] == 2U);
    assert(!memcmp(&first_ports, &tk3d_camera_csb.ports, sizeof(first_ports)));
    assert(tk3d_camera_trace_lrc(dma, &memory, 3U) == 0);
    tk3d_camera_csb.ports.schedule_out_mask[0] ^= 1U;
    assert(tk3d_camera_trace_lrc(dma, &memory, 3U) != 0);
    tk3d_camera_csb.ports.schedule_out_mask[0] ^= 1U;
    assert(writes == previous_writes);
    memcpy(&tk3d_camera_csb, saved, sizeof(saved));
    for (i = 0U; i < 4U; i++) entries[8U + i] = old_entries[i];
    hwsp[I915_GPU_ENGINE_CSB_WRITE_OFFSET / 4U] = old_head;
    completion[0] = old_completion[0];
    completion[1] = old_completion[1];
    errors = previous_errors;
    camera_lrc_traces = previous_traces;
}
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY && \
    !GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
static void check_camera_frame2_boundary(volatile uint8_t *dma) {
    static struct i915_gpu_engine_memory_plan memory;
    static struct i915_tkernel_3d_rcs_staging staging;
    uint32_t count = tk3d_triangle.batch.dword_count + 11U +
        tk3d_triangle_streamout_insert_dwords(3U);
    volatile uint32_t *completion = (volatile uint32_t *)(dma + tk3d_frame2.offsets[21]);
    volatile uint32_t *batch = (volatile uint32_t *)(dma + tk3d_frame2.offsets[20]);
    volatile uint32_t *hwsp = dma_pointer(ggtt_address(regs[0x2080 / 4]));
    unsigned previous_errors = errors, previous_writes = writes;

    memory.aperture_offset = 0x02000000U;
    memory.reserved_bytes = 0x800000U;
    memory.blocks[0].offset = (uint32_t)(ggtt_address(regs[0x2080 / 4]) - 0x40000000ULL);
    memory.blocks[5].offset = tk3d_camera_csb.requests[0].completion_offset;
    staging.offsets[1] = tk3d_camera_csb.requests[0].context_offset;
    staging.offsets[20] = tk3d_frame2.original[20];
    camera_boundary_status_reads = camera_boundary_waits = 0U;
    assert(tk3d_camera_frame_boundary(dma, &memory, &staging, 2U) == 0);
    assert(camera_boundary_status_reads == 2U && camera_boundary_waits == 1U);
    assert(tk3d_camera_frame_boundary(dma, &memory, &staging, 0U) != 0);
    assert(tk3d_camera_frame_boundary(dma, &memory, &staging, 3U) != 0);
    assert(tk3d_camera_frame_boundary(dma, &memory, &staging, 1U) != 0);
    completion[0] = 1U;
    assert(tk3d_camera_frame_boundary(dma, &memory, &staging, 2U) != 0);
    completion[0] = 2U;
    batch[count - 6U] ^= 1U << 7;
    assert(tk3d_camera_frame_boundary(dma, &memory, &staging, 2U) != 0);
    batch[count - 6U] ^= 1U << 7;
    hwsp[I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4U] ^= 1U;
    assert(tk3d_camera_frame_boundary(dma, &memory, &staging, 2U) != 0);
    hwsp[I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4U] ^= 1U;
    tk3d_camera_csb.requests[1].descriptor ^= 4096U;
    assert(tk3d_camera_frame_boundary(dma, &memory, &staging, 2U) != 0);
    tk3d_camera_csb.requests[1].descriptor ^= 4096U;
    memory.reserved_bytes = tk3d_frame2.offsets[21];
    assert(tk3d_camera_frame_boundary(dma, &memory, &staging, 2U) != 0);
    assert(writes == previous_writes);
    errors = previous_errors;
}
#endif
#endif
#endif
static void emulate_triangle(uint32_t *batch, uint64_t pml4) {
    uint32_t i, j;
    uint32_t count = tk3d_triangle.batch.dword_count + 9 + 48;
    uint32_t insertion = tk3d_triangle.plan.spans[5].destination_dword;
    uint32_t vf = tk3d_triangle.plan.spans[18].destination_dword;
    uint32_t sol = tk3d_triangle.plan.spans[13].destination_dword;
    uint32_t *completion = dma_pointer(ppgtt_address(pml4,
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
        batch[tk3d_triangle.batch.dword_count + 11U +
            tk3d_triangle_streamout_insert_dwords(3U) - 5U]));
#else
        tk3d_triangle.completion.completion_address));
#endif
    uint32_t *target = dma_pointer(ppgtt_address(pml4,
        tk3d_triangle.completion.completion_address + 4096U));
    uint32_t *capture = dma_pointer(ppgtt_address(pml4,
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
        batch[sol + 10U]));
#else
        tk3d_triangle.sync.scratch_address + 256));
#endif
    uint32_t *capture_offset = dma_pointer(ppgtt_address(pml4,
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
        batch[sol + 13U]));
#else
        tk3d_triangle.sync.scratch_address + SHAPE_COUNTER));
#endif
    uint32_t vb = tk3d_triangle.plan.spans[17].destination_dword + 8 + 48;
    uint32_t *vertices;
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API
    {
        uint32_t i, n = 3U * tk3d_runtime_triangle_count;
        uint32_t runtime_vb = tk3d_triangle.plan.spans[17].destination_dword + 8U + 50U;
        uint32_t draw = tk3d_triangle.plan.spans[19].destination_dword + 9U + 50U;
        uint32_t *runtime_vertices;
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH
        if (n > 3U || GPU_TEST_3D_RCS_CAMERA_STREAM_API) {
            runtime_vb += 2U;
            draw += 2U;
        }
#endif
        runtime_vertices = dma_pointer(ppgtt_address(pml4,
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
            batch[runtime_vb + 2U]));
#else
            tk3d_triangle.request.virtual_base + tk3d_triangle.vertex.offset));
#endif
        assert(*completion == 0 && completion[1] == 0);
        for (i = 0; i < SHAPE_CAPTURE_BYTES / 4; i++)
            assert(capture[i] == 0x7FC00001);
        assert(*capture_offset == UINT32_MAX);
        assert(tk3d_runtime_unorm8_float_bits(1U) == 0x3B808081U);
        assert(tk3d_runtime_unorm8_float_bits(32U) == 0x3E008081U);
        assert(tk3d_runtime_unorm8_float_bits(64U) == 0x3E808081U);
        assert(tk3d_runtime_unorm8_float_bits(96U) == 0x3EC0C0C1U);
        assert(tk3d_runtime_unorm8_float_bits(128U) == 0x3F008081U);
        assert(tk3d_runtime_unorm8_float_bits(160U) == 0x3F20A0A1U);
        assert(tk3d_runtime_unorm8_float_bits(192U) == 0x3F40C0C1U);
        assert(tk3d_runtime_unorm8_float_bits(240U) == 0x3F70F0F1U);
        assert(tk3d_runtime_unorm8_float_bits(254U) == 0x3F7EFEFFU);
        assert(tk3d_runtime_unorm8_float_bits(255U) == 0x3F800000U);
        assert(!memcmp(runtime_vertices, tk3d_runtime_triangle_vertex_words, n * 32U));
        assert(batch[runtime_vb] == 0x78080003U &&
            batch[runtime_vb + 4] == n * 32U &&
            batch[draw] == 0x7B000005U && batch[draw + 2] == n);
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH
        if (scenario == 83 || scenario == 183 || scenario == 184 || scenario == 185 ||
                (GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES && scenario >= 186)) {
            uint32_t db = tk3d_triangle.plan.spans[15].destination_dword + 60U;
            uint32_t cc = tk3d_triangle.plan.spans[14].destination_dword + 58U;
            uint32_t ds = cc + 23U;
            uint64_t va =
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
                (submits >= 6U || (GPU_TEST_3D_RCS_CAMERA_STREAM_API && submits >= 2U)) ?
                    tk3d_triangle.request.virtual_base + tk3d_camera_replay6.depth_virtual_offset :
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
                submits == 5U ? tk3d_triangle.request.virtual_base + tk3d_camera_replay5.virtual_offset :
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
                submits == 4U ? tk3d_triangle.request.virtual_base + tk3d_camera_replay4.virtual_offset :
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
                submits == 3U ? tk3d_triangle.request.virtual_base + tk3d_camera_replay.depth :
#endif
                tk3d_triangle.completion.completion_address + TK3D_DEPTH_RELATIVE;
            uint32_t *depth_image = dma_pointer(ppgtt_address(pml4, va));
            const uint32_t *cc_viewport;
            assert(batch[cc] == 0x78230000U && batch[cc + 1U] == 192U);
            cc_viewport = dma_pointer(ppgtt_address(pml4,
                tk3d_triangle.viewport.candidate.dynamic_base + batch[cc + 1U]));
            assert(cc_viewport[0] == 0U && cc_viewport[1] == 0x3F800000U);
            assert(batch[db] == 0x78050006U && batch[db + 1] == 0x310007FFU &&
                batch[db + 2] == va && batch[db + 3] == 0U &&
                batch[db + 4] == 0x03FE03FEU && batch[db + 6] == 1U << 26 &&
                batch[db + 7] == 128U);
            assert(batch[ds] == 0x784E0102U && (batch[ds + 1] & 0xE3U) == 0x43U);
            assert((batch[draw + 14] & 0x2001U) == 0x2001U);
#if GPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE
            if ((scenario == 414 || scenario == 415) && submits == 3U) {
                assert(target[256U * 512U + 256U] == 0xFFE04020U);
                assert(hdmi_vblanks == 1U && camera_reuse_ready == 1U);
                assert(tk3d_runtime_triangle_pixels[256U * 512U + 256U] == 0xFFE04020U);
                assert(tk3d_runtime_triangle_pixels[130U * 512U + 400U] == 0xFF20A0E0U);
            }
#endif
            for (i = 0; i < 256U; i++) {
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
                if (submits >= 6U || (GPU_TEST_3D_RCS_CAMERA_STREAM_API && submits >= 2U)) {
                    uint32_t *depth_page = dma_pointer(ppgtt_address(pml4, va + i * 4096U));
                    uint32_t j;
                    int frame_preserve = 0;
#if GPU_TEST_3D_RCS_CAMERA_FRAME_API
                    frame_preserve = ((scenario >= 420 && scenario <= 425) ||
                        (scenario >= 430 && scenario <= 432) ||
                        (scenario >= 440 && scenario <= 443) ||
                        (scenario >= 450 && scenario <= 454)) &&
                        tk3d_camera_repeat.preserve;
#endif
                    assert(depth_page == dma_pointer(0x40000000ULL + tk3d_camera_replay6_page(i)));
                    for (j = 0U; j < 1024U; j++)
                        assert(depth_page[j] ==
                            (((GPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE &&
                                (scenario == 414 || scenario == 415) && submits == 3U) ||
                              frame_preserve) &&
                                i == 0U && j == 0U ? 0x3F123456U : 0x3F800000U));
                    continue;
                }
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
                if (submits == 5U) {
                    uint32_t *depth_page = dma_pointer(ppgtt_address(pml4, va + i * 4096U));
                    uint32_t j;
                    assert(depth_page == dma_pointer(0x40000000ULL + tk3d_camera_replay5_page(i)));
                    for (j = 0U; j < 1024U; j++)
                        assert(depth_page[j] == 0x3F800000U);
                    continue;
                }
#endif
                assert(dma_pointer(ppgtt_address(pml4, va + i * 4096U)) ==
                    depth_image + i * 1024U);
                {
                    uint32_t j;
                    for (j = 0U; j < 1024U; j++)
                        assert(depth_image[i * 1024U + j] == 0x3F800000U);
                }
            }
#if GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES && !GPU_TEST_3D_RCS_CAMERA_STREAM_API
            {
                static const uint32_t *first_color, *first_depth, *first_capture, *first_vb;
                static const uint32_t *first_batch, *first_completion;
                static uint64_t first_root;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
                static const uint32_t *second_depth, *second_capture, *second_vb;
                static const uint32_t *second_batch, *second_completion;
                static uint64_t second_root;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
                static const uint32_t *third_depth, *third_capture, *third_vb;
                static const uint32_t *third_batch, *third_completion;
                static uint32_t second_vertices[36U * 8U];
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
                static const uint32_t *fourth_depth, *fourth_capture, *fourth_vb;
                static const uint32_t *fourth_batch, *fourth_completion;
#endif
#endif
#endif
                static uint32_t first_vertices[36U * 8U];
                if (submits == 1) {
                    first_color = target;
                    first_depth = depth_image;
                    first_capture = capture;
                    first_vb = runtime_vertices;
                    first_batch = batch;
                    first_completion = completion;
                    first_root = pml4;
                    memcpy(first_vertices, runtime_vertices, sizeof(first_vertices));
                } else if (submits == 2U) {
                    assert(pml4 != first_root &&
                        (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE ?
                            target == first_color : target != first_color) &&
                        depth_image != first_depth && capture != first_capture &&
                        runtime_vertices != first_vb && batch != first_batch &&
                        completion != first_completion && *first_completion == 1);
                    assert(memcmp(runtime_vertices, first_vertices, sizeof(first_vertices)) != 0);
                    assert(!memcmp(first_vb, first_vertices, sizeof(first_vertices)));
                    assert(batch[tk3d_triangle.batch.dword_count + 58U] == 2U);
                    assert(hdmi_vblanks == 1 && clear_delays == 1);
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
                    second_depth = depth_image;
                    second_capture = capture;
                    second_vb = runtime_vertices;
                    second_batch = batch;
                    second_completion = completion;
                    second_root = pml4;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
                    memcpy(second_vertices, runtime_vertices, sizeof(second_vertices));
#endif
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE
                    assert(camera_reuse_ready == 1U);
                    for (i = 0U; i < 262144U; i++)
                        assert(target[i] == I915_TKERNEL_3D_TEST_BACKGROUND);
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
                } else if (submits == 3U) {
                    assert(submits == 3U && pml4 == second_root && pml4 != first_root &&
                        target == first_color && depth_image != first_depth &&
                        depth_image != second_depth && capture != first_capture &&
                        capture != second_capture && runtime_vertices != first_vb &&
                        runtime_vertices != second_vb && batch != first_batch &&
                        batch != second_batch && completion != first_completion &&
                        completion != second_completion && *first_completion == 1U &&
                        *second_completion == 2U);
                    assert(!memcmp(runtime_vertices, first_vertices, n * 32U));
                    assert(hdmi_vblanks == 2U && clear_delays == 2U &&
                        camera_reuse_ready == 2U);
                    for (i = 0U; i < 262144U; i++)
                        assert(target[i] == I915_TKERNEL_3D_TEST_BACKGROUND);
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
                    third_depth = depth_image;
                    third_capture = capture;
                    third_vb = runtime_vertices;
                    third_batch = batch;
                    third_completion = completion;
                } else if (submits == 4U) {
                    assert(submits == 4U && pml4 == second_root && target == first_color &&
                        depth_image != first_depth && depth_image != second_depth &&
                        depth_image != third_depth && capture != first_capture &&
                        capture != second_capture && capture != third_capture &&
                        runtime_vertices != first_vb && runtime_vertices != second_vb &&
                        runtime_vertices != third_vb && batch != first_batch &&
                        batch != second_batch && batch != third_batch &&
                        completion != first_completion && completion != second_completion &&
                        completion != third_completion && *first_completion == 1U &&
                        *second_completion == 2U && *third_completion == 3U);
                    assert(!memcmp(runtime_vertices, second_vertices, n * 32U));
                    assert(hdmi_vblanks == 3U && clear_delays == 3U &&
                        camera_reuse_ready == 3U);
                    for (i = 0U; i < 262144U; i++)
                        assert(target[i] == I915_TKERNEL_3D_TEST_BACKGROUND);
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
                    fourth_depth = depth_image;
                    fourth_capture = capture;
                    fourth_vb = runtime_vertices;
                    fourth_batch = batch;
                    fourth_completion = completion;
                } else if (submits == 5U) {
                    uintptr_t start0 = (uintptr_t)dma_pointer(
                        0x40000000ULL + tk3d_camera_replay5.depth[0]);
                    uintptr_t start1 = (uintptr_t)dma_pointer(
                        0x40000000ULL + tk3d_camera_replay5.depth[1]);
                    const uint32_t *earlier_depths[4] = {
                        first_depth, second_depth, third_depth, fourth_depth
                    };
                    uint32_t d, p;
                    assert(submits == 5U && pml4 == second_root && target == first_color &&
                        depth_image != first_depth && depth_image != second_depth &&
                        depth_image != third_depth && depth_image != fourth_depth &&
                        capture != first_capture && capture != second_capture &&
                        capture != third_capture && capture != fourth_capture &&
                        runtime_vertices != first_vb && runtime_vertices != second_vb &&
                        runtime_vertices != third_vb && runtime_vertices != fourth_vb &&
                        batch != first_batch && batch != second_batch &&
                        batch != third_batch && batch != fourth_batch &&
                        completion != first_completion && completion != second_completion &&
                        completion != third_completion && completion != fourth_completion &&
                        *first_completion == 1U && *second_completion == 2U &&
                        *third_completion == 3U && *fourth_completion == 4U);
                    assert(start0 + 128U * 4096U <= start1 ||
                        start1 + 128U * 4096U <= start0);
                    for (p = 0U; p < 256U; p++) {
                        uintptr_t physical_page = (uintptr_t)dma_pointer(
                            ppgtt_address(pml4, va + (uint64_t)p * 4096U));
                        assert(physical_page == (p < 128U ? start0 + p * 4096U :
                            start1 + (p - 128U) * 4096U));
                        assert(physical_page + 4096U <= (uintptr_t)target ||
                            physical_page >= (uintptr_t)target + TK3D_TARGET_BYTES);
                        for (d = 0U; d < 4U; d++)
                            assert(physical_page + 4096U <= (uintptr_t)earlier_depths[d] ||
                                physical_page >= (uintptr_t)earlier_depths[d] + TK3D_TARGET_BYTES);
                    }
                    assert(!memcmp(runtime_vertices, first_vertices, n * 32U));
                    assert(hdmi_vblanks == 4U && clear_delays == 4U &&
                        camera_reuse_ready == 4U);
                    for (i = 0U; i < 262144U; i++)
                        assert(target[i] == I915_TKERNEL_3D_TEST_BACKGROUND);
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
#if GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE
                } else if (submits >= 7U) {
                    assert(pml4 == tk3d_camera_replay6.request.table_physical[0] &&
                        target == first_color &&
                        !memcmp(runtime_vertices, submits > 7U && !(submits & 1U) ?
                            second_vertices : first_vertices, n * 32U) &&
                        hdmi_vblanks == (submits == 7U ? 7U : 9U) &&
                        clear_delays == (submits == 7U ? 6U : 7U) &&
                        camera_reuse_ready == submits - 1U);
                    for (i = 0U; i < 262144U; i++)
                        assert(target[i] == I915_TKERNEL_3D_TEST_BACKGROUND);
#endif
                } else {
                    uint32_t p, q;
                    assert(submits == 6U && pml4 != first_root && pml4 != second_root &&
                        pml4 == tk3d_camera_replay6.request.table_physical[0] &&
                        target == first_color && capture != first_capture &&
                        capture != second_capture && capture != third_capture &&
                        capture != fourth_capture && runtime_vertices != first_vb &&
                        runtime_vertices != second_vb && runtime_vertices != third_vb &&
                        runtime_vertices != fourth_vb && batch != first_batch &&
                        batch != second_batch && batch != third_batch && batch != fourth_batch &&
                        completion != first_completion && completion != second_completion &&
                        completion != third_completion && completion != fourth_completion &&
                        *first_completion == 1U && *second_completion == 2U &&
                        *third_completion == 3U && *fourth_completion == 4U &&
                        *dma_pointer(0x40000000ULL + tk3d_camera_replay5.completion) == 5U);
                    for (p = 0U; p < 256U; p++)
                        for (q = 0U; q < 256U; q++)
                            assert(tk3d_camera_replay6_page(p) != tk3d_camera_replay5_page(q));
                    assert(!memcmp(runtime_vertices, second_vertices, n * 32U));
                    assert(hdmi_vblanks == 5U && clear_delays == 5U &&
                        camera_reuse_ready == 5U);
                    for (i = 0U; i < 262144U; i++)
                        assert(target[i] == I915_TKERNEL_3D_TEST_BACKGROUND);
#endif
#endif
#endif
#endif
                }
            }
#endif
            if (n == 6U && !GPU_TEST_3D_RCS_RUNTIME_MESH_CLIP) {
                assert(runtime_vertices[2] == (GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH == 1 ?
                    0x3E800000U : 0x3F400000U));
                assert(runtime_vertices[26] == (GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH == 1 ?
                    0x3F400000U : 0x3E800000U));
            }
        }
#endif
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_512
        {
            uint32_t *surface = dma_pointer(ppgtt_address(pml4,
                tk3d_triangle.layout.surface_base +
                tk3d_triangle.layout.surface_state_offset));
            const uint64_t target_va = tk3d_triangle.completion.completion_address + 4096U;
            assert(surface[2] == 0x01FF01FFU && surface[3] == 2047U);
            assert(batch[tk3d_triangle.plan.spans[1].destination_dword + 2] ==
                0x01FF01FFU);
            for (i = 0; i < 256U; i++)
                assert(dma_pointer(ppgtt_address(pml4, target_va + i * 4096U)) ==
                    target + i * 1024U);
        }
#endif
        for (i = 0; i < TK3D_RUNTIME_TARGET_WIDTH * TK3D_RUNTIME_TARGET_WIDTH; i++) {
            uint32_t x = i % TK3D_RUNTIME_TARGET_WIDTH;
            uint32_t y = i / TK3D_RUNTIME_TARGET_WIDTH;
            uint32_t pixel = tk3d_vertex_color_test_pixel(x, y);
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API && !defined(COMPILE_I386)
#if GPU_TEST_3D_RCS_CAMERA_STREAM_API
            pixel = tk3d_runtime_triangle_pixels[i];
            if (scenario == 406 && submits == 1U && i == 0U)
                pixel ^= 1U;
#if GPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE
            if (scenario == 414 || scenario == 415 || scenario == 416) {
                int32_t sx = (int32_t)(2U * x + 1U);
                int32_t sy = (int32_t)(2U * y + 1U);
                int32_t dy = sy - 256;
                int near_hit = dy >= 0 && dy < 512 &&
                    2 * sx >= 512 + dy && 2 * sx < 1536 - dy;
                int far_hit = dy >= 0 && dy < 512 &&
                    2 * (sx - 56) >= 512 + dy &&
                    2 * (sx - 56) < 1536 - dy;
                pixel = near_hit ? 0xFFE04020U :
                    submits >= 3U && far_hit ? 0xFF20A0E0U : 0xFF101010U;
                if (scenario == 415 && submits == 3U && far_hit)
                    pixel = 0xFF20A0E0U;
            }
#endif
#if GPU_TEST_3D_RCS_CAMERA_FRAME_API
            if (scenario == 420) {
                int32_t sx = (int32_t)(2U * x + 1U);
                int32_t sy = (int32_t)(2U * y + 1U);
                int32_t dy = sy - 256;
                int near_hit = dy >= 0 && dy < 512 &&
                    2 * sx >= 512 + dy && 2 * sx < 1536 - dy;
                int far_hit = dy >= 0 && dy < 512 &&
                    2 * (sx - 56) >= 512 + dy &&
                    2 * (sx - 56) < 1536 - dy;
                if (submits == 4U)
                    pixel = far_hit ? 0xFF20A0E0U : 0xFF101010U;
                else
                    pixel = near_hit ? 0xFFE04020U :
                        submits >= 3U && far_hit ? 0xFF20A0E0U : 0xFF101010U;
            }
            if ((scenario == 423 || scenario == 431) && submits == 3U && i == 0U)
                pixel ^= 1U;
#if GPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED
            if (GPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE &&
                (scenario == 484 || scenario == 485 ||
                 (scenario >= 486 && scenario <= 490)) && submits >= 2U) {
                if (submits <= 3U) {
                    pixel = x >= 176U && x < 336U && y >= 216U && y < 296U ?
                        0xFFE04020U : 0xFF101010U;
                } else if (submits == 4U) {
                    pixel = x >= 216U && x < 296U && y >= 176U && y < 336U ?
                        0xFFE04020U : 0xFF101010U;
                } else {
                    int32_t dx = (int32_t)(2U * x + 1U) - 512;
                    int32_t dy = (int32_t)(2U * y + 1U) - 512;
                    int32_t u = 4 * dx + 3 * dy;
                    int32_t v = -3 * dx + 4 * dy;
                    pixel = u > -800 && u < 800 && v > -400 && v < 400 ?
                        0xFFE04020U : 0xFF101010U;
                }
                if (scenario == 487 && submits == 3U && x == 200U && y == 230U)
                    pixel ^= 1U;
            }
            if (GPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE &&
                ((scenario >= 473 && scenario <= 476) ||
                 (scenario >= 478 && scenario <= 480)) && submits >= 2U) {
                uint32_t near_left = submits % 2U == 0U ? 192U : 224U;
                pixel = x >= near_left && x < near_left + 128U &&
                    y >= 208U && y < 304U ? 0xFFE04020U :
                    x >= 160U && x < 352U && y >= 192U && y < 320U ?
                        0xFF20A0E0U : 0xFF101010U;
                if ((scenario == 475 || scenario == 479) &&
                    submits == 10U && x == 200U && y == 200U)
                    pixel ^= 1U;
            }
            if (GPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE &&
                scenario >= 464 && scenario <= 471 && submits >= 2U) {
                if (submits <= 3U) {
                    uint32_t left = submits == 2U ? 96U : 128U;
                    pixel = y >= 192U && y < 320U && x >= left && x < left + 128U ?
                        0xFFE04020U :
                        submits == 3U && y >= 192U && y < 320U &&
                        x >= 288U && x < 416U ? 0xFF20A0E0U : 0xFF101010U;
                } else if (submits <= 5U) {
                    pixel = x >= 192U && x < 320U && y >= 208U && y < 304U ?
                        0xFF9040C0U :
                        x >= 128U && x < 384U && y >= 160U && y < 352U ?
                        0xFF40C060U : 0xFF101010U;
                    if (((scenario == 468 && submits == 4U) ||
                         (scenario == 469 && submits == 5U)) &&
                        x == 220U && y == 220U)
                        pixel = 0xFF40C060U;
                } else {
                    uint32_t left = submits == 6U ? 208U : 112U;
                    uint32_t right = submits == 6U ? 304U : 400U;
                    uint32_t top = submits == 6U ? 112U : 160U;
                    uint32_t bottom = submits == 6U ? 400U : 352U;
                    pixel = x >= left && x < right && y >= top && y < bottom ?
                        (submits == 6U ? 0xFFE0B030U : 0xFF20B0A0U) : 0xFF101010U;
                    if (((scenario == 470 && submits == 6U) ||
                         (scenario == 471 && submits == 7U)) &&
                        x == 130U && y == 220U)
                        pixel ^= 1U;
                }
                if (scenario == 465 && submits == 3U && x == 300U && y == 200U)
                    pixel ^= 1U;
            }
            if (GPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE &&
                scenario >= 455 && scenario <= 463 &&
                submits >= 2U) {
                uint32_t left = submits == 2U ? 96U : 128U;
                if (submits <= 3U)
                    pixel = y >= 192U && y < 320U && x >= left && x < left + 128U ?
                        0xFFE04020U :
                        submits == 3U && y >= 192U && y < 320U &&
                        x >= 288U && x < 416U ? 0xFF20A0E0U : 0xFF101010U;
                else if (submits <= 5U)
                    pixel = y >= 192U && y < 320U && x < 384U ?
                        (x < 128U ? 0xFF20A0E0U : 0xFFE04020U) : 0xFF101010U;
                else if (submits == 6U) {
                    int32_t sx = (int32_t)(2U * x + 1U);
                    int32_t dy = (int32_t)(2U * y + 1U) - 384;
                    pixel = dy >= 0 && dy < 256 &&
                        4 * sx >= 1536 - dy && 4 * sx < 2560 + dy ?
                        0xFF40C060U : 0xFF101010U;
                    if (scenario == 461 && x == 256U && y == 256U)
                        pixel ^= 1U;
                } else {
                    pixel = y >= 192U && y < 320U && x >= 128U && x < 384U ?
                        (x < 299U ? 0xFFE04020U : 0xFF20A0E0U) : 0xFF101010U;
                    if (scenario == 462 && submits == 7U && x == 160U && y == 256U)
                        pixel = 0xFF20A0E0U;
                    if (scenario == 463 && submits == 8U && x == 340U && y == 256U)
                        pixel = 0xFFE04020U;
                }
                if (((scenario == 456 && submits == 2U) ||
                     (scenario == 458 && submits == 3U)) && i == 0U)
                    pixel ^= 1U;
                if (((scenario == 459 && submits == 4U) ||
                     (scenario == 460 && submits == 5U)) &&
                    y >= 192U && y < 320U && x >= 128U && x < 192U)
                    pixel = 0xFF20A0E0U;
            }
            if ((scenario == 450 || scenario == 454) && submits >= 2U) {
                int32_t sx = (int32_t)(2U * x + 1U);
                int32_t sy = (int32_t)(2U * y + 1U);
                int32_t dy = sy - 256;
                int near_hit = dy >= 0 && dy < 512 &&
                    2 * sx >= 512 + dy && 2 * sx < 1536 - dy;
                int far_hit = dy >= 0 && dy < 512 &&
                    2 * (sx - 56) >= 512 + dy &&
                    2 * (sx - 56) < 1536 - dy;
                pixel = (scenario != 454 || submits >=
                    (GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT ? 2U : 3U)) && near_hit ?
                    0xFFE04020U : far_hit ? 0xFF20A0E0U : 0xFF101010U;
            }
                if (scenario == 453 && submits ==
                    (GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT ? 2U : 3U) && i == 0U)
                pixel ^= 1U;
#endif
#if GPU_TEST_3D_RCS_CAMERA_BATCH_PROBE
            if ((scenario == 440 || scenario == 441 || scenario == 443) && submits >= 2U) {
                int32_t sx = (int32_t)(2U * x + 1U);
                int32_t sy = (int32_t)(2U * y + 1U);
                int32_t dy = sy - 256;
                int near_hit = dy >= 0 && dy < 512 &&
                    2 * sx >= 512 + dy && 2 * sx < 1536 - dy;
                int far_hit = dy >= 0 && dy < 512 &&
                    2 * (sx - 56) >= 512 + dy &&
                    2 * (sx - 56) < 1536 - dy;
                pixel = near_hit ? 0xFFE04020U :
                    far_hit ? 0xFF20A0E0U : 0xFF101010U;
                if (scenario == 441 && i == 0U)
                    pixel ^= 1U;
            }
#endif
#endif
#else
            if (scenario == 0)
                assert(pixel == runtime_reference_pixel(x, y));
            if (scenario == 79 || scenario == 80)
                pixel = runtime_integer_rgb_pixel(x, y);
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_PAIR
            if (scenario == 81 || scenario == 82)
                pixel = runtime_pair_pixel(x, y, scenario == 82);
#endif
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH
            if (scenario == 83 || scenario == 183)
                pixel = runtime_depth_pixel(x, y);
            if (scenario == 183 && x >= 160U && y >= 128U && x + y < 447U)
                pixel = 0xFF20A0E0U; /* Negative control: later (far) triangle wins. */
#endif
#if GPU_TEST_3D_RCS_RUNTIME_CUBE
            if (scenario == 184 || scenario == 185 ||
                (GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES && scenario >= 186))
                pixel = runtime_cube_pixel(x, y);
#if GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES
            if (scenario == 186 && submits == 2 && i == 262143U)
                pixel ^= 1U;
#endif
            if (scenario == 185 &&
                x == (GPU_TEST_3D_RCS_RUNTIME_CUBE_PERSPECTIVE ? 330U :
                    GPU_TEST_3D_RCS_RUNTIME_CUBE_ROTATE ? 128U : 256U) &&
                y == (GPU_TEST_3D_RCS_RUNTIME_CUBE_PERSPECTIVE ? 330U :
                    GPU_TEST_3D_RCS_RUNTIME_CUBE_ROTATE ? 384U : 256U))
                pixel = GPU_TEST_3D_RCS_RUNTIME_CUBE_PERSPECTIVE ?
                    0xFF40C060U : 0xFFC09030U; /* A removed or hidden face must not be visible. */
#endif
#if GPU_TEST_3D_RCS_RUNTIME_MESH
            if (scenario == 184 || scenario == 185 ||
                (GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS && scenario >= 186 && scenario <= 188) ||
                (GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES && scenario >= 186 && scenario <= 189) ||
                (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE &&
                    scenario >= 300 && scenario <=
                        (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX ? 386 :
                            GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE ? 361 :
                            GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR ? 339 : 319)))
                pixel = runtime_mesh_pixel(x, y);
#if GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES
            if (scenario == 186 && submits == 2 && i == 262143U)
                pixel ^= 1U;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
            if (scenario == 310 && submits == 3U && i == 262143U)
                pixel ^= 1U;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
            if (scenario == 331 && submits == 4U && i == 262143U)
                pixel ^= 1U;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
            if (scenario == 354 && submits == 5U && i == 262143U)
                pixel ^= 1U;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
            if (scenario == 376 && submits == 6U && i == 262143U)
                pixel ^= 1U;
#endif
#endif
#endif
#endif
#endif
            if (scenario == 185 && x == (GPU_TEST_3D_RCS_CAMERA_MESH_DEMO ? 256U :
                    GPU_TEST_3D_RCS_RUNTIME_MESH_CLIP ? 0U : 256U) &&
                y == (GPU_TEST_3D_RCS_CAMERA_MESH_DEMO ? 200U :
                    GPU_TEST_3D_RCS_RUNTIME_MESH_CLIP ? 64U : 200U))
                pixel = 0xFF9040C0U;
#endif
#endif
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_512
            if (scenario == 80 && i == 262143U)
                pixel ^= 1U;
#endif
#endif
            target[i] = pixel;
        }
#if GPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE
        if ((scenario == 414 || scenario == 415) && submits == 2U)
            *dma_pointer(0x40000000ULL + tk3d_camera_replay6_page(0U)) = 0x3F123456U;
        if (scenario == 416 && submits == 2U)
            tk3d_camera_replay6.batch_words[draw + 14U] &= ~1U;
#endif
#if GPU_TEST_3D_RCS_CAMERA_FRAME_API
        if (((scenario >= 420 && scenario <= 425) ||
             (scenario >= 430 && scenario <= 432) ||
             (scenario >= 440 && scenario <= 443) ||
             (scenario >= 450 && scenario <= 454)) && submits >= 2U)
            *dma_pointer(0x40000000ULL + tk3d_camera_replay6_page(0U)) = 0x3F123456U;
#endif
        for (i = 0; i < n * 8U; i++)
            capture[i] = runtime_vertices[i];
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
        if (scenario == 311 && submits == 3U)
            capture[0] ^= 1U;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
        if (scenario == 332 && submits == 4U)
            capture[0] ^= 1U;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
        if (scenario == 355 && submits == 5U)
            capture[0] ^= 1U;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
        if (scenario == 377 && submits == 6U)
            capture[0] ^= 1U;
#endif
#endif
#endif
#endif
        *capture_offset = n * 32U;
        for (i = 0; i < 6; i++) {
            uint64_t before =
                ((uint64_t)regs[(tk3d_triangle_counters[i].offset + 4) / 4] << 32) |
                regs[tk3d_triangle_counters[i].offset / 4];
            uint64_t after = before + (i == 0 || i == 2 ? n :
                i == 5 ? tk3d_runtime_triangle_covered : n / 3U);
            regs[tk3d_triangle_counters[i].offset / 4] = after;
            regs[(tk3d_triangle_counters[i].offset + 4) / 4] =
                (uint32_t)(after >> 32);
        }
        *completion =
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
            (scenario == 314 && submits == 3U) ? 9U :
            (scenario == 315 && submits == 3U) ? 0U :
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
            (scenario == 334 && submits == 4U) ? 9U :
            (scenario == 335 && submits == 4U) ? 0U :
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
            (scenario == 357 && submits == 5U) ? 9U :
            (scenario == 358 && submits == 5U) ? 0U :
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
            (scenario == 379 && submits == 6U) ? 9U :
            (scenario == 380 && submits == 6U) ? 0U :
#endif
#endif
#endif
#endif
            GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES ? submits : 1U;
        completion[1] = 0;
        return;
    }
#endif
#if GPU_TEST_3D_RCS_CUBE_COLORS || GPU_TEST_3D_RCS_TRIANGLE_COLOR
    count += 38;
    assert(count == 668 && batch[count - 1] == 0x05000000);
#else
    assert(count == 630 && batch[count - 1] == 0x05000000);
#endif
#if !GPU_TEST_3D_RCS_CUBE_COLORS
    assert(batch[count - 23] == 0x680B0001);
    assert(batch[count - 22] == 0x780C0000);
#endif
    assert(batch[count - 20] == 0x7B000005);
#if GPU_TEST_3D_RCS_CUBE_COLORS
    assert(batch[count - 18] == 6 && batch[count - 17] == 12);
#else
    assert(batch[count - 18] == SHAPE_VERTICES && batch[count - 16] == 1);
#endif
    for (i = 0; i < tk3d_triangle.batch.dword_count; i++) {
        unsigned dst = i < insertion ? i : i + 8;
        uint32_t expected = tk3d_triangle.batch.words[i];
        if (i >= vf) dst++;
        if (i >= sol) dst += 48;
        if (i == tk3d_triangle.plan.spans[12].destination_dword + 2)
            expected |= 1U << 10;
        if (i == tk3d_triangle.plan.spans[13].destination_dword + 1 ||
            i == tk3d_triangle.plan.spans[13].destination_dword + 10)
            expected |= 1U << 10;
        if (i == tk3d_triangle.plan.spans[14].destination_dword + 1)
            expected |= 1U << 31;
#if GPU_TEST_3D_CUBE_REPEAT_HIRES || GPU_TEST_3D_CUBE_HIRES
        if (i == tk3d_triangle.plan.spans[1].destination_dword + 2)
            expected = ((TEST_TARGET_WIDTH - 1) << 16) | (TEST_TARGET_WIDTH - 1);
#endif
        if (i == tk3d_triangle.plan.spans[19].destination_dword + 14)
            expected |= 1U << 7;
#if GPU_TEST_3D_RCS_CUBE
        if (i == tk3d_triangle.plan.spans[17].destination_dword + 4)
            expected = 288;
        if (i == tk3d_triangle.plan.spans[19].destination_dword + 2)
#if GPU_TEST_3D_RCS_CUBE_COLORS
            expected = 6;
#else
            expected = 18;
#endif
#endif
#if GPU_TEST_3D_RCS_CUBE_COLORS
        if (i >= tk3d_triangle.plan.spans[19].destination_dword + 7) dst += 38;
#endif
        assert(batch[dst] == expected);
    }
    for (i = 0; i < 8; i++) assert(batch[insertion + i] ==
        tk3d_triangle.transition.temporary_words[i / 2][i % 2]);
    assert(batch[sol + 57] & (1U << 10));
    assert(batch[sol + 66] & (1U << 10));
    assert(batch[tk3d_triangle.plan.spans[14].destination_dword + 57] & (1U << 31));
    assert(batch[tk3d_triangle.plan.spans[12].destination_dword + 10] == 0x04000400);
    for (i = 0; i < 4; i++) {
        uint32_t base = sol + 8 + i * 8;
        assert(batch[base] == 0x78600006U + (i << 16));
        assert(batch[base + 1] == ((6U << 22) | (i == 0 ? 0x80300000U : 0U)));
        assert(batch[base + 2] == (i == 0 ? tk3d_triangle.sync.scratch_address + 256 : 0));
        assert(batch[base + 3] == 0 && batch[base + 6] == 0 && batch[base + 7] == 0);
        assert(batch[base + 4] == (i == 0 ? SHAPE_CAPTURE_BYTES / 4 - 1 : 0U));
        assert(batch[base + 5] == (i == 0 ? tk3d_triangle.sync.scratch_address + SHAPE_COUNTER : 0));
    }
    assert(batch[sol + 40] == 0x79170003 && batch[sol + 41] == 1);
    assert(batch[sol + 42] == 1 && batch[sol + 43] == 0x1F && batch[sol + 44] == 0);
    assert(batch[sol + 45] == 0x7A000004 && batch[sol + 46] == 1U << 20);
    for (i = 47; i < 51; i++) assert(batch[sol + i] == 0);
    assert(batch[sol + 51] == 0x781E0003 && batch[sol + 52] == 0x82000000);
    assert(batch[sol + 53] == 0 && batch[sol + 54] == 16 && batch[sol + 55] == 0);
    assert(batch[count - 6] & (1U << 7));
    assert(batch[vb] == 0x78080003);
    assert(batch[vb + 3] == 0 && batch[vb + 4] == SHAPE_VERTICES * 16);
    assert((batch[vb + 2] & 4095) == 64);
    assert(batch[vb + 2] ==
        tk3d_triangle.request.virtual_base + tk3d_triangle.vertex.offset);
    vertices = dma_pointer(ppgtt_address(pml4, batch[vb + 2]));
#if GPU_TEST_3D_RCS_CUBE
    {
        static struct i915_tkernel_3d_rcs_cube_candidate cube;
        assert(i915_tkernel_3d_build_rcs_cube_candidate(&tk3d_triangle_metadata, 64, &cube) == 0);
        assert(!memcmp(vertices, cube.vertices, 288));
    }
#if GPU_TEST_3D_RCS_CUBE_COLORS
    {
        unsigned face, word;
        unsigned primitive = tk3d_triangle.plan.spans[19].destination_dword + 57;
        unsigned ps = tk3d_triangle.plan.spans[11].destination_dword + 8;
        for (face = 1; face < 3; face++) {
            unsigned start = primitive + 7 + (face - 1) * 19;
            const uint32_t *shader = &tk3d_triangle.graphics.words[0][32 + face * 32];
            for (word = 0; word < 12; word++)
                assert(batch[start + word] == batch[ps + word] +
                    ((word == 1 || word == 10) ? face * 128 : 0));
            for (word = 0; word < 7; word++)
                assert(batch[start + 12 + word] ==
                    (word == 3 ? face * 6 : batch[primitive + word]));
            for (word = 0; word < 28; word++) {
                uint32_t expected = tk3d_triangle_ps[word];
                if (word == 1 || word == 17) expected = 0x00010000;
                if (word == 1 + face * 2 || word == 17 + face * 2) expected = 0x3F810000;
                assert(shader[word] == expected);
            }
        }
    }
#endif
#else
    for (i = 0; i < 12; i++)
        assert(vertices[i] == tk3d_triangle.vertex.words[i]);
#endif
    for (i = 0; i < SHAPE_VERTICES; i++)
        assert(vertices[i * 4 + 3] == 0x3F800000);
    for (i = 0; i < 6; i++) {
        uint64_t before = ((uint64_t)regs[(tk3d_triangle_counters[i].offset + 4) / 4] << 32) |
            regs[tk3d_triangle_counters[i].offset / 4];
        uint64_t after = before + (i == 0 || i == 2 ? 3 : i == 5 ?
            (scenario == 43 ? 0 : 1128) : 1);
        regs[tk3d_triangle_counters[i].offset / 4] = after;
        regs[(tk3d_triangle_counters[i].offset + 4) / 4] = after >> 32;
    }
    for (i = 0; i < tk3d_triangle.request.mapping_count; i++) {
        uint64_t va = tk3d_triangle.request.mappings[i].virtual_address;
        uint64_t pa = tk3d_triangle.request.mappings[i].physical_address;
        assert(ppgtt_address(pml4, va) == pa);
    }
    for (i = 0; i < 4; i++) {
        uint32_t *page = dma_pointer(ppgtt_address(pml4,
            tk3d_triangle.request.virtual_base + tk3d_triangle.graphics.offsets[i]));
        for (j = 0; j < 1024; j++)
            assert(page[j] == tk3d_triangle.graphics.words[i][j]);
    }
    {
        struct i915_tkernel_3d_rcs_surface_fields canonical;
        uint32_t *surface = dma_pointer(ppgtt_address(pml4,
            tk3d_triangle.layout.surface_base + tk3d_triangle.layout.surface_state_offset));
        uint32_t *binding = dma_pointer(ppgtt_address(pml4,
            tk3d_triangle.layout.binding_pool_base + tk3d_triangle.layout.binding_table_offset));
        struct i915_gpu_engine_memory_plan memory;
        assert(i915_gpu_engine_plan_dma_memory(0x02000000,
            I915_TKERNEL_3D_RCS_CAPACITY, &memory) == 0);
        assert(i915_tkernel_3d_build_rcs_surface_fields(&memory, &canonical) == 0);
        assert(((canonical.words[0] >> 18) & 511) == 233); /* Public XRGB unchanged */
        assert(*binding == tk3d_triangle.layout.surface_state_offset);
        for (i = 0; i < I915_TKERNEL_3D_RCS_SURFACE_DWORDS; i++) {
            uint32_t expected = i == 0 ?
                (canonical.words[0] & ~(511U << 18)) | (192U << 18) : canonical.words[i];
#if GPU_TEST_3D_CUBE_REPEAT_HIRES || GPU_TEST_3D_CUBE_HIRES
            if (i == 2) expected = ((TEST_TARGET_WIDTH - 1) << 16) | (TEST_TARGET_WIDTH - 1);
            if (i == 3) expected = TEST_TARGET_WIDTH * 4 - 1;
#endif
            assert(surface[i] == expected);
        }
    }
    {
        uint32_t *page = dma_pointer(ppgtt_address(pml4,
            tk3d_triangle.viewport.candidate.dynamic_base));
        for (j = 0; j < 1024; j++) assert(page[j] == tk3d_triangle.viewport.words[j]);
    }
    assert(*completion == 0 && completion[1] == 0);
    assert(batch[count - 5] == tk3d_triangle.completion.completion_address);
    assert(batch[count - 3] == 1 && batch[count - 2] == 0);
    for (i = 0; i < TEST_TARGET_PIXELS; i++)
        assert(target[i] == I915_TKERNEL_3D_TEST_BACKGROUND);
    for (i = 0; i < SHAPE_CAPTURE_BYTES / 4; i++) assert(capture[i] == 0x7FC00001);
    assert(*capture_offset == UINT32_MAX);
    if (scenario != 51) {
        for (i = 0; i < SHAPE_VERTICES * 4; i++)
            capture[i] = vertices[
                scenario == 55 ? ((i / 4 + 1) % SHAPE_VERTICES) * 4 + i % 4 : i];
        *capture_offset = scenario == 53 ? 64 : SHAPE_VERTICES * 16;
        if (scenario == 52) capture[3] = 0; /* Invalid W */
        if (scenario == 54) capture[SHAPE_VERTICES * 4] = 0;
    }
    if (scenario == 0 || scenario == 49 || scenario == 77 || scenario == 78 ||
        scenario >= 51 ||
        (scenario >= 42 && scenario <= 45)) {
        /* Mock GPU output only; never used by the production executor. */
        for (i = 0; i < TEST_TARGET_PIXELS; i++) {
            unsigned x = i % TEST_TARGET_WIDTH, y = i / TEST_TARGET_WIDTH;
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API
            target[i] = tk3d_vertex_color_test_pixel(x, y);
#elif GPU_TEST_3D_RCS_CUBE
            int dx = (int)(2 * x + 1) - 64, dy = (int)(2 * y + 1) - 64;
            if (dx < 0) dx = -dx;
            if (dy < 0) dy = -dy;
            if (dx < 32 && 2 * dy + dx < 64)
#else
            if (x >= 8 && y >= 8 && x + y < 63)
#endif
                target[i] = I915_TKERNEL_3D_TEST_COLOR;
#if GPU_TEST_3D_RCS_CUBE_COLORS
            target[i] = mock_cube_pixel(x, y);
#endif
        }
        if (scenario == 42) target[TEST_TARGET_PIXELS - 1] ^= 1;
        if (scenario == 43)
            for (i = 0; i < TEST_TARGET_PIXELS; i++) target[i] = I915_TKERNEL_3D_TEST_BACKGROUND;
        if (scenario == 56 || scenario == 58) {
            for (i = 0; i < 4096; i++)
                if (target[i] != I915_TKERNEL_3D_TEST_BACKGROUND) target[i] &= 0x00FFFFFF;
        }
#if GPU_TEST_3D_RCS_CUBE_COLORS
        if (scenario == 63 || scenario == 64) {
            for (i = 0; i < 4096; i++) {
                if (target[i] == 0xFF00FF00) target[i] =
                    scenario == 63 ? 0xFF0000FF : 0xFFFF0000;
                else if (target[i] == 0xFF0000FF) target[i] =
                    scenario == 63 ? 0xFF00FF00 : 0xFFFF0000;
            }
        }
#endif
        if (scenario == 57) target[4095] ^= 0xFF000000U;
        if (scenario == 58) target[4095] ^= 1U;
        completion[1] = scenario == 44 ? 1 : 0;
        if (scenario != 45) *completion = 1;
    }
    if (scenario == 2) *completion = 0xBAD;
#if GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS
    remember_first();
#elif GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS
    remember_first();
    if (scenario == 75 || scenario == 76)
        ((uint32_t *)((uint8_t *)0x40000000 +
            tk3d_second.offsets[scenario == 75 ? 21 : 20]))[0] ^= 1;
#endif
}
'''

TRIANGLE_CASES = CASES[:CASES.index("    if (scenario >= 25")] + r'''
    memset(dma, 0xA5, 0x800000);
    regs[0xC000 / 4] = 1;
    regs[0x209C / 4] = 0x200;
    regs[0x2234 / 4] = 1;
    if (scenario == 49) {
        regs[0x2310 / 4] = 0xFFFFFFFEU;
        regs[0x2314 / 4] = 4;
    }
    result = i915_tkernel_3d_execute_rcs_store_once();
    assert(depth == 0 && guard);
    if (scenario == 0 || scenario == 49 || scenario == 55 || scenario == 77 ||
        scenario == 78 || scenario == 79 || (scenario >= 81 && scenario <= 83) ||
        scenario == 184) {
        assert(result == 0 && submits == 1 && retained == 1 && !errors);
        assert(triangle_passes == 1 && compared == 4096 && covered == 1128 && !mismatches);
#if !GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API
        assert(red_pixels == 1128 && background_pixels == 2968 && !other_pixels);
#endif
        assert(counter_after == 6);
        assert(counter_low[0] == (scenario == 49 ? 1U : 3U));
        assert(counter_high[0] == (scenario == 49 ? 5U : 0U));
        assert(counter_low[2] == 3 &&
            counter_low[5] == (scenario == 78 ? 1176U : 1128U));
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API
        assert(captured_vertices == (scenario == 184 ? SHAPE_VERTICES :
            scenario >= 81 && scenario <= 83 ? 6U : 3U));
        assert(capture_bytes == captured_vertices * 32U && !capture_guards);
#else
        assert(captured_vertices == 3 && capture_bytes == 48 && !capture_guards);
#endif
        assert(!rgb_mismatches && !alpha_only_mismatches);
        assert(tk3d_triangle.batch.execution_permitted == 0);
        assert(tk3d_triangle.batch.missing_dependencies == 0x3F);
    }
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_512
    else if (scenario == 80 || scenario == 183 || scenario == 185) {
        assert(result == I915_TKERNEL_3D_ERR_MISMATCH && submits == 1 && retained == 1);
        assert(compared == 262144 && mismatches == (scenario == 183 ? 12720U : 1U) &&
            rgb_mismatches == mismatches);
        assert(!hdmi_starts && !hdmi_vblanks && !hdmi_held);
    }
#endif
#if GPU_TEST_3D_RCS_PRESENT
    else if (scenario >= 59 && scenario <= 62) {
        assert(result != 0 && errors > 0 && submits == 1 && retained == 1);
        assert(triangle_passes == 1 && !mismatches && !hdmi_held);
        assert(hdmi_starts == (scenario <= 60 ? 1U : 0U));
        assert(hdmi_vblanks == (scenario == 60 ? 1U : 0U));
    }
#endif
    else {
        assert(result != 0 && errors > 0);
        assert(!triangle_passes);
        if (scenario == 42) assert(compared == 4096 && mismatches == 1);
        if (scenario == 43) assert(compared == 4096 && mismatches == 1128);
        if (scenario == 42) assert(red_pixels == 1128 && background_pixels == 2967 && other_pixels == 1);
        if (scenario == 43) assert(!red_pixels && background_pixels == 4096 && !other_pixels);
        if (scenario == 42) assert(rgb_mismatches == 1 && !alpha_only_mismatches);
        if (scenario == 43) assert(rgb_mismatches == 1128 && !alpha_only_mismatches);
        if (scenario >= 56) {
            assert(compared == 4096 && result == I915_TKERNEL_3D_ERR_MISMATCH);
            assert(rgb_mismatches == (scenario == 58 ? 1U : 0U));
            assert(alpha_only_mismatches == (scenario == 57 ? 1U : 1128U));
            assert(mismatches == rgb_mismatches + alpha_only_mismatches);
        }
        if (scenario == 47 || scenario == 50) assert(!submits);
        if (scenario == 50) assert(counter_reads == 8);
        if (scenario >= 51 && scenario <= 54) {
            assert(compared == 4096 && mismatches == 0);
            assert(result == I915_TKERNEL_3D_ERR_MISMATCH);
            if (scenario == 51) assert(captured_vertices == 0 && capture_bytes == UINT32_MAX);
            if (scenario == 52) assert(captured_vertices == 2);
            if (scenario == 53) assert(capture_bytes == 64);
            if (scenario == 54) assert(capture_guards == 1);
        }
        if (scenario >= 34 && scenario <= 40) {
            assert(!writes && !submits && !retained);
        } else {
            assert(retained == 1 && gpu_engine_reset_recovery);
        }
    }
    if (submits) {
        assert(guard(I915_GPU_LIFECYCLE_INIT) != 0);
        assert(guard(I915_GPU_LIFECYCLE_SHUTDOWN) != 0);
    }
#if GPU_TEST_3D_RCS_PRESENT
#if GPU_TEST_3D_RCS_RUNTIME_CUBE_ROTATE
    if (scenario == 184)
        assert(hdmi_starts == 1 && hdmi_vblanks == 120 &&
            playback_delays == 120 && playback_presents == 119);
    else
#endif
    if (result == 0)
        assert(hdmi_starts == 1 && hdmi_vblanks == 1 && hdmi_held == 1);
    else if (scenario < 59)
        assert(!hdmi_starts && !hdmi_vblanks && !hdmi_held);
#else
    assert(!hdmi_starts && !hdmi_vblanks && !hdmi_held);
#endif
    if (scenario == 6) assert(delays == 1000);
    previous_writes = writes;
    assert(i915_tkernel_3d_execute_rcs_store_once() != 0);
    assert(writes == previous_writes && depth == 0);
    assert(munmap(dma, 0x800000) == 0);
    assert(munmap(directory, 12288) == 0);
    assert(munmap(alias, 0x800000) == 0);
    return 0;
}
'''


FINITE_SUBMIT_CHECKS = r'''
#if GPU_TEST_3D_RCS_CSB_TRACK
#define TEST_REQUEST(frame) tk3d_requests[tk3d_request_slot(frame)]
#endif
#if GPU_TEST_3D_RCS_CSB_TRACK && !defined(COMPILE_I386)
static void check_request_binding_guards(volatile uint8_t *dma) {
    static uint8_t tracker_saved[sizeof(tk3d_csb_tracker)];
    static uint8_t requests_saved[sizeof(tk3d_requests)];
    static uint8_t pending_saved[sizeof(tk3d_csb_tracker)];
    uint32_t frame = TK3D_ROTATE_FRAMES, offset = tk3d_frames[frame - 2].offsets[21];
    volatile uint32_t *completion = (volatile uint32_t *)(dma + offset);
    uint32_t saved_completion[2] = {completion[0], completion[1]};
    uint64_t descriptor = tk3d_frames[frame - 2].descriptor;
    unsigned before_writes = writes, before_errors = errors;
#if GPU_TEST_3D_CUBE_DEMO
    enum tk3d_run_state saved_run_state = tk3d_run.state;
    /* Exercise binding validation independently of the terminal-state gate. */
    tk3d_run.state = TK3D_RUN_RUNNING;
#endif
    memcpy(tracker_saved, &tk3d_csb_tracker, sizeof(tracker_saved));
    memcpy(requests_saved, tk3d_requests, sizeof(requests_saved));
    assert(tk3d_begin_request(dma, frame, descriptor, offset, frame) != 0);
    assert(tk3d_verify_request(dma, frame) != 0);
    assert(!memcmp(tracker_saved, &tk3d_csb_tracker, sizeof(tracker_saved)));
    assert(!memcmp(requests_saved, tk3d_requests, sizeof(requests_saved)));
    tk3d_csb_tracker.frame = frame - 1;
    tk3d_csb_tracker.head = (tk3d_csb_tracker.head + 10) % 12;
    tk3d_csb_tracker.ports.schedule_out_count--;
    tk3d_csb_tracker.ports.schedule_out_mask[0] &= ~(1U << (frame - 1));
    memset(&tk3d_requests[frame - 1], 0, sizeof(tk3d_requests[frame - 1]));
    completion[0] = 0;
    memcpy(pending_saved, &tk3d_csb_tracker, sizeof(pending_saved));
    assert(tk3d_begin_request(dma, 0, descriptor, offset, frame) != 0);
    assert(tk3d_begin_request(dma, frame + 1, descriptor, offset, frame) != 0);
    assert(tk3d_begin_request(dma, frame, descriptor ^ 0x1000, offset, frame) != 0);
    assert(tk3d_begin_request(dma, frame, descriptor, offset + 4096, frame) != 0);
    assert(tk3d_begin_request(dma, frame, descriptor, offset, frame - 1) != 0);
    completion[1] = 1;
    assert(tk3d_begin_request(dma, frame, descriptor, offset, frame) != 0);
    completion[1] = 0;
    completion[0] = frame;
    assert(tk3d_begin_request(dma, frame, descriptor, offset, frame) != 0);
    completion[0] = 0;
    assert(!memcmp(pending_saved, &tk3d_csb_tracker, sizeof(pending_saved)));
    assert(!tk3d_requests[frame - 1].generation);
    assert(tk3d_begin_request(dma, frame, descriptor, offset, frame) == 0);
    assert(tk3d_begin_request(dma, frame, descriptor, offset, frame) != 0);
    assert(tk3d_track_csb(tk3d_csb_tracker.words, (tk3d_csb_tracker.head + 2) % 12,
        frame) != 0);
    assert(tk3d_verify_request(dma, frame) != 0);
    completion[0] = frame - 1;
    assert(tk3d_verify_request(dma, frame) != 0);
    completion[0] = frame;
    completion[1] = 1;
    assert(tk3d_verify_request(dma, frame) != 0);
    completion[1] = 0;
    tk3d_requests[frame - 1].generation++;
    assert(tk3d_verify_request(dma, frame) != 0);
    tk3d_requests[frame - 1].generation--;
    tk3d_requests[frame - 1].completion_offset += 4096;
    assert(tk3d_verify_request(dma, frame) != 0);
    tk3d_requests[frame - 1].completion_offset -= 4096;
    tk3d_requests[frame - 1].descriptor ^= 0x1000;
    assert(tk3d_verify_request(dma, frame) != 0);
    tk3d_requests[frame - 1].descriptor ^= 0x1000;
    assert(!tk3d_requests[frame - 1].verified);
    assert(tk3d_verify_request(dma, frame) == 0);
    assert(tk3d_verify_request(dma, frame) != 0);
    assert(!tk3d_requests[frame - 1].event_pair_seen);
    assert(writes == before_writes && errors == before_errors + 18);
    memcpy(&tk3d_csb_tracker, tracker_saved, sizeof(tracker_saved));
    memcpy(tk3d_requests, requests_saved, sizeof(requests_saved));
    completion[0] = saved_completion[0];
    completion[1] = saved_completion[1];
#if GPU_TEST_3D_CUBE_DEMO
    tk3d_run.state = saved_run_state;
#endif
}
#endif
#if GPU_TEST_3D_RCS_CSB_TRACE && !GPU_TEST_3D_RCS_CSB_TRACK && !defined(COMPILE_I386)
static void check_captured_csb_trace(void) {
    /* Observed 2026-10-30: each RCS0 ID enters from idle, then exits to idle. */
    static const uint32_t captured_enter_low[16] = {
        0x00008001, 0x00010001, 0x00018001, 0x00020001,
        0x00028001, 0x00030001, 0x00038001, 0x00040001,
        0x00048001, 0x00050001, 0x00058001, 0x00060001,
        0x00068001, 0x00070001, 0x00078001, 0x00080001
    };
    struct i915_gpu_engine_csb_batch batch = {0};
    struct i915_gpu_engine_csb_result decoded;
    struct i915_tkernel_3d_rcs_csb_ports ports;
    unsigned id, slot, before = writes;
    uint64_t generation = tk3d_triangle.pool.generation;
    assert(i915_tkernel_3d_init_rcs_csb_ports(generation, &ports) == 0);
    batch.generation = generation;
    batch.head = 11;
    for (id = 1; id <= 16; id++) {
        for (slot = 0; slot < 12; slot++) batch.entries[slot] = UINT64_MAX;
        slot = (batch.head + 1) % 12;
        batch.entries[slot] = 0x03FF800000000000ULL | captured_enter_low[id - 1];
        slot = (slot + 1) % 12;
        batch.entries[slot] = ((uint64_t)(captured_enter_low[id - 1] & ~1U) << 32) |
            0x03FF8000;
        batch.write_pointer = slot;
        ports.pending_count = 1;
        ports.pending_context_ids[0] = id;
        assert(i915_tkernel_3d_process_rcs_csb_batch(generation, &batch,
            &tk3d_triangle.pool, &ports, &decoded) == 0);
        assert(decoded.events_consumed == 2 && decoded.queue_promotions == 1);
        assert(decoded.events[0].context_to == id && decoded.events[0].context_away == 2047);
        assert(decoded.events[1].context_to == 2047 && decoded.events[1].context_away == id);
        assert(!ports.active_count && !ports.pending_count && ports.schedule_out_count == id);
        assert(ports.schedule_out_mask[0] == (1U << id) - 1);
        assert(decoded.missing_dependencies && !decoded.execution_permitted);
        batch.head = decoded.next_head;
    }
    assert(writes == before);
}
#endif
static uint32_t consumed[TK3D_ROTATE_FRAMES][TK3D_SECOND_PAGES][1024];
static unsigned consumed_count;
#if GPU_TEST_3D_RCS_CSB_TRACK
static void advance_request_events(void) {
    uint32_t *hwsp = (uint32_t *)(uintptr_t)(0x40000000 + tk3d_frames[0].original[0]);
    unsigned enter = (tk3d_csb_tracker.head + 1) % 12, leave = (enter + 1) % 12;
    if ((scenario == 160 || scenario == 161 || scenario == 220 || scenario == 221) &&
        event_waits == 3)
        hwsp[47] = leave;
    if ((scenario == 167 || scenario == 223) && event_waits == 3)
        regs[0x209C / 4] = 0x200;
    if (scenario == 168) hwsp[47] = (leave + 1) % 12;
    if (scenario == 169) hwsp[47] = 12;
    memcpy(consumed[0][0], hwsp, 4096);
}
static void inject_exit_fault(void) {
    uint32_t *completion = (uint32_t *)(uintptr_t)
        (0x40000000 + tk3d_requests[2].completion_offset);
    if (scenario < 150 || scenario > 159) return;
    exit_fault_active = 1;
    if (scenario == 151) completion[0] = 2;
    if (scenario == 152) completion[1] = 1;
    if (scenario == 153) tk3d_requests[2].descriptor ^= 0x1000;
    if (scenario == 154) tk3d_requests[2].completion_offset += 4096;
    if (scenario == 155) tk3d_requests[2].verified = 0;
    memcpy(consumed[2][21], completion, 4096);
}
static void check_bound_submit(void) {
    const struct i915_tkernel_3d_rcs_csb_ports *ports = tk3d_request_ports(submits + 1);
    assert(ports->pending_count == 1);
    assert(ports->pending_context_ids[0] ==
        (submits >= TEST_FINITE_FRAMES ? TEST_FINITE_FRAMES : submits + 1));
    assert(TEST_REQUEST(submits + 1).generation == 7 &&
        TEST_REQUEST(submits + 1).token == submits + 1 &&
        !TEST_REQUEST(submits + 1).verified && !TEST_REQUEST(submits + 1).event_pair_seen);
    assert(TEST_REQUEST(submits + 1).descriptor ==
        (((uint64_t)regs[0x2514 / 4] << 32) | (regs[0x2510 / 4] & ~4U)));
}
static void emulate_csb_events(void) {
    uint32_t *hwsp = (uint32_t *)(uintptr_t)(0x40000000 + tk3d_frames[0].original[0]);
    unsigned enter = (hwsp[47] + 1) % 12, leave = (enter + 1) % 12;
    unsigned context = regs[0x2514 / 4] >> 5;
    hwsp[16 + enter * 2] = (context << 15) | 1;
    hwsp[17 + enter * 2] = 0x03FF8000;
    hwsp[16 + leave * 2] = 0x03FF8000;
    hwsp[17 + leave * 2] = context << 15;
    hwsp[47] = leave;
    if (submits == 3) {
        if (scenario == 140) hwsp[47] = enter;
        if (scenario == 141) hwsp[47] = (leave + 1) % 12;
        if (scenario == 142) hwsp[16 + enter * 2] ^= 0x8000;
        if (scenario == 143) hwsp[17 + leave * 2] ^= 0x8000;
        if (scenario == 144) hwsp[16 + ((leave + 1) % 12) * 2] ^= 1;
        if (scenario == 145) hwsp[17 + leave * 2] |= 1;
        if (scenario == 146) hwsp[16 + enter * 2] |= 8;
        if (scenario == 147) hwsp[16 + enter * 2] &= ~1U;
        if (scenario >= 160 && scenario <= 169 && scenario != 167)
            hwsp[47] = scenario == 161 || scenario == 163 ?
                enter : tk3d_csb_tracker.head;
        if (scenario == 167) regs[0x209C / 4] = 0;
    }
    if ((scenario == 187 && submits == 17) || (scenario == 217 && submits == TEST_REQUESTS) ||
        ((scenario == 243 || scenario == 253) && submits == TEST_REPLAY_FAULT_FRAME) ||
        (scenario == 276 && submits == 31))
        hwsp[17 + leave * 2] = 15U << 15;
    if (submits == 24 && scenario >= 220 && scenario <= 224) {
        if (scenario != 223)
            hwsp[47] = scenario == 221 ? enter : tk3d_csb_tracker.head;
        else
            regs[0x209C / 4] = 0;
    }
    memcpy(consumed[0][0], hwsp, 4096);
}
#endif
static void check_consumed(void) {
    unsigned frame, page;
    for (frame = 0; frame < consumed_count; frame++)
        for (page = 0; page < TK3D_SECOND_PAGES; page++) {
            unsigned offset = frame ? tk3d_frames[frame - 1].offsets[page] :
                tk3d_frames[0].original[page];
            assert(!memcmp(consumed[frame][page],
                (void *)(uintptr_t)(0x40000000 + offset), 4096));
        }
}
static void save_consumed(unsigned frame) {
    unsigned page;
    for (page = 0; page < TK3D_SECOND_PAGES; page++) {
        unsigned offset = frame ? tk3d_frames[frame - 1].offsets[page] :
            tk3d_frames[0].original[page];
        memcpy(consumed[frame][page], (void *)(uintptr_t)(0x40000000 + offset), 4096);
    }
    if (frame == consumed_count) consumed_count++;
}
#if GPU_TEST_3D_CUBE_DEMO
static uint8_t rejected_requests[sizeof(tk3d_requests)];
static uint8_t rejected_ports[sizeof(tk3d_replay_ports)];
static uint32_t rejected_archived;
#if GPU_TEST_3D_CUBE_FAIL_BEFORE_32
static void capture_controlled_error(void) {
    assert(submits == 31 && frame_delays == 31 && !clear_presents);
    controlled_errors++;
    memcpy(rejected_requests, tk3d_requests, sizeof(rejected_requests));
    memcpy(rejected_ports, tk3d_replay_ports, sizeof(rejected_ports));
}
#endif
#ifndef COMPILE_I386
static void check_terminal_guards(volatile uint8_t *dma) {
    static uint8_t tracker[sizeof(tk3d_csb_tracker)];
    uint8_t run[sizeof(tk3d_run)];
    struct i915_gpu_engine_memory_plan memory = {0};
    unsigned before_writes = writes, before_submits = submits;
    unsigned before_displays = frame_displays, before_delays = frame_delays;
    uint32_t archived = tk3d_replay_archived, attempted = tk3d_replay_attempted;
    uint32_t rearmed = tk3d_replay_rearmed;
    memcpy(run, &tk3d_run, sizeof(run));
    memcpy(tracker, &tk3d_csb_tracker, sizeof(tracker));
    memcpy(rejected_requests, tk3d_requests, sizeof(rejected_requests));
    memcpy(rejected_ports, tk3d_replay_ports, sizeof(rejected_ports));
    assert(tk3d_require_running() != 0);
    assert(tk3d_begin_request(dma, 1, 0, 0, 1) != 0);
    assert(tk3d_verify_request(dma, 1) != 0);
    assert(tk3d_wait_request_events(dma, &memory, 1) != 0);
    assert(tk3d_track_csb(tk3d_csb_tracker.words, 11, 0) != 0);
    assert(tk3d_prepare_replay(dma) != 0);
    assert(tk3d_upload_second(dma) != 0);
    assert(tk3d_execute_second(dma) != 0);
    assert(tk3d_triangle_present(dma, &memory) != 0);
    assert(tk3d_finish_replay(TK3D_REQUESTS) != 0);
    assert(tk3d_finish_run(0) != 0);
    assert(tk3d_finish_run(I915_GPU_ENGINE_ERR_TIMEOUT) != 0);
    assert(tk3d_poll_stop(dma, 1, NULL, NULL) != 0);
    assert(!memcmp(run, &tk3d_run, sizeof(run)));
    assert(!memcmp(tracker, &tk3d_csb_tracker, sizeof(tracker)));
    assert(!memcmp(rejected_requests, tk3d_requests, sizeof(rejected_requests)));
    assert(!memcmp(rejected_ports, tk3d_replay_ports, sizeof(rejected_ports)));
    assert(archived == tk3d_replay_archived && attempted == tk3d_replay_attempted &&
        rearmed == tk3d_replay_rearmed);
    assert(writes == before_writes && submits == before_submits &&
        frame_displays == before_displays && frame_delays == before_delays);
}
static void check_terminal_transition_failures(void) {
    uint8_t saved_run[sizeof(tk3d_run)], failed_run[sizeof(tk3d_run)];
    uint32_t frame = tk3d_csb_tracker.frame, archived = tk3d_replay_archived;
    unsigned fault, before_writes = writes, before_submits = submits;
    unsigned completed = run_completed, failed = run_failed;
    memcpy(saved_run, &tk3d_run, sizeof(saved_run));
    for (fault = 0; fault < 5; fault++) {
        tk3d_run.state = TK3D_RUN_RUNNING;
        if (fault == 0) tk3d_csb_tracker.frame--;
        if (fault == 1) tk3d_replay_archived--;
        if (fault == 2) TEST_REQUEST(TK3D_REQUESTS - 1).presented = 0;
        if (fault == 3) TEST_REQUEST(TK3D_REQUESTS).presented = 0;
        if (fault == 4) tk3d_run.generation++;
        assert(tk3d_finish_run(0) == I915_GPU_ENGINE_ERR_STATE);
        assert(tk3d_run.state == TK3D_RUN_ERROR_RETAINED &&
            tk3d_run.result == I915_GPU_ENGINE_ERR_STATE);
        memcpy(failed_run, &tk3d_run, sizeof(failed_run));
        assert(tk3d_finish_run(I915_GPU_ENGINE_ERR_TIMEOUT) != 0);
        assert(!memcmp(failed_run, &tk3d_run, sizeof(failed_run)));
        tk3d_csb_tracker.frame = frame;
        tk3d_replay_archived = archived;
        TEST_REQUEST(TK3D_REQUESTS - 1).presented = 1;
        TEST_REQUEST(TK3D_REQUESTS).presented = 1;
        memcpy(&tk3d_run, saved_run, sizeof(saved_run));
    }
    assert(writes == before_writes && submits == before_submits);
    run_completed = completed;
    run_failed = failed;
}
static unsigned stop_checks, stop_target;
static int boundary_stop_check(uint32_t frame, void *context) {
    assert(context == &stop_target && frame == ++stop_checks);
    assert(depth == 1 && submits == frame && frame_delays == frame &&
        tk3d_csb_tracker.frame == frame && TEST_REQUEST(frame).presented);
    assert(!clear_presents && event_ready == frame && exit_checks == frame);
    if (frame != stop_target) return 0;
    if (scenario == 269) return I915_GPU_ENGINE_ERR_OS;
    if (scenario == 270) return 2;
    if (scenario == 271) TEST_REQUEST(frame).presented = 0;
    if (scenario == 272) tk3d_replay_archived++;
    if (scenario == 277) tk3d_request_ports(frame)->pending_count = 1;
    if (scenario == 278) {
        uint32_t *completion = (uint32_t *)(uintptr_t)
            (0x40000000 + TEST_REQUEST(frame).completion_offset);
        completion[0]--;
        memcpy(consumed[TEST_FINITE_FRAMES - 1][21], completion, 4096);
    }
    if (scenario == 279) {
        uint32_t *hwsp = (uint32_t *)(uintptr_t)(0x40000000 + tk3d_frames[0].original[0]);
        hwsp[47] = (hwsp[47] + 1) % 12;
        memcpy(consumed[0][0], hwsp, 4096);
    }
    return 1;
}
#endif
static void inject_replay_fault(void) {
    uint32_t *completion = (uint32_t *)(uintptr_t)
        (0x40000000 + tk3d_frames[TEST_FINITE_FRAMES - 2].offsets[21]);
    uint32_t *hwsp = (uint32_t *)(uintptr_t)(0x40000000 + tk3d_frames[0].original[0]);
    unsigned fault = scenario;
    if (scenario >= 190 && scenario <= 200)
        fault = submits == 23 ? scenario - 20 : 0;
    if (fault == 170) tk3d_requests[0].event_pair_seen = 0;
    if (fault == 171) completion[0]--;
    if (fault == 172) completion[1] = 1;
    if (fault == 173) tk3d_requests[TEST_FINITE_FRAMES - 1].generation++;
    if (fault == 174) tk3d_requests[TEST_FINITE_FRAMES - 1].descriptor ^= 0x1000;
    if (fault == 175) hwsp[47] = (hwsp[47] + 1) % 12;
    if (fault == 176) hwsp[16] ^= 1;
    if (fault == 177) regs[0x209C / 4] = 0;
    if (fault == 178) regs[0xCEC4 / 4] = 1;
    if (fault == 179) regs[0x229C / 4] = 0;
    if (fault == 180) tk3d_csb_tracker.ports.pending_count = 1;
    if (submits == 23) {
        if (scenario == 201) tk3d_request_ports(23)->pending_count = 1;
        if (scenario == 202) TEST_REQUEST(22).event_pair_seen = 0;
        if (scenario == 203) TEST_REQUEST(23).token--;
        if (scenario == 204) tk3d_request_ports(22)->schedule_out_count = 0;
        if (scenario == 205) tk3d_request_ports(22)->schedule_out_mask[0] = 1U << 14;
        if (scenario == 227) TEST_REQUEST(22).presented = 0;
        if (scenario == 228) TEST_REQUEST(22).verified = 0;
        if (scenario == 229) TEST_REQUEST(22).generation++;
        if (scenario == 230) TEST_REQUEST(22).descriptor ^= 0x1000;
        if (scenario == 231) TEST_REQUEST(22).completion_offset += 4096;
        if (scenario == 232) TEST_REQUEST(22).token = 20;
        if (scenario == 233) TEST_REQUEST(23).presented = 0;
        if (scenario == 234) tk3d_request_ports(22)->active_count = 1;
        if (scenario == 235) tk3d_replay_archived--;
        if (scenario == 236) tk3d_replay_archived++;
        if (scenario == 237) tk3d_replay_archived = UINT32_MAX;
        if (scenario >= 227 && scenario <= 237) {
            memcpy(rejected_requests, tk3d_requests, sizeof(rejected_requests));
            memcpy(rejected_ports, tk3d_replay_ports, sizeof(rejected_ports));
            rejected_archived = tk3d_replay_archived;
        }
    }
    if (submits + 1 == TEST_REPLAY_FAULT_FRAME &&
        (scenario == 240 || scenario == 241 || scenario == 250 || scenario == 251)) {
        if (scenario == 240 || scenario == 250)
            TEST_REQUEST(submits - 1).presented = 0;
        else
            tk3d_replay_archived--;
        memcpy(rejected_requests, tk3d_requests, sizeof(rejected_requests));
        memcpy(rejected_ports, tk3d_replay_ports, sizeof(rejected_ports));
        rejected_archived = tk3d_replay_archived;
    }
    memcpy(consumed[0][0], hwsp, 4096);
    memcpy(consumed[TEST_FINITE_FRAMES - 1][21], completion, 4096);
}
static void check_replay_rearmed(void) {
    unsigned page, word, frame = TEST_FINITE_FRAMES - 1;
    unsigned source = (tk3d_triangle.vertex.offset - tk3d_second.original[26]) / 4;
    unsigned fault = scenario;
    if (scenario >= 211 && scenario <= 213)
        fault = submits == 23 ? scenario - 30 : 0;
    uint32_t *hwsp = (uint32_t *)(uintptr_t)(0x40000000 + tk3d_frames[0].original[0]);
    for (page = 0; page < TK3D_SECOND_PAGES; page++) {
        uint32_t *view = (uint32_t *)(uintptr_t)(0x40000000 + tk3d_second.offsets[page]);
        for (word = 0; word < 1024; word++) {
            uint32_t expected = tk3d_frames[frame - 1].words[page][word];
            if (page == 2 && word == 7) expected = 64;
            if (page == 16 && word < 16)
                expected = word == 0 ? 0x7A000404 :
                    word == 1 ? 1U << 4 : word < 8 ? 0 :
                    tk3d_frames[frame - 1].words[16][word - 8];
            if (page == 20 && word == 665) expected = submits + 1;
            if (page == 26 && word >= source && word < source + 72) {
                unsigned vertex = (word - source) / 4, component = (word - source) % 4;
                unsigned direction = submits % TEST_FINITE_FRAMES;
                const float *v = tk3d_rotate_vertices[
                    ((vertex / 6) * TEST_FINITE_FRAMES + direction) * 6 + vertex % 6];
                expected = tk3d_float_word(component ? v[component] :
                    v[0] * 8 + 7 - (float)(direction * 2));
            }
            assert(view[word] == expected);
        }
    }
    assert(!clear_presents && submits >= TEST_FINITE_FRAMES &&
        tk3d_second.context_id == TEST_FINITE_FRAMES);
    /* Only the explicitly rearmed private image may change; all other DMA is immutable. */
    save_consumed(frame);
    check_consumed();
    if (fault == 181)
        ((uint32_t *)(uintptr_t)(0x40000000 + tk3d_second.offsets[21]))[0] = 16;
    if (fault == 182)
        ((uint32_t *)(uintptr_t)(0x40000000 + tk3d_second.offsets[2]))[5] = 32;
    if (fault == 183) hwsp[47] = (hwsp[47] + 1) % 12;
    if (scenario == 218 && submits == 23) {
        uint32_t *vertices = (uint32_t *)(uintptr_t)(0x40000000 + tk3d_second.offsets[26]);
        vertices[source] ^= 0x10000;
    }
    if (scenario == 206 && submits == 23) tk3d_replay_rearmed--;
    if (scenario == 207 && submits == 23) {
        unsigned before = writes;
        assert(tk3d_prepare_replay((volatile uint8_t *)(uintptr_t)0x40000000) != 0);
        assert(writes == before && tk3d_replay_rearmed == 24);
    }
    save_consumed(frame);
    memcpy(consumed[0][0], hwsp, 4096);
}
#endif
static void remember_first(void) {
    unsigned frame, page, other, word;
#if GPU_TEST_3D_RCS_CUBE_SMOOTH
    static const int angles[16][2] = {
        {16,0}, {15,6}, {11,12}, {6,15}, {0,16}, {-6,15}, {-12,11}, {-15,6},
        {-16,0}, {-15,-6}, {-11,-12}, {-6,-15}, {0,-16}, {6,-15}, {12,-11}, {15,-6}
    };
    for (frame = 0; frame < 16; frame++) {
        int c = angles[frame][0], s = angles[frame][1];
        unsigned next = (frame + 1) % 16;
        assert(c * c + s * s >= 256 && c * c + s * s <= 265);
        assert(c * angles[next][1] - s * angles[next][0] > 0);
        assert(tk3d_rotate_points[frame][1][0][0] == 128 - 4 * s);
        assert(tk3d_rotate_points[frame][1][0][1] == 96 - 2 * c);
    }
#endif
    /* Every unused frame is uploaded before submission one. */
    assert(TK3D_ROTATE_FRAMES == TEST_FINITE_FRAMES);
    assert(65536 + TK3D_PRIVATE_FRAMES * TK3D_SECOND_PAGES * 4096 <=
        I915_GPU_ENGINE_FRAME_BYTES);
#if GPU_TEST_3D_CUBE_REPEAT_HIRES
    {
        unsigned viewport = tk3d_triangle.viewport.candidate.viewport_offset / 4;
        assert(TK3D_SECOND_PAGES == 51 && TEST_FINITE_FRAMES == 8 &&
            TEST_REQUESTS == (GPU_TEST_3D_CUBE_REPEAT_LONG ? 1024U : 128U));
        assert(tk3d_triangle.request.mapping_count == 24);
        assert(tk3d_triangle.viewport.words[viewport] == 0x42800000 &&
            tk3d_triangle.viewport.words[viewport + 1] == 0x42800000 &&
            tk3d_triangle.viewport.words[viewport + 3] == 0x42800000 &&
            tk3d_triangle.viewport.words[viewport + 4] == 0x42800000);
        assert(tk3d_triangle.viewport.words[viewport + 13] == 0x42FF0000 &&
            tk3d_triangle.viewport.words[viewport + 15] == 0x42FF0000);
    }
#endif
    for (frame = 0; frame < TK3D_PRIVATE_FRAMES; frame++) {
        assert(tk3d_frames[frame].context_id == frame + 2);
        for (page = 0; page < TK3D_SECOND_PAGES; page++) {
            assert(!memcmp(tk3d_frames[frame].words[page],
                (void *)(uintptr_t)(0x40000000 + tk3d_frames[frame].offsets[page]), 4096));
            for (other = 0; other < page; other++)
                assert(tk3d_frames[frame].offsets[page] !=
                    tk3d_frames[frame].offsets[other]);
            for (other = 0; other <= frame; other++)
                for (word = 0; word < TK3D_SECOND_PAGES; word++) {
                    if (other < frame)
                        assert(tk3d_frames[frame].offsets[page] !=
                            tk3d_frames[other].offsets[word]);
                    assert(tk3d_frames[frame].offsets[page] !=
                        tk3d_frames[0].original[word]);
                }
        }
    }
    save_consumed(0);
    if (scenario == 106)
        ((uint32_t *)(uintptr_t)(0x40000000 + tk3d_frames[3].offsets[20]))[0] ^= 1;
}
static void emulate_second(void) {
    unsigned frame = (submits - 1) % TEST_FINITE_FRAMES;
    unsigned physical_frame = submits > TEST_FINITE_FRAMES ?
        TEST_FINITE_FRAMES - 1 : submits - 1, i, face, corner, component;
    uint32_t *state, *ring, *batch, *vertices, *completion, *target, *scratch;
    uint64_t pml4;
    assert(consumed_count == (submits > TEST_FINITE_FRAMES ?
        TEST_FINITE_FRAMES : submits - 1));
    assert(frame_passes == submits - 2 && cube_passes == 1);
    check_consumed();
#if GPU_TEST_3D_RCS_PRESENT
    assert(frame_delays == submits - 1 && !clear_presents);
#endif
    assert(regs[0x2514 / 4] == (physical_frame + 1) << 5);
    state = dma_pointer(ggtt_address(regs[0x2510 / 4] & ~4095U) + 4096);
    assert((uintptr_t)state == 0x40000000 + tk3d_second.offsets[2]);
    assert(!state[5] && state[7] == (submits > TEST_FINITE_FRAMES ? 64 : 32));
    ring = dma_pointer(ggtt_address(state[9]));
    assert((uintptr_t)ring == 0x40000000 + tk3d_second.offsets[16]);
    if (submits > TEST_FINITE_FRAMES) {
        assert(ring[0] == 0x7A000404 && ring[1] == 1U << 4);
        for (i = 2; i < 8; i++) assert(!ring[i]);
        ring += 8;
    }
    pml4 = ((uint64_t)state[49] << 32) | state[51];
    batch = dma_pointer(ppgtt_address(pml4, ring[1]));
    assert((uintptr_t)batch == 0x40000000 + tk3d_second.offsets[20]);
    assert(batch[665] == submits);
    for (i = 0; i < tk3d_second.request.mapping_count; i++)
        assert(ppgtt_address(pml4, tk3d_second.request.mappings[i].virtual_address) ==
            tk3d_second.request.mappings[i].physical_address);
    vertices = dma_pointer(ppgtt_address(pml4,
        tk3d_triangle.request.virtual_base + tk3d_triangle.vertex.offset));
    for (face = 0; face < 3; face++)
        for (corner = 0; corner < 6; corner++) {
            const float *v = tk3d_rotate_vertices[(face * TK3D_ROTATE_FRAMES + frame) * 6 + corner];
            assert(vertices[(face * 6 + corner) * 4] ==
                tk3d_float_word(v[0] * 8 + 7 - (float)(frame * 2)));
            for (component = 1; component < 4; component++)
                assert(vertices[(face * 6 + corner) * 4 + component] == tk3d_float_word(v[component]));
        }
    completion = dma_pointer(ppgtt_address(pml4, tk3d_triangle.completion.completion_address));
    target = completion + 1024;
    scratch = dma_pointer(ppgtt_address(pml4, tk3d_triangle.sync.scratch_address));
    assert(!completion[0] && !completion[1]);
    assert(scratch[192] == UINT32_MAX);
    for (i = 64; i < 192; i++) assert(scratch[i] == TK3D_VS_CAPTURE_SENTINEL);
    for (i = 0; i < TEST_TARGET_PIXELS; i++) {
        assert(ppgtt_address(pml4, tk3d_triangle.completion.completion_address +
            4096 + i * 4) == (uint64_t)(uintptr_t)&target[i]);
        assert(target[i] == 0xFF101010);
        if (!((scenario == 185 && submits == 17) ||
            (scenario == 215 && submits == TEST_REQUESTS)))
            target[i] = mock_rotation_pixel(frame * TEST_TARGET_WIDTH +
                i % TEST_TARGET_WIDTH, i / TEST_TARGET_WIDTH);
    }
    if (!((scenario == 186 && submits == 17) ||
        (scenario == 216 && submits == TEST_REQUESTS))) {
        for (i = 0; i < 72; i++)
            scratch[64 + i] = vertices[scenario == 55 ? ((i / 4 + 1) % 18) * 4 + i % 4 : i];
        scratch[192] = 288;
    }
    if (submits == 4) {
        if (scenario == 97) target[TEST_TARGET_PIXELS - 1] ^= 0x01000000;
        if (scenario == 98) scratch[67] = 0;
        if (scenario == 99) scratch[136] = 0;
    }
    if (scenario >= 110 && scenario <= 108 + (int)TEST_FINITE_FRAMES &&
        submits == (unsigned)scenario - 108)
        target[TEST_TARGET_PIXELS - 1] ^= 1;
    if (scenario != 100 || submits != 4) {
        completion[0] = (scenario == 126 && submits == TEST_FINITE_FRAMES) ||
            (scenario == 184 && submits == 17) ||
            (scenario == 214 && submits == TEST_REQUESTS) ||
            ((scenario == 242 || scenario == 252) && submits == TEST_REPLAY_FAULT_FRAME) ?
            submits - 1 : submits;
        completion[1] = scenario == 104 && submits == 4 ? 1 : 0;
    }
    state[5] = state[7]; /* GPU-saved head must be reset before every replay. */
    save_consumed(physical_frame);
}
'''


TWO_SUBMIT_CHECKS = r'''
static uint32_t first_snapshot[39][1024];
static int first_saved;
static void remember_first(void) {
    unsigned page;
    for (page = 0; page < 39; page++)
        memcpy(first_snapshot[page], (void *)(uintptr_t)
            (0x40000000 + tk3d_second.original[page]), 4096);
    first_saved = 1;
}
static void check_first_unchanged(void) {
    unsigned page;
    if (!first_saved) return;
    for (page = 0; page < 39; page++)
        assert(!memcmp(first_snapshot[page], (void *)(uintptr_t)
            (0x40000000 + tk3d_second.original[page]), 4096));
}
static void emulate_second(void) {
    uint32_t *state, *ring, *batch, *vertices, *completion, *target, *scratch;
    unsigned page, word;
    uint64_t pml4;
    assert(cube_passes == 1 && !mismatches && first_saved);
#if GPU_TEST_3D_RCS_PRESENT
    assert(clear_passes == 1 && clear_delays == 1);
#endif
    check_first_unchanged();
    assert(regs[0x2514 / 4] == 2U << 5);
    assert((regs[0x2510 / 4] & 4095) == 0x11D);
    state = dma_pointer(ggtt_address(regs[0x2510 / 4] & ~4095U) + 4096);
    assert((uintptr_t)state == 0x40000000U + tk3d_second.offsets[2]);
    assert(state[7] == 32 && !state[5]);
    ring = dma_pointer(ggtt_address(state[9]));
    assert((uintptr_t)ring == 0x40000000U + tk3d_second.offsets[16]);
    assert(ring[0] == 0x18800101 && !ring[2]);
    pml4 = ((uint64_t)state[49] << 32) | state[51];
    batch = dma_pointer(ppgtt_address(pml4, ring[1]));
    assert((uintptr_t)batch == 0x40000000U + tk3d_second.offsets[20]);
    for (page = 0; page < 39; page++) {
        const void *actual = (void *)(uintptr_t)(0x40000000U + tk3d_second.offsets[page]);
        assert(!memcmp(actual, tk3d_second.words[page], 4096));
        for (word = 0; word < 39; word++)
            assert(tk3d_second.offsets[page] != tk3d_second.original[word]);
    }
    for (page = 0; page < 12; page++) {
        assert(tk3d_second.request.mappings[page].virtual_address ==
            tk3d_triangle.request.mappings[page].virtual_address);
        assert(tk3d_second.request.mappings[page].physical_address !=
            tk3d_triangle.request.mappings[page].physical_address);
        assert(ppgtt_address(pml4, tk3d_second.request.mappings[page].virtual_address) ==
            tk3d_second.request.mappings[page].physical_address);
    }
    vertices = dma_pointer(ppgtt_address(pml4, tk3d_triangle.request.virtual_base +
        tk3d_triangle.vertex.offset));
    for (word = 0; word < 72; word++)
        assert(vertices[word] == (((uint32_t *)((uint8_t *)0x40000000 +
            tk3d_triangle.vertex.offset))[word] ^ (word % 4 == 0 ? 0x80000000U : 0U)));
    completion = dma_pointer(ppgtt_address(pml4, tk3d_triangle.completion.completion_address));
    target = completion + 1024;
    scratch = dma_pointer(ppgtt_address(pml4, tk3d_triangle.sync.scratch_address));
    assert(batch[665] == 2 && !completion[0] && !completion[1]);
    for (word = 0; word < 4096; word++) {
        assert(target[word] == 0xFF101010);
        target[word] = mock_cube_pixel(63 - word % 64, word / 64);
    }
    if (scenario != 80) {
        memcpy(scratch + 64, vertices, 288);
        scratch[192] = scenario == 81 ? 48 : 288;
        if (scenario == 82) scratch[64 + 72] = 0;
    }
    if (scenario == 83) target[4095] ^= 0x01000000;
    if (scenario == 89)
        for (word = 0; word < 4096; word++)
            target[word] = mock_cube_pixel(word % 64, word / 64);
    if (scenario != 77 && scenario != 94 && scenario != 95) {
        completion[0] = scenario == 78 ? 1 : 2;
        completion[1] = scenario == 79 ? 1 : 0;
    }
}
'''


ROTATION_CHECKS = r'''
static uint32_t mock_rotation_pixel(unsigned x, unsigned y) {
    static const uint32_t colors[3] = {0xFFFF0000, 0xFF00FF00, 0xFF0000FF};
    unsigned face, triangle, edge, frame;
#if GPU_TEST_3D_CUBE_ROTATE_HIRES
    frame = (y / 256) * 4 + x / 256;
#else
    frame = x / TEST_TARGET_WIDTH;
#endif
    for (face = 0; face < 3; face++) {
        for (triangle = 0; triangle < 2; triangle++) {
            int p[3][2], inside = 1;
            for (edge = 0; edge < 3; edge++) {
                const float *v = tk3d_rotate_vertices[
                    (face * TK3D_ROTATE_FRAMES + frame) * 6 + triangle * 3 + edge];
#if GPU_TEST_3D_CUBE_ROTATE_HIRES
                p[edge][0] = (int)((v[0] * 1024 + 1024) * 2) -
                    (int)(frame % 4) * 512;
                p[edge][1] = (int)((v[1] * 256 + 256) * 2) -
                    (int)(frame / 4) * 512;
#else
                p[edge][0] = (int)((v[0] * 256 + 256) * 4);
                p[edge][1] = (int)((v[1] * 32 + 32) * 4);
#endif
            }
            /* Triangle edge equations, independent of production quad tests. */
            for (edge = 0; edge < 3; edge++) {
                int *a = p[edge], *b = p[(edge + 1) % 3];
                int dx = a[0] - b[0], dy = a[1] - b[1];
#if GPU_TEST_3D_CUBE_ROTATE_HIRES
                int value = dx * ((int)(y % 256) * 2 + 1 - b[1]) -
                    dy * ((int)(x % 256) * 2 + 1 - b[0]);
#else
                int value = dx * ((int)y * (256 / TEST_TARGET_WIDTH) +
                    128 / TEST_TARGET_WIDTH - b[1]) -
                    dy * ((int)x * (256 / TEST_TARGET_WIDTH) +
                    128 / TEST_TARGET_WIDTH - b[0]);
#endif
                if (value < 0 || (!value && !(dy < 0 || (!dy && dx > 0))))
                    inside = 0;
            }
            if (inside) return colors[face];
        }
    }
    return 0xFF101010;
}

static void emulate_triangle(uint32_t *batch, uint64_t pml4) {
    unsigned i, j;
    unsigned primitive = tk3d_triangle.plan.spans[19].destination_dword + 57;
    unsigned vb = tk3d_triangle.plan.spans[17].destination_dword + 56;
    unsigned stream = tk3d_triangle.plan.spans[13].destination_dword + 8;
    uint32_t *completion = dma_pointer(ppgtt_address(pml4, tk3d_triangle.completion.completion_address));
    uint32_t *target = completion + 1024;
    uint32_t *vertices = dma_pointer(ppgtt_address(pml4, batch[vb + 2]));
    uint32_t *capture = dma_pointer(ppgtt_address(pml4, batch[stream + 2]));
    uint32_t *counter = dma_pointer(ppgtt_address(pml4, batch[stream + 5]));
    unsigned surface = tk3d_triangle.layout.surface_state_offset / 4;
    unsigned viewport = tk3d_triangle.viewport.candidate.viewport_offset / 4;
    unsigned target_pages = TK3D_ROTATE_BYTES / GPU_TEST_PAGE_SIZE;
    unsigned atlas_pixels = TK3D_ROTATE_BYTES / 4;
    uint32_t *surface_page = dma_pointer(ppgtt_address(pml4, tk3d_triangle.layout.surface_base));
    uint32_t *dynamic_page = dma_pointer(ppgtt_address(pml4, tk3d_triangle.viewport.candidate.dynamic_base));
    assert(batch[vb] == 0x78080003 && batch[vb + 4] == 2304);
    assert(!memcmp(vertices, tk3d_rotate_vertices, 2304));
    assert(batch[stream + 4] == 767 && batch[stream + 5] ==
        tk3d_triangle.sync.scratch_address + 3328);
    assert(batch[667] == 0x05000000);
    for (i = 0; i < TK3D_ROTATE_VERTICES; i++) {
        float clip_x, clip_y;
        memcpy(&clip_x, &vertices[i * 4], sizeof(clip_x));
        memcpy(&clip_y, &vertices[i * 4 + 1], sizeof(clip_y));
        assert(clip_x >= -1.0f && clip_x <= 1.0f);
        assert(clip_y >= -1.0f && clip_y <= 1.0f);
    }
    for (i = 0; i < 3; i++) {
        unsigned draw = primitive + 19 * i;
        assert(batch[draw] == 0x7B000005 && batch[draw + 2] == 48 &&
            batch[draw + 3] == i * 48 && batch[draw + 4] == 1);
        if (i) {
            unsigned ps = draw - 12;
            assert(batch[ps] == 0x7820000A);
            assert(batch[ps + 1] == 128 + i * 128);
            assert(batch[ps + 10] == 192 + i * 128);
        }
    }
    assert(tk3d_triangle.request.mapping_count == 12 + target_pages - 4);
    for (i = 0; i < tk3d_triangle.request.mapping_count; i++)
        assert(ppgtt_address(pml4, tk3d_triangle.request.mappings[i].virtual_address) ==
            tk3d_triangle.request.mappings[i].physical_address);
    for (i = 0; i < target_pages; i++)
        assert(ppgtt_address(pml4, tk3d_triangle.completion.completion_address + 4096 + i * 4096) ==
            (uint64_t)(uintptr_t)target + i * 4096);
#if GPU_TEST_3D_CUBE_ROTATE_HIRES
    assert(surface_page[surface + 2] == 0x01FF03FF && surface_page[surface + 3] == 4095);
    assert(dynamic_page[viewport] == 0x44800000 && dynamic_page[viewport + 1] == 0x43800000);
    assert(dynamic_page[viewport + 3] == 0x44800000 && dynamic_page[viewport + 4] == 0x43800000);
    assert(batch[667] == 0x05000000);
#else
    assert(surface_page[surface + 2] == 0x003F01FF && surface_page[surface + 3] == 2047);
    assert(dynamic_page[viewport] == 0x43800000 && dynamic_page[viewport + 3] == 0x43800000);
#endif
    for (i = 0; i < atlas_pixels; i++) assert(target[i] == 0xFF101010);
    for (i = 0; i < 768; i++) assert(capture[i] == 0x7FC00001);
    assert(*counter == UINT32_MAX);
    for (i = 0; i < 4; i++) {
        const uint32_t *page = dma_pointer(ppgtt_address(pml4,
            tk3d_triangle.request.virtual_base + tk3d_triangle.graphics.offsets[i]));
        for (j = 0; j < 1024; j++) assert(page[j] == tk3d_triangle.graphics.words[i][j]);
    }
    if (scenario != 51) {
        for (i = 0; i < 576; i++)
            capture[i] = vertices[scenario == 55 ? ((i / 4 + 1) % 144) * 4 + i % 4 : i];
        *counter = scenario == 53 ? 288 : 2304;
        if (scenario == 52) capture[3] = 0;
        if (scenario == 54) capture[576] = 0;
    }
    for (i = 0; i < atlas_pixels; i++)
        target[i] = mock_rotation_pixel(i % TK3D_ROTATE_WIDTH, i / TK3D_ROTATE_WIDTH);
    if (scenario == 42) target[atlas_pixels - 1] ^= 1;
#if GPU_TEST_3D_CUBE_ROTATE_HIRES
    if (scenario == 43) target[7 * TK3D_ROTATE_WIDTH + 128 +
        128 * TK3D_ROTATE_WIDTH] ^= 0x01000000;
#else
    if (scenario == 43) target[7 * 64 + 32 + 32 * 512] ^= 0x01000000;
#endif
    if (scenario == 68)
        for (i = 0; i < atlas_pixels; i++)
            if (target[i] == 0xFF00FF00) target[i] = 0xFF0000FF;
    if (scenario != 1 && scenario != 6) {
        completion[0] = scenario == 2 ? 99 : 1;
        completion[1] = 0;
    }
}
'''


class RcsExecutionTest(unittest.TestCase):
    def test_csb_sampling_order_and_no_runtime_pointer_write(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        trace = extract_function(source, "static int tk3d_trace_csb(")
        sample = extract_function(source, "static int tk3d_read_csb_sample(")
        producer = sample.index("hwsp[I915_GPU_ENGINE_CSB_WRITE_OFFSET / 4U]")
        barrier = sample.index('__asm__ volatile("lfence"')
        entries = sample.index("sample[i] = hwsp[")
        self.assertLess(producer, barrier)
        self.assertLess(barrier, entries)
        self.assertIn("CSB producer moved during sample", sample)
        self.assertIn("tk3d_read_csb_sample(", trace)
        camera_csb = extract_function(source, "static int tk3d_camera_observe_csb(")
        timeout_start = camera_csb.index("camera CSB event wait timeout")
        timeout_end = camera_csb.index("return I915_GPU_ENGINE_ERR_TIMEOUT;", timeout_start)
        timeout = camera_csb[timeout_start:timeout_end]
        for marker in (
                "camera CSB timeout baseline head",
                "camera CSB timeout sampled head",
                "camera CSB timeout head delta",
                "camera CSB timeout write pointer",
                "camera CSB timeout MI_MODE",
                "camera CSB timeout event 1 low",
                "camera CSB timeout event 2 high"):
            self.assertIn(marker, timeout)
        replay = extract_function(source, "static int tk3d_replay_csb_idle(")
        self.assertIn("tk3d_read_csb_sample(", replay)
        prepare = extract_function(source, "static int tk3d_prepare_replay(")
        self.assertLess(prepare.index("tk3d_replay_csb_idle(dma)"),
                        prepare.index("tk3d_upload_second(dma)"))
        execute = extract_function(source, "static int tk3d_execute_second(")
        self.assertLess(execute.index("tk3d_replay_csb_idle(dma)"),
                        execute.index("tk3d_begin_request("))
        self.assertLess(trace.index("tk3d_check_request_exit(dma, frame)"),
                        trace.index("result = tk3d_track_csb("))
        self.assertLess(trace.index("result = tk3d_track_csb("),
                        trace.index("result = tk3d_trace_lrc("))
        tracker = source[source.index("static int tk3d_begin_request("):
                         source.index("static int tk3d_second_offset(")]
        self.assertNotIn("gpu_test_write_reg", tracker)

    def test_finite_frame_submits_and_i386_compile(self):
        self.check_finite_frame_submits(smooth=False)

    def test_smooth_frame_submits_and_i386_compile(self):
        self.check_finite_frame_submits(smooth=True)

    def test_csb_trace_and_i386_compile(self):
        self.check_finite_frame_submits(smooth=True, trace=True)

    def test_csb_request_tracking_and_i386_compile(self):
        self.check_finite_frame_submits(smooth=True, trace=True, track=True)

    def test_single_macro_cube_demo_and_i386_compile(self):
        self.check_finite_frame_submits(smooth=True, trace=True, track=True, preset=True)

    def test_high_resolution_repeat_and_i386_compile(self):
        self.check_finite_frame_submits(
            smooth=False, trace=True, track=True, preset=True, hires=True)

    def test_high_resolution_repeat_stop_and_i386_compile(self):
        self.check_finite_frame_submits(
            smooth=False, trace=True, track=True, preset=True, hires=True, boundary_stop=True)

    def test_high_resolution_repeat_error_and_i386_compile(self):
        self.check_finite_frame_submits(
            smooth=False, trace=True, track=True, preset=True, hires=True, controlled_error=True)

    def test_long_repeat_and_i386_compile(self):
        self.check_finite_frame_submits(
            smooth=False, trace=True, track=True, preset=True, hires=True, long_run=True)

    def test_long_repeat_stop_and_i386_compile(self):
        self.check_finite_frame_submits(
            smooth=False, trace=True, track=True, preset=True, hires=True,
            long_run=True, boundary_stop=True)

    def test_long_repeat_error_and_i386_compile(self):
        self.check_finite_frame_submits(
            smooth=False, trace=True, track=True, preset=True, hires=True,
            long_run=True, controlled_error=True)

    def test_high_resolution_repeat_config(self):
        source = '#include "i915_tkernel_3d_config.h"\n'
        for definitions, valid in [
                (["-DGPU_TEST_3D_CUBE_REPEAT_HIRES=1"], True),
                (["-DGPU_TEST_3D_CUBE_REPEAT_LONG=1"], True),
                (["-DGPU_TEST_3D_CUBE_REPEAT_LONG=2"], False),
                (["-DGPU_TEST_3D_CUBE_TURNS=128"], False),
                (["-DGPU_TEST_3D_CUBE_REPEAT_LONG=1",
                  "-DGPU_TEST_3D_CUBE_REPEAT_HIRES=0"], False),
                (["-DGPU_TEST_3D_CUBE_REPEAT_LONG=1",
                  "-DGPU_TEST_3D_CUBE_DEMO=0"], False),
                (["-DGPU_TEST_3D_CUBE_REPEAT_HIRES=2"], False),
                (["-DGPU_TEST_3D_CUBE_REPEAT_HIRES=1",
                  "-DGPU_TEST_3D_CUBE_DEMO=0"], False),
                *[(["-DGPU_TEST_3D_CUBE_REPEAT_HIRES=1", definition], False)
                  for definition in [
                      "-DGPU_TEST_3D_RCS_CUBE_SMOOTH=1",
                      "-DGPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS=0",
                      "-DGPU_TEST_3D_RCS_CSB_TRACK=0",
                      "-DGPU_TEST_3D_CUBE_ROTATE_HIRES=1",
                      "-DGPU_TEST_3D_CUBE_ROTATE_DEMO=1",
                      "-DGPU_TEST_3D_CUBE_HIRES=1",
                      "-DGPU_TEST_3D_ROTATE_PLAYBACK_MS=600000"]]]:
            with self.subTest(definitions=definitions):
                result = subprocess.run(
                    ["cc", "-E", "-x", "c", "-I", str(ROOT), *definitions, "-"],
                    input=source, text=True, capture_output=True)
                self.assertEqual(result.returncode == 0, valid, result.stderr)
        for definition in [
                "-DGPU_TEST_3D_RCS_CUBE_SMOOTH=1",
                "-DGPU_TEST_3D_RCS_CSB_TRACK=0",
                "-DGPU_TEST_3D_CUBE_ROTATE_HIRES=1",
                "-DGPU_TEST_3D_CUBE_ROTATE_DEMO=1",
                "-DGPU_TEST_3D_CUBE_HIRES=1",
                "-DGPU_TEST_3D_ROTATE_PLAYBACK_MS=600000"]:
            with self.subTest(long_conflict=definition):
                result = subprocess.run(
                    ["cc", "-E", "-x", "c", "-I", str(ROOT),
                     "-DGPU_TEST_3D_CUBE_REPEAT_LONG=1", definition, "-"],
                    input=source, text=True, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
        for baseline in ["CST_CLOCK_BASELINE_ONLY", "CST_RT_BASELINE_ONLY"]:
            result = subprocess.run(
                ["cc", "-E", "-x", "c", "-I", str(ROOT),
                 "-DGPU_TEST_3D_CUBE_REPEAT_LONG=1", f"-D{baseline}=1",
                 "-DCST_RT_TSC_HZ=1997314045ULL", "-"],
                input='#include "cpu_speed_test.h"\n',
                text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("CPU baselines require", result.stderr)

    def test_controlled_error_before_32_and_i386_compile(self):
        self.check_finite_frame_submits(smooth=True, trace=True, track=True,
                                       preset=True, controlled_error=True)

    def test_controlled_error_config_validation(self):
        source = '#include "i915_tkernel_3d_config.h"\n'
        for definitions, valid in [
                ([], True),
                (["-DGPU_TEST_3D_CUBE_FAIL_BEFORE_32=0"], True),
                (["-DGPU_TEST_3D_CUBE_FAIL_BEFORE_32=1"], False),
                (["-DGPU_TEST_3D_CUBE_DEMO=1",
                  "-DGPU_TEST_3D_CUBE_FAIL_BEFORE_32=1"], True),
                (["-DGPU_TEST_3D_CUBE_DEMO=1",
                  "-DGPU_TEST_3D_CUBE_FAIL_BEFORE_32=2"], False)]:
            with self.subTest(definitions=definitions):
                result = subprocess.run(
                    ["cc", "-E", "-x", "c", "-I", str(ROOT), *definitions, "-"],
                    input=source, text=True, capture_output=True)
                self.assertEqual(result.returncode == 0, valid, result.stderr)
        for definitions in (
                ["-DGPU_TEST_3D_CUBE_STOP_AFTER_31=1"],
                ["-DGPU_TEST_3D_CUBE_DEMO=1",
                 "-DGPU_TEST_3D_CUBE_STOP_AFTER_31=2"],
                ["-DGPU_TEST_3D_CUBE_DEMO=1",
                 "-DGPU_TEST_3D_CUBE_STOP_AFTER_31=1",
                 "-DGPU_TEST_3D_CUBE_FAIL_BEFORE_32=1"]):
            with self.subTest(definitions=definitions):
                result = subprocess.run(
                    ["cc", "-E", "-x", "c", "-I", str(ROOT), *definitions, "-"],
                    input=source, text=True, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
        result = subprocess.run(
            ["cc", "-E", "-x", "c", "-I", str(ROOT),
             "-DGPU_TEST_3D_CUBE_DEMO=1", "-DGPU_TEST_3D_CUBE_STOP_AFTER_31=1", "-"],
            input=source, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_rotation_demo_config_validation(self):
        source = '#include "i915_tkernel_3d_config.h"\n'
        valid = subprocess.run(
            ["cc", "-E", "-x", "c", "-I", str(ROOT),
             "-DGPU_TEST_3D_CUBE_ROTATE_DEMO=1", "-"],
            input=source, text=True, capture_output=True)
        self.assertEqual(valid.returncode, 0, valid.stderr)
        for definitions in (
                ["-DGPU_TEST_3D_CUBE_ROTATE_DEMO=2"],
                ["-DGPU_TEST_3D_CUBE_ROTATE_DEMO=1",
                 "-DGPU_TEST_3D_CUBE_HIRES=1"],
                ["-DGPU_TEST_3D_CUBE_ROTATE_DEMO=1",
                 "-DGPU_TEST_3D_CUBE_DEMO=1"],
                ["-DGPU_TEST_3D_CUBE_ROTATE_DEMO=1",
                 "-DGPU_TEST_3D_CUBE_STOP_AFTER_31=1"],
                ["-DGPU_TEST_3D_CUBE_ROTATE_DEMO=1",
                 "-DGPU_TEST_3D_RCS_CUBE_ROTATE=0"]):
            with self.subTest(definitions=definitions):
                result = subprocess.run(
                    ["cc", "-E", "-x", "c", "-I", str(ROOT), *definitions, "-"],
                    input=source, text=True, capture_output=True)
                self.assertNotEqual(result.returncode, 0, result.stderr)
        highres = subprocess.run(
            ["cc", "-E", "-x", "c", "-I", str(ROOT),
             "-DGPU_TEST_3D_CUBE_ROTATE_HIRES=1", "-"],
            input=source, text=True, capture_output=True)
        self.assertEqual(highres.returncode, 0, highres.stderr)
        for definitions in (
                ["-DGPU_TEST_3D_CUBE_ROTATE_HIRES=2"],
                ["-DGPU_TEST_3D_CUBE_ROTATE_HIRES=1",
                 "-DGPU_TEST_3D_CUBE_ROTATE_DEMO=1"],
                ["-DGPU_TEST_3D_CUBE_ROTATE_HIRES=1",
                 "-DGPU_TEST_3D_CUBE_HIRES=1"],
                ["-DGPU_TEST_3D_CUBE_ROTATE_HIRES=1",
                 "-DGPU_TEST_3D_RCS_CUBE_ROTATE=0"]):
            with self.subTest(definitions=definitions):
                result = subprocess.run(
                    ["cc", "-E", "-x", "c", "-I", str(ROOT), *definitions, "-"],
                    input=source, text=True, capture_output=True)
                self.assertNotEqual(result.returncode, 0, result.stderr)

    def test_frame_boundary_stop_and_i386_compile(self):
        self.check_finite_frame_submits(smooth=True, trace=True, track=True,
                                       preset=True, boundary_stop=True)

    def check_finite_frame_submits(self, smooth, trace=False, track=False, preset=False,
                                  controlled_error=False, boundary_stop=False, hires=False,
                                  long_run=False):
        engine = (ROOT / "i915_gpu_engine.c").read_text()
        lifecycle = engine[engine.index("static int gpu_engine_lifecycle_guard("):
                           engine.index("static int gpu_engine_journal_ready(void)")]
        oracle = ROTATION_CHECKS[:ROTATION_CHECKS.index("static void emulate_triangle(")]
        source = (HARNESS + engine_support() + lifecycle +
                  extract_function(engine, "static uint32_t gpu_engine_mocs_offset(") +
                  extract_function(engine, "int i915_gpu_engine_build_csb(") +
                  '\n#include "i915_tkernel_3d_lib.c"\n' + oracle + TRIANGLE_CHECKS +
                  FINITE_SUBMIT_CHECKS)
        cases = CASES[:CASES.index("    if (scenario >= 25")] + r'''
    memset(dma, 0xA5, 0x800000);
    regs[0xC000 / 4] = 1;
    regs[0x209C / 4] = 0x200;
    regs[0x2234 / 4] = 1;
#if GPU_TEST_3D_CUBE_DEMO
    if (scenario >= 280 && scenario <= 289) {
        static const unsigned targets[] = {127, 128, 129, 255, 256, 257,
                                          511, 512, 1023, 1024};
        stop_target = targets[scenario - 280];
        result = i915_tkernel_3d_execute_rcs_store_with_stop(
            boundary_stop_check, &stop_target);
    } else if (scenario >= 260 && scenario <= 279) {
        static const unsigned targets[] = {0, 1, 16, 17, 18, 31, 128, 255, 256,
                                          31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31};
        stop_target = targets[scenario - 260];
#if GPU_TEST_3D_CUBE_REPEAT_LONG
        if (scenario == 268) stop_target = TEST_REQUESTS;
#endif
        result = i915_tkernel_3d_execute_rcs_store_with_stop(
            scenario == 273 ? NULL : boundary_stop_check, &stop_target);
    } else
#endif
    result = i915_tkernel_3d_execute_rcs_store_once();
    assert(!depth && guard && !triangle_passes);
#if GPU_TEST_3D_RCS_CSB_TRACE
    if (scenario == 133 || scenario == 134) {
        unsigned word = scenario == 133 ? 16 : 47;
        uint32_t *hwsp = (uint32_t *)((uint8_t *)dma + tk3d_frames[0].original[0]);
        assert(submits == 3 && trace_reads >= 1);
        assert(hwsp[word] == (scenario == 133 ? consumed[0][0][word] ^ 1 : 12));
        hwsp[word] = consumed[0][0][word];
    }
#endif
    check_consumed();
#if GPU_TEST_3D_CUBE_FAIL_BEFORE_32
    assert(scenario == 0 && result == I915_GPU_ENGINE_ERR_STATE);
    assert(errors == 1 && submits == 31 && tk3d_csb_tracker.frame == 31);
    assert(replay_passes == 31 - TEST_FINITE_FRAMES &&
        frame_displays == 30 && frame_delays == 31);
    assert(!finite_passes && !clear_passes && !clear_presents);
    assert(trace_snapshots == 32 && event_ready == 31 && exit_checks == 31);
    assert(tk3d_replay_archived == 29 - TEST_FINITE_FRAMES && tk3d_replay_attempted == 32 &&
        tk3d_replay_rearmed == 31);
    assert(TEST_REQUEST(30).token == 30 && !TEST_REQUEST(30).presented &&
        TEST_REQUEST(30).verified && TEST_REQUEST(30).event_pair_seen);
    assert(TEST_REQUEST(31).token == 31 && TEST_REQUEST(31).presented);
    assert(!tk3d_request_ports(30)->pending_count &&
        !tk3d_request_ports(31)->pending_count);
    assert(controlled_errors == 1);
    assert(!memcmp(rejected_requests, tk3d_requests, sizeof(rejected_requests)));
    assert(!memcmp(rejected_ports, tk3d_replay_ports, sizeof(rejected_ports)));
    check_request_binding_guards(dma);
#else
    if ((scenario >= 261 && scenario <= 267) ||
        (scenario >= 280 && scenario <= 288)) {
#if GPU_TEST_3D_CUBE_DEMO
        unsigned archive_count = stop_target > TEST_FINITE_FRAMES + 2 ?
            stop_target - TEST_FINITE_FRAMES - 2 : 0;
        assert(!result && !errors && run_stopped == 1 && !run_completed && !run_failed);
        assert(tk3d_run.state == TK3D_RUN_STOPPED_RETAINED && stop_checks == stop_target);
        assert(submits == stop_target && tk3d_run.completed_frame == stop_target);
        assert(trace_snapshots == stop_target + 1 && frame_delays == stop_target &&
            frame_displays == stop_target - 1 && event_ready == stop_target);
        assert(tk3d_replay_archived == archive_count &&
            replay_passes == (stop_target > TEST_FINITE_FRAMES ?
                stop_target - TEST_FINITE_FRAMES : 0));
        assert(!finite_passes && !clear_passes && !clear_presents);
#endif
    } else if (scenario == 0 || scenario == 55 || scenario == 160 || scenario == 161 ||
        scenario == 167 || scenario == 207 ||
        scenario == 220 || scenario == 221 || scenario == 223 ||
        scenario == 260 || scenario == 268 || scenario == 273 || scenario == 289) {
        assert(!result && submits == TEST_REQUESTS &&
            frame_passes == TEST_REQUESTS - 1 && finite_passes == 1 &&
            errors == (scenario == 207 ? 1U : 0U));
        assert(replay_passes == TEST_REQUESTS - TEST_FINITE_FRAMES);
        assert(cube_passes == 1 && retained == 1);
#if GPU_TEST_3D_CUBE_DEMO
        if (scenario == 260 || scenario == 268 || scenario == 289)
            assert(stop_checks == TEST_REQUESTS - 1);
        if (scenario == 273) assert(!stop_checks);
#endif
#if GPU_TEST_3D_RCS_CSB_TRACE
        assert(trace_snapshots == TEST_REQUESTS + 1);
        assert(trace_slots == trace_snapshots * 12 &&
            trace_low_words == trace_slots && trace_high_words == trace_slots);
#if GPU_TEST_3D_RCS_CSB_TRACK
        assert(exit_checks == TEST_REQUESTS);
        assert(event_ready == TEST_REQUESTS);
        if (scenario == 160 || scenario == 161 || scenario == 167 ||
            scenario == 220 || scenario == 221 || scenario == 223)
            assert(event_waits == 3);
        assert(tk3d_csb_tracker.frame == TEST_REQUESTS &&
            tk3d_csb_tracker.ports.schedule_out_count == TEST_FINITE_FRAMES);
        assert(tk3d_csb_tracker.ports.schedule_out_mask[0] == (1U << TEST_FINITE_FRAMES) - 1);
        {
            unsigned request;
            for (request = 0; request < TEST_FINITE_FRAMES; request++) {
                assert(tk3d_requests[request].verified == 1 &&
                    tk3d_requests[request].event_pair_seen == 1);
                assert(tk3d_requests[request].token == request + 1);
            }
        }
        {
            uint8_t saved[sizeof(tk3d_csb_tracker)];
            unsigned error_count = errors, write_count = writes;
            memcpy(saved, &tk3d_csb_tracker, sizeof(saved));
            assert(tk3d_track_csb(tk3d_csb_tracker.words, tk3d_csb_tracker.head,
                TEST_REQUESTS) != 0);
            assert(!memcmp(saved, &tk3d_csb_tracker, sizeof(saved)));
            assert(tk3d_track_csb(tk3d_csb_tracker.words, tk3d_csb_tracker.head,
                TEST_REQUESTS + 1) != 0);
            assert(!memcmp(saved, &tk3d_csb_tracker, sizeof(saved)));
            assert(errors == error_count + 2 && writes == write_count);
        }
        check_request_binding_guards(dma);
#if GPU_TEST_3D_CUBE_DEMO
        {
            unsigned write_count = writes, submit_count = submits;
            unsigned request;
            assert(sizeof(tk3d_requests) / sizeof(tk3d_requests[0]) == TEST_FINITE_FRAMES + 2);
            assert(sizeof(tk3d_replay_ports) / sizeof(tk3d_replay_ports[0]) == 2);
            assert(TEST_REQUESTS == TEST_FINITE_FRAMES * GPU_TEST_3D_CUBE_TURNS &&
                TEST_HOLD_MS == 5000U * GPU_TEST_3D_CUBE_TURNS);
            assert(tk3d_replay_archived == TEST_REQUESTS - TEST_FINITE_FRAMES - 2 &&
                consumed_count == TEST_FINITE_FRAMES);
            for (request = TEST_REQUESTS - 1; request <= TEST_REQUESTS; request++) {
                assert(tk3d_request_ports(request)->schedule_out_count == 1 &&
                    tk3d_request_ports(request)->schedule_out_mask[0] ==
                        1U << (TEST_FINITE_FRAMES - 1));
                assert(tk3d_requests[TEST_FINITE_FRAMES - 1].descriptor == TEST_REQUEST(request).descriptor &&
                    tk3d_requests[TEST_FINITE_FRAMES - 1].completion_offset == TEST_REQUEST(request).completion_offset);
                assert(TEST_REQUEST(request).token == request &&
                    TEST_REQUEST(request).presented == 1 &&
                    TEST_REQUEST(request).verified == 1 && TEST_REQUEST(request).event_pair_seen == 1);
            }
            memcpy(rejected_requests, tk3d_requests, sizeof(rejected_requests));
            memcpy(rejected_ports, tk3d_replay_ports, sizeof(rejected_ports));
            for (request = TEST_FINITE_FRAMES + 1; request < TEST_REQUESTS - 1; request++) {
                assert(tk3d_check_replay_record(request, 1) != 0);
                assert(tk3d_check_request(dma, request, 1) != 0);
            }
            assert(!memcmp(rejected_requests, tk3d_requests, sizeof(rejected_requests)));
            assert(!memcmp(rejected_ports, tk3d_replay_ports, sizeof(rejected_ports)));
            assert(tk3d_replay_archived == TEST_REQUESTS - TEST_FINITE_FRAMES - 2);
            assert(tk3d_prepare_replay(dma) != 0);
            assert(writes == write_count && submits == submit_count);
        }
#endif
#endif
#else
        assert(!trace_snapshots && !trace_slots && !trace_low_words && !trace_high_words);
#endif
#if GPU_TEST_3D_RCS_PRESENT
        assert(hdmi_starts == 1 && frame_displays == TEST_REQUESTS - 1 &&
            hdmi_vblanks == TEST_REQUESTS + 1);
        assert(frame_delays == TEST_REQUESTS && clear_passes == 1 &&
            clear_presents == 1 && frame_hold_ms == TEST_HOLD_MS);
#endif
    } else {
        assert(result != 0 && errors > 0 && !finite_passes && !clear_passes);
#if GPU_TEST_3D_CUBE_DEMO
        if (scenario >= 269 && scenario <= 272) {
            assert(submits == 31 && stop_checks == 31 && !clear_presents &&
                run_failed == 1 && !run_stopped);
            assert(result == (scenario == 269 ? I915_GPU_ENGINE_ERR_OS :
                I915_GPU_ENGINE_ERR_STATE));
        }
        if (scenario >= 274 && scenario <= 276) {
            assert(submits == 31 && stop_checks == 30 && !clear_presents &&
                run_failed == 1 && !run_stopped && !TEST_REQUEST(31).presented);
            assert(tk3d_csb_tracker.frame == (scenario == 276 ? 30U : 31U));
        }
        if (scenario >= 277 && scenario <= 279) {
            assert(submits == 31 && stop_checks == 31 && !clear_presents &&
                run_failed == 1 && !run_stopped);
        }
#endif
        if ((scenario >= 97 && scenario <= 102) || scenario == 104) assert(submits == 4);
        if (scenario == 105) assert(submits == 3);
        if (scenario == 106) assert(submits == 4);
        if (scenario == 130) assert(!submits && !trace_snapshots);
        if (scenario >= 131 && scenario <= 134) {
            assert(submits == 3 && trace_snapshots == 3 && frame_passes == 2);
        }
#if GPU_TEST_3D_RCS_CSB_TRACK
        if (scenario >= 140 && scenario <= 147) {
            assert(submits == 3 &&
                trace_snapshots == (scenario <= 141 ? 3 : 4) && frame_passes == 2);
            assert(tk3d_csb_tracker.frame == 2 && tk3d_csb_tracker.ports.schedule_out_count == 2);
            assert(tk3d_csb_tracker.ports.pending_count == 1 &&
                tk3d_csb_tracker.ports.pending_context_ids[0] == 3);
            assert(tk3d_requests[2].verified && !tk3d_requests[2].event_pair_seen);
        }
        if (scenario >= 150 && scenario <= 159) {
            assert(submits == 3 && trace_snapshots == 4 && exit_checks == 2);
            assert(tk3d_csb_tracker.frame == 2 &&
                tk3d_csb_tracker.ports.pending_context_ids[0] == 3);
            assert(!tk3d_requests[2].event_pair_seen);
        }
        if (scenario >= 162 && scenario <= 169 && scenario != 167) {
            assert(submits == 3 && trace_snapshots == 3 && event_ready == 2);
            assert(tk3d_csb_tracker.frame == 2 && tk3d_csb_tracker.ports.pending_count == 1);
            assert(!tk3d_requests[2].event_pair_seen);
            if (scenario == 162 || scenario == 163 || scenario == 166)
                assert(event_waits == 1000);
            else
                assert(event_waits == 1);
        }
#endif
        if (scenario == 107 || scenario == 125 || scenario == 126)
            assert(submits == TEST_FINITE_FRAMES);
        if (scenario == 108 || scenario == 109) assert(submits == TEST_REQUESTS);
#if GPU_TEST_3D_CUBE_DEMO
        if (scenario >= 170 && scenario <= 183) {
            assert(submits == TEST_FINITE_FRAMES && !clear_presents && !replay_passes);
            assert(!TEST_REQUEST(TEST_FINITE_FRAMES + 1).generation &&
                tk3d_csb_tracker.frame == TEST_FINITE_FRAMES);
        }
        if (scenario >= 184 && scenario <= 187) {
            assert(submits == 17 && !clear_presents && !replay_passes);
            assert(TEST_REQUEST(17).generation == 7 && !TEST_REQUEST(17).event_pair_seen);
            assert(tk3d_csb_tracker.frame == 16 && frame_displays == 15);
        }
        if ((scenario >= 190 && scenario <= 206) ||
            (scenario >= 211 && scenario <= 213) || scenario == 218) {
            unsigned before = writes;
            assert(submits == 23 && tk3d_csb_tracker.frame == 23 &&
                replay_passes == 23 - TEST_FINITE_FRAMES);
            assert(!clear_presents && TEST_REQUEST(24).token != 24);
            assert(tk3d_prepare_replay(dma) != 0 && writes == before);
        }
        if (scenario >= 214 && scenario <= 217) {
            assert(submits == TEST_REQUESTS && tk3d_csb_tracker.frame == TEST_REQUESTS - 1 &&
                replay_passes == TEST_REQUESTS - TEST_FINITE_FRAMES - 1);
            assert(!clear_presents && !TEST_REQUEST(TEST_REQUESTS).event_pair_seen);
        }
        if (scenario == 222 || scenario == 224) {
            assert(submits == 24 && tk3d_csb_tracker.frame == 23 &&
                replay_passes == 23 - TEST_FINITE_FRAMES);
            assert(event_waits == 1000 && !clear_presents);
            assert(tk3d_request_ports(24)->pending_count == 1 &&
                !TEST_REQUEST(24).event_pair_seen);
        }
        if (scenario == 225 || scenario == 226) {
            assert(submits == 24 && tk3d_csb_tracker.frame == 24 &&
                replay_passes == 23 - TEST_FINITE_FRAMES);
            assert(TEST_REQUEST(24).event_pair_seen &&
                !TEST_REQUEST(24).presented && !clear_presents);
        }
        if (scenario >= 227 && scenario <= 237) {
            unsigned before = writes;
            assert(submits == 23 && tk3d_csb_tracker.frame == 23 &&
                replay_passes == 23 - TEST_FINITE_FRAMES);
            assert(!clear_presents && !memcmp(rejected_requests, tk3d_requests,
                sizeof(rejected_requests)));
            assert(!memcmp(rejected_ports, tk3d_replay_ports, sizeof(rejected_ports)));
            assert(tk3d_replay_archived == rejected_archived);
            assert(tk3d_prepare_replay(dma) != 0 && writes == before);
            assert(!memcmp(rejected_requests, tk3d_requests, sizeof(rejected_requests)));
            assert(!memcmp(rejected_ports, tk3d_replay_ports, sizeof(rejected_ports)));
        }
        if (scenario == 240 || scenario == 241 || scenario == 250 || scenario == 251) {
            unsigned before = writes;
            assert(submits == TEST_REPLAY_FAULT_FRAME - 1 &&
                tk3d_csb_tracker.frame == submits &&
                replay_passes == submits - TEST_FINITE_FRAMES);
            assert(!clear_presents && tk3d_replay_archived == rejected_archived);
            assert(!memcmp(rejected_requests, tk3d_requests, sizeof(rejected_requests)));
            assert(!memcmp(rejected_ports, tk3d_replay_ports, sizeof(rejected_ports)));
            assert(tk3d_prepare_replay(dma) != 0 && writes == before);
        }
        if (scenario == 242 || scenario == 243 || scenario == 252 || scenario == 253) {
            assert(submits == TEST_REPLAY_FAULT_FRAME &&
                tk3d_csb_tracker.frame == submits - 1 &&
                replay_passes == submits - TEST_FINITE_FRAMES - 1);
            assert(!clear_presents && !TEST_REQUEST(submits).event_pair_seen &&
                !TEST_REQUEST(submits).presented);
        }
        if (scenario == 244 || scenario == 245 || scenario == 254 || scenario == 255) {
            unsigned before = writes;
            assert(submits == TEST_REPLAY_FAULT_FRAME &&
                tk3d_csb_tracker.frame == submits &&
                replay_passes == submits - TEST_FINITE_FRAMES - 1);
            assert(!clear_presents && TEST_REQUEST(submits).event_pair_seen &&
                !TEST_REQUEST(submits).presented);
            assert(tk3d_prepare_replay(dma) != 0 && writes == before);
            assert(!TEST_REQUEST(submits).presented);
        }
#endif
        if (scenario >= 110 && scenario <= 108 + (int)TEST_FINITE_FRAMES) {
            assert(submits == (unsigned)scenario - 108);
            assert(frame_passes == submits - 2 && frame_displays <= submits - 2);
        }
        if (scenario == 42 || scenario == 43 || scenario == 51) assert(submits == 1);
    }
#endif
    if (submits) {
        assert(gpu_engine_reset_recovery && retained == 1);
        assert(guard(I915_GPU_LIFECYCLE_SHUTDOWN) != 0);
    }
    previous_writes = writes;
#if GPU_TEST_3D_CUBE_DEMO
    {
        uint8_t saved_run[sizeof(tk3d_run)];
        assert(run_started == (tk3d_run.state != TK3D_RUN_FRESH));
        if (run_started) {
            assert(tk3d_run.state == (result != 0 ? TK3D_RUN_ERROR_RETAINED :
                run_stopped ? TK3D_RUN_STOPPED_RETAINED : TK3D_RUN_COMPLETE_RETAINED));
            assert(tk3d_run.result == result && tk3d_run.completed_frame == tk3d_csb_tracker.frame);
            assert(run_completed + run_stopped == (result == 0) &&
                run_failed == (result != 0));
        } else {
            assert(result != 0 && !run_completed && !run_failed);
        }
        memcpy(saved_run, &tk3d_run, sizeof(saved_run));
        check_terminal_guards(dma);
        if (scenario == 0 && !GPU_TEST_3D_CUBE_FAIL_BEFORE_32)
            check_terminal_transition_failures();
        check_consumed();
        assert(i915_tkernel_3d_execute_rcs_store_once() != 0 && writes == previous_writes);
        assert(i915_tkernel_3d_execute_rcs_store_with_stop(NULL, NULL) != 0 &&
            writes == previous_writes);
        assert(!memcmp(saved_run, &tk3d_run, sizeof(saved_run)));
    }
#else
    assert(i915_tkernel_3d_execute_rcs_store_once() != 0 && writes == previous_writes && !depth);
#endif
#if GPU_TEST_3D_RCS_CSB_TRACE && !GPU_TEST_3D_RCS_CSB_TRACK
    if (scenario == 0) {
        struct i915_gpu_engine_memory_plan trace_memory = {0};
        unsigned slot, saved_writes = writes;
        uint32_t *hwsp = (uint32_t *)((uint8_t *)dma + tk3d_frames[0].original[0]);
        check_captured_csb_trace();
        trace_memory.blocks[0].offset = tk3d_frames[0].original[0];
        trace_pattern = 1;
        for (slot = 0; slot < 12; slot++) {
            hwsp[16 + slot * 2] = 0x12340000 + slot;
            hwsp[17 + slot * 2] = 0x56780000 + slot;
        }
        hwsp[47] = 5;
        assert(tk3d_trace_csb(dma, &trace_memory, 0) == 0);
        assert(writes == saved_writes && trace_snapshots == TEST_FINITE_FRAMES + 2);
        assert(hwsp[47] == 5);
        for (slot = 0; slot < 12; slot++) {
            assert(hwsp[16 + slot * 2] == 0x12340000 + slot);
            assert(hwsp[17 + slot * 2] == 0x56780000 + slot);
        }
    }
#endif
    assert(munmap(dma, 0x800000) == 0);
    assert(munmap(directory, 12288) == 0);
    assert(munmap(alias, 0x800000) == 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-finite-submits-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source + "#ifndef COMPILE_I386\n" + cases + "\n#endif\n")
            options = ["-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                       "-DGPU_TEST_3D_RCS_TRIANGLE=1", "-DGPU_TEST_3D_RCS_CUBE=1",
                       "-DGPU_TEST_3D_RCS_CUBE_COLORS=1", "-DGPU_TEST_3D_RCS_CUBE_TWO_SUBMITS=1",
                       "-DGPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS=1",
                       "-ffunction-sections", "-fdata-sections", "-I", str(ROOT)]
            if smooth:
                options += ["-DGPU_TEST_3D_RCS_CUBE_SMOOTH=1"]
            if trace:
                options += ["-DGPU_TEST_3D_RCS_CSB_TRACE=1"]
            if track:
                options += ["-DGPU_TEST_3D_RCS_CSB_TRACK=1"]
            if preset:
                options = [option for option in options if not option.startswith("-DGPU_TEST_")]
                options += (["-DGPU_TEST_3D_CUBE_REPEAT_HIRES=1"] if hires else
                            ["-DGPU_TEST_3D_CUBE_DEMO=1"])
            if controlled_error:
                options += ["-DGPU_TEST_3D_CUBE_FAIL_BEFORE_32=1"]
            if long_run:
                options += ["-DGPU_TEST_3D_CUBE_REPEAT_LONG=1"]
            for present in ((True,) if preset else (False, True)):
                mode = options + (["-DGPU_TEST_3D_RCS_PRESENT=1"] if present else [])
                subprocess.run(["cc", *mode, str(cfile), "-Wl,--gc-sections",
                                "-o", str(binary)], check=True)
                scenarios = [0, 1, 2, 6, 8, 34, 42, 43, 51, 55,
                             97, 98, 99, 100, 104, 105, 106, 126,
                             *range(110, 125 if smooth else 117)]
                if present:
                    scenarios += [59, 60, 61, 62, 101, 102, 107, 108, 109, 125]
                if trace:
                    scenarios += list(range(130, 135))
                if track:
                    scenarios += list(range(140, 148))
                    scenarios += list(range(150, 160))
                    scenarios += list(range(160, 170))
                if preset:
                    scenarios += list(range(170, 188))
                    scenarios += list(range(190, 208))
                    scenarios += list(range(211, 219))
                    scenarios += list(range(220, 238))
                    scenarios += list(range(240, 246)) + list(range(250, 256))
                selected = (list(range(260, 280)) if boundary_stop else
                            [0] if controlled_error else scenarios)
                if hires and not controlled_error:
                    selected = ([260, 261, 265, 268, *range(269, 280)] if boundary_stop else
                                [0, 1, 2, 6, 8, 34, 42, 43, 51, 55,
                                 *range(97, 103), *range(104, 117), 125, 126,
                                 *range(130, 135), *range(140, 148), *range(150, 184),
                                 *range(190, 208), *range(211, 219),
                                 *range(220, 238), *range(240, 246)])
                if long_run and not controlled_error:
                    selected = (selected + list(range(280, 290)) if boundary_stop else
                                [0, 42, 125, 126, 170, 174, 181, 190, 207, 214,
                                 222, 225, 227, 235, 237,
                                 *range(240, 246), *range(250, 256)])
                for scenario in selected:
                    with self.subTest(present=present, scenario=scenario):
                        subprocess.run([str(binary), str(scenario)], check=True,
                                       timeout=30 if preset else 10)
                subprocess.run(["cc", *mode, "-m32", "-ffreestanding",
                                "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                                "-c", str(cfile), "-o", str(path / "test.o")], check=True)

    def test_direct_scanout_two_position_frames(self):
        self._direct_scanout_two_position_frames(False)

    def test_direct_scanout_completion_gates(self):
        self._direct_scanout_two_position_frames(True)

    def test_direct_scanout_three_frame_reuse(self):
        self._direct_scanout_two_position_frames(True, reuse=True)

    def test_direct_scanout_four_frame_reuse(self):
        self._direct_scanout_two_position_frames(True, reuse=True, four=True)

    def test_direct_scanout_eight_frame_reuse(self):
        self._direct_scanout_two_position_frames(True, reuse=True, four=True, eight=True)

    def test_direct_scanout_sixteen_frame_reuse(self):
        self._direct_scanout_two_position_frames(
            True, reuse=True, four=True, eight=True, sixteen=True)

    def test_direct_scanout_lrc_observation(self):
        self._direct_scanout_two_position_frames(True, reuse=True, four=True, lrc=True)

    def test_direct_scanout_context_replay(self):
        self._direct_scanout_two_position_frames(
            True, reuse=True, four=True, lrc=True, replay=True)

    def test_direct_scanout_context_replay_payload(self):
        self._direct_scanout_two_position_frames(
            True, reuse=True, four=True, lrc=True, replay=True, payload=True)

    def test_direct_scanout_context_six_requests(self):
        self._direct_scanout_two_position_frames(
            True, reuse=True, four=True, lrc=True, replay=True, payload=True, six=True)

    def test_direct_scanout_context_seven_requests(self):
        self._direct_scanout_two_position_frames(
            True, reuse=True, four=True, lrc=True, replay=True, payload=True,
            six=True, seven=True)

    def test_direct_scanout_context_eight_requests(self):
        self._direct_scanout_two_position_frames(
            True, reuse=True, four=True, lrc=True, replay=True, payload=True,
            six=True, seven=True, eight_requests=True)

    def test_direct_scanout_context_status_text(self):
        self._direct_scanout_two_position_frames(
            True, reuse=True, four=True, lrc=True, replay=True, payload=True,
            six=True, seven=True, eight_requests=True, status_text=True)

    def test_direct_scanout_context_nine_requests(self):
        self._direct_scanout_two_position_frames(
            True, reuse=True, four=True, lrc=True, replay=True, payload=True,
            six=True, seven=True, eight_requests=True, nine_requests=True)

    def test_direct_scanout_context_nine_status_text(self):
        self._direct_scanout_two_position_frames(
            True, reuse=True, four=True, lrc=True, replay=True, payload=True,
            six=True, seven=True, eight_requests=True, nine_requests=True, status_text=True)

    def test_direct_scanout_context_twelve_requests(self):
        self._direct_scanout_two_position_frames(
            True, reuse=True, four=True, lrc=True, replay=True, payload=True,
            six=True, seven=True, eight_requests=True, nine_requests=True, twelve_requests=True)

    def test_direct_scanout_context_twelve_status_text(self):
        self._direct_scanout_two_position_frames(
            True, reuse=True, four=True, lrc=True, replay=True, payload=True,
            six=True, seven=True, eight_requests=True, nine_requests=True,
            twelve_requests=True, status_text=True)

    def test_direct_scanout_context_presets(self):
        for preset in (1, 2):
            with self.subTest(preset=preset):
                self._direct_scanout_two_position_frames(
                    True, reuse=True, four=True, lrc=True, replay=True, payload=True,
                    six=True, seven=True, eight_requests=True, nine_requests=True,
                    twelve_requests=True, status_text=True, preset=preset)

    def test_fixed_context_api(self):
        for preset in (1, 2):
            with self.subTest(preset=preset):
                self._direct_scanout_two_position_frames(
                    True, reuse=True, four=True, lrc=True, replay=True, payload=True,
                    six=True, seven=True, eight_requests=True, nine_requests=True,
                    twelve_requests=True, status_text=True, preset=preset, api=True)

    def test_fixed_context_position_input(self):
        for preset in (1, 2):
            with self.subTest(preset=preset):
                self._direct_scanout_two_position_frames(
                    True, reuse=True, four=True, lrc=True, replay=True, payload=True,
                    six=True, seven=True, eight_requests=True, nine_requests=True,
                    twelve_requests=True, status_text=True, preset=preset, api=True,
                    position_input=True)

    def test_fixed_context_entry_dispatch_and_result(self):
        entry = extract_function((ROOT / "acrn_gpu_direct_test.c").read_text(),
                                 "int acrn_gpu_3d_rcs_store_entry(void)")
        harness = r'''
#include <assert.h>
#include <stddef.h>
#include "i915_tkernel_3d_lib.h"
#include "i915_gpu_drv.h"
static int init_calls, api_calls, legacy_calls, run_result, report_calls, report_status, corrupt_report;
static void cst_puts(const char *text) { assert(text != NULL); }
void i915_gpu_drv_set_log(i915_gpu_log_fn log) { assert(log == cst_puts); }
int i915_gpu_drv_init(void) { init_calls++; return 0; }
int i915_tkernel_3d_execute_rcs_store_once(void) {
    legacy_calls++; return run_result;
}
#if GPU_TEST_3D_CONTEXT_TEST
int i915_tkernel_3d_draw_fixed_contexts_once(void) {
    assert(0); return -99;
}
int i915_tkernel_3d_draw_fixed_contexts_offset_once(
    const struct i915_tkernel_3d_fixed_position *position) {
    assert(position && position->x_pixels == 16 && position->y_pixels == -16);
    api_calls++; return run_result;
}
int i915_tkernel_3d_get_fixed_result(struct i915_tkernel_3d_fixed_result *report) {
    report_calls++;
    report->result = corrupt_report ? -88 : run_result;
    return report_status;
}
#endif
int acrn_gpu_3d_rcs_store_entry(void);
int main(void) {
    int i;
    const int results[] = {0, -2, -77};
    for (i = 0; i < 3; i++) {
        run_result = results[i];
        assert(acrn_gpu_3d_rcs_store_entry() == run_result);
    }
    assert(init_calls == (GPU_TEST_3D_CONTEXT_TEST ? 0 : 3));
    assert(legacy_calls == init_calls);
    assert(api_calls == (GPU_TEST_3D_CONTEXT_TEST ? 3 : 0));
#if GPU_TEST_3D_CONTEXT_TEST
    assert(report_calls == 3);
    run_result = 0;
    report_status = -91;
    assert(acrn_gpu_3d_rcs_store_entry() == -91);
    run_result = -77;
    assert(acrn_gpu_3d_rcs_store_entry() == -77);
    report_status = 0;
    corrupt_report = 1;
    assert(acrn_gpu_3d_rcs_store_entry() == -77);
    run_result = 0;
    assert(acrn_gpu_3d_rcs_store_entry() == I915_GPU_ENGINE_ERR_STATE);
#else
    assert(!report_calls && !report_status && !corrupt_report);
#endif
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-fixed-context-entry-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "entry.c", path / "entry"
            cfile.write_text(harness + entry)
            for preset in (0, 1, 2):
                subprocess.run(
                    ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                     f"-DGPU_TEST_3D_CONTEXT_TEST={preset}",
                     "-DGPU_TEST_3D_RCS_STORE_ENTRY=1", "-I", str(ROOT),
                     str(cfile), "-o", str(binary)], check=True)
                subprocess.run([str(binary)], check=True)

    def _direct_scanout_two_position_frames(
            self, tracking, reuse=False, four=False, eight=False, sixteen=False,
            lrc=False, replay=False, payload=False, six=False, seven=False,
            eight_requests=False, status_text=False, nine_requests=False,
            twelve_requests=False, preset=0, api=False, position_input=False):
        engine = (ROOT / "i915_gpu_engine.c").read_text()
        lifecycle = engine[engine.index("static int gpu_engine_lifecycle_guard("):
                           engine.index("static int gpu_engine_journal_ready(void)")]
        harness = HARNESS
        if preset:
            harness = harness.replace(
                '#include "i915_gpu_engine.h"',
                '#include "i915_gpu_engine.h"\n#include "i915_dma_cpu_page.h"', 1)
        store = extract_function(harness, "static void emulate_store(void)")
        harness = harness.replace(store, r'''
static void emulate_store(void) {
    uint32_t *state, *ring, *batch;
    uint64_t pml4;
    uint32_t context = GPU_TEST_3D_RCS_CONTEXT_REPLAY && submits == 4U ? 2U : submits;
    assert(regs[0x2514 / 4] == context << 5);
    state = dma_pointer(ggtt_address(regs[0x2510 / 4] & ~4095U) + 4096U);
    assert(state[7] == (GPU_TEST_3D_RCS_CONTEXT_REPLAY && submits == 4U ? 112U : 32U));
    ring = dma_pointer(ggtt_address(state[9]));
    pml4 = ((uint64_t)state[49] << 32) | state[51];
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY
    if (submits == 4U) emulate_replay_prefix(state, ring, pml4);
#endif
    batch = dma_pointer(ppgtt_address(pml4,
        ring[GPU_TEST_3D_RCS_CONTEXT_REPLAY && submits == 4U &&
            scenario != 1420 ? 15U : 1U]));
    emulate_triangle(batch, pml4);
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY
    if (submits == 4U) emulate_replay_suffix(ring, pml4);
#endif
}
''')
        if replay:
            harness = harness.replace(
                "static void emulate_store(void) {",
                "static void emulate_replay_prefix(uint32_t *, uint32_t *, uint64_t);\n"
                "static void emulate_replay_suffix(uint32_t *, uint64_t);\n"
                "static void emulate_store(void) {", 1)
        write = extract_function(harness, "static void gpu_test_write_reg(")
        harness = harness.replace(write, write.replace(
            "GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS",
            "(GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS || "
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES)").replace(
            "submits < 2",
            "submits < TEST_DIRECT_FRAMES"))
        delay = extract_function(harness, "static int tk_dly_tsk(")
        harness = harness.replace(delay, r'''
static int tk_dly_tsk(int ms) {
    (void)delays;
    (void)playback_delays;
    (void)playback_presents;
    assert(ms == 1 || ms == 5000);
    clock_ms += ms;
    if (ms == 5000) {
        frame_delays++;
        if (scenario == 301 && submits == 1) return -1;
        if (scenario == 310 && submits == 2) return -1;
    }
    return 0;
}
''')
        read = extract_function(harness, "static uint32_t gpu_test_read_reg(")
        harness = harness.replace(read, read.replace(
            "    return regs[offset / 4];", r'''
    if (scenario == 304 && submits == 1 && offset == 0xCEC4) return 1U;
    if (scenario == 317 && submits == 2 && offset == 0xCEC4) return 1U;
    return regs[offset / 4];'''))
        if lrc:
            delay = extract_function(harness, "static int tk_dly_tsk(")
            harness = harness.replace(
                delay, "static void advance_lrc_model(int ms);\n" +
                delay.replace("    clock_ms += ms;",
                              "    clock_ms += ms;\n    advance_lrc_model(ms);"))
            read = extract_function(harness, "static uint32_t gpu_test_read_reg(")
            harness = harness.replace(
                read, "static void mutate_lrc_observation(void);\n" +
                read.replace("    return regs[offset / 4];",
                             "    if (offset == 0x23A0U) mutate_lrc_observation();\n"
                             "    return regs[offset / 4];"))
        mocks = r'''
static uint32_t scanout_pixels[2][I915_GPU_WIDTH * I915_GPU_HEIGHT];
static unsigned front_surface, begins, presents;
static struct i915_gpu_scanout_access *scanout_owner;
static unsigned late_frame(void) {
    if (scenario >= 600 && scenario <= 719)
        return 5U + (unsigned)(scenario - 600) / 10U;
    if (scenario >= 800 && scenario <= 883)
        return 5U + (unsigned)(scenario - 800) / 7U;
    return 0U;
}
static unsigned late_fault(void) {
    return scenario >= 800 && scenario <= 883 ?
        (unsigned)(scenario - 800) % 7U : 7U;
}
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE
static uint32_t before_reuse[2][I915_GPU_WIDTH * I915_GPU_HEIGHT];
static unsigned reuse_gate_passes, reuse_passes, reuse_vblanks, writes_before_reuse;
static unsigned sixteen_passes;
static unsigned lrc_passes, lrc_fields;
#if GPU_TEST_3D_RCS_LRC_TRACE
static unsigned lrc_reads[TEST_DIRECT_FRAMES], lrc_writes;
static unsigned lrc_model_saves, lrc_model_csb_updates, lrc_model_delays;
static uint32_t lrc_before[43][1024];
static uint32_t lrc_hwsp_before[1024];
static void capture_lrc_memory(void);
static void check_lrc_memory(void);
#endif
static unsigned reuse_fault(void) {
    if (scenario >= 900 && scenario <= 1199)
        return begins == 5U + (unsigned)(scenario - 900) / 25U ?
            400U + (unsigned)(scenario - 900) % 25U : 0U;
    return scenario >= 500 && scenario <= 524 && begins == 4U ?
        scenario - 100 : (scenario < 500 ? scenario : 0);
}
static void mutate_scanout_reuse_gate(void);
void i915_gpu_drv_get_status(struct i915_gpu_status *status) {
    memset(status, 0, sizeof(*status));
    status->display_started = 1U;
    status->front_buffer = front_surface;
    status->plane_surface = gpu_surface_offsets[front_surface];
    status->plane_surface_live = status->plane_surface;
    status->plane_control = 1U << 31;
    status->frame_count = 100U + reuse_vblanks;
    status->ring_fault = regs[0xCEC4 / 4];
    if (reuse_fault() == 412) status->plane_surface ^= 0x900000U;
    if (reuse_fault() == 413 || (reuse_fault() == 416 && reuse_vblanks == begins - 2U))
        status->plane_surface_live ^= 0x900000U;
    if (reuse_fault() == 415) status->frame_count = 100U;
    if (reuse_fault() == 424) status->plane_control = UINT32_MAX;
}
int i915_gpu_drv_wait_vblank(uint32_t timeout) {
    assert(timeout == 100U && submits == begins - 1U && presents == submits && depth == 2);
    if (reuse_fault() == 414) return -2;
    reuse_vblanks++;
    if (reuse_fault() == 417) regs[0xCEC4 / 4] = 1U;
    if (reuse_fault() == 418) regs[0x209C / 4] = 0U;
    return 0;
}
#endif
int i915_gpu_drv_start(void) {
    assert(!depth && !submits);
    gpu_display_started = 1;
    return 0;
}
int i915_gpu_drv_scanout_access_begin(struct i915_gpu_scanout_access *access) {
    unsigned back = front_surface ^ 1U;
    begins++;
    assert(!scanout_owner && depth == 1);
    if (scenario == 302 && begins == 2) return -2;
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE
    if (begins >= 3U) {
        memcpy(before_reuse, scanout_pixels, sizeof(before_reuse));
        writes_before_reuse = writes;
        if (reuse_fault() == 400) return -2;
    }
#endif
    depth++;
    access->base = scanout_pixels[back];
    access->generation = 7U;
    access->width = I915_GPU_WIDTH;
    access->height = I915_GPU_HEIGHT;
    access->pitch_bytes = I915_GPU_STRIDE;
    access->mapped_bytes = sizeof(scanout_pixels[back]);
    access->surface = back;
    access->aperture_wc = 1U;
    scanout_owner = access;
    if (scenario == 303 && begins == 2) regs[0x800000 / 4] ^= 0x1000U;
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE
    if (begins >= 3U) mutate_scanout_reuse_gate();
#endif
    return 0;
}
int i915_gpu_drv_scanout_access_end(struct i915_gpu_scanout_access *access) {
    assert(scanout_owner == access);
    scanout_owner = NULL;
    memset(access, 0, sizeof(*access));
    depth--;
    return 0;
}
int i915_gpu_drv_scanout_access_present(struct i915_gpu_scanout_access *access) {
    assert(scanout_owner == access && depth == 2);
    if ((scenario == 309 && submits == 2) || scenario == 315) return -2;
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE
    if (scenario == 365 && submits == 3U) return -2;
    if (scenario == 385 && submits == 4U) return -2;
    if (submits == late_frame() && late_fault() == 5U) return -2;
#endif
    assert(access->surface == (front_surface ^ 1U));
    front_surface = access->surface;
    presents++;
    scanout_owner = NULL;
    memset(access, 0, sizeof(*access));
    depth--;
    return 0;
}
'''
        if preset:
            mocks += r'''
static unsigned dma_cpu_page_calls;
int i915_dma_cpu_page_ref(VP alias, UINT page, I915_DMA_CPU_PAGEINFO *info) {
    assert(page < 2048U && page == dma_cpu_page_calls);
    assert((uintptr_t)alias == 0x80000000U);
    dma_cpu_page_calls++;
    if (scenario == 5108 && page == 1024U) return -77;
    memset(info, 0, sizeof(*info));
    info->version = 1U;
    info->virtual_address = (uint32_t)(uintptr_t)alias + page * 4096U;
    info->physical_address = 0x40000000U + page * 4096U;
    info->logical_space = 42U;
    info->cr0 = 0x80010033U;
    info->cr3 = 0x02872000U;
    info->cr4 = 0x98U;
    info->pat_low = 0x00070406U;
    info->pat_high = 1U;
    info->pde = page < 1024U ? 0x00100007U : 0x00200017U;
    info->pte = info->physical_address | 0x67U;
    return E_OK;
}
'''
        checks = r'''
static void mutate_unused_position_frame(void) {
    dma_pointer(0x40000000U + tk3d_second.offsets[20])[0] ^= 1U;
}
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE
static uint32_t second_pages[43][1024];
#endif
static void emulate_triangle(uint32_t *batch, uint64_t pml4) {
    static uint32_t first_pages[43][1024];
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES
    static uint32_t third_pages[43][1024];
#endif
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES
    static uint32_t prior_pages[TEST_DIRECT_FRAMES][43][1024];
#endif
#endif
    uint32_t count = tk3d_triangle.batch.dword_count + 9U + 50U;
    uint32_t vb = tk3d_triangle.plan.spans[17].destination_dword + 58U;
    uint32_t surface = front_surface ^ 1U;
    uint32_t surface_offset = tk3d_triangle.layout.surface_state_offset;
    uint32_t *state = dma_pointer(ppgtt_address(pml4,
        tk3d_triangle.request.virtual_base +
        tk3d_triangle.layout.surface_offset + surface_offset));
    uint32_t *vertices = dma_pointer(ppgtt_address(pml4, batch[vb + 2U]));
    uint32_t *scratch = dma_pointer(ppgtt_address(pml4,
        tk3d_triangle.sync.scratch_address));
    uint32_t *completion = dma_pointer(ppgtt_address(pml4,
        tk3d_triangle.completion.completion_address));
    uint32_t page, x, y, t, i, draws = 0U;
    uint32_t x0 = (I915_GPU_WIDTH - 512U) / 2U;
    uint32_t payload = GPU_TEST_3D_RCS_CONTEXT_REPLAY && submits == 4U ? 2U : submits;
    uint32_t position = GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD && submits == 4U &&
        scenario != 1420 && scenario != 1421 ? 4U : payload;
    uint32_t y0 = (I915_GPU_HEIGHT - 512U) / 2U + 128U +
        (submits > 1 && !(submits == 2 && scenario == 316) ? ((position - 1U) % 4U) * 64U : 0U);
    uint32_t *pixels = scanout_pixels[surface];
    assert(submits >= 1 && submits <= TEST_DIRECT_FRAMES &&
        presents == submits - 1);
    assert(batch[count - 1U] == 0x05000000U && batch[count - 3U] == payload);
    assert(batch[vb] == 0x78080003U && batch[vb + 4U] == 192U);
    assert(batch[count - 20U] == 0x7B000005U && batch[count - 18U] == 6U);
    for (i = 0U; i < count; i++) draws += batch[i] == 0x7B000005U;
    assert(draws == 1U);
    assert(state[8] == 0x02800000U);
    for (page = 0U; page < sizeof(scanout_pixels[0]) / 4096U; page++)
        assert(ppgtt_address(pml4, state[8] + page * 4096U) ==
            gpu_surface_phys[surface] + page * 4096U);
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD
    if (submits == 4U) {
        uint32_t *old_batch = dma_pointer(0x40000000U + tk3d_request_page(2U, 20U));
        uint32_t *old_vertices = dma_pointer(ppgtt_address(pml4, old_batch[vb + 2U]));
        assert(batch == dma_pointer(0x40000000U +
            tk3d_request_page(2U, scenario == 1420 ? 20U : 22U)));
        assert(vertices == (scenario == 1420 ? old_vertices :
            dma_pointer(0x40000000U + tk3d_request_page(2U, 23U))));
        if (scenario == 1421) vertices = old_vertices;
        if (scenario == 1423) y0 -= 128U;
    }
#endif
    for (i = 0U; i < 6U; i++) {
        float px, py, w;
        memcpy(&px, &vertices[i * 8U], 4U);
        memcpy(&py, &vertices[i * 8U + 1U], 4U);
        memcpy(&w, &vertices[i * 8U + 3U], 4U);
        assert(w == 1.0F);
        assert(px * 256.0F + 256.0F ==
            64U + (i / 3U) * 224U + (i % 3U == 1U ? 160U : 0U));
        assert(py * 256.0F + 256.0F ==
            128U + ((position - 1U) % 4U) * 64U + (i % 3U == 2U ? 160U : 0U));
    }
    if (submits >= 2U) {
        for (page = 0U; page < 43U; page++) {
#if GPU_TEST_3D_RCS_CSB_TRACK
            if (page == 0U) continue;
#endif
            assert(!memcmp(first_pages[page],
                dma_pointer(0x40000000U + tk3d_second.original[page]), 4096U));
            for (i = 0U; i < 43U; i++)
                assert(tk3d_second.offsets[page] != tk3d_second.original[i]);
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE
            if (submits >= 3U && !(GPU_TEST_3D_RCS_CONTEXT_REPLAY && submits == 4U)) {
                assert(!memcmp(second_pages[page],
                    dma_pointer(0x40000000U + tk3d_scanout_frames[0].offsets[page]), 4096U));
                for (i = 0U; i < 43U; i++)
                    assert(tk3d_second.offsets[page] != tk3d_scanout_frames[0].offsets[i]);
            }
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES
            if (submits == 4U) {
                assert(!memcmp(third_pages[page],
                    dma_pointer(0x40000000U + tk3d_scanout_frames[1].offsets[page]), 4096U));
                for (i = 0U; i < 43U; i++)
                    assert(tk3d_second.offsets[page] != tk3d_scanout_frames[1].offsets[i]);
            }
#endif
#endif
        }
        if (scenario == 305) return;
    }
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES
    for (t = 1U; t < submits; t++)
        for (page = 1U; page < 43U; page++) {
            assert(!memcmp(prior_pages[t - 1U][page],
                dma_pointer(0x40000000U + tk3d_request_page(t, page)), 4096U));
            for (i = 0U; i < 43U; i++)
                assert(tk3d_request_page(submits, page) != tk3d_request_page(t, i));
        }
#endif
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE
    if (submits >= 3U) {
        assert(reuse_gate_passes == submits - 2U && reuse_vblanks == submits - 2U &&
            front_surface == ((submits - 1U) & 1U));
        if (scenario == 360) return;
        if (scenario == 380 && submits == 4U) return;
        if (submits == late_frame() && late_fault() == 0U) return;
    }
#endif
    memcpy(&scratch[256U / 4U], vertices, 192U);
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD
    if (submits == 4U && scenario == 1422) {
        uint32_t *old_batch = dma_pointer(0x40000000U + tk3d_request_page(2U, 20U));
        memcpy(&scratch[256U / 4U],
            dma_pointer(ppgtt_address(pml4, old_batch[vb + 2U])), 192U);
    }
    if (submits == 2U && (scenario == 1410 || scenario == 1411))
        dma_pointer(0x40000000U + tk3d_request_page(2U,
            scenario == 1410 ? 22U : 23U))[0] ^= 1U;
#endif
    scratch[512U / 4U] = 192U;
    for (t = 0U; t < 2U; t++)
        for (y = 0U; y < 159U; y++)
            for (x = 0U; x < 159U - y; x++)
                pixels[(y0 + y) * I915_GPU_WIDTH + x0 + 64U + t * 224U + x] =
                    t == 0U ? 0x00F00000U : 0x0000C000U;
    *completion = payload;
#if GPU_TEST_3D_RCS_LRC_TRACE
    {
        uint32_t *saved = dma_pointer(0x40000000U + tk3d_request_page(submits, 2U));
        if (!(submits == 2U &&
            ((scenario >= 1240 && scenario <= 1243) || scenario == 1247 ||
             (GPU_TEST_3D_RCS_CONTEXT_REPLAY && scenario == 1330)))) {
            saved[3] = GPU_TEST_3D_RCS_CONTEXT_REPLAY ? 0xFFFF0008U : 0x00010001U;
            saved[5] = saved[7];
        }
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY
        if (submits == 2U && scenario == 1331) saved[49] ^= 1U;
        if (submits == 2U && scenario == 1332) batch[0] ^= 1U;
#endif
    }
#endif
    if ((scenario == 306 && submits == 2U) || scenario == 311)
        scratch[256U / 4U + 40U] ^= 1U;
    if ((scenario == 307 && submits == 2U) || scenario == 312)
        pixels[(y0 - 1U) * I915_GPU_WIDTH + x0 + 64U] = 0x00FF0000U;
    if (scenario == 308 && submits == 2U) scanout_pixels[front_surface][0] = 1U;
    if (scenario == 314 && submits == 2U) *completion = 1U;
    if (submits == 1U)
        for (page = 0U; page < 43U; page++)
            memcpy(first_pages[page],
                dma_pointer(0x40000000U + tk3d_second.original[page]), 4096U);
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE
    if (submits == late_frame()) {
        if (late_fault() == 1U) scratch[256U / 4U + 40U] ^= 1U;
        if (late_fault() == 2U) pixels[0] = 1U;
        if (late_fault() == 3U) scanout_pixels[front_surface][0] = 1U;
        if (late_fault() == 4U) *completion = submits - 1U;
    }
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES
    for (page = 1U; page < 43U; page++)
        memcpy(prior_pages[submits - 1U][page],
            dma_pointer(0x40000000U + tk3d_request_page(submits, page)), 4096U);
#endif
    if (submits == 2U)
        for (page = 0U; page < 43U; page++)
            memcpy(second_pages[page],
                dma_pointer(0x40000000U + tk3d_scanout_frames[0].offsets[page]), 4096U);
    if (submits == 3U) {
        if (scenario == 361) scratch[256U / 4U + 40U] ^= 1U;
        if (scenario == 362) pixels[0] = 1U;
        if (scenario == 363) scanout_pixels[front_surface][0] = 1U;
        if (scenario == 364) *completion = 2U;
    }
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES
    if (submits == 3U)
        for (page = 0U; page < 43U; page++)
            memcpy(third_pages[page],
                dma_pointer(0x40000000U + tk3d_scanout_frames[1].offsets[page]), 4096U);
    if (submits == 4U) {
        if (scenario == 381) scratch[256U / 4U + 40U] ^= 1U;
        if (scenario == 382) pixels[0] = 1U;
        if (scenario == 383) scanout_pixels[front_surface][0] = 1U;
        if (scenario == 384) *completion = 3U;
    }
#endif
#endif
}
#if GPU_TEST_3D_RCS_CSB_TRACK
static void check_bound_submit(void) {
    uint32_t slot = submits;
    assert(slot < TK3D_REQUESTS && tk3d_requests[slot].token == slot + 1U);
    assert(tk3d_requests[slot].generation == 7U);
    assert(tk3d_requests[slot].descriptor ==
        (((uint64_t)regs[0x2514 / 4] << 32) | (regs[0x2510 / 4] & ~4U)));
    assert(tk3d_csb_tracker.frame == slot && tk3d_request_ports(slot + 1U)->pending_count == 1U);
    assert(tk3d_csb_tracker.head == (2U * slot + 11U) % 12U);
    assert(tk3d_csb_tracker.ports.schedule_out_mask[0] == (1U << slot) - 1U);
    if (slot > 0U)
        assert(tk3d_requests[slot - 1U].verified && tk3d_requests[slot - 1U].event_pair_seen &&
            tk3d_requests[slot - 1U].presented);
}
static void inject_exit_fault(void) {
    assert(GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE && submits == 3U);
}
static void advance_request_events(void) { assert(0); }
static void emulate_csb_events(void) {
    uint32_t *hwsp = dma_pointer(0x40000000U + tk3d_second.original[0]);
    uint32_t enter = (hwsp[47] + 1U) % 12U, leave = (enter + 1U) % 12U;
    uint32_t context = regs[0x2514 / 4] >> 5;
    unsigned inject = (scenario >= 330 && scenario <= 339 && submits == 1U) ||
        (scenario >= 340 && scenario <= 349 && submits == 2U) ||
        (scenario >= 350 && scenario <= 359 && submits == 3U) ||
        (scenario >= 370 && scenario <= 379 && submits == 4U) ||
        (scenario >= 600 && scenario <= 719 && submits == late_frame());
    uint32_t fault = scenario >= 600 && scenario <= 719 ?
        (unsigned)(scenario - 600) % 10U : (unsigned)scenario % 10U;
    hwsp[16U + enter * 2U] = (context << 15) | 1U;
    hwsp[17U + enter * 2U] = 0x03FF8000U;
    hwsp[16U + leave * 2U] = 0x03FF8000U;
    hwsp[17U + leave * 2U] = context << 15;
    hwsp[47] = leave;
#if GPU_TEST_3D_RCS_LRC_TRACE
    if (submits == 2U) {
        if (scenario == 1244 || scenario == 1245) {
            memcpy(&hwsp[16U + enter * 2U], &hwsp[16], 4U * sizeof(uint32_t));
        }
        if (scenario == 1246 || scenario == 1248)
            hwsp[47] = (enter + 11U) % 12U;
        if (scenario >= 1244 && scenario <= 1246)
            capture_lrc_memory();
    }
#endif
    if (!inject) return;
    if (fault == 0U) hwsp[47] = (enter + 11U) % 12U;
    if (fault == 1U) hwsp[47] = enter;
    if (fault == 2U) hwsp[16U + enter * 2U] ^= 0x8000U;
    if (fault == 3U) hwsp[17U + leave * 2U] ^= 0x8000U;
    if (fault == 4U) hwsp[47] = (leave + 1U) % 12U;
    if (fault == 5U) hwsp[16U + ((leave + 1U) % 12U) * 2U] ^= 1U;
    if (fault == 6U) regs[0x209C / 4] = 0U;
    if (fault == 7U) regs[0xCEC4 / 4] = 1U;
    if (fault == 8U) tk3d_requests[submits - 1U].descriptor ^= 0x1000U;
    if (fault == 9U) tk3d_requests[submits - 1U].generation = 8U;
}
#endif
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE
static void mutate_scanout_reuse_gate(void) {
    struct i915_gpu_scanout_access *a = &tk3d_direct_scanout_access;
    uint32_t count = tk3d_triangle.batch.dword_count + 9U + 50U;
    unsigned fault = reuse_fault(), prior = begins - 2U;
    if (fault == 401) a->surface ^= 1U;
    if (fault == 402) a->base = scanout_pixels[front_surface];
    if (fault == 403) a->generation = 8U;
    if (fault == 404) a->mapped_bytes -= 4096U;
    if (fault == 405) a->width--;
    if (fault == 406) a->pitch_bytes -= 4U;
    if (fault == 407) a->aperture_wc = 0U;
    if (fault == 408) tk3d_requests[0].presented = 0U;
    if (fault == 409) dma_pointer(0x40000000U + tk3d_request_page(prior, 21U))[0] ^= 1U;
    if (fault == 410) {
        uint32_t *hwsp = dma_pointer(0x40000000U + tk3d_request_page(1U, 0U));
        hwsp[47] = (hwsp[47] + 1U) % 12U;
    }
    if (fault == 411) tk3d_requests[prior - 1U].descriptor ^= 0x1000U;
    if (fault == 419)
        dma_pointer(0x40000000U + tk3d_request_page(prior, 20U))[count - 6U] ^= 1U << 12;
    if (fault == 420) regs[(0x800000U + gpu_surface_offsets[a->surface] / 4096U * 8U) / 4U] ^= 0x1000U;
    if (fault == 421) tk3d_requests[prior - 1U].verified = 0U;
    if (fault == 422) dma_pointer(0x40000000U + tk3d_request_page(begins, 21U))[0] = begins;
    if (fault == 423) tk3d_csb_tracker.ports.schedule_out_mask[0] ^= 4U;
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES
    if (scenario == 525 && begins == 4U) tk3d_requests[2].presented = 0U;
    if (scenario == 526 && begins == 4U)
        dma_pointer(0x40000000U + tk3d_request_page(3U, 21U))[0] = 9U;
    if (scenario == 527 && begins == 4U) tk3d_requests[2].descriptor ^= 0x1000U;
    if (scenario == 528 && begins == 4U)
        dma_pointer(0x40000000U + tk3d_request_page(4U, 20U))[count - 6U] ^= 1U << 12;
    if (scenario == 529 && begins == 4U) tk3d_requests[2].generation = 8U;
#endif
}
#endif
'''
        if lrc:
            checks += r'''
#if GPU_TEST_3D_RCS_LRC_TRACE
static int lrc_model_success(void) {
    return scenario == 300 || scenario == 1241 || scenario == 1242 ||
        scenario == 1243 || scenario == 1247 || scenario == 1248;
}
static void advance_lrc_model(int ms) {
    if (ms != 1 || submits != 2U ||
        (scenario != 1246 && scenario != 1248)) return;
    lrc_model_delays++;
    if (scenario == 1248 && lrc_model_delays == 3U)
        dma_pointer(0x40000000U + tk3d_request_page(1U, 0U))[47] = 3U;
}
static void capture_lrc_memory(void) {
    uint32_t page;
    lrc_writes = writes;
    for (page = 0U; page < 43U; page++)
        memcpy(lrc_before[page],
            dma_pointer(0x40000000U + tk3d_request_page(submits, page)), 4096U);
    memcpy(lrc_hwsp_before,
        dma_pointer(0x40000000U + tk3d_request_page(1U, 0U)), 4096U);
}
static void finish_lrc_model_save(void) {
    uint32_t *saved = dma_pointer(0x40000000U + tk3d_request_page(2U, 2U));
    assert(submits == 2U);
    assert(dma_pointer(0x40000000U + tk3d_request_page(2U, 21U))[0] == 2U);
    assert(tk3d_requests[1].verified && !tk3d_requests[1].presented);
    assert(saved[3] == 0x00090009U && saved[5] == 0U && saved[7] == 32U);
    saved[3] = 0xFFFF0008U;
    saved[5] = 32U;
    lrc_model_saves++;
    /* Account only for the modeled device write in the read-only snapshots. */
    second_pages[2][3] = lrc_before[2][3] = saved[3];
    second_pages[2][5] = lrc_before[2][5] = saved[5];
}
static void mutate_lrc_observation(void) {
    uint32_t *saved, *hwsp;
    unsigned read, fault = (unsigned)(scenario - 1200) % 8U;
    if (scenario == 1245 && submits == 2U && tk3d_csb_tracker.frame == 1U) {
        if (!lrc_model_csb_updates) {
            lrc_model_csb_updates++;
            hwsp = dma_pointer(0x40000000U + tk3d_request_page(1U, 0U));
            hwsp[20] = (2U << 15) | 1U;
            hwsp[21] = 0x03FF8000U;
            hwsp[22] = 0x03FF8000U;
            hwsp[23] = 2U << 15;
            memcpy(&lrc_hwsp_before[20], &hwsp[20], 4U * sizeof(uint32_t));
        }
        return;
    }
    if (!submits || tk3d_csb_tracker.frame != submits ||
        tk3d_requests[submits - 1U].presented) return;
    read = ++lrc_reads[submits - 1U];
    saved = dma_pointer(0x40000000U + tk3d_request_page(submits, 2U));
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY
    if (submits == 2U && scenario == 1333 && read == 9U)
        dma_pointer(0x40000000U + tk3d_request_page(2U, 7U))[1] ^= 1U;
    if (read == 1U) capture_lrc_memory();
    return;
#endif
    if (submits == 2U &&
        ((scenario == 1240 && read == 3U) ||
         (scenario == 1241 && read == 1U) ||
         (scenario == 1242 && read == 5U) ||
         (scenario == 1247 && read == 2U)))
        finish_lrc_model_save();
    if (scenario >= 1200 && scenario <= 1231 &&
        submits == 1U + (unsigned)(scenario - 1200) / 8U) {
        if (read == 1U) {
            if (fault == 1U) saved[5] = UINT32_MAX;
            if (fault == 2U) saved[4] ^= 4U;
            if (fault == 3U) saved[9] ^= 0x1000U;
            if (fault == 4U)
                dma_pointer(0x40000000U + tk3d_request_page(submits, 21U))[0] = submits - 1U;
            if (fault == 5U) regs[0xCEC4 / 4] = 1U;
            if (fault == 6U) {
                hwsp = dma_pointer(0x40000000U + tk3d_request_page(1U, 0U));
                hwsp[16] ^= 1U;
            }
            if (fault == 7U) tk3d_requests[submits - 1U].generation = 8U;
        }
        if (read == 3U && fault == 0U) {
            saved[5] ^= 8U;
            lrc_before[2][5] = saved[5];
        }
    }
    if (read == 1U) capture_lrc_memory();
}
static void check_lrc_memory(void) {
    uint32_t page;
    assert(writes == lrc_writes);
    for (page = 0U; page < 43U; page++)
        assert(!memcmp(lrc_before[page],
            dma_pointer(0x40000000U + tk3d_request_page(submits, page)), 4096U));
    assert(!memcmp(lrc_hwsp_before,
        dma_pointer(0x40000000U + tk3d_request_page(1U, 0U)), 4096U));
}
static void check_lrc_trace_hex(const char *s, uint32_t value) {
    uint32_t context_offset, context = tk3d_request_context(submits);
    uint64_t descriptor;
    if (strncmp(s, "LRC trace ", 10)) return;
    context_offset = tk3d_request_page(submits, 1U);
    descriptor = (uint64_t)(0x02000000U + context_offset) |
        0x119ULL | ((uint64_t)context << 37);
    lrc_fields++;
    if (!strcmp(s, "LRC trace context ID")) assert(value == context);
    else if (!strcmp(s, "LRC trace request frame") ||
        !strcmp(s, "LRC trace completion token")) assert(value == submits);
    else if (!strcmp(s, "LRC trace generation low")) assert(value == 7U);
    else if (!strcmp(s, "LRC trace generation high")) assert(value == 0U);
    else if (!strcmp(s, "LRC trace descriptor low")) assert(value == (uint32_t)descriptor);
    else if (!strcmp(s, "LRC trace descriptor high")) assert(value == (uint32_t)(descriptor >> 32));
    else if (!strcmp(s, "LRC trace LRCA")) assert(value == 0x02000000U + context_offset);
    else if (!strcmp(s, "LRC trace register image offset"))
        assert(value == tk3d_request_page(submits, 2U));
    else if (!strcmp(s, "LRC trace CSB head")) assert(value == (2U * submits - 1U) % 12U);
    else if (!strcmp(s, "LRC trace context control raw"))
        assert(value == (GPU_TEST_3D_RCS_CONTEXT_REPLAY ?
            (scenario == 1330 && submits == 2U ? 0x00090009U : 0xFFFF0008U) :
            submits != 2U ? 0x00010001U :
            scenario == 1242 || scenario == 1243 ? 0x00090009U :
            scenario == 1241 || scenario == 1247 ? 0xFFFF0008U : 0x00010001U));
    else if (!strcmp(s, "LRC trace ring head raw"))
        assert(value == (GPU_TEST_3D_RCS_CONTEXT_REPLAY && submits == 4U ? 112U :
            GPU_TEST_3D_RCS_CONTEXT_REPLAY && scenario == 1330 && submits == 2U ? 0U :
            submits == 2U &&
            (scenario == 1242 || scenario == 1243) ? 0U : 32U));
    else if (!strcmp(s, "LRC trace ring tail raw"))
        assert(value == (GPU_TEST_3D_RCS_CONTEXT_REPLAY && submits == 4U ? 112U : 32U));
    else if (!strcmp(s, "LRC trace ring start raw"))
        assert(value == 0x02000000U + tk3d_request_page(submits, 16U));
    else if (!strcmp(s, "LRC trace ring control raw")) assert(value == 0x3001U);
    else assert(0);
}
#endif
'''
        if replay:
            checks = checks.replace(
                "tk3d_request_page(submits,", "tk3d_request_page(tk3d_request_context(submits),")
            checks = checks.replace(
                "tk3d_request_page(4U,", "tk3d_request_page(2U,")
            checks = checks.replace(
                "tk3d_request_page(begins,", "tk3d_request_page(tk3d_request_context(begins),")
            checks = checks.replace(
                "    unsigned fault = reuse_fault(), prior = begins - 2U;",
                "    unsigned fault = reuse_fault(), prior = begins - 2U;\n"
                "    if (begins == 4U) inject_replay_gate_fault();")
            checks = (
                "static void inject_replay_gate_fault(void);\n" + checks + r'''
static unsigned char replay_old_requests[sizeof(tk3d_requests[0]) * 3U];
static struct i915_tkernel_3d_rcs_csb_ports replay_old_ports;
static void inject_replay_gate_fault(void) {
    uint32_t *lrc = dma_pointer(0x40000000U + tk3d_request_page(2U, 2U));
    uint32_t *hwsp = dma_pointer(0x40000000U + tk3d_request_page(1U, 0U));
    memcpy(replay_old_requests, tk3d_requests, sizeof(replay_old_requests));
    replay_old_ports = tk3d_csb_tracker.ports;
    if (scenario == 1300) lrc[5] = 0U;
    if (scenario == 1301) lrc[7] = 0U;
    if (scenario == 1302) lrc[3] |= 1U;
    if (scenario == 1303) lrc[9] ^= 4096U;
    if (scenario == 1304) lrc[11] = 0U;
    if (scenario == 1305) lrc[51] ^= 4096U;
    if (scenario == 1306) lrc[49] ^= 1U;
    if (scenario == 1307) dma_pointer(0x40000000U + tk3d_request_page(2U, 20U))[0] ^= 1U;
    if (scenario == 1308) dma_pointer(0x40000000U + tk3d_request_page(2U, 26U))[0] ^= 1U;
    if (scenario == 1309) dma_pointer(0x40000000U + tk3d_request_page(2U, 16U))[26] = 2U;
    if (scenario == 1310) dma_pointer(0x40000000U + tk3d_request_page(2U, 21U))[0] = 0U;
    if (scenario == 1311) dma_pointer(0x40000000U + tk3d_request_page(2U, 37U))[128] = 193U;
    if (scenario == 1312) dma_pointer(0x40000000U + tk3d_request_page(2U, 7U))[1] ^= 1U;
    if (scenario == 1313) dma_pointer(0x40000000U + tk3d_request_page(2U, 0U))[0] ^= 1U;
    if (scenario == 1314) tk3d_triangle.pool.generation++;
    if (scenario == 1315) hwsp[28] = (2U << 15) | 1U;
    if (scenario == 1316) tk3d_csb_tracker.head = 3U;
    if (scenario == 1317) hwsp[47] = 6U;
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD
    if (scenario == 1400 || scenario == 1401)
        dma_pointer(0x40000000U + tk3d_request_page(2U,
            scenario == 1400 ? 22U : 23U))[0] ^= 1U;
    if (scenario == 1402) {
        uint32_t *ring = dma_pointer(0x40000000U + tk3d_request_page(2U, 16U));
        ring[15] = ring[1];
    }
    if (scenario == 1403) {
        uint32_t vertex = tk3d_triangle.plan.spans[17].destination_dword + 58U;
        dma_pointer(0x40000000U + tk3d_request_page(2U, 22U))[vertex + 2U] =
            dma_pointer(0x40000000U + tk3d_request_page(2U, 20U))[vertex + 2U];
    }
    if (scenario == 1404)
        dma_pointer(0x40000000U + tk3d_request_page(2U, 27U))[0] ^= 1U;
#endif
}
static void inject_replay_after_tail(void) {
    if (scenario == 1318)
        dma_pointer(0x40000000U + tk3d_request_page(2U, 20U))[0] ^= 1U;
    if (scenario == 1319)
        dma_pointer(0x40000000U + tk3d_request_page(1U, 0U))[28] = (2U << 15) | 1U;
}
static void inject_replay_final_fault(void) {
    if (scenario == 1340) dma_pointer(0x40000000U + tk3d_request_page(2U, 21U))[0] = 2U;
    if (scenario == 1341) tk3d_triangle.pool.generation++;
    if (scenario == 1342) tk3d_requests[3].descriptor ^= 4096U;
}
static void emulate_replay_prefix(uint32_t *state, uint32_t *ring, uint64_t pml4) {
    uint32_t page, word, expected;
    uint32_t *counter = dma_pointer(ppgtt_address(pml4, ring[10]));
    uint32_t *hwsp = dma_pointer(0x40000000U + tk3d_request_page(1U, 0U));
    assert(state[3] == 0xFFFF0008U && state[5] == 32U && state[7] == 112U);
    assert(tk3d_requests[1].token == 2U && tk3d_requests[3].token == 4U);
    assert(tk3d_requests[1].descriptor == tk3d_requests[3].descriptor);
    assert(tk3d_requests[1].completion_offset == tk3d_requests[3].completion_offset);
    assert(!memcmp(replay_old_requests, tk3d_requests, sizeof(replay_old_requests)));
    assert(!memcmp(&replay_old_ports, &tk3d_csb_tracker.ports, sizeof(replay_old_ports)));
    for (page = 0U; page < 43U; page++) {
        uint32_t *view = dma_pointer(0x40000000U + tk3d_request_page(2U, page));
        for (word = 0U; word < 1024U; word++) {
            expected = page == 2U && word == 7U ? 112U : second_pages[page][word];
            assert(view[word] == expected);
        }
    }
    assert(hwsp[47] == 5U);
    for (word = 0U; word < 24U; word++)
        assert(hwsp[16U + word] == tk3d_csb_tracker.words[word]);
    assert(ring[8] == 0x7A000004U &&
        ring[9] == ((1U << 7) | (1U << 12) | (1U << 14) | (1U << 20) | (1U << 28)));
    assert(ring[10] == tk3d_triangle.sync.scratch_address + 512U &&
        ring[11] == 0U && ring[12] == UINT32_MAX && ring[13] == 0U);
    for (word = 0U; word < 8U; word++)
        assert(ring[14U + word] ==
            (GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD && word == 1U ?
                tk3d_second.request.mappings[3].virtual_address : ring[word]));
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD
    {
        uint32_t vertex = tk3d_triangle.plan.spans[17].destination_dword + 58U;
        uint32_t count = tk3d_triangle.batch.dword_count + 59U;
        uint32_t source = (tk3d_triangle.vertex.offset - tk3d_second.original[26]) / 4U;
        for (word = 0U; word < count; word++)
            assert(tk3d_second.words[22][word] ==
                (word == vertex + 2U ?
                    tk3d_second.request.mappings[4].virtual_address :
                    tk3d_second.words[20][word]));
        for (word = 0U; word < 48U; word++)
            if (word % 8U != 1U)
                assert(tk3d_second.words[23][word] == tk3d_second.words[26][source + word]);
        assert(ppgtt_address(pml4, ring[15]) ==
            0x40000000U + tk3d_request_page(2U, 22U));
        assert(ppgtt_address(pml4, tk3d_second.words[22][vertex + 2U]) ==
            0x40000000U + tk3d_request_page(2U, 23U));
    }
#endif
    assert(counter[0] == 192U);
    counter[0] = UINT32_MAX;
    counter[1] = 0U;
}
static void emulate_replay_suffix(uint32_t *ring, uint64_t pml4) {
    uint32_t *completion = dma_pointer(ppgtt_address(pml4, ring[24]));
    uint32_t *state = dma_pointer(0x40000000U + tk3d_request_page(2U, 2U));
    assert(ring[22] == 0x7A000004U && ring[23] == ring[9]);
    assert(ring[24] == tk3d_triangle.completion.completion_address &&
        ring[25] == 0U && ring[26] == 4U && ring[27] == 0U);
    if (scenario == 1320) return;
    completion[0] = scenario == 1321 || scenario == 384 ? 3U : 4U;
    if (scenario == 1326) completion[0] = 0U;
    completion[1] = scenario == 1325 ? 1U : 0U;
    if (scenario == 1322) state[5] = 32U;
    if (scenario == 1323) state[3] |= 1U;
    if (scenario == 1324) state[7] = 32U;
}
''')
        cases = CASES[:CASES.index("    if (scenario >= 25")] + r'''
    {
        uint32_t page, surface, pages = sizeof(scanout_pixels[0]) / 4096U;
        gpu_surface_phys[0] = 0x90000000ULL;
        gpu_surface_phys[1] = 0x91000000ULL;
        gpu_surface_offsets[0] = 0U;
        gpu_surface_offsets[1] = 0x900000U;
        for (surface = 0U; surface < 2U; surface++)
            for (page = 0U; page < pages; page++)
                regs[(0x800000U + (gpu_surface_offsets[surface] / 4096U + page) * 8U) / 4U] =
                    (uint32_t)(gpu_surface_phys[surface] + page * 4096U) | 1U;
    }
    memset(dma, 0xA5, 0x800000);
    regs[0xC000 / 4] = 1;
    regs[0x209C / 4] = 0x200;
    regs[0x2234 / 4] = 1;
    result = i915_tkernel_3d_execute_rcs_store_once();
    assert(guard && retained == 1 && begins <= TEST_DIRECT_FRAMES &&
        presents <= TEST_DIRECT_FRAMES && submits <= TEST_DIRECT_FRAMES);
    if (scenario == 300) {
        assert(result == 0 && !errors &&
            submits == TEST_DIRECT_FRAMES && presents == submits);
        assert(direct_compares == 2U * TEST_DIRECT_FRAMES - 1U);
        assert(frame_delays == submits && !depth && front_surface == (submits & 1U));
        assert(capture_bytes == 192 && captured_vertices == 6 && capture_guards == 0);
        assert(position_pass == !GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE);
    } else {
        assert(result != 0 && errors > 0 && !position_pass);
        assert(presents <= (scenario >= 1240 ? 1U :
            scenario >= 1200 ? (unsigned)(scenario - 1200) / 8U :
            scenario >= 900 ? 4U + (unsigned)(scenario - 900) / 25U :
            scenario >= 800 ? late_frame() - (late_fault() == 6U ? 0U : 1U) :
            scenario >= 600 ? late_frame() - 1U :
            scenario == 386 ? 4U : scenario >= 500 ? 3U :
            (scenario >= 370 && scenario <= 385) || scenario == 366 ? 3U :
            (scenario == 310 || scenario >= 350 ? 2U : 1U)));
        if (scenario == 301 || scenario == 302 || scenario == 303 ||
            scenario == 304 || scenario == 311 || scenario == 312 ||
            scenario == 313 || scenario == 315 ||
            (scenario >= 330 && scenario <= 339))
            assert(submits == 1);
        else if (scenario >= 350 && scenario <= 366)
            assert(submits == 3U);
        else if (scenario >= 370 && scenario <= 386)
            assert(submits == 4U);
        else if (scenario >= 500 && scenario <= 529)
            assert(submits == 3U);
        else if (scenario >= 600 && scenario <= 883)
            assert(submits == late_frame());
        else if (scenario >= 900 && scenario <= 1199)
            assert(submits == 4U + (unsigned)(scenario - 900) / 25U);
        else if (scenario >= 1240 && scenario <= 1248)
            assert(submits == 2U);
        else if (scenario >= 1200 && scenario <= 1231)
            assert(submits == 1U + (unsigned)(scenario - 1200) / 8U);
        else
            assert(submits == 2);
    }
#if GPU_TEST_3D_RCS_CSB_TRACK
    if (scenario >= 330 && scenario <= 339) assert(presents == 0U);
    if (scenario >= 340 && scenario <= 349) assert(presents == 1U);
    if (scenario == 300) {
        assert(TK3D_REQUESTS == submits && TK3D_REQUEST_SLOTS == submits);
        assert(tk3d_csb_tracker.frame == submits &&
            tk3d_csb_tracker.ports.schedule_out_count == TK3D_CSB_CONTEXTS);
        assert(!tk3d_csb_tracker.ports.active_count && !tk3d_csb_tracker.ports.pending_count);
        assert(tk3d_csb_tracker.head == (2U * submits - 1U) % 12U);
        assert(tk3d_csb_tracker.ports.schedule_out_mask[0] == (1U << TK3D_CSB_CONTEXTS) - 1U);
        assert(tk3d_requests[0].presented && tk3d_requests[1].presented);
    }
#endif
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE
    if (scenario == 300) {
        assert(reuse_passes == 1U && reuse_gate_passes == TEST_DIRECT_FRAMES - 2U &&
            tk3d_requests[TEST_DIRECT_FRAMES - 1U].presented);
        assert(sixteen_passes == GPU_TEST_3D_RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES);
        assert(lrc_passes == GPU_TEST_3D_RCS_LRC_TRACE * TEST_DIRECT_FRAMES);
        assert(lrc_fields == 15U * lrc_passes);
        assert(!scanout_owner);
    } else {
        assert(!reuse_passes && !sixteen_passes);
    }
    if (scenario >= 400 && scenario <= 424) {
        assert(submits == 2U && presents == 2U && !reuse_gate_passes);
        assert(writes == writes_before_reuse);
        assert(!memcmp(before_reuse, scanout_pixels, sizeof(before_reuse)));
        if (scenario == 400)
            assert(!scanout_owner && !depth);
        else
            assert(scanout_owner == &tk3d_direct_scanout_access && depth == 1);
    }
    if (scenario >= 350 && scenario <= 365) {
        assert(presents == 2U && scanout_owner == &tk3d_direct_scanout_access && depth == 1);
        assert(tk3d_direct_scanout_submitted == 1);
    }
    if (scenario >= 500 && scenario <= 529) {
        assert(submits == 3U && presents == 3U && reuse_gate_passes == 1U);
        assert(writes == writes_before_reuse);
        assert(!memcmp(before_reuse, scanout_pixels, sizeof(before_reuse)));
        if (scenario == 500)
            assert(!scanout_owner && !depth);
        else
            assert(scanout_owner == &tk3d_direct_scanout_access && depth == 1);
    }
    if (scenario >= 370 && scenario <= 385) {
        assert(presents == 3U && scanout_owner == &tk3d_direct_scanout_access && depth == 1);
        assert(tk3d_direct_scanout_submitted == 1);
    }
    if (scenario >= 600 && scenario <= 883 && late_fault() != 6U) {
        assert(presents == submits - 1U &&
            scanout_owner == &tk3d_direct_scanout_access && depth == 1);
        assert(tk3d_direct_scanout_submitted == 1);
    }
    if (scenario >= 900 && scenario <= 1199) {
        assert(presents == submits && reuse_gate_passes == submits - 2U);
        assert(writes == writes_before_reuse);
        assert(!memcmp(before_reuse, scanout_pixels, sizeof(before_reuse)));
        if ((scenario - 900) % 25 == 0)
            assert(!scanout_owner && !depth);
        else
            assert(scanout_owner == &tk3d_direct_scanout_access && depth == 1);
    }
    assert(guard(I915_GPU_LIFECYCLE_INIT) != 0);
    assert(guard(I915_GPU_LIFECYCLE_SHUTDOWN) != 0);
#endif
#if GPU_TEST_3D_RCS_LRC_TRACE
    if (scenario >= 1240 && scenario <= 1248) {
        assert(lrc_model_saves == (unsigned)(scenario == 1240 || scenario == 1241 ||
            scenario == 1242 || scenario == 1247));
        assert(lrc_model_delays == (scenario == 1246 ? 1000U :
            scenario == 1248 ? 3U : 0U));
        assert(lrc_model_csb_updates == (unsigned)(scenario == 1245));
        if (!lrc_model_success()) {
            assert(submits == 2U && presents == 1U && lrc_passes == 1U);
            assert(lrc_fields == 15U);
            assert(scanout_owner == &tk3d_direct_scanout_access && depth == 1);
            assert(tk3d_direct_scanout_submitted == 1);
            check_lrc_memory();
        }
    }
    if (scenario >= 1200 && scenario <= 1231) {
        assert(presents == submits - 1U && lrc_passes == presents);
        assert(lrc_fields == 15U * lrc_passes);
        assert(scanout_owner == &tk3d_direct_scanout_access && depth == 1);
        check_lrc_memory();
    }
#endif
    if (scenario == 305 || scenario == 306 || scenario == 307 ||
        scenario == 308 || scenario == 309 || scenario == 314 ||
        scenario == 316 || scenario == 317) {
        assert(scanout_owner == &tk3d_direct_scanout_access && depth == 1);
        assert(tk3d_direct_scanout_submitted == 1);
    }
#if GPU_TEST_3D_RCS_CSB_TRACK
    if ((scenario >= 330 && scenario <= 339) ||
        (scenario >= 340 && scenario <= 349)) {
        assert(scanout_owner == &tk3d_direct_scanout_access && depth == 1);
        assert(tk3d_direct_scanout_submitted == 1);
    }
#endif
    previous_writes = writes;
    assert(i915_tkernel_3d_execute_rcs_store_once() != 0 && writes == previous_writes);
    assert(munmap(dma, 0x800000) == 0);
    assert(munmap(alias, 0x800000) == 0);
    assert(munmap(directory, 12288) == 0);
    return 0;
}
'''
        if lrc:
            cases = cases.replace("if (scenario == 300)", "if (lrc_model_success())")
        if replay:
            cases = cases.replace(
                "presents <= (scenario >= 1240 ? 1U :",
                "presents <= (scenario >= 1340 ? 4U : scenario >= 1300 ? 3U : scenario >= 1240 ? 1U :")
            cases = cases.replace(
                "        if (scenario == 301 ||",
                "        if (scenario >= 1300 && scenario <= 1319)\n"
                "            assert(submits == 3U);\n"
                "        else if (scenario >= 1320 && scenario <= 1326)\n"
                "            assert(submits == 4U);\n"
                "        else if (scenario >= 1340 && scenario <= 1342)\n"
                "            assert(submits == 4U);\n"
                "        else if (scenario == 301 ||")
            cases = cases.replace(
                "    previous_writes = writes;\n",
                r'''
    if (scenario >= 1300 && scenario <= 1319) {
        assert(submits == 3U && presents == 3U);
        assert(writes == writes_before_reuse && !reuse_passes);
        assert(!memcmp(before_reuse[front_surface], scanout_pixels[front_surface],
            sizeof(before_reuse[front_surface])));
        if (scenario < 1318)
            assert(!memcmp(before_reuse, scanout_pixels, sizeof(before_reuse)));
        else {
            uint32_t pixel;
            for (pixel = 0U; pixel < I915_GPU_WIDTH * I915_GPU_HEIGHT; pixel++)
                assert(scanout_pixels[front_surface ^ 1U][pixel] == 0xFF000000U);
        }
        assert(dma_pointer(0x40000000U + tk3d_request_page(2U, 2U))[7] ==
            (scenario >= 1318 ? 112U : scenario == 1301 ? 0U : 32U));
    }
    if (scenario >= 1330 && scenario <= 1333) {
        assert(submits == 2U && presents == 1U && !tk3d_context_saved_valid);
        assert(!tk3d_replay_attempted && !tk3d_replay_rearmed);
        assert(dma_pointer(0x40000000U + tk3d_request_page(2U, 2U))[7] == 32U);
    }
    if (scenario == 300) {
        assert(TK3D_PRIVATE_FRAMES == 2U && TK3D_CSB_CONTEXTS == 3U);
        assert(tk3d_replay_attempted == 4U && tk3d_replay_rearmed == 4U);
        assert(!memcmp(replay_old_requests, tk3d_requests, sizeof(replay_old_requests)));
        assert(!memcmp(&replay_old_ports, &tk3d_csb_tracker.ports, sizeof(replay_old_ports)));
        assert(tk3d_replay_ports[0].schedule_out_count == 1U &&
            tk3d_replay_ports[0].schedule_out_mask[0] == 2U);
        assert(dma_pointer(0x40000000U + tk3d_request_page(2U, 21U))[0] == 4U);
    }
    previous_writes = writes;
''', 1)
        # Inject a clone mutation only after its initial upload and frame 1 latch.
        if payload:
            cases = cases.replace(
                "scenario >= 1340 ? 4U :",
                "(scenario == 1410 || scenario == 1411) ? 1U : "
                "scenario >= 1400 ? 3U : scenario >= 1340 ? 4U :")
            cases = cases.replace(
                "        if (scenario >= 1300 && scenario <= 1319)\n",
                "        if (scenario >= 1420 && scenario <= 1423)\n"
                "            assert(submits == 4U);\n"
                "        else if (scenario == 1410 || scenario == 1411)\n"
                "            assert(submits == 2U);\n"
                "        else if (scenario >= 1400 && scenario <= 1404)\n"
                "            assert(submits == 3U);\n"
                "        else if (scenario >= 1300 && scenario <= 1319)\n")
            cases = cases.replace("    previous_writes = writes;\n", r'''
    if (scenario >= 1400 && scenario <= 1404) {
        assert(submits == 3U && presents == 3U && !reuse_passes);
        assert(writes == writes_before_reuse);
        assert(!memcmp(before_reuse, scanout_pixels, sizeof(before_reuse)));
        assert(dma_pointer(0x40000000U + tk3d_request_page(2U, 2U))[7] == 32U);
    }
    if (scenario == 1410 || scenario == 1411)
        assert(submits == 2U && presents == 1U && !tk3d_context_saved_valid);
    if (scenario >= 1420 && scenario <= 1423) {
        assert(submits == 4U && presents == 3U && !reuse_passes);
        assert(dma_pointer(0x40000000U + tk3d_request_page(2U, 21U))[0] == 4U);
        assert(scanout_owner == &tk3d_direct_scanout_access && depth == 1);
    }
    previous_writes = writes;
''', 1)
        delay = extract_function(harness, "static int tk_dly_tsk(")
        harness = harness.replace(delay, delay.replace(
            "        frame_delays++;",
            "        frame_delays++;\n"
            "        if (scenario == 313 && submits == 1)\n"
            "            mutate_unused_position_frame();"))
        if reuse:
            delay = extract_function(harness, "static int tk_dly_tsk(")
            harness = harness.replace(delay, delay.replace(
                "        frame_delays++;",
                "        frame_delays++;\n"
                "        if (scenario == 366 && submits == 3) return -1;\n"
                "        if (scenario == 386 && submits == 4) return -1;\n"
                "        if (submits == late_frame() && late_fault() == 6U) return -1;"))
            harness = harness.replace(
                "static int tk_dly_tsk(",
                "static unsigned late_frame(void);\n"
                "static unsigned late_fault(void);\n"
                "static int tk_dly_tsk(", 1)
        if replay:
            delay = extract_function(harness, "static int tk_dly_tsk(")
            harness = harness.replace(
                delay, "static void inject_replay_final_fault(void);\n" +
                delay.replace("        frame_delays++;",
                              "        frame_delays++;\n"
                              "        if (submits == 4U) inject_replay_final_fault();"))
        log = extract_function(harness, "static void gpu_log(")
        harness = harness.replace(log, log.replace(
            "static void gpu_log(const char *s) {",
            "static void gpu_log(const char *s) {\n    fputs(s, stderr);").replace(
            "    if (strstr(s, \"RUN_RUNNING_V1:\"))",
            "    if (strstr(s, \"PASS: two GPU position frames\")) position_pass++;\n"
            "    if (strstr(s, \"RUN_RUNNING_V1:\"))"))
        hex_log = extract_function(harness, "static void gpu_engine_log_hex(")
        harness = harness.replace(hex_log, hex_log.replace(
            "static void gpu_engine_log_hex(const char *s, uint32_t value) {",
            "static unsigned direct_compares;\n"
            "static void gpu_engine_log_hex(const char *s, uint32_t value) {\n"
            "    if (!strcmp(s, \"direct-scanout compared pixels\")) {\n"
            "        assert(value == I915_GPU_WIDTH * I915_GPU_HEIGHT);\n"
            "        direct_compares++;\n"
            "    }\n"
            "    if (strstr(s, \"two-submit\")) fprintf(stderr, \"%s=%x\\n\", s, value);"))
        if lrc:
            hex_log = extract_function(harness, "static void gpu_engine_log_hex(")
            harness = harness.replace(
                hex_log, "static void check_lrc_trace_hex(const char *s, uint32_t value);\n" +
                hex_log.replace("    if (!strcmp(s, \"direct-scanout compared pixels\"))",
                                "    check_lrc_trace_hex(s, value);\n"
                                "    if (!strcmp(s, \"direct-scanout compared pixels\"))"))
        harness = harness.replace("static int tk_dly_tsk(",
                                  "static void mutate_unused_position_frame(void);\n"
                                  "static int tk_dly_tsk(", 1)
        harness = harness.replace("static void advance_request_events(void);\n", "")
        checks = checks.replace("static void advance_request_events(void) { assert(0); }\n", "")
        if reuse:
            if replay:
                mocks += "\nstatic void inject_replay_after_tail(void);\n"
            mocks += r'''
static void count_reuse_log(const char *s) {
#if GPU_TEST_3D_RCS_LRC_TRACE
    if (strstr(s, "DIRECT_LRC_TRACE_V1:")) {
        check_lrc_memory();
        assert(lrc_reads[submits - 1U] == 6U);
        lrc_passes++;
    }
#endif
    if (strstr(s, "DIRECT_SCANOUT_REUSE_GATE_V1:")) reuse_gate_passes++;
    if (strstr(s, "DIRECT_SCANOUT_REUSE_THREE_FRAMES_V1:")) reuse_passes++;
    if (strstr(s, "DIRECT_SCANOUT_REUSE_GATE_V2:")) reuse_gate_passes++;
    if (strstr(s, "DIRECT_SCANOUT_REUSE_FOUR_FRAMES_V1:")) reuse_passes++;
    if (strstr(s, "DIRECT_CONTEXT_REPLAY_FOUR_REQUESTS_V1:")) reuse_passes++;
    if (strstr(s, "DIRECT_CONTEXT_PAYLOAD_FOUR_REQUESTS_V1:")) reuse_passes++;
    if (strstr(s, "DIRECT_SCANOUT_REUSE_GATE_V3:")) reuse_gate_passes++;
    if (strstr(s, "DIRECT_SCANOUT_REUSE_EIGHT_FRAMES_V1:")) reuse_passes++;
    if (strstr(s, "DIRECT_SCANOUT_REUSE_SIXTEEN_FRAMES_V1:")) {
        reuse_passes++;
        sixteen_passes++;
    }
}
'''
            if replay:
                mocks = mocks.replace(
                    "static void count_reuse_log(const char *s) {",
                    "static void count_reuse_log(const char *s) {\n"
                    "    if (strstr(s, \"CONTEXT_REPLAY_TAIL_ONLY_V1:\"))\n"
                    "        inject_replay_after_tail();")
            log = extract_function(harness, "static void gpu_log(")
            harness = harness.replace(
                log, "static void count_reuse_log(const char *s);\n" +
                log.replace("    fputs(s, stderr);",
                            "    fputs(s, stderr);\n    count_reuse_log(s);"))
        if six:
            store = extract_function(harness, "static void emulate_store(void)")
            harness = harness.replace(store, r'''
static void six_record_gpu_image(void);
static void emulate_store(void) {
    static const unsigned contexts[12] = {1, 2, 3, 2, 3, 2, 3, 2, 3, 2, 3, 2};
    static const unsigned tails[12] = {32, 32, 32, 112, 112, 192, 192, 272, 272, 352, 352, 432};
    uint32_t *state, *ring, *batch;
    uint64_t pml4;
    assert(submits >= 1U && submits <= TEST_DIRECT_FRAMES);
    assert(regs[0x2514 / 4] == contexts[submits - 1U] << 5);
    state = dma_pointer(ggtt_address(regs[0x2510 / 4] & ~4095U) + 4096U);
    assert(state[7] == tails[submits - 1U]);
    ring = dma_pointer(ggtt_address(state[9]));
    pml4 = ((uint64_t)state[49] << 32) | state[51];
    if (submits >= 4U) emulate_replay_prefix(state, ring, pml4);
    batch = dma_pointer(ppgtt_address(pml4,
        ring[submits >= 4U ? 15U + ((submits - 4U) / 2U) * 20U : 1U]));
    emulate_triangle(batch, pml4);
    if (submits >= 4U) emulate_replay_suffix(ring, pml4);
    six_record_gpu_image();
}
''')
            replacements = {
                "static void check_bound_submit(void)": r'''
static void check_bound_submit(void) {
    unsigned slot = submits;
    assert(slot < TEST_DIRECT_FRAMES && tk3d_requests[slot].token == slot + 1U);
    assert(tk3d_requests[slot].generation == 7U);
    assert(tk3d_requests[slot].descriptor ==
        (((uint64_t)regs[0x2514 / 4] << 32) | (regs[0x2510 / 4] & ~4U)));
    assert(tk3d_csb_tracker.frame == slot && tk3d_request_ports(slot + 1U)->pending_count == 1U);
    assert(tk3d_csb_tracker.head == (2U * slot + 11U) % 12U);
    assert(tk3d_csb_tracker.ports.schedule_out_mask[0] == (1U << (slot < 3U ? slot : 3U)) - 1U);
}
''',
                "static void mutate_scanout_reuse_gate(void)": r'''
static void mutate_scanout_reuse_gate(void) {
    unsigned target = six_target(), fault = six_fault();
    unsigned context = 2U + (begins & 1U);
    uint32_t *hwsp = dma_pointer(0x40000000U + tk3d_request_page(1U, 0U));
    if (begins == 4U) inject_replay_gate_fault();
    if (begins >= 4U) {
        memcpy(six_old_records, tk3d_requests, (begins - 1U) * sizeof(tk3d_requests[0]));
        six_old_ports = tk3d_csb_tracker.ports;
        memcpy(six_prior_ports, tk3d_replay_ports, sizeof(six_prior_ports));
    }
    if (begins != target) return;
    if (fault == 0U) dma_pointer(0x40000000U + tk3d_request_page(context, 21U))[0] = 0U;
    if (fault == 1U) tk3d_requests[1].presented = 0U;
    if (fault == 2U) tk3d_replay_ports[0].schedule_out_mask[0] = 0U;
    if (fault == 3U) dma_pointer(0x40000000U + tk3d_request_page(context, 2U))[5] ^= 32U;
    if (fault == 4U) {
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS
        if (begins >= 7U) {
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS
            if (begins >= 10U) tk3d_csb_replay_pairs[begins - 10U][0] ^= 0x10000U;
            else
#endif
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS
            if (begins == 9U) tk3d_csb_third_pair[0] ^= 0x10000U;
            else
#endif
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS
            if (begins == 8U) tk3d_csb_second_pair[0] ^= 0x10000U;
            else
#endif
                tk3d_csb_first_pair[0] ^= 0x10000U;
            return;
        }
#endif
        unsigned word = 4U * (begins - 1U);
        hwsp[16U + word] = tk3d_csb_tracker.words[word] = (context << 15) | 1U;
    }
    if (fault == 5U) dma_pointer(0x40000000U + tk3d_request_page(context,
        begins == 10U ? 23U : begins == 11U ? 25U : begins == 12U ? 26U :
        begins == 8U ? 25U : begins == 7U ? 22U : 24U))[
            begins == 10U || begins == 12U ? 256U : 0U] ^= 1U;
    if (fault == 6U) dma_pointer(0x40000000U + tk3d_request_page(context, 27U))[0] ^= 1U;
}
''',
                "static void emulate_replay_prefix(uint32_t *state, uint32_t *ring, uint64_t pml4)": r'''
static void emulate_replay_prefix(uint32_t *state, uint32_t *ring, uint64_t pml4) {
    unsigned index = submits - 4U, context = 2U + (submits & 1U);
    unsigned page, word, prior, segment = 8U + ((submits - 4U) / 2U) * 20U;
    uint32_t *counter = dma_pointer(ppgtt_address(pml4, ring[segment + 2U]));
    assert(state[3] == 0xFFFF0008U &&
        state[5] == 32U + ((submits - 4U) / 2U) * 80U);
    assert(!memcmp(six_old_records, tk3d_requests, (submits - 1U) * sizeof(tk3d_requests[0])));
    assert(!memcmp(&six_old_ports, &tk3d_csb_tracker.ports, sizeof(six_old_ports)));
    for (prior = 0U; prior < index; prior++)
        assert(!memcmp(&six_prior_ports[prior], &tk3d_replay_ports[prior],
            sizeof(six_prior_ports[prior])));
    for (page = 0U; page < 43U; page++) {
        uint32_t *view = dma_pointer(0x40000000U + tk3d_request_page(context, page));
        for (word = 0U; word < 1024U; word++)
            assert(view[word] == (page == 2U && word == 7U ?
                112U + ((submits - 4U) / 2U) * 80U : six_images[index][page][word]));
        for (prior = 1U; prior <= 3U; prior++)
            if (prior != context && !(prior == 1U && page == 0U))
                assert(!memcmp(six_live[prior - 1U][page],
                    dma_pointer(0x40000000U + tk3d_request_page(prior, page)), 4096U));
    }
    assert(ring[segment] == 0x7A000004U);
    assert(ring[segment + 1U] ==
        ((1U << 7) | (1U << 12) | (1U << 14) | (1U << 20) | (1U << 28)));
    assert(ring[segment + 2U] == tk3d_triangle.sync.scratch_address + 512U);
    assert(ring[segment + 3U] == 0U && ring[segment + 4U] == UINT32_MAX &&
        ring[segment + 5U] == 0U && ring[segment + 6U] == 0x18800101U);
    assert(counter[0] == 192U);
    counter[0] = UINT32_MAX; counter[1] = 0U;
}
''',
                "static void emulate_replay_suffix(uint32_t *ring, uint64_t pml4)": r'''
static void emulate_replay_suffix(uint32_t *ring, uint64_t pml4) {
    unsigned segment = 8U + ((submits - 4U) / 2U) * 20U;
    unsigned fault = submits == six_target() ? six_fault() : UINT32_MAX;
    uint32_t *completion = dma_pointer(ppgtt_address(pml4, ring[segment + 16U]));
    assert(ring[segment + 14U] == 0x7A000004U && ring[segment + 15U] == ring[segment + 1U]);
    assert(ring[segment + 16U] == tk3d_triangle.completion.completion_address);
    assert(ring[segment + 17U] == 0U && ring[segment + 18U] == submits &&
        ring[segment + 19U] == 0U);
    if (fault == 8U) return;
    completion[0] = fault == 9U ? 0U : fault == 10U ? 2U : submits;
    completion[1] = fault == 11U ? 1U : 0U;
    if (submits == 7U && scenario == 1740) completion[0] = 3U;
    if (submits == 7U && scenario == 1741) completion[0] = 8U;
    if (submits == 8U && scenario == 1830) completion[0] = 4U;
    if (submits == 8U && scenario == 1831) completion[0] = 9U;
    if (submits == 9U && scenario == 2030) completion[0] = 5U;
    if (submits == 9U && scenario == 2031) completion[0] = 10U;
    if (submits >= 10U && scenario == 3030 + 100 * (int)(submits - 10U))
        completion[0] = submits - 4U;
    if (submits >= 10U && scenario == 3031 + 100 * (int)(submits - 10U))
        completion[0] = submits + 1U;
}
''',
                "static void emulate_triangle(uint32_t *batch, uint64_t pml4)": r'''
static void emulate_triangle(uint32_t *batch, uint64_t pml4) {
    static const unsigned contexts[12] = {1, 2, 3, 2, 3, 2, 3, 2, 3, 2, 3, 2};
    static const unsigned batch_pages[12] = {20, 20, 20, 22, 20, 24, 22, 25, 24, 23, 25, 26};
    static const unsigned intermediate[12] = {1, 2, 3, 2, 3, 4, 5, 6, 7, 8, 9, 10};
    static const unsigned positions[12] = {0, 1, 2, 3, 2, 3, 2, 3, 2, 3, 2, 3};
    static const uint32_t xs[6] = {0xBF400000U, 0xBE000000U, 0xBF400000U,
        0x3E000000U, 0x3F400000U, 0x3E000000U};
    static const uint32_t ys[4][2] = {{0xBF000000U, 0x3E000000U},
        {0xBE800000U, 0x3EC00000U}, {0U, 0x3F200000U}, {0x3E800000U, 0x3F600000U}};
    unsigned context = contexts[submits - 1U], position = positions[submits - 1U];
    unsigned count = tk3d_triangle.batch.dword_count + 59U;
    unsigned vb = tk3d_triangle.plan.spans[17].destination_dword + 58U;
    unsigned source = (tk3d_triangle.vertex.offset - tk3d_scanout_frames[0].original[26]) / 4U;
    unsigned i, x, y, t, page, draws = 0U, fault = six_fault();
    uint32_t *vertices = dma_pointer(ppgtt_address(pml4, batch[vb + 2U]));
    uint32_t *scratch = dma_pointer(ppgtt_address(pml4, tk3d_triangle.sync.scratch_address));
    uint32_t *completion = dma_pointer(ppgtt_address(pml4, tk3d_triangle.completion.completion_address));
    uint32_t *state = dma_pointer(ppgtt_address(pml4, tk3d_triangle.request.virtual_base +
        tk3d_triangle.layout.surface_offset + tk3d_triangle.layout.surface_state_offset));
    uint32_t *lrc = dma_pointer(0x40000000U + tk3d_request_page(context, 2U));
    unsigned x0 = (I915_GPU_WIDTH - 512U) / 2U;
    unsigned y0 = (I915_GPU_HEIGHT - 512U) / 2U + 128U + 64U * position;
    uint32_t *pixels = scanout_pixels[front_surface ^ 1U];
    assert(batch == dma_pointer(0x40000000U + tk3d_request_page(context, batch_pages[submits - 1U])) +
        (submits == 10U || submits == 12U ? 256U : 0U));
    assert(batch[count - 1U] == 0x05000000U && batch[count - 3U] == intermediate[submits - 1U]);
    if (submits == 6U) {
        uint32_t *fourth = dma_pointer(0x40000000U + tk3d_request_page(2U, 22U));
        for (i = 0U; i < 1024U; i++)
            assert(batch[i] == (i == count - 3U ? 4U : fourth[i]));
    }
    if (submits == 7U) {
        uint32_t *original = dma_pointer(0x40000000U + tk3d_request_page(3U, 20U));
        for (i = 0U; i < 1024U; i++)
            assert(batch[i] == (i == count - 3U ? 5U : original[i]));
    }
    if (submits == 8U) {
        uint32_t *sixth = dma_pointer(0x40000000U + tk3d_request_page(2U, 24U));
        for (i = 0U; i < 1024U; i++)
            assert(batch[i] == (i == count - 3U ? 6U : sixth[i]));
    }
    if (submits == 9U) {
        uint32_t *seventh = dma_pointer(0x40000000U + tk3d_request_page(3U, 22U));
        for (i = 0U; i < 1024U; i++)
            assert(batch[i] == (i == count - 3U ? 7U : seventh[i]));
    }
    if (submits >= 10U) {
        unsigned previous_page = submits == 10U ? 25U : submits == 11U ? 24U : 23U;
        uint32_t *previous = dma_pointer(0x40000000U + tk3d_request_page(context, previous_page)) +
            (submits == 12U ? 256U : 0U);
        assert(count <= 768U && source + 48U <= 256U);
        for (i = 0U; i < count; i++)
            assert(batch[i] == (i == count - 3U ? submits - 2U : previous[i]));
    }
    assert(batch[vb] == 0x78080003U && batch[vb + 3U] == 0U && batch[vb + 4U] == 192U);
    assert(batch[count - 20U] == 0x7B000005U && batch[count - 18U] == 6U);
    for (i = 0U; i < count; i++) draws += batch[i] == 0x7B000005U;
    assert(draws == 1U);
    assert(vertices == dma_pointer(0x40000000U + tk3d_request_page(context,
        submits >= 4U && !(submits & 1U) ? 23U : 26U)) +
        (submits >= 4U && !(submits & 1U) ? 0U : source));
    for (i = 0U; i < 6U; i++) {
        assert(vertices[i * 8U] == xs[i] &&
            vertices[i * 8U + 1U] == ys[position][i % 3U == 2U] &&
            vertices[i * 8U + 2U] == 0U && vertices[i * 8U + 3U] == 0x3F800000U);
        assert(vertices[i * 8U + 4U] == (i < 3U ? 0x3F800000U : 0U) &&
            vertices[i * 8U + 5U] == (i < 3U ? 0U : 0x3F800000U) &&
            vertices[i * 8U + 6U] == 0U && vertices[i * 8U + 7U] == 0x3F800000U);
    }
    assert(state[8] == 0x02800000U);
    for (page = 0U; page < sizeof(scanout_pixels[0]) / 4096U; page++)
        assert(ppgtt_address(pml4, state[8] + page * 4096U) ==
            gpu_surface_phys[front_surface ^ 1U] + page * 4096U);
    memcpy(&scratch[64], vertices, 192U); scratch[128] = 192U;
    for (t = 0U; t < 2U; t++)
        for (y = 0U; y < 159U; y++)
            for (x = 0U; x < 159U - y; x++)
                pixels[(y0 + y) * I915_GPU_WIDTH + x0 + 64U + t * 224U + x] =
                    t == 0U ? 0x00F00000U : 0x0000C000U;
    *completion = intermediate[submits - 1U];
    lrc[3] = 0xFFFF0008U; lrc[5] = lrc[7];
    if (submits == six_target()) {
        if (fault == 12U) scratch[65] ^= 1U;
        if (fault == 13U) pixels[0] = 1U;
        if (fault == 15U) lrc[5] = 0U;
    }
}
''',
            }
            for signature, body in replacements.items():
                checks = checks.replace(extract_function(checks, signature), body)
            checks = r'''
static uint32_t six_images[3 + GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS +
    GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS +
    GPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS +
    3U * GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS][43][1024];
static uint32_t six_live[3][43][1024];
static unsigned char six_old_records[sizeof(tk3d_requests)];
static struct i915_tkernel_3d_rcs_csb_ports six_old_ports, six_prior_ports[TK3D_REPLAY_SLOTS];
static int bounded_replay_success(void) {
    return scenario == 300 || (GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS &&
        ((scenario >= 4000 && scenario < 4008) ||
         (scenario >= 3000 && scenario < 3300 &&
          (scenario % 100 == 60 || (scenario % 100 >= 40 && scenario % 100 < 56))))) ||
        (GPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS &&
        (scenario == 2060 || (scenario >= 2040 && scenario < 2056))) ||
        (GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS &&
        (scenario == 1860 || (scenario >= 1840 && scenario < 1856))) ||
        (GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS &&
        (scenario == 1770 || (scenario >= 1750 && scenario < 1766 &&
            (((unsigned)scenario - 1750U) & 9U) == 9U)));
}
static unsigned six_target(void) {
    if (GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS &&
        scenario >= 3000 && scenario < 3300 && scenario % 100 >= 10 && scenario % 100 < 26)
        return 10U + (scenario - 3000U) / 100U;
    if (GPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS && scenario >= 2010 && scenario < 2026)
        return 9U;
    if (GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS && scenario >= 1810 && scenario < 1826)
        return 8U;
    if (GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS && scenario >= 1700 && scenario < 1716)
        return 7U;
    return scenario >= 1500 && scenario < 1532 ? 5U + (scenario - 1500U) / 16U : 0U;
}
static unsigned six_fault(void) {
    if (six_target() >= 10U) return scenario % 100 - 10U;
    if (six_target() == 9U) return scenario - 2010U;
    if (six_target() == 8U) return scenario - 1810U;
    if (six_target() == 7U) return scenario - 1700U;
    return six_target() ? (scenario - 1500U) % 16U : UINT32_MAX;
}
static void six_after_tail(void) {
    if (begins == six_target() && six_fault() == 7U)
        dma_pointer(0x40000000U + tk3d_request_page(2U + (begins & 1U),
            begins == 10U ? 23U : begins == 11U ? 25U : begins == 12U ? 26U :
            begins == 8U ? 25U : begins == 7U ? 22U : 24U))[
                begins == 10U || begins == 12U ? 256U : 0U] ^= 1U;
}
static void six_record_gpu_image(void) {
    unsigned context = submits == 1U ? 1U : 2U + (submits & 1U);
    unsigned page;
    for (page = 0U; page < 43U; page++) {
        uint32_t *view = dma_pointer(0x40000000U + tk3d_request_page(context, page));
        memcpy(six_live[context - 1U][page], view, 4096U);
        if (submits >= 2U && submits <= 4U + GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS +
                GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS +
                GPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS +
                3U * GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS)
            memcpy(six_images[submits - 2U][page], view, 4096U);
    }
    if (scenario >= 1600 && scenario < 1606 + 3 * GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS &&
        submits == 3U + (scenario - 1600U) / 3U) {
        unsigned fault = (scenario - 1600U) % 3U;
        uint32_t *lrc = dma_pointer(0x40000000U + tk3d_request_page(context, 2U));
        if (fault == 0U) lrc[5] = 0U;
        if (fault == 1U) lrc[49] ^= 1U;
        if (fault == 2U) dma_pointer(0x40000000U + tk3d_request_page(context, 24U))[0] ^= 1U;
    }
    if (GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS &&
        submits == 6U && scenario >= 1800 && scenario < 1803) {
        uint32_t *lrc = dma_pointer(0x40000000U + tk3d_request_page(2U, 2U));
        if (scenario == 1800) lrc[5] = 0U;
        if (scenario == 1801) lrc[49] ^= 1U;
        if (scenario == 1802) dma_pointer(0x40000000U + tk3d_request_page(2U, 25U))[0] ^= 1U;
    }
    if (GPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS &&
        submits == 7U && scenario >= 2000 && scenario < 2003) {
        uint32_t *lrc = dma_pointer(0x40000000U + tk3d_request_page(3U, 2U));
        if (scenario == 2000) lrc[5] = 0U;
        if (scenario == 2001) lrc[49] ^= 1U;
        if (scenario == 2002) dma_pointer(0x40000000U + tk3d_request_page(3U, 24U))[0] ^= 1U;
    }
}
''' + checks
            checks = checks.replace(
                extract_function(checks, "static int lrc_model_success(void)"),
                "static int lrc_model_success(void) { return bounded_replay_success(); }")
            checks = checks.replace(
                "    if (!inject) return;",
                "    if (submits == six_target() && six_fault() == 14U)\n"
                "        hwsp[16U + enter * 2U] ^= 0x8000U;\n"
                "    if (!inject) return;")
            checks = checks.replace(
                "static void inject_replay_final_fault(void) {",
                "static void inject_replay_final_fault(void) {\n"
                "    if (submits == 6U && scenario == 1610) tk3d_requests[3].descriptor ^= 4096U;\n"
                "    if (submits == 6U && scenario == 1611)\n"
                "        dma_pointer(0x40000000U + tk3d_request_page(2U, 21U))[0] = 4U;")
            delay = extract_function(harness, "static int tk_dly_tsk(")
            harness = harness.replace(delay, delay.replace(
                "if (submits == 4U) inject_replay_final_fault();",
                "if (submits >= 4U) inject_replay_final_fault();"))
            mocks = mocks.replace(
                "static void count_reuse_log(const char *s) {",
                "static void six_after_tail(void);\n"
                "static void count_reuse_log(const char *s) {\n"
                "    if (strstr(s, \"CONTEXT_REPLAY_TAIL_ONLY_V1:\")) six_after_tail();\n"
                "    if (strstr(s, \"DIRECT_CONTEXT_SIX_GATE_V1:\")) reuse_gate_passes++;\n"
                "    if (strstr(s, \"DIRECT_CONTEXT_SIX_REQUESTS_V1:\")) reuse_passes++;")
            checks = checks.replace(
                "GPU_TEST_3D_RCS_CONTEXT_REPLAY && submits == 4U ? 112U :",
                "submits >= 4U ? 112U + ((submits - 4U) / 2U) * 80U :")
            checks = checks.replace(
                'else if (!strcmp(s, "LRC trace ring head raw"))',
                'else if (!strcmp(s, "LRC trace ring head raw") && scenario == 1600 && submits == 3U)\n'
                '        assert(value == 0U);\n'
                '    else if (!strcmp(s, "LRC trace ring head raw"))')
            cases = cases[:cases.index("    assert(guard &&")] + r'''
    assert(guard && retained == 1U && submits <= TEST_DIRECT_FRAMES && presents <= submits);
    assert(!position_pass && lrc_model_success() == bounded_replay_success());
    if (bounded_replay_success()) {
        unsigned i, page;
        uint32_t *hwsp = dma_pointer(0x40000000U + tk3d_request_page(1U, 0U));
        assert(result == 0 && !errors && submits == TEST_DIRECT_FRAMES && presents == submits);
        assert(TK3D_CSB_CONTEXTS == 3U && TK3D_PRIVATE_FRAMES == 2U &&
            TK3D_REQUEST_SLOTS == TEST_DIRECT_FRAMES);
        assert(TK3D_REQUESTS == TEST_DIRECT_FRAMES && TK3D_REPLAY_SLOTS == TEST_DIRECT_FRAMES - 3U);
        assert(reuse_passes == 1U && reuse_gate_passes == submits - 2U && frame_delays == submits);
        assert(direct_compares == 2U * submits - 1U +
            GPU_TEST_3D_RCS_CONTEXT_STATUS_TEXT * (submits + 1U) &&
            lrc_passes == submits && lrc_fields == 15U * submits);
        assert(tk3d_csb_tracker.head == (2U * submits - 1U) % 12U &&
            hwsp[47] == tk3d_csb_tracker.head && tk3d_csb_tracker.frame == submits);
        assert(tk3d_csb_tracker.ports.schedule_out_mask[0] == 7U &&
            tk3d_csb_tracker.ports.schedule_out_count == 3U);
        assert(tk3d_context_saved_valid == (1U << TK3D_REPLAY_SLOTS) - 1U &&
            tk3d_replay_attempted == submits && tk3d_replay_rearmed == submits);
        for (i = 0U; i < TEST_DIRECT_FRAMES; i++) {
            unsigned context = i == 0U ? 1U : 2U + ((i + 1U) & 1U);
            unsigned pair_context = GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS && i == 0U ? 3U : context;
            unsigned word = (i % 6U) * 4U;
            assert(tk3d_requests[i].token == i + 1U && tk3d_requests[i].generation == 7U &&
                tk3d_requests[i].presented && tk3d_requests[i].verified && tk3d_requests[i].event_pair_seen);
            assert(hwsp[16U + word] == (pair_context << 15 | 1U) &&
                hwsp[17U + word] == 0x03FF8000U &&
                hwsp[18U + word] == 0x03FF8000U && hwsp[19U + word] == pair_context << 15);
            if (i >= 3U) {
                assert(tk3d_replay_ports[i - 3U].schedule_out_count == 1U &&
                    tk3d_replay_ports[i - 3U].schedule_out_mask[0] == (1U << (context - 1U)));
                assert(tk3d_requests[i].descriptor == tk3d_requests[context - 1U].descriptor);
            }
        }
        for (i = 0U; i < TK3D_REPLAY_SLOTS; i++)
            for (page = 0U; page < 43U; page++)
                assert(!memcmp(tk3d_context_saved[i][page], six_images[i][page], 4096U));
        assert(dma_pointer(0x40000000U + tk3d_request_page(2U, 21U))[0] ==
            (GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS ? 12U :
                GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS ? 8U : 6U));
        assert(dma_pointer(0x40000000U + tk3d_request_page(3U, 21U))[0] ==
            (GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS ? 11U :
                GPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS ? 9U :
                GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS ? 7U : 5U));
        assert(!depth && !scanout_owner && front_surface == (submits & 1U));
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS
        assert(tk3d_csb_first_pair_valid && tk3d_csb_first_pair[0] == 0x8001U &&
            tk3d_csb_first_pair[1] == 0x03FF8000U &&
            tk3d_csb_first_pair[2] == 0x03FF8000U && tk3d_csb_first_pair[3] == 0x8000U);
        assert(lrc_model_delays == (scenario == 1770 || scenario == 1860 || scenario == 2060 ||
            (scenario >= 3000 && scenario < 3300 && scenario % 100 == 60) ? 3U : 0U));
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS
        assert(tk3d_csb_second_pair_valid &&
            !memcmp(&hwsp[20], tk3d_csb_second_pair, sizeof(tk3d_csb_second_pair)));
        assert(tk3d_csb_second_pair[0] == 0x10001U &&
            tk3d_csb_second_pair[1] == 0x03FF8000U &&
            tk3d_csb_second_pair[2] == 0x03FF8000U &&
            tk3d_csb_second_pair[3] == 0x10000U);
#endif
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS
        assert(tk3d_csb_third_pair_valid &&
            !memcmp(&hwsp[24], tk3d_csb_third_pair, sizeof(tk3d_csb_third_pair)));
        assert(tk3d_csb_third_pair[0] == 0x18001U &&
            tk3d_csb_third_pair[1] == 0x03FF8000U &&
            tk3d_csb_third_pair[2] == 0x03FF8000U &&
            tk3d_csb_third_pair[3] == 0x18000U);
#endif
#endif
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS
        assert(tk3d_csb_replay_pairs_valid == 7U);
        for (i = 0U; i < 3U; i++) {
            unsigned id = 2U + (i & 1U);
            assert(tk3d_csb_replay_pairs[i][0] == ((id << 15) | 1U) &&
                tk3d_csb_replay_pairs[i][1] == 0x03FF8000U &&
                tk3d_csb_replay_pairs[i][2] == 0x03FF8000U &&
                tk3d_csb_replay_pairs[i][3] == (id << 15));
            assert(!memcmp(tk3d_csb_replay_pairs[i], &hwsp[28U + 4U * i], 16U));
        }
#endif
    } else {
        assert(result != 0 && errors > 0 && !reuse_passes);
        if (six_target()) {
            unsigned target = six_target(), fault = six_fault();
            assert(submits == target - (fault < 8U) && presents == target - 1U);
            assert(!memcmp(before_reuse[front_surface], scanout_pixels[front_surface],
                sizeof(before_reuse[front_surface])));
            if (fault < 7U) {
                assert(writes == writes_before_reuse);
                assert(!memcmp(before_reuse, scanout_pixels, sizeof(before_reuse)));
                assert(dma_pointer(0x40000000U +
                    tk3d_request_page(2U + (target & 1U), 2U))[7] ==
                        32U + ((target - 4U) / 2U) * 80U);
            } else if (fault == 7U) {
                unsigned pixel;
                for (pixel = 0U; pixel < I915_GPU_WIDTH * I915_GPU_HEIGHT; pixel++)
                    assert(scanout_pixels[front_surface ^ 1U][pixel] == 0xFF000000U);
                assert(dma_pointer(0x40000000U +
                    tk3d_request_page(2U + (target & 1U), 2U))[7] ==
                        112U + ((target - 4U) / 2U) * 80U);
            }
        } else if (scenario >= 1600 && scenario < 1609) {
            unsigned target = 3U + (scenario - 1600U) / 3U;
            assert(submits == target && presents == target - 1U);
            assert(tk3d_context_saved_valid == (1U << (target - 2U)) - 1U);
        } else if (scenario >= 1700) {
            assert(submits == 7U && presents == 6U);
        } else {
            assert((scenario == 1610 || scenario == 1611) &&
                submits == TEST_DIRECT_FRAMES && presents == submits);
        }
    }
    previous_writes = writes;
    assert(i915_tkernel_3d_execute_rcs_store_once() != 0 && writes == previous_writes);
    assert(munmap(dma, 0x800000) == 0);
    assert(munmap(alias, 0x800000) == 0);
    assert(munmap(directory, 12288) == 0);
    return 0;
}
'''
            if seven:
                checks = checks.replace(
                    "submits == 6U && scenario == 161", "submits == TEST_DIRECT_FRAMES && scenario == 161")
                checks = checks.replace(
                    "    if (!inject) return;", r'''
    if (submits == 7U && scenario >= 1750 && scenario < 1766) {
        static const uint32_t old_pair[4] = {0x8001U, 0x03FF8000U, 0x03FF8000U, 0x8000U};
        unsigned word, visibility = scenario - 1750U;
        for (word = 0U; word < 4U; word++)
            if (!(visibility & (1U << word))) hwsp[16U + word] = old_pair[word];
    }
    if (submits == 7U && scenario == 1773) hwsp[20] ^= 1U;
    if (submits == 7U && scenario == 1776) hwsp[47] = 2U;
    if (submits == 7U && (scenario == 1770 || scenario == 1777)) hwsp[47] = 11U;
    if (submits == 7U && scenario == 1778) hwsp[47] = 0U;
    if (!inject) return;''')
                checks = checks.replace(
                    "    if (begins != target) return;", r'''
    if (begins == 7U && scenario == 1771) {
        tk3d_csb_tracker.head = hwsp[47] = 5U;
    }
    if (begins == 7U && scenario == 1772)
        tk3d_csb_tracker.words[0] = hwsp[16] = 0x18001U;
    if (begins != target) return;''')
                checks = checks.replace(
                    "static void inject_replay_final_fault(void) {", r'''
static void inject_replay_final_fault(void) {
    if (submits == 7U && scenario == 1774) tk3d_csb_first_pair[3] ^= 0x10000U;
    if (submits == 7U && scenario == 1775) tk3d_requests[2].descriptor ^= 4096U;''')
                checks = checks.replace(
                    "static void advance_lrc_model(int ms) {", r'''
static void advance_lrc_model(int ms) {
    if (ms == 1 && submits == 7U && scenario == 1770) {
        lrc_model_delays++;
        if (lrc_model_delays == 3U)
            dma_pointer(0x40000000U + tk3d_request_page(1U, 0U))[47] = 1U;
    }''')
                mocks = mocks.replace("DIRECT_CONTEXT_SIX_GATE_V1:", "DIRECT_CONTEXT_SEVEN_GATE_V1:")
                mocks = mocks.replace("DIRECT_CONTEXT_SIX_REQUESTS_V1:", "DIRECT_CONTEXT_SEVEN_REQUESTS_V1:")
                cases = cases.replace(
                    "        } else if (scenario >= 1700) {\n"
                    "            assert(submits == 7U && presents == 6U);", r'''
        } else if (scenario >= 1700) {
            if (scenario == 1771 || scenario == 1772) {
                assert(submits == 6U && presents == 6U && writes == writes_before_reuse);
                assert(!memcmp(before_reuse, scanout_pixels, sizeof(before_reuse)));
                assert(dma_pointer(0x40000000U + tk3d_request_page(3U, 2U))[7] == 112U);
            } else if (scenario == 1774 || scenario == 1775) {
                assert(submits == 7U && presents == 7U);
            } else {
                assert(submits == 7U && presents == 6U);
                if ((scenario >= 1750 && scenario < 1766) || scenario == 1773 || scenario >= 1776) {
                    assert(tk3d_csb_tracker.frame == 6U && !tk3d_requests[6].event_pair_seen);
                    assert(tk3d_replay_ports[3].pending_count == 1U &&
                        !tk3d_replay_ports[3].schedule_out_count);
                }
            }''')
        if eight_requests:
            mocks = mocks.replace("DIRECT_CONTEXT_SEVEN_GATE_V1:", "DIRECT_CONTEXT_EIGHT_GATE_V1:")
            mocks = mocks.replace("DIRECT_CONTEXT_SEVEN_REQUESTS_V1:", "DIRECT_CONTEXT_EIGHT_REQUESTS_V1:")
            checks = checks.replace("    if (!inject) return;", r'''
    if (submits == 8U) {
        static const uint32_t old_pair[4] = {0x10001U, 0x03FF8000U, 0x03FF8000U, 0x10000U};
        unsigned word;
        if (scenario >= 1840 && scenario < 1856)
            for (word = 0U; word < 4U; word++)
                if (!(((unsigned)scenario - 1840U) & (1U << word)))
                    hwsp[20U + word] = old_pair[word];
        if (scenario == 1860 || scenario == 1867) hwsp[47] = 1U;
        if (scenario == 1866) hwsp[47] = 4U;
        if (scenario == 1868) hwsp[47] = 2U;
        if (scenario == 1863) hwsp[16] ^= 1U;
    }
    if (!inject) return;''')
            checks = checks.replace("    if (begins != target) return;", r'''
    if (begins == 8U && scenario == 1861) tk3d_csb_tracker.head = hwsp[47] = 3U;
    if (begins == 8U && scenario == 1862) tk3d_csb_second_pair[3] ^= 0x8000U;
    if (begins != target) return;''')
            checks = checks.replace("static void advance_lrc_model(int ms) {", r'''
static void advance_lrc_model(int ms) {
    if (ms == 1 && submits == 8U && scenario == 1860) {
        lrc_model_delays++;
        if (lrc_model_delays == 3U)
            dma_pointer(0x40000000U + tk3d_request_page(1U, 0U))[47] = 3U;
    }''')
            checks = checks.replace("static void inject_replay_final_fault(void) {", r'''
static void inject_replay_final_fault(void) {
    if (submits == 8U && scenario == 1864) tk3d_csb_second_pair[3] ^= 0x8000U;
    if (submits == 8U && scenario == 1865) tk3d_requests[5].descriptor ^= 4096U;''')
            cases = cases.replace("        } else if (scenario >= 1700) {", r'''
        } else if (scenario >= 1800) {
            if (scenario <= 1802) {
                assert(submits == 6U && presents == 5U && tk3d_context_saved_valid == 15U);
            } else if (scenario == 1861 || scenario == 1862) {
                assert(submits == 7U && presents == 7U && writes == writes_before_reuse);
                assert(!memcmp(before_reuse, scanout_pixels, sizeof(before_reuse)));
                assert(dma_pointer(0x40000000U + tk3d_request_page(2U, 2U))[7] == 192U);
            } else if (scenario == 1864 || scenario == 1865) {
                assert(submits == 8U && presents == 8U);
            } else {
                assert(submits == 8U && presents == 7U &&
                    tk3d_csb_tracker.frame == 7U && !tk3d_requests[7].event_pair_seen);
            }
        } else if (scenario >= 1700) {''')
        if nine_requests:
            mocks = mocks.replace("DIRECT_CONTEXT_EIGHT_GATE_V1:", "DIRECT_CONTEXT_NINE_GATE_V1:")
            mocks = mocks.replace("DIRECT_CONTEXT_EIGHT_REQUESTS_V1:", "DIRECT_CONTEXT_NINE_REQUESTS_V1:")
            checks = checks.replace("    if (!inject) return;", r'''
    if (submits == 9U) {
        static const uint32_t old_pair[4] = {0x18001U, 0x03FF8000U, 0x03FF8000U, 0x18000U};
        unsigned word;
        if (scenario >= 2040 && scenario < 2056)
            for (word = 0U; word < 4U; word++)
                if (!(((unsigned)scenario - 2040U) & (1U << word)))
                    hwsp[24U + word] = old_pair[word];
        if (scenario == 2060 || scenario == 2067) hwsp[47] = 3U;
        if (scenario == 2066) hwsp[47] = 6U;
        if (scenario == 2068) hwsp[47] = 4U;
        if (scenario == 2063) hwsp[16] ^= 1U;
    }
    if (!inject) return;''')
            checks = checks.replace("    if (begins != target) return;", r'''
    if (begins == 9U && scenario == 2061) tk3d_csb_tracker.head = hwsp[47] = 5U;
    if (begins == 9U && scenario == 2062) tk3d_csb_third_pair[3] ^= 0x8000U;
    if (begins != target) return;''')
            checks = checks.replace("static void advance_lrc_model(int ms) {", r'''
static void advance_lrc_model(int ms) {
    if (ms == 1 && submits == 9U && scenario == 2060) {
        lrc_model_delays++;
        if (lrc_model_delays == 3U)
            dma_pointer(0x40000000U + tk3d_request_page(1U, 0U))[47] = 5U;
    }''')
            checks = checks.replace("static void inject_replay_final_fault(void) {", r'''
static void inject_replay_final_fault(void) {
    if (submits == 9U && scenario == 2064) tk3d_csb_third_pair[3] ^= 0x8000U;
    if (submits == 9U && scenario == 2065) tk3d_requests[6].descriptor ^= 4096U;''')
            cases = cases.replace("        } else if (scenario >= 1800) {", r'''
        } else if (scenario >= 2000) {
            if (scenario <= 2002) {
                assert(submits == 7U && presents == 6U && tk3d_context_saved_valid == 31U);
            } else if (scenario == 2061 || scenario == 2062) {
                assert(submits == 8U && presents == 8U && writes == writes_before_reuse);
                assert(!memcmp(before_reuse, scanout_pixels, sizeof(before_reuse)));
                assert(dma_pointer(0x40000000U + tk3d_request_page(3U, 2U))[7] == 192U);
            } else if (scenario == 2064 || scenario == 2065) {
                assert(submits == 9U && presents == 9U);
            } else {
                assert(submits == 9U && presents == 8U &&
                    tk3d_csb_tracker.frame == 8U && !tk3d_requests[8].event_pair_seen);
            }
        } else if (scenario >= 1800) {''')
        if twelve_requests:
            mocks = mocks.replace("DIRECT_CONTEXT_NINE_GATE_V1:", "DIRECT_CONTEXT_TWELVE_GATE_V1:")
            mocks = mocks.replace("DIRECT_CONTEXT_NINE_REQUESTS_V1:", "DIRECT_CONTEXT_TWELVE_REQUESTS_V1:")
            checks = checks.replace("    if (!inject) return;", r'''
    if (submits == twelve_case_target()) {
        unsigned kind = scenario % 100U, word, start = 4U * ((submits - 1U) % 6U);
        unsigned cursor = (2U * submits - 1U) % 12U;
        if (kind >= 40U && kind < 56U)
            for (word = 0U; word < 4U; word++)
                if (!((kind - 40U) & (1U << word)))
                    hwsp[16U + start + word] = tk3d_csb_replay_pairs[submits - 10U][word];
        if (kind == 60U || kind == 67U) hwsp[47] = (cursor + 10U) % 12U;
        if (kind == 66U) hwsp[47] = (cursor + 1U) % 12U;
        if (kind == 68U) hwsp[47] = (cursor + 11U) % 12U;
        if (kind == 63U) hwsp[16] ^= 1U;
    }
    if (!inject) return;''')
            checks = checks.replace("    if (begins != target) return;", r'''
    if (begins == twelve_case_target()) {
        if (scenario % 100U == 61U) tk3d_csb_tracker.head = hwsp[47] = (2U * begins - 1U) % 12U;
        if (scenario % 100U == 62U) tk3d_csb_replay_pairs[begins - 10U][3] ^= 0x8000U;
    }
    if (begins != target) return;''')
            checks = checks.replace("static void advance_lrc_model(int ms) {", r'''
static void advance_lrc_model(int ms) {
    if (ms == 1 && submits == twelve_case_target() && scenario % 100U == 60U) {
        lrc_model_delays++;
        if (lrc_model_delays == 3U)
            dma_pointer(0x40000000U + tk3d_request_page(1U, 0U))[47] = (2U * submits - 1U) % 12U;
    }''')
            checks = checks.replace("static void inject_replay_final_fault(void) {", r'''
static void inject_replay_final_fault(void) {
    if (submits == twelve_case_target()) {
        if (scenario % 100U == 64U) tk3d_csb_replay_pairs[submits - 10U][3] ^= 0x8000U;
        if (scenario % 100U == 65U) tk3d_requests[submits - 3U].descriptor ^= 4096U;
    }''')
            checks = checks.replace("static void six_record_gpu_image(void) {", r'''
static void six_record_gpu_image(void) {
    unsigned target = twelve_case_target();
    if (target && submits == target - 2U && scenario % 100U <= 2U) {
        unsigned context = 2U + (submits & 1U);
        unsigned page = target == 10U ? 23U : target == 11U ? 25U : 26U;
        uint32_t *lrc = dma_pointer(0x40000000U + tk3d_request_page(context, 2U));
        if (scenario % 100U == 0U) lrc[5] = 0U;
        if (scenario % 100U == 1U) lrc[49] ^= 1U;
        if (scenario % 100U == 2U)
            dma_pointer(0x40000000U + tk3d_request_page(context, page))[
                target == 11U ? 0U : 256U] ^= 1U;
    }''')
            checks = r'''
static unsigned twelve_case_target(void) {
    return scenario >= 3000 && scenario < 3300 ? 10U + (scenario - 3000U) / 100U : 0U;
}
''' + checks
            cases = cases.replace("        } else if (scenario >= 2000) {", r'''
        } else if (scenario >= 3000 && scenario < 3300) {
            unsigned target = twelve_case_target(), kind = scenario % 100U;
            if (kind <= 2U) {
                assert(submits == target - 2U && presents == target - 3U &&
                    tk3d_context_saved_valid == (1U << (target - 4U)) - 1U);
            } else if (kind == 61U || kind == 62U) {
                assert(submits == target - 1U && presents == submits && writes == writes_before_reuse);
                assert(!memcmp(before_reuse, scanout_pixels, sizeof(before_reuse)));
                assert(dma_pointer(0x40000000U + tk3d_request_page(2U + (target & 1U), 2U))[7] ==
                    (target == 12U ? 352U : 272U));
            } else if (kind == 64U || kind == 65U) {
                assert(submits == target && presents == target);
            } else {
                assert(submits == target && presents == target - 1U &&
                    tk3d_csb_tracker.frame == target - 1U && !tk3d_requests[target - 1U].event_pair_seen);
            }
        } else if (scenario >= 2000) {''')
            cases = cases.replace("    previous_writes = writes;", r'''
    if (scenario >= 4000 && scenario < 4008) {
        static struct tk3d_private_frame before;
        struct i915_gpu_engine_memory_plan memory;
        unsigned fault = scenario - 4000U;
        unsigned count = tk3d_triangle.batch.dword_count + 59U;
        unsigned source = (tk3d_triangle.vertex.offset - tk3d_second.original[26]) / 4U;
        memset(&memory, 0, sizeof(memory));
        memory.aperture_offset = 0x02000000U; memory.stolen_phys = 0x40000000ULL;
        before = tk3d_second;
        if (fault == 4U) tk3d_second.request.mappings[1].virtual_address ^= 4096U;
        if (fault == 5U) tk3d_second.request.mappings[4].physical_address ^= 4096U;
        if (fault == 6U) tk3d_second.request.mappings[6].virtual_address = 0x100000000ULL;
        if (fault == 7U) tk3d_second.original[25] ^= 4096U;
        assert(tk3d_prepare_twelve_payloads(&memory,
            fault == 0U ? 769U : fault == 1U ? 6U : count,
            fault == 2U ? 209U : source, fault == 3U ? 2U : 0U) != 0);
        assert(!memcmp(before.words, tk3d_second.words, sizeof(before.words)));
        tk3d_second = before;
    }
    previous_writes = writes;''')
        if status_text:
            mocks = mocks.replace(
                "int i915_gpu_drv_scanout_access_present(",
                "static void check_status_caption(const struct i915_gpu_scanout_access *);\n"
                "int i915_gpu_drv_scanout_access_present(", 1)
            mocks = mocks.replace(
                "    assert(access->surface == (front_surface ^ 1U));",
                "    check_status_caption(access);\n"
                "    assert(access->surface == (front_surface ^ 1U));")
            mocks = mocks.replace(
                "static void count_reuse_log(const char *s) {", r'''
static void corrupt_status_caption(void);
static void count_reuse_log(const char *s) {
    if (strstr(s, "CONTEXT_STATUS_DRAWN_V1:")) corrupt_status_caption();''')
            checks += r'''
static void check_status_caption(const struct i915_gpu_scanout_access *access) {
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS
    static const char *details[12] = {
        "CTX 1  TOKEN 01  Y+000  BUFFER A", "CTX 2  TOKEN 02  Y+064  BUFFER B",
        "CTX 3  TOKEN 03  Y+128  BUFFER A", "CTX 2  TOKEN 04  Y+192  BUFFER B",
        "CTX 3  TOKEN 05  Y+128  BUFFER A", "CTX 2  TOKEN 06  Y+192  BUFFER B",
        "CTX 3  TOKEN 07  Y+128  BUFFER A", "CTX 2  TOKEN 08  Y+192  BUFFER B",
        "CTX 3  TOKEN 09  Y+128  BUFFER A", "CTX 2  TOKEN 10  Y+192  BUFFER B",
        "CTX 3  TOKEN 11  Y+128  BUFFER A", "CTX 2  TOKEN 12  Y+192  BUFFER B"
    };
#else
    static const char *details[9] = {
        "CTX 1  TOKEN 1  Y+000  BUFFER A", "CTX 2  TOKEN 2  Y+064  BUFFER B",
        "CTX 3  TOKEN 3  Y+128  BUFFER A", "CTX 2  TOKEN 4  Y+192  BUFFER B",
        "CTX 3  TOKEN 5  Y+128  BUFFER A", "CTX 2  TOKEN 6  Y+192  BUFFER B",
        "CTX 3  TOKEN 7  Y+128  BUFFER A", "CTX 2  TOKEN 8  Y+192  BUFFER B",
        "CTX 3  TOKEN 9  Y+128  BUFFER A"
    };
#endif
    static const char *g[7] = {".###.", "#...#", "#....", "#.###", "#...#", "#...#", ".####"};
    const volatile uint32_t *pixels = access->base;
    char lines[4][44], expected[44];
    unsigned row, col, dx, dy;
    assert(submits >= 1U && submits <= TEST_DIRECT_FRAMES);
    assert(tk3d_status_written == (1U << submits) - 1U &&
        tk3d_requests[submits - 1U].verified && tk3d_requests[submits - 1U].event_pair_seen);
    tk3d_status_lines(submits, lines);
    snprintf(expected, sizeof(expected), GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS ?
        "GPU TRIANGLE - STEP %02u/%u" : "GPU TRIANGLE - STEP %u/%u", submits, TEST_DIRECT_FRAMES);
    assert(!strcmp(lines[0], expected) && !strcmp(lines[1], details[submits - 1U]));
    assert(!strcmp(lines[2], "FRAME CHECKED - HOLD 5S / CPU TEXT"));
    assert(!strcmp(lines[3], submits >= 8U ? "CSB SAME ID - NOT FRESHNESS PROOF" :
        submits == 7U ? "CSB NEW ID - NOT FRESHNESS PROOF" : "BOUNDED TEST - NO GENERAL REUSE PROOF"));
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS
    if (submits >= 10U) {
        static const char *digits[3][7] = {
            {".###.", "#...#", "#..##", "#.#.#", "##..#", "#...#", ".###."},
            {"..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."},
            {".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####"}
        };
        unsigned line, digit;
        for (line = 0U; line < 2U; line++)
            for (digit = 0U; digit < 2U; digit++)
                for (row = 0U; row < 7U; row++)
                    for (col = 0U; col < 5U; col++)
                        for (dy = 0U; dy < 3U; dy++)
                            for (dx = 0U; dx < 3U; dx++) {
                                unsigned n = digit ? submits % 10U : submits / 10U;
                                unsigned x = 24U + ((line ? 13U : 20U) + digit) * 18U + col * 3U + dx;
                                unsigned y = 16U + line * 27U + row * 3U + dy;
                                assert(pixels[y * I915_GPU_WIDTH + x] ==
                                    (digits[n][row][col] == '#' ? 0xFFFFFFFFU : 0xFF000000U));
                            }
    }
#endif
    for (row = 0U; row < 7U; row++)
        for (col = 0U; col < 5U; col++)
            for (dy = 0U; dy < 3U; dy++)
                for (dx = 0U; dx < 3U; dx++)
                    assert(pixels[(16U + row * 3U + dy) * I915_GPU_WIDTH + 24U + col * 3U + dx] ==
                        (g[row][col] == '#' ? 0xFFFFFFFFU : 0xFF000000U));
    assert(pixels[15U * I915_GPU_WIDTH + 24U] == 0xFF000000U);
    assert(pixels[124U * I915_GPU_WIDTH + 24U] == 0xFF000000U);
    assert(pixels[16U * I915_GPU_WIDTH + 23U] == 0xFF000000U);
    assert(pixels[16U * I915_GPU_WIDTH + 816U] == 0xFF000000U);
}
static void corrupt_status_caption(void) {
    volatile uint32_t *pixels = tk3d_direct_scanout_access.base;
    if (submits == 1U && scenario == 1900) pixels[16U * I915_GPU_WIDTH + 27U] ^= 0xFFU;
    if (submits == 1U && scenario == 1901) pixels[16U * I915_GPU_WIDTH + 24U] = 0xFFFFFFFFU;
    if (submits == TEST_DIRECT_FRAMES && scenario == 1902) pixels[16U * I915_GPU_WIDTH + 27U] = 0U;
    if (submits == TEST_DIRECT_FRAMES && scenario == 1903) pixels[124U * I915_GPU_WIDTH + 24U] = 0xFFFFFFFFU;
    if (submits == TEST_DIRECT_FRAMES && scenario == 1904) pixels[16U * I915_GPU_WIDTH + 816U] = 0xFFFFFFFFU;
    if (GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS &&
        scenario >= 1910 && scenario <= 1912 && submits == (unsigned)(scenario - 1900))
        pixels[16U * I915_GPU_WIDTH + 390U] = 0U;
}
'''
            checks = checks.replace(
                "static void inject_replay_final_fault(void) {", r'''
static void inject_replay_final_fault(void) {
    if (submits == 1U && scenario == 1905)
        scanout_pixels[front_surface][16U * I915_GPU_WIDTH + 27U] = 0U;
    if (submits == TEST_DIRECT_FRAMES && scenario == 1906)
        scanout_pixels[front_surface][16U * I915_GPU_WIDTH + 27U] = 0U;''')
            if twelve_requests:
                checks = checks.replace("static void inject_replay_final_fault(void) {", r'''
static void inject_replay_final_fault(void) {
    if ((submits == 10U && scenario == 1913) || (submits == 12U && scenario == 1914))
        scanout_pixels[front_surface][16U * I915_GPU_WIDTH + 390U] = 0U;''')
            delay = extract_function(harness, "static int tk_dly_tsk(")
            harness = harness.replace(delay, delay.replace(
                "if (submits >= 4U) inject_replay_final_fault();",
                "inject_replay_final_fault();"))
            cases = cases.replace("        } else if (scenario >= 1800) {", r'''
        } else if (scenario >= 1900 && scenario <= 1914) {
            if (scenario <= 1901) assert(submits == 1U && presents == 0U);
            else if (scenario == 1905) assert(submits == 2U && presents == 1U);
            else if (scenario == 1906) assert(submits == TEST_DIRECT_FRAMES && presents == submits);
            else if (scenario >= 1910 && scenario <= 1912)
                assert(submits == (unsigned)(scenario - 1900) && presents == submits - 1U);
            else if (scenario == 1913) assert(submits == 11U && presents == 10U);
            else if (scenario == 1914) assert(submits == 12U && presents == 12U);
            else assert(submits == TEST_DIRECT_FRAMES && presents == submits - 1U);
        } else if (scenario >= 1800) {''')
        if preset == 2:
            mocks = mocks.replace("static void count_reuse_log(const char *s) {", r'''
static void capture_expected_stop(void);
static void count_reuse_log(const char *s) {
    if (strstr(s, "CONTEXT_EXPECTED_STOP_INJECT_V1:")) capture_expected_stop();''')
            checks += r'''
static unsigned stop_captured, stop_writes;
static unsigned char stop_dma[0x800000], stop_records[sizeof(tk3d_requests)];
static unsigned char stop_tracker[sizeof(tk3d_csb_tracker)];
static unsigned char stop_ports[sizeof(tk3d_replay_ports)];
static unsigned char stop_saved[sizeof(tk3d_context_saved)];
static void capture_expected_stop(void) {
    unsigned char *token = (unsigned char *)&tk3d_requests[8].token;
    assert(!stop_captured && submits == 9U && presents == 9U && begins == 10U);
    assert(tk3d_requests[8].token == 9U);
    stop_captured++;
    stop_writes = writes;
    memcpy(stop_dma, dma_pointer(0x40000000U), sizeof(stop_dma));
    memcpy(stop_records, tk3d_requests, sizeof(stop_records));
    memset(stop_records + (token - (unsigned char *)tk3d_requests), 0,
        sizeof(tk3d_requests[8].token));
    memcpy(stop_tracker, &tk3d_csb_tracker, sizeof(stop_tracker));
    memcpy(stop_ports, tk3d_replay_ports, sizeof(stop_ports));
    memcpy(stop_saved, tk3d_context_saved, sizeof(stop_saved));
}
static void check_expected_stop(int result) {
    unsigned i;
    assert(result == I915_GPU_ENGINE_ERR_STATE && errors && !reuse_passes);
    assert(stop_captured == 1U && submits == 9U && presents == 9U && frame_delays == 9U);
    assert(writes == stop_writes && writes == writes_before_reuse);
    assert(!memcmp(stop_dma, dma_pointer(0x40000000U), sizeof(stop_dma)));
    assert(!memcmp(before_reuse, scanout_pixels, sizeof(before_reuse)));
    assert(!memcmp(stop_records, tk3d_requests, sizeof(stop_records)));
    assert(!memcmp(stop_tracker, &tk3d_csb_tracker, sizeof(stop_tracker)));
    assert(!memcmp(stop_ports, tk3d_replay_ports, sizeof(stop_ports)));
    assert(!memcmp(stop_saved, tk3d_context_saved, sizeof(stop_saved)));
    assert(tk3d_context_saved_valid == 255U && tk3d_replay_attempted == 9U &&
        tk3d_replay_rearmed == 9U && tk3d_csb_replay_pairs_valid == 7U);
    assert(lrc_passes == 9U && lrc_fields == 135U && reuse_gate_passes == 7U);
    assert(direct_compares == 26U && tk3d_status_written == 511U);
    assert(front_surface == 1U && depth == 1 &&
        scanout_owner == &tk3d_direct_scanout_access && gpu_engine_reset_recovery);
    for (i = 1U; i <= 3U; i++) {
        uint32_t *lrc = dma_pointer(0x40000000U + tk3d_request_page(i, 2U));
        uint32_t *completion = dma_pointer(0x40000000U + tk3d_request_page(i, 21U));
        assert(lrc[5] == (i == 1U ? 32U : 272U) && lrc[7] == lrc[5]);
        assert(completion[0] == (i == 1U ? 1U : i == 2U ? 8U : 9U) && !completion[1]);
    }
}
'''
            checks = checks.replace(
                'assert(!strcmp(lines[2], "FRAME CHECKED - HOLD 5S / CPU TEXT"));',
                'assert(!strcmp(lines[2], "CPU FAULT TEST - NOT NORMAL RUN"));')
            checks = checks.replace(
                'assert(!strcmp(lines[3], submits >= 8U ? "CSB SAME ID - NOT FRESHNESS PROOF" :\n'
                '        submits == 7U ? "CSB NEW ID - NOT FRESHNESS PROOF" : "BOUNDED TEST - NO GENERAL REUSE PROOF"));',
                'assert(!strcmp(lines[3], "STOP EXPECTED BEFORE STEP 10"));')
            checks = checks.replace(
                "static void corrupt_status_caption(void) {",
                "static void corrupt_status_caption(void) {\n"
                "    if (submits == 9U && scenario == 4101)\n"
                "        ((volatile uint32_t *)tk3d_direct_scanout_access.base)[\n"
                "            97U * I915_GPU_WIDTH + 24U] = 0xFFFFFFFFU;")
            cases = cases.replace(
                "    if (bounded_replay_success()) {",
                "    if (scenario == 300 || scenario == 4100) {\n"
                "        check_expected_stop(result);\n"
                "    } else if (bounded_replay_success()) {", 1)
            cases = cases.replace(
                "        if (six_target()) {",
                "        if (scenario == 4101) {\n"
                "            assert(submits == 9U && presents == 8U && !stop_captured);\n"
                "        } else if (six_target()) {", 1)
            cases = cases.replace(
                "    assert(munmap(dma, 0x800000) == 0);",
                "    if (stop_captured) check_expected_stop(result);\n"
                "    else assert(scenario == 1900 || scenario == 4101);\n"
                "    assert(munmap(dma, 0x800000) == 0);")
        if api:
            harness = harness.replace(
                "#include <stdint.h>", "#include <stdint.h>\n#include <pthread.h>", 1)
            harness = harness.replace(
                "static void gpu_log(",
                "static unsigned api_verified_events, api_mmio_reads;\nstatic void gpu_log(", 1)
            read = extract_function(harness, "static uint32_t gpu_test_read_reg(")
            harness = harness.replace(read, read.replace("{", "{\n    api_mmio_reads++;", 1))
            log = extract_function(harness, "static void gpu_log(")
            harness = harness.replace(log, log.replace(
                "{", '{\n    if (strstr(s, "REQUEST_VERIFIED_V1:")) api_verified_events++;', 1))
            harness = harness.replace(
                "int i915_gpu_drv_lock(void) { depth++; return 0; }",
                "int i915_gpu_drv_lock(void) {\n"
                "    if (scenario == 5101) return -72;\n"
                "    assert(gpu_device_ready); depth++; return 0;\n}")
            mocks = mocks.replace(
                "    assert(!depth && !submits);\n    gpu_display_started = 1;",
                "    assert(!depth && !submits && gpu_device_ready);\n"
                "    if (scenario == 5102) return -73;\n"
                "    gpu_display_started = 1;")
            mocks = mocks.replace(
                "    assert(scanout_owner == access && depth == 2);",
                "    assert(scanout_owner == access && depth == 2);\n"
                "    if (scenario == 5107 && submits == 2U) {\n"
                "        front_surface = access->surface;\n"
                "        scanout_owner = NULL;\n"
                "        memset(access, 0, sizeof(*access));\n"
                "        depth--;\n"
                "        return I915_GPU_ENGINE_ERR_STATE;\n"
                "    }")
            mocks += r'''
#include "i915_tkernel_3d_lib.h"
static unsigned api_init_calls;
static pthread_barrier_t api_barrier;
static int api_thread_result;
static void api_wait(void) {
    int status = pthread_barrier_wait(&api_barrier);
    assert(status == 0 || status == PTHREAD_BARRIER_SERIAL_THREAD);
}
static void check_unavailable_report(void) {
    struct i915_tkernel_3d_fixed_result report, original;
    memset(&original, 0x5A, sizeof(original));
    report = original;
    assert(i915_tkernel_3d_get_fixed_result(&report) == I915_GPU_ENGINE_ERR_STATE);
    assert(!memcmp(&report, &original, sizeof(report)));
}
int i915_gpu_drv_init(void) {
    api_init_calls++;
    assert(!depth && !gpu_device_ready && !writes && !api_mmio_reads && !submits && !begins);
    if (scenario == 5100) return -71;
    if (scenario == 5104) {
        check_unavailable_report();
        assert(i915_tkernel_3d_draw_fixed_contexts_once() == I915_GPU_ENGINE_ERR_STATE);
        assert(i915_tkernel_3d_execute_rcs_store_once() == I915_GPU_ENGINE_ERR_STATE);
        return -74;
    }
    if (scenario == 5105) {
        api_wait();
        api_wait();
        return -75;
    }
    if (scenario == 5106) return I915_GPU_ENGINE_ERR_STATE;
    gpu_device_ready = 1;
    return 0;
}
static void *api_thread(void *unused) {
    (void)unused;
    api_thread_result = i915_tkernel_3d_draw_fixed_contexts_once();
    return NULL;
}
'''
            checks += r'''
static void check_fixed_report(int raw) {
    struct i915_tkernel_3d_fixed_result report, original;
    struct i915_tkernel_3d_fixed_position position = {16, -16};
    struct i915_tkernel_3d_fixed_position saved_position = tk3d_fixed_position;
    struct i915_gpu_scanout_access access = tk3d_direct_scanout_access;
    union {
        uint32_t alignment;
        unsigned char bytes[sizeof(report) + 4U];
    } unaligned;
    unsigned old_writes = writes, old_depth = depth, old_begins = begins;
    unsigned old_reads = api_mmio_reads;
    unsigned old_submits = submits, old_presents = presents, old_inits = api_init_calls;
    assert(i915_tkernel_3d_get_fixed_result(&report) == 0);
    assert(report.result == raw);
    assert(report.verified_requests == api_verified_events);
    assert(report.presented_requests == presents);
    assert(report.outcome == (raw == 0 ? I915_TKERNEL_3D_FIXED_COMPLETE :
        GPU_TEST_3D_CONTEXT_TEST == 2 && scenario == 300 ?
        I915_TKERNEL_3D_FIXED_EXPECTED_STOP : I915_TKERNEL_3D_FIXED_ERROR));
    original = report;
    assert(i915_tkernel_3d_get_fixed_result(NULL) == I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_get_fixed_result(
        (struct i915_tkernel_3d_fixed_result *)(unaligned.bytes + 1U)) == I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_get_fixed_result(
        (struct i915_tkernel_3d_fixed_result *)(UINTPTR_MAX - 3U)) == I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_get_fixed_result(&tk3d_fixed_result) == I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_get_fixed_result(&report) == 0);
    assert(!memcmp(&report, &original, sizeof(report)));
    assert(i915_tkernel_3d_draw_fixed_contexts_once() == I915_GPU_ENGINE_ERR_STATE);
    assert(i915_tkernel_3d_draw_fixed_contexts_offset_once(&position) ==
        I915_GPU_ENGINE_ERR_STATE);
    position.x_pixels = 17;
    assert(i915_tkernel_3d_draw_fixed_contexts_offset_once(&position) ==
        I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_execute_rcs_store_once() == I915_GPU_ENGINE_ERR_STATE);
    assert(i915_tkernel_3d_get_fixed_result(&report) == 0);
    assert(!memcmp(&report, &original, sizeof(report)));
    assert(writes == old_writes && api_mmio_reads == old_reads &&
        depth == old_depth && begins == old_begins &&
        submits == old_submits && presents == old_presents && api_init_calls == old_inits &&
        !memcmp(&access, &tk3d_direct_scanout_access, sizeof(access)));
    assert(!memcmp(&saved_position, &tk3d_fixed_position, sizeof(saved_position)));
}
'''
            cases = cases.replace(
                "    result = i915_tkernel_3d_execute_rcs_store_once();",
                r'''
    gpu_device_ready = 0;
    if (scenario >= 5100 && scenario <= 5108) {
        unsigned old_depth, old_begins, old_presents, old_submits;
        check_unavailable_report();
        if (scenario == 5103) {
            scenario = 300;
            gpu_device_ready = 1;
            result = i915_tkernel_3d_execute_rcs_store_once();
            assert(result == (GPU_TEST_3D_CONTEXT_TEST == 2 ? -2 : 0));
            assert(submits == (GPU_TEST_3D_CONTEXT_TEST == 2 ? 9U : 12U));
            assert(presents == submits && !api_init_calls);
        } else if (scenario == 5108) {
            result = i915_tkernel_3d_draw_fixed_contexts_once();
            assert(result == I915_GPU_ENGINE_ERR_OS && !submits && !presents &&
                dma_cpu_page_calls == 1025U);
        } else if (scenario == 5107) {
            result = i915_tkernel_3d_draw_fixed_contexts_once();
            assert(result == I915_GPU_ENGINE_ERR_STATE && submits == 2U &&
                api_verified_events == 2U && presents == 1U && !front_surface &&
                !scanout_owner && !depth && !tk3d_direct_scanout_access.base);
        } else if (scenario == 5105) {
            pthread_t thread;
            struct i915_tkernel_3d_fixed_position competing = {16, -16};
            assert(pthread_barrier_init(&api_barrier, NULL, 2) == 0);
            assert(pthread_create(&thread, NULL, api_thread, NULL) == 0);
            api_wait();
            check_unavailable_report();
            assert(i915_tkernel_3d_draw_fixed_contexts_once() == I915_GPU_ENGINE_ERR_STATE);
            assert(i915_tkernel_3d_execute_rcs_store_once() == I915_GPU_ENGINE_ERR_STATE);
            assert(i915_tkernel_3d_draw_fixed_contexts_offset_once(&competing) ==
                I915_GPU_ENGINE_ERR_STATE);
            assert(!tk3d_fixed_position.x_pixels && !tk3d_fixed_position.y_pixels &&
                !writes && !api_mmio_reads);
            api_wait();
            assert(pthread_join(thread, NULL) == 0);
            assert(pthread_barrier_destroy(&api_barrier) == 0);
            assert(api_thread_result == -75);
            result = api_thread_result;
        } else {
            result = i915_tkernel_3d_draw_fixed_contexts_once();
            assert(result == (scenario == 5106 ? I915_GPU_ENGINE_ERR_STATE :
                scenario == 5104 ? -74 : -(scenario - 5100) - 71));
        }
        if (scenario != 300 && scenario != 5107 && scenario != 5108) {
            assert(api_init_calls == 1 && !writes && !submits && !begins &&
                !presents && !depth && !guard && !scanout_owner && !retained);
        }
        previous_writes = writes;
        old_depth = depth; old_begins = begins; old_presents = presents; old_submits = submits;
        assert(i915_tkernel_3d_draw_fixed_contexts_once() == I915_GPU_ENGINE_ERR_STATE);
        assert(i915_tkernel_3d_execute_rcs_store_once() == I915_GPU_ENGINE_ERR_STATE);
        assert(writes == previous_writes && depth == old_depth && begins == old_begins &&
            presents == old_presents && submits == old_submits &&
            api_init_calls == (scenario == 300 ? 0U : 1U));
        check_fixed_report(result);
        assert(munmap(dma, 0x800000) == 0);
        assert(munmap(alias, 0x800000) == 0);
        assert(munmap(directory, 12288) == 0);
        return 0;
    }
    result = i915_tkernel_3d_draw_fixed_contexts_once();
    assert(api_init_calls == 1);
''', 1)
            cases = cases.replace(
                "    previous_writes = writes;\n"
                "    assert(i915_tkernel_3d_execute_rcs_store_once() != 0 && writes == previous_writes);",
                "    previous_writes = writes;\n"
                "    {\n"
                "        check_fixed_report(result);\n"
                "        unsigned old_depth = depth, old_begins = begins;\n"
                "        unsigned old_presents = presents, old_submits = submits;\n"
                "        struct i915_gpu_scanout_access access = tk3d_direct_scanout_access;\n"
                "        assert(i915_tkernel_3d_draw_fixed_contexts_once() == I915_GPU_ENGINE_ERR_STATE);\n"
                "        assert(writes == previous_writes && depth == old_depth && begins == old_begins &&\n"
                "            presents == old_presents && submits == old_submits &&\n"
                "            !memcmp(&access, &tk3d_direct_scanout_access, sizeof(access)));\n"
                "    }\n"
                "    assert(i915_tkernel_3d_execute_rcs_store_once() != 0 && writes == previous_writes);")
            if position_input:
                mocks = mocks.replace("static unsigned api_init_calls;", r'''
static struct i915_tkernel_3d_fixed_position api_position;
static int expected_position_x, expected_position_y, api_position_mutation;
static uint32_t offset_float_bits(uint32_t bits, int pixels) {
    float value;
    memcpy(&value, &bits, sizeof(value));
    value += (float)pixels / 256.0f;
    memcpy(&bits, &value, sizeof(bits));
    return bits;
}
static unsigned api_init_calls;''')
                mocks = mocks.replace("int i915_gpu_drv_init(void) {", r'''
static void check_invalid_positions(void) {
    static const int32_t invalid[][2] = {
        {-17, 0}, {17, 0}, {0, -17}, {0, 17},
        {INT32_MIN, 0}, {INT32_MAX, 0}, {0, INT32_MIN}, {0, INT32_MAX}
    };
    struct i915_tkernel_3d_fixed_position input;
    union { uint32_t align; unsigned char bytes[sizeof(input) + 4U]; } unaligned;
    unsigned i, before_errors = errors;
    assert(i915_tkernel_3d_draw_fixed_contexts_offset_once(NULL) == I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_draw_fixed_contexts_offset_once(
        (const struct i915_tkernel_3d_fixed_position *)(unaligned.bytes + 1U)) ==
        I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_draw_fixed_contexts_offset_once(
        (const struct i915_tkernel_3d_fixed_position *)(UINTPTR_MAX - 3U)) ==
        I915_GPU_ENGINE_ERR_PARAM);
    for (i = 0U; i < sizeof(invalid) / sizeof(invalid[0]); i++) {
        input.x_pixels = invalid[i][0]; input.y_pixels = invalid[i][1];
        assert(i915_tkernel_3d_draw_fixed_contexts_offset_once(&input) ==
            I915_GPU_ENGINE_ERR_PARAM);
        assert(input.x_pixels == invalid[i][0] && input.y_pixels == invalid[i][1]);
    }
    check_unavailable_report();
    assert(!writes && !api_mmio_reads && !submits && !begins && !presents &&
        !depth && !api_init_calls);
    assert(errors == before_errors + 4U + sizeof(invalid) / sizeof(invalid[0]));
    errors = before_errors;
}
int i915_gpu_drv_init(void) {''')
                mocks = mocks.replace(
                    "    gpu_device_ready = 1;\n    return 0;\n}", r'''
    if (api_position_mutation == 1) {
        struct i915_tkernel_3d_fixed_position reentry = {-16, 16};
        unsigned before_errors = errors;
        check_unavailable_report();
        assert(i915_tkernel_3d_draw_fixed_contexts_offset_once(&reentry) ==
            I915_GPU_ENGINE_ERR_STATE);
        assert(i915_tkernel_3d_draw_fixed_contexts_once() == I915_GPU_ENGINE_ERR_STATE);
        assert(errors == before_errors + 3U);
        errors = before_errors;
        api_position.x_pixels = INT32_MIN;
        api_position.y_pixels = INT32_MAX;
    }
    gpu_device_ready = 1;
    return 0;
}''')
                checks = checks.replace(
                    "vertices[i * 8U] == xs[i]",
                    "vertices[i * 8U] == offset_float_bits(xs[i], expected_position_x)")
                checks = checks.replace(
                    "vertices[i * 8U + 1U] == ys[position][i % 3U == 2U]",
                    "vertices[i * 8U + 1U] == offset_float_bits("
                    "ys[position][i % 3U == 2U], expected_position_y)")
                checks = checks.replace(
                    "    uint32_t *pixels = scanout_pixels[front_surface ^ 1U];",
                    "    uint32_t *pixels = scanout_pixels[front_surface ^ 1U];\n"
                    "    if (api_position_mutation != 2) {\n"
                    "        x0 += expected_position_x; y0 += expected_position_y;\n"
                    "    }")
                cases = cases.replace("assert(argc == 2);", "assert(argc == 5);")
                cases = cases.replace("    scenario = atoi(argv[1]);", r'''
    scenario = atoi(argv[1]);
    api_position.x_pixels = expected_position_x = atoi(argv[2]);
    api_position.y_pixels = expected_position_y = atoi(argv[3]);
    api_position_mutation = atoi(argv[4]);''')
                cases = cases.replace(
                    "    gpu_device_ready = 0;", "    gpu_device_ready = 0;\n"
                    "    check_invalid_positions();", 1)
                cases = cases.replace(
                    "result = i915_tkernel_3d_draw_fixed_contexts_once();",
                    "result = i915_tkernel_3d_draw_fixed_contexts_offset_once(&api_position);")
                cases = cases.replace(
                    "    assert(api_init_calls == 1);", r'''
    assert(api_init_calls == 1);
    if (scenario == 300) assert(dma_cpu_page_calls == 2048U);
    assert(tk3d_fixed_position.x_pixels == expected_position_x &&
        tk3d_fixed_position.y_pixels == expected_position_y);
    if (api_position_mutation == 2) {
        assert(result == I915_TKERNEL_3D_ERR_MISMATCH && submits == 1U &&
            !presents && !api_verified_events);
        scenario = 1900;
        check_fixed_report(result);
        assert(munmap(dma, 0x800000) == 0);
        assert(munmap(alias, 0x800000) == 0);
        assert(munmap(directory, 12288) == 0);
        return 0;
    }
    assert(api_position.x_pixels == (api_position_mutation == 1 ? INT32_MIN : expected_position_x));
    assert(api_position.y_pixels == (api_position_mutation == 1 ? INT32_MAX : expected_position_y));''', 1)
        elif preset:
            mocks += "\nint i915_gpu_drv_init(void) { assert(0); return -1; }\n"
        source = (harness.replace("#define _GNU_SOURCE",
                                  "#define _GNU_SOURCE\n#include <stdio.h>", 1).replace(
                                  "static void gpu_log(", "static unsigned position_pass;\n"
                                  "static void gpu_log(", 1) +
                  engine_support() + lifecycle +
                  extract_function(engine, "static uint32_t gpu_engine_mocs_offset(") +
                  extract_function(engine, "int i915_gpu_engine_build_csb(") +
                  mocks +
                  '\n#include "i915_tkernel_3d_lib.c"\n' + checks)
        options = ["-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                   "-DGPU_TEST_3D_RCS_TRIANGLE=1", "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=1",
                   "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=1",
                   "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1",
                   "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=1",
                   "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI=1",
                   "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES=1",
                   f"-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE={int(reuse)}",
                   f"-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES={int(four)}",
                   f"-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES={int(eight)}",
                   f"-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES={int(sixteen)}",
                   f"-DGPU_TEST_3D_RCS_LRC_TRACE={int(lrc)}",
                   f"-DGPU_TEST_3D_RCS_CONTEXT_REPLAY={int(replay)}",
                   f"-DGPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD={int(payload)}",
                   f"-DGPU_TEST_3D_RCS_CONTEXT_REPLAY_SIX_REQUESTS={int(six)}",
                   f"-DGPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS={int(seven)}",
                   f"-DGPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS={int(eight_requests)}",
                   f"-DGPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS={int(nine_requests)}",
                   f"-DGPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS={int(twelve_requests)}",
                   f"-DGPU_TEST_3D_RCS_CONTEXT_STATUS_TEXT={int(status_text)}",
                   f"-DTEST_DIRECT_FRAMES={2 + int(reuse) + int(four) + 4 * int(eight) + 8 * int(sixteen) + 2 * int(six) + int(seven) + int(eight_requests) + int(nine_requests) + 3 * int(twelve_requests)}",
                   "-ffunction-sections", "-fdata-sections", "-I", str(ROOT)]
        if tracking:
            options += ["-DGPU_TEST_3D_RCS_CSB_TRACE=1", "-DGPU_TEST_3D_RCS_CSB_TRACK=1"]
        if preset:
            options = [option for option in options if not option.startswith("-DGPU_TEST_3D_")]
            options.append(f"-DGPU_TEST_3D_CONTEXT_TEST={preset}")
        if api:
            options.append("-pthread")
        if preset == 2:
            product = (ROOT / "i915_tkernel_3d_lib.c").read_text()
            gate = extract_function(product, "static int tk3d_scanout_reuse_gate(")
            product = product.replace(
                gate, gate.replace("{", "{\n    if (scenario == 4100 && next == 10U) return 0;", 1))
            source = source.replace('#include "i915_tkernel_3d_lib.c"', product)
        with tempfile.TemporaryDirectory(prefix="i915-position-frames-") as temp:
            path = pathlib.Path(temp)
            if preset:
                (path / "tk").mkdir()
                (path / "basic.h").write_text(
                    "#include <stdint.h>\ntypedef int ER;\ntypedef void *VP;\n"
                    "typedef unsigned UINT;\n#define IMPORT extern\n")
                (path / "tk/typedef.h").write_text("")
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source + "#ifndef COMPILE_I386\n" + cases + "\n#endif\n")
            local_options = options + (["-I", temp] if preset else [])
            subprocess.run(["cc", *local_options, str(cfile), "-Wl,--gc-sections",
                            "-o", str(binary)], check=True)
            scenarios = list(range(300, 318))
            if tracking:
                scenarios += list(range(330, 350))
            if reuse:
                scenarios += list(range(350, 367)) + list(range(400, 425))
            if four:
                scenarios += list(range(370, 387)) + list(range(500, 530))
            if eight:
                late_frames = 12 if sixteen else 4
                scenarios += (list(range(600, 600 + 10 * late_frames)) +
                              list(range(800, 800 + 7 * late_frames)) +
                              list(range(900, 900 + 25 * late_frames)))
            if lrc:
                scenarios += list(range(1200, 1232)) + list(range(1240, 1249))
                model_errors = {
                    1240: "ERROR: LRC samples changed",
                    1244: "ERROR: CSB request/event sequence mismatch",
                    1245: "ERROR: CSB trace samples changed",
                    1246: "ERROR: request event wait timeout",
                }
            if replay:
                scenarios = [scenario for scenario in scenarios if scenario < 1200]
                scenarios += (list(range(1300, 1327)) + list(range(1330, 1334)) +
                              list(range(1340, 1343)))
                model_errors = {
                    **{case: "ERROR: bounded context replay gate mismatch"
                       for case in range(1300, 1314) if case != 1310},
                    1310: "ERROR: scanout reuse contract changed",
                    1314: "ERROR: scanout reuse contract changed",
                    **{case: "ERROR: replay CSB/status changed" for case in (1315, 1316, 1317, 1319)},
                    1318: "ERROR: unused second-frame payload changed",
                    1320: "ERROR: second-frame completion timeout",
                    1321: "ERROR: second-frame completion token mismatch",
                    **{case: "ERROR: LRC observation binding/layout/value mismatch"
                       for case in (1322, 1323, 1324)},
                    1325: "ERROR: second-frame completion token mismatch",
                    1326: "ERROR: second-frame completion token mismatch",
                    **{case: "ERROR: context 2 saved image mismatch" for case in range(1330, 1334)},
                    1340: "ERROR: bounded context replay final token mismatch",
                    **{case: "ERROR: bounded context replay final history mismatch"
                       for case in (1341, 1342)},
                }
            if payload:
                scenarios += list(range(1400, 1405)) + [1410, 1411] + list(range(1420, 1424))
                model_errors.update({
                    **{case: "ERROR: bounded context replay gate mismatch"
                       for case in range(1400, 1405)},
                    **{case: "ERROR: context 2 saved image mismatch" for case in (1410, 1411)},
                    **{case: "ERROR: VS position/color capture missing/invalid"
                       for case in range(1420, 1423)},
                    1423: "ERROR: multi-triangle functional coverage failed",
                })
            if six:
                scenarios = [300, *range(1500, 1532), *range(1600, 1606), 1610, 1611]
                model_errors = {
                    1500 + group * 16 + fault: message
                    for group in range(2)
                    for fault, message in enumerate((
                        "ERROR: scanout reuse contract changed",
                        "ERROR: original request binding/presentation mismatch",
                        "ERROR: six-request replay history changed",
                        "ERROR: bounded context replay gate mismatch",
                        "ERROR: bounded context replay gate mismatch",
                        "ERROR: bounded context replay gate mismatch",
                        "ERROR: bounded context replay gate mismatch",
                        "ERROR: unused second-frame payload changed",
                        "ERROR: second-frame completion timeout",
                        "ERROR: second-frame completion token mismatch",
                        "ERROR: second-frame completion token mismatch",
                        "ERROR: second-frame completion token mismatch",
                        "ERROR: VS position/color capture missing/invalid",
                        "ERROR: multi-triangle functional coverage failed",
                        "ERROR: CSB request/event sequence mismatch",
                        "ERROR: LRC observation binding/layout/value mismatch",
                    ))
                }
                model_errors.update({1610: "ERROR: bounded context replay final history mismatch",
                                     1611: "ERROR: bounded context replay final token mismatch"})
                model_errors.update({
                    case: ("ERROR: LRC observation binding/layout/value mismatch" if case == 1603
                           else "ERROR: bounded context saved image mismatch")
                    for case in range(1600, 1606)
                })
            if seven:
                scenarios += [*range(1606, 1609), *range(1700, 1716), 1740, 1741,
                              *range(1750, 1766), *range(1770, 1779)]
                model_errors.update({1700 + fault: model_errors[1500 + fault]
                                     for fault in range(16)})
                model_errors[1704] = "ERROR: first CSB reuse history mismatch"
                model_errors.update({
                    case: ("ERROR: LRC observation binding/layout/value mismatch" if case == 1606
                           else "ERROR: bounded context saved image mismatch")
                    for case in range(1606, 1609)
                })
                model_errors.update({case: "ERROR: second-frame completion token mismatch"
                                     for case in (1740, 1741)})
                model_errors.update({case: "ERROR: CSB request/event sequence mismatch"
                                     for case in range(1750, 1766) if (case - 1750) & 9 != 9})
                model_errors.update({
                    **{case: "ERROR: first CSB reuse history mismatch" for case in (1771, 1772, 1774)},
                    1773: "ERROR: CSB request/event sequence mismatch",
                    1775: "ERROR: bounded context replay final history mismatch",
                    1776: "ERROR: request event budget exceeded",
                    1777: "ERROR: request event wait timeout",
                    1778: "ERROR: request event wait timeout",
                })
            if eight_requests:
                scenarios += [*range(1800, 1803), *range(1810, 1826), 1830, 1831,
                              *range(1840, 1856), *range(1860, 1869)]
                model_errors.update({1810 + fault: model_errors[1500 + fault]
                                     for fault in range(16)})
                model_errors[1814] = "ERROR: first CSB reuse history mismatch"
                model_errors[1775] = "ERROR: original request binding/presentation mismatch"
                model_errors.update({
                    1800: "ERROR: LRC observation binding/layout/value mismatch",
                    1801: "ERROR: bounded context saved image mismatch",
                    1802: "ERROR: bounded context saved image mismatch",
                    **{case: "ERROR: second-frame completion token mismatch" for case in (1830, 1831)},
                    **{case: "ERROR: first CSB reuse history mismatch" for case in (1861, 1862, 1864)},
                    1863: "ERROR: CSB request/event sequence mismatch",
                    1865: "ERROR: bounded context replay final history mismatch",
                    1866: "ERROR: request event budget exceeded",
                    1867: "ERROR: request event wait timeout",
                    1868: "ERROR: request event wait timeout",
                })
            if nine_requests:
                scenarios += [*range(2000, 2003), *range(2010, 2026), 2030, 2031,
                              *range(2040, 2056), *range(2060, 2069)]
                model_errors.update({2010 + fault: model_errors[1500 + fault]
                                     for fault in range(16)})
                model_errors[2014] = "ERROR: first CSB reuse history mismatch"
                model_errors[1865] = "ERROR: original request binding/presentation mismatch"
                model_errors.update({
                    2000: "ERROR: LRC observation binding/layout/value mismatch",
                    2001: "ERROR: bounded context saved image mismatch",
                    2002: "ERROR: bounded context saved image mismatch",
                    **{case: "ERROR: second-frame completion token mismatch" for case in (2030, 2031)},
                    **{case: "ERROR: first CSB reuse history mismatch" for case in (2061, 2062, 2064)},
                    2063: "ERROR: CSB request/event sequence mismatch",
                    2065: "ERROR: bounded context replay final history mismatch",
                    2066: "ERROR: request event budget exceeded",
                    2067: "ERROR: request event wait timeout",
                    2068: "ERROR: request event wait timeout",
                })
            if twelve_requests:
                model_errors[2065] = "ERROR: original request binding/presentation mismatch"
                for group in range(3):
                    base = 3000 + 100 * group
                    scenarios += [*range(base, base + 3), *range(base + 10, base + 26),
                                  base + 30, base + 31, *range(base + 40, base + 56),
                                  *range(base + 60, base + 69)]
                    model_errors.update({base + 10 + fault: model_errors[1500 + fault]
                                         for fault in range(16)})
                    model_errors[base + 14] = "ERROR: first CSB reuse history mismatch"
                    model_errors.update({
                        base: "ERROR: LRC observation binding/layout/value mismatch",
                        base + 1: "ERROR: bounded context saved image mismatch",
                        base + 2: "ERROR: bounded context saved image mismatch",
                        **{base + k: "ERROR: second-frame completion token mismatch" for k in (30, 31)},
                        **{base + k: "ERROR: first CSB reuse history mismatch" for k in (61, 62, 64)},
                        base + 63: "ERROR: CSB request/event sequence mismatch",
                        base + 65: ("ERROR: bounded context replay final history mismatch" if group == 2
                                    else "ERROR: original request binding/presentation mismatch"),
                        base + 66: "ERROR: request event budget exceeded",
                        base + 67: "ERROR: request event wait timeout",
                        base + 68: "ERROR: request event wait timeout",
                    })
                scenarios += list(range(4000, 4008))
                model_errors.update({case: "ERROR: twelve-request payload layout/mapping changed"
                                     for case in range(4000, 4008)})
            if status_text:
                scenarios = [300, *range(1900, 1907)]
                if twelve_requests:
                    scenarios += list(range(1910, 1915))
                model_errors.update({
                    case: "ERROR: multi-triangle functional coverage failed"
                    for case in scenarios if case != 300
                })
            if preset == 2:
                scenarios = [300, 1900, 4100, 4101]
                model_errors.update({
                    300: "ERROR: original request binding/presentation mismatch",
                    4100: "ERROR: expected-stop gate accepted corrupt CPU record",
                    4101: "ERROR: multi-triangle functional coverage failed",
                })
            if api:
                scenarios += list(range(5100, 5109))
            runs = [(scenario, ()) for scenario in scenarios]
            if position_input:
                runs = [(300, values) for values in (
                    (0, 0, 0), (16, -16, 0), (-16, 16, 0), (16, 16, 0),
                    (-16, -16, 0), (1, -1, 1), (16, -16, 2))]
            for scenario, arguments in runs:
                with self.subTest(scenario=scenario, position=arguments):
                    result = subprocess.run([str(binary), str(scenario),
                                             *map(str, arguments)],
                                            capture_output=True, text=True, timeout=10)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    if position_input and arguments[-1] == 2:
                        self.assertIn("ERROR: multi-triangle functional coverage failed", result.stderr)
                        continue
                    if api and 5100 <= scenario <= 5108:
                        continue
                    if lrc and scenario in model_errors:
                        self.assertIn(model_errors[scenario], result.stderr)
                    if preset == 2:
                        self.assertEqual(result.stderr.count("CONTEXT_EXPECTED_STOP_DIAGNOSTIC_V1:"), 1)
                        self.assertEqual(result.stderr.count("CONTEXT_EXPECTED_STOP_INJECT_V1:"),
                                         int(scenario in (300, 4100)))
                        self.assertEqual(result.stderr.count("CONTEXT_EXPECTED_STOP_REJECTED_V1:"),
                                         int(scenario == 300))
                        self.assertNotIn("DIRECT_CONTEXT_TWELVE_REQUESTS_V1:", result.stderr)
                        self.assertNotIn("PASS: two separate GPU submissions;", result.stderr)
                        if scenario in (300, 4100):
                            for marker, count in (
                                    ("CONTEXT_TWELVE_SAVED_IMAGE_V1:", 8),
                                    ("CONTEXT_REPLAY_TAIL_ONLY_V1:", 6),
                                    ("CONTEXT_TWELVE_CSB_ARCHIVE_V1:", 6),
                                    ("CONTEXT_STATUS_TEXT_V1:", 9),
                                    ("CONTEXT_STATUS_READBACK_V1:", 17),
                                    ("SUBMIT: bounded twelve-request context replay;", 6)):
                                self.assertEqual(result.stderr.count(marker), count, marker)
                        continue
                    normal = (scenario in (300, 1770, 1860, 2060) or
                              2040 <= scenario < 2056 or 1840 <= scenario < 1856 or
                              1750 <= scenario < 1766 and (scenario - 1750) & 9 == 9)
                    if twelve_requests and (normal or 4000 <= scenario < 4008 or
                                            3000 <= scenario < 3300 and
                                            (scenario % 100 == 60 or 40 <= scenario % 100 < 56)):
                        for marker, count in (
                                ("CONTEXT_TWELVE_DIAGNOSTIC_V1:", 1),
                                ("CONTEXT_TWELVE_PREBUILT_V1:", 2),
                                ("CONTEXT_TWELVE_SAVED_IMAGE_V1:", 9),
                                ("CONTEXT_REPLAY_TAIL_ONLY_V1:", 9),
                                ("CONTEXT_TWELVE_CSB_ARCHIVE_V1:", 6),
                                ("CONTEXT_TWELVE_CSB_NEW_ID_V1:", 1),
                                ("CONTEXT_TWELVE_CSB_SAME_ID_V1:", 5),
                                ("SUBMIT: bounded twelve-request context replay;", 9),
                                ("HDMI: bounded twelve-request frame latched;", 10),
                                ("DIRECT_CONTEXT_TWELVE_REQUESTS_V1:", 1)):
                            self.assertEqual(result.stderr.count(marker), count, marker)
                        self.assertNotIn("DIRECT_CONTEXT_NINE_REQUESTS_V1:", result.stderr)
                        if status_text:
                            self.assertEqual(result.stderr.count("CONTEXT_STATUS_TEXT_V1:"), 12)
                            self.assertEqual(result.stderr.count("CONTEXT_STATUS_READBACK_V1:"), 24)
                    elif nine_requests and (scenario in (300, 1770, 1860, 2060) or
                                          2040 <= scenario < 2056 or 1840 <= scenario < 1856 or
                                          1750 <= scenario < 1766 and (scenario - 1750) & 9 == 9):
                        for marker, count in (
                                ("CONTEXT_NINE_DIAGNOSTIC_V1:", 1),
                                ("CONTEXT_NINE_PREBUILT_V1:", 2),
                                ("CONTEXT_NINE_SAVED_IMAGE_V1:", 6),
                                ("CONTEXT_REPLAY_TAIL_ONLY_V1:", 6),
                                ("CONTEXT_NINE_CSB_ARCHIVE_V1:", 3),
                                ("CONTEXT_NINE_CSB_NEW_ID_V1:", 1),
                                ("CONTEXT_NINE_CSB_SAME_ID_V1:", 2),
                                ("SUBMIT: bounded nine-request context replay;", 6),
                                ("HDMI: bounded nine-request frame latched;", 7),
                                ("DIRECT_CONTEXT_NINE_REQUESTS_V1:", 1)):
                            self.assertEqual(result.stderr.count(marker), count, marker)
                        self.assertNotIn("DIRECT_CONTEXT_EIGHT_REQUESTS_V1:", result.stderr)
                        if status_text:
                            self.assertEqual(result.stderr.count("CONTEXT_STATUS_TEXT_V1:"), 9)
                            self.assertEqual(result.stderr.count("CONTEXT_STATUS_READBACK_V1:"), 18)
                    elif eight_requests and (scenario in (300, 1770, 1860) or
                                           1840 <= scenario < 1856 or
                                           1750 <= scenario < 1766 and (scenario - 1750) & 9 == 9):
                        for marker, count in (
                                ("CONTEXT_EIGHT_DIAGNOSTIC_V1:", 1),
                                ("CONTEXT_EIGHT_PREBUILT_V1:", 2),
                                ("CONTEXT_EIGHT_SAVED_IMAGE_V1:", 5),
                                ("CONTEXT_REPLAY_TAIL_ONLY_V1:", 5),
                                ("CONTEXT_EIGHT_CSB_ARCHIVE_V1:", 2),
                                ("CONTEXT_EIGHT_CSB_NEW_ID_V1:", 1),
                                ("CONTEXT_EIGHT_CSB_SAME_ID_V1:", 1),
                                ("SUBMIT: bounded eight-request context replay;", 5),
                                ("HDMI: bounded eight-request frame latched;", 6),
                                ("DIRECT_CONTEXT_EIGHT_REQUESTS_V1:", 1)):
                            self.assertEqual(result.stderr.count(marker), count, marker)
                        self.assertNotIn("DIRECT_CONTEXT_SEVEN_REQUESTS_V1:", result.stderr)
                        if status_text:
                            self.assertEqual(result.stderr.count("CONTEXT_STATUS_TEXT_V1:"), 8)
                            self.assertEqual(result.stderr.count("CONTEXT_STATUS_READBACK_V1:"), 16)
                            self.assertNotIn("whole-run PASS;", result.stderr.replace(
                                "NOT whole-run PASS;", ""))
                    elif seven and (scenario in (300, 1770) or
                                  1750 <= scenario < 1766 and (scenario - 1750) & 9 == 9):
                        for marker, count in (
                                ("CONTEXT_SEVEN_DIAGNOSTIC_V1:", 1),
                                ("CONTEXT_SEVEN_PREBUILT_V1:", 2),
                                ("CONTEXT_SEVEN_SAVED_IMAGE_V1:", 4),
                                ("CONTEXT_REPLAY_TAIL_ONLY_V1:", 4),
                                ("CONTEXT_SEVEN_CSB_ARCHIVE_V1:", 1),
                                ("CONTEXT_SEVEN_CSB_REUSED_V1:", 1),
                                ("SUBMIT: bounded seven-request context replay;", 4),
                                ("HDMI: bounded seven-request frame latched;", 5),
                                ("DIRECT_CONTEXT_SEVEN_REQUESTS_V1:", 1)):
                            self.assertEqual(result.stderr.count(marker), count, marker)
                        self.assertNotIn("DIRECT_CONTEXT_SIX_REQUESTS_V1:", result.stderr)
                    elif six and scenario == 300:
                        self.assertEqual(result.stderr.count("CONTEXT_SIX_PREBUILT_V1:"), 2)
                        self.assertEqual(result.stderr.count("CONTEXT_SIX_SAVED_IMAGE_V1:"), 3)
                        self.assertEqual(result.stderr.count("CONTEXT_REPLAY_TAIL_ONLY_V1:"), 3)
                        self.assertEqual(result.stderr.count("DIRECT_CONTEXT_SIX_REQUESTS_V1:"), 1)
                        self.assertNotIn("DIRECT_CONTEXT_PAYLOAD_FOUR_REQUESTS_V1:", result.stderr)
                    elif payload and scenario == 300:
                        for marker in (
                                "CONTEXT_PAYLOAD_PREBUILT_V1:",
                                "CONTEXT2_SAVED_IMAGE_V1:",
                                "CONTEXT_REPLAY_TAIL_ONLY_V1:",
                                "SUBMIT: bounded prebuilt-payload context 2 replay, request/token 4;",
                                "DIRECT_CONTEXT_PAYLOAD_FOUR_REQUESTS_V1:"):
                            self.assertEqual(result.stderr.count(marker), 1)
                        self.assertNotIn("DIRECT_CONTEXT_REPLAY_FOUR_REQUESTS_V1:", result.stderr)

    def test_two_submit_executor_and_i386_compile(self):
        engine = (ROOT / "i915_gpu_engine.c").read_text()
        lifecycle = engine[engine.index("static int gpu_engine_lifecycle_guard("):
                           engine.index("static int gpu_engine_journal_ready(void)")]
        source = (HARNESS + engine_support() + lifecycle +
                  extract_function(engine, "static uint32_t gpu_engine_mocs_offset(") +
                  extract_function(engine, "int i915_gpu_engine_build_csb(") +
                  '\n#include "i915_tkernel_3d_lib.c"\n' + TRIANGLE_CHECKS + TWO_SUBMIT_CHECKS)
        cases = CASES[:CASES.index("    if (scenario >= 25")] + r'''
    memset(dma, 0xA5, 0x800000);
    regs[0xC000 / 4] = 1;
    regs[0x209C / 4] = 0x200;
    regs[0x2234 / 4] = 1;
    result = i915_tkernel_3d_execute_rcs_store_once();
    assert(!depth && guard && !triangle_passes);
    check_first_unchanged();
    if (scenario == 0 || scenario == 55) {
        assert(!result && submits == 2 && retained == 1 && !errors);
        assert(cube_passes == 1 && second_passes == 1 && two_submit_passes == 1);
#if GPU_TEST_3D_RCS_PRESENT
        assert(hdmi_starts == 1 && second_displays == 1 && hdmi_vblanks == 4);
        assert(clear_passes == 2 && clear_delays == 2 && clear_presents == 2);
#endif
    } else {
        assert(result != 0 && errors > 0 && !two_submit_passes);
        if ((scenario >= 77 && scenario <= 89) || scenario == 94 || scenario == 95)
            assert(submits == 2);
        else
            assert(submits <= 1);
        if (scenario >= 77 && scenario <= 83)
            assert(!second_passes && !second_displays);
        if (scenario == 89) assert(!second_passes && !second_displays);
        if (scenario >= 84 && scenario <= 87) assert(second_passes == 1);
    }
    if (submits) {
        assert(gpu_engine_reset_recovery && retained == 1);
        assert(guard(I915_GPU_LIFECYCLE_SHUTDOWN) != 0);
    }
    previous_writes = writes;
    assert(i915_tkernel_3d_execute_rcs_store_once() != 0 && writes == previous_writes && !depth);
    assert(munmap(dma, 0x800000) == 0);
    assert(munmap(directory, 12288) == 0);
    assert(munmap(alias, 0x800000) == 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-two-submits-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source + "#ifndef COMPILE_I386\n" + cases + "\n#endif\n")
            options = ["-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                       "-DGPU_TEST_3D_RCS_TRIANGLE=1", "-DGPU_TEST_3D_RCS_CUBE=1",
                       "-DGPU_TEST_3D_RCS_CUBE_COLORS=1", "-DGPU_TEST_3D_RCS_CUBE_TWO_SUBMITS=1",
                       "-ffunction-sections", "-fdata-sections", "-I", str(ROOT)]
            for present in (False, True):
                mode = options + (["-DGPU_TEST_3D_RCS_PRESENT=1"] if present else [])
                subprocess.run(["cc", *mode, str(cfile), "-Wl,--gc-sections",
                                "-o", str(binary)], check=True)
                scenarios = [0, 1, 2, 6, 8, 9, 10, *range(34, 41), 42, 43,
                             *range(51, 56), 73, 74, 75, 76, *range(77, 84),
                             *range(89, 96)]
                if present:
                    scenarios += [*range(59, 63), 65, 66, 67, *range(84, 89)]
                for scenario in scenarios:
                    with self.subTest(present=present, scenario=scenario):
                        subprocess.run([str(binary), str(scenario)], check=True, timeout=10)
                subprocess.run(["cc", *mode, "-m32", "-ffreestanding",
                                "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                                "-c", str(cfile), "-o", str(path / "test.o")], check=True)

    def test_rotation_executor_and_i386_compile(self):
        self.check_rotation_executor(hires=False)

    def test_high_resolution_rotation_executor_and_i386_compile(self):
        self.check_rotation_executor(hires=True)

    def check_rotation_executor(self, hires):
        engine = (ROOT / "i915_gpu_engine.c").read_text()
        lifecycle = engine[engine.index("static int gpu_engine_lifecycle_guard("):
                           engine.index("static int gpu_engine_journal_ready(void)")]
        source = (HARNESS + engine_support() + lifecycle +
                  extract_function(engine, "static uint32_t gpu_engine_mocs_offset(") +
                  extract_function(engine, "int i915_gpu_engine_build_csb(") +
                  '\n#include "i915_tkernel_3d_lib.c"\n' + ROTATION_CHECKS)
        cases = CASES[:CASES.index("    if (scenario >= 25")] + r'''
    memset(dma, 0xA5, 0x800000);
    regs[0xC000 / 4] = 1;
    regs[0x209C / 4] = 0x200;
    regs[0x2234 / 4] = 1;
    result = i915_tkernel_3d_execute_rcs_store_once();
    assert(!depth && guard && !cube_passes && !triangle_passes);
    if (scenario == 0 || scenario == 55 || scenario == 69) {
        assert(!result && submits == 1 && retained == 1 && rotation_passes == 1 && !errors);
#if GPU_TEST_3D_CUBE_ROTATE_HIRES
        assert(compared == 524288 && !mismatches &&
            captured_vertices == 144 && capture_bytes == 2304);
#else
        assert(compared == 32768 && !mismatches && captured_vertices == 144 && capture_bytes == 2304);
#endif
        assert(!tk3d_triangle.batch.execution_permitted && tk3d_triangle.batch.missing_dependencies == 0x3F);
#if GPU_TEST_3D_RCS_PRESENT
        assert(playback_delays == 40 && playback_presents == 39 && clear_presents == 1);
        assert(hdmi_starts == 1 && hdmi_vblanks == 41 && clear_passes == 1);
#else
        assert(!playback_delays && !playback_presents && !clear_presents && !hdmi_starts);
#endif
    } else {
        assert(result != 0 && errors > 0 && !clear_passes);
        if ((scenario >= 59 && scenario <= 67) || scenario == 70 || scenario == 71 || scenario == 72)
            assert(rotation_passes == 1 && submits == 1);
        else
            assert(!rotation_passes && !hdmi_starts);
        if (scenario == 42 || scenario == 43) assert(mismatches == 1);
        if (scenario >= 51 && scenario <= 54) {
#if GPU_TEST_3D_CUBE_ROTATE_HIRES
            assert(!mismatches && compared == 524288);
#else
            assert(!mismatches && compared == 32768);
#endif
        }
        if (scenario == 68) assert(mismatches > 0);
    }
    if (submits) {
        assert(gpu_engine_reset_recovery && retained == 1);
        assert(guard(I915_GPU_LIFECYCLE_SHUTDOWN) != 0);
    }
    previous_writes = writes;
    assert(i915_tkernel_3d_execute_rcs_store_once() != 0 && writes == previous_writes && !depth);
    assert(munmap(dma, 0x800000) == 0);
    assert(munmap(directory, 12288) == 0);
    assert(munmap(alias, 0x800000) == 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-rotation-execution-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source + "#ifndef COMPILE_I386\n" + cases + "\n#endif\n")
            options = ["-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                       "-DGPU_TEST_3D_RCS_TRIANGLE=1", "-DGPU_TEST_3D_RCS_CUBE=1",
                       "-DGPU_TEST_3D_RCS_CUBE_COLORS=1", "-DGPU_TEST_3D_RCS_CUBE_ROTATE=1",
                       "-ffunction-sections", "-fdata-sections", "-I", str(ROOT)]
            if hires:
                options.append("-DGPU_TEST_3D_CUBE_ROTATE_HIRES=1")
            for present in (False, True):
                mode = options + (["-DGPU_TEST_3D_RCS_PRESENT=1"] if present else [])
                subprocess.run(["cc", *mode, str(cfile), "-Wl,--gc-sections",
                                "-o", str(binary)], check=True)
                scenarios = [0, 1, 2, 6, 8, 9, 10, *range(34, 41), 42, 43,
                             *range(51, 56), 68]
                if present:
                    scenarios += [*range(59, 63), 65, 66, 67, 69, 70, 71, 72]
                for scenario in scenarios:
                    with self.subTest(present=present, scenario=scenario):
                        subprocess.run([str(binary), str(scenario)], check=True, timeout=10)
                subprocess.run(["cc", *mode, "-m32", "-ffreestanding",
                                "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                                "-c", str(cfile), "-o", str(path / "test.o")], check=True)

            if hires:
                subprocess.run(
                    ["cc", *options, "-DGPU_TEST_3D_RCS_PRESENT=1",
                     "-DGPU_TEST_3D_ROTATE_PLAYBACK_MS=600000",
                     "-m32", "-ffreestanding", "-Wframe-larger-than=1024",
                     "-DCOMPILE_I386", "-c", str(cfile),
                     "-o", str(path / "longrun.o")], check=True)

    def test_cube_executor_and_i386_compile(self):
        self.check_cube_executor(False)

    def test_colored_cube_executor_and_i386_compile(self):
        self.check_cube_executor(True)

    def test_high_resolution_cube_executor_and_i386_compile(self):
        self.check_cube_executor(True, hires=True)

    def check_cube_executor(self, colored, hires=False):
        engine = (ROOT / "i915_gpu_engine.c").read_text()
        lifecycle = engine[engine.index("static int gpu_engine_lifecycle_guard("):
                           engine.index("static int gpu_engine_journal_ready(void)")]
        source = (HARNESS + engine_support() + lifecycle +
                  extract_function(engine, "static uint32_t gpu_engine_mocs_offset(") +
                  extract_function(engine, "int i915_gpu_engine_build_csb(") +
                  '\n#include "i915_tkernel_3d_lib.c"\n' + TRIANGLE_CHECKS)
        cases = CASES[:CASES.index("    if (scenario >= 25")] + r'''
    memset(dma, 0xA5, 0x800000);
    regs[0xC000 / 4] = 1;
    regs[0x209C / 4] = 0x200;
    regs[0x2234 / 4] = 1;
    result = i915_tkernel_3d_execute_rcs_store_once();
    assert(!depth && guard && !triangle_passes);
    if (scenario == 0 || scenario == 49 || scenario == 55) {
        assert(!result && cube_passes == 1 && submits == 1 && retained == 1);
        assert(compared == TEST_TARGET_PIXELS && covered == TEST_TARGET_PIXELS * 3 / 16 &&
            !mismatches);
        assert(capture_bytes == 288 && !cube_capture_result && !errors);
        assert(!tk3d_triangle.batch.execution_permitted);
        assert(tk3d_triangle.batch.missing_dependencies == 0x3F);
#if GPU_TEST_3D_RCS_PRESENT
#if GPU_TEST_3D_CUBE_HIRES
        assert(hdmi_starts == 1 && hdmi_vblanks == 1 && !hdmi_held &&
            !clear_delays && !clear_presents && !clear_passes);
#else
        assert(hdmi_starts == 1 && hdmi_vblanks == 2 && hdmi_held == 1);
        assert(clear_delays == 1 && clear_presents == 1 && clear_passes == 1);
#endif
#endif
    } else {
        assert(result != 0 && errors > 0);
        if (scenario >= 65) {
            assert(cube_passes == 1 && !mismatches && !clear_passes && clear_delays == 1);
            assert(hdmi_held == 1 && clear_presents == (scenario == 65 ? 0U : 1U));
            assert(hdmi_vblanks == (scenario == 67 ? 2U : 1U));
        } else if (scenario >= 59 && scenario <= 62) {
            assert(cube_passes == 1 && !mismatches && !hdmi_held);
        } else {
            assert(!cube_passes && !hdmi_starts && !hdmi_vblanks);
        }
        if (scenario >= 51 && scenario <= 54) {
            assert(compared == TEST_TARGET_PIXELS && !mismatches && cube_capture_result);
        }
        if (scenario == 42 || scenario == 57) assert(mismatches == 1);
        if (scenario == 43 || scenario == 56) assert(mismatches == TEST_TARGET_PIXELS * 3 / 16);
        if (scenario == 58) assert(mismatches == 769);
        if (scenario == 63 || scenario == 64) assert(mismatches == 512);
    }
#if GPU_TEST_3D_RCS_CUBE_COLORS && !GPU_TEST_3D_CUBE_HIRES
    if (scenario == 0) {
        static uint32_t pixels[4096];
        struct i915_tkernel_3d_test_result checked;
        unsigned i, counts[4] = {0, 0, 0, 0};
        for (i = 0; i < 4096; i++) {
            pixels[i] = mock_cube_pixel(i % 64, i / 64);
            counts[pixels[i] == 0xFFFF0000 ? 0 : pixels[i] == 0xFF00FF00 ? 1 :
                pixels[i] == 0xFF0000FF ? 2 : 3]++;
        }
        assert(counts[0] == 256 && counts[1] == 256 && counts[2] == 256 && counts[3] == 3328);
        assert(i915_tkernel_3d_test_verify_cube_faces(pixels, sizeof(pixels), 256, &checked) == 0);
        for (i = 0; i < 4096; i++) {
            pixels[i] ^= 0x01000001;
            assert(i915_tkernel_3d_test_verify_cube_faces(pixels, sizeof(pixels), 256, &checked) == -8);
            assert(checked.compared_pixels == 4096 && checked.mismatched_pixels == 1);
            assert(checked.first_x == i % 64 && checked.first_y == i / 64);
            pixels[i] ^= 0x01000001;
        }
    }
#endif
    if (submits) {
        assert(retained == 1 && gpu_engine_reset_recovery);
        assert(guard(I915_GPU_LIFECYCLE_INIT) != 0);
        assert(guard(I915_GPU_LIFECYCLE_SHUTDOWN) != 0);
    }
    previous_writes = writes;
    assert(i915_tkernel_3d_execute_rcs_store_once() != 0);
    assert(writes == previous_writes && depth == 0);
    assert(munmap(dma, 0x800000) == 0);
    assert(munmap(directory, 12288) == 0);
    assert(munmap(alias, 0x800000) == 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-cube-execution-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source + "#ifndef COMPILE_I386\n" + cases + "\n#endif\n")
            options = ["-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                       "-DGPU_TEST_3D_RCS_TRIANGLE=1", "-DGPU_TEST_3D_RCS_CUBE=1",
                       "-ffunction-sections", "-fdata-sections", "-I", str(ROOT)]
            if colored:
                options.append("-DGPU_TEST_3D_RCS_CUBE_COLORS=1")
            if hires:
                options.append("-DGPU_TEST_3D_CUBE_HIRES=1")
            for present in ((True,) if hires else (False, True)):
                mode = options + (["-DGPU_TEST_3D_RCS_PRESENT=1"] if present else [])
                subprocess.run(["cc", *mode, str(cfile), "-Wl,--gc-sections",
                                "-o", str(binary)], check=True)
                scenarios = [*range(12), *range(34, 41),
                             *range(42, 63 if present else 59)]
                if colored:
                    scenarios += [63, 64]
                if present:
                    scenarios += [65, 66, 67]
                if hires:
                    scenarios = [0, 42, 43, *range(51, 56), *range(59, 63)]
                for scenario in scenarios:
                    with self.subTest(present=present, scenario=scenario):
                        subprocess.run([str(binary), str(scenario)], check=True, timeout=10)
                subprocess.run(["cc", *mode, "-m32", "-ffreestanding",
                                "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                                "-c", str(cfile), "-o", str(path / "test.o")], check=True)

    def test_embedded_shader_hashes(self):
        source = (ROOT / "i915_tkernel_3d_shaders.h").read_text()
        for stage, digest in (
            ("vs", "0d834e4d6ad04bb3e74705115932edc38a1f674b2031dbd82e1e825f9e730d91"),
            ("ps", "011c241ae249cd53796f944c46824d0b3f8d0659980353ef7eb5f8cbad2de389"),
        ):
            words = re.search(rf"tk3d_triangle_{stage}\[\] = \{{(.*?)\}};", source, re.S)[1]
            binary = b"".join(struct.pack("<I", int(word, 16))
                              for word in re.findall(r"0x([0-9A-F]+)U", words))
            self.assertEqual(hashlib.sha256(binary).hexdigest(), digest)
            self.assertEqual(len(binary), 80 if stage == "vs" else 112)
        recipe = ROOT.parent / "etkernel-launch.bb"
        if recipe.exists():
            self.assertIn("file://i915_tkernel_3d_shaders.h", recipe.read_text())

    def test_runtime_msaa2_verified_present_executor(self):
        engine = (ROOT / "i915_gpu_engine.c").read_text()
        lifecycle = engine[engine.index("static int gpu_engine_lifecycle_guard("):
                           engine.index("static int gpu_engine_journal_ready(void)")]
        source = (HARNESS + engine_support() + lifecycle +
                  extract_function(engine, "static uint32_t gpu_engine_mocs_offset(") +
                  extract_function(engine, "int i915_gpu_engine_build_csb(") +
                  '\n#include "i915_tkernel_3d_lib.c"\n')
        entry = extract_function((ROOT / "acrn_gpu_direct_test.c").read_text(),
                                 "int acrn_gpu_3d_rcs_store_entry(")
        fixture = re.search(
            r"const struct i915_tkernel_3d_triangle_input triangle = \{\{.*?\}\};",
            entry, re.DOTALL)
        self.assertIsNotNone(fixture)
        emulator = ("\n#ifndef COMPILE_I386\nstatic " +
                    fixture.group(0).replace(" triangle =", " fixture =") +
                    "\n#endif\n") + r'''
static void emulate_triangle(uint32_t *batch, uint64_t pml4) {
    uint32_t i, x, y, n, full = 0U, half = 0U;
    uint32_t *completion = dma_pointer(ppgtt_address(pml4,
        tk3d_triangle.completion.completion_address));
    uint32_t *target = dma_pointer(ppgtt_address(pml4,
        tk3d_msaa2.surface.resolve_address));
    uint32_t *capture = dma_pointer(ppgtt_address(pml4,
        tk3d_triangle.sync.scratch_address + TK3D_VS_CAPTURE_OFFSET));
    uint32_t *capture_offset = dma_pointer(ppgtt_address(pml4,
        tk3d_triangle.sync.scratch_address + TK3D_VS_CAPTURE_COUNTER));
    uint32_t *vertices = dma_pointer(ppgtt_address(pml4,
        tk3d_msaa2.request.virtual_base + tk3d_triangle.vertex.offset));
    uint32_t vb = tk3d_triangle.plan.spans[17].destination_dword + 8U + 50U;
    uint32_t draw = tk3d_triangle.plan.spans[19].destination_dword + 9U + 50U;
    assert(!memcmp(batch, tk3d_msaa2.batch, sizeof(tk3d_msaa2.batch)));
    assert(batch[vb + 4U] == 192U && batch[draw + 2U] == 3U);
    n = draw + 7U + 12U + 5U + 4U + 5U + 2U + 6U + 23U;
    assert(batch[n] == 0x7B000005U && batch[n + 2U] == 3U &&
        batch[n + 3U] == 3U);
    assert(!memcmp(tk3d_triangle.graphics.words[0], tk3d_vertex_color_vs,
        sizeof(tk3d_vertex_color_vs)));
    assert(!memcmp(&tk3d_triangle.graphics.words[0][tk3d_triangle.layout.ps_ksp[0] / 4U],
        tk3d_vertex_color_ps, sizeof(tk3d_vertex_color_ps)));
    assert(!memcmp(&tk3d_triangle.graphics.words[0][tk3d_msaa2.shaders.vs_ksp / 4U],
        tk3d_msaa2_resolve_vs, sizeof(tk3d_msaa2_resolve_vs)));
    assert(!memcmp(&tk3d_triangle.graphics.words[0][tk3d_msaa2.shaders.ps_ksp[0] / 4U],
        tk3d_msaa2_resolve_ps, sizeof(tk3d_msaa2_resolve_ps)));
    assert(tk3d_msaa2.surface.source_offset + tk3d_msaa2.surface.source_bytes <=
        tk3d_msaa2.surface.resolve_offset);
    assert(!memcmp(vertices, tk3d_runtime_triangle_vertex_words, 96U));
#if !defined(COMPILE_I386) && \
    GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT
    assert(fixture.vertices[0].rgb8 == 0x0000DBU &&
        fixture.vertices[1].rgb8 == 0x0000DBU &&
        fixture.vertices[2].rgb8 == 0x0000DBU);
#endif
#if !defined(COMPILE_I386) && \
    GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V17
    assert(fixture.vertices[0].x_q16_16 == (1254U << 10) &&
        fixture.vertices[0].y_q16_16 == (1250U << 10) &&
        fixture.vertices[0].rgb8 == 0U &&
        fixture.vertices[1].x_q16_16 == (2784U << 10) &&
        fixture.vertices[1].y_q16_16 == (1250U << 10) &&
        fixture.vertices[1].rgb8 == 0x0000FFU &&
        fixture.vertices[2].x_q16_16 == (1254U << 10) &&
        fixture.vertices[2].y_q16_16 == (2780U << 10) &&
        fixture.vertices[2].rgb8 == 0U);
#elif !defined(COMPILE_I386) && \
    GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V16
    assert(fixture.vertices[0].x_q16_16 == (1250U << 10) &&
        fixture.vertices[0].y_q16_16 == (1250U << 10) &&
        fixture.vertices[0].rgb8 == 0U &&
        fixture.vertices[1].x_q16_16 == (2780U << 10) &&
        fixture.vertices[1].y_q16_16 == (1250U << 10) &&
        fixture.vertices[1].rgb8 == 0x0000FFU &&
        fixture.vertices[2].x_q16_16 == (1250U << 10) &&
        fixture.vertices[2].y_q16_16 == (2780U << 10) &&
        fixture.vertices[2].rgb8 == 0U);
#elif !defined(COMPILE_I386) && \
    GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN_VERTEX1
    assert(fixture.vertices[0].x_q16_16 == (2205U << 10) &&
        fixture.vertices[0].y_q16_16 == (2362U << 10) &&
        fixture.vertices[0].rgb8 == 0U &&
        fixture.vertices[1].x_q16_16 == (2605U << 10) &&
        fixture.vertices[1].y_q16_16 == (2248U << 10) &&
        fixture.vertices[1].rgb8 == 0x0000DBU &&
        fixture.vertices[2].x_q16_16 == (2107U << 10) &&
        fixture.vertices[2].y_q16_16 == (2819U << 10) &&
        fixture.vertices[2].rgb8 == 0U);
#elif !defined(COMPILE_I386) && \
    GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN
    assert(fixture.vertices[0].x_q16_16 == (3029U << 10) &&
        fixture.vertices[0].y_q16_16 == (911U << 10) &&
        fixture.vertices[0].rgb8 == 0x0000DBU &&
        fixture.vertices[1].x_q16_16 == (3445U << 10) &&
        fixture.vertices[1].y_q16_16 == (1012U << 10) &&
        fixture.vertices[1].rgb8 == 0U &&
        fixture.vertices[2].x_q16_16 == (2953U << 10) &&
        fixture.vertices[2].y_q16_16 == (1306U << 10) &&
        fixture.vertices[2].rgb8 == 0U);
#endif
#if !defined(COMPILE_I386) && \
    GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0
    assert(fixture.vertices[0].rgb8 == 0x0000DBU &&
        fixture.vertices[1].rgb8 == 0U &&
        fixture.vertices[2].rgb8 == 0U);
#endif
#if !GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR
    assert(vertices[24] == 0xBF800000U && vertices[25] == 0xBF800000U);
    assert(vertices[32] == 0x40400000U && vertices[33] == 0xBF800000U);
    assert(vertices[40] == 0xBF800000U && vertices[41] == 0x40400000U);
#endif
    assert(*completion == 0 && completion[1] == 0);
    for (i = 0U; i < 512U * 512U; i++) {
        uint32_t expected = 0xFF111010U;
        x = i % 512U;
        y = i / 512U;
#if GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL
        {
            uint32_t sample, hits = 0U;
            for (sample = 0U; sample < 2U; sample++) {
                int64_t px = (int64_t)x * 8 + (sample ? 6 : 2);
                int64_t py = (int64_t)y * 8 + (sample ? 6 : 2);
#if GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V16
                int64_t e0 = -1530 * (py - 1250) - 1530 * (px - 2780);
                int64_t e1 = 1530 * (px - 1250);
                int64_t e2 = 1530 * (py - 1250);
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V17
                int64_t e0 = -1530 * (py - 1250) - 1530 * (px - 2784);
                int64_t e1 = 1530 * (px - 1254);
                int64_t e2 = 1530 * (py - 1250);
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN_VERTEX1
                int64_t e0 = -498 * (py - 2248) - 571 * (px - 2605);
                int64_t e1 = 98 * (py - 2819) + 457 * (px - 2107);
                int64_t e2 = 400 * (py - 2362) + 114 * (px - 2205);
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN
                int64_t e0 = -492 * (py - 1012) - 294 * (px - 3445);
                int64_t e1 = 76 * (py - 1306) + 395 * (px - 2953);
                int64_t e2 = 416 * (py - 911) - 101 * (px - 3029);
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED || \
    GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_FLAT
                int64_t e0 = 2532 * (py - 583) - 446 * (px - 518);
                int64_t e1 = -1789 * (py - 1029) - 2204 * (px - 3050);
                int64_t e2 = -743 * (py - 3233) + 2650 * (px - 1261);
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_X
                int64_t e0 = 2532 * (py - 579) - 446 * (px - 518);
                int64_t e1 = -1789 * (py - 1025) - 2204 * (px - 3050);
                int64_t e2 = -743 * (py - 3229) + 2650 * (px - 1261);
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y || \
    GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_ONLY || \
    GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0 || \
    GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1 || \
    GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT
                int64_t e0 = 2532 * (py - 583) - 446 * (px - 514);
                int64_t e1 = -1789 * (py - 1029) - 2204 * (px - 3046);
                int64_t e2 = -743 * (py - 3233) + 2650 * (px - 1257);
#else
                int64_t e0 = 2532 * (py - 579) - 446 * (px - 514);
                int64_t e1 = -1789 * (py - 1025) - 2204 * (px - 3046);
                int64_t e2 = -743 * (py - 3229) + 2650 * (px - 1257);
#endif
#if GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V16 || \
    GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V17 || \
    GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN_VERTEX1
                if (e0 > 0 && e1 >= 0 && e2 >= 0)
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN
                if (e0 > 0 && e1 >= 0 && e2 > 0)
#else
                if (e0 > 0 && e1 > 0 && e2 >= 0)
#endif
                    hits++;
            }
            if (hits == 2U) {
                full++;
#if !GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR
                expected = 0xFFFD2020U;
#endif
            } else if (hits == 1U) {
                half++;
#if !GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR
                expected = 0xFF871818U;
#endif
            }
#if GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR
            if (hits != 0U)
                expected = tk3d_vertex_color_test_pixel(x, y);
#endif
        }
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME_REVERSED
        if (x < 448U && y < 448U && x + y >= 768U) {
            uint32_t red = 2U * (447U - x) + 1U;
            uint32_t green = 2U * (447U - y) + 2U;
            uint32_t blue = 32U;
            if (x + y == 768U) {
                assert((red & 1U) == 1U && (green & 1U) == 0U);
                half++;
                red = (red + 17U) / 2U;
                green = (green + 16U) / 2U;
                blue = 24U;
            } else
                full++;
            expected = 0xFF000000U | (red << 16) | (green << 8) | blue;
        }
#else
        if (x >= 64U && y >= 64U && x + y <= 254U) {
            uint32_t red = 2U * (x - 64U) + 1U;
            if (x + y == 254U) {
                half++;
                expected = 0xFF001818U | (((red + 17U) / 2U) << 16);
            } else {
                full++;
                expected = 0xFF002020U | (red << 16);
            }
        }
#endif
        assert(target[i] == 0xFF111010U);
        target[i] = expected;
    }
#if GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL
#if GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V16
    assert(full == 18336U && half == 192U);
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V17
    assert(full == 18145U && half == 382U);
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN_VERTEX1
    assert(full == 1276U && half == 131U);
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN
    assert(full == 1296U && half == 95U);
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED || \
    GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_FLAT
    assert(full == 49583U && half == 497U);
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_X
    assert(full == 49584U && half == 495U);
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y || \
    GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_ONLY || \
    GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0 || \
GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1 || \
GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT
    assert(full == 49581U && half == 501U);
#else
    assert(full == 49581U && half == 501U);
#endif
    if (scenario == 42) target[150U * 512U + 150U] ^= 0x00010000U;
    if (scenario == 44) {
        uint32_t changed = 0U;
        for (i = 0U; i < 512U * 512U && changed < 40U; i++) {
            if (target[i] != 0xFF111010U) {
                target[i] ^= 1U;
                changed++;
            }
        }
        assert(changed == 40U);
    }
#else
    assert(full == 8001U && half == 127U);
#if GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME_REVERSED
    if (scenario == 42) target[447U * 512U + 321U] ^= 0x00010000U;
#else
    if (scenario == 42) target[64U * 512U + 190U] ^= 0x00010000U;
#endif
#endif
    for (i = 0U; i < 24U; i++) capture[i] = vertices[i];
    if (scenario == 51) capture[4] ^= 1U;
    *capture_offset = 96U;
    *completion = 1U;
}
'''
        cases = CASES[:CASES.index("    if (scenario >= 25")] + r'''
    memset(dma, 0xA5, 0x800000);
    regs[0xC000 / 4] = 1;
    regs[0x209C / 4] = 0x200;
    regs[0x2234 / 4] = 1;
#if GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME_REVERSED || \
    GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED
    assert(tk3d_runtime_triangle_edge(&fixture.vertices[0], &fixture.vertices[1],
        fixture.vertices[2].x_q16_16, fixture.vertices[2].y_q16_16) < 0);
#else
    assert(tk3d_runtime_triangle_edge(&fixture.vertices[0], &fixture.vertices[1],
        fixture.vertices[2].x_q16_16, fixture.vertices[2].y_q16_16) > 0);
#endif
    if (scenario == 1000) {
        struct i915_tkernel_3d_triangle_input bad = fixture;
        bad.vertices[0].x_q16_16++;
        assert(i915_tkernel_3d_draw_rcs_triangle_once(&bad) != 0);
        bad = fixture;
        bad.vertices[2] = bad.vertices[1];
        assert(i915_tkernel_3d_draw_rcs_triangle_once(&bad) != 0);
        bad = fixture;
        bad.vertices[0].rgb8 |= 0x01000000U;
        assert(i915_tkernel_3d_draw_rcs_triangle_once(&bad) != 0);
        bad = fixture;
        bad.vertices[0].x_q16_16 = 65U << 16;
        assert(i915_tkernel_3d_draw_rcs_triangle_once(&bad) != 0);
        bad = fixture;
        bad.vertices[0].x_q16_16 = 0U;
        bad.vertices[0].y_q16_16 = 0U;
        bad.vertices[1].x_q16_16 = 32U;
        bad.vertices[1].y_q16_16 = 0U;
        bad.vertices[2].x_q16_16 = 0U;
        bad.vertices[2].y_q16_16 = 32U;
        assert(i915_tkernel_3d_draw_rcs_triangle_once(&bad) != 0);
        assert(!writes && !submits && !tk3d_runtime_triangle_attempted);
        errors = 0;
    }
    result = i915_tkernel_3d_draw_rcs_triangle_once(&fixture);
    assert(depth == 0 && submits == 1 && retained == 1 && counter_after == 6);
    if (scenario == 0 || scenario == 1000) {
        assert(result == 0 && triangle_passes == 1 && !mismatches && !errors);
        assert(captured_vertices == 3 && capture_bytes == 96 && !capture_guards);
#if GPU_TEST_3D_RCS_TRIANGLE_MSAA2_BLACK
        assert(hdmi_starts == 1 && hdmi_vblanks == 2 && hdmi_held == 1);
        assert(clear_delays == 1 && clear_presents == 1 && clear_passes == 1);
#else
        assert(hdmi_starts == 1 && hdmi_vblanks == 1 && hdmi_held == 1);
#endif
    } else {
        assert(result != 0 && errors > 0);
        if (scenario == 42 || scenario == 44 || scenario == 51) {
            assert(result == I915_TKERNEL_3D_ERR_MISMATCH && !triangle_passes);
            assert(mismatches == (scenario == 42 ? 1U : scenario == 44 ? 40U : 0U));
            if (scenario == 44) {
                assert(msaa2_mismatch_positions == 40U);
                assert(msaa2_mismatch_details_logged == 40U);
            }
            assert(!hdmi_starts && !hdmi_vblanks && !hdmi_held);
        }
#if GPU_TEST_3D_RCS_TRIANGLE_MSAA2_BLACK
        else if (scenario == 65 || scenario == 66 || scenario == 67) {
            assert(triangle_passes == 1 && !mismatches && hdmi_held == 1);
            assert(clear_delays == 1 && clear_presents == 1);
            assert(hdmi_vblanks == (scenario == 66 ? 1U : 2U));
            assert(clear_passes == (scenario == 65 ? 1U : 0U));
        }
#endif
        else {
            assert(triangle_passes == 1 && !mismatches && !hdmi_held);
            assert(hdmi_starts == (scenario <= 60 ? 1U : 0U));
            assert(hdmi_vblanks == (scenario == 60 ? 1U : 0U));
        }
    }
    previous_writes = writes;
    assert(i915_tkernel_3d_draw_rcs_triangle_once(&fixture) != 0);
    assert(writes == previous_writes && depth == 0);
    assert(munmap(dma, 0x800000) == 0);
    assert(munmap(directory, 12288) == 0);
    assert(munmap(alias, 0x800000) == 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-runtime-msaa2-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source + emulator + "\n#ifndef COMPILE_I386\n" +
                             cases + "\n#endif\n")
            for mode in ("GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME",
                         "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME_REVERSED",
                         "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_BLACK",
                         "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL",
                         "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR",
                         "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED",
                         "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED",
                         "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_X",
                         "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y",
                         "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_ONLY",
                         "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0",
                         "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1",
                         "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT",
                         "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN",
                         "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN_VERTEX1",
                         "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V16",
                         "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V17",
                         "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_FLAT"):
                options = ["-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                           f"-D{mode}=1", "-ffunction-sections", "-fdata-sections",
                           "-I", str(ROOT)]
                subprocess.run(["cc", *options, str(cfile), "-Wl,--gc-sections",
                                "-o", str(binary)], check=True)
                scenarios = [0, 42, 51, 59, 60, 61, 62, 1000]
                if mode in ("GPU_TEST_3D_RCS_TRIANGLE_MSAA2_BLACK",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_X",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_ONLY",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN_VERTEX1",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V16",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V17",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_FLAT"):
                    scenarios += [65, 66, 67]
                if mode in ("GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN_VERTEX1",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V16",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V17"):
                    scenarios += [44]
                for scenario in scenarios:
                    with self.subTest(mode=mode, scenario=scenario):
                        subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
                subprocess.run(["cc", *options, "-m32", "-ffreestanding",
                                "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                                "-c", str(cfile), "-o", str(path / "test.o")], check=True)

    def test_msaa2_blue_basis_quantization_margins(self):
        from fractions import Fraction

        def edge(a, b, x, y):
            return (b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])

        def measure(vertices, color_code, basis_vertex):
            area = edge(vertices[0], vertices[1], *vertices[2])
            orientation = 1 if area > 0 else -1
            denominator = abs(area)
            coverage = 0
            min_half_code_distance = Fraction(1, 2)
            edge_vertices = ((vertices[1], vertices[2]),
                             (vertices[2], vertices[0]),
                             (vertices[0], vertices[1]))
            for y in range(512):
                for x in range(512):
                    hits = 0
                    for sx, sy in ((2, 2), (6, 6)):
                        inside = True
                        for a, b in edge_vertices:
                            value = orientation * edge(a, b, x * 8 + sx, y * 8 + sy)
                            dx = (b[0] - a[0]) * orientation
                            dy = (b[1] - a[1]) * orientation
                            top_left = dy < 0 or (dy == 0 and dx > 0)
                            if value < 0 or (value == 0 and not top_left):
                                inside = False
                                break
                        hits += inside
                    if not hits:
                        continue
                    coverage += 1
                    a, b = edge_vertices[basis_vertex]
                    weight = orientation * edge(a, b, x * 8 + 4, y * 8 + 4)
                    value = Fraction(color_code * weight, denominator)
                    fraction = value - value.numerator // value.denominator
                    min_half_code_distance = min(
                        min_half_code_distance, abs(fraction - Fraction(1, 2)))
            return coverage, min_half_code_distance

        cases = (
            ("V11 vertex-1", ((514, 583), (3046, 1029), (1257, 3233)),
             1, 50082, Fraction(8318, 3189211), Fraction(25, 10000)),
            ("V13 vertex-0", ((514, 583), (3046, 1029), (1257, 3233)),
             0, 50082, Fraction(72, 3189211), Fraction(1, 100000)),
            ("V14 tie-margin", ((3029, 911), (3445, 1012), (2953, 1306)),
             0, 1391, Fraction(1876, 14333), Fraction(1, 10)),
            ("V15 vertex-1 tie-margin", ((2205, 2362), (2605, 2248), (2107, 2819)),
             1, 1407, Fraction(14903, 171628), Fraction(1, 20)),
            ("V16 visible vertex-1", ((1250, 1250), (2780, 1250), (1250, 2780)),
             1, 18528, Fraction(1, 6), Fraction(1, 10), 255),
            ("V17 shifted high-visibility vertex-1",
             ((1254, 1250), (2784, 1250), (1254, 2780)),
             1, 18527, Fraction(1, 6), Fraction(1, 10), 255),
        )
        for case in cases:
            label, vertices, basis_vertex, expected_coverage, expected_margin, threshold = case[:6]
            color_code = case[6] if len(case) == 7 else 219
            with self.subTest(fixture=label):
                coverage, margin = measure(vertices, color_code, basis_vertex)
                self.assertEqual(coverage, expected_coverage)
                self.assertEqual(margin, expected_margin)
                self.assertGreater(margin, threshold)

    def test_msaa2_v17_moves_v16_resolve_midpoint(self):
        from fractions import Fraction

        def edge(a, b, x, y):
            return (b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])

        def round_even(numerator, denominator):
            value, remainder = divmod(numerator, denominator)
            return value + (2 * remainder > denominator or
                            (2 * remainder == denominator and value & 1))

        def inspect(vertices, x, y):
            area = edge(vertices[0], vertices[1], *vertices[2])
            samples = ((x * 8 + 2, y * 8 + 2), (x * 8 + 6, y * 8 + 6))
            hits = 0
            for px, py in samples:
                e0 = edge(vertices[1], vertices[2], px, py)
                e1 = edge(vertices[2], vertices[0], px, py)
                e2 = edge(vertices[0], vertices[1], px, py)
                if e0 > 0 and e1 >= 0 and e2 >= 0:
                    hits += 1
            center_weight = edge(vertices[2], vertices[0], x * 8 + 4, y * 8 + 4)
            blue = round_even(255 * center_weight, area)
            return hits, blue, (blue + 16) // 2

        v16 = ((1250, 1250), (2780, 1250), (1250, 2780))
        v17 = ((1254, 1250), (2784, 1250), (1254, 2780))
        old_hits, old_blue, old_resolved = inspect(v16, 335, 168)
        new_hits, new_blue, new_resolved = inspect(v17, 335, 168)

        self.assertEqual(old_hits, 1)
        self.assertEqual((old_blue, old_resolved), (239, 127))
        self.assertEqual((old_blue + 16) % 2, 1)
        self.assertEqual(new_hits, 1)
        self.assertEqual((new_blue, new_resolved), (238, 127))
        self.assertEqual((new_blue + 16) % 2, 0)

    def test_msaa2_verified_present_executor(self):
        engine = (ROOT / "i915_gpu_engine.c").read_text()
        lifecycle = engine[engine.index("static int gpu_engine_lifecycle_guard("):
                           engine.index("static int gpu_engine_journal_ready(void)")]
        source = (HARNESS + engine_support() + lifecycle +
                  extract_function(engine, "static uint32_t gpu_engine_mocs_offset(") +
                  extract_function(engine, "int i915_gpu_engine_build_csb(") +
                  '\n#include "i915_tkernel_3d_lib.c"\n')
        emulator = r'''
static void emulate_triangle(uint32_t *batch, uint64_t pml4) {
    uint32_t i, x, y;
    uint32_t *completion = dma_pointer(ppgtt_address(pml4,
        tk3d_triangle.completion.completion_address));
    uint32_t *target = dma_pointer(ppgtt_address(pml4,
        tk3d_msaa2.surface.resolve_address));
    uint32_t *capture = dma_pointer(ppgtt_address(pml4,
        tk3d_triangle.sync.scratch_address + TK3D_VS_CAPTURE_OFFSET));
    uint32_t *capture_offset = dma_pointer(ppgtt_address(pml4,
        tk3d_triangle.sync.scratch_address + TK3D_VS_CAPTURE_COUNTER));
    uint32_t *vertices = dma_pointer(ppgtt_address(pml4,
        tk3d_msaa2.request.virtual_base + tk3d_triangle.vertex.offset));
    assert(!memcmp(batch, tk3d_msaa2.batch, sizeof(tk3d_msaa2.batch)));
    assert((uintptr_t)target == 0x40000000U + tk3d_msaa2.surface.resolve_offset);
    assert(*completion == 0 && completion[1] == 0);
    for (i = 0U; i < 512U * 512U; i++) {
        uint32_t qx, qy, hits;
        x = i % 512U;
        y = i / 512U;
        qx = x * 4U;
        qy = y * 4U;
        hits = (qx + 3U >= 256U && qy + 3U >= 256U && qx + qy + 6U < 2048U) +
            (qx + 1U >= 256U && qy + 1U >= 256U && qx + qy + 2U < 2048U);
        assert(target[i] == 0xFF111010U);
        target[i] = hits == 2U ? 0xFFFF0000U :
            hits == 1U ? 0xFF880808U : 0xFF111010U;
    }
    if (scenario == 42) target[64U * 512U + 447U] = 0xFF870808U;
    for (i = 0U; i < 12U; i++) capture[i] = vertices[i];
    if (scenario == 51) capture[3] = 0U;
    *capture_offset = 48U;
    *completion = 1U;
}
'''
        cases = CASES[:CASES.index("    if (scenario >= 25")] + r'''
    memset(dma, 0xA5, 0x800000);
    regs[0xC000 / 4] = 1;
    regs[0x209C / 4] = 0x200;
    regs[0x2234 / 4] = 1;
    result = i915_tkernel_3d_execute_rcs_store_once();
    assert(depth == 0 && submits == 1 && retained == 1 && counter_after == 6);
    if (scenario == 0) {
        assert(result == 0 && triangle_passes == 1 && !mismatches && !errors);
        assert(captured_vertices == 3 && capture_bytes == 48 && !capture_guards);
#if GPU_TEST_3D_RCS_TRIANGLE_MSAA2_PRESENT
        assert(hdmi_starts == 1 && hdmi_vblanks == 1 && hdmi_held == 1);
#else
        assert(!hdmi_starts && !hdmi_vblanks && !hdmi_held);
#endif
    } else {
        assert(result != 0 && errors > 0);
        if (scenario == 42 || scenario == 51) {
            assert(result == I915_TKERNEL_3D_ERR_MISMATCH && !triangle_passes);
            assert(mismatches == (scenario == 42 ? 1U : 0U));
            assert(!hdmi_starts && !hdmi_vblanks && !hdmi_held);
        } else {
            assert(triangle_passes == 1 && !mismatches && !hdmi_held);
            assert(hdmi_starts == (scenario <= 60 ? 1U : 0U));
            assert(hdmi_vblanks == (scenario == 60 ? 1U : 0U));
        }
    }
    previous_writes = writes;
    assert(i915_tkernel_3d_execute_rcs_store_once() != 0);
    assert(writes == previous_writes && depth == 0);
    assert(munmap(dma, 0x800000) == 0);
    assert(munmap(directory, 12288) == 0);
    assert(munmap(alias, 0x800000) == 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-msaa2-present-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source + emulator + "\n#ifndef COMPILE_I386\n" +
                             cases + "\n#endif\n")
            for present in (False, True):
                flag = ("GPU_TEST_3D_RCS_TRIANGLE_MSAA2_PRESENT" if present else
                        "GPU_TEST_3D_RCS_TRIANGLE_MSAA2")
                options = ["-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                           f"-D{flag}=1", "-ffunction-sections",
                           "-fdata-sections", "-I", str(ROOT)]
                subprocess.run(["cc", *options, str(cfile), "-Wl,--gc-sections",
                                "-o", str(binary)], check=True)
                for scenario in ((0, 42, 51, 59, 60, 61, 62) if present else
                                 (0, 42, 51)):
                    with self.subTest(present=present, scenario=scenario):
                        subprocess.run([str(binary), str(scenario)], check=True, timeout=10)
                subprocess.run(["cc", *options, "-m32", "-ffreestanding",
                                "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                                "-c", str(cfile), "-o", str(path / "test.o")], check=True)

    def test_camera_full_ring_selector_guards(self):
        source = '#include "i915_tkernel_3d_config.h"\n'
        cases = [
            (["-DGPU_TEST_3D_RCS_CAMERA_FULL_RING=1",
              "-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX=1"], True),
            (["-DGPU_TEST_3D_RCS_CAMERA_FULL_RING=1"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FULL_RING=1",
              "-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX=0"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FULL_RING=2"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_REARM_PROBE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FULL_RING=1",
              "-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX=1"], True),
            (["-DGPU_TEST_3D_RCS_CAMERA_REARM_PROBE=1"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_REARM_PROBE=2"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_REARM_PROBE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FULL_RING=1",
              "-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX=1"], True),
            (["-DGPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE=1"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE=2"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_STREAM_API=1"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_STREAM_API=2"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_STREAM_PROBE=1"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_STREAM_PROBE=2"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE=1"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE=2"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_STREAM_API=1",
              "-DGPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_REARM_PROBE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FULL_RING=1",
              "-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX=1"], True),
            (["-DGPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_STREAM_API=1",
              "-DGPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_REARM_PROBE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FULL_RING=1",
              "-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX=1"], True),
            (["-DGPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_STREAM_PROBE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_STREAM_API=1",
              "-DGPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_REARM_PROBE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FULL_RING=1",
              "-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX=1"], False),
        ]
        frame_base = ["-DGPU_TEST_3D_RCS_CAMERA_STREAM_API=1",
                      "-DGPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE=1",
                      "-DGPU_TEST_3D_RCS_CAMERA_REARM_PROBE=1",
                      "-DGPU_TEST_3D_RCS_CAMERA_FULL_RING=1",
                      "-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX=1"]
        single_submit_base = frame_base + [
            "-DGPU_TEST_3D_RCS_CAMERA_FRAME_API=1",
            "-DGPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED=1",
            "-DGPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT=1",
            "-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES=1",
            "-DGPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES=1",
            "-DGPU_TEST_3D_RCS_CAMERA_MESH_DEMO=1"]
        cases.extend([
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_API=1"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_API=2"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_PROBE=1"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_PROBE=2"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED=1"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED=2"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT_PROBE=1"], True),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT_PROBE=2"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1"], True),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=2"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=2"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION=1"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION=2"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_TIMING=1"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_TIMING=2"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_TSC_ANCHORS=1"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_TSC_ANCHORS=2"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MODEL_DRAW=1"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MODEL_DRAW=2"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1"], True),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION=1"], True),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MODEL_DRAW=1"], True),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_TIMING=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MODEL_DRAW=1"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_TIMING=1"], True),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_TIMING=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_TSC_ANCHORS=1"], True),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE=1"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT_PROBE=1"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE=1"], True),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_PROBE=1"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT=0"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE=1"], True),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE=2"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT_PROBE=0"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT_PROBE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_API=0"], False),
            (frame_base + ["-DGPU_TEST_3D_RCS_CAMERA_FRAME_API=1"], True),
            (frame_base + ["-DGPU_TEST_3D_RCS_CAMERA_FRAME_API=1",
                           "-DGPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED=1"], True),
            (frame_base + ["-DGPU_TEST_3D_RCS_CAMERA_FRAME_API=1",
                           "-DGPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED=1",
                           "-DGPU_TEST_3D_RCS_CAMERA_BATCH_PROBE=1"], False),
            (frame_base + ["-DGPU_TEST_3D_RCS_CAMERA_FRAME_API=1",
                           "-DGPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED=1",
                           "-DGPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT=1"], True),
            (single_submit_base, True),
            (frame_base + ["-DGPU_TEST_3D_RCS_CAMERA_FRAME_API=1",
                           "-DGPU_TEST_3D_RCS_CAMERA_FRAME_PROBE=1"], True),
            (frame_base + ["-DGPU_TEST_3D_RCS_CAMERA_FRAME_API=1",
                           "-DGPU_TEST_3D_RCS_CAMERA_STREAM_PROBE=1"], False),
            (frame_base + ["-DGPU_TEST_3D_RCS_CAMERA_FRAME_API=1",
                           "-DGPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE=1"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_BATCH_PROBE=1"], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_BATCH_PROBE=2"], False),
            (frame_base + ["-DGPU_TEST_3D_RCS_CAMERA_FRAME_API=1",
                           "-DGPU_TEST_3D_RCS_CAMERA_BATCH_PROBE=1"], True),
            (frame_base + ["-DGPU_TEST_3D_RCS_CAMERA_FRAME_API=1",
                           "-DGPU_TEST_3D_RCS_CAMERA_FRAME_PROBE=1",
                           "-DGPU_TEST_3D_RCS_CAMERA_BATCH_PROBE=1"], False),
        ])
        for options, valid in cases:
            with self.subTest(options=options):
                result = subprocess.run(
                    ["cc", "-E", "-x", "c", "-I", str(ROOT), *options, "-"],
                    input=source, text=True, stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE)
                self.assertEqual(result.returncode == 0, valid, result.stderr)

    def test_camera_application_example_conflict_diagnostics(self):
        source = '#include "i915_tkernel_3d_config.h"\n'
        cases = [
            ([], "requires GPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1"),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE=1"],
             "excludes GPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE=1"),
        ]
        for options, message in cases:
            with self.subTest(message=message):
                result = subprocess.run(
                    ["cc", "-E", "-x", "c", "-I", str(ROOT),
                     "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1", *options, "-"],
                    input=source, text=True, stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)

    def test_pose_profile_selectors(self):
        source = r'''
#include "i915_tkernel_3d_config.h"
#if !GPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION || \
    !GPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE || \
    !GPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION || \
    !GPU_TEST_3D_RCS_CAMERA_FRAME_APP_MODEL_DRAW || \
    !GPU_TEST_3D_DMA_PFE_OBSERVE || !GPU_TEST_3D_DMA_CPU_PAGE_OBSERVE || \
    !GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT || \
    GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TIMING || \
    GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TSC_ANCHORS || \
    GPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE
#error "unexpected pose profile"
#endif
'''
        profile = "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE=1"
        axes_profile = "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE=2"
        scale_profile = "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE=3"
        required = ("GPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION",
                    "GPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE",
                    "GPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION",
                    "GPU_TEST_3D_RCS_CAMERA_FRAME_APP_MODEL_DRAW",
                    "GPU_TEST_3D_DMA_PFE_OBSERVE",
                    "GPU_TEST_3D_DMA_CPU_PAGE_OBSERVE")
        cases = [([profile], True), ([axes_profile], True), ([scale_profile], True),
                 (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE=4"], False)]
        for selected in (profile, axes_profile, scale_profile):
            cases += [([selected, f"-D{name}=0"], False) for name in required]
            cases += [([selected, "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_TIMING=1"], False),
                      ([selected, "-DGPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE=1"], False)]
        for options, valid in cases:
            with self.subTest(options=options):
                result = subprocess.run(
                    ["cc", "-E", "-x", "c", "-I", str(ROOT), *options, "-"],
                    input=source, text=True, stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE)
                self.assertEqual(result.returncode == 0, valid, result.stderr)

    def test_camera_stream_entry(self):
        entry = extract_function((ROOT / "acrn_gpu_direct_test.c").read_text(),
                                 "void acrn_gpu_direct_test_main(")
        source = r'''
#include <assert.h>
#include "i915_tkernel_3d_config.h"
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION && \
    (!GPU_TEST_3D_RCS_CAMERA_FRAME_API || !GPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED || \
     !GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT || GPU_TEST_3D_RCS_CAMERA_FRAME_PROBE)
#error "application profile must select single-submit without automatic frame probes"
#endif
static int initializations, messages, application_messages, fail;
static void cst_puts(const char *s) {
    if (strstr(s, "CAMERA_STREAM_API_V1") || strstr(s, "initialization failed"))
        messages++;
    if (strstr(s, "CAMERA_FRAME_APPLICATION_V1: single-submit profile"))
        application_messages++;
}
static void i915_gpu_drv_set_log(void (*log)(const char *)) { assert(log == cst_puts); }
static int i915_gpu_drv_init(void) { initializations++; return fail ? -1 : 0; }
#if GPU_TEST_3D_RCS_CAMERA_STREAM_PROBE || GPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE || GPU_TEST_3D_RCS_CAMERA_FRAME_PROBE || GPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE || GPU_TEST_3D_RCS_CAMERA_BATCH_PROBE
static int probes;
#if GPU_TEST_3D_RCS_CAMERA_BATCH_PROBE
static int tk3d_camera_batch_probe(void) { probes++; return 0; }
#elif GPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE
static int acrn_gpu_camera_frame_sample(void) { probes++; return 0; }
#elif GPU_TEST_3D_RCS_CAMERA_FRAME_PROBE
static int acrn_gpu_camera_frame_probe(void) { probes++; return 0; }
#elif GPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE
static int tk3d_camera_depth_accumulation_probe(void) { probes++; return 0; }
#else
static int acrn_gpu_camera_stream_probe(void) { probes++; return 0; }
#endif
#endif
''' + entry + r'''
int main(void) {
    acrn_gpu_direct_test_main();
    assert(application_messages == GPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION);
#if GPU_TEST_3D_RCS_CAMERA_STREAM_PROBE || GPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE || GPU_TEST_3D_RCS_CAMERA_FRAME_PROBE || GPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE || GPU_TEST_3D_RCS_CAMERA_BATCH_PROBE
    assert(initializations == 1 && messages == 0 && probes == 1);
#else
    assert(initializations == 1 && messages == 1);
#endif
    fail = 1;
    acrn_gpu_direct_test_main();
    assert(application_messages == GPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION);
#if GPU_TEST_3D_RCS_CAMERA_STREAM_PROBE || GPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE || GPU_TEST_3D_RCS_CAMERA_FRAME_PROBE || GPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE || GPU_TEST_3D_RCS_CAMERA_BATCH_PROBE
    assert(initializations == 2 && messages == 1 && probes == 1);
#else
    assert(initializations == 2 && messages == 2);
#endif
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-camera-stream-entry-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            options = ["-std=gnu89", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT),
                       "-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX=1",
                       "-DGPU_TEST_3D_RCS_CAMERA_FULL_RING=1",
                       "-DGPU_TEST_3D_RCS_CAMERA_REARM_PROBE=1",
                       "-DGPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE=1",
                       "-DGPU_TEST_3D_RCS_CAMERA_STREAM_API=1"]
            for stream_probe, depth_probe, frame_api, frame_probe, batch_probe in (
                    (0, 0, 0, 0, 0), (1, 0, 0, 0, 0), (0, 1, 0, 0, 0),
                    (0, 0, 1, 0, 0), (0, 0, 1, 1, 0), (0, 0, 1, 0, 1)):
                subprocess.run(["cc", *options,
                                f"-DGPU_TEST_3D_RCS_CAMERA_STREAM_PROBE={stream_probe}",
                                f"-DGPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE={depth_probe}",
                                f"-DGPU_TEST_3D_RCS_CAMERA_FRAME_API={frame_api}",
                                f"-DGPU_TEST_3D_RCS_CAMERA_FRAME_PROBE={frame_probe}",
                                f"-DGPU_TEST_3D_RCS_CAMERA_BATCH_PROBE={batch_probe}",
                                str(cfile), "-o", str(binary)], check=True)
                subprocess.run([str(binary)], check=True)
            subprocess.run(["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT), "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
                            str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
            subprocess.run(["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT), "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
                            "-DGPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE=1",
                            str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
            subprocess.run(["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT),
                            "-DGPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE=1",
                            str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_frame_transform_constructors(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        functions = (
            extract_function(source, "int i915_tkernel_3d_transform_make_translation(") +
            extract_function(source, "int i915_tkernel_3d_transform_make_rotation(") +
            extract_function(source, "int i915_tkernel_3d_transform_make_scale(") +
            extract_function(source, "static int tk3d_transform_vertex(") +
            extract_function(source, "static int tk3d_transform_vertices_chain(") +
            extract_function(source, "int i915_tkernel_3d_transform_vertices(") +
            extract_function(source, "int i915_tkernel_3d_transform_model_view_vertices("))
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "i915_tkernel_3d_frame.h"
#include "i915_gpu_engine.h"
static unsigned errors;
static void gpu_log(const char *text) { assert(text); errors++; }
'''
        cases = r'''
int main(void) {
    struct i915_tkernel_3d_transform matrix, saved, view;
    struct i915_tkernel_3d_camera_vertex input = {2, 3, 5, 0x123456U};
    struct i915_tkernel_3d_camera_vertex output, saved_output;
    assert(i915_tkernel_3d_transform_make_translation(&matrix, 10, -20, 30) == 0);
    assert(i915_tkernel_3d_transform_vertices(&matrix, &input, &output, 1) == 0);
    assert(output.x == 12 && output.y == -17 && output.z == 35 &&
           output.rgb8 == input.rgb8);
    assert(i915_tkernel_3d_transform_make_scale(&matrix, 98304, 32768, -65536) == 0);
    assert(i915_tkernel_3d_transform_vertices(&matrix, &input, &output, 1) == 0);
    assert(output.x == 3 && output.y == 1 && output.z == -5 &&
           output.rgb8 == input.rgb8);
    assert(i915_tkernel_3d_transform_make_scale(&matrix, 0, 0, 0) == 0);
    assert(i915_tkernel_3d_transform_vertices(&matrix, &input, &output, 1) == 0);
    assert(output.x == 0 && output.y == 0 && output.z == 0);
    assert(i915_tkernel_3d_transform_make_scale(&matrix, INT32_MIN, 65536, 65536) == 0);
    input.x = 1000000;
    saved_output = output;
    assert(i915_tkernel_3d_transform_vertices(&matrix, &input, &output, 1) ==
           I915_GPU_ENGINE_ERR_PARAM);
    assert(!memcmp(&output, &saved_output, sizeof(output)));
    input.x = 2;
    assert(i915_tkernel_3d_transform_make_rotation(
        &matrix, I915_TKERNEL_3D_AXIS_X, 0, 65536) == 0);
    assert(i915_tkernel_3d_transform_vertices(&matrix, &input, &output, 1) == 0);
    assert(output.x == 2 && output.y == -5 && output.z == 3);
    assert(i915_tkernel_3d_transform_make_rotation(
        &matrix, I915_TKERNEL_3D_AXIS_Y, 0, 65536) == 0);
    assert(i915_tkernel_3d_transform_vertices(&matrix, &input, &output, 1) == 0);
    assert(output.x == 5 && output.y == 3 && output.z == -2);
    assert(i915_tkernel_3d_transform_make_translation(&view, 0, 0, 256) == 0);
    assert(i915_tkernel_3d_transform_model_view_vertices(
        &matrix, &view, &input, &output, 1) == 0);
    assert(output.x == 5 && output.y == 3 && output.z == 254);
    assert(i915_tkernel_3d_transform_make_rotation(
        &matrix, I915_TKERNEL_3D_AXIS_Z, 0, -65536) == 0);
    assert(i915_tkernel_3d_transform_vertices(&matrix, &input, &output, 1) == 0);
    assert(output.x == 3 && output.y == -2 && output.z == 5);
    assert(i915_tkernel_3d_transform_make_rotation(
        &matrix, I915_TKERNEL_3D_AXIS_Z, 32768, 0) == 0);
    assert(i915_tkernel_3d_transform_vertices(&matrix, &input, &output, 1) == 0);
    assert(output.x == 1 && output.y == 1 && output.z == 5);
    saved = matrix;
    assert(i915_tkernel_3d_transform_make_rotation(
        &matrix, (enum i915_tkernel_3d_axis)3, 0, 65536) == I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_transform_make_rotation(
        &matrix, (enum i915_tkernel_3d_axis)-1, 0, 65536) == I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_transform_make_rotation(
        &matrix, I915_TKERNEL_3D_AXIS_X, 65537, 0) == I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_transform_make_rotation(
        &matrix, I915_TKERNEL_3D_AXIS_X, 0, INT32_MIN) == I915_GPU_ENGINE_ERR_PARAM);
    assert(!memcmp(&matrix, &saved, sizeof(matrix)));
    assert(i915_tkernel_3d_transform_make_translation(NULL, 0, 0, 0) ==
           I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_transform_make_scale(NULL, 65536, 65536, 65536) ==
           I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_transform_make_rotation(
        (struct i915_tkernel_3d_transform *)((uintptr_t)&matrix + 1U),
        I915_TKERNEL_3D_AXIS_X, 65536, 0) == I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_transform_make_translation(
        (struct i915_tkernel_3d_transform *)(UINTPTR_MAX & ~(uintptr_t)3U), 0, 0, 0) ==
        I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_transform_make_scale(
        (struct i915_tkernel_3d_transform *)((uintptr_t)&matrix + 1U),
        65536, 65536, 65536) == I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_transform_make_scale(
        (struct i915_tkernel_3d_transform *)(UINTPTR_MAX & ~(uintptr_t)3U),
        65536, 65536, 65536) == I915_GPU_ENGINE_ERR_PARAM);
    assert(!memcmp(&matrix, &saved, sizeof(matrix)) && errors == 11U);
    assert(i915_tkernel_3d_transform_make_translation(
        &matrix, INT32_MIN, INT32_MAX, 0) == 0);
    assert(matrix.translate[0] == INT32_MIN && matrix.translate[1] == INT32_MAX);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-frame-constructors-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness + functions + cases)
            subprocess.run(["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT),
                            "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
                            str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
            cfile.write_text('''#include <stddef.h>
#include <stdint.h>
#include "i915_tkernel_3d_frame.h"
#include "i915_gpu_engine.h"
extern void gpu_log(const char *text);
''' + functions)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            "-m32", "-ffreestanding", "-I", str(ROOT),
                            "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
                            "-c", str(cfile), "-o", str(path / "constructors.o")],
                           check=True)

    def test_frame_cpu_transform(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        functions = (extract_function(source, "static int tk3d_transform_vertex(") +
                     extract_function(source, "static int tk3d_transform_vertices_chain(") +
                     extract_function(source, "int i915_tkernel_3d_transform_vertices(") +
                     extract_function(source, "int i915_tkernel_3d_transform_model_view_vertices("))
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "i915_tkernel_3d_frame.h"
#include "i915_gpu_engine.h"
static unsigned errors;
static void gpu_log(const char *text) { assert(text); errors++; }
'''
        cases = r'''
int main(void) {
    struct i915_tkernel_3d_transform rotate = {
        {{0, -65536, 0}, {65536, 0, 0}, {0, 0, 65536}}, {10, -20, 30}
    };
    struct i915_tkernel_3d_transform half = {
        {{32768, 0, 0}, {0, 65536, 0}, {0, 0, 65536}}, {0, 0, 0}
    };
    struct i915_tkernel_3d_transform huge = {
        {{INT32_MAX, INT32_MAX, INT32_MAX}, {0, 65536, 0}, {0, 0, 65536}},
        {INT32_MAX, 0, 0}
    };
    struct i915_tkernel_3d_transform mixed = {
        {{32768, 32768, 0}, {-65536, 0, 65536}, {INT32_MIN, INT32_MAX, 0}},
        {4, -5, 0}
    };
    struct i915_tkernel_3d_transform identity = {
        {{65536, 0, 0}, {0, 65536, 0}, {0, 0, 65536}}, {0, 0, 0}
    };
    struct i915_tkernel_3d_camera_vertex input[2] = {
        {2, 3, 200, 0x112233U}, {-3, 7, 250, 0x445566U}
    };
    struct i915_tkernel_3d_camera_vertex output[2], saved[2];
    union {
        struct i915_tkernel_3d_transform transform;
        struct i915_tkernel_3d_camera_vertex vertices[3];
    } overlap;
    static struct i915_tkernel_3d_camera_vertex many[65536];
    many[65535].x = -1000000;
    many[65535].y = 1000000;
    many[65535].rgb8 = 0xabcdefU;
    assert(i915_tkernel_3d_transform_vertices(&identity, many, many, 65536U) == 0);
    assert(many[65535].x == -1000000 && many[65535].y == 1000000 &&
           many[65535].rgb8 == 0xabcdefU);
    assert(i915_tkernel_3d_transform_vertices(&rotate, input, output, 2U) == 0);
    assert(output[0].x == 7 && output[0].y == -18 && output[0].z == 230 &&
           output[0].rgb8 == 0x112233U);
    assert(output[1].x == 3 && output[1].y == -23 && output[1].z == 280 &&
           output[1].rgb8 == 0x445566U);
    assert(i915_tkernel_3d_transform_vertices(&rotate, input, input, 2U) == 0);
    assert(!memcmp(input, output, sizeof(input)));
    assert(i915_tkernel_3d_transform_vertices(&half, &input[1], &output[1], 1U) == 0);
    assert(output[1].x == 1 && output[1].y == -23 && output[1].z == 280);
    input[1].x = -3;
    assert(i915_tkernel_3d_transform_vertices(&half, &input[1], &output[1], 1U) == 0);
    assert(output[1].x == -1);
    input[1].x = -3; input[1].y = -3; input[1].z = 250;
    assert(i915_tkernel_3d_transform_vertices(&mixed, &input[1], &output[1], 1U) == 0);
    assert(output[1].x == 1 && output[1].y == 248 && output[1].z == 0);
    memcpy(saved, output, sizeof(output));
    input[1].x = 1000001;
    memcpy(many, input, sizeof(input));
    assert(i915_tkernel_3d_transform_vertices(&half, input, output, 2U) ==
           I915_GPU_ENGINE_ERR_PARAM);
    assert(!memcmp(saved, output, sizeof(output)));
    assert(i915_tkernel_3d_transform_vertices(&half, input, input, 2U) ==
           I915_GPU_ENGINE_ERR_PARAM);
    assert(!memcmp(many, input, sizeof(input)));
    input[1].x = 1000000;
    assert(i915_tkernel_3d_transform_vertices(&huge, input, output, 2U) ==
           I915_GPU_ENGINE_ERR_PARAM);
    assert(!memcmp(saved, output, sizeof(output)));
    assert(i915_tkernel_3d_transform_vertices(&half, input, input + 1, 2U) ==
           I915_GPU_ENGINE_ERR_PARAM);
    overlap.transform = half;
    assert(i915_tkernel_3d_transform_vertices(&overlap.transform, input,
           overlap.vertices, 2U) == I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_transform_vertices(&half, NULL, output, 1U) ==
           I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_transform_vertices(&half,
           (const struct i915_tkernel_3d_camera_vertex *)((uintptr_t)input + 1U),
           output, 1U) == I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_transform_vertices(&half, input, output, 0U) ==
           I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_transform_vertices(&half, input, output, 65537U) ==
           I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_transform_vertices(&half,
           (const struct i915_tkernel_3d_camera_vertex *)(UINTPTR_MAX & ~(uintptr_t)3U),
           output, 1U) == I915_GPU_ENGINE_ERR_PARAM);
    assert(errors == 10U);
    {
        struct i915_tkernel_3d_transform view = {
            {{131072, 0, 0}, {0, 65536, 0}, {0, 0, 65536}}, {0, 1, 0}
        };
        struct i915_tkernel_3d_camera_vertex original[2] = {
            {-3, 5, 200, 0x112233U}, {5, -4, 300, 0x445566U}
        };
        struct i915_tkernel_3d_camera_vertex intermediate[2], expected[2], actual[2];
        assert(i915_tkernel_3d_transform_vertices(&half, original, intermediate, 2U) == 0);
        assert(i915_tkernel_3d_transform_vertices(&view, intermediate, expected, 2U) == 0);
        assert(i915_tkernel_3d_transform_model_view_vertices(
            &half, &view, original, actual, 2U) == 0);
        assert(!memcmp(expected, actual, sizeof(actual)));
        assert(actual[0].x == -2 && actual[1].x == 4 &&
               actual[0].rgb8 == 0x112233U);
        assert(i915_tkernel_3d_transform_model_view_vertices(
            &rotate, &view, original, actual, 1U) == 0);
        assert(actual[0].x == 10 && actual[0].y == -22 && actual[0].z == 230);
        memcpy(actual, original, sizeof(actual));
        assert(i915_tkernel_3d_transform_model_view_vertices(
            &half, &view, actual, actual, 2U) == 0);
        assert(!memcmp(expected, actual, sizeof(actual)));
        memcpy(saved, actual, sizeof(actual));
        original[1].x = 1000000;
        view.translate[0] = 1;
        assert(i915_tkernel_3d_transform_model_view_vertices(
            &half, &view, original, actual, 2U) == I915_GPU_ENGINE_ERR_PARAM);
        assert(!memcmp(saved, actual, sizeof(actual)));
        memcpy(intermediate, original, sizeof(original));
        assert(i915_tkernel_3d_transform_model_view_vertices(
            &half, &view, original, original, 2U) == I915_GPU_ENGINE_ERR_PARAM);
        assert(!memcmp(intermediate, original, sizeof(original)));
        original[1].x = 1000001;
        assert(i915_tkernel_3d_transform_model_view_vertices(
            &identity, &half, original, actual, 2U) == I915_GPU_ENGINE_ERR_PARAM);
        assert(!memcmp(saved, actual, sizeof(actual)));
        original[1].x = 5;
        overlap.transform = view;
        assert(i915_tkernel_3d_transform_model_view_vertices(
            &half, &overlap.transform, original, overlap.vertices, 2U) ==
            I915_GPU_ENGINE_ERR_PARAM);
        assert(!memcmp(&overlap.transform, &view, sizeof(view)));
        assert(i915_tkernel_3d_transform_model_view_vertices(
            &half, NULL, original, actual, 2U) == I915_GPU_ENGINE_ERR_PARAM);
        assert(i915_tkernel_3d_transform_model_view_vertices(
            &half, (const struct i915_tkernel_3d_transform *)((uintptr_t)&view + 1U),
            original, actual, 2U) == I915_GPU_ENGINE_ERR_PARAM);
        assert(i915_tkernel_3d_transform_model_view_vertices(
            &half, (const struct i915_tkernel_3d_transform *)(UINTPTR_MAX & ~(uintptr_t)3U),
            original, actual, 2U) == I915_GPU_ENGINE_ERR_PARAM);
        assert(!memcmp(saved, actual, sizeof(actual)));
    }
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-frame-transform-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness + functions + cases)
            subprocess.run(["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT),
                            "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
                            str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
            cfile.write_text('''#include <stddef.h>
#include <stdint.h>
#include "i915_tkernel_3d_frame.h"
#include "i915_gpu_engine.h"
extern void gpu_log(const char *text);
''' + functions)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            "-m32", "-ffreestanding", "-I", str(ROOT),
                            "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
                            "-c", str(cfile), "-o", str(path / "transform.o")],
                           check=True)

    def test_frame_public_header_is_standalone_and_compatible(self):
        body = r'''
int render(const struct i915_tkernel_3d_camera_vertex *vertices,
           const uint16_t *indices) {
    int result = i915_tkernel_3d_camera_frame_session_begin();
    if (!result) result = i915_tkernel_3d_camera_frame_begin();
    if (!result) result = i915_tkernel_3d_camera_frame_draw(
        vertices, 3U, indices, 3U, 256U, 96U);
    if (!result) result = i915_tkernel_3d_camera_frame_end();
    if (!result) result = i915_tkernel_3d_camera_frame_session_end();
    return result;
}
int transform(const struct i915_tkernel_3d_transform *matrix,
              const struct i915_tkernel_3d_camera_vertex *input,
              struct i915_tkernel_3d_camera_vertex *output) {
    return i915_tkernel_3d_transform_vertices(matrix, input, output, 3U);
}
int model_view(const struct i915_tkernel_3d_transform *model,
               const struct i915_tkernel_3d_transform *view,
               const struct i915_tkernel_3d_camera_vertex *input,
               struct i915_tkernel_3d_camera_vertex *output) {
    return i915_tkernel_3d_transform_model_view_vertices(model, view, input, output, 3U);
}
int draw_model(const struct i915_tkernel_3d_transform *model,
               const struct i915_tkernel_3d_transform *view,
               const struct i915_tkernel_3d_camera_vertex *input,
               struct i915_tkernel_3d_camera_vertex *scratch,
               const uint16_t *indices) {
    return i915_tkernel_3d_camera_frame_draw_model(
        model, view, input, 3U, scratch, 3U, indices, 3U, 256U, 96U);
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-frame-header-") as temp:
            path = pathlib.Path(temp)
            for name in ("i915_tkernel_3d_frame.h", "i915_tkernel_3d_config.h"):
                shutil.copyfile(ROOT / name, path / name)
            options = ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                       "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1"]
            cfile = path / "test.c"
            cfile.write_text('#include "i915_tkernel_3d_frame.h"\n' + body)
            for arch in ([], ["-m32", "-ffreestanding"]):
                subprocess.run([*options, *arch, "-I", str(path), "-c",
                                str(cfile), "-o", str(path / "test.o")], check=True)
            for headers in (
                '#include "i915_tkernel_3d_frame.h"\n#include "i915_tkernel_3d_lib.h"\n',
                '#include "i915_tkernel_3d_lib.h"\n#include "i915_tkernel_3d_frame.h"\n',
            ):
                cfile.write_text(headers + body)
                subprocess.run([*options, "-I", str(ROOT), "-I", str(path), "-c",
                                str(cfile), "-o", str(path / "test.o")], check=True)

    def test_separate_camera_application(self):
        engine = (ROOT / "i915_gpu_engine.c").read_text()
        lifecycle = engine[engine.index("static int gpu_engine_lifecycle_guard("):
                           engine.index("static int gpu_engine_journal_ready(void)")]
        source = (HARNESS + engine_support() + lifecycle +
                  extract_function(engine, "static uint32_t gpu_engine_mocs_offset(") +
                  extract_function(engine, "int i915_gpu_engine_build_csb(") +
                  '\n#include "i915_tkernel_3d_lib.c"\n' + TRIANGLE_CHECKS)
        source = source.replace("static int tk_dly_tsk(int ms) {",
                                "int tk_dly_tsk(int ms) {", 1)
        source += r'''
static unsigned app_errors, completed, initialized, motion_latched, motion_completed;
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE
#include "i915_dma_cpu_page.h"
static unsigned pose_ready, translations, rotations, cpu_pages;
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE == 2
static unsigned axes_latched, axes_completed;
#elif GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE == 3
static unsigned scale_calls, scale_started, scale_latched, scale_completed;
#endif
ER i915_dma_pfe_ref(I915_DMA_PFE_INFO *info) {
    info->version = 1U;
    info->observed = 2048U;
    info->managed = 0U;
    info->first_managed = UINT32_MAX;
    info->last_managed = UINT32_MAX;
    return E_OK;
}
ER i915_dma_cpu_page_ref(VP mapped, UINT page, I915_DMA_CPU_PAGEINFO *info) {
    if (scenario == 3 && page == 5U)
        return -9;
    memset(info, 0, sizeof(*info));
    info->version = 1U;
    info->virtual_address = (uint32_t)(uintptr_t)mapped + page * 4096U;
    info->physical_address = I915_GPU_ENGINE_ACRN_DMA_BASE + page * 4096U;
    info->pde = 1U;
    info->pte = info->physical_address | 1U;
    cpu_pages++;
    return E_OK;
}
int __real_i915_tkernel_3d_transform_make_translation(
    struct i915_tkernel_3d_transform *, int32_t, int32_t, int32_t);
int __wrap_i915_tkernel_3d_transform_make_translation(
    struct i915_tkernel_3d_transform *output, int32_t x, int32_t y, int32_t z) {
    assert(x == 0 && y == 0 && z == 256);
    translations++;
    if (scenario == 490 || scenario == 497)
        return I915_GPU_ENGINE_ERR_PARAM;
    if ((scenario == 481 && translations == 1U) ||
        (scenario == 483 && translations == 2U))
        return I915_GPU_ENGINE_ERR_PARAM;
    return __real_i915_tkernel_3d_transform_make_translation(output, x, y, z);
}
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE == 3
int __real_i915_tkernel_3d_transform_make_scale(
    struct i915_tkernel_3d_transform *, int32_t, int32_t, int32_t);
int __wrap_i915_tkernel_3d_transform_make_scale(
    struct i915_tkernel_3d_transform *output, int32_t x, int32_t y, int32_t z) {
    assert(x == 131072 && y == 32768 && z == 65536);
    scale_calls++;
    if (scenario == 494)
        return I915_GPU_ENGINE_ERR_PARAM;
    return __real_i915_tkernel_3d_transform_make_scale(output, x, y, z);
}
#endif
int __real_i915_tkernel_3d_transform_make_rotation(
    struct i915_tkernel_3d_transform *, enum i915_tkernel_3d_axis, int32_t, int32_t);
int __wrap_i915_tkernel_3d_transform_make_rotation(
    struct i915_tkernel_3d_transform *output, enum i915_tkernel_3d_axis axis,
    int32_t cosine, int32_t sine) {
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE == 2
    static const enum i915_tkernel_3d_axis axes[4] = {
        I915_TKERNEL_3D_AXIS_X, I915_TKERNEL_3D_AXIS_Y,
        I915_TKERNEL_3D_AXIS_Z, I915_TKERNEL_3D_AXIS_Z
    };
    static const int32_t cosines[4] = {0, 0, 0, 52429};
    static const int32_t sines[4] = {65536, -65536, -65536, 39322};
    assert(rotations < 4U && axis == axes[rotations] &&
        cosine == cosines[rotations] && sine == sines[rotations]);
#elif GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE == 3
    assert(axis == I915_TKERNEL_3D_AXIS_Z && cosine == 0 && sine == 65536);
#else
    assert(axis == I915_TKERNEL_3D_AXIS_Y && cosine == 0 && sine == 65536);
#endif
    rotations++;
    if (scenario == 482 || (scenario == 489 && rotations == 3U) ||
        (GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE == 3 && scenario == 495))
        return I915_GPU_ENGINE_ERR_PARAM;
    return __real_i915_tkernel_3d_transform_make_rotation(output, axis, cosine, sine);
}
#endif
void cst_puts(const char *s) {
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE
    if (strstr(s, "POSE_HELPERS_V1: matrices ready")) pose_ready++;
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE == 2
    if (strstr(s, "POSE_AXES_V1: complete")) axes_completed++;
    if (strstr(s, "POSE_AXES_V1:") && strstr(s, "latched")) {
        static const char *const labels[4] = {"x +90", "y -90", "z -90", "z +36.87"};
        assert(axes_latched < 4U && strstr(s, labels[axes_latched]));
        assert(submits == axes_latched + 2U && captured_vertices == 6U &&
            compared == 262144U && covered == 12800U && !mismatches &&
            !capture_guards);
        axes_latched++;
    }
#elif GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE == 3
    if (strstr(s, "TRANSFORM_MOTION_V1: sixteen frames"))
        scale_started++;
    if (strstr(s, "TRANSFORM_MOTION_V1: complete")) scale_completed++;
    if (strstr(s, "TRANSFORM_MOTION_V1:") && strstr(s, "latched")) {
        const char *label = strstr(s, "frame ");
        int32_t offset = -120 + (int32_t)scale_latched * 16;
        int32_t vx[3] = {288 + offset, 288 + offset, 224 + offset};
        int32_t vy[3] = {128, 384, 256};
        uint32_t x, y, oracle_covered = 0U;
        assert(scale_latched < 16U && label != NULL &&
            label[6] == '0' + (int)(scale_latched / 10U) &&
            label[7] == '0' + (int)(scale_latched % 10U) &&
            submits == scale_latched + 2U &&
            captured_vertices == 3U && compared == 262144U &&
            covered == 8192U && !mismatches &&
            !capture_guards);
        for (y = 0U; y < 512U; y++) {
            for (x = 0U; x < 512U; x++) {
                uint32_t edge;
                int inside = 1;
                for (edge = 0U; edge < 3U; edge++) {
                    uint32_t a = (edge + 1U) % 3U, b = (edge + 2U) % 3U;
                    int64_t dx = vx[b] - vx[a], dy = vy[b] - vy[a];
                    int64_t value = dx * ((int64_t)2 * y + 1 - 2 * vy[a]) -
                        dy * ((int64_t)2 * x + 1 - 2 * vx[a]);
                    if (value < 0 || (value == 0 &&
                        !(dy < 0 || (dy == 0 && dx > 0)))) {
                        inside = 0;
                        break;
                    }
                }
                oracle_covered += (uint32_t)inside;
                assert(tk3d_runtime_triangle_pixels[y * 512U + x] ==
                    (inside ? 0xFFE04020U : 0xFF101010U));
            }
        }
        assert(oracle_covered == 8192U);
        scale_latched++;
    }
#endif
#endif
    if (strstr(s, "ERROR:")) app_errors++;
    if (strstr(s, "TRANSFORM_V1: complete")) completed++;
    if (strstr(s, "MODEL_VIEW_V2: complete") || strstr(s, "MODEL_DRAW_V1: complete"))
        motion_completed++;
    if ((strstr(s, "MODEL_VIEW_V2:") || strstr(s, "MODEL_DRAW_V1:")) &&
        strstr(s, "latched")) {
        assert(submits == motion_latched + 2U && captured_vertices == 12U &&
            compared == 262144U && covered == 24576U && !mismatches &&
            !capture_guards);
        assert(strstr(s, motion_latched % 2U ? "right, near then far" :
            "center, far then near"));
        motion_latched++;
    }
    if (strstr(s, "TRANSFORM_V1: orange frame latched"))
        assert(submits == 2U && captured_vertices == 6U && !capture_guards &&
            compared == 262144U && covered == 16384U && !mismatches);
    if (strstr(s, "TRANSFORM_V1: moved orange and blue frame latched"))
        assert(submits == 3U && captured_vertices == 12U && !capture_guards &&
            compared == 262144U && covered == 32768U && !mismatches);
    if (strstr(s, "TRANSFORM_V1: green far then purple near latched") ||
        strstr(s, "TRANSFORM_V1: purple near then green far latched"))
        assert(submits == (strstr(s, "green far then") ? 4U : 5U) &&
            captured_vertices == 12U && !capture_guards &&
            compared == 262144U && covered == 49152U && !mismatches);
    if (strstr(s, "TRANSFORM_V1: rotated 2x1 gold mesh latched"))
        assert(submits == 6U && captured_vertices == 12U && !capture_guards &&
            compared == 262144U && covered == 27648U && !mismatches);
    if (strstr(s, "TRANSFORM_V1: generated 3x2 teal mesh latched"))
        assert(submits == 7U && captured_vertices == 36U && !capture_guards &&
            compared == 262144U && covered == 55296U && !mismatches);
    gpu_log(s);
}
void i915_gpu_drv_set_log(i915_gpu_log_fn fn) { assert(fn == cst_puts); }
int i915_gpu_drv_init(void) { initialized++; return scenario == 467 ? -99 : 0; }
int acrn_3d_app_example_run(void);
int test_transform(const struct i915_tkernel_3d_transform *transform,
    const struct i915_tkernel_3d_camera_vertex *input,
    struct i915_tkernel_3d_camera_vertex *output, uint32_t count);
int test_model_view(const struct i915_tkernel_3d_transform *model,
    const struct i915_tkernel_3d_transform *view,
    const struct i915_tkernel_3d_camera_vertex *input,
    struct i915_tkernel_3d_camera_vertex *output, uint32_t count);
int test_draw_model(const struct i915_tkernel_3d_transform *model,
    const struct i915_tkernel_3d_transform *view,
    const struct i915_tkernel_3d_camera_vertex *input,
    struct i915_tkernel_3d_camera_vertex *scratch, const uint16_t *indices);
'''
        main = CASES[:CASES.index("    if (scenario >= 25")] + r'''
    (void)previous_writes;
    memset(dma, 0xA5, 0x800000);
    regs[0xC000 / 4] = 1U;
    regs[0x209C / 4] = 0x200U;
    regs[0x2234 / 4] = 1U;
    setup_camera_isolation_scanout();
    expected_stream_vertices = 3U;
    if (scenario == 484 || scenario == 485) {
        static const struct i915_tkernel_3d_camera_vertex models[3][4] = {
            {{-80, 0, 40, 0xE04020U}, {80, 0, 40, 0xE04020U},
             {80, 0, -40, 0xE04020U}, {-80, 0, -40, 0xE04020U}},
            {{0, -40, 80, 0xE04020U}, {0, -40, -80, 0xE04020U},
             {0, 40, -80, 0xE04020U}, {0, 40, 80, 0xE04020U}},
            {{-80, -40, 0, 0xE04020U}, {80, -40, 0, 0xE04020U},
             {80, 40, 0, 0xE04020U}, {-80, 40, 0, 0xE04020U}}
        };
        static const int32_t expected[4][4][2] = {
            {{-80, -40}, {80, -40}, {80, 40}, {-80, 40}},
            {{-80, -40}, {80, -40}, {80, 40}, {-80, 40}},
            {{-40, 80}, {-40, -80}, {40, -80}, {40, 80}},
            {{-40, -80}, {88, 16}, {40, 80}, {-88, -16}}
        };
        static const enum i915_tkernel_3d_axis axes[4] = {
            I915_TKERNEL_3D_AXIS_X, I915_TKERNEL_3D_AXIS_Y,
            I915_TKERNEL_3D_AXIS_Z, I915_TKERNEL_3D_AXIS_Z
        };
        static const int32_t cosines[4] = {0, 0, 0, 52429};
        static const int32_t sines[4] = {65536, -65536, -65536, 39322};
        static const uint16_t indices[6] = {0U, 1U, 2U, 0U, 2U, 3U};
        struct i915_tkernel_3d_transform model, view;
        struct i915_tkernel_3d_camera_vertex scratch[4];
        uint32_t frame, v;
        assert(i915_tkernel_3d_transform_make_translation(&view, 0, 0, 256) == 0);
        assert(i915_gpu_drv_init() == 0);
        assert(i915_tkernel_3d_camera_frame_session_begin() == 0);
        for (frame = 0U; frame < 4U; frame++) {
            assert(i915_tkernel_3d_transform_make_rotation(
                &model, axes[frame],
                scenario == 485 && frame == 3U ? 0 : cosines[frame],
                scenario == 485 && frame == 3U ? 65536 : sines[frame]) == 0);
            assert(i915_tkernel_3d_camera_frame_begin() == 0);
            assert(i915_tkernel_3d_camera_frame_draw_model(
                &model, &view, models[frame < 2U ? frame : 2U], 4U,
                scratch, 4U, indices, 6U, 256U, 96U) == 0);
            if (scenario != 485 || frame != 3U)
                for (v = 0U; v < 4U; v++)
                    assert(scratch[v].x == expected[frame][v][0] &&
                        scratch[v].y == expected[frame][v][1] &&
                        scratch[v].z == 256 && scratch[v].rgb8 == 0xE04020U);
            if (scenario == 485 && frame == 3U) {
                assert(scratch[0].x == 40 && scratch[0].y == -80);
                assert(i915_tkernel_3d_camera_frame_end() != 0);
                assert(submits == 5U && hdmi_vblanks == 4U && mismatches &&
                    !clear_presents && tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_FAILED);
                goto cleanup;
            }
            assert(i915_tkernel_3d_camera_frame_end() == 0);
            assert(submits == frame + 2U && hdmi_vblanks == frame + 2U &&
                captured_vertices == 6U && compared == 262144U &&
                covered == 12800U && !mismatches && !capture_guards);
        }
        assert(i915_tkernel_3d_camera_frame_session_end() == 0);
        assert(clear_presents == 1U && hdmi_vblanks == 6U);
        goto cleanup;
    }
    if (scenario == 473) {
        static const struct i915_tkernel_3d_camera_vertex near_model[4] = {
            {0, -48, -64, 0xE04020U}, {0, -48, 64, 0xE04020U},
            {0, 48, 64, 0xE04020U}, {0, 48, -64, 0xE04020U}
        };
        static const struct i915_tkernel_3d_camera_vertex far_model[4] = {
            {-192, -128, 0, 0x20A0E0U}, {192, -128, 0, 0x20A0E0U},
            {192, 128, 0, 0x20A0E0U}, {-192, 128, 0, 0x20A0E0U}
        };
        static const uint16_t indices[6] = {0U, 1U, 2U, 0U, 2U, 3U};
        struct i915_tkernel_3d_transform near_pose = {
            {{0, 0, 65536}, {0, 65536, 0}, {-65536, 0, 0}}, {0, 0, 0}
        };
        static const struct i915_tkernel_3d_transform far_pose = {
            {{65536, 0, 0}, {0, 65536, 0}, {0, 0, 65536}}, {0, 0, 512}
        };
        static const struct i915_tkernel_3d_transform view = {
            {{65536, 0, 0}, {0, 65536, 0}, {0, 0, 65536}}, {0, 0, 256}
        };
        static const struct i915_tkernel_3d_transform identity = {
            {{65536, 0, 0}, {0, 65536, 0}, {0, 0, 65536}}, {0, 0, 0}
        };
        struct i915_tkernel_3d_camera_vertex near_camera[4], far_camera[4], scratch[4];
        uint32_t frame, v;
        assert(i915_gpu_drv_init() == 0);
        assert(i915_tkernel_3d_camera_frame_session_begin() == 0);
        assert(test_transform(&far_pose, far_model, far_camera, 4U) == 0);
        for (frame = 0U; frame < 16U; frame++) {
            near_pose.translate[0] = (int32_t)((frame % 2U) * 32U);
            previous_writes = writes;
            assert(test_model_view(&near_pose, &view, near_model, near_camera, 4U) == 0);
            assert(writes == previous_writes);
            for (v = 0U; v < 4U; v++) {
                assert(near_camera[v].x == near_model[v].z + (int32_t)((frame % 2U) * 32U) &&
                    near_camera[v].y == near_model[v].y && near_camera[v].z == 256 &&
                    near_camera[v].rgb8 == near_model[v].rgb8);
                assert(far_camera[v].x == far_model[v].x &&
                    far_camera[v].y == far_model[v].y && far_camera[v].z == 512 &&
                    far_camera[v].rgb8 == far_model[v].rgb8);
            }
            assert(i915_tkernel_3d_camera_frame_begin() == 0);
            assert(test_draw_model(
                frame % 2U ? &near_pose : &far_pose, frame % 2U ? &view : &identity,
                frame % 2U ? near_model : far_model, scratch, indices) == 0);
            assert(!memcmp(scratch, frame % 2U ? near_camera : far_camera, sizeof(scratch)));
            assert(test_draw_model(
                frame % 2U ? &far_pose : &near_pose, frame % 2U ? &identity : &view,
                frame % 2U ? far_model : near_model, scratch, indices) == 0);
            assert(!memcmp(scratch, frame % 2U ? far_camera : near_camera, sizeof(scratch)));
            assert(i915_tkernel_3d_camera_frame_end() == 0);
            assert(submits == frame + 2U && hdmi_vblanks == frame + 2U &&
                captured_vertices == 12U && compared == 262144U &&
                covered == 24576U && !mismatches && !capture_guards);
        }
        assert(i915_tkernel_3d_camera_frame_session_end() == 0);
        assert(clear_presents == 1U && hdmi_vblanks == 18U);
        goto cleanup;
    }
    if (scenario == 477) {
        static const struct i915_tkernel_3d_camera_vertex model[3] = {
            {-64, -64, 0, 0xE04020U}, {64, -64, 0, 0xE04020U},
            {0, 64, 0, 0xE04020U}
        };
        static const struct i915_tkernel_3d_transform identity = {
            {{65536, 0, 0}, {0, 65536, 0}, {0, 0, 65536}}, {0, 0, 0}
        };
        static const struct i915_tkernel_3d_transform view = {
            {{65536, 0, 0}, {0, 65536, 0}, {0, 0, 65536}}, {0, 0, 256}
        };
        static const struct i915_tkernel_3d_transform overflow = {
            {{65536, 0, 0}, {0, 65536, 0}, {0, 0, 65536}}, {1000000, 0, 0}
        };
        static const uint16_t good[3] = {0U, 1U, 2U};
        static const uint16_t bad[3] = {0U, 1U, 3U};
        struct i915_tkernel_3d_camera_vertex scratch[3], saved_scratch[3], inplace[3];
        struct i915_tkernel_3d_triangle_input saved_triangle;
        union {
            struct i915_tkernel_3d_camera_vertex scratch[3];
            uint16_t indices[24];
        } overlap;
        memset(scratch, 0xA5, sizeof(scratch));
        memcpy(saved_scratch, scratch, sizeof(scratch));
        assert(i915_tkernel_3d_camera_frame_draw_model(
            &identity, &view, model, 3U, scratch, 3U, good, 3U, 256U, 96U) ==
            I915_GPU_ENGINE_ERR_STATE);
        assert(!memcmp(saved_scratch, scratch, sizeof(scratch)));
        assert(i915_gpu_drv_init() == 0);
        assert(i915_tkernel_3d_camera_frame_session_begin() == 0);
        assert(i915_tkernel_3d_camera_frame_begin() == 0);
        previous_writes = writes;
        assert(i915_tkernel_3d_camera_frame_draw_model(
            &identity, &view, model, 3U, scratch, 2U, good, 3U, 256U, 96U) ==
            I915_GPU_ENGINE_ERR_PARAM);
        assert(i915_tkernel_3d_camera_frame_draw_model(
            &identity, NULL, model, 3U, scratch, 3U, good, 3U, 256U, 96U) ==
            I915_GPU_ENGINE_ERR_PARAM);
        assert(i915_tkernel_3d_camera_frame_draw_model(
            &overflow, &view, model, 3U, scratch, 3U, good, 3U, 256U, 96U) ==
            I915_GPU_ENGINE_ERR_PARAM);
        memcpy(inplace, model, sizeof(inplace));
        assert(i915_tkernel_3d_camera_frame_draw_model(
            &identity, &view, inplace, 3U, inplace + 1, 3U, good, 3U, 256U, 96U) ==
            I915_GPU_ENGINE_ERR_PARAM);
        assert(!memcmp(inplace, model, sizeof(inplace)));
        assert(i915_tkernel_3d_camera_frame_draw_model(
            &identity, &view, model, 3U, overlap.scratch, 3U,
            overlap.indices, 3U, 256U, 96U) == I915_GPU_ENGINE_ERR_PARAM);
        assert(i915_tkernel_3d_camera_frame_draw_model(
            &identity, &view, model, 3U, scratch, 3U,
            (const uint16_t *)(UINTPTR_MAX & ~(uintptr_t)1U), 3U, 256U, 96U) ==
            I915_GPU_ENGINE_ERR_PARAM);
        assert(!memcmp(saved_scratch, scratch, sizeof(scratch)) &&
            writes == previous_writes && !tk3d_camera_frame.triangle_count);
        tk3d_camera_stream.busy = 1U;
        assert(i915_tkernel_3d_camera_frame_draw_model(
            &identity, &view, model, 3U, scratch, 3U, good, 3U, 256U, 96U) ==
            I915_GPU_ENGINE_ERR_STATE);
        tk3d_camera_stream.busy = 0U;
        assert(!memcmp(saved_scratch, scratch, sizeof(scratch)));
        tk3d_camera_frame.triangle_count = I915_TKERNEL_3D_FRAME_MAX_TRIANGLES;
        assert(i915_tkernel_3d_camera_frame_draw_model(
            &identity, &view, model, 3U, scratch, 3U, good, 3U, 256U, 96U) ==
            I915_GPU_ENGINE_ERR_PARAM);
        tk3d_camera_frame.triangle_count = 0U;
        assert(!memcmp(saved_scratch, scratch, sizeof(scratch)) && writes == previous_writes);
        assert(i915_tkernel_3d_camera_frame_draw_model(
            &identity, &view, model, 3U, scratch, 3U, good, 3U, 256U, 96U) == 0);
        saved_triangle = tk3d_camera_frame.triangles[0];
        memset(scratch, 0xA5, sizeof(scratch));
        assert(i915_tkernel_3d_camera_frame_draw_model(
            &identity, &view, model, 3U, scratch, 3U, bad, 3U, 256U, 96U) ==
            I915_GPU_ENGINE_ERR_PARAM);
        assert(scratch[0].z == 256 && tk3d_camera_frame.triangle_count == 1U &&
            !memcmp(&saved_triangle, &tk3d_camera_frame.triangles[0], sizeof(saved_triangle)) &&
            writes == previous_writes);
        memcpy(inplace, model, sizeof(inplace));
        assert(i915_tkernel_3d_camera_frame_draw_model(
            &identity, &view, inplace, 3U, inplace, 3U, good, 3U, 256U, 96U) == 0);
        assert(inplace[0].z == 256 && tk3d_camera_frame.triangle_count == 2U);
        expected_stream_vertices = 6U;
        assert(i915_tkernel_3d_camera_frame_end() == 0);
        assert(submits == 2U && compared == 262144U && !mismatches && !capture_guards);
        assert(i915_tkernel_3d_camera_frame_session_end() == 0);
        goto cleanup;
    }
    if (scenario == 491 || scenario == 492 || scenario == 496) {
        static const struct i915_tkernel_3d_camera_vertex model_vertices[3] = {
            {-64, -64, 0, 0xE04020U}, {64, -64, 0, 0xE04020U},
            {0, 64, 0, 0xE04020U}
        };
        static const uint16_t indices[3] = {0U, 1U, 2U};
        struct i915_tkernel_3d_transform scale, scale_view, rotate_view;
        struct i915_tkernel_3d_camera_vertex scratch[3];
        uint32_t x, y, oracle_mismatches = 0U, oracle_covered = 0U;
        uint32_t frame, frame_count = scenario == 496 ? 3U : 1U;
        assert(i915_tkernel_3d_transform_make_scale(&scale,
            scenario == 492 ? 65536 : 131072, 32768, 65536) == 0);
        assert(i915_tkernel_3d_transform_make_translation(
            &scale_view, 0, 0, 256) == 0);
        if (scenario == 496) {
            assert(i915_tkernel_3d_transform_make_rotation(
                &rotate_view, I915_TKERNEL_3D_AXIS_Z, 0, 65536) == 0);
            rotate_view.translate[2] = 256;
        }
        assert(i915_gpu_drv_init() == 0);
        assert(i915_tkernel_3d_camera_frame_session_begin() == 0);
        for (frame = 0U; frame < frame_count; frame++) {
            static const int32_t combined_x[3] = {32, 32, -32};
            static const int32_t combined_y[3] = {-128, 128, 0};
            int32_t expected_screen_x[3], expected_screen_y[3];
            const struct i915_tkernel_3d_transform *view =
                scenario == 496 && frame > 0U ? &rotate_view : &scale_view;
            int64_t area, orientation;
            uint32_t i;
            if (scenario == 496 && frame > 0U) {
                int32_t offset = frame == 2U ? 96 : 0;
                expected_screen_x[0] = 288 + offset;
                expected_screen_x[1] = 288 + offset;
                expected_screen_x[2] = 224 + offset;
                expected_screen_y[0] = 128;
                expected_screen_y[1] = 384;
                expected_screen_y[2] = 256;
                rotate_view.translate[0] = offset;
            } else {
                expected_screen_x[0] = 128;
                expected_screen_x[1] = 384;
                expected_screen_x[2] = 256;
                expected_screen_y[0] = 224;
                expected_screen_y[1] = 224;
                expected_screen_y[2] = 288;
            }
            assert(i915_tkernel_3d_camera_frame_begin() == 0);
            assert(i915_tkernel_3d_camera_frame_draw_model(
                &scale, view, model_vertices, 3U, scratch, 3U, indices, 3U,
                256U, 96U) == 0);
            for (i = 0U; i < 3U; i++) {
                int rotated = scenario == 496 && frame > 0U;
                int32_t expected_x = rotated ?
                    combined_x[i] + (frame == 2U ? 96 : 0) :
                    (scenario == 491 || scenario == 496 ?
                        (int32_t)model_vertices[i].x * 2 :
                        model_vertices[i].x);
                int32_t expected_y = rotated ? combined_y[i] :
                    model_vertices[i].y / 2;
                assert(scratch[i].x == expected_x && scratch[i].y == expected_y &&
                    scratch[i].z == 256 && scratch[i].rgb8 == model_vertices[i].rgb8);
            }
            assert(i915_tkernel_3d_camera_frame_end() == 0);
            area = (int64_t)(expected_screen_x[1] - expected_screen_x[0]) *
                    (expected_screen_y[2] - expected_screen_y[0]) -
                (int64_t)(expected_screen_y[1] - expected_screen_y[0]) *
                    (expected_screen_x[2] - expected_screen_x[0]);
            orientation = area < 0 ? -1 : 1;
            for (y = 0U; y < 512U; y++) {
                for (x = 0U; x < 512U; x++) {
                    int inside = 1;
                    uint32_t edge;
                    for (edge = 0U; edge < 3U; edge++) {
                        uint32_t a = (edge + 1U) % 3U, b = (edge + 2U) % 3U;
                        int64_t dx = (int64_t)(expected_screen_x[b] -
                            expected_screen_x[a]) * orientation;
                        int64_t dy = (int64_t)(expected_screen_y[b] -
                            expected_screen_y[a]) * orientation;
                        int64_t value = dx * ((int64_t)2U * y + 1 -
                            (int64_t)2 * expected_screen_y[a]) -
                            dy * ((int64_t)2U * x + 1 -
                            (int64_t)2 * expected_screen_x[a]);
                        if (value < 0 || (value == 0 &&
                            !(dy < 0 || (dy == 0 && dx > 0)))) {
                            inside = 0;
                            break;
                        }
                    }
                    if (inside)
                        oracle_covered++;
                    if (tk3d_runtime_triangle_pixels[y * 512U + x] !=
                        (inside ? 0xFFE04020U : 0xFF101010U))
                        oracle_mismatches++;
                }
            }
        }
        assert(submits == frame_count + 1U && hdmi_vblanks == frame_count + 1U &&
            captured_vertices == 3U && compared == 262144U &&
            !mismatches && !capture_guards &&
            covered == (scenario == 492 ? 4096U : 8192U));
        assert(oracle_covered == frame_count * 8192U &&
            oracle_mismatches == frame_count * (scenario == 492 ? 4096U : 0U));
        assert(i915_tkernel_3d_camera_frame_session_end() == 0);
        assert(clear_presents == 1U && hdmi_vblanks == frame_count + 2U);
        goto cleanup;
    }
    if (scenario == 472) {
        static const struct i915_tkernel_3d_camera_vertex valid[3] = {
            {-64, -64, 256, 0xE04020U}, {64, -64, 256, 0xE04020U},
            {0, 64, 256, 0xE04020U}
        };
        static const struct i915_tkernel_3d_camera_vertex mixed[3] = {
            {-64, -64, 256, 0xE04020U}, {64, -64, 256, 0x20A0E0U},
            {0, 64, 256, 0xE04020U}
        };
        static const struct i915_tkernel_3d_camera_vertex invisible[3] = {
            {-64, -64, 64, 0xE04020U}, {64, -64, 64, 0xE04020U},
            {0, 64, 64, 0xE04020U}
        };
        static const uint16_t good[3] = {0U, 1U, 2U};
        static const uint16_t bad[6] = {0U, 1U, 2U, 0U, 2U, 3U};
        static const struct i915_tkernel_3d_transform rotate = {
            {{0, -65536, 0}, {65536, 0, 0}, {0, 0, 65536}}, {0, 0, 0}
        };
        struct i915_tkernel_3d_camera_vertex transformed[3];
        struct i915_tkernel_3d_triangle_input saved;
        assert(i915_gpu_drv_init() == 0);
        assert(i915_tkernel_3d_camera_frame_session_begin() == 0);
        assert(i915_tkernel_3d_camera_frame_begin() == 0);
        previous_writes = writes;
        assert(test_transform(&rotate, valid, transformed, 3U) == 0);
        assert(writes == previous_writes && submits == 1U && transformed[0].x == 64 &&
            transformed[0].y == -64 && transformed[0].z == 256 &&
            transformed[0].rgb8 == valid[0].rgb8);
        assert(i915_tkernel_3d_camera_frame_draw(transformed, 3U, good, 3U, 256U, 96U) == 0);
        saved = tk3d_camera_frame.triangles[0];
        previous_writes = writes;
        assert(i915_tkernel_3d_camera_frame_draw(valid, 3U, bad, 6U, 256U, 96U) != 0);
        assert(i915_tkernel_3d_camera_frame_draw(mixed, 3U, good, 3U, 256U, 96U) != 0);
        assert(i915_tkernel_3d_camera_frame_draw(invisible, 3U, good, 3U, 256U, 96U) != 0);
        assert(i915_tkernel_3d_camera_frame_draw(valid, 3U, good, 3U, 0U, 96U) != 0);
        assert(i915_tkernel_3d_camera_frame_draw(valid, 3U, bad, 4U, 256U, 96U) != 0);
        assert(i915_tkernel_3d_camera_frame_draw(valid, 3U, NULL, 3U, 256U, 96U) != 0);
        assert(submits == 1U && hdmi_vblanks == 1U && writes == previous_writes &&
            tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_RECORDING &&
            tk3d_camera_frame.triangle_count == 1U &&
            !memcmp(&saved, &tk3d_camera_frame.triangles[0], sizeof(saved)) &&
            !clear_presents && !clear_delays);
        assert(i915_tkernel_3d_camera_frame_end() == 0);
        assert(submits == 2U && hdmi_vblanks == 2U &&
            compared == 262144U && !mismatches);
        goto cleanup;
    }
    result = acrn_3d_app_example_run();
    assert(initialized == 1U);
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE == 2
    assert(!pose_ready && translations == 1U);
    if (scenario == 486) {
        assert(result == 0 && !app_errors && axes_completed == 1U &&
            axes_latched == 4U && rotations == 4U && submits == 5U &&
            hdmi_vblanks == 6U && clear_delays == 4U && clear_presents == 1U &&
            cpu_pages == 2048U && tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_STOPPED);
    } else if (scenario == 487) {
        assert(result != 0 && app_errors == 1U && !axes_completed &&
            axes_latched == 1U && rotations == 2U && submits == 3U &&
            hdmi_vblanks == 2U && clear_delays == 1U && !clear_presents &&
            cpu_pages == 2048U && tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_FAILED);
    } else if (scenario == 488) {
        assert(result == I915_GPU_ENGINE_ERR_OS && app_errors == 1U &&
            !axes_completed && axes_latched == 2U && rotations == 2U &&
            submits == 3U && hdmi_vblanks == 3U && clear_delays == 2U &&
            !clear_presents && cpu_pages == 2048U);
    } else if (scenario == 489) {
        assert(result == I915_GPU_ENGINE_ERR_PARAM && app_errors == 1U &&
            !axes_completed && axes_latched == 2U && rotations == 3U &&
            submits == 3U && hdmi_vblanks == 3U && clear_delays == 2U &&
            !clear_presents && cpu_pages == 2048U);
    } else {
        assert(scenario == 490 && result == I915_GPU_ENGINE_ERR_PARAM &&
            app_errors == 1U && !axes_completed && !axes_latched && !rotations &&
            !submits && !hdmi_vblanks && !clear_delays && !clear_presents && !cpu_pages);
    }
    goto cleanup;
#elif GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE == 3
    assert(!pose_ready && translations ==
        (scenario == 493 || scenario == 495 || scenario == 497 || scenario == 498 ? 1U : 0U) &&
        rotations == (scenario == 493 || scenario == 495 || scenario == 498 ? 1U : 0U) &&
        scale_calls == 1U &&
        cpu_pages == (scenario == 493 || scenario == 498 ? 2048U : 0U));
    if (scenario == 493) {
        assert(result == 0 && !app_errors && scale_started == 1U &&
            scale_latched == 16U &&
            scale_completed == 1U && submits == 17U && hdmi_vblanks == 18U &&
            clear_delays == 16U && clear_presents == 1U);
    } else if (scenario == 498) {
        assert(result == I915_GPU_ENGINE_ERR_OS && app_errors == 1U &&
            scale_started == 1U && scale_latched == 8U && !scale_completed &&
            submits == 9U && hdmi_vblanks == 10U && clear_delays == 8U &&
            clear_presents == 1U);
    } else if (scenario == 494) {
        assert(result == I915_GPU_ENGINE_ERR_PARAM && app_errors == 1U &&
            !scale_started && !scale_latched && !scale_completed &&
            !submits && !hdmi_vblanks && !clear_delays && !clear_presents);
    } else if (scenario == 495) {
        assert(result == I915_GPU_ENGINE_ERR_PARAM &&
            app_errors == 1U && !scale_started && !scale_latched && !scale_completed &&
            !submits && !hdmi_vblanks && !clear_delays && !clear_presents);
    } else {
        assert(scenario == 497 && result == I915_GPU_ENGINE_ERR_PARAM &&
            app_errors == 1U && !scale_started && !scale_latched && !scale_completed &&
            !submits && !hdmi_vblanks && !clear_delays && !clear_presents);
    }
    goto cleanup;
#else
    if (scenario >= 481 && scenario <= 483) {
        assert(result == I915_GPU_ENGINE_ERR_PARAM && app_errors == 1U &&
            !pose_ready && !motion_completed && !motion_latched &&
            !submits && !hdmi_vblanks && !clear_delays && !clear_presents &&
            !cpu_pages && translations == (scenario == 483 ? 2U : 1U) &&
            rotations == (scenario == 481 ? 0U : 1U));
        goto cleanup;
    }
    assert(pose_ready == 1U && translations == 2U && rotations == 1U);
    assert(cpu_pages == 2048U);
#endif
#endif
    if (scenario == 474 || scenario == 478) {
        assert(result == 0 && !app_errors && motion_completed == 1U &&
            motion_latched == 16U && submits == 17U && hdmi_vblanks == 18U &&
            clear_delays == 16U && clear_presents == 1U &&
            tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_STOPPED);
    } else if (scenario == 475 || scenario == 479) {
        assert(result != 0 && app_errors == 1U && !motion_completed &&
            motion_latched == 8U && submits == 10U && hdmi_vblanks == 9U &&
            clear_delays == 8U && !clear_presents &&
            tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_FAILED);
    } else if (scenario == 476 || scenario == 480) {
        assert(result == I915_GPU_ENGINE_ERR_OS && app_errors == 1U &&
            !motion_completed && motion_latched == 4U && submits == 5U &&
            hdmi_vblanks == 5U && clear_delays == 4U && !clear_presents);
    } else if (scenario == 464) {
        assert(result == 0 && !app_errors && completed == 1U &&
            submits == 7U && hdmi_vblanks == 8U && clear_delays == 6U &&
            clear_presents == 1U && tk3d_camera_repeat.triangle_count == 12U &&
            tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_STOPPED);
    } else if (scenario == 465) {
        assert(result != 0 && app_errors == 1U && !completed &&
            submits == 3U && hdmi_vblanks == 2U && clear_delays == 1U &&
            !clear_presents && tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_FAILED);
    } else if (scenario == 466) {
        assert(result == I915_GPU_ENGINE_ERR_OS && app_errors == 1U && !completed &&
            submits == 2U && hdmi_vblanks == 2U && clear_delays == 1U &&
            !clear_presents);
    } else if (scenario == 468 || scenario == 469) {
        assert(result != 0 && app_errors == 1U && !completed &&
            submits == (scenario == 468 ? 4U : 5U) &&
            hdmi_vblanks == (scenario == 468 ? 3U : 4U) &&
            clear_delays == (scenario == 468 ? 2U : 3U) &&
            !clear_presents && tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_FAILED);
    } else if (scenario == 470 || scenario == 471) {
        assert(result != 0 && app_errors == 1U && !completed &&
            submits == (scenario == 470 ? 6U : 7U) &&
            hdmi_vblanks == (scenario == 470 ? 5U : 6U) &&
            clear_delays == (scenario == 470 ? 4U : 5U) &&
            !clear_presents && tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_FAILED);
    } else {
        assert(scenario == 467 && result == -99 && app_errors == 1U && !completed &&
            !submits && !hdmi_vblanks && !clear_delays && !clear_presents);
    }
cleanup:
    assert(munmap(dma, 0x800000) == 0 && munmap(directory, 12288) == 0 &&
        munmap(alias, 0x800000) == 0);
    return 0;
}
'''
        entry = extract_function((ROOT / "acrn_gpu_direct_test.c").read_text(),
                                 "void acrn_gpu_direct_test_main(")
        entry_source = r'''
#include <assert.h>
#include "i915_tkernel_3d_config.h"
static int calls;
int acrn_3d_app_example_run(void) { calls++; return -1; }
''' + entry + r'''
int main(void) {
    acrn_gpu_direct_test_main();
    assert(calls == 1);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-separate-camera-app-") as temp:
            path = pathlib.Path(temp)
            (path / "tk").mkdir()
            (path / "tk" / "tkernel.h").write_text(
                "#include <tk/typedef.h>\n#define E_OK 0\nint tk_dly_tsk(int ms);\n")
            (path / "tk" / "typedef.h").write_text(
                "#ifndef TEST_TK_TYPEDEF_H\n#define TEST_TK_TYPEDEF_H\n"
                "typedef int ER; typedef void *VP; typedef unsigned int UINT;\n#endif\n")
            (path / "basic.h").write_text("#define IMPORT extern\n")
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source + main)
            options = ["-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                       "-ffunction-sections", "-fdata-sections", "-I", str(ROOT),
                       "-I", str(path),
                       "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
                       "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1"]
            app = ROOT / "acrn_3d_app_example.c"
            transform_app = path / "transform_app.c"
            transform_app.write_text('''#include "i915_tkernel_3d_frame.h"
int test_transform(const struct i915_tkernel_3d_transform *transform,
    const struct i915_tkernel_3d_camera_vertex *input,
    struct i915_tkernel_3d_camera_vertex *output, uint32_t count) {
    return i915_tkernel_3d_transform_vertices(transform, input, output, count);
}
int test_model_view(const struct i915_tkernel_3d_transform *model,
    const struct i915_tkernel_3d_transform *view,
    const struct i915_tkernel_3d_camera_vertex *input,
    struct i915_tkernel_3d_camera_vertex *output, uint32_t count) {
    return i915_tkernel_3d_transform_model_view_vertices(model, view, input, output, count);
}
int test_draw_model(const struct i915_tkernel_3d_transform *model,
    const struct i915_tkernel_3d_transform *view,
    const struct i915_tkernel_3d_camera_vertex *input,
    struct i915_tkernel_3d_camera_vertex *scratch, const uint16_t *indices) {
    return i915_tkernel_3d_camera_frame_draw_model(
        model, view, input, 4U, scratch, 4U, indices, 6U, 256U, 96U);
}
''')
            subprocess.run(["cc", *options, str(cfile), str(app), str(transform_app),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (464, 465, 466, 467, 468, 469, 470, 471, 472, 473, 477,
                             484, 485, 491, 492, 496):
                with self.subTest(scenario=scenario):
                    subprocess.run([str(binary), str(scenario)], check=True, timeout=180)
            motion_options = [*options, "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION=1"]
            subprocess.run(["cc", *motion_options, str(cfile), str(app), str(transform_app),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (474, 475, 476):
                with self.subTest(motion_scenario=scenario):
                    subprocess.run([str(binary), str(scenario)], check=True, timeout=180)
            model_draw_options = [*motion_options,
                                  "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MODEL_DRAW=1"]
            subprocess.run(["cc", *model_draw_options, str(cfile), str(app),
                            str(transform_app), "-Wl,--gc-sections", "-o", str(binary)],
                           check=True)
            for scenario in (478, 479, 480):
                with self.subTest(model_draw_scenario=scenario):
                    subprocess.run([str(binary), str(scenario)], check=True, timeout=180)
            profile_options = ["-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                               "-ffunction-sections", "-fdata-sections", "-I", str(ROOT),
                               "-I", str(path),
                               "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE=1"]
            subprocess.run(["cc", *profile_options, str(cfile), str(app),
                            str(transform_app), "-Wl,--gc-sections",
                            "-Wl,--wrap=i915_tkernel_3d_transform_make_translation",
                            "-Wl,--wrap=i915_tkernel_3d_transform_make_rotation",
                            "-o", str(binary)], check=True)
            for scenario in (478, 479, 480, 481, 482, 483):
                with self.subTest(pose_profile_scenario=scenario):
                    subprocess.run([str(binary), str(scenario)], check=True, timeout=180)
            subprocess.run(["cc", *profile_options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-c", str(app),
                            "-o", str(path / "pose_profile_app.o")], check=True)
            axes_options = [option.replace("APP_POSE_PROFILE=1", "APP_POSE_PROFILE=2")
                            for option in profile_options]
            subprocess.run(["cc", *axes_options, str(cfile), str(app),
                            str(transform_app), "-Wl,--gc-sections",
                            "-Wl,--wrap=i915_tkernel_3d_transform_make_translation",
                            "-Wl,--wrap=i915_tkernel_3d_transform_make_rotation",
                            "-o", str(binary)], check=True)
            for scenario in (486, 487, 488, 489, 490):
                with self.subTest(axes_profile_scenario=scenario):
                    subprocess.run([str(binary), str(scenario)], check=True, timeout=180)
            subprocess.run(["cc", *axes_options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-c", str(app),
                            "-o", str(path / "axes_profile_app.o")], check=True)
            scale_options = [option.replace("APP_POSE_PROFILE=1", "APP_POSE_PROFILE=3")
                             for option in profile_options]
            subprocess.run(["cc", *scale_options, str(cfile), str(app), str(transform_app),
                            "-Wl,--gc-sections",
                            "-Wl,--wrap=i915_tkernel_3d_transform_make_translation",
                            "-Wl,--wrap=i915_tkernel_3d_transform_make_rotation",
                            "-Wl,--wrap=i915_tkernel_3d_transform_make_scale",
                            "-o", str(binary)], check=True)
            for scenario in (493, 494, 495, 497, 498):
                with self.subTest(scale_profile_scenario=scenario):
                    subprocess.run([str(binary), str(scenario)], check=True, timeout=180)
            subprocess.run(["cc", *scale_options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-c", str(app),
                            "-o", str(path / "scale_profile_app.o")], check=True)
            subprocess.run(["cc", *model_draw_options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-c", str(app),
                            "-o", str(path / "model_draw_app.o")], check=True)
            timing_options = [*motion_options, "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_TIMING=1"]
            subprocess.run(["cc", *timing_options, str(cfile), str(app), str(transform_app),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            subprocess.run([str(binary), "474"], check=True, timeout=180)
            subprocess.run(["cc", *timing_options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-c", str(app),
                            "-o", str(path / "timing_app.o")], check=True)
            subprocess.run(["cc", *motion_options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-c", str(app),
                            "-o", str(path / "motion_app.o")], check=True)
            subprocess.run(["cc", *options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-c", str(app),
                            "-o", str(path / "app.o")], check=True)
            subprocess.run(["cc", *options, "-m32", "-ffreestanding",
                            "-c", str(transform_app), "-o", str(path / "transform_app.o")],
                           check=True)
            cfile.write_text(entry_source)
            subprocess.run(["cc", *options, str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_separate_camera_application_stops_on_rejected_draw(self):
        source = r'''
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include "i915_gpu_drv.h"
#include "i915_tkernel_3d_lib.h"
static unsigned fail_at, draws, begins, ends, holds, sessions, session_ends;
static unsigned errors, completions, transforms;
void cst_puts(const char *text) {
    if (strstr(text, "I915_3D_APP: ERROR:")) errors++;
    if (strstr(text, "TRANSFORM_V1: complete")) completions++;
}
void i915_gpu_drv_set_log(i915_gpu_log_fn fn) { assert(fn == cst_puts); }
int i915_gpu_drv_init(void) { return 0; }
int i915_tkernel_3d_transform_vertices(
    const struct i915_tkernel_3d_transform *matrix,
    const struct i915_tkernel_3d_camera_vertex *in,
    struct i915_tkernel_3d_camera_vertex *out, uint32_t count) {
    uint32_t i;
    (void)matrix;
    transforms++;
    if (fail_at >= 10U && transforms == fail_at - 9U)
        return I915_GPU_ENGINE_ERR_PARAM;
    for (i = 0; i < count; i++) out[i] = in[i];
    return 0;
}
int i915_tkernel_3d_camera_frame_session_begin(void) { sessions++; return 0; }
int i915_tkernel_3d_camera_frame_begin(void) { begins++; return 0; }
int i915_tkernel_3d_camera_frame_draw(
    const struct i915_tkernel_3d_camera_vertex *vertices, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count, uint32_t focal, uint32_t near_z) {
    assert(vertices && indices && focal == 256U && near_z == 96U);
    draws++;
    assert(draws <= 7U ? (vertex_count == 4U && index_count == 6U) :
        draws == 8U ? (vertex_count == 6U && index_count == 12U) :
        (vertex_count == 12U && index_count == 36U));
    return draws == fail_at ? I915_GPU_ENGINE_ERR_PARAM : 0;
}
int i915_tkernel_3d_camera_frame_end(void) { ends++; return 0; }
int i915_tkernel_3d_camera_frame_session_end(void) { session_ends++; return 0; }
int tk_dly_tsk(int ms) { assert(ms == 5000); holds++; return 0; }
int acrn_3d_app_example_run(void);
int main(int argc, char **argv) {
    static const unsigned prior_frames[] = {0U, 0U, 1U, 1U, 2U, 2U, 3U, 3U, 4U, 5U};
    assert(argc == 2);
    fail_at = (unsigned)atoi(argv[1]);
    assert(fail_at >= 1U && fail_at <= 11U);
    assert(acrn_3d_app_example_run() == I915_GPU_ENGINE_ERR_PARAM);
    if (fail_at <= 9U) {
        assert(draws == fail_at && ends == prior_frames[fail_at] &&
            holds == ends && begins == ends + 1U && sessions == 1U);
    } else if (fail_at == 10U) {
        assert(!sessions && !draws && !begins && !ends && !holds);
    } else {
        assert(sessions == 1U && draws == 7U && begins == 5U &&
            ends == 4U && holds == 4U);
    }
    assert(!session_ends && errors == 1U && !completions);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-camera-app-draw-failure-") as temp:
            path = pathlib.Path(temp)
            (path / "tk").mkdir()
            (path / "tk" / "tkernel.h").write_text(
                "#define E_OK 0\nint tk_dly_tsk(int ms);\n")
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), "-I", str(path),
                 "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
                 "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1",
                 str(cfile), str(ROOT / "acrn_3d_app_example.c"), "-o", str(binary)],
                check=True)
            for fail_at in range(1, 12):
                with self.subTest(fail_at=fail_at):
                    subprocess.run([str(binary), str(fail_at)], check=True)

    def test_motion_example_timing(self):
        source = (ROOT / "acrn_3d_app_example.c").read_text()
        original = extract_function(source, "static uint64_t acrn_3d_app_timestamp(")
        source = source.replace(original, "extern uint64_t test_timestamp(void);\n"
                                "static uint64_t acrn_3d_app_timestamp(void) "
                                "{ return test_timestamp(); }\n", 1)
        harness = r'''
#include <assert.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include "i915_gpu_drv.h"
#include "i915_gpu_engine.h"
#include "i915_tkernel_3d_frame.h"
static unsigned scenario, ticks, transforms, begins, draws, ends, holds, stops;
static char log_text[8192];
uint64_t test_timestamp(void) {
    unsigned offset = GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TSC_ANCHORS ? 1U : 0U;
    ticks++;
    if (scenario == 1U && ticks == 2U + offset) return 50U;
    if (scenario == 2U && ticks == 3U + offset) return (2U + offset) * 100U - 50U;
    if (scenario == 3U && ticks == 4U + offset) return (3U + offset) * 100U - 50U;
    if (scenario == 7U && ticks == 66U) return 100U;
    if (scenario == 8U && ticks == 6U) return 300U;
    if (scenario == 9U && ticks == 6U) return 500U;
    if (scenario == 10U && ticks == 2U) return 100U;
    return (uint64_t)ticks * 100U;
}
void cst_puts(const char *text) {
    assert(strlen(log_text) + strlen(text) < sizeof(log_text));
    strcat(log_text, text);
}
void i915_gpu_drv_set_log(i915_gpu_log_fn fn) { assert(fn == cst_puts); }
int i915_gpu_drv_init(void) { return 0; }
int i915_tkernel_3d_transform_vertices(
    const struct i915_tkernel_3d_transform *m,
    const struct i915_tkernel_3d_camera_vertex *in,
    struct i915_tkernel_3d_camera_vertex *out, uint32_t count) {
    uint32_t i;
    (void)m; transforms++;
    for (i = 0U; i < count; i++) out[i] = in[i];
    return 0;
}
int i915_tkernel_3d_transform_model_view_vertices(
    const struct i915_tkernel_3d_transform *model,
    const struct i915_tkernel_3d_transform *view,
    const struct i915_tkernel_3d_camera_vertex *in,
    struct i915_tkernel_3d_camera_vertex *out, uint32_t count) {
    assert(view);
    if (scenario == 4U) return I915_GPU_ENGINE_ERR_PARAM;
    return i915_tkernel_3d_transform_vertices(model, in, out, count);
}
int i915_tkernel_3d_camera_frame_session_begin(void) { return 0; }
int i915_tkernel_3d_camera_frame_begin(void) { begins++; return 0; }
int i915_tkernel_3d_camera_frame_draw(
    const struct i915_tkernel_3d_camera_vertex *v, uint32_t n,
    const uint16_t *idx, uint32_t count, uint32_t focal, uint32_t near_z) {
    assert(v && idx && n == 4U && count == 6U && focal == 256U && near_z == 96U);
    draws++; return 0;
}
int i915_tkernel_3d_camera_frame_end(void) { ends++; return 0; }
int i915_tkernel_3d_camera_frame_session_end(void) {
    stops++; return scenario == 6U ? I915_GPU_ENGINE_ERR_OS : 0;
}
int tk_dly_tsk(int ms) {
    assert(ms == 1000); holds++; return scenario == 5U ? -1 : 0;
}
int acrn_3d_app_example_run(void);
int main(int argc, char **argv) {
    unsigned i;
    char expected[160];
    assert(argc == 2);
    scenario = (unsigned)atoi(argv[1]);
    if (scenario == 0U) {
        assert(acrn_3d_app_example_run() == 0);
        assert(ticks == (GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TSC_ANCHORS ? 66U : 64U) &&
            transforms == 17U && begins == 16U &&
            draws == 32U && ends == 16U && holds == 16U && stops == 1U);
        if (GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TSC_ANCHORS) {
            assert(strstr(log_text, "FRAME_TSC_ANCHOR_V1: index=0x0000000000000000 tsc=0x0000000000000064"));
            assert(strstr(log_text, "FRAME_TSC_ANCHOR_V1: index=0x0000000000000001 tsc=0x00000000000019C8"));
        } else {
            assert(!strstr(log_text, "FRAME_TSC_ANCHOR_V1:"));
        }
        for (i = 0U; i < 16U; i++) {
            snprintf(expected, sizeof(expected),
                "FRAME_TSC_V1: frame=0x%016X transform=0x0000000000000064 "
                "record=0x0000000000000064 present=0x0000000000000064", i);
            assert(strstr(log_text, expected));
        }
        assert(strstr(log_text, "MODEL_VIEW_V2: complete"));
    } else {
        assert(acrn_3d_app_example_run() ==
            (scenario == 4U ? I915_GPU_ENGINE_ERR_PARAM : I915_GPU_ENGINE_ERR_OS));
        assert(!strstr(log_text, "FRAME_TSC_V1:") && !strstr(log_text, "complete"));
        if (scenario <= 4U) assert(!holds && !stops);
        else if (scenario == 5U) assert(holds == 1U && !stops);
        else if (scenario == 8U || scenario == 9U) assert(holds == 1U && !stops);
        else if (scenario == 10U) assert(!holds && !stops);
        else assert(holds == 16U && stops == (scenario == 6U ? 1U : 0U));
        if (scenario < 4U || scenario == 5U)
            assert(ticks == (GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TSC_ANCHORS ? 5U : 4U) &&
                begins == 1U && draws == 2U && ends == 1U);
        else if (scenario == 4U)
            assert(ticks == (GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TSC_ANCHORS ? 2U : 1U) &&
                !begins && !draws && !ends);
        else if (scenario == 8U || scenario == 9U)
            assert(ticks == 6U && begins == 1U && draws == 2U && ends == 1U);
        else if (scenario == 10U) assert(ticks == 2U && !begins && !draws && !ends);
        else assert(ticks == (GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TSC_ANCHORS ? 66U : 64U) &&
            begins == 16U && draws == 32U && ends == 16U);
    }
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-motion-timing-") as temp:
            path = pathlib.Path(temp)
            (path / "tk").mkdir()
            (path / "tk" / "tkernel.h").write_text(
                "#define E_OK 0\nint tk_dly_tsk(int ms);\n")
            app, cfile, binary = path / "app.c", path / "test.c", path / "test"
            app.write_text(source)
            cfile.write_text(harness)
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), "-I", str(path),
                 "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
                 "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1",
                 "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION=1",
                 "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_TIMING=1",
                 str(cfile), str(app), "-o", str(binary)], check=True)
            for scenario in range(7):
                with self.subTest(scenario=scenario):
                    subprocess.run([str(binary), str(scenario)], check=True)
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), "-I", str(path),
                 "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
                 "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1",
                 "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION=1",
                 "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_TIMING=1",
                 "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_TSC_ANCHORS=1",
                 str(cfile), str(app), "-o", str(binary)], check=True)
            for scenario in range(11):
                with self.subTest(anchors_scenario=scenario):
                    subprocess.run([str(binary), str(scenario)], check=True)

    def test_motion_example_stops_on_failure(self):
        source = r'''
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include "i915_gpu_drv.h"
#include "i915_gpu_engine.h"
#include "i915_tkernel_3d_frame.h"
static unsigned scenario, transforms, sessions, begins, draws, ends, holds, stops, errors, completed;
void cst_puts(const char *text) {
    if (strstr(text, "I915_3D_APP: ERROR:")) errors++;
    if (strstr(text, "MODEL_VIEW_V2: complete") ||
        strstr(text, "MODEL_DRAW_V1: complete")) completed++;
}
void i915_gpu_drv_set_log(i915_gpu_log_fn fn) { assert(fn == cst_puts); }
int i915_gpu_drv_init(void) { return 0; }
int i915_tkernel_3d_transform_vertices(
    const struct i915_tkernel_3d_transform *matrix,
    const struct i915_tkernel_3d_camera_vertex *in,
    struct i915_tkernel_3d_camera_vertex *out, uint32_t count) {
    uint32_t i;
    (void)matrix;
    transforms++;
    if ((scenario == 1U && transforms == 1U) ||
        (scenario == 2U && transforms == 2U) ||
        (scenario == 5U && transforms == 6U))
        return I915_GPU_ENGINE_ERR_PARAM;
    for (i = 0U; i < count; i++) out[i] = in[i];
    return 0;
}
int i915_tkernel_3d_transform_model_view_vertices(
    const struct i915_tkernel_3d_transform *model,
    const struct i915_tkernel_3d_transform *view,
    const struct i915_tkernel_3d_camera_vertex *in,
    struct i915_tkernel_3d_camera_vertex *out, uint32_t count) {
    assert(view);
    return i915_tkernel_3d_transform_vertices(model, in, out, count);
}
int i915_tkernel_3d_camera_frame_session_begin(void) {
    sessions++;
    return scenario == 6U ? I915_GPU_ENGINE_ERR_PARAM : 0;
}
int i915_tkernel_3d_camera_frame_begin(void) { begins++; return 0; }
int i915_tkernel_3d_camera_frame_draw(
    const struct i915_tkernel_3d_camera_vertex *vertices, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count, uint32_t focal, uint32_t near_z) {
    assert(vertices && indices && vertex_count == 4U && index_count == 6U &&
        focal == 256U && near_z == 96U);
    draws++;
    return scenario == 3U && draws == 2U ? I915_GPU_ENGINE_ERR_PARAM : 0;
}
int i915_tkernel_3d_camera_frame_draw_model(
    const struct i915_tkernel_3d_transform *model,
    const struct i915_tkernel_3d_transform *view,
    const struct i915_tkernel_3d_camera_vertex *vertices, uint32_t vertex_count,
    struct i915_tkernel_3d_camera_vertex *scratch, uint32_t scratch_count,
    const uint16_t *indices, uint32_t index_count, uint32_t focal, uint32_t near_z) {
    assert(model && view && vertices && scratch && indices && vertex_count == 4U &&
        scratch_count == 4U && index_count == 6U && focal == 256U && near_z == 96U);
    draws++;
    return scenario == 7U && draws == 2U ? I915_GPU_ENGINE_ERR_PARAM : 0;
}
int i915_tkernel_3d_camera_frame_end(void) {
    ends++;
    return scenario == 4U && ends == 2U ? I915_GPU_ENGINE_ERR_PARAM : 0;
}
int i915_tkernel_3d_camera_frame_session_end(void) { stops++; return 0; }
int tk_dly_tsk(int ms) { assert(ms == 1000); holds++; return 0; }
int acrn_3d_app_example_run(void);
int main(int argc, char **argv) {
    assert(argc == 2);
    scenario = (unsigned)atoi(argv[1]);
    assert(acrn_3d_app_example_run() == I915_GPU_ENGINE_ERR_PARAM);
    assert(!stops && errors == 1U && !completed);
    switch (scenario) {
    case 1: assert(transforms == 1U && !sessions && !begins && !draws && !ends && !holds); break;
    case 2: assert(transforms == 2U && sessions == 1U && !begins && !draws && !ends && !holds); break;
    case 3: assert(transforms == 2U && sessions == 1U && begins == 1U && draws == 2U && !ends && !holds); break;
    case 4: assert(transforms == 3U && sessions == 1U && begins == 2U && draws == 4U && ends == 2U && holds == 1U); break;
    case 5: assert(transforms == 6U && sessions == 1U && begins == 4U && draws == 8U && ends == 4U && holds == 4U); break;
    case 6: assert(transforms == 1U && sessions == 1U && !begins && !draws && !ends && !holds); break;
    case 7: assert(!transforms && sessions == 1U && begins == 1U && draws == 2U && !ends && !holds); break;
    default: assert(0);
    }
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-motion-failure-") as temp:
            path = pathlib.Path(temp)
            (path / "tk").mkdir()
            (path / "tk" / "tkernel.h").write_text(
                "#define E_OK 0\nint tk_dly_tsk(int ms);\n")
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), "-I", str(path),
                 "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
                 "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1",
                 "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION=1",
                 str(cfile), str(ROOT / "acrn_3d_app_example.c"), "-o", str(binary)],
                check=True)
            for scenario in range(1, 7):
                with self.subTest(scenario=scenario):
                    subprocess.run([str(binary), str(scenario)], check=True)
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), "-I", str(path),
                 "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
                 "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1",
                 "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION=1",
                 "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MODEL_DRAW=1",
                 str(cfile), str(ROOT / "acrn_3d_app_example.c"), "-o", str(binary)],
                check=True)
            subprocess.run([str(binary), "7"], check=True)

    def test_camera_stream(self):
        engine = (ROOT / "i915_gpu_engine.c").read_text()
        probe = extract_function((ROOT / "acrn_gpu_direct_test.c").read_text(),
                                 "static int acrn_gpu_camera_stream_probe(")
        frame_probe = extract_function((ROOT / "acrn_gpu_direct_test.c").read_text(),
                                       "static int acrn_gpu_camera_frame_probe(")
        frame_sample = extract_function((ROOT / "acrn_gpu_direct_test.c").read_text(),
                                        "static int acrn_gpu_camera_frame_sample(")
        lifecycle = engine[engine.index("static int gpu_engine_lifecycle_guard("):
                           engine.index("static int gpu_engine_journal_ready(void)")]
        source = (HARNESS + engine_support() + lifecycle +
                  extract_function(engine, "static uint32_t gpu_engine_mocs_offset(") +
                  extract_function(engine, "int i915_gpu_engine_build_csb(") +
                  '\n#include "i915_tkernel_3d_lib.c"\n' + TRIANGLE_CHECKS +
                  '\nstatic void cst_puts(const char *s) { gpu_log(s); }\n' + probe +
                  '\n#if GPU_TEST_3D_RCS_CAMERA_FRAME_PROBE && '
                  '!GPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE\n' + frame_probe +
                  '\n#endif\n#if GPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE\n' +
                  frame_sample + '\n#endif\n')
        main = CASES[:CASES.index("    if (scenario >= 25")] + r'''
    static const struct i915_tkernel_3d_camera_vertex vertices[] = {
        {-128, -128, 256, 0xE04020U}, {128, -128, 256, 0xE04020U},
        {0, -1, 128, 0xE04020U}, {128, -128, 256, 0x20A0E0U},
        {128, 128, 256, 0x20A0E0U}, {0, -1, 128, 0x20A0E0U}
    };
    static const uint16_t indices[] = {
        0,1,2, 3,4,5, 0,1,2, 3,4,5, 0,1,2, 3,4,5,
        0,1,2, 3,4,5, 0,1,2, 3,4,5, 0,1,2, 3,4,5
    };
    uint32_t i;
    memset(dma, 0xA5, 0x800000);
    regs[0xC000 / 4] = 1U;
    regs[0x209C / 4] = 0x200U;
    regs[0x2234 / 4] = 1U;
    setup_camera_isolation_scanout();
    if (scenario == 413) {
        static uint16_t many_indices[3U * 1025U];
        static struct i915_tkernel_3d_triangle_input output[1025];
        struct i915_tkernel_3d_triangle_input guard;
        uint32_t count = 0U;
        for (i = 0U; i < 3U * 1025U; i++)
            many_indices[i] = i % 3U;
        memset(&output[1024], 0xA5, sizeof(output[1024]));
        guard = output[1024];
        assert(tk3d_prepare_perspective_mesh_bounded(vertices, 6U, many_indices,
            3U * 1024U, 256U, 96U, output, &count, 3072U, 3075U, 1024U) == 0);
        assert(count == 1024U && !memcmp(&output[1024], &guard, sizeof(guard)));
        assert(tk3d_prepare_perspective_mesh_bounded(vertices, 6U, many_indices,
            3U * 1025U, 256U, 96U, output, &count, 3072U, 3075U, 1024U) != 0);
        assert(!memcmp(&output[1024], &guard, sizeof(guard)) && !submits && !writes);
        assert(tk3d_prepare_perspective_mesh(vertices, 6U, many_indices,
            3U * 1024U, 256U, 96U, output, &count) != 0);
        assert(munmap(dma, 0x800000) == 0 && munmap(directory, 12288) == 0 &&
            munmap(alias, 0x800000) == 0);
        return 0;
    }
#if GPU_TEST_3D_RCS_CAMERA_FRAME_API
#if GPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE
    if (scenario >= 455 && scenario <= 463) {
        expected_stream_vertices = 3U;
        result = acrn_gpu_camera_frame_sample();
        if (scenario == 455) {
            assert(result == 0 && submits == 8U && hdmi_vblanks == 9U &&
                clear_delays == 7U && clear_presents == 1U &&
                tk3d_camera_repeat.triangle_count == 4U &&
                tk3d_camera_repeat.token == 8U &&
                tk3d_camera_repeat.csb_head == 3U &&
                tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_STOPPED);
        } else if (scenario == 456) {
            assert(result != 0 && submits == 2U && hdmi_vblanks == 1U &&
                clear_delays == 0U && clear_presents == 0U &&
                tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_FAILED);
        } else if (scenario == 457) {
            assert(result != 0 && submits == 2U && hdmi_vblanks == 2U &&
                clear_delays == 1U && clear_presents == 0U);
        } else if (scenario == 458) {
            assert(result != 0 && submits == 3U && hdmi_vblanks == 2U &&
                clear_delays == 1U && clear_presents == 0U &&
                tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_FAILED);
        } else if (scenario == 459 || scenario == 460) {
            assert(result != 0 && submits == (scenario == 459 ? 4U : 5U) &&
                hdmi_vblanks == (scenario == 459 ? 3U : 4U) &&
                clear_delays == (scenario == 459 ? 2U : 3U) &&
                clear_presents == 0U &&
                tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_FAILED);
        } else if (scenario == 461) {
            assert(result != 0 && submits == 6U && hdmi_vblanks == 5U &&
                clear_delays == 4U && clear_presents == 0U &&
                tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_FAILED);
        } else {
            assert(result != 0 && submits == (scenario == 462 ? 7U : 8U) &&
                hdmi_vblanks == (scenario == 462 ? 6U : 7U) &&
                clear_delays == (scenario == 462 ? 5U : 6U) &&
                clear_presents == 0U &&
                tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_FAILED);
        }
        goto done;
    }
#endif
#if GPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED
    if (scenario >= 450 && scenario <= 454) {
        static const struct i915_tkernel_3d_camera_vertex near_vertices[3] = {
            {-128, -128, 256, 0xE04020U}, {128, -128, 256, 0xE04020U},
            {0, 128, 256, 0xE04020U}
        };
        static const struct i915_tkernel_3d_camera_vertex far_vertices[3] = {
            {-200, -256, 512, 0x20A0E0U}, {312, -256, 512, 0x20A0E0U},
            {56, 256, 512, 0x20A0E0U}
        };
        static const struct i915_tkernel_3d_camera_vertex small_vertices[3] = {
            {-2, -2, 256, 0xE04020U}, {2, -2, 256, 0xE04020U},
            {0, 2, 256, 0xE04020U}
        };
        static const uint16_t bad_indices[6] = {0, 1, 2, 0, 1, 3};
        static uint16_t many_indices[3U * 1025U];
        for (i = 0U; i < 3U * 1025U; i++)
            many_indices[i] = i % 3U;
        expected_stream_vertices = 3U;
        assert(i915_tkernel_3d_camera_frame_session_begin() == 0);
        assert(i915_tkernel_3d_camera_frame_begin() == 0);
        previous_writes = writes;
        if (scenario == 450) {
            assert(i915_tkernel_3d_camera_frame_draw(near_vertices, 3U, many_indices,
                3U, 256U, 96U) == 0);
            assert(i915_tkernel_3d_camera_frame_draw(far_vertices, 3U, bad_indices,
                6U, 256U, 96U) != 0);
            assert(tk3d_camera_frame.triangle_count == 1U);
            assert(i915_tkernel_3d_camera_frame_draw(far_vertices, 3U, many_indices,
                3U, 256U, 96U) == 0);
            assert(submits == 1U && writes == previous_writes && hdmi_vblanks == 1U);
            assert(i915_tkernel_3d_camera_frame_end() == 0 && submits == 2U &&
                tk3d_camera_repeat.triangle_count == 2U && hdmi_vblanks == 2U);
            assert(i915_tkernel_3d_camera_frame_begin() == 0);
            assert(i915_tkernel_3d_camera_frame_draw(far_vertices, 3U, many_indices,
                3U, 256U, 96U) == 0);
            assert(i915_tkernel_3d_camera_frame_draw(near_vertices, 3U, many_indices,
                3U, 256U, 96U) == 0);
            assert(submits == 2U);
            assert(i915_tkernel_3d_camera_frame_end() == 0 && submits == 3U &&
                tk3d_camera_repeat.triangle_count == 2U && hdmi_vblanks == 3U);
        } else if (scenario == 451) {
            assert(i915_tkernel_3d_camera_frame_draw(small_vertices, 3U, many_indices,
                3U * 500U, 256U, 96U) == 0);
            assert(i915_tkernel_3d_camera_frame_draw(small_vertices, 3U, many_indices,
                3U * 525U, 256U, 96U) != 0);
            assert(tk3d_camera_frame.triangle_count == 500U);
            assert(i915_tkernel_3d_camera_frame_draw(small_vertices, 3U, many_indices,
                3U * 524U, 256U, 96U) == 0);
            assert(submits == 1U && writes == previous_writes &&
                tk3d_camera_frame.triangle_count == 1024U);
            assert(i915_tkernel_3d_camera_frame_end() == 0 &&
#if GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT
                submits == 2U &&
#else
                submits == 87U &&
#endif
                hdmi_vblanks == 2U);
        } else if (scenario == 454) {
            assert(i915_tkernel_3d_camera_frame_draw(far_vertices, 3U, many_indices,
                36U, 256U, 96U) == 0);
            assert(i915_tkernel_3d_camera_frame_draw(near_vertices, 3U, many_indices,
                3U, 256U, 96U) == 0);
            assert(submits == 1U && writes == previous_writes);
            assert(i915_tkernel_3d_camera_frame_end() == 0 &&
                submits == (GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT ? 2U : 3U) &&
                tk3d_camera_repeat.triangle_count ==
                    (GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT ? 13U : 1U) &&
                hdmi_vblanks == 2U);
        } else {
            assert(i915_tkernel_3d_camera_frame_draw(small_vertices, 3U, many_indices,
                39U, 256U, 96U) == 0);
            assert(submits == 1U && writes == previous_writes);
            if (scenario == 452)
                tk3d_camera_repeat.token =
                    GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT ?
                    UINT32_MAX : UINT32_MAX - 1U;
            assert(i915_tkernel_3d_camera_frame_end() != 0);
            assert(submits == (scenario == 452 ? 1U :
                GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT ? 2U : 3U) &&
                hdmi_vblanks == 1U &&
                tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_FAILED);
            assert(i915_tkernel_3d_camera_frame_end() != 0);
            assert(i915_tkernel_3d_camera_frame_session_end() != 0);
            goto done;
        }
        assert(i915_tkernel_3d_camera_frame_session_end() == 0);
        goto done;
    }
#endif
#if GPU_TEST_3D_RCS_CAMERA_BATCH_PROBE
    if (scenario == 440 || scenario == 441 || scenario == 443) {
        expected_stream_vertices = 3U;
        result = tk3d_camera_batch_probe();
        if (scenario == 440)
            assert(result == 0 && submits == 3U && hdmi_vblanks == 4U &&
                clear_delays == 2U && clear_presents == 1U &&
                tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_STOPPED);
        else if (scenario == 441)
            assert(result != 0 && submits == 2U && hdmi_vblanks == 1U &&
                clear_delays == 0U && clear_presents == 0U &&
                tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_FAILED);
        else
            assert(result != 0 && submits == 2U && hdmi_vblanks == 2U &&
                clear_delays == 1U && clear_presents == 0U &&
                tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_FAILED);
        goto done;
    }
    if (scenario == 442) {
        static const struct i915_tkernel_3d_camera_vertex valid[3] = {
            {-128, -128, 256, 0xE04020U}, {128, -128, 256, 0xE04020U},
            {0, 128, 256, 0xE04020U}
        };
        static const struct i915_tkernel_3d_camera_vertex invalid[3] = {
            {-128, -128, 256, 0xE04020U}, {128, -128, 256, 0x20A0E0U},
            {0, 128, 256, 0xE04020U}
        };
        expected_stream_vertices = 3U;
        assert(i915_tkernel_3d_camera_frame_session_begin() == 0);
        previous_writes = writes;
        assert(tk3d_camera_batch_probe_frame(valid, invalid) != 0);
        assert(submits == 1U && writes == previous_writes &&
            tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_READY);
        assert(i915_tkernel_3d_camera_frame_session_end() == 0);
        goto done;
    }
#endif
#if GPU_TEST_3D_RCS_CAMERA_FRAME_PROBE && !GPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE
    if (scenario >= 430 && scenario <= 432) {
        expected_stream_vertices = 3U;
        result = acrn_gpu_camera_frame_probe();
        if (scenario == 430)
            assert(result == 0 && submits ==
                (GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT ? 7U :
                 GPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED ? 175U : 177U) &&
                hdmi_vblanks == (GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT ? 8U : 6U) &&
                clear_delays == (GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT ? 6U : 4U) &&
                clear_presents == 1U &&
                tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_STOPPED
#if GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT
                && tk3d_camera_repeat.token == 7U &&
                tk3d_camera_repeat.csb_head == tk3d_camera_csb.head &&
                camera_repeat_initial_csb_head_logs == 1U &&
                camera_repeat_csb_head_logs == 6U
#endif
                );
#if GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT
        if (scenario == 430) {
            unsigned previous_submits = submits;
            unsigned previous_writes = writes;
            assert(tk3d_camera_stream.phase == TK3D_CAMERA_STREAM_STOPPED &&
                tk3d_camera_stream.dma == (volatile uint8_t *)alias &&
                tk3d_camera_stream.generation == i915_gpu_drv_get_generation() &&
                tk3d_camera_stream.memory.stolen_phys == I915_GPU_ENGINE_ACRN_DMA_BASE &&
                tk3d_camera_stream.memory.reserved_bytes == I915_GPU_ENGINE_ACRN_DMA_BYTES);
            assert(i915_tkernel_3d_camera_frame_session_begin() != 0);
            assert(submits == previous_submits && writes == previous_writes);
        }
#endif
        else if (scenario == 431)
            assert(result != 0 && submits == 3U && hdmi_vblanks == 1U &&
                clear_delays == 0U && clear_presents == 0U &&
                tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_FAILED);
        else
            assert(result != 0 && submits == 3U && hdmi_vblanks == 2U &&
                clear_delays == 1U && clear_presents == 0U);
        goto done;
    }
#endif
    if (scenario >= 420 && scenario <= 425) {
        static const struct i915_tkernel_3d_camera_vertex near_vertices[3] = {
            {-128, -128, 256, 0xE04020U}, {128, -128, 256, 0xE04020U},
            {0, 128, 256, 0xE04020U}
        };
        static const struct i915_tkernel_3d_camera_vertex far_vertices[3] = {
            {-200, -256, 512, 0x20A0E0U}, {312, -256, 512, 0x20A0E0U},
            {56, 256, 512, 0x20A0E0U}
        };
        static const struct i915_tkernel_3d_camera_vertex small_vertices[3] = {
            {-2, -2, 256, 0xE04020U}, {2, -2, 256, 0xE04020U},
            {0, 2, 256, 0xE04020U}
        };
        static const struct i915_tkernel_3d_camera_vertex clipped_vertices[3] = {
            {-2, -2, 2, 0xE04020U}, {2, -2, 4, 0xE04020U},
            {0, 2, 4, 0xE04020U}
        };
        static uint16_t many_indices[3U * 1025U];
        for (i = 0U; i < 3U * 1025U; i++)
            many_indices[i] = i % 3U;
        expected_stream_vertices = 3U;
        assert(i915_tkernel_3d_camera_frame_session_begin() == 0);
        assert(submits == 1U && hdmi_vblanks == 1U);
        assert(i915_tkernel_3d_camera_stream_end() != 0);
        assert(i915_tkernel_3d_camera_frame_begin() == 0);
        assert(i915_tkernel_3d_camera_frame_begin() != 0);
        assert(i915_tkernel_3d_camera_frame_end() != 0);
        assert(i915_tkernel_3d_camera_frame_session_end() != 0);
        previous_writes = writes;
        assert(i915_tkernel_3d_camera_frame_draw(near_vertices, 3U, many_indices,
            3U, 0U, 96U) != 0);
        assert(submits == 1U && writes == previous_writes);
        if (scenario == 420) {
            assert(i915_tkernel_3d_camera_frame_draw(near_vertices, 3U, many_indices,
                3U, 256U, 96U) == 0);
            assert(i915_tkernel_3d_camera_frame_draw(far_vertices, 3U, many_indices,
                3U, 256U, 96U) == 0);
            assert(submits == 3U && hdmi_vblanks == 1U && camera_reuse_ready == 1U);
            assert(i915_tkernel_3d_camera_frame_end() == 0 && hdmi_vblanks == 2U);
            assert(i915_tkernel_3d_camera_frame_begin() == 0);
            assert(i915_tkernel_3d_camera_frame_draw(far_vertices, 3U, many_indices,
                3U, 256U, 96U) == 0);
            assert(i915_tkernel_3d_camera_frame_draw(near_vertices, 3U, many_indices,
                3U, 256U, 96U) == 0);
            assert(submits == 5U && hdmi_vblanks == 2U && camera_reuse_ready == 2U);
            assert(i915_tkernel_3d_camera_frame_end() == 0 && hdmi_vblanks == 3U);
        } else if (scenario == 421) {
            assert(i915_tkernel_3d_camera_frame_draw(small_vertices, 3U, many_indices,
                3U * 1025U, 256U, 96U) != 0);
            assert(submits == 1U && writes == previous_writes);
            assert(i915_tkernel_3d_camera_frame_draw(small_vertices, 3U, many_indices,
                3U * 1024U, 256U, 96U) == 0);
            assert(submits == 87U && hdmi_vblanks == 1U &&
                tk3d_camera_frame.triangle_count == 1024U);
            previous_writes = writes;
            assert(i915_tkernel_3d_camera_frame_draw(small_vertices, 3U, many_indices,
                3U, 256U, 96U) != 0);
            assert(submits == 87U && writes == previous_writes);
            assert(i915_tkernel_3d_camera_frame_end() == 0 && hdmi_vblanks == 2U);
        } else if (scenario == 422) {
            assert(i915_tkernel_3d_camera_frame_draw(small_vertices, 3U, many_indices,
                36U, 256U, 96U) == 0);
            previous_writes = writes;
            assert(i915_tkernel_3d_camera_frame_draw(small_vertices, 3U, many_indices,
                3U * 1013U, 256U, 96U) != 0);
            assert(submits == 2U && writes == previous_writes &&
                tk3d_camera_frame.triangle_count == 12U);
            assert(i915_tkernel_3d_camera_frame_draw(clipped_vertices, 3U, many_indices,
                3U * 507U, 128U, 3U) != 0);
            assert(submits == 2U && writes == previous_writes &&
                tk3d_camera_frame.triangle_count == 12U);
            assert(i915_tkernel_3d_camera_frame_end() == 0);
        } else if (scenario == 423) {
            assert(i915_tkernel_3d_camera_frame_draw(near_vertices, 3U, many_indices,
                3U, 256U, 96U) == 0);
            assert(i915_tkernel_3d_camera_frame_draw(far_vertices, 3U, many_indices,
                3U, 256U, 96U) != 0);
            assert(submits == 3U && hdmi_vblanks == 1U &&
                tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_FAILED);
            assert(i915_tkernel_3d_camera_frame_end() != 0);
            assert(i915_tkernel_3d_camera_frame_session_end() != 0);
            goto done;
        } else if (scenario == 424) {
            tk3d_camera_repeat.token = UINT32_MAX - 1U;
            assert(i915_tkernel_3d_camera_frame_draw(small_vertices, 3U, many_indices,
                39U, 256U, 96U) != 0);
            assert(submits == 1U && writes == previous_writes &&
                tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_FAILED);
            goto done;
        } else {
            assert(i915_tkernel_3d_camera_frame_draw(small_vertices, 3U, many_indices,
                3U, 256U, 96U) == 0);
            assert(i915_tkernel_3d_camera_frame_end() == 0);
        }
        assert(i915_tkernel_3d_camera_frame_session_end() == 0);
        assert(tk3d_camera_frame.phase == TK3D_CAMERA_FRAME_STOPPED);
        goto done;
    }
#endif
#if GPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE
    if (scenario == 414 || scenario == 415 || scenario == 416) {
        expected_stream_vertices = 3U;
        result = tk3d_camera_depth_accumulation_probe();
        assert(submits == (scenario == 416 ? 2U : 3U));
        if (scenario == 414) {
            assert(result == 0 && hdmi_vblanks == 3U && clear_presents == 1U &&
                tk3d_camera_stream.phase == TK3D_CAMERA_STREAM_STOPPED);
        } else {
            assert(result != 0 && hdmi_vblanks == 1U && clear_presents == 0U &&
                tk3d_camera_stream.phase == TK3D_CAMERA_STREAM_FAILED);
        }
        goto done;
    }
#endif
    if (scenario == 409 || scenario == 410) {
        expected_stream_vertices = 18U;
        result = acrn_gpu_camera_stream_probe();
        if (scenario == 409) {
            assert(result == 0 && submits == 4U && clear_delays == 4U &&
                clear_presents == 1U && clear_passes == 1U);
        } else {
            assert(result != 0 && submits == 2U && clear_delays == 1U &&
                clear_presents == 0U &&
                tk3d_camera_stream.phase == TK3D_CAMERA_STREAM_FAILED);
        }
        goto done;
    }
    assert(i915_tkernel_3d_camera_stream_draw(vertices, 6U, indices, 3U, 256U, 96U) != 0);
    assert(i915_tkernel_3d_camera_stream_begin() == 0);
    assert(i915_tkernel_3d_camera_stream_begin() != 0);
    previous_writes = writes;
    assert(i915_tkernel_3d_execute_rcs_store_once() != 0);
    assert(i915_tkernel_3d_camera_stream_draw(vertices, 6U, indices, 3U, 0U, 96U) != 0);
    assert(writes == previous_writes && submits == 0U);
    if (scenario == 404) {
        assert(i915_tkernel_3d_camera_stream_end() == 0);
        assert(!submits);
    } else {
        expected_stream_vertices = scenario == 400 ? 3U : scenario == 408 ? 36U : 6U;
        result = i915_tkernel_3d_camera_stream_draw(vertices, 6U, indices,
            expected_stream_vertices, 256U, 96U);
        if (scenario == 406) {
            assert(result != 0 && submits == 1U && hdmi_starts == 0U &&
                tk3d_camera_stream.phase == TK3D_CAMERA_STREAM_FAILED);
            assert(i915_tkernel_3d_camera_stream_end() != 0);
            goto done;
        }
        assert(result == 0 && submits == 1U && hdmi_vblanks == 1U && !clear_delays);
        assert(tk3d_camera_repeat.pristine && tk3d_camera_repeat.token == 1U);
        if (scenario == 411) {
            assert(mmap(dma, 0x800000, PROT_READ | PROT_WRITE,
                MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0) == dma);
            memset(dma, 0x5A, 0x800000);
        }
        for (i = 2U; i <= 9U; i++) {
            uint32_t index_count = i & 1U ? 3U : 6U;
            if (scenario == 412 && i == 2U) {
                tk3d_camera_stream.dma = NULL;
                previous_writes = writes;
                assert(i915_tkernel_3d_camera_stream_draw(vertices, 6U, indices,
                    3U, 256U, 96U) != 0);
                assert(writes == previous_writes && submits == 1U &&
                    tk3d_camera_stream.phase == TK3D_CAMERA_STREAM_FAILED);
                assert(i915_tkernel_3d_camera_stream_end() != 0);
                break;
            }
            if (scenario == 407 && i == 2U) {
                stream_generation_changed = 1U;
                previous_writes = writes;
                assert(i915_tkernel_3d_camera_stream_draw(vertices, 6U, indices,
                    3U, 256U, 96U) != 0);
                assert(writes == previous_writes && submits == 1U);
                assert(i915_tkernel_3d_camera_stream_end() != 0);
                break;
            }
            if (scenario == 405 && i == 2U) {
                tk3d_camera_repeat.token = UINT32_MAX;
                previous_writes = writes;
                assert(i915_tkernel_3d_camera_stream_draw(vertices, 6U, indices,
                    3U, 256U, 96U) != 0);
                assert(writes == previous_writes && submits == 1U);
                assert(i915_tkernel_3d_camera_stream_end() != 0);
                break;
            }
            result = i915_tkernel_3d_camera_stream_draw(vertices, 6U, indices,
                index_count, 256U, 96U);
            if (scenario == 403 && i == 2U) {
                assert(result != 0 && submits == 2U &&
                    tk3d_camera_stream.phase == TK3D_CAMERA_STREAM_FAILED);
                previous_writes = writes;
                assert(i915_tkernel_3d_camera_stream_draw(vertices, 6U, indices,
                    3U, 256U, 96U) != 0);
                assert(writes == previous_writes && submits == 2U);
                assert(i915_tkernel_3d_camera_stream_end() != 0);
                break;
            }
            assert(result == 0 && submits == i && tk3d_camera_repeat.token == i);
            assert(tk3d_camera_repeat.triangle_count == index_count / 3U);
            assert(hdmi_vblanks == i && !clear_delays);
            if (i == 2U) {
                previous_writes = writes;
                assert(i915_tkernel_3d_camera_stream_draw(vertices, 6U, indices,
                    3U, 0U, 96U) != 0);
                assert(writes == previous_writes && submits == i &&
                    tk3d_camera_stream.phase == TK3D_CAMERA_STREAM_ACTIVE);
            }
            if (scenario == 402 && i == 2U) {
                volatile uint32_t *completion = (volatile uint32_t *)
                    ((uintptr_t)dma + tk3d_camera_replay6.completion);
                completion[0] ^= 1U;
                previous_writes = writes;
                assert(i915_tkernel_3d_camera_stream_draw(vertices, 6U, indices,
                    3U, 256U, 96U) != 0);
                assert(writes == previous_writes && submits == 2U);
                assert(i915_tkernel_3d_camera_stream_draw(vertices, 6U, indices,
                    3U, 256U, 96U) != 0);
                assert(i915_tkernel_3d_camera_stream_end() != 0);
                break;
            }
        }
        if (scenario != 402 && scenario != 403 && scenario != 405 && scenario != 407 &&
            scenario != 412) {
            assert(i915_tkernel_3d_camera_stream_end() == 0);
            assert(clear_presents == 1U && clear_passes == 1U);
        }
        if (scenario == 411) {
            const uint32_t *unrelated = dma;
            for (i = 0U; i < 0x800000U / sizeof(*unrelated); i++)
                assert(unrelated[i] == 0x5A5A5A5AU);
        }
    }
done:
    assert(i915_tkernel_3d_camera_stream_begin() != 0);
    assert(i915_tkernel_3d_camera_stream_draw(vertices, 6U, indices, 3U, 256U, 96U) != 0);
    assert(munmap(dma, 0x800000) == 0);
    assert(munmap(directory, 12288) == 0);
    assert(munmap(alias, 0x800000) == 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-camera-stream-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source + "\n#ifndef COMPILE_I386\n" + main +
                             "\n#else\nint test_probe_call(void) "
                             "{\n#if GPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE\n"
                             "  if (0) return acrn_gpu_camera_stream_probe();\n"
                             "  return tk3d_camera_depth_accumulation_probe();\n"
                             "#elif GPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE\n"
                             "  if (0) return acrn_gpu_camera_stream_probe();\n"
                             "  return acrn_gpu_camera_frame_sample();\n"
                             "#elif GPU_TEST_3D_RCS_CAMERA_FRAME_PROBE\n"
                             "  if (0) return acrn_gpu_camera_stream_probe();\n"
                             "  return acrn_gpu_camera_frame_probe();\n"
                             "#elif GPU_TEST_3D_RCS_CAMERA_BATCH_PROBE\n"
                             "  if (0) return acrn_gpu_camera_stream_probe();\n"
                             "  return tk3d_camera_batch_probe();\n"
                             "#else\n  return acrn_gpu_camera_stream_probe();\n"
                             "#endif\n}\n#endif\n")
            options = ["-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                       "-ffunction-sections", "-fdata-sections", "-I", str(ROOT),
                       "-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX=1",
                       "-DGPU_TEST_3D_RCS_CAMERA_FULL_RING=1",
                       "-DGPU_TEST_3D_RCS_CAMERA_REARM_PROBE=1",
                       "-DGPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE=1",
                       "-DGPU_TEST_3D_RCS_CAMERA_STREAM_API=1",
                       "-DGPU_TEST_3D_RCS_CAMERA_STREAM_PROBE=1"]
            subprocess.run(["cc", *options, str(cfile), "-Wl,--gc-sections",
                            "-o", str(binary)], check=True)
            for scenario in (400, 401, 402, 403, 404, 405, 406, 407, 408, 409, 410, 411, 412, 413):
                with self.subTest(scenario=scenario):
                    subprocess.run([str(binary), str(scenario)], check=True, timeout=120)
            subprocess.run(["cc", *options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "test.o")], check=True)
            probe_options = [option for option in options
                             if option != "-DGPU_TEST_3D_RCS_CAMERA_STREAM_PROBE=1"]
            probe_options.append("-DGPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE=1")
            subprocess.run(["cc", *probe_options, str(cfile), "-Wl,--gc-sections",
                            "-o", str(binary)], check=True)
            for scenario in (414, 415, 416):
                with self.subTest(scenario=scenario):
                    subprocess.run([str(binary), str(scenario)], check=True, timeout=120)
            subprocess.run(["cc", *probe_options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "probe.o")], check=True)
            frame_options = [option for option in options
                             if option != "-DGPU_TEST_3D_RCS_CAMERA_STREAM_PROBE=1"]
            frame_options.append("-DGPU_TEST_3D_RCS_CAMERA_FRAME_API=1")
            subprocess.run(["cc", *frame_options, str(cfile), "-Wl,--gc-sections",
                            "-o", str(binary)], check=True)
            for scenario in (420, 421, 422, 423, 424, 425):
                with self.subTest(scenario=scenario):
                    subprocess.run([str(binary), str(scenario)], check=True, timeout=180)
            subprocess.run(["cc", *frame_options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "frame.o")], check=True)
            frame_probe_options = frame_options + ["-DGPU_TEST_3D_RCS_CAMERA_FRAME_PROBE=1"]
            subprocess.run(["cc", *frame_probe_options, str(cfile), "-Wl,--gc-sections",
                            "-o", str(binary)], check=True)
            for scenario in (430, 431, 432):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=180)
            subprocess.run(["cc", *frame_probe_options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "frame-probe.o")], check=True)
            batch_probe_options = frame_options + ["-DGPU_TEST_3D_RCS_CAMERA_BATCH_PROBE=1"]
            subprocess.run(["cc", *batch_probe_options, str(cfile), "-Wl,--gc-sections",
                            "-o", str(binary)], check=True)
            for scenario in (440, 441, 442, 443):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=120)
            subprocess.run(["cc", *batch_probe_options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "batch-probe.o")], check=True)
            deferred_options = frame_options + ["-DGPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED=1"]
            subprocess.run(["cc", *deferred_options, str(cfile), "-Wl,--gc-sections",
                            "-o", str(binary)], check=True)
            for scenario in (450, 451, 452, 453, 454):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=180)
            deferred_probe_options = deferred_options + ["-DGPU_TEST_3D_RCS_CAMERA_FRAME_PROBE=1"]
            subprocess.run(["cc", *deferred_probe_options, str(cfile), "-Wl,--gc-sections",
                            "-o", str(binary)], check=True)
            subprocess.run([str(binary), "430"], check=True, timeout=180)
            subprocess.run(["cc", *deferred_probe_options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "deferred-probe.o")], check=True)
            single_submit_options = deferred_options + [
                "-DGPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT=1",
                "-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES=1",
                "-DGPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES=1",
                "-DGPU_TEST_3D_RCS_CAMERA_MESH_DEMO=1"]
            single_submit_scenario_options = deferred_options + [
                "-DGPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT=1"]
            single_submit_source = cfile.read_text()
            cfile.write_text(single_submit_source.replace(
                "#define _GNU_SOURCE\n", "#define _GNU_SOURCE\n#include <stdio.h>\n", 1).replace(
                "static void gpu_engine_log_hex(const char *s, uint32_t value) {",
                "static void gpu_engine_log_hex(const char *s, uint32_t value) { "
                "if (strstr(s, \"camera frame 6\") != NULL) "
                "fprintf(stderr, \"%s=0x%x\\n\", s, value);", 1).replace(
                "static void gpu_log(const char *s) {",
                "static void gpu_log(const char *s) { fputs(s, stderr);", 1))
            subprocess.run(["cc", *single_submit_scenario_options, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (450, 451, 452, 453, 454):
                with self.subTest(single_submit_scenario=scenario):
                    subprocess.run([str(binary), str(scenario)], check=True, timeout=180)
            cfile.write_text(single_submit_source)
            app_options = ["-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                           "-ffunction-sections", "-fdata-sections", "-I", str(ROOT),
                           "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1"]
            subprocess.run(["cc", *app_options, str(cfile), "-Wl,--gc-sections",
                            "-o", str(binary)], check=True)
            for scenario in (450, 451, 452, 453, 454):
                with self.subTest(application_profile_scenario=scenario):
                    subprocess.run([str(binary), str(scenario)], check=True, timeout=180)
            subprocess.run(["cc", *app_options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "application.o")], check=True)
            subprocess.run(["cc", *single_submit_options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "single-submit.o")], check=True)
            single_submit_probe_options = [
                option for option in options
                if not option.startswith("-DGPU_TEST_3D_RCS_")]
            single_submit_probe_options.append(
                "-DGPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT_PROBE=1")
            subprocess.run(["cc", *single_submit_probe_options, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (430, 452, 453, 454):
                with self.subTest(single_submit_probe_scenario=scenario):
                    subprocess.run([str(binary), str(scenario)], check=True, timeout=180)
            subprocess.run(["cc", *single_submit_probe_options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "single-submit-probe.o")],
                           check=True)
            sample_options = ["-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                              "-ffunction-sections", "-fdata-sections", "-I", str(ROOT),
                              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE=1"]
            subprocess.run(["cc", *sample_options, str(cfile), "-Wl,--gc-sections",
                            "-o", str(binary)], check=True)
            for scenario in (455, 456, 457, 458, 459, 460, 461, 462, 463):
                with self.subTest(camera_frame_sample_scenario=scenario):
                    subprocess.run([str(binary), str(scenario)], check=True, timeout=180)
            subprocess.run(["cc", *sample_options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "sample.o")], check=True)
            app_sample_options = sample_options + [
                "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1"]
            subprocess.run(["cc", *app_sample_options, str(cfile), "-Wl,--gc-sections",
                            "-o", str(binary)], check=True)
            for scenario in (455, 456, 457, 458, 459, 460, 461, 462, 463):
                with self.subTest(application_sample_scenario=scenario):
                    subprocess.run([str(binary), str(scenario)], check=True, timeout=180)
            subprocess.run(["cc", *app_sample_options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "application-sample.o")],
                           check=True)

    def test_camera_ring_segment_wrap(self):
        source = r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#define GPU_TEST_PAGE_SIZE 4096U
#define I915_GPU_ENGINE_ERR_STATE -1
static void gpu_log(const char *text) { (void)text; }
'''
        source += extract_function(
            (ROOT / "i915_tkernel_3d_lib.c").read_text(),
            "static int tk3d_camera_build_ring_segment(")
        source += r'''
int main(void) {
    uint32_t ring[4096], saved[4096], segment[20] = {0}, tail, i;
    segment[0] = 0x7a000004U;
    segment[4] = UINT32_MAX;
    segment[6] = 0x18800101U;
    segment[14] = 0x7a000004U;
    for (i = 0U; i < 4096U; i++) ring[i] = 0x12345678U;
    tail = 999U;
    assert(tk3d_camera_build_ring_segment(ring, 16384U, 16344U, 16344U,
        segment, 0x1000U, 0x2000U, 0x3000U, 7U, &tail) == 0);
    assert(tail == 40U);
    assert(ring[4086] == 0x7a000004U && ring[4088] == 0x1000U);
    assert(ring[4093] == 0x2000U && ring[6] == 0x3000U && ring[8] == 7U);
    assert(ring[4085] == 0x12345678U && ring[10] == 0x12345678U);
    memcpy(saved, ring, sizeof(ring));
    tail = 999U;
    assert(tk3d_camera_build_ring_segment(ring, 16384U, 0U, 8U,
        segment, 0x1000U, 0x2000U, 0x3000U, 7U, &tail) != 0);
    assert(tk3d_camera_build_ring_segment(ring, 4096U, 4080U, 4080U,
        segment, 0x1000U, 0x2000U, 0x3000U, 7U, &tail) != 0);
    assert(tk3d_camera_build_ring_segment(ring, 16384U, 0U, 0U,
        segment, 0x1000U, 0x2000U, 0x3000U, 0U, &tail) != 0);
    assert(tail == 999U && !memcmp(ring, saved, sizeof(ring)));
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-camera-ring-segment-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra",
                            "-Werror", str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_camera_payload_page_reinitialization(self):
        source = r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#define GPU_TEST_PAGE_SIZE 4096U
#define I915_GPU_ENGINE_ERR_PARAM -1
#define I915_GPU_ENGINE_ERR_STATE -2
static void gpu_log(const char *text) { (void)text; }
'''
        source += extract_function(
            (ROOT / "i915_tkernel_3d_lib.c").read_text(),
            "static int tk3d_camera_reset_payload_page(")
        source += r'''
int main(void) {
    uint32_t pages[1026], image[1024], i;
    pages[0] = 123U;
    pages[1025] = 456U;
    for (i = 0U; i < 1024U; i++) image[i] = i + 42U;
    assert(tk3d_camera_reset_payload_page(pages + 1U, NULL, 0x3f800000U) == 0);
    for (i = 0U; i < 1024U; i++) assert(pages[i + 1U] == 0x3f800000U);
    assert(tk3d_camera_reset_payload_page(pages + 1U, image, 0U) == 0);
    for (i = 0U; i < 1024U; i++) assert(pages[i + 1U] == image[i]);
    assert(tk3d_camera_reset_payload_page(pages + 1U, NULL, 0U) == 0);
    for (i = 0U; i < 1024U; i++) assert(pages[i + 1U] == 0U);
    assert(pages[0] == 123U && pages[1025] == 456U);
    assert(tk3d_camera_reset_payload_page(NULL, NULL, 0U) != 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-camera-reset-page-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra",
                            "-Werror", str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_runtime_vertex_patch_for_changing_meshes(self):
        source = r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#define TK3D_RUNTIME_MAX_TRIANGLES 12U
#define TK3D_VS_CAPTURE_BYTES 1280U
#define GPU_TEST_PAGE_SIZE 4096U
#define I915_GPU_ENGINE_ERR_STATE -1
static void gpu_log(const char *text) { (void)text; }
'''
        source += extract_function(
            (ROOT / "i915_tkernel_3d_lib.c").read_text(),
            "static int tk3d_patch_runtime_vertices(")
        source += r'''
int main(void) {
    uint32_t batch[1024] = {0}, page[1024] = {0}, vertices[288];
    uint32_t saved_batch[1024], saved_page[1024], i;
    for (i = 0U; i < 288U; i++) vertices[i] = i + 1U;
    batch[4] = 0x78080003U;
    batch[8] = 96U;
    batch[12] = 0x7b000005U;
    batch[14] = 3U;
    assert(tk3d_patch_runtime_vertices(batch, page, 4U, 12U, 32U,
                                      vertices, 6U, 1U) == 0);
    assert(batch[8] == 576U && batch[14] == 18U);
    assert(!memcmp(page + 8U, vertices, 576U));
    assert(tk3d_patch_runtime_vertices(batch, page, 4U, 12U, 32U,
                                      vertices, 12U, 6U) == 0);
    assert(batch[8] == 1152U && batch[14] == 36U);
    assert(!memcmp(page + 8U, vertices, 1152U));
    assert(tk3d_patch_runtime_vertices(batch, page, 4U, 12U, 32U,
                                      vertices, 1U, 12U) == 0);
    assert(batch[8] == 96U && batch[14] == 3U);
    memcpy(saved_batch, batch, sizeof(batch));
    memcpy(saved_page, page, sizeof(page));
    assert(tk3d_patch_runtime_vertices(batch, page, 4U, 12U, 32U,
                                      vertices, 2U, 6U) != 0);
    assert(tk3d_patch_runtime_vertices(batch, page, 4U, 12U, 4092U,
                                      vertices, 2U, 1U) != 0);
    assert(tk3d_patch_runtime_vertices(batch, page, 4U, 12U, 32U,
                                      vertices, 13U, 1U) != 0);
    assert(!memcmp(batch, saved_batch, sizeof(batch)));
    assert(!memcmp(page, saved_page, sizeof(page)));
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-runtime-vertices-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra",
                            "-Werror", str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_runtime_vertex_patch_single_1024_triangles(self):
        source = r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#define I915_TKERNEL_3D_FRAME_MAX_TRIANGLES 1024U
#define TK3D_CAMERA_REPLAY6_VERTEX_PAGES 25U
#define GPU_TEST_PAGE_SIZE 4096U
#define I915_GPU_ENGINE_ERR_STATE -1
static void gpu_log(const char *text) { (void)text; }
'''
        source += extract_function(
            (ROOT / "i915_tkernel_3d_lib.c").read_text(),
            "static int tk3d_patch_runtime_vertices_large(")
        source += r'''
int main(void) {
    uint32_t batch[1024] = {0}, vertices[24576], saved_batch[1024], i;
    uint32_t pages[25U * GPU_TEST_PAGE_SIZE / sizeof(uint32_t)];
    batch[4] = 0x78080003U;
    batch[8] = 6U * 3U * 32U;
    batch[12] = 0x7B000005U;
    batch[14] = 18U;
    for (i = 0U; i < 24576U; i++) vertices[i] = i ^ 0xA5A50000U;
    memset(pages, 0x5A, sizeof(pages));
    assert(tk3d_patch_runtime_vertices_large(batch, pages, 4U, 12U,
        2944U, vertices, 1024U, 6U) == 0);
    assert(batch[8] == 98304U && batch[14] == 3072U);
    assert(memcmp((uint8_t *)pages + 2944U, vertices, 98304U) == 0);
    memcpy(saved_batch, batch, sizeof(batch));
    assert(tk3d_patch_runtime_vertices_large(batch, pages, 4U, 12U,
        2944U, vertices, 1025U, 6U) != 0);
    assert(!memcmp(batch, saved_batch, sizeof(batch)));
    batch[8] = 6U * 3U * 32U;
    memcpy(saved_batch, batch, sizeof(batch));
    assert(tk3d_patch_runtime_vertices_large(batch, pages, 4U, 12U,
        sizeof(pages) - 98304U + 4U, vertices, 1024U, 6U) != 0);
    assert(!memcmp(batch, saved_batch, sizeof(batch)));
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-runtime-vertices-1024-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra",
                            "-Werror", str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_runtime_vertex_capture_single_1024_triangles(self):
        source = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#define GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT 1
#define GPU_TEST_3D_RCS_RUNTIME_MESH 1
#define TK3D_RUNTIME_MAX_TRIANGLES 1024U
#define TK3D_VS_CAPTURE_BYTES 1280U
#define TK3D_VS_CAPTURE_SENTINEL 0x7FC00001U
#define I915_GPU_ENGINE_ERR_PARAM -2
#define I915_TKERNEL_3D_ERR_MISMATCH -3
static uint32_t tk3d_runtime_triangle_count = 1024U;
'''
        source += extract_function(
            (ROOT / "i915_tkernel_3d_lib.c").read_text(),
            "static int tk3d_verify_triangle_vertex_capture(")
        source += r'''
int main(void) {
    uint32_t expected[24576], capture[25600];
    uint32_t matched, guards, i;
    for (i = 0U; i < 24576U; i++)
        expected[i] = i * 0x10201U + 0x31415927U;
    memcpy(capture, expected, sizeof(expected));
    for (i = 24576U; i < 25600U; i++)
        capture[i] = TK3D_VS_CAPTURE_SENTINEL;
    assert(tk3d_verify_triangle_vertex_capture(capture, 25600U, 98304U,
        expected, 3U, &matched, &guards) == 0);
    assert(matched == 3072U && guards == 0U);
    capture[24576U] = 0U;
    assert(tk3d_verify_triangle_vertex_capture(capture, 25600U, 98304U,
        expected, 3U, &matched, &guards) == I915_TKERNEL_3D_ERR_MISMATCH);
    assert(matched == 3072U && guards == 1U);
    tk3d_runtime_triangle_count = 1025U;
    assert(tk3d_verify_triangle_vertex_capture(capture, 25600U, 98304U,
        expected, 3U, &matched, &guards) == I915_GPU_ENGINE_ERR_PARAM);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-runtime-capture-1024-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra",
                            "-Werror", str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_camera_csb_pair_wrap_and_corruption(self):
        source = r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#define I915_GPU_ENGINE_CSB_ENTRIES 12U
'''
        source += extract_function(
            (ROOT / "i915_tkernel_3d_lib.c").read_text(),
            "static int tk3d_csb_pair_matches(")
        source += r'''
int main(void) {
    uint32_t previous[24], sample[25];
    uint32_t head, enter, leave, i;
    for (i = 0U; i < 24U; i++) previous[i] = i + 123U;
    for (head = 0U; head < 12U; head++) {
        memcpy(sample, previous, sizeof(previous));
        enter = (head + 1U) % 12U;
        leave = (head + 2U) % 12U;
        sample[enter * 2U] = (3U << 15) | 1U;
        sample[enter * 2U + 1U] = 0x03ff8000U;
        sample[leave * 2U] = 0x03ff8000U;
        sample[leave * 2U + 1U] = 3U << 15;
        sample[24] = leave;
        assert(tk3d_csb_pair_matches(previous, sample, head, 3U));
        assert(!tk3d_csb_pair_matches(previous, sample, head, 2U));
        sample[head * 2U] ^= 1U;
        assert(!tk3d_csb_pair_matches(previous, sample, head, 3U));
        sample[head * 2U] ^= 1U;
        sample[24] = enter;
        assert(!tk3d_csb_pair_matches(previous, sample, head, 3U));
    }
    assert(!tk3d_csb_pair_matches(previous, sample, 12U, 3U));
    assert(!tk3d_csb_pair_matches(previous, sample, 11U, 0x7ffU));
    assert(!tk3d_csb_pair_matches(0, sample, 11U, 3U));
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-camera-csb-pair-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra",
                            "-Werror", str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_triangle_latch_without_hold_or_clear(self):
        source = r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#define GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_512 1
#define GPU_TEST_3D_RCS_CAMERA_MESH_DEMO 1
#define GPU_TEST_PAGE_SIZE 4096U
#define I915_GPU_WIDTH 512U
#define I915_GPU_HEIGHT 512U
#define I915_GPU_STRIDE 2048U
#define I915_TKERNEL_3D_HIRES_WIDTH 512U
#define I915_TKERNEL_3D_TEST_BACKGROUND 0xff000000U
#define I915_GPU_ENGINE_ERR_STATE -1
struct i915_gpu_draw_area { uint32_t width, height, stride; };
struct block { uint32_t offset; };
struct i915_gpu_engine_memory_plan {
    uint32_t aperture_offset;
    struct block blocks[6];
};
static uint32_t display[512U * 512U];
static uint8_t dma[4096U + 512U * 512U * 4U] __attribute__((aligned(4)));
static uint32_t width = 512U, presents, vblanks;
static int gpu_display_started = 1, vblank_error;
static uint32_t *i915_gpu_drv_framebuffer(void) { return display; }
static void i915_gpu_drv_get_draw_area(struct i915_gpu_draw_area *area) {
    area->width = width; area->height = 512U; area->stride = 2048U;
}
static int i915_gpu_drv_present(void) { presents++; return 0; }
static int i915_gpu_drv_start(void) { assert(0); return -1; }
static int i915_gpu_drv_wait_vblank(uint32_t timeout) {
    assert(timeout == 100U); vblanks++; return vblank_error;
}
static void gpu_log(const char *text) { (void)text; }
static void gpu_engine_log_hex(const char *text, uint32_t value) {
    (void)text; (void)value;
}
'''
        source += extract_function(
            (ROOT / "i915_tkernel_3d_lib.c").read_text(),
            "static int tk3d_triangle_latch(")
        source += extract_function(
            (ROOT / "i915_tkernel_3d_lib.c").read_text(),
            "static int tk3d_triangle_black(")
        source += r'''
int main(void) {
    struct i915_gpu_engine_memory_plan memory = {0};
    struct i915_gpu_draw_area area = {0};
    uint32_t *framebuffer = 0;
    uint32_t *target = (uint32_t *)(dma + GPU_TEST_PAGE_SIZE);
    memory.aperture_offset = 0x02000000U;
    target[0] = 0xff123456U;
    target[512U * 512U - 1U] = 0xffabcdefU;
    assert(tk3d_triangle_latch(dma, &memory, &area, &framebuffer) == 0);
    assert(framebuffer == display && area.width == 512U && area.height == 512U);
    assert(display[0] == 0xff123456U && display[512U * 512U - 1U] == 0xffabcdefU);
    target[0] = 0xff654321U;
    assert(tk3d_triangle_latch(dma, &memory, &area, &framebuffer) == 0);
    assert(display[0] == 0xff654321U && presents == 2U && vblanks == 2U);
    width = 511U;
    assert(tk3d_triangle_latch(dma, &memory, &area, &framebuffer) != 0);
    assert(presents == 2U && vblanks == 2U);
    width = 512U;
    framebuffer = 0;
    vblank_error = -3;
    assert(tk3d_triangle_latch(dma, &memory, &area, &framebuffer) == -3);
    assert(framebuffer == 0 && presents == 3U && vblanks == 3U);
    vblank_error = 0;
    assert(tk3d_triangle_black(&area, display) == 0);
    assert(display[0] == 0xff000000U && display[512U * 512U - 1U] == 0xff000000U);
    assert(presents == 4U && vblanks == 4U);
    vblank_error = -3;
    assert(tk3d_triangle_black(&area, display) == -3);
    assert(presents == 5U && vblanks == 5U);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-triangle-latch-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra",
                            "-Werror", str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_texture_entry_pfe_preflight(self):
        direct = (ROOT / "acrn_gpu_direct_test.c").read_text()
        source = r'''
#ifndef COMPILE_I386
#include <assert.h>
#else
void test_fail(void);
#define assert(x) ((x) ? (void)0 : test_fail())
#endif
#include <stdint.h>
#include "i915_tkernel_3d_config.h"
#include "i915_gpu_drv.h"
#include "i915_gpu_engine.h"
#include "i915_tkernel_3d_lib.h"
#include "i915_dma_pfe_validation.h"
extern void *memset(void *, int, __SIZE_TYPE__);
#define E_OK 0
static int scenario, pfe_calls, init_calls, draw_calls;
static void cst_puts(const char *text) { assert(text); }
void i915_gpu_drv_set_log(i915_gpu_log_fn log) { assert(log); }
int i915_gpu_drv_init(void) { assert(pfe_calls == 1); init_calls++; return scenario == 4 ? -1 : 0; }
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR == 2
int i915_tkernel_3d_draw_rcs_triangle_once(
    const struct i915_tkernel_3d_triangle_input *input) {
    assert(input && init_calls == 1);
    assert(input->vertices[0].x_q16_16 == (8U << 16) &&
           input->vertices[0].y_q16_16 == (8U << 16) &&
           input->vertices[1].x_q16_16 == (56U << 16) &&
           input->vertices[1].y_q16_16 == (8U << 16) &&
           input->vertices[2].x_q16_16 == (8U << 16) &&
           input->vertices[2].y_q16_16 == (56U << 16));
    draw_calls++; return 0;
}
#elif GPU_TEST_3D_RCS_TRIANGLE_COLOR == 3
int i915_tkernel_3d_draw_textured_triangle_once(
    const struct i915_tkernel_3d_texture_input *image) {
    uint32_t x, y;
    assert(image && init_calls == 1);
    for (y = 0U; y < 16U; y++)
        for (x = 0U; x < 16U; x++)
            assert(image->pixels[y * 16U + x] == (0xFF000000U |
                ((15U - x) * 17U << 16) | (y * 17U << 8) | ((x ^ y) * 17U)));
    assert(image->uv_q16_16[0][0] == 0 && image->uv_q16_16[0][1] == 0);
    assert(image->uv_q16_16[1][0] == 0 && image->uv_q16_16[1][1] == 65536);
    assert(image->uv_q16_16[2][0] == 65536 && image->uv_q16_16[2][1] == 0);
    draw_calls++; return 0;
}
#else
int i915_tkernel_3d_draw_texture_image_once(
    const struct i915_tkernel_3d_texture_image_input *image) {
    uint32_t x, y;
    uint32_t width =
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR == 5
        17U, height = 19U;
#elif GPU_TEST_3D_RCS_TRIANGLE_COLOR == 6
        13U, height = 11U;
#elif GPU_TEST_3D_RCS_TRIANGLE_COLOR == 7
        1U, height = 1U;
#elif GPU_TEST_3D_RCS_TRIANGLE_COLOR == 8
        31U, height = 7U;
#else
        32U, height = 32U;
#endif
    assert(image && init_calls == 1 && image->width == width && image->height == height);
    for (y = 0U; y < height; y++)
        for (x = 0U; x < width; x++)
            assert(image->pixels[y * width + x] ==
                (width == 1U && height == 1U ? 0x5D30C0E0U :
                (((17U * x + 29U * y) & 255U) << 24 |
                 (x * 255U / (width > 1U ? width - 1U : 1U)) << 16 |
                 (y * 255U / (height > 1U ? height - 1U : 1U)) << 8 |
                 (x ^ y) * 255U / 31U)));
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR == 5 || GPU_TEST_3D_RCS_TRIANGLE_COLOR == 6
    assert(image->uv_q16_16[0][0] == -17408 && image->uv_q16_16[0][1] == -13312);
    assert(image->uv_q16_16[1][0] == 96256 && image->uv_q16_16[1][1] == -13312);
    assert(image->uv_q16_16[2][0] == -17408 && image->uv_q16_16[2][1] == 97280);
#else
    assert(image->uv_q16_16[0][0] == -16384 && image->uv_q16_16[0][1] == -16384);
    assert(image->uv_q16_16[1][0] == 81920 && image->uv_q16_16[1][1] == -16384);
    assert(image->uv_q16_16[2][0] == -16384 && image->uv_q16_16[2][1] == 81920);
#endif
    draw_calls++; return 0;
}
#endif
ER i915_dma_pfe_ref(I915_DMA_PFE_INFO *info) {
    pfe_calls++;
    info->version = scenario == 2 ? 2U : 1U;
    info->observed = 2048U;
    info->managed = scenario == 3 ? 1U : 0U;
    info->first_managed = scenario == 3 ? 5U : UINT32_MAX;
    info->last_managed = scenario == 3 ? 5U : UINT32_MAX;
    return scenario == 1 ? -5 : 0;
}
''' + extract_function(direct, "static int acrn_gpu_texture_observe_pfe(") + \
            "\n#if GPU_TEST_3D_RCS_TRIANGLE_COLOR == 3\n" + \
            extract_function(direct, "static void acrn_gpu_texture_custom_fixture(") + \
            "\n            #elif GPU_TEST_3D_RCS_TRIANGLE_COLOR >= 4 && GPU_TEST_3D_RCS_TRIANGLE_COLOR <= 8\n" + \
            extract_function(direct, "static void acrn_gpu_texture_image_fixture(") + \
            "\n#endif\n" + extract_function(direct, "int acrn_gpu_3d_rcs_store_entry(") + r'''
int main(void) {
    for (scenario = 1; scenario <= 4; scenario++) {
        pfe_calls = init_calls = draw_calls = 0;
        assert(acrn_gpu_3d_rcs_store_entry() != 0);
        assert(pfe_calls == 1 && init_calls == (scenario == 4) && draw_calls == 0);
    }
    scenario = 0;
    pfe_calls = init_calls = draw_calls = 0;
    assert(acrn_gpu_3d_rcs_store_entry() == 0);
    assert(pfe_calls == 1 && init_calls == 1 && draw_calls == 1);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-texture-pfe-") as temp:
            path = pathlib.Path(temp)
            (path / "tk").mkdir()
            (path / "basic.h").write_text("#define IMPORT extern\n")
            (path / "tk" / "typedef.h").write_text(
                "typedef int ER; typedef void *VP; typedef unsigned int UINT;\n")
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            for mode in range(2, 9):
                options = ["-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                           f"-DGPU_TEST_3D_RCS_TRIANGLE_COLOR={mode}",
                           "-I", str(ROOT), "-I", str(path)]
                subprocess.run(["cc", *options, str(cfile), "-o", str(binary)], check=True)
                subprocess.run([str(binary)], check=True)
                subprocess.run(["cc", *options, "-m32", "-ffreestanding", "-DCOMPILE_I386",
                                "-Wframe-larger-than=1024", "-c", str(cfile),
                                "-o", str(path / "test.o")], check=True)

    def test_texture_app_owned_image_entry(self):
        direct = (ROOT / "acrn_gpu_direct_test.c").read_text()
        source = r'''
#ifndef COMPILE_I386
#include <assert.h>
#else
void test_fail(void);
#define assert(x) ((x) ? (void)0 : test_fail())
#endif
#include <stdint.h>
#include "i915_tkernel_3d_config.h"
#include "i915_gpu_drv.h"
#include "i915_gpu_engine.h"
#include "i915_tkernel_3d_lib.h"
#include "i915_dma_pfe_validation.h"
#define E_OK 0
static int scenario, pfe_calls, init_calls, draw_calls;
static const struct i915_tkernel_3d_texture_image_input *expected_image;
static void cst_puts(const char *text) { assert(text); }
void i915_gpu_drv_set_log(i915_gpu_log_fn log) { assert(log); }
int i915_gpu_drv_init(void) {
    assert(pfe_calls == 1);
    init_calls++;
    return scenario == 3 ? -1 : 0;
}
static uint32_t app_pixel(uint32_t x, uint32_t y) {
    return ((64U + (x * 5U + y * 11U) % 192U) << 24) |
        (((x * 17U + y * 29U) & 255U) << 16) |
        (((x * 7U + y * 43U) & 255U) << 8) |
        ((x * 31U + y * 13U) & 255U);
}
static void init_test_image(struct i915_tkernel_3d_texture_image_input *image) {
    uint32_t i, x, y;
    for (i = 0U; i < I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_PIXELS; i++)
        image->pixels[i] = 0U;
    image->width = 31U;
    image->height = 7U;
    for (y = 0U; y < image->height; y++)
        for (x = 0U; x < image->width; x++)
            image->pixels[y * image->width + x] = app_pixel(x, y);
    image->uv_q16_16[0][0] = -16384;
    image->uv_q16_16[0][1] = -16384;
    image->uv_q16_16[1][0] = 81920;
    image->uv_q16_16[1][1] = -16384;
    image->uv_q16_16[2][0] = -16384;
    image->uv_q16_16[2][1] = 81920;
}
int i915_tkernel_3d_draw_texture_image_once(
    const struct i915_tkernel_3d_texture_image_input *image) {
    assert(image == expected_image && init_calls == 1);
    assert(image->width == 31U && image->height == 7U);
    assert(image->pixels[0] == app_pixel(0U, 0U));
    assert(image->pixels[30U] == app_pixel(30U, 0U));
    assert(image->pixels[6U * 31U + 30U] == app_pixel(30U, 6U));
    assert(image->uv_q16_16[0][0] == -16384 &&
           image->uv_q16_16[0][1] == -16384);
    assert(image->uv_q16_16[1][0] == 81920 &&
           image->uv_q16_16[1][1] == -16384);
    assert(image->uv_q16_16[2][0] == -16384 &&
           image->uv_q16_16[2][1] == 81920);
    draw_calls++;
    return scenario == 4 ? -5 : 0;
}
ER i915_dma_pfe_ref(I915_DMA_PFE_INFO *info) {
    pfe_calls++;
    info->version = 1U;
    info->observed = 2048U;
    info->managed = scenario == 2 ? 1U : 0U;
    info->first_managed = scenario == 2 ? 5U : UINT32_MAX;
    info->last_managed = scenario == 2 ? 5U : UINT32_MAX;
    return scenario == 1 ? -5 : 0;
}
''' + extract_function(direct, "static int acrn_gpu_texture_observe_pfe(") + \
            extract_function(direct, "static int acrn_gpu_texture_image_input_valid(") + \
            extract_function(direct, "int acrn_gpu_direct_test_texture_image_main(") + \
            r'''
int main(void) {
    static struct i915_tkernel_3d_texture_image_input image, invalid;
    int result;
    init_test_image(&image);
    expected_image = &image;
    result = acrn_gpu_direct_test_texture_image_main(&image);
    assert(result == 0 && pfe_calls == 1 && init_calls == 1 && draw_calls == 1);
    scenario = 1;
    pfe_calls = init_calls = draw_calls = 0;
    assert(acrn_gpu_direct_test_texture_image_main(&image) != 0);
    assert(pfe_calls == 1 && init_calls == 0 && draw_calls == 0);
    scenario = 2;
    pfe_calls = init_calls = draw_calls = 0;
    assert(acrn_gpu_direct_test_texture_image_main(&image) != 0);
    assert(pfe_calls == 1 && init_calls == 0 && draw_calls == 0);
    scenario = 3;
    pfe_calls = init_calls = draw_calls = 0;
    assert(acrn_gpu_direct_test_texture_image_main(&image) != 0);
    assert(pfe_calls == 1 && init_calls == 1 && draw_calls == 0);
    scenario = 4;
    pfe_calls = init_calls = draw_calls = 0;
    assert(acrn_gpu_direct_test_texture_image_main(&image) == -5);
    assert(pfe_calls == 1 && init_calls == 1 && draw_calls == 1);
    scenario = 0;
    pfe_calls = init_calls = draw_calls = 0;
    invalid = image;
    invalid.width = 65U;
    assert(acrn_gpu_direct_test_texture_image_main(&invalid) ==
           I915_GPU_ENGINE_ERR_PARAM);
    assert(pfe_calls == 0 && init_calls == 0 && draw_calls == 0);
    assert(acrn_gpu_direct_test_texture_image_main(0) ==
           I915_GPU_ENGINE_ERR_PARAM);
    assert(pfe_calls == 0 && init_calls == 0 && draw_calls == 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-texture-app-input-") as temp:
            path = pathlib.Path(temp)
            (path / "tk").mkdir()
            (path / "basic.h").write_text("#define IMPORT extern\n")
            (path / "tk" / "typedef.h").write_text(
                "typedef int ER; typedef void *VP; typedef unsigned int UINT;\n")
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            options = ["-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                       "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=8",
                       "-DGPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1",
                       "-I", str(ROOT), "-I", str(path)]
            subprocess.run(["cc", *options, str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
            subprocess.run(["cc", *options, "-m32", "-ffreestanding",
                            "-DCOMPILE_I386", "-Wframe-larger-than=1024",
                            "-c", str(cfile), "-o", str(path / "test.o")], check=True)

    def test_texture_mesh_app_entry(self):
        direct = (ROOT / "acrn_gpu_direct_test.c").read_text()
        source = r'''
#include <stdint.h>
#include <stddef.h>
#ifndef COMPILE_I386
#include <assert.h>
#else
void test_fail(void);
#define assert(x) ((x) ? (void)0 : test_fail())
#endif
#include "i915_tkernel_3d_config.h"
#include "i915_gpu_drv.h"
#include "i915_gpu_engine.h"
#include "i915_tkernel_3d_lib.h"
#include "i915_dma_pfe_validation.h"
#define E_OK 0
static int pfe_calls, init_calls, draw_calls, scenario;
static void cst_puts(const char *text) { assert(text); }
void i915_gpu_drv_set_log(i915_gpu_log_fn log) { assert(log); }
int i915_gpu_drv_init(void) { init_calls++; return scenario == 3 ? -1 : 0; }
int i915_tkernel_3d_draw_texture_mesh_once(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *vertices, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count) {
    assert(image && vertices && vertex_count == 3U && indices && index_count == 3U);
    draw_calls++; return scenario == 4 ? -5 : 0;
}
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
int i915_tkernel_3d_draw_texture_mesh_poses_once(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *vertices,
    const struct i915_tkernel_3d_texture_mesh_vertex *alternate, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count) {
    assert(alternate);
    return i915_tkernel_3d_draw_texture_mesh_once(image, vertices, vertex_count,
        indices, index_count);
}
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
int i915_tkernel_3d_draw_texture_mesh_camera_once(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *poses, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count) {
    return i915_tkernel_3d_draw_texture_mesh_once(image, poses, vertex_count,
        indices, index_count);
}
#endif
#endif
ER i915_dma_pfe_ref(I915_DMA_PFE_INFO *info) {
    pfe_calls++;
    info->version = 1U;
    info->observed = I915_GPU_DMA_PAGES;
    info->managed = scenario == 2 ? 1U : 0U;
    info->first_managed = scenario == 2 ? 5U : UINT32_MAX;
    info->last_managed = scenario == 2 ? 5U : UINT32_MAX;
    return scenario == 1 ? -5 : 0;
}
''' + extract_function(direct, "static int acrn_gpu_texture_observe_pfe(") + \
            extract_function(direct, "static int acrn_gpu_texture_image_input_valid(") + \
            extract_function(direct, "static int acrn_gpu_direct_test_texture_mesh_impl(") + \
            "\n#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST\n" + \
            extract_function(direct, "int acrn_gpu_direct_test_texture_mesh_poses_main(") + \
            "\n#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST\n" + \
            extract_function(direct, "int acrn_gpu_direct_test_texture_mesh_camera_main(") + \
            "\n#endif\n" + \
            "\n#endif\n" + \
            extract_function(direct, "int acrn_gpu_direct_test_texture_mesh_main(") + r'''
#ifndef COMPILE_I386
int main(void) {
    static struct i915_tkernel_3d_texture_image_input image;
    struct i915_tkernel_3d_texture_mesh_vertex vertices[3] = {{0}};
    uint16_t indices[3] = {0, 1, 2};
    image.width = image.height = 1U;
    assert(acrn_gpu_direct_test_texture_mesh_main(&image, vertices, 3U, indices, 3U) == 0);
    assert(pfe_calls == 1 && init_calls == 1 && draw_calls == 1);
    for (scenario = 1; scenario <= 4; scenario++) {
        pfe_calls = init_calls = draw_calls = 0;
        assert(acrn_gpu_direct_test_texture_mesh_main(&image, vertices, 3U, indices, 3U) != 0);
        assert(pfe_calls == 1 && init_calls == (scenario >= 3) && draw_calls == (scenario == 4));
    }
    pfe_calls = init_calls = draw_calls = 0;
    assert(acrn_gpu_direct_test_texture_mesh_main(&image, vertices, 3U, indices, 4U) ==
        I915_GPU_ENGINE_ERR_PARAM);
    assert(!pfe_calls && !init_calls && !draw_calls);
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
    scenario = 0;
    assert(acrn_gpu_direct_test_texture_mesh_poses_main(
        &image, vertices, NULL, 3U, indices, 3U) == I915_GPU_ENGINE_ERR_PARAM);
    assert(!pfe_calls && !init_calls && !draw_calls);
    assert(acrn_gpu_direct_test_texture_mesh_poses_main(
        &image, vertices, vertices, 3U, indices, 3U) == 0);
    assert(pfe_calls == 1 && init_calls == 1 && draw_calls == 1);
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
    pfe_calls = init_calls = draw_calls = 0;
    assert(acrn_gpu_direct_test_texture_mesh_camera_main(
        &image, NULL, 3U, indices, 3U) == I915_GPU_ENGINE_ERR_PARAM);
    assert(!pfe_calls && !init_calls && !draw_calls);
    assert(acrn_gpu_direct_test_texture_mesh_camera_main(
        &image, vertices, 3U, indices, 3U) == 0);
    assert(pfe_calls == 1 && init_calls == 1 && draw_calls == 1);
#endif
#endif
    return 0;
}
#endif
'''
        with tempfile.TemporaryDirectory(prefix="i915-texture-mesh-entry-") as temp:
            path = pathlib.Path(temp)
            (path / "tk").mkdir()
            (path / "basic.h").write_text("#define IMPORT extern\n")
            (path / "tk" / "typedef.h").write_text(
                "typedef int ER; typedef void *VP; typedef unsigned int UINT;\n")
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            options = ["-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                       "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=8",
                       "-DGPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1",
                       "-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
                       "-DI915_GPU_TEXTURE_UPPER_PROBE=1", "-DI915_GPU_DMA32_PROBE=1",
                       "-DI915_GPU_WIDE_PPGTT_TEST=1", "-DI915_GPU_TEXTURE_1024_TEST=1",
                       "-DI915_GPU_TEXTURE_DEPTH_TEST=1", "-DI915_GPU_TEXTURE_MESH_TEST=1",
                       "-I", str(ROOT), "-I", str(path)]
            subprocess.run(["cc", *options, str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
            subprocess.run(["cc", *options, "-m32", "-ffreestanding", "-DCOMPILE_I386",
                            "-Wframe-larger-than=1024", "-c", str(cfile),
                            "-o", str(path / "test.o")], check=True)
            pose_options = options + ["-DI915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST=1",
                "-DI915_GPU_TEXTURE_MESH_REPEAT_TEST=1",
                "-DI915_GPU_TEXTURE_MESH_CONTINUOUS_TEST=1",
                "-DI915_GPU_TEXTURE_MESH_INTERPOLATED_DEPTH_TEST=1",
                "-DI915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST=1",
                "-DI915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST=1"]
            subprocess.run(["cc", *pose_options, str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
            subprocess.run(["cc", *pose_options, "-m32", "-ffreestanding", "-DCOMPILE_I386",
                            "-Wframe-larger-than=1024", "-c", str(cfile),
                            "-o", str(path / "test.o")], check=True)
            smooth_options = pose_options + ["-DI915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST=1"]
            subprocess.run(["cc", *smooth_options, str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
            subprocess.run(["cc", *smooth_options, "-m32", "-ffreestanding", "-DCOMPILE_I386",
                            "-Wframe-larger-than=1024", "-c", str(cfile),
                            "-o", str(path / "test.o")], check=True)

    def test_app_texture_ppm_file_input(self):
        device = (ROOT / "acrn_device_test.c").read_text()
        fixture = (ROOT / "texture-app-input.ppm").read_bytes()
        fixture_bytes = ", ".join(f"0x{value:02x}U" for value in fixture)
        source = r'''
#include <stdint.h>
#include <stddef.h>
#ifndef COMPILE_I386
#include <assert.h>
#include <string.h>
#else
void test_fail(void);
#define assert(x) ((x) ? (void)0 : test_fail())
void *memcpy(void *, const void *, size_t);
void *memset(void *, int, size_t);
int strcmp(const char *, const char *);
#endif
#include <stdint.h>
#include <stddef.h>
#define CST_APP_TEXTURE_PPM_PATH "/home/etkernel-texture-input.ppm"
#define CST_APP_TEXTURE_PPM_MAX_BYTES 16384U
#define CST_RPC_O_RDONLY 0U
#define I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_WIDTH 64U
#define I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_HEIGHT 64U
struct i915_tkernel_3d_texture_image_input {
    uint32_t width, height, pixels[64U * 64U];
    int32_t uv_q16_16[3][2];
};
static const unsigned char fixture[] = { PPM_FIXTURE_BYTES };
static unsigned char mock_file[CST_APP_TEXTURE_PPM_MAX_BYTES + 2U];
static unsigned int file_size, file_offset, max_chunk;
static int open_result, read_error_at, close_result;
static int open_calls, read_calls, close_calls, start_calls, start_succeeds;
int cst_driver_ready;
static void cst_puts(const char *text) { (void)text; }
static void cst_putu64(unsigned long long value) { (void)value; }
void cst_start_virtio_net_driver(void) {
    start_calls++;
    cst_driver_ready = start_succeeds;
}
int acn_open(const char *path, unsigned int flags) {
    open_calls++;
    assert(strcmp(path, CST_APP_TEXTURE_PPM_PATH) == 0);
    assert(flags == CST_RPC_O_RDONLY);
    return open_result == 0 ? 3 : open_result;
}
int acn_read(int fd, unsigned char *buffer, unsigned int length) {
    unsigned int count;
    read_calls++;
    assert(fd == 3);
    if (read_error_at >= 0 && file_offset >= (unsigned int)read_error_at)
        return -5;
    if (file_offset == file_size)
        return 0;
    count = file_size - file_offset;
    if (count > length)
        count = length;
    if (count > max_chunk)
        count = max_chunk;
    if (read_error_at >= 0 &&
        file_offset + count > (unsigned int)read_error_at)
        count = (unsigned int)read_error_at - file_offset;
    if (count == 0U)
        return -5;
    memcpy(buffer, mock_file + file_offset, count);
    file_offset += count;
    return (int)count;
}
int acn_close(int fd) {
    close_calls++;
    assert(fd == 3);
    return close_result;
}
static void reset_mock(void) {
    memset(mock_file, 0, sizeof(mock_file));
    memcpy(mock_file, fixture, sizeof(fixture));
    file_size = sizeof(fixture);
    file_offset = 0U;
    max_chunk = 37U;
    open_result = close_result = 0;
    read_error_at = -1;
    open_calls = read_calls = close_calls = start_calls = 0;
    start_succeeds = 1;
    cst_driver_ready = 1;
}
static uint32_t expected_pixel(uint32_t x, uint32_t y) {
    return 0xff000000U |
        (((x * 17U + y * 29U) & 255U) << 16) |
        (((x * 7U + y * 43U) & 255U) << 8) |
        ((x * 31U + y * 13U) & 255U);
}
''' .replace("PPM_FIXTURE_BYTES", fixture_bytes)
        source += extract_function(device, "static int acrn_gpu_app_texture_ppm_space(")
        source += extract_function(device, "static int acrn_gpu_app_texture_ppm_next_token(")
        source += extract_function(device, "static int acrn_gpu_app_texture_ppm_uint(")
        source += extract_function(device, "static int acrn_gpu_app_texture_image_parse_ppm(")
        source += extract_function(device, "static int acrn_gpu_app_texture_image_load_ppm(")
        source += r'''
int main(void) {
    static struct i915_tkernel_3d_texture_image_input image;
    static const unsigned char crlf[] = {
        'P', '6', '\r', '\n', '1', ' ', '1', '\r', '\n',
        '2', '5', '5', '\r', '\n', 10U, 32U, 35U
    };
    static const unsigned char too_wide[] = "P6\n65 1\n255\n";
    static const unsigned char invalid_maxval[] = "P6\n1 1\n1\n";

    reset_mock();
    cst_driver_ready = 0;
    assert(acrn_gpu_app_texture_image_load_ppm(&image) == 0);
    assert(start_calls == 1 && cst_driver_ready == 1);
    assert(open_calls == 1 && close_calls == 1 && read_calls > 1);
    assert(image.width == 31U && image.height == 7U);
    assert(image.pixels[0] == expected_pixel(0U, 0U));
    assert(image.pixels[30U] == expected_pixel(30U, 0U));
    assert(image.pixels[6U * 31U + 30U] == expected_pixel(30U, 6U));
    assert(image.pixels[7U * 31U] == 0U);
    assert(image.uv_q16_16[0][0] == -16384 &&
           image.uv_q16_16[1][0] == 81920 &&
           image.uv_q16_16[2][1] == 81920);

    {
        static const unsigned char header[] = "P6\n64 64\n255\n";
        unsigned int offset, x, y;
        reset_mock();
        memcpy(mock_file, header, sizeof(header) - 1U);
        offset = sizeof(header) - 1U;
        for (y = 0U; y < 64U; y++)
            for (x = 0U; x < 64U; x++) {
                mock_file[offset++] = (unsigned char)x;
                mock_file[offset++] = (unsigned char)y;
                mock_file[offset++] = (unsigned char)(x ^ y);
            }
        file_size = offset;
        max_chunk = 1024U;
        assert(acrn_gpu_app_texture_image_load_ppm(&image) == 0);
        assert(image.width == 64U && image.height == 64U);
        assert(image.pixels[0] == 0xff000000U);
        assert(image.pixels[63U * 64U + 62U] == 0xff3e3f01U);
        assert(image.pixels[64U * 64U - 1U] == 0xff3f3f00U);
        assert(close_calls == 1);
    }

    reset_mock();
    cst_driver_ready = 0;
    start_succeeds = 0;
    assert(acrn_gpu_app_texture_image_load_ppm(&image) != 0);
    assert(start_calls == 1 && open_calls == 0);

    reset_mock();
    open_result = -2;
    assert(acrn_gpu_app_texture_image_load_ppm(&image) == -2);
    assert(open_calls == 1 && close_calls == 0);

    reset_mock();
    read_error_at = 37;
    assert(acrn_gpu_app_texture_image_load_ppm(&image) != 0);
    assert(close_calls == 1);

    reset_mock();
    close_result = -5;
    assert(acrn_gpu_app_texture_image_load_ppm(&image) == -5);
    assert(close_calls == 1);

    reset_mock();
    file_size--;
    assert(acrn_gpu_app_texture_image_load_ppm(&image) != 0);
    assert(close_calls == 1);

    reset_mock();
    mock_file[1] = '3';
    assert(acrn_gpu_app_texture_image_load_ppm(&image) != 0);

    reset_mock();
    file_size++;
    assert(acrn_gpu_app_texture_image_load_ppm(&image) != 0);

    reset_mock();
    file_size = CST_APP_TEXTURE_PPM_MAX_BYTES + 1U;
    assert(acrn_gpu_app_texture_image_load_ppm(&image) != 0);

    assert(acrn_gpu_app_texture_image_parse_ppm(
        crlf, sizeof(crlf), &image) == 0);
    assert(image.width == 1U && image.height == 1U);
    assert(image.pixels[0] == 0xff0a2023U);
    assert(acrn_gpu_app_texture_image_parse_ppm(
        too_wide, sizeof(too_wide) - 1U, &image) != 0);
    assert(acrn_gpu_app_texture_image_parse_ppm(
        invalid_maxval, sizeof(invalid_maxval) - 1U, &image) != 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-app-texture-ppm-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            options = ["-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror"]
            subprocess.run(["cc", *options, str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
            subprocess.run(["cc", *options, "-m32", "-ffreestanding",
                            "-DCOMPILE_I386", "-Wframe-larger-than=1024",
                            "-c", str(cfile), "-o", str(path / "test.o")], check=True)

    def test_texture_rasterize_geometry(self):
        product = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        source = r'''
#include <stdint.h>
#include <string.h>
#include <assert.h>
#define TK3D_RUNTIME_TARGET_WIDTH 1024U
#define TK3D_RUNTIME_SAMPLE_STEP 4096U
#define I915_GPU_ENGINE_ERR_PARAM (-1)
struct i915_tkernel_3d_triangle_vertex {
    uint32_t x_q16_16, y_q16_16, z_q16_16, rgb8;
};
struct i915_tkernel_3d_triangle_input {
    struct i915_tkernel_3d_triangle_vertex vertices[3];
};
struct i915_tkernel_3d_texture_image_input {
    uint32_t width, height, pixels[4];
};
''' + extract_function(product, "static int tk3d_runtime_triangle_top_left(") + \
            extract_function(product, "static uint32_t tk3d_texture_sample_coordinate(") + \
            extract_function(product, "static int64_t tk3d_texture_pixel_edge(") + \
            extract_function(product, "static int tk3d_texture_rasterize(") + r'''
static uint32_t first[1024U * 1024U], second[1024U * 1024U];
static uint32_t depths[1024U * 1024U];
int main(void) {
    struct i915_tkernel_3d_triangle_input t = {{
        {2U * 4096U, 2U * 4096U, 0, 0},
        {6U * 4096U, 2U * 4096U, 0, 0},
        {2U * 4096U, 6U * 4096U, 0, 0}
    }};
    struct i915_tkernel_3d_texture_image_input img = {2, 2, {1, 2, 3, 4}};
    int64_t uv[3][2] = {{0, 0}, {65536, 0}, {0, 65536}};
    int64_t reversed_uv[3][2] = {{0, 0}, {0, 65536}, {65536, 0}};
    struct i915_tkernel_3d_triangle_vertex tmp;
    uint32_t distinct, x, y;
    assert(tk3d_texture_rasterize(&t, uv, &img, first, NULL, &distinct) == 0);
    for (y = 0; y < 8; y++)
        for (x = 0; x < 8; x++) {
            uint32_t expected = 0;
            if (x >= 2 && y >= 2 && x + y < 7)
                expected = img.pixels[(y >= 4 ? 2 : 0) + (x >= 4 ? 1 : 0)];
            assert(first[y * 1024U + x] == expected);
        }
    tmp = t.vertices[1]; t.vertices[1] = t.vertices[2]; t.vertices[2] = tmp;
    assert(tk3d_texture_rasterize(&t, reversed_uv, &img, second, NULL, &distinct) == 0);
    assert(memcmp(first, second, sizeof(first)) == 0);
    t.vertices[2] = t.vertices[1];
    assert(tk3d_texture_rasterize(&t, uv, &img, second, NULL, &distinct) == -1);
    t.vertices[2].x_q16_16++;
    assert(tk3d_texture_rasterize(&t, uv, &img, second, NULL, &distinct) == -1);
    t.vertices[0].x_q16_16 = 0; t.vertices[0].y_q16_16 = 0;
    t.vertices[1].x_q16_16 = 64U * 65536U; t.vertices[1].y_q16_16 = 0;
    t.vertices[2].x_q16_16 = 0; t.vertices[2].y_q16_16 = 64U * 65536U;
    for (x = 0; x < 3; x++) {
        uv[x][0] = 2147483647LL;
        uv[x][1] = -2147483648LL;
    }
    memset(second, 0, sizeof(second));
    assert(tk3d_texture_rasterize(&t, uv, &img, second, NULL, &distinct) == 0);
    assert(second[0] == 2 && second[511U * 1024U + 512U] == 0);
    for (x = 0; x < 1024U * 1024U; x++) depths[x] = 65536U;
    for (x = 0; x < 3; x++) t.vertices[x].z_q16_16 = 16384U;
    assert(tk3d_texture_rasterize(&t, uv, &img, second, depths, &distinct) == 0);
    for (x = 0; x < 3; x++) {
        t.vertices[x].z_q16_16 = 49152U;
        uv[x][0] = 0;
    }
    assert(tk3d_texture_rasterize(&t, uv, &img, second, depths, &distinct) == 0);
    assert(second[0] == 2 && depths[0] == 16384U);
    for (x = 0; x < 3; x++) t.vertices[x].z_q16_16 = 16384U;
    assert(tk3d_texture_rasterize(&t, uv, &img, second, depths, &distinct) == 0);
    assert(second[0] == 2 && depths[0] == 16384U);
    for (x = 0; x < 1024U * 1024U; x++) depths[x] = 65536U;
    for (x = 0; x < 3; x++) t.vertices[x].z_q16_16 = 49152U;
    assert(tk3d_texture_rasterize(&t, uv, &img, second, depths, &distinct) == 0);
    assert(second[0] == 1 && depths[0] == 49152U);
    for (x = 0; x < 3; x++) {
        t.vertices[x].z_q16_16 = 16384U;
        uv[x][0] = 2147483647LL;
    }
    assert(tk3d_texture_rasterize(&t, uv, &img, second, depths, &distinct) == 0);
    assert(second[0] == 2 && depths[0] == 16384U);
    t.vertices[2].z_q16_16 = 100U;
    assert(tk3d_texture_rasterize(&t, uv, &img, second, depths, &distinct) == -1);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            (path / "test.c").write_text(source)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra",
                            "-Werror", str(path / "test.c"), "-o", str(path / "test")],
                           check=True)
            subprocess.run([str(path / "test")], check=True)

    def test_texture_interpolated_depth(self):
        product = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        source = r'''
#include <stdint.h>
#include <string.h>
#include <assert.h>
#define TK3D_RUNTIME_TARGET_WIDTH 1024U
#define TK3D_RUNTIME_SAMPLE_STEP 4096U
#define I915_GPU_ENGINE_ERR_PARAM (-1)
#define I915_GPU_TEXTURE_MESH_INTERPOLATED_DEPTH_TEST 1
struct i915_tkernel_3d_triangle_vertex {
    uint32_t x_q16_16, y_q16_16, z_q16_16, rgb8;
};
struct i915_tkernel_3d_triangle_input {
    struct i915_tkernel_3d_triangle_vertex vertices[3];
};
struct i915_tkernel_3d_texture_image_input {
    uint32_t width, height, pixels[2];
};
''' + extract_function(product, "static int tk3d_runtime_triangle_top_left(") + \
            extract_function(product, "static uint32_t tk3d_texture_sample_coordinate(") + \
            extract_function(product, "static int64_t tk3d_texture_pixel_edge(") + \
            extract_function(product, "static int tk3d_texture_rasterize(") + r'''
static uint32_t pixels[1024U * 1024U], depths[1024U * 1024U];
int main(void) {
    struct i915_tkernel_3d_triangle_input slope = {{
        {0, 0, 8192U, 0}, {64U << 16, 0, 49152U, 0},
        {0, 64U << 16, 8192U, 0}
    }};
    struct i915_tkernel_3d_triangle_input flat = {{
        {0, 0, 28672U, 0}, {64U << 16, 0, 28672U, 0},
        {0, 64U << 16, 28672U, 0}
    }};
    struct i915_tkernel_3d_texture_image_input image = {2, 1, {1, 2}};
    int64_t left[3][2] = {{0, 0}, {0, 0}, {0, 0}};
    int64_t right[3][2] = {{65536, 0}, {65536, 0}, {65536, 0}};
    uint32_t pass, x, distinct;
    for (pass = 0; pass < 2; pass++) {
        memset(pixels, 0, sizeof(pixels));
        for (x = 0; x < 1024U * 1024U; x++) depths[x] = 1U << 24;
        if (pass == 0) {
            assert(tk3d_texture_rasterize(&slope, left, &image, pixels, depths, &distinct) == 0);
            assert(tk3d_texture_rasterize(&flat, right, &image, pixels, depths, &distinct) == 0);
        } else {
            assert(tk3d_texture_rasterize(&flat, right, &image, pixels, depths, &distinct) == 0);
            assert(tk3d_texture_rasterize(&slope, left, &image, pixels, depths, &distinct) == 0);
        }
        for (x = 0; x < 923U; x++) {
            uint32_t index = 100U * 1024U + x;
            uint32_t expected = 8192U * 256U + 40960U * (2U * x + 1U) / 8U;
            assert(pixels[index] == (x < 512U ? 1U : 2U));
            assert(depths[index] == (x < 512U ? expected : 28672U * 256U));
        }
    }
    slope.vertices[2].z_q16_16 = 65536U;
    assert(tk3d_texture_rasterize(&slope, left, &image, pixels, depths, &distinct) == -1);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            (path / "test.c").write_text(source)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra",
                            "-Werror", str(path / "test.c"), "-o", str(path / "test")],
                           check=True)
            subprocess.run([str(path / "test")], check=True)

    def test_texture_perspective_house_geometry(self):
        product = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        app = (ROOT / "acrn_device_test.c").read_text()
        source = r'''
#include <stdint.h>
#include <string.h>
#include <assert.h>
#include <stdio.h>
#define TK3D_RUNTIME_TARGET_WIDTH 1024U
#define TK3D_RUNTIME_SAMPLE_STEP 4096U
#define I915_GPU_ENGINE_ERR_PARAM (-1)
#define I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST 1
#define I915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST 1
#define I915_GPU_TEXTURE_MESH_INTERPOLATED_DEPTH_TEST 1
#define I915_TKERNEL_3D_TEXTURE_MESH_CAMERA_POSE_COUNT 5U
#define I915_TKERNEL_3D_TEST_BACKGROUND 0xff000000U
#define I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_WIDTH 64U
#define I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_HEIGHT 64U
struct i915_tkernel_3d_triangle_vertex {
    uint32_t x_q16_16, y_q16_16, z_q16_16, rgb8;
};
struct i915_tkernel_3d_triangle_input {
    struct i915_tkernel_3d_triangle_vertex vertices[3];
};
struct i915_tkernel_3d_texture_mesh_vertex {
    uint32_t x_q16_16, y_q16_16, z_q16_16;
    int32_t u_q16_16, v_q16_16;
};
struct i915_tkernel_3d_texture_image_input {
    uint32_t width, height, pixels[4096];
};
''' + extract_function(product, "static int tk3d_runtime_triangle_top_left(") + \
            extract_function(product, "static uint32_t tk3d_texture_sample_coordinate(") + \
            extract_function(product, "static int64_t tk3d_texture_pixel_edge(") + \
            extract_function(product, "static int tk3d_texture_rasterize(") + r'''
static struct i915_tkernel_3d_texture_image_input acrn_gpu_app_texture_image;
static uint32_t pixels[1024U * 1024U], depths[1024U * 1024U];
static uint32_t reference[1024U * 1024U];
static double reference_depth[1024U * 1024U];
#if I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST
static uint32_t baseline_reference[1024U * 1024U];
#endif
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
static uint32_t first_pose_pixels[1024U * 1024U];
#endif
static unsigned called, errors;
static void cst_puts(const char *text) { fprintf(stderr, "%s", text); errors++; }
static void cst_putu64(uint64_t value) { fprintf(stderr, "%llu", (unsigned long long)value); }
static int64_t ref_edge(int x0, int y0, int x1, int y1, int x, int y) {
    return (int64_t)(x1 - x0) * (y - y0) - (int64_t)(y1 - y0) * (x - x0);
}
static void ref_triangle(const struct i915_tkernel_3d_texture_mesh_vertex *a,
    const struct i915_tkernel_3d_texture_mesh_vertex *b,
    const struct i915_tkernel_3d_texture_mesh_vertex *c,
    const struct i915_tkernel_3d_texture_image_input *image, uint32_t shift) {
    int vx[3], vy[3], x, y, minx, maxx, miny, maxy, orient, i;
    int64_t area;
    const struct i915_tkernel_3d_texture_mesh_vertex *v[3] = {a, b, c};
    for (i = 0; i < 3; i++) {
        vx[i] = (int)(v[i]->x_q16_16 / 4096U + shift);
        vy[i] = (int)(v[i]->y_q16_16 / 4096U);
    }
    minx = maxx = vx[0]; miny = maxy = vy[0];
    for (i = 1; i < 3; i++) {
        if (vx[i] < minx) minx = vx[i];
        if (vx[i] > maxx) maxx = vx[i];
        if (vy[i] < miny) miny = vy[i];
        if (vy[i] > maxy) maxy = vy[i];
    }
    area = ref_edge(2*vx[0], 2*vy[0], 2*vx[1], 2*vy[1], 2*vx[2], 2*vy[2]);
    assert(area != 0);
    orient = area < 0 ? -1 : 1;
    area *= orient;
    for (y = miny; y < maxy; y++) for (x = minx; x < maxx; x++) {
        int64_t e[3];
        double z;
        uint32_t index = (uint32_t)y * 1024U + (uint32_t)x;
        for (i = 0; i < 3; i++) {
            int p = (i + 1) % 3, q = (i + 2) % 3;
            int dx = (vx[q] - vx[p]) * orient, dy = (vy[q] - vy[p]) * orient;
            e[i] = orient * ref_edge(2*vx[p], 2*vy[p], 2*vx[q], 2*vy[q], 2*x+1, 2*y+1);
            if (e[i] < 0 || (e[i] == 0 && !(dy < 0 || (dy == 0 && dx > 0))))
                break;
        }
        if (i != 3) continue;
        z = ((double)e[0] * a->z_q16_16 + (double)e[1] * b->z_q16_16 +
            (double)e[2] * c->z_q16_16) / (double)area;
        if (z < reference_depth[index]) {
            double u = ((double)e[0] * a->u_q16_16 + (double)e[1] * b->u_q16_16 +
                (double)e[2] * c->u_q16_16) / ((double)area * 65536.0);
            double w = ((double)e[0] * a->v_q16_16 + (double)e[1] * b->v_q16_16 +
                (double)e[2] * c->v_q16_16) / ((double)area * 65536.0);
            uint32_t tx = u <= 0.0 ? 0U : u >= 1.0 ? image->width - 1U :
                (uint32_t)(u * image->width);
            uint32_t ty = w <= 0.0 ? 0U : w >= 1.0 ? image->height - 1U :
                (uint32_t)(w * image->height);
            reference_depth[index] = z;
            reference[index] = image->pixels[ty * image->width + tx];
        }
    }
}
static void ref_house(const struct i915_tkernel_3d_texture_mesh_vertex *vertices,
    const struct i915_tkernel_3d_texture_image_input *image, uint32_t shift,
    uint32_t triangle_count, uint32_t omit_feature) {
    uint32_t i, t;
    for (i = 0; i < 1024U * 1024U; i++) {
        reference[i] = I915_TKERNEL_3D_TEST_BACKGROUND;
        reference_depth[i] = 65536.0;
    }
    for (t = 0; t < triangle_count; t++) {
        uint32_t a, b, c;
        if (t >= 94U && (t - 94U) / 2U == omit_feature)
            continue;
        if (t < 72U) {
            uint32_t base = (t / 2U) * 4U;
            a = base + (t % 2U ? 1U : 0U);
            b = base + (t % 2U ? 3U : 1U);
            c = base + 2U;
        } else if (t < 74U) {
            a = 144U + (t - 72U) * 3U;
            b = a + 1U; c = a + 2U;
        } else if (t < 78U) {
            uint32_t base = 150U + ((t - 74U) / 2U) * 4U;
            a = base + (t % 2U ? 1U : 0U);
            b = base + (t % 2U ? 3U : 1U);
            c = base + 2U;
        } else {
            uint32_t base = 158U + ((t - 78U) / 2U) * 4U;
            a = base + (t % 2U ? 1U : 0U);
            b = base + (t % 2U ? 3U : 1U);
            c = base + 2U;
        }
        ref_triangle(&vertices[a], &vertices[b], &vertices[c], image, shift);
    }
}
static int
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
acrn_gpu_direct_test_texture_mesh_camera_main(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *poses, uint32_t vertex_count,
#elif I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
acrn_gpu_direct_test_texture_mesh_poses_main(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *vertices,
    const struct i915_tkernel_3d_texture_mesh_vertex *alternate, uint32_t vertex_count,
#else
acrn_gpu_direct_test_texture_mesh_main(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *vertices, uint32_t vertex_count,
#endif
    const uint16_t *indices, uint32_t index_count) {
    uint32_t i, t, j, pass, distinct, changed_depth = 0, visible = 0;
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
    const struct i915_tkernel_3d_texture_mesh_vertex *vertices = poses;
    const struct i915_tkernel_3d_texture_mesh_vertex *alternate = poses + 4U * vertex_count;
#endif
    assert(vertex_count == (I915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST ? 3184U :
        I915_GPU_TEXTURE_MESH_LARGE_TEST ? 4192U :
        I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST ? 2822U : 2806U) &&
        index_count == (I915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST ? 9216U :
            I915_GPU_TEXTURE_MESH_LARGE_TEST ? 12288U : 8178U));
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
    assert(vertices[0].x_q16_16 == 376U * 4096U &&
        vertices[0].y_q16_16 == 432U * 4096U && vertices[0].z_q16_16 == 50797U);
    assert(alternate[0].x_q16_16 == 392U * 4096U &&
        alternate[0].y_q16_16 == 432U * 4096U && alternate[0].z_q16_16 == 51015U);
    assert(vertices[151].z_q16_16 != alternate[151].z_q16_16);
#else
    assert(vertices[0].x_q16_16 == 336U * 4096U &&
        vertices[0].y_q16_16 == 424U * 4096U && vertices[0].z_q16_16 == 50103U);
    assert(vertices[1].x_q16_16 == 712U * 4096U &&
        vertices[1].y_q16_16 == 416U * 4096U && vertices[1].z_q16_16 == 48075U);
    assert(vertices[151].x_q16_16 == 808U * 4096U &&
        vertices[151].y_q16_16 == 432U * 4096U && vertices[151].z_q16_16 == 51143U);
    assert(vertices[155].x_q16_16 == 632U * 4096U &&
        vertices[155].y_q16_16 == 320U * 4096U && vertices[155].z_q16_16 == 51806U);
#endif
    for (pass = 0; pass <
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
            5U
#else
            2U
#endif
            ; pass++) {
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
        const struct i915_tkernel_3d_texture_mesh_vertex *pose = poses + pass * vertex_count;
        uint32_t shift = 0U;
#elif I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
        const struct i915_tkernel_3d_texture_mesh_vertex *pose = pass ? alternate : vertices;
        uint32_t shift = 0U;
#else
        const struct i915_tkernel_3d_texture_mesh_vertex *pose = vertices;
        uint32_t shift = pass * 64U;
#endif
        for (i = 0; i < 1024U * 1024U; i++) {
            pixels[i] = I915_TKERNEL_3D_TEST_BACKGROUND;
            depths[i] = 1U << 24;
        }
#if I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST
        ref_house(pose, image, shift, 78U, ~0U);
        memcpy(baseline_reference, reference, sizeof(baseline_reference));
#endif
        ref_house(pose, image, shift, I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST ? 94U : 78U,
            ~0U);
#if I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST
        {
            uint32_t changed = 0U;
            for (i = 0; i < 1024U * 1024U; i++)
                changed += baseline_reference[i] != reference[i];
            assert(changed > 1000U);
            for (i = 0; i < 8U; i++)
                assert(pose[158U + i * 4U].z_q16_16 !=
                    pose[158U + i * 4U + (i == 0U ? 1U : 2U)].z_q16_16);
        }
#endif
#if I915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST
        memcpy(baseline_reference, reference, sizeof(baseline_reference));
        ref_house(pose, image, shift, 110U, ~0U);
        {
            uint32_t changed = 0U;
            for (i = 0; i < 1024U * 1024U; i++)
                changed += baseline_reference[i] != reference[i];
            assert(changed > 1000U);
            for (i = 0; i < 8U; i++) {
                if (i == 6U) continue;
                assert(pose[190U + i * 4U].z_q16_16 !=
                    pose[190U + i * 4U + 1U].z_q16_16);
            }
            memcpy(baseline_reference, reference, sizeof(baseline_reference));
            for (i = 0; i < 8U; i++) {
                uint32_t pixel, contribution = 0U;
                ref_house(pose, image, shift, 110U, i);
                for (pixel = 0; pixel < 1024U * 1024U; pixel++)
                    contribution += baseline_reference[pixel] != reference[pixel];
                assert(contribution >= 100U);
            }
            memcpy(reference, baseline_reference, sizeof(reference));
        }
#endif
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
        if (!I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST && (pass == 0U || pass == 4U)) {
            uint64_t hash = 14695981039346656037ULL;
            for (i = 0; i < 1024U * 1024U; i++) {
                hash ^= reference[i];
                hash *= 1099511628211ULL;
            }
            assert(hash == (pass == 0U ? 7972042033436023926ULL :
                17727536979533560493ULL));
        }
#endif
        for (t = 0; t < index_count / 3U; t++) {
            struct i915_tkernel_3d_triangle_input triangle;
            int64_t uv[3][2];
            for (j = 0; j < 3; j++) {
                const struct i915_tkernel_3d_texture_mesh_vertex *v;
                assert(indices[t * 3U + j] < vertex_count);
                v = &pose[indices[t * 3U + j]];
                triangle.vertices[j].x_q16_16 = v->x_q16_16 + shift * 4096U;
                triangle.vertices[j].y_q16_16 = v->y_q16_16;
                triangle.vertices[j].z_q16_16 = v->z_q16_16;
                triangle.vertices[j].rgb8 = 0;
                uv[j][0] = v->u_q16_16;
                uv[j][1] = v->v_q16_16;
            }
            assert(uv[0][0] == uv[1][0] && uv[0][0] == uv[2][0]);
            assert(uv[0][1] == uv[1][1] && uv[0][1] == uv[2][1]);
            if (triangle.vertices[0].z_q16_16 != triangle.vertices[1].z_q16_16 ||
                triangle.vertices[0].z_q16_16 != triangle.vertices[2].z_q16_16)
                changed_depth++;
            if (tk3d_texture_rasterize(&triangle, uv, image, pixels, depths, &distinct) != 0) {
                fprintf(stderr, "invalid split triangle pose %u index %u: (%u,%u) (%u,%u) (%u,%u)\n",
                    pass, t,
                    triangle.vertices[0].x_q16_16 / 4096U, triangle.vertices[0].y_q16_16 / 4096U,
                    triangle.vertices[1].x_q16_16 / 4096U, triangle.vertices[1].y_q16_16 / 4096U,
                    triangle.vertices[2].x_q16_16 / 4096U, triangle.vertices[2].y_q16_16 / 4096U);
                assert(0);
            }
        }
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
        if (pass == 0U)
            memcpy(first_pose_pixels, pixels, sizeof(first_pose_pixels));
        else {
            uint32_t different = 0U;
            for (i = 0; i < 1024U * 1024U; i++)
                if (pixels[i] != first_pose_pixels[i]) different++;
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
            assert(different > 1000U);
            memcpy(first_pose_pixels, pixels, sizeof(first_pose_pixels));
#else
            assert(different > 10000U);
#endif
        }
#endif
        for (i = 0; i < 1024U * 1024U; i++) {
            if (pixels[i] != I915_TKERNEL_3D_TEST_BACKGROUND) visible++;
            if (pixels[i] != reference[i]) {
                fprintf(stderr, "pose %u mismatch %u,%u: %08x vs %08x depth %u vs %.6f\n",
                    pass, i % 1024U, i / 1024U, pixels[i], reference[i], depths[i], reference_depth[i]);
                assert(pixels[i] == reference[i]);
            }
        }
    }
    assert(changed_depth > 0U && visible > 100000U);
    called++;
    return 0;
}
''' + extract_function(app, "static int acrn_gpu_app_project_house_vertex(") + \
            "\n#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST\n" + \
            extract_function(app, "static int acrn_gpu_app_house_split_visible(") + \
            "\n#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST\n" + \
            extract_function(app, "static int acrn_gpu_app_house_intermediate_split_valid(") + \
            "\n#endif\n" + \
            "\n#endif\n" + \
            extract_function(app, "static void acrn_gpu_app_texture_mesh_draw(") + r'''
int main(void) {
    acrn_gpu_app_texture_image.width = 64U;
    acrn_gpu_app_texture_image.height = 64U;
    acrn_gpu_app_texture_mesh_draw();
    assert(called == 1U && errors == 0U);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            (path / "test.c").write_text(source)
            for poses, smooth, details, large, features in ((0, 0, 0, 0, 0), (1, 0, 0, 0, 0),
                    (1, 1, 0, 0, 0), (1, 1, 1, 0, 0), (1, 1, 1, 1, 0),
                    (1, 1, 1, 1, 1)):
                subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra",
                                "-Werror", f"-DI915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST={poses}",
                                f"-DI915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST={smooth}",
                                f"-DI915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST={details}",
                                f"-DI915_GPU_TEXTURE_MESH_LARGE_TEST={large}",
                                f"-DI915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST={features}",
                                str(path / "test.c"), "-o", str(path / "test")],
                               check=True)
                subprocess.run([str(path / "test")], check=True)

    def test_texture_mock_executor(self):
        engine = (ROOT / "i915_gpu_engine.c").read_text()
        lifecycle = engine[engine.index("static int gpu_engine_lifecycle_guard("):
                           engine.index("static int gpu_engine_journal_ready(void)")]
        harness = HARNESS.replace(
            "static void gpu_engine_log_hex(const char *s, uint32_t value) {",
            "static void gpu_engine_log_hex(const char *s, uint32_t value) {\n"
            "    if (scenario == 902 && !strcmp(s, \"triangle expected covered pixels\")) "
            "assert(value == 73536U);", 1)
        harness = harness.replace(
            "static int tk_dly_tsk(int ms) {",
            "static unsigned smooth_holds __attribute__((unused));\n"
            "static int tk_dly_tsk(int ms) {\n"
            "#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST\n"
            "    if (ms == 100) { assert(submits >= 2U && hdmi_vblanks == submits); "
            "if (submits == 2U) clear_delays++; "
            "smooth_holds++; if ((scenario == 1057 && submits == 2U) || "
            "(scenario == 1058 && submits == 7U)) return -1; "
            "clock_ms += 100U; return 0; }\n"
            "#endif\n"
            "#if I915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST\n"
            "    if (ms >= 5000) assert(ms == 5000);\n"
            "#elif GPU_TEST_3D_RCS_TEXTURE_APP_INPUT\n"
            "    if (ms >= 5000) { assert(ms == 10000); ms = 5000; }\n"
            "#else\n"
            "    if (ms >= 5000) assert(ms == 5000);\n"
            "#endif\n", 1)
        source = (harness + engine_support() + lifecycle +
                  extract_function(engine, "static uint32_t gpu_engine_mocs_offset(") +
                  extract_function(engine, "int i915_gpu_engine_build_csb(") +
                  '\n#include "i915_tkernel_3d_lib.c"\n' +
                  extract_function((ROOT / "acrn_gpu_direct_test.c").read_text(),
                                   "static void acrn_gpu_texture_custom_fixture(") +
                  extract_function((ROOT / "acrn_gpu_direct_test.c").read_text(),
                                   "static void acrn_gpu_texture_image_fixture("))
        source += '\n#if I915_GPU_OBJ_MODEL_TEST\n#include "acrn_gpu_obj_model.inc"\n#endif\n'
        source += r'''
#if I915_GPU_TEXTURE_MESH_TEST
static struct i915_tkernel_3d_texture_image_input acrn_gpu_app_texture_image;
static int app_mesh_result;
static unsigned fixture_errors;
#if I915_GPU_OBJ_MODEL_TEST
static struct i915_tkernel_3d_texture_mesh_vertex mock_obj_pose[42];
#endif
static void cst_puts(const char *text) {
    if (strstr(text, "house fixture requires")) fixture_errors++;
    gpu_log(text);
}
#if I915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST
static void cst_putu64(uint64_t value) { (void)value; }
#endif
#if !I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
static int acrn_gpu_direct_test_texture_mesh_main(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *vertices, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count) {
    app_mesh_result = i915_tkernel_3d_draw_texture_mesh_once(
        image, vertices, vertex_count, indices, index_count);
    return app_mesh_result;
}
#endif
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
static struct i915_tkernel_3d_texture_mesh_vertex mock_pose[5]
    [I915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST ? 3184 :
        I915_GPU_TEXTURE_MESH_LARGE_TEST && I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST ?
        4192 : I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST ? 2822 : 2806];
#else
static struct i915_tkernel_3d_texture_mesh_vertex mock_pose[2][2806];
#endif
static uint16_t mock_bad_indices[I915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST ? 9216 :
    I915_GPU_TEXTURE_MESH_LARGE_TEST &&
    I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST ? 12288 : 8178];
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
static int acrn_gpu_direct_test_texture_mesh_camera_main(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *poses, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count) {
    assert(vertex_count == (I915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST ? 3184U :
        I915_GPU_TEXTURE_MESH_LARGE_TEST &&
        I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST ? 4192U :
        I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST ? 2822U : 2806U));
    memcpy(mock_pose, poses, sizeof(mock_pose));
    if (scenario == 1059) {
        app_mesh_result = i915_tkernel_3d_draw_texture_mesh_poses_once(
            image, mock_pose[0], mock_pose[4], vertex_count, indices, index_count);
        return app_mesh_result;
    }
    if (scenario == 1050)
        mock_pose[4][indices[0]].z_q16_16 = 65536U;
    if (scenario == 1053) {
        memcpy(mock_bad_indices, indices, sizeof(mock_bad_indices));
        mock_bad_indices[0] = (uint16_t)vertex_count;
        indices = mock_bad_indices;
    }
    if (scenario == 1054)
        mock_pose[3][indices[1]] = mock_pose[3][indices[0]];
    app_mesh_result = i915_tkernel_3d_draw_texture_mesh_camera_once(
        image, scenario == 1051 ? NULL :
            scenario == 1052 ? tk3d_texture_camera_poses[0] : mock_pose[0],
        vertex_count, indices, index_count);
    return app_mesh_result;
}
#else
static int acrn_gpu_direct_test_texture_mesh_poses_main(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *vertices,
    const struct i915_tkernel_3d_texture_mesh_vertex *alternate, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count) {
    assert(vertex_count == 2806U);
    memcpy(mock_pose[0], vertices, sizeof(mock_pose[0]));
    memcpy(mock_pose[1], alternate, sizeof(mock_pose[1]));
    if (scenario == 1050)
        mock_pose[1][indices[0]].z_q16_16 = 65536U;
    if (scenario == 1053) {
        memcpy(mock_bad_indices, indices, sizeof(mock_bad_indices));
        mock_bad_indices[0] = (uint16_t)vertex_count;
        indices = mock_bad_indices;
    }
    if (scenario == 1054)
        mock_pose[1][indices[1]] = mock_pose[1][indices[0]];
    app_mesh_result = i915_tkernel_3d_draw_texture_mesh_poses_once(
        image, vertices, scenario == 1051 ? NULL :
            scenario == 1052 ? tk3d_texture_mesh_alternate : mock_pose[1],
        vertex_count, indices, index_count);
    return app_mesh_result;
}
#endif
#endif
''' + "\n#if I915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST\n" + \
            extract_function((ROOT / "acrn_device_test.c").read_text(),
                             "static int acrn_gpu_app_project_house_vertex(") + \
            "\n#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST\n" + \
            extract_function((ROOT / "acrn_device_test.c").read_text(),
                             "static int acrn_gpu_app_house_split_visible(") + \
            "\n#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST\n" + \
            extract_function((ROOT / "acrn_device_test.c").read_text(),
                             "static int acrn_gpu_app_house_intermediate_split_valid(") + \
            "\n#endif\n" + \
            "\n#endif\n" + \
            "\n#endif\n" + extract_function((ROOT / "acrn_device_test.c").read_text(),
                       "static void acrn_gpu_app_texture_mesh_draw(") + "\n#endif\n"
        reference_source = pathlib.Path(__file__).read_text()
        source += "\n#if I915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST\n" + \
            "static uint32_t reference[1024U * 1024U];\n" + \
            "static double reference_depth[1024U * 1024U];\n" + \
            extract_function(reference_source, "static int64_t ref_edge(") + \
            extract_function(reference_source, "static void ref_triangle(") + \
            extract_function(reference_source, "static void ref_house(") + "\n#endif\n"
        source += r'''
static struct i915_tkernel_3d_texture_input *caller_input;
static struct i915_tkernel_3d_texture_image_input *caller_image;
#if I915_GPU_DMA16_PROBE
static unsigned observed_dma_pages;
#endif
#if I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST
static int mock_house_rect(uint32_t x, uint32_t y,
    uint32_t x0, uint32_t y0, uint32_t x1, uint32_t y1) {
    return x >= x0 * 16U && x < x1 * 16U &&
        y >= y0 * 16U && y < y1 * 16U;
}

static uint32_t mock_scene_pixel(uint32_t x, uint32_t y) {
    int32_t dx = (int32_t)(2U * x + 1U) - 1024;
    int32_t side_diagonal = 4 * (int32_t)(2U * y + 1U) -
        3 * (int32_t)(2U * x + 1U);
    uint32_t side_cross = 2U * (2U * y + 1U) + (2U * x + 1U);
    if (mock_house_rect(x, y, 33, 43, 34, 45))
        return 0xff536f7eU;
    if (mock_house_rect(x, y, 37, 11, 44, 13))
        return 0xff294556U;
    if (mock_house_rect(x, y, 28, 34, 36, 35) ||
        mock_house_rect(x, y, 20, 40, 21, 41) ||
        mock_house_rect(x, y, 23, 40, 24, 41) ||
        mock_house_rect(x, y, 26, 40, 27, 41) ||
        mock_house_rect(x, y, 39, 40, 40, 41) ||
        mock_house_rect(x, y, 42, 40, 43, 41))
        return 0xff536f7eU;
    if (((mock_house_rect(x, y, 20, 29, 22, 33) ||
          mock_house_rect(x, y, 24, 29, 26, 33) ||
          mock_house_rect(x, y, 20, 35, 22, 39) ||
          mock_house_rect(x, y, 24, 35, 26, 39)) ||
         (mock_house_rect(x, y, 38, 29, 40, 33) ||
          mock_house_rect(x, y, 42, 29, 44, 33) ||
          mock_house_rect(x, y, 38, 35, 40, 39) ||
          mock_house_rect(x, y, 42, 35, 44, 39))) ||
        mock_house_rect(x, y, 51, 29, 52, 33) ||
        mock_house_rect(x, y, 53, 29, 54, 33) ||
        mock_house_rect(x, y, 51, 35, 52, 39) ||
        mock_house_rect(x, y, 53, 35, 54, 39) ||
        mock_house_rect(x, y, 30, 20, 32, 21) ||
        mock_house_rect(x, y, 33, 20, 34, 21))
        return 0xff375b72U;
    if (mock_house_rect(x, y, 19, 28, 27, 40) ||
        mock_house_rect(x, y, 37, 28, 45, 40) ||
        mock_house_rect(x, y, 50, 28, 55, 40) ||
        mock_house_rect(x, y, 29, 19, 35, 22))
        return 0xff294556U;
    if (mock_house_rect(x, y, 29, 36, 35, 52) ||
        mock_house_rect(x, y, 19, 41, 27, 43) ||
        mock_house_rect(x, y, 37, 41, 45, 43))
        return 0xff4b3426U;
    if (mock_house_rect(x, y, 27, 52, 37, 54) ||
        mock_house_rect(x, y, 25, 54, 39, 56) ||
        mock_house_rect(x, y, 38, 12, 43, 24) ||
        mock_house_rect(x, y, 17, 28, 19, 40) ||
        mock_house_rect(x, y, 27, 28, 29, 40))
        return 0xff80614bU;
    if (mock_house_rect(x, y, 16, 50, 48, 52))
        return 0xff294556U;
    if (x >= 512U && x < 896U && side_diagonal > -2816 &&
        side_diagonal < -1536 && side_cross > 1792U && side_cross < 3072U)
        return 0xff294556U;
    if (x >= 256U && x < 768U && y >= 192U && y < 384U &&
        4 * ((int32_t)(2U * y + 1U) - 384) > 3 * (dx < 0 ? -dx : dx))
        return 0xff536f7eU;
    if (x >= 768U && x < 896U && side_cross > 3072U && side_cross < 4864U)
        return 0xff4b3426U;
    if (mock_house_rect(x, y, 16, 24, 48, 52))
        return 0xff66452dU;
    return I915_TKERNEL_3D_TEST_BACKGROUND;
}
#endif
ER i915_dma_cpu_page_ref(VP mapped, UINT page, I915_DMA_CPU_PAGEINFO *info) {
#if I915_GPU_DMA16_PROBE
    assert(page == observed_dma_pages++);
#endif
    if (scenario == 905 && page == 0U) {
        assert(caller_input != NULL);
        caller_input->pixels[0] = 0xDEADBEEFU;
        caller_input->uv_q16_16[0][0] = 0;
    }
    if (scenario == 909 && page == 0U) {
        assert(caller_image != NULL);
        caller_image->width = 1U;
        caller_image->pixels[0] = 0xDEADBEEFU;
        caller_image->uv_q16_16[0][0] = 0;
    }
    memset(info, 0, sizeof(*info));
    info->version = 1U;
    info->virtual_address = (uint32_t)(uintptr_t)mapped + page * 4096U;
    info->physical_address = I915_GPU_ENGINE_ACRN_DMA_BASE + page * 4096U;
    info->pde = 1U;
    info->pte = info->physical_address | 1U;
    return E_OK;
}
static void emulate_triangle(uint32_t *batch, uint64_t pml4) {
    uint32_t capture_dwords = tk3d_triangle_streamout_insert_dwords(3U);
    uint32_t ps = tk3d_triangle.plan.spans[11].destination_dword + 8U;
    uint32_t vb = tk3d_triangle.plan.spans[17].destination_dword + 10U + capture_dwords +
        (I915_GPU_TEXTURE_DEPTH_TEST ? 2U : 0U);
    uint32_t *texture = dma_pointer(ppgtt_address(pml4, tk3d_texture.layout.virtual_address));
    uint32_t *target = dma_pointer(ppgtt_address(pml4,
        tk3d_triangle.completion.completion_address + 4096U));
#if I915_GPU_TEXTURE_MESH_TEST
    uint32_t stream = tk3d_triangle.plan.spans[13].destination_dword + 10U;
    uint32_t capture_va = batch[stream + 2U];
    uint32_t *capture = dma_pointer(ppgtt_address(pml4, capture_va));
    uint32_t *counter = dma_pointer(ppgtt_address(pml4, batch[stream + 5U]));
#else
    uint32_t *capture = dma_pointer(ppgtt_address(pml4,
        tk3d_triangle.sync.scratch_address + TK3D_VS_CAPTURE_OFFSET));
    uint32_t *counter = dma_pointer(ppgtt_address(pml4,
        tk3d_triangle.sync.scratch_address + TK3D_VS_CAPTURE_OFFSET + TK3D_VS_CAPTURE_BYTES));
#endif
    uint32_t *completion = dma_pointer(ppgtt_address(pml4,
        tk3d_triangle.completion.completion_address));
    uint32_t *vertices = dma_pointer(ppgtt_address(pml4, batch[vb + 2U]));
    uint32_t *surface = dma_pointer(ppgtt_address(pml4, tk3d_triangle.layout.surface_base + 128U));
    uint32_t *binding = dma_pointer(ppgtt_address(pml4, tk3d_triangle.layout.binding_pool_base + 256U));
    uint32_t *sampler = dma_pointer(ppgtt_address(pml4,
        tk3d_triangle.viewport.candidate.dynamic_base + 336U));
    const uint32_t *texture_source = tk3d_texture_custom_input_ready ?
        tk3d_texture.image_page : tk3d_texture.data.texture_page;
    uint32_t x, y;
#if I915_GPU_TEXTURE_MESH_TEST
    assert(capture_va == tk3d_triangle.request.virtual_base +
        tk3d_texture_buffers.capture_offset + TK3D_VS_CAPTURE_OFFSET);
    assert(batch[stream + 5U] == capture_va + TK3D_VS_CAPTURE_BYTES);
    for (x = 1U; x < TK3D_TEXTURE_CAPTURE_PAGES; x++)
        assert(ppgtt_address(pml4, capture_va + x * GPU_TEST_PAGE_SIZE) ==
            ppgtt_address(pml4, capture_va) + x * GPU_TEST_PAGE_SIZE);
    for (x = 1U; x < TK3D_TEXTURE_VERTEX_PAGES; x++)
        assert(ppgtt_address(pml4, batch[vb + 2U] + x * GPU_TEST_PAGE_SIZE) ==
            ppgtt_address(pml4, batch[vb + 2U]) + x * GPU_TEST_PAGE_SIZE);
    if ((scenario >= 930 && scenario <= 934) || scenario == 936 || scenario == 937 ||
        scenario == 966 || scenario == 969 || scenario == 970 ||
        scenario == 972 || scenario == 975 || scenario == 983 || scenario == 991 ||
        scenario == 1042 || scenario == 1050 ||
        (scenario >= 1060 && scenario <= 1073) ||
        (I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST &&
            (scenario >= 1055 && scenario <= 1059)) ||
        (I915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST && scenario >= 938 && scenario <= 946) ||
        (I915_GPU_TEXTURE_MESH_REPEAT_TEST && scenario >= 950 && scenario <= 958) ||
        (I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST &&
            (scenario == 960 || scenario == 961 || scenario == 963 ||
             scenario == 964 || scenario == 967 || scenario == 968 || scenario == 971 ||
             scenario == 973 || scenario == 974 ||
             (scenario >= 976 && scenario <= 982) ||
             (scenario >= 984 && scenario <= 990) ||
             (scenario >= 1001 && scenario <= 1041) ||
             (scenario >= 1043 && scenario <= 1049))) ||
        (I915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST && scenario == 962)) {
        uint32_t vertex_count = scenario == 936 ? 3U : scenario == 937 ? 36U :
            scenario == 966 ? 8178U : scenario == 1065 ? 36U :
            scenario == 1071 ? 18U :
            scenario == 1072 ? 42U :
            scenario == 1073 ? 42U :
            (scenario == 1066 || scenario == 1067) ? 42U :
            (scenario >= 1068 && scenario <= 1070) ? 6U :
            (scenario >= 1060 && scenario <= 1064) ? 16371U :
            scenario == 1050 ? 7296U :
            scenario == 1042 ? 3648U :
            scenario == 991 ? 1824U : scenario == 969 ? 72U :
            scenario == 970 ? 114U : scenario == 972 ? 228U :
            scenario == 975 ? 456U : scenario == 983 ? 912U :
            I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST &&
                ((scenario >= 951 && scenario <= 958) || scenario >= 960) ?
                (I915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST ? 9216U :
                 I915_GPU_TEXTURE_MESH_LARGE_TEST &&
                 I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST ? 12288U : 8178U) :
            scenario == 934 || scenario >= 938 ? 12U : 9U;
        int squares = scenario == 934 ||
            (scenario >= 938 && scenario != 966 && scenario != 969 &&
             scenario != 970 && scenario != 972 && scenario != 975 &&
             scenario != 983 && scenario != 991 && scenario != 1042 &&
             scenario != 1050 && (scenario < 1060 || scenario > 1064));
        uint32_t draw = tk3d_triangle.plan.spans[19].destination_dword +
            9U + capture_dwords + 4U;
        uint32_t depth_packet = tk3d_triangle.plan.spans[15].destination_dword +
            8U + capture_dwords + 4U;
        uint32_t depth_test = tk3d_triangle.plan.spans[14].destination_dword +
            8U + capture_dwords + 21U + 4U;
        uint32_t depth_va = batch[depth_packet + 2U];
#if I915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST
        if (submits >= 2U) {
            uint32_t n;
            uint32_t count = tk3d_triangle.batch.dword_count + 13U + capture_dwords;
            assert(pml4 == tk3d_texture_frame2.request.table_physical[0] &&
                pml4 != tk3d_texture.request.table_physical[0]);
            assert(batch[count - 3U] == submits && batch[count - 1U] == 0x05000000U);
            for (n = 0U; n < tk3d_texture_frame2.request.mapping_count; n++) {
                uint64_t va = tk3d_texture_frame2.request.mappings[n].virtual_address;
                uint64_t first = ppgtt_address(tk3d_texture.request.table_physical[0], va);
                uint64_t second = ppgtt_address(pml4, va);
                assert(second == tk3d_texture_frame2.request.mappings[n].physical_address);
                if (va >= tk3d_texture.layout.virtual_address &&
                    va < tk3d_texture.layout.virtual_address + tk3d_texture.layout.page_bytes)
                    assert(second == first);
                else
                    assert(second == first + TK3D_TEXTURE_FRAME2_DELTA);
            }
        }
#endif
        assert((scenario == 1068 && tk3d_texture.layout.width == 64U &&
            tk3d_texture.layout.height == 1U) ||
            ((scenario == 1069 || scenario == 1070) && tk3d_texture.layout.width == 31U &&
            tk3d_texture.layout.height == 7U) ||
            ((scenario >= 1065 && scenario <= 1067) && tk3d_texture.layout.width == 2U &&
            tk3d_texture.layout.height == 2U) ||
            (squares && tk3d_texture.layout.width == 64U &&
            tk3d_texture.layout.height == 64U) ||
            (!squares && tk3d_texture.layout.width == 2U &&
            tk3d_texture.layout.height == 1U));
        assert(batch[draw] == 0x7b000005U && batch[draw + 2U] == vertex_count);
        assert(batch[vb] == 0x78080003U && batch[vb + 4U] == vertex_count * 32U);
        assert(batch[depth_test] == 0x784e0102U &&
            batch[depth_test + 1U] == ((2U << 5) | 3U));
        for (x = 0U; x < 1024U; x++) {
            uint32_t *d = dma_pointer(ppgtt_address(pml4, depth_va + x * 4096U));
            for (y = 0U; y < 1024U; y++) assert(d[y] == 0x3f800000U);
#if I915_GPU_TEXTURE_MESH_REPEAT_TEST
            d[0] = 0x3e800000U;
#endif
        }
#if I915_GPU_TEXTURE_MESH_REPEAT_TEST
        assert(*counter == UINT32_MAX);
        for (x = 0U; x < TK3D_VS_CAPTURE_BYTES / 4U; x++)
            assert(capture[x] == TK3D_VS_CAPTURE_SENTINEL);
        for (x = 0U; x < 1024U * 1024U; x++)
            assert(target[x] == I915_TKERNEL_3D_TEST_BACKGROUND);
#endif
        memcpy(capture, vertices, vertex_count * 32U);
        *counter = vertex_count * 32U;
        if (scenario == 932 || (scenario == 941 && submits == 2U) ||
            (scenario == 954 && submits == 4U)) capture[8U * 8U] ^= 1U;
        if (scenario == 967) capture[8177U * 8U] ^= 1U;
        if (scenario == 968) capture[8178U * 8U] ^= 1U;
        if (scenario == 1061) capture[(vertex_count - 1U) * 8U] ^= 1U;
        if (scenario == 1062) capture[vertex_count * 8U] ^= 1U;
        if (scenario == 1063) capture[8184U * 8U] ^= 1U;
        if (scenario == 1064) capture[16248U * 8U] ^= 1U;
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
        if (scenario == 1055 && submits == 2U) capture[(vertex_count - 1U) * 8U] ^= 1U;
        if (scenario == 1056 && submits == 7U) capture[vertex_count * 8U] ^= 1U;
#endif
        if (scenario == 971) capture[120U * 8U] ^= 1U;
        if (scenario == 973) capture[248U * 8U] ^= 1U;
        if (scenario == 974) capture[376U * 8U] ^= 1U;
        if (scenario == 976) capture[504U * 8U] ^= 1U;
        if (scenario == 977) capture[632U * 8U] ^= 1U;
        if (scenario == 978) capture[760U * 8U] ^= 1U;
        if (scenario == 979) capture[888U * 8U] ^= 1U;
        if (scenario >= 984 && scenario <= 990)
            capture[(1016U + (scenario - 984U) * 128U) * 8U] ^= 1U;
        if (scenario >= 1001 && scenario <= 1013)
            capture[(2040U + (scenario - 1001U) * 128U) * 8U] ^= 1U;
        if (scenario >= 1014 && scenario <= 1041)
            capture[(3704U + (scenario - 1014U) * 128U) * 8U] ^= 1U;
        if (scenario >= 1043 && scenario <= 1049)
            capture[(7288U + (scenario - 1043U) * 128U) * 8U] ^= 1U;
#if I915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
        {
            uint32_t step = (submits - 1U) % 8U;
            uint32_t pose = scenario == 1059 ? ((submits & 1U) ? 0U : 4U) :
                step <= 4U ? step : 8U - step;
            if (scenario < 1065 || scenario > 1073)
                assert(!memcmp(tk3d_texture_mesh_vertices, mock_pose[pose],
                sizeof(mock_pose[0])));
        }
#else
        assert(!memcmp(tk3d_texture_mesh_vertices, mock_pose[(submits + 1U) % 2U],
            sizeof(mock_pose[0])));
#endif
#endif
        if (scenario >= 1065 && scenario <= 1073) {
            uint32_t n;
#if I915_GPU_OBJ_MODEL_TEST
            assert(!memcmp(tk3d_texture_mesh_vertices, mock_obj_pose,
                vertex_count * sizeof(mock_obj_pose[0])));
#endif
            for (n = 0U; n < 1024U * 1024U; n++) {
                reference[n] = I915_TKERNEL_3D_TEST_BACKGROUND;
                reference_depth[n] = 65536.0;
            }
            for (n = 0U; n < vertex_count; n += 3U)
                ref_triangle(&tk3d_texture_mesh_vertices[tk3d_texture_mesh_indices[n]],
                    &tk3d_texture_mesh_vertices[tk3d_texture_mesh_indices[n+1U]],
                    &tk3d_texture_mesh_vertices[tk3d_texture_mesh_indices[n+2U]],
                    &tk3d_texture.image_snapshot, 0U);
        } else
        ref_house(tk3d_texture_mesh_vertices, &tk3d_texture.image_snapshot, 0U,
            I915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST ? 110U :
            I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST ? 94U : 78U, ~0U);
#endif
        for (y = 0U; y < 1024U; y++)
            for (x = 0U; x < 1024U; x++) {
                if (squares) {
                    uint32_t hx = x - ((submits % 2U) == 0U ? 64U : 0U);
#if !I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
                    if ((submits % 2U) == 0U && x < 64U) continue;
#endif
#if I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST
#if I915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST
                    target[y * 1024U + x] = reference[y * 1024U + x];
#else
                    target[y * 1024U + x] = mock_scene_pixel(hx, y);
#endif
                    if (scenario == 964 && hx == 464U && y == 520U)
                        target[y * 1024U + x] = 0xff375b72U;
#else
                    if (hx >= 320U && hx < 576U && y >= 304U && y < 560U)
                        target[y * 1024U + x] = 0xff66452dU;
                    if (hx >= 448U && hx < 704U && y >= 448U && y < 704U)
                        target[y * 1024U + x] = 0xff375b72U;
                    if (scenario == 962 && hx >= 448U && hx < 576U &&
                        y >= 448U && y < 560U)
                        target[y * 1024U + x] = 0xff66452dU;
#endif
                } else {
                    if (scenario >= 1060 && scenario <= 1064) {
                        if (x >= 4U && y >= 4U && x < 964U &&
                            80U * ((y - 4U) / 12U) + (x - 4U) / 12U <
                                vertex_count / 3U &&
                            (x - 4U) % 12U + (y - 4U) % 12U < 7U)
                            target[y * 1024U + x] = texture[0];
                    } else if (scenario == 966 || scenario == 969 ||
                        scenario == 970 || scenario == 972 ||
                        scenario == 975 || scenario == 983 || scenario == 991 ||
                        scenario == 1042 || scenario == 1050) {
                        if (x >= 4U && y >= 4U && x < 900U &&
                            64U * ((y - 4U) / 14U) + (x - 4U) / 14U <
                                vertex_count / 3U &&
                            (x - 4U) % 14U + (y - 4U) % 14U < 7U)
                            target[y * 1024U + x] = texture[0];
                    } else if (x >= 64U && y >= 64U && x + y < 639U)
                        target[y * 1024U + x] = scenario == 931 ? texture[0] : texture[1];
                    if (scenario <= 933 && x >= 576U && y >= 64U && x + y < 1023U)
                        target[y * 1024U + x] = texture[0];
                }
            }
        if (scenario == 933 || (scenario == 939 && submits == 1U) ||
            (scenario == 940 && submits == 2U) ||
            (scenario == 953 && submits == 3U))
            target[100U * 1024U + 100U] ^= 1U;
        completion[0] = (scenario == 942 && submits == 2U) ||
            (scenario == 955 && submits == 3U) ? submits + 1U :
            (scenario == 945 && submits == 2U) ||
            (scenario == 957 && submits == 3U) ? 0U : submits;
        completion[1] = 0U;
        return;
    }
#endif
#if I915_GPU_TEXTURE_1024_TEST
    {
        uint32_t *rt = dma_pointer(ppgtt_address(pml4, tk3d_triangle.layout.surface_base +
            tk3d_triangle.layout.surface_state_offset));
        uint32_t *viewport = dma_pointer(ppgtt_address(pml4,
            tk3d_triangle.viewport.candidate.dynamic_base +
            tk3d_triangle.viewport.candidate.viewport_offset));
        uint64_t target_va = tk3d_triangle.completion.completion_address + 4096U;
        uint64_t target_pa = ppgtt_address(pml4, target_va);
        for (x = 0U; x < 1024U; x++)
            assert(ppgtt_address(pml4, target_va + x * 4096U) == target_pa + x * 4096U);
        assert(rt[2] == 0x03ff03ffU && rt[3] == 4095U);
        assert(viewport[0] == 0x44000000U && viewport[1] == 0x44000000U &&
            viewport[3] == 0x44000000U && viewport[4] == 0x44000000U &&
            viewport[13] == 0x447fc000U && viewport[15] == 0x447fc000U);
        assert(batch[tk3d_triangle.plan.spans[1].destination_dword + 2U] == 0x03ff03ffU);
        assert(tk3d_runtime_triangle_covered == 294528U);
    }
#endif
#if I915_GPU_TEXTURE_DEPTH_TEST
    {
        uint32_t depth_packet = tk3d_triangle.plan.spans[15].destination_dword +
            8U + capture_dwords + 4U;
        uint32_t depth_test = tk3d_triangle.plan.spans[14].destination_dword +
            8U + capture_dwords + 21U + 4U;
        uint32_t draw = tk3d_triangle.plan.spans[19].destination_dword +
            9U + capture_dwords + 4U;
        uint32_t depth_va = batch[depth_packet + 2U];
        uint64_t depth_pa = ppgtt_address(pml4, depth_va);
        assert(depth_va == tk3d_triangle.completion.completion_address +
            2U * 4096U + 1024U * 1024U * 4U);
        for (x = 0U; x < 1024U; x++) {
            uint32_t *depth_page = dma_pointer(ppgtt_address(pml4, depth_va + x * 4096U));
            assert(ppgtt_address(pml4, depth_va + x * 4096U) == depth_pa + x * 4096U);
            for (y = 0U; y < 1024U; y++)
                assert(depth_page[y] == 0x3f800000U);
        }
        assert(batch[depth_packet] == 0x78050006U);
        assert(batch[depth_packet + 1U] == ((1U << 29) | (1U << 28) |
            (1U << 24) | 4095U));
        assert(batch[depth_packet + 4U] == ((1023U << 17) | (1023U << 1)));
        assert(batch[depth_test] == 0x784e0102U &&
            batch[depth_test + 1U] == ((2U << 5) | 3U));
        assert(batch[draw] == 0x7b000005U && batch[draw + 2U] == 6U);
        for (x = 0U; x < 3U; x++) {
            assert(vertices[x * 8U + 2U] == 0x3e800000U);
            assert(vertices[(x + 3U) * 8U + 2U] == 0x3f400000U);
            assert(vertices[(x + 3U) * 8U + 4U] == 0U &&
                vertices[(x + 3U) * 8U + 5U] == 0U);
        }
    }
#endif
#if I915_GPU_DMA16_PROBE
    assert(pml4 == tk3d_texture.request.table_physical[0]);
    for (x = 0; x < I915_GPU_ENGINE_PPGTT_TABLES; x++)
        assert(tk3d_texture.request.table_physical[x] >=
                   I915_GPU_ENGINE_ACRN_DMA_BASE + I915_GPU_DMA_BYTES / 2U &&
               tk3d_texture.request.table_physical[x] <
                   I915_GPU_ENGINE_ACRN_DMA_BASE + I915_GPU_DMA_BYTES);
#endif
#if I915_GPU_TEXTURE_UPPER_PROBE
#if I915_GPU_DMA32_PROBE
#if I915_GPU_WIDE_PPGTT_TEST
    assert(tk3d_texture.layout.virtual_address == I915_GPU_RCS_APERTURE_OFFSET + 0x01001000U);
#else
    assert(tk3d_texture.layout.virtual_address == I915_GPU_RCS_APERTURE_OFFSET + 0x1C000U);
#endif
#endif
    assert(tk3d_texture.layout.offset == I915_GPU_DMA_BYTES / 2U + 4096U);
    assert(tk3d_texture.layout.physical_address ==
           I915_GPU_ENGINE_ACRN_DMA_BASE + I915_GPU_DMA_BYTES / 2U + 4096U);
    for (x = 0U; x < tk3d_texture.layout.page_bytes; x += 4096U)
        assert(ppgtt_address(pml4, tk3d_texture.layout.virtual_address + x) ==
               I915_GPU_ENGINE_ACRN_DMA_BASE + I915_GPU_DMA_BYTES / 2U + 4096U + x);
#endif
    assert(batch[ps] == 0x782F0000U && batch[ps + 1U] == 320U);
    assert(batch[ps + 2U] == 0x7820000AU &&
        batch[ps + 5U] == ((2U << 18) | (1U << 27)));
    assert((tk3d_triangle.sync.fields.after_words[1] & (1U << 10)) != 0U);
    assert(batch[vb] == 0x78080003U &&
        batch[vb + 4U] == (I915_GPU_TEXTURE_DEPTH_TEST ? 192U : 96U));
    assert(binding[0] == 64U && binding[1] == 128U);
    assert(surface[8] == tk3d_texture.layout.virtual_address);
    assert(!memcmp(sampler, tk3d_texture.sampler.words, 16U));
    assert(!memcmp(vertices, tk3d_texture.data.vertices, 96U));
    assert(tk3d_texture.request.mapping_count ==
        tk3d_triangle.request.mapping_count +
            tk3d_texture.layout.page_bytes / GPU_TEST_PAGE_SIZE);
    assert(!memcmp(texture, texture_source,
        tk3d_texture.layout.page_bytes));
    if ((scenario >= 908 && scenario <= 922) ||
        (I915_GPU_TEXTURE_1024_TEST && scenario == 926) ||
        (I915_GPU_TEXTURE_DEPTH_TEST && (scenario == 927 || scenario == 928))) {
        uint32_t width = scenario == 922 ? 64U :
            scenario == 909 || (scenario >= 913 && scenario <= 915) ? 17U :
            scenario == 910 ? 1U : scenario >= 916 && scenario <= 918 ? 13U :
            scenario >= 919 ? 31U : 32U;
        uint32_t height = scenario == 922 ? 64U :
            scenario == 909 || (scenario >= 913 && scenario <= 915) ? 19U :
            scenario == 910 ? 1U : scenario >= 916 && scenario <= 918 ? 11U :
            scenario >= 919 ? 7U : 32U;
        uint32_t pitch = ((width + 15U) / 16U) * 16U;
        assert(tk3d_texture.layout.width == width && tk3d_texture.layout.height == height);
        assert(tk3d_texture.layout.page_bytes ==
            ((tk3d_texture.layout.image_bytes + GPU_TEST_PAGE_SIZE - 1U) /
             GPU_TEST_PAGE_SIZE) * GPU_TEST_PAGE_SIZE);
        if (scenario == 922)
            assert(tk3d_texture.layout.image_bytes == 16384U &&
                tk3d_texture.layout.page_bytes == 16384U);
        assert(surface[1] == (0x86000000U | ((height + 3U) / 4U)));
        assert(surface[2] == ((height - 1U) << 16 | (width - 1U)));
        assert(surface[3] == pitch * 4U - 1U);
        if (width == 13U) {
            assert(pitch == 16U);
            assert((surface[1] & 0xffffU) == 3U);
        }
        for (y = 0U; y < tk3d_texture.layout.page_bytes /
                sizeof(uint32_t) / pitch; y++)
            for (x = 0U; x < pitch; x++) {
                uint32_t expected = 0U;
                if (y < height && x < width)
                    expected = width == 1U && height == 1U ? 0x5D30C0E0U :
                        (((17U * x + 29U * y) & 255U) << 24) |
                        ((x * 255U / (width > 1U ? width - 1U : 1U)) << 16) |
                        ((y * 255U / (height > 1U ? height - 1U : 1U)) << 8) |
                        ((x ^ y) * 255U / 31U);
                assert(texture[y * pitch + x] == expected);
            }
    }
    memcpy(capture, vertices, I915_GPU_TEXTURE_DEPTH_TEST ? 192U : 96U);
    if (scenario == 2)
        capture[0] ^= 1U;
    *counter = I915_GPU_TEXTURE_DEPTH_TEST ? 192U : 96U;
    for (y = 0U; y < TK3D_RUNTIME_TARGET_WIDTH; y++)
        for (x = 0U; x < TK3D_RUNTIME_TARGET_WIDTH; x++)
            if (x >= TK3D_RUNTIME_TARGET_WIDTH / 8U &&
                y >= TK3D_RUNTIME_TARGET_WIDTH / 8U &&
                x + y < TK3D_RUNTIME_TARGET_WIDTH - 1U) {
                if ((scenario >= 908 && scenario <= 922) ||
                    (I915_GPU_TEXTURE_1024_TEST && scenario == 926) ||
                    (I915_GPU_TEXTURE_DEPTH_TEST && scenario == 927)) {
                    uint32_t width = tk3d_texture.layout.width;
                    uint32_t height = tk3d_texture.layout.height;
                    double u0 = (double)tk3d_texture.image_snapshot.uv_q16_16[0][0] / 65536.0;
                    double u1 = (double)tk3d_texture.image_snapshot.uv_q16_16[1][0] / 65536.0;
                    double v0 = (double)tk3d_texture.image_snapshot.uv_q16_16[0][1] / 65536.0;
                    double v2 = (double)tk3d_texture.image_snapshot.uv_q16_16[2][1] / 65536.0;
                    double start = (double)TK3D_RUNTIME_TARGET_WIDTH / 8.0;
                    double span = (double)TK3D_RUNTIME_TARGET_WIDTH * 3.0 / 4.0;
                    double u = u0 + (u1 - u0) * ((double)x + 0.5 - start) / span;
                    double v = v0 + (v2 - v0) * ((double)y + 0.5 - start) / span;
                    uint32_t tx = u <= 0.0 ? 0U : u >= 1.0 ? width - 1U : (uint32_t)(u * width);
                    uint32_t ty = v <= 0.0 ? 0U : v >= 1.0 ? height - 1U : (uint32_t)(v * height);
                    target[y * TK3D_RUNTIME_TARGET_WIDTH + x] =
                        scenario == 927 ? texture[0] :
                        texture[ty * (tk3d_texture.layout.pitch / 4U) + tx];
                } else if (scenario == 901 || scenario == 903 || scenario == 904 || scenario == 907)
                    target[y * 512U + x] = texture[((x - 64U) / 24U) * 16U + (y - 64U) / 24U];
                else if (scenario == 902 || scenario == 906)
                    target[y * 512U + x] = texture[15U];
                else if (scenario == 905) {
                    double s = ((double)x - 63.5) / 384.0;
                    double t = ((double)y - 63.5) / 384.0;
                    double u = (12345.0 + 43656.0 * s - 22358.0 * t) / 65536.0;
                    double v = (-2739.0 + 93970.0 * s + 38560.0 * t) / 65536.0;
                    uint32_t tx = u <= 0.0 ? 0U : u >= 1.0 ? 15U : (uint32_t)(u * 16.0);
                    uint32_t ty = v <= 0.0 ? 0U : v >= 1.0 ? 15U : (uint32_t)(v * 16.0);
                    target[y * 512U + x] = texture[ty * 16U + tx];
                }
                else
                    target[y * 512U + x] = texture[((y - 64U) / 24U) * 16U + (x - 64U) / 24U];
            }
    if (scenario == 1 || scenario == 903)
        target[64U * 512U + 64U] ^= 1U;
    if (scenario == 904)
        capture[4] ^= 1U;
    if (scenario == 911 || scenario == 914 || scenario == 917 || scenario == 920)
        target[I915_GPU_TEXTURE_1024_TEST ?
               TK3D_RUNTIME_TARGET_WIDTH * TK3D_RUNTIME_TARGET_WIDTH - 1U :
               (TK3D_RUNTIME_TARGET_WIDTH / 8U) * TK3D_RUNTIME_TARGET_WIDTH +
               TK3D_RUNTIME_TARGET_WIDTH / 8U] ^= 0x01000000U;
    if (scenario == 912 || scenario == 915 || scenario == 918 || scenario == 921)
        capture[4] ^= 1U;
    completion[0] = 1U;
    completion[1] = 0U;
}
#ifndef COMPILE_I386
int main(int argc, char **argv) {
    int fd, result;
    uint32_t i;
    void *dma, *alias, *directory;
    struct i915_tkernel_3d_texture_input custom;
    static struct i915_tkernel_3d_texture_image_input image;
    struct i915_tkernel_3d_triangle_input input = {{
        {8U << 16, 8U << 16, 0U, 0U},
        {56U << 16, 8U << 16, 0U, 0U},
        {8U << 16, 56U << 16, 0U, 0U}
    }};
    assert(argc == 2);
    scenario = atoi(argv[1]);
    fd = memfd_create("texture-mock", 0);
    assert(fd >= 0 && ftruncate(fd, I915_GPU_ENGINE_ACRN_DMA_BYTES) == 0);
    dma = mmap((void *)0x40000000, I915_GPU_ENGINE_ACRN_DMA_BYTES, PROT_READ | PROT_WRITE,
        MAP_SHARED | MAP_FIXED_NOREPLACE, fd, 0);
    alias = mmap((void *)0x80000000, I915_GPU_ENGINE_ACRN_DMA_BYTES, PROT_READ | PROT_WRITE,
        MAP_SHARED | MAP_FIXED_NOREPLACE, fd, 0);
    assert(dma == (void *)0x40000000 && alias == (void *)0x80000000 && close(fd) == 0);
    directory = mmap((void *)0x30000000, 12288, PROT_READ | PROT_WRITE,
        MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
    assert(directory == (void *)0x30000000);
    memset(dma, 0xA5, I915_GPU_ENGINE_ACRN_DMA_BYTES);
    regs[0xC000 / 4] = 1;
    regs[0x209C / 4] = 0x200;
    regs[0x2234 / 4] = 1;
    assert(i915_tkernel_3d_execute_rcs_store_once() == I915_GPU_ENGINE_ERR_STATE);
    assert(submits == 0U && hdmi_starts == 0U);
#if I915_GPU_TEXTURE_MESH_TEST
#if I915_GPU_OBJ_MODEL_TEST
#if !I915_GPU_OBJ_MTL_COLOR_TEST && !I915_GPU_OBJ_UV_TEXTURE_TEST
    if (scenario >= 1065 && scenario <= 1067) {
        static struct cst_obj_model obj;
        static const unsigned char cube[] =
            "v -1 -1 -1\nv 1 -1 -1\nv 1 1 -1\nv -1 1 -1\n"
            "v -1 -1 1\nv 1 -1 1\nv 1 1 1\nv -1 1 1\n"
            "f 1 4 3 2\nf 5 6 7 8\nf 1 5 8 4\n"
            "f 2 3 7 6\nf 4 8 7 3\nf 1 2 6 5\n";
        static const unsigned char tower[] = OBJ_TOWER_SOURCE;
        static const unsigned char pointed[] = OBJ_POINTED_SOURCE;
        const unsigned char *data = scenario == 1065 ? cube :
            scenario == 1066 ? tower : pointed;
        uint32_t size = scenario == 1065 ? sizeof(cube) - 1U :
            scenario == 1066 ? sizeof(tower) - 1U : sizeof(pointed) - 1U;
        uint32_t expected = scenario == 1065 ? 36U : 42U;
        uint32_t line;
        assert(cst_obj_parse(data, size, &obj, &line) == 0 &&
            cst_obj_project(&obj) == 0 && obj.index_count == expected);
        memcpy(mock_obj_pose, obj.vertices, expected * sizeof(mock_obj_pose[0]));
        image.width = image.height = 2U;
        image.pixels[0] = 0xff59778eU; image.pixels[1] = 0xff7796aaU;
        image.pixels[2] = image.pixels[3] = 0xffadc3cfU;
        assert(i915_tkernel_3d_draw_texture_mesh_once(&image, obj.vertices,
            obj.index_count, obj.indices, obj.index_count) == 0);
        assert(submits == 20U && hdmi_starts == 1U && clear_presents == 1U &&
            hdmi_vblanks == 21U && captured_vertices == expected && !mismatches);
        return 0;
    }
#elif I915_GPU_OBJ_MTL_COLOR_TEST
    if (scenario == 1068) {
        static struct cst_obj_model obj;
        static const unsigned char mtl[] = "newmtl red\nKd 1 0 0\nnewmtl blue\nKd 0 0 1\n";
        static const unsigned char mesh[] = "mtllib etkernel-model.mtl\n"
            "v 0 0 0\nv 2 0 0\nv 2 2 0\nv 0 2 0\n"
            "usemtl red\nf 1 2 3\nusemtl blue\nf 1 3 4\n";
        uint32_t line, n;
        assert(cst_obj_mtl_parse(mtl, sizeof(mtl) - 1U, &obj, &line) == 0);
        assert(cst_obj_parse(mesh, sizeof(mesh) - 1U, &obj, &line) == 0 &&
            cst_obj_project(&obj) == 0 && obj.index_count == 6U);
        memcpy(mock_obj_pose, obj.vertices, 6U * sizeof(mock_obj_pose[0]));
        image.width = 64U; image.height = 1U;
        for (n = 0U; n < 64U; n++)
            image.pixels[n] = n < obj.material_count ? obj.materials[n].color : 0xff000000U;
        assert(i915_tkernel_3d_draw_texture_mesh_once(&image, obj.vertices,
            obj.index_count, obj.indices, obj.index_count) == 0);
        assert(submits == 20U && hdmi_starts == 1U && clear_presents == 1U &&
            hdmi_vblanks == 21U && captured_vertices == 6U && !mismatches);
        return 0;
    }
#elif I915_GPU_OBJ_MTL_ATLAS_TEST
    if (scenario == 1071 || scenario == 1072 || scenario == 1073) {
        static struct cst_obj_model obj;
        static const unsigned char flat_mesh[] = OBJ_ATLAS_SOURCE;
        static const unsigned char flat_mtl[] = OBJ_ATLAS_LIBRARY;
        static const unsigned char tower_mesh[] = OBJ_ATLAS_TOWER_SOURCE;
        static const unsigned char tower_mtl[] = OBJ_ATLAS_TOWER_LIBRARY;
        static const unsigned char roof_mesh[] = OBJ_ATLAS_ROOF_SOURCE;
        static const unsigned char roof_mtl[] = OBJ_ATLAS_ROOF_LIBRARY;
        const unsigned char *mesh = scenario == 1071 ? flat_mesh :
            scenario == 1072 ? tower_mesh : roof_mesh;
        const unsigned char *mtl = scenario == 1071 ? flat_mtl :
            scenario == 1072 ? tower_mtl : roof_mtl;
        uint32_t mesh_size = scenario == 1071 ? sizeof(flat_mesh) - 1U :
            scenario == 1072 ? sizeof(tower_mesh) - 1U : sizeof(roof_mesh) - 1U;
        uint32_t mtl_size = scenario == 1071 ? sizeof(flat_mtl) - 1U :
            scenario == 1072 ? sizeof(tower_mtl) - 1U : sizeof(roof_mtl) - 1U;
        uint32_t expected = scenario == 1071 ? 18U : 42U, line;
        assert(cst_obj_mtl_parse(mtl, mtl_size, &obj, &line) == 0);
        assert(cst_obj_parse(mesh, mesh_size, &obj, &line) == 0);
        assert(acrn_gpu_app_obj_build_atlas(&obj, &image) == 0);
        assert(cst_obj_project(&obj) == 0 && obj.index_count == expected &&
            obj.skipped_triangles == 0U);
        memcpy(mock_obj_pose, obj.vertices, expected * sizeof(mock_obj_pose[0]));
        assert(i915_tkernel_3d_draw_texture_mesh_once(&image, obj.vertices,
            obj.index_count, obj.indices, obj.index_count) == 0);
        assert(submits == 20U && hdmi_starts == 1U && clear_presents == 1U &&
            hdmi_vblanks == 21U && captured_vertices == expected && !mismatches);
        return 0;
    }
#elif I915_GPU_OBJ_UV_TEXTURE_TEST
    if (scenario == 1069 || scenario == 1070) {
        static struct cst_obj_model obj;
#if I915_GPU_OBJ_MTL_TEXTURE_TEST
        static const unsigned char mesh[] = OBJ_MTL_TEXTURE_SOURCE;
        static const unsigned char mtl[] = OBJ_MTL_TEXTURE_LIBRARY;
#else
        static const unsigned char mesh[] = OBJ_UV_SOURCE;
#endif
        static const uint32_t colors[] = { OBJ_UV_PIXELS };
        uint32_t line;
        assert(sizeof(colors) / sizeof(colors[0]) == 31U * 7U);
#if I915_GPU_OBJ_MTL_TEXTURE_TEST
        assert(scenario == 1070 &&
            cst_obj_mtl_parse(mtl, sizeof(mtl) - 1U, &obj, &line) == 0 &&
            obj.material_count == 2U);
#else
        assert(scenario == 1069);
#endif
        assert(cst_obj_parse(mesh, sizeof(mesh) - 1U, &obj, &line) == 0 &&
            cst_obj_project(&obj) == 0 && obj.index_count == 6U &&
            obj.skipped_triangles == 0U);
        memcpy(mock_obj_pose, obj.vertices, 6U * sizeof(mock_obj_pose[0]));
        image.width = 31U; image.height = 7U;
        memcpy(image.pixels, colors, sizeof(colors));
        assert(i915_tkernel_3d_draw_texture_mesh_once(&image, obj.vertices,
            obj.index_count, obj.indices, obj.index_count) == 0);
        assert(submits == 20U && hdmi_starts == 1U && clear_presents == 1U &&
            hdmi_vblanks == 21U && captured_vertices == 6U && !mismatches);
        return 0;
    }
#endif
#endif
#if I915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST
    if (scenario == 962 && !I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST) {
        acrn_gpu_app_texture_image.width = 64U;
        acrn_gpu_app_texture_image.height = 64U;
        for (i = 0U; i < 4096U; i++)
            acrn_gpu_app_texture_image.pixels[i] = 0xff000000U | i;
        acrn_gpu_app_texture_mesh_draw();
        assert(app_mesh_result == I915_TKERNEL_3D_ERR_MISMATCH &&
            submits == 1U && hdmi_starts == 0U);
        return 0;
    }
#if I915_GPU_TEXTURE_MESH_REPEAT_TEST
#if I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
    if (scenario >= 1050 && scenario <= 1054) {
        acrn_gpu_app_texture_image.width = 64U;
        acrn_gpu_app_texture_image.height = 64U;
        acrn_gpu_app_texture_mesh_draw();
        assert(app_mesh_result == I915_GPU_ENGINE_ERR_PARAM &&
            submits == 0U && hdmi_starts == 0U);
        return 0;
    }
    if (scenario == 1055 || scenario == 1056) {
        acrn_gpu_app_texture_image.width = 64U;
        acrn_gpu_app_texture_image.height = 64U;
        acrn_gpu_app_texture_mesh_draw();
        assert(app_mesh_result == I915_TKERNEL_3D_ERR_MISMATCH &&
            submits == (scenario == 1055 ? 2U : 7U) &&
            hdmi_starts == 1U && clear_presents == 0U);
        return 0;
    }
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
    if (scenario == 1057 || scenario == 1058) {
        acrn_gpu_app_texture_image.width = 64U;
        acrn_gpu_app_texture_image.height = 64U;
        acrn_gpu_app_texture_mesh_draw();
        assert(app_mesh_result == I915_GPU_ENGINE_ERR_OS &&
            submits == (scenario == 1057 ? 2U : 7U) &&
            hdmi_starts == 1U && clear_presents == 0U);
        return 0;
    }
#endif
#endif
    if (scenario == 965) {
        acrn_gpu_app_texture_image.width = 2U;
        acrn_gpu_app_texture_image.height = 2U;
        acrn_gpu_app_texture_mesh_draw();
        acrn_gpu_app_texture_image.width = 3U;
        acrn_gpu_app_texture_image.height = 1U;
        acrn_gpu_app_texture_mesh_draw();
        acrn_gpu_app_texture_image.width = 65U;
        acrn_gpu_app_texture_image.height = 2U;
        acrn_gpu_app_texture_mesh_draw();
        acrn_gpu_app_texture_image.width = 3U;
        acrn_gpu_app_texture_image.height = 65U;
        acrn_gpu_app_texture_mesh_draw();
        assert(fixture_errors == 4U && submits == 0U && hdmi_starts == 0U);
        return 0;
    }
    if (scenario == 964 || scenario == 967 || scenario == 968 ||
        scenario == 971 || scenario == 973 || scenario == 974 ||
        (scenario >= 976 && scenario <= 979) ||
        (scenario >= 984 && scenario <= 990) ||
        (scenario >= 1001 && scenario <= 1041) ||
        (scenario >= 1043 && scenario <= 1049)) {
        acrn_gpu_app_texture_image.width = 64U;
        acrn_gpu_app_texture_image.height = 64U;
        for (i = 0U; i < 4096U; i++)
            acrn_gpu_app_texture_image.pixels[i] = 0xff000000U | i;
        acrn_gpu_app_texture_mesh_draw();
        assert(app_mesh_result == I915_TKERNEL_3D_ERR_MISMATCH &&
            submits == 1U && hdmi_starts == 0U);
        return 0;
    }
    if ((scenario >= 980 && scenario <= 982)
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
        || scenario == 1059
#endif
        ) {
        acrn_gpu_app_texture_image.width = 64U;
        acrn_gpu_app_texture_image.height = 64U;
        for (i = 0U; i < 4096U; i++)
            acrn_gpu_app_texture_image.pixels[i] = 0xff000000U | i;
        acrn_gpu_app_texture_mesh_draw();
        assert(submits == 20U && hdmi_starts == 1U && clear_presents == 1U &&
            hdmi_vblanks == (scenario == 981 ? 20U : 21U) &&
            captured_vertices == (I915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST ? 9216U :
                I915_GPU_TEXTURE_MESH_LARGE_TEST &&
                I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST ? 12288U : 8178U) &&
            !mismatches);
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
        assert(smooth_holds == (scenario == 1059 ? 0U : 19U));
#endif
        assert(app_mesh_result == (scenario == 980 || scenario == 1059 ?
            0 : scenario == 981 ? -5 : -2));
        return 0;
    }
    if (scenario == 960 || scenario == 961 || scenario == 963) {
        assert(mock_scene_pixel(464U, 520U) == 0xff66452dU);
        assert(mock_scene_pixel(512U, 240U) == 0xff536f7eU);
        assert(mock_scene_pixel(624U, 240U) == 0xff80614bU);
        assert(mock_scene_pixel(320U, 480U) == 0xff375b72U);
        assert(mock_scene_pixel(304U, 448U) == 0xff294556U);
        assert(mock_scene_pixel(480U, 640U) == 0xff4b3426U);
        assert(mock_scene_pixel(532U, 696U) == 0xff536f7eU);
        assert(mock_scene_pixel(800U, 680U) == 0xff4b3426U);
        assert(mock_scene_pixel(824U, 480U) == 0xff375b72U);
        assert(mock_scene_pixel(720U, 300U) == 0xff294556U);
        assert(mock_scene_pixel(240U, 200U) == I915_TKERNEL_3D_TEST_BACKGROUND);
        acrn_gpu_app_texture_image.width = 64U;
        acrn_gpu_app_texture_image.height = 64U;
        for (i = 0U; i < 4096U; i++)
            acrn_gpu_app_texture_image.pixels[i] = 0xff000000U | i;
        acrn_gpu_app_texture_mesh_draw();
        assert(app_mesh_result == (scenario == 960 ? I915_GPU_ENGINE_ERR_OS :
            scenario == 963 ? I915_GPU_ENGINE_ERR_STATE : I915_GPU_ENGINE_ERR_MMIO) &&
            submits == (scenario == 960 ? 1027U : scenario == 963 ? 513U : 515U) &&
            hdmi_vblanks == (scenario == 960 ? 1027U : scenario == 963 ? 512U : 514U) &&
            clear_presents == 0U && !mismatches);
        if (scenario == 963)
            assert(texture_saved_diagnostic_fields == 31U);
        if (scenario == 960) {
            struct i915_gpu_draw_area area;
            uint32_t outside = display_pixels[16U * I915_GPU_WIDTH + 312U];
            i915_gpu_drv_get_draw_area(&area);
            tk3d_texture_draw_frame_number(display_pixels, &area, UINT32_MAX);
            mock_check_frame_text(UINT32_MAX);
            tk3d_texture_draw_frame_number(display_pixels, &area, 0U);
            mock_check_frame_text(0U);
            assert(display_pixels[16U * I915_GPU_WIDTH + 312U] == outside);
        }
        return 0;
    }
#endif
    if (scenario >= 950 && scenario <= 958) {
        acrn_gpu_app_texture_image.width = 64U;
        acrn_gpu_app_texture_image.height = 64U;
        for (i = 0U; i < 4096U; i++)
            acrn_gpu_app_texture_image.pixels[i] = 0xff000000U | i;
        acrn_gpu_app_texture_mesh_draw();
        if (scenario == 950)
            assert(app_mesh_result == 0 && submits == 8U && hdmi_starts == 1U &&
                hdmi_vblanks == 9U && clear_presents == 1U &&
                captured_vertices == 12U && !mismatches);
        else {
            assert(app_mesh_result != 0 && clear_presents == 0U);
            assert(submits == (scenario == 951 || scenario == 952 ? 2U :
                scenario == 954 ? 4U : scenario == 958 ? 7U : 3U));
            if (scenario == 952)
                assert(texture_saved_diagnostic_fields == 31U);
        }
        return 0;
    }
#endif
    if (scenario == 944) {
        struct i915_tkernel_3d_texture_mesh_vertex mesh[3] = {
            {61U << 16, 4U << 16, 16384U, 0, 0},
            {60U << 16, 4U << 16, 16384U, 0, 0},
            {60U << 16, 36U << 16, 16384U, 0, 0}
        };
        uint16_t indices[3] = {0, 1, 2};
        image.width = 2U; image.height = 1U;
        assert(i915_tkernel_3d_draw_texture_image_once(&image) == I915_GPU_ENGINE_ERR_STATE);
        assert(i915_tkernel_3d_draw_textured_triangle_once(NULL) == I915_GPU_ENGINE_ERR_STATE);
        assert(i915_tkernel_3d_draw_texture_mesh_once(&image, mesh, 3U, indices, 3U) ==
            I915_GPU_ENGINE_ERR_PARAM);
        assert(!submits && !writes && !hdmi_starts);
        return 0;
    }
    if (scenario >= 938 && scenario <= 946) {
        acrn_gpu_app_texture_image.width = 64U;
        acrn_gpu_app_texture_image.height = 64U;
        for (i = 0U; i < 4096U; i++)
            acrn_gpu_app_texture_image.pixels[i] = 0xff000000U | i;
        acrn_gpu_app_texture_mesh_draw();
        if (scenario == 938) {
            assert(app_mesh_result == 0 && submits == 2U && hdmi_starts == 1U &&
                hdmi_vblanks == 3U && clear_presents == 1U &&
                captured_vertices == 12U && !mismatches);
        } else {
            assert(app_mesh_result != 0 && clear_presents == 0U);
            assert(submits == (scenario == 939 || scenario == 946 ? 1U : 2U));
            assert(hdmi_starts == (scenario == 939 ? 0U : 1U));
        }
        return 0;
    }
#endif
    if (scenario == 966 || scenario == 969 || scenario == 970 ||
        scenario == 972 || scenario == 975 || scenario == 983 || scenario == 991 ||
        scenario == 1042 || scenario == 1050 ||
        (scenario >= 1060 && scenario <= 1064)) {
        static struct i915_tkernel_3d_texture_mesh_vertex
            mesh[I915_TKERNEL_3D_TEXTURE_MESH_MAX_VERTICES + 1U];
        static uint16_t indices[I915_TKERNEL_3D_TEXTURE_MESH_MAX_INDICES + 3U];
        uint32_t t, j, count = scenario >= 1060 ? 16371U :
            scenario == 966 ? 8178U : scenario == 1050 ? 7296U :
            scenario == 1042 ? 3648U :
            scenario == 991 ? 1824U :
            scenario == 969 ? 72U :
            scenario == 970 ? 114U : scenario == 972 ? 228U :
            scenario == 975 ? 456U : 912U;
        image.width = 2U; image.height = 1U;
        image.pixels[0] = 0xff124578U; image.pixels[1] = 0xffe6a31cU;
        for (t = 0U; t < count / 3U; t++) {
            uint32_t x = 16384U + (scenario >= 1060 ? 49152U * (t % 80U) :
                57344U * (t % 64U));
            uint32_t y = 16384U + (scenario >= 1060 ? 49152U * (t / 80U) :
                57344U * (t / 64U));
            for (j = 0U; j < 3U; j++) {
                uint32_t n = 3U * t + j;
                mesh[n].x_q16_16 = x + (j == 1U ? 32768U : 0U);
                mesh[n].y_q16_16 = y + (j == 2U ? 32768U : 0U);
                mesh[n].z_q16_16 = 16384U;
                indices[n] = (uint16_t)n;
            }
        }
        if (scenario == 966 || scenario >= 1060) {
            assert(i915_tkernel_3d_draw_texture_mesh_once(&image, mesh,
                I915_TKERNEL_3D_TEXTURE_MESH_MAX_VERTICES + 1U, indices, count) ==
                I915_GPU_ENGINE_ERR_PARAM);
            assert(i915_tkernel_3d_draw_texture_mesh_once(&image, mesh, count, indices,
                I915_TKERNEL_3D_TEXTURE_MESH_MAX_INDICES + 3U) ==
                I915_GPU_ENGINE_ERR_PARAM);
        }
        indices[count - 1U] = (uint16_t)count;
        assert(i915_tkernel_3d_draw_texture_mesh_once(&image, mesh, count, indices, count) ==
            I915_GPU_ENGINE_ERR_PARAM);
        assert(!submits && !writes && !hdmi_starts);
        indices[count - 1U] = (uint16_t)(count - 1U);
        result = i915_tkernel_3d_draw_texture_mesh_once(&image, mesh, count, indices, count);
        if (scenario >= 1061 && scenario <= 1064)
            assert(result == I915_TKERNEL_3D_ERR_MISMATCH &&
                submits == 1U && hdmi_starts == 0U);
        else
            assert(result == 0 && submits == 1U && hdmi_starts == 1U &&
                captured_vertices == count && !mismatches);
        return 0;
    }
    if (scenario == 936 || scenario == 937) {
        struct i915_tkernel_3d_texture_mesh_vertex mesh[3] = {
            {4U << 16, 4U << 16, 16384U, 65536, 0},
            {36U << 16, 4U << 16, 16384U, 65536, 0},
            {4U << 16, 36U << 16, 16384U, 65536, 0}
        };
        uint16_t indices[36];
        uint32_t count = scenario == 936 ? 3U : 36U;
        image.width = 2U; image.height = 1U;
        image.pixels[0] = 0xff124578U; image.pixels[1] = 0xffe6a31cU;
        for (i = 0U; i < count; i++) indices[i] = i % 3U;
        result = i915_tkernel_3d_draw_texture_mesh_once(&image, mesh, 3U, indices, count);
        assert(result == 0 && submits == 1U && hdmi_starts == 1U &&
            captured_vertices == count && !mismatches);
        return 0;
    }
    if (scenario == 934) {
        static uint32_t first_pixels[1024U * 1024U];
        static uint32_t first_depth[1024U * 1024U];
        uint32_t first_vertices[12U * 8U], x, y, changed = 0U;
        acrn_gpu_app_texture_image.width = 64U;
        acrn_gpu_app_texture_image.height = 64U;
        for (i = 0U; i < 4096U; i++)
            acrn_gpu_app_texture_image.pixels[i] = 0xff000000U | i;
        acrn_gpu_app_texture_mesh_draw();
        assert(app_mesh_result == 0 && submits == 1U && hdmi_starts == 1U &&
            clear_presents == 1U && captured_vertices == 12U && !mismatches);
        memcpy(first_pixels, tk3d_runtime_triangle_pixels, sizeof(first_pixels));
        memcpy(first_depth, tk3d_texture_depth_pixels, sizeof(first_depth));
        memcpy(first_vertices, tk3d_runtime_triangle_vertex_words, sizeof(first_vertices));
        assert(first_pixels[304U * 1024U + 320U] == 0xff66452dU);
        assert(first_pixels[448U * 1024U + 448U] == 0xff375b72U);
        assert(first_pixels[703U * 1024U + 703U] == 0xff375b72U);
        assert(first_pixels[303U * 1024U + 320U] == I915_TKERNEL_3D_TEST_BACKGROUND);
        assert(first_pixels[704U * 1024U + 703U] == I915_TKERNEL_3D_TEST_BACKGROUND);
        for (i = 0U; i < 8U; i++)
            tk3d_texture_mesh_vertices[i].x_q16_16 += 4U << 16;
        assert(tk3d_texture_mesh_prepare_snapshot(12U) == 0);
        for (i = 0U; i < 12U; i++) {
            const struct i915_tkernel_3d_texture_mesh_vertex *v =
                &tk3d_texture_mesh_vertices[tk3d_texture_mesh_indices[i]];
            assert(tk3d_runtime_triangle_vertex_words[8U * i] ==
                tk3d_runtime_fixed_float_bits((int32_t)v->x_q16_16 - 2097152, 21U));
            assert(memcmp(&tk3d_runtime_triangle_vertex_words[8U * i + 1U],
                &first_vertices[8U * i + 1U], 7U * sizeof(uint32_t)) == 0);
        }
        for (y = 0U; y < 1024U; y++)
            for (x = 0U; x < 1024U; x++) {
                uint32_t dst = y * 1024U + x;
                uint32_t expected = x >= 64U ? first_pixels[dst - 64U] :
                    I915_TKERNEL_3D_TEST_BACKGROUND;
                uint32_t expected_depth = x >= 64U ? first_depth[dst - 64U] : 65536U;
                assert(tk3d_runtime_triangle_pixels[dst] == expected);
                assert(tk3d_texture_depth_pixels[dst] == expected_depth);
                if (tk3d_runtime_triangle_pixels[dst] != first_pixels[dst]) changed++;
            }
        assert(changed > 0U && submits == 1U);
        tk3d_texture_mesh_vertices[0].x_q16_16 = 65U << 16;
        assert(tk3d_texture_mesh_prepare_snapshot(12U) == I915_GPU_ENGINE_ERR_PARAM);
        assert(submits == 1U);
        return 0;
    }
    if (scenario >= 930 && scenario <= 933) {
        struct i915_tkernel_3d_texture_mesh_vertex mesh[9] = {
            {4U << 16, 4U << 16, 16384U, 65536, 0},
            {36U << 16, 4U << 16, 16384U, 65536, 0},
            {4U << 16, 36U << 16, 16384U, 65536, 0},
            {4U << 16, 4U << 16, 49152U, 0, 0},
            {36U << 16, 4U << 16, 49152U, 0, 0},
            {4U << 16, 36U << 16, 49152U, 0, 0},
            {36U << 16, 4U << 16, 32768U, 0, 0},
            {60U << 16, 4U << 16, 32768U, 0, 0},
            {36U << 16, 28U << 16, 32768U, 0, 0}
        };
        uint16_t indices[9] = {0, 1, 2, 3, 4, 5, 6, 7, 8};
        image.width = 2U; image.height = 1U;
        image.pixels[0] = 0xff124578U; image.pixels[1] = 0xffe6a31cU;
        indices[8] = 9U;
        assert(i915_tkernel_3d_draw_texture_mesh_once(&image, mesh, 9U, indices, 9U) ==
            I915_GPU_ENGINE_ERR_PARAM);
        assert(submits == 0U);
        indices[8] = 8U;
        result = i915_tkernel_3d_draw_texture_mesh_once(&image, mesh, 9U, indices, 9U);
        assert(submits == 1U);
        if (scenario == 930)
            assert(result == 0 && hdmi_starts == 1U && clear_presents == 1U);
        else
            assert(result == I915_TKERNEL_3D_ERR_MISMATCH && hdmi_starts == 0U);
        assert(i915_tkernel_3d_draw_texture_mesh_once(&image, mesh, 9U, indices, 9U) ==
            I915_GPU_ENGINE_ERR_STATE);
        return 0;
    }
#endif
#if I915_GPU_DMA32_PROBE
    if (scenario == 922) {
        uint32_t other = I915_GPU_RCS_APERTURE_OFFSET == 0x02000000U ?
            0x04001000U : 0x02001000U;
        regs[(GPU_TEST_GGTT_PTE_OFFSET + other / 4096U * 8U) / 4U] = 1U;
#if I915_GPU_DMA32_OCCUPIED_TEST
        regs[(GPU_TEST_GGTT_PTE_OFFSET + I915_GPU_RCS_APERTURE_OFFSET / 4096U * 8U) / 4U] = 1U;
        regs[(GPU_TEST_GGTT_PTE_OFFSET + I915_GPU_RCS_APERTURE_OFFSET / 4096U * 8U + 4096U * 8U) / 4U] = 2U;
        regs[(GPU_TEST_GGTT_PTE_OFFSET + I915_GPU_RCS_APERTURE_OFFSET / 4096U * 8U + 8191U * 8U) / 4U] = 1U;
#endif
    }
    if (scenario >= 923 && scenario <= 925) {
        uint32_t page = scenario == 923 ? 0U : scenario == 924 ? 4096U : 8191U;
        uint32_t pte = (GPU_TEST_GGTT_PTE_OFFSET + I915_GPU_RCS_APERTURE_OFFSET / 4096U * 8U +
                        page * 8U) / 4U;
        regs[pte] = scenario == 924 ? 2U : 1U;
        acrn_gpu_texture_image_fixture(&image);
        assert(i915_tkernel_3d_draw_texture_image_once(&image) == I915_GPU_ENGINE_ERR_BUSY);
        assert(!writes && !submits && !hdmi_starts && !gpu_engine_ggtt_saved_valid);
        assert(dma32_profile_logs == 63U);
        assert(regs[pte] == (scenario == 924 ? 2U : 1U));
        return 0;
    }
#endif
    if (scenario == 4) {
        input.vertices[0].x_q16_16++;
        assert(i915_tkernel_3d_draw_rcs_triangle_once(&input) == I915_GPU_ENGINE_ERR_PARAM);
        assert(submits == 0U && hdmi_starts == 0U);
        input.vertices[0].x_q16_16--;
    }
    if ((scenario >= 908 && scenario <= 922) ||
        (I915_GPU_TEXTURE_1024_TEST && scenario == 926) ||
        (I915_GPU_TEXTURE_DEPTH_TEST && (scenario == 927 || scenario == 928))) {
        assert(i915_tkernel_3d_draw_texture_image_once(NULL) == I915_GPU_ENGINE_ERR_PARAM);
        assert(i915_tkernel_3d_draw_texture_image_once(
            (const struct i915_tkernel_3d_texture_image_input *)(uintptr_t)3U) ==
            I915_GPU_ENGINE_ERR_PARAM);
        assert(i915_tkernel_3d_draw_texture_image_once(&tk3d_texture.image_snapshot) ==
            I915_GPU_ENGINE_ERR_PARAM);
        acrn_gpu_texture_image_fixture(&image);
        image.width = 0U;
        assert(i915_tkernel_3d_draw_texture_image_once(&image) == I915_GPU_ENGINE_ERR_PARAM);
        image.width = 65U;
        assert(i915_tkernel_3d_draw_texture_image_once(&image) == I915_GPU_ENGINE_ERR_PARAM);
        image.width = 32U; image.height = 0U;
        assert(i915_tkernel_3d_draw_texture_image_once(&image) == I915_GPU_ENGINE_ERR_PARAM);
        image.height = 65U;
        assert(i915_tkernel_3d_draw_texture_image_once(&image) == I915_GPU_ENGINE_ERR_PARAM);
        assert(submits == 0U && hdmi_starts == 0U);
        image.width = scenario == 922 ? 64U :
            scenario == 909 || (scenario >= 913 && scenario <= 915) ? 17U :
            scenario == 910 ? 1U : scenario >= 916 && scenario <= 918 ? 13U :
            scenario >= 919 ? 31U : 32U;
        image.height = scenario == 922 ? 64U :
            scenario == 909 || (scenario >= 913 && scenario <= 915) ? 19U :
            scenario == 910 ? 1U : scenario >= 916 && scenario <= 918 ? 11U :
            scenario >= 919 ? 7U : 32U;
        for (i = 0U; i < image.width * image.height; i++) {
            uint32_t x = i % image.width, y = i / image.width;
            image.pixels[i] = image.width == 1U && image.height == 1U ? 0x5D30C0E0U :
                (((17U * x + 29U * y) & 255U) << 24) |
                ((x * 255U / (image.width > 1U ? image.width - 1U : 1U)) << 16) |
                ((y * 255U / (image.height > 1U ? image.height - 1U : 1U)) << 8) |
                ((x ^ y) * 255U / 31U);
        }
        if (I915_GPU_TEXTURE_DEPTH_TEST && scenario == 928) {
            for (i = 0U; i < image.width * image.height; i++)
                image.pixels[i] = 0xff123456U;
            assert(i915_tkernel_3d_draw_texture_image_once(&image) ==
                I915_GPU_ENGINE_ERR_PARAM);
            assert(!submits && !hdmi_starts);
            return 0;
        }
        caller_image = &image;
        result = i915_tkernel_3d_draw_texture_image_once(&image);
#if I915_GPU_DMA32_PROBE
        if (scenario == 922) {
            uint32_t other = I915_GPU_RCS_APERTURE_OFFSET == 0x02000000U ?
                0x04001000U : 0x02001000U;
            assert(regs[(GPU_TEST_GGTT_PTE_OFFSET + other / 4096U * 8U) / 4U] == 1U);
#if I915_GPU_DMA32_OCCUPIED_TEST
            assert(dma32_occupied_warnings == 1U);
            assert(gpu_engine_ggtt_saved.ptes[0] == 1U);
            assert(gpu_engine_ggtt_saved.ptes[4096] == 2U);
            assert(gpu_engine_ggtt_saved.ptes[8191] == 1U);
            assert(regs[(GPU_TEST_GGTT_PTE_OFFSET + I915_GPU_RCS_APERTURE_OFFSET / 4096U * 8U) / 4U] != 1U);
            assert(regs[(GPU_TEST_GGTT_PTE_OFFSET + I915_GPU_RCS_APERTURE_OFFSET / 4096U * 8U + 4096U * 8U) / 4U] == 0U);
            assert(regs[(GPU_TEST_GGTT_PTE_OFFSET + I915_GPU_RCS_APERTURE_OFFSET / 4096U * 8U + 8191U * 8U) / 4U] == 0U);
#endif
        }
#endif
        if (scenario == 909)
            assert(image.width == 1U && image.pixels[0] == 0xDEADBEEFU &&
                image.uv_q16_16[0][0] == 0);
        assert(i915_tkernel_3d_draw_texture_image_once(&image) == I915_GPU_ENGINE_ERR_STATE);
        assert(i915_tkernel_3d_draw_rcs_triangle_once(&input) == I915_GPU_ENGINE_ERR_STATE);
    } else if (scenario >= 901 && scenario <= 907) {
        static const int32_t values[] = {
            (-2147483647 - 1), -16777219, -16777217, -1, 0, 1,
            16777217, 16777219, 2147483647
        };
        assert(i915_tkernel_3d_draw_textured_triangle_once(NULL) == I915_GPU_ENGINE_ERR_PARAM);
        assert(i915_tkernel_3d_draw_textured_triangle_once(
            (const struct i915_tkernel_3d_texture_input *)(uintptr_t)3U) == I915_GPU_ENGINE_ERR_PARAM);
        assert(i915_tkernel_3d_draw_textured_triangle_once(
            &tk3d_texture.input_snapshot) == I915_GPU_ENGINE_ERR_PARAM);
        assert(submits == 0U);
        for (i = 0U; i < sizeof(values) / sizeof(values[0]); i++) {
            float expected = (float)values[i] / 65536.0f;
            uint32_t expected_bits, bits;
            int64_t quantized;
            memcpy(&expected_bits, &expected, sizeof(expected_bits));
            bits = tk3d_texture_uv_float_bits(values[i], &quantized);
            assert(bits == expected_bits);
            assert(quantized == (int64_t)((double)expected * 65536.0));
        }
        memset(&custom, 0, sizeof(custom));
        for (i = 0U; i < 256U; i++)
            custom.pixels[i] = ((i * 43U & 255U) << 24) |
                ((i * 19U & 255U) << 16) | ((i * 71U & 255U) << 8) |
                (i * 11U & 255U);
        if (scenario == 907) {
            acrn_gpu_texture_custom_fixture(&custom);
        } else if (scenario == 902 || scenario == 906) {
            if (scenario == 902)
                custom.pixels[15] = I915_TKERNEL_3D_TEST_BACKGROUND;
            for (i = 0U; i < 3U; i++) {
                custom.uv_q16_16[i][0] = scenario == 906 ? 2147483647 : 2 * 65536;
                custom.uv_q16_16[i][1] = scenario == 906 ? (-2147483647 - 1) : -65536;
            }
        } else if (scenario == 905) {
            custom.uv_q16_16[0][0] = 12345;
            custom.uv_q16_16[1][0] = 56001;
            custom.uv_q16_16[2][0] = -10013;
            custom.uv_q16_16[0][1] = -2739;
            custom.uv_q16_16[1][1] = 91231;
            custom.uv_q16_16[2][1] = 35821;
            caller_input = &custom;
        } else {
            custom.uv_q16_16[1][1] = 65536;
            custom.uv_q16_16[2][0] = 65536;
        }
        result = i915_tkernel_3d_draw_textured_triangle_once(&custom);
        if (scenario == 905)
            assert(custom.pixels[0] == 0xDEADBEEFU && custom.uv_q16_16[0][0] == 0);
        assert(i915_tkernel_3d_draw_textured_triangle_once(&custom) == I915_GPU_ENGINE_ERR_STATE);
        assert(i915_tkernel_3d_draw_rcs_triangle_once(&input) == I915_GPU_ENGINE_ERR_STATE);
    } else {
        result = i915_tkernel_3d_draw_rcs_triangle_once(&input);
    }
    assert(submits == (scenario == 3 ? 0U : 1U) && depth == 0U);
#if I915_GPU_DMA16_PROBE
    assert(observed_dma_pages == I915_GPU_DMA_PAGES);
#endif
    if (scenario == 0 || scenario == 4 || scenario == 901 || scenario == 902 ||
        scenario == 905 || scenario == 906 || scenario == 907 ||
        scenario == 908 || scenario == 909 || scenario == 910 || scenario == 913 ||
        scenario == 916 || scenario == 919 || scenario == 922) {
        assert(result == 0 && hdmi_starts == 1U && clear_presents == 1U);
    } else if (scenario == 1 || scenario == 2 || scenario == 903 || scenario == 904 ||
               scenario == 911 || scenario == 912 || scenario == 914 || scenario == 915 ||
               scenario == 917 || scenario == 918 || scenario == 920 || scenario == 921 ||
               (I915_GPU_TEXTURE_DEPTH_TEST && scenario == 927)) {
        assert(result == I915_TKERNEL_3D_ERR_MISMATCH && hdmi_starts == 0U);
    } else if (scenario == 3 || scenario == 926) {
        assert(result != 0 && hdmi_starts == 0U);
    } else if (scenario == 60) {
        assert(result != 0 && hdmi_starts == 1U && clear_presents == 1U);
    } else {
        assert(result != 0 && hdmi_starts == 1U && clear_presents == 0U);
    }
    return 0;
}
#endif
'''
        with tempfile.TemporaryDirectory(prefix="i915-texture-mock-") as temp:
            path = pathlib.Path(temp)
            (path / "tk").mkdir()
            (path / "basic.h").write_text("#define IMPORT extern\n")
            (path / "tk" / "typedef.h").write_text(
                "typedef int ER; typedef void *VP; typedef unsigned int UINT;\n")
            cfile, binary = path / "test.c", path / "test"
            uv_pixels = (ROOT / "texture-app-input.ppm").read_bytes().split(b"255\n", 1)[1]
            self.assertEqual(len(uv_pixels), 31 * 7 * 3)
            tile_pixels = (ROOT / "texture-atlas-tiles.ppm").read_bytes().split(b"255\n", 1)[1]
            self.assertEqual(len(tile_pixels), 4 * 4 * 3)
            roof_pixels = (ROOT / "texture-atlas-roof.ppm").read_bytes().split(b"255\n", 1)[1]
            self.assertEqual(len(roof_pixels), 4 * 4 * 3)
            atlas_loader = r'''
#if I915_GPU_OBJ_MTL_ATLAS_TEST
static int acrn_gpu_app_texture_image_load_ppm(
    struct i915_tkernel_3d_texture_image_input *image, const char *path) {
    static const uint32_t grid[] = { OBJ_UV_PIXELS };
    static const uint32_t tiles[] = { OBJ_ATLAS_PIXELS };
    static const uint32_t roof[] = { OBJ_ATLAS_ROOF_PIXELS };
    if (!strcmp(path, "/home/etkernel-texture-grid.ppm")) {
        image->width = 31U; image->height = 7U;
        memcpy(image->pixels, grid, sizeof(grid));
    } else if (!strcmp(path, "/home/etkernel-texture-tiles.ppm")) {
        image->width = image->height = 4U;
        memcpy(image->pixels, tiles, sizeof(tiles));
    } else {
        assert(!strcmp(path, "/home/etkernel-texture-roof.ppm"));
        image->width = image->height = 4U;
        memcpy(image->pixels, roof, sizeof(roof));
    }
    return 0;
}
''' + extract_function((ROOT / "acrn_device_test.c").read_text(),
                       "static int acrn_gpu_app_obj_build_atlas(") + "\n#endif\n"
            source = source.replace(
                "#if I915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST\n"
                "static void cst_putu64(uint64_t value)",
                atlas_loader + "#if I915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST\n"
                "static void cst_putu64(uint64_t value)", 1)
            cfile.write_text(source.replace(
                "OBJ_TOWER_SOURCE", json.dumps((ROOT / "obj-tower-example.obj").read_text())
            ).replace(
                "OBJ_POINTED_SOURCE",
                json.dumps((ROOT / "obj-tower-pointed-example.obj").read_text())
            ).replace(
                "OBJ_UV_SOURCE", json.dumps((ROOT / "obj-uv-example.obj").read_text())
            ).replace(
                "OBJ_MTL_TEXTURE_SOURCE",
                json.dumps((ROOT / "obj-mtl-texture-example.obj").read_text())
            ).replace(
                "OBJ_MTL_TEXTURE_LIBRARY",
                json.dumps((ROOT / "obj-mtl-texture-example.mtl").read_text())
            ).replace(
                "OBJ_ATLAS_SOURCE", json.dumps((ROOT / "obj-mtl-atlas-example.obj").read_text())
            ).replace(
                "OBJ_ATLAS_LIBRARY", json.dumps((ROOT / "obj-mtl-atlas-example.mtl").read_text())
            ).replace(
                "OBJ_ATLAS_TOWER_SOURCE", json.dumps((ROOT / "obj-mtl-atlas-tower.obj").read_text())
            ).replace(
                "OBJ_ATLAS_TOWER_LIBRARY", json.dumps((ROOT / "obj-mtl-atlas-tower.mtl").read_text())
            ).replace(
                "OBJ_ATLAS_ROOF_SOURCE", json.dumps((ROOT / "obj-mtl-atlas-roof.obj").read_text())
            ).replace(
                "OBJ_ATLAS_ROOF_LIBRARY", json.dumps((ROOT / "obj-mtl-atlas-roof.mtl").read_text())
            ).replace(
                "OBJ_ATLAS_ROOF_PIXELS", ", ".join(
                    f"0xff{roof_pixels[i]:02x}{roof_pixels[i+1]:02x}{roof_pixels[i+2]:02x}U"
                    for i in range(0, len(roof_pixels), 3))
            ).replace(
                "OBJ_ATLAS_PIXELS", ", ".join(
                    f"0xff{tile_pixels[i]:02x}{tile_pixels[i+1]:02x}{tile_pixels[i+2]:02x}U"
                    for i in range(0, len(tile_pixels), 3))
            ).replace(
                "OBJ_UV_PIXELS", ", ".join(
                    f"0xff{uv_pixels[i]:02x}{uv_pixels[i+1]:02x}{uv_pixels[i+2]:02x}U"
                    for i in range(0, len(uv_pixels), 3))))
            for mode in range(2, 9):
                defines = [f"-DGPU_TEST_3D_RCS_TRIANGLE_COLOR={mode}"]
                if mode == 8:
                    defines.append("-DGPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1")
                subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                                *defines, "-ffunction-sections", "-fdata-sections",
                                "-I", str(ROOT), "-I", str(path), str(cfile),
                                "-Wl,--gc-sections", "-o", str(binary)], check=True)
                scenarios = ("0", "1", "2", "3", "4", "901", "902", "903", "904",
                             "905", "906", "59", "60")
                if mode == 3:
                    scenarios += ("907",)
                if mode == 4:
                    scenarios += ("908", "909", "910", "911", "912")
                if mode == 5:
                    scenarios += ("913", "914", "915")
                if mode == 6:
                    scenarios += ("916", "917", "918")
                if mode == 7:
                    scenarios += ("910",)
                if mode == 8:
                    scenarios += ("919", "920", "921", "922")
                for scenario in scenarios:
                    subprocess.run([str(binary), scenario], check=True, timeout=30)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            "-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
                            "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=8",
                            "-DGPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1",
                            "-ffunction-sections", "-fdata-sections", "-I", str(ROOT),
                            "-I", str(path), str(cfile), "-Wl,--gc-sections",
                            "-o", str(binary)], check=True)
            for scenario in ("919", "920", "921", "922"):
                with self.subTest(dma16_scenario=scenario):
                    subprocess.run([str(binary), scenario], check=True, timeout=30)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            "-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
                            "-DI915_GPU_TEXTURE_UPPER_PROBE=1",
                            "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=8",
                            "-DGPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1",
                            "-ffunction-sections", "-fdata-sections", "-I", str(ROOT),
                            "-I", str(path), str(cfile), "-Wl,--gc-sections",
                            "-o", str(binary)], check=True)
            for scenario in ("919", "920", "921", "922"):
                with self.subTest(upper_texture_scenario=scenario):
                    subprocess.run([str(binary), scenario], check=True, timeout=30)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            "-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
                            "-DI915_GPU_TEXTURE_UPPER_PROBE=1", "-DI915_GPU_DMA32_PROBE=1",
                            "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=8",
                            "-DGPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1",
                            "-ffunction-sections", "-fdata-sections", "-I", str(ROOT),
                            "-I", str(path), str(cfile), "-Wl,--gc-sections",
                            "-o", str(binary)], check=True)
            for scenario in ("919", "920", "921", "922", "923", "924", "925"):
                with self.subTest(dma32_scenario=scenario):
                    subprocess.run([str(binary), scenario], check=True, timeout=30)
            for occupied_test in (1, 2):
                subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                                "-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
                                "-DI915_GPU_TEXTURE_UPPER_PROBE=1", "-DI915_GPU_DMA32_PROBE=1",
                                f"-DI915_GPU_DMA32_OCCUPIED_TEST={occupied_test}",
                                "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=8",
                                "-DGPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1",
                                "-ffunction-sections", "-fdata-sections", "-I", str(ROOT),
                                "-I", str(path), str(cfile), "-Wl,--gc-sections",
                                "-o", str(binary)], check=True)
                with self.subTest(occupied_test=occupied_test):
                    subprocess.run([str(binary), "922"], check=True, timeout=30)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            "-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
                            "-DI915_GPU_TEXTURE_UPPER_PROBE=1", "-DI915_GPU_DMA32_PROBE=1",
                            "-DI915_GPU_DMA32_OCCUPIED_TEST=1", "-DI915_GPU_WIDE_PPGTT_TEST=1",
                            "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=8",
                            "-DGPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1",
                            "-ffunction-sections", "-fdata-sections", "-I", str(ROOT),
                            "-I", str(path), str(cfile), "-Wl,--gc-sections",
                            "-o", str(binary)], check=True)
            subprocess.run([str(binary), "922"], check=True, timeout=30)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            "-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
                            "-DI915_GPU_TEXTURE_UPPER_PROBE=1", "-DI915_GPU_DMA32_PROBE=1",
                            "-DI915_GPU_DMA32_OCCUPIED_TEST=1", "-DI915_GPU_WIDE_PPGTT_TEST=1",
                            "-DI915_GPU_TEXTURE_1024_TEST=1",
                            "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=8",
                            "-DGPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1",
                            "-ffunction-sections", "-fdata-sections", "-I", str(ROOT),
                            "-I", str(path), str(cfile), "-Wl,--gc-sections",
                            "-o", str(binary)], check=True)
            for scenario in ("922", "920", "921", "926"):
                with self.subTest(texture_1024_scenario=scenario):
                    subprocess.run([str(binary), scenario], check=True, timeout=60)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Werror",
                            "-m32", "-ffreestanding", "-Wframe-larger-than=1024",
                            "-DCOMPILE_I386", "-DI915_GPU_1060_WINDOW=1",
                            "-DI915_GPU_DMA16_PROBE=1", "-DI915_GPU_TEXTURE_UPPER_PROBE=1",
                            "-DI915_GPU_DMA32_PROBE=1", "-DI915_GPU_DMA32_OCCUPIED_TEST=1",
                            "-DI915_GPU_WIDE_PPGTT_TEST=1", "-DI915_GPU_TEXTURE_1024_TEST=1",
                            "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=8",
                            "-DGPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1",
                            "-I", str(ROOT), "-I", str(path), "-c", str(cfile),
                            "-o", str(path / "test.o")], check=True)
            depth_options = ["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
                             "-DI915_GPU_TEXTURE_UPPER_PROBE=1", "-DI915_GPU_DMA32_PROBE=1",
                             "-DI915_GPU_DMA32_OCCUPIED_TEST=1",
                             "-DI915_GPU_WIDE_PPGTT_TEST=1", "-DI915_GPU_TEXTURE_1024_TEST=1",
                             "-DI915_GPU_TEXTURE_DEPTH_TEST=1",
                             "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=8",
                             "-DGPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1"]
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            *depth_options, "-ffunction-sections", "-fdata-sections",
                            "-I", str(ROOT), "-I", str(path), str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in ("922", "921", "927", "928"):
                with self.subTest(texture_depth_scenario=scenario):
                    subprocess.run([str(binary), scenario], check=True, timeout=90)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Werror",
                            "-m32", "-ffreestanding", "-Wframe-larger-than=1024",
                            "-DCOMPILE_I386", *depth_options,
                            "-I", str(ROOT), "-I", str(path), "-c", str(cfile),
                            "-o", str(path / "test.o")], check=True)
            mesh_options = depth_options + ["-DI915_GPU_TEXTURE_MESH_TEST=1"]
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            *mesh_options, "-ffunction-sections", "-fdata-sections",
                            "-I", str(ROOT), "-I", str(path), str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            subprocess.run([str(binary), "922"], check=True, timeout=90)
            for scenario in ("930", "931", "932", "933", "934", "936", "937", "966", "969", "970", "972", "975", "983", "991", "1042", "1050"):
                with self.subTest(texture_mesh_scenario=scenario):
                    subprocess.run([str(binary), scenario], check=True, timeout=90)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Werror",
                            "-m32", "-ffreestanding", "-Wframe-larger-than=1024",
                            "-DCOMPILE_I386", *mesh_options,
                            "-I", str(ROOT), "-I", str(path), "-c", str(cfile),
                            "-o", str(path / "test.o")], check=True)
            two_frame_options = mesh_options + ["-DI915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST=1"]
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            *two_frame_options, "-ffunction-sections", "-fdata-sections",
                            "-I", str(ROOT), "-I", str(path), str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in ("938", "939", "940", "941", "942", "943", "944", "945", "946", "962"):
                with self.subTest(two_frame_scenario=scenario):
                    subprocess.run([str(binary), scenario], check=True, timeout=90)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Werror",
                            "-m32", "-ffreestanding", "-Wframe-larger-than=1024",
                            "-DCOMPILE_I386", *two_frame_options,
                            "-I", str(ROOT), "-I", str(path), "-c", str(cfile),
                            "-o", str(path / "test.o")], check=True)
            repeat_options = two_frame_options + ["-DI915_GPU_TEXTURE_MESH_REPEAT_TEST=1"]
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            *repeat_options, "-ffunction-sections", "-fdata-sections",
                            "-I", str(ROOT), "-I", str(path), str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for case in range(950, 959):
                subprocess.run([str(binary), str(case)], check=True, timeout=90)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Werror",
                            "-m32", "-ffreestanding", "-Wframe-larger-than=1024",
                            "-DCOMPILE_I386", *repeat_options,
                            "-I", str(ROOT), "-I", str(path), "-c", str(cfile),
                            "-o", str(path / "test.o")], check=True)
            continuous_options = repeat_options + ["-DI915_GPU_TEXTURE_MESH_CONTINUOUS_TEST=1"]
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            *continuous_options, "-ffunction-sections", "-fdata-sections",
                            "-I", str(ROOT), "-I", str(path), str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for case in (951, 952, 953, 954, 955, 956, 957, 958, 960, 961, 963, 964, 965, 967, 968, 971, 973, 974, 976, 977, 978, 979, 984, 985, 986, 987, 988, 989, 990, *range(1001, 1042), *range(1043, 1050)):
                subprocess.run([str(binary), str(case)], check=True, timeout=600)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Werror",
                            "-m32", "-ffreestanding", "-Wframe-larger-than=1024",
                            "-DCOMPILE_I386", *continuous_options,
                            "-I", str(ROOT), "-I", str(path), "-c", str(cfile),
                            "-o", str(path / "test.o")], check=True)
            bounded_options = continuous_options + ["-DI915_GPU_TEXTURE_MESH_FRAME_LIMIT=20"]
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            *bounded_options, "-ffunction-sections", "-fdata-sections",
                            "-I", str(ROOT), "-I", str(path), str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for case in (980, 981, 982):
                subprocess.run([str(binary), str(case)], check=True, timeout=90)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Werror",
                            "-m32", "-ffreestanding", "-Wframe-larger-than=1024",
                            "-DCOMPILE_I386", *bounded_options,
                            "-I", str(ROOT), "-I", str(path), "-c", str(cfile),
                            "-o", str(path / "test.o")], check=True)
            perspective_options = bounded_options + [
                "-DI915_GPU_TEXTURE_MESH_INTERPOLATED_DEPTH_TEST=1",
                "-DI915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST=1"]
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            *perspective_options, "-ffunction-sections", "-fdata-sections",
                            "-I", str(ROOT), "-I", str(path), str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for case in (980, 964, 967, 968):
                subprocess.run([str(binary), str(case)], check=True, timeout=90)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Werror",
                            "-m32", "-ffreestanding", "-Wframe-larger-than=1024",
                            "-DCOMPILE_I386", *perspective_options,
                            "-I", str(ROOT), "-I", str(path), "-c", str(cfile),
                            "-o", str(path / "test.o")], check=True)
            pose_options = perspective_options + ["-DI915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST=1"]
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            *pose_options, "-ffunction-sections", "-fdata-sections",
                            "-I", str(ROOT), "-I", str(path), str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for case in (980, 964, 967, 968, *range(1050, 1057)):
                subprocess.run([str(binary), str(case)], check=True, timeout=90)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Werror",
                            "-m32", "-ffreestanding", "-Wframe-larger-than=1024",
                            "-DCOMPILE_I386", *pose_options,
                            "-I", str(ROOT), "-I", str(path), "-c", str(cfile),
                            "-o", str(path / "test.o")], check=True)
            smooth_options = pose_options + ["-DI915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST=1"]
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            *smooth_options, "-ffunction-sections", "-fdata-sections",
                            "-I", str(ROOT), "-I", str(path), str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for case in (980, 964, 967, 968, *range(1050, 1060)):
                subprocess.run([str(binary), str(case)], check=True, timeout=90)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Werror",
                            "-m32", "-ffreestanding", "-Wframe-larger-than=1024",
                            "-DCOMPILE_I386", *smooth_options,
                            "-I", str(ROOT), "-I", str(path), "-c", str(cfile),
                            "-o", str(path / "test.o")], check=True)
            detail_options = smooth_options + ["-DI915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST=1"]
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            *detail_options, "-ffunction-sections", "-fdata-sections",
                            "-I", str(ROOT), "-I", str(path), str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for case in (980, 964, 967, 968, *range(1050, 1060)):
                subprocess.run([str(binary), str(case)], check=True, timeout=90)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Werror",
                            "-m32", "-ffreestanding", "-Wframe-larger-than=1024",
                            "-DCOMPILE_I386", *detail_options,
                            "-I", str(ROOT), "-I", str(path), "-c", str(cfile),
                            "-o", str(path / "test.o")], check=True)
            large_options = detail_options + ["-DI915_GPU_TEXTURE_MESH_LARGE_TEST=1"]
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            *large_options, "-ffunction-sections", "-fdata-sections",
                            "-I", str(ROOT), "-I", str(path), str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for case in (980, 1050, 1053, 1054, 1055, 1056, 1057, 1058, 1059):
                subprocess.run([str(binary), str(case)], check=True, timeout=180)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Werror",
                            "-m32", "-ffreestanding", "-Wframe-larger-than=1024",
                            "-DCOMPILE_I386", *large_options,
                            "-I", str(ROOT), "-I", str(path), "-c", str(cfile),
                            "-o", str(path / "test.o")], check=True)
            feature_options = large_options + ["-DI915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST=1"]
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            *feature_options, "-ffunction-sections", "-fdata-sections",
                            "-I", str(ROOT), "-I", str(path), str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for case in (980, 1050, 1053, 1054, 1055, 1056, 1057, 1058, 1059):
                subprocess.run([str(binary), str(case)], check=True, timeout=180)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Werror",
                            "-m32", "-ffreestanding", "-Wframe-larger-than=1024",
                            "-DCOMPILE_I386", *feature_options,
                            "-I", str(ROOT), "-I", str(path), "-c", str(cfile),
                            "-o", str(path / "test.o")], check=True)
            obj_options = large_options + ["-DI915_GPU_OBJ_MODEL_TEST=1"]
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            *obj_options, "-ffunction-sections", "-fdata-sections",
                            "-I", str(ROOT), "-I", str(path), str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            subprocess.run([str(binary), "1065"], check=True, timeout=180)
            subprocess.run([str(binary), "1066"], check=True, timeout=180)
            subprocess.run([str(binary), "1067"], check=True, timeout=180)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Werror",
                            "-m32", "-ffreestanding", "-Wframe-larger-than=1024",
                            "-DCOMPILE_I386", *obj_options,
                            "-I", str(ROOT), "-I", str(path), "-c", str(cfile),
                            "-o", str(path / "test.o")], check=True)
            mtl_options = obj_options + ["-DI915_GPU_OBJ_MTL_COLOR_TEST=1"]
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            *mtl_options, "-ffunction-sections", "-fdata-sections",
                            "-I", str(ROOT), "-I", str(path), str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            subprocess.run([str(binary), "1068"], check=True, timeout=180)
            uv_options = obj_options + ["-DI915_GPU_OBJ_UV_TEXTURE_TEST=1",
                                        "-DI915_GPU_OBJ_VIEW=3"]
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            *uv_options, "-ffunction-sections", "-fdata-sections",
                            "-I", str(ROOT), "-I", str(path), str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            subprocess.run([str(binary), "1069"], check=True, timeout=180)
            mapped_options = uv_options + ["-DI915_GPU_OBJ_MTL_TEXTURE_TEST=1"]
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            *mapped_options, "-ffunction-sections", "-fdata-sections",
                            "-I", str(ROOT), "-I", str(path), str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            subprocess.run([str(binary), "1070"], check=True, timeout=180)
            atlas_options = uv_options + ["-DI915_GPU_OBJ_MTL_ATLAS_TEST=1"]
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            *atlas_options, "-ffunction-sections", "-fdata-sections",
                            "-I", str(ROOT), "-I", str(path), str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            subprocess.run([str(binary), "1071"], check=True, timeout=180)
            subprocess.run([str(binary), "1072"], check=True, timeout=180)
            subprocess.run([str(binary), "1073"], check=True, timeout=180)
            max_options = mesh_options + ["-DI915_GPU_TEXTURE_MESH_LARGE_TEST=1"]
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            *max_options, "-ffunction-sections", "-fdata-sections",
                            "-I", str(ROOT), "-I", str(path), str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for case in (1060, 1061, 1062, 1063, 1064):
                subprocess.run([str(binary), str(case)], check=True, timeout=180)

    def test_texture_continuous_token_wrap(self):
        source = ("#include <assert.h>\n#include <stdint.h>\n" +
                  extract_function((ROOT / "i915_tkernel_3d_lib.c").read_text(),
                                   "static uint32_t tk3d_texture_next_token(") +
                  "\nint main(void) {"
                  "assert(tk3d_texture_next_token(2U) == 3U);"
                  "assert(tk3d_texture_next_token(UINT32_MAX - 1U) == UINT32_MAX);"
                  "assert(tk3d_texture_next_token(UINT32_MAX) == 1U);"
                  "return 0;}\n")
        with tempfile.TemporaryDirectory(prefix="i915-texture-token-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                            str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_texture_image_fixture_margin(self):
        denominator = 768 * 65536
        closest = denominator
        below = [0, 0]
        above = [0, 0]
        texels = set()
        alphas = set()
        covered = 0
        for y in range(64, 448):
            for x in range(64, 511 - y):
                uv = [-16384 * 768 + 98304 * (2 * (x - 64) + 1),
                      -16384 * 768 + 98304 * (2 * (y - 64) + 1)]
                sample = []
                for axis, value in enumerate(uv):
                    below[axis] += value < 0
                    above[axis] += value > denominator
                    if 0 < value < denominator:
                        remainder = (value * 32) % denominator
                        closest = min(closest, remainder, denominator - remainder)
                    sample.append(max(0, min(31, value * 32 // denominator)))
                texels.add(tuple(sample))
                alphas.add((17 * sample[0] + 29 * sample[1]) & 255)
                covered += 1
        self.assertEqual(covered, 73536)
        self.assertEqual(below, [22496, 22496])
        self.assertEqual(above, [2016, 2016])
        self.assertEqual(closest * 16, denominator)
        self.assertEqual(len(texels), 528)
        self.assertEqual((min(alphas), max(alphas), len(alphas)), (0, 255, 253))

    def test_texture_1024_fixture_margin(self):
        denominator = 1536 * 65536
        distances = []
        for coordinate in range(128, 896):
            value = -16384 * 1536 + 98304 * (2 * (coordinate - 128) + 1)
            if 0 < value < denominator:
                remainder = value * 64 % denominator
                distances.append(min(remainder, denominator - remainder))
        self.assertTrue(distances)
        self.assertEqual(min(distances) * 16, denominator)

    def test_texture_rectangle_fixture_margin(self):
        denominator = 768 * 65536
        low = [-17408, -13312]
        high = [96256, 97280]
        size = [17, 19]
        closest = [denominator, denominator]
        below = [0, 0]
        above = [0, 0]
        texels = set()
        alphas = set()
        covered = 0
        for y in range(64, 448):
            for x in range(64, 511 - y):
                position = [x, y]
                coordinate = []
                for axis in range(2):
                    value = low[axis] * 768 + (high[axis] - low[axis]) * (
                        2 * (position[axis] - 64) + 1)
                    below[axis] += value < 0
                    above[axis] += value > denominator
                    if 0 < value < denominator:
                        remainder = value * size[axis] % denominator
                        closest[axis] = min(
                            closest[axis], remainder, denominator - remainder)
                        coordinate.append(value * size[axis] // denominator)
                    else:
                        coordinate.append(0 if value <= 0 else size[axis] - 1)
                texels.add(tuple(coordinate))
                alphas.add((17 * coordinate[0] + 29 * coordinate[1]) & 255)
                covered += 1
        self.assertEqual(covered, 73536)
        self.assertEqual(below, [20886, 16583])
        self.assertEqual(above, [5356, 5995])
        self.assertEqual(closest[0] * 16384, denominator * 387)
        self.assertEqual(closest[1] * 4096, denominator * 95)
        self.assertEqual(len(texels), 242)
        self.assertEqual((min(alphas), max(alphas), len(alphas)), (0, 255, 161))

    def test_texture_rectangle13x11_fixture_margin(self):
        denominator = 768 * 65536
        low = [-17408, -13312]
        high = [96256, 97280]
        size = [13, 11]
        closest = [denominator, denominator]
        below = [0, 0]
        above = [0, 0]
        texels = set()
        alphas = set()
        covered = 0
        for y in range(64, 448):
            for x in range(64, 511 - y):
                position = [x, y]
                coordinate = []
                for axis in range(2):
                    value = low[axis] * 768 + (high[axis] - low[axis]) * (
                        2 * (position[axis] - 64) + 1)
                    below[axis] += value < 0
                    above[axis] += value > denominator
                    if 0 < value < denominator:
                        remainder = value * size[axis] % denominator
                        closest[axis] = min(
                            closest[axis], remainder, denominator - remainder)
                        coordinate.append(value * size[axis] // denominator)
                    else:
                        coordinate.append(0 if value <= 0 else size[axis] - 1)
                texels.add(tuple(coordinate))
                alphas.add((17 * coordinate[0] + 29 * coordinate[1]) & 255)
                covered += 1
        self.assertEqual(covered, 73536)
        self.assertEqual(below, [20886, 16583])
        self.assertEqual(above, [5356, 5995])
        self.assertEqual(closest, [930816, 233472])
        self.assertEqual(len(texels), 111)
        self.assertEqual((min(alphas), max(alphas), len(alphas)), (0, 254, 106))

    def test_texture_rectangle31x7_fixture_margin(self):
        denominator = 768 * 65536
        low = [-16384, -16384]
        high = [81920, 81920]
        size = [31, 7]
        closest = [denominator, denominator]
        below = [0, 0]
        above = [0, 0]
        texels = set()
        alphas = set()
        covered = 0
        for y in range(64, 448):
            for x in range(64, 511 - y):
                position = [x, y]
                coordinate = []
                for axis in range(2):
                    value = low[axis] * 768 + (high[axis] - low[axis]) * (
                        2 * (position[axis] - 64) + 1)
                    below[axis] += value < 0
                    above[axis] += value > denominator
                    if 0 < value < denominator:
                        remainder = value * size[axis] % denominator
                        closest[axis] = min(
                            closest[axis], remainder, denominator - remainder)
                        coordinate.append(value * size[axis] // denominator)
                    else:
                        coordinate.append(0 if value <= 0 else size[axis] - 1)
                texels.add(tuple(coordinate))
                alphas.add((17 * coordinate[0] + 29 * coordinate[1]) & 255)
                covered += 1
        self.assertEqual(covered, 73536)
        self.assertEqual(below, [22496, 22496])
        self.assertEqual(above, [2016, 2016])
        self.assertEqual(closest, [98304, 98304])
        self.assertEqual(len(texels), 126)
        self.assertEqual((min(alphas), max(alphas), len(alphas)), (0, 255, 126))

    def test_texture_selector_conflicts(self):
        config = ROOT / "i915_tkernel_3d_config.h"
        for mode in range(2, 9):
            base = ["cc", "-E", "-x", "c", "-include", str(config),
                    f"-DGPU_TEST_3D_RCS_TRIANGLE_COLOR={mode}"]
            subprocess.run(base + ["-"], input="", text=True, check=True,
                           stdout=subprocess.DEVNULL)
            for setting in ("GPU_TEST_3D_RCS_PRESENT=0",
                            "GPU_TEST_3D_DMA_PFE_OBSERVE=0",
                            "GPU_TEST_3D_DMA_CPU_PAGE_OBSERVE=0",
                            "GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE=3",
                            "GPU_TEST_3D_RCS_CAMERA_STREAM_API=1",
                            "GPU_TEST_3D_CONTEXT_TEST=1",
                            "GPU_TEST_CUBE_ENTRY=1",
                            "GPU_TEST_3D_RCS_CUBE=1",
                            "GPU_TEST_3D_RCS_TRIANGLE_MSAA2=1",
                            "GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_PAIR=1",
                            "GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH=1",
                            "GPU_TEST_3D_RCS_RUNTIME_MESH=1"):
                result = subprocess.run(base + ["-D" + setting, "-"], input="",
                                        text=True, capture_output=True)
                self.assertNotEqual(result.returncode, 0, (mode, setting))
                self.assertIn("error:", result.stderr, (mode, setting))
        app_input = ["cc", "-E", "-x", "c", "-include", str(config),
                     "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=8",
                     "-DGPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1", "-"]
        subprocess.run(app_input, input="", text=True, check=True,
                       stdout=subprocess.DEVNULL)
        invalid_app_input = subprocess.run(
            app_input[:-1] + ["-DGPU_TEST_3D_RCS_TEXTURE_APP_INPUT=2", "-"],
            input="", text=True, capture_output=True)
        self.assertNotEqual(invalid_app_input.returncode, 0)
        self.assertIn("must be 0 or 1", invalid_app_input.stderr)
        for mode in range(2, 8):
            result = subprocess.run(
                ["cc", "-E", "-x", "c", "-include", str(config),
                 f"-DGPU_TEST_3D_RCS_TRIANGLE_COLOR={mode}",
                 "-DGPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1", "-"],
                input="", text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0, mode)
            self.assertIn("application texture input requires", result.stderr)
        mesh = ["cc", "-E", "-x", "c", "-include", str(config),
                "-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
                "-DI915_GPU_TEXTURE_UPPER_PROBE=1", "-DI915_GPU_DMA32_PROBE=1",
                "-DI915_GPU_WIDE_PPGTT_TEST=1", "-DI915_GPU_TEXTURE_1024_TEST=1",
                "-DI915_GPU_TEXTURE_DEPTH_TEST=1", "-DI915_GPU_TEXTURE_MESH_TEST=1",
                "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=8"]
        missing_input = subprocess.run(mesh + ["-"], input="", text=True, capture_output=True)
        self.assertNotEqual(missing_input.returncode, 0)
        self.assertIn("texture mesh test requires application texture input", missing_input.stderr)
        subprocess.run(mesh + ["-DGPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1", "-"],
                       input="", text=True, check=True, stdout=subprocess.DEVNULL)
        repeat_base = mesh + ["-DGPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1"]
        missing_two_frames = subprocess.run(
            repeat_base + ["-DI915_GPU_TEXTURE_MESH_REPEAT_TEST=1", "-"],
            input="", text=True, capture_output=True)
        self.assertNotEqual(missing_two_frames.returncode, 0)
        self.assertIn("repeat test requires the two-frame test", missing_two_frames.stderr)
        invalid_repeat = subprocess.run(
            repeat_base + ["-DI915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST=1",
                           "-DI915_GPU_TEXTURE_MESH_REPEAT_TEST=2", "-"],
            input="", text=True, capture_output=True)
        self.assertNotEqual(invalid_repeat.returncode, 0)
        self.assertIn("repeat test must be 0 or 1", invalid_repeat.stderr)
        subprocess.run(repeat_base + ["-DI915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST=1",
                                      "-DI915_GPU_TEXTURE_MESH_REPEAT_TEST=1", "-"],
                       input="", text=True, check=True, stdout=subprocess.DEVNULL)
        missing_repeat = subprocess.run(
            repeat_base + ["-DI915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST=1",
                           "-DI915_GPU_TEXTURE_MESH_CONTINUOUS_TEST=1", "-"],
            input="", text=True, capture_output=True)
        self.assertNotEqual(missing_repeat.returncode, 0)
        self.assertIn("continuous test requires the repeat test", missing_repeat.stderr)
        invalid_continuous = subprocess.run(
            repeat_base + ["-DI915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST=1",
                           "-DI915_GPU_TEXTURE_MESH_REPEAT_TEST=1",
                           "-DI915_GPU_TEXTURE_MESH_CONTINUOUS_TEST=2", "-"],
            input="", text=True, capture_output=True)
        self.assertNotEqual(invalid_continuous.returncode, 0)
        self.assertIn("continuous test must be 0 or 1", invalid_continuous.stderr)
        subprocess.run(repeat_base + ["-DI915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST=1",
                                      "-DI915_GPU_TEXTURE_MESH_REPEAT_TEST=1",
                                      "-DI915_GPU_TEXTURE_MESH_CONTINUOUS_TEST=1", "-"],
                       input="", text=True, check=True, stdout=subprocess.DEVNULL)
        bounded_base = repeat_base + ["-DI915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST=1",
                                      "-DI915_GPU_TEXTURE_MESH_REPEAT_TEST=1",
                                      "-DI915_GPU_TEXTURE_MESH_CONTINUOUS_TEST=1"]
        subprocess.run(bounded_base + ["-DI915_GPU_TEXTURE_MESH_FRAME_LIMIT=20", "-"],
                       input="", text=True, check=True, stdout=subprocess.DEVNULL)
        for limit in ("-1", "1", "2", "0xFFFFFFFFU"):
            result = subprocess.run(
                bounded_base + [f"-DI915_GPU_TEXTURE_MESH_FRAME_LIMIT={limit}", "-"],
                input="", text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0, limit)
            self.assertIn("texture mesh frame limit must be", result.stderr)
        missing_continuous = subprocess.run(
            repeat_base + ["-DI915_GPU_TEXTURE_MESH_FRAME_LIMIT=20", "-"],
            input="", text=True, capture_output=True)
        self.assertNotEqual(missing_continuous.returncode, 0)
        self.assertIn("frame limit requires the continuous test", missing_continuous.stderr)
        for flags, message in (
                (["-DI915_GPU_TEXTURE_MESH_INTERPOLATED_DEPTH_TEST=1"],
                 "interpolated depth test requires the texture mesh test"),
                (["-DI915_GPU_TEXTURE_MESH_INTERPOLATED_DEPTH_TEST=2"],
                 "interpolated depth test must be 0 or 1"),
                (["-DI915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST=2"],
                 "perspective house test must be 0 or 1"),
                (["-DI915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST=1"],
                 "perspective house requires continuous mesh and interpolated depth"),
                (["-DI915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST=2"],
                 "camera poses test must be 0 or 1"),
                (["-DI915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST=1"],
                 "camera poses test requires perspective house"),
                (["-DI915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST=2"],
                 "smooth camera test must be 0 or 1"),
                (["-DI915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST=1"],
                 "smooth camera test requires camera poses"),
                (["-DI915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST=2"],
                 "house details test must be 0 or 1"),
                (["-DI915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST=1"],
                 "house details test requires smooth camera"),
                (["-DI915_GPU_TEXTURE_MESH_LARGE_TEST=2"],
                 "texture mesh large test must be 0 or 1"),
                (["-DI915_GPU_TEXTURE_MESH_LARGE_TEST=1"],
                 "texture mesh large test requires mesh, 32 MiB DMA and wide PPGTT"),
                (["-DI915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST=2"],
                 "house features test must be 0 or 1"),
                (["-DI915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST=1"],
                 "house features test requires house details and large mesh"),
                (["-DI915_GPU_OBJ_MODEL_TEST=2"],
                 "OBJ model test must be 0 or 1"),
                (["-DI915_GPU_OBJ_MODEL_TEST=1"],
                 "OBJ model test requires large mesh and interpolated depth")):
            result = subprocess.run(
                ["cc", "-E", "-x", "c", "-include", str(config), *flags, "-"],
                input="", text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0, flags)
            self.assertIn(message, result.stderr)
        for flags in (["-DI915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST=1"],
                      ["-DI915_GPU_TEXTURE_MESH_INTERPOLATED_DEPTH_TEST=2"]):
            result = subprocess.run(bounded_base + flags + ["-"], input="",
                                    text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0, flags)
        subprocess.run(bounded_base + [
            "-DI915_GPU_TEXTURE_MESH_INTERPOLATED_DEPTH_TEST=1",
            "-DI915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST=1",
            "-DI915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST=1",
            "-DI915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST=1",
            "-DI915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST=1",
            "-DI915_GPU_TEXTURE_MESH_LARGE_TEST=1",
            "-DI915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST=1",
            "-DI915_GPU_OBJ_MODEL_TEST=1", "-"],
            input="", text=True, check=True, stdout=subprocess.DEVNULL)

    def test_texture_ram_staging_and_i386_compile(self):
        engine = (ROOT / "i915_gpu_engine.c").read_text()
        lifecycle = engine[engine.index("static int gpu_engine_lifecycle_guard("):
                           engine.index("static int gpu_engine_journal_ready(void)")]
        source = (HARNESS + engine_support() + lifecycle +
                  extract_function(engine, "static uint32_t gpu_engine_mocs_offset(") +
                  extract_function(engine, "int i915_gpu_engine_build_csb(") +
                  '\n#include "i915_tkernel_3d_lib.c"\n')
        checks = r'''
int main(int argc, char **argv) {
    static struct i915_gpu_engine_memory_plan memory;
    static struct i915_gpu_engine_ppgtt_request request;
    static struct i915_gpu_engine_ppgtt_image ppgtt;
    static struct i915_tkernel_3d_rcs_smoke image;
    static struct i915_gpu_engine_ggtt_image ggtt;
    static struct i915_tkernel_3d_rcs_staging staging, baseline;
    static unsigned char dma[I915_GPU_DMA_BYTES] __attribute__((aligned(4096)));
    uint32_t ps, capture, count, vertex, page, i;
    uint32_t *scratch, *target;
    assert(tk3d_prepare_rcs_smoke(7, &memory, &request, &ppgtt,
        &image, &ggtt, &staging) == 0);
    assert(tk3d_prepare_triangle(7, &memory, &staging) == 0);
    capture = tk3d_triangle_streamout_insert_dwords(3U);
    assert(tk3d_apply_hires_target(&memory, &staging,
        tk3d_triangle.plan.spans[19].destination_dword + 9U + capture) == 0);
    baseline = staging;
    ps = tk3d_triangle.plan.spans[11].destination_dword + 8U;
    count = tk3d_triangle.batch.dword_count + 9U + capture;
    vertex = (tk3d_triangle.vertex.offset - staging.offsets[26]) / 4U;
    assert(tk3d_prepare_texture(NULL, &staging) != 0);
    staging.words[20][ps] ^= 1U;
    assert(tk3d_prepare_texture(&memory, &staging) != 0);
    staging = baseline;
    tk3d_triangle.viewport.words[80] = 1U;
    assert(tk3d_prepare_texture(&memory, &staging) != 0);
    tk3d_triangle.viewport.words[80] = 0U;
    tk3d_triangle.graphics.words[1][32] = 1U;
    assert(tk3d_prepare_texture(&memory, &staging) != 0);
    tk3d_triangle.graphics.words[1][32] = 0U;
    staging.offsets[0] =
#if I915_GPU_TEXTURE_UPPER_PROBE
        I915_GPU_DMA_BYTES / 2U + 4096U;
#else
        memory.blocks[4].offset + 4096U;
#endif
    assert(tk3d_prepare_texture(&memory, &staging) != 0);
    staging = baseline;
#if I915_GPU_TEXTURE_UPPER_PROBE
    {
        struct i915_gpu_engine_memory_plan invalid = memory;
        invalid.stolen_phys += 4096U;
        assert(tk3d_prepare_texture(&invalid, &staging) != 0);
        invalid = memory;
        invalid.reserved_bytes -= 4096U;
        assert(tk3d_prepare_texture(&invalid, &staging) != 0);
        invalid = memory;
        invalid.blocks[0].offset = I915_GPU_DMA_BYTES / 2U + 4096U;
        assert(tk3d_prepare_texture(&invalid, &staging) != 0);
    }
#endif
    tk3d_triangle.ppgtt.tables[0][0] ^= 1U;
    assert(tk3d_prepare_texture(&memory, &staging) != 0);
    tk3d_triangle.ppgtt.tables[0][0] ^= 1U;
    tk3d_triangle.shader.ps_words[4] ^= 1U;
    assert(tk3d_prepare_texture(&memory, &staging) != 0);
    tk3d_triangle.shader.ps_words[4] ^= 1U;
    tk3d_triangle.graphics.words[0][0] ^= 1U;
    assert(tk3d_prepare_texture(&memory, &staging) != 0);
    tk3d_triangle.graphics.words[0][0] ^= 1U;
    assert(!memcmp(&staging, &baseline, sizeof(staging)));
    assert(tk3d_prepare_texture(&memory, &staging) == 0);
    assert(!writes && !submits && !cpu_flushes);
    assert(staging.words[20][ps] == 0x782F0000U);
    assert(staging.words[20][ps + 1U] == 320U);
    assert(staging.words[20][ps + 2U] == 0x7820000AU);
    assert(staging.words[20][ps + 5U] == ((2U << 18) | (1U << 27)));
    assert(staging.words[20][count + 1U] == 0x05000000U);
    for (i = 0U; i < ps; i++)
        assert(staging.words[20][i] == baseline.words[20][i]);
    for (i = ps; i < count; i++)
        if (i != ps + 3U)
            assert(staging.words[20][i + 2U] == baseline.words[20][i]);
    assert(tk3d_triangle.graphics.words[2][64] == 64U);
    assert(tk3d_triangle.graphics.words[2][65] == 128U);
    assert(!memcmp(&tk3d_triangle.graphics.words[1][32],
        tk3d_texture.surface.words, sizeof(tk3d_texture.surface.words)));
    assert(!memcmp(&tk3d_triangle.viewport.words[84],
        tk3d_texture.sampler.words, sizeof(tk3d_texture.sampler.words)));
    assert(!memcmp(&tk3d_triangle.graphics.words[0][32],
        tk3d_sampled_texture_ps, sizeof(tk3d_sampled_texture_ps)));
    assert(!memcmp(&staging.words[26][vertex], tk3d_texture.data.vertices, 96U));
    for (page = 0U; page < I915_GPU_ENGINE_PPGTT_TABLES; page++)
        for (i = 0U; i < 512U; i++) {
            uint64_t value = (uint64_t)staging.words[27U + page][i * 2U] |
                (uint64_t)staging.words[27U + page][i * 2U + 1U] << 32;
            assert(value == tk3d_texture.ppgtt.tables[page][i]);
        }
    assert(tk3d_texture.request.mapping_count == tk3d_triangle.request.mapping_count + 1U);
    assert(tk3d_texture.layout.execution_permitted == 0U);
    assert(tk3d_texture.sampler.execution_permitted == 0U);
    assert(tk3d_texture.surface.execution_permitted == 0U);
    memset(dma, 0xA5, sizeof(dma));
    assert(tk3d_upload_texture(NULL, &memory) != 0);
    assert(tk3d_upload_texture(dma + 1U, &memory) != 0);
    tk3d_texture.request.mapping_count--;
    assert(tk3d_upload_texture(dma, &memory) != 0);
    assert(dma[tk3d_texture.layout.offset] == 0xA5U);
    tk3d_texture.request.mapping_count++;
    assert(tk3d_upload_texture(dma, &memory) == 0);
    assert(!memcmp(dma + tk3d_texture.layout.offset,
        tk3d_texture.data.texture_page, GPU_TEST_PAGE_SIZE));
    assert(dma[tk3d_texture.layout.offset - 1U] == 0xA5U);
    assert(dma[tk3d_texture.layout.offset + GPU_TEST_PAGE_SIZE] == 0xA5U);
    scratch = (uint32_t *)(dma + tk3d_triangle.sync.scratch_offset);
    for (i = 0U; i < TK3D_VS_CAPTURE_BYTES / 4U; i++)
        scratch[TK3D_VS_CAPTURE_OFFSET / 4U + i] = TK3D_VS_CAPTURE_SENTINEL;
    memcpy(&scratch[TK3D_VS_CAPTURE_OFFSET / 4U], tk3d_texture.data.vertices, 96U);
    scratch[(TK3D_VS_CAPTURE_OFFSET + TK3D_VS_CAPTURE_BYTES) / 4U] = 96U;
    target = (uint32_t *)(dma + memory.blocks[5].offset + GPU_TEST_PAGE_SIZE);
    memcpy(target, tk3d_runtime_triangle_pixels, 512U * 512U * 4U);
    assert(tk3d_verify_triangle_readback(dma, &memory) == 0);
    target[64U * 512U + 64U] ^= 1U;
    assert(tk3d_verify_triangle_readback(dma, &memory) == I915_TKERNEL_3D_ERR_MISMATCH);
    target[64U * 512U + 64U] ^= 1U;
    scratch[TK3D_VS_CAPTURE_OFFSET / 4U + 4U] ^= 1U;
    assert(tk3d_verify_triangle_readback(dma, &memory) == I915_TKERNEL_3D_ERR_MISMATCH);
#if GPU_TEST_3D_RCS_PRESENT
    scratch[TK3D_VS_CAPTURE_OFFSET / 4U + 4U] ^= 1U;
    rgb_mismatches = alpha_only_mismatches = 0U;
    captured_vertices = 3U;
    depth = 1U; submits = 1U; counter_after = 6U;
    if (argc > 1 && strcmp(argv[1], "delay-failure") == 0)
        scenario = 65;
    assert(tk3d_triangle_present(dma, &memory) ==
        (scenario == 65 ? I915_GPU_ENGINE_ERR_OS : 0));
    assert(hdmi_starts == 1U && hdmi_vblanks == 2U && clear_presents == 1U);
#endif
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-texture-staging-") as temp:
            path = pathlib.Path(temp)
            (path / "tk").mkdir()
            (path / "basic.h").write_text("#define IMPORT extern\n")
            (path / "tk" / "typedef.h").write_text(
                "#ifndef TEST_TK_TYPEDEF_H\n#define TEST_TK_TYPEDEF_H\n"
                "typedef int ER; typedef void *VP; typedef unsigned int UINT;\n#endif\n")
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source +
                             "\nstatic void emulate_triangle(uint32_t *batch, uint64_t pml4)"
                             " { (void)batch; (void)pml4; assert(0); }\n"
                             "#ifndef COMPILE_I386\n" + checks + "\n#endif\n")
            options = ["-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                       "-DGPU_TEST_3D_RCS_TRIANGLE=1",
                       "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=2",
                       "-DGPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API=1",
                       "-DGPU_TEST_3D_RCS_RUNTIME_TRIANGLE_512=1",
                       "-ffunction-sections", "-fdata-sections", "-I", str(ROOT),
                       "-I", str(path)]
            subprocess.run(["cc", *options, str(cfile), "-Wl,--gc-sections",
                            "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
            subprocess.run([str(binary), "delay-failure"], check=True)
            subprocess.run(["cc", *options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "test.o")], check=True)
            upper_options = [*options, "-DI915_GPU_1060_WINDOW=1",
                             "-DI915_GPU_DMA16_PROBE=1",
                             "-DI915_GPU_TEXTURE_UPPER_PROBE=1"]
            subprocess.run(["cc", *upper_options, str(cfile), "-Wl,--gc-sections",
                            "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
            subprocess.run(["cc", *upper_options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "test-upper.o")],
                           check=True)
            dma32_options = [*upper_options, "-DI915_GPU_DMA32_PROBE=1"]
            subprocess.run(["cc", *dma32_options, str(cfile), "-Wl,--gc-sections",
                            "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
            subprocess.run(["cc", *dma32_options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "test-dma32.o")],
                           check=True)
            for mode in range(3, 9):
                mode_options = [arg.replace("GPU_TEST_3D_RCS_TRIANGLE_COLOR=2",
                                            f"GPU_TEST_3D_RCS_TRIANGLE_COLOR={mode}")
                                for arg in options]
                subprocess.run(["cc", *mode_options, "-m32", "-ffreestanding",
                                "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                                "-c", str(cfile), "-o", str(path / f"test-mode{mode}.o")],
                               check=True)

    def test_triangle_executor_and_i386_compile(self):
        engine = (ROOT / "i915_gpu_engine.c").read_text()
        lifecycle = engine[engine.index("static int gpu_engine_lifecycle_guard("):
                           engine.index("static int gpu_engine_journal_ready(void)")]
        source = (HARNESS + engine_support() + lifecycle +
                  extract_function(engine, "static uint32_t gpu_engine_mocs_offset(") +
                  extract_function(engine, "int i915_gpu_engine_build_csb(") +
                  '\n#include "i915_tkernel_3d_lib.c"\n')
        with tempfile.TemporaryDirectory(prefix="i915-triangle-execution-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source + TRIANGLE_CHECKS + "#ifndef COMPILE_I386\n" +
                             TRIANGLE_CASES + "\n#endif\n")
            options = ["-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                       "-DGPU_TEST_3D_RCS_TRIANGLE=1", "-ffunction-sections",
                       "-fdata-sections", "-I", str(ROOT)]
            for present in (False, True):
                mode_options = options + (["-DGPU_TEST_3D_RCS_PRESENT=1"] if present else [])
                subprocess.run(["cc", *mode_options, str(cfile), "-Wl,--gc-sections",
                                "-o", str(binary)], check=True)
                for scenario in [*range(12), *range(34, 41),
                                 *range(42, 63 if present else 59)]:
                    with self.subTest(present=present, scenario=scenario):
                        subprocess.run([str(binary), str(scenario)], check=True, timeout=10)
                subprocess.run(["cc", *mode_options, "-m32", "-ffreestanding",
                                "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                                "-c", str(cfile), "-o", str(path / "test.o")], check=True)

            runtime_options = options + [
                "-DGPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API=1",
                "-DGPU_TEST_3D_CONTEXT_TEST=0",
                "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=1",
                "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=0",
                "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=0",
                "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=0",
                "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI=0",
                "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES=0",
                "-DGPU_TEST_3D_RCS_CUBE=0",
                "-DGPU_TEST_3D_RCS_CUBE_ROTATE=0",
                "-DGPU_TEST_3D_RCS_PRESENT=0",
            ]
            entry = extract_function((ROOT / "acrn_gpu_direct_test.c").read_text(),
                                     "int acrn_gpu_3d_rcs_store_entry(")
            fixtures = re.findall(
                r"const struct i915_tkernel_3d_triangle_input triangle = \{\{.*?\}\};",
                entry, re.DOTALL)
            self.assertEqual(len(fixtures), 3)
            hires_fixture, base_fixture = (
                "static " + fixture.replace(" triangle =", " runtime_entry_triangle =")
                for fixture in fixtures[1:])
            runtime_entry_triangle = (
                f"#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_512\n{hires_fixture}\n"
                f"#else\n{base_fixture}\n#endif\n")
            pair_fixture = re.search(
                r"const struct i915_tkernel_3d_triangle_input pair\[2\] = \{.*?\n    \};",
                entry, re.DOTALL)
            self.assertIsNotNone(pair_fixture)
            depth_fixture = re.search(
                r"const struct i915_tkernel_3d_triangle_input depth_pair\[2\] = \{.*?\n    \};",
                entry, re.DOTALL)
            self.assertIsNotNone(depth_fixture)
            mesh_fixture = re.search(
                r"#define MESH_VERTEX.*?    static const uint16_t mesh_indices\[\] = \{.*?\n    \};",
                entry, re.DOTALL)
            self.assertIsNotNone(mesh_fixture)
            camera_fixture = entry[entry.index("#if GPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID"):
                                   entry.index("#elif GPU_TEST_3D_RCS_RUNTIME_MESH")]
            runtime_input = r'''
#if GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW || GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT || GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES
#include "i915_gpu_3d.h"
#endif
static uint32_t runtime_round_even(uint32_t numerator, uint32_t denominator) {
    uint32_t value = numerator / denominator;
    uint32_t remainder = numerator % denominator;
    if (remainder > denominator - remainder ||
        (remainder == denominator - remainder && (value & 1U)))
        value++;
    return value;
}
static uint32_t runtime_reference_pixel(uint32_t x, uint32_t y) {
    uint32_t red, green, blue;
    if (x < 8U || y < 8U || x + y >= 63U)
        return I915_TKERNEL_3D_TEST_BACKGROUND;
    red = runtime_round_even(255U * (63U - x - y), 48U);
    green = runtime_round_even(255U * (2U * x - 15U), 96U);
    blue = runtime_round_even(255U * (2U * y - 15U), 96U);
    return 0xFF000000U | (red << 16) | (green << 8) | blue;
}
static uint32_t runtime_integer_rgb_pixel(uint32_t x, uint32_t y) {
    uint32_t red, green, blue;
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_512
    if (x < 64U || y < 64U || x + y >= 505U)
        return I915_TKERNEL_3D_TEST_BACKGROUND;
    red = (2U * (505U - x - y) + 1U) / 3U;
    green = (2U * x - 126U) / 3U;
    blue = (2U * y - 126U) / 3U;
#else
    if (x < 8U || y < 8U || x + y >= 63U)
        return I915_TKERNEL_3D_TEST_BACKGROUND;
    red = 4U * (63U - x - y);
    green = 2U * (2U * x - 15U);
    blue = 2U * (2U * y - 15U);
#endif
    return 0xFF000000U | (red << 16) | (green << 8) | blue;
}
static const struct i915_tkernel_3d_triangle_input runtime_test_triangle = {{
    {8U << 16, 8U << 16, 0U, 0xFF0000U},
    {56U << 16, 8U << 16, 0U, 0x00FF00U},
    {8U << 16, 56U << 16, 0U, 0x0000FFU}
}};
static const struct i915_tkernel_3d_triangle_input runtime_shifted_triangle = {{
    {16U << 16, 8U << 16, 0U, 0x8040C0U},
    {64U << 16, 8U << 16, 0U, 0x20A060U},
    {16U << 16, 56U << 16, 0U, 0xF04010U}
}};
static const struct i915_tkernel_3d_triangle_input runtime_subpixel_triangle = {{
    {(8U << 16) + 16384U, 8U << 16, 0U, 0x8040C0U},
    {(56U << 16) + 16384U, 8U << 16, 0U, 0x20A060U},
    {(8U << 16) + 16384U, 56U << 16, 0U, 0xF04010U}
}};
static struct i915_tkernel_3d_triangle_input runtime_invalid_triangle;
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_PAIR
static uint32_t runtime_pair_pixel(uint32_t x, uint32_t y, int overlap) {
    if (!overlap && x >= 272U && y >= 240U && x + y < 700U)
        return 0xFF20A0E0U;
    if (x >= 48U && y >= 64U && x + y < 300U)
        return overlap ? 0xFF20A0E0U : 0xFFE04020U;
    return I915_TKERNEL_3D_TEST_BACKGROUND;
}
#endif
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH
static uint32_t runtime_depth_pixel(uint32_t x, uint32_t y) {
    if (x >= 96U && y >= 96U && x + y < 447U)
        return 0xFFE04020U;
    if (x >= 160U && y >= 128U && x + y < 543U)
        return 0xFF20A0E0U;
    return I915_TKERNEL_3D_TEST_BACKGROUND;
}
#endif
#if GPU_TEST_3D_RCS_RUNTIME_CUBE
static uint32_t runtime_cube_pixel(uint32_t x, uint32_t y) {
#if GPU_TEST_3D_RCS_RUNTIME_CUBE_PERSPECTIVE
    /* Ray/box intersection, independent of clipping and triangulation. */
    int u = 2 * (int)x + 1 - 512, v = 2 * (int)y + 1 - 512;
    double left, right, top, bottom, enter, leave;
    uint32_t leave_color;
    if (u <= 0 || v <= 0)
        return I915_TKERNEL_3D_TEST_BACKGROUND;
    left = 240.0 / u; right = 1200.0 / u;
    top = 252.0 / v; bottom = 1260.0 / v;
    enter = left > top ? left : top;
    if (right < bottom && right < 6.0) {
        leave = right;
        leave_color = 0xFFE04020U;
    } else if (bottom < 6.0) {
        leave = bottom;
        leave_color = 0xFF7040A0U;
    } else {
        leave = 6.0;
        leave_color = 0xFFC09030U;
    }
    if (leave < 3.0 || enter > leave)
        return I915_TKERNEL_3D_TEST_BACKGROUND;
    if (enter > 3.0)
        return left > top ? 0xFFB04080U : 0xFF20A0E0U;
    return leave_color;
#else
#if GPU_TEST_3D_RCS_RUNTIME_CUBE_ROTATE
    static const int atlas[3][3][6] = {
        {{163,127,0,104,50,-72}, {43,97,120,30,50,-72}, {43,97,120,30,0,104}},
        {{151,130,0,104,66,-68}, {39,90,112,40,66,-68}, {39,90,112,40,0,104}},
        {{105,130,0,104,112,-40}, {39,62,66,68,112,-40}, {39,62,66,68,0,104}}
    };
    uint32_t pose = 2U * (y / 256U) + x / 256U;
    const int (*faces)[6];
#else
    static const int faces[3][6] = {
        {276, 260, 0, 160, 120, -96},
        {116, 188, 160, 72, 120, -96},
        {116, 188, 160, 72, 0, 160}
    };
#if GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES
    static const int faces2[3][6] = {
        {236, 260, 0, 160, 160, -72},
        {116, 164, 120, 96, 160, -72},
        {116, 164, 120, 96, 0, 160}
    };
#endif
#endif
    static const uint32_t colors[3] = {0xFFE04020U, 0xFF20A0E0U, 0xFF40C060U};
    uint32_t i;
#if GPU_TEST_3D_RCS_RUNTIME_CUBE_ROTATE
    if (pose >= 3U)
        return I915_TKERNEL_3D_TEST_BACKGROUND;
    faces = atlas[pose];
    x %= 256U;
    y %= 256U;
#endif
    for (i = 0; i < 3U; i++) {
        const int *f = faces[i];
#if GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES
        if (submits == 2)
            f = faces2[i];
#endif
        int px = 2 * ((int)x - f[0]) + 1, py = 2 * ((int)y - f[1]) + 1;
        int det = 2 * (f[2] * f[5] - f[3] * f[4]);
        int u = px * f[5] - py * f[4], v = f[2] * py - f[3] * px;
        if (det < 0) { det = -det; u = -u; v = -v; }
        if (u > 0 && u < det && v > 0 && v < det)
            return colors[i];
    }
    return I915_TKERNEL_3D_TEST_BACKGROUND;
#endif
}
#endif
#if GPU_TEST_3D_RCS_RUNTIME_MESH
#if GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS
static uint32_t runtime_atlas_pixel(uint32_t x, uint32_t y) {
    static const int points[3][5][3] = {
        {{128,128,40960}, {384,128,40960}, {384,384,40960},
         {128,384,40960}, {256,254,16384}},
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT
        {{192,128,40960}, {448,128,40960}, {448,384,40960},
         {192,384,40960}, {384,254,16384}},
        {{64,128,40960}, {320,128,40960}, {320,384,40960},
         {64,384,40960}, {128,254,16384}}
#elif GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW
        {{178,158,46585}, {401,73,30388}, {401,439,30388},
         {178,354,46585}, {129,255,24415}},
        {{202,165,47962}, {383,42,24415}, {383,470,24415},
         {202,347,47962}, {111,255,30388}}
#else
        {{178,158,46585}, {401,74,30583}, {401,438,30583},
         {178,354,46585}, {130,255,24682}},
        {{202,165,47962}, {382,44,24682}, {382,468,24682},
         {202,347,47962}, {111,255,30583}}
#endif
    };
    static const unsigned faces[6][3] = {
        {0,1,4}, {1,2,4}, {2,3,4}, {3,0,4}, {0,1,2}, {0,2,3}
    };
    static const uint32_t colors[6] = {
        0xFFE04020U, 0xFF20A0E0U, 0xFF40C060U,
        0xFFE0B030U, 0xFF9040C0U, 0xFF9040C0U
    };
    unsigned pose = 2U * (y / 256U) + x / 256U, face;
    double nearest = 65536.0;
    uint32_t pixel = I915_TKERNEL_3D_TEST_BACKGROUND;
    if (pose >= 3U)
        return pixel;
    x %= 256U;
    y %= 256U;
    for (face = 0U; face < 6U; face++) {
        const int *a = points[pose][faces[face][0]], *b = points[pose][faces[face][1]];
        const int *c = points[pose][faces[face][2]];
        int area = (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0]);
        int sign = area < 0 ? -1 : 1;
        const int *v[3] = {a, b, c};
        int weights[3];
        unsigned edge;
        for (edge = 0U; edge < 3U; edge++) {
            const int *p = v[(edge + 1U) % 3U], *q = v[(edge + 2U) % 3U];
            int dx = (q[0] - p[0]) * sign, dy = (q[1] - p[1]) * sign;
            weights[edge] = dx * (2 * (int)y + 1 - p[1]) -
                dy * (2 * (int)x + 1 - p[0]);
            if (weights[edge] < 0 || (weights[edge] == 0 &&
                !(dy < 0 || (dy == 0 && dx > 0))))
                break;
        }
        if (edge == 3U) {
            double z = ((double)weights[0] * a[2] + (double)weights[1] * b[2] +
                (double)weights[2] * c[2]) / (sign * area);
            if (z < nearest) {
                nearest = z;
                pixel = colors[face];
            }
        }
    }
    return pixel;
}
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_YAW
static uint32_t runtime_yaw_pixel(uint32_t x, uint32_t y) {
    static const int points[5][3] = {
        {202,165,47962}, {382,44,24682}, {382,468,24682},
        {202,347,47962}, {111,255,30583}
    };
    static const unsigned faces[6][3] = {
        {0,1,4}, {1,2,4}, {2,3,4}, {3,0,4}, {0,1,2}, {0,2,3}
    };
    static const uint32_t colors[6] = {
        0xFFE04020U, 0xFF20A0E0U, 0xFF40C060U,
        0xFFE0B030U, 0xFF9040C0U, 0xFF9040C0U
    };
    double nearest = 65536.0;
    uint32_t pixel = I915_TKERNEL_3D_TEST_BACKGROUND;
    unsigned face;
    for (face = 0; face < 6U; face++) {
        const int *a = points[faces[face][0]], *b = points[faces[face][1]];
        const int *c = points[faces[face][2]];
        int area = (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0]);
        int sign = area < 0 ? -1 : 1;
        const int *v[3] = {a, b, c};
        int weights[3];
        unsigned edge;
        for (edge = 0; edge < 3U; edge++) {
            const int *p = v[(edge + 1U) % 3U], *q = v[(edge + 2U) % 3U];
            int dx = (q[0] - p[0]) * sign, dy = (q[1] - p[1]) * sign;
            weights[edge] = dx * (2 * (int)y + 1 - 2 * p[1]) -
                dy * (2 * (int)x + 1 - 2 * p[0]);
            if (weights[edge] < 0 || (weights[edge] == 0 &&
                !(dy < 0 || (dy == 0 && dx > 0))))
                break;
        }
        if (edge == 3U) {
            double depth = ((double)weights[0] * a[2] + (double)weights[1] * b[2] +
                (double)weights[2] * c[2]) / (2 * sign * area);
            if (depth < nearest) {
                nearest = depth;
                pixel = colors[face];
            }
        }
    }
    return pixel;
}
#endif
static uint32_t runtime_mesh_pixel(uint32_t x, uint32_t y) {
#if GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS
    return runtime_atlas_pixel(x, y);
#elif GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES
    static const int base[4][2] = {{128,128}, {384,128}, {384,384}, {128,384}};
    static const int distant_base[4][2] = {{192,192}, {320,192}, {320,320}, {192,320}};
    static const int view_base[4][2] = {{192,128}, {448,128}, {448,384}, {192,384}};
    const int (*corners)[2] = GPU_TEST_3D_RCS_CAMERA_MESH_DOLLY && submits == 2 ?
        distant_base : GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES &&
        (submits == 2 || (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR && submits == 4) ||
            (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX && submits == 6) ||
            (GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE && submits > 7 && !(submits & 1U))) ?
        view_base : base;
    static const uint32_t colors[4] = {0xFFE04020U, 0xFF20A0E0U, 0xFF40C060U, 0xFFE0B030U};
    int ax = (submits == 2 || (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR && submits == 4) ||
        (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX && submits == 6) ||
        (GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE && submits > 7 && !(submits & 1U))) &&
        GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES ? 384 :
        submits == 2 && !GPU_TEST_3D_RCS_CAMERA_MESH_ROTATION &&
        !GPU_TEST_3D_RCS_CAMERA_MESH_DOLLY ? 320 : 256;
    int ay = (submits == 2 || (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR && submits == 4) ||
        (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX && submits == 6) ||
        (GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE && submits > 7 && !(submits & 1U))) &&
        GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES ? 254 :
        submits == 2 && GPU_TEST_3D_RCS_CAMERA_MESH_DOLLY ? 256 :
        submits == 2 && !GPU_TEST_3D_RCS_CAMERA_MESH_ROTATION ? 286 : 254;
    unsigned face, edge;
#if GPU_TEST_3D_RCS_CAMERA_MESH_YAW
    if (submits == 2)
        return runtime_yaw_pixel(x, y);
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_ROTATION
    if (submits == 2) {
        uint32_t original_x = x;
        x = y;
        y = 511U - original_x;
    }
#endif
    for (face = 0U; face < 4U; face++) {
        int vx[3] = {corners[face][0], corners[(face + 1U) % 4U][0], ax};
        int vy[3] = {corners[face][1], corners[(face + 1U) % 4U][1], ay};
        for (edge = 0U; edge < 3U; edge++) {
            unsigned next = (edge + 1U) % 3U;
            int dx = vx[next] - vx[edge], dy = vy[next] - vy[edge];
            int value = dx * (2 * (int)y + 1 - 2 * vy[edge]) -
                dy * (2 * (int)x + 1 - 2 * vx[edge]);
            if (value < 0 || (value == 0 && !(dy < 0 || (dy == 0 && dx > 0))))
                break;
        }
        if (edge == 3U)
            return colors[face];
    }
    return I915_TKERNEL_3D_TEST_BACKGROUND;
#else
#if GPU_TEST_3D_RCS_CAMERA_MESH_DEMO && !GPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID
    static const int px[4] = {171, 256, 384, 256};
    static const int py[4] = {256, 86, 128, 384};
    unsigned i;
    for (i = 0; i < 4; i++) {
        unsigned j = (i + 1U) % 4U;
        int dx = px[j] - px[i], dy = py[j] - py[i];
        int edge = dx * (2 * (int)y + 1 - 2 * py[i]) -
            dy * (2 * (int)x + 1 - 2 * px[i]);
        if (edge < 0 || (edge == 0 && !(dy < 0 || (dy == 0 && dx > 0))))
            return I915_TKERNEL_3D_TEST_BACKGROUND;
    }
    return 0xFFE04020U;
#elif GPU_TEST_3D_RCS_RUNTIME_MESH_CLIP && !GPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID
    return y >= 64U && (int)x >= 2 * (int)y - 191 && x + 2U * y <= 318U ?
        0xFFE04020U : I915_TKERNEL_3D_TEST_BACKGROUND;
#else
    int dx, dy, horizontal;
    if (x < 128U || x >= 384U || y < 128U || y >= 384U)
        return I915_TKERNEL_3D_TEST_BACKGROUND;
    dx = 2 * (int)x + 1 - 512;
    dy = 2 * (int)y + 1 - 508;
    horizontal = (dx < 0 ? -dx : dx) * (dy < 0 ? 126 : 130);
    if (dy < 0 && -dy * 128 > horizontal)
        return 0xFFE04020U;
    if (dy > 0 && dy * 128 > horizontal)
        return 0xFF40C060U;
    return dx > 0 ? 0xFF20A0E0U : 0xFFE0B030U;
#endif
#endif
}
#endif
''' + runtime_entry_triangle + (
                "\n#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_PAIR\nstatic " +
                pair_fixture.group(0) + "\n#endif\n"
                "#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH\nstatic " +
                depth_fixture.group(0) + "\n#endif\n"
                "#if GPU_TEST_3D_RCS_RUNTIME_MESH && !GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES && !GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS\n" +
                mesh_fixture.group(0) + "\n#endif\n"
                "#if GPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID\n" + camera_fixture + "\n#endif\n")
            runtime_call = "    result = i915_tkernel_3d_execute_rcs_store_once();"
            self.assertIn(runtime_call, TRIANGLE_CASES)
            runtime_cases = TRIANGLE_CASES.replace(
                runtime_call, r'''    if (scenario == 47) {
        runtime_invalid_triangle = runtime_shifted_triangle;
        runtime_invalid_triangle.vertices[0].x_q16_16 = 65U << 16;
        assert(i915_tkernel_3d_draw_rcs_triangle_once(
            &runtime_invalid_triangle) != 0);
        assert(writes == 0 && submits == 0 &&
            tk3d_runtime_triangle_attempted == 0U);
                    runtime_invalid_triangle = runtime_test_triangle;
                    runtime_invalid_triangle.vertices[2] =
                        runtime_invalid_triangle.vertices[1];
                    assert(i915_tkernel_3d_draw_rcs_triangle_once(
                        &runtime_invalid_triangle) != 0);
                    runtime_invalid_triangle = runtime_test_triangle;
                    runtime_invalid_triangle.vertices[0].rgb8 |= 0x01000000U;
                    assert(i915_tkernel_3d_draw_rcs_triangle_once(
                        &runtime_invalid_triangle) != 0);
                    {
                        uint8_t misaligned_storage[
                            sizeof(runtime_test_triangle) + sizeof(uint32_t)];
                        struct i915_tkernel_3d_triangle_input *misaligned =
                            (struct i915_tkernel_3d_triangle_input *)
                                (misaligned_storage + 1);
                        memcpy(misaligned, &runtime_test_triangle,
                            sizeof(runtime_test_triangle));
                        assert(i915_tkernel_3d_draw_rcs_triangle_once(misaligned) != 0);
                    }
                    assert(writes == 0 && submits == 0 &&
                        tk3d_runtime_triangle_attempted == 0U);
    }
#if GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS
    if (scenario >= 184 && scenario <= 188) {
        uint32_t p, k;
        for (p = 0U; p < 2U; p++) {
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT
            int32_t shift = p == 0U ? 64 : -64;
#elif GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW
            int32_t cosine = p == 0U ? 52429 : 39322, sine = p == 0U ? 39322 : 52429;
#else
            int32_t cosine = p == 0U ? 4 : 3, sine = p == 0U ? 3 : 4;
#endif
            for (k = 0U; k < 16U; k++) {
                int32_t x = camera_vertices[k].x;
                atlas_vertices[p][k] = camera_vertices[k];
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT
                atlas_vertices[p][k].x = x + shift;
#elif GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW
                int32_t z = camera_vertices[k].z - 256;
                atlas_vertices[p][k].x = (cosine * x + sine * z) / 65536;
                atlas_vertices[p][k].z = (256 * 65536 - sine * x + cosine * z) / 65536;
#else
                int32_t z = camera_vertices[k].z - 256;
                atlas_vertices[p][k].x = (cosine * x + sine * z) / 5;
                atlas_vertices[p][k].z = 256 + (-sine * x + cosine * z) / 5;
#endif
            }
        }
        assert(i915_tkernel_3d_draw_perspective_mesh_atlas_once(
            NULL, 16U, camera_indices, 18U, 256U, 96U) != 0);
        assert(i915_tkernel_3d_draw_perspective_mesh_once(
            camera_vertices, 16U, camera_indices, 18U, 256U, 96U) != 0);
        assert(i915_tkernel_3d_draw_rcs_triangle_once(&runtime_test_triangle) != 0);
        atlas_vertices[1][0].x = 1000001;
        assert(i915_tkernel_3d_draw_perspective_mesh_atlas_once(
            atlas_poses, 16U, camera_indices, 18U, 256U, 96U) != 0);
        assert(!writes && !submits && !tk3d_runtime_triangle_attempted);
        atlas_vertices[1][0].x = GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT ? -192 : -76;
        for (k = 0U; k < 3U; k++)
            atlas_vertices[1][k].z = 1;
        assert(i915_tkernel_3d_draw_perspective_mesh_atlas_once(
            atlas_poses, 16U, camera_indices, 18U, 256U, 96U) != 0);
        assert(!writes && !submits && !tk3d_runtime_triangle_attempted);
        for (k = 0U; k < 3U; k++)
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT
            atlas_vertices[1][k].z = camera_vertices[k].z;
#elif GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW
            atlas_vertices[1][k].z = (256 * 65536 - 52429 * camera_vertices[k].x +
                39322 * (camera_vertices[k].z - 256)) / 65536;
#else
            atlas_vertices[1][k].z = 256 +
                (-4 * camera_vertices[k].x + 3 * (camera_vertices[k].z - 256)) / 5;
#endif
        errors = 0;
        result = i915_tkernel_3d_draw_perspective_mesh_atlas_once(
            atlas_poses, 16U, camera_indices, 18U, 256U, 96U);
    } else
#elif GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES
    if ((GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE &&
            scenario >= 300 && scenario <=
                (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX ? 386 :
                    GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE ? 361 :
                    GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR ? 339 : 319)) ||
        (scenario >= 184 && scenario <= (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_LRC_TRACE ? 225 :
            GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT ? 221 :
            GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW ? 218 :
            GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_ISOLATION ? 216 :
            GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY ? 208 :
            GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BIND ? 198 :
            GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_CSB ? 194 : 189))) {
        uint32_t k;
        for (k = 0; k < 16U; k++) {
            camera_frame2[k] = camera_vertices[k];
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES
            camera_frame2[k].x += 64;
#elif GPU_TEST_3D_RCS_CAMERA_MESH_ROTATION
            camera_frame2[k].x = -camera_vertices[k].y;
            camera_frame2[k].y = camera_vertices[k].x;
#elif GPU_TEST_3D_RCS_CAMERA_MESH_DOLLY
            camera_frame2[k].z += 256;
#elif GPU_TEST_3D_RCS_CAMERA_MESH_YAW
            camera_frame2[k].x = (3 * camera_vertices[k].x +
                4 * (camera_vertices[k].z - 256)) / 5;
            camera_frame2[k].z = 256 + (-4 * camera_vertices[k].x +
                3 * (camera_vertices[k].z - 256)) / 5;
#else
            if (k < 12U && k % 3U == 2U) {
                camera_frame2[k].x += 32;
                camera_frame2[k].y += 16;
            }
#endif
        }
        camera_frame2[0].x = 1000001;
        assert(i915_tkernel_3d_draw_perspective_mesh_frames_once(
            camera_vertices, camera_frame2, 16U, camera_indices, 18U, 256U, 96U) != 0);
        assert(!writes && !submits && !tk3d_runtime_triangle_attempted);
        camera_frame2[0].x = GPU_TEST_3D_RCS_CAMERA_MESH_ROTATION ?
            -camera_vertices[0].y : GPU_TEST_3D_RCS_CAMERA_MESH_YAW ?
            (3 * camera_vertices[0].x + 4 * (camera_vertices[0].z - 256)) / 5 :
            camera_vertices[0].x + (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES ? 64 : 0);
        camera_frame2[0].z = camera_frame2[1].z = camera_frame2[2].z = 1;
        assert(i915_tkernel_3d_draw_perspective_mesh_frames_once(
            camera_vertices, camera_frame2, 16U, camera_indices, 18U, 256U, 96U) != 0);
        assert(!writes && !submits && !tk3d_runtime_triangle_attempted);
        camera_frame2[0] = camera_vertices[0];
        camera_frame2[1] = camera_vertices[1];
        camera_frame2[2] = camera_vertices[2];
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES
        for (k = 0; k < 3U; k++)
            camera_frame2[k].x += 64;
#elif GPU_TEST_3D_RCS_CAMERA_MESH_ROTATION
        for (k = 0; k < 3U; k++) {
            camera_frame2[k].x = -camera_vertices[k].y;
            camera_frame2[k].y = camera_vertices[k].x;
        }
#elif GPU_TEST_3D_RCS_CAMERA_MESH_DOLLY
        for (k = 0; k < 3U; k++)
            camera_frame2[k].z += 256;
#elif GPU_TEST_3D_RCS_CAMERA_MESH_YAW
        for (k = 0; k < 3U; k++) {
            camera_frame2[k].x = (3 * camera_vertices[k].x +
                4 * (camera_vertices[k].z - 256)) / 5;
            camera_frame2[k].z = 256 + (-4 * camera_vertices[k].x +
                3 * (camera_vertices[k].z - 256)) / 5;
        }
#else
        camera_frame2[2].x += 32;
        camera_frame2[2].y += 16;
#endif
        errors = 0;
        result = i915_tkernel_3d_draw_perspective_mesh_frames_once(
            camera_vertices, camera_frame2, 16U, camera_indices, 18U, 256U, 96U);
    } else
#elif GPU_TEST_3D_RCS_RUNTIME_MESH
    if (scenario == 184 || scenario == 185) {
        const uint32_t n = sizeof(mesh_vertices) / sizeof(mesh_vertices[0]);
#if !GPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID
        const uint32_t count = sizeof(mesh_indices) / sizeof(mesh_indices[0]);
#endif
        uint16_t invalid[] = {0, 1, (uint16_t)n};
        struct i915_tkernel_3d_triangle_vertex bad[3] = {
            mesh_vertices[0], mesh_vertices[1], mesh_vertices[2]};
        assert(i915_tkernel_3d_draw_indexed_mesh_once(mesh_vertices, n, invalid, 3) != 0);
        assert(i915_tkernel_3d_draw_indexed_mesh_once(mesh_vertices, n, mesh_indices, 4) != 0);
        assert(i915_tkernel_3d_draw_indexed_mesh_once(mesh_vertices, n, mesh_indices, 39) != 0);
        bad[0].x_q16_16++;
        assert(i915_tkernel_3d_draw_indexed_mesh_once(bad, 3, mesh_indices, 3) != 0);
        invalid[2] = 1;
        assert(i915_tkernel_3d_draw_indexed_mesh_once(mesh_vertices, n, invalid, 3) != 0);
#if GPU_TEST_3D_RCS_RUNTIME_MESH_CLIP
        {
            uint16_t oversized[21];
            uint32_t i;
            assert(i915_tkernel_3d_draw_indexed_mesh_once(mesh_vertices, n, mesh_indices + 3, 3) != 0);
            for (i = 0U; i < 21U; i++) oversized[i] = i % 3U;
            assert(i915_tkernel_3d_draw_indexed_mesh_once(mesh_vertices, n, oversized, 21) != 0);
            memcpy(bad, mesh_vertices, sizeof(bad));
            bad[0].x_q16_16 = (uint32_t)(-65 * 65536);
            assert(i915_tkernel_3d_draw_indexed_mesh_once(bad, 3, mesh_indices, 3) != 0);
            for (i = 0U; i < 4U; i++) {
                const int32_t px[3] = {-64 * 8192, 192 * 8192, 64 * 8192};
                const int32_t py[3] = {64 * 8192, 64 * 8192, 128 * 8192};
                struct tk3d_clip_vertex input[3];
                struct i915_tkernel_3d_triangle_input output[2];
                uint32_t j, used = 0U;
                for (j = 0U; j < 3U; j++) {
                    input[j].xy[i / 2U] = i % 2U ? 64 * 65536 - px[j] : px[j];
                    input[j].xy[1U - i / 2U] = py[j];
                    input[j].z = j == 1U ? 32768U : 16384U;
                    input[j].rgb = j == 1U ? 0xF0C080U : 0x30A040U;
                }
                assert(tk3d_clip_mesh_triangle(input, output, &used, 2U) == 0 && used == 2);
                for (j = 0U; j < 3U; j++) {
                    const struct i915_tkernel_3d_triangle_vertex *v = &output[0].vertices[j];
                    if ((i < 2U ? v->x_q16_16 : v->y_q16_16) ==
                        (i % 2U ? 64U * 65536U : 0U) &&
                        (i < 2U ? v->y_q16_16 : v->x_q16_16) == 64U * 8192U) {
                        assert(v->z_q16_16 == 20480U && v->rgb8 == 0x60A850U);
                        break;
                    }
                }
                assert(j < 3U);
            }
            {
                const struct i915_tkernel_3d_camera_vertex camera[] = {
#if GPU_TEST_3D_RCS_CAMERA_MESH_DEMO
                    {-2, -2, 2, 0xE04020U}, {2, -2, 4, 0xE04020U},
                    {0, 2, 4, 0xE04020U},
                    {-1, -1, 2, 0x20A0E0U}, {1, -1, 2, 0x20A0E0U},
                    {0, 1, 2, 0x20A0E0U}
#else
                    {-10, -6, 4, 0xE04020U}, {-2, -6, 4, 0xE04020U},
                    {-6, -4, 4, 0xE04020U},
                    {-33, 0, 12, 0x20A0E0U}, {-30, 0, 12, 0x20A0E0U},
                    {-30, 6, 12, 0x20A0E0U}
#endif
                };
                struct i915_tkernel_3d_camera_vertex clipped[3] = {
                    {-2, -2, 2, 0xE04020U}, {2, -2, 4, 0xE04020U},
                    {0, 2, 4, 0xE04020U}
                };
                struct i915_tkernel_3d_triangle_input output[12];
                uint32_t used = 0U;
                assert(tk3d_project_camera_triangle(clipped, 128U, 3U,
                    output, &used, 12U) == 0 && used == 2U);
                assert(output[0].vertices[0].x_q16_16 == (214U << 13));
                assert(output[0].vertices[0].y_q16_16 == (256U << 13));
                assert(output[0].vertices[0].z_q16_16 == 0U);
                assert(output[0].vertices[1].x_q16_16 == (256U << 13));
                assert(output[0].vertices[1].y_q16_16 == (171U << 13));
                assert(output[0].vertices[2].x_q16_16 == (320U << 13));
                assert(output[0].vertices[2].z_q16_16 == 16384U);
                assert(i915_tkernel_3d_draw_perspective_mesh_once(
                    camera, 6U, mesh_indices, 6U, 128U, 0U) != 0);
                invalid[2] = 6U;
                assert(i915_tkernel_3d_draw_perspective_mesh_once(
                    camera, 6U, invalid, 3U, 128U, 3U) != 0);
                assert(i915_tkernel_3d_draw_perspective_mesh_once(
                    camera, 6U, mesh_indices, 6U, 513U, 3U) != 0);
                clipped[1].rgb8 = 0U;
                assert(i915_tkernel_3d_draw_perspective_mesh_once(
                    clipped, 3U, mesh_indices, 3U, 128U, 3U) != 0);
                clipped[1].rgb8 = clipped[0].rgb8;
                clipped[0].z = clipped[1].z = clipped[2].z = 2;
                assert(i915_tkernel_3d_draw_perspective_mesh_once(
                    clipped, 3U, mesh_indices, 3U, 128U, 3U) != 0);
                clipped[0].z = clipped[1].z = clipped[2].z = 4;
                clipped[0].x = 1000001;
                assert(i915_tkernel_3d_draw_perspective_mesh_once(
                    clipped, 3U, mesh_indices, 3U, 128U, 3U) != 0);
                assert(!writes && !submits && !tk3d_runtime_triangle_attempted);
                errors = 0;
#if GPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID
                result = i915_tkernel_3d_draw_perspective_mesh_once(
                    camera_vertices, sizeof(camera_vertices) / sizeof(camera_vertices[0]),
                    camera_indices, sizeof(camera_indices) / sizeof(camera_indices[0]),
                    256U, 96U);
#else
                result = i915_tkernel_3d_draw_perspective_mesh_once(
                    camera, 6U, mesh_indices, count,
                    GPU_TEST_3D_RCS_CAMERA_MESH_DEMO ? 256U : 128U, 3U);
#endif
            }
        }
#else
        assert(!writes && !submits && !tk3d_runtime_triangle_attempted);
        errors = 0;
        result = i915_tkernel_3d_draw_indexed_mesh_once(mesh_vertices, n, mesh_indices, count);
#endif
    } else
#endif
#if GPU_TEST_3D_RCS_RUNTIME_CUBE
    if (scenario == 184 || scenario == 185 ||
        (GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES && scenario >= 186)) {
        result = i915_tkernel_3d_draw_runtime_cube_once();
    } else
#endif
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH
    if (scenario == 83 || scenario == 183) {
        struct i915_tkernel_3d_triangle_input invalid[2] = {depth_pair[0], depth_pair[1]};
        invalid[0].vertices[1].z_q16_16++;
        assert(i915_tkernel_3d_draw_rcs_triangle_pair_once(invalid) != 0);
        assert(!writes && !submits && !tk3d_runtime_triangle_attempted);
        errors = 0;
        result = i915_tkernel_3d_draw_rcs_triangle_pair_once(depth_pair);
    } else
#endif
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_PAIR
    if (scenario == 81 || scenario == 82) {
        struct i915_tkernel_3d_triangle_input items[2] = {pair[0], pair[1]};
        items[1].vertices[2] = items[1].vertices[1];
        assert(i915_tkernel_3d_draw_rcs_triangle_pair_once(items) != 0);
        assert(!writes && !submits && !tk3d_runtime_triangle_attempted);
        errors = 0;
        items[1] = scenario == 82 ? pair[0] : pair[1];
        if (scenario == 82) {
            uint32_t index;
            for (index = 0U; index < 3U; index++)
                items[1].vertices[index].rgb8 = pair[1].vertices[index].rgb8;
        }
        result = i915_tkernel_3d_draw_rcs_triangle_pair_once(items);
    } else
#endif
    result = i915_tkernel_3d_draw_rcs_triangle_once(
        scenario == 77 ? &runtime_shifted_triangle :
        scenario == 78 ? &runtime_subpixel_triangle :
        (scenario == 79 || scenario == 80) ? &runtime_entry_triangle :
        &runtime_test_triangle);
    if (scenario == 0 || scenario == 77 || scenario == 78 || scenario == 79 ||
        (scenario >= 81 && scenario <= 83) || scenario == 184) {
        {
            uint32_t previous_errors = errors;
            previous_writes = writes;
#if GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS
            assert(i915_tkernel_3d_draw_perspective_mesh_atlas_once(
                atlas_poses, 16U, camera_indices, 18U, 256U, 96U) != 0);
#elif GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES
            assert(i915_tkernel_3d_draw_perspective_mesh_frames_once(
                camera_vertices, camera_frame2, 16U, camera_indices, 18U, 256U, 96U) != 0);
#else
            assert(i915_tkernel_3d_draw_rcs_triangle_once(
                &runtime_test_triangle) != 0);
#endif
            assert(writes == previous_writes &&
#if GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE
                submits == (submit7_fault == 1U ? 6 : 7) &&
#else
                submits == (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX ? 6 :
                    GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE ? 5 :
                    GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR ? 4 :
                    GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE ? 3 :
                    GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES ? 2 : 1) &&
#endif
                errors == previous_errors + 1U);
            errors = previous_errors;
        }
    }''', 1)
            runtime_cases = runtime_cases.replace(
                "if (scenario == 0 || scenario == 49 || scenario == 55 || scenario == 77 ||",
                """#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
    if (scenario == 184 || (scenario >= 300 && scenario <=
            (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX ? 386 :
                GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE ? 361 :
                GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR ? 339 : 319))) {
        assert(retained == 1U && hdmi_starts == 1U);
        if (scenario == 184) {
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
#if GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE
            if (submit7_fault != 0U) {
                assert(result != 0 && errors > 0U &&
                    submits == (submit7_fault == 1U ? 6U : 7U) &&
                    clear_presents == 1U && clear_passes == 1U &&
                    hdmi_vblanks == 7U && hdmi_held == 6U);
                assert(tk3d_camera_repeat.phase == TK3D_CAMERA_REPEAT_FAILED);
            } else {
            assert(result == 0 && !errors && submits == 7U &&
                compared == 262144U && !mismatches &&
                captured_vertices == 18U && capture_bytes == 576U && !capture_guards &&
                camera_reuse_ready == 6U && camera_lrc_traces == 8U &&
                hdmi_vblanks == 9U && hdmi_held == 7U && clear_delays == 7U &&
                clear_presents == 2U && clear_passes == 2U);
            assert(dma_pointer(0x40000000ULL + tk3d_camera_replay6.completion)[0] == 7U);
            assert(dma_pointer(0x40000000ULL + tk3d_camera_replay6.context_offset + 4096U)[5] == 160U);
            assert(dma_pointer(ggtt_address(regs[0x2080 / 4]))[
                I915_GPU_ENGINE_CSB_WRITE_OFFSET / 4] == 1U);
            assert(tk3d_camera_repeat.phase == TK3D_CAMERA_REPEAT_COMPLETE &&
                tk3d_camera_repeat.token == 7U && tk3d_camera_repeat.tail == 160U &&
                tk3d_camera_repeat.csb_head == 1U &&
                tk3d_camera_repeat.triangle_count == 6U);
            {
                static struct i915_gpu_engine_memory_plan repeat_memory;
                static unsigned char repeat_state[sizeof(tk3d_camera_repeat)];
                uint32_t frame;
                repeat_memory.aperture_offset = 0x02000000U;
                repeat_memory.reserved_bytes = 0x800000U;
                repeat_memory.stolen_phys = 0x40000000ULL;
                repeat_memory.blocks[0].offset =
                    (uint32_t)(ggtt_address(regs[0x2080 / 4]) - 0x40000000ULL);
                repeat_memory.blocks[5].offset = tk3d_camera_csb.requests[0].completion_offset;
                for (frame = 8U; frame <= 16U; frame++) {
                    const struct i915_tkernel_3d_triangle_input *input =
                        frame & 1U ? tk3d_camera_frame1 : tk3d_camera_frame2;
                    if (frame == 15U) {
                        volatile uint32_t *lrc = dma_pointer(0x40000000ULL +
                            tk3d_camera_replay6.context_offset + 4096U);
                        tk3d_camera_repeat.tail = 4U * 4096U - 64U;
                        lrc[5] = tk3d_camera_repeat.tail;
                        lrc[7] = tk3d_camera_repeat.tail;
                    }
                    assert(tk3d_camera_rearm_after_six(dma, &repeat_memory, input, 6U) == 0);
                    assert(tk3d_camera_repeat.phase == TK3D_CAMERA_REPEAT_PREPARED &&
                        tk3d_camera_repeat.token == frame &&
                        tk3d_camera_repeat.tail == (frame < 15U ?
                            (frame - 5U) * 80U : frame == 15U ? 16U : 96U));
                    assert(tk3d_camera_submit_repeat(dma, &repeat_memory) == 0);
                    assert(tk3d_camera_repeat.phase == TK3D_CAMERA_REPEAT_COMPLETE &&
                        tk3d_camera_repeat.csb_head == (frame * 2U - 1U) % 12U &&
                        dma_pointer(0x40000000ULL + tk3d_camera_replay6.completion)[0] == frame);
                }
                assert(tk3d_camera_replay6.ring_words[0] != 0x7A000004U &&
                    tk3d_camera_replay6.ring_words[4] == 0x7A000004U);
                memcpy(repeat_state, &tk3d_camera_repeat, sizeof(repeat_state));
                {
                    volatile uint32_t *hwsp =
                        dma_pointer(ggtt_address(regs[0x2080 / 4]));
                    hwsp[I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4 + 8U] ^= 1U;
                    previous_writes = writes;
                    assert(tk3d_camera_rearm_after_six(dma, &repeat_memory,
                        tk3d_camera_frame1, 6U) != 0);
                    assert(tk3d_camera_repeat.phase == TK3D_CAMERA_REPEAT_FAILED &&
                        writes == previous_writes && submits == 16U);
                    hwsp[I915_GPU_ENGINE_CSB_STATUS_OFFSET / 4 + 8U] ^= 1U;
                }
                memcpy(&tk3d_camera_repeat, repeat_state, sizeof(repeat_state));
                tk3d_camera_repeat.token = UINT32_MAX;
                previous_writes = writes;
                assert(tk3d_camera_rearm_after_six(dma, &repeat_memory,
                    tk3d_camera_frame1, 6U) != 0);
                assert(tk3d_camera_repeat.phase == TK3D_CAMERA_REPEAT_FAILED &&
                    writes == previous_writes && submits == 16U);
                memcpy(&tk3d_camera_repeat, repeat_state, sizeof(repeat_state));
                assert(tk3d_camera_rearm_after_six(dma, &repeat_memory,
                    tk3d_camera_frame1, 6U) == 0);
                submit7_fault = 2U;
                assert(tk3d_camera_submit_repeat(dma, &repeat_memory) != 0);
                assert(tk3d_camera_repeat.phase == TK3D_CAMERA_REPEAT_FAILED &&
                    submits == 17U && hdmi_vblanks == 9U);
                previous_writes = writes;
                assert(tk3d_camera_rearm_after_six(dma, &repeat_memory,
                    tk3d_camera_frame1, 6U) != 0 && writes == previous_writes);
            }
            }
#else
            assert(result == 0 && !errors && submits == 6U &&
                compared == 262144U && covered == 65536U && !mismatches &&
                captured_vertices == 18U && capture_bytes == 576U && !capture_guards &&
                camera_boundary_status_reads == 10U && camera_boundary_waits == 5U &&
                camera_reuse_ready == 5U &&
                camera_lrc_traces == (GPU_TEST_3D_RCS_CAMERA_REARM_PROBE ? 8U : 6U) &&
                tk3d_camera_csb.frame == 6U && tk3d_camera_csb.head == 11U &&
                tk3d_camera_csb.ports.schedule_out_count == 2U &&
                tk3d_camera_csb.replay_ports.schedule_out_count == 1U &&
                tk3d_camera_csb.replay4_ports.schedule_out_count == 1U &&
                tk3d_camera_csb.replay5_ports.schedule_out_count == 1U &&
                tk3d_camera_csb.replay6_ports.schedule_out_count == 1U &&
                hdmi_vblanks == 7U && hdmi_held == 6U && clear_delays == 6U &&
                clear_presents == 1U && clear_passes == 1U);
#if GPU_TEST_3D_RCS_CAMERA_REARM_PROBE
            {
                uint32_t page, word;
                volatile uint32_t *lrc = dma_pointer(0x40000000ULL +
                    tk3d_camera_replay6.context_offset + 4096U);
                volatile uint32_t *completion = dma_pointer(0x40000000ULL +
                    tk3d_camera_replay6.completion);
                volatile uint32_t *ring = dma_pointer(0x40000000ULL +
                    tk3d_camera_replay6.ring_offset);
                assert(tk3d_camera_repeat.phase == TK3D_CAMERA_REPEAT_PREPARED &&
                    tk3d_camera_repeat.token == 7U && tk3d_camera_repeat.tail == 160U &&
                    tk3d_camera_repeat.csb_head == 11U);
                assert(lrc[5] == 80U && lrc[7] == 160U);
                assert(completion[0] == 0U && completion[1] == 0U);
                assert(ring[20] == 0x7a000004U && ring[38] == 7U);
                for (word = 0U; word < 1024U; word++)
                    assert(completion[word] == 0U);
                assert(!memcmp((const void *)dma_pointer(0x40000000ULL +
                    tk3d_camera_replay6.batch), tk3d_camera_replay6.batch_words, 4096U));
                assert(!memcmp((const void *)dma_pointer(0x40000000ULL +
                    tk3d_camera_replay6.vertex), tk3d_camera_replay6.vertex_words, 4096U));
                assert(!memcmp((const void *)dma_pointer(0x40000000ULL +
                    tk3d_camera_replay6.capture), tk3d_camera_replay6.capture_words, 4096U));
                assert(!memcmp((const void *)ring, tk3d_camera_replay6.ring_words,
                    sizeof(tk3d_camera_replay6.ring_words)));
                for (page = 0U; page < 256U; page++) {
                    volatile uint32_t *depth = dma_pointer(0x40000000ULL +
                        tk3d_camera_replay6_page(page));
                    for (word = 0U; word < 1024U; word++)
                        assert(depth[word] == TK3D_DEPTH_CLEAR);
                }
                assert(tk3d_camera_replay6.batch_words[
                    tk3d_triangle.batch.dword_count + 11U +
                    tk3d_triangle_streamout_insert_dwords(3U) - 3U] == 7U);
            }
#endif
#endif
#else
            assert(result == 0 && !errors && submits == 5U &&
                compared == 262144U && covered == 65536U && !mismatches &&
                captured_vertices == 18U && capture_bytes == 576U && !capture_guards &&
                camera_boundary_status_reads == 8U && camera_boundary_waits == 4U &&
                camera_reuse_ready == 4U && camera_lrc_traces == 5U &&
                tk3d_camera_csb.frame == 5U && tk3d_camera_csb.head == 9U &&
                tk3d_camera_csb.ports.schedule_out_count == 2U &&
                tk3d_camera_csb.replay_ports.schedule_out_count == 1U &&
                tk3d_camera_csb.replay4_ports.schedule_out_count == 1U &&
                tk3d_camera_csb.replay5_ports.schedule_out_count == 1U &&
                hdmi_vblanks == 6U && hdmi_held == 5U && clear_delays == 5U &&
                clear_presents == 1U && clear_passes == 1U);
#endif
#else
            assert(result == 0 && !errors && submits == 4U &&
                compared == 262144U && covered == 65536U && !mismatches &&
                captured_vertices == 18U && capture_bytes == 576U && !capture_guards &&
                camera_boundary_status_reads == 6U && camera_boundary_waits == 3U &&
                camera_reuse_ready == 3U && camera_lrc_traces == 4U &&
                tk3d_camera_csb.frame == 4U && tk3d_camera_csb.head == 7U &&
                tk3d_camera_csb.ports.schedule_out_count == 2U &&
                tk3d_camera_csb.replay_ports.schedule_out_count == 1U &&
                tk3d_camera_csb.replay4_ports.schedule_out_count == 1U &&
                hdmi_vblanks == 5U && hdmi_held == 4U && clear_delays == 4U &&
                clear_presents == 1U && clear_passes == 1U);
#endif
#else
            assert(result == 0 && !errors && submits == 3U &&
                compared == 262144U && covered == 65536U && !mismatches &&
                captured_vertices == 18U && capture_bytes == 576U && !capture_guards &&
                camera_boundary_status_reads == 4U && camera_boundary_waits == 2U &&
                camera_reuse_ready == 2U && camera_lrc_traces == 3U &&
                tk3d_camera_csb.frame == 3U &&
                tk3d_camera_csb.ports.schedule_out_count == 2U &&
                tk3d_camera_csb.replay_ports.schedule_out_count == 1U &&
                hdmi_vblanks == 4U && hdmi_held == 3U && clear_delays == 3U &&
                clear_presents == 1U && clear_passes == 1U);
#endif
        }
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
        else if (scenario >= 362) {
            assert(result != 0 && errors > 0U && !clear_presents && !clear_passes);
            assert(submits == (scenario <= 375 || scenario >= 383 ? 5U : 6U));
            assert(hdmi_held == 5U && hdmi_vblanks == 5U);
        }
#endif
        else if (scenario >= 340) {
            assert(result != 0 && errors > 0U && !clear_presents && !clear_passes);
            assert(submits == (scenario <= 353 || scenario == 361 ? 4U : 5U));
            assert(hdmi_held == 4U && hdmi_vblanks == 4U);
        }
#endif
        else if (scenario >= 320) {
            assert(result != 0 && errors > 0U && !clear_presents && !clear_passes);
            assert(submits == (scenario <= 330 || scenario == 336 || scenario == 337 ? 3U : 4U));
            assert(hdmi_held == 3U && hdmi_vblanks == 3U);
        }
#endif
        else {
            assert(result != 0 && errors > 0U && !clear_presents && !clear_passes);
            assert(submits == (scenario <= 309 || scenario >= 316 ? 2U : 3U));
            assert(hdmi_held == 2U && hdmi_vblanks == 2U);
        }
    } else
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS
    if (scenario >= 186 && scenario <= 188) {
        assert(result != 0 && errors > 0 && submits == 1 && retained == 1);
        assert(compared == 262144 &&
            covered == (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT ? 49152U :
                GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW ? 48924U : 48797U) && !mismatches &&
            captured_vertices == 54 && capture_bytes == 1728 && !capture_guards);
        assert(hdmi_starts == 1 && hdmi_held == 1 && !clear_presents && !clear_passes);
        assert(playback_delays == (scenario == 186 ? 2U : 1U));
        assert(playback_presents == 1U);
        assert(hdmi_vblanks == (scenario == 187 ? 1U : 2U));
    } else
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_CSB
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_LRC_TRACE
    if (scenario >= 222 && scenario <= 225) {
        assert(result == I915_GPU_ENGINE_ERR_STATE && errors > 0 &&
            retained == 1U && submits == (scenario == 225 ? 1U : 2U) &&
            camera_lrc_traces == (scenario == 225 ? 0U : 1U));
        assert(hdmi_starts == (scenario == 225 ? 0U : 1U) &&
            hdmi_held == (scenario == 225 ? 0U : 1U) && !clear_presents && !clear_passes);
        assert(tk3d_camera_csb.frame == (scenario == 225 ? 1U : 2U));
    } else
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT
    if (scenario >= 219 && scenario <= 221) {
        assert(result == I915_GPU_ENGINE_ERR_TIMEOUT && errors > 0 &&
            retained == 1U && submits == 2U);
        assert(hdmi_starts == 1U && hdmi_held == 1U && !clear_presents && !clear_passes);
        assert(tk3d_camera_csb.frame == 1U &&
            tk3d_camera_csb.ports.pending_count == 1U);
        assert(camera_timeout_fields == (scenario == 219 ? 15U :
            scenario == 220 ? 31U : 63U));
    } else
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY
    if (scenario >= 199 && scenario <= (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW ? 218 :
            GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_ISOLATION ? 216 : 208)) {
        assert(result != 0 && errors > 0 && retained == 1 && submits == 1U);
        assert(hdmi_starts == 1U && hdmi_held == 1U && !clear_presents && !clear_passes);
        assert(tk3d_camera_csb.frame == 1U && !tk3d_camera_csb.requests[1].generation);
    } else
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BIND
    if (scenario >= 195 && scenario <= 198) {
        assert(result != 0 && errors > 0 && retained == 1);
        assert(submits == (scenario == 198 ? 2U : 1U));
        assert(hdmi_starts == (scenario == 198 ? 1U : 0U));
        assert(hdmi_held == (scenario == 198 ? 1U : 0U));
        assert(tk3d_camera_csb.frame == (scenario == 198 ? 1U : 0U));
        assert(!clear_presents && !clear_passes);
    } else
#endif
    if (scenario >= 190 && scenario <= 194) {
        assert(result != 0 && errors > 0 && retained == 1 &&
            submits == (scenario == 194 ? 0 : scenario == 190 ? 1 : 2));
        assert(hdmi_starts == (scenario == 190 || scenario == 194 ? 0U : 1U));
        assert(hdmi_held == (scenario == 190 || scenario == 194 ? 0U : 1U));
        assert(!clear_presents && !clear_passes);
        assert(tk3d_camera_csb.initialized == (scenario != 194));
        if (scenario != 194)
            assert(tk3d_camera_csb.frame == (scenario == 190 ? 0U : 1U));
    } else
#endif
#if GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES
    if (scenario == 184 || scenario == 186 || scenario == 187 ||
        (GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES && (scenario == 188 || scenario == 189))) {
        assert(submits == ((scenario == 187 || scenario == 188) ? 1 : 2) && retained == 1);
                #if GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES
                        assert(compared == 262144 &&
                            covered == (GPU_TEST_3D_RCS_CAMERA_MESH_DOLLY && submits == 2 ? 16384U :
                                GPU_TEST_3D_RCS_CAMERA_MESH_YAW && submits == 2 ? 62821U : 65536U) &&
                            captured_vertices == 18 &&
                            capture_bytes == 576 && !capture_guards && counter_after == 6);
                #else
        assert(compared == 262144 && covered == 68800 && captured_vertices == 36 &&
            capture_bytes == 1152 && !capture_guards && counter_after == 6);
                #endif
        assert(result == (scenario == 184 ? 0 : scenario == 186 ?
            I915_TKERNEL_3D_ERR_MISMATCH : scenario == 187 ?
            (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY ?
                I915_GPU_ENGINE_ERR_STATE : I915_GPU_ENGINE_ERR_TIMEOUT) :
            I915_GPU_ENGINE_ERR_OS));
        assert(mismatches == (scenario == 186 ? 1 : 0));
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_CSB
        if (scenario == 184 || scenario == 189)
            assert(tk3d_camera_csb.frame == 2U &&
                tk3d_camera_csb.ports.schedule_out_count == 2U);
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY
        if (scenario == 184)
            assert(camera_boundary_status_reads == 2U && camera_boundary_waits == 1U);
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW
        if (scenario == 184) {
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_LRC_TRACE
            assert(camera_lrc_traces == 2U);
#endif
            uint64_t va = (uint64_t)tk3d_triangle.completion.completion_address + 4096U;
            uint32_t page;
            for (page = 0U; page < TK3D_TARGET_BYTES / 4096U; page++) {
                uint64_t address = va + (uint64_t)page * 4096U;
                uint32_t table = 3U + (uint32_t)((address -
                    tk3d_frame2.request.virtual_base) >> 21);
                uint32_t index = (uint32_t)((address >> 12) & 511U);
                uint64_t flags = 3ULL | ((uint64_t)tk3d_frame2.request.pat_index << 3);
                uint32_t target_offset =
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT && \
    !GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE
                    tk3d_frame2.offsets[22];
#else
                    tk3d_frame2.original[22];
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT
                assert(tk3d_frame2.offsets[22] != tk3d_frame2.original[22]);
#endif
                assert(tk3d_camera_shadow_image.tables[table][index] ==
                    ((0x40000000ULL + target_offset + page * 4096U) | flags));
                assert(tk3d_frame2.ppgtt.tables[table][index] ==
                    ((0x40000000ULL + tk3d_frame2.offsets[22] + page * 4096U) | flags));
            }
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE
            {
                uint32_t *unused_target = dma_pointer(0x40000000ULL + tk3d_frame2.offsets[22]);
                assert(camera_reuse_ready == 1U);
                for (page = 0U; page < TK3D_TARGET_BYTES / 4U; page++)
                    assert(unused_target[page] == I915_TKERNEL_3D_TEST_BACKGROUND);
            }
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_UPLOAD
            for (page = 0U; page < I915_GPU_ENGINE_PPGTT_TABLES; page++) {
                uint32_t word;
                uint32_t offset = tk3d_camera_shadow_table_offsets[page];
                uint32_t *uploaded = dma_pointer(0x40000000ULL + offset);
                uint32_t *original = dma_pointer(0x40000000ULL +
                    tk3d_frame2.offsets[27U + page]);
                uint32_t *lrc = dma_pointer(0x40000000ULL +
                    tk3d_frame2.offsets[2]);
                assert(offset >= tk3d_frame2.offsets[0] +
                    TK3D_FRAME2_PAGES * 4096U);
                assert(tk3d_camera_shadow_request.table_physical[page] ==
                    0x40000000ULL + offset);
                assert(tk3d_camera_shadow_request.table_physical[page] !=
                    tk3d_frame2.request.table_physical[page]);
                for (word = 0U; word < 1024U; word++) {
                    uint64_t pte = tk3d_camera_shadow_image.tables[page][word / 2U];
                    assert(uploaded[word] == (uint32_t)(pte >> (32U * (word & 1U))));
                    pte = tk3d_frame2.ppgtt.tables[page][word / 2U];
                    assert(original[word] == (uint32_t)(pte >> (32U * (word & 1U))));
                }
                assert(lrc[49] ==
                    (uint32_t)(tk3d_frame2.request.table_physical[0] >> 32));
                assert(lrc[51] == (uint32_t)tk3d_frame2.request.table_physical[0]);
            }
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT
            {
                uint32_t word;
                uint32_t *active_lrc = dma_pointer(0x40000000ULL +
                    tk3d_frame2.offsets[2]);
                uint32_t *shadow_lrc = dma_pointer(0x40000000ULL +
                    tk3d_camera_shadow_lrc_offset);
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT
                assert(tk3d_camera_shadow_context_offset ==
                    tk3d_camera_shadow_table_offsets[
                        I915_GPU_ENGINE_PPGTT_TABLES - 1U] + 4096U);
                assert(tk3d_camera_shadow_lrc_offset ==
                    tk3d_camera_shadow_context_offset + 4096U);
                assert(tk3d_frame2.context_offset ==
                    tk3d_camera_shadow_context_offset);
                assert(tk3d_frame2.descriptor ==
                    ((0x02000000ULL + tk3d_frame2.context_offset) |
                        0x119ULL | (2ULL << 37)));
                {
                    uint32_t word;
                    uint32_t *active_header = dma_pointer(0x40000000ULL +
                        tk3d_frame2.offsets[1]);
                    uint32_t *candidate_header = dma_pointer(0x40000000ULL +
                        tk3d_camera_shadow_context_offset);
                    for (word = 0U; word < 1024U; word++)
                        assert(candidate_header[word] == active_header[word]);
                }
#else
                assert(tk3d_camera_shadow_lrc_offset ==
                    tk3d_camera_shadow_table_offsets[
                        I915_GPU_ENGINE_PPGTT_TABLES - 1U] + 4096U);
#endif
                assert(tk3d_camera_shadow_request.table_physical[0] !=
                    tk3d_frame2.request.table_physical[0]);
                for (word = 0U; word < 1024U; word++) {
                    uint32_t expected = active_lrc[word];
                    if (word == 49U)
                        expected = (uint32_t)(
                            tk3d_camera_shadow_request.table_physical[0] >> 32);
                    else if (word == 51U)
                        expected = (uint32_t)
                            tk3d_camera_shadow_request.table_physical[0];
                    assert(shadow_lrc[word] == expected);
                }
                assert(active_lrc[49] ==
                    (uint32_t)(tk3d_frame2.request.table_physical[0] >> 32));
                assert(active_lrc[51] ==
                    (uint32_t)tk3d_frame2.request.table_physical[0]);
            }
#endif
#endif
        }
#endif
        assert(hdmi_starts == 1 &&
            hdmi_vblanks == ((scenario == 184 || scenario == 189) ?
                (GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES ? 3U : 2U) : 1U) &&
            hdmi_held == ((scenario == 184 || scenario == 189) ? 2U : 1U) &&
            clear_delays == ((scenario == 184 || scenario == 189) &&
                GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES ? 2U : 1U));
    } else
#endif
    if (scenario == 0 || scenario == 49 || scenario == 55 || scenario == 77 ||""", 1)
            runtime_cases = runtime_cases.replace(
                "if (result == 0)\n        assert(hdmi_starts == 1 && hdmi_vblanks == 1 && hdmi_held == 1);",
                "if (result == 0 && !GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES)\n"
                "        assert(hdmi_starts == 1 && hdmi_vblanks == "
                "(GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS ? 4U : GPU_TEST_3D_RCS_CAMERA_MESH_DEMO ? 2U : 1U) && hdmi_held == 1);", 1)
            runtime_cases = runtime_cases.replace(
                "    assert(munmap(dma, 0x800000) == 0);",
                "#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE\n"
                "    if (scenario == 199 || scenario == 211 || scenario == 217 ||\n"
                "        scenario == 218 || scenario == 225)\n"
                "        assert(camera_reuse_ready == 0U && submits == 1U);\n"
                "#endif\n"
                "#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BIND && !GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE\n"
                "    if (scenario == 184) check_camera_bind_guards(dma);\n"
                "#endif\n"
                "#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE && !GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE\n"
                "    if (scenario == 184) check_camera_replay_csb(dma);\n"
                "#endif\n"
                "#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY && !GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE\n"
                "    if (scenario == 184) check_camera_frame2_boundary(dma);\n"
                "#endif\n"
                "    assert(munmap(dma, 0x800000) == 0);", 1)
            runtime_cases = runtime_cases.replace(
                "    memset(dma, 0xA5, 0x800000);",
                "    memset(dma, 0xA5, 0x800000);\n"
                "#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_ISOLATION\n"
                "    setup_camera_isolation_scanout();\n"
                "#endif", 1)
            runtime_cases = runtime_cases.replace(
                "assert(triangle_passes == 1 && compared == 4096 && covered == 1128 && !mismatches);",
                """#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_512
        assert(compared == 262144 && !mismatches);
        assert(covered == (scenario == 184 ?
            (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT ? 49152U : GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW ? 48924U : GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS ? 48797U : GPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID ? 65536U : GPU_TEST_3D_RCS_CAMERA_MESH_DEMO ? 31737U : GPU_TEST_3D_RCS_RUNTIME_MESH_CLIP ? 7168U : GPU_TEST_3D_RCS_RUNTIME_MESH ? 65536U :
             GPU_TEST_3D_RCS_RUNTIME_CUBE_PERSPECTIVE ? 31920U :
             GPU_TEST_3D_RCS_RUNTIME_CUBE_ROTATE ? 85356U : 68800U) :
            scenario == 81 ? 35532U : scenario == 82 ? 17766U :
            scenario == 83 ? 52560U : 71253U));
#elif GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API
        assert(!triangle_passes && compared == 4096 &&
            covered == (scenario == 78 ? 1176U : 1128U) && !mismatches);
#else
        assert(triangle_passes == 1 && compared == 4096 && covered == 1128 && !mismatches);
#endif""",
                1)
            runtime_cases = runtime_cases.replace(
                "(scenario == 78 ? 1176U : 1128U)",
                "(scenario == 184 ? (GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT ? 98304U : GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW ? 97848U : GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS ? 97594U : GPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID ? 131072U : GPU_TEST_3D_RCS_CAMERA_MESH_DEMO ? 31737U : GPU_TEST_3D_RCS_RUNTIME_MESH_CLIP ? 7168U : GPU_TEST_3D_RCS_RUNTIME_MESH ? 131072U : "
                "GPU_TEST_3D_RCS_RUNTIME_CUBE_PERSPECTIVE ? 36960U : "
                "GPU_TEST_3D_RCS_RUNTIME_CUBE_ROTATE ? 170712U : 137600U) : scenario == 83 ? 65280U : "
                "scenario == 81 || scenario == 82 ? 35532U : "
                "GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_512 ? 71253U : "
                "scenario == 78 ? 1176U : 1128U)")
            runtime_cases = runtime_cases.replace(
                "(scenario == 49 ? 1U : 3U)",
                "(scenario == 49 ? 1U : scenario == 184 ? SHAPE_VERTICES : "
                "scenario >= 81 && scenario <= 83 ? 6U : 3U)")
            runtime_cases = runtime_cases.replace(
                "counter_low[2] == 3 &&",
                "counter_low[2] == (scenario == 184 ? SHAPE_VERTICES : "
                "scenario >= 81 && scenario <= 83 ? 6U : 3U) &&")
            runtime_emulator = TRIANGLE_CHECKS
            cfile.write_text(source + "#ifndef COMPILE_I386\n" + runtime_input +
                             "#endif\n" + runtime_emulator +
                             "\n#ifndef COMPILE_I386\n" +
                             runtime_cases + "\n#endif\n")
            for present, hires, two, depth_mode, cube in (
                    (False, False, False, 0, False), (True, False, False, 0, False),
                    (True, True, False, 0, False), (True, True, True, 0, False),
                    (True, True, True, 1, False), (True, True, True, 2, False),
                    (True, True, True, 1, 1), (True, True, True, 1, 2),
                    (True, True, True, 1, 3), (True, True, True, 1, 4),
                    (True, True, True, 1, 5), (True, True, True, 1, 6)):
                runtime_mode = [option for option in runtime_options
                                if option != "-DGPU_TEST_3D_RCS_PRESENT=0"]
                if present:
                    runtime_mode.append("-DGPU_TEST_3D_RCS_PRESENT=1")
                else:
                    runtime_mode.append("-DGPU_TEST_3D_RCS_PRESENT=0")
                if hires:
                    runtime_mode.append("-DGPU_TEST_3D_RCS_RUNTIME_TRIANGLE_512=1")
                if two:
                    runtime_mode.append("-DGPU_TEST_3D_RCS_RUNTIME_TRIANGLE_PAIR=1")
                if depth_mode:
                    runtime_mode.append(f"-DGPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH={depth_mode}")
                if cube in (1, 2, 4, 6):
                    runtime_mode.append("-DGPU_TEST_3D_RCS_RUNTIME_CUBE=1")
                if cube == 6:
                    runtime_mode.append("-DGPU_TEST_3D_RCS_RUNTIME_CUBE_PERSPECTIVE=1")
                if cube == 2:
                    runtime_mode.append("-DGPU_TEST_3D_RCS_RUNTIME_CUBE_ROTATE=1")
                if cube in (3, 5):
                    runtime_mode.append("-DGPU_TEST_3D_RCS_RUNTIME_MESH=1")
                if cube == 5:
                    runtime_mode.append("-DGPU_TEST_3D_RCS_RUNTIME_MESH_CLIP=1")
                if cube == 4:
                    runtime_mode.append("-DGPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES=1")
                subprocess.run(["cc", *runtime_mode, str(cfile),
                                "-Wl,--gc-sections", "-o", str(binary)], check=True)
                scenarios = ((184, 185, 186, 187) if cube == 4 else (184, 185) if cube else (79, 83, 183) if depth_mode == 1 else (79, 83) if depth_mode
                             else (79, 81, 82) if two else (79, 80) if hires else
                             (0, 77, 78, 79, 47))
                for scenario in scenarios:
                    with self.subTest(present=present, hires=hires, two=two,
                                      cube=cube, runtime_api_scenario=scenario):
                        subprocess.run([str(binary), str(scenario)],
                                       check=True, timeout=10)
                subprocess.run(["cc", *runtime_mode, "-m32", "-ffreestanding",
                                "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                                "-c", str(cfile),
                                "-o", str(path / f"runtime-{present}.o")], check=True)
            camera_mode = [option for option in runtime_options
                           if not option.startswith("-DGPU_TEST_3D_")]
            camera_mode.append("-DGPU_TEST_3D_RCS_CAMERA_MESH_DEMO=1")
            subprocess.run(["cc", *camera_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, 185):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=10)
            subprocess.run(["cc", *camera_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "camera.o")], check=True)
            pyramid_mode = [option for option in camera_mode
                            if option != "-DGPU_TEST_3D_RCS_CAMERA_MESH_DEMO=1"]
            pyramid_mode.append("-DGPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID=1")
            subprocess.run(["cc", *pyramid_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, 185):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=10)
            subprocess.run(["cc", *pyramid_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "pyramid.o")], check=True)
            frames_mode = [option for option in pyramid_mode
                           if option != "-DGPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID=1"]
            frames_mode.append("-DGPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1")
            subprocess.run(["cc", *frames_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, 185, 186, 187, 188, 189):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *frames_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "camera-frames.o")], check=True)
            view_frames_mode = [option for option in frames_mode
                                if option != "-DGPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1"]
            view_frames_mode.append("-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES=1")
            subprocess.run(["cc", *view_frames_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, 185, 186, 187, 188, 189):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *view_frames_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "camera-view-frames.o")], check=True)
            view_csb_mode = [option for option in frames_mode
                             if option != "-DGPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1"]
            view_csb_mode.append("-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_CSB=1")
            subprocess.run(["cc", *view_csb_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, 185, 186, 187, 188, 189, 190, 191, 192, 193, 194):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *view_csb_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "camera-view-csb.o")], check=True)
            view_bind_mode = [option for option in frames_mode
                              if option != "-DGPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1"]
            view_bind_mode.append("-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BIND=1")
            subprocess.run(["cc", *view_bind_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, 185, 186, 187, 188, 189, 190, 191, 192, 193, 194,
                             195, 196, 197, 198):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *view_bind_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "camera-view-bind.o")], check=True)
            view_boundary_mode = [option for option in frames_mode
                                  if option != "-DGPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1"]
            view_boundary_mode.append("-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY=1")
            subprocess.run(["cc", *view_boundary_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in range(184, 209):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *view_boundary_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "camera-view-boundary.o")], check=True)
            view_isolation_mode = [option for option in frames_mode
                                   if option != "-DGPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1"]
            view_isolation_mode.append("-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_ISOLATION=1")
            subprocess.run(["cc", *view_isolation_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in range(184, 217):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *view_isolation_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "camera-view-isolation.o")], check=True)
            view_shadow_mode = [option for option in frames_mode
                                if option != "-DGPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1"]
            view_shadow_mode.append("-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW=1")
            subprocess.run(["cc", *view_shadow_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, 199, 209, 211, 213, 215, 217, 218):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *view_shadow_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "camera-view-shadow.o")], check=True)
            view_shadow_upload_mode = [option for option in frames_mode
                                       if option != "-DGPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1"]
            view_shadow_upload_mode.append(
                "-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_UPLOAD=1")
            subprocess.run(["cc", *view_shadow_upload_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, 199, 209, 211, 215, 217, 218):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *view_shadow_upload_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "camera-view-shadow-upload.o")],
                           check=True)
            view_shadow_context_mode = [option for option in frames_mode
                                        if option != "-DGPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1"]
            view_shadow_context_mode.append(
                "-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT=1")
            subprocess.run(["cc", *view_shadow_context_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, 199, 209, 211, 213, 215, 217, 218):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *view_shadow_context_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "camera-view-shadow-context.o")],
                           check=True)
            view_shadow_context_submit_mode = [option for option in frames_mode
                                               if option != "-DGPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1"]
            view_shadow_context_submit_mode.append(
                "-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT=1")
            subprocess.run(["cc", *view_shadow_context_submit_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, 199, 209, 211, 213, 215, 217, 218, 219, 220, 221):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *view_shadow_context_submit_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o",
                            str(path / "camera-view-shadow-context-submit.o")], check=True)
            view_shadow_lrc_trace_mode = [option for option in frames_mode
                                          if option != "-DGPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1"]
            view_shadow_lrc_trace_mode.append(
                "-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_LRC_TRACE=1")
            subprocess.run(["cc", *view_shadow_lrc_trace_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, 192, 219, 220, 221, 222, 223, 224, 225):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *view_shadow_lrc_trace_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o",
                            str(path / "camera-view-shadow-lrc-trace.o")], check=True)
            view_target_reuse_mode = [option for option in frames_mode
                                      if option != "-DGPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1"]
            view_target_reuse_mode.append(
                "-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE=1")
            subprocess.run(["cc", *view_target_reuse_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, 186, 192, 199, 211, 217, 218, 222, 225):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *view_target_reuse_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o",
                            str(path / "camera-view-target-reuse.o")], check=True)
            view_target_reuse_three_mode = [
                "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                "-ffunction-sections", "-fdata-sections", "-I", str(ROOT),
                "-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE=1"]
            subprocess.run(["cc", *view_target_reuse_three_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, *range(300, 320)):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *view_target_reuse_three_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o",
                            str(path / "camera-view-target-reuse-three.o")], check=True)
            view_target_reuse_four_mode = [
                option.replace("TARGET_REUSE_THREE=1", "TARGET_REUSE_FOUR=1")
                for option in view_target_reuse_three_mode]
            subprocess.run(["cc", *view_target_reuse_four_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, *range(320, 340)):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *view_target_reuse_four_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o",
                            str(path / "camera-view-target-reuse-four.o")], check=True)
            view_target_reuse_five_mode = [
                option.replace("TARGET_REUSE_THREE=1", "TARGET_REUSE_FIVE=1")
                for option in view_target_reuse_three_mode]
            subprocess.run(["cc", *view_target_reuse_five_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, *range(340, 362)):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *view_target_reuse_five_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o",
                            str(path / "camera-view-target-reuse-five.o")], check=True)
            view_target_reuse_six_mode = [
                option.replace("TARGET_REUSE_THREE=1", "TARGET_REUSE_SIX=1")
                for option in view_target_reuse_three_mode]
            subprocess.run(["cc", *view_target_reuse_six_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, *range(362, 387)):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *view_target_reuse_six_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o",
                            str(path / "camera-view-target-reuse-six.o")], check=True)
            full_ring_mode = view_target_reuse_six_mode + [
                "-DGPU_TEST_3D_RCS_CAMERA_FULL_RING=1"]
            subprocess.run(["cc", *full_ring_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, 365, 373, 383, 386):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *full_ring_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o",
                            str(path / "camera-full-ring.o")], check=True)
            rearm_probe_mode = full_ring_mode + [
                "-DGPU_TEST_3D_RCS_CAMERA_REARM_PROBE=1"]
            subprocess.run(["cc", *rearm_probe_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, 365, 373, 383, 386):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *rearm_probe_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o",
                            str(path / "camera-rearm-probe.o")], check=True)
            submit7_mode = rearm_probe_mode + [
                "-DGPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE=1"]
            subprocess.run(["cc", *submit7_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            subprocess.run([str(binary), "184"], check=True, timeout=15)
            for fault in range(1, 8):
                environment = os.environ.copy()
                environment["TK3D_TEST_SUBMIT7_FAULT"] = str(fault)
                subprocess.run([str(binary), "184"], check=True, timeout=15,
                               env=environment)
            subprocess.run(["cc", *submit7_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o",
                            str(path / "camera-submit7-probe.o")], check=True)
            rotation_mode = [option for option in frames_mode
                             if option != "-DGPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1"]
            rotation_mode.append("-DGPU_TEST_3D_RCS_CAMERA_MESH_ROTATION=1")
            subprocess.run(["cc", *rotation_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, 185, 186, 187, 188, 189):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *rotation_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "camera-rotation.o")], check=True)
            dolly_mode = [option for option in frames_mode
                          if option != "-DGPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1"]
            dolly_mode.append("-DGPU_TEST_3D_RCS_CAMERA_MESH_DOLLY=1")
            subprocess.run(["cc", *dolly_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, 185, 186, 187, 188, 189):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *dolly_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "camera-dolly.o")], check=True)
            yaw_mode = [option for option in frames_mode
                        if option != "-DGPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1"]
            yaw_mode.append("-DGPU_TEST_3D_RCS_CAMERA_MESH_YAW=1")
            subprocess.run(["cc", *yaw_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, 185, 186, 187, 188, 189):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *yaw_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "camera-yaw.o")], check=True)
            atlas_mode = [option for option in camera_mode
                          if option != "-DGPU_TEST_3D_RCS_CAMERA_MESH_DEMO=1"]
            atlas_mode.append("-DGPU_TEST_3D_RCS_CAMERA_MESH_ATLAS=1")
            subprocess.run(["cc", *atlas_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, 185, 186, 187, 188):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *atlas_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "camera-atlas.o")], check=True)
            model_view_mode = [option for option in camera_mode
                               if option != "-DGPU_TEST_3D_RCS_CAMERA_MESH_DEMO=1"]
            model_view_mode.append("-DGPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW=1")
            subprocess.run(["cc", *model_view_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, 185, 186, 187, 188):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *model_view_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "camera-model-view.o")], check=True)
            view_shift_mode = [option for option in camera_mode
                               if option != "-DGPU_TEST_3D_RCS_CAMERA_MESH_DEMO=1"]
            view_shift_mode.append("-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT=1")
            subprocess.run(["cc", *view_shift_mode, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            for scenario in (184, 185, 186, 187, 188):
                subprocess.run([str(binary), str(scenario)], check=True, timeout=15)
            subprocess.run(["cc", *view_shift_mode, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile), "-o", str(path / "camera-view-shift.o")], check=True)

    def test_vary_w_bgra8_pixel_oracle(self):
        from fractions import Fraction

        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        round_function = source.index("static uint32_t tk3d_round_unorm8")
        start = source.rfind(
            "#if defined(GPU_TEST_3D_RCS_TRIANGLE_COLOR) && "
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR", 0, round_function)
        end = source.index(
            "\n\n#if defined(GPU_TEST_3D_RCS_TRIANGLE_COLOR_SHIFT_X)", start)
        main = r'''
int main(void) {
    uint32_t x, y;
    for (y = 0; y < 64; y++)
        for (x = 0; x < 64; x++)
            printf("%08X\n", tk3d_vertex_color_test_pixel(x, y));
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-vary-w-bgra8-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "oracle.c", path / "oracle"
            cfile.write_text('#include <stdio.h>\n#include "i915_tkernel_3d_lib.h"\n' +
                             source[start:end] + main)
            base = ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                    "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=1", "-I", str(ROOT)]
            images = {}
            for varying_w, noperspective in ((False, False), (True, False),
                                              (True, True)):
                mode = base[:]
                if varying_w:
                    mode.append("-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=1")
                if noperspective:
                    mode.append("-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1")
                subprocess.run([*mode, str(cfile), "-o", str(binary)], check=True)
                lines = subprocess.check_output(
                    [str(binary)], text=True, timeout=30).splitlines()
                self.assertEqual(len(lines), 4096)
                image = [int(value, 16) for value in lines]
                images[(varying_w, noperspective)] = image
                covered = 0
                for index, observed in enumerate(image):
                    x, y = index % 64, index // 64
                    expected = 0xFF101010
                    if x >= 8 and y >= 8 and x + y < 63:
                        lambdas = (Fraction(63 - x - y, 48),
                                   Fraction(2 * x - 15, 96),
                                   Fraction(2 * y - 15, 96))
                        if varying_w and not noperspective:
                            denominator = (lambdas[0] + lambdas[1] / 2 +
                                           lambdas[2] / 4)
                            channels = (lambdas[0] / denominator,
                                        (lambdas[1] / 2) / denominator,
                                        (lambdas[2] / 4) / denominator)
                        else:
                            channels = lambdas
                        red, green, blue = (round(255 * channel)
                                            for channel in channels)
                        expected = 0xFF000000 | red << 16 | green << 8 | blue
                        covered += 1
                    self.assertEqual(observed, expected, (varying_w, noperspective, x, y))
                self.assertEqual(covered, 1128)
        self.assertEqual(images[(False, False)], images[(True, True)])
        boundary_differences = sum(
            images[(True, False)][y * 64 + x] !=
            images[(True, True)][y * 64 + x]
            for x in range(8, 32) for y in [39 - x])
        self.assertEqual(boundary_differences, 24)

    def test_float_red_private_target_and_readback(self):
        from fractions import Fraction
        import struct

        engine = (ROOT / "i915_gpu_engine.c").read_text()
        lifecycle = engine[engine.index("static int gpu_engine_lifecycle_guard("):
                           engine.index("static int gpu_engine_journal_ready(void)")]
        harness = HARNESS.replace(
            "static void gpu_engine_log_hex(const char *s, uint32_t value) {",
            "static void gpu_engine_log_hex(const char *s, uint32_t value) {"
            "\n    observe_float(s, value);").replace(
                "static void gpu_log(const char *s) {",
                "static void gpu_log(const char *s) {\n    observe_message(s);")
        source = ("static void observe_float(const char *, unsigned);\n"
                  "static void observe_message(const char *);\n" +
                  harness + engine_support() + lifecycle +
                  extract_function(engine, "static uint32_t gpu_engine_mocs_offset(") +
                  extract_function(engine, "int i915_gpu_engine_build_csb(") +
                  '\n#include "i915_tkernel_3d_lib.c"\n')
        checks = r'''
#include <stdio.h>
static unsigned boundary_logs, prior_logs, float_passes;
static uint32_t below, equal, above, prior_below, remaining_below, invalid;
static void observe_float(const char *label, unsigned value) {
    if (!strcmp(label, "float-red boundary observed IEEE754")) boundary_logs++;
    if (!strcmp(label, "float-red boundary prior mismatch")) prior_logs += value;
    if (!strcmp(label, "float-red boundary below half")) below = value;
    if (!strcmp(label, "float-red boundary equal half")) equal = value;
    if (!strcmp(label, "float-red boundary above half")) above = value;
    if (!strcmp(label, "float-red prior-14 below half")) prior_below = value;
    if (!strcmp(label, "float-red remaining-10 below half")) remaining_below = value;
    if (!strcmp(label, "float-red invalid covered values")) invalid = value;
}
static void observe_message(const char *message) {
    if (strstr(message, "PASS: GPU R32_FLOAT")) float_passes++;
}
static void dump_float_image(const void *image, unsigned bytes) {
    const unsigned char *data = image;
    unsigned i;
    for (i = 0; i < bytes; i++) printf("%02X", data[i]);
    printf("\n");
}
int main(void) {
    static struct i915_gpu_engine_memory_plan memory;
    static struct i915_gpu_engine_ppgtt_request request;
    static struct i915_gpu_engine_ppgtt_image ppgtt;
    static struct i915_tkernel_3d_rcs_smoke image;
    static struct i915_gpu_engine_ggtt_image ggtt;
    static struct i915_tkernel_3d_rcs_staging staging, baseline;
    static struct i915_tkernel_3d_rcs_graphics_payload graphics;
    static uint32_t batch_copy[1024];
    static unsigned char readback[0x800000] __attribute__((aligned(64)));
    static const uint32_t bad_values[] = {
        0x7FC00001U, 0x7FC00000U, 0x7F800000U, 0xFF800000U,
        0xBF000000U, 0x3F800001U, 0U, 0x3EFFFFFFU, 0x3F000001U
    };
    uint32_t surface, page, word, i, saved, passes;
    uint32_t *target, *scratch;

    assert(tk3d_prepare_rcs_smoke(7, &memory, &request, &ppgtt,
        &image, &ggtt, &staging) == 0);
    baseline = staging;
    memset(&tk3d_triangle, 0, sizeof(tk3d_triangle));
    assert(tk3d_prepare_triangle(7, &memory, &staging) == 0);
    assert(!writes && !submits && !depth && !cpu_flushes);
    assert(tk3d_vertex_color_metadata.profile_version == 3);
#if defined(GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W) && GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W
    assert(tk3d_triangle.vertex.words[0] == 0xBF400000U);
    assert(tk3d_triangle.vertex.words[1] == 0xBF400000U);
    assert(tk3d_triangle.vertex.words[3] == 0x3F800000U);
    assert(tk3d_triangle.vertex.words[8] == 0x3FC00000U);
    assert(tk3d_triangle.vertex.words[9] == 0xBFC00000U);
    assert(tk3d_triangle.vertex.words[11] == 0x40000000U);
    assert(tk3d_triangle.vertex.words[16] == 0xC0400000U);
    assert(tk3d_triangle.vertex.words[17] == 0x40400000U);
    assert(tk3d_triangle.vertex.words[19] == 0x40800000U);
#endif
    assert(tk3d_verify_triangle_interpolation_upload(staging.words[20], 1024) == 0);
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE
    assert(tk3d_triangle.wm.words[1] == (0x44U | 8U << 11));
    assert(tk3d_triangle.clip.words[2] == 0xD4000100U);
    assert(!memcmp(&tk3d_noperspective_color_metadata,
        &tk3d_vertex_color_metadata,
        offsetof(struct i915_tkernel_3d_rcs_shader_metadata, ps_barycentric_interp_modes)));
    assert(tk3d_noperspective_color_metadata.ps_barycentric_interp_modes == 8);
#else
    assert(tk3d_triangle.wm.words[1] == (0x44U | 1U << 11));
    assert(tk3d_triangle.clip.words[2] == 0xD4000000U);
#endif
    memcpy(batch_copy, staging.words[20], sizeof(batch_copy));
    for (i = 0; i < 1024; i++) {
        if (batch_copy[i] == 0x78120002U) batch_copy[i + 2] ^= 1U << 8;
        if (batch_copy[i] == 0x78140000U) batch_copy[i + 1] ^= 1U << 11;
    }
    assert(tk3d_verify_triangle_interpolation_upload(batch_copy, 1024) == -8);
    assert(tk3d_verify_triangle_interpolation_upload(batch_copy, 1023) == -1);
    assert(tk3d_verify_triangle_interpolation_upload(NULL, 1024) == -1);
    memcpy(batch_copy, staging.words[20], sizeof(batch_copy));
    batch_copy[1023] = 0x78120002U;
    assert(tk3d_verify_triangle_interpolation_upload(batch_copy, 1024) == -8);
    assert(tk3d_triangle.binary.vs_bytes == sizeof(tk3d_vertex_color_vs));
    assert(tk3d_triangle.binary.ps_bytes == sizeof(tk3d_vertex_color_ps));
    assert(!memcmp(tk3d_triangle.binary.vs, tk3d_vertex_color_vs,
        sizeof(tk3d_vertex_color_vs)));
    assert(!memcmp(tk3d_triangle.binary.ps, tk3d_vertex_color_ps,
        sizeof(tk3d_vertex_color_ps)));
    surface = tk3d_triangle.layout.surface_state_offset / 4;
    assert(((tk3d_triangle.graphics.words[1][surface] >> 18) & 511) == 216);
    assert(tk3d_triangle.graphics.words[1][surface + 2] == 0x003F003F);
    assert(tk3d_triangle.graphics.words[1][surface + 3] == 255);
    assert(tk3d_triangle.graphics.words[1][surface + 7] ==
        (4U << 25 | 5U << 22 | 6U << 19 | 7U << 16));
    assert(tk3d_triangle.graphics.words[1][surface + 8] ==
        0x02000000U + memory.blocks[5].offset + 4096);
    for (page = 22; page < 26; page++) {
        assert(staging.offsets[page] == baseline.offsets[page]);
        for (word = 0; word < 1024; word++) {
            assert(baseline.words[page][word] == I915_TKERNEL_3D_TEST_BACKGROUND);
            assert(staging.words[page][word] == TK3D_FLOAT_RED_SENTINEL);
        }
    }
    assert(!memcmp(staging.words[21], baseline.words[21], 4096));
    /* Compare the private format patch with the complete prepared payload. */
    baseline = staging;
    for (page = 22; page < 26; page++)
        for (word = 0; word < 1024; word++)
            staging.words[page][word] = I915_TKERNEL_3D_TEST_BACKGROUND;
    graphics = tk3d_triangle.graphics;
    graphics.words[1][surface] =
        (graphics.words[1][surface] & ~(511U << 18)) | 233U << 18;
    assert(tk3d_prepare_float_red_target(&graphics, &staging, surface) == 0);
    assert(!memcmp(&graphics, &tk3d_triangle.graphics, sizeof(graphics)));
    assert(!memcmp(&staging, &baseline, sizeof(staging)));
    assert(tk3d_prepare_float_red_target(NULL, &staging, surface) == -1);
    assert(tk3d_prepare_float_red_target(&graphics, NULL, surface) == -1);
    assert(tk3d_prepare_float_red_target(&graphics, &staging, 1024) == -1);
    graphics.words[1][surface] =
        (graphics.words[1][surface] & ~(511U << 18)) | 233U << 18;
    graphics.words[1][surface + 3] = 511;
    assert(tk3d_prepare_float_red_target(&graphics, &staging, surface) == -1);
    /* Exercise the actual readback entry, including profile-3 VS prerequisite. */
    target = (uint32_t *)(readback + memory.blocks[5].offset + 4096);
    scratch = (uint32_t *)(readback + tk3d_triangle.sync.scratch_offset);
    for (i = 0; i < TK3D_VS_CAPTURE_BYTES / 4; i++)
        scratch[TK3D_VS_CAPTURE_OFFSET / 4 + i] = TK3D_VS_CAPTURE_SENTINEL;
    memcpy(scratch + TK3D_VS_CAPTURE_OFFSET / 4,
        &staging.words[26][(tk3d_triangle.vertex.offset - staging.offsets[26]) / 4], 96);
    scratch[TK3D_VS_CAPTURE_COUNTER / 4] = 96;
    for (i = 0; i < 4096; i++) {
        target[i] = tk3d_float_red_expected(i % 64, i / 64);
        printf("%08X\n", target[i]);
    }
    assert(tk3d_verify_triangle_readback(readback, &memory) == 0);
#if defined(GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W) && GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W && \
    (!defined(GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE) || \
     !GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE)
    assert(boundary_logs == 24 && prior_logs == 14 && float_passes == 1);
    assert(equal == 0 && below == 0 && above == 24 && invalid == 0);
#else
    assert(boundary_logs == 24 && prior_logs == 14 && float_passes == 1);
    assert(equal == 24 && below == 0 && above == 0 && invalid == 0);
#endif
    for (i = 0; i < sizeof(bad_values)/sizeof(bad_values[0]); i++) {
        saved = target[8*64 + 31];
        target[8*64 + 31] = bad_values[i];
        passes = float_passes;
        boundary_logs = prior_logs = 0;
        assert(tk3d_verify_triangle_readback(readback, &memory) == -8);
        assert(boundary_logs == 24 && prior_logs == 14 && float_passes == passes);
        assert(invalid == (bad_values[i] > 0x3F800000U));
        if (bad_values[i] == 0x3EFFFFFFU)
            assert(below == 1 && prior_below == 1 && remaining_below == 0);
        if (bad_values[i] == 0x3F000001U)
#if defined(GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W) && GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W && \
    (!defined(GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE) || \
     !GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE)
            assert(above == 24 && equal == 0);
#else
            assert(above == 1 && equal == 23);
#endif
        target[8*64 + 31] = saved;
    }
    target[9*64 + 30] = 0x3EFFFFFFU;
    assert(tk3d_verify_triangle_readback(readback, &memory) == -8);
    assert(below == 1 && prior_below == 0 && remaining_below == 1);
    target[9*64 + 30] = 0x3F000000U;
    target[0] ^= 1;
    assert(tk3d_verify_triangle_readback(readback, &memory) == -8);
    target[0] ^= 1;
    passes = float_passes;
    scratch[TK3D_VS_CAPTURE_OFFSET / 4] ^= 1;
    assert(tk3d_verify_triangle_readback(readback, &memory) == -8);
    assert(float_passes == passes);
    scratch[TK3D_VS_CAPTURE_OFFSET / 4] ^= 1;
    scratch[TK3D_VS_CAPTURE_COUNTER / 4] = 48;
    assert(tk3d_verify_triangle_readback(readback, &memory) == -8);
    assert(float_passes == passes);
    assert(tk3d_verify_float_red_pixels(NULL, 4096) == -1);
    assert(tk3d_verify_float_red_pixels(target, 4095) == -1);
    assert(!writes && !submits && !depth && !cpu_flushes);
    dump_float_image(&staging, sizeof(staging));
    dump_float_image(&tk3d_triangle.graphics, sizeof(tk3d_triangle.graphics));
    dump_float_image(&tk3d_triangle.request, sizeof(tk3d_triangle.request));
    dump_float_image(&tk3d_triangle.ppgtt, sizeof(tk3d_triangle.ppgtt));
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-float-red-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            original = TRIANGLE_CASES.replace("int main(", "int triangle_main(", 1)
            cfile.write_text(source + TRIANGLE_CHECKS + original + checks)
            options = ["-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                       "-DGPU_TEST_3D_RCS_TRIANGLE=1",
                       "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=1",
                       "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_FLOAT_RED=1",
                       "-ffunction-sections", "-fdata-sections", "-I", str(ROOT)]
            outputs = {}
            for vary_w in (False, True):
                for noperspective in (False, True):
                    mode = options[:]
                    if vary_w:
                        mode += ["-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=1"]
                    if noperspective:
                        mode += ["-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1"]
                    subprocess.run(["cc", *mode, str(cfile), "-Wl,--gc-sections",
                                    "-o", str(binary)], check=True)
                    outputs[(vary_w, noperspective)] = subprocess.check_output(
                        [str(binary)], text=True, timeout=30).splitlines()
        selected = {}
        for vary_w in (False, True):
            perspective = outputs[(vary_w, False)]
            linear = outputs[(vary_w, True)]
            self.assertEqual(len(perspective), 4100)
            self.assertEqual(len(linear), 4100)
            perspective_staging, linear_staging = (
                bytes.fromhex(output[4096]) for output in (perspective, linear))
            differences = [(index, a, b) for index, (a, b) in enumerate(
                zip(perspective_staging, linear_staging)) if a != b]
            self.assertEqual(len(differences), 2)
            wm = [diff for diff in differences
                  if perspective_staging[diff[0] - 5:diff[0] - 1] ==
                  struct.pack("<I", 0x78140000)]
            clip = [diff for diff in differences
                    if perspective_staging[diff[0] - 9:diff[0] - 5] ==
                    struct.pack("<I", 0x78120002)]
            self.assertEqual(len(wm), 1, differences)
            self.assertEqual(len(clip), 1, differences)
            self.assertEqual(wm[0][1:], (0x08, 0x40))
            self.assertEqual(wm[0][0] % 4, 1)
            self.assertEqual(clip[0][1:], (0x00, 0x01))
            self.assertEqual(clip[0][0] % 4, 1)
            for noperspective, lines in ((False, perspective), (True, linear)):
                for index, value in enumerate(lines[:4096]):
                    x, y = index % 64, index // 64
                    expected = 0x7FC00001
                    if x >= 8 and y >= 8 and x + y < 63:
                        lambdas = (Fraction(63 - x - y, 48),
                                   Fraction(2 * x - 15, 96),
                                   Fraction(2 * y - 15, 96))
                        if vary_w and not noperspective:
                            red = lambdas[0] / (lambdas[0] +
                                                lambdas[1] / 2 +
                                                lambdas[2] / 4)
                        else:
                            red = lambdas[0]
                        expected = struct.unpack(
                            "<I", struct.pack("<f", float(red)))[0]
                    self.assertEqual(int(value, 16), expected, (vary_w, noperspective, x, y))
            selected[(vary_w, False)] = int(perspective[8 * 64 + 31], 16)
            selected[(vary_w, True)] = int(linear[8 * 64 + 31], 16)
        self.assertEqual(selected[(False, False)], selected[(False, True)])
        self.assertNotEqual(selected[(True, False)], selected[(True, True)])

    def test_cube_ram_bundle_capture_and_pixels(self):
        engine = (ROOT / "i915_gpu_engine.c").read_text()
        lifecycle = engine[engine.index("static int gpu_engine_lifecycle_guard("):
                           engine.index("static int gpu_engine_journal_ready(void)")]
        source = (HARNESS + engine_support() + lifecycle +
                  extract_function(engine, "static uint32_t gpu_engine_mocs_offset(") +
                  extract_function(engine, "int i915_gpu_engine_build_csb(") +
                  '\n#include "i915_tkernel_3d_lib.c"\n')
        checks = r'''
int main(void) {
    static struct i915_tkernel_3d_rcs_cube_bundle bundle, saved;
    static struct i915_tkernel_3d_rcs_staging baseline;
    static struct i915_gpu_engine_memory_plan memory;
    static struct i915_gpu_engine_ppgtt_request request;
    static struct i915_gpu_engine_ppgtt_image ppgtt;
    static struct i915_tkernel_3d_rcs_smoke image;
    static struct i915_gpu_engine_ggtt_image ggtt;
    static uint32_t pixels[64][68], capture[128], reordered[128];
    struct i915_tkernel_3d_test_result result, result_before;
    assert(i915_tkernel_3d_build_rcs_cube_bundle(7, &bundle) == 0);
    assert(!writes && !submits && !depth && !cpu_flushes);
    assert(bundle.missing_dependencies == 0x3f && !bundle.execution_permitted);
    assert(bundle.capture_offset == 256 && bundle.capture_bytes == 512);
    assert(bundle.capture_counter == 768);
    assert(bundle.staging.words[20][bundle.vertex_buffer_dword + 4] == 288);
    assert(bundle.staging.words[20][bundle.primitive_dword + 2] == 18);
    assert(bundle.staging.words[20][bundle.stream_output_dword + 4] == 127);
    assert(bundle.staging.words[20][bundle.stream_output_dword + 5] ==
        0x02000000U + bundle.graphics.offsets[3] + 768);
    assert(!memcmp(&bundle.staging.words[26][bundle.cube.vertex_page_offset / 4],
        bundle.cube.vertices, 288));
    assert(i915_tkernel_3d_verify_rcs_cube_bundle(7, &bundle) == 0);
    saved = bundle;
    const unsigned offsets[] = {
        offsetof(struct i915_tkernel_3d_rcs_cube_bundle, staging.words) +
            (20*1024 + bundle.primitive_dword + 2)*4,
        offsetof(struct i915_tkernel_3d_rcs_cube_bundle, staging.words) +
            (20*1024 + bundle.vertex_buffer_dword + 4)*4,
        offsetof(struct i915_tkernel_3d_rcs_cube_bundle, graphics.words) +
            (3*1024 + 768/4)*4,
        offsetof(struct i915_tkernel_3d_rcs_cube_bundle, cube.vertices),
        offsetof(struct i915_tkernel_3d_rcs_cube_bundle, execution_permitted),
        offsetof(struct i915_tkernel_3d_rcs_cube_bundle, staging.execution_permitted),
        offsetof(struct i915_tkernel_3d_rcs_cube_bundle, graphics.execution_permitted)
    };
    for (unsigned i = 0; i < sizeof(offsets)/sizeof(offsets[0]); i++) {
        ((unsigned char *)&bundle)[offsets[i]] ^= 1;
        assert(i915_tkernel_3d_verify_rcs_cube_bundle(7, &bundle) == -1);
        bundle = saved;
    }
    assert(i915_tkernel_3d_verify_rcs_cube_bundle(8, &bundle) == -1);
    assert(i915_tkernel_3d_build_rcs_cube_bundle(0, &bundle) == -1);
    assert(!memcmp(&bundle, &saved, sizeof(bundle)));
    assert(i915_tkernel_3d_build_rcs_cube_bundle(7, NULL) == -1);
    gpu_engine_reset_recovery = 1;
    assert(i915_tkernel_3d_build_rcs_cube_bundle(7, &bundle) != 0);
    assert(!memcmp(&bundle, &saved, sizeof(bundle)));
    gpu_engine_reset_recovery = 0;
    /* Compare every staging/graphics word with fresh triangle preparation.
     * Only the selected payload, counts and capture region may differ. */
    assert(tk3d_prepare_rcs_smoke(7, &memory, &request, &ppgtt,
        &image, &ggtt, &baseline) == 0);
    memset(&tk3d_triangle, 0, sizeof(tk3d_triangle));
    assert(tk3d_prepare_triangle(7, &memory, &baseline) == 0);
    for (unsigned page = 0; page < I915_TKERNEL_3D_STAGING_PAGES; page++) {
        assert(bundle.staging.offsets[page] == baseline.offsets[page]);
        for (unsigned word = 0; word < 1024; word++) {
            int allowed = page == 20 && (
                word == bundle.vertex_buffer_dword + 4 ||
                word == bundle.primitive_dword + 2 ||
                word == bundle.stream_output_dword + 4 ||
                word == bundle.stream_output_dword + 5);
            allowed |= page == 26 &&
                word >= bundle.cube.vertex_page_offset/4 &&
                word < (bundle.cube.vertex_page_offset + 288)/4;
            if (!allowed) assert(bundle.staging.words[page][word] == baseline.words[page][word]);
        }
    }
    for (unsigned page = 0; page < 4; page++)
        for (unsigned word = 0; word < 1024; word++)
            if (page != 3 || word < 256/4 || word > 768/4)
                assert(bundle.graphics.words[page][word] == tk3d_triangle.graphics.words[page][word]);
    for (unsigned i = 0; i < 128; i++) capture[i] = TK3D_VS_CAPTURE_SENTINEL;
    memcpy(capture, bundle.cube.vertices, 288);
    assert(i915_tkernel_3d_verify_cube_capture(capture, 512, 288) == 0);
    memcpy(reordered, capture, sizeof(capture));
    for (unsigned v = 0; v < 18; v++)
        memcpy(&reordered[v*4], &capture[(17-v)*4], 16);
    assert(i915_tkernel_3d_verify_cube_capture(reordered, 512, 288) == 0);
    for (unsigned i = 0; i < 128; i++) {
        capture[i] ^= 1;
        assert(i915_tkernel_3d_verify_cube_capture(capture, 512, 288) == -8);
        capture[i] ^= 1;
    }
    memcpy(reordered, capture, sizeof(capture));
    memcpy(&reordered[4], &reordered[0], 16);
    assert(i915_tkernel_3d_verify_cube_capture(reordered, 512, 288) == -8);
    assert(i915_tkernel_3d_verify_cube_capture(capture, 512, 48) == -8);
    assert(i915_tkernel_3d_verify_cube_capture(capture, 256, 288) == -1);
    assert(i915_tkernel_3d_verify_cube_capture(NULL, 512, 288) == -1);
    for (unsigned y = 0; y < 64; y++)
        for (unsigned x = 0; x < 68; x++) {
            int dx = (int)x*2+1-64, dy = (int)y*2+1-64;
            if (dx < 0) dx = -dx;
            if (dy < 0) dy = -dy;
            pixels[y][x] = x >= 64 ? 0xDEADBEEF :
                (dx < 32 && 2*dy+dx < 64 ? 0xFFFF0000 : 0xFF101010);
        }
    assert(i915_tkernel_3d_test_verify_cube(&pixels[0][0], sizeof(pixels),
        sizeof(pixels[0]), &result) == 0);
    assert(result.compared_pixels == 4096 && result.triangle_pixels == 768);
    for (unsigned y = 0; y < 64; y++)
        for (unsigned x = 0; x < 64; x++) {
            pixels[y][x] ^= 0x01000000;
            assert(i915_tkernel_3d_test_verify_cube(&pixels[0][0], sizeof(pixels),
                sizeof(pixels[0]), &result) == -8);
            assert(result.mismatched_pixels == 1 && result.first_x == x && result.first_y == y);
            pixels[y][x] ^= 0x01000000;
        }
    result_before = result;
    assert(i915_tkernel_3d_test_verify_cube(&pixels[0][0], 1, 272, &result) == -1);
    assert(!memcmp(&result, &result_before, sizeof(result)));
    assert(i915_tkernel_3d_test_verify_cube(&pixels[0][0], sizeof(pixels), 272,
        (struct i915_tkernel_3d_test_result *)pixels) == -1);
    for (unsigned y = 0; y < 64; y++)
        for (unsigned x = 64; x < 68; x++) assert(pixels[y][x] == 0xDEADBEEF);
    assert(!writes && !submits && !depth && !cpu_flushes);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-cube-bundle-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            original = TRIANGLE_CASES.replace("int main(", "int triangle_main(", 1)
            cfile.write_text(source + TRIANGLE_CHECKS + original + checks)
            options = ["-O2", "-Wall", "-Wextra", "-Werror",
                       "-DGPU_TEST_3D_RCS_TRIANGLE=1", "-ffunction-sections",
                       "-fdata-sections", "-I", str(ROOT)]
            subprocess.run(["cc", "-std=c99", *options, str(cfile),
                            "-Wl,--gc-sections", "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True, timeout=30)
            cfile.write_text(source + TRIANGLE_CHECKS)
            subprocess.run(["cc", "-std=gnu89", *options, "-m32",
                            "-ffreestanding", "-Wframe-larger-than=1024",
                            "-DCOMPILE_I386", "-c", str(cfile),
                            "-o", str(path / "test.o")], check=True)

    def test_executor_and_i386_compile(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler)
        engine = (ROOT / "i915_gpu_engine.c").read_text()
        lifecycle = engine[engine.index("static int gpu_engine_lifecycle_guard("):
                           engine.index("static int gpu_engine_journal_ready(void)")]
        source = (HARNESS + engine_support() + lifecycle +
                  extract_function(engine, "int i915_gpu_engine_build_csb(") +
                  '\n#include "i915_tkernel_3d_lib.c"\n')
        with tempfile.TemporaryDirectory(prefix="i915-rcs-execution-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source + "#ifndef COMPILE_I386\n" + CASES + "\n#endif\n")
            options = ["-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                       "-ffunction-sections",
                       "-fdata-sections", "-I", str(ROOT)]
            subprocess.run([compiler, *options, str(cfile), "-Wl,--gc-sections",
                            "-o", str(binary)], check=True)
            for scenario in range(42):
                with self.subTest(scenario=scenario):
                    subprocess.run([str(binary), str(scenario)], check=True,
                                   timeout=10)
            subprocess.run([compiler, *options, "-m32", "-ffreestanding",
                            "-Wframe-larger-than=1024", "-DCOMPILE_I386",
                            "-c", str(cfile),
                            "-o", str(path / "test.o")], check=True)

    def test_store_entry_isolated(self):
        source = (ROOT / "acrn_gpu_direct_test.c").read_text()
        config = '#include "i915_tkernel_3d_config.h"\n' + source[
            source.index("#ifndef GPU_TEST_3D_READONLY_ENTRY"):
            source.index("#define I915_GPU_ENGINE_WITH_DISPLAY_DRIVER")]
        query = extract_function(source, "int acrn_gpu_direct_test_diagnostic_only(")
        entry = extract_function(source, "int acrn_gpu_3d_rcs_store_entry(")
        stop_callback = extract_function(source, "static int acrn_gpu_cube_stop_after_31(")
        main = source[source.index("void acrn_gpu_direct_test_main(void)"):]
        self.assertIn("#elif GPU_TEST_3D_RCS_STORE_ENTRY\n"
                      "    (void)acrn_gpu_3d_rcs_store_entry();", main)
        harness = r'''
#include <assert.h>
#include <stddef.h>
#include "i915_gpu_engine.h"
#if GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW || GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT || GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES
#include "i915_gpu_3d.h"
static int transform_error;
int __real_i915_gpu_3d_transform_vertex(
    const struct i915_gpu_3d_vertex *, const struct i915_gpu_3d_matrix *,
    const struct i915_gpu_3d_matrix *, struct i915_gpu_3d_vertex *);
int __wrap_i915_gpu_3d_transform_vertex(
    const struct i915_gpu_3d_vertex *vertex, const struct i915_gpu_3d_matrix *model,
    const struct i915_gpu_3d_matrix *view, struct i915_gpu_3d_vertex *output) {
    if (transform_error) return I915_GPU_3D_ERR_RANGE;
    return __real_i915_gpu_3d_transform_vertex(vertex, model, view, output);
}
#endif
typedef int (*i915_tkernel_3d_stop_check)(uint32_t, void *);
static int init_error, execute_error, executions;
#if GPU_TEST_3D_CUBE_STOP_AFTER_31
static int stop_executions, stop_polls;
#endif
static void cst_puts(const char *s) { (void)s; }
static void i915_gpu_drv_set_log(void (*fn)(const char *)) { (void)fn; }
static int i915_gpu_drv_init(void) { return init_error; }
#if !GPU_TEST_3D_CUBE_STOP_AFTER_31 && \
    !GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API
static int i915_tkernel_3d_execute_rcs_store_once(void) {
    executions++; return execute_error;
}
#endif
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API
struct i915_tkernel_3d_triangle_vertex {
    uint32_t x_q16_16, y_q16_16, z_q16_16, rgb8;
};
struct i915_tkernel_3d_triangle_input {
    struct i915_tkernel_3d_triangle_vertex vertices[3];
};
#if GPU_TEST_3D_RCS_CAMERA_MESH_DEMO
struct i915_tkernel_3d_camera_vertex {
    int32_t x, y, z;
    uint32_t rgb8;
};
int i915_tkernel_3d_draw_perspective_mesh_once(
    const struct i915_tkernel_3d_camera_vertex *vertices, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count, uint32_t focal, uint32_t near_z) {
    assert(vertices && indices);
#if GPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID
    assert(vertex_count == 16 && index_count == 18);
    assert(focal == 256 && near_z == 96 && vertices[0].z == 256);
#else
    assert(vertex_count == 6 && index_count == 6);
    assert(focal == 256 && near_z == 3 && vertices[0].z == 2);
#endif
    executions++; return execute_error;
}
#if GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS
int i915_tkernel_3d_draw_perspective_mesh_atlas_once(
    const struct i915_tkernel_3d_camera_vertex *const poses[3], uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count, uint32_t focal, uint32_t near_z) {
    uint32_t p, i;
    assert(poses && poses[0] && poses[1] && poses[2] && indices);
    assert(vertex_count == 16 && index_count == 18 && focal == 256 && near_z == 96);
    for (p = 1U; p < 3U; p++) {
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT
        int32_t shift = p == 1U ? 64 : -64;
#elif GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW
        int32_t cosine = p == 1U ? 52429 : 39322, sine = p == 1U ? 39322 : 52429;
#else
        int32_t cosine = p == 1U ? 4 : 3, sine = p == 1U ? 3 : 4;
#endif
        for (i = 0U; i < vertex_count; i++) {
            int32_t x = poses[0][i].x;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT
            assert(poses[p][i].x == x + shift &&
                poses[p][i].y == poses[0][i].y &&
                poses[p][i].z == poses[0][i].z &&
                poses[p][i].rgb8 == poses[0][i].rgb8);
#elif GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW
            int32_t z = poses[0][i].z - 256;
            assert(poses[p][i].x == (cosine * x + sine * z) / 65536 &&
                poses[p][i].y == poses[0][i].y &&
                poses[p][i].z == (256 * 65536 - sine * x + cosine * z) / 65536 &&
                poses[p][i].rgb8 == poses[0][i].rgb8);
#else
            int32_t z = poses[0][i].z - 256;
            assert(poses[p][i].x == (cosine * x + sine * z) / 5 &&
                poses[p][i].y == poses[0][i].y &&
                poses[p][i].z == 256 + (-sine * x + cosine * z) / 5 &&
                poses[p][i].rgb8 == poses[0][i].rgb8);
#endif
        }
    }
    executions++; return execute_error;
}
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES
int i915_tkernel_3d_draw_perspective_mesh_frames_once(
    const struct i915_tkernel_3d_camera_vertex *frame1,
    const struct i915_tkernel_3d_camera_vertex *frame2, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count, uint32_t focal, uint32_t near_z) {
    assert(frame1 && frame2 && indices && vertex_count == 16 && index_count == 18);
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES
    {
        uint32_t i;
        for (i = 0; i < vertex_count; i++)
            assert(frame2[i].x == frame1[i].x + 64 && frame2[i].y == frame1[i].y &&
                frame2[i].z == frame1[i].z && frame2[i].rgb8 == frame1[i].rgb8);
    }
    assert(focal == 256 && near_z == 96);
#elif GPU_TEST_3D_RCS_CAMERA_MESH_ROTATION
    {
        uint32_t i;
        for (i = 0; i < vertex_count; i++)
            assert(frame2[i].x == -frame1[i].y && frame2[i].y == frame1[i].x &&
                frame2[i].z == frame1[i].z && frame2[i].rgb8 == frame1[i].rgb8);
    }
    assert(focal == 256 && near_z == 96);
#elif GPU_TEST_3D_RCS_CAMERA_MESH_DOLLY
    {
        uint32_t i;
        for (i = 0; i < vertex_count; i++)
            assert(frame2[i].x == frame1[i].x && frame2[i].y == frame1[i].y &&
                frame2[i].z == frame1[i].z + 256 && frame2[i].rgb8 == frame1[i].rgb8);
    }
    assert(focal == 256 && near_z == 96);
#elif GPU_TEST_3D_RCS_CAMERA_MESH_YAW
    {
        uint32_t i;
        for (i = 0; i < vertex_count; i++)
            assert(frame2[i].x == (3 * frame1[i].x + 4 * (frame1[i].z - 256)) / 5 &&
                frame2[i].y == frame1[i].y &&
                frame2[i].z == 256 + (-4 * frame1[i].x + 3 * (frame1[i].z - 256)) / 5 &&
                frame2[i].rgb8 == frame1[i].rgb8);
    }
    assert(focal == 256 && near_z == 96);
#else
    assert(focal == 256 && near_z == 96 && frame2[2].x == frame1[2].x + 32 &&
        frame2[2].y == frame1[2].y + 16 && frame2[0].x == frame1[0].x);
#endif
    executions++; return execute_error;
}
#endif
#endif
#if GPU_TEST_3D_RCS_RUNTIME_MESH
int i915_tkernel_3d_draw_indexed_mesh_once(
    const struct i915_tkernel_3d_triangle_vertex *vertices, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count) {
    assert(vertices && indices);
#if GPU_TEST_3D_RCS_RUNTIME_MESH_CLIP
    assert(vertex_count == 6 && index_count == 6 && (int32_t)vertices[0].x_q16_16 < 0);
#else
    assert(vertex_count == 16 && index_count == 18);
    assert(indices[12] == indices[15] && indices[14] == indices[16]);
#endif
    executions++; return execute_error;
}
#endif
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_PAIR
#if GPU_TEST_3D_RCS_RUNTIME_CUBE
int i915_tkernel_3d_draw_runtime_cube_once(void) {
    executions++; return execute_error;
}
#endif
int i915_tkernel_3d_draw_rcs_triangle_pair_once(
    const struct i915_tkernel_3d_triangle_input input[2]) {
    assert(input);
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH
    assert(input[GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH - 1].vertices[0].z_q16_16 ==
        16384U);
    assert(input[2 - GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH].vertices[0].z_q16_16 ==
        49152U);
#endif
    executions++; return execute_error;
}
#else
int i915_tkernel_3d_draw_rcs_triangle_once(
    const struct i915_tkernel_3d_triangle_input *input) {
    assert(input);
    executions++; return execute_error;
}
#endif
#endif
#if GPU_TEST_3D_CUBE_STOP_AFTER_31
static int i915_tkernel_3d_execute_rcs_store_with_stop(
    i915_tkernel_3d_stop_check check, void *context) {
    assert(check && !context);
    stop_executions++;
    assert(check(30, context) == 0);
    assert(check(31, context) == 1);
    stop_polls += 2;
    return execute_error;
}
#endif
'''
        cases = r'''
#if GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS || GPU_TEST_ENABLE_BCS_STARTUP_RESET || \
    GPU_TEST_ENABLE_RCS_STOP_PROBE || GPU_TEST_ENABLE_RCS_STARTUP_RESET || \
    GPU_TEST_ENABLE_RCS_TLB_PROBE || GPU_TEST_ENABLE_RCS_MEMORY_OBSERVATION
#error "RCS store entry must not enable other probes"
#endif
int main(void) {
    assert(acrn_gpu_direct_test_diagnostic_only() == 1);
    init_error = 1;
    assert(acrn_gpu_3d_rcs_store_entry() != 0 && !executions);
    init_error = 0; execute_error = -9;
#if GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW || GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT || GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES
    transform_error = 1;
    assert(acrn_gpu_3d_rcs_store_entry() != 0 && !executions);
    transform_error = 0;
#endif
#if GPU_TEST_3D_CUBE_STOP_AFTER_31
    assert(acrn_gpu_3d_rcs_store_entry() == -9 && !executions &&
        stop_executions == 1 && stop_polls == 2);
    execute_error = 0;
    assert(acrn_gpu_3d_rcs_store_entry() == 0 && !executions &&
        stop_executions == 2 && stop_polls == 4);
#else
    assert(acrn_gpu_3d_rcs_store_entry() == -9 && executions == 1);
    execute_error = 0;
    assert(acrn_gpu_3d_rcs_store_entry() == 0 && executions == 2);
#endif
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-rcs-entry-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(config + harness + query + entry + cases)
            self.assertIn("512x512 GPU CUBE ONCE; image retained 1:1", source)
            self.assertIn("EXPERIMENTAL GPU CUBE ROTATION;", source)
            self.assertIn("EXPERIMENTAL HIGH-RES GPU CUBE ROTATION;", source)
            command = ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                       "-DGPU_TEST_3D_RCS_STORE_ENTRY=1", "-I", str(ROOT),
                       str(cfile), "-o", str(binary)]
            subprocess.run(command, check=True)
            subprocess.run([str(binary)], check=True)
            runtime_entry_source = config + harness + query + entry + cases
            cfile.write_text(runtime_entry_source)
            runtime_entry_options = [
                "-DGPU_TEST_3D_CONTEXT_TEST=0",
                "-DGPU_TEST_3D_RCS_STORE_ENTRY=1",
                "-DGPU_TEST_3D_RCS_TRIANGLE=1",
                "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=1",
                "-DGPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API=1",
                "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=0",
                "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=0",
                "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=0",
                "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI=0",
                "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES=0",
                "-DGPU_TEST_3D_RCS_CUBE=0",
                "-DGPU_TEST_3D_RCS_CUBE_ROTATE=0",
                "-DGPU_TEST_3D_RCS_PRESENT=1",
            ]
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 *runtime_entry_options, "-I", str(ROOT), str(cfile), "-o",
                 str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 *runtime_entry_options, "-DGPU_TEST_3D_RCS_RUNTIME_TRIANGLE_512=1",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
            for depth_mode in (0, 1, 2):
                subprocess.run(
                    ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                     *runtime_entry_options, "-DGPU_TEST_3D_RCS_RUNTIME_TRIANGLE_512=1",
                     "-DGPU_TEST_3D_RCS_RUNTIME_TRIANGLE_PAIR=1",
                     f"-DGPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH={depth_mode}",
                     "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
                subprocess.run([str(binary)], check=True)
            for rotate, frames, perspective in ((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)):
                subprocess.run(
                    ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                     *runtime_entry_options, "-DGPU_TEST_3D_RCS_RUNTIME_TRIANGLE_512=1",
                     "-DGPU_TEST_3D_RCS_RUNTIME_TRIANGLE_PAIR=1",
                     "-DGPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH=1",
                     "-DGPU_TEST_3D_RCS_RUNTIME_CUBE=1",
                     f"-DGPU_TEST_3D_RCS_RUNTIME_CUBE_ROTATE={rotate}",
                     f"-DGPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES={frames}",
                     f"-DGPU_TEST_3D_RCS_RUNTIME_CUBE_PERSPECTIVE={perspective}",
                     "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
                marker = (b"runtime depth cube; two private 512x512 submissions" if frames
                          else b"runtime depth cube rotation ONCE" if rotate
                          else b"runtime perspective cube ONCE; 512x512 near clip" if perspective
                          else b"runtime depth cube ONCE")
                self.assertIn(marker, binary.read_bytes())
                subprocess.run([str(binary)], check=True)
            for clip in (0, 1):
                subprocess.run(
                    ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                     *runtime_entry_options, "-DGPU_TEST_3D_RCS_RUNTIME_TRIANGLE_512=1",
                     "-DGPU_TEST_3D_RCS_RUNTIME_TRIANGLE_PAIR=1",
                     "-DGPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH=1",
                     "-DGPU_TEST_3D_RCS_RUNTIME_MESH=1",
                     f"-DGPU_TEST_3D_RCS_RUNTIME_MESH_CLIP={clip}",
                     "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
                self.assertIn(b"runtime clipped indexed mesh ONCE" if clip else
                              b"runtime indexed mesh ONCE", binary.read_bytes())
                subprocess.run([str(binary)], check=True)
            for mode, marker in (
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_DEMO", b"perspective camera mesh near clip ONCE"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID", b"perspective camera mesh pyramid ONCE"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES", b"perspective camera mesh two frames ONCE"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_DOLLY", b"perspective camera mesh dolly two frames ONCE"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_YAW", b"perspective camera mesh yaw two frames ONCE"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS", b"perspective camera mesh three-pose atlas ONCE"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW", b"perspective camera mesh model-view atlas ONCE"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT", b"perspective camera mesh view-shift atlas ONCE"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES", b"perspective camera mesh view two GPU frames ONCE"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_CSB", b"perspective camera mesh view two frames CSB ONCE"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BIND", b"perspective camera mesh view request bind ONCE"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY", b"perspective camera mesh view boundary ONCE"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_ISOLATION", b"perspective camera mesh view isolation ONCE"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW", b"perspective camera mesh view shadow mapping ONCE"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_UPLOAD", b"perspective camera mesh view shadow PPGTT upload ONCE"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT", b"perspective camera mesh view shadow context image ONCE"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT", b"perspective camera mesh candidate shadow context submit ONCE"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_LRC_TRACE", b"perspective camera mesh shadow LRC trace ONCE"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE", b"perspective camera mesh target reuse ONCE"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE", b"perspective camera mesh target reuse TWICE; three frames; retained resources"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR", b"perspective camera mesh target reuse THRICE; four frames; retained resources"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE", b"perspective camera mesh target reuse FOUR TIMES; five frames; retained resources"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX", b"perspective camera mesh target reuse FIVE TIMES; six frames; retained resources"),
                    ("GPU_TEST_3D_RCS_CAMERA_MESH_ROTATION", b"perspective camera mesh rotation two frames ONCE")):
                extra = (["-ffunction-sections", "-fdata-sections",
                          str(ROOT / "i915_gpu_3d.c"), "-Wl,--gc-sections",
                          "-Wl,--wrap=i915_gpu_3d_transform_vertex"]
                         if mode in ("GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW",
                                     "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT",
                                     "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES",
                                     "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_CSB",
                                     "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BIND",
                                     "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY",
                                     "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_ISOLATION",
                                     "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW",
                                     "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_UPLOAD",
                                     "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT",
                                     "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT",
                                     "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_LRC_TRACE",
                                     "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE",
                                     "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE",
                                     "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR",
                                     "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE",
                                     "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX") else [])
                subprocess.run(
                    ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                     f"-D{mode}=1", "-I", str(ROOT), str(cfile), *extra,
                     "-o", str(binary)], check=True)
                self.assertIn(marker, binary.read_bytes())
                subprocess.run([str(binary)], check=True)
                if mode in ("GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW",
                            "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT",
                            "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES",
                            "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_CSB",
                            "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BIND",
                            "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY",
                            "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_ISOLATION",
                            "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW",
                            "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_UPLOAD",
                            "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT",
                            "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT",
                            "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_LRC_TRACE",
                            "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE",
                            "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE",
                            "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR",
                            "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE",
                            "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX"):
                    freestanding = path / "model-view-entry.c"
                    freestanding.write_text(runtime_entry_source.replace(
                        "#include <assert.h>", "#define assert(x) ((void)(x))"))
                    subprocess.run(
                        ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                         "-m32", "-ffreestanding", "-Wframe-larger-than=1024",
                         f"-D{mode}=1", "-I", str(ROOT), "-c", str(freestanding),
                         "-o", str(path / "model-view-entry.o")], check=True)
            for submit7, marker in (
                    (0, b"camera mesh rearm probe; six frames; no seventh submit"),
                    (1, b"camera mesh reused context; seven frames; retained resources")):
                subprocess.run(
                    ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                     "-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX=1",
                     "-DGPU_TEST_3D_RCS_CAMERA_FULL_RING=1",
                     "-DGPU_TEST_3D_RCS_CAMERA_REARM_PROBE=1",
                     f"-DGPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE={submit7}",
                     "-I", str(ROOT), str(cfile), "-ffunction-sections",
                     "-fdata-sections", str(ROOT / "i915_gpu_3d.c"),
                     "-Wl,--gc-sections", "-Wl,--wrap=i915_gpu_3d_transform_vertex",
                     "-o", str(binary)], check=True)
                self.assertIn(marker, binary.read_bytes())
                subprocess.run([str(binary)], check=True)
            hires_command = [argument for argument in command
                             if argument != "-DGPU_TEST_3D_RCS_STORE_ENTRY=1"]
            hires_command.append("-DGPU_TEST_3D_CUBE_HIRES=1")
            subprocess.run(hires_command, check=True)
            subprocess.run([str(binary)], check=True)
            for options in (
                ["-DGPU_TEST_3D_CUBE_HIRES=1", "-DGPU_TEST_3D_CUBE_DEMO=1"],
                ["-DGPU_TEST_3D_CUBE_HIRES=1",
                 "-DGPU_TEST_3D_RCS_CUBE_TWO_SUBMITS=1"],
            ):
                failed = subprocess.run(
                    [*hires_command[:-1], *options], capture_output=True, text=True)
                self.assertNotEqual(failed.returncode, 0)
                self.assertIn("GPU_TEST_3D_CUBE_HIRES", failed.stderr)
            preset_command = [argument for argument in command
                              if argument != "-DGPU_TEST_3D_RCS_STORE_ENTRY=1"]
            subprocess.run([*preset_command, "-DGPU_TEST_3D_CUBE_DEMO=1"], check=True)
            subprocess.run([str(binary)], check=True)
            self.assertIn("EXPERIMENTAL 128x128 GPU CUBE REPEAT;", source)
            subprocess.run(
                [*preset_command, "-DGPU_TEST_3D_CUBE_REPEAT_HIRES=1"], check=True)
            subprocess.run([str(binary)], check=True)
            self.assertIn("EXPERIMENTAL 128x128 GPU CUBE REPEAT LONG;", source)
            subprocess.run(
                [*preset_command, "-DGPU_TEST_3D_CUBE_REPEAT_LONG=1"], check=True)
            subprocess.run([str(binary)], check=True)
            stop_source = (config + harness + query +
                           "\n#if GPU_TEST_3D_CUBE_STOP_AFTER_31\n" + stop_callback +
                           "\n#endif\n" + entry + cases)
            cfile.write_text(stop_source)
            stop_command = [*preset_command, "-DGPU_TEST_3D_CUBE_DEMO=1",
                            "-DGPU_TEST_3D_CUBE_STOP_AFTER_31=1"]
            subprocess.run(stop_command, check=True)
            subprocess.run([str(binary)], check=True)
            subprocess.run([*preset_command, "-DGPU_TEST_3D_CUBE_REPEAT_HIRES=1",
                            "-DGPU_TEST_3D_CUBE_STOP_AFTER_31=1"], check=True)
            subprocess.run([str(binary)], check=True)
            subprocess.run([*preset_command, "-DGPU_TEST_3D_CUBE_REPEAT_LONG=1",
                            "-DGPU_TEST_3D_CUBE_STOP_AFTER_31=1"], check=True)
            subprocess.run([str(binary)], check=True)
            rotation_command = [*preset_command, "-DGPU_TEST_3D_CUBE_ROTATE_DEMO=1"]
            subprocess.run(rotation_command, check=True)
            subprocess.run([str(binary)], check=True)
            rotation_hires_command = [
                *preset_command, "-DGPU_TEST_3D_CUBE_ROTATE_HIRES=1"]
            subprocess.run(rotation_hires_command, check=True)
            subprocess.run([str(binary)], check=True)
            for option in (
                "GPU_TEST_3D_RCS_STORE_ENTRY", "GPU_TEST_3D_RCS_TRIANGLE",
                "GPU_TEST_3D_RCS_CUBE", "GPU_TEST_3D_RCS_CUBE_COLORS",
                "GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS", "GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS",
                "GPU_TEST_3D_RCS_CUBE_SMOOTH", "GPU_TEST_3D_RCS_CSB_TRACE",
                "GPU_TEST_3D_RCS_CSB_TRACK", "GPU_TEST_3D_RCS_PRESENT",
            ):
                failed = subprocess.run(
                    [*preset_command, "-DGPU_TEST_3D_CUBE_DEMO=1", f"-D{option}=0"],
                    capture_output=True, text=True)
                self.assertNotEqual(failed.returncode, 0, option)
                self.assertIn("conflicts with an individual RCS option", failed.stderr)
            for option, mismatch in (
                ("GPU_TEST_3D_RCS_STORE_ENTRY", 0),
                ("GPU_TEST_3D_RCS_TRIANGLE", 0),
                ("GPU_TEST_3D_RCS_CUBE", 0),
                ("GPU_TEST_3D_RCS_CUBE_COLORS", 0),
                ("GPU_TEST_3D_RCS_CUBE_ROTATE", 0),
                ("GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS", 1),
                ("GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS", 1),
                ("GPU_TEST_3D_RCS_CUBE_SMOOTH", 1),
                ("GPU_TEST_3D_RCS_CSB_TRACE", 1),
                ("GPU_TEST_3D_RCS_CSB_TRACK", 1),
                ("GPU_TEST_3D_RCS_PRESENT", 0),
            ):
                failed = subprocess.run(
                    [*preset_command, "-DGPU_TEST_3D_CUBE_ROTATE_DEMO=1",
                     f"-D{option}={mismatch}"], capture_output=True, text=True)
                self.assertNotEqual(failed.returncode, 0, option)
                self.assertIn("owns the standalone RCS cube options", failed.stderr)
            for option in (
                "GPU_TEST_CUBE_ENTRY", "GPU_TEST_3D_RCS_CUBE_ROTATE",
                "GPU_TEST_3D_READONLY_ENTRY", "GPU_TEST_3D_FORCEWAKE_ENTRY",
                "GPU_TEST_3D_CANDIDATE_ENTRY", "GPU_TEST_3D_OBSERVE_ENTRY",
                "GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS", "GPU_TEST_ENABLE_BCS_STARTUP_RESET",
                "GPU_TEST_ENABLE_RCS_STOP_PROBE", "GPU_TEST_ENABLE_RCS_STARTUP_RESET",
                "GPU_TEST_ENABLE_RCS_TLB_PROBE", "GPU_TEST_ENABLE_RCS_MEMORY_OBSERVATION",
            ):
                failed = subprocess.run(
                    [*preset_command, "-DGPU_TEST_3D_CUBE_DEMO=1", f"-D{option}=1"],
                    capture_output=True, text=True)
                self.assertNotEqual(failed.returncode, 0, option)
                self.assertIn("conflicts with another entry, atlas or probe", failed.stderr)
            failed = subprocess.run([*preset_command, "-DGPU_TEST_3D_CUBE_DEMO=2"],
                                    capture_output=True, text=True)
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("must be 0 or 1", failed.stderr)
            subprocess.run([*command, "-DGPU_TEST_3D_RCS_TRIANGLE=1"], check=True)
            subprocess.run([str(binary)], check=True)
            subprocess.run([*command, "-DGPU_TEST_3D_RCS_TRIANGLE=1",
                            "-DGPU_TEST_3D_RCS_PRESENT=1"], check=True)
            subprocess.run([str(binary)], check=True)
            subprocess.run([*command, "-DGPU_TEST_3D_RCS_TRIANGLE=1",
                            "-DGPU_TEST_3D_RCS_PRESENT=1", "-DGPU_TEST_3D_RCS_CUBE=1"],
                           check=True)
            subprocess.run([str(binary)], check=True)
            cube_without_triangle = subprocess.run(
                [*command, "-DGPU_TEST_3D_RCS_CUBE=1"], capture_output=True, text=True)
            self.assertNotEqual(cube_without_triangle.returncode, 0)
            self.assertIn("requires the triangle pipeline", cube_without_triangle.stderr)
            colors_without_cube = subprocess.run(
                [*command, "-DGPU_TEST_3D_RCS_CUBE_COLORS=1"],
                capture_output=True, text=True)
            self.assertNotEqual(colors_without_cube.returncode, 0)
            self.assertIn("require the cube experiment", colors_without_cube.stderr)
            rotate_without_colors = subprocess.run(
                [*command, "-DGPU_TEST_3D_RCS_CUBE_ROTATE=1"],
                capture_output=True, text=True)
            self.assertNotEqual(rotate_without_colors.returncode, 0)
            self.assertIn("requires cube face colors", rotate_without_colors.stderr)
            finite_without_private = subprocess.run(
                [*command, "-DGPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS=1"],
                capture_output=True, text=True)
            self.assertNotEqual(finite_without_private.returncode, 0)
            self.assertIn("requires the private two-submit pipeline", finite_without_private.stderr)
            smooth_without_frames = subprocess.run(
                [*command, "-DGPU_TEST_3D_RCS_CUBE_SMOOTH=1"],
                capture_output=True, text=True)
            self.assertNotEqual(smooth_without_frames.returncode, 0)
            self.assertIn("requires private frame submissions", smooth_without_frames.stderr)
            trace_without_frames = subprocess.run(
                [*command, "-DGPU_TEST_3D_RCS_CSB_TRACE=1"],
                capture_output=True, text=True)
            self.assertNotEqual(trace_without_frames.returncode, 0)
            self.assertIn("requires private frame submissions", trace_without_frames.stderr)
            track_without_trace = subprocess.run(
                [*command, "-DGPU_TEST_3D_RCS_CSB_TRACK=1"],
                capture_output=True, text=True)
            self.assertNotEqual(track_without_trace.returncode, 0)
            self.assertIn("requires CSB tracing", track_without_trace.stderr)
            for flags in (
                ["-DGPU_TEST_3D_RCS_CUBE_TWO_SUBMITS=1"],
                ["-DGPU_TEST_3D_RCS_TRIANGLE=1", "-DGPU_TEST_3D_RCS_CUBE=1",
                 "-DGPU_TEST_3D_RCS_CUBE_COLORS=1", "-DGPU_TEST_3D_RCS_CUBE_ROTATE=1",
                 "-DGPU_TEST_3D_RCS_CUBE_TWO_SUBMITS=1"],
            ):
                failed = subprocess.run([*command, *flags], capture_output=True, text=True)
                self.assertNotEqual(failed.returncode, 0)
                self.assertIn("requires static colored cubes", failed.stderr)
            present_without_triangle = subprocess.run(
                [*command, "-DGPU_TEST_3D_RCS_PRESENT=1"],
                capture_output=True, text=True)
            self.assertNotEqual(present_without_triangle.returncode, 0)
            self.assertIn("requires the triangle experiment", present_without_triangle.stderr)
            triangle_without_entry = subprocess.run(
                [*command, "-UGPU_TEST_3D_RCS_STORE_ENTRY", "-DGPU_TEST_3D_RCS_TRIANGLE=1"],
                capture_output=True, text=True)
            self.assertNotEqual(triangle_without_entry.returncode, 0)
            self.assertIn("requires the dedicated RCS store entry", triangle_without_entry.stderr)
            for macro in (
                "GPU_TEST_3D_READONLY_ENTRY", "GPU_TEST_3D_FORCEWAKE_ENTRY",
                "GPU_TEST_3D_CANDIDATE_ENTRY", "GPU_TEST_3D_OBSERVE_ENTRY",
                "GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS",
                "GPU_TEST_ENABLE_BCS_STARTUP_RESET", "GPU_TEST_ENABLE_RCS_STOP_PROBE",
                "GPU_TEST_ENABLE_RCS_STARTUP_RESET", "GPU_TEST_ENABLE_RCS_TLB_PROBE",
                "GPU_TEST_ENABLE_RCS_MEMORY_OBSERVATION",
            ):
                failed = subprocess.run([*command, f"-D{macro}=1"],
                                        capture_output=True, text=True)
                self.assertNotEqual(failed.returncode, 0, macro)
                self.assertIn("#error", failed.stderr)


if __name__ == "__main__":
    unittest.main()
