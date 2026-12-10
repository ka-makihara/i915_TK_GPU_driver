/*
 * CPU-rasterized, flat-shaded rotating cube using the reusable 3D renderer.
 */
#include <stdint.h>
#include <stdlib.h>

#include "i915_gpu_3d.h"
#include "i915_gpu_lib.h"

#define GPU_CUBE_Q12 4096
#define GPU_CUBE_Q15 32768
#define GPU_CUBE_CAMERA (5 * GPU_CUBE_Q12)

enum gpu_cube_light_mode {
    GPU_CUBE_LIGHT_NORMAL = 0,
    GPU_CUBE_LIGHT_REVERSED,
    GPU_CUBE_LIGHT_AMBIENT_ONLY,
    GPU_CUBE_TEXTURED,
    GPU_CUBE_FOGGED,
    GPU_CUBE_ORTHOGRAPHIC,
    GPU_CUBE_FRONT_CULL,
    GPU_CUBE_TINTED_TEXTURE,
    GPU_CUBE_TEXTURE_REPEAT,
    GPU_CUBE_TEXTURE_ALPHA,
    GPU_CUBE_SOLID_ALPHA,
    GPU_CUBE_TEXTURE_ARGB,
    GPU_CUBE_VERTEX_ALPHA,
    GPU_CUBE_LINE_ALPHA
};

struct gpu_cube_face {
    uint8_t vertex[4];
};

static const int16_t gpu_cube_sine_quarter[17] = {
    0, 3212, 6393, 9512, 12539, 15446, 18204, 20787, 23170,
    25329, 27245, 28898, 30273, 31356, 32137, 32609, 32767
};

static const struct i915_gpu_3d_vertex gpu_cube_model[8] = {
    {-GPU_CUBE_Q12, -GPU_CUBE_Q12, -GPU_CUBE_Q12},
    { GPU_CUBE_Q12, -GPU_CUBE_Q12, -GPU_CUBE_Q12},
    { GPU_CUBE_Q12,  GPU_CUBE_Q12, -GPU_CUBE_Q12},
    {-GPU_CUBE_Q12,  GPU_CUBE_Q12, -GPU_CUBE_Q12},
    {-GPU_CUBE_Q12, -GPU_CUBE_Q12,  GPU_CUBE_Q12},
    { GPU_CUBE_Q12, -GPU_CUBE_Q12,  GPU_CUBE_Q12},
    { GPU_CUBE_Q12,  GPU_CUBE_Q12,  GPU_CUBE_Q12},
    {-GPU_CUBE_Q12,  GPU_CUBE_Q12,  GPU_CUBE_Q12}
};

static int32_t gpu_cube_sin_sample(uint32_t phase)
{
    uint32_t quadrant = (phase >> 4) & 3U;
    uint32_t offset = phase & 15U;

    switch (quadrant) {
    case 0U:
        return gpu_cube_sine_quarter[offset];
    case 1U:
        return gpu_cube_sine_quarter[16U - offset];
    case 2U:
        return -gpu_cube_sine_quarter[offset];
    default:
        return -gpu_cube_sine_quarter[16U - offset];
    }
}

static int32_t gpu_cube_sin(uint32_t phase)
{
    uint32_t sample = (phase & 255U) >> 2;
    int32_t first = gpu_cube_sin_sample(sample);
    int32_t next = gpu_cube_sin_sample(sample + 1U);

    return first + (next - first) * (int32_t)(phase & 3U) / 4;
}

static int32_t gpu_cube_mul_q15(int32_t value, int32_t factor)
{
    return value * factor / GPU_CUBE_Q15;
}

static struct i915_gpu_3d_vertex gpu_cube_rotate(
    struct i915_gpu_3d_vertex point, uint32_t frame)
{
    int32_t sx = gpu_cube_sin(frame);
    int32_t cx = gpu_cube_sin(frame + 64U);
    int32_t sy = gpu_cube_sin(frame * 3U + 48U);
    int32_t cy = gpu_cube_sin(frame * 3U + 112U);
    int32_t sz = gpu_cube_sin(frame * 2U + 32U);
    int32_t cz = gpu_cube_sin(frame * 2U + 96U);
    struct i915_gpu_3d_vertex rotated;
    int32_t x, y, z;

