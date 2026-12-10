#include <tk/tkernel.h>
#include "i915_gpu_drv.h"
#include "i915_gpu_engine.h"
#include "i915_tkernel_3d_frame.h"

#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE
extern void cst_puts(const char *text);

#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TIMING
struct acrn_3d_app_timing {
    uint64_t transform, record, present;
};

static uint64_t acrn_3d_app_timestamp(void)
{
    uint32_t lo, hi;
    __asm__ __volatile__("lfence\n\trdtsc\n\tlfence"
                         : "=a"(lo), "=d"(hi) : : "memory");
    return ((uint64_t)hi << 32) | lo;
}

static void acrn_3d_app_timing_hex(uint64_t value)
{
    static const char digits[] = "0123456789ABCDEF";
    char text[17];
    uint32_t i;
    for (i = 0U; i < 16U; i++)
        text[i] = digits[(value >> (60U - 4U * i)) & 15U];
    text[16] = '\0';
    cst_puts(text);
}

#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TSC_ANCHORS
static void acrn_3d_app_timing_anchor(uint32_t index, uint64_t value)
{
    cst_puts("I915_3D_APP: FRAME_TSC_ANCHOR_V1: index=0x");
    acrn_3d_app_timing_hex(index);
    cst_puts(" tsc=0x");
    acrn_3d_app_timing_hex(value);
    cst_puts("\r\n");
}
#endif

static void acrn_3d_app_timing_report(
    const struct acrn_3d_app_timing *samples)
{
    uint32_t i;
    cst_puts("I915_3D_APP: FRAME_TSC_V1: raw TSC ticks, not GPU time\r\n");
    for (i = 0U; i < 16U; i++) {
        cst_puts("I915_3D_APP: FRAME_TSC_V1: frame=0x");
        acrn_3d_app_timing_hex(i);
        cst_puts(" transform=0x");
        acrn_3d_app_timing_hex(samples[i].transform);
        cst_puts(" record=0x");
        acrn_3d_app_timing_hex(samples[i].record);
        cst_puts(" present=0x");
        acrn_3d_app_timing_hex(samples[i].present);
        cst_puts("\r\n");
    }
}
#endif

#if GPU_TEST_3D_DMA_PFE_OBSERVE
#include "i915_dma_pfe_validation.h"

static void acrn_3d_app_pfe_value(const char *name, uint32_t value)
{
    static const char digits[] = "0123456789ABCDEF";
    char text[11];
    uint32_t i;
    text[0] = '0';
    text[1] = 'x';
    for (i = 0U; i < 8U; i++)
        text[i + 2U] = digits[(value >> (28U - 4U * i)) & 15U];
    text[10] = '\0';
    cst_puts(name);
    cst_puts(text);
    cst_puts("\r\n");
}

