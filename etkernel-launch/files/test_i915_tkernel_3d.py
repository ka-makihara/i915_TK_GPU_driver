"""Compile the native 3D foundation; no GPU execution is simulated as success."""
import pathlib
import shutil
import struct
import subprocess
import tempfile
import unittest

from test_i915_dma_execution import extract_function

ROOT = pathlib.Path(__file__).resolve().parent


def engine_support():
    source = (ROOT / "i915_gpu_engine.c").read_text()
    planner = source[source.index("    int i915_gpu_engine_plan_dma_memory("):
                     source.index("static int gpu_engine_stolen_bounds(")]
    ppgtt = source[source.index("static int gpu_engine_ppgtt_validate_request("):
                   source.index("int i915_gpu_engine_plan_init_ppgtt(")]
    overlap = source[source.index("static int gpu_engine_lrc_overlap("):
                     source.index("static int gpu_engine_blt_batch_expected(")]
    ranges = source[source.index("    static int gpu_engine_ranges_overlap("):
                    source.index("    int i915_gpu_engine_plan_memory(")]
    scan = source[source.index("#define GPU_ENGINE_OBSERVED_DSM_BYTES"):
                  source.index("static void gpu_engine_report_unreferenced_spans(")]
    ready = source[source.index("static int gpu_engine_journal_ready(void)"):
                   source.index("static int gpu_engine_stolen_bounds(uint64_t *base,",
                                source.index("static int gpu_engine_journal_ready(void)"))]
    journal = source[source.index("static int gpu_engine_read_raw_pte("):
                     source.index("int i915_gpu_engine_ggtt_prepare(")]
    bounds_start = source.index("static int gpu_engine_stolen_bounds(uint64_t *base,",
                                source.index("static int gpu_engine_journal_ready(void)"))
    bounds = source[bounds_start:source.index("static int gpu_engine_region_add(", bounds_start)]
    csb = source[source.index("int i915_gpu_engine_csb_process_batch("):
                 source.index("int i915_gpu_engine_csb_plan_port_transitions(")]
    mocs = source[source.index("int i915_gpu_engine_build_mocs("):
                  source.index("static uint32_t gpu_engine_mocs_offset(")]
    support = r'''
#define GPU_TEST_PAGE_SIZE 4096U
#define GPU_TEST_GGTT_PTE_OFFSET 0x800000U
#define GPU_TEST_PTE_VALID 1U
#define GPU_TEST_FB_BYTES 0x300000U
#define GPU_BUFFER_COUNT 2U
static uint64_t gpu_surface_phys[2] = {0x80000000ULL, 0x80300000ULL};
static uint32_t gpu_surface_offsets[2] = {0, 0x300000U};
static int gpu_engine_forcewake_owned, gpu_engine_stop_owned, gpu_engine_tlb_pending;
static int gpu_engine_ggtt_saved_valid, gpu_engine_staged_valid;
static struct i915_gpu_engine_ggtt_image gpu_engine_ggtt_saved;
static struct i915_gpu_engine_region_ledger gpu_engine_regions;
static int gpu_engine_regions_ready(void) {
    return i915_gpu_drv_get_generation() == 0 ? -2 : 0;
}
'''
    return support + planner + ppgtt + overlap + ranges + scan + ready + bounds + journal + csb + mocs


def with_engine_support(harness):
    return harness.replace('#include "i915_tkernel_3d_lib.c"',
                           engine_support() + '#include "i915_tkernel_3d_lib.c"')


