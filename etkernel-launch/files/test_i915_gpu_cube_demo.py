"""Host-side tests for the software-rasterized rotating cube demo."""
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent
API = r"""
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "i915_gpu_3d.h"
#define I915_GPU_LIB_OK 0
#define I915_GPU_LIB_ERR_PARAM -1
#define I915_GPU_LIB_ERR_STATE -2
#define I915_GPU_LIB_ERR_UNSUPPORTED -3
#define I915_GPU_LIB_ERR_DEVICE -5
#define I915_GPU_COLOR_WHITE 0xFFFFFFFFU
#define I915_GPU_COLOR_BLACK 0xFF000000U
#define I915_GPU_RGB(r, g, b) (0xFF000000U | ((r) << 16) | ((g) << 8) | (b))
enum i915_gpu_pixel_format { I915_GPU_PIXEL_XRGB8888 = 2 };
static uint32_t width = 640, height = 480;
static uint32_t clear_calls, update_calls;
static uint32_t image_calls, image_colored_pixels, image_face_pixels;
static uint32_t image_face_color_count;
static int image_has_only_material_colors;
static uint32_t image_pixels[480 * 480];
static uint32_t begin_calls, end_calls, delay_calls, last_delay;
static uint32_t last_clear, cpu_updates;
static const char *last_status;
static int clear_error, present_error;
static int ready = 1;
static int i915_gpu_lib_is_ready(void) { return ready; }
static uint32_t i915_gpu_lib_width(void) { return width; }
static uint32_t i915_gpu_lib_height(void) { return height; }
static int i915_gpu_lib_begin(void) { begin_calls++; return I915_GPU_LIB_OK; }
static void i915_gpu_lib_end(void) { end_calls++; }
static int i915_gpu_lib_clear(uint32_t color) {
    assert(color != 0U); clear_calls++; last_clear = color;
    return color == I915_GPU_COLOR_BLACK ? clear_error : I915_GPU_LIB_OK;
}
static int i915_gpu_lib_fill_rect(int32_t x, int32_t y, uint32_t rect_width,
        uint32_t rect_height, uint32_t color) {
    assert(x == 16 && y == 16 && rect_width == width - 32U &&
           rect_height == 48U && color == I915_GPU_RGB(0x0B, 0x12, 0x24));
    return I915_GPU_LIB_OK;
}
static int i915_gpu_lib_draw_text(void *font, int32_t x, int32_t y,
        const char *text, uint32_t color) {
    assert(font == 0 && x == 28 && y == 24);
    assert(color == I915_GPU_COLOR_WHITE);
    last_status = text;
    return I915_GPU_LIB_OK;
}
static int i915_gpu_lib_draw_image(const void *source, uint32_t source_bytes,
        uint32_t stride, uint32_t image_width, uint32_t image_height,
        enum i915_gpu_pixel_format format, int32_t x, int32_t y) {
    const uint32_t *pixels = (const uint32_t *)source;
    uint32_t row, column;
    uint32_t face_colors[32], face_color_count = 0;
    static const uint32_t material_colors[] = {
        0xFF27C3FFU, 0xFFA854F5U, 0xFFFF7043U,
        0xFFFFC857U, 0xFF78E08FU, 0xFF4F8CFFU, 0xFF70C8FFU,
        0xFF20B8E8U, 0xFFE8B820U, 0xFF848470U, 0xFF848470U,
        0xFF848470U
    };
    uint32_t material_index;
    image_has_only_material_colors = 1;
    assert(source != 0 && format == I915_GPU_PIXEL_XRGB8888);
    assert(image_width != 0 && image_height != 0);
    assert(stride == image_width * sizeof(uint32_t));
    assert(source_bytes == image_width * image_height * sizeof(uint32_t));
    assert(x >= 0 && y >= 0 && (uint32_t)x + image_width <= width);
    assert((uint32_t)y + image_height <= height);
    image_colored_pixels = 0;
    image_face_pixels = 0;
    for (row = 0; row < image_height; row++) {
        for (column = 0; column < image_width; column++) {
            uint32_t pixel = pixels[row * image_width + column];

            image_pixels[row * image_width + column] =
                pixel;
            if (pixel != I915_GPU_RGB(0x0B, 0x12, 0x24))
                image_colored_pixels++;
            if (pixel != I915_GPU_RGB(0x0B, 0x12, 0x24) &&
                pixel != I915_GPU_COLOR_WHITE) {
                uint32_t color_index;
                for (material_index = 0U;
                     material_index < sizeof(material_colors) /
                         sizeof(material_colors[0]); material_index++) {
                    if (pixel == material_colors[material_index])
                        break;
                }
                if (material_index ==
                    sizeof(material_colors) / sizeof(material_colors[0]))
                    image_has_only_material_colors = 0;

                image_face_pixels++;
                for (color_index = 0U; color_index < face_color_count;
                     color_index++) {
                    if (face_colors[color_index] == pixel)
                        break;
                }
                if (color_index == face_color_count &&
                    face_color_count < 32U)
                    face_colors[face_color_count++] = pixel;
            }
        }
    }
    image_face_color_count = face_color_count;
    image_calls++;
    return I915_GPU_LIB_OK;
}
#define I915_GPU_LIB_BACKEND_CPU 0
static int i915_gpu_lib_update_backend(int backend) {
    assert(backend == I915_GPU_LIB_BACKEND_CPU);
    cpu_updates++; update_calls++; return present_error;
}
#if !GPU_TEST_CUBE_ENTRY
static int i915_gpu_lib_update(void) {
    update_calls++; return present_error;
}
#endif
static int tk_dly_tsk(int ms) {
    assert(ms > 0); delay_calls++; last_delay = (uint32_t)ms; return 0;
}
"""