    y = gpu_cube_mul_q15(point.y, cx) - gpu_cube_mul_q15(point.z, sx);
    z = gpu_cube_mul_q15(point.y, sx) + gpu_cube_mul_q15(point.z, cx);
    x = gpu_cube_mul_q15(point.x, cy) + gpu_cube_mul_q15(z, sy);
    z = -gpu_cube_mul_q15(point.x, sy) + gpu_cube_mul_q15(z, cy);
    rotated.x = gpu_cube_mul_q15(x, cz) - gpu_cube_mul_q15(y, sz);
    rotated.y = gpu_cube_mul_q15(x, sz) + gpu_cube_mul_q15(y, cz);
    rotated.z = z;
    return rotated;
}

static void gpu_cube_build_matrices(
    uint32_t frame, struct i915_gpu_3d_matrix *model,
    struct i915_gpu_3d_matrix *view)
{
    struct i915_gpu_3d_vertex basis[3];
    uint32_t column;

    basis[0] = gpu_cube_rotate(
        (struct i915_gpu_3d_vertex){GPU_CUBE_Q12, 0, 0}, frame);
    basis[1] = gpu_cube_rotate(
        (struct i915_gpu_3d_vertex){0, GPU_CUBE_Q12, 0}, frame);
    basis[2] = gpu_cube_rotate(
        (struct i915_gpu_3d_vertex){0, 0, GPU_CUBE_Q12}, frame);
    i915_gpu_3d_matrix_identity(model);
    for (column = 0U; column < 3U; column++) {
        model->m[0][column] = basis[column].x * 16;
        model->m[1][column] = basis[column].y * 16;
        model->m[2][column] = basis[column].z * 16;
    }
    i915_gpu_3d_matrix_identity(view);
    view->m[2][2] = -65536;
    view->m[2][3] = GPU_CUBE_CAMERA * 65536;
}

static int gpu_cube_render_frame(uint32_t frame,
                                 struct i915_gpu_3d_context *renderer,
                                 uint32_t focal_length, int clear_background,
                                 enum gpu_cube_light_mode light_mode)
{
    static const struct gpu_cube_face faces[6] = {
        {{4U, 5U, 6U, 7U}},
        {{0U, 3U, 2U, 1U}},
        {{0U, 4U, 7U, 3U}},
        {{1U, 2U, 6U, 5U}},
        {{0U, 1U, 5U, 4U}},
        {{3U, 7U, 6U, 2U}}
    };
    static const uint32_t indices[36] = {
        4U, 5U, 6U, 4U, 6U, 7U,
        0U, 3U, 2U, 0U, 2U, 1U,
        0U, 4U, 7U, 0U, 7U, 3U,
        1U, 2U, 6U, 1U, 6U, 5U,
        0U, 1U, 5U, 0U, 5U, 4U,
        3U, 7U, 6U, 3U, 6U, 2U
    };
    static const uint32_t triangle_tints[12] = {
        0xFFFFA0A0U, 0xFFFFA0A0U, 0xFFA0FFA0U, 0xFFA0FFA0U,
        0xFFA0A0FFU, 0xFFA0A0FFU, 0xFFFFFFA0U, 0xFFFFFFA0U,
        0xFFFFA0FFU, 0xFFFFA0FFU, 0xFFA0FFFFU, 0xFFA0FFFFU
    };
    static const uint32_t translucent_tints[12] = {
        0x80FFA0A0U, 0x80FFA0A0U, 0x80A0FFA0U, 0x80A0FFA0U,
        0x80A0A0FFU, 0x80A0A0FFU, 0x80FFFFA0U, 0x80FFFFA0U,
        0x80FFA0FFU, 0x80FFA0FFU, 0x80A0FFFFU, 0x80A0FFFFU
    };
    static const uint32_t texture_pixels[16] = {
        0xFF20B8E8U, 0xFFE8B820U, 0xFF20B8E8U, 0xFFE8B820U,
        0xFFE8B820U, 0xFF20B8E8U, 0xFFE8B820U, 0xFF20B8E8U,
        0xFF20B8E8U, 0xFFE8B820U, 0xFF20B8E8U, 0xFFE8B820U,
        0xFFE8B820U, 0xFF20B8E8U, 0xFFE8B820U, 0xFF20B8E8U
    };
    static const uint32_t argb_texture_pixels[4] = {
        0x00FFFFFFU, 0xFFFFFFFFU, 0x8000FF40U, 0xFFFF8040U
    };
    struct i915_gpu_3d_matrix model, view;
    struct i915_gpu_3d_mesh mesh;
    struct i915_gpu_3d_light light = {{-16384, 19660, -24576}, 45U, 210U};
    struct i915_gpu_3d_spot_light spot_light = {
        {0, 0, 3 * GPU_CUBE_Q12}, {0, 0, 32767},
        8U * GPU_CUBE_Q12, 210U, 30000U, 20000U
    };
    uint32_t vertex_colors[8];
    struct i915_gpu_3d_vertex vertex_normals[8];
    struct i915_gpu_3d_uv vertex_uvs[8];
    struct i915_gpu_3d_texture texture = {
        texture_pixels, 4U, 4U, 4U, I915_GPU_3D_TEXTURE_BILINEAR,
        I915_GPU_3D_TEXTURE_ADDRESS_CLAMP, I915_GPU_3D_TEXTURE_XRGB8888
    };
    struct i915_gpu_3d_fog fog = {
        4U * GPU_CUBE_Q12, 8U * GPU_CUBE_Q12, 0xFF0B1224U
    };
    uint32_t background = I915_GPU_RGB(0x0B, 0x12, 0x24);
    const char *phase_status;
    uint32_t index;
    int result;

