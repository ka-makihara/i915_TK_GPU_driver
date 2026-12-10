#ifndef CPU_SPEED_TEST_H
#define CPU_SPEED_TEST_H

#include "i915_amp_pde_config.h"

#ifndef CST_PCI_OBSERVE
#define CST_PCI_OBSERVE 0
#endif
#if CST_PCI_OBSERVE != 0 && CST_PCI_OBSERVE != 1
#error "CST_PCI_OBSERVE must be 0 or 1"
#endif
#ifndef CST_PCI_WINDOW_OBSERVE
#define CST_PCI_WINDOW_OBSERVE 0
#endif
#if CST_PCI_WINDOW_OBSERVE != 0 && CST_PCI_WINDOW_OBSERVE != 1
#error "CST_PCI_WINDOW_OBSERVE must be 0 or 1"
#endif
#if (CST_PCI_OBSERVE + CST_PCI_WINDOW_OBSERVE + I915_AMP_PDE_OBSERVE) > 1
#error "PCI, PCI window and AMP PDE observations are separate runs"
#endif
#if I915_GPU_1060_WINDOW && (CST_PCI_OBSERVE || CST_PCI_WINDOW_OBSERVE)
#error "1060 MiB GPU and PCI observation modes are separate runs"
#endif
#ifndef CST_CLOCK_BASELINE_ONLY
#define CST_CLOCK_BASELINE_ONLY 0
#endif
#if CST_CLOCK_BASELINE_ONLY != 0 && CST_CLOCK_BASELINE_ONLY != 1
#error "CST_CLOCK_BASELINE_ONLY must be 0 or 1"
#endif
#ifndef CST_RT_BASELINE_ONLY
#define CST_RT_BASELINE_ONLY 0
#endif
#if CST_RT_BASELINE_ONLY != 0 && CST_RT_BASELINE_ONLY != 1
#error "CST_RT_BASELINE_ONLY must be 0 or 1"
#endif
#if CST_CLOCK_BASELINE_ONLY && CST_RT_BASELINE_ONLY
#error "Clock and RT baselines are separate runs"
#endif
#if I915_GPU_1060_WINDOW && (CST_CLOCK_BASELINE_ONLY || CST_RT_BASELINE_ONLY)
#error "1060 MiB GPU and CPU baseline modes are separate runs"
#endif
#if I915_AMP_PDE_OBSERVE && (CST_CLOCK_BASELINE_ONLY || CST_RT_BASELINE_ONLY)
#error "AMP PDE observation excludes CPU baseline modes"
#endif
#if I915_AMP_PDE_OBSERVE && defined(CST_ENABLE_I915_TRANSFER_TEST)
#error "AMP PDE observation excludes GPU transfer tests"
#endif
#if (CST_PCI_OBSERVE || CST_PCI_WINDOW_OBSERVE) && \
    (CST_CLOCK_BASELINE_ONLY || CST_RT_BASELINE_ONLY)
#error "PCI observations exclude CPU baseline modes"
#endif
#if (CST_PCI_OBSERVE || CST_PCI_WINDOW_OBSERVE) && defined(CST_ENABLE_I915_TRANSFER_TEST)
#error "PCI observations exclude GPU transfer tests"
#endif
#if CST_CLOCK_BASELINE_ONLY || CST_RT_BASELINE_ONLY
#include "i915_tkernel_3d_config.h"
#if GPU_TEST_3D_READONLY_ENTRY || GPU_TEST_3D_FORCEWAKE_ENTRY || \
    GPU_TEST_3D_CANDIDATE_ENTRY || GPU_TEST_3D_OBSERVE_ENTRY || \
    GPU_TEST_3D_RCS_STORE_ENTRY || GPU_TEST_CUBE_ENTRY
#error "CPU baselines require all GPU diagnostic modes disabled"
#endif
#ifdef CST_ENABLE_I915_TRANSFER_TEST
#error "CPU baselines cannot enable i915 transfer tests"
#endif
#if CST_RT_BASELINE_ONLY
#ifndef CST_RT_TSC_HZ
#error "CST_RT_TSC_HZ must specify the external clock comparison result"
#endif
#if CST_RT_TSC_HZ < 1000000ULL || CST_RT_TSC_HZ > 10000000000ULL
#error "CST_RT_TSC_HZ is outside the supported measurement range"
#endif
#endif
#endif

/* Configure the framebuffer access measured by cpu_speed_test_main().
 * base must already map the target readable/writable framebuffer, not ordinary
 * image RAM. Returns 0 on success, -1 on invalid parameters (reported via
 * cst_puts). Writes replace the image; stop other framebuffer users first.
 * Without a valid configuration, an i915-enabled build measures its hidden
 * BAR2/GGTT scanout surface directly; other builds skip measurement [9]. */
int cpu_speed_test_set_framebuffer(volatile void *base,
                                   unsigned long mapped_bytes,
                                   unsigned int bpp,
                                   unsigned int pitch_bytes);
/* With the i915 transfer test enabled, clears the active display to black
 * after the final transfer, updating both scanouts before printing Done.
 * Clear failures are reported; this does not stop/shutdown the display.
 * Dedicated GPU diagnostic builds log SKIP and run no benchmarks. */
void cpu_speed_test_main(void *vio);
#ifdef CST_ENABLE_I915_TRANSFER_TEST
/* Call after i915 init/start, from a task. Changes the top-left 1024x768.
 * Other rendering must be stopped. Returns 0 on success, -1 on failure.
 * vio is the same output context used by cpu_speed_test_main().
 * Dedicated GPU diagnostic builds log SKIP and return -1 without GPU access. */
int cpu_speed_test_i915_transfer_main(void *vio);
#endif

#endif
