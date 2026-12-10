#ifndef I915_TKERNEL_3D_LIB_H
#define I915_TKERNEL_3D_LIB_H

#include "i915_tkernel_3d_config.h"
#include <stdint.h>
#include "i915_gpu_engine.h"

#define I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_WIDTH 64U
#define I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_HEIGHT 64U
#define I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_PIXELS \
    (I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_WIDTH * I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_HEIGHT)

#ifndef GPU_TEST_3D_RCS_CUBE
#define GPU_TEST_3D_RCS_CUBE 0
#endif
#ifndef GPU_TEST_3D_RCS_CUBE_COLORS
#define GPU_TEST_3D_RCS_CUBE_COLORS 0
#endif
#if GPU_TEST_3D_RCS_CUBE_COLORS && !GPU_TEST_3D_RCS_CUBE
#error "RCS cube face colors require the cube experiment"
#endif
#ifndef GPU_TEST_3D_RCS_CUBE_ROTATE
#define GPU_TEST_3D_RCS_CUBE_ROTATE 0
#endif
#if GPU_TEST_3D_RCS_CUBE_ROTATE && !GPU_TEST_3D_RCS_CUBE_COLORS
#error "RCS cube rotation requires cube face colors"
#endif
#ifndef GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS
#define GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS 0
#endif
#if GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS && \
    (!GPU_TEST_3D_RCS_CUBE_COLORS || GPU_TEST_3D_RCS_CUBE_ROTATE)
#error "RCS two-submit test requires static colored cubes, not the rotation atlas"
#endif
#ifndef GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS
#define GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS 0
#endif
#if GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS && !GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS
#error "RCS finite rotation requires the private two-submit pipeline"
#endif
#ifndef GPU_TEST_3D_RCS_CUBE_SMOOTH
#define GPU_TEST_3D_RCS_CUBE_SMOOTH 0
#endif
#if GPU_TEST_3D_RCS_CUBE_SMOOTH && !GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS
#error "RCS smooth finite rotation requires private frame submissions"
#endif
#ifndef GPU_TEST_3D_RCS_CSB_TRACE
#define GPU_TEST_3D_RCS_CSB_TRACE 0
#endif
#if GPU_TEST_3D_RCS_CSB_TRACE && !GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS && \
    !GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES
#error "RCS CSB tracing requires private frame submissions"
#endif
#ifndef GPU_TEST_3D_RCS_CSB_TRACK
#define GPU_TEST_3D_RCS_CSB_TRACK 0
#endif
#if GPU_TEST_3D_RCS_CSB_TRACK && !GPU_TEST_3D_RCS_CSB_TRACE
#error "RCS CSB tracking requires CSB tracing"
#endif
#if GPU_TEST_3D_RCS_CUBE && \
    (!defined(GPU_TEST_3D_RCS_TRIANGLE) || !GPU_TEST_3D_RCS_TRIANGLE)
#error "RCS cube experiment requires the triangle pipeline"
#endif

#ifndef GPU_TEST_3D_RCS_PRESENT
#define GPU_TEST_3D_RCS_PRESENT 0
#endif
#if GPU_TEST_3D_RCS_PRESENT && \
    (!defined(GPU_TEST_3D_RCS_TRIANGLE) || !GPU_TEST_3D_RCS_TRIANGLE)
#error "RCS HDMI presentation requires the triangle experiment"
#endif

#ifndef GPU_TEST_3D_RCS_TRIANGLE_COLOR_DISPLAY
#define GPU_TEST_3D_RCS_TRIANGLE_COLOR_DISPLAY 0
#endif
#ifndef GPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT
#define GPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT 0
#endif
#ifndef GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI
#define GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI 0
#endif
#ifndef GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES
#define GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES 0
#endif
#ifndef GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE
#define GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE 0
#endif
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE != 0 && \
    GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE != 1
#error "GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE must be 0 or 1"
#endif
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE && \
    (!GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES || !GPU_TEST_3D_RCS_CSB_TRACK)
#error "RCS scanout reuse requires TWO_FRAMES and CSB_TRACK"
#endif
#ifndef GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES
#define GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES 0
#endif
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES != 0 && \
    GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES != 1
#error "GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES must be 0 or 1"
#endif
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES && \
    !GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE
#error "RCS four frames require SCANOUT_REUSE"
#endif
#ifndef GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES
#define GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES 0
#endif
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES != 0 && \
    GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES != 1
#error "GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES must be 0 or 1"
#endif
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES && \
    !GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES
#error "RCS eight frames require FOUR_FRAMES"
#endif
#ifndef GPU_TEST_3D_RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES
#define GPU_TEST_3D_RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES 0
#endif
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES != 0 && \
    GPU_TEST_3D_RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES != 1
#error "GPU_TEST_3D_RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES must be 0 or 1"
#endif
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES && \
    !GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES
#error "RCS sixteen frames require EIGHT_FRAMES"
#endif
#ifndef GPU_TEST_3D_RCS_LRC_TRACE
#define GPU_TEST_3D_RCS_LRC_TRACE 0
#endif
#if GPU_TEST_3D_RCS_LRC_TRACE != 0 && GPU_TEST_3D_RCS_LRC_TRACE != 1
#error "GPU_TEST_3D_RCS_LRC_TRACE must be 0 or 1"
#endif
#if GPU_TEST_3D_RCS_LRC_TRACE && \
    (!GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES || \
     GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES)
#error "RCS LRC tracing requires exactly the FOUR_FRAMES configuration"
#endif
#ifndef GPU_TEST_3D_RCS_CONTEXT_REPLAY
#define GPU_TEST_3D_RCS_CONTEXT_REPLAY 0
#endif
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY != 0 && GPU_TEST_3D_RCS_CONTEXT_REPLAY != 1
#error "GPU_TEST_3D_RCS_CONTEXT_REPLAY must be 0 or 1"
#endif
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY && !GPU_TEST_3D_RCS_LRC_TRACE
#error "RCS bounded context replay requires FOUR_FRAMES and LRC_TRACE"
#endif
#ifndef GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD
#define GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD 0
#endif
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD != 0 && \
    GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD != 1
#error "GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD must be 0 or 1"
#endif
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD && !GPU_TEST_3D_RCS_CONTEXT_REPLAY
#error "RCS prebuilt alternate payload requires CONTEXT_REPLAY"
#endif
#ifndef GPU_TEST_3D_RCS_CONTEXT_REPLAY_SIX_REQUESTS
#define GPU_TEST_3D_RCS_CONTEXT_REPLAY_SIX_REQUESTS 0
#endif
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_SIX_REQUESTS != 0 && \
    GPU_TEST_3D_RCS_CONTEXT_REPLAY_SIX_REQUESTS != 1
#error "GPU_TEST_3D_RCS_CONTEXT_REPLAY_SIX_REQUESTS must be 0 or 1"
#endif
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_SIX_REQUESTS && \
    !GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD
#error "RCS six requests require CONTEXT_REPLAY_PAYLOAD"
#endif
#ifndef GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS
#define GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS 0
#endif
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS != 0 && \
    GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS != 1
#error "GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS must be 0 or 1"
#endif
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS && \
    !GPU_TEST_3D_RCS_CONTEXT_REPLAY_SIX_REQUESTS
#error "RCS seven requests require CONTEXT_REPLAY_SIX_REQUESTS"
#endif
#ifndef GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS
#define GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS 0
#endif
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS != 0 && \
    GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS != 1
#error "GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS must be 0 or 1"
#endif
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS && \
    !GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS
#error "RCS eight requests require CONTEXT_REPLAY_SEVEN_REQUESTS"
#endif
#ifndef GPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS
#define GPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS 0
#endif
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS != 0 && \
    GPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS != 1
#error "GPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS must be 0 or 1"
#endif
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS && \
    !GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS
#error "RCS nine requests require CONTEXT_REPLAY_EIGHT_REQUESTS"
#endif
#ifndef GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS
#define GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS 0
#endif
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS != 0 && \
    GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS != 1
#error "GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS must be 0 or 1"
#endif
#if GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS && \
    !GPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS
#error "RCS twelve requests require CONTEXT_REPLAY_NINE_REQUESTS"
#endif
#ifndef GPU_TEST_3D_RCS_CONTEXT_STATUS_TEXT
#define GPU_TEST_3D_RCS_CONTEXT_STATUS_TEXT 0
#endif
#if GPU_TEST_3D_RCS_CONTEXT_STATUS_TEXT != 0 && GPU_TEST_3D_RCS_CONTEXT_STATUS_TEXT != 1
#error "GPU_TEST_3D_RCS_CONTEXT_STATUS_TEXT must be 0 or 1"
#endif
#if GPU_TEST_3D_RCS_CONTEXT_STATUS_TEXT && !GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS
#error "RCS context status text requires CONTEXT_REPLAY_EIGHT_REQUESTS"
#endif

#if defined(GPU_TEST_3D_RCS_TRIANGLE) && GPU_TEST_3D_RCS_TRIANGLE && \
    (!defined(GPU_TEST_3D_RCS_STORE_ENTRY) || !GPU_TEST_3D_RCS_STORE_ENTRY)
#error "RCS triangle experiment requires the dedicated RCS store entry"
#endif

#define I915_TKERNEL_3D_REGISTER_COUNT 12U
#define I915_TKERNEL_3D_TEST_WIDTH 64U
#define I915_TKERNEL_3D_TEST_HEIGHT 64U
#define I915_TKERNEL_3D_TEST_BACKGROUND 0xFF101010U
#define I915_TKERNEL_3D_TEST_COLOR 0xFFFF0000U
#define I915_TKERNEL_3D_TEST_COVERED_PIXELS 1128U
#define I915_TKERNEL_3D_ERR_MISMATCH (-8)

struct i915_tkernel_3d_snapshot {
    uint64_t generation;
    uint32_t vendor_id;
    uint32_t device_id;
    uint32_t register_count;
    struct {
        uint32_t offset;
        uint32_t value;
    } registers[I915_TKERNEL_3D_REGISTER_COUNT];
};

/* Read-only, task-context observations under the existing driver lock.
 * Requires an initialized 8086:46D2 display driver. Does not acquire forcewake,
 * reset RCS, or establish GPU ownership/readiness. On MMIO error a complete
 * raw snapshot is returned; on other errors the output remains unchanged.
 * Returns the existing driver/engine error codes. */
int i915_tkernel_3d_snapshot(struct i915_tkernel_3d_snapshot *snapshot);
int i915_tkernel_3d_diagnose(void);

#if defined(GPU_TEST_3D_RCS_STORE_ENTRY) && GPU_TEST_3D_RCS_STORE_ENTRY
/* Dedicated-machine experiment, built only by explicit opt-in. Requires
 * exclusive GPU assignment and the existing 8 MiB guest DMA carve-out.
 * Uses OS MapMemory to obtain a CPU alias before reset; CnvPhysicalAddr
 * verifies every page against guest GPA. Preserves OS mappings at 1 GiB.
 * GPU addresses remain guest GPA. From the MapMemory attempt, its outcome
 * and any mapping are retained until guest termination (lifecycle blocked),
 * including MapMemory or verification failure. Resets RCS,
 * uploads the store-only candidate, maps GGTT, submits exactly once, and
 * waits <=1000 ms/1001 polls for the token. No shaders or drawing.
 * From the first reset write, BOTH success and failure retain wake, GGTT
 * journal and lifecycle guard: token observation is NOT GPU retirement.
 * No in-guest retry, release, shutdown or RAM reuse; recover externally.
 * Candidate execution_permitted/dependency metadata are never modified.
 * With GPU_TEST_3D_RCS_TRIANGLE=1, instead uploads the fixed offline VS/PS,
 * partial draw-state batch, five additional pages and viewport12 PPGTT;
 * uploads clip vertices at the payload's source-page offset used by the VB.
 * The private RT uses BGRA8_UNORM (ARGB8888 CPU words), unlike the public
 * BGRX8 candidate, to define alpha for the unchanged 32-bit pixel oracle.
 * applies/readbacks ADL-N MOCS. Unreviewed bits retain stored values:
 * experimental, NOT complete GT initialization or production render support.
 * Establishes an initial URB partition before the verified transition.
 * Polls a 64-bit post-sync value, then invalidates/compares all 4096 pixels
 * against the exact CPU oracle. Never CPU-renders or falls back to store.
 * Enables VF/CL/SF/WM statistics in the private batch (VS already enabled).
 * Captures six stable 64-bit raw pipeline counters before/after submission,
 * not deltas across context restore; unavailable/unstable counters are errors.
 * Logs actual red/background/other pixel counts with the exact oracle.
 * Logs RGB and alpha-only mismatches separately; neither relaxes PASS.
 * Mirrors the three VS positions via stream output into unused scratch RAM,
 * with object preemption disabled by the Gen12 workaround. Leaves clipping,
 * shaders and rasterization unchanged. Verifies 48 captured bytes, all three
 * float4 positions (any order), and untouched trailing sentinels. Missing or
 * invalid capture is an error, even if the image matches; logs raw IEEE754.
 * Even pixel PASS does not release mappings/MOCS or establish retirement. */
/* GPU_TEST_3D_RCS_PRESENT=1 additionally copies the verified GPU image,
 * nearest-neighbor 8x, into the existing display draw buffer and starts HDMI.
 * Requires pixel, VS and counter checks to succeed. Retains RCS resources,
 * no retry or render fallback. Display latch/vblank is NOT visual proof.
 * Default offscreen/store-only behavior is unchanged.
 * GPU_TEST_3D_RCS_TRIANGLE_MSAA2_PRESENT=1 instead selects the MSAA2
 * diagnostic and copies its verified 512x512 resolved image 1:1. */
/* GPU_TEST_3D_RCS_TRIANGLE_COLOR_DISPLAY=1 is a dedicated BGRA8 varying-W
 * diagnostic: after a complete readback, it may display the GPU image despite
 * strict pixel-oracle mismatch, but never changes the oracle result. It holds
 * the image for 5000 ms, then presents opaque black. */
/* GPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=1 renders the BGRA8 varying-W
 * triangle with RCS directly to the locked hidden scanout surface. It maps the
 * verified GMS pages through a separate PPGTT window, presents for 5000 ms,
 * then presents opaque black after a successful full-surface RGB oracle.
 * One submission by default; TWO_FRAMES below is the bounded exception.
 * RCS resources remain retained. */
/* GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI=1 selects two disjoint constant-color
 * triangles in direct-scanout mode: six W=1 vertices in one triangle-list draw.
 * Checks per-pixel primary-channel coverage and black background, not RGB precision. */
/* GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES=1 requires MULTI and submits two
 * disjoint private frame sets once each. Frame 2 moves both triangles down
 * 64 pixels. Holds each for 5000 ms, retaining the final image and all backing;
 * no black clear, retry or retirement/reclamation claim. Target reuse requires
 * the separate SCANOUT_REUSE experiment below; otherwise no reuse occurs. */
/* With TWO_FRAMES, CSB_TRACE=1/CSB_TRACK=1 also bind both requests to their
 * context/token and require the observed schedule-in/out pair before display
 * or subsequent submission. This does not authorize scanout or backing reuse. */
/* GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE=1 adds one experimental third
 * frame on hidden surface A after displaying B across another frame boundary.
 * Requires TWO_FRAMES and CSB_TRACK; three private immutable contexts/backings,
 * positions 0/64/128 pixels down, 5000 ms each. Rechecks both old requests,
 * stable CSB/idle/fault, live display ownership and physical pages before
 * clearing/reusing A. No unmap, release or general reuse proof; a fourth
 * request requires the separate FOUR_FRAMES flag below. */
/* GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES=1 requires SCANOUT_REUSE and
 * extends only that experiment to A/B/A/B. Frame 4 moves down 192 pixels,
 * using fresh context/token 4 and dedicated backing uploaded before submit 1.
 * The same reuse gate checks all prior requests before reusing B once.
 * Four 5000 ms holds; no backing reuse or reclaim. More submissions require
 * the separate EIGHT_FRAMES flag below. */
/* GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES=1 requires FOUR_FRAMES and
 * extends only that experiment to eight A/B frames, with private context/token
 * IDs 1..8 and all backing uploaded before submit 1. The four positions repeat
 * twice, 5000 ms each. Every target reuse requires the same gate.
 * No context/backing reuse, CSB acknowledgement or reclaim. More requests
 * require the separate SIXTEEN_FRAMES flag below. */
/* GPU_TEST_3D_RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES=1 requires EIGHT_FRAMES and
 * extends only that experiment to sixteen A/B frames, with private context/token
 * IDs 1..16 and all backing uploaded before submit 1. The four positions repeat
 * four times, 5000 ms each. Every target reuse requires the same gate.
 * No seventeenth request, context/backing reuse, CSB acknowledgement or reclaim. */
/* GPU_TEST_3D_RCS_LRC_TRACE=1 requires FOUR_FRAMES with EIGHT_FRAMES=0.
 * After each checked CSB exit, reads the private LRC twice between stable
 * CSB/status/token checks and logs raw control/head/tail/start/ring-control.
 * Rejects unstable/unavailable values or mismatched bindings/layout.
 * Does not write LRC/ring/CSB or authorize context replay or reclamation.
 * Stable raw values are NOT proof of context-save completion or freshness. */
/* GPU_TEST_3D_RCS_CUBE=1 replaces the private triangle with the RAM cube
 * candidate: 18 float4 vertices, six triangles, fixed red silhouette.
 * Requires 288 captured bytes, 18 positions with multiplicity, trailing
 * sentinels, and exact 4096 pixels (768 red). One shot, reboot required;
 * With PRESENT, waits 5000 ms after the first verified display vblank, then
 * presents black and checks another vblank. Does not stop/release the GPU.
 * No animation, shading, retirement or resource reuse. */
/* GPU_TEST_3D_RCS_CUBE_COLORS=1 draws right/top/left faces red/green/blue
 * using three six-vertex draws in one submission. Checks all 4096 pixels,
 * including 256 pixels per face. The red RAM bundle remains unchanged. */
/* GPU_TEST_3D_RCS_CUBE_ROTATE=1 renders eight 64x64 frames to a 512x64 atlas
 * in one submission. Checks 144 captured vertices and every atlas pixel.
 * PRESENT plays the verified GPU frames at eight frames/second for five
 * turns, then clears black. No live RCS resubmission or resource reuse. */
/* GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS=1 submits two prebuilt, physically disjoint
 * contexts/rings/batches/VBs/RTs/completion pages/PPGTTs, each only once.
 * Second cube mirrors X; each requires capture + exact pixels. With PRESENT,
 * each is displayed for 5 seconds then cleared. No allocation/reuse after
 * first submit. Shared GT/MOCS/GGTT/HWSP/CSB remain retained until reboot.
 * First result/display failure prevents second submit. Idle observation
 * before the second submit is NOT retirement or permission to reclaim. */
/* GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS=1 extends the private pipeline to eight
 * individually submitted frames at different angles, context/token IDs 1..8.
 * All storage is uploaded before the first submit; each is used only once.
 * With PRESENT each verified frame is held 625 ms, no intervening clear;
 * only frame 8 clears black. Rendering/verification adds to the 5 s holds.
 * Any failure stops subsequent submissions. No retirement/reclaim claim. */
/* GPU_TEST_3D_RCS_CUBE_SMOOTH=1 selects 16 private directions instead of 8.
 * Holds alternate 312/313 ms, totaling 5000 ms plus processing time.
 * The verified 8-frame mode remains unchanged when this flag is zero. */
/* GPU_TEST_3D_RCS_CSB_TRACE=1 records raw CSB slots before submission one
 * and after each verified frame. In cube mode TRACE alone samples after hold;
 * TWO_FRAMES samples before each display latch.
 * TRACK waits for the event pair and consumes it before display/presentation.
 * The wait is bounded by 1000 ms and 1000 delays even if the clock stalls.
 * Two cache-invalidated samples must match, including the MMIO pointer.
 * The HWSP producer pointer is read before entries with a read barrier and
 * rechecked after entries. TRACK rechecks token/generation/mode/idle/fault
 * immediately before committing its event ledger.
 * The tracker performs no CSB acknowledgement, queue mutation or retirement.
 * Target reuse requires the separate SCANOUT_REUSE gate described above.
 * Matching samples do not prove atomicity, freshness or absence of overrun.
 * Logging adds latency. Any sampling error suppresses later submissions. */
/* CSB_TRACK additionally correlates one observed idle/context/idle pair per
 * verified private frame with the RAM queue ledger. A request is registered
 * before submit, binding its generation, descriptor, private completion page
 * and token. Capture/pixels and a fresh read of that token must pass before
 * its event pair can commit. Pending requests block further registration.
 * Unexpected slot changes or pointer distance stop later submissions.
 * No runtime hardware pointer update (as in Linux Gen12 consumption),
 * overrun-proof producer count, retirement or reuse permission is provided. */
