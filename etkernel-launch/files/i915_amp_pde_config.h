#ifndef I915_AMP_PDE_CONFIG_H
#define I915_AMP_PDE_CONFIG_H

#ifndef I915_AMP_PDE_OBSERVE
#define I915_AMP_PDE_OBSERVE 0
#endif

#if I915_AMP_PDE_OBSERVE != 0 && I915_AMP_PDE_OBSERVE != 1
#error "I915_AMP_PDE_OBSERVE must be 0 or 1"
#endif

#ifndef I915_AMP_PFE_OBSERVE
#define I915_AMP_PFE_OBSERVE 0
#endif

#if I915_AMP_PFE_OBSERVE != 0 && I915_AMP_PFE_OBSERVE != 1
#error "I915_AMP_PFE_OBSERVE must be 0 or 1"
#endif
#if I915_AMP_PFE_OBSERVE && !I915_AMP_PDE_OBSERVE
#error "PFE observation requires the separate AMP diagnostic mode"
#endif

#ifndef I915_AMP_PFE_WINDOW_OBSERVE
#define I915_AMP_PFE_WINDOW_OBSERVE 0
#endif

#if I915_AMP_PFE_WINDOW_OBSERVE != 0 && I915_AMP_PFE_WINDOW_OBSERVE != 1
#error "I915_AMP_PFE_WINDOW_OBSERVE must be 0 or 1"
#endif
#if I915_AMP_PFE_WINDOW_OBSERVE && !I915_AMP_PFE_OBSERVE
#error "PCI window observation requires the PFE diagnostic mode"
#endif

#ifndef I915_AMP_PFE_1060_OBSERVE
#define I915_AMP_PFE_1060_OBSERVE 0
#endif

#if I915_AMP_PFE_1060_OBSERVE != 0 && I915_AMP_PFE_1060_OBSERVE != 1
#error "I915_AMP_PFE_1060_OBSERVE must be 0 or 1"
#endif
#if I915_AMP_PFE_1060_OBSERVE && !I915_AMP_PFE_WINDOW_OBSERVE
#error "1060 MiB observation requires the PCI window diagnostic mode"
#endif

#ifndef I915_GPU_1060_WINDOW
#define I915_GPU_1060_WINDOW 0
#endif
#if I915_GPU_1060_WINDOW != 0 && I915_GPU_1060_WINDOW != 1
#error "I915_GPU_1060_WINDOW must be 0 or 1"
#endif
#if I915_GPU_1060_WINDOW && I915_AMP_PDE_OBSERVE
#error "1060 MiB GPU and AMP observation are separate runs"
#endif

