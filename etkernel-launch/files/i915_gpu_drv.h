#ifndef I915_GPU_DRV_H
#define I915_GPU_DRV_H

#include <stdint.h>

#define I915_GPU_WIDTH  1920U
#define I915_GPU_HEIGHT 1080U
#define I915_GPU_STRIDE (I915_GPU_WIDTH * 4U)
#define I915_GPU_EDID_BLOCK_SIZE 128U
#define I915_GPU_EDID_MAX_BLOCKS 2U
#define I915_GPU_EDID_MAX_BYTES \
    (I915_GPU_EDID_BLOCK_SIZE * I915_GPU_EDID_MAX_BLOCKS)

enum i915_gpu_display_mode {
    I915_GPU_MODE_1920X1080_60 = 0,
    I915_GPU_MODE_1280X720_60 = 1,
    I915_GPU_MODE_1920X1080_5994 = 2,
    I915_GPU_MODE_1920X1080_50 = 3,
    I915_GPU_MODE_1600X900_60 = 4,
    I915_GPU_MODE_1280X1024_75 = 5,
    I915_GPU_MODE_1280X1024_60 = 6,
    I915_GPU_MODE_1152X864_75 = 7,
    I915_GPU_MODE_1280X720_75 = 8,
    I915_GPU_MODE_1280X720_5994 = 9,
    I915_GPU_MODE_1280X720_50 = 10,
    I915_GPU_MODE_1024X768_75 = 11,
    I915_GPU_MODE_1024X768_60 = 12,
    I915_GPU_MODE_800X600_75 = 13,
    I915_GPU_MODE_800X600_60 = 14,
    I915_GPU_MODE_720X576_50 = 15,
    I915_GPU_MODE_720X480_5994 = 16,
    I915_GPU_MODE_720X480_60 = 17,
    I915_GPU_MODE_640X480_75 = 18,
    I915_GPU_MODE_640X480_60 = 19,
    I915_GPU_MODE_640X480_5994 = 20,
    I915_GPU_MODE_720X400_70 = 21
};

struct i915_gpu_mode_info {
    enum i915_gpu_display_mode mode;
    uint32_t width;
    uint32_t height;
    /* Nominal integer refresh; pixel_clock_khz distinguishes 59.94 Hz modes. */
    uint32_t refresh_hz;
    uint32_t pixel_clock_khz;
};

struct i915_gpu_draw_area {
    uint32_t width;
    uint32_t height;
    uint32_t stride;
};

struct i915_gpu_dirty_rect {
    uint32_t x;
    uint32_t y;
    uint32_t width;
    uint32_t height;
};

enum i915_gpu_pixel_format {
    I915_GPU_PIXEL_RGB565 = 0,
    I915_GPU_PIXEL_RGB888 = 1,
    I915_GPU_PIXEL_XRGB8888 = 2,
    I915_GPU_PIXEL_ARGB8888 = 3
};

struct i915_gpu_clip_rect {
    uint32_t x;
    uint32_t y;
    uint32_t width;
    uint32_t height;
};

/* Gray8 glyph bitmap, with top-left relative to the text baseline. */
struct i915_gpu_glyph {
    const uint8_t *coverage;
    uint32_t coverage_bytes;
    uint32_t width;
    uint32_t height;
    uint32_t stride;
    int32_t bearing_x;
    int32_t bearing_y;
    int32_t advance_x;
};

struct i915_gpu_status {
    uint32_t plane_surface;
    uint32_t plane_surface_live;
    uint32_t plane_control;
    uint32_t plane_size;
    uint32_t pipe_source;
    uint32_t trans_htotal;
    uint32_t trans_vtotal;
    uint32_t ring_fault;
    uint32_t fault_tlb_data0;
    uint32_t fault_tlb_data1;
    uint32_t frame_count;   /* PIPE_FRMCOUNT_A */
    uint32_t front_buffer;  /* scanout surface index, 0 or 1 */
    uint32_t aperture_wc;   /* 1 when surfaces are written write-combining */
    uint32_t trans_conf;    /* TRANSCONF_A, bit 31 = transcoder enabled */
    uint32_t ddi_buf_ctl;   /* DDI_BUF_CTL_B, bit 31 = port output enabled */
    uint32_t display_started;
    uint32_t hotplug_connected; /* Port B HPD live state */
    uint32_t hotplug_monitor_active;
    uint32_t hotplug_resume_pending;
    uint32_t edid_valid;
    uint32_t edid_block_count;
    uint32_t edid_auto_mode;
    uint32_t edid_preferred_mode; /* enum value, or UINT32_MAX if unmatched */
};

/* Returned when the driver lock cannot be taken (e.g. from a handler). */
#define I915_GPU_ERR_LOCK (-100)
#define I915_GPU_ERR_LIFECYCLE (-101)

/*
 * Concurrency: every API except set_log, framebuffer, the supported-mode
 * queries, get_frame_count, and wait_vblank takes a recursive driver
 * mutex, so tasks may draw and present concurrently. Call the APIs from
 * task context only. Call i915_gpu_drv_init() once before other tasks use
 * the driver. A task that writes the framebuffer pointer directly should
 * wrap the writes, mark_dirty, and present in lock()/unlock().
 */

