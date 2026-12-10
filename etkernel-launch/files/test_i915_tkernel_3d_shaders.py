import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET


SCRIPT = Path(__file__).with_name("build_i915_tkernel_3d_shaders.py")
SPEC = importlib.util.spec_from_file_location("shader_build", SCRIPT)
shader_build = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(shader_build)
HOST = os.environ.get("I915_3D_SHADER_HOST")
MESA = os.environ.get("I915_3D_MESA_SOURCE")
ROOT = SCRIPT.parent


def classify_batch_masks(mesa, words, masks):
    """Classify unmarked bits by XML coverage, not hardware validity."""
    spec = importlib.util.spec_from_file_location(
        "batch_intel_genxml", mesa / "src/intel/genxml/intel_genxml.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = module.GenXml(mesa / "src/intel/genxml/gen12.xml", import_xml=True).et.getroot()
    structs = {node.attrib["name"]: node for node in root.findall("struct")}
    commands = []
    for node in root.findall("instruction"):
        value, mask = 0, 0
        for field in node.findall("field"):
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            if (start >= 16 or (field.attrib["name"] == "DWord Length" and
                               "length" in node.attrib)) and end < 32 and "default" in field.attrib:
                bits = ((1 << (end - start + 1)) - 1) << start
                mask |= bits
                value |= int(field.attrib["default"], 0) << start
        if mask:
            commands.append((node, value, mask))

    def fields(node, limit, base=0, prefix=""):
        for child in node:
            if child.tag == "group":
                start = base + int(child.attrib["start"])
                size, count = int(child.attrib["size"]), int(child.attrib["count"])
                if count == 0:
                    if size <= 0 or (limit - start) % size:
                        raise ValueError("incomplete variable XML group")
                    count = max(0, (limit - start) // size)
                for index in range(count):
                    yield from fields(child, limit, start + size * index,
                                      prefix + f"[{index}].")
            elif child.tag == "field":
                start = base + int(child.attrib["start"])
                end = base + int(child.attrib["end"])
                if end >= limit:
                    if (node.attrib.get("name") == "3DPRIMITIVE" and limit == 224 and
                            child.attrib["name"].startswith("Extended Parameter ")):
                        continue
                    raise ValueError(f"field exceeds packet: {child.attrib['name']}")
                name = prefix + child.attrib["name"]
                if child.attrib["type"] in structs:
                    yield from fields(structs[child.attrib["type"]], end + 1, start, name + ".")
                else:
                    yield name, ((1 << (end - start + 1)) - 1) << start

    if len(words) != len(masks):
        raise ValueError("word/mask lengths differ")
    if any(value < 0 or value > 0xffffffff for value in (*words, *masks)):
        raise ValueError("words and masks must be uint32")
    result, offset = [], 0
    while offset < len(words):
        matches = [(node, mask.bit_count()) for node, value, mask in commands
                   if words[offset] & mask == value]
        if not matches:
            raise ValueError(f"unknown packet at {offset}")
        best = max(score for _, score in matches)
        matches = [node for node, score in matches if score == best]
        if len(matches) != 1:
            raise ValueError(f"ambiguous packet at {offset}")
        node = matches[0]
        if node.attrib["name"] == "3DPRIMITIVE" and words[offset] & (1 << 11):
            raise ValueError("extended primitive is outside this fixed profile")
        length = int(node.attrib.get("length", "0"))
        if not length:
            length = (words[offset] & 0xff) + int(node.attrib.get("bias", "2"))
        if offset + length > len(words):
            raise ValueError(f"truncated packet at {offset}")
        known = sum(masks[offset + i] << (32 * i) for i in range(length))
        missing = ((1 << (32 * length)) - 1) ^ known
        coverage, gaps = 0, []
        for name, bits in fields(node, length * 32):
            coverage |= bits
            if missing & bits:
                gaps.append((name, (missing & bits).bit_count()))
        result.append({
            "offset": offset, "name": node.attrib["name"], "length": length,
            "field_unmarked_bits": (missing & coverage).bit_count(),
            "unassigned_bits": (missing & ~coverage).bit_count(),
            "fields": gaps,
        })
        offset += length
    return result


def run_state_test(directory, metadata_header=None, msaa_metadata_header=None):
    source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
    engine = (ROOT / "i915_gpu_engine.c").read_text()
    shader = source[source.index("static int tk3d_rcs_shader_fields("):
                    source.index("static uint32_t tk3d_staging_offset(")]
    gates = source[source.index("static uint32_t tk3d_smoke_missing(void)"):
                   source.index("static void tk3d_log_missing_dependencies(")]
    overlap = engine[engine.index("static int gpu_engine_lrc_overlap("):
                     engine.index("static int gpu_engine_blt_batch_expected(")]
    planner = engine[engine.index("    int i915_gpu_engine_plan_dma_memory("):
                     engine.index("static int gpu_engine_stolen_bounds(")]
    render_target = source[source.index("static int tk3d_rcs_render_target("):
                           source.index("static int tk3d_rcs_completion_binding(")]
    completion_source = source[source.index("static int tk3d_rcs_completion_binding("):
                               source.index("int i915_tkernel_3d_evaluate_rcs_completion_slot(")]
    context_pool_source = source[source.index("int i915_tkernel_3d_init_rcs_context_id_pool("):
                                 source.index("static int tk3d_rcs_descriptor(")]
    layout_source = source[source.index("static int tk3d_rcs_shader_layout("):
                           source.index("static int tk3d_rcs_shader_fields(")]
    binding_source = source[source.index("static int tk3d_rcs_binding_fields("):
                            source.index("static int tk3d_rcs_shader_layout(")]
    base_source = source[source.index("static int tk3d_rcs_base_fields("):
                         source.index("static int tk3d_rcs_binding_fields(")]
    sync_source = source[source.index("static int tk3d_rcs_sba_sync_fields("):
                         source.index("static int tk3d_rcs_base_fields(")]
    sync_candidate_source = source[source.index("static int tk3d_rcs_sba_sync_candidate("):
                                   source.index("static int tk3d_rcs_sba_sync_fields(")]
    data_offset = source[source.index("static uint32_t tk3d_rcs_data_offset("):
                         source.index("static int tk3d_smoke_validate(")]
    graphics_request = source[source.index("static int tk3d_rcs_graphics_ppgtt_request("):
                              source.index("static int tk3d_rcs_sba_sync_candidate(")]
    payload_source = source[source.index("static int tk3d_rcs_graphics_payload("):
                            source.index("static int tk3d_rcs_graphics_ppgtt_request(")]
    surface_source = source[source.index("static int tk3d_rcs_surface_fields("):
                            source.index("static int tk3d_rcs_graphics_payload(")]
    mocs = engine[engine.index("int i915_gpu_engine_build_mocs("):
                  engine.index("static uint32_t gpu_engine_mocs_offset(")]
    ppgtt_source = engine[engine.index("static int gpu_engine_ppgtt_validate_request("):
                          engine.index("int i915_gpu_engine_plan_init_ppgtt(")]
    header = (f'#include "{metadata_header}"\n' if metadata_header else r'''
static const struct i915_tkernel_3d_rcs_shader_metadata
i915_tkernel_3d_offline_metadata = {
    2, 0x46d2, 120, 80, 2, 1, 1, 0, 112, 3, 64, 2, 2, 0, 546, 64, 1, 0,
    2, 1, 0, 0, 0
};
''')
    if msaa_metadata_header:
        header += f'#include "{Path(msaa_metadata_header).name}"\n'
    code = []
    sizes = ({stage: json.loads((Path(metadata_header).parent /
                                 "metadata.json").read_text())[stage]["program_size"]
              for stage in ("vs", "ps")} if metadata_header else {"vs": 80, "ps": 112})
    for stage, size in sizes.items():
        data = ((Path(metadata_header).parent / f"{stage}.bin").read_bytes()
                if metadata_header else bytes(range(size)))
        code.append(f"static const unsigned char payload_{stage}[] = {{" +
                    ",".join(str(byte) for byte in data) + "};\n")
    header += "".join(code)
    harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include "i915_tkernel_3d_lib.h"
#define GPU_TEST_DEVICE_ADL_N 0x46D2U
#define GPU_TEST_VENDOR_INTEL 0x8086U
#define GPU_TEST_PAGE_SIZE 4096U
static unsigned log_count;
static void gpu_log(const char *text) { assert(text != NULL); log_count++; }
'''
    checks = r'''
static struct i915_tkernel_3d_rcs_viewport_payload viewport_payload;
static struct i915_tkernel_3d_rcs_clip_fields clip;
static struct i915_tkernel_3d_rcs_raster_fields raster;
static struct i915_tkernel_3d_rcs_raster_fields raster_msaa2;
static struct i915_tkernel_3d_rcs_sample_fields sample;
static struct i915_tkernel_3d_rcs_sample_fields sample_msaa2;
static struct i915_tkernel_3d_rcs_drawing_fields drawing;
static struct i915_tkernel_3d_rcs_sbe_fields sbe;
static struct i915_tkernel_3d_rcs_depth_fields depth;
static struct i915_tkernel_3d_rcs_wm_fields wm;
static struct i915_tkernel_3d_rcs_inactive_fields inactive;
static struct i915_tkernel_3d_rcs_binding_fragment binding_fragment;
static void check_binding_fragment(void) {
    struct i915_gpu_engine_memory_plan memory;
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    static struct i915_tkernel_3d_rcs_binding_fields binding, saved_binding;
    static struct i915_tkernel_3d_rcs_inactive_fields constants;
    static struct i915_tkernel_3d_rcs_binding_fragment saved;
    static union {
        struct i915_tkernel_3d_rcs_binding_fragment fragment;
        unsigned char bytes[sizeof(constants) + sizeof(binding_fragment)];
    } alias, alias_saved;
    void *objects[2] = { &constants, &binding };
    size_t sizes[2] = { sizeof(constants), sizeof(binding) };
    unsigned object, i, bit, before;
    uint32_t word;
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    assert(i915_tkernel_3d_build_rcs_inactive_fields(&metadata, &constants) == 0);
    assert(i915_tkernel_3d_build_rcs_binding_fields(&memory, &metadata, &binding) == 0);
    saved_binding = binding;
#define BIND_BUILD(m,s,c,b,o) i915_tkernel_3d_build_rcs_binding_fragment(m,s,c,b,o)
#define BIND_VERIFY(m,s,c,b,o) i915_tkernel_3d_verify_rcs_binding_fragment(m,s,c,b,o)
    assert(BIND_BUILD(&memory, &metadata, &constants, &binding, &binding_fragment) == 0);
    saved = binding_fragment;
    assert(sizeof(binding_fragment) == 248);
    assert(binding_fragment.missing_dependencies == 0x3f && !binding_fragment.execution_permitted);
    for (i = 0; i < sizeof(binding_fragment); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&binding_fragment + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&binding_fragment + i, &word, 4);
            before = log_count;
            assert(BIND_VERIFY(&memory, &metadata, &constants, &binding, &binding_fragment) == -1);
            assert(log_count > before);
            binding_fragment = saved;
        }
    }
    for (object = 0; object < 2; object++) {
        for (i = 0; i < sizes[object]; i += 4) {
            memcpy(&word, (unsigned char *)objects[object] + i, 4);
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
            before = log_count;
            assert(BIND_BUILD(&memory, &metadata, &constants, &binding, &binding_fragment) == -1);
            assert(BIND_VERIFY(&memory, &metadata, &constants, &binding, &binding_fragment) == -1);
            assert(log_count > before && !memcmp(&binding_fragment, &saved, sizeof(saved)));
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
        }
    }
    for (object = 0; object < 5; object++) {
        assert(BIND_BUILD(object == 0 ? NULL : &memory, object == 1 ? NULL : &metadata,
            object == 2 ? NULL : &constants, object == 3 ? NULL : &binding,
            object == 4 ? NULL : &binding_fragment) == -1);
        assert(BIND_VERIFY(object == 0 ? NULL : &memory, object == 1 ? NULL : &metadata,
            object == 2 ? NULL : &constants, object == 3 ? NULL : &binding,
            object == 4 ? NULL : &binding_fragment) == -1);
    }
    assert(!memcmp(&binding_fragment, &saved, sizeof(saved)));
    for (object = 0; object < 4; object++) {
        for (i = 0; i <= 4; i += 4) {
            const void *overlap = alias.bytes + i;
            memset(&alias, 0xa5, sizeof(alias));
            alias_saved = alias;
            assert(BIND_BUILD(object == 0 ? overlap : &memory, object == 1 ? overlap : &metadata,
                object == 2 ? overlap : &constants, object == 3 ? overlap : &binding,
                &alias.fragment) == -1);
            assert(BIND_VERIFY(object == 0 ? overlap : &memory, object == 1 ? overlap : &metadata,
                object == 2 ? overlap : &constants, object == 3 ? overlap : &binding,
                &alias.fragment) == -1);
            assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
    assert(i915_gpu_engine_plan_dma_memory(0x04000000U, 65536U, &memory) == 0);
    assert(BIND_BUILD(&memory, &metadata, &constants, &binding, &binding_fragment) == -1);
    assert(BIND_VERIFY(&memory, &metadata, &constants, &binding, &binding_fragment) == -1);
    assert(!memcmp(&binding_fragment, &saved, sizeof(saved)));
    assert(i915_tkernel_3d_build_rcs_binding_fields(&memory, &metadata, &binding) == 0);
    assert(BIND_BUILD(&memory, &metadata, &constants, &binding, &binding_fragment) == 0);
    assert(BIND_VERIFY(&memory, &metadata, &constants, &binding, &binding_fragment) == 0);
    assert(binding_fragment.words[7] == 0x0461f806);
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    binding = saved_binding;
    assert(BIND_BUILD(&memory, &metadata, &constants, &binding, &binding_fragment) == 0);
    assert(!memcmp(&binding_fragment, &saved, sizeof(saved)));
#undef BIND_BUILD
#undef BIND_VERIFY
}
static void check_inactive_fields(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    struct i915_tkernel_3d_rcs_shader_metadata saved_metadata = metadata;
    static struct i915_tkernel_3d_rcs_inactive_fields saved;
    static union {
        struct i915_tkernel_3d_rcs_inactive_fields fields;
        unsigned char bytes[sizeof(metadata) + sizeof(inactive)];
    } alias, saved_alias;
    unsigned i, bit, before;
    uint32_t word;
    assert(i915_tkernel_3d_build_rcs_inactive_fields(&metadata, &inactive) == 0);
    saved = inactive;
    assert(sizeof(inactive) == 416);
    assert(I915_TKERNEL_3D_RCS_INACTIVE_HS == 0);
    assert(I915_TKERNEL_3D_RCS_INACTIVE_TE == 9);
    assert(I915_TKERNEL_3D_RCS_INACTIVE_DS == 13);
    assert(I915_TKERNEL_3D_RCS_INACTIVE_GS == 24);
    assert(I915_TKERNEL_3D_RCS_INACTIVE_STREAMOUT == 34);
    assert(I915_TKERNEL_3D_RCS_INACTIVE_DWORDS == 39);
    assert(inactive.missing_dependencies == 0x3f && !inactive.execution_permitted);
    for (i = 0; i < sizeof(inactive); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&inactive + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&inactive + i, &word, 4);
            before = log_count;
            assert(i915_tkernel_3d_verify_rcs_inactive_fields(&metadata, &inactive) == -1);
            assert(log_count > before);
            inactive = saved;
        }
    }
    for (i = 0; i < sizeof(metadata); i += 4) {
        word = 0xffffffffU;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        before = log_count;
        assert(i915_tkernel_3d_build_rcs_inactive_fields(&metadata, &inactive) == -1);
        assert(i915_tkernel_3d_verify_rcs_inactive_fields(&metadata, &inactive) == -1);
        assert(log_count > before);
        assert(!memcmp(&inactive, &saved, sizeof(inactive)));
        metadata = saved_metadata;
    }
    assert(i915_tkernel_3d_build_rcs_inactive_fields(NULL, &inactive) == -1);
    assert(i915_tkernel_3d_build_rcs_inactive_fields(&metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_inactive_fields(NULL, &inactive) == -1);
    assert(i915_tkernel_3d_verify_rcs_inactive_fields(&metadata, NULL) == -1);
    for (i = 0; i <= 4; i += 4) {
        const struct i915_tkernel_3d_rcs_shader_metadata *m;
        memset(&alias, 0xa5, sizeof(alias));
        memcpy(alias.bytes + i, &metadata, sizeof(metadata));
        m = (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i);
        saved_alias = alias;
        assert(i915_tkernel_3d_build_rcs_inactive_fields(m, &alias.fields) == -1);
        assert(i915_tkernel_3d_verify_rcs_inactive_fields(m, &alias.fields) == -1);
        assert(!memcmp(&alias, &saved_alias, sizeof(alias)));
    }
    metadata.vs_grf_start = 31;
    assert(i915_tkernel_3d_build_rcs_inactive_fields(&metadata, &inactive) == 0);
    assert(!memcmp(&inactive, &saved, sizeof(inactive)));
}
static void check_wm_fields(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    struct i915_tkernel_3d_rcs_shader_metadata saved_metadata = metadata;
    static struct i915_tkernel_3d_rcs_wm_fields saved;
    static union {
        struct i915_tkernel_3d_rcs_wm_fields wm;
        unsigned char bytes[sizeof(metadata) + sizeof(wm)];
    } alias, saved_alias;
    unsigned i, bit, before;
    uint32_t word;
    assert(i915_tkernel_3d_build_rcs_wm_fields(&metadata, &wm) == 0);
    assert(wm.words[1] == 0x44U);
    saved = wm;
    assert(sizeof(wm) == 120);
    assert(wm.missing_dependencies == 0x3f && !wm.execution_permitted);
    for (i = 0; i < sizeof(wm); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&wm + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&wm + i, &word, 4);
            before = log_count;
            assert(i915_tkernel_3d_verify_rcs_wm_fields(&metadata, &wm) == -1);
            assert(log_count > before);
            wm = saved;
        }
    }
    for (i = 0; i < sizeof(metadata); i += 4) {
        word = 0xffffffffU;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        before = log_count;
        assert(i915_tkernel_3d_build_rcs_wm_fields(&metadata, &wm) == -1);
        assert(i915_tkernel_3d_verify_rcs_wm_fields(&metadata, &wm) == -1);
        assert(log_count > before);
        assert(!memcmp(&wm, &saved, sizeof(wm)));
        metadata = saved_metadata;
    }
    assert(i915_tkernel_3d_build_rcs_wm_fields(NULL, &wm) == -1);
    assert(i915_tkernel_3d_build_rcs_wm_fields(&metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_wm_fields(NULL, &wm) == -1);
    assert(i915_tkernel_3d_verify_rcs_wm_fields(&metadata, NULL) == -1);
    for (i = 0; i <= 4; i += 4) {
        const struct i915_tkernel_3d_rcs_shader_metadata *m;
        memset(&alias, 0xa5, sizeof(alias));
        memcpy(alias.bytes + i, &metadata, sizeof(metadata));
        m = (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i);
        saved_alias = alias;
        assert(i915_tkernel_3d_build_rcs_wm_fields(m, &alias.wm) == -1);
        assert(i915_tkernel_3d_verify_rcs_wm_fields(m, &alias.wm) == -1);
        assert(!memcmp(&alias, &saved_alias, sizeof(alias)));
    }
    metadata.vs_grf_start = 31;
    assert(i915_tkernel_3d_build_rcs_wm_fields(&metadata, &wm) == 0);
    assert(!memcmp(&wm, &saved, sizeof(wm)));
    metadata = saved_metadata;
    metadata.profile_version = 3U;
    metadata.vs_program_bytes = 112U;
    metadata.ps_program_bytes = 304U;
    metadata.ps_kernel_offset16 = 128U;
    metadata.ps_extra_input_flags = 1U;
    metadata.vs_vue_num_slots = 3U;
    metadata.vs_color_slot = 2U;
    metadata.ps_num_varying_inputs = 1U;
    metadata.ps_barycentric_interp_modes = 1U;
    assert(i915_tkernel_3d_build_rcs_wm_fields(&metadata, &wm) == 0);
    assert(wm.words[1] == 0x844U);
    assert(i915_tkernel_3d_verify_rcs_wm_fields(&metadata, &wm) == 0);
    wm.words[1] ^= 0x800U;
    assert(i915_tkernel_3d_verify_rcs_wm_fields(&metadata, &wm) == -1);
}
static void check_depth_fields(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    struct i915_tkernel_3d_rcs_shader_metadata saved_metadata = metadata;
    static struct i915_tkernel_3d_rcs_depth_fields saved;
    static union {
        struct i915_tkernel_3d_rcs_depth_fields depth;
        unsigned char bytes[sizeof(metadata) + sizeof(depth)];
    } alias, saved_alias;
    unsigned i, bit, before;
    uint32_t word;
    assert(i915_tkernel_3d_build_rcs_depth_fields(&metadata, &depth) == 0);
    saved = depth;
    assert(sizeof(depth) == 264);
    assert(depth.missing_dependencies == 0x3f && !depth.execution_permitted);
    for (i = 0; i < sizeof(depth); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&depth + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&depth + i, &word, 4);
            before = log_count;
            assert(i915_tkernel_3d_verify_rcs_depth_fields(&metadata, &depth) == -1);
            assert(log_count > before);
            depth = saved;
        }
    }
    for (i = 0; i < sizeof(metadata); i += 4) {
        word = 0xffffffffU;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        before = log_count;
        assert(i915_tkernel_3d_build_rcs_depth_fields(&metadata, &depth) == -1);
        assert(i915_tkernel_3d_verify_rcs_depth_fields(&metadata, &depth) == -1);
        assert(log_count > before);
        assert(!memcmp(&depth, &saved, sizeof(depth)));
        metadata = saved_metadata;
    }
    assert(i915_tkernel_3d_build_rcs_depth_fields(NULL, &depth) == -1);
    assert(i915_tkernel_3d_build_rcs_depth_fields(&metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_depth_fields(NULL, &depth) == -1);
    assert(i915_tkernel_3d_verify_rcs_depth_fields(&metadata, NULL) == -1);
    for (i = 0; i <= 4; i += 4) {
        const struct i915_tkernel_3d_rcs_shader_metadata *m;
        memset(&alias, 0xa5, sizeof(alias));
        memcpy(alias.bytes + i, &metadata, sizeof(metadata));
        m = (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i);
        saved_alias = alias;
        assert(i915_tkernel_3d_build_rcs_depth_fields(m, &alias.depth) == -1);
        assert(i915_tkernel_3d_verify_rcs_depth_fields(m, &alias.depth) == -1);
        assert(!memcmp(&alias, &saved_alias, sizeof(alias)));
    }
    metadata.vs_grf_start = 31;
    assert(i915_tkernel_3d_build_rcs_depth_fields(&metadata, &depth) == 0);
    assert(!memcmp(&depth, &saved, sizeof(depth)));
}
static void check_sbe_fields(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    struct i915_tkernel_3d_rcs_shader_metadata saved_metadata = metadata;
    static struct i915_tkernel_3d_rcs_sbe_fields saved;
    static union {
        struct i915_tkernel_3d_rcs_sbe_fields sbe;
        unsigned char bytes[sizeof(metadata) + sizeof(sbe)];
    } alias, saved_alias;
    unsigned i, bit, before;
    uint32_t word;
    assert(i915_tkernel_3d_build_rcs_sbe_fields(&metadata, &sbe) == 0);
    saved = sbe;
    assert(sizeof(sbe) == 144);
    assert(sbe.missing_dependencies == 0x3f && !sbe.execution_permitted);
    for (i = 0; i < sizeof(sbe); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&sbe + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&sbe + i, &word, 4);
            before = log_count;
            assert(i915_tkernel_3d_verify_rcs_sbe_fields(&metadata, &sbe) == -1);
            assert(log_count > before);
            sbe = saved;
        }
    }
    for (i = 0; i < sizeof(metadata); i += 4) {
        word = 0xffffffffU;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        before = log_count;
        assert(i915_tkernel_3d_build_rcs_sbe_fields(&metadata, &sbe) == -1);
        assert(i915_tkernel_3d_verify_rcs_sbe_fields(&metadata, &sbe) == -1);
        assert(log_count > before);
        assert(!memcmp(&sbe, &saved, sizeof(sbe)));
        metadata = saved_metadata;
    }
    assert(i915_tkernel_3d_build_rcs_sbe_fields(NULL, &sbe) == -1);
    assert(i915_tkernel_3d_build_rcs_sbe_fields(&metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_sbe_fields(NULL, &sbe) == -1);
    assert(i915_tkernel_3d_verify_rcs_sbe_fields(&metadata, NULL) == -1);
    for (i = 0; i <= 4; i += 4) {
        const struct i915_tkernel_3d_rcs_shader_metadata *m;
        memset(&alias, 0xa5, sizeof(alias));
        memcpy(alias.bytes + i, &metadata, sizeof(metadata));
        m = (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i);
        saved_alias = alias;
        assert(i915_tkernel_3d_build_rcs_sbe_fields(m, &alias.sbe) == -1);
        assert(i915_tkernel_3d_verify_rcs_sbe_fields(m, &alias.sbe) == -1);
        assert(!memcmp(&alias, &saved_alias, sizeof(alias)));
    }
    metadata.vs_grf_start = 31;
    assert(i915_tkernel_3d_build_rcs_sbe_fields(&metadata, &sbe) == 0);
    assert(!memcmp(&sbe, &saved, sizeof(sbe)));
}
static void check_drawing_fields(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    struct i915_tkernel_3d_rcs_shader_metadata saved_metadata = metadata;
    static struct i915_tkernel_3d_rcs_drawing_fields saved;
    static union {
        struct i915_tkernel_3d_rcs_drawing_fields drawing;
        unsigned char bytes[sizeof(metadata) + sizeof(drawing)];
    } alias, saved_alias;
    unsigned i, bit, before;
    uint32_t word;
    assert(i915_tkernel_3d_build_rcs_drawing_fields(&metadata, &drawing) == 0);
    saved = drawing;
    assert(sizeof(drawing) == 40);
    assert(drawing.missing_dependencies == 0x3f && !drawing.execution_permitted);
    for (i = 0; i < sizeof(drawing); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&drawing + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&drawing + i, &word, 4);
            before = log_count;
            assert(i915_tkernel_3d_verify_rcs_drawing_fields(&metadata, &drawing) == -1);
            assert(log_count > before);
            drawing = saved;
        }
    }
    for (i = 0; i < sizeof(metadata); i += 4) {
        word = 0xffffffffU;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        assert(i915_tkernel_3d_build_rcs_drawing_fields(&metadata, &drawing) == -1);
        assert(i915_tkernel_3d_verify_rcs_drawing_fields(&metadata, &drawing) == -1);
        assert(!memcmp(&drawing, &saved, sizeof(drawing)));
        metadata = saved_metadata;
    }
    assert(i915_tkernel_3d_build_rcs_drawing_fields(NULL, &drawing) == -1);
    assert(i915_tkernel_3d_build_rcs_drawing_fields(&metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_drawing_fields(NULL, &drawing) == -1);
    assert(i915_tkernel_3d_verify_rcs_drawing_fields(&metadata, NULL) == -1);
    for (i = 0; i <= 4; i += 4) {
        const struct i915_tkernel_3d_rcs_shader_metadata *m;
        memset(&alias, 0xa5, sizeof(alias));
        memcpy(alias.bytes + i, &metadata, sizeof(metadata));
        m = (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i);
        saved_alias = alias;
        assert(i915_tkernel_3d_build_rcs_drawing_fields(m, &alias.drawing) == -1);
        assert(i915_tkernel_3d_verify_rcs_drawing_fields(m, &alias.drawing) == -1);
        assert(!memcmp(&alias, &saved_alias, sizeof(alias)));
    }
    metadata.vs_grf_start = 31;
    assert(i915_tkernel_3d_build_rcs_drawing_fields(&metadata, &drawing) == 0);
    assert(!memcmp(&drawing, &saved, sizeof(drawing)));
}
static void check_sample_fields(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    struct i915_tkernel_3d_rcs_shader_metadata saved_metadata = metadata;
    static struct i915_tkernel_3d_rcs_sample_fields saved;
    static union {
        struct i915_tkernel_3d_rcs_sample_fields sample;
        unsigned char bytes[sizeof(metadata) + sizeof(sample)];
    } alias, saved_alias;
    unsigned i, bit, before;
    uint32_t word;
    static struct i915_tkernel_3d_rcs_sample_fragment fragment_msaa2;
    assert(i915_tkernel_3d_build_rcs_sample_fields(&metadata, &sample) == 0);
    saved = sample;
    assert(sizeof(sample) == 112);
    assert(sample.missing_dependencies == 0x3f && !sample.execution_permitted);
    for (i = 0; i < sizeof(sample); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&sample + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&sample + i, &word, 4);
            before = log_count;
            assert(i915_tkernel_3d_verify_rcs_sample_fields(&metadata, &sample) == -1);
            assert(log_count > before);
            sample = saved;
        }
    }
    for (i = 0; i < sizeof(metadata); i += 4) {
        word = 0xffffffffU;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        before = log_count;
        assert(i915_tkernel_3d_build_rcs_sample_fields(&metadata, &sample) == -1);
        assert(i915_tkernel_3d_verify_rcs_sample_fields(&metadata, &sample) == -1);
        assert(log_count > before);
        assert(!memcmp(&sample, &saved, sizeof(sample)));
        metadata = saved_metadata;
    }
    assert(i915_tkernel_3d_build_rcs_sample_fields(NULL, &sample) == -1);
    assert(i915_tkernel_3d_build_rcs_sample_fields(&metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_sample_fields(NULL, &sample) == -1);
    assert(i915_tkernel_3d_verify_rcs_sample_fields(&metadata, NULL) == -1);
    for (i = 0; i <= 4; i += 4) {
        const struct i915_tkernel_3d_rcs_shader_metadata *m;
        memset(&alias, 0xa5, sizeof(alias));
        memcpy(alias.bytes + i, &metadata, sizeof(metadata));
        m = (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i);
        saved_alias = alias;
        assert(i915_tkernel_3d_build_rcs_sample_fields(m, &alias.sample) == -1);
        assert(i915_tkernel_3d_verify_rcs_sample_fields(m, &alias.sample) == -1);
        assert(!memcmp(&alias, &saved_alias, sizeof(alias)));
    }
    metadata.vs_grf_start = 31;
    assert(i915_tkernel_3d_build_rcs_sample_fields(&metadata, &sample) == 0);
    assert(!memcmp(&sample, &saved, sizeof(sample)));
    assert(i915_tkernel_3d_build_rcs_msaa2_sample_fields(&metadata, &sample_msaa2) == 0);
    assert(i915_tkernel_3d_verify_rcs_msaa2_sample_fields(&metadata, &sample_msaa2) == 0);
    assert(sample_msaa2.words[0][1] == 2U);
    assert(sample_msaa2.words[1][1] == 3U);
    assert(sample_msaa2.missing_dependencies == 0x3fU &&
           sample_msaa2.execution_permitted == 0U);
    assert(i915_tkernel_3d_build_rcs_sample_fragment(&metadata, &sample_msaa2,
        &fragment_msaa2) == 0);
    assert(fragment_msaa2.words[10] == 2U && fragment_msaa2.words[12] == 3U);
    word = sample_msaa2.words[0][1];
    sample_msaa2.words[0][1] = 0U;
    assert(i915_tkernel_3d_verify_rcs_msaa2_sample_fields(&metadata,
        &sample_msaa2) == -1);
    sample_msaa2.words[0][1] = word;
    word = sample_msaa2.words[1][1];
    sample_msaa2.words[1][1] = 1U;
    assert(i915_tkernel_3d_verify_rcs_msaa2_sample_fields(&metadata,
        &sample_msaa2) == -1);
    sample_msaa2.words[1][1] = word;
}
static void check_raster_fields(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    struct i915_tkernel_3d_rcs_shader_metadata saved_metadata = metadata;
    static struct i915_tkernel_3d_rcs_raster_fields saved;
    static union {
        struct i915_tkernel_3d_rcs_raster_fields raster;
        unsigned char bytes[sizeof(metadata) + sizeof(raster)];
    } alias, saved_alias;
    unsigned i, bit, before;
    uint32_t word;
    assert(i915_tkernel_3d_build_rcs_raster_fields(&metadata, &raster) == 0);
    saved = raster;
    assert(sizeof(raster) == 88);
    assert(raster.missing_dependencies == 0x3f && !raster.execution_permitted);
    for (i = 0; i < sizeof(raster); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&raster + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&raster + i, &word, 4);
            before = log_count;
            assert(i915_tkernel_3d_verify_rcs_raster_fields(&metadata, &raster) == -1);
            assert(log_count > before);
            raster = saved;
        }
    }
    for (i = 0; i < sizeof(metadata); i += 4) {
        word = 0xffffffffU;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        before = log_count;
        assert(i915_tkernel_3d_build_rcs_raster_fields(&metadata, &raster) == -1);
        assert(i915_tkernel_3d_verify_rcs_raster_fields(&metadata, &raster) == -1);
        assert(log_count > before);
        assert(!memcmp(&raster, &saved, sizeof(raster)));
        metadata = saved_metadata;
    }
    assert(i915_tkernel_3d_build_rcs_raster_fields(NULL, &raster) == -1);
    assert(i915_tkernel_3d_build_rcs_raster_fields(&metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_raster_fields(NULL, &raster) == -1);
    assert(i915_tkernel_3d_verify_rcs_raster_fields(&metadata, NULL) == -1);
    for (i = 0; i <= 4; i += 4) {
        const struct i915_tkernel_3d_rcs_shader_metadata *m;
        memset(&alias, 0xa5, sizeof(alias));
        memcpy(alias.bytes + i, &metadata, sizeof(metadata));
        m = (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i);
        saved_alias = alias;
        assert(i915_tkernel_3d_build_rcs_raster_fields(m, &alias.raster) == -1);
        assert(i915_tkernel_3d_verify_rcs_raster_fields(m, &alias.raster) == -1);
        assert(!memcmp(&alias, &saved_alias, sizeof(alias)));
    }
    metadata.vs_grf_start = 31;
    assert(i915_tkernel_3d_build_rcs_raster_fields(&metadata, &raster) == 0);
    assert(!memcmp(&raster, &saved, sizeof(raster)));
    assert(i915_tkernel_3d_build_rcs_msaa2_raster_fields(&metadata,
        &raster_msaa2) == 0);
    assert(i915_tkernel_3d_verify_rcs_msaa2_raster_fields(&metadata,
        &raster_msaa2) == 0);
    assert(raster_msaa2.words[1] == (raster.words[1] | (1U << 12)));
    assert(raster_msaa2.missing_dependencies == 0x3fU &&
           raster_msaa2.execution_permitted == 0U);
    word = raster_msaa2.words[1];
    raster_msaa2.words[1] &= ~(1U << 12);
    assert(i915_tkernel_3d_verify_rcs_msaa2_raster_fields(&metadata,
        &raster_msaa2) == -1);
    raster_msaa2.words[1] = word;
}
static void check_clip_fields(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    struct i915_tkernel_3d_rcs_shader_metadata saved_metadata = metadata;
    static struct i915_tkernel_3d_rcs_clip_fields saved;
    static union {
        struct i915_tkernel_3d_rcs_clip_fields clip;
        unsigned char bytes[sizeof(metadata) + sizeof(clip)];
    } alias, saved_alias;
    unsigned i, bit, before;
    uint32_t word;
    assert(i915_tkernel_3d_build_rcs_clip_fields(&metadata, &clip) == 0);
    saved = clip;
    assert(sizeof(clip) == 40);
    assert(clip.missing_dependencies == 0x3f && !clip.execution_permitted);
    for (i = 0; i < sizeof(clip); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&clip + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&clip + i, &word, 4);
            before = log_count;
            assert(i915_tkernel_3d_verify_rcs_clip_fields(&metadata, &clip) == -1);
            assert(log_count > before);
            clip = saved;
        }
    }
    for (i = 0; i < sizeof(metadata); i += 4) {
        memcpy(&word, (unsigned char *)&metadata + i, 4);
        word = 0xffffffffU;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        assert(i915_tkernel_3d_build_rcs_clip_fields(&metadata, &clip) == -1);
        assert(i915_tkernel_3d_verify_rcs_clip_fields(&metadata, &clip) == -1);
        assert(!memcmp(&clip, &saved, sizeof(clip)));
        metadata = saved_metadata;
    }
    assert(i915_tkernel_3d_build_rcs_clip_fields(NULL, &clip) == -1);
    assert(i915_tkernel_3d_build_rcs_clip_fields(&metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_clip_fields(NULL, &clip) == -1);
    assert(i915_tkernel_3d_verify_rcs_clip_fields(&metadata, NULL) == -1);
    for (i = 0; i <= 4; i += 4) {
        const struct i915_tkernel_3d_rcs_shader_metadata *m;
        memset(&alias, 0xa5, sizeof(alias));
        memcpy(alias.bytes + i, &metadata, sizeof(metadata));
        m = (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i);
        saved_alias = alias;
        assert(i915_tkernel_3d_build_rcs_clip_fields(m, &alias.clip) == -1);
        assert(i915_tkernel_3d_verify_rcs_clip_fields(m, &alias.clip) == -1);
        assert(!memcmp(&alias, &saved_alias, sizeof(alias)));
    }
    metadata.vs_grf_start = 31;
    assert(i915_tkernel_3d_build_rcs_clip_fields(&metadata, &clip) == 0);
    assert(!memcmp(&clip, &saved, sizeof(clip)));
}
static struct i915_tkernel_3d_rcs_finish_fragment finish_fragment;
static void check_finish_fragment(
    struct i915_gpu_engine_memory_plan *memory,
    struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_vf_fields *vf,
    struct i915_tkernel_3d_rcs_context_id_pool *pool,
    struct i915_tkernel_3d_rcs_completion_binding *completion) {
    static struct i915_tkernel_3d_rcs_finish_fragment saved;
    static struct i915_tkernel_3d_rcs_completion_binding saved_completion;
    static union {
        struct i915_tkernel_3d_rcs_finish_fragment fragment;
        unsigned char bytes[sizeof(struct i915_tkernel_3d_rcs_context_id_pool) +
                            sizeof(struct i915_tkernel_3d_rcs_finish_fragment)];
    } alias, alias_saved;
    const uint32_t seqnos[3] = { 0U, 0xffffffffU, 5U };
    void *objects[2] = { vf, completion };
    size_t sizes[2] = { sizeof(*vf),
        offsetof(struct i915_tkernel_3d_rcs_completion_binding, end_state_known_bits) +
            sizeof(completion->end_state_known_bits) };
    uint32_t word;
    unsigned object, i, bit, before;
#define FINISH_BUILD(g,id,fc,sq,m,s,v,p,c,o) \
    i915_tkernel_3d_build_rcs_finish_fragment(g,id,fc,sq,m,s,v,p,c,o)
#define FINISH_VERIFY(g,id,fc,sq,m,s,v,p,c,o) \
    i915_tkernel_3d_verify_rcs_finish_fragment(g,id,fc,sq,m,s,v,p,c,o)
    assert(FINISH_BUILD(9, 1, 0x1234ULL, 5, memory, metadata, vf, pool,
        completion, &finish_fragment) == 0);
    saved = finish_fragment;
    saved_completion = *completion;
    assert(sizeof(finish_fragment) == 172);
    assert(finish_fragment.missing_dependencies == 0x3f &&
           !finish_fragment.execution_permitted && !finish_fragment.reclaim_permitted);
    for (i = 0; i < sizeof(finish_fragment); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&finish_fragment + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&finish_fragment + i, &word, 4);
            before = log_count;
            assert(FINISH_VERIFY(9, 1, 0x1234ULL, 5, memory, metadata, vf, pool,
                completion, &finish_fragment) == -1);
            assert(log_count > before);
            finish_fragment = saved;
        }
    }
    for (object = 0; object < 2; object++) {
        for (i = 0; i < sizes[object]; i += 4) {
            memcpy(&word, (unsigned char *)objects[object] + i, 4);
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
            before = log_count;
            assert(FINISH_BUILD(9, 1, 0x1234ULL, 5, memory, metadata, vf, pool,
                completion, &finish_fragment) == -1);
            assert(FINISH_VERIFY(9, 1, 0x1234ULL, 5, memory, metadata, vf, pool,
                completion, &finish_fragment) == -1);
            assert(log_count > before && !memcmp(&finish_fragment, &saved, sizeof(saved)));
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
        }
    }
    for (object = 0; object < 10; object++) {
        assert(FINISH_BUILD(object == 0 ? 10 : 9, object == 1 ? 2 : 1,
            object == 2 ? 0x1235ULL : 0x1234ULL, object == 3 ? 6 : 5,
            object == 4 ? NULL : memory, object == 5 ? NULL : metadata,
            object == 6 ? NULL : vf, object == 7 ? NULL : pool,
            object == 8 ? NULL : completion, object == 9 ? NULL : &finish_fragment) != 0);
        assert(FINISH_VERIFY(object == 0 ? 10 : 9, object == 1 ? 2 : 1,
            object == 2 ? 0x1235ULL : 0x1234ULL, object == 3 ? 6 : 5,
            object == 4 ? NULL : memory, object == 5 ? NULL : metadata,
            object == 6 ? NULL : vf, object == 7 ? NULL : pool,
            object == 8 ? NULL : completion, object == 9 ? NULL : &finish_fragment) != 0);
    }
    assert(!memcmp(&finish_fragment, &saved, sizeof(saved)));
    {
        struct i915_gpu_engine_memory_plan other = *memory;
        other.aperture_offset = memory->aperture_offset == 0x02000000U ?
            0x04000000U : 0x02000000U;
        assert(FINISH_BUILD(9, 1, 0x1234ULL, 5, &other, metadata, vf, pool,
            completion, &finish_fragment) == -1);
        assert(FINISH_VERIFY(9, 1, 0x1234ULL, 5, &other, metadata, vf, pool,
            completion, &finish_fragment) == -1);
        assert(!memcmp(&finish_fragment, &saved, sizeof(saved)));
    }
    for (object = 0; object < 5; object++) {
        for (i = 0; i <= 4; i += 4) {
            const void *overlap = alias.bytes + i;
            memset(&alias, 0xa5, sizeof(alias));
            alias_saved = alias;
            assert(FINISH_BUILD(9, 1, 0x1234ULL, 5,
                object == 0 ? overlap : memory, object == 1 ? overlap : metadata,
                object == 2 ? overlap : vf, object == 3 ? overlap : pool,
                object == 4 ? overlap : completion, &alias.fragment) == -1);
            assert(FINISH_VERIFY(9, 1, 0x1234ULL, 5,
                object == 0 ? overlap : memory, object == 1 ? overlap : metadata,
                object == 2 ? overlap : vf, object == 3 ? overlap : pool,
                object == 4 ? overlap : completion, &alias.fragment) == -1);
            assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
    for (i = 0; i < 3; i++) {
        assert(i915_tkernel_3d_build_rcs_completion_binding(9, 1, 0x1234ULL,
            seqnos[i], memory, pool, completion) == 0);
        assert(FINISH_BUILD(9, 1, 0x1234ULL, seqnos[i], memory, metadata, vf, pool,
            completion, &finish_fragment) == 0);
        assert(FINISH_VERIFY(9, 1, 0x1234ULL, seqnos[i], memory, metadata, vf, pool,
            completion, &finish_fragment) == 0);
        assert(finish_fragment.words[17] == seqnos[i] && finish_fragment.words[18] == 0);
        assert(finish_fragment.words[15] == completion->completion_address);
    }
    assert(!memcmp(&finish_fragment, &saved, sizeof(saved)));
    assert(!memcmp(completion, &saved_completion, sizeof(saved_completion)));
#undef FINISH_BUILD
#undef FINISH_VERIFY
}
static void check_batch_plan(
    struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_state_command_bundle *states) {
    static struct i915_tkernel_3d_rcs_batch_plan plan, saved;
    static struct i915_tkernel_3d_rcs_urb_previous previous;
    static struct i915_tkernel_3d_rcs_urb_transition transition;
    static union {
        struct i915_tkernel_3d_rcs_batch_plan plan;
        unsigned char bytes[sizeof(transition) + sizeof(plan)];
    } alias, alias_saved;
    static const uint32_t golden[20][3] = {
        {0,0,59}, {1,0,25}, {2,10,10}, {2,0,10}, {3,0,2},
        {4,0,8}, {3,2,4}, {2,20,10}, {5,9,4}, {6,0,9},
        {7,0,34}, {6,9,14}, {7,34,264}, {8,0,13}, {9,0,29},
        {10,0,24}, {11,16,2}, {11,0,16}, {11,18,2}, {12,0,20}
    };
    const uint32_t lengths[13] = {59,25,30,6,22,13,23,298,13,29,24,
        metadata->profile_version == 3U ?
            I915_TKERNEL_3D_RCS_VERTEX_FRAGMENT_DWORDS : 20U, 20};
    static unsigned char visited[13][298];
    uint32_t cursor = 0, word, original;
    unsigned i, j, bit, object, before;
    memset(visited, 0, sizeof(visited));
    previous = *states->previous;
    transition = *states->transition;
#define PLAN_BUILD(m,p,t,o) i915_tkernel_3d_build_rcs_batch_plan(m,p,t,o)
#define PLAN_VERIFY(m,p,t,o) i915_tkernel_3d_verify_rcs_batch_plan(m,p,t,o)
    assert(PLAN_BUILD(metadata, &previous, &transition, &plan) == 0);
    saved = plan;
    assert(sizeof(plan) == 332);
    assert(plan.dword_count ==
        (metadata->profile_version == 3U ? 561U : 559U) +
            transition.workaround_dwords);
    assert(plan.dword_count * 4U <= 4096U);
    assert(plan.missing_dependencies == 0x3f && !plan.execution_permitted);
    assert(PLAN_VERIFY(metadata, &previous, &transition, &plan) == 0);
    for (i = 0; i < 20; i++) {
        const struct i915_tkernel_3d_rcs_batch_span *span = &plan.spans[i];
        uint32_t first = golden[i][1];
        uint32_t count = golden[i][2] + (i == 5 ? transition.workaround_dwords : 0U);
        if (metadata->profile_version == 3U && i == 16U)
            first = 18U;
        else if (metadata->profile_version == 3U && i == 17U)
            count = 18U;
        else if (metadata->profile_version == 3U && i == 18U)
            first = 20U;
        assert(span->source == golden[i][0] && span->first_dword == first);
        assert(span->dword_count == count && span->destination_dword == cursor);
        assert(span->first_dword + count <= lengths[span->source]);
        for (j = 0; j < count; j++)
            assert(!visited[span->source][span->first_dword + j]++);
        cursor += count;
    }
    assert(cursor == plan.dword_count);
    for (i = 0; i < 13; i++) {
        for (j = 0; j < lengths[i]; j++) {
            unsigned included = !(i == 5 && j < 9) &&
                !(i == 4 && j >= 8U + transition.workaround_dwords);
            assert(visited[i][j] == included);
        }
    }
    for (i = 0; i < sizeof(plan); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&plan + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&plan + i, &word, 4);
            before = log_count;
            assert(PLAN_VERIFY(metadata, &previous, &transition, &plan) == -1);
            assert(log_count > before);
            memcpy(&original, (unsigned char *)&plan + i, 4);
            assert(original == word);
            plan = saved;
        }
    }
    for (i = 0; i < sizeof(transition); i += 4) {
        memcpy(&original, (unsigned char *)&transition + i, 4);
        word = original ^ 1U;
        memcpy((unsigned char *)&transition + i, &word, 4);
        before = log_count;
        assert(PLAN_BUILD(metadata, &previous, &transition, &plan) == -1);
        assert(PLAN_VERIFY(metadata, &previous, &transition, &plan) == -1);
        assert(log_count > before && !memcmp(&plan, &saved, sizeof(saved)));
        memcpy((unsigned char *)&transition + i, &original, 4);
    }
    metadata->device_id ^= 1U;
    assert(PLAN_BUILD(metadata, &previous, &transition, &plan) == -1);
    assert(PLAN_VERIFY(metadata, &previous, &transition, &plan) == -1);
    assert(!memcmp(&plan, &saved, sizeof(saved)));
    metadata->device_id ^= 1U;
    previous.size[2]++;
    assert(PLAN_BUILD(metadata, &previous, &transition, &plan) == -1);
    assert(PLAN_VERIFY(metadata, &previous, &transition, &plan) == -1);
    assert(!memcmp(&plan, &saved, sizeof(saved)));
    previous.size[2]--;
    previous.size[0] = 0;
    assert(PLAN_BUILD(metadata, &previous, &transition, &plan) == -1);
    assert(PLAN_VERIFY(metadata, &previous, &transition, &plan) == -1);
    assert(!memcmp(&plan, &saved, sizeof(saved)));
    previous.size[0] = states->previous->size[0];
    previous.entries[0] += 8U;
    assert(PLAN_BUILD(metadata, &previous, &transition, &plan) == 0);
    assert(PLAN_VERIFY(metadata, &previous, &transition, &plan) == 0);
    assert(!memcmp(&plan, &saved, sizeof(saved)));
    previous.entries[0] -= 8U;
    for (object = 0; object < 4; object++) {
        before = log_count;
        assert(PLAN_BUILD(object == 0 ? NULL : metadata, object == 1 ? NULL : &previous,
            object == 2 ? NULL : &transition, object == 3 ? NULL : &plan) == -1);
        assert(PLAN_VERIFY(object == 0 ? NULL : metadata, object == 1 ? NULL : &previous,
            object == 2 ? NULL : &transition, object == 3 ? NULL : &plan) == -1);
        assert(log_count > before && !memcmp(&plan, &saved, sizeof(saved)));
    }
    for (object = 0; object < 3; object++) {
        for (i = 0; i <= 4; i += 4) {
            const void *overlap = alias.bytes + i;
            memset(&alias, 0xa5, sizeof(alias));
            alias_saved = alias;
            assert(PLAN_BUILD(object == 0 ? overlap : metadata,
                object == 1 ? overlap : &previous, object == 2 ? overlap : &transition,
                &alias.plan) == -1);
            assert(PLAN_VERIFY(object == 0 ? overlap : metadata,
                object == 1 ? overlap : &previous, object == 2 ? overlap : &transition,
                &alias.plan) == -1);
            assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
#undef PLAN_BUILD
#undef PLAN_VERIFY
}
static void check_batch_mask_inventory(
    const struct i915_tkernel_3d_rcs_batch_candidate *candidate) {
    static struct i915_tkernel_3d_rcs_batch_candidate synthetic, saved_candidate;
    struct i915_tkernel_3d_rcs_batch_mask_inventory inventory, saved;
    static union {
        struct i915_tkernel_3d_rcs_batch_candidate candidate;
        struct i915_tkernel_3d_rcs_batch_mask_inventory inventory;
    } alias, alias_saved;
    unsigned i, bit, before;
    uint32_t known = 0, unmarked_set = 0, first = candidate->dword_count;
    uint32_t full = 0, partial = 0, unmarked = 0;
    assert(i915_tkernel_3d_inspect_rcs_batch_masks(candidate, &inventory) == 0);
    for (i = 0; i < candidate->dword_count; i++) {
        uint32_t mask = candidate->known_bits[i];
        full += mask == 0xffffffffU;
        partial += mask != 0 && mask != 0xffffffffU;
        unmarked += mask == 0;
        if (mask != 0xffffffffU && first == candidate->dword_count)
            first = i;
        for (bit = 0; bit < 32; bit++) {
            known += (mask >> bit) & 1U;
            unmarked_set += ((candidate->words[i] & ~mask) >> bit) & 1U;
        }
    }
    assert(inventory.dword_count == candidate->dword_count);
    assert(inventory.fully_known_dwords == full);
    assert(inventory.partially_known_dwords == partial);
    assert(inventory.unmarked_dwords == unmarked);
    assert(inventory.known_bits == known);
    assert(inventory.unmarked_bits == candidate->dword_count * 32U - known);
    assert(inventory.unknown_set_bits == unmarked_set);
    assert(inventory.first_partial_dword == first);
    assert(inventory.missing_dependencies == 0x3f && !inventory.execution_permitted);
    assert(full + partial + unmarked == candidate->dword_count);
    if (candidate->dword_count == 559 || candidate->dword_count == 573) {
        assert(inventory.fully_known_dwords ==
            (candidate->dword_count == 559 ? 323U : 329U));
        assert(inventory.partially_known_dwords ==
            (candidate->dword_count == 559 ? 191U : 199U));
        assert(inventory.unmarked_dwords == 45 && inventory.first_partial_dword == 0);
        assert(inventory.known_bits ==
            (candidate->dword_count == 559 ? 13975U : 14364U));
        assert(inventory.unmarked_bits ==
            (candidate->dword_count == 559 ? 3913U : 3972U));
    } else {
        assert(candidate->dword_count == 561 || candidate->dword_count == 575);
    }
    assert(!inventory.unknown_set_bits);
    saved = inventory;
    synthetic = *candidate;
    saved_candidate = synthetic;
#define INSPECT() i915_tkernel_3d_inspect_rcs_batch_masks(&synthetic, &inventory)
    for (i = 0; i < 7; i++) {
        if (i == 0) synthetic.dword_count = 0;
        if (i == 1)
            synthetic.dword_count = I915_TKERNEL_3D_RCS_BATCH_CANDIDATE_DWORDS + 1U;
        if (i == 2) synthetic.missing_dependencies ^= 1U;
        if (i == 3) synthetic.execution_permitted = 1;
        if (i >= 4) {
            synthetic.dword_count = 1;
            memset(synthetic.words + 1, 0, sizeof(synthetic.words) - 4);
            memset(synthetic.known_bits + 1, 0, sizeof(synthetic.known_bits) - 4);
            if (i == 4) synthetic.words[572] = 1;
            if (i == 5) synthetic.known_bits[1] = 1;
            if (i == 6) synthetic.known_bits[572] = 1;
        }
        before = log_count;
        assert(INSPECT() == -1 && log_count > before);
        assert(!memcmp(&inventory, &saved, sizeof(saved)));
        synthetic = saved_candidate;
    }
    assert(i915_tkernel_3d_inspect_rcs_batch_masks(NULL, &inventory) == -1);
    assert(i915_tkernel_3d_inspect_rcs_batch_masks(candidate, NULL) == -1);
    assert(!memcmp(&inventory, &saved, sizeof(saved)));
    alias.candidate = *candidate;
    alias_saved = alias;
    assert(i915_tkernel_3d_inspect_rcs_batch_masks(&alias.candidate, &alias.inventory) == -1);
    assert(i915_tkernel_3d_inspect_rcs_batch_masks(&alias.candidate,
        (void *)((unsigned char *)&alias + 4)) == -1);
    assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
    memset(&synthetic, 0, sizeof(synthetic));
    synthetic.missing_dependencies = 0x3f;
    synthetic.dword_count = 3;
    synthetic.known_bits[0] = 0xffffffffU;
    synthetic.known_bits[1] = 0xaaaaaaaaU;
    synthetic.words[1] = 0x55555555U;
    synthetic.words[2] = 0xffffffffU;
    saved_candidate = synthetic;
    assert(INSPECT() == 0);
    assert(inventory.fully_known_dwords == 1 && inventory.partially_known_dwords == 1);
    assert(inventory.unmarked_dwords == 1 && inventory.first_partial_dword == 1);
    assert(inventory.known_bits == 48 && inventory.unmarked_bits == 48);
    assert(inventory.unknown_set_bits == 48);
    assert(!memcmp(&synthetic, &saved_candidate, sizeof(synthetic)));
    for (i = 0; i < 3; i++)
        synthetic.known_bits[i] = 0xffffffffU;
    assert(INSPECT() == 0);
    assert(inventory.fully_known_dwords == 3 && inventory.first_partial_dword == 3);
    assert(inventory.known_bits == 96 && !inventory.unmarked_bits && !inventory.unknown_set_bits);
    memset(synthetic.known_bits, 0, sizeof(synthetic.known_bits));
    assert(INSPECT() == 0);
    assert(inventory.unmarked_dwords == 3 && inventory.first_partial_dword == 0);
    assert(!inventory.known_bits && inventory.unmarked_bits == 96);
#undef INSPECT
}
static void check_batch_candidate(
    struct i915_gpu_engine_memory_plan *memory,
    struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_render_bundle *render,
    struct i915_tkernel_3d_rcs_render_command_bundle *commands,
    struct i915_tkernel_3d_rcs_state_command_bundle *states,
    struct i915_tkernel_3d_rcs_pipeline_command_bundle *pipeline) {
    static struct i915_tkernel_3d_rcs_batch_plan plan;
    static struct i915_tkernel_3d_rcs_batch_candidate candidate, saved;
    struct i915_tkernel_3d_rcs_shader_binary binary = *render->binary;
    const struct i915_tkernel_3d_rcs_shader_binary *saved_binary = render->binary;
    static union {
        struct i915_tkernel_3d_rcs_batch_candidate candidate;
        unsigned char bytes[sizeof(struct i915_gpu_engine_ppgtt_image) +
            sizeof(struct i915_tkernel_3d_rcs_graphics_payload) + sizeof(candidate)];
    } alias, alias_saved;
    const uint32_t *words[13] = {
        pipeline->startup->words, states->context->words, commands->binding->words,
        commands->dynamic->words, states->urb->words, states->sample->words,
        commands->shader->words, states->inactive->words, states->raster->words,
        states->pixel_depth->words, states->depth_surface->words,
        pipeline->vertex->words, commands->finish->words
    };
    const uint32_t *masks[13] = {
        pipeline->startup->known_bits, states->context->known_bits, commands->binding->known_bits,
        commands->dynamic->known_bits, states->urb->known_bits, states->sample->known_bits,
        commands->shader->known_bits, states->inactive->known_bits, states->raster->known_bits,
        states->pixel_depth->known_bits, states->depth_surface->known_bits,
        pipeline->vertex->known_bits, commands->finish->known_bits
    };
    static unsigned tested_branches;
    const unsigned lengths[13] = {59,25,30,6,22,13,23,298,13,29,24,
        metadata->profile_version == 3U ?
            I915_TKERNEL_3D_RCS_VERTEX_FRAGMENT_DWORDS : 20U, 20};
    unsigned i, j, bit, object, before;
    uint32_t word, original, branch = states->transition->workaround_dwords ? 2U : 1U;
    assert(i915_tkernel_3d_build_rcs_batch_plan(metadata, states->previous,
        states->transition, &plan) == 0);
#define BATCH_BUILD(o) i915_tkernel_3d_build_rcs_batch_candidate(9, memory, metadata, render, commands, states, pipeline, &plan, o)
#define BATCH_VERIFY(o) i915_tkernel_3d_verify_rcs_batch_candidate(9, memory, metadata, render, commands, states, pipeline, &plan, o)
    memset(&candidate, 0xa5, sizeof(candidate));
    assert(BATCH_BUILD(&candidate) == 0);
    saved = candidate;
    assert(sizeof(candidate) ==
        (2U * I915_TKERNEL_3D_RCS_BATCH_CANDIDATE_DWORDS + 3U) * sizeof(uint32_t));
    assert(candidate.dword_count == plan.dword_count);
    assert(candidate.missing_dependencies == 0x3f && !candidate.execution_permitted);
    assert(BATCH_VERIFY(&candidate) == 0);
    check_batch_mask_inventory(&candidate);
    for (i = 0; i < 20; i++) {
        const struct i915_tkernel_3d_rcs_batch_span *span = &plan.spans[i];
        for (j = 0; j < span->dword_count; j++) {
            assert(candidate.words[span->destination_dword + j] ==
                words[span->source][span->first_dword + j]);
            assert(candidate.known_bits[span->destination_dword + j] ==
                masks[span->source][span->first_dword + j]);
        }
    }
    for (i = plan.dword_count; i < I915_TKERNEL_3D_RCS_BATCH_CANDIDATE_DWORDS; i++)
        assert(!candidate.words[i] && !candidate.known_bits[i]);
    if (!(tested_branches & branch)) {
        for (i = 0; i < sizeof(candidate); i += 4) {
            for (bit = 0; bit < 32; bit++) {
                memcpy(&original, (unsigned char *)&candidate + i, 4);
                word = original ^ (1U << bit);
                memcpy((unsigned char *)&candidate + i, &word, 4);
                before = log_count;
                assert(BATCH_VERIFY(&candidate) == -1 && log_count > before);
                memcpy(&original, (unsigned char *)&candidate + i, 4);
                assert(original == word);
                candidate = saved;
            }
        }
        tested_branches |= branch;
    }
    for (object = 0; object < 8; object++) {
        before = log_count;
        assert(i915_tkernel_3d_build_rcs_batch_candidate(9,
            object == 0 ? NULL : memory, object == 1 ? NULL : metadata,
            object == 2 ? NULL : render, object == 3 ? NULL : commands,
            object == 4 ? NULL : states, object == 5 ? NULL : pipeline,
            object == 6 ? NULL : &plan, object == 7 ? NULL : &candidate) == -1);
        assert(i915_tkernel_3d_verify_rcs_batch_candidate(9,
            object == 0 ? NULL : memory, object == 1 ? NULL : metadata,
            object == 2 ? NULL : render, object == 3 ? NULL : commands,
            object == 4 ? NULL : states, object == 5 ? NULL : pipeline,
            object == 6 ? NULL : &plan, object == 7 ? NULL : &candidate) == -1);
        assert(log_count > before && !memcmp(&candidate, &saved, sizeof(saved)));
    }
    plan.spans[0].source = 0xffffffffU;
    assert(BATCH_BUILD(&candidate) == -1 && BATCH_VERIFY(&candidate) == -1);
    assert(!memcmp(&candidate, &saved, sizeof(saved)));
    plan.spans[0].source = 0;
    for (object = 0; object < 13; object++) {
        for (i = 0; i < lengths[object]; i++) {
            memcpy(&original, words[object] + i, 4);
            word = original ^ 1U;
            memcpy((void *)(words[object] + i), &word, 4);
            before = log_count;
            assert(BATCH_BUILD(&candidate) == -1 && BATCH_VERIFY(&candidate) == -1);
            assert(log_count > before && !memcmp(&candidate, &saved, sizeof(saved)));
            memcpy(&word, words[object] + i, 4);
            assert(word == (original ^ 1U));
            memcpy((void *)(words[object] + i), &original, 4);
        }
    }
    assert(i915_tkernel_3d_build_rcs_batch_candidate(10, memory, metadata,
        render, commands, states, pipeline, &plan, &candidate) == -1);
    assert(!memcmp(&candidate, &saved, sizeof(saved)));
#define BATCH_ALIAS(p, n) do { \
    const void *saved_pointer = (p); \
    for (i = 0; i <= 4; i += 4) { \
        memset(&alias, 0xa5, sizeof(alias)); \
        assert((n) + i <= sizeof(alias)); \
        memcpy(alias.bytes + i, saved_pointer, (n)); \
        (p) = (void *)(alias.bytes + i); alias_saved = alias; \
        before = log_count; \
        assert(BATCH_BUILD(&alias.candidate) == -1); \
        assert(BATCH_VERIFY(&alias.candidate) == -1); \
        assert(log_count > before && !memcmp(&alias, &alias_saved, sizeof(alias))); \
        (p) = (void *)saved_pointer; \
    } \
} while (0)
    BATCH_ALIAS(memory, sizeof(*memory)); BATCH_ALIAS(metadata, sizeof(*metadata));
    BATCH_ALIAS(render, sizeof(*render)); BATCH_ALIAS(commands, sizeof(*commands));
    BATCH_ALIAS(states, sizeof(*states)); BATCH_ALIAS(pipeline, sizeof(*pipeline));
#define BATCH_ALIAS_OBJECT(p) BATCH_ALIAS(p, sizeof(*(p)))
    BATCH_ALIAS_OBJECT(render->request); BATCH_ALIAS_OBJECT(render->ppgtt);
    BATCH_ALIAS_OBJECT(render->binary); BATCH_ALIAS_OBJECT(render->graphics);
    BATCH_ALIAS_OBJECT(render->vertex); BATCH_ALIAS_OBJECT(render->viewport);
    BATCH_ALIAS_OBJECT(render->vf); BATCH_ALIAS_OBJECT(render->shader);
    BATCH_ALIAS_OBJECT(render->urb); BATCH_ALIAS_OBJECT(render->sf);
    BATCH_ALIAS_OBJECT(render->clip); BATCH_ALIAS_OBJECT(render->raster);
    BATCH_ALIAS_OBJECT(render->sample); BATCH_ALIAS_OBJECT(render->drawing);
    BATCH_ALIAS_OBJECT(render->sbe); BATCH_ALIAS_OBJECT(render->depth);
    BATCH_ALIAS_OBJECT(render->wm); BATCH_ALIAS_OBJECT(render->inactive);
    BATCH_ALIAS_OBJECT(render->context_pool); BATCH_ALIAS_OBJECT(render->completion);
    BATCH_ALIAS_OBJECT(render->binding);
    BATCH_ALIAS_OBJECT(commands->layout); BATCH_ALIAS_OBJECT(commands->shader);
    BATCH_ALIAS_OBJECT(commands->dynamic); BATCH_ALIAS_OBJECT(commands->binding);
    BATCH_ALIAS_OBJECT(commands->finish);
    BATCH_ALIAS_OBJECT(states->context); BATCH_ALIAS_OBJECT(states->raster);
    BATCH_ALIAS_OBJECT(states->sample); BATCH_ALIAS_OBJECT(states->pixel_depth);
    BATCH_ALIAS_OBJECT(states->depth_surface); BATCH_ALIAS_OBJECT(states->preempt);
    BATCH_ALIAS_OBJECT(states->inactive); BATCH_ALIAS_OBJECT(states->previous);
    BATCH_ALIAS_OBJECT(states->transition); BATCH_ALIAS_OBJECT(states->urb);
    BATCH_ALIAS_OBJECT(pipeline->sync); BATCH_ALIAS_OBJECT(pipeline->lri);
    BATCH_ALIAS_OBJECT(pipeline->startup); BATCH_ALIAS_OBJECT(pipeline->vertex);
    render->binary = &binary;
    BATCH_ALIAS(binary.vs, binary.vs_bytes); BATCH_ALIAS(binary.ps, binary.ps_bytes);
    render->binary = saved_binary;
    for (i = 0; i <= 4; i += 4) {
        memset(&alias, 0xa5, sizeof(alias));
        memcpy(alias.bytes + i, &plan, sizeof(plan));
        alias_saved = alias;
        before = log_count;
        assert(i915_tkernel_3d_build_rcs_batch_candidate(9, memory, metadata,
            render, commands, states, pipeline, (const void *)(alias.bytes + i),
            &alias.candidate) == -1);
        assert(i915_tkernel_3d_verify_rcs_batch_candidate(9, memory, metadata,
            render, commands, states, pipeline, (const void *)(alias.bytes + i),
            &alias.candidate) == -1);
        assert(log_count > before && !memcmp(&alias, &alias_saved, sizeof(alias)));
    }
#undef BATCH_ALIAS_OBJECT
#undef BATCH_ALIAS
    assert(BATCH_BUILD(&candidate) == 0 && BATCH_VERIFY(&candidate) == 0);
    assert(!memcmp(&candidate, &saved, sizeof(saved)));
#undef BATCH_BUILD
#undef BATCH_VERIFY
}
static void check_pipeline_command_bundle(
    struct i915_gpu_engine_memory_plan *memory,
    struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_render_bundle *render,
    struct i915_tkernel_3d_rcs_render_command_bundle *commands,
    struct i915_tkernel_3d_rcs_state_command_bundle *states) {
    static struct i915_tkernel_3d_rcs_sba_sync_candidate sync;
    static struct i915_tkernel_3d_rcs_context_lri lri;
    static struct i915_tkernel_3d_rcs_startup_fragment local_startup, saved_startup;
    static struct i915_tkernel_3d_rcs_vertex_fragment local_vertex, saved_vertex;
    static struct i915_gpu_engine_ppgtt_request graphics_request;
    static struct i915_tkernel_3d_rcs_pipeline_command_bundle pipeline, saved;
    static struct i915_gpu_engine_memory_plan other_memory;
    static struct i915_tkernel_3d_rcs_viewport_candidate other_viewport;
    static struct i915_tkernel_3d_rcs_sba_sync_candidate other_sync;
    static struct i915_tkernel_3d_rcs_vertex_payload other_vertex;
    void *objects[4] = { &sync, &lri, &local_startup, &local_vertex };
    size_t sizes[4] = { sizeof(sync), sizeof(lri), sizeof(local_startup), sizeof(local_vertex) };
    const struct i915_gpu_engine_ppgtt_request *saved_request = render->request;
    const struct i915_tkernel_3d_rcs_vf_fields *saved_vf = render->vf;
    const struct i915_tkernel_3d_rcs_context_init_fragment *saved_context = states->context;
    const struct i915_tkernel_3d_rcs_finish_fragment *saved_finish = commands->finish;
    uint32_t word, original;
    unsigned object, i, before;
    assert(i915_tkernel_3d_build_rcs_sba_sync_candidate(memory, metadata, &sync) == 0);
    assert(i915_tkernel_3d_build_rcs_context_lri(memory, metadata, &lri) == 0);
    assert(i915_tkernel_3d_build_rcs_startup_fragment(memory, metadata,
        &render->viewport->candidate, &sync, &lri, &local_startup) == 0);
    assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(9, memory, metadata, &graphics_request) == 0);
    assert(i915_tkernel_3d_build_rcs_vertex_fragment(9, memory, metadata,
        &graphics_request, render->vertex, render->vf, &local_vertex) == 0);
    assert(i915_tkernel_3d_verify_rcs_vertex_fragment(9, memory, metadata,
        &graphics_request, render->vertex, render->vf, &local_vertex) == 0);
    saved_startup = local_startup;
    saved_vertex = local_vertex;
    assert(i915_tkernel_3d_build_rcs_vertex_fragment(9, memory, metadata,
        render->request, render->vertex, render->vf, &local_vertex) == -1);
    assert(!memcmp(&local_vertex, &saved_vertex, sizeof(saved_vertex)));
    assert(i915_tkernel_3d_verify_rcs_vertex_fragment(9, memory, metadata,
        render->request, render->vertex, render->vf, &local_vertex) == -1);
    pipeline.sync = &sync; pipeline.lri = &lri;
    pipeline.startup = &local_startup; pipeline.vertex = &local_vertex;
    saved = pipeline;
#define PIPELINE() i915_tkernel_3d_verify_rcs_pipeline_command_bundle(9, memory, metadata, render, commands, states, &pipeline)
    assert(PIPELINE() == 0);
    for (object = 0; object < 4; object++) {
        for (i = 0; i < sizes[object]; i += 4) {
            memcpy(&original, (unsigned char *)objects[object] + i, 4);
            word = original ^ 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
            before = log_count;
            assert(PIPELINE() == -1 && log_count > before);
            memcpy(&word, (unsigned char *)objects[object] + i, 4);
            assert(word == (original ^ 1U));
            memcpy((unsigned char *)objects[object] + i, &original, 4);
        }
    }
#define NULL_PIPELINE(member) \
    pipeline.member = NULL; before = log_count; \
    assert(PIPELINE() == -1 && log_count > before); pipeline = saved
    NULL_PIPELINE(sync); NULL_PIPELINE(lri); NULL_PIPELINE(startup); NULL_PIPELINE(vertex);
#undef NULL_PIPELINE
    for (object = 0; object < 6; object++) {
        before = log_count;
        assert(i915_tkernel_3d_verify_rcs_pipeline_command_bundle(9,
            object == 0 ? NULL : memory, object == 1 ? NULL : metadata,
            object == 2 ? NULL : render, object == 3 ? NULL : commands,
            object == 4 ? NULL : states, object == 5 ? NULL : &pipeline) == -1);
        assert(log_count > before);
    }
    assert(i915_tkernel_3d_verify_rcs_pipeline_command_bundle(10,
        memory, metadata, render, commands, states, &pipeline) == -1);
    render->request = &graphics_request;
    assert(PIPELINE() == -1);
    render->request = saved_request;
    render->vf = NULL;
    assert(PIPELINE() == -1);
    render->vf = saved_vf;
    states->context = NULL;
    assert(PIPELINE() == -1);
    states->context = saved_context;
    commands->finish = NULL;
    assert(PIPELINE() == -1);
    commands->finish = saved_finish;
    assert(i915_gpu_engine_plan_dma_memory(memory->aperture_offset == 0x02000000U ?
        0x04000000U : 0x02000000U, 65536U, &other_memory) == 0);
    assert(i915_tkernel_3d_build_rcs_viewport_candidate(&other_memory, metadata, &other_viewport) == 0);
    assert(i915_tkernel_3d_build_rcs_sba_sync_candidate(&other_memory, metadata, &other_sync) == 0);
    assert(i915_tkernel_3d_build_rcs_startup_fragment(&other_memory, metadata,
        &other_viewport, &other_sync, &lri, &local_startup) == 0);
    assert(PIPELINE() == -1);
    local_startup = saved_startup;
    assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(9, &other_memory,
        metadata, &graphics_request) == 0);
    assert(i915_tkernel_3d_build_rcs_vertex_payload(9, &other_memory,
        metadata, &graphics_request, &other_vertex) == 0);
    assert(i915_tkernel_3d_build_rcs_vertex_fragment(9, &other_memory, metadata,
        &graphics_request, &other_vertex, render->vf, &local_vertex) == 0);
    assert(PIPELINE() == -1);
    local_vertex = saved_vertex;
    assert(PIPELINE() == 0);
    assert(!memcmp(&pipeline, &saved, sizeof(saved)));
    assert(!memcmp(&local_startup, &saved_startup, sizeof(saved_startup)));
    assert(!memcmp(&local_vertex, &saved_vertex, sizeof(saved_vertex)));
    check_batch_plan(metadata, states);
    check_batch_candidate(memory, metadata, render, commands, states, &pipeline);
#undef PIPELINE
}
static void check_state_command_bundle(
    struct i915_gpu_engine_memory_plan *memory,
    struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_render_bundle *render,
    struct i915_tkernel_3d_rcs_render_command_bundle *commands) {
    static struct i915_tkernel_3d_rcs_context_init_fragment context;
    static struct i915_tkernel_3d_rcs_raster_fragment local_raster;
    static struct i915_tkernel_3d_rcs_sample_fragment local_sample;
    static struct i915_tkernel_3d_rcs_pixel_depth_fragment pixel_depth;
    static struct i915_tkernel_3d_rcs_depth_surface_fragment surface;
    static struct i915_tkernel_3d_rcs_preempt_enable_fragment preempt;
    static struct i915_tkernel_3d_rcs_inactive_transition_fragment local_inactive;
    struct i915_tkernel_3d_rcs_urb_previous previous = {
        {1, 1, 1, 1}, {64, 0, 0, 0}, {4, 4, 4, 4}
    };
    static struct i915_tkernel_3d_rcs_urb_transition transition;
    static struct i915_tkernel_3d_rcs_urb_fragment local_urb;
    static struct i915_tkernel_3d_rcs_state_command_bundle states, saved;
    static struct i915_tkernel_3d_rcs_render_bundle saved_render;
    void *objects[9] = { &context, &local_raster, &local_sample, &pixel_depth,
        &surface, &preempt, &local_inactive, &transition, &local_urb };
    size_t sizes[9] = { sizeof(context), sizeof(local_raster), sizeof(local_sample),
        sizeof(pixel_depth), sizeof(surface), sizeof(preempt), sizeof(local_inactive),
        sizeof(transition), sizeof(local_urb) };
    uint32_t word, original;
    unsigned object, i, branch, before;
    saved_render = *render;
    if (metadata->profile_version == 3U)
        previous.entries[0] = 256U;
    assert(i915_tkernel_3d_build_rcs_context_init_fragment(metadata,
        render->drawing, render->raster, render->wm, render->sample, &context) == 0);
    assert(i915_tkernel_3d_build_rcs_raster_fragment(metadata, render->urb,
        render->clip, render->raster, render->sf, &local_raster) == 0);
    assert(i915_tkernel_3d_build_rcs_sample_fragment(metadata, render->sample, &local_sample) == 0);
    assert(i915_tkernel_3d_build_rcs_pixel_depth_fragment(metadata,
        render->wm, render->sbe, render->depth, &pixel_depth) == 0);
    assert(i915_tkernel_3d_build_rcs_depth_surface_fragment(metadata, render->depth, &surface) == 0);
    assert(i915_tkernel_3d_build_rcs_preempt_enable_fragment(metadata, &preempt) == 0);
    assert(i915_tkernel_3d_build_rcs_inactive_transition_fragment(metadata,
        render->inactive, &preempt, &local_inactive) == 0);
    states.context = &context; states.raster = &local_raster; states.sample = &local_sample;
    states.pixel_depth = &pixel_depth; states.depth_surface = &surface;
    states.preempt = &preempt; states.inactive = &local_inactive;
    states.previous = &previous; states.transition = &transition; states.urb = &local_urb;
    saved = states;
#define STATES() i915_tkernel_3d_verify_rcs_state_command_bundle(9, memory, metadata, render, commands, &states)
    for (branch = 0; branch < 2; branch++) {
        previous.size[2] = branch ? 2 : 1;
        assert(i915_tkernel_3d_build_rcs_urb_transition(metadata, &previous, &transition) == 0);
        assert(i915_tkernel_3d_build_rcs_urb_fragment(metadata, &previous, &transition, &local_urb) == 0);
        assert(STATES() == 0);
        for (object = 0; object < 9; object++) {
            for (i = 0; i < sizes[object]; i += 4) {
                memcpy(&original, (unsigned char *)objects[object] + i, 4);
                word = original ^ 1U;
                memcpy((unsigned char *)objects[object] + i, &word, 4);
                before = log_count;
                assert(STATES() == -1 && log_count > before);
                memcpy(&word, (unsigned char *)objects[object] + i, 4);
                assert(word == (original ^ 1U));
                memcpy((unsigned char *)objects[object] + i, &original, 4);
            }
        }
        previous.start[2]++;
        assert(STATES() == -1);
        previous.start[2]--;
        previous.size[0] = 0;
        assert(STATES() == -1);
        previous.size[0] = 1;
        assert(STATES() == 0);
        check_pipeline_command_bundle(memory, metadata, render, commands, &states);
    }
#define NULL_STATE(member) \
    states.member = NULL; before = log_count; \
    assert(STATES() == -1 && log_count > before); states = saved
    NULL_STATE(context); NULL_STATE(raster); NULL_STATE(sample); NULL_STATE(pixel_depth);
    NULL_STATE(depth_surface); NULL_STATE(preempt); NULL_STATE(inactive);
    NULL_STATE(previous); NULL_STATE(transition); NULL_STATE(urb);
#undef NULL_STATE
    for (object = 0; object < 5; object++) {
        before = log_count;
        assert(i915_tkernel_3d_verify_rcs_state_command_bundle(9,
            object == 0 ? NULL : memory, object == 1 ? NULL : metadata,
            object == 2 ? NULL : render, object == 3 ? NULL : commands,
            object == 4 ? NULL : &states) == -1);
        assert(log_count > before);
    }
    assert(i915_tkernel_3d_verify_rcs_state_command_bundle(10,
        memory, metadata, render, commands, &states) == -1);
    {
        struct i915_tkernel_3d_rcs_render_command_bundle bad = *commands;
        bad.finish = NULL;
        assert(i915_tkernel_3d_verify_rcs_state_command_bundle(9,
            memory, metadata, render, &bad, &states) == -1);
    }
    render->sample = NULL;
    assert(STATES() == -1);
    *render = saved_render;
    render->fence_seqno++;
    assert(STATES() == -1);
    *render = saved_render;
    assert(STATES() == 0);
    assert(!memcmp(&states, &saved, sizeof(saved)));
    assert(!memcmp(render, &saved_render, sizeof(saved_render)));
#undef STATES
}
static void check_render_command_bundle(
    struct i915_gpu_engine_memory_plan *memory,
    struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_render_bundle *render) {
    static struct i915_tkernel_3d_rcs_shader_layout layout;
    static struct i915_tkernel_3d_rcs_shader_fragment shader;
    static struct i915_tkernel_3d_rcs_dynamic_pointer_fragment dynamic;
    static struct i915_tkernel_3d_rcs_binding_fragment binding;
    static struct i915_tkernel_3d_rcs_finish_fragment finish;
    struct i915_tkernel_3d_rcs_render_command_bundle commands, saved;
    struct i915_tkernel_3d_rcs_render_bundle saved_render = *render;
    struct i915_gpu_engine_memory_plan other_memory = *memory;
    static struct i915_tkernel_3d_rcs_viewport_candidate other_viewport;
    static struct i915_tkernel_3d_rcs_binding_fields other_binding;
    static struct i915_tkernel_3d_rcs_completion_binding other_completion;
    void *objects[5] = { &layout, &shader, &dynamic, &binding, &finish };
    size_t sizes[5] = { sizeof(layout), sizeof(shader), sizeof(dynamic), sizeof(binding), sizeof(finish) };
    uint32_t word, saved_word;
    unsigned object, i, before;
    assert(i915_tkernel_3d_build_rcs_shader_layout(memory, metadata, &layout) == 0);
    assert(i915_tkernel_3d_build_rcs_shader_fragment(memory, metadata, &layout, render->shader, &shader) == 0);
    assert(i915_tkernel_3d_build_rcs_dynamic_pointer_fragment(memory, metadata, &render->viewport->candidate, &dynamic) == 0);
    assert(i915_tkernel_3d_build_rcs_binding_fragment(memory, metadata, render->inactive, render->binding, &binding) == 0);
    assert(i915_tkernel_3d_build_rcs_finish_fragment(9, render->software_context_id,
        render->fence_context, render->fence_seqno, memory, metadata,
        render->vf, render->context_pool, render->completion, &finish) == 0);
    commands.layout = &layout; commands.shader = &shader; commands.dynamic = &dynamic;
    commands.binding = &binding; commands.finish = &finish;
    saved = commands;
#define COMMANDS() i915_tkernel_3d_verify_rcs_render_command_bundle(9, memory, metadata, render, &commands)
    assert(COMMANDS() == 0);
    for (object = 0; object < 5; object++) {
        for (i = 0; i < sizes[object]; i += 4) {
            memcpy(&saved_word, (unsigned char *)objects[object] + i, 4);
            word = saved_word ^ 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
            before = log_count;
            assert(COMMANDS() == -1 && log_count > before);
            memcpy(&word, (unsigned char *)objects[object] + i, 4);
            assert(word == (saved_word ^ 1U));
            memcpy((unsigned char *)objects[object] + i, &saved_word, 4);
        }
    }
#define NULL_COMMAND(member) \
    commands.member = NULL; before = log_count; \
    assert(COMMANDS() == -1 && log_count > before); commands = saved
    NULL_COMMAND(layout); NULL_COMMAND(shader); NULL_COMMAND(dynamic);
    NULL_COMMAND(binding); NULL_COMMAND(finish);
#undef NULL_COMMAND
    assert(i915_tkernel_3d_verify_rcs_render_command_bundle(9, memory, metadata, render, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_render_command_bundle(9, memory, metadata, NULL, &commands) == -1);
    assert(i915_tkernel_3d_verify_rcs_render_command_bundle(9, NULL, metadata, render, &commands) == -1);
    assert(i915_tkernel_3d_verify_rcs_render_command_bundle(9, memory, NULL, render, &commands) == -1);
    assert(i915_tkernel_3d_verify_rcs_render_command_bundle(10, memory, metadata, render, &commands) == -1);
    render->fence_seqno++;
    assert(COMMANDS() == -1);
    *render = saved_render;
    render->fence_context++;
    assert(COMMANDS() == -1);
    *render = saved_render;
    render->software_context_id = 0;
    assert(COMMANDS() == -1);
    *render = saved_render;
    {
        struct i915_tkernel_3d_rcs_shader_binary bad_binary = *render->binary;
        bad_binary.vs_bytes--;
        render->binary = &bad_binary;
        assert(COMMANDS() == -1);
        *render = saved_render;
    }
    render->ppgtt = NULL;
    assert(COMMANDS() == -1);
    *render = saved_render;
    other_memory.aperture_offset = memory->aperture_offset == 0x02000000U ? 0x04000000U : 0x02000000U;
    assert(i915_tkernel_3d_build_rcs_shader_layout(&other_memory, metadata, &layout) == 0);
    assert(COMMANDS() == -1);
    assert(i915_tkernel_3d_build_rcs_shader_layout(memory, metadata, &layout) == 0);
    assert(i915_tkernel_3d_build_rcs_viewport_candidate(&other_memory, metadata, &other_viewport) == 0);
    assert(i915_tkernel_3d_build_rcs_dynamic_pointer_fragment(&other_memory, metadata, &other_viewport, &dynamic) == 0);
    assert(COMMANDS() == 0);
    assert(i915_tkernel_3d_build_rcs_binding_fields(&other_memory, metadata, &other_binding) == 0);
    assert(i915_tkernel_3d_build_rcs_binding_fragment(&other_memory, metadata, render->inactive, &other_binding, &binding) == 0);
    assert(COMMANDS() == -1);
    assert(i915_tkernel_3d_build_rcs_binding_fragment(memory, metadata, render->inactive, render->binding, &binding) == 0);
    assert(i915_tkernel_3d_build_rcs_completion_binding(9, render->software_context_id,
        render->fence_context, render->fence_seqno, &other_memory, render->context_pool, &other_completion) == 0);
    assert(i915_tkernel_3d_build_rcs_finish_fragment(9, render->software_context_id,
        render->fence_context, render->fence_seqno, &other_memory, metadata,
        render->vf, render->context_pool, &other_completion, &finish) == 0);
    assert(COMMANDS() == -1);
    assert(i915_tkernel_3d_build_rcs_finish_fragment(9, render->software_context_id,
        render->fence_context, render->fence_seqno + 1U, memory, metadata,
        render->vf, render->context_pool, render->completion, &finish) == -1);
    assert(i915_tkernel_3d_build_rcs_completion_binding(9, render->software_context_id,
        render->fence_context, render->fence_seqno + 1U, memory, render->context_pool, &other_completion) == 0);
    assert(i915_tkernel_3d_build_rcs_finish_fragment(9, render->software_context_id,
        render->fence_context, render->fence_seqno + 1U, memory, metadata,
        render->vf, render->context_pool, &other_completion, &finish) == 0);
    assert(COMMANDS() == -1);
    assert(i915_tkernel_3d_build_rcs_finish_fragment(9, render->software_context_id,
        render->fence_context, render->fence_seqno, memory, metadata,
        render->vf, render->context_pool, render->completion, &finish) == 0);
    assert(COMMANDS() == 0);
    assert(!memcmp(render, &saved_render, sizeof(saved_render)));
    assert(!memcmp(&commands, &saved, sizeof(saved)));
    check_state_command_bundle(memory, metadata, render, &commands);
#undef COMMANDS
}
static void check_render_bundle(
    struct i915_gpu_engine_memory_plan *memory,
    struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_gpu_engine_ppgtt_request *old_request,
    struct i915_gpu_engine_ppgtt_request *request,
    struct i915_gpu_engine_ppgtt_image *ppgtt,
    struct i915_tkernel_3d_rcs_graphics_payload *graphics,
    const struct i915_tkernel_3d_rcs_shader_binary *binary) {
    static struct i915_tkernel_3d_rcs_vertex_payload vertex;
    static struct i915_tkernel_3d_rcs_vf_fields vf;
    static struct i915_tkernel_3d_rcs_shader_fields shader;
    static struct i915_tkernel_3d_rcs_urb_fields urb;
    static struct i915_tkernel_3d_rcs_sf_fields sf;
    static struct i915_tkernel_3d_rcs_render_bundle bundle, saved;
    static struct i915_tkernel_3d_rcs_context_id_pool context_pool;
    static struct i915_tkernel_3d_rcs_completion_binding completion, saved_completion;
    static struct i915_tkernel_3d_rcs_binding_fields rt_binding;
    uint32_t context_id;
    unsigned object, i, before;
    uint32_t word;
    struct i915_tkernel_3d_rcs_shader_binary bad_binary = *binary;
    assert(i915_tkernel_3d_build_rcs_graphics_payload(9, memory, metadata,
        old_request, binary, graphics) == 0);
    assert(i915_tkernel_3d_build_rcs_vertex_payload(9, memory, metadata,
        old_request, &vertex) == 0);
    assert(i915_tkernel_3d_build_rcs_vf_fields(metadata, &vf) == 0);
    assert(i915_tkernel_3d_build_rcs_shader_fields(metadata, &shader) == 0);
    assert(i915_tkernel_3d_build_rcs_urb_fields(metadata, &urb) == 0);
    assert(i915_tkernel_3d_build_rcs_sf_fields(metadata, &urb, &sf) == 0);
    assert(i915_tkernel_3d_build_rcs_clip_fields(metadata, &clip) == 0);
    assert(i915_tkernel_3d_build_rcs_raster_fields(metadata, &raster) == 0);
    assert(i915_tkernel_3d_build_rcs_sample_fields(metadata, &sample) == 0);
    assert(i915_tkernel_3d_build_rcs_drawing_fields(metadata, &drawing) == 0);
    assert(i915_tkernel_3d_build_rcs_sbe_fields(metadata, &sbe) == 0);
    assert(i915_tkernel_3d_build_rcs_depth_fields(metadata, &depth) == 0);
    assert(i915_tkernel_3d_build_rcs_wm_fields(metadata, &wm) == 0);
    assert(i915_tkernel_3d_build_rcs_inactive_fields(metadata, &inactive) == 0);
    memset(&context_pool, 0, sizeof(context_pool));
    assert(i915_tkernel_3d_init_rcs_context_id_pool(9, &context_pool) == 0);
    assert(i915_tkernel_3d_allocate_rcs_context_id(9, &context_pool, &context_id) == 0);
    assert(context_id == 1U);
    assert(i915_tkernel_3d_build_rcs_binding_fields(memory, metadata, &rt_binding) == 0);
    assert(i915_tkernel_3d_build_rcs_completion_binding(9, context_id,
        0x1234ULL, 5U, memory, &context_pool, &completion) == 0);
    bundle.request = request; bundle.ppgtt = ppgtt; bundle.binary = binary;
    bundle.graphics = graphics; bundle.vertex = &vertex; bundle.viewport = &viewport_payload;
    bundle.vf = &vf; bundle.shader = &shader; bundle.urb = &urb; bundle.sf = &sf;
    bundle.clip = &clip;
    bundle.raster = &raster;
    bundle.sample = &sample;
    bundle.drawing = &drawing;
    bundle.sbe = &sbe;
    bundle.depth = &depth;
    bundle.wm = &wm;
    bundle.inactive = &inactive;
    bundle.context_pool = &context_pool;
    bundle.completion = &completion;
    bundle.binding = &rt_binding;
    bundle.fence_context = 0x1234ULL;
    bundle.software_context_id = context_id;
    bundle.fence_seqno = 5U;
    saved = bundle;
    saved_completion = completion;
#define RENDER() i915_tkernel_3d_verify_rcs_render_bundle(9, memory, metadata, &bundle)
    assert(RENDER() == 0);
    check_render_command_bundle(memory, metadata, &bundle);
    check_finish_fragment(memory, metadata, &vf, &context_pool, &completion);
    for (object = 0; object < 17; object++) {
        unsigned char *bytes = object == 0 ? (unsigned char *)graphics :
            object == 1 ? (unsigned char *)&vertex :
            object == 2 ? (unsigned char *)&viewport_payload :
            object == 3 ? (unsigned char *)&vf :
            object == 4 ? (unsigned char *)&shader :
            object == 5 ? (unsigned char *)&urb :
            object == 6 ? (unsigned char *)&sf :
            object == 7 ? (unsigned char *)&clip :
            object == 8 ? (unsigned char *)&raster :
            object == 9 ? (unsigned char *)&sample :
            object == 10 ? (unsigned char *)&drawing :
            object == 11 ? (unsigned char *)&sbe :
            object == 12 ? (unsigned char *)&depth :
            object == 13 ? (unsigned char *)&wm :
            object == 14 ? (unsigned char *)&inactive :
            object == 15 ? (unsigned char *)&completion : (unsigned char *)&rt_binding;
        size_t size = object == 0 ? sizeof(*graphics) :
            object == 1 ? sizeof(vertex) : object == 2 ? sizeof(viewport_payload) :
            object == 3 ? sizeof(vf) : object == 4 ? sizeof(shader) :
            object == 5 ? sizeof(urb) : object == 6 ? sizeof(sf) :
            object == 7 ? sizeof(clip) : object == 8 ? sizeof(raster) :
            object == 9 ? sizeof(sample) : object == 10 ? sizeof(drawing) :
            object == 11 ? sizeof(sbe) : object == 12 ? sizeof(depth) :
            object == 13 ? sizeof(wm) : object == 14 ? sizeof(inactive) :
            object == 15 ?
                offsetof(struct i915_tkernel_3d_rcs_completion_binding, end_state_known_bits) +
                    sizeof(completion.end_state_known_bits) : sizeof(rt_binding);
        for (i = 0; i < size; i += 4) {
            memcpy(&word, bytes + i, 4);
            word ^= 1U;
            memcpy(bytes + i, &word, 4);
            before = log_count;
            assert(RENDER() == -1 && log_count > before);
            word ^= 1U;
            memcpy(bytes + i, &word, 4);
        }
    }
#define NULL_RENDER(member) \
    bundle.member = NULL; before = log_count; \
    assert(RENDER() == -1 && log_count > before); bundle = saved
    NULL_RENDER(request); NULL_RENDER(ppgtt); NULL_RENDER(binary);
    NULL_RENDER(graphics); NULL_RENDER(vertex); NULL_RENDER(viewport);
    NULL_RENDER(vf); NULL_RENDER(shader); NULL_RENDER(urb); NULL_RENDER(sf);
    NULL_RENDER(clip);
    NULL_RENDER(raster);
    NULL_RENDER(sample);
    NULL_RENDER(drawing);
    NULL_RENDER(sbe);
    NULL_RENDER(depth);
    NULL_RENDER(wm);
    NULL_RENDER(inactive);
    NULL_RENDER(context_pool);
    NULL_RENDER(completion);
    NULL_RENDER(binding);
#undef NULL_RENDER
    bundle.fence_context++;
    assert(RENDER() == -1);
    bundle = saved;
    bundle.fence_seqno++;
    assert(RENDER() == -1);
    bundle = saved;
    bundle.software_context_id = 0U;
    assert(RENDER() == -1);
    bundle = saved;
    context_pool.generation++;
    assert(RENDER() == I915_GPU_ENGINE_ERR_STATE);
    context_pool.generation--;
    assert(i915_tkernel_3d_allocate_rcs_context_id(9, &context_pool, &context_id) == 0);
    bundle.software_context_id = context_id;
    assert(RENDER() == -1);
    bundle = saved;
    {
        struct i915_gpu_engine_memory_plan other_memory = *memory;
        other_memory.aperture_offset =
            memory->aperture_offset == 0x02000000U ? 0x04000000U : 0x02000000U;
        assert(i915_tkernel_3d_build_rcs_completion_binding(9, 1U,
            0x1234ULL, 5U, &other_memory, &context_pool, &completion) == 0);
        assert(RENDER() == -1);
        completion = saved_completion;
    }
    assert(RENDER() == 0);
    assert(i915_tkernel_3d_verify_rcs_render_bundle(9, memory, metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_render_bundle(9, NULL, metadata, &bundle) == -1);
    assert(i915_tkernel_3d_verify_rcs_render_bundle(9, memory, NULL, &bundle) == -1);
    assert(i915_tkernel_3d_verify_rcs_render_bundle(10, memory, metadata, &bundle) == -1);
    bundle.request = old_request;
    assert(RENDER() == -1);
    bundle = saved;
    bad_binary.vs_bytes--;
    bundle.binary = &bad_binary;
    assert(RENDER() == -1);
    bundle = saved;
    request->mapping_count++;
    assert(RENDER() == -1);
    request->mapping_count--;
    ppgtt->tables[6][511] ^= 1ULL;
    assert(RENDER() == I915_GPU_ENGINE_ERR_STATE);
    ppgtt->tables[6][511] ^= 1ULL;
    assert(RENDER() == 0);
    assert(!memcmp(&bundle, &saved, sizeof(bundle)));
    assert(graphics->missing_dependencies == 0x3f && !graphics->execution_permitted);
#undef RENDER
}

static void check_viewport_mapping_payload(void) {
    static struct i915_gpu_engine_memory_plan memory, saved_memory;
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    struct i915_tkernel_3d_rcs_shader_metadata saved_metadata = metadata;
    static struct i915_gpu_engine_ppgtt_request request, saved_request, old_request;
    static struct i915_gpu_engine_ppgtt_image ppgtt, old_ppgtt, saved_ppgtt;
    static struct i915_tkernel_3d_rcs_viewport_payload saved;
    static struct i915_tkernel_3d_rcs_graphics_payload graphics, saved_graphics;
    const struct i915_tkernel_3d_rcs_shader_binary binary = {
        payload_vs, sizeof(payload_vs), payload_ps, sizeof(payload_ps)
    };
    static union {
        struct i915_gpu_engine_ppgtt_request request;
        struct i915_tkernel_3d_rcs_viewport_payload payload;
        unsigned char bytes[sizeof(struct i915_gpu_engine_ppgtt_request) + 4];
    } alias, alias_saved;
    unsigned i, j, bit, before, changed = 0;
    uint32_t word, page, table;
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    saved_memory = memory;
    assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(9, &memory, &metadata, &old_request) == 0);
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46d2, &old_request, &old_ppgtt) == 0);
    memset(&request, 0xA5, sizeof(request));
    assert(i915_tkernel_3d_build_rcs_viewport_ppgtt_request(9, &memory, &metadata, &request) == 0);
    assert(i915_tkernel_3d_verify_rcs_viewport_ppgtt_request(9, &memory, &metadata, &request) == 0);
    assert(request.mapping_count == 12 && old_request.mapping_count == 11);
    assert(!memcmp(request.table_physical, old_request.table_physical, sizeof(request.table_physical)));
    assert(!memcmp(request.mappings, old_request.mappings, 11 * sizeof(request.mappings[0])));
    assert(request.mappings[11].virtual_address == 0x02621000ULL);
    assert(request.mappings[11].physical_address == 0x40621000ULL);
    assert(i915_tkernel_3d_verify_rcs_graphics_ppgtt_request(9, &memory, &metadata, &request) == -1);
    assert(i915_tkernel_3d_verify_rcs_viewport_ppgtt_request(9, &memory, &metadata, &old_request) == -1);
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46d2, &request, &ppgtt) == 0);
    saved_ppgtt = ppgtt;
    saved_request = request;
    memset(&viewport_payload, 0xA5, sizeof(viewport_payload));
#define BUILD_VP() i915_tkernel_3d_build_rcs_viewport_payload(9, &memory, &metadata, &request, &viewport_payload)
#define VERIFY_VP() i915_tkernel_3d_verify_rcs_viewport_payload(9, &memory, &metadata, &request, &viewport_payload)
#define BUNDLE_VP() i915_tkernel_3d_verify_rcs_viewport_bundle(9, &memory, &metadata, &request, &ppgtt, &viewport_payload)
    assert(BUILD_VP() == 0 && VERIFY_VP() == 0 && BUNDLE_VP() == 0);
    saved = viewport_payload;
    for (i = 32; i < 35; i++) {
        viewport_payload.words[i] = 0;
        viewport_payload.known_bits[i] = UINT32_MAX;
    }
    before = log_count;
    assert(VERIFY_VP() == -1 && BUNDLE_VP() == -1 && log_count > before);
    viewport_payload = saved;
    for (i = 64; i < 70; i++) {
        viewport_payload.words[i] = 0;
        viewport_payload.known_bits[i] = UINT32_MAX;
    }
    before = log_count;
    assert(VERIFY_VP() == -1 && BUNDLE_VP() == -1 && log_count > before);
    viewport_payload = saved;
    memset(&graphics, 0xA5, sizeof(graphics));
    saved_graphics = graphics;
    assert(i915_tkernel_3d_build_rcs_graphics_payload(9, &memory, &metadata, &request,
        &binary, &graphics) == -1);
    assert(i915_tkernel_3d_verify_rcs_graphics_payload(9, &memory, &metadata, &request,
        &binary, &graphics) == -1);
    assert(!memcmp(&graphics, &saved_graphics, sizeof(graphics)));
    check_render_bundle(&memory, &metadata, &old_request, &request, &ppgtt, &graphics, &binary);
    assert(i915_tkernel_3d_verify_rcs_viewport_bundle(9, &memory, &metadata,
        &request, &old_ppgtt, &viewport_payload) == I915_GPU_ENGINE_ERR_STATE);
    assert(i915_tkernel_3d_build_rcs_viewport_payload(9, &memory, &metadata,
        &old_request, &viewport_payload) == -1);
    assert(!memcmp(&viewport_payload, &saved, sizeof(saved)));
    assert(viewport_payload.candidate.base.missing_dependencies == 0x3f);
    assert(!viewport_payload.candidate.base.execution_permitted);
    page = viewport_payload.candidate.dynamic_offset / 4096;
    table = 3 + page / 512;
    assert(ppgtt.tables[table][page % 512] == 0x4062101bULL);
    for (i = 0; i < I915_GPU_ENGINE_PPGTT_TABLES; i++) {
        for (j = 0; j < I915_GPU_ENGINE_PPGTT_ENTRIES; j++) {
            if (ppgtt.tables[i][j] != old_ppgtt.tables[i][j]) {
                assert(i == table && j == page % 512);
                assert(old_ppgtt.tables[i][j] == 0);
                changed++;
            }
            ppgtt.tables[i][j] ^= 1ULL;
            before = log_count;
            assert(BUNDLE_VP() == I915_GPU_ENGINE_ERR_STATE && log_count > before);
            ppgtt.tables[i][j] ^= 1ULL;
        }
    }
    assert(changed == 1);
    assert(!memcmp(viewport_payload.words + 16, viewport_payload.candidate.viewport_words, 64));
    assert(!memcmp(viewport_payload.known_bits + 16, viewport_payload.candidate.viewport_known_bits, 64));
    assert(!memcmp(viewport_payload.words + 32, viewport_payload.candidate.blend_words, 12));
    assert(!memcmp(viewport_payload.known_bits + 32, viewport_payload.candidate.blend_known_bits, 12));
    assert(!memcmp(viewport_payload.words + 64, viewport_payload.candidate.cc_words, 24));
    assert(!memcmp(viewport_payload.known_bits + 64, viewport_payload.candidate.cc_known_bits, 24));
    for (i = 0; i < 1024; i++) {
        if (i < 16 || (i >= 35 && i < 64) || i >= 70) {
            assert(viewport_payload.words[i] == 0);
            assert(viewport_payload.known_bits[i] == UINT32_MAX);
        }
    }
    /* Every candidate bit and one bit per page value/mask dword. */
    for (i = 0; i < sizeof(viewport_payload); i += 4) {
        unsigned bits = i < sizeof(viewport_payload.candidate) ? 32 : 1;
        for (bit = 0; bit < bits; bit++) {
            memcpy(&word, (unsigned char *)&viewport_payload + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&viewport_payload + i, &word, 4);
            before = log_count;
            assert(VERIFY_VP() == -1 && log_count > before);
            viewport_payload = saved;
        }
    }
    for (i = 0; i < sizeof(request); i += 4) {
        memcpy(&word, (unsigned char *)&request + i, 4);
        word ^= 1U;
        memcpy((unsigned char *)&request + i, &word, 4);
        before = log_count;
        assert(BUILD_VP() == -1 && VERIFY_VP() == -1 && log_count > before);
        assert(!memcmp(&viewport_payload, &saved, sizeof(saved)));
        request = saved_request;
    }
    request.mappings[12].virtual_address = 0x02622000ULL;
    request.mappings[12].physical_address = 0x40622000ULL;
    request.mapping_count = 13;
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46d2, &request, &ppgtt) == 0);
    assert(BUNDLE_VP() == -1);
    request = saved_request;
    ppgtt = saved_ppgtt;
    ppgtt.generation++;
    assert(BUNDLE_VP() == I915_GPU_ENGINE_ERR_STATE);
    ppgtt = saved_ppgtt;
    for (i = 0; i < sizeof(metadata); i += 4) {
        word = UINT32_MAX;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        assert(BUILD_VP() == -1 && VERIFY_VP() == -1);
        assert(!memcmp(&viewport_payload, &saved, sizeof(saved)));
        assert(i915_tkernel_3d_build_rcs_viewport_ppgtt_request(9, &memory, &metadata, &request) == -1);
        assert(!memcmp(&request, &saved_request, sizeof(request)));
        metadata = saved_metadata;
    }
    memory.blocks[4].offset += 64;
    assert(BUILD_VP() == -1 && VERIFY_VP() == -1);
    assert(i915_tkernel_3d_build_rcs_viewport_ppgtt_request(9, &memory, &metadata, &request) == -1);
    memory = saved_memory;
    for (i = 0; i < 4; i++) {
        assert(i915_tkernel_3d_build_rcs_viewport_payload(9, i == 0 ? NULL : &memory,
            i == 1 ? NULL : &metadata, i == 2 ? NULL : &request,
            i == 3 ? NULL : &viewport_payload) == -1);
        assert(i915_tkernel_3d_verify_rcs_viewport_payload(9, i == 0 ? NULL : &memory,
            i == 1 ? NULL : &metadata, i == 2 ? NULL : &request,
            i == 3 ? NULL : &viewport_payload) == -1);
    }
    assert(i915_tkernel_3d_verify_rcs_viewport_bundle(9, &memory, &metadata,
        &request, NULL, &viewport_payload) == -1);
    for (i = 0; i < 3; i++) {
        assert(i915_tkernel_3d_build_rcs_viewport_ppgtt_request(9,
            i == 0 ? NULL : &memory, i == 1 ? NULL : &metadata, i == 2 ? NULL : &request) == -1);
        assert(i915_tkernel_3d_verify_rcs_viewport_ppgtt_request(9,
            i == 0 ? NULL : &memory, i == 1 ? NULL : &metadata, i == 2 ? NULL : &request) == -1);
    }
    assert(i915_tkernel_3d_build_rcs_viewport_ppgtt_request(0, &memory, &metadata, &request) == -1);
    assert(i915_tkernel_3d_build_rcs_viewport_payload(0, &memory, &metadata,
        &request, &viewport_payload) == -1);
    assert(i915_tkernel_3d_verify_rcs_viewport_payload(0, &memory, &metadata,
        &request, &viewport_payload) == -1);
    for (i = 0; i <= 4; i += 4) {
        for (j = 0; j < 3; j++) {
            const struct i915_gpu_engine_memory_plan *m = &memory;
            const struct i915_tkernel_3d_rcs_shader_metadata *s = &metadata;
            const struct i915_gpu_engine_ppgtt_request *r = &request;
            memset(&alias, 0xA5, sizeof(alias));
            if (j == 0) {
                memcpy(alias.bytes + i, &memory, sizeof(memory));
                m = (const struct i915_gpu_engine_memory_plan *)(alias.bytes + i);
            } else if (j == 1) {
                memcpy(alias.bytes + i, &metadata, sizeof(metadata));
                s = (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i);
            } else {
                memcpy(alias.bytes + i, &request, sizeof(request));
                r = (const struct i915_gpu_engine_ppgtt_request *)(alias.bytes + i);
            }
            alias_saved = alias;
            assert(i915_tkernel_3d_build_rcs_viewport_payload(9, m, s, r, &alias.payload) == -1);
            assert(i915_tkernel_3d_verify_rcs_viewport_payload(9, m, s, r, &alias.payload) == -1);
            assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
            if (j < 2) {
                assert(i915_tkernel_3d_build_rcs_viewport_ppgtt_request(9, m, s, &alias.request) == -1);
                assert(i915_tkernel_3d_verify_rcs_viewport_ppgtt_request(9, m, s, &alias.request) == -1);
                assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
            }
        }
    }
    assert(!memcmp(&viewport_payload, &saved, sizeof(saved)));
    assert(!memcmp(&request, &saved_request, sizeof(request)));
    assert(!memcmp(&ppgtt, &saved_ppgtt, sizeof(ppgtt)));
    assert(!memcmp(&memory, &saved_memory, sizeof(memory)));
    request.generation = 10;
    ppgtt.generation = 10;
    assert(i915_tkernel_3d_verify_rcs_viewport_bundle(10, &memory, &metadata,
        &request, &ppgtt, &viewport_payload) == 0);
    request = saved_request; ppgtt = saved_ppgtt;
    metadata.vs_grf_start = 31;
    assert(BUILD_VP() == 0 && BUNDLE_VP() == 0);
    assert(!memcmp(&viewport_payload, &saved, sizeof(saved)));
    check_render_bundle(&memory, &metadata, &old_request, &request, &ppgtt, &graphics, &binary);
    metadata = saved_metadata;
    assert(i915_gpu_engine_plan_dma_memory(0x04000000U, 65536U, &memory) == 0);
    assert(i915_tkernel_3d_build_rcs_viewport_ppgtt_request(9, &memory, &metadata, &request) == 0);
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46d2, &request, &ppgtt) == 0);
    assert(BUILD_VP() == 0 && BUNDLE_VP() == 0);
    assert(request.mappings[11].virtual_address == 0x04621000ULL);
    assert(viewport_payload.candidate.viewport_address == 0x04621040U);
    assert(viewport_payload.candidate.pointer_words[1] == 64);
    assert(viewport_payload.candidate.blend_address == 0x04621080U);
    assert(viewport_payload.candidate.blend_pointer_words[1] == 129);
    assert(viewport_payload.candidate.cc_address == 0x04621100U);
    assert(viewport_payload.candidate.cc_pointer_words[1] == 257);
    assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(9, &memory, &metadata, &old_request) == 0);
    check_render_bundle(&memory, &metadata, &old_request, &request, &ppgtt, &graphics, &binary);
    memory = saved_memory; request = saved_request; ppgtt = saved_ppgtt;
    assert(BUILD_VP() == 0 && BUNDLE_VP() == 0);
    assert(!memcmp(&viewport_payload, &saved, sizeof(saved)));
#undef BUILD_VP
#undef VERIFY_VP
#undef BUNDLE_VP
}
static struct i915_tkernel_3d_rcs_viewport_candidate viewport_candidate;
static void check_viewport_candidate(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    struct i915_tkernel_3d_rcs_shader_metadata saved_metadata = metadata;
    static struct i915_gpu_engine_memory_plan memory, saved_memory;
    static struct i915_tkernel_3d_rcs_viewport_candidate saved;
    static struct i915_tkernel_3d_rcs_coordinates coordinates;
    static struct i915_gpu_engine_ppgtt_request request;
    static struct i915_gpu_engine_ppgtt_image ppgtt;
    static union {
        struct i915_tkernel_3d_rcs_viewport_candidate candidate;
        unsigned char bytes[sizeof(struct i915_tkernel_3d_rcs_viewport_candidate) + 4];
    } alias, alias_saved;
    unsigned i, j, bit, before;
    uint32_t word, page;
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    saved_memory = memory;
#define BUILD_VIEWPORT() i915_tkernel_3d_build_rcs_viewport_candidate(&memory, &metadata, &viewport_candidate)
#define VERIFY_VIEWPORT() i915_tkernel_3d_verify_rcs_viewport_candidate(&memory, &metadata, &viewport_candidate)
    assert(BUILD_VIEWPORT() == 0 && VERIFY_VIEWPORT() == 0);
    assert(sizeof(viewport_candidate) == 148 * sizeof(uint32_t));
    assert(viewport_candidate.base.missing_dependencies == 0x3f);
    assert(!viewport_candidate.base.execution_permitted);
    assert(viewport_candidate.dynamic_offset == 0x621000U);
    assert(viewport_candidate.dynamic_base == 0x02621000U);
    assert(viewport_candidate.viewport_offset == 64);
    assert(viewport_candidate.viewport_address == 0x02621040U);
    assert(viewport_candidate.viewport_offset + 64 <= 4096);
    assert(i915_tkernel_3d_build_rcs_coordinates(&metadata, &coordinates) == 0);
    assert(!memcmp(viewport_candidate.viewport_words, coordinates.viewport_words, 64));
    assert(!memcmp(viewport_candidate.viewport_known_bits, coordinates.viewport_known_bits, 64));
    assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(9, &memory, &metadata, &request) == 0);
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46d2, &request, &ppgtt) == 0);
    page = viewport_candidate.dynamic_offset / 4096;
    assert(ppgtt.tables[3 + page / 512][page % 512] == 0);
    saved = viewport_candidate;
    for (i = 0; i < sizeof(viewport_candidate); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&viewport_candidate + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&viewport_candidate + i, &word, 4);
            before = log_count;
            assert(VERIFY_VIEWPORT() == -1 && log_count > before);
            viewport_candidate = saved;
        }
    }
    for (i = 0; i < sizeof(metadata); i += 4) {
        word = UINT32_MAX;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        assert(BUILD_VIEWPORT() == -1 && VERIFY_VIEWPORT() == -1);
        assert(!memcmp(&viewport_candidate, &saved, sizeof(saved)));
        metadata = saved_metadata;
    }
    memory.blocks[4].offset += 64;
    assert(BUILD_VIEWPORT() == -1 && VERIFY_VIEWPORT() == -1);
    memory = saved_memory;
    for (i = 0; i < 3; i++) {
        assert(i915_tkernel_3d_build_rcs_viewport_candidate(i == 0 ? NULL : &memory,
            i == 1 ? NULL : &metadata, i == 2 ? NULL : &viewport_candidate) == -1);
        assert(i915_tkernel_3d_verify_rcs_viewport_candidate(i == 0 ? NULL : &memory,
            i == 1 ? NULL : &metadata, i == 2 ? NULL : &viewport_candidate) == -1);
    }
    for (i = 0; i <= 4; i += 4) {
        for (j = 0; j < 2; j++) {
            const struct i915_gpu_engine_memory_plan *m = &memory;
            const struct i915_tkernel_3d_rcs_shader_metadata *s = &metadata;
            memset(&alias, 0xA5, sizeof(alias));
            if (j == 0) {
                memcpy(alias.bytes + i, &memory, sizeof(memory));
                m = (const struct i915_gpu_engine_memory_plan *)(alias.bytes + i);
            } else {
                memcpy(alias.bytes + i, &metadata, sizeof(metadata));
                s = (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i);
            }
            alias_saved = alias;
            assert(i915_tkernel_3d_build_rcs_viewport_candidate(m, s, &alias.candidate) == -1);
            assert(i915_tkernel_3d_verify_rcs_viewport_candidate(m, s, &alias.candidate) == -1);
            assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
    assert(!memcmp(&viewport_candidate, &saved, sizeof(saved)));
    assert(!memcmp(&memory, &saved_memory, sizeof(memory)));
    assert(!memcmp(&metadata, &saved_metadata, sizeof(metadata)));
    assert(i915_gpu_engine_plan_dma_memory(0x04000000U, 65536U, &memory) == 0);
    assert(BUILD_VIEWPORT() == 0 && VERIFY_VIEWPORT() == 0);
    assert(viewport_candidate.dynamic_base == 0x04621000U);
    assert(viewport_candidate.viewport_address == 0x04621040U);
    assert(viewport_candidate.pointer_words[1] == 64);
    memory = saved_memory;
    metadata.vs_grf_start = 31;
    assert(BUILD_VIEWPORT() == 0 && !memcmp(&viewport_candidate, &saved, sizeof(saved)));
#undef BUILD_VIEWPORT
#undef VERIFY_VIEWPORT
}
static struct i915_tkernel_3d_rcs_sf_fields sf_fields;
static void check_sf_fields(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    struct i915_tkernel_3d_rcs_shader_metadata saved_metadata = metadata;
    static struct i915_tkernel_3d_rcs_urb_fields urb, saved_urb;
    static struct i915_tkernel_3d_rcs_sf_fields saved;
    static union {
        struct i915_tkernel_3d_rcs_sf_fields fields;
        unsigned char bytes[sizeof(struct i915_tkernel_3d_rcs_urb_fields) + 4];
    } alias, alias_saved;
    unsigned i, j, bit, before;
    uint32_t word;
    assert(i915_tkernel_3d_build_rcs_urb_fields(&metadata, &urb) == 0);
#define BUILD_SF() i915_tkernel_3d_build_rcs_sf_fields(&metadata, &urb, &sf_fields)
#define VERIFY_SF() i915_tkernel_3d_verify_rcs_sf_fields(&metadata, &urb, &sf_fields)
    assert(BUILD_SF() == 0 && VERIFY_SF() == 0);
    assert(sizeof(sf_fields) == 10 * sizeof(uint32_t));
    assert(sf_fields.missing_dependencies == 0x3f && !sf_fields.execution_permitted);
    saved = sf_fields;
    saved_urb = urb;
    for (i = 0; i < sizeof(sf_fields); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&sf_fields + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&sf_fields + i, &word, 4);
            before = log_count;
            assert(VERIFY_SF() == -1 && log_count > before);
            sf_fields = saved;
        }
    }
    for (i = 0; i < sizeof(urb); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&urb + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&urb + i, &word, 4);
            before = log_count;
            assert(BUILD_SF() == -1 && VERIFY_SF() == -1 && log_count > before);
            assert(!memcmp(&sf_fields, &saved, sizeof(saved)));
            urb = saved_urb;
        }
    }
    for (i = 0; i < sizeof(metadata); i += 4) {
        word = UINT32_MAX;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        assert(BUILD_SF() == -1 && VERIFY_SF() == -1);
        assert(!memcmp(&sf_fields, &saved, sizeof(saved)));
        metadata = saved_metadata;
    }
    for (i = 0; i < 3; i++) {
        assert(i915_tkernel_3d_build_rcs_sf_fields(i == 0 ? NULL : &metadata,
            i == 1 ? NULL : &urb, i == 2 ? NULL : &sf_fields) == -1);
        assert(i915_tkernel_3d_verify_rcs_sf_fields(i == 0 ? NULL : &metadata,
            i == 1 ? NULL : &urb, i == 2 ? NULL : &sf_fields) == -1);
    }
    for (i = 0; i <= 4; i += 4) {
        for (j = 0; j < 2; j++) {
            const struct i915_tkernel_3d_rcs_shader_metadata *m = &metadata;
            const struct i915_tkernel_3d_rcs_urb_fields *u = &urb;
            memset(&alias, 0xA5, sizeof(alias));
            if (j == 0) {
                memcpy(alias.bytes + i, &metadata, sizeof(metadata));
                m = (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i);
            } else {
                memcpy(alias.bytes + i, &urb, sizeof(urb));
                u = (const struct i915_tkernel_3d_rcs_urb_fields *)(alias.bytes + i);
            }
            alias_saved = alias;
            assert(i915_tkernel_3d_build_rcs_sf_fields(m, u, &alias.fields) == -1);
            assert(i915_tkernel_3d_verify_rcs_sf_fields(m, u, &alias.fields) == -1);
            assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
    assert(!memcmp(&metadata, &saved_metadata, sizeof(metadata)));
    assert(!memcmp(&urb, &saved_urb, sizeof(urb)));
    assert(!memcmp(&sf_fields, &saved, sizeof(saved)));
    metadata.vs_grf_start = 31;
    metadata.ps_grf_start8 = 127;
    assert(BUILD_SF() == 0 && VERIFY_SF() == 0);
    assert(!memcmp(&sf_fields, &saved, sizeof(saved)));
#undef BUILD_SF
#undef VERIFY_SF
}
static struct i915_tkernel_3d_rcs_urb_transition urb_transition;
static uint32_t urb_transition_change_mask;
static void check_urb_transition(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    struct i915_tkernel_3d_rcs_shader_metadata saved_metadata = metadata;
    struct i915_tkernel_3d_rcs_urb_previous previous = {
        {1, 1, 1, 1}, {64, 0, 0, 0}, {4, 4, 4, 4}
    };
    struct i915_tkernel_3d_rcs_urb_previous saved_previous;
    static struct i915_tkernel_3d_rcs_urb_transition saved;
    static union {
        struct i915_tkernel_3d_rcs_urb_transition output;
        unsigned char bytes[sizeof(struct i915_tkernel_3d_rcs_urb_transition) + 4];
    } alias, alias_saved;
    unsigned branch, i, j, bit, before;
    uint32_t word;
#define BUILD_URB_TRANS() i915_tkernel_3d_build_rcs_urb_transition(&metadata, &previous, &urb_transition)
#define VERIFY_URB_TRANS() i915_tkernel_3d_verify_rcs_urb_transition(&metadata, &previous, &urb_transition)
    saved_previous = previous;
    for (i = 0; i < 12; i++) {
        if (i < 4)
            previous.size[i]++;
        else if (i < 8)
            previous.entries[i - 4] += 8;
        else
            previous.start[i - 8]++;
        assert(BUILD_URB_TRANS() == 0 && VERIFY_URB_TRANS() == 0);
        assert(urb_transition.workaround_dwords == ((i % 4 == 2) ? 14 : 0));
        if (urb_transition.workaround_dwords != 0)
            urb_transition_change_mask |= 1U << i;
        previous = saved_previous;
    }
    for (branch = 0; branch < 2; branch++) {
        if (branch) {
            previous.entries[0] = 256;
            previous.size[2] = 2;
            previous.entries[2] = 40;
            previous.start[2] = 8;
        }
        assert(BUILD_URB_TRANS() == 0 && VERIFY_URB_TRANS() == 0);
        assert(sizeof(urb_transition) == 52 * sizeof(uint32_t));
        assert(urb_transition.workaround_dwords == (branch ? 14 : 0));
        assert(urb_transition.required_render_urb_bytes == (branch ? 49152 : 40960));
        assert(urb_transition.next.missing_dependencies == 0x3f);
        assert(!urb_transition.next.execution_permitted);
        saved = urb_transition;
        for (i = 0; i < sizeof(urb_transition); i += 4) {
            for (bit = 0; bit < 32; bit++) {
                memcpy(&word, (unsigned char *)&urb_transition + i, 4);
                word ^= 1U << bit;
                memcpy((unsigned char *)&urb_transition + i, &word, 4);
                before = log_count;
                assert(VERIFY_URB_TRANS() == -1 && log_count > before);
                urb_transition = saved;
            }
        }
    }
    saved_previous = previous;
    for (i = 0; i < sizeof(previous); i += 4) {
        word = UINT32_MAX;
        memcpy((unsigned char *)&previous + i, &word, 4);
        before = log_count;
        assert(BUILD_URB_TRANS() == -1 && VERIFY_URB_TRANS() == -1);
        assert(log_count > before && !memcmp(&urb_transition, &saved, sizeof(saved)));
        previous = saved_previous;
    }
    for (i = 0; i < sizeof(metadata); i += 4) {
        word = UINT32_MAX;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        assert(BUILD_URB_TRANS() == -1 && VERIFY_URB_TRANS() == -1);
        assert(!memcmp(&urb_transition, &saved, sizeof(saved)));
        metadata = saved_metadata;
    }
    for (i = 0; i < 4; i++) {
        previous.size[i] = 0;
        assert(BUILD_URB_TRANS() == -1);
        previous = saved_previous;
        previous.start[i] = 3;
        assert(BUILD_URB_TRANS() == -1);
        previous = saved_previous;
        previous.entries[i] = 1;
        assert(BUILD_URB_TRANS() == -1);
        previous = saved_previous;
    }
    previous.entries[0] = 0;
    assert(BUILD_URB_TRANS() == -1);
    previous = saved_previous;
    for (i = 0; i < 3; i++) {
        assert(i915_tkernel_3d_build_rcs_urb_transition(i == 0 ? NULL : &metadata,
            i == 1 ? NULL : &previous, i == 2 ? NULL : &urb_transition) == -1);
        assert(i915_tkernel_3d_verify_rcs_urb_transition(i == 0 ? NULL : &metadata,
            i == 1 ? NULL : &previous, i == 2 ? NULL : &urb_transition) == -1);
    }
    for (i = 0; i <= 4; i += 4) {
        for (j = 0; j < 2; j++) {
            const struct i915_tkernel_3d_rcs_shader_metadata *m = &metadata;
            const struct i915_tkernel_3d_rcs_urb_previous *p = &previous;
            memset(&alias, 0xA5, sizeof(alias));
            if (j == 0) {
                memcpy(alias.bytes + i, &metadata, sizeof(metadata));
                m = (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i);
            } else {
                memcpy(alias.bytes + i, &previous, sizeof(previous));
                p = (const struct i915_tkernel_3d_rcs_urb_previous *)(alias.bytes + i);
            }
            alias_saved = alias;
            assert(i915_tkernel_3d_build_rcs_urb_transition(m, p, &alias.output) == -1);
            assert(i915_tkernel_3d_verify_rcs_urb_transition(m, p, &alias.output) == -1);
            assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
    assert(!memcmp(&previous, &saved_previous, sizeof(previous)));
    assert(!memcmp(&metadata, &saved_metadata, sizeof(metadata)));
    assert(!memcmp(&urb_transition, &saved, sizeof(saved)));
    previous.size[0] = 512;
    previous.start[0] = 127;
    assert(BUILD_URB_TRANS() == 0 && VERIFY_URB_TRANS() == 0);
    assert(urb_transition.temporary_words[0][1] == (127U << 25 | 511U << 16 | 256U));
    assert(urb_transition.required_render_urb_bytes == 127U * 8192 + 256U * 512 * 64);
    previous = saved_previous;
    assert(BUILD_URB_TRANS() == 0);
    assert(!memcmp(&urb_transition, &saved, sizeof(saved)));
#undef BUILD_URB_TRANS
#undef VERIFY_URB_TRANS
}
static struct i915_tkernel_3d_rcs_urb_fragment urb_fragment[2];
static void check_urb_fragment(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    struct i915_tkernel_3d_rcs_urb_previous previous = {
        {1, 1, 1, 1}, {64, 0, 0, 0}, {4, 4, 4, 4}
    };
    static struct i915_tkernel_3d_rcs_urb_transition transition, saved_transition;
    static struct i915_tkernel_3d_rcs_urb_fragment saved;
    static union {
        struct i915_tkernel_3d_rcs_urb_fragment fragment;
        unsigned char bytes[sizeof(transition) + sizeof(saved)];
    } alias, alias_saved;
    struct i915_tkernel_3d_rcs_urb_fragment *fragment;
    uint32_t word;
    unsigned branch, i, bit, object, before;
#define URB_FRAG_BUILD(m,p,t,o) i915_tkernel_3d_build_rcs_urb_fragment(m,p,t,o)
#define URB_FRAG_VERIFY(m,p,t,o) i915_tkernel_3d_verify_rcs_urb_fragment(m,p,t,o)
    for (branch = 0; branch < 2; branch++) {
        if (branch) {
            previous.entries[0] = 256;
            previous.size[2] = 2;
            previous.entries[2] = 40;
            previous.start[2] = 8;
        }
        fragment = &urb_fragment[branch];
        assert(i915_tkernel_3d_build_rcs_urb_transition(&metadata, &previous, &transition) == 0);
        assert(URB_FRAG_BUILD(&metadata, &previous, &transition, fragment) == 0);
        assert(URB_FRAG_VERIFY(&metadata, &previous, &transition, fragment) == 0);
        assert(sizeof(*fragment) == 192);
        assert(fragment->dword_count == (branch ? 22 : 8));
        assert(fragment->required_render_urb_bytes == (branch ? 49152 : 40960));
        assert(fragment->missing_dependencies == 0x3f && !fragment->execution_permitted);
        saved = *fragment;
        saved_transition = transition;
        for (i = 0; i < sizeof(*fragment); i += 4) {
            for (bit = 0; bit < 32; bit++) {
                memcpy(&word, (unsigned char *)fragment + i, 4);
                word ^= 1U << bit;
                memcpy((unsigned char *)fragment + i, &word, 4);
                before = log_count;
                assert(URB_FRAG_VERIFY(&metadata, &previous, &transition, fragment) == -1);
                assert(log_count > before);
                *fragment = saved;
            }
        }
        for (i = 0; i < sizeof(transition); i += 4) {
            memcpy(&word, (unsigned char *)&transition + i, 4);
            word ^= 1U;
            memcpy((unsigned char *)&transition + i, &word, 4);
            before = log_count;
            assert(URB_FRAG_BUILD(&metadata, &previous, &transition, fragment) == -1);
            assert(URB_FRAG_VERIFY(&metadata, &previous, &transition, fragment) == -1);
            assert(log_count > before && !memcmp(fragment, &saved, sizeof(saved)));
            transition = saved_transition;
        }
        previous.start[2]++;
        assert(URB_FRAG_BUILD(&metadata, &previous, &transition, fragment) == -1);
        assert(URB_FRAG_VERIFY(&metadata, &previous, &transition, fragment) == -1);
        assert(!memcmp(fragment, &saved, sizeof(saved)));
        previous.start[2]--;
        previous.size[0] = 0;
        assert(URB_FRAG_BUILD(&metadata, &previous, &transition, fragment) == -1);
        assert(URB_FRAG_VERIFY(&metadata, &previous, &transition, fragment) == -1);
        assert(!memcmp(fragment, &saved, sizeof(saved)));
        previous.size[0] = 1;
        metadata.device_id ^= 1U;
        assert(URB_FRAG_BUILD(&metadata, &previous, &transition, fragment) == -1);
        assert(URB_FRAG_VERIFY(&metadata, &previous, &transition, fragment) == -1);
        assert(!memcmp(fragment, &saved, sizeof(saved)));
        metadata = i915_tkernel_3d_offline_metadata;
        for (object = 0; object < 4; object++) {
            before = log_count;
            assert(URB_FRAG_BUILD(object == 0 ? NULL : &metadata,
                object == 1 ? NULL : &previous, object == 2 ? NULL : &transition,
                object == 3 ? NULL : fragment) == -1);
            assert(URB_FRAG_VERIFY(object == 0 ? NULL : &metadata,
                object == 1 ? NULL : &previous, object == 2 ? NULL : &transition,
                object == 3 ? NULL : fragment) == -1);
            assert(log_count > before && !memcmp(fragment, &saved, sizeof(saved)));
        }
        for (object = 0; object < 3; object++) {
            for (i = 0; i <= 4; i += 4) {
                const void *overlap = alias.bytes + i;
                memset(&alias, 0xa5, sizeof(alias));
                alias_saved = alias;
                before = log_count;
                assert(URB_FRAG_BUILD(object == 0 ? overlap : &metadata,
                    object == 1 ? overlap : &previous, object == 2 ? overlap : &transition,
                    &alias.fragment) == -1);
                assert(URB_FRAG_VERIFY(object == 0 ? overlap : &metadata,
                    object == 1 ? overlap : &previous, object == 2 ? overlap : &transition,
                    &alias.fragment) == -1);
                assert(log_count > before && !memcmp(&alias, &alias_saved, sizeof(alias)));
            }
        }
    }
    previous.size[0] = 512;
    previous.start[0] = 127;
    assert(i915_tkernel_3d_build_rcs_urb_transition(&metadata, &previous, &transition) == 0);
    assert(URB_FRAG_BUILD(&metadata, &previous, &transition, &saved) == 0);
    assert(URB_FRAG_VERIFY(&metadata, &previous, &transition, &saved) == 0);
    assert(saved.required_render_urb_bytes == 127U * 8192 + 256U * 512 * 64);
#undef URB_FRAG_BUILD
#undef URB_FRAG_VERIFY
}
static struct i915_tkernel_3d_rcs_raster_fragment raster_fragment;
static void check_raster_fragment(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    static struct i915_tkernel_3d_rcs_urb_fields urb;
    static struct i915_tkernel_3d_rcs_clip_fields local_clip;
    static struct i915_tkernel_3d_rcs_raster_fields local_raster;
    static struct i915_tkernel_3d_rcs_sf_fields sf;
    static struct i915_tkernel_3d_rcs_raster_fragment saved;
    static union {
        struct i915_tkernel_3d_rcs_raster_fragment fragment;
        unsigned char bytes[sizeof(urb) + sizeof(raster_fragment)];
    } alias, alias_saved;
    void *objects[4] = { &urb, &local_clip, &local_raster, &sf };
    size_t sizes[4] = { sizeof(urb), sizeof(local_clip), sizeof(local_raster), sizeof(sf) };
    uint32_t word;
    unsigned object, i, bit, before;
    assert(i915_tkernel_3d_build_rcs_urb_fields(&metadata, &urb) == 0);
    assert(i915_tkernel_3d_build_rcs_clip_fields(&metadata, &local_clip) == 0);
    assert(i915_tkernel_3d_build_rcs_raster_fields(&metadata, &local_raster) == 0);
    assert(i915_tkernel_3d_build_rcs_sf_fields(&metadata, &urb, &sf) == 0);
#define RASTER_BUILD(m,u,c,r,s,o) i915_tkernel_3d_build_rcs_raster_fragment(m,u,c,r,s,o)
#define RASTER_VERIFY(m,u,c,r,s,o) i915_tkernel_3d_verify_rcs_raster_fragment(m,u,c,r,s,o)
    assert(RASTER_BUILD(&metadata, &urb, &local_clip, &local_raster, &sf, &raster_fragment) == 0);
    assert(RASTER_VERIFY(&metadata, &urb, &local_clip, &local_raster, &sf, &raster_fragment) == 0);
    saved = raster_fragment;
    assert(sizeof(raster_fragment) == 112);
    assert(raster_fragment.missing_dependencies == 0x3f && !raster_fragment.execution_permitted);
    for (i = 0; i < sizeof(raster_fragment); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&raster_fragment + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&raster_fragment + i, &word, 4);
            before = log_count;
            assert(RASTER_VERIFY(&metadata, &urb, &local_clip, &local_raster, &sf, &raster_fragment) == -1);
            assert(log_count > before);
            raster_fragment = saved;
        }
    }
    for (object = 0; object < 4; object++) {
        for (i = 0; i < sizes[object]; i += 4) {
            memcpy(&word, (unsigned char *)objects[object] + i, 4);
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
            before = log_count;
            assert(RASTER_BUILD(&metadata, &urb, &local_clip, &local_raster, &sf, &raster_fragment) == -1);
            assert(RASTER_VERIFY(&metadata, &urb, &local_clip, &local_raster, &sf, &raster_fragment) == -1);
            assert(log_count > before && !memcmp(&raster_fragment, &saved, sizeof(saved)));
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
        }
    }
    metadata.device_id ^= 1U;
    assert(RASTER_BUILD(&metadata, &urb, &local_clip, &local_raster, &sf, &raster_fragment) == -1);
    assert(RASTER_VERIFY(&metadata, &urb, &local_clip, &local_raster, &sf, &raster_fragment) == -1);
    assert(!memcmp(&raster_fragment, &saved, sizeof(saved)));
    metadata = i915_tkernel_3d_offline_metadata;
    for (object = 0; object < 6; object++) {
        before = log_count;
        assert(RASTER_BUILD(object == 0 ? NULL : &metadata, object == 1 ? NULL : &urb,
            object == 2 ? NULL : &local_clip, object == 3 ? NULL : &local_raster,
            object == 4 ? NULL : &sf, object == 5 ? NULL : &raster_fragment) == -1);
        assert(RASTER_VERIFY(object == 0 ? NULL : &metadata, object == 1 ? NULL : &urb,
            object == 2 ? NULL : &local_clip, object == 3 ? NULL : &local_raster,
            object == 4 ? NULL : &sf, object == 5 ? NULL : &raster_fragment) == -1);
        assert(log_count > before && !memcmp(&raster_fragment, &saved, sizeof(saved)));
    }
    for (object = 0; object < 5; object++) {
        for (i = 0; i <= 4; i += 4) {
            const void *overlap = alias.bytes + i;
            memset(&alias, 0xa5, sizeof(alias));
            alias_saved = alias;
            before = log_count;
            assert(RASTER_BUILD(object == 0 ? overlap : &metadata, object == 1 ? overlap : &urb,
                object == 2 ? overlap : &local_clip, object == 3 ? overlap : &local_raster,
                object == 4 ? overlap : &sf, &alias.fragment) == -1);
            assert(RASTER_VERIFY(object == 0 ? overlap : &metadata, object == 1 ? overlap : &urb,
                object == 2 ? overlap : &local_clip, object == 3 ? overlap : &local_raster,
                object == 4 ? overlap : &sf, &alias.fragment) == -1);
            assert(log_count > before && !memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
#undef RASTER_BUILD
#undef RASTER_VERIFY
}
static struct i915_tkernel_3d_rcs_depth_surface_fragment depth_surface_fragment;
static void check_depth_surface_fragment(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    static struct i915_tkernel_3d_rcs_depth_fields fields;
    static struct i915_tkernel_3d_rcs_depth_surface_fragment saved;
    static union {
        struct i915_tkernel_3d_rcs_depth_surface_fragment fragment;
        unsigned char bytes[sizeof(fields) + sizeof(saved)];
    } alias, alias_saved;
    uint32_t word;
    unsigned object, i, bit, before;
    assert(i915_tkernel_3d_build_rcs_depth_fields(&metadata, &fields) == 0);
#define DEPTH_SURFACE_BUILD(m,d,o) i915_tkernel_3d_build_rcs_depth_surface_fragment(m,d,o)
#define DEPTH_SURFACE_VERIFY(m,d,o) i915_tkernel_3d_verify_rcs_depth_surface_fragment(m,d,o)
    assert(DEPTH_SURFACE_BUILD(&metadata, &fields, &depth_surface_fragment) == 0);
    assert(DEPTH_SURFACE_VERIFY(&metadata, &fields, &depth_surface_fragment) == 0);
    saved = depth_surface_fragment;
    assert(sizeof(depth_surface_fragment) == 200);
    assert(depth_surface_fragment.missing_dependencies == 0x3f && !depth_surface_fragment.execution_permitted);
    for (i = 0; i < sizeof(depth_surface_fragment); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&depth_surface_fragment + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&depth_surface_fragment + i, &word, 4);
            before = log_count;
            assert(DEPTH_SURFACE_VERIFY(&metadata, &fields, &depth_surface_fragment) == -1);
            assert(log_count > before);
            depth_surface_fragment = saved;
        }
    }
    for (i = 0; i < sizeof(fields); i += 4) {
        memcpy(&word, (unsigned char *)&fields + i, 4);
        word ^= 1U;
        memcpy((unsigned char *)&fields + i, &word, 4);
        before = log_count;
        assert(DEPTH_SURFACE_BUILD(&metadata, &fields, &depth_surface_fragment) == -1);
        assert(DEPTH_SURFACE_VERIFY(&metadata, &fields, &depth_surface_fragment) == -1);
        assert(log_count > before && !memcmp(&depth_surface_fragment, &saved, sizeof(saved)));
        word ^= 1U;
        memcpy((unsigned char *)&fields + i, &word, 4);
    }
    metadata.device_id ^= 1U;
    assert(DEPTH_SURFACE_BUILD(&metadata, &fields, &depth_surface_fragment) == -1);
    assert(DEPTH_SURFACE_VERIFY(&metadata, &fields, &depth_surface_fragment) == -1);
    assert(!memcmp(&depth_surface_fragment, &saved, sizeof(saved)));
    metadata = i915_tkernel_3d_offline_metadata;
    for (object = 0; object < 3; object++) {
        before = log_count;
        assert(DEPTH_SURFACE_BUILD(object == 0 ? NULL : &metadata,
            object == 1 ? NULL : &fields, object == 2 ? NULL : &depth_surface_fragment) == -1);
        assert(DEPTH_SURFACE_VERIFY(object == 0 ? NULL : &metadata,
            object == 1 ? NULL : &fields, object == 2 ? NULL : &depth_surface_fragment) == -1);
        assert(log_count > before && !memcmp(&depth_surface_fragment, &saved, sizeof(saved)));
    }
    for (object = 0; object < 2; object++) {
        for (i = 0; i <= 4; i += 4) {
            const void *overlap = alias.bytes + i;
            memset(&alias, 0xa5, sizeof(alias));
            alias_saved = alias;
            before = log_count;
            assert(DEPTH_SURFACE_BUILD(object == 0 ? overlap : &metadata,
                object == 1 ? overlap : &fields, &alias.fragment) == -1);
            assert(DEPTH_SURFACE_VERIFY(object == 0 ? overlap : &metadata,
                object == 1 ? overlap : &fields, &alias.fragment) == -1);
            assert(log_count > before && !memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
#undef DEPTH_SURFACE_BUILD
#undef DEPTH_SURFACE_VERIFY
}
static struct i915_tkernel_3d_rcs_sample_fragment sample_fragment;
static void check_sample_fragment(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    static struct i915_tkernel_3d_rcs_sample_fields fields;
    static struct i915_tkernel_3d_rcs_sample_fragment saved;
    static union {
        struct i915_tkernel_3d_rcs_sample_fragment fragment;
        unsigned char bytes[sizeof(fields) + sizeof(saved)];
    } alias, alias_saved;
    uint32_t word;
    unsigned object, i, bit, before;
    assert(i915_tkernel_3d_build_rcs_sample_fields(&metadata, &fields) == 0);
#define SAMPLE_BUILD(m,s,o) i915_tkernel_3d_build_rcs_sample_fragment(m,s,o)
#define SAMPLE_VERIFY(m,s,o) i915_tkernel_3d_verify_rcs_sample_fragment(m,s,o)
    assert(SAMPLE_BUILD(&metadata, &fields, &sample_fragment) == 0);
    assert(SAMPLE_VERIFY(&metadata, &fields, &sample_fragment) == 0);
    saved = sample_fragment;
    assert(sizeof(sample_fragment) == 112);
    assert(sample_fragment.missing_dependencies == 0x3f && !sample_fragment.execution_permitted);
    for (i = 0; i < sizeof(sample_fragment); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&sample_fragment + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&sample_fragment + i, &word, 4);
            before = log_count;
            assert(SAMPLE_VERIFY(&metadata, &fields, &sample_fragment) == -1);
            assert(log_count > before);
            sample_fragment = saved;
        }
    }
    for (i = 0; i < sizeof(fields); i += 4) {
        memcpy(&word, (unsigned char *)&fields + i, 4);
        word ^= 1U;
        memcpy((unsigned char *)&fields + i, &word, 4);
        before = log_count;
        assert(SAMPLE_BUILD(&metadata, &fields, &sample_fragment) == -1);
        assert(SAMPLE_VERIFY(&metadata, &fields, &sample_fragment) == -1);
        assert(log_count > before && !memcmp(&sample_fragment, &saved, sizeof(saved)));
        word ^= 1U;
        memcpy((unsigned char *)&fields + i, &word, 4);
    }
    metadata.device_id ^= 1U;
    assert(SAMPLE_BUILD(&metadata, &fields, &sample_fragment) == -1);
    assert(SAMPLE_VERIFY(&metadata, &fields, &sample_fragment) == -1);
    assert(!memcmp(&sample_fragment, &saved, sizeof(saved)));
    metadata = i915_tkernel_3d_offline_metadata;
    for (object = 0; object < 3; object++) {
        before = log_count;
        assert(SAMPLE_BUILD(object == 0 ? NULL : &metadata,
            object == 1 ? NULL : &fields, object == 2 ? NULL : &sample_fragment) == -1);
        assert(SAMPLE_VERIFY(object == 0 ? NULL : &metadata,
            object == 1 ? NULL : &fields, object == 2 ? NULL : &sample_fragment) == -1);
        assert(log_count > before && !memcmp(&sample_fragment, &saved, sizeof(saved)));
    }
    for (object = 0; object < 2; object++) {
        for (i = 0; i <= 4; i += 4) {
            const void *overlap = alias.bytes + i;
            memset(&alias, 0xa5, sizeof(alias));
            alias_saved = alias;
            before = log_count;
            assert(SAMPLE_BUILD(object == 0 ? overlap : &metadata,
                object == 1 ? overlap : &fields, &alias.fragment) == -1);
            assert(SAMPLE_VERIFY(object == 0 ? overlap : &metadata,
                object == 1 ? overlap : &fields, &alias.fragment) == -1);
            assert(log_count > before && !memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
#undef SAMPLE_BUILD
#undef SAMPLE_VERIFY
}
static struct i915_tkernel_3d_rcs_pixel_fragment pixel_fragment;
static void check_pixel_fragment(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    static struct i915_tkernel_3d_rcs_wm_fields local_wm;
    static struct i915_tkernel_3d_rcs_sbe_fields local_sbe;
    static struct i915_tkernel_3d_rcs_pixel_fragment saved;
    static union {
        struct i915_tkernel_3d_rcs_pixel_fragment fragment;
        unsigned char bytes[sizeof(local_sbe) + sizeof(local_wm) + sizeof(saved)];
    } alias, alias_saved;
    void *objects[2] = { &local_wm, &local_sbe };
    size_t sizes[2] = { sizeof(local_wm), sizeof(local_sbe) };
    uint32_t word;
    unsigned object, i, bit, before;
    assert(i915_tkernel_3d_build_rcs_wm_fields(&metadata, &local_wm) == 0);
    assert(i915_tkernel_3d_build_rcs_sbe_fields(&metadata, &local_sbe) == 0);
#define PIXEL_BUILD(m,w,s,o) i915_tkernel_3d_build_rcs_pixel_fragment(m,w,s,o)
#define PIXEL_VERIFY(m,w,s,o) i915_tkernel_3d_verify_rcs_pixel_fragment(m,w,s,o)
    assert(PIXEL_BUILD(&metadata, &local_wm, &local_sbe, &pixel_fragment) == 0);
    assert(PIXEL_VERIFY(&metadata, &local_wm, &local_sbe, &pixel_fragment) == 0);
    saved = pixel_fragment;
    assert(sizeof(pixel_fragment) == 176);
    assert(pixel_fragment.missing_dependencies == 0x3f && !pixel_fragment.execution_permitted);
    for (i = 0; i < sizeof(pixel_fragment); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&pixel_fragment + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&pixel_fragment + i, &word, 4);
            before = log_count;
            assert(PIXEL_VERIFY(&metadata, &local_wm, &local_sbe, &pixel_fragment) == -1);
            assert(log_count > before);
            pixel_fragment = saved;
        }
    }
    for (object = 0; object < 2; object++) {
        for (i = 0; i < sizes[object]; i += 4) {
            memcpy(&word, (unsigned char *)objects[object] + i, 4);
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
            before = log_count;
            assert(PIXEL_BUILD(&metadata, &local_wm, &local_sbe, &pixel_fragment) == -1);
            assert(PIXEL_VERIFY(&metadata, &local_wm, &local_sbe, &pixel_fragment) == -1);
            assert(log_count > before && !memcmp(&pixel_fragment, &saved, sizeof(saved)));
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
        }
    }
    metadata.device_id ^= 1U;
    assert(PIXEL_BUILD(&metadata, &local_wm, &local_sbe, &pixel_fragment) == -1);
    assert(PIXEL_VERIFY(&metadata, &local_wm, &local_sbe, &pixel_fragment) == -1);
    assert(!memcmp(&pixel_fragment, &saved, sizeof(saved)));
    metadata = i915_tkernel_3d_offline_metadata;
    for (object = 0; object < 4; object++) {
        before = log_count;
        assert(PIXEL_BUILD(object == 0 ? NULL : &metadata, object == 1 ? NULL : &local_wm,
            object == 2 ? NULL : &local_sbe, object == 3 ? NULL : &pixel_fragment) == -1);
        assert(PIXEL_VERIFY(object == 0 ? NULL : &metadata, object == 1 ? NULL : &local_wm,
            object == 2 ? NULL : &local_sbe, object == 3 ? NULL : &pixel_fragment) == -1);
        assert(log_count > before && !memcmp(&pixel_fragment, &saved, sizeof(saved)));
    }
    for (object = 0; object < 3; object++) {
        for (i = 0; i <= 4; i += 4) {
            const void *overlap = alias.bytes + i;
            memset(&alias, 0xa5, sizeof(alias));
            alias_saved = alias;
            before = log_count;
            assert(PIXEL_BUILD(object == 0 ? overlap : &metadata, object == 1 ? overlap : &local_wm,
                object == 2 ? overlap : &local_sbe, &alias.fragment) == -1);
            assert(PIXEL_VERIFY(object == 0 ? overlap : &metadata, object == 1 ? overlap : &local_wm,
                object == 2 ? overlap : &local_sbe, &alias.fragment) == -1);
            assert(log_count > before && !memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
#undef PIXEL_BUILD
#undef PIXEL_VERIFY
}
static struct i915_tkernel_3d_rcs_dynamic_pointer_fragment dynamic_pointer_fragment;
static void check_dynamic_pointer_fragment(void) {
    struct i915_gpu_engine_memory_plan memory;
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    static struct i915_tkernel_3d_rcs_viewport_candidate viewport;
    static struct i915_tkernel_3d_rcs_dynamic_pointer_fragment saved;
    static union {
        struct i915_tkernel_3d_rcs_dynamic_pointer_fragment fragment;
        unsigned char bytes[sizeof(viewport) + sizeof(saved)];
    } alias, alias_saved;
    uint32_t word;
    unsigned object, i, bit, before;
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    assert(i915_tkernel_3d_build_rcs_viewport_candidate(&memory, &metadata, &viewport) == 0);
#define DYNAMIC_BUILD(m,s,v,o) i915_tkernel_3d_build_rcs_dynamic_pointer_fragment(m,s,v,o)
#define DYNAMIC_VERIFY(m,s,v,o) i915_tkernel_3d_verify_rcs_dynamic_pointer_fragment(m,s,v,o)
    assert(DYNAMIC_BUILD(&memory, &metadata, &viewport, &dynamic_pointer_fragment) == 0);
    assert(DYNAMIC_VERIFY(&memory, &metadata, &viewport, &dynamic_pointer_fragment) == 0);
    saved = dynamic_pointer_fragment;
    assert(sizeof(dynamic_pointer_fragment) == 56);
    assert(dynamic_pointer_fragment.missing_dependencies == 0x3f && !dynamic_pointer_fragment.execution_permitted);
    for (i = 0; i < sizeof(dynamic_pointer_fragment); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&dynamic_pointer_fragment + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&dynamic_pointer_fragment + i, &word, 4);
            before = log_count;
            assert(DYNAMIC_VERIFY(&memory, &metadata, &viewport, &dynamic_pointer_fragment) == -1);
            assert(log_count > before);
            dynamic_pointer_fragment = saved;
        }
    }
    for (i = 0; i < sizeof(viewport); i += 4) {
        memcpy(&word, (unsigned char *)&viewport + i, 4);
        word ^= 1U;
        memcpy((unsigned char *)&viewport + i, &word, 4);
        before = log_count;
        assert(DYNAMIC_BUILD(&memory, &metadata, &viewport, &dynamic_pointer_fragment) == -1);
        assert(DYNAMIC_VERIFY(&memory, &metadata, &viewport, &dynamic_pointer_fragment) == -1);
        assert(log_count > before && !memcmp(&dynamic_pointer_fragment, &saved, sizeof(saved)));
        word ^= 1U;
        memcpy((unsigned char *)&viewport + i, &word, 4);
    }
    for (object = 0; object < 4; object++) {
        before = log_count;
        assert(DYNAMIC_BUILD(object == 0 ? NULL : &memory, object == 1 ? NULL : &metadata,
            object == 2 ? NULL : &viewport, object == 3 ? NULL : &dynamic_pointer_fragment) == -1);
        assert(DYNAMIC_VERIFY(object == 0 ? NULL : &memory, object == 1 ? NULL : &metadata,
            object == 2 ? NULL : &viewport, object == 3 ? NULL : &dynamic_pointer_fragment) == -1);
        assert(log_count > before && !memcmp(&dynamic_pointer_fragment, &saved, sizeof(saved)));
    }
    for (object = 0; object < 3; object++) {
        for (i = 0; i <= 4; i += 4) {
            const void *overlap = alias.bytes + i;
            memset(&alias, 0xa5, sizeof(alias));
            alias_saved = alias;
            before = log_count;
            assert(DYNAMIC_BUILD(object == 0 ? overlap : &memory, object == 1 ? overlap : &metadata,
                object == 2 ? overlap : &viewport, &alias.fragment) == -1);
            assert(DYNAMIC_VERIFY(object == 0 ? overlap : &memory, object == 1 ? overlap : &metadata,
                object == 2 ? overlap : &viewport, &alias.fragment) == -1);
            assert(log_count > before && !memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
    for (i = 1; i < 6; i += 2) {
        dynamic_pointer_fragment.words[i] += viewport.dynamic_base;
        assert(DYNAMIC_VERIFY(&memory, &metadata, &viewport, &dynamic_pointer_fragment) == -1);
        dynamic_pointer_fragment = saved;
    }
    metadata.device_id ^= 1U;
    assert(DYNAMIC_BUILD(&memory, &metadata, &viewport, &dynamic_pointer_fragment) == -1);
    assert(DYNAMIC_VERIFY(&memory, &metadata, &viewport, &dynamic_pointer_fragment) == -1);
    assert(!memcmp(&dynamic_pointer_fragment, &saved, sizeof(saved)));
    metadata = i915_tkernel_3d_offline_metadata;
    assert(i915_gpu_engine_plan_dma_memory(0x04000000U, 65536U, &memory) == 0);
    assert(DYNAMIC_BUILD(&memory, &metadata, &viewport, &dynamic_pointer_fragment) == -1);
    assert(DYNAMIC_VERIFY(&memory, &metadata, &viewport, &dynamic_pointer_fragment) == -1);
    assert(!memcmp(&dynamic_pointer_fragment, &saved, sizeof(saved)));
    assert(i915_tkernel_3d_build_rcs_viewport_candidate(&memory, &metadata, &viewport) == 0);
    assert(DYNAMIC_BUILD(&memory, &metadata, &viewport, &dynamic_pointer_fragment) == 0);
    assert(DYNAMIC_VERIFY(&memory, &metadata, &viewport, &dynamic_pointer_fragment) == 0);
    assert(!memcmp(&dynamic_pointer_fragment, &saved, sizeof(saved)));
#undef DYNAMIC_BUILD
#undef DYNAMIC_VERIFY
}
static struct i915_tkernel_3d_rcs_depth_test_fragment depth_test_fragment;
static void check_depth_test_fragment(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    static struct i915_tkernel_3d_rcs_depth_fields fields;
    static struct i915_tkernel_3d_rcs_depth_test_fragment saved;
    static union {
        struct i915_tkernel_3d_rcs_depth_test_fragment fragment;
        unsigned char bytes[sizeof(fields) + sizeof(saved)];
    } alias, alias_saved;
    uint32_t word;
    unsigned object, i, bit, before;
    assert(i915_tkernel_3d_build_rcs_depth_fields(&metadata, &fields) == 0);
#define DEPTH_TEST_BUILD(m,d,o) i915_tkernel_3d_build_rcs_depth_test_fragment(m,d,o)
#define DEPTH_TEST_VERIFY(m,d,o) i915_tkernel_3d_verify_rcs_depth_test_fragment(m,d,o)
    assert(DEPTH_TEST_BUILD(&metadata, &fields, &depth_test_fragment) == 0);
    assert(DEPTH_TEST_VERIFY(&metadata, &fields, &depth_test_fragment) == 0);
    saved = depth_test_fragment;
    assert(sizeof(depth_test_fragment) == 72);
    assert(depth_test_fragment.missing_dependencies == 0x3f && !depth_test_fragment.execution_permitted);
    for (i = 0; i < sizeof(depth_test_fragment); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&depth_test_fragment + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&depth_test_fragment + i, &word, 4);
            before = log_count;
            assert(DEPTH_TEST_VERIFY(&metadata, &fields, &depth_test_fragment) == -1);
            assert(log_count > before);
            depth_test_fragment = saved;
        }
    }
    for (i = 0; i < sizeof(fields); i += 4) {
        memcpy(&word, (unsigned char *)&fields + i, 4);
        word ^= 1U;
        memcpy((unsigned char *)&fields + i, &word, 4);
        before = log_count;
        assert(DEPTH_TEST_BUILD(&metadata, &fields, &depth_test_fragment) == -1);
        assert(DEPTH_TEST_VERIFY(&metadata, &fields, &depth_test_fragment) == -1);
        assert(log_count > before && !memcmp(&depth_test_fragment, &saved, sizeof(saved)));
        word ^= 1U;
        memcpy((unsigned char *)&fields + i, &word, 4);
    }
    metadata.device_id ^= 1U;
    assert(DEPTH_TEST_BUILD(&metadata, &fields, &depth_test_fragment) == -1);
    assert(DEPTH_TEST_VERIFY(&metadata, &fields, &depth_test_fragment) == -1);
    assert(!memcmp(&depth_test_fragment, &saved, sizeof(saved)));
    metadata = i915_tkernel_3d_offline_metadata;
    for (object = 0; object < 3; object++) {
        before = log_count;
        assert(DEPTH_TEST_BUILD(object == 0 ? NULL : &metadata,
            object == 1 ? NULL : &fields, object == 2 ? NULL : &depth_test_fragment) == -1);
        assert(DEPTH_TEST_VERIFY(object == 0 ? NULL : &metadata,
            object == 1 ? NULL : &fields, object == 2 ? NULL : &depth_test_fragment) == -1);
        assert(log_count > before && !memcmp(&depth_test_fragment, &saved, sizeof(saved)));
    }
    for (object = 0; object < 2; object++) {
        for (i = 0; i <= 4; i += 4) {
            const void *overlap = alias.bytes + i;
            memset(&alias, 0xa5, sizeof(alias));
            alias_saved = alias;
            before = log_count;
            assert(DEPTH_TEST_BUILD(object == 0 ? overlap : &metadata,
                object == 1 ? overlap : &fields, &alias.fragment) == -1);
            assert(DEPTH_TEST_VERIFY(object == 0 ? overlap : &metadata,
                object == 1 ? overlap : &fields, &alias.fragment) == -1);
            assert(log_count > before && !memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
#undef DEPTH_TEST_BUILD
#undef DEPTH_TEST_VERIFY
}
static struct i915_tkernel_3d_rcs_context_draw_fragment context_draw_fragment;
static void check_context_draw_fragment(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    static struct i915_tkernel_3d_rcs_drawing_fields rectangle;
    static struct i915_tkernel_3d_rcs_raster_fields local_raster;
    static struct i915_tkernel_3d_rcs_wm_fields local_wm;
    static struct i915_tkernel_3d_rcs_context_draw_fragment saved;
    static union {
        struct i915_tkernel_3d_rcs_context_draw_fragment fragment;
        unsigned char bytes[sizeof(local_wm) + sizeof(saved)];
    } alias, alias_saved;
    void *objects[3] = { &rectangle, &local_raster, &local_wm };
    size_t sizes[3] = { sizeof(rectangle), sizeof(local_raster), sizeof(local_wm) };
    uint32_t word;
    unsigned object, i, bit, before;
    assert(i915_tkernel_3d_build_rcs_drawing_fields(&metadata, &rectangle) == 0);
    assert(i915_tkernel_3d_build_rcs_raster_fields(&metadata, &local_raster) == 0);
    assert(i915_tkernel_3d_build_rcs_wm_fields(&metadata, &local_wm) == 0);
#define CONTEXT_DRAW_BUILD(m,d,r,w,o) i915_tkernel_3d_build_rcs_context_draw_fragment(m,d,r,w,o)
#define CONTEXT_DRAW_VERIFY(m,d,r,w,o) i915_tkernel_3d_verify_rcs_context_draw_fragment(m,d,r,w,o)
    assert(CONTEXT_DRAW_BUILD(&metadata, &rectangle, &local_raster, &local_wm, &context_draw_fragment) == 0);
    assert(CONTEXT_DRAW_VERIFY(&metadata, &rectangle, &local_raster, &local_wm, &context_draw_fragment) == 0);
    saved = context_draw_fragment;
    assert(sizeof(context_draw_fragment) == 136);
    assert(context_draw_fragment.missing_dependencies == 0x3f && !context_draw_fragment.execution_permitted);
    for (i = 0; i < sizeof(context_draw_fragment); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&context_draw_fragment + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&context_draw_fragment + i, &word, 4);
            before = log_count;
            assert(CONTEXT_DRAW_VERIFY(&metadata, &rectangle, &local_raster, &local_wm, &context_draw_fragment) == -1);
            assert(log_count > before);
            context_draw_fragment = saved;
        }
    }
    for (object = 0; object < 3; object++) {
        for (i = 0; i < sizes[object]; i += 4) {
            memcpy(&word, (unsigned char *)objects[object] + i, 4);
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
            before = log_count;
            assert(CONTEXT_DRAW_BUILD(&metadata, &rectangle, &local_raster, &local_wm, &context_draw_fragment) == -1);
            assert(CONTEXT_DRAW_VERIFY(&metadata, &rectangle, &local_raster, &local_wm, &context_draw_fragment) == -1);
            assert(log_count > before && !memcmp(&context_draw_fragment, &saved, sizeof(saved)));
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
        }
    }
    metadata.device_id ^= 1U;
    assert(CONTEXT_DRAW_BUILD(&metadata, &rectangle, &local_raster, &local_wm, &context_draw_fragment) == -1);
    assert(CONTEXT_DRAW_VERIFY(&metadata, &rectangle, &local_raster, &local_wm, &context_draw_fragment) == -1);
    assert(!memcmp(&context_draw_fragment, &saved, sizeof(saved)));
    metadata = i915_tkernel_3d_offline_metadata;
    for (object = 0; object < 5; object++) {
        before = log_count;
        assert(CONTEXT_DRAW_BUILD(object == 0 ? NULL : &metadata, object == 1 ? NULL : &rectangle,
            object == 2 ? NULL : &local_raster, object == 3 ? NULL : &local_wm,
            object == 4 ? NULL : &context_draw_fragment) == -1);
        assert(CONTEXT_DRAW_VERIFY(object == 0 ? NULL : &metadata, object == 1 ? NULL : &rectangle,
            object == 2 ? NULL : &local_raster, object == 3 ? NULL : &local_wm,
            object == 4 ? NULL : &context_draw_fragment) == -1);
        assert(log_count > before && !memcmp(&context_draw_fragment, &saved, sizeof(saved)));
    }
    for (object = 0; object < 4; object++) {
        for (i = 0; i <= 4; i += 4) {
            const void *overlap = alias.bytes + i;
            memset(&alias, 0xa5, sizeof(alias));
            alias_saved = alias;
            before = log_count;
            assert(CONTEXT_DRAW_BUILD(object == 0 ? overlap : &metadata, object == 1 ? overlap : &rectangle,
                object == 2 ? overlap : &local_raster, object == 3 ? overlap : &local_wm,
                &alias.fragment) == -1);
            assert(CONTEXT_DRAW_VERIFY(object == 0 ? overlap : &metadata, object == 1 ? overlap : &rectangle,
                object == 2 ? overlap : &local_raster, object == 3 ? overlap : &local_wm,
                &alias.fragment) == -1);
            assert(log_count > before && !memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
#undef CONTEXT_DRAW_BUILD
#undef CONTEXT_DRAW_VERIFY
}
static struct i915_tkernel_3d_rcs_inactive_fragment inactive_fragment;
static void check_inactive_fragment(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    static struct i915_tkernel_3d_rcs_inactive_fields fields;
    static struct i915_tkernel_3d_rcs_inactive_fragment saved;
    static union {
        struct i915_tkernel_3d_rcs_inactive_fragment fragment;
        unsigned char bytes[sizeof(fields) + sizeof(saved)];
    } alias, alias_saved;
    uint32_t word;
    unsigned object, i, bit, before;
    assert(i915_tkernel_3d_build_rcs_inactive_fields(&metadata, &fields) == 0);
#define INACTIVE_BUILD(m,s,o) i915_tkernel_3d_build_rcs_inactive_fragment(m,s,o)
#define INACTIVE_VERIFY(m,s,o) i915_tkernel_3d_verify_rcs_inactive_fragment(m,s,o)
    assert(INACTIVE_BUILD(&metadata, &fields, &inactive_fragment) == 0);
    assert(INACTIVE_VERIFY(&metadata, &fields, &inactive_fragment) == 0);
    saved = inactive_fragment;
    assert(sizeof(inactive_fragment) == 320);
    assert(inactive_fragment.missing_dependencies == 0x3f && !inactive_fragment.execution_permitted);
    for (i = 0; i < sizeof(inactive_fragment); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&inactive_fragment + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&inactive_fragment + i, &word, 4);
            before = log_count;
            assert(INACTIVE_VERIFY(&metadata, &fields, &inactive_fragment) == -1);
            assert(log_count > before);
            inactive_fragment = saved;
        }
    }
    for (i = 0; i < sizeof(fields); i += 4) {
        memcpy(&word, (unsigned char *)&fields + i, 4);
        word ^= 1U;
        memcpy((unsigned char *)&fields + i, &word, 4);
        before = log_count;
        assert(INACTIVE_BUILD(&metadata, &fields, &inactive_fragment) == -1);
        assert(INACTIVE_VERIFY(&metadata, &fields, &inactive_fragment) == -1);
        assert(log_count > before && !memcmp(&inactive_fragment, &saved, sizeof(saved)));
        word ^= 1U;
        memcpy((unsigned char *)&fields + i, &word, 4);
    }
    metadata.device_id ^= 1U;
    assert(INACTIVE_BUILD(&metadata, &fields, &inactive_fragment) == -1);
    assert(INACTIVE_VERIFY(&metadata, &fields, &inactive_fragment) == -1);
    assert(!memcmp(&inactive_fragment, &saved, sizeof(saved)));
    metadata = i915_tkernel_3d_offline_metadata;
    for (object = 0; object < 3; object++) {
        before = log_count;
        assert(INACTIVE_BUILD(object == 0 ? NULL : &metadata,
            object == 1 ? NULL : &fields, object == 2 ? NULL : &inactive_fragment) == -1);
        assert(INACTIVE_VERIFY(object == 0 ? NULL : &metadata,
            object == 1 ? NULL : &fields, object == 2 ? NULL : &inactive_fragment) == -1);
        assert(log_count > before && !memcmp(&inactive_fragment, &saved, sizeof(saved)));
    }
    for (object = 0; object < 2; object++) {
        for (i = 0; i <= 4; i += 4) {
            const void *overlap = alias.bytes + i;
            memset(&alias, 0xa5, sizeof(alias));
            alias_saved = alias;
            before = log_count;
            assert(INACTIVE_BUILD(object == 0 ? overlap : &metadata,
                object == 1 ? overlap : &fields, &alias.fragment) == -1);
            assert(INACTIVE_VERIFY(object == 0 ? overlap : &metadata,
                object == 1 ? overlap : &fields, &alias.fragment) == -1);
            assert(log_count > before && !memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
#undef INACTIVE_BUILD
#undef INACTIVE_VERIFY
}
static struct i915_tkernel_3d_rcs_context_init_fragment context_init_fragment;
static void check_context_init_fragment(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    static struct i915_tkernel_3d_rcs_drawing_fields rectangle;
    static struct i915_tkernel_3d_rcs_raster_fields local_raster;
    static struct i915_tkernel_3d_rcs_wm_fields local_wm;
    static struct i915_tkernel_3d_rcs_sample_fields local_sample;
    static struct i915_tkernel_3d_rcs_context_init_fragment saved;
    static union {
        struct i915_tkernel_3d_rcs_context_init_fragment fragment;
        unsigned char bytes[sizeof(local_wm) + sizeof(saved)];
    } alias, alias_saved;
    void *objects[4] = { &rectangle, &local_raster, &local_wm, &local_sample };
    size_t sizes[4] = { sizeof(rectangle), sizeof(local_raster), sizeof(local_wm), sizeof(local_sample) };
    uint32_t word;
    unsigned object, i, bit, before;
    assert(i915_tkernel_3d_build_rcs_drawing_fields(&metadata, &rectangle) == 0);
    assert(i915_tkernel_3d_build_rcs_raster_fields(&metadata, &local_raster) == 0);
    assert(i915_tkernel_3d_build_rcs_wm_fields(&metadata, &local_wm) == 0);
    assert(i915_tkernel_3d_build_rcs_sample_fields(&metadata, &local_sample) == 0);
#define CONTEXT_INIT_BUILD(m,d,r,w,s,o) i915_tkernel_3d_build_rcs_context_init_fragment(m,d,r,w,s,o)
#define CONTEXT_INIT_VERIFY(m,d,r,w,s,o) i915_tkernel_3d_verify_rcs_context_init_fragment(m,d,r,w,s,o)
    assert(CONTEXT_INIT_BUILD(&metadata, &rectangle, &local_raster, &local_wm, &local_sample, &context_init_fragment) == 0);
    assert(CONTEXT_INIT_VERIFY(&metadata, &rectangle, &local_raster, &local_wm, &local_sample, &context_init_fragment) == 0);
    saved = context_init_fragment;
    assert(sizeof(context_init_fragment) == 208);
    assert(context_init_fragment.missing_dependencies == 0x3f && !context_init_fragment.execution_permitted);
    for (i = 0; i < sizeof(context_init_fragment); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&context_init_fragment + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&context_init_fragment + i, &word, 4);
            before = log_count;
            assert(CONTEXT_INIT_VERIFY(&metadata, &rectangle, &local_raster, &local_wm, &local_sample, &context_init_fragment) == -1);
            assert(log_count > before);
            context_init_fragment = saved;
        }
    }
    for (object = 0; object < 4; object++) {
        for (i = 0; i < sizes[object]; i += 4) {
            memcpy(&word, (unsigned char *)objects[object] + i, 4);
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
            before = log_count;
            assert(CONTEXT_INIT_BUILD(&metadata, &rectangle, &local_raster, &local_wm, &local_sample, &context_init_fragment) == -1);
            assert(CONTEXT_INIT_VERIFY(&metadata, &rectangle, &local_raster, &local_wm, &local_sample, &context_init_fragment) == -1);
            assert(log_count > before && !memcmp(&context_init_fragment, &saved, sizeof(saved)));
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
        }
    }
    metadata.device_id ^= 1U;
    assert(CONTEXT_INIT_BUILD(&metadata, &rectangle, &local_raster, &local_wm, &local_sample, &context_init_fragment) == -1);
    assert(CONTEXT_INIT_VERIFY(&metadata, &rectangle, &local_raster, &local_wm, &local_sample, &context_init_fragment) == -1);
    assert(!memcmp(&context_init_fragment, &saved, sizeof(saved)));
    metadata = i915_tkernel_3d_offline_metadata;
    for (object = 0; object < 6; object++) {
        before = log_count;
        assert(CONTEXT_INIT_BUILD(object == 0 ? NULL : &metadata, object == 1 ? NULL : &rectangle,
            object == 2 ? NULL : &local_raster, object == 3 ? NULL : &local_wm,
            object == 4 ? NULL : &local_sample, object == 5 ? NULL : &context_init_fragment) == -1);
        assert(CONTEXT_INIT_VERIFY(object == 0 ? NULL : &metadata, object == 1 ? NULL : &rectangle,
            object == 2 ? NULL : &local_raster, object == 3 ? NULL : &local_wm,
            object == 4 ? NULL : &local_sample, object == 5 ? NULL : &context_init_fragment) == -1);
        assert(log_count > before && !memcmp(&context_init_fragment, &saved, sizeof(saved)));
    }
    for (object = 0; object < 5; object++) {
        for (i = 0; i <= 4; i += 4) {
            const void *overlap = alias.bytes + i;
            memset(&alias, 0xa5, sizeof(alias));
            alias_saved = alias;
            before = log_count;
            assert(CONTEXT_INIT_BUILD(object == 0 ? overlap : &metadata, object == 1 ? overlap : &rectangle,
                object == 2 ? overlap : &local_raster, object == 3 ? overlap : &local_wm,
                object == 4 ? overlap : &local_sample, &alias.fragment) == -1);
            assert(CONTEXT_INIT_VERIFY(object == 0 ? overlap : &metadata, object == 1 ? overlap : &rectangle,
                object == 2 ? overlap : &local_raster, object == 3 ? overlap : &local_wm,
                object == 4 ? overlap : &local_sample, &alias.fragment) == -1);
            assert(log_count > before && !memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
#undef CONTEXT_INIT_BUILD
#undef CONTEXT_INIT_VERIFY
}
static struct i915_tkernel_3d_rcs_preempt_enable_fragment preempt_enable_fragment;
static void check_preempt_enable_fragment(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    static struct i915_tkernel_3d_rcs_preempt_enable_fragment saved;
    static union {
        struct i915_tkernel_3d_rcs_preempt_enable_fragment fragment;
        unsigned char bytes[sizeof(saved) + sizeof(metadata)];
    } alias, alias_saved;
    uint32_t word;
    unsigned i, bit, before;
#define PREEMPT_BUILD(m,o) i915_tkernel_3d_build_rcs_preempt_enable_fragment(m,o)
#define PREEMPT_VERIFY(m,o) i915_tkernel_3d_verify_rcs_preempt_enable_fragment(m,o)
    assert(PREEMPT_BUILD(&metadata, &preempt_enable_fragment) == 0);
    assert(PREEMPT_VERIFY(&metadata, &preempt_enable_fragment) == 0);
    saved = preempt_enable_fragment;
    assert(sizeof(preempt_enable_fragment) == 2080);
    assert(preempt_enable_fragment.missing_dependencies == 0x3f && !preempt_enable_fragment.execution_permitted);
    for (i = 0; i < sizeof(preempt_enable_fragment); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&preempt_enable_fragment + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&preempt_enable_fragment + i, &word, 4);
            before = log_count;
            assert(PREEMPT_VERIFY(&metadata, &preempt_enable_fragment) == -1);
            assert(log_count > before);
            preempt_enable_fragment = saved;
        }
    }
    metadata.device_id ^= 1U;
    assert(PREEMPT_BUILD(&metadata, &preempt_enable_fragment) == -1);
    assert(PREEMPT_VERIFY(&metadata, &preempt_enable_fragment) == -1);
    assert(!memcmp(&preempt_enable_fragment, &saved, sizeof(saved)));
    metadata = i915_tkernel_3d_offline_metadata;
    for (i = 0; i < 2; i++) {
        before = log_count;
        assert(PREEMPT_BUILD(i == 0 ? NULL : &metadata, i == 1 ? NULL : &preempt_enable_fragment) == -1);
        assert(PREEMPT_VERIFY(i == 0 ? NULL : &metadata, i == 1 ? NULL : &preempt_enable_fragment) == -1);
        assert(log_count > before && !memcmp(&preempt_enable_fragment, &saved, sizeof(saved)));
    }
    for (i = 0; i <= 4; i += 4) {
        const void *overlap = alias.bytes + i;
        memset(&alias, 0xa5, sizeof(alias));
        alias_saved = alias;
        before = log_count;
        assert(PREEMPT_BUILD(overlap, &alias.fragment) == -1);
        assert(PREEMPT_VERIFY(overlap, &alias.fragment) == -1);
        assert(log_count > before && !memcmp(&alias, &alias_saved, sizeof(alias)));
    }
#undef PREEMPT_BUILD
#undef PREEMPT_VERIFY
}
static struct i915_tkernel_3d_rcs_inactive_transition_fragment inactive_transition_fragment;
static void check_inactive_transition_fragment(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    static struct i915_tkernel_3d_rcs_inactive_fields fields;
    static struct i915_tkernel_3d_rcs_preempt_enable_fragment preempt;
    static struct i915_tkernel_3d_rcs_inactive_transition_fragment saved;
    static union {
        struct i915_tkernel_3d_rcs_inactive_transition_fragment fragment;
        unsigned char bytes[sizeof(preempt) + sizeof(saved)];
    } alias, alias_saved;
    void *objects[2] = { &fields, &preempt };
    size_t sizes[2] = { sizeof(fields), sizeof(preempt) };
    uint32_t word;
    unsigned object, i, bit, before;
    assert(i915_tkernel_3d_build_rcs_inactive_fields(&metadata, &fields) == 0);
    assert(i915_tkernel_3d_build_rcs_preempt_enable_fragment(&metadata, &preempt) == 0);
#define TRANS_BUILD(m,s,p,o) i915_tkernel_3d_build_rcs_inactive_transition_fragment(m,s,p,o)
#define TRANS_VERIFY(m,s,p,o) i915_tkernel_3d_verify_rcs_inactive_transition_fragment(m,s,p,o)
    assert(TRANS_BUILD(&metadata, &fields, &preempt, &inactive_transition_fragment) == 0);
    assert(TRANS_VERIFY(&metadata, &fields, &preempt, &inactive_transition_fragment) == 0);
    saved = inactive_transition_fragment;
    assert(sizeof(inactive_transition_fragment) == 2392);
    assert(inactive_transition_fragment.missing_dependencies == 0x3f && !inactive_transition_fragment.execution_permitted);
    for (i = 0; i < sizeof(inactive_transition_fragment); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&inactive_transition_fragment + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&inactive_transition_fragment + i, &word, 4);
            before = log_count;
            assert(TRANS_VERIFY(&metadata, &fields, &preempt, &inactive_transition_fragment) == -1);
            assert(log_count > before);
            inactive_transition_fragment = saved;
        }
    }
    for (object = 0; object < 2; object++) {
        for (i = 0; i < sizes[object]; i += 4) {
            memcpy(&word, (unsigned char *)objects[object] + i, 4);
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
            before = log_count;
            assert(TRANS_BUILD(&metadata, &fields, &preempt, &inactive_transition_fragment) == -1);
            assert(TRANS_VERIFY(&metadata, &fields, &preempt, &inactive_transition_fragment) == -1);
            assert(log_count > before && !memcmp(&inactive_transition_fragment, &saved, sizeof(saved)));
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
        }
    }
    metadata.device_id ^= 1U;
    assert(TRANS_BUILD(&metadata, &fields, &preempt, &inactive_transition_fragment) == -1);
    assert(TRANS_VERIFY(&metadata, &fields, &preempt, &inactive_transition_fragment) == -1);
    assert(!memcmp(&inactive_transition_fragment, &saved, sizeof(saved)));
    metadata = i915_tkernel_3d_offline_metadata;
    for (object = 0; object < 4; object++) {
        before = log_count;
        assert(TRANS_BUILD(object == 0 ? NULL : &metadata, object == 1 ? NULL : &fields,
            object == 2 ? NULL : &preempt, object == 3 ? NULL : &inactive_transition_fragment) == -1);
        assert(TRANS_VERIFY(object == 0 ? NULL : &metadata, object == 1 ? NULL : &fields,
            object == 2 ? NULL : &preempt, object == 3 ? NULL : &inactive_transition_fragment) == -1);
        assert(log_count > before && !memcmp(&inactive_transition_fragment, &saved, sizeof(saved)));
    }
    for (object = 0; object < 3; object++) {
        for (i = 0; i <= 4; i += 4) {
            const void *overlap = alias.bytes + i;
            memset(&alias, 0xa5, sizeof(alias));
            alias_saved = alias;
            before = log_count;
            assert(TRANS_BUILD(object == 0 ? overlap : &metadata, object == 1 ? overlap : &fields,
                object == 2 ? overlap : &preempt, &alias.fragment) == -1);
            assert(TRANS_VERIFY(object == 0 ? overlap : &metadata, object == 1 ? overlap : &fields,
                object == 2 ? overlap : &preempt, &alias.fragment) == -1);
            assert(log_count > before && !memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
#undef TRANS_BUILD
#undef TRANS_VERIFY
}
static struct i915_tkernel_3d_rcs_pixel_depth_fragment pixel_depth_fragment;
static void check_pixel_depth_fragment(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    static struct i915_tkernel_3d_rcs_wm_fields local_wm;
    static struct i915_tkernel_3d_rcs_sbe_fields local_sbe;
    static struct i915_tkernel_3d_rcs_depth_fields local_depth;
    static struct i915_tkernel_3d_rcs_pixel_depth_fragment saved;
    static union {
        struct i915_tkernel_3d_rcs_pixel_depth_fragment fragment;
        unsigned char bytes[sizeof(local_depth) + sizeof(saved)];
    } alias, alias_saved;
    void *objects[3] = { &local_wm, &local_sbe, &local_depth };
    size_t sizes[3] = { sizeof(local_wm), sizeof(local_sbe), sizeof(local_depth) };
    uint32_t word;
    unsigned object, i, bit, before;
    assert(i915_tkernel_3d_build_rcs_wm_fields(&metadata, &local_wm) == 0);
    assert(i915_tkernel_3d_build_rcs_sbe_fields(&metadata, &local_sbe) == 0);
    assert(i915_tkernel_3d_build_rcs_depth_fields(&metadata, &local_depth) == 0);
#define PIXEL_DEPTH_BUILD(m,w,s,d,o) i915_tkernel_3d_build_rcs_pixel_depth_fragment(m,w,s,d,o)
#define PIXEL_DEPTH_VERIFY(m,w,s,d,o) i915_tkernel_3d_verify_rcs_pixel_depth_fragment(m,w,s,d,o)
    assert(PIXEL_DEPTH_BUILD(&metadata, &local_wm, &local_sbe, &local_depth, &pixel_depth_fragment) == 0);
    assert(PIXEL_DEPTH_VERIFY(&metadata, &local_wm, &local_sbe, &local_depth, &pixel_depth_fragment) == 0);
    saved = pixel_depth_fragment;
    assert(sizeof(pixel_depth_fragment) == 240);
    assert(pixel_depth_fragment.missing_dependencies == 0x3f && !pixel_depth_fragment.execution_permitted);
    for (i = 0; i < sizeof(pixel_depth_fragment); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&pixel_depth_fragment + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&pixel_depth_fragment + i, &word, 4);
            before = log_count;
            assert(PIXEL_DEPTH_VERIFY(&metadata, &local_wm, &local_sbe, &local_depth, &pixel_depth_fragment) == -1);
            assert(log_count > before);
            pixel_depth_fragment = saved;
        }
    }
    for (object = 0; object < 3; object++) {
        for (i = 0; i < sizes[object]; i += 4) {
            memcpy(&word, (unsigned char *)objects[object] + i, 4);
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
            before = log_count;
            assert(PIXEL_DEPTH_BUILD(&metadata, &local_wm, &local_sbe, &local_depth, &pixel_depth_fragment) == -1);
            assert(PIXEL_DEPTH_VERIFY(&metadata, &local_wm, &local_sbe, &local_depth, &pixel_depth_fragment) == -1);
            assert(log_count > before && !memcmp(&pixel_depth_fragment, &saved, sizeof(saved)));
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
        }
    }
    metadata.device_id ^= 1U;
    assert(PIXEL_DEPTH_BUILD(&metadata, &local_wm, &local_sbe, &local_depth, &pixel_depth_fragment) == -1);
    assert(PIXEL_DEPTH_VERIFY(&metadata, &local_wm, &local_sbe, &local_depth, &pixel_depth_fragment) == -1);
    assert(!memcmp(&pixel_depth_fragment, &saved, sizeof(saved)));
    metadata = i915_tkernel_3d_offline_metadata;
    for (object = 0; object < 5; object++) {
        before = log_count;
        assert(PIXEL_DEPTH_BUILD(object == 0 ? NULL : &metadata, object == 1 ? NULL : &local_wm,
            object == 2 ? NULL : &local_sbe, object == 3 ? NULL : &local_depth,
            object == 4 ? NULL : &pixel_depth_fragment) == -1);
        assert(PIXEL_DEPTH_VERIFY(object == 0 ? NULL : &metadata, object == 1 ? NULL : &local_wm,
            object == 2 ? NULL : &local_sbe, object == 3 ? NULL : &local_depth,
            object == 4 ? NULL : &pixel_depth_fragment) == -1);
        assert(log_count > before && !memcmp(&pixel_depth_fragment, &saved, sizeof(saved)));
    }
    for (object = 0; object < 4; object++) {
        for (i = 0; i <= 4; i += 4) {
            const void *overlap = alias.bytes + i;
            memset(&alias, 0xa5, sizeof(alias));
            alias_saved = alias;
            before = log_count;
            assert(PIXEL_DEPTH_BUILD(object == 0 ? overlap : &metadata, object == 1 ? overlap : &local_wm,
                object == 2 ? overlap : &local_sbe, object == 3 ? overlap : &local_depth,
                &alias.fragment) == -1);
            assert(PIXEL_DEPTH_VERIFY(object == 0 ? overlap : &metadata, object == 1 ? overlap : &local_wm,
                object == 2 ? overlap : &local_sbe, object == 3 ? overlap : &local_depth,
                &alias.fragment) == -1);
            assert(log_count > before && !memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
#undef PIXEL_DEPTH_BUILD
#undef PIXEL_DEPTH_VERIFY
}
static struct i915_tkernel_3d_rcs_urb_fields urb_fields;
static void check_urb_fields(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    struct i915_tkernel_3d_rcs_shader_metadata saved_metadata = metadata;
    static struct i915_tkernel_3d_rcs_urb_fields saved;
    static union {
        struct i915_tkernel_3d_rcs_urb_fields fields;
        unsigned char bytes[sizeof(struct i915_tkernel_3d_rcs_urb_fields) + 4];
    } alias, alias_saved;
    unsigned i, bit, before;
    uint32_t word;
    assert(i915_tkernel_3d_build_rcs_urb_fields(&metadata, &urb_fields) == 0);
    assert(i915_tkernel_3d_verify_rcs_urb_fields(&metadata, &urb_fields) == 0);
    assert(sizeof(urb_fields) == 22 * sizeof(uint32_t));
    assert(urb_fields.missing_dependencies == 0x3f && !urb_fields.execution_permitted);
    saved = urb_fields;
    for (i = 0; i < sizeof(urb_fields); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&urb_fields + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&urb_fields + i, &word, 4);
            before = log_count;
            assert(i915_tkernel_3d_verify_rcs_urb_fields(&metadata, &urb_fields) == -1);
            assert(log_count > before);
            urb_fields = saved;
        }
    }
    for (i = 0; i < sizeof(metadata); i += 4) {
        word = UINT32_MAX;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        before = log_count;
        assert(i915_tkernel_3d_build_rcs_urb_fields(&metadata, &urb_fields) == -1);
        assert(i915_tkernel_3d_verify_rcs_urb_fields(&metadata, &urb_fields) == -1);
        assert(log_count > before);
        assert(!memcmp(&urb_fields, &saved, sizeof(saved)));
        metadata = saved_metadata;
    }
    assert(i915_tkernel_3d_build_rcs_urb_fields(NULL, &urb_fields) == -1);
    assert(i915_tkernel_3d_build_rcs_urb_fields(&metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_urb_fields(NULL, &urb_fields) == -1);
    assert(i915_tkernel_3d_verify_rcs_urb_fields(&metadata, NULL) == -1);
    assert(!memcmp(&urb_fields, &saved, sizeof(saved)));
    for (i = 0; i <= 4; i += 4) {
        memset(&alias, 0xA5, sizeof(alias));
        memcpy(alias.bytes + i, &metadata, sizeof(metadata));
        alias_saved = alias;
        before = log_count;
        assert(i915_tkernel_3d_build_rcs_urb_fields(
            (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i),
            &alias.fields) == -1);
        assert(i915_tkernel_3d_verify_rcs_urb_fields(
            (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i),
            &alias.fields) == -1);
        assert(log_count > before);
        assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
    }
    assert(!memcmp(&metadata, &saved_metadata, sizeof(metadata)));
    metadata.vs_grf_start = 31;
    metadata.ps_grf_start8 = 127;
    metadata.ps_grf_start16 = 1;
    assert(i915_tkernel_3d_build_rcs_urb_fields(&metadata, &urb_fields) == 0);
    assert(!memcmp(&urb_fields, &saved, sizeof(saved)));
}
static struct i915_tkernel_3d_rcs_vertex_fragment vertex_fragment;
static void check_vertex_fragment(void) {
    static struct i915_gpu_engine_memory_plan memory;
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    static struct i915_gpu_engine_ppgtt_request request;
    static struct i915_tkernel_3d_rcs_vertex_payload payload;
    static struct i915_tkernel_3d_rcs_vf_fields vf;
    static struct i915_tkernel_3d_rcs_vertex_fragment saved;
    static union {
        struct i915_tkernel_3d_rcs_vertex_fragment fragment;
        unsigned char bytes[sizeof(request) + sizeof(vertex_fragment)];
    } alias, alias_saved;
    void *objects[2] = { &payload, &vf };
    size_t sizes[2] = { sizeof(payload), sizeof(vf) };
    unsigned object, i, bit, before;
    uint32_t word;
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(9, &memory, &metadata, &request) == 0);
    assert(i915_tkernel_3d_build_rcs_vertex_payload(9, &memory, &metadata, &request, &payload) == 0);
    assert(i915_tkernel_3d_build_rcs_vf_fields(&metadata, &vf) == 0);
#define VERTEX_BUILD(g,m,s,r,p,v,o) i915_tkernel_3d_build_rcs_vertex_fragment(g,m,s,r,p,v,o)
#define VERTEX_VERIFY(g,m,s,r,p,v,o) i915_tkernel_3d_verify_rcs_vertex_fragment(g,m,s,r,p,v,o)
    assert(VERTEX_BUILD(9, &memory, &metadata, &request, &payload, &vf, &vertex_fragment) == 0);
    saved = vertex_fragment;
    assert(sizeof(vertex_fragment) == 184);
    assert(vertex_fragment.missing_dependencies == 0x3f && !vertex_fragment.execution_permitted);
    for (i = 0; i < sizeof(vertex_fragment); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&vertex_fragment + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&vertex_fragment + i, &word, 4);
            before = log_count;
            assert(VERTEX_VERIFY(9, &memory, &metadata, &request, &payload, &vf, &vertex_fragment) == -1);
            assert(log_count > before);
            vertex_fragment = saved;
        }
    }
    for (object = 0; object < 2; object++) {
        for (i = 0; i < sizes[object]; i += 4) {
            memcpy(&word, (unsigned char *)objects[object] + i, 4);
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
            before = log_count;
            assert(VERTEX_BUILD(9, &memory, &metadata, &request, &payload, &vf, &vertex_fragment) == -1);
            assert(VERTEX_VERIFY(9, &memory, &metadata, &request, &payload, &vf, &vertex_fragment) == -1);
            assert(log_count > before && !memcmp(&vertex_fragment, &saved, sizeof(saved)));
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
        }
    }
    for (object = 0; object < 7; object++) {
        assert(VERTEX_BUILD(object == 0 ? 10 : 9, object == 1 ? NULL : &memory,
            object == 2 ? NULL : &metadata, object == 3 ? NULL : &request,
            object == 4 ? NULL : &payload, object == 5 ? NULL : &vf,
            object == 6 ? NULL : &vertex_fragment) == -1);
        assert(VERTEX_VERIFY(object == 0 ? 10 : 9, object == 1 ? NULL : &memory,
            object == 2 ? NULL : &metadata, object == 3 ? NULL : &request,
            object == 4 ? NULL : &payload, object == 5 ? NULL : &vf,
            object == 6 ? NULL : &vertex_fragment) == -1);
    }
    for (object = 0; object < 5; object++) {
        for (i = 0; i <= 4; i += 4) {
            const void *overlap = alias.bytes + i;
            memset(&alias, 0xa5, sizeof(alias));
            alias_saved = alias;
            assert(VERTEX_BUILD(9, object == 0 ? overlap : &memory,
                object == 1 ? overlap : &metadata, object == 2 ? overlap : &request,
                object == 3 ? overlap : &payload, object == 4 ? overlap : &vf,
                &alias.fragment) == -1);
            assert(VERTEX_VERIFY(9, object == 0 ? overlap : &memory,
                object == 1 ? overlap : &metadata, object == 2 ? overlap : &request,
                object == 3 ? overlap : &payload, object == 4 ? overlap : &vf,
                &alias.fragment) == -1);
            assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
    assert(i915_tkernel_3d_build_rcs_viewport_ppgtt_request(9, &memory, &metadata, &request) == 0);
    assert(VERTEX_BUILD(9, &memory, &metadata, &request, &payload, &vf, &vertex_fragment) == -1);
    assert(VERTEX_VERIFY(9, &memory, &metadata, &request, &payload, &vf, &vertex_fragment) == -1);
    assert(!memcmp(&vertex_fragment, &saved, sizeof(saved)));
    assert(i915_gpu_engine_plan_dma_memory(0x04000000U, 65536U, &memory) == 0);
    assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(9, &memory, &metadata, &request) == 0);
    assert(VERTEX_BUILD(9, &memory, &metadata, &request, &payload, &vf, &vertex_fragment) == -1);
    assert(i915_tkernel_3d_build_rcs_vertex_payload(9, &memory, &metadata, &request, &payload) == 0);
    assert(VERTEX_BUILD(9, &memory, &metadata, &request, &payload, &vf, &vertex_fragment) == 0);
    assert(VERTEX_VERIFY(9, &memory, &metadata, &request, &payload, &vf, &vertex_fragment) == 0);
    assert(vertex_fragment.words[2] == 0x0401b040);
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(9, &memory, &metadata, &request) == 0);
    assert(i915_tkernel_3d_build_rcs_vertex_payload(9, &memory, &metadata, &request, &payload) == 0);
    assert(VERTEX_BUILD(9, &memory, &metadata, &request, &payload, &vf, &vertex_fragment) == 0);
    assert(!memcmp(&vertex_fragment, &saved, sizeof(saved)));
#undef VERTEX_BUILD
#undef VERTEX_VERIFY
}
static void check_vertex_input_bundle(void) {
    static struct i915_gpu_engine_memory_plan memory, saved_memory;
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    struct i915_tkernel_3d_rcs_shader_metadata saved_metadata = metadata;
    static struct i915_gpu_engine_ppgtt_request request, saved_request;
    static struct i915_gpu_engine_ppgtt_image ppgtt, saved_ppgtt;
    static struct i915_tkernel_3d_rcs_vertex_payload payload, saved_payload;
    static struct i915_tkernel_3d_rcs_vf_fields vf, saved_vf;
    static struct i915_tkernel_3d_rcs_shader_fields shader, saved_shader;
    unsigned i, j, bit, object, before;
    uint32_t word;
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(9, &memory, &metadata, &request) == 0);
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46d2, &request, &ppgtt) == 0);
    assert(i915_tkernel_3d_build_rcs_vertex_payload(9, &memory, &metadata, &request, &payload) == 0);
    assert(i915_tkernel_3d_build_rcs_vf_fields(&metadata, &vf) == 0);
    assert(i915_tkernel_3d_build_rcs_shader_fields(&metadata, &shader) == 0);
#define INPUT_BUNDLE(gen, mem, meta, req, pt, vb, ctrl, vs) \
    i915_tkernel_3d_verify_rcs_vertex_input_bundle(gen, mem, meta, req, pt, vb, ctrl, vs)
#define VERIFY_INPUT() INPUT_BUNDLE(9, &memory, &metadata, &request, &ppgtt, &payload, &vf, &shader)
    assert(VERIFY_INPUT() == 0);
    saved_memory = memory; saved_request = request; saved_ppgtt = ppgtt;
    saved_payload = payload; saved_vf = vf; saved_shader = shader;
    for (object = 0; object < 3; object++) {
        unsigned char *bytes = object == 0 ? (unsigned char *)&payload :
            object == 1 ? (unsigned char *)&vf : (unsigned char *)&shader;
        size_t size = object == 0 ? sizeof(payload) :
            object == 1 ? sizeof(vf) : sizeof(shader);
        for (i = 0; i < size; i += 4) {
            for (bit = 0; bit < 32; bit++) {
                memcpy(&word, bytes + i, 4);
                word ^= 1U << bit;
                memcpy(bytes + i, &word, 4);
                before = log_count;
                assert(VERIFY_INPUT() == -1 && log_count > before);
                payload = saved_payload; vf = saved_vf; shader = saved_shader;
            }
        }
    }
    for (i = 0; i < I915_GPU_ENGINE_PPGTT_TABLES; i++) {
        for (j = 0; j < I915_GPU_ENGINE_PPGTT_ENTRIES; j++) {
            ppgtt.tables[i][j] ^= 1ULL;
            before = log_count;
            assert(VERIFY_INPUT() == I915_GPU_ENGINE_ERR_STATE && log_count > before);
            ppgtt.tables[i][j] ^= 1ULL;
        }
    }
    ppgtt.generation++;
    assert(VERIFY_INPUT() == I915_GPU_ENGINE_ERR_STATE);
    ppgtt = saved_ppgtt;
    request.generation++;
    assert(VERIFY_INPUT() == -1);
    request = saved_request;
    metadata.vs_grf_start = metadata.vs_grf_start == 31 ? 1 : metadata.vs_grf_start + 1;
    assert(VERIFY_INPUT() == -1);
    assert(i915_tkernel_3d_build_rcs_shader_fields(&metadata, &shader) == 0);
    assert(VERIFY_INPUT() == 0);
    metadata = saved_metadata; shader = saved_shader;
    for (i = 0; i < 7; i++) {
        before = log_count;
        assert(INPUT_BUNDLE(9, i == 0 ? NULL : &memory,
            i == 1 ? NULL : &metadata, i == 2 ? NULL : &request,
            i == 3 ? NULL : &ppgtt, i == 4 ? NULL : &payload,
            i == 5 ? NULL : &vf, i == 6 ? NULL : &shader) == -1);
        assert(log_count > before);
    }
    assert(INPUT_BUNDLE(0, &memory, &metadata, &request, &ppgtt, &payload, &vf, &shader) == -1);
    assert(!memcmp(&memory, &saved_memory, sizeof(memory)));
    assert(!memcmp(&metadata, &saved_metadata, sizeof(metadata)));
    assert(!memcmp(&request, &saved_request, sizeof(request)));
    assert(!memcmp(&ppgtt, &saved_ppgtt, sizeof(ppgtt)));
    assert(!memcmp(&payload, &saved_payload, sizeof(payload)));
    assert(!memcmp(&vf, &saved_vf, sizeof(vf)));
    assert(!memcmp(&shader, &saved_shader, sizeof(shader)));
    assert(VERIFY_INPUT() == 0);
#undef VERIFY_INPUT
#undef INPUT_BUNDLE
}
static struct i915_tkernel_3d_rcs_vf_fields vf_fields;
static void check_vf_fields(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    struct i915_tkernel_3d_rcs_shader_metadata saved_metadata = metadata;
    static struct i915_tkernel_3d_rcs_vf_fields saved;
    static union {
        struct i915_tkernel_3d_rcs_vf_fields fields;
        unsigned char bytes[sizeof(struct i915_tkernel_3d_rcs_vf_fields) + 4];
    } alias, alias_saved;
    unsigned i, bit, before;
    uint32_t word;
    assert(i915_tkernel_3d_build_rcs_vf_fields(&metadata, &vf_fields) == 0);
    assert(i915_tkernel_3d_verify_rcs_vf_fields(&metadata, &vf_fields) == 0);
    assert(sizeof(vf_fields) == 34 * sizeof(uint32_t));
    assert(vf_fields.missing_dependencies == 0x3f && !vf_fields.execution_permitted);
    saved = vf_fields;
    for (i = 0; i < sizeof(vf_fields); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&vf_fields + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&vf_fields + i, &word, 4);
            before = log_count;
            assert(i915_tkernel_3d_verify_rcs_vf_fields(&metadata, &vf_fields) == -1);
            assert(log_count > before);
            vf_fields = saved;
        }
    }
    for (i = 0; i < sizeof(metadata); i += 4) {
        word = UINT32_MAX;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        before = log_count;
        assert(i915_tkernel_3d_build_rcs_vf_fields(&metadata, &vf_fields) == -1);
        assert(i915_tkernel_3d_verify_rcs_vf_fields(&metadata, &vf_fields) == -1);
        assert(log_count > before);
        assert(!memcmp(&vf_fields, &saved, sizeof(saved)));
        metadata = saved_metadata;
    }
    assert(i915_tkernel_3d_build_rcs_vf_fields(NULL, &vf_fields) == -1);
    assert(i915_tkernel_3d_build_rcs_vf_fields(&metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_vf_fields(NULL, &vf_fields) == -1);
    assert(i915_tkernel_3d_verify_rcs_vf_fields(&metadata, NULL) == -1);
    assert(!memcmp(&vf_fields, &saved, sizeof(saved)));
    for (i = 0; i <= 4; i += 4) {
        memset(&alias, 0xA5, sizeof(alias));
        memcpy(alias.bytes + i, &metadata, sizeof(metadata));
        alias_saved = alias;
        before = log_count;
        assert(i915_tkernel_3d_build_rcs_vf_fields(
            (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i),
            &alias.fields) == -1);
        assert(i915_tkernel_3d_verify_rcs_vf_fields(
            (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i),
            &alias.fields) == -1);
        assert(log_count > before);
        assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
    }
    assert(!memcmp(&metadata, &saved_metadata, sizeof(metadata)));
    metadata.vs_grf_start = 31;
    metadata.ps_grf_start8 = 127;
    metadata.ps_grf_start16 = 1;
    assert(i915_tkernel_3d_build_rcs_vf_fields(&metadata, &vf_fields) == 0);
    assert(!memcmp(&vf_fields, &saved, sizeof(saved)));
}
static struct i915_tkernel_3d_rcs_vertex_payload vertex_payload;
static void check_vertex_payload(void) {
    struct i915_gpu_engine_memory_plan memory, saved_memory;
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    struct i915_tkernel_3d_rcs_shader_metadata saved_metadata = metadata;
    static struct i915_gpu_engine_ppgtt_request request, saved_request;
    struct i915_tkernel_3d_rcs_vertex_payload saved;
    struct i915_tkernel_3d_rcs_coordinates coordinates;
    static union {
        struct i915_tkernel_3d_rcs_vertex_payload payload;
        struct i915_gpu_engine_memory_plan memory;
        struct i915_tkernel_3d_rcs_shader_metadata metadata;
        struct i915_gpu_engine_ppgtt_request request;
        unsigned char bytes[sizeof(struct i915_gpu_engine_ppgtt_request) + 4];
    } alias, alias_saved;
    unsigned i, bit, before;
    uint32_t word;
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    saved_memory = memory;
    assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(9, &memory, &metadata, &request) == 0);
    saved_request = request;
#define BUILD_VERTEX() i915_tkernel_3d_build_rcs_vertex_payload(9, &memory, &metadata, &request, &vertex_payload)
#define VERIFY_VERTEX() i915_tkernel_3d_verify_rcs_vertex_payload(9, &memory, &metadata, &request, &vertex_payload)
    assert(BUILD_VERTEX() == 0 && VERIFY_VERTEX() == 0);
    saved = vertex_payload;
    assert(sizeof(vertex_payload) == 49 * sizeof(uint32_t));
    assert(vertex_payload.offset == memory.blocks[4].offset + 64);
    assert(vertex_payload.fields.buffer_words[1] == request.mappings[1].virtual_address + 64);
    assert(vertex_payload.fields.buffer_words[2] == 0);
    assert(vertex_payload.fields.buffer_known_bits[1] == UINT32_MAX);
    assert(vertex_payload.fields.buffer_known_bits[2] == UINT32_MAX);
    assert(vertex_payload.fields.missing_dependencies == 0x3f);
    assert(!vertex_payload.fields.execution_permitted);
    assert(i915_tkernel_3d_build_rcs_coordinates(&metadata, &coordinates) == 0);
    assert(!memcmp(vertex_payload.words, coordinates.clip_vertices, 48));
    assert(vertex_payload.offset + sizeof(vertex_payload.words) <= memory.blocks[4].offset + 4096);
    for (i = 0; i < sizeof(vertex_payload); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&vertex_payload + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&vertex_payload + i, &word, 4);
            before = log_count;
            assert(VERIFY_VERTEX() == -1 && log_count > before);
            vertex_payload = saved;
        }
    }
    for (i = 0; i < sizeof(metadata); i += 4) {
        word = UINT32_MAX;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        assert(BUILD_VERTEX() == -1 && VERIFY_VERTEX() == -1);
        assert(!memcmp(&vertex_payload, &saved, sizeof(saved)));
        metadata = saved_metadata;
    }
    request.generation++;
    assert(BUILD_VERTEX() == -1 && VERIFY_VERTEX() == -1);
    request = saved_request;
    request.mappings[1].physical_address += 4096;
    assert(BUILD_VERTEX() == -1 && VERIFY_VERTEX() == -1);
    request = saved_request;
    memory.blocks[4].offset += 64;
    assert(BUILD_VERTEX() == -1 && VERIFY_VERTEX() == -1);
    memory = saved_memory;
    assert(!memcmp(&vertex_payload, &saved, sizeof(saved)));
    assert(i915_tkernel_3d_build_rcs_vertex_payload(0, &memory, &metadata, &request, &vertex_payload) == -1);
    assert(i915_tkernel_3d_verify_rcs_vertex_payload(0, &memory, &metadata, &request, &vertex_payload) == -1);
#define BAD_VERTEX(mem, meta, req, out) do { \
    assert(i915_tkernel_3d_build_rcs_vertex_payload(9, mem, meta, req, out) == -1); \
    assert(i915_tkernel_3d_verify_rcs_vertex_payload(9, mem, meta, req, out) == -1); \
} while (0)
    BAD_VERTEX(NULL, &metadata, &request, &vertex_payload);
    BAD_VERTEX(&memory, NULL, &request, &vertex_payload);
    BAD_VERTEX(&memory, &metadata, NULL, &vertex_payload);
    BAD_VERTEX(&memory, &metadata, &request, NULL);
    for (i = 0; i <= 4; i += 4) {
#define OVERLAP_VERTEX(value, mem, meta, req) do { \
    memset(&alias, 0xA5, sizeof(alias)); \
    memcpy(alias.bytes + i, &value, sizeof(value)); \
    alias_saved = alias; \
    BAD_VERTEX(mem, meta, req, &alias.payload); \
    assert(!memcmp(&alias, &alias_saved, sizeof(alias))); \
} while (0)
        OVERLAP_VERTEX(memory,
            (const struct i915_gpu_engine_memory_plan *)(alias.bytes + i), &metadata, &request);
        OVERLAP_VERTEX(metadata, &memory,
            (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i), &request);
        OVERLAP_VERTEX(request, &memory, &metadata,
            (const struct i915_gpu_engine_ppgtt_request *)(alias.bytes + i));
#undef OVERLAP_VERTEX
    }
    assert(!memcmp(&vertex_payload, &saved, sizeof(saved)));
    assert(!memcmp(&request, &saved_request, sizeof(request)));
    assert(!memcmp(&memory, &saved_memory, sizeof(memory)));
    request.generation = 10;
    assert(i915_tkernel_3d_verify_rcs_vertex_payload(10, &memory, &metadata, &request, &vertex_payload) == 0);
    assert(i915_gpu_engine_plan_dma_memory(0x04000000U, 65536U, &memory) == 0);
    assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(9, &memory, &metadata, &request) == 0);
    assert(BUILD_VERTEX() == 0 && VERIFY_VERTEX() == 0);
    assert(vertex_payload.fields.buffer_words[1] == 0x0401b040U);
    memory = saved_memory;
    request = saved_request;
    assert(BUILD_VERTEX() == 0 && !memcmp(&vertex_payload, &saved, sizeof(saved)));
#undef BAD_VERTEX
#undef BUILD_VERTEX
#undef VERIFY_VERTEX
}
static struct i915_tkernel_3d_rcs_vertex_fields vertex_fields;
static void check_vertex_fields(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    struct i915_tkernel_3d_rcs_shader_metadata saved_metadata = metadata;
    struct i915_tkernel_3d_rcs_vertex_fields saved;
    struct i915_tkernel_3d_rcs_coordinates coordinates;
    union {
        struct i915_tkernel_3d_rcs_vertex_fields fields;
        struct i915_tkernel_3d_rcs_shader_metadata metadata;
        unsigned char bytes[sizeof(struct i915_tkernel_3d_rcs_vertex_fields) + 4];
    } alias, alias_saved;
    unsigned i, bit, before;
    uint32_t word;
    assert(i915_tkernel_3d_build_rcs_vertex_fields(&metadata, &vertex_fields) == 0);
    assert(i915_tkernel_3d_verify_rcs_vertex_fields(&metadata, &vertex_fields) == 0);
    assert(vertex_fields.missing_dependencies == 0x3f && !vertex_fields.execution_permitted);
    assert(!vertex_fields.buffer_words[1] && !vertex_fields.buffer_words[2]);
    assert(!vertex_fields.buffer_known_bits[1] && !vertex_fields.buffer_known_bits[2]);
    assert(i915_tkernel_3d_build_rcs_coordinates(&metadata, &coordinates) == 0);
    assert((vertex_fields.buffer_words[0] & 0xfff) == sizeof(coordinates.clip_vertices[0]));
    assert(vertex_fields.buffer_words[3] == sizeof(coordinates.clip_vertices));
    for (i = 0; i < 4; i++)
        assert(((vertex_fields.element_words[1] >> (16 + i * 4)) & 7) == 1);
    saved = vertex_fields;
    for (i = 0; i < sizeof(vertex_fields); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&vertex_fields + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&vertex_fields + i, &word, 4);
            before = log_count;
            assert(i915_tkernel_3d_verify_rcs_vertex_fields(&metadata, &vertex_fields) == -1);
            assert(log_count > before);
            vertex_fields = saved;
        }
    }
    for (i = 0; i < sizeof(metadata); i += 4) {
        word = UINT32_MAX;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        assert(i915_tkernel_3d_build_rcs_vertex_fields(&metadata, &vertex_fields) == -1);
        assert(i915_tkernel_3d_verify_rcs_vertex_fields(&metadata, &vertex_fields) == -1);
        assert(!memcmp(&vertex_fields, &saved, sizeof(saved)));
        metadata = saved_metadata;
    }
    assert(i915_tkernel_3d_build_rcs_vertex_fields(NULL, &vertex_fields) == -1);
    assert(i915_tkernel_3d_build_rcs_vertex_fields(&metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_vertex_fields(NULL, &vertex_fields) == -1);
    assert(i915_tkernel_3d_verify_rcs_vertex_fields(&metadata, NULL) == -1);
    assert(!memcmp(&vertex_fields, &saved, sizeof(saved)));
    for (i = 0; i <= 4; i += 4) {
        memset(&alias, 0xA5, sizeof(alias));
        memcpy(alias.bytes + i, &metadata, sizeof(metadata));
        alias_saved = alias;
        assert(i915_tkernel_3d_build_rcs_vertex_fields(
            (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i),
            &alias.fields) == -1);
        assert(i915_tkernel_3d_verify_rcs_vertex_fields(
            (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i),
            &alias.fields) == -1);
        assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
    }
    metadata.vs_grf_start = 31;
    metadata.ps_grf_start16 = 127;
    assert(i915_tkernel_3d_build_rcs_vertex_fields(&metadata, &vertex_fields) == 0);
    assert(!memcmp(&vertex_fields, &saved, sizeof(saved)));
}
static struct i915_tkernel_3d_rcs_coordinates coordinates;
static void check_coordinates(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    struct i915_tkernel_3d_rcs_shader_metadata saved_metadata = metadata;
    struct i915_tkernel_3d_rcs_coordinates saved;
    union {
        struct i915_tkernel_3d_rcs_coordinates coordinates;
        struct i915_tkernel_3d_rcs_shader_metadata metadata;
        unsigned char bytes[sizeof(struct i915_tkernel_3d_rcs_coordinates) + 4];
    } alias, alias_saved;
    unsigned i, bit, before;
    uint32_t word;
    assert(i915_tkernel_3d_build_rcs_coordinates(&metadata, &coordinates) == 0);
    assert(i915_tkernel_3d_verify_rcs_coordinates(&metadata, &coordinates) == 0);
    assert(coordinates.missing_dependencies == 0x3f && !coordinates.execution_permitted);
    saved = coordinates;
    for (i = 0; i < sizeof(coordinates); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&coordinates + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&coordinates + i, &word, 4);
            before = log_count;
            assert(i915_tkernel_3d_verify_rcs_coordinates(&metadata, &coordinates) == -1);
            assert(log_count > before);
            coordinates = saved;
        }
    }
    for (i = 0; i < sizeof(metadata); i += 4) {
        word = UINT32_MAX;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        assert(i915_tkernel_3d_build_rcs_coordinates(&metadata, &coordinates) == -1);
        assert(i915_tkernel_3d_verify_rcs_coordinates(&metadata, &coordinates) == -1);
        assert(!memcmp(&coordinates, &saved, sizeof(saved)));
        metadata = saved_metadata;
    }
    assert(i915_tkernel_3d_build_rcs_coordinates(NULL, &coordinates) == -1);
    assert(i915_tkernel_3d_build_rcs_coordinates(&metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_coordinates(NULL, &coordinates) == -1);
    assert(i915_tkernel_3d_verify_rcs_coordinates(&metadata, NULL) == -1);
    assert(!memcmp(&coordinates, &saved, sizeof(saved)));
    for (i = 0; i <= 4; i += 4) {
        memset(&alias, 0xA5, sizeof(alias));
        memcpy(alias.bytes + i, &metadata, sizeof(metadata));
        alias_saved = alias;
        assert(i915_tkernel_3d_build_rcs_coordinates(
            (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i),
            &alias.coordinates) == -1);
        assert(i915_tkernel_3d_verify_rcs_coordinates(
            (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i),
            &alias.coordinates) == -1);
        assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
    }
    metadata.vs_grf_start = 31;
    metadata.ps_grf_start8 = 127;
    assert(i915_tkernel_3d_build_rcs_coordinates(&metadata, &coordinates) == 0);
    assert(!memcmp(&coordinates, &saved, sizeof(saved)));
}
static void check_graphics_payload(void) {
    struct i915_gpu_engine_memory_plan memory;
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    static struct i915_tkernel_3d_rcs_msaa2_layout msaa2_layout, saved_msaa2_layout;
    static struct i915_tkernel_3d_rcs_msaa2_surface_fields msaa2_surfaces;
    static struct i915_tkernel_3d_rcs_msaa2_surface_fields saved_msaa2_surfaces;
    struct i915_tkernel_3d_rcs_shader_binary binary = {
        payload_vs, sizeof(payload_vs), payload_ps, sizeof(payload_ps)
    }, bad;
    struct i915_tkernel_3d_rcs_surface_fields surface;
    static struct i915_gpu_engine_ppgtt_request request;
    static struct i915_gpu_engine_ppgtt_request saved_request;
    static struct i915_gpu_engine_ppgtt_request msaa2_request;
    static struct i915_gpu_engine_ppgtt_image msaa2_ppgtt;
    static struct i915_tkernel_3d_rcs_viewport_candidate msaa2_viewport;
    static struct i915_gpu_engine_ppgtt_image ppgtt, saved_ppgtt;
    static struct i915_tkernel_3d_rcs_graphics_payload payload, saved;
    static union {
        struct i915_tkernel_3d_rcs_graphics_payload payload;
        struct i915_gpu_engine_ppgtt_request request;
        struct i915_tkernel_3d_rcs_shader_metadata metadata;
        struct i915_gpu_engine_memory_plan memory;
        struct i915_tkernel_3d_rcs_shader_binary binary;
        unsigned char bytes[sizeof(struct i915_tkernel_3d_rcs_graphics_payload) + 8];
    } alias, alias_saved;
    unsigned page, i, bit;
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    assert(i915_tkernel_3d_build_rcs_msaa2_layout(&memory, &msaa2_layout) == 0);
    assert(i915_tkernel_3d_verify_rcs_msaa2_layout(&memory, &msaa2_layout) == 0);
    assert((msaa2_layout.source_offset & 65535U) == 0U);
    assert(msaa2_layout.source_offset >= memory.blocks[4].offset + 4096U);
    assert((uint64_t)msaa2_layout.source_offset + msaa2_layout.source_bytes <=
        (uint64_t)memory.blocks[4].offset + memory.blocks[4].bytes);
    assert(msaa2_layout.source_bytes == 2U * 1024U * 1024U);
    assert(msaa2_layout.source_pitch == 2048U &&
        msaa2_layout.source_array_pitch_rows == 512U &&
        msaa2_layout.source_qpitch == 128U);
    assert(msaa2_layout.resolve_offset == memory.blocks[5].offset + 4096U);
    assert(msaa2_layout.resolve_bytes == 1024U * 1024U &&
        msaa2_layout.resolve_pitch == 2048U);
    assert((uint64_t)msaa2_layout.resolve_offset + msaa2_layout.resolve_bytes <=
        (uint64_t)memory.blocks[5].offset + memory.blocks[5].bytes);
    assert(msaa2_layout.source_offset + msaa2_layout.source_bytes <=
        msaa2_layout.resolve_offset ||
        msaa2_layout.resolve_offset + msaa2_layout.resolve_bytes <=
        msaa2_layout.source_offset);
    assert(msaa2_layout.missing_dependencies == 0x3fU &&
        msaa2_layout.execution_permitted == 0U);
    assert(i915_tkernel_3d_build_rcs_msaa2_surface_fields(&memory,
        &msaa2_layout, &msaa2_surfaces) == 0);
    assert(i915_tkernel_3d_verify_rcs_msaa2_surface_fields(&memory,
        &msaa2_layout, &msaa2_surfaces) == 0);
    assert(((msaa2_surfaces.source.words[0] >> 12) & 3U) == 3U);
    assert((msaa2_surfaces.source.words[1] & 0x7fffU) == 128U);
    assert(msaa2_surfaces.source.words[2] == 0x01ff01ffU);
    assert(msaa2_surfaces.source.words[3] == 2047U);
    assert(((msaa2_surfaces.source.words[4] >> 3) & 7U) == 1U);
    assert(((msaa2_surfaces.source.words[5] >> 18) & 3U) == 2U);
    assert(((msaa2_surfaces.resolve.words[0] >> 12) & 3U) == 0U);
    assert((msaa2_surfaces.resolve.words[1] & 0x7fffU) == 128U);
    assert(msaa2_surfaces.resolve.words[2] == 0x01ff01ffU);
    assert(msaa2_surfaces.resolve.words[3] == 2047U);
    assert(((msaa2_surfaces.resolve.words[4] >> 3) & 7U) == 0U);
    assert(((msaa2_surfaces.resolve.words[5] >> 18) & 3U) == 0U);
    assert(msaa2_surfaces.source.words[8] == msaa2_layout.source_address);
    assert(msaa2_surfaces.resolve.words[8] == msaa2_layout.resolve_address);
    assert((msaa2_surfaces.source.known_bits[3] & (3U << 19)) == (3U << 19));
    assert(msaa2_surfaces.source.missing_dependencies == 0x3fU &&
        msaa2_surfaces.resolve.missing_dependencies == 0x3fU &&
        msaa2_surfaces.source.execution_permitted == 0U &&
        msaa2_surfaces.resolve.execution_permitted == 0U);
    saved_msaa2_surfaces = msaa2_surfaces;
    msaa2_surfaces.source.words[0] ^= 1U << 12;
    assert(i915_tkernel_3d_verify_rcs_msaa2_surface_fields(&memory,
        &msaa2_layout, &msaa2_surfaces) == -1);
    msaa2_surfaces = saved_msaa2_surfaces;
    saved_msaa2_layout = msaa2_layout;
    msaa2_layout.source_qpitch++;
    assert(i915_tkernel_3d_verify_rcs_msaa2_layout(&memory, &msaa2_layout) == -1);
    msaa2_layout = saved_msaa2_layout;
    assert(i915_tkernel_3d_build_rcs_msaa2_layout(NULL, &msaa2_layout) == -1);
    assert(!memcmp(&msaa2_layout, &saved_msaa2_layout, sizeof(msaa2_layout)));
    assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(1, &memory, &metadata, &request) == 0);
    assert(i915_tkernel_3d_build_rcs_msaa2_ppgtt_request(1, &memory, &metadata,
        &msaa2_layout, &msaa2_request) == 0);
    assert(i915_tkernel_3d_verify_rcs_msaa2_ppgtt_request(1, &memory, &metadata,
        &msaa2_layout, &msaa2_request) == 0);
    assert(msaa2_request.mapping_count == 775U);
    assert(msaa2_request.mappings[11].virtual_address ==
        msaa2_layout.source_address);
    assert(msaa2_request.mappings[522].virtual_address ==
        msaa2_layout.source_address + 511U * 4096U);
    assert(msaa2_request.mappings[523].virtual_address ==
        msaa2_layout.resolve_address + 4U * 4096U);
    assert(msaa2_request.mappings[774].virtual_address ==
        msaa2_layout.resolve_address + 255U * 4096U);
    assert(i915_gpu_engine_build_ppgtt(0x8086U, 0x46d2U, &msaa2_request,
        &msaa2_ppgtt) == 0);
    assert(i915_gpu_engine_verify_ppgtt(0x8086U, 0x46d2U, &msaa2_request,
        &msaa2_ppgtt) == 0);
    msaa2_request.mappings[11].physical_address =
        msaa2_request.mappings[12].physical_address;
    assert(i915_tkernel_3d_verify_rcs_msaa2_ppgtt_request(1, &memory, &metadata,
        &msaa2_layout, &msaa2_request) == -1);
    msaa2_request.mappings[11].physical_address =
        msaa2_layout.source_physical;
    assert(i915_tkernel_3d_build_rcs_viewport_candidate(
        &memory, &metadata, &msaa2_viewport) == 0);
    assert(i915_tkernel_3d_build_rcs_msaa2_viewport_ppgtt_request(
        1, &memory, &metadata, &msaa2_layout, &msaa2_request) == 0);
    assert(i915_tkernel_3d_verify_rcs_msaa2_viewport_ppgtt_request(
        1, &memory, &metadata, &msaa2_layout, &msaa2_request) == 0);
    assert(msaa2_request.mapping_count == 776U);
    assert(msaa2_request.mappings[11].virtual_address == msaa2_viewport.dynamic_base);
    assert(msaa2_request.mappings[12].virtual_address == msaa2_layout.source_address);
    assert(msaa2_request.mappings[523].virtual_address ==
        msaa2_layout.source_address + 511U * 4096U);
    assert(msaa2_request.mappings[524].virtual_address ==
        msaa2_layout.resolve_address + 4U * 4096U);
    assert(msaa2_request.mappings[775].virtual_address ==
        msaa2_layout.resolve_address + 255U * 4096U);
    assert(i915_gpu_engine_build_ppgtt(0x8086U, 0x46d2U, &msaa2_request,
        &msaa2_ppgtt) == 0);
    assert(i915_gpu_engine_verify_ppgtt(0x8086U, 0x46d2U, &msaa2_request,
        &msaa2_ppgtt) == 0);
    msaa2_request.mappings[11].physical_address =
        msaa2_request.mappings[12].physical_address;
    assert(i915_tkernel_3d_verify_rcs_msaa2_viewport_ppgtt_request(
        1, &memory, &metadata, &msaa2_layout, &msaa2_request) == -1);
    assert(i915_tkernel_3d_build_rcs_graphics_payload(1, &memory, &metadata, &request,
        &binary, &payload) == 0);
    assert(i915_tkernel_3d_verify_rcs_graphics_payload(1, &memory, &metadata, &request,
        &binary, &payload) == 0);
    assert(i915_tkernel_3d_build_rcs_surface_fields(&memory, &surface) == 0);
    for (page = 0; page < 4; page++) {
        assert(payload.offsets[page] == 0x61d000U + page * 4096U);
        for (i = 0; i < 1024; i++) {
            uint32_t expected = 0, mask = UINT32_MAX;
            if (page == 0) {
                for (bit = 0; bit < 4; bit++) {
                    unsigned index = i * 4 + bit;
                    if (index < 80)
                        expected |= (uint32_t)payload_vs[index] << (8 * bit);
                    if (index >= 128 && index < 240)
                        expected |= (uint32_t)payload_ps[index - 128] << (8 * bit);
                }
            }
            if (page == 1 && i >= 16 && i < 32) {
                expected = surface.words[i - 16];
                mask = surface.known_bits[i - 16];
            }
            if (page == 2 && i == 64) { expected = 64; mask = 0xffffffc0U; }
            assert(payload.words[page][i] == expected);
            assert(payload.known_bits[page][i] == mask);
        }
    }
    assert(payload.missing_dependencies == 0x3f && !payload.execution_permitted);
    saved = payload;
    saved_request = request;
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46d2, &request, &ppgtt) == 0);
    saved_ppgtt = ppgtt;
    assert(i915_tkernel_3d_verify_rcs_graphics_bundle(1, &memory, &metadata, &request,
        &ppgtt, &binary, &payload) == 0);
    request.generation = 2;
    assert(i915_tkernel_3d_verify_rcs_graphics_bundle(2, &memory, &metadata, &request,
        &ppgtt, &binary, &payload) != 0);
    ppgtt.generation = 2;
    assert(i915_tkernel_3d_verify_rcs_graphics_bundle(2, &memory, &metadata, &request,
        &ppgtt, &binary, &payload) == 0);
    request = saved_request;
    ppgtt = saved_ppgtt;
    assert(!memcmp(&request, &saved_request, sizeof(request)));
    assert(!memcmp(&ppgtt, &saved_ppgtt, sizeof(ppgtt)));
    assert(!memcmp(&payload, &saved, sizeof(payload)));
    for (page = 0; page < 7; page++) {
        for (i = 0; i < 512; i++) {
            unsigned before = log_count;
            ppgtt.tables[page][i] ^= 1ULL << (i % 64);
            assert(i915_tkernel_3d_verify_rcs_graphics_bundle(1, &memory, &metadata,
                &request, &ppgtt, &binary, &payload) != 0);
            assert(log_count > before);
            ppgtt.tables[page][i] = saved_ppgtt.tables[page][i];
        }
    }
    for (i = 0; i < offsetof(struct i915_gpu_engine_ppgtt_image, tables); i += 4) {
        uint32_t word;
        memcpy(&word, (unsigned char *)&ppgtt + i, 4);
        word ^= 1;
        memcpy((unsigned char *)&ppgtt + i, &word, 4);
        assert(i915_tkernel_3d_verify_rcs_graphics_bundle(1, &memory, &metadata,
            &request, &ppgtt, &binary, &payload) != 0);
        ppgtt = saved_ppgtt;
    }
    for (i = 0; i < 8; i++) {
        assert(i915_tkernel_3d_verify_rcs_graphics_bundle(i == 0 ? 0 : (i == 1 ? 2 : 1),
            i == 2 ? NULL : &memory, i == 3 ? NULL : &metadata,
            i == 4 ? NULL : &request, i == 5 ? NULL : &ppgtt,
            i == 6 ? NULL : &binary, i == 7 ? NULL : &payload) != 0);
    }
    /* Generic PTE verification accepts this matching but noncanonical pair.
     * Bundle verification must still reject its extra guard-page mapping. */
    request.mapping_count = 12;
    request.mappings[11].virtual_address = memory.aperture_offset + 0x61c000U;
    request.mappings[11].physical_address = memory.stolen_phys + 0x61c000U;
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46d2, &request, &ppgtt) == 0);
    assert(i915_gpu_engine_verify_ppgtt(0x8086, 0x46d2, &request, &ppgtt) == 0);
    assert(i915_tkernel_3d_verify_rcs_graphics_bundle(1, &memory, &metadata, &request,
        &ppgtt, &binary, &payload) == -1);
    request = saved_request;
    ppgtt = saved_ppgtt;
    request.mapping_count = 7;
    memset(&request.mappings[7], 0,
        (I915_GPU_ENGINE_PPGTT_MAPPINGS - 7) * sizeof(request.mappings[0]));
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46d2, &request, &ppgtt) == 0);
    request = saved_request;
    assert(i915_tkernel_3d_verify_rcs_graphics_bundle(1, &memory, &metadata, &request,
        &ppgtt, &binary, &payload) != 0);
    ppgtt = saved_ppgtt;
    assert(!memcmp(&payload, &saved, sizeof(saved)));
    for (page = 0; page < 4; page++) {
        for (i = 0; i < 1024; i++) {
            payload.words[page][i] ^= 1U << (i % 32);
            assert(i915_tkernel_3d_verify_rcs_graphics_payload(1, &memory, &metadata,
                &request, &binary, &payload) == -1);
            assert(i915_tkernel_3d_verify_rcs_graphics_bundle(1, &memory, &metadata,
                &request, &ppgtt, &binary, &payload) == -1);
            payload.words[page][i] = saved.words[page][i];
            payload.known_bits[page][i] ^= 1U << (i % 32);
            assert(i915_tkernel_3d_verify_rcs_graphics_payload(1, &memory, &metadata,
                &request, &binary, &payload) == -1);
            payload.known_bits[page][i] = saved.known_bits[page][i];
        }
    }
    for (i = 0; i < 6; i++) {
        uint32_t *field = i < 4 ? &payload.offsets[i] :
            (i == 4 ? &payload.missing_dependencies : &payload.execution_permitted);
        for (bit = 0; bit < 32; bit++) {
            *field ^= 1U << bit;
            assert(i915_tkernel_3d_verify_rcs_graphics_payload(1, &memory, &metadata,
                &request, &binary, &payload) == -1);
            *field ^= 1U << bit;
        }
    }
    for (i = 0; i < 10; i++) {
        const struct i915_gpu_engine_memory_plan *m = &memory;
        const struct i915_tkernel_3d_rcs_shader_metadata *mdata = &metadata;
        const struct i915_gpu_engine_ppgtt_request *r = &request;
        const struct i915_tkernel_3d_rcs_shader_binary *b = &binary;
        bad = binary;
        if (i == 0) m = NULL;
        if (i == 1) mdata = NULL;
        if (i == 2) r = NULL;
        if (i == 3) b = NULL;
        if (i == 4) { bad.vs = NULL; b = &bad; }
        if (i == 5) { bad.ps = NULL; b = &bad; }
        if (i == 6) { bad.vs_bytes--; b = &bad; }
        if (i == 7) { bad.ps_bytes++; b = &bad; }
        if (i == 8) { bad.vs = (const unsigned char *)&payload; b = &bad; }
        if (i == 9) { bad.ps = (const unsigned char *)&payload + 8; b = &bad; }
        assert(i915_tkernel_3d_build_rcs_graphics_payload(1, m, mdata, r, b, &payload) == -1);
        assert(i915_tkernel_3d_verify_rcs_graphics_payload(1, m, mdata, r, b, &payload) == -1);
        assert(!memcmp(&payload, &saved, sizeof(saved)));
    }
    assert(i915_tkernel_3d_build_rcs_graphics_payload(1, &memory, &metadata, &request,
        &binary, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_graphics_payload(1, &memory, &metadata, &request,
        &binary, NULL) == -1);
    assert(i915_tkernel_3d_build_rcs_graphics_payload(0, &memory, &metadata, &request,
        &binary, &payload) == -1);
    request.mappings[10].physical_address += 4096;
    assert(i915_tkernel_3d_build_rcs_graphics_payload(1, &memory, &metadata, &request,
        &binary, &payload) == -1);
    assert(!memcmp(&payload, &saved, sizeof(saved)));
    request.mappings[10].physical_address -= 4096;
    for (i = 0; i < sizeof(metadata); i += 4) {
        struct i915_tkernel_3d_rcs_shader_metadata bad_metadata = metadata;
        uint32_t invalid = UINT32_MAX;
        memcpy((unsigned char *)&bad_metadata + i, &invalid, 4);
        assert(i915_tkernel_3d_build_rcs_graphics_payload(1, &memory, &bad_metadata,
            &request, &binary, &payload) == -1);
        assert(i915_tkernel_3d_verify_rcs_graphics_payload(1, &memory, &bad_metadata,
            &request, &binary, &payload) == -1);
        assert(!memcmp(&payload, &saved, sizeof(saved)));
    }
    for (i = 0; i < sizeof(memory); i += 4) {
        struct i915_gpu_engine_memory_plan bad_memory = memory;
        uint32_t invalid = UINT32_MAX;
        memcpy((unsigned char *)&bad_memory + i, &invalid, 4);
        assert(i915_tkernel_3d_build_rcs_graphics_payload(1, &bad_memory, &metadata,
            &request, &binary, &payload) == -1);
        assert(!memcmp(&payload, &saved, sizeof(saved)));
    }
    for (i = 0; i <= 8; i += 8) {
#define CHECK_PAYLOAD_ALIAS(value, m, md, r, b) do { \
        memset(&alias, 0xA5, sizeof(alias)); \
        memcpy(alias.bytes + i, &(value), sizeof(value)); \
        alias_saved = alias; \
        assert(i915_tkernel_3d_build_rcs_graphics_payload(1, m, md, r, b, &alias.payload) == -1); \
        assert(i915_tkernel_3d_verify_rcs_graphics_payload(1, m, md, r, b, &alias.payload) == -1); \
        assert(!memcmp(&alias, &alias_saved, sizeof(alias))); \
} while (0)
        CHECK_PAYLOAD_ALIAS(memory,
            (const struct i915_gpu_engine_memory_plan *)(alias.bytes + i), &metadata, &request, &binary);
        CHECK_PAYLOAD_ALIAS(metadata, &memory,
            (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i), &request, &binary);
        CHECK_PAYLOAD_ALIAS(request, &memory, &metadata,
            (const struct i915_gpu_engine_ppgtt_request *)(alias.bytes + i), &binary);
        CHECK_PAYLOAD_ALIAS(binary, &memory, &metadata, &request,
            (const struct i915_tkernel_3d_rcs_shader_binary *)(alias.bytes + i));
#undef CHECK_PAYLOAD_ALIAS
    }
    {
        unsigned char changed_vs[80], changed_ps[112];
        memcpy(changed_vs, payload_vs, 80);
        memcpy(changed_ps, payload_ps, 112);
        bad = binary;
        bad.vs = changed_vs;
        bad.ps = changed_ps;
        for (i = 0; i < 192; i++) {
            unsigned char *byte = i < 80 ? &changed_vs[i] : &changed_ps[i - 80];
            *byte ^= 1;
            assert(i915_tkernel_3d_verify_rcs_graphics_payload(1, &memory, &metadata,
                &request, &bad, &payload) == -1);
            assert(i915_tkernel_3d_verify_rcs_graphics_bundle(1, &memory, &metadata,
                &request, &ppgtt, &bad, &payload) == -1);
            *byte ^= 1;
        }
    }
    assert(i915_tkernel_3d_verify_rcs_graphics_bundle(1, &memory, &metadata, &request,
        &ppgtt, &binary, &payload) == 0);
    assert(!memcmp(&request, &saved_request, sizeof(request)));
    assert(!memcmp(&ppgtt, &saved_ppgtt, sizeof(ppgtt)));
    assert(!memcmp(&payload, &saved, sizeof(payload)));
}
static struct i915_tkernel_3d_rcs_sba_sync_candidate sync_candidate;
static void check_sync_candidate(void) {
    struct i915_gpu_engine_memory_plan memory, saved_memory;
    struct i915_tkernel_3d_rcs_shader_metadata metadata, saved_metadata;
    struct i915_tkernel_3d_rcs_shader_layout layout;
    static struct i915_tkernel_3d_rcs_sba_sync_candidate saved;
    static union {
        struct i915_gpu_engine_memory_plan memory;
        struct i915_tkernel_3d_rcs_shader_metadata metadata;
        struct i915_tkernel_3d_rcs_sba_sync_candidate candidate;
        unsigned char bytes[sizeof(struct i915_tkernel_3d_rcs_sba_sync_candidate) + 4];
    } alias, alias_saved;
    uint32_t word, tables;
    unsigned i, bit, before;
    metadata = i915_tkernel_3d_offline_metadata;
    saved_metadata = metadata;
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    saved_memory = memory;
    memset(&sync_candidate, 0xA5, sizeof(sync_candidate));
    assert(i915_tkernel_3d_build_rcs_sba_sync_candidate(&memory, &metadata, &sync_candidate) == 0);
    assert(i915_tkernel_3d_verify_rcs_sba_sync_candidate(&memory, &metadata, &sync_candidate) == 0);
    assert(i915_tkernel_3d_build_rcs_shader_layout(&memory, &metadata, &layout) == 0);
    assert(sync_candidate.scratch_offset == layout.binding_pool_offset + 4096U);
    tables = memory.reserved_bytes - I915_GPU_ENGINE_PPGTT_TABLES * 4096U;
    assert(sync_candidate.scratch_offset + sync_candidate.scratch_bytes <= tables);
    assert(sync_candidate.scratch_offset >= memory.blocks[5].offset + memory.blocks[5].bytes + 4096U);
    assert(sync_candidate.slot_bytes == 64 && sync_candidate.scratch_bytes == 4096);
    assert(sync_candidate.fields.before_words[2] == sync_candidate.scratch_address);
    assert(sync_candidate.fields.after_words[2] == sync_candidate.scratch_address + 64);
    assert(!(sync_candidate.fields.before_words[2] & 63));
    assert(!(sync_candidate.fields.after_words[2] & 63));
    assert(sync_candidate.fields.after_words[2] + 8U <=
           sync_candidate.scratch_address + sync_candidate.scratch_bytes);
    assert(sync_candidate.fields.missing_dependencies == 0x3f);
    assert(!sync_candidate.fields.execution_permitted);
    {
        static struct i915_gpu_engine_ppgtt_request request;
        assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(
            1, &memory, &metadata, &request) == 0);
        assert(i915_tkernel_3d_verify_rcs_graphics_ppgtt_request(
            1, &memory, &metadata, &request) == 0);
        assert(request.mapping_count == 11);
        for (i = 7; i < 11; i++) {
            assert(request.mappings[i].virtual_address ==
                   (uint64_t)sync_candidate.scratch_address - (10U - i) * 4096U);
            assert(request.mappings[i].physical_address ==
                   memory.stolen_phys + sync_candidate.scratch_offset - (10U - i) * 4096U);
        }
    }
    saved = sync_candidate;
    for (i = 0; i < sizeof(sync_candidate); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&sync_candidate + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&sync_candidate + i, &word, 4);
            before = log_count;
            assert(i915_tkernel_3d_verify_rcs_sba_sync_candidate(&memory, &metadata, &sync_candidate) == -1);
            assert(log_count > before);
            sync_candidate = saved;
        }
    }
    for (i = 0; i < sizeof(metadata); i += 4) {
        word = UINT32_MAX;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        assert(i915_tkernel_3d_build_rcs_sba_sync_candidate(&memory, &metadata, &sync_candidate) == -1);
        assert(i915_tkernel_3d_verify_rcs_sba_sync_candidate(&memory, &metadata, &sync_candidate) == -1);
        assert(!memcmp(&sync_candidate, &saved, sizeof(saved)));
        metadata = saved_metadata;
    }
    for (i = 0; i < sizeof(memory); i += 4) {
        word = UINT32_MAX;
        memcpy((unsigned char *)&memory + i, &word, 4);
        assert(i915_tkernel_3d_build_rcs_sba_sync_candidate(&memory, &metadata, &sync_candidate) == -1);
        assert(i915_tkernel_3d_verify_rcs_sba_sync_candidate(&memory, &metadata, &sync_candidate) == -1);
        assert(!memcmp(&sync_candidate, &saved, sizeof(saved)));
        memory = saved_memory;
    }
    assert(i915_tkernel_3d_build_rcs_sba_sync_candidate(NULL, &metadata, &sync_candidate) == -1);
    assert(i915_tkernel_3d_build_rcs_sba_sync_candidate(&memory, NULL, &sync_candidate) == -1);
    assert(i915_tkernel_3d_build_rcs_sba_sync_candidate(&memory, &metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_sba_sync_candidate(NULL, &metadata, &sync_candidate) == -1);
    assert(i915_tkernel_3d_verify_rcs_sba_sync_candidate(&memory, NULL, &sync_candidate) == -1);
    assert(i915_tkernel_3d_verify_rcs_sba_sync_candidate(&memory, &metadata, NULL) == -1);
    assert(!memcmp(&sync_candidate, &saved, sizeof(saved)));
    for (i = 0; i <= 4; i += 4) {
        memset(&alias, 0xA5, sizeof(alias));
        memcpy(alias.bytes + i, &memory, sizeof(memory));
        alias_saved = alias;
        assert(i915_tkernel_3d_build_rcs_sba_sync_candidate(
            (const struct i915_gpu_engine_memory_plan *)(alias.bytes + i),
            &metadata, &alias.candidate) == -1);
        assert(i915_tkernel_3d_verify_rcs_sba_sync_candidate(
            (const struct i915_gpu_engine_memory_plan *)(alias.bytes + i),
            &metadata, &alias.candidate) == -1);
        assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
        memset(&alias, 0xA5, sizeof(alias));
        memcpy(alias.bytes + i, &metadata, sizeof(metadata));
        alias_saved = alias;
        assert(i915_tkernel_3d_build_rcs_sba_sync_candidate(&memory,
            (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i),
            &alias.candidate) == -1);
        assert(i915_tkernel_3d_verify_rcs_sba_sync_candidate(&memory,
            (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i),
            &alias.candidate) == -1);
        assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
    }
    memory.aperture_offset = 0xff800000U;
    assert(i915_tkernel_3d_verify_rcs_sba_sync_candidate(&memory, &metadata, &sync_candidate) == -1);
    assert(i915_tkernel_3d_build_rcs_sba_sync_candidate(&memory, &metadata, &sync_candidate) == -1);
    assert(!memcmp(&sync_candidate, &saved, sizeof(saved)));
    memory.aperture_offset = 0xff000000U;
    assert(i915_tkernel_3d_build_rcs_sba_sync_candidate(&memory, &metadata, &sync_candidate) == 0);
    assert(sync_candidate.scratch_address == 0xff620000U);
    assert(sync_candidate.fields.after_words[2] == 0xff620040U);
    assert(i915_tkernel_3d_verify_rcs_sba_sync_candidate(&memory, &metadata, &sync_candidate) == 0);
    assert(!memcmp(&metadata, &saved_metadata, sizeof(metadata)));
    sync_candidate = saved;
}
static struct i915_tkernel_3d_rcs_sba_sync_fields sync_fields;
static void check_sync_fields(void) {
    struct i915_tkernel_3d_rcs_shader_metadata metadata, saved_metadata;
    struct i915_tkernel_3d_rcs_sba_sync_fields saved;
    union {
        struct i915_tkernel_3d_rcs_shader_metadata metadata;
        struct i915_tkernel_3d_rcs_sba_sync_fields fields;
        unsigned char bytes[sizeof(struct i915_tkernel_3d_rcs_sba_sync_fields) + 4];
    } alias, alias_saved;
    unsigned i, bit, before;
    uint32_t word;
    metadata = i915_tkernel_3d_offline_metadata;
    saved_metadata = metadata;
    memset(&sync_fields, 0xA5, sizeof(sync_fields));
    assert(i915_tkernel_3d_build_rcs_sba_sync_fields(&metadata, &sync_fields) == 0);
    assert(i915_tkernel_3d_verify_rcs_sba_sync_fields(&metadata, &sync_fields) == 0);
    assert(sync_fields.missing_dependencies == 0x3f && !sync_fields.execution_permitted);
    for (i = 0; i < 6; i++) {
        assert(!(sync_fields.before_words[i] & ~sync_fields.before_known_bits[i]));
        assert(!(sync_fields.after_words[i] & ~sync_fields.after_known_bits[i]));
        if (i == 2 || i == 3) {
            assert(!sync_fields.before_words[i] && !sync_fields.after_words[i]);
            assert(!sync_fields.before_known_bits[i] && !sync_fields.after_known_bits[i]);
        }
    }
    assert(!(sync_fields.before_known_bits[1] & (1U << 24)));
    assert(!(sync_fields.after_known_bits[1] & (1U << 24)));
    saved = sync_fields;
    for (i = 0; i < sizeof(sync_fields); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&sync_fields + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&sync_fields + i, &word, 4);
            before = log_count;
            assert(i915_tkernel_3d_verify_rcs_sba_sync_fields(&metadata, &sync_fields) == -1);
            assert(log_count > before);
            sync_fields = saved;
        }
    }
    for (i = 0; i < sizeof(metadata); i += 4) {
        word = UINT32_MAX;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        before = log_count;
        assert(i915_tkernel_3d_build_rcs_sba_sync_fields(&metadata, &sync_fields) == -1);
        assert(i915_tkernel_3d_verify_rcs_sba_sync_fields(&metadata, &sync_fields) == -1);
        assert(log_count > before);
        assert(!memcmp(&sync_fields, &saved, sizeof(saved)));
        metadata = saved_metadata;
    }
    assert(i915_tkernel_3d_build_rcs_sba_sync_fields(NULL, &sync_fields) == -1);
    assert(i915_tkernel_3d_build_rcs_sba_sync_fields(&metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_sba_sync_fields(NULL, &sync_fields) == -1);
    assert(i915_tkernel_3d_verify_rcs_sba_sync_fields(&metadata, NULL) == -1);
    assert(!memcmp(&sync_fields, &saved, sizeof(saved)));
    for (i = 0; i <= 4; i += 4) {
        memset(&alias, 0xA5, sizeof(alias));
        memcpy(alias.bytes + i, &metadata, sizeof(metadata));
        alias_saved = alias;
        assert(i915_tkernel_3d_build_rcs_sba_sync_fields(
            (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i),
            &alias.fields) == -1);
        assert(i915_tkernel_3d_verify_rcs_sba_sync_fields(
            (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i),
            &alias.fields) == -1);
        assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
    }
    metadata.vs_grf_start = 31;
    metadata.ps_grf_start8 = 127;
    metadata.ps_grf_start16 = 1;
    assert(i915_tkernel_3d_build_rcs_sba_sync_fields(&metadata, &sync_fields) == 0);
    assert(!memcmp(&sync_fields, &saved, sizeof(saved)));
    assert(i915_tkernel_3d_verify_rcs_sba_sync_fields(&metadata, &sync_fields) == 0);
    assert(!memcmp(&saved_metadata, &i915_tkernel_3d_offline_metadata, sizeof(metadata)));
}
static struct i915_tkernel_3d_rcs_shader_fragment shader_fragment;
static void check_shader_fragment(void) {
    struct i915_gpu_engine_memory_plan memory;
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    static struct i915_tkernel_3d_rcs_shader_layout layout;
    static struct i915_tkernel_3d_rcs_shader_fields shader;
    static struct i915_tkernel_3d_rcs_shader_fragment saved;
    static union {
        struct i915_tkernel_3d_rcs_shader_fragment fragment;
        unsigned char bytes[sizeof(shader) + sizeof(shader_fragment)];
    } alias, alias_saved;
    void *objects[2] = { &layout, &shader };
    size_t sizes[2] = { sizeof(layout), sizeof(shader) };
    uint32_t word;
    unsigned object, i, bit, before;
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    assert(i915_tkernel_3d_build_rcs_shader_layout(&memory, &metadata, &layout) == 0);
    assert(i915_tkernel_3d_build_rcs_shader_fields(&metadata, &shader) == 0);
#define SHADER_BUILD(m,s,l,p,o) i915_tkernel_3d_build_rcs_shader_fragment(m,s,l,p,o)
#define SHADER_VERIFY(m,s,l,p,o) i915_tkernel_3d_verify_rcs_shader_fragment(m,s,l,p,o)
    assert(SHADER_BUILD(&memory, &metadata, &layout, &shader, &shader_fragment) == 0);
    saved = shader_fragment;
    assert(sizeof(shader_fragment) == 192);
    assert(shader_fragment.missing_dependencies == 0x3f && !shader_fragment.execution_permitted);
    for (object = 0; object < 2; object++) {
        for (i = 1U; i <= 1024U; i *= 1024U) {
            metadata.vs_scratch_bytes = object == 0 ? i : 0U;
            metadata.ps_scratch_bytes = object == 1 ? i : 0U;
            before = log_count;
            assert(SHADER_BUILD(&memory, &metadata, &layout, &shader, &shader_fragment) == -1);
            assert(SHADER_VERIFY(&memory, &metadata, &layout, &shader, &shader_fragment) == -1);
            assert(log_count > before && !memcmp(&shader_fragment, &saved, sizeof(saved)));
        }
    }
    metadata = i915_tkernel_3d_offline_metadata;
    for (i = 0; i < sizeof(shader_fragment); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&shader_fragment + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&shader_fragment + i, &word, 4);
            before = log_count;
            assert(SHADER_VERIFY(&memory, &metadata, &layout, &shader, &shader_fragment) == -1);
            assert(log_count > before);
            shader_fragment = saved;
        }
    }
    for (object = 0; object < 2; object++) {
        for (i = 0; i < sizes[object]; i += 4) {
            memcpy(&word, (unsigned char *)objects[object] + i, 4);
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
            before = log_count;
            assert(SHADER_BUILD(&memory, &metadata, &layout, &shader, &shader_fragment) == -1);
            assert(SHADER_VERIFY(&memory, &metadata, &layout, &shader, &shader_fragment) == -1);
            assert(log_count > before && !memcmp(&shader_fragment, &saved, sizeof(saved)));
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
        }
    }
    for (object = 0; object < 5; object++) {
        assert(SHADER_BUILD(object == 0 ? NULL : &memory, object == 1 ? NULL : &metadata,
            object == 2 ? NULL : &layout, object == 3 ? NULL : &shader,
            object == 4 ? NULL : &shader_fragment) == -1);
        assert(SHADER_VERIFY(object == 0 ? NULL : &memory, object == 1 ? NULL : &metadata,
            object == 2 ? NULL : &layout, object == 3 ? NULL : &shader,
            object == 4 ? NULL : &shader_fragment) == -1);
    }
    for (object = 0; object < 4; object++) {
        for (i = 0; i <= 4; i += 4) {
            const void *overlap = alias.bytes + i;
            memset(&alias, 0xa5, sizeof(alias));
            alias_saved = alias;
            assert(SHADER_BUILD(object == 0 ? overlap : &memory, object == 1 ? overlap : &metadata,
                object == 2 ? overlap : &layout, object == 3 ? overlap : &shader,
                &alias.fragment) == -1);
            assert(SHADER_VERIFY(object == 0 ? overlap : &memory, object == 1 ? overlap : &metadata,
                object == 2 ? overlap : &layout, object == 3 ? overlap : &shader,
                &alias.fragment) == -1);
            assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
    shader_fragment.words[10] += layout.instruction_base;
    assert(SHADER_VERIFY(&memory, &metadata, &layout, &shader, &shader_fragment) == -1);
    shader_fragment = saved;
    assert(i915_gpu_engine_plan_dma_memory(0x04000000U, 65536U, &memory) == 0);
    assert(SHADER_BUILD(&memory, &metadata, &layout, &shader, &shader_fragment) == -1);
    assert(SHADER_VERIFY(&memory, &metadata, &layout, &shader, &shader_fragment) == -1);
    assert(!memcmp(&shader_fragment, &saved, sizeof(saved)));
    assert(i915_tkernel_3d_build_rcs_shader_layout(&memory, &metadata, &layout) == 0);
    assert(SHADER_BUILD(&memory, &metadata, &layout, &shader, &shader_fragment) == 0);
    assert(SHADER_VERIFY(&memory, &metadata, &layout, &shader, &shader_fragment) == 0);
    assert(!memcmp(&shader_fragment, &saved, sizeof(saved)));
#undef SHADER_BUILD
#undef SHADER_VERIFY
}
static struct i915_tkernel_3d_rcs_base_fields bases;
static struct i915_tkernel_3d_rcs_context_lri context_lri;
static struct i915_tkernel_3d_rcs_startup_fragment startup;
static void check_startup_fragment(void) {
    struct i915_gpu_engine_memory_plan memory;
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    static struct i915_tkernel_3d_rcs_startup_fragment saved;
    static union {
        struct i915_tkernel_3d_rcs_startup_fragment fragment;
        unsigned char bytes[sizeof(viewport_candidate) + sizeof(startup)];
    } alias, alias_saved;
    void *objects[3] = { &viewport_candidate, &sync_candidate, &context_lri };
    size_t sizes[3] = { sizeof(viewport_candidate), sizeof(sync_candidate), sizeof(context_lri) };
    unsigned object, i, bit, before;
    uint32_t word;
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    assert(i915_tkernel_3d_build_rcs_viewport_candidate(&memory, &metadata, &viewport_candidate) == 0);
    assert(i915_tkernel_3d_build_rcs_sba_sync_candidate(&memory, &metadata, &sync_candidate) == 0);
    assert(i915_tkernel_3d_build_rcs_context_lri(&memory, &metadata, &context_lri) == 0);
#define STARTUP_BUILD(m,s,v,f,l,o) i915_tkernel_3d_build_rcs_startup_fragment(m,s,v,f,l,o)
#define STARTUP_VERIFY(m,s,v,f,l,o) i915_tkernel_3d_verify_rcs_startup_fragment(m,s,v,f,l,o)
    assert(STARTUP_BUILD(&memory, &metadata, &viewport_candidate, &sync_candidate, &context_lri, &startup) == 0);
    saved = startup;
    assert(sizeof(startup) == 480);
    assert(startup.missing_dependencies == 0x3f && !startup.execution_permitted);
    for (i = 0; i < sizeof(startup); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&startup + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&startup + i, &word, 4);
            before = log_count;
            assert(STARTUP_VERIFY(&memory, &metadata, &viewport_candidate, &sync_candidate, &context_lri, &startup) == -1);
            assert(log_count > before);
            startup = saved;
        }
    }
    for (object = 0; object < 3; object++) {
        for (i = 0; i < sizes[object]; i += 4) {
            memcpy(&word, (unsigned char *)objects[object] + i, 4);
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
            before = log_count;
            assert(STARTUP_BUILD(&memory, &metadata, &viewport_candidate, &sync_candidate, &context_lri, &startup) == -1);
            assert(STARTUP_VERIFY(&memory, &metadata, &viewport_candidate, &sync_candidate, &context_lri, &startup) == -1);
            assert(log_count > before && !memcmp(&startup, &saved, sizeof(saved)));
            word ^= 1U;
            memcpy((unsigned char *)objects[object] + i, &word, 4);
        }
    }
    for (object = 0; object < 6; object++) {
        assert(STARTUP_BUILD(object == 0 ? NULL : &memory, object == 1 ? NULL : &metadata,
            object == 2 ? NULL : &viewport_candidate, object == 3 ? NULL : &sync_candidate,
            object == 4 ? NULL : &context_lri, object == 5 ? NULL : &startup) == -1);
        assert(STARTUP_VERIFY(object == 0 ? NULL : &memory, object == 1 ? NULL : &metadata,
            object == 2 ? NULL : &viewport_candidate, object == 3 ? NULL : &sync_candidate,
            object == 4 ? NULL : &context_lri, object == 5 ? NULL : &startup) == -1);
    }
    for (object = 0; object < 5; object++) {
        for (i = 0; i <= 4; i += 4) {
            const void *overlap = alias.bytes + i;
            memset(&alias, 0xa5, sizeof(alias));
            alias_saved = alias;
            assert(STARTUP_BUILD(object == 0 ? overlap : &memory, object == 1 ? overlap : &metadata,
                object == 2 ? overlap : &viewport_candidate, object == 3 ? overlap : &sync_candidate,
                object == 4 ? overlap : &context_lri, &alias.fragment) == -1);
            assert(STARTUP_VERIFY(object == 0 ? overlap : &memory, object == 1 ? overlap : &metadata,
                object == 2 ? overlap : &viewport_candidate, object == 3 ? overlap : &sync_candidate,
                object == 4 ? overlap : &context_lri, &alias.fragment) == -1);
            assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
        }
    }
    assert(i915_gpu_engine_plan_dma_memory(0x04000000U, 65536U, &memory) == 0);
    assert(STARTUP_BUILD(&memory, &metadata, &viewport_candidate, &sync_candidate, &context_lri, &startup) == -1);
    assert(!memcmp(&startup, &saved, sizeof(saved)));
    assert(i915_tkernel_3d_build_rcs_viewport_candidate(&memory, &metadata, &viewport_candidate) == 0);
    assert(i915_tkernel_3d_build_rcs_sba_sync_candidate(&memory, &metadata, &sync_candidate) == 0);
    assert(STARTUP_BUILD(&memory, &metadata, &viewport_candidate, &sync_candidate, &context_lri, &startup) == 0);
    assert(STARTUP_VERIFY(&memory, &metadata, &viewport_candidate, &sync_candidate, &context_lri, &startup) == 0);
    assert(startup.words[22] == 0x04621061);
    assert(startup.words[12] == 0x04620000);
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    assert(i915_tkernel_3d_build_rcs_viewport_candidate(&memory, &metadata, &viewport_candidate) == 0);
    assert(i915_tkernel_3d_build_rcs_sba_sync_candidate(&memory, &metadata, &sync_candidate) == 0);
    assert(STARTUP_BUILD(&memory, &metadata, &viewport_candidate, &sync_candidate, &context_lri, &startup) == 0);
    assert(!memcmp(&startup, &saved, sizeof(saved)));
#undef STARTUP_BUILD
#undef STARTUP_VERIFY
}
static void check_context_lri(void) {
    struct i915_gpu_engine_memory_plan memory, bad_memory;
    struct i915_tkernel_3d_rcs_shader_metadata metadata = i915_tkernel_3d_offline_metadata;
    static struct i915_tkernel_3d_rcs_context_lri saved;
    static union {
        struct i915_tkernel_3d_rcs_context_lri commands;
        unsigned char bytes[sizeof(context_lri) + sizeof(memory)];
    } alias, alias_saved;
    unsigned i, bit, before;
    uint32_t word;
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    assert(i915_tkernel_3d_build_rcs_context_lri(&memory, &metadata, &context_lri) == 0);
    saved = context_lri;
    assert(sizeof(context_lri) == 152);
    assert(context_lri.missing_dependencies == 0x3f && !context_lri.execution_permitted);
    for (i = 0; i < sizeof(context_lri); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&context_lri + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&context_lri + i, &word, 4);
            before = log_count;
            assert(i915_tkernel_3d_verify_rcs_context_lri(&memory, &metadata, &context_lri) == -1);
            assert(log_count > before);
            context_lri = saved;
        }
    }
    assert(i915_tkernel_3d_verify_rcs_context_lri(&memory, &metadata, &context_lri) == 0);
    assert(i915_tkernel_3d_build_rcs_context_lri(NULL, &metadata, &context_lri) == -1);
    assert(i915_tkernel_3d_verify_rcs_context_lri(NULL, &metadata, &context_lri) == -1);
    assert(i915_tkernel_3d_build_rcs_context_lri(&memory, NULL, &context_lri) == -1);
    assert(i915_tkernel_3d_verify_rcs_context_lri(&memory, NULL, &context_lri) == -1);
    assert(i915_tkernel_3d_build_rcs_context_lri(&memory, &metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_context_lri(&memory, &metadata, NULL) == -1);
    bad_memory = memory;
    bad_memory.aperture_offset++;
    assert(i915_tkernel_3d_build_rcs_context_lri(&bad_memory, &metadata, &context_lri) == -1);
    assert(i915_tkernel_3d_verify_rcs_context_lri(&bad_memory, &metadata, &context_lri) == -1);
    metadata.ps_scratch_bytes = 1;
    assert(i915_tkernel_3d_build_rcs_context_lri(&memory, &metadata, &context_lri) == -1);
    assert(i915_tkernel_3d_verify_rcs_context_lri(&memory, &metadata, &context_lri) == -1);
    metadata = i915_tkernel_3d_offline_metadata;
    assert(!memcmp(&context_lri, &saved, sizeof(saved)));
    for (i = 0; i <= 4; i += 4) {
        const struct i915_gpu_engine_memory_plan *m;
        const struct i915_tkernel_3d_rcs_shader_metadata *s;
        memset(&alias, 0xa5, sizeof(alias));
        memcpy(alias.bytes + i, &memory, sizeof(memory));
        m = (const struct i915_gpu_engine_memory_plan *)(alias.bytes + i);
        alias_saved = alias;
        assert(i915_tkernel_3d_build_rcs_context_lri(m, &metadata, &alias.commands) == -1);
        assert(i915_tkernel_3d_verify_rcs_context_lri(m, &metadata, &alias.commands) == -1);
        assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
        memcpy(alias.bytes + i, &metadata, sizeof(metadata));
        s = (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i);
        alias_saved = alias;
        assert(i915_tkernel_3d_build_rcs_context_lri(&memory, s, &alias.commands) == -1);
        assert(i915_tkernel_3d_verify_rcs_context_lri(&memory, s, &alias.commands) == -1);
        assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
    }
    assert(i915_gpu_engine_plan_dma_memory(0x04000000U, 65536U, &memory) == 0);
    assert(i915_tkernel_3d_build_rcs_context_lri(&memory, &metadata, &context_lri) == 0);
    assert(!memcmp(&context_lri, &saved, sizeof(saved)));
}
static void check_bases(void) {
    struct i915_gpu_engine_memory_plan memory, saved_memory;
    struct i915_tkernel_3d_rcs_shader_metadata metadata, saved_metadata;
    struct i915_tkernel_3d_rcs_shader_layout layout;
    static struct i915_tkernel_3d_rcs_base_fields saved;
    static union {
        struct i915_gpu_engine_memory_plan memory;
        struct i915_tkernel_3d_rcs_shader_metadata metadata;
        struct i915_tkernel_3d_rcs_base_fields fields;
        unsigned char bytes[sizeof(struct i915_tkernel_3d_rcs_base_fields) + 4];
    } alias, alias_saved;
    unsigned i, bit, before;
    uint32_t word;
    metadata = i915_tkernel_3d_offline_metadata;
    saved_metadata = metadata;
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    saved_memory = memory;
    memset(&bases, 0xA5, sizeof(bases));
    assert(i915_tkernel_3d_build_rcs_base_fields(&memory, &metadata, &bases) == 0);
    assert(i915_tkernel_3d_verify_rcs_base_fields(&memory, &metadata, &bases) == 0);
    assert(bases.missing_dependencies == 0x3f && !bases.execution_permitted);
    for (i = 0; i < 22; i++)
        assert(!(bases.words[i] & ~bases.known_bits[i]));
    assert(bases.gt_mode_register == 0x7008);
    assert(bases.gt_mode_value == 0x04000400);
    assert(bases.gt_mode_known_bits == 0x04000400);
    assert(bases.words[19] == 0x61 && bases.words[20] == 0 && bases.words[21] == 0);
    bases.words[19] &= ~1U;
    before = log_count;
    assert(i915_tkernel_3d_verify_rcs_base_fields(&memory, &metadata, &bases) == -1);
    assert(log_count > before);
    bases.words[19] |= 1U;
    assert((bases.words[4] & 0x7f0) == 0x60);
    assert((bases.words[10] & 0x7f0) == 0x60);
    assert(i915_tkernel_3d_build_rcs_shader_layout(&memory, &metadata, &layout) == 0);
    assert(bases.words[15] == 0x1001);
    assert(bases.known_bits[15] == 0xfffff001U);
    assert(layout.instruction_base + ((bases.words[15] >> 12) * 4096U) ==
           layout.surface_base);
    assert(layout.vs_ksp + metadata.vs_program_bytes <= 4096U);
    assert(layout.ps_ksp[0] + metadata.ps_program_bytes <= 4096U);
    assert((bases.words[3] >> 16) == 6);
    for (i = 1; i < 22; i++) {
        if (i == 1 || i == 4 || i == 6 || i == 8 ||
            i == 10 || i == 16 || i == 19)
            assert((bases.words[i] & 0x7f0) == 0x60);
    }
    saved = bases;
    for (i = 0; i < sizeof(bases); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&bases + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&bases + i, &word, 4);
            before = log_count;
            assert(i915_tkernel_3d_verify_rcs_base_fields(&memory, &metadata, &bases) == -1);
            assert(log_count > before);
            bases = saved;
        }
    }
    for (i = 0; i < sizeof(metadata); i += 4) {
        word = UINT32_MAX;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        assert(i915_tkernel_3d_build_rcs_base_fields(&memory, &metadata, &bases) == -1);
        assert(i915_tkernel_3d_verify_rcs_base_fields(&memory, &metadata, &bases) == -1);
        assert(!memcmp(&bases, &saved, sizeof(bases)));
        metadata = saved_metadata;
    }
    for (i = 0; i < 4; i++) {
        if (i == 0) memory.aperture_offset++;
        if (i == 1) memory.stolen_phys++;
        if (i == 2) memory.reserved_bytes -= 4096;
        if (i == 3) memory.blocks[5].bytes -= 4096;
        assert(i915_tkernel_3d_build_rcs_base_fields(&memory, &metadata, &bases) == -1);
        assert(i915_tkernel_3d_verify_rcs_base_fields(&memory, &metadata, &bases) == -1);
        assert(!memcmp(&bases, &saved, sizeof(bases)));
        memory = saved_memory;
    }
    assert(i915_tkernel_3d_build_rcs_base_fields(NULL, &metadata, &bases) == -1);
    assert(i915_tkernel_3d_build_rcs_base_fields(&memory, NULL, &bases) == -1);
    assert(i915_tkernel_3d_build_rcs_base_fields(&memory, &metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_base_fields(NULL, &metadata, &bases) == -1);
    assert(i915_tkernel_3d_verify_rcs_base_fields(&memory, NULL, &bases) == -1);
    assert(i915_tkernel_3d_verify_rcs_base_fields(&memory, &metadata, NULL) == -1);
    assert(!memcmp(&bases, &saved, sizeof(bases)));
    for (i = 0; i <= 4; i += 4) {
        memset(&alias, 0xA5, sizeof(alias));
        memcpy(alias.bytes + i, &memory, sizeof(memory));
        alias_saved = alias;
        assert(i915_tkernel_3d_build_rcs_base_fields(
            (const struct i915_gpu_engine_memory_plan *)(alias.bytes + i),
            &metadata, &alias.fields) == -1);
        assert(i915_tkernel_3d_verify_rcs_base_fields(
            (const struct i915_gpu_engine_memory_plan *)(alias.bytes + i),
            &metadata, &alias.fields) == -1);
        assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
        memset(&alias, 0xA5, sizeof(alias));
        memcpy(alias.bytes + i, &metadata, sizeof(metadata));
        alias_saved = alias;
        assert(i915_tkernel_3d_build_rcs_base_fields(&memory,
            (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i),
            &alias.fields) == -1);
        assert(i915_tkernel_3d_verify_rcs_base_fields(&memory,
            (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i),
            &alias.fields) == -1);
        assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
    }
    memory.aperture_offset = 0x02800000U;
    assert(i915_tkernel_3d_verify_rcs_base_fields(&memory, &metadata, &bases) == -1);
    assert(i915_tkernel_3d_build_rcs_base_fields(&memory, &metadata, &bases) == 0);
    assert(bases.words[4] == 0x02e1e061U);
    assert(bases.words[10] == 0x02e1d061U);
    assert(bases.words[15] == saved.words[15]);
    assert(bases.gt_mode_value == saved.gt_mode_value);
    assert(!memcmp(&metadata, &saved_metadata, sizeof(metadata)));
    bases = saved;
}
static struct i915_tkernel_3d_rcs_binding_fields binding;
static void check_binding(void) {
    struct i915_gpu_engine_memory_plan memory, saved_memory;
    struct i915_tkernel_3d_rcs_shader_metadata metadata, saved_metadata;
    struct i915_tkernel_3d_rcs_binding_fields saved;
    static union {
        struct i915_gpu_engine_memory_plan memory;
        struct i915_tkernel_3d_rcs_shader_metadata metadata;
        struct i915_tkernel_3d_rcs_binding_fields fields;
        unsigned char bytes[256];
    } alias, alias_saved;
    unsigned i, bit, before;
    uint32_t word;
    metadata = i915_tkernel_3d_offline_metadata;
    saved_metadata = metadata;
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    saved_memory = memory;
    memset(&binding, 0xA5, sizeof(binding));
    assert(i915_tkernel_3d_build_rcs_binding_fields(&memory, &metadata, &binding) == 0);
    assert(i915_tkernel_3d_verify_rcs_binding_fields(&memory, &metadata, &binding) == 0);
    assert(binding.missing_dependencies == 0x3f && !binding.execution_permitted);
    for (i = 0; i < 4; i++)
        assert(!(binding.pool_words[i] & ~binding.pool_known_bits[i]));
    for (i = 0; i < 2; i++)
        assert(!(binding.ps_pointer_words[i] & ~binding.ps_pointer_known_bits[i]));
    assert(!(binding.table_entry & ~binding.table_entry_known_bits));
    assert((binding.pool_words[1] & 0x7f) == 6);
    assert((binding.pool_words[1] & 0xfffff000U) == 0x0261f000U);
    assert(binding.pool_words[3] >> 12 == 1);
    assert(binding.ps_pointer_words[1] == 32 && binding.table_entry == 64);
    assert(binding.rt_change_words[0] == 0x7A000004U &&
        binding.rt_change_words[1] == 0x00001002U);
    for (i = 2; i < 6; i++) assert(binding.rt_change_words[i] == 0U);
    saved = binding;
    for (i = 0; i < sizeof(binding); i += 4) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&binding + i, 4);
            word ^= 1U << bit;
            memcpy((unsigned char *)&binding + i, &word, 4);
            before = log_count;
            assert(i915_tkernel_3d_verify_rcs_binding_fields(&memory, &metadata, &binding) == -1);
            assert(log_count > before);
            binding = saved;
        }
    }
    for (i = 0; i < sizeof(metadata); i += 4) {
        word = UINT32_MAX;
        memcpy((unsigned char *)&metadata + i, &word, 4);
        assert(i915_tkernel_3d_build_rcs_binding_fields(&memory, &metadata, &binding) == -1);
        assert(i915_tkernel_3d_verify_rcs_binding_fields(&memory, &metadata, &binding) == -1);
        assert(!memcmp(&binding, &saved, sizeof(binding)));
        metadata = saved_metadata;
    }
    for (i = 0; i < 4; i++) {
        if (i == 0) memory.aperture_offset++;
        if (i == 1) memory.stolen_phys++;
        if (i == 2) memory.reserved_bytes -= 4096;
        if (i == 3) memory.blocks[5].bytes -= 4096;
        assert(i915_tkernel_3d_build_rcs_binding_fields(&memory, &metadata, &binding) == -1);
        assert(i915_tkernel_3d_verify_rcs_binding_fields(&memory, &metadata, &binding) == -1);
        assert(!memcmp(&binding, &saved, sizeof(binding)));
        memory = saved_memory;
    }
    assert(i915_tkernel_3d_build_rcs_binding_fields(NULL, &metadata, &binding) == -1);
    assert(i915_tkernel_3d_build_rcs_binding_fields(&memory, NULL, &binding) == -1);
    assert(i915_tkernel_3d_build_rcs_binding_fields(&memory, &metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_binding_fields(NULL, &metadata, &binding) == -1);
    assert(i915_tkernel_3d_verify_rcs_binding_fields(&memory, NULL, &binding) == -1);
    assert(i915_tkernel_3d_verify_rcs_binding_fields(&memory, &metadata, NULL) == -1);
    assert(!memcmp(&binding, &saved, sizeof(binding)));
    for (i = 0; i <= 4; i += 4) {
        memset(&alias, 0xA5, sizeof(alias));
        memcpy(alias.bytes + i, &memory, sizeof(memory));
        alias_saved = alias;
        assert(i915_tkernel_3d_build_rcs_binding_fields(
            (const struct i915_gpu_engine_memory_plan *)(alias.bytes + i),
            &metadata, &alias.fields) == -1);
        assert(i915_tkernel_3d_verify_rcs_binding_fields(
            (const struct i915_gpu_engine_memory_plan *)(alias.bytes + i),
            &metadata, &alias.fields) == -1);
        assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
        memset(&alias, 0xA5, sizeof(alias));
        memcpy(alias.bytes + i, &metadata, sizeof(metadata));
        alias_saved = alias;
        assert(i915_tkernel_3d_build_rcs_binding_fields(&memory,
            (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i),
            &alias.fields) == -1);
        assert(i915_tkernel_3d_verify_rcs_binding_fields(&memory,
            (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i),
            &alias.fields) == -1);
        assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
    }
    memory.aperture_offset = 0x02800000U;
    assert(i915_tkernel_3d_verify_rcs_binding_fields(&memory, &metadata, &binding) == -1);
    assert(i915_tkernel_3d_build_rcs_binding_fields(&memory, &metadata, &binding) == 0);
    assert(binding.pool_words[1] == 0x02e1f806U);
    assert(binding.ps_pointer_words[1] == 32 && binding.table_entry == 64);
    assert(!memcmp(&metadata, &saved_metadata, sizeof(metadata)));
    binding = saved;
}
static void print_words(const uint32_t *words, unsigned count) {
    unsigned i;
    printf("[");
    for (i = 0; i < count; i++) printf("%s%u", i ? "," : "", words[i]);
    printf("]");
}
int main(void) {
    static struct i915_tkernel_3d_rcs_shader_metadata metadata, saved_metadata;
    static struct i915_tkernel_3d_rcs_shader_fields fields, saved;
    static struct i915_tkernel_3d_rcs_sbe_fields color_sbe;
    static struct i915_tkernel_3d_rcs_vertex_fields color_vertex;
    static struct i915_tkernel_3d_rcs_vf_fields color_vf;
    static struct i915_gpu_engine_memory_plan color_memory;
    static struct i915_gpu_engine_ppgtt_request color_request;
    static struct i915_tkernel_3d_rcs_vertex_payload color_payload;
    static struct i915_tkernel_3d_rcs_vertex_fragment color_fragment;
    const uint32_t invalid[] = {
        1, 0, 0, 0, 32, 0, 0, 1, 0, 0, 0, 128, 128, 1, 0, 0, 0, 1,
        0, 0, 2, 1, 2
    };
    unsigned i, bit, log_before;
    uint32_t word;
    static union {
        struct i915_tkernel_3d_rcs_shader_metadata metadata;
        struct i915_tkernel_3d_rcs_shader_fields fields;
        unsigned char bytes[sizeof(struct i915_tkernel_3d_rcs_shader_fields) + 4];
    } alias, alias_saved;
    metadata = i915_tkernel_3d_offline_metadata;
    if (metadata.profile_version == 3U) {
        assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U,
                                               &color_memory) == 0);
        assert(i915_tkernel_3d_build_rcs_shader_fields(&metadata, &fields) == 0);
        assert(i915_tkernel_3d_verify_rcs_shader_fields(&metadata, &fields) == 0);
        assert(fields.ps_extra_words[1] == 0x80000100U);
        assert(i915_tkernel_3d_build_rcs_sbe_fields(&metadata, &color_sbe) == 0);
        assert(i915_tkernel_3d_verify_rcs_sbe_fields(&metadata, &color_sbe) == 0);
        assert(i915_tkernel_3d_build_rcs_vertex_fields(&metadata, &color_vertex) == 0);
        assert(i915_tkernel_3d_verify_rcs_vertex_fields(&metadata, &color_vertex) == 0);
        assert((color_vertex.buffer_words[0] & 0xfffU) == 32U);
        assert(color_vertex.buffer_words[3] == 96U);
        assert(color_vertex.element_words[2] == 0x02000010U);
        assert(i915_tkernel_3d_build_rcs_vf_fields(&metadata, &color_vf) == 0);
        assert(i915_tkernel_3d_verify_rcs_vf_fields(&metadata, &color_vf) == 0);
        assert(i915_tkernel_3d_build_rcs_graphics_ppgtt_request(9, &color_memory,
            &metadata, &color_request) == 0);
        assert(i915_tkernel_3d_build_rcs_vertex_payload(9, &color_memory,
            &metadata, &color_request, &color_payload) == 0);
        assert(i915_tkernel_3d_verify_rcs_vertex_payload(9, &color_memory,
            &metadata, &color_request, &color_payload) == 0);
        assert(i915_tkernel_3d_build_rcs_vertex_fragment(9, &color_memory,
            &metadata, &color_request, &color_payload, &color_vf,
            &color_fragment) == 0);
        assert(i915_tkernel_3d_verify_rcs_vertex_fragment(9, &color_memory,
            &metadata, &color_request, &color_payload, &color_vf,
            &color_fragment) == 0);
        check_viewport_mapping_payload();
        printf("{\"color_ps_extra\":%u,\"color_sbe_words\":",
               fields.ps_extra_words[1]);
        print_words(color_sbe.words, 6);
        printf(",\"color_sbe_masks\":");
        print_words(color_sbe.known_bits, 6);
        printf(",\"color_sbe_swiz_words\":");
        print_words(color_sbe.swiz_words, 11);
        printf(",\"color_sbe_swiz_masks\":");
        print_words(color_sbe.swiz_known_bits, 11);
        printf(",\"color_vertex_fields\":");
        print_words(color_vertex.element_words, 4);
        printf(",\"color_vertex_field_masks\":");
        print_words(color_vertex.element_known_bits, 4);
        printf(",\"color_vertex_buffer_words\":");
        print_words(color_payload.fields.buffer_words, 4);
        printf(",\"color_payload_words\":");
        print_words(color_payload.words, 24);
        printf(",\"color_vertex_fragment_words\":");
        print_words(color_fragment.words, I915_TKERNEL_3D_RCS_VERTEX_FRAGMENT_DWORDS);
        printf(",\"color_vertex_fragment_masks\":");
        print_words(color_fragment.known_bits, I915_TKERNEL_3D_RCS_VERTEX_FRAGMENT_DWORDS);
        {
            static struct i915_tkernel_3d_rcs_urb_previous previous = {
                {1, 1, 1, 1}, {64, 0, 0, 0}, {64, 4, 4, 4}
            };
            static struct i915_tkernel_3d_rcs_urb_transition transition;
            static struct i915_tkernel_3d_rcs_batch_plan plan;
            assert(i915_tkernel_3d_build_rcs_urb_transition(
                &metadata, &previous, &transition) == 0);
            assert(tk3d_rcs_batch_plan(&metadata, &previous, &transition,
                &plan, NULL) == 0);
            printf(",\"batch_dword_count\":%u", plan.dword_count);
            printf(",\"vertex_batch_spans\":[");
            for (i = 16; i <= 18; i++) {
                const struct i915_tkernel_3d_rcs_batch_span *span = &plan.spans[i];
                if (i != 16) printf(",");
                printf("[%u,%u,%u]", span->first_dword, span->dword_count,
                    span->destination_dword);
            }
            printf("]");
        }
        {
            static struct i915_tkernel_3d_rcs_urb_previous previous = {
                {1, 1, 2, 1}, {256, 0, 0, 0}, {4, 4, 4, 4}
            };
            static struct i915_tkernel_3d_rcs_urb_transition transition;
            static struct i915_tkernel_3d_rcs_batch_plan plan;
            assert(i915_tkernel_3d_build_rcs_urb_transition(
                &metadata, &previous, &transition) == 0);
            assert(i915_tkernel_3d_build_rcs_batch_plan(
                &metadata, &previous, &transition, &plan) == 0);
            printf(",\"runtime_batch_dword_count\":%u", plan.dword_count);
            printf(",\"runtime_vertex_batch_spans\":[");
            for (i = 16; i <= 18; i++) {
                const struct i915_tkernel_3d_rcs_batch_span *span = &plan.spans[i];
                if (i != 16) printf(",");
                printf("[%u,%u,%u]", span->first_dword, span->dword_count,
                    span->destination_dword);
            }
            printf("]");
        }
        printf("}\n");
        return 0;
    }
    {
        static struct i915_gpu_engine_memory_plan memory;
        static struct i915_tkernel_3d_rcs_shader_layout layout;
        assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
        assert(i915_tkernel_3d_build_rcs_shader_layout(&memory, &metadata, &layout) == 0);
        assert(i915_tkernel_3d_verify_rcs_shader_layout(&memory, &metadata, &layout) == 0);
        assert(layout.instruction_base == 0x0261D000U);
        assert(layout.surface_base == 0x0261E000U);
        assert(layout.binding_pool_base == 0x0261F000U);
        assert(layout.vs_ksp == 0 && layout.ps_ksp[0] == 128 && layout.ps_ksp[2] == 192);
        assert(layout.binding_table_pointer_field == 32 && layout.binding_table_entry == 64);
        assert(layout.missing_dependencies == 0x3f && !layout.execution_permitted);
    }
    assert(sizeof(metadata) == sizeof(invalid));
    saved_metadata = metadata;
    memset(&fields, 0xA5, sizeof(fields));
    assert(i915_tkernel_3d_build_rcs_shader_fields(&metadata, &fields) == 0);
    assert(fields.missing_dependencies == 0x3f && !fields.execution_permitted);
    assert(i915_tkernel_3d_verify_rcs_shader_fields(&metadata, &fields) == 0);
    assert(!memcmp(&metadata, &saved_metadata, sizeof(metadata)));
    saved = fields;
    for (i = 0; i < 9; i++) {
        assert(!(fields.vs_words[i] & ~fields.vs_known_bits[i]));
    }
    for (i = 0; i < 12; i++) {
        assert(!(fields.ps_words[i] & ~fields.ps_known_bits[i]));
    }
    for (i = 0; i < 2; i++) {
        assert(!(fields.ps_extra_words[i] & ~fields.ps_extra_known_bits[i]));
    }
    /* Every output bit, including unknown words, relative slots and gates. */
    for (i = 0; i < sizeof(fields); i += sizeof(word)) {
        for (bit = 0; bit < 32; bit++) {
            memcpy(&word, (unsigned char *)&fields + i, sizeof(word));
            word ^= 1U << bit;
            memcpy((unsigned char *)&fields + i, &word, sizeof(word));
            log_before = log_count;
            assert(i915_tkernel_3d_verify_rcs_shader_fields(&metadata, &fields) == -1);
            assert(log_count > log_before);
            fields = saved;
        }
    }
    for (i = 0; i < sizeof(invalid) / sizeof(invalid[0]); i++) {
        memcpy((unsigned char *)&metadata + i * sizeof(word), &invalid[i], sizeof(word));
        log_before = log_count;
        assert(i915_tkernel_3d_build_rcs_shader_fields(&metadata, &fields) == -1);
        assert(log_count > log_before);
        assert(!memcmp(&fields, &saved, sizeof(fields)));
        assert(i915_tkernel_3d_verify_rcs_shader_fields(&metadata, &fields) == -1);
        metadata = saved_metadata;
    }
    for (bit = 0; bit < 32; bit++) {
        metadata.ps_extra_input_flags = 1U << bit;
        assert(i915_tkernel_3d_build_rcs_shader_fields(&metadata, &fields) == -1);
        assert(!memcmp(&fields, &saved, sizeof(fields)));
        assert(i915_tkernel_3d_verify_rcs_shader_fields(&metadata, &fields) == -1);
    }
    metadata = saved_metadata;
    assert(i915_tkernel_3d_build_rcs_shader_fields(NULL, &fields) == -1);
    assert(!memcmp(&fields, &saved, sizeof(fields)));
    assert(i915_tkernel_3d_build_rcs_shader_fields(&metadata, NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_shader_fields(NULL, &fields) == -1);
    assert(i915_tkernel_3d_verify_rcs_shader_fields(&metadata, NULL) == -1);
    for (i = 0; i <= 4; i += 4) {
        memset(&alias, 0xA5, sizeof(alias));
        memcpy(alias.bytes + i, &metadata, sizeof(metadata));
        alias_saved = alias;
        assert(i915_tkernel_3d_build_rcs_shader_fields(
            (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i),
            &alias.fields) == -1);
        assert(i915_tkernel_3d_verify_rcs_shader_fields(
            (const struct i915_tkernel_3d_rcs_shader_metadata *)(alias.bytes + i),
            &alias.fields) == -1);
        assert(!memcmp(&alias, &alias_saved, sizeof(alias)));
    }
    metadata.vs_grf_start = 31;
    metadata.ps_grf_start8 = 127;
    metadata.ps_grf_start16 = 1;
    assert(i915_tkernel_3d_build_rcs_shader_fields(&metadata, &fields) == 0);
    assert(fields.vs_words[6] == 0x01F00800U);
    assert(fields.ps_words[7] == 0x007F0001U);
    assert(i915_tkernel_3d_verify_rcs_shader_fields(&metadata, &fields) == 0);
    assert(i915_tkernel_3d_verify_rcs_shader_fields(&saved_metadata, &fields) == -1);
    fields = saved;
    check_binding();
    check_bases();
    check_shader_fragment();
    check_context_lri();
    check_sync_fields();
    check_sync_candidate();
    check_graphics_payload();
    check_coordinates();
    check_vertex_fields();
    check_vertex_payload();
    check_vf_fields();
    check_vertex_input_bundle();
    check_vertex_fragment();
    check_urb_fields();
    check_urb_transition();
    check_urb_fragment();
    check_sf_fields();
    check_raster_fragment();
    check_depth_surface_fragment();
    check_sample_fragment();
    check_pixel_fragment();
    check_dynamic_pointer_fragment();
    check_depth_test_fragment();
    check_context_draw_fragment();
    check_inactive_fragment();
    check_context_init_fragment();
    check_preempt_enable_fragment();
    check_inactive_transition_fragment();
    check_pixel_depth_fragment();
    check_clip_fields();
    check_raster_fields();
    check_sample_fields();
    check_drawing_fields();
    check_sbe_fields();
    check_depth_fields();
    check_wm_fields();
    check_inactive_fields();
    check_binding_fragment();
    check_viewport_candidate();
    check_viewport_mapping_payload();
    check_startup_fragment();
    printf("{\"vs_words\":"); print_words(fields.vs_words, 9);
    printf(",\"vs_masks\":"); print_words(fields.vs_known_bits, 9);
    printf(",\"ps_words\":"); print_words(fields.ps_words, 12);
    printf(",\"ps_masks\":"); print_words(fields.ps_known_bits, 12);
    printf(",\"ps_extra_words\":"); print_words(fields.ps_extra_words, 2);
    printf(",\"ps_extra_masks\":"); print_words(fields.ps_extra_known_bits, 2);
    printf(",\"ps_slot_simd\":"); print_words(fields.ps_slot_simd, 3);
    printf(",\"ps_slot_offsets\":"); print_words(fields.ps_slot_offsets, 3);
    printf(",\"pool_words\":"); print_words(binding.pool_words, 4);
    printf(",\"pool_masks\":"); print_words(binding.pool_known_bits, 4);
    printf(",\"pointer_words\":"); print_words(binding.ps_pointer_words, 2);
    printf(",\"pointer_masks\":"); print_words(binding.ps_pointer_known_bits, 2);
    printf(",\"rt_change_words\":"); print_words(binding.rt_change_words, 6);
    printf(",\"rt_change_masks\":"); print_words(binding.rt_change_known_bits, 6);
    printf(",\"table_words\":"); print_words(&binding.table_entry, 1);
    printf(",\"table_masks\":"); print_words(&binding.table_entry_known_bits, 1);
    printf(",\"base_words\":"); print_words(bases.words, 22);
    printf(",\"base_masks\":"); print_words(bases.known_bits, 22);
    printf(",\"shader_fragment_words\":"); print_words(shader_fragment.words, 23);
    printf(",\"shader_fragment_masks\":"); print_words(shader_fragment.known_bits, 23);
    printf(",\"vertex_fragment_words\":"); print_words(vertex_fragment.words, 20);
    printf(",\"vertex_fragment_masks\":"); print_words(vertex_fragment.known_bits, 20);
    printf(",\"binding_fragment_words\":"); print_words(binding_fragment.words, 30);
    printf(",\"binding_fragment_masks\":"); print_words(binding_fragment.known_bits, 30);
    printf(",\"finish_words\":"); print_words(finish_fragment.words, 20);
    printf(",\"finish_masks\":"); print_words(finish_fragment.known_bits, 20);
    printf(",\"startup_words\":"); print_words(startup.words, 59);
    printf(",\"startup_masks\":"); print_words(startup.known_bits, 59);
    printf(",\"context_lri_words\":"); print_words(context_lri.words[0], 18);
    printf(",\"context_lri_masks\":"); print_words(context_lri.known_bits[0], 18);
    printf(",\"pipeline_select_words\":"); print_words(&bases.pipeline_select, 1);
    printf(",\"pipeline_select_masks\":"); print_words(&bases.pipeline_select_known_bits, 1);
    printf(",\"pipeline_flush_words\":"); print_words(bases.pipeline_flush_words, 6);
    printf(",\"pipeline_flush_masks\":"); print_words(bases.pipeline_flush_known_bits, 6);
    printf(",\"context_registers\":"); print_words(bases.context_registers, 5);
    printf(",\"context_values\":"); print_words(bases.context_values, 5);
    printf(",\"context_masks\":"); print_words(bases.context_known_bits, 5);
    printf(",\"mode_words\":"); print_words(&bases.gt_mode_value, 1);
    printf(",\"mode_masks\":"); print_words(&bases.gt_mode_known_bits, 1);
    printf(",\"mode_register\":%u", bases.gt_mode_register);
    printf(",\"sync_before_words\":"); print_words(sync_fields.before_words, 6);
    printf(",\"sync_before_masks\":"); print_words(sync_fields.before_known_bits, 6);
    printf(",\"sync_after_words\":"); print_words(sync_fields.after_words, 6);
    printf(",\"sync_after_masks\":"); print_words(sync_fields.after_known_bits, 6);
    printf(",\"candidate_before_words\":"); print_words(sync_candidate.fields.before_words, 6);
    printf(",\"candidate_before_masks\":"); print_words(sync_candidate.fields.before_known_bits, 6);
    printf(",\"candidate_after_words\":"); print_words(sync_candidate.fields.after_words, 6);
    printf(",\"candidate_after_masks\":"); print_words(sync_candidate.fields.after_known_bits, 6);
    printf(",\"scratch_offset\":%u", sync_candidate.scratch_offset);
    printf(",\"scratch_address\":%u", sync_candidate.scratch_address);
    printf(",\"scratch_bytes\":%u", sync_candidate.scratch_bytes);
    printf(",\"slot_bytes\":%u", sync_candidate.slot_bytes);
    {
        uint32_t vertices[12];
        memcpy(vertices, coordinates.clip_vertices, sizeof(vertices));
        printf(",\"clip_vertices\":"); print_words(vertices, 12);
    }
    printf(",\"viewport_words\":"); print_words(coordinates.viewport_words, 16);
    printf(",\"viewport_masks\":"); print_words(coordinates.viewport_known_bits, 16);
    printf(",\"vertex_buffer_words\":"); print_words(vertex_fields.buffer_words, 4);
    printf(",\"vertex_buffer_masks\":"); print_words(vertex_fields.buffer_known_bits, 4);
    printf(",\"vertex_element_words\":"); print_words(vertex_fields.element_words, 2);
    printf(",\"vertex_element_masks\":"); print_words(vertex_fields.element_known_bits, 2);
    printf(",\"instancing_words\":"); print_words(vertex_fields.instancing_words, 3);
    printf(",\"instancing_masks\":"); print_words(vertex_fields.instancing_known_bits, 3);
    printf(",\"vertex_payload_words\":"); print_words(vertex_payload.words, 12);
    printf(",\"vertex_payload_offset\":%u", vertex_payload.offset);
    printf(",\"vertex_payload_buffer_words\":"); print_words(vertex_payload.fields.buffer_words, 4);
    printf(",\"vertex_payload_buffer_masks\":"); print_words(vertex_payload.fields.buffer_known_bits, 4);
    printf(",\"sgvs_words\":"); print_words(vf_fields.sgvs_words, 2);
    printf(",\"sgvs_masks\":"); print_words(vf_fields.sgvs_known_bits, 2);
    printf(",\"sgvs2_words\":"); print_words(vf_fields.sgvs2_words, 3);
    printf(",\"sgvs2_masks\":"); print_words(vf_fields.sgvs2_known_bits, 3);
    printf(",\"topology_words\":"); print_words(vf_fields.topology_words, 2);
    printf(",\"topology_masks\":"); print_words(vf_fields.topology_known_bits, 2);
    printf(",\"vf_words\":"); print_words(vf_fields.vf_words, 2);
    printf(",\"primitive_words\":"); print_words(vf_fields.primitive_words, 7);
    printf(",\"primitive_masks\":"); print_words(vf_fields.primitive_known_bits, 7);
    printf(",\"vf_masks\":"); print_words(vf_fields.vf_known_bits, 2);
    {
        unsigned stage;
        for (stage = 0; stage < 4; stage++) {
            printf(",\"urb%u_words\":", stage); print_words(urb_fields.words[stage], 2);
            printf(",\"urb%u_masks\":", stage); print_words(urb_fields.known_bits[stage], 2);
        }
    }
    printf(",\"urb_push_bytes\":%u", urb_fields.push_reserved_bytes);
    printf(",\"urb_vs_bytes\":%u", urb_fields.vs_reserved_bytes);
    printf(",\"urb_required_bytes\":%u", urb_fields.required_render_urb_bytes);
    printf(",\"urb_per_poly\":%u", urb_fields.sf_deref_per_poly);
    {
        unsigned stage;
        for (stage = 0; stage < 4; stage++) {
            printf(",\"urb_temp%u_words\":", stage); print_words(urb_transition.temporary_words[stage], 2);
            printf(",\"urb_temp%u_masks\":", stage); print_words(urb_transition.temporary_known_bits[stage], 2);
        }
    }
    printf(",\"urb_flush_words\":"); print_words(urb_transition.flush_words, 6);
    printf(",\"urb_flush_masks\":"); print_words(urb_transition.flush_known_bits, 6);
    printf(",\"urb_wa_dwords\":%u", urb_transition.workaround_dwords);
    printf(",\"urb_transition_bytes\":%u", urb_transition.required_render_urb_bytes);
    printf(",\"urb_transition_change_mask\":%u", urb_transition_change_mask);
    {
        unsigned branch;
        for (branch = 0; branch < 2; branch++) {
            printf(",\"urb_fragment%u_words\":", branch); print_words(urb_fragment[branch].words, 22);
            printf(",\"urb_fragment%u_masks\":", branch); print_words(urb_fragment[branch].known_bits, 22);
            printf(",\"urb_fragment%u_count\":%u", branch, urb_fragment[branch].dword_count);
            printf(",\"urb_fragment%u_bytes\":%u", branch, urb_fragment[branch].required_render_urb_bytes);
        }
    }
    printf(",\"sf_words\":"); print_words(sf_fields.words, 4);
    printf(",\"raster_fragment_words\":"); print_words(raster_fragment.words, 13);
    printf(",\"raster_fragment_masks\":"); print_words(raster_fragment.known_bits, 13);
    printf(",\"depth_surface_fragment_words\":"); print_words(depth_surface_fragment.words, 24);
    printf(",\"depth_surface_fragment_masks\":"); print_words(depth_surface_fragment.known_bits, 24);
    printf(",\"sample_fragment_words\":"); print_words(sample_fragment.words, 13);
    printf(",\"sample_fragment_masks\":"); print_words(sample_fragment.known_bits, 13);
    printf(",\"pixel_fragment_words\":"); print_words(pixel_fragment.words, 21);
    printf(",\"pixel_fragment_masks\":"); print_words(pixel_fragment.known_bits, 21);
    printf(",\"dynamic_pointer_fragment_words\":"); print_words(dynamic_pointer_fragment.words, 6);
    printf(",\"dynamic_pointer_fragment_masks\":"); print_words(dynamic_pointer_fragment.known_bits, 6);
    printf(",\"depth_test_fragment_words\":"); print_words(depth_test_fragment.words, 8);
    printf(",\"depth_test_fragment_masks\":"); print_words(depth_test_fragment.known_bits, 8);
    printf(",\"context_draw_fragment_words\":"); print_words(context_draw_fragment.words, 16);
    printf(",\"context_draw_fragment_masks\":"); print_words(context_draw_fragment.known_bits, 16);
    printf(",\"inactive_fragment_words\":"); print_words(inactive_fragment.words, 39);
    printf(",\"inactive_fragment_masks\":"); print_words(inactive_fragment.known_bits, 39);
    printf(",\"context_init_fragment_words\":"); print_words(context_init_fragment.words, 25);
    printf(",\"context_init_fragment_masks\":"); print_words(context_init_fragment.known_bits, 25);
    printf(",\"preempt_enable_words\":"); print_words(preempt_enable_fragment.words, 259);
    printf(",\"preempt_enable_masks\":"); print_words(preempt_enable_fragment.known_bits, 259);
    printf(",\"inactive_transition_words\":"); print_words(inactive_transition_fragment.words, 298);
    printf(",\"inactive_transition_masks\":"); print_words(inactive_transition_fragment.known_bits, 298);
    printf(",\"pixel_depth_words\":"); print_words(pixel_depth_fragment.words, 29);
    printf(",\"pixel_depth_masks\":"); print_words(pixel_depth_fragment.known_bits, 29);
    printf(",\"sf_masks\":"); print_words(sf_fields.known_bits, 4);
    printf(",\"viewport_base_words\":"); print_words(viewport_candidate.base.words, 22);
    printf(",\"viewport_base_masks\":"); print_words(viewport_candidate.base.known_bits, 22);
    printf(",\"viewport_pointer_words\":"); print_words(viewport_candidate.pointer_words, 2);
    printf(",\"blend_pointer_words\":"); print_words(viewport_candidate.blend_pointer_words, 2);
    printf(",\"blend_pointer_masks\":"); print_words(viewport_candidate.blend_pointer_known_bits, 2);
    printf(",\"cc_pointer_words\":"); print_words(viewport_candidate.cc_pointer_words, 2);
    printf(",\"cc_pointer_masks\":"); print_words(viewport_candidate.cc_pointer_known_bits, 2);
    printf(",\"cc_offset\":%u,\"cc_address\":%u",
        viewport_candidate.cc_offset, viewport_candidate.cc_address);
    printf(",\"cc_words\":"); print_words(viewport_candidate.cc_words, 6);
    printf(",\"cc_masks\":"); print_words(viewport_candidate.cc_known_bits, 6);
    printf(",\"blend_offset\":%u,\"blend_address\":%u",
        viewport_candidate.blend_offset, viewport_candidate.blend_address);
    printf(",\"viewport_pointer_masks\":"); print_words(viewport_candidate.pointer_known_bits, 2);
    printf(",\"dynamic_offset\":%u", viewport_candidate.dynamic_offset);
    printf(",\"dynamic_base\":%u", viewport_candidate.dynamic_base);
    printf(",\"viewport_offset\":%u", viewport_candidate.viewport_offset);
    printf(",\"viewport_address\":%u", viewport_candidate.viewport_address);
    printf(",\"sample_pattern_words\":"); print_words(sample.pattern_words, 9);
    printf(",\"sample_pattern_masks\":"); print_words(sample.pattern_known_bits, 9);
    printf(",\"drawing_words\":"); print_words(drawing.words, 4);
    printf(",\"drawing_masks\":"); print_words(drawing.known_bits, 4);
    printf(",\"sbe_words\":"); print_words(sbe.words, 6);
    printf(",\"sbe_masks\":"); print_words(sbe.known_bits, 6);
    printf(",\"sbe_swiz_words\":"); print_words(sbe.swiz_words, 11);
    printf(",\"sbe_swiz_masks\":"); print_words(sbe.swiz_known_bits, 11);
    printf(",\"depth_words\":"); print_words(depth.words[0], 4);
    printf(",\"depth_masks\":"); print_words(depth.known_bits[0], 4);
    printf(",\"depth_bounds_words\":"); print_words(depth.words[1], 4);
    printf(",\"depth_bounds_masks\":"); print_words(depth.known_bits[1], 4);
    printf(",\"depth_buffer_words\":"); print_words(depth.buffer_words, 8);
    printf(",\"depth_buffer_masks\":"); print_words(depth.buffer_known_bits, 8);
    printf(",\"stencil_buffer_words\":"); print_words(depth.stencil_words, 8);
    printf(",\"stencil_buffer_masks\":"); print_words(depth.stencil_known_bits, 8);
    printf(",\"hiz_buffer_words\":"); print_words(depth.hiz_words, 5);
    printf(",\"hiz_buffer_masks\":"); print_words(depth.hiz_known_bits, 5);
    printf(",\"clear_params_words\":"); print_words(depth.clear_words, 3);
    printf(",\"clear_params_masks\":"); print_words(depth.clear_known_bits, 3);
    printf(",\"wm_words\":"); print_words(wm.words, 2);
    printf(",\"wm_masks\":"); print_words(wm.known_bits, 2);
    printf(",\"hz_op_words\":"); print_words(wm.hz_op_words, 5);
    printf(",\"hz_op_masks\":"); print_words(wm.hz_op_known_bits, 5);
    printf(",\"chromakey_words\":"); print_words(wm.chromakey_words, 2);
    printf(",\"chromakey_masks\":"); print_words(wm.chromakey_known_bits, 2);
    printf(",\"inactive_words\":"); print_words(inactive.words, I915_TKERNEL_3D_RCS_INACTIVE_DWORDS);
    printf(",\"inactive_masks\":"); print_words(inactive.known_bits, I915_TKERNEL_3D_RCS_INACTIVE_DWORDS);
    printf(",\"push_alloc_words\":"); print_words(inactive.push_alloc_words[0], 10);
    printf(",\"push_alloc_masks\":"); print_words(inactive.push_alloc_known_bits[0], 10);
    printf(",\"constant_words\":"); print_words(inactive.constant_words, 2);
    printf(",\"constant_masks\":"); print_words(inactive.constant_known_bits, 2);
    printf(",\"ps_blend_words\":"); print_words(wm.ps_blend_words, 2);
    printf(",\"ps_blend_masks\":"); print_words(wm.ps_blend_known_bits, 2);
    printf(",\"blend_state_words\":"); print_words(wm.blend_words, 3);
    printf(",\"blend_state_masks\":"); print_words(wm.blend_known_bits, 3);
    printf(",\"multisample_words\":"); print_words(sample.words[0], 2);
    printf(",\"multisample_masks\":"); print_words(sample.known_bits[0], 2);
    printf(",\"multisample_2x_words\":"); print_words(sample_msaa2.words[0], 2);
    printf(",\"multisample_2x_masks\":"); print_words(sample_msaa2.known_bits[0], 2);
    printf(",\"sample_mask_words\":"); print_words(sample.words[1], 2);
    printf(",\"sample_mask_masks\":"); print_words(sample.known_bits[1], 2);
    printf(",\"sample_mask_2x_words\":"); print_words(sample_msaa2.words[1], 2);
    printf(",\"sample_mask_2x_masks\":"); print_words(sample_msaa2.known_bits[1], 2);
    printf(",\"raster_words\":"); print_words(raster.words, 5);
    printf(",\"raster_masks\":"); print_words(raster.known_bits, 5);
    printf(",\"raster_2x_words\":"); print_words(raster_msaa2.words, 5);
    printf(",\"raster_2x_masks\":"); print_words(raster_msaa2.known_bits, 5);
    printf(",\"aa_line_words\":"); print_words(raster.aa_line_words, 3);
    printf(",\"aa_line_masks\":"); print_words(raster.aa_line_known_bits, 3);
    printf(",\"stipple_offset_words\":"); print_words(raster.stipple_offset_words, 2);
    printf(",\"stipple_offset_masks\":"); print_words(raster.stipple_offset_known_bits, 2);
    printf(",\"clip_words\":"); print_words(clip.words, 4);
    printf(",\"clip_masks\":"); print_words(clip.known_bits, 4);
    printf(",\"render_bundle_verified\":1");
    printf(",\"viewport_payload_state\":"); print_words(viewport_payload.words + 16, 16);
    printf(",\"viewport_payload_state_masks\":"); print_words(viewport_payload.known_bits + 16, 16);
    printf(",\"blend_payload_state\":"); print_words(viewport_payload.words + 32, 3);
    printf(",\"blend_payload_masks\":"); print_words(viewport_payload.known_bits + 32, 3);
    printf(",\"cc_payload_state\":"); print_words(viewport_payload.words + 64, 6);
    printf(",\"cc_payload_masks\":"); print_words(viewport_payload.known_bits + 64, 6);
    {
        static struct i915_gpu_engine_memory_plan memory;
        static struct i915_tkernel_3d_rcs_surface_fields surface;
        static struct i915_tkernel_3d_rcs_msaa2_layout msaa2_layout;
        static struct i915_tkernel_3d_rcs_msaa2_surface_fields msaa2_surfaces;
        static struct i915_tkernel_3d_rcs_msaa2_transition transition;
        static struct i915_tkernel_3d_rcs_sba_sync_candidate scratch;
        assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
        assert(i915_tkernel_3d_build_rcs_sba_sync_candidate(
            &memory, &i915_tkernel_3d_offline_metadata, &scratch) == 0);
        assert(i915_tkernel_3d_build_rcs_msaa2_transition(
            &memory, &i915_tkernel_3d_offline_metadata, &transition) == 0);
        assert(i915_tkernel_3d_verify_rcs_msaa2_transition(
            &memory, &i915_tkernel_3d_offline_metadata, &transition) == 0);
        assert(transition.words[0][2] == scratch.scratch_address + 128U);
        assert(transition.missing_dependencies == 0x3fU &&
            transition.execution_permitted == 0U);
        printf(",\"msaa2_transition_flush_words\":"); print_words(transition.words[0], 6);
        printf(",\"msaa2_transition_flush_masks\":"); print_words(transition.known_bits[0], 6);
        printf(",\"msaa2_transition_invalidate_words\":"); print_words(transition.words[1], 6);
        printf(",\"msaa2_transition_invalidate_masks\":"); print_words(transition.known_bits[1], 6);
        transition.words[0][1] ^= 1U << 14;
        assert(i915_tkernel_3d_verify_rcs_msaa2_transition(
            &memory, &i915_tkernel_3d_offline_metadata, &transition) == -1);
        transition.words[0][1] ^= 1U << 14;
        transition.words[1][1] ^= 1U << 10;
        assert(i915_tkernel_3d_verify_rcs_msaa2_transition(
            &memory, &i915_tkernel_3d_offline_metadata, &transition) == -1);
        assert(i915_tkernel_3d_build_rcs_msaa2_transition(
            NULL, &i915_tkernel_3d_offline_metadata, &transition) == -1);
        assert(i915_tkernel_3d_build_rcs_surface_fields(&memory, &surface) == 0);
        printf(",\"surface_words\":"); print_words(surface.words, 16);
        printf(",\"surface_masks\":"); print_words(surface.known_bits, 16);
        assert(i915_tkernel_3d_build_rcs_msaa2_layout(&memory, &msaa2_layout) == 0);
        assert(i915_tkernel_3d_build_rcs_msaa2_surface_fields(&memory,
            &msaa2_layout, &msaa2_surfaces) == 0);
        printf(",\"msaa2_layout\":[%u,%u,%u,%u,%u,%u,%u,%u]",
            msaa2_layout.source_offset, msaa2_layout.source_bytes,
            msaa2_layout.source_pitch, msaa2_layout.source_array_pitch_rows,
            msaa2_layout.source_qpitch, msaa2_layout.resolve_offset,
            msaa2_layout.resolve_bytes, msaa2_layout.resolve_pitch);
        printf(",\"msaa2_source_surface_words\":");
        print_words(msaa2_surfaces.source.words, 16);
        printf(",\"msaa2_source_surface_masks\":");
        print_words(msaa2_surfaces.source.known_bits, 16);
        printf(",\"msaa2_resolve_surface_words\":");
        print_words(msaa2_surfaces.resolve.words, 16);
        printf(",\"msaa2_resolve_surface_masks\":");
        print_words(msaa2_surfaces.resolve.known_bits, 16);
    }
    {
        static struct i915_tkernel_3d_rcs_urb_previous previous = {
            {1, 1, 1, 1}, {64, 0, 0, 0}, {64, 4, 4, 4}
        };
        static struct i915_tkernel_3d_rcs_urb_transition transition;
        static struct i915_tkernel_3d_rcs_batch_plan plan;
        uint32_t i;
        assert(i915_tkernel_3d_build_rcs_urb_transition(
            &i915_tkernel_3d_offline_metadata, &previous, &transition) == 0);
        assert(tk3d_rcs_batch_plan(&i915_tkernel_3d_offline_metadata,
            &previous, &transition, &plan, NULL) == 0);
        printf(",\"batch_dword_count\":%u", plan.dword_count);
        printf(",\"vertex_batch_spans\":[");
        for (i = 16; i <= 18; i++) {
            const struct i915_tkernel_3d_rcs_batch_span *span = &plan.spans[i];
            if (i != 16) printf(",");
            printf("[%u,%u,%u]", span->first_dword, span->dword_count,
                span->destination_dword);
        }
        printf("]");
    }
    printf("}\n");
    return 0;
}
'''
    if msaa_metadata_header:
        msaa_checks = r'''
static void check_msaa2_shader_fields(void) {
    static struct i915_tkernel_3d_rcs_msaa2_shader_metadata metadata;
    static struct i915_tkernel_3d_rcs_shader_fields fields, saved;
    static struct i915_gpu_engine_memory_plan memory;
    static struct i915_tkernel_3d_rcs_msaa2_shader_layout layout;
    static struct i915_tkernel_3d_rcs_shader_fragment fragment;
    static struct i915_tkernel_3d_rcs_msaa2_binding_fields binding;
    static struct i915_tkernel_3d_rcs_msaa2_layout surface_layout;
    static struct i915_gpu_engine_ppgtt_request request;
    static struct i915_tkernel_3d_rcs_msaa2_shader_binaries binaries;
    static struct i915_tkernel_3d_rcs_graphics_payload payload;
    static struct i915_tkernel_3d_rcs_viewport_payload viewport;
    static struct i915_tkernel_3d_rcs_drawing_fields drawing;
    static struct i915_tkernel_3d_rcs_sba_sync_candidate sync;
    static struct i915_tkernel_3d_rcs_context_lri lri;
    static struct i915_tkernel_3d_rcs_startup_fragment startup;
    static struct i915_tkernel_3d_rcs_dynamic_pointer_fragment dynamic;
    static struct i915_tkernel_3d_rcs_raster_fields raster;
    static struct i915_tkernel_3d_rcs_sample_fields sample;
    static struct i915_tkernel_3d_rcs_wm_fields wm;
    static struct i915_tkernel_3d_rcs_context_init_fragment context;
    metadata = tk3d_msaa2_resolve_metadata;
    assert(sizeof(tk3d_msaa2_resolve_vs) == 80);
    assert(sizeof(tk3d_msaa2_resolve_ps) == 992);
    assert(i915_tkernel_3d_build_rcs_msaa2_shader_fields(&metadata, &fields) == 0);
    assert(i915_tkernel_3d_verify_rcs_msaa2_shader_fields(&metadata, &fields) == 0);
    assert(i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &memory) == 0);
    assert(i915_tkernel_3d_build_rcs_msaa2_shader_layout(
        &memory, &i915_tkernel_3d_offline_metadata, &metadata, &layout) == 0);
    assert(i915_tkernel_3d_verify_rcs_msaa2_shader_layout(
        &memory, &i915_tkernel_3d_offline_metadata, &metadata, &layout) == 0);
    assert(i915_tkernel_3d_build_rcs_msaa2_shader_fragment(
        &memory, &i915_tkernel_3d_offline_metadata, &metadata,
        &layout, &fields, &fragment) == 0);
    assert(i915_tkernel_3d_verify_rcs_msaa2_shader_fragment(
        &memory, &i915_tkernel_3d_offline_metadata, &metadata,
        &layout, &fields, &fragment) == 0);
    assert(i915_tkernel_3d_build_rcs_msaa2_binding_fields(
        &memory, &i915_tkernel_3d_offline_metadata, &metadata, &binding) == 0);
    assert(i915_tkernel_3d_verify_rcs_msaa2_binding_fields(
        &memory, &i915_tkernel_3d_offline_metadata, &metadata, &binding) == 0);
    assert(i915_tkernel_3d_build_rcs_msaa2_layout(
        &memory, &surface_layout) == 0);
    assert(i915_tkernel_3d_build_rcs_msaa2_ppgtt_request(
        9U, &memory, &i915_tkernel_3d_offline_metadata,
        &surface_layout, &request) == 0);
    binaries.render_vs = payload_vs;
    binaries.render_ps = payload_ps;
    binaries.resolve_vs = (const unsigned char *)tk3d_msaa2_resolve_vs;
    binaries.resolve_ps = (const unsigned char *)tk3d_msaa2_resolve_ps;
    binaries.render_vs_bytes = sizeof(payload_vs);
    binaries.render_ps_bytes = sizeof(payload_ps);
    binaries.resolve_vs_bytes = sizeof(tk3d_msaa2_resolve_vs);
    binaries.resolve_ps_bytes = sizeof(tk3d_msaa2_resolve_ps);
    assert(i915_tkernel_3d_build_rcs_msaa2_graphics_payload(
        9U, &memory, &i915_tkernel_3d_offline_metadata, &metadata,
        &surface_layout, &request, &binaries, &payload) == 0);
    assert(i915_tkernel_3d_verify_rcs_msaa2_graphics_payload(
        9U, &memory, &i915_tkernel_3d_offline_metadata, &metadata,
        &surface_layout, &request, &binaries, &payload) == 0);
    assert(i915_tkernel_3d_build_rcs_msaa2_viewport_ppgtt_request(
        9U, &memory, &i915_tkernel_3d_offline_metadata,
        &surface_layout, &request) == 0);
    assert(i915_tkernel_3d_build_rcs_msaa2_viewport_payload(
        9U, &memory, &i915_tkernel_3d_offline_metadata,
        &surface_layout, &request, &viewport) == 0);
    assert(i915_tkernel_3d_verify_rcs_msaa2_viewport_payload(
        9U, &memory, &i915_tkernel_3d_offline_metadata,
        &surface_layout, &request, &viewport) == 0);
    assert(viewport.words[16] == 0x43800000U &&
           viewport.words[17] == 0x43800000U &&
           viewport.words[19] == 0x43800000U &&
           viewport.words[20] == 0x43800000U &&
           viewport.words[29] == 0x43FF8000U &&
           viewport.words[31] == 0x43FF8000U);
    viewport.words[16] = 0x42000000U;
    assert(i915_tkernel_3d_verify_rcs_msaa2_viewport_payload(
        9U, &memory, &i915_tkernel_3d_offline_metadata,
        &surface_layout, &request, &viewport) == -1);
    viewport.words[16] = 0x43800000U;
    assert(i915_tkernel_3d_verify_rcs_viewport_candidate(
        &memory, &i915_tkernel_3d_offline_metadata, &viewport.candidate) == -1);
    assert(i915_tkernel_3d_build_rcs_msaa2_drawing_fields(
        &i915_tkernel_3d_offline_metadata, &drawing) == 0);
    assert(drawing.words[2] == 0x01ff01ffU);
    assert(i915_tkernel_3d_verify_rcs_msaa2_drawing_fields(
        &i915_tkernel_3d_offline_metadata, &drawing) == 0);
    assert(i915_tkernel_3d_verify_rcs_drawing_fields(
        &i915_tkernel_3d_offline_metadata, &drawing) == -1);
    assert(i915_tkernel_3d_build_rcs_msaa2_raster_fields(
        &i915_tkernel_3d_offline_metadata, &raster) == 0);
    assert(i915_tkernel_3d_build_rcs_msaa2_sample_fields(
        &i915_tkernel_3d_offline_metadata, &sample) == 0);
    assert(i915_tkernel_3d_build_rcs_wm_fields(
        &i915_tkernel_3d_offline_metadata, &wm) == 0);
    assert(i915_tkernel_3d_build_rcs_msaa2_context_init_fragment(
        &i915_tkernel_3d_offline_metadata, &drawing, &raster, &wm, &sample,
        &context) == 0);
    assert(context.words[2] == 0x01ff01ffU &&
        context.words[4] == sample.pattern_words[0]);
    assert(i915_tkernel_3d_verify_rcs_msaa2_context_init_fragment(
        &i915_tkernel_3d_offline_metadata, &drawing, &raster, &wm, &sample,
        &context) == 0);
    sample.words[1][1] = 1U;
    assert(i915_tkernel_3d_verify_rcs_msaa2_context_init_fragment(
        &i915_tkernel_3d_offline_metadata, &drawing, &raster, &wm, &sample,
        &context) == -1);
    sample.words[1][1] = 3U;
    raster.words[1] &= ~(1U << 12);
    assert(i915_tkernel_3d_verify_rcs_msaa2_context_init_fragment(
        &i915_tkernel_3d_offline_metadata, &drawing, &raster, &wm, &sample,
        &context) == -1);
    raster.words[1] |= 1U << 12;
    assert(i915_tkernel_3d_build_rcs_sba_sync_candidate(
        &memory, &i915_tkernel_3d_offline_metadata, &sync) == 0);
    assert(i915_tkernel_3d_build_rcs_context_lri(
        &memory, &i915_tkernel_3d_offline_metadata, &lri) == 0);
    assert(i915_tkernel_3d_build_rcs_msaa2_startup_fragment(
        &memory, &i915_tkernel_3d_offline_metadata, &viewport.candidate,
        &sync, &lri, &startup) == 0);
    assert(i915_tkernel_3d_verify_rcs_msaa2_startup_fragment(
        &memory, &i915_tkernel_3d_offline_metadata, &viewport.candidate,
        &sync, &lri, &startup) == 0);
    assert(i915_tkernel_3d_verify_rcs_startup_fragment(
        &memory, &i915_tkernel_3d_offline_metadata, &viewport.candidate,
        &sync, &lri, &startup) == -1);
    assert(i915_tkernel_3d_build_rcs_msaa2_dynamic_pointer_fragment(
        &memory, &i915_tkernel_3d_offline_metadata, &viewport.candidate,
        &dynamic) == 0);
    assert(i915_tkernel_3d_verify_rcs_msaa2_dynamic_pointer_fragment(
        &memory, &i915_tkernel_3d_offline_metadata, &viewport.candidate,
        &dynamic) == 0);
    assert(i915_tkernel_3d_verify_rcs_dynamic_pointer_fragment(
        &memory, &i915_tkernel_3d_offline_metadata, &viewport.candidate,
        &dynamic) == -1);
    assert(dynamic.words[1] == 64U && startup.words[22] ==
        viewport.candidate.base.words[6]);
    dynamic.words[1] ^= 64U;
    assert(i915_tkernel_3d_verify_rcs_msaa2_dynamic_pointer_fragment(
        &memory, &i915_tkernel_3d_offline_metadata, &viewport.candidate,
        &dynamic) == -1);
    assert(i915_tkernel_3d_build_rcs_msaa2_viewport_graphics_payload(
        9U, &memory, &i915_tkernel_3d_offline_metadata, &metadata,
        &surface_layout, &request, &binaries, &payload) == 0);
    assert(i915_tkernel_3d_verify_rcs_msaa2_viewport_graphics_payload(
        9U, &memory, &i915_tkernel_3d_offline_metadata, &metadata,
        &surface_layout, &request, &binaries, &payload) == 0);
    assert(i915_tkernel_3d_verify_rcs_msaa2_graphics_payload(
        9U, &memory, &i915_tkernel_3d_offline_metadata, &metadata,
        &surface_layout, &request, &binaries, &payload) == -1);
    assert(fields.ps_words[3] == 0x00080000U);
    assert(fields.ps_words[7] == 0x00040006U);
    assert(fields.ps_extra_words[1] == 0x81800000U);
    assert(fields.ps_slot_simd[0] == 8U && fields.ps_slot_offsets[0] == 0U);
    assert(fields.ps_slot_simd[1] == 0U && fields.ps_slot_offsets[1] == 0U);
    assert(fields.ps_slot_simd[2] == 16U && fields.ps_slot_offsets[2] == 384U);
    assert(fields.missing_dependencies == 0x3fU && !fields.execution_permitted);
    assert(layout.instruction_base == 0x0261D000U);
    assert(layout.surface_base == 0x0261E000U);
    assert(layout.binding_pool_base == 0x0261F000U);
    assert(layout.vs_ksp == 256U);
    assert(layout.ps_ksp[0] == 384U && layout.ps_ksp[1] == 0U &&
           layout.ps_ksp[2] == 768U && layout.ps_slot_mask == 5U);
    assert(layout.render_target_binding_entry == 64U &&
           layout.source_binding_entry == 128U);
    assert(layout.binding_table_offset == 256U &&
           layout.render_binding_table_offset == 512U &&
           layout.render_binding_table_pointer_field == 64U);
    layout.render_binding_table_offset = layout.binding_table_offset;
    assert(i915_tkernel_3d_verify_rcs_msaa2_shader_layout(
        &memory, &i915_tkernel_3d_offline_metadata, &metadata, &layout) == -1);
    layout.render_binding_table_offset = 512U;
    assert(layout.missing_dependencies == 0x3fU && !layout.execution_permitted);
    assert(fragment.words[10] == 384U && fragment.words[17] == 0U &&
           fragment.words[19] == 768U);
    assert(fragment.missing_dependencies == 0x3fU &&
           !fragment.execution_permitted);
    assert(binding.ps_pointer_words[1] == 32U);
    assert(binding.table_entries[0] == 64U && binding.table_entries[1] == 128U);
    assert(binding.render_ps_pointer_words[0] == binding.ps_pointer_words[0] &&
           binding.render_ps_pointer_words[1] == 64U &&
           binding.render_table_entry == 128U);
    binding.render_ps_pointer_words[1] = binding.ps_pointer_words[1];
    assert(i915_tkernel_3d_verify_rcs_msaa2_binding_fields(
        &memory, &i915_tkernel_3d_offline_metadata, &metadata, &binding) == -1);
    binding.render_ps_pointer_words[1] = 64U;
    assert(binding.missing_dependencies == 0x3fU &&
           !binding.execution_permitted);
    assert(payload.words[0][0] == 0x03020100U);
    assert(payload.words[0][64] == tk3d_msaa2_resolve_vs[0]);
    assert(payload.words[0][96] == tk3d_msaa2_resolve_ps[0]);
    assert(payload.words[2][64] == 64U && payload.words[2][65] == 128U);
    assert(payload.words[2][128] == 128U);
    assert(payload.words[1][32 + 8] == surface_layout.source_address);
    payload.words[2][128] = 64U;
    assert(i915_tkernel_3d_verify_rcs_msaa2_viewport_graphics_payload(
        9U, &memory, &i915_tkernel_3d_offline_metadata, &metadata,
        &surface_layout, &request, &binaries, &payload) == -1);
    payload.words[2][128] = 128U;
    assert(payload.missing_dependencies == 0x3fU &&
           !payload.execution_permitted);
    saved = fields;
    metadata.binding_table_entry_count = 1U;
    assert(i915_tkernel_3d_build_rcs_msaa2_shader_fields(&metadata, &fields) == -1);
    assert(!memcmp(&fields, &saved, sizeof(fields)));
    assert(i915_tkernel_3d_verify_rcs_msaa2_shader_fields(&metadata, &saved) == -1);
}
'''
        checks = checks.replace("    check_binding_fragment();",
                                "    check_msaa2_shader_fields();\n"
                                "    check_binding_fragment();")
        checks = checks.replace("static struct i915_tkernel_3d_rcs_viewport_payload",
                                msaa_checks +
                                "\nstatic struct i915_tkernel_3d_rcs_viewport_payload",
                                1)
    cfile, binary = directory / "state-test.c", directory / "state-test"
    cfile.write_text(harness + header + overlap + gates + planner +
                     render_target + context_pool_source + completion_source + layout_source + mocs +
                     binding_source + base_source + sync_source + sync_candidate_source +
                     data_offset + graphics_request + surface_source + ppgtt_source +
                     payload_source + shader + checks)
    command = ["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
               "-Wframe-larger-than=1024", "-I", str(ROOT)]
    if msaa_metadata_header:
        command.extend(["-I", str(Path(msaa_metadata_header).parent)])
    subprocess.run(
        command + [str(cfile), "-o", str(binary)],
        check=True)
    result = subprocess.run([str(binary)], check=True, stdout=subprocess.PIPE, text=True)
    return json.loads(result.stdout)


class ShaderStateFields(unittest.TestCase):
    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for pinned XML comparison")
    def test_binding_fields_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        xml = mesa / "src/intel/genxml"
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        profiles = [
            ("pipeline_select", "gen9.xml", "instruction", "PIPELINE_SELECT",
             {"Pipeline Selection": 0, "Media Sampler DOP Clock Gate Enable": 1,
              "Mask Bits": 0x13}),
            ("pipeline_flush", "gen12.xml", "instruction", "PIPE_CONTROL",
             {"HDC Pipeline Flush Enable": 1, "L3 Read Only Cache Invalidation Enable": 0,
              "Depth Cache Flush Enable": 0, "Stall At Pixel Scoreboard": 0,
              "State Cache Invalidation Enable": 0, "Constant Cache Invalidation Enable": 0,
              "VF Cache Invalidation Enable": 0, "DC Flush Enable": 0,
              "Texture Cache Invalidation Enable": 0, "Instruction Cache Invalidate Enable": 0,
              "Render Target Cache Flush Enable": 0, "Depth Stall Enable": 0,
              "Post Sync Operation": 0, "Command Streamer Stall Enable": 1,
              "Store Data Index": 0, "LRI Post Sync Operation": 0,
              "Destination Address Type": 0, "Tile Cache Flush Enable": 0,
              "Address": 0, "Immediate Data": 0}),
            ("rt_change", "gen12.xml", "instruction", "PIPE_CONTROL",
             {"HDC Pipeline Flush Enable": 0, "L3 Read Only Cache Invalidation Enable": 0,
              "Depth Cache Flush Enable": 0, "Stall At Pixel Scoreboard": 1,
              "State Cache Invalidation Enable": 0, "Constant Cache Invalidation Enable": 0,
              "VF Cache Invalidation Enable": 0, "DC Flush Enable": 0,
              "Texture Cache Invalidation Enable": 0, "Instruction Cache Invalidate Enable": 0,
              "Render Target Cache Flush Enable": 1, "Depth Stall Enable": 0,
              "Post Sync Operation": 0, "Command Streamer Stall Enable": 0,
              "Store Data Index": 0, "LRI Post Sync Operation": 0,
              "Destination Address Type": 0, "Tile Cache Flush Enable": 0,
              "Address": 0, "Immediate Data": 0}),
            ("viewport_pointer", "gen7.xml", "instruction",
             "3DSTATE_VIEWPORT_STATE_POINTERS_SF_CLIP", {"SF Clip Viewport Pointer": 64}),
            ("sf", "gen12.xml", "instruction", "3DSTATE_SF",
             {"Viewport Transform Enable": 1, "Deref Block Size": 1}),
            ("sgvs", "gen8.xml", "instruction", "3DSTATE_VF_SGVS",
             {"VertexID Element Offset": 0, "VertexID Component Number": 0,
              "VertexID Enable": 0, "InstanceID Element Offset": 0,
              "InstanceID Component Number": 0, "InstanceID Enable": 0}),
            ("sgvs2", "gen11.xml", "instruction", "3DSTATE_VF_SGVS_2",
             {"XP0 Element Offset": 0, "XP0 Source Select": 0,
              "XP0 Component Number": 0, "XP0 Enable": 0,
              "XP1 Element Offset": 0, "XP1 Source Select": 0,
              "XP1 Component Number": 0, "XP1 Enable": 0,
              "XP2 Element Offset": 0, "XP2 Component Number": 0, "XP2 Enable": 0}),
            ("topology", "gen8.xml", "instruction", "3DSTATE_VF_TOPOLOGY",
             {"Primitive Topology Type": 4}),
            ("vf", "gen11.xml", "instruction", "3DSTATE_VF",
             {"Indexed Draw Cut Index Enable": 0, "Component Packing Enable": 0,
              "Sequential Draw Cut Index Enable": 0, "VertexID Offset Enable": 0,
              "Cut Index": 0}),
            ("vertex_payload_buffer", "gen12.xml", "struct", "VERTEX_BUFFER_STATE",
             {"Buffer Pitch": 16, "Null Vertex Buffer": 0, "Address Modify Enable": 1,
              "MOCS": 6, "L3 Bypass Disable": 1, "Vertex Buffer Index": 0,
              "Buffer Starting Address": 0x0201b040, "Buffer Size": 48}),
            ("vertex_buffer", "gen12.xml", "struct", "VERTEX_BUFFER_STATE",
             {"Buffer Pitch": 16, "Null Vertex Buffer": 0, "Address Modify Enable": 1,
              "MOCS": 6, "L3 Bypass Disable": 1, "Vertex Buffer Index": 0,
              "Buffer Size": 48}),
            ("vertex_element", "gen6.xml", "struct", "VERTEX_ELEMENT_STATE",
             {"Source Element Offset": 0, "Edge Flag Enable": 0,
              "Source Element Format": 0, "Valid": 1, "Vertex Buffer Index": 0,
              "Component 0 Control": 1, "Component 1 Control": 1,
              "Component 2 Control": 1, "Component 3 Control": 1}),
            ("instancing", "gen8.xml", "instruction", "3DSTATE_VF_INSTANCING",
             {"Vertex Element Index": 0, "Instancing Enable": 0, "Instance Data Step Rate": 0}),
            ("pool", "gen8.xml", "instruction", "3DSTATE_BINDING_TABLE_POOL_ALLOC",
             {"MOCS": 6, "Binding Table Pool Enable": 1,
              "Binding Table Pool Base Address": 0x0261f000,
              "Binding Table Pool Buffer Size": 1}),
            ("pointer", "gen7.xml", "instruction", "3DSTATE_BINDING_TABLE_POINTERS_PS",
             {"Pointer to PS Binding Table": 32}),
            ("table", "gen8.xml", "struct", "BINDING_TABLE_STATE",
             {"Surface State Pointer": 64}),
            ("base", "gen11.xml", "instruction", "STATE_BASE_ADDRESS",
             {"Surface State Base Address Modify Enable": 1,
              "Surface State MOCS": 6, "Surface State Base Address": 0x0261e000,
              "Instruction Base Address Modify Enable": 1,
              "Instruction MOCS": 6, "Instruction Base Address": 0x0261d000,
              "General State MOCS": 6, "Stateless Data Port Access MOCS": 6,
              "Dynamic State MOCS": 6, "Indirect Object MOCS": 6,
              "Bindless Surface State MOCS": 6, "Bindless Sampler State MOCS": 6,
              "Bindless Sampler State Base Address Modify Enable": 1,
              "Bindless Sampler State Base Address": 0,
              "Bindless Sampler State Buffer Size": 0,
              "Instruction Buffer size Modify Enable": 1, "Instruction Buffer Size": 1}),
            ("mode", "gen11.xml", "register", "GT_MODE",
             {"Binding Table Alignment": 1, "Binding Table Alignment Mask": 1}),
            ("sync_before", "gen12.xml", "instruction", "PIPE_CONTROL",
             {"HDC Pipeline Flush Enable": 0, "Depth Cache Flush Enable": 1,
              "DC Flush Enable": 1, "Render Target Cache Flush Enable": 1,
              "Depth Stall Enable": 1, "Post Sync Operation": 1,
              "Command Streamer Stall Enable": 1, "Store Data Index": 0,
              "LRI Post Sync Operation": 0, "Immediate Data": 0,
              "State Cache Invalidation Enable": 0, "Constant Cache Invalidation Enable": 0,
              "Texture Cache Invalidation Enable": 0, "Instruction Cache Invalidate Enable": 0}),
            ("sync_after", "gen12.xml", "instruction", "PIPE_CONTROL",
             {"HDC Pipeline Flush Enable": 1, "Depth Cache Flush Enable": 0,
              "DC Flush Enable": 0, "Render Target Cache Flush Enable": 0,
              "Depth Stall Enable": 0, "Post Sync Operation": 1,
              "Command Streamer Stall Enable": 1, "Store Data Index": 0,
              "LRI Post Sync Operation": 0, "Immediate Data": 0,
              "State Cache Invalidation Enable": 1, "Constant Cache Invalidation Enable": 0,
              "Texture Cache Invalidation Enable": 1, "Instruction Cache Invalidate Enable": 0}),
        ]
        profiles += [
            ("viewport_base", filename, tag, name,
             dict(values, **{"Dynamic State Base Address Modify Enable": 1,
                             "Dynamic State Base Address": 0x02621000,
                             "Dynamic State Buffer Size Modify Enable": 1,
                             "Dynamic State Buffer Size": 1}))
            for prefix, filename, tag, name, values in profiles if prefix == "base"
        ]
        profiles += [
            (f"urb{index}", "gen8.xml", "instruction", f"3DSTATE_URB_{stage}",
             {f"{stage} Number of URB Entries": 64 if index == 0 else 0,
              f"{stage} URB Entry Allocation Size": 0, f"{stage} URB Starting Address": 4})
            for index, stage in enumerate(("VS", "HS", "DS", "GS"))
        ]
        profiles += [
            (f"urb_temp{index}", "gen8.xml", "instruction", f"3DSTATE_URB_{stage}",
             {f"{stage} Number of URB Entries": 256 if index == 0 else 0,
              f"{stage} URB Entry Allocation Size": 1 if index == 2 else 0,
              f"{stage} URB Starting Address": 8 if index == 2 else 4})
            for index, stage in enumerate(("VS", "HS", "DS", "GS"))
        ]
        flush_definition = ET.parse(xml / "gen12.xml").getroot().find(
            "instruction[@name='PIPE_CONTROL']")
        profiles.append(("urb_flush", "gen12.xml", "instruction", "PIPE_CONTROL",
                         {field.attrib["name"]: 1 if field.attrib["name"] ==
                          "HDC Pipeline Flush Enable" else 0
                          for field in flush_definition.findall("field")
                          if "default" not in field.attrib}))
        profiles += [
            (prefix.replace("sync_", "candidate_"), filename, tag, name,
             dict(values, **{"Address": address, "Destination Address Type": 0}))
            for prefix, filename, tag, name, values in profiles
            if prefix.startswith("sync_")
            for address in [0x02620000 if prefix == "sync_before" else 0x02620040]
        ]
        for prefix, filename, tag, name, values in profiles:
            # Resolve the actual imports and exclusions rather than assuming
            # that an older generation's definition remains applicable.
            def inherited(filename):
                root = ET.parse(xml / filename).getroot()
                direct = root.find(f"{tag}[@name='{name}']")
                if direct is not None:
                    return filename, direct
                for imported in root.findall("import"):
                    if imported.find(f"exclude[@name='{name}']") is None:
                        result = inherited(imported.attrib["name"])
                        if result is not None:
                            return result
                return None

            origin, definition = inherited("gen12.xml")
            self.assertEqual(origin, filename)
            if prefix == "base":
                required = definition.findall("field[@nonzero='true']")
                self.assertEqual(len(required), 8)
                for field in required:
                    self.assertGreater(values[field.attrib["name"]], 0)
            if tag == "register":
                self.assertEqual(actual["mode_register"], int(definition.attrib["num"], 0))
                alignment = definition.find("field[@name='Binding Table Alignment']")
                mode = alignment.find("value[@name='BTP_18_8']")
                self.assertEqual(values["Binding Table Alignment"], int(mode.attrib["value"]))
            if name == "PIPE_CONTROL" and prefix not in ("urb_flush", "rt_change", "pipeline_flush"):
                operation = definition.find("field[@name='Post Sync Operation']")
                write = operation.find("value[@name='Write Immediate Data']")
                self.assertEqual(values["Post Sync Operation"], int(write.attrib["value"]))
                if prefix.startswith("candidate_"):
                    address_type = definition.find("field[@name='Destination Address Type']")
                    ppgtt = address_type.find("value[@name='PPGTT']")
                    self.assertEqual(values["Destination Address Type"], int(ppgtt.attrib["value"]))
                    immediate = definition.find("field[@name='Immediate Data']")
                    self.assertEqual(int(immediate.attrib["end"]) -
                                     int(immediate.attrib["start"]) + 1, 64)
            packed, mask = 0, 0
            for field in definition.findall("field"):
                field_name = field.attrib["name"]
                if field_name not in values and "default" not in field.attrib:
                    continue
                start, end = int(field.attrib["start"]), int(field.attrib["end"])
                width = end - start + 1
                mask |= ((1 << width) - 1) << start
                value = values.get(field_name, int(field.attrib.get("default", "0")))
                if field.attrib["type"] in ("address", "offset"):
                    shift = start % 32
                    self.assertEqual(value % (1 << shift), 0)
                    value >>= shift
                self.assertLess(value, 1 << width)
                packed |= value << start
            length = int(definition.attrib["length"])
            self.assertEqual(actual[f"{prefix}_words"],
                             [(packed >> (32 * i)) & 0xffffffff for i in range(length)])
            self.assertEqual(actual[f"{prefix}_masks"],
                             [(mask >> (32 * i)) & 0xffffffff for i in range(length)])

    def test_target_builder_verifier(self):
        with tempfile.TemporaryDirectory() as directory:
            data = run_state_test(Path(directory))
        for suffix in ("words", "masks"):
            self.assertEqual(data.pop(f"pixel_depth_{suffix}"),
                             data[f"pixel_fragment_{suffix}"] + data[f"depth_test_fragment_{suffix}"])
        for suffix in ("words", "masks"):
            stages = data[f"inactive_{suffix}"]
            self.assertEqual(data.pop(f"inactive_transition_{suffix}"),
                             stages[:34] + data[f"preempt_enable_{suffix}"] + stages[34:])
        self.assertEqual(data.pop("preempt_enable_words"),
                         [0x11000001, 0x2580, 0x04000000,
                          0x7a000004, 0x00100000, 0, 0, 0, 0] + [0] * 250)
        self.assertEqual(data.pop("preempt_enable_masks"),
                         [0xff880fff, 0x007ffffc, 0x04000400,
                          0xffff06ff, 0x11b0fc3f, 0xfffffffc, 0xffff,
                          0xffffffff, 0xffffffff] + [0xffffffff] * 250)
        for suffix in ("words", "masks"):
            context = data[f"context_draw_fragment_{suffix}"]
            samples = data[f"sample_fragment_{suffix}"]
            self.assertEqual(data.pop(f"context_init_fragment_{suffix}"),
                             context[:4] + samples[:9] + context[4:])
        for suffix in ("words", "masks"):
            self.assertEqual(data.pop(f"inactive_fragment_{suffix}"), data[f"inactive_{suffix}"])
        for suffix in ("words", "masks"):
            self.assertEqual(data.pop(f"context_draw_fragment_{suffix}"),
                             data[f"drawing_{suffix}"] + data[f"aa_line_{suffix}"] +
                             data[f"chromakey_{suffix}"] + data[f"hz_op_{suffix}"] +
                             data[f"stipple_offset_{suffix}"])
        for suffix in ("words", "masks"):
            self.assertEqual(data.pop(f"depth_test_fragment_{suffix}"),
                             data[f"depth_{suffix}"] + data[f"depth_bounds_{suffix}"])
        self.assertEqual(data.pop("dynamic_pointer_fragment_words"),
                         data["viewport_pointer_words"] + data["blend_pointer_words"] +
                         data["cc_pointer_words"])
        self.assertEqual(data.pop("dynamic_pointer_fragment_masks"),
                         [0xffff00ff, 0xffffffc0, 0xffff00ff, 0xffffffc1,
                          0xffff00ff, 0xffffffc1])
        for suffix in ("words", "masks"):
            self.assertEqual(data.pop(f"pixel_fragment_{suffix}"),
                             data[f"wm_{suffix}"] + data[f"sbe_{suffix}"] +
                             data[f"sbe_swiz_{suffix}"] + data[f"ps_blend_{suffix}"])
        for suffix in ("words", "masks"):
            self.assertEqual(data.pop(f"sample_fragment_{suffix}"),
                             data[f"sample_pattern_{suffix}"] + data[f"multisample_{suffix}"] +
                             data[f"sample_mask_{suffix}"])
        for suffix in ("words", "masks"):
            self.assertEqual(data.pop(f"depth_surface_fragment_{suffix}"),
                             data[f"depth_buffer_{suffix}"] + data[f"stencil_buffer_{suffix}"] +
                             data[f"hiz_buffer_{suffix}"] + data[f"clear_params_{suffix}"])
        for suffix in ("words", "masks"):
            self.assertEqual(data.pop(f"raster_fragment_{suffix}"),
                             data[f"clip_{suffix}"] + data[f"raster_{suffix}"] + data[f"sf_{suffix}"])
        for branch in range(2):
            for suffix in ("words", "masks"):
                next_urb = sum((data[f"urb{stage}_{suffix}"] for stage in range(4)), [])
                temporary = sum((data[f"urb_temp{stage}_{suffix}"] for stage in range(4)), [])
                expected = (temporary + data[f"urb_flush_{suffix}"] + next_urb
                            if branch else next_urb + [0] * 14)
                self.assertEqual(data.pop(f"urb_fragment{branch}_{suffix}"), expected)
            self.assertEqual(data.pop(f"urb_fragment{branch}_count"), 22 if branch else 8)
            self.assertEqual(data.pop(f"urb_fragment{branch}_bytes"), 49152 if branch else 40960)
        expected_shader = data["vs_words"] + data["ps_words"] + data["ps_extra_words"]
        expected_shader_masks = data["vs_masks"] + data["ps_masks"] + data["ps_extra_masks"]
        for offset, value in ((1, 0), (10, 128), (17, 0), (19, 192)):
            expected_shader[offset] = value
            expected_shader_masks[offset:offset+2] = [0xffffffc0, 0xffffffff]
        self.assertEqual(data.pop("shader_fragment_words"), expected_shader)
        self.assertEqual(data.pop("shader_fragment_masks"), expected_shader_masks)
        for suffix in ("words", "masks"):
            self.assertEqual(data.pop(f"vertex_fragment_{suffix}"),
                             [0x78080003 if suffix == "words" else 0xffff00ff] +
                             data[f"vertex_payload_buffer_{suffix}"] +
                             [0x78090001 if suffix == "words" else 0xffff00ff] +
                             data[f"vertex_element_{suffix}"] + data[f"instancing_{suffix}"] +
                             data[f"sgvs_{suffix}"] + data[f"sgvs2_{suffix}"] +
                             data[f"topology_{suffix}"] + data[f"vf_{suffix}"])
        for suffix in ("words", "masks"):
            self.assertEqual(data.pop(f"binding_fragment_{suffix}"),
                             ([0x7a000004, 0x100000, 0, 0, 0, 0] if suffix == "words"
                              else data["rt_change_masks"]) +
                             data[f"pool_{suffix}"] +
                             data[f"push_alloc_{suffix}"] +
                             data[f"constant_{suffix}"] +
                             data[f"pointer_{suffix}"] + data[f"rt_change_{suffix}"])
        self.assertEqual(data.pop("finish_words"), data["primitive_words"] +
                         [0x7a000004, 0x00100202, 0, 0, 0, 0] +
                         [0x7a000004, 0x10105000, 0x0431c000, 0, 5, 0] + [0x05000000])
        self.assertEqual(data.pop("finish_masks"), data["primitive_masks"] +
                         [0xffff06ff, 0x11b0fe3f, 0xfffffffc, 0xffff, 0xffffffff, 0xffffffff] +
                         [0xffff06ff, 0x11b0fc3d, 0xfffffffc, 0xffff, 0xffffffff, 0xffffffff] +
                         [0xff800001])
        for suffix in ("words", "masks"):
            self.assertEqual(data.pop(f"startup_{suffix}"),
                             data[f"pipeline_flush_{suffix}"] +
                             data[f"pipeline_select_{suffix}"] +
                             data[f"context_lri_{suffix}"][:3] +
                             data[f"candidate_before_{suffix}"] +
                             data[f"viewport_base_{suffix}"] +
                             data[f"candidate_after_{suffix}"] +
                             data[f"context_lri_{suffix}"][3:])
        self.assertEqual(data.pop("batch_dword_count"), 559)
        self.assertEqual(data.pop("vertex_batch_spans"),
                         [[16, 2, 519], [0, 16, 521], [18, 2, 537]])
        self.assertEqual(data, {
            "vs_words": [0x78100007, 0, 0, 0, 0, 0, 0x00200800, 0x88400405, 0],
            "vs_masks": [0xffff00ff, 0, 0, 0x3bfc0000, 0xfffffc0f, 0xffffffff, 0x01f1fbf0,
                         0xffc00405, 0],
            "ps_words": [0x7820000a, 0, 0, 0x40000, 0, 0, 0x1f800003,
                         0x00020002, 0, 0, 0, 0],
            "ps_masks": [0xffff00ff, 0, 0, 0x3bfc0000, 0xfffffc0f, 0xffffffff, 0xff8003e7,
                         0x007f7f7f, 0, 0, 0, 0],
            "ps_extra_words": [0x784f0000, 0x80000000],
            "ps_extra_masks": [0xffff00ff, 0xbdbc0168],
            "ps_slot_simd": [8, 0, 16], "ps_slot_offsets": [0, 0, 64],
            "pool_words": [0x79190002, 0x0261f806, 0, 0x1000],
            "pool_masks": [0xffff00ff, 0xfffff87f, 0xffffffff, 0xfffff000],
            "pointer_words": [0x782a0000, 32],
            "pointer_masks": [0xffff00ff, 0xffe0],
            "pipeline_select_words": [0x69041310],
            "context_registers": [0xb134, 0x20d8, 0x6604, 0x7010, 0x7018],
            "context_lri_words": [
                0x11000001, 0xb134, 0xb0000040,
                0x11000001, 0x7008, 0x04000400,
                0x11000001, 0x20d8, 0x00100010,
                0x11000001, 0x6604, 0xe004e000,
                0x11000001, 0x7010, 0x40004000,
                0x11000001, 0x7018, 0x20002000],
            "context_lri_masks": [
                value for mask in (0xfffffafe, 0x04000400, 0x00100010,
                                   0xffffffff, 0x40004000, 0x20002000)
                for value in (0xff880fff, 0x007ffffc, mask)],
            "context_values": [0xb0000040, 0x100010, 0xe004e000, 0x40004000, 0x20002000],
            "context_masks": [0xfffffafe, 0x100010, 0xffffffff, 0x40004000, 0x20002000],
            "pipeline_select_masks": [0xffffff13],
            "pipeline_flush_words": [0x7a000204, 0x100000, 0, 0, 0, 0],
            "pipeline_flush_masks": [0xffff06ff, 0x11b0fc3f, 0xfffffffc,
                                     0x0000ffff, 0xffffffff, 0xffffffff],
            "rt_change_words": [0x7a000004, 0x1002, 0, 0, 0, 0],
            "rt_change_masks": [0xffff06ff, 0x11b0fc3f, 0xfffffffc,
                                0x0000ffff, 0xffffffff, 0xffffffff],
            "table_words": [64], "table_masks": [0xffffffc0],
            "base_words": [0x61010014, 0x60, 0, 0x60000, 0x0261e061, 0, 0x60, 0,
                           0x60, 0, 0x0261d061, 0, 0, 0, 0, 0x1001, 0x60, 0, 0,
                           0x61, 0, 0],
            "base_masks": [0xffff00ff, 0x7f0, 0, 0x7f0000, 0xfffff7f1, 0xffffffff,
                           0x7f0, 0, 0x7f0, 0, 0xfffff7f1, 0xffffffff, 0, 0, 0,
                           0xfffff001, 0x7f0, 0, 0, 0xfffff7f1, 0xffffffff, 0xfffff000],
            "viewport_base_words": [0x61010014, 0x60, 0, 0x60000, 0x0261e061, 0,
                                   0x02621061, 0, 0x60, 0, 0x0261d061, 0,
                                   0, 0x1001, 0, 0x1001, 0x60, 0, 0, 0x61, 0, 0],
            "viewport_base_masks": [0xffff00ff, 0x7f0, 0, 0x7f0000, 0xfffff7f1,
                                   0xffffffff, 0xfffff7f1, 0xffffffff, 0x7f0, 0,
                                   0xfffff7f1, 0xffffffff, 0, 0xfffff001, 0,
                                   0xfffff001, 0x7f0, 0, 0, 0xfffff7f1, 0xffffffff,
                                   0xfffff000],
            "viewport_pointer_words": [0x78210000, 64],
            "blend_pointer_words": [0x78240000, 129],
            "blend_pointer_masks": [0xffff00ff, 0xffffffc1],
            "cc_pointer_words": [0x780e0000, 257],
            "cc_pointer_masks": [0xffff00ff, 0xffffffc1],
            "cc_offset": 256, "cc_address": 0x02621100,
            "cc_words": [1, 0, 0, 0, 0, 0],
            "cc_masks": [0x8001] + [0xffffffff] * 5,
            "cc_payload_state": [1, 0, 0, 0, 0, 0],
            "cc_payload_masks": [0x8001] + [0xffffffff] * 5,
            "blend_offset": 128, "blend_address": 0x02621080,
            "blend_payload_state": [0, 0, 0xb],
            "blend_payload_masks": [0xf8800000, 0x8000000f, 0x8000001f],
            "viewport_pointer_masks": [0xffff00ff, 0xffffffc0],
            "dynamic_offset": 0x621000,
            "dynamic_base": 0x02621000,
            "viewport_offset": 64,
            "viewport_address": 0x02621040,
            "mode_words": [0x04000400], "mode_masks": [0x04000400],
            "mode_register": 0x7008,
            "sync_before_words": [0x7a000004, 0x107021, 0, 0, 0, 0],
            "sync_before_masks": [0xffff02ff, 0xb0fc2d, 0, 0, 0xffffffff, 0xffffffff],
            "sync_after_words": [0x7a000204, 0x104404, 0, 0, 0, 0],
            "sync_after_masks": [0xffff02ff, 0xb0fc2d, 0, 0, 0xffffffff, 0xffffffff],
            "candidate_before_words": [0x7a000004, 0x107021, 0x02620000, 0, 0, 0],
            "candidate_before_masks": [0xffff02ff, 0x1b0fc2d, 0xfffffffc, 0xffff,
                                       0xffffffff, 0xffffffff],
            "candidate_after_words": [0x7a000204, 0x104404, 0x02620040, 0, 0, 0],
            "candidate_after_masks": [0xffff02ff, 0x1b0fc2d, 0xfffffffc, 0xffff,
                                      0xffffffff, 0xffffffff],
            "scratch_offset": 0x620000, "scratch_address": 0x02620000,
            "scratch_bytes": 4096, "slot_bytes": 64,
            "clip_vertices": [0xbf400000, 0xbf400000, 0, 0x3f800000,
                              0x3f400000, 0xbf400000, 0, 0x3f800000,
                              0xbf400000, 0x3f400000, 0, 0x3f800000],
            "viewport_words": [0x42000000, 0x42000000, 0x3f800000,
                               0x42000000, 0x42000000, 0, 0, 0,
                               0xc4000000, 0x44000000, 0xc4000000, 0x44000000,
                               0, 0x427c0000, 0, 0x427c0000],
            "viewport_masks": [0xffffffff] * 6 + [0] * 2 + [0xffffffff] * 8,
            "raster_words": [0x78500003, 0x04010001, 0, 0, 0],
            "raster_masks": [0xffff00ff, 0x051f53ff, 0xffffffff, 0xffffffff, 0xffffffff],
            "raster_2x_words": [0x78500003, 0x04011001, 0, 0, 0],
            "raster_2x_masks": [0xffff00ff, 0x051f53ff, 0xffffffff, 0xffffffff, 0xffffffff],
            "aa_line_words": [0x790a0001, 0, 0],
            "aa_line_masks": [0xffff00ff, 0xffffffff, 0xffffffff],
            "stipple_offset_words": [0x79060000, 0],
            "stipple_offset_masks": [0xffff00ff, 0x1f1f],
            "multisample_words": [0x780d0000, 0],
            "multisample_2x_words": [0x780d0000, 2],
            "multisample_2x_masks": [0xffff00ff, 0x3e],
            "sample_pattern_words": [0x791c0007, 0xc75a7599, 0xb3dbad36, 0x2c42816e,
                                     0x10eff408, 0xf1bf173d, 0x53d97b95,
                                     0xae2ae662, 0x008844cc],
            "sample_pattern_masks": [0xffff00ff] + [0xffffffff] * 7 + [0x00ffffff],
            "drawing_words": [0x79000002, 0, 0x003f003f, 0],
            "drawing_masks": [0xffff00ff, 0xffffffff, 0xffffffff, 0xffffffff],
            "sbe_words": [0x781f0004, 0x30200800, 0, 0, 0xffffffff, 0xffffffff],
            "sbe_masks": [0xffff00ff, 0x3fefffe0] + [0xffffffff] * 4,
            "sbe_swiz_words": [0x78510009] + [0] * 10,
            "sbe_swiz_masks": [0xffff00ff] + [0xfedffedf] * 8 + [0xffffffff] * 2,
            "depth_words": [0x784e0102, 0, 0, 0],
            "depth_masks": [0xffff1fff, 0x1f, 0xffffffff, 0],
            "depth_bounds_words": [0x78710002, 0, 0, 0x3f800000],
            "depth_bounds_masks": [0xffffc0ff, 1, 0xffffffff, 0xffffffff],
            "depth_buffer_words": [0x78050006, 0xe1000000, 0, 0, 0, 6, 0, 0],
            "depth_buffer_masks": [0xffff00ff, 0xf7680000, 0xffffffff,
                                   0xffffffff, 0, 0x7ff0007f, 0, 0],
            "stencil_buffer_words": [0x78060006, 0xe0000000, 0, 0, 0, 6, 0, 0],
            "stencil_buffer_masks": [0xffff00ff, 0xf3000000, 0xffffffff,
                                     0xffffffff, 0, 0x7ff0007f, 0, 0],
            "hiz_buffer_words": [0x78070003, 0x0c000000, 0, 0, 0],
            "hiz_buffer_masks": [0xffff00ff, 0xfed00000, 0xffffffff, 0xffffffff, 0],
            "clear_params_words": [0x78040001, 0, 0],
            "clear_params_masks": [0xffff00ff, 0xffffffff, 1],
            "wm_words": [0x78140000, 0x44],
            "wm_masks": [0xffff00ff, 0xdc61fbdc],
            "hz_op_words": [0x78520003, 0, 0, 0, 0],
            "hz_op_masks": [0xffff00ff, 0xff000000, 0, 0, 0],
            "chromakey_words": [0x784c0000, 0],
            "chromakey_masks": [0xffff00ff, 0x80000000],
            "push_alloc_words": [0x79120000, 6, 0x79130000, 0x00060006,
                                 0x79140000, 0x000c0006, 0x79150000, 0x00120006,
                                 0x79160000, 0x00180008],
            "push_alloc_masks": [0xffff00ff, 0x001f003f] * 5,
            "constant_words": [0x786d1f00, 6],
            "constant_masks": [0xffff1fff, 0x800f007f],
            "inactive_words": ([0x781b0007] + [0] * 8 +
                               [0x781c0002] + [0] * 3 +
                               [0x781d0009] + [0] * 10 +
                               [0x78110008] + [0] * 9 +
                               [0x781e0003] + [0] * 4),
            "inactive_masks": ([0xffff00ff, 0, 0xa0000000, 0, 0, 0, 0, 0x02000000, 0] +
                               [0xffff00ff, 1, 0, 0] +
                               [0xffff00ff, 0, 0, 0x4000, 0, 0, 0, 0x401, 0, 0, 0] +
                               [0xffff00ff, 0, 0, 0x1000, 0, 0, 0, 0x401, 0, 0] +
                               [0xffff00ff, 0xc3800000, 0, 0, 0]),
            "ps_blend_words": [0x784d0000, 0x40000000],
            "ps_blend_masks": [0xffff00ff, 0xe0000180],
            "blend_state_words": [0, 0, 0xb],
            "blend_state_masks": [0xf8800000, 0x8000000f, 0x8000001f],
            "multisample_masks": [0xffff00ff, 0x3e],
            "sample_mask_words": [0x78180000, 1],
            "sample_mask_masks": [0xffff00ff, 0xffff],
            "sample_mask_2x_words": [0x78180000, 3],
            "sample_mask_2x_masks": [0xffff00ff, 0xffff],
            "clip_words": [0x78120002, 0x20000, 0xd4000000, 0x20],
            "clip_masks": [0xffff00ff, 0x20000, 0xd4ffe300, 0x2f],
            "render_bundle_verified": 1,
            "viewport_payload_state": [0x42000000, 0x42000000, 0x3f800000,
                                       0x42000000, 0x42000000, 0, 0, 0,
                                       0xc4000000, 0x44000000, 0xc4000000, 0x44000000,
                                       0, 0x427c0000, 0, 0x427c0000],
            "viewport_payload_state_masks": [0xffffffff] * 6 + [0] * 2 + [0xffffffff] * 8,
            "vertex_buffer_words": [0x02064010, 0, 0, 48],
            "vertex_buffer_masks": [0xfe7f6fff, 0, 0, 0xffffffff],
            "vertex_element_words": [0x02000000, 0x11110000],
            "vertex_element_masks": [0xffff8fff, 0x77770000],
            "instancing_words": [0x78490001, 0, 0],
            "instancing_masks": [0xffff00ff, 0x13f, 0xffffffff],
            "sf_words": [0x78130002, 2, 0x20000000, 0],
            "sf_masks": [0xffff00ff, 2, 0x60000000, 0],
            "urb_temp0_words": [0x78300000, 0x08000100],
            "urb_temp1_words": [0x78310000, 0x08000000],
            "urb_temp2_words": [0x78320000, 0x10010000],
            "urb_temp3_words": [0x78330000, 0x08000000],
            "urb_temp0_masks": [0xffff00ff, 0xffffffff],
            "urb_temp1_masks": [0xffff00ff, 0xffffffff],
            "urb_temp2_masks": [0xffff00ff, 0xffffffff],
            "urb_temp3_masks": [0xffff00ff, 0xffffffff],
            "urb_flush_words": [0x7a000204, 0, 0, 0, 0, 0],
            "urb_flush_masks": [0xffff06ff, 0x7dffffbf, 0xfffffffc, 0xffff, 0xffffffff, 0xffffffff],
            "urb_wa_dwords": 14,
            "urb_transition_bytes": 49152,
            "urb_transition_change_mask": (1 << 2) | (1 << 6) | (1 << 10),
            "urb0_words": [0x78300000, 0x08000040],
            "urb1_words": [0x78310000, 0x08000000],
            "urb2_words": [0x78320000, 0x08000000],
            "urb3_words": [0x78330000, 0x08000000],
            "urb0_masks": [0xffff00ff, 0xffffffff],
            "urb1_masks": [0xffff00ff, 0xffffffff],
            "urb2_masks": [0xffff00ff, 0xffffffff],
            "urb3_masks": [0xffff00ff, 0xffffffff],
            "urb_push_bytes": 32768,
            "urb_vs_bytes": 8192,
            "urb_required_bytes": 40960,
            "urb_per_poly": 1,
            "sgvs_words": [0x784a0000, 0],
            "sgvs_masks": [0xffff00ff, 0xe03fe03f],
            "sgvs2_words": [0x78560001, 0, 0],
            "sgvs2_masks": [0xffff00ff, 0xf03ff03f, 0xe03f],
            "topology_words": [0x784b0000, 4],
            "topology_masks": [0xffff00ff, 0x3f],
            "vf_words": [0x780c0000, 0],
            "primitive_words": [0x7b000005, 0, 3, 0, 1, 0, 0],
            "primitive_masks": [0xffff0fff, 0x300] + [0xffffffff] * 5,
            "vf_masks": [0xffff0fff, 0xffffffff],
            "vertex_payload_words": [0xbf400000, 0xbf400000, 0, 0x3f800000,
                                     0x3f400000, 0xbf400000, 0, 0x3f800000,
                                     0xbf400000, 0x3f400000, 0, 0x3f800000],
            "vertex_payload_offset": 0x1b040,
            "vertex_payload_buffer_words": [0x02064010, 0x0201b040, 0, 48],
            "vertex_payload_buffer_masks": [0xfe7f6fff, 0xffffffff, 0xffffffff, 0xffffffff],
            "surface_words": [0x23a5403f, 0x86000010, 0x003f003f, 0xff, 0,
                              0x100, 0, 0x09770000, 0x0231d000, 0, 0, 0, 0, 0, 0, 0],
            "surface_masks": [0xfffff13f, 0xfff87fff, 0xbfff3fff, 0xffe3ffff,
                              0xfffffff8, 0xfeec4fff, 0x7fff0fff, 0xcfff0fff,
                              0xffffffff, 0xffffffff, 0xfffff400, 0xffffffff,
                              0xffffffc0, 0xffff, 0, 0],
        })

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for VF policy comparison")
    def test_vf_topology_and_workaround_policy(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        root = ET.parse(mesa / "src/intel/genxml/gen4.xml").getroot()
        topology = root.find("enum[@name='3D_Prim_Topo_Type']/value[@name='TRILIST']")
        self.assertEqual(int(topology.attrib["value"]), 4)
        definitions = json.loads((mesa / "src/intel/dev/mesa_defs.json").read_text())
        platforms = definitions["16012775297"]["mesa_platforms"]
        self.assertIn("INTEL_PLATFORM_DG2_G10", platforms)
        self.assertFalse(any(name.startswith("INTEL_PLATFORM_ADL") for name in platforms))
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["topology_words"][1], int(topology.attrib["value"]))
        self.assertEqual(actual["sgvs_words"][1], 0)  # No VertexID/InstanceID injection.
        self.assertEqual(actual["sgvs2_words"][1:], [0, 0])  # No XP injection.
        self.assertEqual(actual["vf_words"][0] & 0xf00, 0)
        self.assertEqual(actual["vf_words"][1], 0)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for CLIP XML comparison")
    def test_clip_fields_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        def inherited(filename):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find("instruction[@name='3DSTATE_CLIP']")
            if definition is not None:
                return filename, definition
            for imported in root.findall("import"):
                if imported.find("exclude[@name='3DSTATE_CLIP']") is None:
                    found = inherited(imported.attrib["name"])
                    if found is not None:
                        return found
            return None
        origin, definition = inherited("gen12.xml")
        self.assertEqual(origin, "gen8.xml")
        self.assertEqual(int(definition.attrib["length"]), 4)
        values = {
            "Force User Clip Distance Clip Test Enable Bitmask": 1,
            "Non-Perspective Barycentric Enable": 0,
            "Perspective Divide Disable": 0, "Clip Mode": 0,
            "User Clip Distance Clip Test Enable Bitmask": 0,
            "Viewport XY Clip Test Enable": 1, "API Mode": 1,
            "Guardband Clip Test Enable": 1,
            "Clip Enable": 1, "Maximum VP Index": 0,
            "Force Zero RTA Index Enable": 1,
        }
        words, masks = [0] * 4, [0] * 4
        for field in definition.findall("field"):
            name = field.attrib["name"]
            if name not in values and "default" not in field.attrib:
                continue
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            width = end - start + 1
            value = values[name] if name in values else int(field.attrib["default"])
            words[start // 32] |= value << (start % 32)
            masks[start // 32] |= ((1 << width) - 1) << (start % 32)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["clip_words"], words)
        self.assertEqual(actual["clip_masks"], masks)
        self.assertEqual(words[2] & masks[2] & (1 << 26), 1 << 26)
        self.assertEqual(masks[2] & (1 << 27), 0)  # Z test is not a CLIP field.
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        self.assertIn("cl.APIMode = state->clip_halfz ? APIMODE_D3D : APIMODE_OGL;", state)
        self.assertIn("cl.ViewportXYClipTestEnable = !points_or_lines;", state)
        self.assertIn("cl.MaximumVPIndex = ice->state.num_viewports - 1;", state)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for RASTER XML comparison")
    def test_raster_fields_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        def inherited(filename):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find("instruction[@name='3DSTATE_RASTER']")
            if definition is not None:
                return filename, definition
            for imported in root.findall("import"):
                if imported.find("exclude[@name='3DSTATE_RASTER']") is None:
                    found = inherited(imported.attrib["name"])
                    if found is not None:
                        return found
            return None
        origin, definition = inherited("gen12.xml")
        self.assertEqual(origin, "gen9.xml")
        self.assertEqual(int(definition.attrib["length"]), 5)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        for suffix, multisample_enable in (("", 0), ("_2x", 1)):
            values = {
                "Viewport Z Near Clip Test Enable": 1,
                "Viewport Z Far Clip Test Enable": 1,
                "Cull Mode": "NONE", "Front Face Fill Mode": "SOLID",
                "Back Face Fill Mode": "SOLID",
                "Global Depth Offset Enable Solid": 0,
                "Global Depth Offset Enable Wireframe": 0,
                "Global Depth Offset Enable Point": 0,
                "Global Depth Offset Constant": 0,
                "Global Depth Offset Scale": 0,
                "Global Depth Offset Clamp": 0,
                "Scissor Rectangle Enable": 0, "Antialiasing Enable": 0,
                "DX Multisample Rasterization Enable": multisample_enable,
                "Force Multisampling": 0, "Forced Sample Count": "NUMRASTSAMPLES_0",
                "Conservative Rasterization Enable": 0,
            }
            words, masks = [0] * 5, [0] * 5
            for field in definition.findall("field"):
                name = field.attrib["name"]
                if name not in values and "default" not in field.attrib:
                    continue
                start, end = int(field.attrib["start"]), int(field.attrib["end"])
                value = values[name] if name in values else int(field.attrib["default"])
                if isinstance(value, str):
                    value = int(field.find(f"value[@name='{value}']").attrib["value"])
                words[start // 32] |= value << (start % 32)
                masks[start // 32] |= ((1 << (end - start + 1)) - 1) << (start % 32)
            self.assertEqual(actual["raster" + suffix + "_words"], words)
            self.assertEqual(actual["raster" + suffix + "_masks"], masks)
            self.assertEqual(masks[1] & (1 << 21), 0)  # Winding not selected.
            self.assertEqual(masks[1] & (3 << 22), 0)  # Not CLIP's API mode.
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        for assignment in (
                "rr.ViewportZNearClipTestEnable = state->depth_clip_near;",
                "rr.ViewportZFarClipTestEnable = state->depth_clip_far;",
                "rr.FrontWinding = state->front_ccw ? CounterClockwise : Clockwise;",
                "rr.ScissorRectangleEnable = state->scissor;",
                "rr.DXMultisampleRasterizationEnable = state->multisample;",
                "rr.GlobalDepthOffsetEnableSolid = state->offset_tri;",
                "rr.GlobalDepthOffsetEnableWireframe = state->offset_line;",
                "rr.GlobalDepthOffsetEnablePoint = state->offset_point;",
                "rr.GlobalDepthOffsetConstant = state->offset_units * 2;",
                "rr.GlobalDepthOffsetScale = state->offset_scale;",
                "rr.GlobalDepthOffsetClamp = state->offset_clamp;",
                "[PIPE_FACE_NONE]           = CULLMODE_NONE,",
                "[PIPE_POLYGON_MODE_FILL]           = FILL_MODE_SOLID,"):
            self.assertIn(assignment, state)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for sample XML comparison")
    def test_single_sample_fields_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        def inherited(filename, name):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"instruction[@name='{name}']")
            if definition is not None:
                return filename, definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"], name)
                    if found is not None:
                        return found
            return None
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        for suffix, sample_count, sample_mask in (("", 0, 1), ("_2x", 1, 3)):
            for name, prefix, values in (
                    ("3DSTATE_MULTISAMPLE", "multisample",
                     {"Number of Multisamples": sample_count,
                      "Pixel Location": "CENTER", "Pixel Position Offset Enable": 0}),
                    ("3DSTATE_SAMPLE_MASK", "sample_mask", {"Sample Mask": sample_mask})):
                origin, definition = inherited("gen12.xml", name)
                self.assertEqual(origin, "gen8.xml")
                self.assertEqual(int(definition.attrib["length"]), 2)
                words, masks = [0, 0], [0, 0]
                for field in definition.findall("field"):
                    key = field.attrib["name"]
                    if key not in values and "default" not in field.attrib:
                        continue
                    start, end = int(field.attrib["start"]), int(field.attrib["end"])
                    value = values[key] if key in values else int(field.attrib["default"])
                    if isinstance(value, str):
                        value = int(field.find(f"value[@name='{value}']").attrib["value"])
                    words[start // 32] |= value << (start % 32)
                    masks[start // 32] |= ((1 << (end - start + 1)) - 1) << (start % 32)
                self.assertEqual(actual[prefix + suffix + "_words"], words)
                self.assertEqual(actual[prefix + suffix + "_masks"], masks)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        self.assertIn("ms.NumberofMultisamples = ffs(ice->state.framebuffer.samples) - 1;", state)
        self.assertIn("ice->state.cso_rast->half_pixel_center ? CENTER : UL_CORNER;", state)
        self.assertIn("ms.SampleMask = ice->state.sample_mask;", state)
        self.assertEqual((actual["multisample_words"][1] >> 1) & 7, (1).bit_length() - 1)
        self.assertEqual(actual["sample_mask_words"][1] & 1, 1)
        self.assertEqual((actual["multisample_2x_words"][1] >> 1) & 7, 1)
        self.assertEqual(actual["sample_mask_2x_words"][1] & 3, 3)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for context raster initialization")
    def test_context_raster_initialization_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")

        def inherited(filename, name):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"instruction[@name='{name}']")
            if definition is not None:
                return filename, definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"], name)
                    if found is not None:
                        return found
            return None

        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        for prefix, name, expected_origin, length in (
                ("aa_line", "3DSTATE_AA_LINE_PARAMETERS", "gen8.xml", 3),
                ("stipple_offset", "3DSTATE_POLY_STIPPLE_OFFSET", "gen4.xml", 2)):
            origin, definition = inherited("gen12.xml", name)
            self.assertEqual(origin, expected_origin)
            self.assertEqual(int(definition.attrib["length"]), length)
            words, masks = [0] * length, [0] * length
            for field in definition.findall("field"):
                start, end = int(field.attrib["start"]), int(field.attrib["end"])
                value = int(field.attrib.get("default", "0"))
                words[start // 32] |= value << (start % 32)
                masks[start // 32] |= ((1 << (end - start + 1)) - 1) << (start % 32)
            self.assertEqual(actual[f"{prefix}_words"], words)
            self.assertEqual(actual[f"{prefix}_masks"], masks)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        init = state.split("iris_init_render_context(struct iris_batch *batch)", 1)[1]
        init = init.split("iris_init_compute_context(", 1)[0]
        markers = (
            "iris_emit_cmd(batch, GENX(3DSTATE_SAMPLE_PATTERN), pat)",
            "iris_emit_cmd(batch, GENX(3DSTATE_AA_LINE_PARAMETERS), foo);",
            "iris_emit_cmd(batch, GENX(3DSTATE_WM_CHROMAKEY), foo);",
            "iris_emit_cmd(batch, GENX(3DSTATE_WM_HZ_OP), foo);",
            "iris_emit_cmd(batch, GENX(3DSTATE_POLY_STIPPLE_OFFSET), foo);")
        offsets = [init.index(marker) for marker in markers]
        self.assertEqual(offsets, sorted(offsets))
        self.assertEqual(actual["raster_words"][1], 0x04010001)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for sample pattern comparison")
    def test_single_sample_pattern_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        def inherited(filename):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find("instruction[@name='3DSTATE_SAMPLE_PATTERN']")
            if definition is not None:
                return filename, definition
            for imported in root.findall("import"):
                if imported.find("exclude[@name='3DSTATE_SAMPLE_PATTERN']") is None:
                    found = inherited(imported.attrib["name"])
                    if found is not None:
                        return found
            return None
        origin, definition = inherited("gen12.xml")
        self.assertEqual(origin, "gen9.xml")
        self.assertEqual(int(definition.attrib["length"]), 9)
        positions = (mesa / "src/intel/common/intel_sample_positions.c").read_text()
        match = re.search(
            r"intel_sample_positions_1x\[\]\s*=\s*\{\s*\{\s*([0-9.]+),\s*([0-9.]+)",
            positions)
        self.assertIsNotNone(match)
        x, y = map(float, match.groups())
        self.assertEqual((x, y), (0.5, 0.5))
        values = {"1x Sample0 X Offset": x, "1x Sample0 Y Offset": y}
        for count in (2, 4, 8, 16):
            array = re.search(
                rf"intel_sample_positions_{count}x\[\]\s*=\s*\{{(.*?)\n\}};",
                positions, re.DOTALL)
            self.assertIsNotNone(array)
            samples = re.findall(r"\{\s*([0-9.]+),\s*([0-9.]+)\s*,?\s*\}",
                                 array.group(1))
            self.assertEqual(len(samples), count)
            for index, pair in enumerate(samples):
                for axis, coordinate in zip(("X", "Y"), pair):
                    coordinate = float(coordinate)
                    self.assertGreaterEqual(coordinate, 0)
                    self.assertLessEqual(coordinate, 15 / 16)
                    values[f"{count}x Sample{index} {axis} Offset"] = coordinate
        self.assertEqual(len(values), 62)
        words, masks = [0] * 9, [0] * 9
        for field in definition.findall("field"):
            key = field.attrib["name"]
            if key not in values and "default" not in field.attrib:
                continue
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            if key in values:
                self.assertEqual(field.attrib["type"], "u0.4")
                value = int(values[key] * 16)
                self.assertEqual(value / 16, values[key])
            else:
                value = int(field.attrib["default"])
            words[start // 32] |= value << (start % 32)
            masks[start // 32] |= ((1 << (end - start + 1)) - 1) << (start % 32)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["sample_pattern_words"], words)
        self.assertEqual(actual["sample_pattern_masks"], masks)
        self.assertEqual(actual["multisample_words"][1] & 0x3e, 0)
        self.assertEqual(actual["sample_mask_words"][1], 1)
        self.assertEqual(masks[1:8], [0xffffffff] * 7)
        self.assertEqual(masks[8], 0x00ffffff)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        header = (mesa / "src/intel/common/intel_sample_positions.h").read_text()
        init = state.split("iris_init_render_context(struct iris_batch *batch)", 1)[1]
        init = init.split("iris_init_compute_context(", 1)[0]
        for count in (1, 2, 4, 8, 16):
            self.assertIn(f"INTEL_SAMPLE_POS_{count}X(pat._{count}xSample);", init)
            self.assertIn(f"INTEL_SAMPLE_POS_{count}X_ARRAY(prefix, "
                          f"intel_sample_positions_{count}x)", header)
        decode = lambda value: struct.unpack("<f", struct.pack("<I", value))[0]
        viewport = list(map(decode, actual["viewport_words"]))
        vertices = list(map(decode, actual["clip_vertices"]))
        screen = [(vertices[i] * viewport[0] + viewport[3],
                   vertices[i + 1] * viewport[1] + viewport[4])
                  for i in range(0, 12, 4)]
        self.assertEqual(screen, [(8, 8), (56, 8), (8, 56)])
        covered = sum(1 for py in range(64) for px in range(64)
                      if px + x >= 8 and py + y >= 8 and px + x + py + y < 64)
        self.assertEqual(covered, 1128)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for Mesa guardband comparison")
    def test_fixed_viewport_guardband_against_mesa(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            source = directory / "guardband.c"
            source.write_text(r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#define GFX_VER 12
#define MIN2(a,b) ((a) < (b) ? (a) : (b))
#define MAX2(a,b) ((a) > (b) ? (a) : (b))
#define MIN3(a,b,c) MIN2(MIN2(a,b),c)
#define MAX3(a,b,c) MAX2(MAX2(a,b),c)
#include "intel_guardband.h"
int main(void) {
    float xmin, xmax, ymin, ymax;
    intel_calculate_guardband_size(0, 64, 0, 64, 32, 32, 32, 32,
                                  &xmin, &xmax, &ymin, &ymax);
    printf("[%g,%g,%g,%g]\n", xmin, xmax, ymin, ymax);
    return 0;
}
''')
            executable = directory / "guardband"
            subprocess.run(["gcc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                            "-I", str(mesa / "src/intel/common"), str(source),
                            "-o", str(executable)], check=True)
            reference = json.loads(subprocess.run(
                [str(executable)], check=True, capture_output=True, text=True).stdout)
            actual = run_state_test(directory)
        self.assertEqual(reference, [-512, 512, -512, 512])
        decode = lambda value: struct.unpack("<f", struct.pack("<I", value))[0]
        self.assertEqual(list(map(decode, actual["viewport_words"][8:12])), reference)
        self.assertEqual(actual["viewport_masks"][6:12], [0, 0] + [0xffffffff] * 4)
        self.assertEqual(actual["viewport_payload_state"], actual["viewport_words"])
        self.assertEqual(actual["clip_words"][2] & (1 << 26), 1 << 26)
        self.assertEqual(actual["clip_masks"][2] & (1 << 26), 1 << 26)
        for axis in range(2):
            low, high = reference[axis * 2:axis * 2 + 2]
            self.assertEqual((low * 32 + 32, high * 32 + 32), (-16352, 16416))
            for vertex in range(3):
                position = decode(actual["clip_vertices"][vertex * 4 + axis])
                w = decode(actual["clip_vertices"][vertex * 4 + 3])
                self.assertLessEqual(low * w, position)
                self.assertLessEqual(position, high * w)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        self.assertIn("intel_calculate_guardband_size(0, cso_fb->width, 0, cso_fb->height,", state)
        self.assertIn("cl.GuardbandClipTestEnable = true;", state)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for drawing rectangle comparison")
    def test_fixed_drawing_rectangle_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        def inherited(filename):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find("instruction[@name='3DSTATE_DRAWING_RECTANGLE']")
            if definition is not None:
                return filename, definition
            for imported in root.findall("import"):
                if imported.find("exclude[@name='3DSTATE_DRAWING_RECTANGLE']") is None:
                    found = inherited(imported.attrib["name"])
                    if found is not None:
                        return found
            return None
        origin, definition = inherited("gen12.xml")
        self.assertEqual(origin, "gen75.xml")
        self.assertEqual(int(definition.attrib["length"]), 4)
        values = {
            "Clipped Drawing Rectangle X Min": 0, "Clipped Drawing Rectangle Y Min": 0,
            "Clipped Drawing Rectangle X Max": 63, "Clipped Drawing Rectangle Y Max": 63,
            "Drawing Rectangle Origin X": 0, "Drawing Rectangle Origin Y": 0,
        }
        words, masks = [0] * 4, [0] * 4
        for field in definition.findall("field"):
            key = field.attrib["name"]
            if key not in values and "default" not in field.attrib:
                continue
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            value = values[key] if key in values else int(field.attrib["default"])
            words[start // 32] |= value << (start % 32)
            masks[start // 32] |= ((1 << (end - start + 1)) - 1) << (start % 32)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["drawing_words"], words)
        self.assertEqual(actual["drawing_masks"], masks)
        decode = lambda value: struct.unpack("<f", struct.pack("<I", value))[0]
        self.assertEqual([decode(actual["viewport_words"][i]) for i in (12, 13, 14, 15)],
                         [0, words[2] & 0xffff, 0, words[2] >> 16])
        self.assertEqual(((words[2] & 0xffff) + 1) * ((words[2] >> 16) + 1) * 4, 16384)
        self.assertEqual(masks[0] & 0xc000, 0)  # Core mode not established.
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        self.assertIn("3DSTATE_DRAWING_RECTANGLE is non-pipelined", state)
        self.assertIn("rect.ClippedDrawingRectangleXMax = UINT16_MAX;", state)
        self.assertIn("rect.ClippedDrawingRectangleYMax = UINT16_MAX;", state)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for SBE comparison")
    def test_no_varying_sbe_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        def inherited(filename):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find("instruction[@name='3DSTATE_SBE']")
            if definition is not None:
                return filename, definition
            for imported in root.findall("import"):
                if imported.find("exclude[@name='3DSTATE_SBE']") is None:
                    found = inherited(imported.attrib["name"])
                    if found is not None:
                        return found
            return None
        origin, definition = inherited("gen12.xml")
        self.assertEqual(origin, "gen9.xml")
        self.assertEqual(int(definition.attrib["length"]), 6)
        values = {
            "Attribute Swizzle Enable": 1, "Number of SF Output Attributes": 0,
            "Primitive ID Override Component X": 0, "Primitive ID Override Component Y": 0,
            "Primitive ID Override Component Z": 0, "Primitive ID Override Component W": 0,
            "Point Sprite Texture Coordinate Enable": 0, "Constant Interpolation Enable": 0,
            "Vertex URB Entry Read Offset": 0, "Vertex URB Entry Read Length": 1,
            "Force Vertex URB Entry Read Offset": 1, "Force Vertex URB Entry Read Length": 1,
        }
        words, masks = [0] * 6, [0] * 6
        for field in definition.findall("field"):
            key = field.attrib["name"]
            if key not in values and "default" not in field.attrib:
                continue
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            value = values[key] if key in values else int(field.attrib["default"])
            words[start // 32] |= value << (start % 32)
            masks[start // 32] |= ((1 << (end - start + 1)) - 1) << (start % 32)
        group = definition.find("group")
        field = group.find("field[@name='Attribute Active Component Format']")
        value = int(field.find("value[@name='XYZW']").attrib["value"])
        for index in range(int(group.attrib["count"])):
            start = int(group.attrib["start"]) + index * int(group.attrib["size"])
            words[start // 32] |= value << (start % 32)
            masks[start // 32] |= 3 << (start % 32)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["sbe_words"], words)
        self.assertEqual(actual["sbe_masks"], masks)
        self.assertEqual(masks[1] & 0x3000ffe0, 0x3000ffe0)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        for assignment in (
                "sbe.AttributeSwizzleEnable = true;",
                "sbe.NumberofSFOutputAttributes = fs_data->num_varying_inputs;",
                "sbe.ConstantInterpolationEnable = fs_data->flat_inputs;",
                "sbe.AttributeActiveComponentFormat[i] = ACTIVE_COMPONENT_XYZW;"):
            self.assertIn(assignment, state)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for SBE read interval comparison")
    def test_sbe_read_interval_against_mesa(self):
        mesa = Path(MESA)
        compiler = (mesa / "src/intel/compiler/brw_compiler.h").read_text()
        iris = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        enums = (mesa / "src/compiler/shader_enums.h").read_text()
        varying_enum = enums[enums.rindex("typedef enum", 0, enums.index("   VARYING_SLOT_POS,")):
                             enums.index("} gl_varying_slot;") + len("} gl_varying_slot;")]
        first = compiler[compiler.index("brw_compute_first_urb_slot_required(uint64_t"):
                         compiler.index("/* From InlineData")]
        interval = iris[iris.index("iris_compute_sbe_urb_read_interval(uint64_t"):
                        iris.index("static void\niris_emit_sbe_swiz(")]
        prelude = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#define MAX_VARYING 32
#define BITFIELD64_BIT(x) (1ull << (x))
#define ROUND_DOWN_TO(x,y) ((x) / (y) * (y))
#define DIV_ROUND_UP(x,y) (((x) + (y) - 1) / (y))
'''
        bindings = r'''
#define BRW_VARYING_SLOT_PAD (VARYING_SLOT_VAR0 + MAX_VARYING)
#define VARYING_BIT_LAYER BITFIELD64_BIT(VARYING_SLOT_LAYER)
#define VARYING_BIT_VIEWPORT BITFIELD64_BIT(VARYING_SLOT_VIEWPORT)
#define VARYING_BIT_PRIMITIVE_SHADING_RATE BITFIELD64_BIT(VARYING_SLOT_PRIMITIVE_SHADING_RATE)
#define VARYING_BIT_COL0 BITFIELD64_BIT(VARYING_SLOT_COL0)
#define VARYING_BIT_BFC0 BITFIELD64_BIT(VARYING_SLOT_BFC0)
struct intel_vue_map { int num_slots; int slot_to_varying[2]; int varying_to_slot[128]; };
#define iris_compute_first_urb_slot_required brw_compute_first_urb_slot_required
'''
        main = r'''
int main(void) {
    struct intel_vue_map vue = {0};
    unsigned offset, length;
    vue.num_slots = 2;
    vue.slot_to_varying[0] = VARYING_SLOT_PSIZ;
    vue.slot_to_varying[1] = VARYING_SLOT_POS;
    assert(VARYING_SLOT_PSIZ == 12 && VARYING_SLOT_POS == 0);
    iris_compute_sbe_urb_read_interval(0, &vue, false, &offset, &length);
    printf("[%u,%u]\n", offset, length);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            source, executable = directory / "interval.c", directory / "interval"
            source.write_text(prelude + varying_enum + bindings +
                              "\nstatic inline int\n" + first +
                              "\nstatic void\n" + interval + main)
            subprocess.run(["gcc", "-std=gnu99", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=undefined", str(source), "-o", str(executable)], check=True)
            reference = json.loads(subprocess.run(
                [str(executable)], check=True, capture_output=True, text=True).stdout)
            actual = run_state_test(directory)
        self.assertEqual(reference, [0, 1])
        word = actual["sbe_words"][1]
        self.assertEqual([(word >> 5) & 63, (word >> 11) & 31], reference)
        self.assertEqual(word & 0x30000000, 0x30000000)
        self.assertEqual((word >> 22) & 63, 0)
        self.assertIn("sbe.ForceVertexURBEntryReadOffset = true;", iris)
        self.assertIn("sbe.ForceVertexURBEntryReadLength = true;", iris)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for SBE_SWIZ comparison")
    def test_no_varying_sbe_swiz_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        def inherited(filename, kind, name):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"{kind}[@name='{name}']")
            if definition is not None:
                return filename, definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"], kind, name)
                    if found is not None:
                        return found
            return None
        origin, definition = inherited("gen12.xml", "instruction", "3DSTATE_SBE_SWIZ")
        self.assertEqual(origin, "gen8.xml")
        self.assertEqual(int(definition.attrib["length"]), 11)
        origin, detail = inherited("gen12.xml", "struct", "SF_OUTPUT_ATTRIBUTE_DETAIL")
        self.assertEqual(origin, "gen6.xml")
        words, masks = [0] * 11, [0] * 11
        for field in definition.findall("field"):
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            words[start // 32] |= int(field.attrib["default"]) << (start % 32)
            masks[start // 32] |= ((1 << (end - start + 1)) - 1) << (start % 32)
        for group in definition.findall("group"):
            field = group.find("field")
            fields = detail.findall("field") if field.attrib["type"] == "SF_OUTPUT_ATTRIBUTE_DETAIL" else [field]
            for index in range(int(group.attrib["count"])):
                base = int(group.attrib["start"]) + index * int(group.attrib["size"])
                for member in fields:
                    start = base + int(member.attrib["start"])
                    width = int(member.attrib["end"]) - int(member.attrib["start"]) + 1
                    masks[start // 32] |= ((1 << width) - 1) << (start % 32)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["sbe_swiz_words"], words)
        self.assertEqual(actual["sbe_swiz_masks"], masks)
        self.assertEqual((actual["sbe_words"][1] >> 22) & 63, 0)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        body = state[state.index("iris_emit_sbe_swiz(struct"):
                     state.index("static bool\niris_is_drawing_points(")]
        self.assertIn("attr_overrides[16] = {};", body)
        self.assertIn("idx < fs_data->urb_setup_attribs_count", body)
        self.assertIn("sbes.Attribute[i] = attr_overrides[i];", body)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for depth state comparison")
    def test_disabled_depth_stencil_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        root = ET.parse(mesa / "src/intel/genxml/gen12.xml").getroot()
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        for name, prefix, values in (
                ("3DSTATE_WM_DEPTH_STENCIL", "depth", {
                    "Stencil Reference Value Modify Disable": 1,
                    "Stencil Test Mask Modify Disable": 0,
                    "Stencil Write Mask Modify Disable": 0,
                    "Stencil State Modify Disable": 0, "Depth State Modify Disable": 0,
                    "Depth Buffer Write Enable": 0, "Depth Test Enable": 0,
                    "Stencil Buffer Write Enable": 0, "Stencil Test Enable": 0,
                    "Double Sided Stencil Enable": 0,
                    "Backface Stencil Write Mask": 0, "Backface Stencil Test Mask": 0,
                    "Stencil Write Mask": 0, "Stencil Test Mask": 0}),
                ("3DSTATE_DEPTH_BOUNDS", "depth_bounds", {
                    "Depth Bounds Test Value Modify Disable": 0,
                    "Depth Bounds Test Enable Modify Disable": 0,
                    "Depth Bounds Test Enable": 0,
                    "Depth Bounds Test Min Value": 0.0, "Depth Bounds Test Max Value": 1.0})):
            definition = root.find(f"instruction[@name='{name}']")
            self.assertIsNotNone(definition)
            self.assertEqual(int(definition.attrib["length"]), 4)
            words, masks = [0] * 4, [0] * 4
            for field in definition.findall("field"):
                key = field.attrib["name"]
                if key not in values and "default" not in field.attrib:
                    continue
                start, end = int(field.attrib["start"]), int(field.attrib["end"])
                value = values[key] if key in values else int(field.attrib["default"])
                if field.attrib["type"] == "float":
                    value = struct.unpack("<I", struct.pack("<f", value))[0]
                words[start // 32] |= value << (start % 32)
                masks[start // 32] |= ((1 << (end - start + 1)) - 1) << (start % 32)
            self.assertEqual(actual[prefix + "_words"], words)
            self.assertEqual(actual[prefix + "_masks"], masks)
        self.assertEqual(actual["depth_words"][1] & 0x1f, 0)
        self.assertEqual(actual["depth_masks"][1] & ~0x1f, 0)
        self.assertEqual(actual["depth_masks"][3], 0)  # Reference is not modified.
        self.assertEqual(actual["raster_words"][1] & 0x04000001, 0x04000001)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        for assignment in (
                "wmds.StencilReferenceValueModifyDisable = true;",
                "wmds.DepthTestEnable = state->depth_enabled;",
                "wmds.DepthBufferWriteEnable = state->depth_writemask;",
                "wmds.StencilTestEnable = state->stencil[0].enabled;",
                "depth_bounds.DepthBoundsTestEnable = state->depth_bounds_test;"):
            self.assertIn(assignment, state)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for NULL depth buffer comparison")
    def test_null_depth_buffer_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        definition = ET.parse(mesa / "src/intel/genxml/gen12.xml").getroot().find(
            "instruction[@name='3DSTATE_DEPTH_BUFFER']")
        self.assertEqual(int(definition.attrib["length"]), 8)
        values = {
            "Surface Type": "SURFTYPE_NULL", "Surface Format": "D32_FLOAT",
            "Depth Write Enable": 0, "Hierarchical Depth Buffer Enable": 0,
            "Control Surface Enable": 0, "Depth Buffer Compression Enable": 0,
            "Surface Base Address": 0, "MOCS": 6, "Depth": 0,
        }
        packed, known = 0, 0
        for field in definition.findall("field"):
            key = field.attrib["name"]
            if key not in values and "default" not in field.attrib:
                continue
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            value = values[key] if key in values else int(field.attrib["default"])
            if isinstance(value, str):
                value = int(field.find(f"value[@name='{value}']").attrib["value"])
            packed |= value << start
            known |= ((1 << (end - start + 1)) - 1) << start
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["depth_buffer_words"],
                         [(packed >> (32 * i)) & 0xffffffff for i in range(8)])
        self.assertEqual(actual["depth_buffer_masks"],
                         [(known >> (32 * i)) & 0xffffffff for i in range(8)])
        self.assertEqual(actual["depth_buffer_words"][5],
                         (actual["vertex_buffer_words"][0] >> 16) & 0x7f)
        isl = (mesa / "src/intel/isl/isl_emit_depth_stencil.c").read_text()
        self.assertIn("db.SurfaceType = SURFTYPE_NULL;", isl)
        self.assertIn("db.SurfaceFormat = D32_FLOAT;", isl)
        self.assertIn(".MOCS = info->mocs,", isl)
        self.assertEqual(actual["depth_words"][1] & 0x1f, 0)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for stencil/HiZ comparison")
    def test_null_stencil_hiz_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        root = ET.parse(mesa / "src/intel/genxml/gen12.xml").getroot()
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        for name, prefix, length, values in (
                ("3DSTATE_STENCIL_BUFFER", "stencil_buffer", 8, {
                    "Surface Type": "SURFTYPE_NULL", "Surface Base Address": 0,
                    "Stencil Write Enable": 0, "Control Surface Enable": 0,
                    "Stencil Compression Enable": 0, "Depth": 0, "MOCS": 6}),
                ("3DSTATE_HIER_DEPTH_BUFFER", "hiz_buffer", 5, {
                    "Surface Base Address": 0, "MOCS": 6, "Tiled Mode": "NONE",
                    "Hierarchical Depth Buffer Write Thru Enable": 0})):
            definition = root.find(f"instruction[@name='{name}']")
            self.assertEqual(int(definition.attrib["length"]), length)
            packed, known = 0, 0
            for field in definition.findall("field"):
                key = field.attrib["name"]
                if key not in values and "default" not in field.attrib:
                    continue
                start, end = int(field.attrib["start"]), int(field.attrib["end"])
                value = values[key] if key in values else int(field.attrib["default"])
                if isinstance(value, str):
                    value = int(field.find(f"value[@name='{value}']").attrib["value"])
                packed |= value << start
                known |= ((1 << (end - start + 1)) - 1) << start
            self.assertEqual(actual[prefix + "_words"],
                             [(packed >> (32 * i)) & 0xffffffff for i in range(length)])
            self.assertEqual(actual[prefix + "_masks"],
                             [(known >> (32 * i)) & 0xffffffff for i in range(length)])
        self.assertEqual(actual["stencil_buffer_words"][5], actual["depth_buffer_words"][5])
        self.assertEqual((actual["hiz_buffer_words"][1] >> 25) & 127,
                         actual["depth_buffer_words"][5] & 127)
        self.assertEqual(actual["depth_buffer_words"][1] & (1 << 22), 0)
        self.assertEqual(actual["depth_buffer_masks"][5] & 0x7ff00000, 0x7ff00000)
        isl = (mesa / "src/intel/isl/isl_emit_depth_stencil.c").read_text()
        self.assertIn("sb.SurfaceType = SURFTYPE_NULL;", isl)
        self.assertIn("sb.Depth = db.Depth;", isl)
        self.assertIn("hiz.TiledMode = NONE;", isl)
        self.assertIn("if (isl_aux_usage_has_hiz(info->hiz_usage))", isl)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for CLEAR_PARAMS comparison")
    def test_no_hiz_clear_params_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        name = "3DSTATE_CLEAR_PARAMS"
        def inherited(filename):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"instruction[@name='{name}']")
            if definition is not None:
                return filename, definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"])
                    if found is not None:
                        return found
            return None
        origin, definition = inherited("gen12.xml")
        self.assertEqual(origin, "gen8.xml")
        self.assertEqual(int(definition.attrib["length"]), 3)
        values = {"Depth Clear Value": 0.0, "Depth Clear Value Valid": 0}
        words, masks = [0] * 3, [0] * 3
        for field in definition.findall("field"):
            key = field.attrib["name"]
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            value = values[key] if key in values else int(field.attrib["default"])
            if field.attrib["type"] == "float":
                value = struct.unpack("<I", struct.pack("<f", value))[0]
            words[start // 32] |= value << (start % 32)
            masks[start // 32] |= ((1 << (end - start + 1)) - 1) << (start % 32)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["clear_params_words"], words)
        self.assertEqual(actual["clear_params_masks"], masks)
        self.assertEqual(actual["depth_buffer_words"][1] & (1 << 22), 0)
        isl = (mesa / "src/intel/isl/isl_emit_depth_stencil.c").read_text()
        initialization = isl.split("struct GENX(3DSTATE_CLEAR_PARAMS) clear = {", 1)[1]
        self.assertEqual(initialization.split("};", 1)[0].strip(),
                         "GENX(3DSTATE_CLEAR_PARAMS_header),")
        active = initialization.split("if (isl_aux_usage_has_hiz(info->hiz_usage)) {", 1)[1]
        self.assertIn("clear.DepthClearValueValid = true;", active)
        self.assertIn("clear.DepthClearValue = info->depth_clear_value;", active)
        self.assertIn("GENX(3DSTATE_CLEAR_PARAMS_pack)(NULL, dw, &clear);", isl)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for WM comparison")
    def test_constant_color_wm_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        name = "3DSTATE_WM"
        def inherited(filename):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"instruction[@name='{name}']")
            if definition is not None:
                return filename, definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"])
                    if found is not None:
                        return found
            return None
        origin, definition = inherited("gen12.xml")
        self.assertEqual(origin, "gen8.xml")
        self.assertEqual(int(definition.attrib["length"]), 2)
        values = {
            "Point Rasterization Rule": "RASTRULE_UPPER_RIGHT",
            "Line Stipple Enable": 0, "Polygon Stipple Enable": 0,
            "Line Antialiasing Region Width": "1.0 pixels",
            "Line End Cap Antialiasing Region Width": "0.5 pixels",
            "Barycentric Interpolation Mode": 0,
            "Early Depth/Stencil Control": "EDSC_NORMAL",
            "Legacy Diamond Line Rasterization": 0,
            "Legacy Hierarchical Depth Buffer Resolve Enable": 0,
            "Legacy Depth Buffer Resolve Enable": 0,
            "Legacy Depth Buffer Clear Enable": 0, "Statistics Enable": 0,
        }
        words, masks = [0] * 2, [0] * 2
        for field in definition.findall("field"):
            key = field.attrib["name"]
            if key not in values and "default" not in field.attrib:
                continue
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            value = values[key] if key in values else int(field.attrib["default"])
            if isinstance(value, str):
                value = int(field.find(f"value[@name='{value}']").attrib["value"])
            words[start // 32] |= value << (start % 32)
            masks[start // 32] |= ((1 << (end - start + 1)) - 1) << (start % 32)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["wm_words"], words)
        self.assertEqual(actual["wm_masks"], masks)
        self.assertEqual(masks[1] & (3 | (3 << 17) | (3 << 19)), 0)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        for assignment in (
                "wm.LineAntialiasingRegionWidth = _10pixels;",
                "wm.LineEndCapAntialiasingRegionWidth = _05pixels;",
                "wm.PointRasterizationRule = RASTRULE_UPPER_RIGHT;",
                "wm.EarlyDepthStencilControl = EDSC_NORMAL;",
                "if (fs_data->early_fragment_tests)",
                "else if (fs_data->has_side_effects)"):
            self.assertIn(assignment, state)
        host = (ROOT / "i915_tkernel_3d_shader_host.c").read_text()
        self.assertIn("nir_imm_vec4(&b, 1, 0, 0, 1)", host)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for PS_BLEND comparison")
    def test_no_blend_ps_blend_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        name = "3DSTATE_PS_BLEND"
        def inherited(filename):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"instruction[@name='{name}']")
            if definition is not None:
                return filename, definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"])
                    if found is not None:
                        return found
            return None
        origin, definition = inherited("gen12.xml")
        self.assertEqual(origin, "gen9.xml")
        self.assertEqual(int(definition.attrib["length"]), 2)
        values = {
            "Independent Alpha Blend Enable": 0, "Alpha Test Enable": 0,
            "Color Buffer Blend Enable": 0, "Has Writeable RT": 1,
            "Alpha To Coverage Enable": 0,
        }
        words, masks = [0] * 2, [0] * 2
        for field in definition.findall("field"):
            key = field.attrib["name"]
            if key not in values and "default" not in field.attrib:
                continue
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            value = values[key] if key in values else int(field.attrib["default"])
            words[start // 32] |= value << (start % 32)
            masks[start // 32] |= ((1 << (end - start + 1)) - 1) << (start % 32)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["ps_blend_words"], words)
        self.assertEqual(actual["ps_blend_masks"], masks)
        self.assertEqual(masks[1] & 0x1ffffe00, 0)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        for assignment in (
                "pb.AlphaToCoverageEnable = state->alpha_to_coverage;",
                "pb.IndependentAlphaBlendEnable = indep_alpha_blend;",
                "pb.AlphaTestEnable = cso_zsa->alpha_enabled;",
                "pb.HasWriteableRT = has_writeable_rt(cso_blend, fs_info);",
                "return cso_blend->color_write_enables & rt_outputs;"):
            self.assertIn(assignment, state)
        self.assertIn("pb.ColorBufferBlendEnable = (cso_blend->blend_enables & 1)", state)
        host = (ROOT / "i915_tkernel_3d_shader_host.c").read_text()
        self.assertIn("output->data.location = FRAG_RESULT_DATA0;", host)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for BLEND_STATE comparison")
    def test_rgba_no_blend_state_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        def inherited(filename, name):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"struct[@name='{name}']")
            if definition is not None:
                return filename, definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"], name)
                    if found is not None:
                        return found
            return None
        words, masks = [0] * 3, [0] * 3
        for name, offset, length, values in (
                ("BLEND_STATE", 0, 1, {
                    "Color Dither Enable": 0, "Alpha Test Enable": 0,
                    "Alpha To Coverage Dither Enable": 0, "Alpha To One Enable": 0,
                    "Independent Alpha Blend Enable": 0, "Alpha To Coverage Enable": 0}),
                ("BLEND_STATE_ENTRY", 1, 2, {
                    "Write Disable Blue": 0, "Write Disable Green": 0,
                    "Write Disable Red": 0, "Write Disable Alpha": 0,
                    "Color Buffer Blend Enable": 0, "Logic Op Enable": 0,
                    "Pre-Blend Source Only Clamp Enable": 0,
                    "Color Clamp Range": "COLORCLAMP_RTFORMAT",
                    "Pre-Blend Color Clamp Enable": 1,
                    "Post-Blend Color Clamp Enable": 1})):
            origin, definition = inherited("gen12.xml", name)
            self.assertEqual(origin, "gen8.xml")
            self.assertEqual(int(definition.attrib["length"]), length)
            if name == "BLEND_STATE":
                group = definition.find("group")
                self.assertEqual((int(group.attrib["start"]), int(group.attrib["size"]),
                                  int(group.attrib["count"])), (32, 64, 0))
                self.assertEqual(group.find("field").attrib["type"], "BLEND_STATE_ENTRY")
            for field in definition.findall("field"):
                key = field.attrib["name"]
                if key not in values:
                    continue
                start, end = int(field.attrib["start"]), int(field.attrib["end"])
                value = values[key]
                if isinstance(value, str):
                    value = int(field.find(f"value[@name='{value}']").attrib["value"])
                words[offset + start // 32] |= value << (start % 32)
                masks[offset + start // 32] |= ((1 << (end - start + 1)) - 1) << (start % 32)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["blend_state_words"], words)
        self.assertEqual(actual["blend_state_masks"], masks)
        self.assertEqual(words[1] & 15, 0)
        self.assertEqual(masks[1] & 15, 15)
        for state_bit, ps_bit in ((31, 31), (30, 7), (27, 8)):
            self.assertEqual((words[0] >> state_bit) & 1,
                             (actual["ps_blend_words"][1] >> ps_bit) & 1)
        self.assertEqual(words[1] >> 31, (actual["ps_blend_words"][1] >> 29) & 1)
        self.assertEqual((actual["ps_blend_words"][1] >> 30) & 1, 1)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        for assignment in (
                "be.WriteDisableRed   = !(rt->colormask & PIPE_MASK_R);",
                "be.WriteDisableGreen = !(rt->colormask & PIPE_MASK_G);",
                "be.WriteDisableBlue  = !(rt->colormask & PIPE_MASK_B);",
                "be.WriteDisableAlpha = !(rt->colormask & PIPE_MASK_A);",
                "be.PreBlendSourceOnlyClampEnable = false;",
                "be.ColorClampRange = COLORCLAMP_RTFORMAT;",
                "be.PreBlendColorClampEnable = true;",
                "be.PostBlendColorClampEnable = true;",
                "bs.AlphaTestEnable = cso_zsa->alpha_enabled;"):
            self.assertIn(assignment, state)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for blend pointer comparison")
    def test_blend_dynamic_page_pointer_contract(self):
        mesa = Path(MESA)
        name = "3DSTATE_BLEND_STATE_POINTERS"
        def inherited(filename):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"instruction[@name='{name}']")
            if definition is not None:
                return filename, definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"])
                    if found is not None:
                        return found
            return None
        origin, definition = inherited("gen12.xml")
        self.assertEqual(origin, "gen8.xml")
        self.assertEqual(int(definition.attrib["length"]), 2)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        offset = actual["blend_offset"]
        words, masks = [0] * 2, [0] * 2
        for field in definition.findall("field"):
            key = field.attrib["name"]
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            value = (offset >> 6 if key == "Blend State Pointer" else
                     1 if key == "Blend State Pointer Valid" else int(field.attrib["default"]))
            words[start // 32] |= value << (start % 32)
            masks[start // 32] |= ((1 << (end - start + 1)) - 1) << (start % 32)
        self.assertEqual(actual["blend_pointer_words"], words)
        self.assertEqual(actual["blend_pointer_masks"], masks)
        self.assertEqual(actual["blend_payload_state"], actual["blend_state_words"])
        self.assertEqual(actual["blend_payload_masks"], actual["blend_state_masks"])
        self.assertEqual(offset & 63, 0)
        self.assertGreaterEqual(offset, actual["viewport_offset"] + 64)
        self.assertLessEqual(offset + 96, 4096)
        self.assertEqual(actual["dynamic_base"] + offset, actual["blend_address"])
        self.assertEqual(words[1] & ~63, offset)
        self.assertNotEqual(words[1] & ~63, actual["blend_address"])
        base = actual["viewport_base_words"]
        self.assertLessEqual(offset + 96, (base[13] >> 12) * 4096)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        self.assertIn("ptr.BlendStatePointer = blend_offset;", state)
        self.assertIn("ptr.BlendStatePointerValid = true;", state)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for COLOR_CALC comparison")
    def test_color_calc_dynamic_page_pointer_contract(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        def inherited(filename, kind, name):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"{kind}[@name='{name}']")
            if definition is not None:
                return filename, definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"], kind, name)
                    if found is not None:
                        return found
            return None
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        for kind, name, origin_expected, prefix, values in (
                ("struct", "COLOR_CALC_STATE", "gen9.xml", "cc", {
                    "Alpha Test Format": 1, "Round Disable Function Disable": 0,
                    "Alpha Reference Value As FLOAT32": 0.0,
                    "Blend Constant Color Red": 0.0, "Blend Constant Color Green": 0.0,
                    "Blend Constant Color Blue": 0.0, "Blend Constant Color Alpha": 0.0}),
                ("instruction", "3DSTATE_CC_STATE_POINTERS", "gen8.xml", "cc_pointer", {
                    "Color Calc State Pointer Valid": 1,
                    "Color Calc State Pointer": actual["cc_offset"]})):
            origin, definition = inherited("gen12.xml", kind, name)
            self.assertEqual(origin, origin_expected)
            length = 6 if kind == "struct" else 2
            self.assertEqual(int(definition.attrib["length"]), length)
            words, masks = [0] * length, [0] * length
            for field in definition.findall("field"):
                key = field.attrib["name"]
                if key not in values and "default" not in field.attrib:
                    continue
                start, end = int(field.attrib["start"]), int(field.attrib["end"])
                value = values[key] if key in values else int(field.attrib["default"])
                if field.attrib["type"] == "float":
                    value = struct.unpack("<I", struct.pack("<f", value))[0]
                elif field.attrib["type"] == "offset":
                    value >>= start % 32
                words[start // 32] |= value << (start % 32)
                masks[start // 32] |= ((1 << (end - start + 1)) - 1) << (start % 32)
            self.assertEqual(actual[prefix + "_words"], words)
            self.assertEqual(actual[prefix + "_masks"], masks)
        self.assertEqual(actual["cc_payload_state"], actual["cc_words"])
        self.assertEqual(actual["cc_payload_masks"], actual["cc_masks"])
        offset = actual["cc_offset"]
        self.assertEqual(offset & 63, 0)
        self.assertGreaterEqual(offset, actual["blend_offset"] + 96)
        self.assertEqual(actual["dynamic_base"] + offset, actual["cc_address"])
        self.assertEqual(actual["cc_pointer_words"][1] & ~63, offset)
        self.assertLessEqual(offset + 24, (actual["viewport_base_words"][13] >> 12) * 4096)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        for assignment in ("cc.AlphaTestFormat = ALPHATEST_FLOAT32;",
                           "ptr.ColorCalcStatePointer = cc_offset;",
                           "ptr.ColorCalcStatePointerValid = true;"):
            self.assertIn(assignment, state)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for inactive stages comparison")
    def test_inactive_stages_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        def inherited(filename, name):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"instruction[@name='{name}']")
            if definition is not None:
                return filename, definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"], name)
                    if found is not None:
                        return found
            return None
        words, masks = [], []
        for stage, origin_expected, length in (
                ("HS", "gen12.xml", 9), ("TE", "gen9.xml", 4),
                ("DS", "gen12.xml", 11), ("GS", "gen11.xml", 10),
                ("STREAMOUT", "gen8.xml", 5)):
            origin, definition = inherited("gen12.xml", "3DSTATE_" + stage)
            self.assertEqual(origin, origin_expected)
            self.assertEqual(int(definition.attrib["length"]), length)
            packed, known = 0, 0
            disabled = {"TE Enable"} if stage == "TE" else {
                "Enable", "Statistics Enable", "Accesses UAV"}
            if stage == "STREAMOUT":
                disabled = {"SO Function Enable", "SO Statistics Enable",
                            "Rendering Disable", "Force Rendering"}
            for field in definition.findall("field"):
                key = field.attrib["name"]
                if key not in disabled and "default" not in field.attrib:
                    continue
                start, end = int(field.attrib["start"]), int(field.attrib["end"])
                value = 0 if key in disabled else int(field.attrib["default"])
                packed |= value << start
                known |= ((1 << (end - start + 1)) - 1) << start
            words.extend((packed >> (32 * i)) & 0xffffffff for i in range(length))
            masks.extend((known >> (32 * i)) & 0xffffffff for i in range(length))
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["inactive_words"], words)
        self.assertEqual(actual["inactive_masks"], masks)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        unused = state.split(
            "} else {\n         if (stage == MESA_SHADER_TESS_EVAL) {", 1)[1].split(
                "\n   }\n", 1)[0]
        for stage, variable in (("HS", "hs"), ("TE", "te"), ("DS", "ds"), ("GS", "gs")):
            self.assertIn(f"iris_emit_cmd(batch, GENX(3DSTATE_{stage}), {variable});", unused)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for streamout comparison")
    def test_disabled_streamout_contract(self):
        mesa = Path(MESA)
        definition = ET.parse(mesa / "src/intel/genxml/gen8.xml").getroot().find(
            "instruction[@name='3DSTATE_STREAMOUT']")
        force = definition.find("field[@name='Force Rendering']")
        self.assertEqual(int(force.find("value[@name='Force_Off']").attrib["value"]), 2)
        self.assertEqual(int(force.find("value[@name='Force_on']").attrib["value"]), 3)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        words = actual["inactive_words"][34:]
        masks = actual["inactive_masks"][34:]
        self.assertEqual(words, [0x781e0003, 0, 0, 0, 0])
        self.assertEqual(masks, [0xffff00ff, 0xc3800000, 0, 0, 0])
        self.assertEqual(masks[1] & ((1 << 26) | (3 << 27)), 0)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        unused = state.split("if (dirty & IRIS_DIRTY_STREAMOUT) {", 1)[1].split(
            "if (dirty & IRIS_DIRTY_CLIP)", 1)[0]
        self.assertIn("iris_emit_cmd(batch, GENX(3DSTATE_STREAMOUT), sol);", unused)
        self.assertIn("iris_preemption_streamout_wa(ice, batch, true);", unused)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for push allocation comparison")
    def test_push_constant_allocation_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        def inherited(filename, name):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"instruction[@name='{name}']")
            if definition is not None:
                return filename, definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"], name)
                    if found is not None:
                        return found
            return None
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        total_kb = actual["urb_push_bytes"] // 1024
        self.assertEqual(total_kb, 32)
        stage_kb = total_kb // 5
        words, masks, end_kb = [], [], 0
        for index, stage in enumerate(("VS", "HS", "DS", "GS", "PS")):
            origin, definition = inherited("gen12.xml", "3DSTATE_PUSH_CONSTANT_ALLOC_" + stage)
            self.assertEqual(origin, "gen75.xml")
            self.assertEqual(int(definition.attrib["length"]), 2)
            size = total_kb - 4 * stage_kb if index == 4 else stage_kb
            offset = stage_kb * index
            self.assertEqual(offset, end_kb)
            end_kb = offset + size
            values = {"Constant Buffer Size": size, "Constant Buffer Offset": offset}
            packed, known = 0, 0
            for field in definition.findall("field"):
                key = field.attrib["name"]
                start, end = int(field.attrib["start"]), int(field.attrib["end"])
                value = values[key] if key in values else int(field.attrib["default"])
                self.assertLess(value, 1 << (end - start + 1))
                packed |= value << start
                known |= ((1 << (end - start + 1)) - 1) << start
            words.extend((packed >> (32 * i)) & 0xffffffff for i in range(2))
            masks.extend((known >> (32 * i)) & 0xffffffff for i in range(2))
        self.assertEqual(end_kb, total_kb)
        self.assertEqual(actual["push_alloc_words"], words)
        self.assertEqual(actual["push_alloc_masks"], masks)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        allocation = state.split("iris_alloc_push_constants(struct iris_batch *batch)", 1)[1]
        allocation = allocation.split("#if GFX_VERx10 == 125", 1)[0]
        for expression in (
                "devinfo->max_constant_urb_size_kb",
                "const unsigned stage_size = push_constant_kb / 5;",
                "const unsigned frag_size = push_constant_kb - 4 * stage_size;",
                "alloc._3DCommandSubOpcode = 18 + i;",
                "alloc.ConstantBufferOffset = stage_size * i;",
                "alloc.ConstantBufferSize = i == MESA_SHADER_FRAGMENT ? frag_size : stage_size;"):
            self.assertIn(expression, allocation)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for empty constants comparison")
    def test_empty_constant_all_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        definition = ET.parse(mesa / "src/intel/genxml/gen12.xml").getroot().find(
            "instruction[@name='3DSTATE_CONSTANT_ALL']")
        self.assertEqual(int(definition.attrib["length"]), 2)
        values = {"Shader Update Enable": 31, "MOCS": 6,
                  "Pointer Buffer Mask": 0, "Update Mode": 0}
        words, masks = [0, 0], [0, 0]
        for field in definition.findall("field"):
            key = field.attrib["name"]
            if key not in values and "default" not in field.attrib:
                continue
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            value = values[key] if key in values else int(field.attrib["default"])
            words[start // 32] |= value << (start % 32)
            masks[start // 32] |= ((1 << (end - start + 1)) - 1) << (start % 32)
        group = definition.find("group")
        self.assertEqual((int(group.attrib["start"]), int(group.attrib["size"]),
                          int(group.attrib["count"])), (64, 64, 0))
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["constant_words"], words)
        self.assertEqual(actual["constant_masks"], masks)
        self.assertEqual(words[0] & 255, 0)
        self.assertEqual((words[0] >> 8) & 31, 31)
        self.assertEqual(words[1] & 0x800f0000, 0)
        self.assertEqual(words[1] & 127, actual["depth_buffer_words"][5] & 127)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        empty = state.split("if (!push_bos) {", 1)[1].split(
            "const uint32_t n = push_bos->buffer_count;", 1)[0]
        self.assertIn("pc.ShaderUpdateEnable = shader_mask;", empty)
        self.assertIn("pc.MOCS = iris_mocs(NULL, isl_dev, 0);", empty)
        self.assertNotIn("PointerBufferMask =", empty)
        self.assertIn("Wa_16011448509: all address bits are zero", state)
        self.assertIn("emit_push_constant_packet_all(ice, batch, nobuffer_stages, NULL);", state)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for ordinary WM operations")
    def test_no_hiz_operation_or_chromakey_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        def inherited(filename, name):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"instruction[@name='{name}']")
            if definition is not None:
                return filename, definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"], name)
                    if found is not None:
                        return found
            return None
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        for name, prefix, origin_expected, length, disabled in (
                ("3DSTATE_WM_HZ_OP", "hz_op", "gen12.xml", 5, {
                    "Stencil Buffer Resolve Enable",
                    "Full Surface Depth and Stencil Clear",
                    "Pixel Position Offset Enable",
                    "Hierarchical Depth Buffer Resolve Enable",
                    "Depth Buffer Resolve Enable", "Scissor Rectangle Enable",
                    "Depth Buffer Clear Enable", "Stencil Buffer Clear Enable"}),
                ("3DSTATE_WM_CHROMAKEY", "chromakey", "gen8.xml", 2,
                 {"ChromaKey Kill Enable"})):
            origin, definition = inherited("gen12.xml", name)
            self.assertEqual(origin, origin_expected)
            self.assertEqual(int(definition.attrib["length"]), length)
            words, masks = [0] * length, [0] * length
            for field in definition.findall("field"):
                key = field.attrib["name"]
                if key not in disabled and "default" not in field.attrib:
                    continue
                start, end = int(field.attrib["start"]), int(field.attrib["end"])
                value = 0 if key in disabled else int(field.attrib["default"])
                words[start // 32] |= value << (start % 32)
                masks[start // 32] |= ((1 << (end - start + 1)) - 1) << (start % 32)
            self.assertEqual(actual[prefix + "_words"], words)
            self.assertEqual(actual[prefix + "_masks"], masks)
        self.assertEqual(actual["hz_op_masks"][4], 0)
        self.assertEqual(actual["sample_mask_words"][1], 1)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        self.assertIn("iris_emit_cmd(batch, GENX(3DSTATE_WM_CHROMAKEY), foo);", state)
        self.assertIn("iris_emit_cmd(batch, GENX(3DSTATE_WM_HZ_OP), foo);", state)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for direct draw comparison")
    def test_direct_triangle_primitive_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        definition = ET.parse(mesa / "src/intel/genxml/gen12.xml").getroot().find(
            "instruction[@name='3DPRIMITIVE']")
        self.assertEqual(int(definition.attrib["length"]), 7)
        values = {
            "Predicate Enable": 0, "UAV Coherency Required": 0,
            "Indirect Parameter Enable": 0, "Extended Parameters Present": 0,
            "Vertex Access Type": 0, "End Offset Enable": 0,
            "Vertex Count Per Instance": 3, "Start Vertex Location": 0,
            "Instance Count": 1, "Start Instance Location": 0,
            "Base Vertex Location": 0,
        }
        words, masks = [0] * 7, [0] * 7
        for field in definition.findall("field"):
            key = field.attrib["name"]
            if key not in values and "default" not in field.attrib:
                continue
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            value = values[key] if key in values else int(field.attrib["default"])
            words[start // 32] |= value << (start % 32)
            masks[start // 32] |= ((1 << (end - start + 1)) - 1) << (start % 32)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["primitive_words"], words)
        self.assertEqual(actual["primitive_masks"], masks)
        self.assertEqual(words[0] & 255, len(words) - 2)
        self.assertEqual(masks[1] & 63, 0)
        self.assertEqual(actual["topology_words"][1], 4)
        self.assertEqual(words[2] * 4, len(actual["vertex_payload_words"]))
        self.assertEqual(words[2] * 16, actual["vertex_payload_buffer_words"][3])
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        draw = state.split("prim.VertexAccessType = draw->index_size > 0 ? RANDOM : SEQUENTIAL;", 1)[1]
        draw = draw.split("genX(emit_3dprimitive_was)", 1)[0]
        for expression in ("prim.StartInstanceLocation = draw->start_instance;",
                           "prim.InstanceCount = draw->instance_count;",
                           "prim.VertexCountPerInstance = sc->count;",
                           "prim.StartVertexLocation = sc->start;"):
            self.assertIn(expression, draw)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for draw workaround applicability")
    def test_adln_direct_draw_workaround_applicability(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        definitions = json.loads((mesa / "src/intel/dev/mesa_defs.json").read_text())
        for number in ("22014412737", "16014538804", "22018402687"):
            platforms = definitions[number]["mesa_platforms"]
            self.assertIn("INTEL_PLATFORM_DG2_G10", platforms)
            self.assertFalse(any(name.startswith("INTEL_PLATFORM_ADL") for name in platforms))
        for number in ("16011107343", "16013994831"):
            self.assertEqual(
                definitions[number]["mesa_platforms"]["INTEL_PLATFORM_ADL"]["steppings"],
                "all")
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        post = state.split("genX(emit_3dprimitive_was)(", 1)[1].split(
            "\nvoid\ngenX(urb_workaround)", 1)[0]
        self.assertIn("intel_needs_workaround(devinfo, 22014412737)", post)
        self.assertIn("intel_needs_workaround(devinfo, 16014538804)", post)
        self.assertIn("batch->num_3d_primitives_emitted == 3", post)
        self.assertIn('iris_emit_pipe_control_flush(batch, "Wa_16014538804", 0);', post)
        draw = state.split("bool use_predicate = ice->state.predicate", 1)[1].split(
            "iris_upload_dirty_render_state(ice, batch, draw, false);", 1)[0]
        hs_condition = draw.split("if ((INTEL_NEEDS_WA_1306463417", 1)[1]
        self.assertIn("INTEL_NEEDS_WA_16011107343", hs_condition)
        self.assertIn("ice->shaders.prog[MESA_SHADER_TESS_CTRL]", hs_condition)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["primitive_words"], [0x7b000005, 0, 3, 0, 1, 0, 0])
        self.assertEqual(actual["inactive_words"][2] & (1 << 31), 0)
        self.assertEqual(actual["inactive_masks"][2] & (1 << 31), 1 << 31)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for first-draw ordering")
    def test_gen12_first_draw_constant_reemit_order(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        draw = state.split("bool use_predicate = ice->state.predicate", 1)[1].split(
            "genX(emit_3dprimitive_was)(batch, indirect,", 1)[0]
        first = draw.split("if (!batch->contains_draw) {", 1)[1].split(
            "batch->contains_draw = true;", 1)[0]
        self.assertIn("if (GFX_VER == 12)", first)
        for stage in ("VS", "TCS", "TES", "GS", "FS"):
            self.assertIn("IRIS_STAGE_DIRTY_CONSTANTS_" + stage, first)
        self.assertLess(draw.index("flush_vbos(ice, batch);"),
                        draw.index("iris_upload_dirty_render_state(ice, batch, draw, false);"))
        self.assertLess(draw.index("if (!batch->contains_draw)"),
                        draw.index("iris_upload_dirty_render_state(ice, batch, draw, false);"))
        self.assertLess(draw.index("iris_upload_dirty_render_state(ice, batch, draw, false);"),
                        draw.index("iris_emit_cmd(batch, GENX(3DPRIMITIVE), prim)"))
        upload = state.split("if (push_bos.buffer_count == 0) {", 1)[1].split(
            "if (GFX_VER >= 11 && (dirty & IRIS_DIRTY_RENDER_BUFFER))", 1)[0]
        self.assertLess(upload.index("nobuffer_stages |= 1 << stage;"),
                        upload.index("emit_push_constant_packet_all(ice, batch, nobuffer_stages, NULL);"))
        self.assertIn("Wa_16011448509: all address bits are zero", upload)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual((actual["constant_words"][0] >> 8) & 31, 31)
        self.assertEqual(actual["constant_words"][1] & 0x800f0000, 0)
        self.assertEqual(actual["render_bundle_verified"], 1)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for PIPE_CONTROL splitting")
    def test_mesa_flush_invalidate_end_of_pipe_split(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        context = (mesa / "src/gallium/drivers/iris/iris_context.h").read_text()
        flags = context[context.index("enum pipe_control_flags"):
                        context.index("#define PIPE_CONTROL_L3_RO_INVALIDATE_BITS")]
        control = (mesa / "src/gallium/drivers/iris/iris_pipe_control.c").read_text()
        helpers = control[control.index("void\niris_emit_pipe_control_flush("):
                          control.index("/**\n * Emits appropriate flushes")]
        harness = r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
struct iris_bo { unsigned unused; };
struct iris_batch;
struct screen {
    struct { void (*emit_raw_pipe_control)(struct iris_batch *, const char *,
        uint32_t, struct iris_bo *, uint32_t, uint64_t); } vtbl;
    struct { struct iris_bo *bo; uint32_t offset; } workaround_address;
};
struct iris_batch { struct screen *screen; };
static struct { uint32_t flags, offset; struct iris_bo *bo; uint64_t imm; } calls[2];
static unsigned count;
static void raw(struct iris_batch *batch, const char *reason, uint32_t flags,
                struct iris_bo *bo, uint32_t offset, uint64_t imm) {
    assert(batch && reason && count < 2);
    calls[count].flags = flags; calls[count].bo = bo;
    calls[count].offset = offset; calls[count].imm = imm; count++;
}
void iris_emit_end_of_pipe_sync(struct iris_batch *, const char *, uint32_t);
'''
        main = r'''
int main(void) {
    struct iris_bo bo = {0};
    struct screen screen = {{raw}, {&bo, 64}};
    struct iris_batch batch = {&screen};
    const uint32_t flushes[] = {PIPE_CONTROL_DEPTH_CACHE_FLUSH,
        PIPE_CONTROL_DATA_CACHE_FLUSH, PIPE_CONTROL_TILE_CACHE_FLUSH,
        PIPE_CONTROL_FLUSH_HDC, PIPE_CONTROL_UNTYPED_DATAPORT_CACHE_FLUSH,
        PIPE_CONTROL_RENDER_TARGET_FLUSH};
    const uint32_t invalidates[] = {PIPE_CONTROL_STATE_CACHE_INVALIDATE,
        PIPE_CONTROL_CONST_CACHE_INVALIDATE, PIPE_CONTROL_VF_CACHE_INVALIDATE,
        PIPE_CONTROL_TEXTURE_CACHE_INVALIDATE, PIPE_CONTROL_INSTRUCTION_INVALIDATE};
    unsigned f, v, stall, i, cases = 0;
    for (f = 0; f < 64; f++) for (v = 0; v < 32; v++)
        for (stall = 0; stall < 2; stall++) {
            uint32_t flags = stall ? PIPE_CONTROL_CS_STALL : 0;
            for (i = 0; i < 6; i++) if (f & (1U << i)) flags |= flushes[i];
            for (i = 0; i < 5; i++) if (v & (1U << i)) flags |= invalidates[i];
            count = 0;
            iris_emit_pipe_control_flush(&batch, "test", flags);
            assert(count == (f && v ? 2U : 1U));
            if (f && v) {
                assert(calls[0].flags == ((flags & PIPE_CONTROL_CACHE_FLUSH_BITS) |
                    PIPE_CONTROL_CS_STALL | PIPE_CONTROL_WRITE_IMMEDIATE));
                assert(calls[0].bo == &bo && calls[0].offset == 64 && calls[0].imm == 0);
                assert(calls[1].flags == (flags &
                    ~(PIPE_CONTROL_CACHE_FLUSH_BITS | PIPE_CONTROL_CS_STALL)));
                assert(calls[1].bo == NULL && calls[1].offset == 0 && calls[1].imm == 0);
            } else {
                assert(calls[0].flags == flags && calls[0].bo == NULL);
            }
            cases++;
        }
    count = 0;
    iris_emit_end_of_pipe_sync(&batch, "render result", PIPE_CONTROL_RENDER_TARGET_FLUSH);
    assert(count == 1 && calls[0].bo == &bo && calls[0].offset == 64 && calls[0].imm == 0);
    assert(calls[0].flags == (PIPE_CONTROL_RENDER_TARGET_FLUSH |
        PIPE_CONTROL_CS_STALL | PIPE_CONTROL_WRITE_IMMEDIATE));
    assert(cases == 4096);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "pipe_control_reference.c"
            executable = Path(directory) / "pipe_control_reference"
            source.write_text(harness + flags + helpers + main)
            subprocess.run(["cc", "-std=gnu99", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=undefined", str(source), "-o", str(executable)], check=True)
            subprocess.run([str(executable)], check=True)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for visibility dependencies")
    def test_vf_l3_invalidation_and_render_visibility_reference(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        raw = state.split("iris_emit_raw_pipe_control(struct iris_batch *batch,", 1)[1]
        self.assertIn("if (flags & PIPE_CONTROL_VF_CACHE_INVALIDATE)\n"
                      "      flags |= PIPE_CONTROL_L3_READ_ONLY_CACHE_INVALIDATE;", raw)
        control = (mesa / "src/gallium/drivers/iris/iris_pipe_control.c").read_text()
        self.assertIn("[IRIS_DOMAIN_VF_READ] = PIPE_CONTROL_VF_CACHE_INVALIDATE,", control)
        self.assertIn("[IRIS_DOMAIN_RENDER_WRITE] = PIPE_CONTROL_RENDER_TARGET_FLUSH,", control)
        self.assertIn("[IRIS_DOMAIN_RENDER_WRITE] = PIPE_CONTROL_TILE_CACHE_FLUSH,", control)
        definition = ET.parse(mesa / "src/intel/genxml/gen12.xml").getroot().find(
            "instruction[@name='PIPE_CONTROL']")
        for name, start in (("L3 Read Only Cache Invalidation Enable", 10),
                            ("VF Cache Invalidation Enable", 36),
                            ("Render Target Cache Flush Enable", 44),
                            ("Command Streamer Stall Enable", 52),
                            ("Tile Cache Flush Enable", 60)):
            self.assertEqual(int(definition.find(f"field[@name='{name}']").attrib["start"]), start)
        post = definition.find("field[@name='Post Sync Operation']")
        self.assertEqual(int(post.find("value[@name='Write Immediate Data']").attrib["value"]), 1)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for completion post-sync")
    def test_completion_post_sync_gen12_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        definition = ET.parse(mesa / "src/intel/genxml/gen12.xml").getroot().find(
            "instruction[@name='PIPE_CONTROL']")
        self.assertEqual(int(definition.attrib["length"]), 6)
        fields = {field.attrib["name"]: field for field in definition.findall("field")}
        self.assertEqual((fields["Address"].attrib["start"],
                          fields["Address"].attrib["end"]), ("66", "111"))
        self.assertEqual((fields["Immediate Data"].attrib["start"],
                          fields["Immediate Data"].attrib["end"]), ("128", "191"))
        self.assertEqual(fields["Destination Address Type"].find(
            "value[@name='PPGTT']").attrib["value"], "0")
        for address in (0x0231C000, 0x0431C000):
            for seqno in (0, 1, 5, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF):
                values = {name: int(field.attrib["default"])
                          for name, field in fields.items() if "default" in field.attrib}
                values.update({"Render Target Cache Flush Enable": 1,
                               "Tile Cache Flush Enable": 1,
                               "Command Streamer Stall Enable": 1,
                               "Post Sync Operation": int(fields["Post Sync Operation"].find(
                                   "value[@name='Write Immediate Data']").attrib["value"]),
                               "Destination Address Type": 0,
                               "Address": address >> 2, "Immediate Data": seqno})
                packed = 0
                for name, value in values.items():
                    field = fields[name]
                    start, end = int(field.attrib["start"]), int(field.attrib["end"])
                    self.assertLess(value, 1 << (end - start + 1))
                    packed |= value << start
                words = [(packed >> (32 * i)) & 0xFFFFFFFF for i in range(6)]
                self.assertEqual(words, [0x7A000004, 0x10105000, address, 0, seqno, 0])

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for raw post-sync workarounds")
    def test_adln_raw_post_sync_pipeline_workarounds(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        context = (mesa / "src/gallium/drivers/iris/iris_context.h").read_text()
        flags = context[context.index("enum pipe_control_flags"):
                        context.index("#define PIPE_CONTROL_GRAPHICS_BITS")]
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        helpers = state[state.index("static unsigned\nflags_to_post_sync_op("):
                        state.index("#if GFX_VER == 9\n/**\n * Preemption")]
        # Record fields from the actual raw helper, not a second implementation
        # of its flag transforms. Command packing and BO tracking remain stubs.
        names = sorted(set(re.findall(r"\bpc\.(\w+)", helpers)) -
                       {"Address", "ImmediateData", "PostSyncOperation"})
        packet = "struct packet {\n" + "\n".join(f"bool {name};" for name in names)
        packet += "\nuint32_t PostSyncOperation; uint64_t Address, ImmediateData;\n};\n"
        harness = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <inttypes.h>
#define GFX_VER 12
#define GFX_VERx10 120
#define INTEL_NEEDS_WA_1409600907 1
#define INTEL_NEEDS_WA_14010840176 1
#define UNUSED __attribute__((unused))
#define INTEL_DEBUG(x) 0
#define NoWrite 0
#define WriteImmediateData 1
#define WritePSDepthCount 2
#define WriteTimestamp 3
#define NoLRIOperation 0
#define IRIS_BATCH_RENDER 0
#define IRIS_BATCH_COMPUTE 1
#define IRIS_BATCH_BLITTER 2
#define IRIS_DOMAIN_OTHER_WRITE 0
struct intel_device_info { unsigned gt; };
struct iris_bo { uint64_t address; };
struct screen {
    const struct intel_device_info *devinfo;
    struct { struct iris_bo *bo; uint32_t offset; } workaround_address;
};
struct iris_batch { struct screen *screen; unsigned name; };
static bool intel_device_info_is_adln(const struct intel_device_info *devinfo) {
    return devinfo != NULL;
}
#define intel_needs_workaround(info, number) false
#define batch_emit_fast_color_dummy_blit(batch) ((void)0)
#define batch_mark_sync_for_pipe_control(batch, flags) ((void)0)
#define iris_batch_sync_region_start(batch) ((void)0)
#define iris_batch_sync_region_end(batch) ((void)0)
#define trace_intel_begin_stall(trace) ((void)0)
#define trace_intel_end_stall(...) ((void)0)
#define util_bitcount(value) __builtin_popcount(value)
static uint64_t rw_bo(struct iris_bo *bo, uint32_t offset, unsigned domain) {
    assert(domain == IRIS_DOMAIN_OTHER_WRITE);
    return bo ? bo->address + offset : 0;
}
'''
        emission = r'''
static struct packet calls[3];
static unsigned count;
static void capture(struct packet packet) {
    assert(count < 3); calls[count++] = packet;
}
#define iris_emit_cmd(batch, cmd, pc) \
    for (struct packet pc = {0}, *once = &pc; once; capture(pc), once = NULL)
'''
        completion_fields = {"RenderTargetCacheFlushEnable", "TileCacheFlushEnable",
                             "CommandStreamerStallEnable"}
        assertions = "static void check_completion_fields(const struct packet *pc) {\n"
        assertions += "\n".join(
            f"assert(pc->{name} == {'true' if name in completion_fields else 'false'});"
            for name in names)
        assertions += "\n}\n"
        main = r'''
int main(void) {
    const struct intel_device_info devinfo = {1};
    struct iris_bo bo = {0x0231C000ULL};
    struct screen screen = {&devinfo, {&bo, 64}};
    struct iris_batch batch = {&screen, IRIS_BATCH_RENDER};
    const uint32_t seqnos[] = {0, 1, 5, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF};
    const uint32_t flags = PIPE_CONTROL_RENDER_TARGET_FLUSH |
        PIPE_CONTROL_TILE_CACHE_FLUSH | PIPE_CONTROL_CS_STALL |
        PIPE_CONTROL_WRITE_IMMEDIATE;
    for (unsigned pipeline = 0; pipeline < 2; pipeline++) {
        batch.name = pipeline ? IRIS_BATCH_COMPUTE : IRIS_BATCH_RENDER;
        for (unsigned s = 0; s < sizeof(seqnos) / sizeof(seqnos[0]); s++) {
            count = 0;
            iris_emit_raw_pipe_control(&batch, "completion", flags, &bo, 0, seqnos[s]);
            assert(count == (pipeline ? 2U : 1U));
            const struct packet *pc = &calls[count - 1];
            check_completion_fields(pc);
            assert(pc->RenderTargetCacheFlushEnable && pc->TileCacheFlushEnable);
            assert(pc->CommandStreamerStallEnable && pc->PostSyncOperation == 1);
            assert(pc->Address == bo.address && pc->ImmediateData == seqnos[s]);
            assert(!pc->HDCPipelineFlushEnable && !pc->DepthStallEnable);
            assert(!pc->VFCacheInvalidationEnable && !pc->StateCacheInvalidationEnable);
            if (pipeline) {
                assert(calls[0].CommandStreamerStallEnable);
                assert(calls[0].PostSyncOperation == NoWrite && calls[0].Address == 0);
                assert(!calls[0].RenderTargetCacheFlushEnable &&
                       !calls[0].TileCacheFlushEnable);
            }
        }
    }
    batch.name = IRIS_BATCH_RENDER;
    count = 0;
    iris_emit_raw_pipe_control(&batch, "Stall for binder realloc",
        PIPE_CONTROL_CS_STALL, NULL, 0, 0);
    assert(count == 1 && calls[0].CommandStreamerStallEnable);
    assert(calls[0].PostSyncOperation == NoWrite && calls[0].Address == 0 &&
           !calls[0].StallAtPixelScoreboard && !calls[0].HDCPipelineFlushEnable &&
           !calls[0].RenderTargetCacheFlushEnable && !calls[0].DepthCacheFlushEnable);
    count = 0;
    iris_emit_raw_pipe_control(&batch, "PIPELINE_SELECT flush",
        PIPE_CONTROL_CS_STALL | PIPE_CONTROL_FLUSH_HDC |
        PIPE_CONTROL_UNTYPED_DATAPORT_CACHE_FLUSH, NULL, 0, 0);
    assert(count == 1 && calls[0].HDCPipelineFlushEnable &&
           calls[0].CommandStreamerStallEnable);
    assert(calls[0].PostSyncOperation == NoWrite && calls[0].Address == 0 &&
           !calls[0].RenderTargetCacheFlushEnable && !calls[0].DepthCacheFlushEnable);
    count = 0;
    iris_emit_raw_pipe_control(&batch, "ISP invalidate at batch end",
        PIPE_CONTROL_INDIRECT_STATE_POINTERS_DISABLE |
        PIPE_CONTROL_STALL_AT_SCOREBOARD | PIPE_CONTROL_CS_STALL, NULL, 0, 0);
    assert(count == 1 && calls[0].IndirectStatePointersDisable &&
           calls[0].StallAtPixelScoreboard && calls[0].CommandStreamerStallEnable);
    assert(calls[0].PostSyncOperation == NoWrite && calls[0].Address == 0 &&
           calls[0].ImmediateData == 0 && !calls[0].RenderTargetCacheFlushEnable);
    count = 0;
    iris_emit_raw_pipe_control(&batch, "RT BTI change",
        PIPE_CONTROL_RENDER_TARGET_FLUSH | PIPE_CONTROL_STALL_AT_SCOREBOARD,
        NULL, 0, 0);
    assert(count == 1 && calls[0].RenderTargetCacheFlushEnable &&
           calls[0].StallAtPixelScoreboard);
    assert(!calls[0].CommandStreamerStallEnable &&
           calls[0].PostSyncOperation == NoWrite && calls[0].Address == 0 &&
           calls[0].ImmediateData == 0 && !calls[0].TileCacheFlushEnable);
    count = 0;
    iris_emit_raw_pipe_control(&batch, "depth", PIPE_CONTROL_DEPTH_CACHE_FLUSH,
                              NULL, 0, 0);
    assert(count == 1 && calls[0].DepthCacheFlushEnable && calls[0].DepthStallEnable);
    count = 0;
    iris_emit_raw_pipe_control(&batch, "constant", PIPE_CONTROL_CONST_CACHE_INVALIDATE,
                              NULL, 0, 0);
    assert(count == 1 && !calls[0].ConstantCacheInvalidationEnable &&
           calls[0].HDCPipelineFlushEnable && calls[0].StateCacheInvalidationEnable);
    count = 0;
    iris_emit_raw_pipe_control(&batch, "vertex", PIPE_CONTROL_VF_CACHE_INVALIDATE,
                              NULL, 0, 0);
    assert(count == 1 && calls[0].VFCacheInvalidationEnable &&
           calls[0].L3ReadOnlyCacheInvalidationEnable);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "raw_pipe_control.c"
            executable = Path(directory) / "raw_pipe_control"
            source.write_text(harness + flags + packet + emission + assertions + helpers + main)
            subprocess.run(["cc", "-std=gnu99", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=undefined", str(source), "-o", str(executable)], check=True)
            subprocess.run([str(executable)], check=True)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for RT BTI ordering")
    def test_rt_binding_change_flush_order(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        start = state.index("/* Wa_1604061319")
        end = state.index("if (dirty & IRIS_DIRTY_MULTISAMPLE)", start)
        upload = state[start:end]
        markers = ("emit_push_constant_packet_all(ice, batch, nobuffer_stages, NULL)",
                   "iris_emit_cmd(batch, GENX(3DSTATE_BINDING_TABLE_POINTERS_VS), ptr)",
                   'iris_emit_pipe_control_flush(batch, "workaround: RT BTI change [draw]"',
                   "iris_populate_binding_table(ice, batch, stage, false)")
        positions = [upload.index(marker) for marker in markers]
        self.assertEqual(positions, sorted(positions))
        change = upload.split("if (GFX_VER >= 11 && (dirty & IRIS_DIRTY_RENDER_BUFFER))", 1)[1]
        self.assertIn("PIPE_CONTROL_RENDER_TARGET_FLUSH |\n"
                      "                                   PIPE_CONTROL_STALL_AT_SCOREBOARD", change)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["rt_change_words"], [0x7a000004, 0x1002, 0, 0, 0, 0])

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for batch end ordering")
    def test_gen12_batch_end_state_and_fence_order(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        batch = (mesa / "src/gallium/drivers/iris/iris_batch.c").read_text()
        finish = batch.split("iris_finish_batch(struct iris_batch *batch)", 1)[1]
        finish = finish.split("static bool\nreplace_kernel_ctx", 1)[0]
        self.assertIn("devinfo->ver == 12 && batch->name == IRIS_BATCH_RENDER", finish)
        markers = ('"ISP invalidate at batch end"',
                   "PIPE_CONTROL_INDIRECT_STATE_POINTERS_DISABLE",
                   "finish_seqno(batch);", "map[0] = (0xA << 23);")
        positions = [finish.index(marker) for marker in markers]
        self.assertEqual(positions, sorted(positions))
        fine = (mesa / "src/gallium/drivers/iris/iris_fine_fence.c").read_text()
        flags = fine.split("unsigned pc =", 1)[1].split(";", 1)[0]
        for name in ("WRITE_IMMEDIATE", "RENDER_TARGET_FLUSH", "TILE_CACHE_FLUSH",
                     "DEPTH_CACHE_FLUSH", "DATA_CACHE_FLUSH"):
            self.assertIn("PIPE_CONTROL_" + name, flags)
        definition = ET.parse(mesa / "src/intel/genxml/gen12.xml").getroot().find(
            "instruction[@name='PIPE_CONTROL']")
        values = {"Indirect State Pointers Disable": 1,
                  "Stall At Pixel Scoreboard": 1, "Command Streamer Stall Enable": 1}
        packed = 0
        for field in definition.findall("field"):
            name = field.attrib["name"]
            value = values.get(name, int(field.attrib.get("default", "0")))
            packed |= value << int(field.attrib["start"])
        self.assertEqual([(packed >> (32 * i)) & 0xFFFFFFFF for i in range(6)],
                         [0x7A000004, 0x00100202, 0, 0, 0, 0])

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for pipeline startup")
    def test_gen12_render_pipeline_startup_reference(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        for generation, parent in (("gen12.xml", "gen11.xml"), ("gen11.xml", "gen9.xml")):
            root = ET.parse(mesa / "src/intel/genxml" / generation).getroot()
            imported = root.find(f"import[@name='{parent}']")
            self.assertIsNotNone(imported)
            self.assertIsNone(imported.find("exclude[@name='PIPELINE_SELECT']"))
            self.assertIsNone(root.find("instruction[@name='PIPELINE_SELECT']"))
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        select = state.split("emit_pipeline_select(struct iris_batch *batch,", 1)[1]
        select = select.split("init_glk_barrier_mode(", 1)[0]
        self.assertIn("PIPE_CONTROL_CS_STALL |\n"
                      "                                   PIPE_CONTROL_FLUSH_HDC", select)
        self.assertLess(select.index('"PIPELINE_SELECT flush"'),
                        select.index("iris_emit_cmd(batch, GENX(PIPELINE_SELECT), sel)"))
        self.assertIn("sel.MaskBits = GFX_VER == 12 ? 0x13 : 0x3;", select)
        self.assertIn("sel.MediaSamplerDOPClockGateEnable = true;", select)
        init = state.split("iris_init_render_context(struct iris_batch *batch)", 1)[1]
        init = init.split("iris_init_compute_context(", 1)[0]
        markers = ("emit_pipeline_select(batch, _3D);", "toggle_protected(batch);",
                   "iris_emit_l3_config(batch, batch->screen->l3_config_3d);",
                   "init_state_base_address(batch);", "iris_init_common_context(batch);")
        positions = [init.index(marker) for marker in markers]
        self.assertEqual(positions, sorted(positions))
        for marker in ("GENX(CS_DEBUG_MODE2)", "GENX(FF_MODE2)", "GENX(HIZ_CHICKEN)"):
            self.assertIn(marker, init)
        raw = state.split("iris_emit_raw_pipe_control(struct iris_batch *batch,", 1)[1]
        self.assertIn("#if GFX_VERx10 >= 125\n      pc.UntypedDataPortCacheFlushEnable", raw)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for shader kernel pointers")
    def test_shader_fragment_kernel_offsets_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        words, masks = actual["shader_fragment_words"], actual["shader_fragment_masks"]
        self.assertEqual(len(words), 23)
        self.assertEqual(len(masks), 23)
        for offset, header, length in ((0, 0x78100007, 9), (9, 0x7820000a, 12),
                                       (21, 0x784f0000, 2)):
            self.assertEqual(words[offset], header)
            self.assertEqual((header & 0xff) + 2, length)
        for filename, command, base, field_name, value in (
                ("gen11.xml", "3DSTATE_VS", 0, "Kernel Start Pointer", 0),
                ("gen12.xml", "3DSTATE_PS", 9, "Kernel Start Pointer 0", 128),
                ("gen12.xml", "3DSTATE_PS", 9, "Kernel Start Pointer 1", 0),
                ("gen12.xml", "3DSTATE_PS", 9, "Kernel Start Pointer 2", 192)):
            definition = ET.parse(mesa / "src/intel/genxml" / filename).getroot().find(
                f"instruction[@name='{command}']")
            field = definition.find(f"field[@name='{field_name}']")
            self.assertEqual(field.attrib["type"], "offset")
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            self.assertEqual(start % 32, 6)
            self.assertEqual(end - start + 1, 58)
            self.assertEqual(value & 63, 0)
            packed = (value >> 6) << start
            mask = ((1 << (end - start + 1)) - 1) << start
            index = base + start // 32
            self.assertEqual(words[index:index+2],
                             [(packed >> (32*i)) & 0xffffffff
                              for i in range(start // 32, end // 32 + 1)])
            self.assertEqual(masks[index:index+2],
                             [(mask >> (32*i)) & 0xffffffff
                              for i in range(start // 32, end // 32 + 1)])
        self.assertEqual(words[19] - words[10], 64)
        self.assertEqual(words[10] & 0xfffff000, 0)
        self.assertEqual(words[21:23], actual["ps_extra_words"])

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for vertex command headers")
    def test_vertex_fragment_packet_boundaries(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        words, masks = actual["vertex_fragment_words"], actual["vertex_fragment_masks"]
        self.assertEqual(len(words), 20)
        self.assertEqual(len(masks), 20)
        end = 0
        for offset, header, length in ((0, 0x78080003, 5), (5, 0x78090001, 3),
                                       (8, 0x78490001, 3), (11, 0x784a0000, 2),
                                       (13, 0x78560001, 3), (16, 0x784b0000, 2),
                                       (18, 0x780c0000, 2)):
            self.assertEqual(offset, end)
            self.assertEqual(words[offset], header)
            self.assertEqual((header & 0xff) + 2, length)
            end = offset + length
        self.assertEqual(end, 20)
        self.assertEqual(words[1:5], actual["vertex_payload_buffer_words"])
        self.assertEqual(words[6:8], actual["vertex_element_words"])
        self.assertEqual(words[2:5], [0x0201b040, 0, 48])
        self.assertEqual(words[17], 4)
        for name, offset, entry_length in (("3DSTATE_VERTEX_BUFFERS", 0, 4),
                                           ("3DSTATE_VERTEX_ELEMENTS", 5, 2)):
            def inherited(filename):
                root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
                direct = root.find(f"instruction[@name='{name}']")
                if direct is not None:
                    return filename, direct
                for imported in root.findall("import"):
                    if imported.find(f"exclude[@name='{name}']") is None:
                        found = inherited(imported.attrib["name"])
                        if found is not None:
                            return found
                return None
            origin, definition = inherited("gen12.xml")
            self.assertEqual(origin, "gen4.xml")
            packed, mask = 0, 0
            for field in definition.findall("field"):
                start, end = int(field.attrib["start"]), int(field.attrib["end"])
                value = int(field.attrib["default"])
                if field.attrib["name"] == "DWord Length":
                    value = 1 + entry_length - 2
                packed |= value << start
                mask |= ((1 << (end - start + 1)) - 1) << start
            self.assertEqual(words[offset], packed)
            self.assertEqual(masks[offset], mask)
            self.assertEqual(int(definition.find("group").attrib["size"]), entry_length * 32)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for binding fragment")
    def test_binding_fragment_packet_boundaries(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        words, masks = actual["binding_fragment_words"], actual["binding_fragment_masks"]
        self.assertEqual(len(words), 30)
        self.assertEqual(len(masks), 30)
        packets = [(0, 0x7a000004, 6), (6, 0x79190002, 4)]
        packets += [(10 + 2*i, 0x79120000 + (i << 16), 2) for i in range(5)]
        packets += [(20, 0x786d1f00, 2), (22, 0x782a0000, 2),
                    (24, 0x7a000004, 6)]
        end = 0
        for offset, header, length in packets:
            self.assertEqual(offset, end)
            self.assertEqual(words[offset], header)
            self.assertEqual((header & 0xff) + 2, length)
            end = offset + length
        self.assertEqual(end, 30)
        self.assertEqual(words[1:6], [0x100000, 0, 0, 0, 0])
        self.assertEqual(words[6:10], actual["pool_words"])
        self.assertEqual(words[10:20], actual["push_alloc_words"])
        self.assertEqual(words[20:22], actual["constant_words"])
        self.assertEqual(words[22:24], actual["pointer_words"])
        self.assertEqual(words[24:30], actual["rt_change_words"])
        source = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        binder = source.split("iris_update_binder_address(struct iris_batch *batch,", 1)[1]
        binder = binder.split("/* Use STATE_BASE_ADDRESS on older platforms */", 1)[0]
        self.assertLess(binder.index('"Stall for binder realloc"'),
                        binder.index("GENX(3DSTATE_BINDING_TABLE_POOL_ALLOC)"))
        self.assertIn("PIPE_CONTROL_CS_STALL);", binder)
        self.assertIn("batch->name == IRIS_BATCH_COMPUTE", binder)
        alloc = source.index("3DSTATE_PUSH_CONSTANT_ALLOC_VS")
        self.assertLess(alloc, source.index("3DSTATE_CONSTANT_ALL", alloc))
        definition = ET.parse(mesa / "src/intel/genxml/gen12.xml").getroot().find(
            "instruction[@name='PIPE_CONTROL']")
        packed = 0
        for field in definition.findall("field"):
            name = field.attrib["name"]
            start = int(field.attrib["start"])
            if name == "Command Streamer Stall Enable":
                value = 1
            else:
                value = int(field.attrib.get("default", "0"))
            packed |= value << start
        self.assertEqual([(packed >> (32*i)) & 0xffffffff for i in range(6)], words[:6])

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for finish fragment")
    def test_finish_fragment_packet_boundaries(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        words, masks = actual["finish_words"], actual["finish_masks"]
        self.assertEqual(len(words), 20)
        self.assertEqual(len(masks), 20)
        self.assertEqual(words[:7], actual["primitive_words"])
        self.assertEqual(masks[:7], actual["primitive_masks"])
        end = 0
        for offset, header, length in ((0, 0x7b000005, 7), (7, 0x7a000004, 6),
                                       (13, 0x7a000004, 6), (19, 0x05000000, 1)):
            self.assertEqual(offset, end)
            self.assertEqual(words[offset], header)
            if length != 1:
                self.assertEqual((header & 0xff) + 2, length)
            end = offset + length
        self.assertEqual(end, 20)
        self.assertEqual(words[8], 0x00100202)
        self.assertEqual(words[14:19], [0x10105000, 0x0431c000, 0, 5, 0])
        gen12 = ET.parse(mesa / "src/intel/genxml/gen12.xml").getroot()
        self.assertIsNone(gen12.find("instruction[@name='MI_BATCH_BUFFER_END']"))
        imported = gen12.find("import[@name='gen11.xml']")
        self.assertIsNotNone(imported)
        self.assertIsNone(imported.find("exclude[@name='MI_BATCH_BUFFER_END']"))
        definition = ET.parse(mesa / "src/intel/genxml/gen11.xml").getroot().find(
            "instruction[@name='MI_BATCH_BUFFER_END']")
        self.assertEqual(int(definition.attrib["length"]), 1)
        packed, mask = 0, 0
        for field in definition.findall("field"):
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            packed |= int(field.attrib.get("default", "0")) << start
            mask |= ((1 << (end - start + 1)) - 1) << start
        self.assertEqual(words[19], packed)
        self.assertEqual(masks[19], mask)
        self.assertEqual(words[19] & 1, 0)  # End Context is not batch termination.

    def test_startup_fragment_packet_boundaries(self):
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        words, masks = actual["startup_words"], actual["startup_masks"]
        self.assertEqual(len(words), 59)
        self.assertEqual(len(masks), 59)
        expected = [(0, 0x7a000204, 6), (6, 0x69041310, 1),
                    (7, 0x11000001, 3), (10, 0x7a000004, 6),
                    (16, 0x61010014, 22), (38, 0x7a000204, 6)]
        expected += [(offset, 0x11000001, 3) for offset in range(44, 59, 3)]
        end = 0
        for offset, header, length in expected:
            self.assertEqual(offset, end)
            self.assertEqual(words[offset], header)
            if length != 1:
                self.assertEqual((header & 0xff) + 2, length)
            end = offset + length
        self.assertEqual(end, 59)
        self.assertEqual(words[8:10], [0xb134, 0xb0000040])
        self.assertEqual(words[45:47], [0x7008, 0x04000400])
        self.assertEqual(words[22], actual["dynamic_base"] | 0x61)
        self.assertEqual(words[12], actual["scratch_address"])
        self.assertEqual(words[40], actual["scratch_address"] + 64)
        self.assertEqual(masks[16:38], actual["viewport_base_masks"])
        self.assertTrue(any(mask == 0 for mask in masks[16:38]))

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for context LRI packets")
    def test_context_lri_packets_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        definition = ET.parse(mesa / "src/intel/genxml/gen11.xml").getroot().find(
            "instruction[@name='MI_LOAD_REGISTER_IMM']")
        self.assertEqual(int(definition.attrib["length"]), 3)
        gen12 = ET.parse(mesa / "src/intel/genxml/gen12.xml").getroot()
        self.assertIsNone(gen12.find("instruction[@name='MI_LOAD_REGISTER_IMM']"))
        imported = gen12.find("import[@name='gen11.xml']")
        self.assertIsNotNone(imported)
        self.assertIsNone(imported.find("exclude[@name='MI_LOAD_REGISTER_IMM']"))
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        registers = actual["context_registers"][:1] + [actual["mode_register"]] + \
            actual["context_registers"][1:]
        data = actual["context_values"][:1] + actual["mode_words"] + \
            actual["context_values"][1:]
        data_masks = actual["context_masks"][:1] + actual["mode_masks"] + \
            actual["context_masks"][1:]
        for i, (register, value, data_mask) in enumerate(zip(registers, data, data_masks)):
            values = {"Byte Write Disables": 0, "Add CS MMIO Start Offset": 0,
                      "Register Offset": register, "Data DWord": value}
            packed, mask = 0, 0
            for field in definition.findall("field"):
                name = field.attrib["name"]
                start, end = int(field.attrib["start"]), int(field.attrib["end"])
                item = values.get(name, int(field.attrib.get("default", "0")))
                if field.attrib["type"] == "offset":
                    self.assertEqual(item & 3, 0)
                    item >>= start % 32
                self.assertLess(item, 1 << (end - start + 1))
                packed |= item << start
                mask |= ((1 << (end - start + 1)) - 1) << start
            words = [(packed >> (j * 32)) & 0xffffffff for j in range(3)]
            masks = [(mask >> (j * 32)) & 0xffffffff for j in range(3)]
            masks[2] &= data_mask
            self.assertEqual(actual["context_lri_words"][3*i:3*i+3], words)
            self.assertEqual(actual["context_lri_masks"][3*i:3*i+3], masks)
        macros = (mesa / "src/gallium/drivers/iris/iris_genx_macros.h").read_text()
        emit = macros.split("#define iris_emit_reg(batch, reg, name)", 1)[1]
        emit = emit.split("/**", 1)[0]
        self.assertIn("iris_emit_cmd(batch, GENX(MI_LOAD_REGISTER_IMM), lri)", emit)
        self.assertIn("lri.RegisterOffset   = __genxml_reg_num(reg);", emit)
        self.assertIn("lri.DataDWord        = _dw[i];", emit)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for bindless sampler initialization")
    def test_sba_bindless_sampler_zero_initialization(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        for filename, member in (("genX_cmd_buffer.c", "sba->"),
                                 ("genX_init_state.c", "sba.")):
            source = (mesa / "src/intel/vulkan" / filename).read_text()
            assignment = source.index(f"{member}BindlessSamplerStateBaseAddress =")
            start = source.rfind("#if", 0, assignment)
            self.assertEqual(source[start:source.index("\n", start)], "#if GFX_VER >= 11")
            block = source[start:source.index("#endif", start)]
            for field, value in (("BindlessSamplerStateBaseAddress", "ANV_NULL_ADDRESS"),
                                 ("BindlessSamplerStateBufferSize", "0"),
                                 ("BindlessSamplerStateMOCS", "mocs"),
                                 ("BindlessSamplerStateBaseAddressModifyEnable", "true")):
                self.assertIn(f"{member}{field} = {value};", block)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        for prefix in ("base", "viewport_base"):
            self.assertEqual(actual[f"{prefix}_words"][19:22], [0x61, 0, 0])
            self.assertEqual(actual[f"{prefix}_masks"][19:22],
                             [0xfffff7f1, 0xffffffff, 0xfffff000])

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for context registers")
    def test_adln_context_register_candidates(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        profiles = [
            ("gen12.xml", "L3ALLOC", {"URB Allocation": 32, "RO Allocation": 0,
             "DC Allocation": 0, "All Allocation": 88, "L3 Full Way Allocation Enable": 0},
             0xfffffafe),
            ("gen9.xml", "CS_DEBUG_MODE2", {"CONSTANT_BUFFER Address Offset Disable": 1,
             "CONSTANT_BUFFER Address Offset Disable Mask": 1}, 0x100010),
            ("gen12.xml", "FF_MODE2", {"VS Timer Value": 0, "HS Timer Value": 224,
             "TDS Timer Value": 4, "GS Timer Value": 224}, 0xffffffff),
            ("gen12.xml", "COMMON_SLICE_CHICKEN1", {"RCC RHWO Optimization Disable": 1,
             "RCC RHWO Optimization Disable Mask": 1}, 0x40004000),
            ("gen12.xml", "HIZ_CHICKEN", {"HZ Depth Test LE/GE Optimization Disable": 1,
             "HZ Depth Test LE/GE Optimization Disable Mask": 1}, 0x20002000),
        ]
        for i, (filename, name, values, expected_mask) in enumerate(profiles):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            register = root.find(f"register[@name='{name}']")
            self.assertEqual(actual["context_registers"][i], int(register.attrib["num"], 0))
            packed, mask = 0, 0
            for name, value in values.items():
                field = register.find(f"field[@name='{name}']")
                start, end = int(field.attrib["start"]), int(field.attrib["end"])
                self.assertLess(value, 1 << (end - start + 1))
                packed |= value << start
                mask |= ((1 << (end - start + 1)) - 1) << start
            self.assertEqual(actual["context_values"][i], packed)
            self.assertEqual(actual["context_masks"][i], mask)
            self.assertEqual(mask, expected_mask)
        l3 = (mesa / "src/intel/common/intel_l3_config.c").read_text()
        configs = l3.split("static const struct intel_l3_config tgl_l3_configs[]", 1)[1]
        configs = configs.split("DECLARE_L3_LIST(tgl);", 1)[0]
        self.assertRegex(configs, r"\{\{\s*0,\s*32,\s*88,\s*0,\s*0,\s*0,\s*0,\s*0\s*\}\}")
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        l3_emit = state.split("iris_emit_l3_config(struct iris_batch *batch,", 1)[1]
        l3_emit = l3_emit.split("genX(emit_urb_config)", 1)[0]
        self.assertIn("cfg->n[INTEL_L3P_ALL] <= 126", l3_emit)
        for field, part in (("URB", "URB"), ("RO", "RO"), ("DC", "DC"), ("All", "ALL")):
            self.assertIn(f"reg.{field}Allocation = cfg->n[INTEL_L3P_{part}];", l3_emit)
        init = state.split("iris_init_render_context(struct iris_batch *batch)", 1)[1]
        init = init.split("iris_init_compute_context(", 1)[0]
        for field, value in (("GS", 224), ("HS", 224), ("TDS", 4), ("VS", 0)):
            self.assertRegex(init, rf"reg\.{field}TimerValue\s*=\s*{value};")
        self.assertIn("reg.CONSTANT_BUFFERAddressOffsetDisable = true;", init)
        self.assertIn("reg.CONSTANT_BUFFERAddressOffsetDisableMask = true;", init)
        self.assertIn("#if GFX_VERx10 == 120", init)
        self.assertIn("reg.HZDepthTestLEGEOptimizationDisable = true;", init)
        self.assertIn("reg.HZDepthTestLEGEOptimizationDisableMask = true;", init)
        self.assertIn("#if INTEL_NEEDS_WA_1508744258", init)
        self.assertIn("iris_disable_rhwo_optimization(batch, true);", init)
        rhwo = state.split("iris_disable_rhwo_optimization(struct iris_batch *batch,", 1)[1]
        rhwo = rhwo.split("iris_init_common_context(", 1)[0]
        self.assertIn("c1.RCCRHWOOptimizationDisable = disable;", rhwo)
        self.assertIn("c1.RCCRHWOOptimizationDisableMask = true;", rhwo)
        definitions = json.loads((mesa / "src/intel/dev/mesa_defs.json").read_text())
        self.assertEqual(definitions["1508744258"]["mesa_platforms"]
                         ["INTEL_PLATFORM_ADL"]["steppings"], "all")

    def test_existing_cpu_dma_visibility_reference_boundaries(self):
        render = (ROOT / "i915_gpu_render.c").read_text()
        start = render.index("/* Step 3: Populate DMA carve-out memory")
        end = render.index("if (!completed)", start)
        initial = render[start:end]
        ordered = (
            "memset((void *)(dma_base + dma_plan.blocks[0].offset)",
            "completion = (volatile uint32_t *)(dma_base + dma_plan.blocks[0].offset)",
            "for (i = 0U; i < dma_plan.reserved_bytes; i += 64U)",
            '__asm__ volatile("clflush (%0)"',
            '__asm__ volatile("mfence" ::: "memory")',
            "gpu_engine_tlb_pending = 1",
            "gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_TLB_INV, 1U)",
            "result = gpu_engine_wait_bcs_tlb()",
            "if (result != 0)",
            "goto restore_dma_ggtt",
            "submitted = 1",
            "gpu_test_write_reg(&gpu_device, GPU_ENGINE_BCS_BASE + 0x550U, 1U)",
            "for (spin = 0U;",
            '__asm__ volatile("clflush (%0)"',
            '__asm__ volatile("mfence" ::: "memory")',
            "if (*completion == 1U)",
        )
        cursor = 0
        for marker in ordered:
            with self.subTest(marker=marker):
                position = initial.find(marker, cursor)
                self.assertGreaterEqual(position, cursor)
                cursor = position + len(marker)
        driver = (ROOT / "i915_gpu_drv.c").read_text()
        framebuffer = driver.split("static void gpu_test_flush_framebuffer_cache(void)", 1)[1]
        framebuffer = framebuffer.split("/*\n * Step 2:", 1)[0]
        self.assertIn("gpu_test_framebuffer", framebuffer)
        self.assertIn("GPU_TEST_FB_BYTES", framebuffer)
        self.assertEqual(framebuffer.count('__asm__ volatile("mfence"'), 2)
        engine_header = (ROOT / "i915_gpu_engine.h").read_text()
        backend = engine_header.split("/* Mock backend only at present.", 1)[1]
        backend = backend.split("struct i915_gpu_engine_memory_test_io", 1)[0]
        self.assertIn("stopped GPU users", backend)
        self.assertIn("sync drains stores", backend)
        self.assertIn("ensures CPU read visibility", backend)

    def test_completion_lifetime_reset_reference_boundaries(self):
        driver = (ROOT / "i915_gpu_drv.c").read_text()
        init = driver.split("int i915_gpu_drv_init(void)", 1)[1]
        init = init.split("uint64_t i915_gpu_drv_get_generation(void)", 1)[0]
        self.assertIn("gpu_check_lifecycle(I915_GPU_LIFECYCLE_INIT)", init)
        self.assertIn("gpu_device_generation == UINT64_MAX", init)
        self.assertIn("if (result == 0)\n            gpu_device_generation++;", init)
        engine = (ROOT / "i915_gpu_engine.c").read_text()
        guard = engine.split("static int gpu_engine_lifecycle_guard(", 1)[1]
        guard = guard.split("int i915_gpu_engine_attach_lifecycle(void)", 1)[0]
        for marker in ("gpu_engine_3d_forcewake_pending", "gpu_engine_tlb_pending",
                       "gpu_engine_reset_recovery", "gpu_engine_ggtt_saved_valid",
                       "gpu_engine_staged_valid", "I915_GPU_ENGINE_ERR_BUSY"):
            self.assertIn(marker, guard)
        native = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        reset_start = native.index("/* Destructive from the first request write onward.")
        reset_end = native.index("if (tk_dly_tsk(1)", reset_start)
        reset = native[reset_start:reset_end]
        self.assertLess(reset.index("gpu_engine_reset_recovery = 1"),
                        reset.index("gpu_test_write_reg("))
        self.assertNotIn("gpu_device_generation", reset)
        wake = native.split("result = i915_gpu_engine_attach_lifecycle();", 1)[1]
        wake = wake.split("if (operation == 2 && gpu_display_started)", 1)[0]
        self.assertIn("if (gpu_engine_reset_recovery)", wake)
        self.assertIn("goto out;", wake)
        slot = native.split("int i915_tkernel_3d_evaluate_rcs_completion_slot(", 1)[1]
        slot = slot.split("static int tk3d_rcs_surface_fields(", 1)[0]
        self.assertIn("i915_tkernel_3d_verify_rcs_completion_binding(generation,", slot)
        self.assertNotIn("i915_gpu_drv_get_generation(", slot)
        self.assertNotIn("gpu_engine_reset_recovery", slot)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for partial batch order")
    def test_batch_plan_packet_boundaries(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        table = source.split("static int tk3d_rcs_batch_plan(", 1)[1].split("};", 1)[0]
        ranges = re.findall(r"\{I915_TKERNEL_3D_RCS_BATCH_(\w+), (\d+)U, (\d+)U, 0U\}", table)
        self.assertEqual(len(ranges), 20)
        keys = {
            "STARTUP": "startup", "CONTEXT": "context_init_fragment",
            "BINDING": "binding_fragment", "DYNAMIC": "dynamic_pointer_fragment",
            "SAMPLE": "sample_fragment", "SHADER": "shader_fragment",
            "INACTIVE": "inactive_transition", "RASTER": "raster_fragment",
            "PIXEL_DEPTH": "pixel_depth", "DEPTH_SURFACE": "depth_surface_fragment",
            "VERTEX": "vertex_fragment", "FINISH": "finish",
        }
        for branch, total in ((0, 559), (1, 573)):
            fragments = {name: actual[key + "_words"] for name, key in keys.items()}
            fragments["URB"] = actual[f"urb_fragment{branch}_words"][:22 if branch else 8]
            boundaries = {}
            for name, words in fragments.items():
                cursor, offsets = 0, {0}
                while cursor < len(words):
                    header = words[cursor]
                    length = 1 if header in (0, 0x05000000, 0x69041310) else (header & 0xff) + 2
                    cursor += length
                    self.assertLessEqual(cursor, len(words), name)
                    offsets.add(cursor)
                boundaries[name] = offsets
            batch, batch_masks, headers = [], [], []
            for name, first, count in ranges:
                first, count = int(first), int(count)
                if name == "URB" and branch:
                    count += 14
                self.assertIn(first, boundaries[name])
                self.assertIn(first + count, boundaries[name])
                headers.extend(fragments[name][offset] for offset in sorted(boundaries[name])
                               if first <= offset < first + count)
                batch.extend(fragments[name][first:first + count])
                key = f"urb_fragment{branch}" if name == "URB" else keys[name]
                batch_masks.extend(actual[key + "_masks"][first:first + count])
            self.assertEqual(len(batch), total)
            self.assertLessEqual(len(batch) * 4, 4096)
            self.assertEqual(headers.count(actual["sample_pattern_words"][0]), 1)
            self.assertEqual(headers.count(0x05000000), 1)
            self.assertEqual(batch[-1], 0x05000000)
            self.assertLess(headers.index(actual["topology_words"][0]),
                            headers.index(actual["vertex_fragment_words"][0]))
            classified = classify_batch_masks(mesa, batch, batch_masks)
            self.assertEqual(sum(row["length"] for row in classified), total)
            self.assertEqual(sum(row["field_unmarked_bits"] + row["unassigned_bits"]
                                 for row in classified), 3913 if branch == 0 else 3972)
            self.assertEqual(len(classified), 320 if branch == 0 else 325)
            self.assertEqual(sum(row["field_unmarked_bits"] for row in classified), 1833)
            self.assertEqual(sum(row["unassigned_bits"] for row in classified),
                             2080 if branch == 0 else 2139)
            sba = next(row for row in classified if row["name"] == "STATE_BASE_ADDRESS")
            self.assertEqual(sba["field_unmarked_bits"], 221)
            self.assertIn(("General State Base Address", 52), sba["fields"])
            self.assertIn(("Indirect Object Base Address", 52), sba["fields"])
            self.assertIn(("Bindless Surface State Base Address", 52), sba["fields"])
            vs = next(row for row in classified if row["name"] == "3DSTATE_VS")
            self.assertEqual(vs["field_unmarked_bits"], 35)
            self.assertNotIn("Scratch Space Base Pointer", dict(vs["fields"]))
            ps = next(row for row in classified if row["name"] == "3DSTATE_PS")
            self.assertEqual(ps["field_unmarked_bits"], 13)
            self.assertNotIn("Scratch Space Base Pointer", dict(ps["fields"]))
            raster = next(row for row in classified if row["name"] == "3DSTATE_RASTER")
            self.assertEqual(raster["field_unmarked_bits"], 6)
            self.assertFalse(any(name.startswith("Global Depth Offset")
                                 for name, _ in raster["fields"]))
            for bad_words, bad_masks in (
                    (batch, batch_masks[:-1]), ([0xffffffff], [0]),
                    (actual["primitive_words"][:-1], actual["primitive_masks"][:-1]),
                    ([0x7a000004], [0]), ([0], [1 << 32])):
                with self.assertRaises(ValueError):
                    classify_batch_masks(mesa, bad_words, bad_masks)
            primitive = actual["primitive_words"].copy()
            primitive[0] |= 1 << 11
            with self.assertRaises(ValueError):
                classify_batch_masks(mesa, primitive, actual["primitive_masks"])
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        draw = state.split("iris_upload_dirty_render_state(", 1)[1]
        last = -1
        for marker in (
                "IRIS_DIRTY_SF_CL_VIEWPORT", "if (dirty & IRIS_DIRTY_URB)",
                "if (dirty & IRIS_DIRTY_BLEND_STATE)",
                "if (dirty & IRIS_DIRTY_COLOR_CALC_STATE)", "const bool emit_const_wa",
                "GENX(3DSTATE_BINDING_TABLE_POINTERS_VS)",
                "if (dirty & IRIS_DIRTY_MULTISAMPLE)", "if (dirty & IRIS_DIRTY_SAMPLE_MASK)",
                "if (stage == MESA_SHADER_FRAGMENT)", "GENX(3DSTATE_HS), hs",
                "if (dirty & IRIS_DIRTY_CLIP)", "IRIS_DIRTY_RASTER | IRIS_DIRTY_URB",
                "if (dirty & IRIS_DIRTY_WM)", "if (dirty & IRIS_DIRTY_SBE)",
                "if (dirty & IRIS_DIRTY_PS_BLEND)", "if (dirty & IRIS_DIRTY_WM_DEPTH_STENCIL)",
                "if (dirty & IRIS_DIRTY_DEPTH_BUFFER)", "if (dirty & IRIS_DIRTY_VF_TOPOLOGY)",
                "if (dirty & IRIS_DIRTY_VERTEX_BUFFERS)", "if (dirty & IRIS_DIRTY_VERTEX_ELEMENTS)",
                "if (dirty & IRIS_DIRTY_VF_SGVS)", "if (dirty & IRIS_DIRTY_VF)"):
            current = draw.index(marker)
            self.assertGreater(current, last, marker)
            last = current

    def test_render_bundle_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["render_bundle_verified"], 1)

    def test_viewport_page_payload_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["viewport_payload_state"], actual["viewport_words"])
        self.assertEqual(actual["viewport_payload_state_masks"], actual["viewport_masks"])
        offset = actual["viewport_offset"]
        self.assertEqual(offset, 16 * 4)
        self.assertLessEqual(offset + len(actual["viewport_payload_state"]) * 4, 4096)
        self.assertEqual(actual["dynamic_base"] + offset, actual["viewport_address"])

    def test_viewport_dynamic_base_pointer_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        base_words = actual["viewport_base_words"]
        base = (base_words[6] & 0xfffff000) | base_words[7] << 32
        offset = actual["viewport_pointer_words"][1]
        self.assertEqual(base, actual["dynamic_base"])
        self.assertEqual(base + offset, actual["viewport_address"])
        self.assertNotEqual(offset, actual["viewport_address"])
        self.assertEqual(base_words[6] & 1, 1)
        self.assertEqual(base_words[13] & 1, 1)
        size = (base_words[13] >> 12) * 4096
        self.assertEqual(size, 4096)
        self.assertEqual(base & 4095, 0)
        self.assertEqual(offset & 63, 0)
        self.assertEqual(offset, actual["viewport_offset"])
        self.assertLessEqual(offset + 64, size)
        self.assertEqual(actual["dynamic_offset"],
                         actual["scratch_offset"] + actual["scratch_bytes"])
        self.assertEqual(base, 0x02000000 + actual["dynamic_offset"])
        self.assertLessEqual(actual["dynamic_offset"] + size, 0x7f9000)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for SF/URB contract")
    def test_sf_minimum_urb_and_viewport_contract(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        root = ET.parse(mesa / "src/intel/genxml/gen12.xml").getroot()
        sf = root.find("instruction[@name='3DSTATE_SF']")
        deref = sf.find("field[@name='Deref Block Size']")
        per_poly = int(deref.find("value[@name='Per Poly Deref Mode']").attrib["value"])
        self.assertEqual(per_poly, 1)
        config = (mesa / "src/intel/common/intel_urb_config.c").read_text()
        last_vs = config[config.index("if (urb_cfg->entries[MESA_SHADER_VERTEX] < 192)"):]
        self.assertRegex(last_vs, r"if \(urb_cfg->entries\[MESA_SHADER_VERTEX\] < 192\)"
                         r"\s*\*deref_block_size = INTEL_URB_DEREF_BLOCK_SIZE_PER_POLY;")
        iris = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        self.assertIn("sf.ViewportTransformEnable = !ice->state.window_space_position;", iris)
        self.assertIn("sf.DerefBlockSize = ice->state.urb_deref_block_size;", iris)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        entries = actual["urb0_words"][1] & 0xffff
        self.assertEqual(entries, 64)
        self.assertLess(entries, 192)
        self.assertEqual(actual["urb_per_poly"], per_poly)
        self.assertEqual((actual["sf_words"][2] >> 29) & 3, per_poly)
        self.assertEqual(actual["sf_masks"][2], 3 << 29)
        self.assertEqual(actual["sf_words"][1] & 2, 2)
        self.assertEqual(actual["sf_masks"][1], 2)
        self.assertEqual(actual["sf_masks"][3], 0)
        self.assertEqual(actual["viewport_words"][:6],
                         [0x42000000, 0x42000000, 0x3f800000,
                          0x42000000, 0x42000000, 0])

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for actual URB predicate")
    def test_urb_transition_mesa_predicate(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        header = (mesa / "src/intel/common/intel_l3_config.h").read_text()
        start = header.index("intel_urb_setup_changed(")
        end = header.index("\n}", start) + 2
        predicate = "static bool\n" + header[start:end]
        iris = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        function = iris[iris.index("genX(urb_workaround)("):
                        iris.index("static void\niris_emit_index_buffer(")]
        self.assertIn("MESA_SHADER_TESS_EVAL)", function)
        self.assertIn("last_urb.size[0] != 0", function)
        harness = r'''
#include <stdbool.h>
#include <stdio.h>
typedef int gl_shader_stage;
struct intel_urb_config { unsigned size[5], entries[5], start[5]; };
''' + predicate + r'''
int main(void) {
    struct intel_urb_config next = {{1,1,1,1,0}, {64,0,0,0,0}, {4,4,4,4,0}};
    struct intel_urb_config old;
    unsigned i, mask = 0;
    for (i = 0; i < 12; i++) {
        old = next;
        if (i < 4) old.size[i]++;
        else if (i < 8) old.entries[i-4] += 8;
        else old.start[i-8]++;
        if (intel_urb_setup_changed(&next, &old, 2)) mask |= 1U << i;
    }
    printf("%u\n", mask);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            source, binary = path / "predicate.c", path / "predicate"
            source.write_text(harness)
            subprocess.run(["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                            str(source), "-o", str(binary)], check=True)
            reference = int(subprocess.check_output([str(binary)], text=True))
            actual = run_state_test(path)
        self.assertEqual(reference, (1 << 2) | (1 << 6) | (1 << 10))
        self.assertEqual(actual["urb_transition_change_mask"], reference)
        self.assertEqual(actual["urb_wa_dwords"], 4 * 2 + 6)
        self.assertEqual(actual["urb_flush_words"], [0x7a000204, 0, 0, 0, 0, 0])
        self.assertEqual(actual["urb_transition_bytes"], 32768 + 256 * 64)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for pixel depth composition")
    def test_pixel_depth_fragment_packet_boundaries(self):
        mesa = Path(MESA)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        end = 0
        words = actual["pixel_depth_words"]
        for offset, header, length in ((0, 0x78140000, 2), (2, 0x781f0004, 6),
                                       (8, 0x78510009, 11), (19, 0x784d0000, 2),
                                       (21, 0x784e0102, 4), (25, 0x78710002, 4)):
            self.assertEqual(offset, end)
            self.assertEqual(words[offset], header)
            self.assertEqual((header & 0xff) + 2, length)
            end = offset + length
        self.assertEqual(end, 29)
        for suffix in ("words", "masks"):
            self.assertEqual(actual[f"pixel_depth_{suffix}"],
                             actual[f"pixel_fragment_{suffix}"] + actual[f"depth_test_fragment_{suffix}"])
        self.assertEqual(words[22] & 0x1f, 0)
        self.assertEqual(words[26] & 1, 0)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        draw = state.split("if (dirty & IRIS_DIRTY_PS_BLEND)", 1)[1]
        self.assertLess(draw.index("GENX(3DSTATE_PS_BLEND)"),
                        draw.index("iris_batch_emit(batch, cso->wmds"))
        self.assertLess(draw.index("iris_batch_emit(batch, cso->wmds"),
                        draw.index("iris_batch_emit(batch, cso->depth_bounds"))
        wa = json.loads((mesa / "src/intel/dev/mesa_defs.json").read_text())
        self.assertNotIn("INTEL_PLATFORM_ADL", wa["18019816803"]["mesa_platforms"])

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for inactive transition comparison")
    def test_inactive_transition_packet_boundaries(self):
        mesa = Path(MESA)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        words = actual["inactive_transition_words"]
        end = 0
        packets = [(0, 0x781b0007, 9), (9, 0x781c0002, 4),
                   (13, 0x781d0009, 11), (24, 0x78110008, 10),
                   (34, 0x11000001, 3), (37, 0x7a000004, 6)]
        packets += [(offset, 0, 1) for offset in range(43, 293)]
        packets += [(293, 0x781e0003, 5)]
        for offset, header, length in packets:
            self.assertEqual(offset, end)
            self.assertEqual(words[offset], header)
            if length != 1:
                self.assertEqual((header & 0xff) + 2, length)
            end = offset + length
        self.assertEqual(end, 298)
        for suffix in ("words", "masks"):
            stages = actual[f"inactive_{suffix}"]
            self.assertEqual(actual[f"inactive_transition_{suffix}"],
                             stages[:34] + actual[f"preempt_enable_{suffix}"] + stages[34:])
        self.assertEqual(words[35:38], [0x2580, 0x04000000, 0x7a000004])
        self.assertEqual(words[38:43], [0x100000, 0, 0, 0, 0])
        self.assertEqual(words[43:293], [0] * 250)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        disabled = state.split("if (dirty & IRIS_DIRTY_STREAMOUT) {", 1)[1].split(
            "if (dirty & IRIS_DIRTY_CLIP)", 1)[0]
        self.assertLess(disabled.index("iris_preemption_streamout_wa(ice, batch, true);"),
                        disabled.index("iris_emit_cmd(batch, GENX(3DSTATE_STREAMOUT), sol);"))
        self.assertIn("if (!ice->state.genx->object_preemption)", disabled)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for preemption WA comparison")
    def test_preempt_enable_workaround_against_xml(self):
        mesa = Path(MESA)
        def inherited(filename, tag, name):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"{tag}[@name='{name}']")
            if definition is not None:
                return definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"], tag, name)
                    if found is not None:
                        return found
            return None
        wa = json.loads((mesa / "src/intel/dev/mesa_defs.json").read_text())
        self.assertEqual(wa["16013994831"]["mesa_platforms"]["INTEL_PLATFORM_ADL"]["steppings"],
                         "all")
        register = inherited("gen12.xml", "register", "CS_CHICKEN1")
        mask_name = "Disable Preemption and High Priority Pausing due to 3DPRIMITIVE Command"
        data, known = 0, 0
        for name, value in ((mask_name, 0), (mask_name + " Mask", 1)):
            field = register.find(f"field[@name='{name}']")
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            data |= value << start
            known |= ((1 << (end - start + 1)) - 1) << start
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        words, masks = actual["preempt_enable_words"], actual["preempt_enable_masks"]
        self.assertEqual(len(words), 259)
        self.assertEqual(words[:3], [0x11000001, int(register.attrib["num"], 0), data])
        self.assertEqual(masks[2], known)
        pipe = inherited("gen12.xml", "instruction", "PIPE_CONTROL")
        packed = 0
        for field in pipe.findall("field"):
            value = (1 if field.attrib["name"] == "Command Streamer Stall Enable"
                     else int(field.attrib.get("default", "0")))
            packed |= value << int(field.attrib["start"])
        self.assertEqual(words[3:9], [(packed >> (32 * i)) & 0xffffffff for i in range(6)])
        noop = inherited("gen12.xml", "instruction", "MI_NOOP")
        self.assertEqual(int(noop.attrib["length"]), 1)
        self.assertEqual(sum(((1 << (int(f.attrib["end"]) - int(f.attrib["start"]) + 1)) - 1)
                             << int(f.attrib["start"]) for f in noop.findall("field")), 0xffffffff)
        self.assertEqual(words[9:], [0] * 250)
        self.assertEqual(masks[9:], [0xffffffff] * 250)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        function = state.split("iris_preemption_streamout_wa(struct", 1)[1].split(
            "static void\nshader_program_uses_primitive_id", 1)[0]
        self.assertIn("= !enable;", function)
        self.assertIn("CommandMask = true;", function)
        self.assertIn("PIPE_CONTROL_CS_STALL);", function)
        self.assertIn("i < 250", function)
        self.assertLess(function.index("GENX(CS_CHICKEN1)"), function.index("PIPE_CONTROL_CS_STALL"))
        self.assertLess(function.index("PIPE_CONTROL_CS_STALL"), function.index("GENX(MI_NOOP)"))

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for context init comparison")
    def test_context_init_fragment_order_against_xml(self):
        mesa = Path(MESA)
        def inherited(filename, name):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"instruction[@name='{name}']")
            if definition is not None:
                return definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"], name)
                    if found is not None:
                        return found
            return None
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        context = state.split("upload_pixel_hashing_tables(batch);", 1)[1]
        offset, last = 0, -1
        for stage, count, source in (
                ("DRAWING_RECTANGLE", 4, "_3DSTATE_DRAWING_RECTANGLE, rect"),
                ("SAMPLE_PATTERN", 9, "GENX(3DSTATE_SAMPLE_PATTERN)"),
                ("AA_LINE_PARAMETERS", 3, "GENX(3DSTATE_AA_LINE_PARAMETERS)"),
                ("WM_CHROMAKEY", 2, "GENX(3DSTATE_WM_CHROMAKEY)"),
                ("WM_HZ_OP", 5, "GENX(3DSTATE_WM_HZ_OP)"),
                ("POLY_STIPPLE_OFFSET", 2, "GENX(3DSTATE_POLY_STIPPLE_OFFSET)")):
            definition = inherited("gen12.xml", "3DSTATE_" + stage)
            self.assertEqual(int(definition.attrib["length"]), count)
            header = 0
            for field in definition.findall("field"):
                start = int(field.attrib["start"])
                if start < 32 and "default" in field.attrib:
                    header |= int(field.attrib["default"]) << start
            self.assertEqual(actual["context_init_fragment_words"][offset], header)
            current = context.index(source)
            self.assertGreater(current, last)
            last = current
            offset += count
        self.assertEqual(offset, 25)
        for suffix in ("words", "masks"):
            self.assertEqual(actual[f"context_init_fragment_{suffix}"],
                             actual[f"drawing_{suffix}"] + actual[f"sample_pattern_{suffix}"] +
                             actual[f"aa_line_{suffix}"] + actual[f"chromakey_{suffix}"] +
                             actual[f"hz_op_{suffix}"] + actual[f"stipple_offset_{suffix}"])
        self.assertNotIn(actual["multisample_words"][0], actual["context_init_fragment_words"])
        self.assertNotIn(actual["sample_mask_words"][0], actual["context_init_fragment_words"])

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for inactive fragment comparison")
    def test_inactive_fragment_order_against_xml(self):
        mesa = Path(MESA)
        def inherited(filename, name):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"instruction[@name='{name}']")
            if definition is not None:
                return definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"], name)
                    if found is not None:
                        return found
            return None
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        offset = 0
        for stage, count in (("HS", 9), ("TE", 4), ("DS", 11), ("GS", 10), ("STREAMOUT", 5)):
            definition = inherited("gen12.xml", "3DSTATE_" + stage)
            self.assertEqual(int(definition.attrib["length"]), count)
            header = 0
            for field in definition.findall("field"):
                start = int(field.attrib["start"])
                if start < 32 and "default" in field.attrib:
                    header |= int(field.attrib["default"]) << start
                if field.attrib["name"] in ("Enable", "TE Enable", "SO Function Enable"):
                    end = int(field.attrib["end"])
                    packed = sum(actual["inactive_fragment_words"][offset + i] << (32 * i)
                                 for i in range(count))
                    self.assertEqual((packed >> start) & ((1 << (end - start + 1)) - 1), 0)
            self.assertEqual(actual["inactive_fragment_words"][offset], header)
            offset += count
        self.assertEqual(offset, 39)
        for suffix in ("words", "masks"):
            self.assertEqual(actual[f"inactive_fragment_{suffix}"], actual[f"inactive_{suffix}"])
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        unused = state.split("} else {\n         if (stage == MESA_SHADER_TESS_EVAL) {", 1)[1]
        last = -1
        for stage in ("HS", "TE", "DS", "GS", "STREAMOUT"):
            current = unused.index(f"GENX(3DSTATE_{stage})")
            self.assertGreater(current, last)
            last = current
        disabled_so = unused.split("if (dirty & IRIS_DIRTY_STREAMOUT) {", 1)[1].split(
            "if (dirty & IRIS_DIRTY_CLIP)", 1)[0]
        self.assertLess(disabled_so.index("iris_preemption_streamout_wa(ice, batch, true);"),
                        disabled_so.index("iris_emit_cmd(batch, GENX(3DSTATE_STREAMOUT), sol);"))

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for context draw comparison")
    def test_context_draw_fragment_order_against_xml(self):
        mesa = Path(MESA)
        def inherited(filename, name):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"instruction[@name='{name}']")
            if definition is not None:
                return definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"], name)
                    if found is not None:
                        return found
            return None
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        context = state.split("upload_pixel_hashing_tables(batch);", 1)[1]
        offset, last = 0, -1
        for stage, prefix, count, source in (
                ("DRAWING_RECTANGLE", "drawing", 4, "_3DSTATE_DRAWING_RECTANGLE, rect"),
                ("AA_LINE_PARAMETERS", "aa_line", 3, "GENX(3DSTATE_AA_LINE_PARAMETERS)"),
                ("WM_CHROMAKEY", "chromakey", 2, "GENX(3DSTATE_WM_CHROMAKEY)"),
                ("WM_HZ_OP", "hz_op", 5, "GENX(3DSTATE_WM_HZ_OP)"),
                ("POLY_STIPPLE_OFFSET", "stipple_offset", 2, "GENX(3DSTATE_POLY_STIPPLE_OFFSET)")):
            definition = inherited("gen12.xml", "3DSTATE_" + stage)
            self.assertEqual(int(definition.attrib["length"]), count)
            header = 0
            for field in definition.findall("field"):
                start = int(field.attrib["start"])
                if start < 32 and "default" in field.attrib:
                    header |= int(field.attrib["default"]) << start
            words = actual["context_draw_fragment_words"][offset:offset + count]
            masks = actual["context_draw_fragment_masks"][offset:offset + count]
            self.assertEqual(words[0], header)
            self.assertEqual(words, actual[prefix + "_words"])
            self.assertEqual(masks, actual[prefix + "_masks"])
            current = context.index(source)
            self.assertGreater(current, last)
            last = current
            offset += count
        self.assertEqual(offset, 16)
        words = actual["context_draw_fragment_words"]
        self.assertEqual(words[:4], [0x79000002, 0, 0x003f003f, 0])
        self.assertEqual(words[5:7] + words[8:9] + words[10:14] + words[15:], [0] * 8)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for depth test fragment comparison")
    def test_depth_test_fragment_order_against_xml(self):
        mesa = Path(MESA)
        root = ET.parse(mesa / "src/intel/genxml/gen12.xml").getroot()
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        for offset, stage, prefix in ((0, "WM_DEPTH_STENCIL", "depth"),
                                      (4, "DEPTH_BOUNDS", "depth_bounds")):
            definition = root.find(f"instruction[@name='3DSTATE_{stage}']")
            self.assertEqual(int(definition.attrib["length"]), 4)
            header, header_mask = 0, 0
            for field in definition.findall("field"):
                start, end = int(field.attrib["start"]), int(field.attrib["end"])
                if start < 32 and "default" in field.attrib:
                    header |= int(field.attrib["default"]) << start
                    header_mask |= ((1 << (end - start + 1)) - 1) << start
            words = actual["depth_test_fragment_words"][offset:offset + 4]
            masks = actual["depth_test_fragment_masks"][offset:offset + 4]
            self.assertEqual(words[0] & header_mask, header)
            self.assertEqual(words, actual[prefix + "_words"])
            self.assertEqual(masks, actual[prefix + "_masks"])
        words = actual["depth_test_fragment_words"]
        self.assertEqual(words[1] & 0x1f, 0)
        self.assertEqual(words[5] & 1, 0)
        self.assertEqual(words[6:], [0, 0x3f800000])
        wa = json.loads((mesa / "src/intel/dev/mesa_defs.json").read_text())
        self.assertNotIn("INTEL_PLATFORM_ADL", wa["18019816803"]["mesa_platforms"])
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        draw = state.split("if (dirty & IRIS_DIRTY_WM_DEPTH_STENCIL)", 1)[1].split(
            "if (dirty & IRIS_DIRTY_STENCIL_REF)", 1)[0]
        self.assertLess(draw.index("iris_batch_emit(batch, cso->wmds"),
                        draw.index("iris_batch_emit(batch, cso->depth_bounds"))
        self.assertIn("intel_needs_workaround(batch->screen->devinfo, 18019816803)", draw)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for dynamic pointer comparison")
    def test_dynamic_pointer_fragment_against_xml(self):
        mesa = Path(MESA)
        def inherited(filename, name):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"instruction[@name='{name}']")
            if definition is not None:
                return definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"], name)
                    if found is not None:
                        return found
            return None
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        words, masks = [], []
        for stage, offset in (("VIEWPORT_STATE_POINTERS_SF_CLIP", 64),
                              ("BLEND_STATE_POINTERS", 128), ("CC_STATE_POINTERS", 256)):
            definition = inherited("gen12.xml", "3DSTATE_" + stage)
            self.assertEqual(int(definition.attrib["length"]), 2)
            packed, known = 0, 0
            for field in definition.findall("field"):
                start, end = int(field.attrib["start"]), int(field.attrib["end"])
                if start >= 32 and field.attrib["type"] == "offset":
                    value = offset >> (start % 32)
                elif start >= 32:
                    value = 1
                else:
                    value = int(field.attrib["default"])
                packed |= value << start
                known |= ((1 << (end - start + 1)) - 1) << start
            words.extend((packed >> (32 * i)) & 0xffffffff for i in range(2))
            masks.extend((known >> (32 * i)) & 0xffffffff for i in range(2))
        self.assertEqual(actual["dynamic_pointer_fragment_words"], words)
        self.assertEqual(actual["dynamic_pointer_fragment_masks"], masks)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        draw = state.split("if (dirty & IRIS_DIRTY_SF_CL_VIEWPORT)", 1)[1]
        self.assertLess(draw.index("GENX(3DSTATE_VIEWPORT_STATE_POINTERS_SF_CLIP)"),
                        draw.index("GENX(3DSTATE_BLEND_STATE_POINTERS)"))
        self.assertLess(draw.index("GENX(3DSTATE_BLEND_STATE_POINTERS)"),
                        draw.index("GENX(3DSTATE_CC_STATE_POINTERS)"))

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for pixel fragment comparison")
    def test_pixel_fragment_order_against_xml(self):
        mesa = Path(MESA)
        def inherited(filename, name):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"instruction[@name='{name}']")
            if definition is not None:
                return definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"], name)
                    if found is not None:
                        return found
            return None
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        offset = 0
        for stage, count in (("WM", 2), ("SBE", 6), ("SBE_SWIZ", 11), ("PS_BLEND", 2)):
            definition = inherited("gen12.xml", "3DSTATE_" + stage)
            self.assertEqual(int(definition.attrib["length"]), count)
            header = 0
            for field in definition.findall("field"):
                start = int(field.attrib["start"])
                if start < 32 and "default" in field.attrib:
                    header |= int(field.attrib["default"]) << start
            words = actual["pixel_fragment_words"][offset:offset + count]
            masks = actual["pixel_fragment_masks"][offset:offset + count]
            self.assertEqual(words[0], header)
            self.assertEqual(words, actual[stage.lower() + "_words"])
            self.assertEqual(masks, actual[stage.lower() + "_masks"])
            offset += count
        self.assertEqual(offset, 21)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        draw = state.split("if (dirty & IRIS_DIRTY_WM) {", 1)[1]
        self.assertLess(draw.index("GENX(3DSTATE_WM)"), draw.index("iris_emit_sbe(batch"))
        self.assertLess(draw.index("iris_emit_sbe(batch"), draw.index("GENX(3DSTATE_PS_BLEND)"))
        sbe = state.split("iris_emit_sbe(struct", 1)[1].split(
            "iris_populate_vs_key", 1)[0]
        self.assertLess(sbe.index("GENX(3DSTATE_SBE)"), sbe.index("iris_emit_sbe_swiz(batch"))
        self.assertEqual(actual["pixel_fragment_words"][20], 0x40000000)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for sample fragment comparison")
    def test_sample_fragment_order_against_xml(self):
        mesa = Path(MESA)
        def inherited(filename, name):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"instruction[@name='{name}']")
            if definition is not None:
                return definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"], name)
                    if found is not None:
                        return found
            return None
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        offset = 0
        for stage, prefix, count in (("SAMPLE_PATTERN", "sample_pattern", 9),
                                    ("MULTISAMPLE", "multisample", 2),
                                    ("SAMPLE_MASK", "sample_mask", 2)):
            definition = inherited("gen12.xml", "3DSTATE_" + stage)
            self.assertEqual(int(definition.attrib["length"]), count)
            header = 0
            for field in definition.findall("field"):
                start = int(field.attrib["start"])
                if start < 32 and "default" in field.attrib:
                    header |= int(field.attrib["default"]) << start
            words = actual["sample_fragment_words"][offset:offset + count]
            masks = actual["sample_fragment_masks"][offset:offset + count]
            self.assertEqual(words[0], header)
            self.assertEqual(words, actual[prefix + "_words"])
            self.assertEqual(masks, actual[prefix + "_masks"])
            offset += count
        self.assertEqual(offset, 13)
        self.assertEqual(actual["sample_fragment_words"][10] & 0x3e, 0)
        self.assertEqual(actual["sample_fragment_words"][12], 1)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        self.assertLess(state.index("GENX(3DSTATE_SAMPLE_PATTERN)"),
                        state.index("GENX(3DSTATE_MULTISAMPLE)"))
        draw = state.split("if (dirty & IRIS_DIRTY_MULTISAMPLE)", 1)[1]
        self.assertLess(draw.index("GENX(3DSTATE_MULTISAMPLE)"),
                        draw.index("GENX(3DSTATE_SAMPLE_MASK)"))

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for depth surface fragment comparison")
    def test_depth_surface_fragment_order_against_xml(self):
        mesa = Path(MESA)
        def inherited(filename, name):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"instruction[@name='{name}']")
            if definition is not None:
                return definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"], name)
                    if found is not None:
                        return found
            return None
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        isl = (mesa / "src/intel/isl/isl_emit_depth_stencil.c").read_text()
        offset, last_pack = 0, -1
        for stage, prefix, count in (
                ("DEPTH_BUFFER", "depth_buffer", 8),
                ("STENCIL_BUFFER", "stencil_buffer", 8),
                ("HIER_DEPTH_BUFFER", "hiz_buffer", 5),
                ("CLEAR_PARAMS", "clear_params", 3)):
            definition = inherited("gen12.xml", "3DSTATE_" + stage)
            self.assertEqual(int(definition.attrib["length"]), count)
            header = 0
            for field in definition.findall("field"):
                start = int(field.attrib["start"])
                if start < 32 and "default" in field.attrib:
                    header |= int(field.attrib["default"]) << start
            words = actual["depth_surface_fragment_words"][offset:offset + count]
            masks = actual["depth_surface_fragment_masks"][offset:offset + count]
            self.assertEqual(words[0], header)
            self.assertEqual(words, actual[prefix + "_words"])
            self.assertEqual(masks, actual[prefix + "_masks"])
            current_pack = isl.index(f"GENX(3DSTATE_{stage}_pack)")
            self.assertGreater(current_pack, last_pack)
            last_pack = current_pack
            self.assertIn(f"dw += GENX(3DSTATE_{stage}_length);", isl)
            offset += count
        self.assertEqual(offset, 24)
        words = actual["depth_surface_fragment_words"]
        self.assertEqual(words[2:4] + words[10:12] + words[18:20], [0] * 6)
        self.assertEqual(words[22:], [0, 0])

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for raster fragment comparison")
    def test_raster_fragment_order_against_xml(self):
        mesa = Path(MESA)
        def inherited(filename, name):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"instruction[@name='{name}']")
            if definition is not None:
                return definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"], name)
                    if found is not None:
                        return found
            return None
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        offset = 0
        for stage, count in (("CLIP", 4), ("RASTER", 5), ("SF", 4)):
            definition = inherited("gen12.xml", "3DSTATE_" + stage)
            self.assertEqual(int(definition.attrib["length"]), count)
            header = 0
            for field in definition.findall("field"):
                start = int(field.attrib["start"])
                if start < 32 and "default" in field.attrib:
                    header |= int(field.attrib["default"]) << start
            words = actual["raster_fragment_words"][offset:offset + count]
            masks = actual["raster_fragment_masks"][offset:offset + count]
            self.assertEqual(words[0], header)
            self.assertEqual(words, actual[stage.lower() + "_words"])
            self.assertEqual(masks, actual[stage.lower() + "_masks"])
            offset += count
        self.assertEqual(offset, 13)
        self.assertEqual((actual["raster_fragment_words"][11] >> 29) & 3,
                         actual["urb_per_poly"])
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        draw = state.split("if (dirty & IRIS_DIRTY_CLIP)", 1)[1]
        self.assertLess(draw.index("GENX(3DSTATE_CLIP)"),
                        draw.index("GENX(3DSTATE_RASTER)"))
        self.assertLess(draw.index("GENX(3DSTATE_RASTER)"),
                        draw.index("GENX(3DSTATE_SF)"))

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for URB fragment comparison")
    def test_urb_fragment_order_against_xml(self):
        mesa = Path(MESA)
        def inherited(filename, name):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"instruction[@name='{name}']")
            if definition is not None:
                return definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"], name)
                    if found is not None:
                        return found
            return None
        urb = inherited("gen12.xml", "3DSTATE_URB_VS")
        pipe = inherited("gen12.xml", "PIPE_CONTROL")
        self.assertEqual(int(urb.attrib["length"]), 2)
        self.assertEqual(int(pipe.attrib["length"]), 6)
        def pack(definition, values):
            word = 0
            for field in definition.findall("field"):
                name = field.attrib["name"]
                value = values.get(name, int(field.attrib.get("default", "0")))
                start, end = int(field.attrib["start"]), int(field.attrib["end"])
                self.assertLess(value, 1 << (end - start + 1))
                word |= value << start
            return [(word >> (32 * i)) & 0xffffffff
                    for i in range(int(definition.attrib["length"]))]
        opcode = int(urb.find("field[@name='3D Command Sub Opcode']").attrib["default"])
        def commands(sizes, starts, entries):
            return sum((pack(urb, {"3D Command Sub Opcode": opcode + stage,
                                  "VS URB Starting Address": starts[stage],
                                  "VS URB Entry Allocation Size": sizes[stage] - 1,
                                  "VS Number of URB Entries": entries[stage]})
                        for stage in range(4)), [])
        target = commands([1] * 4, [4] * 4, [64, 0, 0, 0])
        temporary = commands([1, 1, 2, 1], [4, 4, 8, 4], [256, 0, 0, 0])
        flush = pack(pipe, {"HDC Pipeline Flush Enable": 1})
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["urb_fragment0_words"], target + [0] * 14)
        self.assertEqual(actual["urb_fragment0_masks"][8:], [0] * 14)
        self.assertEqual(actual["urb_fragment1_words"], temporary + flush + target)
        self.assertEqual(actual["urb_fragment0_count"], 8)
        self.assertEqual(actual["urb_fragment1_count"], 22)
        self.assertEqual(actual["urb_fragment0_bytes"], 40960)
        self.assertEqual(actual["urb_fragment1_bytes"], 49152)
        state = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        emit = state.split("genX(emit_urb_config)(", 1)[1].split("#if GFX_VER == 9", 1)[0]
        self.assertLess(emit.index("genX(urb_workaround)"),
                        emit.index("GENX(3DSTATE_URB_VS)"))
        workaround = state.split("genX(urb_workaround)(struct", 1)[1].split(
            "static void\niris_emit_index_buffer", 1)[0]
        self.assertLess(workaround.index("GENX(3DSTATE_URB_VS)"),
                        workaround.index("GENX(PIPE_CONTROL)"))
        self.assertIn("pc.HDCPipelineFlushEnable = true;", workaround)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for URB constraints")
    def test_minimum_urb_constraints(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        device = (mesa / "src/intel/dev/intel_device_info.c").read_text()
        hw = device[device.index("#define GFX12_HW_INFO"):
                    device.index("#define GFX12_FEATURES")]
        minimum = hw[hw.index(".min_entries"):hw.index(".max_entries")]
        maximum = hw[hw.index(".max_entries"):]
        def vs_limit(text):
            return int(re.search(r"\[MESA_SHADER_VERTEX\]\s*=\s*(\d+)", text).group(1))
        low, high = vs_limit(minimum), vs_limit(maximum)
        self.assertEqual((low, high), (64, 3576))
        self.assertIn("/* For intel_stub_gpu */", hw)
        definitions = json.loads((mesa / "src/intel/dev/mesa_defs.json").read_text())
        self.assertEqual(definitions["16014912113"]["mesa_platforms"]
                         ["INTEL_PLATFORM_ADL"]["steppings"], "all")
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        values = actual["urb0_words"][1]
        entries = values & 0xffff
        entry_bytes = (((values >> 16) & 0x1ff) + 1) * 64
        start = (values >> 25) * 8192
        self.assertEqual(entries, low)
        self.assertLessEqual(entries, high)
        self.assertEqual(entries % 8, 0)
        self.assertEqual(start, actual["urb_push_bytes"])
        self.assertEqual(actual["urb_vs_bytes"],
                         ((entries * entry_bytes + 8191) // 8192) * 8192)
        required = start + actual["urb_vs_bytes"]
        self.assertEqual(actual["urb_required_bytes"], required)
        self.assertEqual(required, 40960)
        self.assertLessEqual(start + entries * entry_bytes, required)
        for stage in range(1, 4):
            self.assertEqual(actual[f"urb{stage}_words"][1] & 0xffff, 0)
            self.assertEqual(actual[f"urb{stage}_words"][1] >> 25, start // 8192)
        self.assertLess(entries, 192)
        self.assertEqual(actual["urb_per_poly"], 1)

    def test_vertex_payload_fetch_mapping(self):
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        offset = actual["vertex_payload_offset"]
        vb = actual["vertex_payload_buffer_words"]
        self.assertEqual(offset, 0x1b000 + 64)
        self.assertEqual(vb[1] | vb[2] << 32, 0x02000000 + offset)
        self.assertEqual(actual["vertex_payload_words"], actual["clip_vertices"])
        payload = struct.pack("<12I", *actual["vertex_payload_words"])
        stride = vb[0] & 0xfff
        self.assertEqual(vb[3], len(payload))
        self.assertLessEqual((offset & 4095) + len(payload), 4096)
        self.assertGreaterEqual(offset - 0x1b000, 48)
        self.assertEqual([struct.unpack_from("<4f", payload, vertex * stride)
                          for vertex in range(3)],
                         [(-.75, -.75, 0, 1), (.75, -.75, 0, 1), (-.75, .75, 0, 1)])
        self.assertEqual(3 * stride, len(payload))

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for pinned vertex comparison")
    def test_float4_vertex_fetch_contract(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        isl = (mesa / "src/intel/isl/isl.h").read_text()
        match = re.search(r"ISL_FORMAT_R32G32B32A32_FLOAT\s*=\s*(\d+)", isl)
        self.assertEqual(int(match.group(1)), 0)
        root = ET.parse(mesa / "src/intel/genxml/gen8.xml").getroot()
        control = root.find("enum[@name='3D_Vertex_Component_Control']/value[@name='STORE_SRC']")
        self.assertEqual(int(control.attrib["value"]), 1)
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        stride = actual["vertex_buffer_words"][0] & 0xfff
        size = actual["vertex_buffer_words"][3]
        source_offset = actual["vertex_element_words"][0] & 0xfff
        data = struct.pack("<12I", *actual["clip_vertices"])
        fetched = []
        for vertex in range(3):
            start = vertex * stride + source_offset
            self.assertLessEqual(start + 16, size)
            fetched.append(struct.unpack_from("<4f", data, start))
        self.assertEqual(fetched, [(-.75, -.75, 0, 1),
                                   (.75, -.75, 0, 1), (-.75, .75, 0, 1)])
        self.assertEqual(3 * stride + source_offset, size)  # Fourth vertex is outside.
        self.assertEqual(actual["vertex_buffer_masks"][1:3], [0, 0])
        self.assertEqual(actual["instancing_words"][1:], [0, 0])

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for pinned viewport comparison")
    def test_viewport_xml_and_coordinate_round_trip(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        name = "SF_CLIP_VIEWPORT"
        def inherited(filename):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            direct = root.find(f"struct[@name='{name}']")
            if direct is not None:
                return filename, direct
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    result = inherited(imported.attrib["name"])
                    if result is not None:
                        return result
            return None
        origin, definition = inherited("gen12.xml")
        self.assertEqual(origin, "gen8.xml")
        self.assertEqual(int(definition.attrib["length"]), 16)
        values = {
            "Viewport Matrix Element m00": 32.0, "Viewport Matrix Element m11": 32.0,
            "Viewport Matrix Element m22": 1.0, "Viewport Matrix Element m30": 32.0,
            "Viewport Matrix Element m31": 32.0, "Viewport Matrix Element m32": 0.0,
            "X Min ViewPort": 0.0, "X Max ViewPort": 63.0,
            "Y Min ViewPort": 0.0, "Y Max ViewPort": 63.0,
            "X Min Clip Guardband": -512.0, "X Max Clip Guardband": 512.0,
            "Y Min Clip Guardband": -512.0, "Y Max Clip Guardband": 512.0,
        }
        words, masks = [0] * 16, [0] * 16
        for field in definition.findall("field"):
            if field.attrib["name"] not in values:
                continue
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            self.assertEqual(end - start + 1, 32)
            self.assertEqual(field.attrib["type"], "float")
            words[start // 32] = struct.unpack("<I", struct.pack(
                "<f", values[field.attrib["name"]]))[0]
            masks[start // 32] = 0xffffffff
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["viewport_words"], words)
        self.assertEqual(actual["viewport_masks"], masks)
        decode = lambda value: struct.unpack("<f", struct.pack("<I", value))[0]
        viewport = list(map(decode, actual["viewport_words"]))
        vertices = list(map(decode, actual["clip_vertices"]))
        screen = []
        for i in range(3):
            x, y, z, w = vertices[i * 4:i * 4 + 4]
            self.assertEqual(w, 1)
            self.assertTrue(-w <= x <= w and -w <= y <= w and 0 <= z <= w)
            screen.append(tuple(vertices[i * 4 + axis] / w * viewport[axis] +
                                viewport[3 + axis] for axis in range(3)))
        self.assertEqual(screen, [(8, 8, 0), (56, 8, 0), (8, 56, 0)])
        # No half-pixel translation: pixel centers sample x+y<64.
        covered = sum(1 for y in range(64) for x in range(64)
                      if x + .5 >= 8 and y + .5 >= 8 and x + y + 1 < 64)
        self.assertEqual(covered, 1128)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for pinned surface comparison")
    def test_float_red_format_is_renderable_single_channel_32bpp(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        isl = mesa / "src/intel/isl"
        self.assertRegex((isl / "isl.h").read_text(),
                         r"ISL_FORMAT_R32_FLOAT\s*=\s*216\b")
        layout = (isl / "isl_format_layout.csv").read_text()
        line = next(line for line in layout.splitlines()
                    if line.split(",", 1)[0].strip() == "R32_FLOAT")
        fields = [field.strip() for field in line.split(",")]
        self.assertEqual(fields[1:9], ["32", "1", "1", "1", "sf32", "", "", ""])
        self.assertEqual(fields[-3:-1], ["r", "linear"])
        formats = (isl / "isl_format.c").read_text()
        support = re.search(r"SF\(([^)\n]+),\s*R32_FLOAT\)", formats)
        self.assertIsNotNone(support)
        columns = [field.strip() for field in support.group(1).split(",")]
        self.assertEqual(columns[4], "Y")  # RT column, no alpha/blending required.

    def test_msaa2_surface_memory_layout(self):
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["msaa2_layout"], [
            0x20000, 2 * 1024 * 1024, 2048, 512, 128,
            0x31D000, 1024 * 1024, 2048,
        ])

    def test_msaa2_ppgtt_mapping_request(self):
        with tempfile.TemporaryDirectory() as directory:
            run_state_test(Path(directory))

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for transition XML comparison")
    def test_msaa2_transition_against_gen12_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        packet = ET.parse(mesa / "src/intel/genxml/gen12.xml").getroot().find(
            "instruction[@name='PIPE_CONTROL']")
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        profiles = (
            ("flush", {"Render Target Cache Flush Enable": 1,
                       "Tile Cache Flush Enable": 1,
                       "Command Streamer Stall Enable": 1,
                       "Post Sync Operation": 1,
                       "Texture Cache Invalidation Enable": 0,
                       "Destination Address Type": 0,
                       "Address": 0x02620080}),
            ("invalidate", {"Render Target Cache Flush Enable": 0,
                            "Tile Cache Flush Enable": 0,
                            "Command Streamer Stall Enable": 0,
                            "Post Sync Operation": 0,
                            "Texture Cache Invalidation Enable": 1,
                            "Address": 0}),
        )
        for prefix, fields in profiles:
            words = actual[f"msaa2_transition_{prefix}_words"]
            masks = actual[f"msaa2_transition_{prefix}_masks"]
            value = sum(word << (32 * i) for i, word in enumerate(words))
            known = sum(mask << (32 * i) for i, mask in enumerate(masks))
            for name, expected in fields.items():
                field = packet.find(f"field[@name='{name}']")
                start, end = int(field.attrib["start"]), int(field.attrib["end"])
                mask = (1 << (end - start + 1)) - 1
                self.assertEqual((known >> start) & mask, mask, name)
                self.assertEqual((value >> start) & mask,
                                 (expected >> 2) if name == "Address" else expected,
                                 name)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for pinned surface comparison")
    def test_msaa2_surface_fields_against_gen12_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        surface = ET.parse(mesa / "src/intel/genxml/gen12.xml").getroot().find(
            "struct[@name='RENDER_SURFACE_STATE']")
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))

        def field_value(words, masks, name):
            field = surface.find(f"field[@name='{name}']")
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            width = end - start + 1
            value = sum(word << (32 * index) for index, word in enumerate(words))
            known = sum(mask << (32 * index) for index, mask in enumerate(masks))
            self.assertEqual((known >> start) & ((1 << width) - 1),
                             (1 << width) - 1, name)
            return (value >> start) & ((1 << width) - 1)

        common = {
            "Surface Horizontal Alignment": 1,
            "Surface Vertical Alignment": 1,
            "Surface Format": 192,
            "Surface Type": 1,
            "Surface QPitch": 128,
            "MOCS": 6,
            "Width": 511,
            "Height": 511,
            "Surface Pitch": 2047,
            "Mip Tail Start LOD": 1,
        }
        source = actual["msaa2_source_surface_words"]
        source_masks = actual["msaa2_source_surface_masks"]
        resolve = actual["msaa2_resolve_surface_words"]
        resolve_masks = actual["msaa2_resolve_surface_masks"]
        for name, value in common.items():
            self.assertEqual(field_value(source, source_masks, name), value, name)
            self.assertEqual(field_value(resolve, resolve_masks, name), value, name)
        isl = (mesa / "src/intel/isl/isl.h").read_text()
        self.assertRegex(isl, r"ISL_FORMAT_B8G8R8A8_UNORM\s*=\s*192\s*,")
        self.assertEqual(field_value(resolve, resolve_masks,
                                    "Tiled Resource Mode"), 0)
        source_values = {
            "Tile Mode": 3,
            "Standard Tiling Mode Extensions": 0,
            "Tile Address Mapping Mode": 0,
            "Number of Multisamples": 1,
            "Multisampled Surface Storage Format": 0,
            "Tiled Resource Mode": 2,
            "Surface Base Address": 0x02020000,
        }
        resolve_values = {
            "Tile Mode": 0,
            "Standard Tiling Mode Extensions": 0,
            "Tile Address Mapping Mode": 0,
            "Number of Multisamples": 0,
            "Multisampled Surface Storage Format": 0,
            "Tiled Resource Mode": 0,
            "Surface Base Address": 0x0231D000,
        }
        for name, value in source_values.items():
            self.assertEqual(field_value(source, source_masks, name), value, name)
        for name, value in resolve_values.items():
            self.assertEqual(field_value(resolve, resolve_masks, name), value, name)
        self.assertEqual(source_masks[3] & (3 << 19), 3 << 19)
        self.assertEqual(resolve_masks[3] & (3 << 19), 3 << 19)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for pinned surface comparison")
    def test_rgb_no_aux_surface_fields_against_xml(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        surface = ET.parse(mesa / "src/intel/genxml/gen12.xml").getroot().find(
            "struct[@name='RENDER_SURFACE_STATE']")
        additions = {
            "Base Mip Level": (51, 55),
            "Render Target And Sample Unorm Rotation": (157, 158),
            "Decompress In L3": (159, 159),
            "Auxiliary Surface Pitch": (195, 203),
            "Auxiliary Surface QPitch": (208, 222),
            "Memory Compression Mode": (255, 255),
        }
        old_masks = [0xfffff13f, 0xff007fff, 0xbfff3fff, 0xffe3ffff,
                     0x1ffffff8, 0xfeec4fff, 7, 0x4fff0fff,
                     0xffffffff, 0xffffffff, 0xfffff400, 0xffffffff,
                     0xffffffc0, 0xffff, 0, 0]
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        for name, bounds in additions.items():
            field = surface.find(f"field[@name='{name}']")
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            self.assertEqual((start, end), bounds)
            mask = ((1 << (end - start + 1)) - 1) << (start % 32)
            self.assertEqual(old_masks[start // 32] & mask, 0)
            old_masks[start // 32] |= mask
            self.assertEqual(actual["surface_words"][start // 32] & mask, 0)
        self.assertEqual(actual["surface_masks"], old_masks)
        # XML overlays DW6 with planar UV fields. Do not mark the gaps or
        # UV controls known merely because their stored candidate value is 0.
        self.assertEqual(actual["surface_masks"][6] & 0x8000f000, 0)
        self.assertEqual(actual["surface_masks"][4] & 7, 0)  # Palette index.

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for pinned workaround comparison")
    def test_adln_sba_sync_workarounds(self):
        mesa = Path(MESA)
        self.assertEqual((mesa / "VERSION").read_text().strip(), "24.3.0")
        definitions = json.loads((mesa / "src/intel/dev/mesa_defs.json").read_text())
        for number in ("1409600907", "14010840176"):
            self.assertEqual(
                definitions[number]["mesa_platforms"]["INTEL_PLATFORM_ADL"]["steppings"],
                "all")
        self.assertNotIn("INTEL_PLATFORM_ADL",
                         definitions["16013000631"]["mesa_platforms"])
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        before, after = actual["sync_before_words"], actual["sync_after_words"]
        self.assertTrue(before[1] & (1 << 0))   # Depth flush.
        self.assertTrue(before[1] & (1 << 13))  # Added depth stall.
        self.assertFalse(after[1] & (1 << 3))   # Replaced constant invalidate.
        self.assertTrue(after[0] & (1 << 9))   # HDC flush, in DW0, not DW1.
        self.assertTrue(after[1] & (1 << 2))   # State invalidate.
        self.assertFalse(after[1] & (1 << 11))  # No DG2-only instruction WA.

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for pinned XML comparison")
    def test_pinned_xml_field_positions(self):
        xml = Path(MESA) / "src/intel/genxml"
        self.assertEqual((Path(MESA) / "VERSION").read_text().strip(), "24.3.0")
        # Gen12 overrides PS; VS is inherited unchanged from Gen11.
        root12 = ET.parse(xml / "gen12.xml").getroot()
        self.assertIsNone(root12.find("instruction[@name='3DSTATE_VS']"))
        self.assertIsNone(root12.find("import/exclude[@name='3DSTATE_VS']"))
        self.assertIsNone(root12.find("instruction[@name='3DSTATE_PS_EXTRA']"))
        self.assertIsNone(root12.find("import/exclude[@name='3DSTATE_PS_EXTRA']"))
        vs = ET.parse(xml / "gen11.xml").getroot().find("instruction[@name='3DSTATE_VS']")
        ps = root12.find("instruction[@name='3DSTATE_PS']")
        ps_extra = ET.parse(xml / "gen11.xml").getroot().find(
            "instruction[@name='3DSTATE_PS_EXTRA']")
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        profiles = [
            ("vs", vs, {
                "Binding Table Entry Count": 0, "Sampler Count": 0,
                "Per-Thread Scratch Space": 0, "Scratch Space Base Pointer": 0,
                "Vertex URB Entry Read Offset": 0,
                "Vertex URB Entry Read Length": 1,
                "Dispatch GRF Start Register For URB Data": 2,
                "Enable": 1, "SIMD8 Dispatch Enable": 1, "Statistics Enable": 1,
                "Maximum Number of Threads": 545}),
            ("ps", ps, {
                "Binding Table Entry Count": 1, "Sampler Count": 0,
                "Per Thread Scratch Space": 0, "Scratch Space Base Pointer": 0,
                "8 Pixel Dispatch Enable": 1, "16 Pixel Dispatch Enable": 1,
                "32 Pixel Dispatch Enable": 0, "Dual SIMD8 Dispatch Enable": 0,
                "Render Target Resolve Type": 0, "Render Target Fast Clear Enable": 0,
                "Overlapping Subspans Enable": 0, "Maximum Number of Threads Per PSD": 63,
                "Dispatch GRF Start Register For Constant/Setup Data 0": 2,
                "Dispatch GRF Start Register For Constant/Setup Data 1": 0,
                "Dispatch GRF Start Register For Constant/Setup Data 2": 2}),
            ("ps_extra", ps_extra, {
                "Pixel Shader Valid": 1, "Pixel Shader Computed Depth Mode": 0,
                "Pixel Shader Kills Pixel": 0, "Attribute Enable": 0,
                "Pixel Shader Uses Source Depth": 0, "Pixel Shader Uses Source W": 0,
                "Pixel Shader Is Per Sample": 0, "oMask Present to Render Target": 0,
                "Pixel Shader Pulls Bary": 0, "Pixel Shader Computes Stencil": 0,
                "Pixel Shader Requires Subpixel Sample Offsets": 0,
                "Pixel Shader Requires Non-Perspective Bary Plane Coefficients": 0,
                "Pixel Shader Requires Perspective Bary Plane Coefficients": 0,
                "Pixel Shader Requires Source Depth and/or W Plane Coefficients": 0}),
        ]
        for stage, instruction, values in profiles:
            packed, mask = 0, 0
            for field in instruction.findall("field"):
                name = field.attrib["name"]
                if name in values or "default" in field.attrib:
                    value = values[name] if name in values else int(field.attrib["default"])
                    start, end = int(field.attrib["start"]), int(field.attrib["end"])
                    self.assertLess(value, 1 << (end - start + 1))
                    packed |= value << start
                    mask |= ((1 << (end - start + 1)) - 1) << start
            length = int(instruction.attrib["length"])
            self.assertEqual(actual[f"{stage}_words"],
                             [(packed >> (32 * i)) & 0xffffffff for i in range(length)])
            self.assertEqual(actual[f"{stage}_masks"],
                             [(mask >> (32 * i)) & 0xffffffff for i in range(length)])
        for stage, instruction in (("vs", vs), ("ps", ps)):
            field = instruction.find("field[@name='Scratch Space Base Pointer']")
            self.assertEqual((int(field.attrib["start"]), int(field.attrib["end"])),
                             (138, 191))
            self.assertEqual(field.attrib["type"], "address")
            self.assertEqual(actual[f"{stage}_words"][4:6], [0, 0])
            self.assertEqual(actual[f"{stage}_masks"][4:6], [0xfffffc0f, 0xffffffff])
        state = (Path(MESA) / "src/gallium/drivers/iris/iris_state.c").read_text()
        scratch = state.split("pin_scratch_space(struct iris_context", 1)[1]
        scratch = scratch.split("return scratch_addr;", 1)[0]
        self.assertIn("uint32_t scratch_addr = 0;", scratch)
        self.assertIn("if (shader->total_scratch > 0)", scratch)
        self.assertIn("scratch_addr = scratch_bo->address;", scratch)
        dispatch = state.split("#define INIT_THREAD_DISPATCH_FIELDS(", 1)[1]
        dispatch = dispatch.split("#define SCRATCH_SPACE_BUFFER_SHIFT", 1)[0]
        self.assertIn("if (shader->total_scratch)", dispatch)
        self.assertIn("INIT_THREAD_SCRATCH_SIZE(pkt)", dispatch)
        ps_dynamic = state.split("uint32_t ps_state[GENX(3DSTATE_PS_length)] = {0};", 1)[1]
        self.assertIn("ps.ScratchSpaceBasePointer =", ps_dynamic)
        self.assertIn("rw_bo(NULL, scratch_addr, IRIS_DOMAIN_NONE);", ps_dynamic)


class IntegrationEdits(unittest.TestCase):
    def test_idempotent_append_and_conflict(self):
        text = f"\n{shader_build.MARKER}\nexample\n"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "meson.build"
            path.write_text("original\n")
            shader_build.append_once(path, text)
            shader_build.append_once(path, text)
            self.assertEqual(path.read_text(), "original\n" + text)
            path.write_text(path.read_text() + "unrelated trailing edit\n")
            with self.assertRaisesRegex(ValueError, "conflicting"):
                shader_build.append_once(path, text)


class VertexColorPixelOracle(unittest.TestCase):
    def test_reverse_red_matches_exact_rational_oracle_for_all_pixels(self):
        from fractions import Fraction

        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        start = source.index("#if defined(GPU_TEST_3D_RCS_TRIANGLE_COLOR)",
                             source.index("static uint32_t tk3d_test_pixel"))
        end = source.index("\n#if defined(GPU_TEST_3D_RCS_STORE_ENTRY)", start)
        main = r'''
int main(void) {
    uint32_t x, y;
    for (y = 0; y < 64; y++)
        for (x = 0; x < 64; x++)
            printf("%08X %08X\n", tk3d_reverse_red_test_pixel(x, y),
                tk3d_vertex_color_test_pixel(x, y));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            cfile, binary = Path(directory) / "oracle.c", Path(directory) / "oracle"
            cfile.write_text('#include <stdio.h>\n#include "i915_tkernel_3d_lib.h"\n' +
                             source[start:end] + main)
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_REVERSE_RED=1",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            lines = subprocess.check_output([str(binary)], text=True).splitlines()
        self.assertEqual(len(lines), 4096)
        covered, halfway = 0, 0
        for index, line in enumerate(lines):
            pixel, baseline = (int(value, 16) for value in line.split())
            x, y = index % 64, index // 64
            self.assertEqual(pixel & 0xFF00FFFF, baseline & 0xFF00FFFF)
            if x < 8 or y < 8 or x + y >= 63:
                self.assertEqual(pixel, baseline)
                continue
            covered += 1
            red = round(Fraction(255 * (x + y - 15), 48))
            green = round(Fraction(255 * (2 * x - 15), 96))
            blue = round(Fraction(255 * (2 * y - 15), 96))
            self.assertEqual(pixel, 0xFF000000 | red << 16 | green << 8 | blue)
            if x + y == 39:
                self.assertEqual(red, 128)
                halfway += 1
        self.assertEqual(covered, 1128)
        self.assertEqual(halfway, 24)

    def test_horizontal_shift_preserves_colors_coverage_and_halfway_boundary(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        start = source.index("#if defined(GPU_TEST_3D_RCS_TRIANGLE_COLOR)",
                             source.index("static uint32_t tk3d_test_pixel"))
        end = source.index("\n#if defined(GPU_TEST_3D_RCS_STORE_ENTRY)", start)
        main = r'''
int main(void) {
    uint32_t x, y, covered = 0, red_halfway = 0;
    for (y = 0; y < 64; y++) {
        for (x = 0; x < 64; x++) {
            uint32_t pixel = tk3d_shifted_vertex_color_test_pixel(x, y);
            assert(pixel == (x == 0U ? I915_TKERNEL_3D_TEST_BACKGROUND :
                tk3d_vertex_color_test_pixel(x - 1U, y)));
            if (pixel != I915_TKERNEL_3D_TEST_BACKGROUND) {
                covered++;
                if (x + y == 40U) {
                    assert(((pixel >> 16) & 255U) == 128U);
                    red_halfway++;
                }
            }
        }
    }
    assert(covered == 1128U);
    assert(red_halfway == 24U);
    assert(tk3d_shifted_vertex_color_test_pixel(8, 8) ==
        I915_TKERNEL_3D_TEST_BACKGROUND);
    assert(tk3d_shifted_vertex_color_test_pixel(9, 8) == 0xFFFA0303U);
    assert(tk3d_shifted_vertex_color_test_pixel(32, 8) == 0xFF807D03U);
    assert(tk3d_shifted_vertex_color_test_pixel(55, 8) == 0xFF05F703U);
    assert(tk3d_shifted_vertex_color_test_pixel(56, 8) ==
        I915_TKERNEL_3D_TEST_BACKGROUND);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            cfile, binary = Path(directory) / "oracle.c", Path(directory) / "oracle"
            cfile.write_text('#include <assert.h>\n#include "i915_tkernel_3d_lib.h"\n' +
                             source[start:end] + main)
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=1",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR_SHIFT_X=1", "-I", str(ROOT),
                 str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_rounding_boundaries_and_coverage(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        start = source.index("#if defined(GPU_TEST_3D_RCS_TRIANGLE_COLOR)",
                             source.index("static uint32_t tk3d_test_pixel"))
        end = source.index("#endif", start) + len("#endif")
        oracle = source[start:end]
        main = r'''
int main(void) {
    uint32_t x, y, covered = 0, red_halfway_128 = 0;
    assert(tk3d_round_unorm8(5, 2) == 2);
    assert(tk3d_round_unorm8(7, 2) == 4);
    assert(tk3d_vertex_color_test_pixel(8, 8) == 0xFFFA0303U);
    assert(tk3d_vertex_color_test_pixel(31, 8) == 0xFF807D03U);
    assert(tk3d_vertex_color_test_pixel(54, 8) == 0xFF05F703U);
    assert(tk3d_vertex_color_test_pixel(8, 54) == 0xFF0503F7U);
    assert(tk3d_vertex_color_test_pixel(55, 8) == I915_TKERNEL_3D_TEST_BACKGROUND);
    for (y = 0; y < 64; y++) {
        for (x = 0; x < 64; x++) {
            uint32_t pixel = tk3d_vertex_color_test_pixel(x, y);
            if (pixel != I915_TKERNEL_3D_TEST_BACKGROUND) {
                covered++;
                if ((255U * (63U - x - y)) % 48U == 24U &&
                    (255U * (63U - x - y)) / 48U == 127U) {
                    assert(((pixel >> 16) & 0xFFU) == 128U);
                    red_halfway_128++;
                }
            }
        }
    }
    assert(covered == 1128);
    assert(red_halfway_128 == 24);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            cfile, binary = Path(directory) / "oracle.c", Path(directory) / "oracle"
            cfile.write_text('#include <assert.h>\n#include "i915_tkernel_3d_lib.h"\n' +
                             oracle + main)
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=1", "-I", str(ROOT),
                 str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


class ConstantHalfPixelOracle(unittest.TestCase):
    def test_constant_half_coverage_and_expected_unorm_pixel(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        start = source.index("static uint32_t tk3d_test_pixel")
        end = source.index("#if defined(GPU_TEST_3D_RCS_TRIANGLE_COLOR)", start)
        oracle = source[start:end]
        main = r'''
int main(void) {
    uint32_t x, y, covered = 0;
    for (y = 0; y < 64; y++) {
        for (x = 0; x < 64; x++) {
            uint32_t expected = tk3d_constant_half_test_pixel(x, y);
            if (expected != I915_TKERNEL_3D_TEST_BACKGROUND) {
                assert(expected == 0xFF800000U);
                covered++;
            }
        }
    }
    assert(covered == 1128);
    assert(tk3d_constant_half_test_pixel(8, 8) == 0xFF800000U);
    assert(tk3d_constant_half_test_pixel(55, 8) ==
           I915_TKERNEL_3D_TEST_BACKGROUND);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            cfile, binary = Path(directory) / "oracle.c", Path(directory) / "oracle"
            cfile.write_text('#include <assert.h>\n#include "i915_tkernel_3d_lib.h"\n' +
                             oracle + main)
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_CONSTANT_HALF=1", "-I", str(ROOT),
                 str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


class VaryingHalfPixelOracle(unittest.TestCase):
    def test_constant_half_vertex_varying_coverage_and_expected_pixel(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        start = source.index("static uint32_t tk3d_test_pixel")
        end = source.index("#if defined(GPU_TEST_3D_RCS_TRIANGLE_COLOR)", start)
        oracle = source[start:end]
        main = r'''
int main(void) {
    uint32_t x, y, covered = 0;
    for (y = 0; y < 64; y++) {
        for (x = 0; x < 64; x++) {
            uint32_t expected = tk3d_varying_half_test_pixel(x, y);
            if (expected != I915_TKERNEL_3D_TEST_BACKGROUND) {
                assert(expected == 0xFF800000U);
                covered++;
            }
        }
    }
    assert(covered == 1128);
    assert(tk3d_varying_half_test_pixel(8, 8) == 0xFF800000U);
    assert(tk3d_varying_half_test_pixel(55, 8) ==
           I915_TKERNEL_3D_TEST_BACKGROUND);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            cfile, binary = Path(directory) / "oracle.c", Path(directory) / "oracle"
            cfile.write_text('#include <assert.h>\n#include "i915_tkernel_3d_lib.h"\n' +
                             oracle + main)
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-DGPU_TEST_3D_RCS_TRIANGLE_VARYING_HALF=1", "-I", str(ROOT),
                 str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


class TextureMemoryPlan(unittest.TestCase):
    def test_texture_mapping_and_rejection(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        engine = (ROOT / "i915_gpu_engine.c").read_text()

        def part(text, start, end):
            return text[text.index(start):text.index(end)]

        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include "i915_tkernel_3d_lib.h"
#define GPU_TEST_DEVICE_ADL_N 0x46D2U
#define GPU_TEST_VENDOR_INTEL 0x8086U
#define GPU_TEST_PAGE_SIZE 4096U
static unsigned log_count;
static void gpu_log(const char *text) { assert(text); log_count++; }
''' + part(engine, "static int gpu_engine_lrc_overlap(",
           "static int gpu_engine_blt_batch_expected(") + \
            part(engine, "    int i915_gpu_engine_plan_dma_memory(",
                 "static int gpu_engine_stolen_bounds(") + \
            part(engine, "static int gpu_engine_ppgtt_validate_request(",
                 "int i915_gpu_engine_plan_init_ppgtt(") + \
            part(engine, "int i915_gpu_engine_build_mocs(",
                 "static uint32_t gpu_engine_mocs_offset(") + \
            part(source, "static uint32_t tk3d_smoke_missing(void)",
                 "static void tk3d_log_missing_dependencies(") + \
            part(source, "static int tk3d_rcs_render_target(",
                 "static int tk3d_rcs_msaa2_layout(") + \
            part(source, "static int tk3d_rcs_texture_request(",
                 "static int tk3d_rcs_texture_sampler_fields(") + \
            part(source, "static int tk3d_rcs_texture_surface_fields(",
                 "static int tk3d_rcs_msaa2_surface_fields(") + r'''
static struct i915_gpu_engine_ppgtt_request base, extended, changed, saved;
static struct i915_gpu_engine_ppgtt_image base_image, extended_image;
static struct i915_tkernel_3d_rcs_texture_layout layout, altered, saved_layout;
static struct i915_tkernel_3d_rcs_surface_fields surface, bad_surface, saved_surface;
static struct i915_gpu_engine_memory_plan memory;

static void set_base(uint32_t aperture) {
    uint32_t i, offsets[12], tail;
    assert(i915_gpu_engine_plan_dma_memory(aperture, I915_TKERNEL_3D_RCS_CAPACITY,
        &memory) == 0);
    memset(&base, 0, sizeof(base));
    base.generation = 9;
    base.virtual_base = aperture;
    base.pat_index = 3;
    base.mapping_count = 12;
    for (i = 0; i < I915_GPU_ENGINE_PPGTT_TABLES; i++)
        base.table_physical[i] = memory.stolen_phys + memory.reserved_bytes -
            (I915_GPU_ENGINE_PPGTT_TABLES - i) * 4096ULL;
    offsets[0] = memory.blocks[3].offset;
    offsets[1] = memory.blocks[4].offset;
    offsets[2] = memory.blocks[5].offset;
    for (i = 3; i < 7; i++)
        offsets[i] = memory.blocks[5].offset + (i - 2) * 4096U;
    tail = memory.blocks[5].offset + memory.blocks[5].bytes + 4096U;
    for (i = 7; i < 12; i++)
        offsets[i] = tail + (i - 7) * 4096U;
    for (i = 0; i < 12; i++) {
        base.mappings[i].virtual_address = aperture + offsets[i];
        base.mappings[i].physical_address = memory.stolen_phys + offsets[i];
    }
    base.mappings[1000].virtual_address = 99;
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46d2, &base, &base_image) == 0);
}
static void unchanged_on_invalid(void) {
    unsigned before = log_count;
    extended = saved;
    layout = saved_layout;
    assert(i915_tkernel_3d_build_rcs_texture_request(
        &memory, &base, &base_image, &extended, &layout) != 0);
    assert(log_count > before);
    assert(memcmp(&extended, &saved, sizeof(saved)) == 0);
    assert(memcmp(&layout, &saved_layout, sizeof(layout)) == 0);
}
int main(void) {
    uint32_t i, a, bit, width, height;
    uint64_t saved_entry;
    for (a = 0; a < 2; a++) {
        set_base(a ? 0x04000000U : 0x02000000U);
        for (height = 1U; height <= 64U; height++)
            for (width = 1U; width <= 64U; width++) {
                uint32_t pitch = ((width + 15U) / 16U) * 64U;
                uint32_t page_bytes;
                uint32_t expected[16] = {0};
                page_bytes = ((pitch * height + 4095U) / 4096U) * 4096U;
                assert(tk3d_rcs_texture_request(&memory, &base, &base_image,
                    width, height, &extended, &layout, NULL, NULL) == 0);
                assert(layout.pitch == pitch && layout.image_bytes == pitch * height &&
                    layout.page_bytes == page_bytes && layout.image_bytes <= layout.page_bytes);
                assert(extended.mapping_count == base.mapping_count + page_bytes / 4096U);
                for (i = 0U; i < page_bytes / 4096U; i++) {
                    assert(extended.mappings[base.mapping_count + i].virtual_address ==
                        layout.virtual_address + i * 4096U);
                    assert(extended.mappings[base.mapping_count + i].physical_address ==
                        layout.physical_address + i * 4096U);
                }
                assert(i915_tkernel_3d_build_rcs_texture_surface_fields(
                    &memory, &base, &base_image, &extended, &layout, &surface) == 0);
                expected[0] = 0x2301c03fU;
                expected[1] = 0x86000000U | ((height + 3U) / 4U);
                expected[2] = ((height - 1U) << 16) | (width - 1U);
                expected[3] = pitch - 1U;
                expected[5] = 0x100U;
                expected[7] = 0x09770000U;
                expected[8] = (uint32_t)layout.virtual_address;
                for (i = 0U; i < 16U; i++)
                    assert(surface.words[i] == expected[i]);
            }
        assert(tk3d_rcs_texture_request(&memory, &base, &base_image,
            0U, 1U, &extended, &layout, NULL, NULL) != 0);
        assert(tk3d_rcs_texture_request(&memory, &base, &base_image,
            65U, 1U, &extended, &layout, NULL, NULL) != 0);
        assert(tk3d_rcs_texture_request(&memory, &base, &base_image,
            1U, 65U, &extended, &layout, NULL, NULL) != 0);
        assert(i915_tkernel_3d_build_rcs_texture_request(
            &memory, &base, &base_image, &extended, &layout) == 0);
        assert(i915_tkernel_3d_verify_rcs_texture_request(
            &memory, &base, &base_image, &extended, &layout) == 0);
        assert(layout.offset == memory.blocks[4].offset + 4096U);
        assert(layout.virtual_address == base.virtual_base + layout.offset);
        assert(layout.physical_address == memory.stolen_phys + layout.offset);
        assert(layout.width == 16 && layout.height == 16 && layout.pitch == 64);
        assert(layout.image_bytes == 1024 && layout.page_bytes == 4096);
        assert(layout.missing_dependencies == 0x3f && !layout.execution_permitted);
        assert(extended.mapping_count == base.mapping_count + 1);
        assert(extended.mappings[1000].virtual_address == 0);
        assert(i915_tkernel_3d_build_rcs_texture_surface_fields(
            &memory, &base, &base_image, &extended, &layout, &surface) == 0);
        assert(i915_tkernel_3d_verify_rcs_texture_surface_fields(
            &memory, &base, &base_image, &extended, &layout, &surface) == 0);
        assert(surface.missing_dependencies == 0x3f && !surface.execution_permitted);
        for (i = 0; i < I915_TKERNEL_3D_RCS_SURFACE_DWORDS; i++) {
            printf("%08x %08x\n", surface.words[i], surface.known_bits[i]);
            for (bit = 0; bit < 32; bit++) {
                bad_surface = surface;
                bad_surface.words[i] ^= 1U << bit;
                assert(i915_tkernel_3d_verify_rcs_texture_surface_fields(
                    &memory, &base, &base_image, &extended, &layout, &bad_surface) != 0);
                bad_surface = surface;
                bad_surface.known_bits[i] ^= 1U << bit;
                assert(i915_tkernel_3d_verify_rcs_texture_surface_fields(
                    &memory, &base, &base_image, &extended, &layout, &bad_surface) != 0);
            }
        }
        bad_surface = surface; bad_surface.execution_permitted = 1U;
        assert(i915_tkernel_3d_verify_rcs_texture_surface_fields(
            &memory, &base, &base_image, &extended, &layout, &bad_surface) != 0);
        bad_surface = surface; bad_surface.missing_dependencies = 0U;
        assert(i915_tkernel_3d_verify_rcs_texture_surface_fields(
            &memory, &base, &base_image, &extended, &layout, &bad_surface) != 0);
        assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46d2, &extended, &extended_image) == 0);
        assert(i915_gpu_engine_verify_ppgtt(0x8086, 0x46d2, &extended, &extended_image) == 0);
        for (i = 0; i < I915_GPU_ENGINE_PPGTT_TABLES * I915_GPU_ENGINE_PPGTT_ENTRIES; i++) {
            uint32_t page = i / I915_GPU_ENGINE_PPGTT_ENTRIES;
            uint32_t index = i % I915_GPU_ENGINE_PPGTT_ENTRIES;
            if (page == 3U + (layout.offset >> 21) &&
                index == ((layout.virtual_address >> 12) & 511U)) {
                assert(base_image.tables[page][index] == 0);
                assert(extended_image.tables[page][index] == (layout.physical_address | 27ULL));
            } else {
                assert(base_image.tables[page][index] == extended_image.tables[page][index]);
            }
        }
        for (i = 0; i < sizeof(layout); i++) {
            altered = layout;
            ((unsigned char *)&altered)[i] ^= 1U;
            assert(i915_tkernel_3d_verify_rcs_texture_request(
                &memory, &base, &base_image, &extended, &altered) != 0);
        }
        changed = extended; changed.mappings[0].physical_address ^= 4096;
        assert(i915_tkernel_3d_verify_rcs_texture_request(
            &memory, &base, &base_image, &changed, &layout) != 0);
        changed = extended; changed.mappings[base.mapping_count].virtual_address ^= 4096;
        assert(i915_tkernel_3d_verify_rcs_texture_request(
            &memory, &base, &base_image, &changed, &layout) != 0);
        changed = extended; changed.mappings[1000].virtual_address = 99;
        assert(i915_tkernel_3d_verify_rcs_texture_request(
            &memory, &base, &base_image, &changed, &layout) != 0);
        changed = extended; changed.table_physical[0] ^= 4096;
        assert(i915_tkernel_3d_verify_rcs_texture_request(
            &memory, &base, &base_image, &changed, &layout) != 0);
    }
    memset(&saved, 0xa5, sizeof(saved));
    memset(&saved_layout, 0xa5, sizeof(saved_layout));
    saved_entry = base_image.tables[0][0];
    base_image.tables[0][0] ^= 1;
    unchanged_on_invalid();
    base_image.tables[0][0] = saved_entry;
    base.mapping_count = I915_GPU_ENGINE_PPGTT_MAPPINGS;
    unchanged_on_invalid();
    base.mapping_count = 12;
    memory.blocks[4].offset += 4096;
    unchanged_on_invalid();
    memory.blocks[4].offset -= 4096;
    base.mappings[1].virtual_address += 4096;
    base.mappings[1].physical_address += 4096;
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46d2, &base, &base_image) == 0);
    unchanged_on_invalid();
    base.mappings[1].virtual_address -= 4096;
    base.mappings[1].physical_address += 4096;
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46d2, &base, &base_image) == 0);
    unchanged_on_invalid();
    set_base(0x02000000U);
    assert(i915_tkernel_3d_build_rcs_texture_request(
        &memory, &base, &base_image, &extended, &layout) == 0);
    memset(&saved_surface, 0xa5, sizeof(saved_surface));
    surface = saved_surface;
    altered = layout; altered.pitch++;
    assert(i915_tkernel_3d_build_rcs_texture_surface_fields(
        &memory, &base, &base_image, &extended, &altered, &surface) != 0);
    assert(memcmp(&surface, &saved_surface, sizeof(surface)) == 0);
    changed = extended;
    changed.mappings[base.mapping_count].physical_address ^= 4096U;
    assert(i915_tkernel_3d_build_rcs_texture_surface_fields(
        &memory, &base, &base_image, &changed, &layout, &surface) != 0);
    assert(memcmp(&surface, &saved_surface, sizeof(surface)) == 0);
    assert(i915_tkernel_3d_build_rcs_texture_surface_fields(
        &memory, &base, &base_image, &extended, &layout, NULL) != 0);
    assert(i915_tkernel_3d_build_rcs_texture_surface_fields(
        &memory, &base, &base_image, &extended, &layout,
        (struct i915_tkernel_3d_rcs_surface_fields *)(void *)&layout) != 0);
    assert(i915_tkernel_3d_build_rcs_texture_request(
        &memory, &base, &base_image, &base, &layout) != 0);
    assert(i915_tkernel_3d_build_rcs_texture_request(
        NULL, &base, &base_image, &extended, &layout) != 0);
    assert(i915_tkernel_3d_build_rcs_texture_request(
        &memory, NULL, &base_image, &extended, &layout) != 0);
    assert(i915_tkernel_3d_build_rcs_texture_request(
        &memory, &base, NULL, &extended, &layout) != 0);
    assert(i915_tkernel_3d_build_rcs_texture_request(
        &memory, &base, &base_image, NULL, &layout) != 0);
    assert(i915_tkernel_3d_build_rcs_texture_request(
        &memory, &base, &base_image, &extended, NULL) != 0);
    for (i = 4; i < 256; i++) {
        uint32_t offset = memory.blocks[5].offset + 4096U + i * 4096U;
        base.mappings[base.mapping_count].virtual_address = base.virtual_base + offset;
        base.mappings[base.mapping_count].physical_address = memory.stolen_phys + offset;
        base.mapping_count++;
    }
    for (i = 0; i < 256; i++) {
        uint32_t offset = memory.blocks[5].offset + 2U * 4096U +
            1024U * 1024U + i * 4096U;
        base.mappings[base.mapping_count].virtual_address = base.virtual_base + offset;
        base.mappings[base.mapping_count].physical_address = memory.stolen_phys + offset;
        base.mapping_count++;
    }
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46d2, &base, &base_image) == 0);
    assert(i915_tkernel_3d_build_rcs_texture_request(
        &memory, &base, &base_image, &extended, &layout) == 0);
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46d2, &extended, &extended_image) == 0);
    assert(i915_gpu_engine_verify_ppgtt(0x8086, 0x46d2, &extended, &extended_image) == 0);
    assert(i915_tkernel_3d_verify_rcs_texture_request(
        &memory, &base, &base_image, &extended, &layout) == 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            cfile, binary = Path(directory) / "texture.c", Path(directory) / "texture"
            cfile.write_text(harness)
            subprocess.run(["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            lines = subprocess.check_output([str(binary)], text=True).splitlines()
        self.assertEqual(len(lines), 32)
        values = [tuple(int(value, 16) for value in line.split()) for line in lines]
        reference = [
            0x2301C03F, 0x86000004, 0x000F000F, 0x0000003F,
            0, 0x00000100, 0, 0x09770000, 0x0201C000, 0, 0, 0, 0, 0, 0, 0,
        ]
        probe = os.environ.get("I915_3D_TEXTURE_ISL_PROBE")
        if probe:
            output = subprocess.check_output([probe], text=True).splitlines()
            self.assertEqual(output[0], "size=1024 pitch=64 alignment=1 qpitch=16")
            self.assertEqual([int(word, 16) for word in output[1].split()], reference)
        for index, aperture in enumerate((0x02000000, 0x04000000)):
            expected = reference.copy()
            expected[8] = aperture + 0x1C000
            actual = values[index * 16:(index + 1) * 16]
            self.assertEqual([word for word, mask in actual], expected)
            self.assertTrue(all(word & ~mask == 0 for word, mask in actual))


class TextureTestData(unittest.TestCase):
    def test_fixed_vertices_image_and_full_pixel_oracle(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        start = source.index("int i915_tkernel_3d_build_rcs_texture_test_data(")
        end = source.index("static int tk3d_rcs_texture_request(", start)
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "i915_gpu_engine.h"
#include "i915_tkernel_3d_lib.h"
static unsigned log_count;
static void gpu_log(const char *text) { assert(text); log_count++; }
''' + source[start:end] + r'''
int main(void) {
    struct i915_tkernel_3d_rcs_texture_test_data data;
    uint32_t x, y, pixel = 123U;
    assert(i915_tkernel_3d_build_rcs_texture_test_data(NULL) == -1);
    assert(i915_tkernel_3d_rcs_texture_test_pixel(512U, 0U, &pixel) == -1);
    assert(i915_tkernel_3d_rcs_texture_test_pixel(0U, 512U, &pixel) == -1);
    assert(i915_tkernel_3d_rcs_texture_test_pixel(0U, 0U, NULL) == -1);
    assert(pixel == 123U && log_count == 4U);
    memset(&data, 0xA5, sizeof(data));
    assert(i915_tkernel_3d_build_rcs_texture_test_data(&data) == 0);
    assert(fwrite(&data, sizeof(data), 1U, stdout) == 1U);
    for (y = 0U; y < 512U; y++)
        for (x = 0U; x < 512U; x++) {
            assert(i915_tkernel_3d_rcs_texture_test_pixel(x, y, &pixel) == 0);
            assert(fwrite(&pixel, sizeof(pixel), 1U, stdout) == 1U);
        }
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            cfile, binary = Path(directory) / "texture_test.c", Path(directory) / "texture_test"
            cfile.write_text(harness)
            subprocess.run(["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            output = subprocess.check_output([str(binary)])
        self.assertEqual(len(output), (24 + 1024 + 512 * 512) * 4)
        vertices = struct.unpack_from("<24f", output)
        self.assertEqual(vertices, (
            -0.75, -0.75, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0,
            0.75, -0.75, 0.0, 1.0, 1.0, 0.0, 0.0, 1.0,
            -0.75, 0.75, 0.0, 1.0, 0.0, 1.0, 0.0, 1.0))
        page = struct.unpack_from("<1024I", output, 24 * 4)
        for v in range(16):
            for u in range(16):
                self.assertEqual(page[v * 16 + u],
                                 0xFF000000 | (u * 17 << 16) | (v * 17 << 8) | ((u ^ v) * 17))
        self.assertTrue(all(word == 0 for word in page[256:]))
        pixels = struct.unpack_from("<262144I", output, (24 + 1024) * 4)
        covered = 0
        for y in range(512):
            for x in range(512):
                u = (x + 0.5 - 64) / 384
                v = (y + 0.5 - 64) / 384
                if u >= 0 and v >= 0 and u + v < 1:
                    expected = page[int(v * 16) * 16 + int(u * 16)]
                    covered += 1
                else:
                    expected = 0xFF101010
                self.assertEqual(pixels[y * 512 + x], expected, (x, y))
        self.assertEqual(covered, 73536)


class TextureSamplerFields(unittest.TestCase):
    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for sampler XML comparison")
    def test_nearest_clamp_candidate_and_rejection(self):
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        start = source.index("static int tk3d_rcs_texture_sampler_fields(")
        end = source.index("static int tk3d_rcs_texture_surface_fields(", start)
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include "i915_gpu_engine.h"
#include "i915_tkernel_3d_lib.h"
static unsigned log_count;
static void gpu_log(const char *text) { assert(text); log_count++; }
static uint32_t tk3d_smoke_missing(void) { return 0x3fU; }
''' + source[start:end] + r'''
int main(void) {
    struct i915_tkernel_3d_rcs_texture_sampler_fields fields, changed;
    uint32_t i, bit;
    assert(i915_tkernel_3d_build_rcs_texture_sampler_fields(NULL) == -1);
    assert(i915_tkernel_3d_verify_rcs_texture_sampler_fields(NULL) == -1);
    assert(log_count == 2U);
    assert(i915_tkernel_3d_build_rcs_texture_sampler_fields(&fields) == 0);
    assert(i915_tkernel_3d_verify_rcs_texture_sampler_fields(&fields) == 0);
    assert(fields.missing_dependencies == 0x3fU && !fields.execution_permitted);
    for (i = 0U; i < 4U; i++) {
        printf("%u %u\n", fields.words[i], fields.known_bits[i]);
        for (bit = 0U; bit < 32U; bit++) {
            unsigned before = log_count;
            changed = fields;
            changed.words[i] ^= 1U << bit;
            assert(i915_tkernel_3d_verify_rcs_texture_sampler_fields(&changed) == -1);
            changed = fields;
            changed.known_bits[i] ^= 1U << bit;
            assert(i915_tkernel_3d_verify_rcs_texture_sampler_fields(&changed) == -1);
            assert(log_count == before + 2U);
        }
    }
    changed = fields;
    changed.execution_permitted = 1U;
    assert(i915_tkernel_3d_verify_rcs_texture_sampler_fields(&changed) == -1);
    changed = fields;
    changed.missing_dependencies = 0U;
    assert(i915_tkernel_3d_verify_rcs_texture_sampler_fields(&changed) == -1);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            cfile, binary = Path(directory) / "sampler.c", Path(directory) / "sampler"
            cfile.write_text(harness)
            subprocess.run(["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            lines = subprocess.check_output([str(binary)], text=True).splitlines()
        words, masks = zip(*(map(int, line.split()) for line in lines))
        spec = importlib.util.spec_from_file_location(
            "texture_intel_genxml", Path(MESA) / "src/intel/genxml/intel_genxml.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        root = module.GenXml(Path(MESA) / "src/intel/genxml/gen12.xml",
                             import_xml=True).et.getroot()
        sampler = root.find("./struct[@name='SAMPLER_STATE']")
        self.assertIsNotNone(sampler)
        clamp = root.find("./enum[@name='Texture Coordinate Mode']/value[@name='CLAMP']")
        self.assertEqual(int(clamp.attrib["value"]), 2)
        for field_name, enum_name, expected in (
                ("Min Mode Filter", "NEAREST", 0),
                ("Mag Mode Filter", "NEAREST", 0),
                ("Mip Mode Filter", "NONE", 0),
                ("LOD PreClamp Mode", "OGL", 2)):
            enum = sampler.find(
                f"./field[@name='{field_name}']/value[@name='{enum_name}']")
            self.assertIsNotNone(enum, field_name)
            self.assertEqual(int(enum.attrib["value"]), expected)
        values = {
            "Min Mode Filter": 0, "Mag Mode Filter": 0, "Mip Mode Filter": 0,
            "LOD PreClamp Mode": 2, "Sampler Disable": 0, "Max LOD": 0,
            "Min LOD": 0, "TCZ Address Control Mode": 2,
            "TCY Address Control Mode": 2, "TCX Address Control Mode": 2,
            "Non-normalized Coordinate Enable": 0,
            "R Address Min Filter Rounding Enable": 0,
            "R Address Mag Filter Rounding Enable": 0,
            "V Address Min Filter Rounding Enable": 0,
            "V Address Mag Filter Rounding Enable": 0,
            "U Address Min Filter Rounding Enable": 0,
            "U Address Mag Filter Rounding Enable": 0, "Maximum Anisotropy": 0,
        }
        expected_words, expected_masks = [0] * 4, [0] * 4
        for name, value in values.items():
            field = sampler.find(f"./field[@name='{name}']")
            self.assertIsNotNone(field, name)
            first, last = int(field.attrib["start"]), int(field.attrib["end"])
            self.assertEqual(first // 32, last // 32, name)
            index, shift = divmod(first, 32)
            expected_words[index] |= value << shift
            expected_masks[index] |= ((1 << (last - first + 1)) - 1) << shift
        self.assertEqual(words, tuple(expected_words))
        self.assertEqual(masks, tuple(expected_masks))

        mesa = Path(MESA)
        harness = r'''
#include <stdint.h>
#include <stdio.h>
#define __gen_address_type uint64_t
#define __gen_user_data void
static inline uint64_t __gen_combine_address(void *data, void *location,
                                             uint64_t address, uint32_t delta) {
    (void)data; (void)location;
    return address + delta;
}
#include "sampler_pack.h"
int main(void) {
    struct GFX12_SAMPLER_STATE sampler = {0};
    uint32_t words[4];
    sampler.TCXAddressControlMode = TCM_CLAMP;
    sampler.TCYAddressControlMode = TCM_CLAMP;
    sampler.TCZAddressControlMode = TCM_CLAMP;
    sampler.MinModeFilter = MAPFILTER_NEAREST;
    sampler.MagModeFilter = MAPFILTER_NEAREST;
    sampler.MipModeFilter = MIPFILTER_NONE;
    sampler.MaximumAnisotropy = RATIO21;
    sampler.LODPreClampMode = CLAMP_MODE_OGL;
    GFX12_SAMPLER_STATE_pack(NULL, words, &sampler);
    return fwrite(words, sizeof(words), 1U, stdout) != 1U;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            genxml = mesa / "src/intel/genxml"
            packed = subprocess.check_output(
                ["python3", str(genxml / "gen_pack_header.py"),
                 "--include-symbols", "SAMPLER_STATE",
                 str(genxml / "gen12.xml")], text=True)
            (path / "sampler_pack.h").write_text(packed)
            (path / "sampler_pack.c").write_text(harness)
            binary = path / "sampler_pack"
            subprocess.run(["cc", "-std=gnu99", "-DHAVE_ENDIAN_H", "-I", str(path),
                            "-I", str(mesa / "include"), "-I", str(mesa / "src"),
                            "-I", str(genxml),
                            str(path / "sampler_pack.c"), "-lm", "-o", str(binary)],
                           check=True)
            actual = struct.unpack("<4I", subprocess.check_output([str(binary)]))
        self.assertEqual(words, actual)


class ConstantHalfMetadataContract(unittest.TestCase):
    def profile(self):
        ps = {
            "program_size": 112, "dispatch_8": True, "dispatch_16": True,
            "dispatch_32": False, "prog_offset_16": 64,
            "dispatch_grf_start_reg": 2, "dispatch_grf_start_reg_16": 2,
            "scratch_bytes_per_thread": 0, "framebuffer_samples": 1,
            "num_varying_inputs": 0, "barycentric_interp_modes": 0,
        }
        ps.update({field: 0 for field in shader_build.PS_EXTRA_ZERO_FIELDS})
        return {
            "profile": "clip-float4-vs_constant-half-red-ps",
            "device": {
                "pci_id": 0x46d2, "verx10": 120,
                "max_vs_threads": 546, "max_threads_per_psd": 64,
            },
            "vs": {
                "program_size": 80, "dispatch_grf_start_reg": 2,
                "urb_read_length": 1, "urb_entry_size": 1,
                "scratch_bytes_per_thread": 0, "vue_num_slots": 2,
                "position_slot": 1, "vue_slot_to_varying": [12, 0],
                "dispatch_mode": 3,
            },
            "ps": ps,
        }

    def test_constant_half_uses_exact_fixed_profile_v2_metadata(self):
        values = shader_build.target_metadata_values(self.profile())
        self.assertEqual(values["profile_version"], 2)
        self.assertEqual(values["vs_program_bytes"], 80)
        self.assertEqual(values["ps_program_bytes"], 112)
        self.assertEqual(values["ps_simd_mask"], 3)
        self.assertEqual(values["ps_grf_start8"], 2)
        self.assertEqual(values["ps_grf_start16"], 2)
        self.assertEqual(values["ps_num_varying_inputs"], 0)
        self.assertEqual(values["ps_barycentric_interp_modes"], 0)

    def test_constant_half_rejects_different_program_size(self):
        data = self.profile()
        data["ps"]["program_size"] = 120
        with self.assertRaisesRegex(ValueError, "ps_program_bytes"):
            shader_build.target_metadata_values(data)


@unittest.skipUnless(HOST, "set I915_3D_SHADER_HOST to the built Mesa host tool")
class ShaderGeneration(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.output = self.directory / "shader"
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(("INTEL_", "MESA_"))}

    def run_host(self, *args, env=None):
        return subprocess.run([HOST, *map(str, args)], capture_output=True,
                              text=True, env=self.env if env is None else env,
                              timeout=60)

    def generate(self):
        result = self.run_host(self.output)
        self.assertEqual(result.returncode, 0, result.stderr)
        return shader_build.write_target_metadata(self.output)

    @unittest.skipUnless(HOST and MESA, "set pinned Mesa source and shader host")
    def test_noperspective_color_profile(self):
        baseline = self.directory / "perspective"
        result = self.run_host(baseline, "vertex-color")
        self.assertEqual(result.returncode, 0, result.stderr)
        original = shader_build.validate_output(baseline)
        result = self.run_host(self.output, "vertex-color-noperspective")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = shader_build.validate_output(self.output)
        self.assertEqual(data["profile"], shader_build.COLOR_PROFILES[1])
        self.assertEqual(data["ps"]["barycentric_interp_modes"], 8)
        expected = copy.deepcopy(original)
        expected["profile"] = data["profile"]
        expected["ps"]["barycentric_interp_modes"] = 8
        self.assertEqual(data, expected)
        for stage in ("vs", "ps"):
            self.assertEqual((self.output / f"{stage}.bin").read_bytes(),
                             (baseline / f"{stage}.bin").read_bytes())
        values = shader_build.target_metadata_values(data)
        header = shader_build.write_vertex_color_shader_header(self.output)
        self.assertEqual(header.read_bytes(), (ROOT / header.name).read_bytes())
        self.assertEqual(values["profile_version"], 3)
        self.assertEqual(values["ps_barycentric_interp_modes"], 8)
        wrong = copy.deepcopy(data)
        wrong["ps"]["barycentric_interp_modes"] = 1
        with self.assertRaisesRegex(ValueError, "ps_barycentric_interp_modes"):
            shader_build.target_metadata_values(wrong)
        for profile, mode in ((shader_build.COLOR_PROFILES[0], 8),
                              (shader_build.COLOR_PROFILES[1], 1)):
            wrong = copy.deepcopy(data)
            wrong["profile"] = profile
            wrong["ps"]["barycentric_interp_modes"] = mode
            (self.output / "metadata.json").write_text(json.dumps(wrong))
            with self.assertRaisesRegex(ValueError, "exactly one varying"):
                shader_build.validate_output(self.output)
        (self.output / "metadata.json").write_text(json.dumps(data))
        ps = self.output / "ps.bin"
        changed = bytearray(ps.read_bytes())
        changed[0] ^= 1
        ps.write_bytes(changed)
        data["ps"]["sha256"] = hashlib.sha256(changed).hexdigest()
        (self.output / "metadata.json").write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "differs from shared"):
            shader_build.write_vertex_color_shader_header(self.output)
        mesa = Path(MESA)
        compiler = (mesa / "src/intel/compiler/brw_compiler.h").read_text()
        self.assertRegex(compiler, r"BRW_BARYCENTRIC_NONPERSPECTIVE_PIXEL\s*=\s*3")
        spec = importlib.util.spec_from_file_location(
            "noperspective_genxml", mesa / "src/intel/genxml/intel_genxml.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        xml = module.GenXml(mesa / "src/intel/genxml/gen12.xml",
                            import_xml=True).et.getroot()
        field = xml.find("instruction[@name='3DSTATE_WM']/"
                         "field[@name='Barycentric Interpolation Mode']")
        self.assertIsNotNone(field)
        self.assertEqual((int(field.attrib["start"]), int(field.attrib["end"])),
                         (43, 48))
        clip = xml.find("instruction[@name='3DSTATE_CLIP']/"
                        "field[@name='Non-Perspective Barycentric Enable']")
        self.assertIsNotNone(clip)
        self.assertEqual((int(clip.attrib["start"]), int(clip.attrib["end"])),
                         (72, 72))
        with tempfile.TemporaryDirectory() as directory:
            actual = run_state_test(Path(directory))
        self.assertEqual(actual["clip_words"][2], 0xD4000000)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for the varying contract")
    def test_vertex_color_shader_profile(self):
        result = self.run_host(self.output, "vertex-color")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = shader_build.validate_output(self.output)
        self.assertEqual(data["profile"],
                         "clip-float4-position-and-color-vs_interpolated-color-ps")
        self.assertEqual(int(data["vs"]["inputs_read"], 16),
                         (1 << 15) | (1 << 16))
        self.assertEqual(data["vs"]["nr_attribute_slots"], 2)
        self.assertEqual(data["vs"]["vue_num_slots"], 3)
        self.assertEqual(data["vs"]["position_slot"], 1)
        self.assertEqual(data["vs"]["vue_slot_to_varying"], [12, 0, 1])
        self.assertEqual(data["ps"]["num_varying_inputs"], 1)
        self.assertNotEqual(data["ps"]["barycentric_interp_modes"], 0)
        self.assertEqual(data["vs"]["scratch_bytes_per_thread"], 0)
        self.assertEqual(data["ps"]["scratch_bytes_per_thread"], 0)
        self.assertEqual(len((self.output / "vs.bin").read_bytes()),
                         data["vs"]["program_size"])
        self.assertEqual(len((self.output / "ps.bin").read_bytes()),
                         data["ps"]["program_size"])
        repeat = self.directory / "vertex-color-repeat"
        result = self.run_host(repeat, "vertex-color")
        self.assertEqual(result.returncode, 0, result.stderr)
        repeat_data = shader_build.validate_output(repeat)
        self.assertEqual(data, repeat_data)
        for stage in ("vs", "ps"):
            self.assertEqual((self.output / f"{stage}.bin").read_bytes(),
                             (repeat / f"{stage}.bin").read_bytes())
        values = shader_build.target_metadata_values(data)
        self.assertEqual(values["profile_version"], 3)
        self.assertEqual(values["vs_vue_num_slots"], 3)
        self.assertEqual(values["vs_position_slot"], 1)
        self.assertEqual(values["vs_color_slot"], 2)
        self.assertEqual(values["ps_num_varying_inputs"], 1)
        self.assertEqual(values["ps_barycentric_interp_modes"], 1)
        metadata = shader_build.write_target_metadata(repeat)
        self.assertEqual(metadata, repeat_data)
        self.assertIn("3U, /* profile_version */",
                      (repeat / "shader_metadata.h").read_text())
        generated_header = shader_build.write_vertex_color_shader_header(repeat)
        checked_in_header = ROOT / "i915_tkernel_3d_vertex_color_shaders.h"
        self.assertEqual(generated_header.read_text(), checked_in_header.read_text())
        with self.assertRaises(FileExistsError):
            shader_build.write_vertex_color_shader_header(repeat)
        fields = run_state_test(self.directory, repeat / "shader_metadata.h")
        self.assertEqual(fields["batch_dword_count"], 561)
        self.assertEqual(fields["vertex_batch_spans"],
                         [[18, 2, 519], [0, 18, 521], [20, 2, 539]])
        self.assertEqual(fields["runtime_batch_dword_count"], 575)
        self.assertEqual(fields["runtime_vertex_batch_spans"],
                         [[18, 2, 533], [0, 18, 535], [20, 2, 553]])
        self.assertEqual(fields["color_ps_extra"], 0x80000100)
        self.assertEqual(fields["color_sbe_words"],
                         [0x781f0004, 0x30600820, 0, 0, 0xffffffff, 0xffffffff])
        self.assertEqual(fields["color_sbe_swiz_words"],
                         [0x78510009] + [0] * 10)
        self.assertEqual(fields["color_vertex_fields"],
                         [0x02000000, 0x11110000, 0x02000010, 0x11110000])
        self.assertEqual(fields["color_vertex_buffer_words"][0] & 0xfff, 32)
        self.assertEqual(fields["color_vertex_buffer_words"][3], 96)
        self.assertEqual(fields["color_payload_words"][4:8],
                         [0x3f800000, 0, 0, 0x3f800000])
        self.assertEqual(fields["color_payload_words"][12:16],
                         [0, 0x3f800000, 0, 0x3f800000])
        self.assertEqual(fields["color_payload_words"][20:24],
                         [0, 0, 0x3f800000, 0x3f800000])
        vertex_fragment = fields["color_vertex_fragment_words"]
        self.assertEqual(len(vertex_fragment), 22)
        self.assertEqual(vertex_fragment[0], 0x78080003)
        self.assertEqual(vertex_fragment[1:5], fields["color_vertex_buffer_words"])
        self.assertEqual(vertex_fragment[5], 0x78090003)
        self.assertEqual(vertex_fragment[6:10], fields["color_vertex_fields"])
        self.assertEqual(vertex_fragment[10], 0x78490001)
        self.assertEqual(vertex_fragment[13], 0x784a0000)
        self.assertEqual(vertex_fragment[15], 0x78560001)
        self.assertEqual(vertex_fragment[18], 0x784b0000)
        self.assertEqual(vertex_fragment[20], 0x780c0000)
        mesa = Path(MESA)

        def inherited(filename, kind, name):
            root = ET.parse(mesa / "src/intel/genxml" / filename).getroot()
            definition = root.find(f"{kind}[@name='{name}']")
            if definition is not None:
                return filename, definition
            for imported in root.findall("import"):
                if imported.find(f"exclude[@name='{name}']") is None:
                    found = inherited(imported.attrib["name"], kind, name)
                    if found is not None:
                        return found
            return None

        _, sbe = inherited("gen12.xml", "instruction", "3DSTATE_SBE")
        sbe_values = {
            "Attribute Swizzle Enable": 1, "Number of SF Output Attributes": 1,
            "Primitive ID Override Component X": 0, "Primitive ID Override Component Y": 0,
            "Primitive ID Override Component Z": 0, "Primitive ID Override Component W": 0,
            "Point Sprite Texture Coordinate Enable": 0, "Constant Interpolation Enable": 0,
            "Vertex URB Entry Read Offset": 1, "Vertex URB Entry Read Length": 1,
            "Force Vertex URB Entry Read Offset": 1, "Force Vertex URB Entry Read Length": 1,
        }
        sbe_words, sbe_masks = [0] * 6, [0] * 6
        for field in sbe.findall("field"):
            key = field.attrib["name"]
            if key not in sbe_values and "default" not in field.attrib:
                continue
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            value = sbe_values.get(key, int(field.attrib.get("default", "0")))
            sbe_words[start // 32] |= value << (start % 32)
            sbe_masks[start // 32] |= ((1 << (end - start + 1)) - 1) << (start % 32)
        active = sbe.find("group/field[@name='Attribute Active Component Format']")
        xyzw = int(active.find("value[@name='XYZW']").attrib["value"])
        for index in range(int(sbe.find("group").attrib["count"])):
            start = int(sbe.find("group").attrib["start"]) + \
                index * int(sbe.find("group").attrib["size"])
            sbe_words[start // 32] |= xyzw << (start % 32)
            sbe_masks[start // 32] |= 3 << (start % 32)
        self.assertEqual(fields["color_sbe_words"], sbe_words)
        self.assertEqual(fields["color_sbe_masks"], sbe_masks)

        compiler = (mesa / "src/intel/compiler/brw_compiler.h").read_text()
        iris = (mesa / "src/gallium/drivers/iris/iris_state.c").read_text()
        enums = (mesa / "src/compiler/shader_enums.h").read_text()
        varying_enum = enums[enums.rindex("typedef enum", 0, enums.index("   VARYING_SLOT_POS,")):
                             enums.index("} gl_varying_slot;") + len("} gl_varying_slot;")]
        first = compiler[compiler.index("brw_compute_first_urb_slot_required(uint64_t"):
                         compiler.index("/* From InlineData")]
        interval = iris[iris.index("iris_compute_sbe_urb_read_interval(uint64_t"):
                        iris.index("static void\niris_emit_sbe_swiz(")]
        prelude = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#define MAX_VARYING 32
#define BITFIELD64_BIT(x) (1ull << (x))
#define ROUND_DOWN_TO(x,y) ((x) / (y) * (y))
#define DIV_ROUND_UP(x,y) (((x) + (y) - 1) / (y))
'''
        bindings = r'''
#define BRW_VARYING_SLOT_PAD (VARYING_SLOT_VAR0 + MAX_VARYING)
#define VARYING_BIT_LAYER BITFIELD64_BIT(VARYING_SLOT_LAYER)
#define VARYING_BIT_VIEWPORT BITFIELD64_BIT(VARYING_SLOT_VIEWPORT)
#define VARYING_BIT_PRIMITIVE_SHADING_RATE BITFIELD64_BIT(VARYING_SLOT_PRIMITIVE_SHADING_RATE)
#define VARYING_BIT_COL0 BITFIELD64_BIT(VARYING_SLOT_COL0)
#define VARYING_BIT_BFC0 BITFIELD64_BIT(VARYING_SLOT_BFC0)
struct intel_vue_map {
    int num_slots;
    int slot_to_varying[4];
    int varying_to_slot[128];
};
#define iris_compute_first_urb_slot_required brw_compute_first_urb_slot_required
'''
        interval_main = r'''
int main(void) {
    struct intel_vue_map vue = {0};
    unsigned offset, length;
    int i;
    vue.num_slots = 3;
    vue.slot_to_varying[0] = VARYING_SLOT_PSIZ;
    vue.slot_to_varying[1] = VARYING_SLOT_POS;
    vue.slot_to_varying[2] = VARYING_SLOT_COL0;
    for (i = 0; i < 128; i++) vue.varying_to_slot[i] = -1;
    vue.varying_to_slot[VARYING_SLOT_COL0] = 2;
    iris_compute_sbe_urb_read_interval(VARYING_BIT_COL0, &vue, false,
                                       &offset, &length);
    printf("[%u,%u]\n", offset, length);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            source, executable = Path(directory) / "interval.c", Path(directory) / "interval"
            source.write_text(prelude + varying_enum + bindings +
                              "\nstatic inline int\n" + first +
                              "\nstatic void\n" + interval + interval_main)
            subprocess.run(["gcc", "-std=gnu99", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=undefined", str(source), "-o", str(executable)],
                           check=True)
            read_interval = json.loads(subprocess.run(
                [str(executable)], check=True, capture_output=True, text=True).stdout)
        self.assertEqual(read_interval, [1, 1])

        _, swiz = inherited("gen12.xml", "instruction", "3DSTATE_SBE_SWIZ")
        _, detail = inherited("gen12.xml", "struct", "SF_OUTPUT_ATTRIBUTE_DETAIL")
        swiz_words, swiz_masks = [0] * 11, [0] * 11
        for field in swiz.findall("field"):
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            swiz_words[start // 32] |= int(field.attrib["default"]) << (start % 32)
            swiz_masks[start // 32] |= ((1 << (end - start + 1)) - 1) << (start % 32)
        for group in swiz.findall("group"):
            field = group.find("field")
            fields_to_pack = detail.findall("field") \
                if field.attrib["type"] == "SF_OUTPUT_ATTRIBUTE_DETAIL" else [field]
            for index in range(int(group.attrib["count"])):
                base = int(group.attrib["start"]) + index * int(group.attrib["size"])
                for member in fields_to_pack:
                    start = base + int(member.attrib["start"])
                    width = int(member.attrib["end"]) - int(member.attrib["start"]) + 1
                    swiz_masks[start // 32] |= ((1 << width) - 1) << (start % 32)
        self.assertEqual(fields["color_sbe_swiz_words"], swiz_words)
        self.assertEqual(fields["color_sbe_swiz_masks"], swiz_masks)
        source_attribute = next(
            field for field in detail.findall("field")
            if field.attrib["name"] == "Source Attribute")
        start, end = int(source_attribute.attrib["start"]), int(source_attribute.attrib["end"])
        self.assertEqual((2 - 2 * read_interval[0]), 0)
        self.assertEqual((fields["color_sbe_swiz_words"][1] >> start) &
                         ((1 << (end - start + 1)) - 1), 0)
        self.assertIn("const int source_attr = slot - 2 * urb_read_offset;", iris)

        _, ve = inherited("gen12.xml", "instruction", "3DSTATE_VERTEX_ELEMENTS")
        element_origin, element = inherited("gen12.xml", "struct", "VERTEX_ELEMENT_STATE")
        self.assertEqual(element_origin, "gen6.xml")
        ve_header, ve_header_mask = 0, 0
        for field in ve.findall("field"):
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            value = 3 if field.attrib["name"] == "DWord Length" else \
                int(field.attrib["default"])
            ve_header |= value << start
            ve_header_mask |= ((1 << (end - start + 1)) - 1) << start
        self.assertEqual(vertex_fragment[5], ve_header)
        self.assertEqual(fields["color_vertex_fragment_masks"][5], ve_header_mask)
        expected_elements, expected_element_masks = [], []
        for source_offset in (0, 16):
            packed, mask = 0, 0
            element_values = {
                "Source Element Offset": source_offset,
                "Source Element Format": 0, "Valid": 1,
                "Vertex Buffer Index": 0, "Destination Element Offset": 0,
                "Component 0 Control": 1, "Component 1 Control": 1,
                "Component 2 Control": 1, "Component 3 Control": 1,
            }
            for field in element.findall("field"):
                start, end = int(field.attrib["start"]), int(field.attrib["end"])
                value = element_values.get(field.attrib["name"],
                                           int(field.attrib.get("default", "0")))
                packed |= value << start
                mask |= ((1 << (end - start + 1)) - 1) << start
            expected_elements.extend((packed & 0xffffffff, packed >> 32))
            expected_element_masks.extend((mask & 0xffffffff, mask >> 32))
        self.assertEqual(vertex_fragment[6:10], expected_elements)
        self.assertEqual(fields["color_vertex_field_masks"], expected_element_masks)
        self.assertEqual(fields["color_vertex_fragment_masks"][6:10],
                         expected_element_masks)
        for field, value in (("num_varying_inputs", True),
                             ("barycentric_interp_modes", 2)):
            with self.subTest(field=field):
                mutated = copy.deepcopy(data)
                mutated["ps"][field] = value
                (self.output / "metadata.json").write_text(json.dumps(mutated))
                with self.assertRaises(ValueError):
                    shader_build.validate_output(self.output)

    def test_sampled_texture_shader_profile(self):
        result = self.run_host(self.output, "sampled-texture")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = shader_build.validate_output(self.output)
        self.assertEqual(data["profile"], shader_build.SAMPLED_TEXTURE_PROFILE)
        self.assertFalse(data["gpu_access"])
        self.assertFalse(data["execution_permitted"])
        self.assertEqual(data["missing_dependencies"], 0x3f)
        self.assertEqual(data["vs"]["nr_attribute_slots"], 2)
        self.assertEqual(data["ps"]["num_varying_inputs"], 1)
        self.assertEqual(data["ps"]["barycentric_interp_modes"], 1)
        self.assertEqual(data["ps"]["texture_binding"], 1)
        self.assertEqual(data["ps"]["sampler_index"], 1)
        with self.assertRaisesRegex(ValueError, "unsupported target metadata profile"):
            shader_build.target_metadata_values(data)

        values, resources = shader_build.sampled_texture_target_metadata_values(data)
        self.assertEqual(values["profile_version"], 4)
        self.assertEqual(values["ps_program_bytes"], 288)
        self.assertEqual(resources, {"binding_table_entry_count": 2, "sampler_count": 2,
                                     "texture_binding": 1, "sampler_index": 1})
        header = shader_build.write_sampled_texture_shader_header(self.output)
        self.assertEqual(header.read_bytes(),
                         (ROOT / "i915_tkernel_3d_sampled_texture_shaders.h").read_bytes())
        for stage in ("vs", "ps"):
            array = header.read_text().split(f"tk3d_sampled_texture_{stage}[] = {{", 1)[1]
            array = array.split("};", 1)[0]
            encoded = b"".join(int(word, 16).to_bytes(4, "little")
                               for word in re.findall(r"0x([0-9A-Fa-f]+)U", array))
            self.assertEqual(encoded, (self.output / f"{stage}.bin").read_bytes())
        with self.assertRaises(FileExistsError):
            shader_build.write_sampled_texture_shader_header(self.output)
        source = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        engine = (ROOT / "i915_gpu_engine.c").read_text()
        overlap = engine[engine.index("static int gpu_engine_lrc_overlap("):
                         engine.index("static int gpu_engine_blt_batch_expected(")]
        gates = source[source.index("static uint32_t tk3d_smoke_missing(void)"):
                       source.index("static void tk3d_log_missing_dependencies(")]
        shader = source[source.index("static int tk3d_rcs_shader_fields("):
                        source.index("static int tk3d_rcs_msaa2_shader_fields(")]
        harness = r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "i915_tkernel_3d_sampled_texture_shaders.h"
#define GPU_TEST_DEVICE_ADL_N 0x46D2U
static unsigned log_count;
static void gpu_log(const char *text) { assert(text); log_count++; }
''' + overlap + gates + shader + r'''
int main(void) {
    struct i915_tkernel_3d_rcs_texture_shader_metadata changed;
    struct i915_tkernel_3d_rcs_shader_fields fields, bad, saved;
    uint32_t i, bit;
    assert(sizeof(tk3d_sampled_texture_vs) == 112);
    assert(sizeof(tk3d_sampled_texture_ps) == 288);
    assert(i915_tkernel_3d_build_rcs_shader_fields(
        &tk3d_sampled_texture_metadata.shader, &fields) != 0);
    assert(i915_tkernel_3d_build_rcs_texture_shader_fields(
        &tk3d_sampled_texture_metadata, &fields) == 0);
    assert(i915_tkernel_3d_verify_rcs_texture_shader_fields(
        &tk3d_sampled_texture_metadata, &fields) == 0);
    assert(fields.missing_dependencies == 0x3fU && !fields.execution_permitted);
    printf("%u %u\n", fields.ps_words[3], fields.ps_known_bits[3]);
    for (i = 0; i < I915_TKERNEL_3D_RCS_PS_DWORDS; i++)
        for (bit = 0; bit < 32; bit++) {
            bad = fields; bad.ps_words[i] ^= 1U << bit;
            assert(i915_tkernel_3d_verify_rcs_texture_shader_fields(
                &tk3d_sampled_texture_metadata, &bad) != 0);
            bad = fields; bad.ps_known_bits[i] ^= 1U << bit;
            assert(i915_tkernel_3d_verify_rcs_texture_shader_fields(
                &tk3d_sampled_texture_metadata, &bad) != 0);
        }
    bad = fields; bad.execution_permitted = 1U;
    assert(i915_tkernel_3d_verify_rcs_texture_shader_fields(
        &tk3d_sampled_texture_metadata, &bad) != 0);
    bad = fields; bad.missing_dependencies = 0U;
    assert(i915_tkernel_3d_verify_rcs_texture_shader_fields(
        &tk3d_sampled_texture_metadata, &bad) != 0);
    memset(&saved, 0xa5, sizeof(saved));
#define REJECT(statement) do { \
    changed = tk3d_sampled_texture_metadata; statement; fields = saved; \
    assert(i915_tkernel_3d_build_rcs_texture_shader_fields(&changed, &fields) != 0); \
    assert(memcmp(&fields, &saved, sizeof(fields)) == 0); \
} while (0)
    REJECT(changed.shader.profile_version = 3U);
    REJECT(changed.shader.ps_program_bytes = 304U);
    REJECT(changed.shader.ps_barycentric_interp_modes = 8U);
    REJECT(changed.shader.vs_urb_entry_size = 2U);
    REJECT(changed.shader.ps_grf_start16 = 0U);
    REJECT(changed.binding_table_entry_count = 1U);
    REJECT(changed.sampler_count = 1U);
    REJECT(changed.texture_binding = 0U);
    REJECT(changed.sampler_index = 0U);
#undef REJECT
    assert(i915_tkernel_3d_build_rcs_texture_shader_fields(NULL, &fields) != 0);
    assert(i915_tkernel_3d_build_rcs_texture_shader_fields(
        &tk3d_sampled_texture_metadata, NULL) != 0);
    return 0;
}
'''
        cfile, binary = self.directory / "texture_shader.c", self.directory / "texture_shader"
        cfile.write_text(harness)
        subprocess.run(["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                        "-I", str(self.output), "-I", str(ROOT),
                        str(cfile), "-o", str(binary)], check=True)
        word, known = map(int, subprocess.check_output([str(binary)], text=True).split())
        spec = importlib.util.spec_from_file_location(
            "texture_shader_genxml", Path(MESA) / "src/intel/genxml/intel_genxml.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        xml = module.GenXml(Path(MESA) / "src/intel/genxml/gen12.xml",
                            import_xml=True).et.getroot()
        ps = xml.find("./instruction[@name='3DSTATE_PS']")
        for name, value in (("Binding Table Entry Count", 2), ("Sampler Count", 1)):
            field = ps.find(f"./field[@name='{name}']")
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            self.assertEqual(start // 32, 3)
            mask = (1 << (end - start + 1)) - 1
            self.assertEqual((known >> (start % 32)) & mask, mask)
            self.assertEqual((word >> (start % 32)) & mask, value)

        assembly_path = self.output / "ps.asm"
        assembly = assembly_path.read_text()
        for old, new in (("Surface = 1", "Surface = 0"),
                         ("Sampler = 1", "Sampler = 0"),
                         ("sample_lz", "sample"),
                         ("LastRT Surface = 0", "LastRT Surface = 1")):
            with self.subTest(old=old):
                self.assertIn(old, assembly)
                assembly_path.write_text(assembly.replace(old, new, 1))
                with self.assertRaises(ValueError):
                    shader_build.validate_output(self.output)
        assembly_path.write_text(assembly)
        metadata_path = self.output / "metadata.json"
        for field, value in (("sampler_count", 1), ("sampler_index", 0),
                             ("texture_binding", 0),
                             ("barycentric_interp_modes", 8)):
            with self.subTest(field=field):
                mutated = copy.deepcopy(data)
                mutated["ps"][field] = value
                metadata_path.write_text(json.dumps(mutated))
                with self.assertRaises(ValueError):
                    shader_build.validate_output(self.output)
                with self.assertRaises(ValueError):
                    shader_build.write_sampled_texture_shader_header(self.output)

    def test_constant_half_shader_profile(self):
        result = self.run_host(self.output, "constant-half")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = shader_build.validate_output(self.output)
        self.assertEqual(data["profile"], "clip-float4-vs_constant-half-red-ps")
        self.assertEqual(data["vs"]["program_size"], 80)
        self.assertEqual(data["ps"]["program_size"], 112)
        values = shader_build.target_metadata_values(data)
        self.assertEqual(values["profile_version"], 2)
        self.assertEqual(values["vs_grf_start"], 2)
        self.assertEqual(values["ps_grf_start8"], 2)
        self.assertEqual(values["ps_grf_start16"], 2)
        self.assertEqual(values["ps_num_varying_inputs"], 0)
        self.assertEqual(values["ps_barycentric_interp_modes"], 0)
        generated_header = shader_build.write_constant_half_shader_header(self.output)
        checked_in_header = ROOT / "i915_tkernel_3d_constant_half_shaders.h"
        self.assertEqual(generated_header.read_text(), checked_in_header.read_text())

    @unittest.skipUnless(HOST and MESA, "set pinned Mesa source and shader host")
    def test_msaa2_average_resolve_shader_profile(self):
        result = self.run_host(self.output, "msaa2-average-resolve")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = shader_build.validate_output(self.output)
        self.assertEqual(data["profile"], shader_build.MSAA2_RESOLVE_PROFILE)
        self.assertEqual(data["source_texture_count"], 1)
        self.assertEqual(data["source_sample_count"], 2)
        self.assertEqual(data["source_sample_indices"], [0, 1])
        self.assertEqual(data["destination_sample_count"], 1)
        self.assertEqual(data["resolve_mode"], "arithmetic-average")
        self.assertEqual(data["binding_table_entry_count"], 2)
        self.assertEqual(data["sampler_count"], 0)
        self.assertEqual(data["ps"]["num_varying_inputs"], 0)
        self.assertEqual(data["ps"]["barycentric_interp_modes"], 0)
        self.assertEqual(
            shader_build.ps_extra_input_flags(data["ps"]),
            (1 << shader_build.PS_EXTRA_ZERO_FIELDS.index("uses_src_depth")) |
            (1 << shader_build.PS_EXTRA_ZERO_FIELDS.index("uses_src_w")))
        self.assertFalse((self.output / "shader_metadata.h").exists())
        values = shader_build.msaa2_target_metadata_values(data)
        self.assertEqual(values["ps_simd_mask"], 3)
        self.assertEqual(values["ps_kernel_offset16"], 384)
        self.assertEqual(values["ps_kernel_offset32"], 0)
        self.assertEqual(values["ps_grf_start8"], 4)
        self.assertEqual(values["ps_grf_start16"], 6)
        self.assertEqual(values["ps_grf_start32"], 0)
        header = shader_build.write_msaa2_shader_header(self.output)
        self.assertEqual(header.read_bytes(),
                         (ROOT / "i915_tkernel_3d_msaa2_resolve_shaders.h").read_bytes())
        self.assertIn("tk3d_msaa2_resolve_metadata", header.read_text())
        self.assertIn("tk3d_msaa2_resolve_vs[]", header.read_text())
        self.assertIn("tk3d_msaa2_resolve_ps[]", header.read_text())
        with tempfile.TemporaryDirectory() as directory:
            run_state_test(Path(directory), msaa_metadata_header=header)
        ps_assembly = (self.output / "ps.asm").read_text()
        simd8 = ps_assembly.split("SIMD16 offset=", 1)[0]
        self.assertEqual(simd8.count("sampler MsgDesc: ld2dms_w"), 2)
        sampler_messages = [line for line in ps_assembly.splitlines()
                            if "sampler MsgDesc:" in line]
        self.assertTrue(sampler_messages)
        self.assertTrue(all(re.search(r"\bSurface = 1\b", line)
                            for line in sampler_messages), sampler_messages)
        self.assertFalse(any("ld_mcs" in line for line in sampler_messages))
        self.assertTrue(any("ld2dms_w" in line for line in sampler_messages))
        self.assertIn("0.5F", simd8)
        assembly_path = self.output / "ps.asm"
        assembly_path.write_text(ps_assembly.replace("Surface = 1", "Surface = 0", 1))
        with self.assertRaisesRegex(ValueError, "binding entry 1"):
            shader_build.validate_output(self.output)
        assembly_path.write_text(ps_assembly.replace("ld2dms_w", "ld_mcs", 1))
        with self.assertRaisesRegex(ValueError, "no-MCS fetches"):
            shader_build.validate_output(self.output)
        assembly_path.write_text(ps_assembly.replace("LastRT Surface = 0",
                                                     "LastRT Surface = 1", 1))
        with self.assertRaisesRegex(ValueError, "render target must use binding entry 0"):
            shader_build.validate_output(self.output)
        assembly_path.write_text(ps_assembly)
        with self.assertRaisesRegex(ValueError, "unsupported target metadata profile"):
            shader_build.target_metadata_values(data)

        for field, value in (("source_sample_indices", [0, 0]),
                             ("source_sample_count", True),
                             ("destination_sample_count", 2),
                             ("binding_table_entry_count", 1),
                             ("sampler_count", 1),
                             ("resolve_mode", "sample-zero")):
            with self.subTest(field=field):
                mutated = copy.deepcopy(data)
                mutated[field] = value
                (self.output / "metadata.json").write_text(json.dumps(mutated))
                with self.assertRaises(ValueError):
                    shader_build.validate_output(self.output)
        for field, value in (("uses_src_depth", False),
                             ("uses_src_w", False),
                             ("uses_kill", True)):
            with self.subTest(ps_field=field):
                mutated = copy.deepcopy(data)
                mutated["ps"][field] = value
                (self.output / "metadata.json").write_text(json.dumps(mutated))
                with self.assertRaises(ValueError):
                    shader_build.validate_output(self.output)

    def test_real_metadata_to_target_fields(self):
        data = self.generate()
        fields = run_state_test(self.directory, self.output / "shader_metadata.h")
        self.assertEqual(fields["vs_words"][6],
                         data["vs"]["dispatch_grf_start_reg"] << 20 |
                         data["vs"]["urb_read_length"] << 11)
        self.assertEqual(fields["ps_slot_simd"], [8, 0, 16])
        self.assertEqual(fields["ps_slot_offsets"],
                         [0, 0, data["ps"]["prog_offset_16"]])
        self.assertEqual(fields["ps_words"][7],
                         data["ps"]["dispatch_grf_start_reg"] << 16 |
                         data["ps"]["dispatch_grf_start_reg_16"])
        self.assertEqual(fields["ps_extra_words"], [0x784f0000, 0x80000000])
        header = (self.output / "shader_metadata.h").read_text()
        for stage in ("vs", "ps"):
            self.assertIn(data[stage]["sha256"], header)
            self.assertEqual(data[stage]["scratch_bytes_per_thread"], 0)
            self.assertEqual(fields[f"{stage}_words"][4:6], [0, 0])
            self.assertEqual(fields[f"{stage}_masks"][4:6], [0xfffffc0f, 0xffffffff])
        with self.assertRaises(FileExistsError):
            shader_build.write_target_metadata(self.output)

    @unittest.skipUnless(MESA, "set I915_3D_MESA_SOURCE for VS input contract")
    def test_vs_attribute_urb_contract(self):
        data = self.generate()
        fields = run_state_test(self.directory, self.output / "shader_metadata.h")
        vs = data["vs"]
        inputs = int(vs["inputs_read"], 16)
        attribute = 15  # VERT_ATTRIB_GENERIC0 in the pinned fixed profile.
        self.assertEqual(inputs, 1 << attribute)
        slot = (inputs & ((1 << attribute) - 1)).bit_count()
        self.assertEqual(slot, 0)
        self.assertEqual(vs["nr_attribute_slots"], inputs.bit_count())
        self.assertEqual(vs["urb_read_length"], (vs["nr_attribute_slots"] + 1) // 2)
        self.assertEqual(vs["urb_entry_size"],
                         (max(vs["nr_attribute_slots"], vs["vue_num_slots"]) + 3) // 4)
        self.assertEqual(vs["vue_slot_to_varying"], [12, 0])
        xml = ET.parse(Path(MESA) / "src/intel/genxml/gen11.xml").getroot()
        definition = xml.find("instruction[@name='3DSTATE_VS']")
        packed = sum(word << (32 * i) for i, word in enumerate(fields["vs_words"]))
        known = sum(word << (32 * i) for i, word in enumerate(fields["vs_masks"]))
        for name, value in (
                ("Vertex URB Entry Read Offset", 0),
                ("Vertex URB Entry Read Length", vs["urb_read_length"]),
                ("Dispatch GRF Start Register For URB Data", vs["dispatch_grf_start_reg"])):
            field = definition.find(f"field[@name='{name}']")
            start, end = int(field.attrib["start"]), int(field.attrib["end"])
            mask = ((1 << (end - start + 1)) - 1) << start
            self.assertEqual(known & mask, mask)
            self.assertEqual((packed & mask) >> start, value)
        self.assertEqual(fields["vertex_element_words"][0] >> 26, 0)
        self.assertEqual(fields["vertex_element_words"][0] & 0xfff, 0)
        self.assertEqual(fields["vertex_element_words"][1], 0x11110000)
        assembly = (self.output / "vs.asm").read_text()
        sources = re.findall(r"mov\(8\)\s+g\d+<1>F\s+g(\d+)<8,8,1>F", assembly)
        grf = vs["dispatch_grf_start_reg"] + slot * 4
        self.assertEqual([int(source) for source in sources], list(range(grf, grf + 4)))
        self.assertEqual(vs["curb_read_length"], 0)

    def test_target_export_rejects_unsupported_profile(self):
        data = self.generate()
        for stage, key, value in (
                ("vs", "urb_read_length", 0), ("vs", "urb_entry_size", 0),
                ("vs", "dispatch_grf_start_reg", 32),
                ("vs", "dispatch_grf_start_reg", True),
                ("vs", "position_slot", 0), ("vs", "dispatch_mode", 0),
                ("ps", "dispatch_grf_start_reg_16", 128),
                ("ps", "prog_offset_16", 0),
                ("ps", "dispatch_16", False), ("ps", "program_size", 128),
                ("device", "max_vs_threads", 0),
                ("device", "max_threads_per_psd", 0)):
            with self.subTest(stage=stage, field=key):
                mutated = copy.deepcopy(data)
                mutated[stage][key] = value
                with self.assertRaises(ValueError):
                    shader_build.target_metadata_values(mutated)

    def test_ps_extra_metadata_rejection(self):
        original = self.generate()
        for field in shader_build.PS_EXTRA_ZERO_FIELDS:
            for value in (True, 1, 2, -1, "0", None):
                with self.subTest(field=field, value=value):
                    mutated = copy.deepcopy(original)
                    mutated["ps"][field] = value
                    (self.output / "metadata.json").write_text(json.dumps(mutated))
                    with self.assertRaises(ValueError):
                        shader_build.validate_output(self.output)
                    with self.assertRaises(ValueError):
                        shader_build.target_metadata_values(mutated)
            mutated = copy.deepcopy(original)
            del mutated["ps"][field]
            (self.output / "metadata.json").write_text(json.dumps(mutated))
            with self.assertRaises(KeyError):
                shader_build.validate_output(self.output)

    def test_generation_and_repeatability(self):
        first = self.generate()
        repeat = self.directory / "repeat"
        result = self.run_host(repeat)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(first, shader_build.validate_output(repeat))
        for stage, length in (("vs", 80), ("ps", 112)):
            self.assertEqual(first[stage]["program_size"], length)
            self.assertEqual((self.output / f"{stage}.bin").read_bytes(),
                             (repeat / f"{stage}.bin").read_bytes())
        self.assertEqual(first["vs"]["urb_read_length"], 1)
        self.assertEqual(first["vs"]["urb_entry_size"], 1)
        self.assertEqual(first["vs"]["position_slot"], 1)
        self.assertEqual(first["ps"]["kernels"], [
            {"simd": 8, "offset": 0, "size": 48, "grf_start": 2},
            {"simd": 16, "offset": 64, "size": 48, "grf_start": 2}])
        assembly = (self.output / "ps.asm").read_text()
        self.assertEqual(assembly.count("LastRT Surface = 0"), 2)
        self.assertEqual(assembly.count("EOT"), 2)

    def test_metadata_and_binary_rejection(self):
        original = self.generate()
        mutations = [
            ("execution_permitted", True), ("missing_dependencies", 0),
            ("gpu_access", True), ("mesa_version", "other"),
            ("profile", "other")]
        candidates = []
        for key, value in mutations:
            data = copy.deepcopy(original)
            data[key] = value
            candidates.append(data)
        for stage in ("vs", "ps"):
            for key, value in (("program_size", 0), ("scratch_bytes_per_thread", 1024),
                               ("shared_bytes", 1), ("nr_params", 1),
                               ("num_relocs", 1), ("const_data_size", 1),
                               ("sha256", "0" * 64), ("kernels", [])):
                data = copy.deepcopy(original)
                data[stage][key] = value
                candidates.append(data)
        for key, value in (("offset", 1), ("size", 4096), ("grf_start", 0),
                           ("simd", 32)):
            data = copy.deepcopy(original)
            data["ps"]["kernels"][1][key] = value
            candidates.append(data)
        data = copy.deepcopy(original)
        data["ps"]["dispatch_16"] = False
        candidates.append(data)
        data = copy.deepcopy(original)
        data["ps"]["dispatch_multi"] = 16
        candidates.append(data)
        data = copy.deepcopy(original)
        data["vs"]["position_slot"] = 20
        candidates.append(data)
        for index, data in enumerate(candidates):
            with self.subTest(mutation=index):
                (self.output / "metadata.json").write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    shader_build.validate_output(self.output)
        (self.output / "metadata.json").write_text(json.dumps(original))
        binary = self.output / "ps.bin"
        corrupted = bytearray(binary.read_bytes())
        corrupted[0] ^= 1
        binary.write_bytes(corrupted)
        with self.assertRaisesRegex(ValueError, "SHA256 mismatch"):
            shader_build.validate_output(self.output)

    def test_invalid_invocation_and_no_overwrite(self):
        self.assertNotEqual(self.run_host().returncode, 0)
        env = dict(self.env, INTEL_DEBUG="fs")
        result = self.run_host(self.output, env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("environment overrides", result.stderr)
        self.assertFalse(self.output.exists())
        self.generate()
        before = {path.name: path.read_bytes() for path in self.output.iterdir()}
        result = self.run_host(self.output)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("must be new", result.stderr)
        self.assertEqual(before, {path.name: path.read_bytes()
                                  for path in self.output.iterdir()})
        result = self.run_host(self.directory / "missing-parent" / "output")
        self.assertNotEqual(result.returncode, 0)

    @unittest.skipUnless(shutil.which("strace"), "strace unavailable")
    def test_no_device_or_network_access(self):
        trace = self.directory / "syscalls.log"
        result = subprocess.run(
            ["strace", "-f", "-e", "trace=%file,ioctl,connect",
             "-o", str(trace), HOST, str(self.output)],
            capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        shader_build.validate_output(self.output)
        syscalls = trace.read_text()
        self.assertIsNone(re.search(r'"/(?:dev|sys)/|\bioctl\(|\bconnect\(', syscalls),
                          syscalls)


if __name__ == "__main__":
    unittest.main()