class Native3dTest(unittest.TestCase):
    def test_msaa2_mode_guards(self):
        source = (ROOT / "acrn_gpu_direct_test.c").read_text()
        entry = '#include "i915_tkernel_3d_config.h"\n' + source[
            source.index("#ifndef GPU_TEST_3D_READONLY_ENTRY"):
            source.index("#define I915_GPU_ENGINE_WITH_DISPLAY_DRIVER")]
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        library = source[:source.index('#include "i915_tkernel_3d_lib.h"')]
        cases = [([], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_LRC_TRACE=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_LRC_TRACE=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_LRC_TRACE=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_LRC_TRACE=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_UPLOAD=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_UPLOAD=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_UPLOAD=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_UPLOAD=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_ISOLATION=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_ISOLATION=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_ISOLATION=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_ISOLATION=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BIND=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BIND=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BIND=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BIND=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_CSB=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_CSB=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_CSB=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_CSB=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_CSB=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS=1"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT=1"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS=1"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_YAW=1"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW=1"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_YAW=1"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_YAW=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_YAW=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_YAW=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_YAW=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_DOLLY=1"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_YAW=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_ROTATION=1"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_DOLLY=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_DOLLY=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_DOLLY=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_DOLLY=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_ROTATION=1"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_ROTATION=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_ROTATION=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_ROTATION=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1",
                   "GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID=1",
                   "GPU_TEST_3D_RCS_CAMERA_MESH_DEMO=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V17=1"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_DEMO=1"], True),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_DEMO=2"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_DEMO=1",
                   "GPU_TEST_3D_RCS_RUNTIME_MESH_CLIP=0"], False),
                 (["GPU_TEST_3D_RCS_CAMERA_MESH_DEMO=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V17=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2=1"], True),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2=2"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_PRESENT=1"], True),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_PRESENT=2"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME=1"], True),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME=2"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME_REVERSED=1"], True),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME_REVERSED=2"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME_REVERSED=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME=0"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_BLACK=1"], True),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_BLACK=2"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_BLACK=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME_REVERSED=0"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL=1"], True),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL=2"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_BLACK=0"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME=0"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME_REVERSED=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR=1"], True),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR=2"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED=1"], True),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED=2"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR=0"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME_REVERSED=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED=1"], True),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED=2"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_X=1"], True),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_X=2"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y=1"], True),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y=2"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_ONLY=1"], True),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_ONLY=2"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0=1"], True),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0=2"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1=1"], True),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1=2"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT=1"], True),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT=2"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN=1"], True),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN=2"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN_VERTEX1=1"], True),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN_VERTEX1=2"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V16=1"], True),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V16=2"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V17=1"], True),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V17=2"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_FLAT=1"], True),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_FLAT=2"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_X=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_ONLY=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_FLAT=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_X=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_X=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_ONLY=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_X=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_X=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_X=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_X=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_FLAT=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_FLAT=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_ONLY=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_ONLY=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_ONLY=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_ONLY=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR=0"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN_VERTEX1=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN_VERTEX1=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN_VERTEX1=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR=0"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN_VERTEX1=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V16=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN_VERTEX1=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V16=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V16=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR=0"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V16=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V17=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V16=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V17=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN_VERTEX1=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V17=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR=0"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V17=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_ONLY=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_FLAT=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_FLAT=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_FLAT=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_FLAT=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR=0"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_X=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR=0"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_X=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR=0"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_ONLY=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR=0"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_ONLY=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR=0"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR=0"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_FLAT=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR=0"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_FLAT=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED=1"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL=0"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_BLACK=0"], False),
                 (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR=1",
                   "GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME_REVERSED=1"], False)]
        cases += [(["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME=1", flag], False)
                  for flag in ("GPU_TEST_3D_RCS_TRIANGLE_MSAA2_PRESENT=0",
                               "GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API=0",
                               "GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_512=0",
                               "GPU_TEST_3D_RCS_TRIANGLE_COLOR=0",
                               "GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_PAIR=1",
                               "GPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=1")]
        cases += [(["GPU_TEST_3D_RCS_TRIANGLE_MSAA2_PRESENT=1", flag], False)
                  for flag in ("GPU_TEST_3D_RCS_TRIANGLE_MSAA2=0",
                               "GPU_TEST_3D_RCS_PRESENT=0",
                               "GPU_TEST_3D_RCS_STORE_ENTRY=0",
                               "GPU_TEST_3D_CONTEXT_TEST=1",
                               "GPU_TEST_3D_RCS_TRIANGLE_COLOR=1")]
        cases += [(["GPU_TEST_3D_RCS_TRIANGLE_MSAA2=1", flag], False)
                  for flag in ("GPU_TEST_3D_RCS_STORE_ENTRY=0",
                               "GPU_TEST_3D_RCS_TRIANGLE=0",
                               "GPU_TEST_3D_CONTEXT_TEST=1",
                               "GPU_TEST_3D_RCS_TRIANGLE_COLOR=1",
                               "GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API=1",
                               "GPU_TEST_3D_RCS_CUBE=1",
                               "GPU_TEST_3D_RCS_PRESENT=1")]
        with tempfile.TemporaryDirectory(prefix="i915-msaa2-guards-") as temp:
            cfile = pathlib.Path(temp) / "guards.c"
            for name, guards in (("entry", entry), ("library", library)):
                cfile.write_text(guards)
                target_cases = list(cases)
                if name == "entry":
                    target_cases += [
                        (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2=1", f"GPU_TEST_3D_{flag}=1"], False)
                        for flag in ("READONLY_ENTRY", "FORCEWAKE_ENTRY", "CANDIDATE_ENTRY",
                                     "OBSERVE_ENTRY")]
                    target_cases.append(
                        (["GPU_TEST_3D_RCS_TRIANGLE_MSAA2=1", "GPU_TEST_CUBE_ENTRY=1"], False))
                for flags, succeeds in target_cases:
                    with self.subTest(target=name, flags=flags):
                        result = subprocess.run(
                            ["cc", "-E", "-I", str(ROOT),
                             "-DI915_TKERNEL_3D_WITH_DISPLAY_DRIVER",
                             *[f"-D{flag}" for flag in flags], str(cfile)],
                            capture_output=True, text=True)
                        self.assertEqual(result.returncode == 0, succeeds, result.stderr)

    def test_noperspective_mode_guards(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        guards = source[:source.index('#include "i915_tkernel_3d_lib.h"')]
        base = ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE",
                "GPU_TEST_3D_RCS_TRIANGLE_COLOR_FLOAT_RED",
                "GPU_TEST_3D_RCS_TRIANGLE_COLOR",
                "GPU_TEST_3D_RCS_TRIANGLE", "GPU_TEST_3D_RCS_STORE_ENTRY"]
        cases = [(base, True)]
        cases.append(([flag for flag in base if flag !=
                       "GPU_TEST_3D_RCS_TRIANGLE_COLOR_FLOAT_RED"] +
                      ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W"], True))
        cases += [([flag for flag in base if flag != missing], False)
                  for missing in base[1:]]
        cases += [(base + [flag], False) for flag in (
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR_SHIFT_X",
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR_REVERSE_RED",
            "GPU_TEST_3D_RCS_TRIANGLE_VARYING_HALF",
            "GPU_TEST_3D_RCS_TRIANGLE_CONSTANT_HALF",
            "GPU_TEST_3D_RCS_PRESENT", "GPU_TEST_3D_RCS_CUBE")]
        with tempfile.TemporaryDirectory(prefix="i915-noperspective-guards-") as temp:
            cfile = pathlib.Path(temp) / "guards.c"
            cfile.write_text(guards)
            for flags, succeeds in cases:
                with self.subTest(flags=flags):
                    result = subprocess.run(
                        ["cc", "-E", "-I", str(ROOT), "-DI915_TKERNEL_3D_WITH_DISPLAY_DRIVER",
                         *[f"-D{flag}=1" for flag in flags], str(cfile)],
                        capture_output=True, text=True)
                    self.assertEqual(result.returncode == 0, succeeds, result.stderr)
                    if not succeeds:
                        self.assertIn("#error", result.stderr)

    def test_float_red_mode_guards(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        guards = source[:source.index('#include "i915_tkernel_3d_lib.h"')]
        base = ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_FLOAT_RED",
                "GPU_TEST_3D_RCS_TRIANGLE_COLOR",
                "GPU_TEST_3D_RCS_TRIANGLE", "GPU_TEST_3D_RCS_STORE_ENTRY"]
        conflicts = ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_SHIFT_X",
                     "GPU_TEST_3D_RCS_TRIANGLE_COLOR_REVERSE_RED",
                     "GPU_TEST_3D_RCS_TRIANGLE_VARYING_HALF",
                     "GPU_TEST_3D_RCS_TRIANGLE_CONSTANT_HALF",
                     "GPU_TEST_3D_RCS_PRESENT", "GPU_TEST_3D_RCS_CUBE"]
        cases = [(base, True)]
        cases += [([flag for flag in base if flag != missing], False)
                  for missing in base[1:]]
        cases += [(base + [flag], False) for flag in conflicts]
        with tempfile.TemporaryDirectory(prefix="i915-float-red-guards-") as temp:
            cfile = pathlib.Path(temp) / "guards.c"
            cfile.write_text(guards)
            for flags, succeeds in cases:
                with self.subTest(flags=flags):
                    result = subprocess.run(
                        ["cc", "-E", "-I", str(ROOT), "-DI915_TKERNEL_3D_WITH_DISPLAY_DRIVER",
                         *[f"-D{flag}=1" for flag in flags], str(cfile)],
                        capture_output=True, text=True)
                    self.assertEqual(result.returncode == 0, succeeds, result.stderr)
                    if not succeeds:
                        self.assertIn("#error", result.stderr)

    def test_vary_w_mode_guards(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        guards = source[:source.index('#include "i915_tkernel_3d_lib.h"')]
        base = ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W",
                "GPU_TEST_3D_RCS_TRIANGLE_COLOR",
                "GPU_TEST_3D_RCS_TRIANGLE", "GPU_TEST_3D_RCS_STORE_ENTRY"]
        conflicts = ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_SHIFT_X",
                     "GPU_TEST_3D_RCS_TRIANGLE_COLOR_REVERSE_RED",
                     "GPU_TEST_3D_RCS_TRIANGLE_VARYING_HALF",
                     "GPU_TEST_3D_RCS_TRIANGLE_CONSTANT_HALF",
                     "GPU_TEST_3D_RCS_PRESENT", "GPU_TEST_3D_RCS_CUBE"]
        cases = [(base, True)]
        cases += [([flag for flag in base if flag != missing], False)
                  for missing in base[1:]]
        cases += [(base + ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_FLOAT_RED"], True),
                  (base + ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE"], True)]
        cases += [(base + [flag], False) for flag in conflicts]
        cases += [(base + ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_DISPLAY"], True),
                  (base + ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_DISPLAY",
                           "GPU_TEST_3D_RCS_TRIANGLE_COLOR_FLOAT_RED"], False),
                  (base + ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_DISPLAY",
                           "GPU_TEST_3D_RCS_PRESENT"], False),
                  ([flag for flag in base if flag !=
                    "GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W"] +
                   ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_DISPLAY"], False)]
        with tempfile.TemporaryDirectory(prefix="i915-vary-w-guards-") as temp:
            cfile = pathlib.Path(temp) / "guards.c"
            cfile.write_text(guards)
            for flags, succeeds in cases:
                with self.subTest(flags=flags):
                    result = subprocess.run(
                        ["cc", "-E", "-I", str(ROOT), "-DI915_TKERNEL_3D_WITH_DISPLAY_DRIVER",
                         *[f"-D{flag}=1" for flag in flags], str(cfile)],
                        capture_output=True, text=True)
                    self.assertEqual(result.returncode == 0, succeeds, result.stderr)
                    if not succeeds:
                        self.assertIn("#error", result.stderr)

    def test_direct_scanout_mode_guards(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        guards = source[:source.index('#include "i915_tkernel_3d_lib.h"')]
        base = ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT",
                "GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE",
                "GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W",
                "GPU_TEST_3D_RCS_TRIANGLE_COLOR",
                "GPU_TEST_3D_RCS_TRIANGLE", "GPU_TEST_3D_RCS_STORE_ENTRY"]
        cases = [(base, True)]
        cases += [(base + ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI"], True),
                  (["GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI"], False),
                  (base + ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI",
                           "GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES"], True),
                  (base + ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES"], False),
                  (["GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES"], False)]
        cases += [([flag for flag in base if flag != missing], False)
                  for missing in base[1:]]
        cases += [(base + [flag], False) for flag in (
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR_FLOAT_RED",
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR_DISPLAY",
            "GPU_TEST_3D_RCS_PRESENT")]
        with tempfile.TemporaryDirectory(prefix="i915-direct-scanout-guards-") as temp:
            cfile = pathlib.Path(temp) / "guards.c"
            cfile.write_text(guards)
            for flags, succeeds in cases:
                with self.subTest(flags=flags):
                    result = subprocess.run(
                        ["cc", "-E", "-I", str(ROOT), "-DI915_TKERNEL_3D_WITH_DISPLAY_DRIVER",
                         *[f"-D{flag}=1" for flag in flags], str(cfile)],
                        capture_output=True, text=True)
                    self.assertEqual(result.returncode == 0, succeeds, result.stderr)
                    if not succeeds:
                        self.assertIn("#error", result.stderr)

    def test_csb_entry_mode_guards(self):
        source = (ROOT / "acrn_gpu_direct_test.c").read_text()
        start = source.index("#ifndef GPU_TEST_3D_READONLY_ENTRY")
        end = source.index("#define I915_GPU_ENGINE_WITH_DISPLAY_DRIVER", start)
        guards = '#include "i915_tkernel_3d_config.h"\n' + source[start:end]
        direct = [
            "GPU_TEST_3D_RCS_STORE_ENTRY", "GPU_TEST_3D_RCS_TRIANGLE",
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR",
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W",
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE",
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT",
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI",
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES",
        ]
        cube = [
            "GPU_TEST_3D_RCS_STORE_ENTRY", "GPU_TEST_3D_RCS_TRIANGLE",
            "GPU_TEST_3D_RCS_CUBE", "GPU_TEST_3D_RCS_CUBE_COLORS",
            "GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS",
            "GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS",
        ]
        trace = ["GPU_TEST_3D_RCS_CSB_TRACE"]
        track = ["GPU_TEST_3D_RCS_CSB_TRACK"]
        cases = [
            (direct + trace, True), (direct + trace + track, True),
            (direct + trace + track +
             ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE",
              "GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES"], True),
            (direct + trace + track +
             ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE",
              "GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES",
              "GPU_TEST_3D_RCS_LRC_TRACE"], True),
            (direct + trace + track +
             ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE",
              "GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES",
              "GPU_TEST_3D_RCS_LRC_TRACE", "GPU_TEST_3D_RCS_CONTEXT_REPLAY"], True),
            (direct + trace + track +
             ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE",
              "GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES",
              "GPU_TEST_3D_RCS_LRC_TRACE", "GPU_TEST_3D_RCS_CONTEXT_REPLAY",
              "GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD"], True),
            (direct + trace + track +
             ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE",
              "GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES",
              "GPU_TEST_3D_RCS_LRC_TRACE", "GPU_TEST_3D_RCS_CONTEXT_REPLAY",
              "GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD",
              "GPU_TEST_3D_RCS_CONTEXT_REPLAY_SIX_REQUESTS"], True),
            (direct + trace + track +
             ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE",
              "GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES",
              "GPU_TEST_3D_RCS_LRC_TRACE", "GPU_TEST_3D_RCS_CONTEXT_REPLAY",
              "GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD",
              "GPU_TEST_3D_RCS_CONTEXT_REPLAY_SIX_REQUESTS",
              "GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS"], True),
            (direct + trace + track +
             ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE",
              "GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES",
              "GPU_TEST_3D_RCS_LRC_TRACE", "GPU_TEST_3D_RCS_CONTEXT_REPLAY",
              "GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD",
              "GPU_TEST_3D_RCS_CONTEXT_REPLAY_SIX_REQUESTS",
              "GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS",
              "GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS",
              "GPU_TEST_3D_RCS_CONTEXT_STATUS_TEXT"], True),
            (direct + trace + track +
             ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE",
              "GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES",
              "GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES"], True),
            (direct + trace + track +
             ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE",
              "GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES",
              "GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES",
              "GPU_TEST_3D_RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES"], True),
            (cube + trace, True), (cube + trace + track, True),
            (direct[:-1] + trace, False), (trace, False),
            (direct + track, False),
        ]
        nine = direct + trace + track + [
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE",
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES",
            "GPU_TEST_3D_RCS_LRC_TRACE", "GPU_TEST_3D_RCS_CONTEXT_REPLAY",
            "GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD",
            "GPU_TEST_3D_RCS_CONTEXT_REPLAY_SIX_REQUESTS",
            "GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS",
            "GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS",
            "GPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS"]
        cases += [(nine, True), (nine + ["GPU_TEST_3D_RCS_CONTEXT_STATUS_TEXT"], True)]
        twelve = nine + ["GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS"]
        cases += [(twelve, True), (twelve + ["GPU_TEST_3D_RCS_CONTEXT_STATUS_TEXT"], True)]
        with tempfile.TemporaryDirectory(prefix="i915-csb-entry-guards-") as temp:
            cfile = pathlib.Path(temp) / "guards.c"
            cfile.write_text(guards)
            for flags, succeeds in cases:
                with self.subTest(flags=flags):
                    result = subprocess.run(
                        ["cc", "-E", "-I", str(ROOT),
                         *[f"-D{flag}=1" for flag in flags], str(cfile)],
                        capture_output=True, text=True)
                    self.assertEqual(result.returncode == 0, succeeds, result.stderr)
                    if not succeeds:
                        self.assertIn("#error", result.stderr)

    def test_context_test_preset_guards(self):
        source = (ROOT / "acrn_gpu_direct_test.c").read_text()
        entry = '#include "i915_tkernel_3d_config.h"\n' + source[
            source.index("#ifndef GPU_TEST_3D_READONLY_ENTRY"):
            source.index("#define I915_GPU_ENGINE_WITH_DISPLAY_DRIVER")]
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        library = source[:source.index('#include "i915_tkernel_3d_lib.h"')]
        library += '#include "i915_tkernel_3d_lib.h"\n'
        required = [
            "RCS_STORE_ENTRY", "RCS_TRIANGLE", "RCS_TRIANGLE_COLOR",
            "RCS_TRIANGLE_COLOR_VARY_W", "RCS_TRIANGLE_COLOR_NOPERSPECTIVE",
            "RCS_TRIANGLE_COLOR_DIRECT_SCANOUT", "RCS_TRIANGLE_COLOR_MULTI",
            "RCS_TRIANGLE_COLOR_TWO_FRAMES", "RCS_CSB_TRACE", "RCS_CSB_TRACK",
            "RCS_TRIANGLE_COLOR_SCANOUT_REUSE", "RCS_TRIANGLE_COLOR_FOUR_FRAMES",
            "RCS_LRC_TRACE", "RCS_CONTEXT_REPLAY", "RCS_CONTEXT_REPLAY_PAYLOAD",
            "RCS_CONTEXT_REPLAY_SIX_REQUESTS", "RCS_CONTEXT_REPLAY_SEVEN_REQUESTS",
            "RCS_CONTEXT_REPLAY_EIGHT_REQUESTS", "RCS_CONTEXT_REPLAY_NINE_REQUESTS",
            "RCS_CONTEXT_REPLAY_TWELVE_REQUESTS", "RCS_CONTEXT_STATUS_TEXT",
        ]
        legacy = [f"GPU_TEST_3D_{flag}=1" for flag in required]
        with tempfile.TemporaryDirectory(prefix="i915-context-presets-") as temp:
            cfile = pathlib.Path(temp) / "guards.c"
            for name, guards in (("entry", entry), ("library", library)):
                cfile.write_text(guards)
                base = ["cc", "-E", "-P", "-I", str(ROOT),
                        "-DI915_TKERNEL_3D_WITH_DISPLAY_DRIVER"]
                expected = subprocess.run(
                    [*base, *[f"-D{flag}" for flag in legacy], str(cfile)],
                    capture_output=True, text=True, check=True).stdout
                api_declaration = "int i915_tkernel_3d_draw_fixed_contexts_once(void);\n"
                self.assertNotIn(api_declaration, expected)
                cases = [([f"GPU_TEST_3D_CONTEXT_TEST={value}"], False)
                         for value in (-1, 3)]
                for preset in (1, 2):
                    select = [f"GPU_TEST_3D_CONTEXT_TEST={preset}"]
                    cases += [(select, True), (select + legacy, True)]
                    cases += [(select + [f"GPU_TEST_3D_{flag}=0"], False)
                              for flag in required]
                    cases += [(select + [f"GPU_TEST_3D_{flag}=1"], False) for flag in (
                        "RCS_TRIANGLE_COLOR_EIGHT_FRAMES",
                        "RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES",
                        "RCS_TRIANGLE_COLOR_FLOAT_RED", "RCS_TRIANGLE_COLOR_DISPLAY",
                        "RCS_PRESENT", "READONLY_ENTRY", "CUBE_DEMO")]
                for flags, succeeds in cases:
                    with self.subTest(target=name, flags=flags):
                        result = subprocess.run(
                            [*base, *[f"-D{flag}" for flag in flags], str(cfile)],
                            capture_output=True, text=True)
                        self.assertEqual(result.returncode == 0, succeeds, result.stderr)
                        if succeeds:
                            observed = result.stdout
                            if name == "library":
                                self.assertEqual(observed.count(api_declaration), 1)
                                first = observed.index("enum i915_tkernel_3d_fixed_outcome {")
                                last = "    struct i915_tkernel_3d_fixed_result *result);\n"
                                end = observed.index(last, first) + len(last)
                                observed = observed[:first] + observed[end:]
                            self.assertEqual(observed, expected)
                        else:
                            self.assertIn("#error", result.stderr)

    def test_scanout_reuse_mode_guards(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        guards = source[:source.index('#include "i915_tkernel_3d_lib.h"')]
        guards += '#include "i915_tkernel_3d_lib.h"\n'
        base = [
            "GPU_TEST_3D_RCS_STORE_ENTRY", "GPU_TEST_3D_RCS_TRIANGLE",
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR",
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W",
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE",
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT",
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI",
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES",
            "GPU_TEST_3D_RCS_CSB_TRACE", "GPU_TEST_3D_RCS_CSB_TRACK",
            "GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE",
        ]
        cases = [(base, True)]
        cases += [([flag for flag in base if flag != missing], False)
                  for missing in base[:-1]]
        cases.append((base[:-1] +
                      ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE=2"], False))
        four = base + ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES"]
        cases.append((four, True))
        cases += [([flag for flag in four if flag != missing], False)
                  for missing in base]
        cases.append((base + ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES=2"], False))
        eight = four + ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES"]
        cases.append((eight, True))
        cases += [([flag for flag in eight if flag != missing], False)
                  for missing in four]
        cases.append((four + ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES=2"], False))
        sixteen = eight + ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES"]
        cases.append((sixteen, True))
        cases += [([flag for flag in sixteen if flag != missing], False)
                  for missing in eight]
        cases.append((eight + ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES=2"], False))
        lrc = four + ["GPU_TEST_3D_RCS_LRC_TRACE"]
        cases.append((lrc, True))
        cases += [([flag for flag in lrc if flag != missing], False)
                  for missing in four]
        cases += [(four + [f"GPU_TEST_3D_RCS_LRC_TRACE={value}"], False)
                  for value in (-1, 2)]
        cases += [(flags + ["GPU_TEST_3D_RCS_LRC_TRACE"], False)
                  for flags in (eight, sixteen)]
        replay = lrc + ["GPU_TEST_3D_RCS_CONTEXT_REPLAY"]
        cases.append((replay, True))
        cases += [([flag for flag in replay if flag != missing], False)
                  for missing in lrc]
        cases += [(lrc + [f"GPU_TEST_3D_RCS_CONTEXT_REPLAY={value}"], False)
                  for value in (-1, 2)]
        cases += [(flags + ["GPU_TEST_3D_RCS_LRC_TRACE",
                            "GPU_TEST_3D_RCS_CONTEXT_REPLAY"], False)
                  for flags in (eight, sixteen)]
        payload = replay + ["GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD"]
        cases.append((payload, True))
        cases += [([flag for flag in payload if flag != missing], False)
                  for missing in replay]
        cases += [(replay + [f"GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD={value}"], False)
                  for value in (-1, 2)]
        cases += [(payload + [flag], False) for flag in
                  ("GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES",
                   "GPU_TEST_3D_RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES")]
        six = payload + ["GPU_TEST_3D_RCS_CONTEXT_REPLAY_SIX_REQUESTS"]
        cases.append((six, True))
        cases += [([flag for flag in six if flag != missing], False)
                  for missing in payload]
        cases += [(payload + [f"GPU_TEST_3D_RCS_CONTEXT_REPLAY_SIX_REQUESTS={value}"], False)
                  for value in (-1, 2)]
        cases += [(six + [flag], False) for flag in
                  ("GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES",
                   "GPU_TEST_3D_RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES")]
        seven = six + ["GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS"]
        cases.append((seven, True))
        cases += [([flag for flag in seven if flag != missing], False)
                  for missing in six]
        cases += [(six + [f"GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS={value}"], False)
                  for value in (-1, 2)]
        cases += [(seven + [flag], False) for flag in
                  ("GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES",
                   "GPU_TEST_3D_RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES")]
        eight_requests = seven + ["GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS"]
        nine_requests = eight_requests + ["GPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS"]
        twelve_requests = nine_requests + ["GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS"]
        status_text = eight_requests + ["GPU_TEST_3D_RCS_CONTEXT_STATUS_TEXT"]
        for mode, prerequisites, flag in (
                (eight_requests, seven, "GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS"),
                (nine_requests, eight_requests, "GPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS"),
                (twelve_requests, nine_requests, "GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS"),
                (status_text, eight_requests, "GPU_TEST_3D_RCS_CONTEXT_STATUS_TEXT")):
            cases.append((mode, True))
            cases += [([item for item in mode if item != missing], False)
                      for missing in prerequisites]
            cases += [(prerequisites + [f"{flag}={value}"], False) for value in (-1, 2)]
            cases += [(mode + [other], False) for other in
                      ("GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES",
                       "GPU_TEST_3D_RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES")]
        cases.append((nine_requests + ["GPU_TEST_3D_RCS_CONTEXT_STATUS_TEXT"], True))
        cases.append((twelve_requests + ["GPU_TEST_3D_RCS_CONTEXT_STATUS_TEXT"], True))
        with tempfile.TemporaryDirectory(prefix="i915-scanout-reuse-guards-") as temp:
            cfile = pathlib.Path(temp) / "guards.c"
            cfile.write_text(guards)
            for flags, succeeds in cases:
                with self.subTest(flags=flags):
                    result = subprocess.run(
                        ["cc", "-E", "-I", str(ROOT),
                         "-DI915_TKERNEL_3D_WITH_DISPLAY_DRIVER",
                         *[f"-D{flag}" if "=" in flag else f"-D{flag}=1"
                           for flag in flags], str(cfile)],
                        capture_output=True, text=True)
                    self.assertEqual(result.returncode == 0, succeeds, result.stderr)
                    if not succeeds:
                        self.assertIn("#error", result.stderr)

    def test_direct_scanout_pixel_oracle(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        rounding = extract_function(source, "static uint32_t tk3d_round_unorm8(")
        expected_pixel = extract_function(
            source, "static uint32_t tk3d_direct_scanout_expected_pixel(")
        verifier = extract_function(source, "static int tk3d_verify_direct_scanout(")
        harness = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include "i915_gpu_drv.h"
#include "i915_tkernel_3d_lib.h"
static struct i915_gpu_scanout_access tk3d_direct_scanout_access;
static uint64_t test_generation = 7U;
uint64_t i915_gpu_drv_get_generation(void) {
    return test_generation;
}
static void gpu_engine_log_hex(const char *name, uint32_t value) {
    (void)name;
    (void)value;
}
static void gpu_log(const char *message) {
    (void)message;
}
''' + rounding + expected_pixel + verifier + r'''
static void reset_image(uint32_t *pixels) {
    uint32_t i;
    for (i = 0U; i < I915_GPU_WIDTH * I915_GPU_HEIGHT; i++)
        pixels[i] = 0xFF000000U;
}
static int fill_expected_image(uint32_t *pixels, const char *path) {
    FILE *file;
    uint32_t *viewport, x, y;
    uint32_t x0 = (I915_GPU_WIDTH - 512U) / 2U;
    uint32_t y0 = (I915_GPU_HEIGHT - 512U) / 2U;

    viewport = (uint32_t *)malloc(512U * 512U * sizeof(*viewport));
    if (viewport == NULL)
        return -1;
    file = fopen(path, "rb");
    if (file == NULL) {
        free(viewport);
        return -1;
    }
    if (fread(viewport, sizeof(*viewport), 512U * 512U, file) !=
            512U * 512U) {
        fclose(file);
        free(viewport);
        return -1;
    }
    fclose(file);
    reset_image(pixels);
    for (y = 0U; y < 512U; y++)
        for (x = 0U; x < 512U; x++)
            pixels[(y0 + y) * I915_GPU_WIDTH + x0 + x] =
                viewport[y * 512U + x];
    free(viewport);
    return 0;
}
int main(int argc, char **argv) {
    uint32_t *pixels = (uint32_t *)malloc(I915_GPU_STRIDE * I915_GPU_HEIGHT);
    uint32_t x0 = (I915_GPU_WIDTH - 512U) / 2U;
    uint32_t y0 = (I915_GPU_HEIGHT - 512U) / 2U;
    if (pixels == NULL || argc != 2)
        return 1;
    if (tk3d_direct_scanout_expected_pixel(64U, 64U) != 0xFFFE0000U ||
        tk3d_direct_scanout_expected_pixel(64U, 446U) != 0xFF0100FEU ||
        tk3d_direct_scanout_expected_pixel(256U, 128U) != 0xFF54802BU)
        return 2;
    tk3d_direct_scanout_access.base = pixels;
    tk3d_direct_scanout_access.generation = test_generation;
    tk3d_direct_scanout_access.width = I915_GPU_WIDTH;
    tk3d_direct_scanout_access.height = I915_GPU_HEIGHT;
    tk3d_direct_scanout_access.pitch_bytes = I915_GPU_STRIDE;
    tk3d_direct_scanout_access.mapped_bytes = I915_GPU_STRIDE * I915_GPU_HEIGHT;
    if (fill_expected_image(pixels, argv[1]) != 0)
        return 3;
    if (tk3d_verify_direct_scanout(&tk3d_direct_scanout_access) != 0)
        return 4;
    pixels[(y0 + 64U) * I915_GPU_WIDTH + x0 + 64U] ^= 1U;
    if (tk3d_verify_direct_scanout(&tk3d_direct_scanout_access) !=
            I915_TKERNEL_3D_ERR_MISMATCH)
        return 5;
    if (fill_expected_image(pixels, argv[1]) != 0)
        return 6;
    pixels[(y0 + 64U) * I915_GPU_WIDTH + x0 + 63U] = 0xFF000001U;
    if (tk3d_verify_direct_scanout(&tk3d_direct_scanout_access) !=
            I915_TKERNEL_3D_ERR_MISMATCH)
        return 7;
    if (fill_expected_image(pixels, argv[1]) != 0)
        return 8;
    pixels[(y0 + 64U) * I915_GPU_WIDTH + x0 + 64U] ^= 0xFF000000U;
    if (tk3d_verify_direct_scanout(&tk3d_direct_scanout_access) != 0)
        return 9;
    if (fill_expected_image(pixels, argv[1]) != 0)
        return 10;
    tk3d_direct_scanout_access.pitch_bytes -= sizeof(uint32_t);
    if (tk3d_verify_direct_scanout(&tk3d_direct_scanout_access) !=
            I915_GPU_ENGINE_ERR_STATE)
        return 11;
    tk3d_direct_scanout_access.pitch_bytes += sizeof(uint32_t);
    test_generation++;
    if (tk3d_verify_direct_scanout(&tk3d_direct_scanout_access) !=
            I915_GPU_ENGINE_ERR_STATE)
        return 12;
    free(pixels);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-direct-scanout-oracle-") as temp:
            path = pathlib.Path(temp)
            viewport = bytearray(bytes((0, 0, 0, 0xFF)) * (512 * 512))
            expected_colored = 0

            def round_unorm8(numerator, denominator):
                value, remainder = divmod(numerator, denominator)
                if (remainder * 2 > denominator or
                        (remainder * 2 == denominator and value & 1)):
                    value += 1
                return value

            for y in range(64, 447):
                for x in range(64, min(447, 511 - y)):
                    lambda0 = 2 * (511 - x - y)
                    lambda1 = 2 * x - 127
                    lambda2 = 2 * y - 127
                    red = round_unorm8(255 * lambda0, 768)
                    green = round_unorm8(255 * lambda1, 768)
                    blue = round_unorm8(255 * lambda2, 768)
                    offset = (y * 512 + x) * 4
                    viewport[offset:offset + 4] = bytes(
                        (blue, green, red, 0xFF))
                    expected_colored += 1
            self.assertEqual(expected_colored, 73536)

            reference = path / "viewport.bin"
            reference.write_bytes(viewport)
            cfile, binary = path / "oracle.c", path / "oracle"
            cfile.write_text(harness)
            subprocess.run(
                ["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)],
                check=True)
            subprocess.run([str(binary), str(reference)], check=True)

    def test_direct_scanout_multi_coverage(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        expected = extract_function(
            source, "static uint32_t tk3d_direct_scanout_expected_pixel(")
        verifier = extract_function(source, "static int tk3d_verify_direct_scanout(")
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#define GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI 1
#include "i915_gpu_drv.h"
#include "i915_tkernel_3d_lib.h"
static struct i915_gpu_scanout_access tk3d_direct_scanout_access;
uint64_t i915_gpu_drv_get_generation(void) { return 7U; }
static void gpu_log(const char *text) { (void)text; }
static void gpu_engine_log_hex(const char *text, uint32_t value) {
    (void)text; (void)value;
}
''' + expected + verifier + r'''
int main(void) {
    uint32_t *pixels = calloc(I915_GPU_STRIDE * I915_GPU_HEIGHT, 1U);
    uint32_t x, y, t, counts[2] = {0U, 0U};
    uint32_t x0 = (I915_GPU_WIDTH - 512U) / 2U;
    uint32_t y0 = (I915_GPU_HEIGHT - 512U) / 2U;
    assert(pixels != NULL);
    tk3d_direct_scanout_access.base = pixels;
    tk3d_direct_scanout_access.generation = 7U;
    tk3d_direct_scanout_access.width = I915_GPU_WIDTH;
    tk3d_direct_scanout_access.height = I915_GPU_HEIGHT;
    tk3d_direct_scanout_access.pitch_bytes = I915_GPU_STRIDE;
    tk3d_direct_scanout_access.mapped_bytes = I915_GPU_STRIDE * I915_GPU_HEIGHT;
    for (t = 0U; t < 2U; t++)
        for (y = 0U; y < 159U; y++)
            for (x = 0U; x < 159U - y; x++) {
                uint32_t px = x0 + 64U + t * 224U + x;
                uint32_t py = y0 + 128U + y;
                pixels[py * I915_GPU_WIDTH + px] =
                    t == 0U ? 0x00C00000U : 0x0000A000U;
                counts[t]++;
            }
    assert(counts[0] == 12720U && counts[1] == 12720U);
    assert(tk3d_verify_direct_scanout(&tk3d_direct_scanout_access) == 0);
    /* A missing second triangle cannot pass on the first triangle's coverage. */
    for (y = 0U; y < 160U; y++)
        for (x = 0U; x < 160U; x++)
            pixels[(y0 + 128U + y) * I915_GPU_WIDTH + x0 + 288U + x] = 0U;
    assert(tk3d_verify_direct_scanout(&tk3d_direct_scanout_access) ==
        I915_TKERNEL_3D_ERR_MISMATCH);
    for (t = 0U; t < 2U; t++)
        for (y = 0U; y < 159U; y++)
            for (x = 0U; x < 159U - y; x++)
                pixels[(y0 + 128U + y) * I915_GPU_WIDTH +
                    x0 + 64U + t * 224U + x] =
                    t == 0U ? 0x00FF0000U : 0x0000FF00U;
    assert(tk3d_verify_direct_scanout(&tk3d_direct_scanout_access) == 0);
    pixels[(y0 + 128U) * I915_GPU_WIDTH + x0 + 64U] = 0x0000FF00U;
    assert(tk3d_verify_direct_scanout(&tk3d_direct_scanout_access) ==
        I915_TKERNEL_3D_ERR_MISMATCH);
    pixels[(y0 + 128U) * I915_GPU_WIDTH + x0 + 64U] = 0x00FF0000U;
    pixels[(y0 + 128U) * I915_GPU_WIDTH + x0 + 63U] = 0x00FF0000U;
    assert(tk3d_verify_direct_scanout(&tk3d_direct_scanout_access) ==
        I915_TKERNEL_3D_ERR_MISMATCH);
    pixels[(y0 + 128U) * I915_GPU_WIDTH + x0 + 63U] = 0U;
    pixels[I915_GPU_WIDTH + 1U] = 1U;
    assert(tk3d_verify_direct_scanout(&tk3d_direct_scanout_access) ==
        I915_TKERNEL_3D_ERR_MISMATCH);
    free(pixels);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-multi-coverage-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness)
            subprocess.run(
                ["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_direct_scanout_multi_preparation_and_capture(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        declaration = source.index("static const uint32_t tk3d_multi_vertices")
        vertices_start = source.rindex("#if GPU_TEST_3D_CONTEXT_TEST", 0, declaration)
        vertices_end = source.index("\n};", declaration) + len("\n};")
        vertices = source[vertices_start:vertices_end]
        streamout = extract_function(
            source, "static uint32_t tk3d_triangle_streamout_insert_dwords(")
        prepare = extract_function(source, "static int tk3d_prepare_multi_triangles(")
        capture = extract_function(
            source, "static int tk3d_verify_triangle_vertex_capture(")
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#define GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI 1
#include "i915_tkernel_3d_lib.h"
#define GPU_TEST_PAGE_SIZE 4096U
#define TK3D_VS_CAPTURE_BYTES 256U
#define TK3D_VS_CAPTURE_SENTINEL 0x7FC00001U
static struct {
    struct i915_tkernel_3d_rcs_vertex_payload vertex;
    struct i915_tkernel_3d_rcs_batch_plan plan;
} tk3d_triangle;
static void gpu_log(const char *text) { (void)text; }
''' + vertices + streamout + prepare + capture + r'''
int main(void) {
    static struct i915_tkernel_3d_rcs_staging staging;
    uint32_t captured[64], matched, guards, i, vertex, primitive;
    const uint32_t projected[6][2] = {
        {64U, 128U}, {224U, 128U}, {64U, 288U},
        {288U, 128U}, {448U, 128U}, {288U, 288U}
    };
    for (i = 0U; i < 6U; i++) {
        float x, y, w;
        memcpy(&x, &tk3d_multi_vertices[i][0], sizeof(x));
        memcpy(&y, &tk3d_multi_vertices[i][1], sizeof(y));
        memcpy(&w, &tk3d_multi_vertices[i][3], sizeof(w));
        assert(w == 1.0F);
        assert(x * 256.0F + 256.0F == projected[i][0]);
        assert(y * 256.0F + 256.0F == projected[i][1]);
    }
    tk3d_triangle.plan.spans[17].destination_dword = 100U;
    tk3d_triangle.plan.spans[19].destination_dword = 120U;
    staging.offsets[26] = 0x10000U;
    tk3d_triangle.vertex.offset = staging.offsets[26] + 128U;
    vertex = 100U + 8U + 50U;
    primitive = 120U + 9U + 50U;
    staging.words[20][vertex] = 0x78080003U;
    staging.words[20][vertex + 4U] = 96U;
    staging.words[20][primitive] = 0x7B000005U;
    staging.words[20][primitive + 2U] = 3U;
    assert(tk3d_prepare_multi_triangles(&staging) == 0);
    assert(staging.words[20][vertex + 4U] == 192U);
    assert(staging.words[20][primitive + 2U] == 6U);
    assert(memcmp(&staging.words[26][32], tk3d_multi_vertices, 192U) == 0);
    for (i = 0U; i < 64U; i++)
        captured[i] = TK3D_VS_CAPTURE_SENTINEL;
    memcpy(captured, tk3d_multi_vertices, 192U);
    assert(tk3d_verify_triangle_vertex_capture(captured, 64U, 192U,
        &tk3d_multi_vertices[0][0], 3U, &matched, &guards) == 0);
    assert(matched == 6U && guards == 0U);
    captured[40] ^= 1U;
    assert(tk3d_verify_triangle_vertex_capture(captured, 64U, 192U,
        &tk3d_multi_vertices[0][0], 3U, &matched, &guards) ==
        I915_TKERNEL_3D_ERR_MISMATCH);
    captured[40] ^= 1U;
    captured[48] = 0U;
    assert(tk3d_verify_triangle_vertex_capture(captured, 64U, 192U,
        &tk3d_multi_vertices[0][0], 3U, &matched, &guards) ==
        I915_TKERNEL_3D_ERR_MISMATCH);
    assert(guards == 1U);
    captured[48] = TK3D_VS_CAPTURE_SENTINEL;
    assert(tk3d_verify_triangle_vertex_capture(captured, 64U, 96U,
        &tk3d_multi_vertices[0][0], 3U, &matched, &guards) ==
        I915_TKERNEL_3D_ERR_MISMATCH);
    memcpy(&captured[24], &captured[0], 96U);
    assert(tk3d_verify_triangle_vertex_capture(captured, 64U, 192U,
        &tk3d_multi_vertices[0][0], 3U, &matched, &guards) ==
        I915_TKERNEL_3D_ERR_MISMATCH);
    /* A second preparation or an undersized vertex page is rejected. */
    assert(tk3d_prepare_multi_triangles(&staging) == I915_GPU_ENGINE_ERR_STATE);
    tk3d_triangle.vertex.offset = staging.offsets[26] + 4096U - 188U;
    assert(tk3d_prepare_multi_triangles(&staging) == I915_GPU_ENGINE_ERR_PARAM);
    assert(tk3d_prepare_multi_triangles(NULL) == I915_GPU_ENGINE_ERR_PARAM);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-multi-prepare-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness)
            subprocess.run(
                ["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_triangle_color_display_gate(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        function = extract_function(
            source, "static int tk3d_triangle_presentation_allowed(")
        main = r'''
int main(void) {
    if (!tk3d_triangle_presentation_allowed(1U, 1U, 0) ||
        tk3d_triangle_presentation_allowed(0U, 1U, 0) ||
        tk3d_triangle_presentation_allowed(1U, 0U, 0) ||
        tk3d_triangle_presentation_allowed(0U, 1U, -8) ||
        tk3d_triangle_presentation_allowed(1U, 0U, -8) ||
        tk3d_triangle_presentation_allowed(1U, 1U, -5) ||
        !tk3d_triangle_presentation_allowed(1U, 1U, -8))
        return 1;
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-triangle-display-gate-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "gate.c", path / "gate"
            cfile.write_text(
                "#include <stdint.h>\n"
                "#define I915_TKERNEL_3D_ERR_MISMATCH (-8)\n" + function + main)
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_reverse_red_mode_guards(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        guards = source[:source.index('#include "i915_tkernel_3d_lib.h"')]
        base = ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_REVERSE_RED",
                "GPU_TEST_3D_RCS_TRIANGLE_COLOR",
                "GPU_TEST_3D_RCS_TRIANGLE", "GPU_TEST_3D_RCS_STORE_ENTRY"]
        conflicts = ["GPU_TEST_3D_RCS_TRIANGLE_COLOR_SHIFT_X",
                     "GPU_TEST_3D_RCS_TRIANGLE_VARYING_HALF",
                     "GPU_TEST_3D_RCS_TRIANGLE_CONSTANT_HALF",
                     "GPU_TEST_3D_RCS_PRESENT", "GPU_TEST_3D_RCS_CUBE"]
        cases = [(base, True)]
        cases += [([flag for flag in base if flag != missing], False)
                  for missing in base[1:]]
        cases += [(base + [flag], False) for flag in conflicts]
        with tempfile.TemporaryDirectory(prefix="i915-reverse-red-guards-") as temp:
            cfile = pathlib.Path(temp) / "guards.c"
            cfile.write_text(guards)
            for flags, succeeds in cases:
                with self.subTest(flags=flags):
                    result = subprocess.run(
                        ["cc", "-E", "-I", str(ROOT), "-DI915_TKERNEL_3D_WITH_DISPLAY_DRIVER",
                         *[f"-D{flag}=1" for flag in flags], str(cfile)],
                        capture_output=True, text=True)
                    self.assertEqual(result.returncode == 0, succeeds, result.stderr)
                    if not succeeds:
                        self.assertIn("#error", result.stderr)

    def test_reverse_red_payload_preserves_positions_and_other_channels(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        coordinates_start = source.index("static int tk3d_rcs_coordinates(")
        coordinates_end = source.index("\nint i915_tkernel_3d_verify_rcs_coordinates(",
                                       coordinates_start)
        payload_start = source.index("static int tk3d_rcs_vertex_payload(")
        payload_end = source.index("\nint i915_tkernel_3d_build_rcs_vertex_payload(",
                                  payload_start)
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "i915_tkernel_3d_lib.h"
static void gpu_log(const char *text) { (void)text; }
static int gpu_engine_lrc_overlap(const void *a, size_t an,
    const void *b, size_t bn) {
    (void)a; (void)an; (void)b; (void)bn; return 0;
}
static uint32_t tk3d_smoke_missing(void) { return 0; }
int i915_tkernel_3d_build_rcs_shader_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *m,
    struct i915_tkernel_3d_rcs_shader_fields *f) {
    (void)m; (void)f; return 0;
}
int i915_tkernel_3d_build_rcs_vertex_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *m,
    struct i915_tkernel_3d_rcs_vertex_fields *f) {
    (void)m; memset(f, 0, sizeof(*f)); return 0;
}
int i915_tkernel_3d_verify_rcs_graphics_ppgtt_request(uint64_t g,
    const struct i915_gpu_engine_memory_plan *m,
    const struct i915_tkernel_3d_rcs_shader_metadata *s,
    const struct i915_gpu_engine_ppgtt_request *r) {
    (void)g; (void)m; (void)s; (void)r; return 0;
}
int i915_tkernel_3d_verify_rcs_viewport_ppgtt_request(uint64_t g,
    const struct i915_gpu_engine_memory_plan *m,
    const struct i915_tkernel_3d_rcs_shader_metadata *s,
    const struct i915_gpu_engine_ppgtt_request *r) {
    return i915_tkernel_3d_verify_rcs_graphics_ppgtt_request(g, m, s, r);
}
''' + source[coordinates_start:coordinates_end] + source[payload_start:payload_end] + r'''
int main(void) {
    struct i915_gpu_engine_memory_plan memory = {0};
    struct i915_gpu_engine_ppgtt_request request = {0};
    struct i915_tkernel_3d_rcs_shader_metadata metadata = {0};
    struct i915_tkernel_3d_rcs_vertex_payload payload;
    struct i915_tkernel_3d_rcs_coordinates coordinates;
    uint32_t profile, viewport, i, j;
    for (profile = 2; profile <= 3; profile++) {
        metadata.profile_version = profile;
        assert(i915_tkernel_3d_build_rcs_coordinates(&metadata, &coordinates) == 0);
        for (viewport = 0; viewport <= 1; viewport++) {
            assert(tk3d_rcs_vertex_payload(1, &memory, &metadata, &request,
                viewport, &payload, NULL) == 0);
            for (i = 0; i < 3; i++) {
                uint32_t stride = profile == 3U ? 8U : 4U;
                for (j = 0; j < 4; j++)
                    assert(payload.words[i * stride + j] ==
                        coordinates.clip_vertices[i][j]);
                assert(coordinates.clip_vertices[i][0] ==
                    (i == 1U ? 0x3F400000U : 0xBF400000U));
                if (profile == 3U) {
                    uint32_t red = i == 0U ? 0x3F800000U : 0U;
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_REVERSE_RED
                    red = i == 0U ? 0U : 0x3F800000U;
#endif
                    assert(payload.words[i * 8U + 4U] == red);
                    assert(payload.words[i * 8U + 5U] ==
                        (i == 1U ? 0x3F800000U : 0U));
                    assert(payload.words[i * 8U + 6U] ==
                        (i == 2U ? 0x3F800000U : 0U));
                    assert(payload.words[i * 8U + 7U] == 0x3F800000U);
                }
            }
            assert(tk3d_rcs_vertex_payload(1, &memory, &metadata, &request,
                viewport, NULL, &payload) == 0);
            payload.words[profile == 3U ? 4U : 0U] ^= 1U;
            assert(tk3d_rcs_vertex_payload(1, &memory, &metadata, &request,
                viewport, NULL, &payload) != 0);
        }
    }
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-reverse-red-payload-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness)
            for reverse in (0, 1):
                subprocess.run(
                    ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                     f"-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_REVERSE_RED={reverse}",
                     "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
                subprocess.run([str(binary)], check=True)

    def test_triangle_horizontal_shift_coordinates(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        start = source.index("static int tk3d_rcs_coordinates(")
        end = source.index("\nint i915_tkernel_3d_build_rcs_coordinates(", start)
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "i915_tkernel_3d_lib.h"
static void gpu_log(const char *text) { (void)text; }
static int gpu_engine_lrc_overlap(const void *a, size_t an,
    const void *b, size_t bn) {
    (void)a; (void)an; (void)b; (void)bn; return 0;
}
int i915_tkernel_3d_build_rcs_shader_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_shader_fields *fields) {
    (void)metadata; (void)fields; return 0;
}
static uint32_t tk3d_smoke_missing(void) { return 0; }
''' + source[start:end] + r'''
int main(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = {0};
    struct i915_tkernel_3d_rcs_coordinates coordinates;
    float position, scale, center;
    uint32_t i;
    assert(tk3d_rcs_coordinates(&metadata, &coordinates, NULL) == 0);
    memcpy(&scale, &coordinates.viewport_words[0], sizeof(scale));
    memcpy(&center, &coordinates.viewport_words[3], sizeof(center));
    for (i = 0; i < 3; i++) {
        memcpy(&position, &coordinates.clip_vertices[i][0], sizeof(position));
        assert(position * scale + center ==
            (i == 1U ? 56.0f : 8.0f) + GPU_TEST_3D_RCS_TRIANGLE_COLOR_SHIFT_X);
        assert(coordinates.clip_vertices[i][1] ==
            (i == 2U ? 0x3F400000U : 0xBF400000U));
        assert(coordinates.clip_vertices[i][2] == 0U);
        assert(coordinates.clip_vertices[i][3] == 0x3F800000U);
    }
    assert(tk3d_rcs_coordinates(&metadata, NULL, &coordinates) == 0);
    coordinates.clip_vertices[0][0] ^= 1U;
    assert(tk3d_rcs_coordinates(&metadata, NULL, &coordinates) != 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-shift-coordinates-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness)
            for shift in (0, 1):
                subprocess.run(
                    ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                     f"-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_SHIFT_X={shift}",
                     "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
                subprocess.run([str(binary)], check=True)

    def test_triangle_streamout_pitch_uses_the_streamout_state_packet(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        self.assertIn(
            "tk3d_build_triangle_streamout_state(metadata->profile_version,",
            source)
        self.assertNotIn("staging->words[20][j + 3U] = 32U;", source)

    def test_triangle_streamout_declaration_layout(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        start = source.index("static int tk3d_build_triangle_streamout_declarations(")
        end = source.index("\n#if !GPU_TEST_3D_RCS_CUBE\nstatic int tk3d_verify_triangle_vertex_capture(", start)
        helper = source[start:end]
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "i915_tkernel_3d_lib.h"
'''
        harness += helper + r'''
int main(void) {
    uint32_t words[8], written, i;
    const uint32_t profile2[5] = {0x79170003U, 1U, 1U, 0x1FU, 0U};
    const uint32_t profile3[7] = {0x79170005U, 1U, 2U, 0x1FU, 0U, 0x2FU, 0U};
    const uint32_t state2[5] = {0x781E0003U, 0x82000000U, 0U, 16U, 0U};
    const uint32_t state3[5] = {0x781E0003U, 0x82000000U, 1U, 32U, 0U};
    assert(tk3d_triangle_streamout_insert_dwords(2U) == 48U);
    assert(tk3d_triangle_streamout_insert_dwords(3U) == 50U);
    assert(tk3d_triangle_streamout_insert_dwords(4U) == 0U);
    for (i = 0; i < 8; i++) words[i] = 0xDEADBEEFU;
    assert(tk3d_build_triangle_streamout_declarations(2U, words, 8U, &written) == 0);
    assert(written == 5U);
    for (i = 0; i < 5; i++) assert(words[i] == profile2[i]);
    for (i = 0; i < 8; i++) words[i] = 0xDEADBEEFU;
    assert(tk3d_build_triangle_streamout_declarations(3U, words, 8U, &written) == 0);
    assert(written == 7U);
    for (i = 0; i < 7; i++) assert(words[i] == profile3[i]);
    for (i = 0; i < 8; i++) words[i] = 0xDEADBEEFU;
    written = 99U;
    assert(tk3d_build_triangle_streamout_declarations(3U, words, 6U, &written) != 0);
    assert(written == 99U);
    assert(tk3d_build_triangle_streamout_declarations(4U, words, 8U, &written) != 0);
    for (i = 0; i < 8; i++) assert(words[i] == 0xDEADBEEFU);
    assert(tk3d_build_triangle_streamout_state(2U, words, 8U, &written) == 0);
    assert(written == 5U);
    for (i = 0; i < 5; i++) assert(words[i] == state2[i]);
    assert(tk3d_build_triangle_streamout_state(3U, words, 8U, &written) == 0);
    assert(written == 5U);
    for (i = 0; i < 5; i++) assert(words[i] == state3[i]);
    for (i = 0; i < 8; i++) words[i] = 0xDEADBEEFU;
    written = 99U;
    assert(tk3d_build_triangle_streamout_state(3U, words, 4U, &written) != 0);
    assert(written == 99U);
    assert(tk3d_build_triangle_streamout_state(4U, words, 8U, &written) != 0);
    for (i = 0; i < 8; i++) assert(words[i] == 0xDEADBEEFU);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-streamout-decl-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness)
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_triangle_vertex_streamout_capture_verification(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        start = source.index("#if !GPU_TEST_3D_RCS_CUBE\nstatic int tk3d_verify_triangle_vertex_capture(")
        end = source.index("\nstatic int tk3d_prepare_triangle(", start)
        helper = source[start:end]
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include "i915_tkernel_3d_lib.h"
#define TK3D_VS_CAPTURE_BYTES 256U
#define TK3D_VS_CAPTURE_SENTINEL 0x7FC00001U
'''
        harness += helper + r'''
int main(void) {
    uint32_t expected[24], capture[64], matched, guards, i;
    for (i = 0; i < 24; i++)
        expected[i] = 0x3F000000U + i;
    for (i = 0; i < 64; i++)
        capture[i] = TK3D_VS_CAPTURE_SENTINEL;
    for (i = 0; i < 12; i++)
        capture[i] = expected[i];
    assert(tk3d_verify_triangle_vertex_capture(capture, 64U, 48U, expected,
        2U, &matched, &guards) == 0);
    assert(matched == 3U && guards == 0U);
    for (i = 0; i < 64; i++)
        capture[i] = TK3D_VS_CAPTURE_SENTINEL;
    for (i = 0; i < 8; i++) {
        capture[i] = expected[16U + i];
        capture[8U + i] = expected[i];
        capture[16U + i] = expected[8U + i];
    }
    assert(tk3d_verify_triangle_vertex_capture(capture, 64U, 96U, expected,
        3U, &matched, &guards) == 0);
    assert(matched == 3U && guards == 0U);
    capture[4] ^= 1U;
    assert(tk3d_verify_triangle_vertex_capture(capture, 64U, 96U, expected,
        3U, &matched, &guards) == I915_TKERNEL_3D_ERR_MISMATCH);
    assert(matched == 2U);
    capture[4] ^= 1U;
    capture[24] = 0U;
    assert(tk3d_verify_triangle_vertex_capture(capture, 64U, 96U, expected,
        3U, &matched, &guards) == I915_TKERNEL_3D_ERR_MISMATCH);
    assert(guards == 1U);
    assert(tk3d_verify_triangle_vertex_capture(capture, 63U, 96U, expected,
        3U, &matched, &guards) == I915_GPU_ENGINE_ERR_PARAM);
    assert(tk3d_verify_triangle_vertex_capture(capture, 64U, 48U, expected,
        4U, &matched, &guards) == I915_GPU_ENGINE_ERR_PARAM);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-vertex-capture-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness)
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_triangle_vertex_payload_staging_copy(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        start = source.index("static int tk3d_stage_triangle_vertex_payload(")
        end = source.index("\nstatic int tk3d_build_triangle_streamout_declarations(", start)
        helper = source[start:end]
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "i915_tkernel_3d_lib.h"
'''
        harness += helper + r'''
int main(void) {
    struct i915_tkernel_3d_rcs_vertex_payload payload;
    uint32_t destination[24];
    uint32_t i;
    memset(&payload, 0, sizeof(payload));
    for (i = 0; i < 24; i++) {
        payload.words[i] = i + 1U;
        destination[i] = 0xDEADBEEFU;
    }
    assert(tk3d_stage_triangle_vertex_payload(destination, 24U, &payload, 2U) == 0);
    for (i = 0; i < 12; i++)
        assert(destination[i] == i + 1U);
    for (; i < 24; i++)
        assert(destination[i] == 0xDEADBEEFU);
    assert(tk3d_stage_triangle_vertex_payload(destination, 24U, &payload, 3U) == 0);
    for (i = 0; i < 24; i++)
        assert(destination[i] == i + 1U);
    for (i = 0; i < 24; i++)
        destination[i] = 0xDEADBEEFU;
    assert(tk3d_stage_triangle_vertex_payload(destination, 23U, &payload, 3U) != 0);
    assert(tk3d_stage_triangle_vertex_payload(destination, 24U, &payload, 4U) != 0);
    for (i = 0; i < 24; i++)
        assert(destination[i] == 0xDEADBEEFU);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-vertex-staging-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness)
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_bounded_rotation_playback(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        start = source.index("    if (tk_get_tim(&playback_start)")
        end = source.index('\n#else\n            "visual confirmation required, clearing cube', start)
        playback = source[start:end]
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "i915_tkernel_3d_config.h"
#define E_OK 0
#define I915_GPU_ENGINE_ERR_OS -3
#define I915_GPU_ENGINE_ERR_MMIO -4
#define GPU_TEST_REG_GEN12_RING_FAULT 0xCEC4U
#define TK3D_ROTATE_FRAMES 8U
#define TK3D_ROTATE_COLUMNS 4U
#define TK3D_ROTATE_WIDTH 1024U
#define TK3D_ROTATE_TILE_HEIGHT 256U
#define TK3D_ROTATE_TILE_WIDTH 256U
typedef struct { uint32_t lo; } SYSTIM;
static uint32_t pixels[512U * 512U], atlas[1024U * 512U];
static uint32_t clock_ms, start_ms, elapsed_ms, held_frames, fault_reads;
static unsigned presents, vblanks, clocks, errors;
static int scenario, gpu_device;
static void gpu_log(const char *s) {
    if (strstr(s, "ERROR:")) errors++;
}
static void gpu_engine_log_hex(const char *s, uint32_t value) {
    if (!strcmp(s, "rotation playback elapsed ms")) elapsed_ms = value;
    if (!strcmp(s, "rotation playback held frames")) held_frames = value;
}
static uint32_t gpu_test_read_reg(const void *device, uint32_t offset) {
    assert(device == &gpu_device && offset == 0xCEC4U);
    fault_reads++;
    return scenario == 4 ? 1U : 0U;
}
static int tk_get_tim(SYSTIM *time) {
    clocks++;
    if ((scenario == 1 && clocks == 2U) ||
        (scenario == 6 && clocks == GPU_TEST_3D_ROTATE_PLAYBACK_MS / 125U + 2U))
        return -1;
    time->lo = clock_ms;
    return 0;
}
static int tk_dly_tsk(int ms) {
    assert(ms == 125);
    if (scenario == 2) return -1;
    clock_ms += (uint32_t)ms;
    return 0;
}
static int i915_gpu_drv_present(void) {
    uint32_t frame;
    presents++;
    frame = presents % 8U;
    assert(pixels[0] == frame && pixels[512U * 512U - 1U] == frame);
    return scenario == 3 ? -5 : 0;
}
static int i915_gpu_drv_wait_vblank(unsigned timeout) {
    assert(timeout == 100U);
    vblanks++;
    return scenario == 5 ? -6 : 0;
}
static int run(void) {
    uint32_t playback, x, y, top = 0U, left = 0U;
    const uint32_t playback_frames = GPU_TEST_3D_ROTATE_PLAYBACK_MS / 125U;
    SYSTIM playback_start, playback_now;
    struct { unsigned stride; } area = {512U * 4U};
    uint32_t *framebuffer = pixels;
    const uint32_t *target = atlas;
    int result;
''' + playback + r'''
    return 0;
}
int main(int argc, char **argv) {
    unsigned x, y;
    int result;
    assert(argc == 2);
    scenario = atoi(argv[1]);
    start_ms = scenario == 7 ? 0xFFFFFF00U : 0U;
    clock_ms = start_ms;
    for (y = 0U; y < 512U; y++)
        for (x = 0U; x < 1024U; x++)
            atlas[y * 1024U + x] = y / 256U * 4U + x / 256U;
    result = run();
    if (scenario == 0 || scenario == 7) {
        assert(result == 0 && !errors);
        assert(elapsed_ms == GPU_TEST_3D_ROTATE_PLAYBACK_MS);
        assert(clock_ms - start_ms == GPU_TEST_3D_ROTATE_PLAYBACK_MS);
        assert(held_frames == GPU_TEST_3D_ROTATE_PLAYBACK_MS / 125U);
        assert(presents == held_frames - 1U && vblanks == presents);
        assert(fault_reads == (held_frames + 479U) / 480U);
    } else {
        assert(result != 0 && errors == 1U && !elapsed_ms);
        if (scenario == 1 || scenario == 2) assert(!presents);
        if (scenario == 3) assert(presents == 1U && !vblanks);
        if (scenario == 5) assert(presents == 1U && vblanks == 1U);
        if (scenario == 4) assert(fault_reads == 1U);
    }
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-playback-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness)
            for duration in (5000, 600000):
                flags = ["-DGPU_TEST_3D_CUBE_ROTATE_HIRES=1",
                         f"-DGPU_TEST_3D_ROTATE_PLAYBACK_MS={duration}"]
                subprocess.run(
                    ["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                     "-I", str(ROOT), *flags, str(cfile), "-o", str(binary)], check=True)
                for scenario in range(8):
                    with self.subTest(duration=duration, scenario=scenario):
                        subprocess.run([str(binary), str(scenario)], check=True, timeout=60)
            for value, mode, succeeds in (
                    (125, True, True), (600000, True, True),
                    (0, True, False), (126, True, False),
                    (600125, True, False), (600000, False, False)):
                flags = [f"-DGPU_TEST_3D_ROTATE_PLAYBACK_MS={value}"]
                if mode:
                    flags.append("-DGPU_TEST_3D_CUBE_ROTATE_HIRES=1")
                result = subprocess.run(
                    ["cc", "-E", "-x", "c", "-I", str(ROOT), *flags, "-"],
                    input='#include "i915_tkernel_3d_config.h"\n',
                    text=True, capture_output=True)
                self.assertEqual(result.returncode == 0, succeeds, result.stderr)

    def test_firmware_observation_two_passes(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        start = source.index("static int tk3d_log_firmware(void)")
        end = source.index("static int tk3d_restore_rcs_stop(void)", start)
        fragment = source[start:end]
        self.assertNotIn("gpu_test_write", fragment)
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "i915_gpu_engine.h"
static int gpu_device, wake_error, lost_wake;
static unsigned reads, checks, observed, errors;
static int bad_index = -1, change_index = -1;
static uint32_t values[3];
static int tk3d_require_wake(void) {
    checks++;
    return wake_error ? wake_error : (lost_wake && checks == 2 ? -5 : 0);
}
static uint32_t gpu_test_read_reg(const void *device, uint32_t offset) {
    static const uint32_t offsets[3] = {0xC000, 0xC314, 0xC1DC};
    unsigned index = reads++;
    assert(device == &gpu_device && index < 6);
    assert(offset == offsets[index % 3]);
    if ((int)index == bad_index) return UINT32_MAX;
    return values[index % 3] ^
        ((index >= 3 && (int)(index % 3) == change_index) ? 1U : 0U);
}
static void gpu_engine_log_hex(const char *name, uint32_t value) {
    assert(name != 0);
    if (strstr(name, " observed") != 0) {
        assert(value == (values[observed] & 1U));
        observed++;
    }
}
static void gpu_log(const char *message) {
    if (strstr(message, "ERROR:") != 0) errors++;
}
'''
        cases = r'''
int main(void) {
    int i;
    for (i = 0; i < 2; i++) {
        reads = checks = observed = errors = 0;
        values[0] = values[1] = values[2] = (uint32_t)i;
        assert(tk3d_log_firmware() == 0);
        assert(reads == 6 && checks == 2 && observed == 3 && !errors);
    }
    for (i = 0; i < 6; i++) {
        reads = checks = observed = errors = 0;
        bad_index = i;
        assert(tk3d_log_firmware() == I915_GPU_ENGINE_ERR_MMIO);
        assert(reads == (unsigned)i + 1 && observed == 0 && errors == 1);
    }
    bad_index = -1;
    for (i = 0; i < 3; i++) {
        reads = checks = observed = errors = 0;
        change_index = i;
        assert(tk3d_log_firmware() == I915_GPU_ENGINE_ERR_BUSY);
        assert(reads == 6 && checks == 2 && observed == 0 && errors == 1);
    }
    change_index = -1;
    reads = checks = observed = 0;
    wake_error = -9;
    assert(tk3d_log_firmware() == -9 && reads == 0 && observed == 0);
    wake_error = 0;
    checks = 0; lost_wake = 1;
    assert(tk3d_log_firmware() == -5 && reads == 6 && observed == 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-firmware-observe-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness + fragment + cases)
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def i386_harness(self):
        return r'''
#include <stddef.h>
#include <stdint.h>
#include "i915_tkernel_3d_config.h"
#include "i915_gpu_engine.h"
#include "i915_gpu_drv.h"
#define I915_TKERNEL_3D_WITH_DISPLAY_DRIVER
#define GPU_ENGINE_FORCEWAKE_ACK_GT 0x130044U
#define GPU_ENGINE_FORCEWAKE_GT 0xA188U
#define GPU_TEST_REG_GEN12_RING_FAULT 0xCEC4U
#define GPU_TEST_VENDOR_INTEL 0x8086U
#define GPU_TEST_DEVICE_ADL_N 0x46D2U
#define GPU_ENGINE_GFX_FLSH_CNTL 0x101008U
#define GPU_ENGINE_GFX_FLSH_ENABLE 1U
extern struct {
    uint32_t vendor_id, device_id;
    void *bar0_virt;
    unsigned bus, device, function;
} gpu_device;
extern int gpu_device_ready;
void gpu_log(const char *);
int i915_gpu_drv_lock(void);
void i915_gpu_drv_unlock(void);
uint64_t i915_gpu_drv_get_generation(void);
uint32_t gpu_test_read_reg(const void *, uint32_t);
void gpu_engine_log_hex(const char *, uint32_t);
void *memset(void *, int, size_t);
void *memcpy(void *, const void *, size_t);
int memcmp(const void *, const void *, size_t);
static int gpu_engine_3d_forcewake_pending;
static int gpu_engine_reset_recovery, gpu_display_started;
#define E_OK 0
typedef struct { uint32_t lo; } SYSTIM;
int tk_get_tim(SYSTIM *);
int tk_dly_tsk(int);
void gpu_test_write_reg(const void *, uint32_t, uint32_t);
uint32_t gpu_pci_read32(unsigned, unsigned, unsigned, uint32_t);
#if GPU_TEST_3D_RCS_TRIANGLE_MSAA2 || \
    (defined(GPU_TEST_3D_CUBE_HIRES) && GPU_TEST_3D_CUBE_HIRES) || \
    (defined(GPU_TEST_3D_RCS_TRIANGLE_COLOR) && GPU_TEST_3D_RCS_TRIANGLE_COLOR) || \
    (defined(GPU_TEST_3D_RCS_TRIANGLE_VARYING_HALF) && \
     GPU_TEST_3D_RCS_TRIANGLE_VARYING_HALF) || \
    (defined(GPU_TEST_3D_RCS_TRIANGLE_CONSTANT_HALF) && \
     GPU_TEST_3D_RCS_TRIANGLE_CONSTANT_HALF)
static int gpu_engine_lifecycle_guard(enum i915_gpu_lifecycle_operation operation) {
    (void)operation; return 0;
}
static uint32_t gpu_engine_mocs_offset(uint32_t index) {
    return index < I915_GPU_ENGINE_MOCS_ENTRIES ?
        0x4000U + index * 4U :
        0xB020U + (index - I915_GPU_ENGINE_MOCS_ENTRIES) * 4U;
}
static int gpu_engine_map_dma_cpu(volatile uint8_t **cpu_base) {
    if (cpu_base == NULL) return I915_GPU_ENGINE_ERR_PARAM;
    *cpu_base = (volatile uint8_t *)(uintptr_t)I915_GPU_ENGINE_ACRN_DMA_BASE;
    return 0;
}
#endif
#include "i915_tkernel_3d_config.h"
#include "i915_tkernel_3d_lib.c"
typedef char pointer_must_be_32_bit[sizeof(uintptr_t) == 4 ? 1 : -1];
'''

    def test_runtime_msaa2_raster_reference(self):
        harness = self.i386_harness().replace(
            "typedef char pointer_must_be_32_bit[sizeof(uintptr_t) == 4 ? 1 : -1];", "")
        harness = '#define GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME 1\n' + harness
        harness += r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
void gpu_log(const char *s) { (void)s; }
void gpu_engine_log_hex(const char *s, uint32_t v) { (void)s; (void)v; }
int main(int argc, char **argv) {
    struct i915_tkernel_3d_triangle_input t;
    uint32_t i;
    assert(argc == 10);
    for (i = 0U; i < 3U; i++) {
        t.vertices[i].x_q16_16 = (uint32_t)strtoul(argv[1U + i * 3U], NULL, 10);
        t.vertices[i].y_q16_16 = (uint32_t)strtoul(argv[2U + i * 3U], NULL, 10);
        t.vertices[i].z_q16_16 = 0U;
        t.vertices[i].rgb8 = (uint32_t)strtoul(argv[3U + i * 3U], NULL, 10);
    }
    assert(tk3d_runtime_build_oracle(&t, 1U, 0) == 0);
    assert(fwrite(tk3d_runtime_triangle_pixels, sizeof(uint32_t),
        512U * 512U, stdout) == 512U * 512U);
    return 0;
}
'''
        triangles = [
            [(514 * 1024, 579 * 1024, 0x000000),
             (3046 * 1024, 1025 * 1024, 0x001CBAA0),
             (1257 * 1024, 3229 * 1024, 0x00A6D4EC)],
            [(514 * 1024, 579 * 1024, 0xFD2020),
             (3046 * 1024, 1025 * 1024, 0xFD2020),
             (1257 * 1024, 3229 * 1024, 0xFD2020)],
            [(0, 0, 0xC83216), (12 * 8192, 3 * 8192, 0x20EC6A),
             (2 * 8192, 10 * 8192, 0x7220FA)],
            [(3 * 8192 + 1024, 2 * 8192 + 2048, 0xE22040),
             (4 * 8192 + 2048, 2 * 8192 + 6144, 0x18C060),
             (4 * 8192, 3 * 8192 + 2048, 0x44A0F0)],
            [(0, 0, 0x102040), (512 * 8192, 0, 0xE08060),
             (512 * 8192, 512 * 8192, 0x00F0D0)],
        ]
        triangles.append([
            (518 * 1024, 583 * 1024, 0x000000),
            (3050 * 1024, 1029 * 1024, 0x001CBAA0),
            (1261 * 1024, 3233 * 1024, 0x00A6D4EC),
        ])
        triangles.append([
            (518 * 1024, 579 * 1024, 0x000000),
            (3050 * 1024, 1025 * 1024, 0x001CBAA0),
            (1261 * 1024, 3229 * 1024, 0x00A6D4EC),
        ])
        triangles.append([
            (518 * 1024, 583 * 1024, 0x00E1A040),
            (3050 * 1024, 1029 * 1024, 0x00E1A040),
            (1261 * 1024, 3233 * 1024, 0x00E1A040),
        ])
        triangles.append([
            (514 * 1024, 583 * 1024, 0x000000),
            (3046 * 1024, 1029 * 1024, 0x001CBAA0),
            (1257 * 1024, 3233 * 1024, 0x00A6D4EC),
        ])
        triangles.append([
            (514 * 1024, 583 * 1024, 0x000000),
            (3046 * 1024, 1029 * 1024, 0x0000A0),
            (1257 * 1024, 3233 * 1024, 0x0000EC),
        ])
        triangles.append([triangles[0][0], triangles[0][2], triangles[0][1]])

        def edge(a, b, x, y):
            return (b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])

        def round_even(n, d):
            q, r = divmod(n, d)
            return q + (2 * r > d or (2 * r == d and q % 2 == 1))

        def expected(vertices, x, y):
            area = edge(vertices[0], vertices[1], *vertices[2][:2])
            sign = 1 if area > 0 else -1
            pairs = [(vertices[1], vertices[2]), (vertices[2], vertices[0]),
                     (vertices[0], vertices[1])]
            def inside(px, py):
                for a, b in pairs:
                    value = sign * edge(a, b, px, py)
                    dx, dy = sign * (b[0] - a[0]), sign * (b[1] - a[1])
                    if value < 0 or (value == 0 and not (dy < 0 or (dy == 0 and dx > 0))):
                        return False
                return True
            cx, cy = x * 8192 + 4096, y * 8192 + 4096
            hits = sum(inside(cx + d, cy + d) for d in (-2048, 2048))
            if not hits:
                return 0xFF111010
            weights = [sign * edge(a, b, cx, cy) for a, b in pairs]
            pixel = 0xFF000000
            for shift, background in ((0, 16), (8, 16), (16, 17)):
                value = sum(w * ((v[2] >> shift) & 255)
                            for w, v in zip(weights, vertices))
                value = max(0, min(value, abs(area) * 255))
                color = round_even(value, abs(area))
                if hits == 1:
                    color = (color + background) // 2
                pixel |= color << shift
            return pixel

        with tempfile.TemporaryDirectory(prefix="i915-runtime-msaa2-oracle-") as temp:
            cfile, binary = pathlib.Path(temp) / "test.c", pathlib.Path(temp) / "test"
            cfile.write_text(with_engine_support(harness))
            subprocess.run(
                ["cc", "-std=gnu89", "-O2", "-ffunction-sections", "-fdata-sections",
                 "-I", str(ROOT), str(cfile), "-Wl,--gc-sections", "-o", str(binary)],
                check=True)
            subpixel_color_reference = None
            for triangle_index, triangle in enumerate(triangles):
                with self.subTest(triangle=triangle):
                    output = subprocess.check_output(
                        [str(binary), *[str(n) for vertex in triangle for n in vertex]])
                    self.assertEqual(len(output), 512 * 512 * 4)
                    if triangle_index == 0:
                        subpixel_color_reference = output
                    elif triangle_index == len(triangles) - 1:
                        self.assertEqual(output, subpixel_color_reference)
                    actual = struct.unpack("<262144I", output)
                    for y in range(512):
                        for x in range(512):
                            self.assertEqual(actual[y * 512 + x], expected(triangle, x, y),
                                             (triangle, x, y))

    def test_msaa2_two_pass_preparation(self):
        harness = self.i386_harness().replace(
            "typedef char pointer_must_be_32_bit[sizeof(uintptr_t) == 4 ? 1 : -1];", "")
        harness = '#define GPU_TEST_3D_RCS_TRIANGLE_MSAA2 1\n' + harness
        harness += r'''
#include <assert.h>
#include <stdio.h>
void gpu_log(const char *s) { fputs(s, stderr); }
void gpu_engine_log_hex(const char *s, uint32_t v) { fprintf(stderr, "%s: %x\n", s, v); }
static struct i915_gpu_engine_memory_plan memory;
static struct i915_gpu_engine_ppgtt_request request;
static struct i915_gpu_engine_ppgtt_image ppgtt;
static struct i915_tkernel_3d_rcs_smoke smoke;
static struct i915_gpu_engine_ggtt_image ggtt;
static struct i915_tkernel_3d_rcs_staging staging;
static uint32_t dma[I915_GPU_ENGINE_ACRN_DMA_BYTES / 4U];
int main(void) {
    uint32_t draw, n, capture, vb, sample, raster, binding, i, x, y, page;
    uint32_t count, expected;
    volatile uint32_t *target, *scratch;
    assert(tk3d_prepare_rcs_smoke(1U, &memory, &request, &ppgtt,
        &smoke, &ggtt, &staging) == 0);
    assert(tk3d_prepare_triangle(1U, &memory, &staging) == 0);
    capture = tk3d_triangle_streamout_insert_dwords(2U);
    draw = tk3d_triangle.plan.spans[19].destination_dword + 9U + capture;
    vb = tk3d_triangle.plan.spans[17].destination_dword + 8U + capture;
    sample = tk3d_triangle.plan.spans[8].destination_dword + 8U;
    raster = tk3d_triangle.plan.spans[13].destination_dword + 12U + capture;
    binding = tk3d_triangle.plan.spans[7].destination_dword + 10U;
    staging.words[20][draw + 3U] = 1U;
    assert(tk3d_prepare_msaa2(1U, &memory, &staging) == I915_GPU_ENGINE_ERR_STATE);
    staging.words[20][draw + 3U] = 0U;
    assert(tk3d_prepare_msaa2(1U, &memory, &staging) == 0);
    assert(tk3d_msaa2.request.mapping_count == 776U);
    for (page = 0U; page < I915_GPU_ENGINE_PPGTT_TABLES; page++)
        for (i = 0U; i < 512U; i++) {
            uint64_t word = staging.words[27U + page][i * 2U] |
                ((uint64_t)staging.words[27U + page][i * 2U + 1U] << 32);
            assert(word == tk3d_msaa2.ppgtt.tables[page][i]);
        }
    assert(tk3d_triangle.viewport.words[
        tk3d_triangle.viewport.candidate.viewport_offset / 4U] == 0x43800000U);
    assert(memcmp(&tk3d_triangle.graphics.words[0][tk3d_msaa2.shaders.ps_ksp[0] / 4U],
        tk3d_msaa2_resolve_ps, sizeof(tk3d_msaa2_resolve_ps)) == 0);
    n = (tk3d_triangle.vertex.offset - staging.offsets[26]) / 4U + 12U;
    assert(staging.words[26][n] == 0xBF800000U);
    assert(staging.words[26][n + 4U] == 0x40400000U);
    assert(staging.words[26][n + 9U] == 0x40400000U);
    assert(staging.words[20][vb + 4U] == 96U);
    assert(staging.words[20][sample + 1U] == 2U);
    assert(staging.words[20][sample + 3U] == 3U);
    assert(staging.words[20][raster + 1U] & (1U << 12));
    assert(staging.words[20][binding + 1U] ==
        tk3d_msaa2.binding.render_ps_pointer_words[1]);
    n = draw + 7U;
    for (i = 0U; i < 12U; i++)
        assert(staging.words[20][n++] ==
            (tk3d_msaa2.transition.words[i / 6U][i % 6U] | (i == 1U ? 1U << 7 : 0U)));
    assert(staging.words[20][n] == 0x781E0003U);
    n += 5U;
    assert(staging.words[20][n] == 0x780D0000U);
    assert(staging.words[20][n + 1U] == 0U);
    assert(staging.words[20][n + 3U] == 1U);
    n += 4U;
    assert(!(staging.words[20][n + 1U] & (1U << 12)));
    n += 5U;
    assert(staging.words[20][n + 1U] == tk3d_msaa2.binding.ps_pointer_words[1]);
    n += 8U;
    for (i = 0U; i < 23U; i++)
        assert(staging.words[20][n++] == tk3d_msaa2.shader.words[i]);
    assert(staging.words[20][n] == 0x7B000005U);
    assert(staging.words[20][n + 2U] == 3U);
    assert(staging.words[20][n + 3U] == 3U);
    n += 7U;
    assert(staging.words[20][n] == 0x7A000004U);
    assert(staging.words[20][n + 13U - 1U] == 0x05000000U);
    dma[tk3d_msaa2.surface.source_offset / 4U - 1U] = 0x12345678U;
    dma[tk3d_msaa2.surface.resolve_offset / 4U - 1U] = 0x87654321U;
    tk3d_msaa2.surface.source_bytes--;
    assert(tk3d_initialize_msaa2_surfaces((volatile uint8_t *)dma, &memory) ==
        I915_GPU_ENGINE_ERR_PARAM);
    tk3d_msaa2.surface.source_bytes++;
    assert(tk3d_initialize_msaa2_surfaces((volatile uint8_t *)dma, &memory) == 0);
    assert(dma[tk3d_msaa2.surface.source_offset / 4U - 1U] == 0x12345678U);
    assert(dma[tk3d_msaa2.surface.resolve_offset / 4U - 1U] == 0x87654321U);
    for (i = 0U; i < tk3d_msaa2.surface.source_bytes / 4U; i++)
        assert(dma[tk3d_msaa2.surface.source_offset / 4U + i] ==
            0xFF111010U);
    for (i = 0U; i < tk3d_msaa2.surface.resolve_bytes / 4U; i++)
        assert(dma[tk3d_msaa2.surface.resolve_offset / 4U + i] ==
            0xFF111010U);
    target = dma + tk3d_msaa2.surface.resolve_offset / 4U;
    scratch = dma + tk3d_triangle.sync.scratch_offset / 4U;
    for (i = 0U; i < TK3D_VS_CAPTURE_BYTES / 4U; i++)
        scratch[TK3D_VS_CAPTURE_OFFSET / 4U + i] = TK3D_VS_CAPTURE_SENTINEL;
    for (i = 0U; i < 12U; i++)
        scratch[TK3D_VS_CAPTURE_OFFSET / 4U + i] = tk3d_triangle.vertex.words[i];
    scratch[TK3D_VS_CAPTURE_COUNTER / 4U] = 48U;
    for (y = 0U; y < 512U; y++) {
        for (x = 0U; x < 512U; x++) {
            uint32_t qx = x * 4U, qy = y * 4U;
            uint32_t hits = (qx + 3U >= 256U && qy + 3U >= 256U &&
                             qx + qy + 6U < 2048U) +
                            (qx + 1U >= 256U && qy + 1U >= 256U &&
                             qx + qy + 2U < 2048U);
            expected = hits == 2U ? I915_TKERNEL_3D_TEST_COLOR :
                (hits == 1U ? 0xFF880808U : 0xFF111010U);
            assert(tk3d_msaa2_expected_pixel(x, y, &count) == expected);
            assert(count == hits);
            target[y * 512U + x] = expected;
        }
    }
    assert(tk3d_verify_triangle_readback((volatile uint8_t *)dma, &memory) == 0);
    target[64U * 512U + 447U] = 0xFF870808U;
    assert(tk3d_verify_triangle_readback((volatile uint8_t *)dma, &memory) ==
        I915_TKERNEL_3D_ERR_MISMATCH);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-msaa2-pipeline-") as temp:
            cfile, binary = pathlib.Path(temp) / "test.c", pathlib.Path(temp) / "test"
            cfile.write_text(with_engine_support(harness))
            subprocess.run(
                ["cc", "-std=gnu89", "-O2", "-ffunction-sections", "-fdata-sections",
                 "-I", str(ROOT), str(cfile), "-Wl,--gc-sections", "-o", str(binary)],
                check=True)
            subprocess.run([str(binary)], check=True)

    def test_msaa2_i386_freestanding_compile(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        with tempfile.TemporaryDirectory(prefix="i915-msaa2-i386-") as temp:
            cfile, objfile = pathlib.Path(temp) / "test.c", pathlib.Path(temp) / "test.o"
            cfile.write_text(with_engine_support(self.i386_harness()))
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wframe-larger-than=1024",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2=1", "-I", str(ROOT), "-c",
                 str(cfile), "-o", str(objfile)], check=True)
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                 "-Wframe-larger-than=1024",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR=1",
                 "-I", str(ROOT), "-c", str(cfile),
                 "-o", str(pathlib.Path(temp) / "subpixel-color-test.o")], check=True)
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                 "-Wframe-larger-than=1024",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED=1",
                 "-I", str(ROOT), "-c", str(cfile),
                 "-o", str(pathlib.Path(temp) / "subpixel-color-reversed-test.o")],
                check=True)
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                 "-Wframe-larger-than=1024",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED=1",
                 "-I", str(ROOT), "-c", str(cfile),
                 "-o", str(pathlib.Path(temp) / "subpixel-color-shifted-test.o")],
                check=True)
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                 "-Wframe-larger-than=1024",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_X=1",
                 "-I", str(ROOT), "-c", str(cfile),
                 "-o", str(pathlib.Path(temp) / "subpixel-color-shifted-x-test.o")],
                check=True)
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                 "-Wframe-larger-than=1024",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y=1",
                 "-I", str(ROOT), "-c", str(cfile),
                 "-o", str(pathlib.Path(temp) / "subpixel-color-shifted-y-test.o")],
                check=True)
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                 "-Wframe-larger-than=1024",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_ONLY=1",
                 "-I", str(ROOT), "-c", str(cfile),
                 "-o", str(pathlib.Path(temp) / "subpixel-color-shifted-y-blue-only-test.o")],
                check=True)
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                 "-Wframe-larger-than=1024",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1=1",
                 "-I", str(ROOT), "-c", str(cfile),
                 "-o", str(pathlib.Path(temp) / "subpixel-color-shifted-y-blue-vertex1-test.o")],
                check=True)
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                 "-Wframe-larger-than=1024",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT=1",
                 "-I", str(ROOT), "-c", str(cfile),
                 "-o", str(pathlib.Path(temp) / "subpixel-color-shifted-y-blue-constant-test.o")],
                check=True)
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                 "-Wframe-larger-than=1024",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0=1",
                 "-I", str(ROOT), "-c", str(cfile),
                 "-o", str(pathlib.Path(temp) / "subpixel-color-shifted-y-blue-vertex0-test.o")],
                check=True)
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                 "-Wframe-larger-than=1024",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_FLAT=1",
                 "-I", str(ROOT), "-c", str(cfile),
                 "-o", str(pathlib.Path(temp) / "subpixel-color-shifted-flat-test.o")],
                check=True)

    def test_i386_freestanding_compile(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        harness = self.i386_harness()
        with tempfile.TemporaryDirectory(prefix="i915-tkernel-3d-i386-") as temp:
            cfile = pathlib.Path(temp) / "test.c"
            objfile = pathlib.Path(temp) / "test.o"
            cfile.write_text(with_engine_support(harness))
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wframe-larger-than=1024",
                 "-I", str(ROOT), "-c",
                 str(cfile), "-o", str(objfile)], check=True)
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wframe-larger-than=1024",
                 "-DGPU_TEST_3D_CUBE_HIRES=1", "-I", str(ROOT), "-c",
                 str(cfile), "-o", str(pathlib.Path(temp) / "hires-test.o")], check=True)
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wframe-larger-than=1024",
                 "-DGPU_TEST_3D_RCS_STORE_ENTRY=1", "-DGPU_TEST_3D_RCS_TRIANGLE=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=1", "-I", str(ROOT), "-c",
                 str(cfile), "-o", str(pathlib.Path(temp) / "vertex-color-test.o")],
                check=True)
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wframe-larger-than=1024",
                 "-DGPU_TEST_3D_RCS_STORE_ENTRY=1", "-DGPU_TEST_3D_RCS_TRIANGLE=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_SHIFT_X=1",
                 "-I", str(ROOT), "-c", str(cfile),
                 "-o", str(pathlib.Path(temp) / "shifted-color-test.o")], check=True)
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wframe-larger-than=1024",
                 "-DGPU_TEST_3D_RCS_STORE_ENTRY=1", "-DGPU_TEST_3D_RCS_TRIANGLE=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_REVERSE_RED=1",
                 "-I", str(ROOT), "-c", str(cfile),
                 "-o", str(pathlib.Path(temp) / "reverse-red-test.o")], check=True)
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wframe-larger-than=1024",
                 "-DGPU_TEST_3D_RCS_STORE_ENTRY=1", "-DGPU_TEST_3D_RCS_TRIANGLE=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_FLOAT_RED=1",
                 "-I", str(ROOT), "-c", str(cfile),
                 "-o", str(pathlib.Path(temp) / "float-red-test.o")], check=True)
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wframe-larger-than=1024",
                 "-DGPU_TEST_3D_RCS_STORE_ENTRY=1", "-DGPU_TEST_3D_RCS_TRIANGLE=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_FLOAT_RED=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1",
                 "-I", str(ROOT), "-c", str(cfile),
                 "-o", str(pathlib.Path(temp) / "noperspective-test.o")], check=True)
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wframe-larger-than=1024",
                 "-DGPU_TEST_3D_RCS_STORE_ENTRY=1", "-DGPU_TEST_3D_RCS_TRIANGLE=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_FLOAT_RED=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1",
                 "-I", str(ROOT), "-c", str(cfile),
                 "-o", str(pathlib.Path(temp) / "vary-w-noperspective-test.o")],
                check=True)
            for noperspective in (False, True):
                mode = [
                    compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                    "-Wall", "-Wextra", "-Werror", "-Wframe-larger-than=1024",
                    "-DGPU_TEST_3D_RCS_STORE_ENTRY=1",
                    "-DGPU_TEST_3D_RCS_TRIANGLE=1",
                    "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=1",
                    "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=1",
                ]
                if noperspective:
                    mode.append("-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1")
                compile_args = ["-I", str(ROOT), "-c", str(cfile)]
                suffix = "noperspective" if noperspective else "perspective"
                subprocess.run(
                    [*mode, *compile_args, "-o",
                     str(pathlib.Path(temp) / f"vary-w-bgra8-{suffix}-test.o")],
                    check=True)
                subprocess.run(
                    [*mode, "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_DISPLAY=1",
                     *compile_args, "-o",
                     str(pathlib.Path(temp) / f"vary-w-bgra8-{suffix}-display-test.o")],
                    check=True)
                if noperspective:
                    subprocess.run(
                        [*mode, "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=1",
                         *compile_args, "-o",
                         str(pathlib.Path(temp) /
                             "vary-w-bgra8-noperspective-direct-test.o")],
                        check=True)
                    subprocess.run(
                        [*mode, "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=1",
                         "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI=1",
                         *compile_args, "-o",
                         str(pathlib.Path(temp) / "direct-multi-test.o")],
                        check=True)
                    subprocess.run(
                        [*mode, "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=1",
                         "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI=1",
                         "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES=1",
                         *compile_args, "-o",
                         str(pathlib.Path(temp) / "direct-two-frames-test.o")],
                        check=True)
                    for track in (False, True):
                        csb = ["-DGPU_TEST_3D_RCS_CSB_TRACE=1"]
                        if track:
                            csb.append("-DGPU_TEST_3D_RCS_CSB_TRACK=1")
                        subprocess.run(
                            [*mode, "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=1",
                             "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI=1",
                             "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES=1",
                             *csb, *compile_args, "-o",
                             str(pathlib.Path(temp) / f"direct-csb-{track}-test.o")],
                            check=True)
                        if track:
                            for four, eight, sixteen, lrc, replay, payload, six, seven, eight_requests, nine_requests, twelve_requests, text in (
                                    (0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0), (1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
                                    (1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0), (1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0),
                                    (1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0), (1, 0, 0, 1, 1, 0, 0, 0, 0, 0, 0, 0),
                                    (1, 0, 0, 1, 1, 1, 0, 0, 0, 0, 0, 0), (1, 0, 0, 1, 1, 1, 1, 0, 0, 0, 0, 0),
                                    (1, 0, 0, 1, 1, 1, 1, 1, 0, 0, 0, 0), (1, 0, 0, 1, 1, 1, 1, 1, 1, 0, 0, 0),
                                    (1, 0, 0, 1, 1, 1, 1, 1, 1, 0, 0, 1), (1, 0, 0, 1, 1, 1, 1, 1, 1, 1, 0, 0),
                                    (1, 0, 0, 1, 1, 1, 1, 1, 1, 1, 0, 1), (1, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 0),
                                    (1, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1)):
                                subprocess.run(
                                    [*mode, "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=1",
                                     "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI=1",
                                     "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES=1",
                                     "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE=1",
                                     f"-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES={four}",
                                     f"-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES={eight}",
                                     f"-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES={sixteen}",
                                     f"-DGPU_TEST_3D_RCS_LRC_TRACE={lrc}",
                                     f"-DGPU_TEST_3D_RCS_CONTEXT_REPLAY={replay}",
                                     f"-DGPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD={payload}",
                                     f"-DGPU_TEST_3D_RCS_CONTEXT_REPLAY_SIX_REQUESTS={six}",
                                     f"-DGPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS={seven}",
                                     f"-DGPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS={eight_requests}",
                                     f"-DGPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS={nine_requests}",
                                     f"-DGPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS={twelve_requests}",
                                     f"-DGPU_TEST_3D_RCS_CONTEXT_STATUS_TEXT={text}",
                                     *csb, *compile_args, "-o",
                                     str(pathlib.Path(temp) /
                                         f"direct-scanout-reuse-{four}-{eight}-{sixteen}-{lrc}-{replay}-{payload}-{six}-{seven}-{eight_requests}-{nine_requests}-{twelve_requests}-{text}-test.o")],
                                    check=True)
            for preset in (1, 2):
                preset_object = pathlib.Path(temp) / f"context-preset-{preset}.o"
                subprocess.run(
                    [compiler, "-m32", "-march=i686", "-ffreestanding", "-std=gnu89", "-O2",
                     "-Wall", "-Wextra", "-Werror", "-Wframe-larger-than=1024",
                     f"-DGPU_TEST_3D_CONTEXT_TEST={preset}",
                     "-I", str(ROOT), "-c", str(cfile), "-o",
                     str(preset_object)],
                    check=True)
                undefined = subprocess.run(
                    ["nm", "-u", str(preset_object)], check=True,
                    capture_output=True, text=True).stdout
                self.assertNotIn("__sync", undefined)
                self.assertNotIn("__atomic", undefined)
            blocked_shift = subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_SHIFT_X=1",
                 "-I", str(ROOT), "-c", str(cfile),
                 "-o", str(pathlib.Path(temp) / "forbidden-shift.o")],
                capture_output=True, text=True)
            self.assertNotEqual(blocked_shift.returncode, 0)
            self.assertIn(
                "GPU_TEST_3D_RCS_TRIANGLE_COLOR_SHIFT_X requires "
                "GPU_TEST_3D_RCS_TRIANGLE_COLOR", blocked_shift.stderr)
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wframe-larger-than=1024",
                 "-DGPU_TEST_3D_RCS_STORE_ENTRY=1", "-DGPU_TEST_3D_RCS_TRIANGLE=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_VARYING_HALF=1", "-I", str(ROOT), "-c",
                 str(cfile), "-o", str(pathlib.Path(temp) / "varying-half-test.o")],
                check=True)
            half_header = (ROOT / "i915_tkernel_3d_shaders.h").read_text()
            half_header = half_header.replace(
                "I915_TKERNEL_3D_SHADERS_H", "I915_TKERNEL_3D_CONSTANT_HALF_SHADERS_H")
            half_header = half_header.replace("tk3d_triangle_", "tk3d_constant_half_")
            (pathlib.Path(temp) / "i915_tkernel_3d_constant_half_shaders.h").write_text(
                half_header)
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wframe-larger-than=1024",
                 "-DGPU_TEST_3D_RCS_STORE_ENTRY=1", "-DGPU_TEST_3D_RCS_TRIANGLE=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_CONSTANT_HALF=1", "-I", temp, "-I", str(ROOT),
                 "-c", str(cfile), "-o", str(pathlib.Path(temp) / "constant-half-test.o")],
                check=True)
            blocked = subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-DGPU_TEST_3D_RCS_STORE_ENTRY=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE=1", "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=1",
                 "-DGPU_TEST_3D_RCS_PRESENT=1", "-I", str(ROOT), "-c",
                 str(cfile), "-o", str(pathlib.Path(temp) / "forbidden-present.o")],
                capture_output=True, text=True)
            self.assertNotEqual(blocked.returncode, 0)
            self.assertIn("offscreen triangle-only mode", blocked.stderr)
            blocked_half = subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-DGPU_TEST_3D_RCS_STORE_ENTRY=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_CONSTANT_HALF=1",
                 "-DGPU_TEST_3D_RCS_PRESENT=1", "-I", temp, "-I", str(ROOT),
                 "-c", str(cfile), "-o", str(pathlib.Path(temp) / "forbidden-half.o")],
                capture_output=True, text=True)
            self.assertNotEqual(blocked_half.returncode, 0)
            self.assertIn("exclusive offscreen diagnostic", blocked_half.stderr)
            blocked_varying = subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-DGPU_TEST_3D_RCS_STORE_ENTRY=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_VARYING_HALF=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=1", "-I", str(ROOT), "-c",
                 str(cfile), "-o", str(pathlib.Path(temp) / "forbidden-varying.o")],
                capture_output=True, text=True)
            self.assertNotEqual(blocked_varying.returncode, 0)
            self.assertIn("exclusive offscreen diagnostic", blocked_varying.stderr)

    def test_snapshot_and_exact_triangle_oracle(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "i915_gpu_engine.h"
#include "i915_gpu_drv.h"
#define I915_TKERNEL_3D_WITH_DISPLAY_DRIVER
#define GPU_ENGINE_FORCEWAKE_ACK_GT 0x130044U
#define GPU_ENGINE_FORCEWAKE_GT 0xA188U
#define GPU_TEST_REG_GEN12_RING_FAULT 0xCEC4U
#define GPU_TEST_VENDOR_INTEL 0x8086U
#define GPU_TEST_DEVICE_ADL_N 0x46D2U
static struct {
    uint32_t vendor_id, device_id;
    void *bar0_virt;
    unsigned bus, device, function;
} gpu_device = {0x8086U, 0x46D2U, (void *)1, 0, 2, 0};
static int gpu_device_ready = 1, lock_error, depth;
static unsigned reads, logs, all_ones, hex_logs, rcs_dependency_logs;
static unsigned rcs_surface_logs;
static uint64_t generation = 3;
static uint32_t offsets[12];
static int gpu_engine_3d_forcewake_pending, registration_error, lifecycle_error;
static int gpu_engine_reset_recovery, gpu_display_started;
static int gpu_engine_ggtt_saved_valid, gpu_engine_staged_valid;
static unsigned writes, request[2], ack[2], write_offsets[512], write_values[512];
static int stuck_acquire = -1, stuck_release = -1, bad_post_write;
static int time_error, delay_error, frozen_clock;
static uint32_t clock_ms;
static int rcs_model, rcs_latch_failure, rcs_restore_failure, rcs_idle_stuck;
static int rcs_lost_ack, rcs_time_error, rcs_delay_error;
static int rcs_change_index = -1;
static unsigned rcs_writes, rcs_reg_reads[13];
static const uint32_t rcs_reg_offsets[] = {
    0xC000,0xC314,0x2030,0x2034,0x2038,0x203C,0x2080,
    0x209C,0x20D0,0x2234,0x2238,0x229C,0xCEC4
};
static uint32_t rcs_reg_values[13];
static uint32_t reset_global;
static unsigned reset_domains, reset_requests, reset_cancels;
static int reset_ready_stuck, reset_domain_stuck, reset_cancel_stuck;
static int reset_fail_read, reset_post_error, reset_bad_time, reset_bad_delay;
static int reset_lose_ack, reset_settle_error;
static uint32_t tlb_value, oa_value;
static unsigned tlb_writes, oa_writes, tlb_polls, tlb_pass_logs;
static int tlb_stuck, tlb_fail_read, tlb_time_error, tlb_delay_error, tlb_lost_ack;
static int tlb_time_calls, tlb_time_fail_call;
static unsigned tlb_clear_after = 3;
static int tlb_preflight_time_error;
static int memory_model, memory_scan_started, memory_scan_done;
static int memory_yield_error, memory_change, memory_generation_change;
static int memory_cleanup_error;
static unsigned memory_yields, memory_reads, memory_observed_logs;
static uint32_t memory_ggc = 0xC0, memory_ggc_after = 0xC0;
static uint32_t memory_bad_scan_offset;
static uint64_t memory_target;
static unsigned memory_aliases;
static uint64_t memory_profile_ptes[2048];
static int memory_use_profile, memory_transient_change;
static unsigned memory_run_logs, memory_omitted_runs;
static uint32_t memory_run_apertures[16], memory_run_pages[16];
static uint32_t memory_run_high[16], memory_run_low[16];
static uint64_t memory_dsm_base = 0x6C800000ULL;
static uint32_t memory_reserved = 0x6FF00000U;
static int memory_dsm_after, memory_dsm_before;
#define E_OK 0
typedef struct { uint32_t lo; } SYSTIM;
static int tk_get_tim(SYSTIM *time) {
    time->lo = clock_ms;
    return time_error || (rcs_time_error && rcs_writes) ||
        (reset_bad_time && reset_requests) ||
        (tlb_writes && (++tlb_time_calls == tlb_time_fail_call || tlb_time_error)) ||
        (tlb_preflight_time_error && rcs_reg_reads[12] == 2)
        ? -1 : 0;
}
static int tk_dly_tsk(int ms) {
    if (memory_model && memory_scan_started && !memory_scan_done) {
        memory_yields++;
        if (memory_yield_error) return -1;
    }
    if (!frozen_clock) clock_ms += (uint32_t)ms;
    return delay_error || (rcs_delay_error && rcs_writes) ||
        (reset_bad_delay && reset_requests) ||
        (reset_settle_error && reset_domains == 2 && !reset_cancels) ||
        (tlb_delay_error && tlb_writes) ? -1 : 0;
}
int i915_gpu_engine_attach_lifecycle(void) { return registration_error; }
int i915_gpu_drv_check_lifecycle(enum i915_gpu_lifecycle_operation op) {
    assert(op == I915_GPU_LIFECYCLE_INIT && depth > 0);
    return lifecycle_error ? lifecycle_error :
        (gpu_engine_ggtt_saved_valid || gpu_engine_staged_valid ? -6 : 0);
}
static void gpu_log(const char *s) {
    assert(s != NULL); logs++;
    if (strstr(s, "PASS: RCS TLB invalidate")) tlb_pass_logs++;
    if (strstr(s, "OBSERVED: RCS DMA/GGTT")) memory_observed_logs++;
    if (strstr(s, "RCS prerequisite missing:")) rcs_dependency_logs++;
    if (strstr(s, "PASS: partial RCS surface fields/masks")) rcs_surface_logs++;
}
int i915_gpu_drv_lock(void) {
    if (lock_error) return lock_error;
    depth++; return 0;
}
void i915_gpu_drv_unlock(void) { assert(depth > 0); depth--; }
uint64_t i915_gpu_drv_get_generation(void) {
    assert(depth > 0); return generation;
}
static uint32_t gpu_pci_read32(unsigned bus, unsigned device, unsigned function,
                                uint32_t offset) {
    assert(bus == 0 && device == 2 && function == 0 && depth);
    if (offset == 0x50) {
        uint32_t ggc = memory_scan_done ? memory_ggc_after : memory_ggc;
        return ggc | 0xFD00U;
    }
    if (offset == 0xC0) return (uint32_t)memory_dsm_base;
    assert(offset == 0xC4);
    return (uint32_t)(memory_dsm_base >> 32);
}
static uint32_t gpu_test_read_reg(const void *dev, uint32_t offset) {
    assert(dev == &gpu_device && depth > 0);
    offsets[(reads++) % 12] = offset;
    if (offset == all_ones) return UINT32_MAX;
    if (offset == 0x1082C0) return memory_reserved +
        ((memory_dsm_after && memory_scan_done) || memory_dsm_before ? 0x100000U : 0U);
    if (offset == 0x1082C4) return (uint32_t)(memory_dsm_base >> 32);
    if (memory_model && offset >= 0x800000U && offset < 0x1000000U) {
        uint32_t page = (offset - 0x800000U) / 8U;
        uint64_t pte = 0;
        memory_reads++;
        if (page == 0) memory_scan_started = 1;
        if (memory_scan_started && offset == memory_bad_scan_offset)
            return UINT32_MAX;
        if (memory_cleanup_error && memory_scan_done && page == 8192)
            return UINT32_MAX;
        if (page == 8192 + 100) {
            pte = memory_target;
            if (memory_change && memory_scan_started) pte ^= 0x1000U;
        }
        if (memory_use_profile && page >= 8192 && page < 8192 + 2048)
            pte = memory_profile_ptes[page - 8192];
        if (memory_transient_change && memory_scan_started && !memory_scan_done &&
            page == 8192 + 100)
            pte = 0x1000U;
        if (memory_aliases && page == 0xFFFFFU) pte = 0x40001001ULL;
        if (memory_aliases > 1 && page == 0x80000U) pte = 0x407FF001ULL;
        /* Local-memory PTE is not a system DMA alias. */
        if (page == 0x90000U) pte = 0x40002003ULL;
        if (page == 0xFFFFFU && (offset & 4U)) {
            memory_scan_done = 1;
            if (memory_generation_change) generation++;
        }
        return (offset & 4U) ? (uint32_t)(pte >> 32) : (uint32_t)pte;
    }
    if (bad_post_write && writes == (unsigned)bad_post_write &&
        offset == write_offsets[writes - 1]) return UINT32_MAX;
    if (offset == 0xA188) return request[0];
    if (offset == 0xA278) return request[1];
    if (offset == 0x130044) return ack[0];
    if (offset == 0xD84) return ack[1];
    if (reset_requests && (int)offset == reset_fail_read) return UINT32_MAX;
    if (offset == 0x941C) return reset_global;
    if (tlb_writes && (int)offset == tlb_fail_read) return UINT32_MAX;
    if (offset == 0xCED8) {
        if (tlb_writes) {
            tlb_polls++;
            if (!tlb_stuck && tlb_polls >= tlb_clear_after) tlb_value &= ~1U;
        }
        return tlb_value;
    }
    if (offset == 0xCEEC) return oa_value;
    if (rcs_model) {
        for (unsigned i = 0; i < 13; i++)
            if (offset == rcs_reg_offsets[i]) {
                rcs_reg_reads[i]++;
                if ((int)i == rcs_change_index && rcs_reg_reads[i] == 2)
                    return rcs_reg_values[i] ^ 0x80000000U;
                return rcs_reg_values[i];
            }
    }
    return 0;
}
static void gpu_test_write_reg(const void *dev, uint32_t offset, uint32_t value) {
    int domain = offset == 0xA188 ? 0 : 1;
    assert(dev == &gpu_device && depth > 0);
    assert(gpu_engine_3d_forcewake_pending);
    assert(writes < 512);
    write_offsets[writes] = offset; write_values[writes++] = value;
    if (offset == 0xCED8 || offset == 0xCEEC) {
        assert(rcs_model && value == 1U && !gpu_engine_reset_recovery);
        if (offset == 0xCED8) {
            assert(!tlb_writes && !oa_writes && !(tlb_value & 1U));
            tlb_writes++;
            tlb_value |= 1U;
        } else {
            assert(tlb_writes == 1 && !oa_writes);
            oa_writes++;
            oa_value |= 1U;
            if (tlb_lost_ack) ack[1] &= ~1U;
        }
        return;
    }
    if (offset == 0x20D0 || offset == 0x941C) {
        assert(rcs_model && gpu_engine_reset_recovery);
        if (offset == 0x20D0) {
            if (value == 0x10001) {
                assert(!reset_domains && !reset_cancels);
                reset_requests++;
                rcs_reg_values[8] = reset_ready_stuck ? 1 : 3;
                if (reset_lose_ack) ack[1] &= ~1U;
            } else {
                assert(value == 0x10000 && reset_domains == 2);
                reset_cancels++;
                rcs_reg_values[8] = reset_cancel_stuck ? 3 : 0;
                if (reset_post_error) rcs_reg_values[5] = 1;
            }
        } else {
            assert(value == 2 && rcs_reg_values[8] == 3);
            reset_domains++;
            assert(reset_domains <= 2);
            reset_global = (int)reset_domains == reset_domain_stuck ? 2 : 0;
        }
        return;
    }
    if (offset == 0x209C || offset == 0x229C) {
        uint32_t bit = offset == 0x209C ? 0x100U : 0x400U;
        unsigned index = offset == 0x209C ? 7 : 11;
        assert(rcs_model);
        assert(value == (bit << 16) || value == ((bit << 16) | bit));
        rcs_writes++;
        if ((value & bit) ? rcs_latch_failure != (int)offset :
                           rcs_restore_failure != (int)offset)
            rcs_reg_values[index] = (rcs_reg_values[index] & ~bit) | (value & bit);
        if (offset == 0x209C && (value & bit)) {
            if (rcs_idle_stuck) rcs_reg_values[7] &= ~0x200U;
            if (rcs_lost_ack) ack[1] &= ~1U;
        }
        return;
    }
    assert(offset == 0xA188 || offset == 0xA278);
    assert(value == 0x10000 || value == 0x10001);
    request[domain] = (request[domain] & ~1U) | (value & 1);
    if ((value & 1) ? stuck_acquire != domain : stuck_release != domain)
        ack[domain] = (ack[domain] & ~1U) | (value & 1);
}
static void gpu_engine_log_hex(const char *name, uint32_t value) {
    assert(name != NULL); (void)value; hex_logs++;
    if (!strcmp(name, "RCS PTE raw run index")) {
        assert(value == memory_run_logs && memory_run_logs < 16);
        memory_run_logs++;
    }
    if (!strcmp(name, "RCS PTE raw run aperture"))
        memory_run_apertures[memory_run_logs - 1] = value;
    if (!strcmp(name, "RCS PTE raw run pages"))
        memory_run_pages[memory_run_logs - 1] = value;
    if (!strcmp(name, "RCS PTE raw high"))
        memory_run_high[memory_run_logs - 1] = value;
    if (!strcmp(name, "RCS PTE raw low"))
        memory_run_low[memory_run_logs - 1] = value;
    if (!strcmp(name, "RCS PTE raw run details omitted")) memory_omitted_runs = value;
}
#include "i915_tkernel_3d_lib.c"

/* Independent edge-function rasterizer for the fixed fixture, in half pixels. */
static int edge(int ax, int ay, int bx, int by, int x, int y) {
    return (bx - ax) * (y - ay) - (by - ay) * (x - ax);
}
static int inside(unsigned x, unsigned y) {
    int px = (int)x * 2 + 1, py = (int)y * 2 + 1;
    return edge(16, 16, 112, 16, px, py) >= 0 &&
           edge(112, 16, 16, 112, px, py) > 0 &&
           edge(16, 112, 16, 16, px, py) >= 0;
}
static void check_snapshot(void) {
    struct i915_tkernel_3d_snapshot snapshot, saved;
    const uint32_t expected[] = {
        0x130044,0xD84,0x2030,0x2034,0x2038,0x203C,
        0x2068,0x209C,0x2234,0x2238,0x229C,0xCEC4
    };
    unsigned before;
    memset(&snapshot, 0x5A, sizeof(snapshot));
    saved = snapshot;
    assert(i915_tkernel_3d_snapshot(NULL) == I915_GPU_ENGINE_ERR_PARAM);
    assert(reads == 0 && depth == 0);
    lock_error = -100;
    assert(i915_tkernel_3d_snapshot(&snapshot) == -100);
    lock_error = 0;
    gpu_device_ready = 0;
    assert(i915_tkernel_3d_snapshot(&snapshot) == I915_GPU_ENGINE_ERR_STATE);
    gpu_device_ready = 1;
    gpu_device.bar0_virt = NULL;
    assert(i915_tkernel_3d_snapshot(&snapshot) == I915_GPU_ENGINE_ERR_STATE);
    gpu_device.bar0_virt = (void *)1;
    gpu_device.device_id++;
    assert(i915_tkernel_3d_snapshot(&snapshot) == I915_GPU_ENGINE_ERR_DEVICE);
    gpu_device.device_id--;
    gpu_device.vendor_id++;
    assert(i915_tkernel_3d_snapshot(&snapshot) == I915_GPU_ENGINE_ERR_DEVICE);
    gpu_device.vendor_id--;
    generation = 0;
    assert(i915_tkernel_3d_snapshot(&snapshot) == I915_GPU_ENGINE_ERR_STATE);
    generation = 3;
    assert(reads == 0 && depth == 0);
    assert(memcmp(&snapshot, &saved, sizeof(snapshot)) == 0);
    assert(i915_tkernel_3d_snapshot(&snapshot) == 0);
    assert(snapshot.generation == 3 && snapshot.register_count == 12);
    assert(snapshot.vendor_id == 0x8086 && snapshot.device_id == 0x46D2);
    assert(memcmp(offsets, expected, sizeof(expected)) == 0);
    for (unsigned i = 0; i < 12; i++) {
        assert(snapshot.registers[i].offset == expected[i]);
        assert(snapshot.registers[i].value == 0);
    }
    /* All ones at any register preserves the raw data but is an error. */
    for (unsigned i = 0; i < 12; i++) {
        all_ones = expected[i];
        before = reads;
        assert(i915_tkernel_3d_snapshot(&snapshot) == I915_GPU_ENGINE_ERR_MMIO);
        assert(snapshot.registers[i].value == UINT32_MAX);
        assert(reads == before + 12 && depth == 0);
    }
    assert(i915_tkernel_3d_diagnose() == I915_GPU_ENGINE_ERR_MMIO);
    assert(hex_logs == 24);
    all_ones = 0;
    assert(i915_tkernel_3d_diagnose() == 0);
    assert(hex_logs == 48 && depth == 0);
}
static void check_pixels(void) {
    uint32_t guarded[2 + 64 * 68], saved[2 + 64 * 68];
    uint32_t *pixels = guarded + 1;
    const uint32_t stride = 68 * 4, bytes = 63 * stride + 64 * 4;
    struct i915_tkernel_3d_test_result result, before;
    unsigned x, y, reads_before = reads, count = 0;
    for (x = 0; x < sizeof(guarded) / sizeof(guarded[0]); x++)
        guarded[x] = 0xDEADBEEFU;
    assert(i915_tkernel_3d_test_clear(pixels, bytes, stride) == 0);
    for (y = 0; y < 64; y++)
        for (x = 0; x < 68; x++)
            assert(pixels[y * 68 + x] ==
                (x < 64 ? I915_TKERNEL_3D_TEST_BACKGROUND : 0xDEADBEEFU));
    assert(i915_tkernel_3d_test_verify(pixels, bytes, stride, &result) ==
        I915_TKERNEL_3D_ERR_MISMATCH);
    assert(result.compared_pixels == 4096 && result.triangle_pixels == 1128);
    assert(result.mismatched_pixels == 1128);
    assert(result.first_x == 8 && result.first_y == 8);
    for (y = 0; y < 64; y++)
        for (x = 0; x < 64; x++)
            if (inside(x, y)) {
                pixels[y * 68 + x] = I915_TKERNEL_3D_TEST_COLOR;
                count++;
            }
    assert(count == I915_TKERNEL_3D_TEST_COVERED_PIXELS);
    assert(i915_tkernel_3d_test_vertices[0].x == 8.0f);
    assert(i915_tkernel_3d_test_vertices[1].x == 56.0f);
    assert(i915_tkernel_3d_test_vertices[2].y == 56.0f);
    assert(i915_tkernel_3d_test_verify(pixels, bytes, stride, &result) == 0);
    assert(result.mismatched_pixels == 0);
    /* Every pixel, including outside edges/corners, must affect the verdict. */
    for (y = 0; y < 64; y++)
        for (x = 0; x < 64; x++) {
            uint32_t expected = pixels[y * 68 + x];
            pixels[y * 68 + x] ^= 1;
            assert(i915_tkernel_3d_test_verify(pixels, bytes, stride, &result)
                == I915_TKERNEL_3D_ERR_MISMATCH);
            assert(result.mismatched_pixels == 1);
            assert(result.first_x == x && result.first_y == y);
            assert(result.expected == expected && result.observed == (expected ^ 1));
            pixels[y * 68 + x] = expected;
        }
    memset(&result, 0x5A, sizeof(result));
    before = result;
    memcpy(saved, guarded, sizeof(saved));
    assert(i915_tkernel_3d_test_clear(NULL, bytes, stride) == -1);
    assert(i915_tkernel_3d_test_clear(pixels, bytes - 1, stride) == -1);
    assert(i915_tkernel_3d_test_clear(pixels, bytes, 252) == -1);
    assert(i915_tkernel_3d_test_clear(pixels, bytes, 273) == -1);
    assert(i915_tkernel_3d_test_clear(pixels, UINT32_MAX, UINT32_MAX - 3) == -1);
    assert(i915_tkernel_3d_test_clear(
        (uint32_t *)(void *)((uint8_t *)pixels + 1), bytes, stride) == -1);
    assert(i915_tkernel_3d_test_clear(
        (uint32_t *)(UINTPTR_MAX - 3), bytes, stride) == -1);
    assert(i915_tkernel_3d_test_verify(pixels, bytes, stride, NULL) == -1);
    assert(i915_tkernel_3d_test_verify(NULL, bytes, stride, &result) == -1);
    assert(i915_tkernel_3d_test_verify(pixels, bytes - 1, stride, &result) == -1);
    assert(memcmp(&result, &before, sizeof(result)) == 0);
    assert(memcmp(saved, guarded, sizeof(saved)) == 0);
    assert(guarded[0] == 0xDEADBEEFU);
    assert(guarded[1 + 64 * 68] == 0xDEADBEEFU);
    assert(reads == reads_before);
}
static uint32_t hires_guarded[512 * 520 + 2];
static void check_hires_cube_oracle(void) {
    uint32_t *pixels = hires_guarded + 1;
    const uint32_t stride = 520 * 4;
    const uint32_t bytes = 511 * stride + 512 * 4;
    struct i915_tkernel_3d_test_result result, before;
    unsigned x, y, red = 0, green = 0, blue = 0;
    for (y = 0; y < 512; y++) {
        for (x = 0; x < 520; x++)
            pixels[y * 520 + x] = 0xDEADBEEFU;
        for (x = 0; x < 512; x++) {
            int dx = (int)(x * 2 + 1) - 512;
            int sy = (int)(y * 2 + 1) - 512;
            int dy = sy < 0 ? -sy : sy;
            uint32_t color = I915_TKERNEL_3D_TEST_BACKGROUND;
            if (dx < 0) dx = -dx;
            if (dx < 256 && 2 * dy + dx < 512) {
                color = 0xFFFF0000U;
                if (2 * sy < -dx) { color = 0xFF00FF00U; green++; }
                else if (x < 256) { color = 0xFF0000FFU; blue++; }
                else red++;
            }
            pixels[y * 520 + x] = color;
        }
    }
    assert(red == 16384 && green == 16384 && blue == 16384);
    assert(hires_guarded[0] == 0 && hires_guarded[512 * 520 + 1] == 0);
    assert(i915_tkernel_3d_test_verify_cube_faces_512(
        pixels, bytes, stride, &result) == 0);
    assert(result.compared_pixels == 262144 && result.triangle_pixels == 49152);
    assert(result.mismatched_pixels == 0);
    pixels[0] = 0xFFFF0000U;
    assert(i915_tkernel_3d_test_verify_cube_faces_512(
        pixels, bytes, stride, &result) == I915_TKERNEL_3D_ERR_MISMATCH);
    assert(result.mismatched_pixels == 1 && result.first_x == 0 &&
        result.first_y == 0 && result.expected == I915_TKERNEL_3D_TEST_BACKGROUND);
    pixels[0] = I915_TKERNEL_3D_TEST_BACKGROUND;
    before = result;
    assert(i915_tkernel_3d_test_verify_cube_faces_512(
        pixels, bytes - 1, stride, &result) == I915_GPU_ENGINE_ERR_PARAM);
    assert(memcmp(&result, &before, sizeof(result)) == 0);
    assert(i915_tkernel_3d_test_verify_cube_faces_512(
        pixels, bytes, 2044, &result) == I915_GPU_ENGINE_ERR_PARAM);
    assert(i915_tkernel_3d_test_verify_cube_faces_512(
        pixels, bytes, stride, (struct i915_tkernel_3d_test_result *)pixels)
        == I915_GPU_ENGINE_ERR_PARAM);
    for (y = 0; y < 512; y++)
        for (x = 512; x < 520; x++)
            assert(pixels[y * 520 + x] == 0xDEADBEEFU);
}
static void reset_wake(void) {
    assert(!gpu_engine_3d_forcewake_pending && !depth);
    assert(!tk3d_gt_pending && !tk3d_render_pending);
    assert(!tk3d_stop_pending);
    assert(!gpu_engine_reset_recovery);
    assert(!tk3d_tlb_pending);
    request[0] = request[1] = ack[0] = ack[1] = 0x20;
    writes = 0; stuck_acquire = stuck_release = -1;
    bad_post_write = time_error = delay_error = frozen_clock = 0;
    clock_ms = 0xFFFFFFF0U; /* Exercise timer wraparound too. */
    registration_error = lifecycle_error = 0;
}
static void check_wake(void) {
    reset_wake();
    lock_error = -100;
    assert(i915_tkernel_3d_diagnose_forcewake() == -100 && !writes);
    lock_error = 0;
    gpu_device_ready = 0;
    assert(i915_tkernel_3d_diagnose_forcewake() == -2 && !writes);
    gpu_device_ready = 1;
    registration_error = -101;
    assert(i915_tkernel_3d_diagnose_forcewake() == -101 && !writes);
    registration_error = 0;
    lifecycle_error = -6;
    assert(i915_tkernel_3d_diagnose_forcewake() == -6 && !writes);
    lifecycle_error = 0;
    for (unsigned i = 0; i < 4; i++) {
        unsigned *value = i < 2 ? &request[i] : &ack[i - 2];
        *value |= 1;
        assert(i915_tkernel_3d_diagnose_forcewake() == -6 && !writes);
        *value &= ~1U;
    }
    all_ones = 0xA278;
    assert(i915_tkernel_3d_diagnose_forcewake() == -4 && !writes);
    all_ones = 0;
    assert(i915_tkernel_3d_diagnose_forcewake() == 0);
    assert(writes == 4 && !gpu_engine_3d_forcewake_pending && !depth);
    assert(write_offsets[0] == 0xA188 && write_values[0] == 0x10001);
    assert(write_offsets[1] == 0xA278 && write_values[1] == 0x10001);
    assert(write_offsets[2] == 0xA278 && write_values[2] == 0x10000);
    assert(write_offsets[3] == 0xA188 && write_values[3] == 0x10000);
    assert(request[0] == 0x20 && request[1] == 0x20);
    assert(ack[0] == 0x20 && ack[1] == 0x20);
    for (int domain = 0; domain < 2; domain++) {
        reset_wake(); stuck_acquire = domain;
        assert(i915_tkernel_3d_diagnose_forcewake() == -5);
        assert(writes == (domain == 0 ? 2U : 4U));
        assert(!gpu_engine_3d_forcewake_pending && !depth);
    }
    reset_wake(); stuck_acquire = 1; frozen_clock = 1;
    assert(i915_tkernel_3d_diagnose_forcewake() == -5 && !depth);
    assert(!gpu_engine_3d_forcewake_pending); /* Attempt cap, even frozen clock. */
    reset_wake(); stuck_acquire = 1; delay_error = 1;
    assert(i915_tkernel_3d_diagnose_forcewake() == -7);
    assert(!gpu_engine_3d_forcewake_pending && !depth);
    reset_wake(); bad_post_write = 1;
    assert(i915_tkernel_3d_diagnose_forcewake() == -4);
    assert(writes == 2 && !gpu_engine_3d_forcewake_pending);
    reset_wake(); all_ones = 0x2030; /* Failure during powered snapshot. */
    assert(i915_tkernel_3d_diagnose_forcewake() == -4);
    assert(writes == 4 && !gpu_engine_3d_forcewake_pending);
    all_ones = 0;
    for (unsigned i = 0; i < 3; i++) {
        const uint32_t firmware_offsets[] = {0xC000, 0xC314, 0xC1DC};
        reset_wake(); all_ones = firmware_offsets[i];
        assert(i915_tkernel_3d_diagnose_forcewake() == -4);
        assert(writes == 4 && !gpu_engine_3d_forcewake_pending && !depth);
        assert(!(request[0] & 1) && !(request[1] & 1));
        assert(!(ack[0] & 1) && !(ack[1] & 1));
    }
    all_ones = 0;
    for (int domain = 0; domain < 2; domain++) {
        reset_wake(); stuck_release = domain;
        assert(i915_tkernel_3d_diagnose_forcewake() == -5);
        assert(gpu_engine_3d_forcewake_pending && tk3d_gt_pending && !depth);
        if (domain == 1) {
            assert(tk3d_render_pending && (request[0] & 1));
            assert(writes == 3); /* Do NOT release GT after Render failure. */
        } else {
            assert(!tk3d_render_pending && writes == 4);
        }
        unsigned old_writes = writes;
        generation++;
        assert(i915_tkernel_3d_diagnose_forcewake() == -2);
        assert(writes == old_writes && gpu_engine_3d_forcewake_pending);
        generation--;
        stuck_release = -1;
        assert(i915_tkernel_3d_diagnose_forcewake() == -2);
        assert(!gpu_engine_3d_forcewake_pending && !depth);
        assert(writes == old_writes + (domain == 1 ? 2U : 1U));
        for (unsigned i = old_writes; i < writes; i++)
            assert(write_values[i] == 0x10000); /* Recovery never reacquires. */
    }
    reset_wake(); time_error = 1;
    assert(i915_tkernel_3d_diagnose_forcewake() == -7);
    assert(gpu_engine_3d_forcewake_pending && tk3d_gt_pending);
    time_error = 0;
    assert(i915_tkernel_3d_diagnose_forcewake() == -2);
    assert(!gpu_engine_3d_forcewake_pending && !depth);
    reset_wake();
}
static struct i915_gpu_engine_memory_plan smoke_memory;
static struct i915_gpu_engine_ppgtt_request smoke_request;
static struct i915_gpu_engine_ppgtt_image smoke_ppgtt;
static struct i915_tkernel_3d_rcs_smoke smoke_image, smoke_saved;
static struct i915_tkernel_3d_rcs_context_id_pool smoke_id_pool;
static struct i915_tkernel_3d_rcs_context_id_pool allocated_descriptor_pool;
static struct i915_tkernel_3d_rcs_context_id_pool rcs_queue_pool;
static void smoke_inputs(void) {
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &smoke_memory) == 0);
    memset(&smoke_request, 0, sizeof(smoke_request));
    smoke_request.generation = generation;
    smoke_request.virtual_base = 0x02000000U;
    smoke_request.mapping_count = 7;
    smoke_request.pat_index = 3;
    for (unsigned i = 0; i < 7; i++)
        smoke_request.table_physical[i] = 0x407F9000ULL + i * 4096ULL;
    for (unsigned i = 0; i < smoke_request.mapping_count; i++) {
        static const unsigned mapped_blocks[] = {3, 4, 5};
        uint32_t offset = i < 3 ?
            smoke_memory.blocks[mapped_blocks[i]].offset :
            smoke_memory.blocks[5].offset + 4096U + (i - 3U) * 4096U;
        smoke_request.mappings[i].virtual_address = 0x02000000ULL + offset;
        smoke_request.mappings[i].physical_address = 0x40000000ULL + offset;
    }
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2,
        &smoke_request, &smoke_ppgtt) == 0);
}
static int smoke_build(void) {
    return i915_tkernel_3d_build_rcs_smoke(generation,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image);
}
static int smoke_verify(void) {
    return i915_tkernel_3d_verify_rcs_smoke(generation,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image);
}
static void check_completion_slot(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_context_id_pool *pool,
    const struct i915_tkernel_3d_rcs_completion_binding *binding) {
    struct i915_tkernel_3d_rcs_completion_slot_observation observation, saved;
    const uint64_t expected = binding->fence_seqno;
    const uint64_t values[] = {binding->initial_seqno, expected,
        expected + 1ULL, expected | (1ULL << 32), UINT64_MAX};
    for (unsigned i = 0; i < sizeof(values) / sizeof(values[0]); i++) {
        assert(i915_tkernel_3d_evaluate_rcs_completion_slot(generation,
            1U, 0x1234ULL, binding->fence_seqno, memory, pool, binding,
            values[i], &observation) == 0);
        assert(observation.observed_value == values[i]);
        assert(observation.initial_value_matches ==
            (values[i] == (uint64_t)binding->initial_seqno));
        assert(observation.post_sync_value_matches == (values[i] == expected));
        assert(!(observation.initial_value_matches && observation.post_sync_value_matches));
        assert(observation.missing_dependencies == 0x3FU);
        assert(!observation.execution_permitted && !observation.reclaim_permitted);
    }
    for (unsigned bit = 0; bit < 64; bit++) {
        assert(i915_tkernel_3d_evaluate_rcs_completion_slot(generation,
            1U, 0x1234ULL, binding->fence_seqno, memory, pool, binding,
            expected ^ (1ULL << bit), &observation) == 0);
        assert(!observation.post_sync_value_matches);
    }
    saved = observation;
    for (unsigned fault = 0; fault < 8; fault++) {
        assert(i915_tkernel_3d_evaluate_rcs_completion_slot(
            fault == 0 ? generation + 1ULL : generation,
            fault == 1 ? 2U : 1U,
            fault == 2 ? 0x1235ULL : 0x1234ULL,
            fault == 3 ? binding->fence_seqno + 1U : binding->fence_seqno,
            fault == 4 ? NULL : memory, fault == 5 ? NULL : pool,
            fault == 6 ? NULL : binding, expected,
            fault == 7 ? NULL : &observation) != 0);
        assert(!memcmp(&observation, &saved, sizeof(observation)));
    }
    union {
        struct i915_tkernel_3d_rcs_completion_binding binding;
        struct i915_tkernel_3d_rcs_completion_slot_observation observation;
    } binding_alias;
    union {
        struct i915_gpu_engine_memory_plan memory;
        struct i915_tkernel_3d_rcs_completion_slot_observation observation;
    } memory_alias;
    static union {
        struct i915_tkernel_3d_rcs_context_id_pool pool;
        struct i915_tkernel_3d_rcs_completion_slot_observation observation;
    } pool_alias;
    binding_alias.binding = *binding;
    memory_alias.memory = *memory;
    pool_alias.pool = *pool;
    assert(i915_tkernel_3d_evaluate_rcs_completion_slot(generation,
        1U, 0x1234ULL, binding->fence_seqno, memory, pool,
        &binding_alias.binding, expected, &binding_alias.observation) == -1);
    assert(!memcmp(&binding_alias.binding, binding, sizeof(*binding)));
    assert(i915_tkernel_3d_evaluate_rcs_completion_slot(generation,
        1U, 0x1234ULL, binding->fence_seqno, &memory_alias.memory, pool,
        binding, expected, &memory_alias.observation) == -1);
    assert(!memcmp(&memory_alias.memory, memory, sizeof(*memory)));
    assert(i915_tkernel_3d_evaluate_rcs_completion_slot(generation,
        1U, 0x1234ULL, binding->fence_seqno, memory, &pool_alias.pool,
        binding, expected, &pool_alias.observation) == -1);
    assert(!memcmp(&pool_alias.pool, pool, sizeof(*pool)));
}
static void check_completion_binding(
    const struct i915_tkernel_3d_rcs_context_id_pool *pool) {
    static struct i915_tkernel_3d_rcs_completion_binding binding, saved;
    struct i915_gpu_engine_memory_plan memory, saved_memory;
    union {
        struct i915_gpu_engine_memory_plan memory;
        struct i915_tkernel_3d_rcs_completion_binding binding;
    } memory_alias;
    static union {
        struct i915_tkernel_3d_rcs_context_id_pool pool;
        struct i915_tkernel_3d_rcs_completion_binding binding;
    } pool_alias;
    const uint32_t seqnos[] = {0U, 1U, 5U, 0x7FFFFFFFU, 0x80000000U, 0xFFFFFFFFU};
    unsigned before_reads = reads, before_writes = writes;
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    saved_memory = memory;
    for (unsigned s = 0; s < sizeof(seqnos) / sizeof(seqnos[0]); s++) {
        assert(i915_tkernel_3d_build_rcs_completion_binding(generation,
            1U, 0x1234ULL, seqnos[s], &memory, pool, &binding) == 0);
        assert(binding.generation == generation && binding.fence_context == 0x1234ULL);
        assert(binding.software_context_id == 1U && binding.fence_seqno == seqnos[s]);
        assert(binding.initial_seqno == seqnos[s] - 1U);
        assert(!tk3d_rcs_seqno_passed(binding.initial_seqno, binding.fence_seqno));
        assert(binding.completion_address == 0x0231C000U);
        const uint32_t words[6] = {
            0x7A000004U, 0x10105000U, 0x0231C000U, 0U, seqnos[s], 0U
        };
        const uint32_t masks[6] = {
            0xFFFF06FFU,
            (1U << 0) | (1U << 2) | (1U << 3) | (1U << 4) |
            (1U << 5) | (1U << 10) | (1U << 11) | (1U << 12) |
            (1U << 13) | (3U << 14) | (1U << 20) | (1U << 21) |
            (1U << 23) | (1U << 24) | (1U << 28),
            0xFFFFFFFCU, 0x0000FFFFU, 0xFFFFFFFFU, 0xFFFFFFFFU
        };
        assert(!memcmp(binding.post_sync_words, words, sizeof(words)));
        assert(!memcmp(binding.post_sync_known_bits, masks, sizeof(masks)));
        assert(binding.end_state_words[0] == 0x7A000004U);
        assert(binding.end_state_words[1] == 0x00100202U);
        for (unsigned i = 0; i < 6; i++) {
            if (i >= 2) assert(binding.end_state_words[i] == 0U);
            assert(binding.end_state_known_bits[i] ==
                (masks[i] | (i == 1 ? (1U << 1) | (1U << 9) : 0U)));
        }
        assert(binding.missing_dependencies == 0x3FU);
        assert(!binding.execution_permitted && !binding.reclaim_permitted);
        assert(i915_tkernel_3d_verify_rcs_completion_binding(generation,
            1U, 0x1234ULL, seqnos[s], &memory, pool, &binding) == 0);
        check_completion_slot(&memory, pool, &binding);
    }
    saved = binding;
    for (unsigned byte = 0; byte <
            offsetof(struct i915_tkernel_3d_rcs_completion_binding, end_state_known_bits) +
                sizeof(binding.end_state_known_bits);
            byte++) for (unsigned bit = 0; bit < 8; bit++) {
        ((unsigned char *)&binding)[byte] ^= 1U << bit;
        assert(i915_tkernel_3d_verify_rcs_completion_binding(generation,
            1U, 0x1234ULL, 0xFFFFFFFFU, &memory, pool, &binding) == -1);
        struct i915_tkernel_3d_rcs_completion_slot_observation observation, snapshot;
        memset(&observation, 0xA5, sizeof(observation));
        snapshot = observation;
        assert(i915_tkernel_3d_evaluate_rcs_completion_slot(generation,
            1U, 0x1234ULL, 0xFFFFFFFFU, &memory, pool, &binding,
            0xFFFFFFFFULL, &observation) == -1);
        assert(!memcmp(&observation, &snapshot, sizeof(observation)));
        binding = saved;
    }
    for (unsigned fault = 0; fault < 10; fault++) {
        uint64_t gen = generation, fence = 0x1234ULL;
        uint32_t id = 1U;
        if (fault == 0) gen = 0;
        if (fault == 1) gen++;
        if (fault == 2) fence = 0;
        if (fault == 3) id = 0;
        if (fault == 4) id = I915_TKERNEL_3D_RCS_CONTEXT_ID_MAX + 1U;
        if (fault == 5) id = 3U;
        if (fault == 6) memory.aperture_offset++;
        if (fault == 7) memory.stolen_phys++;
        if (fault == 8) memory.blocks[5].bytes = 4096U;
        if (fault == 9) memory.reserved_bytes -= 4096U;
        assert(i915_tkernel_3d_build_rcs_completion_binding(gen, id, fence,
            0xFFFFFFFFU, &memory, pool, &binding) != 0);
        assert(!memcmp(&binding, &saved, sizeof(binding)));
        memory = saved_memory;
    }
    for (unsigned missing = 0; missing < 3; missing++) {
        assert(i915_tkernel_3d_build_rcs_completion_binding(generation,
            1U, 0x1234ULL, 0xFFFFFFFFU, missing == 0 ? NULL : &memory,
            missing == 1 ? NULL : pool, missing == 2 ? NULL : &binding) == -1);
        assert(i915_tkernel_3d_verify_rcs_completion_binding(generation,
            1U, 0x1234ULL, 0xFFFFFFFFU, missing == 0 ? NULL : &memory,
            missing == 1 ? NULL : pool, missing == 2 ? NULL : &binding) == -1);
        assert(!memcmp(&binding, &saved, sizeof(binding)));
    }
    memory_alias.memory = memory;
    pool_alias.pool = *pool;
    assert(i915_tkernel_3d_build_rcs_completion_binding(generation,
        1U, 0x1234ULL, 0xFFFFFFFFU, &memory_alias.memory,
        pool, &memory_alias.binding) == -1);
    assert(i915_tkernel_3d_verify_rcs_completion_binding(generation,
        1U, 0x1234ULL, 0xFFFFFFFFU, &memory_alias.memory,
        pool, &memory_alias.binding) == -1);
    assert(!memcmp(&memory_alias.memory, &memory, sizeof(memory)));
    assert(i915_tkernel_3d_build_rcs_completion_binding(generation,
        1U, 0x1234ULL, 0xFFFFFFFFU, &memory,
        &pool_alias.pool, &pool_alias.binding) == -1);
    assert(i915_tkernel_3d_verify_rcs_completion_binding(generation,
        1U, 0x1234ULL, 0xFFFFFFFFU, &memory,
        &pool_alias.pool, &pool_alias.binding) == -1);
    assert(!memcmp(&pool_alias.pool, pool, sizeof(*pool)));
    assert(i915_tkernel_3d_verify_rcs_completion_binding(generation,
        2U, 0x1234ULL, 0xFFFFFFFFU, &memory, pool, &binding) == -1);
    assert(i915_tkernel_3d_verify_rcs_completion_binding(generation,
        1U, 0x1235ULL, 0xFFFFFFFFU, &memory, pool, &binding) == -1);
    assert(i915_tkernel_3d_verify_rcs_completion_binding(generation,
        1U, 0x1234ULL, 0U, &memory, pool, &binding) == -1);
    memory.aperture_offset = 0x04000000U;
    assert(i915_tkernel_3d_verify_rcs_completion_binding(generation,
        1U, 0x1234ULL, 0xFFFFFFFFU, &memory, pool, &binding) == -1);
    assert(i915_tkernel_3d_build_rcs_completion_binding(generation,
        1U, 0x1234ULL, 0xFFFFFFFFU, &memory, pool, &binding) == 0);
    assert(binding.completion_address == 0x0431C000U);
    assert(binding.post_sync_words[2] == 0x0431C000U);
    check_completion_slot(&memory, pool, &binding);
    assert(i915_tkernel_3d_verify_rcs_completion_binding(generation,
        1U, 0x1234ULL, 0xFFFFFFFFU, &memory, pool, &binding) == 0);
    assert(reads == before_reads && writes == before_writes);
}
static void check_completion_matrix(
    const struct i915_tkernel_3d_rcs_context_id_pool *pool,
    const struct i915_tkernel_3d_rcs_csb_ports *ports) {
    static const struct {
        uint32_t expected, observed, passed;
    } seqnos[] = {
        {0U, 0U, 1U}, {5U, 0U, 0U}, {5U, 5U, 1U},
        {0xFFFFFFF0U, 5U, 1U}, {0U, 0x7FFFFFFFU, 1U},
        {0U, 0x80000000U, 0U}, {0U, 0x80000001U, 0U},
        {0U, 0xFFFFFFFFU, 0U}
    };
    static struct i915_tkernel_3d_rcs_csb_ports ledger;
    static struct i915_tkernel_3d_rcs_completion_observation result;
    unsigned s, source, out, flags, error, cases = 0U, consistent = 0U;
    unsigned old_reads = reads, old_writes = writes;
    for (s = 0; s < sizeof(seqnos) / sizeof(seqnos[0]); s++)
        for (source = 0; source <= I915_TKERNEL_3D_RCS_HWSP_SOURCE_SOFTWARE_MARKER;
             source++)
            for (out = 0; out < 2; out++)
                for (flags = 0; flags < 16; flags++)
                    for (error = 0; error < 3; error++) {
                        uint32_t reached = seqnos[s].passed &&
                            source == I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU;
                        uint32_t expected = reached && out && flags == 11U &&
                            error == 1U;
                        ledger = *ports;
                        if (!out) {
                            ledger.schedule_out_mask[0] &= ~1U;
                            ledger.schedule_out_count--;
                        }
                        assert(i915_tkernel_3d_evaluate_rcs_completion_observation(
                            generation, 1U, 0x1234ULL, seqnos[s].expected,
                            seqnos[s].observed, source,
                            flags & 1U, (flags >> 1) & 1U,
                            (flags >> 2) & 1U, (flags >> 3) & 1U,
                            error != 0U, error == 2U ? -5 : 0,
                            pool, &ledger, &result) == 0);
                        assert(result.seqno_comparison_passed == seqnos[s].passed);
                        assert(result.fence_seqno_reached == reached);
                        assert(result.csb_schedule_out_seen == out);
                        assert(result.observation_consistent == expected);
                        assert(result.missing_dependencies == 0x3FU);
                        assert(result.execution_permitted == 0U);
                        assert(result.reclaim_permitted == 0U);
                        consistent += result.observation_consistent;
                        cases++;
                    }
    assert(cases == 2304U && consistent == 4U);
    assert(reads == old_reads && writes == old_writes);
}
static void check_same_id_csb_freshness(void) {
    static struct i915_tkernel_3d_rcs_context_id_pool pool, saved_pool;
    static struct i915_tkernel_3d_rcs_csb_ports completed, queued, saved_ports;
    static struct i915_tkernel_3d_rcs_csb_ports accepted;
    static struct i915_gpu_engine_csb_batch batch, stale, saved_batch;
    static struct i915_gpu_engine_csb_result result, saved_result, first, second;
    static struct i915_tkernel_3d_rcs_completion_observation observation;
    uint64_t old_pair[2] = {0ULL, 0ULL};
    uint32_t head, request, id, enter, leave, fault, observed;
    unsigned old_reads = reads, old_writes = writes, layouts = 0U;

    assert(i915_tkernel_3d_init_rcs_context_id_pool(generation, &pool) == 0);
    for (id = 1U; id <= 7U; id++) {
        uint32_t allocated = 0U;
        assert(i915_tkernel_3d_allocate_rcs_context_id(generation,
            &pool, &allocated) == 0 && allocated == id);
    }
    saved_pool = pool;
    for (head = 0U; head < I915_GPU_ENGINE_CSB_ENTRIES; head++) {
        assert(i915_tkernel_3d_init_rcs_csb_ports(generation, &completed) == 0);
        memset(&batch, 0, sizeof(batch));
        batch.generation = generation;
        batch.head = head;
        batch.write_pointer = head;
        for (id = 0U; id < I915_GPU_ENGINE_CSB_ENTRIES; id++)
            batch.entries[id] = UINT64_MAX;
        for (request = 1U; request <= 6U; request++) {
            id = request % 6U + 1U;
            enter = (batch.head + 1U) % I915_GPU_ENGINE_CSB_ENTRIES;
            leave = (enter + 1U) % I915_GPU_ENGINE_CSB_ENTRIES;
            batch.entries[enter] = (uint64_t)(id << 15) | 1ULL |
                (0x03FF8000ULL << 32);
            batch.entries[leave] = 0x03FF8000ULL | ((uint64_t)id << 47);
            batch.write_pointer = leave;
            completed.pending_count = 1U;
            completed.pending_context_ids[0] = id;
            assert(i915_tkernel_3d_process_rcs_csb_batch(generation, &batch,
                &pool, &completed, &result) == 0);
            assert(result.events_consumed == 2U && result.queue_promotions == 1U);
            assert(completed.schedule_out_count == request);
            assert(!completed.active_count && !completed.pending_count);
            assert(!result.execution_permitted);
            if (request == 1U) {
                old_pair[0] = batch.entries[enter];
                old_pair[1] = batch.entries[leave];
                first = result;
            }
            batch.head = result.next_head;
        }
        assert(batch.head == head && completed.schedule_out_mask[0] == 0x3FU);
        enter = (head + 1U) % I915_GPU_ENGINE_CSB_ENTRIES;
        leave = (enter + 1U) % I915_GPU_ENGINE_CSB_ENTRIES;
        /* Producer advances after one full ring; the old ID-2 pair stays put. */
        assert(batch.entries[enter] == old_pair[0] &&
            batch.entries[leave] == old_pair[1]);
        batch.write_pointer = leave;
        stale = batch;
        assert(i915_tkernel_3d_parse_rcs_csb_batch(generation, &stale,
            &pool, &result) == 0);
        assert(i915_tkernel_3d_parse_rcs_csb_batch(generation, &stale,
            &pool, &second) == 0);
        assert(!memcmp(&result, &first, sizeof(result)));
        assert(!memcmp(&result, &second, sizeof(result)));

        for (fault = 0U; fault < 6U; fault++) {
            queued = completed;
            queued.pending_count = 1U;
            queued.pending_context_ids[0] = 2U;
            batch = stale;
            if (fault == 1U || fault >= 3U)
                queued.schedule_out_mask[0] &= ~(1U << 1);
            if (fault == 2U || fault >= 3U)
                queued.schedule_out_count--;
            if (fault >= 3U)
                assert(i915_tkernel_3d_verify_rcs_csb_ports(generation,
                    &pool, &queued) == 0);
            if (fault == 4U) {
                batch.entries[enter] = (7ULL << 15) | 1ULL |
                    (0x03FF8000ULL << 32);
                batch.entries[leave] = 0x03FF8000ULL | (7ULL << 47);
            }
            if (fault == 5U) batch.generation++;
            saved_ports = queued;
            saved_batch = batch;
            memset(&result, 0xA5, sizeof(result));
            saved_result = result;
            if (fault == 3U) {
                /* RAM-only counterexample, not authorization to erase a ledger. */
                assert(i915_tkernel_3d_process_rcs_csb_batch(generation, &batch,
                    &pool, &queued, &result) == 0);
                assert(result.events_consumed == 2U &&
                    result.events[0].context_to == 2U &&
                    result.events[1].context_away == 2U);
                assert(!memcmp(&result, &first, sizeof(result)));
                assert(!memcmp(&queued, &completed, sizeof(queued)));
                assert(!result.execution_permitted);
                accepted = queued;
            } else {
                assert(i915_tkernel_3d_process_rcs_csb_batch(generation, &batch,
                    &pool, &queued, &result) == I915_GPU_ENGINE_ERR_STATE);
                assert(!memcmp(&queued, &saved_ports, sizeof(queued)));
                assert(!memcmp(&result, &saved_result, sizeof(result)));
            }
            assert(!memcmp(&batch, &saved_batch, sizeof(batch)));
            assert(!memcmp(&pool, &saved_pool, sizeof(pool)));
        }
        for (observed = 1U; observed <= 7U; observed += 6U) {
            assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
                2U, 0x1234ULL, 7U, observed,
                I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 1U, 1U, 0U, 1U, 1U, 0,
                &pool, &accepted, &observation) == 0);
            assert(observation.csb_schedule_out_seen == 1U);
            assert(observation.observation_consistent == (observed == 7U));
            assert(!observation.execution_permitted && !observation.reclaim_permitted);
        }
        queued = completed;
        queued.schedule_out_mask[0] &= ~(1U << 1);
        queued.schedule_out_count--;
        queued.pending_count = 1U;
        queued.pending_context_ids[0] = 2U;
        saved_ports = queued;
        batch = stale;
        batch.write_pointer = batch.head;
        assert(i915_tkernel_3d_process_rcs_csb_batch(generation, &batch,
            &pool, &queued, &result) == 0);
        assert(result.events_consumed == 0U && !result.execution_permitted);
        assert(!memcmp(&queued, &saved_ports, sizeof(queued)));
        assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
            2U, 0x1234ULL, 7U, 7U,
            I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 1U, 1U, 0U, 1U, 1U, 0,
            &pool, &queued, &observation) == 0);
        assert(!observation.csb_schedule_out_seen && !observation.observation_consistent);
        assert(!observation.execution_permitted && !observation.reclaim_permitted);
        layouts++;
    }
    assert(layouts == 12U && reads == old_reads && writes == old_writes);
}
static void check_unused_slot_csb_freshness(void) {
    static const uint32_t contexts[4] = {1U, 2U, 3U, 2U};
    static struct i915_tkernel_3d_rcs_context_id_pool pool, saved_pool;
    static struct i915_tkernel_3d_rcs_csb_ports requests[4], archived[4];
    static struct i915_gpu_engine_csb_batch batch, before_fourth, saved_batch;
    static struct i915_gpu_engine_csb_result result, saved_result;
    uint64_t pair[2], mask;
    uint32_t head, request, id, enter, leave, seen, visibility, word, slot;
    unsigned old_reads = reads, old_writes = writes;
    unsigned rejected = 0U, completed = 0U, pending = 0U, replayed_cursor = 0U;

    assert(i915_tkernel_3d_init_rcs_context_id_pool(generation, &pool) == 0);
    for (id = 1U; id <= 3U; id++) {
        uint32_t allocated = 0U;
        assert(i915_tkernel_3d_allocate_rcs_context_id(generation,
            &pool, &allocated) == 0 && allocated == id);
    }
    saved_pool = pool;
    for (head = 0U; head < I915_GPU_ENGINE_CSB_ENTRIES; head++) {
        memset(&batch, 0, sizeof(batch));
        batch.generation = generation;
        batch.head = head;
        batch.write_pointer = head;
        seen = 0U;
        for (slot = 0U; slot < I915_GPU_ENGINE_CSB_ENTRIES; slot++)
            batch.entries[slot] = UINT64_MAX;
        for (request = 0U; request < 4U; request++) {
            assert(i915_tkernel_3d_init_rcs_csb_ports(generation,
                &requests[request]) == 0);
            requests[request].pending_count = 1U;
            requests[request].pending_context_ids[0] = contexts[request];
        }
        for (request = 0U; request < 3U; request++) {
            id = contexts[request];
            enter = (batch.head + 1U) % I915_GPU_ENGINE_CSB_ENTRIES;
            leave = (enter + 1U) % I915_GPU_ENGINE_CSB_ENTRIES;
            assert(!(seen & ((1U << enter) | (1U << leave))));
            assert(batch.entries[enter] == UINT64_MAX &&
                batch.entries[leave] == UINT64_MAX);
            batch.entries[enter] = (uint64_t)(id << 15) | 1ULL |
                (0x03FF8000ULL << 32);
            batch.entries[leave] = 0x03FF8000ULL | ((uint64_t)id << 47);
            batch.write_pointer = leave;
            assert(i915_tkernel_3d_process_rcs_csb_batch(generation, &batch,
                &pool, &requests[request], &result) == 0);
            assert(result.events_consumed == 2U && result.queue_promotions == 1U);
            assert(!result.execution_permitted);
            assert(requests[request].schedule_out_count == 1U &&
                requests[request].schedule_out_mask[0] == (1U << (id - 1U)));
            assert(!requests[request].active_count && !requests[request].pending_count);
            seen |= (1U << enter) | (1U << leave);
            batch.head = result.next_head;
        }
        memcpy(archived, requests, sizeof(archived));
        before_fourth = batch;
        enter = (batch.head + 1U) % I915_GPU_ENGINE_CSB_ENTRIES;
        leave = (enter + 1U) % I915_GPU_ENGINE_CSB_ENTRIES;
        assert(!(seen & ((1U << enter) | (1U << leave))));
        assert(batch.entries[enter] == UINT64_MAX && batch.entries[leave] == UINT64_MAX);
        pair[0] = batch.entries[(head + 3U) % I915_GPU_ENGINE_CSB_ENTRIES];
        pair[1] = batch.entries[(head + 4U) % I915_GPU_ENGINE_CSB_ENTRIES];
        assert(pair[0] == ((2ULL << 15) | 1ULL | (0x03FF8000ULL << 32)) &&
            pair[1] == (0x03FF8000ULL | (2ULL << 47)));

        /* Independent visibility histories, not retries of a live request. */
        for (visibility = 0U; visibility < 19U; visibility++) {
            batch = before_fourth;
            requests[3] = archived[3];
            batch.write_pointer = leave;
            for (word = 0U; word < 4U; word++) {
                if (visibility < 16U && !(visibility & (1U << word))) continue;
                slot = word < 2U ? enter : leave;
                mask = 0xFFFFFFFFULL << ((word & 1U) * 32U);
                batch.entries[slot] = (batch.entries[slot] & ~mask) |
                    (pair[word / 2U] & mask);
            }
            if (visibility == 16U) {
                batch.entries[enter] = (1ULL << 15) | 1ULL |
                    (0x03FF8000ULL << 32);
                batch.entries[leave] = 0x03FF8000ULL | (1ULL << 47);
            }
            if (visibility == 17U) batch.write_pointer = batch.head;
            if (visibility == 18U) {
                batch = before_fourth;
                batch.head = (head + 2U) % I915_GPU_ENGINE_CSB_ENTRIES;
                batch.write_pointer = (head + 4U) % I915_GPU_ENGINE_CSB_ENTRIES;
            }
            saved_batch = batch;
            memset(&result, 0xA5, sizeof(result));
            saved_result = result;
            if (visibility < 15U || visibility == 16U) {
                assert(i915_tkernel_3d_process_rcs_csb_batch(generation, &batch,
                    &pool, &requests[3], &result) == I915_GPU_ENGINE_ERR_STATE);
                assert(!memcmp(&requests[3], &archived[3], sizeof(requests[3])));
                assert(!memcmp(&result, &saved_result, sizeof(result)));
                rejected++;
            } else {
                assert(i915_tkernel_3d_process_rcs_csb_batch(generation, &batch,
                    &pool, &requests[3], &result) == 0);
                assert(!result.execution_permitted);
                if (visibility == 15U || visibility == 18U) {
                    assert(result.events_consumed == 2U && result.queue_promotions == 1U);
                    assert(requests[3].schedule_out_count == 1U &&
                        requests[3].schedule_out_mask[0] == (1U << 1));
                    assert(!requests[3].active_count && !requests[3].pending_count);
                    if (visibility == 15U) {
                        assert(result.next_head == leave);
                        completed++;
                    } else {
                        assert(batch.entries[enter] == UINT64_MAX &&
                            batch.entries[leave] == UINT64_MAX);
                        assert(result.next_head == batch.write_pointer);
                        replayed_cursor++;
                    }
                } else {
                    assert(result.events_consumed == 0U);
                    assert(!memcmp(&requests[3], &archived[3], sizeof(requests[3])));
                    pending++;
                }
            }
            assert(!memcmp(requests, archived, 3U * sizeof(requests[0])));
            assert(!memcmp(&batch, &saved_batch, sizeof(batch)));
            assert(!memcmp(&pool, &saved_pool, sizeof(pool)));
        }
    }
    assert(rejected == 192U && completed == 12U && pending == 12U);
    assert(replayed_cursor == 12U);
    assert(reads == old_reads && writes == old_writes);
}
static void check_first_reused_slot_csb_freshness(void) {
    static const uint32_t contexts[7] = {1U, 2U, 3U, 2U, 3U, 2U, 3U};
    static struct i915_tkernel_3d_rcs_context_id_pool pool, saved_pool;
    static struct i915_tkernel_3d_rcs_csb_ports requests[7], archived[7], second_ports;
    static struct i915_tkernel_3d_rcs_csb_ports global_ports, saved_global;
    static struct i915_gpu_engine_csb_batch batch, before_seventh, saved_batch, overrun;
    static struct i915_gpu_engine_csb_result result, second, saved_result, normal;
    static struct i915_tkernel_3d_rcs_completion_observation observation;
    const uint64_t pair[2] = {
        (3ULL << 15) | 1ULL | (0x03FF8000ULL << 32),
        0x03FF8000ULL | (3ULL << 47)
    };
    uint64_t old_pair[2], mask;
    uint32_t head, request, id, enter, leave, slot, word, visibility, fault, cursor;
    uint32_t seen, consumed, observed;
    unsigned old_reads = reads, old_writes = writes;
    unsigned rejected = 0U, complete = 0U, pending = 0U, partial = 0U;
    unsigned misleading = 0U, overruns = 0U;
    int status, second_status;

    assert(i915_tkernel_3d_init_rcs_context_id_pool(generation, &pool) == 0);
    for (id = 1U; id <= 3U; id++) {
        uint32_t allocated = 0U;
        assert(i915_tkernel_3d_allocate_rcs_context_id(generation,
            &pool, &allocated) == 0 && allocated == id);
    }
    saved_pool = pool;
    for (head = 0U; head < I915_GPU_ENGINE_CSB_ENTRIES; head++) {
        assert(i915_tkernel_3d_init_rcs_csb_ports(generation, &global_ports) == 0);
        memset(&batch, 0, sizeof(batch));
        batch.generation = generation;
        batch.head = head;
        batch.write_pointer = head;
        seen = consumed = 0U;
        for (slot = 0U; slot < I915_GPU_ENGINE_CSB_ENTRIES; slot++)
            batch.entries[slot] = UINT64_MAX;
        for (request = 0U; request < 7U; request++) {
            assert(i915_tkernel_3d_init_rcs_csb_ports(generation,
                &requests[request]) == 0);
            requests[request].pending_count = 1U;
            requests[request].pending_context_ids[0] = contexts[request];
        }
        for (request = 0U; request < 6U; request++) {
            id = contexts[request];
            enter = (batch.head + 1U) % I915_GPU_ENGINE_CSB_ENTRIES;
            leave = (enter + 1U) % I915_GPU_ENGINE_CSB_ENTRIES;
            assert(!(seen & ((1U << enter) | (1U << leave))));
            batch.entries[enter] = (uint64_t)(id << 15) | 1ULL |
                (0x03FF8000ULL << 32);
            batch.entries[leave] = 0x03FF8000ULL | ((uint64_t)id << 47);
            batch.write_pointer = leave;
            if (request < 3U) {
                global_ports.pending_count = 1U;
                global_ports.pending_context_ids[0] = id;
                assert(i915_tkernel_3d_process_rcs_csb_batch(generation, &batch,
                    &pool, &global_ports, &result) == 0);
                requests[request] = global_ports;
            } else {
                assert(i915_tkernel_3d_process_rcs_csb_batch(generation, &batch,
                    &pool, &requests[request], &result) == 0);
            }
            assert(result.events_consumed == 2U && result.queue_promotions == 1U);
            assert(!result.execution_permitted);
            assert(requests[request].schedule_out_count ==
                (request < 3U ? request + 1U : 1U));
            assert(requests[request].schedule_out_mask[0] ==
                (request < 3U ? (1U << (request + 1U)) - 1U : 1U << (id - 1U)));
            assert(!requests[request].active_count && !requests[request].pending_count);
            seen |= (1U << enter) | (1U << leave);
            consumed += result.events_consumed;
            batch.head = result.next_head;
        }
        assert(seen == 0xFFFU && consumed == 12U && batch.head == head);
        assert(global_ports.schedule_out_count == 3U &&
            global_ports.schedule_out_mask[0] == 7U);
        assert(!global_ports.active_count && !global_ports.pending_count);
        saved_global = global_ports;
        memcpy(archived, requests, sizeof(archived));
        before_seventh = batch;
        enter = (head + 1U) % I915_GPU_ENGINE_CSB_ENTRIES;
        leave = (enter + 1U) % I915_GPU_ENGINE_CSB_ENTRIES;
        old_pair[0] = batch.entries[enter];
        old_pair[1] = batch.entries[leave];
        assert(old_pair[0] == ((1ULL << 15) | 1ULL | (0x03FF8000ULL << 32)));
        assert(old_pair[1] == (0x03FF8000ULL | (1ULL << 47)));
        assert((old_pair[0] ^ pair[0]) == 0x10000ULL);
        assert((old_pair[1] ^ pair[1]) == (0x10000ULL << 32));

        /* Separate visibility histories; identical constant words are not freshness. */
        for (visibility = 0U; visibility < 16U; visibility++) {
            batch = before_seventh;
            batch.write_pointer = leave;
            for (word = 0U; word < 4U; word++) {
                if (!(visibility & (1U << word))) continue;
                slot = word < 2U ? enter : leave;
                mask = 0xFFFFFFFFULL << ((word & 1U) * 32U);
                batch.entries[slot] = (batch.entries[slot] & ~mask) |
                    (pair[word / 2U] & mask);
            }
            saved_batch = batch;
            requests[6] = second_ports = archived[6];
            memset(&result, 0xA5, sizeof(result));
            second = saved_result = result;
            status = i915_tkernel_3d_process_rcs_csb_batch(generation, &batch,
                &pool, &requests[6], &result);
            second_status = i915_tkernel_3d_process_rcs_csb_batch(generation, &batch,
                &pool, &second_ports, &second);
            assert(status == second_status);
            assert(!memcmp(&result, &second, sizeof(result)));
            assert(!memcmp(&requests[6], &second_ports, sizeof(second_ports)));
            if ((visibility & 9U) == 9U) {
                assert(status == 0 && result.events_consumed == 2U &&
                    result.queue_promotions == 1U && result.next_head == leave);
                assert(result.events[0].context_to == 3U &&
                    result.events[1].context_away == 3U);
                assert(!result.execution_permitted);
                assert(requests[6].schedule_out_count == 1U &&
                    requests[6].schedule_out_mask[0] == (1U << 2));
                assert(!requests[6].active_count && !requests[6].pending_count);
                assert(batch.entries[enter] == pair[0] && batch.entries[leave] == pair[1]);
                normal = result;
                complete++;
            } else {
                assert(status == I915_GPU_ENGINE_ERR_STATE);
                assert(!memcmp(&requests[6], &archived[6], sizeof(requests[6])));
                assert(!memcmp(&result, &saved_result, sizeof(result)));
                rejected++;
            }
            for (slot = 0U; slot < I915_GPU_ENGINE_CSB_ENTRIES; slot++)
                if (slot != enter && slot != leave)
                    assert(batch.entries[slot] == before_seventh.entries[slot]);
            assert(!memcmp(requests, archived, 6U * sizeof(requests[0])));
            assert(!memcmp(&global_ports, &saved_global, sizeof(global_ports)));
            assert(!memcmp(&batch, &saved_batch, sizeof(batch)));
            assert(!memcmp(&pool, &saved_pool, sizeof(pool)));
        }
        for (observed = 5U; observed <= 8U; observed++) {
            if (observed == 6U) continue;
            assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
                3U, 0x1234ULL, 7U, observed,
                I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 1U, 1U, 0U, 1U, 1U, 0,
                &pool, &requests[6], &observation) == 0);
            assert(observation.observation_consistent == (observed >= 7U));
            assert(observation.missing_dependencies == 0x3FU);
            assert(!observation.execution_permitted && !observation.reclaim_permitted);
        }
        for (fault = 0U; fault < 6U; fault++) {
            batch = before_seventh;
            batch.write_pointer = leave;
            batch.entries[enter] = pair[0];
            batch.entries[leave] = pair[1];
            requests[6] = archived[6];
            if (fault == 0U) {
                batch.entries[enter] = (2ULL << 15) | 1ULL | (0x03FF8000ULL << 32);
                batch.entries[leave] = 0x03FF8000ULL | (2ULL << 47);
            }
            if (fault == 1U) batch.generation++;
            if (fault == 2U) batch.write_pointer = head;
            if (fault == 3U) batch.write_pointer = enter;
            if (fault == 4U) {
                /* The request-3 cursor replays its old ID-3 pair, not the new pair. */
                batch = before_seventh;
                batch.head = (head + 4U) % I915_GPU_ENGINE_CSB_ENTRIES;
                batch.write_pointer = (head + 6U) % I915_GPU_ENGINE_CSB_ENTRIES;
            }
            if (fault == 5U) batch.entries[(head + 3U) % I915_GPU_ENGINE_CSB_ENTRIES] ^= 1ULL;
            saved_batch = batch;
            memset(&result, 0xA5, sizeof(result));
            saved_result = result;
            status = i915_tkernel_3d_process_rcs_csb_batch(generation, &batch,
                &pool, &requests[6], &result);
            if (fault < 2U) {
                assert(status == I915_GPU_ENGINE_ERR_STATE);
                assert(!memcmp(&requests[6], &archived[6], sizeof(requests[6])));
                assert(!memcmp(&result, &saved_result, sizeof(result)));
                rejected++;
            } else {
                assert(status == 0 && !result.execution_permitted);
                assert(result.events_consumed == (fault == 2U ? 0U : fault == 3U ? 1U : 2U));
                assert(requests[6].schedule_out_count == (fault >= 4U));
                assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
                    3U, 0x1234ULL, 7U, 7U,
                    I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 1U, 1U, 0U, 1U, 1U, 0,
                    &pool, &requests[6], &observation) == 0);
                assert(observation.observation_consistent == (fault >= 4U));
                assert(!observation.execution_permitted && !observation.reclaim_permitted);
                if (fault == 2U) {
                    assert(!memcmp(&requests[6], &archived[6], sizeof(requests[6])));
                    pending++;
                } else if (fault == 3U) {
                    assert(requests[6].active_count == 1U &&
                        requests[6].active_context_ids[0] == 3U &&
                        !requests[6].pending_count && result.queue_promotions == 1U);
                    partial++;
                } else {
                    assert(!requests[6].active_count && !requests[6].pending_count);
                    assert(requests[6].schedule_out_mask[0] == (1U << 2));
                    if (fault == 4U) {
                        assert(result.next_head != leave);
                        assert(batch.entries[enter] == old_pair[0] &&
                            batch.entries[leave] == old_pair[1]);
                    } else {
                        assert(batch.entries[(head + 3U) % I915_GPU_ENGINE_CSB_ENTRIES] !=
                            before_seventh.entries[(head + 3U) % I915_GPU_ENGINE_CSB_ENTRIES]);
                    }
                    misleading++;
                }
            }
            assert(!memcmp(requests, archived, 6U * sizeof(requests[0])));
            assert(!memcmp(&global_ports, &saved_global, sizeof(global_ports)));
            assert(!memcmp(&batch, &saved_batch, sizeof(batch)));
            assert(!memcmp(&pool, &saved_pool, sizeof(pool)));
        }

        /* Two events and fourteen events can leave exactly the same observation. */
        batch = before_seventh;
        batch.write_pointer = leave;
        batch.entries[enter] = pair[0];
        batch.entries[leave] = pair[1];
        overrun = before_seventh;
        cursor = head;
        for (request = 0U; request < 7U; request++) {
            id = contexts[request];
            slot = (cursor + 1U) % I915_GPU_ENGINE_CSB_ENTRIES;
            cursor = (slot + 1U) % I915_GPU_ENGINE_CSB_ENTRIES;
            overrun.entries[slot] = (uint64_t)(id << 15) | 1ULL |
                (0x03FF8000ULL << 32);
            overrun.entries[cursor] = 0x03FF8000ULL | ((uint64_t)id << 47);
        }
        overrun.write_pointer = cursor;
        assert(!memcmp(&batch, &overrun, sizeof(batch)));
        requests[6] = archived[6];
        saved_batch = overrun;
        assert(i915_tkernel_3d_process_rcs_csb_batch(generation, &overrun,
            &pool, &requests[6], &result) == 0);
        assert(!memcmp(&result, &normal, sizeof(result)) && !result.execution_permitted);
        assert(!memcmp(&overrun, &saved_batch, sizeof(overrun)));
        assert(!memcmp(requests, archived, 6U * sizeof(requests[0])));
        assert(!memcmp(&global_ports, &saved_global, sizeof(global_ports)));
        assert(!memcmp(&pool, &saved_pool, sizeof(pool)));
        overruns++;
    }
    assert(complete == 48U && rejected == 168U);
    assert(pending == 12U && partial == 12U && misleading == 24U && overruns == 12U);
    assert(reads == old_reads && writes == old_writes);
}
static void check_smoke(void) {
    static struct i915_tkernel_3d_rcs_descriptor descriptor, descriptor_saved;
    static struct i915_tkernel_3d_rcs_context_id_pool id_pool_saved;
    static struct i915_tkernel_3d_rcs_context_id_pool allocated_pool_saved;
    static struct i915_tkernel_3d_rcs_descriptor allocated_descriptor_saved;
    static struct i915_gpu_engine_csb_batch csb_batch;
    static struct i915_gpu_engine_csb_result csb_result, csb_result_saved;
    static struct i915_tkernel_3d_rcs_csb_ports rcs_ports, rcs_ports_saved;
    static struct i915_tkernel_3d_rcs_completion_observation completion;
    static struct i915_tkernel_3d_rcs_completion_observation completion_saved;
    uint32_t allocated_id = 0U;
    unsigned old_reads = reads, old_writes = writes;
    smoke_inputs();
    assert(smoke_build() == 0 && smoke_verify() == 0);
    assert(reads == old_reads && writes == old_writes);
    assert(smoke_image.generation == generation);
    assert(smoke_image.context_bytes == 57344 && smoke_image.ring_tail == 32);
    assert(smoke_image.context_aperture == 0x02003000);
    assert(smoke_image.workaround_aperture == 0x02011000);
    assert(smoke_image.ring_aperture == 0x02014000);
    assert(smoke_image.batch_address == 0x02019000);
    assert(smoke_image.completion_address == 0x0231C000);
    assert(smoke_image.vertex_buffer_address == 0x0201B000);
    assert(smoke_image.vertex_payload_bytes == 48);
    assert(!smoke_image.vertex_payload_rendered);
    assert(smoke_image.render_target_address == 0x0231D000);
    assert(smoke_image.render_target_width == 64 &&
        smoke_image.render_target_height == 64);
    assert(smoke_image.render_target_pitch == 256 &&
        smoke_image.render_target_bytes == 16384);
    assert(smoke_image.missing_dependencies == 63 && !smoke_image.execution_permitted);
    memset(&allocated_descriptor_pool, 0,
        sizeof(allocated_descriptor_pool));
    assert(i915_tkernel_3d_init_rcs_context_id_pool(generation,
        &allocated_descriptor_pool) == 0);
    memset(&descriptor, 0xA5, sizeof(descriptor));
    assert(i915_tkernel_3d_allocate_rcs_descriptor(generation,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &allocated_descriptor_pool, &descriptor) == 0);
    assert(descriptor.software_context_id == 1U);
    assert(allocated_descriptor_pool.allocated_count == 1U);
    assert(i915_tkernel_3d_verify_rcs_descriptor(generation, 1U,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &descriptor) == 0);
    assert(i915_tkernel_3d_verify_allocated_rcs_descriptor(generation,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &allocated_descriptor_pool, &descriptor) == 0);
    memset(&rcs_queue_pool, 0, sizeof(rcs_queue_pool));
    assert(i915_tkernel_3d_init_rcs_context_id_pool(generation,
        &rcs_queue_pool) == 0);
    assert(i915_tkernel_3d_allocate_rcs_context_id(generation,
        &rcs_queue_pool, &allocated_id) == 0 && allocated_id == 1U);
    assert(i915_tkernel_3d_allocate_rcs_context_id(generation,
        &rcs_queue_pool, &allocated_id) == 0 && allocated_id == 2U);
    memset(&csb_batch, 0, sizeof(csb_batch));
    csb_batch.generation = generation;
    csb_batch.head = 0U;
    csb_batch.write_pointer = 1U;
    csb_batch.entries[1] = (1ULL << 15) | (0x7FFULL << 47) | 1ULL;
    memset(&csb_result, 0xA5, sizeof(csb_result));
    assert(i915_tkernel_3d_parse_rcs_csb_batch(generation, &csb_batch,
        &rcs_queue_pool, &csb_result) == 0);
    assert(csb_result.events_consumed == 1U);
    assert(csb_result.events[0].context_to == 1U &&
        csb_result.events[0].context_away == 0x7FFU);
    assert(csb_result.events[0].engine_class == 0U &&
        csb_result.events[0].engine_instance == 0U &&
        csb_result.events[0].queue_promotion == 1U);
    assert(csb_result.missing_dependencies == 15U &&
        !csb_result.execution_permitted);
    csb_result_saved = csb_result;
    csb_batch.entries[1] |= 3ULL << 3; /* BCS class is not RCS. */
    assert(i915_tkernel_3d_parse_rcs_csb_batch(generation, &csb_batch,
        &rcs_queue_pool, &csb_result) == -2);
    assert(!memcmp(&csb_result, &csb_result_saved, sizeof(csb_result)));
    csb_batch.entries[1] = (3ULL << 15) | (0x7FFULL << 47) | 1ULL;
    assert(i915_tkernel_3d_parse_rcs_csb_batch(generation, &csb_batch,
        &rcs_queue_pool, &csb_result) == -2);
    assert(!memcmp(&csb_result, &csb_result_saved, sizeof(csb_result)));
    csb_batch.entries[1] = (1ULL << 15) | (0x7FFULL << 47) |
        (1ULL << 6) | 1ULL; /* Nonzero engine instance. */
    assert(i915_tkernel_3d_parse_rcs_csb_batch(generation, &csb_batch,
        &rcs_queue_pool, &csb_result) == -2);
    assert(!memcmp(&csb_result, &csb_result_saved, sizeof(csb_result)));
    csb_batch.head = 1U;
    csb_batch.write_pointer = 2U;
    csb_batch.entries[2] = (0x7FFULL << 15) | (1ULL << 47);
    assert(i915_tkernel_3d_parse_rcs_csb_batch(generation, &csb_batch,
        &rcs_queue_pool, &csb_result) == 0);
    assert(csb_result.events_consumed == 1U &&
        csb_result.events[0].context_to == 0x7FFU &&
        csb_result.events[0].context_away == 1U &&
        csb_result.events[0].queue_promotion == 0U);
    csb_result = csb_result_saved;
    assert(i915_tkernel_3d_init_rcs_csb_ports(generation, &rcs_ports) == 0);
    rcs_ports.active_count = 1U;
    rcs_ports.active_context_ids[0] = 2U;
    rcs_ports.pending_count = 1U;
    rcs_ports.pending_context_ids[0] = 1U;
    assert(i915_tkernel_3d_verify_rcs_csb_ports(generation,
        &rcs_queue_pool, &rcs_ports) == 0);
    csb_batch.head = 0U;
    csb_batch.write_pointer = 1U;
    csb_batch.entries[1] = (1ULL << 15) | (0x7FFULL << 47) | 1ULL;
    assert(i915_tkernel_3d_process_rcs_csb_batch(generation, &csb_batch,
        &rcs_queue_pool, &rcs_ports, &csb_result) == 0);
    assert(rcs_ports.active_count == 1U && rcs_ports.pending_count == 0U);
    assert(rcs_ports.active_context_ids[0] == 1U);
    assert(rcs_ports.schedule_out_count == 1U);
    assert(rcs_ports.schedule_out_mask[0] == (1U << 1));
    assert(csb_result.execution_permitted == 0U);
    rcs_ports_saved = rcs_ports;
    csb_batch.entries[1] = (2ULL << 15) | (0x7FFULL << 47) | 1ULL;
    assert(i915_tkernel_3d_process_rcs_csb_batch(generation, &csb_batch,
        &rcs_queue_pool, &rcs_ports, &csb_result) == -2);
    assert(!memcmp(&rcs_ports, &rcs_ports_saved, sizeof(rcs_ports)));
    csb_batch.head = 1U;
    csb_batch.write_pointer = 2U;
    csb_batch.entries[2] = (0x7FFULL << 15) | (1ULL << 47);
    assert(i915_tkernel_3d_process_rcs_csb_batch(generation, &csb_batch,
        &rcs_queue_pool, &rcs_ports, &csb_result) == 0);
    assert(rcs_ports.active_count == 0U && rcs_ports.pending_count == 0U);
    assert(rcs_ports.active_context_ids[0] == 0U);
    assert(rcs_ports.schedule_out_count == 2U);
    assert(rcs_ports.schedule_out_mask[0] == ((1U << 0) | (1U << 1)));
    assert(i915_tkernel_3d_verify_rcs_csb_ports(generation,
        &rcs_queue_pool, &rcs_ports) == 0);
    check_completion_binding(&rcs_queue_pool);
    check_completion_matrix(&rcs_queue_pool, &rcs_ports);
    check_same_id_csb_freshness();
    check_unused_slot_csb_freshness();
    check_first_reused_slot_csb_freshness();
    memset(&completion, 0xA5, sizeof(completion));
    assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
        1U, 0x1234ULL, 0xFFFFFFF0U, 5U,
        I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 1U, 1U, 0U, 1U, 1U, 0,
        &rcs_queue_pool, &rcs_ports,
        &completion) == 0);
    assert(completion.seqno_comparison_passed == 1U);
    assert(completion.fence_seqno_reached == 1U);
    assert(completion.csb_schedule_out_seen == 1U);
    assert(completion.submit_fence_signaled == 1U);
    assert(completion.request_fence_signaled == 1U);
    assert(completion.reset_or_error_observed == 0U);
    assert(completion.timeline_predecessors_retired == 1U);
    assert(completion.request_error_known == 1U);
    assert(completion.request_error == 0);
    assert(completion.observation_consistent == 1U);
    assert(completion.missing_dependencies == 63U);
    assert(completion.execution_permitted == 0U &&
        completion.reclaim_permitted == 0U);
    completion_saved = completion;
    assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
        1U, 0x1234ULL, 0xFFFFFFF0U, 5U,
        I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 1U, 0U, 0U, 1U, 1U, 0,
        &rcs_queue_pool, &rcs_ports, &completion) == 0);
    assert(completion.fence_seqno_reached == 1U);
    assert(completion.submit_fence_signaled == 1U);
    assert(completion.request_fence_signaled == 0U);
    assert(completion.observation_consistent == 0U);
    assert(completion.reclaim_permitted == 0U);
    completion = completion_saved;
    assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
        1U, 0x1234ULL, 0xFFFFFFF0U, 5U,
        I915_TKERNEL_3D_RCS_HWSP_SOURCE_SOFTWARE_MARKER,
        1U, 1U, 0U, 1U, 1U, 0,
        &rcs_queue_pool, &rcs_ports, &completion) == 0);
    assert(completion.seqno_comparison_passed == 1U);
    assert(completion.fence_seqno_reached == 0U);
    assert(completion.observation_consistent == 0U);
    assert(completion.reclaim_permitted == 0U);
    assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
        1U, 0x1234ULL, 0xFFFFFFF0U, 5U,
        I915_TKERNEL_3D_RCS_HWSP_SOURCE_UNKNOWN, 1U, 1U, 0U, 1U, 1U, 0,
        &rcs_queue_pool, &rcs_ports, &completion) == 0);
    assert(completion.seqno_comparison_passed == 1U);
    assert(completion.fence_seqno_reached == 0U);
    assert(completion.observation_consistent == 0U);
    assert(completion.reclaim_permitted == 0U);
    completion = completion_saved;
    assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
        1U, 0x1234ULL, 5U, 5U,
        I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 1U, 1U, 0U, 1U, 1U, 0,
        &rcs_queue_pool, &rcs_ports,
        &completion) == 0);
    assert(completion.fence_seqno_reached == 1U);
    assert(completion.observation_consistent == 1U);
    assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
        1U, 0x1234ULL, 0x80000000U, 0U,
        I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 1U, 1U, 0U, 1U, 1U, 0,
        &rcs_queue_pool, &rcs_ports, &completion) == 0);
    assert(completion.fence_seqno_reached == 0U);
    assert(completion.observation_consistent == 0U);
    assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
        1U, 0x1234ULL, 0U, 0xFFFFFFFFU,
        I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 1U, 1U, 0U, 1U, 1U, 0,
        &rcs_queue_pool, &rcs_ports, &completion) == 0);
    assert(completion.fence_seqno_reached == 0U);
    assert(completion.observation_consistent == 0U);
    completion = completion_saved;
    assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
        1U, 0x1234ULL, 5U, 4U,
        I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 1U, 1U, 0U, 1U, 1U, 0,
        &rcs_queue_pool, &rcs_ports,
        &completion) == 0);
    assert(completion.fence_seqno_reached == 0U);
    assert(completion.csb_schedule_out_seen == 1U);
    assert(completion.observation_consistent == 0U);
    assert(completion.execution_permitted == 0U &&
        completion.reclaim_permitted == 0U);
    completion = completion_saved;
    assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
        1U, 0x1234ULL, 0xFFFFFFF0U, 5U,
        I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 0U, 1U, 0U, 1U, 1U, 0,
        &rcs_queue_pool, &rcs_ports, &completion) == 0);
    assert(completion.fence_seqno_reached == 1U);
    assert(completion.csb_schedule_out_seen == 1U);
    assert(completion.submit_fence_signaled == 0U);
    assert(completion.request_fence_signaled == 1U);
    assert(completion.observation_consistent == 0U);
    assert(completion.reclaim_permitted == 0U);
    assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
        1U, 0x1234ULL, 0xFFFFFFF0U, 5U,
        I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 1U, 1U, 1U, 1U, 1U, 0,
        &rcs_queue_pool, &rcs_ports, &completion) == 0);
    assert(completion.fence_seqno_reached == 1U);
    assert(completion.csb_schedule_out_seen == 1U);
    assert(completion.reset_or_error_observed == 1U);
    assert(completion.observation_consistent == 0U);
    assert(completion.reclaim_permitted == 0U);
    assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
        1U, 0x1234ULL, 0xFFFFFFF0U, 5U,
        I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 1U, 1U, 0U, 1U, 0U, 0,
        &rcs_queue_pool, &rcs_ports, &completion) == 0);
    assert(completion.request_error_known == 0U);
    assert(completion.request_error == 0);
    assert(completion.fence_seqno_reached == 1U);
    assert(completion.observation_consistent == 0U);
    assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
        1U, 0x1234ULL, 0xFFFFFFF0U, 5U,
        I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 1U, 1U, 0U, 1U, 1U, -5,
        &rcs_queue_pool, &rcs_ports, &completion) == 0);
    assert(completion.request_error_known == 1U);
    assert(completion.request_error == -5);
    assert(completion.fence_seqno_reached == 1U);
    assert(completion.observation_consistent == 0U);
    assert(completion.reclaim_permitted == 0U);
    assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
        1U, 0x1234ULL, 0xFFFFFFF0U, 5U,
        I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 1U, 1U, 0U, 0U, 1U, 0,
        &rcs_queue_pool, &rcs_ports, &completion) == 0);
    assert(completion.timeline_predecessors_retired == 0U);
    assert(completion.fence_seqno_reached == 1U);
    assert(completion.observation_consistent == 0U);
    rcs_ports_saved = rcs_ports;
    rcs_ports.schedule_out_mask[0] = 1U << 0;
    rcs_ports.schedule_out_count = 1U;
    assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
        2U, 0x1234ULL, 10U, 10U,
        I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 1U, 1U, 0U, 1U, 1U, 0,
        &rcs_queue_pool, &rcs_ports,
        &completion) == 0);
    assert(completion.fence_seqno_reached == 1U);
    assert(completion.csb_schedule_out_seen == 0U);
    assert(completion.observation_consistent == 0U);
    assert(completion.execution_permitted == 0U &&
        completion.reclaim_permitted == 0U);
    rcs_ports = rcs_ports_saved;
    completion = completion_saved;
    assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
        3U, 0x1234ULL, 5U, 5U,
        I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 1U, 1U, 0U, 1U, 1U, 0,
        &rcs_queue_pool, &rcs_ports,
        &completion) == -2);
    assert(!memcmp(&completion, &completion_saved, sizeof(completion)));
    assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
        1U, 0x1234ULL, 5U, 5U,
        I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 2U, 1U, 0U, 1U, 1U, 0,
        &rcs_queue_pool, &rcs_ports, &completion) == -1);
    assert(!memcmp(&completion, &completion_saved, sizeof(completion)));
    assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
        1U, 0x1234ULL, 5U, 5U,
        I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 1U, 1U, 0U, 2U, 1U, 0,
        &rcs_queue_pool, &rcs_ports, &completion) == -1);
    assert(!memcmp(&completion, &completion_saved, sizeof(completion)));
    assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
        1U, 0x1234ULL, 5U, 5U,
        I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 1U, 1U, 0U, 1U, 1U, 1,
        &rcs_queue_pool, &rcs_ports, &completion) == -1);
    assert(!memcmp(&completion, &completion_saved, sizeof(completion)));
    assert(i915_tkernel_3d_evaluate_rcs_completion_observation(generation,
        1U, 0x1234ULL, 5U, 5U,
        I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU, 1U, 1U, 0U, 1U, 0U, -5,
        &rcs_queue_pool, &rcs_ports, &completion) == -1);
    assert(!memcmp(&completion, &completion_saved, sizeof(completion)));
    rcs_ports.pending_count = 1U;
    rcs_ports.pending_context_ids[0] = 2U;
    assert(i915_tkernel_3d_verify_rcs_csb_ports(generation,
        &rcs_queue_pool, &rcs_ports) == -2);
    rcs_ports = rcs_ports_saved;
    rcs_ports.schedule_out_count--;
    assert(i915_tkernel_3d_verify_rcs_csb_ports(generation,
        &rcs_queue_pool, &rcs_ports) == -2);
    rcs_ports = rcs_ports_saved;
    rcs_ports.schedule_out_mask[0] = (1U << 0) | (1U << 2);
    assert(i915_tkernel_3d_verify_rcs_csb_ports(generation,
        &rcs_queue_pool, &rcs_ports) == -2);
    rcs_ports = rcs_ports_saved;
    rcs_ports.active_count = 1U;
    rcs_ports.active_context_ids[0] = 2U;
    rcs_ports.active_context_ids[1] = 1U;
    assert(i915_tkernel_3d_verify_rcs_csb_ports(generation,
        &rcs_queue_pool, &rcs_ports) == -2);
    rcs_ports = rcs_ports_saved;
    csb_result = csb_result_saved;
    csb_batch.generation++;
    assert(i915_tkernel_3d_parse_rcs_csb_batch(generation, &csb_batch,
        &rcs_queue_pool, &csb_result) == -2);
    assert(!memcmp(&csb_result, &csb_result_saved, sizeof(csb_result)));
    assert(i915_tkernel_3d_build_rcs_descriptor(generation, 2U,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &descriptor) == 0);
    assert(i915_tkernel_3d_verify_allocated_rcs_descriptor(generation,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &allocated_descriptor_pool, &descriptor) == -2);
    memset(&descriptor, 0xA5, sizeof(descriptor));
    allocated_pool_saved = allocated_descriptor_pool;
    allocated_descriptor_saved = descriptor;
    smoke_saved = smoke_image;
    smoke_image.state[0] ^= 1U;
    memset(&descriptor, 0x5A, sizeof(descriptor));
    descriptor_saved = descriptor;
    assert(i915_tkernel_3d_allocate_rcs_descriptor(generation,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &allocated_descriptor_pool, &descriptor) == -2);
    assert(!memcmp(&allocated_descriptor_pool, &allocated_pool_saved,
        sizeof(allocated_descriptor_pool)));
    assert(!memcmp(&descriptor, &descriptor_saved, sizeof(descriptor)));
    smoke_image = smoke_saved;
    descriptor = allocated_descriptor_saved;
    assert(i915_tkernel_3d_allocate_rcs_descriptor(generation,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &allocated_descriptor_pool, &descriptor) == 0);
    assert(descriptor.software_context_id == 2U);
    assert(allocated_descriptor_pool.allocated_count == 2U);
    assert(i915_tkernel_3d_verify_rcs_descriptor(generation, 2U,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &descriptor) == 0);
    assert(i915_tkernel_3d_verify_allocated_rcs_descriptor(generation,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &allocated_descriptor_pool, &descriptor) == 0);
    assert(i915_tkernel_3d_init_rcs_context_id_pool(generation,
        &smoke_id_pool) == 0);
    assert(i915_tkernel_3d_verify_rcs_context_id_pool(generation,
        &smoke_id_pool) == 0);
    assert(i915_tkernel_3d_allocate_rcs_context_id(generation,
        &smoke_id_pool, &allocated_id) == 0 && allocated_id == 1U);
    assert(i915_tkernel_3d_build_rcs_descriptor(generation, allocated_id,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &descriptor) == 0);
    assert(i915_tkernel_3d_verify_rcs_descriptor(generation, allocated_id,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &descriptor) == 0);
    assert(i915_tkernel_3d_build_rcs_descriptor(generation, 17,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &descriptor) == 0);
    assert(descriptor.generation == generation);
    assert(descriptor.context_aperture == smoke_image.context_aperture);
    assert(descriptor.software_context_id == 17);
    assert(descriptor.engine_class == 0 && descriptor.engine_instance == 0);
    assert(descriptor.descriptor ==
        ((uint64_t)smoke_image.context_aperture | 0x119ULL | (17ULL << 37)));
    assert((descriptor.descriptor & 4ULL) == 0);
    assert(descriptor.missing_dependencies == 63 &&
        !descriptor.execution_permitted);
    assert(i915_tkernel_3d_verify_rcs_descriptor(generation, 17,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &descriptor) == 0);
    descriptor_saved = descriptor;
    descriptor.generation++;
    assert(i915_tkernel_3d_verify_rcs_descriptor(generation, 17,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &descriptor) == -2);
    descriptor = descriptor_saved;
    descriptor.context_aperture += 4096;
    assert(i915_tkernel_3d_verify_rcs_descriptor(generation, 17,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &descriptor) == -2);
    descriptor = descriptor_saved;
    descriptor.engine_instance = 1;
    assert(i915_tkernel_3d_verify_rcs_descriptor(generation, 17,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &descriptor) == -2);
    descriptor = descriptor_saved;
    assert(i915_tkernel_3d_build_rcs_descriptor(generation,
        I915_TKERNEL_3D_RCS_CONTEXT_ID_MAX,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &descriptor) == 0);
    assert(descriptor.descriptor ==
        ((uint64_t)smoke_image.context_aperture | 0x119ULL |
         ((uint64_t)I915_TKERNEL_3D_RCS_CONTEXT_ID_MAX << 37)));
    assert(i915_tkernel_3d_verify_rcs_descriptor(generation,
        I915_TKERNEL_3D_RCS_CONTEXT_ID_MAX,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &descriptor) == 0);
    descriptor = descriptor_saved;
    descriptor.descriptor ^= 1ULL;
    assert(i915_tkernel_3d_verify_rcs_descriptor(generation, 17,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &descriptor) == -2);
    descriptor = descriptor_saved;
    descriptor.software_context_id++;
    assert(i915_tkernel_3d_verify_rcs_descriptor(generation, 17,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &descriptor) == -2);
    descriptor = descriptor_saved;
    descriptor.engine_class = 3;
    assert(i915_tkernel_3d_verify_rcs_descriptor(generation, 17,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &descriptor) == -2);
    descriptor = descriptor_saved;
    descriptor.missing_dependencies = 0;
    assert(i915_tkernel_3d_verify_rcs_descriptor(generation, 17,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &descriptor) == -2);
    descriptor = descriptor_saved;
    descriptor.execution_permitted = 1;
    assert(i915_tkernel_3d_verify_rcs_descriptor(generation, 17,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &descriptor) == -2);
    descriptor = descriptor_saved;
    assert(i915_tkernel_3d_build_rcs_descriptor(generation, 0,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &descriptor) == -1);
    assert(!memcmp(&descriptor, &descriptor_saved, sizeof(descriptor)));
    assert(i915_tkernel_3d_build_rcs_descriptor(generation,
        I915_TKERNEL_3D_RCS_CONTEXT_ID_MAX + 1U,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &descriptor) == -1);
    assert(!memcmp(&descriptor, &descriptor_saved, sizeof(descriptor)));
    assert(i915_tkernel_3d_init_rcs_context_id_pool(generation,
        &smoke_id_pool) == -2);
    assert(i915_tkernel_3d_verify_rcs_context_id_pool(generation + 1U,
        &smoke_id_pool) == -2);
    assert(i915_tkernel_3d_allocate_rcs_context_id(generation + 1U,
        &smoke_id_pool, &allocated_id) == -2);
    id_pool_saved = smoke_id_pool;
    smoke_id_pool.allocated_count++;
    assert(i915_tkernel_3d_verify_rcs_context_id_pool(generation,
        &smoke_id_pool) == -2);
    smoke_id_pool = id_pool_saved;
    smoke_id_pool.allocated_mask[I915_TKERNEL_3D_RCS_CONTEXT_ID_WORDS - 1U] |=
        0x40000000U;
    assert(i915_tkernel_3d_verify_rcs_context_id_pool(generation,
        &smoke_id_pool) == -2);
    smoke_id_pool = id_pool_saved;
    for (uint32_t expected_id = 2U;
         expected_id <= I915_TKERNEL_3D_RCS_CONTEXT_ID_MAX; expected_id++) {
        assert(i915_tkernel_3d_allocate_rcs_context_id(generation,
            &smoke_id_pool, &allocated_id) == 0);
        assert(allocated_id == expected_id);
    }
    assert(i915_tkernel_3d_verify_rcs_context_id_pool(generation,
        &smoke_id_pool) == 0);
    allocated_id = 0xA5A5A5A5U;
    assert(i915_tkernel_3d_allocate_rcs_context_id(generation,
        &smoke_id_pool, &allocated_id) == I915_GPU_ENGINE_ERR_BUSY);
    assert(allocated_id == 0xA5A5A5A5U);
    assert(i915_tkernel_3d_verify_rcs_context_id_pool(generation,
        &smoke_id_pool) == 0);
    id_pool_saved = smoke_id_pool;
    descriptor_saved = descriptor;
    assert(i915_tkernel_3d_allocate_rcs_descriptor(generation,
        &smoke_memory, &smoke_request, &smoke_ppgtt, &smoke_image,
        &smoke_id_pool, &descriptor) == I915_GPU_ENGINE_ERR_BUSY);
    assert(!memcmp(&smoke_id_pool, &id_pool_saved, sizeof(smoke_id_pool)));
    assert(!memcmp(&descriptor, &descriptor_saved, sizeof(descriptor)));
    assert(reads == old_reads && writes == old_writes);
    const unsigned headers[] = {1,33,52,65,81};
    const uint32_t commands[] = {0x11081019,0x11081011,0x11081005,0x11080001,0x11081065};
    for (unsigned i = 0; i < 5; i++)
        assert(smoke_image.state[headers[i]] == commands[i]);
    /* RCS-only restore groups and tail: these are absent from the XCS builder. */
    assert(smoke_image.state[53] == 0x21B0 && smoke_image.state[55] == 0x25A8);
    assert(smoke_image.state[57] == 0x25AC && smoke_image.state[66] == 0x20C8);
    assert(smoke_image.state[96] == 0x209C && smoke_image.state[97] == 0x01000000);
    assert(smoke_image.state[112] == 0x2158 && smoke_image.state[113] == 0);
    assert(smoke_image.state[182] == 0x2084 && smoke_image.state[185] == 0x0A000001);
    assert(smoke_image.state[49] == 0 && smoke_image.state[51] == 0x407F9000);
    assert(smoke_image.state[7] == 32 && smoke_image.state[9] == 0x02014000);
    assert(smoke_image.state[11] == 0x3001);
    assert(!(smoke_image.known_values[19 / 32] & (1U << (19 % 32))));
    assert(!(smoke_image.known_values[67 / 32] & (1U << (67 % 32))));
    assert(!(smoke_image.known_values[183 / 32] & (1U << (183 % 32))));
    assert(smoke_image.known_values[97 / 32] & (1U << (97 % 32)));
    const uint32_t expected_batch[8] = {
        0x10000002,0x0231C000,0,0x33444352,0x0A000000,0,0,0
    };
    const uint32_t expected_ring[8] = {0x18800101,0x02019000,0,0,0,0,0,0};
    assert(memcmp(smoke_image.batch, expected_batch, sizeof(expected_batch)) == 0);
    assert(memcmp(smoke_image.ring, expected_ring, sizeof(expected_ring)) == 0);
    smoke_saved = smoke_image;
    const size_t metadata_offsets[] = {
        offsetof(struct i915_tkernel_3d_rcs_smoke, generation),
        offsetof(struct i915_tkernel_3d_rcs_smoke, context_aperture),
        offsetof(struct i915_tkernel_3d_rcs_smoke, context_bytes),
        offsetof(struct i915_tkernel_3d_rcs_smoke, workaround_aperture),
        offsetof(struct i915_tkernel_3d_rcs_smoke, ring_aperture),
        offsetof(struct i915_tkernel_3d_rcs_smoke, ring_tail),
        offsetof(struct i915_tkernel_3d_rcs_smoke, batch_address),
        offsetof(struct i915_tkernel_3d_rcs_smoke, completion_address),
        offsetof(struct i915_tkernel_3d_rcs_smoke, vertex_buffer_address),
        offsetof(struct i915_tkernel_3d_rcs_smoke, vertex_payload_bytes),
        offsetof(struct i915_tkernel_3d_rcs_smoke, vertex_payload_rendered),
        offsetof(struct i915_tkernel_3d_rcs_smoke, render_target_address),
        offsetof(struct i915_tkernel_3d_rcs_smoke, render_target_width),
        offsetof(struct i915_tkernel_3d_rcs_smoke, render_target_height),
        offsetof(struct i915_tkernel_3d_rcs_smoke, render_target_pitch),
        offsetof(struct i915_tkernel_3d_rcs_smoke, render_target_bytes),
        offsetof(struct i915_tkernel_3d_rcs_smoke, missing_dependencies),
        offsetof(struct i915_tkernel_3d_rcs_smoke, execution_permitted)
    };
    for (unsigned i = 0; i < sizeof(metadata_offsets) / sizeof(metadata_offsets[0]); i++) {
        ((unsigned char *)&smoke_image)[metadata_offsets[i]] ^= 1;
        assert(smoke_verify() == -2);
        smoke_image = smoke_saved;
    }
    const uint32_t dependency_bits[] = {
        I915_TKERNEL_3D_NEEDS_OWNERSHIP,
        I915_TKERNEL_3D_NEEDS_GT_INIT,
        I915_TKERNEL_3D_NEEDS_WORKAROUNDS,
        I915_TKERNEL_3D_NEEDS_UPLOAD_SYNC,
        I915_TKERNEL_3D_NEEDS_DESCRIPTOR_CSB,
        I915_TKERNEL_3D_NEEDS_RETIREMENT
    };
    for (unsigned i = 0; i < sizeof(dependency_bits) / sizeof(dependency_bits[0]); i++) {
        smoke_image.missing_dependencies &= ~dependency_bits[i];
        assert(smoke_verify() == -2);
        smoke_image = smoke_saved;
    }
    for (unsigned i = 0; i < 1024; i++) {
        smoke_image.state[i] ^= 1;
        assert(smoke_verify() == -2);
        smoke_image.state[i] ^= 1;
    }
    for (unsigned i = 0; i < 32; i++) {
        for (unsigned bit = 0; bit < 32; bit++) {
            smoke_image.known_values[i] ^= 1U << bit;
            assert(smoke_verify() == -2);
            smoke_image.known_values[i] ^= 1U << bit;
        }
    }
    for (unsigned i = 0; i < 8; i++) {
        smoke_image.ring[i] ^= 1;
        assert(smoke_verify() == -2);
        smoke_image.ring[i] ^= 1;
        smoke_image.batch[i] ^= 1;
        assert(smoke_verify() == -2);
        smoke_image.batch[i] ^= 1;
    }
    smoke_image.execution_permitted = 1;
    assert(smoke_verify() == -2);
    smoke_image = smoke_saved;
    smoke_image.missing_dependencies = 0;
    assert(smoke_verify() == -2);
    smoke_image = smoke_saved;
    assert(i915_tkernel_3d_build_rcs_smoke(0, &smoke_memory,
        &smoke_request, &smoke_ppgtt, &smoke_image) == -1);
    assert(i915_tkernel_3d_build_rcs_smoke(generation, NULL,
        &smoke_request, &smoke_ppgtt, &smoke_image) == -1);
    assert(i915_tkernel_3d_build_rcs_smoke(generation, &smoke_memory,
        &smoke_request, &smoke_ppgtt, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_smoke(generation, &smoke_memory,
        &smoke_request, &smoke_ppgtt, NULL) == -1);
    for (unsigned i = 0; i < 6; i++) {
        smoke_memory.blocks[i].bytes -= 4096;
        assert(smoke_build() == -1);
        smoke_memory.blocks[i].bytes += 4096;
        smoke_memory.blocks[i].offset += 4096;
        assert(smoke_build() == -1);
        smoke_memory.blocks[i].offset -= 4096;
    }
    smoke_memory.aperture_offset = 0xFF800000U;
    assert(smoke_build() == -1); /* Reject 32-bit aperture overflow. */
    smoke_inputs();
    smoke_request.generation++;
    assert(smoke_build() == -1);
    smoke_inputs();
    smoke_request.mapping_count = 6;
    assert(smoke_build() == -1);
    smoke_inputs();
    smoke_request.mappings[1].physical_address += 4096;
    assert(smoke_build() == -1);
    for (unsigned mapping = 3; mapping < smoke_request.mapping_count; mapping++) {
        smoke_inputs();
        smoke_request.mappings[mapping].virtual_address += 4096;
        assert(smoke_build() == -1);
    }
    smoke_inputs();
    smoke_request.table_physical[6] -= 4096;
    assert(smoke_build() == -1);
    smoke_inputs();
    smoke_ppgtt.tables[0][0] ^= 1;
    assert(smoke_build() == -2);
    assert(memcmp(&smoke_image, &smoke_saved, sizeof(smoke_image)) == 0);
    smoke_inputs();
    union {
        struct i915_gpu_engine_ppgtt_request request;
        struct i915_tkernel_3d_rcs_smoke image;
    } aliased;
    aliased.request = smoke_request;
    assert(i915_tkernel_3d_build_rcs_smoke(generation, &smoke_memory,
        &aliased.request, &smoke_ppgtt, &aliased.image) == -1);
    assert(reads == old_reads && writes == old_writes);
    assert(i915_tkernel_3d_diagnose_rcs_smoke() == 0);
    assert(rcs_dependency_logs == 6);
    assert(rcs_surface_logs == 1);
    lifecycle_error = -6;
    assert(i915_tkernel_3d_diagnose_rcs_smoke() == -6);
    assert(rcs_surface_logs == 1);
    lifecycle_error = 0;
    assert(reads == old_reads && writes == old_writes && !depth);
}
static void reset_rcs(void) {
    reset_wake();
    rcs_model = 1;
    memset(rcs_reg_values, 0, sizeof(rcs_reg_values));
    memset(rcs_reg_reads, 0, sizeof(rcs_reg_reads));
    rcs_reg_values[0] = 1; /* GuC in reset */
    rcs_reg_values[7] = 0x220; /* Idle plus unrelated MI_MODE bit */
    rcs_reg_values[9] = 1; /* Execlist empty status */
    rcs_reg_values[11] = 0x80; /* Unrelated MODE bit */
    rcs_writes = rcs_latch_failure = rcs_restore_failure = rcs_idle_stuck = 0;
    rcs_lost_ack = rcs_time_error = rcs_delay_error = 0;
    rcs_change_index = -1;
    reset_global = reset_domains = reset_requests = reset_cancels = 0;
    reset_ready_stuck = reset_domain_stuck = reset_cancel_stuck = 0;
    reset_fail_read = reset_post_error = reset_bad_time = reset_bad_delay = 0;
    reset_lose_ack = reset_settle_error = 0;
    tlb_value = 0x20; oa_value = 0x40;
    tlb_writes = oa_writes = tlb_polls = tlb_pass_logs = 0;
    tlb_stuck = tlb_fail_read = tlb_time_error = tlb_delay_error = tlb_lost_ack = 0;
    tlb_time_calls = tlb_time_fail_call = 0;
    tlb_clear_after = 3; tlb_preflight_time_error = 0;
}
static void check_rcs_stop(void) {
    reset_rcs();
    assert(i915_tkernel_3d_diagnose_rcs_stop() == 0);
    assert(writes == 8 && rcs_writes == 4);
    assert(write_offsets[2] == 0x209C && write_values[2] == 0x01000100);
    assert(write_offsets[3] == 0x229C && write_values[3] == 0x04000400);
    assert(write_offsets[4] == 0x229C && write_values[4] == 0x04000000);
    assert(write_offsets[5] == 0x209C && write_values[5] == 0x01000000);
    assert(write_offsets[6] == 0xA278 && write_offsets[7] == 0xA188);
    assert(rcs_reg_values[7] == 0x220 && rcs_reg_values[11] == 0x80);
    assert(!tk3d_stop_pending && !gpu_engine_3d_forcewake_pending && !depth);
    /* Each preflight failure must avoid ALL RCS writes; wake is released. */
    for (unsigned i = 0; i < 13; i++) {
        reset_rcs();
        if (i == 0) rcs_reg_values[i] = 0;
        else if (i == 7) rcs_reg_values[i] = 0x100; /* Stopped but not idle. */
        else if (i == 9) rcs_reg_values[i] = 0;
        else if (i == 11) rcs_reg_values[i] = 8;
        else rcs_reg_values[i] = 1;
        assert(i915_tkernel_3d_diagnose_rcs_stop() == -6);
        assert(!rcs_writes && writes == 4);
        assert(!gpu_engine_3d_forcewake_pending && !depth);
        reset_rcs();
        all_ones = rcs_reg_offsets[i];
        assert(i915_tkernel_3d_diagnose_rcs_stop() == -4);
        assert(!rcs_writes && writes == 4 && !gpu_engine_3d_forcewake_pending);
        all_ones = 0;
        reset_rcs();
        rcs_change_index = (int)i;
        assert(i915_tkernel_3d_diagnose_rcs_stop() == -6);
        assert(!rcs_writes && writes == 4 && !gpu_engine_3d_forcewake_pending);
    }
    reset_rcs(); rcs_reg_values[7] |= 0x100; /* Pre-existing STOP even if idle. */
    assert(i915_tkernel_3d_diagnose_rcs_stop() == -6 && !rcs_writes);
    reset_rcs(); rcs_reg_values[11] |= 0x400;
    assert(i915_tkernel_3d_diagnose_rcs_stop() == -6 && !rcs_writes);
    for (unsigned i = 0; i < 2; i++) {
        reset_rcs(); rcs_latch_failure = i ? 0x229C : 0x209C;
        assert(i915_tkernel_3d_diagnose_rcs_stop() == -4);
        assert(!tk3d_stop_pending && !gpu_engine_3d_forcewake_pending && !depth);
    }
    reset_rcs(); rcs_idle_stuck = 1;
    assert(i915_tkernel_3d_diagnose_rcs_stop() == -5);
    assert(!tk3d_stop_pending && !gpu_engine_3d_forcewake_pending);
    reset_rcs(); rcs_idle_stuck = frozen_clock = 1;
    assert(i915_tkernel_3d_diagnose_rcs_stop() == -5 && !depth);
    assert(!gpu_engine_3d_forcewake_pending);
    reset_rcs(); rcs_idle_stuck = rcs_time_error = 1;
    assert(i915_tkernel_3d_diagnose_rcs_stop() == -7);
    assert(!tk3d_stop_pending && gpu_engine_3d_forcewake_pending);
    rcs_time_error = 0;
    assert(i915_tkernel_3d_diagnose_rcs_stop() == -2);
    assert(!gpu_engine_3d_forcewake_pending);
    reset_rcs(); rcs_idle_stuck = rcs_delay_error = 1;
    assert(i915_tkernel_3d_diagnose_rcs_stop() == -7);
    assert(!tk3d_stop_pending && !gpu_engine_3d_forcewake_pending);
    for (unsigned i = 0; i < 2; i++) {
        reset_rcs(); rcs_restore_failure = i ? 0x209C : 0x229C;
        assert(i915_tkernel_3d_diagnose_rcs_stop() == -4);
        assert(tk3d_stop_pending && tk3d_gt_pending && tk3d_render_pending);
        assert(gpu_engine_3d_forcewake_pending && !depth);
        assert((ack[0] & 1) && (ack[1] & 1));
        assert(rcs_reg_values[7] & 0x100); /* Never release STOP if prefetch failed. */
        assert(writes == (i ? 6U : 5U));
        unsigned before = writes;
        generation++;
        assert(i915_tkernel_3d_diagnose_rcs_stop() == -2 && writes == before);
        generation--;
        rcs_restore_failure = 0;
        /* Wake-only API also repairs STOP before releasing domains. */
        assert(i915_tkernel_3d_diagnose_forcewake() == -2);
        assert(writes == before + 4);
        assert(!tk3d_stop_pending && !gpu_engine_3d_forcewake_pending && !depth);
        assert(rcs_reg_values[7] == 0x220 && rcs_reg_values[11] == 0x80);
        assert(write_values[before] == 0x04000000);
        assert(write_values[before + 1] == 0x01000000);
    }
    for (unsigned i = 0; i < 4; i++) {
        reset_rcs(); bad_post_write = 3 + (int)i;
        assert(i915_tkernel_3d_diagnose_rcs_stop() == -4);
        if (gpu_engine_3d_forcewake_pending) {
            unsigned before = writes;
            bad_post_write = 0;
            assert(i915_tkernel_3d_diagnose_rcs_stop() == -2);
            for (unsigned j = before; j < writes; j++)
                assert(write_values[j] == 0x04000000 ||
                       write_values[j] == 0x01000000 ||
                       write_values[j] == 0x10000);
        }
        assert(!tk3d_stop_pending && !gpu_engine_3d_forcewake_pending && !depth);
    }
    reset_rcs(); rcs_lost_ack = 1;
    assert(i915_tkernel_3d_diagnose_rcs_stop() == -4);
    assert(writes == 4 && tk3d_stop_pending && gpu_engine_3d_forcewake_pending);
    unsigned before = writes;
    assert(i915_tkernel_3d_diagnose_rcs_stop() == -4 && writes == before);
    ack[1] |= 1;
    assert(i915_tkernel_3d_diagnose_rcs_stop() == -2);
    assert(!tk3d_stop_pending && !gpu_engine_3d_forcewake_pending && !depth);
    reset_rcs();
    rcs_model = 0;
}
static void check_rcs_reset(void) {
    reset_rcs();
    gpu_display_started = 1;
    assert(i915_tkernel_3d_startup_reset_rcs() == -2 && writes == 0);
    gpu_display_started = 0;
    reset_global = 4;
    assert(i915_tkernel_3d_startup_reset_rcs() == -6 && writes == 4);
    assert(!gpu_engine_reset_recovery && !gpu_engine_3d_forcewake_pending);
    reset_rcs(); all_ones = 0x941C;
    assert(i915_tkernel_3d_startup_reset_rcs() == -4);
    assert(!reset_requests && !gpu_engine_reset_recovery);
    all_ones = 0;
    reset_rcs(); rcs_reg_values[0] = 0;
    assert(i915_tkernel_3d_startup_reset_rcs() == -6 && !reset_requests);
    reset_rcs();
    assert(i915_tkernel_3d_startup_reset_rcs() == 0);
    assert(reset_domains == 2 && reset_requests == 1 && reset_cancels == 1);
    assert(writes == 8 && rcs_writes == 0);
    assert(write_offsets[2] == 0x20D0 && write_values[2] == 0x10001);
    assert(write_offsets[3] == 0x941C && write_values[3] == 2);
    assert(write_offsets[4] == 0x941C && write_values[4] == 2);
    assert(write_offsets[5] == 0x20D0 && write_values[5] == 0x10000);
    assert(write_offsets[6] == 0xA278 && write_offsets[7] == 0xA188);
    assert(!gpu_engine_reset_recovery && !gpu_engine_3d_forcewake_pending && !depth);
    for (unsigned fault = 0; fault < 14; fault++) {
        const int expected[] = {
            -5, -5, -5, -5, -6, -7, -7, -5, -4, -4, -4, -7, -5, -5
        };
        reset_rcs();
        if (fault == 0) reset_ready_stuck = 1;
        if (fault == 1) reset_domain_stuck = 1;
        if (fault == 2) reset_domain_stuck = 2;
        if (fault == 3) reset_cancel_stuck = 1;
        if (fault == 4) reset_post_error = 1;
        if (fault == 5) reset_bad_time = 1;
        if (fault == 6) { reset_ready_stuck = 1; reset_bad_delay = 1; }
        if (fault == 7) { reset_ready_stuck = 1; frozen_clock = 1; }
        if (fault == 8) reset_fail_read = 0x20D0;
        if (fault == 9) reset_fail_read = 0x941C;
        if (fault == 10) reset_lose_ack = 1;
        if (fault == 11) reset_settle_error = 1;
        if (fault == 12) stuck_release = 1;
        if (fault == 13) stuck_release = 0;
        assert(i915_tkernel_3d_startup_reset_rcs() == expected[fault]);
        assert(gpu_engine_reset_recovery && gpu_engine_3d_forcewake_pending && !depth);
        assert(tk3d_gt_pending);
        assert(tk3d_render_pending == (fault == 13 ? 0 : 1));
        if (fault < 12)
            assert(write_offsets[writes - 1] != 0xA278 &&
                   write_offsets[writes - 1] != 0xA188);
        unsigned before = writes;
        assert(i915_tkernel_3d_startup_reset_rcs() == -2);
        assert(i915_tkernel_3d_diagnose_forcewake() == -2);
        assert(i915_tkernel_3d_diagnose_rcs_stop() == -2);
        assert(i915_tkernel_3d_diagnose_rcs_tlb() == -2);
        assert(writes == before && !depth); /* No guest retries or release. */
        /* Simulate a fresh program ONLY after external device recovery. */
        gpu_engine_reset_recovery = gpu_engine_3d_forcewake_pending = 0;
        tk3d_gt_pending = tk3d_render_pending = 0;
        tk3d_wake_generation = 0;
    }
    reset_rcs();
    rcs_model = 0;
}
static void check_rcs_tlb(void) {
    reset_rcs();
    assert(i915_tkernel_3d_diagnose_rcs_tlb() == 0);
    assert(tlb_writes == 1 && oa_writes == 1 && tlb_polls == 3);
    assert(writes == 6 && !rcs_writes && !reset_requests && !reset_domains);
    assert(write_offsets[2] == 0xCED8 && write_values[2] == 1U);
    assert(write_offsets[3] == 0xCEEC && write_values[3] == 1U);
    assert(write_offsets[4] == 0xA278 && write_offsets[5] == 0xA188);
    assert(tlb_pass_logs == 1 && !tk3d_tlb_pending && !depth);
    assert(!gpu_engine_3d_forcewake_pending && (oa_value & 1U));
    assert(rcs_reg_values[7] == 0x220 && rcs_reg_values[11] == 0x80);
    for (unsigned complete = 1; complete <= 5; complete++) {
        reset_rcs(); tlb_clear_after = complete; clock_ms = 0xFFFFFFFEU;
        assert(i915_tkernel_3d_diagnose_rcs_tlb() == 0);
        assert(tlb_polls == complete && tlb_pass_logs == 1);
        assert(!tk3d_tlb_pending && !gpu_engine_3d_forcewake_pending);
    }
    /* All eligibility failures must release wake without issuing invalidate. */
    for (unsigned i = 0; i < 13; i++) {
        reset_rcs();
        if (i == 0 || i == 9) rcs_reg_values[i] = 0;
        else if (i == 7) rcs_reg_values[i] = 0x100;
        else if (i == 11) rcs_reg_values[i] = 8;
        else rcs_reg_values[i] = 1;
        assert(i915_tkernel_3d_diagnose_rcs_tlb() == -6);
        assert(!tlb_writes && writes == 4 && !gpu_engine_3d_forcewake_pending);
        reset_rcs(); all_ones = rcs_reg_offsets[i];
        assert(i915_tkernel_3d_diagnose_rcs_tlb() == -4 && !tlb_writes);
        all_ones = 0;
        reset_rcs(); rcs_change_index = (int)i;
        assert(i915_tkernel_3d_diagnose_rcs_tlb() == -6 && !tlb_writes);
    }
    for (unsigned i = 0; i < 3; i++) {
        reset_rcs();
        if (i == 0) tlb_value |= 1U;
        if (i == 1) oa_value |= 1U;
        if (i == 2) reset_global = 2U;
        assert(i915_tkernel_3d_diagnose_rcs_tlb() == -6);
        assert(!tlb_writes && writes == 4 && !gpu_engine_3d_forcewake_pending);
        reset_rcs(); all_ones = i == 0 ? 0xCED8 : (i == 1 ? 0xCEEC : 0x941C);
        assert(i915_tkernel_3d_diagnose_rcs_tlb() == -4 && !tlb_writes);
        all_ones = 0;
    }
    reset_rcs(); time_error = 1;
    assert(i915_tkernel_3d_diagnose_rcs_tlb() == -7 && !tlb_writes);
    time_error = 0;
    assert(i915_tkernel_3d_diagnose_rcs_tlb() == -2);
    reset_rcs(); tlb_preflight_time_error = 1;
    assert(i915_tkernel_3d_diagnose_rcs_tlb() == -7 && !tlb_writes);
    tlb_preflight_time_error = 0;
    assert(i915_tkernel_3d_diagnose_rcs_tlb() == -2);
    reset_rcs(); lifecycle_error = -6;
    assert(i915_tkernel_3d_diagnose_rcs_tlb() == -6 && writes == 0);
    reset_rcs(); gpu_engine_reset_recovery = 1;
    assert(i915_tkernel_3d_diagnose_rcs_tlb() == -2 && writes == 0);
    gpu_engine_reset_recovery = 0;
    for (unsigned fault = 0; fault < 9; fault++) {
        const int expected[] = {-5, -5, -4, -4, -7, -7, -7, -4, -5};
        reset_rcs();
        if (fault == 0) tlb_stuck = 1;
        if (fault == 1) { tlb_stuck = 1; frozen_clock = 1; }
        if (fault == 2) tlb_fail_read = 0xCED8;
        if (fault == 3) tlb_fail_read = 0xCEEC;
        if (fault == 4) tlb_time_error = 1;
        if (fault == 5) tlb_time_fail_call = 2;
        if (fault == 6) tlb_delay_error = 1;
        if (fault == 7) tlb_lost_ack = 1;
        if (fault == 8) { tlb_stuck = 1; clock_ms = 0xFFFFFFFEU; }
        assert(i915_tkernel_3d_diagnose_rcs_tlb() == expected[fault]);
        assert(writes == 4 && tlb_writes == 1 && oa_writes == 1);
        assert(tk3d_tlb_pending && gpu_engine_3d_forcewake_pending);
        assert(tk3d_gt_pending && tk3d_render_pending && !depth);
        assert(!gpu_engine_reset_recovery && !tlb_pass_logs);
        if (fault == 0 || fault == 1 || fault == 8) assert(tlb_polls == 5);
        unsigned before = writes;
        unsigned reads_before = reads;
        generation++;
        assert(i915_tkernel_3d_diagnose_rcs_tlb() == -2 && writes == before);
        assert(reads == reads_before);
        generation--;
        if (fault == 0) {
            assert(i915_tkernel_3d_diagnose_rcs_tlb() == -5 && writes == before);
            assert(i915_tkernel_3d_diagnose_rcs_stop() == -5 && writes == before);
            assert(i915_tkernel_3d_startup_reset_rcs() == -5 && writes == before);
        }
        tlb_stuck = tlb_fail_read = tlb_time_error = tlb_delay_error = tlb_lost_ack = 0;
        tlb_time_fail_call = frozen_clock = 0;
        ack[1] |= 1U;
        tlb_value &= ~1U;
        assert(i915_tkernel_3d_diagnose_forcewake() == -2);
        assert(writes == before + 2 && !tk3d_tlb_pending && !tlb_pass_logs);
        assert(!gpu_engine_3d_forcewake_pending && !depth && !reset_requests);
        assert(tlb_writes == 1 && oa_writes == 1);
    }
    for (unsigned api = 0; api < 4; api++) {
        int (*recover[])(void) = {
            i915_tkernel_3d_diagnose_forcewake,
            i915_tkernel_3d_diagnose_rcs_stop,
            i915_tkernel_3d_startup_reset_rcs,
            i915_tkernel_3d_diagnose_rcs_tlb
        };
        reset_rcs(); tlb_stuck = 1;
        assert(i915_tkernel_3d_diagnose_rcs_tlb() == -5);
        tlb_value &= ~1U;
        assert(recover[api]() == -2);
        assert(writes == 6 && !tlb_pass_logs && !tk3d_tlb_pending);
        assert(!gpu_engine_3d_forcewake_pending && !rcs_writes && !reset_requests);
    }
    /* Confirmed invalidation does not erase a subsequent wake-release error. */
    for (int domain = 0; domain < 2; domain++) {
        reset_rcs(); stuck_release = domain;
        assert(i915_tkernel_3d_diagnose_rcs_tlb() == -5);
        assert(!tk3d_tlb_pending && gpu_engine_3d_forcewake_pending && !tlb_pass_logs);
        unsigned before = writes;
        stuck_release = -1;
        assert(i915_tkernel_3d_diagnose_rcs_tlb() == -2);
        assert(writes == before + (domain == 0 ? 1U : 2U));
        assert(tlb_writes == 1 && oa_writes == 1 && !tlb_pass_logs);
    }
    reset_rcs();
    rcs_model = 0;
}
static void reset_memory(void) {
    assert(!gpu_engine_ggtt_saved_valid && !gpu_engine_staged_valid && !depth);
    memory_model = 1;
    memory_scan_started = memory_scan_done = 0;
    memory_yield_error = memory_change = memory_generation_change = 0;
    memory_cleanup_error = 0;
    memory_yields = memory_reads = memory_observed_logs = 0;
    memory_bad_scan_offset = 0;
    memory_ggc = memory_ggc_after = 0xC0;
    memory_target = 0; memory_aliases = 0;
    memset(memory_profile_ptes, 0, sizeof(memory_profile_ptes));
    memory_use_profile = memory_transient_change = 0;
    memory_run_logs = memory_omitted_runs = 0;
    memory_dsm_base = 0x6C800000ULL; memory_reserved = 0x6FF00000U;
    memory_dsm_after = memory_dsm_before = 0;
    writes = 0;
}
static void check_rcs_memory(void) {
    struct i915_tkernel_3d_memory_observation out, before;
    memset(&before, 0xA5, sizeof(before));
    reset_memory(); out = before;
    assert(i915_tkernel_3d_observe_rcs_memory(NULL) == -1 && !memory_reads);
    lock_error = -100;
    assert(i915_tkernel_3d_observe_rcs_memory(&out) == -100 && !memory_reads);
    lock_error = 0;
    gpu_display_started = 1;
    assert(i915_tkernel_3d_observe_rcs_memory(&out) == -2 && !memory_reads);
    gpu_display_started = 0;
    gpu_device_ready = 0;
    assert(i915_tkernel_3d_observe_rcs_memory(&out) == -2 && !memory_reads);
    gpu_device_ready = 1;
    generation = 0;
    assert(i915_tkernel_3d_observe_rcs_memory(&out) == -2 && !memory_reads);
    generation = 3;
    registration_error = -101;
    assert(i915_tkernel_3d_observe_rcs_memory(&out) == -101 && !memory_reads);
    registration_error = 0;
    lifecycle_error = -6;
    assert(i915_tkernel_3d_observe_rcs_memory(&out) == -6 && !memory_reads);
    lifecycle_error = 0;
    gpu_engine_reset_recovery = 1;
    assert(i915_tkernel_3d_observe_rcs_memory(&out) == -2 && !memory_reads);
    gpu_engine_reset_recovery = 0;
    gpu_engine_3d_forcewake_pending = 1;
    assert(i915_tkernel_3d_observe_rcs_memory(&out) == -2 && !memory_reads);
    gpu_engine_3d_forcewake_pending = 0;
    assert(memcmp(&out, &before, sizeof(out)) == 0 && !depth);
    for (unsigned scenario = 0; scenario < 5; scenario++) {
        reset_memory();
        if (scenario == 1) memory_target = 0x40001001ULL; /* Target reference. */
        if (scenario == 2) memory_aliases = 2; /* Includes last page of 4 GiB. */
        if (scenario == 3) memory_target = 0x1000; /* Invalid but NONZERO PTE. */
        if (scenario == 4) gpu_surface_phys[1] = 0x40001000ULL;
        assert(i915_tkernel_3d_observe_rcs_memory(&out) == 0);
        assert(out.generation == generation && !out.execution_permitted);
        assert(out.external_references == (scenario == 2 ? 2U : 0U));
        assert(out.target_zero_pages == (scenario == 1 || scenario == 3 ? 2047U : 2048U));
        unsigned expected = 7U;
        if (scenario == 1 || scenario == 3) expected |= 64U;
        if (scenario == 2) expected |= 32U;
        if (scenario == 4) expected |= 16U;
        assert(out.blockers == expected && memory_observed_logs == 1);
        assert(memory_reads == 2U * (1048576U + 3U * 2048U));
        assert(memory_yields == 255 && !writes && !depth);
        assert(!gpu_engine_ggtt_saved_valid && !gpu_engine_staged_valid);
        gpu_surface_phys[1] = 0x80300000ULL;
    }
    /* Capture must never take over or discard somebody else's journal. */
    reset_memory(); gpu_engine_ggtt_saved_valid = 1; out = before;
    assert(i915_tkernel_3d_observe_rcs_memory(&out) == -6);
    assert(gpu_engine_ggtt_saved_valid && !memory_reads);
    gpu_engine_ggtt_saved_valid = 0;
    gpu_engine_staged_valid = 1;
    assert(i915_tkernel_3d_observe_rcs_memory(&out) == -6 && !memory_reads);
    gpu_engine_staged_valid = 0;
    gpu_engine_forcewake_owned = 1;
    assert(i915_tkernel_3d_observe_rcs_memory(&out) == -2 && !memory_reads);
    gpu_engine_forcewake_owned = 0;
    gpu_engine_stop_owned = 1;
    assert(i915_tkernel_3d_observe_rcs_memory(&out) == -2 && !memory_reads);
    gpu_engine_stop_owned = 0;
    gpu_engine_tlb_pending = 1;
    assert(i915_tkernel_3d_observe_rcs_memory(&out) == -2 && !memory_reads);
    gpu_engine_tlb_pending = 0;
    reset_memory(); gpu_surface_offsets[1] = 0x02000000;
    assert(i915_tkernel_3d_observe_rcs_memory(&out) == -1 && !memory_reads);
    gpu_surface_offsets[1] = 0x300000;
    for (unsigned fault = 0; fault < 12; fault++) {
        const int expected[] = {-4, -2, -4, -7, -4, -6, -2, -2, -4, -7, -4, -6};
        reset_memory(); out = before;
        uint64_t original_generation = generation;
        if (fault == 0) memory_ggc = UINT32_MAX;
        if (fault == 1) memory_ggc = 0;
        if (fault == 2) memory_bad_scan_offset = 0xC00000;
        if (fault == 3) memory_yield_error = 1;
        if (fault == 4) all_ones = 0x800000 + 8193 * 8;
        if (fault == 5) memory_change = 1;
        if (fault == 6) memory_generation_change = 1;
        if (fault == 7) memory_ggc_after = 0;
        if (fault == 8) memory_cleanup_error = 1;
        if (fault == 9) { memory_yield_error = 1; memory_change = 1; }
        if (fault == 10) memory_ggc_after = UINT32_MAX;
        if (fault == 11) memory_transient_change = 1;
        assert(i915_tkernel_3d_observe_rcs_memory(&out) == expected[fault]);
        assert(memcmp(&out, &before, sizeof(out)) == 0);
        assert(!writes && !depth && !memory_observed_logs);
        assert(gpu_engine_ggtt_saved_valid ==
               (fault == 5 || fault == 6 || fault == 8 || fault == 9));
        if (gpu_engine_ggtt_saved_valid) {
            unsigned reads_before = memory_reads;
            assert(i915_tkernel_3d_observe_rcs_memory(&out) == -6);
            assert(memory_reads == reads_before);
            /* Fresh-program state only after external recovery. */
            gpu_engine_ggtt_saved_valid = 0;
        }
        generation = original_generation;
        all_ones = 0;
    }
    reset_memory();
    assert(i915_tkernel_3d_diagnose_rcs_memory() == 0);
    assert(memory_observed_logs == 1 && !writes && !gpu_engine_ggtt_saved_valid);
    memory_model = 0;
}
static void check_rcs_pte_profile(void) {
    struct i915_tkernel_3d_memory_observation out;
    for (unsigned scenario = 0; scenario < 10; scenario++) {
        reset_memory(); memory_use_profile = 1;
        for (unsigned page = 0; page < 2048; page++) {
            uint64_t pte = 0;
            if (scenario == 1) pte = 0x0000012345600011ULL; /* Repeated system PTE. */
            if (scenario == 2) pte = 0x12345010ULL; /* Repeated invalid PTE. */
            if (scenario == 3) pte = 0x12345013ULL; /* Repeated local PTE. */
            if (scenario == 4) pte = 0x500000001ULL + (uint64_t)page * 4096U;
            if (scenario == 5) pte = page & 1U ? 0x12345013ULL : 0x12345010ULL;
            if (scenario == 6) pte = 0x600000001ULL + (page < 15 ? page : 15) * 4096ULL;
            if (scenario == 7) pte = 0x600000001ULL + (page < 16 ? page : 16) * 4096ULL;
            if (scenario == 8) pte = page == 2047 ? 1ULL : 0ULL;
            if (scenario == 9) {
                if (page % 4 == 1) pte = 0x12345010ULL;
                if (page % 4 == 2) pte = 0x700000001ULL + (2047ULL - page) * 4096U;
                if (page % 4 == 3) pte = 0x12345013ULL;
            }
            memory_profile_ptes[page] = pte;
        }
        assert(i915_tkernel_3d_observe_rcs_memory(&out) == 0);
        unsigned runs = scenario == 4 || scenario == 5 || scenario == 9 ? 2048U :
            (scenario == 6 ? 16U : (scenario == 7 ? 17U : (scenario == 8 ? 2U : 1U)));
        unsigned first_pages = scenario == 4 || scenario == 6 || scenario == 7 ? 1U :
            (scenario == 5 ? 1024U : (scenario == 8 ? 2047U :
                                    (scenario == 9 ? 512U : 2048U)));
        unsigned longest = runs == 2048 ? 1U :
            (scenario == 6 ? 2033U : (scenario == 7 ? 2032U : (scenario == 8 ? 2047U : 2048U)));
        assert(out.target_raw_runs == runs && out.target_longest_raw_run == longest);
        assert(out.target_first_raw_pages == first_pages);
        assert(out.target_first_raw_pte == memory_profile_ptes[0]);
        assert(out.target_zero_pages == (scenario == 0 ? 2048U :
                                         (scenario == 8 ? 2047U :
                                          (scenario == 9 ? 512U : 0U))));
        assert(out.target_invalid_nonzero_pages == (scenario == 2 ? 2048U :
                                                   (scenario == 5 ? 1024U :
                                                    (scenario == 9 ? 512U : 0U))));
        assert(out.target_local_pages == (scenario == 3 ? 2048U :
                                          (scenario == 5 ? 1024U :
                                           (scenario == 9 ? 512U : 0U))));
        assert(out.target_system_pages == (scenario == 1 || scenario == 4 ||
                                          scenario == 6 || scenario == 7 ? 2048U :
                                          (scenario == 8 ? 1U :
                                           (scenario == 9 ? 512U : 0U))));
        uint64_t min = scenario == 1 ? 0x12345600000ULL :
            (scenario == 4 ? 0x500000000ULL :
             (scenario == 6 || scenario == 7 ? 0x600000000ULL :
              (scenario == 9 ? 0x700001000ULL : 0ULL)));
        uint64_t max = min + (scenario == 4 ? 2047ULL * 4096U :
                             (scenario == 6 ? 15ULL * 4096U :
                              (scenario == 7 ? 16ULL * 4096U : 0ULL)));
        if (scenario == 9) max = 0x700000000ULL + 2045ULL * 4096U;
        assert(out.target_system_physical_min == min && out.target_system_physical_max == max);
        assert(out.zero_spans_at_least_8m == 3U);
        assert(out.blockers == (scenario == 0 ? 7U : 0x47U) && !out.execution_permitted);
        assert(memory_run_logs == (runs < 16U ? runs : 16U));
        assert(memory_omitted_runs == (runs > 16U ? runs - 16U : 0U));
        unsigned page = 0;
        for (unsigned run = 0; run < memory_run_logs; run++) {
            uint64_t pte = memory_profile_ptes[page];
            unsigned end = page + 1;
            while (end < 2048 && memory_profile_ptes[end] == pte) end++;
            assert(memory_run_apertures[run] == 0x02000000U + page * 4096U);
            assert(memory_run_pages[run] == end - page);
            assert(memory_run_high[run] == (uint32_t)(pte >> 32));
            assert(memory_run_low[run] == (uint32_t)pte);
            page = end;
        }
        assert(memory_observed_logs == 1 && !writes && !depth);
        assert(memory_reads == 2U * (1048576U + 3U * 2048U));
        assert(!gpu_engine_ggtt_saved_valid);
    }
    memory_model = 0;
}
static void check_rcs_ggtt(void) {
    static struct i915_gpu_engine_ggtt_image ggtt, saved;
    static union {
        struct i915_gpu_engine_ggtt_image ggtt;
        struct i915_gpu_engine_memory_plan memory;
        struct i915_gpu_engine_ppgtt_request request;
        struct i915_gpu_engine_ppgtt_image ppgtt;
        struct i915_tkernel_3d_rcs_smoke smoke;
    } alias;
    unsigned before_reads = reads, before_writes = writes;
    smoke_inputs();
    assert(smoke_build() == 0);
    assert(i915_tkernel_3d_build_rcs_ggtt(generation, &smoke_memory,
        &smoke_request, &smoke_ppgtt, &smoke_image, &ggtt) == 0);
    assert(ggtt.aperture_offset == 0x02000000U && ggtt.page_count == 2048);
    unsigned valid = 0;
    for (unsigned page = 0; page < 2048; page++) {
        /* Independent canonical page ranges: status, 14-page context + WA,
         * and 16 KiB ring. Context spare page 18 must remain invalid. */
        int mapped = page == 1 || (page >= 3 && page <= 17) ||
                     (page >= 20 && page <= 23);
        assert(ggtt.ptes[page] == (mapped ? (0x40000000ULL + page * 4096ULL) | 1ULL : 0ULL));
        valid += mapped;
    }
    assert(valid == 20);
    saved = ggtt;
    assert(i915_tkernel_3d_verify_rcs_ggtt(generation, &smoke_memory,
        &smoke_request, &smoke_ppgtt, &smoke_image, &ggtt) == 0);
    for (unsigned page = 0; page < 2048; page++) {
        ggtt.ptes[page] ^= 1ULL;
        assert(i915_tkernel_3d_verify_rcs_ggtt(generation, &smoke_memory,
            &smoke_request, &smoke_ppgtt, &smoke_image, &ggtt) == -1);
        ggtt.ptes[page] ^= 1ULL;
        ggtt.ptes[page] ^= 0x100000000ULL;
        assert(i915_tkernel_3d_verify_rcs_ggtt(generation, &smoke_memory,
            &smoke_request, &smoke_ppgtt, &smoke_image, &ggtt) == -1);
        ggtt.ptes[page] ^= 0x100000000ULL;
    }
    ggtt.page_count--;
    assert(i915_tkernel_3d_verify_rcs_ggtt(generation, &smoke_memory,
        &smoke_request, &smoke_ppgtt, &smoke_image, &ggtt) == -1);
    ggtt = saved; ggtt.aperture_offset += 4096;
    assert(i915_tkernel_3d_verify_rcs_ggtt(generation, &smoke_memory,
        &smoke_request, &smoke_ppgtt, &smoke_image, &ggtt) == -1);
    ggtt = saved;
    smoke_image.execution_permitted = 1;
    assert(i915_tkernel_3d_build_rcs_ggtt(generation, &smoke_memory,
        &smoke_request, &smoke_ppgtt, &smoke_image, &ggtt) == -2);
    assert(!memcmp(&ggtt, &saved, sizeof(ggtt)));
    smoke_image.execution_permitted = 0;
    assert(i915_tkernel_3d_build_rcs_ggtt(generation + 1, &smoke_memory,
        &smoke_request, &smoke_ppgtt, &smoke_image, &ggtt) == -1);
    assert(!memcmp(&ggtt, &saved, sizeof(ggtt)));
    assert(i915_tkernel_3d_build_rcs_ggtt(generation, NULL,
        &smoke_request, &smoke_ppgtt, &smoke_image, &ggtt) == -1);
    assert(i915_tkernel_3d_build_rcs_ggtt(generation, &smoke_memory,
        &smoke_request, &smoke_ppgtt, &smoke_image, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_ggtt(generation, &smoke_memory,
        &smoke_request, &smoke_ppgtt, &smoke_image, NULL) == -1);
    alias.memory = smoke_memory;
    assert(i915_tkernel_3d_build_rcs_ggtt(generation, &alias.memory,
        &smoke_request, &smoke_ppgtt, &smoke_image, &alias.ggtt) == -1);
    assert(!memcmp(&alias.memory, &smoke_memory, sizeof(smoke_memory)));
    alias.request = smoke_request;
    assert(i915_tkernel_3d_build_rcs_ggtt(generation, &smoke_memory,
        &alias.request, &smoke_ppgtt, &smoke_image, &alias.ggtt) == -1);
    assert(!memcmp(&alias.request, &smoke_request, sizeof(smoke_request)));
    alias.ppgtt = smoke_ppgtt;
    assert(i915_tkernel_3d_build_rcs_ggtt(generation, &smoke_memory,
        &smoke_request, &alias.ppgtt, &smoke_image, &alias.ggtt) == -1);
    assert(!memcmp(&alias.ppgtt, &smoke_ppgtt, sizeof(smoke_ppgtt)));
    alias.smoke = smoke_image;
    assert(i915_tkernel_3d_build_rcs_ggtt(generation, &smoke_memory,
        &smoke_request, &smoke_ppgtt, &alias.smoke, &alias.ggtt) == -1);
    assert(!memcmp(&alias.smoke, &smoke_image, sizeof(smoke_image)));
    assert(!memcmp(&ggtt, &saved, sizeof(ggtt)));
    assert(reads == before_reads && writes == before_writes);
}
static void check_rcs_staging(void) {
    static struct i915_tkernel_3d_rcs_staging image, saved;
    static union {
        struct i915_tkernel_3d_rcs_staging image;
        struct i915_gpu_engine_memory_plan memory;
        struct i915_gpu_engine_ppgtt_request request;
        struct i915_gpu_engine_ppgtt_image ppgtt;
        struct i915_tkernel_3d_rcs_smoke smoke;
    } alias;
    const uint32_t offsets[] = {
        0x1000,0x3000,0x4000,0x5000,0x6000,0x7000,0x8000,0x9000,
        0xA000,0xB000,0xC000,0xD000,0xE000,0xF000,0x10000,0x11000,
        0x14000,0x15000,0x16000,0x17000,0x19000,0x31C000,
        0x31D000,0x31E000,0x31F000,0x320000,0x1B000,
        0x7F9000,0x7FA000,0x7FB000,0x7FC000,0x7FD000,0x7FE000,0x7FF000
    };
    unsigned before_reads = reads, before_writes = writes;
    smoke_inputs(); assert(smoke_build() == 0);
    memset(&image, 0xA5, sizeof(image));
    assert(i915_tkernel_3d_build_rcs_staging(generation, &smoke_memory,
        &smoke_request, &smoke_ppgtt, &smoke_image, &image) == 0);
    saved = image;
    assert(image.generation == generation && image.page_count == 34);
    assert(image.missing_dependencies == 0x3F && !image.execution_permitted);
    for (unsigned page = 0; page < 34; page++) {
        assert(image.offsets[page] == offsets[page]);
        assert(image.offsets[page] <= 0x800000U - 4096);
        for (unsigned other = 0; other < page; other++)
            assert(image.offsets[other] != image.offsets[page]);
        for (unsigned word = 0; word < 1024; word++) {
            uint32_t expected = 0;
            if (page == 2) expected = smoke_image.state[word];
            if (page == 16 && word < 8) expected = smoke_image.ring[word];
            if (page == 20 && word < 8) expected = smoke_image.batch[word];
            if (page >= 22 && page <= 25) expected = 0xFF101010U;
            if (page == 26 && word < 12) {
                static const uint32_t vertices[12] = {
                    0x41000000U, 0x41000000U, 0x00000000U, 0x3F800000U,
                    0x42600000U, 0x41000000U, 0x00000000U, 0x3F800000U,
                    0x41000000U, 0x42600000U, 0x00000000U, 0x3F800000U
                };
                expected = vertices[word];
            }
            if (page >= 27) {
                uint64_t pte = smoke_ppgtt.tables[page - 27][word / 2];
                expected = word % 2 ? (uint32_t)(pte >> 32) : (uint32_t)pte;
            }
            assert(image.words[page][word] == expected);
        }
    }
    assert(i915_tkernel_3d_verify_rcs_staging(generation, &smoke_memory,
        &smoke_request, &smoke_ppgtt, &smoke_image, &image) == 0);
    for (unsigned page = 0; page < 34; page++) {
        image.offsets[page] ^= 4096U;
        assert(i915_tkernel_3d_verify_rcs_staging(generation, &smoke_memory,
            &smoke_request, &smoke_ppgtt, &smoke_image, &image) == -1);
        image.offsets[page] ^= 4096U;
        const unsigned probes[] = {0, 1, 7, 8, 511, 512, 1023};
        for (unsigned i = 0; i < sizeof(probes) / sizeof(probes[0]); i++) {
            unsigned word = probes[i];
            image.words[page][word] ^= 0x80000000U;
            assert(i915_tkernel_3d_verify_rcs_staging(generation, &smoke_memory,
                &smoke_request, &smoke_ppgtt, &smoke_image, &image) == -1);
            image.words[page][word] ^= 0x80000000U;
        }
    }
    for (unsigned field = 0; field < 4; field++) {
        if (field == 0) image.generation++;
        if (field == 1) image.page_count--;
        if (field == 2) image.missing_dependencies = 0;
        if (field == 3) image.execution_permitted = 1;
        assert(i915_tkernel_3d_verify_rcs_staging(generation, &smoke_memory,
            &smoke_request, &smoke_ppgtt, &smoke_image, &image) == -1);
        image = saved;
    }
    const uint32_t dependency_bits[] = {
        I915_TKERNEL_3D_NEEDS_OWNERSHIP,
        I915_TKERNEL_3D_NEEDS_GT_INIT,
        I915_TKERNEL_3D_NEEDS_WORKAROUNDS,
        I915_TKERNEL_3D_NEEDS_UPLOAD_SYNC,
        I915_TKERNEL_3D_NEEDS_DESCRIPTOR_CSB,
        I915_TKERNEL_3D_NEEDS_RETIREMENT
    };
    for (unsigned i = 0; i < sizeof(dependency_bits) / sizeof(dependency_bits[0]); i++) {
        image.missing_dependencies &= ~dependency_bits[i];
        assert(i915_tkernel_3d_verify_rcs_staging(generation, &smoke_memory,
            &smoke_request, &smoke_ppgtt, &smoke_image, &image) == -1);
        image = saved;
    }
    smoke_image.state[0] ^= 1;
    assert(i915_tkernel_3d_build_rcs_staging(generation, &smoke_memory,
        &smoke_request, &smoke_ppgtt, &smoke_image, &image) == -2);
    assert(!memcmp(&image, &saved, sizeof(image)));
    smoke_image.state[0] ^= 1;
    assert(i915_tkernel_3d_build_rcs_staging(generation + 1, &smoke_memory,
        &smoke_request, &smoke_ppgtt, &smoke_image, &image) == -1);
    assert(!memcmp(&image, &saved, sizeof(image)));
    assert(i915_tkernel_3d_build_rcs_staging(generation, NULL,
        &smoke_request, &smoke_ppgtt, &smoke_image, &image) == -1);
    assert(i915_tkernel_3d_build_rcs_staging(generation, &smoke_memory,
        &smoke_request, &smoke_ppgtt, &smoke_image, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_staging(generation, &smoke_memory,
        &smoke_request, &smoke_ppgtt, &smoke_image, NULL) == -1);
    alias.memory = smoke_memory;
    assert(i915_tkernel_3d_build_rcs_staging(generation, &alias.memory,
        &smoke_request, &smoke_ppgtt, &smoke_image, &alias.image) == -1);
    assert(!memcmp(&alias.memory, &smoke_memory, sizeof(smoke_memory)));
    alias.request = smoke_request;
    assert(i915_tkernel_3d_build_rcs_staging(generation, &smoke_memory,
        &alias.request, &smoke_ppgtt, &smoke_image, &alias.image) == -1);
    assert(!memcmp(&alias.request, &smoke_request, sizeof(smoke_request)));
    alias.ppgtt = smoke_ppgtt;
    assert(i915_tkernel_3d_build_rcs_staging(generation, &smoke_memory,
        &smoke_request, &alias.ppgtt, &smoke_image, &alias.image) == -1);
    assert(!memcmp(&alias.ppgtt, &smoke_ppgtt, sizeof(smoke_ppgtt)));
    alias.smoke = smoke_image;
    assert(i915_tkernel_3d_build_rcs_staging(generation, &smoke_memory,
        &smoke_request, &smoke_ppgtt, &alias.smoke, &alias.image) == -1);
    assert(!memcmp(&alias.smoke, &smoke_image, sizeof(smoke_image)));
    assert(!memcmp(&image, &saved, sizeof(image)));
    assert(reads == before_reads && writes == before_writes);
}
static void check_rcs_render_target(void) {
    struct i915_tkernel_3d_rcs_render_target layout, saved;
    struct i915_gpu_engine_memory_plan memory;
    unsigned before_reads = reads, before_writes = writes;
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U,
        &memory) == 0);
    memset(&layout, 0xA5, sizeof(layout));
    assert(i915_tkernel_3d_build_rcs_render_target(&memory, &layout) == 0);
    assert(layout.completion_address == 0x0231C000U);
    assert(layout.target_address == 0x0231D000U);
    assert(layout.target_physical == 0x4031D000ULL);
    assert(layout.width == 64U && layout.height == 64U && layout.pitch == 256U);
    assert(layout.bytes == 16384U && layout.page_count == 4U);
    assert(!layout.execution_permitted);
    assert(layout.target_address >= layout.completion_address + 4096U);
    assert(i915_tkernel_3d_verify_rcs_render_target(&memory, &layout) == 0);
    saved = layout;
    const size_t fields[] = {
        offsetof(struct i915_tkernel_3d_rcs_render_target, completion_address),
        offsetof(struct i915_tkernel_3d_rcs_render_target, target_address),
        offsetof(struct i915_tkernel_3d_rcs_render_target, target_physical),
        offsetof(struct i915_tkernel_3d_rcs_render_target, width),
        offsetof(struct i915_tkernel_3d_rcs_render_target, height),
        offsetof(struct i915_tkernel_3d_rcs_render_target, pitch),
        offsetof(struct i915_tkernel_3d_rcs_render_target, bytes),
        offsetof(struct i915_tkernel_3d_rcs_render_target, page_count),
        offsetof(struct i915_tkernel_3d_rcs_render_target, execution_permitted)
    };
    for (unsigned i = 0; i < sizeof(fields) / sizeof(fields[0]); i++) {
        ((unsigned char *)&layout)[fields[i]] ^= 1U;
        assert(i915_tkernel_3d_verify_rcs_render_target(&memory, &layout) == -1);
        layout = saved;
    }
    memory.blocks[5].bytes = 4096U;
    assert(i915_tkernel_3d_build_rcs_render_target(&memory, &layout) == -1);
    assert(!memcmp(&layout, &saved, sizeof(layout)));
    memory.blocks[5].bytes = 0x300000U;
    union {
        struct i915_gpu_engine_memory_plan memory;
        struct i915_tkernel_3d_rcs_render_target layout;
    } alias;
    alias.memory = memory;
    assert(i915_tkernel_3d_build_rcs_render_target(&alias.memory,
        &alias.layout) == -1);
    assert(reads == before_reads && writes == before_writes);
}
static void check_rcs_surface_fields(void) {
    struct i915_gpu_engine_memory_plan memory, saved_memory;
    struct i915_tkernel_3d_rcs_surface_fields fields, saved;
    struct i915_gpu_engine_mocs_image mocs;
    const uint32_t golden_words[16] = {
        0x23A5403FU, 0x86000010U, 0x003F003FU, 0x000000FFU,
        0, 0x00000100U, 0, 0x09770000U, 0x0231D000U, 0, 0, 0, 0, 0, 0, 0
    };
    const uint32_t golden_masks[16] = {
        0xFFFFF13FU, 0xFFF87FFFU, 0xBFFF3FFFU, 0xFFE3FFFFU,
        0xFFFFFFF8U, 0xFEEC4FFFU, 0x7FFF0FFFU, 0xCFFF0FFFU,
        0xFFFFFFFFU, 0xFFFFFFFFU, 0xFFFFF400U, 0xFFFFFFFFU,
        0xFFFFFFC0U, 0x0000FFFFU, 0, 0
    };
    unsigned before_reads = reads, before_writes = writes;
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    saved_memory = memory;
    memset(&fields, 0xA5, sizeof(fields));
    assert(i915_tkernel_3d_build_rcs_surface_fields(&memory, &fields) == 0);
    assert(!memcmp(fields.words, golden_words, sizeof(golden_words)));
    assert(!memcmp(fields.known_bits, golden_masks, sizeof(golden_masks)));
    assert(((fields.words[0] >> 14) & 3U) == 1U);
    assert(((fields.words[0] >> 16) & 3U) == 1U);
    assert((fields.words[1] & 0x7FFFU) * 4U == 64U);
    assert((fields.words[1] & 0x7FFFU) * 4U * 256U == 16384U);
    assert((fields.words[4] & 0x1FFFFFF8U) == 0U);
    assert(((fields.words[5] >> 8) & 15U) == 1U);
    assert((fields.words[6] & 7U) == 0U);
    assert((fields.words[7] & (1U << 30)) == 0U);
    assert(fields.words[10] == 0 && fields.words[11] == 0 &&
        fields.words[12] == 0 && fields.words[13] == 0);
    assert(i915_gpu_engine_build_mocs(0x8086U, 0x46D2U, &mocs) == 0);
    assert(mocs.uncached_index == 3U);
    assert(((fields.words[1] >> 24) & 0x7FU) == 6U);
    assert((((fields.words[1] >> 24) & 0x7FU) >> 1) == mocs.uncached_index);
    assert((fields.words[1] & (1U << 24)) == 0U); /* Unprotected. */
    assert((fields.known_bits[1] & 0x7F000000U) == 0x7F000000U);
    assert(mocs.global[mocs.uncached_index] == 5U);
    assert(((mocs.l3[mocs.uncached_index / 2U] >>
        ((mocs.uncached_index & 1U) * 16U)) & 0xFFFFU) == 0x10U);
    assert(((fields.words[7] >> 25) & 7U) == 4U);
    assert(((fields.words[7] >> 22) & 7U) == 5U);
    assert(((fields.words[7] >> 19) & 7U) == 6U);
    assert(((fields.words[7] >> 16) & 7U) == 7U); /* Alpha, not constant one. */
    assert((fields.known_bits[0] & (1U << 28)) != 0U);
    assert((fields.words[0] & (1U << 28)) == 0U); /* Non-robust single layer. */
    assert((fields.words[0] & 0x3FU) == 0x3FU);
    assert(((fields.words[0] >> 29) & 7U) == 1U); /* Still 2D, not cube. */
    assert((fields.known_bits[0] & (1U << 8)) != 0U);
    assert((fields.words[0] & (1U << 8)) == 0U); /* Write-only render cache. */
    assert((fields.known_bits[5] & (1U << 14)) != 0U);
    assert((fields.words[5] & (1U << 14)) == 0U); /* GPU coherent, not IA. */
    assert((fields.known_bits[7] & 0xFFFU) == 0xFFFU);
    assert((fields.words[7] & 0xFFFU) == 0U); /* Minimum LOD clamp. */
    assert((fields.known_bits[0] & 0xEC0U) == 0U); /* Media/stride fields unresolved. */
    assert(fields.missing_dependencies == 0x3FU && !fields.execution_permitted);
    assert(i915_tkernel_3d_verify_rcs_surface_fields(&memory, &fields) == 0);
    saved = fields;
    for (unsigned word = 0; word < 16; word++) {
        assert(!(fields.words[word] & ~fields.known_bits[word]));
        for (unsigned bit = 0; bit < 32; bit++) {
            fields.words[word] ^= 1U << bit;
            assert(i915_tkernel_3d_verify_rcs_surface_fields(&memory, &fields) == -1);
            fields = saved;
            fields.known_bits[word] ^= 1U << bit;
            assert(i915_tkernel_3d_verify_rcs_surface_fields(&memory, &fields) == -1);
            fields = saved;
        }
    }
    for (unsigned bit = 0; bit < 32; bit++) {
        fields.missing_dependencies ^= 1U << bit;
        assert(i915_tkernel_3d_verify_rcs_surface_fields(&memory, &fields) == -1);
        fields = saved;
        fields.execution_permitted ^= 1U << bit;
        assert(i915_tkernel_3d_verify_rcs_surface_fields(&memory, &fields) == -1);
        fields = saved;
    }
    memory.aperture_offset = 0x02800000U;
    assert(i915_tkernel_3d_verify_rcs_surface_fields(&memory, &fields) == -1);
    assert(i915_tkernel_3d_build_rcs_surface_fields(&memory, &fields) == 0);
    assert(fields.words[8] == 0x02B1D000U && fields.words[9] == 0);
    memory = saved_memory;
    fields = saved;
    for (unsigned fault = 0; fault < 4; fault++) {
        if (fault == 0) memory.aperture_offset++;
        if (fault == 1) memory.stolen_phys++;
        if (fault == 2) memory.reserved_bytes -= 4096;
        if (fault == 3) memory.blocks[5].bytes = 4096;
        assert(i915_tkernel_3d_build_rcs_surface_fields(&memory, &fields) == -1);
        assert(!memcmp(&fields, &saved, sizeof(fields)));
        assert(i915_tkernel_3d_verify_rcs_surface_fields(&memory, &fields) == -1);
        memory = saved_memory;
    }
    assert(i915_tkernel_3d_build_rcs_surface_fields(NULL, &fields) == -1);
    assert(!memcmp(&fields, &saved, sizeof(fields)));
    assert(i915_tkernel_3d_build_rcs_surface_fields(&memory, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_surface_fields(NULL, &fields) == -1);
    assert(i915_tkernel_3d_verify_rcs_surface_fields(&memory, NULL) == -1);
    union {
        struct i915_gpu_engine_memory_plan memory;
        struct i915_tkernel_3d_rcs_surface_fields fields;
    } alias;
    alias.memory = memory;
    assert(i915_tkernel_3d_build_rcs_surface_fields(&alias.memory,
        &alias.fields) == -1);
    assert(i915_tkernel_3d_verify_rcs_surface_fields(&alias.memory,
        &alias.fields) == -1);
    assert(!memcmp(&alias.memory, &memory, sizeof(memory)));
    assert(!memcmp(&memory, &saved_memory, sizeof(memory)));
    assert(reads == before_reads && writes == before_writes);
}
static void check_rcs_shader_layout(void) {
    struct i915_gpu_engine_memory_plan memory, saved_memory;
    struct i915_tkernel_3d_rcs_coordinates coordinates;
    struct i915_tkernel_3d_rcs_sba_sync_candidate sync_candidate;
    static struct i915_gpu_engine_ppgtt_request saved_request;
    static struct i915_gpu_engine_ppgtt_image saved_ppgtt;
    static struct i915_gpu_engine_ppgtt_request graphics_request, saved_graphics;
    static struct i915_gpu_engine_ppgtt_image graphics_ppgtt;
    struct i915_tkernel_3d_rcs_shader_metadata metadata = {
        2, 0x46d2, 120, 80, 2, 1, 1, 0, 112, 3, 64, 2, 2, 0, 546, 64, 1, 0,
        2, 1, 0, 0, 0
    }, saved_metadata = metadata;
    struct i915_tkernel_3d_rcs_shader_layout layout, saved;
    const uint32_t golden[] = {
        0x61d000, 0x61e000, 0x61f000, 0x261d000, 0x261e000, 0x261f000,
        0, 128, 0, 192, 5, 256, 32, 64, 64, 3, 0x3f, 0
    };
    unsigned before_reads = reads, before_writes = writes;
    assert(i915_tkernel_3d_build_rcs_coordinates(&metadata, &coordinates) == 0);
    assert(i915_tkernel_3d_verify_rcs_coordinates(&metadata, &coordinates) == 0);
    for (unsigned vertex = 0; vertex < 3; vertex++) {
        float clip[4], scale[3], translate[3];
        memcpy(clip, coordinates.clip_vertices[vertex], sizeof(clip));
        memcpy(scale, coordinates.viewport_words, sizeof(scale));
        memcpy(translate, &coordinates.viewport_words[3], sizeof(translate));
        assert(clip[3] == i915_tkernel_3d_test_vertices[vertex].w);
        assert(clip[0] / clip[3] * scale[0] + translate[0] ==
            i915_tkernel_3d_test_vertices[vertex].x);
        assert(clip[1] / clip[3] * scale[1] + translate[1] ==
            i915_tkernel_3d_test_vertices[vertex].y);
        assert(clip[2] / clip[3] * scale[2] + translate[2] ==
            i915_tkernel_3d_test_vertices[vertex].z);
    }
    smoke_inputs();
    saved_request = smoke_request;
    saved_ppgtt = smoke_ppgtt;
    assert(i915_tkernel_3d_build_rcs_sba_sync_candidate(
        &smoke_memory, &metadata, &sync_candidate) == 0);
    assert(i915_tkernel_3d_verify_rcs_sba_sync_candidate(
        &smoke_memory, &metadata, &sync_candidate) == 0);
    assert(smoke_request.mapping_count == 7);
    for (unsigned i = 0; i < smoke_request.mapping_count; i++)
        assert(smoke_request.mappings[i].virtual_address != sync_candidate.scratch_address);
    {
        unsigned page = sync_candidate.scratch_offset / 4096;
        assert(smoke_ppgtt.tables[3 + page / 512][page % 512] == 0);
    }
    assert(!memcmp(&smoke_request, &saved_request, sizeof(smoke_request)));
    assert(!memcmp(&smoke_ppgtt, &saved_ppgtt, sizeof(smoke_ppgtt)));
    assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(
        generation, &smoke_memory, &metadata, &graphics_request) == 0);
    assert(i915_tkernel_3d_verify_rcs_graphics_ppgtt_request(
        generation, &smoke_memory, &metadata, &graphics_request) == 0);
    saved_graphics = graphics_request;
    assert(graphics_request.mapping_count == 11);
    assert(graphics_request.generation == smoke_request.generation);
    assert(graphics_request.virtual_base == smoke_request.virtual_base);
    assert(graphics_request.pat_index == smoke_request.pat_index);
    assert(!memcmp(graphics_request.table_physical, smoke_request.table_physical,
        sizeof(graphics_request.table_physical)));
    assert(!memcmp(graphics_request.mappings, smoke_request.mappings,
        7 * sizeof(graphics_request.mappings[0])));
    for (unsigned i = 7; i < 11; i++) {
        assert(graphics_request.mappings[i].virtual_address ==
            0x0261d000ULL + (i - 7) * 4096);
        assert(graphics_request.mappings[i].physical_address ==
            0x4061d000ULL + (i - 7) * 4096);
    }
    for (unsigned i = 11; i < I915_GPU_ENGINE_PPGTT_MAPPINGS; i++) {
        assert(!graphics_request.mappings[i].virtual_address);
        assert(!graphics_request.mappings[i].physical_address);
    }
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46d2,
        &graphics_request, &graphics_ppgtt) == 0);
    assert(i915_gpu_engine_verify_ppgtt(0x8086, 0x46d2,
        &graphics_request, &graphics_ppgtt) == 0);
    assert(!graphics_ppgtt.execution_permitted);
    assert(graphics_ppgtt.missing_dependencies == smoke_ppgtt.missing_dependencies);
    for (unsigned table = 0; table < 7; table++) {
        for (unsigned entry = 0; entry < 512; entry++) {
            unsigned page = (table >= 3 ? table - 3 : 4) * 512 + entry;
            if (table >= 3 && page >= 0x61d && page <= 0x620) {
                assert(!smoke_ppgtt.tables[table][entry]);
                assert(graphics_ppgtt.tables[table][entry] ==
                    (0x40000000ULL + page * 4096ULL + 0x1bULL));
            } else {
                assert(graphics_ppgtt.tables[table][entry] ==
                    smoke_ppgtt.tables[table][entry]);
            }
        }
    }
    assert(smoke_build() == 0);
    assert(i915_tkernel_3d_build_rcs_smoke(generation, &smoke_memory,
        &graphics_request, &graphics_ppgtt, &smoke_saved) == -1);
    /* All active request bits and both inactive boundary entries are checked. */
    for (unsigned byte = 0;
         byte < offsetof(struct i915_gpu_engine_ppgtt_request, mappings) +
            12 * sizeof(graphics_request.mappings[0]); byte += 4) {
        for (unsigned bit = 0; bit < 32; bit++) {
            uint32_t word;
            memcpy(&word, (unsigned char *)&graphics_request + byte, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&graphics_request + byte, &word, 4);
            assert(i915_tkernel_3d_verify_rcs_graphics_ppgtt_request(
                generation, &smoke_memory, &metadata, &graphics_request) == -1);
            graphics_request = saved_graphics;
        }
    }
    graphics_request.mappings[I915_GPU_ENGINE_PPGTT_MAPPINGS - 1].physical_address = 4096;
    assert(i915_tkernel_3d_verify_rcs_graphics_ppgtt_request(
        generation, &smoke_memory, &metadata, &graphics_request) == -1);
    graphics_request = saved_graphics;
    assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(
        0, &smoke_memory, &metadata, &graphics_request) == -1);
    assert(i915_tkernel_3d_verify_rcs_graphics_ppgtt_request(
        generation + 1, &smoke_memory, &metadata, &graphics_request) == -1);
    assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(
        generation, NULL, &metadata, &graphics_request) == -1);
    assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(
        generation, &smoke_memory, NULL, &graphics_request) == -1);
    assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(
        generation, &smoke_memory, &metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_graphics_ppgtt_request(
        0, &smoke_memory, &metadata, &graphics_request) == -1);
    assert(i915_tkernel_3d_verify_rcs_graphics_ppgtt_request(
        generation, NULL, &metadata, &graphics_request) == -1);
    assert(i915_tkernel_3d_verify_rcs_graphics_ppgtt_request(
        generation, &smoke_memory, NULL, &graphics_request) == -1);
    assert(i915_tkernel_3d_verify_rcs_graphics_ppgtt_request(
        generation, &smoke_memory, &metadata, NULL) == -1);
    assert(!memcmp(&graphics_request, &saved_graphics, sizeof(graphics_request)));
    for (unsigned byte = 0; byte < sizeof(metadata); byte += 4) {
        uint32_t bad = UINT32_MAX;
        memcpy((unsigned char *)&metadata + byte, &bad, 4);
        assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(
            generation, &smoke_memory, &metadata, &graphics_request) == -1);
        assert(i915_tkernel_3d_verify_rcs_graphics_ppgtt_request(
            generation, &smoke_memory, &metadata, &graphics_request) == -1);
        assert(!memcmp(&graphics_request, &saved_graphics, sizeof(graphics_request)));
        metadata = saved_metadata;
    }
    for (unsigned byte = 0; byte < sizeof(smoke_memory); byte += 4) {
        struct i915_gpu_engine_memory_plan bad_memory = smoke_memory;
        uint32_t bad = UINT32_MAX;
        memcpy((unsigned char *)&bad_memory + byte, &bad, 4);
        assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(
            generation, &bad_memory, &metadata, &graphics_request) == -1);
        assert(i915_tkernel_3d_verify_rcs_graphics_ppgtt_request(
            generation, &bad_memory, &metadata, &graphics_request) == -1);
        assert(!memcmp(&graphics_request, &saved_graphics, sizeof(graphics_request)));
    }
    {
        static union {
            struct i915_gpu_engine_ppgtt_request request;
            struct i915_gpu_engine_memory_plan memory;
            struct i915_tkernel_3d_rcs_shader_metadata metadata;
            unsigned char bytes[sizeof(struct i915_gpu_engine_ppgtt_request) + 8];
        } alias, alias_saved;
        for (unsigned offset = 0; offset <= 8; offset += 8) {
            memset(&alias, 0xA5, sizeof(alias));
            memcpy(alias.bytes + offset, &smoke_memory, sizeof(smoke_memory));
            alias_saved = alias;
            assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(generation,
                (const struct i915_gpu_engine_memory_plan *)(alias.bytes + offset),
                &metadata, &alias.request) == -1);
            assert(i915_tkernel_3d_verify_rcs_graphics_ppgtt_request(generation,
                (const struct i915_gpu_engine_memory_plan *)(alias.bytes + offset),
                &metadata, &alias.request) == -1);
            assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
            memset(&alias, 0xA5, sizeof(alias));
            memcpy(alias.bytes + offset, &metadata, sizeof(metadata));
            alias_saved = alias;
            assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(generation,
                &smoke_memory,
                (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + offset),
                &alias.request) == -1);
            assert(i915_tkernel_3d_verify_rcs_graphics_ppgtt_request(generation,
                &smoke_memory,
                (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + offset),
                &alias.request) == -1);
            assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
    for (unsigned page = 0x61d; page <= 0x620; page++) {
        for (unsigned bit = 0; bit < 64; bit++) {
            graphics_ppgtt.tables[3 + page / 512][page % 512] ^= 1ULL << bit;
            assert(i915_gpu_engine_verify_ppgtt(0x8086, 0x46d2,
                &graphics_request, &graphics_ppgtt) != 0);
            graphics_ppgtt.tables[3 + page / 512][page % 512] ^= 1ULL << bit;
        }
    }
    {
        struct i915_gpu_engine_memory_plan high_memory = smoke_memory;
        high_memory.aperture_offset = 0xff000000U;
        assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(
            UINT64_MAX, &high_memory, &metadata, &graphics_request) == 0);
        assert(i915_tkernel_3d_verify_rcs_graphics_ppgtt_request(
            UINT64_MAX, &high_memory, &metadata, &graphics_request) == 0);
        assert(graphics_request.mappings[10].virtual_address == 0xff620000ULL);
        assert(graphics_request.mappings[10].physical_address == 0x40620000ULL);
        assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46d2,
            &graphics_request, &graphics_ppgtt) == 0);
        assert(i915_gpu_engine_verify_ppgtt(0x8086, 0x46d2,
            &graphics_request, &graphics_ppgtt) == 0);
        graphics_request = saved_graphics;
        high_memory.aperture_offset = 0xff800000U;
        assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(
            generation, &high_memory, &metadata, &graphics_request) == -1);
        assert(!memcmp(&graphics_request, &saved_graphics, sizeof(graphics_request)));
    }
    assert(!memcmp(&smoke_request, &saved_request, sizeof(smoke_request)));
    assert(!memcmp(&smoke_ppgtt, &saved_ppgtt, sizeof(smoke_ppgtt)));
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    saved_memory = memory;
    memset(&layout, 0xA5, sizeof(layout));
    assert(i915_tkernel_3d_build_rcs_shader_layout(&memory, &metadata, &layout) == 0);
    assert(sizeof(layout) == sizeof(golden));
    assert(!memcmp(&layout, golden, sizeof(golden)));
    assert(i915_tkernel_3d_verify_rcs_shader_layout(&memory, &metadata, &layout) == 0);
    assert(layout.instruction_offset == memory.blocks[5].offset +
        memory.blocks[5].bytes + 4096);
    assert(layout.binding_pool_offset + 4096 <= memory.reserved_bytes - 7 * 4096);
    assert(layout.vs_ksp + metadata.vs_program_bytes <= layout.ps_ksp[0]);
    assert(layout.ps_ksp[0] + metadata.ps_program_bytes <= 4096);
    assert(layout.surface_state_offset + 64 <= 4096);
    assert(layout.binding_table_offset + 4 <= 4096);
    assert(layout.binding_table_offset % 256 == 0);
    assert(layout.binding_table_pointer_field << 3 == layout.binding_table_offset);
    assert(layout.binding_table_entry % 64 == 0);
    assert(layout.instruction_base + layout.ps_ksp[2] == 0x0261D0C0U);
    saved = layout;
    for (unsigned byte = 0; byte < sizeof(layout); byte += 4) {
        for (unsigned bit = 0; bit < 32; bit++) {
            uint32_t word;
            memcpy(&word, (unsigned char *)&layout + byte, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&layout + byte, &word, 4);
            assert(i915_tkernel_3d_verify_rcs_shader_layout(&memory, &metadata, &layout) == -1);
            layout = saved;
        }
    }
    for (unsigned fault = 0; fault < 4; fault++) {
        if (fault == 0) memory.aperture_offset++;
        if (fault == 1) memory.stolen_phys++;
        if (fault == 2) memory.reserved_bytes -= 4096;
        if (fault == 3) memory.blocks[5].bytes -= 4096;
        assert(i915_tkernel_3d_build_rcs_shader_layout(&memory, &metadata, &layout) == -1);
        assert(!memcmp(&layout, &saved, sizeof(layout)));
        assert(i915_tkernel_3d_verify_rcs_shader_layout(&memory, &metadata, &layout) == -1);
        memory = saved_memory;
    }
    for (unsigned byte = 0; byte < sizeof(metadata); byte += 4) {
        uint32_t bad = UINT32_MAX;
        memcpy((unsigned char *)&metadata + byte, &bad, 4);
        assert(i915_tkernel_3d_build_rcs_shader_layout(&memory, &metadata, &layout) == -1);
        assert(!memcmp(&layout, &saved, sizeof(layout)));
        metadata = saved_metadata;
    }
    assert(i915_tkernel_3d_build_rcs_shader_layout(NULL, &metadata, &layout) == -1);
    assert(i915_tkernel_3d_build_rcs_shader_layout(&memory, NULL, &layout) == -1);
    assert(!memcmp(&layout, &saved, sizeof(layout)));
    assert(i915_tkernel_3d_build_rcs_shader_layout(&memory, &metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_shader_layout(NULL, &metadata, &layout) == -1);
    assert(i915_tkernel_3d_verify_rcs_shader_layout(&memory, NULL, &layout) == -1);
    assert(i915_tkernel_3d_verify_rcs_shader_layout(&memory, &metadata, NULL) == -1);
    union {
        struct i915_gpu_engine_memory_plan memory;
        struct i915_tkernel_3d_rcs_shader_layout layout;
    } memory_alias;
    memory_alias.memory = memory;
    assert(i915_tkernel_3d_build_rcs_shader_layout(&memory_alias.memory,
        &metadata, &memory_alias.layout) == -1);
    assert(i915_tkernel_3d_verify_rcs_shader_layout(&memory_alias.memory,
        &metadata, &memory_alias.layout) == -1);
    assert(!memcmp(&memory_alias.memory, &memory, sizeof(memory)));
    union {
        struct i915_tkernel_3d_rcs_shader_metadata metadata;
        struct i915_tkernel_3d_rcs_shader_layout layout;
    } metadata_alias;
    metadata_alias.metadata = metadata;
    assert(i915_tkernel_3d_build_rcs_shader_layout(&memory,
        &metadata_alias.metadata, &metadata_alias.layout) == -1);
    assert(i915_tkernel_3d_verify_rcs_shader_layout(&memory,
        &metadata_alias.metadata, &metadata_alias.layout) == -1);
    assert(!memcmp(&metadata_alias.metadata, &metadata, sizeof(metadata)));
    memory.aperture_offset = 0x02800000U;
    assert(i915_tkernel_3d_verify_rcs_shader_layout(&memory, &metadata, &layout) == -1);
    assert(i915_tkernel_3d_build_rcs_shader_layout(&memory, &metadata, &layout) == 0);
    assert(layout.instruction_base == 0x02E1D000U);
    assert(layout.surface_base == 0x02E1E000U);
    assert(layout.binding_pool_base == 0x02E1F000U);
    assert(layout.ps_ksp[0] == 128 && layout.ps_ksp[2] == 192);
    assert(layout.binding_table_entry == 64);
    assert(!memcmp(&metadata, &saved_metadata, sizeof(metadata)));
    assert(reads == before_reads && writes == before_writes);
}
static void check_rcs_dsm_correlation(void) {
    struct i915_tkernel_3d_memory_observation out, before;
    for (unsigned scenario = 0; scenario < 7; scenario++) {
        reset_memory(); memory_use_profile = 1;
        if (scenario == 5) memory_dsm_base += 0x100000000ULL;
        for (unsigned page = 0; page < 2048; page++) {
            uint64_t physical = memory_dsm_base + 0x02000000ULL + page * 4096ULL;
            if (scenario == 1) physical = 0x6FE00000ULL + page * 4096ULL;
            if (scenario == 2) physical = 0x80000000ULL + page * 4096ULL;
            if (scenario == 3) physical = 0x40000000ULL + page * 4096ULL;
            if (scenario == 6) physical = 0x6E800000ULL + (2047 - page) * 4096ULL;
            memory_profile_ptes[page] = physical | (page & 1U ? 0x11U : 1U);
        }
        if (scenario == 4) {
            memory_profile_ptes[100] &= ~1ULL; /* Invalid must not count. */
            memory_profile_ptes[101] |= 2ULL; /* Local must not count as DSM. */
        }
        assert(i915_tkernel_3d_observe_rcs_memory(&out) == 0);
        assert(out.dsm_base == memory_dsm_base && out.dsm_bytes == 0x3800000ULL);
        assert(out.dsm_reserved_base == (memory_dsm_base >> 32 << 32) + memory_reserved);
        assert(out.target_dsm_pages == (scenario == 1 ? 512U :
            (scenario == 2 || scenario == 3 ? 0U : (scenario == 4 ? 2046U : 2048U))));
        assert(out.target_dsm_reserved_pages == (scenario == 1 ? 256U : 0U));
        assert(out.target_scanout_pages == (scenario == 2 ? 1536U : 0U));
        assert(out.target_dma_pages == (scenario == 3 ? 2048U : 0U));
        assert(out.target_dsm_linear_pages ==
            (scenario == 0 || scenario == 5 ? 2048U : (scenario == 4 ? 2046U : 0U)));
        assert(out.target_system_contiguous_pairs ==
            (scenario == 6 ? 0U : (scenario == 4 ? 2044U : 2047U)));
        assert(out.blockers == 0x47U && !out.execution_permitted);
        assert(!writes && !depth && !gpu_engine_ggtt_saved_valid);
    }
    for (unsigned fault = 0; fault < 4; fault++) {
        reset_memory(); memset(&before, 0xA5, sizeof(before)); out = before;
        if (fault == 0) memory_dsm_before = 1; /* Invalid reserved boundary. */
        if (fault == 1) memory_dsm_after = 1; /* Becomes invalid after scan. */
        if (fault == 2) { memory_reserved = 0x6FE00000; memory_dsm_after = 1; }
        if (fault == 3) all_ones = 0x1082C0;
        assert(i915_tkernel_3d_observe_rcs_memory(&out) ==
            (fault == 2 ? -6 : (fault == 3 ? -4 : -2)));
        assert(!memcmp(&out, &before, sizeof(out)) && !memory_observed_logs);
        assert(!gpu_engine_ggtt_saved_valid && !writes && !depth);
        all_ones = 0;
    }
    memory_model = 0;
}
static void check_cube_candidate(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = {
        2, 0x46d2, 120, 80, 2, 1, 1, 0, 112, 3, 64, 2, 2, 0, 546, 64, 1, 0,
        2, 1, 0, 0, 0
    };
    struct i915_tkernel_3d_rcs_cube_candidate cube, saved;
    unsigned before_reads = reads, before_writes = writes, covered = 0;
    unsigned char mask[64][64] = {{0}};
    assert(i915_tkernel_3d_build_rcs_cube_candidate(&metadata, 0, &cube) == 0);
    assert(cube.vertex_bytes == 288 && cube.vertex_page_offset == 0);
    assert(cube.vertex.buffer_words[3] == 288);
    assert(cube.vertex.buffer_words[1] == 0 && cube.vertex.buffer_words[2] == 0);
    assert(cube.vf.primitive_words[2] == 18 && cube.vf.primitive_words[4] == 1);
    assert(cube.execution_permitted == 0 && cube.missing_dependencies == 0x3f);
    assert(cube.vertex.execution_permitted == 0 && cube.vf.execution_permitted == 0);
    assert(i915_tkernel_3d_verify_rcs_cube_candidate(&metadata, 0, &cube) == 0);
    /* Independently rasterize uploaded float4s, compare with the projected
     * cube's six-edge silhouette, not with the builder's triangle indices. */
    for (unsigned triangle = 0; triangle < 6; triangle++) {
        int px[3], py[3];
        for (unsigned v = 0; v < 3; v++) {
            const float *point = cube.vertices[triangle * 3 + v];
            assert(point[0] >= -1 && point[0] <= 1);
            assert(point[1] >= -1 && point[1] <= 1);
            assert(point[2] == 0 && point[3] == 1);
            px[v] = (int)(point[0] * 64 + 64);
            py[v] = (int)(point[1] * 64 + 64);
        }
        int area = (px[1]-px[0])*(py[2]-py[0]) -
            (py[1]-py[0])*(px[2]-px[0]);
        assert(area < 0);
        for (unsigned y = 0; y < 64; y++)
            for (unsigned x = 0; x < 64; x++) {
                int inside = 1;
                for (unsigned edge = 0; edge < 3; edge++) {
                    unsigned next = (edge + 1) % 3;
                    int e = (px[next]-px[edge])*((int)y*2+1-py[edge]) -
                        (py[next]-py[edge])*((int)x*2+1-px[edge]);
                    if (e > 0) inside = 0;
                }
                if (inside) mask[y][x] = 1;
            }
    }
    for (unsigned y = 0; y < 64; y++)
        for (unsigned x = 0; x < 64; x++) {
            int dx = (int)x*2+1-64, dy = (int)y*2+1-64;
            if (dx < 0) dx = -dx;
            if (dy < 0) dy = -dy;
            int expected = dx < 32 && 2*dy + dx < 64;
            assert(mask[y][x] == expected);
            covered += mask[y][x];
        }
    assert(covered == 768);
    saved = cube;
    for (unsigned byte = 0; byte < sizeof(cube); byte++) {
        ((unsigned char *)&cube)[byte] ^= 1;
        assert(i915_tkernel_3d_verify_rcs_cube_candidate(&metadata, 0, &cube) == -1);
        cube = saved;
    }
    assert(i915_tkernel_3d_build_rcs_cube_candidate(&metadata, 3808, &cube) == 0);
    assert(i915_tkernel_3d_verify_rcs_cube_candidate(&metadata, 3808, &cube) == 0);
    saved = cube;
    const unsigned invalid[] = {1, 3809, 3824, 4096, 0xfffffff0};
    for (unsigned i = 0; i < sizeof(invalid)/sizeof(invalid[0]); i++) {
        assert(i915_tkernel_3d_build_rcs_cube_candidate(&metadata, invalid[i], &cube) == -1);
        assert(!memcmp(&cube, &saved, sizeof(cube)));
    }
    assert(i915_tkernel_3d_build_rcs_cube_candidate(NULL, 0, &cube) == -1);
    assert(i915_tkernel_3d_build_rcs_cube_candidate(&metadata, 0, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_cube_candidate(&metadata, 0, NULL) == -1);
    metadata.device_id = 0;
    assert(i915_tkernel_3d_build_rcs_cube_candidate(&metadata, 0, &cube) == -1);
    assert(!memcmp(&cube, &saved, sizeof(cube)));
    assert(reads == before_reads && writes == before_writes);
}
int main(void) {
    check_cube_candidate();
    check_snapshot();
    check_pixels();
    check_hires_cube_oracle();
    check_wake();
    check_smoke();
    check_rcs_stop();
    check_rcs_reset();
    check_rcs_tlb();
    check_rcs_memory();
    check_rcs_pte_profile();
    check_rcs_dsm_correlation();
    check_rcs_ggtt();
    check_rcs_staging();
    check_rcs_render_target();
    check_rcs_surface_fields();
    check_rcs_shader_layout();
    assert(logs > 0 && depth == 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-tkernel-3d-") as temp:
            cfile = pathlib.Path(temp) / "test.c"
            binary = pathlib.Path(temp) / "test"
            cfile.write_text(with_engine_support(harness))
            subprocess.run(
                [compiler, "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_readonly_entry_and_build_wiring(self):
        source = (ROOT / "acrn_gpu_direct_test.c").read_text()
        start = source.index("int acrn_gpu_3d_readonly_test(void)")
        end = source.index("int acrn_gpu_3d_readonly_entry(void)", start)
        self.assertEqual(
            source[start:end].strip(),
            "int acrn_gpu_3d_readonly_test(void)\n{\n"
            "    i915_gpu_drv_set_log(cst_puts);\n"
            "    return i915_tkernel_3d_diagnose();\n}")
        self.assertLess(source.index('#include "i915_gpu_engine.c"'),
                        source.index('#include "i915_tkernel_3d_lib.c"'))
        self.assertIn(
            "#if GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS\n"
            "    if (acrn_gpu_3d_forcewake_test() != 0)\n"
            "        return;\n"
            "    if (i915_tkernel_3d_diagnose_rcs_smoke() != 0) {", source)
        self.assertIn(
            "#if GPU_TEST_ENABLE_RCS_STOP_PROBE\n"
            "    if (i915_tkernel_3d_diagnose_rcs_stop() != 0) {", source)
        reset_call = source.index("    if (i915_tkernel_3d_startup_reset_rcs() != 0)")
        self.assertLess(reset_call, source.index(
            "    if (i915_gpu_engine_startup_reset_bcs() != 0)"))
        self.assertIn(
            '#if GPU_TEST_ENABLE_RCS_STARTUP_RESET\n'
            '    if (i915_tkernel_3d_startup_reset_rcs() != 0)', source)
        self.assertIn(
            "#if GPU_TEST_ENABLE_RCS_TLB_PROBE\n"
            "    if (i915_tkernel_3d_diagnose_rcs_tlb() != 0)", source)
        memory_call = source.index("    if (i915_tkernel_3d_diagnose_rcs_memory()")
        self.assertIn(
            "#if GPU_TEST_ENABLE_RCS_MEMORY_OBSERVATION\n"
            "    if (i915_tkernel_3d_diagnose_rcs_memory()", source)
        self.assertGreater(memory_call, source.index(
            "    if (i915_gpu_engine_startup_reset_bcs()"))
        self.assertLess(memory_call, source.index(
            "    if (i915_gpu_engine_diagnose()"))
        self.assertLess(memory_call, source.index(
            "    if (i915_gpu_engine_execute_dma_transfer()"))
        self.assertLess(source.index("    if (i915_tkernel_3d_diagnose_rcs_stop()"),
                        source.index("    if (i915_tkernel_3d_diagnose_rcs_tlb()"))
        recipe = (ROOT.parent / "etkernel-launch.bb").read_text()
        for name in ("i915_tkernel_3d_lib.c", "i915_tkernel_3d_lib.h"):
            self.assertIn("file://" + name, recipe)
        production = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        for forbidden in ("gpu_test_execute_dma_copy",
                          "i915_gpu_drv_init(", "i915_gpu_drv_shutdown("):
            self.assertNotIn(forbidden, production)

    def test_dedicated_readonly_build_mode_isolated(self):
        source = (ROOT / "acrn_gpu_direct_test.c").read_text()
        config_start = source.index("#ifndef GPU_TEST_3D_READONLY_ENTRY")
        config_end = source.index(
            "#define I915_GPU_ENGINE_WITH_DISPLAY_DRIVER", config_start)
        config = source[config_start:config_end]
        mode_start = source.index("int acrn_gpu_direct_test_diagnostic_only(void)")
        mode_end = source.index("int acrn_gpu_3d_readonly_test(void)", mode_start)
        mode_query = source[mode_start:mode_end]
        self.assertIn(
            "#error \"3D entry build modes are mutually exclusive\"",
            config)
        self.assertIn(
            "#error \"3D diagnostic entry cannot be combined with engine probes\"",
            config)

        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        with tempfile.TemporaryDirectory(prefix="i915-3d-readonly-mode-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "config.c", path / "config"
            cfile.write_text(config + mode_query + r'''
int main(void) {
    if (acrn_gpu_direct_test_diagnostic_only() !=
        !!(GPU_TEST_3D_READONLY_ENTRY || GPU_TEST_3D_FORCEWAKE_ENTRY ||
           GPU_TEST_3D_CANDIDATE_ENTRY || GPU_TEST_3D_OBSERVE_ENTRY ||
           GPU_TEST_3D_RCS_STORE_ENTRY)) return 1;
#if GPU_TEST_3D_READONLY_ENTRY || GPU_TEST_3D_FORCEWAKE_ENTRY || \
    GPU_TEST_3D_CANDIDATE_ENTRY || GPU_TEST_3D_OBSERVE_ENTRY || GPU_TEST_3D_RCS_STORE_ENTRY
#if GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS || GPU_TEST_ENABLE_BCS_STARTUP_RESET || \
    GPU_TEST_ENABLE_RCS_STOP_PROBE || GPU_TEST_ENABLE_RCS_STARTUP_RESET || \
    GPU_TEST_ENABLE_RCS_TLB_PROBE || GPU_TEST_ENABLE_RCS_MEMORY_OBSERVATION
#error "read-only build enables a forbidden probe"
#endif
#else
#if !GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS || !GPU_TEST_ENABLE_BCS_STARTUP_RESET || \
    !GPU_TEST_ENABLE_RCS_STOP_PROBE || !GPU_TEST_ENABLE_RCS_STARTUP_RESET || \
    !GPU_TEST_ENABLE_RCS_TLB_PROBE || !GPU_TEST_ENABLE_RCS_MEMORY_OBSERVATION
#error "default diagnostic behavior changed"
#endif
#endif
    return 0;
}
''')
            for flags, succeeds in (
                ([], True),
                (["-DGPU_TEST_3D_READONLY_ENTRY=1"], True),
                (["-DGPU_TEST_3D_FORCEWAKE_ENTRY=1"], True),
                (["-DGPU_TEST_3D_CANDIDATE_ENTRY=1"], True),
                (["-DGPU_TEST_3D_OBSERVE_ENTRY=1"], True),
                (["-DGPU_TEST_3D_RCS_STORE_ENTRY=1"], True),
                (["-DGPU_TEST_3D_READONLY_ENTRY=1",
                  "-DGPU_TEST_ENABLE_RCS_STARTUP_RESET=1"], False),
                (["-DGPU_TEST_3D_FORCEWAKE_ENTRY=1",
                  "-DGPU_TEST_ENABLE_RCS_STOP_PROBE=1"], False),
                (["-DGPU_TEST_3D_CANDIDATE_ENTRY=1",
                  "-DGPU_TEST_ENABLE_RCS_TLB_PROBE=1"], False),
                (["-DGPU_TEST_3D_FORCEWAKE_ENTRY=1",
                  "-DGPU_TEST_3D_READONLY_ENTRY=1"], False),
                (["-DGPU_TEST_3D_CANDIDATE_ENTRY=1",
                  "-DGPU_TEST_3D_FORCEWAKE_ENTRY=1"], False),
            ):
                result = subprocess.run(
                    [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                     *flags, str(cfile), "-o", str(binary)],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode == 0, succeeds, result.stderr)
                if succeeds:
                    subprocess.run([str(binary)], check=True)

            modes = (
                "GPU_TEST_3D_READONLY_ENTRY",
                "GPU_TEST_3D_FORCEWAKE_ENTRY",
                "GPU_TEST_3D_CANDIDATE_ENTRY",
                "GPU_TEST_3D_OBSERVE_ENTRY",
                "GPU_TEST_3D_RCS_STORE_ENTRY",
            )
            for index, mode in enumerate(modes):
                conflicts = list(modes[index + 1:]) + [
                    "GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS",
                    "GPU_TEST_ENABLE_BCS_STARTUP_RESET",
                    "GPU_TEST_ENABLE_RCS_STARTUP_RESET",
                    "GPU_TEST_ENABLE_RCS_STOP_PROBE",
                    "GPU_TEST_ENABLE_RCS_TLB_PROBE",
                    "GPU_TEST_ENABLE_RCS_MEMORY_OBSERVATION",
                ]
                for conflict in conflicts:
                    result = subprocess.run(
                        [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                         f"-D{mode}=1", f"-D{conflict}=1",
                         str(cfile), "-o", str(binary)],
                        capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(
                        "3D entry build modes are mutually exclusive"
                        if conflict in modes else
                        "3D diagnostic entry cannot be combined with engine probes",
                        result.stderr)

            main = source[source.index(
                "void acrn_gpu_direct_test_main(void)"):]
            dispatch_harness = r'''
#include <assert.h>
static int readonly_entry_calls;
static int forcewake_entry_calls;
static int candidate_entry_calls;
static int observe_entry_calls;
static int store_entry_calls;
int acrn_gpu_3d_readonly_entry(void) {
    readonly_entry_calls++;
    return 0;
}
int acrn_gpu_3d_forcewake_entry(void) {
    forcewake_entry_calls++;
    return 0;
}
int acrn_gpu_3d_candidate_entry(void) {
    candidate_entry_calls++;
    return 0;
}
int acrn_gpu_3d_observe_entry(void) {
    observe_entry_calls++;
    return 0;
}
int acrn_gpu_3d_rcs_store_entry(void) {
    store_entry_calls++;
    return 0;
}
void acrn_gpu_direct_test_main(void);
int main(void) {
    acrn_gpu_direct_test_main();
    assert(store_entry_calls == !!GPU_TEST_3D_RCS_STORE_ENTRY);
#if GPU_TEST_3D_READONLY_ENTRY
    assert(readonly_entry_calls == 1 && forcewake_entry_calls == 0 &&
           candidate_entry_calls == 0 && observe_entry_calls == 0);
#elif GPU_TEST_3D_FORCEWAKE_ENTRY
    assert(readonly_entry_calls == 0 && forcewake_entry_calls == 1 &&
           candidate_entry_calls == 0 && observe_entry_calls == 0);
#elif GPU_TEST_3D_CANDIDATE_ENTRY
    assert(readonly_entry_calls == 0 && forcewake_entry_calls == 0 &&
           candidate_entry_calls == 1 && observe_entry_calls == 0);
#elif GPU_TEST_3D_OBSERVE_ENTRY
    assert(readonly_entry_calls == 0 && forcewake_entry_calls == 0 &&
           candidate_entry_calls == 0 && observe_entry_calls == 1);
#elif GPU_TEST_3D_RCS_STORE_ENTRY
    assert(readonly_entry_calls == 0 && forcewake_entry_calls == 0 &&
           candidate_entry_calls == 0 && observe_entry_calls == 0);
#else
#error "A dedicated entry mode is required for this dispatch harness"
#endif
    return 0;
}
'''
            for mode in modes:
                cfile.write_text(
                    config
                    + "int acrn_gpu_3d_readonly_entry(void);\n"
                    + "int acrn_gpu_3d_forcewake_entry(void);\n"
                    + "int acrn_gpu_3d_candidate_entry(void);\n"
                    + "int acrn_gpu_3d_observe_entry(void);\n"
                    + "int acrn_gpu_3d_rcs_store_entry(void);\n"
                    + main
                    + dispatch_harness)
                subprocess.run(
                    [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                     f"-D{mode}=1", str(cfile), "-o", str(binary)],
                    check=True,
                )
                subprocess.run([str(binary)], check=True)

        entry_start = source.index("int acrn_gpu_3d_readonly_entry(void)")
        entry_end = source.index("int acrn_gpu_3d_forcewake_test(void)", entry_start)
        entry = source[entry_start:entry_end]
        for forbidden in (
            "startup_reset",
            "diagnose_forcewake",
            "diagnose_rcs_stop",
            "diagnose_rcs_tlb",
            "gpu_test_write",
            "execute_dma",
            "submit",
        ):
            self.assertNotIn(forbidden, entry)
        self.assertIn(
            "#if GPU_TEST_CUBE_ENTRY\n"
            "    (void)acrn_gpu_cube_entry();\n"
            "#elif GPU_TEST_3D_READONLY_ENTRY\n"
            "    (void)acrn_gpu_3d_readonly_entry();\n"
            "#elif GPU_TEST_3D_FORCEWAKE_ENTRY\n"
            "    (void)acrn_gpu_3d_forcewake_entry();\n"
            "#elif GPU_TEST_3D_CANDIDATE_ENTRY\n"
            "    (void)acrn_gpu_3d_candidate_entry();\n"
            "#elif GPU_TEST_3D_OBSERVE_ENTRY\n"
            "    (void)acrn_gpu_3d_observe_entry();\n"
            "#elif GPU_TEST_3D_RCS_STORE_ENTRY\n"
            "    (void)acrn_gpu_3d_rcs_store_entry();\n"
            "#else\n"
            "    uint32_t *framebuffer;", source)
        self.assertTrue(source.rstrip().endswith("#endif\n#endif\n#endif\n}"))

        harness = r'''
#include <assert.h>
typedef void (*i915_gpu_log_fn)(const char *);
static int log_set_calls, log_calls, init_calls, snapshot_calls;
static int init_result, snapshot_result;
static i915_gpu_log_fn installed_log;
void cst_puts(const char *s) { assert(s != 0); log_calls++; }
void i915_gpu_drv_set_log(i915_gpu_log_fn fn) {
    installed_log = fn;
    log_set_calls++;
}
int i915_gpu_drv_init(void) { init_calls++; return init_result; }
int acrn_gpu_3d_readonly_test(void) {
    snapshot_calls++;
    return snapshot_result;
}
int acrn_gpu_3d_readonly_entry(void);
int main(void) {
    init_result = -1;
    assert(acrn_gpu_3d_readonly_entry() == -1);
    assert(init_calls == 1 && snapshot_calls == 0);
    init_result = 0;
    snapshot_result = -7;
    assert(acrn_gpu_3d_readonly_entry() == -7);
    assert(init_calls == 2 && snapshot_calls == 1);
    snapshot_result = 0;
    assert(acrn_gpu_3d_readonly_entry() == 0);
    assert(init_calls == 3 && snapshot_calls == 2);
    assert(log_set_calls == 3 && installed_log == cst_puts);
    assert(log_calls == 3);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-3d-readonly-entry-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "entry.c", path / "entry"
            cfile.write_text(harness + entry)
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 str(cfile), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_forcewake_entry_is_wake_snapshot_only(self):
        source = (ROOT / "acrn_gpu_direct_test.c").read_text()
        start = source.index("int acrn_gpu_3d_forcewake_entry(void)")
        end = source.index("int acrn_gpu_3d_candidate_entry(void)", start)
        entry = source[start:end]
        for forbidden in (
            "startup_reset",
            "diagnose_rcs_stop",
            "diagnose_rcs_tlb",
            "diagnose_rcs_memory",
            "execute_dma",
            "submit",
        ):
            self.assertNotIn(forbidden, entry)
        self.assertIn("result = acrn_gpu_3d_forcewake_test();", entry)
        self.assertIn(
            "int i915_tkernel_3d_diagnose_forcewake(void)\n"
            "{\n    return tk3d_diagnose_wake(0);\n}",
            (ROOT / "i915_tkernel_3d_lib.c").read_text())
        self.assertIn(
            "} else {\n            gpu_log(\"I915_3D: GT + Render ACK acquired; "
            "powered RCS observation\\r\\n\");\n"
            "            result = tk3d_log_snapshot();",
            (ROOT / "i915_tkernel_3d_lib.c").read_text())

        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        harness = r'''
#include <assert.h>
typedef void (*i915_gpu_log_fn)(const char *);
static int log_set_calls, log_calls, init_calls, wake_calls, init_result, wake_result;
static i915_gpu_log_fn installed_log;
void cst_puts(const char *s) { assert(s != 0); log_calls++; }
void i915_gpu_drv_set_log(i915_gpu_log_fn fn) {
    installed_log = fn;
    log_set_calls++;
}
int i915_gpu_drv_init(void) { init_calls++; return init_result; }
int acrn_gpu_3d_forcewake_test(void) { wake_calls++; return wake_result; }
int acrn_gpu_3d_forcewake_entry(void);
int main(void) {
    init_result = -1;
    assert(acrn_gpu_3d_forcewake_entry() == -1);
    assert(init_calls == 1 && wake_calls == 0);
    init_result = 0;
    wake_result = -5;
    assert(acrn_gpu_3d_forcewake_entry() == -5);
    assert(init_calls == 2 && wake_calls == 1);
    wake_result = 0;
    assert(acrn_gpu_3d_forcewake_entry() == 0);
    assert(init_calls == 3 && wake_calls == 2);
    assert(log_set_calls == 3 && installed_log == cst_puts);
    assert(log_calls == 2);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-3d-forcewake-entry-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "entry.c", path / "entry"
            cfile.write_text(harness + entry)
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 str(cfile), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_candidate_entry_orders_wake_before_ram_candidate(self):
        source = (ROOT / "acrn_gpu_direct_test.c").read_text()
        start = source.index("int acrn_gpu_3d_candidate_entry(void)")
        end = source.index("int acrn_gpu_3d_observe_entry(void)", start)
        entry = source[start:end]
        for forbidden in (
            "startup_reset",
            "diagnose_rcs_stop",
            "diagnose_rcs_tlb",
            "diagnose_rcs_memory",
            "gpu_test_write",
            "execute_dma",
            "submit",
        ):
            self.assertNotIn(forbidden, entry)
        self.assertLess(
            entry.index("acrn_gpu_3d_forcewake_test();"),
            entry.index("i915_tkernel_3d_diagnose_rcs_smoke();"))
        self.assertIn(
            "/* Builds and verifies candidates in static RAM under the driver lock.\n"
            " * Requires initialized ADL-N with no retained engine state. No GPU submission. */",
            (ROOT / "i915_tkernel_3d_lib.h").read_text())

        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        harness = r'''
#include <assert.h>
typedef void (*i915_gpu_log_fn)(const char *);
static int log_set_calls, log_calls, init_calls, wake_calls, candidate_calls;
static int init_result, wake_result, candidate_result;
static i915_gpu_log_fn installed_log;
void cst_puts(const char *s) { assert(s != 0); log_calls++; }
void i915_gpu_drv_set_log(i915_gpu_log_fn fn) {
    installed_log = fn;
    log_set_calls++;
}
int i915_gpu_drv_init(void) { init_calls++; return init_result; }
int acrn_gpu_3d_forcewake_test(void) { wake_calls++; return wake_result; }
int i915_tkernel_3d_diagnose_rcs_smoke(void) {
    candidate_calls++;
    return candidate_result;
}
int acrn_gpu_3d_candidate_entry(void);
int main(void) {
    init_result = -1;
    assert(acrn_gpu_3d_candidate_entry() == -1);
    assert(init_calls == 1 && wake_calls == 0 && candidate_calls == 0);
    init_result = 0;
    wake_result = -4;
    assert(acrn_gpu_3d_candidate_entry() == -4);
    assert(init_calls == 2 && wake_calls == 1 && candidate_calls == 0);
    wake_result = 0;
    candidate_result = -6;
    assert(acrn_gpu_3d_candidate_entry() == -6);
    assert(init_calls == 3 && wake_calls == 2 && candidate_calls == 1);
    candidate_result = 0;
    assert(acrn_gpu_3d_candidate_entry() == 0);
    assert(init_calls == 4 && wake_calls == 3 && candidate_calls == 2);
    assert(log_set_calls == 4 && installed_log == cst_puts);
    assert(log_calls == 3);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-3d-candidate-entry-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "entry.c", path / "entry"
            cfile.write_text(harness + entry)
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 str(cfile), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_observe_entry_orders_guard_wake_memory_and_aborts(self):
        source = (ROOT / "acrn_gpu_direct_test.c").read_text()
        start = source.index("int acrn_gpu_3d_observe_entry(void)")
        end = source.index("int acrn_gpu_engine_readonly_test(void)", start)
        entry = source[start:end]
        for forbidden in (
            "startup_reset", "diagnose_rcs_stop", "diagnose_rcs_tlb",
            "diagnose_rcs_smoke", "gpu_test_write", "execute_dma",
            "submit", "set_display_mode", "shutdown",
        ):
            self.assertNotIn(forbidden, entry)
        self.assertIn("firmware quiescence/ownership NOT VERIFIED", entry)
        self.assertIn("execution DISABLED", entry)
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        harness = r'''
#include <assert.h>
#include <string.h>
typedef void (*i915_gpu_log_fn)(const char *);
static unsigned stage, failure, logs, observed;
static i915_gpu_log_fn installed_log;
void cst_puts(const char *s) {
    assert(s != 0);
    logs++;
    if (strstr(s, "OBSERVED:") != 0) observed++;
}
void i915_gpu_drv_set_log(i915_gpu_log_fn fn) { installed_log = fn; }
static int event(unsigned expected) {
    assert(++stage == expected);
    return stage == failure ? -(int)stage : 0;
}
int i915_gpu_drv_init(void) { return event(1); }
int i915_gpu_engine_attach_lifecycle(void) { return event(2); }
int acrn_gpu_3d_forcewake_test(void) { return event(3); }
int i915_tkernel_3d_diagnose_rcs_memory(void) { return event(4); }
int acrn_gpu_3d_observe_entry(void);
int main(void) {
    for (failure = 0; failure <= 4; failure++) {
        stage = logs = observed = 0;
        assert(acrn_gpu_3d_observe_entry() == -(int)failure);
        assert(stage == (failure == 0 ? 4 : failure));
        assert(installed_log == cst_puts);
        assert(logs == 1 && observed == (failure == 0));
    }
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-3d-observe-entry-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "entry.c", path / "entry"
            cfile.write_text(harness + entry)
            subprocess.run(
                [compiler, "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wframe-larger-than=1024",
                 "-c", "-o", str(path / "entry.o"), "-x", "c", "-"],
                input=(
                    "void cst_puts(const char *);\n"
                    "void i915_gpu_drv_set_log(void (*)(const char *));\n"
                    "int i915_gpu_drv_init(void);\n"
                    "int i915_gpu_engine_attach_lifecycle(void);\n"
                    "int acrn_gpu_3d_forcewake_test(void);\n"
                    "int i915_tkernel_3d_diagnose_rcs_memory(void);\n"
                    + entry), text=True, check=True)

    def test_diagnostic_tail_order_and_abort(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        source = (ROOT / "acrn_gpu_direct_test.c").read_text()
        tail = source[source.rindex("\tacrn_gpu_3d_readonly_test();"):]
        tail_lines = tail.rstrip().splitlines()
        self.assertEqual(tail_lines.pop(), "}")
        self.assertEqual(tail_lines.pop(), "#endif")
        tail = "static void run(void) {\n" + "\n".join(tail_lines)
        tail += "\n finished++;\n}\n"
        harness = r'''
#include <assert.h>
static unsigned events[8], count, finished, failure;
static int event(unsigned stage) {
    events[count++] = stage;
    return stage == failure ? -5 : 0;
}
static void cst_puts(const char *s) { (void)s; }
static void acrn_gpu_3d_readonly_test(void) { (void)event(1); }
static int acrn_gpu_3d_forcewake_test(void) { return event(2); }
static int i915_tkernel_3d_diagnose_rcs_smoke(void) { return event(3); }
#if GPU_TEST_ENABLE_RCS_STOP_PROBE
static int i915_tkernel_3d_diagnose_rcs_stop(void) { return event(4); }
#endif
#if GPU_TEST_ENABLE_RCS_TLB_PROBE
static int i915_tkernel_3d_diagnose_rcs_tlb(void) { return event(5); }
#endif
'''
        cases = r'''
int main(void) {
    unsigned expected[] = {1, 2, 3,
#if GPU_TEST_ENABLE_RCS_STOP_PROBE
        4,
#endif
#if GPU_TEST_ENABLE_RCS_TLB_PROBE
        5,
#endif
    };
    for (failure = 0; failure <= 5; failure++) {
        count = finished = 0;
        run();
        unsigned n = 0;
        while (n < sizeof(expected) / sizeof(expected[0])) {
            assert(events[n] == expected[n]);
            n++;
            if (expected[n - 1] == failure && failure != 1) break;
        }
        assert(count == n);
        assert(finished == (expected[n - 1] != failure || failure == 1));
    }
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-3d-tail-") as temp:
            cfile, binary = pathlib.Path(temp) / "test.c", pathlib.Path(temp) / "test"
            cfile.write_text(harness + tail + cases)
            for stop, tlb in ((0, 0), (0, 1), (1, 0), (1, 1)):
                subprocess.run(
                    [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                     "-DGPU_TEST_ENABLE_ENGINE_DIAGNOSTICS=1",
                     f"-DGPU_TEST_ENABLE_RCS_STOP_PROBE={stop}",
                     f"-DGPU_TEST_ENABLE_RCS_TLB_PROBE={tlb}",
                     str(cfile), "-o", str(binary)], check=True)
                subprocess.run([str(binary)], check=True)

    def test_gpu_run_failures_become_terminal_without_retry_or_release(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        require_start = source.index("static int tk3d_require_running(void)")
        require_end = source.index("\n}\n#endif", require_start) + 2
        finish_start = source.index("static int tk3d_finish_run(int result)")
        finish_end = source.index("\n}\n", finish_start) + 2
        execute_start = source.index("static int tk3d_execute_rcs_store(")
        execute_end = source.index("\nint i915_tkernel_3d_execute_rcs_store_once(", execute_start)
        executor = source[execute_start:execute_end]
        submit = "gpu_test_write_reg(&gpu_device, 0x2550U, 1U);"
        self.assertEqual(executor.count(submit), 1)
        self.assertLess(executor.index("attempted = 1;"),
                        executor.index("tk3d_prepare_rcs_smoke("))
        retained = executor.index("\nretained:\n")
        submit_offset = executor.index(submit)
        self.assertLess(submit_offset, retained)
        post_submit = executor[submit_offset:retained]
        for marker in (
                "triangle completion high dword mismatch",
                "RCS one-shot completion timeout",
                "goto retained;"):
            self.assertIn(marker, post_submit)
        self.assertIn("result = tk3d_verify_triangle_readback(dma, &memory);",
                      post_submit)
        retained_path = executor[retained:executor.index("\nout:", retained)]
        for forbidden in ("0x2550U, 1U", "ggtt_restore", "munmap(", "free(",
                          "i915_gpu_drv_shutdown("):
            self.assertNotIn(forbidden, retained_path)
        self.assertIn("if (result == 0)\n        result = tk3d_triangle_present",
                      retained_path)
        self.assertIn("if (result == 0)\n        result = tk3d_execute_second",
                      retained_path)
        self.assertIn("no retry, GGTT restore", retained_path)

        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#define I915_GPU_ENGINE_ERR_STATE -5
#define TK3D_REQUESTS 6U
#define TK3D_ROTATE_FRAMES 2U
#define TK3D_REPLAY_SLOTS 2U
enum tk3d_run_state {
    TK3D_RUN_FRESH,
    TK3D_RUN_RUNNING,
    TK3D_RUN_COMPLETE_RETAINED,
    TK3D_RUN_ERROR_RETAINED,
    TK3D_RUN_STOPPED_RETAINED
};
static struct {
    enum tk3d_run_state state;
    uint64_t generation;
    uint32_t completed_frame;
    int result;
} tk3d_run;
static struct { uint32_t frame; } tk3d_csb_tracker;
static uint32_t tk3d_replay_archived;
static uint64_t current_generation;
static int replay_error;
static unsigned log_count, replay_checks;
static uint64_t i915_gpu_drv_get_generation(void) { return current_generation; }
static void gpu_log(const char *message) { (void)message; log_count++; }
static void gpu_engine_log_hex(const char *message, uint32_t value) {
    (void)message; (void)value;
}
static int tk3d_check_replay_record(uint32_t frame, uint32_t presented) {
    (void)frame; (void)presented; replay_checks++; return replay_error;
}
''' + source[require_start:require_end] + "\n" + source[finish_start:finish_end] + r'''
int main(void) {
    static const int injected[] = {-3, -4, -7, -8};
    unsigned i;
    for (i = 0U; i < sizeof(injected) / sizeof(injected[0]); i++) {
        memset(&tk3d_run, 0, sizeof(tk3d_run));
        current_generation = 9U;
        tk3d_run.state = TK3D_RUN_RUNNING;
        tk3d_run.generation = current_generation;
        tk3d_csb_tracker.frame = i + 1U;
        tk3d_run.completed_frame = 0U;
        replay_checks = 0U;
        assert(tk3d_finish_run(injected[i]) == injected[i]);
        assert(tk3d_run.state == TK3D_RUN_ERROR_RETAINED);
        assert(tk3d_run.result == injected[i]);
        assert(tk3d_run.completed_frame == i + 1U);
        assert(tk3d_require_running() == I915_GPU_ENGINE_ERR_STATE);
        assert(tk3d_finish_run(0) == I915_GPU_ENGINE_ERR_STATE);
        assert(tk3d_run.state == TK3D_RUN_ERROR_RETAINED);
        assert(tk3d_run.result == injected[i]);
    }

    memset(&tk3d_run, 0, sizeof(tk3d_run));
    current_generation = 9U;
    tk3d_run.state = TK3D_RUN_RUNNING;
    tk3d_run.generation = current_generation;
    tk3d_csb_tracker.frame = TK3D_REQUESTS;
    tk3d_replay_archived = TK3D_REQUESTS - TK3D_ROTATE_FRAMES - TK3D_REPLAY_SLOTS;
    replay_error = -8;
    assert(tk3d_finish_run(0) == I915_GPU_ENGINE_ERR_STATE);
    assert(tk3d_run.state == TK3D_RUN_ERROR_RETAINED);
    assert(tk3d_run.result == I915_GPU_ENGINE_ERR_STATE);
    assert(replay_checks == 1U);
    assert(tk3d_require_running() == I915_GPU_ENGINE_ERR_STATE);

    memset(&tk3d_run, 0, sizeof(tk3d_run));
    replay_error = 0;
    tk3d_run.state = TK3D_RUN_RUNNING;
    tk3d_run.generation = current_generation;
    tk3d_csb_tracker.frame = TK3D_REQUESTS;
    tk3d_replay_archived = TK3D_REQUESTS - TK3D_ROTATE_FRAMES - TK3D_REPLAY_SLOTS;
    assert(tk3d_finish_run(0) == 0);
    assert(tk3d_run.state == TK3D_RUN_COMPLETE_RETAINED);
    assert(tk3d_require_running() == I915_GPU_ENGINE_ERR_STATE);
    assert(tk3d_finish_run(-8) == I915_GPU_ENGINE_ERR_STATE);
    assert(tk3d_run.state == TK3D_RUN_COMPLETE_RETAINED);
    assert(tk3d_run.result == 0);

    assert(log_count != 0U);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-3d-terminal-") as temp:
            cfile, binary = pathlib.Path(temp) / "test.c", pathlib.Path(temp) / "test"
            cfile.write_text(harness)
            subprocess.run(
                [compiler, "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
