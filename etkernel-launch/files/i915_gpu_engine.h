#ifndef I915_GPU_ENGINE_H
#define I915_GPU_ENGINE_H

#include <stdint.h>
#include "i915_amp_pde_config.h"

#define I915_GPU_ENGINE_DIAG_REG_COUNT 12U
#define I915_GPU_ENGINE_ERR_PARAM (-1)
#define I915_GPU_ENGINE_ERR_STATE (-2)
#define I915_GPU_ENGINE_ERR_DEVICE (-3)
#define I915_GPU_ENGINE_ERR_MMIO (-4)
#define I915_GPU_ENGINE_ERR_TIMEOUT (-5)
#define I915_GPU_ENGINE_ERR_BUSY (-6)
#define I915_GPU_ENGINE_ERR_OS (-7)
#define I915_GPU_ENGINE_MEMORY_BLOCKS 6U
#define I915_GPU_ENGINE_GGTT_SAVED_PAGES I915_GPU_DMA_PAGES
#define I915_GPU_ENGINE_GGTT_JOURNAL_MAX_PAGES I915_GPU_ENGINE_GGTT_SAVED_PAGES

/* Explicit destructive startup step for ADL-N BCS0 only. Display must not
 * have started, no journal/candidate/retained requests, GuC reset/DMA stopped,
 * BCS idle and unconfigured. Requests ready-for-reset, resets BLT twice,
 * cancels request and verifies unconfigured state, releasing GT forcewake.
 * Failure after reset request retains a lifecycle recovery latch: stop tests
 * and recover via ServiceVM GPU reset, not driver reinit/retry. Does not retire
 * GGTT or establish full GT init/ownership; never enables command execution. */
int i915_gpu_engine_startup_reset_bcs(void);

/* Installs the permanent display-driver init/shutdown guard. Diagnostics and
 * journal entry points also attach before creating protected state. Refuses
 * replacement of another owner. Guards retained forcewake/stop/TLB requests,
 * journal and staged reservation; it does not establish memory ownership.
 * Callback-only mapping/MOCS transaction/validation objects are NOT tracked: their
 * caller must enforce the existing lifetime contracts until hardware wiring.
 * A retained OS DMA mapping blocks driver init/shutdown until guest
 * termination. This cannot prevent external PCI reset, VM termination or
 * host handoff. */
int i915_gpu_engine_attach_lifecycle(void);

/* Original raw PTEs for the configured DMA range, including flags and invalid entries.
 * This is a restore image, not a reservation or permission to write it back
 * to hardware. */
struct i915_gpu_engine_ggtt_image {
    uint32_t aperture_offset;
    uint32_t page_count;
    uint64_t ptes[I915_GPU_ENGINE_GGTT_SAVED_PAGES];
};

enum i915_gpu_engine_transaction_state {
    I915_GPU_ENGINE_TX_EMPTY,
    I915_GPU_ENGINE_TX_PREPARED,
    I915_GPU_ENGINE_TX_ACTIVE,
    I915_GPU_ENGINE_TX_RECOVERY,
    I915_GPU_ENGINE_TX_RESTORED
};

/* No hardware backend is provided. Callbacks currently serve mock tests.
 * Before a future hardware integration, the caller must establish ownership,
 * hold exclusive access for each entire operation and keep the same device
 * lifetime. quiescent must confirm no engine/firmware can use these mappings;
 * sync must drain PTE writes and confirm the appropriate TLB synchronization.
 * Callbacks return 0 or an explicit negative error. write errors may have
 * modified the entry: an attempted entry is retained for recovery.
 * A partially written raw PTE that matches neither image is not overwritten. */
struct i915_gpu_engine_transaction_io {
    void *context;
    int (*quiescent)(void *context);
    int (*read)(void *context, uint32_t aperture, uint32_t page, uint64_t *pte);
    int (*write)(void *context, uint32_t aperture, uint32_t page, uint64_t pte);
    int (*sync)(void *context);
    void (*log)(void *context, const char *message);
};

/* Zero-initialize before first use. Do not edit fields or discard an ACTIVE
 * or RECOVERY transaction. Only RESTORED proves the original image was
 * synchronized and read back. Failed apply does not automatically restore. */
struct i915_gpu_engine_transaction {
    enum i915_gpu_engine_transaction_state state;
    uint32_t attempted_pages;
    struct i915_gpu_engine_transaction_io io;
    struct i915_gpu_engine_ggtt_image original;
    struct i915_gpu_engine_ggtt_image target;
};

int i915_gpu_engine_transaction_prepare(
    struct i915_gpu_engine_transaction *transaction,
    const struct i915_gpu_engine_transaction_io *io,
    const struct i915_gpu_engine_ggtt_image *original,
    const struct i915_gpu_engine_ggtt_image *target);
int i915_gpu_engine_transaction_apply(struct i915_gpu_engine_transaction *transaction);
int i915_gpu_engine_transaction_restore(struct i915_gpu_engine_transaction *transaction);

#define I915_GPU_ENGINE_MEMORY_TEST_WORDS 16384U

/* Mock backend only at present. ready must confirm an ACTIVE mapping
 * transaction, exclusive ownership, stopped GPU users and unchanged mappings
 * in the same device lifetime, for the entire operation. sync drains stores
 * and ensures CPU read visibility. RAM backup must not alias tested memory.
 * Keep backend/context alive and fields immutable until restoration succeeds. */
struct i915_gpu_engine_memory_test_io {
    void *context;
    int (*ready)(void *context);
    int (*read)(void *context, uint32_t offset, uint32_t *value);
    int (*write)(void *context, uint32_t offset, uint32_t value);
    int (*sync)(void *context);
    void (*log)(void *context, const char *message);
};

/* Zero-initialize, preferably in static storage (contains a 64 KiB backup).
 * recovery_required prohibits reuse/unmapping until explicit restore succeeds.
 * A successful restore does not turn a failed test into a successful test.
 * On I/O errors failure_offset/expected/observed are not comparison evidence;
 * mismatch is set only for an actual completed read comparison. */
struct i915_gpu_engine_memory_test {
    struct i915_gpu_engine_memory_test_io io;
    uint32_t offset;
    uint32_t words;
    uint32_t backup[I915_GPU_ENGINE_MEMORY_TEST_WORDS];
    uint32_t completed_passes;
    uint32_t failure_offset;
    uint32_t expected;
    uint32_t observed;
    int mismatch;
    int recovery_required;
    int test_error;
    int restore_error;
};

/* Tests a caller-selected block, <=64 KiB, with four full write/read passes
 * (zero, all ones, offset-derived pattern and complement), then restores and
 * verifies original contents. Do not test guards or context/ring in use.
 * Returns the test error first, otherwise the restoration error, otherwise 0.
 * If restoration fails, retain this object and call memory_test_restore().
 * No hardware adapter, allocation, GPU command, or performance claim. */
int i915_gpu_engine_memory_test_run(
    struct i915_gpu_engine_memory_test *test,
    const struct i915_gpu_engine_memory_test_io *io,
    uint32_t aperture_offset, uint32_t bytes);
int i915_gpu_engine_memory_test_restore(struct i915_gpu_engine_memory_test *test);

enum i915_gpu_engine_validation_state {
    I915_GPU_ENGINE_VALIDATION_EMPTY,
    I915_GPU_ENGINE_VALIDATION_RECOVERY,
    I915_GPU_ENGINE_VALIDATION_DONE
};

/* Zero-initialize in static RAM. Preserve the object and both backend contexts
 * while RECOVERY. DONE means cleanup completed, NOT necessarily test success:
 * primary_error preserves the first apply/test error; cleanup_error records
 * the latest recovery attempt. No GPU backend or ownership claim is provided.
 * Hold exclusive access throughout run/recover, and satisfy both I/O contracts.
 * Do not copy/move this object after run: its checked memory I/O points to it.
 * Calling raw transaction_restore while memory.recovery_required is forbidden. */
struct i915_gpu_engine_validation {
    enum i915_gpu_engine_validation_state state;
    struct i915_gpu_engine_transaction mapping;
    struct i915_gpu_engine_memory_test memory;
    struct i915_gpu_engine_memory_test_io memory_backend;
    int primary_error;
    int cleanup_error;
};

/* Applies a prepared image, tests one caller-selected unused block of at most
 * 64 KiB within valid target pages, restores contents, then restores PTEs.
 * The caller must choose a dedicated block, not live context/ring/scanout.
 * On failure, cleanup runs only while its readiness checks succeed.
 * Memory restoration failure retains the target mappings for later recovery.
 * At each memory readiness boundary, checks backend ownership/readiness,
 * mapping quiescence and every raw target PTE before memory access. This is
 * not a lock: caller exclusion must prevent changes during each operation.
 * Return primary_error first, otherwise cleanup_error; inspect both fields. */
int i915_gpu_engine_validation_run(
    struct i915_gpu_engine_validation *validation,
    const struct i915_gpu_engine_transaction_io *mapping_io,
    const struct i915_gpu_engine_memory_test_io *memory_io,
    const struct i915_gpu_engine_ggtt_image *original,
    const struct i915_gpu_engine_ggtt_image *target,
    uint32_t aperture_offset, uint32_t bytes);

