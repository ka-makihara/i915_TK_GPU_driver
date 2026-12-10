#include <limits.h>
#include <stddef.h>
#include <stdint.h>

#include "i915_gpu_3d.h"

#define GPU_3D_DEPTH_SCALE (1U << 30)
#define GPU_3D_MATRIX_SCALE 65536
#define GPU_3D_NORMAL_SCALE 32767
#define GPU_3D_UV_SCALE 65536U
#define GPU_3D_MAX_LIGHT_MATRIX_COEFFICIENT (1 << 20)
#define GPU_3D_MAX_POLYGON_VERTICES 12U
#define GPU_3D_MAX_DIMENSION 32768U

struct gpu_3d_projected_vertex {
    int32_t x;
    int32_t y;
    uint32_t inverse_depth;
    uint32_t color;
    uint32_t specular;
    struct i915_gpu_3d_uv uv;
};

static int gpu_3d_context_valid(const struct i915_gpu_3d_context *context)
{
    uint64_t pixel_count;

    if (context == NULL || context->color_buffer == NULL ||
        context->depth_buffer == NULL || context->width == 0U ||
        context->height == 0U || context->width > GPU_3D_MAX_DIMENSION ||
        context->height > GPU_3D_MAX_DIMENSION)
        return 0;
    pixel_count = (uint64_t)context->width * context->height;
    return pixel_count <= UINT32_MAX / sizeof(uint32_t);
}

int i915_gpu_3d_init(struct i915_gpu_3d_context *context,
                     uint32_t *color_buffer, uint32_t *depth_buffer,
                     uint32_t width, uint32_t height)
{
    uint64_t pixel_count;

    if (context == NULL || color_buffer == NULL || depth_buffer == NULL ||
        color_buffer == depth_buffer ||
        width == 0U || height == 0U)
        return I915_GPU_3D_ERR_PARAM;
    if (width > GPU_3D_MAX_DIMENSION || height > GPU_3D_MAX_DIMENSION)
        return I915_GPU_3D_ERR_RANGE;
    pixel_count = (uint64_t)width * height;
    if (pixel_count > UINT32_MAX / sizeof(uint32_t))
        return I915_GPU_3D_ERR_RANGE;
    context->color_buffer = color_buffer;
    context->depth_buffer = depth_buffer;
    context->width = width;
    context->height = height;
    context->fog.start_distance = 0U;
    context->fog.end_distance = 0U;
    context->fog.color = 0U;
    context->fog_enabled = 0;
    context->cull_mode = I915_GPU_3D_CULL_NONE;
    context->projection = I915_GPU_3D_PROJECTION_PERSPECTIVE;
    context->blend_mode = I915_GPU_3D_BLEND_NONE;
    context->orthographic_vertical_span = 0U;
    return I915_GPU_3D_OK;
}

int i915_gpu_3d_clear(struct i915_gpu_3d_context *context,
                      uint32_t color)
{
    uint32_t pixel_count, index;

    if (context == NULL)
        return I915_GPU_3D_ERR_PARAM;
    if (!gpu_3d_context_valid(context))
        return I915_GPU_3D_ERR_STATE;
    pixel_count = context->width * context->height;
    for (index = 0U; index < pixel_count; index++) {
        context->color_buffer[index] = color;
        context->depth_buffer[index] = 0U;
    }
    return I915_GPU_3D_OK;
}

int i915_gpu_3d_set_fog(struct i915_gpu_3d_context *context,
                        const struct i915_gpu_3d_fog *fog)
{
    if (context == NULL)
        return I915_GPU_3D_ERR_PARAM;
    if (!gpu_3d_context_valid(context))
        return I915_GPU_3D_ERR_STATE;
    if (fog == NULL) {
        context->fog_enabled = 0;
        return I915_GPU_3D_OK;
    }
    if (fog->start_distance >= fog->end_distance ||
        fog->end_distance > (uint32_t)INT32_MAX)
        return I915_GPU_3D_ERR_PARAM;
    context->fog = *fog;
    context->fog_enabled = 1;
    return I915_GPU_3D_OK;
}

int i915_gpu_3d_set_blend_mode(struct i915_gpu_3d_context *context,
                               enum i915_gpu_3d_blend_mode mode)
{
    if (context == NULL ||
        (mode != I915_GPU_3D_BLEND_NONE &&
         mode != I915_GPU_3D_BLEND_ALPHA))
        return I915_GPU_3D_ERR_PARAM;
    if (!gpu_3d_context_valid(context))
        return I915_GPU_3D_ERR_STATE;
    context->blend_mode = mode;
    return I915_GPU_3D_OK;
}

int i915_gpu_3d_set_cull_mode(struct i915_gpu_3d_context *context,
                              enum i915_gpu_3d_cull_mode mode)
{
    if (context == NULL ||
        (mode != I915_GPU_3D_CULL_NONE &&
         mode != I915_GPU_3D_CULL_BACK &&
         mode != I915_GPU_3D_CULL_FRONT))
        return I915_GPU_3D_ERR_PARAM;
    if (!gpu_3d_context_valid(context))
        return I915_GPU_3D_ERR_STATE;
    context->cull_mode = mode;
    return I915_GPU_3D_OK;
}

int i915_gpu_3d_set_projection(struct i915_gpu_3d_context *context,
                               enum i915_gpu_3d_projection projection,
                               uint32_t orthographic_vertical_span)
{
    if (context == NULL ||
        (projection != I915_GPU_3D_PROJECTION_PERSPECTIVE &&
         projection != I915_GPU_3D_PROJECTION_ORTHOGRAPHIC) ||
        (projection == I915_GPU_3D_PROJECTION_PERSPECTIVE &&
         orthographic_vertical_span != 0U) ||
        (projection == I915_GPU_3D_PROJECTION_ORTHOGRAPHIC &&
         (orthographic_vertical_span == 0U ||
          orthographic_vertical_span > (uint32_t)INT32_MAX)))
        return I915_GPU_3D_ERR_PARAM;
    if (!gpu_3d_context_valid(context))
        return I915_GPU_3D_ERR_STATE;
    context->projection = projection;
    context->orthographic_vertical_span = orthographic_vertical_span;
    return I915_GPU_3D_OK;
}

void i915_gpu_3d_matrix_identity(struct i915_gpu_3d_matrix *matrix)
{
    uint32_t row;

    if (matrix == NULL)
        return;
    for (row = 0U; row < 3U; row++) {
        uint32_t column;

        for (column = 0U; column < 4U; column++)
            matrix->m[row][column] =
                row == column ? GPU_3D_MATRIX_SCALE : 0;
    }
}

static int gpu_3d_add_i64(int64_t *value, int64_t addend)
{
    if ((addend > 0 && *value > INT64_MAX - addend) ||
        (addend < 0 && *value < INT64_MIN - addend))
        return I915_GPU_3D_ERR_RANGE;
    *value += addend;
    return I915_GPU_3D_OK;
}

int i915_gpu_3d_matrix_multiply(
    const struct i915_gpu_3d_matrix *left,
    const struct i915_gpu_3d_matrix *right,
    struct i915_gpu_3d_matrix *output)
{
    struct i915_gpu_3d_matrix left_copy, right_copy, result;
    uint32_t row, column;

    if (left == NULL || right == NULL || output == NULL)
        return I915_GPU_3D_ERR_PARAM;
    left_copy = *left;
    right_copy = *right;
    for (row = 0U; row < 3U; row++) {
        for (column = 0U; column < 4U; column++) {
            int64_t value = 0;
            uint32_t inner, limit = column == 3U ? 4U : 3U;

            for (inner = 0U; inner < limit; inner++) {
                int32_t left_value = left_copy.m[row][inner];
                int32_t right_value = column == 3U && inner == 3U ?
                    GPU_3D_MATRIX_SCALE :
                    right_copy.m[inner][column];
                int64_t product = (int64_t)left_value * right_value;

                if (gpu_3d_add_i64(&value, product) != I915_GPU_3D_OK)
                    return I915_GPU_3D_ERR_RANGE;
            }
            value /= GPU_3D_MATRIX_SCALE;
            if (value > INT32_MAX || value < INT32_MIN)
                return I915_GPU_3D_ERR_RANGE;
            result.m[row][column] = (int32_t)value;
        }
    }
    *output = result;
    return I915_GPU_3D_OK;
}

static int gpu_3d_transform_point(
    const struct i915_gpu_3d_vertex *input,
    const struct i915_gpu_3d_matrix *matrix,
    struct i915_gpu_3d_vertex *output)
{
    int32_t input_component[3];
    int32_t *output_component[3];
    uint32_t row;

    input_component[0] = input->x;
    input_component[1] = input->y;
    input_component[2] = input->z;
    output_component[0] = &output->x;
    output_component[1] = &output->y;
    output_component[2] = &output->z;
    for (row = 0U; row < 3U; row++) {
        int64_t value = matrix->m[row][3];
        uint32_t column;

        for (column = 0U; column < 3U; column++) {
            int64_t product = (int64_t)matrix->m[row][column] *
                input_component[column];

            if ((product > 0 && value > INT64_MAX - product) ||
                (product < 0 && value < INT64_MIN - product))
                return I915_GPU_3D_ERR_RANGE;
            value += product;
        }
        value /= GPU_3D_MATRIX_SCALE;
        if (value > INT32_MAX || value < INT32_MIN)
            return I915_GPU_3D_ERR_RANGE;
        *output_component[row] = (int32_t)value;
    }
    return I915_GPU_3D_OK;
}

int i915_gpu_3d_transform_vertex(
    const struct i915_gpu_3d_vertex *vertex,
    const struct i915_gpu_3d_matrix *model,
    const struct i915_gpu_3d_matrix *view,
    struct i915_gpu_3d_vertex *camera_vertex)
{
    struct i915_gpu_3d_vertex world_vertex;
    int result;

    if (vertex == NULL || model == NULL || view == NULL ||
        camera_vertex == NULL)
        return I915_GPU_3D_ERR_PARAM;
    result = gpu_3d_transform_point(vertex, model, &world_vertex);
    if (result != I915_GPU_3D_OK)
        return result;
    return gpu_3d_transform_point(&world_vertex, view, camera_vertex);
}

static int32_t gpu_3d_clamp_i32(int64_t value)
{
    if (value > INT32_MAX)
        return INT32_MAX;
    if (value < INT32_MIN)
        return INT32_MIN;
    return (int32_t)value;
}

