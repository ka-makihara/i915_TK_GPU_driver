/*
 * cpu_speed_test.c -- CPU Speed & RT Characteristics for eT-Kernel/x86
 *
 * Call cpu_speed_test_main() from a T-Kernel task (e.g. from usermain).
 * Results are written to COM1 serial.
 *
 * Measurements
 *   [1] CPU clock frequency   (TSC, 3-round calibration via tk_get_tim)
 *   [2] tk_dly_tsk(1ms) wakeup latency   (percentiles: p50/p95/p99/max)
 *   [3] Cyclic handler firing jitter      (tk_cre_cyc 1ms, inter-arrival)
 *   [4] Alarm handler one-shot latency    (tk_cre_alm, setup-to-fire)
 *   [5] Task context switch time          (semaphore ping-pong, percentiles)
 *   [6] Task creation / deletion cost
 *   [7] Computation performance           (ALU 32/64, FPU float/double, Matrix 4x4/8x8)
 *   [9] Optional linear framebuffer read/write (1024x768)
 *
 * Priority notes:
 *   CST_CALLER_PRI : priority of the task that calls cpu_speed_test_main()
 *   CST_HELPER_PRI : helper task priority -- must be LOWER number (higher)
 *                    than CST_CALLER_PRI so it preempts immediately.
 */

#include "cpu_speed_test.h"

#if !CST_CLOCK_BASELINE_ONLY && !CST_RT_BASELINE_ONLY && !I915_AMP_PDE_OBSERVE && \
    !CST_PCI_OBSERVE && !CST_PCI_WINDOW_OBSERVE && \
    !defined(CST_ENABLE_I915_TRANSFER_TEST)
#define CST_ENABLE_I915_TRANSFER_TEST
#endif

#include <basic.h>
#include <tk/tkernel.h>
#include <tm/tmonitor.h>
#include <string.h>
#ifdef CST_ENABLE_I915_TRANSFER_TEST
#include "i915_gpu_drv.h"
#include "acrn_gpu_direct_test.h"
#endif

#include <OS_IF/os_api.h>

#define ACRN

/* ------------------------------------------------------------------ */
/* Tuning parameters                                                    */
/* ------------------------------------------------------------------ */

#define CST_CALLER_PRI   100   /* adjust to match your task's priority  */
#define CST_HELPER_PRI    80   /* must be < CST_CALLER_PRI              */

#define CST_CAL_ROUNDS     3   /* TSC calibration rounds (each 200 ms)  */
#define CST_DLY_LOOPS    200   /* tk_dly_tsk latency samples            */
#define CST_CYC_LOOPS    200   /* cyclic handler firing samples         */
#define CST_ALM_LOOPS     50   /* alarm handler latency samples         */
#define CST_CTX_LOOPS    500   /* context-switch round-trips            */
#define CST_CREAT_LOOPS  100   /* task creation/deletion iterations     */

#define CST_CYC_PERIOD_MS  1   /* cyclic handler period [ms]            */
#define CST_ALM_DELAY_MS   5   /* alarm delay per shot [ms]             */
#define CST_FB_WIDTH    1024
#define CST_FB_HEIGHT    768
#define CST_FB_LOOPS      10

/* ------------------------------------------------------------------ */
/* COM1 serial output                                                   */
/* ------------------------------------------------------------------ */

extern int tm_printf(const char *format, ...);

/* DIAG: instrumentation added in bios_pc_pit_timer.c / bios_i386_localtimer.c
 * to identify which timer device (PIT channel-0 vs LAPIC timer) is actually
 * opened/armed by the T-Kernel system tick (timer.c: timer_start()). */
extern unsigned int g_diag_pcpit_open_count;
extern unsigned int g_diag_pcpit_clock;
extern unsigned int g_diag_pcpit_counter;
extern unsigned int g_diag_pcpit_cyclic;
extern unsigned int g_diag_lapict_open_count;
extern unsigned int g_diag_lapict_clock;
extern unsigned int g_diag_lapict_counter;
extern unsigned int g_diag_lapict_divisor;
extern unsigned int g_diag_lapict_cyclic;

static inline void cst_outb(unsigned short port, unsigned char val)
{
    __asm__ __volatile__("outb %0, %1" : : "a"(val), "Nd"(port));
}
static inline unsigned char cst_inb(unsigned short port)
{
    unsigned char v;
    __asm__ __volatile__("inb %1, %0" : "=a"(v) : "Nd"(port));
    return v;
}
static inline void cst_outl(unsigned short port, unsigned int val)
{
    __asm__ __volatile__("outl %0, %1" : : "a"(val), "Nd"(port));
}
static inline unsigned int cst_inl(unsigned short port)
{
    unsigned int v;
    __asm__ __volatile__("inl %1, %0" : "=a"(v) : "Nd"(port));
    return v;
}
static void cst_putc(char c)
{
#ifdef ACRN
    int timeout = 100000;
    while (((cst_inb(0x3FD) & 0x20) == 0) && (--timeout > 0)) {}
    cst_outb(0x3F8, (unsigned char)c);
#else
	tm_printf("%c", c);
#endif
}
static void cst_puts(const char *s)
{
#ifdef ACRN
    while (*s) { cst_putc(*s++); }
#else
    tm_printf("%s", s);
#endif
}
static void cst_putu64(unsigned long long v)
{
    char buf[22];
    int i = (int)sizeof(buf) - 1;
    buf[i] = '\0';

    if (v == 0ULL) { cst_putc('0'); return; }
    while (v > 0ULL && i > 0) {
        buf[--i] = (char)('0' + (int)(v % 10ULL));
        v /= 10ULL;
    }
    cst_puts(&buf[i]);
}
static void cst_report(const char *label, unsigned long long val, const char *unit)
{
    cst_puts("  ");
    cst_puts(label);
    cst_puts(": ");
    cst_putu64(val);
    if (unit[0]) { cst_puts(" "); cst_puts(unit); }
    cst_puts("\r\n");
}

static void cst_puthex(unsigned int val, int digits)
{
    static const char hex[] = "0123456789ABCDEF";
    int shift;

    cst_puts("0x");
    for (shift = (digits - 1) * 4; shift >= 0; shift -= 4) {
        cst_putc(hex[(val >> shift) & 0x0fU]);
    }
}

static void cst_report_timer_open_diag(void)
{
    cst_puts("[0] Timer device open() diagnostics:\r\n");
    cst_report("  PCPIT  open_count", g_diag_pcpit_open_count, "");
    cst_report("  PCPIT  clock",      g_diag_pcpit_clock, "Hz");
    cst_report("  PCPIT  counter",    g_diag_pcpit_counter, "");
    cst_report("  PCPIT  cyclic",     g_diag_pcpit_cyclic, "");
    cst_report("  LAPICT open_count", g_diag_lapict_open_count, "");
    cst_report("  LAPICT clock",      g_diag_lapict_clock, "Hz");
    cst_report("  LAPICT counter",    g_diag_lapict_counter, "");
    cst_report("  LAPICT divisor",    g_diag_lapict_divisor, "");
    cst_report("  LAPICT cyclic",     g_diag_lapict_cyclic, "");
}

/* ------------------------------------------------------------------ */
/* RDTSC                                                                */
/* ------------------------------------------------------------------ */

static inline unsigned long long cst_rdtsc(void)
{
    unsigned int lo, hi;
    __asm__ __volatile__("rdtsc" : "=a"(lo), "=d"(hi));
    return ((unsigned long long)hi << 32) | (unsigned long long)lo;
}

/* ------------------------------------------------------------------ */
/* CPUID -- hardware-reported ground truth, independent of any OS/PIT   */
/* timer calibration. Used to sanity-check the RDTSC-based frequency    */
/* calibration above (cst_calibrate_tsc), which relies on tk_dly_tsk()/ */
/* tk_get_tim() as its time reference and can be skewed if eT-Kernel's  */
/* own system tick (bios.c calculateLoopCountPer64us) is mis-calibrated */
/* under ACRN's virtualized timer overhead.                             */
/* ------------------------------------------------------------------ */

static inline void cst_cpuid(unsigned int leaf, unsigned int subleaf,
                              unsigned int *eax, unsigned int *ebx,
                              unsigned int *ecx, unsigned int *edx)
{
    __asm__ __volatile__("cpuid"
        : "=a"(*eax), "=b"(*ebx), "=c"(*ecx), "=d"(*edx)
        : "a"(leaf), "c"(subleaf));
}

/* Print CPUID leaf 0x16 (Processor Frequency Information): Base/Max/Bus
 * frequencies in MHz, as reported directly by the CPU itself. Falls
 * back to a "not supported" message on CPUs without leaf 0x16 (pre-
 * Skylake or virtualized CPUID passthrough that caps the max leaf). */