#ifndef I915_GPU_DMA16_PROBE
#define I915_GPU_DMA16_PROBE 0
#endif
#if I915_GPU_DMA16_PROBE != 0 && I915_GPU_DMA16_PROBE != 1
#error "I915_GPU_DMA16_PROBE must be 0 or 1"
#endif
#if I915_GPU_DMA16_PROBE && !I915_GPU_1060_WINDOW
#error "16 MiB GPU probe requires the 1060 MiB PCI window"
#endif
#ifndef I915_GPU_TEXTURE_UPPER_PROBE
#define I915_GPU_TEXTURE_UPPER_PROBE 0
#endif
#if I915_GPU_TEXTURE_UPPER_PROBE != 0 && I915_GPU_TEXTURE_UPPER_PROBE != 1
#error "I915_GPU_TEXTURE_UPPER_PROBE must be 0 or 1"
#endif
#if I915_GPU_TEXTURE_UPPER_PROBE && !I915_GPU_DMA16_PROBE
#error "upper texture probe requires the 16 MiB GPU probe"
#endif
#ifndef I915_GPU_DMA32_PROBE
#define I915_GPU_DMA32_PROBE 0
#endif
#if I915_GPU_DMA32_PROBE != 0 && I915_GPU_DMA32_PROBE != 1
#error "I915_GPU_DMA32_PROBE must be 0 or 1"
#endif
#if I915_GPU_DMA32_PROBE && (!I915_GPU_DMA16_PROBE || !I915_GPU_TEXTURE_UPPER_PROBE)
#error "32 MiB GPU probe requires the 16 MiB and upper texture probes"
#endif
#ifndef I915_GPU_DMA32_OCCUPIED_TEST
#define I915_GPU_DMA32_OCCUPIED_TEST 0
#endif
#if I915_GPU_DMA32_OCCUPIED_TEST < 0 || I915_GPU_DMA32_OCCUPIED_TEST > 2
#error "32 MiB occupied GGTT test must be 0, 1 or 2"
#endif
#if I915_GPU_DMA32_OCCUPIED_TEST && !I915_GPU_DMA32_PROBE
#error "occupied GGTT test requires the 32 MiB GPU probe"
#endif
#ifndef I915_GPU_WIDE_PPGTT_TEST
#define I915_GPU_WIDE_PPGTT_TEST 0
#endif
#if I915_GPU_WIDE_PPGTT_TEST != 0 && I915_GPU_WIDE_PPGTT_TEST != 1
#error "wide PPGTT test must be 0 or 1"
#endif
#if I915_GPU_WIDE_PPGTT_TEST && !I915_GPU_DMA32_PROBE
#error "wide PPGTT test requires the 32 MiB GPU probe"
#endif
#ifndef I915_GPU_TEXTURE_1024_TEST
#define I915_GPU_TEXTURE_1024_TEST 0
#endif
#if I915_GPU_TEXTURE_1024_TEST != 0 && I915_GPU_TEXTURE_1024_TEST != 1
#error "1024 texture test must be 0 or 1"
#endif
#if I915_GPU_TEXTURE_1024_TEST && !I915_GPU_WIDE_PPGTT_TEST
#error "1024 texture test requires the wide PPGTT test"
#endif
#ifndef I915_GPU_TEXTURE_DEPTH_TEST
#define I915_GPU_TEXTURE_DEPTH_TEST 0
#endif
#if I915_GPU_TEXTURE_DEPTH_TEST != 0 && I915_GPU_TEXTURE_DEPTH_TEST != 1
#error "texture depth test must be 0 or 1"
#endif
#if I915_GPU_TEXTURE_DEPTH_TEST && !I915_GPU_TEXTURE_1024_TEST
#error "texture depth test requires the 1024 texture test"
#endif
#ifndef I915_GPU_TEXTURE_MESH_TEST
#define I915_GPU_TEXTURE_MESH_TEST 0
#endif
#if I915_GPU_TEXTURE_MESH_TEST != 0 && I915_GPU_TEXTURE_MESH_TEST != 1
#error "texture mesh test must be 0 or 1"
#endif
#if I915_GPU_TEXTURE_MESH_TEST && !I915_GPU_TEXTURE_DEPTH_TEST
#error "texture mesh test requires the texture depth test"
#endif
#ifndef I915_GPU_TEXTURE_MESH_INTERPOLATED_DEPTH_TEST
#define I915_GPU_TEXTURE_MESH_INTERPOLATED_DEPTH_TEST 0
#endif
#if I915_GPU_TEXTURE_MESH_INTERPOLATED_DEPTH_TEST != 0 && \
    I915_GPU_TEXTURE_MESH_INTERPOLATED_DEPTH_TEST != 1
#error "texture mesh interpolated depth test must be 0 or 1"
#endif
#if I915_GPU_TEXTURE_MESH_INTERPOLATED_DEPTH_TEST && !I915_GPU_TEXTURE_MESH_TEST
#error "texture mesh interpolated depth test requires the texture mesh test"
#endif
#ifndef I915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST
#define I915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST 0
#endif
#if I915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST != 0 && I915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST != 1
#error "texture mesh two-frame test must be 0 or 1"
#endif
#if I915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST && !I915_GPU_TEXTURE_MESH_TEST
#error "texture mesh two-frame test requires the texture mesh test"
#endif
#ifndef I915_GPU_TEXTURE_MESH_REPEAT_TEST
#define I915_GPU_TEXTURE_MESH_REPEAT_TEST 0
#endif
#if I915_GPU_TEXTURE_MESH_REPEAT_TEST != 0 && I915_GPU_TEXTURE_MESH_REPEAT_TEST != 1
#error "texture mesh repeat test must be 0 or 1"
#endif
#if I915_GPU_TEXTURE_MESH_REPEAT_TEST && !I915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST
#error "texture mesh repeat test requires the two-frame test"
#endif
#ifndef I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST
#define I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST 0
#endif
#if I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST != 0 && I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST != 1
#error "texture mesh continuous test must be 0 or 1"
#endif
#if I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST && !I915_GPU_TEXTURE_MESH_REPEAT_TEST
#error "texture mesh continuous test requires the repeat test"
#endif
#ifndef I915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST
#define I915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST 0
#endif
#if I915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST != 0 && \
    I915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST != 1
