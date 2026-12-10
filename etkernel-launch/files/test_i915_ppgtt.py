"""Verify actual RAM-only ADL-N sparse four-level PPGTT construction."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent


class PpgttTest(unittest.TestCase):
    def test_32m_ram_only_worksheet(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        source = (ROOT / "i915_gpu_engine.c").read_text()
        builder = source[source.index("static int gpu_engine_ppgtt_validate_request("):
                         source.index("int i915_gpu_engine_plan_init_ppgtt(")]
        for forbidden in ("gpu_test_read", "gpu_test_write", "i915_gpu_drv_lock"):
            self.assertNotIn(forbidden, builder)
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "i915_gpu_engine.h"
#define GPU_TEST_VENDOR_INTEL 0x8086U
#define GPU_TEST_DEVICE_ADL_N 0x46D2U
static void gpu_log(const char *s) { assert(s); }
static struct i915_gpu_engine_ppgtt32_request request, good;
static struct i915_gpu_engine_ppgtt32_image image, saved;
static uint64_t expected_leaf[8192];
static union {
    struct i915_gpu_engine_ppgtt32_request request;
    struct i915_gpu_engine_ppgtt32_image image;
} overlap;
''' + builder + r'''
static void reset_request(uint64_t base) {
    unsigned i;
    memset(&request, 0, sizeof(request));
    request.generation = 1;
    request.virtual_base = base;
    request.mapping_count = 16;
    for (i = 0; i < 19; i++)
        request.table_physical[i] = 0x100000000ULL + i * 4096ULL;
    for (i = 0; i < 16; i++) {
        request.mappings[i].virtual_address = base + i * 0x200000ULL +
            (i == 15 ? 0x1FF000ULL : 0);
        request.mappings[i].physical_address = 0x40000000ULL + i * 4096ULL;
    }
}
static void reject(void) {
    saved = image;
    assert(i915_gpu_engine_build_ppgtt32(0x8086, 0x46d2, &request, &image) == -1);
    assert(memcmp(&image, &saved, sizeof(image)) == 0);
}
int main(void) {
    const uint64_t bases[] = {0, 0x2000000ULL, 0x12A554000000ULL,
                              (1ULL << 47) - 0x2000000ULL};
    unsigned b, i, j, pat;
    for (b = 0; b < sizeof(bases) / sizeof(bases[0]); b++) {
        reset_request(bases[b]);
        for (pat = 0; pat < 4; pat++) {
            request.pat_index = pat;
            memset(&image, 0xa5, sizeof(image));
            assert(i915_gpu_engine_build_ppgtt32(0x8086, 0x46d2, &request, &image) == 0);
            assert(i915_gpu_engine_verify_ppgtt32(0x8086, 0x46d2, &request, &image) == 0);
            assert(image.missing_dependencies == 15 && !image.execution_permitted);
            for (i = 0; i < 19; i++) {
                for (j = 0; j < 512; j++) {
                    uint64_t expected = 0;
                    if (i < 2) {
                        if (j == ((bases[b] >> (39 - i * 9)) & 511))
                            expected = request.table_physical[i + 1] | 0x1b;
                    } else if (i == 2) {
                        unsigned pt;
                        for (pt = 0; pt < 16; pt++)
                            if (j == (((bases[b] + pt * 0x200000ULL) >> 21) & 511))
                                expected = request.table_physical[3 + pt] | 0x1b;
                    } else if (j == (i == 18 ? 511U : 0U)) {
                        expected = request.mappings[i - 3].physical_address | 3 | (pat << 3);
                    }
                    assert(image.tables[i][j] == expected);
                }
            }
        }
    }
    /* Check every slot, including unused entries, against corruption. */
    for (i = 0; i < 19; i++) {
        for (j = 0; j < 512; j++) {
            image.tables[i][j] ^= 1;
            assert(i915_gpu_engine_verify_ppgtt32(0x8086, 0x46d2, &request, &image) == -2);
            image.tables[i][j] ^= 1;
        }
        image.table_physical[i] ^= 4096;
        assert(i915_gpu_engine_verify_ppgtt32(0x8086, 0x46d2, &request, &image) == -2);
        image.table_physical[i] ^= 4096;
    }
    image.execution_permitted = 1;
    assert(i915_gpu_engine_verify_ppgtt32(0x8086, 0x46d2, &request, &image) == -2);
    image.execution_permitted = 0;
    image.missing_dependencies = 0;
    assert(i915_gpu_engine_verify_ppgtt32(0x8086, 0x46d2, &request, &image) == -2);
    image.missing_dependencies = 15;
    image.generation++;
    assert(i915_gpu_engine_verify_ppgtt32(0x8086, 0x46d2, &request, &image) == -2);
    image.generation--;
    image.virtual_base ^= 0x2000000;
    assert(i915_gpu_engine_verify_ppgtt32(0x8086, 0x46d2, &request, &image) == -2);
    image.virtual_base ^= 0x2000000;
    image.pat_index ^= 1;
    assert(i915_gpu_engine_verify_ppgtt32(0x8086, 0x46d2, &request, &image) == -2);
    image.pat_index ^= 1;
    image.mapping_count++;
    assert(i915_gpu_engine_verify_ppgtt32(0x8086, 0x46d2, &request, &image) == -2);
    image.mapping_count--;
    reset_request(0x2000000ULL); good = request;
    assert(i915_gpu_engine_build_ppgtt32(0x8086, 0x46d2, &request, &image) == 0);
    request.generation = 0; reject(); request = good;
    request.pat_index = 4; reject(); request = good;
    request.mapping_count = 0; reject(); request = good;
    request.mapping_count = 8193; reject(); request = good;
    request.virtual_base++; reject(); request = good;
    request.virtual_base = 1ULL << 47; reject(); request = good;
    request.table_physical[18] = request.table_physical[0]; reject(); request = good;
    request.table_physical[18]++; reject(); request = good;
    request.table_physical[18] = 1ULL << 39; reject(); request = good;
    request.mappings[15].virtual_address++; reject(); request = good;
    request.mappings[15].virtual_address = request.virtual_base - 4096; reject(); request = good;
    request.mappings[15].virtual_address = request.virtual_base + 0x2000000; reject(); request = good;
    request.mappings[15].virtual_address = request.mappings[0].virtual_address; reject(); request = good;
    request.mappings[15].physical_address = 0; reject(); request = good;
    request.mappings[15].physical_address++; reject(); request = good;
    request.mappings[15].physical_address = request.mappings[0].physical_address; reject(); request = good;
    request.mappings[15].physical_address = request.table_physical[18]; reject(); request = good;
    request.mappings[15].physical_address = 1ULL << 39; reject(); request = good;
    saved = image;
    assert(i915_gpu_engine_build_ppgtt32(0, 0x46d2, &request, &image) == -3);
    assert(memcmp(&image, &saved, sizeof(image)) == 0);
    assert(i915_gpu_engine_build_ppgtt32(0x8086, 0x46d2, NULL, &image) == -1);
    assert(i915_gpu_engine_build_ppgtt32(0x8086, 0x46d2, &request, NULL) == -1);
    assert(i915_gpu_engine_verify_ppgtt32(0x8086, 0x46d2, NULL, &image) == -1);
    assert(i915_gpu_engine_verify_ppgtt32(0x8086, 0x46d2, &request, NULL) == -1);
    overlap.request = request;
    assert(i915_gpu_engine_build_ppgtt32(0x8086, 0x46d2, &overlap.request, &overlap.image) == -1);
    assert(memcmp(&overlap.request, &request, sizeof(request)) == 0);
    /* Two page-rounded 1920x1080x4 surfaces with a gap between them. */
    request.mapping_count = 4050;
    for (i = 0; i < 4050; i++) {
        unsigned surface = i / 2025, page = i % 2025;
        request.mappings[i].virtual_address = request.virtual_base +
            surface * 0x800000ULL + page * 4096ULL;
        request.mappings[i].physical_address = 0x40000000ULL +
            surface * 0x800000ULL + page * 4096ULL;
    }
    assert(i915_gpu_engine_build_ppgtt32(0x8086, 0x46d2, &request, &image) == 0);
    assert(i915_gpu_engine_verify_ppgtt32(0x8086, 0x46d2, &request, &image) == 0);
    assert(image.tables[6][488] == (0x407e8000ULL | 3ULL));
    assert(image.tables[6][489] == 0);
    assert(image.tables[7][0] == (0x40800000ULL | 3ULL));
    /* Candidate 1024x1024 color/depth plus a 64x64 texture and workspace.
     * Labels are arithmetic only: no GPA reservation or GPU access. */
    {
        const unsigned pages[] = {1024, 1024, 4, 30, 25, 15, 4, 1, 1};
        unsigned region, page, slot = 1, mapping = 0;
        reset_request(0x2000000ULL);
        memset(expected_leaf, 0, sizeof(expected_leaf));
        for (i = 0; i < 19; i++)
            request.table_physical[i] = 0x41f00000ULL + i * 4096ULL;
        for (region = 0; region < sizeof(pages) / sizeof(pages[0]); region++) {
            for (page = 0; page < pages[region]; page++, slot++, mapping++) {
                uint64_t pa = 0x40000000ULL + slot * 4096ULL;
                request.mappings[mapping].virtual_address = request.virtual_base + slot * 4096ULL;
                request.mappings[mapping].physical_address = pa;
                expected_leaf[slot] = pa | 3ULL;
            }
            slot++; /* Guard between regions. */
        }
        request.mapping_count = mapping;
        assert(mapping == 2128 && slot < 0x1f00000U / 4096U);
        assert(i915_gpu_engine_build_ppgtt32(0x8086, 0x46d2, &request, &image) == 0);
        assert(i915_gpu_engine_verify_ppgtt32(0x8086, 0x46d2, &request, &image) == 0);
        assert(image.execution_permitted == 0);
        for (i = 0; i < 8192; i++)
            assert(image.tables[3 + i / 512][i % 512] == expected_leaf[i]);
    }
    /* Fill all 8192 pages in reverse order to exercise the exact capacity. */
    reset_request(0x2000000ULL);
    request.mapping_count = 8192;
    for (i = 0; i < 8192; i++) {
        request.mappings[i].virtual_address = request.virtual_base + (8191 - i) * 4096ULL;
        request.mappings[i].physical_address = 0x40000000ULL + i * 4096ULL;
    }
    assert(i915_gpu_engine_build_ppgtt32(0x8086, 0x46d2, &request, &image) == 0);
    assert(i915_gpu_engine_verify_ppgtt32(0x8086, 0x46d2, &request, &image) == 0);
    for (i = 0; i < 8192; i++)
        assert(image.tables[3 + i / 512][i % 512] ==
               ((0x40000000ULL + (8191 - i) * 4096ULL) | 3ULL));
    request.mappings[8191].physical_address = request.mappings[0].physical_address;
    reject();
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-ppgtt32-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness)
            subprocess.run([compiler, "-O2", "-std=c99", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_tables_walk_boundaries_and_rejection(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        source = (ROOT / "i915_gpu_engine.c").read_text()
        builder = source[source.index("static int gpu_engine_ppgtt_validate_request("):
                         source.index("int i915_gpu_engine_plan_init_ppgtt(")]
        for forbidden in ("gpu_test_read", "gpu_test_write", "i915_gpu_drv_lock"):
            self.assertNotIn(forbidden, builder)
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "i915_gpu_engine.h"
#define GPU_TEST_VENDOR_INTEL 0x8086U
#define GPU_TEST_DEVICE_ADL_N 0x46D2U
static unsigned logs;
static void gpu_log(const char *s) { assert(s); logs++; }
static struct i915_gpu_engine_ppgtt_request request, good;
static struct i915_gpu_engine_ppgtt_image image, saved;
static union {
    struct i915_gpu_engine_ppgtt_request request;
    struct i915_gpu_engine_ppgtt_image image;
} overlapping;
static void reset_request(uint64_t base) {
    unsigned i;
    memset(&request, 0, sizeof(request));
    request.generation = 42;
    request.virtual_base = base;
    request.mapping_count = 3;
    request.mappings[0].virtual_address = base;
    request.mappings[1].virtual_address = base + 0x100000;
    request.mappings[2].virtual_address = base + 0x1FF000;
    for (i = 0; i < I915_GPU_ENGINE_PPGTT_TABLES; i++)
        request.table_physical[i] = 0x100000000ULL + i * 4096;
    for (i = 0; i < 3; i++) request.mappings[i].physical_address = 0x6E019000ULL + i * 4096;
}
static uint64_t walk(uint64_t va) {
    uint64_t entry;
    unsigned level, shift, pt;
    for (level = 0, shift = 39; level < 2; level++, shift -= 9) {
        entry = image.tables[level][(va >> shift) & 511];
        if (!(entry & 1)) return 0;
        assert((entry & ~4095ULL) == image.table_physical[level + 1]);
        assert((entry & 4095) == 0x1B);
    }
    entry = image.tables[2][(va >> 21) & 511];
    if (!(entry & 1)) return 0;
    pt = (unsigned)((va - request.virtual_base) >> 21);
    assert((entry & ~4095ULL) == image.table_physical[3 + pt]);
    assert((entry & 4095) == 0x1B);
    entry = image.tables[3 + pt][(va >> 12) & 511];
    if (!(entry & 1)) return 0;
    return (entry & ~4095ULL) | (va & 4095);
}
static void verify(void) {
    unsigned level, i, j, count = 0;
    uint32_t pat_bits = request.pat_index * 8;
    assert(i915_gpu_engine_verify_ppgtt(0x8086, 0x46D2, &request, &image) == 0);
    assert(image.generation == request.generation);
    assert(image.virtual_base == request.virtual_base);
    assert(image.pat_index == request.pat_index);
    assert(image.mapping_count == request.mapping_count);
    assert(image.missing_dependencies == 0xF && !image.execution_permitted);
    for (level = 0; level < I915_GPU_ENGINE_PPGTT_TABLES; level++) {
        assert(image.table_physical[level] == request.table_physical[level]);
        for (i = 0; i < 512; i++) {
            uint64_t expected = 0;
            if (level < 2) {
                unsigned index = (request.virtual_base >> (39 - level * 9)) & 511;
                if (i == index) expected = request.table_physical[level + 1] | 0x1B;
            } else if (level == 2) {
                unsigned pt;
                for (pt = 0; pt < 4; pt++) {
                    unsigned index = ((request.virtual_base + pt * 0x200000ULL) >> 21) & 511;
                    if (i == index) expected = request.table_physical[3 + pt] | 0x1B;
                }
            } else {
                unsigned pt = level - 3;
                for (j = 0; j < request.mapping_count; j++) {
                    if (((request.mappings[j].virtual_address -
                            request.virtual_base) >> 21) == pt &&
                        i == ((request.mappings[j].virtual_address >> 12) & 511))
                        expected = request.mappings[j].physical_address | 3 | pat_bits;
                }
            }
            assert(image.tables[level][i] == expected);
            if (image.tables[level][i] & 1) count++;
        }
    }
    assert(count == 6 + request.mapping_count);
    for (j = 0; j < request.mapping_count; j++) {
        uint64_t va = request.mappings[j].virtual_address;
        assert(walk(va) == request.mappings[j].physical_address);
        assert(walk(va + 4095) == request.mappings[j].physical_address + 4095);
    }
    /* Sparse test layouts leave these holes invalid. */
    if (request.mapping_count != 1537) {
        assert(walk(request.virtual_base + 0xFE000) == 0);
        assert(walk(request.virtual_base ^ (1ULL << 21)) == 0);
    }
    assert(walk(request.virtual_base ^ (1ULL << 30)) == 0);
    assert(walk(request.virtual_base ^ (1ULL << 39)) == 0);
}
static void rejected(void) {
    saved = image;
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2, &request, &image) == -1);
    assert(memcmp(&image, &saved, sizeof(image)) == 0);
}
'''
        cases = r'''
int main(void) {
    const uint64_t bases[] = {0, 0x2000000, 0x12A554000000ULL,
                             (1ULL << 47) - 0x800000};
    unsigned b, p, i, j;
    for (b = 0; b < 4; b++) {
        reset_request(bases[b]);
        for (p = 0; p < 4; p++) {
            request.pat_index = p;
            memset(&image, 0xA5, sizeof(image));
            assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2, &request, &image) == 0);
            verify();
        }
    }
    /* Candidate batch/source/destination only; never implicitly map the
     * reservation, context/ring, gaps or guard pages. Table labels are mocks. */
    reset_request(0x2000000);
    request.mapping_count = 33;
    request.mappings[0].virtual_address = 0x2019000;
    request.mappings[0].physical_address = 0x6E019000;
    for (i = 0; i < 16; i++) {
        request.mappings[i + 1].virtual_address = 0x201B000ULL + i * 4096;
        request.mappings[i + 1].physical_address = 0x6E01B000ULL + i * 4096;
        request.mappings[i + 17].virtual_address = 0x202C000ULL + i * 4096;
        request.mappings[i + 17].physical_address = 0x6E02C000ULL + i * 4096;
    }
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2, &request, &image) == 0);
    verify();
    assert(walk(0x201A000) == 0 && walk(0x202B000) == 0 && walk(0x203C000) == 0);
    assert(walk(0x2001000) == 0 && walk(0x2003000) == 0 && walk(0x2014000) == 0);
    reset_request(0x2000000); request.mapping_count = 64;
    for (i = 0; i < 64; i++) {
        request.mappings[i].virtual_address = request.virtual_base + i * 8192;
        request.mappings[i].physical_address = 0x6E000000ULL + i * 4096;
    }
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2, &request, &image) == 0);
    verify();
    reset_request(0x2000000); request.mapping_count = 1537;
    for (i = 0; i < 1537; i++) {
        request.mappings[i].virtual_address = request.virtual_base +
            0x19000ULL + i * 4096ULL;
        request.mappings[i].physical_address = 0x6E019000ULL +
            i * 4096ULL;
    }
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2,
           &request, &image) == 0);
    verify();
    assert(walk(request.virtual_base + 0x19000ULL) == 0x6E019000ULL);
    assert(walk(request.virtual_base + 0x800000ULL) == 0);
    reset_request(0x2000000); request.mapping_count = 1;
    request.mappings[0].physical_address = (1ULL << 39) - 4096;
    request.table_physical[0] = (1ULL << 39) - 8192;
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2, &request, &image) == 0);
    verify();
    reset_request(0x2000000); good = request;
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2, &request, &image) == 0);
    /* Every table slot, including absent entries, must be checked. */
    for (b = 0; b < I915_GPU_ENGINE_PPGTT_TABLES; b++) {
        for (i = 0; i < 512; i++) {
            image.tables[b][i] ^= 1;
            assert(i915_gpu_engine_verify_ppgtt(0x8086, 0x46D2, &request, &image) == -2);
            image.tables[b][i] ^= 1;
        }
        image.table_physical[b] ^= 4096;
        assert(i915_gpu_engine_verify_ppgtt(0x8086, 0x46D2, &request, &image) == -2);
        image.table_physical[b] ^= 4096;
    }
    image.generation++;
    assert(i915_gpu_engine_verify_ppgtt(0x8086, 0x46D2, &request, &image) == -2);
    image.generation--;
    image.virtual_base ^= 0x200000;
    assert(i915_gpu_engine_verify_ppgtt(0x8086, 0x46D2, &request, &image) == -2);
    image.virtual_base ^= 0x200000;
    image.pat_index ^= 1;
    assert(i915_gpu_engine_verify_ppgtt(0x8086, 0x46D2, &request, &image) == -2);
    image.pat_index ^= 1;
    image.mapping_count++;
    assert(i915_gpu_engine_verify_ppgtt(0x8086, 0x46D2, &request, &image) == -2);
    image.mapping_count--;
    image.missing_dependencies = 0;
    assert(i915_gpu_engine_verify_ppgtt(0x8086, 0x46D2, &request, &image) == -2);
    image.missing_dependencies = 15;
    image.execution_permitted = 1;
    assert(i915_gpu_engine_verify_ppgtt(0x8086, 0x46D2, &request, &image) == -2);
    image.execution_permitted = 0;
    assert(i915_gpu_engine_verify_ppgtt(0x8086, 0x46D2, NULL, &image) == -1);
    assert(i915_gpu_engine_verify_ppgtt(0x8086, 0x46D2, &request, NULL) == -1);
    assert(i915_gpu_engine_verify_ppgtt(0, 0x46D2, &request, &image) == -3);
    assert(i915_gpu_engine_verify_ppgtt(0x8086, 0, &request, &image) == -3);
    request.pat_index = 4;
    assert(i915_gpu_engine_verify_ppgtt(0x8086, 0x46D2, &request, &image) == -1);
    request = good;
    saved = image;
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2, NULL, &image) == -1);
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2, &request, NULL) == -1);
    assert(i915_gpu_engine_build_ppgtt(0, 0x46D2, &request, &image) == -3);
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0, &request, &image) == -3);
    assert(memcmp(&image, &saved, sizeof(image)) == 0);
    overlapping.request = request;
    assert(i915_gpu_engine_build_ppgtt(0x8086, 0x46D2,
           &overlapping.request, &overlapping.image) == -1);
    assert(memcmp(&overlapping.request, &request, sizeof(request)) == 0);
    request.generation = 0; rejected(); request = good;
    request.pat_index = 4; rejected(); request = good;
    request.pat_index = UINT32_MAX; rejected(); request = good;
    request.mapping_count = 0; rejected(); request = good;
    request.mapping_count = I915_GPU_ENGINE_PPGTT_MAPPINGS + 1; rejected(); request = good;
    request.virtual_base++; rejected(); request = good;
    request.virtual_base = 1ULL << 47; rejected(); request = good;
    request.virtual_base = UINT64_MAX - 0x7FFFFF; rejected(); request = good;
    for (i = 0; i < I915_GPU_ENGINE_PPGTT_TABLES; i++) {
        request.table_physical[i] = 0; rejected(); request = good;
        request.table_physical[i]++; rejected(); request = good;
        request.table_physical[i] = 1ULL << 39; rejected(); request = good;
        request.table_physical[i] = UINT64_MAX - 4095; rejected(); request = good;
        for (j = 0; j < i; j++) {
            request.table_physical[i] = request.table_physical[j];
            rejected(); request = good;
        }
    }
    for (i = 0; i < 3; i++) {
        request.mappings[i].virtual_address++; rejected(); request = good;
        request.mappings[i].virtual_address = good.virtual_base - 4096;
        rejected(); request = good;
        request.mappings[i].virtual_address =
            good.virtual_base + I915_GPU_ENGINE_PPGTT_WINDOW_BYTES;
        rejected(); request = good;
        request.mappings[i].physical_address = 0; rejected(); request = good;
        request.mappings[i].physical_address++; rejected(); request = good;
        request.mappings[i].physical_address = 1ULL << 39; rejected(); request = good;
        request.mappings[i].physical_address = UINT64_MAX - 4095; rejected(); request = good;
        for (j = 0; j < 4; j++) {
            request.mappings[i].physical_address = request.table_physical[j];
            rejected(); request = good;
        }
        for (j = 0; j < i; j++) {
            request.mappings[i].virtual_address = request.mappings[j].virtual_address;
            rejected(); request = good;
            request.mappings[i].physical_address = request.mappings[j].physical_address;
            rejected(); request = good;
        }
    }
    assert(logs > 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="i915-ppgtt-") as temp:
            path = pathlib.Path(temp)
            cfile, binary = path / "test.c", path / "test"
            cfile.write_text(harness + builder + cases)
            subprocess.run([compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
