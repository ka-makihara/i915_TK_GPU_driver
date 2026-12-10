/*
 * acrn_gpu_direct_test.c - diagnostic client for i915_gpu_drv
 */

#include <stdint.h>
#include <limits.h>
#include "i915_tkernel_3d_config.h"
#if defined(GPU_TEST_3D_RCS_STORE_ENTRY) && GPU_TEST_3D_RCS_STORE_ENTRY
#include <sys/segment.h>
#endif
#if GPU_TEST_3D_CONTEXT_TEST || GPU_TEST_3D_DMA_PFE_OBSERVE || \
    GPU_TEST_3D_DMA_CPU_PAGE_OBSERVE
#include "i915_dma_cpu_page_svc.c"
#endif
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR >= 2 && GPU_TEST_3D_RCS_TRIANGLE_COLOR <= 8
#include "i915_dma_pfe_validation.h"
#endif

#include "acrn_gpu_direct_test.h"
#include "i915_gpu_drv.h"
#include "i915_gpu_drv.c"
#ifndef GPU_TEST_3D_READONLY_ENTRY
#define GPU_TEST_3D_READONLY_ENTRY 0
#endif
#ifndef GPU_TEST_CUBE_ENTRY
#define GPU_TEST_CUBE_ENTRY 0
#endif
#ifndef GPU_TEST_3D_FORCEWAKE_ENTRY
#define GPU_TEST_3D_FORCEWAKE_ENTRY 0
#endif
#ifndef GPU_TEST_3D_CANDIDATE_ENTRY
#define GPU_TEST_3D_CANDIDATE_ENTRY 0
#endif
#ifndef GPU_TEST_3D_OBSERVE_ENTRY
#define GPU_TEST_3D_OBSERVE_ENTRY 0
#endif
#ifndef GPU_TEST_3D_RCS_STORE_ENTRY
#define GPU_TEST_3D_RCS_STORE_ENTRY 0
#endif
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE && \
    (GPU_TEST_CUBE_ENTRY || GPU_TEST_3D_READONLY_ENTRY || \
     GPU_TEST_3D_FORCEWAKE_ENTRY || GPU_TEST_3D_CANDIDATE_ENTRY || \
     GPU_TEST_3D_OBSERVE_ENTRY)
#error "camera frame application example conflicts with another GPU entry"
#endif
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE
int acrn_3d_app_example_run(void);
#endif
#ifndef GPU_TEST_3D_RCS_TRIANGLE
#define GPU_TEST_3D_RCS_TRIANGLE 0
#endif
#ifndef GPU_TEST_3D_RCS_PRESENT
#define GPU_TEST_3D_RCS_PRESENT 0
#endif
#ifndef GPU_TEST_3D_RCS_CUBE
#define GPU_TEST_3D_RCS_CUBE 0
#endif
#ifndef GPU_TEST_3D_RCS_CUBE_COLORS
#define GPU_TEST_3D_RCS_CUBE_COLORS 0
#endif
#if GPU_TEST_3D_RCS_CUBE_COLORS && !GPU_TEST_3D_RCS_CUBE
#error "RCS cube face colors require the cube experiment"
#endif
#ifndef GPU_TEST_3D_RCS_CUBE_ROTATE
#define GPU_TEST_3D_RCS_CUBE_ROTATE 0
#endif
#if GPU_TEST_3D_RCS_CUBE_ROTATE && !GPU_TEST_3D_RCS_CUBE_COLORS
#error "RCS cube rotation requires cube face colors"
#endif
#ifndef GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS
#define GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS 0
#endif
#if GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS && \
    (!GPU_TEST_3D_RCS_CUBE_COLORS || GPU_TEST_3D_RCS_CUBE_ROTATE)
#error "RCS two-submit test requires static colored cubes, not the rotation atlas"
#endif
#ifndef GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS
#define GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS 0
#endif
#if GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS && !GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS
#error "RCS finite rotation requires the private two-submit pipeline"
#endif
#ifndef GPU_TEST_3D_RCS_CUBE_SMOOTH
#define GPU_TEST_3D_RCS_CUBE_SMOOTH 0
#endif
#if GPU_TEST_3D_RCS_CUBE_SMOOTH && !GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS
#error "RCS smooth finite rotation requires private frame submissions"
#endif
#ifndef GPU_TEST_3D_RCS_CSB_TRACE
#define GPU_TEST_3D_RCS_CSB_TRACE 0
#endif
#if GPU_TEST_3D_RCS_CSB_TRACE && !GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS && \
    !GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES
#error "RCS CSB tracing requires private frame submissions"
#endif
#ifndef GPU_TEST_3D_RCS_CSB_TRACK
#define GPU_TEST_3D_RCS_CSB_TRACK 0
#endif
#if GPU_TEST_3D_RCS_CSB_TRACK && !GPU_TEST_3D_RCS_CSB_TRACE
#error "RCS CSB tracking requires CSB tracing"
#endif
#if GPU_TEST_3D_RCS_CUBE && !GPU_TEST_3D_RCS_TRIANGLE
#error "RCS cube experiment requires the triangle pipeline"
#endif
#if GPU_TEST_3D_RCS_PRESENT && !GPU_TEST_3D_RCS_TRIANGLE
#error "RCS HDMI presentation requires the triangle experiment"
#endif
#if GPU_TEST_3D_RCS_TRIANGLE && !GPU_TEST_3D_RCS_STORE_ENTRY
#error "RCS triangle experiment requires the dedicated RCS store entry"
#endif
#if (GPU_TEST_3D_READONLY_ENTRY + GPU_TEST_3D_FORCEWAKE_ENTRY + \
     GPU_TEST_3D_CANDIDATE_ENTRY + GPU_TEST_3D_OBSERVE_ENTRY + \
     GPU_TEST_3D_RCS_STORE_ENTRY + GPU_TEST_CUBE_ENTRY) > 1
#error "3D entry build modes are mutually exclusive"
#endif
#ifndef GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS
#if GPU_TEST_3D_READONLY_ENTRY || GPU_TEST_3D_FORCEWAKE_ENTRY || \
    GPU_TEST_3D_CANDIDATE_ENTRY || GPU_TEST_3D_OBSERVE_ENTRY || GPU_TEST_3D_RCS_STORE_ENTRY || GPU_TEST_CUBE_ENTRY
#define GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS 0
#else
#define GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS 1
#endif
#endif
#ifndef GPU_TEST_ENABLE_BCS_STARTUP_RESET
#if GPU_TEST_3D_READONLY_ENTRY || GPU_TEST_3D_FORCEWAKE_ENTRY || \
    GPU_TEST_3D_CANDIDATE_ENTRY || GPU_TEST_3D_OBSERVE_ENTRY || GPU_TEST_3D_RCS_STORE_ENTRY || GPU_TEST_CUBE_ENTRY
#define GPU_TEST_ENABLE_BCS_STARTUP_RESET 0
#else
#define GPU_TEST_ENABLE_BCS_STARTUP_RESET 1
#endif
#endif
#ifndef GPU_TEST_ENABLE_RCS_STOP_PROBE
#if GPU_TEST_3D_READONLY_ENTRY || GPU_TEST_3D_FORCEWAKE_ENTRY || \
    GPU_TEST_3D_CANDIDATE_ENTRY || GPU_TEST_3D_OBSERVE_ENTRY || GPU_TEST_3D_RCS_STORE_ENTRY || GPU_TEST_CUBE_ENTRY
#define GPU_TEST_ENABLE_RCS_STOP_PROBE 0
#else
#define GPU_TEST_ENABLE_RCS_STOP_PROBE 1
#endif
#endif
#ifndef GPU_TEST_ENABLE_RCS_STARTUP_RESET
#if GPU_TEST_3D_READONLY_ENTRY || GPU_TEST_3D_FORCEWAKE_ENTRY || \
    GPU_TEST_3D_CANDIDATE_ENTRY || GPU_TEST_3D_OBSERVE_ENTRY || GPU_TEST_3D_RCS_STORE_ENTRY || GPU_TEST_CUBE_ENTRY
#define GPU_TEST_ENABLE_RCS_STARTUP_RESET 0
#else
#define GPU_TEST_ENABLE_RCS_STARTUP_RESET 1
#endif
#endif
#ifndef GPU_TEST_ENABLE_RCS_TLB_PROBE
#if GPU_TEST_3D_READONLY_ENTRY || GPU_TEST_3D_FORCEWAKE_ENTRY || \
    GPU_TEST_3D_CANDIDATE_ENTRY || GPU_TEST_3D_OBSERVE_ENTRY || GPU_TEST_3D_RCS_STORE_ENTRY || GPU_TEST_CUBE_ENTRY
#define GPU_TEST_ENABLE_RCS_TLB_PROBE 0
#else
#define GPU_TEST_ENABLE_RCS_TLB_PROBE 1
#endif
#endif
#ifndef GPU_TEST_ENABLE_RCS_MEMORY_OBSERVATION
#if GPU_TEST_3D_READONLY_ENTRY || GPU_TEST_3D_FORCEWAKE_ENTRY || \
    GPU_TEST_3D_CANDIDATE_ENTRY || GPU_TEST_3D_OBSERVE_ENTRY || GPU_TEST_3D_RCS_STORE_ENTRY || GPU_TEST_CUBE_ENTRY
#define GPU_TEST_ENABLE_RCS_MEMORY_OBSERVATION 0
#else
#define GPU_TEST_ENABLE_RCS_MEMORY_OBSERVATION 1
#endif
#endif
#if (GPU_TEST_3D_READONLY_ENTRY || GPU_TEST_3D_FORCEWAKE_ENTRY || \
     GPU_TEST_3D_CANDIDATE_ENTRY || GPU_TEST_3D_OBSERVE_ENTRY || \
     GPU_TEST_3D_RCS_STORE_ENTRY || GPU_TEST_CUBE_ENTRY) && \
    (GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS || \
     GPU_TEST_ENABLE_BCS_STARTUP_RESET || \
     GPU_TEST_ENABLE_RCS_STOP_PROBE || \
     GPU_TEST_ENABLE_RCS_STARTUP_RESET || \
     GPU_TEST_ENABLE_RCS_TLB_PROBE || \
     GPU_TEST_ENABLE_RCS_MEMORY_OBSERVATION)
#error "3D diagnostic entry cannot be combined with engine probes"
#endif
#if GPU_TEST_ENABLE_BCS_STARTUP_RESET && !GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS
#error "BCS startup reset requires engine diagnostics"
#endif
#if GPU_TEST_ENABLE_RCS_STOP_PROBE && !GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS
#error "RCS stop probe requires engine diagnostics"
#endif
#if GPU_TEST_ENABLE_RCS_STARTUP_RESET && !GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS
#error "RCS startup reset requires engine diagnostics"
#endif
#if GPU_TEST_ENABLE_RCS_TLB_PROBE && !GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS
#error "RCS TLB probe requires engine diagnostics"
#endif
#if GPU_TEST_ENABLE_RCS_MEMORY_OBSERVATION && !GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS
#error "RCS memory observation requires engine diagnostics"
#endif
#define I915_GPU_ENGINE_WITH_DISPLAY_DRIVER
#include "i915_gpu_engine.c"
#undef I915_GPU_ENGINE_WITH_DISPLAY_DRIVER
#include "i915_gpu_render.c"
#include "i915_gpu_lib.c"
#include "i915_gpu_3d.c"
#include "i915_gpu_cube_demo.c"
#define I915_TKERNEL_3D_WITH_DISPLAY_DRIVER
#include "i915_tkernel_3d_lib.c"
#undef I915_TKERNEL_3D_WITH_DISPLAY_DRIVER
#include "ricty_diminished_discord_regular.h"

#include <ft2build.h>
#include FT_FREETYPE_H
#include FT_SYNTHESIS_H

#define GPU_TEST_DRAW_WIDTH     1280U
#define GPU_TEST_DRAW_HEIGHT    720U

#ifndef GPU_TEST_ENABLE_UPDATE_BENCHMARK
#define GPU_TEST_ENABLE_UPDATE_BENCHMARK 1
#endif

struct gpu_test_demo_timing {
    uint64_t draw_ticks;
    uint64_t total_ticks;
    struct i915_gpu_present_timing present;
};

static void gpu_test_fill_corner_tile(uint32_t *framebuffer,
                                      uint32_t origin_x,
                                      uint32_t origin_y,
                                      uint32_t tile_width,
                                      uint32_t tile_height)
{
    static const uint32_t color_bars[8] = {
        0xFFFFFFFFU, 0xFFFFFF00U, 0xFF00FFFFU, 0xFF00FF00U,
        0xFFFF00FFU, 0xFFFF0000U, 0xFF0000FFU, 0xFF000000U
    };
    uint32_t bar_end = tile_height / 4U;
    uint32_t gradient_end = (tile_height * 3U) / 4U;
    uint32_t y;

    for (y = 0U; y < tile_height; y++) {
        uint32_t *row = framebuffer +
            (origin_y + y) * I915_GPU_WIDTH + origin_x;
        uint32_t x;

        for (x = 0U; x < tile_width; x++) {
            uint32_t color;

            if (x < 4U || x >= tile_width - 4U ||
                y < 4U || y >= tile_height - 4U) {
                color = 0xFFFFFFFFU;
            } else if (y < bar_end) {
                color = color_bars[(x * 8U) / tile_width];
            } else if (y < gradient_end) {
                uint32_t gy = y - bar_end;
                uint32_t gh = gradient_end - bar_end;
                uint32_t red = (x * 255U) / (tile_width - 1U);
                uint32_t green = (gy * 255U) / gh;
                uint32_t blue = (x + y) & 0xffU;

                color = 0xFF000000U | (red << 16) | (green << 8) | blue;
                if ((x % 32U) == 0U || (gy % 32U) == 0U) {
                    color = 0xFF000000U;
                }
                if (x == (gy * tile_width) / gh ||
                    x + (gy * tile_width) / gh == tile_width - 1U) {
                    color = 0xFFFFFFFFU;
                }
            } else if (x < tile_width / 2U) {
                uint32_t gray = ((x * 16U) / (tile_width / 2U)) * 17U;

                if (gray > 255U) {
                    gray = 255U;
                }
                color = 0xFF000000U | (gray << 16) | (gray << 8) | gray;
            } else {
                color = ((((x / 8U) + (y / 8U)) & 1U) != 0U) ?
                    0xFFFFFFFFU : 0xFF000000U;
            }
            row[x] = color;
        }
    }
}

/*
 * Fills the active width x height area with a dark background, a white
 * outer border, and a diagnostic tile in each of the four corners. Pixels
 * outside the active area are black.
 */
static void gpu_test_fill_mode_pattern(uint32_t *framebuffer,
                                       uint32_t width,
                                       uint32_t height)
{
    uint32_t tile_width = width / 4U;
    uint32_t tile_height = height / 4U;
    uint32_t y;

    for (y = 0U; y < I915_GPU_HEIGHT; y++) {
        uint32_t *row = framebuffer + y * I915_GPU_WIDTH;
        uint32_t x;

        for (x = 0U; x < I915_GPU_WIDTH; x++) {
            uint32_t color = 0xFF000000U;

            if (x < width && y < height) {
                color = (x < 4U || x >= width - 4U ||
                         y < 4U || y >= height - 4U) ?
                    0xFFFFFFFFU : 0xFF101010U;
            }
            row[x] = color;
        }
    }

    gpu_test_fill_corner_tile(framebuffer, 0U, 0U,
        tile_width, tile_height);
    gpu_test_fill_corner_tile(framebuffer, width - tile_width, 0U,
        tile_width, tile_height);
    gpu_test_fill_corner_tile(framebuffer, 0U, height - tile_height,
        tile_width, tile_height);
    gpu_test_fill_corner_tile(framebuffer, width - tile_width,
        height - tile_height, tile_width, tile_height);
}

enum gpu_test_font_style {
    GPU_TEST_FONT_REGULAR,
    GPU_TEST_FONT_ITALIC,
    GPU_TEST_FONT_BOLD
};

static int gpu_test_apply_font_style(FT_GlyphSlot glyph,
                                     enum gpu_test_font_style style)
{
    if (style == GPU_TEST_FONT_ITALIC) {
        if (glyph->format != FT_GLYPH_FORMAT_OUTLINE) {
            cst_puts("GPU_DIRECT: italic requires an outline glyph\r\n");
            return -1;
        }
        FT_GlyphSlot_Oblique(glyph);
    } else if (style == GPU_TEST_FONT_BOLD) {
        if (glyph->format != FT_GLYPH_FORMAT_OUTLINE &&
            glyph->format != FT_GLYPH_FORMAT_BITMAP) {
            cst_puts("GPU_DIRECT: bold requires an outline or bitmap glyph\r\n");
            return -1;
        }
        FT_GlyphSlot_Embolden(glyph);
    }
    return 0;
}

static int gpu_test_draw_freetype_line(FT_Face face,
                                        const char *text,
                                        uint32_t pixel_size,
                                        int32_t region_left,
                                        uint32_t region_width,
                                        int32_t baseline_y,
                                        uint32_t color,
                                        enum gpu_test_font_style style)
{
    FT_Pos text_advance = 0;
    int32_t pen_x;
    const char *character;

    if (FT_Set_Pixel_Sizes(face, 0U, pixel_size) != 0) {
        cst_puts("GPU_DIRECT: font sizing failed\r\n");
        return -1;
    }

    for (character = text; *character != '\0'; character++) {
        FT_Error error = FT_Load_Char(
            face, (FT_ULong)(uint8_t)*character,
            FT_LOAD_DEFAULT | FT_LOAD_TARGET_NORMAL);

        if (error != 0) {
            cst_puts("GPU_DIRECT: FreeType glyph measure failed, error=");
            cst_puthex((uint32_t)error, 4);
            cst_puts("\r\n");
            return -1;
        }
        if (gpu_test_apply_font_style(face->glyph, style) != 0) {
            return -1;
        }
        text_advance += face->glyph->advance.x;
    }

    if (text_advance < 0) {
        cst_puts("GPU_DIRECT: invalid negative text advance\r\n");
        return -1;
    }

    {
        FT_Pos text_width = (text_advance + 32) >> 6;

        if (text_width > (FT_Pos)region_width) {
            cst_puts("GPU_DIRECT: test string exceeds region width: ");
            cst_puts(text);
            cst_puts("\r\n");
            return -1;
        }
        pen_x = region_left +
            ((int32_t)region_width - (int32_t)text_width) / 2;
    }

    for (character = text; *character != '\0'; character++) {
        FT_Error error;
        FT_GlyphSlot glyph;
        FT_Bitmap *bitmap;
        uint32_t pitch;
        uint32_t row;

        error = FT_Load_Char(face, (FT_ULong)(uint8_t)*character,
                             FT_LOAD_DEFAULT | FT_LOAD_TARGET_NORMAL);
        if (error != 0) {
            cst_puts("GPU_DIRECT: FreeType glyph load failed, error=");
            cst_puthex((uint32_t)error, 4);
            cst_puts("\r\n");
            return -1;
        }
        if (gpu_test_apply_font_style(face->glyph, style) != 0) {
            return -1;
        }
        error = FT_Render_Glyph(face->glyph, FT_RENDER_MODE_NORMAL);
        if (error != 0) {
            cst_puts("GPU_DIRECT: FreeType glyph render failed, error=");
            cst_puthex((uint32_t)error, 4);
            cst_puts("\r\n");
            return -1;
        }

        glyph = face->glyph;
        bitmap = &glyph->bitmap;
        if (bitmap->width != 0U && bitmap->rows != 0U) {
            if (bitmap->pixel_mode != FT_PIXEL_MODE_GRAY ||
                bitmap->num_grays != 256U || bitmap->pitch == INT_MIN) {
                cst_puts("GPU_DIRECT: unsupported FreeType bitmap format\r\n");
                return -1;
            }

            pitch = (bitmap->pitch < 0) ?
                (uint32_t)(-bitmap->pitch) : (uint32_t)bitmap->pitch;
            if (pitch < bitmap->width) {
                cst_puts("GPU_DIRECT: invalid FreeType bitmap pitch\r\n");
                return -1;
            }

            if (bitmap->pitch >= 0) {
                if (i915_gpu_drv_blend_gray8(
                        bitmap->buffer, bitmap->width, bitmap->rows, pitch,
                        pen_x + glyph->bitmap_left,
                        baseline_y - glyph->bitmap_top, color) != 0) {
                    cst_puts("GPU_DIRECT: glyph bitmap blend failed\r\n");
                    return -1;
                }
            } else {
                for (row = 0U; row < bitmap->rows; row++) {
                    uint32_t source_row = bitmap->rows - row - 1U;
                    const uint8_t *coverage =
                        bitmap->buffer + source_row * pitch;
                    int32_t glyph_x = pen_x + glyph->bitmap_left;
                    int32_t glyph_y = baseline_y - glyph->bitmap_top +
                        (int32_t)row;

                    if (i915_gpu_drv_blend_gray8(
                            coverage, bitmap->width, 1U, pitch,
                            glyph_x, glyph_y, color) != 0) {
                        cst_puts("GPU_DIRECT: glyph bitmap blend failed\r\n");
                        return -1;
                    }
                }
            }
        }
        pen_x += (int32_t)(glyph->advance.x >> 6);
    }
    return 0;
}

static char *gpu_test_append_text(char *out, const char *text)
{
    while (*text != '\0') {
        *out++ = *text++;
    }
    *out = '\0';
    return out;
}

static char *gpu_test_append_u32(char *out, uint32_t value)
{
    char digits[10];
    uint32_t count = 0U;

    do {
        digits[count++] = (char)('0' + (value % 10U));
        value /= 10U;
    } while (value != 0U);
    while (count != 0U) {
        *out++ = digits[--count];
    }
    *out = '\0';
    return out;
}

/*
 * Draws the mode label (Bold, top centre between the corner tiles) and eight
 * FreeType sample lines in the display centre. Sizes scale with the height
 * of the active draw area so every captured mode shows the same layout.
 */
