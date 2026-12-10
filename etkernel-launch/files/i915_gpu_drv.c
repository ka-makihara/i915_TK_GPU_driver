/*
 * i915_gpu_drv.c - minimal Alder Lake-N display driver for eT-Kernel
 *
 * Step 1 (see meta-acrn/tools/servicevm/README.md for full background):
 * discovers the passed-through Intel GPU on the PCI bus, maps its BAR0
 * (GTTMMADR, the MMIO region containing all display registers:
 * TRANSCONF/PLANE_CTL/PLANE_SURF/etc. as well as the GGTT PTE array),
 * and performs a self-check to prove the mapping works. Confirmed
 * working on real hardware (see README.md).
 *
 * Step 2: replays Pipe A's transcoder/plane bring-up register sequence
 * (captured from the Service VM's real, working i915 modeset via
 * kprobe tracing, see README.md), maps a small statically-allocated
 * framebuffer into the GGTT, and points Plane 1 at it.
 *
 * Step 3: on real hardware, Step 2 alone had TRANSCONF_A/PLANE_CTL_A/
 * PLANE_SURF_A writes silently ignored (read back unchanged, never
 * 0xFFFFFFFF) -- the classic symptom of a powered-down display power
 * well, distinct from the EPT-mapping symptom Step 1 fixed. Step 3
 * acquires the driver-owned Pipe A and DDI B I/O power wells and selects
 * CDCLK from the pixel rate, with bounded ACK and PLL-lock polling.
 * A few unrelated reset/DBUF writes still come from the Service VM trace
 * (see the GPU_TEST_REG_PW_UNK_* definitions).
 *
 * Step 4: after Steps 2+3, the display registers held exactly the
 * values written (confirming Step 3 fixed the power-well problem), but
 * the physical screen stayed black. Root cause: TRANS_DDI_FUNC_CTL_A
 * only selects *which* DDI port a transcoder's data feeds into -- it
 * does not power up that port's physical output buffer, and neither
 * Step 2 nor Step 3 ever touched DDI_BUF_CTL_B (the live display was
 * confirmed via the Service VM's `i915_display_info` debugfs to be on
 * DDI port B) or programmed the DPLL feeding it. Step 4 adds those:
 * DPLL bring-up (0x164280/0x164284/0x164288) interleaved into the
 * existing transcoder sequence at the point i915 itself performs it,
 * and DDI_BUF_CTL_B's physical output enable (bit 31) as the very last
 * step, after the final TRANSCONF_A enable -- exactly mirroring the
 * order captured via kprobe tracing (README.md, "Step 4: DDI port
 * enable + DPLL bring-up").
 *
 * The only PCI config-space writes performed (Step 1) are: (1) enabling
 * Memory Space + Bus Master in the Command register if not already
 * enabled, and (2) writing BAR0 back to itself (same value) purely to
 * force ACRN's hypervisor-side EPT mapping for BAR0 to be established
 * (see the big comment in gpu_test_discover() for why this is
 * required); neither changes any actual hardware configuration.
 *
 * This is an alternative to (not a replacement for) the working
 * ivshmem shared-memory display path in acrn_video_test.c. See the
 * comments around the (currently disabled) acrn_video_test_main() call
 * in acn_device_test.c for how to revert.
 */

#include <stddef.h>
#include <stdint.h>

#include "i915_gpu_drv.h"

static i915_gpu_log_fn gpu_log_fn;
static ID gpu_hotplug_task_id;
static volatile int gpu_hotplug_monitor_active;
static int gpu_hotplug_register_available;
static int gpu_hotplug_state_valid;
static int gpu_hotplug_connected;
static int gpu_hotplug_resume_pending;
static int gpu_hotplug_ctl_saved_valid;
static uint32_t gpu_hotplug_ctl_saved_enable;
static uint8_t gpu_edid[I915_GPU_EDID_MAX_BYTES];
static uint32_t gpu_edid_block_count;
static int gpu_edid_valid;
static int gpu_edid_auto_mode;
static uint32_t gpu_edid_preferred_mode;

static void gpu_hotplug_task(INT stacd, void *exinf);

/*
 * Driver lock. A T-Kernel mutex (priority inheritance) serialises all
 * state-changing APIs between tasks. It is made recursive by tracking the
 * owner task, so a task holding i915_gpu_drv_lock() can still call the
 * drawing and present APIs. Handlers (non-task context) cannot use the
 * locked APIs. The mutex is created once by i915_gpu_drv_init() and is
 * never deleted, so shutdown/re-init cannot race with waiting tasks.
 */
static ID gpu_lock_id;
static ID gpu_lock_owner;
static uint32_t gpu_lock_depth;

static int gpu_lock(void)
{
    ID self;

    if (gpu_lock_id <= 0) {
        return 0;
    }
    self = tk_get_tid();
    if (self <= 0) {
        return I915_GPU_ERR_LOCK;
    }
    if (gpu_lock_owner == self) {
        gpu_lock_depth++;
        return 0;
    }
    if (tk_loc_mtx(gpu_lock_id, TMO_FEVR) < E_OK) {
        return I915_GPU_ERR_LOCK;
    }
    gpu_lock_owner = self;
    gpu_lock_depth = 1U;
    return 0;
}

static void gpu_unlock(void)
{
    if (gpu_lock_id <= 0 || gpu_lock_owner != tk_get_tid()) {
        return;
    }
    if (--gpu_lock_depth == 0U) {
        gpu_lock_owner = 0;
        (void)tk_unl_mtx(gpu_lock_id);
    }
}

static void gpu_log(const char *message)
{
    if (gpu_log_fn != NULL) {
        gpu_log_fn(message);
    }
}

void i915_gpu_drv_set_log(i915_gpu_log_fn log_fn)
{
    gpu_log_fn = log_fn;
}

static i915_gpu_lifecycle_guard_fn gpu_lifecycle_guard;
static uint64_t gpu_device_generation;

static int gpu_check_lifecycle(enum i915_gpu_lifecycle_operation operation)
{
    int result;

    if (operation != I915_GPU_LIFECYCLE_INIT &&
        operation != I915_GPU_LIFECYCLE_SHUTDOWN) {
        gpu_log("I915_GPU: ERROR: invalid lifecycle operation\r\n");
        return I915_GPU_ERR_LIFECYCLE;
    }
    if (gpu_lifecycle_guard == NULL)
        return 0;
    result = gpu_lifecycle_guard(operation);
    if (result != 0) {
        gpu_log("I915_GPU: lifecycle operation refused by owner guard\r\n");
        return result < 0 ? result : I915_GPU_ERR_LIFECYCLE;
    }
    return 0;
}

int i915_gpu_drv_register_lifecycle_guard(i915_gpu_lifecycle_guard_fn guard)
{
    int result;

    if (tk_get_tid() <= 0) {
        gpu_log("I915_GPU: ERROR: lifecycle registration requires task context\r\n");
        return I915_GPU_ERR_LOCK;
    }
    result = gpu_lock();
    if (result != 0)
        return result;
    if (guard == NULL ||
        (gpu_lifecycle_guard != NULL && gpu_lifecycle_guard != guard)) {
        gpu_log("I915_GPU: ERROR: lifecycle guard cannot be removed/replaced\r\n");
        result = I915_GPU_ERR_LIFECYCLE;
    } else {
        gpu_lifecycle_guard = guard;
    }
    gpu_unlock();
    return result;
}

int i915_gpu_drv_check_lifecycle(enum i915_gpu_lifecycle_operation operation)
{
    int result = gpu_lock();

    if (result != 0)
        return result;
    result = gpu_check_lifecycle(operation);
    gpu_unlock();
    return result;
}

static inline void gpu_outl(uint16_t port, uint32_t value)
{
    __asm__ __volatile__("outl %0, %1" : : "a"(value), "Nd"(port));
}

static inline uint32_t gpu_inl(uint16_t port)
{
    uint32_t value;

    __asm__ __volatile__("inl %1, %0" : "=a"(value) : "Nd"(port));
    return value;
}

/* Intel vendor ID; class code base 0x03 = Display controller. */
#define GPU_PCI_CONFIG_ADDRESS   0x0CF8U
#define GPU_PCI_CONFIG_DATA      0x0CFCU
#define GPU_TEST_VENDOR_INTEL     0x8086U
#define GPU_TEST_DEVICE_ADL_N     0x46D2U
#define GPU_TEST_CLASS_DISPLAY    0x03U

/* PCI Command register bits (offset 0x04, low 16 bits). */
#define GPU_TEST_PCI_CMD_MEM_EN   0x0002U
#define GPU_TEST_PCI_CMD_BUSMASTER 0x0004U

/* BAR0 type/prefetch decode bits (offset 0x10). */
#define GPU_TEST_BAR_TYPE_MASK    0x00000006U
#define GPU_TEST_BAR_TYPE_64BIT   0x00000004U
#define GPU_TEST_BAR_ADDR_MASK    0xFFFFFFF0U
#define GPU_TEST_PCI_BAR2_OFFSET  0x18U
#define GPU_TEST_BAR2_GUEST_BASE  0x90000000U
#define GPU_TEST_BAR2_BYTES       0x10000000U

/* A handful of known display registers (Gen12/Alder Lake offsets within
 * GTTMMADR), used only for the read-only self-check in this step. See
 * README.md for how these offsets were confirmed against the Service
 * VM's i915. */
#define GPU_TEST_REG_TRANSCONF_A  0x70008U
#define GPU_TEST_REG_PLANE_CTL_A  0x70180U
#define GPU_TEST_REG_PLANE_SURF_A 0x7019CU
#define GPU_TEST_REG_PLANE_SURFLIVE_A 0x701ACU

/*
 * Step 2 registers: the rest of Pipe A's transcoder/plane bring-up set,
 * needed to actually perform a mode-set (Step 1 only *read* the three
 * registers above). Offsets confirmed against the Service VM's i915
 * (README.md, "Extracting the real i915 register write sequence" and
 * the live register dump taken while its KMS modeset was active).
 */
#define GPU_TEST_REG_TRANS_DDI_FUNC_CTL_A 0x60400U
#define GPU_TEST_REG_TRANS_DDI_FUNC_CTL2_A 0x60404U
#define GPU_TEST_REG_TRANS_CLK_SEL_A      0x46140U
#define GPU_TEST_REG_PIPESRC_A            0x6001CU
#define GPU_TEST_REG_TRANS_HTOTAL_A       0x60000U
#define GPU_TEST_REG_TRANS_HBLANK_A       0x60004U
#define GPU_TEST_REG_TRANS_HSYNC_A        0x60008U
#define GPU_TEST_REG_TRANS_VTOTAL_A       0x6000CU
#define GPU_TEST_REG_TRANS_VBLANK_A       0x60010U
#define GPU_TEST_REG_TRANS_VSYNC_A        0x60014U
#define GPU_TEST_REG_PIPE_UNK_60028       0x60028U
#define GPU_TEST_REG_PIPE_UNK_6002C       0x6002CU
#define GPU_TEST_REG_PIPE_UNK_6007C       0x6007CU
#define GPU_TEST_REG_PIPE_UNK_60420       0x60420U
#define GPU_TEST_REG_VIDEO_DIP_CTL_A         0x60200U
#define GPU_TEST_REG_VIDEO_DIP_AVI_DATA_A    0x60220U
#define GPU_TEST_VIDEO_DIP_ENABLE_AVI        (1U << 12)
#define GPU_TEST_VIDEO_DIP_DATA_DWORDS       8U
/* These three don't have a settled human-readable name in our notes
 * (never individually decoded against i915_reg.h), but their offsets
 * and values were captured directly from a real, working i915 modeset
 * via kprobe tracing, immediately before the final TRANSCONF enable
 * write -- see README.md. Empirically required for the picture to
 * come up; left unnamed rather than guessing at semantics. */
#define GPU_TEST_REG_TRANS_UNK_70028      0x70028U
#define GPU_TEST_REG_TRANS_UNK_70034      0x70034U
#define GPU_TEST_REG_TRANS_UNK_70038      0x70038U
#define GPU_TEST_REG_PIPE_UNK_7003C       0x7003CU
#define GPU_TEST_REG_PIPE_UNK_70058       0x70058U
#define GPU_TEST_REG_PLANE_STRIDE_A       0x70188U
#define GPU_TEST_REG_PLANE_POS_A          0x7018CU
#define GPU_TEST_REG_PLANE_SIZE_A         0x70190U
#define GPU_TEST_REG_PLANE_OFFSET_A       0x701A4U
#define GPU_TEST_REG_PLANE_COLOR_CTL_A    0x701CCU

/*
 * Step 4 registers: DDI (port) physical output enable + DPLL bring-up,
 * captured the same way as Step 3 (kprobe on fwtable_write32() across a
 * full Service VM i915 unbind -> FLR -> rebind cycle, see README.md,
 * "Step 4: DDI port enable + DPLL bring-up").
 *
 * Missing entirely from Steps 2/3: TRANS_DDI_FUNC_CTL_A only picks
 * *which* DDI port the transcoder's data feeds into -- it does not
 * physically power up that port's output buffer/PHY. Confirmed via
 * `i915_display_info` debugfs on the Service VM that the live,
 * visually-working display is on "[ENCODER:295:DDI B/PHY B]"
 * (HDMI-A-1), i.e. DDI **port B**, not port A -- consistent with the
 * captured TRANS_DDI_FUNC_CTL_A port-select bits, but DDI_BUF_CTL_B
 * itself (the actual port enable) was simply never touched by Steps
 * 2/3, and the DPLL feeding TRANS_CLK_SEL_A was never programmed
 * either. This is believed to be the actual reason for "registers
 * read back correctly, but the screen is black": the pipe/plane
 * pipeline was internally active, but no electrical signal was ever
 * driven out of the port.
 *
 * DDI_BUF_CTL_B (0x64100) is a well-known register (bit 31 = enable).
 * The DPLL0 CFGCR values are generated from the pixel clock using the
 * Linux i915 ICL+ combo-PHY WRPLL algorithm. The DPCLKA clock-mux writes
 * and PHY-lane registers at 0x64300/0x64310 remain captured values.
 */
#define GPU_TEST_REG_DDI_BUF_CTL_B    0x64100U
#define GPU_TEST_PLANE_ENABLE         (1U << 31)
#define GPU_TEST_TRANS_STATE_ENABLE   (1U << 30)
#define GPU_TEST_DDI_BUF_IDLE         (1U << 7)
#define GPU_TEST_REG_SDEISR           0xC4000U
#define GPU_TEST_REG_SHOTPLUG_CTL_DDI 0xC4030U
#define GPU_TEST_HPD_PORT_B_LIVE      (1U << 17)
#define GPU_TEST_HPD_PORT_B_ENABLE    0x00000080U
#define GPU_TEST_HPD_POLL_MS          250U
#define GPU_TEST_HPD_DEBOUNCE_MS      300U
#define GPU_TEST_POWER_WELL_TIMEOUT_MS  500U
#define GPU_TEST_CDCLK_TIMEOUT_MS       20U
#define GPU_TEST_TRANSCODER_TIMEOUT_MS 100U
#define GPU_TEST_DDI_TIMEOUT_MS       20U
#define GPU_TEST_REG_GMBUS0           0xC5100U
#define GPU_TEST_REG_GMBUS1           0xC5104U
#define GPU_TEST_REG_GMBUS2           0xC5108U
#define GPU_TEST_REG_GMBUS3           0xC510CU
#define GPU_TEST_REG_GMBUS4           0xC5110U
#define GPU_TEST_GMBUS_PIN_DPB        2U
#define GPU_TEST_GMBUS_SW_CLR_INT     (1U << 31)
#define GPU_TEST_GMBUS_SW_RDY         (1U << 30)
#define GPU_TEST_GMBUS_CYCLE_WAIT     (1U << 25)
#define GPU_TEST_GMBUS_CYCLE_INDEX    (2U << 25)
#define GPU_TEST_GMBUS_CYCLE_STOP     (4U << 25)
#define GPU_TEST_GMBUS_BYTE_COUNT_SHIFT 16U
#define GPU_TEST_GMBUS_SLAVE_INDEX_SHIFT 8U
#define GPU_TEST_GMBUS_SLAVE_ADDR_SHIFT 1U
#define GPU_TEST_GMBUS_SLAVE_READ     1U
#define GPU_TEST_GMBUS_HW_WAIT_PHASE  (1U << 14)
#define GPU_TEST_GMBUS_HW_RDY         (1U << 11)
#define GPU_TEST_GMBUS_SATOER         (1U << 10)
#define GPU_TEST_GMBUS_ACTIVE         (1U << 9)
#define GPU_TEST_GMBUS_EDID_ADDR      0x50U
#define GPU_TEST_GMBUS_TIMEOUT_MS     50U
#define GPU_TEST_REG_PHY_B_PCS_DW1_GRP 0x6C604U
#define GPU_TEST_REG_PHY_B_PCS_DW1_LN0 0x6C804U
#define GPU_TEST_REG_PHY_B_CL_DW5      0x6C014U
#define GPU_TEST_REG_PHY_B_CL_DW10     0x6C028U
#define GPU_TEST_REG_PHY_B_TX_DW2_LN0  0x6C888U
#define GPU_TEST_REG_PHY_B_TX_DW4_LN0  0x6C890U
#define GPU_TEST_REG_PHY_B_TX_DW5_GRP  0x6C694U
#define GPU_TEST_REG_PHY_B_TX_DW5_LN0  0x6C894U
#define GPU_TEST_REG_PHY_B_TX_DW7_LN0  0x6C89CU
#define GPU_TEST_PHY_LANE_STRIDE        0x100U
#define GPU_TEST_PHY_COMMON_KEEPER_EN   (1U << 26)
#define GPU_TEST_PHY_LOADGEN_SELECT     (1U << 31)
#define GPU_TEST_PHY_SUS_CLOCK_CONFIG   0x3U
#define GPU_TEST_PHY_TX_TRAINING_EN     (1U << 31)
#define GPU_TEST_PHY_TAP2_DISABLE       (1U << 30)
#define GPU_TEST_PHY_TAP3_DISABLE       (1U << 29)
#define GPU_TEST_PHY_CURSOR_PROGRAM     (1U << 26)
#define GPU_TEST_PHY_COEFF_POLARITY     (1U << 25)
#define GPU_TEST_PHY_SCALING_MODE_MASK  (7U << 18)
#define GPU_TEST_PHY_SCALING_MODE_2     (2U << 18)
#define GPU_TEST_PHY_RTERM_MASK         (7U << 3)
#define GPU_TEST_PHY_RTERM_6            (6U << 3)
#define GPU_TEST_PHY_SWING_MASK         ((1U << 15) | (7U << 11))
#define GPU_TEST_PHY_SWING_SELECT_10    ((1U << 15) | (2U << 11))
#define GPU_TEST_PHY_RCOMP_MASK         0xFFU
#define GPU_TEST_PHY_RCOMP_0X98         0x98U
#define GPU_TEST_PHY_POST_CURSOR_MASK   ((0x3FU << 12) | (0x3FU << 6))
#define GPU_TEST_PHY_CURSOR_COEFF_MASK  0x3FU
#define GPU_TEST_PHY_CURSOR_COEFF_0X3F  0x3FU
#define GPU_TEST_PHY_N_SCALAR_MASK      (0x7FU << 24)
#define GPU_TEST_PHY_N_SCALAR_0X60      (0x60U << 24)
#define GPU_TEST_PHY_PWR_DOWN_LN_MASK   (0xFU << 4)
#define GPU_TEST_REG_DPCLKA_CFGCR0    0x164280U
#define GPU_TEST_REG_DPLL0_CFGCR0     0x164284U
#define GPU_TEST_REG_DPLL0_CFGCR1     0x164288U
#define GPU_TEST_REG_DPLL_UNK_45250   0x45250U
#define GPU_TEST_REG_WM_LINETIME_A    0x45270U
#define GPU_TEST_REG_DPLL0_ENABLE     0x46010U
#define GPU_TEST_DPLL_ENABLE          (1U << 31)
#define GPU_TEST_DPLL_LOCK            (1U << 30)
#define GPU_TEST_DPLL_POWER_ENABLE    (1U << 27)
#define GPU_TEST_DPLL_POWER_STATE     (1U << 26)
#define GPU_TEST_DPLL_TIMEOUT_MS      1U
#define GPU_TEST_DPLL_REF_CLOCK_KHZ   19200U

/*
 * Captured register values (see README.md for provenance):
 *  - The TRANSCONF/TRANS_DDI_FUNC_CTL/TRANS_CLK_SEL/PIPESRC/UNK_* values
 *    are the exact writes i915 issued for Pipe A, captured via kprobe on
 *    fwtable_write32(), confirmed reproducible across repeat unbind/
 *    FLR/rebind cycles.
 *  - The PLANE_* values (format/geometry only, not clock/port related,
 *    so not tied to i915's dynamic DPLL/port allocation) are copied
 *    from a live register dump of the Service VM's currently-active,
 *    visually-confirmed-correct 1920x1080 KMS modeset.
 *  - PLANE_SURF_A is deliberately NOT here: Step 2 computes its own,
 *    pointing at its own GTT-mapped framebuffer (see below), not at
 *    whatever i915 happened to be using.
 */
#define GPU_TEST_VAL_TRANSCONF_TEARDOWN      0x40000000U
#define GPU_TEST_VAL_TRANS_DDI_FUNC_CTL_A    0x90030000U
#define GPU_TEST_VAL_TRANS_CLK_SEL_A         0x20000000U
#define GPU_TEST_VAL_TRANSCONF_DISABLE       0x00000000U
#define GPU_TEST_VAL_TRANS_UNK_70034         0x00000000U
#define GPU_TEST_VAL_TRANS_UNK_70038         0x40008080U
#define GPU_TEST_VAL_TRANS_UNK_70028         0x00002A0FU
#define GPU_TEST_VAL_TRANSCONF_ENABLE        0x80000000U
#define GPU_TEST_VAL_PLANE_CTL_A             0x94000000U /* ENABLE=1, XRGB8888, linear */

/*
 * Xe_LPD power domains used by Pipe A -> DDI B. PW1 is DMC-managed and
 * remains on; Pipe A's PW_A and DDI B's I/O well are driver-requested.
 */
#define GPU_TEST_REG_PWR_WELL_CTL2      0x45404U
#define GPU_TEST_REG_PWR_WELL_CTL_DDI2  0x45454U
#define GPU_TEST_PWR_WELL_STATE(index)  (1U << ((index) * 2U))
#define GPU_TEST_PWR_WELL_REQUEST(index) (2U << ((index) * 2U))
#define GPU_TEST_PWR_WELL_PW1_INDEX     0U
#define GPU_TEST_PWR_WELL_PW_A_INDEX    5U
#define GPU_TEST_PWR_WELL_DDI_B_INDEX   1U
#define GPU_TEST_REG_PW_UNK_45504    0x45504U
#define GPU_TEST_REG_PW_UNK_45520    0x45520U
#define GPU_TEST_REG_CDCLK_CTL       0x46000U
#define GPU_TEST_REG_BXT_DE_PLL_ENABLE 0x46070U
#define GPU_TEST_BXT_DE_PLL_ENABLE    (1U << 31)
#define GPU_TEST_BXT_DE_PLL_LOCK      (1U << 30)
#define GPU_TEST_BXT_DE_PLL_RATIO_MASK 0xFFU
#define GPU_TEST_CDCLK_REF_KHZ        38400U
#define GPU_TEST_CDCLK_PIXELS_PER_CYCLE 2U
#define GPU_TEST_CDCLK_CD2X_DIV_MASK  (3U << 22)
#define GPU_TEST_CDCLK_CD2X_DIV_1     (0U << 22)
#define GPU_TEST_CDCLK_CD2X_DIV_1_5   (1U << 22)
#define GPU_TEST_CDCLK_PIPE_MASK      (7U << 19)
#define GPU_TEST_CDCLK_PIPE_NONE      (7U << 19)
#define GPU_TEST_CDCLK_FREQ_MASK      0x7FFU
#define GPU_TEST_REG_PW_UNK_46430    0x46430U
#define GPU_TEST_REG_PW_UNK_46434    0x46434U
#define GPU_TEST_REG_PW_UNK_46540    0x46540U
#define GPU_TEST_REG_PW_UNK_4654C    0x4654CU
#define GPU_TEST_REG_PW_UNK_46550    0x46550U
#define GPU_TEST_REG_PW_UNK_46554    0x46554U
#define GPU_TEST_REG_PW_UNK_46558    0x46558U
#define GPU_TEST_REG_GT_FW_UNK_A008  0xA008U
#define GPU_TEST_REG_GT_FW_UNK_A024  0xA024U
#define GPU_TEST_REG_GT_FW_UNK_A168  0xA168U
#define GPU_TEST_REG_GEN12_GUC_TLB_INV_CR 0xCEE8U
#define GPU_TEST_REG_GEN12_FAULT_TLB_DATA0 0xCEB8U
#define GPU_TEST_REG_GEN12_FAULT_TLB_DATA1 0xCEBCU
#define GPU_TEST_REG_GEN12_RING_FAULT      0xCEC4U
#define GPU_TEST_RING_FAULT_VALID         1U

/* Full-screen 1920x1080 XRGB8888 test framebuffer + GGTT mapping. */
#define GPU_TEST_FB_WIDTH         I915_GPU_WIDTH
#define GPU_TEST_FB_HEIGHT        I915_GPU_HEIGHT
#define GPU_TEST_FB_BYTES_PER_PX  4U /* XRGB8888 */
#define GPU_TEST_FB_STRIDE_BYTES  (GPU_TEST_FB_WIDTH * GPU_TEST_FB_BYTES_PER_PX)
#define GPU_TEST_FB_BYTES         (GPU_TEST_FB_STRIDE_BYTES * GPU_TEST_FB_HEIGHT)
#define GPU_TEST_PAGE_SIZE        4096U
#define GPU_TEST_FB_PAGES         (GPU_TEST_FB_BYTES / GPU_TEST_PAGE_SIZE)
/* PLANE_STRIDE_A format (linear, SKL+): stride in 64-byte units. */
#define GPU_TEST_VAL_PLANE_STRIDE_A (GPU_TEST_FB_STRIDE_BYTES / 64U)

/*
 * GGTT (Global Graphics Translation Table) PTE array offset within
 * BAR0. Empirically confirmed on this exact hardware (Alder Lake-N,
 * 16 MiB BAR0): register space occupies the first half (0-8 MiB), the
 * PTE array occupies the second half (8 MiB-16 MiB), one 8-byte PTE
 * per 4 KiB aperture page. Confirmed by reading, from the Service VM,
 * the live PTE backing i915's own currently-active PLANE_SURF offset
 * and observing it decodes to an address inside the "Graphics Stolen
 * Memory" range reported by /proc/iomem, with neighboring PTEs
 * pointing at consecutive physical pages as expected for a linear
 * framebuffer.
 */
#define GPU_TEST_GGTT_PTE_OFFSET  0x800000U
#define GPU_TEST_PTE_VALID        0x1U
/*
 * Use a nonzero aperture offset so PLANE_SURF differs from its reset
 * value and PLANE_SURFLIVE can prove that the update was latched.
 */
#define GPU_TEST_APERTURE_OFFSET  0x01000000U
/*
 * This machine's Graphics Stolen Memory is 0x6c800000-0x6fffffff.
 * Working i915 scanout PTEs point into this range (for example
 * 0x6c821001). Keep the test buffer well inside the same region and
 * access it through BAR2/GGTT rather than assuming guest RAM GPAs are
 * directly usable as GPU physical addresses.
 */