/* GPU_TEST_3D_CUBE_DEMO=1 selects the above 16-direction TRACK experiment,
 * followed by 15 more turns replaying private context 16, tokens17..256.
 * Requires all previous request/event checks plus unchanged CSB and idle.
 * Restores that private 39-page image (including LRC/ring, zero completion,
 * background target and sentinel capture), updating the vertices each frame.
 * Shared mappings/HWSP stay intact. FORCE_RESTORE reloads head0/tail64;
 * a ring prefix invalidates VF and L3 read-only caches before the batch.
 * Original 16 request records stay retained after their presentation commits.
 * Two fixed replay slots each hold
 * one request and RAM queue epoch; tokens are request IDs, not slot/context IDs.
 * Before overwriting the oldest slot, validate both retained requests/epochs,
 * original records, sequential archive count, unchanged CSB and idle. Only a
 * capture/pixel/token/event-verified AND successfully presented/held request
 * may be summarized into the bounded archive count. Stale token lookup fails.
 * After request256, the count is238 and slots retain requests255/256. This discards
 * CPU history only, never GPU backing or retirement state. Errors stop reuse.
 * Replay capture/pixels/token/events must pass before its display and the
 * single final black clear. Requested holds total80000 ms plus processing.
 * The preset has a one-shot FRESH -> RUNNING -> COMPLETE_RETAINED,
 * STOPPED_RETAINED or ERROR_RETAINED state. After a terminal transition, registration, event
 * commit, replay preparation/upload/submit and presentation are rejected.
 * Result and last CSB-committed frame are fixed; the latter does not imply
 * presentation success. COMPLETE requires both final records presented and
 * the exact archive count. Errors retain acquired resources, possibly none
 * for early preparation failures; they never authorize reset or release.
 * Pre-attempt admission/lock failures leave FRESH. No asynchronous cancellation
 * or transition back to FRESH is provided. Legacy flag-only modes are unchanged.
 * Optional GPU_TEST_3D_CUBE_FAIL_BEFORE_32=1 requires the preset. It clears
 * only request30's CPU presented flag after successful presentation31, so
 * ordinary replay validation rejects request32 before upload/submit. Expected
 * result is ERROR_RETAINED at frame31, last image held, no black clear.
 * This is a CPU-check negative test, not a GPU hang/reset/fault experiment.
 * This is a bounded reuse experiment, NOT continuous execution,
 * general retirement or reclaim permission. No retry; backing stays pinned.
 * Individual legacy flags with CUBE_DEMO=0 retain their one-use behavior.
 * GPU_TEST_3D_CUBE_REPEAT_HIRES=1 selects the same retained-state protocol
 * with eight directions/contexts and 128 requests. Each private image has
 * 51 pages, including a contiguous 128x128 target (16 pages, pitch512).
 * Context8 is restored for requests9..128; 10 request slots retain the eight
 * originals and two replay records, with archive count118 at completion.
 * All 2097152 pixels and 2304 vertices are checked; HDMI scales each frame
 * 4x to512x512. Holds total80000 ms plus processing; final clear unchanged.
 * This opt-in does not enlarge the8 MiB DMA reservation or permit release. */
int i915_tkernel_3d_execute_rcs_store_once(void);
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API
struct i915_tkernel_3d_triangle_vertex {
    uint32_t x_q16_16;
    uint32_t y_q16_16;
    uint32_t z_q16_16;
    uint32_t rgb8;
};

struct i915_tkernel_3d_triangle_input {
    struct i915_tkernel_3d_triangle_vertex vertices[3];
};

/* GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME=1 selects a single 2x MSAA
 * triangle and verified 512x512 HDMI presentation. Coordinates retain the
 * 0..64 Q16.16 range, with one logical unit equal to eight physical pixels;
 * X and Y must be multiples of 32 (1/256 physical pixel). Depth testing is
 * disabled. Exact pixel/VS checks remain mandatory; arbitrary color rounding
 * may fail the ideal oracle, in which case the image is not presented.
 * The mode is experimental; only dedicated fixtures have been verified on
 * hardware, not arbitrary inputs. */
/* In GPU_TEST_3D_RCS_TRIANGLE_COLOR=2..8, this entry accepts only the fixed
 * (8,8), (56,8), (8,56) triangle with zero Z and RGB. The caller must
 * establish the dedicated DMA/GPU environment; the direct test checks PFE. */
int i915_tkernel_3d_draw_rcs_triangle_once(
    const struct i915_tkernel_3d_triangle_input *input);
#if GPU_TEST_3D_RCS_TRIANGLE_COLOR >= 2 && GPU_TEST_3D_RCS_TRIANGLE_COLOR <= 8
/* One 16x16 BGRA8 image, with ARGB words and tightly packed 64-byte rows.
 * UV values are signed normalized Q16.16, nearest/clamp-to-edge, LOD 0.
 * Geometry is the fixed texture-test triangle; W is 1 at each vertex.
 * Input must remain stable during the call. Shares the existing one-shot
 * admission; after admission no retry is allowed and acquired GPU resources
 * are retained. Interpolation near texel boundaries may differ from the CPU
 * oracle and stops presentation.
 * The caller must establish the dedicated DMA/GPU environment and perform
 * the same PFE preflight as the direct-test entry before driver init. */
struct i915_tkernel_3d_texture_input {
    uint32_t pixels[16U * 16U];
    int32_t uv_q16_16[3][2];
};
int i915_tkernel_3d_draw_textured_triangle_once(
    const struct i915_tkernel_3d_texture_input *input);
/* One tightly packed BGRA8 image with width and height in 1..64.
 * The entire structure must be readable and remain stable until this call
 * returns. The first width*height pixels are used; other words are ignored.
 * Alpha is preserved, not blended.
 * UV, geometry, admission and environment requirements are as above. */
struct i915_tkernel_3d_texture_image_input {
    uint32_t width;
    uint32_t height;
    uint32_t pixels[I915_TKERNEL_3D_TEXTURE_IMAGE_MAX_PIXELS];
    int32_t uv_q16_16[3][2];
};
int i915_tkernel_3d_draw_texture_image_once(
    const struct i915_tkernel_3d_texture_image_input *input);
#if I915_GPU_TEXTURE_MESH_TEST
#if I915_GPU_TEXTURE_MESH_LARGE_TEST
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_VERTICES 16371U
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_INDICES 16371U
#else
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_VERTICES 8178U
#define I915_TKERNEL_3D_TEXTURE_MESH_MAX_INDICES 8178U
#endif
/* Pixel-aligned logical XY in [0,64], Z in [0,1). Z must be constant
 * per triangle unless I915_GPU_TEXTURE_MESH_INTERPOLATED_DEPTH_TEST is enabled.
 * UV is signed Q16.16 and affine in screen space; W is 1.
 * The experimental interpolated-depth oracle uses 24-bit fixed-point depth;
 * closely spaced depths may differ from the GPU's D32_FLOAT comparison.
 * Input remains stable during the call.
 * The mesh and image are submitted once; GPU resources remain retained. */
struct i915_tkernel_3d_texture_mesh_vertex {
    uint32_t x_q16_16, y_q16_16, z_q16_16;
    int32_t u_q16_16, v_q16_16;
};
int i915_tkernel_3d_draw_texture_mesh_once(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *vertices, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count);
#if I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST
/* Two stable caller-owned vertex arrays share the same index list. The two
 * projected poses are checked before submission and alternate each frame. */
int i915_tkernel_3d_draw_texture_mesh_poses_once(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *vertices,
    const struct i915_tkernel_3d_texture_mesh_vertex *alternate, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count);
#if I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST
/* Five contiguous pose arrays, each containing vertex_count vertices, share
 * the same indices and must remain stable throughout the call. */
#define I915_TKERNEL_3D_TEXTURE_MESH_CAMERA_POSE_COUNT 5U
int i915_tkernel_3d_draw_texture_mesh_camera_once(
    const struct i915_tkernel_3d_texture_image_input *image,
    const struct i915_tkernel_3d_texture_mesh_vertex *poses, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count);
#endif
#endif
#endif
#endif
#if GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_PAIR
/* Exactly two consecutive input triangles. Shares the single-triangle one-shot
 * admission. Normally the second wins overlap. In runtime depth builds, each
 * triangle must have a constant, distinct Z in [0,1); the smaller Z wins. */
int i915_tkernel_3d_draw_rcs_triangle_pair_once(
    const struct i915_tkernel_3d_triangle_input triangles[2]);
#endif
#if GPU_TEST_3D_RCS_RUNTIME_CUBE
int i915_tkernel_3d_draw_runtime_cube_once(void);
#endif
#if GPU_TEST_3D_RCS_RUNTIME_MESH
#define I915_TKERNEL_3D_MESH_MAX_INDICES 36U
#define I915_TKERNEL_3D_MESH_MAX_VERTICES 36U
/* Zero-based triangle list, whole-pixel XY (1/8 logical unit), Z in [0,1).
 * In MESH_CLIP builds, XY carries signed Q16.16 in two's complement, in
 * [-64,128]. Clips to [0,64] before submission; at most 12 output triangles.
 * A mesh with no visible samples fails without consuming admission.
 * Reads caller-owned arrays during the call; shares one-shot admission. */
int i915_tkernel_3d_draw_indexed_mesh_once(
    const struct i915_tkernel_3d_triangle_vertex *vertices, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count);
#if GPU_TEST_3D_RCS_RUNTIME_MESH_CLIP
#include "i915_tkernel_3d_frame.h"

/* Camera-space integer coordinates in [-1000000,1000000]; positive Z is
 * visible. focal_pixels is 1..512, near_z is 1..1000000. Clips to z >=
 * near_z, projects around (256,256) to integer pixels in [-512,1024], then
 * uses the existing viewport clip and depth path. Each input triangle must
 * have one RGB color; perspective-correct varying color is not supported.
 * Input limits are 36 vertices / 36 indices, output limit is 12 triangles.
 * Caller-owned arrays must not change during the call. Shares the existing
 * one-shot admission; invalid or wholly invisible input fails before GPU use. */
int i915_tkernel_3d_draw_perspective_mesh_once(
    const struct i915_tkernel_3d_camera_vertex *vertices, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count,
    uint32_t focal_pixels, uint32_t near_z);
#if GPU_TEST_3D_RCS_CAMERA_MESH_ATLAS
/* Three poses, each producing exactly six triangles, are projected before
 * GPU access into separate 256x256 atlas tiles. One submission is verified
 * in full, then the three tiles are shown in sequence and cleared to black.
 * Input arrays must remain unchanged during the call. Resources are retained. */
int i915_tkernel_3d_draw_perspective_mesh_atlas_once(
    const struct i915_tkernel_3d_camera_vertex *const poses[3],
    uint32_t vertex_count, const uint16_t *indices, uint32_t index_count,
    uint32_t focal_pixels, uint32_t near_z);
#endif
#if GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES
/* Two caller-owned poses share the vertex count, indices, focal and near
 * plane. Arrays must remain unchanged during the call. Each pose must yield
 * the same nonzero number of clipped triangles (at most 12); both are
 * validated before GPU access. Each is submitted once with private backing.
 * The first is held for 5 seconds; the second is held for 5 seconds then
 * cleared to black. Failure stops subsequent work and retains resources;
 * a verified first image may remain visible if the second frame fails.
 * This mode rejects the single-frame runtime triangle and mesh entry points. */
int i915_tkernel_3d_draw_perspective_mesh_frames_once(
    const struct i915_tkernel_3d_camera_vertex *frame1,
    const struct i915_tkernel_3d_camera_vertex *frame2, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count,
    uint32_t focal_pixels, uint32_t near_z);
#if GPU_TEST_3D_RCS_CAMERA_STREAM_API
/* Experimental single-owner stream. Initialize the driver before begin.
 * Each draw validates and displays one camera-space mesh synchronously.
 * Do not mix with other GPU entry points or concurrent caller operations.
 * A failed submission is terminal; end displays black only after success.
 * Once DMA mapping is attempted, driver init/shutdown are blocked even on
 * failure. Backing remains retained until UserVM shutdown and external GPU
 * recovery. */
int i915_tkernel_3d_camera_stream_begin(void);
int i915_tkernel_3d_camera_stream_draw(
    const struct i915_tkernel_3d_camera_vertex *vertices, uint32_t vertex_count,
    const uint16_t *indices, uint32_t index_count,
    uint32_t focal_pixels, uint32_t near_z);
int i915_tkernel_3d_camera_stream_end(void);
#endif
#endif
#endif
#endif
#endif
#if GPU_TEST_3D_CONTEXT_TEST
enum i915_tkernel_3d_fixed_outcome {
    I915_TKERNEL_3D_FIXED_COMPLETE = 1,
    I915_TKERNEL_3D_FIXED_EXPECTED_STOP = 2,
    I915_TKERNEL_3D_FIXED_ERROR = 3
};

struct i915_tkernel_3d_fixed_result {
    enum i915_tkernel_3d_fixed_outcome outcome;
    int result;
    uint32_t verified_requests;
    uint32_t presented_requests;
};

struct i915_tkernel_3d_fixed_position {
    int32_t x_pixels;
    int32_t y_pixels;
};

/* Experimental synchronous task-context API, available only in presets 1/2.
 * Initializes the driver, starts the display, executes the fixed bounded
 * context sequence, verifies it and presents/holds its frames with CPU text.
 * Set the optional driver log callback before calling; do not initialize or
 * start the display separately. Caller must exclusively own GPU bring-up;
 * concurrent unrelated driver operations and callback reentry are unsupported.
 * One-shot admission is shared with execute_rcs_store_once and consumed before
 * initialization, including on early failure. Repeated/concurrent entry calls
 * are rejected before init/MMIO/scanout access, without touching retained state.
 * Returns the original result: 0 for normal twelve-request completion, -2 for
 * the preset2 expected-stop gate rejection, other failures unchanged.
 * -2 alone does not distinguish an expected rejection from an unexpected error;
 * validate the mode-specific log contract. No retry or success fallback.
 * Acquired GPU backing and uncertain execution ownership stay retained;
 * existing bounded pre-submit cleanup is unchanged. An outstanding scanout
 * token/lock may remain on post-submit error.
 * Even result0 permits neither restart/shutdown nor unmap/unpin/free.
 * External VM stop/GPU recovery remains mandatory. This entry has no geometry/
 * buffer inputs. No runtime mode switching, retirement or release is provided. */
int i915_tkernel_3d_draw_fixed_contexts_once(void);

/* Same bounded run with a common integer pixel offset for both triangles and
 * all twelve prebuilt requests. Each axis is limited to [-16,16], preserving
 * viewport margins, shape, colors and the separate CPU caption area.
 * Input must be aligned, caller-owned ordinary RAM, stable until copied.
 * NULL/unaligned/wrapping/out-of-range input is PARAM before admission or GPU
 * access; it does not publish/replace a report or consume the one-shot run.
 * Accepted input is copied before initialization; later caller changes cannot
 * change payloads. Admission is shared with both existing execution entries.
 * Existing no-argument entries keep zero offset and their original logs.
 * Caption Y+ and replay displacement logs remain relative to this base offset.
 * No caller pointer is retained, no GPU-time vertex rewrite or release added. */
int i915_tkernel_3d_draw_fixed_contexts_offset_once(
    const struct i915_tkernel_3d_fixed_position *position);

/* Copies the immutable CPU result of the first admitted run, through any
 * execution entry. Before completion (including during init), returns STATE
 * without changing output. Getter success is not drawing success: inspect
 * outcome/result. Invalid NULL, unaligned, wrapping or internal output is PARAM.
 * Output must be a caller-owned ordinary RAM object, not GPU/driver backing.
 * Counts record successful verification and successful present returns,
 * respectively; neither is a retirement fence or proof of visible output on a
 * failed present. Expected-stop classification requires the injected token
 * to be rejected by the original binding check, not merely result -2.
 * Early failure publishes ERROR with the original result, possibly zero counts.
 * Rejected/repeated execution calls never replace this result. This getter
 * uses CPU publication only: no driver lock, initialization, MMIO or cleanup.
 * Call from task context; callers must serialize writes to their output object. */
int i915_tkernel_3d_get_fixed_result(
    struct i915_tkernel_3d_fixed_result *result);
#endif
#if GPU_TEST_3D_CUBE_DEMO
/* Task-context callback after verified/event-consumed/presented/held frames
 * 1..255 (1..127 in REPEAT_HIRES) under the driver lock:
 * 0 continues, 1 stops, negative is an error.
 * Other positive values are invalid. Must not call driver/executor APIs,
 * modify GPU/ledger state, block, or perform GPU operations. Context remains
 * caller-owned for the synchronous call. NULL selects ordinary execution.
 * Stop returns 0, logs STOPPED_RETAINED and holds the last image (no clear).
 * The final frame (256, or128 in REPEAT_HIRES) completes normally,
 * including black clear, without a callback.
 * One-shot admission is shared with execute_rcs_store_once; no restart/release.
 * This is a cooperative boundary, not a concurrent cancellation API. */
typedef int (*i915_tkernel_3d_stop_check)(uint32_t completed_frame, void *context);
int i915_tkernel_3d_execute_rcs_store_with_stop(
    i915_tkernel_3d_stop_check check, void *context);
#endif
#endif

/* Task-context bounded GT + Render wake probe. Holds the driver lock across
 * acquisition, RCS snapshot, two firmware-status read passes, and reverse-order
 * release. Firmware reads cover GUC_STATUS, DMA_CTRL and Gen11+ HuC load info;
 * matching values are not proof of authentication, quiescence or ownership.
 * All-ones or changing firmware status is an error; wake cleanup still runs.
 * Does not reset/stop
 * RCS or submit commands. Existing request/ACK bit 0 refuses fresh acquisition.
 * Errors preserve recovery ownership until release is confirmed; init/shutdown,
 * BCS submission and engine probes are blocked while ownership is retained.
 * After a failed cleanup, call again to retry RELEASE ONLY: successful recovery
 * returns ERR_STATE so it cannot be mistaken for a completed fresh probe.
 * Shared recovery also restores retained STOP/prefetch changes from the RCS
 * stop probe, or waits for a retained RCS TLB request without reissuing it,
 * before releasing either wake domain. A destructive reset latch forbids
 * all in-guest recovery.
 * External reset/VM termination must not race with this API.
 * Success confirms wake handshake only, NOT RCS readiness/GT initialization. */
int i915_tkernel_3d_diagnose_forcewake(void);

/* RCS stop/restore probe using the same wake/recovery owner.
 * Requires stable GuC-in-reset, DMA stopped, unconfigured idle RCS and no fault.
 * Writes only masked STOP_RING and prefetch-disable bits, then restores them
 * before releasing wake. Does NOT reset RCS, modify mappings or submit commands.
 * Failed restoration retains both wake domains and blocks other engine use.
 * Either this API or diagnose_forcewake retries RESTORATION/RELEASE ONLY after
 * failure; recovery success returns ERR_STATE, never a fresh probe success.
 * Success is not proof of exclusive GT ownership, retirement or GT readiness.
 * Requires exclusive GPU passthrough with no external host/firmware controller.
 * Diagnostic entry gates execution with GPU_TEST_ENABLE_RCS_STOP_PROBE. */
int i915_tkernel_3d_diagnose_rcs_stop(void);

/* Destructive startup step for 8086:46D2 RCS ONLY, before display start.
 * Requires all stop-probe preconditions, no pending GDRST or retained engine
 * state. Requests ready-for-reset, resets render domain (0x941C bit 1) twice,
 * settles, cancels request, verifies idle/unconfigured conditions and releases
 * wake. No mappings, context upload, MOCS/PAT, or command execution.
 * Failure from the first reset request through final wake release permanently
 * latches the existing engine reset recovery guard for this program lifetime:
 * NO in-guest retries/rollback/wake release, use ServiceVM GPU recovery and
 * restart the guest. Other 3D wake/stop APIs also refuse recovery attempts.
 * Does not establish full GT initialization or memory ownership.
 * Diagnostic call is gated by GPU_TEST_ENABLE_RCS_STARTUP_RESET. */
int i915_tkernel_3d_startup_reset_rcs(void);

