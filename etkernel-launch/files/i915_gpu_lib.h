#ifndef I915_GPU_LIB_H
#define I915_GPU_LIB_H

/*
 * i915_gpu_lib - easy-to-use drawing library on top of i915_gpu_drv.
 *
 *   1. Initialization / resolution : init, mode list, select, switch
 *   2. Shapes                       : pixel, line, rect, circle, triangle
 *   3. Text                         : FreeType fonts, UTF-8, alignment
 *   4. Presentation                 : CPU/GPU/AUTO update (flip at vblank)
 *
 * Typical use:
 *
 *   struct i915_gpu_lib_config config;
 *
 *   i915_gpu_lib_default_config(&config);
 *   config.log_fn = cst_puts;
 *   config.font_data = ricty_diminished_discord_regular_data;
 *   config.font_data_size = ricty_diminished_discord_regular_size;
 *   if (i915_gpu_lib_init(&config) == I915_GPU_LIB_OK) {
 *       i915_gpu_lib_fill_rect(10, 10, 200, 100, I915_GPU_COLOR_BLUE);
 *       i915_gpu_lib_draw_text(NULL, 20, 20, "Hello", I915_GPU_COLOR_WHITE);
 *       i915_gpu_lib_update();
 *   }
 *
 * All coordinates are signed screen pixels (origin top-left); everything is
 * clipped to the screen and to the clip rectangle. Drawing writes an
 * off-screen framebuffer; nothing is visible until i915_gpu_lib_update().
 *
 * Concurrency: every function is task-context only and serialized by the
 * driver's recursive lock. Wrap a multi-call frame in begin()/end() so other
 * tasks cannot present a half-drawn frame.
 */

#include <stdint.h>

#include "i915_gpu_drv.h"

/* ---- Result codes ---------------------------------------------------- */

enum i915_gpu_lib_result {
    I915_GPU_LIB_OK = 0,
    I915_GPU_LIB_ERR_PARAM = -1,        /* invalid argument */
    I915_GPU_LIB_ERR_STATE = -2,        /* not initialised / wrong state */
    I915_GPU_LIB_ERR_UNSUPPORTED = -3,  /* mode or glyph format unsupported */
    I915_GPU_LIB_ERR_TIMEOUT = -4,      /* flip/vblank timed out */
    I915_GPU_LIB_ERR_DEVICE = -5,       /* hardware or GPU fault */
    I915_GPU_LIB_ERR_FONT = -6,         /* FreeType failure */
    I915_GPU_LIB_ERR_LOCK = I915_GPU_ERR_LOCK
};

enum i915_gpu_lib_render_backend {
    I915_GPU_LIB_BACKEND_CPU = 0,
    I915_GPU_LIB_BACKEND_GPU = 1,
    I915_GPU_LIB_BACKEND_AUTO = 2
};

/* ---- Colors (XRGB8888) ----------------------------------------------- */

typedef uint32_t i915_gpu_color_t;

#define I915_GPU_RGB(r, g, b) \
    ((i915_gpu_color_t)(0xFF000000U | (((uint32_t)(r) & 0xFFU) << 16) | \
                        (((uint32_t)(g) & 0xFFU) << 8) | \
                        ((uint32_t)(b) & 0xFFU)))

#define I915_GPU_COLOR_BLACK    I915_GPU_RGB(0x00, 0x00, 0x00)
#define I915_GPU_COLOR_WHITE    I915_GPU_RGB(0xFF, 0xFF, 0xFF)
#define I915_GPU_COLOR_GRAY     I915_GPU_RGB(0x80, 0x80, 0x80)
#define I915_GPU_COLOR_RED      I915_GPU_RGB(0xFF, 0x00, 0x00)
#define I915_GPU_COLOR_GREEN    I915_GPU_RGB(0x00, 0xFF, 0x00)
#define I915_GPU_COLOR_BLUE     I915_GPU_RGB(0x00, 0x00, 0xFF)
#define I915_GPU_COLOR_YELLOW   I915_GPU_RGB(0xFF, 0xFF, 0x00)
#define I915_GPU_COLOR_CYAN     I915_GPU_RGB(0x00, 0xFF, 0xFF)
#define I915_GPU_COLOR_MAGENTA  I915_GPU_RGB(0xFF, 0x00, 0xFF)

/* ---- 1. Initialization and resolution -------------------------------- */

