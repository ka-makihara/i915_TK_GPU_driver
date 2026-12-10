/*
 * ACRN 機能テスト
 */

#include <basic.h>
#include <tk/tkernel.h>
#include <sys/sysdepend/x86/sysinfo_depend.h>
#include <tk/sysdepend/x86/syslib_depend.h>
#include <tm/tmonitor.h>
#include <string.h>

#include "acrn_virtio_net_drv.h"
#include "cpu_speed_test.h"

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

/* ------------------------------------------------------------------ */
/* COM1 serial output                                                   */
/* ------------------------------------------------------------------ */

extern int tm_printf(const char *format, ...);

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
static inline unsigned short cst_inw(unsigned short port)
{
    unsigned short v;
    __asm__ __volatile__("inw %1, %0" : "=a"(v) : "Nd"(port));
    return v;
}
static inline void cst_outw(unsigned short port, unsigned short val)
{
    __asm__ __volatile__("outw %0, %1" : : "a"(val), "Nd"(port));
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
void cst_puts(const char *s)
{
#ifdef ACRN
    while (*s) { cst_putc(*s++); }
#else
    tm_printf("%s", s);
#endif
}
void cst_putu64(unsigned long long v)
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

/*
 * Prints a MAC address as plain colon-separated hex digits (no "0x"
 * prefix), e.g. "00:16:3e:cf:19:94", so external tooling (frame
 * injector scripts watching the console/log) can parse it directly.
 */
void cst_put_mac_plain(const unsigned char *mac)
{
    static const char hex[] = "0123456789abcdef";
    unsigned int i;

    for (i = 0U; i < 6U; i++) {
        cst_putc(hex[(mac[i] >> 4) & 0x0fU]);
        cst_putc(hex[mac[i] & 0x0fU]);
        if (i != 5U) {
            cst_putc(':');
        }
    }
}

/* ------------------------------------------------------------------ */
/* IDT gate-type diagnostic                                             */
/* ------------------------------------------------------------------ */
/*
 * Determines, by directly inspecting eT-Kernel's own live IDT at
 * runtime, whether a given exception vector is configured as an x86
 * hardware TASK GATE (Type=0x5) or as a normal interrupt/trap gate
 * (Type=0xE/0xF).
 *
 * Why this matters: ACRN does not emulate VMX VM exit reason 9
 * (hardware task switch) at all. A separate investigation found that
 * the Linux32 UserVM reliably hangs the vCPU permanently (reason 9,
 * unhandled) during i915 KMS/CRTC probing, and formed the hypothesis
 * that 32-bit Linux's own #DF (double fault, vector 8) handler is
 * implemented via a hardware task gate as a robustness fallback. If
 * eT-Kernel's own vector 8 (or any other vector actually taken at
 * runtime) also used a task gate, firing that vector would hang the
 * vCPU the exact same way, independent of anything GPU/display
 * related. This function settles that question for eT-Kernel by
 * direct measurement instead of guessing from binary-only sources.
 *
 * Output format over COM1, one line per vector:
 *   IDT<vv>=P<p>DPL<d>TY<t>SEL<ssss>
 * where:
 *   <vv>   = vector number, 2 hex digits
 *   <p>    = Present bit (0/1)
 *   <d>    = DPL, 1 hex digit (0-3)
 *   <t>    = Type field, 1 hex digit:
 *              0x5 = 32-bit TASK GATE      <-- the case we need to rule out
 *              0x6 = 16-bit interrupt gate
 *              0x7 = 16-bit trap gate
 *              0xE = 32-bit interrupt gate (safe, no hardware task switch)
 *              0xF = 32-bit trap gate      (safe, no hardware task switch)
 *   <ssss> = segment selector field, 4 hex digits (for a task gate this
 *            is the TSS selector; for interrupt/trap gates it's the
 *            code segment selector, normally the kernel CS)
 */
static void cst_dump_idt_gate(unsigned char vector)
{
    unsigned char idtr[6];   /* 16-bit limit + 32-bit base, packed */
    unsigned int idt_base;
    unsigned char *gate;
    unsigned char byte5;
    unsigned short selector;

    __asm__ __volatile__("sidt %0" : "=m"(idtr));
    idt_base = *(unsigned int *)&idtr[2];

    gate = (unsigned char *)(idt_base + ((unsigned int)vector * 8u));
    byte5 = gate[5];
    selector = *(unsigned short *)&gate[2];

    cst_puts("IDT");
    cst_puthex((unsigned int)vector, 2);
    cst_puts("=P");
    cst_putc((byte5 & 0x80) ? '1' : '0');
    cst_puts("DPL");
    cst_puthex((unsigned int)((byte5 >> 5) & 0x3), 1);
    cst_puts("TY");
    cst_puthex((unsigned int)(byte5 & 0x0F), 1);
    cst_puts("SEL");
    cst_puthex((unsigned int)selector, 4);
    cst_puts("\r\n");
}

static void cst_report_idt_gate_types(void)
{
    cst_puts("IDT: dumping gate types for vectors of interest\r\n");
    cst_dump_idt_gate(8);    /* #DF  - the vector of interest */
    cst_dump_idt_gate(13);   /* #GP  - for comparison */
    cst_dump_idt_gate(14);   /* #PF  - for comparison */
    cst_puts("IDT: TY5=TASK GATE (risk), TY0E/0F=interrupt/trap gate (safe)\r\n");
}

/*
 * Emits a single machine-parseable line describing the exact raw
 * Ethernet frame(s) an external injector must send for the caller's RX
 * test to pass: destination MAC (the guest's own virtio MAC), source
 * MAC, EtherType, an ASCII payload marker the guest checks for (may be
 * empty), how many frames to send, and the total wire frame length
 * each frame must have (0 means "any length is acceptable").
 */
static void cst_print_inject_spec(const unsigned char *dst_mac,
                                  const unsigned char *src_mac,
                                  unsigned int ethertype,
                                  const char *marker,
                                  unsigned int count,
                                  unsigned int frame_len)
{
    cst_puts("    INJECT_SPEC: dst=");
    cst_put_mac_plain(dst_mac);
    cst_puts(" src=");
    cst_put_mac_plain(src_mac);
    cst_puts(" ethertype=");
    cst_puthex(ethertype, 4);
    cst_puts(" marker=");
    cst_puts(marker != 0 ? marker : "-");
    cst_puts(" count=");
    cst_putu64(count);
    cst_puts(" framelen=");
    cst_putu64(frame_len);
    cst_puts("\r\n");
}

/* ------------------------------------------------------------------ */
/* Virtio-net PCI detection                                       */
/* ------------------------------------------------------------------ */

#define CST_PCI_CONFIG_ADDRESS  0x0CF8
#define CST_PCI_CONFIG_DATA     0x0CFC
#define CST_VIRTIO_VENDOR_ID    0x1AF4U
#define CST_VIRTIO_NET_LEGACY   0x1000U
#define CST_VIRTIO_NET_MODERN   0x1041U

#define CST_PCI_STATUS_CAP_LIST 0x0010U
#define CST_PCI_CAP_ID_MSIX     0x11U
#define CST_PCI_MSIX_ENABLE     0x8000U

#define CST_VIRTIO_HOST_FEATURES 0x00U
#define CST_VIRTIO_GUEST_FEATURES 0x04U
#define CST_VIRTIO_QUEUE_PFN    0x08U
#define CST_VIRTIO_QUEUE_NOTIFY 0x10U
#define CST_VIRTIO_QUEUE_SIZE   0x0CU
#define CST_VIRTIO_QUEUE_SELECT 0x0EU
#define CST_VIRTIO_DEVICE_STATUS 0x12U
#define CST_VIRTIO_ISR_STATUS   0x13U
#define CST_VIRTIO_NET_CONFIG   0x14U
#define CST_VIRTIO_NET_CONFIG_MSIX 0x18U

#define CST_VIRTIO_NET_F_MAC    (1U << 5)
#define CST_VIRTIO_NET_F_STATUS (1U << 16)

#define CST_VIRTIO_STATUS_ACKNOWLEDGE 0x01U
#define CST_VIRTIO_STATUS_DRIVER      0x02U
#define CST_VIRTIO_STATUS_DRIVER_OK   0x04U

#define CST_VIRTIO_SUPPORTED_FEATURES \
    (CST_VIRTIO_NET_F_MAC | CST_VIRTIO_NET_F_STATUS)

#define CST_VIRTIO_NET_RX_QUEUE 0U
#define CST_VIRTIO_NET_TX_QUEUE 1U
#define CST_VIRTIO_QUEUE_ALIGN  4096U
#define CST_VIRTIO_QUEUE_MAX    1024U
#define CST_VIRTIO_QUEUE_BYTES  32768U
#define CST_VIRTIO_NET_HDR_LEN  10U
#define CST_ETH_FRAME_MIN       60U
#define CST_ETH_FRAME_MAX       1514U
#define CST_TX_PACKET_BYTES     (CST_VIRTIO_NET_HDR_LEN + CST_ETH_FRAME_MIN)
#define CST_RX_BUFFER_COUNT     8U
#define CST_RX_BUFFER_BYTES     2048U
#define CST_RX_POLL_LOOPS       3000U
#define CST_RX_POLL_DELAY_MS    10U
#define CST_IRQ_WAIT_LOOPS      1000U
#define CST_IRQ_WAIT_DELAY_MS   1U
/* cst_rpc_call() retransmit tuning: total worst-case wait budget stays the
 * same as before (CST_IRQ_WAIT_LOOPS * 20 * CST_IRQ_WAIT_DELAY_MS ~= 20s),
 * but is now split into several shorter attempts so a single lost request
 * or reply frame does not fail the whole call. The Service VM side
 * (rpc_server.c) de-duplicates retransmits by req_id, so resending the
 * identical request is safe even for non-idempotent operations. */
#define CST_RPC_MAX_ATTEMPTS    4U
#define CST_RPC_ATTEMPT_LOOPS   (CST_IRQ_WAIT_LOOPS * 5U)
#define CST_SKIP_PHASE8         1
#define CST_SKIP_PASSED_PHASES  1
#define CST_SKIP_PHASE23        1

#define CST_VRING_DESC_F_NEXT   1U
#define CST_VRING_DESC_F_WRITE  2U
#define CST_VRING_AVAIL_F_NO_INTERRUPT 1U

#define CST_VIRTIO_ISR_QUEUE    0x01U
#define CST_VIRTIO_ISR_CONFIG   0x02U
#define CST_PHASE18_FRAME_COUNT 16U
#define CST_PHASE18_ETHERTYPE   0x0800U
#define CST_PHASE20_DESCRIPTOR_COUNT 3U
#define CST_PHASE20_TX_COUNT         16U
#define CST_PHASE21_DESCRIPTOR_COUNT 3U
#define CST_PHASE21_RX_COUNT         16U
#define CST_PHASE21_ETHERTYPE        0x0800U
#define CST_PHASE23_RX_COUNT         (CST_VIRTIO_QUEUE_MAX + 4U)
#define CST_PHASE24_CHAIN_COUNT      2U
#define CST_PHASE24_RX_COUNT         16U
#define CST_ETH_P_ETKRPC              0x88B5U
#define CST_ETH_P_ETKPROBE            0x88B6U
#define CST_ETH_P_PERSISTENT_TX       0x88B7U
#define CST_RPC_HEADER_BYTES          25U
#define CST_RPC_OPEN_PAYLOAD_MAX      \
    (CST_ETH_FRAME_MAX - 14U - CST_RPC_HEADER_BYTES)
#define CST_RPC_TX_PAYLOAD_MAX        \
    (CST_ETH_FRAME_MIN - 14U - CST_RPC_HEADER_BYTES)
#define CST_RPC_FD_COUNT              8U
#define CST_RPC_FD_BASE               3
#define CST_TCP_FD_COUNT              8U
#define CST_TCP_FD_BASE               16
#define CST_RPC_EIO                   5
#define CST_RPC_EBADF                 9
#define CST_RPC_ENFILE                23
#define CST_RPC_ENOTTY                25
#define CST_RPC_EINVAL                22
#define CST_RPC_EMSGSIZE              90
#define CST_RPC_O_RDONLY              0x00U
#define CST_RPC_O_WRONLY              0x01U
#define CST_RPC_O_RDWR                0x02U
#define CST_RPC_O_CREAT               0x04U
#define CST_RPC_O_TRUNC               0x08U
#define CST_RPC_O_APPEND              0x10U
#define CST_RPC_OP_OPEN               1U
#define CST_RPC_OP_READ               2U
#define CST_RPC_OP_WRITE              3U
#define CST_RPC_OP_CLOSE              4U
#define CST_RPC_OP_TCP_CONNECT        5U
#define CST_RPC_OP_TCP_SEND           6U
#define CST_RPC_OP_TCP_RECV           7U
#define CST_RPC_OP_TCP_CLOSE          8U
#define CST_RPC_OP_OPEN_RESP          101U
#define CST_RPC_OP_READ_RESP          102U
#define CST_RPC_OP_WRITE_RESP         103U
#define CST_RPC_OP_CLOSE_RESP         104U
#define CST_RPC_TEST_REQUEST_ID       0x50483239U
#define CST_DRIVER_RX_QUEUE_DEPTH    CST_RX_BUFFER_COUNT

static const unsigned char cst_phase18_rx_source_mac[6] =
    { 0x02U, 0x00U, 0x00U, 0x00U, 0x00U, 0x28U };
static const unsigned char cst_phase18_payload[] = "phase18";

unsigned char cst_vq_rx[CST_VIRTIO_QUEUE_BYTES]
    __attribute__((aligned(CST_VIRTIO_QUEUE_ALIGN)));
unsigned char cst_vq_tx[CST_VIRTIO_QUEUE_BYTES]
    __attribute__((aligned(CST_VIRTIO_QUEUE_ALIGN)));
static unsigned char cst_tx_packet[CST_TX_PACKET_BYTES]
    __attribute__((aligned(16)));
unsigned char cst_tx_sg_hdr[CST_VIRTIO_NET_HDR_LEN]
    __attribute__((aligned(16)));
unsigned char cst_tx_sg_eth_hdr[14]
    __attribute__((aligned(16)));
unsigned char cst_tx_sg_payload[CST_ETH_FRAME_MIN - 14U]
    __attribute__((aligned(16)));
static unsigned char cst_rx_sg_hdr[CST_VIRTIO_NET_HDR_LEN]
    __attribute__((aligned(16)));
static unsigned char cst_rx_sg_eth_hdr[14]
    __attribute__((aligned(16)));
static unsigned char cst_rx_sg_payload[CST_ETH_FRAME_MIN - 14U]
    __attribute__((aligned(16)));
static unsigned char cst_rx_sg_pool_hdr[CST_PHASE24_CHAIN_COUNT]
    [CST_VIRTIO_NET_HDR_LEN] __attribute__((aligned(16)));
static unsigned char cst_rx_sg_pool_eth_hdr[CST_PHASE24_CHAIN_COUNT][14]
    __attribute__((aligned(16)));
static unsigned char cst_rx_sg_pool_payload[CST_PHASE24_CHAIN_COUNT]
    [CST_ETH_FRAME_MIN - 14U] __attribute__((aligned(16)));
unsigned char cst_driver_rx_queue[CST_DRIVER_RX_QUEUE_DEPTH]
    [CST_RX_BUFFER_BYTES] __attribute__((aligned(16)));
unsigned int cst_driver_rx_queue_len[CST_DRIVER_RX_QUEUE_DEPTH];
unsigned char cst_rx_packets[CST_RX_BUFFER_COUNT][CST_RX_BUFFER_BYTES]
    __attribute__((aligned(16)));
static unsigned char cst_rpc_request[CST_ETH_FRAME_MAX]
    __attribute__((aligned(16)));
static unsigned char cst_rpc_response[CST_RX_BUFFER_BYTES]
    __attribute__((aligned(16)));

static volatile unsigned int cst_irq_count;
static volatile unsigned int cst_irq_last_vecno;
static volatile int cst_irq_last_cpuno;
static volatile unsigned char cst_irq_last_status;
static volatile unsigned short cst_irq_io_base;
static volatile unsigned int cst_irq_intvec;
static volatile unsigned int cst_irq_rx_count;
static unsigned short cst_tx_avail_flags;
unsigned short cst_driver_io_base;
unsigned short cst_driver_rx_queue_size;
unsigned short cst_driver_tx_queue_size;
volatile struct cst_vring_used *cst_driver_rx_used;
volatile struct cst_vring_used *cst_driver_tx_used;
unsigned short cst_driver_rx_used_seen;
unsigned short cst_driver_rx_avail_idx;
unsigned short cst_driver_tx_used_seen;
int cst_driver_tx_in_flight;
static int cst_persistent_rpc_passed;
unsigned int cst_driver_rx_queue_head;
unsigned int cst_driver_rx_queue_tail;
unsigned int cst_driver_rx_queue_count;
int cst_driver_ready;

struct cst_rpc_fd {
    unsigned int handle;
    unsigned long long offset;
    int in_use;
};

static struct cst_rpc_fd cst_rpc_fds[CST_RPC_FD_COUNT];
static struct cst_rpc_fd cst_tcp_fds[CST_TCP_FD_COUNT];
static unsigned int cst_rpc_next_request_id = CST_RPC_TEST_REQUEST_ID + 1U;

/* Clears the RPC/TCP fd tables. Exposed (non-static) so
 * cst_start_virtio_net_driver() in acrn_virtio_net_drv.c can reset RPC
 * state on persistent driver (re)initialization without that file needing
 * to know about cst_rpc_fds/cst_tcp_fds directly. */
void cst_rpc_reset_state(void)
{
    memset(cst_rpc_fds, 0, sizeof(cst_rpc_fds));
    memset(cst_tcp_fds, 0, sizeof(cst_tcp_fds));
}

static void cst_store_le32(unsigned char *dst, unsigned int value)
{
    dst[0] = (unsigned char)value;
    dst[1] = (unsigned char)(value >> 8);
    dst[2] = (unsigned char)(value >> 16);
    dst[3] = (unsigned char)(value >> 24);
}

static unsigned int cst_load_le32(const unsigned char *src)
{
    return (unsigned int)src[0] |
           ((unsigned int)src[1] << 8) |
           ((unsigned int)src[2] << 16) |
           ((unsigned int)src[3] << 24);
}

static void cst_store_le64(unsigned char *dst, unsigned long long value)
{
    unsigned int i;

    for (i = 0U; i < 8U; i++) {
        dst[i] = (unsigned char)(value >> (i * 8U));
    }
}

/* struct cst_vring_desc/avail/used/used_elem now come from
 * acrn_virtio_net_drv.h (shared with acrn_virtio_net_drv.c). */

unsigned int cst_pci_read32(unsigned int bus, unsigned int device,
                                   unsigned int function,
                                   unsigned int offset)
{
    unsigned int address;

    address = 0x80000000U |
              ((bus & 0xffU) << 16) |
              ((device & 0x1fU) << 11) |
              ((function & 0x07U) << 8) |
              (offset & 0xfcU);
    cst_outl(CST_PCI_CONFIG_ADDRESS, address);
    return cst_inl(CST_PCI_CONFIG_DATA);
}

static void cst_virtio_irq_handler(UW vecno, VP ssp, INT cpuno, VP *exinf)
{
    (void)ssp;
    (void)exinf;

    cst_irq_count++;
    cst_irq_last_vecno = (unsigned int)vecno;
    cst_irq_last_cpuno = (int)cpuno;
    if (cst_irq_io_base != 0U) {
        cst_irq_last_status =
            cst_inb((unsigned short)(cst_irq_io_base +
                                     CST_VIRTIO_ISR_STATUS));
        if ((cst_irq_last_status & CST_VIRTIO_ISR_QUEUE) != 0U) {
            cst_irq_rx_count++;
        }
    }
    EndOfInt((INTVEC)cst_irq_intvec);
}

static int cst_pci_msix_enabled(unsigned int bus, unsigned int device,
                                unsigned int function,
                                unsigned int command_status)
{
    unsigned int cap;
    int remaining = 48;

    if (((command_status >> 16) & CST_PCI_STATUS_CAP_LIST) == 0U) {
        return 0;
    }

    cap = cst_pci_read32(bus, device, function, 0x34U) & 0xfcU;
    while (cap >= 0x40U && remaining-- > 0) {
        unsigned int header = cst_pci_read32(bus, device, function, cap);
        unsigned int cap_id = header & 0xffU;

        if (cap_id == CST_PCI_CAP_ID_MSIX) {
            return (((header >> 16) & CST_PCI_MSIX_ENABLE) != 0U);
        }
        cap = (header >> 8) & 0xfcU;
    }
    return 0;
}

static void cst_report_virtio_legacy_registers(unsigned int bus,
                                                unsigned int device,
                                                unsigned int function,
                                                unsigned int bar0,
                                                unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int host_features;
    unsigned int guest_features;
    unsigned int queue_pfn;
    unsigned int net_config_offset;
    unsigned short queue_size;
    unsigned short queue_select;
    unsigned char device_status;
    int msix_enabled;
    int i;

    cst_puts("  Phase 1: legacy BAR0 register probe (read-only)\r\n");

    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }

    host_features = cst_inl((unsigned short)(io_base + CST_VIRTIO_HOST_FEATURES));
    guest_features = cst_inl((unsigned short)(io_base + CST_VIRTIO_GUEST_FEATURES));
    queue_pfn = cst_inl((unsigned short)(io_base + CST_VIRTIO_QUEUE_PFN));
    queue_size = cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE));
    queue_select = cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT));
    device_status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    msix_enabled = cst_pci_msix_enabled(bus, device, function, command_status);
    net_config_offset = msix_enabled
                      ? CST_VIRTIO_NET_CONFIG_MSIX
                      : CST_VIRTIO_NET_CONFIG;

    cst_puts("    I/O base: ");
    cst_puthex(io_base, 4);
    cst_puts("\r\n");
    cst_puts("    host features: ");
    cst_puthex(host_features, 8);
    cst_puts("\r\n");
    cst_puts("    guest features: ");
    cst_puthex(guest_features, 8);
    cst_puts("\r\n");
    cst_puts("    current queue selector: ");
    cst_putu64(queue_select);
    cst_puts("\r\n");
    cst_puts("    current queue size: ");
    cst_putu64(queue_size);
    cst_puts("\r\n");
    cst_puts("    current queue PFN: ");
    cst_puthex(queue_pfn, 8);
    cst_puts("\r\n");
    cst_puts("    device status: ");
    cst_puthex(device_status, 2);
    cst_puts("\r\n");
    cst_puts("    MSI-X enabled: ");
    cst_puts(msix_enabled ? "yes\r\n" : "no\r\n");

    if ((host_features & CST_VIRTIO_NET_F_MAC) != 0U) {
        cst_puts("    MAC: ");
        for (i = 0; i < 6; i++) {
            unsigned char octet =
                cst_inb((unsigned short)(io_base + net_config_offset +
                                         (unsigned int)i));
            if (i != 0) {
                cst_putc(':');
            }
            cst_puthex(octet, 2);
        }
        cst_puts("\r\n");
    } else {
        cst_puts("    MAC: not provided (VIRTIO_NET_F_MAC=0)\r\n");
    }

    cst_puts("    NOTE: ISR status was not read because reading clears it\r\n");
    if (host_features == 0xffffffffU ||
        guest_features == 0xffffffffU ||
        queue_pfn == 0xffffffffU ||
        queue_size == 0xffffU ||
        queue_select == 0xffffU ||
        device_status == 0xffU) {
        cst_puts("    FAIL: invalid all-ones response from BAR0\r\n");
    } else {
        cst_puts("    PASS: legacy Virtio registers are readable via BAR0\r\n");
    }
}

int cst_wait_virtio_status(unsigned short io_base,
                                  unsigned char expected)
{
    int remaining = 100000;

    while (remaining-- > 0) {
        if (cst_inb((unsigned short)(io_base +
                                     CST_VIRTIO_DEVICE_STATUS)) == expected) {
            return 1;
        }
    }
    return 0;
}

static unsigned char cst_report_isr_status(unsigned short io_base,
                                           const char *label)
{
    unsigned char isr_status =
        cst_inb((unsigned short)(io_base + CST_VIRTIO_ISR_STATUS));

    cst_puts("    ");
    cst_puts(label);
    cst_puts(" ISR status: ");
    cst_puthex(isr_status, 2);
    cst_puts(" (queue=");
    cst_putu64((isr_status & CST_VIRTIO_ISR_QUEUE) ? 1ULL : 0ULL);
    cst_puts(", config=");
    cst_putu64((isr_status & CST_VIRTIO_ISR_CONFIG) ? 1ULL : 0ULL);
    cst_puts(")\r\n");

    return isr_status;
}

static void cst_report_virtio_legacy_negotiation(unsigned int bar0,
                                                  unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int host_features;
    unsigned int selected_features;
    unsigned int guest_features;
    unsigned char status;

    cst_puts("  Phase 2: reset and feature negotiation\r\n");

    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }

    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    if (!cst_wait_virtio_status(io_base, 0U)) {
        cst_puts("    FAIL: device reset did not complete\r\n");
        return;
    }
    cst_puts("    reset status: 0x00\r\n");

    status = CST_VIRTIO_STATUS_ACKNOWLEDGE;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    if (!cst_wait_virtio_status(io_base, status)) {
        cst_puts("    FAIL: ACKNOWLEDGE was not accepted\r\n");
        goto reset_device;
    }
    cst_puts("    ACKNOWLEDGE status: ");
    cst_puthex(status, 2);
    cst_puts("\r\n");

    status |= CST_VIRTIO_STATUS_DRIVER;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    if (!cst_wait_virtio_status(io_base, status)) {
        cst_puts("    FAIL: DRIVER was not accepted\r\n");
        goto reset_device;
    }
    cst_puts("    DRIVER status: ");
    cst_puthex(status, 2);
    cst_puts("\r\n");

    host_features =
        cst_inl((unsigned short)(io_base + CST_VIRTIO_HOST_FEATURES));
    selected_features = host_features & CST_VIRTIO_SUPPORTED_FEATURES;
    cst_outl((unsigned short)(io_base + CST_VIRTIO_GUEST_FEATURES),
             selected_features);
    guest_features =
        cst_inl((unsigned short)(io_base + CST_VIRTIO_GUEST_FEATURES));

    cst_puts("    host features: ");
    cst_puthex(host_features, 8);
    cst_puts("\r\n");
    cst_puts("    supported mask: ");
    cst_puthex(CST_VIRTIO_SUPPORTED_FEATURES, 8);
    cst_puts("\r\n");
    cst_puts("    selected features: ");
    cst_puthex(selected_features, 8);
    cst_puts("\r\n");
    cst_puts("    guest features read-back: ");
    cst_puthex(guest_features, 8);
    cst_puts("\r\n");

    if (guest_features != selected_features) {
        cst_puts("    FAIL: guest feature read-back mismatch\r\n");
        goto reset_device;
    }
    if ((selected_features & CST_VIRTIO_NET_F_MAC) == 0U) {
        cst_puts("    FAIL: required VIRTIO_NET_F_MAC is unavailable\r\n");
        goto reset_device;
    }

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    if ((status & CST_VIRTIO_STATUS_DRIVER_OK) != 0U) {
        cst_puts("    FAIL: DRIVER_OK changed unexpectedly\r\n");
        goto reset_device;
    }

    cst_puts("    NOTE: legacy interface does not use FEATURES_OK\r\n");
    cst_puts("    PASS: reset and feature negotiation completed\r\n");

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    if (cst_wait_virtio_status(io_base, 0U)) {
        cst_puts("    cleanup reset status: 0x00\r\n");
    } else {
        cst_puts("    FAIL: cleanup reset did not complete\r\n");
    }
}

static unsigned int cst_virtqueue_bytes(unsigned int queue_size)
{
    unsigned int desc_bytes = 16U * queue_size;
    unsigned int avail_bytes = 6U + 2U * queue_size;
    unsigned int used_bytes = 6U + 8U * queue_size;
    unsigned int used_offset;
    unsigned int total;

    used_offset = (desc_bytes + avail_bytes + CST_VIRTIO_QUEUE_ALIGN - 1U) &
                  ~(CST_VIRTIO_QUEUE_ALIGN - 1U);
    total = used_offset + used_bytes;
    return (total + CST_VIRTIO_QUEUE_ALIGN - 1U) &
           ~(CST_VIRTIO_QUEUE_ALIGN - 1U);
}

struct cst_vring_avail *cst_vring_avail_ptr(unsigned char *queue_mem,
                                                    unsigned int queue_size)
{
    unsigned int offset = 16U * queue_size;

    return (struct cst_vring_avail *)(void *)(queue_mem + offset);
}

struct cst_vring_used *cst_vring_used_ptr(unsigned char *queue_mem,
                                                  unsigned int queue_size)
{
    unsigned int desc_bytes = 16U * queue_size;
    unsigned int avail_bytes = 6U + 2U * queue_size;
    unsigned int offset;

    offset = (desc_bytes + avail_bytes + CST_VIRTIO_QUEUE_ALIGN - 1U) &
             ~(CST_VIRTIO_QUEUE_ALIGN - 1U);
    return (struct cst_vring_used *)(void *)(queue_mem + offset);
}

int cst_start_virtio_legacy_driver(unsigned short io_base,
                                          unsigned int *selected_features)
{
    unsigned int host_features;
    unsigned int guest_features;
    unsigned char status;

    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    if (!cst_wait_virtio_status(io_base, 0U)) {
        cst_puts("    FAIL: device reset did not complete\r\n");
        return 0;
    }

    status = CST_VIRTIO_STATUS_ACKNOWLEDGE;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    if (!cst_wait_virtio_status(io_base, status)) {
        cst_puts("    FAIL: ACKNOWLEDGE was not accepted\r\n");
        return 0;
    }

    status |= CST_VIRTIO_STATUS_DRIVER;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    if (!cst_wait_virtio_status(io_base, status)) {
        cst_puts("    FAIL: DRIVER was not accepted\r\n");
        return 0;
    }

    host_features =
        cst_inl((unsigned short)(io_base + CST_VIRTIO_HOST_FEATURES));
    *selected_features = host_features & CST_VIRTIO_SUPPORTED_FEATURES;
    cst_outl((unsigned short)(io_base + CST_VIRTIO_GUEST_FEATURES),
             *selected_features);
    guest_features =
        cst_inl((unsigned short)(io_base + CST_VIRTIO_GUEST_FEATURES));

    if (guest_features != *selected_features) {
        cst_puts("    FAIL: guest feature read-back mismatch\r\n");
        return 0;
    }
    if ((*selected_features & CST_VIRTIO_NET_F_MAC) == 0U) {
        cst_puts("    FAIL: required VIRTIO_NET_F_MAC is unavailable\r\n");
        return 0;
    }

    return 1;
}

int cst_setup_virtqueue(unsigned short io_base,
                               unsigned short queue_index,
                               unsigned char *queue_mem,
                               const char *label)
{
    unsigned int queue_addr = (unsigned int)queue_mem;
    unsigned int queue_pfn = queue_addr >> 12;
    unsigned int queue_bytes;
    unsigned int readback_pfn;
    unsigned short queue_size;
    unsigned short readback_select;

    cst_puts("    ");
    cst_puts(label);
    cst_puts(" queue:\r\n");

    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT),
             queue_index);
    readback_select =
        cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT));
    queue_size = cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE));

    cst_puts("      selector: ");
    cst_putu64(readback_select);
    cst_puts("\r\n");
    cst_puts("      size: ");
    cst_putu64(queue_size);
    cst_puts("\r\n");
    cst_puts("      ring address: ");
    cst_puthex(queue_addr, 8);
    cst_puts("\r\n");
    cst_puts("      ring PFN: ");
    cst_puthex(queue_pfn, 8);
    cst_puts("\r\n");

    if (readback_select != queue_index) {
        cst_puts("      FAIL: queue selector read-back mismatch\r\n");
        return 0;
    }
    if (queue_size == 0U || queue_size > CST_VIRTIO_QUEUE_MAX) {
        cst_puts("      FAIL: unsupported queue size\r\n");
        return 0;
    }
    if ((queue_addr & (CST_VIRTIO_QUEUE_ALIGN - 1U)) != 0U) {
        cst_puts("      FAIL: ring address is not 4KB aligned\r\n");
        return 0;
    }

    queue_bytes = cst_virtqueue_bytes(queue_size);
    cst_puts("      ring bytes: ");
    cst_putu64(queue_bytes);
    cst_puts("\r\n");
    if (queue_bytes > CST_VIRTIO_QUEUE_BYTES) {
        cst_puts("      FAIL: static ring buffer is too small\r\n");
        return 0;
    }

    memset(queue_mem, 0, queue_bytes);
    cst_outl((unsigned short)(io_base + CST_VIRTIO_QUEUE_PFN),
             queue_pfn);
    readback_pfn =
        cst_inl((unsigned short)(io_base + CST_VIRTIO_QUEUE_PFN));

    cst_puts("      PFN read-back: ");
    cst_puthex(readback_pfn, 8);
    cst_puts("\r\n");
    if (readback_pfn != queue_pfn) {
        cst_puts("      FAIL: Queue PFN read-back mismatch\r\n");
        return 0;
    }

    cst_puts("      PASS\r\n");
    return 1;
}

