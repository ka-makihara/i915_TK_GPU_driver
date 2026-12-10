"""Host checks for the project-owned OS DMA page observation; no hardware."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parent
BASIC = """
#ifndef TEST_BASIC_H
#define TEST_BASIC_H
#include <stdint.h>
typedef void *VP;
typedef int INT;
typedef unsigned UINT;
typedef uint32_t UW;
typedef int BOOL;
#define IMPORT extern
#define EXPORT
#endif
"""

HARNESS = r"""
#define _GNU_SOURCE
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/i915_dma_cpu_page.h>
#define E_OK 0
#define E_PAR -17
#define E_CTX -25
#define E_NOSPT -9
#define E_MACV -26
#define MA_WRITE 2
typedef union { uint32_t w; struct { unsigned flags:12, pfa:20; } c; } PDE;
typedef struct { uint32_t w; } PTE;
static PDE parents[I915_GPU_DMA_PAGES / 1024U];
static PTE tables[I915_GPU_DMA_PAGES / 1024U][1024];
static I915_DMA_CPU_PAGEINFO *output;
static unsigned mode, seg, spin, pinned, pins, unpins, reads;
static unsigned target_page;
static int segmgr_spinlock;
static int in_indp(void) { return mode == 12; }
static int logical(UW address) { (void)address; return mode != 1; }
static struct { int (*isLogical)(UW); } MInfo = {logical};
static ER _ChkMempart(VP address, VP caller) {
    assert(caller == (VP)0x1234);
    assert(address == (VP)(uintptr_t)(0x80000000U + target_page * 4096U) ||
           address == output);
    return mode == 2 ? -77 : 0;
}
static void LockSEG(void) { assert(!seg && !spin); seg = 1; }
static void UnlockSEG(void) { assert(seg && !spin && !pinned); seg = 0; }
static unsigned getsvcenv(void) { return 7; }
static ER _ChkSpace(VP address, int bytes, unsigned access, unsigned env) {
    assert(seg && !spin && address == output && bytes == sizeof(*output));
    assert(access == MA_WRITE && env == 7);
    return mode == 3 ? -78 : 0;
}
static ER __LockSpace(VP address, int bytes) {
    assert(seg && !spin && !pinned && address == output && bytes == sizeof(*output));
    pins++;
    if (mode == 4) return -79;
    pinned = 1;
    return 0;
}
static ER __UnlockSpace(VP address, int bytes) {
    assert(seg && !spin && pinned && address == output && bytes == sizeof(*output));
    pinned = 0;
    unpins++;
    return mode == 11 ? -81 : 0;
}
static UW CurrentLSID(void) { assert(seg && pinned); return 42; }
static VP GetUATB_lsid(UW id) {
    assert(seg && pinned && id == 42);
    return mode == 13 ? NULL : parents;
}
static int lockint(int *lock) {
    assert(lock == &segmgr_spinlock && seg && pinned && !spin);
    spin = 1;
    return 9;
}
static void unlockint(int *lock, int sr) {
    assert(lock == &segmgr_spinlock && sr == 9 && seg && spin && pinned);
    spin = 0;
}
#define SMP_SPIN_LOCKINT(p) lockint(p);
#define SMP_SPIN_UNLOCKINT(p, sr) unlockint(p, sr);
static ER i915_dma_cpu_registers(I915_DMA_CPU_PAGEINFO *info) {
    assert(seg && spin && pinned);
    reads++;
    if (mode == 5) return E_NOSPT;
    info->cr0 = 0x80010033;
    info->cr3 = 0x02872000;
    info->cr4 = 0x98;
    info->pat_low = 0x00070406;
    info->pat_high = 0x00000001;
    return 0;
}
static PDE *GetPDE(VP address, VP root, ER *error) {
    assert(seg && spin && pinned && (root == parents || mode == 13));
    assert(address == (VP)(uintptr_t)(0x80000000U + target_page * 4096U));
    if (mode == 6) { *error = -80; return NULL; }
    return &parents[target_page / 1024];
}
static PTE *to_table(unsigned pfa) {
    assert(seg && spin && pinned && pfa >= 1 && pfa <= I915_GPU_DMA_PAGES / 1024U);
    return tables[pfa - 1];
}
#define PFAtoLADR(pfa) to_table(pfa)
#define PTBL_NUM(address) (((uintptr_t)(address) >> 12) & 1023U)
"""

CASES = r"""
int main(void) {
    static const unsigned pages[] = {0, 1023, 1024, 2047,
                                     I915_GPU_DMA_PAGES - 1U};
    static const int errors[] = {0, E_NOSPT, -77, -78, -79, E_NOSPT, -80,
                                E_MACV, E_NOSPT, E_MACV, E_MACV, -81, E_CTX,
                                E_OK, E_MACV};
    I915_DMA_CPU_PAGEINFO saved;
    PDE saved_parents[I915_GPU_DMA_PAGES / 1024U];
    PTE saved_tables[I915_GPU_DMA_PAGES / 1024U][1024];
    unsigned p, selector, index, state;
    output = mmap(NULL, 4096, PROT_READ | PROT_WRITE,
                  MAP_PRIVATE | MAP_ANONYMOUS | MAP_32BIT, -1, 0);
    assert(output != MAP_FAILED && (uintptr_t)output < 0x80000000U);
    for (p = 0; p < sizeof(pages) / sizeof(pages[0]); p++)
        for (selector = 0; selector < 8; selector++)
            for (state = 0; state < sizeof(errors) / sizeof(errors[0]); state++) {
                target_page = pages[p];
                mode = state;
                for (index = 0; index < I915_GPU_DMA_PAGES / 1024U; index++)
                    parents[index].w = (index + 1U) * 4096U | 7U;
                for (index = 0; index < I915_GPU_DMA_PAGES; index++)
                    tables[index / 1024][index % 1024].w =
                        (0x40000000U + index * 4096U + 0x67U) |
                        ((selector & 1U) << 3) | ((selector & 2U) << 3) |
                        ((selector & 4U) << 5);
                if (state == 7) parents[target_page / 1024].w &= ~1U;
                if (state == 8) parents[target_page / 1024].w |= 0x80;
                if (state == 9) tables[target_page / 1024][target_page % 1024].w &= ~1U;
                if (state == 10) tables[target_page / 1024][target_page % 1024].w ^= 0x1000;
                if (state == 14) parents[target_page / 1024].w = 7;
                memcpy(saved_parents, parents, sizeof(parents));
                memcpy(saved_tables, tables, sizeof(tables));
                memset(output, 0xa5, sizeof(*output));
                saved = *output;
                pins = unpins = reads = 0;
                assert(_RefDmaCpuPage2((VP)0x80000000U, target_page, output,
                                      (VP)0x1234) == errors[state]);
                assert(!seg && !spin && !pinned);
                assert(!memcmp(saved_parents, parents, sizeof(parents)));
                assert(!memcmp(saved_tables, tables, sizeof(tables)));
                assert(unpins == (state == 0 || (state >= 5 && state != 12)));
                if (state != 0 && state != 13) {
                    if (state != 11)
                        assert(!memcmp(output, &saved, sizeof(saved)));
                    continue;
                }
                assert(output->version == 1 && output->logical_space == 42);
                assert(output->virtual_address == 0x80000000U + target_page * 4096U);
                assert(output->physical_address == 0x40000000U + target_page * 4096U);
                assert(output->pde == parents[target_page / 1024].w);
                assert(output->pte == tables[target_page / 1024][target_page % 1024].w);
                assert(output->cr0 == 0x80010033 && output->cr3 == 0x02872000);
                assert(output->cr4 == 0x98 && output->pat_low == 0x00070406);
                assert(output->pat_high == 1);
                assert((((output->pte >> 3) & 3U) |
                        ((output->pte >> 5) & 4U)) == selector);
            }
    mode = 0;
    assert(_RefDmaCpuPage2((VP)0x80000001U, 0, output, NULL) == E_PAR);
    assert(_RefDmaCpuPage2((VP)0x80000000U, I915_GPU_DMA_PAGES, output, NULL) == E_PAR);
    assert(_RefDmaCpuPage2((VP)0xff801000U, 0, output, NULL) == E_PAR);
    assert(_RefDmaCpuPage2((VP)0x80000000U, 0, NULL, NULL) == E_PAR);
    assert(_RefDmaCpuPage2((VP)0x80000000U, 0, (void *)0x80000000U, NULL) == E_PAR);
    assert(_RefDmaCpuPage2((VP)(uintptr_t)(0x100000000ULL - I915_GPU_DMA_BYTES),
                           0, (void *)0xfffff000U, NULL) == E_PAR);
#if I915_GPU_DMA16_PROBE
    assert(_RefDmaCpuPage2((VP)0x80000000U, 0, (void *)0x80800000U, NULL) == E_PAR);
#endif
    assert(_RefDmaCpuPage2((VP)0x80000000U, 0, (void *)0xfffffffcU, NULL) == E_PAR);
    assert(!seg && !spin && !pinned);
    assert(munmap(output, 4096) == 0);
    return 0;
}
"""


class OsDmaPageTest(unittest.TestCase):
    def setUp(self):
        self.compiler = shutil.which("cc")
        self.assertIsNotNone(self.compiler, "Host C compiler required")

    def prepare(self, directory):
        (directory / "sys/svc").mkdir(parents=True)
        (directory / "tk").mkdir()
        (directory / "basic.h").write_text(BASIC)
        (directory / "tk/typedef.h").write_text("typedef int ER;\n")
        shutil.copyfile(ROOT / "i915_dma_cpu_page.h",
                        directory / "sys/i915_dma_cpu_page.h")
        shutil.copyfile(ROOT / "i915_amp_pde_config.h",
                        directory / "sys/i915_amp_pde_config.h")

    def test_protected_observation_and_failures(self):
        source = (ROOT / "i915_dma_cpu_page_os.inc").read_text()
        body = source[source.index("EXPORT ER _RefDmaCpuPage2("):
                      source.index("EXPORT ER _RefDmaPfe2(")]
        with tempfile.TemporaryDirectory(prefix="i915-os-dma-") as temp:
            directory = pathlib.Path(temp)
            self.prepare(directory)
            cfile, binary = directory / "test.c", directory / "test"
            cfile.write_text(HARNESS + body + CASES)
            for flags in ([], ["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1"],
                          ["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
                           "-DI915_GPU_TEXTURE_UPPER_PROBE=1", "-DI915_GPU_DMA32_PROBE=1"]):
                subprocess.run([self.compiler, "-std=gnu89", "-Wall", "-Wextra",
                                "-Werror", "-I", temp, *flags, str(cfile), "-o", str(binary)],
                               check=True)
                subprocess.run([str(binary)], check=True)

    def test_candidate_pde_observation(self):
        source = (ROOT / "i915_dma_cpu_page_os.inc").read_text()
        body = source[source.index("#if defined(I915_AMP_PDE_OBSERVE)"):
                      source.index("#if I915_AMP_PFE_OBSERVE")]
        harness = r"""