/* ADL-N diagnostic only: idle/unconfigured RCS, no firmware/reset/pending
 * invalidate. Acquires GT + Render wake; writes RCS0 invalidate and OA
 * workaround, waits <=4 ms/5 reads for RCS bit 0 to clear, then releases wake.
 * No PTE changes, memory accesses, command submission or full GT barrier.
 * OA readback posts the workaround write, NOT proof of OA completion.
 * Unconfirmed completion retains wake/lifecycle protection. Later wake/stop/
 * TLB calls in the SAME generation only wait for the prior request and
 * release wake (returning ERR_STATE on recovery), never reissue or claim PASS.
 * Startup reset uses the same recovery path while display is stopped.
 * A destructive-reset recovery latch still prohibits all recovery in guest. */
int i915_tkernel_3d_diagnose_rcs_tlb(void);

/* PTE profile is from the unchanged target journal: zero / invalid nonzero /
 * valid system / valid local are disjoint. Raw runs are consecutive identical
 * 64-bit values, not necessarily contiguous physical mappings. First-raw count
 * includes nonconsecutive matches. System min/max are page BASE addresses,
 * both zero if no valid system PTE; not evidence of allocated/backed memory.
 * zero_spans_at_least_8m covers the full GGTT scan, excludes target and scanout,
 * and describes raw-zero spans only (never reclaimable scratch mappings). */
struct i915_tkernel_3d_memory_observation {
    uint64_t generation;
    uint32_t external_references;
    uint32_t target_zero_pages;
    uint32_t blockers;
    uint32_t execution_permitted;
    uint32_t target_invalid_nonzero_pages;
    uint32_t target_system_pages;
    uint32_t target_local_pages;
    uint32_t target_raw_runs;
    uint32_t target_longest_raw_run;
    uint32_t target_first_raw_pages;
    uint32_t zero_spans_at_least_8m;
    uint64_t target_first_raw_pte;
    uint64_t target_system_physical_min;
    uint64_t target_system_physical_max;
    uint64_t dsm_base;
    uint64_t dsm_bytes;
    uint64_t dsm_reserved_base;
    uint32_t target_dsm_pages;
    uint32_t target_dsm_reserved_pages;
    uint32_t target_scanout_pages;
    uint32_t target_dma_pages;
    uint32_t target_dsm_linear_pages;
    uint32_t target_system_contiguous_pairs;
};

/* Read-only startup audit of the canonical 8 MiB DMA/GGTT candidate, before
 * display/BCS mapping. Reuses full-table reference scan and temporary journal.
 * No wake/PTE/backing-memory writes, allocation, staging or ownership claim.
 * Returns 0 for a complete observation, INCLUDING blocked candidates; inspect
 * blockers (existing engine NEEDS and BLOCKED flags), never permission.
 * OWNER/INTERNAL_EXCLUSIONS/GT_INIT remain unverified, execution_permitted=0.
 * Output unchanged on error. Captured journal is discarded only after matching
 * readback; cleanup failure retains lifecycle protection, no forced discard.
 * DSM bounds are decoded with the existing helper and rechecked after scan.
 * DSM counters cover valid SYSTEM PTEs only; reserved/scanout counts are
 * overlapping subsets. Linear matches compare physical page base with
 * DSM base + corresponding aperture (within DSM), ignoring PTE attributes.
 * Contiguous pairs require adjacent valid system PTEs 4 KiB apart, not equal
 * attributes. None of these observations identify a mapping's creator/owner.
 * Caller must exclude external GPU controllers; scans are not atomic. */
int i915_tkernel_3d_observe_rcs_memory(
    struct i915_tkernel_3d_memory_observation *observation);
int i915_tkernel_3d_diagnose_rcs_memory(void);

#define I915_TKERNEL_3D_RCS_STATE_DWORDS 1024U
#define I915_TKERNEL_3D_RCS_CONTEXT_BYTES (14U * 4096U)
#define I915_TKERNEL_3D_RCS_CAPACITY 65536U
#define I915_TKERNEL_3D_SMOKE_TOKEN 0x33444352U
#define I915_TKERNEL_3D_NEEDS_OWNERSHIP 1U
#define I915_TKERNEL_3D_NEEDS_GT_INIT 2U
#define I915_TKERNEL_3D_NEEDS_WORKAROUNDS 4U
#define I915_TKERNEL_3D_NEEDS_UPLOAD_SYNC 8U
#define I915_TKERNEL_3D_NEEDS_DESCRIPTOR_CSB 16U
#define I915_TKERNEL_3D_NEEDS_RETIREMENT 32U
#define I915_TKERNEL_3D_RCS_CONTEXT_ID_MAX 2046U
#define I915_TKERNEL_3D_RCS_CONTEXT_ID_WORDS \
    ((I915_TKERNEL_3D_RCS_CONTEXT_ID_MAX + 31U) / 32U)
#define I915_TKERNEL_3D_RCS_HWSP_SOURCE_UNKNOWN 0U
#define I915_TKERNEL_3D_RCS_HWSP_SOURCE_GPU 1U
#define I915_TKERNEL_3D_RCS_HWSP_SOURCE_SOFTWARE_MARKER 2U

/* RAM-only ADL-N Gen12 RCS candidate, NOT executable or uploadable. Context
 * control inhibits restore; unknown register values remain zero with their
 * known_values bits CLEAR. Metadata always preserves all missing dependencies
 * and execution_permitted=0. The 14-page HW context includes PPHWSP; a separate
 * workaround page is reserved after it inside the 64 KiB context capacity.
 * state[] is page 1 only, NOT the whole context allocation.
 *
 * Batch: PPGTT MI_STORE_DWORD_IMM(token), BATCH_BUFFER_END, padding.
 * Ring: PPGTT BATCH_BUFFER_START, NOOP padding; no BATCH_BUFFER_END in ring.
 * A token proves at most that the store executed: NOT context retirement,
 * shader execution, 3D rendering or permission to reclaim GPU memory. */
struct i915_tkernel_3d_rcs_smoke {
    uint64_t generation;
    uint32_t context_aperture;
    uint32_t context_bytes;
    uint32_t workaround_aperture;
    uint32_t ring_aperture;
    uint32_t ring_tail;
    uint32_t batch_address;
    uint32_t completion_address;
    uint32_t vertex_buffer_address;
    uint32_t vertex_payload_bytes;
    uint32_t vertex_payload_rendered;
    uint32_t render_target_address;
    uint32_t render_target_width;
    uint32_t render_target_height;
    uint32_t render_target_pitch;
    uint32_t render_target_bytes;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    uint32_t state[I915_TKERNEL_3D_RCS_STATE_DWORDS];
    uint32_t known_values[I915_TKERNEL_3D_RCS_STATE_DWORDS / 32U];
    uint32_t ring[8];
    uint32_t batch[8];
};

/* Requires canonical existing DMA layout at an 8 MiB-aligned, 32-bit aperture,
 * 64 KiB context, canonical seven table pages at the carve-out end, and EXACTLY
 * seven sparse PPGTT pages: batch, first source (float4 triangle vertices),
 * completion, and four 64x64 XRGB8888 target pages. No allocation,
 * backing-memory access, MMIO, descriptor generation or upload is performed.
 * The vertex payload is staged but not referenced by the store-token-only
 * batch; the render-target candidate is mapped but not rendered. Input
 * generation is a label, not proof of hardware lifetime/ownership. Inputs
 * stable and output disjoint; invalid inputs leave output unchanged. */
int i915_tkernel_3d_build_rcs_smoke(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    struct i915_tkernel_3d_rcs_smoke *image);
int i915_tkernel_3d_verify_rcs_smoke(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_tkernel_3d_rcs_smoke *image);

/* RAM-only allocation ledger for RCS descriptor candidates. Caller serializes
 * access and starts with a zero-initialized object. IDs are monotonic within
 * this ledger; there is deliberately no release/reset API because retirement
 * and reset recovery are unresolved. Reinitialization is rejected once active.
 * This is not a hardware reservation, proof of global uniqueness, or runtime
 * engine state. */
struct i915_tkernel_3d_rcs_context_id_pool {
    uint64_t generation;
    uint32_t allocated_count;
    uint32_t allocated_mask[I915_TKERNEL_3D_RCS_CONTEXT_ID_WORDS];
};
int i915_tkernel_3d_init_rcs_context_id_pool(uint64_t generation,
    struct i915_tkernel_3d_rcs_context_id_pool *pool);
int i915_tkernel_3d_verify_rcs_context_id_pool(uint64_t generation,
    const struct i915_tkernel_3d_rcs_context_id_pool *pool);
int i915_tkernel_3d_allocate_rcs_context_id(uint64_t generation,
    struct i915_tkernel_3d_rcs_context_id_pool *pool, uint32_t *context_id);

/* RAM-only Gen12 RCS descriptor candidate. The caller-supplied software ID
 * must be 1..2046 (0x7FF is the Gen12 idle sentinel), but this function
 * does not establish hardware/global uniqueness or lifetime. The RCS-only
 * RAM ledger above can prevent duplicates within one caller-managed ledger.
 * descriptor is the Linux lrc_descriptor() base (valid, privileged, 64-bit
 * addressing); per-submit FORCE_RESTORE is intentionally not included.
 * It is not a CSB entry or general submission permission. Dependencies remain
 * missing and execution_permitted=0. Only the opt-in store-once experiment
 * uses it for provisional hardware submission, adding FORCE_RESTORE there.
 * Inputs stable, output disjoint; this builder has no MMIO or upload. */
