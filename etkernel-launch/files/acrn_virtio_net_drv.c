/*
 * acrn_virtio_net_drv.c - persistent Virtio-net driver and generalized
 * network service layer for the eT-Kernel User_VM_Core1 guest.
 *
 * Split out of acrn_device_test.c (which grew large hosting the legacy
 * per-phase Virtio-net queue tests, Phase 1-24, alongside this
 * generalized layer). This file owns:
 *
 *   - the persistent Virtio-net driver (Phase 25 initialization plus the
 *     acn_virtio_net_rx_dequeue()/acn_virtio_net_tx_send()/
 *     acn_virtio_net_tx_poll() task-facing API that Phase 26 onward, and
 *     the network service layer below, build on), and
 *   - the generalized network service layer added for virtio-net direct
 *     communication without Service VM RPC (protocol handler dispatch
 *     table, Gratuitous ARP, ARP/ICMP echo responders, and the
 *     persistent cst_net_service_init()/cst_net_service_poll_once() API
 *     Phase 40 (and future Step 2-4 work: address management, UDP/TCP,
 *     socket-style buffering) is built on).
 *
 * The Virtio queue memory, ring bookkeeping, and low-level port-I/O/PCI
 * helpers are still defined in acrn_device_test.c (shared with the
 * legacy per-phase tests) and are only referenced here via
 * acrn_virtio_net_drv.h.
 */

#include <basic.h>
#include <tk/tkernel.h>
#include <sys/sysdepend/x86/sysinfo_depend.h>
#include <tk/sysdepend/x86/syslib_depend.h>
#include <tm/tmonitor.h>
#include <string.h>

#include "acrn_virtio_net_drv.h"

/* cst_outb/cst_inb/cst_inw/cst_outw are static inline in
 * acrn_device_test.c (internal linkage), so they cannot be shared via
 * acrn_virtio_net_drv.h without turning them into ordinary external
 * functions. Duplicated here instead; trivial one-liners. */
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

void cst_start_virtio_net_driver(void)
{
    unsigned int device;
    unsigned int function;
    unsigned int selected_features;
    unsigned int bar0;
    unsigned int command_status;
    unsigned short io_base;
    unsigned char status;
    int found = 0;

    cst_puts("  Phase 25: persistent Virtio-net driver initialization\r\n");
    cst_driver_ready = 0;
    cst_driver_io_base = 0U;
    cst_driver_rx_used = 0;
    cst_driver_tx_used = 0;
    cst_driver_rx_used_seen = 0U;
    cst_driver_rx_avail_idx = 0U;
    cst_driver_tx_used_seen = 0U;
    cst_driver_rx_queue_head = 0U;
    cst_driver_rx_queue_tail = 0U;
    cst_driver_rx_queue_count = 0U;
    cst_rpc_reset_state();

    for (device = 0U; device < 32U && !found; device++) {
        for (function = 0U; function < 8U; function++) {
            unsigned int id = cst_pci_read32(0U, device, function, 0U);

            if ((id & 0xffffU) == 0xffffU) {
                if (function == 0U) {
                    break;
                }
                continue;
            }
            if ((id & 0xffffU) != CST_VIRTIO_VENDOR_ID ||
                ((id >> 16) & 0xffffU) != CST_VIRTIO_NET_LEGACY) {
                continue;
            }
            bar0 = cst_pci_read32(0U, device, function, 0x10U);
            command_status = cst_pci_read32(0U, device, function, 0x04U);
            found = 1;
            break;
        }
    }
    if (!found || (bar0 & 1U) == 0U ||
        (command_status & 0x0001U) == 0U) {
        cst_puts("    FAIL: legacy Virtio-net I/O BAR is unavailable\r\n");
        return;
    }
    io_base = (unsigned short)(bar0 & ~0x03U);
    if (!cst_start_virtio_legacy_driver(io_base, &selected_features) ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_RX_QUEUE,
                             cst_vq_rx, "RX") ||
        !cst_setup_virtqueue(io_base, CST_VIRTIO_NET_TX_QUEUE,
                             cst_vq_tx, "TX")) {
        cst_puts("    FAIL: persistent queue initialization failed\r\n");
        goto reset_device;
    }
    (void)cst_prepare_rx_buffers(io_base, &cst_driver_rx_used);
    if (cst_driver_rx_used == 0) {
        cst_puts("    FAIL: persistent RX buffer posting failed\r\n");
        goto reset_device;
    }
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT),
             CST_VIRTIO_NET_RX_QUEUE);
    cst_driver_rx_queue_size = cst_inw(
        (unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE));
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_SELECT),
             CST_VIRTIO_NET_TX_QUEUE);
    cst_driver_tx_queue_size = cst_inw(
        (unsigned short)(io_base + CST_VIRTIO_QUEUE_SIZE));
    cst_driver_tx_used = cst_vring_used_ptr(
        cst_vq_tx, cst_driver_tx_queue_size);
    cst_driver_rx_used_seen = cst_driver_rx_used->idx;
    cst_driver_rx_avail_idx = cst_vring_avail_ptr(
        cst_vq_rx, cst_driver_rx_queue_size)->idx;
    cst_driver_tx_used_seen = cst_driver_tx_used->idx;
    cst_driver_tx_in_flight = 0;
    status = cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS));
    status |= CST_VIRTIO_STATUS_DRIVER_OK;
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), status);
    if ((cst_inb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS)) &
         CST_VIRTIO_STATUS_DRIVER_OK) == 0U) {
        cst_puts("    FAIL: persistent DRIVER_OK was not accepted\r\n");
        goto reset_device;
    }
    cst_outw((unsigned short)(io_base + CST_VIRTIO_QUEUE_NOTIFY),
             CST_VIRTIO_NET_RX_QUEUE);
    cst_driver_io_base = io_base;
    cst_driver_ready = 1;
    cst_puts("    RX/TX queues retained for task-facing driver APIs\r\n");
    cst_puts("    PASS: persistent Virtio-net driver is ready\r\n");
    return;

reset_device:
    cst_outb((unsigned short)(io_base + CST_VIRTIO_DEVICE_STATUS), 0U);
    (void)cst_wait_virtio_status(io_base, 0U);
}

int cst_driver_rx_poll(void)
{
    struct cst_vring_avail *avail;
    unsigned short used_now;
    unsigned int id;
    unsigned int len;

    if (!cst_driver_ready || cst_driver_rx_used == 0 ||
        cst_driver_rx_queue_count == CST_DRIVER_RX_QUEUE_DEPTH) {
        return 0;
    }
    used_now = cst_driver_rx_used->idx;
    if (used_now == cst_driver_rx_used_seen) {
        return 0;
    }
    id = cst_driver_rx_used->ring[
        cst_driver_rx_used_seen % cst_driver_rx_queue_size].id;
    len = cst_driver_rx_used->ring[
        cst_driver_rx_used_seen % cst_driver_rx_queue_size].len;
    if (id >= CST_RX_BUFFER_COUNT || len > CST_RX_BUFFER_BYTES) {
        cst_puts("    FAIL: persistent RX completion is invalid\r\n");
        return -1;
    }

    memcpy(cst_driver_rx_queue[cst_driver_rx_queue_tail],
           cst_rx_packets[id], len);
    cst_driver_rx_queue_len[cst_driver_rx_queue_tail] = len;
    cst_driver_rx_queue_tail =
        (cst_driver_rx_queue_tail + 1U) % CST_DRIVER_RX_QUEUE_DEPTH;
    cst_driver_rx_queue_count++;
    cst_driver_rx_used_seen++;

    avail = cst_vring_avail_ptr(cst_vq_rx, cst_driver_rx_queue_size);
    avail->ring[cst_driver_rx_avail_idx % cst_driver_rx_queue_size] =
        (unsigned short)id;
    cst_driver_rx_avail_idx++;
    __asm__ __volatile__("" : : : "memory");
    avail->idx = cst_driver_rx_avail_idx;
    cst_outw((unsigned short)(cst_driver_io_base + CST_VIRTIO_QUEUE_NOTIFY),
             CST_VIRTIO_NET_RX_QUEUE);
    return 1;
}

EXPORT int acn_virtio_net_rx_dequeue(unsigned char *frame,
                                     unsigned int *frame_len)
{
    unsigned int len;

    if (frame == 0 || frame_len == 0 || !cst_driver_ready ||
        cst_driver_rx_queue_count == 0U) {
        return 0;
    }
    len = cst_driver_rx_queue_len[cst_driver_rx_queue_head];
    memcpy(frame, cst_driver_rx_queue[cst_driver_rx_queue_head], len);
    *frame_len = len;
    cst_driver_rx_queue_head =
        (cst_driver_rx_queue_head + 1U) % CST_DRIVER_RX_QUEUE_DEPTH;
    cst_driver_rx_queue_count--;
    return 1;
}

EXPORT int acn_virtio_net_tx_send(const unsigned char *frame,
                                  unsigned int frame_len)
{
    struct cst_vring_desc *desc =
        (struct cst_vring_desc *)(void *)cst_vq_tx;
    struct cst_vring_avail *avail;
    unsigned short avail_before;

    if (frame == 0 || !cst_driver_ready || cst_driver_tx_in_flight ||
        frame_len < 14U || frame_len > CST_ETH_FRAME_MIN) {
        return 0;
    }
    avail = cst_vring_avail_ptr(cst_vq_tx, cst_driver_tx_queue_size);
    avail_before = avail->idx;
    memset(cst_tx_sg_hdr, 0, sizeof(cst_tx_sg_hdr));
    memcpy(cst_tx_sg_eth_hdr, frame, sizeof(cst_tx_sg_eth_hdr));
    memset(cst_tx_sg_payload, 0, sizeof(cst_tx_sg_payload));
    if (frame_len > sizeof(cst_tx_sg_eth_hdr)) {
        memcpy(cst_tx_sg_payload, frame + sizeof(cst_tx_sg_eth_hdr),
               frame_len - sizeof(cst_tx_sg_eth_hdr));
    }
    desc[0].addr_lo = (unsigned int)cst_tx_sg_hdr;
    desc[0].addr_hi = 0U;
    desc[0].len = CST_VIRTIO_NET_HDR_LEN;
    desc[0].flags = CST_VRING_DESC_F_NEXT;
    desc[0].next = 1U;
    desc[1].addr_lo = (unsigned int)cst_tx_sg_eth_hdr;
    desc[1].addr_hi = 0U;
    desc[1].len = sizeof(cst_tx_sg_eth_hdr);
    desc[1].flags = CST_VRING_DESC_F_NEXT;
    desc[1].next = 2U;
    desc[2].addr_lo = (unsigned int)cst_tx_sg_payload;
    desc[2].addr_hi = 0U;
    desc[2].len = frame_len - sizeof(cst_tx_sg_eth_hdr);
    desc[2].flags = 0U;
    desc[2].next = 0U;
    avail->ring[avail_before % cst_driver_tx_queue_size] = 0U;
    __asm__ __volatile__("" : : : "memory");
    avail->idx = (unsigned short)(avail_before + 1U);
    cst_outw((unsigned short)(cst_driver_io_base + CST_VIRTIO_QUEUE_NOTIFY),
             CST_VIRTIO_NET_TX_QUEUE);
    cst_driver_tx_in_flight = 1;
    return 1;
}

/*
 * The caller retains frame ownership until acn_virtio_net_tx_poll() reports
 * completion. The synchronous RPC path uses cst_rpc_request for this.
 */
int cst_driver_tx_send_sg(const unsigned char *frame,
                                 unsigned int frame_len)
{
    struct cst_vring_desc *desc =
        (struct cst_vring_desc *)(void *)cst_vq_tx;
    struct cst_vring_avail *avail;
    unsigned short avail_before;

    if (frame == 0 || !cst_driver_ready || cst_driver_tx_in_flight ||
        frame_len <= CST_ETH_FRAME_MIN || frame_len > CST_ETH_FRAME_MAX) {
        return 0;
    }
    avail = cst_vring_avail_ptr(cst_vq_tx, cst_driver_tx_queue_size);
    avail_before = avail->idx;
    memset(cst_tx_sg_hdr, 0, sizeof(cst_tx_sg_hdr));
    desc[0].addr_lo = (unsigned int)cst_tx_sg_hdr;
    desc[0].addr_hi = 0U;
    desc[0].len = CST_VIRTIO_NET_HDR_LEN;
    desc[0].flags = CST_VRING_DESC_F_NEXT;
    desc[0].next = 1U;
    desc[1].addr_lo = (unsigned int)frame;
    desc[1].addr_hi = 0U;
    desc[1].len = 14U;
    desc[1].flags = CST_VRING_DESC_F_NEXT;
    desc[1].next = 2U;
    desc[2].addr_lo = (unsigned int)(frame + 14U);
    desc[2].addr_hi = 0U;
    desc[2].len = frame_len - 14U;
    desc[2].flags = 0U;
    desc[2].next = 0U;
    avail->ring[avail_before % cst_driver_tx_queue_size] = 0U;
    __asm__ __volatile__("" : : : "memory");
    avail->idx = (unsigned short)(avail_before + 1U);
    cst_outw((unsigned short)(cst_driver_io_base + CST_VIRTIO_QUEUE_NOTIFY),
             CST_VIRTIO_NET_TX_QUEUE);
    cst_driver_tx_in_flight = 1;
    return 1;
}