#define _GNU_SOURCE
#define I915_AMP_PDE_OBSERVE 1
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/i915_dma_cpu_page.h>
#define E_OK 0
#define E_PAR -17
#define E_CTX -25
#define E_NOSPT -9
#define E_MACV -26
#define MA_WRITE 2
typedef struct { uint32_t w; } PDE;
static PDE dirs[2][1024] __attribute__((aligned(4096)));
static PDE saved_dirs[2][1024];
static PDE *UATB = dirs[0];
static UW MaxLSID = 2;
static I915_AMP_PDE_INFO *output;
static unsigned mode, seg, spin, pinned, root_reads, reg_reads, lsid_value;
static INT segmgr_spinlock;
static UW to_physical(UW address) { return mode == 7 ? address + 4096 : address; }
static struct { unsigned pagesize; UW (*toPhysicalAddress)(UW); } MInfo = {
    4096, to_physical
};
static int in_indp(void) { return mode == 1; }
static ER _ChkMempart(VP p, VP caller) {
    assert(p == output && caller == (VP)0x1234);
    return mode == 2 ? -70 : 0;
}
static void LockSEG(void) { assert(!seg && !spin); seg = 1; }
static void UnlockSEG(void) { assert(seg && !spin && !pinned); seg = 0; }
static unsigned getsvcenv(void) { return 7; }
static ER _ChkSpace(VP p, int len, unsigned access, unsigned env) {
    assert(seg && !spin && p == output && len == sizeof(*output));
    assert(access == MA_WRITE && env == 7);
    return mode == 3 ? -71 : 0;
}
static ER __LockSpace(VP p, int len) {
    assert(seg && !spin && p == output && len == sizeof(*output));
    if (mode == 4) return -72;
    pinned = 1;
    return 0;
}
static ER __UnlockSpace(VP p, int len) {
    assert(seg && !spin && pinned && p == output && len == sizeof(*output));
    pinned = 0;
    return mode == 9 ? -73 : 0;
}
static int lockint(int *lock) {
    assert(lock == &segmgr_spinlock && seg && pinned && !spin);
    spin = 1;
    return 9;
}
static void unlockint(int *lock, int sr) {
    assert(lock == &segmgr_spinlock && sr == 9 && seg && spin && pinned);
    spin = 0;
}
#define SMP_SPIN_LOCKINT(p) lockint(p);
#define SMP_SPIN_UNLOCKINT(p, sr) unlockint(p, sr);
static ER i915_dma_cpu_registers(I915_DMA_CPU_PAGEINFO *r) {
    assert(seg && spin && pinned);
    reg_reads++;
    if (mode == 5) return E_NOSPT;
    r->cr0 = 0x80000000U;
    r->cr3 = (UW)(uintptr_t)dirs[lsid_value] | 0x18U;
    if (mode == 8) r->cr3 ^= 4096U;
    r->cr4 = 0x10U;
    return 0;
}
static UW CurrentLSID(void) {
    assert(seg && spin && pinned);
    return mode == 6 ? MaxLSID : lsid_value;
}
static PDE *GetUATB_lsid(UW lsid) {
    assert(seg && spin && pinned && lsid == lsid_value && lsid < MaxLSID);
    root_reads++;
    if (mode == 12) return NULL;
    if (mode == 14) return (PDE *)((uintptr_t)dirs[lsid] + 4);
    return dirs[lsid];
}
"""
        cases = r"""