class CubeDemoTest(unittest.TestCase):
    def test_distance_fog_on_spotlight_texture(self):
        engine = (ROOT / "i915_gpu_3d.c").read_text()
        engine = engine.replace('#include "i915_gpu_3d.h"', '')
        source = (ROOT / "i915_gpu_cube_demo.c").read_text()
        source = source.replace('#include <stdint.h>', '')
        source = source.replace('#include "i915_gpu_3d.h"', '')
        source = source.replace('#include "i915_gpu_lib.h"', '')
        program = API + engine + source + r"""
int main(void) {
    uint32_t clear_image[480 * 480];
    uint32_t index, changed = 0;
    assert(i915_gpu_cube_demo_run_textured(1, 0) == I915_GPU_LIB_OK);
    for (index = 0; index < 480 * 480; index++)
        clear_image[index] = image_pixels[index];
    assert(i915_gpu_cube_demo_run_fogged(1, 0) == I915_GPU_LIB_OK);
    assert(strcmp(last_status, "PHASE 4/13: SPOTLIGHT + FOG") == 0);
    for (index = 0; index < 480 * 480; index++) {
        if (image_pixels[index] != clear_image[index])
            changed++;
    }
    assert(changed > 1000);
    assert(image_face_pixels > 1000 && image_face_color_count > 2);
    assert(begin_calls == end_calls);
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-cube-fog-test-") as tmp:
            binary = Path(tmp) / "cube-fog-test"
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), "-x", "c", "-", "-o", str(binary)],
                input=program, text=True, check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_alpha_blended_line_demo(self):
        engine = (ROOT / "i915_gpu_3d.c").read_text()
        engine = engine.replace('#include "i915_gpu_3d.h"', '')
        source = (ROOT / "i915_gpu_cube_demo.c").read_text()
        source = source.replace('#include <stdint.h>', '')
        source = source.replace('#include "i915_gpu_3d.h"', '')
        source = source.replace('#include "i915_gpu_lib.h"', '')
        program = API + engine + source + r"""