EXPORT int acn_virtio_net_tx_poll(void)
{
    unsigned short used_now;
    unsigned int id;

    if (!cst_driver_ready || cst_driver_tx_used == 0) {
        return 0;
    }
    used_now = cst_driver_tx_used->idx;
    if (used_now == cst_driver_tx_used_seen) {
        return 0;
    }
    id = cst_driver_tx_used->ring[
        cst_driver_tx_used_seen % cst_driver_tx_queue_size].id;
    cst_driver_tx_used_seen++;
    if (id != 0U) {
        cst_puts("    FAIL: persistent TX completion descriptor is invalid\r\n");
        return -1;
    }
    cst_driver_tx_in_flight = 0;
    return 1;
}

/*
 * Phase 40: standard ARP + ICMP echo responder over the persistent
 * virtio-net driver.
 *
 * Every other phase talks to Service VM exclusively through the custom
 * ETH_P_ETKRPC (0x88B5) protocol, which Service VM's rpc_server decodes
 * and turns into real file/TCP operations. That validates the virtio-net
 * TX/RX rings, but never validates that this device can carry a genuine
 * standard-protocol conversation the way any ordinary NIC would: eT-Kernel
 * itself answering ARP "who-has" and ICMP echo requests with no Service
 * VM-side helper process involved at all.
 *
 * eT-Kernel claims a static address (192.168.0.50) on the same subnet as
 * the ACRN bridge (acrn-br0, 192.168.0.0/24) and implements just enough of
 * ARP + IPv4/ICMP to answer "who-has 192.168.0.50" and echo requests
 * addressed to it. This is intentionally not a general IP stack: it only
 * recognizes and answers those two request types, and ignores everything
 * else (broadcast/multicast noise, other protocols, other destination
 * addresses).
 *
 * Like Phase 24/26/28, this phase cannot make anything happen on its own
 * (a real external "ping" has to be issued from Service VM). It prints a
 * self-describing PING_SPEC line before it starts polling so an external
 * script (see frame_injector.py) can trigger `ping` against the assigned
 * address at the right moment.
 *
 * Generalization Step 2: the address itself is no longer a hardcoded
 * constant baked into every function that touches it. cst_net_local_ip
 * is still initialized to the same default (192.168.0.50) so existing
 * behavior is unchanged, but cst_net_set_local_ip()/cst_net_get_local_ip()
 * below let a future config phase (or Step 3's UDP/TCP layer) change or
 * query it without editing this file.
 */
static unsigned char cst_net_local_ip[4] = { 192U, 168U, 0U, 50U };
static unsigned int cst_net_arp_replies_sent;
static unsigned int cst_net_icmp_replies_sent;

/* Overrides the address eT-Kernel answers ARP/ICMP for. Must be called
 * before cst_net_service_init() (or followed by cst_net_send_gratuitous_arp()
 * again) for peers to learn the new binding promptly; harmless to call
 * at any time otherwise. */
void cst_net_set_local_ip(const unsigned char ip[4])
{
    memcpy(cst_net_local_ip, ip, 4U);
}

/* Returns a pointer to the 4-byte address currently in effect. */
const unsigned char *cst_net_get_local_ip(void)
{
    return cst_net_local_ip;
}

/* Generalization Step 1: protocol handler registration table.
 *
 * Rather than the RX dispatch loop hard-coding "if ethertype == ARP call
 * X, if ethertype == IPv4 call Y", handlers register themselves for the
 * ethertype they answer for. This lets Step 3 (UDP/TCP) add handlers
 * without the dispatch loop itself changing, and lets a future generic
 * cst_net_recv()-style API reuse the same table. Handlers receive the
 * Ethernet frame (header included) and its length, with the
 * virtio_net_hdr already stripped off by the caller. */
typedef void (*cst_net_proto_handler_t)(const unsigned char *eth,
                                        unsigned int eth_len);

#define CST_NET_MAX_PROTO_HANDLERS 4U

struct cst_net_proto_entry {
    unsigned short ethertype;
    cst_net_proto_handler_t handler;
};

static struct cst_net_proto_entry
    cst_net_proto_handlers[CST_NET_MAX_PROTO_HANDLERS];
static unsigned int cst_net_proto_handler_count;

/* Registers handler to be invoked for every received frame whose
 * EtherType matches ethertype. Silently ignored past
 * CST_NET_MAX_PROTO_HANDLERS (currently only ARP + ICMP are registered,
 * so this cannot happen with the handlers defined so far). */
static void cst_net_register_proto_handler(unsigned short ethertype,
                                           cst_net_proto_handler_t handler)
{
    if (cst_net_proto_handler_count >= CST_NET_MAX_PROTO_HANDLERS) {
        return;
    }
    cst_net_proto_handlers[cst_net_proto_handler_count].ethertype = ethertype;
    cst_net_proto_handlers[cst_net_proto_handler_count].handler = handler;
    cst_net_proto_handler_count++;
}

/* Raw (un-folded, un-inverted) 16-bit-word sum of data, continuing from
 * init_sum. Split out of cst_net_checksum16() below so Generalization
 * Step 3's UDP checksum can fold together two separately-addressed
 * buffers (a pseudo-header, then the UDP segment) into a single running
 * sum before the fold+invert happens once at the end. */
static unsigned int cst_net_sum16_raw(const unsigned char *data,
                                      unsigned int len,
                                      unsigned int init_sum)
{
    unsigned int sum = init_sum;
    unsigned int i;

    for (i = 0U; (i + 1U) < len; i += 2U) {
        sum += ((unsigned int)data[i] << 8) | data[i + 1U];
    }
    if ((len & 1U) != 0U) {
        sum += (unsigned int)data[len - 1U] << 8;
    }
    return sum;
}

/* Internet checksum (RFC 1071): one's complement of the one's complement
 * sum of 16-bit words, with an optional pre-seeded carry so callers can
 * fold in a pseudo-header (see cst_net_udp_send()/cst_net_handle_udp_echo()
 * below) or another buffer's running sum. */
static unsigned short cst_net_checksum16(const unsigned char *data,
                                         unsigned int len,
                                         unsigned int init_carry)
{
    unsigned int sum = cst_net_sum16_raw(data, len, init_carry);

    while ((sum >> 16) != 0U) {
        sum = (sum & 0xFFFFU) + (sum >> 16);
    }
    return (unsigned short)(~sum & 0xFFFFU);
}

/* Polls acn_virtio_net_tx_poll() until any in-flight TX completes (or the
 * budget runs out). Returns non-zero once nothing is in flight. */
static int cst_net_tx_wait_idle(void)
{
    unsigned int remaining = CST_IRQ_WAIT_LOOPS;

    while (cst_driver_tx_in_flight && remaining > 0U) {
        int tx_polled = acn_virtio_net_tx_poll();

        if (tx_polled < 0) {
            return 0;
        }
        if (tx_polled == 0) {
            tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
            remaining--;
        }
    }
    return cst_driver_tx_in_flight == 0;
}

/* Waits for any outstanding TX to complete, then sends frame_len bytes
 * via whichever of the two persistent TX paths accepts that length
 * (mirrors the size-based dispatch cst_rpc_call() already relies on).
 *
 * cst_driver_tx_send_sg() (used for frame_len > CST_ETH_FRAME_MIN) hands
 * the descriptor "frame" pointer itself to the device rather than copying
 * it, unlike acn_virtio_net_tx_send(). Callers must therefore pass a
 * buffer that stays untouched until this returns (see
 * cst_net_icmp_reply_buf below for why the RX dispatch loop's own receive
 * buffer must not be reused for this). */
static int cst_net_tx_send_wait(const unsigned char *frame,
                                unsigned int frame_len)
{
    int sent;

    if (!cst_net_tx_wait_idle()) {
        return 0;
    }
    if (frame_len <= CST_ETH_FRAME_MIN) {
        return acn_virtio_net_tx_send(frame, frame_len);
    }
    sent = cst_driver_tx_send_sg(frame, frame_len);
    if (sent) {
        (void)cst_net_tx_wait_idle();
    }
    return sent;
}

/* Generalization Step 2: a small IPv4-to-MAC ARP cache, populated
 * passively (cst_net_dispatch_arp() below learns every sender binding it
 * sees, request or reply) and consulted/filled actively by
 * cst_net_arp_resolve() further down. Deliberately tiny and simple
 * (linear scan, round-robin eviction, no aging/expiry) since this only
 * ever needs to track a handful of peers on the ACRN bridge subnet. */
#define CST_ARP_CACHE_SIZE 8U

struct cst_arp_cache_entry {
    unsigned char ip[4];
    unsigned char mac[6];
    int valid;
};

static struct cst_arp_cache_entry cst_net_arp_cache[CST_ARP_CACHE_SIZE];
static unsigned int cst_net_arp_cache_next;

/* Records (or refreshes) the IP->MAC binding. Round-robin evicts the
 * least-recently-inserted slot once the cache is full; good enough for
 * the handful of peers this ever needs to remember. */
static void cst_net_arp_cache_insert(const unsigned char ip[4],
                                     const unsigned char mac[6])
{
    unsigned int i;

    for (i = 0U; i < CST_ARP_CACHE_SIZE; i++) {
        if (cst_net_arp_cache[i].valid &&
            memcmp(cst_net_arp_cache[i].ip, ip, 4U) == 0) {
            memcpy(cst_net_arp_cache[i].mac, mac, 6U);
            return;
        }
    }
    memcpy(cst_net_arp_cache[cst_net_arp_cache_next].ip, ip, 4U);
    memcpy(cst_net_arp_cache[cst_net_arp_cache_next].mac, mac, 6U);
    cst_net_arp_cache[cst_net_arp_cache_next].valid = 1;
    cst_net_arp_cache_next = (cst_net_arp_cache_next + 1U) % CST_ARP_CACHE_SIZE;
}

/* Returns 1 and fills mac_out if ip is cached, 0 otherwise. */
int cst_net_arp_cache_lookup(const unsigned char ip[4],
                             unsigned char mac_out[6])
{
    unsigned int i;

    for (i = 0U; i < CST_ARP_CACHE_SIZE; i++) {
        if (cst_net_arp_cache[i].valid &&
            memcmp(cst_net_arp_cache[i].ip, ip, 4U) == 0) {
            memcpy(mac_out, cst_net_arp_cache[i].mac, 6U);
            return 1;
        }
    }
    return 0;
}

/* Answers an ARP "who-has cst_net_local_ip" request with "is-at <our
 * MAC>". Anything else (replies, requests for other addresses) is
 * ignored. */
static void cst_net_handle_arp_request(const unsigned char *frame,
                                       unsigned int frame_len)
{
    const unsigned char *arp = frame + 14U;
    unsigned char reply[60];
    unsigned char our_mac[6];

    if (frame_len < 42U) {
        return;
    }
    if (((unsigned int)arp[6] << 8 | arp[7]) != 1U) {
        return; /* not an ARP request */
    }
    if (memcmp(arp + 24, cst_net_local_ip, 4U) != 0) {
        return; /* not asking about our address */
    }

    cst_read_virtio_mac(cst_driver_io_base, our_mac);
    memset(reply, 0, sizeof(reply));
    memcpy(reply, frame + 6U, 6U);       /* dst MAC = requester */
    memcpy(reply + 6U, our_mac, 6U);     /* src MAC = ours */
    reply[12] = 0x08U; reply[13] = 0x06U; /* EtherType = ARP */
    reply[14] = 0x00U; reply[15] = 0x01U; /* HTYPE = Ethernet */
    reply[16] = 0x08U; reply[17] = 0x00U; /* PTYPE = IPv4 */
    reply[18] = 6U;                       /* HLEN */
    reply[19] = 4U;                       /* PLEN */
    reply[20] = 0x00U; reply[21] = 0x02U; /* OPER = reply */
    memcpy(reply + 22U, our_mac, 6U);          /* SHA = ours */
    memcpy(reply + 28U, cst_net_local_ip, 4U); /* SPA = ours */
    memcpy(reply + 32U, arp + 8U, 6U);         /* THA = requester MAC */
    memcpy(reply + 38U, arp + 14U, 4U);        /* TPA = requester IP */

    if (cst_net_tx_send_wait(reply, sizeof(reply))) {
        cst_net_arp_replies_sent++;
    }
}

