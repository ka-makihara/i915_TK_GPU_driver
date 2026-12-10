/*
 * acrn_virtio_net_drv.h - shared declarations between acrn_device_test.c
 * (legacy per-phase Virtio-net queue tests, Phase 1-24) and
 * acrn_virtio_net_drv.c (persistent Virtio-net driver + generalized
 * network service layer used by Phase 25 onward).
 *
 * The persistent driver and network layer reuse the same Virtio queue
 * memory, ring-position bookkeeping, and low-level port-I/O/PCI helpers
 * that the legacy per-phase tests already define in acrn_device_test.c;
 * rather than duplicating those buffers, this header just exposes them
 * (with external linkage) to acrn_virtio_net_drv.c.
 */

#ifndef ACRN_VIRTIO_NET_DRV_H
#define ACRN_VIRTIO_NET_DRV_H

/* ------------------------------------------------------------------ */
/* Constants shared with the legacy Virtio-net queue tests               */
/* ------------------------------------------------------------------ */

#define CST_VIRTIO_VENDOR_ID    0x1AF4U
#define CST_VIRTIO_NET_LEGACY   0x1000U

#define CST_VIRTIO_QUEUE_NOTIFY 0x10U
#define CST_VIRTIO_QUEUE_SIZE   0x0CU
#define CST_VIRTIO_QUEUE_SELECT 0x0EU
#define CST_VIRTIO_DEVICE_STATUS 0x12U

#define CST_VIRTIO_STATUS_DRIVER_OK   0x04U

#define CST_VIRTIO_NET_RX_QUEUE 0U
#define CST_VIRTIO_NET_TX_QUEUE 1U
#define CST_VIRTIO_QUEUE_ALIGN  4096U
#define CST_VIRTIO_QUEUE_MAX    1024U
#define CST_VIRTIO_QUEUE_BYTES  32768U
#define CST_VIRTIO_NET_HDR_LEN  10U
#define CST_ETH_FRAME_MIN       60U
#define CST_ETH_FRAME_MAX       1514U

#define CST_RX_BUFFER_COUNT     8U
#define CST_RX_BUFFER_BYTES     2048U

#define CST_IRQ_WAIT_LOOPS      1000U
#define CST_IRQ_WAIT_DELAY_MS   1U

#define CST_VRING_DESC_F_NEXT   1U

#define CST_DRIVER_RX_QUEUE_DEPTH    CST_RX_BUFFER_COUNT

/* ------------------------------------------------------------------ */
/* Virtio ring layout (must match acrn_device_test.c exactly)            */
/* ------------------------------------------------------------------ */

struct cst_vring_desc {
    unsigned int addr_lo;
    unsigned int addr_hi;
    unsigned int len;
    unsigned short flags;
    unsigned short next;
} __attribute__((packed));

struct cst_vring_avail {
    unsigned short flags;
    unsigned short idx;
    unsigned short ring[CST_VIRTIO_QUEUE_MAX];
} __attribute__((packed));

struct cst_vring_used_elem {
    unsigned int id;
    unsigned int len;
} __attribute__((packed));

struct cst_vring_used {
    unsigned short flags;
    unsigned short idx;
    struct cst_vring_used_elem ring[CST_VIRTIO_QUEUE_MAX];
} __attribute__((packed));

/* Port I/O helpers: acrn_device_test.c already defines these (static
 * inline) above its #include of this header, so they are not
 * redeclared here (doing so would redefine them in that translation
 * unit). acrn_virtio_net_drv.c defines its own copies instead, since
 * static inline functions have internal linkage and cannot be shared
 * across translation units via this header without turning them into
 * ordinary external functions. */

/* ------------------------------------------------------------------ */
/* Shared state, defined in acrn_device_test.c                          */
/* ------------------------------------------------------------------ */

extern unsigned char cst_vq_rx[CST_VIRTIO_QUEUE_BYTES];
extern unsigned char cst_vq_tx[CST_VIRTIO_QUEUE_BYTES];
extern unsigned char cst_tx_sg_hdr[CST_VIRTIO_NET_HDR_LEN];
extern unsigned char cst_tx_sg_eth_hdr[14];
extern unsigned char cst_tx_sg_payload[CST_ETH_FRAME_MIN - 14U];
extern unsigned char cst_driver_rx_queue[CST_DRIVER_RX_QUEUE_DEPTH]
    [CST_RX_BUFFER_BYTES];
extern unsigned int cst_driver_rx_queue_len[CST_DRIVER_RX_QUEUE_DEPTH];
extern unsigned char cst_rx_packets[CST_RX_BUFFER_COUNT][CST_RX_BUFFER_BYTES];

extern unsigned short cst_driver_io_base;
extern unsigned short cst_driver_rx_queue_size;
extern unsigned short cst_driver_tx_queue_size;
extern volatile struct cst_vring_used *cst_driver_rx_used;
extern volatile struct cst_vring_used *cst_driver_tx_used;
extern unsigned short cst_driver_rx_used_seen;
extern unsigned short cst_driver_rx_avail_idx;
extern unsigned short cst_driver_tx_used_seen;
extern int cst_driver_tx_in_flight;
extern unsigned int cst_driver_rx_queue_head;
extern unsigned int cst_driver_rx_queue_tail;
extern unsigned int cst_driver_rx_queue_count;
extern int cst_driver_ready;