static int gpu_test_draw_freetype_text(const struct i915_gpu_mode_info *mode,
                                       uint32_t mode_index)
{
    static const struct {
        uint32_t pixel_size;
        const char *text;
        uint32_t color;
        enum gpu_test_font_style style;
    } lines[] = {
        { 16U, "FreeType 16 px",             0x00ffffffU,
          GPU_TEST_FONT_REGULAR },
        { 24U, "Ricty Discord 24 px",        0x0000ffffU,
          GPU_TEST_FONT_REGULAR },
        { 32U, "Grayscale 32 px",            0x00ffff00U,
          GPU_TEST_FONT_REGULAR },
        { 40U, "XRGB8888 40 px",             0x00ff80ffU,
          GPU_TEST_FONT_REGULAR },
        { 48U, "Italic: FreeType 48 px",     0x00ffffffU,
          GPU_TEST_FONT_ITALIC },
        { 56U, "Bold: Ricty Discord 56 px",  0x0000ffffU,
          GPU_TEST_FONT_BOLD },
        { 64U, "Italic: Grayscale 64 px",    0x00ffff00U,
          GPU_TEST_FONT_ITALIC },
        { 80U, "Bold: XRGB8888 80 px",       0x00ff80ffU,
          GPU_TEST_FONT_BOLD }
    };
    FT_Library library;
    FT_Face face;
    FT_Error error;
    uint32_t line;
    uint32_t width = mode->width;
    uint32_t height = mode->height;
    uint32_t total_height = 0U;
    uint32_t label_size;
    uint32_t y;
    char label_mode[32];
    char label_clock[32];
    char *cursor;

    cursor = gpu_test_append_u32(label_mode, width);
    cursor = gpu_test_append_text(cursor, "x");
    cursor = gpu_test_append_u32(cursor, height);
    cursor = gpu_test_append_text(cursor, "@");
    (void)gpu_test_append_u32(cursor, mode->refresh_hz);
    cursor = gpu_test_append_text(label_clock, "No.");
    cursor = gpu_test_append_u32(cursor, mode_index);
    cursor = gpu_test_append_text(cursor, " ");
    cursor = gpu_test_append_u32(cursor, mode->pixel_clock_khz);
    (void)gpu_test_append_text(cursor, "kHz");

    label_size = height / 10U;
    if (label_size > width / 18U) {
        label_size = width / 18U;
    }

    error = FT_Init_FreeType(&library);
    if (error != 0) {
        cst_puts("GPU_DIRECT: FreeType initialization failed, error=");
        cst_puthex((uint32_t)error, 4);
        cst_puts("\r\n");
        return -1;
    }

    error = FT_New_Memory_Face(
        library,
        ricty_diminished_discord_regular_data,
        (FT_Long)ricty_diminished_discord_regular_size,
        0,
        &face);
    if (error != 0) {
        cst_puts("GPU_DIRECT: embedded font open failed, error=");
        cst_puthex((uint32_t)error, 4);
        cst_puts("\r\n");
        (void)FT_Done_FreeType(library);
        return -1;
    }

    {
        int32_t label_left = (int32_t)(width / 4U);
        uint32_t label_width = width / 2U;
        uint32_t label_y = (height / 4U - label_size * 2U) / 2U;

        if (gpu_test_draw_freetype_line(
                face, label_mode, label_size, label_left, label_width,
                (int32_t)(label_y + (label_size * 4U + 2U) / 5U),
                0x00ffffffU, GPU_TEST_FONT_BOLD) != 0 ||
            gpu_test_draw_freetype_line(
                face, label_clock, label_size, label_left, label_width,
                (int32_t)(label_y + label_size +
                          (label_size * 4U + 2U) / 5U),
                0x00ffff00U, GPU_TEST_FONT_BOLD) != 0) {
            (void)FT_Done_Face(face);
            (void)FT_Done_FreeType(library);
            return -1;
        }
    }

    for (line = 0U; line < sizeof(lines) / sizeof(lines[0]); line++) {
        uint32_t pixel_size = (lines[line].pixel_size * height) / 800U;

        total_height += (pixel_size < 8U) ? 8U : pixel_size;
    }
    y = height / 4U + (height / 2U - total_height) / 2U;

    for (line = 0U; line < sizeof(lines) / sizeof(lines[0]); line++) {
        uint32_t pixel_size = (lines[line].pixel_size * height) / 800U;
        int32_t baseline_y;

        if (pixel_size < 8U) {
            pixel_size = 8U;
        }
        baseline_y = (int32_t)(y + (pixel_size * 4U + 2U) / 5U);
        if (gpu_test_draw_freetype_line(
                face, lines[line].text, pixel_size, 0, width, baseline_y,
                lines[line].color, lines[line].style) != 0) {
            (void)FT_Done_Face(face);
            (void)FT_Done_FreeType(library);
            return -1;
        }
        y += pixel_size;
    }

    error = FT_Done_Face(face);
    if (error != 0) {
        cst_puts("GPU_DIRECT: FreeType face cleanup failed, error=");
        cst_puthex((uint32_t)error, 4);
        cst_puts("\r\n");
        (void)FT_Done_FreeType(library);
        return -1;
    }

    error = FT_Done_FreeType(library);
    if (error != 0) {
        cst_puts("GPU_DIRECT: FreeType cleanup failed, error=");
        cst_puthex((uint32_t)error, 4);
        cst_puts("\r\n");
        return -1;
    }

    return 0;
}

static void gpu_test_report_mode(uint32_t index,
                                const struct i915_gpu_mode_info *mode,
                                const struct i915_gpu_status *status)
{
    cst_puts("GPU_DIRECT: mode[");
    cst_putu64(index);
    cst_puts("]=");
    cst_putu64(mode->width);
    cst_putc('x');
    cst_putu64(mode->height);
    cst_putc('@');
    cst_putu64(mode->refresh_hz);
    cst_puts(" clock=");
    cst_putu64(mode->pixel_clock_khz);
    cst_puts("kHz PIPESRC=");
    cst_puthex(status->pipe_source, 8);
    cst_puts(" HTOTAL=");
    cst_puthex(status->trans_htotal, 8);
    cst_puts(" VTOTAL=");
    cst_puthex(status->trans_vtotal, 8);
    cst_puts(" PLANE_SIZE=");
    cst_puthex(status->plane_size, 8);
    cst_puts(" SURFLIVE=");
    cst_puthex(status->plane_surface_live, 8);
    cst_puts(" RING_FAULT=");
    cst_puthex(status->ring_fault, 8);
    cst_puts("\r\n");
}

static int gpu_test_wait_for_hotplug_recovery(void)
{
    struct i915_gpu_status status;
    int waiting = 0;

    for (;;) {
        i915_gpu_drv_get_status(&status);
        if (!status.hotplug_monitor_active) {
            return waiting ? -1 : 0;
        }
        if (status.hotplug_connected &&
            !status.hotplug_resume_pending &&
            status.display_started) {
            if (waiting) {
                cst_puts("GPU_DIRECT: HDMI reconnected; resuming test\r\n");
            }
            return waiting;
        }
        if (!status.hotplug_connected || status.hotplug_resume_pending) {
            if (!waiting) {
                cst_puts("GPU_DIRECT: HDMI disconnected; waiting for recovery\r\n");
                waiting = 1;
            }
            tk_dly_tsk((RELTIM)250U);
            continue;
        }
        return waiting ? -1 : 0;
    }
}

static int gpu_test_modeset_with_hotplug_wait(
    enum i915_gpu_display_mode mode)
{
    for (;;) {
        struct i915_gpu_status status;
        int result;

        if (gpu_test_wait_for_hotplug_recovery() < 0) {
            return -1;
        }
        result = i915_gpu_drv_modeset(mode);
        if (result == 0) {
            return 0;
        }
        i915_gpu_drv_get_status(&status);
        if (!status.hotplug_monitor_active ||
            (status.hotplug_connected &&
             !status.hotplug_resume_pending)) {
            return result;
        }
        if (gpu_test_wait_for_hotplug_recovery() < 0) {
            return result;
        }
        cst_puts("GPU_DIRECT: retrying interrupted mode switch\r\n");
    }
}

static int gpu_test_sweep_supported_modes(void)
{
    uint32_t mode_count = i915_gpu_drv_get_supported_mode_count();
    uint32_t *framebuffer = i915_gpu_drv_framebuffer();
    uint32_t index;
    uint32_t failures = 0U;

    if (framebuffer == 0 || mode_count == 0U) {
        cst_puts("GPU_DIRECT: framebuffer or supported modes unavailable\r\n");
        return -1;
    }

    cst_puts("GPU_DIRECT: sweeping ");
    cst_putu64(mode_count);
    cst_puts(" captured monitor modes with per-mode patterns\r\n");

    for (index = 0U; index < mode_count; index++) {
        struct i915_gpu_mode_info mode;
        struct i915_gpu_status status;
        int result;

retry_mode:
        if (i915_gpu_drv_get_supported_mode(index, &mode) != 0) {
            cst_puts("GPU_DIRECT: mode table lookup failed\r\n");
            return -1;
        }

        result = gpu_test_modeset_with_hotplug_wait(mode.mode);
        if (result != 0) {
            cst_puts("GPU_DIRECT: mode switch failed, index=");
            cst_putu64(index);
            cst_puts(" result=");
            cst_puthex((uint32_t)result, 8);
            cst_puts("\r\n");
            failures++;
            if (result == -4) {
                return -2;
            }
            continue;
        }

        if (i915_gpu_drv_set_draw_area(mode.width, mode.height) != 0) {
            cst_puts("GPU_DIRECT: draw-area update failed, index=");
            cst_putu64(index);
            cst_puts("\r\n");
            failures++;
            continue;
        }
        gpu_test_fill_mode_pattern(framebuffer, mode.width, mode.height);
        if (gpu_test_draw_freetype_text(&mode, index) != 0) {
            cst_puts("GPU_DIRECT: FreeType drawing failed, index=");
            cst_putu64(index);
            cst_puts("\r\n");
            failures++;
            continue;
        }
        result = i915_gpu_drv_present();
        if (result != 0) {
            int wait_result = gpu_test_wait_for_hotplug_recovery();

            if (wait_result > 0) {
                cst_puts("GPU_DIRECT: retrying interrupted mode pattern\r\n");
                goto retry_mode;
            }
            cst_puts("GPU_DIRECT: pattern present failed, index=");
            cst_putu64(index);
            cst_puts(" result=");
            cst_puthex((uint32_t)result, 8);
            cst_puts("\r\n");
            failures++;
            continue;
        }

        i915_gpu_drv_get_status(&status);
        gpu_test_report_mode(index, &mode, &status);
        tk_dly_tsk((RELTIM)5000U);
        if (gpu_test_wait_for_hotplug_recovery() < 0) {
            cst_puts("GPU_DIRECT: hotplug recovery wait failed\r\n");
            return -2;
        }
    }

    if (gpu_test_modeset_with_hotplug_wait(
            I915_GPU_MODE_1920X1080_60) != 0) {
        cst_puts("GPU_DIRECT: failed to restore 1920x1080@60\r\n");
        return -3;
    }
    if (i915_gpu_drv_set_draw_area(I915_GPU_WIDTH, I915_GPU_HEIGHT) != 0) {
        cst_puts("GPU_DIRECT: final 1920x1080 draw-area update failed\r\n");
        return -3;
    }
    {
        struct i915_gpu_mode_info final_mode;

        i915_gpu_drv_get_display_mode(&final_mode);
        gpu_test_fill_mode_pattern(
            framebuffer, final_mode.width, final_mode.height);
        if (gpu_test_draw_freetype_text(
                &final_mode, (uint32_t)final_mode.mode) != 0) {
            cst_puts("GPU_DIRECT: final FreeType drawing failed\r\n");
            return -3;
        }
    }
    if (i915_gpu_drv_present() != 0) {
        cst_puts("GPU_DIRECT: final 1920x1080 pattern present failed\r\n");
        return -3;
    }
    {
        struct i915_gpu_mode_info mode;
        struct i915_gpu_status status;

        i915_gpu_drv_get_display_mode(&mode);
        i915_gpu_drv_get_status(&status);
        cst_puts("GPU_DIRECT: final mode=");
        cst_putu64(mode.width);
        cst_putc('x');
        cst_putu64(mode.height);
        cst_putc('@');
        cst_putu64(mode.refresh_hz);
        cst_puts(" clock=");
        cst_putu64(mode.pixel_clock_khz);
        cst_puts("kHz PIPESRC=");
        cst_puthex(status.pipe_source, 8);
        cst_puts(" HTOTAL=");
        cst_puthex(status.trans_htotal, 8);
        cst_puts(" VTOTAL=");
        cst_puthex(status.trans_vtotal, 8);
        cst_puts(" PLANE_SIZE=");
        cst_puthex(status.plane_size, 8);
        cst_puts(" SURFLIVE=");
        cst_puthex(status.plane_surface_live, 8);
        cst_puts(" RING_FAULT=");
        cst_puthex(status.ring_fault, 8);
        cst_puts("\r\nGPU_DIRECT: hold final 1920x1080@60 for 10 seconds\r\n");
        tk_dly_tsk((RELTIM)10000U);
    }
    if (failures != 0U) {
        cst_puts("GPU_DIRECT: one or more captured modes failed\r\n");
        return -4;
    }
    cst_puts("GPU_DIRECT: all captured monitor modes passed\r\n");
    return 0;
}

#define GPU_TEST_ANIMATION_UPDATES 600U
#define GPU_TEST_ANIMATION_BOX_WIDTH 40U
#define GPU_TEST_ANIMATION_STEP 8U

static void gpu_test_put_status_line(const char *label, uint32_t value)
{
    cst_puts("GPU_DIRECT: ");
    cst_puts(label);
    cst_putu64(value);
    cst_puts("\r\n");
}

#define GPU_TEST_FEATURE_X 240U
#define GPU_TEST_FEATURE_Y 175U
#define GPU_TEST_FEATURE_W 800U
#define GPU_TEST_FEATURE_H 360U

static int gpu_test_draw_feature_labels(void)
{
    FT_Library library;
    FT_Face face;
    FT_Error error;
    int result = 0;
    int32_t x = (int32_t)GPU_TEST_FEATURE_X;
    int32_t y = (int32_t)GPU_TEST_FEATURE_Y;

    error = FT_Init_FreeType(&library);
    if (error != 0) {
        return -1;
    }
    error = FT_New_Memory_Face(library,
        ricty_diminished_discord_regular_data,
        (FT_Long)ricty_diminished_discord_regular_size, 0, &face);
    if (error != 0) {
        (void)FT_Done_FreeType(library);
        return -1;
    }

#define GPU_TEST_FEATURE_LABEL(text, size, left, width, baseline, color) \
    do { \
        if (result == 0) { \
            result = gpu_test_draw_freetype_line(face, text, size, \
                left, width, baseline, color, GPU_TEST_FONT_BOLD); \
        } \
    } while (0)
    GPU_TEST_FEATURE_LABEL("2D DRAW API - VISUAL CHECK", 30U,
        x + 16, GPU_TEST_FEATURE_W - 32U, y + 42, 0xffffffffU);
    GPU_TEST_FEATURE_LABEL("LINE", 22U, x + 20, 170U, y + 86, 0xffffffffU);
    GPU_TEST_FEATURE_LABEL("RECTANGLE", 22U, x + 210, 170U,
        y + 86, 0xffffff00U);
    GPU_TEST_FEATURE_LABEL("CIRCLE", 22U, x + 400, 170U,
        y + 86, 0xff00ffffU);
    GPU_TEST_FEATURE_LABEL("CLIPPING", 22U, x + 590, 190U,
        y + 86, 0xff80ff80U);
    GPU_TEST_FEATURE_LABEL("RGB565", 15U, x + 16, 130U,
        y + 246, 0xffffffffU);
    GPU_TEST_FEATURE_LABEL("RGB888", 15U, x + 154, 130U,
        y + 246, 0xffffffffU);
    GPU_TEST_FEATURE_LABEL("XRGB8888", 15U, x + 292, 130U,
        y + 246, 0xffffffffU);
    GPU_TEST_FEATURE_LABEL("ARGB8888", 15U, x + 430, 130U,
        y + 246, 0xffffffffU);
    GPU_TEST_FEATURE_LABEL("GRAY8 GLYPH", 17U, x + 600, 170U,
        y + 246, 0xffffd060U);
#undef GPU_TEST_FEATURE_LABEL

    (void)FT_Done_Face(face);
    (void)FT_Done_FreeType(library);
    return result;
}

static int gpu_test_draw_api_features(void)
{
    static const uint8_t rgb565_red[2] = { 0x00U, 0xf8U };
    static const uint8_t rgb888_blue[3] = { 0x00U, 0x00U, 0xffU };
    static const uint8_t xrgb_green[4] = { 0x00U, 0xffU, 0x00U, 0x00U };
    static const uint8_t argb_half_red[4] = { 0x00U, 0x00U, 0xffU, 0x80U };
    static const uint8_t glyph_shape[7] = {
        0x1cU, 0x22U, 0x22U, 0x3eU, 0x22U, 0x22U, 0x22U
    };
    static uint8_t glyph_coverage[28U * 28U];
    static uint16_t rgb565_tile[120U * 50U];
    static uint8_t rgb888_tile[120U * 50U * 3U];
    static uint8_t xrgb_tile[120U * 50U * 4U];
    static uint8_t argb_tile[120U * 50U * 4U];
    static uint32_t saved[GPU_TEST_FEATURE_W * GPU_TEST_FEATURE_H];
    uint32_t *framebuffer = i915_gpu_drv_framebuffer();
    struct i915_gpu_glyph glyph;
    uint32_t row;
    uint32_t index;
    uint32_t gy;
    uint32_t gx;
    int result = -1;
    int lock_result;

    if (framebuffer == 0) {
        return -1;
    }
    cst_puts("GPU_DIRECT: testing blit, primitives, clipping, text, pixel formats\r\n");
    lock_result = i915_gpu_drv_lock();
    if (lock_result != 0) {
        cst_puts("GPU_DIRECT: graphics feature test lock failed\r\n");
        return lock_result;
    }
    for (row = 0U; row < GPU_TEST_FEATURE_H; row++) {
        for (index = 0U; index < GPU_TEST_FEATURE_W; index++) {
            saved[row * GPU_TEST_FEATURE_W + index] =
                framebuffer[(GPU_TEST_FEATURE_Y + row) * I915_GPU_WIDTH +
                            GPU_TEST_FEATURE_X + index];
        }
    }

    result = i915_gpu_drv_set_clip_rect(
        GPU_TEST_FEATURE_X + 8U, GPU_TEST_FEATURE_Y + 8U, 32U, 24U);
    if (result != 0) {
        goto cleanup;
    }
    result = i915_gpu_drv_draw_rect(
        (int32_t)GPU_TEST_FEATURE_X + 10,
        (int32_t)GPU_TEST_FEATURE_Y + 10, 16U, 12U, 0xffffff00U);
    if (result != 0) {
        goto cleanup;
    }
    result = i915_gpu_drv_draw_line(
        (int32_t)GPU_TEST_FEATURE_X - 16,
        (int32_t)GPU_TEST_FEATURE_Y + 20,
        (int32_t)GPU_TEST_FEATURE_X + 52,
        (int32_t)GPU_TEST_FEATURE_Y + 20, 0xffffffffU);
    if (result != 0) {
        goto cleanup;
    }
    result = i915_gpu_drv_draw_circle(
        (int32_t)GPU_TEST_FEATURE_X + 24,
        (int32_t)GPU_TEST_FEATURE_Y + 20, 7U, 0xff00ffffU);
    if (result != 0) {
        goto cleanup;
    }

    result = i915_gpu_drv_blit(rgb565_red, sizeof(rgb565_red), 2U, 1U, 1U,
        I915_GPU_PIXEL_RGB565,
        (int32_t)GPU_TEST_FEATURE_X + 10,
        (int32_t)GPU_TEST_FEATURE_Y + 10);
    if (result == 0) {
        result = i915_gpu_drv_blit(rgb888_blue, sizeof(rgb888_blue), 3U,
            1U, 1U, I915_GPU_PIXEL_RGB888,
            (int32_t)GPU_TEST_FEATURE_X + 12,
            (int32_t)GPU_TEST_FEATURE_Y + 10);
    }
    if (result == 0) {
        result = i915_gpu_drv_blit(xrgb_green, sizeof(xrgb_green), 4U,
            1U, 1U, I915_GPU_PIXEL_XRGB8888,
            (int32_t)GPU_TEST_FEATURE_X + 14,
            (int32_t)GPU_TEST_FEATURE_Y + 10);
    }
    if (result == 0) {
        result = i915_gpu_drv_fill_rect(
            GPU_TEST_FEATURE_X + 16U, GPU_TEST_FEATURE_Y + 10U,
            1U, 1U, 0xff000000U);
    }
    if (result == 0) {
        result = i915_gpu_drv_blit(argb_half_red, sizeof(argb_half_red), 4U,
            1U, 1U, I915_GPU_PIXEL_ARGB8888,
            (int32_t)GPU_TEST_FEATURE_X + 16,
            (int32_t)GPU_TEST_FEATURE_Y + 10);
    }
    if (result != 0) {
        goto cleanup;
    }
    result = i915_gpu_drv_blit(rgb565_red, 1U, 2U, 1U, 1U,
        I915_GPU_PIXEL_RGB565,
        (int32_t)GPU_TEST_FEATURE_X + 10,
        (int32_t)GPU_TEST_FEATURE_Y + 12);
    if (result != -1) {
        cst_puts("GPU_DIRECT: blit source bounds check failed\r\n");
        result = -1;
        goto cleanup;
    }

    cst_puts("GPU_DIRECT: feature pixels RGB565=");
    cst_puthex(framebuffer[(GPU_TEST_FEATURE_Y + 10U) * I915_GPU_WIDTH +
                           GPU_TEST_FEATURE_X + 10U], 8);
    cst_puts(" RGB888=");
    cst_puthex(framebuffer[(GPU_TEST_FEATURE_Y + 10U) * I915_GPU_WIDTH +
                           GPU_TEST_FEATURE_X + 12U], 8);
    cst_puts(" XRGB8888=");
    cst_puthex(framebuffer[(GPU_TEST_FEATURE_Y + 10U) * I915_GPU_WIDTH +
                           GPU_TEST_FEATURE_X + 14U], 8);
    cst_puts(" ARGB8888=");
    cst_puthex(framebuffer[(GPU_TEST_FEATURE_Y + 10U) * I915_GPU_WIDTH +
                           GPU_TEST_FEATURE_X + 16U], 8);
    cst_puts(" clipped-out=");
    cst_puthex(framebuffer[(GPU_TEST_FEATURE_Y + 7U) * I915_GPU_WIDTH +
                           GPU_TEST_FEATURE_X + 7U], 8);
    cst_puts(" expected-clipped-out=");
    cst_puthex(saved[7U * GPU_TEST_FEATURE_W + 7U], 8);
    cst_puts("\r\n");

    if (framebuffer[(GPU_TEST_FEATURE_Y + 10U) * I915_GPU_WIDTH +
                    GPU_TEST_FEATURE_X + 10U] != 0xffff0000U ||
        framebuffer[(GPU_TEST_FEATURE_Y + 10U) * I915_GPU_WIDTH +
                    GPU_TEST_FEATURE_X + 12U] != 0xff0000ffU ||
        framebuffer[(GPU_TEST_FEATURE_Y + 10U) * I915_GPU_WIDTH +
                    GPU_TEST_FEATURE_X + 14U] != 0xff00ff00U ||
        framebuffer[(GPU_TEST_FEATURE_Y + 10U) * I915_GPU_WIDTH +
                    GPU_TEST_FEATURE_X + 16U] != 0xff800000U ||
        framebuffer[(GPU_TEST_FEATURE_Y + 20U) * I915_GPU_WIDTH +
                    GPU_TEST_FEATURE_X + 8U] != 0xffffffffU ||
        framebuffer[(GPU_TEST_FEATURE_Y + 7U) * I915_GPU_WIDTH +
                    GPU_TEST_FEATURE_X + 7U] !=
            saved[7U * GPU_TEST_FEATURE_W + 7U]) {
        cst_puts("GPU_DIRECT: graphics feature pixel checks failed\r\n");
        result = -1;
        goto cleanup;
    }

    i915_gpu_drv_reset_clip_rect();

    if (i915_gpu_drv_fill_rect(GPU_TEST_FEATURE_X, GPU_TEST_FEATURE_Y,
            GPU_TEST_FEATURE_W, GPU_TEST_FEATURE_H, 0xff101820U) != 0 ||
        i915_gpu_drv_draw_rect((int32_t)GPU_TEST_FEATURE_X,
            (int32_t)GPU_TEST_FEATURE_Y, GPU_TEST_FEATURE_W,
            GPU_TEST_FEATURE_H, 0xffffffffU) != 0 ||
        gpu_test_draw_feature_labels() != 0) {
        result = -1;
        goto cleanup;
    }

    result = i915_gpu_drv_draw_line(
        (int32_t)GPU_TEST_FEATURE_X + 30,
        (int32_t)GPU_TEST_FEATURE_Y + 105,
        (int32_t)GPU_TEST_FEATURE_X + 165,
        (int32_t)GPU_TEST_FEATURE_Y + 190, 0xffffffffU);
    if (result == 0) {
        result = i915_gpu_drv_draw_rect(
            (int32_t)GPU_TEST_FEATURE_X + 220,
            (int32_t)GPU_TEST_FEATURE_Y + 108,
            145U, 85U, 0xffffff00U);
    }
    if (result == 0) {
        result = i915_gpu_drv_draw_circle(
            (int32_t)GPU_TEST_FEATURE_X + 485,
            (int32_t)GPU_TEST_FEATURE_Y + 150,
            48U, 0xff00ffffU);
    }
    if (result != 0) {
        goto cleanup;
    }

    result = i915_gpu_drv_set_clip_rect(
        GPU_TEST_FEATURE_X + 620U, GPU_TEST_FEATURE_Y + 120U, 140U, 60U);
    if (result == 0) {
        result = i915_gpu_drv_draw_rect(
            (int32_t)GPU_TEST_FEATURE_X + 600,
            (int32_t)GPU_TEST_FEATURE_Y + 100,
            180U, 100U, 0xffff4040U);
    }
    i915_gpu_drv_reset_clip_rect();
    if (result == 0) {
        result = i915_gpu_drv_draw_rect(
            (int32_t)GPU_TEST_FEATURE_X + 620,
            (int32_t)GPU_TEST_FEATURE_Y + 120,
            140U, 60U, 0xff80ff80U);
    }
    if (result != 0) {
        goto cleanup;
    }

    for (index = 0U; index < 120U * 50U; index++) {
        rgb565_tile[index] = 0xf800U;
        rgb888_tile[index * 3U] = 0x00U;
        rgb888_tile[index * 3U + 1U] = 0x00U;
        rgb888_tile[index * 3U + 2U] = 0xffU;
        xrgb_tile[index * 4U] = 0x00U;
        xrgb_tile[index * 4U + 1U] = 0xffU;
        xrgb_tile[index * 4U + 2U] = 0x00U;
        xrgb_tile[index * 4U + 3U] = 0x00U;
        argb_tile[index * 4U] = 0x00U;
        argb_tile[index * 4U + 1U] = 0x00U;
        argb_tile[index * 4U + 2U] = 0xffU;
        argb_tile[index * 4U + 3U] = 0x80U;
    }
    result = i915_gpu_drv_blit(rgb565_tile, sizeof(rgb565_tile),
        120U * 2U, 120U, 50U, I915_GPU_PIXEL_RGB565,
        (int32_t)GPU_TEST_FEATURE_X + 20,
        (int32_t)GPU_TEST_FEATURE_Y + 260);
    if (result == 0) {
        result = i915_gpu_drv_blit(rgb888_tile, sizeof(rgb888_tile),
            120U * 3U, 120U, 50U, I915_GPU_PIXEL_RGB888,
            (int32_t)GPU_TEST_FEATURE_X + 158,
            (int32_t)GPU_TEST_FEATURE_Y + 260);
    }
    if (result == 0) {
        result = i915_gpu_drv_blit(xrgb_tile, sizeof(xrgb_tile),
            120U * 4U, 120U, 50U, I915_GPU_PIXEL_XRGB8888,
            (int32_t)GPU_TEST_FEATURE_X + 296,
            (int32_t)GPU_TEST_FEATURE_Y + 260);
    }
    if (result == 0) {
        result = i915_gpu_drv_blit(argb_tile, sizeof(argb_tile),
            120U * 4U, 120U, 50U, I915_GPU_PIXEL_ARGB8888,
            (int32_t)GPU_TEST_FEATURE_X + 434,
            (int32_t)GPU_TEST_FEATURE_Y + 260);
    }
    if (result != 0) {
        goto cleanup;
    }

    for (gy = 0U; gy < 7U; gy++) {
        for (gx = 0U; gx < 7U; gx++) {
            uint32_t bit = (glyph_shape[gy] >> (6U - gx)) & 1U;
            uint32_t sy;
            uint32_t sx;

            for (sy = 0U; sy < 4U; sy++) {
                for (sx = 0U; sx < 4U; sx++) {
                    glyph_coverage[(gy * 4U + sy) * 28U + gx * 4U + sx] =
                        bit ? 0xffU : 0U;
                }
            }
        }
    }
    glyph.coverage = glyph_coverage;
    glyph.coverage_bytes = sizeof(glyph_coverage);
    glyph.width = 28U;
    glyph.height = 28U;
    glyph.stride = 28U;
    glyph.bearing_x = 0;
    glyph.bearing_y = 28;
    glyph.advance_x = 36;
    result = i915_gpu_drv_draw_text(&glyph, 1U,
        (int32_t)GPU_TEST_FEATURE_X + 660,
        (int32_t)GPU_TEST_FEATURE_Y + 320, 0xffffd060U);
    if (result != 0) {
        goto cleanup;
    }

    result = i915_gpu_drv_present_dirty();
    if (result != 0) {
        goto cleanup;
    }
    cst_puts("GPU_DIRECT: visual drawing API card displayed for 10 seconds\r\n");
    tk_dly_tsk((RELTIM)10000U);
    result = 0;

cleanup:
    i915_gpu_drv_reset_clip_rect();
    for (row = 0U; row < GPU_TEST_FEATURE_H; row++) {
        for (index = 0U; index < GPU_TEST_FEATURE_W; index++) {
            framebuffer[(GPU_TEST_FEATURE_Y + row) * I915_GPU_WIDTH +
                        GPU_TEST_FEATURE_X + index] =
                saved[row * GPU_TEST_FEATURE_W + index];
        }
    }
    (void)i915_gpu_drv_mark_dirty(GPU_TEST_FEATURE_X, GPU_TEST_FEATURE_Y,
        GPU_TEST_FEATURE_W, GPU_TEST_FEATURE_H);
    if (i915_gpu_drv_present_dirty() != 0) {
        result = -1;
    }
    i915_gpu_drv_unlock();
    if (result != 0) {
        cst_puts("GPU_DIRECT: graphics feature test FAILED\r\n");
        return result;
    }
    cst_puts("GPU_DIRECT: blit/primitives/clipping/text/pixel formats passed\r\n");
    return 0;
}