/* Adapter matching cst_net_proto_handler_t so cst_net_handle_arp_request()
 * can be placed straight into cst_net_proto_handlers[].
 *
 * Generalization Step 2: also learns the sender's IP->MAC binding from
 * every ARP packet seen here, request or reply, into cst_net_arp_cache
 * above, before (optionally) replying. This is what lets
 * cst_net_arp_resolve() below discover a reply without any dedicated
 * "reply" handler of its own: any ARP traffic passing through the normal
 * RX dispatch loop populates the cache as a side effect. */
static void cst_net_dispatch_arp(const unsigned char *eth,
                                 unsigned int eth_len)
{
    const unsigned char *arp = eth + 14U;
    static const unsigned char zero_ip[4] = { 0U, 0U, 0U, 0U };

    if (eth_len >= 42U && memcmp(arp + 14U, zero_ip, 4U) != 0) {
        cst_net_arp_cache_insert(arp + 14U, arp + 8U); /* SPA, SHA */
    }
    cst_net_handle_arp_request(eth, eth_len);
}

/* Announces our IPv4-to-MAC binding unsolicited ("gratuitous ARP"), as an
 * ARP request with SPA == TPA == cst_net_local_ip and a broadcast
 * destination. Sent once right after the driver comes up so a peer that
 * already has a stale ARP cache entry for this address (e.g. left over
 * from a prior boot with a different MAC) updates it proactively, instead
 * of only learning the right MAC the next time it happens to ARP for us. */
static void cst_net_send_gratuitous_arp(void)
{
    unsigned char reply[60];
    unsigned char our_mac[6];

    cst_read_virtio_mac(cst_driver_io_base, our_mac);
    memset(reply, 0, sizeof(reply));
    memset(reply, 0xFFU, 6U);              /* dst MAC = broadcast */
    memcpy(reply + 6U, our_mac, 6U);       /* src MAC = ours */
    reply[12] = 0x08U; reply[13] = 0x06U;  /* EtherType = ARP */
    reply[14] = 0x00U; reply[15] = 0x01U;  /* HTYPE = Ethernet */
    reply[16] = 0x08U; reply[17] = 0x00U;  /* PTYPE = IPv4 */
    reply[18] = 6U;                        /* HLEN */
    reply[19] = 4U;                        /* PLEN */
    reply[20] = 0x00U; reply[21] = 0x01U;  /* OPER = request (gratuitous) */
    memcpy(reply + 22U, our_mac, 6U);          /* SHA = ours */
    memcpy(reply + 28U, cst_net_local_ip, 4U); /* SPA = ours */
    memset(reply + 32U, 0U, 6U);               /* THA = unknown */
    memcpy(reply + 38U, cst_net_local_ip, 4U); /* TPA = ours (gratuitous) */

    (void)cst_net_tx_send_wait(reply, sizeof(reply));
}

/* Dedicated static TX buffer for ICMP echo replies. cst_driver_tx_send_sg()
 * is zero-copy: it hands the descriptor "frame" pointer itself to the
 * device instead of copying it, so the memory it points at must stay
 * untouched until the device has actually consumed it. The RX dispatch
 * loop in cst_report_arp_icmp_responder() reuses its (local, stack-based)
 * receive buffer for every acn_virtio_net_rx_dequeue() call without
 * waiting for a prior send from that same buffer to finish, so answering
 * in place on the received frame raced the next RX dequeue and corrupted
 * (or fully hung) the outstanding SG transmit. Building the reply here
 * instead, in memory the RX loop never touches, avoids that hazard. */
static unsigned char cst_net_icmp_reply_buf[CST_RX_BUFFER_BYTES];

/* Answers an IPv4/ICMP echo request addressed to cst_net_local_ip with an
 * echo reply, built in cst_net_icmp_reply_buf (see above) rather than in
 * the caller's receive buffer. Anything else (other protocols, other
 * destinations, non-echo-request ICMP) is ignored. */
static void cst_net_handle_icmp_echo(const unsigned char *frame,
                                     unsigned int frame_len)
{
    const unsigned char *ip = frame + 14U;
    const unsigned char *icmp;
    unsigned char *reply_ip;
    unsigned char *reply_icmp;
    unsigned char our_mac[6];
    unsigned int ihl;
    unsigned int icmp_len;
    unsigned int send_len;
    unsigned short ip_total_len;
    unsigned short csum;

    if (frame_len < 14U + 20U + 8U || (ip[0] >> 4) != 4U) {
        return;
    }
    ihl = (unsigned int)(ip[0] & 0x0FU) * 4U;
    if (ihl < 20U || frame_len < 14U + ihl + 8U || ip[9] != 1U) {
        return; /* not a plain IPv4/ICMP frame */
    }
    if (memcmp(ip + 16U, cst_net_local_ip, 4U) != 0) {
        return; /* not addressed to us */
    }
    icmp = ip + ihl;
    if (icmp[0] != 8U) {
        return; /* not an echo request */
    }
    ip_total_len = (unsigned short)(((unsigned short)ip[2] << 8) | ip[3]);
    if (ip_total_len < ihl + 8U ||
        14U + (unsigned int)ip_total_len > frame_len) {
        return;
    }
    icmp_len = (unsigned int)ip_total_len - ihl;
    send_len = 14U + ihl + icmp_len;
    if (send_len > sizeof(cst_net_icmp_reply_buf)) {
        return; /* should not happen: bounded by CST_RX_BUFFER_BYTES */
    }

    cst_read_virtio_mac(cst_driver_io_base, our_mac);
    memcpy(cst_net_icmp_reply_buf, frame, send_len); /* start from request */
    reply_ip = cst_net_icmp_reply_buf + 14U;
    reply_icmp = reply_ip + ihl;

    memcpy(cst_net_icmp_reply_buf, frame + 6U, 6U);        /* dst MAC = requester */
    memcpy(cst_net_icmp_reply_buf + 6U, our_mac, 6U);      /* src MAC = ours */

    memcpy(reply_ip + 16U, ip + 12U, 4U);          /* dst IP = requester */
    memcpy(reply_ip + 12U, cst_net_local_ip, 4U);  /* src IP = ours */
    reply_ip[8] = 64U;                             /* TTL */
    reply_ip[10] = 0U; reply_ip[11] = 0U;
    csum = cst_net_checksum16(reply_ip, ihl, 0U);
    reply_ip[10] = (unsigned char)(csum >> 8);
    reply_ip[11] = (unsigned char)(csum & 0xFFU);

    reply_icmp[0] = 0U; /* type = echo reply */
    reply_icmp[2] = 0U; reply_icmp[3] = 0U;
    csum = cst_net_checksum16(reply_icmp, icmp_len, 0U);
    reply_icmp[2] = (unsigned char)(csum >> 8);
    reply_icmp[3] = (unsigned char)(csum & 0xFFU);

    if (cst_net_tx_send_wait(cst_net_icmp_reply_buf, send_len)) {
        cst_net_icmp_replies_sent++;
    }
}

/* Adapter matching cst_net_proto_handler_t so cst_net_handle_icmp_echo()
 * can be placed straight into cst_net_proto_handlers[]. */
static void cst_net_dispatch_icmp(const unsigned char *eth,
                                  unsigned int eth_len)
{
    cst_net_handle_icmp_echo(eth, eth_len);
}

/* Generalization Step 3: UDP send/receive over IPv4, the first transport
 * layered on top of Step 1's protocol dispatch table and Step 2's
 * address management (ARP cache + active resolution). This is the
 * beginning of a general "send a packet to any peer" primitive that a
 * future socket-style API (Step 4) can build datagram or (eventually)
 * stream sockets on top of, not just this phase's own echo responder. */

/* Dedicated static TX buffer, for the same zero-copy-hazard reason as
 * cst_net_icmp_reply_buf above: cst_driver_tx_send_sg() hands this
 * pointer straight to the device, so it must stay untouched until the
 * device has consumed it, and therefore cannot be a caller's RX buffer
 * or a stack local that goes out of scope before the TX completes. */
static unsigned char cst_net_udp_tx_buf[CST_RX_BUFFER_BYTES];

/* Builds and sends a UDP/IPv4 datagram to dst_ip:dst_port, from
 * src_port, resolving dst_ip's MAC address via cst_net_arp_resolve()
 * (cache hit if already known, otherwise a real ARP round trip). Returns
 * non-zero on success (frame handed to the device), 0 if the payload is
 * too large for this minimal implementation (no fragmentation), address
 * resolution failed, or the send itself failed.
 *
 * Callers must not be running on the same call stack as
 * cst_net_service_poll_once()'s RX dispatch loop when dst_ip is not yet
 * cached, since a cache miss here calls into that same poll loop again
 * (nested, on a fresh stack frame) to await the ARP reply; the built-in
 * UDP echo responder below therefore deliberately does not call this for
 * its replies (it swaps addresses directly from the received frame,
 * exactly like the ICMP echo responder), keeping that call path
 * non-reentrant. Use this from a top-level test/task context instead
 * (see cst_report_udp_echo_responder()'s own proactive-send check). */
int cst_net_udp_send(const unsigned char dst_ip[4], unsigned short dst_port,
                     unsigned short src_port,
                     const unsigned char *payload, unsigned int payload_len)
{
    unsigned char dst_mac[6];
    unsigned char our_mac[6];
    unsigned char *ip;
    unsigned char *udp;
    unsigned char pseudo[12];
    unsigned int udp_len;
    unsigned int ip_total_len;
    unsigned int send_len;
    unsigned int psum;
    unsigned short csum;

    if (14U + 20U + 8U + payload_len > sizeof(cst_net_udp_tx_buf)) {
        return 0; /* too large for this minimal (non-fragmenting) sender */
    }
    if (!cst_net_arp_resolve(dst_ip, dst_mac)) {
        return 0;
    }
    cst_read_virtio_mac(cst_driver_io_base, our_mac);

    udp_len = 8U + payload_len;
    ip_total_len = 20U + udp_len;
    send_len = 14U + ip_total_len;
    memset(cst_net_udp_tx_buf, 0, send_len);

    memcpy(cst_net_udp_tx_buf, dst_mac, 6U);      /* dst MAC */
    memcpy(cst_net_udp_tx_buf + 6U, our_mac, 6U); /* src MAC = ours */
    cst_net_udp_tx_buf[12] = 0x08U; cst_net_udp_tx_buf[13] = 0x00U; /* IPv4 */

    ip = cst_net_udp_tx_buf + 14U;
    ip[0] = 0x45U; /* version 4, IHL 5 (20 bytes, no options) */
    ip[2] = (unsigned char)(ip_total_len >> 8);
    ip[3] = (unsigned char)(ip_total_len & 0xFFU);
    ip[8] = 64U; /* TTL */
    ip[9] = 17U; /* protocol = UDP */
    memcpy(ip + 12U, cst_net_local_ip, 4U); /* src IP = ours */
    memcpy(ip + 16U, dst_ip, 4U);           /* dst IP */
    csum = cst_net_checksum16(ip, 20U, 0U);
    ip[10] = (unsigned char)(csum >> 8);
    ip[11] = (unsigned char)(csum & 0xFFU);

    udp = ip + 20U;
    udp[0] = (unsigned char)(src_port >> 8);
    udp[1] = (unsigned char)(src_port & 0xFFU);
    udp[2] = (unsigned char)(dst_port >> 8);
    udp[3] = (unsigned char)(dst_port & 0xFFU);
    udp[4] = (unsigned char)(udp_len >> 8);
    udp[5] = (unsigned char)(udp_len & 0xFFU);
    if (payload_len != 0U) {
        memcpy(udp + 8U, payload, payload_len);
    }

    memcpy(pseudo, ip + 12U, 4U); /* pseudo-header src IP */
    memcpy(pseudo + 4U, ip + 16U, 4U); /* pseudo-header dst IP */
    pseudo[8] = 0U;
    pseudo[9] = 17U; /* protocol = UDP */
    pseudo[10] = (unsigned char)(udp_len >> 8);
    pseudo[11] = (unsigned char)(udp_len & 0xFFU);
    psum = cst_net_sum16_raw(pseudo, 12U, 0U);
    csum = cst_net_checksum16(udp, udp_len, psum);
    if (csum == 0U) {
        csum = 0xFFFFU; /* RFC 768: a computed zero is sent as all-ones */
    }
    udp[6] = (unsigned char)(csum >> 8);
    udp[7] = (unsigned char)(csum & 0xFFU);

    return cst_net_tx_send_wait(cst_net_udp_tx_buf, send_len);
}