static struct i915_gpu_3d_vertex gpu_3d_near_intersection(
    const struct i915_gpu_3d_vertex *a,
    const struct i915_gpu_3d_vertex *b, uint32_t near_z)
{
    struct i915_gpu_3d_vertex result;
    int64_t z_delta = (int64_t)b->z - a->z;
    int64_t t_q30 = ((int64_t)near_z - a->z) *
        (int64_t)GPU_3D_DEPTH_SCALE / z_delta;

    result.x = gpu_3d_clamp_i32((int64_t)a->x +
        ((int64_t)(b->x - (int64_t)a->x) * t_q30) /
            (int64_t)GPU_3D_DEPTH_SCALE);
    result.y = gpu_3d_clamp_i32((int64_t)a->y +
        ((int64_t)(b->y - (int64_t)a->y) * t_q30) /
            (int64_t)GPU_3D_DEPTH_SCALE);
    result.z = (int32_t)near_z;
    return result;
}

static int gpu_3d_project_vertex(
    const struct i915_gpu_3d_context *context,
    const struct i915_gpu_3d_vertex *vertex, uint32_t focal_length_px,
    struct gpu_3d_projected_vertex *projected)
{
    int64_t screen_x, screen_y;

    if (vertex->z <= 0)
        return I915_GPU_3D_ERR_RANGE;
    if (context->projection == I915_GPU_3D_PROJECTION_ORTHOGRAPHIC) {
        screen_x = (int64_t)(context->width / 2U) +
            (int64_t)vertex->x * context->height /
                context->orthographic_vertical_span;
        screen_y = (int64_t)(context->height / 2U) -
            (int64_t)vertex->y * context->height /
                context->orthographic_vertical_span;
    } else {
        screen_x = (int64_t)(context->width / 2U) +
            (int64_t)vertex->x * focal_length_px / vertex->z;
        screen_y = (int64_t)(context->height / 2U) -
            (int64_t)vertex->y * focal_length_px / vertex->z;
    }
    projected->x = gpu_3d_clamp_i32(screen_x);
    projected->y = gpu_3d_clamp_i32(screen_y);
    projected->inverse_depth = GPU_3D_DEPTH_SCALE / (uint32_t)vertex->z;
    if (projected->inverse_depth == 0U)
        projected->inverse_depth = 1U;
    projected->color = 0U;
    projected->specular = 0U;
    projected->uv.u = 0U;
    projected->uv.v = 0U;
    return I915_GPU_3D_OK;
}

static uint32_t gpu_3d_interpolate_color(uint32_t a, uint32_t b,
                                         int64_t t_q30)
{
    uint32_t result = 0U;
    uint32_t shift;

    for (shift = 0U; shift <= 24U; shift += 8U) {
        int64_t a_channel = (a >> shift) & 0xFFU;
        int64_t b_channel = (b >> shift) & 0xFFU;
        uint32_t channel = (uint32_t)(a_channel +
            (b_channel - a_channel) * t_q30 /
                (int64_t)GPU_3D_DEPTH_SCALE);

        result |= channel << shift;
    }
    return result;
}

static uint32_t gpu_3d_interpolate_perspective_color(
    uint32_t a, uint32_t b, uint32_t inverse_depth_a,
    uint32_t inverse_depth_b, int64_t t_q30)
{
    uint64_t t_q16 = (uint64_t)t_q30 >> 14;
    uint64_t weight_a = (65536U - t_q16) * inverse_depth_a;
    uint64_t weight_b = t_q16 * inverse_depth_b;
    uint64_t total_weight = weight_a + weight_b;
    uint32_t result = 0U;
    uint32_t shift;

    if (total_weight == 0U)
        return a;
    for (shift = 0U; shift <= 24U; shift += 8U) {
        uint64_t channel_a = (a >> shift) & 0xFFU;
        uint64_t channel_b = (b >> shift) & 0xFFU;
        uint32_t channel = (uint32_t)(
            (channel_a * weight_a + channel_b * weight_b) / total_weight);

        result |= channel << shift;
    }
    return result;
}

static uint32_t gpu_3d_interpolate_perspective_value(
    uint32_t a, uint32_t b, uint32_t inverse_depth_a,
    uint32_t inverse_depth_b, int64_t t_q30)
{
    uint64_t t_q16 = (uint64_t)t_q30 >> 14;
    uint64_t weight_a = (65536U - t_q16) * inverse_depth_a;
    uint64_t weight_b = t_q16 * inverse_depth_b;
    uint64_t total_weight = weight_a + weight_b;

    if (total_weight == 0U)
        return a;
    return (uint32_t)(((uint64_t)a * weight_a +
                       (uint64_t)b * weight_b) / total_weight);
}

static uint32_t gpu_3d_interpolate_perspective_uv(
    uint32_t a, uint32_t b, uint32_t inverse_depth_a,
    uint32_t inverse_depth_b, int64_t t_q30)
{
    uint64_t t_q16 = (uint64_t)t_q30 >> 14;
    uint64_t weight_a = (65536U - t_q16) * inverse_depth_a;
    uint64_t weight_b = t_q16 * inverse_depth_b;
    uint64_t total_weight = weight_a + weight_b;
    uint64_t normalized_a, normalized_b;

    if (total_weight == 0U)
        return a;
    normalized_a = weight_a * 65536U / total_weight;
    normalized_b = weight_b * 65536U / total_weight;
    return (uint32_t)(((uint64_t)a * normalized_a +
                       (uint64_t)b * normalized_b) / 65536U);
}

static uint32_t gpu_3d_interpolate_perspective_triangle_uv(
    uint32_t a, uint32_t b, uint32_t c,
    const uint64_t weights[3], uint64_t total_weight)
{
    uint64_t normalized[3];

    normalized[0] = weights[0] * 65536U / total_weight;
    normalized[1] = weights[1] * 65536U / total_weight;
    normalized[2] = weights[2] * 65536U / total_weight;
    return (uint32_t)(((uint64_t)a * normalized[0] +
                       (uint64_t)b * normalized[1] +
                       (uint64_t)c * normalized[2]) / 65536U);
}

static uint32_t gpu_3d_texture_texel(
    const struct i915_gpu_3d_texture *texture, uint32_t x, uint32_t y)
{
    uint32_t texel = texture->pixels[y * texture->stride_pixels + x];

    return texture->format == I915_GPU_3D_TEXTURE_ARGB8888 ?
        texel : (0xFF000000U | (texel & 0x00FFFFFFU));
}

static uint32_t gpu_3d_sample_texture(
    const struct i915_gpu_3d_texture *texture,
    const struct i915_gpu_3d_uv *uv)
{
    int repeat =
        texture->address_mode == I915_GPU_3D_TEXTURE_ADDRESS_REPEAT;
    uint64_t x_q16 = repeat ?
        (uint64_t)(uv->u % GPU_3D_UV_SCALE) * texture->width :
        (uint64_t)uv->u * (texture->width - 1U);
    uint64_t y_q16 = repeat ?
        (uint64_t)(uv->v % GPU_3D_UV_SCALE) * texture->height :
        (uint64_t)uv->v * (texture->height - 1U);
    uint32_t x0 = (uint32_t)(x_q16 / GPU_3D_UV_SCALE);
    uint32_t y0 = (uint32_t)(y_q16 / GPU_3D_UV_SCALE);

    if (texture->filter == I915_GPU_3D_TEXTURE_NEAREST) {
        uint32_t x = (uint32_t)((x_q16 + GPU_3D_UV_SCALE / 2U) /
                                GPU_3D_UV_SCALE);
        uint32_t y = (uint32_t)((y_q16 + GPU_3D_UV_SCALE / 2U) /
                                GPU_3D_UV_SCALE);

        if (repeat) {
            x %= texture->width;
            y %= texture->height;
        }
        return gpu_3d_texture_texel(texture, x, y);
    }
    {
        uint32_t x1 = repeat ? (x0 + 1U) % texture->width :
            x0 + (x0 + 1U < texture->width ? 1U : 0U);
        uint32_t y1 = repeat ? (y0 + 1U) % texture->height :
            y0 + (y0 + 1U < texture->height ? 1U : 0U);
        uint32_t fx = (uint32_t)(x_q16 % GPU_3D_UV_SCALE);
        uint32_t fy = (uint32_t)(y_q16 % GPU_3D_UV_SCALE);
        uint32_t p00 = gpu_3d_texture_texel(texture, x0, y0);
        uint32_t p10 = gpu_3d_texture_texel(texture, x1, y0);
        uint32_t p01 = gpu_3d_texture_texel(texture, x0, y1);
        uint32_t p11 = gpu_3d_texture_texel(texture, x1, y1);
        uint64_t w00 = (uint64_t)(GPU_3D_UV_SCALE - fx) *
                       (GPU_3D_UV_SCALE - fy);
        uint64_t w10 = (uint64_t)fx * (GPU_3D_UV_SCALE - fy);
        uint64_t w01 = (uint64_t)(GPU_3D_UV_SCALE - fx) * fy;
        uint64_t w11 = (uint64_t)fx * fy;
        uint32_t result = 0U;
        uint32_t shift;

        for (shift = 0U; shift <= 24U; shift += 8U) {
            uint64_t value =
                ((p00 >> shift) & 0xFFU) * w00 +
                ((p10 >> shift) & 0xFFU) * w10 +
                ((p01 >> shift) & 0xFFU) * w01 +
                ((p11 >> shift) & 0xFFU) * w11;

            result |= (uint32_t)(value /
                ((uint64_t)GPU_3D_UV_SCALE * GPU_3D_UV_SCALE)) << shift;
        }
        return result;
    }
}

static int gpu_3d_inside_viewport(
    const struct gpu_3d_projected_vertex *vertex, uint32_t edge,
    uint32_t width, uint32_t height)
{
    switch (edge) {
    case 0U:
        return vertex->x >= 0;
    case 1U:
        return vertex->x <= (int32_t)width;
    case 2U:
        return vertex->y >= 0;
    default:
        return vertex->y <= (int32_t)height;
    }
}

