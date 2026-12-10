#ifndef I915_GPU_3D_H
#define I915_GPU_3D_H

#include <stdint.h>

enum i915_gpu_3d_result {
    I915_GPU_3D_OK = 0,
    I915_GPU_3D_ERR_PARAM = -1,
    I915_GPU_3D_ERR_STATE = -2,
    I915_GPU_3D_ERR_RANGE = -3
};

struct i915_gpu_3d_vertex {
    int32_t x;
    int32_t y;
    int32_t z;
};

struct i915_gpu_3d_matrix {
    /* Row-major 3x4 affine transform; every element is signed Q16.16. */
    int32_t m[3][4];
};

struct i915_gpu_3d_uv {
    /* Texture coordinates in unsigned Q16.16; clamp mode limits them to 0..1. */
    uint32_t u;
    uint32_t v;
};

enum i915_gpu_3d_texture_filter {
    I915_GPU_3D_TEXTURE_NEAREST = 0,
    I915_GPU_3D_TEXTURE_BILINEAR = 1
};

enum i915_gpu_3d_texture_address_mode {
    I915_GPU_3D_TEXTURE_ADDRESS_CLAMP = 0,
    I915_GPU_3D_TEXTURE_ADDRESS_REPEAT = 1
};

enum i915_gpu_3d_texture_format {
    I915_GPU_3D_TEXTURE_XRGB8888 = 0,
    I915_GPU_3D_TEXTURE_ARGB8888 = 1
};

enum i915_gpu_3d_blend_mode {
    I915_GPU_3D_BLEND_NONE = 0,
    I915_GPU_3D_BLEND_ALPHA = 1
};

enum i915_gpu_3d_cull_mode {
    I915_GPU_3D_CULL_NONE = 0,
    I915_GPU_3D_CULL_BACK = 1,
    I915_GPU_3D_CULL_FRONT = 2
};

enum i915_gpu_3d_projection {
    I915_GPU_3D_PROJECTION_PERSPECTIVE = 0,
    I915_GPU_3D_PROJECTION_ORTHOGRAPHIC = 1
};

struct i915_gpu_3d_texture {
    /* Caller-owned XRGB8888 or ARGB8888 texels; stride is measured in pixels. */
    const uint32_t *pixels;
    uint32_t width;
    uint32_t height;
    uint32_t stride_pixels;
    enum i915_gpu_3d_texture_filter filter;
    enum i915_gpu_3d_texture_address_mode address_mode;
    enum i915_gpu_3d_texture_format format;
};

struct i915_gpu_3d_mesh {
    const struct i915_gpu_3d_vertex *vertices;
    uint32_t vertex_count;
    /* Per-triangle material colors/tints and normals for flat lighting. */
    const uint32_t *indices;
    uint32_t triangle_count;
    const uint32_t *triangle_colors;
    const struct i915_gpu_3d_vertex *triangle_normals;
    /* Optional per-vertex material colors/opacity and signed Q15 normals. */
    const uint32_t *vertex_colors;
    const struct i915_gpu_3d_vertex *vertex_normals;
    /* Set both for texture mapping; the texture selects filtering/addressing. */
    const struct i915_gpu_3d_uv *vertex_uvs;
    const struct i915_gpu_3d_texture *texture;
};

struct i915_gpu_3d_light {
    /* Direction toward the light in camera space, signed Q15. */
    struct i915_gpu_3d_vertex direction;
    /* 0..255 intensity terms; ambient + diffuse must not exceed 255. */
    uint32_t ambient;
    uint32_t diffuse;
};

#define I915_GPU_3D_MAX_DIRECTIONAL_LIGHTS 4U

struct i915_gpu_3d_directional_light {
    /* Direction toward the light in camera space, signed Q15. */
    struct i915_gpu_3d_vertex direction;
    /* Diffuse and specular intensity, 0..255. */
    uint32_t intensity;
};

struct i915_gpu_3d_point_light {
    /* Position in camera space, in the same units as mesh vertices. */
    struct i915_gpu_3d_vertex position;
    /* Linear attenuation reaches zero at this distance; must be nonzero. */
    uint32_t range;
    /* Maximum diffuse intensity, 0..255. */
    uint32_t intensity;
};

struct i915_gpu_3d_spot_light {
    /* Position and emitting direction are in camera space. */
    struct i915_gpu_3d_vertex position;
    struct i915_gpu_3d_vertex direction;
    /* Linear range attenuation; must be nonzero. */
    uint32_t range;
    uint32_t intensity;
    /* Cosine cutoffs in unsigned Q15; inner_cosine >= outer_cosine. */
    uint32_t inner_cosine;
    uint32_t outer_cosine;
};