static unsigned int cst_net_udp_replies_sent;

/* Port eT-Kernel listens on for the built-in UDP echo responder below;
 * arbitrary, chosen not to collide with any well-known service Service
 * VM itself might be running. */
#define CST_NET_UDP_ECHO_PORT 9007U

/* Answers a UDP datagram addressed to cst_net_local_ip:CST_NET_UDP_ECHO_PORT
 * by echoing its payload back to the sender, built in cst_net_icmp_reply_buf
 * (reused here for the same zero-copy-hazard reason documented above it)
 * with addresses swapped directly from the request, exactly like
 * cst_net_handle_icmp_echo() above: no ARP resolution needed (and
 * therefore no re-entrant RX polling risk), since the sender's own MAC
 * and IP are already right there in the frame being answered. Anything
 * else (other protocols, other destinations, other ports) is ignored. */
static void cst_net_handle_udp_echo(const unsigned char *frame,
                                    unsigned int frame_len)
{
    const unsigned char *ip = frame + 14U;
    const unsigned char *udp;
    unsigned char *reply_ip;
    unsigned char *reply_udp;
    unsigned char our_mac[6];
    unsigned char pseudo[12];
    unsigned int ihl;
    unsigned int udp_len;
    unsigned int send_len;
    unsigned int psum;
    unsigned short ip_total_len;
    unsigned short dst_port;
    unsigned short csum;

    if (frame_len < 14U + 20U + 8U || (ip[0] >> 4) != 4U) {
        return;
    }
    ihl = (unsigned int)(ip[0] & 0x0FU) * 4U;
    if (ihl < 20U || frame_len < 14U + ihl + 8U || ip[9] != 17U) {
        return; /* not a plain IPv4/UDP frame */
    }
    if (memcmp(ip + 16U, cst_net_local_ip, 4U) != 0) {
        return; /* not addressed to us */
    }
    udp = ip + ihl;
    dst_port = (unsigned short)(((unsigned short)udp[2] << 8) | udp[3]);
    if (dst_port != CST_NET_UDP_ECHO_PORT) {
        return; /* not our echo port */
    }
    ip_total_len = (unsigned short)(((unsigned short)ip[2] << 8) | ip[3]);
    udp_len = (unsigned int)(((unsigned short)udp[4] << 8) | udp[5]);
    if (udp_len < 8U || ihl + udp_len > (unsigned int)ip_total_len ||
        14U + (unsigned int)ip_total_len > frame_len) {
        return;
    }
    send_len = 14U + ihl + udp_len;
    if (send_len > sizeof(cst_net_icmp_reply_buf)) {
        return; /* should not happen: bounded by CST_RX_BUFFER_BYTES */
    }

    cst_read_virtio_mac(cst_driver_io_base, our_mac);
    memcpy(cst_net_icmp_reply_buf, frame, send_len); /* start from request */
    reply_ip = cst_net_icmp_reply_buf + 14U;
    reply_udp = reply_ip + ihl;

    memcpy(cst_net_icmp_reply_buf, frame + 6U, 6U);   /* dst MAC = requester */
    memcpy(cst_net_icmp_reply_buf + 6U, our_mac, 6U); /* src MAC = ours */

    memcpy(reply_ip + 16U, ip + 12U, 4U);         /* dst IP = requester */
    memcpy(reply_ip + 12U, cst_net_local_ip, 4U); /* src IP = ours */
    reply_ip[8] = 64U;                            /* TTL */
    reply_ip[10] = 0U; reply_ip[11] = 0U;
    csum = cst_net_checksum16(reply_ip, ihl, 0U);
    reply_ip[10] = (unsigned char)(csum >> 8);
    reply_ip[11] = (unsigned char)(csum & 0xFFU);

    /* swap src/dst ports so the reply comes back from the port the
     * request was sent to, addressed to the port it came from */
    reply_udp[0] = udp[2]; reply_udp[1] = udp[3];
    reply_udp[2] = udp[0]; reply_udp[3] = udp[1];
    reply_udp[6] = 0U; reply_udp[7] = 0U;
    memcpy(pseudo, reply_ip + 12U, 4U);
    memcpy(pseudo + 4U, reply_ip + 16U, 4U);
    pseudo[8] = 0U;
    pseudo[9] = 17U;
    pseudo[10] = (unsigned char)(udp_len >> 8);
    pseudo[11] = (unsigned char)(udp_len & 0xFFU);
    psum = cst_net_sum16_raw(pseudo, 12U, 0U);
    csum = cst_net_checksum16(reply_udp, udp_len, psum);
    if (csum == 0U) {
        csum = 0xFFFFU;
    }
    reply_udp[6] = (unsigned char)(csum >> 8);
    reply_udp[7] = (unsigned char)(csum & 0xFFU);

    if (cst_net_tx_send_wait(cst_net_icmp_reply_buf, send_len)) {
        cst_net_udp_replies_sent++;
    }
}

/* Adapter matching cst_net_proto_handler_t so cst_net_handle_udp_echo()
 * can be placed straight into cst_net_proto_handlers[]. */
static void cst_net_dispatch_udp(const unsigned char *eth,
                                 unsigned int eth_len)
{
    cst_net_handle_udp_echo(eth, eth_len);
}

/* Generalization Step 6: a small, fixed-size pool of TCP connections (see
 * cst_net_tcp_tcbs[] below) instead of Step 4/5's single global TCB, plus
 * automatic retransmission of any segment that carries a SYN, FIN, or
 * data (i.e. anything that consumes sequence numbers and needs the
 * peer's ACK) if that ACK doesn't arrive within CST_NET_TCP_RTO_TICKS.
 * This is still far from a general-purpose TCP/IP stack (no windowing,
 * no pipelining of more than one unacknowledged segment per connection,
 * no congestion control, no TIME_WAIT), but it is now enough to run
 * several independent connections at once (e.g. a control connection and
 * a data connection, or several clients hitting the same listening
 * port), and to recover a connection whose SYN-ACK, data-ACK, or FIN-ACK
 * segment is lost in transit -- both of which a future FTP/SSH server
 * built on cst_net_tcp_listen()/accept()/recv()/send()/close() below
 * would need. */
enum {
    CST_TCP_CLOSED = 0,
    CST_TCP_SYN_RCVD,
    CST_TCP_ESTABLISHED,
    CST_TCP_FIN_WAIT1, /* we sent FIN (active close), waiting for its ACK */
    CST_TCP_FIN_WAIT2, /* our FIN was ACKed, waiting for the peer's FIN */
    CST_TCP_LAST_ACK   /* peer's FIN was ACKed and we sent our own FIN
                         * (passive close), waiting for its ACK */
};

#define CST_TCP_FLAG_FIN 0x01U
#define CST_TCP_FLAG_SYN 0x02U
#define CST_TCP_FLAG_RST 0x04U
#define CST_TCP_FLAG_PSH 0x08U
#define CST_TCP_FLAG_ACK 0x10U

#define CST_NET_TCP_MAX_CONN     4U
#define CST_NET_TCP_MAX_LISTEN   4U
#define CST_NET_TCP_RXBUF_SIZE   512U
#define CST_NET_TCP_MAX_PENDING_PAYLOAD 256U

/* Retransmission timing: cst_net_tcp_tick() is called once per
 * cst_net_service_poll_once() call, and every phase's poll loop calls
 * that once per iteration followed by a fixed CST_IRQ_WAIT_DELAY_MS
 * (1ms) tk_dly_tsk() -- so one tick here is roughly 1ms of wall-clock
 * time. 200 ticks (~200ms) is comfortably longer than a same-host
 * round-trip yet short enough that a real client's own I/O timeout
 * (5s in frame_injector.py's TCP_SPEC handling) never elapses first,
 * even after several retries. */
#define CST_NET_TCP_RTO_TICKS    200U
#define CST_NET_TCP_MAX_RETRIES  5U

struct cst_tcp_tcb {
    int state;
    int accepted; /* set once cst_net_tcp_accept() has handed this
                   * connection's slot index out to the caller; until
                   * then a freshly ESTABLISHED connection just sits
                   * waiting to be accepted. */
    unsigned char peer_ip[4];
    unsigned char peer_mac[6];
    unsigned short peer_port;
    unsigned short local_port;
    unsigned int snd_nxt; /* next sequence number we will send */
    unsigned int rcv_nxt; /* next sequence number we expect from peer */
    unsigned char rxbuf[CST_NET_TCP_RXBUF_SIZE];
    unsigned int rxbuf_len;

    /* The most recently sent segment that still needs the peer's ACK,
     * resent from scratch if pending_timer reaches 0 first. Only one
     * such segment is ever outstanding per connection (this
     * implementation never pipelines a second send before the first is
     * acknowledged), so a single slot is enough. */
    int pending_active;
    unsigned char pending_flags;
    unsigned int pending_seq;      /* first sequence number of that segment */
    unsigned int pending_seq_len;  /* sequence space it consumes: payload
                                    * length, or 1 for a bare SYN/FIN */
    unsigned char pending_payload[CST_NET_TCP_MAX_PENDING_PAYLOAD];
    unsigned int pending_payload_len;
    unsigned int pending_timer;
    unsigned int pending_retries;
};

static struct cst_tcp_tcb cst_net_tcp_tcbs[CST_NET_TCP_MAX_CONN];
static unsigned short cst_net_tcp_listen_ports[CST_NET_TCP_MAX_LISTEN];
static unsigned int cst_net_tcp_next_iss = 0x1000U;
static unsigned int cst_net_tcp_resets_seen; /* connections given up on
                                              * after CST_NET_TCP_MAX_RETRIES
                                              * unacknowledged retransmits */

/* Step 6 reliability test hook (see cst_report_tcp_retransmit_test()
 * below): when non-zero, the next this-many cst_net_tcp_send_tracked()
 * calls skip actual transmission (as if the segment were lost) while
 * still updating sequence-number/pending-retransmit bookkeeping
 * normally, so cst_net_tcp_tick()'s RTO-driven resend is what actually
 * puts the segment on the wire -- proving the guest's own retransmission
 * logic, not the peer's, is what recovers it. Always 0 outside that
 * phase. */
static unsigned int cst_net_tcp_debug_drop_count;

/* Ports eT-Kernel listens on for its built-in TCP test services;
 * arbitrary, chosen not to collide with any well-known service. */
#define CST_NET_TCP_ECHO_PORT 9010U
#define CST_NET_TCP_ACTIVE_CLOSE_PORT (CST_NET_TCP_ECHO_PORT + 1U)
#define CST_NET_TCP_RETRANSMIT_PORT (CST_NET_TCP_ECHO_PORT + 2U)
#define CST_NET_TCP_MULTI_PORT (CST_NET_TCP_ECHO_PORT + 3U)

/* Builds and sends one TCP/IPv4 segment for tcb's connection (dst =
 * tcb->peer_ip/peer_mac/peer_port, src = cst_net_local_ip/tcb->local_port),
 * with the given sequence/ack numbers, flag bits, and (optional) payload.
 * Built in cst_net_icmp_reply_buf for the same zero-copy-hazard reason
 * documented above it (shared with the ICMP/UDP echo responders, safe
 * since the whole RX-dispatch-to-TX-complete path here runs synchronously
 * within a single cst_net_service_poll_once() call, never overlapping
 * with another sender's use of the same buffer). Returns non-zero on
 * success. This is the raw, unconditional sender; cst_net_tcp_tick()
 * calls it directly to retransmit (bypassing cst_net_tcp_debug_drop_count,
 * which only ever affects the first, original send via
 * cst_net_tcp_send_tracked() below). */