static struct gpu_3d_projected_vertex gpu_3d_viewport_intersection(
    const struct gpu_3d_projected_vertex *a,
    const struct gpu_3d_projected_vertex *b, uint32_t edge,
    uint32_t width, uint32_t height)
{
    struct gpu_3d_projected_vertex result;
    int64_t a_axis, b_axis, boundary, t_q30;
    int64_t other_a, other_b, inverse_delta;

    if (edge < 2U) {
        a_axis = a->x;
        b_axis = b->x;
        boundary = edge == 0U ? 0 : width;
        other_a = a->y;
        other_b = b->y;
    } else {
        a_axis = a->y;
        b_axis = b->y;
        boundary = edge == 2U ? 0 : height;
        other_a = a->x;
        other_b = b->x;
    }
    t_q30 = (boundary - a_axis) * (int64_t)GPU_3D_DEPTH_SCALE /
        (b_axis - a_axis);
    other_a += (other_b - other_a) * t_q30 /
        (int64_t)GPU_3D_DEPTH_SCALE;
    inverse_delta = (int64_t)b->inverse_depth - a->inverse_depth;
    result.inverse_depth = (uint32_t)((int64_t)a->inverse_depth +
        inverse_delta * t_q30 / (int64_t)GPU_3D_DEPTH_SCALE);
    result.color = gpu_3d_interpolate_perspective_color(
        a->color, b->color, a->inverse_depth, b->inverse_depth, t_q30);
    result.specular = gpu_3d_interpolate_perspective_value(
        a->specular, b->specular, a->inverse_depth, b->inverse_depth,
        t_q30);
    result.uv.u = gpu_3d_interpolate_perspective_uv(
        a->uv.u, b->uv.u, a->inverse_depth, b->inverse_depth, t_q30);
    result.uv.v = gpu_3d_interpolate_perspective_uv(
        a->uv.v, b->uv.v, a->inverse_depth, b->inverse_depth, t_q30);
    if (edge < 2U) {
        result.x = (int32_t)boundary;
        result.y = gpu_3d_clamp_i32(other_a);
    } else {
        result.x = gpu_3d_clamp_i32(other_a);
        result.y = (int32_t)boundary;
    }
    return result;
}

static uint32_t gpu_3d_clip_viewport(
    struct gpu_3d_projected_vertex polygon[GPU_3D_MAX_POLYGON_VERTICES],
    uint32_t count, uint32_t width, uint32_t height)
{
    struct gpu_3d_projected_vertex scratch[GPU_3D_MAX_POLYGON_VERTICES];
    uint32_t edge;

    for (edge = 0U; edge < 4U && count != 0U; edge++) {
        uint32_t output_count = 0U;
        uint32_t index;
        struct gpu_3d_projected_vertex previous = polygon[count - 1U];
        int previous_inside = gpu_3d_inside_viewport(
            &previous, edge, width, height);

        for (index = 0U; index < count; index++) {
            struct gpu_3d_projected_vertex current = polygon[index];
            int current_inside = gpu_3d_inside_viewport(
                &current, edge, width, height);

            if (previous_inside != current_inside &&
                output_count < GPU_3D_MAX_POLYGON_VERTICES) {
                scratch[output_count++] = gpu_3d_viewport_intersection(
                    &previous, &current, edge, width, height);
            }
            if (current_inside &&
                output_count < GPU_3D_MAX_POLYGON_VERTICES)
                scratch[output_count++] = current;
            previous = current;
            previous_inside = current_inside;
        }
        count = output_count;
        for (index = 0U; index < count; index++)
            polygon[index] = scratch[index];
    }
    return count;
}

static int64_t gpu_3d_edge(
    const struct gpu_3d_projected_vertex *a,
    const struct gpu_3d_projected_vertex *b, int64_t x2, int64_t y2)
{
    return ((int64_t)b->x - a->x) * (y2 - (int64_t)a->y * 2) -
        ((int64_t)b->y - a->y) * (x2 - (int64_t)a->x * 2);
}

static uint32_t gpu_3d_apply_fog(
    const struct i915_gpu_3d_context *context, uint32_t color,
    uint32_t inverse_depth)
{
    uint32_t distance, fog_weight, range, shift;

    if (!context->fog_enabled || inverse_depth == 0U)
        return color;
    distance = GPU_3D_DEPTH_SCALE / inverse_depth;
    if (distance <= context->fog.start_distance)
        return color;
    if (distance >= context->fog.end_distance)
        return 0xFF000000U | (context->fog.color & 0x00FFFFFFU);
    range = context->fog.end_distance - context->fog.start_distance;
    fog_weight = distance - context->fog.start_distance;
    for (shift = 0U; shift <= 16U; shift += 8U) {
        uint32_t source = (color >> shift) & 0xFFU;
        uint32_t fog = (context->fog.color >> shift) & 0xFFU;
        uint32_t channel = (uint32_t)(
            ((uint64_t)source * (range - fog_weight) +
             (uint64_t)fog * fog_weight) / range);

        color = (color & ~(0xFFU << shift)) | (channel << shift);
    }
    return 0xFF000000U | (color & 0x00FFFFFFU);
}

static void gpu_3d_rasterize_triangle(
    struct i915_gpu_3d_context *context,
    struct gpu_3d_projected_vertex vertices[3],
    const struct i915_gpu_3d_texture *texture, uint32_t material_color,
    int lit_texture)
{
    int64_t area, min_x, max_x, min_y, max_y, x, y;
    uint32_t inverse_depth[3];

    area = gpu_3d_edge(&vertices[0], &vertices[1],
        (int64_t)vertices[2].x * 2, (int64_t)vertices[2].y * 2);
    if (area == 0)
        return;
    if ((context->cull_mode == I915_GPU_3D_CULL_BACK && area > 0) ||
        (context->cull_mode == I915_GPU_3D_CULL_FRONT && area < 0))
        return;
    if (area < 0) {
        struct gpu_3d_projected_vertex swap = vertices[1];

        vertices[1] = vertices[2];
        vertices[2] = swap;
        area = -area;
    }
    min_x = vertices[0].x;
    max_x = vertices[0].x;
    min_y = vertices[0].y;
    max_y = vertices[0].y;
    for (x = 1; x < 3; x++) {
        if (vertices[x].x < min_x)
            min_x = vertices[x].x;
        if (vertices[x].x > max_x)
            max_x = vertices[x].x;
        if (vertices[x].y < min_y)
            min_y = vertices[x].y;
        if (vertices[x].y > max_y)
            max_y = vertices[x].y;
    }
    if (max_x >= context->width)
        max_x = context->width - 1U;
    if (max_y >= context->height)
        max_y = context->height - 1U;
    if (min_x > max_x || min_y > max_y)
        return;

    inverse_depth[0] = vertices[0].inverse_depth;
    inverse_depth[1] = vertices[1].inverse_depth;
    inverse_depth[2] = vertices[2].inverse_depth;
    for (y = min_y; y <= max_y; y++) {
        for (x = min_x; x <= max_x; x++) {
            int64_t sample_x2 = x * 2 + 1;
            int64_t sample_y2 = y * 2 + 1;
            int64_t e0 = gpu_3d_edge(&vertices[1], &vertices[2],
                                     sample_x2, sample_y2);
            int64_t e1 = gpu_3d_edge(&vertices[2], &vertices[0],
                                     sample_x2, sample_y2);
            int64_t e2 = gpu_3d_edge(&vertices[0], &vertices[1],
                                     sample_x2, sample_y2);

            if (e0 >= 0 && e1 >= 0 && e2 >= 0) {
                uint64_t alpha[3];
                uint64_t weighted_depth[3];
                uint64_t total_weight;
                uint32_t depth = (uint32_t)(
                    (e0 * inverse_depth[0] + e1 * inverse_depth[1] +
                     e2 * inverse_depth[2]) / area);
                uint32_t offset = (uint32_t)y * context->width + (uint32_t)x;

                if (depth > context->depth_buffer[offset]) {
                    uint32_t color = 0xFF000000U;
                    uint32_t shift;
                    uint32_t opacity = 255U;
                    uint64_t vertex_opacity;

                    alpha[0] = (uint64_t)e0 * 65536U / (uint64_t)area;
                    alpha[1] = (uint64_t)e1 * 65536U / (uint64_t)area;
                    alpha[2] = 65536U - alpha[0] - alpha[1];
                    weighted_depth[0] =
                        alpha[0] * vertices[0].inverse_depth;
                    weighted_depth[1] =
                        alpha[1] * vertices[1].inverse_depth;
                    weighted_depth[2] =
                        alpha[2] * vertices[2].inverse_depth;
                    total_weight = weighted_depth[0] +
                        weighted_depth[1] + weighted_depth[2];
                    vertex_opacity =
                        ((uint64_t)(vertices[0].color >> 24) *
                            weighted_depth[0] +
                         (uint64_t)(vertices[1].color >> 24) *
                            weighted_depth[1] +
                         (uint64_t)(vertices[2].color >> 24) *
                            weighted_depth[2]) / total_weight;
                    if (context->blend_mode == I915_GPU_3D_BLEND_ALPHA)
                        opacity = (uint32_t)(
                            ((material_color >> 24) * vertex_opacity) / 255U);
                    if (texture != NULL) {
                        struct i915_gpu_3d_uv uv;
                        int alpha_blending = context->blend_mode ==
                            I915_GPU_3D_BLEND_ALPHA;

                        uv.u = gpu_3d_interpolate_perspective_triangle_uv(
                            vertices[0].uv.u, vertices[1].uv.u,
                            vertices[2].uv.u, weighted_depth, total_weight);
                        uv.v = gpu_3d_interpolate_perspective_triangle_uv(
                            vertices[0].uv.v, vertices[1].uv.v,
                            vertices[2].uv.v, weighted_depth, total_weight);
                        color = gpu_3d_sample_texture(texture, &uv);
                        if (alpha_blending) {
                            uint32_t texture_opacity =
                                texture->format ==
                                    I915_GPU_3D_TEXTURE_ARGB8888 ?
                                    color >> 24 : 255U;

                            opacity = opacity * texture_opacity / 255U;
                        }
                        if (lit_texture) {
                            uint32_t shift;
                            uint64_t specular =
                                (uint64_t)vertices[0].specular *
                                    weighted_depth[0] +
                                (uint64_t)vertices[1].specular *
                                    weighted_depth[1] +
                                (uint64_t)vertices[2].specular *
                                    weighted_depth[2];
                            uint32_t highlight =
                                (uint32_t)(specular / total_weight);

                            for (shift = 0U; shift <= 16U; shift += 8U) {
                                uint64_t intensity =
                                    ((vertices[0].color >> shift) & 0xFFU) *
                                        weighted_depth[0] +
                                    ((vertices[1].color >> shift) & 0xFFU) *
                                        weighted_depth[1] +
                                    ((vertices[2].color >> shift) & 0xFFU) *
                                        weighted_depth[2];
                                uint32_t texel =
                                    (color >> shift) & 0xFFU;
                                uint32_t tint =
                                    (material_color >> shift) & 0xFFU;
                                uint32_t channel = (uint32_t)(
                                    (uint64_t)texel * tint *
                                    (intensity / total_weight) /
                                    (255U * 255U)) + highlight;

                                if (channel > 255U)
                                    channel = 255U;

                                color = (color & ~(0xFFU << shift)) |
                                    (channel << shift);
                            }
                        } else {
                            for (shift = 0U; shift <= 16U; shift += 8U) {
                                uint32_t texel =
                                    (color >> shift) & 0xFFU;
                                uint32_t tint =
                                    (material_color >> shift) & 0xFFU;

                                color = (color & ~(0xFFU << shift)) |
                                    ((texel * tint / 255U) << shift);
                            }
                        }
                    } else {
                        for (shift = 0U; shift <= 16U; shift += 8U) {
                            uint64_t channel =
                                ((vertices[0].color >> shift) & 0xFFU) *
                                    weighted_depth[0] +
                                ((vertices[1].color >> shift) & 0xFFU) *
                                    weighted_depth[1] +
                                ((vertices[2].color >> shift) & 0xFFU) *
                                    weighted_depth[2];

                            if (total_weight != 0U)
                                color |= (uint32_t)(channel / total_weight)
                                    << shift;
                        }
                    }
                    if (opacity != 0U) {
                        color = gpu_3d_apply_fog(context,
                            0xFF000000U | (color & 0x00FFFFFFU), depth);
                        if (context->blend_mode == I915_GPU_3D_BLEND_ALPHA &&
                            opacity < 255U) {
                            uint32_t destination =
                                context->color_buffer[offset];

                            for (shift = 0U; shift <= 16U; shift += 8U) {
                                uint32_t source_channel =
                                    (color >> shift) & 0xFFU;
                                uint32_t destination_channel =
                                    (destination >> shift) & 0xFFU;
                                uint32_t channel =
                                    (source_channel * opacity +
                                     destination_channel * (255U - opacity) +
                                     127U) / 255U;

                                color = (color & ~(0xFFU << shift)) |
                                    (channel << shift);
                            }
                        }
                        context->color_buffer[offset] = color;
                    }
                    if (opacity == 255U ||
                        context->blend_mode != I915_GPU_3D_BLEND_ALPHA)
                        context->depth_buffer[offset] = depth;
                }
            }
        }
    }
}