static void cst_report_cpuid_freq(void)
{
    unsigned int max_leaf, ebx_unused, ecx_unused, edx_unused;
    unsigned int base_mhz, max_mhz, bus_mhz;

    cst_cpuid(0x0, 0, &max_leaf, &ebx_unused, &ecx_unused, &edx_unused);

    cst_puts("[1] CPUID leaf 0x16 (hardware-reported frequency) ...\r\n");
    if (max_leaf < 0x16) {
        cst_puts("  CPUID leaf 0x16 not supported by this CPU\r\n");
        return;
    }

    cst_cpuid(0x16, 0, &base_mhz, &max_mhz, &bus_mhz, &edx_unused);

    cst_report("  CPUID Base freq", (unsigned long long)base_mhz, "MHz");
    cst_report("  CPUID Max  freq", (unsigned long long)max_mhz,  "MHz");
    cst_report("  CPUID Bus  freq", (unsigned long long)bus_mhz,  "MHz");
}

/* Measure how fast eT-Kernel's internal system tick (tk_get_tim /
 * tk_dly_tsk) runs relative to real wall-clock time, using the CPUID
 * leaf 0x16 Base frequency (hardware ground truth, NOT derived from
 * the system tick) as the real-time reference for RDTSC.
 *
 * If the system tick runs at the correct rate, os_ms == real_ms and
 * ratio == 1.0. A ratio of ~2.0 means the OS clock is running twice
 * as fast as real time (i.e. tk_dly_tsk(n)/tk_slp_tsk(n) sleeps only
 * n/2 ms of real time), which is exactly the earlier finding of the
 * TSC calibration reporting ~half of the real 2000 MHz base clock.
 *
 * The reported "suggested I386_LOCAL_TIMER_CLOCK" multiplies the
 * *current* build-time constant (see _i386.cfg, currently 83333000)
 * by this same ratio: since the LAPIC timer's initial count is
 * computed as desired_period * ASSUMED_CLOCK, and the real period
 * actually obtained is (desired_period * ASSUMED_CLOCK / REAL_CLOCK),
 * an OS clock that runs `ratio` times too fast means REAL_CLOCK =
 * ASSUMED_CLOCK / ratio, so ASSUMED_CLOCK must be *multiplied* by
 * `ratio` to correct it. */
#define CST_DRIFT_DLY_MS   2000UL  /* 2s per round, for precision */
#define CST_DRIFT_ROUNDS   3

static void cst_measure_os_clock_drift(void)
{
    unsigned int max_leaf, base_mhz, ebx_u, ecx_u, edx_u;
    unsigned long long real_hz;
    unsigned long long os_ms_total = 0ULL, real_ms_total = 0ULL;
    int r;

    cst_cpuid(0x0, 0, &max_leaf, &ebx_u, &ecx_u, &edx_u);
    if (max_leaf < 0x16) {
        cst_puts("[1c] OS clock drift check skipped (no CPUID leaf 0x16)\r\n");
        return;
    }
    cst_cpuid(0x16, 0, &base_mhz, &ebx_u, &ecx_u, &edx_u);
    real_hz = (unsigned long long)base_mhz * 1000000ULL;

    cst_puts("[1c] Measuring OS clock drift vs CPUID-based real time ...\r\n");

    for (r = 0; r < CST_DRIFT_ROUNDS; r++) {
        SYSTIM t0, t1;
        unsigned long long c0, c1, os_ms, real_ms;

        tk_get_tim(&t0);
        c0 = cst_rdtsc();
        tk_dly_tsk(CST_DRIFT_DLY_MS);
        c1 = cst_rdtsc();
        tk_get_tim(&t1);

        os_ms = (unsigned long long)((UW)t1.lo - (UW)t0.lo);
        real_ms = (c1 - c0) * 1000ULL / real_hz;

        os_ms_total += os_ms;
        real_ms_total += real_ms;
    }

    cst_report("  OS elapsed  (tk_get_tim)", os_ms_total, "ms");
    cst_report("  Real elapsed(TSC@CPUID base)", real_ms_total, "ms");

    if (real_ms_total != 0ULL) {
        unsigned long long ratio_x1000 = (os_ms_total * 1000ULL) / real_ms_total;
        unsigned long long suggested_clock =
            (83333000ULL * ratio_x1000) / 1000ULL;

        cst_report("  drift ratio x1000 (os/real)", ratio_x1000, "");
        cst_report("  suggested I386_LOCAL_TIMER_CLOCK", suggested_clock, "Hz");
    }
}

/* Directly count real PIT-driven timer ISR firings (timer_handler_impl
 * in timer.c, via cst_diag_timer_isr_count) over a TSC-timed real
 * interval, bypassing current_time/tk_get_tim() entirely. This tells
 * us definitively whether the PIT interrupt (IRQ0, channel 0 = the
 * actual system tick source per timer_channel default) is firing at
 * the expected rate (1 per timer_period ms) or some other rate (e.g.
 * ~2x too fast, which would fully explain the earlier OS-clock-drift
 * finding without invoking any LAPIC-timer-related explanation, since
 * the LAPIC local timer is confirmed dead code in this configuration
 * -- timer_channel stays at its default 0 = PIT). */
extern volatile UW cst_diag_timer_isr_count;

#if CST_CLOCK_BASELINE_ONLY
static void cst_clock_baseline(void)
{
    unsigned int sample;
    ER err;

    cst_puts("[V2_CLOCK] BEGIN samples=61 interval_ms=10000\r\n");
    cst_report_timer_open_diag();
    cst_report_cpuid_freq();
    for (sample = 0U; sample <= 60U; sample++) {
        SYSTIM now;
        unsigned long long ticks;
        UW isr;

        err = tk_get_tim(&now);
        if (err < E_OK) {
            cst_puts("[V2_CLOCK] ERROR: tk_get_tim failed\r\n");
            return;
        }
        ticks = cst_rdtsc();
        isr = cst_diag_timer_isr_count;
        cst_puts("[V2_CLOCK] SAMPLE seq=");
        cst_putu64(sample);
        cst_puts(" os_ms=");
        cst_putu64((UW)now.lo);
        cst_puts(" tsc=");
        cst_putu64(ticks);
        cst_puts(" isr=");
        cst_putu64(isr);
        cst_puts("\r\n");
        if (sample == 60U)
            break;
        err = tk_dly_tsk(10000);
        if (err < E_OK) {
            cst_puts("[V2_CLOCK] ERROR: tk_dly_tsk failed\r\n");
            return;
        }
    }
    cst_puts("[V2_CLOCK] END samples=61; no RT deadline verdict\r\n");
}
#endif

static void cst_measure_pit_isr_rate(void)
{
    unsigned int max_leaf, base_mhz, ebx_u, ecx_u, edx_u;
    unsigned long long real_hz;
    unsigned long long c0, c1, real_ms;
    UW isr0, isr1, isr_delta;
    unsigned long long expected_isr;

    cst_cpuid(0x0, 0, &max_leaf, &ebx_u, &ecx_u, &edx_u);
    if (max_leaf < 0x16) {
        cst_puts("[1d] PIT ISR rate check skipped (no CPUID leaf 0x16)\r\n");
        return;
    }
    cst_cpuid(0x16, 0, &base_mhz, &ebx_u, &ecx_u, &edx_u);
    real_hz = (unsigned long long)base_mhz * 1000000ULL;

    cst_puts("[1d] Measuring real PIT ISR firing rate (TSC-timed) ...\r\n");

    isr0 = cst_diag_timer_isr_count;
    c0 = cst_rdtsc();
    tk_dly_tsk(CST_DRIFT_DLY_MS);
    c1 = cst_rdtsc();
    isr1 = cst_diag_timer_isr_count;

    isr_delta = isr1 - isr0;
    real_ms = (c1 - c0) * 1000ULL / real_hz;
    /* timer_period is assumed 1ms/tick (standard eT-Kernel tick) */
    expected_isr = real_ms;

    cst_report("  ISR firings observed", (unsigned long long)isr_delta, "");
    cst_report("  Real elapsed(TSC@CPUID base)", real_ms, "ms");
    cst_report("  expected firings (1/ms)", expected_isr, "");
    if (real_ms != 0ULL) {
        unsigned long long isr_rate_x1000 =
            ((unsigned long long)isr_delta * 1000ULL) / real_ms;
        cst_report("  ISR rate x1000 (per real ms)", isr_rate_x1000, "");
    }
}

/* ------------------------------------------------------------------ */
/* Percentile helpers                                                   */
/*   Simple insertion sort -- N is small (<=500), so O(N^2) is fine.  */
/* ------------------------------------------------------------------ */

static void cst_sort(unsigned long long *a, int n)
{
    int i, j;
    for (i = 1; i < n; i++) {
        unsigned long long key = a[i];
        for (j = i - 1; j >= 0 && a[j] > key; j--)
            a[j + 1] = a[j];
        a[j + 1] = key;
    }
}

/* Return percentile value (p in 0..100) from sorted array */
static unsigned long long cst_pct(const unsigned long long *sorted, int n, int p)
{
    int idx = (n * p) / 100;
    if (idx >= n) idx = n - 1;
    return sorted[idx];
}