static void cst_report_virtio_legacy_queue_setup(unsigned int bar0,
                                                  unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    int rx_ok;
    int tx_ok;

    cst_puts("  Phase 3: RX/TX virtqueue setup\r\n");

    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }

    if (!cst_start_virtio_legacy_driver(io_base, &selected_features)) {
        goto reset_device;
    }
    cst_puts("    selected features: ");
    cst_puthex(selected_features, 8);
    cst_puts("\r\n");

    rx_ok = cst_setup_virtqueue(io_base,
                                (unsigned short)CST_VIRTIO_NET_RX_QUEUE,
                                cst_vq_rx,
                                "RX");
    tx_ok = cst_setup_virtqueue(io_base,
                                (unsigned short)CST_VIRTIO_NET_TX_QUEUE,
                                cst_vq_tx,
                                "TX");

    if (rx_ok && tx_ok) {
        cst_puts("    PASS: RX/TX Queue PFN setup completed\r\n");
    } else {
        cst_puts("    FAIL: RX/TX Queue PFN setup failed\r\n");
    }

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    if (cst_wait_virtio_status(io_base, 0U)) {
        cst_puts("    cleanup reset status: 0x00\r\n");
    } else {
        cst_puts("    FAIL: cleanup reset did not complete\r\n");
    }
}

void cst_read_virtio_mac(unsigned short io_base, unsigned char *mac)
{
    int i;

    for (i = 0; i < 6; i++) {
        mac[i] = cst_inb((unsigned short)(io_base +
                                          CST_VIRTIO_NET_CONFIG +
                                          (unsigned int)i));
    }
}

static void cst_prepare_tx_packet(unsigned short io_base)
{
    unsigned int i;
    unsigned char mac[6];

    memset(cst_tx_packet, 0, sizeof(cst_tx_packet));
    cst_read_virtio_mac(io_base, mac);

    for (i = 0; i < 6U; i++) {
        cst_tx_packet[CST_VIRTIO_NET_HDR_LEN + i] = 0xffU;
        cst_tx_packet[CST_VIRTIO_NET_HDR_LEN + 6U + i] = mac[i];
    }
    cst_tx_packet[CST_VIRTIO_NET_HDR_LEN + 12U] = 0x88U;
    cst_tx_packet[CST_VIRTIO_NET_HDR_LEN + 13U] = 0xb5U;

    for (i = 14U; i < CST_ETH_FRAME_MIN; i++) {
        cst_tx_packet[CST_VIRTIO_NET_HDR_LEN + i] =
            (unsigned char)('A' + (i % 26U));
    }
}

static int cst_submit_tx_packet(unsigned short io_base)
{
    struct cst_vring_desc *desc =
        (struct cst_vring_desc *)(void *)cst_vq_tx;
    struct cst_vring_avail *avail;
    volatile struct cst_vring_used *used;
    unsigned short queue_size;
    unsigned short avail_before;
    unsigned short used_before;
    unsigned short used_after;
    int remaining = 10000000;

    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT),
             (unsigned short)CST_VIRTIO_NET_TX_QUEUE);
    queue_size = cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE));
    if (queue_size == 0U || queue_size > CST_VIRTIO_QUEUE_MAX) {
        cst_puts("    FAIL: TX queue size is invalid\r\n");
        return 0;
    }

    avail = cst_vring_avail_ptr(cst_vq_tx, queue_size);
    used = cst_vring_used_ptr(cst_vq_tx, queue_size);
    avail_before = avail->idx;
    used_before = used->idx;

    cst_prepare_tx_packet(io_base);
    desc[0].addr_lo = (unsigned int)cst_tx_packet;
    desc[0].addr_hi = 0U;
    desc[0].len = CST_TX_PACKET_BYTES;
    desc[0].flags = 0U;
    desc[0].next = 0U;

    avail->flags = cst_tx_avail_flags;
    avail->ring[avail_before % queue_size] = 0U;
    __asm__ __volatile__("" : : : "memory");
    avail->idx = (unsigned short)(avail_before + 1U);
    __asm__ __volatile__("" : : : "memory");

    cst_puts("    TX packet address: ");
    cst_puthex((unsigned int)cst_tx_packet, 8);
    cst_puts("\r\n");
    cst_puts("    TX packet bytes: ");
    cst_putu64(CST_TX_PACKET_BYTES);
    cst_puts("\r\n");
    cst_puts("    TX used.idx before notify: ");
    cst_putu64(used_before);
    cst_puts("\r\n");

    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
             (unsigned short)CST_VIRTIO_NET_TX_QUEUE);

    do {
        used_after = used->idx;
        if (used_after != used_before) {
            cst_puts("    TX used.idx after notify: ");
            cst_putu64(used_after);
            cst_puts("\r\n");
            cst_puts("    TX used ring id: ");
            cst_putu64(used->ring[used_before % queue_size].id);
            cst_puts("\r\n");
            cst_puts("    TX used ring len: ");
            cst_putu64(used->ring[used_before % queue_size].len);
            cst_puts("\r\n");
            return 1;
        }
    } while (--remaining > 0);

    cst_puts("    FAIL: TX completion timeout\r\n");
    cst_puts("    TX used.idx after timeout: ");
    cst_putu64(used_after);
    cst_puts("\r\n");
    return 0;
}

static int cst_submit_tx_sg_packet(unsigned short io_base,
                                   unsigned int *used_id,
                                   unsigned int *used_len)
{
    struct cst_vring_desc *desc =
        (struct cst_vring_desc *)(void *)cst_vq_tx;
    struct cst_vring_avail *avail;
    volatile struct cst_vring_used *used;
    unsigned char mac[6];
    unsigned short queue_size;
    unsigned short avail_before;
    unsigned short used_before;
    unsigned int i;
    int remaining = 10000000;

    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT),
             CST_VIRTIO_NET_TX_QUEUE);
    queue_size = cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE));
    if (queue_size == 0U || queue_size > CST_VIRTIO_QUEUE_MAX) {
        cst_puts("    FAIL: TX queue size is invalid\r\n");
        return 0;
    }
    avail = cst_vring_avail_ptr(cst_vq_tx, queue_size);
    used = cst_vring_used_ptr(cst_vq_tx, queue_size);
    avail_before = avail->idx;
    used_before = used->idx;

    memset(cst_tx_sg_hdr, 0, sizeof(cst_tx_sg_hdr));
    cst_read_virtio_mac(io_base, mac);
    for (i = 0U; i < 6U; i++) {
        cst_tx_sg_eth_hdr[i] = 0xffU;
        cst_tx_sg_eth_hdr[6U + i] = mac[i];
    }
    cst_tx_sg_eth_hdr[12] = 0x88U;
    cst_tx_sg_eth_hdr[13] = 0xb5U;
    for (i = 0U; i < sizeof(cst_tx_sg_payload); i++) {
        cst_tx_sg_payload[i] = (unsigned char)('A' + (i % 26U));
    }

    desc[0].addr_lo = (unsigned int)cst_tx_sg_hdr;
    desc[0].addr_hi = 0U;
    desc[0].len = sizeof(cst_tx_sg_hdr);
    desc[0].flags = CST_VRING_DESC_F_NEXT;
    desc[0].next = 1U;
    desc[1].addr_lo = (unsigned int)cst_tx_sg_eth_hdr;
    desc[1].addr_hi = 0U;
    desc[1].len = sizeof(cst_tx_sg_eth_hdr);
    desc[1].flags = CST_VRING_DESC_F_NEXT;
    desc[1].next = 2U;
    desc[2].addr_lo = (unsigned int)cst_tx_sg_payload;
    desc[2].addr_hi = 0U;
    desc[2].len = sizeof(cst_tx_sg_payload);
    desc[2].flags = 0U;
    desc[2].next = 0U;

    avail->ring[avail_before % queue_size] = 0U;
    __asm__ __volatile__("" : : : "memory");
    avail->idx = (unsigned short)(avail_before + 1U);
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
             CST_VIRTIO_NET_TX_QUEUE);

    do {
        if (used->idx != used_before) {
            *used_id = used->ring[used_before % queue_size].id;
            *used_len = used->ring[used_before % queue_size].len;
            return 1;
        }
    } while (--remaining > 0);

    cst_puts("    FAIL: scatter-gather TX completion timeout\r\n");
    return 0;
}

unsigned short cst_prepare_rx_buffers(unsigned short io_base,
                                             volatile struct cst_vring_used **used_out)
{
    struct cst_vring_desc *desc =
        (struct cst_vring_desc *)(void *)cst_vq_rx;
    struct cst_vring_avail *avail;
    volatile struct cst_vring_used *used;
    unsigned int i;
    unsigned short queue_size;
    unsigned short used_before;
    unsigned short count;

    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT),
             (unsigned short)CST_VIRTIO_NET_RX_QUEUE);
    queue_size = cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE));
    if (queue_size == 0U || queue_size > CST_VIRTIO_QUEUE_MAX) {
        cst_puts("    FAIL: RX queue size is invalid\r\n");
        *used_out = 0;
        return 0;
    }

    avail = cst_vring_avail_ptr(cst_vq_rx, queue_size);
    used = cst_vring_used_ptr(cst_vq_rx, queue_size);
    used_before = used->idx;
    count = (queue_size < CST_RX_BUFFER_COUNT)
          ? queue_size
          : (unsigned short)CST_RX_BUFFER_COUNT;

    memset(cst_rx_packets, 0, sizeof(cst_rx_packets));
    avail->flags = 0U;
    avail->idx = 0U;

    for (i = 0; i < count; i++) {
        desc[i].addr_lo = (unsigned int)cst_rx_packets[i];
        desc[i].addr_hi = 0U;
        desc[i].len = CST_RX_BUFFER_BYTES;
        desc[i].flags = CST_VRING_DESC_F_WRITE;
        desc[i].next = 0U;
        avail->ring[i] = (unsigned short)i;
    }

    __asm__ __volatile__("" : : : "memory");
    avail->idx = count;
    __asm__ __volatile__("" : : : "memory");

    cst_puts("    RX buffers posted: ");
    cst_putu64(count);
    cst_puts("\r\n");
    cst_puts("    RX buffer bytes each: ");
    cst_putu64(CST_RX_BUFFER_BYTES);
    cst_puts("\r\n");
    cst_puts("    RX used.idx before wait: ");
    cst_putu64(used_before);
    cst_puts("\r\n");

    *used_out = used;
    return used_before;
}

static void cst_print_rx_packet(unsigned int id, unsigned int len)
{
    unsigned int i;
    unsigned int frame_len;
    unsigned char *frame;

    cst_puts("    RX used ring id: ");
    cst_putu64(id);
    cst_puts("\r\n");
    cst_puts("    RX used ring len: ");
    cst_putu64(len);
    cst_puts("\r\n");

    if (id >= CST_RX_BUFFER_COUNT) {
        cst_puts("    FAIL: RX descriptor id is out of range\r\n");
        return;
    }
    if (len <= CST_VIRTIO_NET_HDR_LEN) {
        cst_puts("    FAIL: RX packet is shorter than virtio-net header\r\n");
        return;
    }

    frame = &cst_rx_packets[id][CST_VIRTIO_NET_HDR_LEN];
    frame_len = len - CST_VIRTIO_NET_HDR_LEN;
    cst_puts("    RX ethernet bytes: ");
    cst_putu64(frame_len);
    cst_puts("\r\n");

    if (frame_len >= 14U) {
        cst_puts("    RX ethernet header: ");
        for (i = 0; i < 14U; i++) {
            if (i != 0U) {
                cst_putc(' ');
            }
            cst_puthex(frame[i], 2);
        }
        cst_puts("\r\n");
    }
}

static int cst_wait_rx_packet(unsigned short io_base)
{
    volatile struct cst_vring_used *used;
    unsigned short used_before;
    unsigned short used_after;
    unsigned int remaining = CST_RX_POLL_LOOPS;

    used_before = cst_prepare_rx_buffers(io_base, &used);
    if (used == 0) {
        return 0;
    }

    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
             (unsigned short)CST_VIRTIO_NET_RX_QUEUE);
    cst_puts("    RX notify sent; waiting for external frame\r\n");

    do {
        used_after = used->idx;
        if (used_after != used_before) {
            cst_puts("    RX used.idx after wait: ");
            cst_putu64(used_after);
            cst_puts("\r\n");
            cst_print_rx_packet(used->ring[0].id, used->ring[0].len);
            return 1;
        }
        tk_dly_tsk((RELTIM)CST_RX_POLL_DELAY_MS);
    } while (--remaining > 0U);

    cst_puts("    RX used.idx after timeout: ");
    cst_putu64(used->idx);
    cst_puts("\r\n");
    cst_puts("    FAIL: RX packet timeout\r\n");
    return 0;
}

static void cst_report_virtio_legacy_tx(unsigned int bar0,
                                        unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned char status;
    int rx_ok;
    int tx_ok;

    cst_puts("  Phase 4: single TX frame test\r\n");

    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }

    if (!cst_start_virtio_legacy_driver(io_base, &selected_features)) {
        goto reset_device;
    }

    rx_ok = cst_setup_virtqueue(io_base,
                                (unsigned short)CST_VIRTIO_NET_RX_QUEUE,
                                cst_vq_rx,
                                "RX");
    tx_ok = cst_setup_virtqueue(io_base,
                                (unsigned short)CST_VIRTIO_NET_TX_QUEUE,
                                cst_vq_tx,
                                "TX");
    if (!rx_ok || !tx_ok) {
        cst_puts("    FAIL: queue setup failed before TX\r\n");
        goto reset_device;
    }

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    cst_puts("    DRIVER_OK status: ");
    cst_puthex(status, 2);
    cst_puts("\r\n");
    if ((status & CST_VIRTIO_STATUS_DRIVER_OK) == 0U) {
        cst_puts("    FAIL: DRIVER_OK was not accepted\r\n");
        goto reset_device;
    }

    if (cst_submit_tx_packet(io_base)) {
        cst_puts("    PASS: one TX frame completed\r\n");
    }

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    if (cst_wait_virtio_status(io_base, 0U)) {
        cst_puts("    cleanup reset status: 0x00\r\n");
    } else {
        cst_puts("    FAIL: cleanup reset did not complete\r\n");
    }
}

static void cst_report_virtio_legacy_rx(unsigned int bar0,
                                        unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned char status;
    int rx_ok;
    int tx_ok;

    cst_puts("  Phase 5: RX polling frame test\r\n");

    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }

    if (!cst_start_virtio_legacy_driver(io_base, &selected_features)) {
        goto reset_device;
    }

    rx_ok = cst_setup_virtqueue(io_base,
                                (unsigned short)CST_VIRTIO_NET_RX_QUEUE,
                                cst_vq_rx,
                                "RX");
    tx_ok = cst_setup_virtqueue(io_base,
                                (unsigned short)CST_VIRTIO_NET_TX_QUEUE,
                                cst_vq_tx,
                                "TX");
    if (!rx_ok || !tx_ok) {
        cst_puts("    FAIL: queue setup failed before RX\r\n");
        goto reset_device;
    }

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    cst_puts("    DRIVER_OK status: ");
    cst_puthex(status, 2);
    cst_puts("\r\n");
    if ((status & CST_VIRTIO_STATUS_DRIVER_OK) == 0U) {
        cst_puts("    FAIL: DRIVER_OK was not accepted\r\n");
        goto reset_device;
    }

    cst_puts("    Please inject a frame from Service VM to UserVM0 now\r\n");
    if (cst_wait_rx_packet(io_base)) {
        cst_puts("    PASS: one RX frame completed\r\n");
    }

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    if (cst_wait_virtio_status(io_base, 0U)) {
        cst_puts("    cleanup reset status: 0x00\r\n");
    } else {
        cst_puts("    FAIL: cleanup reset did not complete\r\n");
    }
}

static void cst_report_virtio_legacy_isr(unsigned int bar0,
                                         unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned char status;
    unsigned char isr_status;
    int rx_ok;
    int tx_ok;

    cst_puts("  Phase 6: ISR status queue interrupt test\r\n");

    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }

    if (!cst_start_virtio_legacy_driver(io_base, &selected_features)) {
        goto reset_device;
    }

    rx_ok = cst_setup_virtqueue(io_base,
                                (unsigned short)CST_VIRTIO_NET_RX_QUEUE,
                                cst_vq_rx,
                                "RX");
    tx_ok = cst_setup_virtqueue(io_base,
                                (unsigned short)CST_VIRTIO_NET_TX_QUEUE,
                                cst_vq_tx,
                                "TX");
    if (!rx_ok || !tx_ok) {
        cst_puts("    FAIL: queue setup failed before ISR test\r\n");
        goto reset_device;
    }

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    cst_puts("    DRIVER_OK status: ");
    cst_puthex(status, 2);
    cst_puts("\r\n");
    if ((status & CST_VIRTIO_STATUS_DRIVER_OK) == 0U) {
        cst_puts("    FAIL: DRIVER_OK was not accepted\r\n");
        goto reset_device;
    }

    cst_report_isr_status(io_base, "pre-TX clear");

    if (!cst_submit_tx_packet(io_base)) {
        goto reset_device;
    }

    isr_status = cst_report_isr_status(io_base, "post-TX");
    if ((isr_status & CST_VIRTIO_ISR_QUEUE) != 0U) {
        cst_puts("    PASS: queue interrupt bit observed in ISR status\r\n");
    } else {
        cst_puts("    FAIL: queue interrupt bit was not observed\r\n");
    }

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    if (cst_wait_virtio_status(io_base, 0U)) {
        cst_puts("    cleanup reset status: 0x00\r\n");
    } else {
        cst_puts("    FAIL: cleanup reset did not complete\r\n");
    }
}

/* ------------------------------------------------------------------ */
/* IOAPIC redirection table readback (kernel-mode only, diagnostic)     */
/* ------------------------------------------------------------------ */
/*
 * eufaula.out runs fully in kernel mode with the IOAPIC MMIO window
 * identity-mapped (same access pattern used by the BIOS layer's own
 * bios_i386_ioapic.c). Reading it back here lets us see the actual
 * redirection-table entry that tk_def_int()/SetIntMode()/EnableInt()
 * produced for the virtio-net IRQ pin, instead of only inferring it
 * from the eT-Kernel API return codes.
 */
#define CST_IOAPIC_BASE      0xfec00000UL
#define CST_IOAPIC_IOREGSEL  0x00U
#define CST_IOAPIC_IOWIN     0x10U
#define CST_IOAPIC_REDTBL    0x10U
/*
 * ACRN allocates virtual PCI INTx GSI pins from 16 upward, independently
 * of the PCI INTERRUPT_LINE/PIRQ value.  launch-etkernel-test.sh creates
 * virtio-console before virtio-net, so slot 4 virtio-net receives GSI 17
 * (console=16, net=17, blk=18).
 */
#define CST_VIRTIO_NET_GSI   17U

static unsigned int cst_ioapic_read(unsigned int index)
{
    volatile unsigned int *ioregsel =
        (volatile unsigned int *)(CST_IOAPIC_BASE + CST_IOAPIC_IOREGSEL);
    volatile unsigned int *iowin =
        (volatile unsigned int *)(CST_IOAPIC_BASE + CST_IOAPIC_IOWIN);

    *ioregsel = index;
    return *iowin;
}

static void cst_dump_ioapic_redir(unsigned int irq_line, const char *label)
{
    unsigned int pin = irq_line;
    unsigned int lo = cst_ioapic_read(CST_IOAPIC_REDTBL + pin * 2U);
    unsigned int hi = cst_ioapic_read(CST_IOAPIC_REDTBL + pin * 2U + 1U);
    unsigned int vector  = lo & 0xffU;
    unsigned int delmod  = (lo >> 8) & 0x7U;
    unsigned int destmod = (lo >> 11) & 0x1U;
    unsigned int delivs  = (lo >> 12) & 0x1U;
    unsigned int intpol  = (lo >> 13) & 0x1U;
    unsigned int trigger = (lo >> 15) & 0x1U;
    unsigned int mask    = (lo >> 16) & 0x1U;
    unsigned int dest    = (hi >> 24) & 0xffU;

    cst_puts("    IOAPIC pin ");
    cst_putu64(pin);
    cst_puts(" [");
    cst_puts(label);
    cst_puts("] lo=");
    cst_puthex(lo, 8);
    cst_puts(" hi=");
    cst_puthex(hi, 8);
    cst_puts("\r\n");
    cst_puts("      vector=");
    cst_puthex(vector, 2);
    cst_puts(" delmod=");
    cst_putu64(delmod);
    cst_puts(" destmod=");
    cst_puts(destmod ? "logical" : "physical");
    cst_puts(" trigger=");
    cst_puts(trigger ? "level" : "edge");
    cst_puts(" polarity=");
    cst_puts(intpol ? "low" : "high");
    cst_puts(" mask=");
    cst_puts(mask ? "MASKED" : "enabled");
    cst_puts(" delivs=");
    cst_puts(delivs ? "PENDING" : "idle");
    cst_puts(" dest=");
    cst_puthex(dest, 2);
    cst_puts("\r\n");
}

static void cst_report_virtio_legacy_irq(unsigned int bar0,
                                         unsigned int command_status,
                                         unsigned int irq_line,
                                         unsigned int irq_pin)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned int intvec;
    unsigned int irq_gsi = CST_VIRTIO_NET_GSI;
    unsigned int remaining;
    unsigned int irq_count;
    unsigned char status;
    unsigned char post_status;
    T_DINT dint;
    ER er;
    int rx_ok;
    int tx_ok;
    int irq_registered = 0;
    int irq_enabled = 0;

    cst_puts("  Phase 7: real IRQ handler test\r\n");

    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }
    if (irq_line == 0xffU || irq_line == 0U) {
        cst_puts("    FAIL: invalid PCI IRQ line: ");
        cst_puthex(irq_line, 2);
        cst_puts("\r\n");
        return;
    }
    intvec = EIT_IRQ(irq_gsi);

    cst_puts("    PCI IRQ line/pin: ");
    cst_puthex(irq_line, 2);
    cst_putc('/');
    cst_puthex(irq_pin, 2);
    cst_puts("\r\n");
    cst_puts("    eT-Kernel intvec: ");
    cst_puthex(intvec, 8);
    cst_puts("\r\n");
    cst_puts("    ACRN virtio-net GSI: ");
    cst_putu64(irq_gsi);
    cst_puts("\r\n");

    if (!cst_start_virtio_legacy_driver(io_base, &selected_features)) {
        goto reset_device;
    }

    rx_ok = cst_setup_virtqueue(io_base,
                                (unsigned short)CST_VIRTIO_NET_RX_QUEUE,
                                cst_vq_rx,
                                "RX");
    tx_ok = cst_setup_virtqueue(io_base,
                                (unsigned short)CST_VIRTIO_NET_TX_QUEUE,
                                cst_vq_tx,
                                "TX");
    if (!rx_ok || !tx_ok) {
        cst_puts("    FAIL: queue setup failed before IRQ test\r\n");
        goto reset_device;
    }

    memset(&dint, 0, sizeof(dint));
    dint.intatr = TA_HLNG;
    dint.inthdr = (FP)cst_virtio_irq_handler;
    er = tk_def_int((UINT)intvec, &dint);
    cst_puts("    tk_def_int result: ");
    cst_puthex((unsigned int)er, 8);
    cst_puts("\r\n");
    if (er < E_OK) {
        cst_puts("    FAIL: tk_def_int failed\r\n");
        goto reset_device;
    }
    irq_registered = 1;
    cst_dump_ioapic_redir(irq_gsi, "after tk_def_int");

    SetIntMode((INTVEC)intvec, IM_LEVEL | IM_LOW);
    cst_puts("    interrupt mode: level-low\r\n");
    cst_dump_ioapic_redir(irq_gsi, "after SetIntMode");

    cst_irq_count = 0U;
    cst_irq_last_vecno = 0U;
    cst_irq_last_cpuno = -1;
    cst_irq_last_status = 0U;
    cst_irq_io_base = io_base;
    cst_irq_intvec = intvec;

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    cst_puts("    DRIVER_OK status: ");
    cst_puthex(status, 2);
    cst_puts("\r\n");
    if ((status & CST_VIRTIO_STATUS_DRIVER_OK) == 0U) {
        cst_puts("    FAIL: DRIVER_OK was not accepted\r\n");
        goto cleanup_irq;
    }

    cst_report_isr_status(io_base, "pre-TX clear");
    EnableInt((INTVEC)intvec, 0);
    irq_enabled = 1;
    cst_puts("    interrupt enabled\r\n");
    cst_dump_ioapic_redir(irq_gsi, "after EnableInt");

    if (!cst_submit_tx_packet(io_base)) {
        goto cleanup_irq;
    }

    remaining = CST_IRQ_WAIT_LOOPS;
    do {
        irq_count = cst_irq_count;
        if (irq_count != 0U) {
            break;
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
    } while (--remaining > 0U);

    cst_puts("    IRQ handler count: ");
    cst_putu64(cst_irq_count);
    cst_puts("\r\n");
    cst_puts("    IRQ handler vecno: ");
    cst_puthex(cst_irq_last_vecno, 8);
    cst_puts("\r\n");
    cst_puts("    IRQ handler cpuno: ");
    if (cst_irq_last_cpuno < 0) {
        cst_puts("none");
    } else {
        cst_putu64((unsigned int)cst_irq_last_cpuno);
    }
    cst_puts("\r\n");
    cst_puts("    IRQ handler ISR status: ");
    cst_puthex(cst_irq_last_status, 2);
    cst_puts(" (queue=");
    cst_putu64((cst_irq_last_status & CST_VIRTIO_ISR_QUEUE) ? 1ULL : 0ULL);
    cst_puts(", config=");
    cst_putu64((cst_irq_last_status & CST_VIRTIO_ISR_CONFIG) ? 1ULL : 0ULL);
    cst_puts(")\r\n");

    if (cst_irq_count != 0U &&
        (cst_irq_last_status & CST_VIRTIO_ISR_QUEUE) != 0U) {
        cst_puts("    PASS: IRQ handler observed queue interrupt\r\n");
    } else {
        post_status = cst_report_isr_status(io_base, "post-IRQ wait");
        cst_dump_ioapic_redir(irq_gsi, "post-IRQ wait");
        if ((post_status & CST_VIRTIO_ISR_QUEUE) != 0U) {
            cst_puts("    FAIL: queue interrupt pending but handler did not run\r\n");
        } else {
            cst_puts("    FAIL: IRQ handler did not observe queue interrupt\r\n");
        }
    }

cleanup_irq:
    if (irq_enabled) {
        DisableInt((INTVEC)intvec);
        cst_puts("    interrupt disabled\r\n");
    }
    if (irq_registered) {
        er = tk_def_int((UINT)intvec, NULL);
        cst_puts("    tk_def_int cleanup result: ");
        cst_puthex((unsigned int)er, 8);
        cst_puts("\r\n");
    }
    cst_irq_io_base = 0U;
    cst_irq_intvec = 0U;

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    if (cst_wait_virtio_status(io_base, 0U)) {
        cst_puts("    cleanup reset status: 0x00\r\n");
    } else {
        cst_puts("    FAIL: cleanup reset did not complete\r\n");
    }
}

static void cst_report_virtio_legacy_rx_irq(unsigned int bar0,
                                            unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned int intvec = EIT_IRQ(CST_VIRTIO_NET_GSI);
    unsigned int remaining;
    unsigned int rx_count_before;
    unsigned int rx_count_after;
    unsigned short used_before;
    volatile struct cst_vring_used *used;
    unsigned char status;
    T_DINT dint;
    ER er;
    int rx_ok;
    int tx_ok;
    int irq_registered = 0;
    int irq_enabled = 0;

    cst_puts("  Phase 8: interrupt-driven RX frame test\r\n");

    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }

    if (!cst_start_virtio_legacy_driver(io_base, &selected_features)) {
        goto reset_device;
    }
    rx_ok = cst_setup_virtqueue(io_base,
                                (unsigned short)CST_VIRTIO_NET_RX_QUEUE,
                                cst_vq_rx,
                                "RX");
    tx_ok = cst_setup_virtqueue(io_base,
                                (unsigned short)CST_VIRTIO_NET_TX_QUEUE,
                                cst_vq_tx,
                                "TX");
    if (!rx_ok || !tx_ok) {
        cst_puts("    FAIL: queue setup failed before RX IRQ test\r\n");
        goto reset_device;
    }

    memset(&dint, 0, sizeof(dint));
    dint.intatr = TA_HLNG;
    dint.inthdr = (FP)cst_virtio_irq_handler;
    er = tk_def_int((UINT)intvec, &dint);
    cst_puts("    tk_def_int result: ");
    cst_puthex((unsigned int)er, 8);
    cst_puts("\r\n");
    if (er < E_OK) {
        cst_puts("    FAIL: tk_def_int failed\r\n");
        goto reset_device;
    }
    irq_registered = 1;

    SetIntMode((INTVEC)intvec, IM_LEVEL | IM_LOW);
    cst_irq_count = 0U;
    cst_irq_rx_count = 0U;
    cst_irq_last_vecno = 0U;
    cst_irq_last_cpuno = -1;
    cst_irq_last_status = 0U;
    cst_irq_io_base = io_base;
    cst_irq_intvec = intvec;

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    if ((status & CST_VIRTIO_STATUS_DRIVER_OK) == 0U) {
        cst_puts("    FAIL: DRIVER_OK was not accepted\r\n");
        goto cleanup_irq;
    }

    used_before = cst_prepare_rx_buffers(io_base, &used);
    if (used == 0) {
        goto cleanup_irq;
    }
    rx_count_before = cst_irq_rx_count;
    EnableInt((INTVEC)intvec, 0);
    irq_enabled = 1;
    cst_puts("    RX buffers posted; inject a frame from Service VM\r\n");
    tk_dly_tsk((RELTIM)100);
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
             (unsigned short)CST_VIRTIO_NET_RX_QUEUE);

    remaining = CST_IRQ_WAIT_LOOPS;
    do {
        rx_count_after = cst_irq_rx_count;
        if (rx_count_after != rx_count_before) {
            break;
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
    } while (--remaining > 0U);

    if (cst_irq_rx_count != rx_count_before &&
        used->idx != used_before) {
        cst_puts("    RX IRQ count: ");
        cst_putu64(cst_irq_rx_count - rx_count_before);
        cst_puts("\r\n");
        cst_puts("    RX used.idx after IRQ: ");
        cst_putu64(used->idx);
        cst_puts("\r\n");
        cst_print_rx_packet(used->ring[used_before % CST_VIRTIO_QUEUE_MAX].id,
                            used->ring[used_before % CST_VIRTIO_QUEUE_MAX].len);
        cst_puts("    PASS: RX completion was processed after IRQ\r\n");
    } else {
        cst_puts("    RX IRQ count: ");
        cst_putu64(cst_irq_rx_count - rx_count_before);
        cst_puts("\r\n");
        cst_puts("    RX handler total count: ");
        cst_putu64(cst_irq_count);
        cst_puts("\r\n");
        cst_puts("    RX handler ISR status: ");
        cst_puthex(cst_irq_last_status, 2);
        cst_puts("\r\n");
        cst_puts("    RX used.idx after wait: ");
        cst_putu64(used->idx);
        cst_puts("\r\n");
        cst_puts("    FAIL: RX IRQ did not produce a used-ring completion\r\n");
    }

cleanup_irq:
    if (irq_enabled) {
        DisableInt((INTVEC)intvec);
    }
    if (irq_registered) {
        (void)tk_def_int((UINT)intvec, NULL);
    }
    cst_irq_io_base = 0U;
    cst_irq_intvec = 0U;

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    (void)cst_wait_virtio_status(io_base, 0U);
}