int main(void) {
    static const int errors[] = {0, E_CTX, -70, -71, -72, E_NOSPT, E_MACV,
                                E_MACV, E_MACV, -73, E_NOSPT, E_NOSPT, E_MACV,
                                E_NOSPT, E_MACV};
    I915_AMP_PDE_INFO saved;
    unsigned index, i;
    output = mmap(NULL, 4096, PROT_READ | PROT_WRITE,
                  MAP_PRIVATE | MAP_ANONYMOUS | MAP_32BIT, -1, 0);
    assert(output != MAP_FAILED && (uintptr_t)output < 0x80000000U);
    for (lsid_value = 0; lsid_value < 2; lsid_value++)
        for (index = 0; index < 8; index++)
            for (mode = 0; mode < sizeof(errors) / sizeof(errors[0]); mode++) {
                for (i = 0; i < 1024; i++) {
                    dirs[0][i].w = i * 0x400000U | (i & 1 ? 0x83U : 0U);
                    dirs[1][i].w = dirs[0][i].w ^ 0x2000U;
                }
                memcpy(saved_dirs, dirs, sizeof(dirs));
                memset(output, 0xa5, sizeof(*output));
                saved = *output;
                reg_reads = root_reads = 0;
                MInfo.pagesize = mode == 10 ? 8192 : 4096;
                UATB = mode == 11 ? NULL :
                       mode == 13 ? (PDE *)((uintptr_t)dirs[0] + 4) : dirs[0];
                assert(_RefAmpCandidatePde2(index, output, (VP)0x1234) == errors[mode]);
                assert(!seg && !spin && !pinned);
                assert(!memcmp(saved_dirs, dirs, sizeof(dirs)));
                if (mode != 0 && mode != 9)
                    assert(!memcmp(output, &saved, sizeof(saved)));
                if (mode == 0) {
                    assert(reg_reads == 1 && root_reads == 1);
                    assert(output->version == 1 && output->logical_space == lsid_value);
                    assert(output->virtual_address == 0xa8000000U + index * 0x400000U);
                    assert(output->shared_pde == dirs[0][0x2a0U + index].w);
                    assert(output->active_pde == dirs[lsid_value][0x2a0U + index].w);
                    assert(output->cr0 == 0x80000000U && output->cr4 == 0x10U);
                    assert(output->cr3 == ((UW)(uintptr_t)dirs[lsid_value] | 0x18U));
                }
                if (mode == 6) assert(root_reads == 0);
            }
    mode = 0;
    UATB = dirs[0];
    MInfo.pagesize = 4096;
    assert(_RefAmpCandidatePde2(8, output, NULL) == E_PAR);
    assert(_RefAmpCandidatePde2(0, NULL, NULL) == E_PAR);
    assert(_RefAmpCandidatePde2(0, (VP)0x80000001U, NULL) == E_PAR);
    assert(_RefAmpCandidatePde2(0, (VP)0xa8000000U, NULL) == E_PAR);
    assert(_RefAmpCandidatePde2(0, (VP)0xa7fffffcU, NULL) == E_PAR);
    assert(_RefAmpCandidatePde2(0, (VP)0xfffffff0U, NULL) == E_PAR);
    assert(munmap(output, 4096) == 0);
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-amp-pde-") as temp:
            directory = pathlib.Path(temp)
            self.prepare(directory)
            cfile, binary = directory / "test.c", directory / "test"
            cfile.write_text(harness + body + cases)
            subprocess.run([self.compiler, "-std=gnu89", "-Wall", "-Wextra",
                            "-Werror", "-I", temp, str(cfile), "-o", str(binary)],
                           check=True)
            subprocess.run([str(binary)], check=True)

    def test_candidate_pfe_observation(self):
        source = (ROOT / "i915_dma_cpu_page_os.inc").read_text()
        body = source[source.index("#if I915_AMP_PFE_OBSERVE"):]
        harness = r"""
#define _GNU_SOURCE
#define I915_AMP_PDE_OBSERVE 1
#define I915_AMP_PFE_OBSERVE 1
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/i915_dma_cpu_page.h>
#define E_OK 0
#define E_PAR -17
#define E_CTX -25
#define E_NOSPT -9
#define MA_WRITE 2
static I915_DMA_PFE_INFO *output;
static unsigned mode, seg, pinned, pfe_reads;
static int pfe;
static struct { unsigned pagesize; } MInfo = {4096};
static int in_indp(void) { return mode == 1; }
static ER _ChkMempart(VP p, VP caller) {
    assert(p == output && caller == (VP)0x1234);
    return mode == 2 ? -70 : 0;
}
static void LockSEG(void) { assert(!seg); seg = 1; }
static void UnlockSEG(void) { assert(seg && !pinned); seg = 0; }
static unsigned getsvcenv(void) { return 7; }
static ER _ChkSpace(VP p, int len, unsigned access, unsigned env) {
    assert(seg && p == output && len == sizeof(*output));
    assert(access == MA_WRITE && env == 7);
    return mode == 3 ? -71 : 0;
}
static ER __LockSpace(VP p, int len) {
    assert(seg && !pinned && p == output && len == sizeof(*output));
    if (mode == 4) return -72;
    pinned = 1;
    return 0;
}
static ER __UnlockSpace(VP p, int len) {
    assert(seg && pinned && p == output && len == sizeof(*output));
    pinned = 0;
    return mode == 6 ? -73 : 0;
}
static void *candidate_pfe(unsigned pfa) {
    unsigned page = pfa - (0x40000000U >> 12);
    unsigned chunk = page / 1024, offset = page % 1024;
    assert(seg && pinned && page < 8192);
    pfe_reads++;
    if (chunk % 4 == 0) return NULL;
    if (chunk % 4 == 1) return offset == 1023 ? &pfe : NULL;
    if (chunk % 4 == 2) return (offset == 0 || offset == 1023) ? &pfe : NULL;
    return &pfe;
}
#define PFAtoPFE(pfa) candidate_pfe(pfa)
"""
        cases = r"""
int main(void) {
    static const int errors[] = {0, E_CTX, -70, -71, -72, E_NOSPT, -73};
    I915_DMA_PFE_INFO saved;
    unsigned index;
    output = mmap((void *)0x30000000U, 4096, PROT_READ | PROT_WRITE,
                  MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
    assert(output != MAP_FAILED && (uintptr_t)output < 0x40000000U);
    for (index = 0; index < 8; index++)
        for (mode = 0; mode < sizeof(errors) / sizeof(errors[0]); mode++) {
            memset(output, 0xa5, sizeof(*output));
            saved = *output;
            pfe_reads = 0;
            MInfo.pagesize = mode == 5 ? 8192 : 4096;
            assert(_RefCandidatePfe2(index, output, (VP)0x1234) == errors[mode]);
            assert(!seg && !pinned);
            if (mode != 0 && mode != 6) {
                assert(!memcmp(output, &saved, sizeof(saved)));
                assert(pfe_reads == 0);
            } else {
                assert(pfe_reads == 1024 && output->observed == 1024 && output->version == 1);
                assert(output->managed == (index % 4 == 0 ? 0U :
                       index % 4 == 1 ? 1U : index % 4 == 2 ? 2U : 1024U));
                assert(output->first_managed == (index % 4 == 0 ? UINT32_MAX :
                       index * 1024 + (index % 4 == 1 ? 1023 : 0)));
                assert(output->last_managed == (index % 4 == 0 ? UINT32_MAX :
                       index * 1024 + 1023));
            }
        }
    mode = 0;
    assert(_RefCandidatePfe2(8, output, NULL) == E_PAR);
    assert(_RefCandidatePfe2(0, NULL, NULL) == E_PAR);
    assert(_RefCandidatePfe2(0, (VP)0x80000001U, NULL) == E_PAR);
    assert(_RefCandidatePfe2(0, (VP)0x40000000U, NULL) == E_PAR);
    assert(_RefCandidatePfe2(0, (VP)0x3ffffffcU, NULL) == E_PAR);
    assert(_RefCandidatePfe2(0, (VP)0xa8000000U, NULL) == E_PAR);
    assert(_RefCandidatePfe2(0, (VP)0xfffffff0U, NULL) == E_PAR);
    assert(munmap(output, 4096) == 0);
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-candidate-pfe-") as temp:
            directory = pathlib.Path(temp)
            self.prepare(directory)
            cfile, binary = directory / "test.c", directory / "test"
            cfile.write_text(harness + body + cases)
            subprocess.run([self.compiler, "-std=gnu89", "-Wall", "-Wextra",
                            "-Werror", "-I", temp, str(cfile), "-o", str(binary)],
                           check=True)
            subprocess.run([str(binary)], check=True)

    def test_candidate_report_stops_on_error(self):
        source = (ROOT / "acrn_device_test.c").read_text()
        start = source.index("static void cst_amp_candidate_pde_report(void)")
        end = source.index("\n}\n#elif CST_PCI_OBSERVE", start) + 2
        main = source[source.index("EXPORT void acn_device_test_main("):]
        self.assertLess(main.index("cst_amp_candidate_pde_report();"),
                        main.index("cst_report_idt_gate_types();"))
        self.assertIn("cst_amp_candidate_pde_report();\n    return;", main)
        cpu = (ROOT / "cpu_speed_test.c").read_text()
        cpu = cpu[cpu.index("EXPORT void cpu_speed_test_main("):]
        self.assertLess(cpu.index("AMP PDE observation only"),
                        cpu.index("cst_clock_baseline();"))
        harness = r"""
#define I915_AMP_PDE_OBSERVE 1
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <sys/i915_dma_cpu_page.h>
#define E_OK 0
static char logbuf[4096];
static unsigned calls, mode;
static void cst_puts(const char *s) {
    assert(strlen(logbuf) + strlen(s) < sizeof(logbuf));
    strcat(logbuf, s);
}
static void cst_putu64(unsigned long long v) {
    char tmp[32]; snprintf(tmp, sizeof(tmp), "%llu", v); cst_puts(tmp);
}
static void cst_puthex(unsigned int v, int width) {
    char tmp[32]; snprintf(tmp, sizeof(tmp), "0x%0*X", width, v); cst_puts(tmp);
}
ER i915_amp_candidate_pde_ref(UINT index, I915_AMP_PDE_INFO *info) {
    assert(index == calls++);
    if (mode == 1 && index == 3) return -77;
    memset(info, 0, sizeof(*info));
    info->version = mode == 2 && index == 2 ? 0 : 1;
    info->virtual_address = 0xa8000000U + index * 0x400000U;
    if (mode == 3 && index == 2) info->virtual_address += 4096;
    info->shared_pde = 0x83;
    info->active_pde = 0;
    return E_OK;
}
#if I915_AMP_PFE_OBSERVE
ER i915_candidate_pfe_ref(UINT index, I915_DMA_PFE_INFO *info) {
    if (mode == 7 && index == 2) return -77;
    memset(info, 0, sizeof(*info));
    info->version = 1;
    info->observed = mode == 4 && index == 2 ? 1023 : 1024;
    info->managed = mode == 5 && index == 2 ? 1 : 0;
    info->first_managed = UINT32_MAX;
    info->last_managed = UINT32_MAX;
    if (mode == 6 && index == 2) info->last_managed = 0;
    return E_OK;
}
#endif
"""
        cases = r"""
int main(void) {
    for (mode = 0; mode < (I915_AMP_PFE_OBSERVE ? 8U : 4U); mode++) {
        calls = 0; logbuf[0] = 0;
        cst_amp_candidate_pde_report();
        if (mode == 0) {
            assert(calls == 8);
            assert(strstr(logbuf, "index=7 va=0xA9C00000"));
            assert(strstr(logbuf, "shared=0x00000083 active=0x00000000"));
            assert(strstr(logbuf, "COMPLETE; no ownership decision"));
#if I915_AMP_PFE_OBSERVE
            assert(strstr(logbuf, "AMP_PFE_V1: index=7 observed=0x00000400 managed=0x00000000"));
            assert(strstr(logbuf, "AMP_PFE_V1: COMPLETE; classification only"));
#endif
        } else {
            assert(calls == (mode == 1 ? 4U : 3U));
            assert(strstr(logbuf, "ERROR"));
            assert(!strstr(logbuf, "COMPLETE"));
        }
    }
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-amp-report-") as temp:
            directory = pathlib.Path(temp)
            self.prepare(directory)
            cfile, binary = directory / "test.c", directory / "test"
            cfile.write_text(harness + source[start:end] + cases)
            for enabled in (0, 1):
                subprocess.run([self.compiler, "-std=gnu89", "-Wall", "-Wextra",
                                "-Werror", f"-DI915_AMP_PFE_OBSERVE={enabled}",
                                "-I", temp, str(cfile), "-o", str(binary)],
                               check=True)
                subprocess.run([str(binary)], check=True)

    def test_candidate_mode_rejects_conflicting_cpu_tests(self):
        source = '#include "cpu_speed_test.h"\n'
        base = [self.compiler, "-E", "-x", "c", "-I", str(ROOT)]
        for flags, expected in (
            ([], True),
            (["-DI915_AMP_PDE_OBSERVE=1"], True),
            (["-DI915_AMP_PDE_OBSERVE=1", "-DI915_AMP_PFE_OBSERVE=1"], True),
            (["-DI915_AMP_PDE_OBSERVE=1", "-DI915_AMP_PFE_OBSERVE=1",
              "-DI915_AMP_PFE_WINDOW_OBSERVE=1"], True),
            (["-DI915_AMP_PDE_OBSERVE=1", "-DI915_AMP_PFE_OBSERVE=1",
              "-DI915_AMP_PFE_WINDOW_OBSERVE=1",
              "-DI915_AMP_PFE_1060_OBSERVE=1"], True),
            (["-DI915_AMP_PFE_1060_OBSERVE=1"], False),
            (["-DI915_GPU_1060_WINDOW=1"], True),
            (["-DI915_GPU_DMA16_PROBE=1"], False),
            (["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1"], True),
            (["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=2"], False),
            (["-DI915_GPU_TEXTURE_UPPER_PROBE=1"], False),
            (["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
              "-DI915_GPU_TEXTURE_UPPER_PROBE=1"], True),
            (["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
              "-DI915_GPU_TEXTURE_UPPER_PROBE=2"], False),
            (["-DI915_GPU_DMA32_PROBE=1"], False),
            (["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
              "-DI915_GPU_DMA32_PROBE=1"], False),
            (["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
              "-DI915_GPU_TEXTURE_UPPER_PROBE=1", "-DI915_GPU_DMA32_PROBE=1"], True),
            (["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
              "-DI915_GPU_TEXTURE_UPPER_PROBE=1", "-DI915_GPU_DMA32_PROBE=2"], False),
            (["-DI915_GPU_DMA32_OCCUPIED_TEST=1"], False),
            (["-DI915_GPU_WIDE_PPGTT_TEST=1"], False),
            (["-DI915_GPU_TEXTURE_1024_TEST=1"], False),
            (["-DI915_GPU_TEXTURE_1024_TEST=2"], False),
            (["-DI915_GPU_TEXTURE_DEPTH_TEST=1"], False),
            (["-DI915_GPU_TEXTURE_DEPTH_TEST=2"], False),
            (["-DI915_GPU_TEXTURE_MESH_TEST=1"], False),
            (["-DI915_GPU_TEXTURE_MESH_TEST=2"], False),
            (["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
              "-DI915_GPU_TEXTURE_UPPER_PROBE=1", "-DI915_GPU_DMA32_PROBE=1",
              "-DI915_GPU_WIDE_PPGTT_TEST=1"], True),
            (["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
              "-DI915_GPU_TEXTURE_UPPER_PROBE=1", "-DI915_GPU_DMA32_PROBE=1",
              "-DI915_GPU_WIDE_PPGTT_TEST=1", "-DI915_GPU_TEXTURE_1024_TEST=1"], True),
            (["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
              "-DI915_GPU_TEXTURE_UPPER_PROBE=1", "-DI915_GPU_DMA32_PROBE=1",
              "-DI915_GPU_WIDE_PPGTT_TEST=1", "-DI915_GPU_TEXTURE_1024_TEST=1",
              "-DI915_GPU_TEXTURE_DEPTH_TEST=1"], True),
             (["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
              "-DI915_GPU_TEXTURE_UPPER_PROBE=1", "-DI915_GPU_DMA32_PROBE=1",
              "-DI915_GPU_WIDE_PPGTT_TEST=1", "-DI915_GPU_TEXTURE_1024_TEST=1",
              "-DI915_GPU_TEXTURE_DEPTH_TEST=1", "-DI915_GPU_TEXTURE_MESH_TEST=1"], True),
            (["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
              "-DI915_GPU_TEXTURE_UPPER_PROBE=1", "-DI915_GPU_DMA32_PROBE=1",
              "-DI915_GPU_WIDE_PPGTT_TEST=2"], False),
            (["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
              "-DI915_GPU_TEXTURE_UPPER_PROBE=1", "-DI915_GPU_DMA32_PROBE=1",
              "-DI915_GPU_DMA32_OCCUPIED_TEST=1"], True),
            (["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
              "-DI915_GPU_TEXTURE_UPPER_PROBE=1", "-DI915_GPU_DMA32_PROBE=1",
              "-DI915_GPU_DMA32_OCCUPIED_TEST=2"], True),
            (["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
              "-DI915_GPU_TEXTURE_UPPER_PROBE=1", "-DI915_GPU_DMA32_PROBE=1",
              "-DI915_GPU_DMA32_OCCUPIED_TEST=3"], False),
            (["-DI915_GPU_1060_WINDOW=2"], False),
            (["-DI915_GPU_1060_WINDOW=1", "-DI915_AMP_PDE_OBSERVE=1"], False),
            (["-DI915_GPU_1060_WINDOW=1", "-DCST_PCI_OBSERVE=1"], False),
            (["-DI915_GPU_1060_WINDOW=1", "-DCST_PCI_WINDOW_OBSERVE=1"], False),
            (["-DI915_GPU_1060_WINDOW=1", "-DCST_CLOCK_BASELINE_ONLY=1"], False),
            (["-DI915_GPU_1060_WINDOW=1", "-DCST_RT_BASELINE_ONLY=1"], False),
            (["-DI915_AMP_PDE_OBSERVE=1", "-DI915_AMP_PFE_OBSERVE=1",
              "-DI915_AMP_PFE_WINDOW_OBSERVE=1",
              "-DI915_AMP_PFE_1060_OBSERVE=2"], False),
            (["-DI915_AMP_PFE_WINDOW_OBSERVE=1"], False),
            (["-DI915_AMP_PDE_OBSERVE=1", "-DI915_AMP_PFE_OBSERVE=1",
              "-DI915_AMP_PFE_WINDOW_OBSERVE=2"], False),
            (["-DI915_AMP_PFE_OBSERVE=1"], False),
            (["-DI915_AMP_PDE_OBSERVE=1", "-DI915_AMP_PFE_OBSERVE=2"], False),
            (["-DI915_AMP_PDE_OBSERVE=2"], False),
            (["-DI915_AMP_PDE_OBSERVE=1", "-DCST_CLOCK_BASELINE_ONLY=1"], False),
            (["-DI915_AMP_PDE_OBSERVE=1", "-DCST_RT_BASELINE_ONLY=1"], False),
            (["-DI915_AMP_PDE_OBSERVE=1", "-DCST_ENABLE_I915_TRANSFER_TEST"], False),
            (["-DCST_PCI_OBSERVE=1"], True),
            (["-DCST_PCI_OBSERVE=2"], False),
            (["-DCST_PCI_OBSERVE=1", "-DI915_AMP_PDE_OBSERVE=1"], False),
            (["-DCST_PCI_OBSERVE=1", "-DCST_CLOCK_BASELINE_ONLY=1"], False),
            (["-DCST_PCI_OBSERVE=1", "-DCST_RT_BASELINE_ONLY=1"], False),
            (["-DCST_PCI_OBSERVE=1", "-DCST_ENABLE_I915_TRANSFER_TEST"], False),
            (["-DCST_PCI_WINDOW_OBSERVE=1"], True),
            (["-DCST_PCI_WINDOW_OBSERVE=2"], False),
            (["-DCST_PCI_WINDOW_OBSERVE=1", "-DCST_PCI_OBSERVE=1"], False),
            (["-DCST_PCI_WINDOW_OBSERVE=1", "-DI915_AMP_PDE_OBSERVE=1"], False),
            (["-DCST_PCI_WINDOW_OBSERVE=1", "-DCST_CLOCK_BASELINE_ONLY=1"], False),
            (["-DCST_PCI_WINDOW_OBSERVE=1", "-DCST_RT_BASELINE_ONLY=1"], False),
            (["-DCST_PCI_WINDOW_OBSERVE=1", "-DCST_ENABLE_I915_TRANSFER_TEST"], False),
        ):
            result = subprocess.run(base + flags + ["-"], input=source, text=True,
                                    capture_output=True)
            self.assertEqual(result.returncode == 0, expected, result.stderr)

    def test_pci_observation_is_bounded_and_reports_failures(self):
        source = (ROOT / "acrn_device_test.c").read_text()
        main = source[source.index("EXPORT void acn_device_test_main("):]
        self.assertIn("cst_pci_observe_report();\n    return;", main)
        cpu = (ROOT / "cpu_speed_test.c").read_text()
        cpu = cpu[cpu.index("EXPORT void cpu_speed_test_main("):]
        self.assertLess(cpu.index("PCI observation only"),
                        cpu.index("cst_clock_baseline();"))
        harness = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint8_t bios_uint8_t;
typedef uint32_t bios_uint32_t;
typedef int bios_error_t;
typedef union {
    uint32_t word;
    struct { uint8_t busNo, deviceNo, functionNo, registerNo; } byte;
} bios_pci_config_index_t;
enum { bios_error_OK = 0 };
static char logbuf[8192];
static unsigned mode, reads, id_reads, header_reads;
static void cst_puts(const char *s) {
    assert(strlen(logbuf) + strlen(s) < sizeof(logbuf));
    strcat(logbuf, s);
}
static void cst_puthex(unsigned int v, int width) {
    char tmp[32]; snprintf(tmp, sizeof(tmp), "0x%0*X", width, v); cst_puts(tmp);
}
static bios_error_t bios_pci_getMaxBusNo(bios_uint8_t *max) {
    if (mode == 3) return -12;
    *max = mode == 1 ? 2 : 0;
    return 0;
}
static bios_error_t bios_pci_readConfig32(bios_pci_config_index_t ix,
                                           bios_uint32_t *value) {
    unsigned d = ix.byte.deviceNo, f = ix.byte.functionNo, r = ix.byte.registerNo;
    assert(ix.byte.busNo == 0 && d < 32 && f < 8 && (r & 3) == 0);
    reads++;
    if (mode == 4 && d == 0 && f == 0 && r == 0x10) return -13;
    if ((d != 0 || f != 0) && !(mode == 9 && d == 5 && f == 3)) {
        *value = 0xffffffffU; return 0;
    }
    if (mode == 8) { *value = 0xffffffffU; return 0; }
    if (r == 0) {
        id_reads++;
        *value = mode == 7 ? 0x12340000U :
                 d == 5 ? 0x56781234U : 0x12348086U;
        if (mode == 5 && id_reads > 1) *value ^= 0x10000U;
    } else if (r == 0x0c) {
        header_reads++;
        *value = mode == 2 ? 0x00010000U : mode == 6 ? 0x00020000U : 0;
        if (mode == 10 && header_reads > 1) *value ^= 0x100U;
    } else {
        assert(r == 4 || r == 8 || r == 0x10 || r == 0x14 || r == 0x18 ||
               r == 0x1c || r == 0x20 || r == 0x24 || r == 0x30 ||
               (mode == 2 && (r == 0x28 || r == 0x2c || r == 0x38)));
        *value = r + 0x80000000U;
    }
    return 0;
}
"""
        cases = r"""
int main(void) {
    for (mode = 0; mode <= 10; mode++) {
        reads = id_reads = header_reads = 0;
        logbuf[0] = 0;
        cst_pci_observe_report();
        assert(strstr(logbuf, "BEGIN; bus0 raw registers only"));
        if (mode == 0 || mode == 9) {
            assert(strstr(logbuf, "COMPLETE bus0; no size or ownership decision"));
            assert(strstr(logbuf, "id=0x12348086"));
            assert(strstr(logbuf, "r0x24=0x80000024"));
            assert(id_reads == (mode == 9 ? 4U : 2U));
            if (mode == 9)
                assert(strstr(logbuf, "device=0x05 function=0x3 id=0x56781234"));
        } else if (mode == 1 || mode == 2) {
            assert(strstr(logbuf, "PARTIAL"));
            assert(!strstr(logbuf, "COMPLETE"));
            if (mode == 2) assert(strstr(logbuf, "r0x38=0x80000038"));
        } else {
            assert(strstr(logbuf, "ERROR"));
            assert(!strstr(logbuf, "COMPLETE"));
            assert(!strstr(logbuf, "PARTIAL"));
        }
    }
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="pci-observe-") as temp:
            cfile, binary = pathlib.Path(temp) / "test.c", pathlib.Path(temp) / "test"
            cfile.write_text(harness + (ROOT / "i915_pci_observe.inc").read_text() + cases)
            subprocess.run([self.compiler, "-std=gnu89", "-Wall", "-Wextra",
                            "-Werror", str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_candidate_pci_window_and_boot_clamp(self):
        source = (ROOT / "acrn_device_test.c").read_text()
        main = source[source.index("EXPORT void acn_device_test_main("):]
        self.assertIn("if (cst_pci_window_observe_report() != 0)\n        return;", main)
        self.assertLess(main.index("cst_pci_window_observe_report()"),
                        main.index("cst_amp_candidate_pde_report()"))
        gpu_entry = main[main.index("#elif CST_PCI_WINDOW_OBSERVE"):]
        self.assertIn("#if I915_GPU_1060_WINDOW\n"
                      "    if (cst_pci_window_observe_report() != 0)\n"
                      "        return;", gpu_entry)
        self.assertLess(gpu_entry.index("if (cst_pci_window_observe_report() != 0)"),
                        gpu_entry.index("acrn_gpu_direct_test_diagnostic_only()"))
        self.assertLess(gpu_entry.index("if (cst_gpu_1060_mesh_pfe_check() != 0)"),
                        gpu_entry.index("acrn_gpu_direct_test_diagnostic_only()"))
        harness = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "i915_amp_pde_config.h"
typedef int bios_int_t;
typedef int bios_error_t;
typedef struct { int accessible8, accessible16, accessible32, cpu2pciCount, pci2cpuCount; }
    bios_pci_info_t;
typedef struct { int kind, prefetchable; uint32_t pciAddress, cpuAddress, size, unassignedSize; }
    bios_pci_cpu2pci_info_t;
typedef struct { uint32_t pciAddress, cpuAddress, size; } bios_pci_pci2cpu_info_t;
enum { bios_error_OK = 0, bios_pci_cpu2pci_kind_IO = 1,
       bios_pci_cpu2pci_kind_MEMORY = 2 };
static unsigned mode;
static char logbuf[8192];
static void cst_puts(const char *s) {
    assert(strlen(logbuf) + strlen(s) < sizeof(logbuf)); strcat(logbuf, s);
}
static void cst_puthex(unsigned int v, int width) {
    char tmp[32]; snprintf(tmp, sizeof(tmp), "0x%0*X", width, v); cst_puts(tmp);
}
static bios_error_t bios_pci_about(bios_pci_info_t *info) {
    memset(info, 0, sizeof(*info));
    info->cpu2pciCount = mode == 1 ? 0 : 2;
    info->pci2cpuCount = mode == 2 ? 0 : 2;
    return 0;
}
static bios_error_t bios_pci_aboutCPU2PCIWindow(int index, bios_pci_cpu2pci_info_t *out) {
    memset(out, 0, sizeof(*out));
    out->kind = bios_pci_cpu2pci_kind_MEMORY;
    out->cpuAddress = out->pciAddress = index == 0 ? I915_AMP_PFE_PCI_START : 0xFEF00000U;
    out->size = index == 0 ? I915_AMP_PFE_PCI_SIZE : 0x010E0000U;
    if (mode == 3 && index == 0) out->cpuAddress = 0x40000000U;
    if (mode == 4 && index == 1) out->pciAddress = 0x41FFFFFFU;
    if (mode == 5 && index == 1) { out->cpuAddress = 0xFFFFFF00U; out->size = 0x200U; }
    if (mode == 6 && index == 1) out->kind = 0;
    if (mode == 9 && index == 0) {
        out->cpuAddress = out->pciAddress =
            (I915_AMP_PFE_1060_OBSERVE || I915_GPU_1060_WINDOW) ?
                0x42000000U : 0x42400000U;
        out->size = 0xFEC00000U - out->cpuAddress;
    }
    if (mode == 10 && index == 1) {
        out->cpuAddress = out->pciAddress = 0x42000000U;
        out->size = 0x1000U;
    }
    return 0;
}
static bios_error_t bios_pci_aboutPCI2CPUWindow(int index, bios_pci_pci2cpu_info_t *out) {
    out->cpuAddress = out->pciAddress = index == 0 ? I915_AMP_PFE_PCI_START : 0xFEF00000U;
    out->size = index == 0 ? I915_AMP_PFE_PCI_SIZE : 0x010E0000U;
    if (mode == 7 && index == 0) out->size--;
    if (mode == 8 && index == 1) out->cpuAddress = 0x3FFFFFFFU;
    if (mode == 11 && index == 1) {
        out->cpuAddress = out->pciAddress = 0x42000000U;
        out->size = 0x1000U;
    }
    return 0;
}
static unsigned clamp(unsigned p_pci_start_) {
#include "i915_amp_pci_window.inc"
    return p_pci_start_;
}
"""
        cases = r"""
int main(void) {
    assert(clamp(0x40000000U) == I915_AMP_PFE_PCI_START);
    assert(clamp(I915_AMP_PFE_PCI_START) == I915_AMP_PFE_PCI_START);
    assert(clamp(0x48000000U) == 0x48000000U);
    assert(!cst_pci_window_ram_overlap(0x3FFFF000U, 0x1000U));
    assert(!cst_pci_window_ram_overlap(I915_AMP_PFE_PCI_START, 0x1000U));
    assert(cst_pci_window_ram_overlap(I915_AMP_PFE_PCI_START - 1U, 1));
    assert(cst_pci_window_ram_overlap(0xFFFFFF00U, 0x200U));
    for (mode = 0; mode <= 11; mode++) {
        int result;
        logbuf[0] = 0;
        result = cst_pci_window_observe_report();
        if (mode == 0 || ((mode == 10 || mode == 11) &&
                          !I915_AMP_PFE_1060_OBSERVE && !I915_GPU_1060_WINDOW)) {
            assert(result == 0 && strstr(logbuf, "COMPLETE"));
        } else {
            assert(result != 0 && strstr(logbuf, "ERROR") && !strstr(logbuf, "COMPLETE"));
        }
    }
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="pci-candidate-window-") as temp:
            cfile, binary = pathlib.Path(temp) / "test.c", pathlib.Path(temp) / "test"
            cfile.write_text(harness + (ROOT / "i915_pci_window_observe.inc").read_text() + cases)
            for flags in (
                    ["-DI915_AMP_PDE_OBSERVE=1", "-DI915_AMP_PFE_OBSERVE=1",
                     "-DI915_AMP_PFE_WINDOW_OBSERVE=1"],
                    ["-DI915_AMP_PDE_OBSERVE=1", "-DI915_AMP_PFE_OBSERVE=1",
                     "-DI915_AMP_PFE_WINDOW_OBSERVE=1",
                     "-DI915_AMP_PFE_1060_OBSERVE=1"],
                    ["-DI915_GPU_1060_WINDOW=1"]):
                subprocess.run([self.compiler, "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                                *flags, "-I", str(ROOT),
                                str(cfile), "-o", str(binary)], check=True)
                subprocess.run([str(binary)], check=True)
            cfile.write_text(
                '#include "i915_amp_pde_config.h"\n'
                'unsigned clamp(unsigned p_pci_start_) {\n'
                '#include "i915_amp_pci_window.inc"\n'
                'return p_pci_start_; }\n'
                '#ifndef FREESTANDING\n'
                'int main(void) { return clamp(0x40000000U) != 0x40000000U; }\n'
                '#endif\n')
            subprocess.run([self.compiler, "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
            for profile in (None, 0, 1):
                flags = (["-DI915_AMP_PDE_OBSERVE=1", "-DI915_AMP_PFE_OBSERVE=1",
                          "-DI915_AMP_PFE_WINDOW_OBSERVE=1",
                          f"-DI915_AMP_PFE_1060_OBSERVE={profile}"]
                         if profile is not None else [])
                subprocess.run([self.compiler, "-m32", "-ffreestanding", "-Wall",
                                "-Wextra", "-Werror", "-DFREESTANDING", "-I", str(ROOT),
                                *flags, "-c", str(cfile), "-o", str(binary) + ".o"],
                               check=True)
            subprocess.run([self.compiler, "-m32", "-ffreestanding", "-Wall",
                            "-Wextra", "-Werror", "-DFREESTANDING", "-I", str(ROOT),
                            "-DI915_GPU_1060_WINDOW=1", "-c", str(cfile),
                            "-o", str(binary) + ".o"], check=True)

    def test_pci_window_observation_and_failures(self):
        source = (ROOT / "acrn_device_test.c").read_text()
        main = source[source.index("EXPORT void acn_device_test_main("):]
        self.assertIn("cst_pci_window_observe_report();\n    return;", main)
        cpu = (ROOT / "cpu_speed_test.c").read_text()
        cpu = cpu[cpu.index("EXPORT void cpu_speed_test_main("):]
        self.assertLess(cpu.index("PCI window observation only"),
                        cpu.index("cst_clock_baseline();"))
        harness = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef int bios_int_t;
typedef int bios_error_t;
typedef struct { int accessible8, accessible16, accessible32, cpu2pciCount, pci2cpuCount; }
    bios_pci_info_t;
typedef struct { int kind, prefetchable; uint32_t pciAddress, cpuAddress, size, unassignedSize; }
    bios_pci_cpu2pci_info_t;
typedef struct { uint32_t pciAddress, cpuAddress, size; } bios_pci_pci2cpu_info_t;
enum { bios_error_OK = 0 };
static unsigned mode, c2p_calls, p2c_calls;
static char logbuf[8192];
static void cst_puts(const char *s) {
    assert(strlen(logbuf) + strlen(s) < sizeof(logbuf));
    strcat(logbuf, s);
}
static void cst_puthex(unsigned int v, int width) {
    char tmp[32]; snprintf(tmp, sizeof(tmp), "0x%0*X", width, v); cst_puts(tmp);
}
static bios_error_t bios_pci_about(bios_pci_info_t *info) {
    if (mode == 1) return -1;
    info->accessible8 = info->accessible16 = info->accessible32 = 1;
    info->cpu2pciCount = mode == 2 ? -1 : mode == 3 ? 17 : 2;
    info->pci2cpuCount = mode == 4 ? 17 : 1;
    return 0;
}
static bios_error_t bios_pci_aboutCPU2PCIWindow(int index, bios_pci_cpu2pci_info_t *out) {
    assert(index == (int)c2p_calls++);
    if (mode == 5 && index == 1) return -2;
    out->kind = index + 1; out->prefetchable = 0;
    out->pciAddress = out->cpuAddress = 0x40000000U + (unsigned)index;
    out->size = 0xbec00000U; out->unassignedSize = 0x1000U;
    return 0;
}
static bios_error_t bios_pci_aboutPCI2CPUWindow(int index, bios_pci_pci2cpu_info_t *out) {
    assert(index == (int)p2c_calls++);
    if (mode == 6) return -3;
    out->pciAddress = out->cpuAddress = 0x40000000U; out->size = 0xbec00000U;
    return 0;
}
"""
        cases = r"""
int main(void) {
    for (mode = 0; mode <= 6; mode++) {
        c2p_calls = p2c_calls = 0; logbuf[0] = 0;
        cst_pci_window_observe_report();
        assert(strstr(logbuf, "BEGIN; BIOS metadata only"));
        if (mode == 0) {
            assert(c2p_calls == 2 && p2c_calls == 1);
            assert(strstr(logbuf, "cpu2pci index=0x00000001"));
            assert(strstr(logbuf, "pci=0x40000000 cpu=0x40000000 size=0xBEC00000"));
            assert(strstr(logbuf, "COMPLETE; no ownership decision"));
        } else {
            assert(strstr(logbuf, "ERROR") && !strstr(logbuf, "COMPLETE"));
            if (mode <= 4) assert(!c2p_calls && !p2c_calls);
            if (mode == 5) assert(c2p_calls == 2 && !p2c_calls);
            if (mode == 6) assert(c2p_calls == 2 && p2c_calls == 1);
        }
    }
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="pci-window-") as temp:
            cfile, binary = pathlib.Path(temp) / "test.c", pathlib.Path(temp) / "test"
            cfile.write_text(harness + (ROOT / "i915_pci_window_observe.inc").read_text() + cases)
            subprocess.run([self.compiler, "-std=gnu89", "-Wall", "-Wextra",
                            "-Werror", str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_pfe_observation_and_failures(self):
        source = (ROOT / "i915_dma_cpu_page_os.inc").read_text()
        body = source[source.index("EXPORT ER _RefDmaPfe2("):]
        harness = r"""
#define _GNU_SOURCE
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/i915_dma_cpu_page.h>
#define E_OK 0
#define E_CTX -25
#define E_PAR -17
#define MA_WRITE 2
static I915_DMA_PFE_INFO *output;
static unsigned mode, locked, pinned, calls;
static int in_indp(void) { return mode == 1; }
static ER _ChkMempart(VP p, VP caller) {
    assert(p == output && caller == (VP)0x1234);
    return mode == 2 ? -70 : 0;
}
static void LockSEG(void) { assert(!locked); locked = 1; }
static void UnlockSEG(void) { assert(locked && !pinned); locked = 0; }
static unsigned getsvcenv(void) { return 7; }
static ER _ChkSpace(VP p, int len, unsigned access, unsigned env) {
    assert(locked && p == output && len == sizeof(*output));
    assert(access == MA_WRITE && env == 7);
    return mode == 3 ? -71 : 0;
}
static ER __LockSpace(VP p, int len) {
    assert(locked && p == output && len == sizeof(*output));
    if (mode == 4) return -72;
    pinned = 1;
    return 0;
}
static ER __UnlockSpace(VP p, int len) {
    assert(locked && pinned && p == output && len == sizeof(*output));
    pinned = 0;
    return mode == 5 ? -73 : 0;
}
static void *pfe(unsigned pfa) {
    unsigned page = pfa - 0x40000U;
    assert(locked && pinned && page == calls && page < I915_GPU_DMA_PAGES);
    calls++;
    return mode == 6 && (page == 0 || page == 1024 || page == I915_GPU_DMA_PAGES - 1U)
        ? (void *)1 : NULL;
}
#define PFAtoPFE(pfa) pfe(pfa)
"""
        cases = r"""
int main(void) {
    I915_DMA_PFE_INFO saved;
    static const int errors[] = {0, E_CTX, -70, -71, -72, -73, 0};
    output = mmap(NULL, 4096, PROT_READ | PROT_WRITE,
                  MAP_PRIVATE | MAP_ANONYMOUS | MAP_32BIT, -1, 0);
    assert(output != MAP_FAILED && (uintptr_t)output < 0x80000000U);
    for (mode = 0; mode < 7; mode++) {
        memset(output, 0xa5, sizeof(*output));
        saved = *output;
        calls = 0;
        assert(_RefDmaPfe2(output, (VP)0x1234) == errors[mode]);
        assert(!locked && !pinned);
        assert(calls == (mode == 0 || mode >= 5 ? I915_GPU_DMA_PAGES : 0U));
        if (mode >= 1 && mode <= 4)
            assert(!memcmp(output, &saved, sizeof(saved)));
        if (mode == 0 || mode == 6) {
            assert(output->version == 1 && output->observed == I915_GPU_DMA_PAGES);
            assert(output->managed == (mode == 6 ? 3U : 0U));
            assert(output->first_managed == (mode == 6 ? 0U : UINT32_MAX));
            assert(output->last_managed == (mode == 6 ? I915_GPU_DMA_PAGES - 1U : UINT32_MAX));
        }
    }
    mode = 0;
    assert(_RefDmaPfe2(NULL, NULL) == E_PAR);
    assert(_RefDmaPfe2((VP)0x80000001U, NULL) == E_PAR);
    assert(_RefDmaPfe2((VP)0xfffffffcU, NULL) == E_PAR);
    assert(munmap(output, 4096) == 0);
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-os-pfe-") as temp:
            directory = pathlib.Path(temp)
            self.prepare(directory)
            cfile, binary = directory / "test.c", directory / "test"
            cfile.write_text(harness + body + cases)
            for flags in ([], ["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1"],
                          ["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
                           "-DI915_GPU_TEXTURE_UPPER_PROBE=1", "-DI915_GPU_DMA32_PROBE=1"]):
                subprocess.run([self.compiler, "-std=gnu89", "-Wall", "-Wextra",
                                "-Werror", "-I", temp, *flags, str(cfile), "-o", str(binary)],
                               check=True)
                subprocess.run([str(binary)], check=True)

    def test_pfe_application_stops_before_gpu_on_error(self):
        source = r"""
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include "i915_gpu_drv.h"
#include "i915_tkernel_3d_lib.h"
#include "i915_dma_cpu_page.h"
static unsigned scenario, init_calls, probe_calls, errors, observations;
void cst_puts(const char *text) {
    if (strstr(text, "ERROR:")) errors++;
    if (strstr(text, "DMA_PFE_OBSERVATION_V1")) observations++;
}
ER i915_dma_pfe_ref(I915_DMA_PFE_INFO *info) {
    assert(!init_calls);
    probe_calls++;
    if (scenario == 1) return -70;
    memset(info, 0, sizeof(*info));
    info->version = scenario == 2 ? 2 : 1;
    info->observed = scenario == 3 ? 2047 : 2048;
    info->first_managed = UINT32_MAX;
    info->last_managed = UINT32_MAX;
    if (scenario == 4) {
        info->managed = 1;
        info->first_managed = info->last_managed = 2047;
    }
    if (scenario == 5) info->managed = 1;
    return 0;
}
void i915_gpu_drv_set_log(i915_gpu_log_fn fn) { assert(fn == cst_puts); }
int i915_gpu_drv_init(void) { init_calls++; return -99; }
int i915_tkernel_3d_transform_vertices(
    const struct i915_tkernel_3d_transform *m,
    const struct i915_tkernel_3d_camera_vertex *in,
    struct i915_tkernel_3d_camera_vertex *out, uint32_t n) {
    (void)m; (void)in; (void)out; (void)n; assert(0); return 0;
}
int i915_tkernel_3d_transform_model_view_vertices(
    const struct i915_tkernel_3d_transform *m,
    const struct i915_tkernel_3d_transform *v,
    const struct i915_tkernel_3d_camera_vertex *in,
    struct i915_tkernel_3d_camera_vertex *out, uint32_t n) {
    (void)v;
    return i915_tkernel_3d_transform_vertices(m, in, out, n);
}
int i915_gpu_drv_check_lifecycle(enum i915_gpu_lifecycle_operation op) {
    (void)op; assert(0); return 0;
}
int i915_tkernel_3d_camera_frame_session_begin(void) { assert(0); return 0; }
int i915_tkernel_3d_camera_frame_begin(void) { assert(0); return 0; }
int i915_tkernel_3d_camera_frame_draw(
    const struct i915_tkernel_3d_camera_vertex *v, uint32_t n,
    const uint16_t *idx, uint32_t count, uint32_t focal, uint32_t near_z) {
    (void)v; (void)n; (void)idx; (void)count; (void)focal; (void)near_z;
    assert(0); return 0;
}
int i915_tkernel_3d_camera_frame_end(void) { assert(0); return 0; }
int i915_tkernel_3d_camera_frame_session_end(void) { assert(0); return 0; }
int tk_dly_tsk(int ms) { (void)ms; assert(0); return 0; }
int acrn_3d_app_example_run(void);
int main(int argc, char **argv) {
    int result;
    assert(argc == 2);
    scenario = (unsigned)atoi(argv[1]);
    result = acrn_3d_app_example_run();
    assert(probe_calls == 1 && errors == 1);
    if (scenario == 0) {
        assert(result == -99 && init_calls == 1 && observations == 1);
    } else {
        assert(result != 0 && !init_calls);
        assert(observations == (scenario == 4));
    }
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-pfe-app-") as temp:
            directory = pathlib.Path(temp)
            self.prepare(directory)
            (directory / "tk/tkernel.h").write_text(
                "#include <tk/typedef.h>\n#define E_OK 0\nint tk_dly_tsk(int);\n")
            cfile, binary = directory / "test.c", directory / "test"
            cfile.write_text(source)
            for motion in (0, 1):
                subprocess.run(
                    [self.compiler, "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                     "-I", temp, "-I", str(ROOT),
                     "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
                     "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1",
                     "-DGPU_TEST_3D_DMA_PFE_OBSERVE=1",
                     "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION=%d" % motion,
                     str(cfile), str(ROOT / "acrn_3d_app_example.c"), "-o", str(binary)],
                    check=True)
                for scenario in range(6):
                    with self.subTest(motion=motion, scenario=scenario):
                        subprocess.run([str(binary), str(scenario)], check=True)

    def test_pfe_application_retained_lifecycle_preflight(self):
        source = r"""
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include "i915_gpu_drv.h"
#include "i915_tkernel_3d_lib.h"
#include "i915_dma_cpu_page.h"
static unsigned scenario, calls, checks, errors, completed, preflight;
void cst_puts(const char *text) {
    if (strstr(text, "ERROR:")) errors++;
    if (strstr(text, "RETAINED_LIFECYCLE_PREFLIGHT_V1")) preflight++;
    if (strstr(text, "TRANSFORM_V1: complete") ||
        strstr(text, "MODEL_VIEW_V2: complete")) completed++;
}
ER i915_dma_pfe_ref(I915_DMA_PFE_INFO *info) {
    memset(info, 0, sizeof(*info));
    info->version = 1; info->observed = 2048;
    info->first_managed = info->last_managed = UINT32_MAX;
    return 0;
}
void i915_gpu_drv_set_log(i915_gpu_log_fn fn) { assert(fn == cst_puts); }
int i915_gpu_drv_init(void) { return 0; }
int i915_tkernel_3d_transform_vertices(
    const struct i915_tkernel_3d_transform *m,
    const struct i915_tkernel_3d_camera_vertex *in,
    struct i915_tkernel_3d_camera_vertex *out, uint32_t n) {
    uint32_t i;
    (void)m;
    for (i = 0; i < n; i++) out[i] = in[i];
    return 0;
}
int i915_tkernel_3d_transform_model_view_vertices(
    const struct i915_tkernel_3d_transform *m,
    const struct i915_tkernel_3d_transform *v,
    const struct i915_tkernel_3d_camera_vertex *in,
    struct i915_tkernel_3d_camera_vertex *out, uint32_t n) {
    (void)v;
    return i915_tkernel_3d_transform_vertices(m, in, out, n);
}
int i915_gpu_drv_check_lifecycle(enum i915_gpu_lifecycle_operation op) {
    assert(calls == 1 && checks < 2);
    assert(op == (checks == 0 ? I915_GPU_LIFECYCLE_INIT : I915_GPU_LIFECYCLE_SHUTDOWN));
    checks++;
    if ((scenario == 1 && checks == 1) || (scenario == 2 && checks == 2))
        return scenario == 1 ? 0 : I915_GPU_ERR_LOCK;
    return I915_GPU_ENGINE_ERR_BUSY;
}
int i915_tkernel_3d_camera_frame_session_begin(void) { return 0; }
int i915_tkernel_3d_camera_frame_begin(void) { return 0; }
int i915_tkernel_3d_camera_frame_draw(
    const struct i915_tkernel_3d_camera_vertex *v, uint32_t n,
    const uint16_t *idx, uint32_t count, uint32_t focal, uint32_t near_z) {
    (void)v; (void)n; (void)idx; (void)count; (void)focal; (void)near_z;
    return 0;
}
int i915_tkernel_3d_camera_frame_end(void) { return 0; }
int i915_tkernel_3d_camera_frame_session_end(void) { calls++; return 0; }
int tk_dly_tsk(int ms) {
    assert(ms == (GPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION ? 1000 : 5000));
    return 0;
}
int acrn_3d_app_example_run(void);
int main(int argc, char **argv) {
    int result;
    assert(argc == 2);
    scenario = (unsigned)atoi(argv[1]);
    result = acrn_3d_app_example_run();
    assert(calls == 1 && checks == 2);
    if (scenario == 0) {
        assert(result == 0 && !errors && preflight == 1 && completed == 1);
    } else {
        assert(result == I915_GPU_ENGINE_ERR_STATE && errors == 1);
        assert(!preflight && !completed);
    }
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-pfe-preflight-") as temp:
            directory = pathlib.Path(temp)
            self.prepare(directory)
            (directory / "tk/tkernel.h").write_text(
                "#include <tk/typedef.h>\n#define E_OK 0\nint tk_dly_tsk(int);\n")
            cfile, binary = directory / "test.c", directory / "test"
            cfile.write_text(source)
            for motion in (0, 1):
                subprocess.run(
                    [self.compiler, "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                     "-I", temp, "-I", str(ROOT),
                     "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
                     "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1",
                     "-DGPU_TEST_3D_DMA_PFE_OBSERVE=1",
                     "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION=%d" % motion,
                     str(cfile), str(ROOT / "acrn_3d_app_example.c"), "-o", str(binary)],
                    check=True)
                for scenario in range(3):
                    with self.subTest(motion=motion, scenario=scenario):
                        subprocess.run([str(binary), str(scenario)], check=True)

    def test_pfe_selector_requires_application(self):
        source = '#include "i915_tkernel_3d_config.h"\n'
        base = [self.compiler, "-E", "-x", "c", "-I", str(ROOT), "-"]
        for flags, expected in (
            ([], True),
            (["-DGPU_TEST_3D_DMA_PFE_OBSERVE=1"], False),
            (["-DGPU_TEST_3D_DMA_PFE_OBSERVE=2"], False),
            (["-DGPU_TEST_3D_DMA_PFE_OBSERVE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1"], True),
            (["-DGPU_TEST_3D_DMA_PFE_OBSERVE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT_PROBE=1"], True),
        ):
            result = subprocess.run(base[:-1] + flags + base[-1:],
                                    input=source, text=True, capture_output=True)
            self.assertEqual(result.returncode == 0, expected, result.stderr)

    def test_cpu_page_selector_requires_application(self):
        source = '#include "i915_tkernel_3d_config.h"\n'
        base = [self.compiler, "-E", "-x", "c", "-I", str(ROOT), "-"]
        app = ["-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
               "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1"]
        for flags, expected in (
            ([], True),
            (["-DGPU_TEST_3D_DMA_CPU_PAGE_OBSERVE=1"], False),
            (["-DGPU_TEST_3D_DMA_CPU_PAGE_OBSERVE=2"] + app, False),
            (["-DGPU_TEST_3D_DMA_CPU_PAGE_OBSERVE=1"] + app, True),
            (["-DGPU_TEST_3D_DMA_CPU_PAGE_OBSERVE=1",
              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT_PROBE=1"], True),
        ):
            result = subprocess.run(base[:-1] + flags + base[-1:],
                                    input=source, text=True, capture_output=True)
            self.assertEqual(result.returncode == 0, expected, result.stderr)

    def test_gpu_1060_mesh_profile_guards(self):
        source = (ROOT / "acrn_device_test.c").read_text()
        start = source.index("#if I915_GPU_1060_WINDOW && !GPU_TEST_3D_RCS_TEXTURE_APP_INPUT")
        end = source.index('#include "i915_dma_pfe_validation.h"', start)
        guard = '#include "i915_tkernel_3d_config.h"\n' + source[start:end] + "#endif\n"
        mesh = ["-DGPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT_PROBE=1"]
        pfe = "-DGPU_TEST_3D_DMA_PFE_OBSERVE=1"
        cpu = "-DGPU_TEST_3D_DMA_CPU_PAGE_OBSERVE=1"
        texture = ["-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=8",
                   "-DGPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1"]
        for flags, expected in (
            ([], False), (texture, True), (mesh, False),
            (mesh + [pfe], False), (mesh + [cpu], False),
            (mesh + [pfe, cpu], True),
            (texture + mesh + [pfe, cpu], False),
            (["-DGPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE=1", pfe, cpu], False),
            (texture + ["-DI915_GPU_DMA16_PROBE=1"], True),
            (mesh + [pfe, cpu, "-DI915_GPU_DMA16_PROBE=1"], False),
        ):
            result = subprocess.run(
                [self.compiler, "-E", "-x", "c", "-I", str(ROOT),
                 "-DI915_GPU_1060_WINDOW=1", *flags, "-"],
                input=guard, text=True, capture_output=True)
            self.assertEqual(result.returncode == 0, expected, result.stderr)

    def test_gpu_1060_mesh_pfe_preflight(self):
        source = (ROOT / "acrn_device_test.c").read_text()
        start = source.index("static int cst_gpu_1060_mesh_pfe_check(void)")
        end = source.index("\n}\n", start) + 2
        harness = r"""
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "i915_dma_pfe_validation.h"
#define E_OK 0
static int scenario, errors;
static void cst_puts(const char *text) {
    if (strstr(text, "ERROR")) errors++;
}
ER i915_dma_pfe_ref(I915_DMA_PFE_INFO *info) {
    memset(info, 0, sizeof(*info));
    info->version = 1U;
    info->observed = 2048U;
    info->first_managed = UINT32_MAX;
    info->last_managed = UINT32_MAX;
    if (scenario == 1) return -1;
    if (scenario == 2) info->observed--;
    if (scenario == 3) {
        info->managed = 1U;
        info->first_managed = info->last_managed = 0U;
    }
    return E_OK;
}
"""
        cases = r"""
int main(void) {
    for (scenario = 0; scenario < 4; scenario++) {
        errors = 0;
        assert((cst_gpu_1060_mesh_pfe_check() == 0) == (scenario == 0));
        assert(errors == (scenario != 0));
    }
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-1060-mesh-pfe-") as temp:
            directory = pathlib.Path(temp)
            self.prepare(directory)
            cfile, binary = directory / "test.c", directory / "test"
            cfile.write_text(harness + source[start:end] + cases)
            subprocess.run([self.compiler, "-std=gnu89", "-Wall", "-Wextra",
                            "-Werror", "-I", temp, "-I", str(ROOT),
                            str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_pfe_validation_rejects_mismatched_profile_and_invalid_range(self):
        source = r"""
#include <assert.h>
#include <stdint.h>
#include "i915_dma_pfe_validation.h"
int main(void) {
    I915_DMA_PFE_INFO info = {1U, I915_GPU_DMA_PAGES, 0U, UINT32_MAX, UINT32_MAX};
    assert(i915_dma_pfe_info_valid(&info));
    info.observed = I915_GPU_DMA32_PROBE ? 4096U : I915_GPU_DMA16_PROBE ? 2048U : 4096U;
    assert(!i915_dma_pfe_info_valid(&info));
    info.observed = I915_GPU_DMA_PAGES;
    info.managed = 1U;
    info.first_managed = info.last_managed = I915_GPU_DMA_PAGES - 1U;
    assert(i915_dma_pfe_info_valid(&info));
    info.last_managed = I915_GPU_DMA_PAGES;
    assert(!i915_dma_pfe_info_valid(&info));
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-16m-pfe-validation-") as temp:
            directory = pathlib.Path(temp)
            self.prepare(directory)
            cfile, binary = directory / "test.c", directory / "test"
            cfile.write_text(source)
            for flags in ([], ["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1"],
                          ["-DI915_GPU_1060_WINDOW=1", "-DI915_GPU_DMA16_PROBE=1",
                           "-DI915_GPU_TEXTURE_UPPER_PROBE=1", "-DI915_GPU_DMA32_PROBE=1"]):
                subprocess.run([self.compiler, "-std=gnu89", "-Wall", "-Wextra",
                                "-Werror", "-I", temp, "-I", str(ROOT), *flags,
                                str(cfile), "-o", str(binary)], check=True)
                subprocess.run([str(binary)], check=True)

    def test_gpu_1060_mesh_repeats_previously_verified_frame_count(self):
        source = (ROOT / "acrn_gpu_direct_test.c").read_text()
        start = source.index("static int acrn_gpu_camera_frame_probe(void)")
        end = source.index("\n}\n", start) + 2
        harness = r"""
#include <assert.h>
#include <stdint.h>
#include <string.h>
#define GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT 1
#define GPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED 1
#define I915_GPU_ENGINE_ERR_PARAM -1
#define I915_GPU_ENGINE_ERR_STATE -2
#define I915_GPU_ENGINE_ERR_OS -3
#define E_OK 0
struct i915_tkernel_3d_camera_vertex { int x, y, z; unsigned color; };
static unsigned pending, frames, full_frames, rejected;
static void cst_puts(const char *text) { (void)text; }
static int tk_dly_tsk(int ms) { assert(ms == 5000); return 0; }
static int i915_tkernel_3d_camera_frame_session_begin(void) { return 0; }
static int i915_tkernel_3d_camera_frame_session_end(void) { return 0; }
static int i915_tkernel_3d_camera_frame_begin(void) { pending = 0; return 0; }
static int i915_tkernel_3d_camera_frame_draw(
    const struct i915_tkernel_3d_camera_vertex *v, unsigned nv,
    const uint16_t *idx, unsigned count, unsigned a, unsigned b) {
    (void)v; (void)nv; (void)idx; (void)a; (void)b;
    if (pending + count > 3U * 1024U) {
        rejected++;
        return I915_GPU_ENGINE_ERR_PARAM;
    }
    pending += count;
    return 0;
}
static int i915_tkernel_3d_camera_frame_end(void) {
    frames++;
    if (pending == 3U * 1024U) full_frames++;
    return 0;
}
"""
        cases = r"""
int main(void) {
    assert(acrn_gpu_camera_frame_probe() == 0);
    assert(frames == (I915_GPU_1060_WINDOW ? 4U : 6U));
    assert(full_frames == (I915_GPU_1060_WINDOW ? 2U : 4U));
    assert(rejected == 2U);
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-1060-mesh-frames-") as temp:
            cfile, binary = pathlib.Path(temp) / "test.c", pathlib.Path(temp) / "test"
            cfile.write_text(harness + source[start:end] + cases)
            for profile in (0, 1):
                subprocess.run([self.compiler, "-std=gnu89", "-Wall", "-Wextra",
                                "-Werror", f"-DI915_GPU_1060_WINDOW={profile}",
                                str(cfile), "-o", str(binary)], check=True)
                subprocess.run([str(binary)], check=True)

    def test_i386_consumer_compiles_with_bounded_stack(self):
        source = (ROOT / "i915_gpu_engine.c").read_text()
        start = source.index("static int gpu_engine_observe_dma_cpu_pages(")
        end = source.index("\n}\n#endif", start) + 2
        consumer = source[start:end]
        with tempfile.TemporaryDirectory(prefix="i915-os-dma-consumer-") as temp:
            directory = pathlib.Path(temp)
            self.prepare(directory)
            cfile = directory / "consumer.c"
            cfile.write_text("""
#include <stdint.h>
#include <i915_dma_cpu_page.h>
#define E_OK 0
#define GPU_TEST_PAGE_SIZE 4096U
#define I915_GPU_ENGINE_ACRN_DMA_BASE 0x40000000U
#define I915_GPU_ENGINE_ERR_OS -2
#define I915_GPU_ENGINE_ERR_STATE -3
static void gpu_engine_log_hex(const char *label, uint32_t value) {
    (void)label;
    (void)value;
}
static void gpu_log(const char *message) { (void)message; }
""" + consumer + """
int check_dma_cpu_pages(void *mapped) {
    return gpu_engine_observe_dma_cpu_pages(mapped);
}
""")
            subprocess.run([self.compiler, "-m32", "-std=gnu89", "-ffreestanding",
                            "-fno-pic", "-Wall", "-Wextra", "-Werror",
                            "-Wframe-larger-than=1024", "-I", temp, "-I", str(ROOT),
                            "-c", str(cfile), "-o", str(directory / "consumer.o")],
                           check=True)

    def test_svc_packet_and_i386_abi(self):
        with tempfile.TemporaryDirectory(prefix="i915-os-svc-") as temp:
            directory = pathlib.Path(temp)
            self.prepare(directory)
            (directory / "sys/svc.h").write_text("""
static INT test_caller;
#define GET_CALLER_ADDRESS() test_caller
extern INT call_svc_tk(const void *, INT, INT);
""")
            (directory / "sys/svc/fnsegment.h").write_text(
                "#define SEG_REFDMACPUPAGE2_FN 0x30230411U\n"
                "#define SEG_REFDMAPFE2_FN 0x30240211U\n"
                "#define SEG_REFAMPCANDIDATEPDE2_FN 0x30250311U\n"
                "#define SEG_REFCANDIDATEPFE2_FN 0x30260311U\n")
            (directory / "sys/svc/ifsegment.h").write_text("""
#include <sys/i915_dma_cpu_page.h>
#include <sys/svc/fnsegment.h>
typedef struct {
    VP alias;
    UINT page;
    I915_DMA_CPU_PAGEINFO *info;
    VP caller;
} SEG_REFDMACPUPAGE2_PARA;
typedef struct {
    I915_DMA_PFE_INFO *info;
    VP caller;
} SEG_REFDMAPFE2_PARA;
#if I915_AMP_PDE_OBSERVE
typedef struct {
    UINT index;
    I915_AMP_PDE_INFO *info;
    VP caller;
} SEG_REFAMPCANDIDATEPDE2_PARA;
#endif
#if I915_AMP_PFE_OBSERVE
typedef struct {
    UINT index;
    I915_DMA_PFE_INFO *info;
    VP caller;
} SEG_REFCANDIDATEPFE2_PARA;
#endif
""")
            cfile, binary = directory / "test.c", directory / "test"
            client = ("#define GPU_TEST_3D_DMA_PFE_OBSERVE 1\n"
                      "#define I915_AMP_PDE_OBSERVE 1\n"
                      "#define I915_AMP_PFE_OBSERVE 1\n") + (
                ROOT / "i915_dma_cpu_page_svc.c").read_text()
            cfile.write_text(
                client + r"""
#include <assert.h>
static INT service_result;
INT call_svc_tk(const void *raw, INT function, INT origin) {
    assert(origin == test_caller);
    if (function == SEG_REFDMACPUPAGE2_FN) {
        const SEG_REFDMACPUPAGE2_PARA *packet = raw;
        assert(packet->alias == (VP)0x80000000U && packet->page == 2047);
        assert(packet->info == (VP)0x70000000U);
        assert(packet->caller == (VP)(uintptr_t)(uint32_t)test_caller);
    } else if (function == SEG_REFDMAPFE2_FN) {
        const SEG_REFDMAPFE2_PARA *packet = raw;
        assert(packet->info == (VP)0x70000000U);
        assert(packet->caller == (VP)(uintptr_t)(uint32_t)test_caller);
    } else if (function == SEG_REFAMPCANDIDATEPDE2_FN) {
        const SEG_REFAMPCANDIDATEPDE2_PARA *packet = raw;
        assert(packet->index == 7 && packet->info == (VP)0x70000000U);
        assert(packet->caller == (VP)(uintptr_t)(uint32_t)test_caller);
    } else {
        const SEG_REFCANDIDATEPFE2_PARA *packet = raw;
        assert(function == SEG_REFCANDIDATEPFE2_FN);
        assert(packet->index == 7 && packet->info == (VP)0x70000000U);
        assert(packet->caller == (VP)(uintptr_t)(uint32_t)test_caller);
    }
    return service_result;
}
int main(void) {
    test_caller = 0x1234;
    assert(i915_dma_cpu_page_ref((VP)0x80000000U, 2047, (VP)0x70000000U) == 0);
    test_caller = (INT)0xf1234567U;
    service_result = -77;
    assert(i915_dma_cpu_page_ref((VP)0x80000000U, 2047, (VP)0x70000000U) == -77);
    assert(i915_dma_pfe_ref((VP)0x70000000U) == -77);
    assert(i915_amp_candidate_pde_ref(7, (VP)0x70000000U) == -77);
    assert(i915_candidate_pfe_ref(7, (VP)0x70000000U) == -77);
    return 0;
}
""")
            subprocess.run([self.compiler, "-std=gnu89", "-Wall", "-Wextra",
                            "-Werror", "-I", temp, str(cfile), "-o", str(binary)],
                           check=True)
            subprocess.run([str(binary)], check=True)
            cfile.write_text(
                client + """
typedef char report_size[(sizeof(I915_DMA_CPU_PAGEINFO) == 44) ? 1 : -1];
typedef char packet_size[(sizeof(SEG_REFDMACPUPAGE2_PARA) == 16) ? 1 : -1];
typedef char pfe_size[(sizeof(I915_DMA_PFE_INFO) == 20) ? 1 : -1];
typedef char pfe_packet_size[(sizeof(SEG_REFDMAPFE2_PARA) == 8) ? 1 : -1];
typedef char amp_packet_size[(sizeof(SEG_REFAMPCANDIDATEPDE2_PARA) == 12) ? 1 : -1];
typedef char candidate_pfe_packet_size[(sizeof(SEG_REFCANDIDATEPFE2_PARA) == 12) ? 1 : -1];
""")
            subprocess.run([self.compiler, "-m32", "-std=gnu89", "-ffreestanding",
                            "-fno-pic", "-Wall", "-Wextra", "-Werror", "-I", temp,
                            "-c", str(cfile), "-o", str(directory / "test.o")],
                           check=True)
            symbols = subprocess.check_output(
                ["nm", "-u", str(directory / "test.o")], text=True)
            self.assertEqual({line.split()[-1] for line in symbols.splitlines()},
                             {"call_svc_tk"})
            (directory / "sys/segment.h").write_text(
                "#include <sys/i915_dma_cpu_page.h>\n")
            entry = (ROOT / "acrn_gpu_direct_test.c").read_text()
            cfile.write_text(entry[:entry.index('#include "acrn_gpu_direct_test.h"')])
            for preset, app in ((0, False), (1, False), (2, False), (0, True)):
                app_flags = (["-DGPU_TEST_3D_DMA_CPU_PAGE_OBSERVE=1",
                              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1",
                              "-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1"]
                             if app else [])
                subprocess.run(
                    [self.compiler, "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                     f"-DGPU_TEST_3D_CONTEXT_TEST={preset}"] + app_flags + ["-I", temp,
                     "-I", str(ROOT), "-c", str(cfile),
                     "-o", str(directory / "entry.o")], check=True)
                symbols = subprocess.check_output(
                    ["nm", "--defined-only", str(directory / "entry.o")],
                    text=True)
                self.assertEqual(
                    sum(line.split()[-1] == "i915_dma_cpu_page_ref"
                        for line in symbols.splitlines()), int(preset != 0 or app))

    def test_complete_i386_provider_compiles(self):
        declarations = r"""
#include <sys/i915_dma_cpu_page.h>
#define NULL ((void *)0)
#define E_OK 0
#define E_PAR -17
#define E_CTX -25
#define E_NOSPT -9
#define E_MACV -26
#define MA_WRITE 2
typedef struct { UW w; } PDE;
typedef struct { UW w; } PTE;
extern struct { BOOL (*isLogical)(UW); unsigned pagesize;
                UW (*toPhysicalAddress)(UW); } MInfo;
extern PDE *UATB;
extern UW MaxLSID;
extern void *memset(void *, int, unsigned);
extern void *memcpy(void *, const void *, unsigned);
extern ER _ChkMempart(VP, VP);
extern void LockSEG(void);
extern void UnlockSEG(void);
extern ER _ChkSpace(VP, INT, UINT, UINT);
extern ER __LockSpace(VP, INT);
extern ER __UnlockSpace(VP, INT);
extern UINT getsvcenv(void);
extern UW CurrentLSID(void);
extern VP GetUATB_lsid(UW);
extern PDE *GetPDE(VP, VP, ER *);
extern PTE *PFAtoLADR(UW);
extern void *test_pfe(UW);
#define PFAtoPFE(pfa) test_pfe(pfa)
extern INT segmgr_spinlock;
extern INT mock_spin(INT *);
extern void mock_unspin(INT *, INT);
#define SMP_SPIN_LOCKINT(p) mock_spin(p);
#define SMP_SPIN_UNLOCKINT(p, sr) mock_unspin(p, sr);
#define PTBL_NUM(address) (((uintptr_t)(address) >> 12) & 1023U)
"""
        with tempfile.TemporaryDirectory(prefix="i915-os-i386-") as temp:
            directory = pathlib.Path(temp)
            self.prepare(directory)
            cfile = directory / "provider.c"
            cfile.write_text(declarations +
                             (ROOT / "i915_dma_cpu_page_os.inc").read_text() + """
#if defined(I915_AMP_PDE_OBSERVE) && I915_AMP_PDE_OBSERVE
typedef char amp_pde_info_size[(sizeof(I915_AMP_PDE_INFO) == 32) ? 1 : -1];
#endif
""")
            for enabled, pfe_enabled in ((False, False), (True, False), (True, True)):
                flags = (["-DI915_AMP_PDE_OBSERVE=1"] if enabled else [])
                if pfe_enabled:
                    flags.append("-DI915_AMP_PFE_OBSERVE=1")
                obj = directory / "provider.o"
                subprocess.run([self.compiler, "-m32", "-std=gnu89", "-ffreestanding",
                                "-fno-pic", "-O2", "-Wall", "-Wextra", "-Werror"] +
                               flags + ["-I", temp, "-c", str(cfile),
                                        "-o", str(obj)], check=True)
                symbols = subprocess.check_output(
                    ["nm", "--defined-only", str(obj)], text=True)
                self.assertEqual("_RefAmpCandidatePde2" in symbols, enabled)
                self.assertEqual("_RefCandidatePfe2" in symbols, pfe_enabled)

    def test_application_mapping_observation_gate(self):
        source = (ROOT / "i915_gpu_engine.c").read_text()
        start = source.index("static int gpu_engine_map_dma_cpu(")
        start = source.index("#if GPU_TEST_3D_RCS_STORE_ENTRY", start)
        end = source.index("\n#else\n    if (cpu_base != NULL)", start)
        branch = source[start:end] + "\n#endif\n"
        harness = r"""
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#define GPU_TEST_3D_RCS_STORE_ENTRY 1
#define GPU_TEST_3D_CONTEXT_TEST 0
#define GPU_TEST_PAGE_SIZE 4096U
#define I915_GPU_ENGINE_ACRN_DMA_BASE 0x40000000U
#define I915_GPU_ENGINE_ACRN_DMA_BYTES 0x800000U
#define I915_GPU_ENGINE_ERR_OS -7
#define I915_GPU_ENGINE_ERR_STATE -2
#define E_OK 0
#define MM_USER 1
#define MM_READ 2
#define MM_WRITE 4
static int gpu_engine_dma_mapping_retained, gpu_engine_dma_mapping_verified;
static int gpu_engine_staged_valid;
static void *gpu_engine_dma_mapping_alias;
static unsigned maps, pages, observations;
static int fail_observation;
static void gpu_log(const char *text) { (void)text; }
static void gpu_engine_log_hex(const char *label, uint32_t value) {
    (void)label; (void)value;
}
static int MapMemory(void *physical, unsigned bytes, int attr, void **mapped) {
    assert((uintptr_t)physical == 0x40000000U && bytes == 0x800000U);
    assert(attr == (MM_USER | MM_READ | MM_WRITE));
    assert(gpu_engine_dma_mapping_retained);
    maps++;
    *mapped = (void *)0x80000000U;
    return 0;
}
static int CnvPhysicalAddr(void *address, unsigned bytes, void **physical) {
    assert(bytes == 4096U && (uintptr_t)address == 0x80000000U + pages * 4096U);
    *physical = (void *)(uintptr_t)(0x40000000U + pages * 4096U);
    pages++;
    return 4096;
}
#if GPU_TEST_3D_DMA_CPU_PAGE_OBSERVE
static int gpu_engine_observe_dma_cpu_pages(void *mapped) {
    assert(mapped == (void *)0x80000000U && pages == 2048U);
    observations++;
    return fail_observation ? I915_GPU_ENGINE_ERR_OS : 0;
}
#endif
static int gpu_engine_map_dma_cpu(volatile uint8_t **cpu_base) {
    uint32_t i;
""" + branch + r"""
    return I915_GPU_ENGINE_ERR_STATE;
}
int main(void) {
    volatile uint8_t *base = (void *)1;
    int result;
    fail_observation = 1;
    result = gpu_engine_map_dma_cpu(&base);
#if GPU_TEST_3D_DMA_CPU_PAGE_OBSERVE
    assert(result == I915_GPU_ENGINE_ERR_OS && base == (void *)1);
    assert(observations == 1 && gpu_engine_staged_valid);
    assert(!gpu_engine_dma_mapping_verified);
#else
    assert(result == 0 && base == (void *)0x80000000U);
    assert(observations == 0 && !gpu_engine_staged_valid);
    assert(gpu_engine_dma_mapping_verified);
#endif
    assert(maps == 1 && pages == 2048 && gpu_engine_dma_mapping_retained);
    assert(gpu_engine_dma_mapping_alias == (void *)0x80000000U);
    assert(gpu_engine_map_dma_cpu(&base) == I915_GPU_ENGINE_ERR_STATE);
    assert(maps == 1 && observations == GPU_TEST_3D_DMA_CPU_PAGE_OBSERVE);
#if GPU_TEST_3D_DMA_CPU_PAGE_OBSERVE
    gpu_engine_dma_mapping_retained = gpu_engine_staged_valid = 0;
    maps = pages = observations = 0;
    fail_observation = 0;
    assert(gpu_engine_map_dma_cpu(&base) == 0);
    assert(base == (void *)0x80000000U && observations == 1);
    assert(gpu_engine_dma_mapping_retained && gpu_engine_dma_mapping_verified);
#endif
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-dma-app-gate-") as temp:
            cfile = pathlib.Path(temp) / "mapping.c"
            binary = pathlib.Path(temp) / "mapping"
            cfile.write_text(harness)
            for enabled in (0, 1):
                subprocess.run([self.compiler, "-std=gnu89", "-Wall", "-Wextra",
                                "-Werror", f"-DGPU_TEST_3D_DMA_CPU_PAGE_OBSERVE={enabled}",
                                str(cfile), "-o", str(binary)], check=True)
                subprocess.run([str(binary)], check=True)

    def test_consumer_observes_every_page_and_fails_closed(self):
        source = (ROOT / "i915_gpu_engine.c").read_text()
        start = source.index("static int gpu_engine_observe_dma_cpu_pages(")
        end = source.index("\n#endif\n\nstatic int gpu_engine_map_dma_cpu(", start)
        helper = source[start:end]
        engine = source[source.index("static int gpu_engine_map_dma_cpu("):]
        map_end = engine.index("\n}", engine.index("if (cpu_base != NULL)"))
        mapping = engine[:map_end]
        self.assertIn("#if GPU_TEST_3D_CONTEXT_TEST || GPU_TEST_3D_DMA_CPU_PAGE_OBSERVE",
                      source[start - 140:start])
        self.assertLess(mapping.index("CnvPhysicalAddr("),
                        mapping.index("gpu_engine_observe_dma_cpu_pages(mapped)"))
        self.assertLess(mapping.index("gpu_engine_observe_dma_cpu_pages(mapped)"),
                        mapping.index("*cpu_base = mapped"))

        harness = r"""
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include <sys/i915_dma_cpu_page.h>
#define E_OK 0
#define GPU_TEST_PAGE_SIZE 4096U
#define I915_GPU_ENGINE_ACRN_DMA_BASE 0x40000000U
#define I915_GPU_ENGINE_ERR_OS -7
#define I915_GPU_ENGINE_ERR_STATE -2
static unsigned calls, markers, fields, errors;
static unsigned fail_page = 0xffffffffU, corrupt_page = 0xffffffffU;
static unsigned inconsistent_page = 0xffffffffU;
static char labels[32][80];
static uint32_t values[32];
static void gpu_log(const char *text) {
    if (strstr(text, "DMA_CPU_PAGE_OBSERVATION_V1:")) markers++;
}
static void gpu_engine_log_hex(const char *label, uint32_t value) {
    if (strstr(label, "failed") || strstr(label, "invalid") ||
        strstr(label, "inconsistent")) errors++;
    assert(fields < 32U);
    strncpy(labels[fields], label, sizeof(labels[fields]) - 1U);
    values[fields++] = value;
}
int i915_dma_cpu_page_ref(void *alias, unsigned page,
                           I915_DMA_CPU_PAGEINFO *info) {
    unsigned selector;
    assert(alias == (void *)(uintptr_t)0x80000000U);
    assert(page == calls && page < 2048U);
    calls++;
    if (page == fail_page) return -77;
    memset(info, 0, sizeof(*info));
    selector = page % 8U;
    info->version = 1U;
    info->virtual_address = (uint32_t)(uintptr_t)alias + page * 4096U;
    info->physical_address = 0x40000000U + page * 4096U;
    info->logical_space = 42U;
    info->cr0 = 0x80010033U;
    info->cr3 = page == inconsistent_page ? 0x02873000U : 0x02872000U;
    info->cr4 = 0x98U;
    info->pat_low = 0x00070406U;
    info->pat_high = 1U;
    info->pde = page < 1024U ? 0x1007U : 0x2007U;
    info->pte = info->physical_address | 0x67U |
        ((selector & 1U) << 3) | ((selector & 2U) << 3) |
        ((selector & 4U) << 5);
    if (page == corrupt_page) info->physical_address ^= 0x1000U;
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="i915-dma-consumer-") as temp:
            directory = pathlib.Path(temp)
            self.prepare(directory)
            cfile, binary = directory / "consumer.c", directory / "consumer"
            cases = r"""
int main(void) {
    unsigned i;
    calls = markers = fields = errors = 0;
    assert(gpu_engine_observe_dma_cpu_pages((void *)0x80000000U) == 0);
    assert(calls == 2048U && markers == 1U && fields == 23U && !errors);
    assert(values[0] == 2048U && values[1] == 42U);
    for (i = 15U; i < 23U; i++) assert(values[i] == 256U);

    calls = markers = fields = errors = 0;
    fail_page = 1024U;
    assert(gpu_engine_observe_dma_cpu_pages((void *)0x80000000U) ==
           I915_GPU_ENGINE_ERR_OS);
    assert(calls == 1025U && !markers && fields == 2U && errors == 1U);

    calls = markers = fields = errors = 0;
    fail_page = 0xffffffffU;
    corrupt_page = 2047U;
    assert(gpu_engine_observe_dma_cpu_pages((void *)0x80000000U) ==
           I915_GPU_ENGINE_ERR_STATE);
    assert(calls == 2048U && !markers && fields == 1U && errors == 1U);

    calls = markers = fields = errors = 0;
    corrupt_page = 0xffffffffU;
    inconsistent_page = 1024U;
    assert(gpu_engine_observe_dma_cpu_pages((void *)0x80000000U) ==
           I915_GPU_ENGINE_ERR_STATE);
    assert(calls == 1025U && !markers && fields == 1U && errors == 1U);
    return 0;
}
"""
            cfile.write_text(harness + helper + cases)
            subprocess.run([self.compiler, "-std=gnu89", "-Wall", "-Wextra",
                            "-Werror", "-I", temp, str(cfile), "-o", str(binary)],
                           check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