static int cst_net_tcp_send_segment(const struct cst_tcp_tcb *tcb,
                                    unsigned int seq, unsigned int ack,
                                    unsigned char flags,
                                    const unsigned char *payload,
                                    unsigned int payload_len)
{
    unsigned char our_mac[6];
    unsigned char *ip;
    unsigned char *tcp;
    unsigned char pseudo[12];
    unsigned int tcp_len;
    unsigned int ip_total_len;
    unsigned int send_len;
    unsigned int psum;
    unsigned short csum;

    if (14U + 20U + 20U + payload_len > sizeof(cst_net_icmp_reply_buf)) {
        return 0; /* too large for this minimal (non-segmenting) sender */
    }
    cst_read_virtio_mac(cst_driver_io_base, our_mac);

    tcp_len = 20U + payload_len;
    ip_total_len = 20U + tcp_len;
    send_len = 14U + ip_total_len;
    memset(cst_net_icmp_reply_buf, 0, send_len);

    memcpy(cst_net_icmp_reply_buf, tcb->peer_mac, 6U);      /* dst MAC */
    memcpy(cst_net_icmp_reply_buf + 6U, our_mac, 6U);       /* src MAC = ours */
    cst_net_icmp_reply_buf[12] = 0x08U; cst_net_icmp_reply_buf[13] = 0x00U;

    ip = cst_net_icmp_reply_buf + 14U;
    ip[0] = 0x45U; /* version 4, IHL 5 (20 bytes, no options) */
    ip[2] = (unsigned char)(ip_total_len >> 8);
    ip[3] = (unsigned char)(ip_total_len & 0xFFU);
    ip[8] = 64U; /* TTL */
    ip[9] = 6U;  /* protocol = TCP */
    memcpy(ip + 12U, cst_net_local_ip, 4U); /* src IP = ours */
    memcpy(ip + 16U, tcb->peer_ip, 4U);     /* dst IP */
    csum = cst_net_checksum16(ip, 20U, 0U);
    ip[10] = (unsigned char)(csum >> 8);
    ip[11] = (unsigned char)(csum & 0xFFU);

    tcp = ip + 20U;
    tcp[0] = (unsigned char)(tcb->local_port >> 8);
    tcp[1] = (unsigned char)(tcb->local_port & 0xFFU);
    tcp[2] = (unsigned char)(tcb->peer_port >> 8);
    tcp[3] = (unsigned char)(tcb->peer_port & 0xFFU);
    tcp[4] = (unsigned char)(seq >> 24); tcp[5] = (unsigned char)(seq >> 16);
    tcp[6] = (unsigned char)(seq >> 8); tcp[7] = (unsigned char)(seq & 0xFFU);
    tcp[8] = (unsigned char)(ack >> 24); tcp[9] = (unsigned char)(ack >> 16);
    tcp[10] = (unsigned char)(ack >> 8); tcp[11] = (unsigned char)(ack & 0xFFU);
    tcp[12] = (unsigned char)(5U << 4); /* data offset = 5 words, no options */
    tcp[13] = flags;
    tcp[14] = 0xFFU; tcp[15] = 0xFFU; /* window (generous, fixed) */
    if (payload_len != 0U) {
        memcpy(tcp + 20U, payload, payload_len);
    }

    memcpy(pseudo, ip + 12U, 4U);
    memcpy(pseudo + 4U, ip + 16U, 4U);
    pseudo[8] = 0U;
    pseudo[9] = 6U; /* protocol = TCP */
    pseudo[10] = (unsigned char)(tcp_len >> 8);
    pseudo[11] = (unsigned char)(tcp_len & 0xFFU);
    psum = cst_net_sum16_raw(pseudo, 12U, 0U);
    csum = cst_net_checksum16(tcp, tcp_len, psum);
    tcp[16] = (unsigned char)(csum >> 8);
    tcp[17] = (unsigned char)(csum & 0xFFU);

    return cst_net_tx_send_wait(cst_net_icmp_reply_buf, send_len);
}

/* Sends a segment that consumes sequence numbers (a SYN, a FIN, and/or a
 * data payload) and therefore needs the peer's ACK, arming tcb's
 * single retransmission slot so cst_net_tcp_tick() resends it verbatim
 * if that ACK doesn't show up in time. Advances tcb->snd_nxt by the
 * amount of sequence space consumed on success. Plain ACKs that don't by
 * themselves advance snd_nxt (e.g. acknowledging received data) are not
 * sent through here -- they go straight through cst_net_tcp_send_segment()
 * above, same as real TCP's "ACKs are not individually retransmitted"
 * behavior. */
static int cst_net_tcp_send_tracked(struct cst_tcp_tcb *tcb,
                                    unsigned char flags,
                                    const unsigned char *payload,
                                    unsigned int payload_len)
{
    unsigned int seq = tcb->snd_nxt;
    unsigned int consumed = payload_len +
        ((flags & (CST_TCP_FLAG_SYN | CST_TCP_FLAG_FIN)) ? 1U : 0U);
    int sent;

    if (cst_net_tcp_debug_drop_count != 0U) {
        cst_net_tcp_debug_drop_count--;
        sent = 1; /* simulate the segment being lost in transit; see
                   * cst_net_tcp_debug_drop_count's comment above. */
    } else {
        sent = cst_net_tcp_send_segment(tcb, seq, tcb->rcv_nxt, flags,
                                        payload, payload_len);
    }
    if (!sent) {
        return 0;
    }
    tcb->snd_nxt += consumed;
    if (payload_len <= sizeof(tcb->pending_payload)) {
        tcb->pending_active = 1;
        tcb->pending_flags = flags;
        tcb->pending_seq = seq;
        tcb->pending_seq_len = consumed;
        tcb->pending_payload_len = payload_len;
        if (payload_len != 0U) {
            memcpy(tcb->pending_payload, payload, payload_len);
        }
        tcb->pending_timer = CST_NET_TCP_RTO_TICKS;
        tcb->pending_retries = 0U;
    } else {
        /* Too large to buffer for a retransmit; best-effort only (none
         * of this project's callers send anything this big yet). */
        tcb->pending_active = 0;
    }
    return 1;
}

/* Called once per cst_net_service_poll_once() call (see that function's
 * definition below): counts every in-use connection with an outstanding
 * unacknowledged segment down toward 0 and, on expiry, either resends it
 * (incrementing its retry count) or -- once CST_NET_TCP_MAX_RETRIES is
 * exceeded -- gives up and frees the connection's slot. */
static void cst_net_tcp_tick(void)
{
    unsigned int i;

    for (i = 0U; i < CST_NET_TCP_MAX_CONN; i++) {
        struct cst_tcp_tcb *tcb = &cst_net_tcp_tcbs[i];

        if (tcb->state == CST_TCP_CLOSED || !tcb->pending_active) {
            continue;
        }
        if (tcb->pending_timer > 0U) {
            tcb->pending_timer--;
            continue;
        }
        if (tcb->pending_retries >= CST_NET_TCP_MAX_RETRIES) {
            tcb->pending_active = 0;
            tcb->state = CST_TCP_CLOSED; /* also frees this slot for reuse */
            cst_net_tcp_resets_seen++;
            continue;
        }
        cst_net_tcp_send_segment(tcb, tcb->pending_seq, tcb->rcv_nxt,
            tcb->pending_flags,
            tcb->pending_payload_len ? tcb->pending_payload : NULL,
            tcb->pending_payload_len);
        tcb->pending_retries++;
        tcb->pending_timer = CST_NET_TCP_RTO_TICKS;
    }
}

static int cst_net_tcp_is_port_listening(unsigned short port)
{
    unsigned int i;

    for (i = 0U; i < CST_NET_TCP_MAX_LISTEN; i++) {
        if (cst_net_tcp_listen_ports[i] == port) {
            return 1;
        }
    }
    return 0;
}

/* Finds the in-use connection slot matching this exact (peer IP, peer
 * port, local port) tuple, or NULL if none matches (a stray/duplicate
 * segment for a connection we don't -- or no longer -- have). */
static struct cst_tcp_tcb *cst_net_tcp_find_tcb(const unsigned char peer_ip[4],
                                                unsigned short peer_port,
                                                unsigned short local_port)
{
    unsigned int i;

    for (i = 0U; i < CST_NET_TCP_MAX_CONN; i++) {
        struct cst_tcp_tcb *tcb = &cst_net_tcp_tcbs[i];

        if (tcb->state != CST_TCP_CLOSED &&
            memcmp(tcb->peer_ip, peer_ip, 4U) == 0 &&
            tcb->peer_port == peer_port && tcb->local_port == local_port) {
            return tcb;
        }
    }
    return NULL;
}

/* Returns a free (CST_TCP_CLOSED) slot for a brand-new connection, or
 * NULL if every slot in cst_net_tcp_tcbs[] is currently in use; the
 * caller drops the SYN in that case and the peer's own TCP stack will
 * retry it. */
static struct cst_tcp_tcb *cst_net_tcp_alloc_tcb(void)
{
    unsigned int i;

    for (i = 0U; i < CST_NET_TCP_MAX_CONN; i++) {
        if (cst_net_tcp_tcbs[i].state == CST_TCP_CLOSED) {
            return &cst_net_tcp_tcbs[i];
        }
    }
    return NULL;
}

/* Answers TCP segments addressed to one of cst_net_tcp_listen_ports[]
 * (to start a new connection) or matching an existing entry in
 * cst_net_tcp_tcbs[] (to continue one), running the same handshake/
 * data/close state machine as Step 4/5, just against a connection pool
 * instead of a single global TCB. Anything else (other protocols, other
 * destinations, unrecognized connections) is ignored. */
static void cst_net_handle_tcp(const unsigned char *frame,
                               unsigned int frame_len)
{
    const unsigned char *ip = frame + 14U;
    const unsigned char *tcp;
    struct cst_tcp_tcb *tcb;
    const unsigned char *payload;
    unsigned int ihl;
    unsigned int tcp_hlen;
    unsigned int ip_total_len;
    unsigned int tcp_seg_len;
    unsigned int payload_len;
    unsigned int seq;
    unsigned int ack_seq;
    unsigned short src_port;
    unsigned short dst_port;
    unsigned char flags;

    if (frame_len < 14U + 20U + 20U || (ip[0] >> 4) != 4U) {
        return;
    }
    ihl = (unsigned int)(ip[0] & 0x0FU) * 4U;
    if (ihl < 20U || frame_len < 14U + ihl + 20U || ip[9] != 6U) {
        return; /* not a plain IPv4/TCP frame */
    }
    if (memcmp(ip + 16U, cst_net_local_ip, 4U) != 0) {
        return; /* not addressed to us */
    }
    tcp = ip + ihl;
    dst_port = (unsigned short)(((unsigned short)tcp[2] << 8) | tcp[3]);
    tcp_hlen = (unsigned int)((tcp[12] >> 4) & 0x0FU) * 4U;
    ip_total_len = (unsigned int)(((unsigned short)ip[2] << 8) | ip[3]);
    if (tcp_hlen < 20U || ihl + tcp_hlen > ip_total_len ||
        14U + ip_total_len > frame_len) {
        return;
    }
    tcp_seg_len = ip_total_len - ihl;
    payload = tcp + tcp_hlen;
    payload_len = tcp_seg_len - tcp_hlen;

    src_port = (unsigned short)(((unsigned short)tcp[0] << 8) | tcp[1]);
    seq = ((unsigned int)tcp[4] << 24) | ((unsigned int)tcp[5] << 16) |
          ((unsigned int)tcp[6] << 8) | (unsigned int)tcp[7];
    ack_seq = ((unsigned int)tcp[8] << 24) | ((unsigned int)tcp[9] << 16) |
              ((unsigned int)tcp[10] << 8) | (unsigned int)tcp[11];
    flags = tcp[13];

    if (flags & CST_TCP_FLAG_RST) {
        tcb = cst_net_tcp_find_tcb(ip + 12U, src_port, dst_port);
        if (tcb != NULL) {
            tcb->state = CST_TCP_CLOSED;
        }
        return;
    }

    if ((flags & CST_TCP_FLAG_SYN) && !(flags & CST_TCP_FLAG_ACK)) {
        /* New connection attempt (or a retransmit of one already
         * in-flight, in which case reuse its existing slot instead of
         * allocating a second one for the same peer/port). */
        if (!cst_net_tcp_is_port_listening(dst_port)) {
            return; /* nobody is listening on this port */
        }
        tcb = cst_net_tcp_find_tcb(ip + 12U, src_port, dst_port);
        if (tcb == NULL) {
            tcb = cst_net_tcp_alloc_tcb();
            if (tcb == NULL) {
                return; /* connection pool full; drop, peer will retry */
            }
            memset(tcb, 0, sizeof(*tcb));
            memcpy(tcb->peer_ip, ip + 12U, 4U);
            memcpy(tcb->peer_mac, frame + 6U, 6U);
            tcb->peer_port = src_port;
            tcb->local_port = dst_port;
        }
        tcb->rcv_nxt = seq + 1U;
        tcb->snd_nxt = cst_net_tcp_next_iss;
        cst_net_tcp_next_iss += 0x1000U;
        if (cst_net_tcp_send_tracked(tcb,
                CST_TCP_FLAG_SYN | CST_TCP_FLAG_ACK, NULL, 0U)) {
            tcb->state = CST_TCP_SYN_RCVD;
        }
        return;
    }

    /* Every other segment must belong to a connection we already know
     * about; a stray retransmit or unrelated traffic for anything else
     * is ignored. */
    tcb = cst_net_tcp_find_tcb(ip + 12U, src_port, dst_port);
    if (tcb == NULL) {
        return;
    }

    if ((flags & CST_TCP_FLAG_ACK) && tcb->pending_active) {
        unsigned int acked_thru = tcb->pending_seq + tcb->pending_seq_len;

        if ((int)(ack_seq - acked_thru) >= 0) {
            tcb->pending_active = 0; /* our outstanding segment was ACKed */
        }
    }

    if (tcb->state == CST_TCP_SYN_RCVD) {
        if ((flags & CST_TCP_FLAG_ACK) && ack_seq == tcb->snd_nxt) {
            tcb->state = CST_TCP_ESTABLISHED;
        } else {
            return;
        }
        /* fall through: the final handshake ACK may already be carrying
         * data (common when the client's stack coalesces it), so let the
         * ESTABLISHED-state handling below still see this same segment. */
    }

    if (tcb->state == CST_TCP_ESTABLISHED) {
        if (payload_len != 0U && seq == tcb->rcv_nxt) {
            /* Buffer the payload for cst_net_tcp_recv() rather than
             * echoing it back here; what a caller does with received
             * bytes is up to it, via cst_net_tcp_send(). Silently drop if
             * the caller hasn't drained the buffer fast enough to make
             * room; the peer's own TCP stack will retransmit an
             * unacknowledged segment. */
            if (tcb->rxbuf_len + payload_len <= sizeof(tcb->rxbuf)) {
                memcpy(tcb->rxbuf + tcb->rxbuf_len, payload, payload_len);
                tcb->rxbuf_len += payload_len;
                tcb->rcv_nxt += payload_len;
                cst_net_tcp_send_segment(tcb, tcb->snd_nxt, tcb->rcv_nxt,
                                         CST_TCP_FLAG_ACK, NULL, 0U);
            }
        }
        if (flags & CST_TCP_FLAG_FIN) {
            tcb->rcv_nxt++; /* FIN consumes one sequence number */
            if (cst_net_tcp_send_segment(tcb, tcb->snd_nxt, tcb->rcv_nxt,
                    CST_TCP_FLAG_ACK, NULL, 0U) &&
                cst_net_tcp_send_tracked(tcb,
                    CST_TCP_FLAG_FIN | CST_TCP_FLAG_ACK, NULL, 0U)) {
                tcb->state = CST_TCP_LAST_ACK;
            }
        }
        return;
    }

    /* Active close (cst_net_tcp_close() already sent our FIN): wait for
     * it to be ACKed, and separately watch for the peer closing at the
     * same time (a simultaneous close). Real TCP would linger in
     * TIME_WAIT after this; skipped here since a freed slot is
     * immediately reusable and nothing reuses a port fast enough for
     * stray duplicate segments to matter in this environment. */
    if (tcb->state == CST_TCP_FIN_WAIT1 || tcb->state == CST_TCP_FIN_WAIT2) {
        if (tcb->state == CST_TCP_FIN_WAIT1 &&
            (flags & CST_TCP_FLAG_ACK) && ack_seq == tcb->snd_nxt) {
            tcb->state = CST_TCP_FIN_WAIT2;
        }
        if (flags & CST_TCP_FLAG_FIN) {
            tcb->rcv_nxt++;
            cst_net_tcp_send_segment(tcb, tcb->snd_nxt, tcb->rcv_nxt,
                                     CST_TCP_FLAG_ACK, NULL, 0U);
            tcb->state = CST_TCP_CLOSED;
        }
        return;
    }

    if (tcb->state == CST_TCP_LAST_ACK) {
        if ((flags & CST_TCP_FLAG_ACK) && ack_seq == tcb->snd_nxt) {
            tcb->state = CST_TCP_CLOSED;
        }
    }
}