/* Returns cleanup status only. Does not clear a prior primary_error or rerun
 * patterns. Restores memory before PTEs; retains all state if either fails. */
int i915_gpu_engine_validation_recover(struct i915_gpu_engine_validation *validation);

/* One read-only journal per GPU owner. Capture refuses an existing journal;
 * verification/export retain it on error. Export leaves output unchanged on
 * error. Discard requires the hardware entries still match the saved image.
 * No backing-memory writes, PTE writes, reset or ownership claim.
 * These APIs require the same uninterrupted display-driver/device lifetime;
 * do not shutdown/reinitialize or hand the GPU back while a journal exists. */
int i915_gpu_engine_ggtt_capture(uint32_t aperture_offset, uint32_t bytes);
int i915_gpu_engine_ggtt_verify(void);
int i915_gpu_engine_ggtt_export(struct i915_gpu_engine_ggtt_image *image);
int i915_gpu_engine_ggtt_discard(void);
int i915_gpu_engine_diagnose_journal(void);

/* Candidate GPU DMA range at 1 GiB GPA (outside T-Kernel managed RAM). */
#define I915_GPU_ENGINE_ACRN_DMA_BASE 0x40000000ULL
#define I915_GPU_ENGINE_ACRN_DMA_BYTES I915_GPU_DMA_BYTES
#define I915_GPU_ENGINE_ACRN_DMA_END \
    (I915_GPU_ENGINE_ACRN_DMA_BASE + I915_GPU_ENGINE_ACRN_DMA_BYTES)

struct i915_gpu_engine_memory_block {
    uint32_t offset;
    uint32_t bytes;
};

struct i915_gpu_engine_memory_plan {
    uint64_t stolen_phys;
    uint32_t aperture_offset;
    uint32_t reserved_bytes;
    struct i915_gpu_engine_memory_block blocks[I915_GPU_ENGINE_MEMORY_BLOCKS];
};

#define I915_GPU_ENGINE_INIT_SETTINGS 7U
#define I915_GPU_ENGINE_INIT_NEEDS_MEMORY 1U
#define I915_GPU_ENGINE_INIT_NEEDS_GT_WORKAROUNDS 2U
#define I915_GPU_ENGINE_INIT_NEEDS_MOCS_TABLES 4U
#define I915_GPU_ENGINE_INIT_NEEDS_CONTEXT 8U
#define I915_GPU_ENGINE_INIT_NEEDS_ERROR_HANDLING 16U

enum i915_gpu_engine_setting_kind {
    I915_GPU_ENGINE_SETTING_VALUE,
    I915_GPU_ENGINE_SETTING_MASKED,
    I915_GPU_ENGINE_SETTING_RMW
};
#define I915_GPU_ENGINE_MOCS_ENTRIES 64U
#define I915_GPU_ENGINE_L3_DWORDS 32U
struct i915_gpu_engine_mocs_image {
    uint32_t global[I915_GPU_ENGINE_MOCS_ENTRIES];
    uint32_t l3[I915_GPU_ENGINE_L3_DWORDS];
    uint32_t uncached_index;
    uint32_t unused_index;
};
/* ADL-N only, RAM output, unchanged on error. Unspecified indices use index 2;
 * reserved entries are programmed in the image but must never be selected.
 * GPU table application/verification and forcewake are NOT implemented. */
int i915_gpu_engine_build_mocs(uint32_t vendor, uint32_t device,
    struct i915_gpu_engine_mocs_image *image);

#define I915_GPU_ENGINE_MOCS_REGISTERS \
    (I915_GPU_ENGINE_MOCS_ENTRIES + I915_GPU_ENGINE_L3_DWORDS)
/* Mock-only backend. ready must confirm the same device lifetime, exclusive
 * GT-wide ownership, all GPU clients quiescent and GT/render forcewake held
 * throughout each operation. This includes display/firmware cache users, not
 * just BCS. sync drains writes before readback; callbacks return 0 or negative
 * errors. A failed write may have changed a register. No hardware adapter.
 * Keep context/callbacks alive and enforce exclusion externally. */
struct i915_gpu_engine_mocs_io {
    void *context;
    int (*ready)(void *context, uint64_t generation);
    int (*read)(void *context, uint32_t offset, uint32_t *value);
    int (*write)(void *context, uint32_t offset, uint32_t value);
    int (*sync)(void *context);
    void (*log)(void *context, const char *message);
};
/* Zero-initialize before use. Never edit/copy/discard retained state.
 * PREPARED holds a snapshot; ACTIVE/RECOVERY may have modified shared tables.
 * Only RESTORED confirms original values synchronized and read back.
 * Not registered with the display lifecycle guard; caller protects lifetime.
 * This object grants neither memory ownership nor execution permission. */
struct i915_gpu_engine_mocs_transaction {
    enum i915_gpu_engine_transaction_state state;
    uint64_t generation;
    uint32_t attempted_registers;
    struct i915_gpu_engine_mocs_io io;
    uint32_t original[I915_GPU_ENGINE_MOCS_REGISTERS];
    uint32_t target[I915_GPU_ENGINE_MOCS_REGISTERS];
};
/* Builds the canonical ADL-N target and captures/compares all 96 original
 * values twice through the mock backend. Output unchanged on failure.
 * Rejects any retained transaction. generation is a caller-provided label. */
int i915_gpu_engine_mocs_prepare(
    struct i915_gpu_engine_mocs_transaction *transaction,
    const struct i915_gpu_engine_mocs_io *io,
    uint32_t vendor, uint32_t device, uint64_t generation);
int i915_gpu_engine_mocs_apply(
    struct i915_gpu_engine_mocs_transaction *transaction);
/* Explicit recovery only; no automatic rollback on apply failure. Drains
 * pending writes before comparisons. Refuses any value matching neither the
 * original nor an attempted target; do not bypass that refusal.
 * Restores in reverse order and verifies all 96 values. Retry after errors
 * with the same backend/lifetime. PREPARED can also be retired via restore. */
int i915_gpu_engine_mocs_restore(
    struct i915_gpu_engine_mocs_transaction *transaction);

struct i915_gpu_engine_init_setting {
    uint32_t offset;
    uint32_t mask;
    uint32_t value;
    enum i915_gpu_engine_setting_kind kind;
};
#define I915_GPU_ENGINE_CONTEXT_SLOTS 22U
#define I915_GPU_ENGINE_CONTEXT_NEEDS_PPGTT 1U
#define I915_GPU_ENGINE_CONTEXT_NEEDS_REGISTER_IMAGE 2U
#define I915_GPU_ENGINE_CONTEXT_NEEDS_INDIRECT_WA 4U
#define I915_GPU_ENGINE_CONTEXT_NEEDS_DESCRIPTOR 8U
/* dword indices are relative to the register-state page, NOT context base.
 * value_known=0 is an unresolved dependency, never a usable zero address. */
struct i915_gpu_engine_context_slot {
    uint32_t value_dword;
    uint32_t register_offset;
    uint32_t value;
    uint32_t value_known;
};
/* RAM worksheet only, NOT an LRC image or command stream. First two context
 * pages are per-context HWSP and register state; a third is reserved for Gen12
 * indirect workarounds, whose contents/length remain unresolved. The shared
 * engine HWSP is separate. The optional PPGTT planner supplies a RAM root
 * reference only; no LRI headers, descriptor or CSB setup.
 * The 22 slots describe initial Gen12 XCS restore dependencies, not every
 * hardware-saved register. No caller may upload this structure as a context. */
struct i915_gpu_engine_context_plan {
    uint32_t context_aperture;
    uint32_t context_capacity;
    uint32_t required_bytes;
    uint32_t per_context_hwsp_aperture;
    uint32_t register_state_aperture;
    uint32_t indirect_wa_aperture;
    uint32_t ring_aperture;
    uint32_t ring_bytes;
    uint32_t slot_count;
    uint32_t stop_ring_value_dword;
    uint32_t stop_ring_value;
    uint32_t bb_offset_value_dword;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    struct i915_gpu_engine_context_slot slots[I915_GPU_ENGINE_CONTEXT_SLOTS];
};
#define I915_GPU_ENGINE_CSB_ENTRIES 12U
#define I915_GPU_ENGINE_CSB_BYTES (I915_GPU_ENGINE_CSB_ENTRIES * 8U)
#define I915_GPU_ENGINE_CSB_HWSP_BYTES 0xC0U
#define I915_GPU_ENGINE_CSB_STATUS_OFFSET 0x40U
#define I915_GPU_ENGINE_CSB_WRITE_OFFSET 0xBCU
#define I915_GPU_ENGINE_CSB_UNKNOWN_STATUS 0xFFFFFFFFFFFFFFFFULL
#define I915_GPU_ENGINE_CSB_WORDS (I915_GPU_ENGINE_CSB_HWSP_BYTES / 4U)
#define I915_GPU_ENGINE_CSB_NEEDS_RUNTIME_PARSER 1U
#define I915_GPU_ENGINE_CSB_NEEDS_IRQ_LIFECYCLE 2U
#define I915_GPU_ENGINE_CSB_NEEDS_HW_HANDSHAKE 4U
#define I915_GPU_ENGINE_CSB_NEEDS_PORT_ID_BINDING 8U
#define I915_GPU_ENGINE_CSB_MAX_PORTS 2U
#define I915_GPU_ENGINE_CSB_BCS_ENGINE_CLASS 3U
#define I915_GPU_ENGINE_CSB_BCS_ENGINE_INSTANCE 0U
#define I915_GPU_ENGINE_CONTEXT_ID_MAX 31U
#define I915_GPU_ENGINE_CONTEXT_ID_POOL_MASK 0x7FFFFFFFU
/* BCS0 Gen12 pre-XeHP ID allocator reference for 32-bit consumers, matching
 * the conservative 1..BITS_PER_LONG-1 software-tag range. Caller serializes
 * all pool operations; this is RAM state, not a hardware ID reservation. */