int main(void) {
    uint32_t index, low_alpha = 0, medium_alpha = 0, high_alpha = 0;
    assert(i915_gpu_cube_demo_run_line_alpha(1, 0) == I915_GPU_LIB_OK);
    assert(strcmp(last_status, "PHASE 13/13: LINE ALPHA LEVELS") == 0);
    for (index = 0U; index < 480U * 480U; index++) {
        uint32_t red = (image_pixels[index] >> 16) & 0xFFU;
        uint32_t green = (image_pixels[index] >> 8) & 0xFFU;
        if (red > 50U && red < 110U && red > green + 30U)
            low_alpha++;
        else if (red >= 110U && red < 190U && red > green + 30U)
            medium_alpha++;
        else if (red >= 190U && red > green + 30U)
            high_alpha++;
    }
    assert(low_alpha > 100U && medium_alpha > 100U && high_alpha > 100U);
    assert(begin_calls == end_calls);
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-cube-line-alpha-") as tmp:
            binary = Path(tmp) / "cube-line-alpha-test"
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), "-x", "c", "-", "-o", str(binary)],
                input=program, text=True, check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_vertex_alpha_gradient_demo(self):
        engine = (ROOT / "i915_gpu_3d.c").read_text()
        engine = engine.replace('#include "i915_gpu_3d.h"', '')
        source = (ROOT / "i915_gpu_cube_demo.c").read_text()
        source = source.replace('#include <stdint.h>', '')
        source = source.replace('#include "i915_gpu_3d.h"', '')
        source = source.replace('#include "i915_gpu_lib.h"', '')
        program = API + engine + source + r"""
int main(void) {
    uint32_t top, bottom;
    assert(i915_gpu_cube_demo_run_vertex_alpha(1, 0) == I915_GPU_LIB_OK);
    assert(strcmp(last_status, "PHASE 12/13: VERTEX ALPHA GRADIENT") == 0);
    top = image_pixels[244 * 480 + 240];
    bottom = image_pixels[252 * 480 + 240];
    assert(((top >> 16) & 0xFFU) > ((bottom >> 16) & 0xFFU));
    assert(begin_calls == end_calls);
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-cube-vertex-alpha-") as tmp:
            binary = Path(tmp) / "cube-vertex-alpha-test"
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), "-x", "c", "-", "-o", str(binary)],
                input=program, text=True, check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_argb_texture_alpha_demo(self):
        engine = (ROOT / "i915_gpu_3d.c").read_text()
        engine = engine.replace('#include "i915_gpu_3d.h"', '')
        source = (ROOT / "i915_gpu_cube_demo.c").read_text()
        source = source.replace('#include <stdint.h>', '')
        source = source.replace('#include "i915_gpu_3d.h"', '')
        source = source.replace('#include "i915_gpu_lib.h"', '')
        program = API + engine + source + r"""
int main(void) {
    uint32_t index, distinct = 0;
    assert(i915_gpu_cube_demo_run_argb_texture_alpha(1, 0) ==
        I915_GPU_LIB_OK);
    assert(strcmp(last_status, "PHASE 11/13: ARGB TEXTURE ALPHA") == 0);
    for (index = 0U; index < 480U * 480U; index++) {
        if (image_pixels[index] != 0xFF101830U &&
            image_pixels[index] != 0xFF204060U &&
            image_pixels[index] != I915_GPU_COLOR_WHITE)
            distinct++;
    }
    assert(distinct > 1000U);
    assert(begin_calls == end_calls);
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-cube-argb-alpha-") as tmp:
            binary = Path(tmp) / "cube-argb-alpha-test"
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), "-x", "c", "-", "-o", str(binary)],
                input=program, text=True, check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_orthographic_cube_demo(self):
        engine = (ROOT / "i915_gpu_3d.c").read_text()
        engine = engine.replace('#include "i915_gpu_3d.h"', '')
        source = (ROOT / "i915_gpu_cube_demo.c").read_text()
        source = source.replace('#include <stdint.h>', '')
        source = source.replace('#include "i915_gpu_3d.h"', '')
        source = source.replace('#include "i915_gpu_lib.h"', '')
        program = API + engine + source + r"""
int main(void) {
    uint32_t perspective_image[480 * 480];
    uint32_t index, changed = 0;
    assert(i915_gpu_cube_demo_run_fogged(1, 0) == I915_GPU_LIB_OK);
    for (index = 0; index < 480 * 480; index++)
        perspective_image[index] = image_pixels[index];
    assert(i915_gpu_cube_demo_run_orthographic(1, 0) == I915_GPU_LIB_OK);
    assert(strcmp(last_status, "PHASE 5/13: ORTHOGRAPHIC") == 0);
    for (index = 0; index < 480 * 480; index++) {
        if (image_pixels[index] != perspective_image[index])
            changed++;
    }
    assert(changed > 1000);
    assert(image_face_pixels > 1000 && image_face_color_count > 2);
    assert(begin_calls == end_calls);
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-cube-ortho-test-") as tmp:
            binary = Path(tmp) / "cube-ortho-test"
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), "-x", "c", "-", "-o", str(binary)],
                input=program, text=True, check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_front_cull_cube_demo(self):
        engine = (ROOT / "i915_gpu_3d.c").read_text()
        engine = engine.replace('#include "i915_gpu_3d.h"', '')
        source = (ROOT / "i915_gpu_cube_demo.c").read_text()
        source = source.replace('#include <stdint.h>', '')
        source = source.replace('#include "i915_gpu_3d.h"', '')
        source = source.replace('#include "i915_gpu_lib.h"', '')
        program = API + engine + source + r"""