static void cst_print_pct(const char *label,
                           unsigned long long *buf, int n,
                           const char *unit)
{
    unsigned long long tmp[CST_CTX_LOOPS]; /* enough for all uses */
    int copy_n = (n <= CST_CTX_LOOPS) ? n : CST_CTX_LOOPS;
    unsigned long long min_v, max_v;
    int i;

    for (i = 0; i < copy_n; i++) tmp[i] = buf[i];
    cst_sort(tmp, copy_n);

    min_v = tmp[0];
    max_v = tmp[copy_n - 1];

    cst_puts(label);
    cst_puts("\r\n");
    cst_report("  samples", (unsigned long long)copy_n, "");
    cst_report("  min    ", min_v,                       unit);
    cst_report("  p50    ", cst_pct(tmp, copy_n, 50),   unit);
    cst_report("  p95    ", cst_pct(tmp, copy_n, 95),   unit);
    cst_report("  p99    ", cst_pct(tmp, copy_n, 99),   unit);
    cst_report("  max    ", max_v,                       unit);
}

/* ------------------------------------------------------------------ */
/* [1] TSC frequency calibration                                        */
/*   CST_CAL_ROUNDS rounds x 200 ms each, take average.                */
/* ------------------------------------------------------------------ */

static unsigned long long cst_calibrate_tsc(void)
{
    unsigned long long total_hz = 0ULL;
    int r;

    for (r = 0; r < CST_CAL_ROUNDS; r++) {
        SYSTIM t0, t1;
        unsigned long long c0, c1, elapsed_ms;

        tk_get_tim(&t0);
        c0 = cst_rdtsc();
        tk_dly_tsk(200);
        c1 = cst_rdtsc();
        tk_get_tim(&t1);

        elapsed_ms = (unsigned long long)((UW)t1.lo - (UW)t0.lo);
        if (elapsed_ms == 0ULL) elapsed_ms = 200ULL;

        total_hz += (c1 - c0) * 1000ULL / elapsed_ms;
    }
    return total_hz / (unsigned long long)CST_CAL_ROUNDS;
}

/* ------------------------------------------------------------------ */
/* [2] tk_dly_tsk(1ms) wakeup latency                                  */
/* ------------------------------------------------------------------ */

static unsigned long long cst_dly_samples[CST_DLY_LOOPS];

static void cst_measure_dly(unsigned long long tsc_hz)
{
    int i;
    for (i = 0; i < CST_DLY_LOOPS; i++) {
        unsigned long long c0, c1, ticks, actual_ns;
        c0 = cst_rdtsc();
        tk_dly_tsk(1);
        c1 = cst_rdtsc();
        ticks     = c1 - c0;
        actual_ns = ticks * 1000000000ULL / tsc_hz;
        /* latency = overshoot beyond 1 ms */
        cst_dly_samples[i] = (actual_ns > 1000000ULL)
                            ? (actual_ns - 1000000ULL) : 0ULL;
    }
    cst_print_pct("[2] tk_dly_tsk(1ms) wakeup latency",
                  cst_dly_samples, CST_DLY_LOOPS, "ns");
}

/* ------------------------------------------------------------------ */
/* [3] Cyclic handler firing jitter                                     */
/*   Measure inter-arrival intervals of a 1ms cyclic handler.          */
/*   Jitter = |actual_interval - expected_interval|                    */
/* ------------------------------------------------------------------ */

static volatile unsigned long long cst_cyc_tsc[CST_CYC_LOOPS + 1];
static volatile INT cst_cyc_count = 0;

LOCAL void cst_cyc_handler(VP exinf)
{
    INT idx = cst_cyc_count;
    if (idx <= CST_CYC_LOOPS) {
        cst_cyc_tsc[idx] = cst_rdtsc();
        cst_cyc_count = idx + 1;
    }
    (void)exinf;
}

static unsigned long long cst_cyc_jitter[CST_CYC_LOOPS];

static void cst_measure_cyc(unsigned long long tsc_hz, int disable_hlt)
{
    T_CCYC ccyc;
    ID     cycid;
    unsigned long long expected_ticks;
    int    n, i;

    /* DIAG: optionally disable idle-time HLT (tk_set_pow/TPW_DISLOWPOW) to
     * see if avoiding the HLT-triggered VM-exit/VM-entry round trip removes
     * the cyclic handler jitter tail observed under ACRN. */
    if (disable_hlt) {
        (void)tk_set_pow(TPW_DISLOWPOW);
    }

    memset(&ccyc, 0, sizeof(ccyc));
    ccyc.cycatr = TA_HLNG;
    ccyc.cychdr = (FP)cst_cyc_handler;
    ccyc.cyctim = (RELTIM)CST_CYC_PERIOD_MS;
    ccyc.cycphs = (RELTIM)0;
    memcpy(ccyc.dsname, "CSTC", 4);

    cst_cyc_count = 0;
    cycid = tk_cre_cyc(&ccyc);
    if (cycid < E_OK) {
        cst_puts("[3] ERROR: tk_cre_cyc failed\r\n");
        if (disable_hlt) { (void)tk_set_pow(TPW_ENALOWPOW); }
        return;
    }

    tk_sta_cyc(cycid);

    /* Wait for all samples (budget: CYC_LOOPS * period + 100ms margin) */
    tk_dly_tsk((RELTIM)(CST_CYC_LOOPS * CST_CYC_PERIOD_MS + 100));

    tk_stp_cyc(cycid);
    tk_del_cyc(cycid);

    if (disable_hlt) {
        (void)tk_set_pow(TPW_ENALOWPOW);
    }

    n = (int)cst_cyc_count - 1; /* number of intervals */
    if (n <= 0) {
        cst_puts("[3] ERROR: no cyclic samples collected\r\n");
        return;
    }
    if (n > CST_CYC_LOOPS) n = CST_CYC_LOOPS;

    expected_ticks = tsc_hz * (unsigned long long)CST_CYC_PERIOD_MS / 1000ULL;

    for (i = 0; i < n; i++) {
        unsigned long long interval = cst_cyc_tsc[i + 1] - cst_cyc_tsc[i];
        unsigned long long diff;
        /* absolute deviation from expected interval, in ns */
        diff = (interval > expected_ticks)
             ? (interval - expected_ticks)
             : (expected_ticks - interval);
        cst_cyc_jitter[i] = diff * 1000000000ULL / tsc_hz;
    }

    cst_print_pct(disable_hlt
                  ? "[3b] Cyclic handler firing jitter (1ms period, HLT DISABLED)"
                  : "[3] Cyclic handler firing jitter (1ms period)",
                  cst_cyc_jitter, n, "ns");
}

/* ------------------------------------------------------------------ */
/* [4] Alarm handler one-shot latency                                  */
/*   Measure time from tk_sta_alm() call to handler execution.         */
/* ------------------------------------------------------------------ */

static volatile unsigned long long cst_alm_fire_tsc = 0ULL;
static volatile INT cst_alm_fired = 0;
static unsigned long long cst_alm_samples[CST_ALM_LOOPS];

LOCAL void cst_alm_handler(VP exinf)
{
    cst_alm_fire_tsc = cst_rdtsc();
    cst_alm_fired    = 1;
    (void)exinf;
}

static void cst_measure_alm(unsigned long long tsc_hz)
{
    T_CALM calm;
    ID     almid;
    int    i;

    memset(&calm, 0, sizeof(calm));
    calm.almatr = TA_HLNG;
    calm.almhdr = (FP)cst_alm_handler;
    memcpy(calm.dsname, "CSTA", 4);

    almid = tk_cre_alm(&calm);
    if (almid < E_OK) {
        cst_puts("[4] ERROR: tk_cre_alm failed\r\n");
        return;
    }

    for (i = 0; i < CST_ALM_LOOPS; i++) {
        unsigned long long c_set, c_fire, lat_ns;
        int timeout;

        cst_alm_fired = 0;

        c_set = cst_rdtsc();
        tk_sta_alm(almid, (RELTIM)CST_ALM_DELAY_MS);

        /* Busy-wait until handler fires (avoid tk_dly_tsk sleeping past it) */
        timeout = 10000000;
        while (!cst_alm_fired && --timeout > 0) {
            __asm__ __volatile__("pause");
        }
        c_fire = cst_alm_fire_tsc;

        if (!cst_alm_fired || c_fire <= c_set) {
            /* timeout -- store 0 as sentinel */
            cst_alm_samples[i] = 0ULL;
            continue;
        }

        lat_ns = (c_fire - c_set) * 1000000000ULL / tsc_hz;
        /* subtract requested delay to get overshoot */
        cst_alm_samples[i] = (lat_ns > (unsigned long long)CST_ALM_DELAY_MS * 1000000ULL)
                            ? (lat_ns - (unsigned long long)CST_ALM_DELAY_MS * 1000000ULL)
                            : 0ULL;

        tk_dly_tsk(1); /* brief gap between shots */
    }

    tk_del_alm(almid);

    cst_print_pct("[4] Alarm handler overshoot latency",
                  cst_alm_samples, CST_ALM_LOOPS, "ns");
}