static int gpu_3d_clip_line_viewport(
    struct gpu_3d_projected_vertex *a,
    struct gpu_3d_projected_vertex *b, uint32_t width, uint32_t height)
{
    uint32_t edge;

    for (edge = 0U; edge < 4U; edge++) {
        int a_inside = gpu_3d_inside_viewport(a, edge, width, height);
        int b_inside = gpu_3d_inside_viewport(b, edge, width, height);

        if (!a_inside && !b_inside)
            return 0;
        if (a_inside != b_inside) {
            struct gpu_3d_projected_vertex intersection =
                gpu_3d_viewport_intersection(a, b, edge, width, height);

            if (!a_inside)
                *a = intersection;
            else
                *b = intersection;
        }
    }
    return 1;
}

int i915_gpu_3d_draw_line(struct i915_gpu_3d_context *context,
                          const struct i915_gpu_3d_vertex *a,
                          const struct i915_gpu_3d_vertex *b,
                          uint32_t focal_length_px, uint32_t near_z,
                          uint32_t color)
{
    struct i915_gpu_3d_vertex clipped_a, clipped_b;
    struct gpu_3d_projected_vertex screen_a, screen_b;
    int32_t x, y, dx, dy, step_x, step_y, error;
    uint32_t steps, step;
    int result;

    if (context == NULL || a == NULL || b == NULL ||
        focal_length_px == 0U || near_z == 0U ||
        near_z > (uint32_t)INT32_MAX ||
        near_z > GPU_3D_DEPTH_SCALE)
        return I915_GPU_3D_ERR_PARAM;
    if (!gpu_3d_context_valid(context))
        return I915_GPU_3D_ERR_STATE;
    clipped_a = *a;
    clipped_b = *b;
    if (clipped_a.z < (int32_t)near_z &&
        clipped_b.z < (int32_t)near_z)
        return I915_GPU_3D_OK;
    if (clipped_a.z < (int32_t)near_z)
        clipped_a = gpu_3d_near_intersection(&clipped_a, &clipped_b,
                                              near_z);
    else if (clipped_b.z < (int32_t)near_z)
        clipped_b = gpu_3d_near_intersection(&clipped_b, &clipped_a,
                                              near_z);
    result = gpu_3d_project_vertex(context, &clipped_a, focal_length_px,
                                    &screen_a);
    if (result != I915_GPU_3D_OK)
        return result;
    result = gpu_3d_project_vertex(context, &clipped_b, focal_length_px,
                                    &screen_b);
    if (result != I915_GPU_3D_OK)
        return result;
    if (!gpu_3d_clip_line_viewport(&screen_a, &screen_b,
                                    context->width, context->height))
        return I915_GPU_3D_OK;

    x = screen_a.x;
    y = screen_a.y;
    dx = screen_b.x >= screen_a.x ?
        screen_b.x - screen_a.x : screen_a.x - screen_b.x;
    dy = screen_b.y >= screen_a.y ?
        screen_b.y - screen_a.y : screen_a.y - screen_b.y;
    step_x = screen_a.x < screen_b.x ? 1 : -1;
    step_y = screen_a.y < screen_b.y ? 1 : -1;
    error = dx - dy;
    steps = (uint32_t)(dx > dy ? dx : dy);
    for (step = 0U;; step++) {
        if (x >= 0 && y >= 0 && (uint32_t)x < context->width &&
            (uint32_t)y < context->height) {
            uint32_t inverse_depth = steps == 0U ?
                screen_a.inverse_depth : (uint32_t)(
                    ((uint64_t)screen_a.inverse_depth * (steps - step) +
                     (uint64_t)screen_b.inverse_depth * step) / steps);
            uint32_t offset = (uint32_t)y * context->width + (uint32_t)x;

            if (inverse_depth >= context->depth_buffer[offset]) {
                if (context->blend_mode == I915_GPU_3D_BLEND_ALPHA) {
                    uint32_t opacity = color >> 24;

                    if (opacity != 0U) {
                        uint32_t output = 0xFF000000U;
                        uint32_t shift;

                        for (shift = 0U; shift <= 16U; shift += 8U) {
                            uint32_t source_channel =
                                (color >> shift) & 0xFFU;
                            uint32_t destination_channel =
                                (context->color_buffer[offset] >> shift) &
                                    0xFFU;
                            uint32_t channel =
                                (source_channel * opacity +
                                 destination_channel * (255U - opacity) +
                                 127U) / 255U;

                            output |= channel << shift;
                        }
                        context->color_buffer[offset] = output;
                    }
                } else {
                    context->color_buffer[offset] = color;
                }
            }
        }
        if (x == screen_b.x && y == screen_b.y)
            break;
        {
            int32_t doubled_error = error * 2;

            if (doubled_error > -dy) {
                error -= dy;
                x += step_x;
            }
            if (doubled_error < dx) {
                error += dx;
                y += step_y;
            }
        }
    }
    return I915_GPU_3D_OK;
}

static int gpu_3d_draw_triangle_colored(
    struct i915_gpu_3d_context *context,
    const struct i915_gpu_3d_vertex *a,
    const struct i915_gpu_3d_vertex *b,
    const struct i915_gpu_3d_vertex *c,
    const uint32_t input_colors[3],
    const uint32_t input_specular[3],
    const struct i915_gpu_3d_uv input_uvs[3],
    const struct i915_gpu_3d_texture *texture,
    uint32_t material_color, int lit_texture,
    uint32_t focal_length_px, uint32_t near_z)
{
    const struct i915_gpu_3d_vertex *input[3];
    struct i915_gpu_3d_vertex clipped[4];
    uint32_t clipped_colors[4];
    uint32_t clipped_specular[4];
    struct i915_gpu_3d_uv clipped_uvs[4];
    struct gpu_3d_projected_vertex polygon[GPU_3D_MAX_POLYGON_VERTICES];
    uint32_t output_count = 0U, index;

    if (context == NULL || a == NULL || b == NULL || c == NULL ||
        focal_length_px == 0U || near_z == 0U ||
        near_z > (uint32_t)INT32_MAX ||
        near_z > GPU_3D_DEPTH_SCALE)
        return I915_GPU_3D_ERR_PARAM;
    if (!gpu_3d_context_valid(context))
        return I915_GPU_3D_ERR_STATE;
    input[0] = a;
    input[1] = b;
    input[2] = c;
    for (index = 0U; index < 3U; index++) {
        const struct i915_gpu_3d_vertex *previous =
            input[(index + 2U) % 3U];
        const struct i915_gpu_3d_vertex *current = input[index];
        uint32_t previous_index = (index + 2U) % 3U;
        int previous_inside = previous->z >= (int32_t)near_z;
        int current_inside = current->z >= (int32_t)near_z;

        if (previous_inside != current_inside) {
            clipped[output_count++] = gpu_3d_near_intersection(
                previous, current, near_z);
            {
                int64_t t_q30 = ((int64_t)near_z - previous->z) *
                    (int64_t)GPU_3D_DEPTH_SCALE /
                    ((int64_t)current->z - previous->z);

                clipped_colors[output_count - 1U] =
                    gpu_3d_interpolate_color(input_colors[previous_index],
                                             input_colors[index], t_q30);
                clipped_specular[output_count - 1U] =
                    input_specular != NULL ?
                        (uint32_t)((int64_t)input_specular[previous_index] +
                            ((int64_t)input_specular[index] -
                             input_specular[previous_index]) * t_q30 /
                                (int64_t)GPU_3D_DEPTH_SCALE) : 0U;
                if (input_uvs != NULL) {
                    clipped_uvs[output_count - 1U].u =
                        (uint32_t)((int64_t)input_uvs[previous_index].u +
                            ((int64_t)input_uvs[index].u -
                             input_uvs[previous_index].u) * t_q30 /
                                (int64_t)GPU_3D_DEPTH_SCALE);
                    clipped_uvs[output_count - 1U].v =
                        (uint32_t)((int64_t)input_uvs[previous_index].v +
                            ((int64_t)input_uvs[index].v -
                             input_uvs[previous_index].v) * t_q30 /
                                (int64_t)GPU_3D_DEPTH_SCALE);
                }
            }
        }
        if (current_inside) {
            clipped[output_count++] = *current;
            clipped_colors[output_count - 1U] = input_colors[index];
            clipped_specular[output_count - 1U] =
                input_specular != NULL ? input_specular[index] : 0U;
            if (input_uvs != NULL)
                clipped_uvs[output_count - 1U] = input_uvs[index];
        }
    }
    if (output_count < 3U)
        return I915_GPU_3D_OK;
    for (index = 0U; index < output_count; index++) {
        int result = gpu_3d_project_vertex(context, &clipped[index],
            focal_length_px, &polygon[index]);

        if (result != I915_GPU_3D_OK)
            return result;
        polygon[index].color = clipped_colors[index];
        polygon[index].specular = clipped_specular[index];
        polygon[index].uv = input_uvs != NULL ? clipped_uvs[index] :
            (struct i915_gpu_3d_uv){0U, 0U};
    }
    output_count = gpu_3d_clip_viewport(polygon, output_count,
                                        context->width, context->height);
    if (output_count < 3U)
        return I915_GPU_3D_OK;
    for (index = 1U; index + 1U < output_count; index++) {
        struct gpu_3d_projected_vertex triangle[3];

        triangle[0] = polygon[0];
        triangle[1] = polygon[index];
        triangle[2] = polygon[index + 1U];
        gpu_3d_rasterize_triangle(context, triangle, texture, material_color,
                                  lit_texture);
    }
    return I915_GPU_3D_OK;
}