struct i915_tkernel_3d_rcs_descriptor {
    uint64_t generation;
    uint64_t descriptor;
    uint32_t context_aperture;
    uint32_t software_context_id;
    uint32_t engine_class;
    uint32_t engine_instance;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_descriptor(uint64_t generation,
    uint32_t software_context_id,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_tkernel_3d_rcs_smoke *smoke,
    struct i915_tkernel_3d_rcs_descriptor *descriptor);
int i915_tkernel_3d_verify_rcs_descriptor(uint64_t generation,
    uint32_t software_context_id,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_tkernel_3d_rcs_smoke *smoke,
    const struct i915_tkernel_3d_rcs_descriptor *descriptor);
/* Atomically consumes the next ID in the caller-serialized RAM ledger and
 * builds its descriptor. Pool and output are committed only after all inputs
 * validate; outputs and inputs must be disjoint. No hardware interaction. */
int i915_tkernel_3d_allocate_rcs_descriptor(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_tkernel_3d_rcs_smoke *smoke,
    struct i915_tkernel_3d_rcs_context_id_pool *pool,
    struct i915_tkernel_3d_rcs_descriptor *descriptor);
/* Verify descriptor encoding and that its ID is marked allocated in pool.
 * This proves only bookkeeping membership, not descriptor uniqueness,
 * hardware registration, submission, retirement, or lifetime. */
int i915_tkernel_3d_verify_allocated_rcs_descriptor(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_tkernel_3d_rcs_smoke *smoke,
    const struct i915_tkernel_3d_rcs_context_id_pool *pool,
    const struct i915_tkernel_3d_rcs_descriptor *descriptor);

/* Parse a RAM CSB snapshot with the Gen12 decoder, then require every event to
 * identify RCS0 and every non-idle context ID to be allocated in the RCS
 * ledger. Adds the unresolved port-ID-binding dependency. This does not apply
 * queue transitions, inspect hardware/IRQ state, or retire contexts. */
int i915_tkernel_3d_parse_rcs_csb_batch(uint64_t generation,
    const struct i915_gpu_engine_csb_batch *batch,
    const struct i915_tkernel_3d_rcs_context_id_pool *pool,
    struct i915_gpu_engine_csb_result *result);

/* RAM-only RCS0 software queue snapshot. CSB schedule-out IDs are retained in
 * a bitset and cannot reenter a queue; this is not request retirement. */
struct i915_tkernel_3d_rcs_csb_ports {
    uint64_t generation;
    uint32_t active_count;
    uint32_t pending_count;
    uint32_t schedule_out_count;
    uint32_t active_context_ids[I915_GPU_ENGINE_CSB_MAX_PORTS];
    uint32_t pending_context_ids[I915_GPU_ENGINE_CSB_MAX_PORTS];
    uint32_t schedule_out_mask[I915_TKERNEL_3D_RCS_CONTEXT_ID_WORDS];
};
int i915_tkernel_3d_init_rcs_csb_ports(uint64_t generation,
    struct i915_tkernel_3d_rcs_csb_ports *ports);
int i915_tkernel_3d_verify_rcs_csb_ports(uint64_t generation,
    const struct i915_tkernel_3d_rcs_context_id_pool *pool,
    const struct i915_tkernel_3d_rcs_csb_ports *ports);
/* Decode and apply one snapshot batch atomically to the caller's RAM queue
 * model. Both outputs stay unchanged on any error. No live hardware, IRQ,
 * descriptor lookup, or completion/retirement proof is performed. */
int i915_tkernel_3d_process_rcs_csb_batch(uint64_t generation,
    const struct i915_gpu_engine_csb_batch *batch,
    const struct i915_tkernel_3d_rcs_context_id_pool *pool,
    struct i915_tkernel_3d_rcs_csb_ports *ports,
    struct i915_gpu_engine_csb_result *result);

/* RAM-only correlation of caller-supplied request/timeline labels, an
 * observed seqno/source label, and the CSB schedule-out ledger. A GPU source
 * label is caller-asserted, not authenticated. Uses i915's wrap-aware seqno
 * comparison. Boolean inputs must be 0 or 1; request_error_known=0 requires
 * request_error=0, otherwise request_error must be nonpositive. A consistent
 * observation is not request retirement or permission to reuse context or
 * backing memory. Seqno ordering requires an externally bounded live window
 * smaller than 2^31; equality (including zero) does not prove a fresh GPU
 * write. This function performs no HWSP read, cache synchronization, or
 * per-request provenance check. */
struct i915_tkernel_3d_rcs_completion_observation {
    uint64_t generation;
    uint64_t fence_context;
    uint32_t software_context_id;
    uint32_t fence_seqno;
    uint32_t observed_hwsp_seqno;
    uint32_t hwsp_source;
    uint32_t submit_fence_signaled;
    uint32_t request_fence_signaled;
    uint32_t reset_or_error_observed;
    uint32_t timeline_predecessors_retired;
    int32_t request_error;
    uint32_t request_error_known;
    uint32_t seqno_comparison_passed;
    uint32_t fence_seqno_reached;
    uint32_t csb_schedule_out_seen;
    uint32_t observation_consistent;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    uint32_t reclaim_permitted;
};
int i915_tkernel_3d_evaluate_rcs_completion_observation(
    uint64_t generation, uint32_t software_context_id,
    uint64_t fence_context, uint32_t fence_seqno,
    uint32_t observed_hwsp_seqno, uint32_t hwsp_source,
    uint32_t submit_fence_signaled, uint32_t request_fence_signaled,
    uint32_t reset_or_error_observed,
    uint32_t timeline_predecessors_retired,
    uint32_t request_error_known, int32_t request_error,
    const struct i915_tkernel_3d_rcs_context_id_pool *pool,
    const struct i915_tkernel_3d_rcs_csb_ports *ports,
    struct i915_tkernel_3d_rcs_completion_observation *observation);

/* RAM-only RCS GGTT target, NOT a transaction or permission to apply.
 * Requires a verified smoke candidate and canonical DMA/PPGTT inputs.
 * Maps exactly 20 pages: status 1, hardware context 14, workaround 1, ring 4.
 * All other entries are zero, including context spare capacity, guards,
 * batch/source/destination and PPGTT tables (PPGTT mappings are separate).
 * Does not preserve existing PTEs: applying would require a separate original
 * journal, exclusive ownership, quiescence and synchronized restoration.
 * All inputs/output disjoint; build output unchanged on error. */
int i915_tkernel_3d_build_rcs_ggtt(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_tkernel_3d_rcs_smoke *smoke,
    struct i915_gpu_engine_ggtt_image *image);
int i915_tkernel_3d_verify_rcs_ggtt(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_tkernel_3d_rcs_smoke *smoke,
    const struct i915_gpu_engine_ggtt_image *image);

#define I915_TKERNEL_3D_RCS_RENDER_TARGET_WIDTH 64U
#define I915_TKERNEL_3D_RCS_RENDER_TARGET_HEIGHT 64U
#define I915_TKERNEL_3D_RCS_RENDER_TARGET_BYTES_PER_PIXEL 4U
#define I915_TKERNEL_3D_RCS_RENDER_TARGET_PITCH \
    (I915_TKERNEL_3D_RCS_RENDER_TARGET_WIDTH * \
     I915_TKERNEL_3D_RCS_RENDER_TARGET_BYTES_PER_PIXEL)
#define I915_TKERNEL_3D_RCS_RENDER_TARGET_BYTES \
    (I915_TKERNEL_3D_RCS_RENDER_TARGET_PITCH * \
     I915_TKERNEL_3D_RCS_RENDER_TARGET_HEIGHT)
#define I915_TKERNEL_3D_RCS_RENDER_TARGET_PAGES \
    (I915_TKERNEL_3D_RCS_RENDER_TARGET_BYTES / 4096U)
#define I915_TKERNEL_3D_HIRES_WIDTH 512U
#define I915_TKERNEL_3D_HIRES_HEIGHT 512U
#define I915_TKERNEL_3D_HIRES_PITCH \
    (I915_TKERNEL_3D_HIRES_WIDTH * I915_TKERNEL_3D_RCS_RENDER_TARGET_BYTES_PER_PIXEL)
#define I915_TKERNEL_3D_HIRES_BYTES \
    (I915_TKERNEL_3D_HIRES_PITCH * I915_TKERNEL_3D_HIRES_HEIGHT)

/* Gen12.0 ADL-N host layout for a 2x BGRA8 TileYS source and a linear
 * single-sample resolve target. TileYS uses 64 KiB tiles; the source has
 * 2048-byte pitch, 512 array-pitch rows and QPitch 128 (in 4-row units).
 * The source is placed in block 4 after its first page and aligned to 64 KiB;
 * the resolve target starts in block 5 after the completion page. RAM-only:
 * no ISL surface-state encoding, mapping, clear/upload, allocation or ownership
 * proof. All dependencies remain and execution is disabled. */
struct i915_tkernel_3d_rcs_msaa2_layout {
    uint32_t source_offset;
    uint32_t source_address;
    uint64_t source_physical;
    uint32_t source_bytes;
    uint32_t source_pitch;
    uint32_t source_array_pitch_rows;
    uint32_t source_qpitch;
    uint32_t source_page_count;
    uint32_t resolve_offset;
    uint32_t resolve_address;
    uint64_t resolve_physical;
    uint32_t resolve_bytes;
    uint32_t resolve_pitch;
    uint32_t resolve_page_count;
    uint32_t width;
    uint32_t height;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_msaa2_layout(
    const struct i915_gpu_engine_memory_plan *memory,
    struct i915_tkernel_3d_rcs_msaa2_layout *layout);
int i915_tkernel_3d_verify_rcs_msaa2_layout(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_msaa2_layout *layout);

/* RAM-only separation/layout contract. The first page in the destination
 * block remains the smoke completion-token page; the 64x64 XRGB8888 candidate
 * starts on the following page. This is not a surface-state packer, allocator,
 * PPGTT mapping, clear/upload operation or proof that the region is owned. */
struct i915_tkernel_3d_rcs_render_target {
    uint32_t completion_address;
    uint32_t target_address;
    uint64_t target_physical;
    uint32_t width;
    uint32_t height;
    uint32_t pitch;
    uint32_t bytes;
    uint32_t page_count;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_render_target(
    const struct i915_gpu_engine_memory_plan *memory,
    struct i915_tkernel_3d_rcs_render_target *layout);
int i915_tkernel_3d_verify_rcs_render_target(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_render_target *layout);

/* Single-request RAM-only binding with partial Gen12 PIPE_CONTROL fields,
 * NOT an executable/uploadable command, mapping or HWSP.
 * Uses the existing completion-page base in PPGTT, alternatively to the
 * smoke token (never concurrently). initial_seqno=seqno-1 modulo 2^32
 * avoids an initially reached value, but proves neither freshness nor safe
 * reuse. Fixed 3D render pipeline only, not compute or blitter; ADL-N compute
 * post-sync needs a separate preceding CS-stall command (Wa_14014966230).
 * RT + tile flush, CS stall and immediate seqno write are candidates,
 * not a complete synchronization/workaround contract. The 64-bit immediate
 * writes seqno followed by a zero dword; reserve both dwords together.
 * No memory initialization/read, upload, cache sync or reservation.
 * Labels are caller-supplied; an allocated context ID is only RAM-verified.
 * Inputs stable, output disjoint; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_completion_binding {
    uint64_t generation;
    uint64_t fence_context;
    uint32_t software_context_id;
    uint32_t fence_seqno;
    uint32_t initial_seqno;
    uint32_t completion_address;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    uint32_t reclaim_permitted;
    uint32_t post_sync_words[6];
    uint32_t post_sync_known_bits[6];
    /* Mesa Gen12 render batch-end ISP disable, before fence and batch end.
     * Coupled to constants re-emission next batch; no post-sync write. */
    uint32_t end_state_words[6];
    uint32_t end_state_known_bits[6];
};
int i915_tkernel_3d_build_rcs_completion_binding(
    uint64_t generation, uint32_t software_context_id,
    uint64_t fence_context, uint32_t fence_seqno,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_context_id_pool *pool,
    struct i915_tkernel_3d_rcs_completion_binding *binding);
int i915_tkernel_3d_verify_rcs_completion_binding(
    uint64_t generation, uint32_t software_context_id,
    uint64_t fence_context, uint32_t fence_seqno,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_context_id_pool *pool,
    const struct i915_tkernel_3d_rcs_completion_binding *binding);

/* Exact 64-bit slot-value correlation against a verified binding, NOT the
 * wrap-aware PPHWSP timeline test. Initial value is zero-extended initial_seqno.
 * The caller supplies a stable snapshot; no atomic read, cache synchronization,
 * source authentication, freshness, completion or retirement is established.
 * Value matches are diagnostic only. Inputs stable, output disjoint; errors
 * leave output unchanged. */
struct i915_tkernel_3d_rcs_completion_slot_observation {
    uint64_t observed_value;
    uint32_t initial_value_matches;
    uint32_t post_sync_value_matches;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    uint32_t reclaim_permitted;
};
int i915_tkernel_3d_evaluate_rcs_completion_slot(
    uint64_t generation, uint32_t software_context_id,
    uint64_t fence_context, uint32_t fence_seqno,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_context_id_pool *pool,
    const struct i915_tkernel_3d_rcs_completion_binding *binding,
    uint64_t observed_value,
    struct i915_tkernel_3d_rcs_completion_slot_observation *observation);

#define I915_TKERNEL_3D_RCS_SURFACE_DWORDS 16U

/* Fixed single-triangle texture test data, in RAM only. Vertex attributes
 * are clip position followed by UV as float4 bit patterns. The oracle assumes
 * a 512x512 target, single-sample top-left rasterization and nearest sampling.
 * These helpers do not establish GPU execution or memory safety. */
struct i915_tkernel_3d_rcs_texture_test_data {
    uint32_t vertices[24];
    uint32_t texture_page[1024];
};
int i915_tkernel_3d_build_rcs_texture_test_data(
    struct i915_tkernel_3d_rcs_texture_test_data *data);
int i915_tkernel_3d_rcs_texture_test_pixel(
    uint32_t x, uint32_t y, uint32_t *pixel);

/* Partial RAM-only Gen12 nearest/clamp sampler candidate, not executable. */
struct i915_tkernel_3d_rcs_texture_sampler_fields {
    uint32_t words[4];
    uint32_t known_bits[4];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_texture_sampler_fields(
    struct i915_tkernel_3d_rcs_texture_sampler_fields *fields);
int i915_tkernel_3d_verify_rcs_texture_sampler_fields(
    const struct i915_tkernel_3d_rcs_texture_sampler_fields *fields);

/* Single-draw RAM-only texture worksheet: a 16x16 BGRA8 image with 64-byte
 * pitch in one 4 KiB page. The proposed mapping is checked only against the
 * supplied PPGTT request and its RAM image. The opt-in upper texture probe
 * uses a different physical offset from the GPU virtual offset. Other contexts, GGTT,
 * allocation ownership and CPU/GPU synchronization are NOT checked. It must
 * not be uploaded or executed. Inputs and outputs must remain disjoint and
 * stable. Both outputs are unchanged on error. */
struct i915_tkernel_3d_rcs_texture_layout {
    uint64_t physical_address;
    uint64_t virtual_address;
    uint32_t offset; /* byte offset of the physical texture in the DMA candidate */
    uint32_t width;
    uint32_t height;
    uint32_t pitch;
    uint32_t image_bytes;
    uint32_t page_bytes; /* page-aligned texture allocation size */
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_texture_request(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *base,
    const struct i915_gpu_engine_ppgtt_image *base_image,
    struct i915_gpu_engine_ppgtt_request *texture_request,
    struct i915_tkernel_3d_rcs_texture_layout *layout);
int i915_tkernel_3d_verify_rcs_texture_request(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *base,
    const struct i915_gpu_engine_ppgtt_image *base_image,
    const struct i915_gpu_engine_ppgtt_request *texture_request,
    const struct i915_tkernel_3d_rcs_texture_layout *layout);

/* Partial Gen12.0 surface fields in ordinary RAM, NOT a complete surface state.
 * B8G8R8X8_UNORM, linear 2D geometry and PPGTT address come from the canonical
 * target layout. Fixed profile: one layer, one mip level, one sample, no
 * depth/stencil, no auxiliary/compression/fast clear, zero view offsets and
 * auxiliary allocation disabled (HALIGN/VALIGN_4), compact QPitch=64 rows,
 * identity render-target channel selection (RGBA), non-robust single-layer
 * view (SurfaceArray=0 per ADL Wa_1806565034), and unprotected UC MOCS
 * from the existing ADL-N table candidate (index 3, field value 6).
 * Render cache is write-only, coherency is GPU (not IA), minimum LOD clamp
 * is zero, and cube-face enable bits follow ISL (all set, still a 2D type).
 * Base mip, rotation, DecompressInL3, auxiliary pitch/QPitch and compression
 * mode are zero for the fixed base-level-zero, RGB AUX_NONE ISL profile.
 * The overlapping UV-plane interpretations are NOT separate known fields.
 * This does not apply/read back MOCS tables or synchronize GPU memory.
 * This is a layout/policy choice,
 * not a validated ISL surface or proof of rendering support. known_bits marks
 * only resolved fields; all other bits stay zero and MUST NOT be interpreted
 * as valid defaults. Unmarked fields remain unresolved. No staging, binding table,
 * allocation, upload or hardware access. All execution dependencies remain.
 * Inputs stable and disjoint; invalid inputs leave output unchanged. */
struct i915_tkernel_3d_rcs_surface_fields {
    uint32_t words[I915_TKERNEL_3D_RCS_SURFACE_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_SURFACE_DWORDS];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_surface_fields(
    const struct i915_gpu_engine_memory_plan *memory,
    struct i915_tkernel_3d_rcs_surface_fields *fields);
int i915_tkernel_3d_verify_rcs_surface_fields(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_surface_fields *fields);

/* Partial RAM-only sampled BGRA8 surface for the verified texture worksheet.
 * The underlying mapping, memory ownership, cache policy and upload remain
 * unproven; unmarked bits are not usable defaults and execution stays gated.
 * All inputs and output must be stable and disjoint. Output unchanged on error. */
int i915_tkernel_3d_build_rcs_texture_surface_fields(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *base,
    const struct i915_gpu_engine_ppgtt_image *base_image,
    const struct i915_gpu_engine_ppgtt_request *texture_request,
    const struct i915_tkernel_3d_rcs_texture_layout *layout,
    struct i915_tkernel_3d_rcs_surface_fields *fields);
int i915_tkernel_3d_verify_rcs_texture_surface_fields(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *base,
    const struct i915_gpu_engine_ppgtt_image *base_image,
    const struct i915_gpu_engine_ppgtt_request *texture_request,
    const struct i915_tkernel_3d_rcs_texture_layout *layout,
    const struct i915_tkernel_3d_rcs_surface_fields *fields);

/* Paired RAM-only Gen12 surface candidates for 2x TileYS rendering and
 * single-sample linear resolve. The source and resolve fields share the
 * BGRA8 format and existing MOCS policy, using the 512x512 layout.
 * Unresolved XML fields remain unmarked; neither surface is uploadable or
 * executable, and all external dependencies remain. */
struct i915_tkernel_3d_rcs_msaa2_surface_fields {
    struct i915_tkernel_3d_rcs_surface_fields source;
    struct i915_tkernel_3d_rcs_surface_fields resolve;
};
int i915_tkernel_3d_build_rcs_msaa2_surface_fields(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_msaa2_layout *layout,
    struct i915_tkernel_3d_rcs_msaa2_surface_fields *fields);
int i915_tkernel_3d_verify_rcs_msaa2_surface_fields(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_msaa2_layout *layout,
    const struct i915_tkernel_3d_rcs_msaa2_surface_fields *fields);

#define I915_TKERNEL_3D_RCS_VS_DWORDS 9U
#define I915_TKERNEL_3D_RCS_PS_DWORDS 12U
#define I915_TKERNEL_3D_RCS_PS_EXTRA_DWORDS 2U

/* Versions 2 and 3 are Mesa 24.3.0 ADL-N offline profiles. Version 2 uses
 * one float4 position input and constant-red PS; version 3 adds a float4
 * color input, one COL0 VUE varying and interpolated-color PS (perspective
 * pixel barycentrics=1, or noperspective pixel barycentrics=8).
 * Generated by build_i915_tkernel_3d_shaders.py after binary/metadata checks.
 * These are caller assertions, not authentication or validation of EU code.
 * Thread limits are offline PCI-table values, NOT observed runtime limits.
 * SIMD8 VS, SIMD8+16 PS, one sample and no scratch.
 * Program sizes/offsets and URB layout are pinned to this profile; GRF start
 * fields are checked for representability. No shader address is supplied. */
struct i915_tkernel_3d_rcs_shader_metadata {
    uint32_t profile_version;
    uint32_t device_id;
    uint32_t gfx_verx10;
    uint32_t vs_program_bytes;
    uint32_t vs_grf_start;
    uint32_t vs_urb_read_length;
    uint32_t vs_urb_entry_size;
    uint32_t vs_scratch_bytes;
    uint32_t ps_program_bytes;
    uint32_t ps_simd_mask;
    uint32_t ps_kernel_offset16;
    uint32_t ps_grf_start8;
    uint32_t ps_grf_start16;
    uint32_t ps_scratch_bytes;
    uint32_t max_vs_threads;
    uint32_t max_ps_threads_per_psd;
    uint32_t framebuffer_samples;
    /* Zero certifies the exporter checked every PS_EXTRA_ZERO_FIELDS member.
     * Nonzero values are unsupported; this is NOT a hardware field mask. */
    uint32_t ps_extra_input_flags;
    uint32_t vs_vue_num_slots;
    uint32_t vs_position_slot;
    uint32_t vs_color_slot;
    uint32_t ps_num_varying_inputs;
    uint32_t ps_barycentric_interp_modes;
};

/* Profile 4 is a separately gated position/UV sampled-texture shader.
 * The ordinary profile-2/3 drawing pipeline must reject this metadata. */
struct i915_tkernel_3d_rcs_texture_shader_metadata {
    struct i915_tkernel_3d_rcs_shader_metadata shader;
    uint32_t binding_table_entry_count;
    uint32_t sampler_count;
    uint32_t texture_binding;
    uint32_t sampler_index;
};

/* Exact offline compiler profile for the dedicated MSAA2 resolve pass.
 * The PS uses two multisample texel fetches from one source texture; it has
 * no sampler-state binding, while the binding table contains RT0 and source.
 * The framebuffer target is single-sample. SIMD8/16 PS kernels use KSP slots 0/2.
 * Generated metadata is not runtime device discovery, binary authentication,
 * resource allocation, complete state, or execution permission. */
struct i915_tkernel_3d_rcs_msaa2_shader_metadata {
    uint32_t device_id;
    uint32_t gfx_verx10;
    uint32_t vs_program_bytes;
    uint32_t vs_grf_start;
    uint32_t vs_urb_read_length;
    uint32_t vs_urb_entry_size;
    uint32_t vs_vue_num_slots;
    uint32_t vs_position_slot;
    uint32_t max_vs_threads;
    uint32_t ps_program_bytes;
    uint32_t ps_simd_mask;
    uint32_t ps_kernel_offset16;
    uint32_t ps_kernel_offset32;
    uint32_t ps_grf_start8;
    uint32_t ps_grf_start16;
    uint32_t ps_grf_start32;
    uint32_t max_ps_threads_per_psd;
    uint32_t framebuffer_samples;
    uint32_t ps_extra_input_flags;
    uint32_t ps_uses_src_depth;
    uint32_t ps_uses_src_w;
    uint32_t ps_num_varying_inputs;
    uint32_t ps_barycentric_interp_modes;
    uint32_t source_texture_count;
    uint32_t source_sample_count;
    uint32_t destination_sample_count;
    uint32_t binding_table_entry_count;
    uint32_t sampler_count;
};

/* Partial VS/PS fields in ordinary RAM, NOT submission-ready packets.
 * known_bits excludes every kernel pointer and unreviewed field.
 * Scratch pointers are explicitly zero for the no-scratch metadata profile;
 * the size encoding alone does not disable scratch access. This is not a
 * backing allocation or shader authentication. Kernel pointer words stay zero;
 * relative PS slot offsets are separate and
 * must NOT be interpreted as addresses. Slot mapping is 0=SIMD8, 1=unused,
 * 2=SIMD16, not the order of the compiler's kernel list.
 * PS_EXTRA also has a partial value/mask pair, not a complete packet.
 * No allocation, state-base selection, upload, staging or MMIO.
 * All execution dependencies remain. Stable, disjoint inputs required;
 * invalid inputs leave output unchanged. */
struct i915_tkernel_3d_rcs_shader_fields {
    uint32_t vs_words[I915_TKERNEL_3D_RCS_VS_DWORDS];
    uint32_t vs_known_bits[I915_TKERNEL_3D_RCS_VS_DWORDS];
    uint32_t ps_words[I915_TKERNEL_3D_RCS_PS_DWORDS];
    uint32_t ps_known_bits[I915_TKERNEL_3D_RCS_PS_DWORDS];
    uint32_t ps_extra_words[I915_TKERNEL_3D_RCS_PS_EXTRA_DWORDS];
    uint32_t ps_extra_known_bits[I915_TKERNEL_3D_RCS_PS_EXTRA_DWORDS];
    uint32_t ps_slot_simd[3];
    uint32_t ps_slot_offsets[3];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_shader_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_shader_fields *fields);
int i915_tkernel_3d_verify_rcs_shader_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_shader_fields *fields);
/* Partial RAM fields only; no shader authentication, upload or permission. */
int i915_tkernel_3d_build_rcs_texture_shader_fields(
    const struct i915_tkernel_3d_rcs_texture_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_shader_fields *fields);
int i915_tkernel_3d_verify_rcs_texture_shader_fields(
    const struct i915_tkernel_3d_rcs_texture_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_shader_fields *fields);
int i915_tkernel_3d_build_rcs_msaa2_shader_fields(
    const struct i915_tkernel_3d_rcs_msaa2_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_shader_fields *fields);
int i915_tkernel_3d_verify_rcs_msaa2_shader_fields(
    const struct i915_tkernel_3d_rcs_msaa2_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_shader_fields *fields);

/* Three ordinary-RAM page labels after the final data-block guard and before
 * the seven canonical PPGTT table pages: instruction, surface, binding pool.
 * NOT an allocator/reservation or mapping. Existing BCS buffers remain intact.
 * Bases are candidate PPGTT addresses; KSP/table offsets are byte offsets,
 * not addresses. PS slot 1 is unused (mask=5). Binding table offset uses the
 * Gen12.0 18:8 policy; pointer_field is offset >> 3 for the inherited XML packer.
 * No STATE_BASE_ADDRESS/POOL_ALLOC/BT-pointer commands are constructed.
 * Requires the corresponding binding-table mode, bases, bounds, mappings,
 * ownership and synchronization to be established separately.
 * No upload or changes to shader fields, staging, PPGTT or execution gates.
 * Stable inputs disjoint from output; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_shader_layout {
    uint32_t instruction_offset;
    uint32_t surface_offset;
    uint32_t binding_pool_offset;
    uint32_t instruction_base;
    uint32_t surface_base;
    uint32_t binding_pool_base;
    uint32_t vs_ksp;
    uint32_t ps_ksp[3];
    uint32_t ps_slot_mask;
    uint32_t binding_table_offset;
    uint32_t binding_table_pointer_field;
    uint32_t surface_state_offset;
    uint32_t binding_table_entry;
    uint32_t page_count;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_shader_layout(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_shader_layout *layout);
int i915_tkernel_3d_verify_rcs_shader_layout(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_shader_layout *layout);

/* Three-page layout for a render shader followed by the resolve shader.
 * The render VS/PS remain at their ordinary offsets; the resolve VS/PS are
 * placed after them. Resolve SIMD8/32/16 kernels occupy KSP slots 0/1/2.
 * The resolve binding table is RT0 then source texture. The separate render
 * binding table points RT0 to the same MSAA source surface. Placement only. */
struct i915_tkernel_3d_rcs_msaa2_shader_layout {
    uint32_t instruction_offset;
    uint32_t surface_offset;
    uint32_t binding_pool_offset;
    uint32_t instruction_base;
    uint32_t surface_base;
    uint32_t binding_pool_base;
    uint32_t vs_ksp;
    uint32_t ps_ksp[3];
    uint32_t ps_slot_mask;
    uint32_t binding_table_offset;
    uint32_t binding_table_pointer_field;
    uint32_t render_binding_table_offset;
    uint32_t render_binding_table_pointer_field;
    uint32_t render_target_surface_state_offset;
    uint32_t source_surface_state_offset;
    uint32_t render_target_binding_entry;
    uint32_t source_binding_entry;
    uint32_t page_count;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_msaa2_shader_layout(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *render_metadata,
    const struct i915_tkernel_3d_rcs_msaa2_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_msaa2_shader_layout *layout);
int i915_tkernel_3d_verify_rcs_msaa2_shader_layout(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *render_metadata,
    const struct i915_tkernel_3d_rcs_msaa2_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_msaa2_shader_layout *layout);

#define I915_TKERNEL_3D_RCS_SHADER_FRAGMENT_DWORDS 23U
/* Partial RAM VS0..8, PS9..20, PS_EXTRA21..22. Kernel pointers are
 * instruction-base-relative byte offsets from the verified layout, NOT GPU
 * virtual addresses. Unused PS slot1 is explicitly zero. Scratch and other
 * unreviewed fields retain partial masks. No binary authentication, preceding
 * SBA/binding/URB state, upload or execution permission.
 * Inputs stable, output disjoint; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_shader_fragment {
    uint32_t words[I915_TKERNEL_3D_RCS_SHADER_FRAGMENT_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_SHADER_FRAGMENT_DWORDS];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_shader_fragment(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_shader_layout *layout,
    const struct i915_tkernel_3d_rcs_shader_fields *shader,
    struct i915_tkernel_3d_rcs_shader_fragment *fragment);
int i915_tkernel_3d_verify_rcs_shader_fragment(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_shader_layout *layout,
    const struct i915_tkernel_3d_rcs_shader_fields *shader,
    const struct i915_tkernel_3d_rcs_shader_fragment *fragment);
int i915_tkernel_3d_build_rcs_msaa2_shader_fragment(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *render_metadata,
    const struct i915_tkernel_3d_rcs_msaa2_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_msaa2_shader_layout *layout,
    const struct i915_tkernel_3d_rcs_shader_fields *shader,
    struct i915_tkernel_3d_rcs_shader_fragment *fragment);
int i915_tkernel_3d_verify_rcs_msaa2_shader_fragment(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *render_metadata,
    const struct i915_tkernel_3d_rcs_msaa2_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_msaa2_shader_layout *layout,
    const struct i915_tkernel_3d_rcs_shader_fields *shader,
    const struct i915_tkernel_3d_rcs_shader_fragment *fragment);

#define I915_TKERNEL_3D_RCS_BINDING_POOL_DWORDS 4U

/* Partial Gen12.0 binding pool / PS pointer fields and one RT0 table entry.
 * Reuses the three-page layout; pool size is one page. MOCS is the explicit
 * unprotected UC candidate, NOT Iris's default cache policy.
 * ps_pointer_words[1] contains the inherited XML packer's offset>>3 value,
 * not a byte offset or absolute address. Requires BTP_18_8 mode separately.
 * rt_change_words is the partial RT-BTI-change flush + scoreboard stall
 * candidate, not the end-of-draw completion post-sync. Constants must precede
 * binding-table pointers; full batch ordering is not provided here.
 * All reserved/unreviewed bits remain unknown. No allocation, MMIO, MOCS
 * application, mode change, stall, cache flush, upload or command submission.
 * The table entry refers to an incomplete surface state, not usable GPU data.
 * Inputs stable, disjoint from output; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_binding_fields {
    uint32_t pool_words[I915_TKERNEL_3D_RCS_BINDING_POOL_DWORDS];
    uint32_t pool_known_bits[I915_TKERNEL_3D_RCS_BINDING_POOL_DWORDS];
    uint32_t ps_pointer_words[2];
    uint32_t ps_pointer_known_bits[2];
    uint32_t table_entry;
    uint32_t table_entry_known_bits;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    uint32_t rt_change_words[6];
    uint32_t rt_change_known_bits[6];
};
int i915_tkernel_3d_build_rcs_binding_fields(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_binding_fields *fields);
int i915_tkernel_3d_verify_rcs_binding_fields(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_binding_fields *fields);

#define I915_TKERNEL_3D_RCS_MSAA2_BINDING_ENTRIES 2U
struct i915_tkernel_3d_rcs_msaa2_binding_fields {
    uint32_t pool_words[I915_TKERNEL_3D_RCS_BINDING_POOL_DWORDS];
    uint32_t pool_known_bits[I915_TKERNEL_3D_RCS_BINDING_POOL_DWORDS];
    uint32_t ps_pointer_words[2];
    uint32_t ps_pointer_known_bits[2];
    uint32_t table_entries[I915_TKERNEL_3D_RCS_MSAA2_BINDING_ENTRIES];
    uint32_t table_entry_known_bits[I915_TKERNEL_3D_RCS_MSAA2_BINDING_ENTRIES];
    uint32_t render_ps_pointer_words[2];
    uint32_t render_ps_pointer_known_bits[2];
    uint32_t render_table_entry;
    uint32_t render_table_entry_known_bits;
    uint32_t rt_change_words[6];
    uint32_t rt_change_known_bits[6];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_msaa2_binding_fields(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *render_metadata,
    const struct i915_tkernel_3d_rcs_msaa2_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_msaa2_binding_fields *fields);
int i915_tkernel_3d_verify_rcs_msaa2_binding_fields(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *render_metadata,
    const struct i915_tkernel_3d_rcs_msaa2_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_msaa2_binding_fields *fields);

#define I915_TKERNEL_3D_RCS_BASE_DWORDS 22U
#define I915_TKERNEL_3D_RCS_CONTEXT_REGISTERS 5U

/* Partial Gen12.0 STATE_BASE_ADDRESS and GT_MODE register-value candidates.
 * Instruction/surface base addresses and their modify enables, all eight UC
 * MOCS, and instruction size/modify enable are resolved. Instruction size is
 * the layout's one-page extent in 4 KiB units, not page count minus one.
 * Bindless sampler base/size are explicitly zero with base modify enabled,
 * following ANV Gen11+ initialization; this is not a memory-unmap operation.
 * Other bases/modify enables and other buffer-size fields remain unknown,
 * not disabled or safely inherited. This MUST NOT be submitted as a packet.
 * GT_MODE has BTP_18_8 and its hardware write-mask bit; gt_mode_known_bits
 * is a separate software verification mask, not a readback expectation.
 * Adds partial Gen12.0 render-context startup: HDC flush + CS stall before
 * PIPELINE_SELECT(3D), mask0x13 and media-sampler DOP clock gate enabled.
 * Not a general pipeline transition API or a complete context initializer.
 * Context register candidates: L3ALLOC (TGL validated URB32/ALL88 profile),
 * CS_DEBUG_MODE2, FF_MODE2, COMMON_SLICE_CHICKEN1 and HIZ_CHICKEN.
 * Register masks are software verification masks, not hardware write masks.
 * Values include hardware write-mask bits where the register defines them.
 * L3 precedes SBA; other entries follow GT_MODE. No LRI packing or execution.
 * No register access, LRI packing, base application, flush/stall, mapping,
 * upload or allocation. All execution dependencies remain.
 * Inputs stable, disjoint from output; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_base_fields {
    uint32_t words[I915_TKERNEL_3D_RCS_BASE_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_BASE_DWORDS];
    uint32_t gt_mode_register;
    uint32_t gt_mode_value;
    uint32_t gt_mode_known_bits;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    uint32_t pipeline_select;
    uint32_t pipeline_select_known_bits;
    uint32_t pipeline_flush_words[6];
    uint32_t pipeline_flush_known_bits[6];
    uint32_t context_registers[I915_TKERNEL_3D_RCS_CONTEXT_REGISTERS];
    uint32_t context_values[I915_TKERNEL_3D_RCS_CONTEXT_REGISTERS];
    uint32_t context_known_bits[I915_TKERNEL_3D_RCS_CONTEXT_REGISTERS];
};
int i915_tkernel_3d_build_rcs_base_fields(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_base_fields *fields);
int i915_tkernel_3d_verify_rcs_base_fields(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_base_fields *fields);

#define I915_TKERNEL_3D_RCS_CONTEXT_LRI_COUNT 6U
/* RAM-only individual LRI packets: L3ALLOC, GT_MODE, CS_DEBUG_MODE2,
 * FF_MODE2, COMMON_SLICE_CHICKEN1, HIZ_CHICKEN. SBA and its synchronization
 * belong BETWEEN rows0/1; these rows are NOT a contiguous executable batch.
 * Data known masks retain the source register's partial knowledge.
 * No MMIO, upload, ownership, readiness or complete context initialization.
 * Stable disjoint inputs; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_context_lri {
    uint32_t words[I915_TKERNEL_3D_RCS_CONTEXT_LRI_COUNT][3];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_CONTEXT_LRI_COUNT][3];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_context_lri(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_context_lri *commands);
int i915_tkernel_3d_verify_rcs_context_lri(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_context_lri *commands);

#define I915_TKERNEL_3D_RCS_PIPE_CONTROL_DWORDS 6U

/* Partial ADL-N 3D-render PIPE_CONTROL fields before/after SBA, ordinary RAM.
 * Includes Mesa 24.3.0 depth-stall and constant-invalidate replacement WAs.
 * Post-sync Write Immediate Data is selected, but address AND address-space
 * masks are zero: no destination is selected, reserved or validated.
 * Zero address words MUST NOT be submitted. Zero immediate data is known.
 * Other unreviewed controls remain unknown; these are not complete packets
 * or a complete synchronization sequence. No compute pipeline support,
 * upload, MMIO, mapping, completion polling or execution permission.
 * Inputs stable, disjoint from output; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_sba_sync_fields {
    uint32_t before_words[I915_TKERNEL_3D_RCS_PIPE_CONTROL_DWORDS];
    uint32_t before_known_bits[I915_TKERNEL_3D_RCS_PIPE_CONTROL_DWORDS];
    uint32_t after_words[I915_TKERNEL_3D_RCS_PIPE_CONTROL_DWORDS];
    uint32_t after_known_bits[I915_TKERNEL_3D_RCS_PIPE_CONTROL_DWORDS];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_sba_sync_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_sba_sync_fields *fields);
int i915_tkernel_3d_verify_rcs_sba_sync_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_sba_sync_fields *fields);

/* Numeric-only destination candidate for the partial SBA sync fields.
 * Adds a separate scratch-page label after the three shader-layout pages.
 * Before/after stores use page+0/page+64, with a 64-byte slot for each 64-bit
 * immediate payload; this is conservative policy, NOT proof of hardware's
 * minimum write alignment/width. PPGTT is a proposed address space only.
 * No allocation, reservation, PPGTT request/PTE change, upload or submission.
 * In particular the existing seven data mappings do NOT cover this page.
 * Does not touch the completion-token page, context/workaround or guards.
 * The embedded packets still have unreviewed fields and MUST NOT be sent.
 * Embedded execution gates remain closed. Stable inputs disjoint from output;
 * errors leave output unchanged. */
struct i915_tkernel_3d_rcs_sba_sync_candidate {
    struct i915_tkernel_3d_rcs_sba_sync_fields fields;
    uint32_t scratch_offset;
    uint32_t scratch_address;
    uint32_t scratch_bytes;
    uint32_t slot_bytes;
};
int i915_tkernel_3d_build_rcs_sba_sync_candidate(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_sba_sync_candidate *candidate);
int i915_tkernel_3d_verify_rcs_sba_sync_candidate(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_sba_sync_candidate *candidate);

/* Render-write to sampler-read candidate: end-of-pipe write-cache flush with
 * post-sync immediate write, then texture-cache invalidate. The post-sync
 * destination is the third 64-byte slot of the existing scratch candidate.
 * The page still needs actual backing, mapping and ownership; these partial
 * packets are not submission-ready. Inputs must be stable and disjoint. */
struct i915_tkernel_3d_rcs_msaa2_transition {
    uint32_t words[2][I915_TKERNEL_3D_RCS_PIPE_CONTROL_DWORDS];
    uint32_t known_bits[2][I915_TKERNEL_3D_RCS_PIPE_CONTROL_DWORDS];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_msaa2_transition(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_msaa2_transition *transition);
int i915_tkernel_3d_verify_rcs_msaa2_transition(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_msaa2_transition *transition);

#define I915_TKERNEL_3D_RCS_GRAPHICS_MAPPINGS 11U

/* Separate RAM-only request worksheet, NOT the seven-mapping smoke contract.
 * Entries 0..6 exactly preserve canonical batch/vertex/completion/target
 * labels; 7..10 add instruction/surface/binding-pool/scratch in that order.
 * Same seven table labels and PAT encoding 3; inactive mappings are zero.
 * Generation must be nonzero. Use static storage for the large request.
 * Pass the result to existing engine build/verify_ppgtt for a RAM PTE image;
 * those image gates stay closed. No allocator, live PTE update, PAT setup,
 * upload, context binding, batch/staging modification or execution permission.
 * This request has no execution gate of its own; success is NOT readiness.
 * Do not pass it to the old smoke/staging APIs (they require exactly seven).
 * Inputs stable, disjoint from request; errors leave output unchanged. */
int i915_tkernel_3d_build_rcs_graphics_ppgtt_request(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_gpu_engine_ppgtt_request *request);
int i915_tkernel_3d_verify_rcs_graphics_ppgtt_request(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_gpu_engine_ppgtt_request *request);
/* MSAA2 variant retains those 11 mappings, adds all 512 source pages, then
 * adds the 252 resolve pages not already covered by the first four target
 * pages (775 total). RAM-only sparse request; do not pass to the legacy
 * graphics verifier or any hardware mapping/upload path. */
int i915_tkernel_3d_build_rcs_msaa2_ppgtt_request(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_msaa2_layout *layout,
    struct i915_gpu_engine_ppgtt_request *request);
int i915_tkernel_3d_verify_rcs_msaa2_ppgtt_request(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_msaa2_layout *layout,
    const struct i915_gpu_engine_ppgtt_request *request);

/* As above, with the dynamic viewport/blend page at mapping 11, followed by
 * the MSAA source and remaining resolve pages. No live mapping is performed. */
int i915_tkernel_3d_build_rcs_msaa2_viewport_ppgtt_request(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_msaa2_layout *layout,
    struct i915_gpu_engine_ppgtt_request *request);
int i915_tkernel_3d_verify_rcs_msaa2_viewport_ppgtt_request(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_msaa2_layout *layout,
    const struct i915_gpu_engine_ppgtt_request *request);

/* Binary bytes are caller-owned, stable and CPU-readable. Exact lengths must
 * match profile metadata. No EU validation, hash authentication or relocation
 * is performed here; use the offline exporter to validate the input files. */
struct i915_tkernel_3d_rcs_shader_binary {
    const unsigned char *vs;
    uint32_t vs_bytes;
    const unsigned char *ps;
    uint32_t ps_bytes;
};

/* Four ordinary-RAM pages in graphics-request mapping order 7..10.
 * words/masks are little-endian numeric dwords, NOT DMA backing memory.
 * Binary/padding/table/scratch bytes are exact; surface unreviewed bits stay
 * zero with mask=0. Zero padding/scratch is a payload policy, not hardware
 * default validation. Scratch contains no completion/retirement evidence.
 * Keep in static storage. No upload, mapping, MMIO or old staging mutation.
 * Requires the separate eleven-mapping worksheet; all six gates stay closed.
 * All inputs stable and disjoint from output (including binary ranges).
 * Build errors leave output unchanged; verifier compares even unknown zeros. */
struct i915_tkernel_3d_rcs_graphics_payload {
    uint32_t offsets[4];
    uint32_t words[4][1024];
    uint32_t known_bits[4][1024];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
struct i915_tkernel_3d_rcs_msaa2_shader_binaries {
    const unsigned char *render_vs;
    const unsigned char *render_ps;
    const unsigned char *resolve_vs;
    const unsigned char *resolve_ps;
    uint32_t render_vs_bytes;
    uint32_t render_ps_bytes;
    uint32_t resolve_vs_bytes;
    uint32_t resolve_ps_bytes;
};
int i915_tkernel_3d_build_rcs_msaa2_graphics_payload(
    uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *render_metadata,
    const struct i915_tkernel_3d_rcs_msaa2_shader_metadata *resolve_metadata,
    const struct i915_tkernel_3d_rcs_msaa2_layout *surface_layout,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_tkernel_3d_rcs_msaa2_shader_binaries *binaries,
    struct i915_tkernel_3d_rcs_graphics_payload *payload);
int i915_tkernel_3d_verify_rcs_msaa2_graphics_payload(
    uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *render_metadata,
    const struct i915_tkernel_3d_rcs_msaa2_shader_metadata *resolve_metadata,
    const struct i915_tkernel_3d_rcs_msaa2_layout *surface_layout,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_tkernel_3d_rcs_msaa2_shader_binaries *binaries,
    const struct i915_tkernel_3d_rcs_graphics_payload *payload);
int i915_tkernel_3d_build_rcs_msaa2_viewport_graphics_payload(
    uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *render_metadata,
    const struct i915_tkernel_3d_rcs_msaa2_shader_metadata *resolve_metadata,
    const struct i915_tkernel_3d_rcs_msaa2_layout *surface_layout,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_tkernel_3d_rcs_msaa2_shader_binaries *binaries,
    struct i915_tkernel_3d_rcs_graphics_payload *payload);
int i915_tkernel_3d_verify_rcs_msaa2_viewport_graphics_payload(
    uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *render_metadata,
    const struct i915_tkernel_3d_rcs_msaa2_shader_metadata *resolve_metadata,
    const struct i915_tkernel_3d_rcs_msaa2_layout *surface_layout,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_tkernel_3d_rcs_msaa2_shader_binaries *binaries,
    const struct i915_tkernel_3d_rcs_graphics_payload *payload);
int i915_tkernel_3d_build_rcs_graphics_payload(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_tkernel_3d_rcs_shader_binary *binary,
    struct i915_tkernel_3d_rcs_graphics_payload *payload);
int i915_tkernel_3d_verify_rcs_graphics_payload(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_tkernel_3d_rcs_shader_binary *binary,
    const struct i915_tkernel_3d_rcs_graphics_payload *payload);

/* Read-only static consistency check of request + PTE image + four-page
 * payload against caller-supplied binary/metadata. Reuses both existing
 * verifiers; validates every PTE and inactive request entry, not just four
 * data translations. No input writes, allocation, MMIO or execution permit.
 * All caller inputs must remain stable and CPU-readable throughout the call.
 * The payload has no generation tag: identical bytes may be reused across
 * generations; only request/PTE generation is checked against the
 * supplied nonzero label (not hardware provenance or lifecycle ownership).
 * Success still accepts partial state with unknown masks, not render readiness.
 * Does not validate context, SBA/GT_MODE/PIPE_CONTROL application or old
 * staging/batch; binary bytes are compared, not cryptographically certified. */
int i915_tkernel_3d_verify_rcs_graphics_bundle(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_tkernel_3d_rcs_shader_binary *binary,
    const struct i915_tkernel_3d_rcs_graphics_payload *payload);

/* Fixed triangle coordinate contract, ordinary RAM only.
 * IEEE754 float32 numeric bits: clip vertices (-.75,-.75,0,1),
 * (.75,-.75,0,1), (-.75,.75,0,1); viewport scale=(32,32,1),
 * translate=(32,32,0). Thus x/y = (clip/w)*32+32, positive Y down.
 * Viewport bounds 0..63 follow Iris; guardband NDC bounds +/-512 follow
 * Mesa's Gfx7+ 16K half-extent for this fixed viewport/framebuffer.
 * Reserved viewport words6/7 remain unknown. Not a hardware-limit proof.
 * No half-pixel bias; pixel centers remain n+0.5 in the CPU oracle.
 * Z uses a proposed zero-to-one clip contract, not configured hardware.
 * No vertex fetch/format, clipping/culling, viewport pointer/base or mapping
 * is configured. Does NOT replace the old pixel-space vertex payload.
 * All dependencies remain. Stable metadata disjoint from output required;
 * errors leave output unchanged. */
struct i915_tkernel_3d_rcs_coordinates {
    uint32_t clip_vertices[3][4];
    uint32_t viewport_words[16];
    uint32_t viewport_known_bits[16];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_coordinates(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_coordinates *coordinates);
int i915_tkernel_3d_verify_rcs_coordinates(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_coordinates *coordinates);

/* Fixed float4 VF input candidates: VB index0, stride16, size48 (bytes, not
 * minus one), explicit UC MOCS6, L3 bypass disabled. VE index0 reads all four
 * source components, offset0, no edge flag; per-vertex instancing disabled.
 * buffer_words/element_words are STRUCTS, not command packets with headers.
 * instancing_words is a partial 3DSTATE_VF_INSTANCING command.
 * VB address words/masks stay zero: the old source page still has pixel-space
 * vertices, NOT the clip coordinates required here. No payload replacement,
 * allocation, mapping, upload, VF flush, SGVS/URB setup or submission.
 * Metadata must match the offline profile; binary/attribute routing is not
 * authenticated by this API. All dependencies remain; inputs stable/disjoint;
 * errors leave output unchanged. */
struct i915_tkernel_3d_rcs_vertex_fields {
    uint32_t buffer_words[4];
    uint32_t buffer_known_bits[4];
    uint32_t element_words[4];
    uint32_t element_known_bits[4];
    uint32_t instancing_words[3];
    uint32_t instancing_known_bits[3];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_vertex_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_vertex_fields *fields);
int i915_tkernel_3d_verify_rcs_vertex_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_vertex_fields *fields);

/* Fixed offline VS (generic0 float4, no system values) VF candidates.
 * SGVS vertex/instance IDs and SGVS_2 XP0/1/2 disabled; TRILIST topology;
 * no restart, component packing or VertexID offset. Partial commands only:
 * reserved bits remain unknown. No shader authentication, VF cache sync,
 * URB allocation/routing or submission.
 * Separate partial 3DPRIMITIVE: direct sequential draw, three vertices,
 * one instance, starts/base0; predicate/UAV coherency/indirect/extended/end
 * offset off. DW1 topology stays unknown; use the TRILIST VF_TOPOLOGY above.
 * Seven dwords only, no extended parameters. Not an executable batch/order.
 * Stable metadata disjoint from output required; errors leave output unchanged.
 * All dependencies remain and execution stays disabled. */
struct i915_tkernel_3d_rcs_vf_fields {
    uint32_t sgvs_words[2];
    uint32_t sgvs_known_bits[2];
    uint32_t sgvs2_words[3];
    uint32_t sgvs2_known_bits[3];
    uint32_t topology_words[2];
    uint32_t topology_known_bits[2];
    uint32_t vf_words[2];
    uint32_t vf_known_bits[2];
    uint32_t primitive_words[7];
    uint32_t primitive_known_bits[7];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_vf_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_vf_fields *fields);
int i915_tkernel_3d_verify_rcs_vf_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_vf_fields *fields);

/* RAM-only fixed red cube worksheet for the existing float4 VS / constant PS.
 * Orthographic CPU projection, three visible faces, six non-indexed triangles.
 * vertex_page_offset is a byte offset inside a future dedicated 4 KiB source
 * page, NOT a GPU address or ownership assertion. No batch patch/upload/submit.
 * Output contains partial VB/VF fields with unresolved VB address, all existing
 * missing dependencies and execution_permitted=0. The canonical three-vertex
 * builders/verifiers remain unchanged. Output is unchanged on error.
 * Caller keeps metadata stable and disjoint from output. */
#define I915_TKERNEL_3D_CUBE_VERTICES 18U
struct i915_tkernel_3d_rcs_cube_candidate {
    float vertices[I915_TKERNEL_3D_CUBE_VERTICES][4];
    struct i915_tkernel_3d_rcs_vertex_fields vertex;
    struct i915_tkernel_3d_rcs_vf_fields vf;
    uint32_t vertex_page_offset;
    uint32_t vertex_bytes;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_cube_candidate(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    uint32_t vertex_page_offset,
    struct i915_tkernel_3d_rcs_cube_candidate *candidate);
int i915_tkernel_3d_verify_rcs_cube_candidate(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    uint32_t vertex_page_offset,
    const struct i915_tkernel_3d_rcs_cube_candidate *candidate);

/* Conditional minimum URB worksheet, NOT Mesa's throughput allocator.
 * Stage order VS/HS/DS/GS: 64/0/0/0 entries, entry size1 (64 bytes),
 * start4 (8 KiB units); 32 KiB push prefix + one 8 KiB VS chunk.
 * Requires >=40 KiB effective render URB after compute-bank reservation.
 * No physical capacity/RCU/L3 verification, push allocation, stage disabling,
 * ADL WA16014912113 transition or SF per-poly dereference programming.
 * sf_deref_per_poly is a requirement flag, NOT a command field.
 * Partial commands, reserved header bits unknown. All gates stay closed.
 * Stable disjoint metadata required; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_urb_fields {
    uint32_t words[4][2];
    uint32_t known_bits[4][2];
    uint32_t push_reserved_bytes;
    uint32_t vs_reserved_bytes;
    uint32_t required_render_urb_bytes;
    uint32_t sf_deref_per_poly;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_urb_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_urb_fields *fields);
int i915_tkernel_3d_verify_rcs_urb_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_urb_fields *fields);

/* Partial Gen12 SF for the verified minimum URB worksheet only.
 * Viewport transform enabled for clip vertices; per-poly dereference required
 * by VS64 entries. Other raster/line/point/statistics/reserved bits unknown.
 * No SF upload, viewport pointer, capacity validation or live URB connection.
 * All dependencies remain; stable inputs disjoint from output required;
 * errors leave output unchanged. */
struct i915_tkernel_3d_rcs_sf_fields {
    uint32_t words[4];
    uint32_t known_bits[4];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_sf_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_urb_fields *urb,
    struct i915_tkernel_3d_rcs_sf_fields *fields);
int i915_tkernel_3d_verify_rcs_sf_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_urb_fields *urb,
    const struct i915_tkernel_3d_rcs_sf_fields *fields);

/* Partial CLIP for this fixed clip-space TRILIST, zero-to-one Z, one viewport
 * and one RT layer. Normal clipping/perspective divide/XY test enabled;
 * no user clip distances or non-perspective varyings. Guardband test enabled
 * for the matching fixed viewport. Early cull,
 * provoking vertex, precision, point widths and reserved fields unknown.
 * Z near/far tests belong to RASTER, not this command. No upload/readiness.
 * Stable disjoint metadata required; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_clip_fields {
    uint32_t words[4];
    uint32_t known_bits[4];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_clip_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_clip_fields *fields);
int i915_tkernel_3d_verify_rcs_clip_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_clip_fields *fields);

/* Partial RASTER for solid triangles: near/far Z clipping on, culling off,
 * both faces solid, depth offset disabled. Front winding remains unknown:
 * no culling/face-dependent color in this fixed profile requires a choice.
 * Scissor, AA, DX multisample enable, force multisampling, forced sample count
 * and conservative raster disabled. Forced count0 means no sample-count override.
 * Depth offset constant/scale/clamp are explicitly +0.0f (all 96 bits known).
 * API mode, DX multisample mode, point/line and reserved fields
 * unknown. Not a complete raster/draw state; no scissor rectangle is supplied.
 * Separate context-start AA_LINE_PARAMETERS has all coverage values zero
 * (Iris legacy AA coverage); POLY_STIPPLE_OFFSET has X/Y=0. Neither enables
 * line AA or polygon stippling. Their reserved fields remain unknown.
 * No upload/readiness. Stable disjoint metadata required;
 * errors leave output unchanged. */
struct i915_tkernel_3d_rcs_raster_fields {
    uint32_t words[5];
    uint32_t known_bits[5];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    uint32_t aa_line_words[3];
    uint32_t aa_line_known_bits[3];
    uint32_t stipple_offset_words[2];
    uint32_t stipple_offset_known_bits[2];
};
int i915_tkernel_3d_build_rcs_raster_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_raster_fields *fields);
int i915_tkernel_3d_verify_rcs_raster_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_raster_fields *fields);
/* Same partial raster profile with only DX multisample rasterization enabled.
 * The sample count/mask and surface must be provided separately; this does not
 * make an MSAA draw executable. */
int i915_tkernel_3d_build_rcs_msaa2_raster_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_raster_fields *fields);
int i915_tkernel_3d_verify_rcs_msaa2_raster_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_raster_fields *fields);

#define I915_TKERNEL_3D_RCS_RASTER_FRAGMENT_DWORDS 13U
/* Partial RAM CLIP0..3, RASTER4..8, SF9..12, in Iris draw-state order.
 * SF is checked against the supplied minimum URB worksheet. No live URB
 * transition, viewport pointers, context AA/stipple, sample or depth state.
 * Unreviewed bits retain partial masks; not an executable batch.
 * Inputs stable, output disjoint; errors leave output unchanged. No MMIO. */
struct i915_tkernel_3d_rcs_raster_fragment {
    uint32_t words[I915_TKERNEL_3D_RCS_RASTER_FRAGMENT_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_RASTER_FRAGMENT_DWORDS];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_raster_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_urb_fields *urb,
    const struct i915_tkernel_3d_rcs_clip_fields *clip,
    const struct i915_tkernel_3d_rcs_raster_fields *raster,
    const struct i915_tkernel_3d_rcs_sf_fields *sf,
    struct i915_tkernel_3d_rcs_raster_fragment *fragment);
int i915_tkernel_3d_verify_rcs_raster_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_urb_fields *urb,
    const struct i915_tkernel_3d_rcs_clip_fields *clip,
    const struct i915_tkernel_3d_rcs_raster_fields *raster,
    const struct i915_tkernel_3d_rcs_sf_fields *sf,
    const struct i915_tkernel_3d_rcs_raster_fragment *fragment);

/* Partial MULTISAMPLE and SAMPLE_MASK commands (rows0/1) for either 1x or 2x,
 * pixel CENTER, pixel position offset disabled. SAMPLE_PATTERN contains
 * standard 1x/2x/4x/8x/16x positions, as in Iris context initialization.
 * The 2x builder sets log2 sample count 1 and mask bits0..1; it is only a
 * state candidate, not an enabled/uploaded MSAA draw or a raster-equivalence
 * proof. No hardware sample-position proof or GPU execution permission.
 * Header reserved bits unknown. All execution gates stay closed.
 * Stable disjoint metadata required; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_sample_fields {
    uint32_t words[2][2];
    uint32_t known_bits[2][2];
    uint32_t pattern_words[9];
    uint32_t pattern_known_bits[9];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_sample_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_sample_fields *fields);
int i915_tkernel_3d_verify_rcs_sample_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_sample_fields *fields);
int i915_tkernel_3d_build_rcs_msaa2_sample_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_sample_fields *fields);
int i915_tkernel_3d_verify_rcs_msaa2_sample_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_sample_fields *fields);

#define I915_TKERNEL_3D_RCS_SAMPLE_FRAGMENT_DWORDS 13U
/* Partial RAM pattern0..8, MULTISAMPLE9..10, SAMPLE_MASK11..12.
 * Combines context pattern initialization with later 1x or 2x draw state;
 * not a complete Iris context sequence or live transition/sync proof.
 * Standard multisample patterns do not enable MSAA. Inputs stable, output
 * disjoint; errors leave output unchanged. No upload or execution permission. */
struct i915_tkernel_3d_rcs_sample_fragment {
    uint32_t words[I915_TKERNEL_3D_RCS_SAMPLE_FRAGMENT_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_SAMPLE_FRAGMENT_DWORDS];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_sample_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_sample_fields *sample,
    struct i915_tkernel_3d_rcs_sample_fragment *fragment);
int i915_tkernel_3d_verify_rcs_sample_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_sample_fields *sample,
    const struct i915_tkernel_3d_rcs_sample_fragment *fragment);