#define GPU_TEST_STOLEN_FB_PHYS   0x6C821000ULL

/*
 * Double buffering: two scanout surfaces in Graphics Stolen Memory,
 * each mapped at its own aperture offset. The CPU always draws into
 * gpu_test_framebuffer (cacheable guest RAM); presents copy the changed
 * region into the hidden surface and flip PLANE_SURF to it. Surface 1
 * starts on the 64 KiB boundary after surface 0 and ends at 0x6D7F9000,
 * well inside the 0x6c800000-0x6fffffff stolen range, which is used
 * exclusively by this driver while the GPU is passed through.
 */
#define GPU_BUFFER_COUNT          2U
#define GPU_DIRTY_TILE_SIZE 16U
#define GPU_DIRTY_TILE_COLUMNS \
    ((I915_GPU_WIDTH + GPU_DIRTY_TILE_SIZE - 1U) / GPU_DIRTY_TILE_SIZE)
#define GPU_DIRTY_TILE_ROWS \
    ((I915_GPU_HEIGHT + GPU_DIRTY_TILE_SIZE - 1U) / GPU_DIRTY_TILE_SIZE)
#define GPU_DIRTY_TILE_COUNT \
    (GPU_DIRTY_TILE_COLUMNS * GPU_DIRTY_TILE_ROWS)
#define GPU_DIRTY_TILE_WORDS ((GPU_DIRTY_TILE_COUNT + 31U) / 32U)
#define GPU_DIRTY_MAX_RECT_RUNS 128U
#define GPU_APERTURE_OFFSET_1     0x01800000U
#define GPU_STOLEN_FB_PHYS_1      0x6D010000ULL
/* Pipe A frame counter; changes once per displayed frame. */
#define GPU_TEST_REG_PIPE_FRMCOUNT_A 0x70040U
/* Upper bound for one flip to latch; covers the slowest (50 Hz) mode. */
#define GPU_FLIP_TIMEOUT_MS       100U

static uint8_t gpu_test_framebuffer[GPU_TEST_FB_BYTES]
    __attribute__((aligned(GPU_TEST_PAGE_SIZE)));

/*
 * Diagnostic-only registers, added to tell apart two different causes
 * for an all-0xFFFFFFFF readback of the display registers above:
 *
 *  - FORCEWAKE_ACK_HSW (0x130044): always-on domain, Gen9+. i915 itself
 *    polls this register (without ever requesting forcewake first) to
 *    check the current ack state, so it must be readable purely from
 *    the "always on" power well -- it does NOT require the display
 *    power wells (PW1/PW2/pipe wells) to be up. If this also reads
 *    back 0xFFFFFFFF, the BAR0 GPA->HPA EPT mapping itself is not
 *    working (the MMIO access never reaches real hardware). If it
 *    reads back something other than 0xFFFFFFFF, the mapping is fine
 *    and the display registers are simply reading 0xFFFFFFFF because
 *    their power wells are gated off (expected, since nothing has
 *    powered them back up since the Service VM's i915 released the
 *    device).
 *  - NDE_RSTWRN_OPT (0x46408): another always-on/"north display engine"
 *    reset handshake register, used as a second independent
 *    always-on data point.
 */
#define GPU_TEST_REG_FORCEWAKE_ACK 0x130044U
#define GPU_TEST_REG_NDE_RSTWRN    0x46408U

struct gpu_test_device {
    unsigned int bus;
    unsigned int device;
    unsigned int function;
    unsigned int vendor_id;
    unsigned int device_id;
    uint64_t bar0_phys;
    unsigned int bar0_is_64bit;
    volatile uint8_t *bar0_virt;
    uint64_t bar2_phys;
    unsigned int bar2_is_64bit;
    volatile uint8_t *bar2_virt;
    int found;
    /* Command/Status (offset 0x04) before and after we try to force
     * Memory Space Enable + Bus Master Enable on, for diagnosing
     * whether that write actually stuck (see gpu_test_discover()). */
    unsigned int command_status_before;
    unsigned int command_status_after;
};

static struct gpu_test_device gpu_device;
static int gpu_device_ready;
static int gpu_display_started;
static int gpu_display_power_acquired;
static int gpu_power_pw1_requested;
static int gpu_power_pw1_original_request;
static int gpu_power_pipe_a_requested;
static int gpu_power_ddi_b_requested;
static int gpu_cdclk_valid;
static int gpu_cdclk_saved_valid;
static uint32_t gpu_cdclk_khz;
static uint32_t gpu_cdclk_pll_ratio;
static uint32_t gpu_cdclk_saved_control;
static uint32_t gpu_cdclk_saved_pll;
struct gpu_cdclk_config {
    uint32_t frequency_khz;
    uint32_t pll_ratio;
    uint32_t cd2x_divider;
    uint32_t cdclk_ctl;
};

static int gpu_calculate_cdclk(uint32_t pixel_clock_khz,
                               struct gpu_cdclk_config *config);
static int gpu_program_cdclk(const struct gpu_test_device *dev,
                             const struct gpu_cdclk_config *config);
static uint32_t gpu_draw_width = I915_GPU_WIDTH;
static uint32_t gpu_draw_height = I915_GPU_HEIGHT;
static struct i915_gpu_clip_rect gpu_clip = {
    0U, 0U, I915_GPU_WIDTH, I915_GPU_HEIGHT
};
static void gpu_reset_clip_internal(void);

static const uint32_t gpu_surface_offsets[GPU_BUFFER_COUNT] = {
    GPU_TEST_APERTURE_OFFSET, GPU_APERTURE_OFFSET_1
};
static const uint64_t gpu_surface_phys[GPU_BUFFER_COUNT] = {
    GPU_TEST_STOLEN_FB_PHYS, GPU_STOLEN_FB_PHYS_1
};

/* Half-open rectangle [x0, x1) x [y0, y1); empty when x0 >= x1. */
struct gpu_rect {
    uint32_t x0;
    uint32_t y0;
    uint32_t x1;
    uint32_t y1;
};

/* Surface currently scanned out; the other one is the back buffer. */
static uint32_t gpu_front_buffer;
/* Dirty 16x16 tiles not yet copied into each surface. */
static uint32_t gpu_pending[GPU_BUFFER_COUNT][GPU_DIRTY_TILE_WORDS];
/* Set by drawing after the last present; cleared by a present. */
static int gpu_dirty_since_present;
static struct i915_gpu_scanout_access *gpu_scanout_access_owner;
static int gpu_scanout_access_is_active(const char *operation);

static uint32_t gpu_front_offset(void)
{
    return gpu_surface_offsets[gpu_front_buffer];
}

static void gpu_pending_clear(uint32_t surface)
{
    if (surface < GPU_BUFFER_COUNT) {
        memset(gpu_pending[surface], 0, sizeof(gpu_pending[surface]));
    }
}

static void gpu_pending_mark(uint32_t surface, uint32_t x0, uint32_t y0,
                             uint32_t x1, uint32_t y1)
{
    uint32_t tile_x0, tile_y0, tile_x1, tile_y1, tile_y;

    if (surface >= GPU_BUFFER_COUNT || x0 >= x1 || y0 >= y1 ||
        x0 >= I915_GPU_WIDTH || y0 >= I915_GPU_HEIGHT) {
        return;
    }
    if (x1 > I915_GPU_WIDTH)
        x1 = I915_GPU_WIDTH;
    if (y1 > I915_GPU_HEIGHT)
        y1 = I915_GPU_HEIGHT;
    tile_x0 = x0 / GPU_DIRTY_TILE_SIZE;
    tile_y0 = y0 / GPU_DIRTY_TILE_SIZE;
    tile_x1 = (x1 - 1U) / GPU_DIRTY_TILE_SIZE;
    tile_y1 = (y1 - 1U) / GPU_DIRTY_TILE_SIZE;
    for (tile_y = tile_y0; tile_y <= tile_y1; tile_y++) {
        uint32_t tile_x;

        for (tile_x = tile_x0; tile_x <= tile_x1; tile_x++) {
            uint32_t bit = tile_y * GPU_DIRTY_TILE_COLUMNS + tile_x;

            gpu_pending[surface][bit / 32U] |= 1U << (bit & 31U);
        }
    }
}

static int gpu_pending_test(uint32_t surface, uint32_t tile_x,
                            uint32_t tile_y)
{
    uint32_t bit = tile_y * GPU_DIRTY_TILE_COLUMNS + tile_x;

    return (gpu_pending[surface][bit / 32U] &
            (1U << (bit & 31U))) != 0U;
}

static int gpu_pending_run_matches(uint32_t surface, uint32_t tile_y,
                                   uint32_t x0, uint32_t x1,
                                   uint32_t columns)
{
    uint32_t tile_x;

    if (x0 != 0U && gpu_pending_test(surface, x0 - 1U, tile_y))
        return 0;
    for (tile_x = x0; tile_x < x1; tile_x++) {
        if (!gpu_pending_test(surface, tile_x, tile_y))
            return 0;
    }
    return x1 == columns || !gpu_pending_test(surface, x1, tile_y);
}

static uint32_t gpu_pending_rect_count_raw(uint32_t surface)
{
    uint32_t count = 0U, tile_y;

    if (surface >= GPU_BUFFER_COUNT)
        return 0U;
    for (tile_y = 0U; tile_y < (gpu_draw_height +
            GPU_DIRTY_TILE_SIZE - 1U) / GPU_DIRTY_TILE_SIZE; tile_y++) {
        uint32_t tile_x = 0U;

        while (tile_x < (gpu_draw_width +
                GPU_DIRTY_TILE_SIZE - 1U) / GPU_DIRTY_TILE_SIZE) {
            uint32_t x0, x1;

            if (!gpu_pending_test(surface, tile_x, tile_y)) {
                tile_x++;
                continue;
            }
            x0 = tile_x;
            do {
                tile_x++;
            } while (tile_x < (gpu_draw_width +
                         GPU_DIRTY_TILE_SIZE - 1U) /
                         GPU_DIRTY_TILE_SIZE &&
                     gpu_pending_test(surface, tile_x, tile_y));
            x1 = tile_x;
            if (tile_y == 0U ||
                !gpu_pending_run_matches(surface, tile_y - 1U,
                    x0, x1, (gpu_draw_width + GPU_DIRTY_TILE_SIZE - 1U) /
                    GPU_DIRTY_TILE_SIZE))
                count++;
        }
    }
    return count;
}

static uint32_t gpu_pending_rect_count(uint32_t surface)
{
    uint32_t count = gpu_pending_rect_count_raw(surface);

    return count > GPU_DIRTY_MAX_RECT_RUNS ? 1U : count;
}

static int gpu_pending_get_rect(uint32_t surface, uint32_t rect_index,
                                struct i915_gpu_dirty_rect *rect)
{
    uint32_t tile_y, current = 0U;

    if (surface >= GPU_BUFFER_COUNT || rect == NULL)
        return -1;
    if (gpu_pending_rect_count_raw(surface) > GPU_DIRTY_MAX_RECT_RUNS) {
        uint32_t min_x = GPU_DIRTY_TILE_COLUMNS;
        uint32_t min_y = GPU_DIRTY_TILE_ROWS;
        uint32_t max_x = 0U, max_y = 0U;

        if (rect_index != 0U)
            return -1;
        for (tile_y = 0U; tile_y < (gpu_draw_height +
                GPU_DIRTY_TILE_SIZE - 1U) / GPU_DIRTY_TILE_SIZE; tile_y++) {
            uint32_t tile_x;

            for (tile_x = 0U; tile_x < (gpu_draw_width +
                    GPU_DIRTY_TILE_SIZE - 1U) / GPU_DIRTY_TILE_SIZE;
                 tile_x++) {
                if (!gpu_pending_test(surface, tile_x, tile_y))
                    continue;
                if (tile_x < min_x)
                    min_x = tile_x;
                if (tile_y < min_y)
                    min_y = tile_y;
                if (tile_x + 1U > max_x)
                    max_x = tile_x + 1U;
                if (tile_y + 1U > max_y)
                    max_y = tile_y + 1U;
            }
        }
        if (min_x == GPU_DIRTY_TILE_COLUMNS)
            return -1;
        rect->x = min_x * GPU_DIRTY_TILE_SIZE;
        rect->y = min_y * GPU_DIRTY_TILE_SIZE;
        rect->width = max_x * GPU_DIRTY_TILE_SIZE - rect->x;
        rect->height = max_y * GPU_DIRTY_TILE_SIZE - rect->y;
        if (rect->x + rect->width > gpu_draw_width)
            rect->width = gpu_draw_width - rect->x;
        if (rect->y + rect->height > gpu_draw_height)
            rect->height = gpu_draw_height - rect->y;
        return 0;
    }
    for (tile_y = 0U; tile_y < (gpu_draw_height +
            GPU_DIRTY_TILE_SIZE - 1U) / GPU_DIRTY_TILE_SIZE; tile_y++) {
        uint32_t tile_x = 0U;
        uint32_t columns = (gpu_draw_width + GPU_DIRTY_TILE_SIZE - 1U) /
            GPU_DIRTY_TILE_SIZE;

        while (tile_x < columns) {
            uint32_t x0, x1, y0, y1;

            if (!gpu_pending_test(surface, tile_x, tile_y)) {
                tile_x++;
                continue;
            }
            x0 = tile_x;
            do {
                tile_x++;
            } while (tile_x < columns &&
                     gpu_pending_test(surface, tile_x, tile_y));
            x1 = tile_x;
            if (tile_y != 0U &&
                gpu_pending_run_matches(surface, tile_y - 1U, x0, x1,
                                        columns))
                continue;
            if (current++ != rect_index)
                continue;
            y0 = tile_y * GPU_DIRTY_TILE_SIZE;
            y1 = tile_y + 1U;
            while (y1 < (gpu_draw_height + GPU_DIRTY_TILE_SIZE - 1U) /
                   GPU_DIRTY_TILE_SIZE &&
                   gpu_pending_run_matches(surface, y1, x0, x1, columns))
                y1++;
            y1 *= GPU_DIRTY_TILE_SIZE;
            if (y1 > gpu_draw_height)
                y1 = gpu_draw_height;
            rect->x = x0 * GPU_DIRTY_TILE_SIZE;
            rect->y = y0;
            rect->width = x1 * GPU_DIRTY_TILE_SIZE - rect->x;
            if (rect->x + rect->width > gpu_draw_width)
                rect->width = gpu_draw_width - rect->x;
            rect->height = y1 - y0;
            return 0;
        }
    }
    return -1;
}

/* Records a framebuffer change that both surfaces must eventually get. */
static void gpu_mark_dirty(uint32_t x, uint32_t y,
                           uint32_t width, uint32_t height)
{
    uint32_t x1;
    uint32_t y1;
    uint32_t index;

    if (width == 0U || height == 0U ||
        x >= I915_GPU_WIDTH || y >= I915_GPU_HEIGHT) {
        return;
    }
    x1 = (width > I915_GPU_WIDTH - x) ? I915_GPU_WIDTH : x + width;
    y1 = (height > I915_GPU_HEIGHT - y) ? I915_GPU_HEIGHT : y + height;
    for (index = 0U; index < GPU_BUFFER_COUNT; index++) {
        gpu_pending_mark(index, x, y, x1, y1);
    }
    gpu_dirty_since_present = 1;
}

struct gpu_fixed_mode {
    struct i915_gpu_mode_info info;
    uint32_t cea_vic;
    uint32_t htotal;
    uint32_t hsync_start;
    uint32_t hsync_end;
    uint32_t vtotal;
    uint32_t vsync_start;
    uint32_t vsync_end;
};

static const struct gpu_fixed_mode gpu_fixed_modes[] = {
    {
        { I915_GPU_MODE_1920X1080_60, 1920U, 1080U, 60U, 148500U },
        16U,
        2200U, 2008U, 2052U, 1125U, 1084U, 1089U
    },
    {
        { I915_GPU_MODE_1280X720_60, 1280U, 720U, 60U, 74250U },
        4U,
        1650U, 1390U, 1430U, 750U, 725U, 730U
    },
    {
        { I915_GPU_MODE_1920X1080_5994, 1920U, 1080U, 60U, 148352U },
        16U,
        2200U, 2008U, 2052U, 1125U, 1084U, 1089U
    },
    {
        { I915_GPU_MODE_1920X1080_50, 1920U, 1080U, 50U, 148500U },
        31U,
        2640U, 2448U, 2492U, 1125U, 1084U, 1089U
    },
    {
        { I915_GPU_MODE_1600X900_60, 1600U, 900U, 60U, 108000U },
        0U,
        1800U, 1624U, 1704U, 1000U, 901U, 904U
    },
    {
        { I915_GPU_MODE_1280X1024_75, 1280U, 1024U, 75U, 135000U },
        0U,
        1688U, 1296U, 1440U, 1066U, 1025U, 1028U
    },
    {
        { I915_GPU_MODE_1280X1024_60, 1280U, 1024U, 60U, 108000U },
        0U,
        1688U, 1328U, 1440U, 1066U, 1025U, 1028U
    },
    {
        { I915_GPU_MODE_1152X864_75, 1152U, 864U, 75U, 108000U },
        0U,
        1600U, 1216U, 1344U, 900U, 865U, 868U
    },
    {
        { I915_GPU_MODE_1280X720_75, 1280U, 720U, 75U, 95681U },
        0U,
        1696U, 1352U, 1488U, 752U, 721U, 724U
    },
    {
        { I915_GPU_MODE_1280X720_5994, 1280U, 720U, 60U, 74176U },
        4U,
        1650U, 1390U, 1430U, 750U, 725U, 730U
    },
    {
        { I915_GPU_MODE_1280X720_50, 1280U, 720U, 50U, 74250U },
        19U,
        1980U, 1720U, 1760U, 750U, 725U, 730U
    },
    {
        { I915_GPU_MODE_1024X768_75, 1024U, 768U, 75U, 78750U },
        0U,
        1312U, 1040U, 1136U, 800U, 769U, 772U
    },
    {
        { I915_GPU_MODE_1024X768_60, 1024U, 768U, 60U, 65000U },
        0U,
        1344U, 1048U, 1184U, 806U, 771U, 777U
    },
    {
        { I915_GPU_MODE_800X600_75, 800U, 600U, 75U, 49500U },
        0U,
        1056U, 816U, 896U, 625U, 601U, 604U
    },
    {
        { I915_GPU_MODE_800X600_60, 800U, 600U, 60U, 40000U },
        0U,
        1056U, 840U, 968U, 628U, 601U, 605U
    },
    {
        { I915_GPU_MODE_720X576_50, 720U, 576U, 50U, 27000U },
        17U,
        864U, 732U, 796U, 625U, 581U, 586U
    },
    {
        { I915_GPU_MODE_720X480_5994, 720U, 480U, 60U, 27027U },
        2U,
        858U, 736U, 798U, 525U, 489U, 495U
    },
    {
        { I915_GPU_MODE_720X480_60, 720U, 480U, 60U, 27000U },
        2U,
        858U, 736U, 798U, 525U, 489U, 495U
    },
    {
        { I915_GPU_MODE_640X480_75, 640U, 480U, 75U, 31500U },
        0U,
        840U, 656U, 720U, 500U, 481U, 484U
    },
    {
        { I915_GPU_MODE_640X480_60, 640U, 480U, 60U, 25200U },
        1U,
        800U, 656U, 752U, 525U, 490U, 492U
    },
    {
        { I915_GPU_MODE_640X480_5994, 640U, 480U, 60U, 25175U },
        1U,
        800U, 656U, 752U, 525U, 490U, 492U
    },
    {
        { I915_GPU_MODE_720X400_70, 720U, 400U, 70U, 28320U },
        0U,
        900U, 738U, 846U, 449U, 412U, 414U
    }
};

static const struct gpu_fixed_mode *gpu_selected_mode = &gpu_fixed_modes[0];

static const struct gpu_fixed_mode *gpu_find_fixed_mode(
    enum i915_gpu_display_mode mode)
{
    uint32_t index;

    for (index = 0U;
         index < sizeof(gpu_fixed_modes) / sizeof(gpu_fixed_modes[0]);
         index++) {
        if (gpu_fixed_modes[index].info.mode == mode) {
            return &gpu_fixed_modes[index];
        }
    }
    return NULL;
}

static uint32_t gpu_pack_timing(uint32_t start, uint32_t end)
{
    return ((end - 1U) << 16) | (start - 1U);
}

static uint32_t gpu_mode_pipe_source(const struct gpu_fixed_mode *mode)
{
    return gpu_pack_timing(mode->info.height, mode->info.width);
}

static uint32_t gpu_mode_htotal(const struct gpu_fixed_mode *mode)
{
    return gpu_pack_timing(mode->info.width, mode->htotal);
}

static uint32_t gpu_mode_hsync(const struct gpu_fixed_mode *mode)
{
    return gpu_pack_timing(mode->hsync_start, mode->hsync_end);
}

static uint32_t gpu_mode_vtotal(const struct gpu_fixed_mode *mode)
{
    return gpu_pack_timing(mode->info.height, mode->vtotal);
}

static uint32_t gpu_mode_vblank(const struct gpu_fixed_mode *mode)
{
    return gpu_pack_timing(1U, mode->vtotal);
}

static uint32_t gpu_mode_vsync(const struct gpu_fixed_mode *mode)
{
    return gpu_pack_timing(mode->vsync_start, mode->vsync_end);
}

static uint32_t gpu_mode_line_time(const struct gpu_fixed_mode *mode)
{
    uint64_t numerator = (uint64_t)mode->htotal * 8000U;

    return (uint32_t)((numerator + mode->info.pixel_clock_khz - 1U) /
        mode->info.pixel_clock_khz);
}

static void gpu_build_avi_infoframe(const struct gpu_fixed_mode *mode,
                                    uint32_t *data)
{
    uint32_t picture_aspect = 0U;
    uint32_t quantization = 2U;
    uint32_t checksum;
    uint32_t index;

    if (mode->cea_vic == 1U || mode->cea_vic == 2U ||
        mode->cea_vic == 17U) {
        picture_aspect = 1U;
    } else if (mode->cea_vic != 0U) {
        picture_aspect = 2U;
    }
    if (mode->cea_vic > 1U) {
        quantization = 1U;
    }

    for (index = 0U; index < GPU_TEST_VIDEO_DIP_DATA_DWORDS; index++) {
        data[index] = 0U;
    }
    data[0] = 0x000D0282U;
    data[1] = (0x12U << 8) |
        ((picture_aspect << 4 | 0x08U) << 16) |
        (quantization << 26);
    data[2] = mode->cea_vic;

    checksum = 0x82U + 0x02U + 0x0DU + 0x12U +
        (picture_aspect << 4 | 0x08U) + (quantization << 2) +
        mode->cea_vic;
    data[1] |= (0U - checksum) & 0xFFU;
}

static uint32_t gpu_pci_read32(unsigned int bus, unsigned int device,
                               unsigned int function, unsigned int offset)
{
    uint32_t address = 0x80000000U |
        ((bus & 0xffU) << 16) |
        ((device & 0x1fU) << 11) |
        ((function & 0x07U) << 8) |
        (offset & 0xfcU);

    gpu_outl(GPU_PCI_CONFIG_ADDRESS, address);
    return gpu_inl(GPU_PCI_CONFIG_DATA);
}

static void gpu_test_pci_write32(unsigned int bus, unsigned int device,
                                  unsigned int function, unsigned int offset,
                                  unsigned int value)
{
    unsigned int address;

    address = 0x80000000U |
              ((bus & 0xffU) << 16) |
              ((device & 0x1fU) << 11) |
              ((function & 0x07U) << 8) |
              (offset & 0xfcU);
    gpu_outl(GPU_PCI_CONFIG_ADDRESS, address);
    gpu_outl(GPU_PCI_CONFIG_DATA, value);
}

/*
 * Scans bus 0 (ACRN presents passthrough devices there, per the "-s
 * SLOT,passthru,bus/dev/fun" acrn-dm device model syntax used in
 * launch-etkernel-test.sh) for an Intel display-class device, reads its
 * BAR0, and ensures Memory Space + Bus Master are enabled in the
 * Command register (acrn-dm's passthru device model normally already
 * enables both, but this makes the dependency explicit rather than
 * assumed).
 */