/* Adapter matching cst_net_proto_handler_t so cst_net_handle_tcp() can be
 * placed straight into cst_net_proto_handlers[]. */
static void cst_net_dispatch_tcp(const unsigned char *eth,
                                 unsigned int eth_len)
{
    cst_net_handle_tcp(eth, eth_len);
}

/* Generalization Step 5/6: socket-style API layered on top of the
 * connection pool above. This is what a future FTP/SSH server
 * implementation would call instead of poking cst_net_handle_tcp()
 * internals directly: listen() to accept connections on one or more
 * ports, accept() to pick up each newly established one (returning a
 * small integer "socket" handle -- really just its cst_net_tcp_tcbs[]
 * index -- to pass to the calls below), is_established()/recv() to
 * react to it, send() to answer, and close() to end it. Up to
 * CST_NET_TCP_MAX_CONN connections can be open at once. */

/* Arms passive-open on the given TCP port (idempotent: listening on a
 * port already being listened on is a no-op success). Returns non-zero
 * on success, 0 if every listen slot is already in use or port is 0. */
int cst_net_tcp_listen(unsigned short port)
{
    unsigned int i;
    unsigned int free_slot = CST_NET_TCP_MAX_LISTEN;

    if (port == 0U) {
        return 0;
    }
    for (i = 0U; i < CST_NET_TCP_MAX_LISTEN; i++) {
        if (cst_net_tcp_listen_ports[i] == port) {
            return 1; /* already listening */
        }
        if (cst_net_tcp_listen_ports[i] == 0U && free_slot == CST_NET_TCP_MAX_LISTEN) {
            free_slot = i;
        }
    }
    if (free_slot == CST_NET_TCP_MAX_LISTEN) {
        return 0; /* every listen slot already in use */
    }
    cst_net_tcp_listen_ports[free_slot] = port;
    return 1;
}

/* Stops accepting new connections on the given port (existing
 * connections already accepted are unaffected). */
void cst_net_tcp_unlisten(unsigned short port)
{
    unsigned int i;

    for (i = 0U; i < CST_NET_TCP_MAX_LISTEN; i++) {
        if (cst_net_tcp_listen_ports[i] == port) {
            cst_net_tcp_listen_ports[i] = 0U;
        }
    }
}

/* Returns the socket handle of a connection that just became
 * ESTABLISHED and hasn't been accept()ed yet, or -1 if none is waiting.
 * Call this once per cst_net_service_poll_once() iteration to notice new
 * connections on any listening port. */
int cst_net_tcp_accept(void)
{
    unsigned int i;

    for (i = 0U; i < CST_NET_TCP_MAX_CONN; i++) {
        struct cst_tcp_tcb *tcb = &cst_net_tcp_tcbs[i];

        if (tcb->state == CST_TCP_ESTABLISHED && !tcb->accepted) {
            tcb->accepted = 1;
            return (int)i;
        }
    }
    return -1;
}

int cst_net_tcp_is_established(int sock)
{
    if (sock < 0 || (unsigned int)sock >= CST_NET_TCP_MAX_CONN) {
        return 0;
    }
    return cst_net_tcp_tcbs[sock].state == CST_TCP_ESTABLISHED;
}

int cst_net_tcp_is_closed(int sock)
{
    if (sock < 0 || (unsigned int)sock >= CST_NET_TCP_MAX_CONN) {
        return 1;
    }
    return cst_net_tcp_tcbs[sock].state == CST_TCP_CLOSED;
}

/* Copies up to maxlen bytes of data already received on sock into buf,
 * removing them from that connection's internal buffer (so a partial
 * read followed by another cst_net_tcp_recv() call picks up where the
 * first left off). Returns the number of bytes copied, which is 0 if
 * nothing has arrived yet or sock is invalid. */
unsigned int cst_net_tcp_recv(int sock, unsigned char *buf, unsigned int maxlen)
{
    struct cst_tcp_tcb *tcb;
    unsigned int n;

    if (sock < 0 || (unsigned int)sock >= CST_NET_TCP_MAX_CONN) {
        return 0U;
    }
    tcb = &cst_net_tcp_tcbs[sock];
    n = tcb->rxbuf_len;
    if (n > maxlen) {
        n = maxlen;
    }
    if (n == 0U) {
        return 0U;
    }
    memcpy(buf, tcb->rxbuf, n);
    if (n < tcb->rxbuf_len) {
        memmove(tcb->rxbuf, tcb->rxbuf + n, tcb->rxbuf_len - n);
    }
    tcb->rxbuf_len -= n;
    return n;
}

/* Sends data on sock (must be ESTABLISHED). Returns non-zero on success.
 * Like cst_net_tcp_send_segment(), this is a minimal non-segmenting
 * sender: len must fit in a single frame (see its size check), which is
 * enough for the short request/response messages this project's tests
 * exchange so far. The segment is tracked for automatic retransmission
 * (see cst_net_tcp_send_tracked()) until the peer ACKs it. */
int cst_net_tcp_send(int sock, const unsigned char *data, unsigned int len)
{
    struct cst_tcp_tcb *tcb;

    if (sock < 0 || (unsigned int)sock >= CST_NET_TCP_MAX_CONN) {
        return 0;
    }
    tcb = &cst_net_tcp_tcbs[sock];
    if (tcb->state != CST_TCP_ESTABLISHED) {
        return 0;
    }
    return cst_net_tcp_send_tracked(tcb, CST_TCP_FLAG_ACK | CST_TCP_FLAG_PSH,
                                    data, len);
}

/* Initiates an active close (sends our FIN, tracked for retransmission
 * like any other sequence-consuming segment) on sock. Only valid while
 * ESTABLISHED; a peer-initiated close (its FIN arriving first) is
 * handled automatically by cst_net_handle_tcp() and needs no call to
 * this. Returns non-zero on success. */
int cst_net_tcp_close(int sock)
{
    struct cst_tcp_tcb *tcb;

    if (sock < 0 || (unsigned int)sock >= CST_NET_TCP_MAX_CONN) {
        return 0;
    }
    tcb = &cst_net_tcp_tcbs[sock];
    if (tcb->state != CST_TCP_ESTABLISHED) {
        return 0;
    }
    if (!cst_net_tcp_send_tracked(tcb, CST_TCP_FLAG_FIN | CST_TCP_FLAG_ACK,
            NULL, 0U)) {
        return 0;
    }
    tcb->state = CST_TCP_FIN_WAIT1;
    return 1;
}

static int cst_net_service_ready;

/* One-time setup for the persistent network service: registers the
 * built-in protocol handlers (Step 3 will add UDP/TCP alongside these
 * without touching this function or the dispatch loop below) and
 * announces our address with a gratuitous ARP so peers pick up our MAC
 * immediately rather than waiting for their own ARP timeout. Safe to call
 * more than once (re-registration and a second gratuitous ARP are
 * harmless); only actually (re)initializes the handler table once. */
static void cst_net_service_init(void)
{
    if (!cst_driver_ready) {
        return;
    }
    if (!cst_net_service_ready) {
        cst_net_proto_handler_count = 0U;
        cst_net_register_proto_handler(0x0806U, cst_net_dispatch_arp);
        cst_net_register_proto_handler(0x0800U, cst_net_dispatch_icmp);
        cst_net_register_proto_handler(0x0800U, cst_net_dispatch_udp);
        cst_net_register_proto_handler(0x0800U, cst_net_dispatch_tcp);
        memset(cst_net_tcp_tcbs, 0, sizeof(cst_net_tcp_tcbs));
        memset(cst_net_tcp_listen_ports, 0, sizeof(cst_net_tcp_listen_ports));
        cst_net_service_ready = 1;
    }
    cst_net_send_gratuitous_arp();
}

/* Generalization Step 1: a single non-blocking pass over whatever frames
 * are currently queued on the persistent Virtio-net RX ring, dispatched
 * to whichever registered handler (see cst_net_register_proto_handler())
 * matches each frame's EtherType. Returns the number of frames dequeued
 * (0 if none were waiting), or -1 if the RX poll itself failed.
 *
 * This is deliberately decoupled from any test-phase loop: today it is
 * driven by cst_report_arp_icmp_responder()'s polling loop below, but any
 * future persistent driver task (real background service, once one
 * exists) can call this same function on every iteration instead. */