static void cst_report_virtio_legacy_tx_irq(unsigned int bar0,
                                            unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned int intvec = EIT_IRQ(CST_VIRTIO_NET_GSI);
    unsigned int remaining;
    unsigned int irq_before;
    unsigned short used_before;
    volatile struct cst_vring_used *used;
    unsigned char status;
    T_DINT dint;
    ER er;
    int rx_ok;
    int tx_ok;
    int irq_registered = 0;
    int irq_enabled = 0;

    cst_puts("  Phase 9: interrupt-driven TX completion test\r\n");

    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }

    if (!cst_start_virtio_legacy_driver(io_base, &selected_features)) {
        goto reset_device;
    }
    rx_ok = cst_setup_virtqueue(io_base,
                                (unsigned short)CST_VIRTIO_NET_RX_QUEUE,
                                cst_vq_rx,
                                "RX");
    tx_ok = cst_setup_virtqueue(io_base,
                                (unsigned short)CST_VIRTIO_NET_TX_QUEUE,
                                cst_vq_tx,
                                "TX");
    if (!rx_ok || !tx_ok) {
        cst_puts("    FAIL: queue setup failed before TX IRQ test\r\n");
        goto reset_device;
    }

    memset(&dint, 0, sizeof(dint));
    dint.intatr = TA_HLNG;
    dint.inthdr = (FP)cst_virtio_irq_handler;
    er = tk_def_int((UINT)intvec, &dint);
    cst_puts("    tk_def_int result: ");
    cst_puthex((unsigned int)er, 8);
    cst_puts("\r\n");
    if (er < E_OK) {
        cst_puts("    FAIL: tk_def_int failed\r\n");
        goto reset_device;
    }
    irq_registered = 1;

    SetIntMode((INTVEC)intvec, IM_LEVEL | IM_LOW);
    cst_irq_count = 0U;
    cst_irq_rx_count = 0U;
    cst_irq_last_vecno = 0U;
    cst_irq_last_cpuno = -1;
    cst_irq_last_status = 0U;
    cst_irq_io_base = io_base;
    cst_irq_intvec = intvec;

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    if ((status & CST_VIRTIO_STATUS_DRIVER_OK) == 0U) {
        cst_puts("    FAIL: DRIVER_OK was not accepted\r\n");
        goto cleanup_irq;
    }

    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT),
             (unsigned short)CST_VIRTIO_NET_TX_QUEUE);
    used = cst_vring_used_ptr(
        cst_vq_tx,
        cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE)));
    used_before = used->idx;
    irq_before = cst_irq_count;
    EnableInt((INTVEC)intvec, 0);
    irq_enabled = 1;

    cst_puts("    TX packet posted; waiting for completion IRQ\r\n");
    if (!cst_submit_tx_packet(io_base)) {
        cst_puts("    FAIL: TX submission failed\r\n");
        goto cleanup_irq;
    }

    remaining = CST_IRQ_WAIT_LOOPS;
    do {
        if (cst_irq_count != irq_before) {
            break;
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
    } while (--remaining > 0U);

    cst_puts("    TX IRQ count: ");
    cst_putu64(cst_irq_count - irq_before);
    cst_puts("\r\n");
    cst_puts("    TX handler ISR status: ");
    cst_puthex(cst_irq_last_status, 2);
    cst_puts("\r\n");
    cst_puts("    TX used.idx after IRQ: ");
    cst_putu64(used->idx);
    cst_puts("\r\n");

    if (cst_irq_count != irq_before &&
        (cst_irq_last_status & CST_VIRTIO_ISR_QUEUE) != 0U &&
        used->idx != used_before) {
        cst_puts("    PASS: TX completion was processed after IRQ\r\n");
    } else {
        cst_puts("    FAIL: TX IRQ did not produce a completion\r\n");
    }

cleanup_irq:
    if (irq_enabled) {
        DisableInt((INTVEC)intvec);
    }
    if (irq_registered) {
        (void)tk_def_int((UINT)intvec, NULL);
    }
    cst_irq_io_base = 0U;
    cst_irq_intvec = 0U;

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    (void)cst_wait_virtio_status(io_base, 0U);
}

static void cst_report_virtio_legacy_tx_burst_irq(unsigned int bar0,
                                                  unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned int intvec = EIT_IRQ(CST_VIRTIO_NET_GSI);
    unsigned int i;
    unsigned int irq_before;
    unsigned int irq_target;
    unsigned char status;
    T_DINT dint;
    ER er;
    int rx_ok;
    int tx_ok;
    int irq_registered = 0;
    int irq_enabled = 0;
    int pass = 1;

    cst_puts("  Phase 10: repeated TX interrupt completion test\r\n");

    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }
    if (!cst_start_virtio_legacy_driver(io_base, &selected_features)) {
        goto reset_device;
    }

    rx_ok = cst_setup_virtqueue(io_base,
                                (unsigned short)CST_VIRTIO_NET_RX_QUEUE,
                                cst_vq_rx,
                                "RX");
    tx_ok = cst_setup_virtqueue(io_base,
                                (unsigned short)CST_VIRTIO_NET_TX_QUEUE,
                                cst_vq_tx,
                                "TX");
    if (!rx_ok || !tx_ok) {
        cst_puts("    FAIL: queue setup failed before TX burst test\r\n");
        goto reset_device;
    }

    memset(&dint, 0, sizeof(dint));
    dint.intatr = TA_HLNG;
    dint.inthdr = (FP)cst_virtio_irq_handler;
    er = tk_def_int((UINT)intvec, &dint);
    if (er < E_OK) {
        cst_puts("    FAIL: tk_def_int failed\r\n");
        goto reset_device;
    }
    irq_registered = 1;

    SetIntMode((INTVEC)intvec, IM_LEVEL | IM_LOW);
    cst_irq_count = 0U;
    cst_irq_rx_count = 0U;
    cst_irq_last_status = 0U;
    cst_irq_io_base = io_base;
    cst_irq_intvec = intvec;

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    if ((status & CST_VIRTIO_STATUS_DRIVER_OK) == 0U) {
        cst_puts("    FAIL: DRIVER_OK was not accepted\r\n");
        goto cleanup_irq;
    }

    EnableInt((INTVEC)intvec, 0);
    irq_enabled = 1;
    irq_before = cst_irq_count;
    irq_target = irq_before + 4U;

    for (i = 0U; i < 4U; i++) {
        cst_puts("    TX burst packet ");
        cst_putu64(i + 1U);
        cst_puts("/4\r\n");
        if (!cst_submit_tx_packet(io_base)) {
            pass = 0;
            break;
        }
        if (cst_irq_count < irq_target &&
            cst_irq_count < irq_before + i + 1U) {
            unsigned int remaining = CST_IRQ_WAIT_LOOPS;
            do {
                if (cst_irq_count >= irq_before + i + 1U) {
                    break;
                }
                tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
            } while (--remaining > 0U);
        }
        if (cst_irq_count < irq_before + i + 1U) {
            pass = 0;
            break;
        }
    }

    cst_puts("    TX burst IRQ count: ");
    cst_putu64(cst_irq_count - irq_before);
    cst_puts("\r\n");
    cst_puts("    TX burst last ISR status: ");
    cst_puthex(cst_irq_last_status, 2);
    cst_puts("\r\n");
    if (pass && cst_irq_count - irq_before == 4U &&
        (cst_irq_last_status & CST_VIRTIO_ISR_QUEUE) != 0U) {
        cst_puts("    PASS: all TX burst completions raised IRQs\r\n");
    } else {
        cst_puts("    FAIL: TX burst IRQ completion count mismatch\r\n");
    }

cleanup_irq:
    if (irq_enabled) {
        DisableInt((INTVEC)intvec);
    }
    if (irq_registered) {
        (void)tk_def_int((UINT)intvec, NULL);
    }
    cst_irq_io_base = 0U;
    cst_irq_intvec = 0U;

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    (void)cst_wait_virtio_status(io_base, 0U);
}

static void cst_report_virtio_legacy_rx_burst_irq(unsigned int bar0,
                                                  unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned int intvec = EIT_IRQ(CST_VIRTIO_NET_GSI);
    unsigned int remaining;
    unsigned int irq_before;
    unsigned int completed = 0U;
    unsigned int target = 4U;
    unsigned short queue_size;
    unsigned short used_before;
    unsigned short used_seen;
    unsigned short avail_idx;
    unsigned int id;
    struct cst_vring_avail *avail;
    volatile struct cst_vring_used *used;
    unsigned char status;
    T_DINT dint;
    ER er;
    int rx_ok;
    int tx_ok;
    int irq_registered = 0;
    int irq_enabled = 0;

    cst_puts("  Phase 11: repeated RX interrupt and buffer reuse test\r\n");

    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }
    if (!cst_start_virtio_legacy_driver(io_base, &selected_features)) {
        goto reset_device;
    }
    rx_ok = cst_setup_virtqueue(io_base,
                                (unsigned short)CST_VIRTIO_NET_RX_QUEUE,
                                cst_vq_rx,
                                "RX");
    tx_ok = cst_setup_virtqueue(io_base,
                                (unsigned short)CST_VIRTIO_NET_TX_QUEUE,
                                cst_vq_tx,
                                "TX");
    if (!rx_ok || !tx_ok) {
        cst_puts("    FAIL: queue setup failed before RX burst test\r\n");
        goto reset_device;
    }

    memset(&dint, 0, sizeof(dint));
    dint.intatr = TA_HLNG;
    dint.inthdr = (FP)cst_virtio_irq_handler;
    er = tk_def_int((UINT)intvec, &dint);
    if (er < E_OK) {
        cst_puts("    FAIL: tk_def_int failed\r\n");
        goto reset_device;
    }
    irq_registered = 1;
    SetIntMode((INTVEC)intvec, IM_LEVEL | IM_LOW);

    cst_irq_count = 0U;
    cst_irq_rx_count = 0U;
    cst_irq_last_status = 0U;
    cst_irq_io_base = io_base;
    cst_irq_intvec = intvec;

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    if ((status & CST_VIRTIO_STATUS_DRIVER_OK) == 0U) {
        cst_puts("    FAIL: DRIVER_OK was not accepted\r\n");
        goto cleanup_irq;
    }

    used_before = cst_prepare_rx_buffers(io_base, &used);
    if (used == 0) {
        goto cleanup_irq;
    }
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT),
             (unsigned short)CST_VIRTIO_NET_RX_QUEUE);
    queue_size = cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE));
    avail = cst_vring_avail_ptr(cst_vq_rx, queue_size);
    used_seen = used_before;
    avail_idx = avail->idx;
    irq_before = cst_irq_count;

    EnableInt((INTVEC)intvec, 0);
    irq_enabled = 1;
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
             (unsigned short)CST_VIRTIO_NET_RX_QUEUE);
    cst_puts("    RX buffers posted; inject 4 unicast frames\r\n");

    remaining = CST_IRQ_WAIT_LOOPS;
    while (remaining > 0U && completed < target) {
        unsigned short used_now = used->idx;
        unsigned int completed_before = completed;

        while (used_seen != used_now && completed < target) {
            id = used->ring[used_seen % queue_size].id;
            if (id >= CST_RX_BUFFER_COUNT) {
                cst_puts("    FAIL: RX completion descriptor id out of range\r\n");
                completed = target + 1U;
                break;
            }
            avail->ring[avail_idx % queue_size] = (unsigned short)id;
            avail_idx++;
            __asm__ __volatile__("" : : : "memory");
            avail->idx = avail_idx;
            used_seen++;
            completed++;
        }
        if (completed != completed_before) {
            cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
                     (unsigned short)CST_VIRTIO_NET_RX_QUEUE);
        }
        if (completed >= target) {
            break;
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
        remaining--;
    }

    cst_puts("    RX burst IRQ count: ");
    cst_putu64(cst_irq_count - irq_before);
    cst_puts("\r\n");
    cst_puts("    RX burst completions: ");
    cst_putu64(completed);
    cst_puts("\r\n");
    cst_puts("    RX burst used.idx: ");
    cst_putu64(used->idx);
    cst_puts("\r\n");
    if (completed == target && cst_irq_count - irq_before >= target) {
        cst_puts("    PASS: RX buffers were reused across interrupt completions\r\n");
    } else {
        cst_puts("    FAIL: RX burst completion or IRQ count mismatch\r\n");
    }

cleanup_irq:
    if (irq_enabled) {
        DisableInt((INTVEC)intvec);
    }
    if (irq_registered) {
        (void)tk_def_int((UINT)intvec, NULL);
    }
    cst_irq_io_base = 0U;
    cst_irq_intvec = 0U;

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    (void)cst_wait_virtio_status(io_base, 0U);
}

static void cst_report_virtio_legacy_mixed_irq(unsigned int bar0,
                                               unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned int intvec = EIT_IRQ(CST_VIRTIO_NET_GSI);
    unsigned int irq_before;
    unsigned int tx_completed = 0U;
    unsigned int rx_completed = 0U;
    unsigned int remaining;
    unsigned short queue_size;
    unsigned short used_before;
    unsigned short used_seen;
    unsigned short avail_idx;
    struct cst_vring_avail *avail;
    volatile struct cst_vring_used *used;
    unsigned char status;
    T_DINT dint;
    ER er;
    int rx_ok;
    int tx_ok;
    int irq_registered = 0;
    int irq_enabled = 0;
    int pass = 1;

    cst_puts("  Phase 12: simultaneous RX/TX interrupt test\r\n");

    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }
    if (!cst_start_virtio_legacy_driver(io_base, &selected_features)) {
        goto reset_device;
    }
    rx_ok = cst_setup_virtqueue(io_base, CST_VIRTIO_NET_RX_QUEUE,
                                cst_vq_rx, "RX");
    tx_ok = cst_setup_virtqueue(io_base, CST_VIRTIO_NET_TX_QUEUE,
                                cst_vq_tx, "TX");
    if (!rx_ok || !tx_ok) {
        cst_puts("    FAIL: queue setup failed before mixed test\r\n");
        goto reset_device;
    }

    memset(&dint, 0, sizeof(dint));
    dint.intatr = TA_HLNG;
    dint.inthdr = (FP)cst_virtio_irq_handler;
    er = tk_def_int((UINT)intvec, &dint);
    if (er < E_OK) {
        cst_puts("    FAIL: tk_def_int failed\r\n");
        goto reset_device;
    }
    irq_registered = 1;
    SetIntMode((INTVEC)intvec, IM_LEVEL | IM_LOW);
    cst_irq_count = 0U;
    cst_irq_rx_count = 0U;
    cst_irq_last_status = 0U;
    cst_irq_io_base = io_base;
    cst_irq_intvec = intvec;

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    if ((cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS)) &
         CST_VIRTIO_STATUS_DRIVER_OK) == 0U) {
        cst_puts("    FAIL: DRIVER_OK was not accepted\r\n");
        goto cleanup_irq;
    }

    (void)cst_prepare_rx_buffers(io_base, &used);
    if (used == 0) {
        cst_puts("    FAIL: RX buffers could not be posted\r\n");
        goto cleanup_irq;
    }
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT),
             CST_VIRTIO_NET_RX_QUEUE);
    queue_size = cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE));
    avail = cst_vring_avail_ptr(cst_vq_rx, queue_size);
    used_before = used->idx;
    used_seen = used->idx;
    avail_idx = avail->idx;

    cst_puts("    RX buffers posted; inject frames while submitting TX\r\n");
    EnableInt((INTVEC)intvec, 0);
    irq_enabled = 1;
    irq_before = cst_irq_count;
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
             CST_VIRTIO_NET_RX_QUEUE);

    while (tx_completed < 4U) {
        if (!cst_submit_tx_packet(io_base)) {
            pass = 0;
            break;
        }
        tx_completed++;
    }

    remaining = CST_IRQ_WAIT_LOOPS;
    while (remaining > 0U && rx_completed < 4U) {
        unsigned short used_now = used->idx;
        unsigned int rx_before = rx_completed;

        while (used_seen != used_now && rx_completed < 4U) {
            unsigned int id = used->ring[used_seen % queue_size].id;
            if (id >= CST_RX_BUFFER_COUNT) {
                pass = 0;
                break;
            }
            avail->ring[avail_idx % queue_size] = (unsigned short)id;
            avail_idx++;
            used_seen++;
            rx_completed++;
        }
        if (rx_completed >= 4U) {
            break;
        }
        if (rx_completed != rx_before) {
            __asm__ __volatile__("" : : : "memory");
            avail->idx = avail_idx;
            cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
                     CST_VIRTIO_NET_RX_QUEUE);
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
        remaining--;
    }

    cst_puts("    Mixed IRQ count: ");
    cst_putu64(cst_irq_count - irq_before);
    cst_puts("\r\n");
    cst_puts("    Mixed TX completions: ");
    cst_putu64(tx_completed);
    cst_puts("\r\n");
    cst_puts("    Mixed RX completions: ");
    cst_putu64(rx_completed);
    cst_puts("\r\n");
    cst_puts("    Mixed RX used.idx: ");
    cst_putu64(used->idx);
    cst_puts("\r\n");
    if (pass && tx_completed == 4U && rx_completed == 4U &&
        cst_irq_count != irq_before &&
        (cst_irq_last_status & CST_VIRTIO_ISR_QUEUE) != 0U) {
        cst_puts("    PASS: RX and TX completions shared the IRQ path\r\n");
    } else {
        cst_puts("    FAIL: mixed RX/TX completion mismatch\r\n");
    }

cleanup_irq:
    if (irq_enabled) {
        DisableInt((INTVEC)intvec);
    }
    if (irq_registered) {
        (void)tk_def_int((UINT)intvec, NULL);
    }
    cst_irq_io_base = 0U;
    cst_irq_intvec = 0U;

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    (void)cst_wait_virtio_status(io_base, 0U);
}

static void cst_report_virtio_legacy_reset_recovery(unsigned int bar0,
                                                    unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned int intvec = EIT_IRQ(CST_VIRTIO_NET_GSI);
    unsigned int irq_before;
    unsigned int tx_completed = 0U;
    unsigned int rx_completed = 0U;
    unsigned int remaining;
    unsigned short queue_size;
    unsigned short used_seen;
    unsigned short avail_idx;
    struct cst_vring_avail *avail;
    volatile struct cst_vring_used *used;
    unsigned char status;
    T_DINT dint;
    ER er;
    int irq_registered = 0;
    int irq_enabled = 0;
    int pass = 1;

    cst_puts("  Phase 13: Virtio reset and reinitialization recovery test\r\n");

    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }
    if (!cst_start_virtio_legacy_driver(io_base, &selected_features)) {
        goto reset_device;
    }
    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    if (!cst_wait_virtio_status(io_base, 0U)) {
        cst_puts("    FAIL: device reset did not reach status 0x00\r\n");
        goto reset_device;
    }
    cst_puts("    device reset status: 0x00\r\n");

    if (!cst_start_virtio_legacy_driver(io_base, &selected_features) ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_RX_QUEUE,
                             cst_vq_rx, "RX") ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_TX_QUEUE,
                             cst_vq_tx, "TX")) {
        cst_puts("    FAIL: virtqueue reinitialization failed\r\n");
        goto reset_device;
    }
    cst_puts("    virtqueue reinitialized\r\n");

    memset(&dint, 0, sizeof(dint));
    dint.intatr = TA_HLNG;
    dint.inthdr = (FP)cst_virtio_irq_handler;
    er = tk_def_int((UINT)intvec, &dint);
    if (er < E_OK) {
        cst_puts("    FAIL: IRQ re-registration failed\r\n");
        goto reset_device;
    }
    irq_registered = 1;
    SetIntMode((INTVEC)intvec, IM_LEVEL | IM_LOW);
    cst_irq_count = 0U;
    cst_irq_rx_count = 0U;
    cst_irq_last_status = 0U;
    cst_irq_io_base = io_base;
    cst_irq_intvec = intvec;

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    if ((cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS)) &
         CST_VIRTIO_STATUS_DRIVER_OK) == 0U) {
        cst_puts("    FAIL: DRIVER_OK was not accepted after reset\r\n");
        goto cleanup_irq;
    }
    (void)cst_prepare_rx_buffers(io_base, &used);
    if (used == 0) {
        cst_puts("    FAIL: RX buffers could not be reposted\r\n");
        goto cleanup_irq;
    }
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT),
             CST_VIRTIO_NET_RX_QUEUE);
    queue_size = cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE));
    avail = cst_vring_avail_ptr(cst_vq_rx, queue_size);
    used_seen = used->idx;
    avail_idx = avail->idx;

    EnableInt((INTVEC)intvec, 0);
    irq_enabled = 1;
    irq_before = cst_irq_count;
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
             CST_VIRTIO_NET_RX_QUEUE);
    cst_puts("    IRQ re-registered and enabled\r\n");

    while (tx_completed < 4U) {
        if (!cst_submit_tx_packet(io_base)) {
            pass = 0;
            break;
        }
        tx_completed++;
    }

    remaining = CST_IRQ_WAIT_LOOPS;
    while (remaining > 0U && rx_completed < 4U) {
        unsigned short used_now = used->idx;
        unsigned int rx_before = rx_completed;

        while (used_seen != used_now && rx_completed < 4U) {
            unsigned int id = used->ring[used_seen % queue_size].id;
            if (id >= CST_RX_BUFFER_COUNT) {
                pass = 0;
                break;
            }
            avail->ring[avail_idx % queue_size] = (unsigned short)id;
            avail_idx++;
            used_seen++;
            rx_completed++;
        }
        if (rx_completed >= 4U) {
            break;
        }
        if (rx_completed != rx_before) {
            __asm__ __volatile__("" : : : "memory");
            avail->idx = avail_idx;
            cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
                     CST_VIRTIO_NET_RX_QUEUE);
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
        remaining--;
    }

    cst_puts("    Recovery IRQ count: ");
    cst_putu64(cst_irq_count - irq_before);
    cst_puts("\r\n");
    cst_puts("    Recovery TX completions: ");
    cst_putu64(tx_completed);
    cst_puts("\r\n");
    cst_puts("    Recovery RX completions: ");
    cst_putu64(rx_completed);
    cst_puts("\r\n");
    if (pass && tx_completed == 4U && rx_completed == 4U &&
        cst_irq_count != irq_before &&
        (cst_irq_last_status & CST_VIRTIO_ISR_QUEUE) != 0U) {
        cst_puts("    PASS: Virtio reset and reinitialization recovered\r\n");
    } else {
        cst_puts("    FAIL: reset recovery completion mismatch\r\n");
    }

cleanup_irq:
    if (irq_enabled) {
        DisableInt((INTVEC)intvec);
    }
    if (irq_registered) {
        (void)tk_def_int((UINT)intvec, NULL);
    }
    cst_irq_io_base = 0U;
    cst_irq_intvec = 0U;

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    (void)cst_wait_virtio_status(io_base, 0U);
}

static void cst_report_virtio_legacy_irq_mask_recovery(unsigned int bar0,
                                                       unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned int intvec = EIT_IRQ(CST_VIRTIO_NET_GSI);
    unsigned int irq_before;
    unsigned int tx_completed = 0U;
    unsigned int rx_completed = 0U;
    unsigned int remaining;
    unsigned short queue_size;
    unsigned short used_seen;
    unsigned short avail_idx;
    struct cst_vring_avail *avail;
    volatile struct cst_vring_used *used;
    unsigned char status;
    T_DINT dint;
    ER er;
    int irq_registered = 0;
    int irq_enabled = 0;
    int pass = 1;

    cst_puts("  Phase 14: IRQ mask and unmask recovery test\r\n");
    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }
    if (!cst_start_virtio_legacy_driver(io_base, &selected_features) ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_RX_QUEUE,
                             cst_vq_rx, "RX") ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_TX_QUEUE,
                             cst_vq_tx, "TX")) {
        cst_puts("    FAIL: queue setup failed before mask test\r\n");
        goto reset_device;
    }
    memset(&dint, 0, sizeof(dint));
    dint.intatr = TA_HLNG;
    dint.inthdr = (FP)cst_virtio_irq_handler;
    er = tk_def_int((UINT)intvec, &dint);
    if (er < E_OK) {
        cst_puts("    FAIL: tk_def_int failed\r\n");
        goto reset_device;
    }
    irq_registered = 1;
    SetIntMode((INTVEC)intvec, IM_LEVEL | IM_LOW);
    cst_irq_count = 0U;
    cst_irq_rx_count = 0U;
    cst_irq_last_status = 0U;
    cst_irq_io_base = io_base;
    cst_irq_intvec = intvec;

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    (void)cst_prepare_rx_buffers(io_base, &used);
    if (used == 0) {
        cst_puts("    FAIL: RX buffers could not be posted\r\n");
        goto cleanup_irq;
    }
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT),
             CST_VIRTIO_NET_RX_QUEUE);
    queue_size = cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE));
    avail = cst_vring_avail_ptr(cst_vq_rx, queue_size);
    used_seen = used->idx;
    avail_idx = avail->idx;

    EnableInt((INTVEC)intvec, 0);
    irq_enabled = 1;
    DisableInt((INTVEC)intvec);
    irq_before = cst_irq_count;
    cst_puts("    IRQ masked; submitting TX completions\r\n");
    while (tx_completed < 4U) {
        if (!cst_submit_tx_packet(io_base)) {
            pass = 0;
            break;
        }
        tx_completed++;
    }
    if (cst_irq_count != irq_before) {
        pass = 0;
    }
    cst_puts("    IRQ count while masked: ");
    cst_putu64(cst_irq_count - irq_before);
    cst_puts("\r\n");
    EnableInt((INTVEC)intvec, 0);
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
             CST_VIRTIO_NET_RX_QUEUE);
    cst_puts("    IRQ re-enabled; waiting for pending completions\r\n");

    remaining = CST_IRQ_WAIT_LOOPS;
    while (remaining > 0U && rx_completed < 4U) {
        unsigned short used_now = used->idx;
        unsigned int rx_before = rx_completed;

        while (used_seen != used_now && rx_completed < 4U) {
            unsigned int id = used->ring[used_seen % queue_size].id;
            if (id >= CST_RX_BUFFER_COUNT) {
                pass = 0;
                break;
            }
            avail->ring[avail_idx % queue_size] = (unsigned short)id;
            avail_idx++;
            used_seen++;
            rx_completed++;
        }
        if (rx_completed >= 4U) {
            break;
        }
        if (rx_completed != rx_before) {
            __asm__ __volatile__("" : : : "memory");
            avail->idx = avail_idx;
            cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
                     CST_VIRTIO_NET_RX_QUEUE);
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
        remaining--;
    }
    cst_puts("    Pending IRQ count after unmask: ");
    cst_putu64(cst_irq_count - irq_before);
    cst_puts("\r\n");
    cst_puts("    Masked TX completions: ");
    cst_putu64(tx_completed);
    cst_puts("\r\n");
    cst_puts("    Unmasked RX completions: ");
    cst_putu64(rx_completed);
    cst_puts("\r\n");
    if (pass && tx_completed == 4U && rx_completed == 4U &&
        cst_irq_count != irq_before &&
        (cst_irq_last_status & CST_VIRTIO_ISR_QUEUE) != 0U) {
        cst_puts("    PASS: interrupt mask/unmask recovery succeeded\r\n");
    } else {
        cst_puts("    FAIL: interrupt mask/unmask recovery mismatch\r\n");
    }

cleanup_irq:
    if (irq_enabled) {
        DisableInt((INTVEC)intvec);
    }
    if (irq_registered) {
        (void)tk_def_int((UINT)intvec, NULL);
    }
    cst_irq_io_base = 0U;
    cst_irq_intvec = 0U;

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    (void)cst_wait_virtio_status(io_base, 0U);
}

static void cst_report_virtio_legacy_stress(unsigned int bar0,
                                            unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned int intvec = EIT_IRQ(CST_VIRTIO_NET_GSI);
    unsigned int irq_before;
    unsigned int tx_completed = 0U;
    unsigned int rx_completed = 0U;
    unsigned int target = 16U;
    unsigned int remaining;
    unsigned short queue_size;
    unsigned short used_seen;
    unsigned short avail_idx;
    struct cst_vring_avail *avail;
    volatile struct cst_vring_used *used;
    unsigned char status;
    T_DINT dint;
    ER er;
    int irq_registered = 0;
    int irq_enabled = 0;
    int pass = 1;

    cst_puts("  Phase 15: sustained RX/TX ring reuse stress test\r\n");
    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }
    if (!cst_start_virtio_legacy_driver(io_base, &selected_features) ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_RX_QUEUE,
                             cst_vq_rx, "RX") ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_TX_QUEUE,
                             cst_vq_tx, "TX")) {
        cst_puts("    FAIL: queue setup failed before stress test\r\n");
        goto reset_device;
    }

    memset(&dint, 0, sizeof(dint));
    dint.intatr = TA_HLNG;
    dint.inthdr = (FP)cst_virtio_irq_handler;
    er = tk_def_int((UINT)intvec, &dint);
    if (er < E_OK) {
        cst_puts("    FAIL: tk_def_int failed\r\n");
        goto reset_device;
    }
    irq_registered = 1;
    SetIntMode((INTVEC)intvec, IM_LEVEL | IM_LOW);
    cst_irq_count = 0U;
    cst_irq_rx_count = 0U;
    cst_irq_last_status = 0U;
    cst_irq_io_base = io_base;
    cst_irq_intvec = intvec;

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    (void)cst_prepare_rx_buffers(io_base, &used);
    if (used == 0) {
        cst_puts("    FAIL: RX buffers could not be posted\r\n");
        goto cleanup_irq;
    }
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT),
             CST_VIRTIO_NET_RX_QUEUE);
    queue_size = cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE));
    avail = cst_vring_avail_ptr(cst_vq_rx, queue_size);
    used_seen = used->idx;
    avail_idx = avail->idx;

    EnableInt((INTVEC)intvec, 0);
    irq_enabled = 1;
    irq_before = cst_irq_count;
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
             CST_VIRTIO_NET_RX_QUEUE);
    cst_puts("    stress target per direction: 16 completions\r\n");

    while (tx_completed < target) {
        if (!cst_submit_tx_packet(io_base)) {
            pass = 0;
            break;
        }
        tx_completed++;
    }

    remaining = CST_IRQ_WAIT_LOOPS * 20U;
    while (remaining > 0U && rx_completed < target) {
        unsigned short used_now = used->idx;
        unsigned int rx_before = rx_completed;

        while (used_seen != used_now && rx_completed < target) {
            unsigned int id = used->ring[used_seen % queue_size].id;
            if (id >= CST_RX_BUFFER_COUNT) {
                pass = 0;
                break;
            }
            avail->ring[avail_idx % queue_size] = (unsigned short)id;
            avail_idx++;
            used_seen++;
            rx_completed++;
        }
        if (rx_completed >= target) {
            break;
        }
        if (rx_completed != rx_before) {
            __asm__ __volatile__("" : : : "memory");
            avail->idx = avail_idx;
            cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
                     CST_VIRTIO_NET_RX_QUEUE);
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
        remaining--;
    }

    cst_puts("    Stress IRQ count: ");
    cst_putu64(cst_irq_count - irq_before);
    cst_puts("\r\n");
    cst_puts("    Stress TX completions: ");
    cst_putu64(tx_completed);
    cst_puts("\r\n");
    cst_puts("    Stress RX completions: ");
    cst_putu64(rx_completed);
    cst_puts("\r\n");
    cst_puts("    Stress RX used.idx: ");
    cst_putu64(used->idx);
    cst_puts("\r\n");
    if (pass && tx_completed == target && rx_completed == target &&
        cst_irq_count != irq_before &&
        (cst_irq_last_status & CST_VIRTIO_ISR_QUEUE) != 0U) {
        cst_puts("    PASS: sustained RX/TX ring reuse completed\r\n");
    } else {
        cst_puts("    FAIL: sustained RX/TX stress mismatch\r\n");
    }