/* ------------------------------------------------------------------ */
/* [5] Task context switch (semaphore ping-pong)                       */
/* ------------------------------------------------------------------ */

static ID cst_sem_ab  = (ID)-1;
static ID cst_sem_ba  = (ID)-1;
static volatile INT cst_helper_stop = 0;

LOCAL void cst_helper_task(INT stacd, VP exinf)
{
    (void)stacd; (void)exinf;
    for (;;) {
        ER er = tk_wai_sem(cst_sem_ab, 1, 2000); /* 2s timeout */
        if (er < E_OK) {
            if (cst_helper_stop) break;
            continue;
        }
        tk_sig_sem(cst_sem_ba, 1);
        if (cst_helper_stop) break;
    }
    tk_exd_tsk();
}

static unsigned long long cst_ctx_samples[CST_CTX_LOOPS];

static void cst_measure_ctx(unsigned long long tsc_hz)
{
    T_CSEM csem;
    T_CTSK ctsk;
    ID     tskid;
    int    i, n;

    memset(&csem, 0, sizeof(csem));
    csem.sematr    = TA_TFIFO;
    csem.isemcnt   = 0;
    csem.maxsem = 1;

    cst_sem_ab = tk_cre_sem(&csem);
    cst_sem_ba = tk_cre_sem(&csem);
    if (cst_sem_ab < E_OK || cst_sem_ba < E_OK) {
        cst_puts("[5] ERROR: semaphore create failed\r\n");
        goto cleanup;
    }

    memset(&ctsk, 0, sizeof(ctsk));
    ctsk.tskatr  = TA_HLNG | TA_RNG0;
    ctsk.task    = (FP)cst_helper_task;
    ctsk.itskpri = (PRI)CST_HELPER_PRI;
    ctsk.stksz   = 0x1000;
    memcpy(ctsk.dsname, "CSTH", 4);

    tskid = tk_cre_tsk(&ctsk);
    if (tskid < E_OK) {
        cst_puts("[5] ERROR: task create failed\r\n");
        goto cleanup;
    }
    cst_helper_stop = 0;
    tk_sta_tsk(tskid, 0);

    /* warm-up */
    for (i = 0; i < 10; i++) {
        tk_sig_sem(cst_sem_ab, 1);
        tk_wai_sem(cst_sem_ba, 1, TMO_FEVR);
    }

    /* measure */
    n = 0;
    for (i = 0; i < CST_CTX_LOOPS; i++) {
        unsigned long long c0, c1;
        c0 = cst_rdtsc();
        tk_sig_sem(cst_sem_ab, 1);
        tk_wai_sem(cst_sem_ba, 1, TMO_FEVR);
        c1 = cst_rdtsc();
        cst_ctx_samples[i] = (c1 - c0) * 1000000000ULL / tsc_hz;
        n++;
    }

    cst_helper_stop = 1;
    tk_sig_sem(cst_sem_ab, 1);
    tk_dly_tsk(50);

    /* Round-trip = 2 context switches */
    cst_print_pct("[5] Context switch round-trip (= 2 switches)",
                  cst_ctx_samples, n, "ns");
    {
        /* Sort a copy to get min for single-switch estimate */
        unsigned long long tmp[CST_CTX_LOOPS];
        for (i = 0; i < n; i++) tmp[i] = cst_ctx_samples[i];
        cst_sort(tmp, n);
        cst_report("  1-switch p50", cst_pct(tmp, n, 50) / 2ULL, "ns");
        cst_report("  1-switch p99", cst_pct(tmp, n, 99) / 2ULL, "ns");
    }

cleanup:
    if (cst_sem_ab >= E_OK) { tk_del_sem(cst_sem_ab); cst_sem_ab = (ID)-1; }
    if (cst_sem_ba >= E_OK) { tk_del_sem(cst_sem_ba); cst_sem_ba = (ID)-1; }
}

/* ------------------------------------------------------------------ */
/* [6] Task creation / deletion cost                                    */
/* ------------------------------------------------------------------ */

LOCAL void cst_dummy_task(INT stacd, VP exinf)
{
    (void)stacd; (void)exinf;
    tk_exd_tsk(); /* exit and self-delete immediately */
}

static unsigned long long cst_cre_samples[CST_CREAT_LOOPS];
static unsigned long long cst_del_samples[CST_CREAT_LOOPS]; /* cre+sta+wait+del */

static void cst_measure_task_cre(unsigned long long tsc_hz)
{
    T_CTSK ctsk;
    T_CSEM csem;
    ID     done_sem;
    int    i, n;

    /* semaphore to detect when dummy task has exited */
    memset(&csem, 0, sizeof(csem));
    csem.sematr  = TA_TFIFO;
    csem.isemcnt = 0;
    csem.maxsem  = 1;
    done_sem = tk_cre_sem(&csem);
    if (done_sem < E_OK) {
        cst_puts("[6] ERROR: semaphore create failed\r\n");
        return;
    }

    memset(&ctsk, 0, sizeof(ctsk));
    ctsk.tskatr  = TA_HLNG | TA_RNG0;
    ctsk.task    = (FP)cst_dummy_task;
    ctsk.itskpri = (PRI)CST_CALLER_PRI; /* same priority, runs when we wait */
    ctsk.stksz   = 0x800;
    memcpy(ctsk.dsname, "CSTD", 4);

    n = 0;
    for (i = 0; i < CST_CREAT_LOOPS; i++) {
        unsigned long long c0, c1;
        ID tskid;

        /* --- tk_cre_tsk cost --- */
        c0    = cst_rdtsc();
        tskid = tk_cre_tsk(&ctsk);
        c1    = cst_rdtsc();
        if (tskid < E_OK) break;
        cst_cre_samples[i] = (c1 - c0) * 1000000000ULL / tsc_hz;

        /* --- full lifecycle: sta + (task runs & self-deletes) --- */
        c0 = cst_rdtsc();
        tk_sta_tsk(tskid, 0);
        /* dummy task runs at same priority; it exits immediately.
         * Give scheduler a chance and then measure total elapsed. */
        tk_dly_tsk(1);
        c1 = cst_rdtsc();
        cst_del_samples[i] = (c1 - c0) * 1000000000ULL / tsc_hz;

        n++;
    }

    tk_del_sem(done_sem);

    cst_print_pct("[6a] Task creation cost (tk_cre_tsk)",
                  cst_cre_samples, n, "ns");
    cst_print_pct("[6b] Task start+run+exit lifecycle (incl. 1ms dly)",
                  cst_del_samples, n, "ns");
}

/* ------------------------------------------------------------------ */
/* [7] Computation performance (ALU, FPU, Matrix)                     */
/* ------------------------------------------------------------------ */

#define CST_PREVENT_OPT(var) __asm__ __volatile__("" : "+g"(var))