static int gpu_test_discover(struct gpu_test_device *dev)
{
    unsigned int device, function;

    dev->found = 0;

    for (device = 0; device < 32U; device++) {
        for (function = 0; function < 8U; function++) {
            unsigned int id = gpu_pci_read32(0, device, function, 0x00);
            unsigned int vendor_id = id & 0xffffU;
            unsigned int device_id = (id >> 16) & 0xffffU;
            unsigned int class_rev;
            unsigned int base_class;
            unsigned int command_status;
            unsigned int bar0_lo;
            unsigned int bar2_lo;

            if (vendor_id == 0xffffU) {
                if (function == 0U) {
                    break;
                }
                continue;
            }
            if (vendor_id != GPU_TEST_VENDOR_INTEL) {
                continue;
            }
            if (device_id != GPU_TEST_DEVICE_ADL_N) {
                continue;
            }

            class_rev = gpu_pci_read32(0, device, function, 0x08);
            base_class = (class_rev >> 24) & 0xffU;
            if (base_class != GPU_TEST_CLASS_DISPLAY) {
                continue;
            }

            dev->bus = 0;
            dev->device = device;
            dev->function = function;
            dev->vendor_id = vendor_id;
            dev->device_id = device_id;

            /* Ensure Memory Space Enable + Bus Master Enable. */
            command_status = gpu_pci_read32(0, device, function, 0x04);
            dev->command_status_before = command_status;
            if ((command_status & (GPU_TEST_PCI_CMD_MEM_EN |
                                    GPU_TEST_PCI_CMD_BUSMASTER)) !=
                (GPU_TEST_PCI_CMD_MEM_EN | GPU_TEST_PCI_CMD_BUSMASTER)) {
                gpu_test_pci_write32(0, device, function, 0x04,
                    (command_status & 0xffff0000U) |
                    (command_status & 0xffffU) |
                    GPU_TEST_PCI_CMD_MEM_EN | GPU_TEST_PCI_CMD_BUSMASTER);
            }
            dev->command_status_after =
                gpu_pci_read32(0, device, function, 0x04);

            bar0_lo = gpu_pci_read32(0, device, function, 0x10);
            dev->bar0_is_64bit =
                (bar0_lo & GPU_TEST_BAR_TYPE_MASK) == GPU_TEST_BAR_TYPE_64BIT;

            if (dev->bar0_is_64bit) {
                unsigned int bar0_hi =
                    gpu_pci_read32(0, device, function, 0x14);
                dev->bar0_phys =
                    ((uint64_t)bar0_hi << 32) |
                    (uint64_t)(bar0_lo & GPU_TEST_BAR_ADDR_MASK);
            } else {
                dev->bar0_phys = (uint64_t)(bar0_lo & GPU_TEST_BAR_ADDR_MASK);
            }

            bar2_lo = gpu_pci_read32(0, device, function,
                GPU_TEST_PCI_BAR2_OFFSET);
            dev->bar2_is_64bit =
                (bar2_lo & GPU_TEST_BAR_TYPE_MASK) == GPU_TEST_BAR_TYPE_64BIT;
            /*
             * acrn-dm initially assigns this 256 MiB BAR above 4 GiB
             * (0x4000000000 on this target). A 32-bit T-Kernel pointer
             * cannot address that GPA. Reprogram the guest-visible BAR
             * below 4 GiB; ACRN's passthrough BAR handler maps this GPA
             * to the unchanged host BAR HPA.
             */
            gpu_test_pci_write32(0, device, function,
                GPU_TEST_PCI_BAR2_OFFSET,
                GPU_TEST_BAR2_GUEST_BASE |
                    (bar2_lo & ~GPU_TEST_BAR_ADDR_MASK));
            if (dev->bar2_is_64bit) {
                gpu_test_pci_write32(0, device, function,
                    GPU_TEST_PCI_BAR2_OFFSET + 4U, 0x00000000U);
            }
            bar2_lo = gpu_pci_read32(0, device, function,
                GPU_TEST_PCI_BAR2_OFFSET);
            dev->bar2_phys =
                (uint64_t)(bar2_lo & GPU_TEST_BAR_ADDR_MASK);

            /*
             * Force ACRN's hypervisor-side EPT mapping for BAR0 to be
             * established. This is NOT optional cleanliness: reading
             * BAR0 above only tells us what physical address ACRN's
             * device model *told the guest* BAR0 lives at
             * (pcidev->bar[idx], set once by acrn-dm at VM-assign
             * time via the *generic* pci_vdev_write_vbar() in
             * hypervisor/dm/vpci/vpci.c's vpci_assign_pcidev()). That
             * generic path only updates virtual config-space
             * bookkeeping (vbar->base_gpa) -- it does NOT call
             * ept_add_mr() to back that guest-physical address with
             * the real host BAR (vbar->base_hpa).
             *
             * The EPT mapping is only ever established by the
             * *passthrough-specific* vdev_pt_write_vbar() (see
             * hypervisor/dm/vpci/pci_pt.c / vpci.c's
             * write_cfg_header()), which fires only when the GUEST
             * itself writes to the BAR's config-space offset (a
             * trapped CFG/MMCFG access). Normal OSes (Linux, etc.)
             * always do this "for free" during boot-time PCI BAR
             * (re)sizing/reprogramming (pci_read_bases() writes
             * all-1s, reads back the size, then writes the original
             * value back to every BAR of every enumerated device).
             * eT-Kernel does not do this, so without the write below
             * the GPA this code dereferences (dev->bar0_phys) is
             * never actually backed by the GPU's real MMIO in EPT,
             * and every read from it comes back as 0xFFFFFFFF (an
             * unmapped-GPA read), regardless of power state --
             * confirmed by an all-0xFFFFFFFF readback even from
             * always-on registers (FORCEWAKE_ACK_HSW, NDE_RSTWRN_OPT)
             * that don't require any display power well to be up.
             *
             * Writing back the SAME value we just read is enough:
             * ACRN's write_cfg_header()/vdev_pt_write_vbar() path
             * recomputes base_gpa from whatever is currently in
             * config space (which we haven't changed) and (re)maps
             * it, it does not require the value to actually change.
             */
            gpu_test_pci_write32(0, device, function, 0x10, bar0_lo);
            if (dev->bar0_is_64bit) {
                unsigned int bar0_hi =
                    gpu_pci_read32(0, device, function, 0x14);
                gpu_test_pci_write32(0, device, function, 0x14, bar0_hi);
            }
            dev->found = 1;
            return 1;
        }
    }

    return 0;
}

static void gpu_test_report_reg(const char *name, uint32_t value);

/*
 * Reads back a display register through the freshly mapped BAR0
 * pointer. Read-only: no side effects, safe to run unconditionally.
 */
static uint32_t gpu_test_read_reg(const struct gpu_test_device *dev,
                                   uint32_t offset)
{
    return *(volatile uint32_t *)(dev->bar0_virt + offset);
}

/*
 * Step 2: writes a display register through the mapped BAR0 pointer.
 * Unlike gpu_test_read_reg(), this has real side effects on hardware
 * state -- every caller below is replaying/adapting a register value
 * captured from a real, working i915 modeset (see README.md).
 */
static void gpu_test_write_reg(const struct gpu_test_device *dev,
                                uint32_t offset, uint32_t value)
{
    *(volatile uint32_t *)(dev->bar0_virt + offset) = value;
}

static void gpu_update_reg(const struct gpu_test_device *dev,
                           uint32_t offset, uint32_t clear_mask,
                           uint32_t set_mask)
{
    uint32_t value = gpu_test_read_reg(dev, offset);

    gpu_test_write_reg(dev, offset, (value & ~clear_mask) | set_mask);
}

static void gpu_update_reg_from(const struct gpu_test_device *dev,
                                uint32_t read_offset,
                                uint32_t write_offset,
                                uint32_t clear_mask,
                                uint32_t set_mask)
{
    uint32_t value = gpu_test_read_reg(dev, read_offset);

    gpu_test_write_reg(dev, write_offset,
        (value & ~clear_mask) | set_mask);
}

static int gpu_wait_reg(const struct gpu_test_device *dev, uint32_t offset,
                        uint32_t mask, uint32_t expected,
                        uint32_t timeout_ms)
{
    uint32_t waited_ms;

    for (waited_ms = 0U; waited_ms <= timeout_ms; waited_ms++) {
        if ((gpu_test_read_reg(dev, offset) & mask) == expected) {
            return 0;
        }
        if (waited_ms != timeout_ms) {
            tk_dly_tsk((RELTIM)1U);
        }
    }
    return -1;
}

static int gpu_set_power_well_request(const struct gpu_test_device *dev,
                                      uint32_t control_reg,
                                      uint32_t index, int enable)
{
    uint32_t request_mask;
    uint32_t state_mask;
    uint32_t value;

    if (index > 15U) {
        return -1;
    }
    request_mask = GPU_TEST_PWR_WELL_REQUEST(index);
    state_mask = GPU_TEST_PWR_WELL_STATE(index);
    value = gpu_test_read_reg(dev, control_reg);
    if (enable) {
        value |= request_mask;
    } else {
        value &= ~request_mask;
    }
    gpu_test_write_reg(dev, control_reg, value);

    if (enable) {
        if (gpu_wait_reg(dev, control_reg, state_mask, state_mask,
                GPU_TEST_POWER_WELL_TIMEOUT_MS) != 0) {
            gpu_test_report_reg(
                control_reg == GPU_TEST_REG_PWR_WELL_CTL2 ?
                    "I915_GPU: PWR_WELL_CTL2 after timeout" :
                    "I915_GPU: DDI2_PWR_WELL after timeout",
                gpu_test_read_reg(dev, control_reg));
            return -1;
        }
        return 0;
    }
    return gpu_wait_reg(dev, control_reg, request_mask, 0U,
        GPU_TEST_POWER_WELL_TIMEOUT_MS);
}

static int gpu_acquire_display_power(const struct gpu_test_device *dev)
{
    if (gpu_display_power_acquired) {
        return 0;
    }
    if (!gpu_power_pw1_requested) {
        gpu_power_pw1_original_request =
            (gpu_test_read_reg(dev, GPU_TEST_REG_PWR_WELL_CTL2) &
                GPU_TEST_PWR_WELL_REQUEST(GPU_TEST_PWR_WELL_PW1_INDEX)) !=
                0U;
        gpu_power_pw1_requested = 1;
        if (gpu_set_power_well_request(dev, GPU_TEST_REG_PWR_WELL_CTL2,
                GPU_TEST_PWR_WELL_PW1_INDEX, 1) != 0) {
            gpu_log("I915_GPU: PW1 parent power well request timed out\r\n");
            if (gpu_set_power_well_request(dev, GPU_TEST_REG_PWR_WELL_CTL2,
                    GPU_TEST_PWR_WELL_PW1_INDEX,
                    gpu_power_pw1_original_request) == 0) {
                gpu_power_pw1_requested = 0;
            } else {
                gpu_log("I915_GPU: PW1 power rollback failed\r\n");
            }
            return -1;
        }
    } else if (gpu_set_power_well_request(dev, GPU_TEST_REG_PWR_WELL_CTL2,
            GPU_TEST_PWR_WELL_PW1_INDEX, 1) != 0) {
        gpu_log("I915_GPU: PW1 parent power well is not ready\r\n");
        return -1;
    }
    if (!gpu_power_pipe_a_requested) {
        gpu_power_pipe_a_requested = 1;
        if (gpu_set_power_well_request(dev, GPU_TEST_REG_PWR_WELL_CTL2,
                GPU_TEST_PWR_WELL_PW_A_INDEX, 1) != 0) {
            gpu_log("I915_GPU: Pipe A power well request timed out\r\n");
            gpu_test_report_reg("I915_GPU: PW_A control after timeout",
                gpu_test_read_reg(dev, GPU_TEST_REG_PWR_WELL_CTL2));
            if (gpu_set_power_well_request(dev, GPU_TEST_REG_PWR_WELL_CTL2,
                    GPU_TEST_PWR_WELL_PW_A_INDEX, 0) == 0) {
                gpu_power_pipe_a_requested = 0;
            } else {
                gpu_log("I915_GPU: Pipe A power rollback failed\r\n");
            }
            if (gpu_set_power_well_request(dev, GPU_TEST_REG_PWR_WELL_CTL2,
                    GPU_TEST_PWR_WELL_PW1_INDEX,
                    gpu_power_pw1_original_request) == 0) {
                gpu_power_pw1_requested = 0;
            } else {
                gpu_log("I915_GPU: PW1 power rollback failed\r\n");
            }
            return -2;
        }
    } else if (gpu_set_power_well_request(dev, GPU_TEST_REG_PWR_WELL_CTL2,
            GPU_TEST_PWR_WELL_PW_A_INDEX, 1) != 0) {
        gpu_log("I915_GPU: Pipe A power well is not ready\r\n");
        return -2;
    }
    if (!gpu_power_ddi_b_requested) {
        gpu_power_ddi_b_requested = 1;
        if (gpu_set_power_well_request(dev, GPU_TEST_REG_PWR_WELL_CTL_DDI2,
                GPU_TEST_PWR_WELL_DDI_B_INDEX, 1) != 0) {
            gpu_log("I915_GPU: DDI B I/O power well request timed out\r\n");
            gpu_test_report_reg("I915_GPU: DDI B control after timeout",
                gpu_test_read_reg(dev, GPU_TEST_REG_PWR_WELL_CTL_DDI2));
            if (gpu_set_power_well_request(dev,
                    GPU_TEST_REG_PWR_WELL_CTL_DDI2,
                    GPU_TEST_PWR_WELL_DDI_B_INDEX, 0) == 0) {
                gpu_power_ddi_b_requested = 0;
            } else {
                gpu_log("I915_GPU: DDI B power rollback failed\r\n");
            }
            if (gpu_set_power_well_request(dev, GPU_TEST_REG_PWR_WELL_CTL2,
                    GPU_TEST_PWR_WELL_PW_A_INDEX, 0) == 0) {
                gpu_power_pipe_a_requested = 0;
            } else {
                gpu_log("I915_GPU: Pipe A power rollback failed\r\n");
            }
            if (gpu_set_power_well_request(dev, GPU_TEST_REG_PWR_WELL_CTL2,
                    GPU_TEST_PWR_WELL_PW1_INDEX,
                    gpu_power_pw1_original_request) == 0) {
                gpu_power_pw1_requested = 0;
            } else {
                gpu_log("I915_GPU: PW1 power rollback failed\r\n");
            }
            return -3;
        }
    } else if (gpu_set_power_well_request(dev,
            GPU_TEST_REG_PWR_WELL_CTL_DDI2,
            GPU_TEST_PWR_WELL_DDI_B_INDEX, 1) != 0) {
        gpu_log("I915_GPU: DDI B I/O power well is not ready\r\n");
        return -3;
    }
    gpu_display_power_acquired = 1;
    return 0;
}

static int gpu_release_display_power(const struct gpu_test_device *dev)
{
    int result = 0;

    if (!gpu_power_pw1_requested && !gpu_power_pipe_a_requested &&
        !gpu_power_ddi_b_requested) {
        gpu_display_power_acquired = 0;
        return 0;
    }
    if (gpu_power_ddi_b_requested) {
        if (gpu_set_power_well_request(dev, GPU_TEST_REG_PWR_WELL_CTL_DDI2,
                GPU_TEST_PWR_WELL_DDI_B_INDEX, 0) != 0) {
            gpu_log("I915_GPU: DDI B I/O power well release timed out\r\n");
            result = -1;
        } else {
            gpu_power_ddi_b_requested = 0;
        }
    }
    if (gpu_power_pipe_a_requested) {
        if (gpu_set_power_well_request(dev, GPU_TEST_REG_PWR_WELL_CTL2,
                GPU_TEST_PWR_WELL_PW_A_INDEX, 0) != 0) {
            gpu_log("I915_GPU: Pipe A power well release timed out\r\n");
            result = -2;
        } else {
            gpu_power_pipe_a_requested = 0;
        }
    }
    if (gpu_power_pw1_requested) {
        if (gpu_set_power_well_request(dev, GPU_TEST_REG_PWR_WELL_CTL2,
                GPU_TEST_PWR_WELL_PW1_INDEX,
                gpu_power_pw1_original_request) != 0) {
            gpu_log("I915_GPU: PW1 power restore timed out\r\n");
            result = -3;
        } else {
            gpu_power_pw1_requested = 0;
        }
    }
    gpu_display_power_acquired =
        gpu_power_pw1_requested || gpu_power_pipe_a_requested ||
        gpu_power_ddi_b_requested;
    return result;
}

static int gpu_wait_frame_advance(const struct gpu_test_device *dev,
                                  uint32_t timeout_ms)
{
    uint32_t start = gpu_test_read_reg(dev, GPU_TEST_REG_PIPE_FRMCOUNT_A);
    uint32_t waited_ms;

    for (waited_ms = 0U; waited_ms <= timeout_ms; waited_ms++) {
        if (gpu_test_read_reg(dev, GPU_TEST_REG_PIPE_FRMCOUNT_A) != start) {
            return 0;
        }
        if (waited_ms != timeout_ms) {
            tk_dly_tsk((RELTIM)1U);
        }
    }
    return -1;
}

static int gpu_gmbus_wait(uint32_t mask, int set, uint32_t timeout_ms)
{
    uint32_t waited_ms;

    for (waited_ms = 0U; waited_ms <= timeout_ms; waited_ms++) {
        uint32_t status =
            gpu_test_read_reg(&gpu_device, GPU_TEST_REG_GMBUS2);

        if ((status & GPU_TEST_GMBUS_SATOER) != 0U) {
            return -2;
        }
        if (((status & mask) != 0U) == set) {
            return 0;
        }
        if (waited_ms != timeout_ms) {
            tk_dly_tsk((RELTIM)1U);
        }
    }
    return -1;
}

static void gpu_gmbus_reset(void)
{
    gpu_test_write_reg(&gpu_device, GPU_TEST_REG_GMBUS4, 0U);
    gpu_test_write_reg(&gpu_device, GPU_TEST_REG_GMBUS1,
        GPU_TEST_GMBUS_SW_CLR_INT);
    gpu_test_write_reg(&gpu_device, GPU_TEST_REG_GMBUS1, 0U);
    gpu_test_write_reg(&gpu_device, GPU_TEST_REG_GMBUS0, 0U);
}

static int gpu_gmbus_read_edid_block(uint8_t offset, uint8_t *block)
{
    uint32_t index;
    uint32_t command;
    int result = 0;

    gpu_gmbus_reset();
    gpu_test_write_reg(&gpu_device, GPU_TEST_REG_GMBUS0,
        GPU_TEST_GMBUS_PIN_DPB);
    command = GPU_TEST_GMBUS_CYCLE_INDEX |
        GPU_TEST_GMBUS_CYCLE_WAIT |
        (I915_GPU_EDID_BLOCK_SIZE << GPU_TEST_GMBUS_BYTE_COUNT_SHIFT) |
        ((uint32_t)offset << GPU_TEST_GMBUS_SLAVE_INDEX_SHIFT) |
        (GPU_TEST_GMBUS_EDID_ADDR << GPU_TEST_GMBUS_SLAVE_ADDR_SHIFT) |
        GPU_TEST_GMBUS_SLAVE_READ |
        GPU_TEST_GMBUS_SW_RDY;
    gpu_test_write_reg(&gpu_device, GPU_TEST_REG_GMBUS1, command);

    for (index = 0U; index < I915_GPU_EDID_BLOCK_SIZE; index += 4U) {
        uint32_t data;

        result = gpu_gmbus_wait(GPU_TEST_GMBUS_HW_RDY, 1,
            GPU_TEST_GMBUS_TIMEOUT_MS);
        if (result != 0) {
            break;
        }
        data = gpu_test_read_reg(&gpu_device, GPU_TEST_REG_GMBUS3);
        block[index] = (uint8_t)data;
        block[index + 1U] = (uint8_t)(data >> 8);
        block[index + 2U] = (uint8_t)(data >> 16);
        block[index + 3U] = (uint8_t)(data >> 24);
    }
    if (result == 0) {
        result = gpu_gmbus_wait(GPU_TEST_GMBUS_HW_WAIT_PHASE, 1,
            GPU_TEST_GMBUS_TIMEOUT_MS);
    }

    gpu_test_write_reg(&gpu_device, GPU_TEST_REG_GMBUS1,
        GPU_TEST_GMBUS_CYCLE_STOP | GPU_TEST_GMBUS_SW_RDY);
    if (gpu_gmbus_wait(GPU_TEST_GMBUS_ACTIVE, 0,
            GPU_TEST_GMBUS_TIMEOUT_MS) != 0 && result == 0) {
        result = -1;
    }
    gpu_test_write_reg(&gpu_device, GPU_TEST_REG_GMBUS0, 0U);
    if (result != 0) {
        gpu_gmbus_reset();
    }
    return result;
}

static int gpu_edid_block_valid(const uint8_t *block, int base)
{
    static const uint8_t header[8] =
        { 0x00U, 0xFFU, 0xFFU, 0xFFU, 0xFFU, 0xFFU, 0xFFU, 0x00U };
    uint32_t index;
    uint8_t checksum = 0U;

    if (base) {
        for (index = 0U; index < 8U; index++) {
            if (block[index] != header[index]) {
                return 0;
            }
        }
    }
    for (index = 0U; index < I915_GPU_EDID_BLOCK_SIZE; index++) {
        checksum = (uint8_t)(checksum + block[index]);
    }
    return checksum == 0U;
}

static const struct gpu_fixed_mode *gpu_match_detailed_timing(
    const uint8_t *timing)
{
    uint32_t pixel_clock_khz;
    uint32_t hactive;
    uint32_t hblank;
    uint32_t hsync_offset;
    uint32_t hsync_width;
    uint32_t vactive;
    uint32_t vblank;
    uint32_t vsync_offset;
    uint32_t vsync_width;
    uint32_t index;

    pixel_clock_khz =
        ((uint32_t)timing[0] | ((uint32_t)timing[1] << 8)) * 10U;
    if (pixel_clock_khz == 0U || (timing[17] & 0x80U) != 0U) {
        return NULL;
    }
    hactive = (uint32_t)timing[2] |
        (((uint32_t)timing[4] & 0xF0U) << 4);
    hblank = (uint32_t)timing[3] |
        (((uint32_t)timing[4] & 0x0FU) << 8);
    vactive = (uint32_t)timing[5] |
        (((uint32_t)timing[7] & 0xF0U) << 4);
    vblank = (uint32_t)timing[6] |
        (((uint32_t)timing[7] & 0x0FU) << 8);
    hsync_offset = (uint32_t)timing[8] |
        (((uint32_t)timing[11] & 0xC0U) << 2);
    hsync_width = (uint32_t)timing[9] |
        (((uint32_t)timing[11] & 0x30U) << 4);
    vsync_offset = ((uint32_t)timing[10] >> 4) |
        (((uint32_t)timing[11] & 0x0CU) << 2);
    vsync_width = ((uint32_t)timing[10] & 0x0FU) |
        (((uint32_t)timing[11] & 0x03U) << 4);

    for (index = 0U;
         index < sizeof(gpu_fixed_modes) / sizeof(gpu_fixed_modes[0]);
         index++) {
        const struct gpu_fixed_mode *mode = &gpu_fixed_modes[index];
        uint32_t mode_clock = mode->info.pixel_clock_khz;
        uint32_t clock_delta = mode_clock > pixel_clock_khz ?
            mode_clock - pixel_clock_khz : pixel_clock_khz - mode_clock;

        if (mode->info.width == hactive &&
            mode->info.height == vactive &&
            mode->htotal == hactive + hblank &&
            mode->hsync_start == hactive + hsync_offset &&
            mode->hsync_end ==
                hactive + hsync_offset + hsync_width &&
            mode->vtotal == vactive + vblank &&
            mode->vsync_start == vactive + vsync_offset &&
            mode->vsync_end == vactive + vsync_offset + vsync_width &&
            clock_delta <= 10U) {
            return mode;
        }
    }
    return NULL;
}

static const struct gpu_fixed_mode *gpu_mode_for_cea_vic(uint8_t vic)
{
    switch (vic) {
    case 1U:
        return gpu_find_fixed_mode(I915_GPU_MODE_640X480_5994);
    case 2U:
    case 3U:
        return gpu_find_fixed_mode(I915_GPU_MODE_720X480_60);
    case 4U:
        return gpu_find_fixed_mode(I915_GPU_MODE_1280X720_60);
    case 16U:
        return gpu_find_fixed_mode(I915_GPU_MODE_1920X1080_60);
    case 19U:
        return gpu_find_fixed_mode(I915_GPU_MODE_1280X720_50);
    case 31U:
        return gpu_find_fixed_mode(I915_GPU_MODE_1920X1080_50);
    default:
        return NULL;
    }
}

static const struct gpu_fixed_mode *gpu_find_edid_preferred_mode(void)
{
    const struct gpu_fixed_mode *fallback = NULL;
    uint32_t offset;

    for (offset = 54U; offset + 18U <= 126U; offset += 18U) {
        const struct gpu_fixed_mode *mode =
            gpu_match_detailed_timing(&gpu_edid[offset]);

        if (mode != NULL) {
            if (offset == 54U) {
                return mode;
            }
            if (fallback == NULL) {
                fallback = mode;
            }
        }
    }
    if (gpu_edid_block_count > 1U && gpu_edid[128] == 0x02U) {
        uint32_t data_end = gpu_edid[130];
        uint32_t native_pass;

        if (data_end < 4U || data_end > 127U) {
            data_end = 127U;
        }
        for (native_pass = 1U; native_pass <= 2U; native_pass++) {
            offset = 132U;
            while (offset < 128U + data_end) {
                uint8_t tag_length = gpu_edid[offset++];
                uint32_t length = tag_length & 0x1FU;
                uint32_t end = offset + length;

                if (end > 128U + data_end) {
                    break;
                }
                if ((tag_length >> 5) == 2U) {
                    while (offset < end) {
                        uint8_t svd = gpu_edid[offset++];
                        const struct gpu_fixed_mode *mode;

                        if ((native_pass == 1U) !=
                            ((svd & 0x80U) != 0U)) {
                            continue;
                        }
                        mode = gpu_mode_for_cea_vic(svd & 0x7FU);
                        if (mode != NULL) {
                            return mode;
                        }
                    }
                }
                offset = end;
            }
        }
        for (offset = 128U + data_end;
             offset + 18U <= 255U; offset += 18U) {
            const struct gpu_fixed_mode *mode =
                gpu_match_detailed_timing(&gpu_edid[offset]);

            if (mode != NULL && fallback == NULL) {
                fallback = mode;
            }
        }
    }
    return fallback;
}

static int gpu_refresh_edid(void)
{
    const struct gpu_fixed_mode *preferred;
    uint32_t index;
    uint32_t blocks = 1U;

    gpu_edid_valid = 0;
    gpu_edid_block_count = 0U;
    for (index = 0U; index < I915_GPU_EDID_MAX_BYTES; index++) {
        gpu_edid[index] = 0U;
    }
    if (gpu_gmbus_read_edid_block(0U, gpu_edid) != 0 ||
        !gpu_edid_block_valid(gpu_edid, 1)) {
        gpu_log("I915_GPU: EDID base block read or validation failed\r\n");
        return -1;
    }
    if (gpu_edid[126] != 0U) {
        if (gpu_gmbus_read_edid_block(128U,
                &gpu_edid[I915_GPU_EDID_BLOCK_SIZE]) == 0 &&
            gpu_edid_block_valid(
                &gpu_edid[I915_GPU_EDID_BLOCK_SIZE], 0)) {
            blocks = 2U;
        } else {
            gpu_log("I915_GPU: EDID extension read or validation failed\r\n");
        }
    }
    gpu_edid_valid = 1;
    gpu_edid_block_count = blocks;
    preferred = gpu_find_edid_preferred_mode();
    if (preferred != NULL) {
        gpu_edid_preferred_mode = preferred->info.mode;
        if (gpu_edid_auto_mode) {
            gpu_selected_mode = preferred;
            if (gpu_draw_width > preferred->info.width) {
                gpu_draw_width = preferred->info.width;
            }
            if (gpu_draw_height > preferred->info.height) {
                gpu_draw_height = preferred->info.height;
            }
            gpu_reset_clip_internal();
            gpu_log("I915_GPU: selected preferred EDID mode\r\n");
        } else {
            gpu_log("I915_GPU: preferred EDID mode detected; explicit mode retained\r\n");
        }
    } else {
        gpu_edid_preferred_mode = UINT32_MAX;
        gpu_log("I915_GPU: no captured mode matches EDID preferred timing\r\n");
    }
    gpu_log("I915_GPU: EDID read and validation complete\r\n");
    return 0;
}

static void gpu_hotplug_restore_control(void)
{
    uint32_t hotplug_ctl;

    if (!gpu_hotplug_ctl_saved_valid) {
        return;
    }
    hotplug_ctl =
        gpu_test_read_reg(&gpu_device, GPU_TEST_REG_SHOTPLUG_CTL_DDI);
    if (hotplug_ctl != UINT32_MAX) {
        hotplug_ctl &= ~GPU_TEST_HPD_PORT_B_ENABLE;
        hotplug_ctl |= gpu_hotplug_ctl_saved_enable;
        gpu_test_write_reg(&gpu_device, GPU_TEST_REG_SHOTPLUG_CTL_DDI,
            hotplug_ctl);
    }
    gpu_hotplug_ctl_saved_valid = 0;
}

static int gpu_has_fault(const struct gpu_test_device *dev)
{
    uint32_t fault = gpu_test_read_reg(dev, GPU_TEST_REG_GEN12_RING_FAULT);

    /* Gen12 TLB_DATA holds address details, not fault validity. */
    if (fault == UINT32_MAX) {
        gpu_log("I915_GPU: ERROR: ring fault register unavailable\r\n");
        return 1;
    }
    if ((fault & GPU_TEST_RING_FAULT_VALID) != 0U) {
        gpu_log("I915_GPU: ERROR: valid GPU translation fault\r\n");
        return 1;
    }
    return 0;
}

static uint32_t gpu_plane_size_value(uint32_t width, uint32_t height)
{
    return ((height - 1U) << 16) | (width - 1U);
}

static void gpu_test_report_reg(const char *name, uint32_t value)
{
    static const char hex[] = "0123456789ABCDEF";
    char message[64];
    unsigned int index = 0U;
    unsigned int shift;

    while (*name != '\0' && index < sizeof(message) - 15U) {
        message[index++] = *name++;
    }
    message[index++] = '=';
    message[index++] = '0';
    message[index++] = 'x';
    for (shift = 28U; shift < 32U; shift -= 4U) {
        message[index++] = hex[(value >> shift) & 0x0fU];
        if (shift == 0U) {
            break;
        }
    }
    message[index++] = '\r';
    message[index++] = '\n';
    message[index] = '\0';
    gpu_log(message);
}