int main(void) {
    uint32_t back_culled_image[480 * 480];
    uint32_t index, changed = 0;
    assert(i915_gpu_cube_demo_run_fogged(1, 0) == I915_GPU_LIB_OK);
    for (index = 0; index < 480 * 480; index++)
        back_culled_image[index] = image_pixels[index];
    assert(i915_gpu_cube_demo_run_front_cull(1, 0) == I915_GPU_LIB_OK);
    assert(strcmp(last_status, "PHASE 6/13: FRONT-FACE CULL") == 0);
    for (index = 0; index < 480 * 480; index++) {
        if (image_pixels[index] != back_culled_image[index])
            changed++;
    }
    assert(changed > 1000);
    assert(image_face_pixels > 1000 && image_face_color_count > 2);
    assert(begin_calls == end_calls);
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-cube-front-cull-") as tmp:
            binary = Path(tmp) / "cube-front-cull"
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), "-x", "c", "-", "-o", str(binary)],
                input=program, text=True, check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_tinted_texture_cube_demo(self):
        engine = (ROOT / "i915_gpu_3d.c").read_text()
        engine = engine.replace('#include "i915_gpu_3d.h"', '')
        source = (ROOT / "i915_gpu_cube_demo.c").read_text()
        source = source.replace('#include <stdint.h>', '')
        source = source.replace('#include "i915_gpu_3d.h"', '')
        source = source.replace('#include "i915_gpu_lib.h"', '')
        program = API + engine + source + r"""
int main(void) {
    uint32_t untinted_image[480 * 480];
    uint32_t index, changed = 0;
    assert(i915_gpu_cube_demo_run_fogged(1, 0) == I915_GPU_LIB_OK);
    for (index = 0; index < 480 * 480; index++)
        untinted_image[index] = image_pixels[index];
    assert(i915_gpu_cube_demo_run_tinted_texture(1, 0) == I915_GPU_LIB_OK);
    assert(strcmp(last_status, "PHASE 7/13: TEXTURE TINT") == 0);
    for (index = 0; index < 480 * 480; index++) {
        if (image_pixels[index] != untinted_image[index])
            changed++;
    }
    assert(changed > 1000);
    assert(image_face_pixels > 1000 && image_face_color_count > 2);
    assert(begin_calls == end_calls);
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-cube-tint-test-") as tmp:
            binary = Path(tmp) / "cube-tint-test"
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), "-x", "c", "-", "-o", str(binary)],
                input=program, text=True, check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_texture_repeat_cube_demo(self):
        engine = (ROOT / "i915_gpu_3d.c").read_text()
        engine = engine.replace('#include "i915_gpu_3d.h"', '')
        source = (ROOT / "i915_gpu_cube_demo.c").read_text()
        source = source.replace('#include <stdint.h>', '')
        source = source.replace('#include "i915_gpu_3d.h"', '')
        source = source.replace('#include "i915_gpu_lib.h"', '')
        program = API + engine + source + r"""