struct i915_gpu_3d_fog {
    /* Camera-space distance interval over which fog reaches full strength. */
    uint32_t start_distance;
    uint32_t end_distance;
    /* XRGB8888 fog color. */
    uint32_t color;
};

struct i915_gpu_3d_context {
    uint32_t *color_buffer;
    uint32_t *depth_buffer;
    uint32_t width;
    uint32_t height;
    struct i915_gpu_3d_fog fog;
    int fog_enabled;
    enum i915_gpu_3d_cull_mode cull_mode;
    enum i915_gpu_3d_projection projection;
    enum i915_gpu_3d_blend_mode blend_mode;
    uint32_t orthographic_vertical_span;
};

/*
 * Initializes non-overlapping caller-owned XRGB8888 and uint32 inverse-depth
 * buffers. Camera-space coordinates use positive Z, with near_z > 0.
 */
int i915_gpu_3d_init(struct i915_gpu_3d_context *context,
                     uint32_t *color_buffer, uint32_t *depth_buffer,
                     uint32_t width, uint32_t height);
int i915_gpu_3d_clear(struct i915_gpu_3d_context *context,
                      uint32_t color);
/* Pass NULL to disable fog; otherwise start_distance must be < end_distance. */
int i915_gpu_3d_set_fog(struct i915_gpu_3d_context *context,
                        const struct i915_gpu_3d_fog *fog);
/*
 * Enables alpha blending for triangles, lines, and meshes. The submitted
 * triangle or
 * Mesh vertex_colors alpha modulates the material opacity per vertex.
 * Textures further modulate it with ARGB8888 texel alpha. Blended fragments
 * are depth-tested but do not write depth. Lines use the color alpha for
 * blending, but do not write depth.
 */
int i915_gpu_3d_set_blend_mode(struct i915_gpu_3d_context *context,
                               enum i915_gpu_3d_blend_mode mode);
/*
 * Counterclockwise winding in camera space is front-facing. The default is
 * I915_GPU_3D_CULL_NONE.
 */
int i915_gpu_3d_set_cull_mode(struct i915_gpu_3d_context *context,
                              enum i915_gpu_3d_cull_mode mode);
/*
 * Orthographic vertical span is measured in camera-space units; zero selects
 * perspective mode. focal_length_px remains required by draw calls but is
 * ignored for orthographic projection. The initial mode is perspective.
 */
int i915_gpu_3d_set_projection(struct i915_gpu_3d_context *context,
                               enum i915_gpu_3d_projection projection,
                               uint32_t orthographic_vertical_span);
void i915_gpu_3d_matrix_identity(struct i915_gpu_3d_matrix *matrix);
/*
 * Composes two row-major affine matrices in signed Q16.16. The result is
 * left * right, so right is applied first. Inputs may alias output; on
 * invalid arguments or arithmetic overflow, output is unchanged.
 */
int i915_gpu_3d_matrix_multiply(
    const struct i915_gpu_3d_matrix *left,
    const struct i915_gpu_3d_matrix *right,
    struct i915_gpu_3d_matrix *output);
int i915_gpu_3d_transform_vertex(
    const struct i915_gpu_3d_vertex *vertex,
    const struct i915_gpu_3d_matrix *model,
    const struct i915_gpu_3d_matrix *view,
    struct i915_gpu_3d_vertex *camera_vertex);
/*
 * Clips against the near plane and viewport, perspective-projects the
 * triangle, and rasterizes its flat color with a perspective-correct depth
 * test. focal_length_px is in pixels and ignored for orthographic projection;
 * x/y/z share the same camera-space unit.
 */
int i915_gpu_3d_draw_triangle(struct i915_gpu_3d_context *context,
                              const struct i915_gpu_3d_vertex *a,
                              const struct i915_gpu_3d_vertex *b,
                              const struct i915_gpu_3d_vertex *c,
                              uint32_t focal_length_px, uint32_t near_z,
                              uint32_t color);
int i915_gpu_3d_draw_line(struct i915_gpu_3d_context *context,
                          const struct i915_gpu_3d_vertex *a,
                          const struct i915_gpu_3d_vertex *b,
                          uint32_t focal_length_px, uint32_t near_z,
                          uint32_t color);