int i915_gpu_3d_draw_triangle(struct i915_gpu_3d_context *context,
                              const struct i915_gpu_3d_vertex *a,
                              const struct i915_gpu_3d_vertex *b,
                              const struct i915_gpu_3d_vertex *c,
                              uint32_t focal_length_px, uint32_t near_z,
                              uint32_t color)
{
    uint32_t vertex_color = 0xFF000000U | (color & 0x00FFFFFFU);
    uint32_t colors[3] = {vertex_color, vertex_color, vertex_color};

    return gpu_3d_draw_triangle_colored(context, a, b, c, colors, NULL, NULL,
                                        NULL, color, 0,
                                        focal_length_px, near_z);
}

static uint64_t gpu_3d_sqrt_u64(uint64_t value)
{
    uint64_t result = 0U;
    uint64_t bit = (uint64_t)1U << 62;

    while (bit > value)
        bit >>= 2;
    while (bit != 0U) {
        if (value >= result + bit) {
            value -= result + bit;
            result = (result >> 1) + bit;
        } else {
            result >>= 1;
        }
        bit >>= 2;
    }
    return result;
}

static int gpu_3d_normalize(int64_t x, int64_t y, int64_t z,
                            struct i915_gpu_3d_vertex *normal)
{
    uint64_t maximum = 0U, length;
    int64_t component[3];
    uint32_t index;

    component[0] = x;
    component[1] = y;
    component[2] = z;
    for (index = 0U; index < 3U; index++) {
        uint64_t magnitude = (uint64_t)(
            component[index] < 0 ? -component[index] : component[index]);

        if (magnitude > maximum)
            maximum = magnitude;
    }
    if (maximum == 0U)
        return I915_GPU_3D_ERR_RANGE;
    while (maximum > (uint64_t)1U << 30) {
        for (index = 0U; index < 3U; index++)
            component[index] /= 2;
        maximum >>= 1;
    }
    length = gpu_3d_sqrt_u64(
        (uint64_t)(component[0] * component[0]) +
        (uint64_t)(component[1] * component[1]) +
        (uint64_t)(component[2] * component[2]));
    if (length == 0U)
        return I915_GPU_3D_ERR_RANGE;
    normal->x = (int32_t)(component[0] * GPU_3D_NORMAL_SCALE /
                          (int64_t)length);
    normal->y = (int32_t)(component[1] * GPU_3D_NORMAL_SCALE /
                          (int64_t)length);
    normal->z = (int32_t)(component[2] * GPU_3D_NORMAL_SCALE /
                          (int64_t)length);
    return I915_GPU_3D_OK;
}

static int gpu_3d_transform_normal_matrix(
    const struct i915_gpu_3d_vertex *normal,
    const struct i915_gpu_3d_matrix *matrix,
    struct i915_gpu_3d_vertex *transformed)
{
    int64_t cofactor[3][3], determinant;
    int64_t result[3];
    uint32_t row, column;

    if (normal->x < -GPU_3D_NORMAL_SCALE ||
        normal->x > GPU_3D_NORMAL_SCALE ||
        normal->y < -GPU_3D_NORMAL_SCALE ||
        normal->y > GPU_3D_NORMAL_SCALE ||
        normal->z < -GPU_3D_NORMAL_SCALE ||
        normal->z > GPU_3D_NORMAL_SCALE)
        return I915_GPU_3D_ERR_RANGE;
    for (row = 0U; row < 3U; row++) {
        for (column = 0U; column < 3U; column++) {
            int32_t coefficient = matrix->m[row][column];

            if (coefficient < -GPU_3D_MAX_LIGHT_MATRIX_COEFFICIENT ||
                coefficient > GPU_3D_MAX_LIGHT_MATRIX_COEFFICIENT)
                return I915_GPU_3D_ERR_RANGE;
        }
    }
    cofactor[0][0] = (int64_t)matrix->m[1][1] * matrix->m[2][2] -
        (int64_t)matrix->m[1][2] * matrix->m[2][1];
    cofactor[0][1] = (int64_t)matrix->m[1][2] * matrix->m[2][0] -
        (int64_t)matrix->m[1][0] * matrix->m[2][2];
    cofactor[0][2] = (int64_t)matrix->m[1][0] * matrix->m[2][1] -
        (int64_t)matrix->m[1][1] * matrix->m[2][0];
    cofactor[1][0] = (int64_t)matrix->m[0][2] * matrix->m[2][1] -
        (int64_t)matrix->m[0][1] * matrix->m[2][2];
    cofactor[1][1] = (int64_t)matrix->m[0][0] * matrix->m[2][2] -
        (int64_t)matrix->m[0][2] * matrix->m[2][0];
    cofactor[1][2] = (int64_t)matrix->m[0][1] * matrix->m[2][0] -
        (int64_t)matrix->m[0][0] * matrix->m[2][1];
    cofactor[2][0] = (int64_t)matrix->m[0][1] * matrix->m[1][2] -
        (int64_t)matrix->m[0][2] * matrix->m[1][1];
    cofactor[2][1] = (int64_t)matrix->m[0][2] * matrix->m[1][0] -
        (int64_t)matrix->m[0][0] * matrix->m[1][2];
    cofactor[2][2] = (int64_t)matrix->m[0][0] * matrix->m[1][1] -
        (int64_t)matrix->m[0][1] * matrix->m[1][0];
    determinant = (int64_t)matrix->m[0][0] * cofactor[0][0] +
        (int64_t)matrix->m[0][1] * cofactor[0][1] +
        (int64_t)matrix->m[0][2] * cofactor[0][2];
    if (determinant == 0)
        return I915_GPU_3D_ERR_RANGE;
    for (row = 0U; row < 3U; row++) {
        result[row] = cofactor[row][0] * normal->x +
            cofactor[row][1] * normal->y +
            cofactor[row][2] * normal->z;
        if (determinant < 0)
            result[row] = -result[row];
    }
    return gpu_3d_normalize(result[0], result[1], result[2], transformed);
}

static int gpu_3d_transform_normal(
    const struct i915_gpu_3d_vertex *normal,
    const struct i915_gpu_3d_matrix *model,
    const struct i915_gpu_3d_matrix *view,
    struct i915_gpu_3d_vertex *camera_normal)
{
    struct i915_gpu_3d_vertex world_normal;
    int result = gpu_3d_transform_normal_matrix(normal, model,
                                                &world_normal);

    if (result != I915_GPU_3D_OK)
        return result;
    return gpu_3d_transform_normal_matrix(&world_normal, view,
                                           camera_normal);
}

static int gpu_3d_light_valid(const struct i915_gpu_3d_light *light)
{
    if (light == NULL || light->direction.x < -GPU_3D_NORMAL_SCALE ||
        light->direction.x > GPU_3D_NORMAL_SCALE ||
        light->direction.y < -GPU_3D_NORMAL_SCALE ||
        light->direction.y > GPU_3D_NORMAL_SCALE ||
        light->direction.z < -GPU_3D_NORMAL_SCALE ||
        light->direction.z > GPU_3D_NORMAL_SCALE ||
        (light->direction.x == 0 && light->direction.y == 0 &&
         light->direction.z == 0) ||
        light->ambient > 255U || light->diffuse > 255U ||
        light->ambient + light->diffuse > 255U)
        return 0;
    return 1;
}

