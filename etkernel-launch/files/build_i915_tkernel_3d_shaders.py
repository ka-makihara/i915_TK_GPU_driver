#!/usr/bin/env python3
"""Build a GPU-free shader generator inside a dedicated Mesa 24.3.0 source tree."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess


MARKER = "# T-Kernel offline shader host integration"
TARGET = "src/intel/compiler/i915_tkernel_3d_shader_host"
COLOR_PROFILES = (
    "clip-float4-position-and-color-vs_interpolated-color-ps",
    "clip-float4-position-and-color-vs_noperspective-color-ps",
)
MSAA2_RESOLVE_PROFILE = "clip-float4-vs_msaa2-average-resolve-ps"
SAMPLED_TEXTURE_PROFILE = "clip-float4-position-and-uv-vs_sampled-texture-ps"
PS_EXTRA_ZERO_FIELDS = (
    "num_varying_inputs", "uses_kill", "computed_depth_mode", "uses_src_depth",
    "uses_src_w", "uses_omask", "per_sample_dispatch", "pulls_bary",
    "computed_stencil", "uses_sample_offsets", "uses_npc_bary_coefficients",
    "uses_pc_bary_coefficients", "uses_depth_w_coefficients", "coarse_pixel_dispatch",
)


def ps_extra_input_flags(ps):
    flags = 0
    for bit, field in enumerate(PS_EXTRA_ZERO_FIELDS):
        value = ps[field]
        if type(value) not in (int, bool) or value not in (0, 1, 2):
            raise ValueError(f"invalid PS_EXTRA metadata: {field}")
        if value:
            flags |= 1 << bit
    return flags


def append_once(path, text):
    original = path.read_text()
    if MARKER in original:
        if not original.endswith(text):
            raise ValueError(f"{path}: conflicting offline integration")
        return
    path.write_text(original + text)


def validate_output(directory):
    metadata_path = directory / "metadata.json"
    data = json.loads(metadata_path.read_text())
    profile = data["profile"]
    if profile in ("clip-float4-vs_constant-red-ps",
                   "clip-float4-vs_constant-half-red-ps"):
        if ps_extra_input_flags(data["ps"]):
            raise ValueError("unsupported PS_EXTRA shader resources")
    elif profile in COLOR_PROFILES:
        for field in PS_EXTRA_ZERO_FIELDS[1:]:
            if data["ps"][field]:
                raise ValueError(f"unsupported PS_EXTRA shader resource: {field}")
        if (type(data["ps"]["num_varying_inputs"]) is not int
                or data["ps"]["num_varying_inputs"] != 1
                or type(data["ps"]["barycentric_interp_modes"]) is not int
                or data["ps"]["barycentric_interp_modes"] !=
                (8 if profile == COLOR_PROFILES[1] else 1)):
            raise ValueError("vertex-color profile requires exactly one varying")
    elif profile == MSAA2_RESOLVE_PROFILE:
        expected_ps_flags = ((1 << PS_EXTRA_ZERO_FIELDS.index("uses_src_depth")) |
                             (1 << PS_EXTRA_ZERO_FIELDS.index("uses_src_w")))
        expected_resolve_values = {
            "source_texture_count": 1,
            "source_sample_count": 2,
            "destination_sample_count": 1,
        }
        if (any(type(data[field]) is not int or data[field] != expected
                for field, expected in expected_resolve_values.items())
                or ps_extra_input_flags(data["ps"]) != expected_ps_flags
                or data["ps"]["uses_src_depth"] is not True
                or data["ps"]["uses_src_w"] is not True
                or type(data["ps"]["framebuffer_samples"]) is not int
                or data["ps"]["framebuffer_samples"] != 1
                or type(data["source_sample_indices"]) is not list
                or data["source_sample_indices"] != [0, 1]
                or data["resolve_mode"] != "arithmetic-average"
                or type(data["ps"]["num_varying_inputs"]) is not int
                or data["ps"]["num_varying_inputs"] != 0
                or type(data["ps"]["barycentric_interp_modes"]) is not int
                or data["ps"]["barycentric_interp_modes"] != 0
                or type(data["ps"]["dispatch_multi"]) is not int
                or data["ps"]["dispatch_multi"] != 0):
            raise ValueError("unexpected fixed MSAA resolve profile")
        if (type(data.get("binding_table_entry_count")) is not int
                or data["binding_table_entry_count"] != 2
                or type(data.get("sampler_count")) is not int
                or data["sampler_count"] != 0):
            raise ValueError("resolve shader requires two binding-table entries and no samplers")
    elif profile == SAMPLED_TEXTURE_PROFILE:
        ps = data["ps"]
        if (ps_extra_input_flags(ps) != 1
                or type(ps["num_varying_inputs"]) is not int
                or ps["num_varying_inputs"] != 1
                or type(ps["barycentric_interp_modes"]) is not int
                or ps["barycentric_interp_modes"] != 1
                or type(ps["framebuffer_samples"]) is not int
                or ps["framebuffer_samples"] != 1
                or type(ps["dispatch_multi"]) is not int
                or ps["dispatch_multi"] != 0
                or any(type(ps[field]) is not int or ps[field] != expected
                       for field, expected in (
                           ("binding_table_entry_count", 2),
                           ("sampler_count", 2),
                           ("texture_binding", 1),
                           ("sampler_index", 1)))):
            raise ValueError("unexpected sampled-texture shader resources")
    else:
        raise ValueError("unexpected shader profile")
    if (data["schema_version"] != 1 or data["mesa_version"] != "24.3.0"
            or data["gpu_access"] is not False
            or data["execution_permitted"] is not False
            or data["missing_dependencies"] != 0x3f
            or data["device"]["pci_id"] != 0x46d2
            or data["device"]["verx10"] != 120
            or data["device"]["is_adl_n"] is not True
            or data["device"]["source"] != "pci-id-table-not-runtime"):
        raise ValueError("unexpected shader profile or safety metadata")
    for stage in ("vs", "ps"):
        info = data[stage]
        binary = (directory / f"{stage}.bin").read_bytes()
        if not binary or len(binary) != info["program_size"] or len(binary) % 8:
            raise ValueError(f"{stage}: invalid binary extent")
        for field in ("scratch_bytes_per_thread", "shared_bytes",
                      "nr_params", "num_relocs", "const_data_size"):
            if info[field] != 0:
                raise ValueError(f"{stage}: unsupported {field}")
        digest = hashlib.sha256(binary).hexdigest()
        if "sha256" in info and info["sha256"] != digest:
            raise ValueError(f"{stage}: SHA256 mismatch")
        info["sha256"] = digest
        assembly = (directory / f"{stage}.asm").read_text()
        if not assembly.strip():
            raise ValueError(f"{stage}: missing disassembly")
        if profile == MSAA2_RESOLVE_PROFILE and stage == "ps":
            parts = re.split(r"^SIMD(8|16|32) offset=.*$", assembly,
                             flags=re.MULTILINE)
            sections = list(zip(parts[1::2], parts[2::2]))
            expected_widths = [str(w) for w in (8, 16, 32)
                               if info[f"dispatch_{w}"]]
            if [width for width, _ in sections] != expected_widths:
                raise ValueError("resolve shader missing SIMD disassembly")
            for width, section in sections:
                messages = [line for line in section.splitlines()
                            if "sampler MsgDesc:" in line]
                writes = [line for line in section.splitlines()
                          if "render MsgDesc: RT write" in line]
                if (len(messages) != 2 * (int(width) // 8)
                        or any("ld2dms_w" not in line for line in messages)
                        or any(not re.search(r"\bSurface = 1\b", line)
                               for line in messages)):
                    raise ValueError("resolve shader requires two no-MCS fetches from binding entry 1")
                if not writes or any(not re.search(r"\bSurface = 0\b", line)
                                     for line in writes):
                    raise ValueError("resolve shader render target must use binding entry 0")
        if profile == SAMPLED_TEXTURE_PROFILE and stage == "ps":
            parts = re.split(r"^SIMD(8|16|32) offset=.*$", assembly,
                             flags=re.MULTILINE)
            sections = list(zip(parts[1::2], parts[2::2]))
            expected_widths = [str(w) for w in (8, 16, 32)
                               if info[f"dispatch_{w}"]]
            if [width for width, _ in sections] != expected_widths:
                raise ValueError("texture shader missing SIMD disassembly")
            for width, section in sections:
                messages = [line for line in section.splitlines()
                            if "sampler MsgDesc:" in line]
                writes = [line for line in section.splitlines()
                          if "render MsgDesc: RT write" in line]
                if (len(messages) != 1
                        or f"sample_lz SIMD{width}" not in messages[0]
                        or not re.search(r"\bSurface = 1\b", messages[0])
                        or not re.search(r"\bSampler = 1\b", messages[0])):
                    raise ValueError("texture shader requires LOD-zero sample at surface 1, sampler 1")
                if not writes or any(not re.search(r"\bSurface = 0\b", line)
                                     for line in writes):
                    raise ValueError("texture shader render target must use binding entry 0")
        if not info["kernels"]:
            raise ValueError(f"{stage}: missing kernel ranges")
        previous_end = 0
        widths = []
        for kernel in info["kernels"]:
            width, offset, size, grf = (kernel[key] for key in
                                       ("simd", "offset", "size", "grf_start"))
            if (width not in (8, 16, 32) or width in widths
                    or offset < previous_end or offset % 64 or size <= 0
                    or size % 8 or offset + size > len(binary)):
                raise ValueError(f"{stage}: invalid kernel range")
            expected_offset = (0 if stage == "vs" or width == 8 else
                               info[f"prog_offset_{width}"])
            expected_grf = (info["dispatch_grf_start_reg"]
                            if stage == "vs" or width == 8 else
                            info[f"dispatch_grf_start_reg_{width}"])
            if offset != expected_offset or grf != expected_grf:
                raise ValueError(f"{stage}: inconsistent kernel metadata")
            previous_end = offset + size
            widths.append(width)
        expected_widths = ([8] if stage == "vs" else
                           [w for w in (8, 16, 32) if info[f"dispatch_{w}"]])
        if widths != expected_widths:
            raise ValueError(f"{stage}: inconsistent dispatch variants")
    for width in (8, 16, 32):
        if data["ps"][f"dispatch_{width}"]:
            offset = 0 if width == 8 else data["ps"][f"prog_offset_{width}"]
            if offset < 0 or offset >= data["ps"]["program_size"] or offset % 64:
                raise ValueError(f"PS SIMD{width}: invalid kernel offset")
    if not any(data["ps"][f"dispatch_{w}"] for w in (8, 16, 32)):
        raise ValueError("no PS dispatch variant")
    if (data["vs"]["nr_attribute_slots"] !=
            (2 if profile in COLOR_PROFILES or profile == SAMPLED_TEXTURE_PROFILE else 1)
            or data["vs"]["inputs_read"] !=
            ("0000000000018000" if profile in COLOR_PROFILES or profile == SAMPLED_TEXTURE_PROFILE
             else "0000000000008000")
            or type(data["vs"]["position_slot"]) is not int
            or data["vs"]["position_slot"] < 0
            or data["vs"]["vue_num_slots"] != len(data["vs"]["vue_slot_to_varying"])
            or data["vs"]["position_slot"] >= data["vs"]["vue_num_slots"]
            or data["vs"]["vue_slot_to_varying"][data["vs"]["position_slot"]] != 0
            or (profile not in (MSAA2_RESOLVE_PROFILE, SAMPLED_TEXTURE_PROFILE) and (
                data["ps"]["binding_table_entry_count"] != 1
                or data["ps"]["sampler_count"] != 0
                or data["ps"]["framebuffer_samples"] != 1))
            or (profile in ("clip-float4-vs_constant-red-ps",
                            "clip-float4-vs_constant-half-red-ps") and
                any(data["ps"][key] for key in
                   ("num_varying_inputs", "barycentric_interp_modes",
                    "uses_kill", "computed_depth_mode", "uses_src_depth",
                    "uses_src_w", "uses_omask", "per_sample_dispatch",
                    "dispatch_multi")))
            or (profile in COLOR_PROFILES + (SAMPLED_TEXTURE_PROFILE,) and
                (type(data["vs"]["vue_num_slots"]) is not int
                 or data["ps"]["barycentric_interp_modes"] !=
                 (8 if profile == COLOR_PROFILES[1] else 1)
                 or data["vs"]["vue_num_slots"] != 3
                 or data["vs"]["position_slot"] != 1
                 or data["vs"]["vue_slot_to_varying"] != [12, 0, 1]))):
        raise ValueError("unexpected fixed-profile shader resources")
    return data


def target_metadata_values(data, *, allow_texture=False):
    texture_profile = allow_texture and data["profile"] == SAMPLED_TEXTURE_PROFILE
    color_profile = data["profile"] in COLOR_PROFILES or texture_profile
    if data["profile"] not in (
            "clip-float4-vs_constant-red-ps",
            "clip-float4-vs_constant-half-red-ps",
            *COLOR_PROFILES) and not texture_profile:
        raise ValueError("unsupported target metadata profile")
    vs, ps, device = data["vs"], data["ps"], data["device"]
    values = {
        "profile_version": 4 if texture_profile else 3 if color_profile else 2,
        "device_id": device["pci_id"],
        "gfx_verx10": device["verx10"],
        "vs_program_bytes": vs["program_size"],
        "vs_grf_start": vs["dispatch_grf_start_reg"],
        "vs_urb_read_length": vs["urb_read_length"],
        "vs_urb_entry_size": vs["urb_entry_size"],
        "vs_scratch_bytes": vs["scratch_bytes_per_thread"],
        "ps_program_bytes": ps["program_size"],
        "ps_simd_mask": sum(1 << i for i, width in enumerate((8, 16, 32))
                            if ps[f"dispatch_{width}"]),
        "ps_kernel_offset16": ps["prog_offset_16"],
        "ps_grf_start8": ps["dispatch_grf_start_reg"],
        "ps_grf_start16": ps["dispatch_grf_start_reg_16"],
        "ps_scratch_bytes": ps["scratch_bytes_per_thread"],
        "max_vs_threads": device["max_vs_threads"],
        "max_ps_threads_per_psd": device["max_threads_per_psd"],
        "framebuffer_samples": ps["framebuffer_samples"],
        "ps_extra_input_flags": ps_extra_input_flags(ps),
        "vs_vue_num_slots": vs["vue_num_slots"],
        "vs_position_slot": vs["position_slot"],
        "vs_color_slot": 2 if color_profile else 0,
        "ps_num_varying_inputs": ps["num_varying_inputs"],
        "ps_barycentric_interp_modes": ps["barycentric_interp_modes"],
    }
    fixed = ({
        "profile_version": 4 if texture_profile else 3,
        "device_id": 0x46d2, "gfx_verx10": 120,
        "vs_program_bytes": 112, "vs_urb_read_length": 1, "vs_urb_entry_size": 1,
        "vs_scratch_bytes": 0, "ps_program_bytes": 288 if texture_profile else 304,
        "ps_simd_mask": 3,
        "ps_kernel_offset16": 128, "ps_grf_start8": 4, "ps_grf_start16": 6,
        "ps_scratch_bytes": 0, "max_vs_threads": 546,
        "max_ps_threads_per_psd": 64, "framebuffer_samples": 1,
        "ps_extra_input_flags": 1, "vs_vue_num_slots": 3,
        "vs_position_slot": 1, "vs_color_slot": 2,
        "ps_num_varying_inputs": 1,
        "ps_barycentric_interp_modes": 8 if data["profile"] == COLOR_PROFILES[1] else 1,
    } if color_profile else {
        "profile_version": 2, "device_id": 0x46d2, "gfx_verx10": 120,
        "vs_program_bytes": 80, "vs_grf_start": 2,
        "vs_urb_read_length": 1, "vs_urb_entry_size": 1,
        "vs_scratch_bytes": 0, "ps_program_bytes": 112, "ps_simd_mask": 3,
        "ps_kernel_offset16": 64, "ps_grf_start8": 2, "ps_grf_start16": 2,
        "ps_scratch_bytes": 0, "max_vs_threads": 546,
        "max_ps_threads_per_psd": 64, "framebuffer_samples": 1,
        "ps_extra_input_flags": 0, "vs_vue_num_slots": 2,
        "vs_position_slot": 1, "vs_color_slot": 0,
        "ps_num_varying_inputs": 0, "ps_barycentric_interp_modes": 0,
    })
    for field, value in values.items():
        limit = 31 if field == "vs_grf_start" else 127
        if (type(value) is not int or
                (value != fixed[field] if field in fixed else not 1 <= value <= limit)):
            raise ValueError(f"unsupported target metadata: {field}")
    expected_varyings = [12, 0, 1] if color_profile else [12, 0]
    if (vs["vue_slot_to_varying"] != expected_varyings
            or vs["dispatch_mode"] != 3):
        raise ValueError("unsupported target VUE/dispatch profile")
    return values


def sampled_texture_target_metadata_values(data):
    if data["profile"] != SAMPLED_TEXTURE_PROFILE:
        raise ValueError("sampled texture metadata requires the texture profile")
    values = target_metadata_values(data, allow_texture=True)
    ps = data["ps"]
    resources = {name: ps[name] for name in (
        "binding_table_entry_count", "sampler_count", "texture_binding", "sampler_index")}
    for field, expected in (("binding_table_entry_count", 2), ("sampler_count", 2),
                            ("texture_binding", 1), ("sampler_index", 1)):
        if type(resources[field]) is not int or resources[field] != expected:
            raise ValueError(f"unsupported texture target metadata: {field}")
    return values, resources


def write_sampled_texture_shader_header(directory):
    data = validate_output(directory)
    values, resources = sampled_texture_target_metadata_values(data)
    lines = [
        "/* Generated by build_i915_tkernel_3d_shaders.py from Mesa 24.3.0.",
        " * Offline ADL-N UV / LOD-zero sampled texture profile.",
        " * VS SHA256: " + data["vs"]["sha256"],
        " * PS SHA256: " + data["ps"]["sha256"],
        " * Binary and metadata assertions do not grant execution permission. */",
        "#ifndef I915_TKERNEL_3D_SAMPLED_TEXTURE_SHADERS_H",
        "#define I915_TKERNEL_3D_SAMPLED_TEXTURE_SHADERS_H",
        '#include "i915_tkernel_3d_lib.h"',
        "static const struct i915_tkernel_3d_rcs_texture_shader_metadata",
        "tk3d_sampled_texture_metadata = {",
        "    {",
    ]
    lines.extend(f"        {value}U, /* {field} */" for field, value in values.items())
    lines.append("    },")
    lines.extend(f"    {value}U, /* {field} */" for field, value in resources.items())
    lines.append("};")
    for stage in ("vs", "ps"):
        binary = (directory / f"{stage}.bin").read_bytes()
        words = [int.from_bytes(binary[offset:offset + 4], "little")
                 for offset in range(0, len(binary), 4)]
        lines.append(f"static const uint32_t tk3d_sampled_texture_{stage}[] = {{")
        for offset in range(0, len(words), 4):
            packed = ", ".join(f"0x{word:08X}U" for word in words[offset:offset + 4])
            lines.append("    " + packed + ",")
        lines.append("};")
    lines.extend(["#endif", ""])
    output = directory / "i915_tkernel_3d_sampled_texture_shaders.h"
    with output.open("x") as header:
        header.write("\n".join(lines))
    return output


def msaa2_target_metadata_values(data):
    if data["profile"] != MSAA2_RESOLVE_PROFILE:
        raise ValueError("MSAA2 target metadata requires the resolve profile")
    vs, ps, device = data["vs"], data["ps"], data["device"]
    values = {
        "device_id": device["pci_id"],
        "gfx_verx10": device["verx10"],
        "vs_program_bytes": vs["program_size"],
        "vs_grf_start": vs["dispatch_grf_start_reg"],
        "vs_urb_read_length": vs["urb_read_length"],
        "vs_urb_entry_size": vs["urb_entry_size"],
        "vs_vue_num_slots": vs["vue_num_slots"],
        "vs_position_slot": vs["position_slot"],
        "max_vs_threads": device["max_vs_threads"],
        "ps_program_bytes": ps["program_size"],
        "ps_simd_mask": sum(1 << i for i, width in enumerate((8, 16, 32))
                            if ps[f"dispatch_{width}"]),
        "ps_kernel_offset16": ps["prog_offset_16"],
        "ps_kernel_offset32": ps["prog_offset_32"],
        "ps_grf_start8": ps["dispatch_grf_start_reg"],
        "ps_grf_start16": ps["dispatch_grf_start_reg_16"],
        "ps_grf_start32": ps["dispatch_grf_start_reg_32"],
        "max_ps_threads_per_psd": device["max_threads_per_psd"],
        "framebuffer_samples": ps["framebuffer_samples"],
        "ps_extra_input_flags": ps_extra_input_flags(ps),
        "ps_uses_src_depth": int(ps["uses_src_depth"]),
        "ps_uses_src_w": int(ps["uses_src_w"]),
        "ps_num_varying_inputs": ps["num_varying_inputs"],
        "ps_barycentric_interp_modes": ps["barycentric_interp_modes"],
        "source_texture_count": data["source_texture_count"],
        "source_sample_count": data["source_sample_count"],
        "destination_sample_count": data["destination_sample_count"],
        "binding_table_entry_count": data["binding_table_entry_count"],
        "sampler_count": data["sampler_count"],
    }
    fixed = {
        "device_id": 0x46d2, "gfx_verx10": 120,
        "vs_program_bytes": 80, "vs_grf_start": 2,
        "vs_urb_read_length": 1, "vs_urb_entry_size": 1,
        "vs_vue_num_slots": 2, "vs_position_slot": 1,
        "max_vs_threads": 546,
        "ps_program_bytes": 992, "ps_simd_mask": 3,
        "ps_kernel_offset16": 384, "ps_kernel_offset32": 0,
        "ps_grf_start8": 4, "ps_grf_start16": 6, "ps_grf_start32": 0,
        "max_ps_threads_per_psd": 64,
        "framebuffer_samples": 1, "ps_extra_input_flags": 24,
        "ps_uses_src_depth": 1, "ps_uses_src_w": 1,
        "ps_num_varying_inputs": 0, "ps_barycentric_interp_modes": 0,
        "source_texture_count": 1, "source_sample_count": 2,
        "destination_sample_count": 1, "binding_table_entry_count": 2,
        "sampler_count": 0,
    }
    for field, expected in fixed.items():
        value = values[field]
        if type(value) is not int or value != expected:
            raise ValueError(f"unsupported MSAA2 target metadata: {field}")
    if (vs["vue_slot_to_varying"] != [12, 0] or vs["dispatch_mode"] != 3
            or ps["dispatch_multi"] != 0
            or data["source_sample_indices"] != [0, 1]
            or data["resolve_mode"] != "arithmetic-average"):
        raise ValueError("unsupported MSAA2 target shader interface")
    return values


def write_msaa2_shader_header(directory):
    data = validate_output(directory)
    values = msaa2_target_metadata_values(data)
    lines = [
        "/* Generated by build_i915_tkernel_3d_shaders.py from Mesa 24.3.0.",
        " * Offline ADL-N 2x-to-1x arithmetic-average resolve profile.",
        " * VS SHA256: " + data["vs"]["sha256"],
        " * PS SHA256: " + data["ps"]["sha256"],
        " * Binary and metadata assertions do not grant execution permission. */",
        "#ifndef I915_TKERNEL_3D_MSAA2_RESOLVE_SHADERS_H",
        "#define I915_TKERNEL_3D_MSAA2_RESOLVE_SHADERS_H",
        '#include "i915_tkernel_3d_lib.h"',
        "static const struct i915_tkernel_3d_rcs_msaa2_shader_metadata",
        "tk3d_msaa2_resolve_metadata = {",
    ]
    lines.extend(f"    {value}U, /* {field} */" for field, value in values.items())
    lines.append("};")
    for stage in ("vs", "ps"):
        binary = (directory / f"{stage}.bin").read_bytes()
        words = [int.from_bytes(binary[offset:offset + 4], "little")
                 for offset in range(0, len(binary), 4)]
        lines.append(f"static const uint32_t tk3d_msaa2_resolve_{stage}[] = {{")
        for offset in range(0, len(words), 4):
            packed = ", ".join(f"0x{word:08X}U" for word in words[offset:offset + 4])
            lines.append("    " + packed + ",")
        lines.append("};")
    lines.extend(["#endif", ""])
    output = directory / "i915_tkernel_3d_msaa2_resolve_shaders.h"
    with output.open("x") as header:
        header.write("\n".join(lines))
    return output


def write_target_metadata(directory):
    data = validate_output(directory)
    values = target_metadata_values(data)
    lines = [
        "/* Generated offline assertions, NOT shader validation or GPU readiness.",
        " * VS SHA256: " + data["vs"]["sha256"],
        " * PS SHA256: " + data["ps"]["sha256"] + " */",
        "#ifndef I915_TKERNEL_3D_OFFLINE_METADATA_H",
        "#define I915_TKERNEL_3D_OFFLINE_METADATA_H",
        '#include "i915_tkernel_3d_lib.h"',
        "static const struct i915_tkernel_3d_rcs_shader_metadata",
        "i915_tkernel_3d_offline_metadata = {",
    ]
    lines.extend(f"    {value}U, /* {field} */" for field, value in values.items())
    lines.extend(["};", "#endif", ""])
    with (directory / "shader_metadata.h").open("x") as output:
        output.write("\n".join(lines))
    return data


def write_vertex_color_shader_header(directory):
    data = validate_output(directory)
    if data["profile"] not in COLOR_PROFILES:
        raise ValueError("the vertex-color shader header requires the vertex-color profile")
    noperspective = data["profile"] == COLOR_PROFILES[1]
    if noperspective:
        baseline = Path(__file__).with_name(
            "i915_tkernel_3d_vertex_color_shaders.h").read_text()
        for stage in ("vs", "ps"):
            array = baseline.split(f"tk3d_vertex_color_{stage}[] = {{", 1)[1]
            array = array.split("};", 1)[0]
            binary = b"".join(int(word, 16).to_bytes(4, "little")
                              for word in re.findall(r"0x([0-9A-Fa-f]+)U", array))
            if binary != (directory / f"{stage}.bin").read_bytes():
                raise ValueError(f"noperspective {stage} differs from shared vertex-color binary")
    name = "noperspective_color" if noperspective else "vertex_color"
    guard = f"I915_TKERNEL_3D_{name.upper()}_SHADERS_H"
    values = target_metadata_values(data)
    lines = [
        "/* Generated by build_i915_tkernel_3d_shaders.py from Mesa 24.3.0.",
        " * Offline ADL-N clip-float4 position/color VS and interpolated-color PS.",
        " * VS SHA256: " + data["vs"]["sha256"],
        " * PS SHA256: " + data["ps"]["sha256"],
        " * Generated binaries are little-endian and target execution stays gated. */",
        f"#ifndef {guard}",
        f"#define {guard}",
        '#include "i915_tkernel_3d_lib.h"',
        "static const struct i915_tkernel_3d_rcs_shader_metadata",
        f"tk3d_{name}_metadata = {{",
    ]
    lines.extend(f"    {value}U, /* {field} */" for field, value in values.items())
    lines.extend(["};"])
    for stage in ("vs", "ps"):
        if noperspective:
            continue
        binary = (directory / f"{stage}.bin").read_bytes()
        words = [int.from_bytes(binary[offset:offset + 4], "little")
                 for offset in range(0, len(binary), 4)]
        lines.append(f"static const uint32_t tk3d_{name}_{stage}[] = {{")
        for offset in range(0, len(words), 4):
            packed = ", ".join(f"0x{word:08X}U" for word in words[offset:offset + 4])
            lines.append("    " + packed + ",")
        lines.append("};")
    lines.extend(["#endif", ""])
    output = directory / f"i915_tkernel_3d_{name}_shaders.h"
    with output.open("x") as header:
        header.write("\n".join(lines))
    return output


def write_constant_half_shader_header(directory):
    data = validate_output(directory)
    if data["profile"] != "clip-float4-vs_constant-half-red-ps":
        raise ValueError("the constant-half shader header requires the constant-half profile")
    values = target_metadata_values(data)
    lines = [
        "/* Generated by build_i915_tkernel_3d_shaders.py from Mesa 24.3.0.",
        " * Offline ADL-N position VS and constant 0.5 red PS.",
        " * VS SHA256: " + data["vs"]["sha256"],
        " * PS SHA256: " + data["ps"]["sha256"],
        " * Generated binaries are little-endian and target execution stays gated. */",
        "#ifndef I915_TKERNEL_3D_CONSTANT_HALF_SHADERS_H",
        "#define I915_TKERNEL_3D_CONSTANT_HALF_SHADERS_H",
        '#include "i915_tkernel_3d_lib.h"',
        "static const struct i915_tkernel_3d_rcs_shader_metadata",
        "tk3d_constant_half_metadata = {",
    ]
    lines.extend(f"    {value}U, /* {field} */" for field, value in values.items())
    lines.extend(["};"])
    for stage in ("vs", "ps"):
        binary = (directory / f"{stage}.bin").read_bytes()
        words = [int.from_bytes(binary[offset:offset + 4], "little")
                 for offset in range(0, len(binary), 4)]
        lines.append(f"static const uint32_t tk3d_constant_half_{stage}[] = {{")
        for offset in range(0, len(words), 4):
            packed = ", ".join(f"0x{word:08X}U" for word in words[offset:offset + 4])
            lines.append("    " + packed + ",")
        lines.append("};")
    lines.extend(["#endif", ""])
    output = directory / "i915_tkernel_3d_constant_half_shaders.h"
    with output.open("x") as header:
        header.write("\n".join(lines))
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mesa-source", type=Path, required=True,
                        help="dedicated extracted Mesa 24.3.0 tree (Meson files are extended)")
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True,
                        help="new directory; existing outputs are never overwritten")
    parser.add_argument("--profile", choices=("constant-red", "vertex-color",
                                                "vertex-color-noperspective",
                                                "constant-half",
                                                "msaa2-average-resolve",
                                                "sampled-texture"),
                        default="constant-red")
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    source, build, output = (p.resolve() for p in
                             (args.mesa_source, args.build_dir, args.output))
    if (source / "VERSION").read_text().strip() != "24.3.0":
        parser.error("Mesa version must be exactly 24.3.0")
    if output.exists():
        parser.error("--output must not exist")
    for tool in ("meson", "ninja"):
        if shutil.which(tool) is None:
            parser.error(f"{tool} missing; install host dependencies first")
    overrides = [key for key in os.environ if key.startswith(("INTEL_", "MESA_"))]
    if overrides:
        parser.error("unset compiler/driver environment overrides: " + ", ".join(overrides))
    local = Path(__file__).resolve().parent
    shutil.copyfile(local / "i915_tkernel_3d_shader_host.c",
                    source / "src/intel/compiler/i915_tkernel_3d_shader_host.c")
    append_once(source / "src/meson.build", (
        f"\n{MARKER}\nif not with_any_intel\n  subdir('intel')\nendif\n"))
    append_once(source / "src/intel/compiler/meson.build", (
        f"\n{MARKER}\n"
        "executable('i915_tkernel_3d_shader_host', 'i915_tkernel_3d_shader_host.c',\n"
        "  include_directories : [inc_include, inc_src, inc_intel],\n"
        "  dependencies : [idep_nir, idep_mesautil, idep_intel_dev,\n"
        "                  idep_intel_compiler_brw], install : false)\n"))
    command = ["meson", "setup"]
    if (build / "meson-private/coredata.dat").exists():
        command.append("--reconfigure")
    subprocess.run(command + [str(build), str(source),
                   "-Dbuildtype=debugoptimized", "-Dgallium-drivers=[]",
                   "-Dvulkan-drivers=[]", "-Dplatforms=[]", "-Dopengl=false",
                   "-Dgles1=disabled", "-Dgles2=disabled", "-Degl=disabled",
                   "-Dglx=disabled", "-Dgbm=disabled", "-Dllvm=disabled",
                   "-Dshared-glapi=disabled", "-Dintel-clc=auto",
                   "-Dbuild-tests=false"], check=True)
    subprocess.run(["ninja", "-C", str(build), "-j", str(args.jobs), TARGET],
                   check=True)
    command = [str(build / TARGET), str(output)]
    if args.profile in ("vertex-color", "vertex-color-noperspective",
                        "constant-half", "msaa2-average-resolve", "sampled-texture"):
        command.append(args.profile)
    subprocess.run(command, check=True)
    if args.profile == "sampled-texture":
        data = validate_output(output)
        write_sampled_texture_shader_header(output)
        (output / "metadata.json").write_text(json.dumps(data, indent=2) + "\n")
    elif args.profile == "msaa2-average-resolve":
        data = validate_output(output)
        write_msaa2_shader_header(output)
    else:
        data = write_target_metadata(output)
        (output / "metadata.json").write_text(json.dumps(data, indent=2) + "\n")
        if args.profile in ("vertex-color", "vertex-color-noperspective"):
            write_vertex_color_shader_header(output)
        elif args.profile == "constant-half":
            write_constant_half_shader_header(output)
    print(f"Validated {data['profile']}: offline VS={data['vs']['program_size']} bytes, "
          f"PS={data['ps']['program_size']} bytes; execution remains disabled.")


if __name__ == "__main__":
    main()