static void cst_measure_compute(unsigned long long tsc_hz)
{
    unsigned long long c0, c1, elapsed_cycles, elapsed_ns;
    int i, j, k;

    cst_puts("[7] Measuring computation performance ...\r\n");

    /* [7a] 32-bit Integer ALU (4,000,000 operations) */
    {
        unsigned int val = 0x12345678U;
        int loops = 1000000;
        c0 = cst_rdtsc();
        for (i = 0; i < loops; i++) {
            val = (val * 1664525U + 1013904223U) ^ (val >> 13);
            CST_PREVENT_OPT(val);
        }
        c1 = cst_rdtsc();
        elapsed_cycles = c1 - c0;
        elapsed_ns = elapsed_cycles * 1000000000ULL / tsc_hz;

        cst_puts("[7a] 32-bit Integer ALU (4M ops)\r\n");
        cst_report("  total time ", elapsed_ns / 1000ULL, "us");
        cst_report("  per 1M ops ", (elapsed_ns / 4ULL) / 1000ULL, "us");
        if (elapsed_ns > 0) {
            unsigned long long mops = 4000000000ULL / elapsed_ns;
            cst_report("  throughput ", mops, "MOPS");
        }
    }

    /* [7b] 64-bit Integer ALU (4,000,000 operations) */
    {
        unsigned long long val64 = 0x123456789ABCDEF0ULL;
        int loops = 1000000;
        c0 = cst_rdtsc();
        for (i = 0; i < loops; i++) {
            val64 = (val64 * 6364136223846793005ULL + 1442695040888963407ULL) ^ (val64 >> 17);
            CST_PREVENT_OPT(val64);
        }
        c1 = cst_rdtsc();
        elapsed_cycles = c1 - c0;
        elapsed_ns = elapsed_cycles * 1000000000ULL / tsc_hz;

        cst_puts("[7b] 64-bit Integer ALU (4M ops)\r\n");
        cst_report("  total time ", elapsed_ns / 1000ULL, "us");
        cst_report("  per 1M ops ", (elapsed_ns / 4ULL) / 1000ULL, "us");
        if (elapsed_ns > 0) {
            unsigned long long mops = 4000000000ULL / elapsed_ns;
            cst_report("  throughput ", mops, "MOPS");
        }
    }

    /* [7c] Single-precision Float FPU (6,000,000 FLOPS) */
    {
        float f0 = 1.0001f, f1 = 0.9999f;
        int loops = 1000000;
        c0 = cst_rdtsc();
        for (i = 0; i < loops; i++) {
            f0 = f0 * 1.0000001f + 0.0000001f;
            f1 = f1 * 0.9999999f - 0.0000001f;
            f0 = f0 * f1 + f1;
            CST_PREVENT_OPT(f0);
            CST_PREVENT_OPT(f1);
        }
        c1 = cst_rdtsc();
        elapsed_cycles = c1 - c0;
        elapsed_ns = elapsed_cycles * 1000000000ULL / tsc_hz;

        cst_puts("[7c] Float FPU (6M FLOPS)\r\n");
        cst_report("  total time ", elapsed_ns / 1000ULL, "us");
        if (elapsed_ns > 0) {
            unsigned long long mflops = 6000000000ULL / elapsed_ns;
            cst_report("  throughput ", mflops, "MFLOPS");
        }
    }

    /* [7d] Double-precision Float FPU (6,000,000 FLOPS) */
    {
        double d0 = 1.0000001, d1 = 0.9999999;
        int loops = 1000000;
        c0 = cst_rdtsc();
        for (i = 0; i < loops; i++) {
            d0 = d0 * 1.0000000001 + 0.0000000001;
            d1 = d1 * 0.9999999999 - 0.0000000001;
            d0 = d0 * d1 + d1;
            CST_PREVENT_OPT(d0);
            CST_PREVENT_OPT(d1);
        }
        c1 = cst_rdtsc();
        elapsed_cycles = c1 - c0;
        elapsed_ns = elapsed_cycles * 1000000000ULL / tsc_hz;

        cst_puts("[7d] Double FPU (6M FLOPS)\r\n");
        cst_report("  total time ", elapsed_ns / 1000ULL, "us");
        if (elapsed_ns > 0) {
            unsigned long long mflops = 6000000000ULL / elapsed_ns;
            cst_report("  throughput ", mflops, "MFLOPS");
        }
    }

    /* [7e] 4x4 Matrix Multiply (float, 100,000 mults = 11.2M FLOPS) */
    {
        float A[4][4] = {
            {1.1f, 0.2f, 0.3f, 0.4f},
            {0.1f, 1.2f, 0.3f, 0.4f},
            {0.1f, 0.2f, 1.3f, 0.4f},
            {0.1f, 0.2f, 0.3f, 1.4f}
        };
        float B[4][4] = {
            {0.9f, 0.1f, 0.1f, 0.1f},
            {0.1f, 0.8f, 0.1f, 0.1f},
            {0.1f, 0.1f, 0.7f, 0.1f},
            {0.1f, 0.1f, 0.1f, 0.6f}
        };
        float C[4][4];
        int loops = 100000;

        c0 = cst_rdtsc();
        for (i = 0; i < loops; i++) {
            for (j = 0; j < 4; j++) {
                for (k = 0; k < 4; k++) {
                    C[j][k] = A[j][0] * B[0][k] +
                              A[j][1] * B[1][k] +
                              A[j][2] * B[2][k] +
                              A[j][3] * B[3][k];
                }
            }
            A[0][0] = C[0][0];
            CST_PREVENT_OPT(A[0][0]);
        }
        c1 = cst_rdtsc();
        elapsed_cycles = c1 - c0;
        elapsed_ns = elapsed_cycles * 1000000000ULL / tsc_hz;

        cst_puts("[7e] 4x4 Matrix Multiply (float, 100k mults)\r\n");
        cst_report("  total time ", elapsed_ns / 1000ULL, "us");
        cst_report("  per 4x4 mult", elapsed_ns / (unsigned long long)loops, "ns");
        if (elapsed_ns > 0) {
            unsigned long long mflops = 11200000000ULL / elapsed_ns;
            cst_report("  throughput ", mflops, "MFLOPS");
        }
    }

    /* [7f] 8x8 Matrix Multiply (double, 20,000 mults = 19.2M FLOPS) */
    {
        double A8[8][8], B8[8][8], C8[8][8];
        int r, c;
        int loops = 20000;

        for (r = 0; r < 8; r++) {
            for (c = 0; c < 8; c++) {
                A8[r][c] = (r == c) ? 1.05 : 0.01 * (r + c);
                B8[r][c] = (r == c) ? 0.95 : 0.01 * (r - c);
            }
        }

        c0 = cst_rdtsc();
        for (i = 0; i < loops; i++) {
            for (r = 0; r < 8; r++) {
                for (c = 0; c < 8; c++) {
                    double sum = 0.0;
                    for (k = 0; k < 8; k++) {
                        sum += A8[r][k] * B8[k][c];
                    }
                    C8[r][c] = sum;
                }
            }
            A8[0][0] = C8[0][0];
            CST_PREVENT_OPT(A8[0][0]);
        }
        c1 = cst_rdtsc();
        elapsed_cycles = c1 - c0;
        elapsed_ns = elapsed_cycles * 1000000000ULL / tsc_hz;

        cst_puts("[7f] 8x8 Matrix Multiply (double, 20k mults)\r\n");
        cst_report("  total time ", elapsed_ns / 1000ULL, "us");
        cst_report("  per 8x8 mult", elapsed_ns / (unsigned long long)loops, "ns");
        if (elapsed_ns > 0) {
            unsigned long long mflops = 19200000000ULL / elapsed_ns;
            cst_report("  throughput ", mflops, "MFLOPS");
        }
    }
}

/* ------------------------------------------------------------------ */
/* [9] Linear framebuffer access                                       */
/* ------------------------------------------------------------------ */

static int cst_sse2_os_enabled(void)
{
    unsigned int cr0, cr4;
    unsigned short cs;

    __asm__ __volatile__("mov %%cs, %0" : "=r"(cs));
    if ((cs & 3U) != 0U) {
        return 0;
    }
    __asm__ __volatile__("mov %%cr0, %0" : "=r"(cr0));
    __asm__ __volatile__("mov %%cr4, %0" : "=r"(cr4));
    /* Do not enable XMM state or change the kernel's lazy-FPU policy. */
    return (cr0 & ((1U << 2) | (1U << 3))) == 0U &&
           (cr4 & (1U << 9)) != 0U;
}

static volatile unsigned char *cst_fb_base;
static unsigned int cst_fb_bpp;
static unsigned int cst_fb_pitch;
static unsigned int cst_fb_external_config;
static unsigned long long cst_fb_read_samples[CST_FB_LOOPS];
static unsigned long long cst_fb_read_4way_samples[CST_FB_LOOPS];
static unsigned long long cst_fb_read_sse2_samples[CST_FB_LOOPS];
static unsigned long long cst_fb_write_samples[CST_FB_LOOPS];
static volatile unsigned int cst_fb_checksum;

int cpu_speed_test_set_framebuffer(volatile void *base,
                                   unsigned long mapped_bytes,
                                   unsigned int bpp,
                                   unsigned int pitch_bytes)
{
    unsigned int pixel_bytes, alignment;
    unsigned long long span;

    if (!base || (bpp != 16 && bpp != 24 && bpp != 32)) {
        cst_puts("[9] ERROR: base required; bpp must be 16, 24 or 32\r\n");
        return -1;
    }
    pixel_bytes = bpp / 8;
    alignment = (bpp == 24) ? 1 : pixel_bytes;
    span = (unsigned long long)(CST_FB_HEIGHT - 1) * pitch_bytes +
           CST_FB_WIDTH * pixel_bytes;
    if (pitch_bytes < CST_FB_WIDTH * pixel_bytes ||
        (unsigned long)base % alignment != 0 ||
        pitch_bytes % alignment != 0 ||
        span > mapped_bytes ||
        span - 1 > (~0UL - (unsigned long)base)) {
        cst_puts("[9] ERROR: invalid pitch, alignment or mapped range\r\n");
        return -1;
    }
    cst_fb_base = (volatile unsigned char *)base;
    cst_fb_bpp = bpp;
    cst_fb_pitch = pitch_bytes;
    cst_fb_external_config = 1U;
    return 0;
}

static unsigned int cst_fb_read_frame(void)
{
    unsigned int y, x, checksum = 0;
    for (y = 0; y < CST_FB_HEIGHT; y++) {
        volatile unsigned char *row = cst_fb_base +
                                      (unsigned long)y * cst_fb_pitch;
        if (cst_fb_bpp == 32) {
            volatile unsigned int *pixels = (volatile unsigned int *)row;
            for (x = 0; x < CST_FB_WIDTH; x++) checksum ^= pixels[x];
        } else if (cst_fb_bpp == 16) {
            volatile unsigned short *pixels = (volatile unsigned short *)row;
            for (x = 0; x < CST_FB_WIDTH; x++) checksum ^= pixels[x];
        } else {
            for (x = 0; x < CST_FB_WIDTH * 3; x++) checksum ^= row[x];
        }
    }
    return checksum;
}