struct i915_gpu_lib_config {
    i915_gpu_log_fn log_fn;          /* NULL: no driver log */
    /*
     * Initial resolution. width == 0 selects the monitor's EDID preferred
     * mode (falls back to 1920x1080@60 when it matches no supported mode).
     * refresh_hz == 0 picks the first supported mode of that size.
     */
    uint32_t width;
    uint32_t height;
    uint32_t refresh_hz;
    i915_gpu_color_t background;     /* screen color after init/mode switch */
    /* Optional default font (TrueType/OpenType image kept by the caller). */
    const uint8_t *font_data;
    uint32_t font_data_size;
    uint32_t font_pixel_size;        /* 0: 24 px */
};

/* Fills config with: EDID auto mode, black background, no font. */
void i915_gpu_lib_default_config(struct i915_gpu_lib_config *config);
/*
 * Initialises the GPU, selects the resolution, starts the display, clears
 * it to the background color, and opens the default font if given.
 * config may be NULL for the defaults.
 */
int i915_gpu_lib_init(const struct i915_gpu_lib_config *config);
/* Closes the default font, stops the display, and releases the GPU. */
int i915_gpu_lib_shutdown(void);
int i915_gpu_lib_is_ready(void);

/* Supported resolutions (driver's fixed HDMI modes, in preference order). */
uint32_t i915_gpu_lib_get_mode_count(void);
int i915_gpu_lib_get_mode(uint32_t index, struct i915_gpu_mode_info *mode);
/* Finds width x height (refresh_hz 0 = any); ERR_UNSUPPORTED if none. */
int i915_gpu_lib_find_mode(uint32_t width, uint32_t height,
                           uint32_t refresh_hz,
                           struct i915_gpu_mode_info *mode);
int i915_gpu_lib_get_current_mode(struct i915_gpu_mode_info *mode);
/* Monitor's EDID preferred mode; ERR_UNSUPPORTED if unknown/unmatched. */
int i915_gpu_lib_get_preferred_mode(struct i915_gpu_mode_info *mode);
/*
 * Switches the resolution. While the display runs this performs a safe
 * modeset (previous mode is restored on failure), then clears the screen
 * to the background color and presents it. Clip rectangle is reset.
 */
int i915_gpu_lib_set_mode(enum i915_gpu_display_mode mode);
int i915_gpu_lib_set_resolution(uint32_t width, uint32_t height,
                                uint32_t refresh_hz);
/* Current drawable screen size (0 when not initialised). */
uint32_t i915_gpu_lib_width(void);
uint32_t i915_gpu_lib_height(void);

/* ---- 2. Shapes ------------------------------------------------------- */

/* Groups drawing calls into one atomic frame (recursive per task). */
int i915_gpu_lib_begin(void);
void i915_gpu_lib_end(void);

int i915_gpu_lib_set_clip(int32_t x, int32_t y,
                          uint32_t width, uint32_t height);
void i915_gpu_lib_reset_clip(void);

/* Fills the clip rectangle (whole screen by default). */
int i915_gpu_lib_clear(i915_gpu_color_t color);
int i915_gpu_lib_draw_pixel(int32_t x, int32_t y, i915_gpu_color_t color);
int i915_gpu_lib_draw_line(int32_t x0, int32_t y0, int32_t x1, int32_t y1,
                           i915_gpu_color_t color);
int i915_gpu_lib_draw_rect(int32_t x, int32_t y, uint32_t width,
                           uint32_t height, i915_gpu_color_t color);
int i915_gpu_lib_fill_rect(int32_t x, int32_t y, uint32_t width,
                           uint32_t height, i915_gpu_color_t color);
/*
 * GPU color-BLT fill; also rasterizes into the RAM mirror and presents
 * immediately, including any other pending dirty pixels. The current clip
 * rectangle applies. This is not deferred by begin()/end().
 */
int i915_gpu_lib_fill_rect_gpu(int32_t x, int32_t y, uint32_t width,
                               uint32_t height, i915_gpu_color_t color);
int i915_gpu_lib_draw_circle(int32_t center_x, int32_t center_y,
                             uint32_t radius, i915_gpu_color_t color);
int i915_gpu_lib_fill_circle(int32_t center_x, int32_t center_y,
                             uint32_t radius, i915_gpu_color_t color);
int i915_gpu_lib_draw_triangle(int32_t x0, int32_t y0, int32_t x1,
                               int32_t y1, int32_t x2, int32_t y2,
                               i915_gpu_color_t color);