/* ------------------------------------------------------------------ */
/* Low-level helpers, defined in acrn_device_test.c                     */
/* ------------------------------------------------------------------ */

extern void cst_puts(const char *s);
extern void cst_putu64(unsigned long long v);
extern unsigned int cst_pci_read32(unsigned int bus, unsigned int device,
                                   unsigned int function,
                                   unsigned int offset);
extern int cst_wait_virtio_status(unsigned short io_base,
                                  unsigned char expect_status);
extern int cst_start_virtio_legacy_driver(unsigned short io_base,
                                          unsigned int *selected_features);
extern int cst_setup_virtqueue(unsigned short io_base,
                               unsigned short queue_select,
                               unsigned char *queue_mem,
                               const char *label);
extern unsigned short cst_prepare_rx_buffers(unsigned short io_base,
    volatile struct cst_vring_used **used_out);
extern struct cst_vring_avail *cst_vring_avail_ptr(unsigned char *queue_mem,
                                                   unsigned int queue_size);
extern struct cst_vring_used *cst_vring_used_ptr(unsigned char *queue_mem,
                                                 unsigned int queue_size);
extern void cst_read_virtio_mac(unsigned short io_base, unsigned char *mac);
extern void cst_rpc_reset_state(void);
extern void cst_put_mac_plain(const unsigned char *mac);

/* ------------------------------------------------------------------ */
/* Persistent Virtio-net driver + network service layer                 */
/* (defined in acrn_virtio_net_drv.c, called from acrn_device_test.c)   */
/* ------------------------------------------------------------------ */

void cst_start_virtio_net_driver(void);
int cst_driver_rx_poll(void);
int cst_driver_tx_send_sg(const unsigned char *frame, unsigned int frame_len);
EXPORT int acn_virtio_net_rx_dequeue(unsigned char *frame,
                                     unsigned int *frame_len);
EXPORT int acn_virtio_net_tx_send(const unsigned char *frame,
                                  unsigned int frame_len);
EXPORT int acn_virtio_net_tx_poll(void);
void cst_report_arp_icmp_responder(void);

/* Generalization Step 2: address management (external static IP config,
 * ARP cache, active resolution). Defined in acrn_virtio_net_drv.c. */
void cst_net_set_local_ip(const unsigned char ip[4]);
const unsigned char *cst_net_get_local_ip(void);
int cst_net_arp_cache_lookup(const unsigned char ip[4],
                             unsigned char mac_out[6]);
int cst_net_arp_resolve(const unsigned char target_ip[4],
                        unsigned char mac_out[6]);
void cst_report_arp_cache_resolution(void);

/* Generalization Step 3: UDP transport (send + built-in echo responder).
 * Defined in acrn_virtio_net_drv.c. */
int cst_net_udp_send(const unsigned char dst_ip[4], unsigned short dst_port,
                     unsigned short src_port,
                     const unsigned char *payload, unsigned int payload_len);
void cst_report_udp_echo_responder(void);

/* Generalization Step 4: minimal single-connection TCP echo service
 * (handshake + echo + close). Defined in acrn_virtio_net_drv.c. */
void cst_report_tcp_echo_responder(void);

/* Generalization Step 5/6: socket-style API layered on a small pool of
 * up to CST_NET_TCP_MAX_CONN simultaneous TCP connections (see the
 * cst_tcp_tcb comment in acrn_virtio_net_drv.c), each identified by the
 * small integer "socket" handle cst_net_tcp_accept() hands out, for a
 * future FTP/SSH server to use instead of poking the state machine
 * directly. Defined in acrn_virtio_net_drv.c. */
int cst_net_tcp_listen(unsigned short port);
void cst_net_tcp_unlisten(unsigned short port);
int cst_net_tcp_accept(void);
int cst_net_tcp_is_established(int sock);
int cst_net_tcp_is_closed(int sock);
unsigned int cst_net_tcp_recv(int sock, unsigned char *buf,
                              unsigned int maxlen);
int cst_net_tcp_send(int sock, const unsigned char *data, unsigned int len);
int cst_net_tcp_close(int sock);

/* Phase 44: exercises cst_net_tcp_close() (active close), unlike Phase
 * 43's passive-close-only path above. Defined in acrn_virtio_net_drv.c. */
void cst_report_tcp_active_close(void);

/* Generalization Step 6: automatic retransmission of unacknowledged TCP
 * segments (Phase 45) and multiple simultaneous connections (Phase 46).
 * Defined in acrn_virtio_net_drv.c. */
void cst_report_tcp_retransmit_test(void);
void cst_report_tcp_multi_conn_test(void);

#endif /* ACRN_VIRTIO_NET_DRV_H */
