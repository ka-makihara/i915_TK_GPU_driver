"""Host-compile the GPU diagnostic checks with a deterministic display model."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parent


def extract_function(source, signature):
    start = source.index(signature)
    opening = source.index("{", start)
    depth = 0
    for index in range(opening, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[start:index + 1]
    raise AssertionError("Unterminated function: " + signature)


class GpuRuntimeChecksTest(unittest.TestCase):
    def test_gen12_fault_validity(self):
        source = (ROOT / "i915_gpu_drv.c").read_text()
        function = extract_function(source, "static int gpu_has_fault(")
        harness = r'''
#ifndef COMPILE_I386
#include <assert.h>
#else
void test_fail(void);
#define assert(x) ((x) ? (void)0 : test_fail())
#endif
#include <stdint.h>
#define GPU_TEST_REG_GEN12_RING_FAULT 0xCEC4U
#define GPU_TEST_RING_FAULT_VALID 1U
struct gpu_test_device { int unused; };
static uint32_t fault, reads, errors;
static void gpu_log(const char *text) { assert(text); errors++; }
static uint32_t gpu_test_read_reg(const struct gpu_test_device *dev, uint32_t reg) {
    assert(dev && reg == GPU_TEST_REG_GEN12_RING_FAULT);
    reads++;
    return fault;
}
'''
        cases = r'''
int main(void) {
    struct gpu_test_device dev = {0};
    fault = 0;
    assert(!gpu_has_fault(&dev) && reads == 1 && errors == 0);
    fault = 0x1000; /* Details without VALID are not an active fault. */
    assert(!gpu_has_fault(&dev) && errors == 0);
    fault = 1;
    assert(gpu_has_fault(&dev) && errors == 1);
    fault = 0x1001;
    assert(gpu_has_fault(&dev) && errors == 2);
    fault = UINT32_MAX;
    assert(gpu_has_fault(&dev) && errors == 3 && reads == 5);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-fault-valid-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness + function + cases)
            options = ["-std=gnu89", "-Wall", "-Wextra", "-Werror"]
            subprocess.run(["cc", *options, str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
            subprocess.run(["cc", *options, "-m32", "-ffreestanding",
                            "-DCOMPILE_I386", "-c",
                            str(cfile), "-o", str(path / "test.o")], check=True)
        draw_area = extract_function(source, "static int gpu_api_set_draw_area(")
        self.assertIn("gpu_has_fault(&gpu_device)", draw_area)

    def test_auto_selection_and_gpu_fill_hardware_checks(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "A host C compiler is required")
        source = (ROOT / "acrn_gpu_direct_test.c").read_text()
        checks = "\n".join((
            extract_function(source, "static int gpu_test_library_gpu_dirty_offset("),
            extract_function(source, "static int gpu_test_library_auto_backend("),
            extract_function(source, "static int gpu_test_library_gpu_fill("),
        ))
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>

#define I915_GPU_LIB_OK 0
#define I915_GPU_LIB_ERR_PARAM -1
#define I915_GPU_LIB_ERR_STATE -2
#define I915_GPU_LIB_ERR_UNSUPPORTED -3
#define I915_GPU_LIB_ERR_DEVICE -5

typedef uint32_t i915_gpu_color_t;
#define I915_GPU_RGB(r, g, b) \
    (0xFF000000U | ((uint32_t)(r) << 16) | ((uint32_t)(g) << 8) | (uint32_t)(b))

enum i915_gpu_lib_render_backend {
    I915_GPU_LIB_BACKEND_CPU = 0,
    I915_GPU_LIB_BACKEND_GPU = 1,
    I915_GPU_LIB_BACKEND_AUTO = 2
};
struct i915_gpu_draw_area { uint32_t width, height, stride; };
struct i915_gpu_dirty_rect { uint32_t x, y, width, height; };
struct gpu_device_mock { volatile uint8_t *bar2_virt; };

#define WIDTH 128U
#define HEIGHT 80U
#define PIXELS (WIDTH * HEIGHT)
static uint32_t framebuffer[PIXELS];
static uint32_t surfaces[2][PIXELS];
static struct gpu_device_mock gpu_device = {
    (volatile uint8_t *)surfaces
};
static struct i915_gpu_draw_area draw_area = {WIDTH, HEIGHT, WIDTH * 4U};
static uint32_t gpu_surface_offsets[2] = {0U, PIXELS * 4U};
static uint32_t gpu_front_buffer;
static struct { uint32_t x0, y0, x1, y1; } pending[2];
static int gpu_dirty_since_present;
static struct { uint32_t x, y, width, height; int active; } clip;
static void *gpu_scanout_access_owner;
static uint64_t gpu_lib_backend_ticks[2][22U];
static uint32_t gpu_lib_backend_samples[2][22U], gpu_lib_auto_updates;
static uint32_t auto_cpu_count, auto_gpu_count;

static int i915_gpu_drv_lock(void) { return 0; }
static void i915_gpu_drv_unlock(void) {}
static void i915_gpu_drv_get_draw_area(struct i915_gpu_draw_area *area) {
    *area = draw_area;
}
static uint32_t *i915_gpu_drv_framebuffer(void) { return framebuffer; }
static void cst_puts(const char *text) { assert(text != NULL); }
static void cst_putu64(uint64_t value) { (void)value; }
static void cst_puthex(uint32_t value, uint32_t digits) {
    (void)value; (void)digits;
}
static void gpu_test_lib_log_result(const char *name, int result) {
    assert(name != NULL); (void)result;
}
static void add_dirty(uint32_t x, uint32_t y, uint32_t width,
    uint32_t height) {
    uint32_t x1 = (x + width + 15U) & ~15U;
    uint32_t y1 = (y + height + 15U) & ~15U, index;
    x &= ~15U;
    y &= ~15U;
    if (x1 > WIDTH) x1 = WIDTH;
    if (y1 > HEIGHT) y1 = HEIGHT;
    for (index = 0U; index < 2U; index++) {
        if (pending[index].x0 >= pending[index].x1 ||
            pending[index].y0 >= pending[index].y1) {
            pending[index].x0 = x; pending[index].y0 = y;
            pending[index].x1 = x1; pending[index].y1 = y1;
        } else {
            if (x < pending[index].x0) pending[index].x0 = x;
            if (y < pending[index].y0) pending[index].y0 = y;
            if (x1 > pending[index].x1) pending[index].x1 = x1;
            if (y1 > pending[index].y1) pending[index].y1 = y1;
        }
    }
    gpu_dirty_since_present = 1;
}
static int i915_gpu_drv_mark_dirty(uint32_t x, uint32_t y, uint32_t width,
    uint32_t height) {
    add_dirty(x, y, width, height);
    return 0;
}
static int i915_gpu_drv_get_dirty_rect(struct i915_gpu_dirty_rect *rect) {
    uint32_t back = gpu_front_buffer ^ 1U;
    if (!gpu_dirty_since_present ||
        pending[back].x0 >= pending[back].x1 ||
        pending[back].y0 >= pending[back].y1) {
        *rect = (struct i915_gpu_dirty_rect){0U, 0U, 0U, 0U};
    } else {
        *rect = (struct i915_gpu_dirty_rect){
            pending[back].x0, pending[back].y0,
            pending[back].x1 - pending[back].x0,
            pending[back].y1 - pending[back].y0
        };
    }
    return 0;
}
static int gpu_lib_get_dirty_pixel_count(uint64_t *pixels) {
    struct i915_gpu_dirty_rect rect;
    int result = i915_gpu_drv_get_dirty_rect(&rect);
    if (result != 0)
        return result;
    *pixels = (uint64_t)rect.width * rect.height;
    return I915_GPU_LIB_OK;
}

static void gpu_lib_reset_backend_measurements(void) {
    memset(gpu_lib_backend_ticks, 0, sizeof(gpu_lib_backend_ticks));
    memset(gpu_lib_backend_samples, 0, sizeof(gpu_lib_backend_samples));
    gpu_lib_auto_updates = 0U;
}

static uint32_t gpu_lib_auto_bucket(uint64_t pixels) {
    uint32_t bucket = 0U;
    while (pixels > 1U && bucket < 21U) {
        pixels >>= 1;
        bucket++;
    }
    return bucket;
}

static enum i915_gpu_lib_render_backend gpu_lib_select_auto_backend(
    uint64_t pixels) {
    uint32_t bucket = gpu_lib_auto_bucket(pixels);
    uint32_t cpu_samples = gpu_lib_backend_samples[0][bucket];
    uint32_t gpu_samples = gpu_lib_backend_samples[1][bucket];
    gpu_lib_auto_updates++;
    if (cpu_samples < 2U || gpu_samples < 2U)
        return cpu_samples <= gpu_samples ?
            I915_GPU_LIB_BACKEND_CPU : I915_GPU_LIB_BACKEND_GPU;
    if ((gpu_lib_auto_updates & 15U) == 0U)
        return gpu_lib_backend_ticks[0][bucket] <=
            gpu_lib_backend_ticks[1][bucket] ?
            I915_GPU_LIB_BACKEND_GPU : I915_GPU_LIB_BACKEND_CPU;
    return gpu_lib_backend_ticks[0][bucket] <=
        gpu_lib_backend_ticks[1][bucket] ?
        I915_GPU_LIB_BACKEND_CPU : I915_GPU_LIB_BACKEND_GPU;
}

static int i915_gpu_lib_fill_rect(int32_t x, int32_t y, uint32_t width,
    uint32_t height, i915_gpu_color_t color) {
    uint32_t x0 = x < 0 ? 0U : (uint32_t)x;
    uint32_t y0 = y < 0 ? 0U : (uint32_t)y;
    uint32_t x1 = x < 0 ? 0U : (uint32_t)x + width;
    uint32_t y1 = y < 0 ? 0U : (uint32_t)y + height;
    uint32_t row, column;
    if (clip.active) {
        if (x0 < clip.x) x0 = clip.x;
        if (y0 < clip.y) y0 = clip.y;
        if (x1 > clip.x + clip.width) x1 = clip.x + clip.width;
        if (y1 > clip.y + clip.height) y1 = clip.y + clip.height;
    }
    if (x1 > WIDTH) x1 = WIDTH;
    if (y1 > HEIGHT) y1 = HEIGHT;
    if (x1 > x0 && y1 > y0)
        add_dirty(x0, y0, x1 - x0, y1 - y0);
    for (row = y0; row < y1; row++)
        for (column = x0; column < x1; column++)
            framebuffer[row * WIDTH + column] = color;
    return I915_GPU_LIB_OK;
}

static void present_dirty(void) {
    uint32_t back = gpu_front_buffer ^ 1U;
    uint32_t y, x;
    if (pending[back].x0 < pending[back].x1 &&
        pending[back].y0 < pending[back].y1) {
        for (y = pending[back].y0; y < pending[back].y1; y++)
            for (x = pending[back].x0; x < pending[back].x1; x++)
                surfaces[back][y * WIDTH + x] = framebuffer[y * WIDTH + x];
    }
    pending[back].x1 = 0U;
    gpu_front_buffer = back;
    gpu_dirty_since_present = 0;
}

static int i915_gpu_lib_update_backend(enum i915_gpu_lib_render_backend backend) {
    uint64_t dirty_pixels = 0U;
    uint32_t bucket;
    uint32_t index = backend == I915_GPU_LIB_BACKEND_GPU ? 1U : 0U;
    uint64_t ticks = index == 0U ? 8U : 1U;
    if (backend != I915_GPU_LIB_BACKEND_CPU &&
        backend != I915_GPU_LIB_BACKEND_GPU)
        return I915_GPU_LIB_ERR_PARAM;
    if (gpu_lib_get_dirty_pixel_count(&dirty_pixels) != I915_GPU_LIB_OK)
        return I915_GPU_LIB_ERR_DEVICE;
    bucket = gpu_lib_auto_bucket(dirty_pixels);
    present_dirty();
    if (gpu_lib_backend_samples[index][bucket] == 0U) {
        gpu_lib_backend_ticks[index][bucket] = ticks;
    } else {
        gpu_lib_backend_ticks[index][bucket] =
            gpu_lib_backend_ticks[index][bucket] -
            gpu_lib_backend_ticks[index][bucket] / 4U + ticks / 4U;
    }
    gpu_lib_backend_samples[index][bucket]++;
    return I915_GPU_LIB_OK;
}

static int i915_gpu_lib_update(void) {
    uint64_t dirty_pixels = 0U;
    enum i915_gpu_lib_render_backend selected;
    if (gpu_lib_get_dirty_pixel_count(&dirty_pixels) != I915_GPU_LIB_OK)
        return I915_GPU_LIB_ERR_DEVICE;
    selected = gpu_lib_select_auto_backend(dirty_pixels);
    if (selected == I915_GPU_LIB_BACKEND_CPU) {
        auto_cpu_count++;
        return i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_CPU);
    }
    auto_gpu_count++;
    return i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_GPU);
}

static int i915_gpu_lib_clear(i915_gpu_color_t color) {
    return i915_gpu_lib_fill_rect(0, 0, WIDTH, HEIGHT, color);
}
static int i915_gpu_lib_fill_rect_gpu(int32_t x, int32_t y, uint32_t width,
    uint32_t height, i915_gpu_color_t color) {
    if (width == 0U || height == 0U)
        return I915_GPU_LIB_ERR_PARAM;
    if (i915_gpu_lib_fill_rect(x, y, width, height, color) != I915_GPU_LIB_OK)
        return I915_GPU_LIB_ERR_DEVICE;
    present_dirty();
    return I915_GPU_LIB_OK;
}
static int i915_gpu_lib_set_clip(int32_t x, int32_t y, uint32_t width,
    uint32_t height) {
    clip.x = (uint32_t)x; clip.y = (uint32_t)y;
    clip.width = width; clip.height = height; clip.active = 1;
    return I915_GPU_LIB_OK;
}
static void i915_gpu_lib_reset_clip(void) { clip.active = 0; }
'''
        cases = r'''
int main(void) {
    assert(gpu_test_library_gpu_dirty_offset() == I915_GPU_LIB_OK);
    assert(gpu_test_library_auto_backend() == I915_GPU_LIB_OK);
    assert(auto_cpu_count >= 2U && auto_gpu_count >= 2U);
    assert(gpu_test_library_gpu_fill() == I915_GPU_LIB_OK);
    assert(clip.active == 0 && gpu_scanout_access_owner == NULL);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-gpu-runtime-checks-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness + checks + cases)
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 str(cfile), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