static int cst_net_service_poll_once(void)
{
    unsigned char frame[CST_RX_BUFFER_BYTES];
    unsigned int frame_len;
    int rx_polled;
    int dequeued = 0;

    if (!cst_driver_ready) {
        return -1;
    }
    cst_net_tcp_tick(); /* age/retransmit any pending TCP segment first */
    rx_polled = cst_driver_rx_poll();
    if (rx_polled < 0) {
        return -1;
    }
    while (acn_virtio_net_rx_dequeue(frame, &frame_len) != 0) {
        unsigned char *eth;
        unsigned int eth_len;
        unsigned int ethertype;
        unsigned int i;

        /*
         * acn_virtio_net_rx_dequeue() returns the raw virtio-net RX
         * buffer, which still has the CST_VIRTIO_NET_HDR_LEN-byte
         * virtio_net_hdr prepended ahead of the actual Ethernet frame
         * (see e.g. the RPC response parsing, which always skips this
         * many bytes before looking at the Ethernet header).
         */
        if (frame_len <= CST_VIRTIO_NET_HDR_LEN + 14U) {
            continue;
        }
        eth = frame + CST_VIRTIO_NET_HDR_LEN;
        eth_len = frame_len - CST_VIRTIO_NET_HDR_LEN;
        ethertype = ((unsigned int)eth[12] << 8) | eth[13];
        dequeued++;
        /*
         * Generalization Step 3: no "break" on first match. Multiple
         * protocols share EtherType 0x0800 (IPv4): ICMP and UDP handlers
         * are both registered against it and each independently checks
         * the IP protocol field (ip[9]) before doing anything, ignoring
         * frames that are not theirs. Running every matching handler
         * (rather than stopping at the first) is what lets that
         * registration style work without the dispatch loop itself
         * knowing about IP protocol numbers.
         */
        for (i = 0U; i < cst_net_proto_handler_count; i++) {
            if (cst_net_proto_handlers[i].ethertype == ethertype) {
                cst_net_proto_handlers[i].handler(eth, eth_len);
            }
        }
    }
    return dequeued;
}

/* Prints a 4-byte IPv4 address in ordinary dotted-decimal form, e.g.
 * "192.168.0.50". Used in place of hardcoded address strings so log
 * output stays accurate now that cst_net_local_ip can be changed via
 * cst_net_set_local_ip(). */
static void cst_net_put_ip(const unsigned char ip[4])
{
    cst_putu64(ip[0]); cst_puts(".");
    cst_putu64(ip[1]); cst_puts(".");
    cst_putu64(ip[2]); cst_puts(".");
    cst_putu64(ip[3]);
}

