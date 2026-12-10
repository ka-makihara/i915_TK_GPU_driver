"""Pure host-side model of the proposed normal-completion GPU handoff.

This module performs no VM, GPU, PCI, IOMMU, or memory operations. It is not
wired into a launcher and its evidence values must not be treated as hardware
or ACRN acknowledgements.
"""
from dataclasses import dataclass
from enum import Enum, auto
from typing import FrozenSet, Optional, Protocol, Tuple


HandoffIdentity = Tuple[str, str, str, str, str, int, int, int, int]


class Step(Enum):
    VM_STOPPED_BACKING_RETAINED = auto()
    NORMAL_TERMINAL = auto()
    SUBMISSIONS_BLOCKED = auto()
    GPU_QUIESCED = auto()
    PASSTHROUGH_DEASSIGNED = auto()
    IOMMU_INVALIDATED = auto()
    GGTT_INVALIDATED = auto()
    PCI_RESET = auto()
    VM_DESTROYED_BACKING_RETAINED = auto()
    BACKING_ZEROED = auto()
    CPU_ALIAS_UNMAPPED = auto()
    HSM_UNPIN_FINALIZED = auto()
    DM_CONTEXT_CLOSED = auto()


@dataclass(frozen=True)
class Evidence:
    boot_id: str
    vm_generation: str
    vm_name: str
    bdf: str
    mapping_generation: str
    gpa_base: int
    gpa_size: int
    ggtt_base: int
    ggtt_size: int
    checks: FrozenSet[str]

    def __post_init__(self) -> None:
        identity_fields = (
            self.boot_id, self.vm_generation, self.vm_name, self.bdf,
            self.mapping_generation,
        )
        if any(type(value) is not str or not value
               for value in identity_fields):
            raise ValueError("handoff evidence identity fields must be non-empty strings")
        if (type(self.gpa_base) is not int or type(self.gpa_size) is not int or
                self.gpa_base < 0 or self.gpa_size <= 0 or
                (self.gpa_base | self.gpa_size) & 4095 or
                self.gpa_base + self.gpa_size > 1 << 64):
            raise ValueError("handoff evidence GPA range must be page-aligned and valid")
        if (type(self.ggtt_base) is not int or type(self.ggtt_size) is not int or
                self.ggtt_base < 0 or self.ggtt_size <= 0 or
                (self.ggtt_base | self.ggtt_size) & 4095 or
                self.ggtt_base + self.ggtt_size > 1 << 32):
            raise ValueError("handoff evidence GGTT range must be page-aligned and valid")
        if (type(self.checks) is not frozenset or
                any(type(check) is not str or not check
                    for check in self.checks)):
            raise ValueError("handoff evidence checks must be an immutable set of strings")

    @property
    def identity(self) -> HandoffIdentity:
        return (self.boot_id, self.vm_generation, self.vm_name, self.bdf,
                self.mapping_generation, self.gpa_base, self.gpa_size,
                self.ggtt_base, self.ggtt_size)


_REQUIRED_CHECKS = {
    Step.NORMAL_TERMINAL: frozenset({"normal_terminal"}),
    Step.SUBMISSIONS_BLOCKED: frozenset({"submissions_blocked"}),
    Step.GPU_QUIESCED: frozenset({
        "all_requests_retired",
        "all_engines_stopped",
        "firmware_dma_stopped",
        "forcewake_release_ack",
        "backing_retained",
    }),
    Step.VM_STOPPED_BACKING_RETAINED: frozenset(
        {"vm_stopped", "backing_retained"}
    ),
    Step.PASSTHROUGH_DEASSIGNED: frozenset(
        {"deassign_accepted", "backing_retained"}
    ),
    Step.IOMMU_INVALIDATED: frozenset(
        {"iommu_invalidated", "backing_retained"}
    ),
    Step.GGTT_INVALIDATED: frozenset({"ggtt_invalidated", "backing_retained"}),
    Step.PCI_RESET: frozenset({"pci_reset", "backing_retained"}),
    Step.VM_DESTROYED_BACKING_RETAINED: frozenset(
        {"hypervisor_vm_destroyed", "backing_retained"}
    ),
    Step.BACKING_ZEROED: frozenset({"backing_zeroed", "backing_retained"}),
    Step.CPU_ALIAS_UNMAPPED: frozenset(
        {"cpu_alias_unmapped", "backing_retained"}
    ),
    Step.HSM_UNPIN_FINALIZED: frozenset({"hsm_unpin_finalized"}),
    Step.DM_CONTEXT_CLOSED: frozenset({"dm_context_closed"}),
}
_ORDER = tuple(Step)