static uint32_t gpu_3d_shade_color(uint32_t color,
                                   const struct i915_gpu_3d_vertex *normal,
                                   const struct i915_gpu_3d_light *light,
                                   const struct i915_gpu_3d_vertex *position,
                                   uint32_t specular_strength,
                                   uint32_t shininess,
                                   uint32_t *specular_output)
{
    int64_t dot = (int64_t)normal->x * light->direction.x +
        (int64_t)normal->y * light->direction.y +
        (int64_t)normal->z * light->direction.z;
    uint32_t diffuse = dot > 0 ?
        (uint32_t)(dot / GPU_3D_NORMAL_SCALE) : 0U;
    uint32_t intensity = light->ambient +
        light->diffuse * diffuse / GPU_3D_NORMAL_SCALE;
    uint32_t specular = 0U;
    uint32_t red, green, blue;

    if (specular_strength != 0U && dot > 0) {
        struct i915_gpu_3d_vertex view_direction, half_vector;

        if (gpu_3d_normalize(-(int64_t)position->x,
                -(int64_t)position->y, -(int64_t)position->z,
                &view_direction) == I915_GPU_3D_OK &&
            gpu_3d_normalize(
                (int64_t)light->direction.x + view_direction.x,
                (int64_t)light->direction.y + view_direction.y,
                (int64_t)light->direction.z + view_direction.z,
                &half_vector) == I915_GPU_3D_OK) {
            int64_t half_dot =
                ((int64_t)normal->x * half_vector.x +
                 (int64_t)normal->y * half_vector.y +
                 (int64_t)normal->z * half_vector.z) /
                GPU_3D_NORMAL_SCALE;
            uint32_t highlight = half_dot > 0 ?
                (uint32_t)half_dot : 0U;
            uint32_t power = GPU_3D_NORMAL_SCALE;
            uint32_t exponent;

            if (highlight > GPU_3D_NORMAL_SCALE)
                highlight = GPU_3D_NORMAL_SCALE;
            for (exponent = 0U; exponent < shininess; exponent++)
                power = power * highlight / GPU_3D_NORMAL_SCALE;
            specular = specular_strength * power /
                GPU_3D_NORMAL_SCALE;
        }
    }
    red = ((color >> 16) & 0xFFU) * intensity / 255U;
    green = ((color >> 8) & 0xFFU) * intensity / 255U;
    blue = (color & 0xFFU) * intensity / 255U;
    if (specular_output != NULL)
        *specular_output = specular;

    return 0xFF000000U | (red << 16) | (green << 8) | blue;
}

static uint32_t gpu_3d_specular_term(
    const struct i915_gpu_3d_vertex *normal,
    const struct i915_gpu_3d_vertex *position,
    const struct i915_gpu_3d_vertex *light_direction,
    uint32_t strength, uint32_t shininess)
{
    struct i915_gpu_3d_vertex view_direction, half_vector;
    int64_t normal_light_dot =
        (int64_t)normal->x * light_direction->x +
        (int64_t)normal->y * light_direction->y +
        (int64_t)normal->z * light_direction->z;
    int64_t half_dot;
    uint32_t highlight, power = GPU_3D_NORMAL_SCALE, exponent;

    if (strength == 0U || normal_light_dot <= 0 ||
        gpu_3d_normalize(-(int64_t)position->x, -(int64_t)position->y,
            -(int64_t)position->z, &view_direction) != I915_GPU_3D_OK ||
        gpu_3d_normalize(
            (int64_t)light_direction->x + view_direction.x,
            (int64_t)light_direction->y + view_direction.y,
            (int64_t)light_direction->z + view_direction.z,
            &half_vector) != I915_GPU_3D_OK)
        return 0U;
    half_dot = ((int64_t)normal->x * half_vector.x +
                (int64_t)normal->y * half_vector.y +
                (int64_t)normal->z * half_vector.z) /
        GPU_3D_NORMAL_SCALE;
    highlight = half_dot > 0 ? (uint32_t)half_dot : 0U;
    if (highlight > GPU_3D_NORMAL_SCALE)
        highlight = GPU_3D_NORMAL_SCALE;
    for (exponent = 0U; exponent < shininess; exponent++)
        power = power * highlight / GPU_3D_NORMAL_SCALE;
    return strength * power / GPU_3D_NORMAL_SCALE;
}

static uint32_t gpu_3d_shade_color_multilight(
    uint32_t color, const struct i915_gpu_3d_vertex *normal,
    const struct i915_gpu_3d_vertex *position, uint32_t ambient,
    const struct i915_gpu_3d_directional_light *lights,
    uint32_t light_count, uint32_t specular_strength, uint32_t shininess,
    uint32_t *specular_output)
{
    uint32_t intensity = ambient, specular = 0U, index;
    uint32_t red, green, blue;

    for (index = 0U; index < light_count; index++) {
        int64_t dot = (int64_t)normal->x * lights[index].direction.x +
            (int64_t)normal->y * lights[index].direction.y +
            (int64_t)normal->z * lights[index].direction.z;

        if (dot > 0) {
            uint32_t diffuse = (uint32_t)(dot / GPU_3D_NORMAL_SCALE);
            uint32_t contribution =
                lights[index].intensity * diffuse / GPU_3D_NORMAL_SCALE;

            intensity += contribution;
            if (lights[index].intensity != 0U)
                specular += gpu_3d_specular_term(normal, position,
                    &lights[index].direction,
                    specular_strength * lights[index].intensity / 255U,
                    shininess);
        }
    }
    if (intensity > 255U)
        intensity = 255U;
    if (specular > 255U)
        specular = 255U;
    red = (((color >> 16) & 0xFFU) * intensity / 255U) + specular;
    green = (((color >> 8) & 0xFFU) * intensity / 255U) + specular;
    blue = ((color & 0xFFU) * intensity / 255U) + specular;
    if (red > 255U)
        red = 255U;
    if (green > 255U)
        green = 255U;
    if (blue > 255U)
        blue = 255U;
    if (specular_output != NULL)
        *specular_output = specular;
    return 0xFF000000U | (red << 16) | (green << 8) | blue;
}

static uint32_t gpu_3d_shade_color_point(
    const struct i915_gpu_3d_vertex *normal,
    const struct i915_gpu_3d_vertex *position,
    uint32_t ambient, const struct i915_gpu_3d_point_light *light,
    uint32_t specular_strength, uint32_t shininess,
    uint32_t *specular_output)
{
    struct i915_gpu_3d_vertex direction;
    struct i915_gpu_3d_directional_light attenuated_light;
    uint32_t distance_attenuation = 0U;
    uint64_t distance_squared = 0U;
    int64_t delta[3];
    uint32_t index;

    delta[0] = (int64_t)light->position.x - position->x;
    delta[1] = (int64_t)light->position.y - position->y;
    delta[2] = (int64_t)light->position.z - position->z;
    for (index = 0U; index < 3U; index++) {
        uint64_t magnitude = (uint64_t)(delta[index] < 0 ?
            -delta[index] : delta[index]);

        if (magnitude > light->range)
            goto ambient_only;
        distance_squared += magnitude * magnitude;
    }
    {
        uint64_t distance = gpu_3d_sqrt_u64(distance_squared);

        if (distance >= light->range ||
            gpu_3d_normalize(delta[0], delta[1], delta[2],
                             &direction) != I915_GPU_3D_OK)
            goto ambient_only;
        distance_attenuation = (uint32_t)(
            (uint64_t)light->intensity * (light->range - distance) /
            light->range);
    }
    attenuated_light.direction = direction;
    attenuated_light.intensity = distance_attenuation;
    return gpu_3d_shade_color_multilight(0xFFFFFFFFU, normal, position,
        ambient, &attenuated_light, 1U, specular_strength, shininess,
        specular_output);

ambient_only:
    if (specular_output != NULL)
        *specular_output = 0U;
    return 0xFF000000U | (ambient << 16) | (ambient << 8) | ambient;
}

static uint32_t gpu_3d_shade_color_spot(
    const struct i915_gpu_3d_vertex *normal,
    const struct i915_gpu_3d_vertex *position, uint32_t ambient,
    const struct i915_gpu_3d_spot_light *light,
    const struct i915_gpu_3d_vertex *spot_direction,
    uint32_t specular_strength, uint32_t shininess,
    uint32_t *specular_output)
{
    struct i915_gpu_3d_vertex to_light, from_light;
    struct i915_gpu_3d_directional_light attenuated_light;
    uint64_t distance_squared = 0U;
    uint32_t intensity, cone_attenuation, index;
    int64_t delta[3], cone_dot;

    delta[0] = (int64_t)light->position.x - position->x;
    delta[1] = (int64_t)light->position.y - position->y;
    delta[2] = (int64_t)light->position.z - position->z;
    for (index = 0U; index < 3U; index++) {
        uint64_t magnitude = (uint64_t)(delta[index] < 0 ?
            -delta[index] : delta[index]);

        if (magnitude > light->range)
            goto ambient_only;
        distance_squared += magnitude * magnitude;
    }
    {
        uint64_t distance = gpu_3d_sqrt_u64(distance_squared);

        if (distance >= light->range ||
            gpu_3d_normalize(delta[0], delta[1], delta[2],
                             &to_light) != I915_GPU_3D_OK ||
            gpu_3d_normalize(-delta[0], -delta[1], -delta[2],
                             &from_light) != I915_GPU_3D_OK)
            goto ambient_only;
        intensity = (uint32_t)(
            (uint64_t)light->intensity * (light->range - distance) /
            light->range);
    }
    cone_dot = ((int64_t)spot_direction->x * from_light.x +
                (int64_t)spot_direction->y * from_light.y +
                (int64_t)spot_direction->z * from_light.z) /
        GPU_3D_NORMAL_SCALE;
    if (cone_dot < (int64_t)light->outer_cosine)
        goto ambient_only;
    if (light->inner_cosine == light->outer_cosine ||
        cone_dot >= (int64_t)light->inner_cosine) {
        cone_attenuation = GPU_3D_NORMAL_SCALE;
    } else {
        cone_attenuation = (uint32_t)(
            (cone_dot - light->outer_cosine) * GPU_3D_NORMAL_SCALE /
            (light->inner_cosine - light->outer_cosine));
    }
    attenuated_light.direction = to_light;
    attenuated_light.intensity = intensity * cone_attenuation /
        GPU_3D_NORMAL_SCALE;
    return gpu_3d_shade_color_multilight(0xFFFFFFFFU, normal, position,
        ambient, &attenuated_light, 1U, specular_strength, shininess,
        specular_output);

ambient_only:
    if (specular_output != NULL)
        *specular_output = 0U;
    return 0xFF000000U | (ambient << 16) | (ambient << 8) | ambient;
}