static unsigned int cst_fb_read_frame_4way(void)
{
    unsigned int y, x;
    unsigned int checksum0 = 0U, checksum1 = 0U;
    unsigned int checksum2 = 0U, checksum3 = 0U;

    for (y = 0; y < CST_FB_HEIGHT; y++) {
        volatile unsigned char *row = cst_fb_base +
                                      (unsigned long)y * cst_fb_pitch;
        if (cst_fb_bpp == 32) {
            volatile unsigned int *pixels = (volatile unsigned int *)row;
            for (x = 0; x + 3U < CST_FB_WIDTH; x += 4U) {
                checksum0 ^= pixels[x];
                checksum1 ^= pixels[x + 1U];
                checksum2 ^= pixels[x + 2U];
                checksum3 ^= pixels[x + 3U];
            }
            for (; x < CST_FB_WIDTH; x++) checksum0 ^= pixels[x];
        } else if (cst_fb_bpp == 16) {
            volatile unsigned short *pixels = (volatile unsigned short *)row;
            for (x = 0; x + 3U < CST_FB_WIDTH; x += 4U) {
                checksum0 ^= pixels[x];
                checksum1 ^= pixels[x + 1U];
                checksum2 ^= pixels[x + 2U];
                checksum3 ^= pixels[x + 3U];
            }
            for (; x < CST_FB_WIDTH; x++) checksum0 ^= pixels[x];
        } else {
            unsigned int row_bytes = CST_FB_WIDTH * 3U;
            for (x = 0; x + 3U < row_bytes; x += 4U) {
                checksum0 ^= row[x];
                checksum1 ^= row[x + 1U];
                checksum2 ^= row[x + 2U];
                checksum3 ^= row[x + 3U];
            }
            for (; x < row_bytes; x++) checksum0 ^= row[x];
        }
    }
    return checksum0 ^ checksum1 ^ checksum2 ^ checksum3;
}

static unsigned int __attribute__((target("sse2")))
cst_fb_read_frame_sse2(void)
{
    unsigned int y, lane, checksum = 0U;

    if (cst_fb_bpp != 32U) {
        return cst_fb_read_frame_4way();
    }
    for (y = 0; y < CST_FB_HEIGHT; y++) {
        volatile unsigned char *source = cst_fb_base +
                                         (unsigned long)y * cst_fb_pitch;
        unsigned int remaining = CST_FB_WIDTH * 4U;
        unsigned int lanes[16];

        __asm__ __volatile__(
            "pxor %%xmm0, %%xmm0\n\t"
            "pxor %%xmm1, %%xmm1\n\t"
            "pxor %%xmm2, %%xmm2\n\t"
            "pxor %%xmm3, %%xmm3\n\t"
            "1:\n\t"
            "movdqu 0(%[source]), %%xmm4\n\t"
            "movdqu 16(%[source]), %%xmm5\n\t"
            "movdqu 32(%[source]), %%xmm6\n\t"
            "movdqu 48(%[source]), %%xmm7\n\t"
            "pxor %%xmm4, %%xmm0\n\t"
            "pxor %%xmm5, %%xmm1\n\t"
            "pxor %%xmm6, %%xmm2\n\t"
            "pxor %%xmm7, %%xmm3\n\t"
            "add $64, %[source]\n\t"
            "sub $64, %[remaining]\n\t"
            "jnz 1b\n\t"
            "movdqu %%xmm0, 0(%[lanes])\n\t"
            "movdqu %%xmm1, 16(%[lanes])\n\t"
            "movdqu %%xmm2, 32(%[lanes])\n\t"
            "movdqu %%xmm3, 48(%[lanes])"
            : [source] "+&r"(source), [remaining] "+&r"(remaining)
            : [lanes] "r"(lanes)
            : "cc", "memory", "xmm0", "xmm1", "xmm2", "xmm3",
              "xmm4", "xmm5", "xmm6", "xmm7");
        for (lane = 0; lane < 16U; lane++) {
            checksum ^= lanes[lane];
        }
    }
    return checksum;
}

static void cst_fb_write_frame(unsigned int pattern)
{
    unsigned int y, x;
    for (y = 0; y < CST_FB_HEIGHT; y++) {
        volatile unsigned char *row = cst_fb_base +
                                      (unsigned long)y * cst_fb_pitch;
        if (cst_fb_bpp == 32) {
            volatile unsigned int *pixels = (volatile unsigned int *)row;
            for (x = 0; x < CST_FB_WIDTH; x++) pixels[x] = pattern;
        } else if (cst_fb_bpp == 16) {
            volatile unsigned short *pixels = (volatile unsigned short *)row;
            for (x = 0; x < CST_FB_WIDTH; x++)
                pixels[x] = (unsigned short)pattern;
        } else {
            for (x = 0; x < CST_FB_WIDTH * 3; x++)
                row[x] = (unsigned char)pattern;
        }
    }
}

static unsigned long long cst_fb_timestamp(void)
{
    unsigned int lo, hi;
    /* Drain WC stores and order both CPU accesses and compiler motion.
     * This does not wait for display scanout. */
    __asm__ __volatile__("mfence\n\tlfence\n\trdtsc\n\tlfence"
                         : "=a"(lo), "=d"(hi) : : "memory");
    return ((unsigned long long)hi << 32) | lo;
}

static int cst_fb_report(const char *label, unsigned long long *samples,
                         unsigned long long bytes)
{
    unsigned long long median;
    cst_print_pct(label, samples, CST_FB_LOOPS, "ns/frame");
    cst_sort(samples, CST_FB_LOOPS);
    median = cst_pct(samples, CST_FB_LOOPS, 50);
    cst_report("  median time", median / 1000ULL, "us/frame");
    if (median == 0) {
        cst_puts("[9] ERROR: zero median; throughput unavailable\r\n");
        return -1;
    }
    cst_report("  median throughput", bytes * 1000000000ULL / median,
               "bytes/s");
    return 0;
}

static int cst_measure_fb(unsigned long long tsc_hz)
{
    unsigned int eax, ebx, ecx, edx, checksum;
    unsigned long long c0, c1, ticks, bytes;
    int i, measure_sse2;

    if (!cst_fb_base) {
        cst_puts("[9] Framebuffer not configured; skipped\r\n");
        return 0;
    }
    cst_cpuid(1, 0, &eax, &ebx, &ecx, &edx);
    if (!(edx & (1U << 26)) || tsc_hz == 0) {
        cst_puts("[9] ERROR: SSE2 fences and nonzero TSC frequency required\r\n");
        return -1;
    }
    measure_sse2 = cst_fb_bpp == 32U && cst_sse2_os_enabled();
    if (cst_fb_bpp == 32U && !measure_sse2) {
        cst_puts("[9a-3] SKIP: OS XMM execution state unavailable; "
                 "CR0/CR4 unchanged\r\n");
    }
    bytes = (unsigned long long)CST_FB_WIDTH * CST_FB_HEIGHT *
            (cst_fb_bpp / 8);
    cst_puts("[9] Framebuffer 1024x768 (destructive writes)\r\n");
    cst_report("  bpp", cst_fb_bpp, "bits/pixel");
    cst_report("  pitch", cst_fb_pitch, "bytes/row");
    cst_report("  transfer", bytes, "bytes/frame (padding excluded)");
    cst_puts("[9] Direct volatile CPU access; no scanout wait\r\n");
    for (i = 0; i < CST_FB_LOOPS; i++) {
        c0 = cst_fb_timestamp();
        checksum = cst_fb_read_frame();
        c1 = cst_fb_timestamp();
        cst_fb_checksum = checksum;
        if (c1 <= c0) {
            cst_puts("[9] ERROR: non-monotonic read TSC\r\n");
            return -1;
        }
        ticks = c1 - c0;
        cst_fb_read_samples[i] = ticks / tsc_hz * 1000000000ULL +
                                ticks % tsc_hz * 1000000000ULL / tsc_hz;
    }
    for (i = 0; i < CST_FB_LOOPS; i++) {
        c0 = cst_fb_timestamp();
        checksum = cst_fb_read_frame_4way();
        c1 = cst_fb_timestamp();
        cst_fb_checksum = checksum;
        if (c1 <= c0) {
            cst_puts("[9] ERROR: non-monotonic 4-way read TSC\r\n");
            return -1;
        }
        ticks = c1 - c0;
        cst_fb_read_4way_samples[i] =
            ticks / tsc_hz * 1000000000ULL +
            ticks % tsc_hz * 1000000000ULL / tsc_hz;
    }
    if (measure_sse2) {
        for (i = 0; i < CST_FB_LOOPS; i++) {
            c0 = cst_fb_timestamp();
            checksum = cst_fb_read_frame_sse2();
            c1 = cst_fb_timestamp();
            cst_fb_checksum = checksum;
            if (c1 <= c0) {
                cst_puts("[9] ERROR: non-monotonic SSE2 read TSC\r\n");
                return -1;
            }
            ticks = c1 - c0;
            cst_fb_read_sse2_samples[i] =
                ticks / tsc_hz * 1000000000ULL +
                ticks % tsc_hz * 1000000000ULL / tsc_hz;
        }
    }
    for (i = 0; i < CST_FB_LOOPS; i++) {
        c0 = cst_fb_timestamp();
        cst_fb_write_frame((i & 1) ? 0x55555555U : 0xAAAAAAAAU);
        c1 = cst_fb_timestamp();
        if (c1 <= c0) {
            cst_puts("[9] ERROR: non-monotonic write TSC\r\n");
            return -1;
        }
        ticks = c1 - c0;
        cst_fb_write_samples[i] = ticks / tsc_hz * 1000000000ULL +
                                 ticks % tsc_hz * 1000000000ULL / tsc_hz;
    }
    if (cst_fb_report("[9a] Framebuffer read (volatile loads + XOR)",
                      cst_fb_read_samples, bytes) != 0 ||
        cst_fb_report("[9a-2] Framebuffer read (4 independent XOR accumulators)",
                      cst_fb_read_4way_samples, bytes) != 0 ||
        (measure_sse2 &&
         cst_fb_report("[9a-3] Framebuffer read (SSE2 128-bit loads)",
                       cst_fb_read_sse2_samples, bytes) != 0) ||
        cst_fb_report("[9b] Framebuffer write (volatile fill + store drain)",
                      cst_fb_write_samples, bytes) != 0)
        return -1;
    return 0;
}