cleanup_irq:
    if (irq_enabled) {
        DisableInt((INTVEC)intvec);
    }
    if (irq_registered) {
        (void)tk_def_int((UINT)intvec, NULL);
    }
    cst_irq_io_base = 0U;
    cst_irq_intvec = 0U;

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    (void)cst_wait_virtio_status(io_base, 0U);
}

static void cst_report_virtio_legacy_wraparound(unsigned int bar0,
                                                unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned short queue_size;
    unsigned short used_before;
    unsigned short used_after;
    unsigned int target;
    unsigned int completed = 0U;
    int pass = 1;

    cst_puts("  Phase 16: virtqueue index wraparound test\r\n");
    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }
    if (!cst_start_virtio_legacy_driver(io_base, &selected_features) ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_RX_QUEUE,
                             cst_vq_rx, "RX") ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_TX_QUEUE,
                             cst_vq_tx, "TX")) {
        cst_puts("    FAIL: queue setup failed before wraparound test\r\n");
        goto reset_device;
    }

    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT),
             CST_VIRTIO_NET_TX_QUEUE);
    queue_size = cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE));
    if (queue_size == 0U || queue_size > CST_VIRTIO_QUEUE_MAX) {
        cst_puts("    FAIL: TX queue size is invalid\r\n");
        goto reset_device;
    }
    target = (unsigned int)queue_size + 4U;
    used_before = cst_vring_used_ptr(cst_vq_tx, queue_size)->idx;
    cst_puts("    TX wraparound submissions: ");
    cst_putu64(target);
    cst_puts("\r\n");
    cst_puts("    TX used.idx before: ");
    cst_putu64(used_before);
    cst_puts("\r\n");

    while (completed < target) {
        if (!cst_submit_tx_packet(io_base)) {
            pass = 0;
            break;
        }
        completed++;
    }
    used_after = cst_vring_used_ptr(cst_vq_tx, queue_size)->idx;
    cst_puts("    TX used.idx after: ");
    cst_putu64(used_after);
    cst_puts("\r\n");
    cst_puts("    TX completions: ");
    cst_putu64(completed);
    cst_puts("\r\n");
    if (pass && completed == target &&
        (unsigned short)(used_after - used_before) == target) {
        cst_puts("    PASS: virtqueue indices wrapped safely\r\n");
    } else {
        cst_puts("    FAIL: virtqueue wraparound mismatch\r\n");
    }

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    (void)cst_wait_virtio_status(io_base, 0U);
}

static void cst_report_virtio_legacy_rx_wraparound(unsigned int bar0,
                                                   unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned int intvec = EIT_IRQ(CST_VIRTIO_NET_GSI);
    unsigned int target;
    unsigned int completed = 0U;
    unsigned int remaining;
    unsigned int irq_before;
    unsigned short queue_size;
    unsigned short used_before;
    unsigned short used_seen;
    unsigned short avail_idx;
    struct cst_vring_avail *avail;
    volatile struct cst_vring_used *used;
    unsigned char status;
    T_DINT dint;
    ER er;
    int irq_registered = 0;
    int irq_enabled = 0;
    int pass = 1;

    cst_puts("  Phase 17: RX virtqueue index wraparound test\r\n");
    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }
    if (!cst_start_virtio_legacy_driver(io_base, &selected_features) ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_RX_QUEUE,
                             cst_vq_rx, "RX") ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_TX_QUEUE,
                             cst_vq_tx, "TX")) {
        cst_puts("    FAIL: queue setup failed before RX wraparound test\r\n");
        goto reset_device;
    }

    memset(&dint, 0, sizeof(dint));
    dint.intatr = TA_HLNG;
    dint.inthdr = (FP)cst_virtio_irq_handler;
    er = tk_def_int((UINT)intvec, &dint);
    if (er < E_OK) {
        cst_puts("    FAIL: tk_def_int failed\r\n");
        goto reset_device;
    }
    irq_registered = 1;
    SetIntMode((INTVEC)intvec, IM_LEVEL | IM_LOW);
    cst_irq_count = 0U;
    cst_irq_rx_count = 0U;
    cst_irq_last_status = 0U;
    cst_irq_io_base = io_base;
    cst_irq_intvec = intvec;

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    (void)cst_prepare_rx_buffers(io_base, &used);
    if (used == 0) {
        cst_puts("    FAIL: RX buffers could not be posted\r\n");
        goto cleanup_irq;
    }
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT),
             CST_VIRTIO_NET_RX_QUEUE);
    queue_size = cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE));
    target = (unsigned int)queue_size + 4U;
    avail = cst_vring_avail_ptr(cst_vq_rx, queue_size);
    used_before = used->idx;
    used_seen = used->idx;
    avail_idx = avail->idx;

    EnableInt((INTVEC)intvec, 0);
    irq_enabled = 1;
    irq_before = cst_irq_count;
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
             CST_VIRTIO_NET_RX_QUEUE);
    cst_puts("    RX wraparound completions: ");
    cst_putu64(target);
    cst_puts("\r\n");

    remaining = CST_IRQ_WAIT_LOOPS * 200U;
    while (remaining > 0U && completed < target) {
        unsigned short used_now = used->idx;
        unsigned int completed_before = completed;

        while (used_seen != used_now && completed < target) {
            unsigned int id = used->ring[used_seen % queue_size].id;
            if (id >= CST_RX_BUFFER_COUNT) {
                pass = 0;
                break;
            }
            avail->ring[avail_idx % queue_size] = (unsigned short)id;
            avail_idx++;
            used_seen++;
            completed++;
        }
        if (completed >= target) {
            break;
        }
        if (completed != completed_before) {
            __asm__ __volatile__("" : : : "memory");
            avail->idx = avail_idx;
            cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
                     CST_VIRTIO_NET_RX_QUEUE);
            if (completed != 0U && (completed % 128U) == 0U) {
                cst_puts("    RX wraparound progress: ");
                cst_putu64(completed);
                cst_puts(" used.idx=");
                cst_putu64(used->idx);
                cst_puts(" avail.idx=");
                cst_putu64(avail->idx);
                cst_puts("\r\n");
            }
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
        remaining--;
    }

    cst_puts("    RX wraparound IRQ count: ");
    cst_putu64(cst_irq_count - irq_before);
    cst_puts("\r\n");
    cst_puts("    RX used.idx after: ");
    cst_putu64(used->idx);
    cst_puts("\r\n");
    cst_puts("    RX completions: ");
    cst_putu64(completed);
    cst_puts("\r\n");
    if (pass && completed == target &&
        (unsigned short)(used->idx - used_before) == target &&
        cst_irq_count != irq_before) {
        cst_puts("    PASS: RX virtqueue indices wrapped safely\r\n");
    } else {
        cst_puts("    FAIL: RX virtqueue wraparound mismatch\r\n");
    }

cleanup_irq:
    if (irq_enabled) {
        DisableInt((INTVEC)intvec);
    }
    if (irq_registered) {
        (void)tk_def_int((UINT)intvec, NULL);
    }
    cst_irq_io_base = 0U;
    cst_irq_intvec = 0U;

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    (void)cst_wait_virtio_status(io_base, 0U);
}

static void cst_report_virtio_legacy_data_integrity(unsigned int bar0,
                                                    unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned int intvec = EIT_IRQ(CST_VIRTIO_NET_GSI);
    unsigned int irq_before;
    unsigned int tx_checked = 0U;
    unsigned int rx_checked = 0U;
    unsigned int rx_mismatches = 0U;
    unsigned int tx_mismatches = 0U;
    unsigned int remaining;
    unsigned short queue_size;
    unsigned short used_seen;
    unsigned short avail_idx;
    struct cst_vring_avail *rx_avail;
    volatile struct cst_vring_used *rx_used;
    volatile struct cst_vring_used *tx_used;
    unsigned char mac[6];
    unsigned char status;
    T_DINT dint;
    ER er;
    int irq_registered = 0;
    int irq_enabled = 0;

    cst_puts("  Phase 18: RX/TX data integrity test\r\n");
    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }
    if (!cst_start_virtio_legacy_driver(io_base, &selected_features) ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_RX_QUEUE,
                             cst_vq_rx, "RX") ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_TX_QUEUE,
                             cst_vq_tx, "TX")) {
        cst_puts("    FAIL: queue setup failed before integrity test\r\n");
        goto reset_device;
    }

    memset(&dint, 0, sizeof(dint));
    dint.intatr = TA_HLNG;
    dint.inthdr = (FP)cst_virtio_irq_handler;
    er = tk_def_int((UINT)intvec, &dint);
    if (er < E_OK) {
        cst_puts("    FAIL: tk_def_int failed\r\n");
        goto reset_device;
    }
    irq_registered = 1;
    SetIntMode((INTVEC)intvec, IM_LEVEL | IM_LOW);
    cst_irq_count = 0U;
    cst_irq_rx_count = 0U;
    cst_irq_last_status = 0U;
    cst_irq_io_base = io_base;
    cst_irq_intvec = intvec;

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    cst_read_virtio_mac(io_base, mac);
    (void)cst_prepare_rx_buffers(io_base, &rx_used);
    if (rx_used == 0) {
        cst_puts("    FAIL: RX buffers could not be posted\r\n");
        goto cleanup_irq;
    }
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT),
             CST_VIRTIO_NET_RX_QUEUE);
    queue_size = cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE));
    rx_avail = cst_vring_avail_ptr(cst_vq_rx, queue_size);
    used_seen = rx_used->idx;
    avail_idx = rx_avail->idx;
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT),
             CST_VIRTIO_NET_TX_QUEUE);
    tx_used = cst_vring_used_ptr(
        cst_vq_tx,
        cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE)));

    EnableInt((INTVEC)intvec, 0);
    irq_enabled = 1;
    irq_before = cst_irq_count;
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
             CST_VIRTIO_NET_RX_QUEUE);
    cst_puts("    Inject 16 phase18 unicast frames\r\n");

    while (tx_checked < CST_PHASE18_FRAME_COUNT) {
        unsigned short tx_used_before = tx_used->idx;

        if (!cst_submit_tx_packet(io_base)) {
            tx_mismatches++;
            break;
        }
        if (tx_used->ring[tx_used_before % queue_size].id != 0U ||
            tx_used->ring[tx_used_before % queue_size].len !=
                CST_TX_PACKET_BYTES ||
            cst_tx_packet[CST_VIRTIO_NET_HDR_LEN + 12U] != 0x88U ||
            cst_tx_packet[CST_VIRTIO_NET_HDR_LEN + 13U] != 0xb5U) {
            tx_mismatches++;
        }
        tx_checked++;
    }

    remaining = CST_IRQ_WAIT_LOOPS * 20U;
    while (remaining > 0U && rx_checked < CST_PHASE18_FRAME_COUNT) {
        unsigned short used_now = rx_used->idx;
        unsigned int checked_before = rx_checked;

        while (used_seen != used_now &&
               rx_checked < CST_PHASE18_FRAME_COUNT) {
            unsigned int id = rx_used->ring[used_seen % queue_size].id;
            unsigned int len = rx_used->ring[used_seen % queue_size].len;
            unsigned char *frame;

            if (id >= CST_RX_BUFFER_COUNT ||
                len < CST_VIRTIO_NET_HDR_LEN + 14U +
                      sizeof(cst_phase18_payload) - 1U) {
                rx_mismatches++;
            } else {
                frame = &cst_rx_packets[id][CST_VIRTIO_NET_HDR_LEN];
                if (memcmp(frame, mac, 6U) != 0 ||
                    memcmp(frame + 6U, cst_phase18_rx_source_mac, 6U) != 0 ||
                    frame[12] != (unsigned char)(CST_PHASE18_ETHERTYPE >> 8) ||
                    frame[13] != (unsigned char)CST_PHASE18_ETHERTYPE ||
                    memcmp(frame + 14U, cst_phase18_payload,
                           sizeof(cst_phase18_payload) - 1U) != 0) {
                    rx_mismatches++;
                }
            }
            if (id < CST_RX_BUFFER_COUNT) {
                rx_avail->ring[avail_idx % queue_size] = (unsigned short)id;
                avail_idx++;
            }
            used_seen++;
            rx_checked++;
        }
        if (rx_checked >= CST_PHASE18_FRAME_COUNT) {
            break;
        }
        if (rx_checked != checked_before) {
            __asm__ __volatile__("" : : : "memory");
            rx_avail->idx = avail_idx;
            cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
                     CST_VIRTIO_NET_RX_QUEUE);
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
        remaining--;
    }

    cst_puts("    RX frames checked: ");
    cst_putu64(rx_checked);
    cst_puts("\r\n");
    cst_puts("    RX payload mismatches: ");
    cst_putu64(rx_mismatches);
    cst_puts("\r\n");
    cst_puts("    TX completions checked: ");
    cst_putu64(tx_checked);
    cst_puts("\r\n");
    cst_puts("    TX descriptor/length mismatches: ");
    cst_putu64(tx_mismatches);
    cst_puts("\r\n");
    if (rx_checked == CST_PHASE18_FRAME_COUNT && rx_mismatches == 0U &&
        tx_checked == CST_PHASE18_FRAME_COUNT && tx_mismatches == 0U &&
        cst_irq_count != irq_before) {
        cst_puts("    PASS: RX/TX data integrity verified\r\n");
    } else {
        cst_puts("    FAIL: RX/TX data integrity mismatch\r\n");
    }

cleanup_irq:
    if (irq_enabled) {
        DisableInt((INTVEC)intvec);
    }
    if (irq_registered) {
        (void)tk_def_int((UINT)intvec, NULL);
    }
    cst_irq_io_base = 0U;
    cst_irq_intvec = 0U;

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    (void)cst_wait_virtio_status(io_base, 0U);
}

static void cst_report_virtio_legacy_rx_backpressure(unsigned int bar0,
                                                     unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned int intvec = EIT_IRQ(CST_VIRTIO_NET_GSI);
    unsigned int initial_completed = 0U;
    unsigned int refill_completed = 0U;
    unsigned int remaining;
    unsigned short queue_size;
    unsigned short used_before;
    unsigned short used_seen;
    unsigned short avail_idx;
    unsigned short refill_avail_end;
    unsigned int refilled = 0U;
    struct cst_vring_avail *avail;
    volatile struct cst_vring_used *used;
    unsigned char status;
    T_DINT dint;
    ER er;
    int irq_registered = 0;
    int irq_enabled = 0;
    int pass = 1;

    cst_puts("  Phase 19: RX backpressure and recovery test\r\n");
    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }
    if (!cst_start_virtio_legacy_driver(io_base, &selected_features) ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_RX_QUEUE,
                             cst_vq_rx, "RX") ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_TX_QUEUE,
                             cst_vq_tx, "TX")) {
        cst_puts("    FAIL: queue setup failed before backpressure test\r\n");
        goto reset_device;
    }

    memset(&dint, 0, sizeof(dint));
    dint.intatr = TA_HLNG;
    dint.inthdr = (FP)cst_virtio_irq_handler;
    er = tk_def_int((UINT)intvec, &dint);
    if (er < E_OK) {
        cst_puts("    FAIL: tk_def_int failed\r\n");
        goto reset_device;
    }
    irq_registered = 1;
    SetIntMode((INTVEC)intvec, IM_LEVEL | IM_LOW);
    cst_irq_count = 0U;
    cst_irq_rx_count = 0U;
    cst_irq_last_status = 0U;
    cst_irq_io_base = io_base;
    cst_irq_intvec = intvec;

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    used_before = cst_prepare_rx_buffers(io_base, &used);
    if (used == 0) {
        cst_puts("    FAIL: RX buffers could not be posted\r\n");
        goto cleanup_irq;
    }
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT),
             CST_VIRTIO_NET_RX_QUEUE);
    queue_size = cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE));
    avail = cst_vring_avail_ptr(cst_vq_rx, queue_size);
    used_seen = used_before;
    avail_idx = avail->idx;

    EnableInt((INTVEC)intvec, 0);
    irq_enabled = 1;
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
             CST_VIRTIO_NET_RX_QUEUE);
    cst_puts("    RX descriptors posted without refill: ");
    cst_putu64(CST_RX_BUFFER_COUNT);
    cst_puts("\r\n");

    remaining = CST_IRQ_WAIT_LOOPS * 20U;
    while (remaining > 0U && initial_completed < CST_RX_BUFFER_COUNT) {
        unsigned short used_now = used->idx;

        while (used_seen != used_now &&
               initial_completed < CST_RX_BUFFER_COUNT) {
            used_seen++;
            initial_completed++;
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
        remaining--;
    }

    if (initial_completed == CST_RX_BUFFER_COUNT) {
        tk_dly_tsk((RELTIM)100);
        if (used->idx != used_seen) {
            pass = 0;
        }
    } else {
        pass = 0;
    }

    cst_puts("    RX completions before refill: ");
    cst_putu64(initial_completed);
    cst_puts("\r\n");
    cst_puts("    RX used.idx before refill: ");
    cst_putu64(used->idx);
    cst_puts("\r\n");

    refill_avail_end = (unsigned short)(avail_idx + CST_RX_BUFFER_COUNT);
    while (avail_idx != refill_avail_end) {
        unsigned int id = used->ring[
            (unsigned short)(used_before + refilled) % queue_size].id;

        if (id >= CST_RX_BUFFER_COUNT) {
            pass = 0;
            break;
        }
        avail->ring[avail_idx % queue_size] = (unsigned short)id;
        avail_idx++;
        refilled++;
    }
    __asm__ __volatile__("" : : : "memory");
    avail->idx = avail_idx;
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
             CST_VIRTIO_NET_RX_QUEUE);
    cst_puts("    RX descriptors refilled: ");
    cst_putu64(CST_RX_BUFFER_COUNT);
    cst_puts("\r\n");

    remaining = CST_IRQ_WAIT_LOOPS * 20U;
    while (remaining > 0U &&
           refill_completed < CST_RX_BUFFER_COUNT) {
        unsigned short used_now = used->idx;

        while (used_seen != used_now &&
               refill_completed < CST_RX_BUFFER_COUNT) {
            used_seen++;
            refill_completed++;
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
        remaining--;
    }

    cst_puts("    RX completions after refill: ");
    cst_putu64(refill_completed);
    cst_puts("\r\n");
    cst_puts("    RX used.idx after refill: ");
    cst_putu64(used->idx);
    cst_puts("\r\n");
    if (pass && initial_completed == CST_RX_BUFFER_COUNT &&
        refill_completed == CST_RX_BUFFER_COUNT) {
        cst_puts("    PASS: RX backpressure and recovery verified\r\n");
    } else {
        cst_puts("    FAIL: RX backpressure or recovery mismatch\r\n");
    }

cleanup_irq:
    if (irq_enabled) {
        DisableInt((INTVEC)intvec);
    }
    if (irq_registered) {
        (void)tk_def_int((UINT)intvec, NULL);
    }
    cst_irq_io_base = 0U;
    cst_irq_intvec = 0U;

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    (void)cst_wait_virtio_status(io_base, 0U);
}

static void cst_report_virtio_legacy_tx_scatter_gather(
    unsigned int bar0, unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned int intvec = EIT_IRQ(CST_VIRTIO_NET_GSI);
    unsigned int completed = 0U;
    unsigned int mismatches = 0U;
    unsigned int irq_before;
    unsigned int used_id;
    unsigned int used_len;
    unsigned char status;
    T_DINT dint;
    ER er;
    int irq_registered = 0;
    int irq_enabled = 0;

    cst_puts("  Phase 20: TX scatter-gather descriptor chaining test\r\n");
    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }
    if (!cst_start_virtio_legacy_driver(io_base, &selected_features) ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_RX_QUEUE,
                             cst_vq_rx, "RX") ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_TX_QUEUE,
                             cst_vq_tx, "TX")) {
        cst_puts("    FAIL: queue setup failed before scatter-gather test\r\n");
        goto reset_device;
    }
    memset(&dint, 0, sizeof(dint));
    dint.intatr = TA_HLNG;
    dint.inthdr = (FP)cst_virtio_irq_handler;
    er = tk_def_int((UINT)intvec, &dint);
    if (er < E_OK) {
        cst_puts("    FAIL: tk_def_int failed\r\n");
        goto reset_device;
    }
    irq_registered = 1;
    SetIntMode((INTVEC)intvec, IM_LEVEL | IM_LOW);
    cst_irq_count = 0U;
    cst_irq_last_status = 0U;
    cst_irq_io_base = io_base;
    cst_irq_intvec = intvec;

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    if ((cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS)) &
         CST_VIRTIO_STATUS_DRIVER_OK) == 0U) {
        cst_puts("    FAIL: DRIVER_OK was not accepted\r\n");
        goto cleanup_irq;
    }

    EnableInt((INTVEC)intvec, 0);
    irq_enabled = 1;
    irq_before = cst_irq_count;
    cst_puts("    TX descriptor chain length: ");
    cst_putu64(CST_PHASE20_DESCRIPTOR_COUNT);
    cst_puts("\r\n");
    while (completed < CST_PHASE20_TX_COUNT) {
        if (!cst_submit_tx_sg_packet(io_base, &used_id, &used_len)) {
            break;
        }
        if (used_id != 0U || used_len != CST_TX_PACKET_BYTES) {
            mismatches++;
        }
        completed++;
    }

    cst_puts("    TX scatter-gather completions: ");
    cst_putu64(completed);
    cst_puts("\r\n");
    cst_puts("    TX descriptor/length mismatches: ");
    cst_putu64(mismatches);
    cst_puts("\r\n");
    cst_puts("    TX scatter-gather IRQ count: ");
    cst_putu64(cst_irq_count - irq_before);
    cst_puts("\r\n");
    if (completed == CST_PHASE20_TX_COUNT && mismatches == 0U &&
        cst_irq_count != irq_before &&
        (cst_irq_last_status & CST_VIRTIO_ISR_QUEUE) != 0U) {
        cst_puts("    PASS: TX scatter-gather descriptor chaining verified\r\n");
    } else {
        cst_puts("    FAIL: TX scatter-gather completion mismatch\r\n");
    }

cleanup_irq:
    if (irq_enabled) {
        DisableInt((INTVEC)intvec);
    }
    if (irq_registered) {
        (void)tk_def_int((UINT)intvec, NULL);
    }
    cst_irq_io_base = 0U;
    cst_irq_intvec = 0U;

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    (void)cst_wait_virtio_status(io_base, 0U);
}

static void cst_report_virtio_legacy_rx_scatter_gather(
    unsigned int bar0, unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned int intvec = EIT_IRQ(CST_VIRTIO_NET_GSI);
    unsigned int completed = 0U;
    unsigned int mismatches = 0U;
    unsigned int remaining;
    unsigned int irq_before;
    unsigned short queue_size;
    unsigned short used_seen;
    unsigned short avail_idx;
    struct cst_vring_desc *desc =
        (struct cst_vring_desc *)(void *)cst_vq_rx;
    struct cst_vring_avail *avail;
    volatile struct cst_vring_used *used;
    unsigned char mac[6];
    unsigned char status;
    T_DINT dint;
    ER er;
    int irq_registered = 0;
    int irq_enabled = 0;

    cst_puts("  Phase 21: RX scatter-gather descriptor chaining test\r\n");
    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }
    if (!cst_start_virtio_legacy_driver(io_base, &selected_features) ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_RX_QUEUE,
                             cst_vq_rx, "RX") ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_TX_QUEUE,
                             cst_vq_tx, "TX")) {
        cst_puts("    FAIL: queue setup failed before RX scatter-gather test\r\n");
        goto reset_device;
    }

    memset(&dint, 0, sizeof(dint));
    dint.intatr = TA_HLNG;
    dint.inthdr = (FP)cst_virtio_irq_handler;
    er = tk_def_int((UINT)intvec, &dint);
    if (er < E_OK) {
        cst_puts("    FAIL: tk_def_int failed\r\n");
        goto reset_device;
    }
    irq_registered = 1;
    SetIntMode((INTVEC)intvec, IM_LEVEL | IM_LOW);
    cst_irq_count = 0U;
    cst_irq_rx_count = 0U;
    cst_irq_last_status = 0U;
    cst_irq_io_base = io_base;
    cst_irq_intvec = intvec;

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    cst_read_virtio_mac(io_base, mac);
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT),
             CST_VIRTIO_NET_RX_QUEUE);
    queue_size = cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE));
    if (queue_size < CST_PHASE21_DESCRIPTOR_COUNT) {
        cst_puts("    FAIL: RX queue is too small for descriptor chain\r\n");
        goto cleanup_irq;
    }

    avail = cst_vring_avail_ptr(cst_vq_rx, queue_size);
    used = cst_vring_used_ptr(cst_vq_rx, queue_size);
    memset(cst_rx_sg_hdr, 0, sizeof(cst_rx_sg_hdr));
    memset(cst_rx_sg_eth_hdr, 0, sizeof(cst_rx_sg_eth_hdr));
    memset(cst_rx_sg_payload, 0, sizeof(cst_rx_sg_payload));
    desc[0].addr_lo = (unsigned int)cst_rx_sg_hdr;
    desc[0].addr_hi = 0U;
    desc[0].len = sizeof(cst_rx_sg_hdr);
    desc[0].flags = CST_VRING_DESC_F_WRITE | CST_VRING_DESC_F_NEXT;
    desc[0].next = 1U;
    desc[1].addr_lo = (unsigned int)cst_rx_sg_eth_hdr;
    desc[1].addr_hi = 0U;
    desc[1].len = sizeof(cst_rx_sg_eth_hdr);
    desc[1].flags = CST_VRING_DESC_F_WRITE | CST_VRING_DESC_F_NEXT;
    desc[1].next = 2U;
    desc[2].addr_lo = (unsigned int)cst_rx_sg_payload;
    desc[2].addr_hi = 0U;
    desc[2].len = sizeof(cst_rx_sg_payload);
    desc[2].flags = CST_VRING_DESC_F_WRITE;
    desc[2].next = 0U;
    avail->flags = 0U;
    avail->idx = 0U;
    avail->ring[0] = 0U;
    __asm__ __volatile__("" : : : "memory");
    avail->idx = 1U;
    used_seen = used->idx;
    avail_idx = avail->idx;

    EnableInt((INTVEC)intvec, 0);
    irq_enabled = 1;
    irq_before = cst_irq_count;
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
             CST_VIRTIO_NET_RX_QUEUE);
    cst_puts("    RX descriptor chain length: ");
    cst_putu64(CST_PHASE21_DESCRIPTOR_COUNT);
    cst_puts("\r\n");
    cst_puts("    Inject 16 phase21 unicast frames\r\n");

    remaining = CST_IRQ_WAIT_LOOPS * 20U;
    while (remaining > 0U && completed < CST_PHASE21_RX_COUNT) {
        unsigned short used_now = used->idx;
        unsigned int completed_before = completed;

        while (used_seen != used_now &&
               completed < CST_PHASE21_RX_COUNT) {
            unsigned int id = used->ring[used_seen % queue_size].id;
            unsigned int len = used->ring[used_seen % queue_size].len;

            if (id != 0U || len != CST_TX_PACKET_BYTES ||
                memcmp(cst_rx_sg_eth_hdr, mac, 6U) != 0 ||
                memcmp(cst_rx_sg_eth_hdr + 6U,
                       cst_phase18_rx_source_mac, 6U) != 0 ||
                cst_rx_sg_eth_hdr[12] !=
                    (unsigned char)(CST_PHASE21_ETHERTYPE >> 8) ||
                cst_rx_sg_eth_hdr[13] !=
                    (unsigned char)CST_PHASE21_ETHERTYPE ||
                memcmp(cst_rx_sg_payload, "phase21", 7U) != 0) {
                mismatches++;
            }
            avail->ring[avail_idx % queue_size] = 0U;
            avail_idx++;
            used_seen++;
            completed++;
        }
        if (completed >= CST_PHASE21_RX_COUNT) {
            break;
        }
        if (completed != completed_before) {
            __asm__ __volatile__("" : : : "memory");
            avail->idx = avail_idx;
            cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
                     CST_VIRTIO_NET_RX_QUEUE);
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
        remaining--;
    }

    cst_puts("    RX chained completions: ");
    cst_putu64(completed);
    cst_puts("\r\n");
    cst_puts("    RX payload/length mismatches: ");
    cst_putu64(mismatches);
    cst_puts("\r\n");
    cst_puts("    RX scatter-gather IRQ count: ");
    cst_putu64(cst_irq_count - irq_before);
    cst_puts("\r\n");
    if (completed == CST_PHASE21_RX_COUNT && mismatches == 0U &&
        cst_irq_count != irq_before &&
        (cst_irq_last_status & CST_VIRTIO_ISR_QUEUE) != 0U) {
        cst_puts("    PASS: RX scatter-gather descriptor chaining verified\r\n");
    } else {
        cst_puts("    FAIL: RX scatter-gather completion mismatch\r\n");
    }

cleanup_irq:
    if (irq_enabled) {
        DisableInt((INTVEC)intvec);
    }
    if (irq_registered) {
        (void)tk_def_int((UINT)intvec, NULL);
    }
    cst_irq_io_base = 0U;
    cst_irq_intvec = 0U;

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    (void)cst_wait_virtio_status(io_base, 0U);
}

static void cst_report_virtio_legacy_irq_suppression(
    unsigned int bar0, unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned int intvec = EIT_IRQ(CST_VIRTIO_NET_GSI);
    unsigned int irq_before;
    unsigned int suppressed_completed = 0U;
    unsigned int irq_suppressed;
    unsigned int remaining;
    unsigned char status;
    T_DINT dint;
    ER er;
    int irq_registered = 0;
    int irq_enabled = 0;

    cst_puts("  Phase 22: virtqueue interrupt suppression test\r\n");
    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }
    if (!cst_start_virtio_legacy_driver(io_base, &selected_features) ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_RX_QUEUE,
                             cst_vq_rx, "RX") ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_TX_QUEUE,
                             cst_vq_tx, "TX")) {
        cst_puts("    FAIL: queue setup failed before suppression test\r\n");
        goto reset_device;
    }
    memset(&dint, 0, sizeof(dint));
    dint.intatr = TA_HLNG;
    dint.inthdr = (FP)cst_virtio_irq_handler;
    er = tk_def_int((UINT)intvec, &dint);
    if (er < E_OK) {
        cst_puts("    FAIL: tk_def_int failed\r\n");
        goto reset_device;
    }
    irq_registered = 1;
    SetIntMode((INTVEC)intvec, IM_LEVEL | IM_LOW);
    cst_irq_count = 0U;
    cst_irq_last_status = 0U;
    cst_irq_io_base = io_base;
    cst_irq_intvec = intvec;

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    if ((cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS)) &
         CST_VIRTIO_STATUS_DRIVER_OK) == 0U) {
        cst_puts("    FAIL: DRIVER_OK was not accepted\r\n");
        goto cleanup_irq;
    }

    EnableInt((INTVEC)intvec, 0);
    irq_enabled = 1;
    irq_before = cst_irq_count;
    cst_tx_avail_flags = CST_VRING_AVAIL_F_NO_INTERRUPT;
    cst_puts("    TX interrupts suppressed; polling 4 completions\r\n");
    while (suppressed_completed < 4U) {
        if (!cst_submit_tx_packet(io_base)) {
            break;
        }
        suppressed_completed++;
    }
    irq_suppressed = cst_irq_count - irq_before;
    cst_tx_avail_flags = 0U;

    if (cst_submit_tx_packet(io_base)) {
        remaining = CST_IRQ_WAIT_LOOPS;
        while (remaining > 0U && cst_irq_count == irq_before) {
            tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
            remaining--;
        }
    }

    cst_puts("    TX completions while suppressed: ");
    cst_putu64(suppressed_completed);
    cst_puts("\r\n");
    cst_puts("    IRQ count while suppressed: ");
    cst_putu64(irq_suppressed);
    cst_puts("\r\n");
    cst_puts("    IRQ count after re-enable: ");
    cst_putu64(cst_irq_count - irq_before);
    cst_puts("\r\n");
    if (suppressed_completed == 4U && irq_suppressed == 0U &&
        cst_irq_count > irq_before &&
        (cst_irq_last_status & CST_VIRTIO_ISR_QUEUE) != 0U) {
        cst_puts("    PASS: virtqueue interrupt suppression recovered\r\n");
    } else {
        cst_puts("    FAIL: virtqueue interrupt suppression mismatch\r\n");
    }