int main(void) {
    uint32_t tinted_image[480 * 480];
    uint32_t index, changed = 0;
    assert(i915_gpu_cube_demo_run_tinted_texture(1, 0) == I915_GPU_LIB_OK);
    for (index = 0; index < 480 * 480; index++)
        tinted_image[index] = image_pixels[index];
    assert(i915_gpu_cube_demo_run_texture_repeat(1, 0) == I915_GPU_LIB_OK);
    assert(strcmp(last_status, "PHASE 8/13: REPEATING TEXTURE") == 0);
    for (index = 0; index < 480 * 480; index++) {
        if (image_pixels[index] != tinted_image[index])
            changed++;
    }
    assert(changed > 1000);
    assert(image_face_pixels > 1000 && image_face_color_count > 2);
    assert(begin_calls == end_calls);
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-cube-repeat-test-") as tmp:
            binary = Path(tmp) / "cube-repeat-test"
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), "-x", "c", "-", "-o", str(binary)],
                input=program, text=True, check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_texture_alpha_cube_demo(self):
        engine = (ROOT / "i915_gpu_3d.c").read_text()
        engine = engine.replace('#include "i915_gpu_3d.h"', '')
        source = (ROOT / "i915_gpu_cube_demo.c").read_text()
        source = source.replace('#include <stdint.h>', '')
        source = source.replace('#include "i915_gpu_3d.h"', '')
        source = source.replace('#include "i915_gpu_lib.h"', '')
        program = API + engine + source + r"""
int main(void) {
    uint32_t repeated_image[480 * 480];
    uint32_t index, changed = 0;
    assert(i915_gpu_cube_demo_run_texture_repeat(1, 0) == I915_GPU_LIB_OK);
    for (index = 0; index < 480 * 480; index++)
        repeated_image[index] = image_pixels[index];
    assert(i915_gpu_cube_demo_run_texture_alpha(1, 0) == I915_GPU_LIB_OK);
    assert(strcmp(last_status, "PHASE 9/13: ALPHA BLENDING") == 0);
    for (index = 0; index < 480 * 480; index++) {
        if (image_pixels[index] != repeated_image[index])
            changed++;
    }
    assert(changed > 1000);
    assert(image_face_pixels > 1000 && image_face_color_count > 2);
    assert(begin_calls == end_calls);
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-cube-alpha-test-") as tmp:
            binary = Path(tmp) / "cube-alpha-test"
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), "-x", "c", "-", "-o", str(binary)],
                input=program, text=True, check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_solid_triangle_alpha_demo(self):
        engine = (ROOT / "i915_gpu_3d.c").read_text()
        engine = engine.replace('#include "i915_gpu_3d.h"', '')
        source = (ROOT / "i915_gpu_cube_demo.c").read_text()
        source = source.replace('#include <stdint.h>', '')
        source = source.replace('#include "i915_gpu_3d.h"', '')
        source = source.replace('#include "i915_gpu_lib.h"', '')
        program = API + engine + source + r"""
int main(void) {
    assert(i915_gpu_cube_demo_run_solid_alpha(1, 0) == I915_GPU_LIB_OK);
    assert(strcmp(last_status, "PHASE 10/13: SOLID TRIANGLE ALPHA") == 0);
    assert(image_pixels[240 * 480 + 240] == 0xFF907484U);
    assert(begin_calls == end_calls);
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-cube-solid-alpha-") as tmp:
            binary = Path(tmp) / "cube-solid-alpha-test"
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), "-x", "c", "-", "-o", str(binary)],
                input=program, text=True, check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_textured_cube_demo(self):
        engine = (ROOT / "i915_gpu_3d.c").read_text()
        engine = engine.replace('#include "i915_gpu_3d.h"', '')
        source = (ROOT / "i915_gpu_cube_demo.c").read_text()
        source = source.replace('#include <stdint.h>', '')
        source = source.replace('#include "i915_gpu_3d.h"', '')
        source = source.replace('#include "i915_gpu_lib.h"', '')
        program = API + engine + source + r"""
int main(void) {
    assert(i915_gpu_cube_demo_run_textured(1, 0) == I915_GPU_LIB_OK);
    assert(image_calls == 1 && image_face_pixels > 1000);
    assert(image_face_color_count > 2);
    assert(!image_has_only_material_colors);
    assert(begin_calls == end_calls);
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-cube-texture-test-") as tmp:
            binary = Path(tmp) / "cube-texture-test"
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), "-x", "c", "-", "-o", str(binary)],
                input=program, text=True, check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_lighting_direction_and_ambient_only(self):
        engine = (ROOT / "i915_gpu_3d.c").read_text()
        engine = engine.replace('#include "i915_gpu_3d.h"', '')
        source = (ROOT / "i915_gpu_cube_demo.c").read_text()
        source = source.replace('#include <stdint.h>', '')
        source = source.replace('#include "i915_gpu_3d.h"', '')
        source = source.replace('#include "i915_gpu_lib.h"', '')
        program = API + engine + source + r"""