/* Fixed 64x64 DRAWING_RECTANGLE, inclusive bounds0..63, signed origin0.
 * Unlike Iris's maximum rectangle, bounded to this RAM profile's target.
 * Core mode/reserved header bits unknown. Non-pipelined command: no live
 * transition/order/synchronization proof or upload. All gates stay closed.
 * Stable disjoint metadata required; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_drawing_fields {
    uint32_t words[4];
    uint32_t known_bits[4];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_drawing_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_drawing_fields *fields);
int i915_tkernel_3d_verify_rcs_drawing_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_drawing_fields *fields);
/* Separate 512x512 candidate, inclusive bounds 0..511; same partial-state
 * and execution restrictions as the 64x64 variant above. */
int i915_tkernel_3d_build_rcs_msaa2_drawing_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_drawing_fields *fields);
int i915_tkernel_3d_verify_rcs_msaa2_drawing_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_drawing_fields *fields);

/* Partial Gen12 SBE for the offline profiles: constant-red uses zero varying
 * attributes; vertex-color reads one COL0 attribute from VUE slot2,
 * corresponding to URB read offset1/length1 and SBE source attribute0.
 * swizzle enabled (Iris policy), no PrimitiveID component overrides, sprite
 * or flat interpolation inputs; all 32 active component formats XYZW.
 * URB read offset0/length1 (pairs of VUE slots), both force bits enabled:
 * matches Iris for inputs0 and this two-slot VUE, not the VS input read.
 * Override attribute select, sprite origin and reserved bits unknown.
 * SBE_SWIZ has 16 zero attribute overrides and zero wrap-shortest enables,
 * matching Iris with no FS setup attributes. Reserved detail bits unknown.
 * No upload or complete interpolation state.
 * Stable disjoint metadata required; errors leave output unchanged.
 * All dependencies remain and execution stays disabled. */
