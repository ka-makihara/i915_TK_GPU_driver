import pathlib
import subprocess
import tempfile
import unittest

from test_i915_rcs_execution import extract_function


ROOT = pathlib.Path(__file__).resolve().parent


class ObjModelTest(unittest.TestCase):
    def test_decimal_parser_rejects_unsigned_accumulator_overflow(self):
        source = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#define I915_GPU_OBJ_UV_TEXTURE_TEST 1
#define I915_GPU_OBJ_MTL_ATLAS_TEST 1
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_VERTICES 16371U
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_INDICES 16371U
struct i915_tkernel_3d_texture_mesh_vertex {
    uint32_t x_q16_16, y_q16_16, z_q16_16;
    int32_t u_q16_16, v_q16_16;
};
#include "acrn_gpu_obj_model.inc"
static struct cst_obj_model model;
static int decimal(const char *text, int32_t *value) {
    struct cst_obj_token token = {
        (const unsigned char *)text, __builtin_strlen(text)
    };
    return cst_obj_decimal(&token, value);
}
int main(void) {
    int32_t value = 123;
    uint32_t line;
    const char *mtl = "newmtl solid\nKd 1 1 1\n";
    const char *obj = "mtllib etkernel-model.mtl\n"
        "v 0 0 0\nv 1 0 0\nv 0 1 0\nusemtl solid\nf 1 2 3\n";
    const char *overflow_mtl = "newmtl solid\nKd 4294967296 1 1\n";
    const char *overflow_obj = "mtllib etkernel-model.mtl\n"
        "v 4294967296 0 0\nv 1 0 0\nv 0 1 0\n"
        "usemtl solid\nf 1 2 3\n";
    const char *overflow_uv = "mtllib etkernel-model.mtl\n"
        "v 0 0 0\nv 1 0 0\nv 0 1 0\n"
        "vt 4294967296 0\nvt 1 0\nvt 0 1\n"
        "usemtl solid\nf 1/1 2/2 3/3\n";
    assert(cst_obj_mtl_parse((const unsigned char *)overflow_mtl,
        strlen(overflow_mtl), &model, &line) != 0);
    assert(cst_obj_mtl_parse((const unsigned char *)mtl, strlen(mtl),
        &model, &line) == 0);
    assert(cst_obj_parse((const unsigned char *)overflow_obj,
        strlen(overflow_obj), &model, &line) != 0);
    assert(cst_obj_parse((const unsigned char *)overflow_uv,
        strlen(overflow_uv), &model, &line) != 0);
    assert(cst_obj_parse((const unsigned char *)obj, strlen(obj),
        &model, &line) == 0);
    assert(cst_obj_project(&model) == 0);
    assert(decimal("1000.000000", &value) == 0 && value == 1000000000);
    assert(decimal("-1000", &value) == 0 && value == -1000000000);
    assert(decimal("4294967296", &value) != 0);
    assert(decimal("4294967297", &value) != 0);
    assert(decimal("4294968296", &value) != 0);
    assert(decimal("18446744073709551616", &value) != 0);
    assert(decimal("1000.000001", &value) != 0);
    assert(decimal("+", &value) != 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(
                ["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_mtl_atlas_end_to_end_and_failures(self):
        device = (ROOT / "acrn_device_test.c").read_text()
        source = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#define I915_GPU_OBJ_UV_TEXTURE_TEST 1
#define I915_GPU_OBJ_MTL_ATLAS_TEST 1
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_VERTICES 16371U
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_INDICES 16371U
#define I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_WIDTH 64U
#define I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_HEIGHT 64U
#define CST_APP_TEXTURE_PPM_MAX_BYTES 16384U
#define CST_RPC_O_RDONLY 0
struct i915_tkernel_3d_texture_mesh_vertex {
    uint32_t x_q16_16, y_q16_16, z_q16_16;
    int32_t u_q16_16, v_q16_16;
};
struct i915_tkernel_3d_texture_image_input {
    uint32_t width, height, pixels[4096];
    int32_t uv_q16_16[3][2];
};
#include "acrn_gpu_obj_model.inc"
static struct i915_tkernel_3d_texture_image_input acrn_gpu_app_texture_image;
static const char obj[] = "mtllib etkernel-model.mtl\n"
    "v 0 0 0\nv 2 0 0\nv 0 2 0\nvt 0 0\nvt 1 0\nvt 0 1\n"
    "usemtl a\nf 1/1 2/2 3/3\nusemtl solid\nf 1 2 3\n"
    "usemtl b\nf 1/1 2/2 3/3\nusemtl same\nf 1/1 2/2 3/3\n";
static const char mtl[] = "newmtl a\nKd 1 1 1\nmap_Kd etkernel-texture-a.ppm\n"
    "newmtl solid\nKd 1 0 .5\n"
    "newmtl b\nKd 1 1 1\nmap_Kd etkernel-texture-b.ppm\n"
    "newmtl same\nKd 1 1 1\nmap_Kd etkernel-texture-a.ppm\n";
static unsigned char ppm[16384];
static const unsigned char *active;
static unsigned length, offset, calls, opens_a, opens_b, fail_open, fail_read, fail_close, width_a = 2, height_a = 2;
static int cst_driver_ready = 1;
static void cst_start_virtio_net_driver(void) {}
static void cst_puts(const char *text) { (void)text; }
static void cst_putu64(uint64_t value) { (void)value; }
static int acn_open(const char *path, int flags) {
    unsigned w, h, i;
    assert(flags == CST_RPC_O_RDONLY);
    if (!strcmp(path, "/home/etkernel-model.obj")) {
        active = (const unsigned char *)obj; length = sizeof(obj) - 1U;
    } else if (!strcmp(path, "/home/etkernel-model.mtl")) {
        active = (const unsigned char *)mtl; length = sizeof(mtl) - 1U;
    } else {
        if (!strcmp(path, "/home/etkernel-texture-a.ppm")) {
            opens_a++; w = width_a; h = height_a;
        } else {
            assert(!strcmp(path, "/home/etkernel-texture-b.ppm"));
            opens_b++; w = 3; h = 2;
            if (fail_open) return -2;
        }
        length = (unsigned)sprintf((char *)ppm, "P6\n%u %u\n255\n", w, h);
        for (i = 0; i < w*h; i++) {
            ppm[length++] = (unsigned char)(i + 1U);
            ppm[length++] = (unsigned char)w;
            ppm[length++] = (unsigned char)h;
        }
        active = ppm;
    }
    offset = 0U; return 3;
}
static int acn_read(int fd, void *target, unsigned int amount) {
    unsigned n = length - offset;
    assert(fd == 3 && amount <= 1024U);
    if (fail_read && active == ppm && opens_b) return -3;
    if (n > amount) n = amount;
    memcpy(target, active + offset, n); offset += n; return (int)n;
}
static int acn_close(int fd) {
    assert(fd == 3);
    return fail_close && active == ppm && opens_b ? -4 : 0;
}
static int acrn_gpu_direct_test_texture_mesh_main(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *v, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count) {
    assert(image->width == 64U && image->height == 64U);
    assert(image->pixels[0] == 0xff010202U && image->pixels[1] == 0xff020202U);
    assert(image->pixels[2] == image->pixels[1]);
    assert(image->pixels[64] == 0xff030202U && image->pixels[128] == image->pixels[64]);
    assert(image->pixels[130] == image->pixels[65]);
    assert(image->pixels[3] == 0xffff0080U && image->pixels[4] == 0xff010302U);
    assert(image->pixels[7] == image->pixels[6] && image->pixels[128+7] == image->pixels[64+6]);
    assert(vertex_count == 12U && index_count == 12U && indices[11] == 11U);
    assert(v[0].u_q16_16 == 0 && v[0].v_q16_16 == 2048);
    assert(v[1].u_q16_16 == 2048 && v[2].v_q16_16 == 0);
    assert(v[3].u_q16_16 == 3584 && v[3].v_q16_16 == 512);
    assert(v[6].u_q16_16 == 4096 && v[7].u_q16_16 == 7168);
    assert(v[9].u_q16_16 == v[0].u_q16_16 && v[10].u_q16_16 == v[1].u_q16_16);
    calls++; return 0;
}
''' + "\n".join(extract_function(device, name) for name in (
            "static int acrn_gpu_app_texture_ppm_space(",
            "static int acrn_gpu_app_texture_ppm_next_token(",
            "static int acrn_gpu_app_texture_ppm_uint(",
            "static int acrn_gpu_app_texture_image_parse_ppm(",
            "static int acrn_gpu_app_texture_image_load_ppm(",
            "static int acrn_gpu_app_obj_load_mtl(",
            "static int acrn_gpu_app_obj_build_atlas(",
            "static int acrn_gpu_app_obj_load_and_draw(")) + r'''
int main(void) {
    static struct cst_obj_model model;
    uint32_t line;
    const char *bad[] = {
        "newmtl a\nKd .999999 1 1\nmap_Kd etkernel-texture-a.ppm\n",
        "newmtl a\nKd 1 1 1\nmap_Kd etkernel-texture-../a.ppm\n",
        "newmtl a\nKd 1 1 1\nmap_Kd etkernel-texture-.ppm\n",
        "newmtl a\nKd 1 1 1\nmap_Kd etkernel-texture-a.ppm extra\n"
    };
    unsigned i;
    for (i = 0; i < sizeof(bad)/sizeof(bad[0]); i++)
        assert(cst_obj_mtl_parse((const unsigned char *)bad[i], strlen(bad[i]), &model, &line) != 0);
    assert(cst_obj_mtl_parse((const unsigned char *)mtl, strlen(mtl), &model, &line) == 0);
    assert(cst_obj_parse((const unsigned char *)"mtllib etkernel-model.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\nusemtl a\nf 1 2 3\n",
        strlen("mtllib etkernel-model.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\nusemtl a\nf 1 2 3\n"), &model, &line) != 0);
    fail_open = 1; assert(acrn_gpu_app_obj_load_and_draw() != 0 && calls == 0);
    fail_open = 0; opens_a = opens_b = 0; fail_read = 1;
    assert(acrn_gpu_app_obj_load_and_draw() != 0 && calls == 0);
    fail_read = 0; opens_a = opens_b = 0; fail_close = 1;
    assert(acrn_gpu_app_obj_load_and_draw() != 0 && calls == 0);
    fail_close = 0; opens_a = opens_b = 0; width_a = 64;
    assert(acrn_gpu_app_obj_load_and_draw() != 0 && calls == 0);
    width_a = height_a = 63; opens_a = opens_b = 0;
    assert(acrn_gpu_app_obj_load_and_draw() != 0 && calls == 0);
    {
        const char *one = "newmtl a\nKd 1 1 1\nmap_Kd etkernel-texture-a.ppm\n"
            "newmtl copy\nKd 1 1 1\nmap_Kd etkernel-texture-a.ppm\n";
        assert(cst_obj_mtl_parse((const unsigned char *)one, strlen(one), &model, &line) == 0);
        opens_a = opens_b = 0;
        assert(acrn_gpu_app_obj_build_atlas(&model, &acrn_gpu_app_texture_image) == 0);
        assert(opens_a == 1 && model.materials[1].atlas_x == model.materials[0].atlas_x);
        assert(acrn_gpu_app_texture_image.pixels[4095] ==
               acrn_gpu_app_texture_image.pixels[62U * 64U + 62U]);
    }
    width_a = 63; height_a = 2; opens_a = opens_b = 0;
    assert(cst_obj_mtl_parse((const unsigned char *)mtl, strlen(mtl), &model, &line) == 0);
    assert(acrn_gpu_app_obj_build_atlas(&model, &acrn_gpu_app_texture_image) == 0);
    assert(model.materials[1].atlas_x == 0 && model.materials[1].atlas_y == 3);
    assert(model.materials[2].atlas_x == 1 && model.materials[2].atlas_y == 3);
    width_a = height_a = 2; opens_a = opens_b = 0;
    assert(acrn_gpu_app_obj_load_and_draw() == 0 && calls == 1);
    assert(opens_a == 1 && opens_b == 1);
    assert(cst_obj_mtl_parse((const unsigned char *)mtl, strlen(mtl), &model, &line) == 0);
    assert(cst_obj_parse((const unsigned char *)obj, strlen(obj), &model, &line) == 0);
    {
        static const uint32_t sizes[] = {1U, 2U, 3U, 7U, 31U, 63U};
        uint32_t k, u;
        model.materials[2].texture_width = model.materials[2].texture_height = 3U;
        model.materials[3].texture_width = model.materials[3].texture_height = 2U;
        for (k = 0U; k < sizeof(sizes)/sizeof(sizes[0]); k++) {
            uint32_t size = sizes[k], origin = 63U - size;
            model.materials[0].atlas_x = model.materials[0].atlas_y = origin;
            model.materials[0].texture_width = model.materials[0].texture_height = size;
            for (u = 0U; u <= 65536U; u++) {
                uint32_t sample, expected = (u * size) / 65536U;
                model.texcoords[0][0] = model.texcoords[0][1] = (int32_t)u;
                assert(cst_obj_project(&model) == 0);
                sample = (uint32_t)model.vertices[0].u_q16_16 * 64U / 65536U;
                assert(sample == origin + expected);
                assert(model.vertices[0].v_q16_16 == model.vertices[0].u_q16_16);
                assert(sample <= origin + size);
            }
        }
    }
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(
                ["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_mtl_texture_materials_and_rejections(self):
        source = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#define I915_GPU_OBJ_UV_TEXTURE_TEST 1
#define I915_GPU_OBJ_MTL_TEXTURE_TEST 1
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_VERTICES 16371U
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_INDICES 16371U
struct i915_tkernel_3d_texture_mesh_vertex {
    uint32_t x_q16_16, y_q16_16, z_q16_16;
    int32_t u_q16_16, v_q16_16;
};
#include "acrn_gpu_obj_model.inc"
static struct cst_obj_model model;
static int mtl(const char *s, uint32_t *line) {
    return cst_obj_mtl_parse((const unsigned char *)s, strlen(s), &model, line);
}
static int obj(const char *s, uint32_t *line) {
    return cst_obj_parse((const unsigned char *)s, strlen(s), &model, line);
}
int main(void) {
    uint32_t line;
    const char *valid = "newmtl a\nKd 1 1 1\nmap_Kd etkernel-texture-input.ppm\n"
                        "newmtl b\nmap_Kd etkernel-texture-input.ppm\nKd 1.0 1 1\n";
    const char *mesh = "mtllib etkernel-model.mtl\nv 0 0 0\nv 2 0 0\nv 2 2 0\nv 0 2 0\n"
                       "vt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n"
                       "usemtl a\nf 1/1 2/2 3/3\nusemtl b\nf 1/1 3/3 4/4\n";
    assert(mtl(valid, &line) == 0 && model.material_count == 2U);
    assert(obj(mesh, &line) == 0 && cst_obj_project(&model) == 0 &&
           model.index_count == 6U && model.skipped_triangles == 0U);
    assert(model.vertices[0].u_q16_16 == 0 && model.vertices[0].v_q16_16 == 65536);
    assert(model.vertices[2].u_q16_16 == 65536 && model.vertices[2].v_q16_16 == 0);
    assert(model.vertices[5].u_q16_16 == 0 && model.vertices[5].v_q16_16 == 0);
    assert(obj("mtllib etkernel-model.mtl\nusemtl missing\n", &line) != 0 && line == 2U);
    assert(obj("mtllib etkernel-model.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\n"
               "usemtl a\nf 1 2 3\n", &line) != 0);
    assert(mtl("newmtl a\nKd 1 1 1\n", &line) != 0);
    assert(mtl("newmtl a\nmap_Kd etkernel-texture-input.ppm\n", &line) != 0);
    assert(mtl("newmtl a\nKd .999999 1 1\nmap_Kd etkernel-texture-input.ppm\n", &line) != 0);
    assert(mtl("newmtl a\nKd 1 1 1\nmap_Kd ../etkernel-texture-input.ppm\n", &line) != 0);
    assert(mtl("newmtl a\nKd 1 1 1\nmap_Kd other.ppm\n", &line) != 0);
    assert(mtl("newmtl a\nKd 1 1 1\nmap_Kd -s 1 1 1 etkernel-texture-input.ppm\n", &line) != 0);
    assert(mtl("newmtl a\nKd 1 1 1\nmap_Kd etkernel-texture-input.ppm\n"
               "map_Kd etkernel-texture-input.ppm\n", &line) != 0);
    assert(mtl("newmtl a\nKd 1 1 1\nnewmtl b\nKd 1 1 1\n"
               "map_Kd etkernel-texture-input.ppm\n", &line) != 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(
                ["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_mtl_texture_loader_stops_before_gpu(self):
        device = (ROOT / "acrn_device_test.c").read_text()
        source = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#define I915_GPU_OBJ_UV_TEXTURE_TEST 1
#define I915_GPU_OBJ_MTL_TEXTURE_TEST 1
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_VERTICES 16371U
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_INDICES 16371U
#define CST_RPC_O_RDONLY 0
struct i915_tkernel_3d_texture_mesh_vertex {
    uint32_t x_q16_16, y_q16_16, z_q16_16;
    int32_t u_q16_16, v_q16_16;
};
struct i915_tkernel_3d_texture_image_input {
    uint32_t width, height, pixels[4096];
};
#include "acrn_gpu_obj_model.inc"
static struct i915_tkernel_3d_texture_image_input acrn_gpu_app_texture_image;
static const char obj_data[] = "mtllib etkernel-model.mtl\n"
    "v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 0 1\n"
    "usemtl a\nf 1/1 2/2 3/3\n";
static const char good_mtl[] = "newmtl a\nKd 1 1 1\nmap_Kd etkernel-texture-input.ppm\n";
static const char bad_mtl[] = "newmtl a\nKd 1 1 1\nmap_Kd other.ppm\n";
static const char *active_data;
static unsigned offset, calls, fail_open, fail_read, fail_close, invalid_mtl, fail_texture;
static int cst_driver_ready = 1;
static void cst_start_virtio_net_driver(void) {}
static void cst_puts(const char *text) { (void)text; }
static void cst_putu64(uint64_t value) { (void)value; }
static int acn_open(const char *path, int flags) {
    assert(flags == CST_RPC_O_RDONLY);
    if (!strcmp(path, "/home/etkernel-model.mtl")) {
        if (fail_open) return -2;
        active_data = invalid_mtl ? bad_mtl : good_mtl;
    } else {
        assert(!strcmp(path, "/home/etkernel-model.obj"));
        active_data = obj_data;
    }
    offset = 0U; return 3;
}
static int acn_read(int fd, void *target, unsigned int amount) {
    unsigned n = (unsigned)strlen(active_data) - offset;
    assert(fd == 3 && amount <= 1024U);
    if (fail_read && active_data == good_mtl) return -3;
    if (n > amount) n = amount;
    memcpy(target, active_data + offset, n); offset += n; return (int)n;
}
static int acn_close(int fd) {
    assert(fd == 3); return fail_close && active_data == good_mtl ? -4 : 0;
}
static int acrn_gpu_app_texture_image_load_ppm(struct i915_tkernel_3d_texture_image_input *image) {
    if (fail_texture) return -5;
    image->width = image->height = 2U;
    return 0;
}
static int acrn_gpu_direct_test_texture_mesh_main(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *vertices, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count) {
    assert(image->width == 2U && image->height == 2U &&
        vertices && indices && vertex_count == 3U && index_count == 3U);
    calls++; return 0;
}
''' + extract_function(device, "static int acrn_gpu_app_obj_load_mtl(") + \
            extract_function(device, "static int acrn_gpu_app_obj_load_and_draw(") + r'''
int main(void) {
    fail_open = 1U; assert(acrn_gpu_app_obj_load_and_draw() != 0 && calls == 0U);
    fail_open = 0U; fail_read = 1U; assert(acrn_gpu_app_obj_load_and_draw() != 0 && calls == 0U);
    fail_read = 0U; fail_close = 1U; assert(acrn_gpu_app_obj_load_and_draw() != 0 && calls == 0U);
    fail_close = 0U; invalid_mtl = 1U; assert(acrn_gpu_app_obj_load_and_draw() != 0 && calls == 0U);
    invalid_mtl = 0U; fail_texture = 1U; assert(acrn_gpu_app_obj_load_and_draw() != 0 && calls == 0U);
    fail_texture = 0U; assert(acrn_gpu_app_obj_load_and_draw() == 0 && calls == 1U);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(
                ["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_mtl_loader_blocks_gpu_on_file_errors(self):
        device = (ROOT / "acrn_device_test.c").read_text()
        source = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#define I915_GPU_OBJ_MTL_COLOR_TEST 1
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_VERTICES 16371U
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_INDICES 16371U
#define CST_RPC_O_RDONLY 0
struct i915_tkernel_3d_texture_mesh_vertex {
    uint32_t x_q16_16, y_q16_16, z_q16_16;
    int32_t u_q16_16, v_q16_16;
};
struct i915_tkernel_3d_texture_image_input {
    uint32_t width, height, pixels[4096];
};
#include "acrn_gpu_obj_model.inc"
static struct i915_tkernel_3d_texture_image_input acrn_gpu_app_texture_image;
static const char obj_data[] = "mtllib etkernel-model.mtl\n"
    "v 0 0 0\nv 1 0 0\nv 0 1 0\nusemtl red\nf 1 2 3\n";
static const char good_mtl[] = "newmtl red\nKd 1 0 0\n";
static const char bad_mtl[] = "newmtl red\nmap_Kd unsupported.ppm\n";
static const char *active_data;
static unsigned offset, calls, fail_open, fail_read, fail_close, invalid_mtl;
static int cst_driver_ready = 1;
static void cst_start_virtio_net_driver(void) {}
static void cst_puts(const char *text) { (void)text; }
static void cst_putu64(uint64_t value) { (void)value; }
static int acn_open(const char *path, int flags) {
    assert(flags == CST_RPC_O_RDONLY);
    if (!strcmp(path, "/home/etkernel-model.mtl")) {
        if (fail_open) return -2;
        active_data = invalid_mtl ? bad_mtl : good_mtl;
    } else {
        assert(!strcmp(path, "/home/etkernel-model.obj"));
        active_data = obj_data;
    }
    offset = 0U; return 3;
}
static int acn_read(int fd, void *target, unsigned int amount) {
    unsigned n = (unsigned)strlen(active_data) - offset;
    assert(fd == 3 && amount <= 1024U);
    if (fail_read && active_data == good_mtl) return -3;
    if (n > amount) n = amount;
    memcpy(target, active_data + offset, n); offset += n; return (int)n;
}
static int acn_close(int fd) {
    assert(fd == 3); return fail_close && active_data == good_mtl ? -4 : 0;
}
static int acrn_gpu_direct_test_texture_mesh_main(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *vertices, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count) {
    assert(image->width == 64U && image->height == 1U &&
        image->pixels[0] == 0xffff0000U && vertices[0].u_q16_16 == 512 &&
        indices && vertex_count == 3U && index_count == 3U);
    calls++; return 0;
}
''' + extract_function(device, "static int acrn_gpu_app_obj_load_mtl(") + \
            extract_function(device, "static int acrn_gpu_app_obj_load_and_draw(") + r'''
int main(void) {
    fail_open = 1U; assert(acrn_gpu_app_obj_load_and_draw() != 0 && calls == 0U);
    fail_open = 0U; fail_read = 1U; assert(acrn_gpu_app_obj_load_and_draw() != 0 && calls == 0U);
    fail_read = 0U; fail_close = 1U; assert(acrn_gpu_app_obj_load_and_draw() != 0 && calls == 0U);
    fail_close = 0U; invalid_mtl = 1U; assert(acrn_gpu_app_obj_load_and_draw() != 0 && calls == 0U);
    invalid_mtl = 0U; assert(acrn_gpu_app_obj_load_and_draw() == 0 && calls == 1U);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(
                ["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_mtl_color_faces_and_rejections(self):
        source = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#define I915_GPU_OBJ_MTL_COLOR_TEST 1
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_VERTICES 16371U
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_INDICES 16371U
struct i915_tkernel_3d_texture_mesh_vertex {
    uint32_t x_q16_16, y_q16_16, z_q16_16;
    int32_t u_q16_16, v_q16_16;
};
#include "acrn_gpu_obj_model.inc"
static struct cst_obj_model model;
static int mtl(const char *s, uint32_t *line) {
    return cst_obj_mtl_parse((const unsigned char *)s, strlen(s), &model, line);
}
static int obj(const char *s, uint32_t *line) {
    return cst_obj_parse((const unsigned char *)s, strlen(s), &model, line);
}
int main(void) {
    uint32_t line, i;
    char library[4096];
    size_t used = 0U;
    const char *valid = "newmtl red\nKd 1 .125 .125\nnewmtl blue\nKd .125 .25 1\n";
    const char *mesh = "mtllib etkernel-model.mtl\nv 0 0 0\nv 2 0 0\nv 2 2 0\nv 0 2 0\n"
                       "usemtl red\nf 1 2 3\nusemtl blue\nf 1 3 4\n";
    assert(mtl(valid, &line) == 0 && model.material_count == 2U);
    assert(model.materials[0].color == 0xffff2020U && model.materials[1].color == 0xff2040ffU);
    assert(obj(mesh, &line) == 0 && cst_obj_project(&model) == 0 && model.index_count == 6U);
    assert(model.vertices[0].u_q16_16 == 512 && model.vertices[2].u_q16_16 == 512);
    assert(model.vertices[3].u_q16_16 == 1536 && model.vertices[5].u_q16_16 == 1536);
    assert(model.vertices[0].v_q16_16 == 32768 && model.vertices[5].v_q16_16 == 32768);
    assert(obj("mtllib etkernel-model.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", &line) != 0);
    assert(obj("mtllib etkernel-model.mtl\nusemtl missing\n", &line) != 0 && line == 2U);
    assert(obj("mtllib ../etkernel-model.mtl\n", &line) != 0 && line == 1U);
    assert(obj("usemtl red\n", &line) != 0 && line == 1U);
    assert(mtl("newmtl x\nKd 1 0 0\nnewmtl x\nKd 0 0 1\n", &line) != 0 && line == 3U);
    assert(mtl("newmtl x\nKd 1.01 0 0\n", &line) != 0 && line == 2U);
    assert(mtl("newmtl x\nKd 1 0 0\nmap_Kd image.ppm\n", &line) != 0 && line == 3U);
    assert(mtl("newmtl x\nnewmtl y\nKd 1 1 1\n", &line) != 0 && line == 2U);
    assert(mtl("Kd 1 1 1\n", &line) != 0 && line == 1U);
    for (i = 0U; i < 64U; i++)
        used += (size_t)snprintf(library + used, sizeof(library) - used,
                                 "newmtl m%u\nKd 1 1 1\n", i);
    assert(mtl(library, &line) == 0 && model.material_count == 64U);
    assert(obj("mtllib etkernel-model.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\n"
               "usemtl m63\nf 1 2 3\n", &line) == 0 && cst_obj_project(&model) == 0);
    assert(model.vertices[0].u_q16_16 == 65024);
    strcat(library, "newmtl overflow\nKd 1 1 1\n");
    assert(mtl(library, &line) != 0 && model.material_count == 0U);
    assert(cst_obj_mtl_parse((const unsigned char *)library,
                             CST_OBJ_MTL_MAX_BYTES + 1U, &model, &line) != 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(
                ["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_obj_profile_config_validation(self):
        config = ROOT / "i915_amp_pde_config.h"
        base = ["cc", "-E", "-x", "c", "-include", str(config)]
        for setting, message in (
            ("I915_GPU_OBJ_VIEW=4", "OBJ view must be"),
            ("I915_GPU_OBJ_VIEW=-1", "OBJ view must be"),
            ("I915_GPU_OBJ_UV_TEXTURE_TEST=2", "OBJ UV texture test must be"),
            ("I915_GPU_OBJ_UV_TEXTURE_TEST=1", "OBJ UV texture test requires"),
            ("I915_GPU_OBJ_MTL_COLOR_TEST=2", "OBJ MTL color test must be"),
            ("I915_GPU_OBJ_MTL_COLOR_TEST=1", "OBJ MTL color test requires"),
            ("I915_GPU_OBJ_MTL_TEXTURE_TEST=2", "OBJ MTL texture test must be"),
            ("I915_GPU_OBJ_MTL_TEXTURE_TEST=1", "OBJ MTL texture test requires"),
            ("I915_GPU_OBJ_MTL_ATLAS_TEST=2", "OBJ MTL atlas test must be"),
            ("I915_GPU_OBJ_MTL_ATLAS_TEST=1", "OBJ MTL atlas test requires"),
        ):
            result = subprocess.run(base + ["-D" + setting, "-"], input="", text=True,
                                    capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(message, result.stderr)
        enabled = base + ["-D" + option + "=1" for option in (
            "I915_GPU_1060_WINDOW", "I915_GPU_DMA16_PROBE", "I915_GPU_TEXTURE_UPPER_PROBE",
            "I915_GPU_DMA32_PROBE", "I915_GPU_WIDE_PPGTT_TEST", "I915_GPU_TEXTURE_1024_TEST",
            "I915_GPU_TEXTURE_DEPTH_TEST", "I915_GPU_TEXTURE_MESH_TEST",
            "I915_GPU_TEXTURE_MESH_INTERPOLATED_DEPTH_TEST", "I915_GPU_TEXTURE_MESH_LARGE_TEST",
            "I915_GPU_OBJ_MODEL_TEST", "I915_GPU_OBJ_MTL_COLOR_TEST")]
        subprocess.run(enabled + ["-"], input="", text=True, check=True,
                       stdout=subprocess.DEVNULL)
        result = subprocess.run(enabled + ["-DI915_GPU_OBJ_UV_TEXTURE_TEST=1", "-"],
                                input="", text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("excludes the UV texture test", result.stderr)
        uv_enabled = [arg for arg in enabled if arg != "-DI915_GPU_OBJ_MTL_COLOR_TEST=1"]
        subprocess.run(uv_enabled + ["-DI915_GPU_OBJ_UV_TEXTURE_TEST=1",
                                     "-DI915_GPU_OBJ_MTL_TEXTURE_TEST=1", "-"],
                       input="", text=True, check=True, stdout=subprocess.DEVNULL)
        subprocess.run(uv_enabled + ["-DI915_GPU_OBJ_UV_TEXTURE_TEST=1",
                                     "-DI915_GPU_OBJ_MTL_ATLAS_TEST=1", "-"],
                       input="", text=True, check=True, stdout=subprocess.DEVNULL)
        result = subprocess.run(uv_enabled + ["-DI915_GPU_OBJ_UV_TEXTURE_TEST=1",
            "-DI915_GPU_OBJ_MTL_TEXTURE_TEST=1", "-DI915_GPU_OBJ_MTL_ATLAS_TEST=1", "-"],
            input="", text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("OBJ MTL atlas test requires", result.stderr)

    def test_i386_obj_profiles_compile(self):
        source = r'''
typedef __UINT8_TYPE__ uint8_t;
typedef __UINT16_TYPE__ uint16_t;
typedef __UINT32_TYPE__ uint32_t;
typedef __INT32_TYPE__ int32_t;
typedef __INT64_TYPE__ int64_t;
typedef __SIZE_TYPE__ size_t;
#define NULL ((void *)0)
void *memset(void *, int, size_t);
void *memcpy(void *, const void *, size_t);
size_t strlen(const char *);
int memcmp(const void *, const void *, size_t);
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_VERTICES 16371U
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_INDICES 16371U
struct i915_tkernel_3d_texture_mesh_vertex {
    uint32_t x_q16_16, y_q16_16, z_q16_16;
    int32_t u_q16_16, v_q16_16;
};
#include "acrn_gpu_obj_model.inc"
static struct cst_obj_model model;
int check(const unsigned char *data, size_t size) {
    uint32_t line;
#if I915_GPU_OBJ_MTL_COLOR_TEST || I915_GPU_OBJ_MTL_TEXTURE_TEST || I915_GPU_OBJ_MTL_ATLAS_TEST
    if (cst_obj_mtl_parse(data, size, &model, &line)) return -1;
#endif
    return cst_obj_parse(data, size, &model, &line) || cst_obj_project(&model);
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            cfile, obj = path / "test.c", path / "test.o"
            cfile.write_text(source)
            for textured, material, mapped, atlas in ((0, 0, 0, 0), (1, 0, 0, 0),
                    (0, 1, 0, 0), (1, 0, 1, 0), (1, 0, 0, 1)):
                subprocess.run(
                    ["cc", "-m32", "-ffreestanding", "-std=gnu89", "-O2",
                     "-Wall", "-Wextra", "-Werror",
                     f"-DI915_GPU_OBJ_UV_TEXTURE_TEST={textured}",
                     f"-DI915_GPU_OBJ_MTL_COLOR_TEST={material}",
                     f"-DI915_GPU_OBJ_MTL_TEXTURE_TEST={mapped}",
                     f"-DI915_GPU_OBJ_MTL_ATLAS_TEST={atlas}",
                     "-DI915_GPU_OBJ_VIEW=3", "-I", str(ROOT), "-c", str(cfile),
                     "-o", str(obj)], check=True)

    def test_uv_loader_blocks_gpu_on_texture_failure(self):
        device = (ROOT / "acrn_device_test.c").read_text()
        source = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#define I915_GPU_OBJ_UV_TEXTURE_TEST 1
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_VERTICES 16371U
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_INDICES 16371U
#define CST_RPC_O_RDONLY 0
struct i915_tkernel_3d_texture_mesh_vertex {
    uint32_t x_q16_16, y_q16_16, z_q16_16;
    int32_t u_q16_16, v_q16_16;
};
struct i915_tkernel_3d_texture_image_input {
    uint32_t width, height, pixels[4096];
};
#include "acrn_gpu_obj_model.inc"
static struct i915_tkernel_3d_texture_image_input acrn_gpu_app_texture_image;
static const char file[] = "v 0 0 0\nv 1 0 0\nv 0 1 0\n"
                           "vt 0 0\nvt 1 0\nvt 0 1\nf 1/1 2/2 3/3\n";
static unsigned offset, calls, fail_texture;
static int cst_driver_ready = 1;
static void cst_start_virtio_net_driver(void) {}
static void cst_puts(const char *text) { (void)text; }
static void cst_putu64(uint64_t value) { (void)value; }
static int acn_open(const char *path, int flags) {
    assert(!strcmp(path, "/home/etkernel-model.obj") && flags == CST_RPC_O_RDONLY);
    offset = 0U; return 3;
}
static int acn_read(int fd, void *target, unsigned int amount) {
    unsigned n = sizeof(file) - 1U - offset;
    assert(fd == 3 && amount <= 1024U);
    if (n > amount) n = amount;
    memcpy(target, file + offset, n); offset += n; return (int)n;
}
static int acn_close(int fd) { assert(fd == 3); return 0; }
static int acrn_gpu_app_texture_image_load_ppm(struct i915_tkernel_3d_texture_image_input *image) {
    if (fail_texture) return -1;
    image->width = image->height = 2U;
    return 0;
}
static int acrn_gpu_direct_test_texture_mesh_main(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *vertices, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count) {
    assert(image->width == 2U && image->height == 2U &&
        vertices && indices && vertex_count == 3U && index_count == 3U);
    calls++; return 0;
}
''' + extract_function(device, "static int acrn_gpu_app_obj_load_and_draw(") + r'''
int main(void) {
    fail_texture = 1U;
    assert(acrn_gpu_app_obj_load_and_draw() != 0 && calls == 0U);
    fail_texture = 0U;
    assert(acrn_gpu_app_obj_load_and_draw() == 0 && calls == 1U);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(
                ["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_uv_indices_coordinates_and_rejections(self):
        source = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#define I915_GPU_OBJ_UV_TEXTURE_TEST 1
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_VERTICES 16371U
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_INDICES 16371U
struct i915_tkernel_3d_texture_mesh_vertex {
    uint32_t x_q16_16, y_q16_16, z_q16_16;
    int32_t u_q16_16, v_q16_16;
};
#include "acrn_gpu_obj_model.inc"
static struct cst_obj_model model;
static int parse(const char *s, uint32_t *line) {
    return cst_obj_parse((const unsigned char *)s, strlen(s), &model, line);
}
int main(void) {
    uint32_t line;
    const char *prefix = "v 0 0 0\nv 2 0 0\nv 2 2 0\nv 0 2 0\n"
                         "vt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n";
    char input[512];
    strcpy(input, prefix);
    strcat(input, "f -4/-4 -3/-3 -2/-2 -1/-1\n");
    assert(parse(input, &line) == 0 && cst_obj_project(&model) == 0);
    assert(model.index_count == 6U);
    assert(model.vertices[0].u_q16_16 == 0 && model.vertices[0].v_q16_16 == 65536);
    assert(model.vertices[1].u_q16_16 == 65536 && model.vertices[1].v_q16_16 == 65536);
    assert(model.vertices[2].u_q16_16 == 65536 && model.vertices[2].v_q16_16 == 0);
    assert(model.vertices[3].u_q16_16 == 0 && model.vertices[3].v_q16_16 == 65536);
    assert(model.vertices[5].u_q16_16 == 0 && model.vertices[5].v_q16_16 == 0);
    strcpy(input, prefix); strcat(input, "f 1 2 3\n");
    assert(parse(input, &line) != 0 && line == 9U);
    strcpy(input, prefix); strcat(input, "vn 0 0 1\nf 1//1 2//1 3//1\n");
    assert(parse(input, &line) != 0 && line == 10U);
    strcpy(input, prefix); strcat(input, "f 1/5 2/2 3/3\n");
    assert(parse(input, &line) != 0 && line == 9U);
    assert(parse("vt 1.000001 0\n", &line) != 0 && line == 1U);
    assert(parse("vt -0.1 0\n", &line) != 0 && line == 1U);
    assert(parse("vt 0 0 1\n", &line) != 0 && line == 1U);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(
                ["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_generated_grid_fixtures_fit_and_project(self):
        source = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_VERTICES 16371U
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_INDICES 16371U
struct i915_tkernel_3d_texture_mesh_vertex {
    uint32_t x_q16_16, y_q16_16, z_q16_16;
    int32_t u_q16_16, v_q16_16;
};
#include "acrn_gpu_obj_model.inc"
static struct cst_obj_model model;
static unsigned char file[CST_OBJ_MAX_BYTES + 1U];
int main(int argc, char **argv) {
    FILE *f;
    size_t size;
    uint32_t line;
    assert(argc == 3 && (f = fopen(argv[1], "rb")) != NULL);
    size = fread(file, 1, sizeof(file), f);
    assert(!ferror(f) && fclose(f) == 0 && size <= CST_OBJ_MAX_BYTES);
    assert(cst_obj_parse(file, size, &model, &line) == 0);
    assert(model.source_index_count == (uint32_t)atoi(argv[2]) * 3U);
    assert(cst_obj_project(&model) == 0);
    assert(model.skipped_triangles == 0U && model.index_count == model.source_index_count);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(
                ["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            for count in (512, 2048, 5457):
                obj = path / f"grid-{count}.obj"
                subprocess.run(
                    ["python3", str(ROOT / "generate_obj_grid.py"), str(count), str(obj)],
                    check=True)
                subprocess.run([str(binary), str(obj), str(count)], check=True)

    def test_configured_views_keep_geometry_and_change_projection(self):
        source = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_VERTICES 16371U
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_INDICES 16371U
struct i915_tkernel_3d_texture_mesh_vertex {
    uint32_t x_q16_16, y_q16_16, z_q16_16;
    int32_t u_q16_16, v_q16_16;
};
#include "acrn_gpu_obj_model.inc"
static struct cst_obj_model model;
int main(void) {
    static const char obj[] =
        "v 0 0 0\nv 2 0 0\nv 0 2 0\nv 0 0 1\n"
        "f 1 2 3\nf 1 3 4\n";
    uint32_t line, i;
    assert(cst_obj_parse((const unsigned char *)obj, strlen(obj), &model, &line) == 0);
    assert(cst_obj_project(&model) == 0);
    assert(model.index_count == 6U && model.skipped_triangles == 0U);
    for (i = 0; i < model.index_count; i++)
        printf("%u,%u,%u;", model.vertices[i].x_q16_16,
               model.vertices[i].y_q16_16, model.vertices[i].z_q16_16);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            views = []
            for view in range(4):
                subprocess.run(
                    ["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                     f"-DI915_GPU_OBJ_VIEW={view}", "-I", str(ROOT), str(cfile),
                     "-o", str(binary)], check=True)
                views.append(subprocess.check_output([str(binary)]))
            self.assertEqual(len(set(views)), 4)

    def test_parser_projection_and_rasterizer(self):
        product = (ROOT / "i915_tkernel_3d_lib.c").read_text()
        source = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_VERTICES 16371U
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_INDICES 16371U
#define I915_GPU_TEXTURE_MESH_INTERPOLATED_DEPTH_TEST 1
#define I915_GPU_ENGINE_ERR_PARAM (-1)
#define TK3D_RUNTIME_TARGET_WIDTH 1024U
#define TK3D_RUNTIME_SAMPLE_STEP 4096U
struct i915_tkernel_3d_texture_mesh_vertex {
    uint32_t x_q16_16, y_q16_16, z_q16_16;
    int32_t u_q16_16, v_q16_16;
};
struct i915_tkernel_3d_triangle_vertex {
    uint32_t x_q16_16, y_q16_16, z_q16_16, rgb8;
};
struct i915_tkernel_3d_triangle_input {
    struct i915_tkernel_3d_triangle_vertex vertices[3];
};
struct i915_tkernel_3d_texture_image_input {
    uint32_t width, height, pixels[4096];
};
#include "acrn_gpu_obj_model.inc"
''' + extract_function(product, "static int tk3d_runtime_triangle_top_left(") + \
            extract_function(product, "static uint32_t tk3d_texture_sample_coordinate(") + \
            extract_function(product, "static int64_t tk3d_texture_pixel_edge(") + \
            extract_function(product, "static int tk3d_texture_rasterize(") + r'''
static struct cst_obj_model model;
static uint32_t pixels[1024U * 1024U], depths[1024U * 1024U];
static struct i915_tkernel_3d_texture_image_input image;
static int parse(const char *text, uint32_t *line) {
    return cst_obj_parse((const unsigned char *)text, strlen(text), &model, line);
}
static int same_shade(uint32_t a, uint32_t b) {
    return model.vertices[a].u_q16_16 == model.vertices[b].u_q16_16 &&
        model.vertices[a].v_q16_16 == model.vertices[b].v_q16_16;
}
static void check_raster(void) {
    uint32_t i, j, distinct, colors = 0U;
    image.width = image.height = 2U;
    image.pixels[0] = 0xff59778eU; image.pixels[1] = 0xff7796aaU;
    image.pixels[2] = image.pixels[3] = 0xffadc3cfU;
    memset(pixels, 0, sizeof(pixels));
    for (i = 0U; i < 1024U * 1024U; i++) depths[i] = 1U << 24;
    for (i = 0U; i < model.index_count; i += 3U) {
        struct i915_tkernel_3d_triangle_input triangle;
        int64_t uv[3][2];
        for (j = 0U; j < 3U; j++) {
            const struct i915_tkernel_3d_texture_mesh_vertex *v = &model.vertices[model.indices[i+j]];
            triangle.vertices[j].x_q16_16 = v->x_q16_16;
            triangle.vertices[j].y_q16_16 = v->y_q16_16;
            triangle.vertices[j].z_q16_16 = v->z_q16_16;
            uv[j][0] = v->u_q16_16; uv[j][1] = v->v_q16_16;
        }
        assert(tk3d_texture_rasterize(&triangle, uv, &image, pixels, depths, &distinct) == 0);
    }
    for (i = 0U; i < 1024U * 1024U; i++) {
        if (pixels[i] == image.pixels[0]) colors |= 1U;
        if (pixels[i] == image.pixels[1]) colors |= 2U;
        if (pixels[i] == image.pixels[2]) colors |= 4U;
    }
    assert(colors == 7U);
}
int main(int argc, char **argv) {
    static unsigned char file[CST_OBJ_MAX_BYTES + 1U];
    FILE *f;
    size_t size;
    uint32_t line, i, saved_x;
    const char *triangle = "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n";
    assert(argc == 4 && (f = fopen(argv[1], "rb")) != NULL);
    size = fread(file, 1, sizeof(file), f);
    assert(!ferror(f) && fclose(f) == 0);
    assert(cst_obj_parse(file, size, &model, &line) == 0);
    assert(model.position_count == 8U && model.source_index_count == 36U);
    assert(cst_obj_project(&model) == 0 && model.index_count == 36U);
    check_raster();
    assert((f = fopen(argv[2], "rb")) != NULL);
    size = fread(file, 1, sizeof(file), f);
    assert(!ferror(f) && fclose(f) == 0);
    assert(cst_obj_parse(file, size, &model, &line) == 0);
    assert(model.position_count == 9U && model.source_index_count == 42U);
    assert(cst_obj_project(&model) == 0 && model.index_count == 42U &&
        model.skipped_triangles == 0U);
    check_raster();
    assert((f = fopen(argv[3], "rb")) != NULL);
    size = fread(file, 1, sizeof(file), f);
    assert(!ferror(f) && fclose(f) == 0);
    assert(cst_obj_parse(file, size, &model, &line) == 0);
    assert(model.position_count == 9U && model.source_index_count == 42U);
    assert(cst_obj_project(&model) == 0 && model.index_count == 42U &&
        model.skipped_triangles == 0U);
    assert(!same_shade(30U, 33U));
    assert(!same_shade(30U, 0U) && !same_shade(33U, 6U));
    check_raster();
    assert(parse("v 0 0 0\r\nv 1 0 0\r\nv 0 1 0\r\n"
                 "vt 0 0\nvn 0 0 1\nf -3/1/1 -2/1/1 -1/1/1 # end\n", &line) == 0);
    assert(model.ignored_attributes && model.source_indices[0] == 0U &&
        model.source_indices[1] == 1U && model.source_indices[2] == 2U);
    assert(cst_obj_project(&model) == 0 && model.index_count == 3U);
    assert(parse(triangle, &line) == 0 && cst_obj_project(&model) == 0);
    saved_x = model.vertices[0].x_q16_16;
    assert(parse("v 0 0 0\nv 1 0 0\nv 0 1 0\nv 1000 1000 1000\nf 1 2 3\n", &line) == 0 &&
        cst_obj_project(&model) == 0 && model.vertices[0].x_q16_16 == saved_x);
    assert(parse("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 0 2 3\n", &line) != 0 && line == 4U);
    assert(parse("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1/1 2/1 3/1\n", &line) != 0);
    assert(parse("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3 1 2\n", &line) != 0);
    assert(parse("v 1000.000001 0 0\n", &line) != 0);
    assert(parse("v 1e4 0 0\n", &line) != 0);
    assert(parse("v 1.0000001 0 0\n", &line) != 0);
    assert(parse("v 0 0 0\nv 1 0 0\nv 2 0 0\nf 1 2 3\n", &line) == 0 &&
        cst_obj_project(&model) != 0 && model.skipped_triangles == 1U);
    assert(parse("v 0 0 0\nv 2 0 0\nv .5 .5 0\nv 0 2 0\nf 1 2 3 4\n", &line) == 0 &&
        cst_obj_project(&model) != 0);
    assert(parse("v 0 0 0\nv 2 2 0\nv 0 2 0\nv 2 0 0\nf 1 2 3 4\n", &line) == 0 &&
        cst_obj_project(&model) != 0);
    assert(cst_obj_parse((const unsigned char *)"vt x\0bad\n", 9U, &model, &line) != 0 &&
        line == 1U);
    size = 0U;
    for (i = 0U; i < CST_OBJ_MAX_VERTICES; i++) {
        memcpy(file + size, "v 0 0 0\n", 8U);
        size += 8U;
    }
    memcpy(file + size, "f 1 2 3\n", 8U); size += 8U;
    assert(cst_obj_parse(file, size, &model, &line) == 0 &&
        model.position_count == CST_OBJ_MAX_VERTICES);
    memcpy(file + size, "v 0 0 0\n", 8U); size += 8U;
    assert(cst_obj_parse(file, size, &model, &line) != 0);
    memcpy(file, "v 0 0 0\nv 1 0 0\nv 0 1 0\n", 24U); size = 24U;
    for (i = 0U; i < CST_OBJ_MAX_INDICES / 3U; i++) {
        memcpy(file + size, "f 1 2 3\n", 8U);
        size += 8U;
    }
    assert(cst_obj_parse(file, size, &model, &line) == 0 &&
        model.source_index_count == CST_OBJ_MAX_INDICES);
    memcpy(file + size, "f 1 2 3\n", 8U); size += 8U;
    assert(cst_obj_parse(file, size, &model, &line) != 0);
    assert(cst_obj_parse(file, CST_OBJ_MAX_BYTES + 1U, &model, &line) != 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(
                ["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary), str(ROOT / "obj-cube-example.obj"),
                            str(ROOT / "obj-tower-example.obj"),
                            str(ROOT / "obj-tower-pointed-example.obj")], check=True)

    def test_rpc_loader_rejects_errors_before_gpu(self):
        device = (ROOT / "acrn_device_test.c").read_text()
        source = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_VERTICES 16371U
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_INDICES 16371U
#define CST_RPC_O_RDONLY 0
struct i915_tkernel_3d_texture_mesh_vertex {
    uint32_t x_q16_16, y_q16_16, z_q16_16;
    int32_t u_q16_16, v_q16_16;
};
struct i915_tkernel_3d_texture_image_input {
    uint32_t width, height, pixels[4096];
};
#include "acrn_gpu_obj_model.inc"
static struct i915_tkernel_3d_texture_image_input acrn_gpu_app_texture_image;
static unsigned char file[CST_OBJ_MAX_BYTES + 1U];
static unsigned file_size, file_offset, calls, fail_open, fail_read, fail_close;
static int cst_driver_ready = 1;
static void cst_start_virtio_net_driver(void) {}
static void cst_puts(const char *text) { (void)text; }
static void cst_putu64(uint64_t value) { (void)value; }
static int acn_open(const char *path, int flags) {
    assert(!strcmp(path, "/home/etkernel-model.obj") && flags == CST_RPC_O_RDONLY);
    file_offset = 0U;
    return fail_open ? -2 : 3;
}
static int acn_read(int fd, void *target, unsigned int amount) {
    unsigned n;
    assert(fd == 3 && amount <= 1024U);
    if (fail_read) return -3;
    n = file_size - file_offset;
    if (n > amount) n = amount;
    memcpy(target, file + file_offset, n);
    file_offset += n;
    return (int)n;
}
static int acn_close(int fd) { assert(fd == 3); return fail_close ? -4 : 0; }
static int acrn_gpu_direct_test_texture_mesh_main(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *vertices, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count) {
    assert(image->width == 2U && image->height == 2U &&
        vertices && indices && vertex_count == 3U && index_count == 3U);
    calls++;
    return 0;
}
''' + extract_function(device, "static int acrn_gpu_app_obj_load_and_draw(") + r'''
int main(void) {
    const char *valid = "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n";
    file_size = (unsigned)strlen(valid);
    memcpy(file, valid, file_size);
    assert(acrn_gpu_app_obj_load_and_draw() == 0 && calls == 1U);
    fail_open = 1U;
    assert(acrn_gpu_app_obj_load_and_draw() != 0 && calls == 1U);
    fail_open = 0U; fail_read = 1U;
    assert(acrn_gpu_app_obj_load_and_draw() != 0 && calls == 1U);
    fail_read = 0U; fail_close = 1U;
    assert(acrn_gpu_app_obj_load_and_draw() != 0 && calls == 1U);
    fail_close = 0U; file[0] = 'x';
    assert(acrn_gpu_app_obj_load_and_draw() != 0 && calls == 1U);
    memset(file, ' ', sizeof(file)); file_size = sizeof(file);
    assert(acrn_gpu_app_obj_load_and_draw() != 0 && calls == 1U);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(source)
            subprocess.run(
                ["cc", "-std=gnu89", "-O2", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