static int gpu_3d_draw_mesh_internal(
    struct i915_gpu_3d_context *context,
    const struct i915_gpu_3d_mesh *mesh,
    const struct i915_gpu_3d_matrix *model,
    const struct i915_gpu_3d_matrix *view,
    const struct i915_gpu_3d_light *light,
    int smooth, uint32_t specular_strength, uint32_t shininess,
    uint32_t multi_ambient,
    const struct i915_gpu_3d_directional_light *multi_lights,
    uint32_t multi_light_count,
    uint32_t point_ambient,
    const struct i915_gpu_3d_point_light *point_light,
    const struct i915_gpu_3d_spot_light *spot_light,
    const struct i915_gpu_3d_texture *texture,
    uint32_t focal_length_px, uint32_t near_z, uint32_t color)
{
    struct i915_gpu_3d_light normalized_light;
    struct i915_gpu_3d_directional_light normalized_multi_lights[
        I915_GPU_3D_MAX_DIRECTIONAL_LIGHTS];
    struct i915_gpu_3d_vertex normalized_spot_direction;
    const struct i915_gpu_3d_light *active_light = light;
    int lighting_enabled = light != NULL || multi_light_count != 0U ||
        point_light != NULL || spot_light != NULL;
    uint32_t index;

    if (context == NULL || mesh == NULL || model == NULL || view == NULL ||
        mesh->vertices == NULL || mesh->indices == NULL ||
        mesh->vertex_count == 0U || mesh->triangle_count == 0U ||
        mesh->triangle_count > UINT32_MAX / 3U ||
        focal_length_px == 0U || near_z == 0U ||
        near_z > (uint32_t)INT32_MAX || near_z > GPU_3D_DEPTH_SCALE ||
        ((texture == NULL) != (mesh->vertex_uvs == NULL)) ||
        (texture != NULL &&
         (texture->pixels == NULL || texture->width == 0U ||
          texture->height == 0U ||
          texture->width > GPU_3D_MAX_DIMENSION ||
          texture->height > GPU_3D_MAX_DIMENSION ||
          texture->stride_pixels < texture->width ||
          (texture->filter != I915_GPU_3D_TEXTURE_NEAREST &&
           texture->filter != I915_GPU_3D_TEXTURE_BILINEAR) ||
          (texture->address_mode != I915_GPU_3D_TEXTURE_ADDRESS_CLAMP &&
           texture->address_mode != I915_GPU_3D_TEXTURE_ADDRESS_REPEAT) ||
          (texture->format != I915_GPU_3D_TEXTURE_XRGB8888 &&
           texture->format != I915_GPU_3D_TEXTURE_ARGB8888) ||
          (uint64_t)(texture->height - 1U) * texture->stride_pixels +
              texture->width > UINT32_MAX)) ||
        (lighting_enabled &&
         ((!smooth && mesh->triangle_normals == NULL) ||
          (smooth && (mesh->vertex_normals == NULL ||
                      (texture == NULL && mesh->vertex_colors == NULL))) ||
          (light != NULL && !gpu_3d_light_valid(light)))))
        return I915_GPU_3D_ERR_PARAM;
    if (specular_strength > 255U ||
        (multi_light_count == 0U && point_light == NULL &&
         spot_light == NULL &&
         specular_strength != 0U &&
         (light == NULL || !smooth || shininess == 0U || shininess > 32U)))
        return I915_GPU_3D_ERR_PARAM;
    if (multi_light_count != 0U &&
        (light != NULL || !smooth || texture == NULL ||
         multi_lights == NULL ||
         multi_light_count > I915_GPU_3D_MAX_DIRECTIONAL_LIGHTS ||
         multi_ambient > 255U || specular_strength > 255U ||
         shininess == 0U || shininess > 32U))
        return I915_GPU_3D_ERR_PARAM;
    if (point_light != NULL &&
        (!smooth || texture == NULL || light != NULL ||
         multi_light_count != 0U || point_light->range == 0U ||
         point_light->range > (uint32_t)INT32_MAX ||
         point_light->intensity > 255U || point_ambient > 255U ||
         point_ambient + point_light->intensity > 255U ||
         specular_strength > 255U || shininess == 0U || shininess > 32U))
        return I915_GPU_3D_ERR_PARAM;
    if (spot_light != NULL &&
        (!smooth || texture == NULL || light != NULL ||
         multi_light_count != 0U || point_light != NULL ||
         spot_light->range == 0U ||
         spot_light->range > (uint32_t)INT32_MAX ||
         spot_light->intensity > 255U || point_ambient > 255U ||
         point_ambient + spot_light->intensity > 255U ||
         spot_light->direction.x < -GPU_3D_NORMAL_SCALE ||
         spot_light->direction.x > GPU_3D_NORMAL_SCALE ||
         spot_light->direction.y < -GPU_3D_NORMAL_SCALE ||
         spot_light->direction.y > GPU_3D_NORMAL_SCALE ||
         spot_light->direction.z < -GPU_3D_NORMAL_SCALE ||
         spot_light->direction.z > GPU_3D_NORMAL_SCALE ||
         spot_light->inner_cosine > GPU_3D_NORMAL_SCALE ||
         spot_light->outer_cosine > GPU_3D_NORMAL_SCALE ||
         spot_light->inner_cosine < spot_light->outer_cosine ||
         specular_strength > 255U || shininess == 0U || shininess > 32U))
        return I915_GPU_3D_ERR_PARAM;
    if (!gpu_3d_context_valid(context))
        return I915_GPU_3D_ERR_STATE;
    if (light != NULL) {
        int result = gpu_3d_normalize(light->direction.x,
            light->direction.y, light->direction.z,
            &normalized_light.direction);

        if (result != I915_GPU_3D_OK)
            return result;
        normalized_light.ambient = light->ambient;
        normalized_light.diffuse = light->diffuse;
        active_light = &normalized_light;
    }
    if (spot_light != NULL) {
        int result = gpu_3d_normalize(spot_light->direction.x,
            spot_light->direction.y, spot_light->direction.z,
            &normalized_spot_direction);

        if (result != I915_GPU_3D_OK)
            return result;
    }
    if (multi_light_count != 0U) {
        uint32_t total_intensity = multi_ambient;

        for (index = 0U; index < multi_light_count; index++) {
            int result;

            if (multi_lights[index].intensity > 255U ||
                total_intensity + multi_lights[index].intensity > 255U ||
                multi_lights[index].direction.x < -GPU_3D_NORMAL_SCALE ||
                multi_lights[index].direction.x > GPU_3D_NORMAL_SCALE ||
                multi_lights[index].direction.y < -GPU_3D_NORMAL_SCALE ||
                multi_lights[index].direction.y > GPU_3D_NORMAL_SCALE ||
                multi_lights[index].direction.z < -GPU_3D_NORMAL_SCALE ||
                multi_lights[index].direction.z > GPU_3D_NORMAL_SCALE)
                return I915_GPU_3D_ERR_PARAM;
            result = gpu_3d_normalize(multi_lights[index].direction.x,
                multi_lights[index].direction.y,
                multi_lights[index].direction.z,
                &normalized_multi_lights[index].direction);
            if (result != I915_GPU_3D_OK)
                return result;
            normalized_multi_lights[index].intensity =
                multi_lights[index].intensity;
            total_intensity += multi_lights[index].intensity;
        }
    }
    for (index = 0U; index < mesh->triangle_count * 3U; index++) {
        struct i915_gpu_3d_vertex camera_vertex;
        int result;

        if (mesh->indices[index] >= mesh->vertex_count)
            return I915_GPU_3D_ERR_RANGE;
        result = i915_gpu_3d_transform_vertex(
            &mesh->vertices[mesh->indices[index]], model, view,
            &camera_vertex);
        if (result != I915_GPU_3D_OK)
            return result;
        if (texture != NULL &&
            texture->address_mode == I915_GPU_3D_TEXTURE_ADDRESS_CLAMP &&
            (mesh->vertex_uvs[mesh->indices[index]].u > GPU_3D_UV_SCALE ||
             mesh->vertex_uvs[mesh->indices[index]].v > GPU_3D_UV_SCALE))
            return I915_GPU_3D_ERR_RANGE;
    }
    if (lighting_enabled && smooth) {
        for (index = 0U; index < mesh->triangle_count * 3U; index++) {
            uint32_t vertex_index = mesh->indices[index];
            struct i915_gpu_3d_vertex camera_normal;
            int result = gpu_3d_transform_normal(
                &mesh->vertex_normals[vertex_index], model, view,
                &camera_normal);

            if (result != I915_GPU_3D_OK)
                return result;
        }
    } else if (lighting_enabled) {
        for (index = 0U; index < mesh->triangle_count; index++) {
            struct i915_gpu_3d_vertex camera_normal;
            int result = gpu_3d_transform_normal(
                &mesh->triangle_normals[index], model, view,
                &camera_normal);

            if (result != I915_GPU_3D_OK)
                return result;
        }
    }
    for (index = 0U; index < mesh->triangle_count; index++) {
        struct i915_gpu_3d_vertex camera[3];
        uint32_t vertex_colors[3];
        uint32_t vertex_specular[3] = {0U, 0U, 0U};
        uint32_t corner;
        uint32_t triangle_color = mesh->triangle_colors != NULL ?
            mesh->triangle_colors[index] : color;
        uint32_t material_alpha = triangle_color & 0xFF000000U;
        int result;

        if (light != NULL && !smooth) {
            struct i915_gpu_3d_vertex camera_normal;

            result = gpu_3d_transform_normal(
                &mesh->triangle_normals[index], model, view,
                &camera_normal);
            if (result != I915_GPU_3D_OK)
                return result;
            triangle_color = gpu_3d_shade_color(triangle_color,
                                                &camera_normal,
                                                active_light, NULL, 0U, 0U,
                                                NULL);
        }
        triangle_color = (triangle_color & 0x00FFFFFFU) | material_alpha;
        for (corner = 0U; corner < 3U; corner++) {
            uint32_t vertex_index = mesh->indices[index * 3U + corner];

            result = i915_gpu_3d_transform_vertex(
                &mesh->vertices[vertex_index], model, view,
                &camera[corner]);
            if (result != I915_GPU_3D_OK)
                return result;
            if (spot_light != NULL) {
                struct i915_gpu_3d_vertex camera_normal;

                result = gpu_3d_transform_normal(
                    &mesh->vertex_normals[vertex_index], model, view,
                    &camera_normal);
                if (result != I915_GPU_3D_OK)
                    return result;
                vertex_colors[corner] = gpu_3d_shade_color_spot(
                    &camera_normal, &camera[corner], point_ambient,
                    spot_light, &normalized_spot_direction,
                    specular_strength,
                    shininess, &vertex_specular[corner]);
            } else if (point_light != NULL) {
                struct i915_gpu_3d_vertex camera_normal;

                result = gpu_3d_transform_normal(
                    &mesh->vertex_normals[vertex_index], model, view,
                    &camera_normal);
                if (result != I915_GPU_3D_OK)
                    return result;
                vertex_colors[corner] = gpu_3d_shade_color_point(
                    &camera_normal, &camera[corner], point_ambient,
                    point_light, specular_strength, shininess,
                    &vertex_specular[corner]);
            } else if (multi_light_count != 0U) {
                struct i915_gpu_3d_vertex camera_normal;

                result = gpu_3d_transform_normal(
                    &mesh->vertex_normals[vertex_index], model, view,
                    &camera_normal);
                if (result != I915_GPU_3D_OK)
                    return result;
                vertex_colors[corner] = gpu_3d_shade_color_multilight(
                    0xFFFFFFFFU, &camera_normal, &camera[corner],
                    multi_ambient, normalized_multi_lights,
                    multi_light_count, specular_strength, shininess,
                    &vertex_specular[corner]);
            } else if (light != NULL && smooth) {
                struct i915_gpu_3d_vertex camera_normal;

                result = gpu_3d_transform_normal(
                    &mesh->vertex_normals[vertex_index], model, view,
                    &camera_normal);
                if (result != I915_GPU_3D_OK)
                    return result;
                vertex_colors[corner] = gpu_3d_shade_color(
                    texture != NULL ? 0xFFFFFFFFU :
                        mesh->vertex_colors[vertex_index], &camera_normal,
                    active_light, &camera[corner], specular_strength,
                    shininess, specular_strength != 0U ?
                        &vertex_specular[corner] : NULL);
            } else {
                vertex_colors[corner] = triangle_color;
            }
            vertex_colors[corner] =
                (vertex_colors[corner] & 0x00FFFFFFU) |
                ((mesh->vertex_colors != NULL ?
                    (mesh->vertex_colors[vertex_index] >> 24) : 255U)
                    << 24);
        }
        {
            struct i915_gpu_3d_uv triangle_uvs[3];
            const struct i915_gpu_3d_uv *active_uvs = NULL;

            if (texture != NULL) {
                for (corner = 0U; corner < 3U; corner++)
                    triangle_uvs[corner] =
                        mesh->vertex_uvs[mesh->indices[index * 3U +
                                                       corner]];
                active_uvs = triangle_uvs;
            }
            result = gpu_3d_draw_triangle_colored(context, &camera[0],
                &camera[1], &camera[2], vertex_colors, vertex_specular,
                active_uvs, texture,
                texture != NULL && mesh->triangle_colors == NULL ?
                    0xFFFFFFFFU : triangle_color,
                texture != NULL && lighting_enabled,
                focal_length_px, near_z);
        }
        if (result != I915_GPU_3D_OK)
            return result;
    }
    return I915_GPU_3D_OK;
}