struct i915_tkernel_3d_rcs_sbe_fields {
    uint32_t words[6];
    uint32_t known_bits[6];
    uint32_t swiz_words[11];
    uint32_t swiz_known_bits[11];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_sbe_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_sbe_fields *fields);
int i915_tkernel_3d_verify_rcs_sbe_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_sbe_fields *fields);

#define I915_TKERNEL_3D_RCS_INACTIVE_HS 0U
#define I915_TKERNEL_3D_RCS_INACTIVE_TE 9U
#define I915_TKERNEL_3D_RCS_INACTIVE_DS 13U
#define I915_TKERNEL_3D_RCS_INACTIVE_GS 24U
#define I915_TKERNEL_3D_RCS_INACTIVE_STREAMOUT 34U
#define I915_TKERNEL_3D_RCS_INACTIVE_DWORDS 39U
/* Partial unused HS/TE/DS/GS/STREAMOUT packets, lengths9/4/11/10/5.
 * Enables, shader statistics and UAV access off. Other non-header fields
 * remain unknown, including kernel/scratch pointers and dispatch modes.
 * STREAMOUT: SO function/statistics off, RenderingDisable=0,
 * ForceRendering=0 (normal control, NOT Force_Off). Read intervals/pitches,
 * reorder/stream select and reserved bits unknown. No SO buffer unbind,
 * declaration list, preemption tracking or live transition is supplied.
 * Separate push allocation rows VS/HS/DS/GS/PS follow Iris static partition:
 * 6/6/6/6/8 KiB at offsets0/6/12/18/24 KiB, from the URB 32 KiB prefix.
 * Allocation is not constant-data upload or clearing of previous read lengths.
 * Separate CONSTANT_ALL: all five stages updated, no body/pointers,
 * pointer mask0, update mode0, shared uncached MOCS. Empty-buffer update
 * only (Gen12.0 Wa_16011448509); never use for arbitrary buffer addresses.
 * RAM encoding does not prove live constant invalidation/commit or sync.
 * Not a full unbind, live URB capacity, transition or upload proof.
 * Stable disjoint metadata required; errors leave output unchanged.
 * All execution gates stay closed. */
struct i915_tkernel_3d_rcs_inactive_fields {
    uint32_t words[I915_TKERNEL_3D_RCS_INACTIVE_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_INACTIVE_DWORDS];
    uint32_t push_alloc_words[5][2];
    uint32_t push_alloc_known_bits[5][2];
    uint32_t constant_words[2];
    uint32_t constant_known_bits[2];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_inactive_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_inactive_fields *fields);
int i915_tkernel_3d_verify_rcs_inactive_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_inactive_fields *fields);

#define I915_TKERNEL_3D_RCS_PREEMPT_ENABLE_DWORDS 259U
/* ADL WA16013994831 enable path: CS_CHICKEN1 LRI0, CS stall3, 250 NOOPs9.
 * Clears DisablePreemption... bit10 using hardware mask26, NOT Replay Mode.
 * Always emits the enable sequence; no previous-state inference or tracking.
 * Does not include STREAMOUT or prove preemption/live transition completion.
 * RAM only, inputs stable/disjoint; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_preempt_enable_fragment {
    uint32_t words[I915_TKERNEL_3D_RCS_PREEMPT_ENABLE_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_PREEMPT_ENABLE_DWORDS];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_preempt_enable_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_preempt_enable_fragment *fragment);
int i915_tkernel_3d_verify_rcs_preempt_enable_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_preempt_enable_fragment *fragment);

#define I915_TKERNEL_3D_RCS_INACTIVE_FRAGMENT_DWORDS 39U
/* Partial RAM HS0, TE9, DS13, GS24, STREAMOUT34, enables off.
 * Push allocation/CONSTANT_ALL are separate. No SO buffer unbind,
 * preemption tracking/WA16013994831, live transition or execution proof.
 * Unknown fields retain partial masks. Inputs stable, output disjoint;
 * errors leave output unchanged. No upload or MMIO. */
struct i915_tkernel_3d_rcs_inactive_fragment {
    uint32_t words[I915_TKERNEL_3D_RCS_INACTIVE_FRAGMENT_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_INACTIVE_FRAGMENT_DWORDS];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_inactive_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_inactive_fields *inactive,
    struct i915_tkernel_3d_rcs_inactive_fragment *fragment);
int i915_tkernel_3d_verify_rcs_inactive_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_inactive_fields *inactive,
    const struct i915_tkernel_3d_rcs_inactive_fragment *fragment);

#define I915_TKERNEL_3D_RCS_INACTIVE_TRANSITION_DWORDS 298U
/* Partial RAM HS0, TE9, DS13, GS24, preempt enable34..292, STREAMOUT293.
 * Always inserts verified ADL enable WA before STREAMOUT; no skip based on
 * assumed previous state. No live preemption tracking, SO buffer unbind,
 * complete batch, upload or execution proof. Inputs stable/readable,
 * output disjoint; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_inactive_transition_fragment {
    uint32_t words[I915_TKERNEL_3D_RCS_INACTIVE_TRANSITION_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_INACTIVE_TRANSITION_DWORDS];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_inactive_transition_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_inactive_fields *inactive,
    const struct i915_tkernel_3d_rcs_preempt_enable_fragment *preempt,
    struct i915_tkernel_3d_rcs_inactive_transition_fragment *fragment);
int i915_tkernel_3d_verify_rcs_inactive_transition_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_inactive_fields *inactive,
    const struct i915_tkernel_3d_rcs_preempt_enable_fragment *preempt,
    const struct i915_tkernel_3d_rcs_inactive_transition_fragment *fragment);

#define I915_TKERNEL_3D_RCS_BINDING_FRAGMENT_DWORDS 30U
/* Partial RAM command fragment: pool CS stall0, pool6, push alloc10..19,
 * empty CONSTANT_ALL20, PS binding pointer22, RT-change sync24.
 * Requires preceding 3D pipeline, GT_MODE, SBA and matching payload mappings.
 * Other stage binding pointers and all shader/draw state are NOT included.
 * Not a full unbind, executable batch or CPU binding-table upload.
 * Inputs stable, output disjoint; errors leave output unchanged. No MMIO. */
struct i915_tkernel_3d_rcs_binding_fragment {
    uint32_t words[I915_TKERNEL_3D_RCS_BINDING_FRAGMENT_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_BINDING_FRAGMENT_DWORDS];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_binding_fragment(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_inactive_fields *inactive,
    const struct i915_tkernel_3d_rcs_binding_fields *binding,
    struct i915_tkernel_3d_rcs_binding_fragment *fragment);
int i915_tkernel_3d_verify_rcs_binding_fragment(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_inactive_fields *inactive,
    const struct i915_tkernel_3d_rcs_binding_fields *binding,
    const struct i915_tkernel_3d_rcs_binding_fragment *fragment);

/* Partial Gen12 WM for the fixed constant-color PS: no barycentrics,
 * EDSC_NORMAL, stipple/legacy depth operations/statistics off.
 * Iris point/line rules retained even though this profile draws triangles.
 * Force kill/dispatch and Position ZW interpolation remain unknown.
 * Partial PS_BLEND: alpha test, blending, independent alpha and A2C off;
 * HasWriteableRT=1 for the intended writable RT0. Blend factors unknown.
 * Partial BLEND_STATE header + one RT0 entry: RGBA writes enabled,
 * blend/logic op/alpha test/A2C/A2One/dither off, Iris RT-format clamps.
 * Blend factors/functions, compare/logic functions and offsets unknown.
 * No other RT entries, allocation padding, dynamic page or state pointer;
 * this alone does not establish writable storage or live alpha/blend state.
 * WM_HZ_OP: all clear/resolve/full-surface, pixel offset and scissor enables
 * off; sample count/mask, clear value/rectangle unknown (not normal SAMPLE_MASK).
 * WM_CHROMAKEY: ChromaKeyKillEnable=0. No special HiZ operation or media kill.
 * These packets do not clear a surface or prove a live transition.
 * Assumes the fixed exporter profile, not binary authentication.
 * No upload or live transition; gates closed. Stable disjoint metadata
 * required; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_wm_fields {
    uint32_t words[2];
    uint32_t known_bits[2];
    uint32_t ps_blend_words[2];
    uint32_t ps_blend_known_bits[2];
    uint32_t blend_words[3];
    uint32_t blend_known_bits[3];
    uint32_t hz_op_words[5];
    uint32_t hz_op_known_bits[5];
    uint32_t chromakey_words[2];
    uint32_t chromakey_known_bits[2];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_wm_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_wm_fields *fields);
int i915_tkernel_3d_verify_rcs_wm_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_wm_fields *fields);

#define I915_TKERNEL_3D_RCS_CONTEXT_DRAW_FRAGMENT_DWORDS 16U
/* Partial RAM drawing rectangle0, AA line4, chromakey7, HZ_OP9, stipple14.
 * Ordered subset of context initialization; SAMPLE_PATTERN is separate.
 * Rectangle is bounded to 64x64, unlike Iris's maximum rectangle.
 * No live transition/sync proof, pixel hashing, upload or execution.
 * Inputs stable, output disjoint; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_context_draw_fragment {
    uint32_t words[I915_TKERNEL_3D_RCS_CONTEXT_DRAW_FRAGMENT_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_CONTEXT_DRAW_FRAGMENT_DWORDS];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_context_draw_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_drawing_fields *drawing,
    const struct i915_tkernel_3d_rcs_raster_fields *raster,
    const struct i915_tkernel_3d_rcs_wm_fields *wm,
    struct i915_tkernel_3d_rcs_context_draw_fragment *fragment);
int i915_tkernel_3d_verify_rcs_context_draw_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_drawing_fields *drawing,
    const struct i915_tkernel_3d_rcs_raster_fields *raster,
    const struct i915_tkernel_3d_rcs_wm_fields *wm,
    const struct i915_tkernel_3d_rcs_context_draw_fragment *fragment);

#define I915_TKERNEL_3D_RCS_CONTEXT_INIT_FRAGMENT_DWORDS 25U
/* Partial RAM rectangle0, sample pattern4, AA13, chromakey16, HZ_OP18,
 * stipple23. Reassembles context draw/sample fragments in context-init order,
 * excluding draw-time MULTISAMPLE/SAMPLE_MASK. No preceding pixel hashing,
 * complete context, live transition, upload or execution proof.
 * Inputs stable, output disjoint; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_context_init_fragment {
    uint32_t words[I915_TKERNEL_3D_RCS_CONTEXT_INIT_FRAGMENT_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_CONTEXT_INIT_FRAGMENT_DWORDS];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_context_init_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_drawing_fields *drawing,
    const struct i915_tkernel_3d_rcs_raster_fields *raster,
    const struct i915_tkernel_3d_rcs_wm_fields *wm,
    const struct i915_tkernel_3d_rcs_sample_fields *sample,
    struct i915_tkernel_3d_rcs_context_init_fragment *fragment);
int i915_tkernel_3d_verify_rcs_context_init_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_drawing_fields *drawing,
    const struct i915_tkernel_3d_rcs_raster_fields *raster,
    const struct i915_tkernel_3d_rcs_wm_fields *wm,
    const struct i915_tkernel_3d_rcs_sample_fields *sample,
    const struct i915_tkernel_3d_rcs_context_init_fragment *fragment);
/* Requires the 512x512 drawing rectangle and matching 2x raster/sample state. */
int i915_tkernel_3d_build_rcs_msaa2_context_init_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_drawing_fields *drawing,
    const struct i915_tkernel_3d_rcs_raster_fields *raster,
    const struct i915_tkernel_3d_rcs_wm_fields *wm,
    const struct i915_tkernel_3d_rcs_sample_fields *sample,
    struct i915_tkernel_3d_rcs_context_init_fragment *fragment);