int i915_gpu_lib_fill_triangle(int32_t x0, int32_t y0, int32_t x1,
                               int32_t y1, int32_t x2, int32_t y2,
                               i915_gpu_color_t color);
/* Draws an image; see i915_gpu_drv_blit() for formats and source_bytes. */
int i915_gpu_lib_draw_image(const void *pixels, uint32_t pixels_bytes,
                            uint32_t stride, uint32_t width,
                            uint32_t height,
                            enum i915_gpu_pixel_format format,
                            int32_t x, int32_t y);

/* ---- 3. Text --------------------------------------------------------- */

enum i915_gpu_font_style {
    I915_GPU_FONT_REGULAR = 0,
    I915_GPU_FONT_BOLD = 1,
    I915_GPU_FONT_ITALIC = 2,
    I915_GPU_FONT_BOLD_ITALIC = 3
};

/* Horizontal | vertical alignment flags for draw_text_aligned(). */
#define I915_GPU_ALIGN_LEFT     0x00U
#define I915_GPU_ALIGN_CENTER   0x01U
#define I915_GPU_ALIGN_RIGHT    0x02U
#define I915_GPU_ALIGN_TOP      0x00U
#define I915_GPU_ALIGN_MIDDLE   0x10U
#define I915_GPU_ALIGN_BOTTOM   0x20U

/* Caller-owned font object; fields are read-only for the caller. */
struct i915_gpu_font {
    void *face;                     /* FT_Face */
    uint32_t pixel_size;
    enum i915_gpu_font_style style;
    int32_t ascender;               /* pixels above the baseline */
    int32_t descender;              /* pixels below the baseline (>= 0) */
    int32_t line_height;            /* baseline-to-baseline distance */
};

/*
 * Opens a font from memory. data must stay valid until font_close().
 * Requires i915_gpu_lib_init(); close fonts before shutdown.
 */
int i915_gpu_lib_font_open(struct i915_gpu_font *font, const uint8_t *data,
                           uint32_t data_size, uint32_t pixel_size);
int i915_gpu_lib_font_close(struct i915_gpu_font *font);
int i915_gpu_lib_font_set_size(struct i915_gpu_font *font,
                               uint32_t pixel_size);
int i915_gpu_lib_font_set_style(struct i915_gpu_font *font,
                                enum i915_gpu_font_style style);
/* Font opened from the config, or NULL. */
struct i915_gpu_font *i915_gpu_lib_default_font(void);

/*
 * Text is UTF-8; '\n' starts a new line. font NULL uses the default font.
 * (x, y) is the top-left corner of the first line.
 */
int i915_gpu_lib_measure_text(struct i915_gpu_font *font, const char *text,
                              uint32_t *width, uint32_t *height);
int i915_gpu_lib_draw_text(struct i915_gpu_font *font, int32_t x,
                           int32_t y, const char *text,
                           i915_gpu_color_t color);
/* Aligns each line inside the box using I915_GPU_ALIGN_* flags. */
int i915_gpu_lib_draw_text_aligned(struct i915_gpu_font *font, int32_t x,
                                   int32_t y, uint32_t width,
                                   uint32_t height, const char *text,
                                   i915_gpu_color_t color, uint32_t align);

/* ---- 4. Presentation ------------------------------------------------- */

/*
 * Shows regions changed since the last update (tear-free, at vblank).
 * Selects CPU or GPU from successful per-pixel update measurements.
 */
int i915_gpu_lib_update(void);
/*
 * Presents the current RAM drawing buffer using an explicitly selected
 * transfer backend. CPU and GPU transfer coalesced dirty-tile runs; GPU
 * stages each run and uploads it with BCS0 before one display flip. AUTO
 * uses successful CPU/GPU update measurements and retries a failed GPU
 * update with CPU only when the engine confirms it is safe to continue.
 * Rasterization is CPU-side except for fill_rect_gpu().
 */
int i915_gpu_lib_update_backend(enum i915_gpu_lib_render_backend backend);
/*
 * CPU dirty-rectangle update with driver TSC timing. Output valid only on
 * success; the successful sample also contributes to AUTO selection.
 */
int i915_gpu_lib_update_timed(struct i915_gpu_present_timing *timing);
/* CPU-presents the whole drawable area, including direct RAM writes. */
int i915_gpu_lib_update_all(void);
/* Waits for vblank; does not itself present or update drawing contents. */
int i915_gpu_lib_wait_vblank(uint32_t timeout_ms);

#endif