/*
 * Verifies the vblank counter, full-frame page flips, and dirty-rectangle
 * presents. A tall box with vertical edges moves across the free band
 * below the centre text; tearing would show as a horizontal split in it.
 */
static int gpu_test_vblank_flip_partial(uint32_t width, uint32_t height)
{
    struct i915_gpu_status status;
    uint32_t start_frame;
    uint32_t end_frame;
    uint32_t band_left = width / 4U;
    uint32_t band_right = (width * 3U) / 4U;
    uint32_t box_top = (height * 3U) / 4U + 8U;
    uint32_t box_height = height - 8U - box_top;
    uint32_t box_x;
    uint32_t previous_live;
    uint32_t update;
    uint32_t flip_failures = 0U;
    uint32_t alternation_errors = 0U;
    int direction = 1;
    int result;

    start_frame = i915_gpu_drv_get_frame_count();
    tk_dly_tsk((RELTIM)1000U);
    end_frame = i915_gpu_drv_get_frame_count();
    gpu_test_put_status_line("vblank frames in 1000ms=",
        end_frame - start_frame);

    start_frame = i915_gpu_drv_get_frame_count();
    if (i915_gpu_drv_wait_vblank(100U) != 0) {
        cst_puts("GPU_DIRECT: wait_vblank timed out\r\n");
        return -1;
    }
    gpu_test_put_status_line("wait_vblank advanced frames=",
        i915_gpu_drv_get_frame_count() - start_frame);

    start_frame = i915_gpu_drv_get_frame_count();
    for (update = 0U; update < 5U; update++) {
        result = i915_gpu_drv_present();
        if (result != 0) {
            cst_puts("GPU_DIRECT: full present failed, result=");
            cst_puthex((uint32_t)result, 8);
            cst_puts("\r\n");
            return -1;
        }
    }
    gpu_test_put_status_line("5 full presents took frames=",
        i915_gpu_drv_get_frame_count() - start_frame);
    i915_gpu_drv_get_status(&status);
    gpu_test_put_status_line("aperture write-combining=", status.aperture_wc);

    i915_gpu_drv_get_status(&status);
    previous_live = status.plane_surface_live;
    box_x = band_left;
    cst_puts("GPU_DIRECT: dirty-rect animation start (");
    cst_putu64(GPU_TEST_ANIMATION_UPDATES);
    cst_puts(" updates)\r\n");
    start_frame = i915_gpu_drv_get_frame_count();
    for (update = 0U; update < GPU_TEST_ANIMATION_UPDATES; update++) {
        uint32_t next_x = box_x;
        uint32_t color = ((update / 60U) & 1U) ? 0xff00ffffU : 0xffff8000U;

        if (direction > 0) {
            if (next_x + GPU_TEST_ANIMATION_STEP + GPU_TEST_ANIMATION_BOX_WIDTH >
                    band_right) {
                direction = -1;
            } else {
                next_x += GPU_TEST_ANIMATION_STEP;
            }
        } else {
            if (next_x < band_left + GPU_TEST_ANIMATION_STEP) {
                direction = 1;
            } else {
                next_x -= GPU_TEST_ANIMATION_STEP;
            }
        }
        (void)i915_gpu_drv_fill_rect(box_x, box_top,
            GPU_TEST_ANIMATION_BOX_WIDTH, box_height, 0xff000000U);
        (void)i915_gpu_drv_fill_rect(next_x, box_top,
            GPU_TEST_ANIMATION_BOX_WIDTH, box_height, color);
        box_x = next_x;

        result = i915_gpu_drv_present_dirty();
        if (result != 0) {
            flip_failures++;
            if (result == -3) {
                cst_puts("GPU_DIRECT: GPU fault during animation\r\n");
                return -1;
            }
            continue;
        }
        i915_gpu_drv_get_status(&status);
        if (status.plane_surface_live == previous_live ||
            (status.plane_surface_live != 0x01000000U &&
             status.plane_surface_live != 0x01800000U)) {
            alternation_errors++;
        }
        previous_live = status.plane_surface_live;
    }
    end_frame = i915_gpu_drv_get_frame_count();

    gpu_test_put_status_line("animation frames elapsed=",
        end_frame - start_frame);
    gpu_test_put_status_line("animation flip failures=", flip_failures);
    gpu_test_put_status_line("animation SURFLIVE alternation errors=",
        alternation_errors);
    result = i915_gpu_drv_present_dirty();
    gpu_test_put_status_line("present_dirty with no changes result=",
        (uint32_t)result);
    i915_gpu_drv_get_status(&status);
    cst_puts("GPU_DIRECT: front buffer=");
    cst_putu64(status.front_buffer);
    cst_puts(" SURFLIVE=");
    cst_puthex(status.plane_surface_live, 8);
    cst_puts(" RING_FAULT=");
    cst_puthex(status.ring_fault, 8);
    cst_puts("\r\n");
    if (flip_failures != 0U || alternation_errors != 0U) {
        cst_puts("GPU_DIRECT: vblank/double-buffer test FAILED\r\n");
        return -1;
    }
    cst_puts("GPU_DIRECT: vblank/double-buffer/partial update passed\r\n");
    tk_dly_tsk((RELTIM)3000U);
    return 0;
}

#define GPU_TEST_CONCURRENT_UPDATES 300U

/* One box bouncing horizontally inside [left, right). */
struct gpu_test_bouncer {
    uint32_t left;
    uint32_t right;
    uint32_t top;
    uint32_t height;
    uint32_t x;
    int direction;
    uint32_t color;
    uint32_t failures;
    uint32_t updates;
};

static void gpu_test_bouncer_init(struct gpu_test_bouncer *box,
                                  uint32_t left, uint32_t right,
                                  uint32_t top, uint32_t height,
                                  uint32_t color)
{
    box->left = left;
    box->right = right;
    box->top = top;
    box->height = height;
    box->x = left;
    box->direction = 1;
    box->color = color;
    box->failures = 0U;
    box->updates = 0U;
}

/*
 * Moves the box one step and presents it. The erase, draw, and present
 * are one locked unit, so another task's present never shows this box
 * half drawn; the nested driver calls reuse the lock recursively.
 */
static void gpu_test_bouncer_step(struct gpu_test_bouncer *box)
{
    uint32_t next_x = box->x;

    if (i915_gpu_drv_lock() != 0) {
        box->failures++;
        return;
    }
    if (box->direction > 0) {
        if (next_x + GPU_TEST_ANIMATION_STEP + GPU_TEST_ANIMATION_BOX_WIDTH >
                box->right) {
            box->direction = -1;
        } else {
            next_x += GPU_TEST_ANIMATION_STEP;
        }
    } else {
        if (next_x < box->left + GPU_TEST_ANIMATION_STEP) {
            box->direction = 1;
        } else {
            next_x -= GPU_TEST_ANIMATION_STEP;
        }
    }
    if (i915_gpu_drv_fill_rect(box->x, box->top,
            GPU_TEST_ANIMATION_BOX_WIDTH, box->height, 0xff000000U) != 0 ||
        i915_gpu_drv_fill_rect(next_x, box->top,
            GPU_TEST_ANIMATION_BOX_WIDTH, box->height, box->color) != 0 ||
        i915_gpu_drv_present_dirty() != 0) {
        box->failures++;
    }
    box->x = next_x;
    box->updates++;
    i915_gpu_drv_unlock();
}

static struct gpu_test_bouncer gpu_test_helper_box;
static ID gpu_test_helper_done;

static void gpu_test_helper_task(INT stacd, void *exinf)
{
    uint32_t update;

    (void)stacd;
    (void)exinf;
    for (update = 0U; update < GPU_TEST_CONCURRENT_UPDATES; update++) {
        gpu_test_bouncer_step(&gpu_test_helper_box);
    }
    tk_sig_sem(gpu_test_helper_done, 1);
    tk_exd_tsk();
}

/*
 * Two tasks animate one box each (left and right half of the band below
 * the centre text) through the shared driver. Also checks that a task
 * holding the lock can write the framebuffer pointer directly.
 */
static int gpu_test_concurrent_tasks(uint32_t width, uint32_t height)
{
    struct gpu_test_bouncer main_box;
    struct i915_gpu_status status;
    T_CSEM csem;
    T_CTSK ctsk;
    T_RTSK rtsk;
    ID helper;
    uint32_t *framebuffer = i915_gpu_drv_framebuffer();
    uint32_t top = (height * 3U) / 4U + 8U;
    uint32_t box_height = height - 8U - top;
    uint32_t start_frame;
    uint32_t update;
    uint32_t y;
    int result;
    ER wait_result;

    cst_puts("GPU_DIRECT: lock test: direct framebuffer write under lock\r\n");
    result = i915_gpu_drv_lock();
    if (result == 0) {
        /* Clear what the single-task animation left in the band. */
        (void)i915_gpu_drv_fill_rect(width / 4U, top, width / 2U,
            box_height, 0xff000000U);
        for (y = top; y < top + box_height; y++) {
            framebuffer[y * I915_GPU_WIDTH + width / 2U] = 0xffffffffU;
        }
        result = i915_gpu_drv_mark_dirty(width / 2U, top, 1U, box_height);
        if (result == 0) {
            result = i915_gpu_drv_present_dirty();
        }
        i915_gpu_drv_unlock();
    }
    gpu_test_put_status_line("lock nested present result=",
        (uint32_t)result);
    if (result != 0) {
        return -1;
    }

    memset(&csem, 0, sizeof(csem));
    csem.sematr = TA_TFIFO;
    csem.isemcnt = 0;
    csem.maxsem = 1;
    gpu_test_helper_done = tk_cre_sem(&csem);
    if (gpu_test_helper_done < E_OK) {
        cst_puts("GPU_DIRECT: lock test semaphore creation failed\r\n");
        return -1;
    }
    if (tk_ref_tsk(TSK_SELF, &rtsk) < E_OK) {
        tk_del_sem(gpu_test_helper_done);
        return -1;
    }

    gpu_test_bouncer_init(&main_box, width / 4U, width / 2U - 2U,
        top, box_height, 0xff40ff40U);
    gpu_test_bouncer_init(&gpu_test_helper_box, width / 2U + 2U,
        (width * 3U) / 4U, top, box_height, 0xffff40ffU);

    memset(&ctsk, 0, sizeof(ctsk));
    ctsk.tskatr = TA_HLNG | TA_RNG0;
    ctsk.task = (FP)gpu_test_helper_task;
    ctsk.itskpri = rtsk.tskpri;
    ctsk.stksz = 0x2000;
    helper = tk_cre_tsk(&ctsk);
    if (helper < E_OK) {
        cst_puts("GPU_DIRECT: lock test task creation failed\r\n");
        tk_del_sem(gpu_test_helper_done);
        return -1;
    }

    cst_puts("GPU_DIRECT: lock test: two tasks drawing concurrently (");
    cst_putu64(GPU_TEST_CONCURRENT_UPDATES);
    cst_puts(" updates each)\r\n");
    start_frame = i915_gpu_drv_get_frame_count();
    tk_sta_tsk(helper, 0);
    for (update = 0U; update < GPU_TEST_CONCURRENT_UPDATES; update++) {
        gpu_test_bouncer_step(&main_box);
    }
    wait_result = tk_wai_sem(gpu_test_helper_done, 1, 30000);
    gpu_test_put_status_line("lock test frames elapsed=",
        i915_gpu_drv_get_frame_count() - start_frame);
    tk_del_sem(gpu_test_helper_done);
    if (wait_result < E_OK) {
        cst_puts("GPU_DIRECT: helper task did not finish\r\n");
        tk_ter_tsk(helper);
        tk_del_tsk(helper);
        return -1;
    }
    tk_del_tsk(helper);

    gpu_test_put_status_line("lock test main updates=", main_box.updates);
    gpu_test_put_status_line("lock test helper updates=",
        gpu_test_helper_box.updates);
    gpu_test_put_status_line("lock test main failures=", main_box.failures);
    gpu_test_put_status_line("lock test helper failures=",
        gpu_test_helper_box.failures);
    i915_gpu_drv_get_status(&status);
    cst_puts("GPU_DIRECT: lock test SURFLIVE=");
    cst_puthex(status.plane_surface_live, 8);
    cst_puts(" RING_FAULT=");
    cst_puthex(status.ring_fault, 8);
    cst_puts("\r\n");
    if (main_box.failures != 0U || gpu_test_helper_box.failures != 0U ||
        gpu_test_helper_box.updates != GPU_TEST_CONCURRENT_UPDATES ||
        status.ring_fault != 0U) {
        cst_puts("GPU_DIRECT: concurrent drawing test FAILED\r\n");
        return -1;
    }
    cst_puts("GPU_DIRECT: concurrent drawing test passed\r\n");
    tk_dly_tsk((RELTIM)3000U);
    return 0;
}

static void gpu_test_report_power(const char *label)
{
    struct i915_gpu_status status;

    i915_gpu_drv_get_status(&status);
    cst_puts("GPU_DIRECT: ");
    cst_puts(label);
    cst_puts(" started=");
    cst_putu64(status.display_started);
    cst_puts(" TRANSCONF=");
    cst_puthex(status.trans_conf, 8);
    cst_puts(" DDI_BUF_CTL=");
    cst_puthex(status.ddi_buf_ctl, 8);
    cst_puts(" PLANE_CTL=");
    cst_puthex(status.plane_control, 8);
    cst_puts(" RING_FAULT=");
    cst_puthex(status.ring_fault, 8);
    cst_puts("\r\n");
}

/* Stops the display, restarts it with the same image, then shuts down. */
static int gpu_test_stop_restart_shutdown(void)
{
    struct i915_gpu_status status;
    int result;

    cst_puts("GPU_DIRECT: stop test: display off for 5 seconds\r\n");
    result = i915_gpu_drv_stop();
    gpu_test_put_status_line("stop result=", (uint32_t)result);
    gpu_test_report_power("after stop:");
    i915_gpu_drv_get_status(&status);
    if (result != 0 || status.display_started != 0U ||
        (status.trans_conf & 0x80000000U) != 0U ||
        (status.ddi_buf_ctl & 0x80000000U) != 0U ||
        (status.plane_control & 0x80000000U) != 0U) {
        cst_puts("GPU_DIRECT: stop test FAILED\r\n");
        return -1;
    }
    gpu_test_put_status_line("present while stopped result=",
        (uint32_t)i915_gpu_drv_present());
    tk_dly_tsk((RELTIM)5000U);

    cst_puts("GPU_DIRECT: restart test: same image back for 5 seconds\r\n");
    result = i915_gpu_drv_start();
    if (result == -2) {
        int wait_result = gpu_test_wait_for_hotplug_recovery();

        result = wait_result < 0 ? wait_result : 0;
    }
    gpu_test_put_status_line("restart result=", (uint32_t)result);
    if (result == 0) {
        result = i915_gpu_drv_present();
        gpu_test_put_status_line("present after restart result=",
            (uint32_t)result);
    }
    gpu_test_report_power("after restart:");
    if (result != 0) {
        cst_puts("GPU_DIRECT: restart test FAILED\r\n");
        return -2;
    }
    tk_dly_tsk((RELTIM)5000U);

    result = i915_gpu_drv_shutdown();
    gpu_test_put_status_line("shutdown result=", (uint32_t)result);
    i915_gpu_drv_get_status(&status);
    gpu_test_put_status_line("after shutdown aperture write-combining=",
        status.aperture_wc);
    gpu_test_put_status_line("present after shutdown result=",
        (uint32_t)i915_gpu_drv_present());
    if (result != 0) {
        cst_puts("GPU_DIRECT: shutdown test FAILED\r\n");
        return -3;
    }
    cst_puts("GPU_DIRECT: stop/restart/shutdown passed\r\n");
    return 0;
}

static void gpu_test_lib_log_mode(const char *label,
                                  const struct i915_gpu_mode_info *mode)
{
    cst_puts(label);
    cst_putu64(mode->width);
    cst_putc('x');
    cst_putu64(mode->height);
    cst_putc('@');
    cst_putu64(mode->refresh_hz);
    cst_puts("\r\n");
}

static void gpu_test_lib_log_result(const char *label, int result)
{
    cst_puts("GPU_LIB: ");
    cst_puts(label);
    cst_puts(" result=");
    if (result < 0) {
        cst_putc('-');
        cst_putu64((uint32_t)(-result));
    } else {
        cst_putu64((uint32_t)result);
    }
    cst_puts("\r\n");
}