int main(void) {
    uint32_t reference[480 * 480];
    uint32_t index, changed = 0;
    assert(i915_gpu_cube_demo_run_lighting_mode(1, 0, 0) == 0);
    for (index = 0; index < 480 * 480; index++)
        reference[index] = image_pixels[index];
    assert(i915_gpu_cube_demo_run_lighting_mode(1, 0, 1) == 0);
    for (index = 0; index < 480 * 480; index++) {
        if (image_pixels[index] != reference[index])
            changed++;
    }
    assert(changed > 100);
    assert(i915_gpu_cube_demo_run_lighting_mode(1, 0, 2) == 0);
    assert(image_face_pixels > 1000 && image_face_color_count == 1);
    assert(image_has_only_material_colors);
    assert(i915_gpu_cube_demo_run_lighting_mode(1, 0, 3) ==
           I915_GPU_LIB_ERR_PARAM);
    assert(image_calls == 3 && begin_calls == end_calls);
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-cube-light-test-") as tmp:
            binary = Path(tmp) / "cube-light-test"
            subprocess.run(
                ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), "-x", "c", "-", "-o", str(binary)],
                input=program, text=True, check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_projection_and_animation(self):
        engine = (ROOT / "i915_gpu_3d.c").read_text()
        engine = engine.replace('#include "i915_gpu_3d.h"', '')
        source = (ROOT / "i915_gpu_cube_demo.c").read_text()
        source = source.replace('#include <stdint.h>', '')
        source = source.replace('#include "i915_gpu_3d.h"', '')
        source = source.replace('#include "i915_gpu_lib.h"', '')
        source = API + engine + source + r"""
int main(void) {
    uint32_t previous_image[480 * 480];
    uint32_t i, changed = 0;
    assert(i915_gpu_cube_demo_run(3, 16) == I915_GPU_LIB_OK);
    assert(begin_calls == 4 && end_calls == 4 && clear_calls == 2);
    assert(update_calls == 4 && delay_calls == 2 && last_delay == 16);
    assert(last_clear == I915_GPU_COLOR_BLACK);
#if GPU_TEST_CUBE_ENTRY
    assert(cpu_updates == 4);
#else
    assert(cpu_updates == 1);
#endif
    assert(image_calls == 3 && image_colored_pixels > 0);
    assert(image_face_pixels > 1000);
    assert(image_face_color_count > 1);
    for (i = 0; i < 480 * 480; i++)
        previous_image[i] = image_pixels[i];
    assert(i915_gpu_cube_demo_run(1, 0) == I915_GPU_LIB_OK);
    for (i = 0; i < 480 * 480; i++) {
        if (image_pixels[i] != previous_image[i])
            changed++;
    }
    assert(changed > 100);
    assert(i915_gpu_cube_demo_run(0, 0) == I915_GPU_LIB_ERR_PARAM);
    clear_error = -5;
    assert(i915_gpu_cube_demo_run(1, 0) == -5);
    assert(begin_calls == end_calls);
    clear_error = 0;
    present_error = -4;
    assert(i915_gpu_cube_demo_run(1, 0) == -4);
    assert(begin_calls == end_calls);
    present_error = 0;
    ready = 0;
    assert(i915_gpu_cube_demo_run(1, 0) == I915_GPU_LIB_ERR_STATE);
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-cube-test-") as tmp:
            binary = Path(tmp) / "cube-test"
            for mode in (0, 1):
                subprocess.run(
                    ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                     "-I", str(ROOT), f"-DGPU_TEST_CUBE_ENTRY={mode}",
                     "-x", "c", "-", "-o", str(binary)],
                    input=source, text=True, check=True,
                )
                subprocess.run([str(binary)], check=True)

    def test_dedicated_entry_dispatch_and_failures(self):
        source = (ROOT / "acrn_gpu_direct_test.c").read_text()
        config = source[
            source.index("#ifndef GPU_TEST_3D_READONLY_ENTRY"):
            source.index("#define I915_GPU_ENGINE_WITH_DISPLAY_DRIVER")]
        query = source[
            source.index("int acrn_gpu_direct_test_diagnostic_only(void)"):
            source.index("/* Run only after the display driver")]
        entry = source[source.index("#if GPU_TEST_CUBE_ENTRY\nstatic int"):
                       source.index("void acrn_gpu_direct_test_main(void)")]
        dispatch = source[source.index("void acrn_gpu_direct_test_main(void)"):]
        harness = r"""