    if (light_mode == GPU_CUBE_TEXTURE_ALPHA)
        background = I915_GPU_RGB(0x20, 0x48, 0x30);
    else if (light_mode == GPU_CUBE_SOLID_ALPHA)
        background = I915_GPU_RGB(0x10, 0x20, 0x38);
    else if (light_mode == GPU_CUBE_TEXTURE_ARGB)
        background = I915_GPU_RGB(0x10, 0x18, 0x30);
    else if (light_mode == GPU_CUBE_VERTEX_ALPHA)
        background = I915_GPU_RGB(0x20, 0x18, 0x38);
    else if (light_mode == GPU_CUBE_LINE_ALPHA)
        background = I915_GPU_RGB(0x18, 0x30, 0x40);
    if (light_mode == GPU_CUBE_LIGHT_REVERSED) {
        light.direction.x = -light.direction.x;
        light.direction.y = -light.direction.y;
        light.direction.z = -light.direction.z;
        spot_light.position.z = GPU_CUBE_CAMERA - spot_light.position.z;
        spot_light.direction.z = -spot_light.direction.z;
    } else if (light_mode == GPU_CUBE_LIGHT_AMBIENT_ONLY) {
        light.ambient = 255U;
        light.diffuse = 0U;
    }

    gpu_cube_build_matrices(frame, &model, &view);
    mesh.vertices = gpu_cube_model;
    mesh.vertex_count = 8U;
    mesh.indices = indices;
    mesh.triangle_count = 12U;
    mesh.triangle_colors = light_mode == GPU_CUBE_TINTED_TEXTURE ?
        triangle_tints :
        (light_mode == GPU_CUBE_TEXTURE_ALPHA ? translucent_tints : NULL);
    mesh.triangle_normals = NULL;
    mesh.vertex_colors = vertex_colors;
    mesh.vertex_normals = vertex_normals;
    mesh.vertex_uvs = light_mode >= GPU_CUBE_TEXTURED ? vertex_uvs : NULL;
    mesh.texture = light_mode >= GPU_CUBE_TEXTURED ? &texture : NULL;
    texture.address_mode =
        (light_mode == GPU_CUBE_TEXTURE_REPEAT ||
         light_mode == GPU_CUBE_TEXTURE_ALPHA) ?
        I915_GPU_3D_TEXTURE_ADDRESS_REPEAT :
        I915_GPU_3D_TEXTURE_ADDRESS_CLAMP;
    for (index = 0U; index < 8U; index++) {
        vertex_colors[index] = 0xFF70C8FFU;
        vertex_normals[index].x = gpu_cube_model[index].x < 0 ?
            -18918 : 18918;
        vertex_normals[index].y = gpu_cube_model[index].y < 0 ?
            -18918 : 18918;
        vertex_normals[index].z = gpu_cube_model[index].z < 0 ?
            -18918 : 18918;
        vertex_uvs[index].u = gpu_cube_model[index].x < 0 ? 0U :
            ((light_mode == GPU_CUBE_TEXTURE_REPEAT ||
              light_mode == GPU_CUBE_TEXTURE_ALPHA) ?
                196608U : 65536U);
        vertex_uvs[index].v = gpu_cube_model[index].y < 0 ? 0U :
            ((light_mode == GPU_CUBE_TEXTURE_REPEAT ||
              light_mode == GPU_CUBE_TEXTURE_ALPHA) ?
                196608U : 65536U);
    }
    result = i915_gpu_3d_clear(renderer, background);
    if (result != I915_GPU_3D_OK)
        return I915_GPU_LIB_ERR_STATE;
    if (light_mode == GPU_CUBE_TEXTURE_ALPHA ||
        light_mode == GPU_CUBE_SOLID_ALPHA ||
        light_mode == GPU_CUBE_TEXTURE_ARGB ||
        light_mode == GPU_CUBE_VERTEX_ALPHA ||
        light_mode == GPU_CUBE_LINE_ALPHA) {
        result = i915_gpu_3d_set_blend_mode(renderer,
                                             I915_GPU_3D_BLEND_ALPHA);
        if (result != I915_GPU_3D_OK)
            return I915_GPU_LIB_ERR_DEVICE;
    }
    if (light_mode == GPU_CUBE_SOLID_ALPHA) {
        static const struct i915_gpu_3d_vertex background_triangle[3] = {
            {-2 * GPU_CUBE_Q12, -2 * GPU_CUBE_Q12, 6 * GPU_CUBE_Q12},
            { 2 * GPU_CUBE_Q12, -2 * GPU_CUBE_Q12, 6 * GPU_CUBE_Q12},
            { 0, 2 * GPU_CUBE_Q12, 6 * GPU_CUBE_Q12}
        };
        static const struct i915_gpu_3d_vertex foreground_triangle[3] = {
            {-GPU_CUBE_Q12, -GPU_CUBE_Q12, 4 * GPU_CUBE_Q12},
            { GPU_CUBE_Q12, -GPU_CUBE_Q12, 4 * GPU_CUBE_Q12},
            {0, GPU_CUBE_Q12, 4 * GPU_CUBE_Q12}
        };

        result = i915_gpu_3d_set_cull_mode(renderer,
                                           I915_GPU_3D_CULL_NONE);
        if (result == I915_GPU_3D_OK)
            result = i915_gpu_3d_draw_triangle(renderer,
                &background_triangle[0], &background_triangle[1],
                &background_triangle[2], focal_length, GPU_CUBE_Q12 / 2,
                0xFF20B8E8U);
        if (result == I915_GPU_3D_OK)
            result = i915_gpu_3d_draw_triangle(renderer,
                &foreground_triangle[0], &foreground_triangle[1],
                &foreground_triangle[2], focal_length, GPU_CUBE_Q12 / 2,
                0x80FF3020U);
        if (result != I915_GPU_3D_OK)
            return I915_GPU_LIB_ERR_DEVICE;
    } else if (light_mode == GPU_CUBE_TEXTURE_ARGB) {
        static const struct i915_gpu_3d_vertex background_triangle[3] = {
            {-2 * GPU_CUBE_Q12, -2 * GPU_CUBE_Q12, 6 * GPU_CUBE_Q12},
            { 2 * GPU_CUBE_Q12, -2 * GPU_CUBE_Q12, 6 * GPU_CUBE_Q12},
            { 0, 2 * GPU_CUBE_Q12, 6 * GPU_CUBE_Q12}
        };
        static const struct i915_gpu_3d_vertex foreground_triangle[3] = {
            {-GPU_CUBE_Q12, -GPU_CUBE_Q12, 4 * GPU_CUBE_Q12},
            { GPU_CUBE_Q12, -GPU_CUBE_Q12, 4 * GPU_CUBE_Q12},
            {0, GPU_CUBE_Q12, 4 * GPU_CUBE_Q12}
        };
        static const uint32_t triangle_indices[3] = {0U, 1U, 2U};
        static const struct i915_gpu_3d_uv triangle_uvs[3] = {
            {0U, 0U}, {65536U, 0U}, {32768U, 65536U}
        };
        struct i915_gpu_3d_matrix identity;

        result = i915_gpu_3d_set_cull_mode(renderer,
                                           I915_GPU_3D_CULL_NONE);
        if (result == I915_GPU_3D_OK)
            result = i915_gpu_3d_draw_triangle(renderer,
                &background_triangle[0], &background_triangle[1],
                &background_triangle[2], focal_length, GPU_CUBE_Q12 / 2,
                0xFF204060U);
        i915_gpu_3d_matrix_identity(&identity);
        mesh.vertices = foreground_triangle;
        mesh.vertex_count = 3U;
        mesh.indices = triangle_indices;
        mesh.triangle_count = 1U;
        mesh.triangle_colors = NULL;
        mesh.vertex_uvs = triangle_uvs;
        texture.pixels = argb_texture_pixels;
        texture.width = 2U;
        texture.height = 2U;
        texture.stride_pixels = 2U;
        texture.filter = I915_GPU_3D_TEXTURE_BILINEAR;
        texture.format = I915_GPU_3D_TEXTURE_ARGB8888;
        mesh.texture = &texture;
        if (result == I915_GPU_3D_OK)
            result = i915_gpu_3d_draw_mesh_textured(renderer, &mesh,
                &identity, &identity, focal_length, GPU_CUBE_Q12 / 2);
        if (result != I915_GPU_3D_OK)
            return I915_GPU_LIB_ERR_DEVICE;
    } else if (light_mode == GPU_CUBE_VERTEX_ALPHA) {
        static const struct i915_gpu_3d_vertex background_triangle[3] = {
            {-2 * GPU_CUBE_Q12, -2 * GPU_CUBE_Q12, 6 * GPU_CUBE_Q12},
            { 2 * GPU_CUBE_Q12, -2 * GPU_CUBE_Q12, 6 * GPU_CUBE_Q12},
            { 0, 2 * GPU_CUBE_Q12, 6 * GPU_CUBE_Q12}
        };
        static const struct i915_gpu_3d_vertex foreground_triangle[3] = {
            {-GPU_CUBE_Q12, -GPU_CUBE_Q12, 4 * GPU_CUBE_Q12},
            { GPU_CUBE_Q12, -GPU_CUBE_Q12, 4 * GPU_CUBE_Q12},
            {0, GPU_CUBE_Q12, 4 * GPU_CUBE_Q12}
        };
        static const uint32_t triangle_indices[3] = {0U, 1U, 2U};
        static const uint32_t vertex_opacities[3] = {
            0x00FFFFFFU, 0x00FFFFFFU, 0xFFFFFFFFU
        };
        struct i915_gpu_3d_matrix identity;

        result = i915_gpu_3d_set_cull_mode(renderer,
                                           I915_GPU_3D_CULL_NONE);
        if (result == I915_GPU_3D_OK)
            result = i915_gpu_3d_draw_triangle(renderer,
                &background_triangle[0], &background_triangle[1],
                &background_triangle[2], focal_length, GPU_CUBE_Q12 / 2,
                0xFF403060U);
        i915_gpu_3d_matrix_identity(&identity);
        mesh.vertices = foreground_triangle;
        mesh.vertex_count = 3U;
        mesh.indices = triangle_indices;
        mesh.triangle_count = 1U;
        mesh.triangle_colors = NULL;
        mesh.vertex_colors = vertex_opacities;
        mesh.vertex_uvs = NULL;
        mesh.texture = NULL;
        if (result == I915_GPU_3D_OK)
            result = i915_gpu_3d_draw_mesh(renderer, &mesh,
                &identity, &identity, focal_length, GPU_CUBE_Q12 / 2,
                0xFFFF5030U);
        if (result != I915_GPU_3D_OK)
            return I915_GPU_LIB_ERR_DEVICE;
    } else if (light_mode == GPU_CUBE_LINE_ALPHA) {
        static const struct i915_gpu_3d_vertex background_triangle[3] = {
            {-2 * GPU_CUBE_Q12, -2 * GPU_CUBE_Q12, 6 * GPU_CUBE_Q12},
            { 2 * GPU_CUBE_Q12, -2 * GPU_CUBE_Q12, 6 * GPU_CUBE_Q12},
            { 0, 2 * GPU_CUBE_Q12, 6 * GPU_CUBE_Q12}
        };
        static const int32_t band_centers[3] = {-1400, 0, 1400};
        static const int32_t line_offsets[5] = {-320, -160, 0, 160, 320};
        static const uint32_t line_colors[3] = {
            0x40FF3020U, 0x80FF3020U, 0xE0FF3020U
        };
        uint32_t band, line;

        result = i915_gpu_3d_set_cull_mode(renderer,
                                           I915_GPU_3D_CULL_NONE);
        if (result == I915_GPU_3D_OK)
            result = i915_gpu_3d_draw_triangle(renderer,
                &background_triangle[0], &background_triangle[1],
                &background_triangle[2], focal_length, GPU_CUBE_Q12 / 2,
                0xFF102080U);
        for (band = 0U; result == I915_GPU_3D_OK && band < 3U; band++) {
            for (line = 0U; line < 5U; line++) {
                struct i915_gpu_3d_vertex line_start = {
                    -2 * GPU_CUBE_Q12,
                    band_centers[band] + line_offsets[line],
                    4 * GPU_CUBE_Q12
                };
                struct i915_gpu_3d_vertex line_end = {
                    2 * GPU_CUBE_Q12,
                    band_centers[band] + line_offsets[line],
                    4 * GPU_CUBE_Q12
                };

                result = i915_gpu_3d_draw_line(renderer, &line_start,
                    &line_end, focal_length, GPU_CUBE_Q12 / 2,
                    line_colors[band]);
                if (result != I915_GPU_3D_OK)
                    break;
            }
        }
        if (result != I915_GPU_3D_OK)
            return I915_GPU_LIB_ERR_DEVICE;
    } else {
        if (light_mode == GPU_CUBE_FOGGED ||
            light_mode == GPU_CUBE_FRONT_CULL ||
            light_mode == GPU_CUBE_TINTED_TEXTURE ||
            light_mode == GPU_CUBE_TEXTURE_REPEAT ||
            light_mode == GPU_CUBE_TEXTURE_ALPHA) {
            result = i915_gpu_3d_set_fog(renderer, &fog);
            if (result != I915_GPU_3D_OK)
                return I915_GPU_LIB_ERR_DEVICE;
        }
        if (light_mode == GPU_CUBE_ORTHOGRAPHIC) {
            result = i915_gpu_3d_set_fog(renderer, &fog);
            if (result == I915_GPU_3D_OK)
                result = i915_gpu_3d_set_projection(renderer,
                    I915_GPU_3D_PROJECTION_ORTHOGRAPHIC,
                    8U * GPU_CUBE_Q12);
            if (result != I915_GPU_3D_OK)
                return I915_GPU_LIB_ERR_DEVICE;
        }
        if (light_mode >= GPU_CUBE_TEXTURED)
            result = i915_gpu_3d_draw_mesh_textured_spot_specular(renderer,
                &mesh, &model, &view, 30U, &spot_light, 80U, 8U,
                focal_length, GPU_CUBE_Q12 / 2);
        else
            result = i915_gpu_3d_draw_mesh_smooth(renderer, &mesh, &model,
                &view, &light, focal_length, GPU_CUBE_Q12 / 2);
        if (result != I915_GPU_3D_OK)
            return I915_GPU_LIB_ERR_DEVICE;
        for (index = 0U; index < 6U; index++) {
            uint32_t corner;

            for (corner = 0U; corner < 4U; corner++) {
                struct i915_gpu_3d_vertex a, b;

                result = i915_gpu_3d_transform_vertex(
                    &gpu_cube_model[faces[index].vertex[corner]], &model,
                    &view, &a);
                if (result != I915_GPU_3D_OK)
                    return I915_GPU_LIB_ERR_DEVICE;
                result = i915_gpu_3d_transform_vertex(
                    &gpu_cube_model[faces[index].vertex[
                        (corner + 1U) & 3U]], &model, &view, &b);
                if (result != I915_GPU_3D_OK)
                    return I915_GPU_LIB_ERR_DEVICE;
                result = i915_gpu_3d_draw_line(renderer, &a, &b,
                    focal_length, GPU_CUBE_Q12 / 2, I915_GPU_COLOR_WHITE);
                if (result != I915_GPU_3D_OK)
                    return I915_GPU_LIB_ERR_DEVICE;
            }
        }
    }