/* Draws a shapes + text demo screen sized to the current resolution. */
static int gpu_test_lib_draw_demo_measured(struct gpu_test_demo_timing *timing)
{
    uint64_t started = 0U, drawn = 0U, finished;
    if (timing != NULL) {
        started = gpu_present_timestamp();
    }
    struct i915_gpu_font *font = i915_gpu_lib_default_font();
    struct i915_gpu_mode_info mode;
    int32_t w = (int32_t)i915_gpu_lib_width();
    int32_t h = (int32_t)i915_gpu_lib_height();
    int32_t cell = w / 4;
    int32_t top = h / 4;
    int32_t size = (h / 4 < cell) ? h / 4 : cell;
    uint32_t text_w = 0U;
    uint32_t text_h = 0U;
    char label[48];
    char *cursor;
    int result;

    if (font == NULL || w <= 0 || h <= 0 ||
        i915_gpu_lib_get_current_mode(&mode) != I915_GPU_LIB_OK) {
        return -1;
    }
    cursor = gpu_test_append_text(label, "i915_gpu_lib ");
    cursor = gpu_test_append_u32(cursor, mode.width);
    cursor = gpu_test_append_text(cursor, "x");
    cursor = gpu_test_append_u32(cursor, mode.height);
    cursor = gpu_test_append_text(cursor, "@");
    (void)gpu_test_append_u32(cursor, mode.refresh_hz);

    result = i915_gpu_lib_begin();
    if (result != I915_GPU_LIB_OK) {
        return result;
    }
    result = i915_gpu_lib_clear(I915_GPU_RGB(0x10, 0x18, 0x30));
    if (result == I915_GPU_LIB_OK) {
        result = i915_gpu_lib_draw_rect(0, 0, (uint32_t)w, (uint32_t)h,
                                        I915_GPU_COLOR_WHITE);
    }

    /* Title (bold, centred) and multi-line UTF-8 text. */
    if (result == I915_GPU_LIB_OK)
        result = i915_gpu_lib_font_set_size(font, (uint32_t)(h / 14));
    if (result == I915_GPU_LIB_OK)
        result = i915_gpu_lib_font_set_style(font, I915_GPU_FONT_BOLD);
    if (result == I915_GPU_LIB_OK) {
        result = i915_gpu_lib_draw_text_aligned(font, 0, 0, (uint32_t)w,
            (uint32_t)top, label, I915_GPU_COLOR_YELLOW,
            I915_GPU_ALIGN_CENTER | I915_GPU_ALIGN_MIDDLE);
    }

    /* Row of shapes. */
    if (result == I915_GPU_LIB_OK) {
        result = i915_gpu_lib_fill_rect(cell / 8, top, (uint32_t)(size * 3 / 4),
            (uint32_t)(size * 3 / 4), I915_GPU_COLOR_RED);
    }
    if (result == I915_GPU_LIB_OK) {
        result = i915_gpu_lib_draw_rect(cell / 8 - 4, top - 4,
            (uint32_t)(size * 3 / 4 + 8), (uint32_t)(size * 3 / 4 + 8),
            I915_GPU_COLOR_WHITE);
    }
    if (result == I915_GPU_LIB_OK) {
        result = i915_gpu_lib_fill_circle(cell + cell / 2, top + size * 3 / 8,
            (uint32_t)(size * 3 / 8), I915_GPU_COLOR_GREEN);
    }
    if (result == I915_GPU_LIB_OK) {
        result = i915_gpu_lib_draw_circle(cell + cell / 2,
            top + size * 3 / 8, (uint32_t)(size * 3 / 8 + 6),
            I915_GPU_COLOR_WHITE);
    }
    if (result == I915_GPU_LIB_OK) {
        result = i915_gpu_lib_fill_triangle(cell * 2 + cell / 2, top,
            cell * 2 + cell / 8, top + size * 3 / 4,
            cell * 3 - cell / 8, top + size * 3 / 4, I915_GPU_COLOR_BLUE);
    }
    if (result == I915_GPU_LIB_OK) {
        result = i915_gpu_lib_draw_triangle(cell * 2 + cell / 2, top,
            cell * 2 + cell / 8, top + size * 3 / 4,
            cell * 3 - cell / 8, top + size * 3 / 4, I915_GPU_COLOR_WHITE);
    }
    {
        int32_t i;

        for (i = 0; i <= 8 && result == I915_GPU_LIB_OK; i++) {
            result = i915_gpu_lib_draw_line(cell * 3 + cell / 8, top,
                cell * 4 - cell / 8, top + (size * 3 / 4) * i / 8,
                I915_GPU_RGB(0xFF, 0x20 * i, 0x00));
        }
    }

    /* Text: styles, sizes, Japanese, alignment and measurement. */
    if (result == I915_GPU_LIB_OK)
        result = i915_gpu_lib_font_set_size(font, (uint32_t)(h / 20));
    if (result == I915_GPU_LIB_OK)
        result = i915_gpu_lib_font_set_style(font, I915_GPU_FONT_REGULAR);
    if (result == I915_GPU_LIB_OK) {
        result = i915_gpu_lib_draw_text(font, w / 16, h / 2 + h / 16,
            "Regular: ABC abc 123\n日本語テキスト表示",
            I915_GPU_COLOR_WHITE);
    }
    if (result == I915_GPU_LIB_OK)
        result = i915_gpu_lib_font_set_style(font, I915_GPU_FONT_ITALIC);
    if (result == I915_GPU_LIB_OK) {
        result = i915_gpu_lib_draw_text_aligned(font, 0, h / 2 + h / 16,
            (uint32_t)(w - w / 16), (uint32_t)(h / 8), "Italic right",
            I915_GPU_COLOR_CYAN, I915_GPU_ALIGN_RIGHT | I915_GPU_ALIGN_TOP);
    }
    if (result == I915_GPU_LIB_OK)
        result = i915_gpu_lib_font_set_style(font, I915_GPU_FONT_BOLD_ITALIC);
    if (result == I915_GPU_LIB_OK) {
        result = i915_gpu_lib_measure_text(font, "Measured box",
                                           &text_w, &text_h);
    }
    if (result == I915_GPU_LIB_OK) {
        int32_t box_x = (w - (int32_t)text_w) / 2;
        int32_t box_y = h - h / 8 - (int32_t)text_h / 2;

        result = i915_gpu_lib_fill_rect(box_x - 8, box_y - 4,
            text_w + 16U, text_h + 8U, I915_GPU_RGB(0x40, 0x40, 0x40));
        if (result == I915_GPU_LIB_OK) {
            result = i915_gpu_lib_draw_text(font, box_x, box_y,
                "Measured box", I915_GPU_COLOR_MAGENTA);
        }
    }
    if (result == I915_GPU_LIB_OK)
        result = i915_gpu_lib_font_set_style(font, I915_GPU_FONT_REGULAR);
    if (result == I915_GPU_LIB_OK) {
        if (timing != NULL) {
            drawn = gpu_present_timestamp();
            result = i915_gpu_lib_update_timed(&timing->present);
        } else {
            result = i915_gpu_lib_update();
        }
    }
    i915_gpu_lib_end();
    if (timing != NULL && result == I915_GPU_LIB_OK) {
        finished = gpu_present_timestamp();
        timing->draw_ticks = drawn - started;
        timing->total_ticks = finished - started;
    }
    return result;
}

static int gpu_test_lib_draw_demo(void)
{
    return gpu_test_lib_draw_demo_measured(NULL);
}

#if GPU_TEST_ENABLE_UPDATE_BENCHMARK
#include "i915_update_benchmark.c"
#endif

#if GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS
extern int i915_gpu_render_recovery_required;

static int gpu_test_library_backends(void)
{
    struct i915_gpu_draw_area saved_area;
    static const uint32_t sizes[][2] = {
        {1U, 1U}, {37U, 29U}, {640U, 480U}, {800U, 600U},
        {1024U, 768U}, {1280U, 720U}, {1280U, 1024U}, {1920U, 1080U}
    };
    uint32_t *pixels = i915_gpu_drv_framebuffer();
    uint32_t size, width, height, step, x, y, old_front;
    int result, restore_result;

    result = i915_gpu_drv_lock();
    if (result != 0)
        return result;
    i915_gpu_drv_get_draw_area(&saved_area);
    if (pixels == NULL) {
        cst_puts("GPU_LIB: ERROR: backend test drawing buffer unavailable\r\n");
        result = I915_GPU_LIB_ERR_STATE;
        goto restore_area;
    }

    for (size = 0U; size < sizeof(sizes) / sizeof(sizes[0]); size++) {
        width = sizes[size][0];
        height = sizes[size][1];
        if (width > saved_area.width || height > saved_area.height)
            continue;
        result = i915_gpu_drv_set_draw_area(width, height);
        if (result != 0)
            break;
        cst_puts("GPU_LIB: backend test size=");
        cst_putu64(width);
        cst_putc('x');
        cst_putu64(height);
        cst_puts("\r\n");
        for (step = 0U; step < 4U; step++) {
            enum i915_gpu_lib_render_backend backend =
                step == 0U || step == 2U ? I915_GPU_LIB_BACKEND_CPU :
                                          I915_GPU_LIB_BACKEND_GPU;
            volatile uint32_t *scanout;

            if (step == 0U) {
                result = i915_gpu_lib_clear(I915_GPU_RGB(0x12, 0x34, 0x56));
                if (result == I915_GPU_LIB_OK) {
                    for (y = 0U; y < height; y++)
                        for (x = 0U; x < width; x++)
                            pixels[y * (saved_area.stride / 4U) + x] =
                                0xFF000000U | (y * width + x);
                    result = i915_gpu_drv_mark_dirty(0U, 0U, width, height);
                }
            } else
                result = i915_gpu_lib_fill_rect(0, 0,
                    width < 19U ? width : 19U, height < 23U ? height : 23U,
                    I915_GPU_RGB(step * 0x30U, 0xA5, 0x5A));
            if (result != I915_GPU_LIB_OK)
                break;
            old_front = gpu_front_buffer;
            result = i915_gpu_lib_update_backend(backend);
            gpu_test_lib_log_result(backend == I915_GPU_LIB_BACKEND_GPU ?
                "backend GPU update" : "backend CPU update", result);
            if (result != I915_GPU_LIB_OK)
                break;
            if (gpu_front_buffer != (old_front ^ 1U) ||
                gpu_scanout_access_owner != NULL) {
                cst_puts("GPU_LIB: ERROR: backend flip/token state invalid\r\n");
                result = I915_GPU_LIB_ERR_STATE;
                break;
            }
            scanout = (volatile uint32_t *)(gpu_device.bar2_virt +
                gpu_surface_offsets[gpu_front_buffer]);
            for (y = 0U; y < height && result == I915_GPU_LIB_OK; y++) {
                for (x = 0U; x < width; x++) {
                    uint32_t index = y * (saved_area.stride / 4U) + x;

                    if (scanout[index] != pixels[index]) {
                        cst_puts("GPU_LIB: ERROR: backend scanout pixel mismatch\r\n");
                        result = I915_GPU_LIB_ERR_DEVICE;
                        break;
                    }
                }
            }
            if (result != I915_GPU_LIB_OK)
                break;
            cst_puts("GPU_LIB: PASS: backend displayed frame matches pixels=");
            cst_putu64(width * height);
            cst_puts("\r\n");
        }
        if (result != I915_GPU_LIB_OK)
            break;
    }
    if (result == I915_GPU_LIB_OK) {
        old_front = gpu_front_buffer;
        result = i915_gpu_lib_update_backend(
            (enum i915_gpu_lib_render_backend)99);
        if (result == I915_GPU_LIB_ERR_PARAM &&
            gpu_front_buffer == old_front) {
            cst_puts("GPU_LIB: PASS: invalid backend rejected without flip\r\n");
            result = I915_GPU_LIB_OK;
        } else {
            cst_puts("GPU_LIB: ERROR: invalid backend was not safely rejected\r\n");
            result = I915_GPU_LIB_ERR_DEVICE;
        }
    }
restore_area:
    if (!i915_gpu_render_recovery_required) {
        restore_result = i915_gpu_drv_set_draw_area(
            saved_area.width, saved_area.height);
        if (restore_result == 0)
            restore_result = i915_gpu_lib_update_all();
        if (restore_result != 0) {
            cst_puts("GPU_LIB: ERROR: backend test draw-area restoration failed\r\n");
            if (result == 0)
                result = restore_result;
        }
    }
    i915_gpu_drv_unlock();
    if (result == 0)
        cst_puts("GPU_LIB: PASS: explicit CPU/GPU backend integration complete\r\n");
    return result;
}

static int gpu_test_library_gpu_dirty_offset(void)
{
    struct i915_gpu_draw_area area;
    struct i915_gpu_dirty_rect dirty;
    uint32_t *pixels;
    volatile uint32_t *scanout;
    uint32_t x, y, px, py, index, old_front;
    uint32_t dirty_x, dirty_y, dirty_x1, dirty_y1;
    i915_gpu_color_t background = I915_GPU_RGB(0x18U, 0x29U, 0x3AU);
    i915_gpu_color_t prime = I915_GPU_RGB(0x46U, 0x57U, 0x68U);
    i915_gpu_color_t first = I915_GPU_RGB(0xD1U, 0x23U, 0x45U);
    i915_gpu_color_t second = I915_GPU_RGB(0x12U, 0xB4U, 0x76U);
    int result;

    result = i915_gpu_drv_lock();
    if (result != 0)
        return result;
    i915_gpu_drv_get_draw_area(&area);
    pixels = i915_gpu_drv_framebuffer();
    if (pixels == NULL || area.width < 64U || area.height < 48U) {
        cst_puts("GPU_LIB: ERROR: offset dirty test requires a larger drawable area\r\n");
        result = I915_GPU_LIB_ERR_UNSUPPORTED;
        goto unlock;
    }
    x = area.width / 3U;
    y = area.height / 3U;

    result = i915_gpu_lib_clear(background);
    if (result == I915_GPU_LIB_OK)
        result = i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_CPU);
    if (result != I915_GPU_LIB_OK)
        goto failed;

    for (index = 0U; index < 2U; index++) {
        pixels[y * (area.stride / 4U) + x] = prime + index;
        result = i915_gpu_drv_mark_dirty(x, y, 1U, 1U);
        if (result != 0)
            goto failed;
        result = i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_CPU);
        if (result != I915_GPU_LIB_OK)
            goto failed;
    }

    pixels[y * (area.stride / 4U) + x] = first;
    pixels[(y + 4U) * (area.stride / 4U) + x + 6U] = second;
    result = i915_gpu_drv_mark_dirty(x, y, 1U, 1U);
    if (result == 0)
        result = i915_gpu_drv_mark_dirty(x + 6U, y + 4U, 1U, 1U);
    if (result != 0)
        goto failed;
    dirty_x = x & ~15U;
    dirty_y = y & ~15U;
    dirty_x1 = ((x + 6U) / 16U + 1U) * 16U;
    dirty_y1 = ((y + 4U) / 16U + 1U) * 16U;
    if (dirty_x1 > area.width)
        dirty_x1 = area.width;
    if (dirty_y1 > area.height)
        dirty_y1 = area.height;
    result = i915_gpu_drv_get_dirty_rect(&dirty);
    if (result != 0 || dirty.x != dirty_x || dirty.y != dirty_y ||
        dirty.width != dirty_x1 - dirty_x ||
        dirty.height != dirty_y1 - dirty_y) {
        result = I915_GPU_LIB_ERR_DEVICE;
        goto failed;
    }

    old_front = gpu_front_buffer;
    result = i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_GPU);
    gpu_test_lib_log_result("offset dirty GPU update", result);
    if (result != I915_GPU_LIB_OK)
        goto failed;
    if (gpu_front_buffer != (old_front ^ 1U) ||
        gpu_scanout_access_owner != NULL) {
        result = I915_GPU_LIB_ERR_STATE;
        goto failed;
    }
    scanout = (volatile uint32_t *)(gpu_device.bar2_virt +
        gpu_surface_offsets[gpu_front_buffer]);
    for (py = 0U; py < area.height; py++) {
        for (px = 0U; px < area.width; px++) {
            i915_gpu_color_t expected = background;
            index = py * (area.stride / 4U) + px;
            if (px == x && py == y)
                expected = first;
            else if (px == x + 6U && py == y + 4U)
                expected = second;
            if (pixels[index] != expected || scanout[index] != expected) {
                result = I915_GPU_LIB_ERR_DEVICE;
                goto failed;
            }
        }
    }
    cst_puts("GPU_LIB: PASS: offset dirty tile runs and unchanged pixels match\r\n");
    result = I915_GPU_LIB_OK;
    goto unlock;

failed:
    cst_puts("GPU_LIB: ERROR: offset dirty GPU transfer or pixel check failed\r\n");
unlock:
    i915_gpu_drv_unlock();
    return result;
}

static int gpu_test_library_auto_backend(void)
{
    struct i915_gpu_draw_area area;
    uint32_t *pixels;
    uint32_t step, cpu_samples, gpu_samples;
    uint32_t px, py;
    uint32_t cpu_selected = 0U, gpu_selected = 0U;
    int result;

    result = i915_gpu_drv_lock();
    if (result != 0)
        return result;
    i915_gpu_drv_get_draw_area(&area);
    pixels = i915_gpu_drv_framebuffer();
    if (pixels == NULL || area.width < 40U || area.height < 24U) {
        cst_puts("GPU_LIB: ERROR: AUTO test requires a drawable framebuffer\r\n");
        result = I915_GPU_LIB_ERR_UNSUPPORTED;
        goto unlock;
    }

    gpu_lib_reset_backend_measurements();
    for (step = 0U; step < 6U; step++) {
        enum i915_gpu_lib_render_backend expected;
        uint32_t x0 = 8U + step * 4U;
        uint32_t y0 = 8U;
        uint32_t bucket;
        uint32_t index;
        uint64_t dirty_pixels;
        volatile uint32_t *scanout;

        result = i915_gpu_lib_fill_rect((int32_t)x0, (int32_t)y0,
            3U, 3U, I915_GPU_RGB(step * 31U, 0x72U, 0xC5U));
        if (result != I915_GPU_LIB_OK)
            break;
        result = gpu_lib_get_dirty_pixel_count(&dirty_pixels);
        if (result != I915_GPU_LIB_OK || dirty_pixels == 0U)
            break;
        bucket = gpu_lib_auto_bucket(dirty_pixels);
        cpu_samples = gpu_lib_backend_samples[0][bucket];
        gpu_samples = gpu_lib_backend_samples[1][bucket];
        if (cpu_samples < 2U || gpu_samples < 2U) {
            expected = cpu_samples <= gpu_samples ?
                I915_GPU_LIB_BACKEND_CPU : I915_GPU_LIB_BACKEND_GPU;
        } else if (((gpu_lib_auto_updates + 1U) & 15U) == 0U) {
            expected = gpu_lib_backend_ticks[0][bucket] <=
                gpu_lib_backend_ticks[1][bucket] ?
                I915_GPU_LIB_BACKEND_GPU : I915_GPU_LIB_BACKEND_CPU;
        } else {
            expected = gpu_lib_backend_ticks[0][bucket] <=
                gpu_lib_backend_ticks[1][bucket] ?
                I915_GPU_LIB_BACKEND_CPU : I915_GPU_LIB_BACKEND_GPU;
        }
        result = i915_gpu_lib_update();
        gpu_test_lib_log_result("AUTO backend update", result);
        if (result != I915_GPU_LIB_OK)
            break;

        if (expected == I915_GPU_LIB_BACKEND_CPU) {
            cpu_selected++;
            if (gpu_lib_backend_samples[0][bucket] != cpu_samples + 1U ||
                gpu_lib_backend_samples[1][bucket] != gpu_samples) {
                cst_puts("GPU_LIB: ERROR: AUTO CPU sample count mismatch; dirty pixels=");
                cst_putu64(dirty_pixels);
                cst_puts("\r\n");
                result = I915_GPU_LIB_ERR_DEVICE;
                break;
            }
        } else {
            gpu_selected++;
            if (gpu_lib_backend_samples[0][bucket] != cpu_samples ||
                gpu_lib_backend_samples[1][bucket] != gpu_samples + 1U) {
                cst_puts("GPU_LIB: ERROR: AUTO GPU sample count mismatch; dirty pixels=");
                cst_putu64(dirty_pixels);
                cst_puts("\r\n");
                result = I915_GPU_LIB_ERR_DEVICE;
                break;
            }
        }

        scanout = (volatile uint32_t *)(gpu_device.bar2_virt +
            gpu_surface_offsets[gpu_front_buffer]);
        for (py = 0U; py < area.height; py++) {
            for (px = 0U; px < area.width; px++) {
                index = py * (area.stride / 4U) + px;
                if (scanout[index] != pixels[index]) {
                    cst_puts("GPU_LIB: ERROR: AUTO pixel mismatch at ");
                    cst_putu64(px);
                    cst_puts(",");
                    cst_putu64(py);
                    cst_puts(" scanout=");
                    cst_puthex(scanout[index], 8U);
                    cst_puts(" framebuffer=");
                    cst_puthex(pixels[index], 8U);
                    cst_puts("\r\n");
                    result = I915_GPU_LIB_ERR_DEVICE;
                    break;
                }
            }
            if (result != I915_GPU_LIB_OK)
                break;
        }
        if (result != I915_GPU_LIB_OK)
            break;
        cst_puts("GPU_LIB: PASS: AUTO selected ");
        cst_puts(expected == I915_GPU_LIB_BACKEND_CPU ? "CPU" : "GPU");
        cst_puts(" from measured backend costs\r\n");
    }
    if (result == I915_GPU_LIB_OK &&
        (cpu_selected == 0U || gpu_selected == 0U)) {
        result = I915_GPU_LIB_ERR_DEVICE;
    }
    if (result == I915_GPU_LIB_OK)
        cst_puts("GPU_LIB: PASS: AUTO exploration and measured selection complete\r\n");
    else
        cst_puts("GPU_LIB: ERROR: AUTO backend selection or pixel check failed\r\n");
unlock:
    i915_gpu_drv_unlock();
    return result;
}

static int gpu_test_library_gpu_fill(void)
{
    struct i915_gpu_draw_area area;
    uint32_t *pixels;
    volatile uint32_t *scanout;
    uint32_t x = 64U, y = 48U, width = 31U, height = 23U;
    uint32_t clip_x = x + 5U, clip_y = y + 4U;
    uint32_t clip_width = 17U, clip_height = 11U;
    i915_gpu_color_t background = I915_GPU_RGB(0x13U, 0x27U, 0x39U);
    i915_gpu_color_t first_color = I915_GPU_RGB(0xE1U, 0x42U, 0x18U);
    i915_gpu_color_t clipped_color = I915_GPU_RGB(0x21U, 0xC4U, 0x87U);
    uint32_t px, py;
    uint32_t old_front;
    int result;

    result = i915_gpu_drv_lock();
    if (result != 0)
        return result;
    i915_gpu_drv_get_draw_area(&area);
    pixels = i915_gpu_drv_framebuffer();
    if (pixels == NULL || area.width < x + width ||
        area.height < y + height) {
        cst_puts("GPU_LIB: ERROR: GPU fill test requires a drawable area\r\n");
        result = I915_GPU_LIB_ERR_UNSUPPORTED;
        goto unlock;
    }

    result = i915_gpu_lib_clear(background);
    if (result == I915_GPU_LIB_OK)
        result = i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_CPU);
    if (result != I915_GPU_LIB_OK)
        goto failed;

    old_front = gpu_front_buffer;
    result = i915_gpu_lib_fill_rect_gpu((int32_t)x, (int32_t)y,
        width, height, first_color);
    gpu_test_lib_log_result("GPU color rectangle fill", result);
    if (result != I915_GPU_LIB_OK)
        goto failed;
    if (gpu_front_buffer != (old_front ^ 1U) ||
        gpu_scanout_access_owner != NULL) {
        result = I915_GPU_LIB_ERR_STATE;
        goto failed;
    }
    scanout = (volatile uint32_t *)(gpu_device.bar2_virt +
        gpu_surface_offsets[gpu_front_buffer]);
    for (py = 0U; py < area.height; py++) {
        for (px = 0U; px < area.width; px++) {
            uint32_t expected = px >= x && px < x + width &&
                py >= y && py < y + height ? first_color : background;
            uint32_t index = py * (area.stride / 4U) + px;

            if (pixels[index] != expected || scanout[index] != expected) {
                result = I915_GPU_LIB_ERR_DEVICE;
                goto failed;
            }
        }
    }
    cst_puts("GPU_LIB: PASS: GPU color BLT and RAM mirror match\r\n");

    result = i915_gpu_lib_set_clip((int32_t)clip_x, (int32_t)clip_y,
        clip_width, clip_height);
    if (result != I915_GPU_LIB_OK)
        goto failed;
    old_front = gpu_front_buffer;
    result = i915_gpu_lib_fill_rect_gpu((int32_t)x, (int32_t)y,
        width, height, clipped_color);
    i915_gpu_lib_reset_clip();
    gpu_test_lib_log_result("clipped GPU color rectangle fill", result);
    if (result != I915_GPU_LIB_OK)
        goto failed;
    if (gpu_front_buffer != (old_front ^ 1U) ||
        gpu_scanout_access_owner != NULL) {
        result = I915_GPU_LIB_ERR_STATE;
        goto failed;
    }
    scanout = (volatile uint32_t *)(gpu_device.bar2_virt +
        gpu_surface_offsets[gpu_front_buffer]);
    for (py = 0U; py < area.height; py++) {
        for (px = 0U; px < area.width; px++) {
            uint32_t expected = px >= clip_x && px < clip_x + clip_width &&
                py >= clip_y && py < clip_y + clip_height ?
                clipped_color : px >= x && px < x + width &&
                py >= y && py < y + height ? first_color : background;
            uint32_t index = py * (area.stride / 4U) + px;

            if (pixels[index] != expected || scanout[index] != expected) {
                result = I915_GPU_LIB_ERR_DEVICE;
                goto failed;
            }
        }
    }
    cst_puts("GPU_LIB: PASS: clipped GPU color BLT and RAM mirror match\r\n");

    old_front = gpu_front_buffer;
    result = i915_gpu_lib_fill_rect_gpu((int32_t)x, (int32_t)y,
        0U, height, first_color);
    if (result != I915_GPU_LIB_ERR_PARAM || gpu_front_buffer != old_front) {
        result = I915_GPU_LIB_ERR_DEVICE;
        goto failed;
    }
    cst_puts("GPU_LIB: PASS: invalid GPU fill rejected without flip\r\n");
    result = I915_GPU_LIB_OK;
    goto unlock;

