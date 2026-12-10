/*
 * acrn_video_test.c - eT-Kernel side shared-framebuffer producer
 *
 * This module does not access the Intel GPU.  It writes two XRGB8888
 * framebuffers in an ACRN shared-memory region.  A Service VM DRM/KMS
 * consumer maps the same region and scans out the buffer selected by
 * front_index.  Keeping the producer free of virtio, RPC, and per-frame
 * VM exits makes it suitable for measuring the RT impact of display output.
 *
 * ACRN exposes the shared region as ivshmem PCI BAR2.  The BAR is discovered
 * at run time, because its guest-physical address is selected by acrn-dm's PCI
 * allocator and must not be hard-coded in the eT-Kernel build.
 */

#include <stddef.h>
#include <stdint.h>

#define ACRN_VIDEO_MAGIC             UINT32_C(0x56435241) /* "ARCV" */
#define ACRN_VIDEO_PROTOCOL_VERSION  UINT32_C(1)
#define ACRN_VIDEO_WIDTH             UINT32_C(1920)
#define ACRN_VIDEO_HEIGHT            UINT32_C(1080)
#define ACRN_VIDEO_BYTES_PER_PIXEL   UINT32_C(4)
#define ACRN_VIDEO_STRIDE_BYTES      (ACRN_VIDEO_WIDTH * ACRN_VIDEO_BYTES_PER_PIXEL)
#define ACRN_VIDEO_FRAME_BYTES       (ACRN_VIDEO_STRIDE_BYTES * ACRN_VIDEO_HEIGHT)
#define ACRN_VIDEO_CONTROL_BYTES     UINT32_C(4096)
#define ACRN_VIDEO_BUFFER_COUNT      UINT32_C(2)
#define ACRN_VIDEO_SHARED_BYTES      UINT32_C(0x01000000)
#define ACRN_VIDEO_REQUIRED_BYTES    \
    (ACRN_VIDEO_CONTROL_BYTES + (ACRN_VIDEO_BUFFER_COUNT * ACRN_VIDEO_FRAME_BYTES))
#define ACRN_VIDEO_PCI_CONFIG_ADDR   UINT16_C(0x0cf8)
#define ACRN_VIDEO_PCI_CONFIG_DATA   UINT16_C(0x0cfc)
#define ACRN_VIDEO_PCI_VENDOR_DEVICE UINT32_C(0x11101af4)
#define ACRN_VIDEO_PCI_BAR2          UINT8_C(0x18)
#define ACRN_VIDEO_PCI_BAR3          UINT8_C(0x1c)

#if ACRN_VIDEO_REQUIRED_BYTES > ACRN_VIDEO_SHARED_BYTES
#error "ACRN_VIDEO_SHARED_BYTES is too small for the control page and two framebuffers"
#endif

enum acrn_video_status {
    ACRN_VIDEO_OK = 0,
    ACRN_VIDEO_EINVAL = -1,
    ACRN_VIDEO_ESTATE = -2,
    ACRN_VIDEO_ENODEV = -3,
};

/*
 * The first page is cache-line friendly shared state.  Only the UserVM
 * writes producer_sequence and front_index; the ServiceVM only reads them.
 */
struct acrn_video_control {
    uint32_t magic;
    uint32_t protocol_version;
    uint32_t width;
    uint32_t height;
    uint32_t stride_bytes;
    uint32_t pixel_format;
    uint32_t buffer_count;
    uint32_t reserved0;
    volatile uint32_t producer_sequence;
    volatile uint32_t front_index;
    volatile uint32_t dropped_frames;
    uint32_t reserved1;
};

struct acrn_video_surface {
    volatile uint32_t *pixels;
    uint32_t width;
    uint32_t height;
    uint32_t stride_pixels;
};

struct acrn_video {
    volatile struct acrn_video_control *control;
    struct acrn_video_surface buffers[ACRN_VIDEO_BUFFER_COUNT];
    uintptr_t shared_phys;
    uint32_t draw_index;
    uint32_t initialized;
};

static void acrn_video_release_fence(void)
{
    __asm__ __volatile__("" : : : "memory");
}

static inline void acrn_video_outl(uint16_t port, uint32_t value)
{
    __asm__ __volatile__("outl %0, %1" : : "a"(value), "Nd"(port));
}

static inline uint32_t acrn_video_inl(uint16_t port)
{
    uint32_t value;

    __asm__ __volatile__("inl %1, %0" : "=a"(value) : "Nd"(port));
    return value;
}

static uint32_t acrn_video_pci_read32(uint8_t slot, uint8_t offset)
{
    uint32_t address = UINT32_C(0x80000000) |
        ((uint32_t)slot << 11) | ((uint32_t)offset & UINT32_C(0xfc));

    acrn_video_outl(ACRN_VIDEO_PCI_CONFIG_ADDR, address);
    return acrn_video_inl(ACRN_VIDEO_PCI_CONFIG_DATA);
}