#error "texture mesh perspective house test must be 0 or 1"
#endif
#if I915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST && \
    (!I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST || \
     !I915_GPU_TEXTURE_MESH_INTERPOLATED_DEPTH_TEST)
#error "perspective house requires continuous mesh and interpolated depth"
#endif
#ifndef I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
#define I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST 0
#endif
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST != 0 && \
    I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST != 1
#error "texture mesh camera poses test must be 0 or 1"
#endif
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST && !I915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST
#error "texture mesh camera poses test requires perspective house"
#endif
#ifndef I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
#define I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST 0
#endif
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST != 0 && \
    I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST != 1
#error "texture mesh smooth camera test must be 0 or 1"
#endif
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST && !I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
#error "texture mesh smooth camera test requires camera poses"
#endif
#ifndef I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST
#define I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST 0
#endif
#if I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST != 0 && \
    I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST != 1
#error "texture mesh house details test must be 0 or 1"
#endif
#if I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST && !I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
#error "texture mesh house details test requires smooth camera"
#endif
#ifndef I915_GPU_TEXTURE_MESH_LARGE_TEST
#define I915_GPU_TEXTURE_MESH_LARGE_TEST 0
#endif
#if I915_GPU_TEXTURE_MESH_LARGE_TEST != 0 && I915_GPU_TEXTURE_MESH_LARGE_TEST != 1
#error "texture mesh large test must be 0 or 1"
#endif
#if I915_GPU_TEXTURE_MESH_LARGE_TEST && \
    (!I915_GPU_TEXTURE_MESH_TEST || !I915_GPU_DMA32_PROBE || !I915_GPU_WIDE_PPGTT_TEST)
#error "texture mesh large test requires mesh, 32 MiB DMA and wide PPGTT"
#endif
#ifndef I915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST
#define I915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST 0
#endif
#if I915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST != 0 && \
    I915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST != 1
#error "texture mesh house features test must be 0 or 1"
#endif
#if I915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST && \
    (!I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST || !I915_GPU_TEXTURE_MESH_LARGE_TEST)
#error "texture mesh house features test requires house details and large mesh"
#endif
#ifndef I915_GPU_OBJ_MODEL_TEST
#define I915_GPU_OBJ_MODEL_TEST 0
#endif
#if I915_GPU_OBJ_MODEL_TEST != 0 && I915_GPU_OBJ_MODEL_TEST != 1
#error "OBJ model test must be 0 or 1"
#endif
#if I915_GPU_OBJ_MODEL_TEST && \
    (!I915_GPU_TEXTURE_MESH_LARGE_TEST || !I915_GPU_TEXTURE_MESH_INTERPOLATED_DEPTH_TEST)
#error "OBJ model test requires large mesh and interpolated depth"
#endif
#ifndef I915_GPU_OBJ_VIEW
#define I915_GPU_OBJ_VIEW 0
#endif
#if I915_GPU_OBJ_VIEW < 0 || I915_GPU_OBJ_VIEW > 3
#error "OBJ view must be 0, 1, 2 or 3"
#endif
#ifndef I915_GPU_OBJ_UV_TEXTURE_TEST
#define I915_GPU_OBJ_UV_TEXTURE_TEST 0
#endif
#if I915_GPU_OBJ_UV_TEXTURE_TEST != 0 && I915_GPU_OBJ_UV_TEXTURE_TEST != 1
#error "OBJ UV texture test must be 0 or 1"
#endif
#if I915_GPU_OBJ_UV_TEXTURE_TEST && !I915_GPU_OBJ_MODEL_TEST
#error "OBJ UV texture test requires the OBJ model test"
#endif
#ifndef I915_GPU_OBJ_MTL_COLOR_TEST
#define I915_GPU_OBJ_MTL_COLOR_TEST 0
#endif
#if I915_GPU_OBJ_MTL_COLOR_TEST != 0 && I915_GPU_OBJ_MTL_COLOR_TEST != 1
#error "OBJ MTL color test must be 0 or 1"
#endif
#if I915_GPU_OBJ_MTL_COLOR_TEST && (!I915_GPU_OBJ_MODEL_TEST || I915_GPU_OBJ_UV_TEXTURE_TEST)
#error "OBJ MTL color test requires OBJ and excludes the UV texture test"
#endif
#ifndef I915_GPU_OBJ_MTL_TEXTURE_TEST
#define I915_GPU_OBJ_MTL_TEXTURE_TEST 0
#endif
#if I915_GPU_OBJ_MTL_TEXTURE_TEST != 0 && I915_GPU_OBJ_MTL_TEXTURE_TEST != 1
#error "OBJ MTL texture test must be 0 or 1"
#endif
#if I915_GPU_OBJ_MTL_TEXTURE_TEST && \
    (!I915_GPU_OBJ_MODEL_TEST || !I915_GPU_OBJ_UV_TEXTURE_TEST || I915_GPU_OBJ_MTL_COLOR_TEST)