#ifdef CST_ENABLE_I915_TRANSFER_TEST
static int cst_measure_i915_scanout(unsigned long long tsc_hz)
{
    struct i915_gpu_scanout_access access = {0};
    volatile unsigned char *saved_base = cst_fb_base;
    unsigned int saved_bpp = cst_fb_bpp;
    unsigned int saved_pitch = cst_fb_pitch;
    unsigned int saved_external = cst_fb_external_config;
    uint64_t span;
    int result, end_result;

    result = i915_gpu_drv_scanout_access_begin(&access);
    if (result != 0) {
        cst_puts("[9] ERROR: direct scanout access unavailable\r\n");
        return -1;
    }
    if (access.base == NULL || access.width < CST_FB_WIDTH ||
        access.height < CST_FB_HEIGHT ||
        access.pitch_bytes < CST_FB_WIDTH * 4U ||
        access.pitch_bytes % 4U != 0U) {
        cst_puts("[9] ERROR: hidden scanout geometry is invalid\r\n");
        result = -1;
    } else {
        span = (uint64_t)(CST_FB_HEIGHT - 1U) * access.pitch_bytes +
               CST_FB_WIDTH * 4U;
        if (span > access.mapped_bytes || span > (uint64_t)(~0UL)) {
            cst_puts("[9] ERROR: hidden scanout mapping is too small\r\n");
            result = -1;
        } else {
            result = cpu_speed_test_set_framebuffer(access.base,
                access.mapped_bytes, 32U, access.pitch_bytes);
            if (result == 0) {
                cst_fb_external_config = 0U;
                cst_report("  scanout surface", access.surface, "");
                cst_report("  aperture WC", access.aperture_wc, "");
                result = cst_measure_fb(tsc_hz);
            }
        }
    }
    cst_fb_base = saved_base;
    cst_fb_bpp = saved_bpp;
    cst_fb_pitch = saved_pitch;
    cst_fb_external_config = saved_external;
    end_result = i915_gpu_drv_scanout_access_end(&access);
    if (end_result != 0)
        result = -1;
    return result;
}
#endif

/* ------------------------------------------------------------------ */
/* Main entry                                                           */
/* ------------------------------------------------------------------ */
extern void* __vio;

#ifdef CST_ENABLE_I915_TRANSFER_TEST
#define CST_GPU_TRANSFER_LOOPS 20
static unsigned long long cst_gpu_copy[CST_GPU_TRANSFER_LOOPS];
static unsigned long long cst_gpu_flip[CST_GPU_TRANSFER_LOOPS];
static unsigned long long cst_gpu_total[CST_GPU_TRANSFER_LOOPS];

static unsigned long long cst_gpu_ticks_to_ns(unsigned long long ticks,
                                             unsigned long long hz)
{
    return ticks / hz * 1000000000ULL +
           ticks % hz * 1000000000ULL / hz;
}

int cpu_speed_test_i915_transfer_main(void *vio)
{
    struct i915_gpu_draw_area area = { 0U, 0U, 0U };
    struct i915_gpu_status status;
    struct i915_gpu_present_timing timing;
    unsigned long long hz, median;
    uint32_t *pixels;
    unsigned int x, y, row_pixels, previous_surface = 2U;
    int i, result;

    __vio = vio;
    if (acrn_gpu_direct_test_diagnostic_only()) {
        cst_puts("[10] SKIP: dedicated GPU diagnostic mode; transfer disabled\r\n");
        return -1;
    }
    cst_puts("[10] i915 RAM-to-scanout transfer 1024x768 (destructive)\r\n");
    result = i915_gpu_drv_lock();
    if (result != 0) {
        cst_puts("[10] ERROR: driver lock failed\r\n");
        return -1;
    }
    i915_gpu_drv_get_draw_area(&area);
    i915_gpu_drv_get_status(&status);
    if (!status.display_started || area.width < CST_FB_WIDTH ||
        area.height < CST_FB_HEIGHT || area.stride < CST_FB_WIDTH * 4U ||
        area.stride % 4U != 0U) {
        cst_puts("[10] ERROR: started display and draw area >=1024x768 required\r\n");
        goto failed;
    }
    hz = cst_calibrate_tsc();
    if (hz == 0ULL) {
        cst_puts("[10] ERROR: zero TSC frequency\r\n");
        goto failed;
    }
    pixels = i915_gpu_drv_framebuffer();
    if (pixels == NULL) {
        cst_puts("[10] ERROR: draw framebuffer unavailable\r\n");
        goto failed;
    }
    cst_report("  TSC", hz, "Hz");
    cst_report("  pitch", area.stride, "bytes/row");
    cst_report("  aperture WC", status.aperture_wc, "");
    cst_report("  transfer", 3145728ULL, "bytes/frame");
    /* Full presents mark both surfaces dirty. An additional rectangle
     * present below drains the remaining full-screen pending region. */
    for (i = 0; i < 2; i++) {
        if (i915_gpu_drv_present() != 0) {
            cst_puts("[10] ERROR: warm-up present failed\r\n");
            goto failed;
        }
    }
    row_pixels = area.stride / 4U;
    for (i = -1; i < CST_GPU_TRANSFER_LOOPS; i++) {
        /* Pattern generation is outside the driver timing interval. */
        for (y = 0; y < CST_FB_HEIGHT; y++)
            for (x = 0; x < CST_FB_WIDTH; x++)
                pixels[y * row_pixels + x] =
                    (i & 1) ? 0x00404080U : 0x00804040U;
        result = i915_gpu_drv_mark_dirty(0U, 0U, CST_FB_WIDTH, CST_FB_HEIGHT);
        if (result == 0)
            result = i915_gpu_drv_present_dirty_timed(&timing);
        if (result != 0) {
            cst_puts("[10] ERROR: timed present failed\r\n");
            goto failed;
        }
        if (timing.surface > 1U) {
            cst_puts("[10] ERROR: invalid scanout surface\r\n");
            goto failed;
        }
        if (i < 0) {
            previous_surface = timing.surface;
            continue;
        }
        if (timing.copied_bytes != 3145728U ||
            timing.surface == previous_surface || timing.copy_ticks == 0U ||
            timing.flip_ticks == 0U ||
            timing.flip_ticks > timing.total_ticks ||
            timing.copy_ticks != timing.total_ticks - timing.flip_ticks) {
            cst_puts("[10] ERROR: present failed or transfer shape/timing mismatch\r\n");
            goto failed;
        }
        previous_surface = timing.surface;
        cst_gpu_copy[i] = cst_gpu_ticks_to_ns(timing.copy_ticks, hz);
        cst_gpu_flip[i] = cst_gpu_ticks_to_ns(timing.flip_ticks, hz);
        cst_gpu_total[i] = cst_gpu_ticks_to_ns(timing.total_ticks, hz);
    }
    i915_gpu_drv_unlock();
    cst_print_pct("[10a] RAM -> hidden scanout (including store drain)",
                  cst_gpu_copy, CST_GPU_TRANSFER_LOOPS, "ns/frame");
    cst_print_pct("[10b] Flip request -> latch (including polling)",
                  cst_gpu_flip, CST_GPU_TRANSFER_LOOPS, "ns/frame");
    cst_print_pct("[10c] Copy + flip", cst_gpu_total,
                  CST_GPU_TRANSFER_LOOPS, "ns/frame");
    cst_sort(cst_gpu_copy, CST_GPU_TRANSFER_LOOPS);
    median = cst_pct(cst_gpu_copy, CST_GPU_TRANSFER_LOOPS, 50);
    cst_report("  median copy", median / 1000ULL, "us/frame");
    if (median == 0ULL) {
        cst_puts("[10] ERROR: zero median copy time\r\n");
        return -1;
    }
    cst_report("  copy throughput", 3145728ULL * 1000000000ULL / median,
               "bytes/s");
    cst_puts("[10] PASS: 20 transfers, scanout surfaces alternated\r\n");
    return 0;

failed:
    i915_gpu_drv_unlock();
    return -1;
}
#endif