failed:
    i915_gpu_lib_reset_clip();
    cst_puts("GPU_LIB: ERROR: GPU color rectangle fill or mirror check failed\r\n");
unlock:
    i915_gpu_drv_unlock();
    return result;
}
#endif

#if GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS
#include "i915_gpu_auto_load_shift_test.c"
#include "i915_gpu_auto_rect_size_test.c"
#include "i915_gpu_direct_rect_benchmark.c"
#endif

/*
 * Exercises the library API end to end: init (EDID preferred mode), mode
 * list, shapes and text, resolution switch, and switch back. The demo
 * screen is left on.
 */
static int gpu_test_library_api(void)
{
    struct i915_gpu_lib_config config;
    struct i915_gpu_mode_info mode;
    struct i915_gpu_mode_info initial;
    uint32_t index;
    int result;

    i915_gpu_lib_default_config(&config);
    config.log_fn = cst_puts;
    config.background = I915_GPU_RGB(0x00, 0x00, 0x40);
    config.font_data = ricty_diminished_discord_regular_data;
    config.font_data_size = ricty_diminished_discord_regular_size;
    config.font_pixel_size = 32U;
    result = i915_gpu_lib_init(&config);
    gpu_test_lib_log_result("init", result);
    if (result != I915_GPU_LIB_OK) {
        return result;
    }

    cst_puts("GPU_LIB: modes=");
    cst_putu64(i915_gpu_lib_get_mode_count());
    cst_puts("\r\n");
    for (index = 0U; index < i915_gpu_lib_get_mode_count(); index++) {
        if (i915_gpu_lib_get_mode(index, &mode) == I915_GPU_LIB_OK) {
            gpu_test_lib_log_mode("GPU_LIB:   mode ", &mode);
        }
    }
    if (i915_gpu_lib_get_preferred_mode(&mode) == I915_GPU_LIB_OK) {
        gpu_test_lib_log_mode("GPU_LIB: EDID preferred ", &mode);
    }
    (void)i915_gpu_lib_get_current_mode(&initial);
    gpu_test_lib_log_mode("GPU_LIB: current ", &initial);

#if GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS
    result = gpu_test_library_backends();
    if (result != I915_GPU_LIB_OK) {
        cst_puts("GPU_LIB: ERROR: explicit backend integration test failed\r\n");
        return result;
    }
    result = gpu_test_library_gpu_dirty_offset();
    if (result != I915_GPU_LIB_OK)
        return result;
    result = gpu_test_library_auto_backend();
    if (result != I915_GPU_LIB_OK)
        return result;
    result = gpu_test_library_gpu_fill();
    if (result != I915_GPU_LIB_OK)
        return result;
#endif

    result = gpu_test_lib_draw_demo();
    gpu_test_lib_log_result("draw demo", result);
    if (result != I915_GPU_LIB_OK) {
        return result;
    }
    tk_dly_tsk(3000);

    result = i915_gpu_lib_set_resolution(1280U, 720U, 60U);
    gpu_test_lib_log_result("set_resolution 1280x720@60", result);
    if (result == I915_GPU_LIB_OK) {
        (void)i915_gpu_lib_get_current_mode(&mode);
        gpu_test_lib_log_mode("GPU_LIB: current ", &mode);
        result = gpu_test_lib_draw_demo();
        gpu_test_lib_log_result("draw demo", result);
        tk_dly_tsk(3000);
    }
    gpu_test_lib_log_result("set_resolution 9999x9999 (expect -3)",
        i915_gpu_lib_set_resolution(9999U, 9999U, 0U));

    result = i915_gpu_lib_set_mode(initial.mode);
    gpu_test_lib_log_result("set_mode initial", result);
    if (result == I915_GPU_LIB_OK) {
        result = gpu_test_lib_draw_demo();
        gpu_test_lib_log_result("draw demo", result);
    }
    return result;
}

#if GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS
int i915_gpu_engine_diagnose_dma_buffer(void)
{
    static struct i915_gpu_engine_memory_plan dma_plan;
    static struct i915_gpu_engine_ppgtt_request dma_req;
    static struct i915_gpu_engine_ppgtt_image dma_img;
    static struct i915_gpu_engine_blt_batch_image dma_batch;
    static uint64_t dma_table_pages[I915_GPU_ENGINE_PPGTT_TABLES][512] __attribute__((aligned(4096)));
    static const uint32_t test_offsets[] = {
        0x000000U, 0x001000U, 0x003000U, 0x019000U,
        0x01B000U, 0x31C000U, 0x620000U, 0x7FFFFCU
    };
    static const uint32_t test_patterns[] = {
        0x5A5A5A5AU, 0xA5A5A5A5U, 0x12345678U, 0xEDCBA987U
    };
    volatile uint32_t *dma_base;
    uint32_t i, p, block, page, mapping;
    int result;

    cst_puts("I915_ENGINE: === Diagnosing ACRN Dedicated GPU DMA Buffer (8 MiB @ 0x40000000) ===\r\n");

    result = gpu_engine_map_dma_cpu(NULL);
    if (result != 0)
        return result;

    /* CPU direct read/write verification across the 8 MiB carve-out. */
    dma_base = (volatile uint32_t *)(uintptr_t)I915_GPU_ENGINE_ACRN_DMA_BASE;
    cst_puts("I915_ENGINE: testing CPU direct read/write at DMA base...\r\n");
    for (i = 0U; i < sizeof(test_offsets) / sizeof(test_offsets[0]); i++) {
        uint32_t off = test_offsets[i];
        volatile uint32_t *target = (volatile uint32_t *)((uintptr_t)dma_base + off);
        cst_puts("I915_ENGINE: testing offset 0x");
        cst_putu64(off);
        cst_puts("...\r\n");
        for (p = 0U; p < sizeof(test_patterns) / sizeof(test_patterns[0]); p++) {
            uint32_t pattern = test_patterns[p] ^ off;
            *target = pattern;
            if (*target != pattern) {
                cst_puts("I915_ENGINE: ERROR: DMA buffer CPU access failed at offset\r\n");
                return I915_GPU_ENGINE_ERR_MMIO;
            }
        }
        *target = 0U;
    }
    cst_puts("I915_ENGINE: PASS: CPU direct read/write access verified across 8 MiB boundary\r\n");

    /* Step 2: Canonical full-frame DMA memory plan (GPU virtual window at 0x02000000). */
    result = i915_gpu_engine_plan_dma_memory(0x02000000U, 65536U, &dma_plan);
    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: failed to plan DMA carve-out memory\r\n");
        return result;
    }
    if (dma_plan.blocks[4].bytes != I915_GPU_ENGINE_FRAME_BYTES ||
        dma_plan.blocks[5].bytes != I915_GPU_ENGINE_FRAME_BYTES ||
        dma_plan.blocks[5].offset + dma_plan.blocks[5].bytes > 0x620000U) {
        cst_puts("I915_ENGINE: ERROR: DMA memory plan layout invalid for 1024x768 frames\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    cst_puts("I915_ENGINE: PASS: Canonical DMA memory plan built (status, ctx, ring, batch, src, dst)\r\n");

    /* Step 3: PPGTT 1537-page mapping request and table image. */
    memset(&dma_req, 0, sizeof(dma_req));
    dma_req.generation = 1ULL;
    dma_req.virtual_base = 0x02000000ULL;
    dma_req.pat_index = 3U;
    dma_req.mapping_count = 1U + (dma_plan.blocks[4].bytes + dma_plan.blocks[5].bytes) / 4096U;
    if (dma_req.mapping_count != 1537U) {
        cst_puts("I915_ENGINE: ERROR: unexpected mapping count for full-frame PPGTT\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    for (i = 0U; i < I915_GPU_ENGINE_PPGTT_TABLES; i++) {
        dma_req.table_physical[i] = (uint64_t)(uintptr_t)&dma_table_pages[i][0];
    }
    mapping = 0U;
    for (block = 3U; block < I915_GPU_ENGINE_MEMORY_BLOCKS; block++) {
        for (page = 0U; page < dma_plan.blocks[block].bytes / 4096U; page++) {
            uint64_t offset = (uint64_t)dma_plan.blocks[block].offset + (uint64_t)page * 4096ULL;
            dma_req.mappings[mapping].virtual_address = dma_plan.aperture_offset + offset;
            dma_req.mappings[mapping].physical_address = dma_plan.stolen_phys + offset;
            mapping++;
        }
    }
    result = i915_gpu_engine_build_ppgtt(GPU_TEST_VENDOR_INTEL, GPU_TEST_DEVICE_ADL_N,
                                         &dma_req, &dma_img);
    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: failed to build PPGTT for DMA carve-out\r\n");
        return result;
    }
    result = i915_gpu_engine_verify_ppgtt(GPU_TEST_VENDOR_INTEL, GPU_TEST_DEVICE_ADL_N,
                                          &dma_req, &dma_img);
    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: failed to verify PPGTT for DMA carve-out\r\n");
        return result;
    }
    cst_puts("I915_ENGINE: PASS: 48-bit PPGTT tables (PML4/PDP/PD/PT0..3, 1537 pages) verified\r\n");

    /* Step 4: BLT fast-copy command batch packet generation. */
    result = i915_gpu_engine_build_blt_batch(GPU_TEST_VENDOR_INTEL, GPU_TEST_DEVICE_ADL_N,
                                            1ULL, &dma_plan, &dma_req, &dma_img, &dma_batch);
    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: failed to build BLT batch for DMA carve-out\r\n");
        return result;
    }
    result = i915_gpu_engine_verify_blt_batch(GPU_TEST_VENDOR_INTEL, GPU_TEST_DEVICE_ADL_N,
                                             1ULL, &dma_plan, &dma_req, &dma_img, &dma_batch);
    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: failed to verify BLT batch for DMA carve-out\r\n");
        return result;
    }
    cst_puts("I915_ENGINE: PASS: BLT fast copy packet (1024x768x4, 3 MiB) verified\r\n");
    cst_puts("I915_ENGINE: === Dedicated DMA buffer diagnosis complete: ALL PASS ===\r\n");

    return 0;
}


static int gpu_test_scanout_dma_benchmark(void)
{
    static uint32_t saved_pixels[786432];
    static struct i915_gpu_scanout_access access;
    struct i915_gpu_draw_area area;
    uint32_t i;
    int result, end_result, restore_result;

    i915_gpu_drv_get_draw_area(&area);
    result = i915_gpu_drv_set_draw_area(1024U, 768U);
    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: 1024x768 scanout DMA area unavailable\r\n");
        return result;
    }
    result = i915_gpu_drv_scanout_access_begin(&access);
    if (result == 0) {
        for (i = 0U; i < 786432U; i++) {
            volatile uint32_t *pixel =
                (volatile uint32_t *)((volatile uint8_t *)access.base +
                    (i / 1024U) * access.pitch_bytes) + i % 1024U;
            saved_pixels[i] = *pixel;
        }
        __asm__ volatile("mfence" ::: "memory");
        result = gpu_test_execute_dma_copy(&access, 0, NULL, 0U, 0U, 1,
            1024U, 768U, 0U, 0U, 0, 0U);
        if (result == 0)
            result = gpu_test_execute_dma_copy(&access, 1, NULL, 0U, 0U, 1,
                1024U, 768U, 0U, 0U, 0, 0U);
        if (i915_gpu_render_recovery_required) {
            cst_puts("I915_ENGINE: ERROR: scanout DMA still active; lock retained\r\n");
            return result;
        }
        for (i = 0U; i < 786432U; i++) {
            volatile uint32_t *pixel =
                (volatile uint32_t *)((volatile uint8_t *)access.base +
                    (i / 1024U) * access.pitch_bytes) + i % 1024U;
            *pixel = saved_pixels[i];
        }
        __asm__ volatile("mfence" ::: "memory");
        for (i = 0U; i < 786432U; i++) {
            volatile uint32_t *pixel =
                (volatile uint32_t *)((volatile uint8_t *)access.base +
                    (i / 1024U) * access.pitch_bytes) + i % 1024U;
            if (*pixel != saved_pixels[i]) {
                cst_puts("I915_ENGINE: ERROR: scanout content restoration mismatch\r\n");
                result = I915_GPU_ENGINE_ERR_STATE;
                break;
            }
        }
        end_result = i915_gpu_drv_scanout_access_end(&access);
        if (end_result != 0)
            result = end_result;
    } else {
        cst_puts("I915_ENGINE: ERROR: hidden scanout DMA lock unavailable\r\n");
    }
    restore_result = i915_gpu_drv_set_draw_area(area.width, area.height);
    if (restore_result != 0) {
        cst_puts("I915_ENGINE: ERROR: draw area restoration failed\r\n");
        return restore_result;
    }
    if (result == 0)
        cst_puts("I915_ENGINE: PASS: framebuffer DMA read/write verified; "
                 "hidden pixels and draw area restored\r\n");
    return result;
}
static ID gpu_test_dma_waiter;
static volatile int gpu_test_dma_waiter_result;

static void gpu_test_dma_waiter_task(INT stacd, void *exinf)
{
    (void)stacd;
    (void)exinf;
    gpu_test_dma_waiter_result = i915_gpu_engine_execute_dma_transfer();
    tk_ext_tsk();
}

/* Entry holds the driver lock and a journal. Never release the journal while
 * the helper might still enter the DMA API, even on a timeout. */
static int gpu_test_dma_task_refusal(void)
{
    T_CTSK ctsk;
    T_RTSK rtsk;
    uint32_t attempt;
    int waiting = 0;
    int dormant = 0;
    int result = I915_GPU_ENGINE_ERR_STATE;

    if (gpu_test_dma_waiter > 0 || gpu_lock_id <= 0 ||
        gpu_lock_owner != tk_get_tid() || gpu_lock_depth != 1U) {
        cst_puts("I915_ENGINE: ERROR: DMA task test requires sole driver "
                 "lock and no previous helper\r\n");
        return result;
    }
    if (tk_ref_tsk(TSK_SELF, &rtsk) < E_OK) {
        cst_puts("I915_ENGINE: ERROR: DMA task test priority query failed\r\n");
        return result;
    }
    memset(&ctsk, 0, sizeof(ctsk));
    ctsk.tskatr = TA_HLNG | TA_RNG0;
    ctsk.task = (FP)gpu_test_dma_waiter_task;
    ctsk.itskpri = rtsk.tskpri;
    ctsk.stksz = 0x2000;
    gpu_test_dma_waiter_result = I915_GPU_ENGINE_ERR_STATE;
    gpu_test_dma_waiter = tk_cre_tsk(&ctsk);
    if (gpu_test_dma_waiter <= 0) {
        cst_puts("I915_ENGINE: ERROR: DMA task test creation failed\r\n");
        return result;
    }
    if (tk_sta_tsk(gpu_test_dma_waiter, 0) < E_OK) {
        cst_puts("I915_ENGINE: ERROR: DMA task test start failed\r\n");
        if (tk_del_tsk(gpu_test_dma_waiter) < E_OK)
            cst_puts("I915_ENGINE: ERROR: DMA task test deletion failed\r\n");
        else
            gpu_test_dma_waiter = 0;
        return result;
    }
    for (attempt = 0U; attempt < 100U; attempt++) {
        if (tk_ref_tsk(gpu_test_dma_waiter, &rtsk) < E_OK) {
            cst_puts("I915_ENGINE: ERROR: DMA task wait query failed\r\n");
            break;
        }
        if ((rtsk.tskstat & TTS_WAI) != 0U &&
            rtsk.tskwait == TTW_MTX && rtsk.wid == gpu_lock_id) {
            waiting = 1;
            break;
        }
        if ((rtsk.tskstat & TTS_DMT) != 0U)
            break;
        if (tk_dly_tsk((RELTIM)10U) < E_OK) {
            cst_puts("I915_ENGINE: ERROR: DMA task wait delay failed\r\n");
            break;
        }
    }
    if (!waiting)
        cst_puts("I915_ENGINE: ERROR: DMA helper driver mutex wait "
                 "not observed; journal retained\r\n");

    i915_gpu_drv_unlock();
    for (attempt = 0U; attempt < 3000U; attempt++) {
        if (tk_ref_tsk(gpu_test_dma_waiter, &rtsk) < E_OK) {
            cst_puts("I915_ENGINE: ERROR: DMA task completion query failed\r\n");
            break;
        }
        if ((rtsk.tskstat & TTS_DMT) != 0U) {
            dormant = 1;
            break;
        }
        if (tk_dly_tsk((RELTIM)10U) < E_OK) {
            cst_puts("I915_ENGINE: ERROR: DMA task completion delay failed\r\n");
            break;
        }
    }
    if (!dormant) {
        /* Do not reacquire a lock that a stalled helper could own forever. */
        cst_puts("I915_ENGINE: ERROR: DMA helper not dormant; helper and "
                 "journal retained, abort tests without lock reacquisition\r\n");
        return result;
    }
    if (i915_gpu_drv_lock() != 0) {
        cst_puts("I915_ENGINE: ERROR: DMA task test lock reacquisition "
                 "failed; helper and journal retained\r\n");
        return result;
    }
    if (tk_del_tsk(gpu_test_dma_waiter) < E_OK) {
        cst_puts("I915_ENGINE: ERROR: DMA task test deletion failed; "
                 "journal retained\r\n");
        return result;
    }
    gpu_test_dma_waiter = 0;
    if (waiting && gpu_test_dma_waiter_result == I915_GPU_ENGINE_ERR_BUSY)
        result = 0;
    else
        cst_puts("I915_ENGINE: ERROR: DMA task BUSY/ordering not confirmed; "
                 "journal retained\r\n");
    return result;
}

static int gpu_test_dma_journal_refusal(void)
{
    static uint8_t backup[I915_GPU_ENGINE_ACRN_DMA_BYTES];
    const volatile uint8_t *dma =
        (const volatile uint8_t *)(uintptr_t)I915_GPU_ENGINE_ACRN_DMA_BASE;
    uint32_t i;
    int result = i915_gpu_drv_lock();

    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: DMA refusal test lock failed\r\n");
        return result;
    }
    if (i915_gpu_render_recovery_required || gpu_display_started ||
        gpu_scanout_access_owner != NULL || gpu_engine_staged_valid) {
        cst_puts("I915_ENGINE: ERROR: DMA refusal test requires stopped display "
                 "and no retained owner/recovery\r\n");
        result = I915_GPU_ENGINE_ERR_STATE;
        goto out;
    }
    result = i915_gpu_engine_ggtt_capture(
        0x02000000U, I915_GPU_ENGINE_ACRN_DMA_BYTES);
    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: DMA refusal journal capture failed\r\n");
        goto out;
    }
    for (i = 0U; i < I915_GPU_ENGINE_ACRN_DMA_BYTES; i++)
        backup[i] = dma[i];
    result = i915_gpu_engine_execute_dma_transfer();
    if (result != I915_GPU_ENGINE_ERR_BUSY) {
        cst_puts("I915_ENGINE: ERROR: DMA journal refusal not confirmed; "
                 "journal retained, abort tests\r\n");
        result = I915_GPU_ENGINE_ERR_STATE;
        goto out;
    }
    result = gpu_test_dma_task_refusal();
    if (result != 0)
        goto out;
    for (i = 0U; i < I915_GPU_ENGINE_ACRN_DMA_BYTES; i++) {
        if (dma[i] != backup[i]) {
            cst_puts("I915_ENGINE: ERROR: DMA changed during journal refusal; "
                     "journal retained, abort tests\r\n");
            result = I915_GPU_ENGINE_ERR_STATE;
            goto out;
        }
    }
    result = i915_gpu_engine_ggtt_verify();
    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: DMA refusal GGTT verification failed; "
                 "journal retained, abort tests\r\n");
        goto out;
    }
    result = i915_gpu_engine_ggtt_discard();
    if (result != 0) {
        cst_puts("I915_ENGINE: ERROR: DMA refusal journal release failed\r\n");
        goto out;
    }
    cst_puts("I915_ENGINE: PASS: DMA journal conflict returned BUSY; "
             "all 8388608 bytes and GGTT unchanged, journal released\r\n");
    cst_puts("I915_ENGINE: PASS: DMA helper waited on driver mutex, "
             "then returned BUSY after unlock; all 8388608 bytes and "
             "GGTT unchanged, helper deleted\r\n");
out:
    i915_gpu_drv_unlock();
    return result;
}
#endif

int acrn_gpu_direct_test_diagnostic_only(void)
{
    return GPU_TEST_3D_READONLY_ENTRY || GPU_TEST_3D_FORCEWAKE_ENTRY ||
        GPU_TEST_3D_CANDIDATE_ENTRY || GPU_TEST_3D_OBSERVE_ENTRY ||
        GPU_TEST_3D_RCS_STORE_ENTRY || GPU_TEST_CUBE_ENTRY;
}

/* Run only after the display driver is already initialized. Unlike the full
 * test entry point, this does not initialize/shutdown the driver or run
 * forcewake, BCS-stop, or TLB probes. */
int acrn_gpu_3d_readonly_test(void)
{
    i915_gpu_drv_set_log(cst_puts);
    return i915_tkernel_3d_diagnose();
}

int acrn_gpu_3d_readonly_entry(void)
{
    int result;

    i915_gpu_drv_set_log(cst_puts);
    if (i915_gpu_drv_init() != 0) {
        cst_puts("I915_3D: ERROR: read-only entry driver initialization failed\r\n");
        return -1;
    }
    result = acrn_gpu_3d_readonly_test();
    if (result != 0) {
        cst_puts("I915_3D: ERROR: read-only RCS snapshot failed\r\n");
        return result;
    }
    cst_puts("I915_3D: PASS: read-only RCS snapshot; no reset, forcewake, "
             "STOP/TLB probe, or RCS command submission\r\n");
    return 0;
}

int acrn_gpu_3d_forcewake_test(void)
{
    int result;

    i915_gpu_drv_set_log(cst_puts);
    result = i915_tkernel_3d_diagnose_forcewake();
    if (result != 0)
        cst_puts("I915_3D: ERROR: forcewake test failed; check cleanup log\r\n");
    return result;
}

int acrn_gpu_3d_forcewake_entry(void)
{
    int result;

    i915_gpu_drv_set_log(cst_puts);
    if (i915_gpu_drv_init() != 0) {
        cst_puts("I915_3D: ERROR: forcewake entry driver initialization failed\r\n");
        return -1;
    }
    result = acrn_gpu_3d_forcewake_test();
    if (result != 0)
        cst_puts("I915_3D: ERROR: powered RCS snapshot/wake release failed\r\n");
    return result;
}

int acrn_gpu_3d_candidate_entry(void)
{
    int result;

    i915_gpu_drv_set_log(cst_puts);
    if (i915_gpu_drv_init() != 0) {
        cst_puts("I915_3D: ERROR: candidate entry driver initialization failed\r\n");
        return -1;
    }
    result = acrn_gpu_3d_forcewake_test();
    if (result != 0) {
        cst_puts("I915_3D: ERROR: candidate entry stopped after forcewake failure\r\n");
        return result;
    }
    result = i915_tkernel_3d_diagnose_rcs_smoke();
    if (result != 0)
        cst_puts("I915_3D: ERROR: RAM-only RCS candidate verification failed\r\n");
    return result;
}