#include <assert.h>
#include <stdint.h>
#include <string.h>
#define I915_GPU_LIB_OK 0
#define I915_GPU_RGB(r, g, b) (0xFF000000U | ((r) << 16) | ((g) << 8) | (b))
#if GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS || GPU_TEST_ENABLE_BCS_STARTUP_RESET || \
    GPU_TEST_ENABLE_RCS_STOP_PROBE || GPU_TEST_ENABLE_RCS_STARTUP_RESET || \
    GPU_TEST_ENABLE_RCS_TLB_PROBE || GPU_TEST_ENABLE_RCS_MEMORY_OBSERVATION
#error "cube entry must not enable engine diagnostics"
#endif
struct i915_gpu_lib_config {
    void (*log_fn)(const char *);
    uint32_t background;
    const void *font_data;
    uint32_t font_data_size;
    uint32_t font_pixel_size;
};
static int init_result, demo_result, inits, light_mode_calls, completed, errors;
static int fogged_calls;
static int orthographic_calls;
static int front_cull_calls;
static int tinted_texture_calls;
static int texture_repeat_calls;
static int texture_alpha_calls;
static int solid_alpha_calls;
static int argb_alpha_calls;
static int vertex_alpha_calls;
static int line_alpha_calls;
static const uint8_t ricty_diminished_discord_regular_data[] = {1U};
static const uint32_t ricty_diminished_discord_regular_size = 1U;
static void cst_puts(const char *text) {
    if (strstr(text, "ERROR:")) errors++;
    if (strstr(text, "GPU_CUBE: complete;")) completed++;
}
static void i915_gpu_lib_default_config(struct i915_gpu_lib_config *config) {
    memset(config, 0, sizeof(*config));
}
static int i915_gpu_lib_init(const struct i915_gpu_lib_config *config) {
    assert(config->log_fn == cst_puts &&
           config->font_data == ricty_diminished_discord_regular_data &&
           config->font_data_size == ricty_diminished_discord_regular_size &&
           config->font_pixel_size == 32U);
    inits++;
    light_mode_calls = 0;
    fogged_calls = 0;
    orthographic_calls = 0;
    front_cull_calls = 0;
    tinted_texture_calls = 0;
    texture_repeat_calls = 0;
    texture_alpha_calls = 0;
    solid_alpha_calls = 0;
    argb_alpha_calls = 0;
    vertex_alpha_calls = 0;
    line_alpha_calls = 0;
    return init_result;
}
static int i915_gpu_cube_demo_run_lighting_mode(uint32_t frames,
        uint32_t delay, uint32_t mode) {
    assert(frames == 256 && delay == 33 &&
           mode == (uint32_t)(light_mode_calls % 3));
    assert((frames - 1) * delay >= 8000);
    light_mode_calls++;
    return demo_result;
}
static int i915_gpu_cube_demo_run_fogged(uint32_t frames, uint32_t delay) {
    assert(frames == 256 && delay == 33);
    fogged_calls++;
    return demo_result;
}
static int i915_gpu_cube_demo_run_orthographic(uint32_t frames,
        uint32_t delay) {
    assert(frames == 256 && delay == 33);
    orthographic_calls++;
    return demo_result;
}
static int i915_gpu_cube_demo_run_front_cull(uint32_t frames,
        uint32_t delay) {
    assert(frames == 256 && delay == 33);
    front_cull_calls++;
    return demo_result;
}
static int i915_gpu_cube_demo_run_tinted_texture(uint32_t frames,
        uint32_t delay) {
    assert(frames == 256 && delay == 33);
    tinted_texture_calls++;
    return demo_result;
}
static int i915_gpu_cube_demo_run_texture_repeat(uint32_t frames,
        uint32_t delay) {
    assert(frames == 256 && delay == 33);
    texture_repeat_calls++;
    return demo_result;
}
static int i915_gpu_cube_demo_run_texture_alpha(uint32_t frames,
        uint32_t delay) {
    assert(frames == 256 && delay == 33);
    texture_alpha_calls++;
    return demo_result;
}
static int i915_gpu_cube_demo_run_solid_alpha(uint32_t frames,
        uint32_t delay) {
    assert(frames == 256 && delay == 33);
    solid_alpha_calls++;
    return demo_result;
}
static int i915_gpu_cube_demo_run_argb_texture_alpha(uint32_t frames,
        uint32_t delay) {
    assert(frames == 256 && delay == 33);
    argb_alpha_calls++;
    return demo_result;
}
static int i915_gpu_cube_demo_run_vertex_alpha(uint32_t frames,
        uint32_t delay) {
    assert(frames == 256 && delay == 33);
    vertex_alpha_calls++;
    return demo_result;
}
static int i915_gpu_cube_demo_run_line_alpha(uint32_t frames,
        uint32_t delay) {
    assert(frames == 256 && delay == 33);
    line_alpha_calls++;
    return demo_result;
}
"""
        checks = r"""