static int acrn_3d_app_observe_pfe(void)
{
    I915_DMA_PFE_INFO info;
    ER result = i915_dma_pfe_ref(&info);
    if (result != E_OK) {
        cst_puts("I915_3D_APP: ERROR: DMA PFE observation failed; no GPU init\r\n");
        return result;
    }
    if (!i915_dma_pfe_info_valid(&info)) {
        cst_puts("I915_3D_APP: ERROR: invalid DMA PFE observation; no GPU init\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    cst_puts("I915_3D_APP: DMA_PFE_OBSERVATION_V1: OS classification only; NOT release proof\r\n");
    acrn_3d_app_pfe_value("I915_3D_APP: DMA PFE observed=", info.observed);
    acrn_3d_app_pfe_value("I915_3D_APP: DMA PFE managed=", info.managed);
    acrn_3d_app_pfe_value("I915_3D_APP: DMA PFE first managed=", info.first_managed);
    acrn_3d_app_pfe_value("I915_3D_APP: DMA PFE last managed=", info.last_managed);
    if (info.managed != 0U) {
        cst_puts("I915_3D_APP: ERROR: managed DMA pages; no GPU init\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    return 0;
}
#endif

#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION && \
    GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE != 2 && \
    GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE != 3
static int acrn_3d_app_motion(void)
{
    static const struct i915_tkernel_3d_camera_vertex near_model[4] = {
        {0, -48, -64, 0xE04020U}, {0, -48, 64, 0xE04020U},
        {0, 48, 64, 0xE04020U}, {0, 48, -64, 0xE04020U}
    };
    static const struct i915_tkernel_3d_camera_vertex far_model[4] = {
        {-192, -128, 0, 0x20A0E0U}, {192, -128, 0, 0x20A0E0U},
        {192, 128, 0, 0x20A0E0U}, {-192, 128, 0, 0x20A0E0U}
    };
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE
    struct i915_tkernel_3d_transform far_pose, near_pose, view;
#else
    static const struct i915_tkernel_3d_transform far_pose = {
        {{65536, 0, 0}, {0, 65536, 0}, {0, 0, 65536}},
        {0, 0, GPU_TEST_3D_RCS_CAMERA_FRAME_APP_MODEL_DRAW ? 256 : 512}
    };
    struct i915_tkernel_3d_transform near_pose = {
        {{0, 0, 65536}, {0, 65536, 0}, {-65536, 0, 0}}, {0, 0, 0}
    };
    static const struct i915_tkernel_3d_transform view = {
        {{65536, 0, 0}, {0, 65536, 0}, {0, 0, 65536}}, {0, 0, 256}
    };
#endif
    static const uint16_t indices[6] = {0U, 1U, 2U, 0U, 2U, 3U};
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_MODEL_DRAW
    struct i915_tkernel_3d_camera_vertex scratch[4];
#else
    struct i915_tkernel_3d_camera_vertex near_camera[4], far_camera[4];
#endif
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TIMING
    static struct acrn_3d_app_timing samples[16];
    uint64_t t0, t1, t2, t3;
#endif
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TSC_ANCHORS
    uint64_t anchor0, anchor1, previous_tsc;
#endif
    uint32_t frame;
    int result;

#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE
    result = i915_tkernel_3d_transform_make_translation(&far_pose, 0, 0, 256);
    if (result == 0)
        result = i915_tkernel_3d_transform_make_rotation(
            &near_pose, I915_TKERNEL_3D_AXIS_Y, 0, 65536);
    if (result == 0)
        result = i915_tkernel_3d_transform_make_translation(&view, 0, 0, 256);
    if (result != 0)
        return result;
    cst_puts("I915_3D_APP: POSE_HELPERS_V1: matrices ready\r\n");
#endif
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_MODEL_DRAW
    cst_puts("I915_3D_APP: MODEL_DRAW_V1: sixteen frames\r\n");
    result = i915_tkernel_3d_camera_frame_session_begin();
#else
    result = i915_tkernel_3d_transform_vertices(&far_pose, far_model, far_camera, 4U);
    if (result != 0)
        return result;
    cst_puts("I915_3D_APP: MODEL_VIEW_V2: sixteen frames\r\n");
    result = i915_tkernel_3d_camera_frame_session_begin();
#endif
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TSC_ANCHORS
    if (result == 0) {
        anchor0 = acrn_3d_app_timestamp();
        previous_tsc = anchor0;
        acrn_3d_app_timing_anchor(0U, anchor0);
    }
#endif
    for (frame = 0U; result == 0 && frame < 16U; frame++) {
        near_pose.translate[0] = (int32_t)((frame % 2U) * 32U);
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_MODEL_DRAW
        result = i915_tkernel_3d_camera_frame_begin();
        if (result == 0)
            result = i915_tkernel_3d_camera_frame_draw_model(
                frame % 2U ? &near_pose : &far_pose,
                &view,
                frame % 2U ? near_model : far_model, 4U, scratch, 4U,
                indices, 6U, 256U, 96U);
        if (result == 0)
            result = i915_tkernel_3d_camera_frame_draw_model(
                frame % 2U ? &far_pose : &near_pose,
                &view,
                frame % 2U ? far_model : near_model, 4U, scratch, 4U,
                indices, 6U, 256U, 96U);
#else
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TIMING
        t0 = acrn_3d_app_timestamp();
#endif
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TSC_ANCHORS
        if (t0 <= previous_tsc) {
            cst_puts("I915_3D_APP: ERROR: invalid frame TSC sequence; no retry\r\n");
            result = I915_GPU_ENGINE_ERR_OS;
            break;
        }
#endif
        result = i915_tkernel_3d_transform_model_view_vertices(
            &near_pose, &view, near_model, near_camera, 4U);
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TIMING
        t1 = result == 0 ? acrn_3d_app_timestamp() : t0;
#endif
        if (result == 0)
            result = i915_tkernel_3d_camera_frame_begin();
        if (result == 0)
            result = i915_tkernel_3d_camera_frame_draw(
                frame % 2U ? near_camera : far_camera, 4U, indices, 6U, 256U, 96U);
        if (result == 0)
            result = i915_tkernel_3d_camera_frame_draw(
                frame % 2U ? far_camera : near_camera, 4U, indices, 6U, 256U, 96U);
#endif
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TIMING
        t2 = result == 0 ? acrn_3d_app_timestamp() : t1;
#endif
        if (result == 0)
            result = i915_tkernel_3d_camera_frame_end();
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TIMING
        t3 = result == 0 ? acrn_3d_app_timestamp() : t2;
        if (result == 0) {
            if (t1 <= t0 || t2 <= t1 || t3 <= t2) {
                cst_puts("I915_3D_APP: ERROR: invalid frame TSC sequence; no retry\r\n");
                result = I915_GPU_ENGINE_ERR_OS;
            } else {
                samples[frame].transform = t1 - t0;
                samples[frame].record = t2 - t1;
                samples[frame].present = t3 - t2;
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TSC_ANCHORS
                previous_tsc = t3;
#endif
            }
        }
#endif
        if (result == 0) {
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_MODEL_DRAW
            cst_puts(frame % 2U ?
                "I915_3D_APP: MODEL_DRAW_V1: right, near then far latched\r\n" :
                "I915_3D_APP: MODEL_DRAW_V1: center, far then near latched\r\n");
#else
            cst_puts(frame % 2U ?
                "I915_3D_APP: MODEL_VIEW_V2: right, near then far latched\r\n" :
                "I915_3D_APP: MODEL_VIEW_V2: center, far then near latched\r\n");
#endif
            if (tk_dly_tsk(1000) < E_OK)
                result = I915_GPU_ENGINE_ERR_OS;
        }
    }
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TSC_ANCHORS
    if (result == 0) {
        anchor1 = acrn_3d_app_timestamp();
        if (anchor1 <= anchor0 || anchor1 <= t3) {
            cst_puts("I915_3D_APP: ERROR: invalid TSC anchor sequence; no retry\r\n");
            result = I915_GPU_ENGINE_ERR_OS;
        } else {
            acrn_3d_app_timing_anchor(1U, anchor1);
        }
    }
#endif
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_session_end();
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TIMING
    if (result == 0)
        acrn_3d_app_timing_report(samples);
#endif
    return result;
}
#endif

#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE == 2
static int acrn_3d_app_pose_axes(void)
{
    static const struct i915_tkernel_3d_camera_vertex models[3][4] = {
        {{-80, 0, 40, 0xE04020U}, {80, 0, 40, 0xE04020U},
         {80, 0, -40, 0xE04020U}, {-80, 0, -40, 0xE04020U}},
        {{0, -40, 80, 0xE04020U}, {0, -40, -80, 0xE04020U},
         {0, 40, -80, 0xE04020U}, {0, 40, 80, 0xE04020U}},
        {{-80, -40, 0, 0xE04020U}, {80, -40, 0, 0xE04020U},
         {80, 40, 0, 0xE04020U}, {-80, 40, 0, 0xE04020U}}
    };
    static const enum i915_tkernel_3d_axis axes[4] = {
        I915_TKERNEL_3D_AXIS_X, I915_TKERNEL_3D_AXIS_Y,
        I915_TKERNEL_3D_AXIS_Z, I915_TKERNEL_3D_AXIS_Z
    };
    static const int32_t cosines[4] = {0, 0, 0, 52429};
    static const int32_t sines[4] = {65536, -65536, -65536, 39322};
    static const uint16_t indices[6] = {0U, 1U, 2U, 0U, 2U, 3U};
    static const char *const labels[4] = {
        "I915_3D_APP: POSE_AXES_V1: x +90 latched\r\n",
        "I915_3D_APP: POSE_AXES_V1: y -90 latched\r\n",
        "I915_3D_APP: POSE_AXES_V1: z -90 latched\r\n",
        "I915_3D_APP: POSE_AXES_V1: z +36.87 latched\r\n"
    };
    struct i915_tkernel_3d_transform model, view;
    struct i915_tkernel_3d_camera_vertex scratch[4];
    uint32_t frame;
    int result = i915_tkernel_3d_transform_make_translation(&view, 0, 0, 256);
    if (result != 0)
        return result;
    cst_puts("I915_3D_APP: POSE_AXES_V1: four frames\r\n");
    result = i915_tkernel_3d_camera_frame_session_begin();
    for (frame = 0U; result == 0 && frame < 4U; frame++) {
        result = i915_tkernel_3d_transform_make_rotation(
            &model, axes[frame], cosines[frame], sines[frame]);
        if (result == 0)
            result = i915_tkernel_3d_camera_frame_begin();
        if (result == 0)
            result = i915_tkernel_3d_camera_frame_draw_model(
                &model, &view, models[frame < 2U ? frame : 2U], 4U,
                scratch, 4U, indices, 6U, 256U, 96U);
        if (result == 0)
            result = i915_tkernel_3d_camera_frame_end();
        if (result == 0) {
            cst_puts(labels[frame]);
            if (tk_dly_tsk(1000) < E_OK)
                result = I915_GPU_ENGINE_ERR_OS;
        }
    }
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_session_end();
    return result;
}
#endif

#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE == 3
static int acrn_3d_app_transform_motion(void)
{
    static const struct i915_tkernel_3d_camera_vertex model[3] = {
        {-64, -64, 0, 0xE04020U}, {64, -64, 0, 0xE04020U},
        {0, 64, 0, 0xE04020U}
    };
    static const uint16_t indices[3] = {0U, 1U, 2U};
    static const char *const labels[16] = {
        "I915_3D_APP: TRANSFORM_MOTION_V1: frame 00 latched\r\n",
        "I915_3D_APP: TRANSFORM_MOTION_V1: frame 01 latched\r\n",
        "I915_3D_APP: TRANSFORM_MOTION_V1: frame 02 latched\r\n",
        "I915_3D_APP: TRANSFORM_MOTION_V1: frame 03 latched\r\n",
        "I915_3D_APP: TRANSFORM_MOTION_V1: frame 04 latched\r\n",
        "I915_3D_APP: TRANSFORM_MOTION_V1: frame 05 latched\r\n",
        "I915_3D_APP: TRANSFORM_MOTION_V1: frame 06 latched\r\n",
        "I915_3D_APP: TRANSFORM_MOTION_V1: frame 07 latched\r\n",
        "I915_3D_APP: TRANSFORM_MOTION_V1: frame 08 latched\r\n",
        "I915_3D_APP: TRANSFORM_MOTION_V1: frame 09 latched\r\n",
        "I915_3D_APP: TRANSFORM_MOTION_V1: frame 10 latched\r\n",
        "I915_3D_APP: TRANSFORM_MOTION_V1: frame 11 latched\r\n",
        "I915_3D_APP: TRANSFORM_MOTION_V1: frame 12 latched\r\n",
        "I915_3D_APP: TRANSFORM_MOTION_V1: frame 13 latched\r\n",
        "I915_3D_APP: TRANSFORM_MOTION_V1: frame 14 latched\r\n",
        "I915_3D_APP: TRANSFORM_MOTION_V1: frame 15 latched\r\n"
    };
    struct i915_tkernel_3d_transform scale, rotate_view, translation;
    struct i915_tkernel_3d_camera_vertex scratch[3];
    uint32_t frame;
    int result = i915_tkernel_3d_transform_make_scale(
        &scale, 131072, 32768, 65536);
    if (result == 0)
        result = i915_tkernel_3d_transform_make_translation(
            &translation, 0, 0, 256);
    if (result == 0)
        result = i915_tkernel_3d_transform_make_rotation(
            &rotate_view, I915_TKERNEL_3D_AXIS_Z, 0, 65536);
    if (result != 0)
        return result;
    rotate_view.translate[2] = translation.translate[2];
    cst_puts("I915_3D_APP: TRANSFORM_MOTION_V1: sixteen frames\r\n");
    result = i915_tkernel_3d_camera_frame_session_begin();
    for (frame = 0U; result == 0 && frame < 16U; frame++) {
        rotate_view.translate[0] = -120 + (int32_t)frame * 16;
        result = i915_tkernel_3d_camera_frame_begin();
        if (result == 0)
            result = i915_tkernel_3d_camera_frame_draw_model(
                &scale, &rotate_view, model, 3U, scratch, 3U, indices, 3U, 256U, 96U);
        if (result == 0)
            result = i915_tkernel_3d_camera_frame_end();
        if (result == 0) {
            cst_puts(labels[frame]);
            if (tk_dly_tsk(500) < E_OK) {
                if (i915_tkernel_3d_camera_frame_session_end() != 0)
                    cst_puts("I915_3D_APP: ERROR: black frame after delay failure failed\r\n");
                result = I915_GPU_ENGINE_ERR_OS;
            }
        }
    }
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_session_end();
    return result;
}
#endif

int acrn_3d_app_example_run(void)
{
#if !GPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION
    static const struct i915_tkernel_3d_camera_vertex orange[4] = {
        {-160, -64, 256, 0xE04020U}, {-32, -64, 256, 0xE04020U},
        {-32, 64, 256, 0xE04020U}, {-160, 64, 256, 0xE04020U}
    };
    static const struct i915_tkernel_3d_camera_vertex blue[4] = {
        {32, -64, 256, 0x20A0E0U}, {160, -64, 256, 0x20A0E0U},
        {160, 64, 256, 0x20A0E0U}, {32, 64, 256, 0x20A0E0U}
    };
    static const struct i915_tkernel_3d_camera_vertex green_far[4] = {
        {-192, -144, 384, 0x40C060U}, {192, -144, 384, 0x40C060U},
        {192, 144, 384, 0x40C060U}, {-192, 144, 384, 0x40C060U}
    };
    static const struct i915_tkernel_3d_camera_vertex purple_near[4] = {
        {-32, -24, 128, 0x9040C0U}, {32, -24, 128, 0x9040C0U},
        {32, 24, 128, 0x9040C0U}, {-32, 24, 128, 0x9040C0U}
    };
    static const struct i915_tkernel_3d_transform move_right = {
        {{65536, 0, 0}, {0, 65536, 0}, {0, 0, 65536}}, {32, 0, 0}
    };
    static const struct i915_tkernel_3d_transform rotate_z = {
        {{0, -65536, 0}, {65536, 0, 0}, {0, 0, 65536}}, {0, 0, 0}
    };
    static const uint16_t indices[6] = {0U, 1U, 2U, 0U, 2U, 3U};
    struct i915_tkernel_3d_camera_vertex moved[4];
    struct i915_tkernel_3d_camera_vertex grid[12];
    uint16_t grid_indices[36];
    uint32_t frame;
#endif
    int result;

#if GPU_TEST_3D_DMA_PFE_OBSERVE
    result = acrn_3d_app_observe_pfe();
    if (result != 0)
        return result;
#endif
    i915_gpu_drv_set_log(cst_puts);
    result = i915_gpu_drv_init();
    if (result != 0) {
        cst_puts("I915_3D_APP: ERROR: driver initialization failed; no retry\r\n");
        return result;
    }

#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE == 2
    result = acrn_3d_app_pose_axes();
#elif GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE == 3
    result = acrn_3d_app_transform_motion();
#elif GPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION
    result = acrn_3d_app_motion();
#else
    result = i915_tkernel_3d_transform_vertices(&move_right, orange, moved, 4U);
    if (result != 0) {
        cst_puts("I915_3D_APP: ERROR: translation failed; no GPU session\r\n");
        return result;
    }
    cst_puts("I915_3D_APP: TRANSFORM_V1: six frames\r\n");
    result = i915_tkernel_3d_camera_frame_session_begin();
    for (frame = 0U; result == 0 && frame < 6U; frame++) {
        result = i915_tkernel_3d_camera_frame_begin();
        if (result == 0 && frame < 2U)
            result = i915_tkernel_3d_camera_frame_draw(
                frame == 0U ? orange : moved, 4U, indices, 6U, 256U, 96U);
        if (result == 0 && frame == 1U)
            result = i915_tkernel_3d_camera_frame_draw(
                blue, 4U, indices, 6U, 256U, 96U);
        if (result == 0 && frame >= 2U && frame < 4U)
            result = i915_tkernel_3d_camera_frame_draw(
                frame == 2U ? green_far : purple_near,
                4U, indices, 6U, 256U, 96U);
        if (result == 0 && frame >= 2U && frame < 4U)
            result = i915_tkernel_3d_camera_frame_draw(
                frame == 2U ? purple_near : green_far,
                4U, indices, 6U, 256U, 96U);
        if (result == 0 && frame >= 4U) {
            uint32_t cols = frame == 4U ? 2U : 3U;
            uint32_t rows = frame == 4U ? 1U : 2U;
            uint32_t x, y, vertex_count = 0U, index_count = 0U;
            for (y = 0U; y <= rows; y++) {
                for (x = 0U; x <= cols; x++) {
                    grid[vertex_count].x = -144 + (int32_t)(x * (288U / cols));
                    grid[vertex_count].y = -(int32_t)(rows * 48U) + (int32_t)(y * 96U);
                    grid[vertex_count].z = 256;
                    grid[vertex_count].rgb8 = frame == 4U ? 0xE0B030U : 0x20B0A0U;
                    vertex_count++;
                }
            }
            for (y = 0U; y < rows; y++) {
                for (x = 0U; x < cols; x++) {
                    uint16_t a = (uint16_t)(y * (cols + 1U) + x);
                    uint16_t b = (uint16_t)(a + 1U);
                    uint16_t c = (uint16_t)(b + cols + 1U);
                    uint16_t d = (uint16_t)(a + cols + 1U);
                    grid_indices[index_count++] = a;
                    grid_indices[index_count++] = b;
                    grid_indices[index_count++] = c;
                    grid_indices[index_count++] = a;
                    grid_indices[index_count++] = c;
                    grid_indices[index_count++] = d;
                }
            }
            if (frame == 4U)
                result = i915_tkernel_3d_transform_vertices(
                    &rotate_z, grid, grid, vertex_count);
            if (result == 0)
                result = i915_tkernel_3d_camera_frame_draw(
                    grid, vertex_count, grid_indices, index_count, 256U, 96U);
        }
        if (result == 0)
            result = i915_tkernel_3d_camera_frame_end();
        if (result == 0) {
            cst_puts(frame == 0U ?
                "I915_3D_APP: TRANSFORM_V1: orange frame latched\r\n" :
                frame == 1U ?
                "I915_3D_APP: TRANSFORM_V1: moved orange and blue frame latched\r\n" :
                frame == 2U ?
                "I915_3D_APP: TRANSFORM_V1: green far then purple near latched\r\n" :
                frame == 3U ?
                "I915_3D_APP: TRANSFORM_V1: purple near then green far latched\r\n" :
                frame == 4U ?
                "I915_3D_APP: TRANSFORM_V1: rotated 2x1 gold mesh latched\r\n" :
                "I915_3D_APP: TRANSFORM_V1: generated 3x2 teal mesh latched\r\n");
            if (tk_dly_tsk(5000) < E_OK)
                result = I915_GPU_ENGINE_ERR_OS;
        }
    }
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_session_end();
#endif
    if (result != 0) {
        cst_puts("I915_3D_APP: ERROR: example stopped; no retry\r\n");
        return result;
    }
#if GPU_TEST_3D_DMA_PFE_OBSERVE
    {
        int init_guard = i915_gpu_drv_check_lifecycle(I915_GPU_LIFECYCLE_INIT);
        int shutdown_guard = i915_gpu_drv_check_lifecycle(I915_GPU_LIFECYCLE_SHUTDOWN);
        if (init_guard != I915_GPU_ENGINE_ERR_BUSY ||
            shutdown_guard != I915_GPU_ENGINE_ERR_BUSY) {
            cst_puts("I915_3D_APP: ERROR: retained lifecycle preflight unexpected; no retry\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        cst_puts("I915_3D_APP: RETAINED_LIFECYCLE_PREFLIGHT_V1: init/shutdown blocked; "
                 "no lifecycle operation attempted\r\n");
    }
#endif
    cst_puts(GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE == 3 ?
        "I915_3D_APP: TRANSFORM_MOTION_V1: complete; resources retained\r\n" :
        GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE == 2 ?
        "I915_3D_APP: POSE_AXES_V1: complete; resources retained\r\n" :
        GPU_TEST_3D_RCS_CAMERA_FRAME_APP_MODEL_DRAW ?
        "I915_3D_APP: MODEL_DRAW_V1: complete; resources retained\r\n" :
        GPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION ?
        "I915_3D_APP: MODEL_VIEW_V2: complete; resources retained\r\n" :
        "I915_3D_APP: TRANSFORM_V1: complete; resources retained\r\n");
    return 0;
}
#endif