void cst_report_arp_icmp_responder(void)
{
    unsigned int remaining = CST_IRQ_WAIT_LOOPS * 20U;
    const unsigned int expect_pings = 4U;

    cst_puts("  Phase 40: ARP + ICMP echo responder test (standard protocols, no RPC)\r\n");
    if (!cst_driver_ready) {
        cst_puts("    FAIL: persistent Virtio-net driver is not ready\r\n");
        return;
    }
    cst_net_arp_replies_sent = 0U;
    cst_net_icmp_replies_sent = 0U;
    cst_net_service_init();

    cst_puts("    Assigned static IP: ");
    cst_net_put_ip(cst_net_local_ip);
    cst_puts("\r\n");
    cst_puts("    PING_SPEC: target=");
    cst_net_put_ip(cst_net_local_ip);
    cst_puts(" count=");
    cst_putu64(expect_pings);
    cst_puts("\r\n");

    while (remaining > 0U) {
        if (cst_net_service_poll_once() < 0) {
            break;
        }
        if (cst_net_icmp_replies_sent >= expect_pings) {
            break;
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
        remaining--;
    }

    cst_puts("    ARP replies sent: ");
    cst_putu64(cst_net_arp_replies_sent);
    cst_puts("\r\n");
    cst_puts("    ICMP echo replies sent: ");
    cst_putu64(cst_net_icmp_replies_sent);
    cst_puts("\r\n");
    if (cst_net_icmp_replies_sent >= expect_pings) {
        cst_puts("    PASS: virtio-net ARP/ICMP responder is operational\r\n");
    } else {
        cst_puts("    FAIL: virtio-net ARP/ICMP responder incomplete\r\n");
    }
}

/* Generalization Step 2: active ARP resolution, built on top of the
 * passive cache cst_net_dispatch_arp() already fills in. Returns
 * immediately on a cache hit; otherwise broadcasts a "who-has target_ip"
 * request and polls the RX ring (via cst_net_service_poll_once(), the
 * same entry point Phase 40 drives) until the ensuing reply is dispatched
 * and lands in the cache, or the budget runs out. This is what a future
 * UDP/TCP TX path (Step 3) will call to learn the destination MAC before
 * it can send anything to an address it hasn't heard from yet. */
#define CST_ARP_RESOLVE_WAIT_LOOPS (CST_IRQ_WAIT_LOOPS * 5U)

int cst_net_arp_resolve(const unsigned char target_ip[4],
                        unsigned char mac_out[6])
{
    unsigned char request[60];
    unsigned char our_mac[6];
    unsigned int remaining;

    if (cst_net_arp_cache_lookup(target_ip, mac_out)) {
        return 1;
    }
    if (!cst_driver_ready) {
        return 0;
    }
    cst_net_service_init();

    cst_read_virtio_mac(cst_driver_io_base, our_mac);
    memset(request, 0, sizeof(request));
    memset(request, 0xFFU, 6U);                  /* dst MAC = broadcast */
    memcpy(request + 6U, our_mac, 6U);           /* src MAC = ours */
    request[12] = 0x08U; request[13] = 0x06U;    /* EtherType = ARP */
    request[14] = 0x00U; request[15] = 0x01U;    /* HTYPE = Ethernet */
    request[16] = 0x08U; request[17] = 0x00U;    /* PTYPE = IPv4 */
    request[18] = 6U;                            /* HLEN */
    request[19] = 4U;                            /* PLEN */
    request[20] = 0x00U; request[21] = 0x01U;    /* OPER = request */
    memcpy(request + 22U, our_mac, 6U);          /* SHA = ours */
    memcpy(request + 28U, cst_net_local_ip, 4U); /* SPA = ours */
    memset(request + 32U, 0U, 6U);               /* THA = unknown */
    memcpy(request + 38U, target_ip, 4U);        /* TPA = who we're asking about */

    if (!cst_net_tx_send_wait(request, sizeof(request))) {
        return 0;
    }

    remaining = CST_ARP_RESOLVE_WAIT_LOOPS;
    while (remaining > 0U) {
        int polled = cst_net_service_poll_once();

        if (cst_net_arp_cache_lookup(target_ip, mac_out)) {
            return 1;
        }
        if (polled < 0) {
            break;
        }
        if (polled == 0) {
            tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
        }
        remaining--;
    }
    return 0;
}

/*
 * Phase 41: ARP cache + active resolution test, layered on Phase 40's
 * responder. Where Phase 40 only ever answers ARP/ICMP requests aimed at
 * us, this exercises the other direction: eT-Kernel itself asking "who
 * has <address>" and resolving the answer through the same passive
 * cache/dispatch machinery, exactly as a future UDP/TCP TX path would
 * need to before addressing a peer it hasn't heard from yet. The target
 * is Service VM's own bridge address (acrn-br0, 192.168.0.100), which is
 * always up and ARP-responsive whenever the User VM is running.
 */
void cst_report_arp_cache_resolution(void)
{
    static const unsigned char target_ip[4] = { 192U, 168U, 0U, 100U };
    unsigned char mac[6];
    unsigned char cached_mac[6];

    cst_puts("  Phase 41: ARP cache + active resolution test (standard protocols, no RPC)\r\n");
    if (!cst_driver_ready) {
        cst_puts("    FAIL: persistent Virtio-net driver is not ready\r\n");
        return;
    }
    cst_net_service_init();

    cst_puts("    Resolving (active ARP): ");
    cst_net_put_ip(target_ip);
    cst_puts("\r\n");

    if (!cst_net_arp_resolve(target_ip, mac)) {
        cst_puts("    FAIL: timed out waiting for ARP reply\r\n");
        return;
    }
    cst_puts("    Resolved to MAC: ");
    cst_put_mac_plain(mac);
    cst_puts("\r\n");

    if (cst_net_arp_cache_lookup(target_ip, cached_mac) &&
        memcmp(mac, cached_mac, 6U) == 0) {
        cst_puts("    Cache hit confirmed on second lookup (no re-send needed)\r\n");
        cst_puts("    PASS: active ARP resolution + cache are operational\r\n");
    } else {
        cst_puts("    FAIL: resolved address did not persist in cache\r\n");
    }
}

/*
 * Phase 42: UDP send/receive test over the persistent virtio-net driver.
 *
 * Exercises both directions of Step 3's new UDP transport:
 *  (a) an outbound cst_net_udp_send() to Service VM's bridge address,
 *      proving eT-Kernel can originate a UDP datagram addressed to an
 *      arbitrary peer (resolving its MAC via Step 2's active ARP
 *      resolution). Nothing listens on this port on the Service VM side,
 *      so this is a one-way, fire-and-forget check (send success only),
 *      the same limitation Phase 24/26/28's TX-only checks already have;
 *  (b) the built-in UDP echo responder (cst_net_handle_udp_echo() above),
 *      answering external "echo" probes the same way Phase 40 answers
 *      external pings: it prints a self-describing UDP_SPEC line before
 *      polling so an external script (see frame_injector.py) can send
 *      probe datagrams at the right moment.
 */
void cst_report_udp_echo_responder(void)
{
    static const unsigned char send_target_ip[4] = { 192U, 168U, 0U, 100U };
    static const unsigned char udp_payload[] = "PHASE42-UDP-PROBE";
    const unsigned short send_target_port = 9008U;
    const unsigned short send_src_port = 9009U;
    unsigned int remaining = CST_IRQ_WAIT_LOOPS * 20U;
    const unsigned int expect_echoes = 4U;

    cst_puts("  Phase 42: UDP send/receive test (standard protocols, no RPC)\r\n");
    if (!cst_driver_ready) {
        cst_puts("    FAIL: persistent Virtio-net driver is not ready\r\n");
        return;
    }
    cst_net_udp_replies_sent = 0U;
    cst_net_service_init();

    cst_puts("    Sending outbound UDP datagram to ");
    cst_net_put_ip(send_target_ip);
    cst_puts(":");
    cst_putu64(send_target_port);
    cst_puts("\r\n");
    if (cst_net_udp_send(send_target_ip, send_target_port, send_src_port,
                         udp_payload, sizeof(udp_payload) - 1U)) {
        cst_puts("    PASS: outbound UDP datagram accepted by the device\r\n");
    } else {
        cst_puts("    FAIL: outbound UDP datagram was not accepted\r\n");
    }

    cst_puts("    Assigned static IP: ");
    cst_net_put_ip(cst_net_local_ip);
    cst_puts("\r\n");
    cst_puts("    UDP_SPEC: target=");
    cst_net_put_ip(cst_net_local_ip);
    cst_puts(" port=");
    cst_putu64(CST_NET_UDP_ECHO_PORT);
    cst_puts(" count=");
    cst_putu64(expect_echoes);
    cst_puts("\r\n");

    while (remaining > 0U) {
        if (cst_net_service_poll_once() < 0) {
            break;
        }
        if (cst_net_udp_replies_sent >= expect_echoes) {
            break;
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
        remaining--;
    }

    cst_puts("    UDP echo replies sent: ");
    cst_putu64(cst_net_udp_replies_sent);
    cst_puts("\r\n");
    if (cst_net_udp_replies_sent >= expect_echoes) {
        cst_puts("    PASS: virtio-net UDP echo responder is operational\r\n");
    } else {
        cst_puts("    FAIL: virtio-net UDP echo responder incomplete\r\n");
    }
}

/*
 * Phase 43: TCP handshake + echo + close test, exercising the
 * cst_net_tcp_listen()/accept()/is_established()/recv()/send() socket-
 * style API (Generalization Step 5/6) against a real TCP client (an
 * ordinary connect()/send()/recv()/close() from Service VM, via an
 * external script; see frame_injector.py's TCP_SPEC handling). This is
 * the first phase to validate a full TCP conversation over virtio-net
 * with no Service VM RPC involved: SYN/SYN-ACK/ACK handshake, at least
 * one data segment echoed back byte-for-byte, and a clean FIN/ACK
 * teardown afterward -- driven entirely from this function's own poll
 * loop rather than from inside the transport layer, exactly as a future
 * FTP/SSH server built on the same API would do.
 *
 * Like Phase 40/42, eT-Kernel can't originate the client side of this
 * itself (nothing else on the bridge is expected to have a TCP server
 * running that this guest could usefully connect() to yet), so it prints
 * a self-describing TCP_SPEC line before it starts polling, and PASS/FAIL
 * is judged purely from what was observed through the socket API.
 */
void cst_report_tcp_echo_responder(void)
{
    unsigned int remaining = CST_IRQ_WAIT_LOOPS * 20U;
    const unsigned int expect_bytes = 1U; /* at least one payload segment */
    unsigned int echo_bytes = 0U;
    unsigned int closes_seen = 0U;
    int sock = -1;
    unsigned char buf[256];

    cst_puts("  Phase 43: TCP handshake + echo + close test (standard protocols, no RPC)\r\n");
    if (!cst_driver_ready) {
        cst_puts("    FAIL: persistent Virtio-net driver is not ready\r\n");
        return;
    }
    cst_net_service_init();
    cst_net_tcp_listen(CST_NET_TCP_ECHO_PORT);

    cst_puts("    Assigned static IP: ");
    cst_net_put_ip(cst_net_local_ip);
    cst_puts("\r\n");
    cst_puts("    TCP_SPEC: target=");
    cst_net_put_ip(cst_net_local_ip);
    cst_puts(" port=");
    cst_putu64(CST_NET_TCP_ECHO_PORT);
    cst_puts("\r\n");

    while (remaining > 0U) {
        if (cst_net_service_poll_once() < 0) {
            break;
        }
        if (sock < 0) {
            sock = cst_net_tcp_accept();
        }
        if (sock >= 0 && cst_net_tcp_is_established(sock)) {
            unsigned int n = cst_net_tcp_recv(sock, buf, sizeof(buf));

            if (n != 0U) {
                cst_net_tcp_send(sock, buf, n);
                echo_bytes += n;
            }
        } else if (sock >= 0 && cst_net_tcp_is_closed(sock)) {
            closes_seen++;
            sock = -1; /* ready to accept a further connection */
        }
        if (echo_bytes >= expect_bytes && closes_seen >= 1U) {
            break;
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
        remaining--;
    }

    cst_puts("    TCP bytes echoed: ");
    cst_putu64(echo_bytes);
    cst_puts("\r\n");
    cst_puts("    TCP connections closed cleanly: ");
    cst_putu64(closes_seen);
    cst_puts("\r\n");
    if (echo_bytes >= expect_bytes && closes_seen >= 1U) {
        cst_puts("    PASS: virtio-net TCP echo responder is operational\r\n");
    } else {
        cst_puts("    FAIL: virtio-net TCP echo responder incomplete\r\n");
    }
}

/*
 * Phase 44: TCP active-close test. Phase 43 above only ever answers a
 * FIN the peer sends first (a passive close); this phase instead
 * exercises cst_net_tcp_close() -- the socket API's active-close call --
 * by answering the client's request and then, without waiting to be
 * asked, closing its own end (CST_TCP_ESTABLISHED -> FIN_WAIT1 ->
 * FIN_WAIT2 -> CLOSED once the client's own close() sends its FIN back).
 * This is the shape a finite request/response service (e.g. a control
 * connection that answers one command and hangs up) would use, as
 * opposed to Phase 43's echo-until-the-peer-hangs-up shape.
 *
 * frame_injector.py's TCP_SPEC handling always closes its end of the
 * connection itself (via a "with socket.create_connection(...)"
 * block) after reading the echoed response, regardless of which side
 * sends FIN first, so the very same TCP_SPEC-driven client works
 * unmodified for this phase too; only the port differs.
 */
void cst_report_tcp_active_close(void)
{
    unsigned int remaining = CST_IRQ_WAIT_LOOPS * 20U;
    const unsigned int expect_bytes = 1U; /* at least one payload segment */
    unsigned int echo_bytes = 0U;
    unsigned int closes_seen = 0U;
    int sock = -1;
    int close_requested = 0;
    unsigned char buf[256];

    cst_puts("  Phase 44: TCP active close test (server-initiated FIN, socket API)\r\n");
    if (!cst_driver_ready) {
        cst_puts("    FAIL: persistent Virtio-net driver is not ready\r\n");
        return;
    }
    cst_net_service_init();
    cst_net_tcp_listen(CST_NET_TCP_ACTIVE_CLOSE_PORT);

    cst_puts("    Assigned static IP: ");
    cst_net_put_ip(cst_net_local_ip);
    cst_puts("\r\n");
    cst_puts("    TCP_SPEC: target=");
    cst_net_put_ip(cst_net_local_ip);
    cst_puts(" port=");
    cst_putu64(CST_NET_TCP_ACTIVE_CLOSE_PORT);
    cst_puts("\r\n");

    while (remaining > 0U) {
        if (cst_net_service_poll_once() < 0) {
            break;
        }
        if (sock < 0) {
            sock = cst_net_tcp_accept();
        }
        if (sock >= 0 && cst_net_tcp_is_established(sock)) {
            if (!close_requested) {
                unsigned int n = cst_net_tcp_recv(sock, buf, sizeof(buf));

                if (n != 0U) {
                    cst_net_tcp_send(sock, buf, n);
                    echo_bytes += n;
                    cst_net_tcp_close(sock); /* active close, unlike Phase 43 */
                    close_requested = 1;
                }
            }
        } else if (sock >= 0 && cst_net_tcp_is_closed(sock)) {
            closes_seen++;
            sock = -1;
            close_requested = 0;
        }
        if (echo_bytes >= expect_bytes && closes_seen >= 1U) {
            break;
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
        remaining--;
    }

    cst_puts("    TCP bytes echoed: ");
    cst_putu64(echo_bytes);
    cst_puts("\r\n");
    cst_puts("    TCP connections actively closed: ");
    cst_putu64(closes_seen);
    cst_puts("\r\n");
    if (echo_bytes >= expect_bytes && closes_seen >= 1U) {
        cst_puts("    PASS: virtio-net TCP active-close path is operational\r\n");
    } else {
        cst_puts("    FAIL: virtio-net TCP active-close path incomplete\r\n");
    }
}

/*
 * Phase 45: TCP retransmission test. Uses cst_net_tcp_debug_drop_count to
 * simulate the very first tracked segment of the connection (the
 * SYN-ACK) being lost in transit, then relies entirely on
 * cst_net_tcp_tick()'s RTO-driven resend -- not on the real client's own
 * TCP stack retrying its SYN -- to actually complete the handshake a
 * short time later. This proves the guest's own retransmission logic is
 * what recovers a dropped segment: frame_injector.py's TCP_SPEC client
 * uses an ordinary 5s connect()/recv() timeout, comfortably longer than
 * CST_NET_TCP_RTO_TICKS (~200ms), so if this phase reports success it is
 * because our resend put a second SYN-ACK on the wire in time, not
 * because the client happened to retry first.
 */
void cst_report_tcp_retransmit_test(void)
{
    unsigned int remaining = CST_IRQ_WAIT_LOOPS * 20U;
    const unsigned int expect_bytes = 1U;
    unsigned int echo_bytes = 0U;
    unsigned int closes_seen = 0U;
    unsigned int resends_before = cst_net_tcp_resets_seen;
    int sock = -1;
    unsigned char buf[256];

    cst_puts("  Phase 45: TCP retransmission test (simulated dropped SYN-ACK, socket API)\r\n");
    if (!cst_driver_ready) {
        cst_puts("    FAIL: persistent Virtio-net driver is not ready\r\n");
        return;
    }
    cst_net_service_init();
    cst_net_tcp_listen(CST_NET_TCP_RETRANSMIT_PORT);
    cst_net_tcp_debug_drop_count = 1U; /* drop exactly the first SYN-ACK */

    cst_puts("    Assigned static IP: ");
    cst_net_put_ip(cst_net_local_ip);
    cst_puts("\r\n");
    cst_puts("    TCP_SPEC: target=");
    cst_net_put_ip(cst_net_local_ip);
    cst_puts(" port=");
    cst_putu64(CST_NET_TCP_RETRANSMIT_PORT);
    cst_puts("\r\n");

    while (remaining > 0U) {
        if (cst_net_service_poll_once() < 0) {
            break;
        }
        if (sock < 0) {
            sock = cst_net_tcp_accept();
        }
        if (sock >= 0 && cst_net_tcp_is_established(sock)) {
            unsigned int n = cst_net_tcp_recv(sock, buf, sizeof(buf));

            if (n != 0U) {
                cst_net_tcp_send(sock, buf, n);
                echo_bytes += n;
            }
        } else if (sock >= 0 && cst_net_tcp_is_closed(sock)) {
            closes_seen++;
            sock = -1;
        }
        if (echo_bytes >= expect_bytes && closes_seen >= 1U) {
            break;
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
        remaining--;
    }

    cst_puts("    TCP bytes echoed: ");
    cst_putu64(echo_bytes);
    cst_puts("\r\n");
    cst_puts("    TCP connections closed cleanly: ");
    cst_putu64(closes_seen);
    cst_puts("\r\n");
    cst_puts("    Connections given up on (should be 0): ");
    cst_putu64(cst_net_tcp_resets_seen - resends_before);
    cst_puts("\r\n");
    if (echo_bytes >= expect_bytes && closes_seen >= 1U &&
        cst_net_tcp_resets_seen == resends_before) {
        cst_puts("    PASS: dropped SYN-ACK was recovered by our own retransmit\r\n");
    } else {
        cst_puts("    FAIL: retransmission did not recover the connection\r\n");
    }
}

/*
 * Phase 46: concurrent multi-connection test. Unlike every phase above
 * (each of which only ever tracks one connection at a time), this
 * listens on one port and services however many simultaneous
 * connections frame_injector.py's TCP_SPEC "conns=" client opens at
 * once (see its multi-threaded handling), proving cst_net_tcp_tcbs[]
 * keeps each connection's sequence numbers, receive buffer, and
 * handshake/close state fully independent -- nothing this phase does
 * assumes there is ever only one connection, unlike Phase 43/44/45's
 * single-socket bookkeeping above.
 */
#define CST_NET_TCP_MULTI_EXPECT_CONNS 3U

void cst_report_tcp_multi_conn_test(void)
{
    unsigned int remaining = CST_IRQ_WAIT_LOOPS * 20U;
    unsigned int closes_seen = 0U;
    unsigned int established_seen = 0U;
    int socks[CST_NET_TCP_MAX_CONN];
    int socks_open[CST_NET_TCP_MAX_CONN];
    unsigned int i;
    unsigned char buf[256];

    cst_puts("  Phase 46: TCP concurrent multi-connection test (socket API)\r\n");
    if (!cst_driver_ready) {
        cst_puts("    FAIL: persistent Virtio-net driver is not ready\r\n");
        return;
    }
    for (i = 0U; i < CST_NET_TCP_MAX_CONN; i++) {
        socks[i] = -1;
        socks_open[i] = 0;
    }
    cst_net_service_init();
    cst_net_tcp_listen(CST_NET_TCP_MULTI_PORT);

    cst_puts("    Assigned static IP: ");
    cst_net_put_ip(cst_net_local_ip);
    cst_puts("\r\n");
    cst_puts("    TCP_SPEC: target=");
    cst_net_put_ip(cst_net_local_ip);
    cst_puts(" port=");
    cst_putu64(CST_NET_TCP_MULTI_PORT);
    cst_puts(" conns=");
    cst_putu64(CST_NET_TCP_MULTI_EXPECT_CONNS);
    cst_puts("\r\n");

    while (remaining > 0U) {
        int accepted;

        if (cst_net_service_poll_once() < 0) {
            break;
        }
        accepted = cst_net_tcp_accept();
        if (accepted >= 0) {
            for (i = 0U; i < CST_NET_TCP_MAX_CONN; i++) {
                if (!socks_open[i]) {
                    socks[i] = accepted;
                    socks_open[i] = 1;
                    established_seen++;
                    break;
                }
            }
        }
        for (i = 0U; i < CST_NET_TCP_MAX_CONN; i++) {
            unsigned int n;

            if (!socks_open[i]) {
                continue;
            }
            if (cst_net_tcp_is_closed(socks[i])) {
                closes_seen++;
                socks_open[i] = 0;
                continue;
            }
            n = cst_net_tcp_recv(socks[i], buf, sizeof(buf));
            if (n != 0U) {
                cst_net_tcp_send(socks[i], buf, n);
            }
        }
        if (established_seen >= CST_NET_TCP_MULTI_EXPECT_CONNS &&
            closes_seen >= CST_NET_TCP_MULTI_EXPECT_CONNS) {
            break;
        }
        tk_dly_tsk((RELTIM)CST_IRQ_WAIT_DELAY_MS);
        remaining--;
    }

    cst_puts("    Concurrent connections accepted: ");
    cst_putu64(established_seen);
    cst_puts("\r\n");
    cst_puts("    Connections closed cleanly: ");
    cst_putu64(closes_seen);
    cst_puts("\r\n");
    if (established_seen >= CST_NET_TCP_MULTI_EXPECT_CONNS &&
        closes_seen >= CST_NET_TCP_MULTI_EXPECT_CONNS) {
        cst_puts("    PASS: multiple simultaneous TCP connections handled independently\r\n");
    } else {
        cst_puts("    FAIL: concurrent multi-connection handling incomplete\r\n");
    }
}
