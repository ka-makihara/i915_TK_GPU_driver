"""Host-side tests for the reusable CPU 3D triangle renderer."""
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent


class Renderer3dTest(unittest.TestCase):
    def test_affine_matrix_multiply_composition_alias_and_overflow(self):
        source = (ROOT / "i915_gpu_3d.c").read_text()
        source = source.replace('#include "i915_gpu_3d.h"', '')
        program = r"""
#include <assert.h>
#include <limits.h>
#include <string.h>
#include "i915_gpu_3d.h"
""" + source + r"""
int main(void) {
    struct i915_gpu_3d_matrix translation, scale, composed, reverse, alias;
    struct i915_gpu_3d_matrix overflowing_left, overflowing_right, output;
    struct i915_gpu_3d_matrix saved;
    struct i915_gpu_3d_matrix identity;
    struct i915_gpu_3d_vertex input = {1, 2, 3}, transformed;
    uint32_t row, column;

    i915_gpu_3d_matrix_identity(&translation);
    i915_gpu_3d_matrix_identity(&scale);
    i915_gpu_3d_matrix_identity(&identity);
    translation.m[0][3] = 3 * 65536;
    translation.m[1][3] = -2 * 65536;
    translation.m[2][3] = 5 * 65536;
    scale.m[0][0] = 2 * 65536;
    scale.m[1][1] = 3 * 65536;
    scale.m[2][2] = 4 * 65536;
    assert(i915_gpu_3d_matrix_multiply(
        &translation, &scale, &composed) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_transform_vertex(
        &input, &composed, &identity, &transformed) == I915_GPU_3D_OK);
    assert(transformed.x == 5 && transformed.y == 4 && transformed.z == 17);
    assert(i915_gpu_3d_matrix_multiply(
        &scale, &translation, &reverse) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_transform_vertex(
        &input, &reverse, &identity, &transformed) == I915_GPU_3D_OK);
    assert(transformed.x == 8 && transformed.y == 0 && transformed.z == 32);

    alias = translation;
    assert(i915_gpu_3d_matrix_multiply(&alias, &scale, &alias) ==
        I915_GPU_3D_OK);
    assert(memcmp(&alias, &composed, sizeof(alias)) == 0);
    alias = scale;
    assert(i915_gpu_3d_matrix_multiply(&translation, &alias, &alias) ==
        I915_GPU_3D_OK);
    assert(memcmp(&alias, &composed, sizeof(alias)) == 0);

    for (row = 0U; row < 3U; row++)
        for (column = 0U; column < 4U; column++)
            output.m[row][column] = 0x12345678;
    saved = output;
    memset(&overflowing_left, 0, sizeof(overflowing_left));
    memset(&overflowing_right, 0, sizeof(overflowing_right));
    overflowing_left.m[0][0] = INT32_MIN;
    overflowing_left.m[0][1] = INT32_MIN;
    overflowing_right.m[0][0] = INT32_MIN;
    overflowing_right.m[1][0] = INT32_MIN;
    assert(i915_gpu_3d_matrix_multiply(
        &overflowing_left, &overflowing_right, &output) ==
        I915_GPU_3D_ERR_RANGE);
    assert(memcmp(&output, &saved, sizeof(output)) == 0);
    assert(i915_gpu_3d_matrix_multiply(
        0, &scale, &output) == I915_GPU_3D_ERR_PARAM);
    assert(memcmp(&output, &saved, sizeof(output)) == 0);
    assert(i915_gpu_3d_matrix_multiply(
        &translation, &scale, 0) == I915_GPU_3D_ERR_PARAM);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(program)
            subprocess.run(
                ["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_perspective_correct_uv_matches_independent_pixel_oracle(self):
        source = (ROOT / "i915_gpu_3d.c").read_text()
        source = source.replace('#include "i915_gpu_3d.h"', '')
        program = r"""