struct i915_gpu_engine_context_id_pool {
    uint64_t generation;
    uint32_t allocated_mask;
    uint32_t allocated_count;
    uint32_t descriptor_mask;
    uint32_t descriptor_apertures[I915_GPU_ENGINE_CONTEXT_ID_MAX];
    uint64_t descriptor_values[I915_GPU_ENGINE_CONTEXT_ID_MAX];
};
struct i915_gpu_engine_csb_port_state;
int i915_gpu_engine_init_context_id_pool(uint64_t generation,
    struct i915_gpu_engine_context_id_pool *pool);
int i915_gpu_engine_verify_context_id_pool(uint64_t generation,
    const struct i915_gpu_engine_context_id_pool *pool);
int i915_gpu_engine_allocate_context_id(uint64_t generation,
    struct i915_gpu_engine_context_id_pool *pool, uint32_t *context_id);
int i915_gpu_engine_release_context_id(uint64_t generation,
    struct i915_gpu_engine_context_id_pool *pool, uint32_t context_id);
/* Caller-snapshot guard: refuses release while ID appears in active/pending
 * ports. This does not prove hardware quiescence; that remains the caller's
 * responsibility before invoking this release path. */
int i915_gpu_engine_release_context_id_if_unqueued(uint64_t generation,
    struct i915_gpu_engine_context_id_pool *pool, uint32_t context_id,
    const struct i915_gpu_engine_csb_port_state *ports);
/* Returns 1 if allocated, 0 if free, or a negative I915_GPU_ENGINE_ERR_*. */
int i915_gpu_engine_context_id_is_allocated(uint64_t generation,
    const struct i915_gpu_engine_context_id_pool *pool, uint32_t context_id);
/* RAM-only Gen12 pre-XeHP CSB bootstrap. Storage is 12 x 64-bit status entries
 * at HWSP dword index 0x10, then write pointer at index 0x2f (offset 0xbc).
 * Reset cursor=11 so first hardware entry is 0. MMIO pointer register value
 * template is 0xffff0b0b but MUST NOT be written by these APIs. */
struct i915_gpu_engine_csb_state {
    uint64_t generation;
    uint32_t write_pointer;
    uint32_t head;
    uint32_t csb_size;
    uint32_t write_pointer_offset;
    uint32_t context_status_ptr_value;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    uint32_t hwsp_words[I915_GPU_ENGINE_CSB_WORDS];
};
/* RAM-only dependency worksheet, NOT an executable register-write list.
 * Includes the full RAM MOCS image; settings describe selected UC dependencies,
 * not a table-write executor. L3 requires render forcewake, others GT.
 * BLIT_CCTL is context state, not necessarily a persistent engine setting.
 * generation is a caller-supplied label, not an authenticated lifetime token.
 * missing_dependencies is always all five bits; execution_permitted stays 0.
 * No executor, context image, error reset, memory claim or hardware adapter. */
struct i915_gpu_engine_init_plan {
    uint64_t generation;
    uint32_t hwsp_aperture;
    uint32_t uncached_mocs_index;
    uint32_t setting_count;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    struct i915_gpu_engine_mocs_image mocs;
    struct i915_gpu_engine_context_plan context;
    struct i915_gpu_engine_csb_state csb;
    struct i915_gpu_engine_init_setting settings[I915_GPU_ENGINE_INIT_SETTINGS];
};
/* ADL-N 8086:46D2 only. Requires canonical memory layout, nonzero generation.
 * Context capacity must cover two LRC pages plus one indirect workaround page.
 * Uses the existing RAM layout planner (driver lock, no MMIO).
 * Output unchanged on error. Building a plan does not clear reservation bits. */
int i915_gpu_engine_plan_init(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    struct i915_gpu_engine_init_plan *plan);

#if I915_GPU_WIDE_PPGTT_TEST
#define I915_GPU_ENGINE_PPGTT_TABLES 19U
#define I915_GPU_ENGINE_PPGTT_MAPPINGS 8192U
#define I915_GPU_ENGINE_PPGTT_WINDOW_BYTES 0x02000000ULL
#else
#define I915_GPU_ENGINE_PPGTT_TABLES 7U
#define I915_GPU_ENGINE_PPGTT_MAPPINGS 2048U
#define I915_GPU_ENGINE_PPGTT_WINDOW_BYTES 0x00800000ULL
#endif
#define I915_GPU_ENGINE_PPGTT_ENTRIES 512U
#define I915_GPU_ENGINE_FRAME_WIDTH 1024U
#define I915_GPU_ENGINE_FRAME_HEIGHT 768U
#define I915_GPU_ENGINE_FRAME_BYTES \
    (I915_GPU_ENGINE_FRAME_WIDTH * I915_GPU_ENGINE_FRAME_HEIGHT * 4U)
#define I915_GPU_ENGINE_FRAME_PIXELS \
    (I915_GPU_ENGINE_FRAME_WIDTH * I915_GPU_ENGINE_FRAME_HEIGHT)
#define I915_GPU_ENGINE_FRAME_RESERVATION_BYTES 0x00800000U
#define I915_GPU_ENGINE_PPGTT_NEEDS_OWNERSHIP 1U
#define I915_GPU_ENGINE_PPGTT_NEEDS_UPLOAD_SYNC 2U
#define I915_GPU_ENGINE_PPGTT_NEEDS_PAT 4U
#define I915_GPU_ENGINE_PPGTT_NEEDS_FAULT_HANDLING 8U
struct i915_gpu_engine_ppgtt_mapping {
    uint64_t virtual_address;
    uint64_t physical_address;
};
/* RAM-only sparse worksheet: one aligned 8 MiB window, or 32 MiB with the
 * experimental wide profile, in the lower canonical 48-bit VA half. It uses
 * one PML4, one PDP, one PD and four or sixteen PT pages. Physical labels are <2^39
 * for ADL-P/N and are NOT allocations or authenticated DMA addresses.
 * table_physical order: PML4, PDP, PD, PT. No aliases between tables/mappings.
 * pat_index 0..3 is an encoding, NOT proof of configured GPU PAT semantics.
 * CPU PAT and MOCS indices are independent. All mapped pages are RW: Gen12
 * read-only fault handling is unresolved. No large pages or local-memory bit. */
struct i915_gpu_engine_ppgtt_request {
    uint64_t generation;
    uint64_t virtual_base;
    uint64_t table_physical[I915_GPU_ENGINE_PPGTT_TABLES];
    uint32_t pat_index;
    uint32_t mapping_count;
    struct i915_gpu_engine_ppgtt_mapping mappings[I915_GPU_ENGINE_PPGTT_MAPPINGS];
};
/* Prefer static RAM storage. Tables contain RAM-generated entries only.
 * Missing entries are zero/invalid, NOT Linux scratch-page mappings. This is
 * deliberately NOT a hardware-ready address space: invalid-PTE fault policy,
 * ownership, PAT programming and upload/TLB synchronization remain missing.
 * Optional context root binding is RAM-only; no descriptor or lifecycle guard.
 * Never upload or execute this image without a future validated integration. */
struct i915_gpu_engine_ppgtt_image {
    uint64_t generation;
    uint64_t virtual_base;
    uint64_t table_physical[I915_GPU_ENGINE_PPGTT_TABLES];
    uint32_t pat_index;
    uint32_t mapping_count;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    uint64_t tables[I915_GPU_ENGINE_PPGTT_TABLES][I915_GPU_ENGINE_PPGTT_ENTRIES];
};
/* ADL-N only. Validate all inputs before writing output (unchanged on error).
 * Request and output must not overlap; caller must keep inputs stable.
 * No driver/MMIO/memory allocation or backing-memory access. */
int i915_gpu_engine_build_ppgtt(uint32_t vendor, uint32_t device,
    const struct i915_gpu_engine_ppgtt_request *request,
    struct i915_gpu_engine_ppgtt_image *image);
/* Read-only full comparison against the intended request, including every
 * entry, invalid slots, labels and unchanged missing/permission flags.
 * Inputs must remain stable. Verifies RAM, not hardware or ownership. */
