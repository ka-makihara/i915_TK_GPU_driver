# i915_TK_GPU_driver

Experimental Intel i915 GPU and 3D rendering support for T-Kernel on ACRN
UserVMs running on Alder Lake systems.

## Contents

- `etkernel-launch/files/` contains the eT-Kernel integration, i915 engine and
  rendering sources, shader headers/tools, OBJ/MTL examples, host-side tests,
  and the GPU library manual. The flat layout is retained because the sources
  include one another by filename.
- `tools/servicevm/` contains a host-only GPU resource handoff policy model and
  its tests. It does not control hardware or establish that DMA has stopped.

The eT-Kernel sources are not a standalone Linux driver. A target build needs
the matching eT-Kernel SDK/eBinder environment and the ACRN-specific memory,
PCI, and GPU setup described in `etkernel-launch/files/i915_gpu_lib_manual.md`.
The direct GPU path is experimental and must not be treated as a general
purpose or production-ready GPU driver.

## Host-side tests

From `etkernel-launch/files/`:

```sh
python3 -m unittest test_i915_gpu_3d.py test_i915_obj_model.py
```

From `tools/servicevm/`:

```sh
python3 -m unittest test_gpu_handoff_model.py
```

These tests validate host-side models and source behavior; they do not replace
target builds or hardware validation.
