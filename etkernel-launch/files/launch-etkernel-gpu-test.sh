#!/bin/bash
#
# launch-etkernel-gpu-test.sh - Launch eT-Kernel with Intel GPU passthrough.
#
# Usage:
#   launch-etkernel-gpu-test.sh [PCI_BDF]
#
# PCI_BDF defaults to 00:02.0 and may include the 0000 domain.

set -euo pipefail

if [ "${ETKERNEL_CLOCK_BASELINE_ONLY:-0}" != "0" ]; then
    echo "ERROR: clock baseline requires the non-GPU launcher; not touching GPU." >&2
    exit 1
fi
restart_existing="${ETKERNEL_GPU_RESTART_EXISTING:-0}"
if [ "$restart_existing" != 0 ] && [ "$restart_existing" != 1 ]; then
    echo "ERROR: ETKERNEL_GPU_RESTART_EXISTING must be 0 or 1." >&2
    exit 1
fi
unset ETKERNEL_GPU_RESTART_EXISTING

requested_bdf="${1:-00:02.0}"
if [[ "$requested_bdf" =~ ^[[:xdigit:]]{4}:[[:xdigit:]]{2}:[[:xdigit:]]{2}\.[[:xdigit:]]$ ]]; then
    if [ "${requested_bdf:0:4}" != "0000" ]; then
        echo "ERROR: only PCI domain 0000 is supported" >&2
        exit 1
    fi
    gpu_bdf=${requested_bdf#*:}
elif [[ "$requested_bdf" =~ ^[[:xdigit:]]{2}:[[:xdigit:]]{2}\.[[:xdigit:]]$ ]]; then
    gpu_bdf="$requested_bdf"
else
    echo "ERROR: invalid PCI BDF: $requested_bdf" >&2
    exit 1
fi
gpu_bdf=${gpu_bdf,,}
gpu_sysfs="/sys/bus/pci/devices/0000:$gpu_bdf"
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
common_script="$script_dir/launch-etkernel-test.sh"

if [ "$(id -u)" -ne 0 ]; then
    echo "ERROR: run this script as root on the Service VM" >&2
    exit 1
fi
if [ ! -d "$gpu_sysfs" ]; then
    echo "ERROR: GPU PCI device does not exist: $gpu_sysfs" >&2
    exit 1
fi
if ! gpu_vendor=$(cat "$gpu_sysfs/vendor" 2>/dev/null) ||
   [ "${gpu_vendor,,}" != "0x8086" ]; then
    echo "ERROR: expected Intel GPU vendor 0x8086 at $gpu_sysfs" >&2
    exit 1
fi
if ! gpu_device=$(cat "$gpu_sysfs/device" 2>/dev/null) ||
   [ "${gpu_device,,}" != "0x46d2" ]; then
    echo "ERROR: expected ADL-N GPU device 0x46d2 at $gpu_sysfs" >&2
    exit 1
fi
if [ ! -x "$common_script" ]; then
    echo "ERROR: common launch script is unavailable: $common_script" >&2
    exit 1
fi
valid_acrn_state()
{
    printf '%s\n' "$1" | awk '
        NR == 1 && $0 == "There are no VMs" { empty = 1; next }
        empty || NF != 2 || ($2 != "started" && $2 != "stopped") { invalid = 1 }
        END { exit (NR == 0 || invalid) }'
}

if ! acrn_state=$(acrnctl list 2>&1) || ! valid_acrn_state "$acrn_state"; then
    printf '%s\n' "$acrn_state" >&2
    echo "ERROR: cannot verify ACRN VM state." >&2
    exit 1
fi
if [ "$restart_existing" = 1 ] && ! printf '%s\n' "$acrn_state" |
    awk 'NF >= 2 && $0 != "There are no VMs" && $2 != "stopped" &&
        !($1 == "User_VM_Core1" && $2 == "started") { exit 1 }'; then
    echo "ERROR: another UserVM is active or VM state is uncertain; launch aborted." >&2
    exit 1
fi
if [ "$restart_existing" = 1 ] && printf '%s\n' "$acrn_state" |
   grep -Eq '^User_VM_Core1[[:space:]]+started([[:space:]]|$)'; then
    state_file=/run/acrn/User_VM_Core1.gpu_bdf
    if [ ! -r "$state_file" ] || [ "$(cat "$state_file")" != "0000:$gpu_bdf" ]; then
        echo "ERROR: existing UserVM GPU identity missing or mismatched; not stopping." >&2
        exit 1
    fi
    if [ ! -x /usr/sbin/restore-servicevm-display ]; then
        echo "ERROR: display recovery utility unavailable; not stopping." >&2
        exit 1
    fi
    echo "GPU_HANDOFF: stopping previous User_VM_Core1 before launch"
    if ! /usr/sbin/restore-servicevm-display etkernel "0000:$gpu_bdf"; then
        echo "ERROR: previous UserVM recovery failed; launch aborted." >&2
        exit 1
    fi
    if ! acrn_state=$(acrnctl list 2>&1) || ! valid_acrn_state "$acrn_state"; then
        printf '%s\n' "$acrn_state" >&2
        echo "ERROR: cannot verify ACRN VM state after recovery." >&2
        exit 1
    fi
    if ! printf '%s\n' "$acrn_state" |
        awk 'NF >= 2 && $0 != "There are no VMs" && $2 != "stopped" { exit 1 }'; then
        echo "ERROR: a UserVM is active or its state is uncertain after recovery; launch aborted." >&2
        exit 1
    fi
fi
if printf '%s\n' "$acrn_state" |
   grep -Eq '^[^[:space:]]+[[:space:]]+started([[:space:]]|$)'; then
    echo "ERROR: a User VM is running; cannot guarantee exclusive GPU reset" >&2
    exit 1
fi
if [ ! -w "$gpu_sysfs/reset" ] || [ ! -r "$gpu_sysfs/reset_method" ]; then
    echo "ERROR: GPU reset interface or reset methods unavailable; not unbinding" >&2
    exit 1
fi
if ! reset_methods=$(cat "$gpu_sysfs/reset_method") || [ -z "$reset_methods" ]; then
    echo "ERROR: GPU has no enabled PCI reset method; not unbinding" >&2
    exit 1
fi

current_driver=""
if [ -L "$gpu_sysfs/driver" ]; then
    current_driver=$(basename "$(readlink "$gpu_sysfs/driver")")
fi
if [ -n "$current_driver" ] && [ "$current_driver" != "i915" ]; then
    echo "ERROR: $gpu_bdf is unexpectedly bound to $current_driver" >&2
    exit 1
fi
if [ "$current_driver" = "i915" ]; then
    if ! printf '0000:%s\n' "$gpu_bdf" > "$gpu_sysfs/driver/unbind"; then
        echo "ERROR: failed to unbind i915; GPU launch aborted" >&2
        exit 1
    fi
fi
if [ -L "$gpu_sysfs/driver" ]; then
    echo "ERROR: GPU is still bound; refusing PCI reset" >&2
    exit 1
fi

echo "GPU_HANDOFF: PCI reset begin BDF=0000:$gpu_bdf methods=$reset_methods"
if ! printf '1\n' > "$gpu_sysfs/reset"; then
    echo "ERROR: GPU PCI reset failed; launch aborted, GPU remains unbound." >&2
    echo "ERROR: use restore-servicevm-display etkernel to recover host display." >&2
    exit 1
fi
echo "GPU_HANDOFF: PCI reset completed; kernel reported success, DM reset disabled"

gpu_bus_hex=${gpu_bdf%%:*}
gpu_devfn=${gpu_bdf#*:}
gpu_dev_hex=${gpu_devfn%%.*}
gpu_fun_hex=${gpu_devfn#*.}
gpu_bus=$(printf '%d' "0x$gpu_bus_hex")
gpu_dev=$(printf '%d' "0x$gpu_dev_hex")
gpu_fun=$(printf '%d' "0x$gpu_fun_hex")

mkdir -p /run/acrn
printf '0000:%s\n' "$gpu_bdf" > /run/acrn/User_VM_Core1.gpu_bdf

export ETKERNEL_GPU_PASSTHROUGH_ARG="-s 6,passthru,$gpu_bus/$gpu_dev/$gpu_fun,no_reset"
export ETKERNEL_GPU_MEMORY_SIZE="1032M"
export ETKERNEL_GPU_WRAPPER=1
exec "$common_script"