    result = i915_gpu_lib_begin();
    if (result != I915_GPU_LIB_OK)
        return result;
    if (clear_background)
        result = i915_gpu_lib_clear(background);
    if (result == I915_GPU_LIB_OK)
        result = i915_gpu_lib_draw_image(renderer->color_buffer,
            renderer->width * renderer->height *
                (uint32_t)sizeof(*renderer->color_buffer),
            renderer->width * (uint32_t)sizeof(*renderer->color_buffer),
            renderer->width, renderer->height,
            I915_GPU_PIXEL_XRGB8888,
            (int32_t)((i915_gpu_lib_width() - renderer->width) / 2U),
            (int32_t)((i915_gpu_lib_height() - renderer->height) / 2U));
    if (light_mode == GPU_CUBE_LIGHT_REVERSED)
        phase_status = "PHASE 2/13: REVERSED LIGHT";
    else if (light_mode == GPU_CUBE_LIGHT_AMBIENT_ONLY)
        phase_status = "PHASE 3/13: AMBIENT LIGHT ONLY";
    else if (light_mode == GPU_CUBE_TEXTURED)
        phase_status = "PHASE 4/13: SPOTLIGHT";
    else if (light_mode == GPU_CUBE_FOGGED)
        phase_status = "PHASE 4/13: SPOTLIGHT + FOG";
    else if (light_mode == GPU_CUBE_ORTHOGRAPHIC)
        phase_status = "PHASE 5/13: ORTHOGRAPHIC";
    else if (light_mode == GPU_CUBE_FRONT_CULL)
        phase_status = "PHASE 6/13: FRONT-FACE CULL";
    else if (light_mode == GPU_CUBE_TINTED_TEXTURE)
        phase_status = "PHASE 7/13: TEXTURE TINT";
    else if (light_mode == GPU_CUBE_TEXTURE_REPEAT)
        phase_status = "PHASE 8/13: REPEATING TEXTURE";
    else if (light_mode == GPU_CUBE_TEXTURE_ALPHA)
        phase_status = "PHASE 9/13: ALPHA BLENDING";
    else if (light_mode == GPU_CUBE_SOLID_ALPHA)
        phase_status = "PHASE 10/13: SOLID TRIANGLE ALPHA";
    else if (light_mode == GPU_CUBE_TEXTURE_ARGB)
        phase_status = "PHASE 11/13: ARGB TEXTURE ALPHA";
    else if (light_mode == GPU_CUBE_VERTEX_ALPHA)
        phase_status = "PHASE 12/13: VERTEX ALPHA GRADIENT";
    else if (light_mode == GPU_CUBE_LINE_ALPHA)
        phase_status = "PHASE 13/13: LINE ALPHA LEVELS";
    else
        phase_status = "PHASE 1/13: DIRECTIONAL LIGHT";
    if (result == I915_GPU_LIB_OK)
        result = i915_gpu_lib_fill_rect(16, 16,
            i915_gpu_lib_width() - 32U, 48U, I915_GPU_RGB(0x0B, 0x12, 0x24));
    if (result == I915_GPU_LIB_OK)
        result = i915_gpu_lib_draw_text(NULL, 28, 24, phase_status,
                                        I915_GPU_COLOR_WHITE);
    if (result == I915_GPU_LIB_OK)
#if defined(GPU_TEST_CUBE_ENTRY) && GPU_TEST_CUBE_ENTRY
        result = i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_CPU);