#error "OBJ MTL texture test requires OBJ and UV and excludes MTL color"
#endif
#ifndef I915_GPU_OBJ_MTL_ATLAS_TEST
#define I915_GPU_OBJ_MTL_ATLAS_TEST 0
#endif
#if I915_GPU_OBJ_MTL_ATLAS_TEST != 0 && I915_GPU_OBJ_MTL_ATLAS_TEST != 1
#error "OBJ MTL atlas test must be 0 or 1"
#endif
#if I915_GPU_OBJ_MTL_ATLAS_TEST && \
    (!I915_GPU_OBJ_MODEL_TEST || !I915_GPU_OBJ_UV_TEXTURE_TEST || \
     I915_GPU_OBJ_MTL_COLOR_TEST || I915_GPU_OBJ_MTL_TEXTURE_TEST)
#error "OBJ MTL atlas test requires OBJ and UV and excludes other MTL profiles"
#endif
#if I915_GPU_TEXTURE_MESH_LARGE_TEST
#define I915_GPU_TEXTURE_MESH_BUFFER_PAGES 128U
#else
#define I915_GPU_TEXTURE_MESH_BUFFER_PAGES 64U
#endif
#ifndef I915_GPU_TEXTURE_MESH_FRAME_LIMIT
#define I915_GPU_TEXTURE_MESH_FRAME_LIMIT 0
#endif
#if I915_GPU_TEXTURE_MESH_FRAME_LIMIT < 0 || \
    (I915_GPU_TEXTURE_MESH_FRAME_LIMIT > 0 && I915_GPU_TEXTURE_MESH_FRAME_LIMIT < 3) || \
    I915_GPU_TEXTURE_MESH_FRAME_LIMIT > 0xFFFFFFFEU
#error "texture mesh frame limit must be 0 or between 3 and 0xFFFFFFFE"
#endif
#if I915_GPU_TEXTURE_MESH_FRAME_LIMIT && !I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST
#error "texture mesh frame limit requires the continuous test"
#endif
#if I915_GPU_DMA32_PROBE
#define I915_GPU_DMA_BYTES 0x02000000U
#if I915_GPU_DMA32_OCCUPIED_TEST == 1
#define I915_GPU_RCS_APERTURE_OFFSET 0x02000000U
#else
#define I915_GPU_RCS_APERTURE_OFFSET 0x04000000U
#endif
#elif I915_GPU_DMA16_PROBE
#define I915_GPU_DMA_BYTES 0x01000000U
#define I915_GPU_RCS_APERTURE_OFFSET 0x02000000U
#else
#define I915_GPU_DMA_BYTES 0x00800000U
#define I915_GPU_RCS_APERTURE_OFFSET 0x02000000U
#endif
#define I915_GPU_DMA_PAGES (I915_GPU_DMA_BYTES / 4096U)

#if I915_AMP_PFE_1060_OBSERVE || I915_GPU_1060_WINDOW
#define I915_AMP_PFE_PCI_START 0x42400000U
#else
#define I915_AMP_PFE_PCI_START 0x42000000U
#endif
#define I915_AMP_PFE_PCI_SIZE (0xFEC00000U - I915_AMP_PFE_PCI_START)

#endif