/*
 * Write-combining CPU mapping of the scanout surfaces.
 *
 * ACRN maps passthrough BARs UC in the EPT without the ignore-PAT bit, so
 * the effective memory type combines EPT UC with the guest PAT type, which
 * yields WC when the guest PAT selects WC (SDM Vol.3 11.5.2.2). eT-Kernel
 * runs with 32-bit paging (CR0.PG=1, CR4.PSE=1, no PAE) and maps BAR2
 * identity/UC, which limits copies to roughly 20 MB/s. This walks the
 * active page tables and, for the 16 MiB window holding both surfaces
 * only, clears PCD/PWT and sets the PAT bit (PAT index 4), then programs
 * IA32_PAT entry 4 as WC. Nothing else in the tables is touched.
 */
#define GPU_MSR_IA32_PAT          0x277U
#define GPU_PAT_WC_ENTRY4         0x0000000100000000ULL
#define GPU_PAT_ENTRY4_MASK       0x000000FF00000000ULL
#define GPU_CR0_PG                0x80000000U
#define GPU_CR0_CD                0x40000000U
#define GPU_CR4_PSE               0x00000010U
#define GPU_CR4_PAE               0x00000020U
#define GPU_CR4_PGE               0x00000080U
#define GPU_CPUID1_EDX_PAT        (1U << 16)
#define GPU_PG_PRESENT            0x00000001U
#define GPU_PG_PWT                0x00000008U
#define GPU_PG_PCD                0x00000010U
#define GPU_PG_PS                 0x00000080U
#define GPU_PTE_PAT_4K            0x00000080U
#define GPU_PDE_PAT_4M            0x00001000U
#define GPU_LARGE_PAGE_SIZE       0x00400000U
#define GPU_WC_WINDOW_OFFSET      GPU_TEST_APERTURE_OFFSET
#define GPU_WC_WINDOW_SIZE        0x01000000U /* both surfaces */

#define GPU_WC_PDE_COUNT          (GPU_WC_WINDOW_SIZE / GPU_LARGE_PAGE_SIZE)

static int gpu_aperture_wc;
static volatile uint32_t gpu_translate_probe;
/* Saved state so gpu_disable_aperture_wc() can undo the change. */
static volatile uint32_t *gpu_wc_pdes[GPU_WC_PDE_COUNT];
static uint32_t gpu_wc_saved_pdes[GPU_WC_PDE_COUNT];
static uint64_t gpu_wc_saved_pat;

static uint32_t gpu_read_cr0(void)
{
    uint32_t value;

    __asm__ volatile("mov %%cr0, %0" : "=r"(value));
    return value;
}

static uint32_t gpu_read_cr3(void)
{
    uint32_t value;

    __asm__ volatile("mov %%cr3, %0" : "=r"(value));
    return value;
}

static uint32_t gpu_read_cr4(void)
{
    uint32_t value;

    __asm__ volatile("mov %%cr4, %0" : "=r"(value));
    return value;
}

static uint16_t gpu_read_cs(void)
{
    uint16_t value;

    __asm__ volatile("mov %%cs, %0" : "=r"(value));
    return value;
}

static void gpu_cpuid(uint32_t leaf, uint32_t *ebx, uint32_t *edx)
{
    uint32_t eax = leaf;
    uint32_t ecx = 0U;

    __asm__ volatile("cpuid"
                     : "+a"(eax), "=b"(*ebx), "+c"(ecx), "=d"(*edx));
}

static uint64_t gpu_rdmsr(uint32_t msr)
{
    uint32_t low;
    uint32_t high;

    __asm__ volatile("rdmsr" : "=a"(low), "=d"(high) : "c"(msr));
    return ((uint64_t)high << 32) | low;
}

static void gpu_wrmsr(uint32_t msr, uint64_t value)
{
    __asm__ volatile("wrmsr"
                     : : "c"(msr), "a"((uint32_t)value),
                         "d"((uint32_t)(value >> 32)) : "memory");
}

/* Writes back caches and flushes the TLB including global entries. */
static void gpu_flush_tlb_and_caches(uint32_t cr4)
{
    __asm__ volatile("wbinvd" : : : "memory");
    __asm__ volatile("mov %0, %%cr4" : : "r"(cr4 & ~GPU_CR4_PGE) : "memory");
    __asm__ volatile("mov %%cr3, %%eax\n\tmov %%eax, %%cr3"
                     : : : "eax", "memory");
    __asm__ volatile("mov %0, %%cr4" : : "r"(cr4) : "memory");
}

/*
 * Translates a virtual address through the 32-bit page tables, assuming
 * the tables themselves are identity mapped. Returns 0 if not present.
 */
static int gpu_translate(const volatile uint32_t *directory, uint32_t va,
                         uint32_t *pa)
{
    uint32_t pde = directory[va >> 22];
    const volatile uint32_t *table;
    uint32_t pte;

    if ((pde & GPU_PG_PRESENT) == 0U) {
        return 0;
    }
    if ((pde & GPU_PG_PS) != 0U) {
        *pa = (pde & 0xFFC00000U) | (va & 0x003FFFFFU);
        return 1;
    }
    table = (const volatile uint32_t *)(uintptr_t)(pde & 0xFFFFF000U);
    pte = table[(va >> 12) & 0x3FFU];
    if ((pte & GPU_PG_PRESENT) == 0U) {
        return 0;
    }
    *pa = (pte & 0xFFFFF000U) | (va & 0x00000FFFU);
    return 1;
}

static void gpu_enable_aperture_wc(const struct gpu_test_device *dev)
{
    volatile uint32_t *directory;
    uint32_t cr0;
    uint32_t cr3;
    uint32_t cr4;
    uint32_t ebx;
    uint32_t edx;
    uint32_t window;
    uint32_t va;
    uint32_t pa;
    uint32_t index;
    uint32_t flags;
    uint64_t pat;

    if (gpu_aperture_wc) {
        return;
    }
    if ((gpu_read_cs() & 3U) != 0U) {
        gpu_log("I915_GPU: aperture stays UC (not running at CPL0)\r\n");
        return;
    }
    cr0 = gpu_read_cr0();
    cr3 = gpu_read_cr3();
    cr4 = gpu_read_cr4();
    gpu_test_report_reg("I915_GPU: CR0", cr0);
    gpu_test_report_reg("I915_GPU: CR3", cr3);
    gpu_test_report_reg("I915_GPU: CR4", cr4);
    gpu_cpuid(1U, &ebx, &edx);
    if ((edx & GPU_CPUID1_EDX_PAT) == 0U) {
        gpu_log("I915_GPU: aperture stays UC (no PAT)\r\n");
        return;
    }
    if ((cr0 & GPU_CR0_PG) == 0U || (cr0 & GPU_CR0_CD) != 0U ||
        (cr4 & GPU_CR4_PAE) != 0U) {
        gpu_log("I915_GPU: aperture stays UC (unsupported paging mode)\r\n");
        return;
    }
    window = (uint32_t)dev->bar2_phys + GPU_WC_WINDOW_OFFSET;
    if ((dev->bar2_phys >> 32) != 0U) {
        gpu_log("I915_GPU: aperture stays UC (BAR2 above 4 GiB)\r\n");
        return;
    }
    if ((window & (GPU_LARGE_PAGE_SIZE - 1U)) != 0U) {
        gpu_log("I915_GPU: aperture stays UC (window not 4 MiB aligned)\r\n");
        return;
    }

    directory = (volatile uint32_t *)(uintptr_t)(cr3 & 0xFFFFF000U);
    /* The walk is only valid if the tables are reachable identity-mapped. */
    if (!gpu_translate(directory, (uint32_t)(uintptr_t)&gpu_translate_probe,
            &pa) || pa != (uint32_t)(uintptr_t)&gpu_translate_probe) {
        gpu_log("I915_GPU: aperture stays UC (page tables not identity)\r\n");
        return;
    }
    for (va = window; va - window < GPU_WC_WINDOW_SIZE; va += 0x1000U) {
        if (!gpu_translate(directory, va, &pa) || pa != va) {
            gpu_test_report_reg("I915_GPU: aperture stays UC, unmapped VA",
                va);
            return;
        }
    }
    /* Only 4 MiB pages are patched, so the change can be undone exactly. */
    for (index = 0U; index < GPU_WC_PDE_COUNT; index++) {
        volatile uint32_t *pde =
            &directory[(window >> 22) + index];

        if ((*pde & (GPU_PG_PRESENT | GPU_PG_PS)) !=
                (GPU_PG_PRESENT | GPU_PG_PS)) {
            gpu_log("I915_GPU: aperture stays UC (window uses 4 KiB pages)\r\n");
            return;
        }
        gpu_wc_pdes[index] = pde;
        gpu_wc_saved_pdes[index] = *pde;
    }
    /* PAT index 4 must not already be selected by some other mapping. */
    for (index = 0U; index < 1024U; index++) {
        uint32_t pde = directory[index];

        if ((pde & (GPU_PG_PRESENT | GPU_PG_PS)) ==
                (GPU_PG_PRESENT | GPU_PG_PS) &&
            (pde & GPU_PDE_PAT_4M) != 0U) {
            gpu_test_report_reg("I915_GPU: aperture stays UC, PAT in PDE",
                index);
            return;
        }
    }

    __asm__ volatile("pushfl\n\tpopl %0\n\tcli" : "=r"(flags) : : "memory");
    for (index = 0U; index < GPU_WC_PDE_COUNT; index++) {
        *gpu_wc_pdes[index] = (gpu_wc_saved_pdes[index] &
            ~(GPU_PG_PCD | GPU_PG_PWT)) | GPU_PDE_PAT_4M;
    }
    pat = gpu_rdmsr(GPU_MSR_IA32_PAT);
    gpu_wc_saved_pat = pat;
    pat = (pat & ~GPU_PAT_ENTRY4_MASK) | GPU_PAT_WC_ENTRY4;
    gpu_wrmsr(GPU_MSR_IA32_PAT, pat);
    gpu_flush_tlb_and_caches(cr4);
    __asm__ volatile("pushl %0\n\tpopfl" : : "r"(flags) : "memory", "cc");

    gpu_aperture_wc = 1;
    gpu_test_report_reg("I915_GPU: WC 4MiB pages", GPU_WC_PDE_COUNT);
    gpu_test_report_reg("I915_GPU: IA32_PAT(hi)",
        (uint32_t)(gpu_rdmsr(GPU_MSR_IA32_PAT) >> 32));
    gpu_log("I915_GPU: aperture surfaces mapped write-combining\r\n");
}

/* Restores the page-table entries and IA32_PAT saved by the enable path. */
static void gpu_disable_aperture_wc(void)
{
    uint32_t flags;
    uint32_t index;

    if (!gpu_aperture_wc) {
        return;
    }
    __asm__ volatile("pushfl\n\tpopl %0\n\tcli" : "=r"(flags) : : "memory");
    for (index = 0U; index < GPU_WC_PDE_COUNT; index++) {
        *gpu_wc_pdes[index] = gpu_wc_saved_pdes[index];
    }
    gpu_wrmsr(GPU_MSR_IA32_PAT, gpu_wc_saved_pat);
    gpu_flush_tlb_and_caches(gpu_read_cr4());
    __asm__ volatile("pushl %0\n\tpopfl" : : "r"(flags) : "memory", "cc");
    gpu_aperture_wc = 0;
    gpu_log("I915_GPU: aperture write-combining mapping restored to UC\r\n");
}

static void gpu_test_flush_framebuffer_cache(void)
{
    uintptr_t address = (uintptr_t)gpu_test_framebuffer;
    uintptr_t end = address + GPU_TEST_FB_BYTES;

    address &= ~(uintptr_t)63U;
    __asm__ volatile("mfence" : : : "memory");
    while (address < end) {
        __asm__ volatile("clflush %0"
                         : "+m" (*(volatile uint8_t *)address)
                         :
                         : "memory");
        address += 64U;
    }
    __asm__ volatile("mfence" : : : "memory");
}

/*
 * Step 2: programs one GGTT PTE so that GPU aperture offset
 * (pte_index * 4096) is backed by the given guest-physical page.
 *
 * Written as two 32-bit stores (not a single 64-bit store) for
 * portability: this environment's compiler is not guaranteed to
 * generate an atomic 64-bit MMIO access for a `uint64_t` volatile
 * store, and atomicity does not matter here anyway since nothing else
 * reads the GGTT concurrently while we set it up (we exclusively own
 * the device, and haven't enabled the plane/transcoder yet).
 */
static void gpu_test_write_pte(const struct gpu_test_device *dev,
                                uint32_t pte_index, uint64_t page_phys)
{
    uint32_t pte_offset = GPU_TEST_GGTT_PTE_OFFSET + pte_index * 8U;
    uint64_t pte_value = (page_phys & ~(uint64_t)(GPU_TEST_PAGE_SIZE - 1U)) |
        (uint64_t)GPU_TEST_PTE_VALID;

    gpu_test_write_reg(dev, pte_offset, (uint32_t)(pte_value & 0xffffffffU));
    gpu_test_write_reg(dev, pte_offset + 4U,
                        (uint32_t)(pte_value >> 32));
}

/*
 * Step 2: maps every page of gpu_test_framebuffer into the GGTT,
 * starting at GPU_TEST_APERTURE_OFFSET, so the GPU's scanout hardware
 * (which only understands GGTT aperture offsets / real physical
 * addresses, never guest-virtual pointers) can actually reach it.
 *
 * The initial experiment placed the guest RAM address directly in the
 * PTE. Registers and CPU memory both read back correctly, but scanout
 * showed the all-white scratch page. Unlike ordinary DMA, display
 * scanout's GGTT walk did not translate that guest address through the
 * VM's EPT/VT-d mapping. Use known Graphics Stolen Memory instead and
 * populate it through the GPU's BAR2 GMADR aperture.
 */
static void gpu_test_program_ggtt(const struct gpu_test_device *dev)
{
    uint32_t buffer;
    uint32_t i;

    for (buffer = 0U; buffer < GPU_BUFFER_COUNT; buffer++) {
        for (i = 0U; i < GPU_TEST_FB_PAGES; i++) {
            gpu_test_write_pte(dev,
                (gpu_surface_offsets[buffer] / GPU_TEST_PAGE_SIZE) + i,
                gpu_surface_phys[buffer] +
                    (uint64_t)i * GPU_TEST_PAGE_SIZE);
        }
    }

    /* Gen12 i915 invalidates the GuC/GT GGTT TLB after updating PTEs. */
    gpu_test_write_reg(dev, GPU_TEST_REG_GEN12_GUC_TLB_INV_CR, 0x00000001U);
    (void)gpu_test_read_reg(dev, GPU_TEST_REG_GEN12_GUC_TLB_INV_CR);
}

/* Copies one framebuffer rectangle into the given surface. */
static void gpu_copy_rect_to_surface(const struct gpu_test_device *dev,
                                     uint32_t buffer,
                                     const struct gpu_rect *rect)
{
    const uint32_t *source = (const uint32_t *)gpu_test_framebuffer;
    volatile uint32_t *destination = (volatile uint32_t *)
        (dev->bar2_virt + gpu_surface_offsets[buffer]);
    uint32_t y;

    if (rect->x0 >= rect->x1 || rect->y0 >= rect->y1) {
        return;
    }
    for (y = rect->y0; y < rect->y1; y++) {
        uint32_t row = y * GPU_TEST_FB_WIDTH;
        uint32_t x;

        for (x = rect->x0; x < rect->x1; x++) {
            destination[row + x] = source[row + x];
        }
    }
    __asm__ volatile("mfence" : : : "memory");
}

static int gpu_copy_pending_to_surface(const struct gpu_test_device *dev,
                                      uint32_t buffer)
{
    uint32_t count = gpu_pending_rect_count(buffer);
    uint32_t index;

    for (index = 0U; index < count; index++) {
        struct i915_gpu_dirty_rect dirty;
        struct gpu_rect rect;

        if (gpu_pending_get_rect(buffer, index, &dirty) != 0) {
            gpu_log("I915_GPU: dirty tile enumeration changed during present\r\n");
            return -1;
        }
        rect.x0 = dirty.x;
        rect.y0 = dirty.y;
        rect.x1 = dirty.x + dirty.width;
        rect.y1 = dirty.y + dirty.height;
        gpu_copy_rect_to_surface(dev, buffer, &rect);
    }
    return 0;
}

/*
 * Copies the complete framebuffer into the front (scanned-out) surface
 * and leaves the whole framebuffer pending for the back surface. Used
 * only while the plane is being (re)programmed, where tearing is
 * irrelevant.
 */
static void gpu_test_copy_framebuffer_to_aperture(
    const struct gpu_test_device *dev)
{
    struct gpu_rect full = { 0U, 0U, GPU_TEST_FB_WIDTH, GPU_TEST_FB_HEIGHT };
    uint32_t back = gpu_front_buffer ^ 1U;

    gpu_copy_rect_to_surface(dev, gpu_front_buffer, &full);
    gpu_pending_clear(gpu_front_buffer);
    gpu_pending_clear(back);
    gpu_pending_mark(back, full.x0, full.y0, full.x1, full.y1);
}

/*
 * Acquire the driver-owned display domains, then prepare remaining
 * reset/DBUF state captured from i915. PW1 remains DMC-managed.
 */
static int gpu_test_power_well_bringup(const struct gpu_test_device *dev)
{
    struct gpu_cdclk_config cdclk;

    if (gpu_acquire_display_power(dev) != 0) {
        return -1;
    }
    gpu_log("GPU_DIRECT: preparing display reset and buffer state ...\r\n");
    gpu_test_write_reg(dev, GPU_TEST_REG_PW_UNK_45504, 0x00000000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_CLK_SEL_A, 0x00000000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_DPLL0_ENABLE,
        GPU_TEST_DPLL_LOCK | GPU_TEST_DPLL_POWER_ENABLE |
        GPU_TEST_DPLL_POWER_STATE);
    gpu_test_write_reg(dev, GPU_TEST_REG_DPLL0_ENABLE,
        GPU_TEST_DPLL_POWER_STATE);

    gpu_log("GPU_DIRECT: initializing CDCLK ...\r\n");
    gpu_test_write_reg(dev, GPU_TEST_REG_PW_UNK_45504, 0x00000000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_NDE_RSTWRN, 0x00000030U);
    gpu_test_write_reg(dev, GPU_TEST_REG_PW_UNK_46430, 0x0000A408U);
    if (gpu_calculate_cdclk(gpu_selected_mode->info.pixel_clock_khz,
            &cdclk) != 0 || gpu_program_cdclk(dev, &cdclk) != 0) {
        gpu_log("I915_GPU: display CDCLK initialization failed\r\n");
        return -2;
    }
    gpu_test_write_reg(dev, GPU_TEST_REG_PW_UNK_46434, 0x0F002016U);
    gpu_test_write_reg(dev, GPU_TEST_REG_PW_UNK_45504, 0x00000000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_PW_UNK_4654C, 0x00001000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_PW_UNK_46550, 0x00001000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_PW_UNK_46554, 0x00001000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_PW_UNK_46558, 0x00001000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_PW_UNK_45520, 0x00000003U);
    gpu_test_write_reg(dev, GPU_TEST_REG_PW_UNK_46554, 0x00000000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_PW_UNK_46558, 0x00000000U);

    gpu_log("GPU_DIRECT: finishing display reset and buffer state ...\r\n");
    gpu_test_write_reg(dev, GPU_TEST_REG_PW_UNK_46540, 0x00020000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_PW_UNK_46430, 0x0000A408U);
    gpu_test_write_reg(dev, GPU_TEST_REG_GT_FW_UNK_A024, 0x00000400U);
    gpu_test_write_reg(dev, GPU_TEST_REG_GT_FW_UNK_A008, 0x1E000000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_GT_FW_UNK_A024, 0x00000000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_GT_FW_UNK_A168, 0x80000000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_PW_UNK_45504, 0x00000002U);
    gpu_test_write_reg(dev, GPU_TEST_REG_PW_UNK_45504, 0x00000000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_CLK_SEL_A,
        GPU_TEST_VAL_TRANS_CLK_SEL_A);
    gpu_log("GPU_DIRECT: display reset and buffer state ready\r\n");
    return 0;
}

struct gpu_dpll_config {
    uint32_t cfgcr0;
    uint32_t cfgcr1;
};

static int gpu_calculate_cdclk(uint32_t pixel_clock_khz,
                               struct gpu_cdclk_config *config)
{
    static const struct {
        uint32_t frequency_khz;
        uint32_t pll_ratio;
        uint32_t cd2x_divider;
    } supported[] = {
        { 179200U, 14U, GPU_TEST_CDCLK_CD2X_DIV_1_5 },
        { 192000U, 10U, GPU_TEST_CDCLK_CD2X_DIV_1 },
        { 307200U, 16U, GPU_TEST_CDCLK_CD2X_DIV_1 },
        { 556800U, 29U, GPU_TEST_CDCLK_CD2X_DIV_1 },
        { 652800U, 34U, GPU_TEST_CDCLK_CD2X_DIV_1 }
    };
    uint64_t required_khz;
    uint32_t index;

    if (config == NULL || pixel_clock_khz == 0U) {
        return -1;
    }
    required_khz = ((uint64_t)pixel_clock_khz +
        GPU_TEST_CDCLK_PIXELS_PER_CYCLE - 1U) /
        GPU_TEST_CDCLK_PIXELS_PER_CYCLE;
    for (index = 0U; index < sizeof(supported) / sizeof(supported[0]);
         index++) {
        uint32_t decimal;

        if (supported[index].frequency_khz < required_khz) {
            continue;
        }
        decimal = (supported[index].frequency_khz - 1000U + 250U) / 500U;
        if (decimal > GPU_TEST_CDCLK_FREQ_MASK ||
            supported[index].pll_ratio * GPU_TEST_CDCLK_REF_KHZ /
                ((supported[index].cd2x_divider ==
                    GPU_TEST_CDCLK_CD2X_DIV_1_5) ? 3U : 2U) !=
                    supported[index].frequency_khz) {
            return -2;
        }
        config->frequency_khz = supported[index].frequency_khz;
        config->pll_ratio = supported[index].pll_ratio;
        config->cd2x_divider = supported[index].cd2x_divider;
        config->cdclk_ctl = config->cd2x_divider |
            GPU_TEST_CDCLK_PIPE_NONE | decimal;
        return 0;
    }
    return -3;
}

static int gpu_program_cdclk(const struct gpu_test_device *dev,
                             const struct gpu_cdclk_config *config)
{
    uint32_t pll_value;
    uint32_t control_mask = GPU_TEST_CDCLK_CD2X_DIV_MASK |
        GPU_TEST_CDCLK_PIPE_MASK | GPU_TEST_CDCLK_FREQ_MASK;

    if (config == NULL || config->pll_ratio > 0x7FU) {
        return -1;
    }
    if (gpu_cdclk_valid) {
        if (config->frequency_khz != gpu_cdclk_khz ||
            config->pll_ratio != gpu_cdclk_pll_ratio) {
            gpu_log("I915_GPU: live CDCLK transition is not supported\r\n");
            return -2;
        }
        if ((gpu_test_read_reg(dev, GPU_TEST_REG_BXT_DE_PLL_ENABLE) &
                (GPU_TEST_BXT_DE_PLL_ENABLE | GPU_TEST_BXT_DE_PLL_LOCK |
                 GPU_TEST_BXT_DE_PLL_RATIO_MASK)) !=
                (GPU_TEST_BXT_DE_PLL_ENABLE | GPU_TEST_BXT_DE_PLL_LOCK |
                 config->pll_ratio) ||
            (gpu_test_read_reg(dev, GPU_TEST_REG_CDCLK_CTL) & control_mask) !=
                config->cdclk_ctl) {
            gpu_log("I915_GPU: CDCLK readback mismatch\r\n");
            return -3;
        }
        return 0;
    }

    if (!gpu_cdclk_saved_valid) {
        gpu_cdclk_saved_pll =
            gpu_test_read_reg(dev, GPU_TEST_REG_BXT_DE_PLL_ENABLE);
        gpu_cdclk_saved_control =
            gpu_test_read_reg(dev, GPU_TEST_REG_CDCLK_CTL);
        gpu_cdclk_saved_valid = 1;
    }
    pll_value = gpu_test_read_reg(dev, GPU_TEST_REG_BXT_DE_PLL_ENABLE);
    if ((pll_value & GPU_TEST_BXT_DE_PLL_ENABLE) == 0U) {
        gpu_test_write_reg(dev, GPU_TEST_REG_BXT_DE_PLL_ENABLE,
            config->pll_ratio * 2U);
        gpu_test_write_reg(dev, GPU_TEST_REG_BXT_DE_PLL_ENABLE,
            config->pll_ratio);
        gpu_test_write_reg(dev, GPU_TEST_REG_BXT_DE_PLL_ENABLE,
            GPU_TEST_BXT_DE_PLL_ENABLE | config->pll_ratio);
    } else if ((pll_value & GPU_TEST_BXT_DE_PLL_RATIO_MASK) !=
        config->pll_ratio) {
        gpu_log("I915_GPU: CDCLK PLL is active at an unexpected ratio\r\n");
        return -4;
    }
    if (gpu_wait_reg(dev, GPU_TEST_REG_BXT_DE_PLL_ENABLE,
            GPU_TEST_BXT_DE_PLL_LOCK, GPU_TEST_BXT_DE_PLL_LOCK,
            GPU_TEST_CDCLK_TIMEOUT_MS) != 0) {
        gpu_log("I915_GPU: CDCLK PLL lock timeout\r\n");
        return -5;
    }
    gpu_cdclk_khz = config->frequency_khz;
    gpu_cdclk_pll_ratio = config->pll_ratio;
    gpu_cdclk_valid = 1;
    gpu_test_write_reg(dev, GPU_TEST_REG_CDCLK_CTL, config->cdclk_ctl);
    if ((gpu_test_read_reg(dev, GPU_TEST_REG_CDCLK_CTL) & control_mask) !=
        config->cdclk_ctl) {
        gpu_log("I915_GPU: CDCLK control readback mismatch\r\n");
        return -6;
    }
    gpu_log("I915_GPU: CDCLK selected and locked\r\n");
    return 0;
}

static int gpu_restore_cdclk(const struct gpu_test_device *dev)
{
    uint32_t value;

    if (!gpu_cdclk_saved_valid) {
        return 0;
    }
    if ((gpu_cdclk_saved_pll & GPU_TEST_BXT_DE_PLL_ENABLE) == 0U) {
        value = gpu_test_read_reg(dev, GPU_TEST_REG_BXT_DE_PLL_ENABLE);
        gpu_test_write_reg(dev, GPU_TEST_REG_BXT_DE_PLL_ENABLE,
            value & ~GPU_TEST_BXT_DE_PLL_ENABLE);
        if (gpu_wait_reg(dev, GPU_TEST_REG_BXT_DE_PLL_ENABLE,
                GPU_TEST_BXT_DE_PLL_LOCK, 0U,
                GPU_TEST_CDCLK_TIMEOUT_MS) != 0) {
            gpu_log("I915_GPU: CDCLK PLL did not unlock\r\n");
            return -1;
        }
        gpu_test_write_reg(dev, GPU_TEST_REG_BXT_DE_PLL_ENABLE,
            gpu_cdclk_saved_pll);
    }
    gpu_test_write_reg(dev, GPU_TEST_REG_CDCLK_CTL,
        gpu_cdclk_saved_control);
    gpu_cdclk_valid = 0;
    gpu_cdclk_saved_valid = 0;
    gpu_cdclk_khz = 0U;
    gpu_cdclk_pll_ratio = 0U;
    return 0;
}