#include <assert.h>
#include <stdint.h>
#include "i915_gpu_3d.h"
""" + source + r"""
static int64_t edge(int ax, int ay, int bx, int by, int x2, int y2) {
    return (int64_t)(bx - ax) * (y2 - 2 * ay) -
        (int64_t)(by - ay) * (x2 - 2 * ax);
}
static uint32_t nearest(uint32_t uv, uint32_t extent) {
    uint64_t q16 = (uint64_t)uv * (extent - 1U);
    uint32_t sample = (uint32_t)((q16 + 32768U) / 65536U);
    return sample < extent ? sample : extent - 1U;
}
int main(void) {
    uint32_t color[32U * 32U], depth[32U * 32U], pixels[16U * 16U];
    struct i915_gpu_3d_context renderer;
    struct i915_gpu_3d_matrix identity;
    struct i915_gpu_3d_vertex vertices[3] = {
        {-6, 6, 4}, {12, 12, 8}, {0, -24, 16}
    };
    struct i915_gpu_3d_uv uvs[3] = {
        {0U, 0U}, {65536U, 0U}, {32768U, 65536U}
    };
    uint32_t indices[3] = {0U, 1U, 2U};
    struct i915_gpu_3d_texture texture = {
        pixels, 16U, 16U, 16U, I915_GPU_3D_TEXTURE_NEAREST,
        I915_GPU_3D_TEXTURE_ADDRESS_CLAMP, I915_GPU_3D_TEXTURE_XRGB8888
    };
    struct i915_gpu_3d_mesh mesh = {
        vertices, 3U, indices, 1U, 0, 0, 0, 0, uvs, &texture
    };
    const int sx[3] = {4, 28, 16};
    const int sy[3] = {4, 4, 28};
    const uint32_t inverse_z[3] = {
        (1U << 30) / 4U, (1U << 30) / 8U, (1U << 30) / 16U
    };
    const uint32_t uv_u[3] = {0U, 65536U, 32768U};
    const uint32_t uv_v[3] = {0U, 0U, 65536U};
    const uint32_t background = 0xFF101010U;
    int64_t area;
    uint32_t x, y, covered = 0U, perspective_disagrees = 0U;

    for (y = 0U; y < 16U; y++)
        for (x = 0U; x < 16U; x++)
            pixels[y * 16U + x] = 0xFF000000U |
                ((x + 1U) << 16) | ((y + 1U) << 8) | 0x5AU;
    assert(i915_gpu_3d_init(&renderer, color, depth, 32U, 32U) ==
        I915_GPU_3D_OK);
    i915_gpu_3d_matrix_identity(&identity);
    assert(i915_gpu_3d_clear(&renderer, background) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_mesh_textured(
        &renderer, &mesh, &identity, &identity, 8U, 1U) ==
        I915_GPU_3D_OK);

    area = edge(sx[0], sy[0], sx[1], sy[1], 2 * sx[2], 2 * sy[2]);
    assert(area > 0);
    for (y = 0U; y < 32U; y++) {
        for (x = 0U; x < 32U; x++) {
            int64_t e0 = edge(sx[1], sy[1], sx[2], sy[2],
                              (int)(2U * x + 1U), (int)(2U * y + 1U));
            int64_t e1 = edge(sx[2], sy[2], sx[0], sy[0],
                              (int)(2U * x + 1U), (int)(2U * y + 1U));
            int64_t e2 = edge(sx[0], sy[0], sx[1], sy[1],
                              (int)(2U * x + 1U), (int)(2U * y + 1U));
            uint32_t actual = color[y * 32U + x];

            if (e0 >= 0 && e1 >= 0 && e2 >= 0) {
                uint64_t alpha[3], weighted[3], normalized[3], total;
                uint32_t expected_u, expected_v, affine_u, affine_v;
                uint32_t expected, affine;

                alpha[0] = (uint64_t)e0 * 65536U / (uint64_t)area;
                alpha[1] = (uint64_t)e1 * 65536U / (uint64_t)area;
                alpha[2] = 65536U - alpha[0] - alpha[1];
                weighted[0] = alpha[0] * inverse_z[0];
                weighted[1] = alpha[1] * inverse_z[1];
                weighted[2] = alpha[2] * inverse_z[2];
                total = weighted[0] + weighted[1] + weighted[2];
                assert(total != 0U);
                normalized[0] = weighted[0] * 65536U / total;
                normalized[1] = weighted[1] * 65536U / total;
                normalized[2] = weighted[2] * 65536U / total;
                expected_u = (uint32_t)(
                    (uv_u[0] * normalized[0] +
                     uv_u[1] * normalized[1] +
                     uv_u[2] * normalized[2]) / 65536U);
                expected_v = (uint32_t)(
                    (uv_v[0] * normalized[0] +
                     uv_v[1] * normalized[1] +
                     uv_v[2] * normalized[2]) / 65536U);
                affine_u = (uint32_t)(
                    (uv_u[0] * alpha[0] + uv_u[1] * alpha[1] +
                     uv_u[2] * alpha[2]) / 65536U);
                affine_v = (uint32_t)(
                    (uv_v[0] * alpha[0] + uv_v[1] * alpha[1] +
                     uv_v[2] * alpha[2]) / 65536U);
                expected = pixels[nearest(expected_v, 16U) * 16U +
                                  nearest(expected_u, 16U)];
                affine = pixels[nearest(affine_v, 16U) * 16U +
                                nearest(affine_u, 16U)];
                assert(actual == expected);
                assert(depth[y * 32U + x] != 0U);
                if (expected != affine)
                    perspective_disagrees++;
                covered++;
            } else {
                assert(actual == background);
                assert(depth[y * 32U + x] == 0U);
            }
        }
    }
    assert(covered > 200U);
    assert(perspective_disagrees > 0U);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(program)
            subprocess.run(
                ["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_depth_projection_clipping_and_validation(self):
        source = (ROOT / "i915_gpu_3d.c").read_text()
        source = source.replace('#include "i915_gpu_3d.h"', '')
        program = r"""
#include <assert.h>
#include <stdint.h>
#include "i915_gpu_3d.h"
""" + source + r"""
int main(void) {
    uint32_t color_storage[16 * 16 + 2], depth_storage[16 * 16 + 2];
    uint32_t *color = color_storage + 1;
    uint32_t *depth = depth_storage + 1;
    struct i915_gpu_3d_context renderer;
    struct i915_gpu_3d_matrix model, view;
    struct i915_gpu_3d_vertex transformed;
    struct i915_gpu_3d_vertex mesh_vertices[6] = {
        {-4, -4, 8}, {4, -4, 8}, {0, 4, 8},
        {-2, -2, 4}, {2, -2, 4}, {0, 2, 4}
    };
    uint32_t mesh_indices[6] = {0, 1, 2, 3, 4, 5};
    uint32_t mesh_colors[2] = {0xFFFF0000U, 0xFF00FF00U};
    struct i915_gpu_3d_vertex mesh_normals[2] = {
        {0, 0, -32767}, {0, 0, -32767}
    };
    struct i915_gpu_3d_mesh mesh = {
        mesh_vertices, 6, mesh_indices, 2, mesh_colors, mesh_normals,
        0, 0, 0, 0
    };
    struct i915_gpu_3d_vertex lit_vertices[6] = {
        {-4, -2, 8}, {-1, -2, 8}, {-2, 2, 8},
        {1, -2, 8}, {4, -2, 8}, {2, 2, 8}
    };
    uint32_t lit_indices[6] = {0, 1, 2, 3, 4, 5};
    struct i915_gpu_3d_vertex lit_normals[2] = {
        {0, 0, -32767}, {0, 0, 32767}
    };
    struct i915_gpu_3d_mesh lit_mesh = {
        lit_vertices, 6, lit_indices, 2, 0, lit_normals, 0, 0, 0, 0
    };
    struct i915_gpu_3d_light light = {{0, 0, -1}, 64, 191};
    struct i915_gpu_3d_directional_light texture_lights[2] = {
        {{0, 0, -32767}, 16U}, {{0, 0, -32767}, 16U}
    };
    struct i915_gpu_3d_point_light point_light = {{0, 0, 0}, 16U, 128U};
    struct i915_gpu_3d_spot_light spot_light = {
        {0, 0, 0}, {0, 0, 32767}, 16U, 128U, 30000U, 20000U
    };
    struct i915_gpu_3d_fog fog = {4U, 12U, 0xFF0000FFU};
    struct i915_gpu_3d_vertex slanted_normal = {23170, 0, -23170};
    struct i915_gpu_3d_mesh slanted_mesh = {
        lit_vertices, 3, lit_indices, 1, 0, &slanted_normal,
        0, 0, 0, 0
    };
    struct i915_gpu_3d_vertex smooth_vertices[3] = {
        {-6, -6, 8}, {6, -6, 8}, {0, 6, 8}
    };
    uint32_t smooth_indices[3] = {0, 1, 2};
    uint32_t smooth_colors[3] = {
        0xFFFFFFFFU, 0xFFFFFFFFU, 0xFFFFFFFFU
    };
    struct i915_gpu_3d_vertex smooth_normals[3] = {
        {32767, 0, 0}, {0, 0, -32767}, {23170, 0, -23170}
    };
    struct i915_gpu_3d_mesh smooth_mesh = {
        smooth_vertices, 3, smooth_indices, 1, 0, 0,
        smooth_colors, smooth_normals, 0, 0
    };
    struct i915_gpu_3d_vertex perspective_vertices[3] = {
        {-3, 3, 4}, {6, 6, 8}, {0, -12, 16}
    };
    uint32_t perspective_colors[3] = {
        0xFFFF0000U, 0xFF00FF00U, 0xFF0000FFU
    };
    struct i915_gpu_3d_vertex perspective_normals[3] = {
        {0, 0, -32767}, {0, 0, -32767}, {0, 0, -32767}
    };
    struct i915_gpu_3d_mesh perspective_mesh = {
        perspective_vertices, 3, smooth_indices, 1, 0, 0,
        perspective_colors, perspective_normals, 0, 0
    };
    struct i915_gpu_3d_uv texture_uvs[3] = {
        {0U, 0U}, {65536U, 0U}, {32768U, 65536U}
    };
    struct i915_gpu_3d_uv perspective_uvs[3] = {
        {0U, 0U}, {65536U, 0U}, {32768U, 65536U}
    };
    uint32_t texture_pixels[4] = {
        0xFFFF0000U, 0xFF00FF00U, 0xFF0000FFU, 0xFFFFFFFFU
    };
    uint32_t texture_tints[1] = {0xFFFF0000U};
    struct i915_gpu_3d_texture texture = {
        texture_pixels, 2, 2, 2, I915_GPU_3D_TEXTURE_NEAREST,
        I915_GPU_3D_TEXTURE_ADDRESS_CLAMP, I915_GPU_3D_TEXTURE_XRGB8888
    };
    struct i915_gpu_3d_mesh texture_mesh = {
        smooth_vertices, 3, smooth_indices, 1, 0, 0, 0, 0,
        texture_uvs, &texture
    };
    struct i915_gpu_3d_uv repeated_uvs[3] = {
        {65536U, 65536U}, {131072U, 65536U}, {98304U, 131072U}
    };
    struct i915_gpu_3d_uv extreme_repeat_uvs[3] = {
        {0xFFFFFFFFU, 0xFFFFFFFFU},
        {0xFFFFFFFEU, 0xFFFFFFF0U},
        {0xFFFFFF00U, 0xFFFFFF80U}
    };
    uint32_t seam_pixels[2] = {0xFFFF0000U, 0xFF0000FFU};
    struct i915_gpu_3d_texture seam_texture = {
        seam_pixels, 2U, 1U, 2U, I915_GPU_3D_TEXTURE_BILINEAR,
        I915_GPU_3D_TEXTURE_ADDRESS_REPEAT, I915_GPU_3D_TEXTURE_XRGB8888
    };
    struct i915_gpu_3d_uv seam_uv = {49152U, 0U};
    uint32_t alpha_pixel[1] = {0xFFFFFFFFU};
    uint32_t alpha_tint[1] = {0x80FF0000U};
    struct i915_gpu_3d_texture alpha_texture = {
        alpha_pixel, 1U, 1U, 1U, I915_GPU_3D_TEXTURE_NEAREST,
        I915_GPU_3D_TEXTURE_ADDRESS_CLAMP, I915_GPU_3D_TEXTURE_XRGB8888
    };
    uint32_t argb_pixel[1] = {0x80FFFFFFU};
    struct i915_gpu_3d_texture argb_texture = {
        argb_pixel, 1U, 1U, 1U, I915_GPU_3D_TEXTURE_NEAREST,
        I915_GPU_3D_TEXTURE_ADDRESS_CLAMP, I915_GPU_3D_TEXTURE_ARGB8888
    };
    uint32_t argb_tint[1] = {0x80FF0000U};
    struct i915_gpu_3d_mesh argb_mesh = {
        smooth_vertices, 3U, smooth_indices, 1U, argb_tint, 0, 0, 0,
        texture_uvs, &argb_texture
    };
    uint32_t argb_filter_pixels[2] = {0x00FFFFFFU, 0xFFFFFFFFU};
    struct i915_gpu_3d_texture argb_filter_texture = {
        argb_filter_pixels, 2U, 1U, 2U, I915_GPU_3D_TEXTURE_BILINEAR,
        I915_GPU_3D_TEXTURE_ADDRESS_CLAMP, I915_GPU_3D_TEXTURE_ARGB8888
    };
    struct i915_gpu_3d_uv argb_filter_uv = {32768U, 0U};
    struct i915_gpu_3d_mesh alpha_mesh = {
        smooth_vertices, 3U, smooth_indices, 1U, alpha_tint, 0, 0, 0,
        texture_uvs, &alpha_texture
    };
    struct i915_gpu_3d_mesh solid_alpha_mesh = {
        smooth_vertices, 3U, smooth_indices, 1U, alpha_tint, 0, 0, 0, 0, 0
    };
    uint32_t vertex_opacities[3] = {
        0x00FFFFFFU, 0x00FFFFFFU, 0xFFFFFFFFU
    };
    struct i915_gpu_3d_mesh vertex_alpha_mesh = {
        smooth_vertices, 3U, smooth_indices, 1U, alpha_tint, 0,
        vertex_opacities, 0, 0, 0
    };
    struct i915_gpu_3d_vertex alpha_occluder_vertices[3] = {
        {-6, -6, 4}, {6, -6, 4}, {0, 6, 4}
    };
    struct i915_gpu_3d_mesh alpha_occluder_mesh = {
        alpha_occluder_vertices, 3U, smooth_indices, 1U, 0, 0, 0, 0, 0, 0
    };
    struct i915_gpu_3d_vertex texture_normals[3] = {
        {0, 0, 32767}, {0, 0, 32767}, {0, 0, 32767}
    };
    struct i915_gpu_3d_mesh lit_texture_mesh = {
        smooth_vertices, 3, smooth_indices, 1, 0, 0, 0, 0,
        texture_uvs, &texture
    };
    struct i915_gpu_3d_mesh perspective_texture_mesh = {
        perspective_vertices, 3, smooth_indices, 1, 0, 0, 0, 0,
        perspective_uvs, &texture
    };
    struct i915_gpu_3d_vertex clipped_texture_vertices[3] = {
        {-6, -6, 1}, {6, -6, 8}, {0, 6, 8}
    };
    struct i915_gpu_3d_mesh clipped_texture_mesh = {
        clipped_texture_vertices, 3, smooth_indices, 1, 0, 0, 0, 0,
        texture_uvs, &texture
    };
    struct i915_gpu_3d_vertex bilinear_vertices[3] = {
        {-6, -6, 8}, {6, -6, 8}, {6, 6, 8}
    };
    struct i915_gpu_3d_uv bilinear_uvs[3] = {
        {0U, 0U}, {0U, 0U}, {65536U, 65536U}
    };
    struct i915_gpu_3d_mesh bilinear_mesh = {
        bilinear_vertices, 3, smooth_indices, 1, 0, 0, 0, 0,
        bilinear_uvs, &texture
    };
    struct i915_gpu_3d_vertex transform_input = {1, 2, 3};
    struct i915_gpu_3d_vertex far_a = {-4, -4, 8};
    struct i915_gpu_3d_vertex far_b = { 4, -4, 8};
    struct i915_gpu_3d_vertex far_c = { 0,  4, 8};
    struct i915_gpu_3d_vertex near_a = {-2, -2, 4};
    struct i915_gpu_3d_vertex near_b = { 2, -2, 4};
    struct i915_gpu_3d_vertex near_c = { 0,  2, 4};
    struct i915_gpu_3d_vertex clipped_a = {-4, -4, 1};
    struct i915_gpu_3d_vertex clipped_b = { 4, -4, 4};
    struct i915_gpu_3d_vertex clipped_c = { 0,  4, 4};
    struct i915_gpu_3d_vertex far_line_a = {-4, 0, 8};
    struct i915_gpu_3d_vertex far_line_b = { 4, 0, 8};
    struct i915_gpu_3d_vertex near_line_a = {-2, 0, 4};
    struct i915_gpu_3d_vertex near_line_b = { 2, 0, 4};
    struct i915_gpu_3d_vertex outside_a = {-2, -2, -3};
    struct i915_gpu_3d_vertex outside_b = { 2, -2, -3};
    struct i915_gpu_3d_vertex outside_c = { 0,  2, -3};
    struct i915_gpu_3d_vertex degenerate_a = {0, 0, 4};
    struct i915_gpu_3d_vertex degenerate_b = {1, 1, 4};
    struct i915_gpu_3d_vertex degenerate_c = {2, 2, 4};
    struct i915_gpu_3d_vertex huge_a = {INT32_MAX, -4, 2};
    struct i915_gpu_3d_vertex huge_b = { 4, -4, 8};
    struct i915_gpu_3d_vertex huge_c = { 0,  4, 8};
    struct i915_gpu_3d_vertex ortho_near[3] = {
        {-2, -2, 4}, {2, -2, 4}, {0, 2, 4}
    };
    struct i915_gpu_3d_vertex ortho_far[3] = {
        {-2, -2, 16}, {2, -2, 16}, {0, 2, 16}
    };
    uint32_t index, covered = 0;
    color_storage[0] = color_storage[257] = 0x12345678U;
    depth_storage[0] = depth_storage[257] = 0x87654321U;
    assert(i915_gpu_3d_init(0, color, depth, 16, 16) ==
        I915_GPU_3D_ERR_PARAM);
    assert(i915_gpu_3d_init(&renderer, 0, depth, 16, 16) ==
        I915_GPU_3D_ERR_PARAM);
    assert(i915_gpu_3d_init(&renderer, color, color, 16, 16) ==
        I915_GPU_3D_ERR_PARAM);
    assert(i915_gpu_3d_init(&renderer, color, depth, 0, 16) ==
        I915_GPU_3D_ERR_PARAM);
    assert(i915_gpu_3d_init(&renderer, color, depth, 32769, 1) ==
        I915_GPU_3D_ERR_RANGE);
    assert(i915_gpu_3d_init(&renderer, color, depth, 16, 16) ==
        I915_GPU_3D_OK);
    assert(renderer.projection == I915_GPU_3D_PROJECTION_PERSPECTIVE);
    assert(renderer.cull_mode == I915_GPU_3D_CULL_NONE);
    assert(renderer.blend_mode == I915_GPU_3D_BLEND_NONE);
    assert(i915_gpu_3d_set_blend_mode(&renderer,
        (enum i915_gpu_3d_blend_mode)2) == I915_GPU_3D_ERR_PARAM);
    assert(i915_gpu_3d_set_projection(&renderer,
        I915_GPU_3D_PROJECTION_ORTHOGRAPHIC, 0U) ==
        I915_GPU_3D_ERR_PARAM);
    assert(i915_gpu_3d_set_cull_mode(&renderer,
        (enum i915_gpu_3d_cull_mode)3) == I915_GPU_3D_ERR_PARAM);
    i915_gpu_3d_matrix_identity(&model);
    i915_gpu_3d_matrix_identity(&view);
    model.m[0][3] = 5 * 65536;
    view.m[2][3] = 7 * 65536;
    assert(i915_gpu_3d_transform_vertex(&transform_input, &model, &view,
        &transformed) == I915_GPU_3D_OK);
    assert(transformed.x == 6 && transformed.y == 2 && transformed.z == 10);
    i915_gpu_3d_matrix_identity(&model);
    i915_gpu_3d_matrix_identity(&view);
    assert(i915_gpu_3d_draw_mesh(&renderer, &mesh, &model, &view,
        8, 2, 0xFFFFFFFFU) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFF00FF00U);
    assert(i915_gpu_3d_set_projection(&renderer,
        I915_GPU_3D_PROJECTION_ORTHOGRAPHIC, 8U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_triangle(&renderer, &ortho_near[0],
        &ortho_near[1], &ortho_near[2], 8U, 2U, 0xFFFF0000U) ==
        I915_GPU_3D_OK);
    for (index = 0U; index < 256U; index++)
        if (color[index] == 0xFFFF0000U)
            covered++;
    assert(covered > 10U);
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_triangle(&renderer, &ortho_far[0],
        &ortho_far[1], &ortho_far[2], 8U, 2U, 0xFF0000FFU) ==
        I915_GPU_3D_OK);
    {
        uint32_t far_coverage = 0U;

        for (index = 0U; index < 256U; index++)
            if (color[index] == 0xFF0000FFU)
                far_coverage++;
        assert(far_coverage == covered);
    }
    assert(i915_gpu_3d_set_projection(&renderer,
        I915_GPU_3D_PROJECTION_PERSPECTIVE, 0U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    mesh_indices[5] = 6;
    assert(i915_gpu_3d_draw_mesh(&renderer, &mesh, &model, &view,
        8, 2, 0xFFFFFFFFU) == I915_GPU_3D_ERR_RANGE);
    for (index = 0; index < 256; index++)
        assert(color[index] == 0xFF101010U && depth[index] == 0);
    mesh_indices[5] = 5;
    model.m[0][0] = INT32_MAX;
    transform_input.x = INT32_MAX;
    assert(i915_gpu_3d_transform_vertex(&transform_input, &model, &view,
        &transformed) == I915_GPU_3D_ERR_RANGE);
    assert(i915_gpu_3d_transform_vertex(0, &model, &view, &transformed) ==
        I915_GPU_3D_ERR_PARAM);
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    i915_gpu_3d_matrix_identity(&model);
    i915_gpu_3d_matrix_identity(&view);
    assert(i915_gpu_3d_draw_mesh_lit(&renderer, &lit_mesh, &model, &view,
        &light, 8, 2, 0xFFFFFFFFU) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 6] == 0xFFFFFFFFU);
    assert(color[8 * 16 + 10] == 0xFF404040U);
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    light.ambient = 0;
    light.diffuse = 255;
    assert(i915_gpu_3d_draw_mesh_smooth(&renderer, &smooth_mesh,
        &model, &view, &light, 8, 2) == I915_GPU_3D_OK);
    {
        uint32_t darkest = 255U, brightest = 0U, intermediate = 0U;

        for (index = 0U; index < 256U; index++) {
            if (color[index] == 0xFF101010U)
                continue;
            if (((color[index] >> 16) & 0xFFU) < darkest)
                darkest = (color[index] >> 16) & 0xFFU;
            if (((color[index] >> 16) & 0xFFU) > brightest)
                brightest = (color[index] >> 16) & 0xFFU;
            if (((color[index] >> 16) & 0xFFU) > 0U &&
                ((color[index] >> 16) & 0xFFU) < 255U)
                intermediate++;
        }
        assert(darkest < 20U && brightest > 220U);
        assert(intermediate > 20U);
    }
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    smooth_normals[2].x = smooth_normals[2].y = smooth_normals[2].z = 0;
    assert(i915_gpu_3d_draw_mesh_smooth(&renderer, &smooth_mesh,
        &model, &view, &light, 8, 2) == I915_GPU_3D_ERR_RANGE);
    for (index = 0; index < 256; index++)
        assert(color[index] == 0xFF101010U && depth[index] == 0);
    smooth_normals[2].z = -23170;
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    light.direction.x = 0;
    light.direction.y = 0;
    light.direction.z = -32767;
    assert(i915_gpu_3d_draw_mesh_smooth(&renderer, &perspective_mesh,
        &model, &view, &light, 8, 2) == I915_GPU_3D_OK);
    assert(((color[5 * 16 + 5] >> 16) & 0xFFU) > 190U);
    assert(((color[5 * 16 + 5] >> 8) & 0xFFU) >= 20U &&
        ((color[5 * 16 + 5] >> 8) & 0xFFU) <= 35U);
    assert((color[5 * 16 + 5] & 0xFFU) >= 20U &&
        (color[5 * 16 + 5] & 0xFFU) <= 35U);
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_mesh_textured(&renderer, &texture_mesh,
        &model, &view, 8, 2) == I915_GPU_3D_OK);
    assert(color[12 * 16 + 4] == 0xFFFF0000U);
    assert(color[12 * 16 + 12] == 0xFF00FF00U);
    assert(color[8 * 16 + 8] == 0xFF00FF00U);
    assert(i915_gpu_3d_set_blend_mode(&renderer,
        I915_GPU_3D_BLEND_ALPHA) == I915_GPU_3D_OK);
    alpha_tint[0] = 0x80FF0000U;
    assert(i915_gpu_3d_clear(&renderer, 0xFF0000FFU) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_mesh(&renderer, &solid_alpha_mesh,
        &model, &view, 8, 2, 0xFFFFFFFFU) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFF80007FU);
    assert(depth[8 * 16 + 8] == 0U);
    alpha_tint[0] = 0xFFFF0000U;
    assert(i915_gpu_3d_clear(&renderer, 0xFF0000FFU) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_mesh(&renderer, &vertex_alpha_mesh,
        &model, &view, 8, 2, 0xFFFFFFFFU) == I915_GPU_3D_OK);
    assert(((color[4 * 16 + 8] >> 16) & 0xFFU) >
        ((color[12 * 16 + 8] >> 16) & 0xFFU));
    assert(((color[12 * 16 + 8] >> 16) & 0xFFU) < 80U);
    alpha_tint[0] = 0x80FF0000U;
    assert(i915_gpu_3d_clear(&renderer, 0xFF0000FFU) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_mesh_textured(&renderer, &argb_mesh,
        &model, &view, 8, 2) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFF4000BFU);
    assert(depth[8 * 16 + 8] == 0U);
    argb_pixel[0] = 0x00FFFFFFU;
    assert(i915_gpu_3d_draw_mesh_textured(&renderer, &argb_mesh,
        &model, &view, 8, 2) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFF4000BFU);
    assert(depth[8 * 16 + 8] == 0U);
    argb_pixel[0] = 0x80FFFFFFU;
    assert(i915_gpu_3d_clear(&renderer, 0xFF0000FFU) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_triangle(&renderer, &smooth_vertices[0],
        &smooth_vertices[1], &smooth_vertices[2], 8, 2,
        0x80FF0000U) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFF80007FU);
    assert(depth[8 * 16 + 8] == 0U);
    alpha_tint[0] = 0xFFFF0000U;
    assert(i915_gpu_3d_clear(&renderer, 0xFF0000FFU) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_mesh_textured(&renderer, &alpha_mesh,
        &model, &view, 8, 2) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFFFF0000U);
    assert(depth[8 * 16 + 8] != 0U);
    alpha_tint[0] = 0x80FF0000U;
    assert(i915_gpu_3d_clear(&renderer, 0xFF0000FFU) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_mesh_textured(&renderer, &alpha_mesh,
        &model, &view, 8, 2) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFF80007FU);
    assert(depth[8 * 16 + 8] == 0U);
    alpha_tint[0] = 0x00FFFFFFU;
    assert(i915_gpu_3d_draw_mesh_textured(&renderer, &alpha_mesh,
        &model, &view, 8, 2) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFF80007FU && depth[8 * 16 + 8] == 0U);
    alpha_tint[0] = 0x80FF0000U;
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_mesh(&renderer, &alpha_occluder_mesh,
        &model, &view, 8, 2, 0xFF00FF00U) == I915_GPU_3D_OK);
    {
        uint32_t occluded_color = color[8 * 16 + 8];
        uint32_t occluded_depth = depth[8 * 16 + 8];

        assert(i915_gpu_3d_draw_mesh_textured(&renderer, &alpha_mesh,
            &model, &view, 8, 2) == I915_GPU_3D_OK);
        assert(color[8 * 16 + 8] == occluded_color);
        assert(depth[8 * 16 + 8] == occluded_depth);
    }
    assert(i915_gpu_3d_set_blend_mode(&renderer,
        I915_GPU_3D_BLEND_NONE) == I915_GPU_3D_OK);
    assert(gpu_3d_sample_texture(&seam_texture, &seam_uv) ==
        0xFF7F007FU);
    seam_uv.u = 65536U;
    assert(gpu_3d_sample_texture(&seam_texture, &seam_uv) ==
        0xFFFF0000U);
    assert(gpu_3d_sample_texture(&argb_filter_texture,
        &argb_filter_uv) == 0x7FFFFFFFU);
    texture.address_mode = I915_GPU_3D_TEXTURE_ADDRESS_REPEAT;
    texture_mesh.vertex_uvs = repeated_uvs;
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_mesh_textured(&renderer, &texture_mesh,
        &model, &view, 8, 2) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] != 0xFF101010U);
    texture_mesh.vertex_uvs = extreme_repeat_uvs;
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_mesh_textured(&renderer, &texture_mesh,
        &model, &view, 8, 2) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] != 0xFF101010U);
    texture_mesh.vertex_uvs = texture_uvs;
    texture.address_mode = I915_GPU_3D_TEXTURE_ADDRESS_CLAMP;
    texture_mesh.triangle_colors = texture_tints;
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_mesh_textured(&renderer, &texture_mesh,
        &model, &view, 8, 2) == I915_GPU_3D_OK);
    assert(color[12 * 16 + 4] == 0xFFFF0000U);
    assert(color[12 * 16 + 12] == 0xFF000000U);
    texture_mesh.triangle_colors = 0;
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_mesh_textured(&renderer, &texture_mesh,
        &model, &view, 8, 2) == I915_GPU_3D_OK);
    {
        uint32_t unlit_pixel = color[8 * 16 + 8];

        assert(i915_gpu_3d_draw_mesh_textured_lit(&renderer, &texture_mesh,
            &model, &view, &light, 8, 2) == I915_GPU_3D_ERR_PARAM);
        lit_texture_mesh.vertex_normals = texture_normals;
        light.direction.x = 0;
        light.direction.y = 0;
        light.direction.z = -32767;
        light.ambient = 64;
        light.diffuse = 191;
        texture_normals[0].z = texture_normals[1].z =
            texture_normals[2].z = -32767;
        assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
        lit_texture_mesh.triangle_colors = texture_tints;
        assert(i915_gpu_3d_draw_mesh_textured_lit(&renderer,
            &lit_texture_mesh, &model, &view, &light, 8, 2) ==
            I915_GPU_3D_OK);
        assert((color[8 * 16 + 8] & 0xFFU) == 0U);
        lit_texture_mesh.triangle_colors = 0;
        assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
        assert(i915_gpu_3d_draw_mesh_textured_lit(&renderer,
            &lit_texture_mesh, &model, &view, &light, 8, 2) ==
            I915_GPU_3D_OK);
        assert(color[8 * 16 + 8] == unlit_pixel);
        texture_normals[0].z = texture_normals[1].z =
            texture_normals[2].z = -32767;
        light.ambient = 16;
        light.diffuse = 16;
        assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
        assert(i915_gpu_3d_draw_mesh_textured_lit(&renderer,
            &lit_texture_mesh, &model, &view, &light, 8, 2) ==
            I915_GPU_3D_OK);
        {
            uint32_t diffuse_pixel = color[8 * 16 + 8];

            assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) ==
                I915_GPU_3D_OK);
            assert(i915_gpu_3d_draw_mesh_textured_specular(&renderer,
                &lit_texture_mesh, &model, &view, &light, 128U, 4U, 8, 2) ==
                I915_GPU_3D_OK);
            assert(((color[8 * 16 + 8] >> 16) & 0xFFU) >
                ((diffuse_pixel >> 16) & 0xFFU));
            assert(((color[8 * 16 + 8] >> 8) & 0xFFU) >
                ((diffuse_pixel >> 8) & 0xFFU));
            assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) ==
                I915_GPU_3D_OK);
            assert(i915_gpu_3d_draw_mesh_textured_multilight_specular(
                &renderer, &lit_texture_mesh, &model, &view, 16U,
                texture_lights, 2U, 0U, 8U, 8U, 2U) ==
                I915_GPU_3D_OK);
            assert(((color[8 * 16 + 8] >> 8) & 0xFFU) >
                ((diffuse_pixel >> 8) & 0xFFU));
            assert(i915_gpu_3d_draw_mesh_textured_multilight_specular(
                &renderer, &lit_texture_mesh, &model, &view, 224U,
                texture_lights, 2U, 0U, 8U, 8U, 2U) ==
                I915_GPU_3D_ERR_PARAM);
            assert(i915_gpu_3d_draw_mesh_textured_multilight_specular(
                &renderer, &lit_texture_mesh, &model, &view, 16U,
                texture_lights, I915_GPU_3D_MAX_DIRECTIONAL_LIGHTS + 1U,
                0U, 8U, 8U, 2U) == I915_GPU_3D_ERR_PARAM);
            texture_lights[1].direction.x = 0;
            texture_lights[1].direction.y = 0;
            texture_lights[1].direction.z = 0;
            assert(i915_gpu_3d_draw_mesh_textured_multilight_specular(
                &renderer, &lit_texture_mesh, &model, &view, 16U,
                texture_lights, 2U, 0U, 8U, 8U, 2U) ==
                I915_GPU_3D_ERR_RANGE);
            assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) ==
                I915_GPU_3D_OK);
            assert(i915_gpu_3d_draw_mesh_textured_point_specular(
                &renderer, &lit_texture_mesh, &model, &view, 16U,
                &point_light, 0U, 8U, 8U, 2U) == I915_GPU_3D_OK);
            assert(((color[8 * 16 + 8] >> 8) & 0xFFU) > 16U &&
                ((color[8 * 16 + 8] >> 8) & 0xFFU) < 80U);
            point_light.range = 4U;
            assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) ==
                I915_GPU_3D_OK);
            assert(i915_gpu_3d_draw_mesh_textured_point_specular(
                &renderer, &lit_texture_mesh, &model, &view, 16U,
                &point_light, 0U, 8U, 8U, 2U) == I915_GPU_3D_OK);
            assert(((color[8 * 16 + 8] >> 8) & 0xFFU) == 16U);
            point_light.range = 0U;
            assert(i915_gpu_3d_draw_mesh_textured_point_specular(
                &renderer, &lit_texture_mesh, &model, &view, 16U,
                &point_light, 0U, 8U, 8U, 2U) ==
                I915_GPU_3D_ERR_PARAM);
            assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) ==
                I915_GPU_3D_OK);
            assert(i915_gpu_3d_draw_mesh_textured_spot_specular(
                &renderer, &lit_texture_mesh, &model, &view, 16U,
                &spot_light, 0U, 8U, 8U, 2U) == I915_GPU_3D_OK);
            assert(((color[8 * 16 + 8] >> 8) & 0xFFU) > 16U &&
                ((color[8 * 16 + 8] >> 8) & 0xFFU) < 80U);
            spot_light.direction.z = 0;
            spot_light.direction.x = 32767;
            assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) ==
                I915_GPU_3D_OK);
            assert(i915_gpu_3d_draw_mesh_textured_spot_specular(
                &renderer, &lit_texture_mesh, &model, &view, 16U,
                &spot_light, 0U, 8U, 8U, 2U) == I915_GPU_3D_OK);
            assert(((color[8 * 16 + 8] >> 8) & 0xFFU) == 16U);
            spot_light.direction.x = 0;
            spot_light.direction.z = 32767;
            spot_light.inner_cosine = 10000U;
            assert(i915_gpu_3d_draw_mesh_textured_spot_specular(
                &renderer, &lit_texture_mesh, &model, &view, 16U,
                &spot_light, 0U, 8U, 8U, 2U) ==
                I915_GPU_3D_ERR_PARAM);
            assert(i915_gpu_3d_draw_mesh_textured_specular(&renderer,
                &lit_texture_mesh, &model, &view, &light, 128U, 0U, 8, 2) ==
                I915_GPU_3D_ERR_PARAM);
        }
        texture_normals[2].x = texture_normals[2].y =
            texture_normals[2].z = 0;
        assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
        assert(i915_gpu_3d_draw_mesh_textured_lit(&renderer,
            &lit_texture_mesh, &model, &view, &light, 8, 2) ==
            I915_GPU_3D_ERR_RANGE);
        for (index = 0U; index < 256U; index++)
            assert(color[index] == 0xFF101010U && depth[index] == 0U);
        texture_normals[2].z = 32767;
    }
    texture.filter = I915_GPU_3D_TEXTURE_BILINEAR;
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_mesh_textured(&renderer, &bilinear_mesh,
        &model, &view, 8, 2) == I915_GPU_3D_OK);
    assert(((color[8 * 16 + 7] >> 16) & 0xFFU) >= 120U &&
        ((color[8 * 16 + 7] >> 16) & 0xFFU) <= 135U);
    assert(((color[8 * 16 + 7] >> 8) & 0xFFU) >= 108U &&
        ((color[8 * 16 + 7] >> 8) & 0xFFU) <= 125U);
    assert((color[8 * 16 + 7] & 0xFFU) >= 108U &&
        (color[8 * 16 + 7] & 0xFFU) <= 125U);
    texture.filter = I915_GPU_3D_TEXTURE_NEAREST;
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    {
        uint32_t textured_pixels = 0U;

        assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) ==
            I915_GPU_3D_OK);
        assert(i915_gpu_3d_draw_mesh_textured(&renderer,
            &clipped_texture_mesh, &model, &view, 8, 2) ==
            I915_GPU_3D_OK);
        for (index = 0U; index < 256U; index++) {
            if (color[index] != 0xFF101010U)
                textured_pixels++;
        }
        assert(textured_pixels > 20U);
    }
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_mesh_textured(&renderer,
        &perspective_texture_mesh, &model, &view, 8, 2) ==
        I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFFFF0000U);
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    texture_mesh.vertex_uvs = 0;
    assert(i915_gpu_3d_draw_mesh_textured(&renderer, &texture_mesh,
        &model, &view, 8, 2) == I915_GPU_3D_ERR_PARAM);
    texture_mesh.vertex_uvs = texture_uvs;
    texture_uvs[2].u = 65537U;
    assert(i915_gpu_3d_draw_mesh_textured(&renderer, &texture_mesh,
        &model, &view, 8, 2) == I915_GPU_3D_ERR_RANGE);
    for (index = 0; index < 256; index++)
        assert(color[index] == 0xFF101010U && depth[index] == 0);
    texture_uvs[2].u = 32768U;
    texture.stride_pixels = 1U;
    assert(i915_gpu_3d_draw_mesh_textured(&renderer, &texture_mesh,
        &model, &view, 8, 2) == I915_GPU_3D_ERR_PARAM);
    texture.stride_pixels = 2U;
    texture.filter = (enum i915_gpu_3d_texture_filter)2;
    assert(i915_gpu_3d_draw_mesh_textured(&renderer, &texture_mesh,
        &model, &view, 8, 2) == I915_GPU_3D_ERR_PARAM);
    texture.filter = I915_GPU_3D_TEXTURE_NEAREST;
    texture.address_mode = (enum i915_gpu_3d_texture_address_mode)2;
    assert(i915_gpu_3d_draw_mesh_textured(&renderer, &texture_mesh,
        &model, &view, 8, 2) == I915_GPU_3D_ERR_PARAM);
    texture.address_mode = I915_GPU_3D_TEXTURE_ADDRESS_CLAMP;
    texture.format = (enum i915_gpu_3d_texture_format)2;
    assert(i915_gpu_3d_draw_mesh_textured(&renderer, &texture_mesh,
        &model, &view, 8, 2) == I915_GPU_3D_ERR_PARAM);
    texture.format = I915_GPU_3D_TEXTURE_XRGB8888;
    lit_normals[1].x = lit_normals[1].y = lit_normals[1].z = 0;
    assert(i915_gpu_3d_draw_mesh_lit(&renderer, &lit_mesh, &model, &view,
        &light, 8, 2, 0xFFFFFFFFU) == I915_GPU_3D_ERR_RANGE);
    for (index = 0; index < 256; index++)
        assert(color[index] == 0xFF101010U && depth[index] == 0);
    lit_normals[1].z = 32767;
    model.m[0][0] = 2 * 65536;
    light.ambient = 0;
    light.diffuse = 255;
    assert(i915_gpu_3d_draw_mesh_lit(&renderer, &slanted_mesh, &model, &view,
        &light, 8, 2, 0xFFFFFFFFU) == I915_GPU_3D_OK);
    assert((color[8 * 16 + 4] & 0xFFU) >= 220U &&
        (color[8 * 16 + 4] & 0xFFU) <= 235U);
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    slanted_normal.x = slanted_normal.y = slanted_normal.z = 0;
    assert(i915_gpu_3d_draw_mesh_lit(&renderer, &slanted_mesh, &model, &view,
        &light, 8, 2, 0xFFFFFFFFU) == I915_GPU_3D_ERR_RANGE);
    for (index = 0; index < 256; index++)
        assert(color[index] == 0xFF101010U && depth[index] == 0);
    slanted_normal.z = -32767;
    light.ambient = 200;
    light.diffuse = 100;
    assert(i915_gpu_3d_draw_mesh_lit(&renderer, &slanted_mesh, &model, &view,
        &light, 8, 2, 0xFFFFFFFFU) == I915_GPU_3D_ERR_PARAM);
    light.ambient = 0;
    light.diffuse = 255;
    model.m[0][0] = 0;
    assert(i915_gpu_3d_draw_mesh_lit(&renderer, &slanted_mesh, &model, &view,
        &light, 8, 2, 0xFFFFFFFFU) == I915_GPU_3D_ERR_RANGE);
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    for (index = 0; index < 256; index++)
        assert(depth[index] == 0 && color[index] == 0xFF101010U);
    assert(i915_gpu_3d_set_fog(&renderer, &fog) == I915_GPU_3D_OK);
    fog.start_distance = fog.end_distance;
    assert(i915_gpu_3d_set_fog(&renderer, &fog) == I915_GPU_3D_ERR_PARAM);
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_triangle(&renderer, &far_a, &far_b, &far_c,
        8, 2, 0xFFFF0000U) == I915_GPU_3D_OK);
    assert(((color[8 * 16 + 8] >> 16) & 0xFFU) >= 126U &&
        ((color[8 * 16 + 8] >> 16) & 0xFFU) <= 128U &&
        (color[8 * 16 + 8] & 0xFFU) >= 126U &&
        (color[8 * 16 + 8] & 0xFFU) <= 128U);
    assert(i915_gpu_3d_set_fog(&renderer, NULL) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_triangle(&renderer, &far_a, &far_b, &far_c,
        8, 2, 0xFFFF0000U) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFFFF0000U);
    fog.start_distance = 1U;
    fog.end_distance = 0x7FFFFFFFU;
    assert(i915_gpu_3d_set_fog(&renderer, &fog) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_triangle(&renderer, &far_a, &far_b, &far_c,
        8, 2, 0xFFFF0000U) == I915_GPU_3D_OK);
    assert(((color[8 * 16 + 8] >> 16) & 0xFFU) >= 253U &&
        (color[8 * 16 + 8] & 0xFFU) == 0U);
    assert(i915_gpu_3d_set_fog(&renderer, NULL) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_triangle(&renderer, &near_a, &near_b, &near_c,
        8, 2, 0xFF00FF00U) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFF00FF00U);
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_set_cull_mode(&renderer,
        I915_GPU_3D_CULL_FRONT) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_triangle(&renderer, &far_a, &far_b, &far_c,
        8, 2, 0xFFFF0000U) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFF101010U && depth[8 * 16 + 8] == 0U);
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_triangle(&renderer, &far_c, &far_b, &far_a,
        8, 2, 0xFF0000FFU) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFF0000FFU);
    assert(i915_gpu_3d_set_cull_mode(&renderer,
        I915_GPU_3D_CULL_NONE) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_triangle(&renderer, &far_c, &far_b, &far_a,
        8, 2, 0xFF0000FFU) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFF0000FFU);
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_set_cull_mode(&renderer,
        I915_GPU_3D_CULL_BACK) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_triangle(&renderer, &far_a, &far_b, &far_c,
        8, 2, 0xFFFF0000U) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFFFF0000U);
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_triangle(&renderer, &far_c, &far_b, &far_a,
        8, 2, 0xFF0000FFU) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFF101010U && depth[8 * 16 + 8] == 0U);
    assert(i915_gpu_3d_set_cull_mode(&renderer,
        I915_GPU_3D_CULL_NONE) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_triangle(&renderer, &near_a, &near_b, &near_c,
        8, 2, 0xFF00FF00U) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFF00FF00U);
    assert(i915_gpu_3d_draw_line(&renderer, &far_line_a, &far_line_b,
        8, 2, 0xFF0000FFU) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFF00FF00U);
    assert(i915_gpu_3d_draw_line(&renderer, &near_line_a, &near_line_b,
        8, 2, 0xFFFFFFFFU) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFFFFFFFFU);
    assert(i915_gpu_3d_set_blend_mode(&renderer,
        I915_GPU_3D_BLEND_ALPHA) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_clear(&renderer, 0xFF0000FFU) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_line(&renderer, &near_line_a, &near_line_b,
        8, 2, 0x80FF0000U) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFF80007FU);
    assert(depth[8 * 16 + 8] == 0U);
    assert(i915_gpu_3d_draw_line(&renderer, &near_line_a, &near_line_b,
        8, 2, 0x00FFFFFFU) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFF80007FU);
    depth[8 * 16 + 8] = 0xFFFFFFFFU;
    assert(i915_gpu_3d_draw_line(&renderer, &near_line_a, &near_line_b,
        8, 2, 0xFFFF0000U) == I915_GPU_3D_OK);
    assert(color[8 * 16 + 8] == 0xFF80007FU);
    assert(i915_gpu_3d_set_blend_mode(&renderer,
        I915_GPU_3D_BLEND_NONE) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_triangle(&renderer, &clipped_a, &clipped_b,
        &clipped_c, 8, 2, 0xFFFFFF00U) == I915_GPU_3D_OK);
    for (index = 0; index < 256; index++)
        if (color[index] == 0xFFFFFF00U)
            covered++;
    assert(covered > 0);
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_triangle(&renderer, &outside_a, &outside_b,
        &outside_c, 8, 2, 0xFFFFFFFFU) == I915_GPU_3D_OK);
    for (index = 0; index < 256; index++)
        assert(color[index] == 0xFF101010U && depth[index] == 0);
    assert(i915_gpu_3d_draw_triangle(&renderer, &degenerate_a,
        &degenerate_b, &degenerate_c, 8, 2, 0xFFFFFFFFU) ==
        I915_GPU_3D_OK);
    assert(i915_gpu_3d_clear(&renderer, 0xFF101010U) == I915_GPU_3D_OK);
    assert(i915_gpu_3d_draw_triangle(&renderer, &huge_a, &huge_b, &huge_c,
        8, 2, 0xFF00FFFFU) == I915_GPU_3D_OK);
    covered = 0;
    for (index = 0; index < 256; index++)
        if (color[index] == 0xFF00FFFFU)
            covered++;
    assert(covered > 0);
    assert(color_storage[0] == 0x12345678U &&
        color_storage[257] == 0x12345678U);
    assert(depth_storage[0] == 0x87654321U &&
        depth_storage[257] == 0x87654321U);
    assert(i915_gpu_3d_draw_triangle(&renderer, &far_a, &far_b, &far_c,
        0, 2, 0xFFFFFFFFU) == I915_GPU_3D_ERR_PARAM);
    assert(i915_gpu_3d_draw_line(&renderer, &far_line_a, &far_line_b,
        0, 2, 0xFFFFFFFFU) == I915_GPU_3D_ERR_PARAM);
    assert(i915_gpu_3d_draw_triangle(&renderer, &far_a, &far_b, &far_c,
        8, 0, 0xFFFFFFFFU) == I915_GPU_3D_ERR_PARAM);
    assert(i915_gpu_3d_draw_triangle(&renderer, &far_a, &far_b, &far_c,
        8, 0x40000001U, 0xFFFFFFFFU) == I915_GPU_3D_ERR_PARAM);
    renderer.width = 0;
    assert(i915_gpu_3d_clear(&renderer, 0) == I915_GPU_3D_ERR_STATE);
    assert(i915_gpu_3d_draw_triangle(&renderer, &far_a, &far_b, &far_c,
        8, 2, 0xFFFFFFFFU) == I915_GPU_3D_ERR_STATE);
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-3d-test-") as tmp:
            binary = Path(tmp) / "renderer-test"
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), "-x", "c", "-", "-o", str(binary)],
                input=program, text=True, check=True,
            )
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
