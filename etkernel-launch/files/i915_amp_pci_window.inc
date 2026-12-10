#if I915_AMP_PFE_WINDOW_OBSERVE || I915_GPU_1060_WINDOW
    if (p_pci_start_ < I915_AMP_PFE_PCI_START) {
        p_pci_start_ = I915_AMP_PFE_PCI_START;
    }
#endif
