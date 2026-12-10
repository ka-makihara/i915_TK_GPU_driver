#ifndef I915_TKERNEL_3D_FRAME_H
#define I915_TKERNEL_3D_FRAME_H

#include "i915_tkernel_3d_config.h"
#include <stdint.h>

#if GPU_TEST_3D_RCS_RUNTIME_MESH_CLIP
struct i915_tkernel_3d_camera_vertex {
    int32_t x, y, z;
    uint32_t rgb8;
};
#endif

#if GPU_TEST_3D_RCS_CAMERA_FRAME_API
#define I915_TKERNEL_3D_FRAME_MAX_TRIANGLES 1024U

struct i915_tkernel_3d_transform {
    int32_t linear_q16[3][3];
    int32_t translate[3];
};

enum i915_tkernel_3d_axis {
    I915_TKERNEL_3D_AXIS_X = 0,
    I915_TKERNEL_3D_AXIS_Y = 1,
    I915_TKERNEL_3D_AXIS_Z = 2
};

/* CPU-only constructors. Output must be 4-byte aligned and not accessed
 * concurrently. On invalid input, output is unchanged and an error is logged.
 * Translation is in coordinate units, not Q16.16; its full int32 range is
 * accepted but transformed vertices remain subject to the range checks below.
 * Rotation is right-handed around the origin; cosine and sine are caller-
 * supplied Q16.16 values in [-65536,65536]. Their normalization is not
 * checked, so approximate or non-unit inputs can scale as well as rotate.
 * Rotation initializes translation to zero. Scale creates a diagonal matrix
 * from signed Q16.16 factors over the full int32 range; negative factors
 * reflect and zero collapses that axis. Scale also initializes translation
 * to zero. No GPU operation is performed. */
int i915_tkernel_3d_transform_make_translation(
    struct i915_tkernel_3d_transform *output, int32_t x, int32_t y, int32_t z);
int i915_tkernel_3d_transform_make_rotation(
    struct i915_tkernel_3d_transform *output, enum i915_tkernel_3d_axis axis,
    int32_t cosine_q16, int32_t sine_q16);
int i915_tkernel_3d_transform_make_scale(
    struct i915_tkernel_3d_transform *output,
    int32_t x_q16, int32_t y_q16, int32_t z_q16);

/* CPU-only affine transform: out = linear_q16 * in / 65536 + translate.
 * Division truncates toward zero. Coordinates before and after the transform
 * must be in [-1000000,1000000]; colors are copied unchanged. Count is
 * 1..65536. Input and output may be identical, but may not partially overlap;
 * the transform must not overlap output. Arrays and transform require 4-byte
 * alignment; the caller must not modify input or transform, or access output,
 * concurrently. On invalid input with these preconditions satisfied,
 * output is unchanged and a negative error is returned. No GPU operation,
 * driver initialization, resource release, or synchronization is performed. */
int i915_tkernel_3d_transform_vertices(
    const struct i915_tkernel_3d_transform *transform,
    const struct i915_tkernel_3d_camera_vertex *input,
    struct i915_tkernel_3d_camera_vertex *output, uint32_t count);

/* Apply model then view, with the same rounding and coordinate range checks
 * after each step as two transform_vertices calls. No intermediate array is
 * required. Both transforms must not overlap output. All other alignment,
 * aliasing, concurrency and unchanged-on-invalid-input rules above apply. */
int i915_tkernel_3d_transform_model_view_vertices(
    const struct i915_tkernel_3d_transform *model,
    const struct i915_tkernel_3d_transform *view,
    const struct i915_tkernel_3d_camera_vertex *input,
    struct i915_tkernel_3d_camera_vertex *output, uint32_t count);

/* Experimental single-owner frame session. Call i915_gpu_drv_init() on a
 * fresh driver, but do not start its display before session_begin.
 * i915_gpu_lib_init() starts the display and is not compatible with begin.
 * session_begin initializes the GPU and starts a black display. Each frame
 * consists of begin, one or more synchronous draw calls, and end, which
 * displays the verified result once. session_end displays black. Do not mix
 * with the stream API or any other GPU operation; calls must not overlap.
 * Draw accepts up to 65536 vertices indexed by uint16_t, with at most 1024
 * visible triangles after clipping per draw and per frame. Camera-space XYZ
 * are integers in [-1000000,1000000]; positive Z is visible. focal_pixels is
 * 1..512, near_z is 1..1000000, rgb8 is 0x000000..0xFFFFFF, and each
 * triangle has one RGB color. Projection is around (256,256); projected XY
 * outside [-512,1024] is rejected. Vertex and index arrays require 4-byte
 * and 2-byte alignment respectively.
 * A draw producing no visible triangles is rejected. Input arrays must not
 * change during the call. Invalid input or capacity overflow is rejected
 * before that draw submits.
 * With GPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED=1, draw instead records projected
 * triangles and end submits the combined list in chunks of at most 12; with
 * GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT=1 it submits the combined list
 * once, up to 1024 triangles. Without deferred mode, draw submits in chunks
 * of at most 12.
 * Input or capacity rejection leaves previously recorded triangles intact.
 * GPU failures in deferred mode are reported by end rather than draw.
 * GPU/preparation/presentation failures are terminal; once DMA mapping is
 * attempted, driver init/shutdown are blocked even on failure. Backing is
 * retained until UserVM shutdown and external GPU recovery. Empty frames are rejected.
 * Only dedicated fixtures have been verified on hardware, not arbitrary
 * meshes. The 512x512 output is checked against an ideal full-pixel oracle. */
int i915_tkernel_3d_camera_frame_session_begin(void);
int i915_tkernel_3d_camera_frame_begin(void);
int i915_tkernel_3d_camera_frame_draw(
    const struct i915_tkernel_3d_camera_vertex *vertices, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count,
    uint32_t focal_pixels, uint32_t near_z);

/* Transform one model into caller-owned scratch, then draw it in the current
 * frame. scratch_count is in vertices and must be at least vertex_count.
 * The transform API's alignment, aliasing and concurrency rules apply;
 * scratch may equal vertices, but must not overlap indices. Indices must stay
 * unchanged throughout the call. A transform error leaves scratch unchanged;
 * a later draw rejection can leave transformed vertices in scratch. The draw
 * API's state, validation, failure and resource-retention rules still apply. */
int i915_tkernel_3d_camera_frame_draw_model(
    const struct i915_tkernel_3d_transform *model,
    const struct i915_tkernel_3d_transform *view,
    const struct i915_tkernel_3d_camera_vertex *vertices, uint32_t vertex_count,
    struct i915_tkernel_3d_camera_vertex *scratch, uint32_t scratch_count,
    const uint16_t *indices, uint32_t index_count,
    uint32_t focal_pixels, uint32_t near_z);
int i915_tkernel_3d_camera_frame_end(void);
int i915_tkernel_3d_camera_frame_session_end(void);
#endif

#endif