static int gpu_calculate_dpll(uint32_t pixel_clock_khz,
                              struct gpu_dpll_config *config)
{
    /*
     * ICL+ combo-PHY HDMI WRPLL search. Alder Lake-N supplies 38.4 MHz,
     * which the DPLL divides to 19.2 MHz, and display version 12+ writes
     * half of the nominal fractional divider.
     */
    static const uint8_t dividers[] = {
        2U, 4U, 6U, 8U, 10U, 12U, 14U, 16U, 18U, 20U, 24U, 28U,
        30U, 32U, 36U, 40U, 42U, 44U, 48U, 50U, 52U, 54U, 56U,
        60U, 64U, 66U, 68U, 70U, 72U, 76U, 78U, 80U, 84U, 88U,
        90U, 92U, 96U, 98U, 100U, 102U, 3U, 5U, 7U, 9U, 15U, 21U
    };
    const uint32_t dco_min_khz = 7998000U;
    const uint32_t dco_max_khz = 10000000U;
    const uint32_t dco_mid_khz = (7998000U + 10000000U) / 2U;
    uint32_t afe_clock_khz;
    uint32_t best_centrality = UINT32_MAX;
    uint32_t best_dco_khz = 0U;
    uint32_t best_divider = 0U;
    uint32_t pdiv = 0U;
    uint32_t qdiv = 0U;
    uint32_t kdiv = 0U;
    uint32_t pdiv_encoding;
    uint32_t kdiv_encoding;
    uint64_t dco_fixed;
    uint32_t dco_integer;
    uint32_t dco_fraction;
    uint32_t index;

    if (config == NULL || pixel_clock_khz > UINT32_MAX / 5U) {
        return -1;
    }
    afe_clock_khz = pixel_clock_khz * 5U;
    for (index = 0U; index < sizeof(dividers) / sizeof(dividers[0]);
         index++) {
        uint32_t divider = dividers[index];
        uint32_t dco_khz;
        uint32_t centrality;

        if (afe_clock_khz > UINT32_MAX / divider) {
            continue;
        }
        dco_khz = afe_clock_khz * divider;
        if (dco_khz < dco_min_khz || dco_khz > dco_max_khz) {
            continue;
        }
        centrality = dco_khz > dco_mid_khz ?
            dco_khz - dco_mid_khz : dco_mid_khz - dco_khz;
        if (centrality < best_centrality) {
            best_centrality = centrality;
            best_dco_khz = dco_khz;
            best_divider = divider;
        }
    }
    if (best_divider == 0U) {
        return -2;
    }

    if ((best_divider & 1U) == 0U) {
        if (best_divider == 2U) {
            pdiv = 2U;
            qdiv = 1U;
            kdiv = 1U;
        } else if (best_divider % 4U == 0U) {
            pdiv = 2U;
            qdiv = best_divider / 4U;
            kdiv = 2U;
        } else if (best_divider % 6U == 0U) {
            pdiv = 3U;
            qdiv = best_divider / 6U;
            kdiv = 2U;
        } else if (best_divider % 5U == 0U) {
            pdiv = 5U;
            qdiv = best_divider / 10U;
            kdiv = 2U;
        } else if (best_divider % 14U == 0U) {
            pdiv = 7U;
            qdiv = best_divider / 14U;
            kdiv = 2U;
        }
    } else if (best_divider == 3U || best_divider == 5U ||
               best_divider == 7U) {
        pdiv = best_divider;
        qdiv = 1U;
        kdiv = 1U;
    } else {
        pdiv = best_divider / 3U;
        qdiv = 1U;
        kdiv = 3U;
    }
    if (pdiv == 0U || qdiv == 0U || kdiv == 0U) {
        return -3;
    }

    if (pdiv == 2U) {
        pdiv_encoding = 1U;
    } else if (pdiv == 3U) {
        pdiv_encoding = 2U;
    } else if (pdiv == 5U) {
        pdiv_encoding = 4U;
    } else if (pdiv == 7U) {
        pdiv_encoding = 8U;
    } else {
        return -4;
    }
    if (kdiv == 1U) {
        kdiv_encoding = 1U;
    } else if (kdiv == 2U) {
        kdiv_encoding = 2U;
    } else if (kdiv == 3U) {
        kdiv_encoding = 4U;
    } else {
        return -5;
    }

    dco_fixed = ((uint64_t)best_dco_khz << 15) /
        GPU_TEST_DPLL_REF_CLOCK_KHZ;
    dco_integer = (uint32_t)(dco_fixed >> 15);
    dco_fraction = (uint32_t)(dco_fixed & 0x7FFFU);
    dco_fraction = (dco_fraction + 1U) / 2U;

    config->cfgcr0 = (dco_fraction << 10) | dco_integer;
    config->cfgcr1 = (qdiv << 10) |
        (qdiv == 1U ? 0U : (1U << 9)) |
        (kdiv_encoding << 6) | (pdiv_encoding << 2);
    return 0;
}

static void gpu_write_dpll_config(const struct gpu_test_device *dev,
                                  const struct gpu_dpll_config *config)
{
    gpu_test_write_reg(dev, GPU_TEST_REG_DPLL0_CFGCR0, config->cfgcr0);
    gpu_test_write_reg(dev, GPU_TEST_REG_DPLL0_CFGCR1, config->cfgcr1);
}

static int gpu_wait_dpll_locked(const struct gpu_test_device *dev)
{
    return gpu_wait_reg(dev, GPU_TEST_REG_DPLL0_ENABLE,
        GPU_TEST_DPLL_LOCK, GPU_TEST_DPLL_LOCK,
        GPU_TEST_DPLL_TIMEOUT_MS);
}

static int gpu_program_hdmi_phy(const struct gpu_test_device *dev)
{
    const uint32_t dw4_mask = GPU_TEST_PHY_POST_CURSOR_MASK |
        GPU_TEST_PHY_CURSOR_COEFF_MASK;
    const uint32_t dw5_mask = GPU_TEST_PHY_SCALING_MODE_MASK |
        GPU_TEST_PHY_RTERM_MASK | GPU_TEST_PHY_COEFF_POLARITY |
        GPU_TEST_PHY_CURSOR_PROGRAM | GPU_TEST_PHY_TAP2_DISABLE |
        GPU_TEST_PHY_TAP3_DISABLE;
    uint32_t pcs_dw1;
    uint32_t tx_dw5;
    uint32_t cl_dw10;
    uint32_t lane;

    gpu_update_reg_from(dev, GPU_TEST_REG_PHY_B_PCS_DW1_LN0,
        GPU_TEST_REG_PHY_B_PCS_DW1_GRP,
        GPU_TEST_PHY_COMMON_KEEPER_EN, 0U);
    for (lane = 0U; lane < 4U; lane++) {
        gpu_update_reg(dev,
            GPU_TEST_REG_PHY_B_TX_DW4_LN0 +
                lane * GPU_TEST_PHY_LANE_STRIDE,
            GPU_TEST_PHY_LOADGEN_SELECT,
            lane == 0U ? 0U : GPU_TEST_PHY_LOADGEN_SELECT);
    }
    gpu_update_reg(dev, GPU_TEST_REG_PHY_B_CL_DW5, 0U,
        GPU_TEST_PHY_SUS_CLOCK_CONFIG);

    gpu_update_reg_from(dev, GPU_TEST_REG_PHY_B_TX_DW5_LN0,
        GPU_TEST_REG_PHY_B_TX_DW5_GRP,
        GPU_TEST_PHY_TX_TRAINING_EN, 0U);
    gpu_update_reg_from(dev, GPU_TEST_REG_PHY_B_TX_DW5_LN0,
        GPU_TEST_REG_PHY_B_TX_DW5_GRP, dw5_mask,
        GPU_TEST_PHY_SCALING_MODE_2 | GPU_TEST_PHY_RTERM_6 |
        GPU_TEST_PHY_TAP3_DISABLE);
    for (lane = 0U; lane < 4U; lane++) {
        uint32_t lane_offset = lane * GPU_TEST_PHY_LANE_STRIDE;

        gpu_update_reg(dev, GPU_TEST_REG_PHY_B_TX_DW2_LN0 + lane_offset,
            GPU_TEST_PHY_SWING_MASK | GPU_TEST_PHY_RCOMP_MASK,
            GPU_TEST_PHY_SWING_SELECT_10 | GPU_TEST_PHY_RCOMP_0X98);
        gpu_update_reg(dev, GPU_TEST_REG_PHY_B_TX_DW4_LN0 + lane_offset,
            dw4_mask, GPU_TEST_PHY_CURSOR_COEFF_0X3F);
        gpu_update_reg(dev, GPU_TEST_REG_PHY_B_TX_DW7_LN0 + lane_offset,
            GPU_TEST_PHY_N_SCALAR_MASK, GPU_TEST_PHY_N_SCALAR_0X60);
    }
    gpu_update_reg_from(dev, GPU_TEST_REG_PHY_B_TX_DW5_LN0,
        GPU_TEST_REG_PHY_B_TX_DW5_GRP, 0U,
        GPU_TEST_PHY_TX_TRAINING_EN);
    gpu_update_reg(dev, GPU_TEST_REG_PHY_B_CL_DW10,
        GPU_TEST_PHY_PWR_DOWN_LN_MASK, 0U);

    pcs_dw1 = gpu_test_read_reg(dev, GPU_TEST_REG_PHY_B_PCS_DW1_LN0);
    tx_dw5 = gpu_test_read_reg(dev, GPU_TEST_REG_PHY_B_TX_DW5_LN0);
    cl_dw10 = gpu_test_read_reg(dev, GPU_TEST_REG_PHY_B_CL_DW10);
    if ((pcs_dw1 & GPU_TEST_PHY_COMMON_KEEPER_EN) != 0U ||
        (tx_dw5 & GPU_TEST_PHY_TX_TRAINING_EN) == 0U ||
        (cl_dw10 & GPU_TEST_PHY_PWR_DOWN_LN_MASK) != 0U) {
        gpu_log("I915_GPU: HDMI PHY B programming failed\r\n");
        gpu_test_report_reg("I915_GPU: PHY_B_PCS_DW1_GRP", pcs_dw1);
        gpu_test_report_reg("I915_GPU: PHY_B_TX_DW5_GRP", tx_dw5);
        gpu_test_report_reg("I915_GPU: PHY_B_CL_DW10", cl_dw10);
        return -1;
    }
    return 0;
}

static void gpu_program_mode_timings(const struct gpu_test_device *dev,
                                     const struct gpu_fixed_mode *mode)
{
    uint32_t avi_data[GPU_TEST_VIDEO_DIP_DATA_DWORDS];
    uint32_t dip_ctl;
    uint32_t index;

    gpu_build_avi_infoframe(mode, avi_data);
    dip_ctl = gpu_test_read_reg(dev, GPU_TEST_REG_VIDEO_DIP_CTL_A);
    dip_ctl &= ~GPU_TEST_VIDEO_DIP_ENABLE_AVI;
    gpu_test_write_reg(dev, GPU_TEST_REG_VIDEO_DIP_CTL_A, dip_ctl);
    for (index = 0U; index < GPU_TEST_VIDEO_DIP_DATA_DWORDS; index++) {
        gpu_test_write_reg(dev,
            GPU_TEST_REG_VIDEO_DIP_AVI_DATA_A + index * 4U,
            avi_data[index]);
    }
    gpu_test_write_reg(dev, GPU_TEST_REG_VIDEO_DIP_CTL_A,
        dip_ctl | GPU_TEST_VIDEO_DIP_ENABLE_AVI);
    gpu_test_write_reg(dev, GPU_TEST_REG_PIPESRC_A,
        gpu_mode_pipe_source(mode));
    gpu_test_write_reg(dev, GPU_TEST_REG_PIPE_UNK_6007C, 0x00000000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_PIPE_UNK_60028, 0x00000000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_HTOTAL_A,
        gpu_mode_htotal(mode));
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_HBLANK_A,
        gpu_mode_htotal(mode));
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_HSYNC_A,
        gpu_mode_hsync(mode));
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_VTOTAL_A,
        gpu_mode_vtotal(mode));
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_VBLANK_A,
        gpu_mode_vblank(mode));
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_VSYNC_A,
        gpu_mode_vsync(mode));
}

static void gpu_program_mode_auxiliary(const struct gpu_test_device *dev,
                                       const struct gpu_fixed_mode *mode)
{
    gpu_test_write_reg(dev, GPU_TEST_REG_WM_LINETIME_A,
        gpu_mode_line_time(mode));
}

static int gpu_program_fixed_mode(const struct gpu_test_device *dev,
                                  const struct gpu_fixed_mode *mode)
{
    struct gpu_dpll_config config;
    struct gpu_cdclk_config cdclk;

    if (gpu_calculate_cdclk(mode->info.pixel_clock_khz, &cdclk) != 0 ||
        gpu_program_cdclk(dev, &cdclk) != 0) {
        gpu_log("I915_GPU: CDCLK configuration failed\r\n");
        return -1;
    }
    if (gpu_program_hdmi_phy(dev) != 0) {
        return -2;
    }
    if (gpu_calculate_dpll(mode->info.pixel_clock_khz, &config) != 0) {
        gpu_log("I915_GPU: DPLL divider calculation failed\r\n");
        return -3;
    }
    gpu_test_write_reg(dev, GPU_TEST_REG_DPLL0_ENABLE,
        GPU_TEST_DPLL_POWER_ENABLE);
    if (gpu_wait_reg(dev, GPU_TEST_REG_DPLL0_ENABLE,
            GPU_TEST_DPLL_POWER_STATE, GPU_TEST_DPLL_POWER_STATE,
            GPU_TEST_DPLL_TIMEOUT_MS) != 0) {
        gpu_log("I915_GPU: DPLL0 power state timeout\r\n");
        return -4;
    }
    gpu_test_write_reg(dev, GPU_TEST_REG_DPLL0_ENABLE,
        GPU_TEST_DPLL_ENABLE | GPU_TEST_DPLL_POWER_ENABLE |
        GPU_TEST_DPLL_POWER_STATE);
    gpu_write_dpll_config(dev, &config);
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_CLK_SEL_A,
        GPU_TEST_VAL_TRANS_CLK_SEL_A);
    gpu_test_write_reg(dev, GPU_TEST_REG_DPCLKA_CFGCR0, 0x01E07C00U);
    gpu_test_write_reg(dev, GPU_TEST_REG_DPCLKA_CFGCR0, 0x01E07400U);
    if (gpu_wait_dpll_locked(dev) != 0) {
        gpu_log("I915_GPU: DPLL0 lock timeout\r\n");
        return -5;
    }
    gpu_test_write_reg(dev, GPU_TEST_REG_PIPE_UNK_70058, 0x9C000000U);
    gpu_program_mode_timings(dev, mode);
    return 0;
}

static int gpu_program_runtime_mode(const struct gpu_test_device *dev,
                                    const struct gpu_fixed_mode *mode)
{
    struct gpu_dpll_config config;
    struct gpu_cdclk_config cdclk;

    if (gpu_calculate_cdclk(mode->info.pixel_clock_khz, &cdclk) != 0 ||
        gpu_program_cdclk(dev, &cdclk) != 0) {
        gpu_log("I915_GPU: CDCLK configuration failed\r\n");
        return -1;
    }
    if (gpu_program_hdmi_phy(dev) != 0) {
        return -2;
    }
    if (gpu_calculate_dpll(mode->info.pixel_clock_khz, &config) != 0) {
        gpu_log("I915_GPU: DPLL divider calculation failed\r\n");
        return -3;
    }
    gpu_test_write_reg(dev, GPU_TEST_REG_DPCLKA_CFGCR0, 0x01E07C00U);
    gpu_test_write_reg(dev, GPU_TEST_REG_DPLL0_ENABLE,
        GPU_TEST_DPLL_LOCK | GPU_TEST_DPLL_POWER_ENABLE |
        GPU_TEST_DPLL_POWER_STATE);
    gpu_test_write_reg(dev, GPU_TEST_REG_DPLL0_ENABLE,
        GPU_TEST_DPLL_POWER_STATE);
    gpu_test_write_reg(dev, GPU_TEST_REG_DPLL_UNK_45250, 0U);
    gpu_test_write_reg(dev, GPU_TEST_REG_DPLL_UNK_45250, 1U);
    gpu_test_write_reg(dev, GPU_TEST_REG_DPLL0_ENABLE,
        GPU_TEST_DPLL_POWER_ENABLE);
    if (gpu_wait_reg(dev, GPU_TEST_REG_DPLL0_ENABLE,
            GPU_TEST_DPLL_POWER_STATE, GPU_TEST_DPLL_POWER_STATE,
            GPU_TEST_DPLL_TIMEOUT_MS) != 0) {
        gpu_log("I915_GPU: DPLL0 power state timeout\r\n");
        return -4;
    }
    gpu_write_dpll_config(dev, &config);
    gpu_test_write_reg(dev, GPU_TEST_REG_DPLL0_ENABLE,
        GPU_TEST_DPLL_ENABLE | GPU_TEST_DPLL_POWER_ENABLE |
        GPU_TEST_DPLL_POWER_STATE);
    if (gpu_wait_dpll_locked(dev) != 0) {
        gpu_log("I915_GPU: DPLL0 lock timeout\r\n");
        return -5;
    }
    gpu_test_write_reg(dev, GPU_TEST_REG_PIPE_UNK_70058, 0x9C000000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_DPCLKA_CFGCR0, 0x01E07C00U);
    gpu_test_write_reg(dev, GPU_TEST_REG_DPCLKA_CFGCR0, 0x01E07400U);
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_CLK_SEL_A,
        GPU_TEST_VAL_TRANS_CLK_SEL_A);
    gpu_program_mode_timings(dev, mode);
    return 0;
}

static void gpu_program_plane(const struct gpu_test_device *dev,
                              uint32_t width, uint32_t height)
{
    gpu_test_write_reg(dev, GPU_TEST_REG_PLANE_CTL_A,
        GPU_TEST_VAL_PLANE_CTL_A);
    gpu_test_write_reg(dev, GPU_TEST_REG_PLANE_STRIDE_A,
        GPU_TEST_VAL_PLANE_STRIDE_A);
    gpu_test_write_reg(dev, GPU_TEST_REG_PLANE_SIZE_A,
        gpu_plane_size_value(width, height));
    gpu_test_write_reg(dev, GPU_TEST_REG_PLANE_POS_A, 0x00000000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_PLANE_OFFSET_A, 0x00000000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_PLANE_COLOR_CTL_A, 0x00002000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_PLANE_SURF_A, gpu_front_offset());
}

static int gpu_validate_active_mode(const struct gpu_test_device *dev,
                                    const struct gpu_fixed_mode *mode,
                                    uint32_t width, uint32_t height)
{
    if (gpu_test_read_reg(dev, GPU_TEST_REG_PIPESRC_A) !=
            gpu_mode_pipe_source(mode) ||
        gpu_test_read_reg(dev, GPU_TEST_REG_TRANS_HTOTAL_A) !=
            gpu_mode_htotal(mode) ||
        gpu_test_read_reg(dev, GPU_TEST_REG_TRANS_HBLANK_A) !=
            gpu_mode_htotal(mode) ||
        gpu_test_read_reg(dev, GPU_TEST_REG_TRANS_HSYNC_A) !=
            gpu_mode_hsync(mode) ||
        gpu_test_read_reg(dev, GPU_TEST_REG_TRANS_VTOTAL_A) !=
            gpu_mode_vtotal(mode) ||
        gpu_test_read_reg(dev, GPU_TEST_REG_TRANS_VBLANK_A) !=
            gpu_mode_vblank(mode) ||
        gpu_test_read_reg(dev, GPU_TEST_REG_TRANS_VSYNC_A) !=
            gpu_mode_vsync(mode) ||
        gpu_test_read_reg(dev, GPU_TEST_REG_PLANE_SIZE_A) !=
            gpu_plane_size_value(width, height) ||
        gpu_test_read_reg(dev, GPU_TEST_REG_PLANE_SURFLIVE_A) !=
            gpu_front_offset() ||
        (gpu_test_read_reg(dev, GPU_TEST_REG_TRANSCONF_A) &
            0x80000000U) == 0U ||
        (gpu_test_read_reg(dev, GPU_TEST_REG_DDI_BUF_CTL_B) &
            0x80000000U) == 0U) {
        return -1;
    }
    if (gpu_has_fault(dev)) {
        return -2;
    }
    return 0;
}

static int gpu_runtime_modeset(const struct gpu_test_device *dev,
                               const struct gpu_fixed_mode *mode,
                               uint32_t draw_width, uint32_t draw_height)
{
    gpu_test_write_reg(dev, GPU_TEST_REG_PLANE_CTL_A, 0U);
    gpu_test_write_reg(dev, GPU_TEST_REG_PLANE_SURF_A, gpu_front_offset());
    if (gpu_wait_frame_advance(dev, GPU_FLIP_TIMEOUT_MS) != 0 ||
        gpu_wait_reg(dev, GPU_TEST_REG_PLANE_CTL_A,
            GPU_TEST_PLANE_ENABLE, 0U,
            GPU_TEST_TRANSCODER_TIMEOUT_MS) != 0) {
        return -1;
    }

    gpu_test_write_reg(dev, GPU_TEST_REG_TRANSCONF_A,
        GPU_TEST_VAL_TRANSCONF_TEARDOWN);
    if (gpu_wait_reg(dev, GPU_TEST_REG_TRANSCONF_A,
            GPU_TEST_TRANS_STATE_ENABLE, 0U,
            GPU_TEST_TRANSCODER_TIMEOUT_MS) != 0) {
        return -2;
    }
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_DDI_FUNC_CTL_A, 0x00030000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_DDI_BUF_CTL_B, 0U);
    if (gpu_wait_reg(dev, GPU_TEST_REG_DDI_BUF_CTL_B,
            GPU_TEST_DDI_BUF_IDLE, GPU_TEST_DDI_BUF_IDLE,
            GPU_TEST_DDI_TIMEOUT_MS) != 0) {
        return -3;
    }
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_CLK_SEL_A, 0U);

    if (gpu_program_runtime_mode(dev, mode) != 0) {
        return -4;
    }
    gpu_test_write_reg(dev, GPU_TEST_REG_PIPE_UNK_60420, 0U);
    gpu_test_write_reg(dev, GPU_TEST_REG_PIPE_UNK_6002C, 0U);
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANSCONF_A,
        GPU_TEST_VAL_TRANSCONF_DISABLE);
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_UNK_70034,
        GPU_TEST_VAL_TRANS_UNK_70034);
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_UNK_70038,
        GPU_TEST_VAL_TRANS_UNK_70038);
    gpu_program_mode_auxiliary(dev, mode);
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_DDI_FUNC_CTL2_A, 0U);
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_DDI_FUNC_CTL_A,
        GPU_TEST_VAL_TRANS_DDI_FUNC_CTL_A);
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_UNK_70028,
        GPU_TEST_VAL_TRANS_UNK_70028);

    gpu_program_plane(dev, draw_width, draw_height);
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANSCONF_A,
        GPU_TEST_VAL_TRANSCONF_ENABLE);
    gpu_test_write_reg(dev, GPU_TEST_REG_DDI_BUF_CTL_B, 0x80000000U);
    if (gpu_wait_reg(dev, GPU_TEST_REG_DDI_BUF_CTL_B,
            GPU_TEST_DDI_BUF_IDLE, 0U, GPU_TEST_DDI_TIMEOUT_MS) != 0) {
        return -3;
    }
    if (gpu_wait_reg(dev, GPU_TEST_REG_TRANSCONF_A,
            GPU_TEST_TRANS_STATE_ENABLE, GPU_TEST_TRANS_STATE_ENABLE,
            GPU_TEST_TRANSCODER_TIMEOUT_MS) != 0) {
        return -4;
    }
    gpu_test_write_reg(dev, GPU_TEST_REG_PLANE_SURF_A, gpu_front_offset());
    if (gpu_wait_frame_advance(dev, GPU_FLIP_TIMEOUT_MS) != 0 ||
        gpu_wait_reg(dev, GPU_TEST_REG_PLANE_SURFLIVE_A, UINT32_MAX,
            gpu_front_offset(), GPU_FLIP_TIMEOUT_MS) != 0) {
        return -5;
    }
    gpu_test_copy_framebuffer_to_aperture(dev);

    return gpu_validate_active_mode(dev, mode, draw_width, draw_height);
}

/*
 * Step 2: replays Pipe A's transcoder bring-up sequence captured from
 * the Service VM's real, working i915 modeset (README.md), then
 * configures and enables Plane 1 to point at our own framebuffer
 * instead of i915's.
 *
 * This is inherently a best-effort, blind register replay: no
 * verification beyond MMIO readback is possible on this remote target
 * (no monitor access). If the picture does not come up, see the
 * "Step 2" section of README.md for the next things to check (GGTT
 * PTE offset assumption, framebuffer GPA==HPA assumption, whether an
 * explicit vblank wait/commit step is needed between register writes).
 */