int acrn_gpu_3d_observe_entry(void)
{
    int result;

    i915_gpu_drv_set_log(cst_puts);
    if (i915_gpu_drv_init() != 0) {
        cst_puts("I915_3D: ERROR: observation entry driver initialization failed\r\n");
        return -1;
    }
    result = i915_gpu_engine_attach_lifecycle();
    if (result != 0) {
        cst_puts("I915_3D: ERROR: observation lifecycle guard unavailable\r\n");
        return result;
    }
    result = acrn_gpu_3d_forcewake_test();
    if (result != 0) {
        cst_puts("I915_3D: ERROR: observation stopped after forcewake failure\r\n");
        return result;
    }
    result = i915_tkernel_3d_diagnose_rcs_memory();
    if (result != 0) {
        cst_puts("I915_3D: ERROR: RCS memory observation failed; "
                 "check retained journal/recovery log, no further tests\r\n");
        return result;
    }
    cst_puts("I915_3D: OBSERVED: forcewake released and GGTT audit completed; "
             "firmware quiescence/ownership NOT VERIFIED, execution DISABLED\r\n");
    return 0;
}

int acrn_gpu_engine_readonly_test(void)
{
    i915_gpu_drv_set_log(cst_puts);
#if GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS
    cst_puts("I915_ENGINE: standalone read-only snapshot\r\n");
    return i915_gpu_engine_diagnose();
#else
    cst_puts("I915_ENGINE: diagnostics are disabled\r\n");
    return -1;
#endif
}

#if GPU_TEST_3D_RCS_STORE_ENTRY
#if GPU_TEST_3D_CUBE_STOP_AFTER_31
static int acrn_gpu_cube_stop_after_31(uint32_t completed_frame, void *context)
{
    (void)context;
    return completed_frame == 31U ? 1 : 0;
}
#endif