#else
        result = i915_gpu_lib_update();
#endif
    i915_gpu_lib_end();
    return result;
}

static int gpu_cube_demo_run(uint32_t frames, uint32_t frame_delay_ms,
                             enum gpu_cube_light_mode light_mode)
{
    uint32_t frame, width, height, target_size, focal_length;
    uint64_t pixel_count;
    uint32_t *pixels, *depth_buffer;
    struct i915_gpu_3d_context renderer;
    int result;

    if (frames == 0U || light_mode > GPU_CUBE_LINE_ALPHA)
        return I915_GPU_LIB_ERR_PARAM;
    if (!i915_gpu_lib_is_ready())
        return I915_GPU_LIB_ERR_STATE;
    width = i915_gpu_lib_width();
    height = i915_gpu_lib_height();
    if (width < 64U || height < 64U)
        return I915_GPU_LIB_ERR_UNSUPPORTED;
    target_size = width < height ? width : height;
    pixel_count = (uint64_t)target_size * target_size;
    if (pixel_count > UINT32_MAX / sizeof(*pixels) ||
        pixel_count > (uint64_t)((size_t)-1 / sizeof(*pixels)))
        return I915_GPU_LIB_ERR_UNSUPPORTED;
    pixels = (uint32_t *)malloc((size_t)pixel_count * sizeof(*pixels));
    depth_buffer = (uint32_t *)malloc(
        (size_t)pixel_count * sizeof(*depth_buffer));
    if (pixels == NULL || depth_buffer == NULL) {
        free(pixels);
        free(depth_buffer);
        return I915_GPU_LIB_ERR_DEVICE;
    }
    result = i915_gpu_3d_init(&renderer, pixels, depth_buffer,
                              target_size, target_size);
    if (result != I915_GPU_3D_OK) {
        free(pixels);
        free(depth_buffer);
        return I915_GPU_LIB_ERR_UNSUPPORTED;
    }
    result = i915_gpu_3d_set_cull_mode(&renderer,
        light_mode == GPU_CUBE_FRONT_CULL ?
            I915_GPU_3D_CULL_FRONT : I915_GPU_3D_CULL_BACK);
    if (result != I915_GPU_3D_OK) {
        free(pixels);
        free(depth_buffer);
        return I915_GPU_LIB_ERR_DEVICE;
    }
    focal_length = target_size * 3U / 4U;
    for (frame = 0U; frame < frames; frame++) {
        result = gpu_cube_render_frame(frame, &renderer, focal_length,
                                       frame == 0U, light_mode);
        if (result != I915_GPU_LIB_OK)
            break;
        if (frame_delay_ms != 0U && frame + 1U < frames &&
            tk_dly_tsk(frame_delay_ms) != 0) {
            result = I915_GPU_LIB_ERR_STATE;
            break;
        }
    }
    free(pixels);
    free(depth_buffer);
    if (result != I915_GPU_LIB_OK)
        return result;