static int gpu_start_display(const struct gpu_test_device *dev)
{
    const struct gpu_fixed_mode *mode;
    uint32_t readback;

    if (!gpu_hotplug_state_valid || gpu_hotplug_connected) {
        (void)gpu_refresh_edid();
    }
    mode = gpu_selected_mode;
    if (gpu_test_power_well_bringup(dev) != 0) {
        return -1;
    }

    gpu_test_flush_framebuffer_cache();

    gpu_log("I915_GPU: programming GGTT and framebuffer aperture\r\n");
    gpu_test_program_ggtt(dev);
    gpu_test_copy_framebuffer_to_aperture(dev);

    gpu_log("I915_GPU: starting selected fixed HDMI display pipeline\r\n");
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANSCONF_A,
                        GPU_TEST_VAL_TRANSCONF_TEARDOWN);

    gpu_test_write_reg(dev, GPU_TEST_REG_PIPE_UNK_7003C, 0x01038806U);

    gpu_log("GPU_DIRECT: Step 4: programming HDMI PHY B and DPLL0 ...\r\n");
    if (gpu_program_fixed_mode(dev, mode) != 0) {
        return -2;
    }
    gpu_test_write_reg(dev, GPU_TEST_REG_PIPE_UNK_60420, 0x00000000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_PIPE_UNK_6002C, 0x00000000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANSCONF_A,
                        GPU_TEST_VAL_TRANSCONF_DISABLE);
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_UNK_70034,
                        GPU_TEST_VAL_TRANS_UNK_70034);
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_UNK_70038,
                        GPU_TEST_VAL_TRANS_UNK_70038);
    gpu_program_mode_auxiliary(dev, mode);
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_DDI_FUNC_CTL2_A,
                        0x00000000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_DDI_FUNC_CTL_A,
                        GPU_TEST_VAL_TRANS_DDI_FUNC_CTL_A);
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_UNK_70028,
                        GPU_TEST_VAL_TRANS_UNK_70028);

    gpu_log("GPU_DIRECT: Step 2: configuring plane 1 (our framebuffer) "
             "...\r\n");
    /*
     * i915 programs PLANE_CTL before PLANE_SURF. The SURF write is the
     * update trigger that latches the preceding plane state.
     */
    gpu_program_plane(dev, gpu_draw_width, gpu_draw_height);

    gpu_log("GPU_DIRECT: Step 2: enabling transcoder (final) ...\r\n");
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANSCONF_A,
                        GPU_TEST_VAL_TRANSCONF_ENABLE);

    gpu_display_started = 1;
    gpu_log("GPU_DIRECT: Step 4: enabling DDI port B physical output "
             "(this is believed to be the actual missing piece for a "
             "visible picture -- see README.md) ...\r\n");
    gpu_test_write_reg(dev, GPU_TEST_REG_DDI_BUF_CTL_B, 0x80000000U);
    if (gpu_wait_reg(dev, GPU_TEST_REG_DDI_BUF_CTL_B,
            GPU_TEST_DDI_BUF_IDLE, 0U, GPU_TEST_DDI_TIMEOUT_MS) != 0) {
        gpu_log("I915_GPU: DDI B buffer enable timeout\r\n");
        return -3;
    }
    if (gpu_wait_reg(dev, GPU_TEST_REG_TRANSCONF_A,
            GPU_TEST_TRANS_STATE_ENABLE, GPU_TEST_TRANS_STATE_ENABLE,
            GPU_TEST_TRANSCODER_TIMEOUT_MS) != 0) {
        gpu_log("I915_GPU: transcoder enable timeout\r\n");
        return -4;
    }
    /*
     * Commit the plane state once more with the pipe actively producing
     * vblanks, then allow multiple 60 Hz frames for SURFLIVE to update.
     */
    gpu_test_write_reg(dev, GPU_TEST_REG_PLANE_SURF_A, gpu_front_offset());
    if (gpu_wait_frame_advance(dev, GPU_FLIP_TIMEOUT_MS) != 0 ||
        gpu_wait_reg(dev, GPU_TEST_REG_PLANE_SURFLIVE_A, UINT32_MAX,
            gpu_front_offset(), GPU_FLIP_TIMEOUT_MS) != 0) {
        gpu_log("I915_GPU: initial plane surface latch timeout\r\n");
        return -5;
    }

    /*
     * Repeat the aperture copy after scanout is live. If pre-enable
     * writes were lost or reordered, this gives the active plane a
     * second coherent update without changing its surface address.
     */
    gpu_test_copy_framebuffer_to_aperture(dev);

    gpu_log("GPU_DIRECT: Step 2: readback after mode-set:\r\n");
    readback = gpu_test_read_reg(dev, GPU_TEST_REG_TRANSCONF_A);
    gpu_test_report_reg("TRANSCONF_A (after)  ", readback);
    readback = gpu_test_read_reg(dev, GPU_TEST_REG_PLANE_CTL_A);
    gpu_test_report_reg("PLANE_CTL_A (after)  ", readback);
    readback = gpu_test_read_reg(dev, GPU_TEST_REG_PLANE_SURF_A);
    gpu_test_report_reg("PLANE_SURF_A (after) ", readback);
    readback = gpu_test_read_reg(dev, GPU_TEST_REG_PLANE_SURFLIVE_A);
    gpu_test_report_reg("PLANE_SURFLIVE_A      ", readback);
    readback = gpu_test_read_reg(dev, GPU_TEST_REG_PLANE_STRIDE_A);
    gpu_test_report_reg("PLANE_STRIDE_A        ", readback);
    readback = gpu_test_read_reg(dev, GPU_TEST_REG_PLANE_SIZE_A);
    gpu_test_report_reg("PLANE_SIZE_A          ", readback);
    readback = gpu_test_read_reg(dev, GPU_TEST_REG_PLANE_COLOR_CTL_A);
    gpu_test_report_reg("PLANE_COLOR_CTL_A     ", readback);
    readback = gpu_test_read_reg(dev, GPU_TEST_REG_DDI_BUF_CTL_B);
    gpu_test_report_reg("DDI_BUF_CTL_B (after)", readback);
    readback = gpu_test_read_reg(dev, GPU_TEST_REG_TRANS_DDI_FUNC_CTL_A);
    gpu_test_report_reg("TRANS_DDI_FUNC_CTL_A ", readback);
    readback = gpu_test_read_reg(dev, GPU_TEST_REG_TRANS_HTOTAL_A);
    gpu_test_report_reg("TRANS_HTOTAL_A        ", readback);

    /* Round-trip sanity check: read back the first PTE used by SURF,
     * to confirm at least the GGTT write path itself landed (does not
     * prove the GPU's scanout hardware reads the same PTE the same
     * way, only that our write reached the PTE array and stuck). */
    readback = gpu_test_read_reg(dev, GPU_TEST_GGTT_PTE_OFFSET +
        (GPU_TEST_APERTURE_OFFSET / GPU_TEST_PAGE_SIZE) * 8U);
    gpu_test_report_reg("GGTT active PTE lo    ", readback);
    readback = gpu_test_read_reg(dev, GPU_TEST_GGTT_PTE_OFFSET +
        (GPU_TEST_APERTURE_OFFSET / GPU_TEST_PAGE_SIZE) * 8U + 4U);
    gpu_test_report_reg("GGTT active PTE hi    ", readback);
    gpu_test_report_reg("GEN12_RING_FAULT      ",
        gpu_test_read_reg(dev, GPU_TEST_REG_GEN12_RING_FAULT));
    gpu_test_report_reg("GEN12_FAULT_TLB_DATA0 ",
        gpu_test_read_reg(dev, GPU_TEST_REG_GEN12_FAULT_TLB_DATA0));
    gpu_test_report_reg("GEN12_FAULT_TLB_DATA1 ",
        gpu_test_read_reg(dev, GPU_TEST_REG_GEN12_FAULT_TLB_DATA1));

    gpu_log("I915_GPU: display pipeline active\r\n");
    return 0;
}

static int gpu_init_locked(void)
{
    if (gpu_device_ready || gpu_display_started) {
        gpu_log("I915_GPU: init refused while driver is initialized\r\n");
        return -3;
    }
    if (gpu_display_power_acquired || gpu_power_pw1_requested ||
        gpu_power_pipe_a_requested ||
        gpu_power_ddi_b_requested || gpu_cdclk_valid || gpu_cdclk_saved_valid) {
        gpu_log("I915_GPU: init refused after incomplete display power "
                "cleanup\r\n");
        return -4;
    }
    gpu_device_ready = 0;
    gpu_display_started = 0;
    gpu_draw_width = I915_GPU_WIDTH;
    gpu_draw_height = I915_GPU_HEIGHT;
    gpu_selected_mode = &gpu_fixed_modes[0];
    gpu_front_buffer = 0U;
    gpu_pending_clear(0U);
    gpu_pending_clear(1U);
    gpu_dirty_since_present = 0;
    gpu_hotplug_monitor_active = 0;
    gpu_hotplug_register_available = 0;
    gpu_hotplug_state_valid = 0;
    gpu_hotplug_connected = 0;
    gpu_hotplug_resume_pending = 0;
    gpu_hotplug_ctl_saved_valid = 0;
    gpu_hotplug_ctl_saved_enable = 0U;
    gpu_edid_block_count = 0U;
    gpu_edid_valid = 0;
    gpu_edid_auto_mode = 0;
    gpu_edid_preferred_mode = UINT32_MAX;
    gpu_log("I915_GPU: discovering passed-through Intel GPU\r\n");

    if (!gpu_test_discover(&gpu_device)) {
        gpu_log("I915_GPU: no Intel display device on PCI bus 0\r\n");
        return -1;
    }

    if (gpu_device.bar0_phys == 0U || gpu_device.bar2_phys == 0U) {
        gpu_log("I915_GPU: BAR0 or BAR2 is zero\r\n");
        return -2;
    }

    gpu_device.bar0_virt =
        (volatile uint8_t *)(uintptr_t)gpu_device.bar0_phys;
    gpu_device.bar2_virt =
        (volatile uint8_t *)(uintptr_t)gpu_device.bar2_phys;
    gpu_enable_aperture_wc(&gpu_device);
    {
        uint32_t hotplug_ctl =
            gpu_test_read_reg(&gpu_device, GPU_TEST_REG_SHOTPLUG_CTL_DDI);

        if (hotplug_ctl == UINT32_MAX) {
            gpu_log("I915_GPU: Port B HPD monitor unavailable\r\n");
        } else {
            gpu_hotplug_ctl_saved_enable =
                hotplug_ctl & GPU_TEST_HPD_PORT_B_ENABLE;
            gpu_hotplug_ctl_saved_valid = 1;
            gpu_test_write_reg(&gpu_device,
                GPU_TEST_REG_SHOTPLUG_CTL_DDI,
                hotplug_ctl | GPU_TEST_HPD_PORT_B_ENABLE);
            hotplug_ctl = gpu_test_read_reg(&gpu_device,
                GPU_TEST_REG_SHOTPLUG_CTL_DDI);
            if ((hotplug_ctl & GPU_TEST_HPD_PORT_B_ENABLE) != 0U) {
                gpu_hotplug_register_available = 1;
                gpu_log("I915_GPU: Port B HPD detection enabled\r\n");
            } else {
                gpu_hotplug_restore_control();
                gpu_log("I915_GPU: Port B HPD enable did not latch\r\n");
            }
        }
    }
    gpu_device_ready = 1;
    if (gpu_hotplug_register_available) {
        gpu_hotplug_monitor_active = 1;
        if (gpu_hotplug_task_id <= 0) {
            T_CTSK ctsk = {0};
            T_RTSK rtsk;
            ID task_id;

            if (tk_ref_tsk(TSK_SELF, &rtsk) < E_OK) {
                gpu_hotplug_monitor_active = 0;
                gpu_device_ready = 0;
                gpu_hotplug_restore_control();
                gpu_disable_aperture_wc();
                gpu_log("I915_GPU: failed to query monitor task priority\r\n");
                return -3;
            }
            ctsk.tskatr = TA_HLNG | TA_RNG0;
            ctsk.task = (FP)gpu_hotplug_task;
            ctsk.itskpri = rtsk.tskpri;
            ctsk.stksz = 0x2000;
            task_id = tk_cre_tsk(&ctsk);
            if (task_id < E_OK || tk_sta_tsk(task_id, 0) < E_OK) {
                if (task_id >= E_OK) {
                    (void)tk_del_tsk(task_id);
                }
                gpu_hotplug_monitor_active = 0;
                gpu_device_ready = 0;
                gpu_hotplug_restore_control();
                gpu_disable_aperture_wc();
                gpu_log("I915_GPU: failed to start hotplug monitor task\r\n");
                return -4;
            }
            gpu_hotplug_task_id = task_id;
        }
    }
    return 0;
}

int i915_gpu_drv_init(void)
{
    int result;

    if (tk_get_tid() <= 0) {
        gpu_log("I915_GPU: ERROR: init requires task context\r\n");
        return I915_GPU_ERR_LOCK;
    }
    if (gpu_lock_id <= 0) {
        T_CMTX cmtx = {0};
        ID id;

        cmtx.mtxatr = TA_INHERIT;
        id = tk_cre_mtx(&cmtx);
        if (id < E_OK) {
            gpu_log("I915_GPU: driver mutex creation failed\r\n");
            return I915_GPU_ERR_LOCK;
        }
        gpu_lock_id = id;
    }
    result = gpu_lock();
    if (result != 0)
        return result;
    if (gpu_scanout_access_is_active(
            "I915_GPU: init refused during direct scanout access\r\n")) {
        result = I915_GPU_ERR_LIFECYCLE;
    } else {
        result = gpu_check_lifecycle(I915_GPU_LIFECYCLE_INIT);
    }
    if (result == 0 && gpu_device_generation == UINT64_MAX) {
        gpu_log("I915_GPU: ERROR: device generation exhausted\r\n");
        result = I915_GPU_ERR_LIFECYCLE;
    }
    if (result == 0) {
        result = gpu_init_locked();
        if (result == 0)
            gpu_device_generation++;
    }
    gpu_unlock();
    return result;
}

uint64_t i915_gpu_drv_get_generation(void)
{
    uint64_t generation;

    if (gpu_lock() != 0) {
        gpu_log("I915_GPU: ERROR: generation lock unavailable\r\n");
        return 0ULL;
    }
    generation = gpu_device_ready ? gpu_device_generation : 0ULL;
    gpu_unlock();
    return generation;
}

uint32_t *i915_gpu_drv_framebuffer(void)
{
    if (!gpu_device_ready) {
        return NULL;
    }
    return (uint32_t *)gpu_test_framebuffer;
}

static int gpu_address_ranges_overlap(uintptr_t first, size_t first_bytes,
                                      uintptr_t second, size_t second_bytes)
{
    if (first_bytes > UINTPTR_MAX - first ||
        second_bytes > UINTPTR_MAX - second) {
        return 1;
    }
    return first < second + second_bytes &&
           second < first + first_bytes;
}

static int gpu_scanout_access_is_active(const char *operation)
{
    if (gpu_scanout_access_owner == NULL) {
        return 0;
    }
    gpu_log(operation);
    return 1;
}

int i915_gpu_drv_scanout_access_begin(struct i915_gpu_scanout_access *access)
{
    uint32_t back, offset;
    uintptr_t aperture_start, aperture_window;
    int result;

    if (access == NULL) {
        gpu_log("I915_GPU: scanout access requires an output descriptor\r\n");
        return -1;
    }
    result = gpu_lock();
    if (result != 0) {
        return result;
    }
    if (gpu_scanout_access_owner != NULL || !gpu_device_ready ||
        !gpu_display_started || gpu_device.bar2_virt == NULL ||
        gpu_draw_width == 0U || gpu_draw_height == 0U ||
        gpu_draw_width > GPU_TEST_FB_WIDTH ||
        gpu_draw_height > GPU_TEST_FB_HEIGHT) {
        gpu_log("I915_GPU: hidden scanout access is unavailable\r\n");
        gpu_unlock();
        return -1;
    }
    if (gpu_front_buffer >= GPU_BUFFER_COUNT) {
        gpu_log("I915_GPU: front scanout index is invalid\r\n");
        gpu_unlock();
        return -1;
    }
    back = gpu_front_buffer ^ 1U;
    offset = gpu_surface_offsets[back];
    if (back >= GPU_BUFFER_COUNT ||
        offset > GPU_TEST_BAR2_BYTES ||
        GPU_TEST_FB_BYTES > GPU_TEST_BAR2_BYTES - offset ||
        offset < GPU_WC_WINDOW_OFFSET ||
        offset > GPU_WC_WINDOW_OFFSET + GPU_WC_WINDOW_SIZE ||
        GPU_TEST_FB_BYTES >
            GPU_WC_WINDOW_OFFSET + GPU_WC_WINDOW_SIZE - offset) {
        gpu_log("I915_GPU: hidden scanout aperture range is invalid\r\n");
        gpu_unlock();
        return -1;
    }
    aperture_window = (uintptr_t)gpu_device.bar2_virt;
    if (GPU_WC_WINDOW_OFFSET + GPU_WC_WINDOW_SIZE >
        UINTPTR_MAX - aperture_window) {
        gpu_log("I915_GPU: scanout aperture address overflows\r\n");
        gpu_unlock();
        return -1;
    }
    aperture_start = aperture_window + offset;
    aperture_window += GPU_WC_WINDOW_OFFSET;
    if (gpu_address_ranges_overlap((uintptr_t)access, sizeof(*access),
            aperture_window, GPU_WC_WINDOW_SIZE)) {
        gpu_log("I915_GPU: scanout access descriptor aliases aperture\r\n");
        gpu_unlock();
        return -1;
    }

    access->base = (volatile void *)aperture_start;
    access->generation = gpu_device_generation;
    access->mapped_bytes = GPU_TEST_FB_BYTES;
    access->width = gpu_draw_width;
    access->height = gpu_draw_height;
    access->pitch_bytes = GPU_TEST_FB_STRIDE_BYTES;
    access->surface = back;
    access->aperture_wc = (uint32_t)gpu_aperture_wc;
    gpu_scanout_access_owner = access;
    return 0;
}

int i915_gpu_drv_scanout_access_end(struct i915_gpu_scanout_access *access)
{
    struct gpu_rect full = {0U, 0U, GPU_TEST_FB_WIDTH, GPU_TEST_FB_HEIGHT};
    uint32_t back;
    int valid;

    if (access == NULL || gpu_scanout_access_owner != access) {
        gpu_log("I915_GPU: scanout access end token mismatch\r\n");
        return -1;
    }
    valid = gpu_front_buffer < GPU_BUFFER_COUNT &&
        gpu_device.bar2_virt != NULL;
    if (valid) {
        back = gpu_front_buffer ^ 1U;
        valid = access->generation == gpu_device_generation &&
            access->surface == back &&
            access->base == (volatile void *)(gpu_device.bar2_virt +
                                             gpu_surface_offsets[back]);
    } else {
        back = access->surface;
    }
    __asm__ volatile("mfence" : : : "memory");
    if (back < GPU_BUFFER_COUNT) {
        gpu_pending_clear(back);
        gpu_pending_mark(back, full.x0, full.y0, full.x1, full.y1);
        gpu_dirty_since_present = 1;
    } else {
        valid = 0;
    }
    gpu_scanout_access_owner = NULL;
    memset(access, 0, sizeof(*access));
    gpu_unlock();
    if (!valid) {
        gpu_log("I915_GPU: scanout access token state changed\r\n");
        return -1;
    }
    return 0;
}

static int gpu_flip(struct i915_gpu_present_timing *timing,
                    int copy_pending, int allow_scanout_access);

static int gpu_scanout_access_present_rect(
    struct i915_gpu_scanout_access *access,
    uint32_t x, uint32_t y, uint32_t width, uint32_t height)
{
    uint32_t x1, y1;
    uint32_t old_front, expected_back;
    int result;

    if (access == NULL || gpu_scanout_access_owner != access ||
        !gpu_display_started || gpu_front_buffer >= GPU_BUFFER_COUNT ||
        width == 0U || height == 0U || x >= GPU_TEST_FB_WIDTH ||
        y >= GPU_TEST_FB_HEIGHT || width > GPU_TEST_FB_WIDTH - x ||
        height > GPU_TEST_FB_HEIGHT - y) {
        gpu_log("I915_GPU: GPU-written scanout present token/state invalid\r\n");
        return -1;
    }
    x1 = x + width;
    y1 = y + height;
    old_front = gpu_front_buffer;
    expected_back = old_front ^ 1U;
    if (access->generation != gpu_device_generation ||
        access->surface != expected_back ||
        access->base != (volatile void *)(gpu_device.bar2_virt +
            gpu_surface_offsets[expected_back])) {
        gpu_log("I915_GPU: GPU-written scanout present surface changed\r\n");
        return -1;
    }

    {
        uint32_t word;

        for (word = 0U; word < GPU_DIRTY_TILE_WORDS; word++)
            gpu_pending[old_front][word] |= gpu_pending[expected_back][word];
        gpu_pending_clear(expected_back);
    }
    result = gpu_flip(NULL, 0, 1);
    if (gpu_front_buffer == expected_back) {
        gpu_pending_mark(old_front, x, y, x1, y1);
        gpu_dirty_since_present = 0;
        gpu_scanout_access_owner = NULL;
        memset(access, 0, sizeof(*access));
        gpu_unlock();
    }
    return result;
}

static int gpu_scanout_access_present_dirty(
    struct i915_gpu_scanout_access *access)
{
    uint32_t old_front, expected_back, word;
    int result;

    if (access == NULL || gpu_scanout_access_owner != access ||
        !gpu_display_started || gpu_front_buffer >= GPU_BUFFER_COUNT) {
        gpu_log("I915_GPU: GPU dirty present token/state invalid\r\n");
        return -1;
    }
    old_front = gpu_front_buffer;
    expected_back = old_front ^ 1U;
    if (access->generation != gpu_device_generation ||
        access->surface != expected_back ||
        access->base != (volatile void *)(gpu_device.bar2_virt +
            gpu_surface_offsets[expected_back])) {
        gpu_log("I915_GPU: GPU dirty present surface changed\r\n");
        return -1;
    }

    for (word = 0U; word < GPU_DIRTY_TILE_WORDS; word++)
        gpu_pending[old_front][word] |= gpu_pending[expected_back][word];
    gpu_pending_clear(expected_back);
    result = gpu_flip(NULL, 0, 1);
    if (gpu_front_buffer == expected_back) {
        gpu_dirty_since_present = 0;
        gpu_scanout_access_owner = NULL;
        memset(access, 0, sizeof(*access));
        gpu_unlock();
    }
    return result;
}

int i915_gpu_drv_scanout_access_present_rect(
    struct i915_gpu_scanout_access *access,
    uint32_t x, uint32_t y, uint32_t width, uint32_t height)
{
    if (x >= gpu_draw_width || y >= gpu_draw_height ||
        width == 0U || height == 0U ||
        width > gpu_draw_width - x || height > gpu_draw_height - y) {
        gpu_log("I915_GPU: GPU-written scanout rectangle is out of bounds\r\n");
        return -1;
    }
    return gpu_scanout_access_present_rect(access, x, y, width, height);
}

int i915_gpu_drv_scanout_access_present_dirty(
    struct i915_gpu_scanout_access *access)
{
    return gpu_scanout_access_present_dirty(access);
}

int i915_gpu_drv_scanout_access_present(
    struct i915_gpu_scanout_access *access)
{
    return gpu_scanout_access_present_rect(access, 0U, 0U,
        GPU_TEST_FB_WIDTH, GPU_TEST_FB_HEIGHT);
}

static int gpu_api_set_display_mode(enum i915_gpu_display_mode mode)
{
    const struct gpu_fixed_mode *selected;

    if (!gpu_device_ready) {
        return -1;
    }
    if (gpu_display_started) {
        return -2;
    }
    selected = gpu_find_fixed_mode(mode);
    if (selected == NULL) {
        return -3;
    }

    gpu_selected_mode = selected;
    gpu_edid_auto_mode = 0;
    gpu_draw_width = selected->info.width;
    gpu_draw_height = selected->info.height;
    gpu_reset_clip_internal();
    return 0;
}

static int gpu_api_set_display_mode_auto(void)
{
    if (!gpu_device_ready) {
        return -1;
    }
    if (gpu_display_started) {
        return -2;
    }
    gpu_edid_auto_mode = 1;
    return 0;
}

static void gpu_api_get_display_mode(struct i915_gpu_mode_info *mode)
{
    if (mode == NULL) {
        return;
    }
    *mode = gpu_selected_mode->info;
}

uint32_t i915_gpu_drv_get_supported_mode_count(void)
{
    return (uint32_t)(sizeof(gpu_fixed_modes) / sizeof(gpu_fixed_modes[0]));
}

int i915_gpu_drv_get_supported_mode(uint32_t index,
                                    struct i915_gpu_mode_info *mode)
{
    if (mode == NULL || index >= i915_gpu_drv_get_supported_mode_count()) {
        return -1;
    }
    *mode = gpu_fixed_modes[index].info;
    return 0;
}

static int gpu_api_modeset(enum i915_gpu_display_mode mode)
{
    const struct gpu_fixed_mode *selected;
    const struct gpu_fixed_mode *previous;
    uint32_t previous_draw_width;
    uint32_t previous_draw_height;
    int result;

    if (!gpu_device_ready || !gpu_display_started) {
        return -1;
    }
    selected = gpu_find_fixed_mode(mode);
    if (selected == NULL) {
        return -2;
    }
    if (selected == gpu_selected_mode) {
        gpu_edid_auto_mode = 0;
        return 0;
    }

    previous = gpu_selected_mode;
    previous_draw_width = gpu_draw_width;
    previous_draw_height = gpu_draw_height;
    gpu_log("I915_GPU: switching active fixed HDMI mode\r\n");
    result = gpu_runtime_modeset(&gpu_device, selected,
        selected->info.width, selected->info.height);
    if (result != 0) {
        gpu_log("I915_GPU: mode switch failed; restoring previous mode\r\n");
        if (gpu_runtime_modeset(&gpu_device, previous,
                previous_draw_width, previous_draw_height) != 0) {
            gpu_log("I915_GPU: previous mode restore also failed\r\n");
            return -4;
        }
        return -3;
    }

    gpu_selected_mode = selected;
    gpu_edid_auto_mode = 0;
    gpu_draw_width = selected->info.width;
    gpu_draw_height = selected->info.height;
    gpu_reset_clip_internal();
    gpu_log("I915_GPU: active fixed HDMI mode switch complete\r\n");
    return 0;
}

static int gpu_api_set_draw_area(uint32_t width, uint32_t height)
{
    uint32_t expected_size;

    if (!gpu_device_ready || width == 0U || height == 0U ||
        width > gpu_selected_mode->info.width ||
        height > gpu_selected_mode->info.height) {
        return -1;
    }

    if (!gpu_display_started) {
        gpu_draw_width = width;
        gpu_draw_height = height;
        gpu_reset_clip_internal();
        return 0;
    }

    expected_size = gpu_plane_size_value(width, height);
    gpu_test_write_reg(&gpu_device, GPU_TEST_REG_PLANE_SIZE_A, expected_size);
    gpu_test_write_reg(&gpu_device, GPU_TEST_REG_PLANE_POS_A, 0U);
    gpu_test_write_reg(&gpu_device, GPU_TEST_REG_PLANE_SURF_A,
        gpu_front_offset());
    if (gpu_wait_frame_advance(&gpu_device, GPU_FLIP_TIMEOUT_MS) != 0 ||
        gpu_wait_reg(&gpu_device, GPU_TEST_REG_PLANE_SIZE_A,
            UINT32_MAX, expected_size, GPU_FLIP_TIMEOUT_MS) != 0) {
        return -2;
    }
    if (gpu_wait_reg(&gpu_device, GPU_TEST_REG_PLANE_SURFLIVE_A,
            UINT32_MAX, gpu_front_offset(), GPU_FLIP_TIMEOUT_MS) != 0) {
        return -3;
    }
    if (gpu_has_fault(&gpu_device)) {
        return -4;
    }
    gpu_draw_width = width;
    gpu_draw_height = height;
    gpu_reset_clip_internal();
    /* Newly exposed pixels must reach both surfaces on the next present. */
    gpu_mark_dirty(0U, 0U, width, height);
    return 0;
}

static void gpu_api_get_draw_area(struct i915_gpu_draw_area *area)
{
    if (area == NULL) {
        return;
    }

    area->width = gpu_draw_width;
    area->height = gpu_draw_height;
    area->stride = I915_GPU_STRIDE;
}

static int gpu_api_get_dirty_rect(struct i915_gpu_dirty_rect *rect)
{
    struct i915_gpu_dirty_rect current;
    uint32_t back, count, index;
    uint32_t x0 = I915_GPU_WIDTH, y0 = I915_GPU_HEIGHT;
    uint32_t x1 = 0U, y1 = 0U;

    if (rect == NULL || !gpu_device_ready ||
        gpu_front_buffer >= GPU_BUFFER_COUNT) {
        return -1;
    }
    back = gpu_front_buffer ^ 1U;
    count = gpu_dirty_since_present ? gpu_pending_rect_count(back) : 0U;
    if (count == 0U) {
        rect->x = 0U;
        rect->y = 0U;
        rect->width = 0U;
        rect->height = 0U;
        return 0;
    }
    for (index = 0U; index < count; index++) {
        if (gpu_pending_get_rect(back, index, &current) != 0)
            return -1;
        if (current.x < x0)
            x0 = current.x;
        if (current.y < y0)
            y0 = current.y;
        if (current.x + current.width > x1)
            x1 = current.x + current.width;
        if (current.y + current.height > y1)
            y1 = current.y + current.height;
    }
    rect->x = x0;
    rect->y = y0;
    rect->width = x1 - x0;
    rect->height = y1 - y0;
    return 0;
}

