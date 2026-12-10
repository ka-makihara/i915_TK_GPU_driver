static void cst_pci_window_error(const char *operation, bios_error_t error)
{
    cst_puts("PCI_WINDOW_V1: ERROR ");
    cst_puts(operation);
    cst_puts(" error=");
    cst_puthex((unsigned int)error, 8);
    cst_puts("\r\n");
}

#if I915_AMP_PFE_WINDOW_OBSERVE || I915_GPU_1060_WINDOW
static int cst_pci_window_ram_overlap(unsigned long long base,
                                      unsigned long long size)
{
    return base > 0x100000000ULL || size > 0x100000000ULL - base ||
        (size != 0U && base < I915_AMP_PFE_PCI_START &&
         base + size > 0x40000000ULL);
}
#endif

static int cst_pci_window_observe_report(void)
{
    bios_pci_info_t info;
    bios_pci_cpu2pci_info_t c2p;
    bios_pci_pci2cpu_info_t p2c;
    bios_error_t error;
    bios_int_t i;

    cst_puts("PCI_WINDOW_V1: BEGIN; BIOS metadata only, no ownership decision\r\n");
    error = bios_pci_about(&info);
    if (error != bios_error_OK) {
        cst_pci_window_error("about", error);
        return -1;
    }
    if (info.cpu2pciCount < 0 || info.cpu2pciCount > 16 ||
        info.pci2cpuCount < 0 || info.pci2cpuCount > 16) {
        cst_puts("PCI_WINDOW_V1: ERROR unsupported window count\r\n");
        return -1;
    }
#if I915_AMP_PFE_WINDOW_OBSERVE || I915_GPU_1060_WINDOW
    if (info.cpu2pciCount == 0 || info.pci2cpuCount == 0) {
        cst_puts("PCI_WINDOW_V1: ERROR missing memory0 window\r\n");
        return -1;
    }
#endif
    cst_puts("PCI_WINDOW_V1: access8=");
    cst_puthex((unsigned int)info.accessible8, 8);
    cst_puts(" access16=");
    cst_puthex((unsigned int)info.accessible16, 8);
    cst_puts(" access32=");
    cst_puthex((unsigned int)info.accessible32, 8);
    cst_puts(" c2p_count=");
    cst_puthex((unsigned int)info.cpu2pciCount, 8);
    cst_puts(" p2c_count=");
    cst_puthex((unsigned int)info.pci2cpuCount, 8);
    cst_puts("\r\n");
    for (i = 0; i < info.cpu2pciCount; i++) {
        error = bios_pci_aboutCPU2PCIWindow(i, &c2p);
        if (error != bios_error_OK) {
            cst_pci_window_error("cpu2pci", error);
            return -1;
        }
        cst_puts("PCI_WINDOW_V1: cpu2pci index=");
        cst_puthex((unsigned int)i, 8);
        cst_puts(" kind=");
        cst_puthex((unsigned int)c2p.kind, 8);
        cst_puts(" prefetch=");
        cst_puthex((unsigned int)c2p.prefetchable, 8);
        cst_puts(" pci=");
        cst_puthex((unsigned int)c2p.pciAddress, 8);
        cst_puts(" cpu=");
        cst_puthex((unsigned int)c2p.cpuAddress, 8);
        cst_puts(" size=");
        cst_puthex((unsigned int)c2p.size, 8);
        cst_puts(" unassigned=");
        cst_puthex((unsigned int)c2p.unassignedSize, 8);
        cst_puts("\r\n");
#if I915_AMP_PFE_WINDOW_OBSERVE || I915_GPU_1060_WINDOW
        if ((c2p.kind != bios_pci_cpu2pci_kind_IO &&
             c2p.kind != bios_pci_cpu2pci_kind_MEMORY) ||
            (i == 0 && (c2p.kind != bios_pci_cpu2pci_kind_MEMORY ||
                        c2p.cpuAddress != I915_AMP_PFE_PCI_START ||
                        c2p.pciAddress != I915_AMP_PFE_PCI_START ||
                        c2p.size != I915_AMP_PFE_PCI_SIZE)) ||
            (c2p.kind == bios_pci_cpu2pci_kind_MEMORY &&
             (cst_pci_window_ram_overlap(c2p.cpuAddress, c2p.size) ||
              cst_pci_window_ram_overlap(c2p.pciAddress, c2p.size)))) {
            cst_puts("PCI_WINDOW_V1: ERROR candidate CPU-to-PCI window\r\n");
            return -1;
        }
#endif
    }
    for (i = 0; i < info.pci2cpuCount; i++) {
        error = bios_pci_aboutPCI2CPUWindow(i, &p2c);
        if (error != bios_error_OK) {
            cst_pci_window_error("pci2cpu", error);
            return -1;
        }
        cst_puts("PCI_WINDOW_V1: pci2cpu index=");
        cst_puthex((unsigned int)i, 8);
        cst_puts(" pci=");
        cst_puthex((unsigned int)p2c.pciAddress, 8);
        cst_puts(" cpu=");
        cst_puthex((unsigned int)p2c.cpuAddress, 8);
        cst_puts(" size=");
        cst_puthex((unsigned int)p2c.size, 8);
        cst_puts("\r\n");
#if I915_AMP_PFE_WINDOW_OBSERVE || I915_GPU_1060_WINDOW
        if ((i == 0 && (p2c.cpuAddress != I915_AMP_PFE_PCI_START ||
                        p2c.pciAddress != I915_AMP_PFE_PCI_START ||
                        p2c.size != I915_AMP_PFE_PCI_SIZE)) ||
            cst_pci_window_ram_overlap(p2c.cpuAddress, p2c.size) ||
            cst_pci_window_ram_overlap(p2c.pciAddress, p2c.size)) {
            cst_puts("PCI_WINDOW_V1: ERROR candidate PCI-to-CPU window\r\n");
            return -1;
        }
#endif
    }
    cst_puts("PCI_WINDOW_V1: COMPLETE; no ownership decision\r\n");
    return 0;
}