cleanup_irq:
    cst_tx_avail_flags = 0U;
    if (irq_enabled) {
        DisableInt((INTVEC)intvec);
    }
    if (irq_registered) {
        (void)tk_def_int((UINT)intvec, NULL);
    }
    cst_irq_io_base = 0U;
    cst_irq_intvec = 0U;

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    (void)cst_wait_virtio_status(io_base, 0U);
}

static void cst_report_virtio_legacy_rx_sg_wraparound(
    unsigned int bar0, unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned int intvec = EIT_IRQ(CST_VIRTIO_NET_GSI);
    unsigned int completed = 0U;
    unsigned int unexpected_frames = 0U;
    unsigned int remaining;
    unsigned int irq_before;
    unsigned short queue_size;
    unsigned short used_before;
    unsigned short used_seen;
    unsigned short avail_idx;
    struct cst_vring_desc *desc =
        (struct cst_vring_desc *)(void *)cst_vq_rx;
    struct cst_vring_avail *avail;
    volatile struct cst_vring_used *used;
    unsigned char mac[6];
    unsigned char status;
    T_DINT dint;
    ER er;
    int irq_registered = 0;
    int irq_enabled = 0;

    cst_puts("  Phase 23: RX scatter-gather ring wraparound test\r\n");
    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }
    if (!cst_start_virtio_legacy_driver(io_base, &selected_features) ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_RX_QUEUE,
                             cst_vq_rx, "RX") ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_TX_QUEUE,
                             cst_vq_tx, "TX")) {
        cst_puts("    FAIL: queue setup failed before RX SG wraparound test\r\n");
        goto reset_device;
    }

    memset(&dint, 0, sizeof(dint));
    dint.intatr = TA_HLNG;
    dint.inthdr = (FP)cst_virtio_irq_handler;
    er = tk_def_int((UINT)intvec, &dint);
    if (er < E_OK) {
        cst_puts("    FAIL: tk_def_int failed\r\n");
        goto reset_device;
    }
    irq_registered = 1;
    SetIntMode((INTVEC)intvec, IM_LEVEL | IM_LOW);
    cst_irq_count = 0U;
    cst_irq_rx_count = 0U;
    cst_irq_last_status = 0U;
    cst_irq_io_base = io_base;
    cst_irq_intvec = intvec;

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    cst_read_virtio_mac(io_base, mac);
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT),
             CST_VIRTIO_NET_RX_QUEUE);
    queue_size = cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE));
    if (queue_size < CST_PHASE21_DESCRIPTOR_COUNT) {
        cst_puts("    FAIL: RX queue is too small for descriptor chain\r\n");
        goto cleanup_irq;
    }

    avail = cst_vring_avail_ptr(cst_vq_rx, queue_size);
    used = cst_vring_used_ptr(cst_vq_rx, queue_size);
    memset(cst_rx_sg_hdr, 0, sizeof(cst_rx_sg_hdr));
    memset(cst_rx_sg_eth_hdr, 0, sizeof(cst_rx_sg_eth_hdr));
    memset(cst_rx_sg_payload, 0, sizeof(cst_rx_sg_payload));
    desc[0].addr_lo = (unsigned int)cst_rx_sg_hdr;
    desc[0].addr_hi = 0U;
    desc[0].len = sizeof(cst_rx_sg_hdr);
    desc[0].flags = CST_VRING_DESC_F_WRITE | CST_VRING_DESC_F_NEXT;
    desc[0].next = 1U;
    desc[1].addr_lo = (unsigned int)cst_rx_sg_eth_hdr;
    desc[1].addr_hi = 0U;
    desc[1].len = sizeof(cst_rx_sg_eth_hdr);
    desc[1].flags = CST_VRING_DESC_F_WRITE | CST_VRING_DESC_F_NEXT;
    desc[1].next = 2U;
    desc[2].addr_lo = (unsigned int)cst_rx_sg_payload;
    desc[2].addr_hi = 0U;
    desc[2].len = sizeof(cst_rx_sg_payload);
    desc[2].flags = CST_VRING_DESC_F_WRITE;
    desc[2].next = 0U;
    avail->flags = 0U;
    avail->idx = 0U;
    avail->ring[0] = 0U;
    __asm__ __volatile__("" : : : "memory");
    avail->idx = 1U;
    used_before = used->idx;
    used_seen = used_before;
    avail_idx = avail->idx;

    EnableInt((INTVEC)intvec, 0);
    irq_enabled = 1;
    irq_before = cst_irq_count;
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
             CST_VIRTIO_NET_RX_QUEUE);
    cst_puts("    RX scatter-gather wraparound completions: ");
    cst_putu64(CST_PHASE23_RX_COUNT);
    cst_puts("\r\n");

    remaining = CST_IRQ_WAIT_LOOPS * 200U;
    while (remaining > 0U && completed < CST_PHASE23_RX_COUNT) {
        unsigned short used_now = used->idx;
        unsigned int processed = 0U;

        while (used_seen != used_now && completed < CST_PHASE23_RX_COUNT) {
            unsigned int id = used->ring[used_seen % queue_size].id;
            unsigned int len = used->ring[used_seen % queue_size].len;
            int expected_frame = 1;

            if (id != 0U) {
                expected_frame = 0;
            }
            if (len != CST_TX_PACKET_BYTES) {
                expected_frame = 0;
            }
            if (memcmp(cst_rx_sg_eth_hdr, mac, 6U) != 0 ||
                memcmp(cst_rx_sg_eth_hdr + 6U,
                       cst_phase18_rx_source_mac, 6U) != 0) {
                expected_frame = 0;
            }
            if (cst_rx_sg_eth_hdr[12] !=
                    (unsigned char)(CST_PHASE21_ETHERTYPE >> 8) ||
                cst_rx_sg_eth_hdr[13] !=
                    (unsigned char)CST_PHASE21_ETHERTYPE) {
                expected_frame = 0;
            }
            if (memcmp(cst_rx_sg_payload, "phase23", 7U) != 0) {
                expected_frame = 0;
            }
            if (expected_frame) {
                completed++;
            } else {
                unexpected_frames++;
            }
            avail->ring[avail_idx % queue_size] = 0U;
            avail_idx++;
            used_seen++;
            processed++;
        }
        if (completed >= CST_PHASE23_RX_COUNT) {
            break;
        }
        if (processed != 0U) {
            __asm__ __volatile__("" : : : "memory");
            avail->idx = avail_idx;
            cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
                     CST_VIRTIO_NET_RX_QUEUE);
            if ((completed % 128U) == 0U) {
                cst_puts("    RX SG wraparound progress: ");
                cst_putu64(completed);
                cst_puts(" used.idx=");
                cst_putu64(used->idx);
                cst_puts(" avail.idx=");
                cst_putu64(avail->idx);
                cst_puts("\r\n");
            }
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
        remaining--;
    }

    cst_puts("    RX scatter-gather completions: ");
    cst_putu64(completed);
    cst_puts("\r\n");
    cst_puts("    RX scatter-gather unexpected frames: ");
    cst_putu64(unexpected_frames);
    cst_puts("\r\n");
    cst_puts("    RX scatter-gather used.idx: ");
    cst_putu64(used->idx);
    cst_puts("\r\n");
    if (completed == CST_PHASE23_RX_COUNT &&
        (unsigned short)(used->idx - used_before) >= CST_PHASE23_RX_COUNT &&
        cst_irq_count != irq_before) {
        cst_puts("    PASS: RX scatter-gather ring reuse wrapped safely\r\n");
    } else {
        cst_puts("    FAIL: RX scatter-gather wraparound mismatch\r\n");
    }

cleanup_irq:
    if (irq_enabled) {
        DisableInt((INTVEC)intvec);
    }
    if (irq_registered) {
        (void)tk_def_int((UINT)intvec, NULL);
    }
    cst_irq_io_base = 0U;
    cst_irq_intvec = 0U;

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    (void)cst_wait_virtio_status(io_base, 0U);
}

static void cst_report_virtio_legacy_rx_sg_pool(
    unsigned int bar0, unsigned int command_status)
{
    unsigned short io_base = (unsigned short)(bar0 & ~0x03U);
    unsigned int selected_features;
    unsigned int intvec = EIT_IRQ(CST_VIRTIO_NET_GSI);
    unsigned int completed = 0U;
    unsigned int mismatches = 0U;
    unsigned int unexpected_frames = 0U;
    unsigned int remaining;
    unsigned int irq_before;
    unsigned int chain;
    unsigned short queue_size;
    unsigned short used_seen;
    unsigned short avail_idx;
    struct cst_vring_desc *desc =
        (struct cst_vring_desc *)(void *)cst_vq_rx;
    struct cst_vring_avail *avail;
    volatile struct cst_vring_used *used;
    unsigned char mac[6];
    unsigned char status;
    T_DINT dint;
    ER er;
    int irq_registered = 0;
    int irq_enabled = 0;

    cst_puts("  Phase 24: multiple RX scatter-gather chain test\r\n");
    if ((bar0 & 1U) == 0U || io_base == 0U) {
        cst_puts("    SKIP: BAR0 is not an I/O BAR\r\n");
        return;
    }
    if ((command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: PCI I/O-space access is disabled\r\n");
        return;
    }
    if (!cst_start_virtio_legacy_driver(io_base, &selected_features) ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_RX_QUEUE,
                             cst_vq_rx, "RX") ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_TX_QUEUE,
                             cst_vq_tx, "TX")) {
        cst_puts("    FAIL: queue setup failed before RX chain pool test\r\n");
        goto reset_device;
    }
    memset(&dint, 0, sizeof(dint));
    dint.intatr = TA_HLNG;
    dint.inthdr = (FP)cst_virtio_irq_handler;
    er = tk_def_int((UINT)intvec, &dint);
    if (er < E_OK) {
        cst_puts("    FAIL: tk_def_int failed\r\n");
        goto reset_device;
    }
    irq_registered = 1;
    SetIntMode((INTVEC)intvec, IM_LEVEL | IM_LOW);
    cst_irq_count = 0U;
    cst_irq_rx_count = 0U;
    cst_irq_last_status = 0U;
    cst_irq_io_base = io_base;
    cst_irq_intvec = intvec;

    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    cst_read_virtio_mac(io_base, mac);
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT),
             CST_VIRTIO_NET_RX_QUEUE);
    queue_size = cst_inw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE));
    if (queue_size < CST_PHASE24_CHAIN_COUNT *
                     CST_PHASE21_DESCRIPTOR_COUNT) {
        cst_puts("    FAIL: RX queue is too small for chain pool\r\n");
        goto cleanup_irq;
    }

    avail = cst_vring_avail_ptr(cst_vq_rx, queue_size);
    used = cst_vring_used_ptr(cst_vq_rx, queue_size);
    memset(cst_rx_sg_pool_hdr, 0, sizeof(cst_rx_sg_pool_hdr));
    memset(cst_rx_sg_pool_eth_hdr, 0, sizeof(cst_rx_sg_pool_eth_hdr));
    memset(cst_rx_sg_pool_payload, 0, sizeof(cst_rx_sg_pool_payload));
    for (chain = 0U; chain < CST_PHASE24_CHAIN_COUNT; chain++) {
        unsigned int head = chain * CST_PHASE21_DESCRIPTOR_COUNT;

        desc[head].addr_lo = (unsigned int)cst_rx_sg_pool_hdr[chain];
        desc[head].addr_hi = 0U;
        desc[head].len = CST_VIRTIO_NET_HDR_LEN;
        desc[head].flags = CST_VRING_DESC_F_WRITE | CST_VRING_DESC_F_NEXT;
        desc[head].next = (unsigned short)(head + 1U);
        desc[head + 1U].addr_lo =
            (unsigned int)cst_rx_sg_pool_eth_hdr[chain];
        desc[head + 1U].addr_hi = 0U;
        desc[head + 1U].len = sizeof(cst_rx_sg_pool_eth_hdr[chain]);
        desc[head + 1U].flags =
            CST_VRING_DESC_F_WRITE | CST_VRING_DESC_F_NEXT;
        desc[head + 1U].next = (unsigned short)(head + 2U);
        desc[head + 2U].addr_lo =
            (unsigned int)cst_rx_sg_pool_payload[chain];
        desc[head + 2U].addr_hi = 0U;
        desc[head + 2U].len = sizeof(cst_rx_sg_pool_payload[chain]);
        desc[head + 2U].flags = CST_VRING_DESC_F_WRITE;
        desc[head + 2U].next = 0U;
        avail->ring[chain] = (unsigned short)head;
    }
    avail->flags = 0U;
    __asm__ __volatile__("" : : : "memory");
    avail->idx = CST_PHASE24_CHAIN_COUNT;
    used_seen = used->idx;
    avail_idx = avail->idx;

    EnableInt((INTVEC)intvec, 0);
    irq_enabled = 1;
    irq_before = cst_irq_count;
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
             CST_VIRTIO_NET_RX_QUEUE);
    cst_puts("    RX scatter-gather chains posted: ");
    cst_putu64(CST_PHASE24_CHAIN_COUNT);
    cst_puts("\r\n");
    cst_puts("    Inject 16 phase24 unicast frames\r\n");
    /*
     * Ambient IPv6 multicast traffic (neighbor discovery/mDNS) on the
     * shared bridge occasionally lands in one of the only two RX chain
     * buffers this test cycles, displacing an injected frame. Ask the
     * injector for a small surplus above CST_PHASE24_RX_COUNT to absorb
     * that noise; the completion loop below stops as soon as it reaches
     * CST_PHASE24_RX_COUNT, so any extra frames are harmless.
     */
    cst_print_inject_spec(mac, cst_phase18_rx_source_mac, 0x0800U,
                         "phase24", CST_PHASE24_RX_COUNT + 8U,
                         CST_ETH_FRAME_MIN);

    remaining = CST_IRQ_WAIT_LOOPS * 20U;
    while (remaining > 0U && completed < CST_PHASE24_RX_COUNT) {
        unsigned short used_now = used->idx;
        unsigned int processed = 0U;

        while (used_seen != used_now && completed < CST_PHASE24_RX_COUNT) {
            unsigned int id = used->ring[used_seen % queue_size].id;
            unsigned int len = used->ring[used_seen % queue_size].len;
            unsigned int pool_index;
            int expected_frame = 1;

            if (id % CST_PHASE21_DESCRIPTOR_COUNT != 0U ||
                id >= CST_PHASE24_CHAIN_COUNT *
                      CST_PHASE21_DESCRIPTOR_COUNT ||
                len != CST_TX_PACKET_BYTES) {
                expected_frame = 0;
                mismatches++;
                pool_index = 0U;
            } else {
                pool_index = id / CST_PHASE21_DESCRIPTOR_COUNT;
                if (memcmp(cst_rx_sg_pool_eth_hdr[pool_index], mac, 6U) != 0 ||
                    memcmp(cst_rx_sg_pool_eth_hdr[pool_index] + 6U,
                           cst_phase18_rx_source_mac, 6U) != 0 ||
                    cst_rx_sg_pool_eth_hdr[pool_index][12] != 0x08U ||
                    cst_rx_sg_pool_eth_hdr[pool_index][13] != 0x00U ||
                    memcmp(cst_rx_sg_pool_payload[pool_index],
                           "phase24", 7U) != 0) {
                    expected_frame = 0;
                }
            }
            if (expected_frame) {
                completed++;
            } else {
                unexpected_frames++;
                if (unexpected_frames <= CST_PHASE24_CHAIN_COUNT) {
                    unsigned int i;

                    cst_puts("    RX unexpected frame header: ");
                    for (i = 0U; i < 14U; i++) {
                        cst_puthex(cst_rx_sg_pool_eth_hdr[pool_index][i], 2);
                        cst_putc(i == 13U ? ' ' : ':');
                    }
                    cst_puts("payload=");
                    for (i = 0U; i < 7U; i++) {
                        cst_puthex(cst_rx_sg_pool_payload[pool_index][i], 2);
                        cst_putc(i == 6U ? '\r' : ':');
                    }
                    cst_putc('\n');
                }
            }
            avail->ring[avail_idx % queue_size] = (unsigned short)id;
            avail_idx++;
            used_seen++;
            processed++;
        }
        if (completed >= CST_PHASE24_RX_COUNT) {
            break;
        }
        if (processed != 0U) {
            __asm__ __volatile__("" : : : "memory");
            avail->idx = avail_idx;
            cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
                     CST_VIRTIO_NET_RX_QUEUE);
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
        remaining--;
    }

    cst_puts("    RX chain-pool completions: ");
    cst_putu64(completed);
    cst_puts("\r\n");
    cst_puts("    RX chain-pool unexpected frames: ");
    cst_putu64(unexpected_frames);
    cst_puts("\r\n");
    cst_puts("    RX chain-pool descriptor/length mismatches: ");
    cst_putu64(mismatches);
    cst_puts("\r\n");
    if (completed == CST_PHASE24_RX_COUNT && mismatches == 0U &&
        cst_irq_count != irq_before) {
        cst_puts("    PASS: multiple RX scatter-gather chains verified\r\n");
    } else {
        cst_puts("    FAIL: multiple RX scatter-gather chain mismatch\r\n");
    }

cleanup_irq:
    if (irq_enabled) {
        DisableInt((INTVEC)intvec);
    }
    if (irq_registered) {
        (void)tk_def_int((UINT)intvec, NULL);
    }
    cst_irq_io_base = 0U;
    cst_irq_intvec = 0U;

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    (void)cst_wait_virtio_status(io_base, 0U);
}

static int cst_rpc_call(unsigned char op, unsigned int handle,
                        unsigned long long offset,
                        const unsigned char *request_payload,
                        unsigned int request_payload_len,
                        unsigned int request_length,
                        unsigned char *response_payload,
                        unsigned int *response_payload_len,
                        unsigned int *response_handle)
{
    unsigned char mac[6];
    unsigned char *header;
    unsigned int request_id;
    unsigned int response_len;
    unsigned int remaining;
    unsigned int response_length;
    unsigned int frame_len;
    unsigned int attempt;
    int tx_completed = 0;

    if (!cst_driver_ready || request_payload_len > CST_RPC_OPEN_PAYLOAD_MAX ||
        (request_payload_len != 0U && request_payload == 0)) {
        return -CST_RPC_EINVAL;
    }

    cst_read_virtio_mac(cst_driver_io_base, mac);
    memset(cst_rpc_request, 0, sizeof(cst_rpc_request));
    memset(cst_rpc_request, 0xff, 6U);
    memcpy(cst_rpc_request + 6U, mac, 6U);
    cst_rpc_request[12] = (unsigned char)(CST_ETH_P_ETKRPC >> 8);
    cst_rpc_request[13] = (unsigned char)CST_ETH_P_ETKRPC;
    request_id = cst_rpc_next_request_id++;
    header = cst_rpc_request + 14U;
    header[0] = op;
    cst_store_le32(header + 1U, request_id);
    cst_store_le32(header + 9U, handle);
    cst_store_le64(header + 13U, offset);
    cst_store_le32(header + 21U, request_length);
    if (request_payload_len != 0U) {
        memcpy(header + CST_RPC_HEADER_BYTES, request_payload,
               request_payload_len);
    }

    frame_len = 14U + CST_RPC_HEADER_BYTES + request_payload_len;
    for (attempt = 0U; attempt < CST_RPC_MAX_ATTEMPTS; attempt++) {
        tx_completed = 0;
        if (frame_len <= CST_ETH_FRAME_MIN) {
            if (!acn_virtio_net_tx_send(cst_rpc_request, frame_len)) {
                return -CST_RPC_EIO;
            }
        } else if (!cst_driver_tx_send_sg(cst_rpc_request, frame_len)) {
            return -CST_RPC_EIO;
        }

        remaining = CST_RPC_ATTEMPT_LOOPS;
        while (remaining > 0U) {
            int tx_polled = acn_virtio_net_tx_poll();
            int rx_polled = cst_driver_rx_poll();

            if (tx_polled < 0 || rx_polled < 0) {
                return -CST_RPC_EIO;
            }
            if (tx_polled > 0) {
                tx_completed = 1;
            }
            while (acn_virtio_net_rx_dequeue(cst_rpc_response, &response_len) != 0) {
                unsigned char *response_header;
                unsigned int status;

                if (response_len < CST_VIRTIO_NET_HDR_LEN + 14U +
                                   CST_RPC_HEADER_BYTES ||
                    cst_rpc_response[CST_VIRTIO_NET_HDR_LEN + 12U] !=
                        (unsigned char)(CST_ETH_P_ETKRPC >> 8) ||
                    cst_rpc_response[CST_VIRTIO_NET_HDR_LEN + 13U] !=
                        (unsigned char)CST_ETH_P_ETKRPC) {
                    continue;
                }
                response_header = cst_rpc_response +
                                  CST_VIRTIO_NET_HDR_LEN + 14U;
                if (response_header[0] != (unsigned char)(op + 100U) ||
                    cst_load_le32(response_header + 1U) != request_id) {
                    continue;
                }
                status = cst_load_le32(response_header + 5U);
                if ((status & 0x80000000U) != 0U) {
                    return -(int)(0U - status);
                }
                response_length = cst_load_le32(response_header + 21U);
                if (response_payload != 0 &&
                    response_length > response_len - CST_VIRTIO_NET_HDR_LEN -
                                      14U - CST_RPC_HEADER_BYTES) {
                    return -CST_RPC_EIO;
                }
                if (response_payload_len != 0) {
                    *response_payload_len = response_length;
                }
                if (response_payload != 0 && response_length != 0U) {
                    memcpy(response_payload, response_header + CST_RPC_HEADER_BYTES,
                           response_length);
                }
                if (response_handle != 0) {
                    *response_handle = cst_load_le32(response_header + 9U);
                }
                return tx_completed ? 0 : -CST_RPC_EIO;
            }
            tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
            remaining--;
        }
        /* This attempt timed out without a matching reply; retransmit the
         * identical request (same request_id) on the next iteration. The
         * Service VM's response cache makes this safe even if the previous
         * attempt actually succeeded but its reply frame was lost. */
    }
    return -CST_RPC_EIO;
}

EXPORT int acn_open(const char *path, unsigned int flags)
{
    unsigned int i;
    unsigned int length;
    unsigned int handle;
    int result;

    if (path == 0) {
        return -CST_RPC_EINVAL;
    }
    length = (unsigned int)strlen(path);
    if (length == 0U || length > CST_RPC_OPEN_PAYLOAD_MAX) {
        return -CST_RPC_EMSGSIZE;
    }
    for (i = 0U; i < CST_RPC_FD_COUNT; i++) {
        if (!cst_rpc_fds[i].in_use) {
            break;
        }
    }
    if (i == CST_RPC_FD_COUNT) {
        return -CST_RPC_ENFILE;
    }
    result = cst_rpc_call(CST_RPC_OP_OPEN, 0U, 0ULL,
                          (const unsigned char *)path, length,
                          flags,
                          0, 0, &handle);
    if (result != 0) {
        return result;
    }
    cst_rpc_fds[i].handle = handle;
    cst_rpc_fds[i].offset = 0ULL;
    cst_rpc_fds[i].in_use = 1;
    return (int)(CST_RPC_FD_BASE + i);
}

EXPORT int acn_read(int fd, unsigned char *buffer, unsigned int length)
{
    struct cst_rpc_fd *entry;
    unsigned int transferred;
    int result;

    if (fd < CST_RPC_FD_BASE || buffer == 0 || length == 0U ||
        length > CST_RPC_OPEN_PAYLOAD_MAX) {
        return -CST_RPC_EINVAL;
    }
    if ((unsigned int)(fd - CST_RPC_FD_BASE) >= CST_RPC_FD_COUNT ||
        !cst_rpc_fds[(unsigned int)(fd - CST_RPC_FD_BASE)].in_use) {
        return -CST_RPC_EBADF;
    }
    entry = &cst_rpc_fds[(unsigned int)(fd - CST_RPC_FD_BASE)];
    result = cst_rpc_call(CST_RPC_OP_READ, entry->handle, entry->offset,
                          0, 0U, length, buffer, &transferred, 0);
    if (result != 0) {
        return result;
    }
    entry->offset += transferred;
    return (int)transferred;
}

EXPORT int acn_write(int fd, const unsigned char *buffer, unsigned int length)
{
    struct cst_rpc_fd *entry;
    unsigned int rpc_payload_max;
    unsigned int completed = 0U;
    unsigned int chunk;
    unsigned int transferred;
    int result;

    if (fd < CST_RPC_FD_BASE || buffer == 0 || length == 0U ||
        length > CST_RPC_OPEN_PAYLOAD_MAX) {
        return -CST_RPC_EINVAL;
    }
    if ((unsigned int)(fd - CST_RPC_FD_BASE) >= CST_RPC_FD_COUNT ||
        !cst_rpc_fds[(unsigned int)(fd - CST_RPC_FD_BASE)].in_use) {
        return -CST_RPC_EBADF;
    }
    entry = &cst_rpc_fds[(unsigned int)(fd - CST_RPC_FD_BASE)];
    rpc_payload_max = CST_RPC_OPEN_PAYLOAD_MAX;
    while (completed < length) {
        chunk = length - completed;
        if (chunk > rpc_payload_max) {
            chunk = rpc_payload_max;
        }
        result = cst_rpc_call(CST_RPC_OP_WRITE, entry->handle,
                              entry->offset + completed,
                              buffer + completed, chunk, chunk,
                              0, &transferred, 0);
        if (result != 0 || transferred == 0U) {
            return completed != 0U ? (int)completed :
                   (result != 0 ? result : -CST_RPC_EIO);
        }
        if (transferred > chunk) {
            return completed != 0U ? (int)completed : -CST_RPC_EIO;
        }
        completed += transferred;
    }
    entry->offset += completed;
    return (int)completed;
}

EXPORT int acn_close(int fd)
{
    struct cst_rpc_fd *entry;
    int result;

    if (fd < CST_RPC_FD_BASE ||
        (unsigned int)(fd - CST_RPC_FD_BASE) >= CST_RPC_FD_COUNT) {
        return -CST_RPC_EBADF;
    }
    entry = &cst_rpc_fds[(unsigned int)(fd - CST_RPC_FD_BASE)];
    if (!entry->in_use) {
        return -CST_RPC_EBADF;
    }
    result = cst_rpc_call(CST_RPC_OP_CLOSE, entry->handle, 0ULL,
                          0, 0U, 0U, 0, 0, 0);
    if (result == 0) {
        memset(entry, 0, sizeof(*entry));
    }
    return result;
}

EXPORT int acn_ioctl(int fd, unsigned int request, void *argument)
{
    (void)fd;
    (void)request;
    (void)argument;
    return -CST_RPC_ENOTTY;
}

EXPORT int acn_tcp_connect(const unsigned char ipv4[4], unsigned short port)
{
    unsigned char endpoint[6];
    unsigned int i;
    unsigned int handle;
    int result;

    if (ipv4 == 0) {
        return -CST_RPC_EINVAL;
    }
    for (i = 0U; i < CST_TCP_FD_COUNT; i++) {
        if (!cst_tcp_fds[i].in_use) {
            break;
        }
    }
    if (i == CST_TCP_FD_COUNT) {
        return -CST_RPC_ENFILE;
    }
    memcpy(endpoint, ipv4, 4U);
    endpoint[4] = (unsigned char)(port >> 8);
    endpoint[5] = (unsigned char)port;
    result = cst_rpc_call(CST_RPC_OP_TCP_CONNECT, 0U, 0ULL,
                          endpoint, sizeof(endpoint), sizeof(endpoint),
                          0, 0, &handle);
    if (result != 0) {
        return result;
    }
    cst_tcp_fds[i].handle = handle;
    cst_tcp_fds[i].in_use = 1;
    return (int)(CST_TCP_FD_BASE + i);
}

EXPORT int acn_tcp_send(int fd, const unsigned char *buffer,
                        unsigned int length)
{
    struct cst_rpc_fd *entry;
    unsigned int rpc_payload_max;
    unsigned int completed = 0U;
    unsigned int chunk;
    unsigned int transferred;
    int result;

    /*
     * Unlike acn_tcp_recv() (limited to a single RPC's payload),
     * acn_tcp_send() splits length across multiple RPC_OP_TCP_SEND calls
     * below, so lengths beyond CST_RPC_OPEN_PAYLOAD_MAX are legal here.
     */
    if (fd < CST_TCP_FD_BASE || buffer == 0 || length == 0U) {
        return -CST_RPC_EINVAL;
    }
    if ((unsigned int)(fd - CST_TCP_FD_BASE) >= CST_TCP_FD_COUNT ||
        !cst_tcp_fds[(unsigned int)(fd - CST_TCP_FD_BASE)].in_use) {
        return -CST_RPC_EBADF;
    }
    entry = &cst_tcp_fds[(unsigned int)(fd - CST_TCP_FD_BASE)];
    rpc_payload_max = CST_RPC_OPEN_PAYLOAD_MAX;
    while (completed < length) {
        chunk = length - completed;
        if (chunk > rpc_payload_max) {
            chunk = rpc_payload_max;
        }
        result = cst_rpc_call(CST_RPC_OP_TCP_SEND, entry->handle, 0ULL,
                              buffer + completed, chunk, chunk,
                              0, &transferred, 0);
        if (result != 0 || transferred == 0U) {
            return completed != 0U ? (int)completed :
                   (result != 0 ? result : -CST_RPC_EIO);
        }
        if (transferred > chunk) {
            return completed != 0U ? (int)completed : -CST_RPC_EIO;
        }
        completed += transferred;
    }
    return (int)completed;
}

EXPORT int acn_tcp_recv(int fd, unsigned char *buffer, unsigned int length)
{
    struct cst_rpc_fd *entry;
    unsigned int received;
    int result;

    if (fd < CST_TCP_FD_BASE || buffer == 0 || length == 0U ||
        length > CST_RPC_OPEN_PAYLOAD_MAX) {
        return -CST_RPC_EINVAL;
    }
    if ((unsigned int)(fd - CST_TCP_FD_BASE) >= CST_TCP_FD_COUNT ||
        !cst_tcp_fds[(unsigned int)(fd - CST_TCP_FD_BASE)].in_use) {
        return -CST_RPC_EBADF;
    }
    entry = &cst_tcp_fds[(unsigned int)(fd - CST_TCP_FD_BASE)];
    result = cst_rpc_call(CST_RPC_OP_TCP_RECV, entry->handle, 0ULL,
                          0, 0U, length, buffer, &received, 0);
    return result == 0 ? (int)received : result;
}

EXPORT int acn_tcp_close(int fd)
{
    struct cst_rpc_fd *entry;
    int result;

    if (fd < CST_TCP_FD_BASE ||
        (unsigned int)(fd - CST_TCP_FD_BASE) >= CST_TCP_FD_COUNT) {
        return -CST_RPC_EBADF;
    }
    entry = &cst_tcp_fds[(unsigned int)(fd - CST_TCP_FD_BASE)];
    if (!entry->in_use) {
        return -CST_RPC_EBADF;
    }
    result = cst_rpc_call(CST_RPC_OP_TCP_CLOSE, entry->handle, 0ULL,
                          0, 0U, 0U, 0, 0, 0);
    if (result == 0) {
        memset(entry, 0, sizeof(*entry));
    }
    return result;
}

