# i915_TK_GPU_driver

[日本語](README.md) | English

Experimental Intel i915 GPU and 3D rendering support for T-Kernel on ACRN
UserVMs running on Alder Lake systems.

## Contents

- [`etkernel-launch/files/`](etkernel-launch/files/) contains the eT-Kernel
  integration, i915 engine and rendering sources, shader headers and
  generators, OBJ/MTL examples, host-side tests, and the GPU library manual.
  The original flat layout is retained because the sources include one
  another by filename.
- [`tools/servicevm/`](tools/servicevm/) contains a host-only GPU resource
  handoff policy model and its tests. It does not control hardware or prove
  that DMA has stopped or that resources are safely owned.

## Build and limitations

The eT-Kernel sources are not a standalone Linux driver. A target build
requires the matching eT-Kernel SDK/eBinder environment and ACRN-specific
memory, PCI, and GPU setup. See the
[GPU library manual](etkernel-launch/files/i915_gpu_lib_manual.md).

The direct GPU path is experimental. It is not a general-purpose or
production-ready driver, and it does not guarantee safe resource retirement
or reuse, or complete hardware validation.

## Host-side tests

Run from `etkernel-launch/files/`:

```sh
python3 -m unittest test_i915_gpu_3d.py test_i915_obj_model.py
```

Run from `tools/servicevm/`:

```sh
python3 -m unittest test_gpu_handoff_model.py
```

These tests validate host-side models and source behavior; they do not replace
target builds or hardware validation.