#if GPU_TEST_3D_RCS_TRIANGLE_COLOR >= 2 && GPU_TEST_3D_RCS_TRIANGLE_COLOR <= 8
static int acrn_gpu_texture_observe_pfe(void)
{
    I915_DMA_PFE_INFO info;
    ER result = i915_dma_pfe_ref(&info);
    if (result != E_OK) {
        cst_puts("I915_3D: ERROR: texture DMA PFE observation failed; no GPU init\r\n");
        return result;
    }
    if (!i915_dma_pfe_info_valid(&info) || info.managed != 0U) {
        cst_puts("I915_3D: ERROR: texture DMA PFE invalid or managed; no GPU init\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    cst_puts("I915_3D: texture DMA pages unmanaged; observation is not ownership proof\r\n");
    return 0;
}
#endif

#if GPU_TEST_3D_RCS_TRIANGLE_COLOR == 3
static void acrn_gpu_texture_custom_fixture(
    struct i915_tkernel_3d_texture_input *image)
{
    uint32_t x, y;
    for (y = 0U; y < 16U; y++)
        for (x = 0U; x < 16U; x++)
            image->pixels[y * 16U + x] = 0xFF000000U |
                ((15U - x) * 17U << 16) | (y * 17U << 8) | ((x ^ y) * 17U);
    image->uv_q16_16[0][0] = 0;
    image->uv_q16_16[0][1] = 0;
    image->uv_q16_16[1][0] = 0;
    image->uv_q16_16[1][1] = 65536;
    image->uv_q16_16[2][0] = 65536;
    image->uv_q16_16[2][1] = 0;
}
#endif

#if GPU_TEST_3D_RCS_TRIANGLE_COLOR >= 4 && GPU_TEST_3D_RCS_TRIANGLE_COLOR <= 8
static void acrn_gpu_texture_image_fixture(
    struct i915_tkernel_3d_texture_image_input *image)
{
    uint32_t x, y;
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR == 5
    const uint32_t width = 17U, height = 19U;
#elif GPU_TEST_3D_RCS_TRIANGLE_COLOR == 6
    const uint32_t width = 13U, height = 11U;
#elif GPU_TEST_3D_RCS_TRIANGLE_COLOR == 7
    const uint32_t width = 1U, height = 1U;
#elif GPU_TEST_3D_RCS_TRIANGLE_COLOR == 8
    const uint32_t width = 31U, height = 7U;
#else
    const uint32_t width = 32U, height = 32U;
#endif
    {
        uint32_t i;
        uint8_t *bytes = (uint8_t *)image;
        for (i = 0U; i < sizeof(*image); i++)
            bytes[i] = 0U;
    }
    image->width = width;
    image->height = height;
    for (y = 0U; y < height; y++)
        for (x = 0U; x < width; x++)
            image->pixels[y * width + x] = width == 1U && height == 1U ?
                0x5D30C0E0U : (((17U * x + 29U * y) & 255U) << 24) |
                    (x * 255U / (width > 1U ? width - 1U : 1U) << 16) |
                    (y * 255U / (height > 1U ? height - 1U : 1U) << 8) |
                    ((x ^ y) * 255U / 31U);
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR == 5 || GPU_TEST_3D_RCS_TRIANGLE_COLOR == 6
    image->uv_q16_16[0][0] = -17408;
    image->uv_q16_16[0][1] = -13312;
    image->uv_q16_16[1][0] = 96256;
    image->uv_q16_16[1][1] = -13312;
    image->uv_q16_16[2][0] = -17408;
    image->uv_q16_16[2][1] = 97280;
#else
    image->uv_q16_16[0][0] = -16384;
    image->uv_q16_16[0][1] = -16384;
    image->uv_q16_16[1][0] = 81920;
    image->uv_q16_16[1][1] = -16384;
    image->uv_q16_16[2][0] = -16384;
    image->uv_q16_16[2][1] = 81920;
#endif
}
#endif

#if GPU_TEST_3D_RCS_TEXTURE_APP_INPUT
static int acrn_gpu_texture_image_input_valid(
    const struct i915_tkernel_3d_texture_image_input *image)
{
    uintptr_t address;

    if (image == 0)
        return 0;
    address = (uintptr_t)image;
    if ((address & 3U) != 0U ||
        sizeof(*image) > (uintptr_t)-1 - address)
        return 0;
    return image->width >= 1U &&
        image->width <= I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_WIDTH &&
        image->height >= 1U &&
        image->height <= I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_HEIGHT;
}

int acrn_gpu_direct_test_texture_image_main(
    const struct i915_tkernel_3d_texture_image_input *image)
{
    int result;

    if (!acrn_gpu_texture_image_input_valid(image)) {
        cst_puts("I915_3D: ERROR: invalid caller texture image; no GPU init\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = acrn_gpu_texture_observe_pfe();
    if (result != 0)
        return result;
    cst_puts("I915_3D: EXPERIMENTAL TEXTURE_APP_INPUT_64X64_MAX_ONCE_V2: "
             "caller-owned BGRA8 image; one GPU submission, resources retained\r\n");
    i915_gpu_drv_set_log(cst_puts);
    if (i915_gpu_drv_init() != 0) {
        cst_puts("I915_3D: ERROR: caller texture driver initialization failed\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
    result = i915_tkernel_3d_draw_texture_image_once(image);
    if (result != 0) {
        cst_puts("I915_3D: ERROR: caller texture draw failed; no retry\r\n");
        return result;
    }
    cst_puts("I915_3D: PASS: caller texture submitted once; resources retained\r\n");
    return 0;
}
#if I915_GPU_TEXTURE_MESH_TEST
static int acrn_gpu_direct_test_texture_mesh_impl(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *vertices, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
    , const struct i915_tkernel_3d_texture_mesh_vertex *alternate
#endif
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
    , const struct i915_tkernel_3d_texture_mesh_vertex *camera_poses
#endif
    )
{
    int result;
    if (!acrn_gpu_texture_image_input_valid(image) || vertices == NULL || indices == NULL ||
        vertex_count < 3U || vertex_count > I915_TKERNEL_3D_TEXTURE_MESH_MAX_VERTICES ||
        index_count < 3U || index_count > I915_TKERNEL_3D_TEXTURE_MESH_MAX_INDICES ||
        index_count % 3U != 0U) {
        cst_puts("I915_3D: ERROR: invalid caller texture mesh; no GPU init\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    result = acrn_gpu_texture_observe_pfe();
    if (result != 0)
        return result;
    i915_gpu_drv_set_log(cst_puts);
    if (i915_gpu_drv_init() != 0) {
        cst_puts("I915_3D: ERROR: texture mesh driver initialization failed\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
    if (camera_poses != NULL)
        result = i915_tkernel_3d_draw_texture_mesh_camera_once(
            image, camera_poses, vertex_count, indices, index_count);
    else
#endif
    if (alternate != NULL)
        result = i915_tkernel_3d_draw_texture_mesh_poses_once(
            image, vertices, alternate, vertex_count, indices, index_count);
    else
#endif
        result = i915_tkernel_3d_draw_texture_mesh_once(
            image, vertices, vertex_count, indices, index_count);
    if (result != 0) {
        cst_puts("I915_3D: ERROR: caller texture mesh draw failed; no retry\r\n");
        return result;
    }
#if I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST && I915_GPU_TEXTURE_MESH_FRAME_LIMIT
    cst_puts("I915_3D: PASS: caller texture mesh bounded test; black and resources retained\r\n");
#elif I915_GPU_TEXTURE_MESH_REPEAT_TEST
    cst_puts("I915_3D: PASS: caller texture mesh eight-frame repeat test; resources retained\r\n");
#elif I915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST
    cst_puts("I915_3D: PASS: caller texture mesh two-frame test; resources retained\r\n");
#else
    cst_puts("I915_3D: PASS: caller texture mesh submitted once; resources retained\r\n");
#endif
    return 0;
}
int acrn_gpu_direct_test_texture_mesh_main(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *vertices, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count)
{
    return acrn_gpu_direct_test_texture_mesh_impl(image, vertices, vertex_count, indices, index_count
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
        , NULL
#endif
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
        , NULL
#endif
        );
}
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
int acrn_gpu_direct_test_texture_mesh_poses_main(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *vertices,
    const struct i915_tkernel_3d_texture_mesh_vertex *alternate, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count)
{
    if (alternate == NULL) {
        cst_puts("I915_3D: ERROR: missing alternate texture mesh; no GPU init\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    return acrn_gpu_direct_test_texture_mesh_impl(
        image, vertices, vertex_count, indices, index_count, alternate
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
        , NULL
#endif
        );
}
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
int acrn_gpu_direct_test_texture_mesh_camera_main(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *poses, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count)
{
    if (poses == NULL) {
        cst_puts("I915_3D: ERROR: missing camera pose mesh; no GPU init\r\n");
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    return acrn_gpu_direct_test_texture_mesh_impl(
        image, poses, vertex_count, indices, index_count, NULL, poses);
}
#endif
#endif
#endif
#endif

int acrn_gpu_3d_rcs_store_entry(void)
{
    int result;
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR == 3
    static struct i915_tkernel_3d_texture_input texture_input;
#elif GPU_TEST_3D_RCS_TRIANGLE_COLOR >= 4 && GPU_TEST_3D_RCS_TRIANGLE_COLOR <= 8
    static struct i915_tkernel_3d_texture_image_input texture_input;
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_DEMO
#if GPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID
    static const struct i915_tkernel_3d_camera_vertex camera_vertices[] = {
        {-128, -128, 256, 0xE04020U}, {128, -128, 256, 0xE04020U}, {0, -1, 128, 0xE04020U},
        {128, -128, 256, 0x20A0E0U}, {128, 128, 256, 0x20A0E0U}, {0, -1, 128, 0x20A0E0U},
        {128, 128, 256, 0x40C060U}, {-128, 128, 256, 0x40C060U}, {0, -1, 128, 0x40C060U},
        {-128, 128, 256, 0xE0B030U}, {-128, -128, 256, 0xE0B030U}, {0, -1, 128, 0xE0B030U},
        {-128, -128, 256, 0x9040C0U}, {128, -128, 256, 0x9040C0U},
        {128, 128, 256, 0x9040C0U}, {-128, 128, 256, 0x9040C0U}
    };
    static const uint16_t camera_indices[] = {
        0,1,2, 3,4,5, 6,7,8, 9,10,11, 12,13,14, 12,14,15
    };
#if GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS
    struct i915_tkernel_3d_camera_vertex atlas_vertices[2][16];
    const struct i915_tkernel_3d_camera_vertex *atlas_poses[3] = {
        camera_vertices, atlas_vertices[0], atlas_vertices[1]
    };
    uint32_t i, pose;
#if GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW || GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT
    struct i915_gpu_3d_matrix model, view;
#endif
#elif GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES
    struct i915_tkernel_3d_camera_vertex camera_frame2[16];
    uint32_t i;
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES
    struct i915_gpu_3d_matrix model, view;
#endif
#endif
#else
    static const struct i915_tkernel_3d_camera_vertex camera_vertices[] = {
        {-2, -2, 2, 0xE04020U}, {2, -2, 4, 0xE04020U},
        {0, 2, 4, 0xE04020U},
        {-1, -1, 2, 0x20A0E0U}, {1, -1, 2, 0x20A0E0U},
        {0, 1, 2, 0x20A0E0U}
    };
    static const uint16_t camera_indices[] = {0, 1, 2, 3, 4, 5};
#endif
#elif GPU_TEST_3D_RCS_RUNTIME_MESH
#define MESH_VERTEX(x, y, z, rgb) {(uint32_t)((x) * 8192), (uint32_t)((y) * 8192), z, rgb}
    static const struct i915_tkernel_3d_triangle_vertex mesh_vertices[] = {
#if GPU_TEST_3D_RCS_RUNTIME_MESH_CLIP
        MESH_VERTEX(-64,64,16384U,0xE04020U), MESH_VERTEX(192,64,16384U,0xE04020U),
        MESH_VERTEX(64,128,16384U,0xE04020U),
        MESH_VERTEX(-96,256,49152U,0x20A0E0U), MESH_VERTEX(-64,256,49152U,0x20A0E0U),
        MESH_VERTEX(-64,320,49152U,0x20A0E0U)
#else
        MESH_VERTEX(128,128,49152U,0xE04020U), MESH_VERTEX(384,128,49152U,0xE04020U),
        MESH_VERTEX(256,254,16384U,0xE04020U),
        MESH_VERTEX(384,128,49152U,0x20A0E0U), MESH_VERTEX(384,384,49152U,0x20A0E0U),
        MESH_VERTEX(256,254,16384U,0x20A0E0U),
        MESH_VERTEX(384,384,49152U,0x40C060U), MESH_VERTEX(128,384,49152U,0x40C060U),
        MESH_VERTEX(256,254,16384U,0x40C060U),
        MESH_VERTEX(128,384,49152U,0xE0B030U), MESH_VERTEX(128,128,49152U,0xE0B030U),
        MESH_VERTEX(256,254,16384U,0xE0B030U),
        MESH_VERTEX(128,128,49152U,0x9040C0U), MESH_VERTEX(384,128,49152U,0x9040C0U),
        MESH_VERTEX(384,384,49152U,0x9040C0U), MESH_VERTEX(128,384,49152U,0x9040C0U)
#endif
    };
#undef MESH_VERTEX
    static const uint16_t mesh_indices[] = {
#if GPU_TEST_3D_RCS_RUNTIME_MESH_CLIP
        0,1,2, 3,4,5
#else
        0,1,2, 3,4,5, 6,7,8, 9,10,11, 12,13,14, 12,14,15
#endif
    };
#elif GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH && !GPU_TEST_3D_RCS_RUNTIME_CUBE
    const struct i915_tkernel_3d_triangle_input depth_pair[2] = {
#define TK3D_DEPTH_NEAR {{ \
        {96U << 13, 96U << 13, 16384U, 0xE04020U}, \
        {352U << 13, 96U << 13, 16384U, 0xE04020U}, \
        {96U << 13, 352U << 13, 16384U, 0xE04020U}}}
#define TK3D_DEPTH_FAR {{ \
        {160U << 13, 128U << 13, 49152U, 0x20A0E0U}, \
        {416U << 13, 128U << 13, 49152U, 0x20A0E0U}, \
        {160U << 13, 384U << 13, 49152U, 0x20A0E0U}}}
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH == 1
        TK3D_DEPTH_NEAR, TK3D_DEPTH_FAR
#else
        TK3D_DEPTH_FAR, TK3D_DEPTH_NEAR
#endif
#undef TK3D_DEPTH_NEAR
#undef TK3D_DEPTH_FAR
    };
#elif GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_PAIR && !GPU_TEST_3D_RCS_RUNTIME_CUBE
    const struct i915_tkernel_3d_triangle_input pair[2] = {
        {{
            {48U << 13, 64U << 13, 0U, 0xE04020U},
            {237U << 13, 64U << 13, 0U, 0xE04020U},
            {48U << 13, 253U << 13, 0U, 0xE04020U}
        }},
        {{
            {272U << 13, 240U << 13, 0U, 0x20A0E0U},
            {461U << 13, 240U << 13, 0U, 0x20A0E0U},
            {272U << 13, 429U << 13, 0U, 0x20A0E0U}
        }}
    };
#elif GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API && !GPU_TEST_3D_RCS_RUNTIME_CUBE && \
    GPU_TEST_3D_RCS_TRIANGLE_COLOR != 3 && GPU_TEST_3D_RCS_TRIANGLE_COLOR != 4 && \
    GPU_TEST_3D_RCS_TRIANGLE_COLOR != 5 && GPU_TEST_3D_RCS_TRIANGLE_COLOR != 6 && \
    GPU_TEST_3D_RCS_TRIANGLE_COLOR != 7 && GPU_TEST_3D_RCS_TRIANGLE_COLOR != 8
#if GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME
    const struct i915_tkernel_3d_triangle_input triangle = {{
#if GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL
#if GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR
#if GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_FLAT
        {518U << 10, 583U << 10, 0U, 0x00E1A040U},
        {3050U << 10, 1029U << 10, 0U, 0x00E1A040U},
        {1261U << 10, 3233U << 10, 0U, 0x00E1A040U}
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED
        {518U << 10, 583U << 10, 0U, 0x000000U},
        {3050U << 10, 1029U << 10, 0U, 0x001CBAA0U},
        {1261U << 10, 3233U << 10, 0U, 0x00A6D4ECU}
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_X
        {518U << 10, 579U << 10, 0U, 0x000000U},
        {3050U << 10, 1025U << 10, 0U, 0x001CBAA0U},
        {1261U << 10, 3229U << 10, 0U, 0x00A6D4ECU}
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_ONLY
        {514U << 10, 583U << 10, 0U, 0x000000U},
        {3046U << 10, 1029U << 10, 0U, 0x0000A0U},
        {1257U << 10, 3233U << 10, 0U, 0x0000ECU}
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT
        {514U << 10, 583U << 10, 0U, 0x0000DBU},
        {3046U << 10, 1029U << 10, 0U, 0x0000DBU},
        {1257U << 10, 3233U << 10, 0U, 0x0000DBU}
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V16
        {1250U << 10, 1250U << 10, 0U, 0x000000U},
        {2780U << 10, 1250U << 10, 0U, 0x0000FFU},
        {1250U << 10, 2780U << 10, 0U, 0x000000U}
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V17
        {1254U << 10, 1250U << 10, 0U, 0x000000U},
        {2784U << 10, 1250U << 10, 0U, 0x0000FFU},
        {1254U << 10, 2780U << 10, 0U, 0x000000U}
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN_VERTEX1
        {2205U << 10, 2362U << 10, 0U, 0x000000U},
        {2605U << 10, 2248U << 10, 0U, 0x0000DBU},
        {2107U << 10, 2819U << 10, 0U, 0x000000U}
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN
        {3029U << 10, 911U << 10, 0U, 0x0000DBU},
        {3445U << 10, 1012U << 10, 0U, 0x000000U},
        {2953U << 10, 1306U << 10, 0U, 0x000000U}
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0
        {514U << 10, 583U << 10, 0U, 0x0000DBU},
        {3046U << 10, 1029U << 10, 0U, 0x000000U},
        {1257U << 10, 3233U << 10, 0U, 0x000000U}
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1
        {514U << 10, 583U << 10, 0U, 0x000000U},
        {3046U << 10, 1029U << 10, 0U, 0x0000DBU},
        {1257U << 10, 3233U << 10, 0U, 0x000000U}
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y
        {514U << 10, 583U << 10, 0U, 0x000000U},
        {3046U << 10, 1029U << 10, 0U, 0x001CBAA0U},
        {1257U << 10, 3233U << 10, 0U, 0x00A6D4ECU}
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED
        {514U << 10, 579U << 10, 0U, 0x000000U},
        {1257U << 10, 3229U << 10, 0U, 0x00A6D4ECU},
        {3046U << 10, 1025U << 10, 0U, 0x001CBAA0U}
#else
        {514U << 10, 579U << 10, 0U, 0x000000U},
        {3046U << 10, 1025U << 10, 0U, 0x001CBAA0U},
        {1257U << 10, 3229U << 10, 0U, 0x00A6D4ECU}
#endif
#else
        {514U << 10, 579U << 10, 0U, 0xFD2020U},
        {3046U << 10, 1025U << 10, 0U, 0xFD2020U},
        {1257U << 10, 3229U << 10, 0U, 0xFD2020U}
#endif
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME_REVERSED
        {448U << 13, 448U << 13, 0U, 0x000120U},
        {448U << 13, 321U << 13, 0U, 0x00FF20U},
        {321U << 13, 448U << 13, 0U, 0xFE0120U}
#else
        {64U << 13, 64U << 13, 0U, 0x002020U},
        {191U << 13, 64U << 13, 0U, 0xFE2020U},
        {64U << 13, 191U << 13, 0U, 0x002020U}
#endif
    }};
#elif GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_512
    const struct i915_tkernel_3d_triangle_input triangle = {{
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR == 2
        {8U << 16, 8U << 16, 0U, 0U},
        {56U << 16, 8U << 16, 0U, 0U},
        {8U << 16, 56U << 16, 0U, 0U}
#else
        /* Physical leg length 378: 252/(2*378) = 1/3, so there are no half ties. */
        {8U << 16, 8U << 16, 0U, 0xFC0000U},
        {221U << 14, 8U << 16, 0U, 0x00FC00U},
        {8U << 16, 221U << 14, 0U, 0x0000FCU}
#endif
    }};
#else
    /* With 192/96 = 2, the ideal RGB samples are integer UNORM8 codes. */
    const struct i915_tkernel_3d_triangle_input triangle = {{
        {8U << 16, 8U << 16, 0U, 0xC00000U},
        {56U << 16, 8U << 16, 0U, 0x00C000U},
        {8U << 16, 56U << 16, 0U, 0x0000C0U}
    }};
#endif
#endif
#if GPU_TEST_3D_CONTEXT_TEST
    struct i915_tkernel_3d_fixed_result report;
    const struct i915_tkernel_3d_fixed_position position = {16, -16};
    int report_result;
#endif
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR >= 2 && GPU_TEST_3D_RCS_TRIANGLE_COLOR <= 8
    result = acrn_gpu_texture_observe_pfe();
    if (result != 0)
        return result;
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR == 3
    cst_puts("I915_3D: EXPERIMENTAL TEXTURE_INPUT_ONCE_V1: caller image and swapped UV; "
             "one GPU submission, resources retained\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_COLOR == 4
    cst_puts("I915_3D: EXPERIMENTAL TEXTURE_IMAGE_32_ONCE_V1: fractional/clamped UV and alpha; "
             "one GPU submission, resources retained\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_COLOR == 5
    cst_puts("I915_3D: EXPERIMENTAL TEXTURE_RECT_17X19_ONCE_V1: padded rows, fractional/clamped UV and alpha; "
             "one GPU submission, resources retained\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_COLOR == 6
    cst_puts("I915_3D: EXPERIMENTAL TEXTURE_RECT_13X11_ONCE_V1: 64-byte pitch, QPitch 12, fractional/clamped UV and alpha; "
             "one GPU submission, resources retained\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_COLOR == 7
    cst_puts("I915_3D: EXPERIMENTAL TEXTURE_RECT_1X1_ONCE_V1: minimum dimensions, alpha retained; "
             "one GPU submission, resources retained\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_COLOR == 8
    cst_puts("I915_3D: EXPERIMENTAL TEXTURE_RECT_31X7_ONCE_V1: 128-byte pitch, QPitch 8, fractional/clamped UV and alpha; "
             "one GPU submission, resources retained\r\n");
#else
    cst_puts("I915_3D: EXPERIMENTAL TEXTURE_ONCE_V1: fixed 16x16 texture; "
             "one GPU submission, resources retained\r\n");
#endif
#endif
    i915_gpu_drv_set_log(cst_puts);
#if GPU_TEST_3D_CUBE_REPEAT_LONG
    cst_puts("I915_3D: EXPERIMENTAL 128x128 GPU CUBE REPEAT LONG; "
             "1024 submissions, 128 turns, CPU copy 4x\r\n");
#elif GPU_TEST_3D_CUBE_REPEAT_HIRES
    cst_puts("I915_3D: EXPERIMENTAL 128x128 GPU CUBE REPEAT; "
             "128 submissions, 16 turns, CPU copy 4x\r\n");
#elif GPU_TEST_3D_CUBE_ROTATE_HIRES
    cst_puts("I915_3D: EXPERIMENTAL HIGH-RES GPU CUBE ROTATION; eight 256x256 frames\r\n");
#else
#if GPU_TEST_3D_CUBE_ROTATE_DEMO
    cst_puts("I915_3D: EXPERIMENTAL GPU CUBE ROTATION; eight GPU-rendered frames, "
             "five-second playback\r\n");
#else
#if GPU_TEST_3D_CUBE_HIRES
    cst_puts("I915_3D: EXPERIMENTAL 512x512 GPU CUBE ONCE; image retained 1:1\r\n");
#else
#if GPU_TEST_3D_RCS_CAMERA_MESH_DEMO
#if GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh reused context; seven frames; retained resources\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_REARM_PROBE
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh rearm probe; six frames; no seventh submit\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh target reuse FIVE TIMES; six frames; retained resources\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh target reuse FOUR TIMES; five frames; retained resources\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh target reuse THRICE; four frames; retained resources\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh target reuse TWICE; three frames; retained resources\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh target reuse ONCE; retained resources\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_LRC_TRACE
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh shadow LRC trace ONCE; private targets\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh candidate shadow context submit ONCE; private frame 2 target\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh view shadow context image ONCE; 512x512\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_UPLOAD
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh view shadow PPGTT upload ONCE; 512x512\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh view shadow mapping ONCE; 512x512\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_ISOLATION
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh view isolation ONCE; 512x512\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh view boundary ONCE; 512x512\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BIND
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh view request bind ONCE; 512x512\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_CSB
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh view two frames CSB ONCE; 512x512\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh view two GPU frames ONCE; 512x512\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh view-shift atlas ONCE; 512x512\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh model-view atlas ONCE; 512x512\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh three-pose atlas ONCE; 512x512\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_YAW
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh yaw two frames ONCE; 512x512\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_DOLLY
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh dolly two frames ONCE; 512x512\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_ROTATION
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh rotation two frames ONCE; 512x512\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh two frames ONCE; 512x512\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh pyramid ONCE; 512x512\r\n");
#else
    cst_puts("I915_3D: EXPERIMENTAL perspective camera mesh near clip ONCE; 512x512\r\n");
#endif
#elif GPU_TEST_3D_RCS_RUNTIME_MESH_CLIP
    cst_puts("I915_3D: EXPERIMENTAL runtime clipped indexed mesh ONCE; 512x512\r\n");
#elif GPU_TEST_3D_RCS_RUNTIME_MESH
    cst_puts("I915_3D: EXPERIMENTAL runtime indexed mesh ONCE; 512x512 pyramid\r\n");
#elif GPU_TEST_3D_RCS_RUNTIME_CUBE_ROTATE
    cst_puts("I915_3D: EXPERIMENTAL runtime depth cube rotation ONCE; three 256x256 poses\r\n");
#elif GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES
    cst_puts("I915_3D: EXPERIMENTAL runtime depth cube; two private 512x512 submissions\r\n");
#elif GPU_TEST_3D_RCS_RUNTIME_CUBE_PERSPECTIVE
    cst_puts("I915_3D: EXPERIMENTAL runtime perspective cube ONCE; 512x512 near clip\r\n");
#elif GPU_TEST_3D_RCS_RUNTIME_CUBE
    cst_puts("I915_3D: EXPERIMENTAL runtime depth cube ONCE; 512x512, 36 vertices\r\n");
#elif GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH == 1
    cst_puts("I915_3D: EXPERIMENTAL runtime depth pair ONCE; near then far\r\n");
#elif GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH == 2
    cst_puts("I915_3D: EXPERIMENTAL runtime depth pair ONCE; far then near\r\n");
#elif GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_PAIR
    cst_puts("I915_3D: EXPERIMENTAL runtime triangle pair ONCE; 512x512, exact readback required\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_FLAT
    cst_puts("I915_3D: EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL COVERAGE HALF-PIXEL SHIFT FLAT-COLOR V8; one triangle, exact resolve\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_X
    cst_puts("I915_3D: EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL RGB HALF-PIXEL X-SHIFT DIAGNOSTIC V7; one triangle, exact resolve\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y
    cst_puts("I915_3D: EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL RGB HALF-PIXEL Y-SHIFT V9; one triangle, exact resolve\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_ONLY
    cst_puts("I915_3D: EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL BLUE-ONLY HALF-PIXEL Y-SHIFT V10; one triangle, exact resolve\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1
    cst_puts("I915_3D: EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL BLUE VERTEX-1 BASIS HALF-PIXEL Y-SHIFT V11; one triangle, exact resolve\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT
    cst_puts("I915_3D: EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL BLUE CONSTANT HALF-PIXEL Y-SHIFT V12; one triangle, exact resolve\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V16
    cst_puts("I915_3D: EXPERIMENTAL RUNTIME MSAA2 HIGH-VISIBILITY BLUE VERTEX-1 V16; one large triangle, exact resolve\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V17
    cst_puts("I915_3D: EXPERIMENTAL RUNTIME MSAA2 HIGH-VISIBILITY BLUE VERTEX-1 V17; one large triangle, exact resolve\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN_VERTEX1
    cst_puts("I915_3D: EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL BLUE VERTEX-1 ROBUST TIE-MARGIN V15; one triangle, exact resolve\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN
    cst_puts("I915_3D: EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL BLUE VERTEX-0 ROBUST TIE-MARGIN V14; one triangle, exact resolve\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0
    cst_puts("I915_3D: EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL BLUE VERTEX-0 BASIS HALF-PIXEL Y-SHIFT V13; one triangle, exact resolve\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED
    cst_puts("I915_3D: EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL RGB HALF-PIXEL SHIFT DIAGNOSTIC V6; one triangle, exact resolve\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED
    cst_puts("I915_3D: EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL RGB REVERSED BLACK V4; one triangle, exact resolve\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR
    cst_puts("I915_3D: EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL RGB BLACK V3; one triangle, exact resolve\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL
    cst_puts("I915_3D: EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL BLACK V1; one triangle, exact resolve\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_BLACK
    cst_puts("I915_3D: EXPERIMENTAL RUNTIME MSAA2 BLACK HOLD V1; reversed RGB triangle, then black\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME_REVERSED
    cst_puts("I915_3D: EXPERIMENTAL RUNTIME MSAA2 REVERSED RGB HDMI V1; one triangle, exact resolve\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME
    cst_puts("I915_3D: EXPERIMENTAL RUNTIME MSAA2 GRADIENT HDMI V1; one triangle, exact resolve\r\n");
#elif GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_512
    cst_puts("I915_3D: EXPERIMENTAL runtime-input RCS triangle ONCE; 512x512 RGB252, exact readback required\r\n");
#else
    cst_puts("I915_3D: EXPERIMENTAL runtime-input RCS triangle ONCE; RGB192, exact readback required\r\n");
#endif
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2_PRESENT
    cst_puts("I915_3D: EXPERIMENTAL MSAA2 HDMI ONCE; verified 512x512 resolve 1:1\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE_MSAA2
    cst_puts("I915_3D: EXPERIMENTAL MSAA2 ONCE; offscreen, no display\r\n");
#elif GPU_TEST_3D_RCS_PRESENT
    cst_puts("I915_3D: EXPERIMENTAL RCS TRIANGLE HDMI ONCE; verified GPU image, CPU copy 8x\r\n");
#elif GPU_TEST_3D_RCS_TRIANGLE
    cst_puts("I915_3D: EXPERIMENTAL RCS TRIANGLE ONCE; offscreen, no display\r\n");
#else
    cst_puts("I915_3D: EXPERIMENTAL RCS STORE ONCE; NOT triangle rendering\r\n");
#endif
#endif
#endif
#endif
#if GPU_TEST_3D_CONTEXT_TEST
    result = i915_tkernel_3d_draw_fixed_contexts_offset_once(&position);
    report_result = i915_tkernel_3d_get_fixed_result(&report);
    if (report_result != 0 || report.result != result) {
        cst_puts("I915_3D: ERROR: fixed context result retrieval/match failed; no fallback\r\n");
        if (result == 0)
            result = report_result != 0 ? report_result : I915_GPU_ENGINE_ERR_STATE;
    }
#else
    if (i915_gpu_drv_init() != 0) {
        cst_puts("I915_3D: ERROR: RCS store entry driver initialization failed\r\n");
        return I915_GPU_ENGINE_ERR_STATE;
    }
#if GPU_TEST_3D_RCS_CAMERA_MESH_DEMO
#if GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS
#if GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW || GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT
    i915_gpu_3d_matrix_identity(&view);
    for (pose = 0U; pose < 2U; pose++) {
#if GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW
        int32_t cosine = pose == 0U ? 52429 : 39322;
        int32_t sine = pose == 0U ? 39322 : 52429;
#endif
        i915_gpu_3d_matrix_identity(&model);
#if GPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW
        model.m[0][0] = cosine;
        model.m[0][2] = sine;
        model.m[0][3] = -sine * 256;
        model.m[2][0] = -sine;
        model.m[2][2] = cosine;
        model.m[2][3] = (65536 - cosine) * 256;
#else
        view.m[0][3] = pose == 0U ? 64 * 65536 : -64 * 65536;
#endif
        for (i = 0U; i < sizeof(camera_vertices) / sizeof(camera_vertices[0]); i++) {
            struct i915_gpu_3d_vertex input = {
                camera_vertices[i].x, camera_vertices[i].y, camera_vertices[i].z
            };
            struct i915_gpu_3d_vertex output;
            result = i915_gpu_3d_transform_vertex(&input, &model, &view, &output);
            if (result != I915_GPU_3D_OK) {
                cst_puts("I915_3D: ERROR: model/view transform failed; no GPU submit\r\n");
                return I915_GPU_ENGINE_ERR_PARAM;
            }
            atlas_vertices[pose][i] = camera_vertices[i];
            atlas_vertices[pose][i].x = output.x;
            atlas_vertices[pose][i].y = output.y;
            atlas_vertices[pose][i].z = output.z;
        }
    }
#else
    for (pose = 0U; pose < 2U; pose++) {
        int32_t cosine = pose == 0U ? 4 : 3;
        int32_t sine = pose == 0U ? 3 : 4;
        for (i = 0U; i < sizeof(camera_vertices) / sizeof(camera_vertices[0]); i++) {
            int32_t x = camera_vertices[i].x;
            int32_t z = camera_vertices[i].z - 256;
            atlas_vertices[pose][i] = camera_vertices[i];
            atlas_vertices[pose][i].x = (cosine * x + sine * z) / 5;
            atlas_vertices[pose][i].z = 256 + (-sine * x + cosine * z) / 5;
        }
    }
#endif
    result = i915_tkernel_3d_draw_perspective_mesh_atlas_once(
        atlas_poses, sizeof(camera_vertices) / sizeof(camera_vertices[0]),
        camera_indices, sizeof(camera_indices) / sizeof(camera_indices[0]), 256U, 96U);
#elif GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES
    i915_gpu_3d_matrix_identity(&model);
    i915_gpu_3d_matrix_identity(&view);
    view.m[0][3] = 64 * 65536;
#endif
    for (i = 0U; i < sizeof(camera_vertices) / sizeof(camera_vertices[0]); i++) {
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES
        struct i915_gpu_3d_vertex input = {
            camera_vertices[i].x, camera_vertices[i].y, camera_vertices[i].z
        };
        struct i915_gpu_3d_vertex output;
#endif
        camera_frame2[i] = camera_vertices[i];
#if GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES
        result = i915_gpu_3d_transform_vertex(&input, &model, &view, &output);
        if (result != I915_GPU_3D_OK) {
            cst_puts("I915_3D: ERROR: model/view transform failed; no GPU submit\r\n");
            return I915_GPU_ENGINE_ERR_PARAM;
        }
        camera_frame2[i].x = output.x;
        camera_frame2[i].y = output.y;
        camera_frame2[i].z = output.z;
#elif GPU_TEST_3D_RCS_CAMERA_MESH_ROTATION
        camera_frame2[i].x = -camera_vertices[i].y;
        camera_frame2[i].y = camera_vertices[i].x;
#elif GPU_TEST_3D_RCS_CAMERA_MESH_DOLLY
        camera_frame2[i].z += 256;
#elif GPU_TEST_3D_RCS_CAMERA_MESH_YAW
        camera_frame2[i].x = (3 * camera_vertices[i].x +
            4 * (camera_vertices[i].z - 256)) / 5;
        camera_frame2[i].z = 256 + (-4 * camera_vertices[i].x +
            3 * (camera_vertices[i].z - 256)) / 5;
#else
        if (i < 12U && i % 3U == 2U) {
            camera_frame2[i].x += 32;
            camera_frame2[i].y += 16;
        }
#endif
    }
    result = i915_tkernel_3d_draw_perspective_mesh_frames_once(
        camera_vertices, camera_frame2, sizeof(camera_vertices) / sizeof(camera_vertices[0]),
        camera_indices, sizeof(camera_indices) / sizeof(camera_indices[0]), 256U, 96U);
#else
    result = i915_tkernel_3d_draw_perspective_mesh_once(
        camera_vertices, sizeof(camera_vertices) / sizeof(camera_vertices[0]),
        camera_indices, sizeof(camera_indices) / sizeof(camera_indices[0]), 256U,
        GPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID ? 96U : 3U);
#endif
#elif GPU_TEST_3D_RCS_RUNTIME_MESH
    result = i915_tkernel_3d_draw_indexed_mesh_once(
        mesh_vertices, sizeof(mesh_vertices) / sizeof(mesh_vertices[0]),
        mesh_indices, sizeof(mesh_indices) / sizeof(mesh_indices[0]));
#elif GPU_TEST_3D_RCS_RUNTIME_CUBE
    result = i915_tkernel_3d_draw_runtime_cube_once();
#elif GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH
    result = i915_tkernel_3d_draw_rcs_triangle_pair_once(depth_pair);
#elif GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_PAIR
    result = i915_tkernel_3d_draw_rcs_triangle_pair_once(pair);
#elif GPU_TEST_3D_RCS_TRIANGLE_COLOR == 3
    acrn_gpu_texture_custom_fixture(&texture_input);
    result = i915_tkernel_3d_draw_textured_triangle_once(&texture_input);
#elif GPU_TEST_3D_RCS_TRIANGLE_COLOR >= 4 && GPU_TEST_3D_RCS_TRIANGLE_COLOR <= 8
    acrn_gpu_texture_image_fixture(&texture_input);
    result = i915_tkernel_3d_draw_texture_image_once(&texture_input);
#elif GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API
    result = i915_tkernel_3d_draw_rcs_triangle_once(&triangle);
#elif GPU_TEST_3D_CUBE_STOP_AFTER_31
    cst_puts("I915_3D: ENTRY: cooperative frame-boundary stop after31\r\n");
    result = i915_tkernel_3d_execute_rcs_store_with_stop(
        acrn_gpu_cube_stop_after_31, NULL);
#else
    result = i915_tkernel_3d_execute_rcs_store_once();
#endif
#endif
    if (result != 0)
        cst_puts("I915_3D: ERROR: RCS one-shot test stopped; no retry/fallback\r\n");
    return result;
}
#endif

#if GPU_TEST_CUBE_ENTRY
static int acrn_gpu_cube_entry(void)
{
    struct i915_gpu_lib_config config;
    int result;

    cst_puts("GPU_CUBE: standalone software cube; CPU presentation, no engine tests\r\n");
    i915_gpu_lib_default_config(&config);
    config.log_fn = cst_puts;
    config.background = I915_GPU_RGB(0x0B, 0x12, 0x24);
    config.font_data = ricty_diminished_discord_regular_data;
    config.font_data_size = ricty_diminished_discord_regular_size;
    config.font_pixel_size = 32U;
    result = i915_gpu_lib_init(&config);
    if (result != I915_GPU_LIB_OK) {
        cst_puts("GPU_CUBE: ERROR: display initialization failed\r\n");
        return result;
    }
    cst_puts("GPU_CUBE: phase 1/13: reference directional light\r\n");
    result = i915_gpu_cube_demo_run_lighting_mode(256U, 33U, 0U);
    if (result != I915_GPU_LIB_OK) {
        cst_puts("GPU_CUBE: ERROR: reference-light phase stopped\r\n");
        return result;
    }
    cst_puts("GPU_CUBE: phase 2/13: reversed directional light\r\n");
    result = i915_gpu_cube_demo_run_lighting_mode(256U, 33U, 1U);
    if (result != I915_GPU_LIB_OK) {
        cst_puts("GPU_CUBE: ERROR: reversed-light phase stopped\r\n");
        return result;
    }
    cst_puts("GPU_CUBE: phase 3/13: ambient light only\r\n");
    result = i915_gpu_cube_demo_run_lighting_mode(256U, 33U, 2U);
    if (result != I915_GPU_LIB_OK) {
        cst_puts("GPU_CUBE: ERROR: ambient-only phase stopped\r\n");
        return result;
    }
    cst_puts("GPU_CUBE: phase 4/13: spotlight with distance fog\r\n");
    result = i915_gpu_cube_demo_run_fogged(256U, 33U);
    if (result != I915_GPU_LIB_OK) {
        cst_puts("GPU_CUBE: ERROR: spotlight fog phase stopped\r\n");
        return result;
    }
    cst_puts("GPU_CUBE: phase 5/13: orthographic projection\r\n");
    result = i915_gpu_cube_demo_run_orthographic(256U, 33U);
    if (result != I915_GPU_LIB_OK) {
        cst_puts("GPU_CUBE: ERROR: orthographic phase stopped\r\n");
        return result;
    }
    cst_puts("GPU_CUBE: phase 6/13: front-face culling\r\n");
    result = i915_gpu_cube_demo_run_front_cull(256U, 33U);
    if (result != I915_GPU_LIB_OK) {
        cst_puts("GPU_CUBE: ERROR: front-face culling phase stopped\r\n");
        return result;
    }
    cst_puts("GPU_CUBE: phase 7/13: per-triangle texture tint\r\n");
    result = i915_gpu_cube_demo_run_tinted_texture(256U, 33U);
    if (result != I915_GPU_LIB_OK) {
        cst_puts("GPU_CUBE: ERROR: texture tint phase stopped\r\n");
        return result;
    }
    cst_puts("GPU_CUBE: phase 8/13: repeating texture coordinates\r\n");
    result = i915_gpu_cube_demo_run_texture_repeat(256U, 33U);
    if (result != I915_GPU_LIB_OK) {
        cst_puts("GPU_CUBE: ERROR: repeating texture phase stopped\r\n");
        return result;
    }
    cst_puts("GPU_CUBE: phase 9/13: translucent texture\r\n");
    result = i915_gpu_cube_demo_run_texture_alpha(256U, 33U);
    if (result != I915_GPU_LIB_OK) {
        cst_puts("GPU_CUBE: ERROR: alpha blending phase stopped\r\n");
        return result;
    }
    cst_puts("GPU_CUBE: phase 10/13: solid triangle alpha\r\n");
    result = i915_gpu_cube_demo_run_solid_alpha(256U, 33U);
    if (result != I915_GPU_LIB_OK) {
        cst_puts("GPU_CUBE: ERROR: solid triangle alpha phase stopped\r\n");
        return result;
    }
    cst_puts("GPU_CUBE: phase 11/13: ARGB texture alpha\r\n");
    result = i915_gpu_cube_demo_run_argb_texture_alpha(256U, 33U);
    if (result != I915_GPU_LIB_OK) {
        cst_puts("GPU_CUBE: ERROR: ARGB texture alpha phase stopped\r\n");
        return result;
    }
    cst_puts("GPU_CUBE: phase 12/13: per-vertex alpha gradient\r\n");
    result = i915_gpu_cube_demo_run_vertex_alpha(256U, 33U);
    if (result != I915_GPU_LIB_OK) {
        cst_puts("GPU_CUBE: ERROR: per-vertex alpha phase stopped\r\n");
        return result;
    }
    cst_puts("GPU_CUBE: phase 13/13: alpha-blended line\r\n");
    result = i915_gpu_cube_demo_run_line_alpha(256U, 33U);
    if (result != I915_GPU_LIB_OK) {
        cst_puts("GPU_CUBE: ERROR: alpha-blended line phase stopped\r\n");
        return result;
    }
    cst_puts("GPU_CUBE: complete; screen cleared to black\r\n");
    return I915_GPU_LIB_OK;
}
#endif

#if GPU_TEST_3D_RCS_CAMERA_FRAME_PROBE && !GPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE
static int acrn_gpu_camera_frame_probe(void)
{
    static const struct i915_tkernel_3d_camera_vertex near_vertices[3] = {
        {-128, -128, 256, 0xE04020U}, {128, -128, 256, 0xE04020U},
        {0, 128, 256, 0xE04020U}
    };
    static const struct i915_tkernel_3d_camera_vertex far_vertices[3] = {
        {-200, -256, 512, 0x20A0E0U}, {312, -256, 512, 0x20A0E0U},
        {56, 256, 512, 0x20A0E0U}
    };
    static const struct i915_tkernel_3d_camera_vertex large_mesh[6] = {
        {-128, -128, 256, 0xE04020U}, {128, -128, 256, 0xE04020U},
        {0, 128, 256, 0xE04020U},
        {-8, -8, 128, 0x40C060U}, {8, -8, 128, 0x40C060U},
        {0, 8, 128, 0x40C060U}
    };
    static uint16_t indices[3U * 1025U];
    uint32_t i;
    int result;

    for (i = 0U; i < 3U * 1025U; i++)
        indices[i] = (uint16_t)(i < 3U ? i : 3U + i % 3U);
#if GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT && !I915_GPU_1060_WINDOW
    cst_puts("I915_3D: CAMERA_FRAME_PROBE_V1: six frames, 1024-triangle CSB wrap\r\n");
#else
    cst_puts("I915_3D: CAMERA_FRAME_PROBE_V1: four frames, repeated 1024-triangle submit\r\n");
#endif
#if GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT
    cst_puts("I915_3D: CAMERA_FRAME_SINGLE_SUBMIT_V1: one GPU submit per frame; max 1024 triangles\r\n");
#elif GPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED
    cst_puts("I915_3D: CAMERA_FRAME_DEFERRED_V1: batch draws at frame end\r\n");
#endif
    result = i915_tkernel_3d_camera_frame_session_begin();
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_begin();
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_draw(near_vertices, 3U,
            indices, 3U, 256U, 96U);
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_draw(far_vertices, 3U,
            indices, 3U, 256U, 96U);
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_end();
    if (result == 0 && tk_dly_tsk(5000) < E_OK)
        result = I915_GPU_ENGINE_ERR_OS;
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_begin();
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_draw(far_vertices, 3U,
            indices, 3U, 256U, 96U);
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_draw(near_vertices, 3U,
            indices, 3U, 256U, 96U);
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_end();
    if (result == 0 && tk_dly_tsk(5000) < E_OK)
        result = I915_GPU_ENGINE_ERR_OS;
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_begin();
    if (result == 0) {
        int rejected = i915_tkernel_3d_camera_frame_draw(large_mesh, 6U,
            indices, 3U * 1025U, 256U, 96U);
        if (rejected != I915_GPU_ENGINE_ERR_PARAM) {
            cst_puts("I915_3D: ERROR: camera frame probe capacity rejection failed\r\n");
            return I915_GPU_ENGINE_ERR_STATE;
        }
        cst_puts("I915_3D: CAMERA_FRAME_PROBE_V1: 1025 triangles rejected before submit\r\n");
#if GPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED
        result = i915_tkernel_3d_camera_frame_draw(large_mesh, 6U,
            indices, 3U * 500U, 256U, 96U);
        if (result == 0) {
            rejected = i915_tkernel_3d_camera_frame_draw(large_mesh, 6U,
                &indices[3U * 500U], 3U * 525U, 256U, 96U);
            if (rejected != I915_GPU_ENGINE_ERR_PARAM) {
                cst_puts("I915_3D: ERROR: camera frame probe combined capacity rejection failed\r\n");
                return I915_GPU_ENGINE_ERR_STATE;
            }
            cst_puts("I915_3D: CAMERA_FRAME_DEFERRED_V1: combined 1025 rejected before submit\r\n");
            result = i915_tkernel_3d_camera_frame_draw(large_mesh, 6U,
                &indices[3U * 500U], 3U * 524U, 256U, 96U);
        }
#else
        result = i915_tkernel_3d_camera_frame_draw(large_mesh, 6U,
            indices, 3U * 1024U, 256U, 96U);
#endif
    }
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_end();
    if (result == 0)
        cst_puts("I915_3D: CAMERA_FRAME_PROBE_V1: 1024 triangle frame latched\r\n");
    if (result == 0 && tk_dly_tsk(5000) < E_OK)
        result = I915_GPU_ENGINE_ERR_OS;
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_begin();
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_draw(large_mesh, 6U,
            indices, 3U * 500U, 256U, 96U);
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_draw(large_mesh, 6U,
            &indices[3U * 500U], 3U * 524U, 256U, 96U);
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_end();
    if (result == 0)
        cst_puts("I915_3D: CAMERA_FRAME_PROBE_V1: repeated 1024 triangle frame latched\r\n");
    if (result == 0 && tk_dly_tsk(5000) < E_OK)
        result = I915_GPU_ENGINE_ERR_OS;
#if GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT && !I915_GPU_1060_WINDOW
    for (i = 0U; result == 0 && i < 2U; i++) {
        result = i915_tkernel_3d_camera_frame_begin();
        if (result == 0)
            result = i915_tkernel_3d_camera_frame_draw(large_mesh, 6U,
                indices, 3U * 500U, 256U, 96U);
        if (result == 0)
            result = i915_tkernel_3d_camera_frame_draw(large_mesh, 6U,
                &indices[3U * 500U], 3U * 524U, 256U, 96U);
        if (result == 0)
            result = i915_tkernel_3d_camera_frame_end();
        if (result == 0) {
            cst_puts(i == 0U ?
                "I915_3D: CAMERA_FRAME_PROBE_V1: additional 1024 triangle frame latched\r\n" :
                "I915_3D: CAMERA_FRAME_PROBE_V1: CSB wrap 1024 triangle frame latched\r\n");
            if (tk_dly_tsk(5000) < E_OK)
                result = I915_GPU_ENGINE_ERR_OS;
        }
    }
#endif
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_session_end();
    if (result != 0) {
        cst_puts("I915_3D: ERROR: camera frame probe stopped; no retry\r\n");
        return result;
    }
    cst_puts("I915_3D: CAMERA_FRAME_PROBE_V1: complete; resources retained\r\n");
    return 0;
}
#endif

#if GPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE
static int acrn_gpu_camera_frame_sample(void)
{
    static const struct i915_tkernel_3d_camera_vertex orange[4] = {
        {-160, -64, 256, 0xE04020U}, {-32, -64, 256, 0xE04020U},
        {-32, 64, 256, 0xE04020U}, {-160, 64, 256, 0xE04020U}
    };
    static const struct i915_tkernel_3d_camera_vertex blue[4] = {
        {32, -64, 256, 0x20A0E0U}, {160, -64, 256, 0x20A0E0U},
        {160, 64, 256, 0x20A0E0U}, {32, 64, 256, 0x20A0E0U}
    };
    static const struct i915_tkernel_3d_camera_vertex near_square[4] = {
        {-64, -32, 128, 0xE04020U}, {64, -32, 128, 0xE04020U},
        {64, 32, 128, 0xE04020U}, {-64, 32, 128, 0xE04020U}
    };
    static const struct i915_tkernel_3d_camera_vertex clipped_far_square[4] = {
        {-320, -64, 256, 0x20A0E0U}, {-64, -64, 256, 0x20A0E0U},
        {-64, 64, 256, 0x20A0E0U}, {-320, 64, 256, 0x20A0E0U}
    };
    static const struct i915_tkernel_3d_camera_vertex near_clipped_triangle[3] = {
        {0, -80, 64, 0x40C060U}, {-96, 64, 256, 0x40C060U},
        {96, 64, 256, 0x40C060U}
    };
    static const struct i915_tkernel_3d_camera_vertex slanted_square[4] = {
        {-64, -32, 128, 0xE04020U}, {256, -128, 512, 0xE04020U},
        {256, 128, 512, 0xE04020U}, {-64, 32, 128, 0xE04020U}
    };
    static const struct i915_tkernel_3d_camera_vertex flat_square[4] = {
        {-128, -64, 256, 0x20A0E0U}, {128, -64, 256, 0x20A0E0U},
        {128, 64, 256, 0x20A0E0U}, {-128, 64, 256, 0x20A0E0U}
    };
    static const uint16_t indices[6] = {0U, 1U, 2U, 0U, 2U, 3U};
    struct i915_tkernel_3d_camera_vertex moved[4];
    uint32_t i, frame;
    int result;

    for (i = 0U; i < 4U; i++) {
        moved[i] = orange[i];
        moved[i].x += 32;
    }
    cst_puts("I915_3D: CAMERA_FRAME_SAMPLE_V4: near clip and crossing depth, seven frames\r\n");
    result = i915_tkernel_3d_camera_frame_session_begin();
    for (frame = 0U; result == 0 && frame < 7U; frame++) {
        result = i915_tkernel_3d_camera_frame_begin();
        if (result == 0 && frame < 2U)
            result = i915_tkernel_3d_camera_frame_draw(
                frame == 0U ? orange : moved, 4U, indices, 6U, 256U, 96U);
        if (result == 0 && frame == 1U)
            result = i915_tkernel_3d_camera_frame_draw(
                blue, 4U, indices, 6U, 256U, 96U);
        if (result == 0 && frame >= 2U && frame < 4U)
            result = i915_tkernel_3d_camera_frame_draw(
                frame == 2U ? near_square : clipped_far_square,
                4U, indices, 6U, 256U, 96U);
        if (result == 0 && frame >= 2U && frame < 4U)
            result = i915_tkernel_3d_camera_frame_draw(
                frame == 2U ? clipped_far_square : near_square,
                4U, indices, 6U, 256U, 96U);
        if (result == 0 && frame == 4U)
            result = i915_tkernel_3d_camera_frame_draw(
                near_clipped_triangle, 3U, indices, 3U, 256U, 128U);
        if (result == 0 && frame >= 5U)
            result = i915_tkernel_3d_camera_frame_draw(
                frame == 5U ? slanted_square : flat_square,
                4U, indices, 6U, 256U, 128U);
        if (result == 0 && frame >= 5U)
            result = i915_tkernel_3d_camera_frame_draw(
                frame == 5U ? flat_square : slanted_square,
                4U, indices, 6U, 256U, 128U);
        if (result == 0)
            result = i915_tkernel_3d_camera_frame_end();
        if (result == 0) {
            cst_puts(frame == 0U ?
                "I915_3D: CAMERA_FRAME_SAMPLE_V1: orange square latched\r\n" :
                frame == 1U ?
                "I915_3D: CAMERA_FRAME_SAMPLE_V1: moved orange and blue squares latched\r\n" :
                frame == 2U ?
                "I915_3D: CAMERA_FRAME_SAMPLE_V2: clip/depth near then far latched\r\n" :
                frame == 3U ?
                "I915_3D: CAMERA_FRAME_SAMPLE_V2: clip/depth far then near latched\r\n" :
                frame == 4U ?
                "I915_3D: CAMERA_FRAME_SAMPLE_V3: near-plane clip latched\r\n" :
                frame == 5U ?
                "I915_3D: CAMERA_FRAME_SAMPLE_V4: slanted then flat latched\r\n" :
                "I915_3D: CAMERA_FRAME_SAMPLE_V4: flat then slanted latched\r\n");
            if (tk_dly_tsk(5000) < E_OK)
                result = I915_GPU_ENGINE_ERR_OS;
        }
    }
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_session_end();
    if (result != 0) {
        cst_puts("I915_3D: ERROR: camera frame sample stopped; no retry\r\n");
        return result;
    }
    cst_puts("I915_3D: CAMERA_FRAME_SAMPLE_V4: complete; resources retained\r\n");
    return 0;
}
#endif

#if GPU_TEST_3D_RCS_CAMERA_STREAM_PROBE
static int acrn_gpu_camera_stream_probe(void)
{
    static const struct i915_tkernel_3d_camera_vertex vertices[] = {
        {-128, -128, 256, 0xE04020U}, {128, -128, 256, 0xE04020U}, {0, -1, 128, 0xE04020U},
        {128, -128, 256, 0x20A0E0U}, {128, 128, 256, 0x20A0E0U}, {0, -1, 128, 0x20A0E0U},
        {128, 128, 256, 0x40C060U}, {-128, 128, 256, 0x40C060U}, {0, -1, 128, 0x40C060U},
        {-128, 128, 256, 0xE0B030U}, {-128, -128, 256, 0xE0B030U}, {0, -1, 128, 0xE0B030U},
        {-128, -128, 256, 0x9040C0U}, {128, -128, 256, 0x9040C0U},
        {128, 128, 256, 0x9040C0U}, {-128, 128, 256, 0x9040C0U}
    };
    static const uint16_t indices[] = {
        0,1,2, 3,4,5, 6,7,8, 9,10,11, 12,13,14, 12,14,15
    };
    struct i915_tkernel_3d_camera_vertex shifted[16];
    uint32_t i, frame;
    int result;

    for (i = 0U; i < 16U; i++) {
        shifted[i] = vertices[i];
        shifted[i].x += 64;
    }
    cst_puts("I915_3D: CAMERA_STREAM_PROBE_V1: four draws; resources retained\r\n");
    result = i915_tkernel_3d_camera_stream_begin();
    if (result != 0) {
        cst_puts("I915_3D: ERROR: camera stream probe begin failed; no retry\r\n");
        return result;
    }
    for (frame = 0U; frame < 4U; frame++) {
        result = i915_tkernel_3d_camera_stream_draw(
            frame == 1U ? shifted : vertices, 16U, indices,
            frame == 2U ? 3U : 18U, 256U, 96U);
        if (result != 0) {
            cst_puts("I915_3D: ERROR: camera stream probe draw failed; no retry\r\n");
            return result;
        }
        cst_puts("I915_3D: CAMERA_STREAM_PROBE_V1: verified draw latched\r\n");
        if (tk_dly_tsk(5000) < E_OK) {
            cst_puts("I915_3D: ERROR: camera stream probe hold failed; no retry\r\n");
            return I915_GPU_ENGINE_ERR_OS;
        }
    }
    result = i915_tkernel_3d_camera_stream_end();
    if (result != 0) {
        cst_puts("I915_3D: ERROR: camera stream probe end failed; no retry\r\n");
        return result;
    }
    cst_puts("I915_3D: CAMERA_STREAM_PROBE_V1: four draws and black frame complete\r\n");
    return 0;
}
#endif

void acrn_gpu_direct_test_main(void)
{
#if GPU_TEST_CUBE_ENTRY
    (void)acrn_gpu_cube_entry();
#elif GPU_TEST_3D_READONLY_ENTRY
    (void)acrn_gpu_3d_readonly_entry();
#elif GPU_TEST_3D_FORCEWAKE_ENTRY
    (void)acrn_gpu_3d_forcewake_entry();
#elif GPU_TEST_3D_CANDIDATE_ENTRY
    (void)acrn_gpu_3d_candidate_entry();
#elif GPU_TEST_3D_OBSERVE_ENTRY
    (void)acrn_gpu_3d_observe_entry();
#elif GPU_TEST_3D_RCS_CAMERA_STREAM_API
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE
    (void)acrn_3d_app_example_run();
#else
    i915_gpu_drv_set_log(cst_puts);
    if (i915_gpu_drv_init() != 0) {
        cst_puts("I915_3D: ERROR: camera stream driver initialization failed\r\n");
        return;
    }
#if GPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION
    cst_puts("I915_3D: CAMERA_FRAME_APPLICATION_V1: single-submit profile\r\n");
#endif
#if GPU_TEST_3D_RCS_CAMERA_BATCH_PROBE
    (void)tk3d_camera_batch_probe();
#elif GPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE
    (void)acrn_gpu_camera_frame_sample();
#elif GPU_TEST_3D_RCS_CAMERA_FRAME_PROBE
    (void)acrn_gpu_camera_frame_probe();
#elif GPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE
    cst_puts("I915_3D: CAMERA_DEPTH_ACCUMULATION_PROBE_V1: bootstrap then near/far draws\r\n");
    (void)tk3d_camera_depth_accumulation_probe();
#elif GPU_TEST_3D_RCS_CAMERA_STREAM_PROBE
    (void)acrn_gpu_camera_stream_probe();
#else
    cst_puts("I915_3D: CAMERA_STREAM_API_V1: driver initialized; no mesh submitted\r\n");
#endif
#endif
#elif GPU_TEST_3D_RCS_STORE_ENTRY
    (void)acrn_gpu_3d_rcs_store_entry();
#else
    uint32_t *framebuffer;
    struct i915_gpu_mode_info initial_mode;
    struct i915_gpu_draw_area initial_area;
    struct i915_gpu_status initial_status;
#if GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS
    int library_tests_passed = 0;
#endif

    i915_gpu_drv_set_log(cst_puts);
    if (i915_gpu_drv_init() != 0) {
        cst_puts("GPU_DIRECT: driver initialization failed\r\n");
        return;
    }
#if GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS
    if (i915_gpu_engine_attach_lifecycle() != 0) {
        cst_puts("I915_ENGINE: lifecycle protection unavailable; tests aborted\r\n");
        return;
    }
    cst_puts("I915_ENGINE: lifecycle guard attached\r\n");
#if GPU_TEST_ENABLE_RCS_STARTUP_RESET
    if (i915_tkernel_3d_startup_reset_rcs() != 0) {
        cst_puts("I915_3D: ERROR: RCS startup reset failed; abort tests, "
                 "check recovery log\r\n");
        return;
    }
#endif
#if GPU_TEST_ENABLE_BCS_STARTUP_RESET
    if (i915_gpu_engine_startup_reset_bcs() != 0) {
        cst_puts("GPU_DIRECT: startup reset failed; tests aborted, "
                 "ServiceVM recovery required\r\n");
        return;
    }
#endif
#if GPU_TEST_ENABLE_RCS_MEMORY_OBSERVATION
    if (i915_tkernel_3d_diagnose_rcs_memory() != 0) {
        cst_puts("I915_3D: ERROR: RCS memory observation incomplete; "
                 "abort tests, check journal cleanup log\r\n");
        return;
    }
#endif
    if (i915_gpu_engine_diagnose() != 0) {
        cst_puts("I915_ENGINE: diagnostic incomplete; "
                 "continuing existing display tests\r\n");
    }
    if (i915_gpu_engine_diagnose_forcewake() != 0) {
        cst_puts("I915_ENGINE: forcewake probe incomplete; "
                 "review request/ACK cleanup log before further engine use\r\n");
        return;
    }
    if (i915_gpu_engine_diagnose_memory() != 0) {
        cst_puts("I915_ENGINE: memory candidate observation incomplete; "
                 "continuing display tests without engine memory allocation\r\n");
    } else if (i915_gpu_engine_diagnose_journal() != 0) {
        cst_puts("I915_ENGINE: GGTT journal incomplete; "
                 "no engine mapping or hardware restore attempted\r\n");
    }
    if (i915_gpu_engine_diagnose_dma_buffer() != 0) {
        cst_puts("I915_ENGINE: dedicated DMA buffer diagnosis incomplete\r\n");
    } else {
        if (gpu_test_dma_journal_refusal() != 0) {
            cst_puts("I915_ENGINE: ERROR: DMA refusal test failed; "
                     "abort tests, ServiceVM recovery may be required\r\n");
            return;
        }
        if (i915_gpu_engine_execute_dma_transfer() != 0) {
            cst_puts("I915_ENGINE: dedicated DMA transfer benchmark failed\r\n");
            if (i915_gpu_render_recovery_required)
                return;
        } else {
            cst_puts("I915_ENGINE: PASS: BCS DMA resumed after journal release; "
                     "benchmark and pixels verified\r\n");
        }
    }
#endif
    if (i915_gpu_drv_set_display_mode_auto() != 0) {
        cst_puts("GPU_DIRECT: EDID automatic mode selection setup failed\r\n");
        return;
    }
    if (i915_gpu_drv_set_draw_area(
            GPU_TEST_DRAW_WIDTH, GPU_TEST_DRAW_HEIGHT) != 0) {
        cst_puts("GPU_DIRECT: initial 1280x720 draw-area setup failed\r\n");
        return;
    }

    framebuffer = i915_gpu_drv_framebuffer();
    if (framebuffer == 0) {
        cst_puts("GPU_DIRECT: framebuffer is unavailable\r\n");
        return;
    }

    gpu_test_fill_mode_pattern(framebuffer,
        GPU_TEST_DRAW_WIDTH, GPU_TEST_DRAW_HEIGHT);
    if (i915_gpu_drv_start() != 0) {
        cst_puts("GPU_DIRECT: display start failed\r\n");
        return;
    }
    i915_gpu_drv_get_display_mode(&initial_mode);
    i915_gpu_drv_get_draw_area(&initial_area);
    i915_gpu_drv_get_status(&initial_status);
    cst_puts("GPU_DIRECT: draw area=");
    cst_putu64(initial_area.width);
    cst_putc('x');
    cst_putu64(initial_area.height);
    cst_puts(" at top-left, EDID-selected HDMI mode=");
    cst_putu64(initial_mode.width);
    cst_putc('x');
    cst_putu64(initial_mode.height);
    cst_putc('@');
    cst_putu64(initial_mode.refresh_hz);
    cst_puts(" EDID blocks=");
    cst_putu64(initial_status.edid_block_count);
    cst_puts(" valid=");
    cst_putu64(initial_status.edid_valid);
    cst_puts("\r\n");

    {
        if (gpu_test_draw_freetype_text(
                &initial_mode, (uint32_t)initial_mode.mode) != 0) {
            cst_puts("GPU_DIRECT: FreeType drawing test failed\r\n");
            return;
        }
    }
    if (i915_gpu_drv_present() != 0) {
        cst_puts("GPU_DIRECT: FreeType framebuffer present failed\r\n");
        return;
    }
    cst_puts("GPU_DIRECT: EDID-selected pattern and FreeType rendered\r\n");

#if GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS
    if (gpu_test_scanout_dma_benchmark() != 0) {
        cst_puts("I915_ENGINE: framebuffer DMA benchmark failed\r\n");
        if (i915_gpu_render_recovery_required)
            return;
    }
#endif

    if (gpu_test_draw_api_features() != 0) {
        cst_puts("GPU_DIRECT: drawing API feature test failed, continuing\r\n");
    }

    if (gpu_test_vblank_flip_partial(
            GPU_TEST_DRAW_WIDTH, GPU_TEST_DRAW_HEIGHT) != 0) {
        cst_puts("GPU_DIRECT: vblank/flip test failed, continuing\r\n");
    }
    if (gpu_test_concurrent_tasks(
            GPU_TEST_DRAW_WIDTH, GPU_TEST_DRAW_HEIGHT) != 0) {
        cst_puts("GPU_DIRECT: concurrent drawing test failed, continuing\r\n");
    }

    if (gpu_test_sweep_supported_modes() != 0) {
        cst_puts("GPU_DIRECT: monitor mode sweep failed\r\n");
    }
    if (gpu_test_stop_restart_shutdown() != 0) {
        cst_puts("GPU_DIRECT: stop/restart/shutdown test failed\r\n");
        return;
    }
    if (gpu_test_library_api() != 0) {
        cst_puts("GPU_LIB: library API test failed\r\n");
#if GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS
        if (i915_gpu_render_recovery_required)
            return;
#endif
    } else {
        cst_puts("GPU_LIB: library API test complete\r\n");
#if GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS
        library_tests_passed = 1;
#endif
#if GPU_TEST_ENABLE_UPDATE_BENCHMARK
        if (gpu_test_update_benchmark() != 0) {
            cst_puts("[11] ERROR: demo update benchmark failed\r\n");
        }
#endif
    }
	acrn_gpu_engine_readonly_test();
#if GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS
	if (library_tests_passed) {
		if (gpu_test_auto_load_shift() != I915_GPU_LIB_OK) {
			cst_puts("GPU_AUTO_LOAD: additional hardware evaluation failed\r\n");
		}
		if (gpu_test_auto_rect_sizes() != I915_GPU_LIB_OK) {
			cst_puts("GPU_RECT_SIZE: additional hardware evaluation failed\r\n");
		}
		if (gpu_test_direct_rect_benchmark() != I915_GPU_LIB_OK) {
			cst_puts("GPU_DIRECT_RECT: direct drawing benchmark failed\r\n");
		}
	}
#endif
    if (i915_gpu_lib_is_ready()) {
        int cube_result;

        cst_puts("GPU_LIB: displaying software-rendered rotating 3D cube\r\n");
        cube_result = i915_gpu_cube_demo_run(640U, 33U);
        if (cube_result != I915_GPU_LIB_OK) {
            cst_puts("GPU_LIB: ERROR: rotating cube demo failed\r\n");
        } else {
            cst_puts("GPU_LIB: rotating cube demo complete\r\n");
        }
    } else {
        cst_puts("GPU_LIB: rotating cube demo skipped; library is not ready\r\n");
    }
	acrn_gpu_3d_readonly_test();
#if GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS
    if (acrn_gpu_3d_forcewake_test() != 0)
        return;
    if (i915_tkernel_3d_diagnose_rcs_smoke() != 0) {
        cst_puts("I915_3D: ERROR: RCS candidate test failed\r\n");
        return;
    }
#if GPU_TEST_ENABLE_RCS_STOP_PROBE
    if (i915_tkernel_3d_diagnose_rcs_stop() != 0) {
        cst_puts("I915_3D: ERROR: RCS stop test failed; check restoration log\r\n");
        return;
    }
#else
    cst_puts("I915_3D: RCS stop probe disabled by build configuration\r\n");
#endif
#if GPU_TEST_ENABLE_RCS_TLB_PROBE
    if (i915_tkernel_3d_diagnose_rcs_tlb() != 0) {
        cst_puts("I915_3D: ERROR: RCS TLB test failed; check pending/wake log\r\n");
        return;
    }
#else
    cst_puts("I915_3D: RCS TLB probe disabled by build configuration\r\n");
#endif
#endif
#endif
}