int i915_tkernel_3d_verify_rcs_msaa2_context_init_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_drawing_fields *drawing,
    const struct i915_tkernel_3d_rcs_raster_fields *raster,
    const struct i915_tkernel_3d_rcs_wm_fields *wm,
    const struct i915_tkernel_3d_rcs_sample_fields *sample,
    const struct i915_tkernel_3d_rcs_context_init_fragment *fragment);

#define I915_TKERNEL_3D_RCS_PIXEL_FRAGMENT_DWORDS 21U
/* Partial RAM WM0..1, SBE2..7, SBE_SWIZ8..18, PS_BLEND19..20.
 * Fixed constant-color PS, no varyings/blending. Does not include PS,
 * dynamic blend data/pointers, depth state, HZ_OP or CHROMAKEY.
 * No preceding state/transition proof, upload or execution permission.
 * Inputs stable, output disjoint; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_pixel_fragment {
    uint32_t words[I915_TKERNEL_3D_RCS_PIXEL_FRAGMENT_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_PIXEL_FRAGMENT_DWORDS];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_pixel_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_wm_fields *wm,
    const struct i915_tkernel_3d_rcs_sbe_fields *sbe,
    struct i915_tkernel_3d_rcs_pixel_fragment *fragment);
int i915_tkernel_3d_verify_rcs_pixel_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_wm_fields *wm,
    const struct i915_tkernel_3d_rcs_sbe_fields *sbe,
    const struct i915_tkernel_3d_rcs_pixel_fragment *fragment);

/* Partial Gen12 WM_DEPTH_STENCIL / DEPTH_BOUNDS (rows0/1) for color only.
 * Depth/stencil tests and writes, double-sided stencil and depth bounds off.
 * WM modify-disable bits: reference1, others0; masks0, references unknown.
 * Compare funcs/ops unknown. Bounds enable/value modify-disable0, min0/max1.
 * Partial DEPTH_BUFFER: NULL/D32_FLOAT, address0, write/HiZ/CCS off,
 * NULL STENCIL_BUFFER: address0, write/CCS off, Depth0 matching DEPTH_BUFFER.
 * HIER_DEPTH_BUFFER: address0, write-through off, TileY/NONE; no enable bit
 * there (DEPTH_BUFFER HiZ enable stays off). Shared uncached MOCS encoding.
 * CLEAR_PARAMS: DepthClearValue=0.0, Valid=0 for the no-HiZ path;
 * this does not clear a surface or establish a usable depth clear value.
 * Other dimensions/layout/reserved unknown. Not a complete surface unbind
 * or transition/synchronization proof; does not disable alpha test.
 * WM is a separate candidate. Not a complete depth state or upload; execution stays off.
 * Stable disjoint metadata required; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_depth_fields {
    uint32_t words[2][4];
    uint32_t known_bits[2][4];
    uint32_t buffer_words[8];
    uint32_t buffer_known_bits[8];
    uint32_t stencil_words[8];
    uint32_t stencil_known_bits[8];
    uint32_t hiz_words[5];
    uint32_t hiz_known_bits[5];
    uint32_t clear_words[3];
    uint32_t clear_known_bits[3];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_depth_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_depth_fields *fields);
int i915_tkernel_3d_verify_rcs_depth_fields(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_depth_fields *fields);

#define I915_TKERNEL_3D_RCS_DEPTH_TEST_FRAGMENT_DWORDS 8U
/* Partial RAM WM_DEPTH_STENCIL0..3, DEPTH_BOUNDS4..7, tests/writes off.
 * Reference modify-disable retained; references are not initialized.
 * ADL profile only; Mesa WA18019816803 is not applicable to ADL.
 * No NULL surfaces, alpha/HiZ operation state, prior state/sync proof or
 * execution permission. Inputs stable, output disjoint; errors unchanged. */
struct i915_tkernel_3d_rcs_depth_test_fragment {
    uint32_t words[I915_TKERNEL_3D_RCS_DEPTH_TEST_FRAGMENT_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_DEPTH_TEST_FRAGMENT_DWORDS];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_depth_test_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_depth_fields *depth,
    struct i915_tkernel_3d_rcs_depth_test_fragment *fragment);
int i915_tkernel_3d_verify_rcs_depth_test_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_depth_fields *depth,
    const struct i915_tkernel_3d_rcs_depth_test_fragment *fragment);

#define I915_TKERNEL_3D_RCS_PIXEL_DEPTH_FRAGMENT_DWORDS 29U
/* Partial RAM pixel state0..20, depth tests21..24, depth bounds25..28.
 * Reuses fixed ADL pixel/depth-test builders, no WA18019816803 on ADL.
 * No depth surfaces, dynamic blend pointers, PS, preceding state/sync,
 * upload or execution proof. Inputs stable, output disjoint; errors unchanged. */
struct i915_tkernel_3d_rcs_pixel_depth_fragment {
    uint32_t words[I915_TKERNEL_3D_RCS_PIXEL_DEPTH_FRAGMENT_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_PIXEL_DEPTH_FRAGMENT_DWORDS];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_pixel_depth_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_wm_fields *wm,
    const struct i915_tkernel_3d_rcs_sbe_fields *sbe,
    const struct i915_tkernel_3d_rcs_depth_fields *depth,
    struct i915_tkernel_3d_rcs_pixel_depth_fragment *fragment);
int i915_tkernel_3d_verify_rcs_pixel_depth_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_wm_fields *wm,
    const struct i915_tkernel_3d_rcs_sbe_fields *sbe,
    const struct i915_tkernel_3d_rcs_depth_fields *depth,
    const struct i915_tkernel_3d_rcs_pixel_depth_fragment *fragment);

#define I915_TKERNEL_3D_RCS_DEPTH_SURFACE_FRAGMENT_DWORDS 24U
/* Partial RAM NULL depth0..7, stencil8..15, HiZ16..20, clear params21..23.
 * Valid=0 clear params do NOT clear memory. No WM_DEPTH_STENCIL/DEPTH_BOUNDS,
 * prior surface transition/WA proof, cache sync, upload or execution.
 * Inputs stable, output disjoint; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_depth_surface_fragment {
    uint32_t words[I915_TKERNEL_3D_RCS_DEPTH_SURFACE_FRAGMENT_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_DEPTH_SURFACE_FRAGMENT_DWORDS];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_depth_surface_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_depth_fields *depth,
    struct i915_tkernel_3d_rcs_depth_surface_fragment *fragment);
int i915_tkernel_3d_verify_rcs_depth_surface_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_depth_fields *depth,
    const struct i915_tkernel_3d_rcs_depth_surface_fragment *fragment);

/* Separate dynamic-state page proposal after the SBA scratch page.
 * viewport_offset=64 is relative to dynamic_base; address=base+64.
 * base extends the existing partial SBA with dynamic base/modify/size1 page.
 * viewport data/masks reuse coordinates including guardband +/-512;
 * reserved viewport words6/7 remain unknown.
 * BLEND_STATE at byte128 uses the shared WM candidate's three dwords;
 * blend pointer is dynamic-base relative with Valid=1, not a GPU VA.
 * The following 96-byte slot is reserved by layout, not a complete state.
 * COLOR_CALC_STATE at byte256: FLOAT32 alpha ref0, blend constants0,
 * round-disable-function-disable0; reserved bits unknown. CC pointer Valid=1
 * is dynamic-base relative. No Gen8 stencil reference fields on Gen12.
 * No reservation, PPGTT mapping, full-page padding, upload, SBA synchronization
 * or live pointer application. Existing graphics11 request does NOT map this
 * page. Partial commands only; base gates remain closed. Stable inputs disjoint
 * from output required; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_viewport_candidate {
    struct i915_tkernel_3d_rcs_base_fields base;
    uint32_t viewport_words[16];
    uint32_t viewport_known_bits[16];
    uint32_t pointer_words[2];
    uint32_t pointer_known_bits[2];
    uint32_t dynamic_offset;
    uint32_t dynamic_base;
    uint32_t viewport_offset;
    uint32_t viewport_address;
    uint32_t blend_words[3];
    uint32_t blend_known_bits[3];
    uint32_t blend_pointer_words[2];
    uint32_t blend_pointer_known_bits[2];
    uint32_t blend_offset;
    uint32_t blend_address;
    uint32_t cc_words[6];
    uint32_t cc_known_bits[6];
    uint32_t cc_pointer_words[2];
    uint32_t cc_pointer_known_bits[2];
    uint32_t cc_offset;
    uint32_t cc_address;
};
int i915_tkernel_3d_build_rcs_viewport_candidate(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_viewport_candidate *candidate);
int i915_tkernel_3d_verify_rcs_viewport_candidate(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_viewport_candidate *candidate);
/* Same placement and state, with a 512x512 viewport for the MSAA2 layout. */
int i915_tkernel_3d_build_rcs_msaa2_viewport_candidate(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_tkernel_3d_rcs_viewport_candidate *candidate);
int i915_tkernel_3d_verify_rcs_msaa2_viewport_candidate(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_viewport_candidate *candidate);

#define I915_TKERNEL_3D_RCS_DYNAMIC_POINTER_FRAGMENT_DWORDS 6U
/* Partial RAM SF/CLIP viewport0, blend2, CC4 pointers. All are dynamic-base
 * relative, not GPU VAs. Collects pointers emitted separately by Iris; not a
 * complete draw sequence. Requires matching SBA, payload mapping and upload.
 * No live pointer application or execution permission. Inputs stable,
 * output disjoint; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_dynamic_pointer_fragment {
    uint32_t words[I915_TKERNEL_3D_RCS_DYNAMIC_POINTER_FRAGMENT_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_DYNAMIC_POINTER_FRAGMENT_DWORDS];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_dynamic_pointer_fragment(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_viewport_candidate *viewport,
    struct i915_tkernel_3d_rcs_dynamic_pointer_fragment *fragment);
int i915_tkernel_3d_verify_rcs_dynamic_pointer_fragment(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_viewport_candidate *viewport,
    const struct i915_tkernel_3d_rcs_dynamic_pointer_fragment *fragment);
/* MSAA2 variants accept only the 512x512 viewport candidate. */
int i915_tkernel_3d_build_rcs_msaa2_dynamic_pointer_fragment(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_viewport_candidate *viewport,
    struct i915_tkernel_3d_rcs_dynamic_pointer_fragment *fragment);
int i915_tkernel_3d_verify_rcs_msaa2_dynamic_pointer_fragment(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_viewport_candidate *viewport,
    const struct i915_tkernel_3d_rcs_dynamic_pointer_fragment *fragment);

#define I915_TKERNEL_3D_RCS_STARTUP_DWORDS 59U
/* Partial RAM command fragment, NOT an executable batch. Word offsets:
 * pipeline flush0, select6, L3 LRI7, SBA preflush10, SBA16, postflush38,
 * GT_MODE/remaining LRIs44..58. No protected transition, pixel hashing,
 * draw, completion or batch end. Unknown field masks retained.
 * All inputs verified against the same memory/metadata, stable and readable.
 * Output must be disjoint from inputs; errors leave output unchanged.
 * No allocation, mapping, upload, MMIO or live synchronization. */