int i915_gpu_3d_draw_mesh(struct i915_gpu_3d_context *context,
                          const struct i915_gpu_3d_mesh *mesh,
                          const struct i915_gpu_3d_matrix *model,
                          const struct i915_gpu_3d_matrix *view,
                          uint32_t focal_length_px, uint32_t near_z,
                          uint32_t color)
{
    return gpu_3d_draw_mesh_internal(context, mesh, model, view, NULL, 0,
                                     0U, 0U, 0U, NULL, 0U, 0U, NULL, NULL,
                                     NULL,
                                     focal_length_px, near_z, color);
}

int i915_gpu_3d_draw_mesh_lit(struct i915_gpu_3d_context *context,
                              const struct i915_gpu_3d_mesh *mesh,
                              const struct i915_gpu_3d_matrix *model,
                              const struct i915_gpu_3d_matrix *view,
                              const struct i915_gpu_3d_light *light,
                              uint32_t focal_length_px, uint32_t near_z,
                              uint32_t color)
{
    if (light == NULL)
        return I915_GPU_3D_ERR_PARAM;
    return gpu_3d_draw_mesh_internal(context, mesh, model, view, light, 0,
                                     0U, 0U, 0U, NULL, 0U, 0U, NULL, NULL,
                                     NULL,
                                     focal_length_px, near_z, color);
}

int i915_gpu_3d_draw_mesh_smooth(
    struct i915_gpu_3d_context *context,
    const struct i915_gpu_3d_mesh *mesh,
    const struct i915_gpu_3d_matrix *model,
    const struct i915_gpu_3d_matrix *view,
    const struct i915_gpu_3d_light *light,
    uint32_t focal_length_px, uint32_t near_z)
{
    if (light == NULL)
        return I915_GPU_3D_ERR_PARAM;
    return gpu_3d_draw_mesh_internal(context, mesh, model, view, light, 1,
                                     0U, 0U, 0U, NULL, 0U, 0U, NULL, NULL,
                                     NULL,
                                     focal_length_px, near_z, 0U);
}

int i915_gpu_3d_draw_mesh_textured(
    struct i915_gpu_3d_context *context,
    const struct i915_gpu_3d_mesh *mesh,
    const struct i915_gpu_3d_matrix *model,
    const struct i915_gpu_3d_matrix *view,
    uint32_t focal_length_px, uint32_t near_z)
{
    if (mesh == NULL || mesh->texture == NULL || mesh->vertex_uvs == NULL)
        return I915_GPU_3D_ERR_PARAM;
    return gpu_3d_draw_mesh_internal(context, mesh, model, view, NULL, 0,
                                     0U, 0U, 0U, NULL, 0U, 0U, NULL,
                                     NULL, mesh->texture,
                                     focal_length_px, near_z, 0U);
}

int i915_gpu_3d_draw_mesh_textured_lit(
    struct i915_gpu_3d_context *context,
    const struct i915_gpu_3d_mesh *mesh,
    const struct i915_gpu_3d_matrix *model,
    const struct i915_gpu_3d_matrix *view,
    const struct i915_gpu_3d_light *light,
    uint32_t focal_length_px, uint32_t near_z)
{
    if (mesh == NULL || mesh->texture == NULL || mesh->vertex_uvs == NULL ||
        mesh->vertex_normals == NULL || light == NULL)
        return I915_GPU_3D_ERR_PARAM;
    return gpu_3d_draw_mesh_internal(context, mesh, model, view, light, 1,
                                     0U, 0U, 0U, NULL, 0U, 0U, NULL,
                                     NULL, mesh->texture,
                                     focal_length_px, near_z, 0U);
}

int i915_gpu_3d_draw_mesh_textured_specular(
    struct i915_gpu_3d_context *context,
    const struct i915_gpu_3d_mesh *mesh,
    const struct i915_gpu_3d_matrix *model,
    const struct i915_gpu_3d_matrix *view,
    const struct i915_gpu_3d_light *light, uint32_t specular_strength,
    uint32_t shininess, uint32_t focal_length_px, uint32_t near_z)
{
    if (mesh == NULL || mesh->texture == NULL || mesh->vertex_uvs == NULL ||
        mesh->vertex_normals == NULL || light == NULL ||
        specular_strength > 255U || shininess == 0U || shininess > 32U)
        return I915_GPU_3D_ERR_PARAM;
    return gpu_3d_draw_mesh_internal(context, mesh, model, view, light, 1,
                                     specular_strength, shininess,
                                     0U, NULL, 0U, 0U, NULL, NULL,
                                     mesh->texture,
                                     focal_length_px, near_z, 0U);
}

int i915_gpu_3d_draw_mesh_textured_multilight_specular(
    struct i915_gpu_3d_context *context,
    const struct i915_gpu_3d_mesh *mesh,
    const struct i915_gpu_3d_matrix *model,
    const struct i915_gpu_3d_matrix *view, uint32_t ambient,
    const struct i915_gpu_3d_directional_light *lights,
    uint32_t light_count, uint32_t specular_strength, uint32_t shininess,
    uint32_t focal_length_px, uint32_t near_z)
{
    if (mesh == NULL || mesh->texture == NULL || mesh->vertex_uvs == NULL ||
        mesh->vertex_normals == NULL || lights == NULL ||
        light_count == 0U ||
        light_count > I915_GPU_3D_MAX_DIRECTIONAL_LIGHTS ||
        specular_strength > 255U || shininess == 0U || shininess > 32U)
        return I915_GPU_3D_ERR_PARAM;
    return gpu_3d_draw_mesh_internal(context, mesh, model, view, NULL, 1,
                                     specular_strength, shininess, ambient,
                                     lights, light_count, 0U, NULL,
                                     NULL, mesh->texture,
                                     focal_length_px, near_z, 0U);
}

int i915_gpu_3d_draw_mesh_textured_point_specular(
    struct i915_gpu_3d_context *context,
    const struct i915_gpu_3d_mesh *mesh,
    const struct i915_gpu_3d_matrix *model,
    const struct i915_gpu_3d_matrix *view, uint32_t ambient,
    const struct i915_gpu_3d_point_light *light,
    uint32_t specular_strength, uint32_t shininess,
    uint32_t focal_length_px, uint32_t near_z)
{
    if (mesh == NULL || mesh->texture == NULL || mesh->vertex_uvs == NULL ||
        mesh->vertex_normals == NULL || light == NULL)
        return I915_GPU_3D_ERR_PARAM;
    return gpu_3d_draw_mesh_internal(context, mesh, model, view, NULL, 1,
                                     specular_strength, shininess, 0U, NULL,
                                     0U, ambient, light, NULL, mesh->texture,
                                     focal_length_px, near_z, 0U);
}

int i915_gpu_3d_draw_mesh_textured_spot_specular(
    struct i915_gpu_3d_context *context,
    const struct i915_gpu_3d_mesh *mesh,
    const struct i915_gpu_3d_matrix *model,
    const struct i915_gpu_3d_matrix *view, uint32_t ambient,
    const struct i915_gpu_3d_spot_light *light,
    uint32_t specular_strength, uint32_t shininess,
    uint32_t focal_length_px, uint32_t near_z)
{
    if (mesh == NULL || mesh->texture == NULL || mesh->vertex_uvs == NULL ||
        mesh->vertex_normals == NULL || light == NULL)
        return I915_GPU_3D_ERR_PARAM;
    return gpu_3d_draw_mesh_internal(context, mesh, model, view, NULL, 1,
                                     specular_strength, shininess, 0U, NULL,
                                     0U, ambient, NULL, light,
                                     mesh->texture, focal_length_px, near_z,
                                     0U);
}