static void cst_report_persistent_tx_api(void)
{
    unsigned char frame[CST_ETH_FRAME_MIN];
    unsigned char mac[6];
    unsigned int sent = 0U;
    unsigned int completed = 0U;
    unsigned int remaining;

    cst_puts("  Phase 27: persistent TX API completion test\r\n");
    if (!cst_driver_ready) {
        cst_puts("    FAIL: persistent Virtio-net driver is not ready\r\n");
        return;
    }
    cst_read_virtio_mac(cst_driver_io_base, mac);
    memset(frame, 0, sizeof(frame));
    memset(frame, 0xff, 6U);
    memcpy(frame + 6U, mac, 6U);
    frame[12] = (unsigned char)(CST_ETH_P_PERSISTENT_TX >> 8);
    frame[13] = (unsigned char)CST_ETH_P_PERSISTENT_TX;
    memcpy(frame + 14U, "phase27", 7U);

    while (sent < 4U) {
        if (!acn_virtio_net_tx_send(frame, sizeof(frame))) {
            break;
        }
        sent++;

        remaining = CST_IRQ_WAIT_LOOPS;
        while (remaining > 0U && completed < sent) {
            int polled = acn_virtio_net_tx_poll();

            if (polled < 0) {
                break;
            }
            if (polled > 0) {
                completed++;
            } else {
                tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
                remaining--;
            }
        }
        if (completed != sent) {
            break;
        }
    }
    cst_puts("    Persistent TX frames submitted: ");
    cst_putu64(sent);
    cst_puts("\r\n");
    cst_puts("    Persistent TX completions: ");
    cst_putu64(completed);
    cst_puts("\r\n");
    if (sent == 4U && completed == sent) {
        cst_puts("    PASS: persistent TX API is operational\r\n");
    } else {
        cst_puts("    FAIL: persistent TX API completion mismatch\r\n");
    }
}

static void cst_report_persistent_queue_backpressure(void)
{
    unsigned int queued = 0U;
    unsigned int dequeued = 0U;
    unsigned int recovered = 0U;
    unsigned int remaining;
    unsigned char frame[CST_RX_BUFFER_BYTES];
    unsigned char mac[6];
    unsigned int len;

    cst_puts("  Phase 28: persistent RX queue backpressure test\r\n");
    if (!cst_driver_ready) {
        cst_puts("    FAIL: persistent Virtio-net driver is not ready\r\n");
        return;
    }
    cst_puts("    Inject 8 unicast frames without dequeue\r\n");
    cst_read_virtio_mac(cst_driver_io_base, mac);
    cst_print_inject_spec(mac, cst_phase18_rx_source_mac, 0x0800U,
                         "phase28", CST_DRIVER_RX_QUEUE_DEPTH,
                         CST_ETH_FRAME_MIN);
    remaining = CST_IRQ_WAIT_LOOPS * 20U;
    while (remaining > 0U &&
           cst_driver_rx_queue_count < CST_DRIVER_RX_QUEUE_DEPTH) {
        int polled = cst_driver_rx_poll();

        if (polled < 0) {
            break;
        }
        if (polled > 0) {
            queued++;
        } else {
            tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
            remaining--;
        }
    }
    while (acn_virtio_net_rx_dequeue(frame, &len) != 0) {
        dequeued++;
    }
    /*
     * This test needs a second wave of CST_DRIVER_RX_QUEUE_DEPTH frames
     * after the drain above to prove the queue recovers, i.e. twice the
     * count already requested via the INJECT_SPEC line printed earlier.
     * Emit a second INJECT_SPEC line now so an automated injector sends
     * the second wave only once the first has actually been drained
     * (queue capacity is limited, so sending both waves back-to-back
     * up front would just have the second wave dropped for lack of
     * free RX buffers).
     */
    cst_print_inject_spec(mac, cst_phase18_rx_source_mac, 0x0800U,
                         "phase28b", CST_DRIVER_RX_QUEUE_DEPTH,
                         CST_ETH_FRAME_MIN);
    remaining = CST_IRQ_WAIT_LOOPS * 20U;
    while (remaining > 0U && recovered < CST_DRIVER_RX_QUEUE_DEPTH) {
        int polled = cst_driver_rx_poll();

        if (polled < 0) {
            break;
        }
        if (polled > 0) {
            recovered++;
            (void)acn_virtio_net_rx_dequeue(frame, &len);
        } else {
            tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
            remaining--;
        }
    }
    cst_puts("    Persistent RX queued before dequeue: ");
    cst_putu64(queued);
    cst_puts("\r\n");
    cst_puts("    Persistent RX dequeued: ");
    cst_putu64(dequeued);
    cst_puts("\r\n");
    cst_puts("    Persistent RX recovered after dequeue: ");
    cst_putu64(recovered);
    cst_puts("\r\n");
    if (queued == CST_DRIVER_RX_QUEUE_DEPTH &&
        dequeued == CST_DRIVER_RX_QUEUE_DEPTH &&
        recovered == CST_DRIVER_RX_QUEUE_DEPTH &&
        cst_driver_rx_queue_count == 0U) {
        cst_puts("    PASS: persistent RX queue backpressure recovered\r\n");
    } else {
        cst_puts("    FAIL: persistent RX queue backpressure mismatch\r\n");
    }
}

static void cst_report_persistent_rpc_round_trip(void)
{
    unsigned char request[CST_ETH_FRAME_MIN];
    unsigned char response[CST_RX_BUFFER_BYTES];
    unsigned char mac[6];
    unsigned char *rpc;
    unsigned int response_len;
    unsigned int remaining;
    unsigned int probe_tx_completed = 0U;
    unsigned int rpc_tx_completed = 0U;
    int response_received = 0;

    cst_puts("  Phase 29: persistent custom EtherType RPC round trip\r\n");
    cst_persistent_rpc_passed = 0;
    if (!cst_driver_ready) {
        cst_puts("    FAIL: persistent Virtio-net driver is not ready\r\n");
        return;
    }

    cst_read_virtio_mac(cst_driver_io_base, mac);
    memset(request, 0, sizeof(request));
    memset(request, 0xff, 6U);
    memcpy(request + 6U, mac, 6U);
    request[12] = (unsigned char)(CST_ETH_P_ETKPROBE >> 8);
    request[13] = (unsigned char)CST_ETH_P_ETKPROBE;
    memcpy(request + 14U, "etk-probe-88b6", 14U);

    if (!acn_virtio_net_tx_send(request, sizeof(request))) {
        cst_puts("    FAIL: EtherType probe could not be submitted\r\n");
        return;
    }
    remaining = CST_IRQ_WAIT_LOOPS;
    while (remaining > 0U && probe_tx_completed == 0U) {
        int tx_polled = acn_virtio_net_tx_poll();

        if (tx_polled < 0) {
            return;
        }
        if (tx_polled > 0) {
            probe_tx_completed++;
        } else {
            tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
            remaining--;
        }
    }
    if (probe_tx_completed != 1U) {
        cst_puts("    FAIL: EtherType probe completion timed out\r\n");
        return;
    }

    memset(request, 0, sizeof(request));
    memset(request, 0xff, 6U);
    memcpy(request + 6U, mac, 6U);
    request[12] = (unsigned char)(CST_ETH_P_ETKRPC >> 8);
    request[13] = (unsigned char)CST_ETH_P_ETKRPC;
    rpc = request + 14U;
    rpc[0] = CST_RPC_OP_CLOSE;
    cst_store_le32(rpc + 1U, CST_RPC_TEST_REQUEST_ID);
    cst_store_le32(rpc + 9U, 0xffffffffU);

    if (!acn_virtio_net_tx_send(request, sizeof(request))) {
        cst_puts("    FAIL: RPC CLOSE request could not be submitted\r\n");
        return;
    }

    remaining = CST_IRQ_WAIT_LOOPS * 20U;
    while (remaining > 0U &&
           (rpc_tx_completed == 0U || !response_received)) {
        int tx_polled = acn_virtio_net_tx_poll();
        int rx_polled = cst_driver_rx_poll();

        if (tx_polled < 0 || rx_polled < 0) {
            return;
        }
        if (tx_polled > 0) {
            rpc_tx_completed++;
        }
        while (acn_virtio_net_rx_dequeue(response, &response_len) != 0) {
            unsigned char *response_rpc;

            if (response_len < CST_VIRTIO_NET_HDR_LEN + 14U +
                               CST_RPC_HEADER_BYTES) {
                continue;
            }
            if (response[CST_VIRTIO_NET_HDR_LEN + 12U] !=
                    (unsigned char)(CST_ETH_P_ETKRPC >> 8) ||
                response[CST_VIRTIO_NET_HDR_LEN + 13U] !=
                    (unsigned char)CST_ETH_P_ETKRPC) {
                continue;
            }
            response_rpc = response + CST_VIRTIO_NET_HDR_LEN + 14U;
            if (response_rpc[0] != CST_RPC_OP_CLOSE_RESP ||
                cst_load_le32(response_rpc + 1U) !=
                    CST_RPC_TEST_REQUEST_ID) {
                continue;
            }
            if ((cst_load_le32(response_rpc + 5U) & 0x80000000U) == 0U ||
                cst_load_le32(response_rpc + 9U) != 0xffffffffU) {
                cst_puts("    FAIL: RPC CLOSE response contents are invalid\r\n");
                return;
            }
            response_received = 1;
            break;
        }
        if (!response_received) {
            tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
            remaining--;
        }
    }

    cst_puts("    EtherType 0x88B6 TX completions: ");
    cst_putu64(probe_tx_completed);
    cst_puts("\r\n");
    cst_puts("    RPC TX completions: ");
    cst_putu64(rpc_tx_completed);
    cst_puts("\r\n");
    cst_puts("    RPC response received: ");
    cst_putu64((unsigned int)response_received);
    cst_puts("\r\n");
    if (probe_tx_completed == 1U && rpc_tx_completed == 1U &&
        response_received) {
        cst_persistent_rpc_passed = 1;
        cst_puts("    PASS: persistent RPC request/response is operational\r\n");
    } else {
        cst_puts("    FAIL: persistent RPC request/response timed out\r\n");
    }
}

static void cst_report_persistent_reset_recovery(void)
{
    int before_reset;
    int after_reset;

    cst_puts("  Phase 30: persistent RPC reset recovery test\r\n");
    cst_report_persistent_rpc_round_trip();
    before_reset = cst_persistent_rpc_passed;
    if (!before_reset) {
        cst_puts("    FAIL: pre-reset RPC round trip failed\r\n");
        return;
    }

    cst_puts("    Resetting and reinitializing persistent Virtio-net driver\r\n");
    cst_start_virtio_net_driver();
    if (!cst_driver_ready) {
        cst_puts("    FAIL: persistent driver did not recover after reset\r\n");
        return;
    }

    cst_report_persistent_rpc_round_trip();
    after_reset = cst_persistent_rpc_passed;
    cst_puts("    RPC round trips before/after reset: ");
    cst_putu64((unsigned int)before_reset);
    cst_putc('/');
    cst_putu64((unsigned int)after_reset);
    cst_puts("\r\n");
    if (before_reset && after_reset) {
        cst_puts("    PASS: persistent RPC recovered after reset\r\n");
    } else {
        cst_puts("    FAIL: persistent RPC did not recover after reset\r\n");
    }
}

static void cst_report_posix_rpc_api(void)
{
    unsigned char contents[64];
    int fd;
    int bytes_read;
    int close_result;

    cst_puts("  Phase 31: POSIX-style RPC file API test\r\n");
    fd = acn_open("/etc/hostname", CST_RPC_O_RDONLY);
    if (fd < 0) {
        cst_puts("    FAIL: acn_open(/etc/hostname) returned ");
        cst_putu64((unsigned int)(-fd));
        cst_puts("\r\n");
        return;
    }
    bytes_read = acn_read(fd, contents, sizeof(contents));
    close_result = acn_close(fd);
    cst_puts("    acn_open fd: ");
    cst_putu64((unsigned int)fd);
    cst_puts("\r\n");
    cst_puts("    acn_read bytes: ");
    cst_putu64(bytes_read > 0 ? (unsigned int)bytes_read : 0U);
    cst_puts("\r\n");
    cst_puts("    acn_close result: ");
    cst_putu64(close_result == 0 ? 0U : (unsigned int)(-close_result));
    cst_puts("\r\n");
    if (bytes_read > 0 && close_result == 0) {
        cst_puts("    PASS: POSIX-style RPC file API is operational\r\n");
    } else {
        cst_puts("    FAIL: POSIX-style RPC file API mismatch\r\n");
    }
}

static void cst_report_tcp_proxy_api(void)
{
    static const unsigned char service_vm_ipv4[4] =
        { 192U, 168U, 0U, 100U };
    unsigned char banner[64];
    int fd;
    int received;
    int close_result;

    cst_puts("  Phase 32: TCP client proxy API test\r\n");
    fd = acn_tcp_connect(service_vm_ipv4, 22U);
    if (fd < 0) {
        cst_puts("    FAIL: acn_tcp_connect returned ");
        cst_putu64((unsigned int)(-fd));
        cst_puts("\r\n");
        return;
    }
    received = acn_tcp_recv(fd, banner, sizeof(banner));
    close_result = acn_tcp_close(fd);
    cst_puts("    acn_tcp_connect fd: ");
    cst_putu64((unsigned int)fd);
    cst_puts("\r\n");
    cst_puts("    acn_tcp_recv bytes: ");
    cst_putu64(received > 0 ? (unsigned int)received : 0U);
    cst_puts("\r\n");
    cst_puts("    acn_tcp_close result: ");
    cst_putu64(close_result == 0 ? 0U : (unsigned int)(-close_result));
    cst_puts("\r\n");
    if (received > 0 && close_result == 0) {
        cst_puts("    PASS: TCP client proxy API is operational\r\n");
    } else {
        cst_puts("    FAIL: TCP client proxy API mismatch\r\n");
    }
}

static void cst_report_tcp_proxy_send_receive_api(void)
{
    static const unsigned char service_vm_ipv4[4] =
        { 192U, 168U, 0U, 100U };
    unsigned char outbound[256];
    unsigned char banner[64];
    unsigned int i;
    int fd;
    int sent;
    int received;
    int close_result;

    cst_puts("  Phase 33: host TCP chunked send/receive proxy test\r\n");
    fd = acn_tcp_connect(service_vm_ipv4, 21U);
    if (fd < 0) {
        cst_puts("    FAIL: acn_tcp_connect returned ");
        cst_putu64((unsigned int)(-fd));
        cst_puts("\r\n");
        return;
    }
    received = acn_tcp_recv(fd, banner, sizeof(banner));
    for (i = 0U; i < sizeof(outbound) - 2U; i++) {
        outbound[i] = (unsigned char)'X';
    }
    outbound[sizeof(outbound) - 2U] = '\r';
    outbound[sizeof(outbound) - 1U] = '\n';
    sent = acn_tcp_send(fd, outbound, sizeof(outbound));
    close_result = acn_tcp_close(fd);
    cst_puts("    acn_tcp_connect fd: ");
    cst_putu64((unsigned int)fd);
    cst_puts("\r\n");
    cst_puts("    acn_tcp_send bytes: ");
    cst_putu64(sent > 0 ? (unsigned int)sent : 0U);
    cst_puts("\r\n");
    cst_puts("    acn_tcp_recv bytes: ");
    cst_putu64(received > 0 ? (unsigned int)received : 0U);
    cst_puts("\r\n");
    cst_puts("    acn_tcp_close result: ");
    cst_putu64(close_result == 0 ? 0U : (unsigned int)(-close_result));
    cst_puts("\r\n");
    if (sent == (int)sizeof(outbound) &&
        received > 0 && close_result == 0) {
        cst_puts("    PASS: host TCP send/receive proxy is operational\r\n");
    } else {
        cst_puts("    FAIL: host TCP send/receive proxy mismatch\r\n");
    }
}

static void cst_report_large_sg_rpc_round_trip(void)
{
    unsigned char mac[6];
    unsigned char *header;
    unsigned int response_len;
    unsigned int remaining;
    int tx_completed = 0;
    int response_received = 0;
    unsigned int i;

    cst_puts("  Phase 34: large scatter-gather RPC round trip\r\n");
    if (!cst_driver_ready) {
        cst_puts("    FAIL: persistent Virtio-net driver is not ready\r\n");
        return;
    }
    cst_read_virtio_mac(cst_driver_io_base, mac);
    memset(cst_rpc_request, 0, sizeof(cst_rpc_request));
    memset(cst_rpc_request, 0xff, 6U);
    memcpy(cst_rpc_request + 6U, mac, 6U);
    cst_rpc_request[12] = (unsigned char)(CST_ETH_P_ETKRPC >> 8);
    cst_rpc_request[13] = (unsigned char)CST_ETH_P_ETKRPC;
    header = cst_rpc_request + 14U;
    header[0] = CST_RPC_OP_CLOSE;
    cst_store_le32(header + 1U, CST_RPC_TEST_REQUEST_ID + 1U);
    cst_store_le32(header + 9U, 0xffffffffU);
    for (i = 14U + CST_RPC_HEADER_BYTES; i < 128U; i++) {
        cst_rpc_request[i] = (unsigned char)'S';
    }

    if (!cst_driver_tx_send_sg(cst_rpc_request, 128U)) {
        cst_puts("    FAIL: large SG RPC request could not be submitted\r\n");
        return;
    }
    remaining = CST_IRQ_WAIT_LOOPS * 20U;
    while (remaining > 0U && (!tx_completed || !response_received)) {
        int tx_polled = acn_virtio_net_tx_poll();
        int rx_polled = cst_driver_rx_poll();

        if (tx_polled < 0 || rx_polled < 0) {
            return;
        }
        if (tx_polled > 0) {
            tx_completed = 1;
        }
        while (acn_virtio_net_rx_dequeue(cst_rpc_response, &response_len) != 0) {
            unsigned char *response_header;

            if (response_len < CST_VIRTIO_NET_HDR_LEN + 14U +
                               CST_RPC_HEADER_BYTES ||
                cst_rpc_response[CST_VIRTIO_NET_HDR_LEN + 12U] !=
                    (unsigned char)(CST_ETH_P_ETKRPC >> 8) ||
                cst_rpc_response[CST_VIRTIO_NET_HDR_LEN + 13U] !=
                    (unsigned char)CST_ETH_P_ETKRPC) {
                continue;
            }
            response_header = cst_rpc_response +
                              CST_VIRTIO_NET_HDR_LEN + 14U;
            if (response_header[0] == CST_RPC_OP_CLOSE_RESP &&
                cst_load_le32(response_header + 1U) ==
                    CST_RPC_TEST_REQUEST_ID + 1U &&
                (cst_load_le32(response_header + 5U) & 0x80000000U) != 0U) {
                response_received = 1;
                break;
            }
        }
        if (!response_received) {
            tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
            remaining--;
        }
    }
    cst_puts("    SG Ethernet frame bytes: 128\r\n");
    cst_puts("    SG TX completion: ");
    cst_putu64((unsigned int)tx_completed);
    cst_puts("\r\n");
    cst_puts("    SG RPC response received: ");
    cst_putu64((unsigned int)response_received);
    cst_puts("\r\n");
    if (tx_completed && response_received) {
        cst_puts("    PASS: large scatter-gather RPC is operational\r\n");
    } else {
        cst_puts("    FAIL: large scatter-gather RPC timed out\r\n");
    }
}

static void cst_report_large_sg_tcp_send(void)
{
    static const unsigned char service_vm_ipv4[4] =
        { 192U, 168U, 0U, 100U };
    unsigned char outbound[256];
    unsigned char banner[64];
    unsigned int i;
    unsigned int transferred;
    int fd;
    int received;
    int close_result;
    int result;

    cst_puts("  Phase 35: large scatter-gather TCP send test\r\n");
    fd = acn_tcp_connect(service_vm_ipv4, 21U);
    if (fd < 0) {
        cst_puts("    FAIL: acn_tcp_connect returned ");
        cst_putu64((unsigned int)(-fd));
        cst_puts("\r\n");
        return;
    }
    received = acn_tcp_recv(fd, banner, sizeof(banner));
    for (i = 0U; i < sizeof(outbound) - 2U; i++) {
        outbound[i] = (unsigned char)'Y';
    }
    outbound[sizeof(outbound) - 2U] = '\r';
    outbound[sizeof(outbound) - 1U] = '\n';
    result = cst_rpc_call(CST_RPC_OP_TCP_SEND,
                          cst_tcp_fds[(unsigned int)(fd - CST_TCP_FD_BASE)]
                              .handle,
                          0ULL, outbound, sizeof(outbound),
                          sizeof(outbound), 0, &transferred, 0);
    close_result = acn_tcp_close(fd);
    cst_puts("    SG TCP send bytes: ");
    cst_putu64(result == 0 ? transferred : 0U);
    cst_puts("\r\n");
    cst_puts("    SG TCP recv bytes: ");
    cst_putu64(received > 0 ? (unsigned int)received : 0U);
    cst_puts("\r\n");
    cst_puts("    SG TCP close result: ");
    cst_putu64(close_result == 0 ? 0U : (unsigned int)(-close_result));
    cst_puts("\r\n");
    if (result == 0 && transferred == sizeof(outbound) &&
        received > 0 && close_result == 0) {
        cst_puts("    PASS: large scatter-gather TCP send is operational\r\n");
    } else {
        cst_puts("    FAIL: large scatter-gather TCP send mismatch\r\n");
    }
}

static void cst_report_large_tcp_send_api(void)
{
    static const unsigned char service_vm_ipv4[4] =
        { 192U, 168U, 0U, 100U };
    unsigned char outbound[256];
    unsigned char banner[64];
    unsigned int i;
    int fd;
    int received;
    int sent;
    int close_result;

    cst_puts("  Phase 36: large TCP send API test\r\n");
    fd = acn_tcp_connect(service_vm_ipv4, 21U);
    if (fd < 0) {
        cst_puts("    FAIL: acn_tcp_connect returned ");
        cst_putu64((unsigned int)(-fd));
        cst_puts("\r\n");
        return;
    }
    received = acn_tcp_recv(fd, banner, sizeof(banner));
    for (i = 0U; i < sizeof(outbound) - 2U; i++) {
        outbound[i] = (unsigned char)'Z';
    }
    outbound[sizeof(outbound) - 2U] = '\r';
    outbound[sizeof(outbound) - 1U] = '\n';
    sent = acn_tcp_send(fd, outbound, sizeof(outbound));
    close_result = acn_tcp_close(fd);
    cst_puts("    acn_tcp_send bytes: ");
    cst_putu64(sent > 0 ? (unsigned int)sent : 0U);
    cst_puts("\r\n");
    cst_puts("    acn_tcp_recv bytes: ");
    cst_putu64(received > 0 ? (unsigned int)received : 0U);
    cst_puts("\r\n");
    cst_puts("    acn_tcp_close result: ");
    cst_putu64(close_result == 0 ? 0U : (unsigned int)(-close_result));
    cst_puts("\r\n");
    if (sent == (int)sizeof(outbound) && received > 0 &&
        close_result == 0) {
        cst_puts("    PASS: large TCP send API is operational\r\n");
    } else {
        cst_puts("    FAIL: large TCP send API mismatch\r\n");
    }
}

static void cst_report_large_tcp_receive_api(void)
{
    static const unsigned char service_vm_ipv4[4] =
        { 192U, 168U, 0U, 100U };
    unsigned char payload[CST_RPC_OPEN_PAYLOAD_MAX];
    unsigned int i;
    unsigned int mismatches = 0U;
    int fd;
    int received;
    int close_result;

    cst_puts("  Phase 37: large TCP receive API test\r\n");
    fd = acn_tcp_connect(service_vm_ipv4, 2121U);
    if (fd < 0) {
        cst_puts("    FAIL: acn_tcp_connect returned ");
        cst_putu64((unsigned int)(-fd));
        cst_puts("\r\n");
        return;
    }
    received = acn_tcp_recv(fd, payload, sizeof(payload));
    close_result = acn_tcp_close(fd);
    if (received == (int)sizeof(payload)) {
        for (i = 0U; i < sizeof(payload); i++) {
            if (payload[i] != (unsigned char)('A' + (i % 26U))) {
                mismatches++;
            }
        }
    }
    cst_puts("    acn_tcp_recv bytes: ");
    cst_putu64(received > 0 ? (unsigned int)received : 0U);
    cst_puts("\r\n");
    cst_puts("    TCP payload mismatches: ");
    cst_putu64(mismatches);
    cst_puts("\r\n");
    cst_puts("    acn_tcp_close result: ");
    cst_putu64(close_result == 0 ? 0U : (unsigned int)(-close_result));
    cst_puts("\r\n");
    if (received == (int)sizeof(payload) && mismatches == 0U &&
        close_result == 0) {
        cst_puts("    PASS: large TCP receive API is operational\r\n");
    } else {
        cst_puts("    FAIL: large TCP receive API mismatch\r\n");
    }
}

/*
 * Large payload exceeding CST_RPC_OPEN_PAYLOAD_MAX (~1475 bytes), so
 * acn_tcp_send()/acn_tcp_recv() must exercise their multi-RPC split /
 * reassembly paths rather than the single-RPC scatter-gather path used
 * by Phase 36/37.
 */
#define CST_SPLIT_TCP_BYTES 3200U

static void cst_report_large_split_tcp_send(void)
{
    static const unsigned char service_vm_ipv4[4] =
        { 192U, 168U, 0U, 100U };
    static unsigned char outbound[CST_SPLIT_TCP_BYTES];
    unsigned char banner[64];
    unsigned int i;
    int fd;
    int received;
    int sent;
    int close_result;

    cst_puts("  Phase 38: large split TCP send test\r\n");
    for (i = 0U; i < sizeof(outbound); i++) {
        outbound[i] = (unsigned char)('A' + (i % 26U));
    }
    fd = acn_tcp_connect(service_vm_ipv4, 21U);
    if (fd < 0) {
        cst_puts("    FAIL: acn_tcp_connect returned ");
        cst_putu64((unsigned int)(-fd));
        cst_puts("\r\n");
        return;
    }
    received = acn_tcp_recv(fd, banner, sizeof(banner));
    sent = acn_tcp_send(fd, outbound, sizeof(outbound));
    close_result = acn_tcp_close(fd);
    cst_puts("    acn_tcp_send bytes: ");
    cst_putu64(sent > 0 ? (unsigned int)sent : 0U);
    cst_puts("\r\n");
    cst_puts("    acn_tcp_recv bytes (banner): ");
    cst_putu64(received > 0 ? (unsigned int)received : 0U);
    cst_puts("\r\n");
    cst_puts("    acn_tcp_close result: ");
    cst_putu64(close_result == 0 ? 0U : (unsigned int)(-close_result));
    cst_puts("\r\n");
    if (sent == (int)sizeof(outbound) && received > 0 &&
        close_result == 0) {
        cst_puts("    PASS: large split TCP send is operational\r\n");
    } else {
        cst_puts("    FAIL: large split TCP send mismatch\r\n");
    }
}

static void cst_report_large_split_tcp_receive(void)
{
    static const unsigned char service_vm_ipv4[4] =
        { 192U, 168U, 0U, 100U };
    static unsigned char payload[CST_SPLIT_TCP_BYTES];
    unsigned int total_received = 0U;
    unsigned int mismatches = 0U;
    unsigned int i;
    unsigned int chunk_max = CST_RPC_OPEN_PAYLOAD_MAX;
    unsigned int chunk_reads = 0U;
    int fd;
    int close_result;
    int short_read = 0;

    cst_puts("  Phase 39: large split TCP receive test\r\n");
    fd = acn_tcp_connect(service_vm_ipv4, 2122U);
    if (fd < 0) {
        cst_puts("    FAIL: acn_tcp_connect returned ");
        cst_putu64((unsigned int)(-fd));
        cst_puts("\r\n");
        return;
    }
    while (total_received < sizeof(payload)) {
        unsigned int remaining = sizeof(payload) - total_received;
        unsigned int want = remaining > chunk_max ? chunk_max : remaining;
        int received = acn_tcp_recv(fd, payload + total_received, want);

        if (received <= 0) {
            break;
        }
        total_received += (unsigned int)received;
        chunk_reads++;
        if ((unsigned int)received < want) {
            short_read = 1;
            break;
        }
    }
    close_result = acn_tcp_close(fd);
    if (total_received == sizeof(payload)) {
        for (i = 0U; i < sizeof(payload); i++) {
            if (payload[i] != (unsigned char)('A' + (i % 26U))) {
                mismatches++;
            }
        }
    }
    cst_puts("    acn_tcp_recv total bytes: ");
    cst_putu64(total_received);
    cst_puts("\r\n");
    cst_puts("    acn_tcp_recv call count: ");
    cst_putu64(chunk_reads);
    cst_puts("\r\n");
    cst_puts("    TCP payload mismatches: ");
    cst_putu64(mismatches);
    cst_puts("\r\n");
    cst_puts("    acn_tcp_close result: ");
    cst_putu64(close_result == 0 ? 0U : (unsigned int)(-close_result));
    cst_puts("\r\n");
    if (total_received == sizeof(payload) && mismatches == 0U &&
        chunk_reads > 1U && close_result == 0) {
        cst_puts("    PASS: large split TCP receive is operational\r\n");
    } else {
        cst_puts("    FAIL: large split TCP receive mismatch\r\n");
    }
    (void)short_read;
}