extern  unsigned int InitGChip(void);
extern int get_vram_config(void *vp, long* pVramBase, long* pHeight, long* pWidth, long* pVramSize);


unsigned short tmp_vram[1024];

#define MS2US(x) ((x) * 1000)
#define US2MS(x) ((double)(x) / 1000.0)

EXPORT int vram_speed_test(void *vio)
{
	long vram_base;
	long height;
	long width;
	long vram_size;
	unsigned long ms[2], us[2];
	int xx, yy;
	unsigned short *vram;

	__vio = vio;
	if (!InitGChip() ) {
		tm_printf("Failed to initialize GChip\r\n");
		return -1;
	}

	get_vram_config(vio, &vram_base, &height, &width, &vram_size);
	vram = (unsigned short *)vram_base;

	OsGetSystemTime(&ms[0],&us[0],NULL);
	for(yy = 0; yy < height; yy++) {
		for(xx = 0; xx < width; xx++) {
			// Access VRAM at (xx, yy) if needed
			tmp_vram[xx] += *(vram + (yy * width + xx));
		}
	}
	OsGetSystemTime(&ms[1],&us[1],NULL);
	tm_printf("Start time: %5.3f ms\r\n", US2MS(MS2US(ms[0]) + us[0]));
	tm_printf("End time: %5.3f ms \r\n", US2MS(MS2US(ms[1]) + us[1]));
	tm_printf("Read Elapsed time: %5.3f ms\r\n", US2MS((MS2US(ms[1]) + us[1]) - (MS2US(ms[0]) + us[0])));

	//書き込んだ状態がわかるようにtmp_vramに値を設定
	for(xx = 0; xx < width; xx++) {
		tmp_vram[xx] = xx;
	}

	OsGetSystemTime(&ms[0],&us[0],NULL);
	for(yy = 0; yy < height; yy++) {
		for(xx = 0; xx < width; xx++) {
			// Access VRAM at (xx, yy) if needed
			*(vram + (yy * width + xx)) = tmp_vram[xx];
		}
	}
	OsGetSystemTime(&ms[1],&us[1],NULL);
	tm_printf("Start time: %5.3f ms\r\n", US2MS(MS2US(ms[0]) + us[0]));
	tm_printf("End time: %5.3f ms \r\n", US2MS(MS2US(ms[1]) + us[1]));
	tm_printf("Write Elapsed time: %5.3f ms\r\n", US2MS((MS2US(ms[1]) + us[1]) - (MS2US(ms[0]) + us[0])));

	return 0;
}

#ifdef CST_ENABLE_I915_TRANSFER_TEST
static int cst_i915_clear_screen(void)
{
    struct i915_gpu_draw_area area = {0};
    struct i915_gpu_status status = {0};
    int result, surface;

    result = i915_gpu_drv_lock();
    if (result != 0) {
        cst_puts("GPU_DIRECT: ERROR: final screen clear lock failed\r\n");
        return result;
    }
    i915_gpu_drv_get_draw_area(&area);
    i915_gpu_drv_get_status(&status);
    if (!status.display_started || area.width == 0U || area.height == 0U ||
        i915_gpu_drv_framebuffer() == NULL) {
        cst_puts("GPU_DIRECT: ERROR: final screen clear requires active display\r\n");
        result = -1;
    } else {
        i915_gpu_drv_reset_clip_rect();
        result = i915_gpu_drv_fill_rect(0U, 0U, area.width, area.height, 0U);
        if (result != 0)
            cst_puts("GPU_DIRECT: ERROR: final black fill failed\r\n");
        for (surface = 0; result == 0 && surface < 2; surface++) {
            result = i915_gpu_drv_present();
            if (result != 0)
                cst_puts("GPU_DIRECT: ERROR: final black present failed\r\n");
        }
    }
    i915_gpu_drv_unlock();
    if (result == 0)
        cst_puts("GPU_DIRECT: final screen cleared to black (both scanouts)\r\n");
    return result;
}
#endif

#if CST_RT_BASELINE_ONLY
#include "cpu_rt_baseline.c"
#endif

EXPORT void cpu_speed_test_main(void* vio)
{
    unsigned long long tsc_hz;

	__vio = vio;

#if I915_AMP_PDE_OBSERVE
    cst_puts("cpu_speed_test: SKIP: AMP PDE observation only\r\n");
    return;
#endif
#if CST_PCI_OBSERVE
    cst_puts("cpu_speed_test: SKIP: PCI observation only\r\n");
    return;
#endif
#if CST_PCI_WINDOW_OBSERVE
    cst_puts("cpu_speed_test: SKIP: PCI window observation only\r\n");
    return;
#endif
#if CST_CLOCK_BASELINE_ONLY
    cst_clock_baseline();
    return;
#endif
#if CST_RT_BASELINE_ONLY
    cst_rt_baseline();
    return;
#endif

#ifdef CST_ENABLE_I915_TRANSFER_TEST
    if (acrn_gpu_direct_test_diagnostic_only()) {
        cst_puts("cpu_speed_test: SKIP: dedicated GPU diagnostic mode; "
                 "CPU/scanout/transfer benchmarks disabled\r\n");
        return;
    }
#endif

    cst_puts("\r\n");
    cst_puts("================================================\r\n");
    cst_puts(" cpu_speed_test: eT-Kernel/x86 RT evaluation\r\n");
    cst_puts("================================================\r\n");

    /* [0] Which timer device does the system tick actually use? */
    cst_report_timer_open_diag();

    /* [1] TSC frequency */
    cst_puts("[1] Calibrating TSC ...\r\n");
    tsc_hz = cst_calibrate_tsc();
    cst_report("  TSC", tsc_hz / 1000000ULL, "MHz");

    /* [1b] Hardware-reported ground truth (sanity check for [1]) */
    cst_report_cpuid_freq();

    /* [1c] Empirically measure OS clock drift & suggest a corrected
     * I386_LOCAL_TIMER_CLOCK value */
    cst_measure_os_clock_drift();

    /* [1d] Directly count real PIT ISR firings (bypasses tk_get_tim) */
    cst_measure_pit_isr_rate();

    /* [2] tk_dly_tsk latency */
    cst_puts("[2] Measuring tk_dly_tsk(1ms) latency ...\r\n");
    cst_measure_dly(tsc_hz);

    /* [3] Cyclic handler jitter */
    {
        SYSTIM t_boot;
        tk_get_tim(&t_boot);
        cst_report("  elapsed since kernel start", (unsigned long long)(UW)t_boot.lo, "ms");
    }
    cst_puts("[3] Measuring cyclic handler jitter ...\r\n");
    cst_measure_cyc(tsc_hz, 0);

    /* [3b] Same measurement with idle-time HLT disabled (tk_set_pow) */
    {
        SYSTIM t_boot;
        tk_get_tim(&t_boot);
        cst_report("  elapsed since kernel start", (unsigned long long)(UW)t_boot.lo, "ms");
    }
    cst_puts("[3b] Measuring cyclic handler jitter (HLT disabled) ...\r\n");
    cst_measure_cyc(tsc_hz, 1);

    /* [4] Alarm handler latency */
    cst_puts("[4] Measuring alarm handler latency ...\r\n");
    cst_measure_alm(tsc_hz);

    /* [5] Context switch */
    cst_puts("[5] Measuring context switch time ...\r\n");
    cst_measure_ctx(tsc_hz);

    /* [6] Task creation cost */
    cst_puts("[6] Measuring task creation/lifecycle cost ...\r\n");
    cst_measure_task_cre(tsc_hz);

    /* [7] Computation performance */
    cst_measure_compute(tsc_hz);

#ifdef CST_ENABLE_I915_TRANSFER_TEST
    if (cst_fb_external_config != 0U)
        (void)cst_measure_fb(tsc_hz);
    else
        (void)cst_measure_i915_scanout(tsc_hz);
#else
    (void)cst_measure_fb(tsc_hz);
#endif
#ifdef CST_ENABLE_I915_TRANSFER_TEST
	cpu_speed_test_i915_transfer_main(vio);
    (void)cst_i915_clear_screen();
#endif

    cst_puts("================================================\r\n");
    cst_puts(" Done\r\n");
    cst_puts("================================================\r\n");
}