struct i915_tkernel_3d_rcs_startup_fragment {
    uint32_t words[I915_TKERNEL_3D_RCS_STARTUP_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_STARTUP_DWORDS];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_startup_fragment(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_viewport_candidate *viewport,
    const struct i915_tkernel_3d_rcs_sba_sync_candidate *sync,
    const struct i915_tkernel_3d_rcs_context_lri *lri,
    struct i915_tkernel_3d_rcs_startup_fragment *fragment);
int i915_tkernel_3d_verify_rcs_startup_fragment(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_viewport_candidate *viewport,
    const struct i915_tkernel_3d_rcs_sba_sync_candidate *sync,
    const struct i915_tkernel_3d_rcs_context_lri *lri,
    const struct i915_tkernel_3d_rcs_startup_fragment *fragment);
/* MSAA2 variants accept only the 512x512 viewport candidate. */
int i915_tkernel_3d_build_rcs_msaa2_startup_fragment(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_viewport_candidate *viewport,
    const struct i915_tkernel_3d_rcs_sba_sync_candidate *sync,
    const struct i915_tkernel_3d_rcs_context_lri *lri,
    struct i915_tkernel_3d_rcs_startup_fragment *fragment);
int i915_tkernel_3d_verify_rcs_msaa2_startup_fragment(
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_viewport_candidate *viewport,
    const struct i915_tkernel_3d_rcs_sba_sync_candidate *sync,
    const struct i915_tkernel_3d_rcs_context_lri *lri,
    const struct i915_tkernel_3d_rcs_startup_fragment *fragment);

/* Separate 12-mapping RAM worksheet: graphics11 plus dynamic page at index11.
 * Same table labels/PAT3; all inactive entries zero. Never use as graphics11
 * or old smoke request. No allocation, live PTE update or execution permit.
 * Inputs stable/disjoint from output; errors leave output unchanged.
 * Keep the large request in static storage. */
int i915_tkernel_3d_build_rcs_viewport_ppgtt_request(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    struct i915_gpu_engine_ppgtt_request *request);
int i915_tkernel_3d_verify_rcs_viewport_ppgtt_request(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_gpu_engine_ppgtt_request *request);

/* Dynamic page, numeric little-endian dwords, ordinary RAM only.
 * Viewport at byte64, RT0 BLEND_STATE at byte128 and COLOR_CALC_STATE at
 * byte256 retain partial masks. Previous payload bytes must be regenerated.
 * Other words are exact zero
 * padding by payload policy, not validated hardware defaults.
 * candidate carries partial SBA/pointer and closed execution gates.
 * No generation stored: identical bytes reusable with another request label.
 * Does not include/validate the other eleven mapped pages' data or SF state.
 * Old graphics4 payload still requires graphics11; no combined upload exists.
 * Keep in static storage. Stable inputs disjoint from output required;
 * build errors leave output unchanged. Verifies unknown stored zeros too. */
struct i915_tkernel_3d_rcs_viewport_payload {
    struct i915_tkernel_3d_rcs_viewport_candidate candidate;
    uint32_t words[1024];
    uint32_t known_bits[1024];
};
int i915_tkernel_3d_build_rcs_viewport_payload(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_gpu_engine_ppgtt_request *request,
    struct i915_tkernel_3d_rcs_viewport_payload *payload);
int i915_tkernel_3d_verify_rcs_viewport_payload(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_tkernel_3d_rcs_viewport_payload *payload);
int i915_tkernel_3d_build_rcs_msaa2_viewport_payload(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_msaa2_layout *layout,
    const struct i915_gpu_engine_ppgtt_request *request,
    struct i915_tkernel_3d_rcs_viewport_payload *payload);
int i915_tkernel_3d_verify_rcs_msaa2_viewport_payload(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_msaa2_layout *layout,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_tkernel_3d_rcs_viewport_payload *payload);
/* Read-only request/page/partial-state + every PTE consistency check.
 * Generation labels are not lifetime/ownership evidence. No live mapping,
 * upload, context binding, readiness or execution permission is established. */
int i915_tkernel_3d_verify_rcs_viewport_bundle(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_tkernel_3d_rcs_viewport_payload *payload);

/* Numeric previous URB worksheet, NOT an authenticated hardware snapshot.
 * Stage order VS/HS/DS/GS; size in 64 bytes, start in 8 KiB, entries literal.
 * Only encoding ranges/device entry limits/granularity are checked, not
 * prior allocation overlap, live capacity or other pipeline state.
 * Unknown initial state (including size0) is rejected, not treated as reset. */
struct i915_tkernel_3d_rcs_urb_previous {
    uint32_t size[4];
    uint32_t entries[4];
    uint32_t start[4];
};
/* Mesa 24.3.0 WA16014912113 checks DS ONLY, not all preceding stages.
 * On DS change: four temporary old-size/start commands (VS256, others0),
 * HDC-only PIPE_CONTROL, then next.words. Otherwise temporary/flush arrays
 * and workaround_dwords are zero; next.words still applies.
 * required_render_urb_bytes covers target + temporary VS chunk end only,
 * not validity/capacity of the supplied previous state. Partial RAM only;
 * no state tracking, MMIO, cache visibility or submission. Gates stay closed.
 * Stable inputs disjoint from output required; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_urb_transition {
    uint32_t temporary_words[4][2];
    uint32_t temporary_known_bits[4][2];
    uint32_t flush_words[6];
    uint32_t flush_known_bits[6];
    struct i915_tkernel_3d_rcs_urb_fields next;
    uint32_t workaround_dwords;
    uint32_t required_render_urb_bytes;
};
int i915_tkernel_3d_build_rcs_urb_transition(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_urb_previous *previous,
    struct i915_tkernel_3d_rcs_urb_transition *transition);
int i915_tkernel_3d_verify_rcs_urb_transition(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_urb_previous *previous,
    const struct i915_tkernel_3d_rcs_urb_transition *transition);

#define I915_TKERNEL_3D_RCS_URB_FRAGMENT_DWORDS 22U
/* Partial RAM URB transition: optional temporary VS/HS/DS/GS + HDC flush,
 * then next VS/HS/DS/GS. dword_count is 8 or 22; unused tail words/masks zero.
 * Previous state must be supplied, not inferred from zeroed/unknown hardware.
 * required_render_urb_bytes is a capacity requirement, NOT capacity proof.
 * No SF programming, live-state provenance, upload or execution permission.
 * Inputs stable, output disjoint; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_urb_fragment {
    uint32_t words[I915_TKERNEL_3D_RCS_URB_FRAGMENT_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_URB_FRAGMENT_DWORDS];
    uint32_t dword_count;
    uint32_t required_render_urb_bytes;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_urb_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_urb_previous *previous,
    const struct i915_tkernel_3d_rcs_urb_transition *transition,
    struct i915_tkernel_3d_rcs_urb_fragment *fragment);
int i915_tkernel_3d_verify_rcs_urb_fragment(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_urb_previous *previous,
    const struct i915_tkernel_3d_rcs_urb_transition *transition,
    const struct i915_tkernel_3d_rcs_urb_fragment *fragment);

/* Separate little-endian numeric-dword payload candidate at source+64:
 * profile2 stores three float4 positions (48 bytes), profile3 stores three
 * interleaved float4 position/color pairs (96 bytes).
 * The old pixel vertices occupy source+0..47. This does NOT modify that page
 * or its zero padding in the old staging image. Canonical graphics request
 * verification proves only a numeric PPGTT mapping for the proposed address,
 * not a live mapping, reservation, upload, visibility or VF/URB readiness.
 * fields reuses the partial VF state above with VB address bits filled in.
 * All dependencies remain; stable inputs disjoint from output required;
 * errors leave output unchanged. No generation tag is stored in this payload.
 */
struct i915_tkernel_3d_rcs_vertex_payload {
    struct i915_tkernel_3d_rcs_vertex_fields fields;
    uint32_t offset;
    uint32_t words[24];
};
int i915_tkernel_3d_build_rcs_vertex_payload(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_gpu_engine_ppgtt_request *request,
    struct i915_tkernel_3d_rcs_vertex_payload *payload);
int i915_tkernel_3d_verify_rcs_vertex_payload(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_tkernel_3d_rcs_vertex_payload *payload);

#define I915_TKERNEL_3D_RCS_VERTEX_FRAGMENT_DWORDS 22U
/* Partial RAM vertex-input fragment: VB0 (5 words), VE5 (3 words for one
 * element or 5 for two), then instancing/SGVS/SGVS_2/topology/VF. No draw,
 * VF cache synchronization,
 * PTE verification or upload. Uses the strict graphics11 payload contract,
 * not viewport12; this does not change existing public request validation.
 * Inputs stable, output disjoint; errors leave output unchanged. */
struct i915_tkernel_3d_rcs_vertex_fragment {
    uint32_t words[I915_TKERNEL_3D_RCS_VERTEX_FRAGMENT_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_VERTEX_FRAGMENT_DWORDS];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_vertex_fragment(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_tkernel_3d_rcs_vertex_payload *payload,
    const struct i915_tkernel_3d_rcs_vf_fields *vf,
    struct i915_tkernel_3d_rcs_vertex_fragment *fragment);
int i915_tkernel_3d_verify_rcs_vertex_fragment(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_tkernel_3d_rcs_vertex_payload *payload,
    const struct i915_tkernel_3d_rcs_vf_fields *vf,
    const struct i915_tkernel_3d_rcs_vertex_fragment *fragment);

/* Verify the fixed VS input RAM bundle: canonical request, clip payload/VB,
 * VF controls, VS/PS fields and every PPGTT entry must agree with metadata.
 * This is not shader authentication or live URB/VF readiness. In particular,
 * URB entry count/start, upload/cache visibility and submission are absent.
 * Stable readable inputs required; no inputs are modified; gates stay closed.
 */
int i915_tkernel_3d_verify_rcs_vertex_input_bundle(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_tkernel_3d_rcs_vertex_payload *payload,
    const struct i915_tkernel_3d_rcs_vf_fields *vf,
    const struct i915_tkernel_3d_rcs_shader_fields *shader);

/* Read-only unified RAM consistency view; not an upload/submission object.
 * request is canonical viewport12. graphics/vertex bytes built with graphics11
 * are reusable because its first eleven mappings are unchanged; the render
 * verifier and its command views accept them against viewport12.
 * Legacy public payload/fragment APIs stay strict.
 * All pointed inputs must be stable/readable. No buffers are copied or written.
 * CLIP/RASTER/sample/drawing/SBE/depth/WM/inactive required with VF/shader/URB/SF.
 * None of these state pointers is optional. Completion binding and context
 * pool are also required; request labels are checked independently against
 * the binding using this bundle's generation and memory plan. This does not
 * reserve the slot or connect post-sync to an executable batch.
 * Verifies every page/state/PTE covered by these objects, not source padding,
 * target/completion/ring/context contents, URB transition or shader authenticity.
 * Partial states/unknown masks remain accepted with all execution gates closed.
 * No allocation, live PTE, upload/cache/TLB synchronization or readiness proof. */
struct i915_tkernel_3d_rcs_render_bundle {
    const struct i915_gpu_engine_ppgtt_request *request;
    const struct i915_gpu_engine_ppgtt_image *ppgtt;
    const struct i915_tkernel_3d_rcs_shader_binary *binary;
    const struct i915_tkernel_3d_rcs_graphics_payload *graphics;
    const struct i915_tkernel_3d_rcs_vertex_payload *vertex;
    const struct i915_tkernel_3d_rcs_viewport_payload *viewport;
    const struct i915_tkernel_3d_rcs_vf_fields *vf;
    const struct i915_tkernel_3d_rcs_shader_fields *shader;
    const struct i915_tkernel_3d_rcs_urb_fields *urb;
    const struct i915_tkernel_3d_rcs_sf_fields *sf;
    const struct i915_tkernel_3d_rcs_clip_fields *clip;
    const struct i915_tkernel_3d_rcs_raster_fields *raster;
    const struct i915_tkernel_3d_rcs_sample_fields *sample;
    const struct i915_tkernel_3d_rcs_drawing_fields *drawing;
    const struct i915_tkernel_3d_rcs_sbe_fields *sbe;
    const struct i915_tkernel_3d_rcs_depth_fields *depth;
    const struct i915_tkernel_3d_rcs_wm_fields *wm;
    const struct i915_tkernel_3d_rcs_inactive_fields *inactive;
    const struct i915_tkernel_3d_rcs_context_id_pool *context_pool;
    const struct i915_tkernel_3d_rcs_completion_binding *completion;
    const struct i915_tkernel_3d_rcs_binding_fields *binding;
    uint64_t fence_context;
    uint32_t software_context_id;
    uint32_t fence_seqno;
};
int i915_tkernel_3d_verify_rcs_render_bundle(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_render_bundle *bundle);

#define I915_TKERNEL_3D_RCS_FINISH_DWORDS 20U
/* Partial RAM fragment: direct triangle draw0..6, ISP disable7..12,
 * fixed-profile completion post-sync13..18, BATCH_BUFFER_END19.
 * Not a full batch or Mesa's complete fine-fence cache policy. Does not
 * establish preceding state, fresh completion, CPU visibility or retirement.
 * Same external request labels as completion binding; all inputs stable,
 * output disjoint. Errors leave output unchanged. No upload/MMIO/submit. */
struct i915_tkernel_3d_rcs_finish_fragment {
    uint32_t words[I915_TKERNEL_3D_RCS_FINISH_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_FINISH_DWORDS];
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    uint32_t reclaim_permitted;
};
int i915_tkernel_3d_build_rcs_finish_fragment(uint64_t generation,
    uint32_t software_context_id, uint64_t fence_context, uint32_t fence_seqno,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_vf_fields *vf,
    const struct i915_tkernel_3d_rcs_context_id_pool *pool,
    const struct i915_tkernel_3d_rcs_completion_binding *completion,
    struct i915_tkernel_3d_rcs_finish_fragment *fragment);
int i915_tkernel_3d_verify_rcs_finish_fragment(uint64_t generation,
    uint32_t software_context_id, uint64_t fence_context, uint32_t fence_seqno,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_vf_fields *vf,
    const struct i915_tkernel_3d_rcs_context_id_pool *pool,
    const struct i915_tkernel_3d_rcs_completion_binding *completion,
    const struct i915_tkernel_3d_rcs_finish_fragment *fragment);

/* Read-only address-bearing command view tied to a verified render bundle.
 * All five pointers required. Same memory/metadata, payload layout, dynamic
 * page, RT binding and external completion labels are checked together.
 * Does not order/concatenate fragments, authenticate shader binaries, cover
 * other state fragments, upload or establish execution/retirement readiness.
 * All pointed inputs stable/readable; no inputs are modified. */
struct i915_tkernel_3d_rcs_render_command_bundle {
    const struct i915_tkernel_3d_rcs_shader_layout *layout;
    const struct i915_tkernel_3d_rcs_shader_fragment *shader;
    const struct i915_tkernel_3d_rcs_dynamic_pointer_fragment *dynamic;
    const struct i915_tkernel_3d_rcs_binding_fragment *binding;
    const struct i915_tkernel_3d_rcs_finish_fragment *finish;
};
int i915_tkernel_3d_verify_rcs_render_command_bundle(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_render_bundle *render,
    const struct i915_tkernel_3d_rcs_render_command_bundle *commands);

/* Read-only state command view, verified with render + address command views.
 * All ten pointers required. Previous URB is a numeric worksheet, not an
 * authenticated hardware snapshot. Canonical next URB and render->urb are
 * both checked against the same fixed metadata profile.
 * No ordering/concatenation, startup/vertex commands, live capacity/state,
 * upload, submission or retirement proof. Inputs stable/readable, no writes. */
struct i915_tkernel_3d_rcs_state_command_bundle {
    const struct i915_tkernel_3d_rcs_context_init_fragment *context;
    const struct i915_tkernel_3d_rcs_raster_fragment *raster;
    const struct i915_tkernel_3d_rcs_sample_fragment *sample;
    const struct i915_tkernel_3d_rcs_pixel_depth_fragment *pixel_depth;
    const struct i915_tkernel_3d_rcs_depth_surface_fragment *depth_surface;
    const struct i915_tkernel_3d_rcs_preempt_enable_fragment *preempt;
    const struct i915_tkernel_3d_rcs_inactive_transition_fragment *inactive;
    const struct i915_tkernel_3d_rcs_urb_previous *previous;
    const struct i915_tkernel_3d_rcs_urb_transition *transition;
    const struct i915_tkernel_3d_rcs_urb_fragment *urb;
};
int i915_tkernel_3d_verify_rcs_state_command_bundle(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_render_bundle *render,
    const struct i915_tkernel_3d_rcs_render_command_bundle *commands,
    const struct i915_tkernel_3d_rcs_state_command_bundle *states);

/* Read-only startup/vertex view, checked after the state/address/render views.
 * All four pointers required. Startup uses render's viewport candidate.
 * Vertex fragment bytes built with graphics11 are reused against render's
 * canonical viewport12 request; legacy public vertex APIs remain strict.
 * No complete batch, ordering, live synchronization or readiness proof.
 * Inputs stable/readable; no writes, upload, submission or retirement. */
struct i915_tkernel_3d_rcs_pipeline_command_bundle {
    const struct i915_tkernel_3d_rcs_sba_sync_candidate *sync;
    const struct i915_tkernel_3d_rcs_context_lri *lri;
    const struct i915_tkernel_3d_rcs_startup_fragment *startup;
    const struct i915_tkernel_3d_rcs_vertex_fragment *vertex;
};
int i915_tkernel_3d_verify_rcs_pipeline_command_bundle(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_render_bundle *render,
    const struct i915_tkernel_3d_rcs_render_command_bundle *commands,
    const struct i915_tkernel_3d_rcs_state_command_bundle *states,
    const struct i915_tkernel_3d_rcs_pipeline_command_bundle *pipeline);

enum i915_tkernel_3d_rcs_batch_source {
    I915_TKERNEL_3D_RCS_BATCH_STARTUP,
    I915_TKERNEL_3D_RCS_BATCH_CONTEXT,
    I915_TKERNEL_3D_RCS_BATCH_BINDING,
    I915_TKERNEL_3D_RCS_BATCH_DYNAMIC,
    I915_TKERNEL_3D_RCS_BATCH_URB,
    I915_TKERNEL_3D_RCS_BATCH_SAMPLE,
    I915_TKERNEL_3D_RCS_BATCH_SHADER,
    I915_TKERNEL_3D_RCS_BATCH_INACTIVE,
    I915_TKERNEL_3D_RCS_BATCH_RASTER,
    I915_TKERNEL_3D_RCS_BATCH_PIXEL_DEPTH,
    I915_TKERNEL_3D_RCS_BATCH_DEPTH_SURFACE,
    I915_TKERNEL_3D_RCS_BATCH_VERTEX,
    I915_TKERNEL_3D_RCS_BATCH_FINISH
};
#define I915_TKERNEL_3D_RCS_BATCH_SPANS 20U
struct i915_tkernel_3d_rcs_batch_span {
    uint32_t source;
    uint32_t first_dword;
    uint32_t dword_count;
    uint32_t destination_dword;
};
/* Numeric partial schedule, NOT an executable batch or an upload object.
 * Selects/reorders existing fragment ranges; SAMPLE_PATTERN comes only from
 * context, topology precedes VB, and constants precede the PS binding pointer.
 * Only the URB transition is validated here. Other fragments must separately
 * pass pipeline_command_bundle verification before any later assembly.
 * Missing context state (including pixel hashing), synchronization and live
 * readiness are not supplied by this plan. No GPU addresses are stored.
 * All dependencies remain. Stable inputs disjoint from output required;
 * errors leave output unchanged. No writes in verify, no MMIO or submission. */
struct i915_tkernel_3d_rcs_batch_plan {
    struct i915_tkernel_3d_rcs_batch_span spans[I915_TKERNEL_3D_RCS_BATCH_SPANS];
    uint32_t dword_count;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_batch_plan(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_urb_previous *previous,
    const struct i915_tkernel_3d_rcs_urb_transition *transition,
    struct i915_tkernel_3d_rcs_batch_plan *plan);
int i915_tkernel_3d_verify_rcs_batch_plan(
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_urb_previous *previous,
    const struct i915_tkernel_3d_rcs_urb_transition *transition,
    const struct i915_tkernel_3d_rcs_batch_plan *plan);

/* v3's 561-dword plan plus the 14-dword URB workaround. */
#define I915_TKERNEL_3D_RCS_BATCH_CANDIDATE_DWORDS 575U
/* Partial ordinary-RAM assembly, not an executable batch. Copies words AND
 * masks verbatim, including zero-mask stored bits; unused tail is zero.
 * Requires valid plan and complete pipeline command views. All inputs,
 * including transitive payloads and shader bytes, stable/readable and disjoint
 * from output. Build failures leave output intact; verify never writes.
 * Keep in static storage. No shared scratch, upload, MMIO or submission.
 * Missing state/synchronization remain unresolved; execution stays disabled. */
struct i915_tkernel_3d_rcs_batch_candidate {
    uint32_t words[I915_TKERNEL_3D_RCS_BATCH_CANDIDATE_DWORDS];
    uint32_t known_bits[I915_TKERNEL_3D_RCS_BATCH_CANDIDATE_DWORDS];
    uint32_t dword_count;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_batch_candidate(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_render_bundle *render,
    const struct i915_tkernel_3d_rcs_render_command_bundle *commands,
    const struct i915_tkernel_3d_rcs_state_command_bundle *states,
    const struct i915_tkernel_3d_rcs_pipeline_command_bundle *pipeline,
    const struct i915_tkernel_3d_rcs_batch_plan *plan,
    struct i915_tkernel_3d_rcs_batch_candidate *candidate);
int i915_tkernel_3d_verify_rcs_batch_candidate(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_tkernel_3d_rcs_shader_metadata *metadata,
    const struct i915_tkernel_3d_rcs_render_bundle *render,
    const struct i915_tkernel_3d_rcs_render_command_bundle *commands,
    const struct i915_tkernel_3d_rcs_state_command_bundle *states,
    const struct i915_tkernel_3d_rcs_pipeline_command_bundle *pipeline,
    const struct i915_tkernel_3d_rcs_batch_plan *plan,
    const struct i915_tkernel_3d_rcs_batch_candidate *candidate);

/* Numeric mask inventory only, NOT candidate verification or readiness.
 * Counts all unmarked bits, including reserved bits; not unresolved hardware
 * fields. Excludes unused tail. first_partial_dword is dword_count if none.
 * unknown_set_bits counts stored 1 bits outside known_bits, not permission
 * to clear them. Caller must separately verify the complete candidate.
 * Stable readable candidate, disjoint output; errors leave output intact. */
struct i915_tkernel_3d_rcs_batch_mask_inventory {
    uint32_t dword_count;
    uint32_t fully_known_dwords;
    uint32_t partially_known_dwords;
    uint32_t unmarked_dwords;
    uint32_t known_bits;
    uint32_t unmarked_bits;
    uint32_t unknown_set_bits;
    uint32_t first_partial_dword;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_inspect_rcs_batch_masks(
    const struct i915_tkernel_3d_rcs_batch_candidate *candidate,
    struct i915_tkernel_3d_rcs_batch_mask_inventory *inventory);

#define I915_TKERNEL_3D_STAGING_PAGES \
    (I915_GPU_ENGINE_PPGTT_TABLES + 27U)
/* Packed ordinary-RAM candidate, NOT a DMA backing pointer or upload API.
 * Offsets label distinct 4 KiB destinations: status, 14-page context,
 * workaround, 4-page ring, batch, completion, four background-filled target
 * pages, source vertex page, and PPGTT tables. The target contents are
 * only an initial RAM candidate, not a hardware clear. Guards and unused
 * destination/context capacity are absent, not zeroed.
 * Context state occupies context page 1 (after PPHWSP); unused words in
 * included pages are zero. Unknown context/workaround data remain unresolved.
 * GGTT PTEs are NOT in this payload. All dependencies remain, execution=0.
 * Keep in static storage. No physical memory, callbacks, MMIO or allocation.
 * Inputs stable and disjoint from output; build leaves output intact on error. */
struct i915_tkernel_3d_rcs_staging {
    uint64_t generation;
    uint32_t page_count;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
    uint32_t offsets[I915_TKERNEL_3D_STAGING_PAGES];
    uint32_t words[I915_TKERNEL_3D_STAGING_PAGES][1024];
};
int i915_tkernel_3d_build_rcs_staging(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_tkernel_3d_rcs_smoke *smoke,
    struct i915_tkernel_3d_rcs_staging *image);
int i915_tkernel_3d_verify_rcs_staging(uint64_t generation,
    const struct i915_gpu_engine_memory_plan *memory,
    const struct i915_gpu_engine_ppgtt_request *request,
    const struct i915_gpu_engine_ppgtt_image *ppgtt,
    const struct i915_tkernel_3d_rcs_smoke *smoke,
    const struct i915_tkernel_3d_rcs_staging *image);

#if defined(GPU_TEST_3D_RCS_TRIANGLE) && GPU_TEST_3D_RCS_TRIANGLE
#define I915_TKERNEL_3D_CUBE_CAPTURE_BYTES 512U
#define I915_TKERNEL_3D_CUBE_CAPTURE_COUNTER 768U
/* RAM-only private experimental assembly, NOT an executable/approved batch.
 * Reuses the fixed shader profile and private triangle state assembly under
 * the driver lock. Refuses retained engine state; never maps/uploads/submits.
 * generation is a numeric worksheet tag, not live ownership authentication.
 * Keep in static storage. No runtime entry dispatches this bundle.
 * All dependencies/execution gates remain closed. Build errors leave output
 * unchanged. Verify rebuilds and compares the entire bundle.
 * Capture spans scratch+256..767, counter at +768; 288 used bytes followed
 * by 224 sentinel bytes. No existing triangle payload/verifier is modified. */
struct i915_tkernel_3d_rcs_cube_bundle {
    struct i915_tkernel_3d_rcs_staging staging;
    struct i915_tkernel_3d_rcs_graphics_payload graphics;
    struct i915_tkernel_3d_rcs_cube_candidate cube;
    uint32_t vertex_buffer_dword;
    uint32_t primitive_dword;
    uint32_t stream_output_dword;
    uint32_t capture_offset;
    uint32_t capture_bytes;
    uint32_t capture_counter;
    uint32_t missing_dependencies;
    uint32_t execution_permitted;
};
int i915_tkernel_3d_build_rcs_cube_bundle(uint64_t generation,
    struct i915_tkernel_3d_rcs_cube_bundle *bundle);
int i915_tkernel_3d_verify_rcs_cube_bundle(uint64_t generation,
    const struct i915_tkernel_3d_rcs_cube_bundle *bundle);
/* Ordinary CPU RAM readback checks only. They neither perform cache
 * invalidation nor establish GPU completion/retirement. Capture input is
 * 512 bytes of float4 output plus a separate byte count, allowing any vertex
 * order with duplicate multiplicities preserved. No result or pixel writes. */
int i915_tkernel_3d_verify_cube_capture(const uint32_t *capture,
    uint32_t capture_bytes, uint32_t written_bytes);
#endif

/* Builds and verifies candidates in static RAM under the driver lock.
 * Requires initialized ADL-N with no retained engine state. No GPU submission. */
int i915_tkernel_3d_diagnose_rcs_smoke(void);

struct i915_tkernel_3d_test_vertex {
    float x, y, z, w;
};

/* Screen-space vertices, top-left origin, XRGB8888, single sample at pixel
 * center, top-left fill rule, no culling/blending/depth/MSAA. These are test
 * inputs, not an Intel GPU command or shader binary. */
extern const struct i915_tkernel_3d_test_vertex
    i915_tkernel_3d_test_vertices[3];

struct i915_tkernel_3d_test_result {
    uint32_t compared_pixels;
    uint32_t triangle_pixels;
    uint32_t mismatched_pixels;
    uint32_t first_x;
    uint32_t first_y;
    uint32_t expected;
    uint32_t observed;
};

/* CPU-only test support, NOT a software rendering fallback. Caller exclusively
 * owns ordinary CPU-visible RAM containing 64x64 pixels; stride/bytes are in
 * bytes, pointer and stride must be 4-byte aligned. Padding is never accessed.
 * Do not access memory still in use by a GPU. For GPU readback, first complete
 * the request and establish CPU visibility using the future RCS backend.
 * Invalid inputs are logged and leave pixels/result unchanged.
 * Clear fills background only; verify compares every pixel and returns
 * ERR_MISMATCH on any difference. Successful verification alone does not
 * establish that a GPU executed anything. The result must not overlap the
 * pixel buffer. */
int i915_tkernel_3d_test_clear(uint32_t *pixels, uint32_t bytes,
                              uint32_t stride);
int i915_tkernel_3d_test_verify(const uint32_t *pixels, uint32_t bytes,
                               uint32_t stride,
                               struct i915_tkernel_3d_test_result *result);
/* Cube silhouette oracle: opaque red inside, existing background outside.
 * Same CPU-visible RAM/stride/non-overlap contract as test_verify().
 * Fixed orthographic silhouette, not GPU execution evidence. */
int i915_tkernel_3d_test_verify_cube(const uint32_t *pixels, uint32_t bytes,
    uint32_t stride, struct i915_tkernel_3d_test_result *result);
int i915_tkernel_3d_test_verify_cube_faces(const uint32_t *pixels, uint32_t bytes,
    uint32_t stride, struct i915_tkernel_3d_test_result *result);
/* 512x512 single-sample raster oracle for the dedicated one-shot mode. */
int i915_tkernel_3d_test_verify_cube_faces_512(const uint32_t *pixels,
    uint32_t bytes, uint32_t stride, struct i915_tkernel_3d_test_result *result);

#endif