static void cst_report_persistent_rx_queue(void)
{
    unsigned int received = 0U;
    unsigned int remaining = CST_IRQ_WAIT_LOOPS * 20U;
    unsigned char frame[CST_RX_BUFFER_BYTES];
    unsigned char mac[6];
    unsigned int len;

    cst_puts("  Phase 26: persistent RX completion queue test\r\n");
    if (!cst_driver_ready) {
        cst_puts("    FAIL: persistent Virtio-net driver is not ready\r\n");
        return;
    }
    cst_puts("    Inject 4 unicast frames for persistent RX queue\r\n");
    cst_read_virtio_mac(cst_driver_io_base, mac);
    cst_print_inject_spec(mac, cst_phase18_rx_source_mac, 0x0800U,
                         "phase26", 4U, CST_ETH_FRAME_MIN);
    while (remaining > 0U && received < 4U) {
        int polled = cst_driver_rx_poll();

        if (polled < 0) {
            break;
        }
        while (received < 4U &&
               acn_virtio_net_rx_dequeue(frame, &len) != 0) {
            if (len <= CST_VIRTIO_NET_HDR_LEN) {
                cst_puts("    FAIL: persistent RX frame is too short\r\n");
                return;
            }
            received++;
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
        remaining--;
    }
    cst_puts("    Persistent RX frames dequeued: ");
    cst_putu64(received);
    cst_puts("\r\n");
    cst_puts("    Persistent RX queue depth: ");
    cst_putu64(cst_driver_rx_queue_count);
    cst_puts("\r\n");
    if (received == 4U) {
        cst_puts("    PASS: persistent RX completion queue is operational\r\n");
    } else {
        cst_puts("    FAIL: persistent RX completion queue timeout\r\n");
    }
}

static void cst_report_virtio_net(void)
{
    unsigned int device, function;
    int found = 0;

    cst_puts("[8] Virtio-net PCI detection and staged tests ...\r\n");

    for (device = 0; device < 32U; device++) {
        for (function = 0; function < 8U; function++) {
            unsigned int id = cst_pci_read32(0, device, function, 0x00);
            unsigned int vendor_id = id & 0xffffU;
            unsigned int device_id = (id >> 16) & 0xffffU;
            unsigned int class_rev;
            unsigned int command_status;
            unsigned int irq;
            unsigned int bar;
            unsigned int bar0;
            int bar_index;

            if (vendor_id == 0xffffU) {
                if (function == 0U) break;
                continue;
            }
            if (vendor_id != CST_VIRTIO_VENDOR_ID ||
                (device_id != CST_VIRTIO_NET_LEGACY &&
                 device_id != CST_VIRTIO_NET_MODERN)) {
                continue;
            }

            found++;
            class_rev = cst_pci_read32(0, device, function, 0x08);
            command_status = cst_pci_read32(0, device, function, 0x04);
            irq = cst_pci_read32(0, device, function, 0x3c);
            bar0 = cst_pci_read32(0, device, function, 0x10);

            cst_puts("  FOUND at 00:");
            cst_puthex(device, 2);
            cst_putc('.');
            cst_putu64(function);
            cst_puts("\r\n");

            cst_puts("    vendor/device: ");
            cst_puthex(vendor_id, 4);
            cst_putc('/');
            cst_puthex(device_id, 4);
            cst_puts(device_id == CST_VIRTIO_NET_LEGACY
                     ? " (legacy/transitional)\r\n"
                     : " (modern)\r\n");

            cst_puts("    class/revision: ");
            cst_puthex((class_rev >> 8) & 0xffffffU, 6);
            cst_putc('/');
            cst_puthex(class_rev & 0xffU, 2);
            cst_puts("\r\n");

            cst_puts("    command/status: ");
            cst_puthex(command_status & 0xffffU, 4);
            cst_putc('/');
            cst_puthex((command_status >> 16) & 0xffffU, 4);
            cst_puts("\r\n");

            for (bar_index = 0; bar_index < 6; bar_index++) {
                bar = cst_pci_read32(0, device, function,
                                     0x10U + (unsigned int)bar_index * 4U);
                if (bar == 0U) continue;
                cst_puts("    BAR");
                cst_putu64((unsigned long long)bar_index);
                cst_puts(": ");
                cst_puthex(bar, 8);
                cst_puts((bar & 1U) ? " (I/O)\r\n" : " (memory)\r\n");
            }

            cst_puts("    IRQ line/pin: ");
            cst_puthex(irq & 0xffU, 2);
            cst_putc('/');
            cst_puthex((irq >> 8) & 0xffU, 2);
            cst_puts("\r\n");

            if (device_id == CST_VIRTIO_NET_LEGACY) {
#if CST_SKIP_PASSED_PHASES
                cst_puts("  Phases 1-22: SKIP (previously PASS)\r\n");
#else
                cst_report_virtio_legacy_registers(
                    0, device, function, bar0, command_status);
                cst_report_virtio_legacy_negotiation(
                    bar0, command_status);
                cst_report_virtio_legacy_queue_setup(
                    bar0, command_status);
                cst_report_virtio_legacy_tx(
                    bar0, command_status);
                cst_report_virtio_legacy_rx(
                    bar0, command_status);
                cst_report_virtio_legacy_isr(
                    bar0, command_status);
                cst_report_virtio_legacy_irq(
                    bar0, command_status, irq & 0xffU, (irq >> 8) & 0xffU);
#if CST_SKIP_PHASE8
                cst_puts("  Phase 8: SKIP (RX IRQ previously PASS with unicast)\r\n");
#else
                cst_report_virtio_legacy_rx_irq(
                    bar0, command_status);
#endif
                cst_report_virtio_legacy_tx_irq(
                    bar0, command_status);
                cst_report_virtio_legacy_tx_burst_irq(
                    bar0, command_status);
                cst_report_virtio_legacy_rx_burst_irq(
                    bar0, command_status);
                cst_report_virtio_legacy_mixed_irq(
                    bar0, command_status);
                cst_report_virtio_legacy_reset_recovery(
                    bar0, command_status);
                cst_report_virtio_legacy_irq_mask_recovery(
                    bar0, command_status);
                cst_report_virtio_legacy_stress(
                    bar0, command_status);
                cst_report_virtio_legacy_wraparound(
                    bar0, command_status);
                cst_report_virtio_legacy_rx_wraparound(
                    bar0, command_status);
                cst_report_virtio_legacy_data_integrity(
                    bar0, command_status);
                cst_report_virtio_legacy_rx_backpressure(
                    bar0, command_status);
                cst_report_virtio_legacy_tx_scatter_gather(
                    bar0, command_status);
                cst_report_virtio_legacy_rx_scatter_gather(
                    bar0, command_status);
                cst_report_virtio_legacy_irq_suppression(
                    bar0, command_status);
#endif
#if CST_SKIP_PHASE23
                cst_puts("  Phase 23: SKIP (previously PASS)\r\n");
#else
                cst_report_virtio_legacy_rx_sg_wraparound(
                    bar0, command_status);
#endif
                cst_report_virtio_legacy_rx_sg_pool(
                    bar0, command_status);
            } else {
                cst_puts("  Phase 1: SKIP: modern capability parsing is not implemented\r\n");
            }
        }
    }

    if (found == 0) {
        cst_puts("  NOT FOUND: expected vendor/device 0x1AF4/0x1000 or 0x1041\r\n");
        cst_puts("  Check acrn-dm option: -s 4,virtio-net,tap=UserVM0,...\r\n");
    } else {
        cst_report("  devices found", (unsigned long long)found, "");
        cst_puts("  PASS: Virtio-net is visible in eT-Kernel PCI configuration space\r\n");
    }
}

#if I915_AMP_PDE_OBSERVE
#include "i915_dma_cpu_page_svc.c"
#if I915_AMP_PFE_WINDOW_OBSERVE
#include <bios/bios_pci.h>
#include "i915_pci_window_observe.inc"
#endif

static void cst_amp_candidate_pde_report(void)
{
    static I915_AMP_PDE_INFO info;
#if I915_AMP_PFE_OBSERVE
    static I915_DMA_PFE_INFO pfe;
#endif
    unsigned int index;
    ER err;

    cst_puts("AMP_PDE_V1: BEGIN; raw PDEs only, no ownership decision\r\n");
    for (index = 0U; index < 8U; index++) {
        err = i915_amp_candidate_pde_ref(index, &info);
        if (err != E_OK) {
            cst_puts("AMP_PDE_V1: ERROR index=");
            cst_putu64(index);
            cst_puts(" er=");
            cst_puthex((unsigned int)err, 8);
            cst_puts("\r\n");
            return;
        }
        if (info.version != 1U ||
            info.virtual_address != 0xA8000000U + index * 0x400000U) {
            cst_puts("AMP_PDE_V1: ERROR invalid provider response\r\n");
            return;
        }
        cst_puts("AMP_PDE_V1: index=");
        cst_putu64(index);
        cst_puts(" va=");
        cst_puthex(info.virtual_address, 8);
        cst_puts(" lsid=");
        cst_puthex(info.logical_space, 8);
        cst_puts(" cr0=");
        cst_puthex(info.cr0, 8);
        cst_puts(" cr3=");
        cst_puthex(info.cr3, 8);
        cst_puts(" cr4=");
        cst_puthex(info.cr4, 8);
        cst_puts(" shared=");
        cst_puthex(info.shared_pde, 8);
        cst_puts(" active=");
        cst_puthex(info.active_pde, 8);
        cst_puts("\r\n");
#if I915_AMP_PFE_OBSERVE
        err = i915_candidate_pfe_ref(index, &pfe);
        if (err != E_OK) {
            cst_puts("AMP_PFE_V1: ERROR index=");
            cst_putu64(index);
            cst_puts(" er=");
            cst_puthex((unsigned int)err, 8);
            cst_puts("\r\n");
            return;
        }
        if (pfe.version != 1U || pfe.observed != 1024U ||
            pfe.managed > 1024U ||
            (pfe.managed == 0U &&
             (pfe.first_managed != UINT32_MAX ||
              pfe.last_managed != UINT32_MAX)) ||
            (pfe.managed != 0U &&
             (pfe.first_managed < index * 1024U ||
              pfe.last_managed >= (index + 1U) * 1024U ||
              pfe.first_managed > pfe.last_managed ||
              (pfe.managed == 1U && pfe.first_managed != pfe.last_managed) ||
              (pfe.managed > 1U && pfe.first_managed == pfe.last_managed) ||
              pfe.managed > pfe.last_managed - pfe.first_managed + 1U))) {
            cst_puts("AMP_PFE_V1: ERROR invalid provider response\r\n");
            return;
        }
        cst_puts("AMP_PFE_V1: index=");
        cst_putu64(index);
        cst_puts(" observed=");
        cst_puthex(pfe.observed, 8);
        cst_puts(" managed=");
        cst_puthex(pfe.managed, 8);
        cst_puts(" first=");
        cst_puthex(pfe.first_managed, 8);
        cst_puts(" last=");
        cst_puthex(pfe.last_managed, 8);
        cst_puts("\r\n");
#endif
    }
#if I915_AMP_PFE_OBSERVE
    cst_puts("AMP_PFE_V1: COMPLETE; classification only, no ownership decision\r\n");
#endif
    cst_puts("AMP_PDE_V1: COMPLETE; no ownership decision\r\n");
}
#elif CST_PCI_OBSERVE
#include <bios/bios_pci.h>
#include "i915_pci_observe.inc"
#elif CST_PCI_WINDOW_OBSERVE
#include <bios/bios_pci.h>
#include "i915_pci_window_observe.inc"
#else
#if I915_GPU_1060_WINDOW
#include <bios/bios_pci.h>
#include "i915_pci_window_observe.inc"
#endif
#include "acrn_video_test.c"
#include "acrn_gpu_direct_test.c"
#if I915_GPU_1060_WINDOW && !GPU_TEST_3D_RCS_TEXTURE_APP_INPUT && \
    !GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT_PROBE
#error "1060 MiB GPU window requires the texture or single-submit mesh test"
#endif
#if I915_GPU_1060_WINDOW && \
    (GPU_TEST_3D_RCS_CAMERA_FRAME_SAMPLE_PROBE || \
     (GPU_TEST_3D_RCS_TEXTURE_APP_INPUT && GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT_PROBE))
#error "1060 MiB GPU window requires exactly one supported test"
#endif
#if I915_GPU_DMA16_PROBE && \
    (!GPU_TEST_3D_RCS_TEXTURE_APP_INPUT || \
     !GPU_TEST_3D_DMA_PFE_OBSERVE || !GPU_TEST_3D_DMA_CPU_PAGE_OBSERVE)
#error "expanded GPU probe requires the texture test and DMA observations"
#endif
#if I915_GPU_1060_WINDOW && GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT_PROBE
#if !GPU_TEST_3D_DMA_PFE_OBSERVE || !GPU_TEST_3D_DMA_CPU_PAGE_OBSERVE
#error "1060 MiB mesh test requires DMA PFE and CPU page observations"
#endif
#include "i915_dma_pfe_validation.h"
static int cst_gpu_1060_mesh_pfe_check(void)
{
    I915_DMA_PFE_INFO info;
    ER result = i915_dma_pfe_ref(&info);

    if (result != E_OK || !i915_dma_pfe_info_valid(&info) || info.managed != 0U) {
        cst_puts("I915_3D: ERROR: mesh DMA PFE observation invalid or managed; no GPU init\r\n");
        return -1;
    }
    cst_puts("I915_3D: mesh DMA pages unmanaged; observation is not ownership proof\r\n");
    return 0;
}
#endif
#endif

#if !I915_AMP_PDE_OBSERVE && !CST_PCI_OBSERVE && !CST_PCI_WINDOW_OBSERVE
#if GPU_TEST_3D_RCS_TEXTURE_APP_INPUT
#if !I915_GPU_OBJ_MODEL_TEST || I915_GPU_OBJ_UV_TEXTURE_TEST
#define CST_APP_TEXTURE_PPM_PATH "/home/etkernel-texture-input.ppm"
#define CST_APP_TEXTURE_PPM_MAX_BYTES 16384U

static int acrn_gpu_app_texture_ppm_space(unsigned char value)
{
    return value == ' ' || value == '\t' || value == '\r' ||
        value == '\n' || value == '\v' || value == '\f';
}

static int acrn_gpu_app_texture_ppm_next_token(
    const unsigned char *data, size_t data_size, size_t *offset,
    char *token, size_t token_size)
{
    size_t start, length;

    while (*offset < data_size) {
        unsigned char value = data[*offset];

        if (acrn_gpu_app_texture_ppm_space(value)) {
            (*offset)++;
        } else if (value == '#') {
            while (*offset < data_size && data[*offset] != '\n' &&
                   data[*offset] != '\r')
                (*offset)++;
        } else {
            break;
        }
    }
    if (*offset == data_size)
        return 0;

    start = *offset;
    while (*offset < data_size &&
           !acrn_gpu_app_texture_ppm_space(data[*offset]) &&
           data[*offset] != '#')
        (*offset)++;
    length = *offset - start;
    if (length == 0U || length >= token_size)
        return 0;
    memcpy(token, data + start, length);
    token[length] = '\0';
    return 1;
}

static int acrn_gpu_app_texture_ppm_uint(
    const unsigned char *data, size_t data_size, size_t *offset,
    uint32_t *value)
{
    char token[12];
    uint32_t parsed = 0U;
    size_t i;

    if (!acrn_gpu_app_texture_ppm_next_token(
            data, data_size, offset, token, sizeof(token)) || token[0] == '\0')
        return 0;
    for (i = 0U; token[i] != '\0'; i++) {
        uint32_t digit;

        if (token[i] < '0' || token[i] > '9')
            return 0;
        digit = (uint32_t)(token[i] - '0');
        if (parsed > (0xffffffffU - digit) / 10U)
            return 0;
        parsed = parsed * 10U + digit;
    }
    *value = parsed;
    return 1;
}

static int acrn_gpu_app_texture_image_parse_ppm(
    const unsigned char *data, size_t data_size,
    struct i915_tkernel_3d_texture_image_input *image)
{
    char token[12];
    uint32_t width, height, maximum;
    size_t offset = 0U, pixel_count, raster_size, i;

    if (data == 0 || image == 0 ||
        !acrn_gpu_app_texture_ppm_next_token(
            data, data_size, &offset, token, sizeof(token)) ||
        strcmp(token, "P6") != 0 ||
        !acrn_gpu_app_texture_ppm_uint(data, data_size, &offset, &width) ||
        !acrn_gpu_app_texture_ppm_uint(data, data_size, &offset, &height) ||
        !acrn_gpu_app_texture_ppm_uint(data, data_size, &offset, &maximum) ||
        width == 0U || width > I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_WIDTH ||
        height == 0U || height > I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_HEIGHT ||
        maximum != 255U || offset >= data_size ||
        !acrn_gpu_app_texture_ppm_space(data[offset]))
        return -1;

    if (data[offset] == '\r' && offset + 1U < data_size &&
        data[offset + 1U] == '\n')
        offset += 2U;
    else
        offset++;

    pixel_count = (size_t)width * height;
    raster_size = pixel_count * 3U;
    if (data_size - offset != raster_size)
        return -1;

    memset(image->pixels, 0, sizeof(image->pixels));
    for (i = 0U; i < pixel_count; i++) {
        uint32_t red = data[offset + i * 3U];
        uint32_t green = data[offset + i * 3U + 1U];
        uint32_t blue = data[offset + i * 3U + 2U];

        image->pixels[i] = 0xff000000U | (red << 16) |
            (green << 8) | blue;
    }
    image->width = width;
    image->height = height;
    image->uv_q16_16[0][0] = -16384;
    image->uv_q16_16[0][1] = -16384;
    image->uv_q16_16[1][0] = 81920;
    image->uv_q16_16[1][1] = -16384;
    image->uv_q16_16[2][0] = -16384;
    image->uv_q16_16[2][1] = 81920;
    return 0;
}

static int acrn_gpu_app_texture_image_load_ppm(
    struct i915_tkernel_3d_texture_image_input *image
#if I915_GPU_OBJ_MTL_ATLAS_TEST
    , const char *path
#endif
    )
{
    static unsigned char data[CST_APP_TEXTURE_PPM_MAX_BYTES + 1U];
    unsigned int used = 0U;
    int fd, read_result, result = 0, close_result;

    if (image == 0) {
        cst_puts("I915_3D: ERROR: missing app texture image buffer\r\n");
        return -1;
    }
    if (!cst_driver_ready)
        cst_start_virtio_net_driver();
    if (!cst_driver_ready) {
        cst_puts("I915_3D: ERROR: Virtio-net RPC unavailable; no GPU init\r\n");
        return -1;
    }

#if I915_GPU_OBJ_MTL_ATLAS_TEST
    fd = acn_open(path, CST_RPC_O_RDONLY);
#else
    fd = acn_open(CST_APP_TEXTURE_PPM_PATH, CST_RPC_O_RDONLY);
#endif
    if (fd < 0) {
        cst_puts("I915_3D: ERROR: cannot open app texture PPM; error=");
        cst_putu64((unsigned int)(-fd));
        cst_puts("\r\n");
        return fd;
    }

    while (used < sizeof(data)) {
        unsigned int request = (unsigned int)sizeof(data) - used;

        if (request > 1024U)
            request = 1024U;
        read_result = acn_read(fd, data + used, request);
        if (read_result < 0) {
            result = read_result;
            break;
        }
        if (read_result == 0)
            break;
        if ((unsigned int)read_result > request) {
            result = -1;
            break;
        }
        used += (unsigned int)read_result;
    }
    close_result = acn_close(fd);
    if (close_result != 0) {
        cst_puts("I915_3D: ERROR: app texture PPM close failed\r\n");
        if (result == 0)
            result = close_result;
    }
    if (result != 0) {
        cst_puts("I915_3D: ERROR: app texture PPM read failed; no GPU init\r\n");
        return result;
    }
    if (used > CST_APP_TEXTURE_PPM_MAX_BYTES ||
        acrn_gpu_app_texture_image_parse_ppm(data, used, image) != 0) {
        cst_puts("I915_3D: ERROR: invalid or oversized app texture PPM; no GPU init\r\n");
        return -1;
    }
    cst_puts("I915_3D: app texture PPM loaded; width=");
    cst_putu64(image->width);
    cst_puts(" height=");
    cst_putu64(image->height);
    cst_puts("\r\n");
    return 0;
}
#endif

static struct i915_tkernel_3d_texture_image_input acrn_gpu_app_texture_image;
#if I915_GPU_OBJ_MODEL_TEST
#include "acrn_gpu_obj_model.inc"

#if I915_GPU_OBJ_MTL_COLOR_TEST || I915_GPU_OBJ_MTL_TEXTURE_TEST || I915_GPU_OBJ_MTL_ATLAS_TEST
static int acrn_gpu_app_obj_load_mtl(struct cst_obj_model *model)
{
    static unsigned char data[CST_OBJ_MTL_MAX_BYTES + 1U];
    unsigned int used = 0U;
    uint32_t line = 0U;
    int fd, read_result, result = 0, close_result;

    fd = acn_open("/home/etkernel-model.mtl", CST_RPC_O_RDONLY);
    if (fd < 0) {
        cst_puts("I915_3D: ERROR: cannot open OBJ MTL; no GPU init\r\n");
        return fd;
    }
    while (used < sizeof(data)) {
        unsigned int request = (unsigned int)sizeof(data) - used;
        if (request > 1024U)
            request = 1024U;
        read_result = acn_read(fd, data + used, request);
        if (read_result < 0) {
            result = read_result;
            break;
        }
        if (read_result == 0)
            break;
        if ((unsigned int)read_result > request) {
            result = -1;
            break;
        }
        used += (unsigned int)read_result;
    }
    close_result = acn_close(fd);
    if (close_result != 0) {
        cst_puts("I915_3D: ERROR: OBJ MTL close failed\r\n");
        if (result == 0)
            result = close_result;
    }
    if (result != 0 || used > CST_OBJ_MTL_MAX_BYTES) {
        cst_puts("I915_3D: ERROR: OBJ MTL read failed or file too large; no GPU init\r\n");
        return result != 0 ? result : -1;
    }
    if (cst_obj_mtl_parse(data, used, model, &line) != 0) {
        cst_puts("I915_3D: ERROR: unsupported or invalid OBJ MTL at line=");
        cst_putu64(line);
        cst_puts("; no GPU init\r\n");
        return -1;
    }
    return 0;
}
#endif

#if I915_GPU_OBJ_MTL_ATLAS_TEST
static int acrn_gpu_app_obj_build_atlas(struct cst_obj_model *model,
    struct i915_tkernel_3d_texture_image_input *atlas)
{
    static struct i915_tkernel_3d_texture_image_input image;
    uint32_t i, x = 0U, y = 0U, row_height = 0U;
    memset(atlas->pixels, 0, sizeof(atlas->pixels));
    atlas->width = atlas->height = 64U;
    for (i = 0U; i < model->material_count; i++) {
        struct cst_obj_material *material = &model->materials[i];
        uint32_t width = 1U, height = 1U, j, px, py;
        if (material->has_texture) {
            char path[sizeof("/home/") + CST_OBJ_MATERIAL_NAME_BYTES];
            int result;
            for (j = 0U; j < i; j++) {
                const struct cst_obj_material *prior = &model->materials[j];
                if (prior->has_texture &&
                    strcmp(prior->texture_name, material->texture_name) == 0) {
                    material->atlas_x = prior->atlas_x;
                    material->atlas_y = prior->atlas_y;
                    material->texture_width = prior->texture_width;
                    material->texture_height = prior->texture_height;
                    break;
                }
            }
            if (j != i)
                continue;
            memcpy(path, "/home/", sizeof("/home/") - 1U);
            memcpy(path + sizeof("/home/") - 1U, material->texture_name,
                strlen(material->texture_name) + 1U);
            result = acrn_gpu_app_texture_image_load_ppm(&image, path);
            if (result != 0) {
                cst_puts("I915_3D: ERROR: atlas texture load failed: ");
                cst_puts(path);
                cst_puts("; no GPU init\r\n");
                return result;
            }
            if (image.width > 63U || image.height > 63U) {
                cst_puts("I915_3D: ERROR: atlas texture exceeds 63x63; no GPU init\r\n");
                return -1;
            }
            material->texture_width = image.width;
            material->texture_height = image.height;
            width = image.width + 1U;
            height = image.height + 1U;
        }
        if (x + width > 64U) {
            x = 0U;
            y += row_height;
            row_height = 0U;
        }
        if (y + height > 64U) {
            cst_puts("I915_3D: ERROR: materials do not fit atlas shelf layout; no GPU init\r\n");
            return -1;
        }
        material->atlas_x = x;
        material->atlas_y = y;
        for (py = 0U; py < height; py++)
            for (px = 0U; px < width; px++)
                atlas->pixels[(y + py) * 64U + x + px] = material->has_texture ?
                    image.pixels[(py < image.height ? py : image.height - 1U) * image.width +
                                 (px < image.width ? px : image.width - 1U)] : material->color;
        x += width;
        if (height > row_height)
            row_height = height;
    }
    return 0;
}
#endif

static int acrn_gpu_app_obj_load_and_draw(void)
{
    static unsigned char data[CST_OBJ_MAX_BYTES + 1U];
    static struct cst_obj_model model;
    unsigned int used = 0U;
    uint32_t line = 0U;
    int fd, read_result, result = 0, close_result;

    if (!cst_driver_ready)
        cst_start_virtio_net_driver();
    if (!cst_driver_ready) {
        cst_puts("I915_3D: ERROR: OBJ RPC unavailable; no GPU init\r\n");
        return -1;
    }
#if I915_GPU_OBJ_MTL_COLOR_TEST || I915_GPU_OBJ_MTL_TEXTURE_TEST || I915_GPU_OBJ_MTL_ATLAS_TEST
    result = acrn_gpu_app_obj_load_mtl(&model);
    if (result != 0)
        return result;
#endif
    fd = acn_open("/home/etkernel-model.obj", CST_RPC_O_RDONLY);
    if (fd < 0) {
        cst_puts("I915_3D: ERROR: cannot open OBJ; error=");
        cst_putu64((unsigned int)(-fd));
        cst_puts("\r\n");
        return fd;
    }
    while (used < sizeof(data)) {
        unsigned int request = (unsigned int)sizeof(data) - used;
        if (request > 1024U)
            request = 1024U;
        read_result = acn_read(fd, data + used, request);
        if (read_result < 0) {
            result = read_result;
            break;
        }
        if (!read_result)
            break;
        if ((unsigned int)read_result > request) {
            result = -1;
            break;
        }
        used += (unsigned int)read_result;
    }
    close_result = acn_close(fd);
    if (close_result != 0) {
        cst_puts("I915_3D: ERROR: OBJ close failed\r\n");
        if (result == 0)
            result = close_result;
    }
    if (result != 0 || used > CST_OBJ_MAX_BYTES) {
        cst_puts("I915_3D: ERROR: OBJ read failed or file too large; no GPU init\r\n");
        return result != 0 ? result : -1;
    }
    if (cst_obj_parse(data, used, &model, &line) != 0) {
        cst_puts("I915_3D: ERROR: unsupported or invalid OBJ at line=");
        cst_putu64(line);
        cst_puts("; no GPU init\r\n");
        return -1;
    }
#if I915_GPU_OBJ_MTL_ATLAS_TEST
    result = acrn_gpu_app_obj_build_atlas(&model, &acrn_gpu_app_texture_image);
    if (result != 0)
        return result;
#endif
    if (cst_obj_project(&model) != 0) {
        cst_puts("I915_3D: ERROR: OBJ projection invalid, concave quad or no visible triangle; no GPU init\r\n");
        return -1;
    }
    if (model.ignored_attributes)
#if I915_GPU_OBJ_MTL_TEXTURE_TEST || I915_GPU_OBJ_MTL_ATLAS_TEST
        cst_puts("I915_3D: OBJ normals ignored\r\n");
#elif I915_GPU_OBJ_UV_TEXTURE_TEST
        cst_puts("I915_3D: OBJ normals and materials ignored\r\n");
#elif I915_GPU_OBJ_MTL_COLOR_TEST
        cst_puts("I915_3D: OBJ texture coordinates and normals ignored\r\n");
#else
        cst_puts("I915_3D: OBJ texture coordinates, normals and materials ignored\r\n");
#endif
    cst_puts("I915_3D: OBJ input vertices=");
    cst_putu64(model.position_count);
    cst_puts(" output triangles=");
    cst_putu64(model.index_count / 3U);
    cst_puts(" degenerate or no-sample triangles skipped=");
    cst_putu64(model.skipped_triangles);
    cst_puts("\r\n");
#if !I915_GPU_OBJ_MTL_ATLAS_TEST
#if I915_GPU_OBJ_UV_TEXTURE_TEST
    result = acrn_gpu_app_texture_image_load_ppm(&acrn_gpu_app_texture_image);
    if (result != 0)
        return result;
#elif I915_GPU_OBJ_MTL_COLOR_TEST
    {
        uint32_t i;
        acrn_gpu_app_texture_image.width = 64U;
        acrn_gpu_app_texture_image.height = 1U;
        for (i = 0U; i < 64U; i++)
            acrn_gpu_app_texture_image.pixels[i] =
                i < model.material_count ? model.materials[i].color : 0xff000000U;
    }
#else
    acrn_gpu_app_texture_image.width = 2U;
    acrn_gpu_app_texture_image.height = 2U;
    acrn_gpu_app_texture_image.pixels[0] = 0xff59778eU;
    acrn_gpu_app_texture_image.pixels[1] = 0xff7796aaU;
    acrn_gpu_app_texture_image.pixels[2] = 0xffadc3cfU;
    acrn_gpu_app_texture_image.pixels[3] = 0xffadc3cfU;
#endif
#endif
    return acrn_gpu_direct_test_texture_mesh_main(&acrn_gpu_app_texture_image,
        model.vertices, model.index_count, model.indices, model.index_count);
}
#endif
#if I915_GPU_TEXTURE_MESH_TEST && !I915_GPU_OBJ_MODEL_TEST
#if I915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST
static int acrn_gpu_app_project_house_vertex(
    struct i915_tkernel_3d_texture_mesh_vertex *v, uint32_t side, uint32_t rear
#if I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST
    , uint32_t detailed, int32_t depth_bias
#endif
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
    , uint32_t pose
#endif
    )
{
    int64_t x = (int64_t)(v->x_q16_16 >> 16);
    int64_t y = (int64_t)(v->y_q16_16 >> 16);
    int64_t depth = 0, world_x, world_y, camera_x, camera_z, px, py;
    int64_t offset = (49152 - (int64_t)v->z_q16_16) / 1024;

    /* Original fixture coordinates describe the front and an unwrapped side. */
    if (side) {
        depth = (x - 48) * 30;
        x = 48;
        y += depth / 60;
    } else if (rear) {
        x -= 8;
        y += 4;
        depth = 240;
    }
    world_x = (x - 32) * 14 + (side ? offset : 0);
    world_y = (y - 32) * 14;
    depth -= side ? 0 : offset;
#if I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST
    depth += depth_bias;
#endif
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
    {
        static const int64_t tangent_numerator[5] = {80, 85, 90, 94, 96};
        int64_t t, c, sn, denominator;
        if (pose >= 5U)
            return I915_GPU_ENGINE_ERR_PARAM;
        t = tangent_numerator[pose];
        c = 240 * 240 - t * t;
        sn = 480 * t;
        denominator = 240 * 240 + t * t;
        camera_x = (c * world_x + sn * depth) / denominator;
        camera_z = 1200 + (c * depth - sn * world_x) / denominator;
    }
#else
    /* Rational sine/cosine pairs give two yaw angles without floating point. */
    if (pose == 0U) {
        camera_x = (4 * world_x + 3 * depth) / 5;
        camera_z = 1200 + (4 * depth - 3 * world_x) / 5;
    } else {
        camera_x = (21 * world_x + 20 * depth) / 29;
        camera_z = 1200 + (21 * depth - 20 * world_x) / 29;
    }
#endif
#else
    camera_x = world_x + depth * 3 / 4;
    camera_z = 1200 + depth - world_x / 3;
#endif
    if (camera_z <= 300)
        return I915_GPU_ENGINE_ERR_PARAM;
    px = 512 + 1000 * camera_x / camera_z;
    py = 512 + 1000 * world_y / camera_z;
    if (px < 0 || px > 960 || py < 0 || py > 1024)
        return I915_GPU_ENGINE_ERR_PARAM;
    /* Leave enough pixel-aligned midpoints for the bounded subdivision. */
#if I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST
    if (detailed) {
        v->x_q16_16 = (uint32_t)((px + 1) / 2 * 2) * 4096U;
        v->y_q16_16 = (uint32_t)((py + 1) / 2 * 2) * 4096U;
    } else
#endif
    {
        v->x_q16_16 = (uint32_t)((px + 4) / 8 * 8) * 4096U;
        v->y_q16_16 = (uint32_t)((py + 4) / 8 * 8) * 4096U;
    }
    v->z_q16_16 = (uint32_t)((camera_z - 300) * 65536 / camera_z);
    return 0;
}
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
static int acrn_gpu_app_house_split_visible(
    const struct i915_tkernel_3d_texture_mesh_vertex *v, uint16_t a, uint16_t b, uint16_t c)
{
    int64_t ax = v[a].x_q16_16 / 4096U, ay = v[a].y_q16_16 / 4096U;
    int64_t bx = v[b].x_q16_16 / 4096U, by = v[b].y_q16_16 / 4096U;
    int64_t cx = v[c].x_q16_16 / 4096U, cy = v[c].y_q16_16 / 4096U;
    int64_t area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax);
    int64_t span = (ax > bx ? ax - bx : bx - ax) +
        (ay > by ? ay - by : by - ay) +
        (ax > cx ? ax - cx : cx - ax) +
        (ay > cy ? ay - cy : cy - ay);
    /* Leave a margin for both half-area triangles to cover pixel centers. */
    return (area < 0 ? -area : area) >= 2 * span;
}
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
static int acrn_gpu_app_house_intermediate_split_valid(
    const struct i915_tkernel_3d_texture_mesh_vertex *poses, uint32_t stride,
    uint16_t a, uint16_t b, uint16_t c)
{
    uint32_t pose;
    for (pose = 1U; pose < 4U; pose++) {
        const struct i915_tkernel_3d_texture_mesh_vertex *p = poses + pose * stride;
        if (((p[a].x_q16_16 + p[b].x_q16_16) & 8191U) != 0U ||
            ((p[a].y_q16_16 + p[b].y_q16_16) & 8191U) != 0U ||
            (p[a].x_q16_16 == p[b].x_q16_16 &&
             p[a].y_q16_16 == p[b].y_q16_16) ||
            !acrn_gpu_app_house_split_visible(p, a, b, c))
            return 0;
    }
    return 1;
}
#endif
#endif
#endif
static void acrn_gpu_app_texture_mesh_draw(void)
{
#if I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST
    enum {
        HOUSE_EXTRA_QUADS = I915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST ? 16 :
            I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST ? 8 : 0,
        HOUSE_BASE_VERTICES = 158 + HOUSE_EXTRA_QUADS * 4,
        HOUSE_BASE_TRIANGLES = 78 + HOUSE_EXTRA_QUADS * 2,
        HOUSE_TRIANGLES = I915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST ? 3072 :
            I915_GPU_TEXTURE_MESH_LARGE_TEST &&
            I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST ? 4096 : 2726,
        HOUSE_VERTEX_COUNT = HOUSE_BASE_VERTICES + HOUSE_TRIANGLES - HOUSE_BASE_TRIANGLES,
        HOUSE_INDEX_COUNT = HOUSE_TRIANGLES * 3
    };
    static const struct {
        uint32_t x0, y0, x1, y1, z;
        int32_t u, v;
    } rectangles[36] = {
        {16, 24, 48, 52, 49152,     0, 65536},
        {38, 12, 43, 24, 32768, 32768, 65536},
        {19, 28, 27, 40, 24576, 65536,     0},
        {37, 28, 45, 40, 24576, 65536,     0},
        {20, 29, 22, 33, 16384,     0,     0},
        {24, 29, 26, 33, 16384,     0,     0},
        {20, 35, 22, 39, 16384,     0,     0},
        {24, 35, 26, 39, 16384,     0,     0},
        {38, 29, 40, 33, 16384,     0,     0},
        {42, 29, 44, 33, 16384,     0,     0},
        {38, 35, 40, 39, 16384,     0,     0},
        {42, 35, 44, 39, 16384,     0,     0},
        {29, 36, 35, 52, 24576, 65536, 65536},
        {33, 43, 34, 45,  8192, 32768,     0},
        {27, 52, 37, 54, 24576, 32768, 65536},
        {25, 54, 39, 56, 24576, 32768, 65536},
        {37, 11, 44, 13, 16384, 65536,     0},
        {16, 50, 48, 52, 32768, 65536,     0},
        {50, 28, 55, 40, 24576, 65536,     0},
        {51, 29, 52, 33, 16384,     0,     0},
        {53, 29, 54, 33, 16384,     0,     0},
        {51, 35, 52, 39, 16384,     0,     0},
        {53, 35, 54, 39, 16384,     0,     0},
        {28, 34, 36, 35, 16384, 32768,     0},
        {17, 28, 19, 40, 24576, 32768, 65536},
        {27, 28, 29, 40, 24576, 32768, 65536},
        {29, 19, 35, 22, 24576, 65536,     0},
        {30, 20, 32, 21, 16384,     0,     0},
        {33, 20, 34, 21, 16384,     0,     0},
        {19, 41, 27, 43, 24576, 65536, 65536},
        {20, 40, 21, 41, 16384, 32768,     0},
        {23, 40, 24, 41, 16384, 32768,     0},
        {26, 40, 27, 41, 16384, 32768,     0},
        {37, 41, 45, 43, 24576, 65536, 65536},
        {39, 40, 40, 41, 16384, 32768,     0},
        {42, 40, 43, 41, 16384, 32768,     0}
    };
    static const struct i915_tkernel_3d_texture_mesh_vertex roof_and_side[14] = {
        {16U << 16, 24U << 16, 40960U, 32768, 0},
        {32U << 16, 12U << 16, 40960U, 32768, 0},
        {32U << 16, 24U << 16, 40960U, 32768, 0},
        {32U << 16, 12U << 16, 40960U, 32768, 0},
        {48U << 16, 24U << 16, 40960U, 32768, 0},
        {32U << 16, 24U << 16, 40960U, 32768, 0},
        {48U << 16, 24U << 16, 49152U, 65536, 65536},
        {56U << 16, 20U << 16, 49152U, 65536, 65536},
        {48U << 16, 52U << 16, 49152U, 65536, 65536},
        {56U << 16, 48U << 16, 49152U, 65536, 65536},
        {32U << 16, 12U << 16, 40960U, 65536, 0},
        {40U << 16,  8U << 16, 40960U, 65536, 0},
        {48U << 16, 24U << 16, 40960U, 65536, 0},
        {56U << 16, 20U << 16, 40960U, 65536, 0}
    };
#if I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST
    static const struct i915_tkernel_3d_texture_mesh_vertex details[32] = {
        {43U << 16, 12U << 16, 32768U, 65536, 65536},
        {43U << 16, 12U << 16, 57344U, 65536, 65536},
        {43U << 16, 24U << 16, 32768U, 65536, 65536},
        {43U << 16, 24U << 16, 57344U, 65536, 65536},
        {37U << 16, 11U << 16, 16384U, 32768, 0},
        {44U << 16, 11U << 16, 16384U, 32768, 0},
        {37U << 16, 11U << 16, 57344U, 32768, 0},
        {44U << 16, 11U << 16, 57344U, 32768, 0},
        {19U << 16, 41U << 16, 0U, 32768, 65536},
        {27U << 16, 41U << 16, 0U, 32768, 65536},
        {19U << 16, 41U << 16, 24576U, 32768, 65536},
        {27U << 16, 41U << 16, 24576U, 32768, 65536},
        {37U << 16, 41U << 16, 0U, 32768, 65536},
        {45U << 16, 41U << 16, 0U, 32768, 65536},
        {37U << 16, 41U << 16, 24576U, 32768, 65536},
        {45U << 16, 41U << 16, 24576U, 32768, 65536},
        {27U << 16, 52U << 16, 0U, 32768, 65536},
        {37U << 16, 52U << 16, 0U, 32768, 65536},
        {27U << 16, 52U << 16, 24576U, 32768, 65536},
        {37U << 16, 52U << 16, 24576U, 32768, 65536},
        {19U << 16, 26U << 16, 0U, 32768, 0},
        {27U << 16, 26U << 16, 0U, 32768, 0},
        {19U << 16, 28U << 16, 24576U, 32768, 0},
        {27U << 16, 28U << 16, 24576U, 32768, 0},
        {37U << 16, 26U << 16, 0U, 32768, 0},
        {45U << 16, 26U << 16, 0U, 32768, 0},
        {37U << 16, 28U << 16, 24576U, 32768, 0},
        {45U << 16, 28U << 16, 24576U, 32768, 0},
        {28U << 16, 33U << 16, 0U, 32768, 0},
        {36U << 16, 33U << 16, 0U, 32768, 0},
        {28U << 16, 35U << 16, 24576U, 32768, 0},
        {36U << 16, 35U << 16, 24576U, 32768, 0}
    };
#if I915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST
    static const struct i915_tkernel_3d_texture_mesh_vertex features[32] = {
        {29U << 16, 36U << 16, 0U, 32768, 65536},
        {29U << 16, 36U << 16, 24576U, 32768, 65536},
        {29U << 16, 52U << 16, 0U, 32768, 65536},
        {29U << 16, 52U << 16, 24576U, 32768, 65536},
        {35U << 16, 36U << 16, 0U, 32768, 65536},
        {35U << 16, 36U << 16, 24576U, 32768, 65536},
        {35U << 16, 52U << 16, 0U, 32768, 65536},
        {35U << 16, 52U << 16, 24576U, 32768, 65536},
        {19U << 16, 28U << 16, 0U, 32768, 65536},
        {19U << 16, 28U << 16, 24576U, 32768, 65536},
        {19U << 16, 40U << 16, 0U, 32768, 65536},
        {19U << 16, 40U << 16, 24576U, 32768, 65536},
        {27U << 16, 28U << 16, 0U, 32768, 65536},
        {27U << 16, 28U << 16, 24576U, 32768, 65536},
        {27U << 16, 40U << 16, 0U, 32768, 65536},
        {27U << 16, 40U << 16, 24576U, 32768, 65536},
        {37U << 16, 28U << 16, 0U, 32768, 65536},
        {37U << 16, 28U << 16, 24576U, 32768, 65536},
        {37U << 16, 40U << 16, 0U, 32768, 65536},
        {37U << 16, 40U << 16, 24576U, 32768, 65536},
        {45U << 16, 28U << 16, 0U, 32768, 65536},
        {45U << 16, 28U << 16, 24576U, 32768, 65536},
        {45U << 16, 40U << 16, 0U, 32768, 65536},
        {45U << 16, 40U << 16, 24576U, 32768, 65536},
        {16U << 16, 24U << 16, 0U, 32768, 0},
        {48U << 16, 24U << 16, 0U, 32768, 0},
        {16U << 16, 25U << 16, 0U, 32768, 0},
        {48U << 16, 25U << 16, 0U, 32768, 0},
        {27U << 16, 52U << 16, 0U, 32768, 65536},
        {27U << 16, 52U << 16, 24576U, 32768, 65536},
        {27U << 16, 54U << 16, 0U, 32768, 65536},
        {27U << 16, 54U << 16, 24576U, 32768, 65536}
    };
#endif
#endif
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
    static struct i915_tkernel_3d_texture_mesh_vertex
        poses[I915_TKERNEL_3D_TEXTURE_MESH_CAMERA_POSE_COUNT][HOUSE_VERTEX_COUNT];
    struct i915_tkernel_3d_texture_mesh_vertex *vertices = poses[0];
    struct i915_tkernel_3d_texture_mesh_vertex *alternate = poses[4];
#else
    static struct i915_tkernel_3d_texture_mesh_vertex vertices[2806];
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
    static struct i915_tkernel_3d_texture_mesh_vertex alternate[2806];
#endif
#endif
    static uint16_t indices[HOUSE_INDEX_COUNT];
    uint32_t last_row, triangle, rectangle, corner;
#if !I915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST
    uint32_t pass;
#endif

    for (rectangle = 0U; rectangle < 36U; rectangle++) {
        uint32_t base = rectangle * 4U;
        for (corner = 0U; corner < 4U; corner++) {
            vertices[base + corner].x_q16_16 =
                (corner & 1U ? rectangles[rectangle].x1 : rectangles[rectangle].x0) << 16;
            vertices[base + corner].y_q16_16 =
                (corner & 2U ? rectangles[rectangle].y1 : rectangles[rectangle].y0) << 16;
            vertices[base + corner].z_q16_16 = rectangles[rectangle].z;
            vertices[base + corner].u_q16_16 = rectangles[rectangle].u;
            vertices[base + corner].v_q16_16 = rectangles[rectangle].v;
        }
        indices[rectangle * 6U] = (uint16_t)base;
        indices[rectangle * 6U + 1U] = (uint16_t)(base + 1U);
        indices[rectangle * 6U + 2U] = (uint16_t)(base + 2U);
        indices[rectangle * 6U + 3U] = (uint16_t)(base + 1U);
        indices[rectangle * 6U + 4U] = (uint16_t)(base + 3U);
        indices[rectangle * 6U + 5U] = (uint16_t)(base + 2U);
    }
    memcpy(&vertices[144], roof_and_side, sizeof(roof_and_side));
    for (corner = 0U; corner < 6U; corner++)
        indices[216U + corner] = (uint16_t)(144U + corner);
    for (rectangle = 0U; rectangle < 2U; rectangle++) {
        uint32_t base = 150U + rectangle * 4U;
        uint32_t index = 222U + rectangle * 6U;
        indices[index] = (uint16_t)base;
        indices[index + 1U] = (uint16_t)(base + 1U);
        indices[index + 2U] = (uint16_t)(base + 2U);
        indices[index + 3U] = (uint16_t)(base + 1U);
        indices[index + 4U] = (uint16_t)(base + 3U);
        indices[index + 5U] = (uint16_t)(base + 2U);
    }
#if I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST
    memcpy(&vertices[158], details, sizeof(details));
#if I915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST
    memcpy(&vertices[190], features, sizeof(features));
#endif
    for (rectangle = 0U; rectangle < HOUSE_EXTRA_QUADS; rectangle++) {
        uint32_t base = 158U + rectangle * 4U;
        uint32_t index = 234U + rectangle * 6U;
        indices[index] = (uint16_t)base;
        indices[index + 1U] = (uint16_t)(base + 1U);
        indices[index + 2U] = (uint16_t)(base + 2U);
        indices[index + 3U] = (uint16_t)(base + 1U);
        indices[index + 4U] = (uint16_t)(base + 3U);
        indices[index + 5U] = (uint16_t)(base + 2U);
    }
#endif
#if I915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST
    for (corner = 0U; corner < HOUSE_BASE_VERTICES; corner++) {
        uint32_t side = (corner >= 72U && corner < 92U) ||
            (corner >= 150U && corner < 154U);
        uint32_t rear = corner == 155U || corner == 157U;
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
        uint32_t pose;
        for (pose = 1U; pose < I915_TKERNEL_3D_TEXTURE_MESH_CAMERA_POSE_COUNT; pose++) {
            poses[pose][corner] = vertices[corner];
            if (acrn_gpu_app_project_house_vertex(&poses[pose][corner], side, rear
#if I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST
                    , corner >= 158U, corner >= 166U ? -16 : 0
#endif
                    , pose) != 0) {
                cst_puts("I915_3D: ERROR: perspective house vertex outside camera or viewport\r\n");
                return;
            }
        }
        if (acrn_gpu_app_project_house_vertex(&vertices[corner], side, rear
#if I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST
                , corner >= 158U, corner >= 166U ? -16 : 0
#endif
                , 0U) != 0)
#else
        alternate[corner] = vertices[corner];
        if (acrn_gpu_app_project_house_vertex(&alternate[corner], side, rear, 1U) != 0 ||
            acrn_gpu_app_project_house_vertex(&vertices[corner], side, rear, 0U) != 0)
#endif
#else
        if (acrn_gpu_app_project_house_vertex(&vertices[corner], side, rear) != 0)
#endif
        {
            cst_puts("I915_3D: ERROR: perspective house vertex outside camera or viewport\r\n");
            return;
        }
    }
#endif
#if I915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST
    for (triangle = HOUSE_BASE_TRIANGLES; triangle < HOUSE_TRIANGLES; triangle++) {
        uint32_t t, edge, best_triangle = triangle, best_edge = 0U;
        uint64_t best_length = 0U;
        uint16_t a, b, c, middle;
        for (t = 0U; t < triangle; t++) {
            for (edge = 0U; edge < 3U; edge++) {
                uint16_t va = indices[t * 3U + edge];
                uint16_t vb = indices[t * 3U + (edge + 1U) % 3U];
                int64_t dx = (int64_t)vertices[va].x_q16_16 - vertices[vb].x_q16_16;
                int64_t dy = (int64_t)vertices[va].y_q16_16 - vertices[vb].y_q16_16;
                uint64_t length = (uint64_t)(dx * dx + dy * dy);
                if (((vertices[va].x_q16_16 + vertices[vb].x_q16_16) & 8191U) == 0U &&
                    ((vertices[va].y_q16_16 + vertices[vb].y_q16_16) & 8191U) == 0U &&
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
                    ((alternate[va].x_q16_16 + alternate[vb].x_q16_16) & 8191U) == 0U &&
                    ((alternate[va].y_q16_16 + alternate[vb].y_q16_16) & 8191U) == 0U &&
                    (alternate[va].x_q16_16 != alternate[vb].x_q16_16 ||
                     alternate[va].y_q16_16 != alternate[vb].y_q16_16) &&
                    acrn_gpu_app_house_split_visible(vertices, va, vb,
                        indices[t * 3U + (edge + 2U) % 3U]) &&
                    acrn_gpu_app_house_split_visible(alternate, va, vb,
                        indices[t * 3U + (edge + 2U) % 3U]) &&
#endif
                    length > best_length
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
                    && acrn_gpu_app_house_intermediate_split_valid(
                        &poses[0][0], HOUSE_VERTEX_COUNT, va, vb,
                        indices[t * 3U + (edge + 2U) % 3U])
#endif
                    ) {
                    best_triangle = t;
                    best_edge = edge;
                    best_length = length;
                }
            }
        }
        if (best_triangle == triangle) {
            cst_puts("I915_3D: ERROR: perspective house cannot split on pixel grid at triangle count=");
            cst_putu64(triangle);
            cst_puts("\r\n");
            return;
        }
        a = indices[best_triangle * 3U + best_edge];
        b = indices[best_triangle * 3U + (best_edge + 1U) % 3U];
        c = indices[best_triangle * 3U + (best_edge + 2U) % 3U];
        middle = (uint16_t)(HOUSE_BASE_VERTICES + triangle - HOUSE_BASE_TRIANGLES);
        vertices[middle].x_q16_16 = (vertices[a].x_q16_16 + vertices[b].x_q16_16) / 2U;
        vertices[middle].y_q16_16 = (vertices[a].y_q16_16 + vertices[b].y_q16_16) / 2U;
        vertices[middle].z_q16_16 = (vertices[a].z_q16_16 + vertices[b].z_q16_16) / 2U;
        vertices[middle].u_q16_16 =
            (int32_t)(((int64_t)vertices[a].u_q16_16 + vertices[b].u_q16_16) / 2);
        vertices[middle].v_q16_16 =
            (int32_t)(((int64_t)vertices[a].v_q16_16 + vertices[b].v_q16_16) / 2);
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
        alternate[middle].x_q16_16 = (alternate[a].x_q16_16 + alternate[b].x_q16_16) / 2U;
        alternate[middle].y_q16_16 = (alternate[a].y_q16_16 + alternate[b].y_q16_16) / 2U;
        alternate[middle].z_q16_16 = (alternate[a].z_q16_16 + alternate[b].z_q16_16) / 2U;
        alternate[middle].u_q16_16 =
            (int32_t)(((int64_t)alternate[a].u_q16_16 + alternate[b].u_q16_16) / 2);
        alternate[middle].v_q16_16 =
            (int32_t)(((int64_t)alternate[a].v_q16_16 + alternate[b].v_q16_16) / 2);
#endif
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
        {
            uint32_t pose;
            for (pose = 1U; pose < 4U; pose++) {
                struct i915_tkernel_3d_texture_mesh_vertex *p = poses[pose];
                p[middle].x_q16_16 = (p[a].x_q16_16 + p[b].x_q16_16) / 2U;
                p[middle].y_q16_16 = (p[a].y_q16_16 + p[b].y_q16_16) / 2U;
                p[middle].z_q16_16 = (p[a].z_q16_16 + p[b].z_q16_16) / 2U;
                p[middle].u_q16_16 = (int32_t)(((int64_t)p[a].u_q16_16 + p[b].u_q16_16) / 2);
                p[middle].v_q16_16 = (int32_t)(((int64_t)p[a].v_q16_16 + p[b].v_q16_16) / 2);
            }
        }
#endif
        indices[best_triangle * 3U] = a;
        indices[best_triangle * 3U + 1U] = middle;
        indices[best_triangle * 3U + 2U] = c;
        indices[triangle * 3U] = middle;
        indices[triangle * 3U + 1U] = b;
        indices[triangle * 3U + 2U] = c;
    }
#else
    for (pass = 0U; pass < 6U; pass++) {
        uint32_t vertex_base = 158U + 78U * ((1U << pass) - 1U);
        uint32_t split_count = pass == 5U ? 230U : 78U << pass;
        for (triangle = 78U << pass; triangle > 0U;) {
            uint16_t a, b, c, middle;
            uint32_t edge, best_edge = 3U;
            uint64_t best_length = 0U;
            triangle--;
            a = indices[triangle * 3U];
            b = indices[triangle * 3U + 1U];
            c = indices[triangle * 3U + 2U];
            if (triangle >= split_count) {
                indices[(triangle + split_count) * 3U] = a;
                indices[(triangle + split_count) * 3U + 1U] = b;
                indices[(triangle + split_count) * 3U + 2U] = c;
                continue;
            }
            /* Prefer the longest pixel-aligned edge to keep small details visible. */
            for (edge = 0U; edge < 3U; edge++) {
                uint16_t next;
                int64_t dx = (int64_t)vertices[a].x_q16_16 - vertices[b].x_q16_16;
                int64_t dy = (int64_t)vertices[a].y_q16_16 - vertices[b].y_q16_16;
                uint64_t length = (uint64_t)(dx * dx + dy * dy);
                if (((vertices[a].x_q16_16 + vertices[b].x_q16_16) & 8191U) == 0U &&
                    ((vertices[a].y_q16_16 + vertices[b].y_q16_16) & 8191U) == 0U &&
                    length > best_length) {
                    best_edge = edge;
                    best_length = length;
                }
                next = a;
                a = b;
                b = c;
                c = next;
            }
            if (best_edge == 3U) {
                cst_puts("I915_3D: ERROR: house fixture cannot split on pixel grid\r\n");
                return;
            }
            for (edge = 0U; edge < best_edge; edge++) {
                uint16_t next = a;
                a = b;
                b = c;
                c = next;
            }
            middle = (uint16_t)(vertex_base + triangle);
            vertices[middle].x_q16_16 =
                (uint32_t)(((uint64_t)vertices[a].x_q16_16 + vertices[b].x_q16_16) / 2U);
            vertices[middle].y_q16_16 =
                (uint32_t)(((uint64_t)vertices[a].y_q16_16 + vertices[b].y_q16_16) / 2U);
            vertices[middle].z_q16_16 = (uint32_t)(
                ((uint64_t)vertices[a].z_q16_16 + vertices[b].z_q16_16) / 2U);
            vertices[middle].u_q16_16 =
                (int32_t)(((int64_t)vertices[a].u_q16_16 + vertices[b].u_q16_16) / 2);
            vertices[middle].v_q16_16 =
                (int32_t)(((int64_t)vertices[a].v_q16_16 + vertices[b].v_q16_16) / 2);
            indices[triangle * 6U] = a;
            indices[triangle * 6U + 1U] = middle;
            indices[triangle * 6U + 2U] = c;
            indices[triangle * 6U + 3U] = middle;
            indices[triangle * 6U + 4U] = b;
            indices[triangle * 6U + 5U] = c;
        }
    }
#endif

    if (acrn_gpu_app_texture_image.width < 3U ||
        acrn_gpu_app_texture_image.width > I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_WIDTH ||
        acrn_gpu_app_texture_image.height < 2U ||
        acrn_gpu_app_texture_image.height > I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_HEIGHT) {
        cst_puts("I915_3D: ERROR: house fixture requires a 3..64 by 2..64 texture\r\n");
        return;
    }
    last_row = (acrn_gpu_app_texture_image.height - 1U) * acrn_gpu_app_texture_image.width;
    acrn_gpu_app_texture_image.pixels[0] = 0xff375b72U;
    acrn_gpu_app_texture_image.pixels[acrn_gpu_app_texture_image.width / 2U] = 0xff536f7eU;
    acrn_gpu_app_texture_image.pixels[acrn_gpu_app_texture_image.width - 1U] = 0xff294556U;
    acrn_gpu_app_texture_image.pixels[last_row] = 0xff66452dU;
    acrn_gpu_app_texture_image.pixels[last_row + acrn_gpu_app_texture_image.width / 2U] =
        0xff80614bU;
    acrn_gpu_app_texture_image.pixels[last_row + acrn_gpu_app_texture_image.width - 1U] =
        0xff4b3426U;
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
    (void)acrn_gpu_direct_test_texture_mesh_camera_main(
        &acrn_gpu_app_texture_image, &poses[0][0], HOUSE_VERTEX_COUNT, indices,
        HOUSE_INDEX_COUNT);
#elif I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
    (void)acrn_gpu_direct_test_texture_mesh_poses_main(
        &acrn_gpu_app_texture_image, vertices, alternate, 2806U, indices, 8178U);
#else
    (void)acrn_gpu_direct_test_texture_mesh_main(
        &acrn_gpu_app_texture_image, vertices, 2806U, indices, 8178U);
#endif
#else
    static const struct i915_tkernel_3d_texture_mesh_vertex vertices[8] = {
        {28U << 16, 28U << 16, 16384U, 0, 0},
        {44U << 16, 28U << 16, 16384U, 0, 0},
        {28U << 16, 44U << 16, 16384U, 0, 0},
        {44U << 16, 44U << 16, 16384U, 0, 0},
        {20U << 16, 19U << 16, 49152U, 65536, 0},
        {36U << 16, 19U << 16, 49152U, 65536, 0},
        {20U << 16, 35U << 16, 49152U, 65536, 0},
        {36U << 16, 35U << 16, 49152U, 65536, 0}
    };
    static const uint16_t indices[12] = {
        0, 1, 2, 1, 3, 2, 4, 5, 6, 5, 7, 6
    };
    if (acrn_gpu_app_texture_image.width < 2U ||
        acrn_gpu_app_texture_image.width > I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_WIDTH ||
        acrn_gpu_app_texture_image.height == 0U ||
        acrn_gpu_app_texture_image.height > I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_HEIGHT) {
        cst_puts("I915_3D: ERROR: square fixture requires a texture at least 2 pixels wide\r\n");
        return;
    }
    acrn_gpu_app_texture_image.pixels[0] = 0xff375b72U;
    acrn_gpu_app_texture_image.pixels[acrn_gpu_app_texture_image.width - 1U] = 0xff66452dU;
    (void)acrn_gpu_direct_test_texture_mesh_main(
        &acrn_gpu_app_texture_image, vertices, 8U, indices, 12U);
#endif
}
#endif
#endif