typedef void (*i915_gpu_log_fn)(const char *message);

void i915_gpu_drv_set_log(i915_gpu_log_fn log_fn);

enum i915_gpu_lifecycle_operation {
    I915_GPU_LIFECYCLE_INIT,
    I915_GPU_LIFECYCLE_SHUTDOWN
};
typedef int (*i915_gpu_lifecycle_guard_fn)(
    enum i915_gpu_lifecycle_operation operation);

/* Optional single lifetime guard, invoked under the recursive driver lock
 * before init/shutdown side effects. Return 0 or a negative error; callback
 * must only inspect owner state, not call lifecycle APIs or change hardware.
 * Registration is permanent for this program lifetime: NULL/replacement is
 * refused, identical registration is idempotent. Callback code/state must
 * remain alive. Register before creating any protected state, from a task.
 * No guard preserves existing display-only behavior.
 * check is a preflight, not a lock; hold lock across preflight and cleanup. */
int i915_gpu_drv_register_lifecycle_guard(i915_gpu_lifecycle_guard_fn guard);
int i915_gpu_drv_check_lifecycle(enum i915_gpu_lifecycle_operation operation);
/* Monotonic successful-init generation, zero when uninitialized. This is a
 * software lifetime identifier, not evidence of hardware ownership/reset.
 * Hold the driver lock across retrieving and using it. */
uint64_t i915_gpu_drv_get_generation(void);

/*
 * Initializes the passed-through Alder Lake-N display device and maps its
 * MMIO/aperture BARs. The caller may fill the returned XRGB8888 framebuffer
 * before starting scanout.
 */
int i915_gpu_drv_init(void);
uint32_t *i915_gpu_drv_framebuffer(void);
struct i915_gpu_scanout_access {
    volatile void *base;
    uint64_t generation;
    uint32_t mapped_bytes;
    uint32_t width;
    uint32_t height;
    uint32_t pitch_bytes;
    uint32_t surface;
    uint32_t aperture_wc;
};
/*
 * Begin CPU access to the hidden scanout surface. On success the driver lock
 * remains held; call end exactly once after all accesses. End marks the whole
 * hidden surface dirty so its contents are refreshed from the draw buffer
 * before it can be scanned out. Reentrant present, stop, init, and shutdown
 * operations are rejected until end releases the lock.
 */
int i915_gpu_drv_scanout_access_begin(struct i915_gpu_scanout_access *access);
int i915_gpu_drv_scanout_access_present_rect(
struct i915_gpu_scanout_access *access,
uint32_t x, uint32_t y, uint32_t width, uint32_t height);
/* Presents the pending tile set already written into the hidden surface. */
int i915_gpu_drv_scanout_access_present_dirty(
struct i915_gpu_scanout_access *access);
int i915_gpu_drv_scanout_access_end(struct i915_gpu_scanout_access *access);
/* Presents a GPU-written hidden surface and consumes/releases the access token. */
int i915_gpu_drv_scanout_access_present(
    struct i915_gpu_scanout_access *access);
/*
 * Selects a captured fixed HDMI mode before scanout starts. Runtime mode
 * switching is intentionally not performed by this API.
 */
int i915_gpu_drv_set_display_mode(enum i915_gpu_display_mode mode);
/*
 * Selects the monitor's preferred EDID timing when it matches a captured
 * fixed mode. EDID is read when scanout starts and after HDMI reconnect.
 */
int i915_gpu_drv_set_display_mode_auto(void);
void i915_gpu_drv_get_display_mode(struct i915_gpu_mode_info *mode);
/* Copies the last valid raw EDID and returns its byte count, or 0. */
uint32_t i915_gpu_drv_get_edid(uint8_t *edid, uint32_t capacity);
uint32_t i915_gpu_drv_get_supported_mode_count(void);
int i915_gpu_drv_get_supported_mode(uint32_t index,
                                    struct i915_gpu_mode_info *mode);
/*
 * Safely switches an active display through disable, reprogram, and enable.
 * The draw area is reset to the complete destination mode.
 */
int i915_gpu_drv_modeset(enum i915_gpu_display_mode mode);
int i915_gpu_drv_set_draw_area(uint32_t width, uint32_t height);
void i915_gpu_drv_get_draw_area(struct i915_gpu_draw_area *area);
/* Bounding rectangle covering pending 16x16 dirty tiles for compatibility. */
int i915_gpu_drv_get_dirty_rect(struct i915_gpu_dirty_rect *rect);
/* Coalesced dirty-tile runs; excessive fragmentation collapses to one bound. */
int i915_gpu_drv_get_dirty_rect_count(uint32_t *count);
int i915_gpu_drv_get_dirty_rect_at(uint32_t index,
                                   struct i915_gpu_dirty_rect *rect);
void i915_gpu_drv_clear(uint32_t xrgb8888);
int i915_gpu_drv_put_pixel(uint32_t x, uint32_t y, uint32_t xrgb8888);
int i915_gpu_drv_fill_rect(uint32_t x, uint32_t y, uint32_t width,
                           uint32_t height, uint32_t xrgb8888);