    result = i915_gpu_lib_begin();
    if (result != I915_GPU_LIB_OK)
        return result;
    result = i915_gpu_lib_clear(I915_GPU_COLOR_BLACK);
    if (result == I915_GPU_LIB_OK)
        result = i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_CPU);
    i915_gpu_lib_end();
    return result;
}

int i915_gpu_cube_demo_run(uint32_t frames, uint32_t frame_delay_ms)
{
    return gpu_cube_demo_run(frames, frame_delay_ms, GPU_CUBE_LIGHT_NORMAL);
}

int i915_gpu_cube_demo_run_lighting_mode(uint32_t frames,
                                         uint32_t frame_delay_ms,
                                         uint32_t light_mode)
{
    if (light_mode > (uint32_t)GPU_CUBE_LIGHT_AMBIENT_ONLY)
        return I915_GPU_LIB_ERR_PARAM;
    return gpu_cube_demo_run(frames, frame_delay_ms,
                             (enum gpu_cube_light_mode)light_mode);
}

int i915_gpu_cube_demo_run_textured(uint32_t frames,
                                    uint32_t frame_delay_ms)
{
    return gpu_cube_demo_run(frames, frame_delay_ms, GPU_CUBE_TEXTURED);
}

int i915_gpu_cube_demo_run_fogged(uint32_t frames,
                                  uint32_t frame_delay_ms)
{
    return gpu_cube_demo_run(frames, frame_delay_ms, GPU_CUBE_FOGGED);
}