static uintptr_t acrn_video_find_shared_phys(void)
{
    uint8_t slot;

    for (slot = 0; slot < 32U; ++slot) {
        uint32_t vendor_device = acrn_video_pci_read32(slot, 0);
        uint32_t bar2;
        uint32_t bar3;

        if (vendor_device != ACRN_VIDEO_PCI_VENDOR_DEVICE) {
            continue;
        }

        bar2 = acrn_video_pci_read32(slot, ACRN_VIDEO_PCI_BAR2);
        bar3 = acrn_video_pci_read32(slot, ACRN_VIDEO_PCI_BAR3);

        if ((bar2 & UINT32_C(0x1)) != 0U || bar3 != 0U) {
            return (uintptr_t)0;
        }

        return (uintptr_t)(bar2 & UINT32_C(0xfffffff0));
    }

    return (uintptr_t)0;
}

static volatile uint8_t *acrn_video_shared_base(const struct acrn_video *video)
{
    return (volatile uint8_t *)video->shared_phys;
}

static volatile uint32_t *acrn_video_buffer(const struct acrn_video *video,
                                             uint32_t index)
{
    volatile uint8_t *base = acrn_video_shared_base(video);

    return (volatile uint32_t *)(base + ACRN_VIDEO_CONTROL_BYTES +
        ((size_t)index * ACRN_VIDEO_FRAME_BYTES));
}

int acrn_video_init(struct acrn_video *video)
{
    uint32_t index;

    if (video == NULL) {
        return ACRN_VIDEO_EINVAL;
    }

    video->shared_phys = acrn_video_find_shared_phys();
    if (video->shared_phys == (uintptr_t)0) {
        return ACRN_VIDEO_ENODEV;
    }

    video->control =
        (volatile struct acrn_video_control *)acrn_video_shared_base(video);
    video->control->magic = ACRN_VIDEO_MAGIC;
    video->control->protocol_version = ACRN_VIDEO_PROTOCOL_VERSION;
    video->control->width = ACRN_VIDEO_WIDTH;
    video->control->height = ACRN_VIDEO_HEIGHT;
    video->control->stride_bytes = ACRN_VIDEO_STRIDE_BYTES;
    video->control->pixel_format = UINT32_C(0x34325258); /* DRM_FORMAT_XRGB8888 */
    video->control->buffer_count = ACRN_VIDEO_BUFFER_COUNT;
    video->control->producer_sequence = 0;
    video->control->front_index = 0;
    video->control->dropped_frames = 0;

    for (index = 0; index < ACRN_VIDEO_BUFFER_COUNT; ++index) {
        video->buffers[index].pixels = acrn_video_buffer(video, index);
        video->buffers[index].width = ACRN_VIDEO_WIDTH;
        video->buffers[index].height = ACRN_VIDEO_HEIGHT;
        video->buffers[index].stride_pixels =
            ACRN_VIDEO_STRIDE_BYTES / ACRN_VIDEO_BYTES_PER_PIXEL;
    }

    video->draw_index = 1;
    video->initialized = 1;
    return ACRN_VIDEO_OK;
}

const struct acrn_video_surface *acrn_video_begin_frame(struct acrn_video *video)
{
    if (video == NULL || video->initialized == 0) {
        return NULL;
    }

    return &video->buffers[video->draw_index];
}

void acrn_video_clear(const struct acrn_video_surface *surface, uint32_t xrgb8888)
{
    uint32_t x;
    uint32_t y;

    if (surface == NULL) {
        return;
    }

    for (y = 0; y < surface->height; ++y) {
        volatile uint32_t *row = surface->pixels + ((size_t)y * surface->stride_pixels);

        for (x = 0; x < surface->width; ++x) {
            row[x] = xrgb8888;
        }
    }
}

void acrn_video_fill_rect(const struct acrn_video_surface *surface,
                          uint32_t x, uint32_t y, uint32_t width,
                          uint32_t height, uint32_t xrgb8888)
{
    uint32_t row_index;
    uint32_t end_x;
    uint32_t end_y;

    if (surface == NULL || x >= surface->width || y >= surface->height) {
        return;
    }

    end_x = width > (surface->width - x) ? surface->width : x + width;
    end_y = height > (surface->height - y) ? surface->height : y + height;

    for (row_index = y; row_index < end_y; ++row_index) {
        volatile uint32_t *row =
            surface->pixels + ((size_t)row_index * surface->stride_pixels);
        uint32_t column;

        for (column = x; column < end_x; ++column) {
            row[column] = xrgb8888;
        }
    }
}

int acrn_video_present(struct acrn_video *video)
{
    uint32_t shown_index;

    if (video == NULL || video->initialized == 0) {
        return ACRN_VIDEO_ESTATE;
    }

    shown_index = video->draw_index;

    /*
     * Publish pixels before the buffer index.  The ServiceVM must acquire-read
     * producer_sequence, then scan out front_index without copying the frame.
     */
    acrn_video_release_fence();
    video->control->front_index = shown_index;
    video->control->producer_sequence++;

    video->draw_index = shown_index ^ 1U;
    return ACRN_VIDEO_OK;
}