static int gpu_api_get_dirty_rect_count(uint32_t *count)
{
    if (count == NULL || !gpu_device_ready ||
        gpu_front_buffer >= GPU_BUFFER_COUNT)
        return -1;
    *count = gpu_dirty_since_present ?
        gpu_pending_rect_count(gpu_front_buffer ^ 1U) : 0U;
    return 0;
}

static int gpu_api_get_dirty_rect_at(uint32_t index,
                                     struct i915_gpu_dirty_rect *rect)
{
    uint32_t back;

    if (rect == NULL || !gpu_device_ready ||
        gpu_front_buffer >= GPU_BUFFER_COUNT || !gpu_dirty_since_present)
        return -1;
    back = gpu_front_buffer ^ 1U;
    return gpu_pending_get_rect(back, index, rect);
}

static void gpu_reset_clip_internal(void)
{
    gpu_clip.x = 0U;
    gpu_clip.y = 0U;
    gpu_clip.width = gpu_draw_width;
    gpu_clip.height = gpu_draw_height;
}

static void gpu_api_clear(uint32_t xrgb8888)
{
    uint32_t *framebuffer = i915_gpu_drv_framebuffer();
    uint32_t row;

    if (framebuffer == NULL || gpu_clip.width == 0U ||
        gpu_clip.height == 0U) {
        return;
    }
    for (row = 0U; row < gpu_clip.height; row++) {
        uint32_t column;
        uint32_t *destination = framebuffer +
            (gpu_clip.y + row) * I915_GPU_WIDTH + gpu_clip.x;

        for (column = 0U; column < gpu_clip.width; column++) {
            destination[column] = xrgb8888;
        }
    }
    gpu_mark_dirty(gpu_clip.x, gpu_clip.y,
        gpu_clip.width, gpu_clip.height);
}

static int gpu_api_put_pixel(uint32_t x, uint32_t y, uint32_t xrgb8888)
{
    uint32_t *framebuffer = i915_gpu_drv_framebuffer();

    if (framebuffer == NULL || x >= gpu_draw_width || y >= gpu_draw_height) {
        return -1;
    }
    if (x < gpu_clip.x || y < gpu_clip.y ||
        x - gpu_clip.x >= gpu_clip.width ||
        y - gpu_clip.y >= gpu_clip.height) {
        return 0;
    }
    framebuffer[y * I915_GPU_WIDTH + x] = xrgb8888;
    gpu_mark_dirty(x, y, 1U, 1U);
    return 0;
}

static int gpu_api_fill_rect(uint32_t x, uint32_t y, uint32_t width,
                           uint32_t height, uint32_t xrgb8888)
{
    uint32_t *framebuffer = i915_gpu_drv_framebuffer();
    uint32_t clipped_x;
    uint32_t clipped_y;
    uint32_t clipped_width;
    uint32_t clipped_height;
    uint32_t end_x;
    uint32_t end_y;
    uint32_t row;

    if (framebuffer == NULL || width == 0U || height == 0U) {
        return -1;
    }
    if (x >= gpu_draw_width || y >= gpu_draw_height ||
        gpu_clip.width == 0U || gpu_clip.height == 0U) {
        return 0;
    }
    end_x = width > gpu_draw_width - x ? gpu_draw_width : x + width;
    end_y = height > gpu_draw_height - y ? gpu_draw_height : y + height;
    clipped_x = x < gpu_clip.x ? gpu_clip.x : x;
    clipped_y = y < gpu_clip.y ? gpu_clip.y : y;
    if (clipped_x >= end_x || clipped_y >= end_y) {
        return 0;
    }
    if (end_x > gpu_clip.x + gpu_clip.width) {
        end_x = gpu_clip.x + gpu_clip.width;
    }
    if (end_y > gpu_clip.y + gpu_clip.height) {
        end_y = gpu_clip.y + gpu_clip.height;
    }
    clipped_width = end_x - clipped_x;
    clipped_height = end_y - clipped_y;

    for (row = 0U; row < clipped_height; row++) {
        uint32_t column;
        uint32_t *destination =
            framebuffer + (clipped_y + row) * I915_GPU_WIDTH + clipped_x;

        for (column = 0U; column < clipped_width; column++) {
            destination[column] = xrgb8888;
        }
    }
    gpu_mark_dirty(clipped_x, clipped_y, clipped_width, clipped_height);
    return 0;
}

static int gpu_api_blend_gray8(const uint8_t *coverage, uint32_t width,
                             uint32_t height, uint32_t source_stride,
                             int32_t x, int32_t y, uint32_t xrgb8888)
{
    uint32_t *framebuffer = i915_gpu_drv_framebuffer();
    uint32_t source_x = 0U;
    uint32_t source_y = 0U;
    uint32_t destination_x;
    uint32_t destination_y;
    uint32_t clipped_width;
    uint32_t clipped_height;
    uint32_t row;
    uint32_t last_source_row;
    uint32_t last_source_column;

    if (framebuffer == NULL || coverage == NULL || width == 0U ||
        height == 0U || source_stride < width) {
        return -1;
    }

    if (x < 0) {
        source_x = 0U - (uint32_t)x;
        if (source_x >= width) {
            return 0;
        }
        destination_x = 0U;
    } else {
        destination_x = (uint32_t)x;
        if (destination_x >= gpu_draw_width) {
            return 0;
        }
    }

    if (y < 0) {
        source_y = 0U - (uint32_t)y;
        if (source_y >= height) {
            return 0;
        }
        destination_y = 0U;
    } else {
        destination_y = (uint32_t)y;
        if (destination_y >= gpu_draw_height) {
            return 0;
        }
    }

    clipped_width = width - source_x;
    if (clipped_width > gpu_draw_width - destination_x) {
        clipped_width = gpu_draw_width - destination_x;
    }
    clipped_height = height - source_y;
    if (clipped_height > gpu_draw_height - destination_y) {
        clipped_height = gpu_draw_height - destination_y;
    }
    if (destination_x < gpu_clip.x) {
        uint32_t clipped = gpu_clip.x - destination_x;

        if (clipped >= clipped_width) {
            return 0;
        }
        source_x += clipped;
        destination_x += clipped;
        clipped_width -= clipped;
    }
    if (destination_y < gpu_clip.y) {
        uint32_t clipped = gpu_clip.y - destination_y;

        if (clipped >= clipped_height) {
            return 0;
        }
        source_y += clipped;
        destination_y += clipped;
        clipped_height -= clipped;
    }
    if (destination_x >= gpu_clip.x + gpu_clip.width ||
        destination_y >= gpu_clip.y + gpu_clip.height) {
        return 0;
    }
    if (clipped_width > gpu_clip.x + gpu_clip.width - destination_x) {
        clipped_width = gpu_clip.x + gpu_clip.width - destination_x;
    }
    if (clipped_height > gpu_clip.y + gpu_clip.height - destination_y) {
        clipped_height = gpu_clip.y + gpu_clip.height - destination_y;
    }

    last_source_row = source_y + clipped_height - 1U;
    last_source_column = source_x + clipped_width - 1U;
    if (last_source_row != 0U &&
        source_stride > (UINT32_MAX - last_source_column) / last_source_row) {
        return -1;
    }

    for (row = 0U; row < clipped_height; row++) {
        const uint8_t *source_row =
            coverage + (source_y + row) * source_stride + source_x;
        uint32_t *destination_row =
            framebuffer + (destination_y + row) * I915_GPU_WIDTH +
            destination_x;
        uint32_t column;

        for (column = 0U; column < clipped_width; column++) {
            uint32_t alpha = source_row[column];

            if (alpha == 255U) {
                destination_row[column] = 0xff000000U |
                    (xrgb8888 & 0x00ffffffU);
            } else if (alpha != 0U) {
                uint32_t inverse_alpha = 255U - alpha;
                uint32_t background = destination_row[column];
                uint32_t red =
                    (((background >> 16) & 0xffU) * inverse_alpha +
                     ((xrgb8888 >> 16) & 0xffU) * alpha + 127U) / 255U;
                uint32_t green =
                    (((background >> 8) & 0xffU) * inverse_alpha +
                     ((xrgb8888 >> 8) & 0xffU) * alpha + 127U) / 255U;
                uint32_t blue =
                    ((background & 0xffU) * inverse_alpha +
                     (xrgb8888 & 0xffU) * alpha + 127U) / 255U;

                destination_row[column] =
                    0xff000000U | (red << 16) | (green << 8) | blue;
            }
        }
    }
    gpu_mark_dirty(destination_x, destination_y,
        clipped_width, clipped_height);
    return 0;
}

static int gpu_api_set_clip_rect(uint32_t x, uint32_t y,
                                uint32_t width, uint32_t height)
{
    if (width == 0U || height == 0U || x >= gpu_draw_width ||
        y >= gpu_draw_height) {
        return -1;
    }
    if (width > gpu_draw_width - x) {
        width = gpu_draw_width - x;
    }
    if (height > gpu_draw_height - y) {
        height = gpu_draw_height - y;
    }
    gpu_clip.x = x;
    gpu_clip.y = y;
    gpu_clip.width = width;
    gpu_clip.height = height;
    return 0;
}

static int gpu_api_get_clip_rect(struct i915_gpu_clip_rect *clip)
{
    if (clip == NULL || !gpu_device_ready)
        return -1;
    *clip = gpu_clip;
    return 0;
}

static void gpu_api_reset_clip_rect(void)
{
    gpu_reset_clip_internal();
}

static uint32_t gpu_line_outcode(int64_t x, int64_t y,
                                int64_t left, int64_t top,
                                int64_t right, int64_t bottom)
{
    uint32_t code = 0U;

    if (x < left) {
        code |= 1U;
    } else if (x > right) {
        code |= 2U;
    }
    if (y < top) {
        code |= 4U;
    } else if (y > bottom) {
        code |= 8U;
    }
    return code;
}

static int64_t gpu_mul_div(int64_t value, int64_t numerator,
                           int64_t denominator)
{
    uint64_t left = value < 0 ? (uint64_t)-value : (uint64_t)value;
    uint64_t right = numerator < 0 ?
        (uint64_t)-numerator : (uint64_t)numerator;
    uint64_t divisor = denominator < 0 ?
        (uint64_t)-denominator : (uint64_t)denominator;
    uint64_t quotient = (left * right) / divisor;
    int negative = (value < 0) ^ (numerator < 0) ^ (denominator < 0);

    return negative ? -(int64_t)quotient : (int64_t)quotient;
}

static int gpu_clip_line(int64_t *x0, int64_t *y0,
                         int64_t *x1, int64_t *y1)
{
    int64_t left = gpu_clip.x;
    int64_t top = gpu_clip.y;
    int64_t right = left + gpu_clip.width - 1;
    int64_t bottom = top + gpu_clip.height - 1;
    uint32_t iteration;

    for (iteration = 0U; iteration < 16U; iteration++) {
        uint32_t code0 = gpu_line_outcode(*x0, *y0, left, top, right, bottom);
        uint32_t code1 = gpu_line_outcode(*x1, *y1, left, top, right, bottom);
        uint32_t outside;
        int64_t x;
        int64_t y;

        if ((code0 | code1) == 0U) {
            return 1;
        }
        if ((code0 & code1) != 0U) {
            return 0;
        }
        outside = code0 != 0U ? code0 : code1;
        if ((outside & 8U) != 0U) {
            if (*y1 == *y0) {
                return 0;
            }
            x = *x0 + gpu_mul_div(*x1 - *x0, bottom - *y0, *y1 - *y0);
            y = bottom;
        } else if ((outside & 4U) != 0U) {
            if (*y1 == *y0) {
                return 0;
            }
            x = *x0 + gpu_mul_div(*x1 - *x0, top - *y0, *y1 - *y0);
            y = top;
        } else if ((outside & 2U) != 0U) {
            if (*x1 == *x0) {
                return 0;
            }
            y = *y0 + gpu_mul_div(*y1 - *y0, right - *x0, *x1 - *x0);
            x = right;
        } else {
            if (*x1 == *x0) {
                return 0;
            }
            y = *y0 + gpu_mul_div(*y1 - *y0, left - *x0, *x1 - *x0);
            x = left;
        }
        if (outside == code0) {
            *x0 = x;
            *y0 = y;
        } else {
            *x1 = x;
            *y1 = y;
        }
    }
    return 0;
}

static int gpu_api_draw_line(int32_t x0, int32_t y0,
                             int32_t x1, int32_t y1, uint32_t color)
{
    int64_t x_start = x0;
    int64_t y_start = y0;
    int64_t x_end = x1;
    int64_t y_end = y1;
    int64_t dx;
    int64_t dy;
    int64_t sx;
    int64_t sy;
    int64_t error;
    int result;

    if (gpu_clip.width == 0U || gpu_clip.height == 0U) {
        return 0;
    }
    if (!gpu_clip_line(&x_start, &y_start, &x_end, &y_end)) {
        return 0;
    }
    dx = x_end >= x_start ? x_end - x_start : x_start - x_end;
    dy = y_end >= y_start ? y_end - y_start : y_start - y_end;
    sx = x_start < x_end ? 1 : -1;
    sy = y_start < y_end ? 1 : -1;
    error = dx - dy;
    for (;;) {
        result = gpu_api_put_pixel((uint32_t)x_start, (uint32_t)y_start,
                                   color);
        if (result != 0 || (x_start == x_end && y_start == y_end)) {
            return result;
        }
        {
            int64_t twice_error = error * 2;

            if (twice_error > -dy) {
                error -= dy;
                x_start += sx;
            }
            if (twice_error < dx) {
                error += dx;
                y_start += sy;
            }
        }
    }
}

static int gpu_api_draw_rect(int32_t x, int32_t y,
                             uint32_t width, uint32_t height, uint32_t color)
{
    int64_t right;
    int64_t bottom;
    int result;

    if (width == 0U || height == 0U) {
        return -1;
    }
    right = (int64_t)x + width - 1;
    bottom = (int64_t)y + height - 1;
    if (right > INT32_MAX || bottom > INT32_MAX) {
        return -1;
    }
    result = gpu_api_draw_line(x, y, (int32_t)right, y, color);
    if (result == 0 && height > 1U) {
        result = gpu_api_draw_line(x, (int32_t)bottom,
                                   (int32_t)right, (int32_t)bottom, color);
    }
    if (result == 0 && height > 2U) {
        result = gpu_api_draw_line(x, y + 1, x, (int32_t)bottom - 1, color);
        if (result == 0 && width > 1U) {
            result = gpu_api_draw_line((int32_t)right, y + 1,
                (int32_t)right, (int32_t)bottom - 1, color);
        }
    } else if (result == 0 && width > 1U && height == 1U) {
        result = gpu_api_draw_line(x, y, (int32_t)right, y, color);
    }
    return result;
}

static int gpu_api_plot_i64(int64_t x, int64_t y, uint32_t color)
{
    if (x < 0 || y < 0 || x > INT32_MAX || y > INT32_MAX) {
        return 0;
    }
    if ((uint64_t)x < gpu_clip.x || (uint64_t)y < gpu_clip.y ||
        (uint64_t)x - gpu_clip.x >= gpu_clip.width ||
        (uint64_t)y - gpu_clip.y >= gpu_clip.height) {
        return 0;
    }
    return gpu_api_put_pixel((uint32_t)x, (uint32_t)y, color);
}

static int gpu_api_draw_circle(int32_t center_x, int32_t center_y,
                               uint32_t radius, uint32_t color)
{
    int64_t x = radius;
    int64_t y = 0;
    int64_t error = 1 - (int64_t)radius;
    int64_t left = (int64_t)center_x - radius;
    int64_t right = (int64_t)center_x + radius;
    int64_t top = (int64_t)center_y - radius;
    int64_t bottom = (int64_t)center_y + radius;

    if (radius > 4096U) {
        return -1;
    }
    if (right < gpu_clip.x || left >= (int64_t)gpu_clip.x + gpu_clip.width ||
        bottom < gpu_clip.y ||
        top >= (int64_t)gpu_clip.y + gpu_clip.height) {
        return 0;
    }
    if (gpu_clip.width == 0U || gpu_clip.height == 0U) {
        return 0;
    }
    while (x >= y) {
        int64_t px[8];
        int64_t py[8];
        uint32_t i;

        px[0] = (int64_t)center_x + x;
        py[0] = (int64_t)center_y + y;
        px[1] = (int64_t)center_x + y;
        py[1] = (int64_t)center_y + x;
        px[2] = (int64_t)center_x - y;
        py[2] = (int64_t)center_y + x;
        px[3] = (int64_t)center_x - x;
        py[3] = (int64_t)center_y + y;
        px[4] = (int64_t)center_x - x;
        py[4] = (int64_t)center_y - y;
        px[5] = (int64_t)center_x - y;
        py[5] = (int64_t)center_y - x;
        px[6] = (int64_t)center_x + y;
        py[6] = (int64_t)center_y - x;
        px[7] = (int64_t)center_x + x;
        py[7] = (int64_t)center_y - y;
        for (i = 0U; i < 8U; i++) {
            if (gpu_api_plot_i64(px[i], py[i], color) != 0) {
                return -1;
            }
        }
        y++;
        if (error < 0) {
            error += 2 * y + 1;
        } else {
            x--;
            error += 2 * (y - x) + 1;
        }
    }
    return 0;
}

static uint32_t gpu_pixel_bytes(enum i915_gpu_pixel_format format)
{
    switch (format) {
    case I915_GPU_PIXEL_RGB565:
        return 2U;
    case I915_GPU_PIXEL_RGB888:
        return 3U;
    case I915_GPU_PIXEL_XRGB8888:
    case I915_GPU_PIXEL_ARGB8888:
        return 4U;
    default:
        return 0U;
    }
}

static uint32_t gpu_read_packed_pixel(const uint8_t *source,
                                      enum i915_gpu_pixel_format format)
{
    if (format == I915_GPU_PIXEL_RGB565) {
        uint32_t value = (uint32_t)source[0] |
            ((uint32_t)source[1] << 8);
        uint32_t red = (value >> 11) & 0x1fU;
        uint32_t green = (value >> 5) & 0x3fU;
        uint32_t blue = value & 0x1fU;

        red = (red << 3) | (red >> 2);
        green = (green << 2) | (green >> 4);
        blue = (blue << 3) | (blue >> 2);
        return 0xff000000U | (red << 16) | (green << 8) | blue;
    }
    if (format == I915_GPU_PIXEL_RGB888) {
        return 0xff000000U | ((uint32_t)source[0] << 16) |
            ((uint32_t)source[1] << 8) | source[2];
    }
    if (format == I915_GPU_PIXEL_XRGB8888) {
        return 0xff000000U | (uint32_t)source[0] |
            ((uint32_t)source[1] << 8) | ((uint32_t)source[2] << 16);
    }
    return (uint32_t)source[0] | ((uint32_t)source[1] << 8) |
        ((uint32_t)source[2] << 16) | ((uint32_t)source[3] << 24);
}

static int gpu_api_blit(const void *source_data, uint32_t source_bytes,
                        uint32_t source_stride, uint32_t width,
                        uint32_t height, enum i915_gpu_pixel_format format,
                        int32_t x, int32_t y)
{
    const uint8_t *source = (const uint8_t *)source_data;
    uint32_t *framebuffer = i915_gpu_drv_framebuffer();
    uint32_t bytes_per_pixel = gpu_pixel_bytes(format);
    uint32_t row_bytes;
    uint32_t source_x = 0U;
    uint32_t source_y = 0U;
    uint32_t destination_x;
    uint32_t destination_y;
    uint32_t copy_width;
    uint32_t copy_height;
    uint32_t row;
    uint64_t required_bytes;

    if (framebuffer == NULL || source == NULL || width == 0U ||
        height == 0U || bytes_per_pixel == 0U ||
        width > UINT32_MAX / bytes_per_pixel) {
        return -1;
    }
    row_bytes = width * bytes_per_pixel;
    if (source_stride < row_bytes) {
        return -1;
    }
    required_bytes = (uint64_t)(height - 1U) * source_stride + row_bytes;
    if (required_bytes > source_bytes) {
        return -1;
    }
    if (x < 0) {
        source_x = (uint32_t)(-(int64_t)x);
        if (source_x >= width) {
            return 0;
        }
        destination_x = 0U;
    } else {
        destination_x = (uint32_t)x;
    }
    if (y < 0) {
        source_y = (uint32_t)(-(int64_t)y);
        if (source_y >= height) {
            return 0;
        }
        destination_y = 0U;
    } else {
        destination_y = (uint32_t)y;
    }
    if (destination_x >= gpu_draw_width || destination_y >= gpu_draw_height ||
        gpu_clip.width == 0U || gpu_clip.height == 0U) {
        return 0;
    }
    copy_width = width - source_x;
    copy_height = height - source_y;
    if (copy_width > gpu_draw_width - destination_x) {
        copy_width = gpu_draw_width - destination_x;
    }
    if (copy_height > gpu_draw_height - destination_y) {
        copy_height = gpu_draw_height - destination_y;
    }
    if (destination_x < gpu_clip.x) {
        uint32_t offset = gpu_clip.x - destination_x;

        if (offset >= copy_width) {
            return 0;
        }
        source_x += offset;
        destination_x += offset;
        copy_width -= offset;
    }
    if (destination_y < gpu_clip.y) {
        uint32_t offset = gpu_clip.y - destination_y;

        if (offset >= copy_height) {
            return 0;
        }
        source_y += offset;
        destination_y += offset;
        copy_height -= offset;
    }
    if (destination_x >= gpu_clip.x + gpu_clip.width ||
        destination_y >= gpu_clip.y + gpu_clip.height) {
        return 0;
    }
    if (copy_width > gpu_clip.x + gpu_clip.width - destination_x) {
        copy_width = gpu_clip.x + gpu_clip.width - destination_x;
    }
    if (copy_height > gpu_clip.y + gpu_clip.height - destination_y) {
        copy_height = gpu_clip.y + gpu_clip.height - destination_y;
    }

    for (row = 0U; row < copy_height; row++) {
        const uint8_t *source_row =
            source + (source_y + row) * source_stride +
            source_x * bytes_per_pixel;
        uint32_t *destination_row =
            framebuffer + (destination_y + row) * I915_GPU_WIDTH +
            destination_x;
        uint32_t column;

        for (column = 0U; column < copy_width; column++) {
            uint32_t pixel = gpu_read_packed_pixel(
                source_row + column * bytes_per_pixel, format);

            if (format == I915_GPU_PIXEL_ARGB8888 &&
                (pixel >> 24) != 255U) {
                uint32_t alpha = pixel >> 24;
                uint32_t inverse = 255U - alpha;
                uint32_t background = destination_row[column];
                uint32_t red =
                    (((background >> 16) & 0xffU) * inverse +
                     ((pixel >> 16) & 0xffU) * alpha + 127U) / 255U;
                uint32_t green =
                    (((background >> 8) & 0xffU) * inverse +
                     ((pixel >> 8) & 0xffU) * alpha + 127U) / 255U;
                uint32_t blue =
                    ((background & 0xffU) * inverse +
                     (pixel & 0xffU) * alpha + 127U) / 255U;

                pixel = 0xff000000U | (red << 16) | (green << 8) | blue;
            } else if (format == I915_GPU_PIXEL_ARGB8888) {
                pixel |= 0xff000000U;
            }
            destination_row[column] = pixel;
        }
    }
    gpu_mark_dirty(destination_x, destination_y, copy_width, copy_height);
    return 0;
}

static int gpu_api_draw_text(const struct i915_gpu_glyph *glyphs,
                             uint32_t glyph_count, int32_t x,
                             int32_t baseline_y, uint32_t color)
{
    int64_t pen_x = x;
    uint32_t index;

    if ((glyph_count != 0U && glyphs == NULL) || glyph_count > 4096U) {
        return -1;
    }
    for (index = 0U; index < glyph_count; index++) {
        const struct i915_gpu_glyph *glyph = &glyphs[index];
        uint64_t needed;
        int64_t glyph_x = pen_x + glyph->bearing_x;
        int64_t glyph_y = (int64_t)baseline_y - glyph->bearing_y;

        if (glyph->width != 0U && glyph->height != 0U) {
            if (glyph->coverage == NULL || glyph->stride < glyph->width) {
                return -1;
            }
            needed = (uint64_t)(glyph->height - 1U) * glyph->stride +
                glyph->width;
            if (needed > glyph->coverage_bytes ||
                glyph_x < INT32_MIN || glyph_x > INT32_MAX ||
                glyph_y < INT32_MIN || glyph_y > INT32_MAX) {
                return -1;
            }
            if (gpu_api_blend_gray8(glyph->coverage, glyph->width,
                    glyph->height, glyph->stride, (int32_t)glyph_x,
                    (int32_t)glyph_y, color) != 0) {
                return -1;
            }
        }
        pen_x += glyph->advance_x;
        if (pen_x < INT32_MIN || pen_x > INT32_MAX) {
            return -1;
        }
    }
    return 0;
}

/*
 * Turns the display off in the reverse order of gpu_start_display():
 * plane, transcoder, transcoder DDI function, DDI port B buffer, and
 * transcoder clock select. The DPLL and power wells are left as they
 * are (their captured bring-up values are replayed on the next start,
 * and the Service VM's i915 reinitialises them after FLR anyway). The
 * framebuffer and both scanout surfaces keep their contents, so
 * i915_gpu_drv_start() can bring the same image back.
 */
static int gpu_stop_display(const struct gpu_test_device *dev)
{
    int result = 0;

    if (gpu_scanout_access_is_active(
            "I915_GPU: cannot stop display during direct scanout access\r\n")) {
        return -5;
    }
    if (!gpu_device_ready) {
        return -1;
    }
    if (!gpu_display_started) {
        return 0;
    }

    gpu_log("I915_GPU: stopping display pipeline\r\n");
    gpu_test_write_reg(dev, GPU_TEST_REG_PLANE_CTL_A, 0U);
    gpu_test_write_reg(dev, GPU_TEST_REG_PLANE_SURF_A, gpu_front_offset());
    if (gpu_wait_frame_advance(dev, GPU_FLIP_TIMEOUT_MS) != 0 ||
        gpu_wait_reg(dev, GPU_TEST_REG_PLANE_CTL_A,
            GPU_TEST_PLANE_ENABLE, 0U,
            GPU_TEST_TRANSCODER_TIMEOUT_MS) != 0) {
        gpu_log("I915_GPU: plane did not disable\r\n");
        result = -2;
    }

    gpu_test_write_reg(dev, GPU_TEST_REG_TRANSCONF_A,
        GPU_TEST_VAL_TRANSCONF_TEARDOWN);
    if (gpu_wait_reg(dev, GPU_TEST_REG_TRANSCONF_A,
            GPU_TEST_TRANS_STATE_ENABLE, 0U,
            GPU_TEST_TRANSCODER_TIMEOUT_MS) != 0) {
        gpu_log("I915_GPU: transcoder did not disable\r\n");
        result = -3;
    }
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_DDI_FUNC_CTL_A, 0x00030000U);
    gpu_test_write_reg(dev, GPU_TEST_REG_DDI_BUF_CTL_B, 0U);
    if (gpu_wait_reg(dev, GPU_TEST_REG_DDI_BUF_CTL_B,
            GPU_TEST_DDI_BUF_IDLE, GPU_TEST_DDI_BUF_IDLE,
            GPU_TEST_DDI_TIMEOUT_MS) != 0) {
        gpu_log("I915_GPU: DDI B buffer did not report idle\r\n");
        result = -3;
    }
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANS_CLK_SEL_A, 0U);
    gpu_test_write_reg(dev, GPU_TEST_REG_TRANSCONF_A,
        GPU_TEST_VAL_TRANSCONF_DISABLE);

    if (gpu_has_fault(dev)) {
        result = -4;
    }
    if (result == 0) {
        gpu_display_started = 0;
        gpu_dirty_since_present = 0;
    }
    gpu_log("I915_GPU: display pipeline stopped\r\n");
    return result;
}