/* Coordinates are clipped to the draw area and the current clip rectangle. */
int i915_gpu_drv_set_clip_rect(uint32_t x, uint32_t y,
                               uint32_t width, uint32_t height);
int i915_gpu_drv_get_clip_rect(struct i915_gpu_clip_rect *clip);
void i915_gpu_drv_reset_clip_rect(void);
int i915_gpu_drv_draw_line(int32_t x0, int32_t y0, int32_t x1, int32_t y1,
                           uint32_t xrgb8888);
int i915_gpu_drv_draw_rect(int32_t x, int32_t y, uint32_t width,
                           uint32_t height, uint32_t xrgb8888);
int i915_gpu_drv_draw_circle(int32_t center_x, int32_t center_y,
                             uint32_t radius, uint32_t xrgb8888);
/*
 * Blits packed RGB565 (little-endian), RGB888 (R,G,B bytes), XRGB8888
 * (little-endian), or alpha-blended ARGB8888 (little-endian) pixels.
 * source_bytes bounds all source reads and source_stride is in bytes.
 * Negative destination coordinates clip the source at its upper/left edge.
 */
int i915_gpu_drv_blit(const void *source, uint32_t source_bytes,
                      uint32_t source_stride, uint32_t width,
                      uint32_t height, enum i915_gpu_pixel_format format,
                      int32_t x, int32_t y);
/*
 * Blends a top-down 8-bit coverage bitmap over the XRGB8888 framebuffer.
 * source_stride is a positive byte stride; xrgb8888's top byte is ignored.
 */
int i915_gpu_drv_blend_gray8(const uint8_t *coverage, uint32_t width,
                             uint32_t height, uint32_t source_stride,
                             int32_t x, int32_t y, uint32_t xrgb8888);
/*
 * Draws a font-independent run of rasterized Gray8 glyphs. Each bearing is
 * relative to the baseline; glyph advances are in pixels. The run is clipped
 * and blended using xrgb8888.
 */
int i915_gpu_drv_draw_text(const struct i915_gpu_glyph *glyphs,
                           uint32_t glyph_count, int32_t x,
                           int32_t baseline_y, uint32_t xrgb8888);

/*
 * Starts the selected fixed HDMI mode. The XRGB8888 plane uses the configured
 * draw area at the top-left; pixels outside it remain black.
 */
int i915_gpu_drv_start(void);

/*
 * Presentation model: drawing APIs write the framebuffer returned by
 * i915_gpu_drv_framebuffer() and record the changed rectangle. A present
 * copies the pending region into the hidden scanout surface, flips the
 * plane to it, and returns after the hardware latched the flip at vblank,
 * so the displayed image never tears.
 *
 * Return values: 0 success, -1 display not started, -2 flip did not
 * latch within 100 ms (previous image stays displayed), -3 GPU fault.
 */

/* Presents the complete draw area (for callers writing pixels directly). */
int i915_gpu_drv_present(void);
/* Presents only regions changed since the last present; no-op if none. */
int i915_gpu_drv_present_dirty(void);
struct i915_gpu_present_timing {
    uint64_t copy_ticks;
    uint64_t flip_ticks;
    uint64_t total_ticks;
    uint32_t copied_bytes;
    uint32_t surface;
};
/*
 * Same presentation path as present_dirty, with ordered TSC timestamps.
 * copy includes MFENCE; flip includes register update and latch polling.
 * Output is valid only on success; zero bytes means nothing was presented.
 * Returns -4 for NULL output. TSC frequency conversion is caller-owned.
 */
int i915_gpu_drv_present_dirty_timed(struct i915_gpu_present_timing *timing);
/*
 * Marks a draw-area rectangle as changed. Needed only after writing the
 * framebuffer pointer directly; drawing APIs mark their own changes.
 */
int i915_gpu_drv_mark_dirty(uint32_t x, uint32_t y,
                            uint32_t width, uint32_t height);
/* Waits for the next frame start; -2 on timeout, -1 if not started. */
int i915_gpu_drv_wait_vblank(uint32_t timeout_ms);
/* Pipe A hardware frame counter, 0 before the display is started. */
uint32_t i915_gpu_drv_get_frame_count(void);

void i915_gpu_drv_get_status(struct i915_gpu_status *status);

/* Holds the driver lock across several calls (recursive per task). */
int i915_gpu_drv_lock(void);
void i915_gpu_drv_unlock(void);
/*
 * Disables plane, transcoder, and DDI port B output. The framebuffer is
 * kept; i915_gpu_drv_start() turns the display back on with it.
 * Returns 0, or -2/-3 if plane/transcoder did not disable, -4 on fault.
 */
int i915_gpu_drv_stop(void);
/*
 * Stops the display, restores the CPU mapping of BAR2 to UC, and marks
 * the driver uninitialised. i915_gpu_drv_init() may be called again.
 * A registered lifetime guard may refuse before any shutdown side effect.
 */
int i915_gpu_drv_shutdown(void);

#endif