int i915_gpu_cube_demo_run_orthographic(uint32_t frames,
                                        uint32_t frame_delay_ms)
{
    return gpu_cube_demo_run(frames, frame_delay_ms, GPU_CUBE_ORTHOGRAPHIC);
}

int i915_gpu_cube_demo_run_front_cull(uint32_t frames,
                                      uint32_t frame_delay_ms)
{
    return gpu_cube_demo_run(frames, frame_delay_ms, GPU_CUBE_FRONT_CULL);
}

int i915_gpu_cube_demo_run_tinted_texture(uint32_t frames,
                                          uint32_t frame_delay_ms)
{
    return gpu_cube_demo_run(frames, frame_delay_ms,
                             GPU_CUBE_TINTED_TEXTURE);
}

int i915_gpu_cube_demo_run_texture_repeat(uint32_t frames,
                                          uint32_t frame_delay_ms)
{
    return gpu_cube_demo_run(frames, frame_delay_ms,
                             GPU_CUBE_TEXTURE_REPEAT);
}

int i915_gpu_cube_demo_run_texture_alpha(uint32_t frames,
                                         uint32_t frame_delay_ms)
{
    return gpu_cube_demo_run(frames, frame_delay_ms,
                             GPU_CUBE_TEXTURE_ALPHA);
}

int i915_gpu_cube_demo_run_solid_alpha(uint32_t frames,
                                       uint32_t frame_delay_ms)
{
    return gpu_cube_demo_run(frames, frame_delay_ms,
                             GPU_CUBE_SOLID_ALPHA);
}

int i915_gpu_cube_demo_run_argb_texture_alpha(uint32_t frames,
                                              uint32_t frame_delay_ms)
{
    return gpu_cube_demo_run(frames, frame_delay_ms,
                             GPU_CUBE_TEXTURE_ARGB);
}

int i915_gpu_cube_demo_run_vertex_alpha(uint32_t frames,
                                        uint32_t frame_delay_ms)
{
    return gpu_cube_demo_run(frames, frame_delay_ms,
                             GPU_CUBE_VERTEX_ALPHA);
}

int i915_gpu_cube_demo_run_line_alpha(uint32_t frames,
                                      uint32_t frame_delay_ms)
{
    return gpu_cube_demo_run(frames, frame_delay_ms, GPU_CUBE_LINE_ALPHA);
}