int i915_gpu_engine_verify_ppgtt(uint32_t vendor, uint32_t device,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *image);

#define I915_GPU_ENGINE_PPGTT32_TABLES 19U
#define I915_GPU_ENGINE_PPGTT32_MAPPINGS 8192U
#define I915_GPU_ENGINE_PPGTT32_WINDOW_BYTES 0x02000000ULL
/* Separate RAM-only 32 MiB worksheet; it does not reserve or access DMA RAM.
 * The existing 8 MiB request, runtime and hardware paths are unchanged. */
struct i915_gpu_engine_ppgtt32_request {
    uint64_t generation;
    uint64_t virtual_base;
    uint64_t table_physical[I915_GPU_ENGINE_PPGTT32_TABLES];
    uint32_t pat_index;
    uint32_t mapping_count;
    struct i915_gpu_engine_ppgtt_mapping mappings[I915_GPU_ENGINE_PPGTT32_MAPPINGS];
};
struct i915_gpu_engine_ppgtt32_image {
    uint64_t generation;
    uint64_t virtual_base;
    uint64_t table_physical[I915_GPU_ENGINE_PPGTT32_TABLES];
    uint32_t pat_index;
    uint32_t mapping_count;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    uint64_t tables[I915_GPU_ENGINE_PPGTT32_TABLES][I915_GPU_ENGINE_PPGTT_ENTRIES];
};
/* Same address, alias, ownership and output-on-error rules as the 8 MiB
 * worksheet. Caller supplies separate stable storage; prefer static objects.
 * Output is not hardware-ready and must not be uploaded or executed. */
int i915_gpu_engine_build_ppgtt32(uint32_t vendor, uint32_t device,
    const struct i915_gpu_engine_ppgtt32_request *request,
    struct i915_gpu_engine_ppgtt32_image *image);
int i915_gpu_engine_verify_ppgtt32(uint32_t vendor, uint32_t device,
    const struct i915_gpu_engine_ppgtt32_request *request,
    const struct i915_gpu_engine_ppgtt32_image *image);
/* Builds a fresh canonical init worksheet, then binds a verified RAM PML4
 * physical label to PDP0 halves; PDP3..1 are zero/ignored for four-level mode.
 * Requires matching caller generation labels and exact batch/source/dest
 * identity layout. The 1 MiB layout maps 33 pages; an 8 MiB frame layout maps
 * 1537 pages. Tables must not overlap candidate or scanouts.
 * Other internal exclusions and table ownership are NOT established.
 * All missing bits/permission flags remain unchanged. No context upload,
 * descriptor addressing-mode selection or MMIO. Output unchanged on error.
 * Caller holds inputs stable, output separate from the PPGTT image/request.
 * This uses the driver lock but does not authenticate the generation label. */
int i915_gpu_engine_plan_init_ppgtt(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *image,
    struct i915_gpu_engine_init_plan *plan);

#define I915_GPU_ENGINE_BLT_BATCH_DWORDS 16U
#define I915_GPU_ENGINE_BLT_BATCH_NEEDS_SOURCE_DATA 1U
#define I915_GPU_ENGINE_BLT_BATCH_NEEDS_OWNERSHIP 2U
#define I915_GPU_ENGINE_BLT_BATCH_NEEDS_MOCS_PAT 4U
#define I915_GPU_ENGINE_BLT_BATCH_NEEDS_SYNC 8U
#define I915_GPU_ENGINE_BLT_BATCH_NEEDS_COMPLETION 16U
/* RAM-only Gen12 XY_SRC_COPY_BLT packet for one linear 1024x768x32bpp copy.
 * It contains no source pixels or ring submission. Source initialization,
 * memory ownership, MOCS/PAT, CPU/GPU synchronization and completion/recovery
 * remain missing. execution_permitted is always zero. */
struct i915_gpu_engine_blt_batch_image {
    uint64_t generation;
    uint64_t batch_virtual_address;
    uint64_t source_virtual_address;
    uint64_t destination_virtual_address;
    uint32_t frame_bytes;
    uint32_t dword_count;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    uint32_t dwords[I915_GPU_ENGINE_BLT_BATCH_DWORDS];
};
/* Builds a strict linear-surface full-frame XY_SRC_COPY_BLT command into
 * caller RAM after validating the complete 8 MiB memory/PPGTT layout.
 * Requires disjoint output and inputs. No upload, ring modification, backing
 * memory access or MMIO; output unchanged on error. */
int i915_gpu_engine_build_blt_batch(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    struct i915_gpu_engine_blt_batch_image *batch);
/* Rebuilds and compares every packet field and dword. Verifies the RAM image
 * only; it does not establish GPU command validity or execution readiness. */
int i915_gpu_engine_verify_blt_batch(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_blt_batch_image *batch);

#define I915_GPU_ENGINE_BLT_BATCH_PAYLOAD_DWORDS (4096U / sizeof(uint32_t))
/* Complete candidate batch page in caller RAM. The verified 11-dword copy
 * packet occupies the prefix; all remaining words are zero. Not GPU backing. */
struct i915_gpu_engine_blt_batch_payload {
    uint64_t generation;
    uint64_t batch_virtual_address;
    uint32_t batch_bytes;
    uint32_t dword_count;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    uint32_t dwords[I915_GPU_ENGINE_BLT_BATCH_PAYLOAD_DWORDS];
};
int i915_gpu_engine_build_blt_batch_payload(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_blt_batch_image *batch,
    struct i915_gpu_engine_blt_batch_payload *payload);
int i915_gpu_engine_verify_blt_batch_payload(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_blt_batch_image *batch,
    const struct i915_gpu_engine_blt_batch_payload *payload);

#define I915_GPU_ENGINE_BLT_RING_DWORDS 4U
#define I915_GPU_ENGINE_BLT_RING_NEEDS_OWNERSHIP 1U
#define I915_GPU_ENGINE_BLT_RING_NEEDS_RING_BACKING 2U
#define I915_GPU_ENGINE_BLT_RING_NEEDS_SYNC 4U
#define I915_GPU_ENGINE_BLT_RING_NEEDS_COMPLETION 8U
/* RAM-only qword-aligned ring dispatch recipe for the verified BLT batch.
 * This is not a populated ring image or permission to upload/advance its tail.
 * Ring backing, ownership, CPU/GPU sync, completion and recovery remain
 * unresolved; execution_permitted is always zero. */
struct i915_gpu_engine_blt_ring_image {
    uint64_t generation;
    uint64_t ring_virtual_address;
    uint64_t batch_virtual_address;
    uint32_t ring_bytes;
    uint32_t head;
    uint32_t tail;
    uint32_t dword_count;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    uint32_t dwords[I915_GPU_ENGINE_BLT_RING_DWORDS];
};
/* Plans MI_BATCH_BUFFER_START (PPGTT, 64-bit address) plus qword padding.
 * Revalidates the canonical memory/PPGTT and BLT packet. RAM only; no ring
 * backing access, submission, tail MMIO or output changes on error. */
int i915_gpu_engine_build_blt_ring(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_blt_batch_image *batch,
    struct i915_gpu_engine_blt_ring_image *ring);
/* Recomputes and compares the complete qword-aligned dispatch recipe. */
int i915_gpu_engine_verify_blt_ring(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_blt_batch_image *batch,
    const struct i915_gpu_engine_blt_ring_image *ring);

#define I915_GPU_ENGINE_BLT_RING_PAYLOAD_DWORDS \
    (0x4000U / sizeof(uint32_t))
struct i915_gpu_engine_lrc_state_image;
struct i915_gpu_engine_runtime_image;
/* Complete candidate ring payload in caller RAM, distinct from runtime's
 * canonical empty ring. The first qword is the verified batch-start recipe;
 * all remaining bytes are zero. This is NOT the physical ring backing and
 * cannot be uploaded or submitted until dependencies are independently met. */
struct i915_gpu_engine_blt_ring_payload {
    uint64_t generation;
    uint64_t ring_virtual_address;
    uint64_t batch_virtual_address;
    uint32_t ring_bytes;
    uint32_t head;
    uint32_t tail;
    uint32_t dword_count;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    uint32_t dwords[I915_GPU_ENGINE_BLT_RING_PAYLOAD_DWORDS];
};
/* Materializes the verified ring recipe into a zeroed 16 KiB caller-RAM image.
 * Output and all inputs must be disjoint; it does not access backing memory or
 * change hardware head/tail. Output is unchanged on error. */
int i915_gpu_engine_build_blt_ring_payload(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_runtime_image *runtime,
    const struct i915_gpu_engine_blt_batch_image *batch,
    const struct i915_gpu_engine_blt_ring_image *ring,
    struct i915_gpu_engine_blt_ring_payload *payload);
/* Revalidates every ring dword and all source plans; not hardware readback. */
int i915_gpu_engine_verify_blt_ring_payload(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_runtime_image *runtime,
    const struct i915_gpu_engine_blt_batch_image *batch,
    const struct i915_gpu_engine_blt_ring_image *ring,
    const struct i915_gpu_engine_blt_ring_payload *payload);