static int gpu_api_start(void)
{
    uint32_t expected_plane_size;

    if (!gpu_device_ready) {
        return -1;
    }
    if (!gpu_display_started) {
        if (gpu_start_display(&gpu_device) != 0) {
            if (gpu_display_started &&
                gpu_stop_display(&gpu_device) != 0) {
                gpu_log("I915_GPU: display cleanup after start failure "
                        "failed\r\n");
            }
            gpu_log("I915_GPU: display hardware readiness timeout\r\n");
            return -5;
        }
        if (gpu_test_read_reg(&gpu_device,
                GPU_TEST_REG_PLANE_SURFLIVE_A) != gpu_front_offset()) {
            gpu_log("I915_GPU: plane surface did not become live\r\n");
            if (gpu_stop_display(&gpu_device) != 0) {
                gpu_log("I915_GPU: display cleanup after surface failure "
                        "failed\r\n");
            }
            return -2;
        }
        if (gpu_has_fault(&gpu_device)) {
            gpu_log("I915_GPU: GPU fault detected while starting display\r\n");
            if (gpu_stop_display(&gpu_device) != 0) {
                gpu_log("I915_GPU: display cleanup after GPU fault failed\r\n");
            }
            return -3;
        }
        expected_plane_size =
            gpu_plane_size_value(gpu_draw_width, gpu_draw_height);
        if (gpu_validate_active_mode(&gpu_device, gpu_selected_mode,
                gpu_draw_width, gpu_draw_height) != 0 ||
            gpu_test_read_reg(&gpu_device, GPU_TEST_REG_PLANE_SIZE_A) !=
                expected_plane_size) {
            gpu_log("I915_GPU: selected display mode readback mismatch\r\n");
            if (gpu_stop_display(&gpu_device) != 0) {
                gpu_log("I915_GPU: display cleanup after mode validation "
                        "failed\r\n");
            }
            return -4;
        }
        gpu_display_started = 1;
        gpu_dirty_since_present = 0;
    }
    return 0;
}

/*
 * Copies the back surface's pending region, flips PLANE_SURF to it, and
 * waits until the hardware latches the flip at the start of vblank
 * (PLANE_SURFLIVE shows the new surface). The previously displayed
 * surface then becomes the back buffer, so the CPU never writes to the
 * surface being scanned out.
 */
static uint64_t gpu_present_timestamp(void)
{
    uint32_t lo, hi;
    __asm__ volatile("mfence\n\tlfence\n\trdtsc\n\tlfence"
                     : "=a"(lo), "=d"(hi) : : "memory");
    return ((uint64_t)hi << 32) | lo;
}

static int gpu_flip(struct i915_gpu_present_timing *timing,
                    int copy_pending, int allow_scanout_access)
{
    uint32_t back, back_offset;
    uint32_t waited_ms;
    uint64_t start = 0U, copied = 0U, finished;

    if (!allow_scanout_access && gpu_scanout_access_is_active(
            "I915_GPU: cannot present during direct scanout access\r\n")) {
        return -5;
    }
    if (gpu_front_buffer >= GPU_BUFFER_COUNT) {
        gpu_log("I915_GPU: front scanout index is invalid\r\n");
        return -1;
    }
    back = gpu_front_buffer ^ 1U;
    back_offset = gpu_surface_offsets[back];

    if (timing != NULL) {
        uint32_t index, count = gpu_pending_rect_count(back);

        timing->surface = back;
        timing->copied_bytes = 0U;
        for (index = 0U; index < count; index++) {
            struct i915_gpu_dirty_rect rect;

            if (gpu_pending_get_rect(back, index, &rect) != 0)
                return -3;
            timing->copied_bytes += rect.width * rect.height * 4U;
        }
        start = gpu_present_timestamp();
    }

    if (copy_pending &&
        gpu_copy_pending_to_surface(&gpu_device, back) != 0)
        return -3;
    if (timing != NULL) {
        copied = gpu_present_timestamp();
    }
    gpu_pending_clear(back);
    gpu_test_write_reg(&gpu_device, GPU_TEST_REG_PLANE_SURF_A, back_offset);

    for (waited_ms = 0U;
         gpu_test_read_reg(&gpu_device, GPU_TEST_REG_PLANE_SURFLIVE_A) !=
             back_offset;
         waited_ms++) {
        if (waited_ms >= GPU_FLIP_TIMEOUT_MS) {
            /* Re-arm the old surface; its contents are still intact. */
            gpu_test_write_reg(&gpu_device, GPU_TEST_REG_PLANE_SURF_A,
                gpu_front_offset());
            gpu_log("I915_GPU: page flip did not latch\r\n");
            return -2;
        }
        tk_dly_tsk((RELTIM)1U);
    }

    if (timing != NULL) {
        finished = gpu_present_timestamp();
        timing->copy_ticks = copied - start;
        timing->flip_ticks = finished - copied;
        timing->total_ticks = finished - start;
    }
    gpu_front_buffer = back;
    gpu_dirty_since_present = 0;
    if (gpu_has_fault(&gpu_device)) {
        return -3;
    }
    return 0;
}

static int gpu_api_present(void)
{
    if (!gpu_display_started) {
        return -1;
    }
    gpu_mark_dirty(0U, 0U, gpu_draw_width, gpu_draw_height);
    return gpu_flip(NULL, 1, 0);
}

static int gpu_api_present_dirty(void)
{
    if (!gpu_display_started) {
        return -1;
    }
    if (!gpu_dirty_since_present) {
        return 0;
    }
    return gpu_flip(NULL, 1, 0);
}

static int gpu_api_mark_dirty(uint32_t x, uint32_t y,
                            uint32_t width, uint32_t height)
{
    if (!gpu_device_ready || x >= gpu_draw_width || y >= gpu_draw_height ||
        width == 0U || height == 0U) {
        return -1;
    }
    if (width > gpu_draw_width - x) {
        width = gpu_draw_width - x;
    }
    if (height > gpu_draw_height - y) {
        height = gpu_draw_height - y;
    }
    gpu_mark_dirty(x, y, width, height);
    return 0;
}

uint32_t i915_gpu_drv_get_frame_count(void)
{
    if (!gpu_display_started) {
        return 0U;
    }
    return gpu_test_read_reg(&gpu_device, GPU_TEST_REG_PIPE_FRMCOUNT_A);
}

int i915_gpu_drv_wait_vblank(uint32_t timeout_ms)
{
    uint32_t start_count;
    uint32_t waited_ms;

    if (!gpu_display_started) {
        return -1;
    }
    start_count = gpu_test_read_reg(&gpu_device, GPU_TEST_REG_PIPE_FRMCOUNT_A);
    for (waited_ms = 0U;
         gpu_test_read_reg(&gpu_device, GPU_TEST_REG_PIPE_FRMCOUNT_A) ==
             start_count;
         waited_ms++) {
        if (waited_ms >= timeout_ms) {
            return -2;
        }
        tk_dly_tsk((RELTIM)1U);
    }
    return 0;
}

static void gpu_api_get_status(struct i915_gpu_status *status)
{
    if (status == NULL) {
        return;
    }

    if (!gpu_device_ready) {
        status->plane_surface = 0U;
        status->plane_surface_live = 0U;
        status->plane_control = 0U;
        status->plane_size = 0U;
        status->pipe_source = 0U;
        status->trans_htotal = 0U;
        status->trans_vtotal = 0U;
        status->ring_fault = 0U;
        status->fault_tlb_data0 = 0U;
        status->fault_tlb_data1 = 0U;
        status->frame_count = 0U;
        status->front_buffer = 0U;
        status->aperture_wc = 0U;
        status->trans_conf = 0U;
        status->ddi_buf_ctl = 0U;
        status->display_started = 0U;
        status->hotplug_connected = 0U;
        status->hotplug_monitor_active = 0U;
        status->hotplug_resume_pending = 0U;
        status->edid_valid = 0U;
        status->edid_block_count = 0U;
        status->edid_auto_mode = 0U;
        status->edid_preferred_mode = UINT32_MAX;
        return;
    }

    status->plane_surface =
        gpu_test_read_reg(&gpu_device, GPU_TEST_REG_PLANE_SURF_A);
    status->plane_surface_live =
        gpu_test_read_reg(&gpu_device, GPU_TEST_REG_PLANE_SURFLIVE_A);
    status->plane_control =
        gpu_test_read_reg(&gpu_device, GPU_TEST_REG_PLANE_CTL_A);
    status->plane_size =
        gpu_test_read_reg(&gpu_device, GPU_TEST_REG_PLANE_SIZE_A);
    status->pipe_source =
        gpu_test_read_reg(&gpu_device, GPU_TEST_REG_PIPESRC_A);
    status->trans_htotal =
        gpu_test_read_reg(&gpu_device, GPU_TEST_REG_TRANS_HTOTAL_A);
    status->trans_vtotal =
        gpu_test_read_reg(&gpu_device, GPU_TEST_REG_TRANS_VTOTAL_A);
    status->ring_fault =
        gpu_test_read_reg(&gpu_device, GPU_TEST_REG_GEN12_RING_FAULT);
    status->fault_tlb_data0 =
        gpu_test_read_reg(&gpu_device, GPU_TEST_REG_GEN12_FAULT_TLB_DATA0);
    status->fault_tlb_data1 =
        gpu_test_read_reg(&gpu_device, GPU_TEST_REG_GEN12_FAULT_TLB_DATA1);
    status->frame_count =
        gpu_test_read_reg(&gpu_device, GPU_TEST_REG_PIPE_FRMCOUNT_A);
    status->front_buffer = gpu_front_buffer;
    status->aperture_wc = (uint32_t)gpu_aperture_wc;
    status->trans_conf =
        gpu_test_read_reg(&gpu_device, GPU_TEST_REG_TRANSCONF_A);
    status->ddi_buf_ctl =
        gpu_test_read_reg(&gpu_device, GPU_TEST_REG_DDI_BUF_CTL_B);
    status->display_started = (uint32_t)gpu_display_started;
    status->hotplug_connected = (uint32_t)gpu_hotplug_connected;
    status->hotplug_monitor_active =
        (uint32_t)(gpu_hotplug_monitor_active &&
                   gpu_hotplug_register_available);
    status->hotplug_resume_pending =
        (uint32_t)gpu_hotplug_resume_pending;
    status->edid_valid = (uint32_t)gpu_edid_valid;
    status->edid_block_count = gpu_edid_block_count;
    status->edid_auto_mode = (uint32_t)gpu_edid_auto_mode;
    status->edid_preferred_mode = (uint32_t)gpu_edid_preferred_mode;
}

/*
 * Linux i915 uses SDEISR and the platform HPD mask as the live connection
 * check for non-Type-C DDI ports. ServiceVM tracing on this target confirmed
 * that DDI B changes from 0x00003000 to 0x00023000 on reconnect, so bit 17
 * is the live state. Polling avoids depending on interrupt delivery to the
 * guest.
 */
static void gpu_hotplug_task(INT stacd, void *exinf)
{
    (void)stacd;
    (void)exinf;

    for (;;) {
        uint32_t status;
        int connected;
        int action = 0;
        int retry_delay = 0;

        (void)tk_dly_tsk((RELTIM)GPU_TEST_HPD_POLL_MS);
        if (!gpu_hotplug_monitor_active || gpu_lock() != 0) {
            continue;
        }
        if (!gpu_device_ready || !gpu_hotplug_monitor_active ||
            !gpu_hotplug_register_available) {
            gpu_unlock();
            continue;
        }

        status = gpu_test_read_reg(&gpu_device, GPU_TEST_REG_SDEISR);
        if (status == UINT32_MAX) {
            gpu_log("I915_GPU: Port B HPD live-state read failed\r\n");
            gpu_hotplug_register_available = 0;
            gpu_hotplug_monitor_active = 0;
            gpu_hotplug_state_valid = 0;
            gpu_hotplug_restore_control();
            gpu_unlock();
            continue;
        }
        connected = (status & GPU_TEST_HPD_PORT_B_LIVE) != 0U;
        if (!gpu_hotplug_state_valid) {
            gpu_hotplug_connected = connected;
            gpu_hotplug_state_valid = 1;
            gpu_log(connected ?
                "I915_GPU: Port B HPD initial state connected\r\n" :
                "I915_GPU: Port B HPD initial state disconnected\r\n");
            if (!connected && gpu_display_started) {
                gpu_hotplug_resume_pending = 1;
                if (gpu_stop_display(&gpu_device) != 0) {
                    gpu_log("I915_GPU: display stop after initial HPD check reported an error\r\n");
                }
                gpu_log("I915_GPU: waiting for Port B HPD reconnect\r\n");
            }
            gpu_unlock();
            continue;
        }
        if (connected != gpu_hotplug_connected) {
            gpu_hotplug_connected = connected;
            gpu_log(connected ?
                "I915_GPU: Port B HPD connected\r\n" :
                "I915_GPU: Port B HPD disconnected\r\n");
            if (!connected) {
                if (gpu_display_started) {
                    gpu_hotplug_resume_pending = 1;
                    if (gpu_stop_display(&gpu_device) != 0) {
                        gpu_log("I915_GPU: display stop after HPD loss reported an error\r\n");
                    }
                    gpu_log("I915_GPU: waiting for Port B HPD reconnect\r\n");
                }
                gpu_unlock();
                continue;
            }
            if (gpu_hotplug_resume_pending && !gpu_display_started) {
                action = 1;
            } else if (gpu_display_started) {
                action = 2;
            }
        } else if (connected && gpu_hotplug_resume_pending &&
                   !gpu_display_started) {
            action = 1;
        }
        gpu_unlock();

        if (action == 0) {
            continue;
        }
        (void)tk_dly_tsk((RELTIM)GPU_TEST_HPD_DEBOUNCE_MS);
        if (gpu_lock() != 0) {
            continue;
        }
        if (!gpu_device_ready || !gpu_hotplug_monitor_active ||
            !gpu_hotplug_register_available) {
            gpu_unlock();
            continue;
        }
        status = gpu_test_read_reg(&gpu_device, GPU_TEST_REG_SDEISR);
        if (status == UINT32_MAX) {
            gpu_log("I915_GPU: Port B HPD live-state read failed\r\n");
            gpu_hotplug_register_available = 0;
            gpu_hotplug_monitor_active = 0;
            gpu_hotplug_state_valid = 0;
            gpu_hotplug_restore_control();
            gpu_unlock();
            continue;
        }
        if ((status & GPU_TEST_HPD_PORT_B_LIVE) == 0U) {
            gpu_hotplug_connected = 0;
            gpu_unlock();
            continue;
        }
        gpu_hotplug_connected = 1;
        if (action == 1 && gpu_hotplug_resume_pending &&
            !gpu_display_started) {
            int result;

            gpu_log("I915_GPU: restarting display after HPD reconnect\r\n");
            result = gpu_api_start();
            if (result == 0) {
                gpu_hotplug_resume_pending = 0;
                gpu_log("I915_GPU: display restored after HPD reconnect\r\n");
            } else {
                gpu_log("I915_GPU: display restart after HPD reconnect failed\r\n");
                retry_delay = 1;
            }
        } else if (action == 2 && gpu_display_started) {
            int result;

            (void)gpu_refresh_edid();
            gpu_log("I915_GPU: retraining current mode after HPD reconnect\r\n");
            result = gpu_runtime_modeset(&gpu_device, gpu_selected_mode,
                gpu_draw_width, gpu_draw_height);
            if (result == 0) {
                gpu_log("I915_GPU: current mode retrained after HPD reconnect\r\n");
            } else {
                gpu_log("I915_GPU: mode retrain after HPD reconnect failed\r\n");
                retry_delay = 1;
            }
        }
        gpu_unlock();
        if (retry_delay) {
            (void)tk_dly_tsk((RELTIM)2000U);
        }
    }
}

/*
 * Public entry points: each takes the driver lock around the unlocked
 * implementation above.
 */
int i915_gpu_drv_set_display_mode(enum i915_gpu_display_mode mode)
{
    int result = gpu_lock();

    if (result != 0) {
        return result;
    }
    result = gpu_api_set_display_mode(mode);
    gpu_unlock();
    return result;
}

int i915_gpu_drv_set_display_mode_auto(void)
{
    int result = gpu_lock();

    if (result != 0) {
        return result;
    }
    result = gpu_api_set_display_mode_auto();
    gpu_unlock();
    return result;
}

void i915_gpu_drv_get_display_mode(struct i915_gpu_mode_info *mode)
{
    if (gpu_lock() != 0) {
        return;
    }
    gpu_api_get_display_mode(mode);
    gpu_unlock();
}

uint32_t i915_gpu_drv_get_edid(uint8_t *edid, uint32_t capacity)
{
    uint32_t bytes;
    uint32_t index;

    if (edid == NULL || gpu_lock() != 0) {
        return 0U;
    }
    bytes = gpu_edid_valid ?
        gpu_edid_block_count * I915_GPU_EDID_BLOCK_SIZE : 0U;
    if (capacity < bytes) {
        gpu_unlock();
        return 0U;
    }
    for (index = 0U; index < bytes; index++) {
        edid[index] = gpu_edid[index];
    }
    gpu_unlock();
    return bytes;
}

int i915_gpu_drv_modeset(enum i915_gpu_display_mode mode)
{
    int result = gpu_lock();

    if (result != 0) {
        return result;
    }
    result = gpu_api_modeset(mode);
    gpu_unlock();
    return result;
}

int i915_gpu_drv_set_draw_area(uint32_t width, uint32_t height)
{
    int result = gpu_lock();

    if (result != 0) {
        return result;
    }
    result = gpu_api_set_draw_area(width, height);
    gpu_unlock();
    return result;
}

void i915_gpu_drv_get_draw_area(struct i915_gpu_draw_area *area)
{
    if (gpu_lock() != 0) {
        return;
    }
    gpu_api_get_draw_area(area);
    gpu_unlock();
}

int i915_gpu_drv_get_dirty_rect(struct i915_gpu_dirty_rect *rect)
{
    int result = gpu_lock();

    if (result != 0)
        return result;
    result = gpu_api_get_dirty_rect(rect);
    gpu_unlock();
    return result;
}

int i915_gpu_drv_get_dirty_rect_count(uint32_t *count)
{
    int result = gpu_lock();

    if (result != 0)
        return result;
    result = gpu_api_get_dirty_rect_count(count);
    gpu_unlock();
    return result;
}

int i915_gpu_drv_get_dirty_rect_at(uint32_t index,
                                   struct i915_gpu_dirty_rect *rect)
{
    int result = gpu_lock();

    if (result != 0)
        return result;
    result = gpu_api_get_dirty_rect_at(index, rect);
    gpu_unlock();
    return result;
}

void i915_gpu_drv_clear(uint32_t xrgb8888)
{
    if (gpu_lock() != 0) {
        return;
    }
    gpu_api_clear(xrgb8888);
    gpu_unlock();
}

int i915_gpu_drv_put_pixel(uint32_t x, uint32_t y, uint32_t xrgb8888)
{
    int result = gpu_lock();

    if (result != 0) {
        return result;
    }
    result = gpu_api_put_pixel(x, y, xrgb8888);
    gpu_unlock();
    return result;
}

int i915_gpu_drv_fill_rect(uint32_t x, uint32_t y, uint32_t width, uint32_t height, uint32_t xrgb8888)
{
    int result = gpu_lock();

    if (result != 0) {
        return result;
    }
    result = gpu_api_fill_rect(x, y, width, height, xrgb8888);
    gpu_unlock();
    return result;
}

int i915_gpu_drv_set_clip_rect(uint32_t x, uint32_t y,
                               uint32_t width, uint32_t height)
{
    int result = gpu_lock();

    if (result != 0) {
        return result;
    }
    result = gpu_api_set_clip_rect(x, y, width, height);
    gpu_unlock();
    return result;
}

int i915_gpu_drv_get_clip_rect(struct i915_gpu_clip_rect *clip)
{
    int result = gpu_lock();

    if (result != 0)
        return result;
    result = gpu_api_get_clip_rect(clip);
    gpu_unlock();
    return result;
}

void i915_gpu_drv_reset_clip_rect(void)
{
    if (gpu_lock() != 0) {
        return;
    }
    gpu_api_reset_clip_rect();
    gpu_unlock();
}

int i915_gpu_drv_draw_line(int32_t x0, int32_t y0,
                           int32_t x1, int32_t y1, uint32_t color)
{
    int result = gpu_lock();

    if (result != 0) {
        return result;
    }
    result = gpu_api_draw_line(x0, y0, x1, y1, color);
    gpu_unlock();
    return result;
}

int i915_gpu_drv_draw_rect(int32_t x, int32_t y, uint32_t width,
                           uint32_t height, uint32_t color)
{
    int result = gpu_lock();

    if (result != 0) {
        return result;
    }
    result = gpu_api_draw_rect(x, y, width, height, color);
    gpu_unlock();
    return result;
}

int i915_gpu_drv_draw_circle(int32_t center_x, int32_t center_y,
                             uint32_t radius, uint32_t color)
{
    int result = gpu_lock();

    if (result != 0) {
        return result;
    }
    result = gpu_api_draw_circle(center_x, center_y, radius, color);
    gpu_unlock();
    return result;
}

int i915_gpu_drv_blit(const void *source, uint32_t source_bytes,
                      uint32_t source_stride, uint32_t width,
                      uint32_t height, enum i915_gpu_pixel_format format,
                      int32_t x, int32_t y)
{
    int result = gpu_lock();

    if (result != 0) {
        return result;
    }
    result = gpu_api_blit(source, source_bytes, source_stride, width,
        height, format, x, y);
    gpu_unlock();
    return result;
}

int i915_gpu_drv_blend_gray8(const uint8_t *coverage, uint32_t width, uint32_t height, uint32_t source_stride, int32_t x, int32_t y, uint32_t xrgb8888)
{
    int result = gpu_lock();

    if (result != 0) {
        return result;
    }
    result = gpu_api_blend_gray8(coverage, width, height, source_stride, x, y, xrgb8888);
    gpu_unlock();
    return result;
}

int i915_gpu_drv_draw_text(const struct i915_gpu_glyph *glyphs,
                           uint32_t glyph_count, int32_t x,
                           int32_t baseline_y, uint32_t color)
{
    int result = gpu_lock();

    if (result != 0) {
        return result;
    }
    result = gpu_api_draw_text(glyphs, glyph_count, x, baseline_y, color);
    gpu_unlock();
    return result;
}

int i915_gpu_drv_start(void)
{
    int result = gpu_lock();

    if (result != 0) {
        return result;
    }
    if (gpu_hotplug_monitor_active && gpu_hotplug_state_valid &&
        !gpu_hotplug_connected) {
        gpu_hotplug_resume_pending = 1;
        gpu_log("I915_GPU: start deferred until Port B HPD reconnect\r\n");
        gpu_unlock();
        return -2;
    }
    result = gpu_api_start();
    if (result == 0) {
        gpu_hotplug_resume_pending = 0;
    }
    gpu_unlock();
    return result;
}

int i915_gpu_drv_present(void)
{
    int result = gpu_lock();

    if (result != 0) {
        return result;
    }
    result = gpu_api_present();
    gpu_unlock();
    return result;
}

int i915_gpu_drv_present_dirty(void)
{
    int result = gpu_lock();

    if (result != 0) {
        return result;
    }

    result = gpu_api_present_dirty();
    gpu_unlock();
    return result;
}

int i915_gpu_drv_present_dirty_timed(struct i915_gpu_present_timing *timing)
{
    int result;

    if (timing == NULL) {
        gpu_log("I915_GPU: timed present requires an output buffer\r\n");
        return -4;
    }
    timing->copy_ticks = 0U;
    timing->flip_ticks = 0U;
    timing->total_ticks = 0U;
    timing->copied_bytes = 0U;
    timing->surface = 0U;
    result = gpu_lock();
    if (result != 0) {
        return result;
    }
    if (!gpu_display_started) {
        gpu_log("I915_GPU: timed present requires a started display\r\n");
        result = -1;
    } else if (gpu_dirty_since_present) {
        result = gpu_flip(timing, 1, 0);
    }
    gpu_unlock();
    return result;
}

int i915_gpu_drv_mark_dirty(uint32_t x, uint32_t y, uint32_t width, uint32_t height)
{
    int result = gpu_lock();

    if (result != 0) {
        return result;
    }
    result = gpu_api_mark_dirty(x, y, width, height);
    gpu_unlock();
    return result;
}

void i915_gpu_drv_get_status(struct i915_gpu_status *status)
{
    if (gpu_lock() != 0) {
        return;
    }
    gpu_api_get_status(status);
    gpu_unlock();
}

int i915_gpu_drv_lock(void)
{
    if (!gpu_device_ready) {
        return -1;
    }
    return gpu_lock();
}

void i915_gpu_drv_unlock(void)
{
    gpu_unlock();
}

int i915_gpu_drv_stop(void)
{
    int result = gpu_lock();

    if (result != 0) {
        return result;
    }
    result = gpu_stop_display(&gpu_device);
    gpu_hotplug_resume_pending = 0;
    gpu_unlock();
    return result;
}

int i915_gpu_drv_shutdown(void)
{
    int stop_result;
    int cleanup_result;
    int result = gpu_lock();

    if (result != 0) {
        return result;
    }
    if (gpu_scanout_access_is_active(
            "I915_GPU: shutdown refused during direct scanout access\r\n")) {
        gpu_unlock();
        return I915_GPU_ERR_LIFECYCLE;
    }
    result = gpu_check_lifecycle(I915_GPU_LIFECYCLE_SHUTDOWN);
    if (result != 0) {
        gpu_unlock();
        return result;
    }
    stop_result = gpu_stop_display(&gpu_device);
    if (!gpu_display_started) {
        cleanup_result = gpu_restore_cdclk(&gpu_device);
        if (cleanup_result == 0) {
            cleanup_result = gpu_release_display_power(&gpu_device);
        }
        if (cleanup_result == 0) {
            gpu_disable_aperture_wc();
            gpu_device_ready = 0;
            gpu_log("I915_GPU: driver shut down\r\n");
            result = stop_result;
        } else {
            gpu_log("I915_GPU: display resources retained after shutdown "
                    "failure\r\n");
            result = cleanup_result;
        }
    } else {
        gpu_log("I915_GPU: keeping display power wells after stop failure"
                "\r\n");
        result = (stop_result != 0) ? stop_result : -1;
    }
    gpu_hotplug_monitor_active = 0;
    gpu_hotplug_resume_pending = 0;
    gpu_hotplug_restore_control();
    gpu_hotplug_register_available = 0;
    gpu_unlock();
    return result;
}