int i915_gpu_3d_draw_mesh(struct i915_gpu_3d_context *context,
                          const struct i915_gpu_3d_mesh *mesh,
                          const struct i915_gpu_3d_matrix *model,
                          const struct i915_gpu_3d_matrix *view,
                          uint32_t focal_length_px, uint32_t near_z,
                          uint32_t color);
/* Applies flat directional diffuse shading to per-triangle material colors. */
int i915_gpu_3d_draw_mesh_lit(struct i915_gpu_3d_context *context,
                              const struct i915_gpu_3d_mesh *mesh,
                              const struct i915_gpu_3d_matrix *model,
                              const struct i915_gpu_3d_matrix *view,
                              const struct i915_gpu_3d_light *light,
                              uint32_t focal_length_px, uint32_t near_z,
                              uint32_t color);
/* Perspective-correctly interpolates per-vertex lit material colors. */
int i915_gpu_3d_draw_mesh_smooth(
    struct i915_gpu_3d_context *context,
    const struct i915_gpu_3d_mesh *mesh,
    const struct i915_gpu_3d_matrix *model,
    const struct i915_gpu_3d_matrix *view,
    const struct i915_gpu_3d_light *light,
    uint32_t focal_length_px, uint32_t near_z);
/*
 * Draws an indexed mesh with perspective-correct normalized UV coordinates
 * and the texture's nearest or bilinear filter. Texture coordinates clamp or
 * repeat on both axes according to address_mode. ARGB8888 alpha participates
 * in blending when enabled. Textured output is unlit.
 */
int i915_gpu_3d_draw_mesh_textured(
    struct i915_gpu_3d_context *context,
    const struct i915_gpu_3d_mesh *mesh,
    const struct i915_gpu_3d_matrix *model,
    const struct i915_gpu_3d_matrix *view,
    uint32_t focal_length_px, uint32_t near_z);
/* Applies perspective-correct per-vertex ambient and diffuse lighting. */
int i915_gpu_3d_draw_mesh_textured_lit(
    struct i915_gpu_3d_context *context,
    const struct i915_gpu_3d_mesh *mesh,
    const struct i915_gpu_3d_matrix *model,
    const struct i915_gpu_3d_matrix *view,
    const struct i915_gpu_3d_light *light,
    uint32_t focal_length_px, uint32_t near_z);
/* Adds a perspective-correct Blinn-Phong highlight to a lit texture. */
int i915_gpu_3d_draw_mesh_textured_specular(
    struct i915_gpu_3d_context *context,
    const struct i915_gpu_3d_mesh *mesh,
    const struct i915_gpu_3d_matrix *model,
    const struct i915_gpu_3d_matrix *view,
    const struct i915_gpu_3d_light *light, uint32_t specular_strength,
    uint32_t shininess, uint32_t focal_length_px, uint32_t near_z);
/* Combines up to four directional lights with one ambient term. */
int i915_gpu_3d_draw_mesh_textured_multilight_specular(
    struct i915_gpu_3d_context *context,
    const struct i915_gpu_3d_mesh *mesh,
    const struct i915_gpu_3d_matrix *model,
    const struct i915_gpu_3d_matrix *view, uint32_t ambient,
    const struct i915_gpu_3d_directional_light *lights,
    uint32_t light_count, uint32_t specular_strength, uint32_t shininess,
    uint32_t focal_length_px, uint32_t near_z);
/* Applies range-attenuated point lighting and perspective-correct highlights. */
int i915_gpu_3d_draw_mesh_textured_point_specular(
    struct i915_gpu_3d_context *context,
    const struct i915_gpu_3d_mesh *mesh,
    const struct i915_gpu_3d_matrix *model,
    const struct i915_gpu_3d_matrix *view, uint32_t ambient,
    const struct i915_gpu_3d_point_light *light,
    uint32_t specular_strength, uint32_t shininess,
    uint32_t focal_length_px, uint32_t near_z);
/* Adds a smooth cone falloff to the range-attenuated point-light API. */
int i915_gpu_3d_draw_mesh_textured_spot_specular(
    struct i915_gpu_3d_context *context,
    const struct i915_gpu_3d_mesh *mesh,
    const struct i915_gpu_3d_matrix *model,
    const struct i915_gpu_3d_matrix *view, uint32_t ambient,
    const struct i915_gpu_3d_spot_light *light,
    uint32_t specular_strength, uint32_t shininess,
    uint32_t focal_length_px, uint32_t near_z);

#endif