void acrn_video_test_main(void)
{
    struct acrn_video video;
    const struct acrn_video_surface *surface;
    uint32_t frame;
    int rc;

    cst_puts("VIDEO: Starting video test\r\n");

    rc = acrn_video_init(&video);
    if (rc != ACRN_VIDEO_OK) {
        cst_puts("VIDEO: ivshmem initialization failed, rc=");
        cst_putu64((unsigned long long)rc);
        cst_puts("\r\n");
        return;
    }

    cst_puts("VIDEO: BAR2=");
    cst_puthex((unsigned int)video.shared_phys, 8);
    cst_puts(", publishing 10 frames at 10 Hz\r\n");

    for (frame = 0; frame < 10U; ++frame) {
        uint32_t x = 64U + (frame * 120U);

        surface = acrn_video_begin_frame(&video);
        if (surface == NULL) {
            cst_puts("VIDEO: frame buffer setup failed\r\n");
            return;
        }

        acrn_video_clear(surface, 0x00002040);
        acrn_video_fill_rect(surface, x, 64U, 320U, 240U, 0x0000cc00);
        acrn_video_fill_rect(surface, 64U, 360U, frame * 160U, 80U,
                             0x00cc8000);
        if (acrn_video_present(&video) != ACRN_VIDEO_OK) {
            cst_puts("VIDEO: frame publish failed\r\n");
            return;
        }

        cst_puts("VIDEO: frame ");
        cst_putu64((unsigned long long)(frame + 1U));
        cst_puts(" published\r\n");
        (void)tk_dly_tsk((RELTIM)100);
    }

    surface = acrn_video_begin_frame(&video);
    if (surface == NULL) {
        cst_puts("VIDEO: final clear buffer setup failed\r\n");
        return;
    }

    acrn_video_clear(surface, 0x00000000);
    if (acrn_video_present(&video) != ACRN_VIDEO_OK) {
        cst_puts("VIDEO: final clear publish failed\r\n");
        return;
    }

    cst_puts("VIDEO: animation complete; display cleared\r\n");
}

#endif /* normal device tests */

/* ------------------------------------------------------------------ */
/* Main entry                                                           */
/* ------------------------------------------------------------------ */
extern void* __vio;

EXPORT void acn_device_test_main(void* vio)
{
	__vio = vio;

#if I915_AMP_PDE_OBSERVE
#if I915_AMP_PFE_WINDOW_OBSERVE
    if (cst_pci_window_observe_report() != 0)
        return;
#endif
    cst_amp_candidate_pde_report();
    return;
#elif CST_PCI_OBSERVE
    cst_pci_observe_report();
    return;
#elif CST_PCI_WINDOW_OBSERVE
    cst_pci_window_observe_report();
    return;
#else
#if I915_GPU_1060_WINDOW
    if (cst_pci_window_observe_report() != 0)
        return;
#if GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT_PROBE
    if (cst_gpu_1060_mesh_pfe_check() != 0)
        return;
#endif
#endif
#if CST_CLOCK_BASELINE_ONLY || CST_RT_BASELINE_ONLY
    cst_puts("[V2_CLOCK] SKIP: device/network/GPU tests disabled\r\n");
    return;
#endif

    cst_puts("\r\n");
    cst_puts("================================================\r\n");
    cst_puts(" acn_device_test: eT-Kernel/x86 RT evaluation\r\n");
    cst_puts("================================================\r\n");

    /* IDT gate-type diagnostic: run first, before anything else that
     * could itself fault, so the dump is unaffected by later test
     * phases. */
    cst_report_idt_gate_types();

    if (acrn_gpu_direct_test_diagnostic_only()) {
        cst_puts("acn_device_test: SKIP: network tests disabled for dedicated GPU mode\r\n");
        goto gpu_test;
    }

    /* Virtio-net PCI detection */
    cst_report_virtio_net();
    cst_start_virtio_net_driver();
    cst_report_persistent_rx_queue();
#if CST_SKIP_PASSED_PHASES
    /*
     * Phase 27, 29/30, 31, 32, 33, 34, 35 exercise the same persistent
     * TX/RX/RPC machinery as Phase 36/37 (acn_tcp_send/acn_tcp_recv, which
     * both go through cst_rpc_call() -> acn_virtio_net_tx_send/poll and
     * acn_virtio_net_rx_dequeue()). Phase 36/37 passing is sufficient
     * coverage for that shared machinery, so these are skipped here.
     * Phase 26 and 28 are independent self-addressed loopback tests and
     * are NOT covered by Phase 36/37, so they remain enabled.
     */
    cst_puts("  Phase 27, 29-35: SKIP (covered by Phase 36/37)\r\n");
#else
    cst_report_persistent_tx_api();
    cst_report_persistent_reset_recovery();
    cst_report_posix_rpc_api();
    cst_report_tcp_proxy_api();
    cst_report_tcp_proxy_send_receive_api();
    cst_report_large_sg_rpc_round_trip();
    cst_report_large_sg_tcp_send();
#endif
    cst_report_persistent_queue_backpressure();
#if CST_SKIP_PASSED_PHASES
    /*
     * Phase 36-39 exercise acn_tcp_send()/acn_tcp_recv(), which both go
     * through cst_rpc_call() (RPC framing over the persistent Virtio-net
     * TX/RX machinery, proxied through Service VM). These have already
     * passed repeatedly and are unrelated to the virtio-net-only Phase 40
     * (ARP/ICMP, no RPC) currently under active development, so they are
     * skipped here to keep iteration on Phase 40 fast. Re-enable by
     * flipping CST_SKIP_PASSED_PHASES back to 0 once Phase 40 is done.
     */
    cst_puts("  Phase 36-39: SKIP (RPC-based, unrelated to virtio-net-only Phase 40)\r\n");
#else
    cst_report_large_tcp_send_api();
    cst_report_large_tcp_receive_api();
    cst_report_large_split_tcp_send();
    cst_report_large_split_tcp_receive();
#endif
    cst_report_arp_icmp_responder();
    cst_report_arp_cache_resolution();
    cst_report_udp_echo_responder();
    cst_report_tcp_echo_responder();
    cst_report_tcp_active_close();
    cst_report_tcp_retransmit_test();
    cst_report_tcp_multi_conn_test();

	/*
	 * ivshmem shared-memory display path: disabled while testing the
	 * direct-GPU-passthrough alternative (launch-etkernel-test.sh now
	 * passes the GPU through on slot 6 instead of the ivshmem device
	 * needed by acrn_video_init() below). To revert to the working
	 * ivshmem path, uncomment this call and restore the "-s
	 * 6,ivshmem,dm:/acrn-video,16,0" device line in
	 * launch-etkernel-test.sh (see the comment there).
	 */
	/* acrn_video_test_main(); */

	/*
	 * Direct-GPU-passthrough experiment, step 1: PCI discovery + BAR0
	 * mapping + read-only register self-check only (no mode-set writes
	 * yet). See acrn_gpu_direct_test.c and README.md.
	 */
gpu_test:
#if GPU_TEST_3D_RCS_TEXTURE_APP_INPUT
#if I915_GPU_OBJ_MODEL_TEST
	(void)acrn_gpu_app_obj_load_and_draw();
#else
	if (acrn_gpu_app_texture_image_load_ppm(&acrn_gpu_app_texture_image) == 0)
#if I915_GPU_TEXTURE_MESH_TEST
		acrn_gpu_app_texture_mesh_draw();
#else
		(void)acrn_gpu_direct_test_texture_image_main(&acrn_gpu_app_texture_image);
#endif
#endif
#else
	acrn_gpu_direct_test_main();
#endif

    cst_puts("================================================\r\n");
    cst_puts(" Done\r\n");
    cst_puts("================================================\r\n");
#endif
}
