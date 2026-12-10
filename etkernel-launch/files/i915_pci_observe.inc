static int cst_pci_observe_read(unsigned int device, unsigned int function,
                                unsigned int offset, bios_uint32_t *value)
{
    bios_pci_config_index_t index;
    bios_error_t error;

    index.word = 0U;
    index.byte.deviceNo = device;
    index.byte.functionNo = function;
    index.byte.registerNo = offset;
    error = bios_pci_readConfig32(index, value);
    if (error == bios_error_OK)
        return 0;
    cst_puts("\r\nPCI_OBS_V1: ERROR device=");
    cst_puthex(device, 2);
    cst_puts(" function=");
    cst_puthex(function, 1);
    cst_puts(" offset=");
    cst_puthex(offset, 2);
    cst_puts(" error=");
    cst_puthex((unsigned int)error, 8);
    cst_puts("\r\n");
    return -1;
}

static void cst_pci_observe_report(void)
{
    static const unsigned char endpoint_offsets[] =
        {0x04, 0x08, 0x10, 0x14, 0x18, 0x1c, 0x20, 0x24, 0x30};
    static const unsigned char bridge_offsets[] =
        {0x04, 0x08, 0x10, 0x14, 0x18, 0x1c, 0x20, 0x24, 0x28, 0x2c, 0x30, 0x38};
    bios_uint8_t max_bus;
    bios_uint32_t id, header, value, check;
    bios_error_t error;
    unsigned int device, function, type, i, count, found = 0U;
    int partial = 0;
    const unsigned char *offsets;

    cst_puts("PCI_OBS_V1: BEGIN; bus0 raw registers only, no size or ownership decision\r\n");
    error = bios_pci_getMaxBusNo(&max_bus);
    if (error != bios_error_OK) {
        cst_puts("PCI_OBS_V1: ERROR max_bus error=");
        cst_puthex((unsigned int)error, 8);
        cst_puts("\r\n");
        return;
    }
    cst_puts("PCI_OBS_V1: max_bus=");
    cst_puthex(max_bus, 2);
    cst_puts("\r\n");
    if (max_bus != 0U)
        partial = 1;
    for (device = 0U; device < 32U; device++) {
        for (function = 0U; function < 8U; function++) {
            if (cst_pci_observe_read(device, function, 0U, &id) != 0)
                return;
            if ((id & 0xffffU) == 0xffffU)
                continue;
            if ((id & 0xffffU) == 0U) {
                cst_puts("PCI_OBS_V1: ERROR invalid vendor ID\r\n");
                return;
            }
            if (cst_pci_observe_read(device, function, 0x0cU, &header) != 0)
                return;
            type = (header >> 16) & 0x7fU;
            if (type == 0U) {
                offsets = endpoint_offsets;
                count = sizeof(endpoint_offsets);
            } else if (type == 1U) {
                offsets = bridge_offsets;
                count = sizeof(bridge_offsets);
                partial = 1;
            } else {
                cst_puts("PCI_OBS_V1: ERROR unsupported header device=");
                cst_puthex(device, 2);
                cst_puts(" function=");
                cst_puthex(function, 1);
                cst_puts(" header=");
                cst_puthex(header, 8);
                cst_puts("\r\n");
                return;
            }
            cst_puts("PCI_OBS_V1: device=");
            cst_puthex(device, 2);
            cst_puts(" function=");
            cst_puthex(function, 1);
            cst_puts(" id=");
            cst_puthex(id, 8);
            cst_puts(" header=");
            cst_puthex(header, 8);
            for (i = 0U; i < count; i++) {
                if (cst_pci_observe_read(device, function, offsets[i], &value) != 0)
                    return;
                cst_puts(" r");
                cst_puthex(offsets[i], 2);
                cst_puts("=");
                cst_puthex(value, 8);
            }
            if (cst_pci_observe_read(device, function, 0U, &check) != 0)
                return;
            if (check != id) {
                cst_puts("\r\nPCI_OBS_V1: ERROR device identity changed\r\n");
                return;
            }
            if (cst_pci_observe_read(device, function, 0x0cU, &check) != 0)
                return;
            if (check != header) {
                cst_puts("\r\nPCI_OBS_V1: ERROR device header changed\r\n");
                return;
            }
            cst_puts("\r\n");
            found++;
        }
    }
    if (found == 0U) {
        cst_puts("PCI_OBS_V1: ERROR no bus0 functions\r\n");
    } else if (partial) {
        cst_puts("PCI_OBS_V1: PARTIAL; other buses or bridge not scanned\r\n");
    } else {
        cst_puts("PCI_OBS_V1: COMPLETE bus0; no size or ownership decision\r\n");
    }
}