class HandoffOperations(Protocol):
    def stop_vm_keep_backing(self, identity: HandoffIdentity
                             ) -> Optional[Evidence]: ...

    def observe_normal_terminal(self, identity: HandoffIdentity
                                ) -> Optional[Evidence]: ...

    def block_submissions(self, identity: HandoffIdentity
                          ) -> Optional[Evidence]: ...

    def verify_gpu_quiescence(self, identity: HandoffIdentity
                              ) -> Optional[Evidence]: ...

    def deassign_passthrough(self, identity: HandoffIdentity
                             ) -> Optional[Evidence]: ...

    def invalidate_iommu(self, identity: HandoffIdentity
                         ) -> Optional[Evidence]: ...

    def invalidate_ggtt(self, identity: HandoffIdentity
                        ) -> Optional[Evidence]: ...

    def reset_pci_device(self, identity: HandoffIdentity
                         ) -> Optional[Evidence]: ...

    def destroy_vm_deferred(self, identity: HandoffIdentity
                            ) -> Optional[Evidence]: ...

    def zero_backing(self, identity: HandoffIdentity
                     ) -> Optional[Evidence]: ...

    def unmap_cpu_alias(self, identity: HandoffIdentity
                        ) -> Optional[Evidence]: ...

    def finalize_hsm_unpin(self, identity: HandoffIdentity
                           ) -> Optional[Evidence]: ...

    def close_dm_context(self, identity: HandoffIdentity
                         ) -> Optional[Evidence]: ...


class HandoffModel:
    """Single-owner, non-thread-safe checker for one VM/device generation."""

    def __init__(self, boot_id: str, vm_generation: str,
                 vm_name: str, bdf: str, mapping_generation: str,
                 gpa_base: int, gpa_size: int,
                 ggtt_base: int, ggtt_size: int) -> None:
        if any(type(value) is not str or not value for value in
               (boot_id, vm_generation, vm_name, bdf, mapping_generation)):
            raise ValueError("handoff identity fields must be non-empty strings")
        if (type(gpa_base) is not int or type(gpa_size) is not int or
                gpa_base < 0 or gpa_size <= 0 or
                (gpa_base | gpa_size) & 4095 or
                gpa_base + gpa_size > 1 << 64):
            raise ValueError("handoff GPA range must be page-aligned and valid")
        if (type(ggtt_base) is not int or type(ggtt_size) is not int or
                ggtt_base < 0 or ggtt_size <= 0 or
                (ggtt_base | ggtt_size) & 4095 or
                ggtt_base + ggtt_size > 1 << 32):
            raise ValueError("handoff GGTT range must be page-aligned and valid")
        self._identity: HandoffIdentity = (
            boot_id, vm_generation, vm_name, bdf, mapping_generation,
            gpa_base, gpa_size, ggtt_base, ggtt_size)
        self._next_index = 0
        self._executing = False
        self.quarantined = False
        self.failure: Optional[str] = None

    @property
    def next_vm_permitted(self) -> bool:
        return not self.quarantined and self._next_index == len(_ORDER)

    def advance(self, step: Step, evidence: Optional[Evidence]) -> bool:
        if self._executing:
            return self._reject("direct advance during handoff execution")
        return self._advance(step, evidence)

    def _advance(self, step: Step, evidence: Optional[Evidence]) -> bool:
        if self.quarantined or self.next_vm_permitted:
            return self._reject("handoff is terminal")
        if step is not _ORDER[self._next_index]:
            return self._reject("out-of-order handoff step")
        if type(evidence) is not Evidence:
            return self._reject("missing or malformed generation evidence")
        if evidence.identity != self._identity:
            return self._reject("missing or mismatched generation evidence")
        if not _REQUIRED_CHECKS[step].issubset(evidence.checks):
            return self._reject("required completion evidence is missing")
        self._next_index += 1
        return True

    def _reject(self, reason: str) -> bool:
        if not self.quarantined:
            self.quarantined = True
            self.failure = reason
        return False


def execute_handoff(model: HandoffModel, operations: HandoffOperations) -> bool:
    """Run the modeled order; callbacks must report only verified evidence.

    This is a host-only policy model, not an implementation of any operation.
    A missing or mismatched acknowledgement quarantines the handoff and stops
    before the next operation. An exception is propagated after quarantine;
    it does not prove that the interrupted operation left resources unchanged.
    """
    if model.quarantined or model._executing or model._next_index != 0:
        return model._reject("handoff executor requires a fresh model")
    model._executing = True
    finished = False
    try:
        steps = (
            (Step.VM_STOPPED_BACKING_RETAINED, "stop_vm_keep_backing"),
            (Step.NORMAL_TERMINAL, "observe_normal_terminal"),
            (Step.SUBMISSIONS_BLOCKED, "block_submissions"),
            (Step.GPU_QUIESCED, "verify_gpu_quiescence"),
            (Step.PASSTHROUGH_DEASSIGNED, "deassign_passthrough"),
            (Step.IOMMU_INVALIDATED, "invalidate_iommu"),
            (Step.GGTT_INVALIDATED, "invalidate_ggtt"),
            (Step.PCI_RESET, "reset_pci_device"),
            (Step.VM_DESTROYED_BACKING_RETAINED, "destroy_vm_deferred"),
            (Step.BACKING_ZEROED, "zero_backing"),
            (Step.CPU_ALIAS_UNMAPPED, "unmap_cpu_alias"),
            (Step.HSM_UNPIN_FINALIZED, "finalize_hsm_unpin"),
            (Step.DM_CONTEXT_CLOSED, "close_dm_context"),
        )
        for step, name in steps:
            if model.quarantined:
                return False
            operation = getattr(operations, name)
            if model.quarantined:
                return False
            if not model._advance(step, operation(model._identity)):
                return False
        finished = model.next_vm_permitted
        return finished
    finally:
        if not finished and not model.quarantined:
            model._reject("handoff execution interrupted")
        model._executing = False
