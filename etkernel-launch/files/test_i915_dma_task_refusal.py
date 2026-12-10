"""Exercise the cross-task diagnostic using deterministic kernel scheduling."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent


class DmaTaskRefusalTest(unittest.TestCase):
    def test_wait_ordering_and_fail_closed_cleanup(self):
        source = (ROOT / "acrn_gpu_direct_test.c").read_text()
        entry = source[source.index("static ID gpu_test_dma_waiter;"):
                       source.index("static int gpu_test_dma_journal_refusal(")]
        self.assertNotIn("tk_ter_tsk", entry)
        self.assertNotIn("ggtt_discard", entry)
        journal = source[source.index("static int gpu_test_dma_journal_refusal("):
                         source.index("/* Run only after the display")]
        self.assertLess(journal.index("gpu_test_dma_task_refusal()"),
                        journal.index("if (dma[i] != backup[i])"))
        self.assertLess(journal.index("i915_gpu_engine_ggtt_verify()"),
                        journal.index("PASS: DMA helper waited"))
        types = r'''
#include <stdint.h>
#include <stddef.h>
#include "i915_gpu_engine.h"
typedef int ID;
typedef int INT;
typedef uint32_t RELTIM;
typedef void (*FP)(void);
typedef struct { unsigned tskatr; FP task; int itskpri, stksz; } T_CTSK;
typedef struct { unsigned tskstat, tskwait; ID wid; int tskpri; } T_RTSK;
#define E_OK 0
#define TSK_SELF 0
#define TTS_WAI 4U
#define TTS_DMT 16U
#define TTW_MTX 128U
#define TA_HLNG 1U
#define TA_RNG0 0U
'''
        harness = r'''
#include <assert.h>
#include <string.h>
enum {
    OK, SELF_QUERY_FAIL, CREATE_FAIL, START_FAIL, WAIT_QUERY_FAIL,
    WAIT_DELAY_FAIL, WRONG_MUTEX, WRONG_WAIT, NO_LOCK,
    NEVER_WAIT, BAD_RESULT, COMPLETION_QUERY_FAIL, COMPLETION_DELAY_FAIL,
    STALLED_HELPER, RELOCK_FAIL, DELETE_FAIL, PREVIOUS_HELPER,
    NO_MUTEX, WRONG_OWNER, NESTED_LOCK, START_DELETE_FAIL, DELAYED_WAIT,
    DELAYED_COMPLETION
};
static int scenario, depth, released, created, started, deleted, transfers;
static unsigned state, wait_queries, completion_queries, errors, delays;
static ID gpu_lock_id = 7, gpu_lock_owner = 1;
static uint32_t gpu_lock_depth = 1;
static FP task;
static void cst_puts(const char *s) {
    if (strstr(s, "ERROR:")) errors++;
    assert(!strstr(s, "PASS:"));
}
static ID tk_get_tid(void) { return 1; }
static int tk_ref_tsk(ID id, T_RTSK *r) {
    memset(r, 0, sizeof(*r));
    if (id == TSK_SELF) {
        if (scenario == SELF_QUERY_FAIL) return -1;
        r->tskpri = 10;
        return 0;
    }
    assert(id == 11 && created && started);
    if (!released) {
        wait_queries++;
        if (scenario == WAIT_QUERY_FAIL) return -1;
        if (scenario == DELAYED_WAIT && wait_queries == 3) state = TTS_WAI;
    } else {
        completion_queries++;
        if (scenario == COMPLETION_QUERY_FAIL) return -1;
        if (scenario == DELAYED_COMPLETION && completion_queries == 3)
            ((void (*)(INT, void *))task)(0, NULL);
    }
    r->tskstat = state;
    if (state == TTS_WAI) {
        r->tskwait = scenario == WRONG_WAIT ? 1U : TTW_MTX;
        r->wid = scenario == WRONG_MUTEX ? 8 : gpu_lock_id;
    }
    return 0;
}
static ID tk_cre_tsk(const T_CTSK *c) {
    assert(depth == 1 && !released);
    assert(c->itskpri == 10 && c->stksz == 0x2000);
    assert(c->tskatr == (TA_HLNG | TA_RNG0));
    if (scenario == CREATE_FAIL) return -1;
    created++;
    task = c->task;
    return 11;
}
static int tk_sta_tsk(ID id, INT code) {
    assert(id == 11 && code == 0 && depth == 1);
    if (scenario == START_FAIL || scenario == START_DELETE_FAIL) return -1;
    started++;
    state = TTS_WAI;
    if (scenario == NEVER_WAIT || scenario == DELAYED_WAIT ||
        scenario == WAIT_DELAY_FAIL) state = 2;
    if (scenario == NO_LOCK)
        ((void (*)(INT, void *))task)(0, NULL);
    return 0;
}
static void tk_ext_tsk(void) { state = TTS_DMT; }
int i915_gpu_engine_execute_dma_transfer(void) {
    assert(released || scenario == NO_LOCK);
    assert(depth == 0 || scenario == NO_LOCK);
    transfers++;
    return scenario == BAD_RESULT ? 0 : I915_GPU_ENGINE_ERR_BUSY;
}
static void i915_gpu_drv_unlock(void) {
    assert(depth == 1 && !released);
    depth = 0;
    gpu_lock_depth = 0;
    gpu_lock_owner = 0;
    released++;
    if (state != TTS_DMT && scenario != STALLED_HELPER &&
        scenario != COMPLETION_DELAY_FAIL && scenario != DELAYED_COMPLETION)
        ((void (*)(INT, void *))task)(0, NULL);
}
static int i915_gpu_drv_lock(void) {
    assert(released && state == TTS_DMT && depth == 0);
    if (scenario == RELOCK_FAIL) return -1;
    depth = 1;
    gpu_lock_depth = 1;
    gpu_lock_owner = 1;
    return 0;
}
static int tk_dly_tsk(RELTIM delay) {
    assert(delay == 10U);
    delays++;
    if ((!released && scenario == WAIT_DELAY_FAIL) ||
        (released && scenario == COMPLETION_DELAY_FAIL)) return -1;
    return 0;
}
static int tk_del_tsk(ID id) {
    assert(id == 11 && created && depth == 1);
    assert(!started || state == TTS_DMT);
    if (scenario == DELETE_FAIL || scenario == START_DELETE_FAIL) return -1;
    deleted++;
    return 0;
}
'''
        cases = r'''
int main(void) {
    for (scenario = OK; scenario <= DELAYED_COMPLETION; scenario++) {
        depth = 1;
        gpu_lock_id = scenario == NO_MUTEX ? 0 : 7;
        gpu_lock_owner = scenario == WRONG_OWNER ? 2 : 1;
        gpu_lock_depth = scenario == NESTED_LOCK ? 2U : 1U;
        gpu_test_dma_waiter = scenario == PREVIOUS_HELPER ? 11 : 0;
        released = created = started = deleted = transfers = 0;
        state = wait_queries = completion_queries = errors = delays = 0;
        int result = gpu_test_dma_task_refusal();
        if (scenario == OK || scenario == DELAYED_WAIT ||
            scenario == DELAYED_COMPLETION) {
            assert(result == 0 && errors == 0 && depth == 1 && released == 1);
            assert(created == 1 && started == 1 && deleted == 1 &&
                   transfers == 1 && gpu_test_dma_waiter == 0);
        } else {
            assert(result != 0 && errors > 0);
        }
        if (scenario == SELF_QUERY_FAIL || scenario == CREATE_FAIL ||
            (scenario >= PREVIOUS_HELPER && scenario <= NESTED_LOCK))
            assert(!created && !released && depth == 1);
        if (scenario == START_FAIL || scenario == START_DELETE_FAIL)
            assert(!started && !released && depth == 1);
        if (scenario == START_FAIL) assert(deleted == 1);
        if (scenario == START_DELETE_FAIL) assert(gpu_test_dma_waiter == 11);
        if (scenario == COMPLETION_QUERY_FAIL ||
            scenario == COMPLETION_DELAY_FAIL || scenario == STALLED_HELPER ||
            scenario == RELOCK_FAIL) {
            assert(depth == 0 && deleted == 0 && gpu_test_dma_waiter == 11);
        }
        if (scenario == DELETE_FAIL)
            assert(depth == 1 && deleted == 0 && gpu_test_dma_waiter == 11);
        if (scenario == STALLED_HELPER)
            assert(completion_queries == 3000 && transfers == 0);
        if (scenario == NEVER_WAIT)
            assert(wait_queries == 100 && transfers == 1 && deleted == 1);
        if (scenario == DELAYED_WAIT) assert(wait_queries == 3);
        if (scenario == DELAYED_COMPLETION) assert(completion_queries == 3);
    }
    return 0;
}
'''
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "Host C compiler required")
        with tempfile.TemporaryDirectory(prefix="i915-dma-task-") as tmp:
            cfile = pathlib.Path(tmp) / "task.c"
            binary = pathlib.Path(tmp) / "task"
            cfile.write_text(types + harness + entry + cases)
            subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
            prototypes = r'''
extern ID gpu_lock_id, gpu_lock_owner;
extern uint32_t gpu_lock_depth;
void *memset(void *, int, size_t);
void cst_puts(const char *);
ID tk_get_tid(void);
int tk_ref_tsk(ID, T_RTSK *);
ID tk_cre_tsk(const T_CTSK *);
int tk_sta_tsk(ID, INT);
void tk_ext_tsk(void);
int tk_del_tsk(ID);
int tk_dly_tsk(RELTIM);
int i915_gpu_drv_lock(void);
void i915_gpu_drv_unlock(void);
'''
            cfile.write_text(types + prototypes + entry + r'''
int test_task_refusal_entry(void) { return gpu_test_dma_task_refusal(); }
''')
            subprocess.run(
                [compiler, "-m32", "-ffreestanding", "-std=c99", "-O2",
                 "-Wall", "-Wextra", "-Werror", "-Wframe-larger-than=1024",
                 "-I", str(ROOT), "-c", str(cfile), "-o", str(binary) + ".o"],
                check=True)


if __name__ == "__main__":
    unittest.main()