int main(void) {
    assert(acrn_gpu_direct_test_diagnostic_only() == 1);
    acrn_gpu_direct_test_main();
    assert(inits == 1 && light_mode_calls == 3 && fogged_calls == 1 &&
           orthographic_calls == 1 && front_cull_calls == 1 &&
           tinted_texture_calls == 1 && texture_repeat_calls == 1 &&
           texture_alpha_calls == 1 && solid_alpha_calls == 1 &&
           argb_alpha_calls == 1 && vertex_alpha_calls == 1 &&
           line_alpha_calls == 1 &&
           completed == 1 && errors == 0);
    init_result = -5;
    acrn_gpu_direct_test_main();
    assert(inits == 2 && light_mode_calls == 0 && fogged_calls == 0 &&
           orthographic_calls == 0 && front_cull_calls == 0 &&
           tinted_texture_calls == 0 && texture_repeat_calls == 0 &&
           texture_alpha_calls == 0 && solid_alpha_calls == 0 &&
           argb_alpha_calls == 0 && vertex_alpha_calls == 0 &&
           line_alpha_calls == 0 &&
           completed == 1 && errors == 1);
    init_result = 0;
    demo_result = -4;
    acrn_gpu_direct_test_main();
    assert(inits == 3 && light_mode_calls == 1 && fogged_calls == 0 &&
           orthographic_calls == 0 && front_cull_calls == 0 &&
           tinted_texture_calls == 0 && texture_repeat_calls == 0 &&
           texture_alpha_calls == 0 && solid_alpha_calls == 0 &&
           argb_alpha_calls == 0 && vertex_alpha_calls == 0 &&
           line_alpha_calls == 0 &&
           completed == 1 && errors == 2);
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-cube-entry-") as tmp:
            binary = Path(tmp) / "entry"
            command = ["cc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                       "-DGPU_TEST_CUBE_ENTRY=1", "-x", "c", "-",
                       "-o", str(binary)]
            program = config + query + harness + entry + dispatch + checks
            subprocess.run(command, input=program, text=True, check=True)
            subprocess.run([str(binary)], check=True)
            for conflict in (
                "GPU_TEST_3D_READONLY_ENTRY", "GPU_TEST_3D_FORCEWAKE_ENTRY",
                "GPU_TEST_3D_CANDIDATE_ENTRY", "GPU_TEST_3D_OBSERVE_ENTRY",
                "GPU_TEST_3D_RCS_STORE_ENTRY", "GPU_TEST_3D_RCS_TRIANGLE",
                "GPU_TEST_3D_RCS_PRESENT", "GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS",
                "GPU_TEST_ENABLE_BCS_STARTUP_RESET",
                "GPU_TEST_ENABLE_RCS_STOP_PROBE",
                "GPU_TEST_ENABLE_RCS_STARTUP_RESET",
                "GPU_TEST_ENABLE_RCS_TLB_PROBE",
                "GPU_TEST_ENABLE_RCS_MEMORY_OBSERVATION",
            ):
                with self.subTest(conflict=conflict):
                    result = subprocess.run(
                        command + [f"-D{conflict}=1"], input=program,
                        text=True, capture_output=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("#error", result.stderr)


if __name__ == "__main__":
    unittest.main()