#define I915_GPU_ENGINE_FRAME_PLAN_NEEDS_MEMORY_OWNERSHIP 1U
#define I915_GPU_ENGINE_FRAME_PLAN_NEEDS_PPGTT_UPLOAD 2U
#define I915_GPU_ENGINE_FRAME_PLAN_NEEDS_GPU_CACHE_POLICY 4U
#define I915_GPU_ENGINE_FRAME_PLAN_NEEDS_SOURCE_CONTENT 8U
#define I915_GPU_ENGINE_FRAME_PLAN_NEEDS_RING_BACKING 16U
#define I915_GPU_ENGINE_FRAME_PLAN_NEEDS_CPU_GPU_SYNC 32U
#define I915_GPU_ENGINE_FRAME_PLAN_NEEDS_WORKAROUNDS 64U
#define I915_GPU_ENGINE_FRAME_PLAN_NEEDS_COMPLETION_RECOVERY 128U
#define I915_GPU_ENGINE_FRAME_PLAN_NEEDS_FAULT_HANDLING 256U
#define I915_GPU_ENGINE_FRAME_PLAN_NEEDS_BATCH_BACKING 512U
#define I915_GPU_ENGINE_FRAME_PLAN_ALL_DEPENDENCIES 0x3FFU
struct i915_gpu_engine_lrc_state_image;
struct i915_gpu_engine_runtime_image;
struct i915_gpu_engine_full_frame_plan;
/* Expected content of the full-frame worksheet. This validator has no caller
 * outputs and does not imply that any missing dependency is resolved. */
int i915_gpu_engine_verify_full_frame_plan(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_runtime_image *runtime,
    const struct i915_gpu_engine_blt_batch_image *batch,
    const struct i915_gpu_engine_blt_ring_image *ring,
    const struct i915_gpu_engine_full_frame_plan *plan);
/* Generates/verifies opaque ARGB color bars in caller-owned ordinary RAM.
 * The caller must provide exactly FRAME_PIXELS writable/readable words; this
 * helper does not identify or access the planned GPU backing memory. */
int i915_gpu_engine_fill_frame_test_pattern(uint32_t *pixels,
    uint32_t pixel_count);
int i915_gpu_engine_verify_frame_test_pattern(const uint32_t *pixels,
    uint32_t pixel_count);
/* Cross-validates the RAM-only pieces for one full-frame transfer. This is a
 * consistency worksheet, not a submit-ready job; every integration dependency
 * remains set and execution_permitted is always zero. */
struct i915_gpu_engine_full_frame_plan {
    uint64_t generation;
    uint64_t batch_virtual_address;
    uint64_t source_virtual_address;
    uint64_t destination_virtual_address;
    uint64_t ring_virtual_address;
    uint32_t width;
    uint32_t height;
    uint32_t bytes_per_pixel;
    uint32_t frame_bytes;
    uint32_t mapping_count;
    uint32_t ppgtt_table_count;
    uint32_t ring_head;
    uint32_t ring_tail;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
/* End-to-end RAM-only package check: validates the aggregate plan, complete
 * ring payload and exact host-RAM test pattern. It never copies/uploads data. */
int i915_gpu_engine_verify_full_frame_package(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_runtime_image *runtime,
    const struct i915_gpu_engine_blt_batch_image *batch,
    const struct i915_gpu_engine_blt_batch_payload *batch_payload,
    const struct i915_gpu_engine_blt_ring_image *ring,
    const struct i915_gpu_engine_blt_ring_payload *ring_payload,
    const struct i915_gpu_engine_full_frame_plan *plan,
    const uint32_t *source_pixels, uint32_t pixel_count);
/* Verifies the canonical full-frame layout, PPGTT, LRC, runtime buffers, BLT
 * packet and ring recipe share the same generation/addresses. Output remains
 * unchanged on any failure. No memory access, allocation, MMIO or submission. */
int i915_gpu_engine_build_full_frame_plan(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_runtime_image *runtime,
    const struct i915_gpu_engine_blt_batch_image *batch,
    const struct i915_gpu_engine_blt_ring_image *ring,
    struct i915_gpu_engine_full_frame_plan *plan);

#define I915_GPU_ENGINE_LRC_STATE_DWORDS 1024U
#define I915_GPU_ENGINE_LRC_KNOWN_WORDS 32U
/* Partial initial Gen12 XCS register-state page only. Unknown value slots are
 * zero placeholders, explicitly marked absent in known_values. The register
 * offsets/LRI headers reproduce Linux's initial restore-inhibited layout; this
 * does NOT constitute an executable context. No PPHWSP/ring/WA image, CSB,
 * descriptor, ownership or submission. execution_permitted is always zero. */
struct i915_gpu_engine_lrc_state_image {
    uint64_t generation;
    uint64_t per_context_hwsp_aperture;
    uint64_t pml4_physical;
    uint32_t dword_count;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    uint32_t known_values[I915_GPU_ENGINE_LRC_KNOWN_WORDS];
    uint32_t dwords[I915_GPU_ENGINE_LRC_STATE_DWORDS];
};
/* Builds the first register-state page in RAM after complete PPGTT validation
 * and canonical context planning. PPHWSP, ring and indirect-WA contents remain
 * outside this image; unknown state values are never filled with success-shaped
 * defaults. Requires disjoint inputs/output; output unchanged on error. */
int i915_gpu_engine_build_lrc_state(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    struct i915_gpu_engine_lrc_state_image *image);
/* Read-only full comparison to a freshly validated RAM plan. Checks all 1024
 * dwords and known-value bits; not hardware readback or execution readiness. */
int i915_gpu_engine_verify_lrc_state(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *image);

#define I915_GPU_ENGINE_PPHWSP_DWORDS 1024U
#define I915_GPU_ENGINE_RING_BYTES 0x4000U
#define I915_GPU_ENGINE_RING_DWORDS (I915_GPU_ENGINE_RING_BYTES / 4U)
#define I915_GPU_ENGINE_RUNTIME_NEEDS_OWNERSHIP 1U
#define I915_GPU_ENGINE_RUNTIME_NEEDS_CPU_GPU_SYNC 2U
#define I915_GPU_ENGINE_RUNTIME_NEEDS_WORKAROUNDS 4U
#define I915_GPU_ENGINE_RUNTIME_NEEDS_COMPLETION 8U
/* RAM-only empty initial runtime buffers. PPHWSP is per-context and distinct
 * from engine shared HWSP/CSB. Ring bytes are zero (no commands); head=tail=0,
 * RING_CTL=(16 KiB - 4 KiB)|VALID. Do not expose as executable: ownership,
 * CPU/GPU coherency, indirect WAs and completion are not solved. */
struct i915_gpu_engine_runtime_image {
    uint64_t generation;
    uint32_t pphwsp_aperture;
    uint32_t pphwsp_bytes;
    uint32_t ring_aperture;
    uint32_t ring_bytes;
    uint32_t ring_head;
    uint32_t ring_tail;
    uint32_t ring_control;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    uint32_t pphwsp[I915_GPU_ENGINE_PPHWSP_DWORDS];
    uint32_t ring[I915_GPU_ENGINE_RING_DWORDS];
};
/* Revalidates canonical candidate mapping and LRC plan before zeroing the two
 * images. Outputs must be disjoint from inputs and each other; both remain
 * unchanged on any error. No physical backing access, upload or MMIO. */
int i915_gpu_engine_build_runtime_image(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    struct i915_gpu_engine_runtime_image *image);
/* Revalidates inputs, metadata and every PPHWSP/ring dword. This certifies a
 * RAM image only, not hardware readability, ownership or execution readiness. */
int i915_gpu_engine_verify_runtime_image(uint32_t vendor, uint32_t device,
    uint64_t generation, const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_runtime_image *image);

/* Build a 0xc0-byte HWSP slice image with entries at byte 0x40 and the write
 * pointer at 0xbc. Caller must provide >=192 bytes of dedicated storage;
 * this function does not access it. Output unchanged on error. */
int i915_gpu_engine_build_csb(uint64_t generation, uint32_t hwsp_bytes,
    struct i915_gpu_engine_csb_state *state);
/* Full structure validation. Does not inspect hardware or authorize writing
 * CSB pointers; every event slot must remain poison before first hardware run. */
int i915_gpu_engine_verify_csb(const struct i915_gpu_engine_csb_state *state);
struct i915_gpu_engine_csb_batch {
    uint64_t generation;
    uint32_t head;
    uint32_t write_pointer;
    uint64_t entries[I915_GPU_ENGINE_CSB_ENTRIES];
};
struct i915_gpu_engine_csb_event {
    uint64_t raw_status;
    uint32_t context_to;
    uint32_t context_away;
    uint32_t context_to_counter;
    uint32_t context_away_counter;
    uint32_t switched_to_new_queue;
    uint32_t semaphore_wait_mode;
    uint32_t engine_class;
    uint32_t engine_instance;
    uint32_t switch_detail;
    uint32_t wait_detail;
    uint32_t queue_promotion;
};
struct i915_gpu_engine_csb_result {
    uint64_t generation;
    uint32_t next_head;
    uint32_t write_pointer;
    uint32_t events_consumed;
    uint32_t queue_promotions;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    struct i915_gpu_engine_csb_event events[I915_GPU_ENGINE_CSB_ENTRIES];
};
/* Pure RAM model of the Linux Gen12 (pre-XeHP) CSB decision rule and field
 * decoder. Reserved status bits must be zero. This is not a hardware snapshot
 * reader and does not validate engine class/instance against live hardware.
 * head/write_pointer are 0..11; at most 11 outstanding entries can be
 * distinguished (equal means empty). Batch entries are the snapshot indexed
 * by their ring slot. Reject poison, malformed status combinations, stale
 * generation and invalid pointers; output unchanged on any error. The modulo
 * pointer alone cannot distinguish full from empty, so producer/IRQ lifecycle
 * must guarantee no 12-entry overrun. Does not acknowledge/change a HW pointer
 * or implement scheduling/IRQ. */
int i915_gpu_engine_csb_process_batch(
    uint64_t expected_generation,
    const struct i915_gpu_engine_csb_batch *batch,
    struct i915_gpu_engine_csb_result *result);
struct i915_gpu_engine_csb_port_state {
    uint64_t generation;
    uint32_t active_count;
    uint32_t pending_count;
    uint32_t active_context_ids[I915_GPU_ENGINE_CSB_MAX_PORTS];
    uint32_t pending_context_ids[I915_GPU_ENGINE_CSB_MAX_PORTS];
};
struct i915_gpu_engine_context_descriptor;
#define I915_GPU_ENGINE_CSB_PORT_ACTIVE 0U
#define I915_GPU_ENGINE_CSB_PORT_PENDING 1U
int i915_gpu_engine_init_csb_port_state(uint64_t generation,
    struct i915_gpu_engine_csb_port_state *ports);
/* Verify canonical queue counts, IDs, pool registration, generation, and zero
 * unused slots. This validates RAM snapshot consistency only. */
int i915_gpu_engine_verify_csb_port_state(uint64_t generation,
    const struct i915_gpu_engine_context_id_pool *pool,
    const struct i915_gpu_engine_csb_port_state *ports);
/* Append a pool-registered BCS0 descriptor to the selected two-entry queue.
 * Reject duplicate IDs and malformed/stale snapshots; state unchanged on error. */
int i915_gpu_engine_csb_port_state_append_descriptor(uint64_t generation,
    const struct i915_gpu_engine_context_id_pool *pool,
    struct i915_gpu_engine_csb_port_state *ports,
    const struct i915_gpu_engine_context_descriptor *descriptor,
    uint32_t queue);
/* Atomically plan a new descriptor candidate in the pending RAM port queue:
 * allocate ID, build/register descriptor, append pending ID, then commit all
 * three outputs. This does not submit anything to hardware or the scheduler. */
int i915_gpu_engine_plan_pending_context_descriptor(uint32_t vendor,
    uint32_t device, uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    struct i915_gpu_engine_context_id_pool *pool,
    struct i915_gpu_engine_csb_port_state *ports,
    struct i915_gpu_engine_context_descriptor *descriptor);
/* Atomically plan 1..CSB_MAX_PORTS distinct candidates into the pending RAM
 * queue. The descriptor array, pool, and ports are committed together only
 * after every candidate and the final snapshot verify successfully. */
int i915_gpu_engine_plan_pending_context_descriptors(uint32_t vendor,
    uint32_t device, uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    struct i915_gpu_engine_context_id_pool *pool,
    struct i915_gpu_engine_csb_port_state *ports,
    struct i915_gpu_engine_context_descriptor *descriptors,
    uint32_t descriptor_count);
/* Discard 1..CSB_MAX_PORTS descriptor candidates from the pending RAM queue
 * and release their pool IDs atomically. Caller must establish that candidates
 * were never submitted and that hardware/backing-memory use is quiescent;
 * caller snapshots alone do not prove this. */
int i915_gpu_engine_discard_pending_context_descriptors(uint32_t vendor,
    uint32_t device, uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    struct i915_gpu_engine_context_id_pool *pool,
    struct i915_gpu_engine_csb_port_state *ports,
    const struct i915_gpu_engine_context_descriptor *descriptors,
    uint32_t descriptor_count);
/* Verify that the supplied descriptor array exactly represents the pending
 * queue in order, including pool registration and each descriptor's backing
 * memory/PPGTT/LRC plan. This validates RAM candidates only. */
int i915_gpu_engine_verify_pending_context_descriptors(uint32_t vendor,
    uint32_t device, uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_context_id_pool *pool,
    const struct i915_gpu_engine_csb_port_state *ports,
    const struct i915_gpu_engine_context_descriptor *descriptors,
    uint32_t descriptor_count);
struct i915_gpu_engine_csb_port_plan;
struct i915_gpu_engine_completed_contexts;
/* Process one RAM CSB batch while keeping active/pending descriptor arrays
 * synchronized with their ID queues. Completed descriptors are retained in a
 * generation-matched ledger; completion does not release their IDs or certify
 * hardware quiescence. */
int i915_gpu_engine_csb_process_descriptor_port_batch(uint32_t vendor,
    uint32_t device, uint64_t expected_generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_csb_batch *batch,
    const struct i915_gpu_engine_context_id_pool *pool,
    struct i915_gpu_engine_csb_port_state *ports,
    struct i915_gpu_engine_context_descriptor *active_descriptors,
    struct i915_gpu_engine_context_descriptor *pending_descriptors,
    struct i915_gpu_engine_completed_contexts *completed,
    struct i915_gpu_engine_csb_port_plan *plan);
struct i915_gpu_engine_csb_port_transition {
    uint32_t promoted;
    uint32_t promoted_context_id;
    uint32_t completed_context_id;
    uint32_t active_count_after;
    uint32_t pending_count_after;
    uint32_t active_context_ids_after[I915_GPU_ENGINE_CSB_MAX_PORTS];
    uint32_t pending_context_ids_after[I915_GPU_ENGINE_CSB_MAX_PORTS];
};
struct i915_gpu_engine_csb_port_plan {
    uint64_t generation;
    uint32_t initial_active_count;
    uint32_t initial_pending_count;
    uint32_t initial_active_context_ids[I915_GPU_ENGINE_CSB_MAX_PORTS];
    uint32_t initial_pending_context_ids[I915_GPU_ENGINE_CSB_MAX_PORTS];
    uint32_t final_active_count;
    uint32_t final_pending_count;
    uint32_t event_count;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    uint32_t final_active_context_ids[I915_GPU_ENGINE_CSB_MAX_PORTS];
    uint32_t final_pending_context_ids[I915_GPU_ENGINE_CSB_MAX_PORTS];
    struct i915_gpu_engine_csb_port_transition
        transitions[I915_GPU_ENGINE_CSB_ENTRIES];
};
/* BCS0-specific: apply parsed Gen12 completion/promotion records to
 * caller-supplied context-ID queues (up to two ports each). Events must report
 * engine class 3/instance 0. Completion must switch away from active[0];
 * promotion must switch to pending[0]. Each record identifies the affected ID
 * in exactly one of promoted_context_id/completed_context_id. Reject
 * mismatches/impossible sequences without changing output. Caller IDs are not
 * verified against real descriptors/requests; no hardware or scheduler state
 * is updated and completed IDs are not thereby safe to release. */
int i915_gpu_engine_csb_plan_port_transitions(
    uint64_t expected_generation,
    const struct i915_gpu_engine_csb_batch *batch,
    const struct i915_gpu_engine_csb_port_state *ports,
    struct i915_gpu_engine_csb_port_plan *plan);
/* Additionally require every active/pending ID to be allocated in the
 * generation-matched RAM pool, and require IDs to be unique across both
 * queues. This still does not prove IDs belong to live hardware descriptors. */
int i915_gpu_engine_csb_plan_allocated_port_transitions(
    uint64_t expected_generation,
    const struct i915_gpu_engine_csb_batch *batch,
    const struct i915_gpu_engine_csb_port_state *ports,
    const struct i915_gpu_engine_context_id_pool *pool,
    struct i915_gpu_engine_csb_port_plan *plan);
/* Recompute the plan from the supplied event batch and exact current snapshot,
 * reject any altered/stale plan, then replay and verify each queue transition
 * against the registered pool before atomically replacing ports. Does not
 * retire IDs or touch HW. */
int i915_gpu_engine_csb_apply_port_plan(uint64_t expected_generation,
    const struct i915_gpu_engine_csb_batch *batch,
    const struct i915_gpu_engine_csb_port_plan *plan,
    const struct i915_gpu_engine_context_id_pool *pool,
    struct i915_gpu_engine_csb_port_state *ports);
/* Plan and apply one batch as an all-or-nothing RAM operation. Both outputs
 * remain unchanged unless parsing, planning, and plan verification succeed. */
int i915_gpu_engine_csb_process_port_batch(uint64_t expected_generation,
    const struct i915_gpu_engine_csb_batch *batch,
    const struct i915_gpu_engine_context_id_pool *pool,
    struct i915_gpu_engine_csb_port_state *ports,
    struct i915_gpu_engine_csb_port_plan *plan);

#define I915_GPU_ENGINE_DESCRIPTOR_NEEDS_UNIQUE_ID 1U
/* Structurally encoded Gen12 pre-XeHP BCS0 descriptor candidate. Software ID
 * is caller-labelled and NOT globally allocated/unique; do not submit this.
 * Hardware descriptor creation/submission, context validity, CSB/error handling
 * remain unresolved. execution_permitted is always zero. */
struct i915_gpu_engine_context_descriptor {
    uint64_t generation;
    uint64_t descriptor;
    uint32_t software_context_id;
    uint32_t context_aperture;
    uint32_t engine_class;
    uint32_t engine_instance;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
/* RAM-only retained descriptor candidates removed from the active queue by a
 * parsed completion. These remain allocated until a separate caller-controlled
 * lifecycle action; ledger membership alone is not proof of safe release. */
#define I915_GPU_ENGINE_COMPLETED_CONTEXT_MAX \
    I915_GPU_ENGINE_CONTEXT_ID_MAX
struct i915_gpu_engine_completed_contexts {
    uint64_t generation;
    uint32_t count;
    struct i915_gpu_engine_context_descriptor
        descriptors[I915_GPU_ENGINE_COMPLETED_CONTEXT_MAX];
};
/* Canonically initialize the complete RAM descriptor lifecycle state as one
 * transaction: pool, empty ports, empty active/pending arrays, and ledger. */
int i915_gpu_engine_init_descriptor_lifecycle(uint64_t generation,
    struct i915_gpu_engine_context_id_pool *pool,
    struct i915_gpu_engine_csb_port_state *ports,
    struct i915_gpu_engine_context_descriptor *active_descriptors,
    struct i915_gpu_engine_context_descriptor *pending_descriptors,
    struct i915_gpu_engine_completed_contexts *completed);
int i915_gpu_engine_init_completed_contexts(uint64_t generation,
    struct i915_gpu_engine_completed_contexts *completed);
/* Verify ledger metadata against the pool and current port snapshot. This
 * checks the recorded descriptor encoding/registration, not backing memory or
 * the provenance/safety of the hardware completion. */
int i915_gpu_engine_verify_completed_contexts(uint64_t generation,
    const struct i915_gpu_engine_context_id_pool *pool,
    const struct i915_gpu_engine_csb_port_state *ports,
    const struct i915_gpu_engine_completed_contexts *completed);
/* Verify a complete RAM lifecycle snapshot: descriptor arrays must exactly
 * match active/pending queues, and completed candidates must be disjoint and
 * registered in the same pool. This does not prove hardware state. */
int i915_gpu_engine_verify_descriptor_lifecycle(uint32_t vendor,
    uint32_t device, uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_context_id_pool *pool,
    const struct i915_gpu_engine_csb_port_state *ports,
    const struct i915_gpu_engine_context_descriptor *active_descriptors,
    const struct i915_gpu_engine_context_descriptor *pending_descriptors,
    const struct i915_gpu_engine_completed_contexts *completed);
/* Release all IDs retained by a completed ledger atomically. Caller must
 * independently establish that the contexts were never submitted or are fully
 * quiescent and that backing memory may be reclaimed; ledger/snapshot state is
 * not such proof. */
int i915_gpu_engine_release_completed_contexts_if_quiescent(
    uint64_t generation,
    struct i915_gpu_engine_context_id_pool *pool,
    const struct i915_gpu_engine_csb_port_state *ports,
    struct i915_gpu_engine_completed_contexts *completed);
/* Release a selected subset of completed-ledger IDs atomically and compact
 * the ledger. Caller has the same independent quiescence/reclaim precondition
 * as release_completed_contexts_if_quiescent(). */
int i915_gpu_engine_release_selected_completed_contexts_if_quiescent(
    uint64_t generation,
    struct i915_gpu_engine_context_id_pool *pool,
    const struct i915_gpu_engine_csb_port_state *ports,
    struct i915_gpu_engine_completed_contexts *completed,
    const uint32_t *context_ids, uint32_t context_count);
/* Requires a verified RAM LRC page/PML4 plan and caller ID 1..2046.
 * ADL-N BCS0 only. Output unchanged on error. This is not a submission API. */
int i915_gpu_engine_build_context_descriptor(uint32_t vendor, uint32_t device,
    uint64_t generation, uint32_t software_context_id,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    struct i915_gpu_engine_context_descriptor *descriptor);
/* Rebuild and compare every descriptor field from validated inputs. */
int i915_gpu_engine_verify_context_descriptor(uint32_t vendor, uint32_t device,
    uint64_t generation, uint32_t software_context_id,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_context_descriptor *descriptor);
/* Allocates from a private copy of pool, builds/verifies the descriptor, then
 * commits both outputs together. The unique-ID dependency remains because this
 * pool cannot reserve IDs against hardware or other software. */
int i915_gpu_engine_build_allocated_context_descriptor(uint32_t vendor,
    uint32_t device, uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    struct i915_gpu_engine_context_id_pool *pool,
    struct i915_gpu_engine_context_descriptor *descriptor);
int i915_gpu_engine_verify_allocated_context_descriptor(uint32_t vendor,
    uint32_t device, uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    const struct i915_gpu_engine_context_id_pool *pool,
    const struct i915_gpu_engine_context_descriptor *descriptor);
/* Verify the registered descriptor and release its ID only when absent from
 * the supplied port snapshot. Caller must independently prove hardware
 * quiescence; this API only validates RAM state. */
int i915_gpu_engine_release_allocated_context_descriptor_if_unqueued(
    uint32_t vendor, uint32_t device, uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_gpu_engine_lrc_state_image *lrc_state,
    struct i915_gpu_engine_context_id_pool *pool,
    const struct i915_gpu_engine_csb_port_state *ports,
    const struct i915_gpu_engine_context_descriptor *descriptor);

#define I915_GPU_ENGINE_REGIONS 3U
enum i915_gpu_engine_region_role {
    I915_GPU_ENGINE_REGION_SCANOUT0 = 1,
    I915_GPU_ENGINE_REGION_SCANOUT1,
    I915_GPU_ENGINE_REGION_CANDIDATE
};
struct i915_gpu_engine_region {
    uint64_t physical;
    uint32_t aperture;
    uint32_t bytes;
    enum i915_gpu_engine_region_role role;
};
/* Software bookkeeping only. Two fixed display reservations plus at most one
 * caller-policy-staged candidate, NOT proof that backing memory is free.
 * Generation identifies successful driver init, not host ownership. */
struct i915_gpu_engine_region_ledger {
    uint64_t generation;
    uint32_t count;
    struct i915_gpu_engine_region regions[I915_GPU_ENGINE_REGIONS];
};
/* Locked copy of the current ledger; output unchanged on error. Refuses stale
 * retained journal/candidate instead of silently rebasing to a new lifetime.
 * No GPU writes or execution permission; same journal readiness requirements. */
int i915_gpu_engine_regions_snapshot(struct i915_gpu_engine_region_ledger *ledger);

#define I915_GPU_ENGINE_EXCLUSIONS_MAX 16U
#define I915_GPU_ENGINE_NEEDS_OWNER 1U
#define I915_GPU_ENGINE_NEEDS_INTERNAL_EXCLUSIONS 2U
#define I915_GPU_ENGINE_NEEDS_GT_INIT 4U
#define I915_GPU_ENGINE_BLOCKED_RANGE 8U
#define I915_GPU_ENGINE_BLOCKED_EXCLUSION 16U
#define I915_GPU_ENGINE_BLOCKED_REFERENCE 32U
#define I915_GPU_ENGINE_BLOCKED_APERTURE 64U

struct i915_gpu_engine_exclusion {
    uint64_t base;
    uint64_t bytes;
    uint32_t aperture; /* 0: stolen physical address, 1: GGTT aperture */
};

/* A software policy input, not authenticated hardware evidence.
 * confirmed_conditions may contain only the three NEEDS_* bits, supplied by
 * a future exclusive owner after verification in this device lifetime.
 * PCI reset success alone does not satisfy GT_INIT or INTERNAL_EXCLUSIONS. */
struct i915_gpu_engine_reservation_policy {
    uint64_t stolen_base;
    uint64_t stolen_bytes;
    uint32_t confirmed_conditions;
    uint32_t exclusion_count;
    struct i915_gpu_engine_exclusion exclusions[I915_GPU_ENGINE_EXCLUSIONS_MAX];
};

/* Reads ADL-N PCI GGC/BDSM and STOLEN_RESERVED to enforce DSM boundaries,
 * the first-page exclusion and the entire tail from the reserved base.
 * These mandatory exclusions cannot be overridden by caller policy.
 * When other conditions pass, requires display stopped and scans the entire
 * GGTT for external physical references; any such reference blocks staging
 * with BLOCKED_REFERENCE regardless of confirmed_conditions. Rechecks the
 * journal after the scan and requires every target aperture PTE to be exactly
 * zero; otherwise BLOCKED_APERTURE. A zero PTE is not proof of no other
 * aperture owner or non-GGTT/internal users.
 * Checks a canonical plan and stages one candidate in RAM only if all policy
 * conditions pass and a matching journal is unchanged. BUSY means either
 * policy denial (blockers updated) or journal mismatch (blockers unchanged).
 * Other errors leave blockers unchanged; success sets it to zero.
 * A staged candidate is not a hardware claim or permission to map/execute.
 * Successful journal discard also releases the staged candidate.
 * No reset/reinit/owner change is allowed while journal or candidate exists. */
int i915_gpu_engine_reservation_stage(
    const struct i915_gpu_engine_memory_plan *plan,
    const struct i915_gpu_engine_reservation_policy *policy,
    uint32_t *blockers);

/* Builds a layout only. Reservations >=8 MiB size source/destination for a
 * complete 1024x768x32-bit frame; smaller reservations retain 64 KiB blocks.
 * The caller must independently establish ownership and bounds of the memory
 * and GGTT reservations before mapping. context_bytes is a capacity, not a
 * constructed/validated context image.
 * Every argument is page-aligned. No MMIO writes or memory allocation.
 * Output unchanged on error. Call after display init from task context. */
int i915_gpu_engine_plan_memory(uint64_t stolen_phys,
                                uint32_t aperture_offset,
                                uint32_t reserved_bytes,
                                uint32_t context_bytes,
                                struct i915_gpu_engine_memory_plan *plan);

/* Prepares raw mapping entries in caller RAM, not in the hardware GGTT.
 * Requires a matching, unchanged journal and a canonical planner layout.
 * Only block pages are valid; guards and unused capacity are invalid.
 * Output unchanged on error. No ownership claim or execution permission.
 * The saved original image must remain intact for eventual restoration. */
int i915_gpu_engine_ggtt_prepare(
    const struct i915_gpu_engine_memory_plan *plan,
    struct i915_gpu_engine_ggtt_image *image);

/* Before display start, logs the 8 MiB machine-specific CANDIDATE and scans
 * the entire 8 MiB GGTT table (4 GiB address space) for system-memory
 * references to candidate physical pages, including outside the CPU aperture.
 * Logs addresses/raw PTEs for the first 32 external references and an explicit
 * omitted count; totals always cover the full scan.
 * On this 56 MiB DSM layout, also tracks referenced physical pages in a
 * 1792-byte bitmap and reports every unreferenced span >=8 MiB after first
 * page, scanout and reserved-tail exclusions. Rechecks DSM bounds before
 * reporting. Spans are observations, not allocations or complete exclusions;
 * no automatic candidate selection or OpRegion/firmware ownership proof.
 * Requires GGC to confirm the table size. Yields between 4096-entry chunks
 * while holding the driver lock. Non-atomic observations, not a reservation
 * or complete internal-usage audit. No mapping/backing memory writes. */
int i915_gpu_engine_diagnose_memory(void);

/* Builds a canonical memory plan targeting the ACRN dedicated DMA carve-out
 * at I915_GPU_ENGINE_ACRN_DMA_BASE (0x40000000, 8 MiB). Validates that all
 * required blocks (status page, context, ring, batch, full-frame source/dest)
 * fit within the 8 MiB carve-out. Does not touch hardware registers. */
int i915_gpu_engine_plan_dma_memory(uint32_t aperture_offset,
                                    uint32_t context_bytes,
                                    struct i915_gpu_engine_memory_plan *plan);

/* Diagnoses the ACRN dedicated DMA carve-out at 0x40000000: verifies CPU
 * direct read/write access with test patterns, builds canonical memory plan,
 * builds and validates 48-bit PPGTT translation table pages (1537 pages,
 * PML4/PDP/PD/PTs), and validates BLT fast-copy command packets. */
int i915_gpu_engine_diagnose_dma_buffer(void);
/* Uploads an XRGB8888 RAM image (up to 1920x1080) through BCS0.
 * Pixels and byte stride must be 4-byte aligned. Transfers row bands
 * through the fixed staging buffer and flips only after all bands pass. */
int i915_gpu_engine_present_framebuffer(const uint32_t *pixels,
    uint32_t pixels_bytes, uint32_t source_stride,
    uint32_t width, uint32_t height);
/* Uploads one packed-source rectangle to the same-coordinate scanout region. */
int i915_gpu_engine_present_rect(const uint32_t *pixels,
    uint32_t pixels_bytes, uint32_t source_stride,
    uint32_t width, uint32_t height, uint32_t target_x, uint32_t target_y);
/* Uploads each pending dirty-tile run and flips the hidden surface once. */
int i915_gpu_engine_present_dirty(const uint32_t *pixels,
    uint32_t pixels_bytes, uint32_t source_stride);
/* Nonzero while an in-flight BCS operation could not be confirmed stopped. */
int i915_gpu_engine_recovery_required(void);
/* Copies the dirty image rectangle, applies an XRGB color BLT, then flips once. */
int i915_gpu_engine_present_rect_fill(const uint32_t *pixels,
    uint32_t pixels_bytes, uint32_t source_stride,
    uint32_t width, uint32_t height, uint32_t target_x, uint32_t target_y,
    uint32_t fill_x, uint32_t fill_y, uint32_t fill_width,
    uint32_t fill_height, uint32_t fill_color);

/* Executes full-frame (1024x768x4, 3 MiB) DMA transfer using the BCS0 Blitter
 * engine via Gen12 Execlists submission (ELSQ). Measures transfer latency
 * and throughput using RDTSC, verifies pixel data, and restores GGTT PTEs.
 * Holds the shared driver lock throughout. Refuses an active scanout access,
 * retained GGTT journal/reservation, or incomplete engine lifecycle/recovery.
 * Serialization is not proof of allocator exclusion or external GT ownership. */
int i915_gpu_engine_execute_dma_transfer(void);

struct i915_gpu_engine_register {
    uint32_t offset;
    uint32_t value;
};

struct i915_gpu_engine_snapshot {
    uint32_t vendor_id;
    uint32_t device_id;
    uint32_t bcs_mmio_base;
    uint32_t display_started;
    uint32_t aperture_wc;
    uint32_t register_count;
    struct i915_gpu_engine_register registers[I915_GPU_ENGINE_DIAG_REG_COUNT];
};

/* Task context, after display-driver init. No hardware writes or forcewake.
 * Raw observations only: a successful read does not prove engine readiness.
 * Output is valid on success; on MMIO error the observations remain available.
 * Other failures leave the caller's output unchanged. Returns 0, the errors
 * above, or I915_GPU_ERR_LOCK from the display driver. */
int i915_gpu_engine_snapshot(struct i915_gpu_engine_snapshot *snapshot);

/* Collects and logs a snapshot through the display driver's existing logger.
 * No reset, allocation, GGTT change, command submission, or CPU-copy fallback.
 * Returns the snapshot result; success means observation only. */
int i915_gpu_engine_diagnose(void);

/* Phase 2: acquires GT forcewake bit 0, logs BCS0 and GuC handoff state,
 * then releases it. GuC status/scratch, WOPCM, DMA, BCS mode/HWSP/reset
 * and RC6 control observations never enable execution. Phase 5 then requests
 * BCS STOP_RING and disables prefetch, confirms IDLE and restores both bits.
 * Refuses configured BCS, running GuC/DMA or preexisting stop/prefetch bits.
 * Restoration failure retains a separate record; the next successful GT
 * acquisition retries restoration only. No shutdown/reinit while retained.
 * Phase 6, only before display start and after successful stop restoration:
 * writes GFX_FLSH_CNTL_GEN6 invalidate and performs a posting read. Refuses
 * configured/non-idle BCS or running GuC/DMA. This observes an issued write,
 * NOT a completed engine-TLB barrier; no PTE/memory writes or mapping grant.
 * Phase 7 issues BCS0 TLB invalidate plus ADL-P OA workaround and waits for
 * BCS0 bit 0 to clear (4 ms OS-time/4 sleeps, not a hard wall-time guarantee).
 * GT forcewake covers these registers. Unlike Linux full-GT invalidation,
 * this probes only the unconfigured BCS0; it is NOT a full-GT sync backend.
 * Failed post-request confirmation retains a pending record: subsequent
 * acquisition checks completion only, with no repeated invalidate write.
 * Recovery success returns STATE; journal access/shutdown/reinit is forbidden
 * while pending. OA posting read is not interpreted as an OA completion ACK.
 * Refuses an already-owned request/ACK; never clears another owner's bit.
 * ACK waits are bounded to 100 ms by OS time (requires working OS timer).
 * On release failure, ownership is retained internally; the next call first
 * retries release and does not start a new diagnostic. No GPU commands/reset.
 * Call from a task after driver init, before display start, with exclusive GPU
 * use. Recovery-only calls remain allowed while the display is started.
 */
int i915_gpu_engine_diagnose_forcewake(void);

#endif
